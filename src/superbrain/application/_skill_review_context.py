"""SQLite-backed policy view & live context builders for SP4-2/SP4-3 review execution."""

from __future__ import annotations

import json
import os
import stat
from collections.abc import Callable, Hashable
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from superbrain.application._skill_review_lifecycle import build_wire_seam
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import ObjectRef, Principal, RepoPolicy
from superbrain.domain.improvement import (
    NewRecipientApproval,
    ReviewCandidateItem,
    ReviewLiveContext,
    ReviewPolicyStoreView,
    ReviewSourceKind,
    SkillReviewFallback,
    compute_review_window_digest,
)
from superbrain.domain.improvement.admission import map_fallback_reason_to_wire, utc_day_for
from superbrain.domain.improvement.review_output import MAX_REVIEW_OUTPUT_BYTES, check_json_nesting_depth
from superbrain.ports._skill_review_store import (
    ProvenanceCandidateRow,
    SkillReviewPolicyPort,
    SkillReviewStorePort,
    SkillReviewWindowRow,
    TaskProvenanceSnapshot,
)
from superbrain.ports.continuity import ExposureEvidence, RecipientProfile, SessionRecord
from superbrain.ports.kernel import KernelStorePort, KernelTx
from superbrain.ports.skill_review import (
    ReviewHostReceipt,
    ReviewProfileFingerprint,
    ReviewRunnerPort,
    ReviewRunResult,
)


class SqliteReviewPolicyView(ReviewPolicyStoreView):
    """Fresh SQLite-backed ``ReviewPolicyStoreView`` capturing consistent policy/ACL state per call."""

    def __init__(self, policy: SkillReviewPolicyPort, review_store: SkillReviewStorePort, *, now: datetime) -> None:
        self._policy = policy
        self._review_store = review_store
        self._now = now
        self._snapshot = policy.snapshot()
        self._lesson_answers: dict[Hashable, bool] = {}

    def _ask(self, source_ref: ObjectRef, about: Hashable, question: Callable[[], bool]) -> bool:
        """Every event of a session carries every lesson its task received, so one view asks about each lesson once.
        Each check builds a new view, so a withdrawal between two checks is still seen."""
        if source_ref.kind != "lesson":
            return question()
        if about not in self._lesson_answers:
            self._lesson_answers[about] = question()
        return self._lesson_answers[about]

    def get_repo_policy(self, repo_id: str) -> RepoPolicy | None:
        return self._snapshot.repo_policies.get(repo_id)

    def is_quarantined(self, digest: str) -> bool:
        return self._policy.is_quarantined(digest)

    def is_tombstoned(self, holder_kind: str, holder_id: str) -> bool:
        return self._policy.is_tombstoned(holder_kind, holder_id)

    def has_read_acl(
        self,
        principal: Principal,
        *,
        owner_id: str,
        repo_id: str,
        checkout_id: str | None,
        source_ref: ObjectRef,
    ) -> bool:
        return self._ask(
            source_ref,
            ("read", principal, owner_id, repo_id, checkout_id, source_ref),
            lambda: self._review_store.has_source_read_acl(
                principal, owner_id=owner_id, repo_id=repo_id, checkout_id=checkout_id, source_ref=source_ref
            ),
        )

    def is_source_expired(self, source_ref: ObjectRef) -> bool:
        return self._ask(
            source_ref,
            ("expired", source_ref),
            lambda: self._review_store.is_source_blob_expired(source_ref=source_ref, now=self._now),
        )

    def find_new_recipient_approval(
        self, *, owner_id: str, repo_id: str, target_profile: RecipientProfile
    ) -> NewRecipientApproval | None:
        rec = self._policy.find_skill_review_recipient_approval(
            owner_id=owner_id,
            repo_id=repo_id,
            target_profile=target_profile,
        )
        if rec is None:
            return None
        return NewRecipientApproval(
            approval_id=rec.approval_id,
            owner_id=rec.owner_id,
            repo_id=rec.repo_id,
            target_profile=rec.target_profile,
            approved=rec.approved,
            revoked=rec.revoked,
            expires_at=rec.expires_at,
        )


def to_review_candidate_item(row: ProvenanceCandidateRow) -> ReviewCandidateItem:
    """Convert storage ``ProvenanceCandidateRow`` into pure domain ``ReviewCandidateItem``."""
    return ReviewCandidateItem(
        item_id=row.item_id,
        owner_id=row.owner_id,
        repo_id=row.repo_id,
        checkout_id=row.checkout_id,
        task_id=row.task_id,
        session_ref=row.session_ref,
        sequence=row.sequence,
        recorded_at=row.recorded_at,
        source_kind=ReviewSourceKind(row.source_kind),
        summary_kind=row.summary_kind,
        source_ref=row.source_ref,
        content=row.content,
        content_digest=row.content_digest,
        backing_content_digest=row.backing_content_digest,
        channel_kind=row.channel_kind,
        source_segment=row.source_segment,
        model_exchange=row.model_exchange,
        lineage=row.lineage,
        unknown_lineage=row.unknown_lineage,
        holder_kind=row.holder_kind,
        holder_id=row.holder_id,
        declared_exposure=row.declared_exposure,
        internal_receipt_ids=row.internal_receipt_ids,
        carries_internal_ref=row.carries_internal_ref,
    )


def resolve_job_principal(
    policy: SkillReviewPolicyPort, snap: TaskProvenanceSnapshot, override: Principal | None
) -> Principal:
    auth = policy.snapshot()
    if override is not None:
        if override.owner_id != snap.owner_id or override.principal_id != snap.principal_id:
            raise BrainError(ErrorCode.INVALID_INPUT, "principal binding mismatch for review execution")
        return override
    known = auth.principals.get(snap.principal_id)
    if known is not None and known.owner_id == snap.owner_id:
        return known
    harness_id = snap.session_record.harness_id if snap.session_record is not None else "claude-code"
    return Principal(
        principal_id=snap.principal_id,
        owner_id=snap.owner_id,
        harness_id=harness_id,
        machine_id="machine-local",
    )


def extract_job_admission_pins(
    kernel_store: KernelStorePort, win: SkillReviewWindowRow
) -> tuple[bool, tuple[ObjectRef, ...] | None, dict[str, JsonValue] | None]:
    """Decode and verify pinned ``event_refs`` & ``session_fence`` from admitted ``JobRecord.payload_digest``."""

    def _read_payload(tx: KernelTx) -> bytes | None:
        jrec = tx.read_job(win.job_id)
        if jrec is None:
            return None
        return tx.read_held_blob(jrec.payload_digest, holder_id=jrec.job_id)

    raw_bytes = kernel_store.transact(_read_payload)
    if raw_bytes is None:
        return False, None, None
    try:
        text = raw_bytes.decode("utf-8")
        check_json_nesting_depth(text)
        raw = json.loads(text)
    except (UnicodeDecodeError, ValueError, TypeError, RecursionError, BrainError):
        return False, None, None
    if not isinstance(raw, dict):
        return False, None, None
    if (
        raw.get("task_id") != win.task_id
        or raw.get("session_ref") != win.session_ref
        or raw.get("window_no") != win.window_no
        or raw.get("source_window_digest") != win.source_window_digest
    ):
        return False, None, None
    raw_refs = raw.get("event_refs")
    if not isinstance(raw_refs, list) or not raw_refs:
        return False, None, None
    try:
        pinned_refs = tuple(ObjectRef.from_dict(item) for item in raw_refs)
        if tuple(r.id for r in pinned_refs) != win.event_refs:
            return False, None, None
        calc_dig = compute_review_window_digest(
            task_id=win.task_id, session_ref=win.session_ref, source_refs=pinned_refs
        )
        if calc_dig != win.source_window_digest:
            return False, None, None
    except (BrainError, TypeError, ValueError):
        return False, None, None
    raw_fence = raw.get("session_fence")
    if not isinstance(raw_fence, dict):
        return False, None, None
    return True, pinned_refs, raw_fence


def filter_snapshot_to_pinned(
    snap: TaskProvenanceSnapshot,
    *,
    pinned_refs: tuple[ObjectRef, ...] | None,
    fallback_event_ids: tuple[str, ...] = (),
) -> TaskProvenanceSnapshot:
    """Restrict ``snap.candidates`` strictly to the window's pinned ``(event_ref, digest)`` snapshot."""
    _ = fallback_event_ids
    if pinned_refs is None:
        return replace(snap, candidates=(), has_review_material=False)
    pinned_keys = {(r.kind, r.id, r.revision, r.digest) for r in pinned_refs}
    filtered = tuple(
        c
        for c in snap.candidates
        if (c.source_ref.kind, c.source_ref.id, c.source_ref.revision, c.source_ref.digest) in pinned_keys
    )
    has_mat = any(
        c.session_ref == snap.session_ref and c.declared_exposure is ExposureEvidence.SENT_TO_RECIPIENT
        for c in filtered
    )
    return replace(snap, candidates=filtered, has_review_material=has_mat)


def _evaluate_live_quota(
    *,
    win: SkillReviewWindowRow,
    attempt: int,
    policy: SkillReviewPolicyPort,
    review_store: SkillReviewStorePort,
    now: datetime,
    require_live_reservation: bool = True,
) -> tuple[bool, int]:
    today = utc_day_for(now)
    qstat = policy.read_skill_review_quota_status(
        owner_id=win.owner_id, repo_id=win.repo_id, utc_day=today
    )
    dr_locked = policy.is_skill_serving_blocked_by_dr_lock(review_store.current_restore_epoch())
    locked = qstat.locked or dr_locked
    inv = policy.read_skill_review_invocation(win.job_id, attempt)
    if inv is not None:
        if (inv.owner_id, inv.repo_id, inv.task_id) != (win.owner_id, win.repo_id, win.task_id):
            return locked, 0
        if inv.state != "reserved" or not inv.counted:
            return locked, 0
        if inv.utc_day == today:
            if not qstat.enabled or qstat.used_today > qstat.max_reviews_per_day:
                return locked, 0
            return locked, max(1, qstat.remaining)
        old_q = policy.read_skill_review_quota_status(
            owner_id=win.owner_id, repo_id=win.repo_id, utc_day=inv.utc_day
        )
        locked = locked or old_q.locked
    elif require_live_reservation:
        return locked, 0
    eff_rem = qstat.remaining if qstat.enabled else 0
    return locked, eff_rem


def build_live_context(
    *,
    win: SkillReviewWindowRow,
    snap: TaskProvenanceSnapshot,
    session_record: SessionRecord,
    principal: Principal,
    policy: SkillReviewPolicyPort,
    review_store: SkillReviewStorePort,
    host_receipt: ReviewHostReceipt | None,
    current_fingerprint: ReviewProfileFingerprint,
    registered_observer_channels: frozenset[str],
    max_receipt_age_s: int,
    now: datetime,
    attempt: int = 1,
    require_live_reservation: bool = False,
    command_argv_matcher: Callable[[tuple[str, ...], tuple[str, ...]], bool] | None = None,
) -> ReviewLiveContext:
    acct_locked, quota_rem = _evaluate_live_quota(
        win=win,
        attempt=attempt,
        policy=policy,
        review_store=review_store,
        now=now,
        require_live_reservation=require_live_reservation,
    )
    return ReviewLiveContext(
        job_id=win.job_id,
        principal=principal,
        owner_id=win.owner_id,
        repo_id=win.repo_id,
        checkout_id=win.checkout_id,
        task_id=win.task_id,
        session_ref=win.session_ref,
        session_record=session_record,
        target_profile=current_fingerprint.recipient_profile,
        current_fingerprint=current_fingerprint,
        host_receipt=host_receipt,
        registered_observer_channels=registered_observer_channels,
        policy_view=SqliteReviewPolicyView(policy, review_store, now=now),
        now=now,
        has_review_material=snap.has_review_material,
        agent_submitted_skill=snap.agent_submitted_skill,
        review_success_marker_set=snap.review_success_marker_set,
        history_unknown_marker_set=snap.history_unknown_marker_set,
        last_verified_model_call_seq=snap.last_verified_model_call_seq,
        last_verified_model_call_at=snap.last_verified_model_call_at,
        max_receipt_age_s=max_receipt_age_s,
        accounting_locked=acct_locked,
        quota_remaining=quota_rem,
        command_argv_matcher=command_argv_matcher,
    )


def persist_fallback(
    review_store: SkillReviewStorePort,
    *,
    win: SkillReviewWindowRow,
    fallback: SkillReviewFallback,
    now: datetime,
) -> dict[str, JsonValue]:
    refs = fallback.material_refs if fallback.material_refs is not None else ()
    wire_reason, is_pol_blocked = map_fallback_reason_to_wire(fallback.reason)
    blocked_pol = is_pol_blocked or not fallback.requires_agent_submission
    wire_seam = build_wire_seam(
        task_id=win.task_id,
        session_ref=win.session_ref,
        source_window_digest=fallback.source_window_digest,
        internal_reason=fallback.reason,
        material_refs=refs,
    )
    review_store.upsert_pending_review(
        task_id=win.task_id,
        owner_id=win.owner_id,
        repo_id=win.repo_id,
        checkout_id=win.checkout_id,
        session_ref=win.session_ref,
        source_window_digest=fallback.source_window_digest,
        reason=wire_reason,
        material_refs=refs,
        blocked_by_policy=blocked_pol,
        now=now,
    )
    return wire_seam


def unverified_profile_fingerprint() -> ReviewProfileFingerprint:
    unknown_prof = RecipientProfile(
        harness_id="unknown",
        provider_endpoint_digest="unknown",
        model_config_digest="unknown",
        account_digest="unknown",
    )
    return ReviewProfileFingerprint(
        os_name="unknown",
        harness_id="unknown",
        host_version="unknown",
        command_argv=("unknown",),
        profile_config_digest="sha256:" + ("0" * 64),
        recipient_profile=unknown_prof,
    )


_REPARSE_POINT = 0x400


def _open_regular_nofollow_ro(out_path: Path) -> bytes:
    """Open ``out_path`` fail-closed without following symlinks/reparse points and read bounded bytes."""
    for anc in (out_path, *out_path.parents):
        try:
            st_a = os.lstat(anc)
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, "unsafe_output_path") from exc
        if stat.S_ISLNK(st_a.st_mode) or bool(getattr(st_a, "st_file_attributes", 0) & _REPARSE_POINT):
            raise BrainError(ErrorCode.INVALID_INPUT, "unsafe_output_path")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        lst = os.lstat(out_path)
        if not stat.S_ISREG(lst.st_mode) or bool(getattr(lst, "st_file_attributes", 0) & _REPARSE_POINT):
            raise BrainError(ErrorCode.INVALID_INPUT, "unsafe_output_path")
        fd = os.open(out_path, flags)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, "unsafe_output_path") from exc
    with os.fdopen(fd, "rb") as fh:
        fst = os.fstat(fh.fileno())
        if not stat.S_ISREG(fst.st_mode) or (fst.st_dev, fst.st_ino) != (lst.st_dev, lst.st_ino):
            raise BrainError(ErrorCode.INVALID_INPUT, "unsafe_output_path")
        data = fh.read(MAX_REVIEW_OUTPUT_BYTES + 1)
    if len(data) > MAX_REVIEW_OUTPUT_BYTES:
        raise BrainError(ErrorCode.INVALID_INPUT, "oversized_output")
    return data


def read_runner_output_bytes(runner: ReviewRunnerPort, run_res: ReviewRunResult) -> bytes:
    read_verified = getattr(runner, "read_verified_output", None)
    if callable(read_verified):
        raw = read_verified(run_res)
        if not isinstance(raw, bytes):
            raise BrainError(ErrorCode.INVALID_INPUT, "parse_error")
        if len(raw) > MAX_REVIEW_OUTPUT_BYTES:
            raise BrainError(ErrorCode.INVALID_INPUT, "oversized_output")
        return raw
    out_path = run_res.output_path
    if out_path is None:
        raise BrainError(ErrorCode.INVALID_INPUT, "parse_error")
    return _open_regular_nofollow_ro(out_path)
