"""What importing and removing third-party skills needs from the two stores."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Protocol

from superbrain.core._kernel_approval import (
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    ApprovalReceipt,
    IssuedNonce,
    RiskLevel,
)
from superbrain.core._kernel_skills import SkillRef, SkillScope, SkillSource, SkillStatus
from superbrain.ports._skill_ports import SkillRevisionView


class CatalogStorePort(Protocol):
    def current_restore_epoch(self) -> int: ...

    def list_imported(self, owner_id: str) -> Sequence[SkillRevisionView]:
        """Every imported skill of the owner, oldest first, also the removed ones."""
        ...

    def read_revision_content(
        self, ref: SkillRef, *, now: datetime, include_resources: bool = True
    ) -> tuple[bytes, dict[str, bytes]]: ...

    def tx_create_revision(
        self, tx: object, *, skill_id: str, family_id: str, variant_key: str, owner_id: str, scope: SkillScope,
        repo_key: str, source: SkillSource, status: SkillStatus, title: str, l0_summary: str, skill_md_bytes: bytes,
        resources: Sequence[tuple[str, bytes, str]], tags: Sequence[str], capabilities: Sequence[str],
        closure_digest: str, base_ref: SkillRef | None, high_risk: bool, indirect_command: bool, principal_id: str,
        now: datetime, sections: Mapping[str, str | None] | None = None, approval_id: str | None = None,
    ) -> SkillRef: ...


class CatalogTransactions(Protocol):
    def transaction(self) -> AbstractContextManager[object]: ...


class CatalogPolicyPort(Protocol):
    @property
    def store_id(self) -> str: ...

    def issue_nonce(self, *, action: ApprovalAction, subject_id: str, risk_level: RiskLevel) -> IssuedNonce: ...

    def is_quarantined(self, digest: str) -> bool: ...

    def is_skill_revoked(self, *, skill_id: str, revision_epoch: int, revision: int, digest: str) -> bool: ...

    def list_revoked_skill_digests(self) -> frozenset[str]:
        """Also of skills the main store no longer has."""
        ...

    def is_skill_serving_blocked_by_dr_lock(self, live_restore_epoch: int) -> bool: ...

    def consume_catalog_approval(
        self, approval: ApprovalMessage, *, signer_id: str | None, channel: ApprovalChannel,
        new_sign_count: int | None = None, removed: SkillRef | None = None,
    ) -> ApprovalReceipt:
        """Spend the approval once; ``removed`` is revoked in the same transaction."""
        ...
