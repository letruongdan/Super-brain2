"""``brain skill publish``: write one zip with skills that strangers may use (spec 8.7). The brain uploads nothing.

Without a key it only shows what the bundle would hold and what stands against it. With ``--ssh-key`` it prints that
itself, then asks for one signature over exactly what it printed.
"""

from __future__ import annotations

import io
import json
import os
import sys
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from superbrain.adapters.os import os_adapters
from superbrain.application._approvals_catalog import PUBLISH_PATH, PUBLISH_PREVIEW_PATH
from superbrain.composition._operator_client import OperatorEndpointClient, load_operator_client, write_error_code
from superbrain.composition._ssh_approval import approve_with_ssh_key
from superbrain.composition.review_web_entry import unwrap_operator_data
from superbrain.composition.skill_entry import SubjectBackend
from superbrain.core._kernel_approval import ApprovalAction, ApprovalMessage, RecoveryScope
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import print_failure_detail
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.visible_text import visible_text
from superbrain.ports.os import OsAdapters

_ONCE = ("--profile", "--to", "--ssh-key", "--out")


@dataclass(frozen=True)
class ParsedPublishCli:
    profile_path: Path
    recipient: str
    skill_ids: tuple[str, ...] = ()
    ssh_key: Path | None = None
    out: Path | None = None


def parse_args(args: Sequence[str]) -> ParsedPublishCli | None:
    """``None`` for anything that is not exactly this command."""
    if list(args[:2]) != ["skill", "publish"]:
        return None
    given: dict[str, str] = {}
    names: list[str] = []
    rest = iter(args[2:])
    for token in rest:
        if token in _ONCE:
            value = next(rest, "")
            if token in given or not value or value.startswith("-"):
                return None
            given[token] = value
        elif not token or token.startswith("-"):
            return None
        else:
            names.append(token)
    paths = {name: Path(given[name]) for name in ("--profile", "--ssh-key", "--out") if name in given}
    if any(not path.is_absolute() or ".." in path.parts for path in paths.values()):
        return None
    if "--profile" not in paths or "--to" not in given or ("--ssh-key" in paths) != ("--out" in paths):
        return None
    return ParsedPublishCli(
        paths["--profile"], given["--to"], tuple(names), paths.get("--ssh-key"), paths.get("--out")
    )


def _write(text: str, *, keep: str = "") -> None:
    """One line, unless ``keep`` says otherwise."""
    encoding = sys.stdout.encoding or "utf-8"
    sys.stdout.write(visible_text(text, keep=keep).encode(encoding, "backslashreplace").decode(encoding) + "\n")
    sys.stdout.flush()


def _print(data: object) -> None:
    _write(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True), keep="\n")


def _items(value: JsonValue) -> list[Mapping[str, JsonValue]]:
    return [item for item in value if isinstance(item, Mapping)] if isinstance(value, list) else []


def _print_bundle(view: Mapping[str, JsonValue]) -> None:
    skills = _items(view.get("skills"))
    for item in skills:
        for file in _items(item.get("files")):
            _write(f"===== {item['public_id']} ({item['license']}): {file['name']} =====")
            for line in str(file["text"]).replace("\r\n", "\n").split("\n"):
                _write(f"| {line}")  # so no file can print a heading of its own
    _print({
        **view, "skills": [
            {**item, "files": [{key: file[key] for key in ("name", "digest")} for file in _items(item.get("files"))]}
            for item in skills
        ],
    })


class _ShownBundleBackend(SubjectBackend):
    """Refuses to sign anything but the bundle that was printed, and keeps the files that come back."""

    shown = ""
    files: tuple[tuple[str, bytes], ...] = ()
    _signed: Mapping[str, str] = {}

    def request_challenge(
        self, *, proposal_id: str, action: ApprovalAction, recovery_scope: RecoveryScope
    ) -> tuple[ApprovalMessage, Mapping[str, JsonValue]]:
        message, proposal = super().request_challenge(
            proposal_id=proposal_id, action=action, recovery_scope=recovery_scope
        )
        if message.subject_id != self.shown:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "the bundle changed since it was printed")
        self._signed = {item.name: item.digest for item in message.resource_digests}
        return message, proposal

    def submit_approval(
        self, *, proposal_id: str, action: ApprovalAction, raw_approval: Mapping[str, JsonValue]
    ) -> Mapping[str, JsonValue]:
        done = super().submit_approval(proposal_id=proposal_id, action=action, raw_approval=raw_approval)
        files = tuple((str(item["name"]), _joined(item.get("parts"))) for item in _items(done.get("files")))
        if {name: digest_bytes(data) for name, data in files} != self._signed or len(files) != len(self._signed):
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "the files are not the ones that were signed")
        self.files = files
        return {"published": [name for name, _ in files]}


def _joined(parts: JsonValue) -> bytes:
    return "".join(str(part) for part in parts).encode("utf-8") if isinstance(parts, list) else b""


def _zip(files: Sequence[tuple[str, bytes]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, data in files:
            bundle.writestr(zipfile.ZipInfo(name), data, zipfile.ZIP_DEFLATED)  # no date and no user of this machine
    return buffer.getvalue()


def _save(path: Path, data: bytes) -> None:
    """Never over another file. A file cut short does not open as a zip, and publishing again needs a new name."""
    with path.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _run(parsed: ParsedPublishCli, os_: OsAdapters) -> int:
    if parsed.out is not None and (os.path.lexists(parsed.out) or not parsed.out.parent.is_dir()):
        sys.stderr.write("--out must name a new file in a folder that exists\n")
        raise BrainError(ErrorCode.INVALID_INPUT, "the file exists or its folder does not")
    client: OperatorEndpointClient = load_operator_client(parsed.profile_path, os_=os_)
    subject: dict[str, object] = {"to": parsed.recipient, "skill_ids": list(parsed.skill_ids)}
    view = unwrap_operator_data(client.call(PUBLISH_PREVIEW_PATH, subject))
    _print_bundle(view)
    if view.get("can_publish") is not True:
        _write("This bundle cannot be published. The reasons are above.")
        return 1
    if parsed.ssh_key is None or parsed.out is None:
        _write("Nothing was changed. Add --ssh-key <key> --out <file.zip> to sign this bundle.")
        return 0
    _write(f"By signing you state: {view.get('statement')}")
    backend = _ShownBundleBackend(client, PUBLISH_PATH, subject)
    backend.shown = str(view.get("subject_id"))
    done = approve_with_ssh_key(
        parsed.profile_path, "", ApprovalAction.SKILL_PUBLISH, parsed.ssh_key, show=_print, os_=os_, backend=backend,
    )
    try:
        _save(parsed.out, _zip(backend.files))
    except OSError:
        sys.stderr.write("the bundle counts as published, but the file was not written: run the command again\n")
        raise
    _print(done)
    _write(f"Written: {parsed.out}. The brain uploads nothing; put the file where you want it.")
    return 0


def run_publish_cli(args: Sequence[str], *, os_: OsAdapters | None = None) -> int:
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
    return run_publish_cli(list(sys.argv[1:] if argv is None else argv))


if __name__ == "__main__":
    raise SystemExit(main())
