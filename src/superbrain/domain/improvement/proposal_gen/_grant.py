"""Scoped durable recovery grant model for SP6 ChangeProposal Phase-3 execution (spec §11.2)."""

from __future__ import annotations

from dataclasses import dataclass

from superbrain.core._kernel_approval import ApprovalAction, RecoveryScope
from superbrain.core._kernel_base import require_opaque_id, require_positive_int
from superbrain.core.errors import BrainError, ErrorCode


@dataclass(frozen=True)
class RecoveryGrant:
    """Scoped policy-store recovery grant bound to journal, proposal, subject, action, and trust generation."""

    journal_id: str
    proposal_id: str
    subject_id: str
    action: ApprovalAction
    trust_generation: int
    recovery_scope: RecoveryScope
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
        if type(self.active) is not bool:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid active flag")
