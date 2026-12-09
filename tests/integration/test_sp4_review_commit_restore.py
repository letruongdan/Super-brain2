"""SP4-3 runtime tests: transactional draft/patch commit, two-store restore, accounting lock & Case 90/98/108."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.composition._daemon_handoff_factory import (
    build_default_handoff_domain,
    build_default_skill_review_service,
)
from superbrain.composition.kernel_bridge import KernelBridge
from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RecoveryScope,
    classify_policy_change_risk,
    policy_change_subject_id,
)
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    CallContext,
    Identity,
    PrivateRequestAuth,
    ResourceDigest,
    Scope,
    SkillRef,
    SkillScope,
    SkillSource,
    SkillStatus,
)
from superbrain.core.wire import SCHEMA_VERSION, normalize_call
from superbrain.domain.improvement.review_output import REVIEW_OUTPUT_VERSION
from superbrain.domain.skills.model import compute_skill_closure_digest, render_skill_md
from superbrain.ports.capture import CaptureEventRecord, StagedCaptureEvent
from superbrain.ports.continuity import ExposureEvidence
from superbrain.ports.skill_review import (
    ReviewHostReceipt,
    ReviewProfileFingerprint,
    ReviewProfileState,
    ReviewProfileVerdict,
    ReviewRunRequest,
    ReviewRunResult,
)
from superbrain.storage._restore_epoch import read_restore_epoch
from superbrain.storage.backup import create_policy_backup, create_store_backup
from superbrain.storage.capture_events import KernelCaptureStore
from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS
from superbrain.storage.layout import DataRoot
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.restore import restore_policy, restore_store
from superbrain.storage.runtime import Runtime
from superbrain.storage.sessions import SessionStore
from superbrain.storage.skills import SkillStore
from tests.storage.conftest import maintenance_lease
from tests.support.clock import FakeClock
from tests.support.inc2_fixture import open_kernel_job_runtime, reopen_kernel_job_runtime
from tests.support.inc2_transport import register_workspace_direct
from tests.support.kernel_auth import SeededCredential, seed_principal_and_credential
from tests.support.rereview_1d666f5 import ssh_enrollment

_ROOT = Path(__file__).resolve().parents[2]
_OPENROUTER_RECEIPT_PATH = _ROOT / "docs" / "notes" / "sp4-0-receipts" / "claude-code-openrouter-o9-receipt.json"
_BASE_TIME = dt.datetime(2026, 12, 7, 10, 0, 0, tzinfo=dt.UTC)


def _load_receipt(path: Path, *, observed_at: dt.datetime) -> ReviewHostReceipt:
    raw = json.loads(path.read_text(encoding="utf-8"))
    rcpt = ReviewHostReceipt.from_dict(raw)
    obs = observed_at.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return ReviewHostReceipt.build(
        receipt_id=rcpt.receipt_id,
        receipt_kind=rcpt.receipt_kind,
        observer_channel_id=rcpt.observer_channel_id,
        build_digest=rcpt.build_digest,
        fingerprint=rcpt.fingerprint,
        probes=rcpt.probes,
        observed_at=obs,
    )


@dataclass
class _RunnerStep:
    raw_bytes: bytes | None
    timed_out: bool = False
    exit_code: int = 0
    on_run: Callable[[], None] | None = None


class _MockReviewRunner:
    """In-process ``ReviewRunnerPort`` producing controlled SP4 outputs with optional mid-run mutation hooks."""

    def __init__(self, steps: list[_RunnerStep]) -> None:
        self._steps = list(steps)
        self.prompts: list[bytes] = []
        self.spawn_count = 0

    def run(
        self,
        *,
        receipt: ReviewHostReceipt | None,
        current_fingerprint: ReviewProfileFingerprint,
        request: ReviewRunRequest,
        now: dt.datetime | None = None,
    ) -> ReviewRunResult:
        del receipt, current_fingerprint, now
        self.spawn_count += 1
        self.prompts.append(request.prompt_text.encode("utf-8"))
        step = self._steps.pop(0)
        if step.on_run is not None:
            step.on_run()
        out_path: Path | None = None
        if step.raw_bytes is not None:
            out_path = request.scratch_dir / f"review_out_{self.spawn_count}.json"
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(step.raw_bytes)
        return ReviewRunResult(
            spawned=True,
            verdict=ReviewProfileVerdict(ReviewProfileState.VERIFIED, "verified"),
            exit_code=step.exit_code,
            timed_out=step.timed_out,
            fallback_reason=None,
            output_path=out_path,
        )


def _dispatch(
    bridge: KernelBridge,
    rt: Runtime,
    cred: SeededCredential,
    tool: str,
    args: dict[str, JsonValue],
    *,
    scope: Scope | None,
) -> dict[str, Any]:
    payload: dict[str, JsonValue] = {"schema_version": SCHEMA_VERSION, **args}
    call = normalize_call(tool, payload, cred.principal, selected_scope=scope)
    ctx = CallContext(
        principal=cred.principal,
        identity=Identity(rt.store.store_id, rt.lease.epoch, "c1"),
        deadline_ns=9_999_999_999_999,
        selected_scope=scope,
    )
    auth = PrivateRequestAuth(credential_id=cred.credential_id, principal=cred.principal, token=cred.token)
    return cast(dict[str, Any], bridge.dispatch(call, ctx, auth=auth))


def _setup_workspace(
    rt: Runtime,
    clock: FakeClock,
    chk_dir: Path,
    *,
    owner_id: str = "dan",
    alias: str = "repo-sp4-3",
    cap: int = 20,
) -> tuple[SeededCredential, Any, ReviewHostReceipt, ReviewProfileFingerprint]:
    chk_dir.mkdir(parents=True, exist_ok=True)
    cred = seed_principal_and_credential(rt.policy, owner_id=owner_id, harness_id="claude-code", machine_id="mach-1")
    ws = register_workspace_direct(rt, clock, cred.principal, alias=alias, checkout_dir=chk_dir)
    rt.policy.set_repo_policy(
        ws.repo_id,
        provider_egress_enabled=True,
        manual_submission_enabled=True,
        post_session_review_enabled=True,
    )
    rt.policy.set_skill_review_quota_config(
        owner_id=owner_id,
        repo_id=ws.repo_id,
        enabled=True,
        max_reviews_per_day=cap,
    )
    rt.store.reconcile_policy()
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    return cred, ws, rcpt, rcpt.fingerprint


def _seed_ended_task_with_exposure(
    rt: Runtime,
    clock: FakeClock,
    *,
    cred: SeededCredential,
    ws: Any,
    fp: ReviewProfileFingerprint,
    task_id: str,
    raw_sid: str,
    stream: str,
    signal_tag: str,
    principal: Any | None = None,
    end_session: bool = True,
) -> str:
    eff_prin = principal if principal is not None else cred.principal
    sessions = SessionStore(rt.store, rt.policy)
    sess = sessions.bind_session(
        principal_id=eff_prin.principal_id,
        repo_id=ws.repo_id,
        checkout_id=ws.checkout_id,
        harness_id="claude-code",
        raw_session_id=raw_sid,
        now=clock.now(),
    )
    sessions.ensure_task_handoff(
        task_id=task_id,
        repo_id=ws.repo_id,
        checkout_id=ws.checkout_id,
        session_ref=sess.session_ref,
        now=clock.now(),
    )
    seg = sessions.open_or_switch_segment(
        session_ref=sess.session_ref,
        checkout_id=ws.checkout_id,
        profile=fp.recipient_profile,
        now=clock.now(),
    )
    record_material_event(
        rt,
        clock,
        cred_principal_id=eff_prin.principal_id,
        ws=ws,
        session_ref=sess.session_ref,
        task_id=task_id,
        segment_id=seg.segment_id,
        stream=stream,
        seq=1,
        signal_tag=signal_tag,
    )
    if end_session:
        clock.advance(dt.timedelta(seconds=2))
        sessions.record_session_event(
            session_ref=sess.session_ref,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            task_id=task_id,
            producer_stream=f"{stream}-end",
            event=CaptureEventRecord(
                event_id=f"evt-end-{new_id()}",
                producer_stream=f"{stream}-end",
                sequence=100,
                harness_id="claude-code",
                kind="session_end",
                recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                payload={"summary": f"ended {signal_tag}"},
                session_ref=sess.session_ref,
            ),
            now=clock.now(),
        )
    return sess.session_ref


def record_material_event(
    rt: Runtime,
    clock: FakeClock,
    *,
    cred_principal_id: str,
    ws: Any,
    session_ref: str,
    task_id: str,
    segment_id: str,
    stream: str,
    seq: int,
    signal_tag: str,
) -> str:
    clock.advance(dt.timedelta(seconds=1))
    ev_id = f"evt-{new_id()}"
    payload: dict[str, JsonValue] = {
        "command": f"pytest -k {signal_tag}-{seq}",
        "exit_code": 0,
        "signal": "error_fixed",
    }
    raw_bytes = canonical_json(payload)
    dig = digest_bytes(raw_bytes)
    rec = CaptureEventRecord(
        event_id=ev_id,
        producer_stream=stream,
        sequence=seq,
        harness_id="claude-code",
        kind="tool_post",
        recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        payload=payload,
        session_ref=session_ref,
        source_metadata={"channel_kind": "model_io", "summary_kind": "command_exit"},
    )
    cap = KernelCaptureStore(rt.store)
    sessions = SessionStore(rt.store, rt.policy)

    def _link_tx(db: sqlite3.Connection, item: StagedCaptureEvent) -> None:
        sessions.link_committed_event_in_tx(
            db,
            event=item.record,
            payload_digest=item.payload_digest,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
        )

    cap.commit_staged_batch(
        producer_stream=stream,
        repo_id=ws.repo_id,
        checkout_id=ws.checkout_id,
        principal_id=cred_principal_id,
        events=(StagedCaptureEvent(rec, raw_bytes, dig, "tool_observed", "verified_host"),),
        gaps=(),
        now=clock.now(),
        on_event_committed_in_tx=_link_tx,
    )
    sessions.record_capture_exposure(
        event_id=ev_id,
        item_ref=ev_id,
        item_digest=dig,
        segment_id=segment_id,
        exposure_evidence=ExposureEvidence.SENT_TO_RECIPIENT,
        completed_model_call_id=f"mc-{signal_tag}-{seq}",
        recorded_at=clock.now(),
    )
    return ev_id


def _build_svc(
    rt: Runtime,
    clock: FakeClock,
    rcpt: ReviewHostReceipt,
    fp: ReviewProfileFingerprint,
    *,
    runner: Any = None,
) -> Any:
    svc = build_default_skill_review_service(
        rt=rt,
        clock=clock,
        writer_epoch=rt.lease.epoch,
        host_receipt=rcpt,
        current_fingerprint=fp,
        skill_store=SkillStore(rt.store, rt.policy),
        review_runner=runner,
    )
    assert svc is not None
    return svc


def test_sp4_3_draft_and_patch_commit_invariants_and_privacy_filter(trusted_tmp: Path) -> None:
    """Transactional draft/patch commit writes only Evidence/Episode/project SkillRevision; privacy fails closed."""
    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-3-commit"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-3-commit")
    try:
        cred, ws, rcpt, fp = _setup_workspace(rt, clock, trusted_tmp / "chk-commit")
        skills = SkillStore(rt.store, rt.policy)

        # Seed existing OWNER default head and pinned skill family to prove SP4-3 never alters them
        owner_sec = {
            "when_to_use": "Owner baseline verification",
            "procedure": "Run pytest",
            "pitfalls": "Avoid stale cache",
            "verification": "pytest -q passes",
            "harness_notes": None,
        }
        owner_md = render_skill_md(
            title="Owner Verify Skill",
            when_to_use=owner_sec["when_to_use"] or "",
            procedure=owner_sec["procedure"] or "",
            pitfalls=owner_sec["pitfalls"] or "",
            verification=owner_sec["verification"] or "",
        )
        owner_dig, _ = compute_skill_closure_digest(owner_md, ())
        owner_ref = SkillRef(skill_id="sk-owner-1", revision_epoch=0, revision=1, digest=owner_dig)
        skills.create_and_activate_revision(
            ref=owner_ref,
            family_id="fam-owner-1",
            variant_key="default",
            owner_id=cred.principal.owner_id,
            scope=SkillScope.OWNER,
            repo_key="*",
            source=SkillSource.AGENT_REPORTED,
            title="Owner Verify Skill",
            l0_summary="Owner baseline verification",
            skill_md_bytes=owner_md,
            resources=(),
            tags=("pytest",),
            capabilities=("test",),
            principal_id=cred.principal.principal_id,
            approval_id="apr-owner-1",
            now=clock.now(),
            sections=owner_sec,
        )
        pin_sec = {
            "when_to_use": "Pinned repo verification",
            "procedure": "Run ruff and mypy",
            "pitfalls": "Missing lockfile",
            "verification": "ruff passes",
            "harness_notes": None,
        }
        pin_md = render_skill_md(
            title="Pinned Repo Skill",
            when_to_use=pin_sec["when_to_use"] or "",
            procedure=pin_sec["procedure"] or "",
            pitfalls=pin_sec["pitfalls"] or "",
            verification=pin_sec["verification"] or "",
        )
        pin_dig, _ = compute_skill_closure_digest(pin_md, ())
        pin_ref = SkillRef(skill_id="sk-pin-1", revision_epoch=0, revision=1, digest=pin_dig)
        skills.create_and_activate_revision(
            ref=pin_ref,
            family_id="fam-pin-1",
            variant_key="default",
            owner_id=cred.principal.owner_id,
            scope=SkillScope.PROJECT,
            repo_key=ws.repo_id,
            source=SkillSource.AGENT_REPORTED,
            title="Pinned Repo Skill",
            l0_summary="Pinned repo verification",
            skill_md_bytes=pin_md,
            resources=(),
            tags=("lint",),
            capabilities=("lint",),
            principal_id=cred.principal.principal_id,
            approval_id="apr-pin-1",
            now=clock.now(),
            sections=pin_sec,
        )
        skills.pin_family(
            repo_id=ws.repo_id,
            family_id="fam-pin-1",
            ref=pin_ref,
            owner_id=cred.principal.owner_id,
            scope=SkillScope.PROJECT,
            repo_key=ws.repo_id,
            variant_key="default",
            principal_id=cred.principal.principal_id,
            now=clock.now(),
        )

        t_draft = f"task-draft-{new_id()}"
        t_script = f"task-script-{new_id()}"
        t_secret = f"task-secret-{new_id()}"
        t_patch_owner = f"task-patch-owner-{new_id()}"
        t_patch_proj = f"task-patch-proj-{new_id()}"
        s_draft = _seed_ended_task_with_exposure(
            rt, clock, cred=cred, ws=ws, fp=fp, task_id=t_draft, raw_sid="RAW-DR", stream="st-dr", signal_tag="dr"
        )
        s_script = _seed_ended_task_with_exposure(
            rt, clock, cred=cred, ws=ws, fp=fp, task_id=t_script, raw_sid="RAW-SC", stream="st-sc", signal_tag="sc"
        )
        s_secret = _seed_ended_task_with_exposure(
            rt, clock, cred=cred, ws=ws, fp=fp, task_id=t_secret, raw_sid="RAW-SE", stream="st-se", signal_tag="se"
        )
        s_po = _seed_ended_task_with_exposure(
            rt, clock, cred=cred, ws=ws, fp=fp, task_id=t_patch_owner, raw_sid="RAW-PO", stream="st-po", signal_tag="po"
        )
        s_pp = _seed_ended_task_with_exposure(
            rt, clock, cred=cred, ws=ws, fp=fp, task_id=t_patch_proj, raw_sid="RAW-PP", stream="st-pp", signal_tag="pp"
        )

        # Prepare step 1: plain draft, step 2: script draft, step 3: privacy secret draft, step 4: patch off OWNER
        plain_draft_out = canonical_json({
            "schema_version": REVIEW_OUTPUT_VERSION,
            "outcome": "candidate",
            "cost_usd": "0.14",
            "candidate": {
                "kind": "draft",
                "title": "Pytest Isolate Cache",
                "when_to_use": "When pytest leaves stale bytecode",
                "procedure": "1. Run pytest with clean pycache",
                "pitfalls": "Avoid modifying shared cache directories",
                "verification": "Verify pytest exits 0",
                "tags": ["pytest"],
                "capabilities": ["test"],
            },
        })
        script_draft_out = canonical_json({
            "schema_version": REVIEW_OUTPUT_VERSION,
            "outcome": "candidate",
            "cost_usd": "0.15",
            "candidate": {
                "kind": "draft",
                "title": "Scripted Check Runner",
                "when_to_use": "When running helper script",
                "procedure": "1. Execute script after audit",
                "pitfalls": "Avoid running untrusted script",
                "verification": "Script outputs ok",
                "resources": [
                    {
                        "name": "scripts/check.sh",
                        "encoding": "utf-8",
                        "content": "#!/bin/sh\necho ok\n",
                        "executable": True,
                    }
                ],
            },
        })
        secret_draft_out = canonical_json({
            "schema_version": REVIEW_OUTPUT_VERSION,
            "outcome": "candidate",
            "cost_usd": "0.18",
            "candidate": {
                "kind": "draft",
                "title": "Leaked Credential Skill",
                "when_to_use": "When authenticating API",
                "procedure": "1. Use AKIAIOSFODNN7EXAMPLE to log in",
                "pitfalls": "Never commit keys",
                "verification": "Check status",
            },
        })
        patch_owner_out = canonical_json({
            "schema_version": REVIEW_OUTPUT_VERSION,
            "outcome": "candidate",
            "cost_usd": "0.16",
            "candidate": {
                "kind": "patch",
                "base_ref": owner_ref.to_dict(),
                "procedure": "Run pytest with -q and strict warnings",
                "verification": "pytest -q -W error passes",
            },
        })

        runner = _MockReviewRunner([
            _RunnerStep(plain_draft_out),
            _RunnerStep(script_draft_out),
            _RunnerStep(secret_draft_out),
            _RunnerStep(patch_owner_out),
        ])
        svc = _build_svc(rt, clock, rcpt, fp, runner=runner)

        # A. Plain text draft commit
        a_dr = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_draft, session_ref=s_draft, principal=cred.principal,
        )
        assert a_dr.admitted and a_dr.job_id is not None
        out_dr = svc.execute_review_job(job_id=a_dr.job_id)
        assert out_dr.window_status == "succeeded_draft" and out_dr.result_ref is not None
        assert out_dr.episode_id is not None and len(out_dr.evidence_ids) == 1

        rev_row = rt.store._db.execute(
            "SELECT scope, repo_key, source, status, created_by_principal, family_id "
            "FROM skill_revisions WHERE skill_id = ? AND revision = ?",
            (out_dr.result_ref.skill_id, out_dr.result_ref.revision),
        ).fetchone()
        assert rev_row == ("project", ws.repo_id, "agent_reported", "active", "system:worker:skill-review", rev_row[5])
        ep_row = rt.store._db.execute(
            "SELECT task_id, principal_id, evidence_ids_json FROM episodes WHERE episode_id = ?",
            (out_dr.episode_id,),
        ).fetchone()
        assert ep_row is not None and str(ep_row[0]) == t_draft
        assert json.loads(str(ep_row[2])) == list(out_dr.evidence_ids)
        ev_cnt = rt.store._db.execute(
            "SELECT COUNT(*) FROM episode_evidence WHERE evidence_id = ?", (out_dr.evidence_ids[0],)
        ).fetchone()[0]
        assert int(ev_cnt) == 1
        assert rt.store._db.execute("SELECT COUNT(*) FROM p_proposals_proposals").fetchone()[0] == 0
        assert rt.store._db.execute("SELECT COUNT(*) FROM skill_default_proposals").fetchone()[0] == 0
        assert rt.policy._db.execute("SELECT COUNT(*) FROM skill_activation_grants").fetchone()[0] == 0
        assert rt.policy._db.execute("SELECT COUNT(*) FROM skill_promotion_grants").fetchone()[0] == 0
        # Replay must reuse existing succeeded_draft without writing a 2nd revision
        replay_dr = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_draft, session_ref=s_draft, principal=cred.principal,
        )
        assert (
            replay_dr.admitted is False
            and replay_dr.job_id == a_dr.job_id
            and replay_dr.reason_code == "succeeded_draft"
        )

        # B. Script draft -> pending_approval
        a_sc = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_script, session_ref=s_script, principal=cred.principal,
        )
        assert a_sc.admitted and a_sc.job_id is not None
        out_sc = svc.execute_review_job(job_id=a_sc.job_id)
        assert out_sc.window_status == "succeeded_draft" and out_sc.result_ref is not None
        sc_status = skills.get_status_by_ref(out_sc.result_ref)
        assert sc_status is SkillStatus.PENDING_APPROVAL

        # C. Privacy filter violation -> discarded(privacy_filter_rejected), no skill written, accounting kept!
        a_se = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_secret, session_ref=s_secret, principal=cred.principal,
        )
        assert a_se.admitted and a_se.job_id is not None
        out_se = svc.execute_review_job(job_id=a_se.job_id)
        assert out_se.window_status == "discarded" and out_se.reason_code == "privacy_filter_rejected"
        assert out_se.spawned is True and out_se.result_ref is None and out_se.episode_id is None
        inv_se = rt.policy._db.execute(
            "SELECT state, counted, cost_usd FROM skill_review_invocations WHERE job_id = ?", (a_se.job_id,)
        ).fetchone()
        assert inv_se == ("settled", 1, "0.18")

        # D. Patch against OWNER skill creates repo-local PROJECT revision, leaving OWNER head & pins untouched
        a_po = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_patch_owner, session_ref=s_po, principal=cred.principal,
        )
        assert a_po.admitted and a_po.job_id is not None
        out_po = svc.execute_review_job(job_id=a_po.job_id)
        assert out_po.window_status == "succeeded_patch" and out_po.result_ref is not None
        po_rev = skills.read_revision_by_ref(out_po.result_ref)
        assert po_rev is not None and po_rev.scope is SkillScope.PROJECT and po_rev.repo_key == ws.repo_id
        assert po_rev.family_id == "fam-owner-1" and po_rev.source is SkillSource.AGENT_REPORTED
        # Patch off that new PROJECT revision creates revision N+1 on PROJECT head
        patch_proj_out = canonical_json({
            "schema_version": REVIEW_OUTPUT_VERSION,
            "outcome": "candidate",
            "cost_usd": "0.12",
            "candidate": {
                "kind": "patch",
                "base_ref": out_po.result_ref.to_dict(),
                "pitfalls": "Also watch pytest tmpdir permissions",
            },
        })
        runner._steps.append(_RunnerStep(patch_proj_out))
        a_pp = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_patch_proj, session_ref=s_pp, principal=cred.principal,
        )
        assert a_pp.admitted and a_pp.job_id is not None
        out_pp = svc.execute_review_job(job_id=a_pp.job_id)
        assert out_pp.window_status == "succeeded_patch" and out_pp.result_ref is not None
        assert out_pp.result_ref.revision > out_po.result_ref.revision

        # Owner default head & pinned family remain completely untouched
        owner_head = rt.store._db.execute(
            "SELECT head_skill_id, head_revision, head_digest FROM skill_heads "
            "WHERE family_id = 'fam-owner-1' AND scope = 'owner' AND repo_key = '*' AND variant_key = 'default'"
        ).fetchone()
        assert owner_head == (owner_ref.skill_id, owner_ref.revision, owner_ref.digest)
        pin_cur = skills.get_pin(repo_id=ws.repo_id, family_id="fam-pin-1")
        assert pin_cur is not None and pin_cur.ref == pin_ref
        assert rt.store._db.execute("SELECT COUNT(*) FROM p_proposals_proposals").fetchone()[0] == 0
        assert rt.store._db.execute("SELECT COUNT(*) FROM skill_default_proposals").fetchone()[0] == 0
        assert rt.policy._db.execute("SELECT COUNT(*) FROM skill_activation_grants").fetchone()[0] == 0
        assert rt.policy._db.execute("SELECT COUNT(*) FROM skill_promotion_grants").fetchone()[0] == 0
    finally:
        rt.close()


def test_sp4_3_concurrent_commit_conflicts_w2_and_accounting_settlement(trusted_tmp: Path) -> None:
    """Case 98: mid-job conflict gates discard commit, W2 commits, outcome_unknown & rollover keep accounting."""
    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-3-conflicts"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-3-conf")
    try:
        cred, ws, rcpt, fp = _setup_workspace(rt, clock, trusted_tmp / "chk-conf", cap=20)
        valid_draft = canonical_json({
            "schema_version": REVIEW_OUTPUT_VERSION,
            "outcome": "candidate",
            "cost_usd": "0.21",
            "candidate": {
                "kind": "draft",
                "title": "Concurrent Gate Skill",
                "when_to_use": "When testing gates",
                "procedure": "1. Verify preconditions",
                "pitfalls": "Avoid stale commit",
                "verification": "Checks pass",
            },
        })

        # 1. Concurrent agent skill submission mid-job -> discarded(agent_already_submitted_skill), 0 skills, counted=1
        t1 = f"task-ag-{new_id()}"
        s1 = _seed_ended_task_with_exposure(
            rt, clock, cred=cred, ws=ws, fp=fp, task_id=t1, raw_sid="RAW-AG", stream="st-ag", signal_tag="ag"
        )

        def _inject_agent_skill() -> None:
            ep = new_id()
            with rt.store._immediate() as db:
                db.execute(
                    "INSERT INTO episodes (episode_id, task_id, owner_id, repo_id, checkout_id, "
                    "principal_id, session_ref, has_handoff_op, evidence_ids_json, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, 0, '[]', ?)",
                    (
                        ep,
                        t1,
                        cred.principal.owner_id,
                        ws.repo_id,
                        ws.checkout_id,
                        cred.principal.principal_id,
                        s1,
                        "2026-12-07T10:05:00Z",
                    ),
                )
                db.execute(
                    "INSERT INTO skill_submission_outcomes "
                    "(episode_id, owner_id, repo_id, principal_id, payload_json, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        ep, cred.principal.owner_id, ws.repo_id, cred.principal.principal_id,
                        json.dumps({"status": "stored", "skill_ref": {"skill_id": "sk-ag-1", "revision": 1}}),
                        "2026-12-07T10:05:00Z",
                    ),
                )

        # 2. User disables post_session_review mid-job -> discarded(flag_disabled), 0 skills, counted=1
        t2 = f"task-fl-{new_id()}"
        s2 = _seed_ended_task_with_exposure(
            rt, clock, cred=cred, ws=ws, fp=fp, task_id=t2, raw_sid="RAW-FL", stream="st-fl", signal_tag="fl"
        )

        def _disable_flag_mid_job() -> None:
            rt.policy.set_repo_policy(
                ws.repo_id,
                provider_egress_enabled=True,
                manual_submission_enabled=True,
                post_session_review_enabled=False,
            )

        # 3. Session reopens mid-job -> discarded(session_reopened), W2 after new material succeeds!
        t3 = f"task-re-{new_id()}"
        s3 = _seed_ended_task_with_exposure(
            rt, clock, cred=cred, ws=ws, fp=fp, task_id=t3, raw_sid="RAW-RE", stream="st-re", signal_tag="re"
        )
        sessions = SessionStore(rt.store, rt.policy)

        def _reopen_session_mid_job() -> None:
            with rt.store._immediate() as db:
                db.execute("UPDATE sessions SET state = 'active' WHERE session_ref = ?", (s3,))

        runner = _MockReviewRunner([
            _RunnerStep(valid_draft, on_run=_inject_agent_skill),
            _RunnerStep(valid_draft, on_run=_disable_flag_mid_job),
            _RunnerStep(valid_draft, on_run=_reopen_session_mid_job),
        ])
        svc = _build_svc(rt, clock, rcpt, fp, runner=runner)

        j1 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t1, session_ref=s1, principal=cred.principal,
        ).job_id
        out1 = svc.execute_review_job(job_id=j1)
        assert out1.window_status == "discarded" and out1.reason_code == "agent_already_submitted_skill"

        j2 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t2, session_ref=s2, principal=cred.principal,
        ).job_id
        out2 = svc.execute_review_job(job_id=j2)
        assert out2.window_status == "discarded" and out2.reason_code == "flag_disabled"

        rt.policy.set_repo_policy(
            ws.repo_id, provider_egress_enabled=True, manual_submission_enabled=True, post_session_review_enabled=True
        )
        j3 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t3, session_ref=s3, principal=cred.principal,
        ).job_id
        out3 = svc.execute_review_job(job_id=j3)
        assert out3.window_status == "discarded" and out3.reason_code == "session_reopened"
        assert rt.store._db.execute("SELECT COUNT(*) FROM skill_revisions").fetchone()[0] == 0

        # End s3 again with new material -> W2 admits and commits draft skill!
        seg3 = rt.store._db.execute("SELECT active_segment_id FROM sessions WHERE session_ref = ?", (s3,)).fetchone()[0]
        record_material_event(
            rt, clock, cred_principal_id=cred.principal.principal_id, ws=ws,
            session_ref=s3, task_id=t3, segment_id=str(seg3), stream="st-re-2", seq=2, signal_tag="re2",
        )
        sessions.record_session_event(
            session_ref=s3, repo_id=ws.repo_id, checkout_id=ws.checkout_id, task_id=t3, producer_stream="st-re-2-end",
            event=CaptureEventRecord(
                event_id=f"evt-end-{new_id()}", producer_stream="st-re-2-end", sequence=101,
                harness_id="claude-code", kind="session_end",
                recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                payload={"summary": "re-ended"}, session_ref=s3,
            ),
            now=clock.now(),
        )
        runner._steps.append(_RunnerStep(valid_draft))
        ad_w2 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t3, session_ref=s3, principal=cred.principal,
        )
        assert ad_w2.admitted and ad_w2.window_no == 2 and ad_w2.job_id is not None
        out_w2 = svc.execute_review_job(job_id=ad_w2.job_id)
        assert out_w2.window_status == "succeeded_draft" and out_w2.result_ref is not None

        # Zero-spawn pre-send failure (runner missing -> profile_unverified) must release quota reservation (counted=0)
        t_zero = f"task-zsp-{new_id()}"
        s_zero = _seed_ended_task_with_exposure(
            rt, clock, cred=cred, ws=ws, fp=fp, task_id=t_zero, raw_sid="RAW-ZS", stream="st-zs", signal_tag="zs"
        )
        svc_norun = _build_svc(rt, clock, rcpt, fp, runner=None)
        j_zs = svc_norun.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_zero, session_ref=s_zero, principal=cred.principal,
        ).job_id
        out_zs = svc_norun.execute_review_job(job_id=j_zs)
        assert (
            out_zs.spawned is False
            and out_zs.window_status == "cancelled"
            and out_zs.reason_code == "profile_unverified"
        )
        inv_zs = rt.policy._db.execute(
            "SELECT state, counted, spawned FROM skill_review_invocations WHERE job_id = ?", (j_zs,)
        ).fetchone()
        assert inv_zs == ("settled", 0, 0)

        # Parse error & Timeout produce counted=1, cost='unknown', late_usage, & retain accounting across UTC rollover
        t_pe = f"task-pe-{new_id()}"
        s_pe = _seed_ended_task_with_exposure(
            rt, clock, cred=cred, ws=ws, fp=fp, task_id=t_pe, raw_sid="RAW-PE", stream="st-pe", signal_tag="pe"
        )
        t4 = f"task-to-{new_id()}"
        s4 = _seed_ended_task_with_exposure(
            rt, clock, cred=cred, ws=ws, fp=fp, task_id=t4, raw_sid="RAW-TO", stream="st-to", signal_tag="to"
        )
        runner._steps.append(_RunnerStep(b"{invalid-json"))
        runner._steps.append(_RunnerStep(None, timed_out=True, exit_code=124))
        j_pe = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_pe, session_ref=s_pe, principal=cred.principal,
        ).job_id
        out_pe = svc.execute_review_job(job_id=j_pe)
        assert out_pe.window_status == "discarded" and out_pe.reason_code == "parse_error" and out_pe.spawned is True
        j4 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t4, session_ref=s4, principal=cred.principal,
        ).job_id
        out4 = svc.execute_review_job(job_id=j4)
        assert out4.window_status == "cancelled" and out4.spawned is True and out4.cost_usd == "unknown"
        rev_inv_id = rt.policy.read_skill_review_invocation_id(j4, 1)
        prov_inv_row = rt.store._db.execute(
            "SELECT invocation_id FROM p_provider_invocations_state WHERE job_id = ? ORDER BY attempt DESC LIMIT 1",
            (j4,),
        ).fetchone()
        assert rev_inv_id is not None and prov_inv_row is not None
        svc.record_late_usage(
            provider_invocation_id=str(prov_inv_row[0]), review_invocation_id=rev_inv_id, cost_usd="0.33"
        )
        q_day1 = rt.policy.read_skill_review_quota_status(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, utc_day="2026-12-07"
        )
        assert q_day1.used_today == 6 and q_day1.max_reviews_per_day == 20 and q_day1.remaining == 14
        unk_cnt = rt.policy._db.execute(
            "SELECT COUNT(*) FROM skill_review_invocations "
            "WHERE owner_id = ? AND repo_id = ? AND utc_day = '2026-12-07' AND counted = 1 AND cost_usd = 'unknown'",
            (cred.principal.owner_id, ws.repo_id),
        ).fetchone()[0]
        assert int(unk_cnt) == 1
        # Unconfigured repo fails closed at max_reviews_per_day == 0
        unconf_q = rt.policy.read_skill_review_quota_status(
            owner_id=cred.principal.owner_id, repo_id="repo-unconfigured-0001", utc_day="2026-12-07"
        )
        assert unconf_q.enabled is False and unconf_q.max_reviews_per_day == 0 and unconf_q.remaining == 0
        clock.set(dt.datetime(2026, 12, 8, 0, 0, 2, tzinfo=dt.UTC))
        q_day2 = rt.policy.read_skill_review_quota_status(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, utc_day="2026-12-08"
        )
        assert q_day2.used_today == 0 and q_day2.max_reviews_per_day == 20 and q_day2.remaining == 20
    finally:
        rt.close()


def test_sp4_3_commit_and_two_store_restore(trusted_tmp: Path) -> None:
    """Case 108: transactional draft/no_candidate + two-store restore yields result_lost & retains accounting."""
    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-3-restore"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-3-res")
    bkp_empty = create_store_backup(rt.store, os_, clock.now())
    try:
        cred, ws, rcpt, fp = _setup_workspace(rt, clock, trusted_tmp / "chk-res", cap=20)
        t_dr = f"task-res-dr-{new_id()}"
        t_nc = f"task-res-nc-{new_id()}"
        s_dr = _seed_ended_task_with_exposure(
            rt, clock, cred=cred, ws=ws, fp=fp, task_id=t_dr, raw_sid="RAW-RDR", stream="st-rdr", signal_tag="rdr"
        )
        s_nc = _seed_ended_task_with_exposure(
            rt, clock, cred=cred, ws=ws, fp=fp, task_id=t_nc, raw_sid="RAW-RNC", stream="st-rnc", signal_tag="rnc"
        )
        clock.advance(dt.timedelta(seconds=2))
        bkp_pre_review = create_store_backup(rt.store, os_, clock.now())

        draft_json = canonical_json({
            "schema_version": REVIEW_OUTPUT_VERSION,
            "outcome": "candidate",
            "cost_usd": "0.19",
            "candidate": {
                "kind": "draft",
                "title": "Restorable Review Skill",
                "when_to_use": "When verifying restore continuity",
                "procedure": "1. Restore backup cleanly",
                "pitfalls": "Avoid dropped markers",
                "verification": "Marker survives restore",
            },
        })
        nc_json = canonical_json({
            "schema_version": REVIEW_OUTPUT_VERSION,
            "outcome": "no_candidate",
            "cost_usd": "0.07",
        })
        runner = _MockReviewRunner([_RunnerStep(draft_json), _RunnerStep(nc_json)])
        svc = _build_svc(rt, clock, rcpt, fp, runner=runner)

        adm_dr = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_dr, session_ref=s_dr, principal=cred.principal,
        )
        adm_nc = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_nc, session_ref=s_nc, principal=cred.principal,
        )
        assert adm_dr.admitted and adm_dr.job_id is not None and adm_nc.admitted and adm_nc.job_id is not None
        out_dr = svc.process_next_queued_review()
        out_nc = svc.process_next_queued_review()
        assert out_dr is not None and out_dr.window_status == "succeeded_draft" and out_dr.result_ref is not None
        assert out_nc is not None and out_nc.window_status == "succeeded_no_candidate" and out_nc.result_ref is None
        clock.advance(dt.timedelta(seconds=2))
        bkp_policy = create_policy_backup(rt.policy, os_, clock.now())
        store_id = rt.store.store_id
        dr_job_id = adm_dr.job_id
        nc_job_id = adm_nc.job_id
    finally:
        rt.close()

    # Two-store restore: empty -> pre_review on brain.db + policy backup on policy.db
    for bkp_store in (bkp_empty, bkp_pre_review):
        clock.advance(dt.timedelta(seconds=5))
        with maintenance_lease(root_path, os_) as (root, lease):
            pol = PolicyStore.open(root, lease, os_, migrations=KERNEL_POLICY_MIGRATIONS)
            try:
                restore_store(root, lease, os_, bkp_store, pol, clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
            finally:
                pol.close()
    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, os_) as (root, lease):
        restore_policy(
            root, lease, os_, bkp_policy, store_id=store_id, now=clock.now(), migrations=KERNEL_POLICY_MIGRATIONS
        )

    rt2 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        zero_spawn_runner = _MockReviewRunner([])
        svc2 = _build_svc(rt2, clock, rcpt, fp, runner=zero_spawn_runner)
        for tid, expected_jid in ((t_dr, dr_job_id), (t_nc, nc_job_id)):
            sref = s_dr if tid == t_dr else s_nc
            res = svc2.trigger_post_session_review(
                owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                task_id=tid, session_ref=sref, principal=cred.principal,
            )
            assert (
                res.admitted is False
                and res.reason_code == "skill_review_result_lost"
                and res.job_id == expected_jid
            )
        assert zero_spawn_runner.spawn_count == 0
        # Carried-forward accounting counts remain intact across two-store restore
        invs = rt2.policy._db.execute(
            "SELECT COUNT(*), SUM(counted) FROM skill_review_invocations WHERE owner_id = ? AND repo_id = ?",
            (cred.principal.owner_id, ws.repo_id),
        ).fetchone()
        assert invs == (2, 2)
    finally:
        rt2.close()


def test_sp4_3_history_unknown_and_accounting_lock(trusted_tmp: Path) -> None:
    """Case 108 DR: missing live brain.db -> history_unknown; missing/divergent policy.db -> accounting_locked."""
    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-3-hist"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-3-hist")
    bkp_empty = create_store_backup(rt.store, os_, clock.now())
    try:
        cred, ws, rcpt, fp = _setup_workspace(rt, clock, trusted_tmp / "chk-hist", cap=20)
        signer_id = rt.policy.enroll_first_signer(
            ssh_enrollment("sp4-hist-rec", owner_id=cred.principal.owner_id)
        ).signer_id
        bkp_pol_pre = create_policy_backup(rt.policy, os_, clock.now())
        t_u = f"task-u-{new_id()}"
        s_u = _seed_ended_task_with_exposure(
            rt, clock, cred=cred, ws=ws, fp=fp, task_id=t_u, raw_sid="RAW-HIST-U", stream="st-hu", signal_tag="hu"
        )
        clock.advance(dt.timedelta(seconds=2))
        bkp_with_u = create_store_backup(rt.store, os_, clock.now())

        # Consume 2 real invocations on Day 1 BEFORE policy loss
        nc_json = canonical_json({
            "schema_version": REVIEW_OUTPUT_VERSION,
            "outcome": "no_candidate",
            "cost_usd": "0.08",
        })
        runner = _MockReviewRunner([_RunnerStep(nc_json), _RunnerStep(nc_json)])
        svc = _build_svc(rt, clock, rcpt, fp, runner=runner)
        for idx in range(2):
            ti = f"task-pre-{idx}-{new_id()}"
            si = _seed_ended_task_with_exposure(
                rt,
                clock,
                cred=cred,
                ws=ws,
                fp=fp,
                task_id=ti,
                raw_sid=f"RAW-HP-{idx}",
                stream=f"st-hp-{idx}",
                signal_tag=f"hp-{idx}",
            )
            adm = svc.trigger_post_session_review(
                owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                task_id=ti, session_ref=si, principal=cred.principal,
            )
            assert adm.admitted and adm.job_id is not None
            svc.execute_review_job(job_id=adm.job_id)
        store_id = rt.store.store_id
    finally:
        rt.close()

    # 1. Restore divergent policy snapshot (live carried forward -> locked) & lose live brain.db (history_unknown)
    dr = DataRoot.at(root_path)
    for victim in (
        dr.store_db, dr.store_db.with_name("brain.db-wal"), dr.store_db.with_name("brain.db-shm"),
    ):
        if victim.exists():
            victim.unlink()
    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, os_) as (root, lease):
        restore_policy(
            root, lease, os_, bkp_pol_pre, store_id=store_id, now=clock.now(),
            migrations=KERNEL_POLICY_MIGRATIONS,
        )
    for bkp_seq in (bkp_empty, bkp_with_u):
        clock.advance(dt.timedelta(seconds=5))
        with maintenance_lease(root_path, os_) as (root, lease):
            pol = PolicyStore.open(root, lease, os_, migrations=KERNEL_POLICY_MIGRATIONS)
            try:
                restore_store(root, lease, os_, bkp_seq, pol, clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
            finally:
                pol.close()

    rt2 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        draft_json = canonical_json({
            "schema_version": REVIEW_OUTPUT_VERSION,
            "outcome": "candidate",
            "cost_usd": "0.11",
            "candidate": {
                "kind": "draft",
                "title": "Post Restore Clean Skill",
                "when_to_use": "When task runs cleanly post-restore",
                "procedure": "1. Run fresh test",
                "pitfalls": "Avoid old artifacts",
                "verification": "Test passes",
            },
        })
        runner2 = _MockReviewRunner([_RunnerStep(draft_json)])
        svc2 = _build_svc(rt2, clock, rcpt, fp, runner=runner2)

        # Missing live history leaves task U at skill_review_history_unknown (never spawns)
        res_u = svc2.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_u, session_ref=s_u, principal=cred.principal,
        )
        assert res_u.admitted is False and res_u.reason_code == "skill_review_history_unknown"

        # New task AFTER restore hits accounting_locked (cap 0) until operator unlocks!
        t_new = f"task-after-{new_id()}"
        s_new = _seed_ended_task_with_exposure(
            rt2, clock, cred=cred, ws=ws, fp=fp, task_id=t_new, raw_sid="RAW-AFTER", stream="st-af", signal_tag="af"
        )
        q_locked = rt2.policy.read_skill_review_quota_status(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, utc_day="2026-12-07"
        )
        assert q_locked.locked is True and q_locked.remaining == 0 and q_locked.used_today == 2
        locked = svc2.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_new, session_ref=s_new, principal=cred.principal,
        )
        assert locked.admitted is False and locked.reason_code == "accounting_locked"
        assert runner2.spawn_count == 0

        # Unlocking ONLY review lock while general accounting_locks stays locked: execute fails closed, 0 spawn, 0 quota
        rt2.policy.unlock_skill_review_accounting_lock(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, utc_day="2026-12-07", actor="operator:recover"
        )
        q_unlocked = rt2.policy.read_skill_review_quota_status(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, utc_day="2026-12-07"
        )
        assert q_unlocked.locked is False and q_unlocked.used_today == 2 and q_unlocked.remaining == 18
        adm_still = svc2.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_new, session_ref=s_new, principal=cred.principal,
        )
        assert adm_still.admitted and adm_still.job_id is not None
        out_still = svc2.execute_review_job(job_id=adm_still.job_id)
        assert (
            out_still.spawned is False
            and out_still.window_status == "cancelled"
            and out_still.reason_code == "accounting_locked"
        )
        assert runner2.spawn_count == 0
        assert rt2.policy.read_skill_review_quota_status(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, utc_day="2026-12-07"
        ).used_today == 2

        # Reconcile general accounting_locks with owner approval -> fresh task admits & executes cleanly!
        diff_dig = digest_bytes(b'{"reconcile_accounting":true}')
        ep_cur = read_restore_epoch(dr, schema_version=rt2.store.schema_version, os_=os_)
        rev_cur = rt2.policy.policy_revision()
        risk = classify_policy_change_risk(
            widens_capture_or_egress=False, sets_review_harness_or_command=False, reconcile_accounting=True
        )
        subj = policy_change_subject_id(
            repo_id_or_global="global",
            base_policy_revision=rev_cur,
            base_trust_generation=rt2.policy.trust_generation(),
            base_restore_epoch=ep_cur,
            policy_diff_digest=diff_dig,
        )
        nonce = rt2.policy.issue_nonce(action=ApprovalAction.POLICY_CHANGE, subject_id=subj, risk_level=risk)
        apr_msg = ApprovalMessage(
            store_id=store_id,
            owner_id=cred.principal.owner_id,
            trust_generation=rt2.policy.trust_generation(),
            action=ApprovalAction.POLICY_CHANGE,
            subject_id=subj,
            subject_revision=1,
            resource_digests=(ResourceDigest("policy_diff", diff_dig),),
            target_files=(),
            risk_level=risk,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.NONE,
            nonce=nonce.nonce,
            expires_at=nonce.expires_at,
        )
        rt2.policy.reconcile_accounting_locks(
            repo_id_or_global="global",
            base_policy_revision=rev_cur,
            base_restore_epoch=ep_cur,
            policy_diff_digest=diff_dig,
            approval=apr_msg,
            signer_id=signer_id,
            channel=ApprovalChannel.SSH_KEY,
            expected_restore_epoch=ep_cur,
        )
        t_new2 = f"task-after2-{new_id()}"
        s_new2 = _seed_ended_task_with_exposure(
            rt2, clock, cred=cred, ws=ws, fp=fp, task_id=t_new2, raw_sid="RAW-AFTER2", stream="st-af2", signal_tag="af2"
        )
        admitted = svc2.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_new2, session_ref=s_new2, principal=cred.principal,
        )
        assert admitted.admitted and admitted.job_id is not None
        out_new = svc2.execute_review_job(job_id=admitted.job_id)
        assert out_new.window_status == "succeeded_draft" and out_new.result_ref is not None, repr(out_new)
    finally:
        rt2.close()

    # 2. Missing live policy.db DR also locks fail-closed (both review accounting & SP3 DR lock)
    for victim_p in (dr.policy_db, dr.policy_db.with_name("policy.db-wal"), dr.policy_db.with_name("policy.db-shm")):
        if victim_p.exists():
            victim_p.unlink()
    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, os_) as (root, lease):
        restore_policy(
            root, lease, os_, bkp_pol_pre, store_id=store_id, now=clock.now(),
            migrations=KERNEL_POLICY_MIGRATIONS, allow_corrupt_live=True,
        )
    rt3 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        runner3 = _MockReviewRunner([])
        svc3 = _build_svc(rt3, clock, rcpt, fp, runner=runner3)
        t_dr2 = f"task-dr2-{new_id()}"
        s_dr2 = _seed_ended_task_with_exposure(
            rt3, clock, cred=cred, ws=ws, fp=fp, task_id=t_dr2, raw_sid="RAW-DR2", stream="st-dr2", signal_tag="dr2"
        )
        res_dr2 = svc3.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_dr2, session_ref=s_dr2, principal=cred.principal,
        )
        assert res_dr2.admitted is False and res_dr2.reason_code == "accounting_locked"
        assert runner3.spawn_count == 0
    finally:
        rt3.close()


def test_sp4_3_prepare_task_latency_budget_and_blocked_fallback(trusted_tmp: Path) -> None:
    """Cases 90, 98, 108: realistic degraded/pending prepare_task <=1.5s, ACL-filters refs, omits refs when blocked."""
    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-3-prep"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-3-prep")
    try:
        cred, ws, rcpt, fp = _setup_workspace(rt, clock, trusted_tmp / "chk-prep", cap=20)
        other_cred = seed_principal_and_credential(
            rt.policy, owner_id=cred.principal.owner_id, harness_id="codex", machine_id="mach-2"
        )

        # Seed 24 completed tasks + 1 cross-principal unreadable pending task + 1 caller-owned active pending task
        for idx in range(24):
            ti = f"task-hist-{idx:02d}-{new_id()}"
            si = _seed_ended_task_with_exposure(
                rt,
                clock,
                cred=cred,
                ws=ws,
                fp=fp,
                task_id=ti,
                raw_sid=f"RAW-H-{idx}",
                stream=f"st-h-{idx}",
                signal_tag=f"h{idx}",
            )
            rt.store._db.execute(
                "INSERT INTO skill_review_markers "
                "(task_id, owner_id, repo_id, checkout_id, session_ref, principal_id, "
                "marker_kind, job_id, restore_epoch, recorded_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'succeeded_no_candidate', ?, 0, ?)",
                (
                    ti,
                    cred.principal.owner_id,
                    ws.repo_id,
                    ws.checkout_id,
                    si,
                    cred.principal.principal_id,
                    f"job-h-{idx}",
                    "2026-12-07T09:50:00Z",
                ),
            )
        rt.store._db.commit()

        # Unreadable sibling pending task on same checkout owned by another principal
        t_other = f"task-other-{new_id()}"
        _seed_ended_task_with_exposure(
            rt, clock, cred=cred, ws=ws, fp=fp, task_id=t_other, raw_sid="RAW-OTHER",
            stream="st-oth", signal_tag="oth", principal=other_cred.principal,
        )

        # Caller's active degraded/pending task with unreviewed exposed material
        t_pend = f"task-pend-{new_id()}"
        _seed_ended_task_with_exposure(
            rt, clock, cred=cred, ws=ws, fp=fp, task_id=t_pend, raw_sid="RAW-PEND",
            stream="st-pend", signal_tag="pend", principal=cred.principal,
        )

        domain = build_default_handoff_domain(
            rt=rt, clock=clock, writer_epoch=rt.lease.epoch, host_receipt=rcpt, current_fingerprint=fp
        )
        assert domain is not None
        bridge = KernelBridge(store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=domain)

        # 1. Realistic degraded/pending prepare_task must complete within <= 1.5s and expose ONLY readable refs!
        rt.policy.set_repo_policy(
            ws.repo_id, provider_egress_enabled=True, manual_submission_enabled=True, post_session_review_enabled=False
        )
        rt.store.reconcile_policy()
        t0 = time.perf_counter()
        res_pend = _dispatch(
            bridge, rt, cred, "prepare_task",
            {
                "workspace_id": ws.repo_id,
                "checkout_id": ws.checkout_id,
                "description": "Case 90/98 latency & ACL check",
                "idempotency_key": "sp4-3-prep-pend-01",
            },
            scope=Scope(ws.repo_id, ws.checkout_id),
        )
        elapsed_s = time.perf_counter() - t0
        assert res_pend["ok"] is True and elapsed_s <= 1.5
        assert "skill_review_pending" in res_pend["data"]["degraded_codes"]
        seam_pend = res_pend["data"]["skill_review"]
        assert seam_pend["task_id"] == t_pend and seam_pend["reason"] == "flag_disabled"
        refs = seam_pend.get("material_refs", [])
        assert len(refs) == 1
        assert rt.store._db.execute(
            "SELECT task_id FROM session_task_events WHERE event_id = ?", (refs[0]["id"],)
        ).fetchone() == (t_pend,)

        # 2. manual_submission=False -> blocked_by_policy AND material_refs ABSENT!
        rt.policy.set_repo_policy(
            ws.repo_id, provider_egress_enabled=True, manual_submission_enabled=False, post_session_review_enabled=True
        )
        rt.store.reconcile_policy()
        res_blk = _dispatch(
            bridge, rt, cred, "prepare_task",
            {
                "workspace_id": ws.repo_id,
                "checkout_id": ws.checkout_id,
                "description": "Case 98 manual_submission off",
                "idempotency_key": "sp4-3-prep-blk-01",
            },
            scope=Scope(ws.repo_id, ws.checkout_id),
        )
        assert res_blk["ok"] is True
        assert "skill_review_pending" in res_blk["data"]["degraded_codes"]
        seam_blk = res_blk["data"]["skill_review"]
        assert seam_blk["reason"] == "blocked_by_policy" and "material_refs" not in seam_blk

        # 3. Positive twin: re-enable flags & finish active pending task -> skill_review_pending disappears
        rt.policy.set_repo_policy(
            ws.repo_id, provider_egress_enabled=True, manual_submission_enabled=True, post_session_review_enabled=True
        )
        rt.store.reconcile_policy()
        nc_json = canonical_json({
            "schema_version": REVIEW_OUTPUT_VERSION,
            "outcome": "no_candidate",
            "cost_usd": "0.05",
        })
        svc_ok = _build_svc(rt, clock, rcpt, fp, runner=_MockReviewRunner([_RunnerStep(nc_json)]))
        adm_ok = svc_ok.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_pend, session_ref=rt.store._db.execute(
                "SELECT holder_session_ref FROM tasks WHERE task_id = ?", (t_pend,)
            ).fetchone()[0],
            principal=cred.principal,
        )
        assert adm_ok.admitted and adm_ok.job_id is not None
        out_ok = svc_ok.execute_review_job(job_id=adm_ok.job_id)
        assert out_ok.window_status == "succeeded_no_candidate"
        res_clean = _dispatch(
            bridge, rt, cred, "prepare_task",
            {
                "workspace_id": ws.repo_id,
                "checkout_id": ws.checkout_id,
                "description": "Case 90 clean positive twin",
                "idempotency_key": "sp4-3-prep-clean-01",
            },
            scope=Scope(ws.repo_id, ws.checkout_id),
        )
        assert res_clean["ok"] is True
        assert "skill_review_pending" not in res_clean["data"]["degraded_codes"]
        assert res_clean["data"].get("skill_review") is None
    finally:
        rt.close()


def test_sp4_3_prepare_task_acl_principal_checkout_and_ambiguous_session_isolation(trusted_tmp: Path) -> None:
    """Finding 1: newer cross-principal/unreadable/ambiguous tasks & cross-chk markers stay isolated."""
    from superbrain.core.kernel import ObjectRef
    from superbrain.ports.continuity import SessionState
    from superbrain.storage._skill_review_provenance import has_source_read_acl
    from superbrain.storage._skill_review_store import (
        list_pending_auto_review_tasks,
        resolve_task_session_binding,
    )
    from superbrain.storage.skill_review import SkillReviewStoreAdapter

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-3-f1-isolation"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-3-f1-iso")
    try:
        chk1_dir = trusted_tmp / "chk-f1-1"
        chk1_dir.mkdir(parents=True)
        chk2_dir = trusted_tmp / "chk-f1-2"
        chk2_dir.mkdir(parents=True)
        cred = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="claude-code", machine_id="mach-1")
        ws1 = register_workspace_direct(
            rt,
            clock,
            cred.principal,
            alias="repo-f1",
            checkout_dir=chk1_dir,
            remote="https://github.example/dan/repo-transport-a.git",
        )
        ws2 = register_workspace_direct(
            rt,
            clock,
            cred.principal,
            alias="repo-f1-chk2",
            checkout_dir=chk2_dir,
            remote="https://github.example/dan/repo-transport-a.git",
        )
        assert ws1.repo_id == ws2.repo_id and ws1.checkout_id != ws2.checkout_id
        rt.policy.set_repo_policy(
            ws1.repo_id, provider_egress_enabled=True, manual_submission_enabled=True, post_session_review_enabled=True
        )
        rt.policy.set_skill_review_quota_config(
            owner_id=cred.principal.owner_id, repo_id=ws1.repo_id, enabled=True, max_reviews_per_day=20
        )
        rt.store.reconcile_policy()
        rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
        fp = rcpt.fingerprint
        other_cred = seed_principal_and_credential(
            rt.policy, owner_id=cred.principal.owner_id, harness_id="codex", machine_id="mach-f1-2"
        )

        # 1a. Seed caller's task FIRST, then newer cross-principal task SECOND (newer updated_at wins ORDER BY!)
        t_mine = f"task-mine-{new_id()}"
        s_mine = _seed_ended_task_with_exposure(
            rt,
            clock,
            cred=cred,
            ws=ws1,
            fp=fp,
            task_id=t_mine,
            raw_sid="RAW-F1-MINE",
            stream="st-f1-mine",
            signal_tag="mine",
            principal=cred.principal,
        )
        clock.advance(dt.timedelta(seconds=30))
        t_other_newer = f"task-other-newer-{new_id()}"
        _seed_ended_task_with_exposure(
            rt,
            clock,
            cred=cred,
            ws=ws1,
            fp=fp,
            task_id=t_other_newer,
            raw_sid="RAW-F1-OTH",
            stream="st-f1-oth",
            signal_tag="othnew",
            principal=other_cred.principal,
        )

        # Direct ACL check must reject cross-principal event even in same repo/checkout
        oth_ev_row = rt.store._db.execute(
            "SELECT e.event_id, e.payload_digest FROM session_task_events AS ste "
            "JOIN capture_events AS e ON e.event_id = ste.event_id WHERE ste.task_id = ?",
            (t_other_newer,),
        ).fetchone()
        assert oth_ev_row is not None
        oth_ref = ObjectRef(kind="event", id=str(oth_ev_row[0]), revision=1, digest=str(oth_ev_row[1]))
        assert (
            has_source_read_acl(
                rt.store,
                rt.policy,
                cred.principal,
                owner_id=cred.principal.owner_id,
                repo_id=ws1.repo_id,
                checkout_id=ws1.checkout_id,
                source_ref=oth_ref,
            )
            is False
        )
        # Cross-checkout ACL check on caller's own event must also reject when checkout_id differs
        mine_ev_row = rt.store._db.execute(
            "SELECT e.event_id, e.payload_digest FROM session_task_events AS ste "
            "JOIN capture_events AS e ON e.event_id = ste.event_id WHERE ste.task_id = ?",
            (t_mine,),
        ).fetchone()
        assert mine_ev_row is not None
        mine_ref = ObjectRef(kind="event", id=str(mine_ev_row[0]), revision=1, digest=str(mine_ev_row[1]))
        assert (
            has_source_read_acl(
                rt.store,
                rt.policy,
                cred.principal,
                owner_id=cred.principal.owner_id,
                repo_id=ws2.repo_id,
                checkout_id=ws2.checkout_id,
                source_ref=mine_ref,
            )
            is False
        )

        # Even though t_other_newer is newer, caller cred receives t_mine
        domain = build_default_handoff_domain(
            rt=rt, clock=clock, writer_epoch=rt.lease.epoch, host_receipt=rcpt, current_fingerprint=fp
        )
        assert domain is not None
        bridge = KernelBridge(store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=domain)
        rt.policy.set_repo_policy(
            ws1.repo_id, provider_egress_enabled=True, manual_submission_enabled=True, post_session_review_enabled=False
        )
        rt.store.reconcile_policy()
        prep_mine = _dispatch(
            bridge,
            rt,
            cred,
            "prepare_task",
            {
                "workspace_id": ws1.repo_id,
                "checkout_id": ws1.checkout_id,
                "description": "F1a",
                "idempotency_key": "sp4-3-prep-f1a-01",
            },
            scope=Scope(ws1.repo_id, ws1.checkout_id),
        )
        assert prep_mine["ok"] is True
        assert prep_mine["data"]["skill_review"]["task_id"] == t_mine
        assert [r["id"] for r in prep_mine["data"]["skill_review"]["material_refs"]] == [mine_ref.id]

        # 1b. When caller's task has ONLY unreadable events (exposed_events non-empty, readable_exposed=())
        # even with manual_submission=False (blocked_by_policy), cred must NOT see skill_review_pending!
        # Register a 3rd repo/checkout where capture_events belong to other_cred (unreadable!)
        chk3_dir = trusted_tmp / "chk-f1-3"
        chk3_dir.mkdir(parents=True)
        ws3 = register_workspace_direct(
            rt,
            clock,
            cred.principal,
            alias="repo-f1-blk",
            checkout_dir=chk3_dir,
            remote="https://github.example/dan/repo-f1-blk.git",
        )
        rt.policy.set_repo_policy(
            ws3.repo_id, provider_egress_enabled=True, manual_submission_enabled=False, post_session_review_enabled=True
        )
        rt.policy.set_skill_review_quota_config(
            owner_id=cred.principal.owner_id, repo_id=ws3.repo_id, enabled=True, max_reviews_per_day=20
        )
        rt.store.reconcile_policy()
        t_unread_only = f"task-unread-{new_id()}"
        _seed_ended_task_with_exposure(
            rt,
            clock,
            cred=cred,
            ws=ws3,
            fp=fp,
            task_id=t_unread_only,
            raw_sid="RAW-F1-UNREAD",
            stream="st-f1-unr",
            signal_tag="unr",
            principal=other_cred.principal,
        )
        # Re-attribute session/task holder to cred while capture_events stay owned by other_cred -> 0 readable events!
        with rt.store._immediate() as db:
            db.execute(
                "UPDATE sessions SET principal_id = ? WHERE repo_id = ? AND checkout_id = ?",
                (cred.principal.principal_id, ws3.repo_id, ws3.checkout_id),
            )
            db.execute(
                "UPDATE tasks SET holder_principal = ? WHERE task_id = ?",
                (cred.principal.principal_id, t_unread_only),
            )
        prep_unr_blk = _dispatch(
            bridge,
            rt,
            cred,
            "prepare_task",
            {
                "workspace_id": ws3.repo_id,
                "checkout_id": ws3.checkout_id,
                "description": "F1b",
                "idempotency_key": "sp4-3-prep-f1b-01",
            },
            scope=Scope(ws3.repo_id, ws3.checkout_id),
        )
        assert prep_unr_blk["ok"] is True
        assert "skill_review_pending" not in prep_unr_blk["data"]["degraded_codes"]
        assert prep_unr_blk["data"].get("skill_review") is None
        # Even if pending_row existed with blocked_by_policy=1, unreadable exposed_events fail closed
        svc_f1_pre = _build_svc(rt, clock, rcpt, fp)
        s_unr_row = rt.store._db.execute(
            "SELECT holder_session_ref FROM tasks WHERE task_id = ?", (t_unread_only,)
        ).fetchone()
        assert s_unr_row is not None
        s_unr = str(s_unr_row[0])
        svc_f1_pre._review_store.upsert_pending_review(
            task_id=t_unread_only,
            owner_id=cred.principal.owner_id,
            repo_id=ws3.repo_id,
            checkout_id=ws3.checkout_id,
            session_ref=str(s_unr),
            source_window_digest="sha256:" + ("0" * 64),
            reason="blocked_by_policy",
            material_refs=(),
            blocked_by_policy=True,
            now=clock.now(),
        )
        prep_unr_pend = _dispatch(
            bridge,
            rt,
            cred,
            "prepare_task",
            {
                "workspace_id": ws3.repo_id,
                "checkout_id": ws3.checkout_id,
                "description": "F1b pending row",
                "idempotency_key": "sp4-3-prep-f1b-02",
            },
            scope=Scope(ws3.repo_id, ws3.checkout_id),
        )
        assert prep_unr_pend["ok"] is True
        assert "skill_review_pending" not in prep_unr_pend["data"]["degraded_codes"]
        assert prep_unr_pend["data"].get("skill_review") is None
        # Also verify non-empty exposed_events with ACL denied + manual_submission=False stays suppressed
        import unittest.mock as _mock

        t_acl_exp = f"task-acl-exp-{new_id()}"
        _seed_ended_task_with_exposure(
            rt,
            clock,
            cred=cred,
            ws=ws3,
            fp=fp,
            task_id=t_acl_exp,
            raw_sid="RAW-F1-ACLEXP",
            stream="st-f1-aclexp",
            signal_tag="aclexp",
            principal=cred.principal,
        )
        with _mock.patch.object(SkillReviewStoreAdapter, "has_source_read_acl", return_value=False):
            prep_acl_exp = _dispatch(
                bridge,
                rt,
                cred,
                "prepare_task",
                {
                    "workspace_id": ws3.repo_id,
                    "checkout_id": ws3.checkout_id,
                    "description": "F1b exposed ACL denied",
                    "idempotency_key": "sp4-3-prep-f1b-03",
                },
                scope=Scope(ws3.repo_id, ws3.checkout_id),
            )
        assert prep_acl_exp["ok"] is True
        assert "skill_review_pending" not in prep_acl_exp["data"]["degraded_codes"]
        assert prep_acl_exp["data"].get("skill_review") is None
        # Positive twin: when t_acl_exp's exposed events are readable, blocked_by_policy surfaces without material_refs
        prep_acl_pos = _dispatch(
            bridge,
            rt,
            cred,
            "prepare_task",
            {
                "workspace_id": ws3.repo_id,
                "checkout_id": ws3.checkout_id,
                "description": "F1b positive twin",
                "idempotency_key": "sp4-3-prep-f1b-04",
            },
            scope=Scope(ws3.repo_id, ws3.checkout_id),
        )
        assert prep_acl_pos["ok"] is True
        assert "skill_review_pending" in prep_acl_pos["data"]["degraded_codes"]
        assert prep_acl_pos["data"]["skill_review"]["reason"] == "blocked_by_policy"
        assert "material_refs" not in prep_acl_pos["data"]["skill_review"]

        # 1c. Cross-checkout marker isolation on ws1 vs ws2 (same repo_id, different checkout_id)
        svc_f1 = _build_svc(rt, clock, rcpt, fp)
        t_chk1_mark = f"task-chk1-mark-{new_id()}"
        with rt.store._immediate() as db:
            db.execute(
                "INSERT INTO skill_review_markers "
                "(task_id, owner_id, repo_id, checkout_id, session_ref, principal_id, "
                "marker_kind, job_id, restore_epoch, recorded_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'history_unknown', NULL, 0, ?)",
                (
                    t_chk1_mark,
                    cred.principal.owner_id,
                    ws1.repo_id,
                    ws1.checkout_id,
                    s_mine,
                    cred.principal.principal_id,
                    "2026-12-07T10:10:00Z",
                ),
            )
        codes_chk2, _ = svc_f1.query_prepare_task_seam(
            owner_id=cred.principal.owner_id,
            repo_id=ws2.repo_id,
            checkout_id=ws2.checkout_id,
            task_id=t_chk1_mark,
            now=clock.now(),
            principal=cred.principal,
        )
        assert "skill_review_history_unknown" not in codes_chk2
        codes_other_p, _ = svc_f1.query_prepare_task_seam(
            owner_id=cred.principal.owner_id,
            repo_id=ws1.repo_id,
            checkout_id=ws1.checkout_id,
            task_id=t_chk1_mark,
            now=clock.now(),
            principal=other_cred.principal,
        )
        assert "skill_review_history_unknown" not in codes_other_p
        # Positive twin: matching owner/repo/checkout/principal sees marker degraded code
        codes_chk1, _ = svc_f1.query_prepare_task_seam(
            owner_id=cred.principal.owner_id,
            repo_id=ws1.repo_id,
            checkout_id=ws1.checkout_id,
            task_id=t_chk1_mark,
            now=clock.now(),
            principal=cred.principal,
        )
        assert "skill_review_history_unknown" in codes_chk1

        # 1d. Ambiguous multi-session task (holder_session_ref IS NULL + 2 distinct session_refs) fails closed
        t_ambig = f"task-ambig-{new_id()}"
        sessions = SessionStore(rt.store, rt.policy)
        sess_a1 = sessions.bind_session(
            principal_id=cred.principal.principal_id,
            repo_id=ws2.repo_id,
            checkout_id=ws2.checkout_id,
            harness_id="claude-code",
            raw_session_id="RAW-AMB-1",
            now=clock.now(),
        )
        sess_a2 = sessions.bind_session(
            principal_id=cred.principal.principal_id,
            repo_id=ws2.repo_id,
            checkout_id=ws2.checkout_id,
            harness_id="claude-code",
            raw_session_id="RAW-AMB-2",
            now=clock.now(),
        )
        sessions.ensure_task_handoff(
            task_id=t_ambig,
            repo_id=ws2.repo_id,
            checkout_id=ws2.checkout_id,
            session_ref=sess_a1.session_ref,
            now=clock.now(),
        )
        seg_a1 = sessions.open_or_switch_segment(
            session_ref=sess_a1.session_ref, checkout_id=ws2.checkout_id, profile=fp.recipient_profile, now=clock.now()
        )
        seg_a2 = sessions.open_or_switch_segment(
            session_ref=sess_a2.session_ref, checkout_id=ws2.checkout_id, profile=fp.recipient_profile, now=clock.now()
        )
        record_material_event(
            rt, clock, cred_principal_id=cred.principal.principal_id, ws=ws2,
            session_ref=sess_a1.session_ref, task_id=t_ambig, segment_id=seg_a1.segment_id,
            stream="st-amb-1", seq=1, signal_tag="amb1",
        )
        clock.advance(dt.timedelta(seconds=1))
        with rt.store._immediate() as db:
            db.execute(
                "UPDATE continuity_refresh_state SET session_ref = ? WHERE task_id = ?",
                (sess_a2.session_ref, t_ambig),
            )
        record_material_event(
            rt, clock, cred_principal_id=cred.principal.principal_id, ws=ws2,
            session_ref=sess_a2.session_ref, task_id=t_ambig, segment_id=seg_a2.segment_id,
            stream="st-amb-2", seq=1, signal_tag="amb2",
        )
        with rt.store._immediate() as db:
            db.execute("UPDATE tasks SET holder_session_ref = NULL WHERE task_id = ?", (t_ambig,))
            db.execute(
                "UPDATE sessions SET state = ? WHERE session_ref IN (?, ?)",
                (SessionState.ENDED.value, sess_a1.session_ref, sess_a2.session_ref),
            )
        distinct_srefs = rt.store._db.execute(
            "SELECT COUNT(DISTINCT session_ref) FROM session_task_events WHERE task_id = ?", (t_ambig,)
        ).fetchone()[0]
        assert int(distinct_srefs) == 2
        assert resolve_task_session_binding(rt.store, task_id=t_ambig) is None
        auto_rows = list_pending_auto_review_tasks(rt.store, limit=32)
        assert all(row[0] != t_ambig for row in auto_rows)
        cands_ws2 = SkillReviewStoreAdapter(rt.store, rt.policy).query_checkout_pending_seam_candidates(
            owner_id=cred.principal.owner_id,
            repo_id=ws2.repo_id,
            checkout_id=ws2.checkout_id,
            now=clock.now(),
            target_profile=fp.recipient_profile,
        )
        assert all(c.task_id != t_ambig for c in cands_ws2)
        prep_ambig = _dispatch(
            bridge,
            rt,
            cred,
            "prepare_task",
            {
                "workspace_id": ws2.repo_id,
                "checkout_id": ws2.checkout_id,
                "description": "F1d",
                "idempotency_key": "sp4-3-prep-f1d-01",
            },
            scope=Scope(ws2.repo_id, ws2.checkout_id),
        )
        assert prep_ambig["ok"] is True
        assert "skill_review_pending" not in prep_ambig["data"]["degraded_codes"]
    finally:
        rt.close()


def test_sp4_3_recipient_approval_revocation_survives_policy_restore_and_missing_live(trusted_tmp: Path) -> None:
    """Finding 2: revoked skill_review_recipient_approvals survive normal, chained, & missing/corrupt policy restore."""
    from superbrain.ports.continuity import RecipientProfile
    from tests.support.sp4_review_input_fixtures import (
        ACCOUNT_SECONDARY,
        PROVIDER_ANTHROPIC,
        make_profile,
    )

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-3-f2-restore"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-3-f2")
    store_id = rt.store.store_id
    target_prof: RecipientProfile = make_profile(
        provider_endpoint_digest=PROVIDER_ANTHROPIC, account_digest=ACCOUNT_SECONDARY
    )
    try:
        cred, ws, rcpt, fp = _setup_workspace(rt, clock, trusted_tmp / "chk-f2", cap=20)
        # Backup B0 BEFORE approval exists (and BEFORE table is populated)
        bkp_b0 = create_policy_backup(rt.policy, os_, clock.now())
        clock.advance(dt.timedelta(seconds=5))

        # Approve recipient A1 -> Backup B1 -> Revoke A1
        rt.policy.set_skill_review_recipient_approval(
            approval_id="appr-f2-a1",
            owner_id=cred.principal.owner_id,
            repo_id=ws.repo_id,
            target_profile=target_prof,
            approved=True,
            revoked=False,
            now=clock.now(),
        )
        bkp_b1 = create_policy_backup(rt.policy, os_, clock.now())
        clock.advance(dt.timedelta(seconds=5))
        assert (
            rt.policy.revoke_skill_review_recipient_approval(
                approval_id="appr-f2-a1",
                owner_id=cred.principal.owner_id,
                repo_id=ws.repo_id,
                now=clock.now(),
            )
            is True
        )

        # Positive task exposed only on target_prof (distinct from host fingerprint fp)
        sessions = SessionStore(rt.store, rt.policy)
        sess_tgt = sessions.bind_session(
            principal_id=cred.principal.principal_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            harness_id=target_prof.harness_id,
            raw_session_id="RAW-F2-TGT",
            now=clock.now(),
        )
        t_tgt = f"task-f2-tgt-{new_id()}"
        sessions.ensure_task_handoff(
            task_id=t_tgt,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            session_ref=sess_tgt.session_ref,
            now=clock.now(),
        )
        seg_tgt = sessions.open_or_switch_segment(
            session_ref=sess_tgt.session_ref, checkout_id=ws.checkout_id, profile=target_prof, now=clock.now()
        )
        record_material_event(
            rt, clock, cred_principal_id=cred.principal.principal_id, ws=ws,
            session_ref=sess_tgt.session_ref, task_id=t_tgt, segment_id=seg_tgt.segment_id,
            stream="st-f2-tgt", seq=1, signal_tag="f2",
        )
        clock.advance(dt.timedelta(seconds=2))
        sessions.record_session_event(
            session_ref=sess_tgt.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id, task_id=t_tgt,
            producer_stream="st-f2-end",
            event=CaptureEventRecord(
                event_id="evt-f2-end", producer_stream="st-f2-end", sequence=90,
                harness_id=target_prof.harness_id, kind="session_end",
                recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                payload={"summary": "ended"}, session_ref=sess_tgt.session_ref,
            ),
            now=clock.now(),
        )
        assert ACCOUNT_SECONDARY != fp.recipient_profile.account_digest
    finally:
        rt.close()

    # 2a. Restore B1 directly -> revoked A1 MUST NOT resurrect
    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, os_) as (root, lease):
        restore_policy(
            root, lease, os_, bkp_b1, store_id=store_id, now=clock.now(), migrations=KERNEL_POLICY_MIGRATIONS
        )
    rt2 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        assert (
            rt2.policy.find_skill_review_recipient_approval(
                owner_id=cred.principal.owner_id, repo_id=ws.repo_id, target_profile=target_prof
            )
            is None
        )
        rt2.policy.unlock_skill_review_accounting_lock(
            owner_id=cred.principal.owner_id,
            repo_id=ws.repo_id,
            utc_day=_BASE_TIME.strftime("%Y-%m-%d"),
            actor=cred.principal.owner_id,
        )
        rt2.store.reconcile_policy()
        svc2 = _build_svc(rt2, clock, _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now()), fp)
        adm_rev = svc2.trigger_post_session_review(
            owner_id=cred.principal.owner_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            task_id=t_tgt,
            session_ref=rt2.store._db.execute(
                "SELECT holder_session_ref FROM tasks WHERE task_id = ?", (t_tgt,)
            ).fetchone()[0],
            principal=cred.principal,
        )
        assert adm_rev.admitted is False and adm_rev.reason_code == "no_valid_recipient"
    finally:
        rt2.close()

    # 2b. Chained restore: restore B0 (before table/approval) then restore B1 -> revocation MUST STILL hold!
    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, os_) as (root, lease):
        restore_policy(
            root, lease, os_, bkp_b0, store_id=store_id, now=clock.now(), migrations=KERNEL_POLICY_MIGRATIONS
        )
        clock.advance(dt.timedelta(seconds=2))
        restore_policy(
            root, lease, os_, bkp_b1, store_id=store_id, now=clock.now(), migrations=KERNEL_POLICY_MIGRATIONS
        )
    rt3 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        assert (
            rt3.policy.find_skill_review_recipient_approval(
                owner_id=cred.principal.owner_id, repo_id=ws.repo_id, target_profile=target_prof
            )
            is None
        )
    finally:
        rt3.close()

    # 2c. Missing live_policy_db on restore of B1 -> fail-closed: active approval in B1 must be invalidated!
    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, os_) as (root, lease):
        root.policy_db.unlink()
        restore_policy(
            root,
            lease,
            os_,
            bkp_b1,
            store_id=store_id,
            now=clock.now(),
            migrations=KERNEL_POLICY_MIGRATIONS,
            allow_corrupt_live=True,
        )
    rt4 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        assert (
            rt4.policy.find_skill_review_recipient_approval(
                owner_id=cred.principal.owner_id, repo_id=ws.repo_id, target_profile=target_prof
            )
            is None
        )
        # Positive twin: fresh non-revoked approval A2 after restore succeeds cleanly
        rt4.policy.set_skill_review_recipient_approval(
            approval_id="appr-f2-a2",
            owner_id=cred.principal.owner_id,
            repo_id=ws.repo_id,
            target_profile=target_prof,
            approved=True,
            revoked=False,
            now=clock.now(),
        )
        found_a2 = rt4.policy.find_skill_review_recipient_approval(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, target_profile=target_prof
        )
        assert found_a2 is not None and found_a2.approval_id == "appr-f2-a2" and found_a2.revoked is False
    finally:
        rt4.close()


def test_sp4_3_tx_commit_terminal_retry_fences_result_and_settlement(trusted_tmp: Path) -> None:
    """Finding 3: terminal retry of tx_commit_review_candidate enforces epoch, lease, result_ref, & settlement."""
    from dataclasses import replace

    from superbrain.application._skill_review_commit_prep import prepare_candidate_commit_payload
    from superbrain.application._skill_review_context import build_live_context, to_review_candidate_item
    from superbrain.application.privacy import PrivacyFilter
    from superbrain.core.kernel import JobLease
    from superbrain.domain.improvement import parse_review_output_v1, prepare_review_job
    from superbrain.domain.improvement.admission import DEFAULT_OBSERVER_CHANNEL_ID
    from superbrain.storage.skill_review import SkillReviewStoreAdapter

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-3-f3-retry"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-3-f3")
    try:
        cred, ws, rcpt, fp = _setup_workspace(rt, clock, trusted_tmp / "chk-f3", cap=20)
        t_ok = f"task-f3-{new_id()}"
        s_ok = _seed_ended_task_with_exposure(
            rt, clock, cred=cred, ws=ws, fp=fp, task_id=t_ok, raw_sid="RAW-F3", stream="st-f3", signal_tag="f3"
        )
        raw_out = canonical_json({
            "schema_version": REVIEW_OUTPUT_VERSION,
            "outcome": "candidate",
            "cost_usd": "0.14",
            "candidate": {
                "kind": "draft",
                "title": "F3 Terminal Retry Skill",
                "when_to_use": "When testing terminal commit retry fences",
                "procedure": "1. Verify lease, epoch, result_ref, settlement",
                "pitfalls": "Avoid returning unverified terminal success",
                "verification": "Mismatch raises REVISION_CONFLICT",
            },
        })
        runner = _MockReviewRunner([_RunnerStep(raw_out)])
        svc = _build_svc(rt, clock, rcpt, fp, runner=runner)
        adm = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            task_id=t_ok,
            session_ref=s_ok,
            principal=cred.principal,
        )
        assert adm.admitted and adm.job_id is not None
        # Compute matching ReviewSkillCommitPayload BEFORE execution commits revision 1
        adapter = SkillReviewStoreAdapter(rt.store, rt.policy)
        win_pre = adapter.read_window_by_job(adm.job_id)
        assert win_pre is not None
        snap = adapter.load_task_provenance(
            task_id=win_pre.task_id,
            session_ref=win_pre.session_ref,
            owner_id=win_pre.owner_id,
            repo_id=win_pre.repo_id,
            checkout_id=win_pre.checkout_id,
            now=clock.now(),
        )
        assert snap.session_record is not None
        live = build_live_context(
            win=win_pre,
            snap=snap,
            session_record=snap.session_record,
            principal=cred.principal,
            policy=rt.policy,
            review_store=adapter,
            host_receipt=rcpt,
            current_fingerprint=fp,
            registered_observer_channels=frozenset({DEFAULT_OBSERVER_CHANNEL_ID}),
            max_receipt_age_s=7 * 86_400,
            now=clock.now(),
        )
        prep = prepare_review_job(live=live, candidates=tuple(to_review_candidate_item(c) for c in snap.candidates))
        assert prep.job is not None
        parsed = parse_review_output_v1(raw_out)
        _ep_id, commit_payload = prepare_candidate_commit_payload(
            parsed=parsed,
            win=win_pre,
            prepared_job=prep.job,
            skill_store=SkillStore(rt.store, rt.policy),
            review_store=adapter,
            policy=rt.policy,
            privacy_filter=PrivacyFilter(),
            now=clock.now(),
        )

        out = svc.execute_review_job(job_id=adm.job_id)
        assert out.window_status == "succeeded_draft" and out.result_ref is not None
        ks, _ = svc._ensure_kernel()
        win = adapter.read_window_by_job(adm.job_id)
        assert win is not None
        jrow = ks.transact(lambda tx: tx.read_job(adm.job_id))
        assert jrow is not None and jrow.lease_id is not None and jrow.writer_epoch == rt.lease.epoch
        exact_lease = JobLease(
            job_id=jrow.job_id,
            attempt=jrow.attempt,
            writer_epoch=jrow.writer_epoch,
            lease_id=jrow.lease_id,
        )

        # 3a. Exact matching idempotent replay succeeds cleanly without creating duplicate episodes
        commit_payload = replace(
            commit_payload,
            skill_id=out.result_ref.skill_id,
            expected_revision_epoch=out.result_ref.revision_epoch,
            expected_revision=out.result_ref.revision,
            closure_digest=out.result_ref.digest,
        )
        ep_before = rt.store._db.execute("SELECT COUNT(*) FROM episodes WHERE task_id = ?", (t_ok,)).fetchone()[0]
        replay_win, replay_ref, replay_eids = ks.transact(
            lambda tx: adapter.tx_commit_review_candidate(
                tx,
                job_id=adm.job_id,
                window_status="succeeded_draft",
                episode_id=f"ep-replay-{new_id()}",
                commit_payload=commit_payload,
                expected_writer_epoch=rt.lease.epoch,
                expected_lease=exact_lease,
                spawned=True,
                counted=True,
                cost_usd="0.14",
                now=clock.now(),
            )
        )
        assert replay_win.status == "succeeded_draft" and replay_ref == out.result_ref
        assert tuple(replay_eids) == tuple(out.evidence_ids)
        ep_after = rt.store._db.execute("SELECT COUNT(*) FROM episodes WHERE task_id = ?", (t_ok,)).fetchone()[0]
        assert ep_before == ep_after

        # 3b. Stale expected_writer_epoch MUST raise REVISION_CONFLICT
        with pytest.raises(BrainError) as exc_ep:
            ks.transact(
                lambda tx: adapter.tx_commit_review_candidate(
                    tx,
                    job_id=adm.job_id,
                    window_status="succeeded_draft",
                    episode_id=f"ep-bad-ep-{new_id()}",
                    commit_payload=commit_payload,
                    expected_writer_epoch=rt.lease.epoch + 1,
                    expected_lease=exact_lease,
                    spawned=True,
                    counted=True,
                    cost_usd="0.14",
                    now=clock.now(),
                )
            )
        assert exc_ep.value.code is ErrorCode.REVISION_CONFLICT

        # 3c. Missing / mismatched lease MUST raise REVISION_CONFLICT
        for bad_lease in (None, replace(exact_lease, lease_id=new_id()), replace(exact_lease, attempt=99)):
            with pytest.raises(BrainError) as exc_l:
                ks.transact(
                    lambda tx, bl=bad_lease: adapter.tx_commit_review_candidate(
                        tx,
                        job_id=adm.job_id,
                        window_status="succeeded_draft",
                        episode_id=f"ep-bad-lease-{new_id()}",
                        commit_payload=commit_payload,
                        expected_writer_epoch=rt.lease.epoch,
                        expected_lease=bl,
                        spawned=True,
                        counted=True,
                        cost_usd="0.14",
                        now=clock.now(),
                    )
                )
            assert exc_l.value.code is ErrorCode.REVISION_CONFLICT

        # 3d. Mismatched cost_usd / settlement MUST raise REVISION_CONFLICT
        with pytest.raises(BrainError) as exc_cost:
            ks.transact(
                lambda tx: adapter.tx_commit_review_candidate(
                    tx,
                    job_id=adm.job_id,
                    window_status="succeeded_draft",
                    episode_id=f"ep-bad-cost-{new_id()}",
                    commit_payload=commit_payload,
                    expected_writer_epoch=rt.lease.epoch,
                    expected_lease=exact_lease,
                    spawned=True,
                    counted=True,
                    cost_usd="0.99",
                    now=clock.now(),
                )
            )
        assert exc_cost.value.code is ErrorCode.REVISION_CONFLICT

        # 3e. Mismatched commit_payload skill_id or closure_digest MUST raise REVISION_CONFLICT
        for bad_payload in (
            replace(commit_payload, skill_id="sk-different-skill"),
            replace(commit_payload, closure_digest="sha256:" + ("f" * 64)),
        ):
            with pytest.raises(BrainError) as exc_ref:
                ks.transact(
                    lambda tx, bp=bad_payload: adapter.tx_commit_review_candidate(
                        tx,
                        job_id=adm.job_id,
                        window_status="succeeded_draft",
                        episode_id=f"ep-bad-ref-{new_id()}",
                        commit_payload=bp,
                        expected_writer_epoch=rt.lease.epoch,
                        expected_lease=exact_lease,
                        spawned=True,
                        counted=True,
                        cost_usd="0.14",
                        now=clock.now(),
                    )
                )
            assert exc_ref.value.code is ErrorCode.REVISION_CONFLICT
    finally:
        rt.close()


def test_sp4_3_stage2_recipient_approval_retarget_extend_and_prepare_task_acl_signal(
    trusted_tmp: Path,
) -> None:
    """Stage-2 F3: disallow approval retarget/expiry-extension + carry forward active restrictions."""
    from superbrain.ports.continuity import RecipientProfile

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_dir = trusted_tmp / "sp4-3-s2-r34"
    rt = open_kernel_job_runtime(root_dir, os_, role="sp4-3-s2-r34")
    store_id = rt.store.store_id
    try:
        cred, ws, _rcpt, fp = _setup_workspace(rt, clock, trusted_tmp / "chk-s2-r34", cap=20)
        target_a = RecipientProfile(
            harness_id=fp.harness_id,
            provider_endpoint_digest=digest_bytes(b"https://api.anthropic.com"),
            model_config_digest=fp.recipient_profile.model_config_digest,
            account_digest=digest_bytes(b"acct-s2-a"),
        )
        target_b = RecipientProfile(
            harness_id=fp.harness_id,
            provider_endpoint_digest=digest_bytes(b"https://api.anthropic.com"),
            model_config_digest=fp.recipient_profile.model_config_digest,
            account_digest=digest_bytes(b"acct-s2-b"),
        )
        target_c = RecipientProfile(
            harness_id=fp.harness_id,
            provider_endpoint_digest=digest_bytes(b"https://api.anthropic.com"),
            model_config_digest=fp.recipient_profile.model_config_digest,
            account_digest=digest_bytes(b"acct-s2-c"),
        )

        exp_1h = clock.now() + dt.timedelta(hours=1)
        exp_2h = clock.now() + dt.timedelta(hours=2)
        exp_10m = clock.now() + dt.timedelta(minutes=10)
        rt.policy.set_skill_review_recipient_approval(
            approval_id="appr-s2-1",
            owner_id=cred.principal.owner_id,
            repo_id=ws.repo_id,
            target_profile=target_a,
            approved=True,
            revoked=False,
            expires_at=exp_1h,
            now=clock.now(),
        )
        bkp = create_policy_backup(rt.policy, os_, clock.now())
        clock.advance(dt.timedelta(seconds=5))

        # F3a: Retargeting approval_id to another profile, repo, or owner MUST raise REVISION_CONFLICT
        for bad_kwargs in (
            {"owner_id": cred.principal.owner_id, "repo_id": ws.repo_id, "target_profile": target_b},
            {"owner_id": cred.principal.owner_id, "repo_id": "repo-other-x", "target_profile": target_a},
            {"owner_id": "owner-other-x", "repo_id": ws.repo_id, "target_profile": target_a},
        ):
            with pytest.raises(BrainError) as exc_rt:
                rt.policy.set_skill_review_recipient_approval(
                    approval_id="appr-s2-1",
                    approved=True,
                    revoked=False,
                    expires_at=exp_1h,
                    now=clock.now(),
                    **bad_kwargs,
                )
            assert exc_rt.value.code is ErrorCode.REVISION_CONFLICT

        # F3b: Extending expires_at (later timestamp or clearing to None) MUST raise REVISION_CONFLICT
        for bad_exp in (exp_2h, None):
            with pytest.raises(BrainError) as exc_ext:
                rt.policy.set_skill_review_recipient_approval(
                    approval_id="appr-s2-1",
                    owner_id=cred.principal.owner_id,
                    repo_id=ws.repo_id,
                    target_profile=target_a,
                    approved=True,
                    revoked=False,
                    expires_at=bad_exp,
                    now=clock.now(),
                )
            assert exc_ext.value.code is ErrorCode.REVISION_CONFLICT

        # F3c: Shortening expires_at & creating an active post-backup approval: both bindings survive restore!
        rt.policy.set_skill_review_recipient_approval(
            approval_id="appr-s2-1",
            owner_id=cred.principal.owner_id,
            repo_id=ws.repo_id,
            target_profile=target_a,
            approved=True,
            revoked=False,
            expires_at=exp_10m,
            now=clock.now(),
        )
        rt.policy.set_skill_review_recipient_approval(
            approval_id="appr-post-bkp",
            owner_id=cred.principal.owner_id,
            repo_id=ws.repo_id,
            target_profile=target_c,
            approved=True,
            revoked=False,
            expires_at=exp_1h,
            now=clock.now(),
        )
    finally:
        rt.close()

    with maintenance_lease(root_dir, os_) as (root, lease):
        restore_policy(
            root,
            lease,
            os_,
            bkp,
            store_id=store_id,
            now=clock.now(),
            migrations=KERNEL_POLICY_MIGRATIONS,
        )
    rt2 = reopen_kernel_job_runtime(root_dir, store_id, os_)
    try:
        restored = rt2.policy.find_skill_review_recipient_approval(
            owner_id=cred.principal.owner_id,
            repo_id=ws.repo_id,
            target_profile=target_a,
        )
        assert restored is not None
        assert restored.expires_at == exp_10m.strftime("%Y-%m-%dT%H:%M:%SZ") or (
            restored.expires_at == exp_10m.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        )
        # Post-backup active approval appr-post-bkp MUST NOT authorize target_c AND MUST NOT allow retargeting!
        assert (
            rt2.policy.find_skill_review_recipient_approval(
                owner_id=cred.principal.owner_id,
                repo_id=ws.repo_id,
                target_profile=target_c,
            )
            is None
        )
        with pytest.raises(BrainError) as exc_post_rt:
            rt2.policy.set_skill_review_recipient_approval(
                approval_id="appr-post-bkp",
                owner_id=cred.principal.owner_id,
                repo_id=ws.repo_id,
                target_profile=target_b,
                approved=True,
                revoked=False,
                expires_at=exp_2h,
                now=clock.now(),
            )
        assert exc_post_rt.value.code is ErrorCode.REVISION_CONFLICT

        # Chained restore B0 -> B1 keeps appr-post-bkp locked fail-closed
        bkp_chain = create_policy_backup(rt2.policy, os_, clock.now())
    finally:
        rt2.close()
    with maintenance_lease(root_dir, os_) as (root, lease):
        restore_policy(
            root,
            lease,
            os_,
            bkp_chain,
            store_id=store_id,
            now=clock.now(),
            migrations=KERNEL_POLICY_MIGRATIONS,
        )
    rt2_chain = reopen_kernel_job_runtime(root_dir, store_id, os_)
    try:
        with pytest.raises(BrainError) as exc_chain_rt:
            rt2_chain.policy.set_skill_review_recipient_approval(
                approval_id="appr-post-bkp",
                owner_id=cred.principal.owner_id,
                repo_id=ws.repo_id,
                target_profile=target_b,
                approved=True,
                revoked=False,
                expires_at=exp_2h,
                now=clock.now(),
            )
        assert exc_chain_rt.value.code is ErrorCode.REVISION_CONFLICT

        # F3d: Retarget conflict between live DB and backup during restore MUST fail closed (revoked=1)
        with rt2_chain.policy._immediate() as db:
            db.execute(
                "UPDATE skill_review_recipient_approvals SET account_digest = ? WHERE approval_id = ?",
                (target_b.account_digest, "appr-s2-1"),
            )
    finally:
        rt2_chain.close()
    with maintenance_lease(root_dir, os_) as (root, lease):
        restore_policy(
            root,
            lease,
            os_,
            bkp,
            store_id=store_id,
            now=clock.now(),
            migrations=KERNEL_POLICY_MIGRATIONS,
        )
    rt3 = reopen_kernel_job_runtime(root_dir, store_id, os_)
    try:
        assert (
            rt3.policy.find_skill_review_recipient_approval(
                owner_id=cred.principal.owner_id,
                repo_id=ws.repo_id,
                target_profile=target_a,
            )
            is None
        )
        assert (
            rt3.policy.find_skill_review_recipient_approval(
                owner_id=cred.principal.owner_id,
                repo_id=ws.repo_id,
                target_profile=target_b,
            )
            is None
        )
    finally:
        rt3.close()


def test_sp4_3_stage2_prepare_task_acl_before_signal_w1_and_w2(
    trusted_tmp: Path,
) -> None:
    """Stage-2 F4: query_prepare_task_seam evaluates W1/W2 qualifying signal strictly on ACL-readable exposed events."""
    import unittest.mock as _mock

    from superbrain.ports.continuity import ExposureEvidence

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_dir = trusted_tmp / "sp4-3-s2-f4"
    rt = open_kernel_job_runtime(root_dir, os_, role="sp4-3-s2-f4")
    try:
        cred, ws, rcpt, fp = _setup_workspace(rt, clock, trusted_tmp / "chk-s2-f4", cap=20)
        rt.policy.set_repo_policy(
            ws.repo_id,
            provider_egress_enabled=True,
            automatic_capture_enabled=True,
            manual_submission_enabled=True,
            indexing_enabled=True,
            post_session_review_enabled=False,
        )
        rt.store.reconcile_policy()
        sessions = SessionStore(rt.store, rt.policy)
        cap = KernelCaptureStore(rt.store)
        sess = sessions.bind_session(
            principal_id=cred.principal.principal_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            harness_id=fp.harness_id,
            raw_session_id="RAW-S2-F4",
            now=clock.now(),
        )
        task_w1 = f"task-s2-f4-{new_id()[:6]}"
        sessions.ensure_task_handoff(
            task_id=task_w1, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            session_ref=sess.session_ref, now=clock.now(),
        )
        seg = sessions.open_or_switch_segment(
            session_ref=sess.session_ref, checkout_id=ws.checkout_id,
            profile=fp.recipient_profile, now=clock.now(),
        )

        def _commit_ev(ev_id: str, seq: int, kind: str, payload: dict[str, JsonValue]) -> None:
            clock.advance(dt.timedelta(seconds=1))
            raw = canonical_json(payload)
            dig = digest_bytes(raw)
            rec = CaptureEventRecord(
                event_id=ev_id, producer_stream="st-s2-f4", sequence=seq, harness_id=fp.harness_id,
                kind=kind, recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                payload=payload, session_ref=sess.session_ref,
                source_metadata={"channel_kind": "model_io", "summary_kind": "command_exit"},
            )
            def _link_f4(db: sqlite3.Connection, r: StagedCaptureEvent) -> None:
                sessions.link_committed_event_in_tx(
                    db,
                    event=r.record,
                    payload_digest=r.payload_digest,
                    repo_id=ws.repo_id,
                    checkout_id=ws.checkout_id,
                )

            cap.commit_staged_batch(
                producer_stream="st-s2-f4", repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                principal_id=cred.principal.principal_id,
                events=(StagedCaptureEvent(rec, raw, dig, "tool_observed", "verified_host"),),
                gaps=(), now=clock.now(),
                on_event_committed_in_tx=_link_f4,
            )
            sessions.record_capture_exposure(
                event_id=ev_id, item_ref=ev_id, item_digest=dig, segment_id=seg.segment_id,
                exposure_evidence=ExposureEvidence.SENT_TO_RECIPIENT, completed_model_call_id=f"mc-f4-{seq}",
                recorded_at=clock.now(),
            )

        # Event 1: readable, NO qualifying signal
        _commit_ev("evt-f4-plain", 1, "tool_post", {"command": "echo ok", "exit_code": 0})
        # Event 2: has error_fixed signal, but fails per-source read ACL
        _commit_ev(
            "evt-f4-unreadable-sig",
            2,
            "error_fixed",
            {"command": "pytest -q", "exit_code": 0, "signal": "error_fixed"},
        )
        clock.advance(dt.timedelta(seconds=2))
        sessions.record_session_event(
            session_ref=sess.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_w1, producer_stream="st-f4-end",
            event=CaptureEventRecord(
                event_id="evt-f4-end", producer_stream="st-f4-end", sequence=90,
                harness_id=fp.harness_id, kind="session_end",
                recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                payload={"summary": "done"}, session_ref=sess.session_ref,
            ),
            now=clock.now(),
        )
        svc = _build_svc(rt, clock, rcpt, fp)
        orig_acl = svc._review_store.has_source_read_acl

        def _deny_sig_acl(
            principal: Any,
            *,
            owner_id: str,
            repo_id: str,
            checkout_id: str | None,
            source_ref: Any,
        ) -> bool:
            if getattr(source_ref, "id", None) == "evt-f4-unreadable-sig":
                return False
            return bool(
                orig_acl(
                    principal,
                    owner_id=owner_id,
                    repo_id=repo_id,
                    checkout_id=checkout_id,
                    source_ref=source_ref,
                )
            )

        with _mock.patch.object(svc._review_store, "has_source_read_acl", side_effect=_deny_sig_acl):
            _codes, seam = svc.query_prepare_task_seam(
                owner_id=cred.principal.owner_id,
                repo_id=ws.repo_id,
                checkout_id=ws.checkout_id,
                task_id=None,
                principal=cred.principal,
                now=clock.now(),
            )
            assert seam is None

            # W2: discarded W1 with evt-f4-plain + unreadable delta MUST NOT qualify!
            with rt.store._db:
                rt.store._db.execute(
                    "INSERT INTO skill_review_slots "
                    "(task_id, owner_id, repo_id, checkout_id, session_ref, principal_id, "
                    "active_job_id, active_window_no, active_window_digest, last_window_no, "
                    "last_terminal_outcome, last_terminal_reason, last_window_event_refs_json, "
                    "last_terminal_job_id, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, NULL, 1, 'discarded', 'parse_error', ?, 'job-w1', ?)",
                    (
                        task_w1,
                        cred.principal.owner_id,
                        ws.repo_id,
                        ws.checkout_id,
                        sess.session_ref,
                        cred.principal.principal_id,
                        canonical_json(["evt-f4-plain"]).decode("utf-8"),
                        clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                    ),
                )
            _codes_w2, seam_w2 = svc.query_prepare_task_seam(
                owner_id=cred.principal.owner_id,
                repo_id=ws.repo_id,
                checkout_id=ws.checkout_id,
                task_id=None,
                principal=cred.principal,
                now=clock.now(),
            )
            assert seam_w2 is None

        # Positive twin: when evt-f4-unreadable-sig IS ACL-readable, W2 seam emits with only readable refs!
        _codes2, seam2 = svc.query_prepare_task_seam(
            owner_id=cred.principal.owner_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            task_id=None,
            principal=cred.principal,
            now=clock.now(),
        )
        assert seam2 is not None
        assert len(seam2["material_refs"]) == 2

        # Stage-2 R2 F3: ACL-denied event in cand.exposed_events MUST NOT suppress readable pending_row refs!
        from superbrain.core.kernel import ObjectRef

        task_pend = f"task-s2-f3-pend-{new_id()[:6]}"
        sessions.ensure_task_handoff(
            task_id=task_pend, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            session_ref=sess.session_ref, now=clock.now(),
        )
        clock.advance(dt.timedelta(seconds=1))
        raw_p = canonical_json({"command": "echo pend", "exit_code": 0})
        dig_p = digest_bytes(raw_p)
        rec_p = CaptureEventRecord(
            event_id="evt-pend-unreadable", producer_stream="st-s2-f4-p", sequence=1,
            harness_id=fp.harness_id, kind="tool_post",
            recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            payload={"command": "echo pend", "exit_code": 0}, session_ref=sess.session_ref,
            source_metadata={"channel_kind": "model_io", "summary_kind": "command_exit"},
        )
        def _link_pend(db: sqlite3.Connection, r: StagedCaptureEvent) -> None:
            sessions.link_committed_event_in_tx(
                db, event=r.record, payload_digest=r.payload_digest,
                repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            )

        cap.commit_staged_batch(
            producer_stream="st-s2-f4-p", repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id,
            events=(StagedCaptureEvent(rec_p, raw_p, dig_p, "tool_observed", "verified_host"),),
            gaps=(), now=clock.now(),
            on_event_committed_in_tx=_link_pend,
        )
        sessions.record_capture_exposure(
            event_id="evt-pend-unreadable", item_ref="evt-pend-unreadable", item_digest=dig_p,
            segment_id=seg.segment_id, exposure_evidence=ExposureEvidence.SENT_TO_RECIPIENT,
            completed_model_call_id="mc-pend", recorded_at=clock.now(),
        )
        sessions.record_session_event(
            session_ref=sess.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_pend, producer_stream="st-f4-pend-end",
            event=CaptureEventRecord(
                event_id="evt-f4-pend-end", producer_stream="st-f4-pend-end", sequence=91,
                harness_id=fp.harness_id, kind="session_end",
                recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                payload={"summary": "done"}, session_ref=sess.session_ref,
            ),
            now=clock.now(),
        )
        pend_ref = ObjectRef(kind="event", id="evt-f4-plain", revision=1, digest=digest_bytes(
            canonical_json({"command": "echo ok", "exit_code": 0})
        ))
        with rt.store._db:
            rt.store._db.execute(
                "UPDATE skill_review_slots SET last_terminal_outcome = 'succeeded_draft' WHERE task_id = ?",
                (task_w1,),
            )
            rt.store._db.execute(
                "INSERT INTO skill_review_pending "
                "(task_id, owner_id, repo_id, checkout_id, session_ref, source_window_digest, "
                "reason, material_refs_json, blocked_by_policy, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'flag_disabled', ?, 0, ?)",
                (
                    task_pend,
                    cred.principal.owner_id,
                    ws.repo_id,
                    ws.checkout_id,
                    sess.session_ref,
                    digest_bytes(b"win-pend-f3"),
                    canonical_json([pend_ref.to_dict()]).decode("utf-8"),
                    clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                ),
            )

        def _deny_pend_acl(
            principal: Any,
            *,
            owner_id: str,
            repo_id: str,
            checkout_id: str | None,
            source_ref: Any,
        ) -> bool:
            if getattr(source_ref, "id", None) == "evt-pend-unreadable":
                return False
            return bool(
                orig_acl(
                    principal,
                    owner_id=owner_id,
                    repo_id=repo_id,
                    checkout_id=checkout_id,
                    source_ref=source_ref,
                )
            )

        with _mock.patch.object(svc._review_store, "has_source_read_acl", side_effect=_deny_pend_acl):
            _codes_p, seam_p = svc.query_prepare_task_seam(
                owner_id=cred.principal.owner_id,
                repo_id=ws.repo_id,
                checkout_id=ws.checkout_id,
                task_id=task_pend,
                principal=cred.principal,
                now=clock.now(),
            )
        assert seam_p is not None and seam_p["task_id"] == task_pend
        assert seam_p["material_refs"] == [pend_ref.to_dict()]
    finally:
        rt.close()


def test_sp4_daemon_worker_loop_executes_and_settles_queued_skill_review(trusted_tmp: Path) -> None:
    """Phase-3 (#401): live daemon worker loop executes admitted ``skill_review`` jobs end-to-end."""
    import contextlib
    import threading

    from superbrain.adapters.os.tls_material import create_store_tls
    from superbrain.cli_api.loopback import LoopbackClient, LoopbackTarget
    from superbrain.composition import daemon_entry
    from superbrain.composition._daemon_session import DaemonTestHooks
    from superbrain.core.kernel import DaemonConfig, Ready, ToolCommand
    from superbrain.ports.skill_review import ReviewReceiptKind
    from tests.integration.test_sp4_review_admission import (
        _OPENROUTER_RECEIPT_PATH,
        _load_receipt,
        _make_live_fingerprint,
        _seed_review_workspace,
    )
    from tests.support.clock import FakeClock
    from tests.support.inc2_fixture import open_kernel_job_runtime
    from tests.support.inc2_transport import FakeMonotonicClock
    from tests.support.kernel_auth import make_bootstrap_auth

    clock = FakeClock(dt.datetime(2026, 12, 8, 12, 0, tzinfo=dt.UTC))
    mono = FakeMonotonicClock()
    adapters = os_adapters(clock=clock, monotonic=mono)
    root_path = trusted_tmp / "sp4-worker-loop"
    tls_dir = trusted_tmp / "sp4-worker-tls"
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    fp = _make_live_fingerprint(rcpt)
    assert rcpt.receipt_kind is ReviewReceiptKind.NATIVE

    rt = open_kernel_job_runtime(root_path, adapters, role="sp4-worker-loop")
    try:
        cred, ws, sref, task_id, seg_id, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-worker-chk", alias="repo-worker-sp4", raw_sid="RAW-WORKER-SP4",
            end_session=True, rcpt=rcpt,
        )
        record_material_event(
            rt,
            clock,
            cred_principal_id=cred.principal.principal_id,
            ws=ws,
            session_ref=sref,
            task_id=task_id,
            segment_id=seg_id,
            stream="s-worker",
            seq=1,
            signal_tag="daemon-worker",
        )
        store_id = rt.store.store_id
        tls = create_store_tls(
            store_id,
            tls_dir,
            make_bootstrap_auth(
                store_id=store_id,
                owner_id="dan",
                action="provision_tls",
                subject_id=store_id,
                trust_generation=1,
                expires_at=clock.now() + dt.timedelta(hours=4),
                destination=tls_dir,
            ),
            clock,
            adapters,
        )
        cfg = DaemonConfig(1, root_path, store_id, tls.cert_path, tls.key_path)
    finally:
        rt.close()

    runner_entered = threading.Event()
    runner_release = threading.Event()

    def _on_runner_enter() -> None:
        runner_entered.set()
        assert runner_release.wait(timeout=10.0)

    runner = _MockReviewRunner(
        [
            _RunnerStep(
                on_run=_on_runner_enter,
                raw_bytes=canonical_json(
                    {
                        "schema_version": REVIEW_OUTPUT_VERSION,
                        "outcome": "candidate",
                        "candidate": {
                            "kind": "draft",
                            "title": "Daemon Worker Draft Skill",
                            "when_to_use": "When running daemon skill review worker",
                            "procedure": "Verify worker executes and settles queued job.",
                            "pitfalls": "Do not bypass O9 receipt checks.",
                            "verification": "Run targeted pytest suite.",
                            "tags": ["daemon", "review"],
                            "adopt": False,
                        },
                        "cost_usd": "0.02",
                    }
                ),
            )
        ]
    )

    ready_evt = threading.Event()
    stop_evt = threading.Event()
    box: dict[str, Any] = {}
    exits: list[int] = []

    def _on_ready(ready: Ready, loop: Any) -> None:
        box["ready"] = ready
        box["loop"] = loop
        ready_evt.set()

    thr = threading.Thread(
        target=lambda: exits.append(
            daemon_entry.serve(
                cfg,
                os_=adapters,
                clock=clock,
                monotonic_clock=mono,
                stop_event=stop_evt,
                shutdown_grace_s=1.0,
                on_ready=_on_ready,
                hooks=DaemonTestHooks(
                    review_profile_resolver=lambda _rt: (rcpt, fp),
                    review_runner=runner,
                    accepted_build_digests=frozenset({rcpt.build_digest}),
                ),
            )
        ),
        name="sp4-review-worker-daemon",
        daemon=True,
    )
    thr.start()
    try:
        assert ready_evt.wait(timeout=15.0), f"daemon did not become ready: exits={exits}"
        ready = cast(Ready, box["ready"])
        target = LoopbackTarget(
            endpoint=ready.endpoint,
            expected_store_id=store_id,
            ca_pem=tls.ca_cert_path.read_text(encoding="utf-8"),
            leaf_cert_sha256=ready.leaf_cert_sha256,
        )
        client = LoopbackClient(monotonic_ns=mono.monotonic_ns)
        scope = Scope(ws.repo_id, ws.checkout_id)

        # Finding #3: While external review runner is blocked in flight, daemon bridge remains responsive.
        assert runner_entered.wait(timeout=10.0), "daemon review worker never entered background runner"
        gh = client.call(
            target,
            ToolCommand("get_health", {"schema_version": SCHEMA_VERSION}, token=cred.token, selected_scope=None),
        )
        assert gh["ok"] is True, gh
        runner_release.set()

        settled_row: tuple[str, str, str | None] | None = None
        for _ in range(80):
            with contextlib.closing(sqlite3.connect(DataRoot.at(root_path).store_db)) as conn:
                row = conn.execute(
                    "SELECT job_id, status, result_skill_id FROM skill_review_windows WHERE task_id = ?",
                    (task_id,),
                ).fetchone()
                if row is not None and str(row[1]) != "queued":
                    settled_row = (str(row[0]), str(row[1]), str(row[2]) if row[2] is not None else None)
                    break
            time.sleep(0.05)
        assert settled_row is not None, "queued skill_review job was never executed/settled by daemon worker loop"
        jid, win_status, result_skill_id = settled_row
        assert win_status == "succeeded_draft" and result_skill_id is not None
        assert runner.spawn_count == 1

        gj = client.call(
            target,
            ToolCommand(
                "get_job",
                {"schema_version": SCHEMA_VERSION, "job_id": jid},
                token=cred.token,
                selected_scope=scope,
            ),
        )
        gj_data = gj["data"]
        assert gj["ok"] is True and isinstance(gj_data, dict) and gj_data["state"] == "succeeded"
    finally:
        runner_release.set()
        stop_evt.set()
        thr.join(timeout=5.0)
        assert exits == [0]
