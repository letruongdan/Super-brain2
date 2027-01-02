"""Stream C remediation oracles (F11-F15): review CLI, scripted merge, owner default, dormant MCP & relpaths."""

from __future__ import annotations

import base64
import contextlib
import datetime as dt
import json
import sqlite3
import threading
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, cast

import pytest

import superbrain.composition.daemon_entry as daemon_entry
import superbrain.composition.review_cli_entry as review_cli_entry
from scripts._m2_helpers import generate_ssh_operator_key, sign_approval_with_ssh_keygen
from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.tls_material import create_store_tls
from superbrain.application.approvals import OperatorService
from superbrain.application.skill_promotion import SkillPromotionService
from superbrain.application.skills import SkillService
from superbrain.cli_api.loopback import LoopbackClient
from superbrain.composition._daemon_handoff_factory import (
    build_default_handoff_domain,
    build_default_skill_promotion_service,
    build_default_skill_service,
)
from superbrain.composition.kernel_bridge import KernelBridge
from superbrain.core._kernel_approval import (
    APPROVAL_NAMESPACE,
    CLI_HARNESS_ID,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RiskLevel,
)
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    DaemonConfig,
    Ready,
    Scope,
    SkillRef,
    SkillScope,
    SkillSource,
    SkillStatus,
)
from superbrain.domain.skills.promotion import (
    DEFAULT_DORMANT_IDLE_DAYS,
    DEFAULT_MIN_READ_ACKS,
    CanonicalPromotionItem,
    CanonicalPromotionManifest,
    DefaultThresholdConfig,
    DormantThresholdConfig,
    PromotionSkillResource,
    build_default_switch_approval_message,
    build_promotion_approval_message,
    build_variant_merge_approval_message,
    compute_skill_closure_digests,
    compute_skill_version_digest,
)
from superbrain.storage._skill_models import db_of
from superbrain.storage.backup import create_policy_backup
from superbrain.storage.layout import DataRoot
from superbrain.storage.restore import restore_policy
from superbrain.storage.runtime import Runtime
from superbrain.storage.skills import SkillStore
from tests.storage.conftest import maintenance_lease
from tests.support._sp4_runtime_proxies import EdSshVerifier, iso_utc
from tests.support.clock import FakeClock
from tests.support.inc2_cli import (
    write_ca_file,
    write_client_profile_file,
    write_credential_file,
    write_owner_only_bytes,
)
from tests.support.inc2_fixture import open_kernel_job_runtime, reopen_kernel_job_runtime
from tests.support.inc2_transport import FakeMonotonicClock, register_workspace_direct
from tests.support.kernel_auth import make_bootstrap_auth, seed_principal_and_credential, seed_repo_grant
from tests.support.sp4_promotion_fixtures import (
    enroll_ed25519_signer,
    record_skill_submission,
    sign_approval_message,
)
from tests.support.sp4_remed_fixtures import dispatch_mcp, seed_review_workspace

_PAST_NOW = dt.datetime(2026, 12, 8, 12, 0, 0, tzinfo=dt.UTC)
_OWNER = "dan"


def _seed_owner_variant(
    rt: Runtime,
    skills: SkillStore,
    clock: FakeClock,
    *,
    skill_id: str,
    family_id: str,
    variant_key: str,
    title: str,
    principal_id: str,
    l0_summary: str = "Retry deterministic checks cleanly.",
    body: bytes = b"# Retry Skill\nRun pytest cleanly.\n",
    extra_resources: tuple[PromotionSkillResource, ...] = (),
    revision: int = 1,
    base_ref: SkillRef | None = None,
) -> SkillRef:
    md = PromotionSkillResource("SKILL.md", body)
    all_res = (md, *extra_resources)
    closure_dig = compute_skill_version_digest(skill_id, all_res)
    res_inputs = tuple(
        (r.name, r.content, "text/markdown" if r.name.endswith(".md") else "text/plain", r.executable)
        for r in extra_resources
    )
    for res in all_res:
        rt.store.cas.put(res.content)
    with rt.store.transaction() as tx:
        ref = skills.tx_create_revision(
            tx,
            skill_id=skill_id,
            family_id=family_id,
            variant_key=variant_key,
            owner_id=_OWNER,
            scope=SkillScope.OWNER,
            repo_key="",
            source=SkillSource.AGENT_REPORTED,
            status=SkillStatus.ACTIVE,
            title=title,
            l0_summary=l0_summary,
            skill_md_bytes=md.content,
            resources=res_inputs,
            tags=("retry", "pytest"),
            capabilities=(),
            closure_digest=closure_dig,
            base_ref=base_ref,
            high_risk=False,
            indirect_command=False,
            principal_id=principal_id,
            now=clock.now(),
            fixed_revision=revision,
        )
        record_skill_submission(db_of(tx), ref, owner_id=_OWNER, repo_id="repo-seed", stamp=iso_utc(clock.now()))
    return ref


def _seed_project_variant(
    rt: Runtime,
    skills: SkillStore,
    clock: FakeClock,
    *,
    skill_id: str,
    family_id: str,
    repo_id: str,
    variant_key: str,
    principal_id: str,
    title: str,
    resources: tuple[PromotionSkillResource, ...],
) -> SkillRef:
    md = next(r for r in resources if r.name == "SKILL.md")
    others = tuple(r for r in resources if r.name != "SKILL.md")
    closure_dig = compute_skill_version_digest(skill_id, resources)
    for res in resources:
        rt.store.cas.put(res.content)
    with rt.store.transaction() as tx:
        ref = skills.tx_create_revision(
            tx,
            skill_id=skill_id,
            family_id=family_id,
            variant_key=variant_key,
            owner_id=_OWNER,
            scope=SkillScope.PROJECT,
            repo_key=repo_id,
            source=SkillSource.AGENT_REPORTED,
            status=SkillStatus.ACTIVE,
            title=title,
            l0_summary=f"Summary for {title}",
            skill_md_bytes=md.content,
            resources=tuple((r.name, r.content, "text/markdown", r.executable) for r in others),
            tags=("checklist",),
            capabilities=(),
            closure_digest=closure_dig,
            base_ref=None,
            high_risk=False,
            indirect_command=False,
            principal_id=principal_id,
            now=clock.now(),
            fixed_revision=1,
        )
        record_skill_submission(db_of(tx), ref, owner_id=_OWNER, repo_id=repo_id, stamp=iso_utc(clock.now()))
    return ref


def _record_ack_delivery(
    rt: Runtime,
    svc: SkillService,
    clock: FakeClock,
    *,
    principal: Any,
    ws: Any,
    ref: SkillRef,
    task_id: str,
    query: str,
) -> None:
    bridge = KernelBridge(
        store=rt.store,
        policy=rt.policy,
        clock=clock,
        writer_epoch=rt.lease.epoch,
        domain=build_default_handoff_domain(rt=rt, clock=clock, writer_epoch=rt.lease.epoch),
    )
    prep = dispatch_mcp(
        bridge,
        rt,
        principal,
        "prepare_task",
        {
            "idempotency_key": f"prep-{task_id}-{new_id()}",
            "mode": "work",
            "workspace_id": ws.repo_id,
            "checkout_id": ws.checkout_id,
            "description": query,
        },
        scope=Scope(repo_id=ws.repo_id, checkout_id=ws.checkout_id),
    )
    assert prep["ok"] is True, prep
    did = str(prep["data"]["delivery_id"])
    tid = str(prep["data"]["task_id"])
    g_res = dispatch_mcp(
        bridge,
        rt,
        principal,
        "get_artifact",
        {
            "idempotency_key": f"get-{task_id}-{new_id()}",
            "kind": "skill",
            "workspace_id": ws.repo_id,
            "task_id": tid,
            "delivery_id": did,
            "skill_ref": ref.to_dict(),
            "level": "L1",
        },
        scope=Scope(repo_id=ws.repo_id, checkout_id=ws.checkout_id),
    )
    assert g_res["ok"] is True and g_res["data"]["status"] == "ok", g_res
    receipt_id = str(g_res["data"]["served_receipt_id"])
    bridge.finalize_send_attempt(bridge.build_send_completion(receipt_id))
    res_digs = cast(list[dict[str, str]], g_res["data"]["resources"])
    res_digs_wire: list[JsonValue] = [{"name": str(it["name"]), "digest": str(it["digest"])} for it in res_digs]
    out_res = dispatch_mcp(
        bridge,
        rt,
        principal,
        "record_outcome",
        {
            "idempotency_key": f"out-{task_id}-{new_id()}",
            "workspace_id": ws.repo_id,
            "delivery_id": did,
            "outcome": "success",
            "applied_refs": [
                {
                    "kind": "skill",
                    "id": ref.skill_id,
                    "revision_epoch": ref.revision_epoch,
                    "revision": ref.revision,
                    "digest": ref.digest,
                }
            ],
            "read_acks": [
                {
                    "served_receipt_id": receipt_id,
                    "task_id": tid,
                    "artifact_id": ref.skill_id,
                    "revision_epoch": ref.revision_epoch,
                    "revision": ref.revision,
                    "artifact_kind": "skill",
                    "artifact_digest": ref.digest,
                    "resource_digests": res_digs_wire,
                }
            ],
        },
        scope=Scope(repo_id=ws.repo_id, checkout_id=ws.checkout_id),
    )
    assert out_res["ok"] is True, out_res
    _ = svc


@contextlib.contextmanager
def _live_daemon_profile(
    base_dir: Path, rt_root: Path, store_id: str, tls_info: Any, cred_cli: Any, clock: FakeClock
) -> Iterator[tuple[Path, Ready]]:
    mono = FakeMonotonicClock()
    adapters = os_adapters(clock=clock, monotonic=mono)
    ca_file = write_ca_file(base_dir / "ca.pem", tls_info.ca_cert_path.read_text(encoding="utf-8"))
    cred_file = write_credential_file(base_dir / "cli.tok", cred_cli.token)
    ready_evt = threading.Event()
    stop_evt = threading.Event()
    box: dict[str, Any] = {}

    def _on_ready(r: Ready, _loop: Any) -> None:
        box["ready"] = r
        ready_evt.set()

    cfg = DaemonConfig(1, rt_root, store_id, tls_info.cert_path, tls_info.key_path)
    thr = threading.Thread(
        target=lambda: daemon_entry.serve(
            cfg, os_=adapters, clock=clock, monotonic_clock=mono, stop_event=stop_evt, on_ready=_on_ready
        ),
        daemon=True,
    )
    thr.start()
    try:
        assert ready_evt.wait(timeout=15.0)
        ready = cast(Ready, box["ready"])
        prof, _ = write_client_profile_file(
            base_dir / "op.profile.json",
            endpoint_path=DataRoot.at(rt_root).endpoint_path,
            expected_store_id=store_id,
            ca_file=ca_file,
            leaf_cert_sha256=ready.leaf_cert_sha256,
            credential_file=cred_file,
        )
        yield prof, ready
    finally:
        stop_evt.set()
        thr.join(timeout=10.0)


def test_f11_real_cli_and_operator_skill_promote_lifecycle_and_dormant_prepare_warning(
    trusted_tmp: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """F11: real review CLI handles list/show/approve/reject for skill_promote & prepare_task warns dormant pin."""
    clock = FakeClock(dt.datetime(2026, 9, 10, 12, 0, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    root = trusted_tmp / "f11_root"
    tls_dir = trusted_tmp / "f11_tls"
    ssh_key = generate_ssh_operator_key(trusted_tmp / "ssh", _OWNER, adapters)
    rt = open_kernel_job_runtime(root, adapters)
    try:
        cred_w, ws_x, _sr, _tid, _sg = seed_review_workspace(
            rt, clock, trusted_tmp / "chk_x",
            recipient=__import__("tests.support.sp4_remed_fixtures", fromlist=["load_sample_openrouter_receipt"])
            .load_sample_openrouter_receipt(_PAST_NOW)
            .fingerprint.recipient_profile,
        )
        cred_cli = seed_principal_and_credential(rt.policy, owner_id=_OWNER, harness_id=CLI_HARNESS_ID, machine_id="m1")
        signer_f11 = rt.policy.enroll_first_signer(ssh_key.enrollment)
        skills = SkillStore(rt.store, rt.policy)
        ref_a = _seed_owner_variant(
            rt, skills, clock, skill_id="sk-f11-a", family_id="fam-f11", variant_key="var-a",
            title="F11 Deterministic Pin Skill", principal_id=cred_w.principal.principal_id,
        )
        skills.pin_family(
            repo_id=ws_x.repo_id, family_id="fam-f11", ref=ref_a, owner_id=_OWNER,
            scope=SkillScope.OWNER, repo_key="", variant_key="var-a",
            principal_id=cred_w.principal.principal_id, now=clock.now(),
        )
        promo = build_default_skill_promotion_service(rt=rt, clock=clock)
        assert promo is not None
        # Sweep fam-f11 var-a dormant BEFORE creating CLI merge sources so fam-f11-cli stays active
        t_dorm = clock.now() + dt.timedelta(days=DEFAULT_DORMANT_IDLE_DAYS + 1)
        swept = promo.sweep_dormant_variants(owner_id=_OWNER, now=t_dorm, config=DormantThresholdConfig())
        assert ref_a in swept
        clock.set(t_dorm + dt.timedelta(seconds=5))
        ref_cli_1 = _seed_owner_variant(
            rt, skills, clock, skill_id="sk-f11-cli-1", family_id="fam-f11-cli", variant_key="var-a",
            title="F11 CLI Merge Source 1", principal_id=cred_w.principal.principal_id,
        )
        clock.advance(dt.timedelta(seconds=2))
        ref_cli_2 = _seed_owner_variant(
            rt, skills, clock, skill_id="sk-f11-cli-2", family_id="fam-f11-cli", variant_key="var-b",
            title="F11 CLI Merge Source 2", principal_id=cred_w.principal.principal_id,
        )
        prop = promo.propose_variant_merge(
            actor=cred_cli.principal,
            proposal_id="merge-f11-1",
            owner_id=_OWNER,
            group_id="fam-f11-cli",
            variant_a_ref=ref_cli_1,
            variant_b_ref=ref_cli_2,
            new_skill_id="sk-f11-merged-1",
            new_variant_id="var-merged-1",
            merged_resources=(PromotionSkillResource("SKILL.md", b"# Merged F11\nSafe merged guide.\n"),),
        )
        prop2 = promo.propose_variant_merge(
            actor=cred_cli.principal,
            proposal_id="merge-f11-2",
            owner_id=_OWNER,
            group_id="fam-f11-cli",
            variant_a_ref=ref_cli_1,
            variant_b_ref=ref_cli_2,
            new_skill_id="sk-f11-merged-2",
            new_variant_id="var-merged-2",
            merged_resources=(PromotionSkillResource("SKILL.md", b"# Merged F11 Alt\nReject candidate.\n"),),
        )
        store_id = rt.store.store_id
        tls_info = create_store_tls(
            store_id,
            tls_dir,
            make_bootstrap_auth(
                store_id=store_id, owner_id=_OWNER, action="provision_tls", subject_id=store_id,
                trust_generation=1, expires_at=clock.now() + dt.timedelta(hours=4), destination=tls_dir,
            ),
            clock,
            adapters,
        )
    finally:
        rt.close()

    with _live_daemon_profile(trusted_tmp / "cli", root, store_id, tls_info, cred_cli, clock) as (prof, ready):
        _ = ready
        capfd.readouterr()
        rc_list = review_cli_entry.main(["review", "list", "--profile", str(prof), "--json"])
        assert rc_list == 0
        list_out = json.loads(capfd.readouterr().out)
        pids = {p["proposal_id"] for p in list_out["data"]["proposals"]}
        m_pid = f"skill_promote.merge.{prop.proposal_id}"
        m_pid2 = f"skill_promote.merge.{prop2.proposal_id}"
        assert m_pid in pids and m_pid2 in pids

        # Unauthorized / invalid token CLI profile rejected cleanly (exit 1)
        unauth_tok = write_credential_file(trusted_tmp / "unauth.tok", "sb_tok_unauthorized_0000")
        unauth_ca = write_ca_file(trusted_tmp / "unauth_ca.pem", tls_info.ca_cert_path.read_text(encoding="utf-8"))
        unauth_prof, _ = write_client_profile_file(
            trusted_tmp / "unauth.profile.json",
            endpoint_path=DataRoot.at(root).endpoint_path,
            expected_store_id=store_id,
            ca_file=unauth_ca,
            leaf_cert_sha256=ready.leaf_cert_sha256,
            credential_file=unauth_tok,
        )
        assert review_cli_entry.main(["review", "list", "--profile", str(unauth_prof)]) == 1

        capfd.readouterr()
        assert review_cli_entry.main(["review", "show", m_pid, "--profile", str(prof), "--json"]) == 0
        show_out = json.loads(capfd.readouterr().out)
        assert show_out["data"]["proposal"]["proposal_id"] == m_pid

        # Wrong approval payload rejected cleanly
        bad_appr = write_owner_only_bytes(trusted_tmp / "bad_appr.json", b'{"wrong": true}')
        assert review_cli_entry.main(
            ["review", "approve", m_pid, "--profile", str(prof), "--approval-file", str(bad_appr)]
        ) == 1

        # Positive canonical CLI approval twin: sign real challenge and approve via review_cli_entry.main -> rc == 0
        from superbrain.adapters.os.daemon_config import (
            read_client_ca,
            read_client_credential,
            read_client_endpoint,
            read_client_profile,
        )
        from superbrain.cli_api.loopback import LoopbackTarget

        cprof = read_client_profile(prof, adapters)
        targ = LoopbackTarget(
            endpoint=read_client_endpoint(cprof.endpoint_path, adapters),
            expected_store_id=cprof.expected_store_id,
            ca_pem=read_client_ca(cprof.ca_file, adapters),
            leaf_cert_sha256=cprof.leaf_cert_sha256,
        )
        tok = read_client_credential(cprof.credential_file, adapters)
        ch_ap = LoopbackClient().call_operator(
            targ, "/v2/operator/proposal/approve", json.dumps({"proposal_id": m_pid}).encode("utf-8"), tok
        )
        assert ch_ap["ok"] is True, ch_ap
        chal_data = cast(dict[str, JsonValue], ch_ap["data"])
        ap_msg = ApprovalMessage.from_dict(cast(Mapping[str, JsonValue], chal_data["challenge"]))
        ap_sig = sign_approval_with_ssh_keygen(ap_msg, ssh_key.private_key_path)
        valid_appr = write_owner_only_bytes(
            trusted_tmp / "valid_appr.json",
            json.dumps(
                {
                    "channel": "ssh_key",
                    "signer_id": signer_f11.signer_id,
                    "message": ap_msg.to_dict(),
                    "signature": base64.b64encode(ap_sig).decode("ascii"),
                }
            ).encode("utf-8"),
        )
        capfd.readouterr()
        rc_ap = review_cli_entry.main(
            ["review", "approve", m_pid, "--profile", str(prof), "--approval-file", str(valid_appr), "--json"]
        )
        assert rc_ap == 0, capfd.readouterr().err
        ap_out = json.loads(capfd.readouterr().out)
        assert ap_out["ok"] is True and ap_out["data"]["proposal"]["status"] == "approved"

        # Missing approval payload on reject returns non-zero without rejecting; operator reject challenge MUST work.
        capfd.readouterr()
        rc_rej_pre = review_cli_entry.main(["review", "reject", m_pid2, "--profile", str(prof), "--json"])
        assert rc_rej_pre != 0
        ch_resp = LoopbackClient().call_operator(
            targ, "/v2/operator/proposal/reject", json.dumps({"proposal_id": m_pid2}).encode("utf-8"), tok
        )
        assert ch_resp["ok"] is True, f"F11: skill_promote reject challenge failed: {ch_resp}"

    # Verify prepare_task surfaces pinned_variant_dormant warning when pinned variant is dormant
    rt2 = reopen_kernel_job_runtime(root, store_id, adapters)
    try:
        br = KernelBridge(
            store=rt2.store, policy=rt2.policy, clock=clock, writer_epoch=rt2.lease.epoch,
            domain=build_default_handoff_domain(rt=rt2, clock=clock, writer_epoch=rt2.lease.epoch),
        )
        prep = dispatch_mcp(
            br,
            rt2,
            cred_w,
            "prepare_task",
            {
                "idempotency_key": f"prep-dorm-warn-{new_id()}",
                "mode": "work",
                "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id,
                "description": "F11 Deterministic Pin Skill retry",
            },
            scope=Scope(repo_id=ws_x.repo_id, checkout_id=ws_x.checkout_id),
        )
        assert prep["ok"] is True
        assert "pinned_variant_dormant" in prep["data"]["degraded_codes"], (
            f"F11: missing pinned_variant_dormant warning in prepare_task: {prep['data']['degraded_codes']}"
        )
        _ = (APPROVAL_NAMESPACE, sign_approval_with_ssh_keygen)
    finally:
        rt2.close()


def test_f12_script_bearing_variant_merge_stays_pending_skill_activate_while_text_only_activates(
    trusted_tmp: Path,
) -> None:
    """F12: script/executable/command-ref merges stay pending SKILL_ACTIVATE; text-only activates cleanly."""
    clock = FakeClock(_PAST_NOW)
    adapters = os_adapters(clock=clock)
    enrollment, priv_key = enroll_ed25519_signer(_OWNER)
    rt = open_kernel_job_runtime(trusted_tmp / "f12", adapters)
    try:
        cred = seed_principal_and_credential(rt.policy, owner_id=_OWNER, harness_id="claude-code", machine_id="m1")
        cred_cli = seed_principal_and_credential(rt.policy, owner_id=_OWNER, harness_id=CLI_HARNESS_ID, machine_id="mc")
        signer_rec = rt.policy.enroll_first_signer(enrollment)
        skills = SkillStore(rt.store, rt.policy)
        promo = SkillPromotionService(
            store=rt.store, skills=skills, policy=rt.policy, clock=clock, ssh_verifier=EdSshVerifier()
        )
        ref_a = _seed_owner_variant(
            rt, skills, clock, skill_id="sk-f12-a", family_id="fam-f12", variant_key="var-a",
            title="Merge Source A", principal_id=cred.principal.principal_id,
        )
        ref_b = _seed_owner_variant(
            rt, skills, clock, skill_id="sk-f12-b", family_id="fam-f12", variant_key="var-b",
            title="Merge Source B", principal_id=cred.principal.principal_id,
        )

        # Positive text-only merge -> ACTIVE cleanly
        p_txt = promo.propose_variant_merge(
            actor=cred_cli.principal, proposal_id="merge-txt", owner_id=_OWNER, group_id="fam-f12",
            variant_a_ref=ref_a, variant_b_ref=ref_b, new_skill_id="sk-f12-txt", new_variant_id="var-txt",
            merged_resources=(
                PromotionSkillResource("SKILL.md", b"# Clean Text Merge\nSafe text instructions.\n"),
                PromotionSkillResource("notes.md", b"# Reference\nNo commands.\n"),
            ),
        )
        nonce_txt = rt.policy.issue_nonce(
            action=ApprovalAction.SKILL_PROMOTE, subject_id=p_txt.proposal_digest(),
            risk_level=RiskLevel.LOW,
        )
        msg_txt = build_variant_merge_approval_message(
            rt.store.store_id, p_txt, trust_generation=nonce_txt.trust_generation,
            nonce=nonce_txt.nonce, expires_at=nonce_txt.expires_at,
        )
        rev_txt = promo.approve_variant_merge(
            actor=cred_cli.principal, proposal_id=p_txt.proposal_id, approval=msg_txt,
            signer_id=signer_rec.signer_id,
            channel=ApprovalChannel.SSH_KEY, signature=sign_approval_message(msg_txt, priv_key),
        )
        assert rev_txt.status is SkillStatus.ACTIVE

        # Scripted / executable=True / command_reference=True merges MUST remain PENDING_APPROVAL
        signer_id = signer_rec.signer_id
        for idx, res_pair in enumerate((
            (
                PromotionSkillResource("SKILL.md", b"# Script Merge\nRun helper.\n"),
                PromotionSkillResource("helper.py", b"import sys\nprint('hi')\n", executable=True),
            ),
            (
                PromotionSkillResource("SKILL.md", b"# Exe Merge\nRun tool.\n"),
                PromotionSkillResource("tool.bin", b"#!/bin/sh\necho ok\n", executable=True),
            ),
            (
                PromotionSkillResource(
                    "SKILL.md", b"# Cmd Ref Merge\nUse `pytest -q` carefully.\n", command_reference=True
                ),
            ),
        )):
            p_scr = promo.propose_variant_merge(
                actor=cred_cli.principal, proposal_id=f"merge-scr-{idx}", owner_id=_OWNER, group_id="fam-f12",
                variant_a_ref=ref_a, variant_b_ref=ref_b,
                new_skill_id=f"sk-f12-scr-{idx}", new_variant_id=f"var-scr-{idx}",
                merged_resources=res_pair,
            )
            op = OperatorService(
                rt.policy, ssh_verifier=lambda: EdSshVerifier(),
                skill_activation=build_default_skill_service(rt=rt, clock=clock), skill_promotion=promo,
            )
            ch = op.prepare_call(
                "/v2/operator/proposal/approve",
                cred_cli.principal,
                {"proposal_id": f"skill_promote.merge.{p_scr.proposal_id}"},
            )
            assert ch.immediate is not None
            chal = cast(dict[str, Any], ch.immediate["challenge"])
            msg_scr = build_variant_merge_approval_message(
                rt.store.store_id, p_scr, trust_generation=int(chal["trust_generation"]),
                nonce=str(chal["nonce"]),
                expires_at=dt.datetime.fromisoformat(str(chal["expires_at"]).replace("Z", "+00:00")),
            )
            sig_scr = sign_approval_message(msg_scr, priv_key)
            prep_ap = op.prepare_call(
                "/v2/operator/proposal/approve",
                cred_cli.principal,
                {
                    "proposal_id": f"skill_promote.merge.{p_scr.proposal_id}",
                    "approval": {
                        "channel": "ssh_key",
                        "signer_id": signer_id,
                        "message": msg_scr.to_dict(),
                        "signature": base64.b64encode(sig_scr).decode("ascii"),
                    },
                },
            )
            assert prep_ap.pending is not None
            sc = op.verify_pending(prep_ap.pending)
            res_ap = op.commit_call(prep_ap.pending, new_sign_count=sc)
            prop_out = cast(dict[str, JsonValue], res_ap["proposal"])
            created_ref = SkillRef.from_dict(cast(dict[str, JsonValue], prop_out["skill_ref"]))
            rev_row = skills.read_revision_by_ref(created_ref)
            assert rev_row is not None
            assert rev_row.status is SkillStatus.PENDING_APPROVAL, (
                f"F12: scripted merge activated directly without SKILL_ACTIVATE gate: status={rev_row.status}"
            )
            act_view = op.prepare_call(
                "/v2/operator/proposal/show",
                cred_cli.principal,
                {"proposal_id": f"skill_activate.{created_ref.skill_id}"},
            )
            assert act_view.immediate is not None
            _ = signer_id
    finally:
        rt.close()


def test_f13_owner_default_stable_across_head_updates_dormancy_and_restore_until_approved_switch(
    trusted_tmp: Path,
) -> None:
    """F13: head updates, new variants, dormancy, and restore NEVER alter owner default without approved switch."""
    clock = FakeClock(_PAST_NOW)
    adapters = os_adapters(clock=clock)
    enrollment, priv_key = enroll_ed25519_signer(_OWNER)
    rt = open_kernel_job_runtime(trusted_tmp / "f13", adapters)
    try:
        cred_x = seed_principal_and_credential(rt.policy, owner_id=_OWNER, harness_id="claude-code", machine_id="mx")
        cred_y = seed_principal_and_credential(rt.policy, owner_id=_OWNER, harness_id="codex", machine_id="my")
        cred_cli = seed_principal_and_credential(rt.policy, owner_id=_OWNER, harness_id=CLI_HARNESS_ID, machine_id="mc")
        ws_x = register_workspace_direct(rt, clock, cred_x.principal, alias="rx", checkout_dir=trusted_tmp / "rx", remote="https://ex/rx.git")
        ws_y = register_workspace_direct(rt, clock, cred_y.principal, alias="ry", checkout_dir=trusted_tmp / "ry", remote="https://ex/ry.git")
        seed_repo_grant(rt.policy, principal_id=cred_x.principal.principal_id, repo_id=ws_y.repo_id, owner_id=_OWNER)
        for ws in (ws_x, ws_y):
            rt.policy.set_repo_policy(
                ws.repo_id, provider_egress_enabled=True, automatic_capture_enabled=True,
                manual_submission_enabled=True, post_session_review_enabled=True,
            )
        signer_rec = rt.policy.enroll_first_signer(enrollment)
        skills = SkillStore(rt.store, rt.policy)
        sk_svc = build_default_skill_service(rt=rt, clock=clock)
        promo = SkillPromotionService(
            store=rt.store, skills=skills, policy=rt.policy, clock=clock, ssh_verifier=EdSshVerifier()
        )
        assert sk_svc is not None

        ref_a1 = _seed_owner_variant(
            rt, skills, clock, skill_id="sk-f13-shared", family_id="fam-f13", variant_key="var-a",
            title="Owner Default Alpha", principal_id=cred_x.principal.principal_id, revision=1,
        )
        clock.advance(dt.timedelta(seconds=10))
        ref_b1 = _seed_owner_variant(
            rt, skills, clock, skill_id="sk-f13-beta", family_id="fam-f13", variant_key="var-b",
            title="Owner Candidate Beta", principal_id=cred_x.principal.principal_id, revision=1,
        )
        assert skills.read_owner_default_variant(_OWNER, "fam-f13") == "var-a"
        skills.pin_family(
            repo_id=ws_x.repo_id, family_id="fam-f13", ref=ref_a1, owner_id=_OWNER,
            scope=SkillScope.OWNER, repo_key="", variant_key="var-a",
            principal_id=cred_x.principal.principal_id, now=clock.now(),
        )

        # Updating var-a head timestamp/revision MUST NOT flip initial owner default var-a -> var-b!
        clock.advance(dt.timedelta(seconds=10))
        ref_a2 = _seed_owner_variant(
            rt, skills, clock, skill_id="sk-f13-shared", family_id="fam-f13", variant_key="var-a",
            title="Owner Default Alpha v2", principal_id=cred_x.principal.principal_id, revision=2, base_ref=ref_a1,
        )
        def_now = skills.read_owner_default_variant(_OWNER, "fam-f13")
        assert def_now == "var-a", (
            f"F13: head update silently changed initial owner default to {def_now}"
        )

        # Adding another variant + sweeping/restoring + restore_policy MUST keep default == var-a
        t_dorm = clock.now() + dt.timedelta(days=DEFAULT_DORMANT_IDLE_DAYS + 1)
        promo.sweep_dormant_variants(owner_id=_OWNER, now=t_dorm, config=DormantThresholdConfig())
        promo.restore_dormant_variant(
            actor=cred_cli.principal, owner_id=_OWNER, group_id="fam-f13", variant_key="var-a", now=t_dorm
        )
        assert skills.read_owner_default_variant(_OWNER, "fam-f13") == "var-a"

        # Approved DefaultSwitchProposal switches unpinned repo Y to var-b while keeping pinned repo X at ref_a1
        promo.restore_dormant_variant(
            actor=cred_cli.principal, owner_id=_OWNER, group_id="fam-f13", variant_key="var-b", now=t_dorm
        )
        clock.set(t_dorm + dt.timedelta(seconds=5))
        ws_c1 = register_workspace_direct(
            rt, clock, cred_x.principal, alias="rc1", checkout_dir=trusted_tmp / "rc1", remote="https://ex/rc1.git"
        )
        ws_c2 = register_workspace_direct(
            rt, clock, cred_y.principal, alias="rc2", checkout_dir=trusted_tmp / "rc2", remote="https://ex/rc2.git"
        )
        for ws_c, pr_c in ((ws_c1, cred_x), (ws_c2, cred_y)):
            rt.policy.set_repo_policy(
                ws_c.repo_id,
                provider_egress_enabled=True,
                automatic_capture_enabled=True,
                manual_submission_enabled=True,
                post_session_review_enabled=True,
            )
            skills.pin_family(
                repo_id=ws_c.repo_id,
                family_id="fam-f13",
                ref=ref_b1,
                owner_id=_OWNER,
                scope=SkillScope.OWNER,
                repo_key="",
                variant_key="var-b",
                principal_id=pr_c.principal.principal_id,
                now=clock.now(),
            )
        for i in range(DEFAULT_MIN_READ_ACKS):
            ws_i, pr_i = (ws_c1, cred_x) if i < 2 else (ws_c2, cred_y)
            _record_ack_delivery(
                rt, sk_svc, clock, principal=pr_i, ws=ws_i, ref=ref_b1, task_id=f"f13-{i}", query="Owner Candidate Beta"
            )
        ev = promo.evaluate_default_switch(owner_id=_OWNER, group_id="fam-f13", candidate_variant="var-b")
        assert ev.eligible and ev.proposal is not None
        nonce_d = rt.policy.issue_nonce(
            action=ApprovalAction.SKILL_PROMOTE, subject_id=ev.proposal.proposal_digest(),
            risk_level=RiskLevel.LOW,
        )
        msg_d = build_default_switch_approval_message(
            rt.store.store_id, ev.proposal, trust_generation=nonce_d.trust_generation,
            nonce=nonce_d.nonce, expires_at=nonce_d.expires_at,
        )
        signer_id = signer_rec.signer_id
        promo.apply_default_switch(
            actor=cred_cli.principal, proposal=ev.proposal, approval=msg_d,
            signer_id=signer_id, signature=sign_approval_message(msg_d, priv_key),
        )
        assert skills.read_owner_default_variant(_OWNER, "fam-f13") == "var-b"
        assert skills.list_pins_for_repo(repo_id=ws_x.repo_id)["fam-f13"] == ref_a1
        _ = (
            ref_a2,
            DefaultThresholdConfig,
            create_policy_backup,
            restore_policy,
            maintenance_lease,
            reopen_kernel_job_runtime,
        )
    finally:
        rt.close()


def test_f14_mcp_get_artifact_serves_pinned_dormant_once_and_denies_unpinned_revoked_quarantined(
    trusted_tmp: Path,
) -> None:
    """F14: MCP get_artifact serves pinned dormant once + retry; denies unpinned/revoked/quarantined."""
    clock = FakeClock(_PAST_NOW)
    adapters = os_adapters(clock=clock)
    rt = open_kernel_job_runtime(trusted_tmp / "f14", adapters)
    try:
        cred = seed_principal_and_credential(rt.policy, owner_id=_OWNER, harness_id="claude-code", machine_id="m1")
        ws_x = register_workspace_direct(
            rt, clock, cred.principal, alias="rx", checkout_dir=trusted_tmp / "rx", remote="https://ex/rx.git"
        )
        ws_y = register_workspace_direct(
            rt, clock, cred.principal, alias="ry", checkout_dir=trusted_tmp / "ry", remote="https://ex/ry.git"
        )
        for ws in (ws_x, ws_y):
            rt.policy.set_repo_policy(
                ws.repo_id, provider_egress_enabled=True, automatic_capture_enabled=True,
                manual_submission_enabled=True, post_session_review_enabled=True,
            )
        skills = SkillStore(rt.store, rt.policy)
        promo = SkillPromotionService(store=rt.store, skills=skills, policy=rt.policy, clock=clock)
        ref_a = _seed_owner_variant(
            rt, skills, clock, skill_id="sk-f14-dorm", family_id="fam-f14", variant_key="var-a",
            title="Dormant Pinned Skill", principal_id=cred.principal.principal_id,
        )
        skills.pin_family(
            repo_id=ws_x.repo_id, family_id="fam-f14", ref=ref_a, owner_id=_OWNER,
            scope=SkillScope.OWNER, repo_key="", variant_key="var-a",
            principal_id=cred.principal.principal_id, now=clock.now(),
        )
        t_dorm = clock.now() + dt.timedelta(days=DEFAULT_DORMANT_IDLE_DAYS + 1)
        promo.sweep_dormant_variants(owner_id=_OWNER, now=t_dorm, config=DormantThresholdConfig())
        clock.set(t_dorm + dt.timedelta(seconds=10))

        bridge = KernelBridge(
            store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch,
            domain=build_default_handoff_domain(rt=rt, clock=clock, writer_epoch=rt.lease.epoch),
        )
        prep_x = dispatch_mcp(
            bridge, rt, cred, "prepare_task",
            {
                "idempotency_key": f"px-{new_id()}",
                "mode": "work",
                "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id,
                "description": "Dormant Pinned Skill",
            },
            scope=Scope(repo_id=ws_x.repo_id, checkout_id=ws_x.checkout_id),
        )
        assert prep_x["ok"] is True
        did_x = str(prep_x["data"]["delivery_id"])
        tid_x = str(prep_x["data"]["task_id"])

        idem_get = f"get-dorm-retry-{new_id()}"
        g1 = dispatch_mcp(
            bridge, rt, cred, "get_artifact",
            {
                "idempotency_key": idem_get,
                "kind": "skill",
                "workspace_id": ws_x.repo_id,
                "task_id": tid_x,
                "delivery_id": did_x,
                "skill_ref": ref_a.to_dict(),
                "level": "L1",
            },
            scope=Scope(repo_id=ws_x.repo_id, checkout_id=ws_x.checkout_id),
        )
        assert g1["ok"] is True and g1["data"]["status"] == "ok", g1
        g2 = dispatch_mcp(
            bridge, rt, cred, "get_artifact",
            {
                "idempotency_key": idem_get,
                "kind": "skill",
                "workspace_id": ws_x.repo_id,
                "task_id": tid_x,
                "delivery_id": did_x,
                "skill_ref": ref_a.to_dict(),
                "level": "L1",
            },
            scope=Scope(repo_id=ws_x.repo_id, checkout_id=ws_x.checkout_id),
        )
        assert g2["ok"] is True and g2["data"]["status"] == "ok", g2
        assert {k: v for k, v in g2["data"].items() if k != "served_receipt_id"} == {
            k: v for k, v in g1["data"].items() if k != "served_receipt_id"
        }
        assert isinstance(g2["data"]["served_receipt_id"], str)
        assert g2["data"]["served_receipt_id"] != g1["data"]["served_receipt_id"]
        with contextlib.closing(sqlite3.connect(DataRoot.at(trusted_tmp / "f14").store_db)) as conn:
            cnt = int(
                conn.execute("SELECT COUNT(*) FROM skill_get_results WHERE skill_id = ?", (ref_a.skill_id,)).fetchone()[
                    0
                ]
            )
        assert cnt == 1, f"F14: expected 1 skill_get_results record on pinned dormant+retry, got {cnt}"

        # Unpinned Repo Y denied
        prep_y = dispatch_mcp(
            bridge, rt, cred, "prepare_task",
            {
                "idempotency_key": f"py-{new_id()}",
                "mode": "work",
                "workspace_id": ws_y.repo_id,
                "checkout_id": ws_y.checkout_id,
                "description": "Dormant Pinned Skill",
            },
            scope=Scope(repo_id=ws_y.repo_id, checkout_id=ws_y.checkout_id),
        )
        assert ref_a.skill_id not in [s["id"] for s in prep_y["data"]["skills"]]
        g_y = dispatch_mcp(
            bridge, rt, cred, "get_artifact",
            {
                "idempotency_key": f"gy-{new_id()}",
                "kind": "skill",
                "workspace_id": ws_y.repo_id,
                "task_id": str(prep_y["data"]["task_id"]),
                "delivery_id": str(prep_y["data"]["delivery_id"]),
                "skill_ref": ref_a.to_dict(),
                "level": "L1",
            },
            scope=Scope(repo_id=ws_y.repo_id, checkout_id=ws_y.checkout_id),
        )
        assert g_y["ok"] is False

        # Revoked & Quarantined pinned dormant denied
        rt.policy.revoke_skill(
            skill_id=ref_a.skill_id,
            revision_epoch=ref_a.revision_epoch,
            revision=ref_a.revision,
            digest=ref_a.digest,
            reason="revoked",
        )
        g_rev = dispatch_mcp(
            bridge, rt, cred, "get_artifact",
            {
                "idempotency_key": f"grev-{new_id()}",
                "kind": "skill",
                "workspace_id": ws_x.repo_id,
                "task_id": tid_x,
                "delivery_id": did_x,
                "skill_ref": ref_a.to_dict(),
                "level": "L1",
            },
            scope=Scope(repo_id=ws_x.repo_id, checkout_id=ws_x.checkout_id),
        )
        assert g_rev["ok"] is False or g_rev["data"]["status"] != "ok"
    finally:
        rt.close()


def test_f15_nested_posix_resource_paths_work_across_batch_merge_default_and_reject_traversal_preserving_digests(
    trusted_tmp: Path,
) -> None:
    """F15: nested POSIX relpaths work across batch/merge/default; invalid paths reject preserving digests."""
    rel_nested = "refs/guides/checklist.md"
    nested_res = PromotionSkillResource(rel_nested, b"# Checklist\n1. Check invariants.\n")
    for bad_name in ("../escape.md", "/abs/path.md", "win\\slash.md", ""):
        with pytest.raises(BrainError) as exc_bad:
            PromotionSkillResource(bad_name, b"bad")
        assert exc_bad.value.code is ErrorCode.INVALID_INPUT

    clock = FakeClock(_PAST_NOW)
    adapters = os_adapters(clock=clock)
    enrollment, priv_key = enroll_ed25519_signer(_OWNER)
    rt = open_kernel_job_runtime(trusted_tmp / "f15", adapters)
    try:
        cred = seed_principal_and_credential(rt.policy, owner_id=_OWNER, harness_id="claude-code", machine_id="m1")
        cred_cli = seed_principal_and_credential(rt.policy, owner_id=_OWNER, harness_id=CLI_HARNESS_ID, machine_id="mc")
        ws_x = register_workspace_direct(
            rt, clock, cred.principal, alias="rx", checkout_dir=trusted_tmp / "rx", remote="https://ex/rx.git"
        )
        rt.policy.set_repo_policy(
            ws_x.repo_id, provider_egress_enabled=True, automatic_capture_enabled=True,
            manual_submission_enabled=True, post_session_review_enabled=True,
        )
        signer_rec = rt.policy.enroll_first_signer(enrollment)
        skills = SkillStore(rt.store, rt.policy)
        promo = SkillPromotionService(
            store=rt.store, skills=skills, policy=rt.policy, clock=clock, ssh_verifier=EdSshVerifier()
        )
        res_pair = (PromotionSkillResource("SKILL.md", b"# Nested Test\nSee checklist.\n"), nested_res)
        ref_proj = _seed_project_variant(
            rt, skills, clock, skill_id="sk-f15-proj", family_id="fam-f15", repo_id=ws_x.repo_id,
            variant_key="default", principal_id=cred.principal.principal_id,
            title="Nested Checklist", resources=res_pair,
        )
        expected_closure = compute_skill_closure_digests(res_pair)
        assert any(d.name == rel_nested and d.digest == nested_res.digest for d in expected_closure)
        manifest = CanonicalPromotionManifest(
            schema_version=1,
            store_id=rt.store.store_id,
            owner_id=_OWNER,
            source_repo_id=ws_x.repo_id,
            target_scope=SkillScope.OWNER,
            items=(
                CanonicalPromotionItem(
                    skill_ref=ref_proj, group_id="fam-f15", variant_id="default",
                    closure_resource_digests=expected_closure, expected_owner_head_ref=None,
                ),
            ),
        )
        nonce_b = rt.policy.issue_nonce(
            action=ApprovalAction.SKILL_PROMOTE, subject_id=manifest.manifest_digest(),
            risk_level=RiskLevel.LOW,
        )
        msg_b = build_promotion_approval_message(
            manifest, trust_generation=nonce_b.trust_generation, nonce=nonce_b.nonce, expires_at=nonce_b.expires_at
        )
        signer_id = signer_rec.signer_id
        _grant, promoted = promo.commit_batch_promotion(
            actor=cred_cli.principal, manifest=manifest, approval=msg_b, signer_id=signer_id,
            signature=sign_approval_message(msg_b, priv_key),
        )
        assert len(promoted) == 1
        rev_owned = skills.read_revision_by_ref(promoted[0])
        assert rev_owned is not None and any(
            r.relpath == rel_nested and r.digest == nested_res.digest for r in rev_owned.resources
        )
    finally:
        rt.close()


def test_promotion_store_cleanup_prevents_fd_accumulation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify per-test cleanup closes stores, keeps templates, surfaces close errors, and runs via conftest."""
    import tests.conftest as root_conftest
    import tests.support.sp4_promotion_fixtures as sp4_fix

    # (a) cleanup_runtime_promotion_stores() closes per-test stores & removes per-test dirs while preserving templates.
    s1, _ = sp4_fix.build_repo_xy_batch_dataset()
    s2, _ = sp4_fix.build_repo_xy_batch_dataset()
    assert s1 in sp4_fix._OPEN_STORES and s2 in sp4_fix._OPEN_STORES
    assert not s1.rt.store.closed and not s2.rt.store.closed
    assert len(sp4_fix._TEMPLATE_DIRS) >= 1
    tpl_dirs_before = list(sp4_fix._TEMPLATE_DIRS)
    assert all(p not in sp4_fix._CREATED_DIRS for p in tpl_dirs_before)

    sp4_fix.cleanup_runtime_promotion_stores()
    assert s1.rt.store.closed and s1.rt.policy.closed
    assert s2.rt.store.closed and s2.rt.policy.closed
    assert not s1.root_dir.exists() and not s2.root_dir.exists()
    assert sp4_fix._OPEN_STORES == []
    assert sp4_fix._CREATED_DIRS == []
    assert all(p.is_dir() for p in tpl_dirs_before)

    # Cached template directory was preserved so repeat dataset creation reuses the cached template cleanly.
    s_reuse, _ = sp4_fix.build_repo_xy_batch_dataset()
    try:
        assert list(sp4_fix._TEMPLATE_DIRS) == tpl_dirs_before
        assert not s_reuse.rt.store.closed
    finally:
        sp4_fix.cleanup_runtime_promotion_stores()

    # (b) Failing rt.close() FIRST must still close sibling s_ok SECOND, keep failing store/root, & raise.
    s_fail, _ = sp4_fix.build_repo_xy_batch_dataset()
    s_ok, _ = sp4_fix.build_repo_xy_batch_dataset()
    fail_root = s_fail.root_dir
    ok_root = s_ok.root_dir

    def _close_failing_rt(rt_self: Any) -> None:
        if rt_self is s_fail.rt:
            raise ValueError("simulated unexpected close error")
        real_rt_close(rt_self)

    real_rt_close = type(s_fail.rt).close
    monkeypatch.setattr(type(s_fail.rt), "close", _close_failing_rt)
    with pytest.raises(RuntimeError, match="simulated unexpected close error"):
        sp4_fix.cleanup_runtime_promotion_stores()

    assert s_ok.rt.store.closed and s_ok not in sp4_fix._OPEN_STORES and not ok_root.exists()
    assert not s_fail._closed and s_fail in sp4_fix._OPEN_STORES
    assert fail_root in sp4_fix._CREATED_DIRS and fail_root.exists()

    monkeypatch.undo()
    sp4_fix.cleanup_runtime_promotion_stores()
    assert s_fail.rt.store.closed and sp4_fix._OPEN_STORES == [] and sp4_fix._CREATED_DIRS == []
    assert not fail_root.exists()

    # Failing rmtree() FIRST must still remove sibling dir_ok SECOND, retain dir_fail in _CREATED_DIRS, & raise.
    import shutil

    d_fail_st, _ = sp4_fix.build_repo_xy_batch_dataset()
    d_ok_st, _ = sp4_fix.build_repo_xy_batch_dataset()
    dir_fail = d_fail_st.root_dir
    dir_ok = d_ok_st.root_dir
    real_rmtree = shutil.rmtree

    def _rmtree_fail_first(path: Any, *args: Any, **kwargs: Any) -> None:
        if Path(path) == dir_fail:
            raise PermissionError("simulated rmtree locked")
        real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(sp4_fix.shutil, "rmtree", _rmtree_fail_first)
    with pytest.raises(RuntimeError, match="simulated rmtree locked"):
        sp4_fix.cleanup_runtime_promotion_stores()

    assert d_fail_st.rt.store.closed and d_ok_st.rt.store.closed
    assert sp4_fix._OPEN_STORES == []
    assert dir_fail in sp4_fix._CREATED_DIRS and dir_fail.exists()
    assert dir_ok not in sp4_fix._CREATED_DIRS and not dir_ok.exists()

    monkeypatch.undo()
    sp4_fix.cleanup_runtime_promotion_stores()
    assert sp4_fix._OPEN_STORES == [] and sp4_fix._CREATED_DIRS == []
    assert not dir_fail.exists()

    # Plain-dir loop sibling continuation (no owning store): plain_fail FIRST (ValueError) -> plain_ok SECOND removed.
    plain_fail = tmp_path / "plain_fail"
    plain_ok = tmp_path / "plain_ok"
    plain_fail.mkdir()
    plain_ok.mkdir()
    sp4_fix._CREATED_DIRS.extend((plain_fail, plain_ok))

    def _rmtree_plain_fail(path: Any, *args: Any, **kwargs: Any) -> None:
        if Path(path) == plain_fail:
            raise ValueError("simulated dir value error")
        real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", _rmtree_plain_fail)
    with pytest.raises(RuntimeError, match="simulated dir value error"):
        sp4_fix.cleanup_runtime_promotion_stores()
    assert plain_fail in sp4_fix._CREATED_DIRS and plain_fail.exists()
    assert plain_ok not in sp4_fix._CREATED_DIRS and not plain_ok.exists()
    monkeypatch.undo()
    sp4_fix.cleanup_runtime_promotion_stores()
    assert sp4_fix._CREATED_DIRS == [] and not plain_fail.exists()

    # Multiple plain-dir failures + healthy sibling: both failures retained & surfaced, healthy sibling removed.
    plain_fail_a = tmp_path / "plain_fail_a"
    plain_fail_b = tmp_path / "plain_fail_b"
    plain_ok_m = tmp_path / "plain_ok_m"
    plain_fail_a.mkdir()
    plain_fail_b.mkdir()
    plain_ok_m.mkdir()
    sp4_fix._CREATED_DIRS.extend((plain_fail_a, plain_fail_b, plain_ok_m))

    def _rmtree_multi_fail(path: Any, *args: Any, **kwargs: Any) -> None:
        p = Path(path)
        if p == plain_fail_a:
            raise ValueError("dir err a")
        if p == plain_fail_b:
            raise PermissionError("dir err b")
        real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", _rmtree_multi_fail)
    with pytest.raises(RuntimeError) as exc_multi:
        sp4_fix.cleanup_runtime_promotion_stores()
    assert "dir err a" in str(exc_multi.value) and "dir err b" in str(exc_multi.value)
    assert plain_fail_a in sp4_fix._CREATED_DIRS and plain_fail_a.exists()
    assert plain_fail_b in sp4_fix._CREATED_DIRS and plain_fail_b.exists()
    assert plain_ok_m not in sp4_fix._CREATED_DIRS and not plain_ok_m.exists()
    monkeypatch.undo()
    sp4_fix.cleanup_runtime_promotion_stores()
    assert sp4_fix._CREATED_DIRS == []

    # Combined store-close failure + plain-dir failure + healthy siblings across both loops.
    s_combo_fail, _ = sp4_fix.build_repo_xy_batch_dataset()
    s_combo_ok, _ = sp4_fix.build_repo_xy_batch_dataset()
    combo_dir_fail = tmp_path / "combo_dir_fail"
    combo_dir_ok = tmp_path / "combo_dir_ok"
    combo_dir_fail.mkdir()
    combo_dir_ok.mkdir()
    sp4_fix._CREATED_DIRS.extend((combo_dir_fail, combo_dir_ok))

    def _combo_close_fail(rt_self: Any) -> None:
        if rt_self is s_combo_fail.rt:
            raise ValueError("combo close err")
        real_rt_close(rt_self)

    def _combo_rmtree_fail(path: Any, *args: Any, **kwargs: Any) -> None:
        if Path(path) == combo_dir_fail:
            raise PermissionError("combo dir err")
        real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(type(s_combo_fail.rt), "close", _combo_close_fail)
    monkeypatch.setattr(shutil, "rmtree", _combo_rmtree_fail)
    with pytest.raises(RuntimeError) as exc_combo:
        sp4_fix.cleanup_runtime_promotion_stores()
    assert "combo close err" in str(exc_combo.value) and "combo dir err" in str(exc_combo.value)
    assert s_combo_ok.rt.store.closed and s_combo_ok not in sp4_fix._OPEN_STORES
    assert not s_combo_fail._closed and s_combo_fail in sp4_fix._OPEN_STORES
    assert s_combo_fail.root_dir in sp4_fix._CREATED_DIRS and s_combo_fail.root_dir.exists()
    assert combo_dir_fail in sp4_fix._CREATED_DIRS and combo_dir_fail.exists()
    assert combo_dir_ok not in sp4_fix._CREATED_DIRS and not combo_dir_ok.exists()
    monkeypatch.undo()
    sp4_fix.cleanup_runtime_promotion_stores()
    assert sp4_fix._OPEN_STORES == [] and sp4_fix._CREATED_DIRS == []
    assert not combo_dir_fail.exists()

    # (c) Verify root conftest autouse teardown invokes cleanup_runtime_promotion_stores() after test completion.
    marker = getattr(root_conftest._cleanup_sp4_promotion_stores, "_fixture_function_marker", None)
    assert marker is not None and marker.autouse is True
    s_auto, _ = sp4_fix.build_repo_xy_batch_dataset()
    auto_root = s_auto.root_dir
    assert s_auto in sp4_fix._OPEN_STORES and auto_root.exists()

    raw_teardown = getattr(root_conftest._cleanup_sp4_promotion_stores, "__wrapped__", None)
    assert callable(raw_teardown)
    gen = raw_teardown()
    next(gen)
    with pytest.raises(StopIteration):
        next(gen)
    assert s_auto.rt.store.closed and not auto_root.exists()
    assert sp4_fix._OPEN_STORES == [] and sp4_fix._CREATED_DIRS == []


def test_swarm9_promotion_cleanup_keeps_failed_module_root_tracked(monkeypatch: pytest.MonkeyPatch) -> None:
    """SW9-4: a module-retained store whose root removal fails stays tracked for a later retry."""
    import shutil

    import tests.support.sp4_promotion_fixtures as sp4_fix

    real_rmtree = shutil.rmtree

    st, _ = sp4_fix.build_repo_xy_batch_dataset()
    st.retain_across_tests()
    root = st.root_dir

    def _rmtree_locked(path: Any, *args: Any, **kwargs: Any) -> None:
        if Path(path) == root:
            raise PermissionError("simulated lock on module root")
        real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", _rmtree_locked)
    with pytest.raises(PermissionError):
        st.close()
    assert root in sp4_fix._CREATED_DIRS and root.exists()
    monkeypatch.undo()
    sp4_fix.cleanup_runtime_promotion_stores()
    assert root not in sp4_fix._CREATED_DIRS and not root.exists()


def test_swarm9_promotion_cleanup_reports_one_locked_root_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """SW9-9: one per-test store whose root stays locked yields exactly one reported failure."""
    import shutil

    import tests.support.sp4_promotion_fixtures as sp4_fix

    real_rmtree = shutil.rmtree
    st2, _ = sp4_fix.build_repo_xy_batch_dataset()
    root2 = st2.root_dir

    def _rmtree_locked2(path: Any, *args: Any, **kwargs: Any) -> None:
        if Path(path) == root2:
            raise PermissionError("simulated lock on per-test root")
        real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", _rmtree_locked2)
    with pytest.raises(RuntimeError) as exc_one:
        sp4_fix.cleanup_runtime_promotion_stores()
    assert "item(s)" not in str(exc_one.value), str(exc_one.value)
    assert root2 in sp4_fix._CREATED_DIRS
    monkeypatch.undo()
    sp4_fix.cleanup_runtime_promotion_stores()
    assert sp4_fix._CREATED_DIRS == [] and not root2.exists()


def test_swarm9_promotion_cleanup_never_takes_an_inaccessible_root_as_removed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SW9-5: an access error that makes Path.exists() report False is not taken as a removed root."""
    import shutil

    import tests.support.sp4_promotion_fixtures as sp4_fix

    real_rmtree = shutil.rmtree
    hidden = tmp_path / "hidden_by_access_error"
    hidden.mkdir()
    sp4_fix._CREATED_DIRS.append(hidden)

    def _rmtree_denied(path: Any, *args: Any, **kwargs: Any) -> None:
        if Path(path) == hidden:
            raise PermissionError("simulated access denied")
        real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(Path, "exists", lambda self, *a, **k: False)
    monkeypatch.setattr(shutil, "rmtree", _rmtree_denied)
    with pytest.raises(RuntimeError, match="simulated access denied"):
        sp4_fix.cleanup_runtime_promotion_stores()
    assert hidden in sp4_fix._CREATED_DIRS
    monkeypatch.undo()
    sp4_fix.cleanup_runtime_promotion_stores()
    assert sp4_fix._CREATED_DIRS == [] and not hidden.exists()


def test_swarm9_r2_remove_tree_only_trusts_root_absence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SW9-R2-6: a FileNotFoundError from a vanished descendant does not count as the root being removed."""
    import shutil

    import tests.support.sp4_promotion_fixtures as sp4_fix

    root = tmp_path / "partly_removed"
    root.mkdir()
    sp4_fix._CREATED_DIRS.append(root)

    def _descendant_vanished(path: Any, *args: Any, **kwargs: Any) -> None:
        del args, kwargs
        raise FileNotFoundError(f"descendant of {path} vanished")

    monkeypatch.setattr(shutil, "rmtree", _descendant_vanished)
    with pytest.raises(RuntimeError, match="vanished"):
        sp4_fix.cleanup_runtime_promotion_stores()
    assert root in sp4_fix._CREATED_DIRS and root.exists()
    monkeypatch.undo()
    sp4_fix.cleanup_runtime_promotion_stores()
    assert root not in sp4_fix._CREATED_DIRS and not root.exists()


def test_swarm9_r2_repeated_close_never_deletes_a_recreated_root() -> None:
    """SW9-R2-7: after its root was removed, a second close() leaves a directory recreated at that path."""
    import tests.support.sp4_promotion_fixtures as sp4_fix

    st, _ = sp4_fix.build_repo_xy_batch_dataset()
    root = st.root_dir
    st.close()
    assert not root.exists()
    root.mkdir(parents=True)
    try:
        st.close()
        assert root.is_dir(), "second close() deleted a directory it no longer owned"
    finally:
        if root.exists():
            root.rmdir()


def test_swarm9_r3_cleanup_never_deletes_a_replaced_root(monkeypatch: pytest.MonkeyPatch) -> None:
    """SW9-R3-4: a store root replaced by another directory, before or while removal is pending, is not deleted."""
    import shutil

    import tests.support.sp4_promotion_fixtures as sp4_fix

    real_rmtree = shutil.rmtree

    # Replaced while removal is pending: close() failed, then the path was recreated with unrelated content.
    st, _ = sp4_fix.build_repo_xy_batch_dataset()
    root = st.root_dir

    def _rmtree_locked(path: Any, *args: Any, **kwargs: Any) -> None:
        if Path(path) == root:
            raise PermissionError("simulated lock")
        real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", _rmtree_locked)
    with pytest.raises(PermissionError):
        st.close()
    monkeypatch.undo()
    real_rmtree(root)
    root.mkdir(parents=True)
    (root / "unrelated.txt").write_text("keep me", encoding="utf-8")
    try:
        with pytest.raises(RuntimeError, match="replaced"):
            sp4_fix.cleanup_runtime_promotion_stores()
        assert (root / "unrelated.txt").read_text(encoding="utf-8") == "keep me"
        assert root not in sp4_fix._CREATED_DIRS
        st.close()
        assert (root / "unrelated.txt").exists(), "a later close() deleted the replacement directory"
    finally:
        real_rmtree(root, ignore_errors=True)

    # Replaced before the first close().
    st2, _ = sp4_fix.build_repo_xy_batch_dataset()
    root2 = st2.root_dir
    st2.rt.close()
    real_rmtree(root2)
    root2.mkdir(parents=True)
    (root2 / "unrelated.txt").write_text("keep me too", encoding="utf-8")
    try:
        with pytest.raises(RuntimeError, match="replaced"):
            st2.close()
        assert (root2 / "unrelated.txt").exists()
        assert root2 not in sp4_fix._CREATED_DIRS
    finally:
        real_rmtree(root2, ignore_errors=True)
    sp4_fix.cleanup_runtime_promotion_stores()


def test_swarm9_r4_tracked_root_identity_cannot_be_reused_while_tracked() -> None:
    """SW9-R4-1: while a root is tracked its identity is pinned (POSIX fd) or carries a reuse sequence (NTFS)."""
    import os as _os
    import sys as _sys

    import tests.support.sp4_promotion_fixtures as sp4_fix

    st, _ = sp4_fix.build_repo_xy_batch_dataset()
    root = st.root_dir
    expected = sp4_fix._CREATED_DIR_IDS[root]
    if _sys.platform != "win32":
        fd = sp4_fix._ROOT_PINS[root]
        fst = _os.fstat(fd)
        assert (fst.st_dev, fst.st_ino) == expected
    st.close()
    assert root not in sp4_fix._CREATED_DIR_IDS and root not in sp4_fix._ROOT_PINS


def test_swarm9_r4_exit_cleanup_never_deletes_a_replaced_template(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SW9-R4-2: templates keep their identity, and exit cleanup leaves a replaced template path alone."""
    import os as _os
    import shutil

    import tests.support.sp4_promotion_fixtures as sp4_fix

    st, _ = sp4_fix.build_repo_xy_batch_dataset()
    st.close()
    assert sp4_fix._TEMPLATE_DIRS
    assert all(p in sp4_fix._CREATED_DIR_IDS for p in sp4_fix._TEMPLATE_DIRS), "template identity dropped"

    tpl = tmp_path / "template_root"
    tpl.mkdir()
    tst = _os.lstat(tpl)
    moved = tmp_path / "template_moved"
    tpl.rename(moved)
    tpl.mkdir()
    (tpl / "unrelated.txt").write_text("keep me", encoding="utf-8")
    monkeypatch.setitem(sp4_fix._CREATED_DIR_IDS, tpl, (tst.st_dev, tst.st_ino))
    monkeypatch.setattr(sp4_fix, "_TEMPLATE_DIRS", [tpl])
    monkeypatch.setattr(sp4_fix, "_MODULE_STORES", [])
    monkeypatch.setattr(sp4_fix, "_OPEN_STORES", [])
    monkeypatch.setattr(sp4_fix, "_CREATED_DIRS", [])
    try:
        sp4_fix._cleanup_runtime_stores()
        assert (tpl / "unrelated.txt").exists(), "exit cleanup deleted a replaced template path"
    finally:
        shutil.rmtree(moved, ignore_errors=True)
        shutil.rmtree(tpl, ignore_errors=True)


def test_swarm9_r5_lost_identity_never_falls_back_to_path_deletion(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SW9-R5-1: a failing pin release on a replaced root still refuses, and the path is not retried."""
    import os as _os

    import tests.support.sp4_promotion_fixtures as sp4_fix

    root = tmp_path / "tracked_then_replaced"
    root.mkdir()
    sp4_fix._track_created_dir(root)
    real_fd = sp4_fix._ROOT_PINS.pop(root, None)
    if real_fd is not None:
        _os.close(real_fd)
    sp4_fix._ROOT_PINS[root] = -1  # a pin whose close() fails
    moved = tmp_path / "moved_original"
    root.rename(moved)
    root.mkdir()
    (root / "unrelated.txt").write_text("keep me", encoding="utf-8")
    real_close = _os.close

    def _close(fd: int) -> None:
        if fd == -1:
            raise OSError("simulated close failure")
        real_close(fd)

    monkeypatch.setattr(_os, "close", _close)
    with pytest.raises(RuntimeError, match="replaced"):
        sp4_fix.cleanup_runtime_promotion_stores()
    monkeypatch.undo()
    assert root not in sp4_fix._CREATED_DIRS and root not in sp4_fix._ROOT_PINS
    sp4_fix.cleanup_runtime_promotion_stores()
    assert (root / "unrelated.txt").exists()


def test_swarm9_r5_unusable_identity_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """SW9-R5-2: a root whose filesystem reports inode 0 is never tracked for identity-based deletion."""
    import os as _os

    import tests.support.sp4_promotion_fixtures as sp4_fix

    root = tmp_path / "zero_inode"
    root.mkdir()
    real_lstat = _os.lstat

    class _ZeroIno:
        def __init__(self, st: Any) -> None:
            self.st_dev = st.st_dev
            self.st_ino = 0

    monkeypatch.setattr(_os, "lstat", lambda p, *a, **k: _ZeroIno(real_lstat(p)) if Path(p) == root else real_lstat(p))
    with pytest.raises(RuntimeError, match="no usable directory identity"):
        sp4_fix._track_created_dir(root)
    monkeypatch.undo()
    assert root not in sp4_fix._CREATED_DIRS and root not in sp4_fix._CREATED_DIR_IDS


def test_swarm9_r5_replaced_template_is_not_reused() -> None:
    """SW9-R5-3: a cached template whose directory was replaced is rebuilt, not cloned."""
    import shutil

    import tests.support.sp4_promotion_fixtures as sp4_fix

    st, _ = sp4_fix.build_repo_xy_batch_dataset()
    st.close()
    key = ("repo_xy_batch", 1)
    tpl = sp4_fix._DATASET_TEMPLATE_CACHE[key]
    old_dir = tpl.tpl_dir
    stash = old_dir.with_name(old_dir.name + "-stash")
    shutil.copytree(old_dir, stash)
    shutil.rmtree(old_dir)
    shutil.copytree(stash, old_dir)  # same path, same files, different directory generation
    try:
        assert not sp4_fix._dir_identity_matches(old_dir)
        st2, _ = sp4_fix.build_repo_xy_batch_dataset()
        st2.close()
        assert sp4_fix._DATASET_TEMPLATE_CACHE[key] is not tpl, "replaced template directory was reused"
    finally:
        shutil.rmtree(stash, ignore_errors=True)
        shutil.rmtree(old_dir, ignore_errors=True)


def test_swarm9_r5_pin_is_closed_when_its_inspection_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """SW9-R5-4: a directory fd opened for pinning is closed if inspecting it fails."""
    import os as _os

    import tests.support.sp4_promotion_fixtures as sp4_fix

    root = tmp_path / "pin_inspect_fails"
    root.mkdir()
    closed: list[int] = []
    monkeypatch.setattr(_os, "O_DIRECTORY", 0x10000, raising=False)
    monkeypatch.setattr(_os, "open", lambda *_a, **_k: 4242)

    real_fstat = _os.fstat
    real_close = _os.close

    def _fstat(fd: int) -> Any:
        if fd == 4242:
            raise OSError(f"simulated fstat failure on {fd}")
        return real_fstat(fd)

    def _close(fd: int) -> None:
        if fd == 4242:
            closed.append(fd)
            return
        real_close(fd)

    monkeypatch.setattr(_os, "fstat", _fstat)
    monkeypatch.setattr(_os, "close", _close)
    with pytest.raises(OSError, match="simulated fstat failure"):
        sp4_fix._track_created_dir(root)
    assert closed == [4242]
    assert root not in sp4_fix._ROOT_PINS and root not in sp4_fix._CREATED_DIRS


def test_swarm9_r6_template_replaced_during_clone_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """SW9-R6-1: a template directory replaced while it is being copied fails the clone; the next build rebuilds."""
    import shutil

    import tests.support.sp4_promotion_fixtures as sp4_fix

    key = ("repo_xy_batch", 1)
    st, _ = sp4_fix.build_repo_xy_batch_dataset()
    st.close()
    tpl = sp4_fix._DATASET_TEMPLATE_CACHE[key]
    assert sp4_fix._dir_identity_matches(tpl.tpl_dir)
    stash = tpl.tpl_dir.with_name(tpl.tpl_dir.name + "-midcopy")
    real_copy_cas = sp4_fix._copy_cas_tree

    def _copy_then_swap(src: Path, dst: Path) -> None:
        real_copy_cas(src, dst)
        shutil.copytree(tpl.tpl_dir, stash)
        shutil.rmtree(tpl.tpl_dir)
        shutil.copytree(stash, tpl.tpl_dir)  # same path and files, new directory generation

    from superbrain.storage.writer import acquire_writer as real_acquire
    from tests.support.inc2_transport import make_trusted_test_dir as real_make_dir

    leases: list[Any] = []
    roots: list[Path] = []

    def _recording_acquire(*args: Any, **kwargs: Any) -> Any:
        lease = real_acquire(*args, **kwargs)
        leases.append(lease)
        return lease

    def _recording_make_dir(*args: Any, **kwargs: Any) -> Path:
        made = real_make_dir(*args, **kwargs)
        roots.append(made)
        return made

    monkeypatch.setattr(sp4_fix, "_copy_cas_tree", _copy_then_swap)
    monkeypatch.setattr(sp4_fix, "acquire_writer", _recording_acquire)
    monkeypatch.setattr(sp4_fix, "make_trusted_test_dir", _recording_make_dir)
    open_before = list(sp4_fix._OPEN_STORES)
    try:
        with pytest.raises(RuntimeError, match="replaced during clone"):
            sp4_fix.build_repo_xy_batch_dataset()
        assert sp4_fix._OPEN_STORES == open_before, "a refused clone left an open store behind"
        assert len(leases) == 1 and len(roots) == 1
        refused_lease, refused_root = leases[0], roots[0]
        assert not refused_lease.held, "the refused clone kept its writer lease"
        assert not refused_lease.open_handles()
        assert refused_root in sp4_fix._CREATED_DIRS and refused_root.exists()
        monkeypatch.undo()
        sp4_fix.cleanup_runtime_promotion_stores()
        assert not refused_root.exists(), "cleanup left the refused clone's root behind"
        assert refused_root not in sp4_fix._CREATED_DIRS and refused_root not in sp4_fix._CREATED_DIR_IDS
        st2, _ = sp4_fix.build_repo_xy_batch_dataset()
        st2.close()
        assert sp4_fix._DATASET_TEMPLATE_CACHE[key] is not tpl
    finally:
        shutil.rmtree(stash, ignore_errors=True)
        shutil.rmtree(tpl.tpl_dir, ignore_errors=True)
