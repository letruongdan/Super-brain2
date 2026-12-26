"""Claude Code checkout-scoped capture & transcript adapter (SP2-5)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from superbrain.adapters.harness._common import (
    AdaptedCaptureEvent,
    HarnessCaptureContext,
    HarnessConfigInspection,
    TranscriptReadResult,
    adapt_harness_event,
    read_scoped_transcript_file,
)
from superbrain.adapters.harness.claude_usage import STOP_EVENT
from superbrain.ports.capture_slots import MODEL_REQUEST_KIND
from superbrain.ports.os import OsAdapters

CLAUDE_EVENT_KIND_MAP: dict[str, str] = {
    "UserPromptSubmit": "user_prompt",
    "PreToolUse": "tool_use",
    "PostToolUse": "command_result",
    "PostToolUseFailure": "command_result",
    "Notification": "notification",
    "Stop": "session_end",
    "SubagentStop": "subagent_stop",
    "AssistantResponse": "assistant_response",
    "SessionStart": "session_resumed",
    "SessionEnd": "session_ended",
    "user_message": "user_message",
    "user_prompt": "user_prompt",
    "command_result": "command_result",
    "assistant_response": "assistant_response",
    "session_end": "session_end",
    "session_ended": "session_ended",
    "session_resumed": "session_resumed",
}
# Only the hook: it has replaced a Stop by the numbers of its turn, which must not end the session.
_HOOK_EVENT_KIND_MAP = {**CLAUDE_EVENT_KIND_MAP, STOP_EVENT: MODEL_REQUEST_KIND}


class ClaudeCodeCaptureAdapter:
    """Capture adapter for Claude Code checkout-scoped hooks and transcripts."""

    HARNESS_ID = "claude-code"

    def __init__(self, os_: OsAdapters) -> None:
        self._os = os_

    def inspect_checkout_config(self, checkout_root: Path) -> HarnessConfigInspection:
        from superbrain.adapters.harness._checkout_config import compute_checkout_config_digest

        cfg_dig, files, hooks_ok, ask_covered = compute_checkout_config_digest(
            harness_id=self.HARNESS_ID,
            checkout_root=checkout_root,
            os_=self._os,
        )
        return HarnessConfigInspection(
            harness_id=self.HARNESS_ID,
            checkout_root=checkout_root,
            hooks_configured=hooks_ok,
            config_digest=cfg_dig,
            ask_commands_covered=ask_covered,
            present_files=files,
        )

    def adapt_hook_event(
        self,
        raw_event: Mapping[str, object],
        *,
        context: HarnessCaptureContext,
    ) -> AdaptedCaptureEvent:
        insp = (
            None
            if context.expected_config_digest is not None
            else self.inspect_checkout_config(context.checkout_root)
        )
        return adapt_harness_event(
            raw_event,
            harness_id=self.HARNESS_ID,
            context=context,
            event_kind_map=_HOOK_EVENT_KIND_MAP,
            os_=self._os,
            inspect_fn=insp,
        )

    def read_scoped_transcript(
        self,
        transcript_path: Path,
        *,
        context: HarnessCaptureContext,
        allowed_roots: Sequence[Path],
        start_sequence: int = 1,
    ) -> TranscriptReadResult:
        insp = (
            None
            if context.expected_config_digest is not None
            else self.inspect_checkout_config(context.checkout_root)
        )
        return read_scoped_transcript_file(
            transcript_path,
            harness_id=self.HARNESS_ID,
            context=context,
            allowed_roots=allowed_roots,
            event_kind_map=CLAUDE_EVENT_KIND_MAP,
            os_=self._os,
            inspect_fn=insp,
            start_sequence=start_sequence,
        )


__all__ = ["CLAUDE_EVENT_KIND_MAP", "ClaudeCodeCaptureAdapter"]
