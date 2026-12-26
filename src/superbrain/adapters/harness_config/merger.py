"""Shared ``ConfigMergerPort`` adapter dispatching Markdown, JSON and TOML slice operations."""

from __future__ import annotations

from collections.abc import Mapping

import tomlkit
from tomlkit.exceptions import TOMLKitError

from superbrain.adapters.harness_config._common import invalid_config
from superbrain.adapters.harness_config.json_hook_groups import (
    HOOK_GROUPS_SLICE,
    merge_json_slices,
    restore_json_slices,
)
from superbrain.adapters.harness_config.json_keys import merge_json_keys, restore_json_keys
from superbrain.adapters.harness_config.markdown_blocks import merge_markdown_block, restore_markdown_block
from superbrain.adapters.harness_config.toml_tables import merge_toml_table, restore_toml_table
from superbrain.core._json_parse import parse_json
from superbrain.core.proposals import ManagedFormat
from superbrain.ports.proposals import ConfigMergerPort, MergeOutput

__all__ = ["SharedConfigMergerAdapter"]


def _dotted_path(slice_id: str) -> tuple[str, ...]:
    parts = tuple(seg for seg in slice_id.split(".") if seg)
    if not parts or ".".join(parts) != slice_id:
        raise invalid_config()
    return parts


class SharedConfigMergerAdapter(ConfigMergerPort):
    """Implements ``ConfigMergerPort`` for Markdown, JSON and TOML shared harness configs."""

    def apply_slice(
        self,
        existing_text: str | None,
        *,
        managed_format: ManagedFormat,
        slice_id: str,
        replacement_bytes: bytes,
        expected_slice_digest: str | None,
    ) -> MergeOutput:
        try:
            body_text = replacement_bytes.decode("utf-8")
        except UnicodeDecodeError as err:
            raise invalid_config("slice payload is not valid UTF-8") from err

        if managed_format is ManagedFormat.MARKDOWN:
            return merge_markdown_block(
                existing_text,
                slice_id=slice_id,
                block_body=body_text,
                expected_slice_digest=expected_slice_digest,
            )
        if managed_format is ManagedFormat.JSON:
            parsed = parse_json(replacement_bytes)
            parts = slice_id.split(",")
            if HOOK_GROUPS_SLICE in parts:
                if not isinstance(parsed, Mapping) or set(parsed) != set(parts):
                    raise invalid_config("combined slice payload must map each slice part")
                return merge_json_slices(existing_text, entries=[(p, parsed[p]) for p in parts],
                                         expected_slice_digest=expected_slice_digest)
            return merge_json_keys(
                existing_text,
                key_path=_dotted_path(slice_id),
                value=parsed,
                expected_slice_digest=expected_slice_digest,
            )
        if managed_format is ManagedFormat.TOML:
            try:
                parsed_toml = tomlkit.parse(body_text).unwrap()
            except TOMLKitError as err:
                raise invalid_config(f"malformed TOML slice: {err}") from err
            if not isinstance(parsed_toml, Mapping):
                raise invalid_config()
            return merge_toml_table(
                existing_text,
                table_path=_dotted_path(slice_id),
                values=parsed_toml,
                expected_slice_digest=expected_slice_digest,
            )
        raise invalid_config()

    def remove_slice(
        self,
        existing_text: str,
        *,
        managed_format: ManagedFormat,
        slice_id: str,
        expected_slice_digest: str | None,
        earlier_text: str | None = None,
    ) -> MergeOutput:
        if managed_format is ManagedFormat.MARKDOWN:
            return restore_markdown_block(
                existing_text,
                slice_id=slice_id,
                earlier_text=earlier_text,
                expected_slice_digest=expected_slice_digest,
            )
        if managed_format is ManagedFormat.JSON:
            parts = slice_id.split(",")
            if len(parts) > 1 or HOOK_GROUPS_SLICE in parts:
                return restore_json_slices(existing_text, parts=parts, earlier_text=earlier_text,
                                           expected_slice_digest=expected_slice_digest)
            return restore_json_keys(
                existing_text,
                key_path=_dotted_path(slice_id),
                earlier_text=earlier_text,
                expected_slice_digest=expected_slice_digest,
            )
        if managed_format is ManagedFormat.TOML:
            return restore_toml_table(
                existing_text,
                table_path=_dotted_path(slice_id),
                earlier_text=earlier_text,
                expected_slice_digest=expected_slice_digest,
            )
        raise invalid_config()
