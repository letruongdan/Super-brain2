"""Task 4c pure kernel types: durable artifact send attempts vs client-declared ReadAcks (C5)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from superbrain.core._json_parse import parse_json
from superbrain.core._kernel_base import (
    Identity,
    ResourceDigest,
    require_non_negative_int,
    require_opaque_id,
    require_positive_int,
    require_sha256_digest,
)
from superbrain.core._kernel_workspace import require_uuid
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue

ARTIFACT_LEVEL_UNKNOWN = "unknown"
_VALID_ARTIFACT_LEVELS: frozenset[str] = frozenset({"L0", "L1", "L2"})
_VALID_STORED_ARTIFACT_LEVELS: frozenset[str] = _VALID_ARTIFACT_LEVELS | {ARTIFACT_LEVEL_UNKNOWN}
_VALID_ARTIFACT_KINDS: frozenset[str] = frozenset({"handoff", "skill", "lesson"})
_VALID_SKILL_READ_MODES: frozenset[str] = frozenset({"delivery", "explicit"})


def _require_artifact_level(value: object) -> str:
    if not isinstance(value, str) or value not in _VALID_ARTIFACT_LEVELS:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    return value


def _require_stored_artifact_level(value: object) -> str:
    if not isinstance(value, str) or value not in _VALID_STORED_ARTIFACT_LEVELS:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    return value


class SendAttemptState(StrEnum):
    """Durable state of an ``artifact_send_attempt`` row (C5:112)."""

    PENDING = "pending"
    UNKNOWN = "unknown"
    SERVED_ONLY = "served_only"


def canonicalize_resource_digests(digests: Sequence[ResourceDigest]) -> tuple[tuple[ResourceDigest, ...], str]:
    """Validate unique-named ``ResourceDigest`` items (`1..1024`), sort by ``name``, and encode canonically."""
    if (
        not isinstance(digests, Sequence)
        or isinstance(digests, (str, bytes))
        or not digests
        or len(digests) > 1024
        or not all(isinstance(item, ResourceDigest) for item in digests)
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    names = [item.name for item in digests]
    if len(set(names)) != len(names):
        raise BrainError(ErrorCode.INVALID_INPUT, "duplicate resource digest name")
    ordered = tuple(sorted(digests, key=lambda item: item.name))
    encoded = canonical_json([item.to_dict() for item in ordered]).decode("utf-8")
    return ordered, encoded


def decode_resource_digests_json(raw_json: str) -> tuple[ResourceDigest, ...]:
    """Decode and verify canonical sorted ``ResourceDigest`` JSON stored in ``store4`` operational tables."""
    if not isinstance(raw_json, str):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "integrity failure")
    try:
        raw_bytes = raw_json.encode("utf-8", errors="strict")
    except UnicodeEncodeError as err:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "integrity failure") from err
    try:
        parsed = parse_json(raw_bytes)
    except BrainError as err:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "integrity failure") from err
    if not isinstance(parsed, list) or not parsed or len(parsed) > 1024:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "integrity failure")
    items: list[ResourceDigest] = []
    for elem in parsed:
        if not isinstance(elem, Mapping):
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "integrity failure")
        try:
            items.append(ResourceDigest.from_dict(elem))
        except BrainError as err:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "integrity failure") from err
    try:
        ordered, expected_json = canonicalize_resource_digests(items)
    except BrainError as err:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "integrity failure") from err
    if tuple(items) != ordered or expected_json != raw_json:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "integrity failure")
    return ordered


def _validate_attempt_skill_meta(
    *,
    artifact_kind: str,
    read_mode: str | None,
    delivery_id: str | None,
    artifact_digest: str | None,
) -> None:
    if not isinstance(artifact_kind, str) or artifact_kind not in _VALID_ARTIFACT_KINDS:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if read_mode is not None and (not isinstance(read_mode, str) or read_mode not in _VALID_SKILL_READ_MODES):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if delivery_id is not None:
        require_opaque_id(delivery_id, label="delivery_id")
    if artifact_digest is not None:
        require_sha256_digest(artifact_digest)


@dataclass(frozen=True)
class ArtifactSendSpec:
    """Immutable subject of one permitted artifact-content send before minting ``send_attempt_id``."""

    logical_result_id: str
    principal_id: str
    task_id: str
    artifact_id: str
    revision: int
    resource_digests: tuple[ResourceDigest, ...]
    level: str = "L1"
    revision_epoch: int = 0
    artifact_kind: str = "handoff"
    read_mode: str | None = None
    delivery_id: str | None = None
    artifact_digest: str | None = None

    def __post_init__(self) -> None:
        require_opaque_id(self.logical_result_id, label="logical_result_id")
        require_opaque_id(self.principal_id, label="principal_id")
        require_opaque_id(self.task_id, label="task_id")
        require_opaque_id(self.artifact_id, label="artifact_id")
        require_positive_int(self.revision)
        if not isinstance(self.resource_digests, tuple):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        ordered, _ = canonicalize_resource_digests(self.resource_digests)
        object.__setattr__(self, "resource_digests", ordered)
        _require_artifact_level(self.level)
        require_non_negative_int(self.revision_epoch)
        _validate_attempt_skill_meta(
            artifact_kind=self.artifact_kind,
            read_mode=self.read_mode,
            delivery_id=self.delivery_id,
            artifact_digest=self.artifact_digest,
        )


@dataclass(frozen=True)
class ArtifactSendAttempt:
    """Durable ``artifact_send_attempt`` row where ``served_receipt_id == send_attempt_id`` (C5:111)."""

    send_attempt_id: str
    logical_result_id: str
    principal_id: str
    task_id: str
    artifact_id: str
    revision: int
    resource_digests: tuple[ResourceDigest, ...]
    state: SendAttemptState
    level: str = "L1"
    revision_epoch: int = 0
    artifact_kind: str = "handoff"
    read_mode: str | None = None
    delivery_id: str | None = None
    artifact_digest: str | None = None

    def __post_init__(self) -> None:
        require_uuid(self.send_attempt_id)
        require_opaque_id(self.logical_result_id, label="logical_result_id")
        require_opaque_id(self.principal_id, label="principal_id")
        require_opaque_id(self.task_id, label="task_id")
        require_opaque_id(self.artifact_id, label="artifact_id")
        require_positive_int(self.revision)
        if not isinstance(self.resource_digests, tuple):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        ordered, _ = canonicalize_resource_digests(self.resource_digests)
        object.__setattr__(self, "resource_digests", ordered)
        if not isinstance(self.state, SendAttemptState):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        _require_stored_artifact_level(self.level)
        require_non_negative_int(self.revision_epoch)
        _validate_attempt_skill_meta(
            artifact_kind=self.artifact_kind,
            read_mode=self.read_mode,
            delivery_id=self.delivery_id,
            artifact_digest=self.artifact_digest,
        )

    @property
    def served_receipt_id(self) -> str:
        """Selected identity (C5:111): ``served_receipt_id == send_attempt_id == artifact_send_attempt.id``."""
        return self.send_attempt_id


def is_verified_l1_send(attempt: ArtifactSendAttempt) -> bool:
    """Return True iff ``attempt`` is a flushed ``SERVED_ONLY`` receipt durably recorded as ``L1``."""
    return (
        isinstance(attempt, ArtifactSendAttempt)
        and attempt.state is SendAttemptState.SERVED_ONLY
        and attempt.level == "L1"
    )


@dataclass(frozen=True)
class SendAttemptCompletion:
    """Internal owner flush-completion proof fenced to exact subject and ``Identity`` (C5:113)."""

    send_attempt_id: str
    logical_result_id: str
    principal_id: str
    task_id: str
    artifact_id: str
    revision: int
    resource_digests: tuple[ResourceDigest, ...]
    identity: Identity
    level: str = "L1"
    revision_epoch: int = 0
    artifact_kind: str = "handoff"
    read_mode: str | None = None
    delivery_id: str | None = None
    artifact_digest: str | None = None

    def __post_init__(self) -> None:
        require_uuid(self.send_attempt_id)
        require_opaque_id(self.logical_result_id, label="logical_result_id")
        require_opaque_id(self.principal_id, label="principal_id")
        require_opaque_id(self.task_id, label="task_id")
        require_opaque_id(self.artifact_id, label="artifact_id")
        require_positive_int(self.revision)
        if not isinstance(self.resource_digests, tuple):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        ordered, _ = canonicalize_resource_digests(self.resource_digests)
        object.__setattr__(self, "resource_digests", ordered)
        if not isinstance(self.identity, Identity):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        _require_stored_artifact_level(self.level)
        require_non_negative_int(self.revision_epoch)
        _validate_attempt_skill_meta(
            artifact_kind=self.artifact_kind,
            read_mode=self.read_mode,
            delivery_id=self.delivery_id,
            artifact_digest=self.artifact_digest,
        )


@dataclass(frozen=True)
class ArtifactReadAck:
    """Durable client-declared ``artifact_read_ack`` row with distinct ``ack_id != served_receipt_id`` (C5:115)."""

    ack_id: str
    served_receipt_id: str
    principal_id: str
    task_id: str
    artifact_id: str
    revision: int
    resource_digests: tuple[ResourceDigest, ...]
    revision_epoch: int = 0

    def __post_init__(self) -> None:
        require_uuid(self.ack_id)
        require_uuid(self.served_receipt_id)
        if self.ack_id == self.served_receipt_id:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "integrity failure")
        require_opaque_id(self.principal_id, label="principal_id")
        require_opaque_id(self.task_id, label="task_id")
        require_opaque_id(self.artifact_id, label="artifact_id")
        require_positive_int(self.revision)
        if not isinstance(self.resource_digests, tuple):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        ordered, _ = canonicalize_resource_digests(self.resource_digests)
        object.__setattr__(self, "resource_digests", ordered)
        require_non_negative_int(self.revision_epoch)


@dataclass(frozen=True)
class ReadAckInput:
    served_receipt_id: str
    task_id: str
    artifact_id: str
    revision_epoch: int
    revision: int
    resource_digests: tuple[ResourceDigest, ...]
    artifact_kind: str | None = None
    artifact_digest: str | None = None

    def __post_init__(self) -> None:
        require_opaque_id(self.served_receipt_id, label="served_receipt_id")
        require_opaque_id(self.task_id, label="task_id")
        require_opaque_id(self.artifact_id, label="artifact_id")
        require_non_negative_int(self.revision_epoch)
        require_positive_int(self.revision)
        if self.artifact_kind is not None and self.artifact_kind not in {"handoff", "skill"}:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        if self.artifact_kind == "skill":
            if self.artifact_digest is None:
                raise BrainError(ErrorCode.INVALID_INPUT, "missing required field")
            require_sha256_digest(self.artifact_digest)
        elif self.artifact_digest is not None:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        if (
            not isinstance(self.resource_digests, tuple)
            or not self.resource_digests
            or len(self.resource_digests) > 1024
            or not all(isinstance(d, ResourceDigest) for d in self.resource_digests)
        ):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        names = [d.name for d in self.resource_digests]
        if len(set(names)) != len(names):
            raise BrainError(ErrorCode.INVALID_INPUT, "duplicate resource digest name")

    def to_dict(self) -> dict[str, JsonValue]:
        out: dict[str, JsonValue] = {
            "served_receipt_id": self.served_receipt_id,
            "task_id": self.task_id,
            "artifact_id": self.artifact_id,
            "revision_epoch": self.revision_epoch,
            "revision": self.revision,
            "resource_digests": [d.to_dict() for d in self.resource_digests],
        }
        if self.artifact_kind is not None:
            out["artifact_kind"] = self.artifact_kind
        if self.artifact_digest is not None:
            out["artifact_digest"] = self.artifact_digest
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> ReadAckInput:
        if not isinstance(raw, Mapping):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        base_required = {
            "served_receipt_id",
            "task_id",
            "artifact_id",
            "revision_epoch",
            "revision",
            "resource_digests",
        }
        keys = set(raw)
        kind = raw.get("artifact_kind")
        if kind == "skill":
            expected = base_required | {"artifact_kind", "artifact_digest"}
            if keys != expected:
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        elif keys not in (base_required, base_required | {"artifact_kind"}):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        elif "artifact_kind" in raw and kind != "handoff":
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        raw_digests = raw["resource_digests"]
        if not isinstance(raw_digests, list):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        digests: list[ResourceDigest] = []
        for item in raw_digests:
            if not isinstance(item, Mapping):
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
            digests.append(ResourceDigest.from_dict(item))
        raw_digest = raw.get("artifact_digest")
        return cls(
            served_receipt_id=require_opaque_id(raw["served_receipt_id"]),
            task_id=require_opaque_id(raw["task_id"]),
            artifact_id=require_opaque_id(raw["artifact_id"], label="artifact_id"),
            revision_epoch=require_non_negative_int(raw["revision_epoch"]),
            revision=require_positive_int(raw["revision"]),
            resource_digests=tuple(digests),
            artifact_kind=str(kind) if kind is not None else None,
            artifact_digest=require_sha256_digest(raw_digest) if raw_digest is not None else None,
        )
