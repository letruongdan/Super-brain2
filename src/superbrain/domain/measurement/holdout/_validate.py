"""Fail-closed primitive and request-digest validators for SP6 holdout models and simulator."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Protocol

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
    active_or_none = lifecycle_value in (None, "active")
    ok_map = {
        "show": delivered and is_lesson and excl_none and active_or_none,
        "holdout": (not delivered) and is_lesson and excl_none and in_denominator and active_or_none,
        "excluded_always_show": delivered and not in_denominator and (kind_value == "handoff" or not excl_none)
        and active_or_none,
        "not_eligible_skill": kind_value == "skill" and delivered and excl_none and not in_denominator
        and active_or_none,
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


class _HasValue(Protocol):
    @property
    def value(self) -> str: ...


class _AssignmentLike(Protocol):
    @property
    def ref(self) -> object: ...
    @property
    def policy_version(self) -> str: ...
    @property
    def in_denominator(self) -> bool: ...
    @property
    def carryover_detected(self) -> bool: ...
    @property
    def focal_selected(self) -> bool: ...
    @property
    def arm(self) -> _HasValue: ...


def validate_delivery_envelope(
    *, mode_value: str, policy_mode_value: str, policy_version: str, in_denominator: bool,
    carryover_detected: bool, focal_lesson_ref: object | None, assignments: Sequence[_AssignmentLike],
) -> None:
    """Validate envelope-level consistency between ``DeliveryHoldoutRecord`` and its ``assignments``."""
    refs = [a.ref for a in assignments]
    if len(set(refs)) != len(refs):
        raise BrainError(ErrorCode.INVALID_INPUT, "duplicate lesson_ref in delivery assignments")
    if any(a.policy_version != policy_version for a in assignments):
        raise BrainError(ErrorCode.INVALID_INPUT, "assignment policy_version mismatch with delivery record")
    if in_denominator != any(a.in_denominator for a in assignments):
        raise BrainError(ErrorCode.INVALID_INPUT, "delivery in_denominator mismatch with assignments")
    if carryover_detected != any(a.carryover_detected for a in assignments):
        raise BrainError(ErrorCode.INVALID_INPUT, "delivery carryover_detected mismatch with assignments")
    if mode_value == "discover" or policy_mode_value == "option_ii_independent_per_lesson":
        if focal_lesson_ref is not None or any(a.focal_selected for a in assignments):
            raise BrainError(ErrorCode.INVALID_INPUT, "focal_lesson_ref forbidden in discover or option_ii")
        return
    denom_items = [a for a in assignments if a.in_denominator]
    holdout_items = [a for a in assignments if a.arm.value == "holdout"]
    focal_items = [a for a in assignments if a.focal_selected]
    if len(denom_items) > 1 or len(holdout_items) > 1 or len(focal_items) > 1:
        raise BrainError(ErrorCode.INVALID_INPUT, "option_i allows at most one focal randomized assignment")
    if denom_items and not denom_items[0].focal_selected:
        raise BrainError(ErrorCode.INVALID_INPUT, "option_i denominator assignment must be focal_selected")
    if focal_items and (focal_lesson_ref != focal_items[0].ref or not focal_items[0].in_denominator):
        raise BrainError(ErrorCode.INVALID_INPUT, "option_i focal_lesson_ref mismatch with focal_selected assignment")
