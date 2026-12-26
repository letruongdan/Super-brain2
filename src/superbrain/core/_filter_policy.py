"""Privacy filter policy and the payload it yields; re-exported by ``core._kernel_workspace``.

A capture hook loads this in every process it starts, so it imports only the small core leaves.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from superbrain.core._kernel_base import is_strict_int
from superbrain.core.canonical import validate_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue

DEFAULT_SENSITIVE_KEYS: frozenset[str] = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "api_key",
        "apikey",
        "access_token",
        "refresh_token",
        "bearer",
        "authorization",
        "private_key",
        "client_secret",
        "credential",
        "cookie",
        "set-cookie",
        "session_token",
        "pwd",
        "token",
        "auth_token",
        "x-auth-token",
        "x-api-key",
        "passphrase",
        "passwords",
        "secrets",
        "credentials",
        "cookies",
        "signing_key",
        "encryption_key",
        "master_key",
        "ssh_key",
        "api_token",
        "apitoken",
        "github_token",
        "githubtoken",
    }
)
_PATH_SEPARATORS = re.compile(r"[\\/]+")
_BLOCKED_PATH_COMPONENT = re.compile(r"""(?:[^\s"'<>|()\[\]{},;]|\[(?!!\])[^\s"'<>|()\[\]{},;]+\])+""")


def blocked_path_components(pattern: str) -> tuple[str, ...]:
    """Lowercase components of a blocked path pattern: ``/`` and ``\\`` are one separator, ``.`` is skipped."""
    return tuple(part for part in _PATH_SEPARATORS.split(pattern.lower()) if part and part != ".")


DEFAULT_BLOCKED_PATH_PATTERNS: tuple[str, ...] = (
    ".env",
    ".env.*",
    ".ssh/",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
    ".aws/credentials",
    ".npmrc",
    ".pypirc",
    ".netrc",
    "_netrc",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
)
# ``session_id`` is deliberately absent: session tokens are classic secrets (fix round 2 ruling).
DEFAULT_STRUCTURAL_ID_FIELDS: frozenset[str] = frozenset(
    {
        "id",
        "task_id",
        "delivery_id",
        "assignment_id",
        "outcome_id",
        "episode_id",
        "workspace_id",
        "checkout_id",
        "source_snapshot_id",
        "served_receipt_id",
        "artifact_id",
        "job_id",
        "candidate_lesson_id",
        "digest",
        "revision",
    }
)


def _invalid() -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, "invalid input")


def _require_bool(value: object) -> bool:
    if type(value) is not bool:
        raise _invalid()
    return value


@dataclass(frozen=True)
class FilterPolicy:
    blocked_path_patterns: tuple[str, ...] = DEFAULT_BLOCKED_PATH_PATTERNS
    sensitive_keys: frozenset[str] = DEFAULT_SENSITIVE_KEYS
    entropy_min_length: int = 24
    entropy_min_bits: float = 4.0
    manual_submission: bool = True
    structural_id_fields: frozenset[str] = DEFAULT_STRUCTURAL_ID_FIELDS
    allow_code_tokens: bool = False  # skill and lesson text only: see application/_privacy_code_tokens.py

    def __post_init__(self) -> None:
        for name in ("blocked_path_patterns", "sensitive_keys", "structural_id_fields"):
            values = getattr(self, name)
            expected = tuple if name == "blocked_path_patterns" else frozenset
            if not isinstance(values, expected) or not all(isinstance(v, str) and v for v in values):
                raise _invalid()
        for pattern in self.blocked_path_patterns:
            # Patterns must describe scanner tokens. Literal brackets and token delimiters are unenforceable.
            parts = blocked_path_components(pattern)
            if not parts or any(_BLOCKED_PATH_COMPONENT.fullmatch(part) is None for part in parts):
                raise _invalid()
        if not is_strict_int(self.entropy_min_length) or not (8 <= self.entropy_min_length <= 4096):
            raise _invalid()
        bits = self.entropy_min_bits
        if isinstance(bits, bool) or not isinstance(bits, (int, float)) or not math.isfinite(bits):
            raise _invalid()
        if not (0.0 < float(bits) <= 8.0):
            raise _invalid()
        _require_bool(self.manual_submission)
        _require_bool(self.allow_code_tokens)


@dataclass(frozen=True)
class SafePayload:
    """Filtered payload: canonical JSON, bounded, free of raw secrets, private blocks and blocked paths."""

    value: JsonValue
    redacted_count: int
    stripped_keys_count: int

    def __post_init__(self) -> None:
        validate_json(self.value)
        for count in (self.redacted_count, self.stripped_keys_count):
            if not is_strict_int(count) or count < 0:
                raise _invalid()
