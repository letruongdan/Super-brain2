"""Atomic SQLite review commit linking Evidence + Episode + SkillRevision + Marker without grants/proposals."""

from __future__ import annotations

import json
from datetime import datetime

from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.kernel import JobState, SkillRef, require_aware_utc
from superbrain.ports._skill_review_store import ReviewSkillCommitPayload, SkillReviewWindowRow
from superbrain.ports.kernel import KernelTx
from superbrain.ports.skills import SkillPinState, SkillStoredSubmissionResult
from superbrain.storage._handoff_rows import _insert_episode_evidence
from superbrain.storage._skill_models import db_of
from superbrain.storage._skill_review_store import decode_window, tx_check_succeed_preconditions
from superbrain.storage._skill_review_tx import (
    prepare_window_terminal_settlement_and_check_fences,
    tx_finish_review_window,
)
from superbrain.storage.ledger import utc_timestamp
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.skills import SkillStore
from superbrain.storage.store import Store

SKILL_REVIEW_ACTOR = "system:worker:skill-review"

__all__ = ["SKILL_REVIEW_ACTOR", "tx_commit_review_candidate"]


def tx_commit_review_candidate(
    tx: KernelTx,
    store: Store,
    *,
    job_id: str,
    window_status: str,
    episode_id: str,
    commit_payload: ReviewSkillCommitPayload,
    expected_writer_epoch: int | None = None,
    expected_lease: object = None,
    policy: PolicyStore | None = None,
    spawned: bool = True,
    counted: bool = True,
    cost_usd: str = "unknown",
    now: datetime,
) -> tuple[SkillReviewWindowRow, SkillRef | None, tuple[str, ...]]:
    """Atomically verify §8.10:899 preconditions and commit Evidence + Episode + SkillRevision + Marker."""
    from superbrain.core.kernel import JobLease

    if expected_lease is not None and not isinstance(expected_lease, JobLease):
        raise BrainError(ErrorCode.INVALID_INPUT, "expected JobLease")
    if window_status not in ("succeeded_draft", "succeeded_patch"):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid commit window_status")
    now_utc, _ = require_aware_utc(now)
    stamp = utc_timestamp(now_utc)
    db = db_of(tx)

    wrow_raw = db.execute(
        "SELECT job_id, task_id, window_no, owner_id, repo_id, checkout_id, session_ref, principal_id, "
        "trigger_source, source_window_digest, event_refs_json, request_payload_digest, status, "
        "terminal_reason, result_skill_id, result_revision_epoch, result_revision, result_digest, "
        "settlement_json FROM skill_review_windows WHERE job_id = ?",
        (job_id,),
    ).fetchone()
    if wrow_raw is None:
        raise BrainError(ErrorCode.NOT_FOUND, "skill review window not found")
    win = decode_window(tuple(wrow_raw))

    pred_ref = SkillRef(
        skill_id=commit_payload.skill_id,
        revision_epoch=commit_payload.expected_revision_epoch,
        revision=commit_payload.expected_revision,
        digest=commit_payload.closure_digest,
    )
    _jrow, _meta, _payload, already_terminal = prepare_window_terminal_settlement_and_check_fences(
        tx,
        store,
        job_id=job_id,
        win=win,
        window_status=window_status,
        job_state=JobState.SUCCEEDED,
        terminal_reason=None,
        result_ref=pred_ref,
        expected_writer_epoch=expected_writer_epoch,
        expected_lease=expected_lease if isinstance(expected_lease, JobLease) else None,
        spawned=spawned,
        counted=counted,
        cost_usd=cost_usd,
    )
    if already_terminal:
        if win.result_ref is None:
            return win, None, ()
        ep_row = db.execute(
            "SELECT evidence_ids_json FROM episodes "
            "WHERE task_id = ? AND session_ref = ? AND principal_id = ? ORDER BY created_at DESC LIMIT 1",
            (win.task_id, win.session_ref, SKILL_REVIEW_ACTOR),
        ).fetchone()
        replay_eids = tuple(str(x) for x in json.loads(str(ep_row[0]))) if ep_row is not None else ()
        return win, win.result_ref, replay_eids

    existing_m = db.execute(
        "SELECT marker_kind FROM skill_review_markers WHERE task_id = ?", (win.task_id,)
    ).fetchone()
    if existing_m is not None and str(existing_m[0]) in (
        "succeeded_draft",
        "succeeded_patch",
        "succeeded_no_candidate",
        "history_unknown",
    ):
        disc_win = tx_finish_review_window(
            tx,
            store,
            job_id=job_id,
            window_status="cancelled",
            job_state=JobState.CANCELLED,
            terminal_reason="marker_superseded",
            expected_writer_epoch=expected_writer_epoch,
            expected_lease=expected_lease,
            policy=policy,
            spawned=spawned,
            counted=counted,
            cost_usd=cost_usd,
            now=now_utc,
        )
        return disc_win, None, ()

    precond_fail = tx_check_succeed_preconditions(db, win, policy, tx=tx)
    if precond_fail is not None:
        disc_win = tx_finish_review_window(
            tx,
            store,
            job_id=job_id,
            window_status="discarded",
            job_state=JobState.CANCELLED,
            terminal_reason=precond_fail,
            expected_writer_epoch=expected_writer_epoch,
            expected_lease=expected_lease,
            policy=policy,
            spawned=spawned,
            counted=counted,
            cost_usd=cost_usd,
            now=now_utc,
        )
        return disc_win, None, ()

    # 1. Stage/hold Evidence blobs + Episode row (linked to repo task ONLY; never changes pins/grants/proposals).
    ev_held: list[tuple[str, str, str]] = []
    for ev_id, ev_bytes in commit_payload.evidence_items:
        ev_hid = new_id()
        ev_dig = tx.hold_blob(ev_bytes, holder_id=ev_hid)
        ev_held.append((ev_id, ev_dig, ev_hid))
    ev_ids = tuple(item[0] for item in ev_held)

    db.execute(
        "INSERT INTO episodes ("
        "episode_id, task_id, owner_id, repo_id, checkout_id, principal_id, session_ref, "
        "has_handoff_op, handoff_status, handoff_artifact_id, committed_handoff_revision, "
        "committed_revision, committed_restore_epoch, committed_writer_generation, "
        "evidence_ids_json, created_at"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, 0, NULL, NULL, NULL, NULL, NULL, NULL, ?, ?)",
        (
            episode_id,
            win.task_id,
            win.owner_id,
            win.repo_id,
            win.checkout_id,
            SKILL_REVIEW_ACTOR,
            win.session_ref,
            canonical_json(list(ev_ids)).decode("utf-8"),
            stamp,
        ),
    )
    _insert_episode_evidence(db, episode_id=episode_id, task_id=win.task_id, evidence_held=ev_held, stamp=stamp)

    # 2. Create SkillRevision (`source=agent_reported`, `scope=project`, `adopt=False`, `proposal_ref=None`).
    assert policy is not None, "policy required for SkillStore.tx_create_revision"
    sk_store = SkillStore(store, policy)
    prev_pin = sk_store.tx_get_pin(tx, repo_id=win.repo_id, family_id=commit_payload.family_id)
    prev_pin_ref = prev_pin.ref if prev_pin is not None else None
    created_ref = sk_store.tx_create_revision(
        tx,
        skill_id=commit_payload.skill_id,
        family_id=commit_payload.family_id,
        variant_key=commit_payload.variant_key,
        owner_id=commit_payload.owner_id,
        scope=commit_payload.scope,
        repo_key=commit_payload.repo_key,
        source=commit_payload.source,
        status=commit_payload.status,
        title=commit_payload.title,
        l0_summary=commit_payload.l0_summary,
        skill_md_bytes=commit_payload.skill_md_bytes,
        resources=commit_payload.resources,
        tags=commit_payload.tags,
        capabilities=commit_payload.capabilities,
        closure_digest=commit_payload.closure_digest,
        base_ref=commit_payload.base_ref,
        high_risk=commit_payload.high_risk,
        indirect_command=commit_payload.indirect_command,
        principal_id=SKILL_REVIEW_ACTOR,
        now=now_utc,
        expected_base_head_ref=commit_payload.expected_base_head_ref,
        expected_base_scope=commit_payload.expected_base_scope,
        expected_base_repo_key=commit_payload.expected_base_repo_key,
        expected_base_variant_key=commit_payload.expected_base_variant_key,
        sections=commit_payload.sections,
    )
    if (
        created_ref.revision != commit_payload.expected_revision
        or created_ref.revision_epoch != commit_payload.expected_revision_epoch
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "concurrent skill revision changed predicted review ref")
    wire_status = "pending_approval" if (commit_payload.high_risk or commit_payload.indirect_command) else "stored"
    proposal_ref = (
        f"skill_activate.{created_ref.skill_id}.{created_ref.revision_epoch}.{created_ref.revision}"
        if (commit_payload.high_risk or commit_payload.indirect_command)
        else None
    )
    outcome = SkillStoredSubmissionResult(
        episode_id=episode_id,
        evidence_ids=ev_ids,
        candidate_lesson_id=None,
        skill_status=wire_status,
        skill_ref=created_ref,
        skill_scope=commit_payload.scope,
        family_id=commit_payload.family_id,
        variant_id=commit_payload.variant_key,
        pin_state=SkillPinState(pinned_ref=prev_pin_ref, pin_changed=False),
        similar_skill_refs=commit_payload.similar_skill_refs,
        project_content_warnings=commit_payload.project_content_warnings,
        proposal_ref=proposal_ref,
    )
    sk_store.tx_record_submission_outcome(
        tx,
        episode_id=episode_id,
        owner_id=win.owner_id,
        repo_id=win.repo_id,
        principal_id=SKILL_REVIEW_ACTOR,
        payload_json=json.dumps(outcome.to_dict()),
        now=now_utc,
        checkout_id=win.checkout_id,
    )

    finished_win = tx_finish_review_window(
        tx,
        store,
        job_id=job_id,
        window_status=window_status,
        job_state=JobState.SUCCEEDED,
        result_ref=created_ref,
        expected_writer_epoch=expected_writer_epoch,
        expected_lease=expected_lease,
        policy=policy,
        spawned=spawned,
        counted=counted,
        cost_usd=cost_usd,
        now=now_utc,
    )
    return finished_win, created_ref, ev_ids
