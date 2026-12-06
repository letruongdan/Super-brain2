"""SP6 Stream D oracle tests: signal eligibility, Q25 pre-approval, drift, and phase separation."""

from __future__ import annotations

import base64
import json
import os
import re
import struct
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from superbrain.adapters.os import os_adapters
from superbrain.application import sp6_proposals as sp6
from superbrain.application.review_apply import ReviewApplyService, TargetWriteInput
from superbrain.core import _kernel_approval as ka
from superbrain.core._kernel_base import ResourceDigest
from superbrain.core._kernel_workspace import RepoFlags
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import ManagedFormat
from superbrain.domain.improvement import proposal_gen as pg
from superbrain.domain.improvement.proposal_gen._drift import detect_policy_and_target_drift
from superbrain.storage.proposals import PolicyApplyAuthority, StoreProposalAdapter
from tests.support.clock import FakeClock
from tests.support.fs import digest_tree
from tests.support.inc2_fixture import open_kernel_job_runtime

RISK_POLICY_VERSION, ApprovalAction, ApprovalChannel = ka.RISK_POLICY_VERSION, ka.ApprovalAction, ka.ApprovalChannel
Layer2State, RecoveryScope, RiskLevel, RiskResource = ka.Layer2State, ka.RecoveryScope, ka.RiskLevel, ka.RiskResource
SignerEnrollment, required_channels = ka.SignerEnrollment, ka.required_channels
ClaimType, ComponentId, DeliveryChannel = pg.ClaimType, pg.ComponentId, pg.DeliveryChannel
EvidenceChannel, EvidenceItem, EvidenceStatus = pg.EvidenceChannel, pg.EvidenceItem, pg.EvidenceStatus
SignalKind, SkillRevisionSpec, TargetSnapshotEntry = pg.SignalKind, pg.SkillRevisionSpec, pg.TargetSnapshotEntry
TargetSpec, WorldSnapshot = pg.TargetSpec, pg.WorldSnapshot
BASE_COMMIT, C6_SIGNAL_SCOPES = pg.BASE_COMMIT, pg.C6_SIGNAL_SCOPES
COMPONENT_ELIGIBILITY_MATRIX, ELIGIBILITY_MATRIX_SPECS = pg.COMPONENT_ELIGIBILITY_MATRIX, pg.ELIGIBILITY_MATRIX_SPECS
OPEN_POLICY_DECISIONS, RESERVED_SKILL_SCOPE_DIGEST_NAME = pg.OPEN_POLICY_DECISIONS, pg.RESERVED_SKILL_SCOPE_DIGEST_NAME
SPEC_PATH, SPEC_SHA256 = pg.SPEC_PATH, pg.SPEC_SHA256
ConnectedHarnessState, EligibilityOutcome = pg.ConnectedHarnessState, pg.EligibilityOutcome
LifecyclePhase, PolicySnapshot, ProposalRequest, ProposalScope = (
    pg.LifecyclePhase, pg.PolicySnapshot, pg.ProposalRequest, pg.ProposalScope)
apply_proposal, approve_proposal = pg.apply_proposal, pg.approve_proposal
build_apply_challenge, evaluate_proposal_generation = pg.build_apply_challenge, pg.evaluate_proposal_generation
D_A, D_B, D_C, D_DRIFT = "sha256:" + "a" * 64, "sha256:" + "b" * 64, "sha256:" + "c" * 64, "sha256:" + "f" * 64
REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "sp6" / "proposal_gen"
DESIGN_DOC = REPO_ROOT / "docs" / "design" / "sp6-change-proposal-oracle.md"
IMPROVEMENT_INIT = REPO_ROOT / "src" / "superbrain" / "domain" / "improvement" / "__init__.py"
CHECKOUT_ROOT = str(Path(os.path.abspath(os.sep)) / "repos" / "demo")
BASE_TIME = datetime(2026, 12, 6, 4, 0, tzinfo=UTC)


def _ev(
    idx: int, *, channel: EvidenceChannel = EvidenceChannel.CAPTURE_ADAPTER,
    claim_type: ClaimType = ClaimType.TECHNICAL, source_verification: str = "verified_host",
    status: EvidenceStatus = EvidenceStatus.ACTIVE, repo_id: str = "repo-1",
    task_id: str | None = None, session_ref: str | None = None, proof_digest: str | None = None,
    client_claimed_source: str | None = None, failed_before: bool = True,
) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=f"ev-{idx}", owner_id="dan", repo_id=repo_id, task_id=task_id or f"task-{idx}",
        session_ref=session_ref or f"hmac-sess-{idx}", channel=channel, claim_type=claim_type,
        proof_digest=proof_digest or f"sha256:{str(idx) * 64}"[:71], source_verification=source_verification,
        status=status, client_claimed_source=client_claimed_source,
        native_host_receipt_id=f"nhr-{idx}" if source_verification == "verified_host" else None,
        approval_receipt_id=f"apr-{idx}" if source_verification == "receipt_verified" else None,
        check_failed_before_fix=failed_before, check_passed_after_fix=True, command_matched=True,
    )


def _dup_ev(i: int) -> EvidenceItem:
    return _ev(i, task_id="task-dup", session_ref="sess-dup", proof_digest=D_A)


def _evidence_preset(name: str) -> tuple[EvidenceItem, ...]:
    sub, op = EvidenceChannel.SUBMIT_EPISODE, EvidenceChannel.OPERATOR_LESSON_CONFIRM
    return {
        "empty": (), "two_independent_tool_observed": (_ev(1), _ev(2)),
        "two_independent_tool_observed_strategy": (_ev(1, failed_before=False), _ev(2, failed_before=False)),
        "agent_reported_repeated_5x": tuple(_ev(i, channel=sub, source_verification="none") for i in range(1, 6)),
        "agent_reported_repeated_5x_spoofed": tuple(
            _ev(i, channel=sub, source_verification="none", client_claimed_source="tool_observed")
            for i in range(1, 6)),
        "unverified_capture": (_ev(1, source_verification="unverified"), _ev(2, source_verification="unverified")),
        "duplicate_same_task_session_proof": (_dup_ev(1), _dup_ev(2)),
        "quarantined_evidence": (_ev(1, status=EvidenceStatus.QUARANTINED), _ev(2)),
        "cross_repo_evidence": (_ev(1, repo_id="repo-other"), _ev(2)),
        "two_user_confirmed_preference": tuple(
            _ev(i, channel=op, claim_type=ClaimType.PREFERENCE, source_verification="receipt_verified")
            for i in (1, 2)),
        "two_user_confirmed_technical": tuple(
            _ev(i, channel=op, claim_type=ClaimType.TECHNICAL, source_verification="receipt_verified")
            for i in (1, 2)),
    }[name]
def _target_preset(name: str | None, *, rel_override: str | None = None
                   ) -> tuple[tuple[TargetSpec, ...], tuple[TargetSnapshotEntry, ...]]:
    if rel_override is not None:
        return (TargetSpec(CHECKOUT_ROOT, rel_override, ManagedFormat.RAW, "s1", D_B, True, D_A,
                           "vol-1:file-1", "vol-1:dir-1"),), ()
    if name is None:
        return (), ()
    rel, fmt, slice_id, present, outside, exe = {
        "claude_md_managed_block": ("CLAUDE.md", ManagedFormat.MARKDOWN, "super-brain-rules", True, False, False),
        "agents_md_managed_block": ("AGENTS.md", ManagedFormat.MARKDOWN, "tool-guidance", True, False, False),
        "claude_settings_guardrail": (".claude/settings.local.json", ManagedFormat.JSON, "permissions.ask",
                                      True, True, False),
        "claude_subagent_json": (".claude/agents.json", ManagedFormat.JSON, "subagents.verifier", True, True, False),
        "new_repo_script_absent": ("scripts/verify_build.py", ManagedFormat.RAW, "script-1", False, False, True),
        "codex_hooks_json": (".codex/hooks.json", ManagedFormat.JSON, "hooks.PreToolUse", True, True, False),
    }[name]
    sdig = D_C if fmt is not ManagedFormat.RAW else None
    bdig, bpid = (D_A, "vol-1:file-1") if present else (None, None)
    return (TargetSpec(CHECKOUT_ROOT, rel, fmt, slice_id, D_B, present, bdig, bpid, "vol-1:dir-1",
                       managed_slice_digest=sdig, outside_guidance_block=outside, executable=exe),), (
        TargetSnapshotEntry(CHECKOUT_ROOT, rel, present, bdig, bpid, "vol-1:dir-1", managed_slice_digest=sdig),)
def _skill_preset(name: str | None) -> tuple[SkillRevisionSpec | None, str | None]:
    if name is None:
        return None, None
    if name == "project_skill_text_only":
        return SkillRevisionSpec(skill_id="skill-text", revision_epoch=1, revision=1, digest=D_A), None
    sid, scripted, clean, scope = {
        "project_skill_with_script": ("skill-script", True, True, ProposalScope.PROJECT),
        "project_skill_text_only_clean": ("skill-clean", False, True, ProposalScope.OWNER),
        "project_skill_text_only_unclean": ("skill-dirty", False, False, ProposalScope.OWNER),
        "owner_skill_with_script_clean": ("skill-own-script", True, True, ProposalScope.OWNER),
        "owner_skill_with_script_unclean": ("skill-own-dirty", True, False, ProposalScope.OWNER),
        "public_skill_clean": ("skill-pub-clean", False, True, ProposalScope.PUBLIC),
        "public_skill_unclean": ("skill-pub-dirty", False, False, ProposalScope.PUBLIC),
    }[name]
    res = (ResourceDigest("SKILL.md", D_A), ResourceDigest("scripts/run.py", D_B)) if scripted else ()
    skill = SkillRevisionSpec(
        sid, 1, 2 if scripted else 1, D_B if scripted else D_A, f"{sid}@1:1:{D_A}", has_script=scripted,
        has_indirect_command_ref=scripted, resource_digests=res, project_content_clean=clean, target_scope=scope)
    return skill, skill.base_head_ref
def _sb(v: Any) -> bool:
    assert type(v) is bool
    return v
_ALLOWED_EXPECTED_KEYS = frozenset((
    "approval_action assurance_level bypassed challenge_issued checkout_mutated error_code error_reason "
    "final_accepted final_status outcome requires_change_proposal requires_regeneration "
    "risk_policy_version server_risk_level skill_head_updated terminal_eligible"
).split())
_EXPECTED_AFFECTED_RESOURCES: dict[str, list[str]] = {
    "c1-static-guidance-block": ["CLAUDE.md#managed_block", "AGENTS.md#managed_block"],
    "c2-static-guardrail": [".claude/settings.local.json#permissions.ask"],
    "c3-dynamic-lesson": ["store:lessons"], "c4-dynamic-tool-guidance": ["store:tool_guidance"],
    "c4-static-guidance-block": ["CLAUDE.md#tool-guidance", "AGENTS.md#tool-guidance"],
    "c5-static-subagent": [".claude/agents.json#managed_subagent"],
    "c6-dynamic-project-text-bypass": ["store:skill_revision_project_text"],
    "c6-dynamic-script-activate": ["store:skill_revision_pending_approval"],
    "c6-dynamic-promote-owner": ["store:skill_owner_promotion"],
    "c6-dynamic-publish-public": ["store:skill_public_publish_candidate"],
    "c7-static-script": ["scripts/verify_build.py"],
    "c8-static-plugin-hook-mcp": [
        ".mcp.json#mcpServers.super-brain", ".codex/hooks.json#hooks.PreToolUse", ".codex/config.toml"],
}
def _make_world(
    policy_cfg: dict[str, Any], snaps: tuple[TargetSnapshotEntry, ...], skill_head: str | None,
    mutation: dict[str, Any] | None = None, *, skill: SkillRevisionSpec | None = None,
) -> WorldSnapshot:
    cfg = {**policy_cfg, **(mutation or {})}
    l2_map: dict[str, str] = dict(cfg.get("layer2_states", {}))
    harnesses = tuple(ConnectedHarnessState(k, "1.0.0", D_A, Layer2State(v)) for k, v in sorted(l2_map.items()))
    repo_flags = RepoFlags(
        automatic_capture=_sb(cfg.get("automatic_capture", True)),
        manual_submission=_sb(cfg.get("manual_submission", True)),
        indexing=_sb(cfg.get("indexing", True)), provider_egress=_sb(cfg.get("provider_egress", True)),
    )
    policy = PolicySnapshot(
        "store-sp6-01", "dan", "repo-1", int(cfg.get("trust_generation", 3)), int(cfg.get("restore_epoch", 1)),
        int(cfg.get("risk_policy_version", RISK_POLICY_VERSION)), repo_flags,
        post_session_review=_sb(cfg.get("post_session_review", True)),
        invalidate_on_any_repo_flag_change=_sb(cfg.get("invalidate_on_any_repo_flag_change", True)),
        connected_harnesses=harnesses)
    mutated_snaps = tuple(replace(
        s, file_digest=D_DRIFT if cfg.get("target_file_digest") == "drift" else s.file_digest,
        file_physical_id=str(cfg.get("target_physical_id", s.file_physical_id)),
        parent_is_link=_sb(cfg.get("parent_is_link", s.parent_is_link)),
        target_is_link=_sb(cfg.get("target_is_link", s.target_is_link)),
        managed_slice_digest=D_DRIFT if cfg.get("managed_slice_digest") == "drift" else s.managed_slice_digest,
    ) for s in snaps)
    base_res = () if skill is None else (
        skill.resource_digests or (ResourceDigest(f"skill:{skill.skill_id}", skill.digest),))
    res_ov = cfg.get("skill_resource_digests")
    live_res = () if res_ov == "empty" else ((ResourceDigest("SKILL.md", D_DRIFT),) if res_ov == "drift" else base_res)
    return WorldSnapshot(
        policy, mutated_snaps, cfg["skill_head_ref"] if "skill_head_ref" in cfg else skill_head, live_res,
        _sb(cfg.get("skill_quarantined_or_revoked", False)))


def _run_fixture_case(raw: dict[str, Any]) -> sp6.ProposalEvaluationDto:
    req_raw = raw["request"]
    specs, snaps = _target_preset(req_raw.get("target_preset"), rel_override=req_raw.get("target_rel_path_override"))
    skill, skill_head = _skill_preset(req_raw.get("skill_preset"))
    ch_ov = DeliveryChannel(req_raw["delivery_channel_override"]) if "delivery_channel_override" in req_raw else None
    request = ProposalRequest(
        owner_id="dan", repo_id="repo-1", signal=SignalKind(req_raw["signal"]),
        component=ComponentId(req_raw["component"]), scope=ProposalScope(req_raw["scope"]),
        reason=req_raw["reason"], evidence=_evidence_preset(req_raw["evidence_preset"]), targets=specs,
        skill=skill, client_risk_hint=req_raw.get("client_risk_hint"), delivery_channel_override=ch_ov,
        from_post_session_review=_sb(req_raw.get("from_post_session_review", False)))
    gen_world = _make_world(raw["generate_policy"], snaps, skill_head, skill=skill)
    app_mut, fin_mut = raw.get("approve_mutation"), raw.get("apply_mutation")
    app_world = _make_world(raw["generate_policy"], snaps, skill_head, app_mut, skill=skill) if app_mut else gen_world
    fin_world = (_make_world(raw["generate_policy"], snaps, skill_head, {**(app_mut or {}), **fin_mut}, skill=skill)
                 if fin_mut else app_world)
    exp = raw["expected"]
    assert {"final_accepted", "outcome"} <= set(exp) <= _ALLOWED_EXPECTED_KEYS, raw["case_id"]
    dto = sp6.evaluate_proposal_to_dto(
        request, gen_world, case_id=raw["case_id"], title=raw["title"],
        expected_passed=_sb(exp["final_accepted"]), end_phase=LifecyclePhase(raw["end_phase"]),
        approve_world=app_world, apply_world=fin_world, approval_channel=ApprovalChannel(raw["approval_channel"]),
        signer_id=raw["signer_id"], now=BASE_TIME, approve_at=BASE_TIME + timedelta(minutes=1),
        open_decision_ids=tuple(raw.get("open_decision_ids", ())))
    last = dto.stages[-1]
    assert dto.matched_oracle and dto.outcome == exp["outcome"], (raw["case_id"], dto)
    approve_st = next((s for s in dto.stages if s.phase == "approve"), None)
    assurance = approve_st.assurance_level if approve_st is not None else last.assurance_level
    assert all((k not in exp or actual == exp[k]) for k, actual in {
        "server_risk_level": last.risk_level, "approval_action": last.approval_action,
        "terminal_eligible": last.terminal_eligible, "assurance_level": assurance, "final_status": last.proposal_status,
        "checkout_mutated": last.checkout_mutated, "requires_regeneration": last.requires_regeneration,
        "skill_head_updated": last.skill_head_updated, "bypassed": last.bypassed,
        "challenge_issued": last.challenge_issued, "risk_policy_version": last.risk_policy_version,
        "error_code": last.error_code, "error_reason": last.error_reason}.items()), raw["case_id"]
    phase_world = fin_world if last.phase == "apply" else (app_world if last.phase == "approve" else gen_world)
    assert last.risk_policy_version == phase_world.policy.risk_policy_version and (
        "requires_change_proposal" not in exp or dto.requires_change_proposal is exp["requires_change_proposal"])
    return dto

def _ssh_pub() -> str:
    raw = Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", len(raw)) + raw
    return "ssh-ed25519 " + base64.b64encode(blob).decode("ascii") + " sp6-oracle@dev"

def test_spec_pin_doc_alignment_and_canonical_matrix_dto() -> None:
    """Lens #11: domain, application DTOs, design doc, and JSON fixtures agree on pins, matrix, and twins."""
    assert IMPROVEMENT_INIT.read_bytes() == b'"""SP6 improvement domain package (spec \xc2\xa7\xc2\xa78.7, 11)."""\n'
    doc_text = DESIGN_DOC.read_text(encoding="utf-8")
    assert all(r in doc_text for r in (SPEC_PATH, SPEC_SHA256, BASE_COMMIT))
    matrix_dto = sp6.build_eligibility_matrix_report()
    assert matrix_dto.to_json().encode("utf-8") == canonical_json(matrix_dto.to_dict())
    assert {r.component for r in matrix_dto.matrix} == {f"c{i}" for i in range(1, 9)}
    fx_mat = json.loads((FIXTURE_DIR / "eligibility_matrix.json").read_text(encoding="utf-8"))
    assert (fx_mat["spec_path"], fx_mat["spec_sha256"], fx_mat["base_commit"]) == (SPEC_PATH, SPEC_SHA256, BASE_COMMIT)
    assert [r["row_id"] for r in fx_mat["matrix_rows"]] == [r.row_id for r in matrix_dto.matrix]
    attrs = ("component", "component_name", "channel", "trigger_signals", "requires_change_proposal",
             "bypass_reason", "default_risk_level", "risk_policy_version", "approval_action",
             "open_decision_ids", "q25_constraint", "required_evidence")
    for raw_row, dto_row in zip(fx_mat["matrix_rows"], matrix_dto.matrix, strict=True):
        assert "public_bundle:manifest" not in raw_row["affected_resources"]
        assert raw_row["affected_resources"] == _EXPECTED_AFFECTED_RESOURCES[raw_row["row_id"]]
        for attr in attrs:
            exp_val = getattr(dto_row, attr)
            assert raw_row[attr] == (list(exp_val) if isinstance(exp_val, tuple) else exp_val), raw_row["row_id"]
        raw_sc = {ProposalScope(s) for s in raw_row["scope"].split("|")}
        if raw_row["row_id"] == "c6-dynamic-project-text-bypass":
            assert raw_sc == {ProposalScope.PROJECT}
        elif dto_row.component == "c6":
            assert raw_sc == set().union(*(C6_SIGNAL_SCOPES[SignalKind(s)] for s in raw_row["trigger_signals"]))
        else:
            assert raw_sc == set(ELIGIBILITY_MATRIX_SPECS[(ComponentId(dto_row.component),
                                                            DeliveryChannel(dto_row.channel))][1])
        if dto_row.requires_change_proposal:
            assert dto_row.approval_action is not None and dto_row.default_risk_level is not None
            act, risk = ApprovalAction(dto_row.approval_action), RiskLevel(dto_row.default_risk_level)
            ch_t = sorted(c.value for c in required_channels(act, risk, terminal_eligible=True))
            ch_f = sorted(c.value for c in required_channels(act, risk, terminal_eligible=False))
            assert sorted(raw_row["expected_channels"]) == ch_t and (
                raw_row["terminal_requires_layer2_verified"] is ("terminal" in ch_t and "terminal" not in ch_f))
        else:
            assert raw_row["expected_channels"] == [] and raw_row["terminal_requires_layer2_verified"] is False
    fx_ids = [fd["decision_id"] for fd in fx_mat["open_decisions"]]
    assert len(fx_ids) == len(set(fx_ids)) and set(fx_ids) == {d.decision_id for d in OPEN_POLICY_DECISIONS}
    assert {fd["decision_id"]: fd["deadline"] for fd in fx_mat["open_decisions"]} == {
        d.decision_id: d.deadline for d in OPEN_POLICY_DECISIONS}
    doc_decs = re.findall(r"^\|\s*`(DEC-SP6-P\d+)`\s*\|\s*[^|]+\|\s*([^|]+?)\s*\|", doc_text, flags=re.MULTILINE)
    assert [i for i, _ in doc_decs] == [d.decision_id for d in OPEN_POLICY_DECISIONS] and (
        {i: dl for i, dl in doc_decs} == {d.decision_id: d.deadline for d in OPEN_POLICY_DECISIONS})
    matrix_signals_by_key: dict[tuple[ComponentId, DeliveryChannel], set[SignalKind]] = {}
    for row in COMPONENT_ELIGIBILITY_MATRIX:
        matrix_signals_by_key.setdefault((row.component, row.channel), set()).update(row.trigger_signals)
    assert set(matrix_signals_by_key) == set(ELIGIBILITY_MATRIX_SPECS) and all(
        set(sigs) == matrix_signals_by_key[k] for k, (sigs, _) in ELIGIBILITY_MATRIX_SPECS.items())
    assert set(C6_SIGNAL_SCOPES) == set(ELIGIBILITY_MATRIX_SPECS[(ComponentId.C6, DeliveryChannel.DYNAMIC)][0])


def test_all_fixture_cases_and_positive_twins_with_canonical_report() -> None:
    """Verify every synthetic valid, evidence, drift, and Q25 case + positive twins & canonical JSON report."""
    all_raw: list[dict[str, Any]] = []
    for fname, exp_n in (("valid_and_evidence_cases.json", 36), ("drift_and_q25_cases.json", 25)):
        payload = json.loads((FIXTURE_DIR / fname).read_text(encoding="utf-8"))
        assert (payload["spec_path"], payload["spec_sha256"], payload["base_commit"]) == (
            SPEC_PATH, SPEC_SHA256, BASE_COMMIT) and len(payload["cases"]) == exp_n
        all_raw.extend(payload["cases"])
    assert len({c["case_id"] for c in all_raw}) == len(all_raw) == 61
    by_id, valid_dec_ids = {c["case_id"]: c for c in all_raw}, {d.decision_id for d in OPEN_POLICY_DECISIONS}
    no_dec = {"neg_c6_checkout_scope_rejected", "neg_c6_skill_scope_mismatch", "neg_c1_static_owner_scope_rejected",
              "neg_c2_wrong_signal_for_component_rejected", "neg_c1_dynamic_override_rejected",
              "neg_c6_static_override_q25_rejected", "neg_target_drift_target_symlink"} | {
        k for k in by_id if k.startswith("neg_q25_")}
    p2_only = {"pos_user_confirmed_preference_c1", "neg_user_confirmed_technical_c2_rejected"}
    p5_only = {"neg_c2_high_risk_terminal_rejected", "neg_layer2_degraded_terminal_rejected",
               "pos_layer2_degraded_ssh_key_still_accepted"}
    p6_ids = {k for k in by_id if "project_bypass" in k or k == "pos_c6_project_text_only_bypasses_proposal"}
    p4_ids = {k for k in by_id if "target_drift_" in k and k != "neg_target_drift_target_symlink"}
    p3_ids = ({"pos_c6_publish_public_clean_high_risk", "neg_c6_publish_public_unclean",
               "pos_stable_policy_and_target_approve_apply", "neg_apply_phase_trust_generation_drift"}
              | {k for k in by_id if "policy_drift_" in k or "non_strict_flag_drift_" in k})
    seen_decs: set[str] = set()
    for c in all_raw:
        cid, c_decs = c["case_id"], tuple(c.get("open_decision_ids", ()))
        exp_decs = (
            () if cid in no_dec else ("DEC-SP6-P02",) if cid in p2_only else ("DEC-SP6-P03",) if cid in p3_ids
            else ("DEC-SP6-P04",) if cid in p4_ids else ("DEC-SP6-P05",) if cid in p5_only
            else ("DEC-SP6-P06",) if cid in p6_ids
            else ("DEC-SP6-P01", "DEC-SP6-P02") if cid == "pos_c4_low_risk_generate_only_checkout_unchanged"
            else ("DEC-SP6-P01", "DEC-SP6-P05") if cid in {
                "pos_c1_low_risk_terminal_l2_verified", "pos_c6_promote_owner_text_only_low_risk"}
            else ("DEC-SP6-P01",))
        assert c_decs == exp_decs and set(c_decs) <= valid_dec_ids and c["twin_of"] in by_id and cid != c["twin_of"]
        tw = by_id[c["twin_of"]]
        if not _sb(c["expected"]["final_accepted"]):
            assert _sb(tw["expected"]["final_accepted"]) and c["expected"].get("error_code") is not None
            assert c["expected"] != tw["expected"] and (
                c["request"]["component"] == tw["request"]["component"] or (
                    cid == "neg_user_confirmed_technical_c2_rejected"
                    and c["twin_of"] == "pos_user_confirmed_preference_c1"))
        assert not cid.startswith("pos_") or c_decs
        seen_decs.update(c_decs)
    assert seen_decs == valid_dec_ids and sum(1 for c in all_raw if c.get("open_decision_ids")) == 51
    dtos = tuple(_run_fixture_case(c) for c in all_raw)
    assert all(dto.open_decision_ids == tuple(c.get("open_decision_ids", ()))
               for dto, c in zip(dtos, all_raw, strict=True))
    report = sp6.build_proposal_oracle_report(dtos)
    assert report.total_cases == 61 and report.matched_cases == 61 and report.mismatched_cases == 0
    assert report.to_canonical_bytes() == canonical_json(report.to_dict())

def test_real_checkout_zero_mutation_q25_and_review_apply_parity(trusted_tmp: Path) -> None:
    """Lens #9/#10: verify real checkout tree unchanged on generate/Q25/drift and parity with ReviewApplyService."""
    os_ = os_adapters(clock=FakeClock(BASE_TIME))
    data_root, checkout, home = trusted_tmp / "data", trusted_tmp / "checkout", trusted_tmp / "home"
    for d in (checkout, home):
        d.mkdir()
        os_.permissions.secure_directory(d)
    target = checkout / "CLAUDE.md"
    target.write_bytes(b"# Existing\n")
    before_tree, phys = digest_tree(checkout), os_.physical
    assert phys is not None
    p_id, t_id = phys.stat_physical_identity(checkout), phys.stat_physical_identity(target)
    assert p_id is not None and t_id is not None
    t_dig = digest_bytes(b"# Existing\n")
    r_dig = digest_bytes(b"# Existing\n<!-- ensemble-brain:begin:s1 -->\nRule\n<!-- ensemble-brain:end:s1 -->\n")
    root, pid, tid = str(checkout), p_id.token(), t_id.token()
    spec = TargetSpec(
        target_root=root, rel_path="CLAUDE.md", managed_format=ManagedFormat.MARKDOWN, slice_id="s1",
        replacement_digest=r_dig, base_present=True, base_digest=t_dig, base_physical_id=tid,
        parent_physical_id=pid, managed_slice_digest=D_C)
    snap = TargetSnapshotEntry(
        target_root=root, normalized_rel_path="CLAUDE.md", present=True, file_digest=t_dig,
        file_physical_id=tid, parent_physical_id=pid, managed_slice_digest=D_C)
    world = WorldSnapshot(
        policy=PolicySnapshot(
            store_id="store-real-1", owner_id="dan", repo_id="repo-1", trust_generation=1, restore_epoch=0,
            risk_policy_version=RISK_POLICY_VERSION, repo_flags=RepoFlags(),
            connected_harnesses=(ConnectedHarnessState("claude-code", "2.1.325", D_A, Layer2State.VERIFIED),)),
        targets=(snap,), data_root=str(data_root), home_dir=str(home))
    req = ProposalRequest(
        owner_id="dan", repo_id="repo-1", signal=SignalKind.REPEATED_USER_CORRECTIONS, component=ComponentId.C1,
        scope=ProposalScope.CHECKOUT, reason="Add managed guidance block", evidence=(_ev(1), _ev(2)),
        targets=(spec,), client_risk_hint="low")
    dec, rec, gen_phase = evaluate_proposal_generation(req, world, now=BASE_TIME)
    assert dec.outcome is EligibilityOutcome.GENERATE_PROPOSAL and rec is not None and gen_phase.accepted
    assert not gen_phase.checkout_mutated and digest_tree(checkout) == before_tree
    def _app_term(delta: timedelta, seen: set[str]) -> tuple[pg.GeneratedProposalRecord | None, pg.PhaseOutcome]:
        return approve_proposal(rec, world, approval=rec.challenge_preview, channel=ApprovalChannel.TERMINAL,
                                signer_id=None, now=BASE_TIME + delta, consumed_nonces=seen)

    consumed: set[str] = set()
    approved, app_phase = _app_term(timedelta(seconds=30), consumed)
    assert approved is not None and app_phase.accepted and digest_tree(checkout) == before_tree
    assert not pg.compute_terminal_eligibility(replace(world.policy, connected_harnesses=()))[0]
    rep = _app_term(timedelta(seconds=35), consumed)[1]
    assert not rep.accepted and rep.error_reason == "approval_nonce_replayed"
    exp = _app_term(timedelta(minutes=11), set())[1]
    assert not exp.accepted and exp.error_code is ErrorCode.UNAUTHENTICATED
    for bad_rel in (".claude/skills/s/SKILL.md", ".CLAUDE\\Skills\\s.md", ".codex/skills/x.md", ".agents/skills/x.md",
                    ".gemini/skills/x.md", ".gemini/antigravity/skills/x.md", ".gemini/config/skills/x.md",
                    ".git/hooks/pre-commit", "a/../.codex/skills/x.md", "\\\\server\\share\\x.md",
                    "CLAUDE.md:stream", "COM1"):
        b_dec, b_rec, b_ph = evaluate_proposal_generation(
            replace(req, targets=(replace(spec, rel_path=bad_rel),)), world, now=BASE_TIME)
        assert b_dec.outcome is EligibilityOutcome.REJECT_Q25_FORBIDDEN and b_rec is None and (
            not b_ph.challenge_issued and digest_tree(checkout) == before_tree)
    rt = open_kernel_job_runtime(data_root, os_, role="sp6-d-parity")
    try:
        rt.policy.enroll_first_signer(SignerEnrollment("dan", ApprovalChannel.SSH_KEY, _ssh_pub()))
        svc = ReviewApplyService(StoreProposalAdapter(rt.store, os_), PolicyApplyAuthority(rt.policy), os_,
                                 data_root=data_root, home_dir=home)
        with pytest.raises(BrainError) as q25_exc:
            svc.create_proposal(
                owner_id="dan", kind="improvement", reason="bad q25", resources=(RiskResource("c1"),),
                targets=(TargetWriteInput(checkout, ".agents/skills/a/SKILL.md", b"x", ManagedFormat.RAW, "s"),))
        assert q25_exc.value.code is ErrorCode.UNSAFE_PATH
        prop = svc.create_proposal(
            owner_id="dan", kind="improvement", reason="c2 guardrail", resources=(RiskResource("c2"),),
            client_risk_hint="low", targets=(TargetWriteInput(
                checkout, "CLAUDE.md", b"# X\n", ManagedFormat.MARKDOWN, "s1", D_C),))
        assert prop.risk_level is RiskLevel.HIGH and digest_tree(checkout) == before_tree
    finally:
        rt.close()
def test_guard_mutations_and_limit_boundary_fail_closed() -> None:
    """Lens #7/#10: verify limit+1 (>1024 targets), tampered apply approval, and scope binding fail closed."""
    specs, snaps = _target_preset("claude_md_managed_block")
    world = _make_world({"layer2_states": {"claude-code": "verified"}}, snaps, None)
    many = tuple(replace(specs[0], rel_path=f"dir/f{i}.md", slice_id=f"s{i}") for i in range(1025))
    over_req = ProposalRequest("dan", "repo-1", SignalKind.REPEATED_USER_CORRECTIONS, ComponentId.C1,
                               ProposalScope.CHECKOUT, "limit+1", evidence=(_ev(1), _ev(2)), targets=many)
    dec, rec, phase = evaluate_proposal_generation(over_req, world, now=BASE_TIME)
    assert dec.outcome is EligibilityOutcome.REJECT_Q25_FORBIDDEN and rec is None and (
        phase.error_code is ErrorCode.INVALID_INPUT and phase.error_reason == "target_limit_exceeded")
    _, rec_ok, _ = evaluate_proposal_generation(replace(over_req, reason="apply", targets=specs), world, now=BASE_TIME)
    assert rec_ok is not None
    approved, ok_app = approve_proposal(
        rec_ok, world, approval=rec_ok.challenge_preview, channel=ApprovalChannel.SSH_KEY,
        signer_id="s1", now=BASE_TIME, consumed_nonces=set())
    assert approved is not None and ok_app.accepted and approved.change_proposal is not None
    static_cp, apply_msg = approved.change_proposal, build_apply_challenge(approved, nonce="n1", now=BASE_TIME)
    app_kw: dict[str, Any] = {"now": BASE_TIME, "consumed_nonces": set(),
                             "apply_channel": ApprovalChannel.SSH_KEY, "apply_signer_id": "s1"}
    assert not apply_proposal(approved, world, grant_active=False, apply_approval=apply_msg, **app_kw)[1].accepted
    swapped = replace(world, targets=(replace(snaps[0], file_physical_id="vol-1:file-swapped"),))
    assert apply_proposal(approved, swapped, apply_approval=apply_msg, **app_kw)[1].error_reason == (
        "target_drift:physical_identity_changed")
    with pytest.raises(BrainError):
        replace(apply_msg, recovery_scope=RecoveryScope.NONE)
    bad_msgs = (replace(apply_msg, store_id="store-other"), replace(apply_msg, owner_id="other"),
                replace(apply_msg, trust_generation=99), replace(apply_msg, risk_level=RiskLevel.HIGH),
                replace(apply_msg, subject_id="other-prop"), replace(apply_msg, subject_revision=9),
                replace(apply_msg, action=ApprovalAction.ROLLBACK, recovery_scope=RecoveryScope.ROLLBACK),
                replace(apply_msg, risk_policy_version=2), replace(apply_msg, target_files=()),
                replace(apply_msg, resource_digests=(ResourceDigest("tampered", D_DRIFT),)))
    assert all(apply_proposal(approved, world, apply_approval=m, **app_kw)[1].error_reason == "apply_approval_mismatch"
               for m in bad_msgs)
    assert apply_proposal(approved, world, apply_approval=apply_msg, now=BASE_TIME + timedelta(minutes=11),
                          consumed_nonces=set(), apply_channel=ApprovalChannel.SSH_KEY,
                          apply_signer_id="s1")[1].error_reason == "approval_expired"
    applied, ok_app2 = apply_proposal(approved, world, apply_approval=apply_msg, **app_kw)
    assert applied is not None and ok_app2.accepted and ok_app2.checkout_mutated and (
        apply_proposal(approved, world, apply_approval=apply_msg,
                       **app_kw)[1].error_reason == "approval_nonce_replayed")
    with pytest.raises(BrainError):
        SkillRevisionSpec(skill_id="s", revision_epoch=1, revision=1, digest=D_A,
                          resource_digests=(ResourceDigest(RESERVED_SKILL_SCOPE_DIGEST_NAME, D_B),))
    p_skill, p_head = _skill_preset("project_skill_with_script")
    assert p_skill is not None
    c6_w = _make_world({"layer2_states": {"claude-code": "verified"}}, (), p_head, skill=p_skill)
    p_req = ProposalRequest("dan", "repo-1", SignalKind.REPEATED_SUCCESSFUL_STRATEGY, ComponentId.C6,
                            ProposalScope.PROJECT, "s",
                            evidence=_evidence_preset("two_independent_tool_observed_strategy"), skill=p_skill)
    o_req = replace(p_req, scope=ProposalScope.OWNER, skill=replace(p_skill, target_scope=ProposalScope.OWNER))
    _, p_rec, _ = evaluate_proposal_generation(p_req, c6_w, now=BASE_TIME, proposal_id="prop-c6-same")
    _, o_rec, _ = evaluate_proposal_generation(o_req, c6_w, now=BASE_TIME, proposal_id="prop-c6-same")
    assert p_rec is not None and o_rec is not None
    bad_c6 = detect_policy_and_target_drift(p_rec, replace(c6_w, skill_head_ref=None))
    assert bad_c6[1] == "target_drift:skill_head_changed"
    sk_new = replace(p_skill, base_head_ref=None)
    w_new = _make_world({"layer2_states": {"claude-code": "verified"}}, (), None, skill=sk_new)
    r_new = evaluate_proposal_generation(replace(p_req, skill=sk_new), w_new, now=BASE_TIME)[1]
    assert r_new is not None and detect_policy_and_target_drift(r_new, w_new) == (None, None, False)
    assert any(d.name == RESERVED_SKILL_SCOPE_DIGEST_NAME for d in p_rec.resource_digests)
    assert p_rec.challenge_preview.canonical_bytes() != o_rec.challenge_preview.canonical_bytes()
    sk_kw: dict[str, Any] = {"channel": ApprovalChannel.SSH_SK, "signer_id": "sk1",
                             "now": BASE_TIME, "consumed_nonces": set()}
    assert approve_proposal(o_rec, c6_w, approval=p_rec.challenge_preview, **sk_kw)[1].error_reason == (
        "approval_message_subject_mismatch")
    c6_app, ok_c6 = approve_proposal(p_rec, c6_w, approval=p_rec.challenge_preview, **sk_kw)
    assert c6_app is not None and ok_c6.accepted
    c6_ak: dict[str, Any] = {"now": BASE_TIME, "consumed_nonces": set(),
                             "apply_channel": ApprovalChannel.SSH_SK, "apply_signer_id": "sk1"}
    for p2_bad in (c6_app.challenge_preview, replace(c6_app.challenge_preview, nonce="fresh-p2-replay")):
        assert apply_proposal(c6_app, c6_w, apply_approval=p2_bad, **c6_ak)[1].error_reason == "apply_approval_mismatch"
    c6_msg = build_apply_challenge(c6_app, nonce="c6-apply-1", now=BASE_TIME)
    with pytest.raises(BrainError):
        replace(c6_msg, recovery_scope=RecoveryScope.CONTINUE)
    for bad_c6 in (replace(c6_msg, store_id="other"), replace(c6_msg, owner_id="other"),
                   replace(c6_msg, trust_generation=9), replace(c6_msg, action=ApprovalAction.SKILL_PROMOTE),
                   replace(c6_msg, resource_digests=()), replace(c6_msg, target_files=static_cp.to_target_files())):
        assert apply_proposal(c6_app, c6_w, apply_approval=bad_c6, **c6_ak)[1].error_reason == "apply_approval_mismatch"
    c6_done, c6_fin = apply_proposal(c6_app, c6_w, apply_approval=c6_msg, **c6_ak)
    assert c6_done is not None and c6_fin.accepted and c6_fin.skill_head_updated and not c6_fin.checkout_mutated
