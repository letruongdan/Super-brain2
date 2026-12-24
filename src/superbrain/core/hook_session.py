"""One session id for what the hooks of a host session record and what its agent submits (spec 7.4).

An agent is not told its own session id, so the id it declares cannot be compared with the one the hooks see. The hook
(Claude Code) or the MCP shim (Codex) therefore puts ``hook-session.<digest>`` into ``submit_episode``, where the digest
is the one the hooks already store as ``session_ref``. The host's own id never leaves the process that read it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from superbrain.core.canonical import digest_bytes

_PREFIX = "hook-session."
_DECLARED = re.compile(r"hook-session\.([0-9a-f]{64})")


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


__all__ = ["codex_session_id", "declared_session_id", "declared_session_ref", "hook_session_ref"]
