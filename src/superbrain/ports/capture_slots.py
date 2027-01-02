"""Slot-derived capture identities shared by the hook (outbox fallback) and the daemon (gap replay rule)."""

from __future__ import annotations

import re

from superbrain.core.canonical import digest_bytes

__all__ = [
    "HOOK_FACT_KEYS", "HOOK_FALLBACK_REASONS", "HOOK_TIME_KEY", "MODEL_REQUEST_KIND", "READABLE_TOOLS",
    "SWITCHED_OFF", "fallback_gap_id", "is_hook_fallback", "is_legacy_fallback_gap", "switched_off_gap_id",
]

HOOK_FACT_KEYS: frozenset[str] = frozenset({"call_ref", "cwd_ref", "edit_inside"})
"""What the hook of a readable tool adds to ``source_metadata`` about a shell command or a file edit."""
HOOK_FALLBACK_REASONS = frozenset({"hook_timeout", "outbox_full", "privacy_rejected"})
"""Why a hook leaves a gap where its event should be."""
HOOK_TIME_KEY = "hook_at"
"""In ``source_metadata``: when the hook ran, where ``recorded_at`` is the time the host sent."""
READABLE_TOOLS = ("claude-code", "opencode", "antigravity")
"""The tools of which it was checked that their notifications say how a command ended."""
MODEL_REQUEST_KIND = "model_request"
"""The numbers of one model request. It is no work of a session, so whoever reads work must leave it out."""


def fallback_gap_id(producer_stream: str, sequence: int) -> str:
    """Gap id derived from the slot, so every fallback for one slot names the same gap (hook/daemon contract)."""
    slot = (producer_stream + "\n" + str(sequence)).encode()
    return "gap-" + digest_bytes(slot)[7:39]


SWITCHED_OFF = "policy_disabled"
"""Reason of the gap that stands for an event recorded while the owner had capture off."""


def switched_off_gap_id(producer_stream: str, sequence: int) -> str:
    """Gap id of a place whose event was dropped because capture was off; gap ids are unique in the whole store."""
    return "off-" + fallback_gap_id(producer_stream, sequence).removeprefix("gap-")


# What binaries before the slot-derived id (up to 4e33772) commit for a hook fallback: ``f"gap-{new_id()}"`` (UUIDv7)
# with the hook's own fallback reasons. Data in any other shape is a producer gap the upgrade rule must not touch.
_LEGACY_FALLBACK_ID = re.compile(r"gap-[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
_LEGACY_FALLBACK_REASONS = frozenset({"hook_timeout", "outbox_full"})


def is_legacy_fallback_gap(gap_id: str, reason: str) -> bool:
    """True when a stored producer gap has the shape an earlier binary's hook fallback committed."""
    return reason in _LEGACY_FALLBACK_REASONS and _LEGACY_FALLBACK_ID.fullmatch(gap_id) is not None


def is_hook_fallback(gap_id: str, reason: str, producer_stream: str, sequence: int) -> bool:
    """The gap stands for the event of this very place, which the hook could not be sure to have written."""
    if gap_id == fallback_gap_id(producer_stream, sequence):
        return reason in HOOK_FALLBACK_REASONS
    return is_legacy_fallback_gap(gap_id, reason)
