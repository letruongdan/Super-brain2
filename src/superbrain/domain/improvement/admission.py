"""Pure SP4-1 domain helpers: constants, OpaqueId wire session_ref, W2 signal detection & fallback mapping."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

from superbrain.core._kernel_base import require_opaque_id, require_sha256_digest
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports._skill_review_store import (
    MAX_REVIEW_WINDOWS_PER_TASK as MAX_REVIEW_WINDOWS_PER_TASK,
)
from superbrain.ports._skill_review_store import (
    canonical_event_order_key as canonical_event_order_key,
)
from superbrain.ports.capture import CaptureEventRecord

SKILL_REVIEW_JOB_KIND = "skill_review"
REVIEW_OUTPUT_VERSION = "skill_review_output_v1"
MAX_REVIEW_PROMPT_BYTES = 32_768
DEFAULT_RECEIPT_MAX_AGE_S = 604_800
DEFAULT_OBSERVER_CHANNEL_ID = "sp4-o9-local-observer-v1"

_QUALIFYING_W2_EVENT_KINDS: frozenset[str] = frozenset({"error_fixed", "user_correction"})
_QUALIFYING_W2_SIGNALS: frozenset[str] = frozenset({"error_fixed", "user_correction", "user_corrected"})

_WIRE_REASON_MAP: dict[str, tuple[str, bool]] = {
    "blocked_by_policy": ("blocked_by_policy", True),
    "post_session_review_disabled": ("flag_disabled", False),
    "flag_disabled": ("flag_disabled", False),
    "profile_unverified": ("profile_unverified", False),
    "no_eligible_material": ("no_valid_recipient", False),
    "no_eligible_recipient": ("no_valid_recipient", False),
    "no_valid_recipient": ("no_valid_recipient", False),
    "source_unavailable": ("no_valid_recipient", False),
    "outbound_empty": ("no_valid_recipient", False),
    "quota_exhausted": ("quota_exhausted", False),
    "accounting_locked": ("accounting_locked", False),
    "policy_read_failed": ("accounting_locked", False),
}


def utc_day_for(ts: datetime) -> str:
    """Return canonical UTC calendar date ``YYYY-MM-DD`` for daily quota bucketing."""
    if ts.tzinfo is None or ts.utcoffset() is None:
        raise BrainError(ErrorCode.INVALID_INPUT, "expected timezone-aware datetime")
    return ts.astimezone(UTC).strftime("%Y-%m-%d")


def session_ref_wire_id(session_ref: str) -> str:
    """Convert an internal ``sha256:<hex>`` session_ref into a schema-valid ``OpaqueId`` for ``SkillReviewSeam``."""
    if not isinstance(session_ref, str) or not session_ref:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid session_ref")
    if session_ref.startswith("sha256:"):
        require_sha256_digest(session_ref)
        return "sha256-" + session_ref[7:]
    return require_opaque_id(session_ref, label="session_ref")


def map_fallback_reason_to_wire(reason: str) -> tuple[str, bool]:
    """Map internal fallback reason codes onto ``schemas/mcp-tools-v2.json#/$defs/SkillReviewSeam``."""
    mapped = _WIRE_REASON_MAP.get(reason)
    if mapped is not None:
        return mapped
    return ("accounting_locked", False)


def _mapping_has_w2_signal(data: Mapping[str, object]) -> bool:
    raw_sig = data.get("signal")
    if isinstance(raw_sig, str) and raw_sig in _QUALIFYING_W2_SIGNALS:
        return True
    for bool_key in ("error_fixed", "user_correction", "user_corrected"):
        if data.get(bool_key) is True:
            return True
    return False


def has_w2_qualifying_signal(new_events: Sequence[CaptureEventRecord]) -> bool:
    """Return True iff at least one event in ``set(W2) - set(W1)`` carries an error-fixed or user-correction signal."""
    for ev in new_events:
        if ev.kind in _QUALIFYING_W2_EVENT_KINDS:
            return True
        if _mapping_has_w2_signal(ev.payload):
            return True
        if _mapping_has_w2_signal(ev.source_metadata):
            return True
    return False


__all__ = [
    "DEFAULT_OBSERVER_CHANNEL_ID",
    "DEFAULT_RECEIPT_MAX_AGE_S",
    "MAX_REVIEW_PROMPT_BYTES",
    "MAX_REVIEW_WINDOWS_PER_TASK",
    "REVIEW_OUTPUT_VERSION",
    "SKILL_REVIEW_JOB_KIND",
    "canonical_event_order_key",
    "has_w2_qualifying_signal",
    "map_fallback_reason_to_wire",
    "session_ref_wire_id",
    "utc_day_for",
]
