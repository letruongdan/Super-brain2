"""What publishing a public skill bundle needs from the two stores (spec 8.7)."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Protocol

from superbrain.core._kernel_approval import (
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    ApprovalReceipt,
    IssuedNonce,
    RiskLevel,
)
from superbrain.core._kernel_skills import SkillRef
from superbrain.core.kernel import LineageRef
from superbrain.ports._skill_ports import SkillRevisionView
from superbrain.ports.kernel import KernelPolicyPort, SourceRestrictionPort


@dataclass(frozen=True)
class Provenance:
    """Where a skill came from. ``unknown`` names what could not be proven; nothing there means the chain is whole."""

    sources: frozenset[LineageRef]
    unknown: tuple[str, ...]
    third_party: bool
    """Whether something it was made from was imported."""


@dataclass(frozen=True)
class ExportedFile:
    """One file of an export record: enough to find what was published from the digest of any of its parts."""

    public_id: str
    family_id: str
    ref: SkillRef
    name: str
    digest: str


@dataclass(frozen=True)
class PublicRevocations:
    """``families`` are the skills that may not be published; ``public_ids`` go into the next manifest.

    ``exported`` is every public ID there is a record of, withdrawn or not.
    """

    families: frozenset[str]
    public_ids: frozenset[str]
    exported: frozenset[str] = frozenset()


class BundleStorePort(Protocol):
    def serving_revision(self, skill_id: str, owner_id: str) -> tuple[SkillRevisionView, bool] | None:
        """The newest revision of ``skill_id`` and whether agents get it now."""
        ...

    def provenance(self, ref: SkillRef) -> Provenance: ...

    def restrictions(self) -> SourceRestrictionPort: ...

    def revocations(self, owner_id: str) -> PublicRevocations: ...


class BundlePolicyPort(KernelPolicyPort, Protocol):
    @property
    def store_id(self) -> str: ...

    def private_names(self) -> frozenset[str]:
        """IDs, names, paths and remotes of every repository, checkout and tool this store has a record of."""
        ...

    def issue_nonce(self, *, action: ApprovalAction, subject_id: str, risk_level: RiskLevel) -> IssuedNonce: ...

    def record_skill_export(
        self, approval: ApprovalMessage, *, signer_id: str | None, channel: ApprovalChannel,
        new_sign_count: int | None, recipient: str, manifest: bytes, files: Sequence[ExportedFile],
        revoked: Collection[str],
    ) -> ApprovalReceipt:
        """Spend the approval and write the export record, in one transaction, before any byte leaves."""
        ...


__all__ = [
    "BundlePolicyPort",
    "BundleStorePort",
    "ExportedFile",
    "Provenance",
    "PublicRevocations",
]
