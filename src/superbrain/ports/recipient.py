"""Identity of the model a harness talks to; re-exported by ``ports.continuity``.

A capture hook loads this in every process it starts, so it imports only the small core leaves.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from superbrain.core._kernel_base import require_opaque_id, require_sha256_digest
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue


def _invalid() -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, "invalid input")


def _require_digest_or_unknown(value: object) -> str:
    if value == "unknown":
        return "unknown"
    require_sha256_digest(value)
    assert isinstance(value, str)
    return value


@dataclass(frozen=True)
class RecipientProfile:
    """Verified or partial recipient identity tuple defining a ``SessionSegment``."""

    harness_id: str
    provider_endpoint_digest: str
    model_config_digest: str
    account_digest: str

    def __post_init__(self) -> None:
        if self.harness_id != "unknown":
            require_opaque_id(self.harness_id, label="harness_id")
        _require_digest_or_unknown(self.provider_endpoint_digest)
        _require_digest_or_unknown(self.model_config_digest)
        _require_digest_or_unknown(self.account_digest)

    @property
    def is_complete(self) -> bool:
        return "unknown" not in (
            self.harness_id,
            self.provider_endpoint_digest,
            self.model_config_digest,
            self.account_digest,
        )

    def segment_key(self) -> tuple[str, str, str, str]:
        return (
            self.harness_id,
            self.provider_endpoint_digest,
            self.model_config_digest,
            self.account_digest,
        )

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "account_digest": self.account_digest,
            "harness_id": self.harness_id,
            "model_config_digest": self.model_config_digest,
            "provider_endpoint_digest": self.provider_endpoint_digest,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> RecipientProfile:
        expected = {"harness_id", "provider_endpoint_digest", "model_config_digest", "account_digest"}
        if not isinstance(raw, Mapping) or set(raw) != expected:
            raise _invalid()
        return cls(
            harness_id=str(raw["harness_id"]),
            provider_endpoint_digest=str(raw["provider_endpoint_digest"]),
            model_config_digest=str(raw["model_config_digest"]),
            account_digest=str(raw["account_digest"]),
        )
