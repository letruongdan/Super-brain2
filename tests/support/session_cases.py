"""Builds the notifications that one Claude Code session leaves in the store (spec 12.4)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from superbrain.ports.lesson_store import CapturedCall

START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
GREEN = {"stdout": "ok", "stderr": "", "interrupted": False, "isImage": False, "noOutputExpected": False}


def red(*lines: str, code: int = 1) -> dict[str, Any]:
    return {"error": "\n".join((f"Exit code {code}", *lines)), "is_interrupt": False}


ADD = red("E       AssertionError: add(2, 3) must be 5", "FAILED tests/test_calc.py::test_add - AssertionError")


class Script:
    """What one Claude Code session leaves in the store, in the shape the hook writes."""

    def __init__(self, *, session: str = "one", stream: str = "s", start: datetime = START, first: int = 1) -> None:
        self.session, self.stream, self.now, self.first = session, stream, start, first
        self.calls: list[CapturedCall] = []
        self.count = 0

    def _add(self, finished: bool, payload: dict[str, Any] | None, facts: dict[str, Any]) -> None:
        self.now += timedelta(seconds=10)
        self.calls.append(CapturedCall(
            producer_stream=self.stream, sequence=self.first + len(self.calls),
            session_ref=self.session, finished=finished,
            recorded_at=self.now.isoformat(timespec="microseconds").replace("+00:00", "Z"), payload=payload,
            facts=facts,
        ))

    def run(self, result: dict[str, Any] | None, command: str = "pytest", *, tool: str = "Bash", cwd: str = "here",
            kept: bool = True) -> None:
        """``None``: the result never came."""
        self.count += 1
        facts = {"call_ref": f"{self.session}-{self.count}", "cwd_ref": cwd}
        body = {"tool_name": tool, "tool_input": {"command": command}}
        self._add(False, body, facts)
        if result is not None:
            outcome = result if "error" in result else {"tool_response": result}
            self._add(True, {**body, **outcome} if kept else None, facts)

    def edit(self, *, inside: bool = True) -> None:
        self.count += 1
        change = {"file_path": "calc.py", "old_string": f"old {self.count}", "new_string": f"new {self.count}"}
        self._add(True, {"tool_name": "Edit", "tool_input": change},
                  {"call_ref": f"{self.session}-{self.count}", "edit_inside": inside})

    def attempts(self, *results: dict[str, Any], command: str = "pytest") -> None:
        """Run, edit, run, edit, ... run."""
        for number, result in enumerate(results):
            if number:
                self.edit()
            self.run(result, command)


__all__ = ["ADD", "GREEN", "START", "Script", "red"]
