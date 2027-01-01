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

        # 2. Level 2: get_artifact (delivery, L1 and L2) + finalize_send_attempt -> served_only=1, read_ack STILL 0!
        got_sk = _call_ok(
            bridge, rt, cred, "get_artifact",
            {
                "kind": "skill",
                "workspace_id": ws.repo_id,
                "task_id": task_id,
                "delivery_id": deliv_id,
                "skill_ref": ref1.to_dict(),
                "level": "L1",
                "idempotency_key": _k("get-sk-deliv-l1"),
            },
            scope=scope,
        )
        assert [r["name"] for r in got_sk["resources"]] == ["SKILL.md"]
        bridge.finalize_send_attempt(bridge.build_send_completion(str(got_sk["served_receipt_id"])))

        got_sk_l2 = _call_ok(
            bridge, rt, cred, "get_artifact",
            {
                "kind": "skill",
                "workspace_id": ws.repo_id,
                "task_id": task_id,
                "delivery_id": deliv_id,
                "skill_ref": ref1.to_dict(),
                "level": "L2",
                "idempotency_key": _k("get-sk-deliv"),
            },
            scope=scope,
        )
        sk_receipt_id = str(got_sk_l2["served_receipt_id"])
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

        # Simulate disconnected session after served -> L1 + L2 in 1 delivery counts served_only == 1, read_ack == 0!
        b2 = skills_service.get_skill_usage_breakdown(
            ref=ref1, variant_id=variant_id, harness_id="claude-code", os_name=sys.platform, repo_id=ws.repo_id
        )
        assert (b2.nominated, b2.served_only, b2.read_ack, b2.declared_applied, b2.observed_behavior) == (1, 1, 0, 0, 0)

        sk_res_digests: list[JsonValue] = [
            {"name": r["name"], "digest": r["digest"]} for r in got_sk_l2["resources"]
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
    order = ("call prepare_task", "call submit_episode", "then record_outcome")
    steps = [SKILL_LOOP_RULE_TEXT.index(part) for part in order]
    assert steps == sorted(steps)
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


def test_sp36_usage_read_acks_explicit_cross_deliv_monotonic_dedup_os_slice_and_outcome_replay(
    trusted_tmp: Path,
) -> None:
    import sqlite3

    from superbrain.adapters.os import os_adapters
    from superbrain.application.skills import SkillService
    from superbrain.composition._daemon_handoff_factory import build_default_handoff_domain
    from superbrain.composition.kernel_bridge import KernelBridge
    from superbrain.core.errors import BrainError
    from superbrain.core.kernel import Scope, SkillRef
    from superbrain.core.wire import normalize_call
    from superbrain.storage.skills import SkillStore
    from tests.support.inc2_fixture import open_kernel_job_runtime
    from tests.support.inc2_transport import register_workspace_direct
    from tests.support.kernel_auth import seed_principal_and_credential

    clock = FakeClock(dt.datetime(2026, 12, 4, 12, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp36-usage"
    chk_a = trusted_tmp / "chk-ua"
    chk_b = trusted_tmp / "chk-ub"
    chk_a.mkdir()
    chk_b.mkdir()
    rt = open_kernel_job_runtime(root_path, adapters, role="sp36-usage")
    try:
        cred = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m1")
        ws_a = register_workspace_direct(
            rt, clock, cred.principal, alias="repo-ua", checkout_dir=chk_a, remote="https://github.example/dan/ua.git"
        )
        ws_b = register_workspace_direct(
            rt, clock, cred.principal, alias="repo-ub", checkout_dir=chk_b, remote="https://github.example/dan/ub.git"
        )
        rt.store.reconcile_policy()
        scope_a = Scope(ws_a.repo_id, ws_a.checkout_id)
        scope_b = Scope(ws_b.repo_id, ws_b.checkout_id)
        domain = build_default_handoff_domain(rt=rt, clock=clock, writer_epoch=rt.lease.epoch)
        bridge = KernelBridge(store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=domain)

        t_seed = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws_a.repo_id, "checkout_id": ws_a.checkout_id,
             "description": "seed usage skill", "idempotency_key": _k("u36-seed")},
            scope=scope_a,
        )["task_id"]
        sk = _call_ok(
            bridge, rt, cred, "submit_episode",
            {
                "task_id": t_seed, "session_id": "s-u1", "workspace_id": ws_a.repo_id,
                "checkout_id": ws_a.checkout_id, "evidence": [], "idempotency_key": _k("u36-sk"),
                "skill_draft": {
                    "title": "Usage Event Ledger Discipline",
                    "when_to_use": "Recording skill usage acks and outcomes",
                    "procedure": "Always include served_receipt_id.",
                    "pitfalls": "Avoid duplicate ack counting.",
                    "verification": "Check monotonic level.",
                    "tags": ["usage", "ledger"],
                },
            },
            scope=scope_a,
        )
        s_ref = SkillRef.from_dict(sk["skill_ref"])

        w1 = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws_a.repo_id, "checkout_id": ws_a.checkout_id,
             "description": "Usage event ledger work 1", "idempotency_key": _k("u36-w1")},
            scope=scope_a,
        )
        w2 = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws_a.repo_id, "checkout_id": ws_a.checkout_id,
             "description": "Usage event ledger work 2", "idempotency_key": _k("u36-w2")},
            scope=scope_a,
        )
        d1_id = str(w1["delivery_id"])
        d2_id = str(w2["delivery_id"])
        t1_id = str(w1["task_id"])

        # M2: artifact_kind=null in read_ack MUST raise INVALID_INPUT during wire normalization
        with pytest.raises(BrainError) as exc_null:
            normalize_call(
                "record_outcome",
                {
                    "schema_version": SCHEMA_VERSION,
                    "workspace_id": ws_a.repo_id,
                    "delivery_id": d1_id,
                    "outcome": "success",
                    "read_acks": [
                        {
                            "served_receipt_id": "rcpt-fake",
                            "task_id": t1_id,
                            "artifact_id": s_ref.skill_id,
                            "revision_epoch": 0,
                            "revision": 1,
                            "resource_digests": [],
                            "artifact_kind": None,
                            "artifact_digest": s_ref.digest,
                        }
                    ],
                    "idempotency_key": _k("u36-null"),
                },
                cred.principal,
                selected_scope=scope_a,
            )
        assert exc_null.value.code is ErrorCode.INVALID_INPUT

        # Delivery L1 get_artifact on w1, plus EXPLICIT L1 get_artifact (no delivery_id) on w1
        g_deliv = _call_ok(
            bridge, rt, cred, "get_artifact",
            {"kind": "skill", "workspace_id": ws_a.repo_id, "task_id": t1_id,
             "delivery_id": d1_id, "skill_ref": s_ref.to_dict(), "level": "L1", "idempotency_key": _k("u36-gd")},
            scope=scope_a,
        )
        bridge.finalize_send_attempt(bridge.build_send_completion(str(g_deliv["served_receipt_id"])))
        g_explicit = _call_ok(
            bridge, rt, cred, "get_artifact",
            {"kind": "skill", "workspace_id": ws_a.repo_id, "task_id": t1_id,
             "skill_ref": s_ref.to_dict(), "level": "L1", "idempotency_key": _k("u36-ge")},
            scope=scope_a,
        )
        bridge.finalize_send_attempt(bridge.build_send_completion(str(g_explicit["served_receipt_id"])))
        ack_deliv = {
            "served_receipt_id": g_deliv["served_receipt_id"],
            "task_id": t1_id,
            "artifact_id": s_ref.skill_id,
            "revision_epoch": s_ref.revision_epoch,
            "revision": s_ref.revision,
            "resource_digests": [{"name": r["name"], "digest": r["digest"]} for r in g_deliv["resources"]],
            "artifact_kind": "skill",
            "artifact_digest": s_ref.digest,
        }
        ack_explicit = {
            "served_receipt_id": g_explicit["served_receipt_id"],
            "task_id": t1_id,
            "artifact_id": s_ref.skill_id,
            "revision_epoch": s_ref.revision_epoch,
            "revision": s_ref.revision,
            "resource_digests": [{"name": r["name"], "digest": r["digest"]} for r in g_explicit["resources"]],
            "artifact_kind": "skill",
            "artifact_digest": s_ref.digest,
        }

        # submit_episode with delivery skill read_ack records level-3 read_ack;
        # submitting explicit read_ack records explicit event without mutating w1's delivery_id;
        # submitting ack_deliv against d2_id (cross-delivery) raises NOT_FOUND!
        _call_ok(
            bridge, rt, cred, "submit_episode",
            {"task_id": t1_id, "session_id": "s-w1", "workspace_id": ws_a.repo_id,
             "checkout_id": ws_a.checkout_id, "evidence": [], "read_acks": [ack_deliv, ack_explicit],
             "idempotency_key": _k("u36-sub-ack")},
            scope=scope_a,
        )

        applied_obj: dict[str, JsonValue] = {
            "kind": "skill",
            "id": s_ref.skill_id,
            "revision_epoch": s_ref.revision_epoch,
            "revision": s_ref.revision,
            "digest": s_ref.digest,
        }
        out_key = _k("u36-out1")
        out1 = _call_ok(
            bridge, rt, cred, "record_outcome",
            {
                "workspace_id": ws_a.repo_id,
                "delivery_id": d1_id,
                "outcome": "success",
                "applied_refs": [applied_obj, applied_obj],
                "read_acks": [ack_deliv],
                "idempotency_key": out_key,
            },
            scope=scope_a,
        )
        assert out1["status"] == "declared"

        # Cross-delivery read_ack on d2 referencing w1's receipt -> NOT_FOUND!
        bad_cross_ack = _dispatch(
            bridge, rt, cred, "record_outcome",
            {
                "workspace_id": ws_a.repo_id,
                "delivery_id": d2_id,
                "outcome": "success",
                "read_acks": [ack_deliv],
                "idempotency_key": _k("u36-xdeliv"),
            },
            scope=scope_a,
        )
        assert bad_cross_ack["ok"] is False and bad_cross_ack["error"]["code"] == ErrorCode.NOT_FOUND.value

        # Level-5 observed_behavior + usage breakdown & os_name slicing via SkillUsageService
        usage_svc = SkillService(skills=SkillStore(rt.store, rt.policy), policy=rt.policy, clock=clock)
        usage_svc.record_observed_behavior(
            ref=s_ref,
            delivery_id=d1_id,
            principal=cred.principal,
            repo_id=ws_a.repo_id,
            detail={"tests_passed": True},
        )
        # Lower-level record_outcome on d2 must NOT regress observed_behavior; applied_refs deduped!
        out2 = _call_ok(
            bridge, rt, cred, "record_outcome",
            {
                "workspace_id": ws_a.repo_id,
                "delivery_id": d2_id,
                "outcome": "success",
                "applied_refs": [applied_obj],
                "idempotency_key": _k("u36-out2"),
            },
            scope=scope_a,
        )
        assert out2["status"] == "declared"

        bd_all = usage_svc.get_skill_usage_breakdown(
            ref=s_ref, variant_id="default", harness_id="claude-code", repo_id=ws_a.repo_id, os_name=None
        )
        bd_wrong_os = usage_svc.get_skill_usage_breakdown(
            ref=s_ref,
            variant_id="default",
            harness_id="claude-code",
            repo_id=ws_a.repo_id,
            os_name="sp36-nonexistent-os",
        )
        assert bd_all.nominated == 2
        assert bd_all.read_ack == 1  # ack_deliv deduped across submit_episode + record_outcome; explicit kept separate
        assert bd_all.declared_applied == 2  # d1 (deduped s_ref, s_ref) + d2
        assert bd_all.observed_behavior == 1
        assert bd_wrong_os.nominated == 0 and bd_wrong_os.read_ack == 0 and bd_wrong_os.declared_applied == 0

        # Inspect explicit read_ack delivery_id IS NULL & single event per served_receipt_id
        conn = sqlite3.connect(str(rt.store.root.store_db))
        try:
            exp_deliv_id = conn.execute(
                "SELECT delivery_id FROM skill_usage_events WHERE served_receipt_id = ?",
                (g_explicit["served_receipt_id"],),
            ).fetchone()[0]
            assert exp_deliv_id is None
            ra_cnt = conn.execute(
                "SELECT COUNT(*) FROM skill_usage_events WHERE served_receipt_id = ?",
                (g_deliv["served_receipt_id"],),
            ).fetchone()[0]
            assert ra_cnt == 1
        finally:
            conn.close()

        # I5: record_outcome replay after repo_grant revocation -> NOT_FOUND
        with rt.policy._immediate() as db:
            db.execute(
                "DELETE FROM repo_grant WHERE principal_id = ? AND repo_id = ?",
                (cred.principal.principal_id, ws_a.repo_id),
            )
        rt.store.reconcile_policy()
        bad_rep_rev = _dispatch(
            bridge,
            rt,
            cred,
            "record_outcome",
            {
                "workspace_id": ws_a.repo_id,
                "delivery_id": d1_id,
                "outcome": "success",
                "applied_refs": [applied_obj, applied_obj],
                "read_acks": [ack_deliv],
                "idempotency_key": out_key,
            },
            scope=scope_a,
        )
        assert bad_rep_rev["ok"] is False and bad_rep_rev["error"]["code"] == ErrorCode.NOT_FOUND.value
        _ = scope_b
    finally:
        rt.close()


def test_codex_remediation_i7_i12(trusted_tmp: Path) -> None:
    import sqlite3

    from superbrain.composition._daemon_handoff_factory import build_default_handoff_domain
    from superbrain.core.errors import BrainError
    from superbrain.core.kernel import (
        SkillScope,
        SkillSource,
        StoredResult,
        compute_skill_closure_digest,
        render_skill_md,
    )
    from superbrain.storage.skills import SkillStore

    clock = FakeClock(dt.datetime(2026, 12, 5, 12, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp36-codex-usage"
    chk_1 = trusted_tmp / "chk-u7-1"
    chk_2 = trusted_tmp / "chk-u7-2"
    chk_1.mkdir()
    chk_2.mkdir()
    rt = open_kernel_job_runtime(root_path, adapters, role="sp36-codex-usage")
    try:
        cred = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m1")
        ws_1 = register_workspace_direct(
            rt, clock, cred.principal, alias="u-c1", checkout_dir=chk_1, remote="https://github.example/dan/u7.git"
        )
        ws_2 = register_workspace_direct(
            rt, clock, cred.principal, alias="u-c2", checkout_dir=chk_2, remote="https://github.example/dan/u7.git"
        )
        assert ws_2.repo_id == ws_1.repo_id
        rt.store.reconcile_policy()
        scope_1 = Scope(ws_1.repo_id, ws_1.checkout_id)
        scope_2 = Scope(ws_2.repo_id, ws_2.checkout_id)
        domain = build_default_handoff_domain(rt=rt, clock=clock, writer_epoch=rt.lease.epoch)
        assert domain is not None
        bridge = KernelBridge(store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=domain)
        skills = SkillStore(rt.store, rt.policy)

        def _seed(skill_id: str, fam: str, title: str, kw: str) -> SkillRef:
            md = render_skill_md(
                title=title, when_to_use=f"Handle {kw}", procedure=f"Run {kw}.", pitfalls="None", verification="Ok"
            )
            dig, _ = compute_skill_closure_digest(skill_md_bytes=md, resources=())
            ref = SkillRef(skill_id, 0, 1, dig)
            skills.create_and_activate_revision(
                ref=ref, family_id=fam, variant_key="default", owner_id="dan",
                scope=SkillScope.PROJECT, repo_key=ws_1.repo_id, source=SkillSource.AGENT_REPORTED,
                title=title, l0_summary=f"Handle {kw}", skill_md_bytes=md, resources=(),
                tags=(kw,), capabilities=(), principal_id=cred.principal.principal_id,
                approval_id=f"apr-{skill_id}", now=clock.now(),
            )
            return ref

        ref_deliv = _seed("sk-i12-del", "fam-i12-del", "Delivered xyzdeliv Target", "xyzdeliv")
        ref_nom_only = _seed("sk-i12-nomonly", "fam-i12-nomonly", "NominatedOnly xyzdeliv", "xyzdeliv")
        ref_exp = _seed("sk-i12-exp", "fam-i12-exp", "Explicit xyzexplicit Only", "xyzexplicit")
        ref_exp_unacked = _seed("sk-i12-expu", "fam-i12-expu", "ExplicitUnacked xyzexpu", "xyzexpu")
        ref_other = _seed("sk-i12-oth", "fam-i12-oth", "OtherDelivery xyzotheronly", "xyzotheronly")

        # Deliver ONLY ref_other in w_other
        w_other = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws_1.repo_id, "checkout_id": ws_1.checkout_id,
             "description": "xyzotheronly unrelated", "idempotency_key": _k("i12-woth")},
            scope=scope_1,
        )
        assert any(s["id"] == ref_other.skill_id for s in w_other["skills"])

        # Deliver ref_deliv + ref_nom_only in w_prov (ref_exp, ref_exp_unacked, ref_other NOT nominated)
        w_prov = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws_1.repo_id, "checkout_id": ws_1.checkout_id,
             "description": "xyzdeliv targeted work", "idempotency_key": _k("i12-wprov")},
            scope=scope_1,
        )
        prov_ids = {s["id"] for s in w_prov["skills"]}
        assert ref_deliv.skill_id in prov_ids and ref_nom_only.skill_id in prov_ids
        assert ref_exp.skill_id not in prov_ids
        assert ref_exp_unacked.skill_id not in prov_ids
        assert ref_other.skill_id not in prov_ids
        d_prov = str(w_prov["delivery_id"])
        t_prov = str(w_prov["task_id"])

        # Fetch + ACK ONLY ref_deliv via delivery mode; leave ref_nom_only nominated-only!
        g_deliv = _call_ok(
            bridge, rt, cred, "get_artifact",
            {"kind": "skill", "workspace_id": ws_1.repo_id, "task_id": t_prov, "delivery_id": d_prov,
             "skill_ref": ref_deliv.to_dict(), "level": "L1", "idempotency_key": _k("i12-gdeliv")},
            scope=scope_1,
        )
        bridge.finalize_send_attempt(bridge.build_send_completion(str(g_deliv["served_receipt_id"])))
        ack_deliv = {
            "served_receipt_id": g_deliv["served_receipt_id"],
            "task_id": t_prov,
            "artifact_kind": "skill",
            "artifact_id": ref_deliv.skill_id,
            "revision_epoch": ref_deliv.revision_epoch,
            "revision": ref_deliv.revision,
            "artifact_digest": ref_deliv.digest,
            "resource_digests": [{"name": r["name"], "digest": r["digest"]} for r in g_deliv["resources"]],
        }

        # Explicit get_artifact + ReadAck for ref_exp; explicit served_only WITHOUT ReadAck for ref_exp_unacked
        g_exp = _call_ok(
            bridge, rt, cred, "get_artifact",
            {"kind": "skill", "workspace_id": ws_1.repo_id, "task_id": t_prov,
             "skill_ref": ref_exp.to_dict(), "level": "L1", "idempotency_key": _k("i12-gexp")},
            scope=scope_1,
        )
        bridge.finalize_send_attempt(bridge.build_send_completion(str(g_exp["served_receipt_id"])))
        g_exp_u = _call_ok(
            bridge, rt, cred, "get_artifact",
            {"kind": "skill", "workspace_id": ws_1.repo_id, "task_id": t_prov,
             "skill_ref": ref_exp_unacked.to_dict(), "level": "L1", "idempotency_key": _k("i12-gexpu")},
            scope=scope_1,
        )
        bridge.finalize_send_attempt(bridge.build_send_completion(str(g_exp_u["served_receipt_id"])))
        ack_exp = {
            "served_receipt_id": g_exp["served_receipt_id"],
            "task_id": t_prov,
            "artifact_kind": "skill",
            "artifact_id": ref_exp.skill_id,
            "revision_epoch": ref_exp.revision_epoch,
            "revision": ref_exp.revision,
            "artifact_digest": ref_exp.digest,
            "resource_digests": [{"name": r["name"], "digest": r["digest"]} for r in g_exp["resources"]],
        }

        def _obj(ref: SkillRef) -> dict[str, JsonValue]:
            return {
                "kind": "skill", "id": ref.skill_id,
                "revision_epoch": ref.revision_epoch, "revision": ref.revision, "digest": ref.digest,
            }

        out_key = _k("i7-i12-out")
        out_args: dict[str, JsonValue] = {
            "workspace_id": ws_1.repo_id,
            "delivery_id": d_prov,
            "outcome": "success",
            "applied_refs": [
                _obj(ref_deliv), _obj(ref_nom_only), _obj(ref_exp), _obj(ref_exp_unacked), _obj(ref_other)
            ],
            "read_acks": [ack_deliv, ack_exp],
            "idempotency_key": out_key,
        }
        res_out = _call_ok(bridge, rt, cred, "record_outcome", out_args, scope=scope_1)

        # I12: Check declared_applied read_mode provenance in skill_usage & skill_usage_events for d_prov
        conn = sqlite3.connect(str(rt.store.root.store_db))
        try:
            u_rows = conn.execute(
                "SELECT skill_id, read_mode, level FROM skill_usage WHERE delivery_id = ?",
                (d_prov,),
            ).fetchall()
            u_by_id = {str(r[0]): (r[1], str(r[2])) for r in u_rows}
            assert u_by_id[ref_deliv.skill_id] == ("delivery", "declared_applied")
            assert u_by_id[ref_nom_only.skill_id] == (None, "declared_applied")
            assert u_by_id[ref_exp.skill_id] == ("explicit", "declared_applied")
            assert u_by_id[ref_exp_unacked.skill_id] == (None, "declared_applied")
            assert u_by_id[ref_other.skill_id] == (None, "declared_applied")
            ev_rows = conn.execute(
                "SELECT skill_id, detail_json FROM skill_usage_events "
                "WHERE delivery_id = ? AND level = 'declared_applied'",
                (d_prov,),
            ).fetchall()
            src_by_id = {str(r[0]): json.loads(str(r[1]))["applied_read_source"] for r in ev_rows}
            assert src_by_id[ref_deliv.skill_id] == "delivery"
            assert src_by_id[ref_nom_only.skill_id] == "unserved"
            assert src_by_id[ref_exp.skill_id] == "explicit"
            assert src_by_id[ref_exp_unacked.skill_id] == "unserved"
            assert src_by_id[ref_other.skill_id] == "unserved"
        finally:
            conn.close()

        # I7: Same key + switched selected_scope (scope_2) -> IDEMPOTENCY_CONFLICT (SP2-4 contract);
        #     render_stored(outcome_result, scope_2) & fresh-key record_outcome from scope_2 -> NOT_FOUND!
        rep_wrong_chk = _dispatch(bridge, rt, cred, "record_outcome", out_args, scope=scope_2)
        assert rep_wrong_chk["ok"] is False and rep_wrong_chk["error"]["code"] == ErrorCode.IDEMPOTENCY_CONFLICT.value
        out_res_obj = StoredResult(
            result_id=str(res_out["outcome_id"]),
            assignment_id=None,
            refs=(
                ObjectRef(
                    kind="outcome_result",
                    id=str(res_out["outcome_id"]),
                    revision=1,
                    digest=digest_bytes(b"o-render"),
                ),
            ),
        )
        with pytest.raises(BrainError) as exc_render_wrong:
            domain.render_stored(out_res_obj, cred.principal, selected_scope=scope_2)
        assert exc_render_wrong.value.code is ErrorCode.NOT_FOUND
        fresh_wrong_chk = _dispatch(
            bridge,
            rt,
            cred,
            "record_outcome",
            {**out_args, "idempotency_key": _k("i7-fresh-wrong-chk")},
            scope=scope_2,
        )
        assert fresh_wrong_chk["ok"] is False and fresh_wrong_chk["error"]["code"] == ErrorCode.NOT_FOUND.value
        rep_tamper = _dispatch(
            bridge, rt, cred, "record_outcome", {**out_args, "outcome": "failure"}, scope=scope_1
        )
        assert rep_tamper["ok"] is False and rep_tamper["error"]["code"] == ErrorCode.IDEMPOTENCY_CONFLICT.value
        rep_ok = _call_ok(bridge, rt, cred, "record_outcome", out_args, scope=scope_1)
        assert rep_ok == res_out

        # I7 legacy row upgrade check: remove _checkout_id from stored outcome payload_json ->
        # fallback resolves checkout_id via skill_usage -> deliveries/tasks so valid replay works and wrong fails
        with rt.store.transaction() as txn:
            row_legacy = txn.db.execute(
                "SELECT payload_json FROM skill_submission_outcomes WHERE episode_id = ?",
                (f"outcome:{res_out['outcome_id']}",),
            ).fetchone()
            assert row_legacy is not None
            legacy_payload = json.loads(str(row_legacy[0]))
            legacy_payload.pop("_checkout_id", None)
            txn.db.execute(
                "UPDATE skill_submission_outcomes SET payload_json = ? WHERE episode_id = ?",
                (json.dumps(legacy_payload), f"outcome:{res_out['outcome_id']}"),
            )
        assert _call_ok(bridge, rt, cred, "record_outcome", out_args, scope=scope_1) == res_out
        rep_leg_wrong = _dispatch(bridge, rt, cred, "record_outcome", out_args, scope=scope_2)
        assert rep_leg_wrong["ok"] is False and rep_leg_wrong["error"]["code"] == ErrorCode.IDEMPOTENCY_CONFLICT.value
        with pytest.raises(BrainError) as exc_leg_render:
            domain.render_stored(out_res_obj, cred.principal, selected_scope=scope_2)
        assert exc_leg_render.value.code is ErrorCode.NOT_FOUND
        fresh_leg_wrong = _dispatch(
            bridge,
            rt,
            cred,
            "record_outcome",
            {**out_args, "idempotency_key": _k("i7-leg-fresh-wrong-chk")},
            scope=scope_2,
        )
        assert fresh_leg_wrong["ok"] is False and fresh_leg_wrong["error"]["code"] == ErrorCode.NOT_FOUND.value

        # I7 repo-level replay with Scope(repo_id, None):
        # 1) Legacy row WITHOUT _checkout_id and WITHOUT skill_usage (applied_refs=[]) -> NOT_FOUND on both scopes!
        empty_args: dict[str, JsonValue] = {
            "workspace_id": ws_1.repo_id,
            "delivery_id": d_prov,
            "outcome": "success",
            "applied_refs": [],
            "idempotency_key": _k("i7-empty-legacy"),
        }
        res_empty = _call_ok(bridge, rt, cred, "record_outcome", empty_args, scope=scope_1)
        with rt.store.transaction() as txn:
            row_emp = txn.db.execute(
                "SELECT payload_json FROM skill_submission_outcomes WHERE episode_id = ?",
                (f"outcome:{res_empty['outcome_id']}",),
            ).fetchone()
            assert row_emp is not None
            emp_payload = json.loads(str(row_emp[0]))
            emp_payload.pop("_checkout_id", None)
            txn.db.execute(
                "UPDATE skill_submission_outcomes SET payload_json = ?, checkout_id = NULL WHERE episode_id = ?",
                (json.dumps(emp_payload), f"outcome:{res_empty['outcome_id']}"),
            )
        scope_repo = Scope(ws_1.repo_id, None)
        rep_emp_chk = _dispatch(bridge, rt, cred, "record_outcome", empty_args, scope=scope_1)
        assert rep_emp_chk["ok"] is False and rep_emp_chk["error"]["code"] == ErrorCode.NOT_FOUND.value
        rep_emp_repo = _dispatch(bridge, rt, cred, "record_outcome", empty_args, scope=scope_repo)
        assert rep_emp_repo["ok"] is False and rep_emp_repo["error"]["code"] == ErrorCode.IDEMPOTENCY_CONFLICT.value

        # Also test repo-level commit + replay of empty-applied_refs legacy row via render_stored and dispatch
        empty_repo_args: dict[str, JsonValue] = {
            **empty_args,
            "idempotency_key": _k("i7-empty-repo-legacy"),
        }
        res_empty_repo = _call_ok(bridge, rt, cred, "record_outcome", empty_repo_args, scope=scope_repo)
        with rt.store.transaction() as txn:
            r_er = txn.db.execute(
                "SELECT payload_json FROM skill_submission_outcomes WHERE episode_id = ?",
                (f"outcome:{res_empty_repo['outcome_id']}",),
            ).fetchone()
            assert r_er is not None
            er_payload = json.loads(str(r_er[0]))
            er_payload.pop("_checkout_id", None)
            txn.db.execute(
                "UPDATE skill_submission_outcomes SET payload_json = ?, checkout_id = NULL WHERE episode_id = ?",
                (json.dumps(er_payload), f"outcome:{res_empty_repo['outcome_id']}"),
            )
        rep_er_repo = _dispatch(bridge, rt, cred, "record_outcome", empty_repo_args, scope=scope_repo)
        assert rep_er_repo["ok"] is False and rep_er_repo["error"]["code"] == ErrorCode.NOT_FOUND.value
        stored_out = StoredResult(
            result_id=str(res_empty_repo["outcome_id"]),
            assignment_id=None,
            refs=(
                ObjectRef(
                    kind="outcome_result",
                    id=str(res_empty_repo["outcome_id"]),
                    revision=1,
                    digest=digest_bytes(b"o"),
                ),
            ),
        )
        for sel_s in (scope_repo, None):
            with pytest.raises(BrainError) as exc_out:
                domain.render_stored(stored_out, cred.principal, selected_scope=sel_s)
            assert exc_out.value.code is ErrorCode.NOT_FOUND

        # 2) Sibling render_episode_outcome (StoredResult skill_episode_result) without checkout_id -> NOT_FOUND!
        with rt.store.transaction() as txn:
            txn.db.execute(
                "INSERT INTO skill_submission_outcomes "
                "(episode_id, owner_id, repo_id, principal_id, payload_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    "ep-legacy-no-chk",
                    "dan",
                    ws_1.repo_id,
                    cred.principal.principal_id,
                    json.dumps({"episode_id": "ep-legacy-no-chk", "skill_status": "stored"}),
                    "2026-12-05T12:00:00.000000Z",
                ),
            )
        stored_ep = StoredResult(
            result_id="ep-legacy-no-chk",
            assignment_id=None,
            refs=(
                ObjectRef(
                    kind="skill_episode_result",
                    id="ep-legacy-no-chk",
                    revision=1,
                    digest=digest_bytes(b"e"),
                ),
            ),
        )
        for sel_s in (scope_repo, None):
            with pytest.raises(BrainError) as exc_ep:
                domain.render_stored(stored_ep, cred.principal, selected_scope=sel_s)
            assert exc_ep.value.code is ErrorCode.NOT_FOUND

        # 3) Resolvable legacy record_outcome (with applied_refs) committed & replayed under Scope(repo_id, None):
        #    succeeds while ws_1.checkout_id is active, then fails NOT_FOUND once ws_1.checkout_id is unregistered!
        repo_res_args: dict[str, JsonValue] = {
            **out_args,
            "idempotency_key": _k("i7-res-repo-legacy"),
        }
        res_repo_leg = _call_ok(bridge, rt, cred, "record_outcome", repo_res_args, scope=scope_repo)
        with rt.store.transaction() as txn:
            r_rl = txn.db.execute(
                "SELECT payload_json FROM skill_submission_outcomes WHERE episode_id = ?",
                (f"outcome:{res_repo_leg['outcome_id']}",),
            ).fetchone()
            assert r_rl is not None
            rl_payload = json.loads(str(r_rl[0]))
            rl_payload.pop("_checkout_id", None)
            txn.db.execute(
                "UPDATE skill_submission_outcomes SET payload_json = ?, checkout_id = NULL WHERE episode_id = ?",
                (json.dumps(rl_payload), f"outcome:{res_repo_leg['outcome_id']}"),
            )
        assert _call_ok(bridge, rt, cred, "record_outcome", repo_res_args, scope=scope_repo) == res_repo_leg
        with rt.policy._authority_tx() as pdb:
            pdb.execute("DELETE FROM workspace_checkout WHERE checkout_id = ?", (ws_1.checkout_id,))
        rep_revoked_chk = _dispatch(bridge, rt, cred, "record_outcome", repo_res_args, scope=scope_repo)
        assert rep_revoked_chk["ok"] is False and rep_revoked_chk["error"]["code"] == ErrorCode.NOT_FOUND.value
    finally:
        rt.close()


def test_i7_two_outcomes_same_delivery_immutable_checkout_provenance(trusted_tmp: Path) -> None:
    """I7: Second record_outcome overwriting skill_usage.outcome_id MUST NOT break replay of first outcome."""
    from superbrain.composition._daemon_handoff_factory import build_default_handoff_domain
    from superbrain.core.errors import BrainError
    from superbrain.core.kernel import (
        SkillScope,
        SkillSource,
        StoredResult,
        compute_skill_closure_digest,
        render_skill_md,
    )
    from superbrain.storage.skills import SkillStore

    clock = FakeClock(dt.datetime(2026, 12, 5, 13, 0, tzinfo=dt.UTC))
    os_ = os_adapters(clock=clock)
    rt = open_kernel_job_runtime(trusted_tmp / "sp35-i7-two-outcomes", os_, role="sp35-i7-two")
    try:
        cred = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m-i7")
        ws_1 = register_workspace_direct(
            rt, clock, cred.principal, alias="ws-i7-1", checkout_dir=trusted_tmp / "c1",
            remote="https://github.example/dan/i7-two.git",
        )
        ws_2 = register_workspace_direct(
            rt, clock, cred.principal, alias="ws-i7-2", checkout_dir=trusted_tmp / "c2",
            remote="https://github.example/dan/i7-two.git",
        )
        rt.store.reconcile_policy()
        skills = SkillStore(rt.store, rt.policy)
        domain = build_default_handoff_domain(rt=rt, clock=clock, writer_epoch=rt.lease.epoch)
        assert domain is not None
        bridge = KernelBridge(
            store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=domain
        )
        scope_1 = Scope(ws_1.repo_id, ws_1.checkout_id)
        scope_2 = Scope(ws_2.repo_id, ws_2.checkout_id)
        scope_repo = Scope(ws_1.repo_id, None)

        def _seed(skill_id: str, fam: str, title: str, kw: str) -> tuple[SkillRef, str]:
            md = render_skill_md(
                title=title, when_to_use=f"Handle {kw}", procedure=f"Check {kw}.", pitfalls="None", verification="Ok"
            )
            dig, _ = compute_skill_closure_digest(skill_md_bytes=md, resources=())
            ref = SkillRef(skill_id, 0, 1, dig)
            skills.create_and_activate_revision(
                ref=ref, family_id=fam, variant_key="default", owner_id="dan",
                scope=SkillScope.PROJECT, repo_key=ws_1.repo_id, source=SkillSource.AGENT_REPORTED,
                title=title, l0_summary=f"Handle {kw}", skill_md_bytes=md, resources=(),
                tags=(kw,), capabilities=(), principal_id=cred.principal.principal_id,
                approval_id=f"apr-{skill_id}", now=clock.now(),
            )
            return ref, digest_bytes(md)

        ref_a, l1_a = _seed("sk-i7-two-a", "fam-i7-two-a", "Outcome Provenance A", "alphacheck")
        ref_b, _ = _seed("sk-i7-two-b", "fam-i7-two-b", "Outcome Provenance B", "betacheck")
        prep = _call_ok(
            bridge, rt, cred, "prepare_task",
            {
                "mode": "work",
                "workspace_id": ws_1.repo_id,
                "checkout_id": ws_1.checkout_id,
                "description": "alphacheck betacheck",
                "idempotency_key": _k("i7-two-prep"),
            },
            scope=scope_1,
        )
        deliv_id = str(prep["delivery_id"])
        task_id = str(prep["task_id"])
        g_a = _call_ok(
            bridge, rt, cred, "get_artifact",
            {
                "kind": "skill",
                "workspace_id": ws_1.repo_id,
                "task_id": task_id,
                "delivery_id": deliv_id,
                "skill_ref": ref_a.to_dict(),
                "level": "L1",
                "idempotency_key": _k("i7-two-ga"),
            },
            scope=scope_1,
        )
        bridge.finalize_send_attempt(bridge.build_send_completion(str(g_a["served_receipt_id"])))

        def _obj(ref: SkillRef) -> dict[str, JsonValue]:
            return {
                "kind": "skill", "id": ref.skill_id,
                "revision_epoch": ref.revision_epoch, "revision": ref.revision, "digest": ref.digest,
            }

        ack_a = {
            "served_receipt_id": g_a["served_receipt_id"],
            "task_id": task_id,
            "artifact_kind": "skill",
            "artifact_id": ref_a.skill_id,
            "revision_epoch": ref_a.revision_epoch,
            "revision": ref_a.revision,
            "artifact_digest": ref_a.digest,
            "resource_digests": [{"name": "SKILL.md", "digest": l1_a}],
        }
        out_1_args: dict[str, JsonValue] = {
            "workspace_id": ws_1.repo_id,
            "delivery_id": deliv_id,
            "outcome": "success",
            "applied_refs": [_obj(ref_a)],
            "read_acks": [ack_a],
            "idempotency_key": _k("i7-two-out-1"),
        }
        out_2_args: dict[str, JsonValue] = {
            "workspace_id": ws_1.repo_id,
            "delivery_id": deliv_id,
            "outcome": "success",
            "applied_refs": [_obj(ref_a), _obj(ref_b)],
            "idempotency_key": _k("i7-two-out-2"),
        }
        res_1 = _call_ok(bridge, rt, cred, "record_outcome", out_1_args, scope=scope_1)
        res_2 = _call_ok(bridge, rt, cred, "record_outcome", out_2_args, scope=scope_1)

        # Simulate legacy row for Outcome 1 (checkout_id=NULL & no _checkout_id in payload_json)
        # while skill_usage.outcome_id was already overwritten to res_2['outcome_id']!
        with rt.store.transaction() as txn:
            row_1 = txn.db.execute(
                "SELECT payload_json, checkout_id FROM skill_submission_outcomes WHERE episode_id = ?",
                (f"outcome:{res_1['outcome_id']}",),
            ).fetchone()
            assert row_1 is not None and row_1[1] == ws_1.checkout_id
            p1 = json.loads(str(row_1[0]))
            p1.pop("_checkout_id", None)
            txn.db.execute(
                "UPDATE skill_submission_outcomes SET payload_json = ?, checkout_id = NULL WHERE episode_id = ?",
                (json.dumps(p1), f"outcome:{res_1['outcome_id']}"),
            )

        # Outcome 1 STILL replays cleanly under scope_1, renders under scope_repo, fails NOT_FOUND on
        # render_stored(scope_2) / fresh scope_2 dispatch, and conflicts IDEMPOTENCY_CONFLICT on key reuse in scope_2!
        assert _call_ok(bridge, rt, cred, "record_outcome", out_1_args, scope=scope_1) == res_1
        r1_ref = ObjectRef(
            kind="outcome_result", id=str(res_1["outcome_id"]), revision=1, digest=digest_bytes(b"x")
        )
        r1_stored = StoredResult(result_id=str(res_1["outcome_id"]), assignment_id=None, refs=(r1_ref,))
        rendered_r1 = domain.render_stored(r1_stored, cred.principal, selected_scope=scope_repo)
        assert rendered_r1["outcome_id"] == res_1["outcome_id"]
        with pytest.raises(BrainError) as exc_w1_render:
            domain.render_stored(r1_stored, cred.principal, selected_scope=scope_2)
        assert exc_w1_render.value.code is ErrorCode.NOT_FOUND
        fresh_wrong_1 = _dispatch(
            bridge,
            rt,
            cred,
            "record_outcome",
            {**out_1_args, "idempotency_key": "idem_i7_fresh_wrong_1_0001"},
            scope=scope_2,
        )
        assert fresh_wrong_1["ok"] is False and fresh_wrong_1["error"]["code"] == ErrorCode.NOT_FOUND.value
        wrong_1 = _dispatch(bridge, rt, cred, "record_outcome", out_1_args, scope=scope_2)
        assert wrong_1["ok"] is False and wrong_1["error"]["code"] == ErrorCode.IDEMPOTENCY_CONFLICT.value

        # Revoking checkout causes NOT_FOUND on both record_outcome replay and render_stored for BOTH outcomes!
        with rt.policy._authority_tx() as pdb:
            pdb.execute("DELETE FROM workspace_checkout WHERE checkout_id = ?", (ws_1.checkout_id,))
        for args_item, out_res in ((out_1_args, res_1), (out_2_args, res_2)):
            rep_rev = _dispatch(bridge, rt, cred, "record_outcome", args_item, scope=scope_1)
            assert rep_rev["ok"] is False and rep_rev["error"]["code"] == ErrorCode.NOT_FOUND.value
            ref_out = ObjectRef(
                kind="outcome_result", id=str(out_res["outcome_id"]), revision=1, digest=digest_bytes(b"x")
            )
            stored_o = StoredResult(result_id=str(out_res["outcome_id"]), assignment_id=None, refs=(ref_out,))
            with pytest.raises(BrainError) as exc_ro:
                domain.render_stored(stored_o, cred.principal, selected_scope=scope_repo)
            assert exc_ro.value.code is ErrorCode.NOT_FOUND
    finally:
        rt.close()


def test_i7_authentic_c20c37a_legacy_shape_and_overwrites(trusted_tmp: Path) -> None:
    """I7 authentic c20c37a-shape oracle: detail_json without outcome_id -> partial survive, full fail closed."""
    from superbrain.composition._daemon_handoff_factory import build_default_handoff_domain
    from superbrain.core.errors import BrainError
    from superbrain.core.kernel import (
        SkillScope,
        SkillSource,
        StoredResult,
        compute_skill_closure_digest,
        render_skill_md,
    )
    from superbrain.storage.skills import SkillStore

    clock = FakeClock(dt.datetime(2026, 12, 5, 17, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp36-i7-c20"
    chk_1 = trusted_tmp / "chk-i7-c20-1"
    chk_2 = trusted_tmp / "chk-i7-c20-2"
    chk_1.mkdir()
    chk_2.mkdir()
    rt = open_kernel_job_runtime(root_path, adapters, role="sp36-i7-c20")
    try:
        cred = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m1")
        ws_1 = register_workspace_direct(
            rt, clock, cred.principal, alias="c20-1", checkout_dir=chk_1, remote="https://github.example/dan/c20.git"
        )
        ws_2 = register_workspace_direct(
            rt, clock, cred.principal, alias="c20-2", checkout_dir=chk_2, remote="https://github.example/dan/c20.git"
        )
        rt.store.reconcile_policy()
        scope_1 = Scope(ws_1.repo_id, ws_1.checkout_id)
        scope_repo = Scope(ws_1.repo_id, None)
        domain = build_default_handoff_domain(rt=rt, clock=clock, writer_epoch=rt.lease.epoch)
        assert domain is not None
        bridge = KernelBridge(store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=domain)
        skills = SkillStore(rt.store, rt.policy)

        def _seed(skill_id: str, fam: str, title: str) -> SkillRef:
            md = render_skill_md(
                title=title, when_to_use=f"Use {title}", procedure=f"Run {title}", pitfalls="None", verification="Ok"
            )
            dig, _ = compute_skill_closure_digest(skill_md_bytes=md, resources=())
            ref = SkillRef(skill_id, 0, 1, dig)
            skills.create_and_activate_revision(
                ref=ref, family_id=fam, variant_key="default", owner_id="dan",
                scope=SkillScope.PROJECT, repo_key=ws_1.repo_id, source=SkillSource.AGENT_REPORTED,
                title=title, l0_summary=f"Summary {title}", skill_md_bytes=md, resources=(),
                tags=(), capabilities=(), principal_id=cred.principal.principal_id,
                approval_id=f"apr-{skill_id}", now=clock.now(),
            )
            return ref

        ref_a = _seed("sk-c20-a", "fam-c20-a", "C20 Skill A")
        ref_b = _seed("sk-c20-b", "fam-c20-b", "C20 Skill B")
        prep = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws_1.repo_id, "checkout_id": ws_1.checkout_id,
             "description": "C20 legacy task", "idempotency_key": _k("c20-prep")},
            scope=scope_1,
        )
        d_id = str(prep["delivery_id"])
        t_id = str(prep["task_id"])

        def _obj(r: SkillRef) -> dict[str, JsonValue]:
            return {
                "kind": "skill", "id": r.skill_id, "revision_epoch": r.revision_epoch,
                "revision": r.revision, "digest": r.digest,
            }

        def _scrub_to_c20c37a(outcome_id: str) -> None:
            with rt.store.transaction() as txn:
                row = txn.db.execute(
                    "SELECT payload_json FROM skill_submission_outcomes WHERE episode_id = ?",
                    (f"outcome:{outcome_id}",),
                ).fetchone()
                assert row is not None
                pl = json.loads(str(row[0]))
                pl.pop("_checkout_id", None)
                txn.db.execute(
                    "UPDATE skill_submission_outcomes SET payload_json = ?, checkout_id = NULL WHERE episode_id = ?",
                    (json.dumps(pl), f"outcome:{outcome_id}"),
                )
                # Strip outcome_id from skill_usage_events.detail_json to match historical c20c37a writer format!
                c20_detail = json.dumps({"outcome": "success", "task_id": t_id})
                txn.db.execute(
                    "UPDATE skill_usage_events SET detail_json = ? "
                    "WHERE delivery_id = ? AND level = 'declared_applied'",
                    (c20_detail, d_id),
                )

        # 1) Outcome 1 referencing [ref_a, ref_b] in exact c20c37a shape -> replays cleanly before overwrite
        out1_args: dict[str, JsonValue] = {
            "workspace_id": ws_1.repo_id, "delivery_id": d_id, "outcome": "success",
            "applied_refs": [_obj(ref_a), _obj(ref_b)], "idempotency_key": _k("c20-out-1"),
        }
        res_1 = _call_ok(bridge, rt, cred, "record_outcome", out1_args, scope=scope_1)
        _scrub_to_c20c37a(str(res_1["outcome_id"]))
        assert _call_ok(bridge, rt, cred, "record_outcome", out1_args, scope=scope_1) == res_1

        # 2) Partial overwrite: Outcome 2 references only [ref_a] -> ref_b still links Outcome 1 in skill_usage!
        out2_args: dict[str, JsonValue] = {
            "workspace_id": ws_1.repo_id, "delivery_id": d_id, "outcome": "success",
            "applied_refs": [_obj(ref_a)], "idempotency_key": _k("c20-out-2"),
        }
        res_2 = _call_ok(bridge, rt, cred, "record_outcome", out2_args, scope=scope_1)
        _scrub_to_c20c37a(str(res_2["outcome_id"]))
        assert _call_ok(bridge, rt, cred, "record_outcome", out1_args, scope=scope_1) == res_1

        # 3) Full overwrite: Outcome 3 references [ref_b] -> last skill_usage.outcome_id link for Outcome 1 gone!
        out3_args: dict[str, JsonValue] = {
            "workspace_id": ws_1.repo_id, "delivery_id": d_id, "outcome": "success",
            "applied_refs": [_obj(ref_b)], "idempotency_key": _k("c20-out-3"),
        }
        res_3 = _call_ok(bridge, rt, cred, "record_outcome", out3_args, scope=scope_1)
        _scrub_to_c20c37a(str(res_3["outcome_id"]))
        rep_o1_lost = _dispatch(bridge, rt, cred, "record_outcome", out1_args, scope=scope_1)
        assert rep_o1_lost["ok"] is False and rep_o1_lost["error"]["code"] == ErrorCode.NOT_FOUND.value
        o1_stored = StoredResult(
            result_id=str(res_1["outcome_id"]),
            assignment_id=None,
            refs=(
                ObjectRef(
                    kind="outcome_result", id=str(res_1["outcome_id"]), revision=1, digest=digest_bytes(b"o1")
                ),
            ),
        )
        with pytest.raises(BrainError) as exc_o1_r:
            domain.render_stored(o1_stored, cred.principal, selected_scope=scope_repo)
        assert exc_o1_r.value.code is ErrorCode.NOT_FOUND
        # Outcome 2 (via ref_a) and Outcome 3 (via ref_b) STILL replay cleanly!
        assert _call_ok(bridge, rt, cred, "record_outcome", out2_args, scope=scope_1) == res_2
        assert _call_ok(bridge, rt, cred, "record_outcome", out3_args, scope=scope_1) == res_3

        # 4) Ambiguous provenance (>1 distinct checkout) fails closed NOT_FOUND
        prep2 = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws_2.repo_id, "checkout_id": ws_2.checkout_id,
             "description": "C20 chk2", "idempotency_key": _k("c20-prep-2")},
            scope=Scope(ws_2.repo_id, ws_2.checkout_id),
        )
        with rt.store.transaction() as txn:
            cur_u = txn.db.execute(
                "UPDATE skill_usage SET level = 'declared_applied', outcome_id = ? "
                "WHERE delivery_id = ? AND skill_id = ?",
                (str(res_2["outcome_id"]), str(prep2["delivery_id"]), ref_b.skill_id),
            )
            if cur_u.rowcount == 0:
                txn.db.execute(
                    "INSERT INTO skill_usage "
                    "(usage_id, delivery_id, principal_id, owner_id, repo_id, harness_id, os_name, "
                    "session_ref, task_id, skill_id, revision_epoch, revision, digest, level, "
                    "read_mode, served_receipt_id, outcome_id, local_file_excluded, updated_at) "
                    "VALUES ('u-ambig-c20', ?, ?, 'dan', ?, 'claude-code', 'linux', NULL, ?, ?, 0, 1, ?, "
                    "'declared_applied', 'delivery', NULL, ?, 0, '2026-12-05T17:00:00Z')",
                    (
                        str(prep2["delivery_id"]), cred.principal.principal_id, ws_2.repo_id,
                        str(prep2["task_id"]), ref_b.skill_id, ref_b.digest, str(res_2["outcome_id"]),
                    ),
                )
        rep_ambig = _dispatch(bridge, rt, cred, "record_outcome", out2_args, scope=scope_1)
        assert rep_ambig["ok"] is False and rep_ambig["error"]["code"] == ErrorCode.NOT_FOUND.value

        # 5) Deleting ws_1 checkout causes Outcome 3 to fail closed NOT_FOUND
        with rt.policy._authority_tx() as pdb:
            pdb.execute("DELETE FROM workspace_checkout WHERE checkout_id = ?", (ws_1.checkout_id,))
        rep_del = _dispatch(bridge, rt, cred, "record_outcome", out3_args, scope=scope_1)
        assert rep_del["ok"] is False and rep_del["error"]["code"] == ErrorCode.NOT_FOUND.value
    finally:
        rt.close()
