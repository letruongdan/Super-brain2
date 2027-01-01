"""TOML table merger backed by ``tomlkit`` preserving comments, formatting and user tables (I3-2)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, cast

import tomlkit
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import Comment, Table, Whitespace

from superbrain.adapters.harness_config._common import (
    check_clean_text,
    digest_json_value,
    holds_key,
    invalid_config,
    revision_conflict,
)
from superbrain.core._wire_catalog import EXPECTED_TOOL_ORDER
from superbrain.ports.proposals import MergeOutput

__all__ = ["merge_toml_table", "remove_toml_table", "restore_toml_table"]


def _extract_trailing_trivia(tbl: Any) -> list[tuple[None, Any]]:
    """The comments after the last key: they stand before the next table and are the user's."""
    if not isinstance(tbl, Table):  # what is inside braces belongs to the braces
        return []
    value = getattr(tbl, "value", None)
    body = getattr(value, "body", None)
    if not isinstance(body, list):
        return []
    last_kv = max((i for i, (k, _) in enumerate(body) if k is not None), default=-1)
    inner = _extract_trailing_trivia(body[last_kv][1]) if last_kv >= 0 else []  # a sub-table holds what follows
    tail = [(None, item) for k, item in body[last_kv + 1 :] if k is None and isinstance(item, (Comment, Whitespace))]
    return inner + (tail if any(isinstance(item, Comment) for _, item in tail) else [])


def _locate_leaf_slot(
    doc: tomlkit.TOMLDocument, table_path: tuple[str, ...], leaf_obj: Any
) -> tuple[int | None, Any | None, int | None]:
    """Return ``(doc_body_idx, immediate_table, immediate_body_idx)`` for ``leaf_obj`` prior to deletion."""
    raw_body = getattr(doc, "_body", None)
    if not isinstance(raw_body, list):
        return None, None, None
    top_name = table_path[0]
    for doc_idx, (k, v) in enumerate(raw_body):
        if k is None or getattr(k, "key", None) != top_name:
            continue
        if len(table_path) == 1:
            if v is leaf_obj:
                return doc_idx, None, None
            continue
        cur = v
        for seg in table_path[1:-1]:
            if isinstance(cur, Mapping) and seg in cur:
                cur = cur[seg]
            else:
                cur = None
                break
        if cur is None:
            continue
        cur_body = getattr(getattr(cur, "value", None), "body", None)
        if isinstance(cur_body, list):
            for leaf_idx, (_, lv) in enumerate(cur_body):
                if lv is leaf_obj:
                    return doc_idx, cur, leaf_idx
    return None, None, None


def _insert_trivia(body: list[Any], index: int, trivia: list[tuple[None, Any]]) -> None:
    insert_at = min(index, len(body))
    for offset, pair in enumerate(trivia):
        body.insert(insert_at + offset, pair)


def _parse_toml(existing_text: str | None) -> tomlkit.TOMLDocument:
    text = check_clean_text(existing_text)
    if not text.strip():
        return tomlkit.document()
    try:
        return tomlkit.parse(text)
    except TOMLKitError as err:
        raise invalid_config(f"malformed TOML: {err}") from err


def _validate_path(table_path: tuple[str, ...]) -> None:
    if not table_path or any(not isinstance(seg, str) or not seg or "\x00" in seg for seg in table_path):
        raise invalid_config()


def _plain_dict(obj: Mapping[str, Any]) -> dict[str, Any]:
    raw = obj.unwrap() if hasattr(obj, "unwrap") else dict(obj)
    if not isinstance(raw, Mapping):
        raise invalid_config()
    return dict(raw)


def _split_approvals(table: Mapping[str, Any]) -> tuple[dict[str, Any], tuple[str, ...]]:
    """The brain's own part of its table, and the tools of the brain that the user lets Codex call without asking.

    Codex writes exactly ``tools.<tool>.approval_mode = "approve"`` into the table. Anything else is left in the own
    part, so that it counts as an edit from outside.
    """
    own = _plain_dict(table)
    tools = own.get("tools")
    if not tools or not isinstance(tools, dict) or not all(
        name in EXPECTED_TOOL_ORDER and entry == {"approval_mode": "approve"} for name, entry in tools.items()
    ):
        return own, ()
    del own["tools"]
    return own, tuple(sorted(tools))


def _others(doc: Mapping[str, Any], table_path: tuple[str, ...]) -> tuple[str, Any]:
    """All that is not the brain's table, as text to compare, and the brain's table."""
    root = _plain_dict(doc)
    holders = [root]
    for part in table_path[:-1]:
        holders.append(holders[-1].get(part, {}))
    table = holders[-1].pop(table_path[-1], None)
    for holder, part in zip(reversed(holders[:-1]), reversed(table_path[:-1]), strict=True):
        if holder.get(part) == {}:  # a parent comes and goes with the brain's table
            del holder[part]
    return json.dumps(root, sort_keys=True, default=repr), table


def _written(
    doc: tomlkit.TOMLDocument, before: str | None, table_path: tuple[str, ...], table: dict[str, Any] | None
) -> str:
    """The text to write. Every change passes here: it must parse again, hold ``table``, and change nothing else."""
    text = tomlkit.dumps(doc)
    try:
        now = _others(tomlkit.parse(text), table_path)
    except TOMLKitError as err:
        raise revision_conflict("this TOML layout cannot be changed safely") from err
    if now != (_others(_parse_toml(before), table_path)[0], table):
        raise revision_conflict("this TOML layout cannot be changed safely")
    return text


def merge_toml_table(
    existing_text: str | None,
    *,
    table_path: tuple[str, ...],
    values: Mapping[str, Any],
    expected_slice_digest: str | None,
) -> MergeOutput:
    """Insert or update ``table_path`` using ``tomlkit`` while preserving all user comments and layout."""
    _validate_path(table_path)
    if not isinstance(values, Mapping):
        raise invalid_config()
    plain_values = _plain_dict(values)
    new_digest = digest_json_value(plain_values)

    doc = _parse_toml(existing_text)
    cursor: Any = doc
    for part in table_path[:-1]:
        if part not in cursor:
            if expected_slice_digest is not None:
                raise revision_conflict("expected TOML parent table is missing")
            parent_tbl = tomlkit.table(is_super_table=True)
            cursor.add(part, parent_tbl)
            cursor = parent_tbl
        else:
            existing_parent = cursor[part]
            if not isinstance(existing_parent, Mapping):
                raise invalid_config("TOML intermediate path is not a table")
            cursor = existing_parent

    leaf = table_path[-1]
    if leaf in cursor:
        existing_leaf: Any = cursor[leaf]
        if not isinstance(existing_leaf, Mapping):
            raise revision_conflict("TOML target key is not a table")
        if expected_slice_digest is None:
            raise revision_conflict("unmanaged collision on existing TOML table")
        own, approvals = _split_approvals(existing_leaf)
        curr_digest = digest_json_value(own)
        if curr_digest != expected_slice_digest:
            raise revision_conflict("TOML managed table modified out-of-band")
        if curr_digest == new_digest:
            assert existing_text is not None
            return MergeOutput(existing_text, new_digest, changed=False, kept_approvals=approvals)
        leaf_tbl = cast(Any, existing_leaf)
        for old_key in own.keys() - plain_values.keys():
            del leaf_tbl[old_key]
        for key, val in plain_values.items():  # in place: what else is in the table stays as it is
            leaf_tbl[key] = val
        kept = {"tools": _plain_dict(existing_leaf)["tools"]} if approvals else {}
        text = _written(doc, existing_text, table_path, {**plain_values, **kept})
        return MergeOutput(text, new_digest, changed=True, kept_approvals=approvals)
    elif expected_slice_digest is not None:
        raise revision_conflict("expected TOML table is missing")

    new_tbl = tomlkit.table()
    for key, val in plain_values.items():
        new_tbl.add(key, val)
    cursor.add(leaf, new_tbl)
    return MergeOutput(_written(doc, existing_text, table_path, plain_values), new_digest, changed=True)


def remove_toml_table(
    existing_text: str,
    *,
    table_path: tuple[str, ...],
    expected_slice_digest: str | None,
    earlier: object = None,
) -> MergeOutput:
    """Remove Brain's TOML table while keeping user comments, formatting and sibling tables untouched, and the
    tables that the ``earlier`` settings had."""
    _validate_path(table_path)
    doc = _parse_toml(existing_text)
    trail: list[tuple[Any, str]] = []
    cursor: Any = doc
    for part in table_path[:-1]:
        if part not in cursor:
            if expected_slice_digest is not None:
                raise revision_conflict("expected TOML table is missing")
            return MergeOutput(updated_text=existing_text, slice_digest=digest_json_value({}), changed=False)
        child = cursor[part]
        if not isinstance(child, Mapping):
            raise invalid_config("TOML intermediate path is not a table")
        trail.append((cursor, part))
        cursor = child

    leaf = table_path[-1]
    if leaf not in cursor:
        if expected_slice_digest is not None:
            raise revision_conflict("expected TOML table is missing")
        return MergeOutput(updated_text=existing_text, slice_digest=digest_json_value({}), changed=False)

    existing_leaf = cursor[leaf]
    if not isinstance(existing_leaf, Mapping):
        raise revision_conflict("TOML target key is not a table")
    curr_digest = digest_json_value(_split_approvals(existing_leaf)[0])
    if expected_slice_digest is not None and curr_digest != expected_slice_digest:
        raise revision_conflict("TOML managed table modified out-of-band")

    trailing_trivia = _extract_trailing_trivia(existing_leaf)
    doc_idx, imm_tbl, imm_idx = _locate_leaf_slot(doc, table_path, existing_leaf)
    raw_body = getattr(doc, "_body", None)
    top_item_before = raw_body[doc_idx][1] if isinstance(raw_body, list) and doc_idx is not None else None
    del cursor[leaf]
    removed_top = cursor is doc
    for depth in range(len(trail), 0, -1):
        parent_tbl, parent_key = trail[depth - 1]
        child_tbl = parent_tbl[parent_key]
        if len(child_tbl) == 0 and not holds_key(earlier, table_path[:depth]):
            del parent_tbl[parent_key]
            if parent_tbl is doc:
                removed_top = True
        else:
            break
    if trailing_trivia and doc_idx is not None and isinstance(raw_body, list):
        top_gone = removed_top or not any(item is top_item_before for _, item in raw_body)
        if top_gone:
            _insert_trivia(raw_body, doc_idx, trailing_trivia)
        elif imm_tbl is not None and imm_idx is not None:
            imm_body = getattr(getattr(imm_tbl, "value", None), "body", None)
            if isinstance(imm_body, list):
                _insert_trivia(imm_body, imm_idx, trailing_trivia)
    return MergeOutput(_written(doc, existing_text, table_path, None), curr_digest, changed=True)


def restore_toml_table(
    existing_text: str,
    *,
    table_path: tuple[str, ...],
    earlier_text: str | None,
    expected_slice_digest: str | None,
) -> MergeOutput:
    """Give the brain's table the values it has in ``earlier_text``, or remove it when it is not there.

    Removing takes the approvals along: Codex cannot read a config with a server that has ``tools`` and no command.
    """
    _validate_path(table_path)
    before = _parse_toml(earlier_text)
    earlier: Any = before
    for part in table_path:
        earlier = earlier.get(part) if isinstance(earlier, Mapping) else None
    if not isinstance(earlier, Mapping):
        return remove_toml_table(
            existing_text, table_path=table_path, expected_slice_digest=expected_slice_digest, earlier=before
        )
    return merge_toml_table(
        existing_text, table_path=table_path, values=_split_approvals(earlier)[0],
        expected_slice_digest=expected_slice_digest,
    )
