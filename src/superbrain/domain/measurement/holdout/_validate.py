"""Fail-closed primitive and request-digest validators for SP6 holdout models and simulator."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import fields
from enum import StrEnum
from typing import Protocol

from superbrain.core.canonical import canonical_json, digest_bytes, validate_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import IDEMPOTENCY_KEY_RE

MAX_PEEK_COUNT = 10**1000


def require_peek_int(value: object, *, label: str = "peek_count") -> int:
    """Validate positive int bounded by ``MAX_PEEK_COUNT`` (safe for CPython int-to-str limit)."""
    if type(value) is not int or not (1 <= value <= MAX_PEEK_COUNT):
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {label}")
    return value


def require_str_keys(raw: object, *, label: str = "object") -> None:
    """Reject non-mapping inputs and non-``str`` keys before set-based key comparisons."""
    if not isinstance(raw, Mapping) or any(type(k) is not str for k in raw):
        raise BrainError(ErrorCode.INVALID_INPUT, f"non-str key rejected in {label}")


def require_nominal_alpha(value: object, *, label: str = "nominal_alpha") -> float:
    """Validate finite strict open-interval ``(0.0, 1.0)`` significance level (incl. subnormals)."""
    alpha = require_probability(value, label=label)
    if not (0.0 < alpha < 1.0):
        raise BrainError(ErrorCode.INVALID_INPUT, f"{label} must lie in (0, 1)")
    return alpha


def validate_peeking_fields(
    peek_count: int, allowed_peeks: int, planned_n_per_arm: int, stopped_early: bool,
    spent: bool, adj_alpha: float | None, planned_look_alphas: tuple[float, ...] | None,
) -> tuple[float | None, tuple[float, ...] | None]:
    """Validate ``PeekingContext`` primitive fields and optional pinned look-alpha schedule."""
    require_peek_int(peek_count, label="peek_count")
    require_peek_int(allowed_peeks, label="allowed_peeks")
    require_peek_int(planned_n_per_arm, label="planned_n_per_arm")
    require_bool(stopped_early, label="stopped_early_on_significance")
    require_bool(spent, label="sequential_alpha_spent")
    norm_adj: float | None = None
    if adj_alpha is not None:
        norm_adj = require_probability(adj_alpha, label="sequential_adjusted_alpha")
        if not (0.0 < norm_adj < 1.0):
            raise BrainError(ErrorCode.INVALID_INPUT, "sequential_adjusted_alpha must lie in (0, 1)")
    norm_plan: tuple[float, ...] | None = None
    if planned_look_alphas is not None:
        if not isinstance(planned_look_alphas, tuple) or not (1 <= len(planned_look_alphas) <= 1024):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid planned_look_alphas")
        vals: list[float] = []
        for idx, item in enumerate(planned_look_alphas):
            p = require_probability(item, label=f"planned_look_alphas[{idx}]")
            if not (0.0 < p < 1.0):
                raise BrainError(ErrorCode.INVALID_INPUT, "planned_look_alphas entries must lie in (0, 1)")
            vals.append(p)
        norm_plan = tuple(vals)
    return norm_adj, norm_plan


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


def deterministic_unit_float(seed: int, policy_version: str, domain: str, key_payload: JsonValue) -> float:
    """Return a deterministic uniform float in ``[0.0, 1.0)`` via SHA-256 over canonical JSON."""
    if type(seed) is not int:
        raise BrainError(ErrorCode.INVALID_INPUT, "seed must be strict int")
    payload: dict[str, JsonValue] = {
        "seed": seed, "policy_version": policy_version, "domain": domain, "key": key_payload,
    }
    validate_json(payload, reject_floats=True)
    return (int.from_bytes(hashlib.sha256(canonical_json(payload)).digest()[:8], "big") >> 11) / float(1 << 53)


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
        if policy_mode_value == "option_ii_independent_per_lesson" and any(
            a.arm.value == "show" and not a.in_denominator for a in assignments
        ):
            raise BrainError(ErrorCode.INVALID_INPUT, "option_ii eligible show must be in_denominator")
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


def validate_focal_strategy(focal_strategy: object, prepare_mode_value: str, policy_mode_value: str) -> None:
    """Reject ``focal_strategy`` outside Option (i) work deliveries/observations."""
    if focal_strategy is not None and (
        prepare_mode_value == "discover" or policy_mode_value != "option_i_focal_per_task"
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, "focal_strategy only valid in Option (i) work mode")


def require_attrs(obj: object, validator: Callable[[object], object], *names: str) -> None:
    for name in names:
        validator(getattr(obj, name))


def require_enums(*pairs: tuple[object, type[StrEnum]]) -> None:
    for value, enum_cls in pairs:
        if type(value) is not enum_cls:
            raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {enum_cls.__name__}")


def to_json_value(value: object, *, round_floats: int | None = None) -> JsonValue:
    """Recursively encode domain dataclasses, enums, and tuples into canonical ``JsonValue``s."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return round(value, round_floats) if round_floats is not None else value
    if isinstance(value, StrEnum):
        return value.value
    if hasattr(value, "to_dict"):
        return value.to_dict()  # type: ignore[no-any-return]
    if isinstance(value, (tuple, list)):
        return [to_json_value(item, round_floats=round_floats) for item in value]
    if isinstance(value, Mapping):
        return {str(k): to_json_value(v, round_floats=round_floats) for k, v in value.items()}
    raise BrainError(ErrorCode.INVALID_INPUT, "unsupported type for JSON serialization")


def dataclass_to_dict(
    instance: object, *, exclude: frozenset[str] = frozenset(), rename: Mapping[str, str] | None = None,
    round_floats: int | None = None,
) -> dict[str, JsonValue]:
    rn = rename or {}
    return {rn.get(f.name, f.name): to_json_value(getattr(instance, f.name), round_floats=round_floats)
            for f in fields(instance) if f.name not in exclude}  # type: ignore[arg-type]


class _DictMixin:
    def to_dict(self) -> dict[str, JsonValue]:
        return dataclass_to_dict(self)
