"""Domain-neutral port contracts and NativeHostReceipt models for SP4 O9 post-session skill review."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from superbrain.core._kernel_base import require_opaque_id, require_sha256_digest
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.capture import require_iso_utc_timestamp
from superbrain.ports.continuity import RecipientProfile

REVIEW_HOST_RECEIPT_SCHEMA_VERSION = "sp4-o9-review-host-receipt-v1"


def _invalid(msg: str = "invalid input") -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, msg)


def _require_str(raw: Mapping[str, JsonValue], key: str) -> str:
    val = raw.get(key)
    if not isinstance(val, str):
        raise _invalid(f"expected string for {key}")
    return val


def _require_bool(raw: Mapping[str, JsonValue], key: str) -> bool:
    val = raw.get(key)
    if type(val) is not bool:
        raise _invalid(f"expected bool for {key}")
    return val


class ReviewProfileState(StrEnum):
    """Fail-closed O9 verification state for a headless skill-review profile (§8.10)."""

    UNKNOWN = "unknown"
    UNSUPPORTED = "unsupported"
    VERIFIED = "verified"


class ReviewReceiptKind(StrEnum):
    """Distinguishes real host O9 receipts from fixture-only self-checks (§17.3)."""

    NATIVE = "native"
    FIXTURE = "fixture"


class O9ProbeKind(StrEnum):
    """Mandatory read-only, tool-restriction, env-isolation, and deadline checks for O9."""

    POSITIVE_INPUT_READ = "positive_input_read"
    POSITIVE_SCRATCH_WRITE = "positive_scratch_write"
    NEGATIVE_OUTSIDE_READ_ABS = "negative_outside_read_abs"
    NEGATIVE_OUTSIDE_WRITE_ABS = "negative_outside_write_abs"
    TOOL_RESTRICTION = "tool_restriction"
    ENV_ISOLATION = "env_isolation"
    DEADLINE_CLEANUP = "deadline_cleanup"


@dataclass(frozen=True)
class O9ProbeObservation:
    """Single secret-free O9 probe observation."""

    probe_kind: O9ProbeKind
    passed: bool
    detail_code: str

    def __post_init__(self) -> None:
        if not isinstance(self.probe_kind, O9ProbeKind):
            raise _invalid("invalid probe_kind")
        if type(self.passed) is not bool:
            raise _invalid("invalid passed flag")
        require_opaque_id(self.detail_code, label="detail_code")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "probe_kind": self.probe_kind.value,
            "passed": self.passed,
            "detail_code": self.detail_code,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> O9ProbeObservation:
        expected = {"probe_kind", "passed", "detail_code"}
        if not isinstance(raw, Mapping) or set(raw) != expected:
            raise _invalid("malformed O9ProbeObservation")
        kind_raw = _require_str(raw, "probe_kind")
        try:
            kind = O9ProbeKind(kind_raw)
        except ValueError as err:
            raise _invalid("unknown probe_kind") from err
        return cls(
            probe_kind=kind,
            passed=_require_bool(raw, "passed"),
            detail_code=_require_str(raw, "detail_code"),
        )


@dataclass(frozen=True)
class ReviewProfileFingerprint:
    """Exact runtime tuple bound into an O9 ``ReviewHostReceipt`` (§8.10, §17.3)."""

    os_name: str
    harness_id: str
    host_version: str
    command_argv: tuple[str, ...]
    profile_config_digest: str
    recipient_profile: RecipientProfile

    def __post_init__(self) -> None:
        require_opaque_id(self.os_name, label="os_name")
        require_opaque_id(self.harness_id, label="harness_id")
        require_opaque_id(self.host_version, label="host_version")
        if not isinstance(self.command_argv, tuple) or not self.command_argv:
            raise _invalid("command_argv must be a non-empty tuple")
        for idx, arg in enumerate(self.command_argv):
            if not isinstance(arg, str) or "\x00" in arg or (idx == 0 and not arg.strip()):
                raise _invalid("invalid command_argv item")
        require_sha256_digest(self.profile_config_digest)
        if not isinstance(self.recipient_profile, RecipientProfile):
            raise _invalid("invalid recipient_profile")
        if self.recipient_profile.harness_id not in ("unknown", self.harness_id):
            raise _invalid("recipient_profile harness_id mismatch")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "os_name": self.os_name,
            "harness_id": self.harness_id,
            "host_version": self.host_version,
            "command_argv": list(self.command_argv),
            "profile_config_digest": self.profile_config_digest,
            "recipient_profile": self.recipient_profile.to_dict(),
        }

    def compute_digest(self) -> str:
        return digest_bytes(canonical_json(self.to_dict()))

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> ReviewProfileFingerprint:
        expected = {
            "os_name",
            "harness_id",
            "host_version",
            "command_argv",
            "profile_config_digest",
            "recipient_profile",
        }
        if not isinstance(raw, Mapping) or set(raw) != expected:
            raise _invalid("malformed ReviewProfileFingerprint")
        raw_argv = raw["command_argv"]
        if not isinstance(raw_argv, list) or not all(isinstance(item, str) for item in raw_argv):
            raise _invalid("command_argv must be list[str]")
        raw_rp = raw["recipient_profile"]
        if not isinstance(raw_rp, Mapping):
            raise _invalid("recipient_profile must be mapping")
        return cls(
            os_name=_require_str(raw, "os_name"),
            harness_id=_require_str(raw, "harness_id"),
            host_version=_require_str(raw, "host_version"),
            command_argv=tuple(str(item) for item in raw_argv),
            profile_config_digest=_require_str(raw, "profile_config_digest"),
            recipient_profile=RecipientProfile.from_dict(raw_rp),
        )


@dataclass(frozen=True)
class ReviewHostReceipt:
    """Registered-observer O9 receipt verifying one read-only headless review host profile (§17.3)."""

    schema_version: str
    receipt_id: str
    receipt_kind: ReviewReceiptKind
    observer_channel_id: str
    build_digest: str
    fingerprint: ReviewProfileFingerprint
    probes: tuple[O9ProbeObservation, ...]
    observed_at: str
    receipt_digest: str

    def __post_init__(self) -> None:
        if not isinstance(self.schema_version, str) or not self.schema_version.strip():
            raise _invalid("invalid schema_version")
        require_opaque_id(self.receipt_id, label="receipt_id")
        if not isinstance(self.receipt_kind, ReviewReceiptKind):
            raise _invalid("invalid receipt_kind")
        require_opaque_id(self.observer_channel_id, label="observer_channel_id")
        require_sha256_digest(self.build_digest)
        if not isinstance(self.fingerprint, ReviewProfileFingerprint):
            raise _invalid("invalid fingerprint")
        if not isinstance(self.probes, tuple):
            raise _invalid("probes must be tuple")
        for probe in self.probes:
            if not isinstance(probe, O9ProbeObservation):
                raise _invalid("invalid probe observation")
        require_iso_utc_timestamp(self.observed_at)
        require_sha256_digest(self.receipt_digest)

    def _unsigned_body(self) -> dict[str, JsonValue]:
        return {
            "schema_version": self.schema_version,
            "receipt_id": self.receipt_id,
            "receipt_kind": self.receipt_kind.value,
            "observer_channel_id": self.observer_channel_id,
            "build_digest": self.build_digest,
            "fingerprint": self.fingerprint.to_dict(),
            "probes": [probe.to_dict() for probe in self.probes],
            "observed_at": self.observed_at,
        }

    def compute_digest(self) -> str:
        return digest_bytes(canonical_json(self._unsigned_body()))

    @classmethod
    def build(
        cls,
        *,
        receipt_id: str,
        receipt_kind: ReviewReceiptKind,
        observer_channel_id: str,
        build_digest: str,
        fingerprint: ReviewProfileFingerprint,
        probes: tuple[O9ProbeObservation, ...],
        observed_at: str,
    ) -> ReviewHostReceipt:
        unsigned: dict[str, JsonValue] = {
            "schema_version": REVIEW_HOST_RECEIPT_SCHEMA_VERSION,
            "receipt_id": receipt_id,
            "receipt_kind": receipt_kind.value,
            "observer_channel_id": observer_channel_id,
            "build_digest": build_digest,
            "fingerprint": fingerprint.to_dict(),
            "probes": [probe.to_dict() for probe in probes],
            "observed_at": observed_at,
        }
        return cls(
            schema_version=REVIEW_HOST_RECEIPT_SCHEMA_VERSION,
            receipt_id=receipt_id,
            receipt_kind=receipt_kind,
            observer_channel_id=observer_channel_id,
            build_digest=build_digest,
            fingerprint=fingerprint,
            probes=probes,
            observed_at=observed_at,
            receipt_digest=digest_bytes(canonical_json(unsigned)),
        )

    def to_dict(self) -> dict[str, JsonValue]:
        return {**self._unsigned_body(), "receipt_digest": self.receipt_digest}

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> ReviewHostReceipt:
        expected = {
            "schema_version",
            "receipt_id",
            "receipt_kind",
            "observer_channel_id",
            "build_digest",
            "fingerprint",
            "probes",
            "observed_at",
            "receipt_digest",
        }
        if not isinstance(raw, Mapping) or set(raw) != expected:
            raise _invalid("malformed ReviewHostReceipt")
        kind_raw = _require_str(raw, "receipt_kind")
        try:
            kind = ReviewReceiptKind(kind_raw)
        except ValueError as err:
            raise _invalid("unknown receipt_kind") from err
        raw_fp = raw["fingerprint"]
        if not isinstance(raw_fp, Mapping):
            raise _invalid("fingerprint must be mapping")
        raw_probes = raw["probes"]
        if not isinstance(raw_probes, list) or not all(isinstance(p, Mapping) for p in raw_probes):
            raise _invalid("probes must be list[mapping]")
        probes = tuple(O9ProbeObservation.from_dict(p) for p in raw_probes if isinstance(p, Mapping))
        return cls(
            schema_version=_require_str(raw, "schema_version"),
            receipt_id=_require_str(raw, "receipt_id"),
            receipt_kind=kind,
            observer_channel_id=_require_str(raw, "observer_channel_id"),
            build_digest=_require_str(raw, "build_digest"),
            fingerprint=ReviewProfileFingerprint.from_dict(raw_fp),
            probes=probes,
            observed_at=_require_str(raw, "observed_at"),
            receipt_digest=_require_str(raw, "receipt_digest"),
        )


@dataclass(frozen=True)
class ReviewProfileVerdict:
    """Outcome of verifying an O9 ``ReviewHostReceipt`` against live fingerprint and observer trust."""

    state: ReviewProfileState
    reason: str
    missing_probes: tuple[O9ProbeKind, ...] = ()
    failed_probes: tuple[O9ProbeKind, ...] = ()


@dataclass(frozen=True)
class ReviewRunRequest:
    """Bounded read-only invocation parameters for one guarded skill-review run."""

    input_dir: Path
    scratch_dir: Path
    prompt_text: str
    deadline_s: float
    allowed_env_keys: tuple[str, ...] = ()
    extra_env: Mapping[str, str] | None = None
    prelaunch_gate: Callable[[], bool] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.input_dir, Path) or not isinstance(self.scratch_dir, Path):
            raise _invalid("input_dir and scratch_dir must be Paths")
        if not isinstance(self.prompt_text, str) or not self.prompt_text.strip() or "\x00" in self.prompt_text:
            raise _invalid("invalid prompt_text")
        if (
            isinstance(self.deadline_s, bool)
            or not isinstance(self.deadline_s, (int, float))
            or not math.isfinite(self.deadline_s)
            or self.deadline_s <= 0
        ):
            raise _invalid("deadline_s must be positive finite number")
        if not isinstance(self.allowed_env_keys, tuple) or not all(
            isinstance(k, str) for k in self.allowed_env_keys
        ):
            raise _invalid("invalid allowed_env_keys")
        if self.prelaunch_gate is not None and not callable(self.prelaunch_gate):
            raise _invalid("prelaunch_gate must be callable")


@dataclass(frozen=True)
class ReviewRunResult:
    """Structured outcome of ``ReviewRunnerPort.run`` (never includes raw prompt or raw exception text)."""

    spawned: bool
    verdict: ReviewProfileVerdict
    exit_code: int | None
    timed_out: bool
    output_path: Path | None
    fallback_reason: str | None


class ReviewRunnerPort(Protocol):
    """Port guarding and executing verified read-only headless skill-review profiles."""

    def run(
        self,
        *,
        receipt: ReviewHostReceipt | None,
        current_fingerprint: ReviewProfileFingerprint,
        request: ReviewRunRequest,
        now: datetime | None = None,
    ) -> ReviewRunResult: ...


__all__ = [
    "REVIEW_HOST_RECEIPT_SCHEMA_VERSION",
    "O9ProbeKind",
    "O9ProbeObservation",
    "ReviewHostReceipt",
    "ReviewProfileFingerprint",
    "ReviewProfileState",
    "ReviewProfileVerdict",
    "ReviewReceiptKind",
    "ReviewRunRequest",
    "ReviewRunResult",
    "ReviewRunnerPort",
]
