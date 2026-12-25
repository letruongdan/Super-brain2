"""Codex checkout-scoped capture & transcript adapter (SP2-5)."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from superbrain.adapters.harness._checkout_config import compute_checkout_config_digest
from superbrain.adapters.harness._common import (
    AdaptedCaptureEvent,
    HarnessCaptureContext,
    HarnessConfigInspection,
    TranscriptReadResult,
    adapt_harness_event,
    read_scoped_transcript_file,
)
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.capture_slots import MODEL_REQUEST_KIND
from superbrain.ports.os import OsAdapters

CODEX_EVENT_KIND_MAP: dict[str, str] = {
    "UserPromptSubmit": "user_prompt",
    "PreToolUse": "tool_use",
    "PostToolUse": "command_result",
    "Stop": "session_end",
    "SubagentStop": "subagent_stop",
    "Notification": "notification",
    "SessionStart": "session_resumed",
    "SessionEnd": "session_ended",
    "user_prompt": "user_prompt",
    "user_message": "user_message",
    "command_started": "command_started",
    "command_completed": "command_result",
    "command_result": "command_result",
    "agent_turn_end": "assistant_response",
    "agent-turn-complete": "assistant_response",
    "assistant_response": "assistant_response",
    "session_start": "session_resumed",
    "session_end": "session_end",
    "session_ended": "session_ended",
    "session_resumed": "session_resumed",
}

# Only the hook knows this event: a transcript line is not reduced by ``reduce_model_request``.
MODEL_REQUEST_EVENT = "PostModelRequest"
_HOOK_EVENT_KIND_MAP = {**CODEX_EVENT_KIND_MAP, MODEL_REQUEST_EVENT: MODEL_REQUEST_KIND}
_COUNTS = (
    "input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens", "reasoning_output_tokens",
    "total_tokens",
)
_MAX_COUNT = 2**53 - 1  # above it, a reader of JSON may round
# The privacy filter hides a long word after "token", so this text must not have one.
_MODEL_REQUEST_NOTE = "One model request of the host. The numbers are in source_metadata."


def _count(value: object) -> int | None:
    return value if type(value) is int and 0 <= value <= _MAX_COUNT else None


def _word(value: object, form: str) -> str:
    return value if isinstance(value, str) and re.fullmatch(form, value) else "unknown"


def reduce_model_request(raw: Mapping[str, object]) -> tuple[dict[str, object], dict[str, JsonValue]]:
    """The notification with nothing in it but what the hook needs, and the facts to store (SP6 step 3).

    Every other field is gone from here on. Requests of a turn share its ``turn_id``, so the hook tells them apart by
    ``usage_ref``. A sub-agent and a review run in a thread of their own but belong to ``session_id``.
    """
    session, request, attempt = raw.get("session_id"), raw.get("request_id"), _count(raw.get("attempt_number"))
    usage_ref = None
    if isinstance(session, str) and session and isinstance(request, str) and request and attempt is not None:
        usage_ref = digest_bytes(canonical_json([session, request, attempt]))
    agent, usage, model = raw.get("agent_id"), raw.get("token_usage"), raw.get("model")
    if isinstance(agent, str) and agent:
        thread_kind = "subagent"
    else:
        thread_kind = "main" if session and raw.get("thread_id") == session else "other_thread"
    counts = usage if isinstance(usage, Mapping) else {}
    facts: dict[str, JsonValue] = {
        "usage_ref": usage_ref,
        "model": _word(model.removesuffix("[1m]") if isinstance(model, str) else None, r"[a-z0-9.-]{1,64}"),
        "request_kind": _word(raw.get("kind"), r"[a-z_]{1,32}"),
        "request_status": _word(raw.get("status"), r"[a-z_]{1,32}"),
        "attempt_number": attempt,
        "thread_kind": thread_kind,
        **{name: _count(counts.get(name)) for name in _COUNTS},
    }
    kept = {"hook_event_name": MODEL_REQUEST_EVENT, "cwd": raw.get("cwd"), "session_id": session, "id": usage_ref,
            "payload": {"note": _MODEL_REQUEST_NOTE}}
    return kept, facts


class CodexCaptureAdapter:
    """Capture adapter for Codex checkout-scoped hooks, TOML config and transcripts."""

    HARNESS_ID = "codex"

    def __init__(self, os_: OsAdapters) -> None:
        self._os = os_

    def inspect_checkout_config(self, checkout_root: Path) -> HarnessConfigInspection:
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
            event_kind_map=CODEX_EVENT_KIND_MAP,
            os_=self._os,
            inspect_fn=insp,
            start_sequence=start_sequence,
        )


__all__ = ["CODEX_EVENT_KIND_MAP", "MODEL_REQUEST_EVENT", "CodexCaptureAdapter", "reduce_model_request"]
