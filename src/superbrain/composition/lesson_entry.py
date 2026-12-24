"""``brain lesson``: the owner looks at lessons and decides about them (spec 8.3, 8.5, 11.3).

A decision opens the local review page for a passkey. Without a passkey, ``--ssh-key`` signs it with the owner's SSH
key; ``--challenge`` and ``--approval-file`` are its two halves, for a key that is on another machine.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.daemon_config import read_owner_json_object
from superbrain.application._approvals_lessons import LESSON_CONFIRM_PATH, LESSON_LIST_PATH, LESSON_SHOW_PATH
from superbrain.application.lesson_decisions import narrow_request
from superbrain.composition._operator_client import load_operator_client, write_error_code
from superbrain.composition._ssh_approval import approve_with_ssh_key
from superbrain.composition.review_web_entry import serve_review_page, unwrap_operator_data
from superbrain.core._kernel_approval import ApprovalAction
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import print_failure_detail
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.visible_text import visible_text
from superbrain.ports.os import OsAdapters

_PLAIN = frozenset({"confirm", "revoke", "suspend", "reopen", "not-conflicting"})
_CONDITIONS = {"--os": "os_families", "--tool": "tools", "--topic": "topics"}


@dataclass(frozen=True)
class ParsedLessonCli:
    profile_path: Path
    command: str
    lesson_id: str | None = None
    proposal_id: str | None = None
    state: str | None = None
    after: str | None = None
    challenge_only: bool = False
    approval_file: Path | None = None
    ssh_key: Path | None = None


def _absolute(raw: str) -> Path | None:
    path = Path(raw)
    return path if raw and "\x00" not in raw and path.is_absolute() and ".." not in path.parts else None


def parse_args(args: Sequence[str]) -> ParsedLessonCli | None:
    """``None`` for anything that is not exactly one known command."""
    if len(args) < 2 or args[0] != "lesson":
        return None
    command, names = args[1], []
    given: dict[str, list[str]] = {}
    challenge_only = False
    rest = iter(args[2:])
    for token in rest:
        if token == "--challenge" and not challenge_only:
            challenge_only = True
        elif token in ("--profile", "--approval-file", "--ssh-key", "--state", "--after", "--with", *_CONDITIONS):
            value = next(rest, "")
            if not value:
                return None
            given.setdefault(token, []).append(value)
        elif token.startswith("-") or not token or "." in token:
            return None
        else:
            names.append(token)
    once = ("--profile", "--approval-file", "--ssh-key", "--state", "--after")
    if any(len(given.get(name, [])) > 1 for name in once) or "--profile" not in given:
        return None
    profile = _absolute(given.pop("--profile")[0])
    files = {name: _absolute(given.pop(name)[0]) for name in ("--approval-file", "--ssh-key") if name in given}
    if profile is None or None in files.values() or len(files) + challenge_only > 1:
        return None
    signing = challenge_only or bool(files)
    if command == "list":
        state, after = (given.pop(name, [None])[0] for name in ("--state", "--after"))
        return None if names or given or signing else ParsedLessonCli(profile, command, state=state, after=after)
    if len(names) != 1:
        return None
    lesson_id = names[0]
    if command == "show":
        return None if given or signing else ParsedLessonCli(profile, command, lesson_id)
    others = given.pop("--with", [])
    conditions: dict[str, JsonValue] = {
        name: list(given.pop(flag)) for flag, name in _CONDITIONS.items() if flag in given
    }
    if given or any("." in other for other in others):
        return None
    if command == "narrow" and conditions and not others:
        proposal_id = narrow_request(lesson_id, conditions)
    elif conditions:
        return None
    elif (command in _PLAIN and not others) or (command == "supersede" and len(others) == 1) or (
        command == "conflicting" and others
    ):
        proposal_id = ".".join(("lesson", command.replace("-", "_"), lesson_id, *others))
    else:
        return None
    return ParsedLessonCli(
        profile, command, lesson_id, proposal_id, challenge_only=challenge_only,
        approval_file=files.get("--approval-file"), ssh_key=files.get("--ssh-key"),
    )


def _print(data: object) -> None:
    """Readable text in any language; a character that is invisible or that the console lacks is escaped."""
    encoding = sys.stdout.encoding or "utf-8"
    text = visible_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)) + "\n"
    sys.stdout.write(text.encode(encoding, "backslashreplace").decode(encoding))
    sys.stdout.flush()


def run_lesson_cli(args: Sequence[str], *, os_: OsAdapters | None = None) -> int:
    parsed = parse_args(args)
    if parsed is None:
        write_error_code(ErrorCode.INVALID_INPUT)
        return 2
    try:
        if parsed.proposal_id is not None and parsed.ssh_key is not None:
            _print(approve_with_ssh_key(
                parsed.profile_path, parsed.proposal_id, ApprovalAction.LESSON_CONFIRM, parsed.ssh_key,
                show=_print, os_=os_,
            ))
            return 0
        if parsed.proposal_id is not None and not parsed.challenge_only and parsed.approval_file is None:
            return serve_review_page(
                parsed.profile_path, proposal_id=parsed.proposal_id, action=ApprovalAction.LESSON_CONFIRM, os_=os_
            )
        client = load_operator_client(parsed.profile_path, os_=os_)
        body: dict[str, object] = {}
        if parsed.command == "list":
            path = LESSON_LIST_PATH
            if parsed.state is not None:
                body["state"] = parsed.state
            if parsed.after is not None:
                body["after"] = parsed.after
        elif parsed.command == "show":
            path = LESSON_SHOW_PATH
            body["lesson_id"] = parsed.lesson_id
        else:
            path = LESSON_CONFIRM_PATH
            body["proposal_id"] = parsed.proposal_id
            if parsed.approval_file is not None:
                adapters = os_ if os_ is not None else os_adapters()
                body["approval"] = read_owner_json_object(parsed.approval_file, adapters)
        _print(unwrap_operator_data(client.call(path, body)))
        return 0
    except BrainError as err:
        write_error_code(err.code)
        print_failure_detail()
        return 1
    except OSError:
        write_error_code(ErrorCode.IO_ERROR)
        print_failure_detail()
        return 1


def main(argv: Sequence[str] | None = None) -> int:
    return run_lesson_cli(list(sys.argv[1:] if argv is None else argv))


if __name__ == "__main__":
    raise SystemExit(main())
