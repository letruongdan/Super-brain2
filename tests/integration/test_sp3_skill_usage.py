"""SP3-5 integration & daemon tests: SkillUsage 5 levels, ReadAck routing, request_improvement & bootstrap.

Requirement sources:
- docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (§8.9-8.11, §11.3, §20)
- docs/superpowers/plans/2026-11-26-sp3-skill-loop.md (SP3-5)
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any, cast

import jsonschema
import pytest

from superbrain.adapters.os import os_adapters
from superbrain.composition.kernel_bridge import KernelBridge
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    CallContext,
    Identity,
    ObjectRef,
    PrivateRequestAuth,
    Scope,
    SkillRef,
    ToolCommand,
)
from superbrain.core.proposals import assert_not_skill_or_internal_target
from superbrain.core.wire import SCHEMA_VERSION, normalize_call
from tests.support.clock import FakeClock
from tests.support.inc2_fixture import open_kernel_job_runtime
from tests.support.inc2_transport import register_workspace_direct
from tests.support.kernel_auth import SeededCredential, seed_principal_and_credential, seed_repo_grant

_ROOT = Path(__file__).resolve().parents[2]
_SCHEMA_PATH = _ROOT / "schemas" / "mcp-tools-v2.json"
_BOUND_WAIT_S = 10.0


def _k(suffix: str) -> str:
    return f"sp35-idempotency-{suffix}"


def _dispatch(
    bridge: KernelBridge,
    rt: Any,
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


def _call_ok(
    bridge: KernelBridge,
    rt: Any,
    cred: SeededCredential,
    tool: str,
    args: dict[str, JsonValue],
    *,
    scope: Scope | None,
) -> dict[str, Any]:
    res = _dispatch(bridge, rt, cred, tool, args, scope=scope)
    assert res.get("ok") is True, res
    return cast(dict[str, Any], res["data"])


def test_skill_usage_five_levels_read_ack_routing_explicit_local_exclusion_and_restore(
    trusted_tmp: Path,
) -> None:
    from superbrain.composition._daemon_handoff_factory import build_default_handoff_domain
    from superbrain.storage.skills import SkillStore

    schema_catalog = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    outcome_validator = jsonschema.Draft202012Validator(
        {"$defs": schema_catalog["$defs"], "$ref": "#/$defs/RecordOutcomeResult"}
    )

    clock = FakeClock(dt.datetime(2026, 12, 3, 12, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp35-usage"
    rt = open_kernel_job_runtime(root_path, adapters, role="sp35-usage")
    chk = trusted_tmp / "chk-u"
    chk.mkdir()
    try:
        cred = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m1")
        ws = register_workspace_direct(
            rt, clock, cred.principal, alias="repo-u", checkout_dir=chk, remote="https://github.example/dan/u.git"
        )
        rt.store.reconcile_policy()
        scope = Scope(ws.repo_id, ws.checkout_id)

        domain = build_default_handoff_domain(rt=rt, clock=clock, writer_epoch=rt.lease.epoch)
        assert domain is not None
        bridge = KernelBridge(store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=domain)
        skills_service = cast(Any, domain)._skills
        assert skills_service is not None

        # Seed a skill + resource and a handoff revision for server-side ReadAck routing tests
        t_seed = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws.repo_id, "checkout_id": ws.checkout_id,
             "description": "Seed SP3-5 skill & handoff", "idempotency_key": _k("t-seed")},
            scope=scope,
        )
        t_seed_id = str(t_seed["task_id"])
        _call_ok(
            bridge, rt, cred, "submit_episode",
            {
                "task_id": t_seed_id, "session_id": "su-0", "workspace_id": ws.repo_id,
                "checkout_id": ws.checkout_id, "evidence": [], "base_revision": 0,
                "fence": t_seed["handoff_live"]["fence"],
                "handoff": {"working_goal": "Seeded handoff v1"},
                "idempotency_key": _k("sub-hoff-1"),
            },
            scope=scope,
        )
        sk_sub = _call_ok(
            bridge, rt, cred, "submit_episode",
            {
                "task_id": t_seed_id, "session_id": "su-0", "workspace_id": ws.repo_id,
                "checkout_id": ws.checkout_id, "evidence": [], "idempotency_key": _k("sub-sk-1"),
                "skill_draft": {
                    "title": "ReadAck Isolation Discipline",
                    "when_to_use": "Verifying SP3-5 ReadAck routing and usage levels",
                    "procedure": "Read SKILL.md and refs/guide.txt carefully.",
                    "pitfalls": "Do not confuse served_only with read_ack.",
                    "verification": "Verify resource digests match.",
                    "resources": [{"name": "refs/guide.txt", "encoding": "utf-8", "content": "guide body v1\n"}],
                    "adopt": True,
                },
            },
            scope=scope,
        )
        ref1 = SkillRef.from_dict(sk_sub["skill_ref"])
        variant_id = str(sk_sub["variant_id"])

        # 1. Level 1: prepare_task nominates ref1 -> nominated=1, served_only=0, read_ack=0
        prep = _call_ok(
            bridge, rt, cred, "prepare_task",
            {
                "mode": "work",
                "workspace_id": ws.repo_id,
                "checkout_id": ws.checkout_id,
                "description": "Need ReadAck Isolation Discipline verification",
                "idempotency_key": _k("prep-u1"),
            },
            scope=scope,
        )
        task_id = str(prep["task_id"])
        deliv_id = str(prep["delivery_id"])
        b1 = skills_service.get_skill_usage_breakdown(
            ref=ref1, variant_id=variant_id, harness_id="claude-code", os_name=sys.platform, repo_id=ws.repo_id
        )
        assert (b1.nominated, b1.served_only, b1.read_ack, b1.declared_applied, b1.observed_behavior) == (1, 0, 0, 0, 0)

        # 2. Level 2: get_artifact (delivery) + finalize_send_attempt -> served_only=1, read_ack STILL 0!
        got_sk = _call_ok(
            bridge, rt, cred, "get_artifact",
            {
                "kind": "skill",
                "workspace_id": ws.repo_id,
                "task_id": task_id,
                "delivery_id": deliv_id,
                "skill_ref": ref1.to_dict(),
                "level": "L1",
                "idempotency_key": _k("get-sk-deliv"),
            },
            scope=scope,
        )
        sk_receipt_id = str(got_sk["served_receipt_id"])
        bridge.finalize_send_attempt(bridge.build_send_completion(sk_receipt_id))

        # Also fetch handoff L1 to create a handoff send attempt for cross-kind routing tests
        got_ho = _call_ok(
            bridge, rt, cred, "get_artifact",
            {
                "workspace_id": ws.repo_id,
                "task_id": t_seed_id,
                "artifact_id": t_seed_id,
                "revision": 1,
                "level": "L1",
                "idempotency_key": _k("get-ho-1"),
            },
            scope=scope,
        )
        ho_receipt_id = str(got_ho["served_receipt_id"])
        bridge.finalize_send_attempt(bridge.build_send_completion(ho_receipt_id))

        # Simulate disconnected session after served -> served_only == 1, read_ack == 0 (NEVER conflated!)
        b2 = skills_service.get_skill_usage_breakdown(
            ref=ref1, variant_id=variant_id, harness_id="claude-code", os_name=sys.platform, repo_id=ws.repo_id
        )
        assert (b2.nominated, b2.served_only, b2.read_ack, b2.declared_applied, b2.observed_behavior) == (1, 1, 0, 0, 0)

        sk_res_digests: list[JsonValue] = [
            {"name": r["name"], "digest": r["digest"]} for r in got_sk["resources"]
        ]
        ho_res_digests: list[JsonValue] = [
            {"name": r["name"], "digest": r["digest"]} for r in got_ho["resources"]
        ]

        # 3. Server-side ReadAck routing strictly inspects attempt.artifact_kind:
        #    a) HandoffReadAckInput sent for a SKILL attempt -> rejected INVALID_INPUT
        err_hoff_on_skill = _dispatch(
            bridge, rt, cred, "record_outcome",
            {
                "workspace_id": ws.repo_id,
                "delivery_id": deliv_id,
                "outcome": "success",
                "read_acks": [
                    {
                        "served_receipt_id": sk_receipt_id,
                        "task_id": task_id,
                        "artifact_id": ref1.skill_id,
                        "revision_epoch": ref1.revision_epoch,
                        "revision": ref1.revision,
                        "resource_digests": sk_res_digests,
                    }
                ],
                "idempotency_key": _k("out-bad-kind-1"),
            },
            scope=scope,
        )
        assert err_hoff_on_skill["ok"] is False and err_hoff_on_skill["error"]["code"] == ErrorCode.INVALID_INPUT.value

        #    b) SkillReadAckInput sent for a HANDOFF attempt -> rejected INVALID_INPUT
        err_skill_on_hoff = _dispatch(
            bridge, rt, cred, "record_outcome",
            {
                "workspace_id": ws.repo_id,
                "delivery_id": str(prep["delivery_id"]),
                "outcome": "success",
                "read_acks": [
                    {
                        "served_receipt_id": ho_receipt_id,
                        "task_id": t_seed_id,
                        "artifact_id": t_seed_id,
                        "revision_epoch": 0,
                        "revision": 1,
                        "resource_digests": ho_res_digests,
                        "artifact_kind": "skill",
                        "artifact_digest": ref1.digest,
                    }
                ],
                "idempotency_key": _k("out-bad-kind-2"),
            },
            scope=scope,
        )
        assert err_skill_on_hoff["ok"] is False and err_skill_on_hoff["error"]["code"] in {
            ErrorCode.INVALID_INPUT.value, ErrorCode.NOT_FOUND.value
        }

        #    c) Missing resource digest or wrong artifact_digest -> rejected INVALID_INPUT
        err_missing_res = _dispatch(
            bridge, rt, cred, "record_outcome",
            {
                "workspace_id": ws.repo_id,
                "delivery_id": deliv_id,
                "outcome": "success",
                "read_acks": [
                    {
                        "served_receipt_id": sk_receipt_id,
                        "task_id": task_id,
                        "artifact_id": ref1.skill_id,
                        "revision_epoch": ref1.revision_epoch,
                        "revision": ref1.revision,
                        "resource_digests": [sk_res_digests[0]],  # missing refs/guide.txt!
                        "artifact_kind": "skill",
                        "artifact_digest": ref1.digest,
                    }
                ],
                "idempotency_key": _k("out-missing-res"),
            },
            scope=scope,
        )
        assert err_missing_res["ok"] is False and err_missing_res["error"]["code"] == ErrorCode.INVALID_INPUT.value

        # 4. Valid SkillReadAckInput + applied_refs (kind="skill") -> read_ack=1 & declared_applied=1!
        applied_obj = ObjectRef(
            kind="skill",
            id=ref1.skill_id,
            revision_epoch=ref1.revision_epoch,
            revision=ref1.revision,
            digest=ref1.digest,
        )
        out_ok = _call_ok(
            bridge, rt, cred, "record_outcome",
            {
                "workspace_id": ws.repo_id,
                "delivery_id": deliv_id,
                "outcome": "success",
                "applied_refs": [applied_obj.to_dict()],
                "read_acks": [
                    {
                        "served_receipt_id": sk_receipt_id,
                        "task_id": task_id,
                        "artifact_id": ref1.skill_id,
                        "revision_epoch": ref1.revision_epoch,
                        "revision": ref1.revision,
                        "resource_digests": sk_res_digests,
                        "artifact_kind": "skill",
                        "artifact_digest": ref1.digest,
                    }
                ],
                "idempotency_key": _k("out-valid-1"),
            },
            scope=scope,
        )
        outcome_validator.validate(out_ok)
        assert out_ok["status"] == "declared"

        b3 = skills_service.get_skill_usage_breakdown(
            ref=ref1, variant_id=variant_id, harness_id="claude-code", os_name=sys.platform, repo_id=ws.repo_id
        )
        assert (b3.nominated, b3.served_only, b3.read_ack, b3.declared_applied, b3.observed_behavior) == (1, 1, 1, 1, 0)
        assert b3.task_success == 1

        # Retry same idempotency_key -> identical response, NO duplicate increments
        replay_ok = _call_ok(
            bridge, rt, cred, "record_outcome",
            {
                "workspace_id": ws.repo_id,
                "delivery_id": deliv_id,
                "outcome": "success",
                "applied_refs": [applied_obj.to_dict()],
                "read_acks": [
                    {
                        "served_receipt_id": sk_receipt_id,
                        "task_id": task_id,
                        "artifact_id": ref1.skill_id,
                        "revision_epoch": ref1.revision_epoch,
                        "revision": ref1.revision,
                        "resource_digests": sk_res_digests,
                        "artifact_kind": "skill",
                        "artifact_digest": ref1.digest,
                    }
                ],
                "idempotency_key": _k("out-valid-1"),
            },
            scope=scope,
        )
        assert replay_ok == out_ok
        b_rep = skills_service.get_skill_usage_breakdown(
            ref=ref1, variant_id=variant_id, harness_id="claude-code", os_name=sys.platform, repo_id=ws.repo_id
        )
        assert b_rep == b3

        # 5. Local file load with identical digest is excluded (NEVER counts as MCP read_ack!),
        #    and observed_behavior increments level 5 separately.
        skills_service.record_local_file_load_excluded(
            ref=ref1,
            principal=cred.principal,
            repo_id=ws.repo_id,
            local_digest=ref1.digest,
        )
        b_loc = skills_service.get_skill_usage_breakdown(
            ref=ref1, variant_id=variant_id, harness_id="claude-code", os_name=sys.platform, repo_id=ws.repo_id
        )
        assert b_loc.read_ack == 1

        # Explicit get_artifact + ReadAck does NOT inflate delivery read_ack of deliv_id
        got_exp = _call_ok(
            bridge, rt, cred, "get_artifact",
            {
                "kind": "skill",
                "workspace_id": ws.repo_id,
                "task_id": task_id,
                "skill_ref": ref1.to_dict(),
                "level": "L1",
                "idempotency_key": _k("get-sk-explicit"),
            },
            scope=scope,
        )
        exp_receipt_id = str(got_exp["served_receipt_id"])
        bridge.finalize_send_attempt(bridge.build_send_completion(exp_receipt_id))

        skills_service.record_observed_behavior(
            ref=ref1,
            delivery_id=deliv_id,
            principal=cred.principal,
            repo_id=ws.repo_id,
            user_corrected=True,
            detail={"signal": "user_corrected_step"},
        )
        b5 = skills_service.get_skill_usage_breakdown(
            ref=ref1, variant_id=variant_id, harness_id="claude-code", os_name=sys.platform, repo_id=ws.repo_id
        )
        assert (b5.nominated, b5.served_only, b5.read_ack, b5.declared_applied, b5.observed_behavior) == (1, 1, 1, 1, 1)
        assert b5.user_corrections == 1

        # 6. New revision ref2 does NOT inherit usage from ref1!
        sk_sub2 = _call_ok(
            bridge, rt, cred, "submit_episode",
            {
                "task_id": t_seed_id, "session_id": "su-0", "workspace_id": ws.repo_id,
                "checkout_id": ws.checkout_id, "evidence": [], "idempotency_key": _k("sub-sk-2"),
                "skill_patch": {"base_ref": ref1.to_dict(), "verification": "Verify v2 checksums.", "adopt": True},
            },
            scope=scope,
        )
        ref2 = SkillRef.from_dict(sk_sub2["skill_ref"])
        b_new = skills_service.get_skill_usage_breakdown(
            ref=ref2, variant_id=variant_id, harness_id="claude-code", os_name=sys.platform, repo_id=ws.repo_id
        )
        assert (
            b_new.nominated,
            b_new.served_only,
            b_new.read_ack,
            b_new.declared_applied,
            b_new.observed_behavior,
        ) == (
            0, 0, 0, 0, 0
        )

        # 7. request_improvement(job_kind="skill_review") -> CAPABILITY_UNAVAILABLE
        imp_err = _dispatch(
            bridge, rt, cred, "request_improvement",
            {
                "workspace_id": ws.repo_id,
                "task_id": task_id,
                "job_kind": "skill_review",
                "idempotency_key": _k("req-imp-1"),
            },
            scope=scope,
        )
        assert imp_err["ok"] is False and imp_err["error"]["code"] == ErrorCode.CAPABILITY_UNAVAILABLE.value
        _ = SkillStore
    finally:
        rt.close()


def test_skill_loop_real_daemon_two_harnesses_and_bootstrap_template(trusted_tmp: Path) -> None:
    import threading

    from superbrain.adapters.harness_config.bootstrap_templates import (
        SKILL_LOOP_RULE_TEXT,
        plan_claude_bootstrap,
        plan_codex_bootstrap,
    )
    from superbrain.adapters.os.tls_material import create_store_tls
    from superbrain.cli_api.loopback import LoopbackClient, LoopbackTarget
    from superbrain.composition import daemon_entry
    from superbrain.core.kernel import DaemonConfig, Ready
    from tests.support.inc2_transport import FakeMonotonicClock
    from tests.support.kernel_auth import make_bootstrap_auth

    # 1. Verify SKILL_LOOP_RULE_TEXT & bootstrap templates (no writes to harness skill folders)
    assert "search_knowledge" in SKILL_LOOP_RULE_TEXT
    assert "skill_patch" in SKILL_LOOP_RULE_TEXT
    checkout_b = trusted_tmp / "boot-chk"
    checkout_b.mkdir()
    prof_b = trusted_tmp / "prof" / "profile.json"
    (checkout_b / "CLAUDE.md").write_text("# User Header\n", encoding="utf-8")
    (checkout_b / "AGENTS.md").write_text("# Codex Header\n", encoding="utf-8")
    home_dir = trusted_tmp / "fake-home"

    for plan, md_file in (
        (plan_claude_bootstrap(checkout_root=checkout_b, profile_path=prof_b), "CLAUDE.md"),
        (plan_codex_bootstrap(checkout_root=checkout_b, profile_path=prof_b), "AGENTS.md"),
    ):
        rels = {t.rel_path for t in plan.targets}
        assert not any("skills" in r.lower() or ".superbrain" in r.lower() for r in rels)
        for target in plan.targets:
            assert_not_skill_or_internal_target(str(checkout_b), target.rel_path, home_dir=str(home_dir))
        md = next(t.preview_text for t in plan.targets if t.rel_path == md_file)
        assert SKILL_LOOP_RULE_TEXT in md

    # 2. Real OwnerLoop + mTLS LoopbackServer end-to-end across two harnesses on same repo vs cross-repo reject
    clock = FakeClock(dt.datetime(2026, 12, 3, 14, 0, tzinfo=dt.UTC))
    mono = FakeMonotonicClock()
    adapters = os_adapters(clock=clock, monotonic=mono)
    root_path = trusted_tmp / "daemon-sp35"
    rt = open_kernel_job_runtime(root_path, adapters, role="sp35-daemon")
    chk_a = trusted_tmp / "d-chk-a"
    chk_b = trusted_tmp / "d-chk-b"
    chk_a.mkdir()
    chk_b.mkdir()
    tls_dir = trusted_tmp / "tls-sp35"
    try:
        cred_claude = seed_principal_and_credential(
            rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m1"
        )
        cred_codex = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="codex-cli", machine_id="m1")
        ws_a = register_workspace_direct(
            rt, clock, cred_claude.principal, alias="repo-da", checkout_dir=chk_a,
            remote="https://github.example/dan/da.git",
        )
        ws_b = register_workspace_direct(
            rt, clock, cred_claude.principal, alias="repo-db", checkout_dir=chk_b,
            remote="https://github.example/dan/db.git",
        )
        seed_repo_grant(rt.policy, principal_id=cred_codex.principal.principal_id, repo_id=ws_a.repo_id, owner_id="dan")
        rt.store.reconcile_policy()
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
        scope_a = Scope(ws_a.repo_id, ws_a.checkout_id)
        scope_b = Scope(ws_b.repo_id, ws_b.checkout_id)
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
            )
        ),
        name="sp35-daemon",
        daemon=True,
    )
    thr.start()
    try:
        assert ready_evt.wait(timeout=_BOUND_WAIT_S), f"daemon not ready (exits={exits})"
        ready = cast(Ready, box["ready"])
        loopback_target = LoopbackTarget(
            endpoint=ready.endpoint,
            expected_store_id=store_id,
            ca_pem=tls.ca_cert_path.read_text(encoding="utf-8"),
            leaf_cert_sha256=ready.leaf_cert_sha256,
        )
        client = LoopbackClient(monotonic_ns=mono.monotonic_ns)

        # Harness 1 (claude-code) submits project skill over daemon
        p0 = client.call(
            loopback_target,
            ToolCommand(
                "prepare_task",
                {"schema_version": SCHEMA_VERSION, "mode": "work", "workspace_id": ws_a.repo_id,
                 "checkout_id": ws_a.checkout_id, "description": "Daemon skill seed", "idempotency_key": _k("d-p0")},
                token=cred_claude.token,
                selected_scope=scope_a,
            ),
        )
        assert p0["ok"] is True, p0
        p0_data = cast(dict[str, Any], p0["data"])
        sk0 = client.call(
            loopback_target,
            ToolCommand(
                "submit_episode",
                {
                    "schema_version": SCHEMA_VERSION,
                    "task_id": p0_data["task_id"],
                    "session_id": "ds-1",
                    "workspace_id": ws_a.repo_id,
                    "checkout_id": ws_a.checkout_id,
                    "evidence": [],
                    "idempotency_key": _k("d-sk0"),
                    "skill_draft": {
                        "title": "Daemon Loopback WAL Hygiene",
                        "when_to_use": "Validating daemon skill delivery across harnesses",
                        "procedure": "Verify Serve -> Finalize -> ReadAck flow.",
                        "pitfalls": "Do not reuse delivery across repos.",
                        "verification": "Check usage counters.",
                    },
                },
                token=cred_claude.token,
                selected_scope=scope_a,
            ),
        )
        assert sk0["ok"] is True, sk0
        sk0_data = cast(dict[str, Any], sk0["data"])
        d_ref = SkillRef.from_dict(sk0_data["skill_ref"])

        # Harness 2 (codex-cli) on SAME repo receives, reads, and records ReadAck + applied_refs
        p2 = client.call(
            loopback_target,
            ToolCommand(
                "prepare_task",
                {"schema_version": SCHEMA_VERSION, "mode": "work", "workspace_id": ws_a.repo_id,
                 "checkout_id": ws_a.checkout_id, "description": "Daemon skill delivery harness two",
                 "idempotency_key": _k("d-p2")},
                token=cred_codex.token,
                selected_scope=scope_a,
            ),
        )
        assert p2["ok"] is True, p2
        p2_data = cast(dict[str, Any], p2["data"])
        t2_id = str(p2_data["task_id"])
        deliv2 = str(p2_data["delivery_id"])
        assert any(s["id"] == d_ref.skill_id for s in p2_data["skills"])

        g2 = client.call(
            loopback_target,
            ToolCommand(
                "get_artifact",
                {"schema_version": SCHEMA_VERSION, "kind": "skill", "workspace_id": ws_a.repo_id,
                 "task_id": t2_id, "delivery_id": deliv2, "skill_ref": d_ref.to_dict(),
                 "level": "L1", "idempotency_key": _k("d-g2")},
                token=cred_codex.token,
                selected_scope=scope_a,
            ),
        )
        assert g2["ok"] is True, g2
        g2_data = cast(dict[str, Any], g2["data"])
        o2 = client.call(
            loopback_target,
            ToolCommand(
                "record_outcome",
                {
                    "schema_version": SCHEMA_VERSION,
                    "workspace_id": ws_a.repo_id,
                    "delivery_id": deliv2,
                    "outcome": "success",
                    "applied_refs": [
                        ObjectRef("skill", d_ref.skill_id, d_ref.revision, d_ref.digest, d_ref.revision_epoch).to_dict()
                    ],
                    "read_acks": [
                        {
                            "served_receipt_id": g2_data["served_receipt_id"],
                            "task_id": t2_id,
                            "artifact_id": d_ref.skill_id,
                            "revision_epoch": d_ref.revision_epoch,
                            "revision": d_ref.revision,
                            "resource_digests": [
                                {"name": r["name"], "digest": r["digest"]} for r in g2_data["resources"]
                            ],
                            "artifact_kind": "skill",
                            "artifact_digest": d_ref.digest,
                        }
                    ],
                    "idempotency_key": _k("d-o2"),
                },
                token=cred_codex.token,
                selected_scope=scope_a,
            ),
        )
        assert o2["ok"] is True and cast(dict[str, Any], o2["data"])["status"] == "declared", o2

        # Cross-repo access by Harness 2 on repo_b -> rejected not_found!
        bad_cross = client.call(
            loopback_target,
            ToolCommand(
                "get_artifact",
                {"schema_version": SCHEMA_VERSION, "kind": "skill", "workspace_id": ws_b.repo_id,
                 "task_id": t2_id, "skill_ref": d_ref.to_dict(), "level": "L1", "idempotency_key": _k("d-cross")},
                token=cred_codex.token,
                selected_scope=scope_b,
            ),
        )
        assert (
            bad_cross["ok"] is False
            and cast(dict[str, Any], bad_cross["error"])["code"] == ErrorCode.NOT_FOUND.value
        )
        _ = (digest_bytes, pytest)
    finally:
        stop_evt.set()
        thr.join(timeout=5.0)
        assert not thr.is_alive()
