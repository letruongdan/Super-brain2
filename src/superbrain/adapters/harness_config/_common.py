"""Shared validation helpers for harness config mergers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue

__all__ = ["check_clean_text", "digest_json_value", "holds_key", "invalid_config", "revision_conflict"]


def invalid_config(message: str = "invalid input") -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, message)


def revision_conflict(message: str = "revision conflict") -> BrainError:
    return BrainError(ErrorCode.REVISION_CONFLICT, message)


def check_clean_text(text: str | None) -> str:
    """Validate optional config file text, rejecting UTF-8 BOM and NUL bytes."""
    if text is None:
        return ""
    if not isinstance(text, str):
        raise invalid_config()
    if text.startswith("\ufeff") or "\x00" in text:
        raise invalid_config()
    return text


def digest_json_value(value: JsonValue) -> str:
    """Compute canonical SHA-256 digest of a JSON-compatible slice value."""
    return digest_bytes(canonical_json(value))


def holds_key(earlier: object, key_path: Sequence[str]) -> bool:
    """Whether the settings before the change had ``key_path``: then its container is the user's, also when empty."""
    for part in key_path:
        if not isinstance(earlier, Mapping) or part not in earlier:
            return False
        earlier = earlier[part]
    return True
