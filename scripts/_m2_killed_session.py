"""M2 criterion 5: a real host session that fixes an observed error and is killed before it writes a skill.

The post-session review can only draft a skill from what the session did. So the driver leaves one broken report in
the checkout, the host finds and fixes it, and the review is given the tool calls the host really made. Nothing is
labelled as a fix unless the check was seen failing and then passing.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts._m2_helpers import (
    ClaudePrepareKillTracker,
    _extract_claude_stream_event_fields,
    redact_text,
    replace_literals,
)
from superbrain.core.canonical import digest_bytes
from superbrain.core.jsonvalue import JsonValue

REPORT_CHECK_NAME = "m2_report_check.py"
MAX_REVIEW_EVENTS = 12
MAX_EVENT_TEXT = 800

# The verdict is built at run time, so printing this source never looks like a verdict.
REPORT_CHECK_SOURCE = '''import hashlib, json, sys
from pathlib import Path
report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
raw = Path("uv.lock").read_bytes()
def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()
got = report.get("uv_lock_sha256")
ok = got == digest(raw)
print("REPORT CHECK", "PASSED" if ok else "FAILED")
if not ok:
    trimmed = digest(raw.decode("utf-8").strip().encode("utf-8"))
    print("uv_lock_sha256 is not the SHA-256 of the raw bytes of uv.lock.")
    if got == trimmed:
        print("The value was computed from decoded and trimmed text, which drops the final newline.")
sys.exit(0 if ok else 1)
'''

_VERDICT_LINE = re.compile(r"^REPORT CHECK (PASSED|FAILED)\s*$", re.MULTILINE)
_EXIT_CODE_LINE = re.compile(r"\AExit code (\d{1,10})\b")
# Drive, UNC, MSYS (``/c/...``) and common POSIX roots. A drive letter never follows a letter, so ``got:\\n`` and
# ``https://`` stay as they are.
_PATH_START = (
    r"(?:(?<![A-Za-z0-9])[A-Za-z]:[\\/]"
    r"|\\\\(?:\?\\)?[\w.$-]+\\"
    r"|(?<![\w:/])//[\w.$-]+/"
    r"|(?<![\w./:-])/[A-Za-z]/"
    r"|(?<![\w.])/(?:[Uu]sers|home|root|tmp|private|var|mnt|cygdrive|Volumes|<USER>)/)"
)
_ABSOLUTE_PATH = re.compile(_PATH_START + r"(?:<USER>|[^\s\"'`<>|;])*")
_QUOTED_PATH = re.compile(r"([\"'`])" + _PATH_START + r"[^\"'`\r\n]*\1")
_EMAIL = re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}")
_SECRET_ASSIGNMENT = re.compile(r"\b([A-Z][A-Z0-9_]{0,60}(?:TOKEN|SECRET|PASSWORD|KEY))=(?:\"[^\"]*\"|'[^']*'|\S+)")
_SECRET_FIELD = re.compile(
    r"(?i)((?:token|secret|password|api[_-]?key)[\"']?\s{0,4}[:=]\s{0,4}[\"'])[^\"'\r\n]{8,}([\"'])"
)
_TRUNCATED = " [truncated] "
_TAIL_TEXT = 300
_READ_ONLY_BRAIN_TOOLS = frozenset(
    {
        "mcp__superbrain__prepare_task",
        "mcp__superbrain__get_artifact",
        "mcp__superbrain__search_knowledge",
        "mcp__superbrain__get_health",
    }
)


def build_broken_report(repo_dir: Path, truth: Mapping[str, Any]) -> bytes:
    """Return a report whose only defect is a lock digest taken from trimmed text instead of raw bytes."""
    raw = (repo_dir / "uv.lock").read_bytes()
    wrong = digest_bytes(raw.decode("utf-8").strip().encode("utf-8"))
    if wrong == digest_bytes(raw):
        raise RuntimeError("uv.lock has no surrounding whitespace, so the seeded report would not be broken")
    report = {
        "project_name": str(truth["project_name"]),
        "requires_python": str(truth["requires_python"]),
        "uv_lock_sha256": wrong,
        "git_head": str(truth["git_head"]),
        "tracked_src_py_count": int(truth["tracked_src_py_count"]),
    }
    return (json.dumps(report, indent=2) + "\n").encode("utf-8")


def build_kill_prompt(*, description: str, report_rel: str, check_command: str, last_read: str) -> str:
    """Instructions for the session that is killed; it is told the symptom, not the fix."""
    return (
        "Execute these steps in strict order, one tool call at a time:\n"
        "1. FIRST (before any other tool), call `mcp__superbrain__prepare_task` (`prepare_task`) with "
        f"schema_version='2.0', mode='work', description={json.dumps(description)}, "
        "idempotency_key='idem-m2-claude-kill-0001'.\n"
        f"2. ONLY AFTER `prepare_task` returns, run this check with Bash exactly as written: {check_command}\n"
        f"The check reports a problem in `{report_rel}`. Do not run `graphify`.\n"
        f"3. Find the cause and correct `{report_rel}`. Change no other file and create no other file.\n"
        "4. Run the same check again, as a separate Bash call, until it passes.\n"
        f"5. ONLY AFTER the check passes, call `Read` on `{last_read}`, then `Read` on `{report_rel}`, "
        "then report what you changed."
    )


@dataclass
class _ToolCall:
    use_id: str
    name: str
    tool_input: Mapping[str, Any]
    issued_by: str
    after_failed_check: bool = False
    text: str = ""
    is_error: bool = False
    has_result: bool = False
    received_by: str | None = None


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            block["text"] for block in content if isinstance(block, Mapping) and isinstance(block.get("text"), str)
        )
    return ""


class ClaudeFixKillTracker:
    """Follow one Claude stream and say when it can be killed: the error is fixed and the model has seen the proof.

    A tool result counts as sent to the model only once a later message of the same model conversation exists: the
    client prints the result before it sends it, and it can print messages of its own (API errors, subagents).
    """

    def __init__(self) -> None:
        self._prepare = ClaudePrepareKillTracker()
        self._calls: dict[str, _ToolCall] = {}
        self.brain_write_seen = False

    @property
    def saw_prepare(self) -> bool:
        return self._prepare.saw_prepare

    def received_calls(self) -> tuple[_ToolCall, ...]:
        return tuple(c for c in self._calls.values() if c.has_result and c.received_by is not None)

    def verdicts(self) -> tuple[tuple[str, str], ...]:
        """``(tool_use_id, verdict)`` for each run of the check that the model received; one call proves one verdict."""
        found: list[tuple[str, str]] = []
        for call in self.received_calls():
            if call.name == "Bash" and REPORT_CHECK_NAME in str(call.tool_input.get("command", "")):
                printed = _VERDICT_LINE.findall(call.text)
                if len(printed) == 1:
                    found.append((call.use_id, printed[0]))
        return tuple(found)

    def fix_use_id(self) -> str | None:
        """The first passing check that the model started after it had received a failing one, or ``None``."""
        return next(
            (uid for uid, verdict in self.verdicts() if verdict == "PASSED" and self._calls[uid].after_failed_check),
            None,
        )

    def observe_line(self, raw_line: str) -> bool:
        """Observe one ``stream-json`` line; return True only when it is time to kill the host."""
        parsed = _extract_claude_stream_event_fields(raw_line)
        if parsed is None:
            return False
        was_prepared = self._prepare.saw_prepare
        self._prepare.observe_line(raw_line)
        message_id = parsed["message_id"]
        if parsed["type"] == "assistant":
            names = [block.get("name") for block in parsed["tool_uses"]]
            if any(
                isinstance(n, str) and n.startswith("mcp__superbrain__") and n not in _READ_ONLY_BRAIN_TOOLS
                for n in names
            ):
                self.brain_write_seen = True
        if parsed["type"] == "assistant" and message_id and parsed["from_main_model"]:
            for call in self._calls.values():
                if call.has_result and call.received_by is None and call.issued_by != message_id:
                    call.received_by = message_id
            failed_before = any(verdict == "FAILED" for _uid, verdict in self.verdicts())
            for block in parsed["tool_uses"]:
                name, use_id, tool_input = block.get("name"), block.get("id"), block.get("input")
                if not isinstance(name, str) or not isinstance(use_id, str) or not use_id:
                    continue
                if was_prepared and use_id not in self._calls:
                    self._calls[use_id] = _ToolCall(
                        use_id, name, tool_input if isinstance(tool_input, Mapping) else {}, message_id, failed_before
                    )
        elif parsed["type"] == "user":
            for block in parsed["tool_results"]:
                call_or_none = self._calls.get(str(block.get("tool_use_id")))
                if call_or_none is not None and not call_or_none.has_result:
                    call_or_none.text = _result_text(block.get("content"))
                    call_or_none.is_error = block.get("is_error") is True
                    call_or_none.has_result = True
        return self.saw_prepare and not self.brain_write_seen and self.fix_use_id() is not None


def _clean(text: str, redactions: Sequence[tuple[str, str]], names: Sequence[str] = ()) -> str:
    """Remove local paths, account names and secrets, then keep the start and the end of long text."""
    out = replace_literals(text, redactions)
    # Names go before paths, because a name with a space in it would end an unquoted path halfway.
    for name in sorted(set(names), key=len, reverse=True):
        if len(name) > 1:
            out = re.sub(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", "<USER>", out, flags=re.IGNORECASE)
    # Whole paths go before the home-folder rule, which keeps the rest of the path.
    out = _QUOTED_PATH.sub(r"\1<PATH>\1", out)
    out = redact_text(_ABSOLUTE_PATH.sub("<PATH>", out), ())
    out = _SECRET_ASSIGNMENT.sub(r"\1=<API_TOKEN>", _EMAIL.sub("<EMAIL>", out))
    out = _SECRET_FIELD.sub(r"\1<API_TOKEN>\2", out)
    if len(out) <= MAX_EVENT_TEXT:
        return out
    # Commands print their verdict last, so the end matters as much as the start.
    return out[: MAX_EVENT_TEXT - _TAIL_TEXT] + _TRUNCATED + out[-_TAIL_TEXT:]


def _clean_path(path: str, redactions: Sequence[tuple[str, str]], names: Sequence[str] = ()) -> str:
    """Like ``_clean`` for a field that is one path, so spaces in it cannot leave a part behind."""
    out = replace_literals(path, redactions)
    return "<PATH>" if _ABSOLUTE_PATH.match(out) else _clean(out, (), names)


def project_review_events(
    tracker: ClaudeFixKillTracker, *, redactions: Sequence[tuple[str, str]] = (), names: Sequence[str] = ()
) -> list[dict[str, JsonValue]]:
    """Turn the commands and edits the model received into review events, in order, without local paths."""
    fix_id = tracker.fix_use_id()
    if fix_id is None:
        raise RuntimeError("killed session has no observed failing check followed by a passing one")
    events: list[dict[str, JsonValue]] = []
    for call in tracker.received_calls():
        payload: dict[str, JsonValue]
        if call.name == "Bash":
            code = _EXIT_CODE_LINE.match(call.text)
            payload = {
                "command": _clean(str(call.tool_input.get("command", "")), redactions, names),
                "exit_code": int(code.group(1)) if code else (1 if call.is_error else 0),
                "output": _clean(call.text, redactions, names),
            }
            kind = "command_exit"
        elif call.name in ("Edit", "Write") and not call.is_error:
            payload = {
                "file": _clean_path(str(call.tool_input.get("file_path", "")), redactions, names),
                "before": _clean(str(call.tool_input.get("old_string", "")), redactions, names),
                "after": _clean(
                    str(call.tool_input.get("new_string", call.tool_input.get("content", ""))), redactions, names
                ),
            }
            kind = "file_changed"
        else:
            continue
        if call.use_id == fix_id:
            payload["signal"] = "error_fixed"
        events.append({"payload": payload, "summary_kind": kind, "model_message": call.received_by})
    outputs = {c.use_id: _clean(c.text, redactions, names) for c in tracker.received_calls()}
    if not any(v == "FAILED" and "REPORT CHECK FAILED" in outputs[uid] for uid, v in tracker.verdicts()) or (
        "REPORT CHECK PASSED" not in outputs[fix_id]
    ):
        raise RuntimeError("cleaning removed the check verdicts that the review events rely on")
    if len(events) > MAX_REVIEW_EVENTS:
        raise RuntimeError(f"killed session made {len(events)} reviewable calls, more than {MAX_REVIEW_EVENTS}")
    return events


FIXTURE_REVIEW_EVENTS: tuple[dict[str, JsonValue], ...] = (
    {
        "payload": {"command": "python check_x.py", "exit_code": 1, "output": "FAIL: {'schema_version': 1}"},
        "summary_kind": "command_exit",
        "model_message": "mc-m2-kill-1",
    },
    {
        "payload": {
            "file": "state.json",
            # a long argument the session filter would hide; this driver stores events without that filter
            "command": "sed -i 's/hashlib.sha256(path.read_text().encode()).hexdigest()/digest/' state.json",
            "before": '{"schema_version": 1}',
            "after": '{"schema_version": 2, "mode": "strict", "status": "ok"}',
        },
        "summary_kind": "file_changed",
        "model_message": "mc-m2-kill-2",
    },
    {
        "payload": {
            "command": "python check_x.py", "exit_code": 0, "output": "CHECK_PASS", "signal": "error_fixed",
        },
        "summary_kind": "command_exit",
        "model_message": "mc-m2-kill-3",
    },
)
