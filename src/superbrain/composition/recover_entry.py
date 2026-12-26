"""``brain recover``: let skills and lessons be used again after a restore that lost the policy store (spec 5.7).

Without a key it only shows what the main store holds. With ``--ssh-key`` it prints that list itself, then asks for one
signature over exactly what it printed.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from superbrain.adapters.os import os_adapters
from superbrain.application._approvals_catalog import RECOVER_LIST_PATH, RECOVER_PATH
from superbrain.composition._operator_client import OperatorEndpointClient, load_operator_client, write_error_code
from superbrain.composition._ssh_approval import approve_with_ssh_key
from superbrain.composition.review_web_entry import unwrap_operator_data
from superbrain.composition.skill_entry import SubjectBackend
from superbrain.core._json_parse import parse_json
from superbrain.core._kernel_approval import ApprovalAction, ApprovalMessage, RecoveryScope
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import print_failure_detail
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.visible_text import visible_text
from superbrain.domain.public_bundle import published_ids
from superbrain.ports.os import OsAdapters

_GROUPS = {
    "active_again": "CAN BE USED AGAIN when you sign, where its conditions fit",
    "could_later": "not in use after you sign, but it could be later",
    "still_blocked": "stays out of use after you sign",
    "dropped": "WILL BE DROPPED when you sign",
}
_OPTIONS = frozenset(
    {"--profile", "--ssh-key", "--drop", "--quarantine", "--published", "--nothing-published"}
)
_ASK_PUBLISHED = (
    "The record of what you published was lost too. Name the manifest.json of every bundle you ever published, with "
    "--published <file>, or say --nothing-published. Everything named there is called withdrawn in the next bundle. "
    "The brain cannot check that nothing is missing."
)
_MAX_MANIFEST_BYTES = 1_048_576
_NOTE = (
    "The brain cannot know which records of removed skills and lessons were lost. Read the first two lists: drop "
    "anything in them that you had removed, with --drop <id>, or block one file wherever it is used, with "
    "--quarantine <digest>. Text that cannot be read is dropped: do not sign if you can bring the file back first."
)


@dataclass(frozen=True)
class ParsedRecoverCli:
    profile_path: Path
    drop: tuple[str, ...] = ()
    quarantine: tuple[str, ...] = ()
    ssh_key: Path | None = None
    published: tuple[Path, ...] | None = None
    """Manifests of published bundles; empty when the owner says there are none, ``None`` when nothing was said."""


def parse_args(args: Sequence[str]) -> ParsedRecoverCli | None:
    """``None`` for anything that is not exactly this command."""
    if not args or args[0] != "recover":
        return None
    given: dict[str, list[str]] = {}
    rest = iter(args[1:])
    for token in rest:
        value = "yes" if token == "--nothing-published" else next(rest, "")
        if token not in _OPTIONS or not value or value.startswith("-"):
            return None
        given.setdefault(token, []).append(value)
    paths = {name: tuple(map(Path, given.get(name, ()))) for name in ("--profile", "--ssh-key", "--published")}
    if any(not path.is_absolute() or ".." in path.parts for found in paths.values() for path in found):
        return None
    profile, key, published = paths.values()
    if len(profile) != 1 or len(key) > 1 or ("--nothing-published" in given and published):
        return None
    return ParsedRecoverCli(
        profile[0], tuple(given.get("--drop", ())), tuple(given.get("--quarantine", ())), key[0] if key else None,
        published if published or "--nothing-published" in given else None,
    )


def _write(text: str, *, keep: str = "") -> None:
    """One line, unless ``keep`` says otherwise: no name an agent chose may look like a line of this list."""
    encoding = sys.stdout.encoding or "utf-8"
    sys.stdout.write(visible_text(text, keep=keep).encode(encoding, "backslashreplace").decode(encoding) + "\n")
    sys.stdout.flush()


def _print(data: object) -> None:
    _write(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True), keep="\n")


def _published(paths: Sequence[Path]) -> list[str]:
    found: set[str] = set()
    for path in paths:
        with path.open("rb") as handle:
            raw = handle.read(_MAX_MANIFEST_BYTES + 1)
        try:
            found |= published_ids(parse_json(raw))
        except BrainError:
            sys.stderr.write(f"not the manifest of a bundle: {visible_text(str(path))}\n")
            raise
    return sorted(found)


def _read_list(
    client: OperatorEndpointClient, subject: dict[str, object]
) -> tuple[list[dict[str, JsonValue]], str, bool]:
    """Every row, the digest of the list (none when nothing is locked), and whether it has to be said what was
    published."""
    rows: list[dict[str, JsonValue]] = []
    digest, start = "", 0
    while True:
        page = unwrap_operator_data(client.call(RECOVER_LIST_PATH, {**subject, "start": start}))
        if page.get("locked") is not True:
            return [], "", False
        found, name, following = page.get("rows"), page.get("list_digest"), page.get("next")
        if not isinstance(found, list) or not isinstance(name, str) or (digest and name != digest):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "the list changed while it was read")
        rows += [row for row in found if isinstance(row, dict)]
        digest = name
        if following is None:
            return rows, digest, page.get("published_needed") is True
        if type(following) is not int or following <= start:
            raise BrainError(ErrorCode.IO_ERROR, "the list does not go on")
        start = following


def _print_list(rows: Sequence[dict[str, JsonValue]]) -> None:
    for group, title in _GROUPS.items():
        members = [row for row in rows if row.get("group") == group]
        if not members:
            continue
        _write(f"===== {title}: {len(members)} =====")
        for row in members:
            name = "(text cannot be read)" if row.get("name") is None else row["name"]
            revision = f"{row['revision']} (epoch {row['revision_epoch']})"
            _write(f"{row['kind']} {row['id']} revision {revision}, {row['status']}, owner {row['owner_id']}: {name}")
            _write(f"    whole {row['kind']} {row['digest']}")
            files = row.get("files")
            for item in files if isinstance(files, list) else []:
                if isinstance(item, dict):
                    _write(f"    {item.get('name')} {item.get('digest')}")


class _ShownListBackend(SubjectBackend):
    """Refuses to sign anything but the list that was printed."""

    shown = ""

    def request_challenge(
        self, *, proposal_id: str, action: ApprovalAction, recovery_scope: RecoveryScope
    ) -> tuple[ApprovalMessage, dict[str, JsonValue]]:
        message, proposal = super().request_challenge(
            proposal_id=proposal_id, action=action, recovery_scope=recovery_scope
        )
        if proposal.get("list_digest") != self.shown:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "the list changed since it was printed")
        return message, dict(proposal)


def _run(parsed: ParsedRecoverCli, os_: OsAdapters) -> int:
    client = load_operator_client(parsed.profile_path, os_=os_)
    subject: dict[str, object] = {"drop": list(parsed.drop), "quarantine": list(parsed.quarantine)}
    if parsed.published is not None:
        subject["published"] = _published(parsed.published)
    rows, digest, published_needed = _read_list(client, subject)
    if not digest:
        _write("Nothing is locked. There is nothing to recover.")
        return 0
    _print_list(rows)
    _write(_NOTE)
    for public_id in subject.get("published") or ():  # type: ignore[attr-defined]
        _write(f"called withdrawn from now on: {public_id}")
    if published_needed:
        _write(_ASK_PUBLISHED)
        if parsed.ssh_key is not None and parsed.published is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "what was published has to be stated")
    if parsed.ssh_key is None:
        _write("Nothing was changed. Add --ssh-key <key> to sign this list.")
        return 0
    backend = _ShownListBackend(client, RECOVER_PATH, subject)
    backend.shown = digest
    _print(approve_with_ssh_key(
        parsed.profile_path, "", ApprovalAction.POLICY_CHANGE, parsed.ssh_key, show=_print, os_=os_, backend=backend,
    ))
    return 0


def run_recover_cli(args: Sequence[str], *, os_: OsAdapters | None = None) -> int:
    parsed = parse_args(args)
    if parsed is None:
        write_error_code(ErrorCode.INVALID_INPUT)
        return 2
    try:
        return _run(parsed, os_ if os_ is not None else os_adapters())
    except (BrainError, OSError) as err:
        write_error_code(err.code if isinstance(err, BrainError) else ErrorCode.IO_ERROR)
        print_failure_detail()
        return 1


def main(argv: Sequence[str] | None = None) -> int:
    return run_recover_cli(list(sys.argv[1:] if argv is None else argv))


if __name__ == "__main__":
    raise SystemExit(main())
