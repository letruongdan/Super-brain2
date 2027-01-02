"""Fault-free adapter translation bridge for ``superbrain.composition.hook_entry`` (SP2-5)."""

from __future__ import annotations

import contextlib
import json
import math
import os
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from superbrain.adapters.harness.agent_events import AgentCaptureAdapter
    from superbrain.adapters.harness.claude_code import ClaudeCodeCaptureAdapter
    from superbrain.adapters.harness.codex import CodexCaptureAdapter

from superbrain.adapters.harness._common import (
    AdapterCaptureStatus,
    HarnessCaptureContext,
    strip_forbidden_client_keys,
    verify_checkout_containment,
)
from superbrain.core._kernel_workspace import FilterPolicy
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.hook_session import (
    HOOK_HARNESSES,
    declared_session_id,
    hook_producer_stream,
    hook_session_ref,
    hook_stream_name,
)
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.capture import (
    CaptureEventRecord,
    ProducerCaptureGap,
    clone_json_mapping,
    freeze_json_mapping,
    require_iso_utc_timestamp,
)
from superbrain.ports.capture_slots import HOOK_TIME_KEY
from superbrain.ports.os import OsAdapters

_RAW_SESSION_KEYS: tuple[str, ...] = (
    "raw_session_id",
    "session_id",
    "sessionId",
    "conversation_id",
    "thread_id",
    "thread-id",
)
SESSION_MARK, ROOT_MARK = "[session]", "[session above]"
"""Two marks, so that two commands that differ only in the id stay different."""
_STRIPPED_HOOK_KEYS: frozenset[str] = frozenset({*_RAW_SESSION_KEYS, "session_ref"})
_NATIVE_ID_KEYS: tuple[str, ...] = (
    "tool_use_id",
    "prompt_id",
    "call_id",
    "turn_id",
    "turn-id",
    "item_id",
    "message_id",
    "id",
)
_ENVELOPE_OR_ROUTING_KEYS: frozenset[str] = frozenset(
    {
        "record_kind",
        "event_id",
        "sequence",
        "recorded_at",
        "observed_at",
        "timestamp",
        "created_at",
        "producer_stream",
        "harness_id",
        "event_name",
        "hook_event_name",
        "event_type",
        "type",
        "event",
        "kind",
        "cwd",
        "transcript_path",
        "channel_kind",
        "recipient",
        "model_call",
        "payload",
        *_STRIPPED_HOOK_KEYS,
    }
)
INVALID_EVENT_FIELDS = "invalid_event_fields"
"""``skip_code`` of an event the brain collects but cannot record, for example because it is too large."""
_SHELL_TOOLS = frozenset({"Bash", "PowerShell"})
_PREPARE_TOOL = "mcp__super-brain__prepare_task"  # the server name the bootstrap writes to ``.mcp.json``
_SUBMIT_TOOL = "mcp__super-brain__submit_episode"
_EDIT_PATHS = {"Edit": "file_path", "Write": "file_path", "NotebookEdit": "notebook_path"}


def _call_facts(
    parsed: Mapping[str, Any], event_name: str | None, *, session_ref: str, checkout: Path, os_: OsAdapters
) -> dict[str, JsonValue]:
    """What the privacy filter would hide but a reader needs: which call a command result belongs to, whether two
    commands ran in the same directory, and whether an edit landed in the checkout. No name or path is kept."""
    tool, call = parsed.get("tool_name"), parsed.get("tool_use_id")
    if not isinstance(tool, str) or not isinstance(call, str) or not call:
        return {}

    def ref(what: str, value: str) -> str:
        return digest_bytes(canonical_json([what, session_ref, value]))

    if tool in _SHELL_TOOLS:
        cwd = os.path.normcase(os.path.normpath(str(parsed.get("cwd"))))
        return {"call_ref": ref("call", call), "cwd_ref": ref("cwd", cwd)}
    if tool in _EDIT_PATHS and event_name == "PostToolUse":
        tool_input = parsed.get("tool_input")
        path = tool_input.get(_EDIT_PATHS[tool]) if isinstance(tool_input, Mapping) else None
        return {"call_ref": ref("call", call), "edit_inside": verify_checkout_containment(path, checkout, os_)}
    return {}


def _session_answer(
    parsed: Mapping[str, Any], event_name: str | None, *, harness_id: str, session_ref: str
) -> bytes | None:
    """What the hook prints so that Claude Code submits an episode under the session the hooks record.

    ``prepare_task`` tells the agent the id, so that its ``submit_episode`` can carry it from the start: in auto mode
    Claude Code refuses a call whose input a hook changed. An id that is missing or different is still filled in. Only
    ``session_id`` changes, and no permission decision is given, so the user is asked as before. Codex accepts a changed
    input only together with an approval of the call; there the MCP shim fills the id in.
    """
    tool, tool_input = parsed.get("tool_name"), parsed.get("tool_input")
    if harness_id != "claude-code" or event_name != "PreToolUse" or not isinstance(tool_input, Mapping):
        return None
    declared = declared_session_id(session_ref)
    answer: dict[str, Any] = {"hookEventName": event_name}
    if tool == _PREPARE_TOOL:
        answer["additionalContext"] = (
            f'The super-brain id of this session is "{declared}". Pass exactly this value as session_id in every'
            " submit_episode call of this session."
        )
    elif tool == _SUBMIT_TOOL and tool_input.get("session_id") != declared:
        answer["updatedInput"] = {**tool_input, "session_id": declared}
    else:
        return None
    return json.dumps({"hookSpecificOutput": answer}).encode("ascii")


@dataclass(frozen=True)
class PreparedNativeHook:
    """Validated host hook plan ready to materialize inside ``OutboxSpool.enqueue_hook_event`` or direct return."""

    producer_stream: str
    raw_session_id: str | None
    explicit_sequence: int | None
    explicit_event_id: str | None
    dedup_key: str | None
    fallback_recorded_at: str
    skip_code: str | None
    build_record: Callable[[int, str, str], CaptureEventRecord | ProducerCaptureGap] | None
    answer: bytes | None = None
    """What the host is to read on stdout, whether or not the event itself can be kept."""
    is_gap: bool = False


def _extract_raw_session_id(parsed: Mapping[str, Any], kwarg_raw_sid: str | None) -> str | None:
    candidates: list[str] = []
    if isinstance(kwarg_raw_sid, str) and kwarg_raw_sid:
        candidates.append(kwarg_raw_sid)
    for key in _RAW_SESSION_KEYS:
        val = parsed.get(key)
        if val is not None:
            if not isinstance(val, str):
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
            if val:
                candidates.append(val)
    if not candidates:
        return None
    if len(set(candidates)) > 1:
        raise BrainError(ErrorCode.INVALID_INPUT, "ambiguous raw session identifier")
    return candidates[0]


def _without_session(value: JsonValue, raw_session_id: str, mark: str) -> JsonValue:
    """``value`` with the host's session id taken out of its words; Claude Code writes it into its own notes."""
    if isinstance(value, str):
        return value.replace(raw_session_id, mark)
    if isinstance(value, Mapping):
        return {
            key.replace(raw_session_id, mark): _without_session(item, raw_session_id, mark)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_without_session(item, raw_session_id, mark) for item in value]
    return value


def _hidden_as_unknown(facts: dict[str, JsonValue], ids: Iterable[object] = ()) -> dict[str, JsonValue]:
    """The privacy filter hides some long model names; the stored fact then says ``unknown``, not a mask.

    So does a model name that holds one of ``ids``: it is the only word of the host among the facts.
    """
    if any(isinstance(sid, str) and sid and sid in str(facts.get("model")) for sid in ids):
        facts = {**facts, "model": "unknown"}
    from superbrain.application.privacy import PrivacyFilter

    kept = PrivacyFilter().apply(facts, FilterPolicy(manual_submission=True)).value
    assert isinstance(kept, Mapping)
    return {key: value if kept.get(key) == value else "unknown" for key, value in facts.items()}


def _strip_recursive(value: object) -> object:
    cleaned = strip_forbidden_client_keys(value)
    if isinstance(cleaned, dict):
        return {k: _strip_recursive(v) for k, v in cleaned.items() if k not in _STRIPPED_HOOK_KEYS}
    if isinstance(cleaned, list):
        return [_strip_recursive(item) for item in cleaned]
    return cleaned


_EVENT_NAME_KEYS = ("event_name", "hook_event_name", "event_type", "type", "event", "kind")


def _resolve_event_name(parsed: Mapping[str, Any]) -> str | None:
    for key in _EVENT_NAME_KEYS:
        val = parsed.get(key)
        if isinstance(val, str) and val:
            return val
    return None


_HOST_TIME_KEYS = ("recorded_at", "observed_at", "timestamp", "created_at")


def _hook_time(os_: OsAdapters) -> str:
    return os_.clock.now().astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _resolve_recorded_at(parsed: Mapping[str, Any], os_: OsAdapters) -> str:
    for key in _HOST_TIME_KEYS:
        val = parsed.get(key)
        if val is None:
            continue
        if isinstance(val, str):
            try:
                return require_iso_utc_timestamp(val)
            except BrainError:
                try:
                    dt_val = datetime.fromisoformat(val.replace("Z", "+00:00"))
                    if dt_val.tzinfo is None:
                        dt_val = dt_val.replace(tzinfo=UTC)
                    return dt_val.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
                except ValueError as err:
                    raise BrainError(ErrorCode.INVALID_INPUT, "invalid input") from err
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            epoch_val = float(val)
            if not math.isfinite(epoch_val):
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
            try:
                dt_epoch = datetime.fromtimestamp(epoch_val, tz=UTC)
                return dt_epoch.isoformat(timespec="microseconds").replace("+00:00", "Z")
            except (ValueError, OverflowError, OSError) as err:
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid input") from err
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    return _hook_time(os_)


def _extract_native_payload(parsed: Mapping[str, Any], event_name: str | None) -> object:
    if "payload" in parsed:
        return _strip_recursive(parsed["payload"])
    body: dict[str, object] = {}
    for k, v in parsed.items():
        if not isinstance(k, str) or k in _ENVELOPE_OR_ROUTING_KEYS:
            continue
        body[k] = _strip_recursive(v)
    if not body and event_name is not None:
        body["hook_event"] = event_name
    return _strip_recursive(body)


def _compute_dedup_key(
    parsed: Mapping[str, Any],
    *,
    harness_id: str,
    producer_stream: str,
    event_name: str | None,
    session_ref: str,
    explicit_event_id: str | None,
) -> str | None:
    if explicit_event_id is not None:
        return digest_bytes(canonical_json({"k": "event_id", "s": producer_stream, "v": explicit_event_id}))
    for id_key in _NATIVE_ID_KEYS:
        val = parsed.get(id_key)
        if isinstance(val, (str, int)) and not isinstance(val, bool) and str(val):
            return digest_bytes(
                canonical_json(
                    {
                        "k": "native_id",
                        "f": id_key,
                        "h": harness_id,
                        "s": producer_stream,
                        "e": event_name or "",
                        "sr": session_ref,
                        "v": str(val),
                    }
                )
            )
    return None


def prepare_native_hook(
    parsed: Mapping[str, Any],
    *,
    os_: OsAdapters,
    default_harness_id: str | None = None,
    checkout_root: Path | None = None,
    profile_path: Path | None = None,
    producer_stream: str | None = None,
    sequence: int | None = None,
    raw_session_id: str | None = None,
    monotonic_ns: Callable[[], int] = time.monotonic_ns,
    deadline_ns: int | None = None,
) -> PreparedNativeHook:
    """Validate host context/scope and prepare an adapter builder for the hook payload of a connected tool."""
    sent = parsed
    raw_hid = default_harness_id or parsed.get("harness_id")
    if raw_hid not in HOOK_HARNESSES:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    harness_id = str(raw_hid)
    facts: dict[str, JsonValue] = {}
    root_sid = parsed.get("rootConversationId") if harness_id == "antigravity" else None  # of the session above
    if harness_id == "codex":
        from superbrain.adapters.harness.codex import MODEL_REQUEST_EVENT, reduce_model_request

        # under any of the names: another field must not make it pass as an event that is stored whole
        if MODEL_REQUEST_EVENT in [parsed.get(key) for key in _EVENT_NAME_KEYS]:
            parsed, facts = reduce_model_request(parsed)
            facts = _hidden_as_unknown(facts)
    elif harness_id == "claude-code":
        from superbrain.adapters.harness.claude_usage import STOP_EVENT, reduce_stop

        if STOP_EVENT in [parsed.get(key) for key in _EVENT_NAME_KEYS]:
            parsed, facts = reduce_stop(
                parsed, os_=os_, hide=_hidden_as_unknown, monotonic_ns=monotonic_ns, deadline_ns=deadline_ns)
    else:
        from superbrain.adapters.harness.agent_events import AGENT_TRANSLATORS
        from superbrain.adapters.harness.agent_usage import (
            OPENCODE_REQUEST,
            STOP_EVENT,
            reduce_antigravity_stop,
            reduce_opencode_request,
        )

        given = parsed.get("event")
        event = given if isinstance(given, Mapping) else {}
        ids = (event.get("sessionID"), event.get("parentID"), parsed.get("conversationId"), root_sid)
        if harness_id == "opencode" and parsed.get("hook") == OPENCODE_REQUEST:
            parsed, facts = reduce_opencode_request(parsed)
            facts = _hidden_as_unknown(facts, ids)
        elif harness_id == "antigravity" and parsed.get("hookEventName") == STOP_EVENT:
            parsed, facts = reduce_antigravity_stop(
                parsed, os_=os_, hide=lambda request: _hidden_as_unknown(request, ids))
        elif (translated := AGENT_TRANSLATORS[harness_id](parsed)) is not None:
            parsed = translated
        else:
            return PreparedNativeHook(
                "", None, None, None, None, _resolve_recorded_at({}, os_), "unsupported_event", None)

    if parsed is not sent and all(parsed.get(key) is None for key in _HOST_TIME_KEYS):
        # what was made from the notification keeps few of its fields, but the time decides whether capture was on
        for key in _HOST_TIME_KEYS:
            with contextlib.suppress(BrainError):
                if sent.get(key) is not None:
                    parsed = {**parsed, "timestamp": _resolve_recorded_at({key: sent[key]}, os_)}
                    break

    repo_id = "unknown"
    checkout_id = "unknown"
    resolved_checkout = checkout_root
    session_checkout: Path | None = None  # the profile's own spelling, which is all the MCP shim knows
    if profile_path is not None:
        from superbrain.adapters.os.daemon_config import read_client_profile

        profile = read_client_profile(profile_path, os_)
        if profile.workspace is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        repo_id = profile.workspace.expected_workspace_id
        checkout_id = profile.workspace.expected_checkout_id
        session_checkout = profile.workspace.checkout_path
        if resolved_checkout is None:
            resolved_checkout = profile.workspace.checkout_path
        else:
            from superbrain.adapters.os.workspaces import physical_checkout

            p_chk = physical_checkout(str(resolved_checkout)).checkout_path
            p_prof = physical_checkout(str(profile.workspace.checkout_path)).checkout_path
            if p_chk != p_prof:
                raise BrainError(ErrorCode.IDENTITY_MISMATCH, "identity mismatch")

    if resolved_checkout is None:
        raw_cwd = parsed.get("cwd")
        if not isinstance(raw_cwd, str) or not raw_cwd:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        resolved_checkout = Path(raw_cwd)

    os_.paths.reject_unsafe_path(str(resolved_checkout))
    os_.paths.reject_links(resolved_checkout)

    eff_raw_sid = _extract_raw_session_id(parsed, raw_session_id)
    known_sids = [(sid, mark) for sid, mark in ((eff_raw_sid, SESSION_MARK), (root_sid, ROOT_MARK))
                  if isinstance(sid, str) and sid]
    sid_token = eff_raw_sid if eff_raw_sid is not None else "anonymous"
    session_ref = hook_session_ref(harness_id, session_checkout or resolved_checkout, sid_token)

    raw_stream = parsed.get("producer_stream")
    if isinstance(producer_stream, str) and producer_stream:
        eff_stream = producer_stream
    elif isinstance(raw_stream, str) and raw_stream:
        eff_stream = raw_stream
    else:
        if repo_id != "unknown" and checkout_id != "unknown":
            eff_stream = hook_producer_stream(harness_id, repo_id, checkout_id)
        else:
            from superbrain.adapters.os.workspaces import physical_checkout

            phys = physical_checkout(str(resolved_checkout)).checkout_path
            eff_stream = hook_stream_name(harness_id, f"{harness_id}:{os.path.normcase(os.fspath(phys))}")

    raw_ev_name = _resolve_event_name(parsed)
    recorded_at_default = _resolve_recorded_at(parsed, os_)
    raw_seq_val = parsed.get("sequence")
    explicit_seq: int | None = sequence if sequence is not None else (
        raw_seq_val if type(raw_seq_val) is int else None
    )
    raw_ev_id = parsed.get("event_id")
    if raw_ev_id is not None and not (isinstance(raw_ev_id, str) and raw_ev_id):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    explicit_ev_id = str(raw_ev_id) if isinstance(raw_ev_id, str) else None

    hook_base: dict[str, Any] = {str(k): v for k, v in parsed.items() if k not in _STRIPPED_HOOK_KEYS}
    if "event_name" not in hook_base and raw_ev_name is not None:
        hook_base["event_name"] = raw_ev_name
    if parsed.get("record_kind") != "capture_gap":
        hook_base["payload"] = _extract_native_payload(parsed, raw_ev_name)
    if "channel_kind" not in hook_base:
        hook_base["channel_kind"] = "local_capture"

    adapter: ClaudeCodeCaptureAdapter | CodexCaptureAdapter | AgentCaptureAdapter
    if harness_id == "claude-code":
        from superbrain.adapters.harness.claude_code import ClaudeCodeCaptureAdapter

        adapter = ClaudeCodeCaptureAdapter(os_)
    elif harness_id != "codex":
        from superbrain.adapters.harness.agent_events import AgentCaptureAdapter

        adapter = AgentCaptureAdapter(harness_id, os_)
    else:
        from superbrain.adapters.harness.codex import CodexCaptureAdapter

        adapter = CodexCaptureAdapter(os_)
    ctx = HarnessCaptureContext(
        checkout_root=resolved_checkout,
        repo_id=repo_id,
        checkout_id=checkout_id,
        producer_stream=eff_stream,
        session_ref=session_ref,
    )

    # Hosts pass ``transcript_path`` under their own data directory, outside the checkout. The hook event on stdin is
    # the observation; only the two reducers of a ``Stop`` read the file, for numbers.

    dedup_key = _compute_dedup_key(
        parsed,
        harness_id=harness_id,
        producer_stream=eff_stream,
        event_name=raw_ev_name,
        session_ref=session_ref,
        explicit_event_id=explicit_ev_id,
    )

    answer = None
    if eff_raw_sid is not None:
        answer = _session_answer(parsed, raw_ev_name, harness_id=harness_id, session_ref=session_ref)
    if harness_id != "codex" and eff_raw_sid is not None:
        facts |= _call_facts(parsed, raw_ev_name, session_ref=session_ref, checkout=resolved_checkout, os_=os_)

    if any(parsed.get(key) is not None for key in _HOST_TIME_KEYS):  # the record then carries the time of the host
        facts = {**facts, HOOK_TIME_KEY: _hook_time(os_)}

    def _build(seq_val: int, ev_id_val: str, rec_at_val: str) -> CaptureEventRecord | ProducerCaptureGap:
        candidate = dict(hook_base)
        candidate["sequence"] = seq_val
        candidate["event_id"] = ev_id_val
        candidate["recorded_at"] = rec_at_val
        adapted = adapter.adapt_hook_event(candidate, context=ctx)
        if adapted.status is AdapterCaptureStatus.WORKSPACE_MISMATCH:
            raise BrainError(ErrorCode.IDENTITY_MISMATCH, "identity mismatch")
        if adapted.status is not AdapterCaptureStatus.OK or adapted.record is None:
            raise BrainError(ErrorCode.INVALID_INPUT, adapted.reason or adapted.status.value)
        record = adapted.record
        if not isinstance(record, CaptureEventRecord):
            return record
        if known_sids:
            # only what was said: an event or stream named after the session is still refused by the privacy gate
            payload: JsonValue = clone_json_mapping(record.payload)
            for sid, mark in known_sids:
                payload = _without_session(payload, sid, mark)
            assert isinstance(payload, dict)
            record = replace(record, payload=freeze_json_mapping(payload))
        return replace(record, source_metadata={**record.source_metadata, **facts}) if facts else record

    # Probe once synchronously for status errors (WORKSPACE_MISMATCH, unsupported_event, etc.) when seq unknown
    probe_seq = explicit_seq if explicit_seq is not None else 1
    probe_id = explicit_ev_id if explicit_ev_id is not None else f"ev-probe-{new_id()}"
    candidate_probe = dict(hook_base)
    candidate_probe["sequence"] = probe_seq
    candidate_probe["event_id"] = probe_id
    candidate_probe["recorded_at"] = recorded_at_default
    probe_res = adapter.adapt_hook_event(candidate_probe, context=ctx)
    if probe_res.status is AdapterCaptureStatus.WORKSPACE_MISMATCH:
        raise BrainError(ErrorCode.IDENTITY_MISMATCH, "identity mismatch")
    if probe_res.status is not AdapterCaptureStatus.OK or probe_res.record is None:
        return PreparedNativeHook(
            eff_stream,
            eff_raw_sid,
            explicit_seq,
            explicit_ev_id,
            dedup_key,
            recorded_at_default,
            probe_res.reason or probe_res.status.value,
            None,
            answer,
        )

    return PreparedNativeHook(
        producer_stream=eff_stream,
        raw_session_id=eff_raw_sid,
        explicit_sequence=explicit_seq,
        explicit_event_id=explicit_ev_id,
        dedup_key=dedup_key,
        fallback_recorded_at=recorded_at_default,
        skip_code=None,
        build_record=_build,
        answer=answer,
        is_gap=parsed.get("record_kind") == "capture_gap",
    )


def adapt_native_hook_payload(
    parsed: Mapping[str, Any],
    *,
    os_: OsAdapters,
    default_harness_id: str | None = None,
    checkout_root: Path | None = None,
    profile_path: Path | None = None,
    producer_stream: str | None = None,
    sequence: int | None = None,
    raw_session_id: str | None = None,
) -> tuple[CaptureEventRecord | ProducerCaptureGap | None, str | None, str | None]:
    """Translate the hook JSON of a connected tool via its adapter; fail closed on mismatch."""
    prep = prepare_native_hook(
        parsed,
        os_=os_,
        default_harness_id=default_harness_id,
        checkout_root=checkout_root,
        profile_path=profile_path,
        producer_stream=producer_stream,
        sequence=sequence,
        raw_session_id=raw_session_id,
    )
    if prep.build_record is None:
        return None, prep.raw_session_id, prep.skip_code or "unavailable"
    seq = prep.explicit_sequence if prep.explicit_sequence is not None else 1
    ev_id = prep.explicit_event_id if prep.explicit_event_id is not None else f"ev-{new_id()}"
    rec = prep.build_record(seq, ev_id, prep.fallback_recorded_at)
    return rec, prep.raw_session_id, None


__all__ = ["INVALID_EVENT_FIELDS", "PreparedNativeHook", "adapt_native_hook_payload", "prepare_native_hook"]
