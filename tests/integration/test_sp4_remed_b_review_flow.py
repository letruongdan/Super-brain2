"""Stream B remediation oracles (F04-F10): barrier, window pin, provenance, skill_status, quota, F09/F10."""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

import pytest

import superbrain.application._skill_review_exec as exec_mod
import superbrain.composition._daemon_handoff_factory as factory_mod
import superbrain.core._json_parse as json_parse_mod
from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.tls_material import create_store_tls
from superbrain.application._skill_review_exec import execute_review_job_op
from superbrain.application._skill_review_finish import PreparedReviewExecution
from superbrain.application.jobs import JobService
from superbrain.application.privacy import PrivacyFilter
from superbrain.cli_api.loopback import LoopbackClient, LoopbackTarget
from superbrain.composition import daemon_entry
from superbrain.composition._daemon_handoff_factory import (
    build_default_handoff_domain,
    build_default_skill_review_service,
    reconcile_skill_review_for_runtime,
)
from superbrain.composition._daemon_review_worker import DaemonReviewWorker
from superbrain.composition._daemon_session import DaemonTestHooks
from superbrain.composition.kernel_bridge import KernelBridge
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.kernel import DaemonConfig, Ready, Scope, ToolCommand
from superbrain.core.wire import SCHEMA_VERSION
from superbrain.domain.improvement.admission import DEFAULT_OBSERVER_CHANNEL_ID, utc_day_for
from superbrain.domain.improvement.review_output import MAX_REVIEW_OUTPUT_BYTES, parse_review_output_v1
from superbrain.ports.capture import CaptureEventRecord
from superbrain.ports.skill_review import ReviewHostReceipt
from superbrain.storage.backup import create_policy_backup
from superbrain.storage.cas import HOLDERS_TABLE
from superbrain.storage.idempotency import StagedKernelStore
from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS
from superbrain.storage.kinds import RetentionClass
from superbrain.storage.layout import DataRoot
from superbrain.storage.restore import restore_policy
from superbrain.storage.runtime import Runtime
from superbrain.storage.sessions import SessionStore
from superbrain.storage.skill_review import SkillReviewStoreAdapter
from superbrain.storage.skills import SkillStore
from tests.storage.conftest import maintenance_lease
from tests.support.clock import FakeClock
from tests.support.inc2_fixture import open_kernel_job_runtime, reopen_kernel_job_runtime
from tests.support.inc2_transport import FakeMonotonicClock
from tests.support.kernel_auth import make_bootstrap_auth
from tests.support.sp4_remed_fixtures import (
    SpyReviewRunner,
    SpyRunnerStep,
    dispatch_mcp,
    end_review_session,
    load_sample_openrouter_receipt,
    record_exposed_event,
    seed_review_workspace,
)

_BASE_TIME = dt.datetime(2026, 12, 10, 14, 0, 0, tzinfo=dt.UTC)


def _draft_output(title: str = "Clean Retry Skill", *, cost_usd: str = "0.02") -> bytes:
    return canonical_json(
        {
            "schema_version": "skill_review_output_v1",
            "outcome": "candidate",
            "cost_usd": cost_usd,
            "candidate": {
                "kind": "draft",
                "title": title,
                "when_to_use": "When handling deterministic retryable faults",
                "procedure": "1. Validate inputs\n2. Retry idempotently",
                "pitfalls": "Do not mutate shared state twice",
                "verification": "Run targeted integration suite",
            },
        }
    )


def _setup_review_case(
    base_dir: Path,
    *,
    runner: SpyReviewRunner,
    max_reviews_per_day: int = 20,
    quota_enabled: bool = True,
    end_session: bool = True,
    payload: dict[str, Any] | None = None,
) -> tuple[Runtime, FakeClock, Any, Any, str, str, str, ReviewHostReceipt, Any]:
    clock = FakeClock(_BASE_TIME)
    rt = open_kernel_job_runtime(base_dir / "brain_data", os_adapters(clock=clock))
    try:
        rcpt = load_sample_openrouter_receipt(_BASE_TIME)
        cred, ws, sess_ref, task_id, seg_id = seed_review_workspace(
            rt,
            clock,
            base_dir / "checkout",
            rcpt.fingerprint.recipient_profile,
            end_session=end_session,
            max_reviews_per_day=max_reviews_per_day,
            quota_enabled=quota_enabled,
        )
        ev_id = record_exposed_event(
            rt,
            clock,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id,
            session_ref=sess_ref,
            task_id=task_id,
            segment_id=seg_id,
            stream="stream-b",
            seq=1,
            payload=payload or {"command": "pytest", "exit_code": 0, "signal": "error_fixed"},
        )
        if end_session:
            end_review_session(
                rt,
                clock,
                repo_id=ws.repo_id,
                checkout_id=ws.checkout_id,
                session_ref=sess_ref,
                task_id=task_id,
            )
        svc = build_default_skill_review_service(
            rt=rt,
            clock=clock,
            writer_epoch=rt.lease.epoch,
            host_receipt=rcpt,
            current_fingerprint=rcpt.fingerprint,
            review_runner=runner,
        )
        assert svc is not None
        return rt, clock, cred, ws, sess_ref, task_id, ev_id, rcpt, svc
    except BaseException:
        rt.close()
        raise


def _make_bridge(rt: Runtime, clock: FakeClock, rcpt: ReviewHostReceipt) -> KernelBridge:
    dom = build_default_handoff_domain(
        rt=rt,
        clock=clock,
        writer_epoch=rt.lease.epoch,
        host_receipt=rcpt,
        current_fingerprint=rcpt.fingerprint,
    )
    assert dom is not None
    return KernelBridge(store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=dom)


def _admit_manual(rt: Runtime, clock: FakeClock, cred: Any, ws: Any, task_id: str, rcpt: ReviewHostReceipt) -> str:
    bridge = _make_bridge(rt, clock, rcpt)
    resp = dispatch_mcp(
        bridge,
        rt,
        cred,
        "request_improvement",
        {
            "idempotency_key": f"req-{task_id}-{new_id()[:6]}",
            "workspace_id": ws.repo_id,
            "task_id": task_id,
            "job_kind": "skill_review",
        },
        scope=Scope(repo_id=ws.repo_id, checkout_id=ws.checkout_id),
    )
    assert resp["ok"] is True, resp
    return str(resp["data"]["job_id"])


def _run_f04_barrier_mutation(base_dir: Path, *, mut: str, monkeypatch: pytest.MonkeyPatch) -> None:
    runner = SpyReviewRunner([SpyRunnerStep(_draft_output(f"Mut {mut}"))])
    rt, clock, cred, ws, sref, tid, _ev, rcpt, _svc = _setup_review_case(base_dir, runner=runner)
    try:
        jid = _admit_manual(rt, clock, cred, ws, tid, rcpt)
        ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
        job_svc = JobService(ks, ks, rt.policy, clock, writer_epoch=rt.lease.epoch, accounting=rt.policy)
        worker = DaemonReviewWorker()

        def _apply_mutation() -> None:
            if mut == "acl_revoke":
                rt.policy.set_repo_policy(
                    ws.repo_id,
                    provider_egress_enabled=True,
                    automatic_capture_enabled=True,
                    manual_submission_enabled=False,
                    post_session_review_enabled=True,
                )
            elif mut == "flag_disable":
                rt.policy.set_repo_policy(
                    ws.repo_id,
                    provider_egress_enabled=True,
                    automatic_capture_enabled=True,
                    manual_submission_enabled=True,
                    post_session_review_enabled=False,
                )
            elif mut == "receipt_expire":
                clock.advance(dt.timedelta(days=10))
            elif mut == "session_reopen":
                with rt.store._immediate() as db:
                    db.execute("UPDATE sessions SET state = 'active' WHERE session_ref = ?", (sref,))
            elif mut == "restore":
                worker.rebind_after_restore()
            elif mut == "shutdown":
                worker.begin_stop()

        if mut in ("restore", "shutdown"):
            orig_prep_w = factory_mod.prepare_daemon_review_worker_run

            def _barrier_worker_prep(*args: Any, **kwargs: Any) -> Any:
                res = orig_prep_w(*args, **kwargs)
                _apply_mutation()
                return res

            monkeypatch.setattr(
                "superbrain.composition._daemon_review_worker.prepare_daemon_review_worker_run",
                _barrier_worker_prep,
            )
            worker.step(
                rt=rt,
                job_store=ks,
                clock=clock,
                hooks=DaemonTestHooks(
                    review_profile_resolver=lambda _rt: (rcpt, rcpt.fingerprint),
                    review_runner=runner,
                    review_worker_enabled=True,
                ),
                allow_new_jobs=True,
                can_start_job=True,
                is_stopping=False,
            )
            worker.join(timeout_s=5.0)
            worker.discard_on_teardown()
            monkeypatch.undo()
            assert runner.calls == 0, f"F04 barrier ({mut}) leaked runner call: calls={runner.calls}"
            return

        orig_prep_op = exec_mod.prepare_review_job_op

        def _barrier_op(*args: Any, **kwargs: Any) -> Any:
            res = orig_prep_op(*args, **kwargs)
            if isinstance(res, PreparedReviewExecution):
                _apply_mutation()
            return res

        monkeypatch.setattr(exec_mod, "prepare_review_job_op", _barrier_op)
        out = execute_review_job_op(
            review_store=SkillReviewStoreAdapter(rt.store, rt.policy),
            policy=rt.policy,
            kernel_store=ks,
            blob_stager=ks,
            job_svc=job_svc,
            writer_epoch=rt.lease.epoch,
            job_id=jid,
            host_receipt=rcpt,
            current_fingerprint=rcpt.fingerprint,
            registered_observer_channels=frozenset({DEFAULT_OBSERVER_CHANNEL_ID}),
            max_receipt_age_s=604800,
            review_runner=runner,
            skill_store=SkillStore(rt.store, rt.policy),
            privacy_filter=PrivacyFilter(),
            now=clock.now(),
        )
        monkeypatch.undo()
        assert out.spawned is False and runner.calls == 0, (
            f"F04 barrier ({mut}) leaked runner invocation: calls={runner.calls}, out={out}"
        )
    finally:
        rt.close()


def test_f04_barrier_mutations_yield_zero_invocations_and_daemon_health_stays_responsive(
    trusted_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F04: barrier mutations yield 0 runner calls; unmutated twin runs once with <=0.5s health."""
    daemon_now = dt.datetime(2026, 12, 8, 12, 0, tzinfo=dt.UTC)
    clock_d = FakeClock(daemon_now)
    mono_d = FakeMonotonicClock()
    adapters_d = os_adapters(clock=clock_d, monotonic=mono_d)
    root_d = trusted_tmp / "daemon_resp"
    tls_d = trusted_tmp / "daemon_tls"
    rcpt_d = load_sample_openrouter_receipt(daemon_now)
    spy_d = SpyReviewRunner([SpyRunnerStep(_draft_output("Responsive Skill"))])
    release_evt_d = threading.Event()
    spy_d.release_evt = release_evt_d
    rt_d = open_kernel_job_runtime(root_d, adapters_d)
    try:
        cred_d, ws_d, sref_d, tid_d, seg_d = seed_review_workspace(
            rt_d, clock_d, trusted_tmp / "chk_d", rcpt_d.fingerprint.recipient_profile
        )
        record_exposed_event(
            rt_d,
            clock_d,
            repo_id=ws_d.repo_id,
            checkout_id=ws_d.checkout_id,
            principal_id=cred_d.principal.principal_id,
            session_ref=sref_d,
            task_id=tid_d,
            segment_id=seg_d,
            stream="s-resp",
            seq=1,
            payload={"command": "pytest", "exit_code": 0, "signal": "error_fixed"},
        )
        end_review_session(
            rt_d,
            clock_d,
            repo_id=ws_d.repo_id,
            checkout_id=ws_d.checkout_id,
            session_ref=sref_d,
            task_id=tid_d,
        )
        store_id_d = rt_d.store.store_id
        tls_info = create_store_tls(
            store_id_d,
            tls_d,
            make_bootstrap_auth(
                store_id=store_id_d,
                owner_id="dan",
                action="provision_tls",
                subject_id=store_id_d,
                trust_generation=1,
                expires_at=clock_d.now() + dt.timedelta(hours=4),
                destination=tls_d,
            ),
            clock_d,
            adapters_d,
        )
        cfg = DaemonConfig(1, root_d, store_id_d, tls_info.cert_path, tls_info.key_path)
    finally:
        rt_d.close()

    ready_evt = threading.Event()
    stop_evt = threading.Event()
    box: dict[str, Any] = {}

    def _on_ready_d(ready: Ready, _loop: Any) -> None:
        box["ready"] = ready
        ready_evt.set()

    thr = threading.Thread(
        target=lambda: daemon_entry.serve(
            cfg,
            os_=adapters_d,
            clock=clock_d,
            monotonic_clock=mono_d,
            stop_event=stop_evt,
            shutdown_grace_s=1.0,
            on_ready=_on_ready_d,
            hooks=DaemonTestHooks(
                review_profile_resolver=lambda _rt: (rcpt_d, rcpt_d.fingerprint),
                review_runner=spy_d,
                accepted_build_digests=frozenset({rcpt_d.build_digest}),
                review_worker_enabled=True,
            ),
        ),
        daemon=True,
    )
    thr.start()
    try:
        assert ready_evt.wait(timeout=15.0)
        ready = box["ready"]
        assert isinstance(ready, Ready)
        client = LoopbackClient(monotonic_ns=mono_d.monotonic_ns)
        target = LoopbackTarget(
            endpoint=ready.endpoint,
            expected_store_id=store_id_d,
            ca_pem=tls_info.ca_cert_path.read_text(encoding="utf-8"),
            leaf_cert_sha256=ready.leaf_cert_sha256,
        )
        req_imp = client.call(
            target,
            ToolCommand(
                "request_improvement",
                {
                    "schema_version": SCHEMA_VERSION,
                    "idempotency_key": f"req-d-{tid_d}",
                    "workspace_id": ws_d.repo_id,
                    "task_id": tid_d,
                    "job_kind": "skill_review",
                },
                token=cred_d.token,
                selected_scope=Scope(ws_d.repo_id, ws_d.checkout_id),
            ),
        )
        assert req_imp["ok"] is True, req_imp
        if not spy_d.started_evt.wait(timeout=10.0):
            with contextlib.closing(sqlite3.connect(DataRoot.at(root_d).store_db)) as conn:
                wrow = conn.execute(
                    "SELECT status, terminal_reason FROM skill_review_windows WHERE task_id = ?", (tid_d,)
                ).fetchone()
            pytest.fail(f"daemon worker never started spy_d: win={wrow}")
        t0 = time.monotonic()
        h_res = client.call(
            target,
            ToolCommand(
                "get_health",
                {"schema_version": SCHEMA_VERSION},
                token=cred_d.token,
                selected_scope=None,
            ),
        )
        elapsed = time.monotonic() - t0
        assert h_res["ok"] is True, h_res
        assert elapsed <= 0.5, f"get_health stalled behind review runner: {elapsed:.3f}s"
        release_evt_d.set()
        for _ in range(40):
            with contextlib.closing(sqlite3.connect(DataRoot.at(root_d).store_db)) as conn:
                row = conn.execute("SELECT status FROM skill_review_windows WHERE task_id = ?", (tid_d,)).fetchone()
                if row and row[0] == "succeeded_draft":
                    break
            time.sleep(0.05)
        assert spy_d.calls == 1
    finally:
        release_evt_d.set()
        stop_evt.set()
        thr.join(timeout=10.0)

    for mut in ("acl_revoke", "flag_disable", "receipt_expire", "session_reopen", "restore", "shutdown"):
        _run_f04_barrier_mutation(trusted_tmp / f"mut_{mut}", mut=mut, monkeypatch=monkeypatch)


def test_f05_late_event_excluded_from_pinned_w1_and_w2_opens_only_after_discarded_w1(
    trusted_tmp: Path,
) -> None:
    """F05: post-admission late valid event excluded from pinned W1; W2 opens only after discarded W1."""
    secret_cand = canonical_json(
        {
            "schema_version": "skill_review_output_v1",
            "outcome": "candidate",
            "cost_usd": "0.01",
            "candidate": {
                "kind": "draft",
                "title": "Leak",
                "when_to_use": "now",
                "procedure": "do",
                "pitfalls": "sk-secret-1234567890abcdef1234567890abcdef",
                "verification": "run",
            },
        }
    )
    runner = SpyReviewRunner([SpyRunnerStep(secret_cand), SpyRunnerStep(_draft_output("W2 Skill"))])
    rt, clock, cred, ws, sref, tid, _ev1, rcpt, svc = _setup_review_case(
        trusted_tmp,
        runner=runner,
        payload={"command": "pytest w1", "signal": "error_fixed", "error_signature": "W1_MARKER_ALPHA", "exit_code": 1},
    )
    try:
        jid1 = _admit_manual(rt, clock, cred, ws, tid, rcpt)
        seg_id = str(
            rt.store._db.execute("SELECT segment_id FROM session_segments WHERE session_ref = ?", (sref,)).fetchone()[0]
        )
        record_exposed_event(
            rt,
            clock,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id,
            session_ref=sref,
            task_id=tid,
            segment_id=seg_id,
            stream="stream-b",
            seq=2,
            payload={
                "command": "pytest w2",
                "signal": "error_fixed",
                "error_signature": "LATE_MARKER_BETA",
                "exit_code": 0,
            },
        )
        out1 = svc.execute_review_job(job_id=jid1)
        assert runner.calls == 1
        assert "W1_MARKER_ALPHA" in runner.prompts[0]
        assert "LATE_MARKER_BETA" not in runner.prompts[0], (
            "F05: post-admission late event leaked into pinned W1 outbound payload"
        )
        assert out1.window_status == "discarded"

        adm2 = svc.trigger_post_session_review(
            owner_id=cred.principal.owner_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            task_id=tid,
            session_ref=sref,
            principal=cred.principal,
        )
        assert adm2.admitted and adm2.job_id is not None and adm2.job_id != jid1
        out2 = svc.execute_review_job(job_id=adm2.job_id)
        assert out2.window_status == "succeeded_draft"
        assert "LATE_MARKER_BETA" in runner.prompts[1]
    finally:
        rt.close()


def test_f06_expired_or_revoked_event_holder_excluded_even_with_shared_digest(
    trusted_tmp: Path,
) -> None:
    """F06: expired/revoked Event holder is excluded even when another holder shares the same digest."""
    runner = SpyReviewRunner([SpyRunnerStep(_draft_output("Active Holder Skill"))])
    shared_payload = {"command": "echo SHARED_EXPIRED_ITEM", "exit_code": 1, "signal": "error_fixed"}
    rt, clock, cred, ws, sref, tid, ev_exp, rcpt, svc = _setup_review_case(
        trusted_tmp, runner=runner, payload=shared_payload
    )
    try:
        seg_id = str(
            rt.store._db.execute("SELECT segment_id FROM session_segments WHERE session_ref = ?", (sref,)).fetchone()[0]
        )
        ev_ok = record_exposed_event(
            rt,
            clock,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id,
            session_ref=sref,
            task_id=tid,
            segment_id=seg_id,
            stream="stream-b",
            seq=2,
            payload={"command": "echo ACTIVE_VALID_ITEM", "exit_code": 0, "signal": "error_fixed"},
        )
        ev_exp_digest = digest_bytes(canonical_json(shared_payload))
        with rt.store._immediate() as db:
            holder_row = db.execute(
                "SELECT cas_holder_id FROM capture_events WHERE event_id = ?", (ev_exp,)
            ).fetchone()
            assert holder_row is not None
            exp_holder_id = str(holder_row[0])
            cur_exp = db.execute(
                f"UPDATE {HOLDERS_TABLE} SET retention_class = ?, expires_at = ? "
                "WHERE holder_kind = 'event' AND holder_id = ?",
                (RetentionClass.EVENT_PAYLOAD.value, "2026-12-01T00:00:00Z", exp_holder_id),
            )
            assert cur_exp.rowcount == 1
            db.execute(
                f"INSERT INTO {HOLDERS_TABLE} "
                "(digest, holder_kind, holder_id, retention_class, expires_at) "
                "VALUES (?, 'evidence', ?, ?, NULL)",
                (ev_exp_digest, f"indep-ev-{new_id()[:6]}", RetentionClass.DURABLE.value),
            )

        jid = _admit_manual(rt, clock, cred, ws, tid, rcpt)
        out = svc.execute_review_job(job_id=jid)
        assert out.window_status == "succeeded_draft"
        assert runner.calls == 1
        assert "ACTIVE_VALID_ITEM" in runner.prompts[0]
        assert "SHARED_EXPIRED_ITEM" not in runner.prompts[0], (
            f"F06: expired event {ev_exp} leaked via shared digest; active={ev_ok}"
        )
    finally:
        rt.close()


def _mcp_submit(
    bridge: KernelBridge,
    rt: Runtime,
    cred: Any,
    ws: Any,
    task_id: str,
    raw_sid: str,
    *,
    skill_draft: dict[str, Any] | None = None,
    skill_pin: dict[str, Any] | None = None,
) -> dict[str, Any]:
    args: dict[str, Any] = {
        "idempotency_key": f"sub-{new_id()}",
        "workspace_id": ws.repo_id,
        "checkout_id": ws.checkout_id,
        "task_id": task_id,
        "session_id": raw_sid,
        "evidence": [{"kind": "tool_run", "data": {"ok": True}}],
    }
    if skill_draft is not None:
        args["skill_draft"] = skill_draft
    if skill_pin is not None:
        args["skill_pin"] = skill_pin
    return dispatch_mcp(
        bridge, rt, cred, "submit_episode", args, scope=Scope(repo_id=ws.repo_id, checkout_id=ws.checkout_id)
    )


def _draft_payload(title: str, *, with_script: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "title": title,
        "when_to_use": "When verifying F07",
        "procedure": "1. Submit skill via MCP",
        "pitfalls": "Do not duplicate skill",
        "verification": "Run checks",
    }
    if with_script:
        out["resources"] = [
            {"name": "scripts/check.py", "encoding": "utf-8", "content": "print('ok')\n", "executable": False}
        ]
    return out


def test_f07_real_mcp_submit_episode_blocks_review_across_all_lifecycle_stages(
    trusted_tmp: Path,
) -> None:
    """F07: real MCP submit_episode (before admission/send/commit) blocks review & creates 0 2nd skill."""
    # Stage 1: before admission
    r1 = SpyReviewRunner([SpyRunnerStep(_draft_output("Dup 1"))])
    rt1, c1, cr1, ws1, sr1, t1, _e1, rc1, sv1 = _setup_review_case(trusted_tmp / "s1", runner=r1)
    try:
        sub1 = _mcp_submit(
            _make_bridge(rt1, c1, rc1), rt1, cr1, ws1, t1, "RAW-SP4-SESSION-1", skill_draft=_draft_payload("Agent 1")
        )
        assert sub1["ok"] is True and sub1["data"]["skill_status"] == "stored"
        adm1 = sv1.trigger_post_session_review(
            owner_id="dan", repo_id=ws1.repo_id, checkout_id=ws1.checkout_id,
            task_id=t1, session_ref=sr1, principal=cr1.principal,
        )
        assert adm1.admitted is False and adm1.reason_code == "agent_already_submitted_skill", adm1
        assert r1.calls == 0 and int(rt1.store._db.execute("SELECT COUNT(*) FROM skill_revisions").fetchone()[0]) == 1
    finally:
        rt1.close()

    # Stage 2: between admission & send
    r2 = SpyReviewRunner([SpyRunnerStep(_draft_output("Dup 2"))])
    rt2, c2, cr2, ws2, _sr2, t2, _e2, rc2, sv2 = _setup_review_case(trusted_tmp / "s2", runner=r2)
    try:
        jid2 = _admit_manual(rt2, c2, cr2, ws2, t2, rc2)
        sub2 = _mcp_submit(
            _make_bridge(rt2, c2, rc2), rt2, cr2, ws2, t2, "RAW-SP4-SESSION-1", skill_draft=_draft_payload("Agent 2")
        )
        assert sub2["ok"] is True
        out2 = sv2.execute_review_job(job_id=jid2)
        assert out2.window_status == "discarded" and out2.reason_code == "agent_already_submitted_skill", out2
        assert r2.calls == 0 and int(rt2.store._db.execute("SELECT COUNT(*) FROM skill_revisions").fetchone()[0]) == 1
    finally:
        rt2.close()

    # Stage 3: between send & commit + pin_only & pending_approval controls
    rt3, c3, cr3, ws3, sr3, t3, _e3, rc3, sv3 = _setup_review_case(trusted_tmp / "s3", runner=SpyReviewRunner())
    try:
        br3 = _make_bridge(rt3, c3, rc3)

        def _submit_mid_send() -> None:
            r = _mcp_submit(br3, rt3, cr3, ws3, t3, "RAW-SP4-SESSION-1", skill_draft=_draft_payload("Agent 3"))
            assert r["ok"] is True

        sv3._review_runner = SpyReviewRunner([SpyRunnerStep(_draft_output("Dup 3"), on_run=_submit_mid_send)])
        jid3 = _admit_manual(rt3, c3, cr3, ws3, t3, rc3)
        out3 = sv3.execute_review_job(job_id=jid3)
        assert out3.window_status == "discarded" and out3.reason_code == "agent_already_submitted_skill", out3
        assert int(rt3.store._db.execute("SELECT COUNT(*) FROM skill_revisions").fetchone()[0]) == 1

        # Pin-only & unrelated task do NOT block; pending_approval DOES block.
        sess = SessionStore(rt3.store, rt3.policy)
        s_other = sess.bind_session(
            principal_id=cr3.principal.principal_id, repo_id=ws3.repo_id, checkout_id=ws3.checkout_id,
            harness_id="claude-code", raw_session_id="RAW-OTHER", now=c3.now(),
        )
        t_other = f"task-other-{new_id()[:6]}"
        sess.ensure_task_handoff(
            task_id=t_other, repo_id=ws3.repo_id, checkout_id=ws3.checkout_id,
            session_ref=s_other.session_ref, now=c3.now(),
        )
        sub_other = _mcp_submit(br3, rt3, cr3, ws3, t_other, "RAW-OTHER", skill_draft=_draft_payload("Other"))
        assert sub_other["ok"] is True
        s_pin = sess.bind_session(
            principal_id=cr3.principal.principal_id, repo_id=ws3.repo_id, checkout_id=ws3.checkout_id,
            harness_id="claude-code", raw_session_id="RAW-PIN", now=c3.now(),
        )
        t_pin = f"task-pin-{new_id()[:6]}"
        sess.ensure_task_handoff(
            task_id=t_pin, repo_id=ws3.repo_id, checkout_id=ws3.checkout_id,
            session_ref=s_pin.session_ref, now=c3.now(),
        )
        seg_pin = sess.open_or_switch_segment(
            session_ref=s_pin.session_ref, checkout_id=ws3.checkout_id,
            profile=rc3.fingerprint.recipient_profile, now=c3.now(),
        )
        sess.record_session_event(
            session_ref=s_pin.session_ref, repo_id=ws3.repo_id, checkout_id=ws3.checkout_id,
            task_id=t_pin, producer_stream="st-pin-end",
            event=CaptureEventRecord(
                event_id="evt-pin-end", producer_stream="st-pin-end", sequence=1, harness_id="claude-code",
                kind="session_end", recorded_at=c3.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                payload={"summary": "done"}, session_ref=s_pin.session_ref,
                source_metadata={"host_version": "2.1.337"},
            ),
            now=c3.now(),
        )
        record_exposed_event(
            rt3, c3, repo_id=ws3.repo_id, checkout_id=ws3.checkout_id,
            principal_id=cr3.principal.principal_id, session_ref=s_pin.session_ref,
            task_id=t_pin, segment_id=seg_pin.segment_id, stream="st-pin", seq=1,
            payload={"command": "pytest pin", "exit_code": 0, "signal": "error_fixed"},
        )
        sub_pin = _mcp_submit(
            br3, rt3, cr3, ws3, t_pin, "RAW-PIN",
            skill_pin={
                "family_id": str(sub_other["data"]["family_id"]),
                "action": "pin",
                "target_ref": sub_other["data"]["skill_ref"],
            },
        )
        assert sub_pin["ok"] is True
        sv3._review_runner = SpyReviewRunner([SpyRunnerStep(_draft_output("Pin OK"))])
        adm_pin = sv3.trigger_post_session_review(
            owner_id="dan", repo_id=ws3.repo_id, checkout_id=ws3.checkout_id,
            task_id=t_pin, session_ref=s_pin.session_ref, principal=cr3.principal,
        )
        assert adm_pin.admitted is True and adm_pin.job_id is not None
        assert sv3.execute_review_job(job_id=adm_pin.job_id).window_status == "succeeded_draft"

        # Script-bearing MCP draft enters status="pending_approval" and MUST still block review!
        s_pend = sess.bind_session(
            principal_id=cr3.principal.principal_id, repo_id=ws3.repo_id, checkout_id=ws3.checkout_id,
            harness_id="claude-code", raw_session_id="RAW-PEND", now=c3.now(),
        )
        t_pend = f"task-pend-{new_id()[:6]}"
        sess.ensure_task_handoff(
            task_id=t_pend, repo_id=ws3.repo_id, checkout_id=ws3.checkout_id,
            session_ref=s_pend.session_ref, now=c3.now(),
        )
        seg_pend = sess.open_or_switch_segment(
            session_ref=s_pend.session_ref, checkout_id=ws3.checkout_id,
            profile=rc3.fingerprint.recipient_profile, now=c3.now(),
        )
        record_exposed_event(
            rt3, c3, repo_id=ws3.repo_id, checkout_id=ws3.checkout_id,
            principal_id=cr3.principal.principal_id, session_ref=s_pend.session_ref,
            task_id=t_pend, segment_id=seg_pend.segment_id, stream="st-pend", seq=1,
            payload={"command": "pytest pend", "exit_code": 0, "signal": "error_fixed"},
        )
        end_review_session(
            rt3, c3, repo_id=ws3.repo_id, checkout_id=ws3.checkout_id,
            session_ref=s_pend.session_ref, task_id=t_pend,
        )
        sub_pend = _mcp_submit(
            br3, rt3, cr3, ws3, t_pend, "RAW-PEND", skill_draft=_draft_payload("Pending Script", with_script=True)
        )
        assert sub_pend["ok"] is True and sub_pend["data"]["skill_status"] == "pending_approval"
        adm_pend = sv3.trigger_post_session_review(
            owner_id="dan", repo_id=ws3.repo_id, checkout_id=ws3.checkout_id,
            task_id=t_pend, session_ref=s_pend.session_ref, principal=cr3.principal,
        )
        assert adm_pend.admitted is False and adm_pend.reason_code == "agent_already_submitted_skill", adm_pend
        _ = sr3
    finally:
        rt3.close()


def test_f08_quota_rollover_midflight_reduction_restore_lock_and_retry(trusted_tmp: Path) -> None:
    """F08: quota=1 counts once & blocks 2nd; live-reservation retry works; rollover/restore-lock enforced."""
    runner = SpyReviewRunner([
        SpyRunnerStep(_draft_output("Quota First")),
        SpyRunnerStep(_draft_output("Live Retry OK")),
    ])
    rt, clock, cred, ws, _sref, tid1, _e1, rcpt, svc = _setup_review_case(
        trusted_tmp / "q1", runner=runner, max_reviews_per_day=1
    )
    try:
        jid1 = _admit_manual(rt, clock, cred, ws, tid1, rcpt)
        out1 = svc.execute_review_job(job_id=jid1)
        assert out1.window_status == "succeeded_draft", out1
        q_stat = rt.policy.read_skill_review_quota_status(
            owner_id="dan", repo_id=ws.repo_id, utc_day=utc_day_for(clock.now())
        )
        assert q_stat.used_today == 1 and q_stat.remaining == 0

        sessions = SessionStore(rt.store, rt.policy)
        sess2 = sessions.bind_session(
            principal_id=cred.principal.principal_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            harness_id="claude-code", raw_session_id="RAW-Q2", now=clock.now(),
        )
        tid2 = f"task-q2-{new_id()[:6]}"
        sessions.ensure_task_handoff(
            task_id=tid2, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            session_ref=sess2.session_ref, now=clock.now(),
        )
        seg2 = sessions.open_or_switch_segment(
            session_ref=sess2.session_ref, checkout_id=ws.checkout_id,
            profile=rcpt.fingerprint.recipient_profile, now=clock.now(),
        )
        sessions.record_session_event(
            session_ref=sess2.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=tid2, producer_stream="st-end",
            event=CaptureEventRecord(
                event_id=f"evt-end-{new_id()[:6]}", producer_stream="st-end", sequence=99,
                harness_id="claude-code", kind="session_end",
                recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                payload={"summary": "done"}, session_ref=sess2.session_ref,
                source_metadata={"host_version": "2.1.337"},
            ),
            now=clock.now(),
        )
        record_exposed_event(
            rt, clock, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id, session_ref=sess2.session_ref,
            task_id=tid2, segment_id=seg2.segment_id, stream="st-q2", seq=1,
            payload={"command": "pytest q2", "exit_code": 0, "signal": "error_fixed"},
        )
        adm2 = svc.trigger_post_session_review(
            owner_id="dan", repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=tid2, session_ref=sess2.session_ref, principal=cred.principal,
        )
        assert adm2.admitted is False and adm2.reason_code == "quota_exhausted"

        clock.advance(dt.timedelta(days=1))
        jid2 = _admit_manual(rt, clock, cred, ws, tid2, rcpt)
        rt.policy.reserve_skill_review_invocation(
            invocation_id=new_id(),
            job_id=jid2,
            attempt=1,
            task_id=tid2,
            owner_id="dan",
            repo_id=ws.repo_id,
            utc_day=utc_day_for(clock.now()),
            writer_epoch=rt.lease.epoch,
            now=clock.now(),
        )
        out2 = svc.execute_review_job(job_id=jid2)
        assert out2.window_status == "succeeded_draft" and runner.calls == 2

        # Mid-flight quota reduction/disablement blocks execution before launch with 0 spawns
        rt_mid, c_mid, cr_mid, ws_mid, _sm, tid_mid, _em, rc_mid, svc_mid = _setup_review_case(
            trusted_tmp / "q_mid_disable",
            runner=SpyReviewRunner([SpyRunnerStep(_draft_output("Should Not Run"))]),
            max_reviews_per_day=5,
        )
        try:
            jid_mid = _admit_manual(rt_mid, c_mid, cr_mid, ws_mid, tid_mid, rc_mid)
            rt_mid.policy.set_skill_review_quota_config(
                owner_id="dan", repo_id=ws_mid.repo_id, enabled=False, max_reviews_per_day=0
            )
            out_mid = svc_mid.execute_review_job(job_id=jid_mid)
            assert out_mid.spawned is False and out_mid.window_status == "cancelled"
        finally:
            rt_mid.close()

        # Retry without live reservation (reservation released) MUST fail closed with 0 spawns
        rt_nr, c_nr, cr_nr, ws_nr, _sn, tid_nr, _en, rc_nr, svc_nr = _setup_review_case(
            trusted_tmp / "q_no_live_res",
            runner=SpyReviewRunner([SpyRunnerStep(_draft_output("No Res Retry"))]),
            max_reviews_per_day=5,
        )
        try:
            jid_nr = _admit_manual(rt_nr, c_nr, cr_nr, ws_nr, tid_nr, rc_nr)
            inv_nr = rt_nr.policy.read_skill_review_invocation(job_id=jid_nr, attempt=1)
            assert inv_nr is not None
            rt_nr.policy.settle_skill_review_invocation(
                invocation_id=inv_nr.invocation_id,
                counted=False,
                spawned=False,
                cost_usd="unknown",
                now=c_nr.now(),
            )
            out_nr = svc_nr.execute_review_job(job_id=jid_nr)
            assert out_nr.spawned is False
        finally:
            rt_nr.close()

        pol_bkp = create_policy_backup(rt.policy, rt.os_, clock.now())
        sid = rt.store.store_id
        rt.close()
        with maintenance_lease(rt.root.root, rt.os_) as (_m_root, m_lease):
            restore_policy(
                rt.root,
                m_lease,
                rt.os_,
                pol_bkp,
                store_id=sid,
                now=clock.now(),
                migrations=KERNEL_POLICY_MIGRATIONS,
            )
        rt = reopen_kernel_job_runtime(trusted_tmp / "q1" / "brain_data", sid, os_adapters(clock=clock))
        q_locked = rt.policy.read_skill_review_quota_status(
            owner_id="dan", repo_id=ws.repo_id, utc_day=utc_day_for(clock.now())
        )
        assert q_locked.locked is True
    finally:
        rt.close()


def test_f09_prelaunch_release_postlaunch_unknown_bounded_parse_and_idempotent_settlement(
    trusted_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F09: prelaunch error releases quota; post-launch read/parse/deep-JSON keeps counted=1 & cost_usd='unknown'."""
    rt1, clock1, cred1, ws1, _s1, tid1, _e1, rcpt1, svc1 = _setup_review_case(
        trusted_tmp / "pre",
        runner=SpyReviewRunner([SpyRunnerStep(None, spawned=False, fallback_reason="profile_unverified")]),
        max_reviews_per_day=2,
    )
    try:
        j1 = _admit_manual(rt1, clock1, cred1, ws1, tid1, rcpt1)
        assert svc1.execute_review_job(job_id=j1).spawned is False
        assert rt1.policy.read_skill_review_quota_status(
            owner_id="dan", repo_id=ws1.repo_id, utc_day=utc_day_for(clock1.now())
        ).used_today == 0
    finally:
        rt1.close()

    deep_json = b"[" * 250 + b"]" * 250
    deep_obj = b'{"a":' * 200 + b"1" + b"}" * 200
    oversized = b'{"schema_version":"skill_review_output_v1","outcome":"no_candidate","pad":"' + (
        b"x" * (MAX_REVIEW_OUTPUT_BYTES + 16)
    ) + b'"}'

    def _forbid_json_loads(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("F09: unbounded json.loads invoked before lexical nesting-depth pre-check")

    for bad_bytes in (deep_json, deep_obj, oversized):
        with monkeypatch.context() as mp:
            if bad_bytes in (deep_json, deep_obj):
                mp.setattr(json, "loads", _forbid_json_loads)
            with pytest.raises(BrainError) as exc:
                parse_review_output_v1(bad_bytes)
            assert exc.value.code is ErrorCode.INVALID_INPUT
            if bad_bytes in (deep_json, deep_obj):
                with pytest.raises(BrainError) as exc_wire:
                    json_parse_mod.parse_json(bad_bytes)
                assert exc_wire.value.code is ErrorCode.INVALID_INPUT

    rt2, clock2, cred2, ws2, _s2, tid2, _e2, rcpt2, svc2 = _setup_review_case(
        trusted_tmp / "post",
        runner=SpyReviewRunner(
            [SpyRunnerStep(deep_json, spawned=True, read_error=BrainError(ErrorCode.INVALID_INPUT, "bad out"))]
        ),
        max_reviews_per_day=5,
    )
    try:
        j2 = _admit_manual(rt2, clock2, cred2, ws2, tid2, rcpt2)
        out2 = svc2.execute_review_job(job_id=j2)
        assert out2.spawned is True and out2.window_status == "discarded" and out2.cost_usd == "unknown"
        inv = rt2.policy.read_skill_review_invocation(job_id=j2, attempt=1)
        assert inv is not None and inv.counted is True and inv.cost_usd == "unknown"
        reconcile_skill_review_for_runtime(rt=rt2, clock=clock2)
        assert rt2.policy.read_skill_review_quota_status(
            owner_id="dan", repo_id=ws2.repo_id, utc_day=utc_day_for(clock2.now())
        ).used_today == 1
    finally:
        rt2.close()


def test_f10_session_reopened_and_reclosed_blocks_stale_commit_while_unchanged_commits_once(
    trusted_tmp: Path,
) -> None:
    """F10: reopening + re-closing session mid-job blocks stale commit; unchanged twin commits 1."""
    rt_ok, clock_ok, cred_ok, ws_ok, _s_ok, tid_ok, _e_ok, rcpt_ok, svc_ok = _setup_review_case(
        trusted_tmp / "ok",
        runner=SpyReviewRunner([SpyRunnerStep(_draft_output("Unchanged Session Skill"))]),
    )
    try:
        j_ok = _admit_manual(rt_ok, clock_ok, cred_ok, ws_ok, tid_ok, rcpt_ok)
        out_ok = svc_ok.execute_review_job(job_id=j_ok)
        assert out_ok.window_status == "succeeded_draft" and out_ok.result_ref is not None
    finally:
        rt_ok.close()

    rt_bad, clock_bad, cred_bad, ws_bad, sref_bad, tid_bad, _e_bad, rcpt_bad, svc_bad = _setup_review_case(
        trusted_tmp / "reopen_reclose",
        runner=SpyReviewRunner(),
    )
    try:
        def _reopen_and_reclose() -> None:
            sessions = SessionStore(rt_bad.store, rt_bad.policy)
            for idx, (kind, stream, sec) in enumerate((("session_resumed", "st-r", 5), ("session_end", "st-e", 10))):
                sessions.record_session_event(
                    session_ref=sref_bad,
                    repo_id=ws_bad.repo_id,
                    checkout_id=ws_bad.checkout_id,
                    task_id=tid_bad,
                    producer_stream=stream,
                    event=CaptureEventRecord(
                        event_id=f"evt-rr-{idx}-{new_id()[:6]}",
                        producer_stream=stream,
                        sequence=1,
                        harness_id="claude-code",
                        kind=kind,
                        recorded_at=(clock_bad.now() + dt.timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                        payload={"summary": kind},
                        session_ref=sref_bad,
                        source_metadata={"host_version": "2.1.337"},
                    ),
                    now=clock_bad.now() + dt.timedelta(seconds=sec),
                )

        svc_bad._review_runner = SpyReviewRunner(
            [SpyRunnerStep(_draft_output("Stale Window Skill"), on_run=_reopen_and_reclose)]
        )
        j_bad = _admit_manual(rt_bad, clock_bad, cred_bad, ws_bad, tid_bad, rcpt_bad)
        out_bad = svc_bad.execute_review_job(job_id=j_bad)
        assert out_bad.window_status == "discarded" and out_bad.result_ref is None, (
            f"F10: stale window committed after session reopened+reclosed: {out_bad}"
        )
        assert int(rt_bad.store._db.execute("SELECT COUNT(*) FROM skill_revisions").fetchone()[0]) == 0
        assert SkillReviewStoreAdapter(rt_bad.store, rt_bad.policy).read_marker(tid_bad) is None
    finally:
        rt_bad.close()
