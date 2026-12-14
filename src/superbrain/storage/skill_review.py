"""SQLite adapter implementing ``SkillReviewStorePort`` over Store v14 & PolicyStore v11."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    InvocationState,
    JobErrorCode,
    JobLease,
    JobRef,
    JobSpec,
    JobState,
    ObjectRef,
    Principal,
    SkillRef,
)
from superbrain.ports._skill_review_store import (
    ExposedReviewEvent,
    PendingSeamCandidate,
    ReviewSkillCommitPayload,
    SkillReviewMarkerRow,
    SkillReviewSlotRow,
    SkillReviewStorePort,
    SkillReviewWindowRow,
    TaskBindingInfo,
    TaskProvenanceSnapshot,
)
from superbrain.ports.continuity import RecipientProfile
from superbrain.ports.kernel import KernelTx
from superbrain.storage import _skill_review_commit as scommit
from superbrain.storage import _skill_review_fence as sfence
from superbrain.storage import _skill_review_provenance as sprov
from superbrain.storage import _skill_review_seam as sseam
from superbrain.storage import _skill_review_store as sstore
from superbrain.storage import _skill_review_tx as stx
from superbrain.storage._restore_epoch import read_restore_epoch
from superbrain.storage.cas import blob_path
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.store import Store


class SkillReviewStoreAdapter(SkillReviewStorePort):
    """Concrete ``storage`` adapter for SP4-1 review queries & transactions."""

    def __init__(self, store: Store, policy: PolicyStore) -> None:
        self._store = store
        self._policy = policy
        self._data_root = store.root
        self._schema_version_cached = store.schema_version
        self._cas_dir_path = store.root.cas_dir

    @property
    def schema_version(self) -> int:
        return self._store.schema_version

    def current_restore_epoch(self) -> int:
        return read_restore_epoch(self._store.root, schema_version=self._store.schema_version)

    def resolve_task_session_binding(self, *, task_id: str) -> TaskBindingInfo | None:
        return sstore.resolve_task_session_binding(self._store, task_id=task_id)

    def read_session_activity_fence(self, session_ref: str) -> dict[str, JsonValue] | None:
        return sstore.read_session_activity_fence(self._store, session_ref)

    def verify_launch_barrier(
        self,
        *,
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        task_id: str,
        session_ref: str,
        principal: Principal,
        job_id: str,
        attempt: int,
        writer_epoch: int,
        pinned_refs: tuple[ObjectRef, ...],
        session_fence: dict[str, JsonValue] | None,
        now: datetime,
    ) -> str | None:
        return sfence.verify_worker_launch_barrier(
            data_root=self._data_root,
            schema_version=self._schema_version_cached,
            cas_exists=lambda dig: blob_path(self._cas_dir_path, dig).is_file(),
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            task_id=task_id,
            session_ref=session_ref,
            principal=principal,
            job_id=job_id,
            attempt=attempt,
            writer_epoch=writer_epoch,
            pinned_refs=pinned_refs,
            session_fence=session_fence,
            now=now,
        )

    def read_marker(self, task_id: str) -> SkillReviewMarkerRow | None:
        return sstore.read_marker(self._store, task_id)

    def verify_marker_intact(self, marker: SkillReviewMarkerRow) -> tuple[bool, JobState | None]:
        return sstore.verify_marker_intact(self._store, marker)

    def read_slot(self, task_id: str) -> SkillReviewSlotRow | None:
        return sstore.read_slot(self._store, task_id)

    def read_window_by_job(self, job_id: str) -> SkillReviewWindowRow | None:
        return sstore.read_window_by_job(self._store, job_id)

    def has_agent_submitted_skill(self, *, task_id: str, owner_id: str) -> bool:
        return sstore.has_agent_submitted_skill(self._store, task_id=task_id, owner_id=owner_id)

    def list_eligible_exposed_events(
        self,
        *,
        task_id: str,
        session_ref: str,
        now: datetime,
        target_profile: RecipientProfile | None = None,
    ) -> tuple[ExposedReviewEvent, ...]:
        return sstore.list_eligible_exposed_events(
            self._store,
            self._policy,
            task_id=task_id,
            session_ref=session_ref,
            now=now,
            target_profile=target_profile,
        )

    def list_checkout_review_candidates(
        self, *, owner_id: str, repo_id: str, checkout_id: str
    ) -> tuple[str, ...]:
        return sstore.list_checkout_review_candidates(
            self._store, owner_id=owner_id, repo_id=repo_id, checkout_id=checkout_id
        )

    def list_pending_auto_review_tasks(
        self, *, limit: int = 16, after: tuple[str, str] | None = None
    ) -> tuple[tuple[str, str, str, str, str, str, str], ...]:
        return sstore.list_pending_auto_review_tasks(self._store, limit=limit, after=after)

    def read_open_provider_invocation_ids(self, job_id: str) -> tuple[tuple[str, int, InvocationState], ...]:
        return sstore.read_open_provider_invocation_ids(self._store, job_id)

    def read_provider_invocations_for_job(
        self, job_id: str
    ) -> tuple[tuple[str, int, InvocationState, str | None], ...]:
        return sstore.read_provider_invocations_for_job(self._store, job_id)

    def list_terminal_windows_with_settlement(self) -> tuple[SkillReviewWindowRow, ...]:
        return sstore.list_terminal_windows_with_settlement(self._store)

    def tx_read_slot_job_and_digest(self, tx: KernelTx, task_id: str) -> tuple[str | None, str | None]:
        return stx.tx_read_slot_job_and_digest(tx, task_id)

    def tx_read_slot_for_reuse(self, tx: KernelTx, task_id: str) -> SkillReviewSlotRow | None:
        return stx.tx_read_slot_for_reuse(tx, task_id)

    def tx_read_window_by_job(self, tx: KernelTx, job_id: str) -> SkillReviewWindowRow | None:
        return stx.tx_read_window_by_job(tx, job_id)

    def tx_read_marker(self, tx: KernelTx, task_id: str) -> SkillReviewMarkerRow | None:
        return stx.tx_read_marker(tx, task_id)

    def tx_verify_marker_intact(self, tx: KernelTx, marker: SkillReviewMarkerRow) -> tuple[bool, JobState | None]:
        return stx.tx_verify_marker_intact(tx, marker)

    def tx_admit_review_window(
        self,
        tx: KernelTx,
        *,
        job_id_hint_spec: JobSpec,
        enqueue_fn: Callable[[KernelTx, JobSpec], JobRef],
        task_id: str,
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        session_ref: str,
        principal_id: str,
        window_no: int,
        trigger_source: str,
        source_window_digest: str,
        event_ids: tuple[str, ...],
        request_payload_digest: str,
        now: datetime,
    ) -> JobRef:
        return stx.tx_admit_review_window(
            tx,
            self._store,
            job_id_hint_spec=job_id_hint_spec,
            enqueue_fn=enqueue_fn,
            task_id=task_id,
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            session_ref=session_ref,
            principal_id=principal_id,
            window_no=window_no,
            trigger_source=trigger_source,
            source_window_digest=source_window_digest,
            event_ids=event_ids,
            request_payload_digest=request_payload_digest,
            now=now,
        )

    def tx_finish_review_window(
        self,
        tx: KernelTx,
        *,
        job_id: str,
        window_status: str,
        job_state: JobState,
        terminal_reason: str | None = None,
        job_error: JobErrorCode | None = None,
        result_ref: SkillRef | None = None,
        expected_writer_epoch: int | None = None,
        expected_lease: JobLease | None = None,
        spawned: bool = False,
        counted: bool = False,
        cost_usd: str = "unknown",
        now: datetime,
    ) -> SkillReviewWindowRow:
        return stx.tx_finish_review_window(
            tx,
            self._store,
            job_id=job_id,
            window_status=window_status,
            job_state=job_state,
            terminal_reason=terminal_reason,
            job_error=job_error,
            result_ref=result_ref,
            expected_writer_epoch=expected_writer_epoch,
            expected_lease=expected_lease,
            policy=self._policy,
            spawned=spawned,
            counted=counted,
            cost_usd=cost_usd,
            now=now,
        )

    def upsert_pending_review(
        self,
        *,
        task_id: str,
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        session_ref: str,
        source_window_digest: str,
        reason: str,
        material_refs: tuple[ObjectRef, ...],
        blocked_by_policy: bool,
        now: datetime,
    ) -> None:
        stx.upsert_pending_review(
            self._store,
            task_id=task_id,
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            session_ref=session_ref,
            source_window_digest=source_window_digest,
            reason=reason,
            material_refs=material_refs,
            blocked_by_policy=blocked_by_policy,
            now=now,
        )

    def load_task_provenance(
        self,
        *,
        task_id: str,
        session_ref: str,
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        now: datetime,
    ) -> TaskProvenanceSnapshot:
        return sprov.load_task_provenance(
            self._store,
            self._policy,
            task_id=task_id,
            session_ref=session_ref,
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            now=now,
        )

    def is_source_blob_expired(self, *, source_ref: ObjectRef, now: datetime) -> bool:
        return sprov.is_source_blob_expired(self._store, source_ref=source_ref, now=now)

    def has_source_read_acl(
        self,
        principal: Principal,
        *,
        owner_id: str,
        repo_id: str,
        checkout_id: str | None,
        source_ref: ObjectRef,
    ) -> bool:
        return sprov.has_source_read_acl(
            self._store,
            self._policy,
            principal,
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            source_ref=source_ref,
        )

    def query_checkout_pending_seam_candidates(
        self,
        *,
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        now: datetime,
        target_profile: RecipientProfile | None = None,
        principal_id: str | None = None,
    ) -> tuple[PendingSeamCandidate, ...]:
        return sseam.query_checkout_pending_seam_candidates(
            self._store,
            self._policy,
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            now=now,
            target_profile=target_profile,
            principal_id=principal_id,
        )

    def next_skill_revision_numbers(self, *, family_id: str) -> tuple[int, int]:
        import contextlib

        from superbrain.storage._skill_restore import has_table

        ep = self.current_restore_epoch()
        with contextlib.closing(sstore._ro_conn(self._store)) as conn:
            if not has_table(conn, "skill_revisions"):
                return ep, 1
            row = conn.execute(
                "SELECT COALESCE(MAX(revision), 0) FROM skill_revisions WHERE family_id = ?", (family_id,)
            ).fetchone()
        assert row is not None
        return ep, int(str(row[0])) + 1

    def tx_commit_review_candidate(
        self,
        tx: KernelTx,
        *,
        job_id: str,
        window_status: str,
        episode_id: str,
        commit_payload: ReviewSkillCommitPayload,
        expected_writer_epoch: int | None = None,
        expected_lease: JobLease | None = None,
        spawned: bool = True,
        counted: bool = True,
        cost_usd: str = "unknown",
        now: datetime,
    ) -> tuple[SkillReviewWindowRow, SkillRef | None, tuple[str, ...]]:
        return scommit.tx_commit_review_candidate(
            tx,
            self._store,
            job_id=job_id,
            window_status=window_status,
            episode_id=episode_id,
            commit_payload=commit_payload,
            expected_writer_epoch=expected_writer_epoch,
            expected_lease=expected_lease,
            policy=self._policy,
            spawned=spawned,
            counted=counted,
            cost_usd=cost_usd,
            now=now,
        )


__all__ = ["SkillReviewStoreAdapter"]
