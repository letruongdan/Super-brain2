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
