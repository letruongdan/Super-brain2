"""Fail-closed primitive and request-digest validators for SP6 holdout models and simulator."""

from __future__ import annotations

import math
from collections.abc import Sequence

from superbrain.core.canonical import canonical_json, digest_bytes, validate_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import IDEMPOTENCY_KEY_RE


def require_finite_float(value: object, *, label: str = "float") -> float:
    """Validate that ``value`` is an int/float (excluding bool) convertible to finite ``float``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid numeric {label}")
    try:
        result = float(value)
    except OverflowError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, f"non-finite {label}") from exc
    if not math.isfinite(result):
        raise BrainError(ErrorCode.INVALID_INPUT, f"non-finite {label}")
    return result


def require_probability(value: object, *, label: str = "probability") -> float:
    """Validate a finite probability in ``[0.0, 1.0]``."""
    prob = require_finite_float(value, label=label)
    if not (0.0 <= prob <= 1.0):
        raise BrainError(ErrorCode.INVALID_INPUT, f"out-of-range {label}")
    return prob


def require_bool(value: object, *, label: str = "bool") -> bool:
    """Validate strict boolean type."""
    if type(value) is not bool:
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid boolean {label}")
    return value


def require_idempotency_key(value: object) -> str:
    """Validate canonical idempotency key format."""
    if not isinstance(value, str) or IDEMPOTENCY_KEY_RE.fullmatch(value) is None:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid idempotency_key")
    return value


def compute_request_digest_for_fields(
    *,
    mode_value: str,
    task_id: str,
    principal_id: str,
    repo_id: str,
    checkout_id: str,
    candidate_dicts: Sequence[JsonValue],
) -> str:
    """Compute canonical request digest over normalized ``prepare_task`` delivery fields."""
    payload: dict[str, JsonValue] = {
        "mode": mode_value,
        "task_id": task_id,
        "principal_id": principal_id,
        "repo_id": repo_id,
        "checkout_id": checkout_id,
        "candidates": list(candidate_dicts),
    }
    validate_json(payload)
    return digest_bytes(canonical_json(payload))


def validate_candidate_arm_invariants(
    arm_value: str, kind_value: str, delivered: bool, in_denominator: bool,
    excl_none: bool, lifecycle_value: str | None,
) -> None:
    """Validate arm, delivery, denominator, exclusion, and lifecycle invariants on ``CandidateAssignment``."""
    is_lesson = kind_value == "lesson"
    ok_map = {
        "show": delivered and is_lesson and excl_none and lifecycle_value in (None, "active"),
        "holdout": (not delivered) and is_lesson and excl_none and in_denominator
                   and lifecycle_value in (None, "active"),
        "excluded_always_show": delivered and not in_denominator and (kind_value == "handoff" or not excl_none),
        "not_eligible_skill": kind_value == "skill" and delivered and excl_none and not in_denominator,
        "ineligible_inactive": not delivered and not in_denominator,
        "out_of_scope_discover": (
            not in_denominator
            and ((not delivered) or (kind_value == "handoff" and lifecycle_value == "active"))
        ),
    }
    if not ok_map.get(arm_value, False):
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {arm_value} arm invariants")


def validate_delivery_mode_arms(
    mode_value: str, in_denominator: bool, arm_values: Sequence[str]
) -> None:
    """Validate consistency between ``prepare_task_mode``, ``in_denominator``, and assignment arms."""
    if mode_value == "discover":
        if in_denominator or any(av != "out_of_scope_discover" for av in arm_values):
            raise BrainError(ErrorCode.INVALID_INPUT, "discover delivery invalid denominator or arm")
    elif any(av == "out_of_scope_discover" for av in arm_values):
        raise BrainError(ErrorCode.INVALID_INPUT, "work delivery cannot contain out_of_scope_discover arm")
