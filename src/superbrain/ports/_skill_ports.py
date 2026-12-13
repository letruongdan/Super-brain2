"""Structural storage and policy ports for SP3 skill application service."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from typing import Protocol

from superbrain.core._kernel_approval import ApprovalChannel, ApprovalMessage
from superbrain.core.kernel import (
    ArtifactReadAck,
    AuthSnapshot,
    LineageRef,
    Principal,
    Scope,
    SkillRef,
    SkillScope,
    SkillSource,
    SkillStatus,
)
from superbrain.ports.kernel import KernelTx
from superbrain.ports.skills import SkillUsageBreakdownDTO


class SkillResourceMetaView(Protocol):
    @property
    def relpath(self) -> str: ...
    @property
    def digest(self) -> str: ...
    @property
    def holder_id(self) -> str: ...
    @property
    def mime_type(self) -> str: ...
    @property
    def size_bytes(self) -> int: ...
    @property
    def executable(self) -> bool: ...


class SkillRevisionView(Protocol):
    @property
    def ref(self) -> SkillRef: ...
    @property
    def family_id(self) -> str: ...
    @property
    def variant_key(self) -> str: ...
    @property
    def owner_id(self) -> str: ...
    @property
    def scope(self) -> SkillScope: ...
    @property
    def repo_key(self) -> str: ...
    @property
    def source(self) -> SkillSource: ...
    @property
    def status(self) -> SkillStatus: ...
    @property
    def title(self) -> str: ...
    @property
    def l0_summary(self) -> str: ...
    @property
    def l1_ref(self) -> str: ...
    @property
    def resources(self) -> tuple[SkillResourceMetaView, ...]: ...
    @property
    def tags(self) -> tuple[str, ...]: ...
    @property
    def capabilities(self) -> tuple[str, ...]: ...
    @property
    def base_ref(self) -> SkillRef | None: ...
    @property
    def sections(self) -> Mapping[str, str | None] | None: ...


class SkillCandidateRevisionView(SkillRevisionView, Protocol):
    @property
    def is_head(self) -> bool: ...
    @property
    def is_owner_default(self) -> bool: ...
    @property
    def recency_rank(self) -> int: ...


class SkillDeliveryHeaderView(Protocol):
    @property
    def delivery_id(self) -> str: ...
    @property
    def task_id(self) -> str: ...
    @property
    def owner_id(self) -> str: ...
    @property
    def repo_id(self) -> str: ...
    @property
    def checkout_id(self) -> str: ...
    @property
    def principal_id(self) -> str: ...


class SkillGetResultView(Protocol):
    @property
    def result_id(self) -> str: ...
    @property
    def task_id(self) -> str: ...
    @property
    def delivery_id(self) -> str | None: ...
    @property
    def owner_id(self) -> str: ...
    @property
    def repo_id(self) -> str: ...
    @property
    def checkout_id(self) -> str: ...
    @property
    def principal_id(self) -> str: ...
    @property
    def ref(self) -> SkillRef: ...
    @property
    def level(self) -> str: ...
    @property
    def read_mode(self) -> str: ...
    @property
    def status(self) -> str: ...
    @property
    def reason(self) -> str | None: ...


class SkillPinView(Protocol):
    @property
    def ref(self) -> SkillRef: ...
    @property
    def family_id(self) -> str: ...


class SkillActivationGrantView(Protocol):
    @property
    def grant_id(self) -> str: ...
    @property
    def approval_id(self) -> str: ...
    @property
    def skill_id(self) -> str: ...
    @property
    def revision_epoch(self) -> int: ...
    @property
    def revision(self) -> int: ...
    @property
    def digest(self) -> str: ...
    @property
    def trust_generation(self) -> int: ...
    @property
    def expected_restore_epoch(self) -> int: ...
    @property
    def signer_id(self) -> str | None: ...
    @property
    def base_ref(self) -> SkillRef | None: ...
    @property
    def intent_id(self) -> str: ...
    @property
    def state(self) -> str: ...
    @property
    def grant_action(self) -> str: ...


class SkillPolicyPort(Protocol):
    @property
    def store_id(self) -> str: ...

    def allows(self, principal: Principal, scope: Scope | None, *, action: str) -> bool: ...

    def snapshot(self) -> AuthSnapshot: ...

    def trust_generation(self) -> int: ...

    def consume_approval(
        self,
        message: ApprovalMessage,
        *,
        signer_id: str | None,
        channel: ApprovalChannel,
        new_sign_count: int | None = None,
    ) -> object: ...

    def is_skill_revoked(
        self, *, skill_id: str, revision_epoch: int, revision: int, digest: str
    ) -> bool: ...

    def is_quarantined(self, digest: str) -> bool: ...

    def is_skill_serving_blocked_by_dr_lock(self, live_restore_epoch: int) -> bool: ...

    def open_skill_activation_grant(
        self,
        *,
        approval_id: str,
        ref: SkillRef,
        family_id: str,
        variant_key: str,
        scope: str,
        repo_key: str,
        expected_restore_epoch: int,
        signer_id: str | None,
        base_ref: SkillRef | None,
        intent_id: str,
        grant_action: str = "skill_activate",
    ) -> SkillActivationGrantView: ...

    def end_skill_activation_grant(
        self, *, grant_id: str, reason: str = "committed"
    ) -> SkillActivationGrantView: ...

    def consume_approval_and_open_skill_activation_grant(
        self,
        *,
        approval: ApprovalMessage,
        signer_id: str | None,
        channel: ApprovalChannel,
        new_sign_count: int | None = None,
        ref: SkillRef,
        family_id: str,
        variant_key: str,
        scope: str,
        repo_key: str,
        expected_restore_epoch: int,
        base_ref: SkillRef | None,
        intent_id: str,
        grant_action: str = "skill_activate",
    ) -> SkillActivationGrantView: ...

    def list_skill_activation_grants(self) -> tuple[SkillActivationGrantView, ...]: ...

    def is_signer_active(self, signer_id: str) -> bool: ...


class SkillStorePort(Protocol):
    def current_restore_epoch(self) -> int: ...

    def get_status_by_ref(self, ref: SkillRef) -> SkillStatus | None: ...

    def read_revision_by_ref(self, ref: SkillRef) -> SkillRevisionView | None: ...

    def tx_read_revision_by_ref(self, tx: KernelTx, ref: SkillRef) -> SkillRevisionView | None: ...

    def tx_get_pin(self, tx: KernelTx, *, repo_id: str, family_id: str) -> SkillPinView | None: ...

    def read_revision_content(
        self, ref: SkillRef, *, now: datetime, include_resources: bool = True
    ) -> tuple[bytes, dict[str, bytes]]: ...

    def list_heads_in_scope(self, *, owner_id: str, repo_id: str) -> tuple[tuple[SkillRef, str, str], ...]: ...

    def get_pin(self, *, repo_id: str, family_id: str) -> SkillPinView | None: ...

    def tx_create_revision(
        self,
        tx: KernelTx,
        *,
        skill_id: str,
        family_id: str,
        variant_key: str,
        owner_id: str,
        scope: SkillScope,
        repo_key: str,
        source: SkillSource,
        status: SkillStatus,
        title: str,
        l0_summary: str,
        skill_md_bytes: bytes,
        resources: Sequence[tuple[str, bytes, str, bool]] | Sequence[tuple[str, bytes, str]],
        tags: Sequence[str],
        capabilities: Sequence[str],
        closure_digest: str,
        base_ref: SkillRef | None,
        high_risk: bool,
        indirect_command: bool,
        principal_id: str,
        now: datetime,
        fixed_revision: int | None = None,
        expected_base_head_ref: SkillRef | None = None,
        expected_base_scope: SkillScope | None = None,
        expected_base_repo_key: str | None = None,
        expected_base_variant_key: str | None = None,
        sections: Mapping[str, str | None] | None = None,
    ) -> SkillRef: ...

    def activate_pending_revision(
        self,
        *,
        ref: SkillRef,
        approval_id: str,
        now: datetime,
        intent_id: str | None = None,
        expected_base_ref: SkillRef | None = None,
    ) -> SkillRevisionView: ...

    def reject_pending_revision(
        self,
        *,
        ref: SkillRef,
        now: datetime,
        intent_id: str | None = None,
    ) -> SkillRevisionView: ...

    def is_revision_head(self, ref: SkillRef) -> bool: ...

    def tx_is_revision_head(self, tx: KernelTx, ref: SkillRef) -> bool: ...

    def verify_revision_closure_intact(self, ref: SkillRef, *, now: datetime) -> bool: ...

    def list_pending_revisions(self, *, owner_id: str) -> tuple[SkillRevisionView, ...]: ...

    def list_revisions_by_skill_id(self, skill_id: str, *, owner_id: str) -> tuple[SkillRevisionView, ...]: ...

    def read_revision_by_epoch_num(
        self, *, skill_id: str, revision_epoch: int, revision: int, owner_id: str
    ) -> SkillRevisionView | None: ...

    def skill_lineage_sources(self, ref: SkillRef) -> tuple[frozenset[LineageRef], bool]: ...

    def tx_is_intent_applied(self, tx: KernelTx, intent_id: str) -> bool: ...

    def is_intent_applied(self, intent_id: str) -> bool: ...

    def tx_pin_family_for_repo(
        self,
        tx: KernelTx,
        *,
        repo_id: str,
        family_id: str,
        ref: SkillRef,
        owner_id: str,
        scope: SkillScope,
        repo_key: str,
        variant_key: str,
        principal_id: str,
        now: datetime,
    ) -> SkillPinView: ...

    def tx_unpin_family_for_repo(
        self, tx: KernelTx, *, repo_id: str, family_id: str, principal_id: str, now: datetime
    ) -> SkillRef | None: ...

    def tx_acknowledge_pin_loss_for_repo(
        self, tx: KernelTx, *, repo_id: str, family_id: str, principal_id: str, now: datetime
    ) -> SkillRef | None: ...

    def tx_record_submission_outcome(
        self,
        tx: KernelTx,
        *,
        episode_id: str,
        owner_id: str,
        repo_id: str,
        principal_id: str,
        payload_json: str,
        now: datetime,
        checkout_id: str | None = None,
    ) -> None: ...

    def read_submission_outcome(
        self, episode_id: str, *, owner_id: str
    ) -> tuple[str, str | None, str, dict[str, object]] | None: ...

    def list_active_candidates_in_scope(
        self, *, owner_id: str, repo_id: str
    ) -> tuple[SkillCandidateRevisionView, ...]: ...

    def list_pins_for_repo(self, *, repo_id: str) -> dict[str, SkillRef]: ...

    def has_unresolved_pin_loss(self, *, repo_id: str) -> bool: ...

    def tx_record_skill_delivery(
        self,
        tx: KernelTx,
        *,
        delivery_id: str,
        task_id: str,
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        principal_id: str,
        harness_id: str,
        os_name: str = "",
        session_ref: str | None,
        selector_mode: str,
        query_text: str,
        revisions: Sequence[SkillRevisionView],
        now: datetime,
        restore_epoch: int,
        trust_generation: int,
    ) -> None: ...

    def read_delivered_skill_items(
        self, delivery_id: str, *, owner_id: str
    ) -> tuple[SkillRevisionView, ...]: ...

    def read_skill_delivery_item(
        self, *, delivery_id: str, ref: SkillRef
    ) -> SkillDeliveryHeaderView | None: ...

    def tx_record_skill_get_result(
        self,
        tx: KernelTx,
        *,
        result_id: str,
        task_id: str,
        delivery_id: str | None,
        owner_id: str,
        repo_id: str,
        principal_id: str,
        ref: SkillRef,
        level: str,
        read_mode: str,
        status: str,
        reason: str | None,
        now: datetime,
    ) -> None: ...

    def read_skill_get_result(self, result_id: str, *, owner_id: str) -> SkillGetResultView | None: ...

    def read_work_delivery_scope(self, delivery_id: str, *, owner_id: str) -> tuple[str, str, str, str] | None: ...

    def tx_record_episode_skill_read_acks(
        self,
        tx: KernelTx,
        *,
        task_id: str,
        owner_id: str,
        repo_id: str,
        principal_id: str,
        harness_id: str,
        os_name: str = "",
        recorded_acks: Sequence[ArtifactReadAck],
        now: datetime,
    ) -> None: ...

    def tx_record_skill_outcome_usage(
        self,
        tx: KernelTx,
        *,
        outcome_id: str,
        delivery_id: str,
        task_id: str,
        owner_id: str,
        repo_id: str,
        checkout_id: str = "",
        principal_id: str,
        harness_id: str,
        os_name: str = "",
        outcome: str,
        recorded_acks: Sequence[ArtifactReadAck],
        applied_skill_refs: Sequence[SkillRef],
        now: datetime,
    ) -> None: ...

    def read_outcome_result(
        self, outcome_id: str, *, owner_id: str
    ) -> tuple[str, str | None, str, dict[str, object]] | None: ...

    def record_standalone_usage_event(
        self,
        *,
        delivery_id: str | None,
        principal_id: str,
        owner_id: str,
        repo_id: str,
        harness_id: str,
        task_id: str | None,
        ref: SkillRef,
        level: str,
        local_file_excluded: bool,
        detail: dict[str, object],
        now: datetime,
    ) -> None: ...

    def query_usage_breakdown(
        self,
        *,
        ref: SkillRef,
        variant_id: str,
        harness_id: str,
        os_name: str,
        repo_id: str,
        harness_principal_ids: Iterable[str],
    ) -> SkillUsageBreakdownDTO: ...

    @property
    def os_name(self) -> str: ...

    def read_owner_default_variant(self, owner_id: str, group_id: str) -> str | None: ...

    def list_dormant_states(self, owner_id: str) -> tuple[object, ...]: ...


class PolicySkillPromotionPort(Protocol):
    """Policy-store v11 authority boundary for SP4-4 atomic batch promotion grants & ACL checks."""

    def consume_approval_and_open_skill_promotion_grant(
        self,
        *,
        approval: object,
        signer_id: str,
        channel: object,
        new_sign_count: int | None = None,
        grant_id: str,
        source_repo_id: str,
        target_scope: str,
        grant_action: str,
        manifest_digest: str,
        expected_restore_epoch: int,
        items: Sequence[object],
        now: datetime | None = None,
    ) -> object: ...

    def end_skill_promotion_grant(
        self, grant_id: str, *, status: str, ended_at: str | None = None
    ) -> object: ...

    def read_skill_promotion_grant(self, grant_id: str) -> object | None: ...

    def list_open_skill_promotion_grants(self) -> tuple[object, ...]: ...

    def list_committed_promoted_skill_refs(self, owner_id: str | None = None) -> frozenset[SkillRef]: ...

    def owner_forbidden_identifiers(self, owner_id: str) -> frozenset[str]: ...

