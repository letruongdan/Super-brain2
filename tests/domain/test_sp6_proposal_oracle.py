"""SP6 Stream D oracle tests: signal eligibility, Q25 pre-approval, drift, and phase separation."""

from __future__ import annotations

import base64
import json
import os
import struct
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from superbrain.adapters.os import os_adapters
from superbrain.application.review_apply import ReviewApplyService, TargetWriteInput
from superbrain.application.sp6_proposals import (
    ProposalEvaluationDto,
    build_eligibility_matrix_report,
    build_proposal_oracle_report,
    evaluate_proposal_to_dto,
)
from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalChannel,
    Layer2State,
    RiskLevel,
    RiskResource,
    SignerEnrollment,
)
from superbrain.core._kernel_base import ResourceDigest
from superbrain.core._kernel_workspace import RepoFlags
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import ManagedFormat
from superbrain.domain.improvement.proposal_gen import (
    BASE_COMMIT,
    OPEN_POLICY_DECISIONS,
    SPEC_PATH,
    SPEC_SHA256,
    ClaimType,
    ComponentId,
    ConnectedHarnessState,
    DeliveryChannel,
    EligibilityOutcome,
    EvidenceChannel,
    EvidenceItem,
    EvidenceStatus,
    LifecyclePhase,
    PolicySnapshot,
    ProposalRequest,
    ProposalScope,
    SignalKind,
    SkillRevisionSpec,
    TargetSnapshotEntry,
    TargetSpec,
    WorldSnapshot,
    apply_proposal,
    approve_proposal,
    build_apply_challenge,
    evaluate_proposal_generation,
)
from superbrain.storage.proposals import PolicyApplyAuthority, StoreProposalAdapter
from tests.support.clock import FakeClock
from tests.support.fs import digest_tree
from tests.support.inc2_fixture import open_kernel_job_runtime

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "sp6" / "proposal_gen"
DESIGN_DOC = REPO_ROOT / "docs" / "design" / "sp6-change-proposal-oracle.md"
IMPROVEMENT_INIT = REPO_ROOT / "src" / "superbrain" / "domain" / "improvement" / "__init__.py"
D_A = "sha256:" + "a" * 64
D_B = "sha256:" + "b" * 64
D_C = "sha256:" + "c" * 64
D_DRIFT = "sha256:" + "f" * 64
CHECKOUT_ROOT = str(Path(os.path.abspath(os.sep)) / "repos" / "demo")
BASE_TIME = datetime(2026, 12, 6, 4, 0, tzinfo=UTC)


def _ev(
    idx: int,
    *,
    channel: EvidenceChannel = EvidenceChannel.CAPTURE_ADAPTER,
    claim_type: ClaimType = ClaimType.TECHNICAL,
    source_verification: str = "verified_host",
    status: EvidenceStatus = EvidenceStatus.ACTIVE,
    repo_id: str = "repo-1",
    task_id: str | None = None,
    session_ref: str | None = None,
    proof_digest: str | None = None,
    client_claimed_source: str | None = None,
    failed_before: bool = True,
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


def _evidence_preset(name: str) -> tuple[EvidenceItem, ...]:
    table: dict[str, tuple[EvidenceItem, ...]] = {
        "empty": (),
        "two_independent_tool_observed": (_ev(1), _ev(2)),
        "two_independent_tool_observed_strategy": (_ev(1, failed_before=False), _ev(2, failed_before=False)),
        "agent_reported_repeated_5x": tuple(
            _ev(i, channel=EvidenceChannel.SUBMIT_EPISODE, source_verification="none") for i in range(1, 6)
        ),
        "agent_reported_repeated_5x_spoofed": tuple(
            _ev(
                i, channel=EvidenceChannel.SUBMIT_EPISODE, source_verification="none",
                client_claimed_source="tool_observed",
            )
            for i in range(1, 6)
        ),
        "unverified_capture": (_ev(1, source_verification="unverified"), _ev(2, source_verification="unverified")),
        "duplicate_same_task_session_proof": (
            _ev(1, task_id="task-dup", session_ref="sess-dup", proof_digest=D_A),
            _ev(2, task_id="task-dup", session_ref="sess-dup", proof_digest=D_A),
        ),
        "quarantined_evidence": (_ev(1, status=EvidenceStatus.QUARANTINED), _ev(2)),
        "cross_repo_evidence": (_ev(1, repo_id="repo-other"), _ev(2)),
        "two_user_confirmed_preference": tuple(
            _ev(
                i, channel=EvidenceChannel.OPERATOR_LESSON_CONFIRM,
                claim_type=ClaimType.PREFERENCE, source_verification="receipt_verified",
            )
            for i in (1, 2)
        ),
        "two_user_confirmed_technical": tuple(
            _ev(
                i, channel=EvidenceChannel.OPERATOR_LESSON_CONFIRM,
                claim_type=ClaimType.TECHNICAL, source_verification="receipt_verified",
            )
            for i in (1, 2)
        ),
    }
    return table[name]


def _target_preset(
    name: str | None, *, rel_override: str | None = None
) -> tuple[tuple[TargetSpec, ...], tuple[TargetSnapshotEntry, ...]]:
    presets: dict[str, tuple[str, ManagedFormat, str, bool, bool, bool]] = {
        "claude_md_managed_block": ("CLAUDE.md", ManagedFormat.MARKDOWN, "super-brain-rules", True, False, False),
        "agents_md_managed_block": ("AGENTS.md", ManagedFormat.MARKDOWN, "tool-guidance", True, False, False),
        "claude_settings_guardrail": (
            ".claude/settings.local.json", ManagedFormat.JSON, "permissions.ask", True, True, False,
        ),
        "claude_subagent_json": (".claude/agents.json", ManagedFormat.JSON, "subagents.verifier", True, True, False),
        "new_repo_script_absent": ("scripts/verify_build.py", ManagedFormat.RAW, "script-1", False, False, True),
        "codex_hooks_json": (".codex/hooks.json", ManagedFormat.JSON, "hooks.PreToolUse", True, True, False),
    }
    if rel_override is not None:
        spec = TargetSpec(
            target_root=CHECKOUT_ROOT, rel_path=rel_override, managed_format=ManagedFormat.RAW, slice_id="s1",
            replacement_digest=D_B, base_present=True, base_digest=D_A, base_physical_id="vol-1:file-1",
            parent_physical_id="vol-1:dir-1",
        )
        return (spec,), ()
    if name is None:
        return (), ()
    rel, fmt, slice_id, present, outside, exe = presets[name]
    slice_dig = D_C if fmt is not ManagedFormat.RAW else None
    spec = TargetSpec(
        target_root=CHECKOUT_ROOT, rel_path=rel, managed_format=fmt, slice_id=slice_id,
        replacement_digest=D_B, base_present=present, base_digest=D_A if present else None,
        base_physical_id="vol-1:file-1" if present else None, parent_physical_id="vol-1:dir-1",
        managed_slice_digest=slice_dig, outside_guidance_block=outside, executable=exe,
    )
    snap = TargetSnapshotEntry(
        target_root=CHECKOUT_ROOT, normalized_rel_path=rel, present=present,
        file_digest=D_A if present else None, file_physical_id="vol-1:file-1" if present else None,
        parent_physical_id="vol-1:dir-1", managed_slice_digest=slice_dig,
    )
    return (spec,), (snap,)


def _skill_preset(name: str | None) -> tuple[SkillRevisionSpec | None, str | None]:
    if name is None:
        return None, None
    if name == "project_skill_with_script":
        skill = SkillRevisionSpec(
            skill_id="skill-script", revision_epoch=1, revision=2, digest=D_B,
            base_head_ref=f"skill-script@1:1:{D_A}", has_script=True, has_indirect_command_ref=True,
            resource_digests=(ResourceDigest("SKILL.md", D_A), ResourceDigest("scripts/run.py", D_B)),
            target_scope=ProposalScope.PROJECT,
        )
        return skill, skill.base_head_ref
    if name == "project_skill_text_only":
        return SkillRevisionSpec(skill_id="skill-text", revision_epoch=1, revision=1, digest=D_A), None
    clean = name == "project_skill_text_only_clean"
    sid = "skill-clean" if clean else "skill-dirty"
    skill = SkillRevisionSpec(
        skill_id=sid, revision_epoch=1, revision=1, digest=D_A, base_head_ref=f"{sid}@1:1:{D_A}",
        project_content_clean=clean, target_scope=ProposalScope.OWNER,
    )
    return skill, skill.base_head_ref


def _make_world(
    policy_cfg: dict[str, Any], snaps: tuple[TargetSnapshotEntry, ...],
    skill_head: str | None, mutation: dict[str, Any] | None = None,
) -> WorldSnapshot:
    mut = mutation or {}
    l2_map: dict[str, str] = dict(mut.get("layer2_states", policy_cfg.get("layer2_states", {})))
    harnesses = tuple(
        ConnectedHarnessState(hid, "1.0.0", D_A, Layer2State(state)) for hid, state in sorted(l2_map.items())
    )
    repo_flags = RepoFlags(
        automatic_capture=bool(mut.get("automatic_capture", True)),
        manual_submission=bool(mut.get("manual_submission", True)),
        indexing=bool(mut.get("indexing", True)),
        provider_egress=bool(mut.get("provider_egress", True)),
    )
    policy = PolicySnapshot(
        store_id="store-sp6-01", owner_id="dan", repo_id="repo-1",
        trust_generation=int(mut.get("trust_generation", 3)), restore_epoch=int(mut.get("restore_epoch", 1)),
        risk_policy_version=int(mut.get("risk_policy_version", RISK_POLICY_VERSION)),
        repo_flags=repo_flags, post_session_review=bool(mut.get("post_session_review", True)),
        connected_harnesses=harnesses,
    )
    mutated_snaps = tuple(
        replace(
            s,
            file_digest=D_DRIFT if mut.get("target_file_digest") == "drift" else s.file_digest,
            file_physical_id=str(mut.get("target_physical_id", s.file_physical_id)),
            parent_is_link=bool(mut.get("parent_is_link", s.parent_is_link)),
            managed_slice_digest=D_DRIFT if mut.get("managed_slice_digest") == "drift" else s.managed_slice_digest,
        )
        for s in snaps
    )
    return WorldSnapshot(
        policy=policy, targets=mutated_snaps,
        skill_head_ref=str(mut["skill_head_ref"]) if "skill_head_ref" in mut else skill_head,
        skill_quarantined_or_revoked=bool(mut.get("skill_quarantined_or_revoked", False)),
    )


def _run_fixture_case(raw: dict[str, Any]) -> ProposalEvaluationDto:
    req_raw = raw["request"]
    specs, snaps = _target_preset(req_raw.get("target_preset"), rel_override=req_raw.get("target_rel_path_override"))
    skill, skill_head = _skill_preset(req_raw.get("skill_preset"))
    delivery_ov = (
        DeliveryChannel(req_raw["delivery_channel_override"]) if "delivery_channel_override" in req_raw else None
    )
    request = ProposalRequest(
        owner_id="dan", repo_id="repo-1", signal=SignalKind(req_raw["signal"]),
        component=ComponentId(req_raw["component"]), scope=ProposalScope(req_raw["scope"]),
        reason=req_raw["reason"], evidence=_evidence_preset(req_raw["evidence_preset"]),
        targets=specs, skill=skill, client_risk_hint=req_raw.get("client_risk_hint"),
        delivery_channel_override=delivery_ov,
    )
    gen_world = _make_world(raw["generate_policy"], snaps, skill_head)
    app_world = (
        _make_world(raw["generate_policy"], snaps, skill_head, raw["approve_mutation"])
        if raw.get("approve_mutation")
        else gen_world
    )
    fin_world = (
        _make_world(raw["generate_policy"], snaps, skill_head, raw["apply_mutation"])
        if raw.get("apply_mutation")
        else app_world
    )
    dto = evaluate_proposal_to_dto(
        request, gen_world, case_id=raw["case_id"], title=raw["title"],
        expected_passed=bool(raw["expected"]["final_accepted"]),
        end_phase=LifecyclePhase(raw["end_phase"]), approve_world=app_world, apply_world=fin_world,
        approval_channel=ApprovalChannel(raw["approval_channel"]), signer_id=raw["signer_id"],
        now=BASE_TIME, approve_at=BASE_TIME + timedelta(minutes=1),
        open_decision_ids=tuple(raw.get("open_decision_ids", ())),
    )
    exp, last = raw["expected"], dto.stages[-1]
    assert dto.matched_oracle and dto.outcome == exp["outcome"], (raw["case_id"], dto)
    approve_stage = next((s for s in dto.stages if s.phase == "approve"), None)
    actual_assurance = approve_stage.assurance_level if approve_stage is not None else last.assurance_level
    checks = {
        "server_risk_level": last.risk_level, "approval_action": last.approval_action,
        "terminal_eligible": last.terminal_eligible, "assurance_level": actual_assurance,
        "final_status": last.proposal_status, "checkout_mutated": last.checkout_mutated,
        "requires_regeneration": last.requires_regeneration, "skill_head_updated": last.skill_head_updated,
        "bypassed": last.bypassed, "challenge_issued": last.challenge_issued,
        "error_code": last.error_code, "error_reason": last.error_reason,
    }
    for key, actual in checks.items():
        if key in exp:
            assert actual == exp[key], (raw["case_id"], key, actual, exp[key])
    if "requires_change_proposal" in exp:
        assert dto.requires_change_proposal is exp["requires_change_proposal"], raw["case_id"]
    return dto


def _ssh_pub() -> str:
    raw = Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", len(raw)) + raw
    return "ssh-ed25519 " + base64.b64encode(blob).decode("ascii") + " sp6-oracle@dev"


def test_spec_pin_doc_alignment_and_canonical_matrix_dto() -> None:
    """Lens #11: domain, application DTOs, design doc, and JSON fixtures agree on pins, matrix, and twins."""
    assert IMPROVEMENT_INIT.read_bytes() == b'"""SP6 improvement domain package (spec \xc2\xa7\xc2\xa78.7, 11)."""\n'
    doc_text = DESIGN_DOC.read_text(encoding="utf-8")
    for required in (SPEC_PATH, SPEC_SHA256, BASE_COMMIT):
        assert required in doc_text
    matrix_dto = build_eligibility_matrix_report()
    assert matrix_dto.to_json().encode("utf-8") == canonical_json(matrix_dto.to_dict())
    assert {r.component for r in matrix_dto.matrix} == {f"c{i}" for i in range(1, 9)}
    fixture_matrix = json.loads((FIXTURE_DIR / "eligibility_matrix.json").read_text(encoding="utf-8"))
    assert fixture_matrix["spec_path"] == SPEC_PATH and fixture_matrix["spec_sha256"] == SPEC_SHA256
    assert fixture_matrix["base_commit"] == BASE_COMMIT
    assert [r["row_id"] for r in fixture_matrix["matrix_rows"]] == [r.row_id for r in matrix_dto.matrix]
    for d in OPEN_POLICY_DECISIONS:
        assert d.decision_id in doc_text
        assert any(fd["decision_id"] == d.decision_id for fd in fixture_matrix["open_decisions"])


def test_all_fixture_cases_and_positive_twins_with_canonical_report() -> None:
    """Verify every synthetic valid, evidence, drift, and Q25 case + positive twins & canonical JSON report."""
    all_raw: list[dict[str, Any]] = []
    for fname in ("valid_and_evidence_cases.json", "drift_and_q25_cases.json"):
        payload = json.loads((FIXTURE_DIR / fname).read_text(encoding="utf-8"))
        assert payload["spec_path"] == SPEC_PATH and payload["spec_sha256"] == SPEC_SHA256
        assert payload["base_commit"] == BASE_COMMIT
        all_raw.extend(payload["cases"])
    by_id = {c["case_id"]: c for c in all_raw}
    for c in all_raw:
        assert c["twin_of"] in by_id, f"missing positive/negative twin {c['twin_of']} for {c['case_id']}"
        if not c["expected"]["final_accepted"]:
            assert by_id[c["twin_of"]]["expected"]["final_accepted"], f"negative {c['case_id']} needs positive twin"
    dtos = tuple(_run_fixture_case(c) for c in all_raw)
    report = build_proposal_oracle_report(dtos)
    assert report.total_cases >= 28 and report.matched_cases == report.total_cases and report.mismatched_cases == 0
    assert report.to_canonical_bytes() == canonical_json(report.to_dict())


def test_real_checkout_zero_mutation_q25_and_review_apply_parity(trusted_tmp: Path) -> None:
    """Lens #9/#10: verify real checkout tree unchanged on generate/Q25/drift and parity with ReviewApplyService."""
    os_ = os_adapters(clock=FakeClock(BASE_TIME))
    data_root, checkout, home = trusted_tmp / "data", trusted_tmp / "checkout", trusted_tmp / "home"
    checkout.mkdir()
    home.mkdir()
    os_.permissions.secure_directory(checkout)
    os_.permissions.secure_directory(home)
    target = checkout / "CLAUDE.md"
    target.write_bytes(b"# Existing\n")
    before_tree = digest_tree(checkout)
    phys = os_.physical
    assert phys is not None
    p_id, t_id = phys.stat_physical_identity(checkout), phys.stat_physical_identity(target)
    assert p_id is not None and t_id is not None
    t_digest = digest_bytes(b"# Existing\n")
    r_digest = digest_bytes(b"# Existing\n<!-- ensemble-brain:begin:s1 -->\nRule\n<!-- ensemble-brain:end:s1 -->\n")
    spec = TargetSpec(
        target_root=str(checkout), rel_path="CLAUDE.md", managed_format=ManagedFormat.MARKDOWN, slice_id="s1",
        replacement_digest=r_digest, base_present=True, base_digest=t_digest, base_physical_id=t_id.token(),
        parent_physical_id=p_id.token(), managed_slice_digest=D_C,
    )
    snap = TargetSnapshotEntry(
        target_root=str(checkout), normalized_rel_path="CLAUDE.md", present=True,
        file_digest=t_digest, file_physical_id=t_id.token(), parent_physical_id=p_id.token(), managed_slice_digest=D_C,
    )
    world = WorldSnapshot(
        policy=PolicySnapshot(
            store_id="store-real-1", owner_id="dan", repo_id="repo-1", trust_generation=1, restore_epoch=0,
            risk_policy_version=RISK_POLICY_VERSION, repo_flags=RepoFlags(),
            connected_harnesses=(ConnectedHarnessState("claude-code", "2.1.325", D_A, Layer2State.VERIFIED),),
        ),
        targets=(snap,), data_root=str(data_root), home_dir=str(home),
    )
    req = ProposalRequest(
        owner_id="dan", repo_id="repo-1", signal=SignalKind.REPEATED_USER_CORRECTIONS,
        component=ComponentId.C1, scope=ProposalScope.CHECKOUT, reason="Add managed guidance block",
        evidence=(_ev(1), _ev(2)), targets=(spec,), client_risk_hint="low",
    )
    decision, rec, gen_phase = evaluate_proposal_generation(req, world, now=BASE_TIME)
    assert decision.outcome is EligibilityOutcome.GENERATE_PROPOSAL and rec is not None and gen_phase.accepted
    assert not gen_phase.checkout_mutated and digest_tree(checkout) == before_tree
    consumed: set[str] = set()
    approved, app_phase = approve_proposal(
        rec, world, approval=rec.challenge_preview, channel=ApprovalChannel.TERMINAL,
        signer_id=None, now=BASE_TIME + timedelta(seconds=30), consumed_nonces=consumed,
    )
    assert approved is not None and app_phase.accepted and digest_tree(checkout) == before_tree
    _, replay_phase = approve_proposal(
        rec, world, approval=rec.challenge_preview, channel=ApprovalChannel.TERMINAL,
        signer_id=None, now=BASE_TIME + timedelta(seconds=35), consumed_nonces=consumed,
    )
    assert not replay_phase.accepted and replay_phase.error_code is ErrorCode.UNAUTHENTICATED
    assert replay_phase.error_reason == "approval_nonce_replayed"
    _, exp_phase = approve_proposal(
        rec, world, approval=rec.challenge_preview, channel=ApprovalChannel.TERMINAL,
        signer_id=None, now=BASE_TIME + timedelta(minutes=11), consumed_nonces=set(),
    )
    assert not exp_phase.accepted and exp_phase.error_code is ErrorCode.UNAUTHENTICATED

    for bad_rel in (
        ".claude/skills/s/SKILL.md", ".CLAUDE\\Skills\\s.md", ".codex/skills/x.md",
        ".agents/skills/x.md", ".gemini/skills/x.md", ".gemini/antigravity/skills/x.md",
        ".gemini/config/skills/x.md", ".git/hooks/pre-commit", "a/../.codex/skills/x.md",
        "\\\\server\\share\\x.md", "CLAUDE.md:stream", "COM1",
    ):
        bad_req = replace(req, targets=(replace(spec, rel_path=bad_rel),))
        bad_dec, bad_rec, bad_phase = evaluate_proposal_generation(bad_req, world, now=BASE_TIME)
        assert bad_dec.outcome is EligibilityOutcome.REJECT_Q25_FORBIDDEN and bad_rec is None
        assert not bad_phase.challenge_issued and digest_tree(checkout) == before_tree

    rt = open_kernel_job_runtime(data_root, os_, role="sp6-d-parity")
    try:
        rt.policy.enroll_first_signer(
            SignerEnrollment(owner_id="dan", channel=ApprovalChannel.SSH_KEY, public_key=_ssh_pub())
        )
        svc = ReviewApplyService(
            StoreProposalAdapter(rt.store, os_), PolicyApplyAuthority(rt.policy), os_,
            data_root=data_root, home_dir=home,
        )
        with pytest.raises(BrainError) as q25_exc:
            svc.create_proposal(
                owner_id="dan", kind="improvement", reason="bad q25", resources=(RiskResource("c1"),),
                targets=(TargetWriteInput(checkout, ".agents/skills/a/SKILL.md", b"x", ManagedFormat.RAW, "s"),),
            )
        assert q25_exc.value.code is ErrorCode.UNSAFE_PATH
        prop = svc.create_proposal(
            owner_id="dan", kind="improvement", reason="c2 guardrail", resources=(RiskResource("c2"),),
            client_risk_hint="low",
            targets=(TargetWriteInput(checkout, "CLAUDE.md", b"# X\n", ManagedFormat.MARKDOWN, "s1", D_C),),
        )
        assert prop.risk_level is RiskLevel.HIGH and digest_tree(checkout) == before_tree
    finally:
        rt.close()


def test_guard_mutations_and_limit_boundary_fail_closed() -> None:
    """Lens #7/#10: verify limit+1 (>1024 targets), tampered apply approval, and inactive grant fail closed."""
    _, snaps = _target_preset("claude_md_managed_block")
    world = _make_world({"layer2_states": {"claude-code": "verified"}}, snaps, None)
    many_targets = tuple(
        TargetSpec(
            target_root=CHECKOUT_ROOT, rel_path=f"dir/f{i}.md", managed_format=ManagedFormat.RAW, slice_id=f"s{i}",
            replacement_digest=D_B, base_present=False, base_digest=None, base_physical_id=None,
            parent_physical_id="vol-1:dir-1",
        )
        for i in range(1025)
    )
    over_req = ProposalRequest(
        owner_id="dan", repo_id="repo-1", signal=SignalKind.REPEATED_USER_CORRECTIONS,
        component=ComponentId.C1, scope=ProposalScope.CHECKOUT, reason="limit+1 test",
        evidence=(_ev(1), _ev(2)), targets=many_targets,
    )
    dec, rec, phase = evaluate_proposal_generation(over_req, world, now=BASE_TIME)
    assert dec.outcome is EligibilityOutcome.REJECT_Q25_FORBIDDEN and rec is None
    assert phase.error_code is ErrorCode.INVALID_INPUT and phase.error_reason == "target_limit_exceeded"

    specs, snaps = _target_preset("claude_md_managed_block")
    valid_req = ProposalRequest(
        owner_id="dan", repo_id="repo-1", signal=SignalKind.REPEATED_USER_CORRECTIONS,
        component=ComponentId.C1, scope=ProposalScope.CHECKOUT, reason="apply guard test",
        evidence=(_ev(1), _ev(2)), targets=specs,
    )
    _, rec_ok, _ = evaluate_proposal_generation(valid_req, world, now=BASE_TIME)
    assert rec_ok is not None
    approved, ok_app = approve_proposal(
        rec_ok, world, approval=rec_ok.challenge_preview, channel=ApprovalChannel.SSH_KEY,
        signer_id="s1", now=BASE_TIME, consumed_nonces=set(),
    )
    assert approved is not None and ok_app.accepted
    apply_msg = build_apply_challenge(approved, nonce="apply-nonce-1", now=BASE_TIME)
    with pytest.raises(BrainError):
        replace(apply_msg, action=ApprovalAction.APPROVE)
    _, bad_subj = apply_proposal(approved, world, apply_approval=replace(apply_msg, subject_id="other-prop"))
    assert not bad_subj.accepted and bad_subj.error_reason == "apply_approval_mismatch"
    _, bad_grant = apply_proposal(approved, world, grant_active=False, apply_approval=apply_msg)
    assert not bad_grant.accepted and bad_grant.error_reason == "recovery_grant_inactive_or_stale"
    swapped_world = replace(world, targets=(replace(snaps[0], file_physical_id="vol-1:file-swapped"),))
    _, bad_phys = apply_proposal(approved, swapped_world, apply_approval=apply_msg)
    assert not bad_phys.accepted and bad_phys.error_reason == "target_drift:physical_identity_changed"
    applied, ok_apply = apply_proposal(approved, world, apply_approval=apply_msg)
    assert applied is not None and ok_apply.accepted and ok_apply.checkout_mutated
