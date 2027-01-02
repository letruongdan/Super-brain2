"""One session id for what the hooks of a host session record and what its agent submits (spec 7.4).

An agent is not told its own session id, so the id it declares cannot be compared with the one the hooks see. The hook
(Claude Code) or the MCP shim (every other tool) puts ``hook-session.<digest>`` into ``submit_episode``: the digest
is the one the hooks already store as ``session_ref``. The host's own id never leaves the process that read it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from superbrain.core.canonical import digest_bytes
from superbrain.core.harnesses import CONNECTABLE_HARNESSES

_PREFIX = "hook-session."
_DECLARED = re.compile(r"hook-session\.([0-9a-f]{64})")


# The harnesses whose hooks queue events for the brain.
HOOK_HARNESSES = CONNECTABLE_HARNESSES
_STREAM = re.compile(rf"hook-(?:{'|'.join(CONNECTABLE_HARNESSES)})-[0-9a-f]{{16}}")


_EVENT = re.compile(r"ev-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def hook_producer_stream(harness_id: str, repo_id: str, checkout_id: str) -> str:
    """The one event stream the hooks of a harness write for a connected checkout."""
    return hook_stream_name(harness_id, f"{harness_id}:{repo_id}:{checkout_id}")


def hook_stream_name(harness_id: str, scope_seed: str) -> str:
    return f"hook-{harness_id}-{digest_bytes(scope_seed.encode()).removeprefix('sha256:')[:16]}"


def is_name_made_by_brain(value: str) -> bool:
    """Whether the whole value is a stream name or an event id that a hook made: it looks random, it is no secret."""
    return _STREAM.fullmatch(value) is not None or _EVENT.fullmatch(value) is not None


def hook_session_ref(harness_id: str, checkout: object, raw_session_id: str) -> str:
    return digest_bytes(f"hook-session:{harness_id}:{checkout}:{raw_session_id}".encode())


def declared_session_id(session_ref: str) -> str:
    """``session_ref`` in the form ``submit_episode`` accepts as ``session_id``."""
    return _PREFIX + session_ref.removeprefix("sha256:")


def declared_session_ref(session_id: str) -> str | None:
    """The ``session_ref`` behind an id made by ``declared_session_id``; ``None`` for an id the agent chose."""
    found = _DECLARED.fullmatch(session_id)
    return None if found is None else f"sha256:{found.group(1)}"


def codex_session_id(meta: object) -> str | None:
    """The id Codex attaches to an MCP call, the same one its hooks get as ``session_id``."""
    if not isinstance(meta, Mapping):
        return None
    turn = meta.get("x-codex-turn-metadata")
    for found in (turn.get("session_id") if isinstance(turn, Mapping) else None, meta.get("sessionId")):
        if isinstance(found, str) and found:
            return found
    return None


# Where these tools put the id of their session in the ``_meta`` of an MCP call (seen in OpenCode 2.6.7 and agy 1.6.7).
_META_SESSION_KEYS = {
    "opencode": "ai.opencode/sessionID",
    "antigravity": "antigravity.google/conversation_id",
}


def meta_session(meta: object) -> tuple[str, str] | None:
    """``(harness, id)`` of the host session an MCP call comes from; ``None`` when the host does not say."""
    if isinstance(meta, Mapping):
        for harness, key in _META_SESSION_KEYS.items():
            found = meta.get(key)
            if isinstance(found, str) and found:
                return harness, found
    raw = codex_session_id(meta)
    return None if raw is None else ("codex", raw)


__all__ = [
    "HOOK_HARNESSES",
    "codex_session_id",
    "declared_session_id",
    "declared_session_ref",
    "hook_producer_stream",
    "hook_session_ref",
    "hook_stream_name",
    "meta_session",
]
