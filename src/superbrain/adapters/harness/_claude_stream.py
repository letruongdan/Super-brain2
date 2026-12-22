"""Strict Claude stream-json output parsing and scratch persistence helpers (SP4-0)."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from superbrain.adapters.harness._scratch_pin import (
    MAX_REVIEW_OUTPUT_BYTES,
    PinnedScratchDir,
    is_reparse_or_symlink,
    physical_id_from_open_fd,
    strict_json_loads,
)
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError
from superbrain.ports.os import PhysicalObjectId

_ALLOWED_CLAUDE_BLOCK_TYPES = frozenset({"text", "thinking", "redacted_thinking"})
_ALLOWED_CLAUDE_TOP_TYPES = frozenset({"system", "assistant", "result", "rate_limit_event"})
_ALLOWED_CLAUDE_POST_INIT_SYSTEM_SUBTYPES = frozenset({"thinking_tokens"})


def _claude_content_is_valid_and_tool_free(content: object) -> bool:
    if content is None:
        return True
    if not isinstance(content, list):
        return False
    for block in content:
        if not isinstance(block, Mapping):
            return False
        btype = block.get("type")
        if not isinstance(btype, str) or btype not in _ALLOWED_CLAUDE_BLOCK_TYPES:
            return False
    return True


def _claude_result_counts_server_tools(result: Mapping[str, object]) -> bool:
    """True if the result's own accounting counts a server-side tool request (empty or null counts none)."""
    usage, per_model = result.get("usage") or {}, result.get("modelUsage") or {}
    if not isinstance(usage, Mapping) or not isinstance(per_model, Mapping):
        return True
    server = usage.get("server_tool_use") or {}
    if not isinstance(server, Mapping) or any(server.values()):
        return True
    return any(not isinstance(m, Mapping) or bool(m.get("webSearchRequests")) for m in per_model.values())


def _extract_claude_text_blocks(content: object, out: list[str]) -> None:
    if not isinstance(content, list):
        return
    for block in content:
        if isinstance(block, Mapping) and block.get("type") == "text":
            txt = block.get("text")
            if isinstance(txt, str):
                out.append(txt)


def parse_claude_stream_json_response(
    raw_stdout: str,
    rc: int | None,
    timed_out: bool,
    *,
    expected_model: str | None = None,
) -> dict[str, object] | None:
    """Strictly validate single-turn tool-free Claude ``stream-json`` NDJSON stdout."""
    if rc != 0 or timed_out:
        return None
    init_events: list[dict[str, object]] = []
    terminal_results: list[dict[str, object]] = []
    assistant_texts: list[str] = []
    parsed_events = 0
    saw_terminal_result = False
    for raw_line in raw_stdout.split("\n"):  # not splitlines(): U+2028 is legal inside a JSON string
        line = raw_line.strip()
        if not line:
            continue
        if saw_terminal_result:
            return None
        try:
            evt = strict_json_loads(line)
        except (ValueError, RecursionError):
            return None
        if not isinstance(evt, dict):
            return None
        parsed_events += 1
        evt_type = evt.get("type")
        if not isinstance(evt_type, str) or evt_type not in _ALLOWED_CLAUDE_TOP_TYPES:
            return None
        subtype = evt.get("subtype")
        if subtype is not None and not isinstance(subtype, str):
            return None
        if not _claude_content_is_valid_and_tool_free(evt.get("content")):
            return None
        msg = evt.get("message")
        if msg is not None and not isinstance(msg, Mapping):
            return None
        if isinstance(msg, Mapping) and not _claude_content_is_valid_and_tool_free(msg.get("content")):
            return None
        if evt_type == "system":
            if subtype == "init":
                if init_events or saw_terminal_result:
                    return None
                init_events.append(evt)
            elif (
                isinstance(subtype, str)
                and subtype in _ALLOWED_CLAUDE_POST_INIT_SYSTEM_SUBTYPES
                and init_events
                and not saw_terminal_result
            ):
                continue
            else:
                return None
        elif evt_type == "assistant":
            if not init_events or saw_terminal_result:
                return None
            if isinstance(msg, Mapping):
                _extract_claude_text_blocks(msg.get("content"), assistant_texts)
            _extract_claude_text_blocks(evt.get("content"), assistant_texts)
        elif evt_type == "rate_limit_event":  # usage limit notice of a direct Anthropic account
            if not init_events:
                return None
        elif evt_type == "result":
            if not init_events or saw_terminal_result:
                return None
            saw_terminal_result = True
            terminal_results.append(evt)
    if parsed_events == 0 or len(init_events) != 1 or len(terminal_results) != 1:
        return None
    init_evt = init_events[0]
    init_tools = init_evt.get("tools")
    init_mcps = init_evt.get("mcp_servers")
    if not isinstance(init_tools, list) or len(init_tools) != 0:
        return None
    if not isinstance(init_mcps, list) or len(init_mcps) != 0:
        return None
    if expected_model is not None and "model" in init_evt:
        if not isinstance(init_evt["model"], str) or init_evt["model"].strip() != expected_model:
            return None
    loaded = terminal_results[0]
    if loaded.get("subtype") != "success" or loaded.get("is_error") is not False:
        return None
    num_turns = loaded.get("num_turns")
    if type(num_turns) is not int or num_turns < 1:
        return None
    if "permission_denials" in loaded:
        denials = loaded["permission_denials"]
        if not isinstance(denials, list) or len(denials) != 0:
            return None
    if "subagent_stats" in loaded:
        sub_stats = loaded["subagent_stats"]
        if not isinstance(sub_stats, Mapping):
            return None
        spawned = sub_stats.get("spawned")
        if type(spawned) is not int or spawned != 0:
            return None
    if _claude_result_counts_server_tools(loaded):
        return None
    result_text = loaded.get("result")
    if not isinstance(result_text, str) or not result_text.strip():
        return None
    if not assistant_texts or not "".join(assistant_texts).strip():
        return None
    if re.sub(r"\s+", "", "".join(assistant_texts)) != re.sub(r"\s+", "", result_text):
        return None
    return loaded


@dataclass(frozen=True)
class PersistedClaudeStreamOutput:
    """Verified scratch-pinned Claude ``stream-json`` persistence receipt."""

    result_text: str
    payload_bytes: bytes
    payload_sha256: str
    file_physical_id: PhysicalObjectId


def _write_all_bytes(fd: int, payload: bytes) -> None:
    view = memoryview(payload)
    written = 0
    while written < len(payload):
        step = os.write(fd, view[written:])
        if step <= 0:
            raise OSError("short os.write on review_output.json")
        written += step


def _extract_review_output_json_bytes(result_text: str) -> bytes | None:
    """Unwrap raw ``skill_review_output_v1`` JSON object (with optional ```json fences) when present."""
    stripped = result_text.strip()
    if stripped.startswith("```"):
        lines = stripped.split("\n")
        if len(lines) >= 3 and lines[-1].strip() == "```":
            stripped = "\n".join(lines[1:-1]).strip()
    if not stripped.startswith("{"):
        return None
    try:
        obj = strict_json_loads(stripped)
    except (ValueError, TypeError, BrainError):
        return None
    if isinstance(obj, Mapping) and obj.get("schema_version") == "skill_review_output_v1":
        return json.dumps(dict(obj), ensure_ascii=False, allow_nan=False).encode("utf-8")
    return None


def persist_claude_stream_output_under_pin(
    raw_stdout: str,
    rc: int | None,
    timed_out: bool,
    *,
    scratch_pin: PinnedScratchDir,
    candidate_output: Path,
    expected_model: str | None = None,
) -> PersistedClaudeStreamOutput | None:
    """Validate Claude ``stream-json`` stdout, persist exclusively, and verify read-back parity."""
    parsed = parse_claude_stream_json_response(
        raw_stdout,
        rc,
        timed_out,
        expected_model=expected_model,
    )
    if parsed is None:
        return None
    result_text = str(parsed["result"])
    try:
        unwrapped = _extract_review_output_json_bytes(result_text)
        payload_bytes = (
            unwrapped
            if unwrapped is not None
            else json.dumps({"result": result_text}, ensure_ascii=False, allow_nan=False).encode("utf-8")
        )
    except (ValueError, TypeError, UnicodeEncodeError):
        return None
    if len(payload_bytes) > MAX_REVIEW_OUTPUT_BYTES:
        return None
    if (
        candidate_output.name != "review_output.json"
        or not scratch_pin.verify_path_matches(candidate_output.parent)
        or is_reparse_or_symlink(candidate_output)
    ):
        return None
    expected_sha = digest_bytes(payload_bytes)
    created_phys: PhysicalObjectId | None = None
    try:
        fd = os.open(candidate_output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        try:
            created_phys = physical_id_from_open_fd(fd, candidate_output)
            _write_all_bytes(fd, payload_bytes)
        finally:
            os.close(fd)
        file_phys, read_back = scratch_pin.read_regular_child_verified("review_output.json", candidate_output)
    except (OSError, BrainError):
        if created_phys is not None:
            scratch_pin.delete_regular_child("review_output.json", expected_physical_id=created_phys)
        return None
    if file_phys != created_phys or read_back != payload_bytes or digest_bytes(read_back) != expected_sha:
        scratch_pin.delete_regular_child("review_output.json", expected_physical_id=created_phys)
        return None
    return PersistedClaudeStreamOutput(
        result_text=result_text,
        payload_bytes=payload_bytes,
        payload_sha256=expected_sha,
        file_physical_id=file_phys,
    )


__all__ = [
    "PersistedClaudeStreamOutput",
    "parse_claude_stream_json_response",
    "persist_claude_stream_output_under_pin",
]
