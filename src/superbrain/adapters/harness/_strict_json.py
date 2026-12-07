"""Strict bounded JSON loader helpers for SP4-0 config and stream parsing."""

from __future__ import annotations

import json
import math


def _reject_dup_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    obj: dict[str, object] = {}
    for key, val in pairs:
        if key in obj:
            raise ValueError("duplicate JSON object key")
        obj[key] = val
    return obj


_MAX_JSON_INT_DIGITS = 4300


def _reject_oversized_json_int(raw_digits: str) -> int:
    digit_len = len(raw_digits) - (1 if raw_digits.startswith(("-", "+")) else 0)
    if digit_len > _MAX_JSON_INT_DIGITS:
        raise ValueError(f"JSON integer exceeds {_MAX_JSON_INT_DIGITS} digits")
    return int(raw_digits)


def _reject_nonstandard_json_constant(const: str) -> object:
    raise ValueError(f"invalid JSON constant: {const}")


def strict_json_loads(raw_text: str) -> object:
    """Parse JSON rejecting >4300-digit ints, deep nesting, duplicate keys, NaN/Inf, and lone surrogates."""
    try:
        raw_text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("lone surrogate in raw JSON input") from exc
    try:
        parsed = json.loads(
            raw_text,
            object_pairs_hook=_reject_dup_keys,
            parse_constant=_reject_nonstandard_json_constant,
            parse_int=_reject_oversized_json_int,
        )
    except RecursionError as exc:
        raise ValueError("JSON nesting limit exceeded") from exc
    stack: list[object] = [parsed]
    while stack:
        cur = stack.pop()
        if isinstance(cur, float):
            if not math.isfinite(cur):
                raise ValueError("non-finite JSON float")
        elif isinstance(cur, str):
            try:
                cur.encode("utf-8")
            except UnicodeEncodeError as exc:
                raise ValueError("lone surrogate in JSON string") from exc
        elif isinstance(cur, dict):
            stack.extend(cur.keys())
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
    return parsed


__all__ = ["strict_json_loads"]
