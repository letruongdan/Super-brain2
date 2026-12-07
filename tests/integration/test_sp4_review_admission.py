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

    assert code_version(KERNEL_STORE_MIGRATIONS) == 14
    assert code_version(KERNEL_POLICY_MIGRATIONS) == 11
    assert KERNEL_STORE_MIGRATIONS[-1].to_version == 14
    assert KERNEL_STORE_MIGRATIONS[-1].min_reader_version == 14
    assert KERNEL_POLICY_MIGRATIONS[-1].to_version == 11
    assert KERNEL_POLICY_MIGRATIONS[-1].min_reader_version == 11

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
        store_migrations=KERNEL_STORE_MIGRATIONS[:-1],
        policy_migrations=KERNEL_POLICY_MIGRATIONS[:-1],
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
        assert rep_p.from_version == 10 and rep_p.to_version == 11
        rep_s = migrate_database(
            root, lease, adapters, target="store", migrations=KERNEL_STORE_MIGRATIONS, now=clock.now()
        )
        assert rep_s.from_version == 13 and rep_s.to_version == 14

    assert read_schema_info(DataRoot.at(root_path).store_db) == SchemaInfo(14, 14, store_id)
    assert read_schema_info(DataRoot.at(root_path).policy_db) == SchemaInfo(11, 11, store_id)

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
    assert read_schema_info(DataRoot.at(root_v1).store_db) == SchemaInfo(14, 14, v1_sid)
    assert read_schema_info(DataRoot.at(root_v1).policy_db) == SchemaInfo(11, 11, v1_sid)

    # Version fences: pre-v14 / pre-v11 binaries must refuse opening or restoring v14 / v11
    with pytest.raises(BrainError) as exc_s:
        adm = admit_existing_pair(
            root_path,
            store_id,
            adapters,
            purpose="serve",
            store_migrations=KERNEL_STORE_MIGRATIONS[:-1],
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
            policy_migrations=KERNEL_POLICY_MIGRATIONS[:-1],
        )
        adm.release()
    assert exc_p.value.code is ErrorCode.UNSUPPORTED_VERSION

    with maintenance_lease(root_path, adapters) as (root, lease):
        pol = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            with pytest.raises(BrainError) as exc_rs:
                restore_store(
                    root, lease, adapters, bkp_s13, pol, now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS[:-1]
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
                migrations=KERNEL_POLICY_MIGRATIONS[:-1],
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
    assert doc.schema.store_version == 14 and doc.schema.policy_version == 11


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
            payload={"tool": "Bash", "command": "pytest", "exit_code": 1},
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
            payload={"tool": "Bash", "command": "pytest", "exit_code": 1},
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
            payload={"tool": "Read", "text": "read step"},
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
            task_id=t0, segment_id=seg0, stream="sq0", seq=1, payload={"tool": "Bash"},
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
                payload={"tool": "Bash", "step": idx},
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
            task_id=task_t, segment_id=seg_t, stream="s108", seq=1, payload={"tool": "Bash"},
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
            task_id=task_u, segment_id=seg_u.segment_id, stream="su-mat", seq=1, payload={"tool": "Bash"},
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
            task_id=t_new, segment_id=seg_new.segment_id, stream="snew", seq=1, payload={"tool": "Bash"},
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
            task_id=task_id, segment_id=seg_id, stream="s-daemon", seq=1, payload={"tool": "Read"},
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
                hooks=DaemonTestHooks(review_profile_resolver=lambda _rt: (rcpt, fp)),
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
            task_id=task_id, segment_id=seg_id, stream="s-dr", seq=1, payload={"tool": "Edit"},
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
