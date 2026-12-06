"""Scoped durable recovery grant model for SP6 ChangeProposal Phase-3 execution (spec §11.2)."""

from __future__ import annotations

from dataclasses import dataclass

from superbrain.core._kernel_approval import ApprovalAction, RecoveryScope, TargetFile
from superbrain.core._kernel_base import ResourceDigest, require_opaque_id, require_positive_int
from superbrain.core.errors import BrainError, ErrorCode

_MAX_GRANT_ITEMS = 1024


@dataclass(frozen=True)
class RecoveryGrant:
    """Scoped policy-store recovery grant bound to journal, proposal, approval receipt, and payload."""

    journal_id: str
    proposal_id: str
    subject_id: str
    action: ApprovalAction
    trust_generation: int
    recovery_scope: RecoveryScope
    store_id: str
    owner_id: str
    subject_revision: int
    resource_digests: tuple[ResourceDigest, ...]
    target_files: tuple[TargetFile, ...]
    approval_receipt_id: str
    active: bool = True

    def __post_init__(self) -> None:
        require_opaque_id(self.journal_id, label="journal_id")
        require_opaque_id(self.proposal_id, label="proposal_id")
        if not isinstance(self.subject_id, str) or not self.subject_id or "\x00" in self.subject_id:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid subject_id")
        if not isinstance(self.action, ApprovalAction):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid recovery grant action")
        require_positive_int(self.trust_generation)
        if not isinstance(self.recovery_scope, RecoveryScope):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid recovery_scope")
        require_opaque_id(self.store_id, label="store_id")
        require_opaque_id(self.owner_id, label="owner_id")
        require_positive_int(self.subject_revision)
        if not isinstance(self.resource_digests, tuple) or len(self.resource_digests) > _MAX_GRANT_ITEMS:
            raise BrainError(ErrorCode.INVALID_INPUT, "recovery grant closure limit exceeded")
        if any(not isinstance(d, ResourceDigest) for d in self.resource_digests):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid recovery grant resource_digests")
        if not isinstance(self.target_files, tuple) or len(self.target_files) > _MAX_GRANT_ITEMS:
            raise BrainError(ErrorCode.INVALID_INPUT, "recovery grant closure limit exceeded")
        if any(not isinstance(t, TargetFile) for t in self.target_files):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid recovery grant target_files")
        require_opaque_id(self.approval_receipt_id, label="approval_receipt_id")
        if type(self.active) is not bool:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid active flag")
