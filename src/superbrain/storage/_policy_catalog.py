"""``PolicyStore`` methods for third-party skills the owner imports or removes (spec 8.7, 14.1)."""

from __future__ import annotations

from superbrain.core._kernel_approval import ApprovalAction, ApprovalChannel, ApprovalMessage, ApprovalReceipt
from superbrain.core._kernel_skills import SkillRef
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.storage import _policy_approvals as approvals
from superbrain.storage._policy_skills_schema import insert_skill_revocation, query_skill_revocations


class PolicyCatalogMixin:
    def list_revoked_skill_digests(self: object) -> frozenset[str]:
        return frozenset(row.digest for row in query_skill_revocations(self._read()))  # type: ignore[attr-defined]

    def consume_catalog_approval(
        self: object,
        approval: ApprovalMessage,
        *,
        signer_id: str | None,
        channel: ApprovalChannel,
        new_sign_count: int | None = None,
        removed: SkillRef | None = None,
    ) -> ApprovalReceipt:
        """Spend the approval of one import or removal; a removal takes effect in the same transaction."""
        if approval.action is not ApprovalAction.SKILL_PROMOTE:
            raise BrainError(ErrorCode.INVALID_INPUT, "approval is not about a skill")
        with self._authority_tx() as db:  # type: ignore[attr-defined]
            now = self._now()  # type: ignore[attr-defined]
            receipt = approvals.consume_approval(
                db,
                approval,
                store_id=self._store_id,  # type: ignore[attr-defined]
                trust_generation=self.trust_generation(),  # type: ignore[attr-defined]
                signer_id=signer_id,
                channel=channel,
                now=now,
                new_sign_count=new_sign_count,
                terminal_eligible=False,
            )
            if removed is not None:
                insert_skill_revocation(
                    db, skill_id=removed.skill_id, revision_epoch=removed.revision_epoch, revision=removed.revision,
                    digest=removed.digest, reason="removed_by_owner", approval_id=receipt.approval_id, now=now,
                )
        return receipt


__all__ = ["PolicyCatalogMixin"]
