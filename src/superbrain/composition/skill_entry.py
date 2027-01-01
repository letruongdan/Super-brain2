"""``brain skill``: the owner imports third-party skills, lists all skills, shares or removes one (spec 8.7, 14.1).

``import`` without a key only shows what the list holds and what the brain says about it. With ``--ssh-key`` the owner
signs exactly the bytes that were read and shown; the files are not read again. ``share`` works the same way for a skill
an agent wrote: the signature covers the digest of every file that was shown.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from superbrain.adapters.os import os_adapters
from superbrain.application._approvals_catalog import (
    SKILL_IMPORT_PATH,
    SKILL_LIST_PATH,
    SKILL_PREVIEW_PATH,
    SKILL_REMOVE_PATH,
    SKILL_SHARE_PREVIEW_PATH,
)
from superbrain.composition._operator_client import OperatorEndpointClient, load_operator_client, write_error_code
from superbrain.composition._ssh_approval import approve_with_ssh_key
from superbrain.composition.review_web_entry import DaemonReviewBackend, unwrap_operator_data
from superbrain.core._json_parse import parse_json
from superbrain.core._kernel_approval import ApprovalAction, ApprovalMessage, RecoveryScope
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import print_failure_detail
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.visible_text import visible_text
from superbrain.ports.os import OsAdapters

_MAX_FILE_BYTES = 65_536
_APPROVE_PATH = "/v2/operator/proposal/approve"
_LIST_FIELDS = frozenset({"name", "summary", "file", "source", "version", "license", "license_file", "changes"})


@dataclass(frozen=True)
class ParsedSkillCli:
    profile_path: Path
    command: str
    subject: str = ""
    ssh_key: Path | None = None


def _absolute(raw: str) -> Path | None:
    path = Path(raw)
    return path if raw and "\x00" not in raw and path.is_absolute() and ".." not in path.parts else None


def parse_args(args: Sequence[str]) -> ParsedSkillCli | None:
    """``None`` for anything that is not exactly one known command."""
    if len(args) < 2 or args[0] != "skill":
        return None
    names: list[str] = []
    paths: dict[str, Path] = {}
    rest = iter(args[2:])
    for token in rest:
        if token in ("--profile", "--ssh-key"):
            path = _absolute(next(rest, ""))
            if path is None or token in paths:
                return None
            paths[token] = path
        elif not token or token.startswith("-"):
            return None
        else:
            names.append(token)
    command, profile, key = args[1], paths.get("--profile"), paths.get("--ssh-key")
    if profile is None:
        return None
    if command == "list" and not names and key is None:
        return ParsedSkillCli(profile, command)
    if len(names) == 1 and (
        (command == "import" and _absolute(names[0]) is not None) or (command == "remove" and key is not None)
        or command == "share"
    ):
        return ParsedSkillCli(profile, command, names[0], key)
    return None


def _read(path: Path) -> bytes:
    with path.open("rb") as handle:
        raw = handle.read(_MAX_FILE_BYTES + 1)
    if len(raw) > _MAX_FILE_BYTES:
        raise BrainError(ErrorCode.INVALID_INPUT, "file too large")
    return raw


def read_list(path: Path) -> list[dict[str, JsonValue]]:
    """The entries of a list file with the files they name. Relative names start at the folder of the list."""
    parsed = parse_json(_read(path))
    entries = parsed.get("skills") if isinstance(parsed, dict) and set(parsed) == {"skills"} else None
    if not isinstance(entries, list):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    return [_entry(path.parent, item) for item in entries]


def _entry(base: Path, raw: object) -> dict[str, JsonValue]:
    if not isinstance(raw, dict) or set(raw) != _LIST_FIELDS or not all(isinstance(v, str) for v in raw.values()):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    fields = dict(raw)
    file, license_file = base / fields.pop("file"), base / fields.pop("license_file")
    try:
        text, license_text = _read(file).decode("utf-8"), _read(license_file).decode("utf-8")
        others = [item.name for item in file.parent.iterdir() if item.name != file.name]
    except (OSError, UnicodeDecodeError, BrainError):
        sys.stderr.write(f"cannot read the files of {visible_text(fields['name'])}\n")
        raise
    if others:
        sys.stderr.write(f"not text only, its folder holds other files: {visible_text(fields['name'])}\n")
        raise BrainError(ErrorCode.INVALID_INPUT, "not text only")
    return {**fields, "text": text, "license_text": license_text}


def _write(text: str) -> None:
    encoding = sys.stdout.encoding or "utf-8"
    sys.stdout.write(visible_text(text).encode(encoding, "backslashreplace").decode(encoding) + "\n")
    sys.stdout.flush()


def _print(data: object) -> None:
    _write(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))


def _write_file(text: JsonValue) -> None:
    for line in str(text).replace("\r\n", "\n").split("\n"):
        _write(f"| {line}")  # so no file can print a heading of its own


def _print_texts(skills: Sequence[Mapping[str, JsonValue]]) -> None:
    for item in skills:
        for title, field in (("SKILL.md", "text"), ("LICENSE", "license_text")):
            _write(f"===== {item['name']}: {title} =====")
            _write_file(item[field])


def _print_shared(view: Mapping[str, JsonValue]) -> None:
    files, replaced = view.get("files"), view.get("replaces")
    title = visible_text(str(view["name"]), keep="")
    for item in files if isinstance(files, list) else []:
        if isinstance(item, dict):
            _write(f"===== {title}: {item['name']} =====")
            _write_file(item["text"])
    if isinstance(replaced, dict):
        _write(f"Sharing it replaces this shared skill: {visible_text(str(replaced['name']), keep='')}")
    _print({name: value for name, value in view.items() if name not in ("files", "promotion")})


class SubjectBackend(DaemonReviewBackend):
    """Asks for and hands in the approval of one request, which carries its whole subject each time."""

    def __init__(self, client: OperatorEndpointClient, path: str, subject: dict[str, object]) -> None:
        super().__init__(client)
        self._path = path
        self._subject = subject

    def request_challenge(
        self, *, proposal_id: str, action: ApprovalAction, recovery_scope: RecoveryScope
    ) -> tuple[ApprovalMessage, Mapping[str, JsonValue]]:
        data = unwrap_operator_data(self._client.call(self._path, self._subject))
        challenge, proposal = data.get("challenge"), data.get("proposal")
        if not isinstance(challenge, dict) or not isinstance(proposal, dict):
            raise BrainError(ErrorCode.IO_ERROR, "missing challenge or proposal in operator response")
        return ApprovalMessage.from_dict(challenge), proposal

    def submit_approval(
        self, *, proposal_id: str, action: ApprovalAction, raw_approval: Mapping[str, JsonValue]
    ) -> Mapping[str, JsonValue]:
        return unwrap_operator_data(
            self._client.call(self._path, {**self._subject, "approval": dict(raw_approval)})
        )


def _run(parsed: ParsedSkillCli, os_: OsAdapters) -> int:
    skills = read_list(Path(parsed.subject)) if parsed.command == "import" else []
    client = load_operator_client(parsed.profile_path, os_=os_)
    if parsed.command == "list":
        _print(unwrap_operator_data(client.call(SKILL_LIST_PATH, {})))
        return 0
    path, subject = SKILL_REMOVE_PATH, dict[str, object](skill_id=parsed.subject)
    if parsed.command == "import":
        path, subject = SKILL_IMPORT_PATH, {"skills": skills}
        view = unwrap_operator_data(client.call(SKILL_PREVIEW_PATH, subject))
        _print_texts(skills)
        if parsed.ssh_key is None or view.get("can_import") is not True:
            _print(view)
            return 0 if view.get("can_import") is True else 1
    elif parsed.command == "share":
        view = unwrap_operator_data(client.call(SKILL_SHARE_PREVIEW_PATH, subject))
        _print_shared(view)
        if view.get("can_share") is not True:
            _write("This skill cannot be shared. The reasons are above.")
            return 1
        if parsed.ssh_key is None:
            _write("Nothing was changed. Add --ssh-key <key> to share this skill with every repository.")
            return 0
        path, subject = _APPROVE_PATH, {"proposal_id": view["proposal_id"], "promotion": view["promotion"]}
    assert parsed.ssh_key is not None
    _print(approve_with_ssh_key(
        parsed.profile_path, "", ApprovalAction.SKILL_PROMOTE, parsed.ssh_key,
        show=_print, os_=os_, backend=SubjectBackend(client, path, subject),
    ))
    return 0


def run_skill_cli(args: Sequence[str], *, os_: OsAdapters | None = None) -> int:
    parsed = parse_args(args)
    if parsed is None:
        write_error_code(ErrorCode.INVALID_INPUT)
        return 2
    try:
        return _run(parsed, os_ if os_ is not None else os_adapters())
    except (BrainError, UnicodeDecodeError) as err:
        write_error_code(err.code if isinstance(err, BrainError) else ErrorCode.INVALID_INPUT)
        print_failure_detail()
        return 1
    except OSError:
        write_error_code(ErrorCode.IO_ERROR)
        print_failure_detail()
        return 1


def main(argv: Sequence[str] | None = None) -> int:
    return run_skill_cli(list(sys.argv[1:] if argv is None else argv))


if __name__ == "__main__":
    raise SystemExit(main())
