"""SP4-1 integration & admission oracle tests: unified admission, single slot, quota, v14/v11 & Case 98/102/108."""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Any, cast

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.composition.kernel_bridge import KernelBridge
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    CallContext,
    Identity,
    JobState,
    PrivateRequestAuth,
    Scope,
    SkillRef,
    SkillScope,
    SkillSource,
    SkillStatus,
)
from superbrain.core.wire import SCHEMA_VERSION, normalize_call
from superbrain.ports.capture import CaptureEventRecord, StagedCaptureEvent
from superbrain.ports.continuity import (
    ExposureEvidence,
    SessionState,
)
from superbrain.ports.skill_review import (
    ReviewHostReceipt,
    ReviewProfileFingerprint,
)
from superbrain.storage._doctor_reader import read_doctor_snapshot
from superbrain.storage.backup import create_policy_backup, create_store_backup
from superbrain.storage.capture_events import KernelCaptureStore
from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS
from superbrain.storage.layout import DataRoot
from superbrain.storage.migrate import migrate_database
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.restore import restore_policy, restore_store
from superbrain.storage.runtime import Runtime, admit_existing_pair, open_runtime
from superbrain.storage.schema import SchemaInfo, code_version, read_schema_info
from superbrain.storage.sessions import SessionStore
from tests.storage.conftest import maintenance_lease
from tests.support.clock import FakeClock
from tests.support.inc2_fixture import open_kernel_job_runtime, reopen_kernel_job_runtime
from tests.support.inc2_transport import register_workspace_direct
from tests.support.kernel_auth import SeededCredential, seed_principal_and_credential

_ROOT = Path(__file__).resolve().parents[2]
_OPENROUTER_RECEIPT_PATH = _ROOT / "docs" / "notes" / "sp4-0-receipts" / "claude-code-openrouter-o9-receipt.json"
_CODEX_RECEIPT_PATH = _ROOT / "docs" / "notes" / "sp4-0-receipts" / "codex-cli-o9-receipt.json"
_FIXTURE_RECEIPT_PATH = _ROOT / "docs" / "notes" / "sp4-0-receipts" / "fixture-o9-receipt.json"
_BASE_TIME = dt.datetime(2026, 12, 7, 10, 0, 0, tzinfo=dt.UTC)


def _load_receipt(path: Path, *, observed_at: dt.datetime | None = None) -> ReviewHostReceipt:
    raw = json.loads(path.read_text(encoding="utf-8"))
    rcpt = ReviewHostReceipt.from_dict(raw)
    if observed_at is None:
        return rcpt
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


def _make_live_fingerprint(rcpt: ReviewHostReceipt) -> ReviewProfileFingerprint:
    return rcpt.fingerprint


def _dispatch(
    bridge: KernelBridge,
    rt: Runtime,
    cred: SeededCredential,
    tool: str,
    args: dict[str, JsonValue],
    *,
    scope: Scope | None,
) -> dict[str, Any]:
    payload = {"schema_version": SCHEMA_VERSION, **args}
    call = normalize_call(tool, payload, cred.principal, selected_scope=scope)
    ctx = CallContext(
        principal=cred.principal,
        identity=Identity(rt.store.store_id, rt.lease.epoch, "c1"),
        deadline_ns=9_999_999_999_999,
        selected_scope=scope,
    )
    auth = PrivateRequestAuth(credential_id=cred.credential_id, principal=cred.principal, token=cred.token)
    return cast(dict[str, Any], bridge.dispatch(call, ctx, auth=auth))


def _seed_review_workspace(
    rt: Runtime,
    clock: FakeClock,
    chk_dir: Path,
    *,
    owner_id: str = "dan",
    alias: str = "repo-sp4",
    raw_sid: str = "RAW-SP4-SESSION-1",
    end_session: bool = True,
    with_quota: bool = True,
    cap: int = 20,
    rcpt: ReviewHostReceipt | None = None,
) -> tuple[SeededCredential, Any, str, str, str, ReviewHostReceipt]:
    chk_dir.mkdir(parents=True, exist_ok=True)
    cred = seed_principal_and_credential(rt.policy, owner_id=owner_id, harness_id="claude-code", machine_id="mach-1")
    ws = register_workspace_direct(
        rt,
        clock,
        cred.principal,
        alias=alias,
        checkout_dir=chk_dir,
        remote=f"https://github.example/{owner_id}/{alias}.git",
    )
    rt.policy.set_repo_policy(
        ws.repo_id,
        provider_egress_enabled=True,
        automatic_capture_enabled=True,
        manual_submission_enabled=True,
        post_session_review_enabled=True,
    )
    if with_quota:
        rt.policy.set_skill_review_quota_config(
            owner_id=owner_id,
            repo_id=ws.repo_id,
            enabled=True,
            max_reviews_per_day=cap,
        )
    rt.store.reconcile_policy()

    sessions = SessionStore(rt.store, rt.policy)
    sess = sessions.bind_session(
        principal_id=cred.principal.principal_id,
        repo_id=ws.repo_id,
        checkout_id=ws.checkout_id,
        harness_id="claude-code",
        raw_session_id=raw_sid,
        now=clock.now(),
    )
    task_id = f"task-{new_id()}"
    sessions.ensure_task_handoff(
        task_id=task_id,
        repo_id=ws.repo_id,
        checkout_id=ws.checkout_id,
        session_ref=sess.session_ref,
        now=clock.now(),
    )
    use_rcpt = rcpt if rcpt is not None else _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    seg = sessions.open_or_switch_segment(
        session_ref=sess.session_ref,
        checkout_id=ws.checkout_id,
        profile=use_rcpt.fingerprint.recipient_profile,
        now=clock.now(),
    )
    if end_session:
        clock.advance(dt.timedelta(seconds=2))
        ev_end = CaptureEventRecord(
            event_id=f"evt-end-{new_id()}",
            producer_stream="stream-end",
            sequence=99,
            harness_id="claude-code",
            kind="session_end",
            recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            payload={"summary": "session finished"},
            session_ref=sess.session_ref,
            source_metadata={"host_version": use_rcpt.fingerprint.host_version},
        )
        sessions.record_session_event(
            session_ref=sess.session_ref,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            task_id=task_id,
            producer_stream="stream-end",
            event=ev_end,
            now=clock.now(),
        )
    return cred, ws, sess.session_ref, task_id, seg.segment_id, use_rcpt


def _record_exposed_event(
    rt: Runtime,
    clock: FakeClock,
    *,
    repo_id: str,
    checkout_id: str,
    principal_id: str,
    session_ref: str,
    task_id: str,
    segment_id: str,
    stream: str,
    seq: int,
    payload: dict[str, JsonValue],
    exposure: ExposureEvidence = ExposureEvidence.SENT_TO_RECIPIENT,
    model_call_id: str | None = "mcall-verified-1",
    host_version: str = "2.1.337",
) -> str:
    clock.advance(dt.timedelta(seconds=1))
    ev_id = f"evt-{stream}-{seq}-{new_id()[:8]}"
    ev = CaptureEventRecord(
        event_id=ev_id,
        producer_stream=stream,
        sequence=seq,
        harness_id="claude-code",
        kind="tool_post",
        recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        payload=payload,
        session_ref=session_ref,
        source_metadata={"host_version": host_version},
    )
    body = json.dumps(payload, sort_keys=True).encode("utf-8")
    digest = digest_bytes(body)
    staged = StagedCaptureEvent(
        record=ev,
        payload_bytes=body,
        payload_digest=digest,
        source="tool_observed",
        source_verification="verified_host",
    )
    sessions = SessionStore(rt.store, rt.policy)
    def _link_committed(db: sqlite3.Connection, row: StagedCaptureEvent) -> None:
        sessions.link_committed_event_in_tx(
            db,
            event=row.record,
            payload_digest=row.payload_digest,
            repo_id=repo_id,
            checkout_id=checkout_id,
        )

    KernelCaptureStore(rt.store).commit_staged_batch(
        producer_stream=stream,
        repo_id=repo_id,
        checkout_id=checkout_id,
        principal_id=principal_id,
        events=(staged,),
        gaps=(),
        now=clock.now(),
        on_event_committed_in_tx=_link_committed,
    )
    sessions.record_capture_exposure(
        event_id=ev_id,
        item_ref=ev_id,
        item_digest=digest,
        segment_id=segment_id,
        exposure_evidence=exposure,
        completed_model_call_id=model_call_id,
        recorded_at=clock.now(),
    )
    return ev_id


def _build_skill_review_service(
    rt: Runtime,
    clock: FakeClock,
    rcpt: ReviewHostReceipt | None = None,
    fp: ReviewProfileFingerprint | None = None,
) -> Any:
    from superbrain.composition._daemon_handoff_factory import build_default_skill_review_service

    svc = build_default_skill_review_service(
        rt=rt,
        clock=clock,
        writer_epoch=rt.lease.epoch,
        host_receipt=rcpt,
        current_fingerprint=fp,
    )
    assert svc is not None
    return svc


def _build_bridge_with_review(
    rt: Runtime,
    clock: FakeClock,
    rcpt: ReviewHostReceipt | None = None,
    fp: ReviewProfileFingerprint | None = None,
) -> KernelBridge:
    from superbrain.composition._daemon_handoff_factory import build_default_handoff_domain

    domain = build_default_handoff_domain(
        rt=rt,
        clock=clock,
        writer_epoch=rt.lease.epoch,
        host_receipt=rcpt,
        current_fingerprint=fp,
    )
    assert domain is not None
    return KernelBridge(store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=domain)


def test_store_v14_and_policy_v11_migration_restore_fences_and_sp4_4_tables(trusted_tmp: Path) -> None:
    """Bumping brain.db->v14 & policy.db->v11 migrates from v1..v13/v1..v10, enforces pairing, and seeds SP4-4 DDL."""
    from superbrain.composition.kernel_projections import kernel_store_extensions

    assert code_version(KERNEL_STORE_MIGRATIONS) == 16
    assert code_version(KERNEL_POLICY_MIGRATIONS) == 13
    assert KERNEL_STORE_MIGRATIONS[-1].to_version == 16
    assert KERNEL_STORE_MIGRATIONS[-1].min_reader_version == 16
    assert KERNEL_POLICY_MIGRATIONS[-1].to_version == 13
    assert KERNEL_POLICY_MIGRATIONS[-1].min_reader_version == 13

    clock = FakeClock(_BASE_TIME)
    adapters = os_adapters(clock=clock)
    handlers, kinds = kernel_store_extensions()

    # Step 1: Open v13 / v10 runtime (one version behind) and migrate up to v14 / v11
    root_path = trusted_tmp / "mig-13-10"
    rt_old = open_runtime(
        root_path,
        adapters,
        handlers=handlers,
        kinds=kinds,
        store_migrations=KERNEL_STORE_MIGRATIONS[:13],
        policy_migrations=KERNEL_POLICY_MIGRATIONS[:10],
    )
    store_id = rt_old.store.store_id
    bkp_s13 = create_store_backup(rt_old.store, adapters, clock.now())
    bkp_p10 = create_policy_backup(rt_old.policy, adapters, clock.now())
    _ = bkp_p10
    rt_old.close()

    with maintenance_lease(root_path, adapters) as (root, lease):
        rep_p = migrate_database(
            root, lease, adapters, target="policy", migrations=KERNEL_POLICY_MIGRATIONS, now=clock.now()
        )
        assert rep_p.from_version == 10 and rep_p.to_version == 13
        rep_s = migrate_database(
            root, lease, adapters, target="store", migrations=KERNEL_STORE_MIGRATIONS, now=clock.now()
        )
        assert rep_s.from_version == 13 and rep_s.to_version == 16

    assert read_schema_info(DataRoot.at(root_path).store_db) == SchemaInfo(16, 16, store_id)
    assert read_schema_info(DataRoot.at(root_path).policy_db) == SchemaInfo(13, 13, store_id)

    # Also test migrating from v1 (initial schema) all the way to v14 / v11
    root_v1 = trusted_tmp / "mig-1-1"
    rt_v1 = open_runtime(
        root_v1,
        adapters,
        store_migrations=KERNEL_STORE_MIGRATIONS[:1],
        policy_migrations=KERNEL_POLICY_MIGRATIONS[:1],
    )
    v1_sid = rt_v1.store.store_id
    rt_v1.close()
    with maintenance_lease(root_v1, adapters) as (r1, l1):
        migrate_database(r1, l1, adapters, target="policy", migrations=KERNEL_POLICY_MIGRATIONS, now=clock.now())
        migrate_database(r1, l1, adapters, target="store", migrations=KERNEL_STORE_MIGRATIONS, now=clock.now())
    assert read_schema_info(DataRoot.at(root_v1).store_db) == SchemaInfo(16, 16, v1_sid)
    assert read_schema_info(DataRoot.at(root_v1).policy_db) == SchemaInfo(13, 13, v1_sid)

    # Version fences: pre-v14 / pre-v11 binaries must refuse opening or restoring v14 / v11
    with pytest.raises(BrainError) as exc_s:
        adm = admit_existing_pair(
            root_path,
            store_id,
            adapters,
            purpose="serve",
            store_migrations=KERNEL_STORE_MIGRATIONS[:13],
            policy_migrations=KERNEL_POLICY_MIGRATIONS,
        )
        adm.release()
    assert exc_s.value.code is ErrorCode.UNSUPPORTED_VERSION

    with pytest.raises(BrainError) as exc_p:
        adm = admit_existing_pair(
            root_path,
            store_id,
            adapters,
            purpose="serve",
            store_migrations=KERNEL_STORE_MIGRATIONS,
            policy_migrations=KERNEL_POLICY_MIGRATIONS[:10],
        )
        adm.release()
    assert exc_p.value.code is ErrorCode.UNSUPPORTED_VERSION

    with maintenance_lease(root_path, adapters) as (root, lease):
        pol = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            with pytest.raises(BrainError) as exc_rs:
                restore_store(
                    root, lease, adapters, bkp_s13, pol, now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS[:13]
                )
            assert exc_rs.value.code is ErrorCode.UNSUPPORTED_VERSION
        finally:
            pol.close()

        with pytest.raises(BrainError) as exc_rp:
            restore_policy(
                root,
                lease,
                adapters,
                bkp_p10,
                store_id=store_id,
                now=clock.now(),
                migrations=KERNEL_POLICY_MIGRATIONS[:10],
            )
        assert exc_rp.value.code is ErrorCode.UNSUPPORTED_VERSION

    # Verify all v14 store tables (SP4-1..3 + SP4-4 shared tables) & v11 policy tables + doctor snapshot
    with contextlib.closing(sqlite3.connect(DataRoot.at(root_path).store_db)) as sconn:
        stables = {str(r[0]) for r in sconn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    for required in (
        "skill_review_slots",
        "skill_review_windows",
        "skill_review_markers",
        "skill_review_task_epochs",
        "skill_review_restore_state",
        "skill_review_pending",
        "skill_variant_merges",
        "skill_dormant_states",
        "skill_default_proposals",
    ):
        assert required in stables

    with contextlib.closing(sqlite3.connect(DataRoot.at(root_path).policy_db)) as pconn:
        ptables = {str(r[0]) for r in pconn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        for required_p in (
            "skill_review_quota_configs",
            "skill_review_invocations",
            "skill_review_accounting_locks",
            "skill_promotion_grants",
            "skill_promotion_grant_items",
        ):
            assert required_p in ptables
        # Verify skill_activation_grants permits 'skill_promote' without editing historical v10 migration
        pconn.execute(
            "INSERT INTO skill_activation_grants "
            "(grant_id, approval_id, skill_id, revision_epoch, revision, digest, family_id, variant_key, "
            "scope, repo_key, trust_generation, expected_restore_epoch, signer_id, base_ref_json, intent_id, "
            "state, end_reason, opened_at, ended_at, grant_action) "
            "VALUES ('g-promote-1', 'ap-1', 'sk-1', 1, 1, ?, 'fam-1', 'default', 'owner', '', 1, 0, "
            "'sig-1', NULL, '', 'active', NULL, ?, NULL, 'skill_promote')",
            (digest_bytes(b"s1"), clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")),
        )

    doc = read_doctor_snapshot(root_path, adapters)
    assert doc.schema.store_version == 16 and doc.schema.policy_version == 13


def test_auto_manual_share_task_slot_and_reservation(trusted_tmp: Path) -> None:
    """Auto post-session & manual request_improvement(skill_review) share 1 slot, 1 Job & 1 policy.db reservation."""
    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    rt = open_kernel_job_runtime(trusted_tmp / "share-slot", os_, role="sp4-share")
    try:
        cred, ws, sref, task_id, seg_id, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "chk-share", raw_sid="RAW-SHARE-1", end_session=True
        )
        _record_exposed_event(
            rt,
            clock,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id,
            session_ref=sref,
            task_id=task_id,
            segment_id=seg_id,
            stream="stream-w1",
            seq=1,
            payload={"tool": "Bash", "command": "pytest", "exit_code": 1, "signal": "error_fixed"},
        )
        fp = _make_live_fingerprint(rcpt)
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        bridge = _build_bridge_with_review(rt, clock, rcpt=rcpt, fp=fp)
        scope = Scope(ws.repo_id, ws.checkout_id)

        # 1. Auto trigger opens W1 -> 1 Job, 1 slot, 1 policy reservation
        auto_res = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            task_id=task_id,
            session_ref=sref,
            principal=cred.principal,
        )
        assert auto_res.admitted is True and auto_res.job_id is not None
        job_id = auto_res.job_id

        # 2. Manual request_improvement(job_kind="skill_review") concurrently / sequentially joins the SAME W1 job!
        man_resp = _dispatch(
            bridge,
            rt,
            cred,
            "request_improvement",
            {
                "workspace_id": ws.repo_id,
                "task_id": task_id,
                "job_kind": "skill_review",
                "idempotency_key": "sp4-manual-idem-0001",
            },
            scope=scope,
        )
        assert man_resp["ok"] is True and man_resp["data"] == {"job_id": job_id, "state": "queued"}

        # Retry with SAME idempotency_key -> SAME job_id; retry with NEW key while W1 active -> SAME job_id!
        man_retry = _dispatch(
            bridge,
            rt,
            cred,
            "request_improvement",
            {
                "workspace_id": ws.repo_id,
                "task_id": task_id,
                "job_kind": "skill_review",
                "idempotency_key": "sp4-manual-idem-0001",
            },
            scope=scope,
        )
        assert man_retry["ok"] is True and man_retry["data"]["job_id"] == job_id

        # Reverse order on second task: manual first -> auto second joins the SAME Job & 1 reservation
        _, ws2, sref2, task_id2, seg_id2, rcpt2 = _seed_review_workspace(
            rt, clock, trusted_tmp / "chk-share-2", alias="repo-sp4-2", raw_sid="RAW-SHARE-2", end_session=True
        )
        # Verify count across repo 1 first (principal reuse across repo 2 stays isolated):
        jobs_t1 = rt.store._db.execute(
            "SELECT job_id FROM skill_review_windows WHERE task_id = ?", (task_id,)
        ).fetchall()
        invs_t1 = rt.policy._db.execute(
            "SELECT invocation_id, state, cost_usd FROM skill_review_invocations WHERE task_id = ?", (task_id,)
        ).fetchall()
        assert len(jobs_t1) == 1
        assert len(invs_t1) == 1 and invs_t1[0][1] == "reserved" and invs_t1[0][2] == "unknown"

        # Different explicit payload/binding conflict -> REVISION_CONFLICT (§6.3)
        with pytest.raises(BrainError) as exc_conf:
            svc.admit_manual_review(
                owner_id=cred.principal.owner_id,
                repo_id=ws.repo_id,
                checkout_id=ws.checkout_id,
                task_id=task_id,
                session_ref=digest_bytes(b"different-session-ref"),
                principal=cred.principal,
            )
        assert exc_conf.value.code is ErrorCode.REVISION_CONFLICT

        # job_kind="improvement" still fails closed with CAPABILITY_UNAVAILABLE
        imp_other = _dispatch(
            bridge,
            rt,
            cred,
            "request_improvement",
            {
                "workspace_id": ws.repo_id,
                "task_id": task_id,
                "job_kind": "improvement",
                "idempotency_key": "sp4-manual-idem-imp1",
            },
            scope=scope,
        )
        assert imp_other["ok"] is False and imp_other["error"]["code"] == ErrorCode.CAPABILITY_UNAVAILABLE.value
        _ = (ws2, sref2, task_id2, seg_id2, rcpt2)
    finally:
        rt.close()


def test_late_window_waits_for_discard_and_new_material(trusted_tmp: Path) -> None:
    """W2 opens ONLY after W1 ends discarded, slot free, session eligible, AND new signal exists."""
    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    rt = open_kernel_job_runtime(trusted_tmp / "w2-gate", os_, role="sp4-w2")
    try:
        cred, ws, sref, task_id, seg_id, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "chk-w2", raw_sid="RAW-W2-1", end_session=True
        )
        e1 = _record_exposed_event(
            rt,
            clock,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id,
            session_ref=sref,
            task_id=task_id,
            segment_id=seg_id,
            stream="stream-w2",
            seq=1,
            payload={"tool": "Bash", "command": "pytest", "exit_code": 1, "signal": "error_fixed"},
        )
        fp = _make_live_fingerprint(rcpt)
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)

        r1 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            task_id=task_id,
            session_ref=sref,
            principal=cred.principal,
        )
        assert r1.admitted is True and r1.job_id is not None and r1.window_no == 1
        w1_job = r1.job_id

        # Late event with error_fixed arrives WHILE W1 is still active -> W2 MUST wait (0 new job)
        _record_exposed_event(
            rt,
            clock,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id,
            session_ref=sref,
            task_id=task_id,
            segment_id=seg_id,
            stream="stream-w2",
            seq=2,
            payload={"tool": "Bash", "command": "pytest", "exit_code": 0, "signal": "error_fixed"},
        )
        wait_res = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            task_id=task_id,
            session_ref=sref,
            principal=cred.principal,
        )
        assert wait_res.admitted is False and wait_res.reason_code == "active_slot_occupied"

        # Separate task without new qualifying signal after W1 discarded -> NO W2!
        cred2, ws2, sref2, task_no_sig, seg2, rcpt2 = _seed_review_workspace(
            rt, clock, trusted_tmp / "chk-w2-b", alias="repo-w2-b", raw_sid="RAW-W2-2", end_session=True
        )
        _record_exposed_event(
            rt,
            clock,
            repo_id=ws2.repo_id,
            checkout_id=ws2.checkout_id,
            principal_id=cred2.principal.principal_id,
            session_ref=sref2,
            task_id=task_no_sig,
            segment_id=seg2,
            stream="stream-w2-b",
            seq=1,
            payload={"tool": "Edit", "text": "fixed check", "signal": "error_fixed"},
        )
        svc2 = _build_skill_review_service(rt, clock, rcpt=rcpt2, fp=_make_live_fingerprint(rcpt2))
        b1 = svc2.trigger_post_session_review(
            owner_id=cred2.principal.owner_id,
            repo_id=ws2.repo_id,
            checkout_id=ws2.checkout_id,
            task_id=task_no_sig,
            session_ref=sref2,
            principal=cred2.principal,
        )
        assert b1.admitted and b1.job_id is not None
        svc2.finish_discarded(job_id=b1.job_id, reason="no_candidate_signal", invocation_spawned=False)
        # Same material -> NO W2
        assert (
            svc2.trigger_post_session_review(
                owner_id=cred2.principal.owner_id,
                repo_id=ws2.repo_id,
                checkout_id=ws2.checkout_id,
                task_id=task_no_sig,
                session_ref=sref2,
                principal=cred2.principal,
            ).admitted
            is False
        )
        # New exposed event WITHOUT error_fixed or user_correction -> STILL NO W2
        _record_exposed_event(
            rt,
            clock,
            repo_id=ws2.repo_id,
            checkout_id=ws2.checkout_id,
            principal_id=cred2.principal.principal_id,
            session_ref=sref2,
            task_id=task_no_sig,
            segment_id=seg2,
            stream="stream-w2-b",
            seq=2,
            payload={"tool": "Read", "text": "plain extra read"},
        )
        no_sig_w2 = svc2.trigger_post_session_review(
            owner_id=cred2.principal.owner_id,
            repo_id=ws2.repo_id,
            checkout_id=ws2.checkout_id,
            task_id=task_no_sig,
            session_ref=sref2,
            principal=cred2.principal,
        )
        assert no_sig_w2.admitted is False and no_sig_w2.reason_code == "no_new_signal_for_w2"

        # Now W1 on task_id finishes discarded -> W2 opens with set(W2)-set(W1) having error_fixed!
        svc.finish_discarded(job_id=w1_job, reason="transient_abort", invocation_spawned=True)
        r2 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            task_id=task_id,
            session_ref=sref,
            principal=cred.principal,
        )
        assert r2.admitted is True and r2.window_no == 2 and r2.job_id is not None and r2.job_id != w1_job
        # Parse error keeps invocation accounting, records discarded(parse_error), and max_windows=2 forbids W3!
        svc.finish_parse_error(job_id=r2.job_id)
        _record_exposed_event(
            rt,
            clock,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id,
            session_ref=sref,
            task_id=task_id,
            segment_id=seg_id,
            stream="stream-w2",
            seq=3,
            payload={"tool": "User", "signal": "user_correction", "text": "Fix command"},
        )
        r3 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            task_id=task_id,
            session_ref=sref,
            principal=cred.principal,
        )
        assert r3.admitted is False and r3.reason_code == "max_windows_reached"
        _ = e1
    finally:
        rt.close()


def test_daily_limit_and_unknown_cost_survive_restore(trusted_tmp: Path) -> None:
    """Case 102 + locked 20/day UTC quota + unknown cost + fail-closed unconfigured + two-store restore locks."""
    clock = FakeClock(dt.datetime(2026, 12, 7, 23, 50, 0, tzinfo=dt.UTC))
    os_ = os_adapters(clock=clock)
    rt = open_kernel_job_runtime(trusted_tmp / "quota-restore", os_, role="sp4-quota")
    try:
        # 1. Fail closed when quota unconfigured (cap = 0 -> quota_exhausted!)
        cred, ws, sref0, t0, seg0, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "chk-q0", raw_sid="RAW-Q-0", with_quota=False
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sref0,
            task_id=t0, segment_id=seg0, stream="sq0", seq=1, payload={"tool": "Bash", "signal": "error_fixed"},
        )
        fp = _make_live_fingerprint(rcpt)
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        unconf = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t0, session_ref=sref0, principal=cred.principal,
        )
        assert unconf.admitted is False and unconf.reason_code == "quota_exhausted"

        # 2. Configure locked rollout cap (20/day); reject cap > 20
        with pytest.raises(BrainError) as exc_cap:
            rt.policy.set_skill_review_quota_config(
                owner_id=cred.principal.owner_id, repo_id=ws.repo_id, enabled=True, max_reviews_per_day=21
            )
        assert exc_cap.value.code is ErrorCode.INVALID_INPUT

        rt.policy.set_skill_review_quota_config(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, enabled=True, max_reviews_per_day=20
        )
        bkp_policy_early = create_policy_backup(rt.policy, os_, clock.now())
        sessions = SessionStore(rt.store, rt.policy)

        # Spend 20 invocations on Day 1 (mix of succeeded_no_candidate + timeout with cost_usd='unknown')
        for idx in range(20):
            s_i = sessions.bind_session(
                principal_id=cred.principal.principal_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                harness_id="claude-code", raw_session_id=f"RAW-Q-{idx+1}", now=clock.now(),
            )
            t_i = f"task-q-{idx+1}"
            sessions.ensure_task_handoff(
                task_id=t_i, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                session_ref=s_i.session_ref, now=clock.now(),
            )
            seg_i = sessions.open_or_switch_segment(
                session_ref=s_i.session_ref, checkout_id=ws.checkout_id,
                profile=rcpt.fingerprint.recipient_profile, now=clock.now(),
            )
            ev_end = CaptureEventRecord(
                event_id=f"evt-qend-{idx}", producer_stream=f"sqe-{idx}", sequence=99, harness_id="claude-code",
                kind="session_end", recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                payload={"ok": True}, session_ref=s_i.session_ref,
                source_metadata={"host_version": rcpt.fingerprint.host_version},
            )
            sessions.record_session_event(
                session_ref=s_i.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                task_id=t_i, producer_stream=f"sqe-{idx}", event=ev_end, now=clock.now(),
            )
            _record_exposed_event(
                rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                principal_id=cred.principal.principal_id, session_ref=s_i.session_ref,
                task_id=t_i, segment_id=seg_i.segment_id, stream=f"sq-{idx}", seq=1,
                payload={"tool": "Bash", "step": idx, "signal": "error_fixed"},
            )
            res_i = svc.trigger_post_session_review(
                owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                task_id=t_i, session_ref=s_i.session_ref, principal=cred.principal,
            )
            assert res_i.admitted is True and res_i.job_id is not None
            if idx == 0:
                svc.finish_timeout_or_cancelled(job_id=res_i.job_id, timed_out=True, reason="deadline_exceeded")
            else:
                svc.finish_no_candidate(job_id=res_i.job_id)

        # 21st on Day 1 hits quota_exhausted -> prepare_task surfaces SkillReviewPending(reason="quota_exhausted")
        over = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t0, session_ref=sref0, principal=cred.principal,
        )
        assert over.admitted is False and over.reason_code == "quota_exhausted"
        bridge = _build_bridge_with_review(rt, clock, rcpt=rcpt, fp=fp)
        prep = _dispatch(
            bridge, rt, cred, "prepare_task",
            {
                "workspace_id": ws.repo_id,
                "checkout_id": ws.checkout_id,
                "description": "check quota seam",
                "idempotency_key": "sp4-prep-quota-0001",
            },
            scope=Scope(ws.repo_id, ws.checkout_id),
        )
        assert prep["ok"] is True
        assert "skill_review_pending" in prep["data"]["degraded_codes"]
        assert prep["data"]["skill_review"]["reason"] == "quota_exhausted"
        store_id = rt.store.store_id
        bkp_store_post20 = create_store_backup(rt.store, os_, clock.now())
        _ = bkp_store_post20
    finally:
        rt.close()

    # 3. Restore policy DB from early backup BEFORE the 20 invocations -> lock + carry forward 20 & cost_usd='unknown'
    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(trusted_tmp / "quota-restore", os_) as (root, lease):
        restore_policy(
            root,
            lease,
            os_,
            bkp_policy_early,
            store_id=store_id,
            now=clock.now(),
            migrations=KERNEL_POLICY_MIGRATIONS,
        )

    rt2 = reopen_kernel_job_runtime(trusted_tmp / "quota-restore", store_id, os_)
    try:
        svc2 = _build_skill_review_service(rt2, clock, rcpt=rcpt, fp=fp)
        # Immediately fail closed with accounting_locked on first post-restore call
        locked_res = svc2.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t0, session_ref=sref0, principal=cred.principal,
        )
        assert locked_res.admitted is False and locked_res.reason_code == "accounting_locked"

        # Unlock accounting lock after reconciliation -> carried-forward invocations still enforce cap!
        utc_day = clock.now().astimezone(dt.UTC).strftime("%Y-%m-%d")
        rt2.policy.unlock_skill_review_accounting_lock(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, utc_day=utc_day, actor="operator:test"
        )
        invs_after = rt2.policy._db.execute(
            "SELECT COUNT(*), SUM(CASE WHEN cost_usd = 'unknown' THEN 1 ELSE 0 END) "
            "FROM skill_review_invocations WHERE owner_id = ? AND repo_id = ? AND utc_day = ?",
            (cred.principal.owner_id, ws.repo_id, utc_day),
        ).fetchone()
        assert int(invs_after[0]) == 20 and int(invs_after[1]) >= 1
        still_full = svc2.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t0, session_ref=sref0, principal=cred.principal,
        )
        assert still_full.admitted is False and still_full.reason_code == "quota_exhausted"

        # 4. Advance across UTC midnight (YYYY-MM-DD rollover) -> fresh 20 quota becomes available!
        clock.set(dt.datetime(2026, 12, 8, 0, 0, 1, tzinfo=dt.UTC))
        next_day_ok = svc2.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t0, session_ref=sref0, principal=cred.principal,
        )
        assert next_day_ok.admitted is True and next_day_ok.job_id is not None
    finally:
        rt2.close()


def test_case_98_and_108_markers_result_lost_no_candidate_and_positive_twins(trusted_tmp: Path) -> None:
    """Case 98/108: no_candidate result_ref=None vs result_lost, history_unknown across chained restores, O9 7d TTL."""
    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "case-108"
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    fp = _make_live_fingerprint(rcpt)
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-108")
    try:
        store_id = rt.store.store_id

        # Create backup A BEFORE task T exists
        bkp_a_no_t = create_store_backup(rt.store, os_, clock.now())
        cred, ws, sref_t, task_t, seg_t, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "chk-108", raw_sid="RAW-108-T", rcpt=rcpt
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sref_t,
            task_id=task_t, segment_id=seg_t, stream="s108", seq=1, payload={"tool": "Bash", "signal": "error_fixed"},
        )
        # Also create task U on the same checkout for Case 98 TTL / blocked_by_policy / positive twin checks
        sessions = SessionStore(rt.store, rt.policy)
        s_u = sessions.bind_session(
            principal_id=cred.principal.principal_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            harness_id="claude-code", raw_session_id="RAW-108-U", now=clock.now(),
        )
        task_u = f"task-u-{new_id()}"
        sessions.ensure_task_handoff(
            task_id=task_u, repo_id=ws.repo_id, checkout_id=ws.checkout_id, session_ref=s_u.session_ref, now=clock.now()
        )
        seg_u = sessions.open_or_switch_segment(
            session_ref=s_u.session_ref, checkout_id=ws.checkout_id,
            profile=rcpt.fingerprint.recipient_profile, now=clock.now(),
        )
        # IN_PROGRESS_UNKNOWN state on s_u is also review-eligible!
        sessions.record_session_event(
            session_ref=s_u.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_u, producer_stream="su-end",
            event=CaptureEventRecord(
                event_id="evt-u-1", producer_stream="su-end", sequence=1, harness_id="claude-code",
                kind="session_stale", recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                payload={"summary": "stale"}, session_ref=s_u.session_ref,
            ),
            now=clock.now(),
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=s_u.session_ref,
            task_id=task_u, segment_id=seg_u.segment_id, stream="su-mat", seq=1,
            payload={"tool": "Bash", "signal": "error_fixed"},
        )
        # IN_PROGRESS_UNKNOWN state on s_u is also review-eligible!
        with rt.store._immediate() as db:
            db.execute(
                "UPDATE sessions SET state = ? WHERE session_ref = ?",
                (SessionState.IN_PROGRESS_UNKNOWN.value, s_u.session_ref),
            )

        # Backup B WITH task T (material present, review not yet finished)
        bkp_b_with_t_before = create_store_backup(rt.store, os_, clock.now())

        # 1. Run review for T and finish succeeded_no_candidate (result_ref=None is valid when Job IS SUCCEEDED!)
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        admit_t = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_t, session_ref=sref_t, principal=cred.principal,
        )
        assert admit_t.admitted is True and admit_t.job_id is not None
        job_t = admit_t.job_id

        # Backup C with queued W1 job for T -> after restore, queued job in snapshot MUST cancel pre-queue!
        bkp_c_with_pending = create_store_backup(rt.store, os_, clock.now())
        svc.finish_no_candidate(job_id=job_t)

        # Same live DB: no_candidate marker returns prior job_id (SUCCEEDED), NOT result_lost, and blocks new windows
        reuse_auto = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_t, session_ref=sref_t, principal=cred.principal,
        )
        assert (
            reuse_auto.admitted is False
            and reuse_auto.job_id == job_t
            and reuse_auto.reason_code == "succeeded_no_candidate"
        )

        # Case 98: manual_submission=False -> blocked_by_policy; post_session_review=False -> flag_disabled
        bridge_live = _build_bridge_with_review(rt, clock, rcpt=rcpt, fp=fp)
        rt.policy.set_repo_policy(
            ws.repo_id, provider_egress_enabled=True, manual_submission_enabled=False, post_session_review_enabled=True
        )
        rt.store.reconcile_policy()
        prep_blocked = _dispatch(
            bridge_live, rt, cred, "prepare_task",
            {
                "workspace_id": ws.repo_id,
                "checkout_id": ws.checkout_id,
                "description": "case 98 manual off",
                "idempotency_key": "sp4-prep-c98-manoff",
            },
            scope=Scope(ws.repo_id, ws.checkout_id),
        )
        assert prep_blocked["ok"] is True
        assert "skill_review_pending" in prep_blocked["data"]["degraded_codes"]
        assert prep_blocked["data"]["skill_review"]["reason"] == "blocked_by_policy"
        assert "material_refs" not in prep_blocked["data"]["skill_review"]

        rt.policy.set_repo_policy(
            ws.repo_id, provider_egress_enabled=True, manual_submission_enabled=True, post_session_review_enabled=False
        )
        rt.store.reconcile_policy()
        prep_flag = _dispatch(
            bridge_live, rt, cred, "prepare_task",
            {
                "workspace_id": ws.repo_id,
                "checkout_id": ws.checkout_id,
                "description": "case 98 flag off",
                "idempotency_key": "sp4-prep-c98-flagoff",
            },
            scope=Scope(ws.repo_id, ws.checkout_id),
        )
        assert prep_flag["ok"] is True
        assert prep_flag["data"]["skill_review"]["reason"] == "flag_disabled"
        rt.policy.set_repo_policy(
            ws.repo_id, provider_egress_enabled=True, manual_submission_enabled=True, post_session_review_enabled=True
        )
        rt.store.reconcile_policy()

        # Check Case 98 O9 7d TTL (604800s): 604800s OK, +1s -> profile_unverified
        expired_at = dt.datetime.fromisoformat(rcpt.observed_at.replace("Z", "+00:00")) + dt.timedelta(seconds=604801)
        svc_ttl_exp = _build_skill_review_service(
            rt, FakeClock(expired_at),
            rcpt=rcpt, fp=fp,
        )
        exp_res = svc_ttl_exp.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_u, session_ref=s_u.session_ref, principal=cred.principal,
        )
        assert exp_res.admitted is False and exp_res.reason_code == "profile_unverified"
        codex_rcpt = _load_receipt(_CODEX_RECEIPT_PATH, observed_at=clock.now())
        svc_codex = _build_skill_review_service(rt, clock, rcpt=codex_rcpt, fp=_make_live_fingerprint(codex_rcpt))
        codex_res = svc_codex.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_u, session_ref=s_u.session_ref, principal=cred.principal,
        )
        assert codex_res.admitted is False and codex_res.reason_code == "profile_unverified"
    finally:
        rt.close()

    # 2b. Restore C (containing queued W1 job_t for T): queued job MUST become CANCELLED before queue opens!
    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, os_) as (root, lease):
        pol = PolicyStore.open(root, lease, os_, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(root, lease, os_, bkp_c_with_pending, pol, clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
        finally:
            pol.close()
    rt_c = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        from superbrain.storage.idempotency import StagedKernelStore

        ks_c = StagedKernelStore(rt_c.store, rt_c.policy, writer_epoch=rt_c.lease.epoch)
        cancelled_job = ks_c.transact(lambda tx: tx.read_job(job_t))
        assert cancelled_job is not None and cancelled_job.state is JobState.CANCELLED
    finally:
        rt_c.close()

    # 2. Restore B (before T succeeded): T's durable marker survives restore, Job missing -> skill_review_result_lost!
    clock.advance(dt.timedelta(seconds=10))
    with maintenance_lease(root_path, os_) as (root, lease):
        pol = PolicyStore.open(root, lease, os_, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(root, lease, os_, bkp_b_with_t_before, pol, clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
        finally:
            pol.close()

    rt2 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        svc2 = _build_skill_review_service(rt2, clock, rcpt=rcpt, fp=fp)
        lost_auto = svc2.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_t, session_ref=sref_t, principal=cred.principal,
        )
        assert (
            lost_auto.admitted is False
            and lost_auto.reason_code == "skill_review_result_lost"
            and lost_auto.job_id == job_t
        )
        bridge2 = _build_bridge_with_review(rt2, clock, rcpt=rcpt, fp=fp)
        prep2 = _dispatch(
            bridge2, rt2, cred, "prepare_task",
            {
                "workspace_id": ws.repo_id,
                "checkout_id": ws.checkout_id,
                "description": "task T lost",
                "task_id": task_t,
                "idempotency_key": "sp4-prep-lost-0001",
            },
            scope=Scope(ws.repo_id, ws.checkout_id),
        )
        assert prep2["ok"] is True and "skill_review_result_lost" in prep2["data"]["degraded_codes"]
    finally:
        rt2.close()

    # 3. Restore A (without T) then B (with T): durable marker MUST still carry through A into B!
    for bkp_next in (bkp_a_no_t, bkp_b_with_t_before):
        clock.advance(dt.timedelta(seconds=5))
        with maintenance_lease(root_path, os_) as (root, lease):
            pol = PolicyStore.open(root, lease, os_, migrations=KERNEL_POLICY_MIGRATIONS)
            try:
                restore_store(root, lease, os_, bkp_next, pol, clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
            finally:
                pol.close()
    rt3 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        svc3 = _build_skill_review_service(rt3, clock, rcpt=rcpt, fp=fp)
        chained_lost = svc3.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_t, session_ref=sref_t, principal=cred.principal,
        )
        assert (
            chained_lost.admitted is False
            and chained_lost.reason_code == "skill_review_result_lost"
            and chained_lost.job_id == job_t
        )
    finally:
        rt3.close()

    # 4. Simulate live brain.db LOST -> restore A then B: U gets history_unknown, new task works!
    dr = DataRoot.at(root_path)
    for fname in (dr.store_db, dr.store_db.with_name("brain.db-wal"), dr.store_db.with_name("brain.db-shm")):
        if fname.exists():
            fname.unlink()
    for bkp_seq in (bkp_a_no_t, bkp_b_with_t_before):
        clock.advance(dt.timedelta(seconds=5))
        with maintenance_lease(root_path, os_) as (root, lease):
            pol = PolicyStore.open(root, lease, os_, migrations=KERNEL_POLICY_MIGRATIONS)
            try:
                restore_store(root, lease, os_, bkp_seq, pol, clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
            finally:
                pol.close()

    rt4 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        svc4 = _build_skill_review_service(rt4, clock, rcpt=rcpt, fp=fp)
        unk_u = svc4.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_u, session_ref=s_u.session_ref, principal=cred.principal,
        )
        assert unk_u.admitted is False and unk_u.reason_code == "skill_review_history_unknown"
        bridge4 = _build_bridge_with_review(rt4, clock, rcpt=rcpt, fp=fp)
        prep4 = _dispatch(
            bridge4, rt4, cred, "prepare_task",
            {
                "workspace_id": ws.repo_id,
                "checkout_id": ws.checkout_id,
                "description": "task U unk",
                "task_id": task_u,
                "idempotency_key": "sp4-prep-hunk-0001",
            },
            scope=Scope(ws.repo_id, ws.checkout_id),
        )
        assert prep4["ok"] is True and "skill_review_history_unknown" in prep4["data"]["degraded_codes"]

        # New post-restore task runs cleanly!
        s_new = SessionStore(rt4.store, rt4.policy).bind_session(
            principal_id=cred.principal.principal_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            harness_id="claude-code", raw_session_id="RAW-POST-RESTORE-NEW", now=clock.now(),
        )
        t_new = f"task-new-{new_id()}"
        SessionStore(rt4.store, rt4.policy).ensure_task_handoff(
            task_id=t_new,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            session_ref=s_new.session_ref,
            now=clock.now(),
        )
        seg_new = SessionStore(rt4.store, rt4.policy).open_or_switch_segment(
            session_ref=s_new.session_ref, checkout_id=ws.checkout_id,
            profile=rcpt.fingerprint.recipient_profile, now=clock.now(),
        )
        SessionStore(rt4.store, rt4.policy).record_session_event(
            session_ref=s_new.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_new, producer_stream="snew-end",
            event=CaptureEventRecord(
                event_id="evt-new-end", producer_stream="snew-end", sequence=99, harness_id="claude-code",
                kind="session_end", recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                payload={"ok": True}, session_ref=s_new.session_ref,
                source_metadata={"host_version": rcpt.fingerprint.host_version},
            ),
            now=clock.now(),
        )
        _record_exposed_event(
            rt4, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=s_new.session_ref,
            task_id=t_new, segment_id=seg_new.segment_id, stream="snew", seq=1,
            payload={"tool": "Bash", "signal": "error_fixed"},
        )
        ok_new = svc4.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_new, session_ref=s_new.session_ref, principal=cred.principal,
        )
        assert ok_new.admitted is True and ok_new.job_id is not None
    finally:
        rt4.close()


def test_daemon_auto_scan_and_generic_executor_skips_skill_review(trusted_tmp: Path) -> None:
    """Real daemon continuity tick auto-admits ended session, generic executor skips it, MCP joins same job."""
    import threading
    import time

    from superbrain.adapters.os.tls_material import create_store_tls
    from superbrain.cli_api.loopback import LoopbackClient, LoopbackTarget
    from superbrain.composition import daemon_entry
    from superbrain.composition._daemon_session import DaemonTestHooks
    from superbrain.core.kernel import DaemonConfig, Ready, ToolCommand
    from tests.support.inc2_transport import FakeMonotonicClock
    from tests.support.kernel_auth import make_bootstrap_auth

    clock = FakeClock(dt.datetime(2026, 12, 3, 14, 0, tzinfo=dt.UTC))
    mono = FakeMonotonicClock()
    adapters = os_adapters(clock=clock, monotonic=mono)
    root_path = trusted_tmp / "sp4-daemon-auto"
    tls_dir = trusted_tmp / "sp4-daemon-tls"
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    fp = _make_live_fingerprint(rcpt)

    rt = open_kernel_job_runtime(root_path, adapters, role="sp4-daemon")
    try:
        cred, ws, sref, task_id, seg_id, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-d-chk", alias="repo-d-sp4", raw_sid="RAW-DAEMON-SP4",
            end_session=True, rcpt=rcpt,
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sref,
            task_id=task_id, segment_id=seg_id, stream="s-daemon", seq=1,
            payload={"tool": "Read", "signal": "error_fixed"},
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
                hooks=DaemonTestHooks(review_profile_resolver=lambda _rt: (rcpt, fp), review_worker_enabled=False),
            )
        ),
        name="sp4-auto-daemon",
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

        # Wait briefly for owner tick's _scan_continuity_if_due to admit the ended task
        admitted_jid: str | None = None
        for _ in range(40):
            with contextlib.closing(sqlite3.connect(DataRoot.at(root_path).store_db)) as conn:
                row = conn.execute(
                    "SELECT active_job_id FROM skill_review_slots WHERE task_id = ?", (task_id,)
                ).fetchone()
                if row is not None and row[0] is not None:
                    admitted_jid = str(row[0])
                    break
            time.sleep(0.05)
        assert admitted_jid is not None

        # Generic daemon JobExecutor must NOT claim or fail the skill_review job; request_improvement joins same ID
        imp = client.call(
            target,
            ToolCommand(
                "request_improvement",
                {
                    "schema_version": SCHEMA_VERSION,
                    "workspace_id": ws.repo_id,
                    "task_id": task_id,
                    "job_kind": "skill_review",
                    "idempotency_key": "sp4-daemon-mcp-1",
                },
                token=cred.token,
                selected_scope=scope,
            ),
        )
        assert imp["ok"] is True and imp["data"] == {"job_id": admitted_jid, "state": "queued"}

        gj = client.call(
            target,
            ToolCommand(
                "get_job",
                {"schema_version": SCHEMA_VERSION, "job_id": admitted_jid},
                token=cred.token,
                selected_scope=scope,
            ),
        )
        gj_data = gj["data"]
        assert gj["ok"] is True and isinstance(gj_data, dict) and gj_data["state"] == "queued"

        # Case 98 positive twin: active slot has no unreviewed pending fallback, so prepare_task omits seam
        prep = client.call(
            target,
            ToolCommand(
                "prepare_task",
                {
                    "schema_version": SCHEMA_VERSION,
                    "mode": "work",
                    "workspace_id": ws.repo_id,
                    "checkout_id": ws.checkout_id,
                    "description": "positive twin clean",
                    "idempotency_key": "sp4-daemon-prep-clean",
                },
                token=cred.token,
                selected_scope=scope,
            ),
        )
        assert prep["ok"] is True
        prep_data = prep["data"]
        assert isinstance(prep_data, dict)
        prep_degraded = prep_data["degraded_codes"]
        assert isinstance(prep_degraded, list) and "skill_review_pending" not in prep_degraded
        assert "skill_review" not in prep_data
    finally:
        stop_evt.set()
        thr.join(timeout=5.0)
        assert exits == [0]


def test_succeeded_draft_missing_revision_lost_and_provider_invocation_late_usage(trusted_tmp: Path) -> None:
    """Verify succeeded_draft loss on restore -> result_lost & ProviderInvocation outcome_unknown + late usage."""
    from superbrain.application.jobs import JobService
    from superbrain.storage.idempotency import StagedKernelStore
    from superbrain.storage.skills import SkillStore

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-draft-inv"
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    fp = _make_live_fingerprint(rcpt)
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-draft")
    try:
        store_id = rt.store.store_id
        cred, ws, sref, task_id, seg_id, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-chk-draft", raw_sid="RAW-DRAFT-INV", rcpt=rcpt
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sref,
            task_id=task_id, segment_id=seg_id, stream="s-dr", seq=1, payload={"tool": "Edit", "signal": "error_fixed"},
        )
        bkp_before = create_store_backup(rt.store, os_, clock.now())

        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        adm = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_id, session_ref=sref, principal=cred.principal,
        )
        assert adm.admitted and adm.job_id is not None
        job_id = adm.job_id

        # Lease + reserve ProviderInvocation synced with quota invocation, then crash/restore
        ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
        jsvc = JobService(ks, ks, rt.policy, clock, writer_epoch=rt.lease.epoch, accounting=rt.policy)
        lease = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
        assert lease is not None and lease.job_id == job_id
        jsvc.start(lease)
        inv_id = svc.reserve_provider_invocation(lease, max_amount="0.5")

        scope = Scope(ws.repo_id, ws.checkout_id)
        j_res = jsvc.get_job(job_id, cred.principal, selected_scope=scope)
        assert j_res.accounting_status == "reserved"

        # Crash/epoch bump -> stale ProviderInvocation + policy invocation transition to outcome_unknown
        jsvc2 = JobService(ks, ks, rt.policy, clock, writer_epoch=rt.lease.epoch + 1, accounting=rt.policy)
        counts = jsvc2.recover(rt.lease.epoch + 1)
        assert counts.invocations_unknown == 1
        assert rt.policy.recover_stale_skill_review_invocations(rt.lease.epoch + 1, clock.now()) == 1
        j_unk = jsvc2.get_job(job_id, cred.principal, selected_scope=scope)
        assert j_unk.accounting_status == "outcome_unknown"
        svc.record_late_usage(provider_invocation_id=inv_id, cost_usd="0.42")
        j_set = jsvc2.get_job(job_id, cred.principal, selected_scope=scope)
        assert j_set.accounting_status == "settled"
        prow = rt.policy._db.execute(
            "SELECT state, cost_usd, counted FROM skill_review_invocations "
            "WHERE job_id = ? ORDER BY attempt DESC LIMIT 1",
            (job_id,),
        ).fetchone()
        assert prow == ("settled", "0.42", 1)

        # Complete window as succeeded_draft pointing to a real draft skill revision
        sk_store = SkillStore(rt.store, rt.policy)
        skill_md = b"# Draft Skill\n\n## When To Use\nWhen running SP4 test\n\n## Steps\n1. Check.\n"
        skill_id = f"sk-{new_id()}"
        family_id = f"fam-{new_id()}"
        closure_dig = digest_bytes(skill_md)

        def _create_draft(tx: Any) -> SkillRef:
            return sk_store.tx_create_revision(
                tx,
                skill_id=skill_id,
                family_id=family_id,
                variant_key="claude-code:all",
                owner_id=cred.principal.owner_id,
                scope=SkillScope.PROJECT,
                repo_key=ws.repo_id,
                source=SkillSource.AGENT_REPORTED,
                status=SkillStatus.PENDING_APPROVAL,
                title="Draft skill summary",
                l0_summary="When running SP4 test",
                skill_md_bytes=skill_md,
                resources=(),
                tags=("sp4",),
                capabilities=(),
                closure_digest=closure_dig,
                base_ref=None,
                high_risk=False,
                indirect_command=False,
                principal_id=cred.principal.principal_id,
                now=clock.now(),
            )

        ks.stage_blob(skill_md)
        created_ref = ks.transact(_create_draft)
        svc2 = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        svc2.finish_candidate(job_id=job_id, kind="draft", ref=created_ref, cost_usd="0.42")
        assert svc2.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_id, session_ref=sref, principal=cred.principal,
        ).reason_code == "succeeded_draft"
    finally:
        rt.close()

    # Restore backup taken before draft/job existed -> marker survives, revision missing -> skill_review_result_lost!
    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, os_) as (mroot, mlease):
        pol = PolicyStore.open(mroot, mlease, os_, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(mroot, mlease, os_, bkp_before, pol, clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
        finally:
            pol.close()

    rt_after = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        svc_after = _build_skill_review_service(rt_after, clock, rcpt=rcpt, fp=fp)
        lost = svc_after.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_id, session_ref=sref, principal=cred.principal,
        )
        assert lost.admitted is False and lost.reason_code == "skill_review_result_lost" and lost.job_id == job_id
        bridge_after = _build_bridge_with_review(rt_after, clock, rcpt=rcpt, fp=fp)
        prep_lost = _dispatch(
            bridge_after, rt_after, cred, "prepare_task",
            {
                "workspace_id": ws.repo_id,
                "checkout_id": ws.checkout_id,
                "task_id": task_id,
                "description": "draft lost check",
                "idempotency_key": "sp4-draft-lost-prep",
            },
            scope=Scope(ws.repo_id, ws.checkout_id),
        )
        assert prep_lost["ok"] is True and "skill_review_result_lost" in prep_lost["data"]["degraded_codes"]
    finally:
        rt_after.close()


def test_f1_quota_refusal_never_commits_job_or_burns_w1_or_corrupts_mcp_replay(trusted_tmp: Path) -> None:
    """Finding #1: reserve quota pre-commit; quota/lock refusal never commits Job, burns W1, or taints MCP replay."""
    from superbrain.application.jobs import JobService
    from superbrain.storage.idempotency import StagedKernelStore

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-f1-quota"
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    fp = _make_live_fingerprint(rcpt)
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-f1")
    try:
        cred, ws, sref_a, task_a, seg_a, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-f1-chk", raw_sid="RAW-F1-A", rcpt=rcpt, cap=1
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sref_a,
            task_id=task_a, segment_id=seg_a, stream="s-f1-a", seq=1, payload={"tool": "Edit", "signal": "error_fixed"},
        )
        # Seed second task B on same repo
        sessions = SessionStore(rt.store, rt.policy)
        sess_b = sessions.bind_session(
            principal_id=cred.principal.principal_id, repo_id=ws.repo_id,
            checkout_id=ws.checkout_id, harness_id="claude-code", raw_session_id="RAW-F1-B", now=clock.now(),
        )
        task_b = f"task-{new_id()}"
        sessions.ensure_task_handoff(
            task_id=task_b, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            session_ref=sess_b.session_ref, now=clock.now(),
        )
        seg_b = sessions.open_or_switch_segment(
            session_ref=sess_b.session_ref, checkout_id=ws.checkout_id,
            profile=rcpt.fingerprint.recipient_profile, now=clock.now(),
        )
        clock.advance(dt.timedelta(seconds=2))
        sessions.record_session_event(
            session_ref=sess_b.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_b, producer_stream="s-f1-end-b",
            event=CaptureEventRecord(
                event_id=f"evt-end-b-{new_id()}", producer_stream="s-f1-end-b", sequence=99,
                harness_id="claude-code", kind="session_end",
                recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                payload={"done": True}, session_ref=sess_b.session_ref,
                source_metadata={"host_version": rcpt.fingerprint.host_version},
            ),
            now=clock.now(),
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sess_b.session_ref,
            task_id=task_b, segment_id=seg_b.segment_id, stream="s-f1-b", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )

        # Simulate concurrent race on task_a MCP: preflight sees remaining=1, then another task consumes last unit
        bridge = _build_bridge_with_review(rt, clock, rcpt=rcpt, fp=fp)
        scope = Scope(ws.repo_id, ws.checkout_id)
        orig_reserve = rt.policy.reserve_skill_review_invocation
        race_fired = [False]

        def _raced_reserve(**kwargs: Any) -> Any:
            if not race_fired[0] and kwargs.get("task_id") == task_a:
                race_fired[0] = True
                orig_reserve(
                    invocation_id=new_id(), job_id=new_id(), attempt=1, task_id=task_b,
                    owner_id=cred.principal.owner_id, repo_id=ws.repo_id,
                    utc_day=kwargs["utc_day"], writer_epoch=kwargs["writer_epoch"], now=clock.now(),
                )
            return orig_reserve(**kwargs)

        rt.policy.reserve_skill_review_invocation = _raced_reserve  # type: ignore[method-assign]
        try:
            mcp_fail = _dispatch(
                bridge, rt, cred, "request_improvement",
                {
                    "workspace_id": ws.repo_id, "task_id": task_a,
                    "job_kind": "skill_review", "idempotency_key": "f1-mcp-race-idem-0001",
                },
                scope=scope,
            )
            assert race_fired[0] is True
            assert mcp_fail["ok"] is False
            assert mcp_fail["error"]["code"] == ErrorCode.CAPABILITY_UNAVAILABLE.value
        finally:
            rt.policy.reserve_skill_review_invocation = orig_reserve  # type: ignore[method-assign]

        # Zero Jobs committed, W1 slot untouched, zero idempotency row for f1-mcp-race-idem-0001!
        assert (
            rt.store._db.execute("SELECT COUNT(*) FROM skill_review_windows WHERE task_id = ?", (task_a,)).fetchone()[0]
            == 0
        )
        assert (
            rt.store._db.execute("SELECT COUNT(*) FROM skill_review_slots WHERE task_id = ?", (task_a,)).fetchone()[0]
            == 0
        )
        assert rt.store._db.execute("SELECT COUNT(*) FROM p_jobs_state WHERE kind = 'skill_review'").fetchone()[0] == 0

        # Also verify direct _admit_review quota race burns 0 W1 slots and succeeds next UTC day
        svc_b = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        orig_res_b = rt.policy.reserve_skill_review_invocation
        race_b_fired = [False]

        def _raced_b(**kwargs: Any) -> Any:
            if not race_b_fired[0] and kwargs.get("task_id") == task_b:
                race_b_fired[0] = True
                rt.policy.set_skill_review_quota_config(
                    owner_id=cred.principal.owner_id, repo_id=ws.repo_id, enabled=True, max_reviews_per_day=1
                )
            return orig_res_b(**kwargs)

        rt.policy.set_skill_review_quota_config(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, enabled=True, max_reviews_per_day=2
        )
        rt.policy.reserve_skill_review_invocation = _raced_b  # type: ignore[method-assign]
        try:
            fb_b = svc_b.trigger_post_session_review(
                owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                task_id=task_b, session_ref=sess_b.session_ref, principal=cred.principal,
            )
            assert race_b_fired[0] is True
            assert fb_b.admitted is False and fb_b.status == "pending_fallback"
            assert fb_b.reason_code == "quota_exhausted"
            assert (
                rt.store._db.execute(
                    "SELECT COUNT(*) FROM skill_review_windows WHERE task_id = ?", (task_b,)
                ).fetchone()[0]
                == 0
            )
        finally:
            rt.policy.reserve_skill_review_invocation = orig_res_b  # type: ignore[method-assign]

        # Increase quota and retry task_a with the SAME idempotency_key -> succeeds cleanly with queued W1!
        rt.policy.set_skill_review_quota_config(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, enabled=True, max_reviews_per_day=5
        )
        mcp_ok = _dispatch(
            bridge, rt, cred, "request_improvement",
            {
                "workspace_id": ws.repo_id, "task_id": task_a,
                "job_kind": "skill_review", "idempotency_key": "f1-mcp-race-idem-0001",
            },
            scope=scope,
        )
        assert mcp_ok["ok"] is True
        ok_data = mcp_ok["data"]
        assert isinstance(ok_data, dict) and ok_data["state"] == "queued"
        job_a = str(ok_data["job_id"])
        assert (
            rt.store._db.execute("SELECT COUNT(*) FROM skill_review_windows WHERE task_id = ?", (task_a,)).fetchone()[0]
            == 1
        )
        # Task B W1 was NEVER burned -> still admits cleanly as W1!
        ok_b = svc_b.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_b, session_ref=sess_b.session_ref, principal=cred.principal,
        )
        assert ok_b.admitted is True and ok_b.window_no == 1 and ok_b.job_id is not None
        svc_b.finish_discarded(job_id=ok_b.job_id, reason="test_cleanup", invocation_spawned=True)

        # Concurrent active-W1 digest difference in MCP _apply must reuse active W1 & release extra reservation
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sref_a,
            task_id=task_a, segment_id=seg_a, stream="s-f1-a", seq=2, payload={"tool": "Read"},
        )
        # Force prepare_mcp_request_improvement's preflight to fall through to _apply against active slot
        orig_preflight = svc._preflight_review

        def _bypass_active_preflight(**kwargs: Any) -> Any:
            early, prepped = orig_preflight(**kwargs)
            if early is not None and early.status == "reused_active":
                exp = svc._review_store.list_eligible_exposed_events(
                    task_id=task_a, session_ref=sref_a, now=clock.now()
                )
                from superbrain.domain.improvement.review_input import compute_review_window_digest

                wd = compute_review_window_digest(
                    task_id=task_a, session_ref=sref_a, source_refs=tuple(x.source_ref for x in exp)
                )
                b_info = svc._review_store.resolve_task_session_binding(task_id=task_a)
                assert b_info is not None
                return None, (b_info, 1, exp, wd)
            return early, prepped

        svc._preflight_review = _bypass_active_preflight
        try:
            from superbrain.application.handoff_service import HandoffKernelDomain
            from superbrain.storage.handoffs import HandoffStore
            from superbrain.storage.send_attempts import KernelSendAttemptStore

            br_race = KernelBridge(
                store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch,
                domain=HandoffKernelDomain(
                    handoffs=HandoffStore(rt.store, rt.policy),
                    policy=rt.policy, clock=clock,
                    send_attempts=KernelSendAttemptStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch),
                    skill_review=svc,
                ),
            )
            raced_reuse = _dispatch(
                br_race, rt, cred, "request_improvement",
                {
                    "workspace_id": ws.repo_id, "task_id": task_a,
                    "job_kind": "skill_review", "idempotency_key": "f1-mcp-active-diff-0001",
                },
                scope=scope,
            )
            assert raced_reuse["ok"] is True and raced_reuse["data"]["job_id"] == job_a
        finally:
            svc._preflight_review = orig_preflight
        # Unused reservation from raced _apply must NOT remain counted!
        assert rt.policy.read_skill_review_quota_status(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, utc_day="2026-12-07"
        ).used_today == 3  # 1 (task_b dummy) + 1 (task_a W1) + 1 (task_b W1)

        # Retry attempt >= 2 when quota exhausted must NOT strand ProviderInvocation in brain.db!
        ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
        jsvc = JobService(ks, ks, rt.policy, clock, writer_epoch=rt.lease.epoch, accounting=rt.policy)
        lease1 = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
        assert lease1 is not None and lease1.job_id == job_a
        jsvc.start(lease1)
        from superbrain.core.kernel import JobErrorCode, JobOutcome

        jsvc.complete(
            lease1, JobOutcome(succeeded=False, retryable=True, error_code=JobErrorCode.HANDLER_UNAVAILABLE)
        )
        clock.advance(dt.timedelta(minutes=5))
        lease2 = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
        assert lease2 is not None and lease2.attempt == 2
        jsvc.start(lease2)
        rt.policy.set_skill_review_quota_config(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, enabled=True, max_reviews_per_day=3
        )
        with pytest.raises(BrainError) as exc_att2:
            svc.reserve_provider_invocation(lease2, max_amount="0.2")
        assert exc_att2.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        assert rt.store._db.execute(
            "SELECT COUNT(*) FROM p_provider_invocations_state WHERE job_id = ? AND attempt = 2", (job_a,)
        ).fetchone()[0] == 0
    finally:
        rt.close()


def test_f2_policy_accounting_monotonic_and_restore_collision_carry_forward(trusted_tmp: Path) -> None:
    """Finding #2: outcome_unknown paid settle stays counted, reserve validates scope/epoch, restore merges rows."""
    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-f2-policy"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-f2")
    try:
        store_id = rt.policy.store_id
        rt.policy.set_skill_review_quota_config(
            owner_id="dan", repo_id="repo-1", enabled=True, max_reviews_per_day=10
        )
        j1 = new_id()
        inv1 = new_id()
        rt.policy.reserve_skill_review_invocation(
            invocation_id=inv1, job_id=j1, attempt=1, task_id="task-1",
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-07", writer_epoch=2, now=clock.now(),
        )
        # Mismatched scope on (job_id, attempt) must fail IDEMPOTENCY_CONFLICT
        with pytest.raises(BrainError) as exc_scope:
            rt.policy.reserve_skill_review_invocation(
                invocation_id=new_id(), job_id=j1, attempt=1, task_id="task-OTHER",
                owner_id="owner-OTHER", repo_id="repo-OTHER", utc_day="2026-12-08",
                writer_epoch=2, now=clock.now(),
            )
        assert exc_scope.value.code is ErrorCode.IDEMPOTENCY_CONFLICT
        # Stale writer_epoch on same scope must fail REVISION_CONFLICT
        with pytest.raises(BrainError) as exc_ep:
            rt.policy.reserve_skill_review_invocation(
                invocation_id=new_id(), job_id=j1, attempt=1, task_id="task-1",
                owner_id="dan", repo_id="repo-1", utc_day="2026-12-07", writer_epoch=1, now=clock.now(),
            )
        assert exc_ep.value.code is ErrorCode.REVISION_CONFLICT

        # Recover inv1 -> outcome_unknown(counted=1, spawned=0), settle with counted=False, cost="0.05" -> counted!
        assert rt.policy.recover_stale_skill_review_invocations(3, clock.now()) == 1
        settled = rt.policy.settle_skill_review_invocation(
            invocation_id=inv1, spawned=False, counted=False, cost_usd="0.05", now=clock.now(),
        )
        assert settled.state == "settled" and settled.cost_usd == "0.05" and settled.counted is True

        # Backup colliding reserved (job_c, attempt=1) with different invocation_id vs live reserved + live J2!
        j_col = new_id()
        j_extra = new_id()
        rt.policy.reserve_skill_review_invocation(
            invocation_id=new_id(), job_id=j_col, attempt=1, task_id="task-col",
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-07", writer_epoch=1, now=clock.now(),
        )
        bkp_pol = create_policy_backup(rt.policy, os_, clock.now())

        # Replace live policy row for (j_col, 1) with a DIFFERENT invocation_id + add live j_extra settled row
        rt.policy._db.execute("DELETE FROM skill_review_invocations WHERE job_id = ?", (j_col,))
        rt.policy.reserve_skill_review_invocation(
            invocation_id=new_id(), job_id=j_col, attempt=1, task_id="task-col",
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-07", writer_epoch=2, now=clock.now(),
        )
        inv_ex = new_id()
        rt.policy.reserve_skill_review_invocation(
            invocation_id=inv_ex, job_id=j_extra, attempt=1, task_id="task-ex",
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-07", writer_epoch=2, now=clock.now(),
        )
        rt.policy.settle_skill_review_invocation(
            invocation_id=inv_ex, spawned=True, counted=True, cost_usd="0.11", now=clock.now(),
        )
    finally:
        rt.close()

    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, os_) as (root, lease):
        restore_policy(
            root, lease, os_, bkp_pol, store_id=store_id, now=clock.now(),
            migrations=KERNEL_POLICY_MIGRATIONS,
        )
    rt2 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        rows = rt2.policy._db.execute(
            "SELECT job_id, state, counted, cost_usd FROM skill_review_invocations ORDER BY job_id"
        ).fetchall()
        by_job = {str(r[0]): (str(r[1]), int(str(r[2])), str(r[3])) for r in rows}
        assert j1 in by_job and j_col in by_job and j_extra in by_job
        assert by_job[j_extra] == ("settled", 1, "0.11")
        assert by_job[j_col][0] == "outcome_unknown" and by_job[j_col][1] == 1
        lck = rt2.policy._db.execute(
            "SELECT lock_state, restore_epoch FROM skill_review_accounting_locks "
            "WHERE owner_id = 'dan' AND repo_id = 'repo-1' AND utc_day = '2026-12-07'"
        ).fetchone()
        assert lck is not None and lck[0] == "locked" and int(str(lck[1])) >= 1
    finally:
        rt2.close()

    # Second restore must preserve carried-forward counts & lock state
    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, os_) as (root2, lease2):
        restore_policy(
            root2, lease2, os_, bkp_pol, store_id=store_id, now=clock.now(),
            migrations=KERNEL_POLICY_MIGRATIONS,
        )
    rt3 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        rows3 = rt3.policy._db.execute(
            "SELECT job_id, state, counted, cost_usd FROM skill_review_invocations"
        ).fetchall()
        by_job3 = {str(r[0]): (str(r[1]), int(str(r[2])), str(r[3])) for r in rows3}
        assert by_job3[j_extra] == ("settled", 1, "0.11")
        lck3 = rt3.policy._db.execute(
            "SELECT lock_state FROM skill_review_accounting_locks "
            "WHERE owner_id = 'dan' AND repo_id = 'repo-1' AND utc_day = '2026-12-07'"
        ).fetchone()
        assert lck3 is not None and lck3[0] == "locked"
    finally:
        rt3.close()


def test_f3_auto_scan_w2_after_discard_and_no_starvation_past_16_tasks(trusted_tmp: Path) -> None:
    """Finding #3: daemon auto-scan admits W2 after W1 discarded and never starves past 16 ineligible tasks."""
    from superbrain.composition._daemon_handoff_factory import run_daemon_review_scan

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-f3-scan"
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    fp = _make_live_fingerprint(rcpt)
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-f3")
    try:
        cred, ws, sref_w2, task_w2, seg_w2, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-f3-chk", raw_sid="RAW-F3-W2", rcpt=rcpt
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sref_w2,
            task_id=task_w2, segment_id=seg_w2, stream="s-f3-w2", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        w1 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_w2, session_ref=sref_w2, principal=cred.principal,
        )
        assert w1.admitted and w1.job_id is not None
        svc.finish_discarded(job_id=w1.job_id, reason="no_pattern", invocation_spawned=True)

        # Add 70 SQL-surviving unsignaled tasks (>64 page size!) before exposed W2
        sessions = SessionStore(rt.store, rt.policy)
        for idx in range(70):
            clock.advance(dt.timedelta(seconds=1))
            t_old = f"task-empty-{idx:02d}-{new_id()[:6]}"
            s_old = sessions.bind_session(
                principal_id=cred.principal.principal_id, repo_id=ws.repo_id,
                checkout_id=ws.checkout_id, harness_id="claude-code",
                raw_session_id=f"RAW-EMPTY-{idx}", now=clock.now(),
            )
            sessions.ensure_task_handoff(
                task_id=t_old, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                session_ref=s_old.session_ref, now=clock.now(),
            )
            seg_old = sessions.open_or_switch_segment(
                session_ref=s_old.session_ref, checkout_id=ws.checkout_id,
                profile=rcpt.fingerprint.recipient_profile, now=clock.now(),
            )
            sessions.record_session_event(
                session_ref=s_old.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                task_id=t_old, producer_stream=f"st-empty-{idx}",
                event=CaptureEventRecord(
                    event_id=f"evt-empty-{idx}-{new_id()[:6]}", producer_stream=f"st-empty-{idx}",
                    sequence=1, harness_id="claude-code", kind="session_end",
                    recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                    payload={"end": True}, session_ref=s_old.session_ref,
                    source_metadata={"host_version": rcpt.fingerprint.host_version},
                ),
                now=clock.now(),
            )
            _record_exposed_event(
                rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                principal_id=cred.principal.principal_id, session_ref=s_old.session_ref,
                task_id=t_old, segment_id=seg_old.segment_id, stream=f"sm-empty-{idx}", seq=1,
                payload={"tool": "Read", "step": idx},
            )

        # Now add an exposed error_fixed event on task_w2 + 1 newly eligible task_new AFTER the 20 empty tasks
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sref_w2,
            task_id=task_w2, segment_id=seg_w2, stream="s-f3-w2", seq=2,
            payload={"signal": "error_fixed", "error_fixed": True},
        )
        admitted_cnt = run_daemon_review_scan(rt=rt, clock=clock, profile_resolver=lambda _r: (rcpt, fp))
        assert admitted_cnt >= 1
        w2_rows = rt.store._db.execute(
            "SELECT window_no, status FROM skill_review_windows WHERE task_id = ? ORDER BY window_no", (task_w2,)
        ).fetchall()
        assert [(int(r[0]), str(r[1])) for r in w2_rows] == [(1, "discarded"), (2, "queued")]
    finally:
        rt.close()


def test_f4_finish_window_lease_epoch_fence_and_in_tx_marker_guard(trusted_tmp: Path) -> None:
    """Finding #4: finish rejects stale epoch/lease, guards markers inside tx, and settles ProviderInvocation parity."""
    from superbrain.application.jobs import JobService
    from superbrain.core.kernel import JobLease
    from superbrain.storage.idempotency import StagedKernelStore

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-f4-fence"
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    fp = _make_live_fingerprint(rcpt)
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-f4")
    try:
        cred, ws, sref, task_id, seg_id, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-f4-chk", raw_sid="RAW-F4", rcpt=rcpt
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sref,
            task_id=task_id, segment_id=seg_id, stream="s-f4", seq=1, payload={"tool": "Edit", "signal": "error_fixed"},
        )
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        adm = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_id, session_ref=sref, principal=cred.principal,
        )
        assert adm.admitted and adm.job_id is not None
        job_id = adm.job_id

        ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
        jsvc = JobService(ks, ks, rt.policy, clock, writer_epoch=rt.lease.epoch, accounting=rt.policy)
        lease = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
        assert lease is not None
        jsvc.start(lease)
        svc.reserve_provider_invocation(lease, max_amount="0.5")

        # Stale/mismatched lease MUST fail REVISION_CONFLICT without marking job terminal or writing markers!
        bad_lease = JobLease(job_id=job_id, attempt=1, writer_epoch=rt.lease.epoch, lease_id=new_id())
        with pytest.raises(BrainError) as exc_lease:
            svc.finish_no_candidate(job_id=job_id, lease=bad_lease, cost_usd="0.12")
        assert exc_lease.value.code is ErrorCode.REVISION_CONFLICT

        # Concurrent marker inserted directly before finish_no_candidate -> must NOT overwrite history_unknown!
        rt.store._db.execute(
            "INSERT INTO skill_review_markers "
            "(task_id, owner_id, repo_id, checkout_id, session_ref, principal_id, marker_kind, "
            "restore_epoch, recorded_at) VALUES (?, ?, ?, ?, ?, ?, 'history_unknown', 1, ?)",
            (
                task_id, cred.principal.owner_id, ws.repo_id, ws.checkout_id,
                sref, cred.principal.principal_id, "2026-12-07T10:00:00.000000Z",
            ),
        )
        rt.store._db.commit()
        # Even if tx_finish_review_window is invoked directly (bypassing outer precheck), marker must NOT be overwritten
        ks.transact(
            lambda tx: svc._review_store.tx_finish_review_window(
                tx, job_id=job_id, window_status="succeeded_no_candidate",
                job_state=JobState.SUCCEEDED, terminal_reason=None, now=clock.now(),
                expected_lease=lease,
            )
        )
        m_row = rt.store._db.execute(
            "SELECT marker_kind FROM skill_review_markers WHERE task_id = ?", (task_id,)
        ).fetchone()
        assert m_row is not None and m_row[0] == "history_unknown"
        w_row = rt.store._db.execute(
            "SELECT status, terminal_reason FROM skill_review_windows WHERE job_id = ?", (job_id,)
        ).fetchone()
        assert w_row == ("cancelled", "marker_superseded")
    finally:
        rt.close()

    # ProviderInvocation settlement parity check on valid finish_no_candidate
    rt_p = open_kernel_job_runtime(trusted_tmp / "sp4-f4-parity", os_, role="sp4-f4p")
    try:
        cred_p, ws_p, sref_p, task_p, seg_p, rcpt_p = _seed_review_workspace(
            rt_p, clock, trusted_tmp / "sp4-f4p-chk", raw_sid="RAW-F4P", rcpt=rcpt
        )
        _record_exposed_event(
            rt_p, clock, repo_id=ws_p.repo_id, checkout_id=ws_p.checkout_id,
            principal_id=cred_p.principal.principal_id, session_ref=sref_p,
            task_id=task_p, segment_id=seg_p, stream="s-f4p", seq=1, payload={"tool": "Edit", "signal": "error_fixed"},
        )
        svc_p = _build_skill_review_service(rt_p, clock, rcpt=rcpt_p, fp=fp)
        adm_p = svc_p.trigger_post_session_review(
            owner_id=cred_p.principal.owner_id, repo_id=ws_p.repo_id, checkout_id=ws_p.checkout_id,
            task_id=task_p, session_ref=sref_p, principal=cred_p.principal,
        )
        assert adm_p.admitted and adm_p.job_id is not None
        ks_p = StagedKernelStore(rt_p.store, rt_p.policy, writer_epoch=rt_p.lease.epoch)
        jsvc_p = JobService(ks_p, ks_p, rt_p.policy, clock, writer_epoch=rt_p.lease.epoch, accounting=rt_p.policy)
        lease_p = jsvc_p.lease_next_for_kinds(rt_p.lease.epoch, clock.now(), ("skill_review",))
        assert lease_p is not None
        jsvc_p.start(lease_p)
        svc_p.reserve_provider_invocation(lease_p, max_amount="0.5")
        svc_p.finish_no_candidate(job_id=adm_p.job_id, lease=lease_p, cost_usd="0.12")
        j_done = jsvc_p.get_job(adm_p.job_id, cred_p.principal, selected_scope=Scope(ws_p.repo_id, ws_p.checkout_id))
        assert j_done.accounting_status == "settled"
    finally:
        rt_p.close()


def test_f5_acl_revoked_and_cross_owner_refused_on_all_entrypoints(trusted_tmp: Path) -> None:
    """Finding #5: direct service entrypoints & auto-scan enforce principal ownership, revocation & repo grant."""
    from superbrain.composition._daemon_handoff_factory import run_daemon_review_scan
    from superbrain.core.kernel import Principal

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-f5-acl"
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    fp = _make_live_fingerprint(rcpt)
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-f5")
    try:
        cred_a, ws_a, sref_a, task_a, seg_a, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-f5-chk-a", alias="repo-a", raw_sid="RAW-F5-A", rcpt=rcpt
        )
        _record_exposed_event(
            rt, clock, repo_id=ws_a.repo_id, checkout_id=ws_a.checkout_id,
            principal_id=cred_a.principal.principal_id, session_ref=sref_a,
            task_id=task_a, segment_id=seg_a, stream="s-f5-a", seq=1, payload={"tool": "Edit", "signal": "error_fixed"},
        )
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)

        # Cross-owner Principal rejected before slot/marker work
        foreign_p = Principal(
            principal_id=cred_a.principal.principal_id,
            owner_id="intruder",
            harness_id="claude-code",
            machine_id="mach-1",
        )
        for call_fn in (svc.admit_manual_review, svc.trigger_post_session_review):
            with pytest.raises(BrainError) as exc_f:
                call_fn(
                    owner_id=cred_a.principal.owner_id, repo_id=ws_a.repo_id,
                    checkout_id=ws_a.checkout_id, task_id=task_a,
                    session_ref=sref_a, principal=foreign_p,
                )
            assert exc_f.value.code is ErrorCode.NOT_FOUND

        # Revoked credential rejected by both direct service entrypoints AND skipped cleanly by daemon auto-scan
        from tests.support.kernel_auth import make_bootstrap_auth

        rev_proof = make_bootstrap_auth(
            store_id=rt.policy.store_id,
            owner_id=cred_a.principal.owner_id,
            action="credential_revoke",
            subject_id=cred_a.credential_id,
            trust_generation=rt.policy.trust_generation(),
            expires_at=clock.now() + dt.timedelta(hours=1),
        )
        rt.policy.record_authorized_revocation(cred_a.credential_id, rev_proof)
        for call_fn in (svc.admit_manual_review, svc.trigger_post_session_review):
            with pytest.raises(BrainError) as exc_r:
                call_fn(
                    owner_id=cred_a.principal.owner_id, repo_id=ws_a.repo_id,
                    checkout_id=ws_a.checkout_id, task_id=task_a,
                    session_ref=sref_a, principal=cred_a.principal,
                )
            assert exc_r.value.code is ErrorCode.NOT_FOUND

        assert run_daemon_review_scan(rt=rt, clock=clock, profile_resolver=lambda _r: (rcpt, fp)) == 0
        assert (
            rt.store._db.execute("SELECT COUNT(*) FROM skill_review_windows WHERE task_id = ?", (task_a,)).fetchone()[0]
            == 0
        )
    finally:
        rt.close()


def test_f6_v13_to_v14_migration_preserves_restore_epoch(trusted_tmp: Path) -> None:
    """Finding #6: upgrading v13 -> v14 seeds skill_review_task_epochs from real restore_epoch.json."""
    from superbrain.composition.kernel_projections import kernel_store_extensions
    from superbrain.storage._restore_epoch import write_restore_epoch

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-f6-v13"
    handlers, kinds = kernel_store_extensions()
    rt_v13 = open_runtime(
        root_path, os_, handlers=handlers, kinds=kinds,
        store_migrations=KERNEL_STORE_MIGRATIONS[:13], policy_migrations=KERNEL_POLICY_MIGRATIONS[:10],
    )
    try:
        store_id = rt_v13.store.store_id
        cred, ws, sref, task_v13, _, _ = _seed_review_workspace(
            rt_v13, clock, trusted_tmp / "sp4-f6-chk", raw_sid="RAW-F6", with_quota=False
        )
        _ = cred, ws, sref
    finally:
        rt_v13.close()

    # Stamp store/restore_epoch.json = 2 (no meta.restore_epoch SQLite key exists)
    dr = DataRoot.at(root_path)
    write_restore_epoch(dr.store_dir, 2, os_)
    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, os_) as (root, lease):
        mig_p = migrate_database(
            root, lease, os_, target="policy", migrations=KERNEL_POLICY_MIGRATIONS, now=clock.now()
        )
        mig_s = migrate_database(
            root, lease, os_, target="store", migrations=KERNEL_STORE_MIGRATIONS, now=clock.now()
        )
        assert mig_p.to_version == 13 and mig_s.to_version == 16

    rt_v14 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        ep_row = rt_v14.store._db.execute(
            "SELECT born_restore_epoch FROM skill_review_task_epochs WHERE task_id = ?", (task_v13,)
        ).fetchone()
        assert ep_row is not None and int(str(ep_row[0])) == 2
    finally:
        rt_v14.close()


def test_f7_multi_segment_exposure_selects_target_profile(trusted_tmp: Path) -> None:
    """Finding #7: event exposed in multiple segments picks the segment matching target recipient profile."""
    from superbrain.ports.continuity import RecipientProfile

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-f7-multiseg"
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    fp = _make_live_fingerprint(rcpt)
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-f7")
    try:
        cred, ws, sref, task_id, seg_match, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-f7-chk", raw_sid="RAW-F7", rcpt=rcpt
        )
        other_profile = RecipientProfile(
            harness_id="codex-cli",
            provider_endpoint_digest=digest_bytes(b"https://other.invalid"),
            model_config_digest=digest_bytes(b"other-model"),
            account_digest=digest_bytes(b"other-acct"),
        )
        sessions = SessionStore(rt.store, rt.policy)
        seg_other = sessions.open_or_switch_segment(
            session_ref=sref, checkout_id=ws.checkout_id, profile=other_profile, now=clock.now(),
        )
        # Expose ev1 to BOTH seg_match (segment_index=1) AND seg_other (higher segment_index=2)
        ev1 = _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sref,
            task_id=task_id, segment_id=seg_match, stream="s-f7", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        sessions.record_capture_exposure(
            event_id=ev1, item_ref=ev1,
            item_digest=digest_bytes(
                json.dumps({"tool": "Edit", "signal": "error_fixed"}, sort_keys=True).encode("utf-8")
            ),
            segment_id=seg_other.segment_id,
            exposure_evidence=ExposureEvidence.SENT_TO_RECIPIENT,
            completed_model_call_id="mcall-verified-other",
            recorded_at=clock.now(),
        )
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        res = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_id, session_ref=sref, principal=cred.principal,
        )
        assert res.admitted is True and res.job_id is not None
    finally:
        rt.close()


def test_c2_f1_midnight_rollover_released_disabled_and_outcome_unknown_reserve(trusted_tmp: Path) -> None:
    """Stage-2 #1: midnight rollover at D2 cap, post-enqueue disabled quota, released row, & outcome_unknown refuse."""
    from superbrain.application import _skill_review_lifecycle as slife
    from superbrain.application.jobs import JobService
    from superbrain.storage.idempotency import StagedKernelStore

    clock = FakeClock(dt.datetime(2026, 12, 7, 23, 59, 50, tzinfo=dt.UTC))
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2-f1"
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    fp = _make_live_fingerprint(rcpt)
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2-f1")
    try:
        cred, ws, sref1, task1, seg1, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-c2-f1-chk", raw_sid="RAW-C2F1-1", cap=1, rcpt=rcpt
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sref1,
            task_id=task1, segment_id=seg1, stream="s-c2f1-1", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        adm1 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task1, session_ref=sref1, principal=cred.principal,
        )
        assert adm1.admitted and adm1.job_id is not None

        # Cross UTC midnight to 2026-12-08 and spend Day 2's single cap unit on task2
        clock.set(dt.datetime(2026, 12, 8, 0, 0, 5, tzinfo=dt.UTC))
        sessions = SessionStore(rt.store, rt.policy)
        s2 = sessions.bind_session(
            principal_id=cred.principal.principal_id, repo_id=ws.repo_id,
            checkout_id=ws.checkout_id, harness_id="claude-code", raw_session_id="RAW-C2F1-2", now=clock.now(),
        )
        task2 = f"task-c2f1-2-{new_id()[:6]}"
        sessions.ensure_task_handoff(
            task_id=task2, repo_id=ws.repo_id, checkout_id=ws.checkout_id, session_ref=s2.session_ref, now=clock.now()
        )
        seg2 = sessions.open_or_switch_segment(
            session_ref=s2.session_ref, checkout_id=ws.checkout_id,
            profile=rcpt.fingerprint.recipient_profile, now=clock.now(),
        )
        sessions.record_session_event(
            session_ref=s2.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task2, producer_stream="s-c2f1-e2",
            event=CaptureEventRecord(
                event_id="evt-c2f1-e2", producer_stream="s-c2f1-e2", sequence=1, harness_id="claude-code",
                kind="session_end", recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                payload={"ok": True}, session_ref=s2.session_ref,
                source_metadata={"host_version": rcpt.fingerprint.host_version},
            ),
            now=clock.now(),
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=s2.session_ref,
            task_id=task2, segment_id=seg2.segment_id, stream="s-c2f1-2", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        adm2 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task2, session_ref=s2.session_ref, principal=cred.principal,
        )
        assert adm2.admitted and adm2.job_id is not None

        ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
        jsvc = JobService(ks, ks, rt.policy, clock, writer_epoch=rt.lease.epoch, accounting=rt.policy)
        l1 = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
        assert l1 is not None and l1.job_id == adm1.job_id
        jsvc.start(l1)
        with pytest.raises(BrainError) as exc_roll:
            svc.reserve_provider_invocation(l1, max_amount="0.5")
        assert exc_roll.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        assert rt.store._db.execute(
            "SELECT COUNT(*) FROM p_provider_invocations_state WHERE job_id = ?", (adm1.job_id,)
        ).fetchone()[0] == 0

        # Disable quota after adm2 was queued on Day 2 -> reserve_provider_invocation MUST fail closed
        rt.policy.set_skill_review_quota_config(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, enabled=False, max_reviews_per_day=1
        )
        l2 = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
        assert l2 is not None and l2.job_id == adm2.job_id
        jsvc.start(l2)
        with pytest.raises(BrainError) as exc_dis:
            svc.reserve_provider_invocation(l2, max_amount="0.5")
        assert exc_dis.value.code is ErrorCode.CAPABILITY_UNAVAILABLE

        # Released row & restored outcome_unknown row must NEVER authorize reserve_skill_review_invocation
        rt.policy.set_skill_review_quota_config(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, enabled=True, max_reviews_per_day=10
        )
        j_rel = new_id()
        inv_rel = slife.reserve_quota_for_window(
            rt.policy, job_id=j_rel, attempt=1, task_id="task-rel",
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, writer_epoch=rt.lease.epoch, now=clock.now(),
        )
        slife.release_unused_quota_reservation(rt.policy, invocation_id=inv_rel, now=clock.now())
        with pytest.raises(BrainError) as exc_rel:
            rt.policy.reserve_skill_review_invocation(
                invocation_id=new_id(), job_id=j_rel, attempt=1, task_id="task-rel",
                owner_id=cred.principal.owner_id, repo_id=ws.repo_id,
                utc_day="2026-12-08", writer_epoch=rt.lease.epoch, now=clock.now(),
            )
        assert exc_rel.value.code is ErrorCode.CAPABILITY_UNAVAILABLE

        j_unk = new_id()
        inv_unk = slife.reserve_quota_for_window(
            rt.policy, job_id=j_unk, attempt=1, task_id="task-unk",
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, writer_epoch=1, now=clock.now(),
        )
        assert rt.policy.recover_stale_skill_review_invocations(2, clock.now()) >= 1
        _ = inv_unk
        with pytest.raises(BrainError) as exc_unk:
            rt.policy.reserve_skill_review_invocation(
                invocation_id=new_id(), job_id=j_unk, attempt=1, task_id="task-unk",
                owner_id=cred.principal.owner_id, repo_id=ws.repo_id,
                utc_day="2026-12-08", writer_epoch=2, now=clock.now(),
            )
        assert exc_unk.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
    finally:
        rt.close()


def test_c2_f2_store_restore_unverified_missing_task_and_succeeded_over_history_unknown(
    trusted_tmp: Path,
) -> None:
    """Stage-2 #2: unverified snapshot tasks -> history_unknown; succeeded_* > history_unknown both ways."""
    import shutil

    from superbrain.storage.idempotency import StagedKernelStore
    from superbrain.storage.skills import SkillStore

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    fp = _make_live_fingerprint(rcpt)

    def _seed_ended_task(
        rt_x: Runtime,
        *,
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        principal_id: str,
        prefix: str,
    ) -> tuple[str, str]:
        sessions_x = SessionStore(rt_x.store, rt_x.policy)
        sx = sessions_x.bind_session(
            principal_id=principal_id, repo_id=repo_id, checkout_id=checkout_id,
            harness_id="claude-code", raw_session_id=f"RAW-{prefix}", now=clock.now(),
        )
        tx = f"task-{prefix}-{new_id()[:6]}"
        sessions_x.ensure_task_handoff(
            task_id=tx, repo_id=repo_id, checkout_id=checkout_id, session_ref=sx.session_ref, now=clock.now(),
        )
        segx = sessions_x.open_or_switch_segment(
            session_ref=sx.session_ref, checkout_id=checkout_id,
            profile=rcpt.fingerprint.recipient_profile, now=clock.now(),
        )
        sessions_x.record_session_event(
            session_ref=sx.session_ref, repo_id=repo_id, checkout_id=checkout_id,
            task_id=tx, producer_stream=f"se-{prefix}",
            event=CaptureEventRecord(
                event_id=f"evt-e-{prefix}-{new_id()[:6]}", producer_stream=f"se-{prefix}", sequence=1,
                harness_id="claude-code", kind="session_end",
                recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                payload={"ok": True}, session_ref=sx.session_ref,
                source_metadata={"host_version": rcpt.fingerprint.host_version},
            ),
            now=clock.now(),
        )
        _record_exposed_event(
            rt_x, clock, repo_id=repo_id, checkout_id=checkout_id, principal_id=principal_id,
            session_ref=sx.session_ref, task_id=tx, segment_id=segx.segment_id,
            stream=f"sm-{prefix}", seq=1, payload={"tool": "Edit", "signal": "error_fixed"},
        )
        return tx, sx.session_ref

    # Seed base store with shared repo + two reverse-precedence tasks (task_rev_nc, task_rev_dr), then clone to root_a
    root_b = trusted_tmp / "sp4-c2-f2-b"
    root_a = trusted_tmp / "sp4-c2-f2-a"
    rt_init = open_kernel_job_runtime(root_b, os_, role="sp4-c2-f2")
    try:
        store_id = rt_init.store.store_id
        chk_b = trusted_tmp / "sp4-c2-f2-chkb"
        chk_b.mkdir(parents=True, exist_ok=True)
        cred_b = seed_principal_and_credential(
            rt_init.policy, owner_id="dan", harness_id="claude-code", machine_id="mach-1"
        )
        ws_b = register_workspace_direct(
            rt_init, clock, cred_b.principal, alias="repo-sp4", checkout_dir=chk_b,
            remote="https://github.example/dan/repo-sp4.git",
        )
        rt_init.policy.set_repo_policy(
            ws_b.repo_id, provider_egress_enabled=True, automatic_capture_enabled=True,
            manual_submission_enabled=True, post_session_review_enabled=True,
        )
        rt_init.policy.set_skill_review_quota_config(
            owner_id="dan", repo_id=ws_b.repo_id, enabled=True, max_reviews_per_day=20
        )
        rt_init.store.reconcile_policy()
        rcpt_b = rcpt
        task_rev_nc, sref_rev_nc = _seed_ended_task(
            rt_init, owner_id=cred_b.principal.owner_id, repo_id=ws_b.repo_id,
            checkout_id=ws_b.checkout_id, principal_id=cred_b.principal.principal_id, prefix="c2f2-revnc",
        )
        task_rev_dr, sref_rev_dr = _seed_ended_task(
            rt_init, owner_id=cred_b.principal.owner_id, repo_id=ws_b.repo_id,
            checkout_id=ws_b.checkout_id, principal_id=cred_b.principal.principal_id, prefix="c2f2-revdr",
        )
    finally:
        rt_init.close()
    shutil.copytree(root_b, root_a)

    # On root_b (backup snapshot): add unmarked task_t (absent in root_a), task_s (staged=succeeded_no_candidate),
    # task_diff (binding s_diff_b), and mark task_rev_* as staged=history_unknown with queued snapshot jobs.
    rt_b = reopen_kernel_job_runtime(root_b, store_id, os_)
    try:
        task_t, _sref_t = _seed_ended_task(
            rt_b, owner_id=cred_b.principal.owner_id, repo_id=ws_b.repo_id,
            checkout_id=ws_b.checkout_id, principal_id=cred_b.principal.principal_id, prefix="c2f2-t",
        )
        svc_b = _build_skill_review_service(rt_b, clock, rcpt=rcpt_b, fp=fp)
        task_s, sref_s = _seed_ended_task(
            rt_b, owner_id=cred_b.principal.owner_id, repo_id=ws_b.repo_id,
            checkout_id=ws_b.checkout_id, principal_id=cred_b.principal.principal_id, prefix="c2f2-s",
        )
        adm_s = svc_b.trigger_post_session_review(
            owner_id=cred_b.principal.owner_id, repo_id=ws_b.repo_id, checkout_id=ws_b.checkout_id,
            task_id=task_s, session_ref=sref_s, principal=cred_b.principal,
        )
        assert adm_s.admitted and adm_s.job_id is not None
        svc_b.finish_no_candidate(job_id=adm_s.job_id)

        # Same task_id with different session_ref between root_b (s_diff_b) and root_a (s_diff_a)
        sessions_b = SessionStore(rt_b.store, rt_b.policy)
        s_diff_b = sessions_b.bind_session(
            principal_id=cred_b.principal.principal_id, repo_id=ws_b.repo_id,
            checkout_id=ws_b.checkout_id, harness_id="claude-code", raw_session_id="RAW-DIFF-B", now=clock.now(),
        )
        task_diff = f"task-c2f2-diff-{new_id()[:6]}"
        sessions_b.ensure_task_handoff(
            task_id=task_diff, repo_id=ws_b.repo_id, checkout_id=ws_b.checkout_id,
            session_ref=s_diff_b.session_ref, now=clock.now(),
        )

        # Admit pending queued jobs for task_rev_nc and task_rev_dr in bkp_b, then stamp staged=history_unknown
        adm_pend_nc = svc_b.trigger_post_session_review(
            owner_id=cred_b.principal.owner_id, repo_id=ws_b.repo_id, checkout_id=ws_b.checkout_id,
            task_id=task_rev_nc, session_ref=sref_rev_nc, principal=cred_b.principal,
        )
        adm_pend_dr = svc_b.trigger_post_session_review(
            owner_id=cred_b.principal.owner_id, repo_id=ws_b.repo_id, checkout_id=ws_b.checkout_id,
            task_id=task_rev_dr, session_ref=sref_rev_dr, principal=cred_b.principal,
        )
        assert adm_pend_nc.admitted and adm_pend_nc.job_id is not None
        assert adm_pend_dr.admitted and adm_pend_dr.job_id is not None
        pend_nc_job = adm_pend_nc.job_id
        pend_dr_job = adm_pend_dr.job_id
        for tid_u, sref_u in ((task_rev_nc, sref_rev_nc), (task_rev_dr, sref_rev_dr)):
            rt_b.store._db.execute(
                "INSERT INTO skill_review_markers "
                "(task_id, owner_id, repo_id, checkout_id, session_ref, principal_id, marker_kind, "
                "restore_epoch, recorded_at) VALUES (?, ?, ?, ?, ?, ?, 'history_unknown', 1, ?)",
                (
                    tid_u, cred_b.principal.owner_id, ws_b.repo_id, ws_b.checkout_id,
                    sref_u, cred_b.principal.principal_id, "2026-12-07T09:00:00Z",
                ),
            )
        rt_b.store._db.commit()
        bkp_b = create_store_backup(rt_b.store, os_, clock.now())
    finally:
        rt_b.close()

    # On healthy root_a (live_db): task_t never existed here; bind task_diff to s_diff_a;
    # seed task_s as live=history_unknown, task_live_only_unk absent from bkp_b, and finish task_rev_* as succeeded_*.
    rt_a2 = reopen_kernel_job_runtime(root_a, store_id, os_)
    try:
        sessions_a = SessionStore(rt_a2.store, rt_a2.policy)
        s_diff_a = sessions_a.bind_session(
            principal_id=cred_b.principal.principal_id, repo_id=ws_b.repo_id,
            checkout_id=ws_b.checkout_id, harness_id="claude-code", raw_session_id="RAW-DIFF-A", now=clock.now(),
        )
        sessions_a.ensure_task_handoff(
            task_id=task_diff, repo_id=ws_b.repo_id, checkout_id=ws_b.checkout_id,
            session_ref=s_diff_a.session_ref, now=clock.now(),
        )
        task_live_only_unk = f"task-c2f2-liveunk-{new_id()[:6]}"
        rt_a2.store._db.execute(
            "INSERT INTO skill_review_markers "
            "(task_id, owner_id, repo_id, checkout_id, session_ref, principal_id, marker_kind, "
            "restore_epoch, recorded_at) VALUES (?, ?, ?, ?, ?, ?, 'history_unknown', 1, ?)",
            (
                task_s, cred_b.principal.owner_id, ws_b.repo_id, ws_b.checkout_id,
                sref_s, cred_b.principal.principal_id, "2026-12-07T10:00:00Z",
            ),
        )
        rt_a2.store._db.execute(
            "INSERT INTO skill_review_markers "
            "(task_id, owner_id, repo_id, checkout_id, session_ref, principal_id, marker_kind, "
            "restore_epoch, recorded_at) VALUES (?, ?, ?, ?, ?, ?, 'history_unknown', 1, ?)",
            (
                task_live_only_unk, cred_b.principal.owner_id, ws_b.repo_id, ws_b.checkout_id,
                sref_s, cred_b.principal.principal_id, "2026-12-07T10:00:00Z",
            ),
        )
        rt_a2.store._db.commit()

        svc_a = _build_skill_review_service(rt_a2, clock, rcpt=rcpt_b, fp=fp)
        adm_live_nc = svc_a.trigger_post_session_review(
            owner_id=cred_b.principal.owner_id, repo_id=ws_b.repo_id, checkout_id=ws_b.checkout_id,
            task_id=task_rev_nc, session_ref=sref_rev_nc, principal=cred_b.principal,
        )
        assert adm_live_nc.admitted and adm_live_nc.job_id is not None
        live_nc_job = adm_live_nc.job_id
        svc_a.finish_no_candidate(job_id=live_nc_job)

        adm_live_dr = svc_a.trigger_post_session_review(
            owner_id=cred_b.principal.owner_id, repo_id=ws_b.repo_id, checkout_id=ws_b.checkout_id,
            task_id=task_rev_dr, session_ref=sref_rev_dr, principal=cred_b.principal,
        )
        assert adm_live_dr.admitted and adm_live_dr.job_id is not None
        live_dr_job = adm_live_dr.job_id
        ks_a = StagedKernelStore(rt_a2.store, rt_a2.policy, writer_epoch=rt_a2.lease.epoch)
        sk_a = SkillStore(rt_a2.store, rt_a2.policy)
        sk_md = b"# Live Draft\n\n## Steps\n1. Verify.\n"
        ks_a.stage_blob(sk_md)
        draft_ref = ks_a.transact(
            lambda tx: sk_a.tx_create_revision(
                tx, skill_id=f"sk-rev-{new_id()[:8]}", family_id=f"fam-rev-{new_id()[:8]}",
                variant_key="claude-code:all", owner_id=cred_b.principal.owner_id, scope=SkillScope.PROJECT,
                repo_key=ws_b.repo_id, source=SkillSource.AGENT_REPORTED, status=SkillStatus.PENDING_APPROVAL,
                title="Live draft", l0_summary="Reverse restore test", skill_md_bytes=sk_md,
                resources=(), tags=("sp4",), capabilities=(), closure_digest=digest_bytes(sk_md),
                base_ref=None, high_risk=False, indirect_command=False,
                principal_id=cred_b.principal.principal_id, now=clock.now(),
            )
        )
        svc_a.finish_candidate(job_id=live_dr_job, kind="draft", ref=draft_ref)
    finally:
        rt_a2.close()

    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_a, os_) as (root, lease):
        pol = PolicyStore.open(root, lease, os_, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(root, lease, os_, bkp_b, pol, clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
        finally:
            pol.close()

    rt_a3 = reopen_kernel_job_runtime(root_a, store_id, os_)
    try:
        m_t = rt_a3.store._db.execute(
            "SELECT marker_kind FROM skill_review_markers WHERE task_id = ?", (task_t,)
        ).fetchone()
        assert m_t is not None and m_t[0] == "history_unknown"

        m_diff = rt_a3.store._db.execute(
            "SELECT marker_kind FROM skill_review_markers WHERE task_id = ?", (task_diff,)
        ).fetchone()
        assert m_diff is not None and m_diff[0] == "history_unknown"

        m_live_unk = rt_a3.store._db.execute(
            "SELECT marker_kind FROM skill_review_markers WHERE task_id = ?", (task_live_only_unk,)
        ).fetchone()
        assert m_live_unk is not None and m_live_unk[0] == "history_unknown"

        # Direction 1: staged=succeeded_no_candidate > live=history_unknown
        m_s = rt_a3.store._db.execute(
            "SELECT marker_kind, job_id FROM skill_review_markers WHERE task_id = ?", (task_s,)
        ).fetchone()
        assert m_s is not None and m_s[0] == "succeeded_no_candidate" and m_s[1] == adm_s.job_id

        # Direction 2: live=succeeded_no_candidate > staged=history_unknown (+ pending job cancelled, no re-review!)
        m_rev_nc = rt_a3.store._db.execute(
            "SELECT marker_kind, job_id FROM skill_review_markers WHERE task_id = ?", (task_rev_nc,)
        ).fetchone()
        assert m_rev_nc is not None and m_rev_nc[0] == "succeeded_no_candidate" and m_rev_nc[1] == live_nc_job
        assert rt_a3.store._db.execute(
            "SELECT status, terminal_reason FROM skill_review_windows WHERE job_id = ?", (pend_nc_job,)
        ).fetchone() == ("cancelled", "restore_superseded")
        ks_a3 = StagedKernelStore(rt_a3.store, rt_a3.policy, writer_epoch=rt_a3.lease.epoch)
        c_nc = ks_a3.transact(lambda tx: tx.read_job(pend_nc_job))
        assert c_nc is not None and c_nc.state is JobState.CANCELLED

        svc_a3 = _build_skill_review_service(rt_a3, clock, rcpt=rcpt_b, fp=fp)
        res_nc = svc_a3.trigger_post_session_review(
            owner_id=cred_b.principal.owner_id, repo_id=ws_b.repo_id, checkout_id=ws_b.checkout_id,
            task_id=task_rev_nc, session_ref=sref_rev_nc, principal=cred_b.principal,
        )
        assert res_nc.admitted is False and res_nc.reason_code == "skill_review_result_lost"
        assert res_nc.job_id == live_nc_job

        # Direction 2b: live=succeeded_draft > staged=history_unknown (+ pending job cancelled, no re-review!)
        m_rev_dr = rt_a3.store._db.execute(
            "SELECT marker_kind, job_id, result_skill_id FROM skill_review_markers WHERE task_id = ?", (task_rev_dr,)
        ).fetchone()
        assert (
            m_rev_dr is not None
            and m_rev_dr[0] == "succeeded_draft"
            and m_rev_dr[1] == live_dr_job
            and m_rev_dr[2] == draft_ref.skill_id
        )
        assert rt_a3.store._db.execute(
            "SELECT status, terminal_reason FROM skill_review_windows WHERE job_id = ?", (pend_dr_job,)
        ).fetchone() == ("cancelled", "restore_superseded")
        c_dr = ks_a3.transact(lambda tx: tx.read_job(pend_dr_job))
        assert c_dr is not None and c_dr.state is JobState.CANCELLED

        res_dr = svc_a3.trigger_post_session_review(
            owner_id=cred_b.principal.owner_id, repo_id=ws_b.repo_id, checkout_id=ws_b.checkout_id,
            task_id=task_rev_dr, session_ref=sref_rev_dr, principal=cred_b.principal,
        )
        assert res_dr.admitted is False and res_dr.reason_code == "skill_review_result_lost"
        assert res_dr.job_id == live_dr_job
        assert rt_a3.store._db.execute(
            "SELECT COUNT(*) FROM skill_review_windows WHERE task_id IN (?, ?) AND status = 'queued'",
            (task_rev_nc, task_rev_dr),
        ).fetchone()[0] == 0
    finally:
        rt_a3.close()


def test_c2_f3_policy_restore_scope_collision_live_cost_and_snapshot_only_lock(trusted_tmp: Path) -> None:
    """Stage-2 #3: policy restore isolates scopes on key/id collision, keeps live cost, locks snapshot-only rows."""
    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2-f3"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2-f3")
    try:
        store_id = rt.policy.store_id
        for r in ("repo-1", "repo-2", "repo-3"):
            rt.policy.set_skill_review_quota_config(owner_id="dan", repo_id=r, enabled=True, max_reviews_per_day=10)
        j_cost = new_id()
        inv_cost = new_id()
        j_col = new_id()
        inv_id_col_snap = new_id()
        j_id_snap = new_id()
        j_snap_only = new_id()

        rt.policy.reserve_skill_review_invocation(
            invocation_id=inv_cost, job_id=j_cost, attempt=1, task_id="t-cost",
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-07", writer_epoch=1, now=clock.now(),
        )
        rt.policy.settle_skill_review_invocation(
            invocation_id=inv_cost, spawned=True, counted=True, cost_usd="0.05", now=clock.now(),
        )
        rt.policy.reserve_skill_review_invocation(
            invocation_id=new_id(), job_id=j_col, attempt=1, task_id="t-col1",
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-07", writer_epoch=1, now=clock.now(),
        )
        rt.policy.settle_skill_review_invocation(
            invocation_id=rt.policy.read_skill_review_invocation_id(j_col, 1) or "",
            spawned=True, counted=True, cost_usd="0.04", now=clock.now(),
        )
        rt.policy.reserve_skill_review_invocation(
            invocation_id=inv_id_col_snap, job_id=j_id_snap, attempt=1, task_id="t-id1",
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-07", writer_epoch=1, now=clock.now(),
        )
        rt.policy.settle_skill_review_invocation(
            invocation_id=inv_id_col_snap, spawned=True, counted=True, cost_usd="0.06", now=clock.now(),
        )
        rt.policy.reserve_skill_review_invocation(
            invocation_id=new_id(), job_id=j_snap_only, attempt=1, task_id="t-so",
            owner_id="dan", repo_id="repo-3", utc_day="2026-12-07", writer_epoch=1, now=clock.now(),
        )
        rt.policy.settle_skill_review_invocation(
            invocation_id=rt.policy.read_skill_review_invocation_id(j_snap_only, 1) or "",
            spawned=True, counted=True, cost_usd="0.07", now=clock.now(),
        )
        bkp_pol = create_policy_backup(rt.policy, os_, clock.now())

        # Mutate live policy DB: concrete higher live cost on j_cost; scope/utc_day collision on j_col;
        # invocation_id collision across different job_ids; and delete j_snap_only so it's snapshot-only!
        rt.policy._db.execute(
            "UPDATE skill_review_invocations SET cost_usd = '0.35' WHERE invocation_id = ?", (inv_cost,)
        )
        rt.policy._db.execute(
            "UPDATE skill_review_invocations SET repo_id = 'repo-2', utc_day = '2026-12-08', "
            "task_id = 't-col2', cost_usd = '0.12' WHERE job_id = ?",
            (j_col,),
        )
        rt.policy._db.execute(
            "UPDATE skill_review_invocations SET job_id = ?, repo_id = 'repo-2', utc_day = '2026-12-08', "
            "task_id = 't-id2', cost_usd = '0.09' WHERE invocation_id = ?",
            (new_id(), inv_id_col_snap),
        )
        rt.policy._db.execute("DELETE FROM skill_review_invocations WHERE job_id = ?", (j_snap_only,))
        rt.policy._db.commit()
    finally:
        rt.close()

    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, os_) as (root, lease):
        restore_policy(
            root, lease, os_, bkp_pol, store_id=store_id, now=clock.now(), migrations=KERNEL_POLICY_MIGRATIONS
        )

    rt2 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        r_cost = rt2.policy._db.execute(
            "SELECT cost_usd FROM skill_review_invocations WHERE job_id = ?", (j_cost,)
        ).fetchone()
        assert r_cost is not None and r_cost[0] == "0.35"

        # BOTH repo-1 (2026-12-07) and repo-2 (2026-12-08) committed rows preserved in original scopes!
        assert rt2.policy.read_skill_review_quota_status(
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-07"
        ).used_today == 3
        assert rt2.policy.read_skill_review_quota_status(
            owner_id="dan", repo_id="repo-2", utc_day="2026-12-08"
        ).used_today == 2

        # Snapshot-only divergence on repo-3 MUST lock repo-3!
        assert rt2.policy.read_skill_review_quota_status(
            owner_id="dan", repo_id="repo-3", utc_day="2026-12-07"
        ).locked is True
    finally:
        rt2.close()


def test_c2_f4_lease_required_per_attempt_settlement_and_late_id_check(trusted_tmp: Path) -> None:
    """Stage-2 #4: active lease required, per-attempt settlement isolates attempt 1/2, explicit id checked."""
    from superbrain.application.jobs import JobService
    from superbrain.core.kernel import InvocationState, JobErrorCode, JobOutcome, UsageRecord
    from superbrain.storage.idempotency import StagedKernelStore

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2-f4"
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    fp = _make_live_fingerprint(rcpt)
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2-f4")
    try:
        cred, ws, sref, task_id, seg_id, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-c2-f4-chk", raw_sid="RAW-C2F4", rcpt=rcpt
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sref,
            task_id=task_id, segment_id=seg_id, stream="s-c2f4", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        adm = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_id, session_ref=sref, principal=cred.principal,
        )
        assert adm.admitted and adm.job_id is not None
        job_id = adm.job_id
        ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
        jsvc = JobService(ks, ks, rt.policy, clock, writer_epoch=rt.lease.epoch, accounting=rt.policy)

        l1 = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
        assert l1 is not None
        jsvc.start(l1)
        p1 = svc.reserve_provider_invocation(l1, max_amount="0.5")

        # Lease-less finish_* on RUNNING job MUST raise REVISION_CONFLICT!
        with pytest.raises(BrainError) as exc_nol:
            svc.finish_no_candidate(job_id=job_id, cost_usd="0.11")
        assert exc_nol.value.code is ErrorCode.REVISION_CONFLICT

        # Settle attempt 1 provider & policy as outcome_unknown, then retry to attempt 2 in SAME epoch!
        jsvc.settle_usage(p1, UsageRecord(amount=None, complete=False))
        inv1_id = rt.policy.read_skill_review_invocation_id(job_id, 1)
        assert inv1_id is not None
        rt.policy.settle_skill_review_invocation(
            invocation_id=inv1_id, spawned=True, counted=True, cost_usd="unknown",
            outcome_unknown=True, now=clock.now(),
        )
        jsvc.complete(l1, JobOutcome.failure(JobErrorCode.HANDLER_FAILED, retryable=True))
        clock.advance(dt.timedelta(seconds=60))
        l2 = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
        assert l2 is not None and l2.attempt == 2
        jsvc.start(l2)
        p2 = svc.reserve_provider_invocation(l2, max_amount="0.5")

        # Same-epoch stale l1 MUST raise REVISION_CONFLICT
        with pytest.raises(BrainError) as exc_stale:
            svc.finish_no_candidate(job_id=job_id, lease=l1, cost_usd="0.18")
        assert exc_stale.value.code is ErrorCode.REVISION_CONFLICT

        # Finish attempt 2 with lease l2 -> p1 MUST remain outcome_unknown while p2 settles at 0.18!
        svc.finish_no_candidate(job_id=job_id, lease=l2, cost_usd="0.18")
        p1_rec = ks.transact(lambda tx: tx.read_invocation(p1))
        p2_rec = ks.transact(lambda tx: tx.read_invocation(p2))
        assert p1_rec is not None and p1_rec.state is InvocationState.OUTCOME_UNKNOWN
        assert p2_rec is not None and p2_rec.state is InvocationState.SETTLED

        # record_late_usage MUST reject explicit review_invocation_id belonging to another job/attempt
        inv2_id = rt.policy.read_skill_review_invocation_id(job_id, 2)
        assert inv2_id is not None
        with pytest.raises(BrainError) as exc_late:
            svc.record_late_usage(provider_invocation_id=p1, review_invocation_id=inv2_id, cost_usd="0.09")
        assert exc_late.value.code is ErrorCode.IDEMPOTENCY_CONFLICT
    finally:
        rt.close()


def test_c2_f5_terminal_commit_then_crash_resumes_and_reconciles_settlement(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stage-2 #5: crash between tx_finish commit and settlement resumes on retry AND reconciles on restart."""
    from superbrain.application.jobs import JobService
    from superbrain.composition._daemon_handoff_factory import reconcile_skill_review_for_runtime
    from superbrain.storage.idempotency import StagedKernelStore

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2-f5"
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    fp = _make_live_fingerprint(rcpt)
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2-f5")
    try:
        store_id = rt.store.store_id
        cred, ws, sref, task1, seg1, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-c2-f5-chk", raw_sid="RAW-C2F5-1", rcpt=rcpt
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sref,
            task_id=task1, segment_id=seg1, stream="s-c2f5-1", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        adm1 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task1, session_ref=sref, principal=cred.principal,
        )
        assert adm1.admitted and adm1.job_id is not None
        ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
        jsvc = JobService(ks, ks, rt.policy, clock, writer_epoch=rt.lease.epoch, accounting=rt.policy)
        l1 = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
        assert l1 is not None
        jsvc.start(l1)
        svc.reserve_provider_invocation(l1, max_amount="0.5")

        orig_settle = svc._job_service.settle_usage
        assert svc._job_service is not None

        def _boom_once(*args: Any, **kwargs: Any) -> None:
            raise BrainError(ErrorCode.FILESYSTEM_BUSY, "transient crash before settle")

        monkeypatch.setattr(svc._job_service, "settle_usage", _boom_once)
        with pytest.raises(BrainError):
            svc.finish_no_candidate(job_id=adm1.job_id, lease=l1, cost_usd="0.27")
        monkeypatch.setattr(svc._job_service, "settle_usage", orig_settle)

        # Retry finish_no_candidate MUST resume settlement cleanly!
        svc.finish_no_candidate(job_id=adm1.job_id, lease=l1, cost_usd="0.27")
        inv1 = rt.policy.read_skill_review_invocation(adm1.job_id, 1)
        assert inv1 is not None and inv1.state == "settled" and inv1.cost_usd == "0.27"

        # Second task: crash after terminal commit, then daemon RESTART reconciles exact known cost "0.33"!
        sessions = SessionStore(rt.store, rt.policy)
        s2 = sessions.bind_session(
            principal_id=cred.principal.principal_id, repo_id=ws.repo_id,
            checkout_id=ws.checkout_id, harness_id="claude-code", raw_session_id="RAW-C2F5-2", now=clock.now(),
        )
        task2 = f"task-c2f5-2-{new_id()[:6]}"
        sessions.ensure_task_handoff(
            task_id=task2, repo_id=ws.repo_id, checkout_id=ws.checkout_id, session_ref=s2.session_ref, now=clock.now()
        )
        seg2 = sessions.open_or_switch_segment(
            session_ref=s2.session_ref, checkout_id=ws.checkout_id,
            profile=rcpt.fingerprint.recipient_profile, now=clock.now(),
        )
        sessions.record_session_event(
            session_ref=s2.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task2, producer_stream="s-c2f5-e2",
            event=CaptureEventRecord(
                event_id="evt-c2f5-e2", producer_stream="s-c2f5-e2", sequence=1, harness_id="claude-code",
                kind="session_end", recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                payload={"ok": True}, session_ref=s2.session_ref,
                source_metadata={"host_version": rcpt.fingerprint.host_version},
            ),
            now=clock.now(),
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=s2.session_ref,
            task_id=task2, segment_id=seg2.segment_id, stream="s-c2f5-2", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        adm2 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task2, session_ref=s2.session_ref, principal=cred.principal,
        )
        assert adm2.admitted and adm2.job_id is not None
        l2 = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
        assert l2 is not None and l2.job_id == adm2.job_id
        jsvc.start(l2)
        p2 = svc.reserve_provider_invocation(l2, max_amount="0.5")
        monkeypatch.setattr(svc._job_service, "settle_usage", _boom_once)
        with pytest.raises(BrainError):
            svc.finish_no_candidate(job_id=adm2.job_id, lease=l2, cost_usd="0.33")
    finally:
        rt.close()

    rt_re = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        reconcile_skill_review_for_runtime(rt=rt_re, clock=clock)
        inv2 = rt_re.policy.read_skill_review_invocation(adm2.job_id, 1)
        assert inv2 is not None and inv2.state == "settled" and inv2.cost_usd == "0.33"
        ks_re = StagedKernelStore(rt_re.store, rt_re.policy, writer_epoch=rt_re.lease.epoch)
        p2_rec = ks_re.transact(lambda tx: tx.read_invocation(p2))
        assert p2_rec is not None and p2_rec.usage_complete is True
    finally:
        rt_re.close()


def test_c2_f6_stage_blob_failure_releases_direct_quota_reservation(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stage-2 #6: failure inside direct admission stage_blob MUST release pre-reserved quota."""
    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2-f6"
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    fp = _make_live_fingerprint(rcpt)
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2-f6")
    try:
        cred, ws, sref, task_id, seg_id, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-c2-f6-chk", raw_sid="RAW-C2F6", cap=1, rcpt=rcpt
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sref,
            task_id=task_id, segment_id=seg_id, stream="s-c2f6", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)

        def _stage_boom(_data: bytes) -> str:
            raise BrainError(ErrorCode.STORAGE_FULL, "disk full")

        monkeypatch.setattr(svc._blob_stager, "stage_blob", _stage_boom)
        with pytest.raises(BrainError) as exc_st:
            svc.trigger_post_session_review(
                owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                task_id=task_id, session_ref=sref, principal=cred.principal,
            )
        assert exc_st.value.code is ErrorCode.STORAGE_FULL
        assert rt.policy.read_skill_review_quota_status(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, utc_day="2026-12-07"
        ).used_today == 0
    finally:
        rt.close()


def test_c2_f7_w1_auto_signal_w2_slot_fence_same_window_and_commit_recheck(trusted_tmp: Path) -> None:
    """Stage-2 #7: auto W1 signal gate, tx W2 predecessor fence, same-window retry, & commit §8.10:899 guards."""
    from superbrain.application.jobs import JobService
    from superbrain.core.kernel import JobSpec
    from superbrain.storage.idempotency import StagedKernelStore

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2-f7"
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    fp = _make_live_fingerprint(rcpt)
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2-f7")
    try:
        cred, ws, sref, task_id, seg_id, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-c2-f7-chk", raw_sid="RAW-C2F7-1", rcpt=rcpt
        )
        # Unsignaled exposed event -> auto W1 refused (no_qualifying_signal), manual W1 succeeds!
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sref,
            task_id=task_id, segment_id=seg_id, stream="s-c2f7-1", seq=1,
            payload={"tool": "Read", "text": "plain inspection"},
        )
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        auto_no_sig = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_id, session_ref=sref, principal=cred.principal,
        )
        assert auto_no_sig.admitted is False and auto_no_sig.reason_code == "no_qualifying_signal"

        # tx_admit_review_window MUST reject window_no=2 when no W1 slot exists!
        ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
        jsvc = JobService(ks, ks, rt.policy, clock, writer_epoch=rt.lease.epoch, accounting=rt.policy)
        dummy_spec = JobSpec(
            kind="skill_review", owner_id=cred.principal.owner_id, payload=b"{}",
            repo_id=ws.repo_id, checkout_id=ws.checkout_id,
        )
        with pytest.raises(BrainError) as exc_w2:
            ks.transact(
                lambda tx: svc._review_store.tx_admit_review_window(
                    tx, job_id_hint_spec=dummy_spec, enqueue_fn=lambda tx_, s_: jsvc.enqueue(tx_, s_),
                    task_id=f"missing-slot-{new_id()[:6]}", owner_id=cred.principal.owner_id,
                    repo_id=ws.repo_id, checkout_id=ws.checkout_id, session_ref=sref,
                    principal_id=cred.principal.principal_id, window_no=2, trigger_source="manual",
                    source_window_digest=digest_bytes(b"w2"), event_ids=("e1",),
                    request_payload_digest=digest_bytes(b"req"), now=clock.now(),
                )
            )
        assert exc_w2.value.code is ErrorCode.REVISION_CONFLICT

        # Manual request_improvement admits unsignaled W1; finish discarded; retry same window -> returns W1 job_id!
        bridge = _build_bridge_with_review(rt, clock, rcpt=rcpt, fp=fp)
        scope = Scope(ws.repo_id, ws.checkout_id)
        m1 = _dispatch(
            bridge, rt, cred, "request_improvement",
            {
                "workspace_id": ws.repo_id, "task_id": task_id,
                "job_kind": "skill_review", "idempotency_key": "sp4-c2f7-man-w1-0001",
            },
            scope=scope,
        )
        assert m1["ok"] is True
        w1_job = m1["data"]["job_id"]
        svc.finish_discarded(job_id=w1_job, reason="no_pattern", invocation_spawned=False)
        m1_retry_same_win = _dispatch(
            bridge, rt, cred, "request_improvement",
            {
                "workspace_id": ws.repo_id, "task_id": task_id,
                "job_kind": "skill_review", "idempotency_key": "c2f7-man-w1-same-window-retry",
            },
            scope=scope,
        )
        assert m1_retry_same_win["ok"] is True and m1_retry_same_win["data"]["job_id"] == w1_job

        # Commit-time §8.10:899 preconditions inside tx_finish_review_window:
        # (1) session reopened -> discarded(session_reopened), (2) agent wrote skill, (3) flag disabled!
        def _new_leased_task(suffix: str) -> tuple[str, str, str, Any]:
            sessions = SessionStore(rt.store, rt.policy)
            sess = sessions.bind_session(
                principal_id=cred.principal.principal_id, repo_id=ws.repo_id,
                checkout_id=ws.checkout_id, harness_id="claude-code",
                raw_session_id=f"RAW-C2F7-{suffix}", now=clock.now(),
            )
            tid = f"task-c2f7-{suffix}-{new_id()[:6]}"
            sessions.ensure_task_handoff(
                task_id=tid, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                session_ref=sess.session_ref, now=clock.now(),
            )
            seg = sessions.open_or_switch_segment(
                session_ref=sess.session_ref, checkout_id=ws.checkout_id,
                profile=rcpt.fingerprint.recipient_profile, now=clock.now(),
            )
            sessions.record_session_event(
                session_ref=sess.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                task_id=tid, producer_stream=f"se-{suffix}",
                event=CaptureEventRecord(
                    event_id=f"evt-e-{suffix}", producer_stream=f"se-{suffix}", sequence=1, harness_id="claude-code",
                    kind="session_end", recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                    payload={"ok": True}, session_ref=sess.session_ref,
                    source_metadata={"host_version": rcpt.fingerprint.host_version},
                ),
                now=clock.now(),
            )
            _record_exposed_event(
                rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                principal_id=cred.principal.principal_id, session_ref=sess.session_ref,
                task_id=tid, segment_id=seg.segment_id, stream=f"sm-{suffix}", seq=1,
                payload={"tool": "Edit", "signal": "error_fixed"},
            )
            adm_x = svc.trigger_post_session_review(
                owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                task_id=tid, session_ref=sess.session_ref, principal=cred.principal,
            )
            assert adm_x.admitted and adm_x.job_id is not None
            lx = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
            assert lx is not None and lx.job_id == adm_x.job_id
            jsvc.start(lx)
            svc.reserve_provider_invocation(lx, max_amount="0.5")
            return tid, sess.session_ref, adm_x.job_id, lx

        t_reopen, s_reopen, j_reopen, l_reopen = _new_leased_task("reopen")
        rt.store._db.execute("UPDATE sessions SET state = 'active' WHERE session_ref = ?", (s_reopen,))
        rt.store._db.commit()
        svc.finish_no_candidate(job_id=j_reopen, lease=l_reopen, cost_usd="0.11")
        assert rt.store._db.execute(
            "SELECT status, terminal_reason FROM skill_review_windows WHERE job_id = ?", (j_reopen,)
        ).fetchone() == ("discarded", "session_reopened")
        assert rt.store._db.execute(
            "SELECT COUNT(*) FROM skill_review_markers WHERE task_id = ?", (t_reopen,)
        ).fetchone()[0] == 0

        t_ag, s_ag, j_ag, l_ag = _new_leased_task("agent")
        ep_id = new_id()

        def _insert_agent_skill(tx: Any) -> None:
            db = tx._db if hasattr(tx, "_db") else rt.store._db
            db.execute(
                "INSERT INTO episodes (episode_id, task_id, owner_id, repo_id, checkout_id, "
                "principal_id, session_ref, has_handoff_op, evidence_ids_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 0, '[]', ?)",
                (
                    ep_id, t_ag, cred.principal.owner_id, ws.repo_id, ws.checkout_id,
                    cred.principal.principal_id, s_ag, "2026-12-07T10:00:00Z",
                ),
            )
            db.execute(
                "INSERT INTO skill_submission_outcomes "
                "(episode_id, owner_id, repo_id, principal_id, payload_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    ep_id, cred.principal.owner_id, ws.repo_id, cred.principal.principal_id,
                    json.dumps({"status": "stored", "skill_ref": {"skill_id": "sk-ag", "revision": 1}}),
                    "2026-12-07T10:00:00Z",
                ),
            )

        ks.transact(_insert_agent_skill)
        svc.finish_no_candidate(job_id=j_ag, lease=l_ag, cost_usd="0.12")
        assert rt.store._db.execute(
            "SELECT status, terminal_reason FROM skill_review_windows WHERE job_id = ?", (j_ag,)
        ).fetchone() == ("discarded", "agent_already_submitted_skill")

        t_flag, _s_fl, j_flag, l_flag = _new_leased_task("flag")
        rt.policy.set_repo_policy(
            ws.repo_id, provider_egress_enabled=True, manual_submission_enabled=True, post_session_review_enabled=False
        )
        svc.finish_no_candidate(job_id=j_flag, lease=l_flag, cost_usd="0.13")
        assert rt.store._db.execute(
            "SELECT status, terminal_reason FROM skill_review_windows WHERE job_id = ?", (j_flag,)
        ).fetchone() == ("discarded", "flag_disabled")
        assert rt.store._db.execute(
            "SELECT COUNT(*) FROM skill_review_markers WHERE task_id = ?", (t_flag,)
        ).fetchone()[0] == 0

        # Restore flag and verify active-slot reuse checks full slot binding parity in preflight!
        rt.policy.set_repo_policy(
            ws.repo_id, provider_egress_enabled=True, manual_submission_enabled=True, post_session_review_enabled=True
        )
        t_bind, s_bind, _j_bind, _l_bind = _new_leased_task("bind")
        rt.store._db.execute(
            "UPDATE skill_review_slots SET principal_id = 'foreign-principal' WHERE task_id = ?", (t_bind,)
        )
        rt.store._db.commit()
        with pytest.raises(BrainError) as exc_bind:
            svc.admit_manual_review(
                owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                task_id=t_bind, session_ref=s_bind, principal=cred.principal,
            )
        assert exc_bind.value.code is ErrorCode.REVISION_CONFLICT

        # Verify MCP _apply active-slot reuse also checks full binding parity (never reuses foreign slot)
        orig_pf = svc._preflight_review

        def _bypass_pf(**kw: Any) -> Any:
            _e, _p = orig_pf(**kw)
            b_info = svc._review_store.resolve_task_session_binding(task_id=t_bind)
            exp_ev = svc._review_store.list_eligible_exposed_events(
                task_id=t_bind, session_ref=s_bind, now=clock.now()
            )
            assert b_info is not None
            return None, (b_info, 1, exp_ev, digest_bytes(b"forced-race"))

        svc._preflight_review = _bypass_pf
        try:
            r_mcp_bind = _dispatch(
                bridge, rt, cred, "request_improvement",
                {
                    "workspace_id": ws.repo_id, "task_id": t_bind,
                    "job_kind": "skill_review", "idempotency_key": "sp4-c2f7-mcp-bind-001",
                },
                scope=scope,
            )
            assert r_mcp_bind["ok"] is False and r_mcp_bind["error"]["code"] == ErrorCode.REVISION_CONFLICT.value
        finally:
            svc._preflight_review = orig_pf
    finally:
        rt.close()


def test_c2_f8_auto_scan_over_64_sql_candidates_bounded_cursor(trusted_tmp: Path) -> None:
    """Stage-2 #8: >64 SQL-surviving unsignaled tasks paginate past page 1 and honor bounded per-tick scan."""
    from superbrain.composition._daemon_handoff_factory import run_daemon_review_scan

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2-f8"
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    fp = _make_live_fingerprint(rcpt)
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2-f8")
    try:
        cred, ws, _s0, _t0, _seg0, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-c2-f8-chk", raw_sid="RAW-C2F8-0", cap=20, rcpt=rcpt
        )
        sessions = SessionStore(rt.store, rt.policy)
        # Seed 70 SQL-surviving (sent_to_recipient + completed_model_call_id) unsignaled tasks BEFORE target tasks
        for idx in range(70):
            clock.advance(dt.timedelta(seconds=1))
            t_i = f"task-c2f8-u-{idx:02d}-{new_id()[:6]}"
            s_i = sessions.bind_session(
                principal_id=cred.principal.principal_id, repo_id=ws.repo_id,
                checkout_id=ws.checkout_id, harness_id="claude-code",
                raw_session_id=f"RAW-C2F8-U-{idx}", now=clock.now(),
            )
            sessions.ensure_task_handoff(
                task_id=t_i, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                session_ref=s_i.session_ref, now=clock.now(),
            )
            seg_i = sessions.open_or_switch_segment(
                session_ref=s_i.session_ref, checkout_id=ws.checkout_id,
                profile=rcpt.fingerprint.recipient_profile, now=clock.now(),
            )
            sessions.record_session_event(
                session_ref=s_i.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                task_id=t_i, producer_stream=f"se-f8-{idx}",
                event=CaptureEventRecord(
                    event_id=f"evt-e-f8-{idx}", producer_stream=f"se-f8-{idx}", sequence=1, harness_id="claude-code",
                    kind="session_end", recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                    payload={"ok": True}, session_ref=s_i.session_ref,
                    source_metadata={"host_version": rcpt.fingerprint.host_version},
                ),
                now=clock.now(),
            )
            _record_exposed_event(
                rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                principal_id=cred.principal.principal_id, session_ref=s_i.session_ref,
                task_id=t_i, segment_id=seg_i.segment_id, stream=f"sm-f8-{idx}", seq=1,
                payload={"tool": "Read", "step": idx},
            )

        # Target signaled task AFTER the 70 SQL-surviving unsignaled tasks (forces page 2!)
        clock.advance(dt.timedelta(seconds=2))
        s_ok = sessions.bind_session(
            principal_id=cred.principal.principal_id, repo_id=ws.repo_id,
            checkout_id=ws.checkout_id, harness_id="claude-code", raw_session_id="RAW-C2F8-OK", now=clock.now(),
        )
        t_ok = f"task-c2f8-ok-{new_id()[:6]}"
        sessions.ensure_task_handoff(
            task_id=t_ok, repo_id=ws.repo_id, checkout_id=ws.checkout_id, session_ref=s_ok.session_ref, now=clock.now()
        )
        seg_ok = sessions.open_or_switch_segment(
            session_ref=s_ok.session_ref, checkout_id=ws.checkout_id,
            profile=rcpt.fingerprint.recipient_profile, now=clock.now(),
        )
        sessions.record_session_event(
            session_ref=s_ok.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t_ok, producer_stream="se-f8-ok",
            event=CaptureEventRecord(
                event_id="evt-e-f8-ok", producer_stream="se-f8-ok", sequence=1, harness_id="claude-code",
                kind="session_end", recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                payload={"ok": True}, session_ref=s_ok.session_ref,
                source_metadata={"host_version": rcpt.fingerprint.host_version},
            ),
            now=clock.now(),
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=s_ok.session_ref,
            task_id=t_ok, segment_id=seg_ok.segment_id, stream="sm-f8-ok", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        cursor: list[tuple[str, str] | None] = [None]
        assert run_daemon_review_scan(
            rt=rt, clock=clock, profile_resolver=lambda _r: (rcpt, fp), max_scan=32, scan_cursor=cursor
        ) == 0
        assert cursor[0] is not None
        assert run_daemon_review_scan(
            rt=rt, clock=clock, profile_resolver=lambda _r: (rcpt, fp), max_scan=32, scan_cursor=cursor
        ) == 0
        assert cursor[0] is not None
        admitted_cnt = run_daemon_review_scan(
            rt=rt, clock=clock, profile_resolver=lambda _r: (rcpt, fp), max_scan=32, scan_cursor=cursor
        )
        assert admitted_cnt == 1
        assert rt.store._db.execute(
            "SELECT window_no, status FROM skill_review_windows WHERE task_id = ?", (t_ok,)
        ).fetchall() == [(1, "queued")]
    finally:
        rt.close()


def test_c2_f9_mcp_result_lost_and_history_unknown_diagnostics(trusted_tmp: Path) -> None:
    """Stage-2 #9: prepare_mcp_request_improvement preserves result_lost (+job_id) and history_unknown diagnostics."""
    from superbrain.core.kernel import CallContext, Identity
    from superbrain.core.wire import SCHEMA_VERSION, make_error_envelope, normalize_call

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2-f9"
    rcpt = _load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now())
    fp = _make_live_fingerprint(rcpt)
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2-f9")
    try:
        cred, ws, sref1, t_lost, _seg1, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-c2-f9-chk", raw_sid="RAW-C2F9-1", rcpt=rcpt
        )
        missing_job = new_id()
        rt.store._db.execute(
            "INSERT INTO skill_review_markers "
            "(task_id, owner_id, repo_id, checkout_id, session_ref, principal_id, marker_kind, job_id, "
            "source_window_digest, restore_epoch, recorded_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'succeeded_no_candidate', ?, ?, 1, ?)",
            (
                t_lost, cred.principal.owner_id, ws.repo_id, ws.checkout_id, sref1,
                cred.principal.principal_id, missing_job, digest_bytes(b"lost"), "2026-12-07T10:00:00Z",
            ),
        )
        sessions = SessionStore(rt.store, rt.policy)
        s2 = sessions.bind_session(
            principal_id=cred.principal.principal_id, repo_id=ws.repo_id,
            checkout_id=ws.checkout_id, harness_id="claude-code", raw_session_id="RAW-C2F9-2", now=clock.now(),
        )
        t_unk = f"task-c2f9-unk-{new_id()[:6]}"
        sessions.ensure_task_handoff(
            task_id=t_unk, repo_id=ws.repo_id, checkout_id=ws.checkout_id, session_ref=s2.session_ref, now=clock.now()
        )
        rt.store._db.execute(
            "INSERT INTO skill_review_markers "
            "(task_id, owner_id, repo_id, checkout_id, session_ref, principal_id, marker_kind, "
            "restore_epoch, recorded_at) VALUES (?, ?, ?, ?, ?, ?, 'history_unknown', 1, ?)",
            (
                t_unk, cred.principal.owner_id, ws.repo_id, ws.checkout_id, s2.session_ref,
                cred.principal.principal_id, "2026-12-07T10:00:00Z",
            ),
        )
        rt.store._db.commit()

        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        scope = Scope(ws.repo_id, ws.checkout_id)
        ctx = CallContext(
            principal=cred.principal, identity=Identity(rt.store.store_id, rt.lease.epoch, "c1"),
            deadline_ns=9_999_999_999_999, selected_scope=scope,
        )
        c_lost = normalize_call(
            "request_improvement",
            {
                "schema_version": SCHEMA_VERSION, "workspace_id": ws.repo_id, "task_id": t_lost,
                "job_kind": "skill_review", "idempotency_key": "sp4-c2f9-lost-0001",
            },
            cred.principal, selected_scope=scope,
        )
        with pytest.raises(BrainError) as exc_lost:
            svc.prepare_mcp_request_improvement(c_lost, ctx, selected_scope=scope, now=clock.now())
        assert exc_lost.value.code is ErrorCode.REVISION_CONFLICT
        assert "skill_review_result_lost" in exc_lost.value.message and missing_job in exc_lost.value.message
        assert cast(dict[str, Any], make_error_envelope(exc_lost.value))["error"]["message"] == "revision conflict"

        c_unk = normalize_call(
            "request_improvement",
            {
                "schema_version": SCHEMA_VERSION, "workspace_id": ws.repo_id, "task_id": t_unk,
                "job_kind": "skill_review", "idempotency_key": "sp4-c2f9-unk-0001",
            },
            cred.principal, selected_scope=scope,
        )
        with pytest.raises(BrainError) as exc_unk:
            svc.prepare_mcp_request_improvement(c_unk, ctx, selected_scope=scope, now=clock.now())
        assert exc_unk.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        assert "skill_review_history_unknown" in exc_unk.value.message
        assert cast(dict[str, Any], make_error_envelope(exc_unk.value))["error"]["message"] == "capability unavailable"
    finally:
        rt.close()


def test_c2r2_f1_midnight_rollover_rolls_back_on_failure_and_blocks_crashed_spawn(trusted_tmp: Path) -> None:
    """Stage-2 R2 #1: failed reserve_invocation rolls back UTC rollover; existing ProviderInvocation blocks rollover."""
    from superbrain.application.jobs import JobService
    from superbrain.storage.idempotency import StagedKernelStore

    clock = FakeClock(dt.datetime(2026, 12, 7, 23, 55, 0, tzinfo=dt.UTC))
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2r2-f1"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2r2-f1")
    try:
        cred, ws, sref1, task1, seg1, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-c2r2-f1-chk", cap=1
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sref1,
            task_id=task1, segment_id=seg1, stream="s-f1", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        fp = _make_live_fingerprint(rcpt)
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        adm1 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task1, session_ref=sref1, principal=cred.principal,
        )
        assert adm1.admitted and adm1.job_id is not None

        # Cross UTC midnight to 2026-12-08 (Day 2 has fresh cap=1)
        clock.advance(dt.timedelta(minutes=15))
        svc = _build_skill_review_service(
            rt, clock, rcpt=_load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now()), fp=fp
        )
        ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
        jsvc = JobService(ks, ks, rt.policy, clock, writer_epoch=rt.lease.epoch, accounting=rt.policy)

        # Lease without calling jsvc.start() so pre-flight lease check fails without mutating policy.db
        leased_only = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
        assert leased_only is not None and leased_only.job_id == adm1.job_id
        with pytest.raises(BrainError) as exc_fail:
            svc.reserve_provider_invocation(leased_only, max_amount="0.5")
        assert exc_fail.value.code is ErrorCode.REVISION_CONFLICT

        # policy.db MUST NOT keep utc_day='2026-12-08' after reserve_invocation failed!
        inv_after_fail = rt.policy.read_skill_review_invocation(adm1.job_id, 1)
        assert inv_after_fail is not None and inv_after_fail.utc_day == "2026-12-07"
        assert rt.policy.read_skill_review_quota_status(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, utc_day="2026-12-08"
        ).used_today == 0

        # Now start cleanly, but fail INSIDE job_svc.reserve_invocation via period cap -> MUST roll back D2 -> D1!
        jsvc.start(leased_only)
        rt.policy.set_period_cap(cred.principal.owner_id, "0.1")
        with pytest.raises(BrainError) as exc_cap:
            svc.reserve_provider_invocation(leased_only, max_amount="0.5")
        assert exc_cap.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        inv_after_cap = rt.policy.read_skill_review_invocation(adm1.job_id, 1)
        assert inv_after_cap is not None and inv_after_cap.utc_day == "2026-12-07"
        assert rt.policy.read_skill_review_quota_status(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, utc_day="2026-12-08"
        ).used_today == 0

        # Clear period cap -> valid rollover + ProviderInvocation created on attempt 1
        rt.policy.set_period_cap(cred.principal.owner_id, None)
        _prov_id = svc.reserve_provider_invocation(leased_only, max_amount="0.5")
        inv_rolled = rt.policy.read_skill_review_invocation(adm1.job_id, 1)
        assert inv_rolled is not None and inv_rolled.utc_day == "2026-12-08" and inv_rolled.spawned is False

        # Advance to 2026-12-09 (Day 3): attempt 1 already has a ProviderInvocation row (even with spawned=False,
        # cost_usd='unknown'), so rollover to Day 3 MUST be refused fail-closed!
        clock.advance(dt.timedelta(days=1))
        svc_d3 = _build_skill_review_service(
            rt, clock, rcpt=_load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now()), fp=fp
        )
        with pytest.raises(BrainError) as exc_spawned:
            svc_d3.reserve_provider_invocation(leased_only, max_amount="0.5")
        assert exc_spawned.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        inv_d3 = rt.policy.read_skill_review_invocation(adm1.job_id, 1)
        assert inv_d3 is not None and inv_d3.utc_day == "2026-12-08"

        # Retry as attempt=2 on Day 3 -> reserve ProviderInvocation -> advance to Day 4:
        # attempt=2 has NO attempt==1 accounting guard, so store.db ProviderInvocation check MUST block rollover!
        rt.policy.set_skill_review_quota_config(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, enabled=True, max_reviews_per_day=5
        )
        assert jsvc.retry_attempt(leased_only) is True
        clock.advance(dt.timedelta(hours=1))
        l_att2 = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
        assert l_att2 is not None and l_att2.attempt == 2
        jsvc.start(l_att2)
        svc_d3_att2 = _build_skill_review_service(
            rt, clock, rcpt=_load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now()), fp=fp
        )
        _prov2 = svc_d3_att2.reserve_provider_invocation(l_att2, max_amount="0.5")
        clock.advance(dt.timedelta(days=1))
        svc_d4 = _build_skill_review_service(
            rt, clock, rcpt=_load_receipt(_OPENROUTER_RECEIPT_PATH, observed_at=clock.now()), fp=fp
        )
        with pytest.raises(BrainError) as exc_att2_roll:
            svc_d4.reserve_provider_invocation(l_att2, max_amount="0.5")
        assert exc_att2_roll.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        inv_att2 = rt.policy.read_skill_review_invocation(adm1.job_id, 2)
        assert inv_att2 is not None and inv_att2.utc_day == "2026-12-09"
    finally:
        rt.close()


def test_c2r2_f2_restore_binding_rejects_null_to_empty_and_slot_window_overwrite(trusted_tmp: Path) -> None:
    """Stage-2 R2 #2: restore binding verification ignores slots/windows overwrite & never coerces NULL to ''."""
    import shutil

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_b = trusted_tmp / "sp4-c2r2-f2-b"
    root_a = trusted_tmp / "sp4-c2r2-f2-a"

    rt_init = open_kernel_job_runtime(root_b, os_, role="sp4-c2r2-f2")
    try:
        store_id = rt_init.store.store_id
        chk = trusted_tmp / "sp4-c2r2-f2-chk"
        chk.mkdir(parents=True, exist_ok=True)
        cred = seed_principal_and_credential(
            rt_init.policy, owner_id="dan", harness_id="claude-code", machine_id="mach-1"
        )
        ws = register_workspace_direct(
            rt_init, clock, cred.principal, alias="repo-sp4", checkout_dir=chk,
            remote="https://github.example/dan/repo-sp4.git",
        )
        rt_init.policy.set_repo_policy(
            ws.repo_id, provider_egress_enabled=True, automatic_capture_enabled=True,
            manual_submission_enabled=True, post_session_review_enabled=True,
        )
        rt_init.policy.set_skill_review_quota_config(
            owner_id="dan", repo_id=ws.repo_id, enabled=True, max_reviews_per_day=20
        )
        rt_init.store.reconcile_policy()
        sessions = SessionStore(rt_init.store, rt_init.policy)
        s1 = sessions.bind_session(
            principal_id=cred.principal.principal_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            harness_id="claude-code", raw_session_id="RAW-F2-1", now=clock.now(),
        )
        s2 = sessions.bind_session(
            principal_id=cred.principal.principal_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            harness_id="claude-code", raw_session_id="RAW-F2-2", now=clock.now(),
        )

        # 1) task_null: NULL vs '' difference; 2) task_mask: tasks differs (S1 vs S2) while slots match (S1);
        # 3) task_no_task: row in skill_review_slots with no tasks row
        t_null = f"task-f2-null-{new_id()[:6]}"
        t_mask = f"task-f2-mask-{new_id()[:6]}"
        t_no_task = f"task-f2-missing-{new_id()[:6]}"
        ts = "2026-12-07T10:00:00Z"
        rt_init.store._db.execute(
            "INSERT INTO tasks (task_id, owner_id, repo_id, checkout_id, task_state, task_state_source, "
            "holder_session_ref, holder_principal, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'open', 'local', NULL, NULL, ?, ?)",
            (t_null, cred.principal.owner_id, ws.repo_id, ws.checkout_id, ts, ts),
        )
        rt_init.store._db.execute(
            "INSERT INTO tasks (task_id, owner_id, repo_id, checkout_id, task_state, task_state_source, "
            "holder_session_ref, holder_principal, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'open', 'local', ?, ?, ?, ?)",
            (
                t_mask, cred.principal.owner_id, ws.repo_id, ws.checkout_id,
                s1.session_ref, cred.principal.principal_id, ts, ts,
            ),
        )
        for t_slot in (t_mask, t_no_task):
            rt_init.store._db.execute(
                "INSERT INTO skill_review_slots (task_id, owner_id, repo_id, checkout_id, session_ref, principal_id, "
                "last_window_no, last_window_event_refs_json, updated_at) VALUES (?, ?, ?, ?, ?, ?, 0, '[]', ?)",
                (
                    t_slot, cred.principal.owner_id, ws.repo_id, ws.checkout_id,
                    s1.session_ref, cred.principal.principal_id, ts,
                ),
            )
        rt_init.store._db.commit()
    finally:
        rt_init.close()
    shutil.copytree(root_b, root_a)

    # Mutate backup snapshot root_b: t_null uses '' instead of NULL; t_mask uses s2 in tasks while slot stays s1
    rt_b = reopen_kernel_job_runtime(root_b, store_id, os_)
    try:
        rt_b.store._db.execute(
            "UPDATE tasks SET holder_session_ref = '', holder_principal = '' WHERE task_id = ?", (t_null,)
        )
        rt_b.store._db.execute("UPDATE tasks SET holder_session_ref = ? WHERE task_id = ?", (s2.session_ref, t_mask))
        rt_b.store._db.commit()
        bkp_b = create_store_backup(rt_b.store, os_, clock.now())
    finally:
        rt_b.close()

    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_a, os_) as (root, lease):
        pol = PolicyStore.open(root, lease, os_, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(root, lease, os_, bkp_b, pol, clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
        finally:
            pol.close()

    rt_after = reopen_kernel_job_runtime(root_a, store_id, os_)
    try:
        for tid in (t_null, t_mask, t_no_task):
            m = rt_after.store._db.execute(
                "SELECT marker_kind FROM skill_review_markers WHERE task_id = ?", (tid,)
            ).fetchone()
            assert m is not None and m[0] == "history_unknown", f"expected history_unknown for {tid}, got {m}"
    finally:
        rt_after.close()


def test_c2r2_f3_policy_restore_collision_never_invents_synthetic_attempt_or_id(trusted_tmp: Path) -> None:
    """Stage-2 R2 #3: policy restore preserves (job_id, attempt) identity cleanly without synthetic attempts/IDs."""
    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2r2-f3"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2r2-f3")
    try:
        store_id = rt.policy.store_id
        for r in ("repo-1", "repo-2"):
            rt.policy.set_skill_review_quota_config(owner_id="dan", repo_id=r, enabled=True, max_reviews_per_day=10)
        j_col = new_id()
        inv_col = new_id()
        j_roll = new_id()
        inv_roll = new_id()
        rt.policy.reserve_skill_review_invocation(
            invocation_id=inv_col, job_id=j_col, attempt=1, task_id="t-col1",
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-07", writer_epoch=1, now=clock.now(),
        )
        rt.policy.settle_skill_review_invocation(
            invocation_id=inv_col, spawned=True, counted=True, cost_usd="0.04", now=clock.now(),
        )
        rt.policy.reserve_skill_review_invocation(
            invocation_id=inv_roll, job_id=j_roll, attempt=1, task_id="t-roll",
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-07", writer_epoch=1, now=clock.now(),
        )
        bkp_pol = create_policy_backup(rt.policy, os_, clock.now())

        # Live diverged j_col -> repo-2/2026-12-08; live rolled over j_roll -> 2026-12-08 settled
        rt.policy._db.execute(
            "UPDATE skill_review_invocations SET repo_id = 'repo-2', utc_day = '2026-12-08', "
            "task_id = 't-col2', cost_usd = '0.12' WHERE invocation_id = ?",
            (inv_col,),
        )
        rt.policy._db.execute(
            "UPDATE skill_review_invocations SET utc_day = '2026-12-08', state = 'settled', "
            "spawned = 1, counted = 1, cost_usd = '0.15' WHERE invocation_id = ?",
            (inv_roll,),
        )
        rt.policy._db.commit()
    finally:
        rt.close()

    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, os_) as (root, lease):
        restore_policy(
            root, lease, os_, bkp_pol, store_id=store_id, now=clock.now(), migrations=KERNEL_POLICY_MIGRATIONS
        )

    rt2 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        # Must NEVER invent synthetic attempt=2 rows in skill_review_invocations!
        assert rt2.policy._db.execute(
            "SELECT COUNT(*) FROM skill_review_invocations WHERE attempt > 1"
        ).fetchone()[0] == 0
        assert [r.attempt for r in rt2.policy.list_skill_review_invocation_attempts(j_col)] == [1]
        assert [r.attempt for r in rt2.policy.list_skill_review_invocation_attempts(j_roll)] == [1]
        r_roll = rt2.policy.read_skill_review_invocation(j_roll, 1)
        assert r_roll is not None and r_roll.invocation_id == inv_roll and r_roll.utc_day == "2026-12-08"
        assert r_roll.cost_usd == "0.15"
        q_r1 = rt2.policy.read_skill_review_quota_status(owner_id="dan", repo_id="repo-1", utc_day="2026-12-07")
        q_r2 = rt2.policy.read_skill_review_quota_status(owner_id="dan", repo_id="repo-2", utc_day="2026-12-08")
        assert q_r1.used_today == 1 and q_r1.locked is True
        assert q_r2.used_today == 1 and q_r2.locked is True
    finally:
        rt2.close()


def test_c2r2_f4_terminal_retry_checks_settlement_json_and_rejects_succeeded_on_cancelled(trusted_tmp: Path) -> None:
    """Stage-2 R2 #4: terminal retry checks settlement_json & never matches SUCCEEDED onto plain cancelled/discarded."""
    from superbrain.application.jobs import JobService
    from superbrain.storage.idempotency import StagedKernelStore

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2r2-f4"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2r2-f4")
    try:
        cred, ws, s1, t1, seg1, rcpt = _seed_review_workspace(rt, clock, trusted_tmp / "sp4-c2r2-f4-chk1")
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=s1,
            task_id=t1, segment_id=seg1, stream="s-f4", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        fp = _make_live_fingerprint(rcpt)
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        adm1 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t1, session_ref=s1, principal=cred.principal,
        )
        assert adm1.admitted and adm1.job_id is not None
        ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
        jsvc = JobService(ks, ks, rt.policy, clock, writer_epoch=rt.lease.epoch, accounting=rt.policy)
        lease1 = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
        assert lease1 is not None and lease1.job_id == adm1.job_id
        jsvc.start(lease1)
        svc.finish_discarded(
            job_id=adm1.job_id, reason="parse_error", invocation_spawned=True, lease=lease1, cost_usd="0.11"
        )

        # 1) Normal retry with DIFFERENT settlement_json cost MUST raise REVISION_CONFLICT
        with pytest.raises(BrainError) as exc_diff_cost:
            ks.transact(
                lambda tx: svc._review_store.tx_finish_review_window(
                    tx,
                    job_id=adm1.job_id,
                    window_status="discarded",
                    job_state=JobState.CANCELLED,
                    terminal_reason="parse_error",
                    expected_writer_epoch=rt.lease.epoch,
                    expected_lease=lease1,
                    spawned=True,
                    counted=True,
                    cost_usd="0.99",
                    now=clock.now(),
                )
            )
        assert exc_diff_cost.value.code is ErrorCode.REVISION_CONFLICT

        # 2) SUCCEEDED replayed on an independently discarded window with identical attempt/spawned/counted/cost
        #    MUST raise REVISION_CONFLICT!
        with pytest.raises(BrainError) as exc_wrong_succ:
            ks.transact(
                lambda tx: svc._review_store.tx_finish_review_window(
                    tx,
                    job_id=adm1.job_id,
                    window_status="succeeded_no_candidate",
                    job_state=JobState.SUCCEEDED,
                    expected_writer_epoch=rt.lease.epoch,
                    expected_lease=lease1,
                    spawned=True,
                    counted=True,
                    cost_usd="0.11",
                    now=clock.now(),
                )
            )
        assert exc_wrong_succ.value.code is ErrorCode.REVISION_CONFLICT
    finally:
        rt.close()


def test_c2r2_f5_completion_retry_does_not_regress_late_usage_policy_cost(trusted_tmp: Path) -> None:
    """Stage-2 R2 #5: completion retry / reconcile must never downgrade concrete late-usage policy cost."""
    from superbrain.application.jobs import JobService
    from superbrain.storage.idempotency import StagedKernelStore

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2r2-f5"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2r2-f5")
    try:
        cred, ws, s1, t1, seg1, rcpt = _seed_review_workspace(rt, clock, trusted_tmp / "sp4-c2r2-f5-chk")
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=s1,
            task_id=t1, segment_id=seg1, stream="s-f5", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        fp = _make_live_fingerprint(rcpt)
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        adm = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t1, session_ref=s1, principal=cred.principal,
        )
        assert adm.admitted and adm.job_id is not None
        ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
        jsvc = JobService(ks, ks, rt.policy, clock, writer_epoch=rt.lease.epoch, accounting=rt.policy)
        lease = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
        assert lease is not None
        jsvc.start(lease)
        prov_id = svc.reserve_provider_invocation(lease, max_amount="0.5")

        # Finish with unknown cost, then record concrete late usage 0.42
        svc.finish_discarded(
            job_id=adm.job_id, reason="timeout", invocation_spawned=True, lease=lease, cost_usd="unknown"
        )
        rev_inv_id = rt.policy.read_skill_review_invocation_id(adm.job_id, 1)
        assert rev_inv_id is not None
        svc.record_late_usage(provider_invocation_id=prov_id, review_invocation_id=rev_inv_id, cost_usd="0.42")

        # Simulate stale older completion retry / settle attempt with older cost 0.12
        from superbrain.application import _skill_review_lifecycle as slife

        slife._settle_provider_and_policy_attempt(
            review_store=svc._review_store,
            policy=rt.policy,
            job_svc=jsvc,
            job_id=adm.job_id,
            target_attempt=1,
            spawned=True,
            counted=True,
            cost_usd="0.12",
            now=clock.now(),
        )
        rec = rt.policy.read_skill_review_invocation(adm.job_id, 1)
        assert rec is not None and rec.state == "settled" and rec.cost_usd == "0.42"

        # Direct PolicyStore settlement with older cost MUST also preserve settled concrete cost
        rt.policy.settle_skill_review_invocation(
            invocation_id=rev_inv_id, spawned=True, counted=True, cost_usd="0.12", now=clock.now()
        )
        rec_dir = rt.policy.read_skill_review_invocation(adm.job_id, 1)
        assert rec_dir is not None and rec_dir.state == "settled" and rec_dir.cost_usd == "0.42"

        # Crash between store.db late usage ('0.42') and policy.db settlement -> _settle restores '0.42' over '0.12'
        rt.policy._db.execute(
            "UPDATE skill_review_invocations SET state = 'outcome_unknown', cost_usd = 'unknown' "
            "WHERE invocation_id = ?",
            (rev_inv_id,),
        )
        rt.policy._db.commit()
        slife._settle_provider_and_policy_attempt(
            review_store=svc._review_store,
            policy=rt.policy,
            job_svc=jsvc,
            job_id=adm.job_id,
            target_attempt=1,
            spawned=True,
            counted=True,
            cost_usd="0.12",
            now=clock.now(),
        )
        rec_sync = rt.policy.read_skill_review_invocation(adm.job_id, 1)
        assert rec_sync is not None and rec_sync.state == "settled" and rec_sync.cost_usd == "0.42"
    finally:
        rt.close()


def test_c2r2_f6_direct_service_conflict_enforces_kind_scope_digest_and_reused_terminal(trusted_tmp: Path) -> None:
    """Stage-2 R2 #6: direct REVISION_CONFLICT enforces kind/scope/digest & handles reused_terminal."""
    from superbrain.core.kernel import JobSpec
    from superbrain.storage.idempotency import StagedKernelStore

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2r2-f6"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2r2-f6")
    try:
        cred, ws, s1, t1, seg1, rcpt = _seed_review_workspace(rt, clock, trusted_tmp / "sp4-c2r2-f6-chk")
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=s1,
            task_id=t1, segment_id=seg1, stream="s-f6-1", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        fp = _make_live_fingerprint(rcpt)

        # Case A: Concurrent close into discarded same-window between pre-flight and tx_admit_review_window
        svc_race_term = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        orig_stage = svc_race_term._blob_stager.stage_blob
        raced_job_id: list[str] = []

        def _stage_then_close_concurrently(data: bytes) -> None:
            orig_stage(data)
            if not raced_job_id and b"skill_review_job_v1" in data:
                conc_svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
                adm_c = conc_svc.trigger_post_session_review(
                    owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                    task_id=t1, session_ref=s1, principal=cred.principal,
                )
                assert adm_c.admitted and adm_c.job_id is not None
                raced_job_id.append(adm_c.job_id)
                conc_svc.finish_discarded(job_id=adm_c.job_id, reason="parse_error", invocation_spawned=False)
                orig_stage(data)

        svc_race_term._blob_stager.stage_blob = _stage_then_close_concurrently
        res_term = svc_race_term.admit_manual_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t1, session_ref=s1, principal=cred.principal,
        )
        assert res_term.admitted is False and res_term.status == "reused_terminal"
        assert res_term.job_id == raced_job_id[0]

        # Case B: Concurrent wrong-kind job injected into active slot before tx_admit_review_window -> MUST fail closed!
        cred2, ws2, s2, t2, seg2, _ = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-c2r2-f6-chk2", alias="repo-sp4-b", raw_sid="RAW-F6-2"
        )
        _record_exposed_event(
            rt, clock, repo_id=ws2.repo_id, checkout_id=ws2.checkout_id,
            principal_id=cred2.principal.principal_id, session_ref=s2,
            task_id=t2, segment_id=seg2, stream="s-f6-2", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        svc_bad = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        orig_stage2 = svc_bad._blob_stager.stage_blob
        bad_injected: list[bool] = []

        def _stage_then_inject_wrong_kind(data: bytes) -> None:
            orig_stage2(data)
            if not bad_injected and b"skill_review_job_v1" in data:
                bad_injected.append(True)
                other_spec = JobSpec(
                    kind="skill_submit", owner_id=cred2.principal.owner_id, payload=b"{}",
                    repo_id=ws2.repo_id, checkout_id=ws2.checkout_id,
                )
                ks_other = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
                ks_other.stage_blob(other_spec.payload)
                from superbrain.application.jobs import JobService

                j_other = JobService(ks_other, ks_other, rt.policy, clock, writer_epoch=rt.lease.epoch)
                jref = ks_other.transact(lambda tx: j_other.enqueue(tx, other_spec))
                rt.store._db.execute(
                    "INSERT INTO skill_review_slots (task_id, owner_id, repo_id, checkout_id, session_ref, "
                    "principal_id, active_job_id, active_window_no, active_window_digest, last_window_no, "
                    "last_window_event_refs_json, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'd', 0, '[]', ?)",
                    (
                        t2, cred2.principal.owner_id, ws2.repo_id, ws2.checkout_id,
                        s2, cred2.principal.principal_id, jref.job_id, "2026-12-07T10:00:00Z",
                    ),
                )
                rt.store._db.commit()
                orig_stage2(data)

        svc_bad._blob_stager.stage_blob = _stage_then_inject_wrong_kind
        with pytest.raises(BrainError) as exc_bad:
            svc_bad.admit_manual_review(
                owner_id=cred2.principal.owner_id, repo_id=ws2.repo_id, checkout_id=ws2.checkout_id,
                task_id=t2, session_ref=s2, principal=cred2.principal,
            )
        assert exc_bad.value.code is ErrorCode.REVISION_CONFLICT
    finally:
        rt.close()


def test_c2r3_f1_crash_between_policy_rollover_and_store_reserve_restores_d1(trusted_tmp: Path) -> None:
    """Stage-2 R3 #1: crash between policy rollover (D1->D2) & store reserve recovers D1 via reconciliation."""
    from superbrain.application.jobs import JobService
    from superbrain.storage.idempotency import StagedKernelStore

    clock = FakeClock(dt.datetime(2026, 12, 7, 23, 55, 0, tzinfo=dt.UTC))
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2r3-f1"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2r3-f1")
    try:
        store_id = rt.store.store_id
        cred, ws, sref1, task1, seg1, rcpt = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-c2r3-f1-chk", cap=1
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sref1,
            task_id=task1, segment_id=seg1, stream="s-r3f1", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        fp = _make_live_fingerprint(rcpt)
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        adm1 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task1, session_ref=sref1, principal=cred.principal,
        )
        assert adm1.admitted and adm1.job_id is not None

        # Cross UTC midnight to D2 and simulate process SIGKILL right after policy rollover D1->D2
        # before store.db job_svc.reserve_invocation runs!
        clock.advance(dt.timedelta(minutes=15))
        ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
        jsvc = JobService(ks, ks, rt.policy, clock, writer_epoch=rt.lease.epoch, accounting=rt.policy)
        lease1 = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
        assert lease1 is not None
        jsvc.start(lease1)
        rt.policy.reserve_skill_review_invocation(
            invocation_id=new_id(),
            job_id=adm1.job_id,
            attempt=1,
            task_id=task1,
            owner_id=cred.principal.owner_id,
            repo_id=ws.repo_id,
            utc_day="2026-12-08",
            writer_epoch=rt.lease.epoch,
            now=clock.now(),
        )
    finally:
        rt.close()

    # Reopen on D2 -> daemon startup reconciliation MUST restore D1 cleanly because store.db has 0 ProviderInvocation!
    rt2 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        from superbrain.composition._daemon_handoff_factory import (
            reconcile_skill_review_for_runtime,
        )

        assert reconcile_skill_review_for_runtime(rt=rt2, clock=clock) == 2
        rec = rt2.policy.read_skill_review_invocation(adm1.job_id, 1)
        assert rec is not None and rec.utc_day == "2026-12-07"
        assert rt2.policy.read_skill_review_quota_status(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, utc_day="2026-12-08"
        ).used_today == 0
    finally:
        rt2.close()


def test_c2r3_f2_restore_rejects_equal_ambiguous_null_bindings(trusted_tmp: Path) -> None:
    """Stage-2 R3 #2: equal unresolved NULL bindings across live and snapshot fail closed to history_unknown."""
    import shutil

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_b = trusted_tmp / "sp4-c2r3-f2-b"
    root_a = trusted_tmp / "sp4-c2r3-f2-a"

    rt_init = open_kernel_job_runtime(root_b, os_, role="sp4-c2r3-f2")
    try:
        store_id = rt_init.store.store_id
        chk = trusted_tmp / "sp4-c2r3-f2-chk"
        chk.mkdir(parents=True, exist_ok=True)
        cred = seed_principal_and_credential(
            rt_init.policy, owner_id="dan", harness_id="claude-code", machine_id="mach-1"
        )
        ws = register_workspace_direct(
            rt_init, clock, cred.principal, alias="repo-sp4", checkout_dir=chk,
            remote="https://github.example/dan/repo-sp4.git",
        )
        sessions = SessionStore(rt_init.store, rt_init.policy)
        s1 = sessions.bind_session(
            principal_id=cred.principal.principal_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            harness_id="claude-code", raw_session_id="RAW-R3F2-1", now=clock.now(),
        )
        s2 = sessions.bind_session(
            principal_id=cred.principal.principal_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            harness_id="claude-code", raw_session_id="RAW-R3F2-2", now=clock.now(),
        )
        t_zero = f"task-r3f2-zero-{new_id()[:6]}"
        t_two = f"task-r3f2-two-{new_id()[:6]}"
        ts = "2026-12-07T10:00:00Z"
        for tid in (t_zero, t_two):
            rt_init.store._db.execute(
                "INSERT INTO tasks (task_id, owner_id, repo_id, checkout_id, task_state, task_state_source, "
                "holder_session_ref, holder_principal, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, 'open', 'local', NULL, NULL, ?, ?)",
                (tid, cred.principal.owner_id, ws.repo_id, ws.checkout_id, ts, ts),
            )
        for idx, sref in enumerate((s1.session_ref, s2.session_ref), start=1):
            sessions.record_session_event(
                session_ref=sref, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                task_id=t_two, producer_stream=f"str-{idx}",
                event=CaptureEventRecord(
                    event_id=f"evt-amb-{idx}", producer_stream=f"str-{idx}", sequence=1, harness_id="claude-code",
                    kind="tool_call", recorded_at=ts, payload={"ok": True}, session_ref=sref,
                ),
                now=clock.now(),
            )
        rt_init.store._db.commit()
    finally:
        rt_init.close()

    shutil.copytree(root_b, root_a)
    rt_b = reopen_kernel_job_runtime(root_b, store_id, os_)
    try:
        bkp = create_store_backup(rt_b.store, os_, clock.now())
    finally:
        rt_b.close()

    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_a, os_) as (root, lease):
        pol = PolicyStore.open(root, lease, os_, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(root, lease, os_, bkp, pol, clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
        finally:
            pol.close()

    rt_after = reopen_kernel_job_runtime(root_a, store_id, os_)
    try:
        for tid in (t_zero, t_two):
            m = rt_after.store._db.execute(
                "SELECT marker_kind FROM skill_review_markers WHERE task_id = ?", (tid,)
            ).fetchone()
            assert m is not None and m[0] == "history_unknown", f"expected history_unknown for {tid}, got {m}"
    finally:
        rt_after.close()


def test_c2r3_f3_policy_restore_distinct_invocation_id_records_collision(trusted_tmp: Path) -> None:
    """Stage-2 R3 #3: distinct invocation_id on matching (job_id, attempt, scope) records collision & locks."""
    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2r3-f3"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2r3-f3")
    try:
        store_id = rt.policy.store_id
        rt.policy.set_skill_review_quota_config(owner_id="dan", repo_id="repo-1", enabled=True, max_reviews_per_day=10)
        j1 = new_id()
        inv_a = new_id()
        inv_b = new_id()
        rt.policy.reserve_skill_review_invocation(
            invocation_id=inv_a, job_id=j1, attempt=1, task_id="t1",
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-07", writer_epoch=1, now=clock.now(),
        )
        bkp = create_policy_backup(rt.policy, os_, clock.now())

        rt.policy._db.execute(
            "UPDATE skill_review_invocations SET invocation_id = ?, state = 'settled', spawned = 1, "
            "counted = 1, cost_usd = '0.21' WHERE invocation_id = ?",
            (inv_b, inv_a),
        )
        rt.policy._db.commit()
    finally:
        rt.close()

    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, os_) as (root, lease):
        restore_policy(
            root, lease, os_, bkp, store_id=store_id, now=clock.now(), migrations=KERNEL_POLICY_MIGRATIONS
        )

    rt2 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        rec = rt2.policy.read_skill_review_invocation(j1, 1)
        assert rec is not None and rec.invocation_id == inv_a
        conf = rt2.policy._db.execute(
            "SELECT orig_invocation_id, cost_usd FROM skill_review_restore_conflicts WHERE job_id = ?", (j1,)
        ).fetchone()
        assert conf is not None and conf[0] == inv_b and conf[1] == "0.21"
        st = rt2.policy.read_skill_review_quota_status(owner_id="dan", repo_id="repo-1", utc_day="2026-12-07")
        assert st.locked is True and st.used_today == 2
    finally:
        rt2.close()


def test_c2r3_f4_repeated_restores_dedup_conflicts_without_double_counting(trusted_tmp: Path) -> None:
    """Stage-2 R3 #4: chained restores deduplicate conflicts by canonical identity & cross-table overlap."""
    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2r3-f4"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2r3-f4")
    try:
        store_id = rt.policy.store_id
        for r in ("repo-1", "repo-2"):
            rt.policy.set_skill_review_quota_config(owner_id="dan", repo_id=r, enabled=True, max_reviews_per_day=10)
        j_col = new_id()
        inv_snap = new_id()
        inv_live = new_id()
        rt.policy.reserve_skill_review_invocation(
            invocation_id=inv_snap, job_id=j_col, attempt=1, task_id="t-s",
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-07", writer_epoch=1, now=clock.now(),
        )
        rt.policy.settle_skill_review_invocation(
            invocation_id=inv_snap, spawned=True, counted=True, cost_usd="0.04", now=clock.now(),
        )
        bkp = create_policy_backup(rt.policy, os_, clock.now())

        # Live collides on j_col across repo/day/inv_id
        rt.policy._db.execute(
            "UPDATE skill_review_invocations SET invocation_id = ?, repo_id = 'repo-2', utc_day = '2026-12-08', "
            "task_id = 't-l', state = 'settled', spawned = 1, counted = 1, cost_usd = '0.19' WHERE job_id = ?",
            (inv_live, j_col),
        )
        rt.policy._db.commit()
    finally:
        rt.close()

    # Restore same backup TWICE (second restore sees live_conflicts containing inv_live),
    # then restore a post-restore backup carrying inv_live in conflicts onto conflict-bearing live!
    for _step in range(2):
        clock.advance(dt.timedelta(seconds=5))
        with maintenance_lease(root_path, os_) as (root, lease):
            restore_policy(
                root, lease, os_, bkp, store_id=store_id, now=clock.now(), migrations=KERNEL_POLICY_MIGRATIONS
            )

    rt_mid = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        bkp_with_conf = create_policy_backup(rt_mid.policy, os_, clock.now())
    finally:
        rt_mid.close()
    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, os_) as (root, lease):
        restore_policy(
            root, lease, os_, bkp_with_conf, store_id=store_id, now=clock.now(), migrations=KERNEL_POLICY_MIGRATIONS
        )

    rt2 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        assert rt2.policy._db.execute(
            "SELECT COUNT(*) FROM skill_review_restore_conflicts WHERE orig_invocation_id = ?", (inv_live,)
        ).fetchone()[0] == 1
        assert rt2.policy.read_skill_review_quota_status(
            owner_id="dan", repo_id="repo-2", utc_day="2026-12-08"
        ).used_today == 1

        # Also create backup holding inv_live as canonical, restore bkp (so live holds inv_live in conflicts),
        # then restore bkp_canon onto conflict-bearing live -> MUST deduplicate to used_today == 1!
        root_canon = trusted_tmp / "sp4-c2r3-f4-canon"
        rt_canon = open_kernel_job_runtime(root_canon, os_, role="sp4-c2r3-f4-c")
        try:
            bkp_canon_sid = rt_canon.policy.store_id
            rt_canon.policy.set_skill_review_quota_config(
                owner_id="dan", repo_id="repo-2", enabled=True, max_reviews_per_day=10
            )
            rt_canon.policy.reserve_skill_review_invocation(
                invocation_id=inv_live, job_id=j_col, attempt=1, task_id="t-l",
                owner_id="dan", repo_id="repo-2", utc_day="2026-12-08", writer_epoch=2, now=clock.now(),
            )
            rt_canon.policy.settle_skill_review_invocation(
                invocation_id=inv_live, spawned=True, counted=True, cost_usd="0.19", now=clock.now(),
            )
            bkp_canon = create_policy_backup(rt_canon.policy, os_, clock.now())
        finally:
            rt_canon.close()
    finally:
        rt2.close()

    rt2b = reopen_kernel_job_runtime(root_path, store_id, os_)
    conf_rows = rt2b.policy._db.execute("SELECT * FROM skill_review_restore_conflicts").fetchall()
    rt2b.close()
    rt_c2 = reopen_kernel_job_runtime(root_canon, bkp_canon_sid, os_)
    try:
        for cr in conf_rows:
            rt_c2.policy._db.execute(
                "INSERT OR IGNORE INTO skill_review_restore_conflicts VALUES "
                "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                cr,
            )
        rt_c2.policy._db.commit()
    finally:
        rt_c2.close()
    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_canon, os_) as (root_c, lease_c):
        restore_policy(
            root_c,
            lease_c,
            os_,
            bkp_canon,
            store_id=bkp_canon_sid,
            now=clock.now(),
            migrations=KERNEL_POLICY_MIGRATIONS,
        )
    rt3 = reopen_kernel_job_runtime(root_canon, bkp_canon_sid, os_)
    try:
        assert rt3.policy.read_skill_review_quota_status(
            owner_id="dan", repo_id="repo-2", utc_day="2026-12-08"
        ).used_today == 1
        assert rt3.policy._db.execute(
            "SELECT COUNT(*) FROM skill_review_restore_conflicts WHERE orig_invocation_id = ?", (inv_live,)
        ).fetchone()[0] == 0
    finally:
        rt3.close()


def test_c2r3_f5_conflict_resolver_checks_marker_kind_scope_and_terminal_job_state(trusted_tmp: Path) -> None:
    """Stage-2 R3 #5: conflict resolver verifies full marker kind/scope/digest & terminal job state."""
    from superbrain.application import _skill_review_preflight as spreflight
    from superbrain.core.kernel import JobOutcome, JobSpec
    from superbrain.storage.idempotency import StagedKernelStore

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2r3-f5"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2r3-f5")
    try:
        cred, ws, s1, t1, seg1, rcpt = _seed_review_workspace(rt, clock, trusted_tmp / "sp4-c2r3-f5-chk1")
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=s1,
            task_id=t1, segment_id=seg1, stream="s-r3f5-1", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        fp = _make_live_fingerprint(rcpt)
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)

        # Case A: Marker points to a SUCCEEDED job whose kind != 'skill_review' -> NEVER already_succeeded!
        from superbrain.application.jobs import JobService

        jsvc = JobService(ks, ks, rt.policy, clock, writer_epoch=rt.lease.epoch)
        other_spec = JobSpec(
            kind="skill_submit", owner_id=cred.principal.owner_id, payload=b"{}",
            repo_id=ws.repo_id, checkout_id=ws.checkout_id,
        )
        ks.stage_blob(other_spec.payload)
        j_other = ks.transact(lambda tx: jsvc.enqueue(tx, other_spec))
        lease_o = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_submit",))
        assert lease_o is not None
        jsvc.start(lease_o)
        jsvc.complete(lease_o, JobOutcome.success())
        rt.store._db.execute(
            "INSERT INTO skill_review_windows (job_id, task_id, window_no, owner_id, repo_id, checkout_id, "
            "session_ref, principal_id, trigger_source, source_window_digest, event_refs_json, "
            "request_payload_digest, status, created_at, updated_at) "
            "VALUES (?, ?, 1, ?, ?, ?, ?, ?, 'auto', 'sha256:bad', '[]', 'sha256:req', "
            "'succeeded_no_candidate', '2026-12-07T10:00:00Z', '2026-12-07T10:00:00Z')",
            (j_other.job_id, t1, cred.principal.owner_id, ws.repo_id, ws.checkout_id, s1, cred.principal.principal_id),
        )
        rt.store._db.execute(
            "INSERT INTO skill_review_markers (task_id, owner_id, repo_id, checkout_id, session_ref, "
            "principal_id, marker_kind, job_id, source_window_digest, restore_epoch, recorded_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'succeeded_no_candidate', ?, 'sha256:bad', 0, '2026-12-07T10:00:00Z')",
            (t1, cred.principal.owner_id, ws.repo_id, ws.checkout_id, s1, cred.principal.principal_id, j_other.job_id),
        )
        rt.store._db.commit()
        binding1 = svc._review_store.resolve_task_session_binding(task_id=t1)
        assert binding1 is not None
        res_a = ks.transact(
            lambda tx: spreflight.resolve_admission_revision_conflict(
                svc._review_store, tx, trigger_source="manual",
                owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                task_id=t1, binding=binding1, win_digest="sha256:bad",
            )
        )
        assert res_a is not None and res_a.status == "result_lost"

        # Case B: slot.last_terminal_job_id points to a job still in active RUNNING state -> NEVER reused_terminal!
        cred2, ws2, s2, t2, seg2, _ = _seed_review_workspace(
            rt, clock, trusted_tmp / "sp4-c2r3-f5-chk2", alias="repo-r3f5-2", raw_sid="RAW-R3F5-2"
        )
        _record_exposed_event(
            rt, clock, repo_id=ws2.repo_id, checkout_id=ws2.checkout_id,
            principal_id=cred2.principal.principal_id, session_ref=s2,
            task_id=t2, segment_id=seg2, stream="s-r3f5-2", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        adm2 = svc.trigger_post_session_review(
            owner_id=cred2.principal.owner_id, repo_id=ws2.repo_id, checkout_id=ws2.checkout_id,
            task_id=t2, session_ref=s2, principal=cred2.principal,
        )
        assert adm2.admitted and adm2.job_id is not None
        l2 = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
        assert l2 is not None and l2.job_id == adm2.job_id
        jsvc.start(l2)
        binding2 = svc._review_store.resolve_task_session_binding(task_id=t2)
        assert binding2 is not None
        win2 = svc._review_store.read_window_by_job(adm2.job_id)
        assert win2 is not None
        # Point last_terminal_job_id at running adm2.job_id: mismatched window status, then matching 'discarded'
        rt.store._db.execute(
            "UPDATE skill_review_slots SET active_job_id = NULL, last_window_no = 1, "
            "last_terminal_outcome = 'discarded', last_terminal_job_id = ? WHERE task_id = ?",
            (adm2.job_id, t2),
        )
        rt.store._db.commit()
        res_b = ks.transact(
            lambda tx: spreflight.resolve_admission_revision_conflict(
                svc._review_store, tx, trigger_source="manual",
                owner_id=cred2.principal.owner_id, repo_id=ws2.repo_id, checkout_id=ws2.checkout_id,
                task_id=t2, binding=binding2, win_digest=win2.source_window_digest,
            )
        )
        assert res_b is None
        rt.store._db.execute(
            "UPDATE skill_review_windows SET status = 'discarded' WHERE job_id = ?", (adm2.job_id,)
        )
        rt.store._db.commit()
        res_b2 = ks.transact(
            lambda tx: spreflight.resolve_admission_revision_conflict(
                svc._review_store, tx, trigger_source="manual",
                owner_id=cred2.principal.owner_id, repo_id=ws2.repo_id, checkout_id=ws2.checkout_id,
                task_id=t2, binding=binding2, win_digest=win2.source_window_digest,
            )
        )
        assert res_b2 is None
    finally:
        rt.close()


def test_c2r4_f1_restore_conflict_cleanup_checks_task_day_and_merges_stronger_usage(trusted_tmp: Path) -> None:
    """Stage-2 R4 #1: restore dedup checks full 7-tuple (task_id, utc_day) & merges stronger conflict evidence."""
    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2r4-f1"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2r4-f1")
    try:
        store_id = rt.policy.store_id
        rt.policy.set_skill_review_quota_config(owner_id="dan", repo_id="repo-1", enabled=True, max_reviews_per_day=10)
        j1, inv1 = new_id(), new_id()
        j2, inv2 = new_id(), new_id()
        rt.policy.reserve_skill_review_invocation(
            invocation_id=inv1, job_id=j1, attempt=1, task_id="t-snap",
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-07", writer_epoch=1, now=clock.now(),
        )
        rt.policy.settle_skill_review_invocation(
            invocation_id=inv1, spawned=True, counted=True, cost_usd="0.05", now=clock.now(),
        )
        rt.policy.reserve_skill_review_invocation(
            invocation_id=inv2, job_id=j2, attempt=1, task_id="t2",
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-07", writer_epoch=1, now=clock.now(),
        )
        j3, inv3 = new_id(), new_id()
        rt.policy._db.execute(
            "INSERT INTO skill_review_restore_conflicts "
            "(conflict_id, orig_invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day, "
            "writer_epoch, state, counted, spawned, cost_usd, reserved_at, settled_at, conflict_reason) "
            "VALUES (?, ?, ?, 1, 't-pre-bkp', 'dan', 'repo-1', '2026-12-06', 1, 'settled', 1, 1, '0.11', "
            "'2026-12-06T08:00:00Z', '2026-12-06T08:01:00Z', 'key_or_id_collision')",
            (new_id(), inv3, j3),
        )
        rt.policy._db.commit()
        bkp = create_policy_backup(rt.policy, os_, clock.now())

        # Live has:
        # 1a) Conflict matching inv1 EXCEPT ONLY utc_day='2026-12-08' (same task_id='t-snap')
        # 1b) Conflict matching inv1 EXCEPT ONLY task_id='t-other' (same utc_day='2026-12-07')
        # 2) Conflict matching EXACT 7-tuple of inv2 with STRONGER settled cost '0.27' (snapshot inv2 was reserved)
        rt.policy._db.execute(
            "INSERT INTO skill_review_restore_conflicts "
            "(conflict_id, orig_invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day, "
            "writer_epoch, state, counted, spawned, cost_usd, reserved_at, settled_at, conflict_reason) "
            "VALUES (?, ?, ?, 1, 't-snap', 'dan', 'repo-1', '2026-12-08', 2, 'settled', 1, 1, '0.18', "
            "'2026-12-08T01:00:00Z', '2026-12-08T01:01:00Z', 'key_or_id_collision')",
            (new_id(), inv1, j1),
        )
        rt.policy._db.execute(
            "INSERT INTO skill_review_restore_conflicts "
            "(conflict_id, orig_invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day, "
            "writer_epoch, state, counted, spawned, cost_usd, reserved_at, settled_at, conflict_reason) "
            "VALUES (?, ?, ?, 1, 't-other', 'dan', 'repo-1', '2026-12-07', 2, 'settled', 1, 1, '0.14', "
            "'2026-12-07T02:00:00Z', '2026-12-07T02:01:00Z', 'key_or_id_collision')",
            (new_id(), inv1, j1),
        )
        rt.policy._db.execute(
            "INSERT INTO skill_review_restore_conflicts "
            "(conflict_id, orig_invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day, "
            "writer_epoch, state, counted, spawned, cost_usd, reserved_at, settled_at, conflict_reason) "
            "VALUES (?, ?, ?, 1, 't2', 'dan', 'repo-1', '2026-12-07', 2, 'settled', 1, 1, '0.27', "
            "'2026-12-07T10:00:00Z', '2026-12-07T10:01:00Z', 'key_or_id_collision')",
            (new_id(), inv2, j2),
        )
        rt.policy._db.commit()
    finally:
        rt.close()

    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, os_) as (root, lease):
        restore_policy(
            root, lease, os_, bkp, store_id=store_id, now=clock.now(), migrations=KERNEL_POLICY_MIGRATIONS
        )

    rt2 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        # Pre-backup staged conflict ('2026-12-06'), utc_day-only mismatch ('2026-12-08'),
        # AND task_id-only mismatch ('2026-12-07' +2+1=3) MUST ALL be preserved!
        assert rt2.policy.read_skill_review_quota_status(
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-06"
        ).used_today == 1
        assert rt2.policy.read_skill_review_quota_status(
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-08"
        ).used_today == 1
        assert rt2.policy.read_skill_review_quota_status(
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-07"
        ).used_today == 3
        # Same 7-tuple conflict MUST merge its stronger cost '0.27' & settled state into canonical inv2!
        rec2 = rt2.policy.read_skill_review_invocation(j2, 1)
        assert rec2 is not None and rec2.state == "settled" and rec2.spawned is True and rec2.cost_usd == "0.27"
    finally:
        rt2.close()


def test_c2r4_f2_marker_and_slot_reuse_verify_window_task_id(trusted_tmp: Path) -> None:
    """Stage-2 R4 #2: marker intactness, active slot reuse, & terminal slot reuse reject cross-task windows."""
    from superbrain.application import _skill_review_preflight as spreflight
    from superbrain.storage.idempotency import StagedKernelStore

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2r4-f2"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2r4-f2")
    try:
        cred, ws, s1, t1, seg1, rcpt = _seed_review_workspace(rt, clock, trusted_tmp / "sp4-c2r4-f2-chk")
        # Create second task t2 sharing the EXACT same ended session & scope (s1, owner, repo, checkout, principal)
        sessions = SessionStore(rt.store, rt.policy)
        t2 = f"task-r4f2-b-{new_id()[:6]}"
        sessions.ensure_task_handoff(
            task_id=t2, repo_id=ws.repo_id, checkout_id=ws.checkout_id, session_ref=s1, now=clock.now()
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=s1,
            task_id=t1, segment_id=seg1, stream="s-r4f2-1", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=s1,
            task_id=t2, segment_id=seg1, stream="s-r4f2-2", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        fp = _make_live_fingerprint(rcpt)
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)

        # Finish t2 cleanly (succeeded_no_candidate), then inject marker on t1 pointing to t2's job_id
        adm2 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t2, session_ref=s1, principal=cred.principal,
        )
        assert adm2.admitted and adm2.job_id is not None
        svc.finish_no_candidate(job_id=adm2.job_id)
        win2 = svc._review_store.read_window_by_job(adm2.job_id)
        assert win2 is not None
        rt.store._db.execute(
            "INSERT INTO skill_review_markers (task_id, owner_id, repo_id, checkout_id, session_ref, "
            "principal_id, marker_kind, job_id, source_window_digest, restore_epoch, recorded_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'succeeded_no_candidate', ?, ?, 0, '2026-12-07T10:00:00Z')",
            (
                t1, cred.principal.owner_id, ws.repo_id, ws.checkout_id, s1,
                cred.principal.principal_id, adm2.job_id, win2.source_window_digest,
            ),
        )
        rt.store._db.commit()
        b1 = svc._review_store.resolve_task_session_binding(task_id=t1)
        assert b1 is not None
        res_m = ks.transact(
            lambda tx: spreflight.resolve_admission_revision_conflict(
                svc._review_store, tx, trigger_source="manual",
                owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                task_id=t1, binding=b1, win_digest=win2.source_window_digest,
            )
        )
        assert res_m is not None and res_m.status == "result_lost"

        # Now clear marker on t1 & test terminal slot pointing to t2's discarded window, then active t2 window
        rt.store._db.execute("DELETE FROM skill_review_markers WHERE task_id = ?", (t1,))
        t3 = f"task-r4f2-c-{new_id()[:6]}"
        sessions.ensure_task_handoff(
            task_id=t3, repo_id=ws.repo_id, checkout_id=ws.checkout_id, session_ref=s1, now=clock.now()
        )
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=s1,
            task_id=t3, segment_id=seg1, stream="s-r4f2-3", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        adm3 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t3, session_ref=s1, principal=cred.principal,
        )
        assert adm3.admitted and adm3.job_id is not None
        win3 = svc._review_store.read_window_by_job(adm3.job_id)
        assert win3 is not None
        rt.store._db.execute(
            "UPDATE skill_review_slots SET active_job_id = NULL WHERE task_id = ?",
            (t3,),
        )
        rt.store._db.execute(
            "INSERT INTO skill_review_slots (task_id, owner_id, repo_id, checkout_id, session_ref, "
            "principal_id, active_job_id, active_window_no, active_window_digest, last_window_no, "
            "last_window_event_refs_json, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, 0, '[]', ?)",
            (
                t1, cred.principal.owner_id, ws.repo_id, ws.checkout_id, s1,
                cred.principal.principal_id, adm3.job_id, win3.source_window_digest, "2026-12-07T10:00:00Z",
            ),
        )
        rt.store._db.commit()
        res_act = ks.transact(
            lambda tx: spreflight.resolve_admission_revision_conflict(
                svc._review_store, tx, trigger_source="manual",
                owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                task_id=t1, binding=b1, win_digest=win3.source_window_digest,
            )
        )
        assert res_act is None

        rt.store._db.execute("UPDATE skill_review_slots SET active_job_id = NULL WHERE task_id = ?", (t1,))
        rt.store._db.execute("UPDATE skill_review_slots SET active_job_id = ? WHERE task_id = ?", (adm3.job_id, t3))
        rt.store._db.commit()
        svc.finish_discarded(job_id=adm3.job_id, reason="parse_error", invocation_spawned=False)
        rt.store._db.execute(
            "UPDATE skill_review_slots SET active_job_id = NULL, active_window_no = NULL, "
            "active_window_digest = NULL, last_window_no = 1, last_terminal_outcome = 'discarded', "
            "last_terminal_job_id = ? WHERE task_id = ?",
            (adm3.job_id, t1),
        )
        rt.store._db.commit()
        res_term = ks.transact(
            lambda tx: spreflight.resolve_admission_revision_conflict(
                svc._review_store, tx, trigger_source="manual",
                owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                task_id=t1, binding=b1, win_digest=win3.source_window_digest,
            )
        )
        assert res_term is None
    finally:
        rt.close()


def test_c2r4_f3_terminal_slot_rejects_succeeded_job_for_discarded_or_cancelled_slot(trusted_tmp: Path) -> None:
    """Stage-2 R4 #3: discarded/cancelled terminal slot reuse rejects JobState.SUCCEEDED & mismatch."""
    from superbrain.application import _skill_review_preflight as spreflight
    from superbrain.application.jobs import JobService
    from superbrain.core.kernel import JobOutcome
    from superbrain.storage.idempotency import StagedKernelStore

    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2r4-f3"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2r4-f3")
    try:
        cred, ws, s1, t1, seg1, rcpt = _seed_review_workspace(rt, clock, trusted_tmp / "sp4-c2r4-f3-chk")
        _record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=s1,
            task_id=t1, segment_id=seg1, stream="s-r4f3", seq=1,
            payload={"tool": "Edit", "signal": "error_fixed"},
        )
        fp = _make_live_fingerprint(rcpt)
        svc = _build_skill_review_service(rt, clock, rcpt=rcpt, fp=fp)
        ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
        jsvc = JobService(ks, ks, rt.policy, clock, writer_epoch=rt.lease.epoch)

        adm = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=t1, session_ref=s1, principal=cred.principal,
        )
        assert adm.admitted and adm.job_id is not None
        lease = jsvc.lease_next_for_kinds(rt.lease.epoch, clock.now(), ("skill_review",))
        assert lease is not None
        jsvc.start(lease)
        jsvc.complete(lease, JobOutcome.success())
        win = svc._review_store.read_window_by_job(adm.job_id)
        assert win is not None
        b1 = svc._review_store.resolve_task_session_binding(task_id=t1)
        assert b1 is not None

        for outcome in ("discarded", "cancelled"):
            rt.store._db.execute(
                "UPDATE skill_review_windows SET status = ? WHERE job_id = ?", (outcome, adm.job_id)
            )
            rt.store._db.execute(
                "UPDATE skill_review_slots SET active_job_id = NULL, active_window_no = NULL, "
                "active_window_digest = NULL, last_window_no = 1, last_terminal_outcome = ?, "
                "last_terminal_job_id = ? WHERE task_id = ?",
                (outcome, adm.job_id, t1),
            )
            rt.store._db.commit()
            res = ks.transact(
                lambda tx: spreflight.resolve_admission_revision_conflict(
                    svc._review_store, tx, trigger_source="manual",
                    owner_id=cred.principal.owner_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                    task_id=t1, binding=b1, win_digest=win.source_window_digest,
                )
            )
            assert res is None, f"outcome={outcome} accepted JobState.SUCCEEDED!"
    finally:
        rt.close()


def test_c2r5_f1_conflict_upsert_merges_settled_cost_over_outcome_unknown_both_orders(
    trusted_tmp: Path,
) -> None:
    """Stage-2 R5 #1: conflict-row upsert promotes settled concrete cost & settled_at over outcome_unknown."""
    clock = FakeClock(_BASE_TIME)
    os_ = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp4-c2r5-f1"
    rt = open_kernel_job_runtime(root_path, os_, role="sp4-c2r5-f1")
    try:
        store_id = rt.policy.store_id
        rt.policy.set_skill_review_quota_config(owner_id="dan", repo_id="repo-1", enabled=True, max_reviews_per_day=10)
        j_a, inv_a = new_id(), new_id()
        j_b, inv_b = new_id(), new_id()
        j_c, inv_c = new_id(), new_id()

        # Pair C canonical row in backup: outcome_unknown with '0.04' at T=01:00
        rt.policy.reserve_skill_review_invocation(
            invocation_id=inv_c, job_id=j_c, attempt=1, task_id="t-c",
            owner_id="dan", repo_id="repo-1", utc_day="2026-12-07", writer_epoch=1, now=clock.now(),
        )
        rt.policy._db.execute(
            "UPDATE skill_review_invocations SET state = 'outcome_unknown', counted = 1, spawned = 1, "
            "cost_usd = '0.04', settled_at = '2026-12-07T01:00:00Z' WHERE invocation_id = ?",
            (inv_c,),
        )
        # Backup conflict Pair A: outcome_unknown ('0.05', spawned=0, T=01:00)
        rt.policy._db.execute(
            "INSERT INTO skill_review_restore_conflicts "
            "(conflict_id, orig_invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day, "
            "writer_epoch, state, counted, spawned, cost_usd, reserved_at, settled_at, conflict_reason) "
            "VALUES (?, ?, ?, 1, 't-a', 'dan', 'repo-1', '2026-12-07', 1, 'outcome_unknown', 1, 0, '0.05', "
            "'2026-12-07T00:50:00Z', '2026-12-07T01:00:00Z', 'key_or_id_collision')",
            (new_id(), inv_a, j_a),
        )
        # Backup conflict Pair B (reverse): settled ('0.31', spawned=1, T=03:00)
        rt.policy._db.execute(
            "INSERT INTO skill_review_restore_conflicts "
            "(conflict_id, orig_invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day, "
            "writer_epoch, state, counted, spawned, cost_usd, reserved_at, settled_at, conflict_reason) "
            "VALUES (?, ?, ?, 1, 't-b', 'dan', 'repo-1', '2026-12-07', 2, 'settled', 1, 1, '0.31', "
            "'2026-12-07T00:55:00Z', '2026-12-07T03:00:00Z', 'key_or_id_collision')",
            (new_id(), inv_b, j_b),
        )
        rt.policy._db.commit()
        bkp = create_policy_backup(rt.policy, os_, clock.now())

        # Live conflicts merged over backup:
        # - Pair A live: settled ('0.27', spawned=1, T=02:00) -> MUST override outcome_unknown '0.05' & T=01:00
        # - Pair B live: outcome_unknown ('0.09', spawned=0, T=01:30) -> MUST keep backup settled '0.31' & T=03:00
        # - Pair C live conflict: settled ('0.19', spawned=1, T=04:00) -> MUST update canonical settled_at too
        rt.policy._db.execute("DELETE FROM skill_review_restore_conflicts")
        rt.policy._db.execute(
            "INSERT INTO skill_review_restore_conflicts "
            "(conflict_id, orig_invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day, "
            "writer_epoch, state, counted, spawned, cost_usd, reserved_at, settled_at, conflict_reason) "
            "VALUES (?, ?, ?, 1, 't-a', 'dan', 'repo-1', '2026-12-07', 2, 'settled', 1, 1, '0.27', "
            "'2026-12-07T00:50:00Z', '2026-12-07T02:00:00Z', 'key_or_id_collision')",
            (new_id(), inv_a, j_a),
        )
        rt.policy._db.execute(
            "INSERT INTO skill_review_restore_conflicts "
            "(conflict_id, orig_invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day, "
            "writer_epoch, state, counted, spawned, cost_usd, reserved_at, settled_at, conflict_reason) "
            "VALUES (?, ?, ?, 1, 't-b', 'dan', 'repo-1', '2026-12-07', 1, 'outcome_unknown', 1, 0, '0.09', "
            "'2026-12-07T00:55:00Z', '2026-12-07T01:30:00Z', 'key_or_id_collision')",
            (new_id(), inv_b, j_b),
        )
        rt.policy._db.execute(
            "INSERT INTO skill_review_restore_conflicts "
            "(conflict_id, orig_invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day, "
            "writer_epoch, state, counted, spawned, cost_usd, reserved_at, settled_at, conflict_reason) "
            "VALUES (?, ?, ?, 1, 't-c', 'dan', 'repo-1', '2026-12-07', 2, 'settled', 1, 1, '0.19', "
            "'2026-12-07T00:40:00Z', '2026-12-07T04:00:00Z', 'key_or_id_collision')",
            (new_id(), inv_c, j_c),
        )
        rt.policy._db.commit()
    finally:
        rt.close()

    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, os_) as (root, lease):
        restore_policy(
            root, lease, os_, bkp, store_id=store_id, now=clock.now(), migrations=KERNEL_POLICY_MIGRATIONS
        )

    rt2 = reopen_kernel_job_runtime(root_path, store_id, os_)
    try:
        row_a = rt2.policy._db.execute(
            "SELECT state, counted, spawned, cost_usd, settled_at FROM skill_review_restore_conflicts "
            "WHERE orig_invocation_id = ?",
            (inv_a,),
        ).fetchone()
        assert row_a == ("settled", 1, 1, "0.27", "2026-12-07T02:00:00Z"), row_a

        row_b = rt2.policy._db.execute(
            "SELECT state, counted, spawned, cost_usd, settled_at FROM skill_review_restore_conflicts "
            "WHERE orig_invocation_id = ?",
            (inv_b,),
        ).fetchone()
        assert row_b == ("settled", 1, 1, "0.31", "2026-12-07T03:00:00Z"), row_b

        rec_c = rt2.policy.read_skill_review_invocation(j_c, 1)
        assert rec_c is not None and rec_c.state == "settled" and rec_c.cost_usd == "0.19"
        assert rec_c.settled_at == "2026-12-07T04:00:00Z"
    finally:
        rt2.close()




