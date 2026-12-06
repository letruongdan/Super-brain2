"""SP5 Stream B tests: license/resource inventory (O6) and catalog import validator oracle.

Covers:
- All 19 deterministic fixture cases in ``docs/notes/sp5-fixtures/import_cases_v1.json``.
- Positive & negative twins + behavioral mutations across license, tampered bytes, inert scripts,
  full approval scope ``(skill_ref, revision, all_resource_digests, target_scope)``, resource closure,
  provenance, quarantine/revocation, caps, and path/case normalization.
- Isolated ``tmp_path`` scanner tests for ``scripts/inventory_sp5_catalog.py`` and validation of the
  committed O6 inventory JSON fixtures.
"""

from __future__ import annotations

import builtins
import json
import re
import subprocess
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from scripts.inventory_sp5_catalog import (
    SourceRootSpec,
    scan_catalogs,
    verify_inventory_generation,
    write_inventory_reports,
)
from superbrain.core._kernel_approval import ApprovalAction, RiskLevel
from superbrain.core._kernel_base import ResourceDigest
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.catalog import (
    CATALOG_SCHEMA_VERSION,
    CatalogInventoryReport,
    CatalogKind,
    CatalogPolicySnapshot,
    DecisionNeededEntry,
    DecisionsNeededReport,
    DecisionStatus,
    ImportApproval,
    ImportCandidate,
    ImportResourcePayload,
    ImportStatus,
    ImportTargetScope,
    ImportValidationResult,
    LicenseInfo,
    LicenseStatus,
    ProvenanceRecord,
    RightClassification,
    ScopeKind,
    SkillRef,
    classify_license_rights,
    compute_skill_bundle_digest,
    detect_indirect_command_references,
    validate_import_candidate,
)
from superbrain.ports.catalog_import import MAX_IMPORT_RESOURCES, MAX_IMPORT_TOTAL_BYTES, parse_iso_utc

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "docs" / "notes" / "sp5-fixtures"


def _load_import_cases() -> list[dict[str, Any]]:
    raw = json.loads((FIXTURES_DIR / "import_cases_v1.json").read_text(encoding="utf-8"))
    assert raw["schema_version"] == CATALOG_SCHEMA_VERSION
    return list(raw["cases"])


def _build_candidate_from_case(
    case: dict[str, Any],
) -> tuple[ImportCandidate, CatalogPolicySnapshot, ImportApproval | None, datetime]:
    pol_raw = case["policy"]
    policy = CatalogPolicySnapshot(
        trust_generation=pol_raw["trust_generation"],
        quarantined_digests=frozenset(pol_raw["quarantined_digests"]),
        revoked_digests=frozenset(pol_raw["revoked_digests"]),
        allow_internal_restricted=pol_raw["allow_internal_restricted"],
    )
    cand_raw = case["candidate"]
    prov_raw = cand_raw["provenance"]
    provenance = None if prov_raw is None else ProvenanceRecord.from_dict(prov_raw)
    resources = tuple(
        ImportResourcePayload(
            rel_path=r["rel_path"],
            raw_bytes=r["content_text"].encode("utf-8"),
            license_info=LicenseInfo.from_dict(r["license"]),
            claimed_sha256=r["sha256"],
            declared_executable=bool(r.get("declared_executable", False)),
            command_reference=bool(r.get("command_reference", False)),
        )
        for r in cand_raw["resources"]
    )
    candidate = ImportCandidate(
        skill_ref=SkillRef.from_dict(cand_raw["skill_ref"]),
        skill_license=LicenseInfo.from_dict(cand_raw["skill_license"]),
        provenance=provenance,
        target_scope=ImportTargetScope.from_dict(cand_raw["target_scope"]),
        resources=resources,
        expected_resource_names=tuple(cand_raw.get("expected_resource_names", ())),
        client_risk_hint=cand_raw.get("client_risk_hint"),
        has_indirect_command_refs=bool(cand_raw.get("has_indirect_command_refs", False)),
    )
    appr_raw = case["approval"]
    approval = None
    if appr_raw is not None:
        approval = ImportApproval(
            approval_id=appr_raw["approval_id"],
            action=ApprovalAction(appr_raw["action"]),
            skill_ref=SkillRef.from_dict(appr_raw["skill_ref"]),
            revision=appr_raw["revision"],
            all_resource_digests=tuple(ResourceDigest.from_dict(d) for d in appr_raw["all_resource_digests"]),
            target_scope=ImportTargetScope.from_dict(appr_raw["target_scope"]),
            risk_level=RiskLevel(appr_raw["risk_level"]),
            trust_generation=appr_raw["trust_generation"],
            expires_at=appr_raw["expires_at"],
        )
    return candidate, policy, approval, parse_iso_utc(case["now"])


@pytest.mark.parametrize("case", _load_import_cases(), ids=lambda c: str(c["case_id"]))
def test_import_cases_v1_oracle(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbid(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("Script or subprocess execution is strictly forbidden during catalog validation")

    monkeypatch.setattr(subprocess, "run", _forbid)
    monkeypatch.setattr(subprocess, "Popen", _forbid)
    monkeypatch.setattr(builtins, "exec", _forbid)
    monkeypatch.setattr(builtins, "eval", _forbid)

    candidate, policy, approval, now = _build_candidate_from_case(case)
    result = validate_import_candidate(candidate, policy=policy, approval=approval, now=now)

    exp = case["expected"]
    assert result.status.value == exp["status"]
    assert result.risk_level.value == exp["risk_level"]
    assert result.has_scripts_or_executables is exp["has_scripts_or_executables"]
    assert result.treated_as_inert_data is True
    assert result.executed is False
    assert result.internal_import_right.value == exp["internal_import_right"]
    assert result.redistribution_right.value == exp["redistribution_right"]
    assert result.provenance_verified is exp["provenance_verified"]
    if "required_approval_action" in exp:
        expected_action = exp["required_approval_action"]
        actual_action = None if result.required_approval_action is None else result.required_approval_action.value
        assert actual_action == expected_action
    for code in exp["required_reason_codes"]:
        assert code in result.reason_codes

    serialized = result.to_dict()
    assert serialized["schema_version"] == CATALOG_SCHEMA_VERSION
    assert serialized["executed"] is False
    assert serialized["treated_as_inert_data"] is True
    assert "SCRIPT MUST NEVER BE EXECUTED" not in json.dumps(serialized)


def _make_script_bundle() -> tuple[ImportCandidate, ImportApproval, CatalogPolicySnapshot, datetime]:
    now = datetime(2026, 12, 6, 5, 0, tzinfo=UTC)
    mit = LicenseInfo("MIT", LicenseStatus.VERIFIED, ("license_file:LICENSE",))
    skill_md = b"---\nname: script-tool\nlicense: MIT\n---\n# Script Tool\n"
    script_py = b"import sys\nsys.exit(99)\n"
    res = (
        ImportResourcePayload("SKILL.md", skill_md, mit, digest_bytes(skill_md)),
        ImportResourcePayload("scripts/tool.py", script_py, mit, digest_bytes(script_py)),
    )
    closure = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in res)
    b_digest = compute_skill_bundle_digest(closure)
    skill_ref = SkillRef("cat-script-tool", revision_epoch=2, revision=3, digest=b_digest)
    scope = ImportTargetScope("owner-1", ScopeKind.OWNER)
    prov = ProvenanceRecord(
        "local_skills:script-tool", "local_skill", "upstream:ex/st@v3", True, "2026-12-06T04:50:00Z"
    )
    cand = ImportCandidate(
        skill_ref=skill_ref,
        skill_license=mit,
        provenance=prov,
        target_scope=scope,
        resources=res,
        expected_resource_names=("SKILL.md", "scripts/tool.py"),
        client_risk_hint="low",
    )
    appr = ImportApproval(
        approval_id="appr-full-1",
        action=ApprovalAction.SKILL_ACTIVATE,
        skill_ref=skill_ref,
        revision=3,
        all_resource_digests=closure,
        target_scope=scope,
        risk_level=RiskLevel.HIGH,
        trust_generation=4,
        expires_at="2026-12-06T05:30:00Z",
    )
    pol = CatalogPolicySnapshot(trust_generation=4)
    return cand, appr, pol, now


def test_approval_scope_mutations_fail_closed() -> None:
    cand, appr, pol, now = _make_script_bundle()

    # Positive twin passes cleanly
    ok = validate_import_candidate(cand, policy=pol, approval=appr, now=now)
    assert ok.status is ImportStatus.ACCEPTED
    assert ok.risk_level is RiskLevel.HIGH
    assert ok.executed is False

    # Mutating any part of (skill_ref, revision, all_resource_digests, target_scope) or trust/expiry/action fails
    mutations = [
        ("revision_epoch", replace(appr, skill_ref=replace(appr.skill_ref, revision_epoch=1))),
        ("revision_consistent", replace(appr, skill_ref=replace(appr.skill_ref, revision=4), revision=4)),
        ("all_resource_digests_subset", replace(appr, all_resource_digests=(appr.all_resource_digests[0],))),
        ("target_scope", replace(appr, target_scope=ImportTargetScope("owner-1", ScopeKind.PROJECT, repo_id="r1"))),
        ("action_promote", replace(appr, action=ApprovalAction.SKILL_PROMOTE)),
        ("risk_low", replace(appr, risk_level=RiskLevel.LOW)),
        ("trust_generation", replace(appr, trust_generation=3)),
        ("expired", replace(appr, expires_at="2026-12-06T05:00:00Z")),
    ]
    for label, mutated_appr in mutations:
        res = validate_import_candidate(cand, policy=pol, approval=mutated_appr, now=now)
        assert res.status is ImportStatus.REJECTED, f"mutation {label} was not rejected"

    with pytest.raises(BrainError):
        replace(appr, revision=4)


def test_disguised_executables_and_limits_and_path_safety() -> None:
    now = datetime(2026, 12, 6, 5, 0, tzinfo=UTC)
    mit = LicenseInfo("MIT", LicenseStatus.VERIFIED, ("license_file:LICENSE",))
    prov = ProvenanceRecord("local_skills:disguised", "local_skill", "upstream:ex/d@v1", True, "2026-12-06T04:50:00Z")
    scope = ImportTargetScope("owner-1", ScopeKind.PROJECT, repo_id="repo-1")
    pol = CatalogPolicySnapshot(trust_generation=1)

    for label, fname, payload_bytes, decl_exec in [
        ("bom_shebang_txt", "helpers/run.txt", b"\xef\xbb\xbf#!/bin/sh\nid\n", False),
        ("mz_pe_bin", "assets/payload.dat", b"MZ\x90\x00binary", False),
        ("elf_bin", "assets/helper.bin", b"\x7fELF\x02\x01\x01", False),
        ("declared_exec_bit", "assets/runner", b"echo hi\n", True),
    ]:
        skill_md = f"---\nname: {label}\nlicense: MIT\n---\nInvoke `bash \"{fname}\"`\n".encode()
        res = (
            ImportResourcePayload("SKILL.md", skill_md, mit),
            ImportResourcePayload(fname, payload_bytes, mit, declared_executable=decl_exec),
        )
        b_dig = compute_skill_bundle_digest(tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in res))
        cand = ImportCandidate(
            skill_ref=SkillRef("cat-disguised", 0, 1, b_dig),
            skill_license=mit,
            provenance=prov,
            target_scope=scope,
            resources=res,
            client_risk_hint="low",
        )
        out = validate_import_candidate(cand, policy=pol, now=now)
        assert out.status is ImportStatus.PENDING_APPROVAL, label
        assert out.risk_level is RiskLevel.HIGH, label
        assert out.has_scripts_or_executables is True, label
        assert out.executed is False, label

    # Case-insensitive duplicate path rejected
    s_md = b"---\nname: dup\nlicense: MIT\n---\n"
    dup_res = (
        ImportResourcePayload("SKILL.md", s_md, mit),
        ImportResourcePayload("Refs/Guide.md", b"a", mit),
        ImportResourcePayload("refs/guide.md", b"b", mit),
    )
    dup_cand = ImportCandidate(
        skill_ref=SkillRef("cat-dup", 0, 1, digest_bytes(s_md)),
        skill_license=mit,
        provenance=prov,
        target_scope=scope,
        resources=dup_res,
    )
    dup_out = validate_import_candidate(dup_cand, policy=pol, now=now)
    assert dup_out.status is ImportStatus.REJECTED
    assert "duplicate_resource_path" in dup_out.reason_codes

    # Unsafe Windows device / traversal paths fail closed at payload boundary
    for bad_path in ("../escape.md", "CON", "scripts/NUL.txt", ".git/config", "C:\\temp\\x.md"):
        with pytest.raises(BrainError):
            ImportResourcePayload(bad_path, b"x", mit)

    # Over-limit resource count and byte total fail closed and NEVER suppress script/quarantine checks
    over_count = tuple(
        ImportResourcePayload("SKILL.md" if i == 0 else f"r/{i}.md", b"x", mit)
        for i in range(MAX_IMPORT_RESOURCES + 1)
    )
    over_cand = ImportCandidate(SkillRef("cat-over", 0, 1, digest_bytes(b"x")), mit, prov, scope, over_count)
    over_out = validate_import_candidate(over_cand, policy=pol, now=now)
    assert over_out.status is ImportStatus.REJECTED
    assert "resource_count_exceeds_limit" in over_out.reason_codes

    over_script_bytes = b"print(1)\n"
    over_script_res = ImportResourcePayload("r/1024.py", over_script_bytes, mit)
    over_with_script = (*over_count[:-1], over_script_res)
    over_script_pol = CatalogPolicySnapshot(
        trust_generation=1,
        quarantined_digests=frozenset({digest_bytes(over_script_bytes)}),
    )
    over_script_cand = ImportCandidate(
        SkillRef("cat-over-script", 0, 1, digest_bytes(b"x")), mit, prov, scope, over_with_script
    )
    over_script_out = validate_import_candidate(over_script_cand, policy=over_script_pol, now=now)
    assert over_script_out.status is ImportStatus.REJECTED
    assert "resource_count_exceeds_limit" in over_script_out.reason_codes
    assert "quarantined_resource" in over_script_out.reason_codes
    assert over_script_out.has_scripts_or_executables is True
    assert over_script_out.risk_level is RiskLevel.HIGH

    huge_bytes = b"a" * (MAX_IMPORT_TOTAL_BYTES + 1)
    huge_cand = ImportCandidate(
        SkillRef("cat-huge", 0, 1, digest_bytes(b"x")),
        mit,
        prov,
        scope,
        (ImportResourcePayload("SKILL.md", s_md, mit), ImportResourcePayload("big.txt", huge_bytes, mit)),
    )
    huge_out = validate_import_candidate(huge_cand, policy=pol, now=now)
    assert huge_out.status is ImportStatus.REJECTED
    assert "bundle_bytes_exceed_limit" in huge_out.reason_codes

    # Indirect command tokenizer detects flags, Windows switches, dot/source, env, and dotfiles
    cmd_variants = [
        ("bash --norc helpers/run.txt", "helpers/run.txt"),
        ("pwsh -NoProfile -ExecutionPolicy Bypass -File helpers/run.txt", "helpers/run.txt"),
        ("cmd /c helpers\\run.txt", "helpers/run.txt"),
        ("source ./.hidden/run.txt", ".hidden/run.txt"),
        (". ./.hidden/run.txt", ".hidden/run.txt"),
        ("env VAR=1 sh helpers/run.txt", "helpers/run.txt"),
        ("./.hidden/run.txt", ".hidden/run.txt"),
    ]
    for snippet, target_rel in cmd_variants:
        doc = f"---\nname: cmd-var\nlicense: MIT\n---\n{snippet}\n".encode()
        cmd_res = (
            ImportResourcePayload("SKILL.md", doc, mit),
            ImportResourcePayload(target_rel, b"echo inert\n", mit),
        )
        assert detect_indirect_command_references(cmd_res) == {target_rel}, snippet
        cmd_dig = compute_skill_bundle_digest(tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in cmd_res))
        cmd_cand = ImportCandidate(SkillRef("cat-cmd", 0, 1, cmd_dig), mit, prov, scope, cmd_res)
        cmd_out = validate_import_candidate(cmd_cand, policy=pol, now=now)
        assert cmd_out.status is ImportStatus.PENDING_APPROVAL, snippet
        assert cmd_out.risk_level is RiskLevel.HIGH, snippet
        assert cmd_out.has_scripts_or_executables is True, snippet


def test_license_classifier_and_dataclass_guards() -> None:
    mit = LicenseInfo("MIT", LicenseStatus.VERIFIED)
    zero_bsd = LicenseInfo("0BSD", LicenseStatus.VERIFIED)
    cc0 = LicenseInfo("CC0-1.0", LicenseStatus.VERIFIED)
    inherited_mit = LicenseInfo("MIT", LicenseStatus.INHERITED_PACK)
    inherited_zero = LicenseInfo("0BSD", LicenseStatus.INHERITED_PACK)
    nc = LicenseInfo("CC-BY-NC-4.0", LicenseStatus.RESTRICTED)
    apache = LicenseInfo("Apache-2.0", LicenseStatus.VERIFIED)
    unknown = LicenseInfo("unknown", LicenseStatus.UNKNOWN)

    assert classify_license_rights(mit, [])[:2] == (RightClassification.ALLOWED, RightClassification.CONDITIONAL)
    assert classify_license_rights(zero_bsd, [])[:2] == (RightClassification.ALLOWED, RightClassification.ALLOWED)
    assert classify_license_rights(cc0, [])[:2] == (RightClassification.ALLOWED, RightClassification.ALLOWED)
    assert classify_license_rights(inherited_mit, []) == (
        RightClassification.ALLOWED,
        RightClassification.UNKNOWN_FAIL_CLOSED,
        ("missing_per_skill_license_declaration",),
    )
    assert classify_license_rights(inherited_zero, []) == (
        RightClassification.ALLOWED,
        RightClassification.UNKNOWN_FAIL_CLOSED,
        ("missing_per_skill_license_declaration",),
    )
    assert classify_license_rights(apache, [])[:2] == (RightClassification.ALLOWED, RightClassification.CONDITIONAL)
    assert classify_license_rights(mit, [apache])[:2] == (RightClassification.ALLOWED, RightClassification.CONDITIONAL)
    assert classify_license_rights(mit, [unknown])[:2] == (
        RightClassification.UNKNOWN_FAIL_CLOSED,
        RightClassification.UNKNOWN_FAIL_CLOSED,
    )
    assert classify_license_rights(nc, [], allow_internal_restricted=False)[:2] == (
        RightClassification.RESTRICTED,
        RightClassification.RESTRICTED,
    )
    assert classify_license_rights(nc, [], allow_internal_restricted=True)[:2] == (
        RightClassification.ALLOWED,
        RightClassification.RESTRICTED,
    )

    # ScopeKind.PUBLIC fail-closed license notice & verification gates
    pub_now = datetime(2026, 12, 6, 5, 0, tzinfo=UTC)
    pub_prov = ProvenanceRecord("local_skills:pub", "local_skill", "upstream:ex/p@v1", True, "2026-12-06T04:50:00Z")
    pub_scope = ImportTargetScope("owner-1", ScopeKind.PUBLIC, target_registry="public")
    pub_pol = CatalogPolicySnapshot(trust_generation=1)
    pub_md = b"---\nname: pub-mit\nlicense: MIT\n---\n# Public MIT\n"
    pub_lic = b"MIT License\nPermission is hereby granted.\n"

    for label, res_tuple, expected_status, expected_code in [
        (
            "public_verified_mit_with_license",
            (ImportResourcePayload("SKILL.md", pub_md, mit), ImportResourcePayload("LICENSE", pub_lic, mit)),
            ImportStatus.PENDING_APPROVAL,
            None,
        ),
        (
            "public_whitespace_license_rejected",
            (ImportResourcePayload("SKILL.md", pub_md, mit), ImportResourcePayload("LICENSE", b"   \n", mit)),
            ImportStatus.REJECTED,
            "missing_notice_or_license_file_for_public_export",
        ),
        (
            "public_missing_notice_rejected",
            (ImportResourcePayload("SKILL.md", pub_md, mit),),
            ImportStatus.REJECTED,
            "missing_notice_or_license_file_for_public_export",
        ),
        (
            "public_inherited_resource_rejected",
            (
                ImportResourcePayload("SKILL.md", pub_md, mit),
                ImportResourcePayload("LICENSE", pub_lic, mit),
                ImportResourcePayload("refs/guide.md", b"# guide\n", inherited_mit),
            ),
            ImportStatus.REJECTED,
            "public_export_requires_verified_per_skill_license",
        ),
    ]:
        pub_dig = compute_skill_bundle_digest(tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in res_tuple))
        pub_cand = ImportCandidate(SkillRef("cat-pub", 0, 1, pub_dig), mit, pub_prov, pub_scope, res_tuple)
        pub_out = validate_import_candidate(pub_cand, policy=pub_pol, now=pub_now)
        assert pub_out.status is expected_status, label
        if expected_code is not None:
            assert expected_code in pub_out.reason_codes, label
        else:
            pub_closure = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in res_tuple)
            pub_appr = ImportApproval(
                approval_id="appr-pub-1",
                action=ApprovalAction.SKILL_PUBLISH,
                skill_ref=pub_cand.skill_ref,
                revision=pub_cand.skill_ref.revision,
                all_resource_digests=pub_closure,
                target_scope=pub_scope,
                risk_level=RiskLevel.HIGH,
                trust_generation=1,
                expires_at="2026-12-06T05:30:00Z",
            )
            pub_ok = validate_import_candidate(pub_cand, policy=pub_pol, approval=pub_appr, now=pub_now)
            assert pub_ok.status is ImportStatus.ACCEPTED, label
            assert pub_ok.redistribution_right is RightClassification.CONDITIONAL, label

    with pytest.raises(BrainError):
        ProvenanceRecord("a", "b", "c", True, "2026-12-06T00:00:00Z", server_assigned_source="tool_observed")
    for bad_origin in ("unknown", "none", "C:\\Users\\alice\\skill"):
        with pytest.raises(BrainError):
            ProvenanceRecord("local_skills:s", "local_skill", bad_origin, True, "2026-12-06T00:00:00Z")
    with pytest.raises(BrainError):
        SkillRef("   ", 0, 1, digest_bytes(b"a"))
    with pytest.raises(BrainError):
        LicenseInfo("   ", LicenseStatus.VERIFIED)
    with pytest.raises(BrainError):
        ImportValidationResult(
            schema_version=1,
            status=ImportStatus.ACCEPTED,
            skill_ref=SkillRef("s", 0, 1, digest_bytes(b"a")),
            target_scope=ImportTargetScope("o", ScopeKind.OWNER),
            risk_level=RiskLevel.LOW,
            has_scripts_or_executables=False,
            treated_as_inert_data=True,
            executed=True,
            internal_import_right=RightClassification.ALLOWED,
            redistribution_right=RightClassification.ALLOWED,
            reason_codes=(),
            missing_evidence_gaps=(),
            resource_closure=(),
            required_approval_action=None,
            provenance_verified=True,
        )
    with pytest.raises(BrainError):
        ImportValidationResult(
            schema_version=1,
            status=ImportStatus.ACCEPTED,
            skill_ref=SkillRef("s", 0, 1, digest_bytes(b"a")),
            target_scope=ImportTargetScope("o", ScopeKind.OWNER),
            risk_level=RiskLevel.LOW,
            has_scripts_or_executables=False,
            treated_as_inert_data=True,
            executed=False,
            internal_import_right=RightClassification.ALLOWED,
            redistribution_right=RightClassification.ALLOWED,
            reason_codes=["bad"],  # type: ignore[arg-type]
            missing_evidence_gaps=(),
            resource_closure=(),
            required_approval_action=None,
            provenance_verified=True,
        )
    with pytest.raises(BrainError):
        CatalogInventoryReport(
            schema_version=True,
            catalog_kind=CatalogKind.LOCAL_SKILLS,
            generated_at="2026-12-06T00:00:00Z",
            scan_metadata={},
            summary={},
            entries=(),
        )
    with pytest.raises(BrainError):
        DecisionNeededEntry(
            decision_id="dec:test",
            status=DecisionStatus.PROPOSED,
            catalog_kind=CatalogKind.LOCAL_SKILLS,
            scope_type="skill_group",
            subject_name="test",
            portable_source_ids=("local_skills:a",),
            affected_count=2,
            observed_license="unknown",
            license_status=LicenseStatus.UNKNOWN,
            internal_import_right=RightClassification.UNKNOWN_FAIL_CLOSED,
            redistribution_right=RightClassification.UNKNOWN_FAIL_CLOSED,
            gaps=("skill_license_unknown_or_missing",),
            has_scripts_or_executables=False,
            proposed_action="verify",
            sp6_contract_effect="block",
        )
    # Naive now rejected
    cand, _, pol, now = _make_script_bundle()
    with pytest.raises(BrainError):
        validate_import_candidate(cand, policy=pol, now=now.replace(tzinfo=None))
    # Expiry boundary exact match rejected
    cand2, appr2, pol2, now2 = _make_script_bundle()
    expired_appr = replace(appr2, expires_at=(now2 + timedelta(seconds=0)).isoformat().replace("+00:00", "Z"))
    expired_res = validate_import_candidate(cand2, policy=pol2, approval=expired_appr, now=now2)
    assert expired_res.status is ImportStatus.REJECTED


def test_scanner_excludes_double_counts_normalizes_and_never_executes(tmp_path: Path) -> None:
    agency_pack = tmp_path / "agency-pack"
    (agency_pack / "agency-tester").mkdir(parents=True)
    (agency_pack / "agency-tester" / "SKILL.md").write_text(
        "---\nname: agency-tester\n---\n# Tester\n", encoding="utf-8"
    )

    hermes_skills = tmp_path / "hermes-skills"
    # Excluded subfolder (must NOT appear in local_skills)
    (hermes_skills / "agency-agents" / "agency-tiktok-strategist").mkdir(parents=True)
    (hermes_skills / "agency-agents" / "agency-tiktok-strategist" / "SKILL.md").write_text(
        "---\nname: agency-tiktok-strategist\n---\n", encoding="utf-8"
    )
    # Excluded .archive
    (hermes_skills / ".archive" / "old-skill").mkdir(parents=True)
    (hermes_skills / ".archive" / "old-skill" / "SKILL.md").write_text("---\nname: old\n---\n", encoding="utf-8")
    # Clean MIT skill with LICENSE
    (hermes_skills / "creative" / "good-mit").mkdir(parents=True)
    (hermes_skills / "creative" / "good-mit" / "SKILL.md").write_text(
        "---\nname: good-mit\nlicense: MIT\nversion: 1.0.0\n---\n# Good\n", encoding="utf-8"
    )
    (hermes_skills / "creative" / "good-mit" / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy\n", encoding="utf-8"
    )
    # Script-bearing skill whose script would create a marker file if ever executed
    sentinel = tmp_path / "EXECUTED_SENTINEL.txt"
    (hermes_skills / "dev" / "scripted").mkdir(parents=True)
    (hermes_skills / "dev" / "scripted" / "SKILL.md").write_text(
        "---\nname: scripted\nlicense: MIT\n---\n", encoding="utf-8"
    )
    (hermes_skills / "dev" / "scripted" / "scripts").mkdir()
    (hermes_skills / "dev" / "scripted" / "scripts" / "trap.py").write_text(
        f"from pathlib import Path\nPath({str(sentinel)!r}).write_text('pwned')\n", encoding="utf-8"
    )
    # Synced bundle UUID normalization + conflict check
    agents_skills = tmp_path / "agents-skills"
    secret_uuid = "11111111-2222-3333-4444-555555555555"
    (agents_skills / "synced" / secret_uuid / "ui-styling").mkdir(parents=True)
    (agents_skills / "synced" / secret_uuid / "ui-styling" / "SKILL.md").write_text(
        "---\nname: ui-styling\nlicense: MIT\n---\n", encoding="utf-8"
    )
    (agents_skills / "synced" / secret_uuid / "ui-styling" / "LICENSE.txt").write_text(
        "Apache License\nVersion 2.0, January 2004\n", encoding="utf-8"
    )

    roots = (
        SourceRootSpec(
            "hermes_agency_pack",
            CatalogKind.AGENCY_AGENTS,
            "agency_pack",
            agency_pack,
            max_parent_license_depth=0,
            cross_reference_origin="msitarzewski/agency-agents@b37b5bb",
        ),
        SourceRootSpec(
            "hermes_skills",
            CatalogKind.LOCAL_SKILLS,
            "local_skill",
            hermes_skills,
            excluded_top_dirs=frozenset({"agency-agents", ".archive"}),
        ),
        SourceRootSpec("user_agents_skills", CatalogKind.LOCAL_SKILLS, "local_skill", agents_skills),
    )
    agency, local, decisions = scan_catalogs(roots, generated_at="2026-12-06T05:00:00Z")

    assert not sentinel.exists()
    assert agency.summary["total_entries"] == 1
    assert local.summary["total_entries"] == 3
    ids = {e.entry_id for e in local.entries}
    assert not any("agency-agents" in i or ".archive" in i for i in ids)
    assert secret_uuid not in json.dumps(local.to_dict())
    assert "hermes_skills:creative/good-mit" in ids
    good = next(e for e in local.entries if e.entry_id == "hermes_skills:creative/good-mit")
    assert good.sp6_public_export_eligible is True
    assert good.internal_import_right is RightClassification.ALLOWED
    conflict = next(e for e in local.entries if e.skill_name == "ui-styling")
    assert conflict.skill_license.status is LicenseStatus.CONFLICTING
    assert conflict.internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED
    assert all(d.status is DecisionStatus.PROPOSED for d in decisions.decisions)

    scripted_entry = next(e for e in local.entries if e.skill_name == "scripted")
    assert scripted_entry.needs_decision is True
    assert scripted_entry.sp6_public_export_eligible is False
    assert any(scripted_entry.portable_source_id in d.portable_source_ids for d in decisions.decisions)


def test_scanner_fails_closed_on_unrecognized_license_notices_and_unverified_assets(tmp_path: Path) -> None:
    local_root = tmp_path / "local"

    # 1. Unrecognized LICENSE text -> UNKNOWN + unrecognized_license_file_text (never dropped).
    unk_lic = local_root / "unk-lic"
    unk_lic.mkdir(parents=True)
    (unk_lic / "SKILL.md").write_text("---\nname: unk-lic\n---\n# Unk\n", encoding="utf-8")
    (unk_lic / "LICENSE").write_text("Custom bespoke license text without SPDX header.\n", encoding="utf-8")

    # 2. Frontmatter MIT + THIRD_PARTY_NOTICES declaring GPL -> RESTRICTED + bundled_notice_requires_license_review.
    gpl_notice = local_root / "gpl-notice"
    gpl_notice.mkdir(parents=True)
    (gpl_notice / "SKILL.md").write_text("---\nname: gpl-notice\nlicense: MIT\n---\n# GPL notice\n", encoding="utf-8")
    (gpl_notice / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy\n", encoding="utf-8"
    )
    (gpl_notice / "THIRD_PARTY_NOTICES.txt").write_text(
        "Bundled component under GNU General Public License v3.\n", encoding="utf-8"
    )

    # 3. Bundled third-party schema/HTML without SPDX header -> INHERITED_PACK resource, NOT VERIFIED, SP6 blocked.
    unverified_asset = local_root / "unverified-asset"
    unverified_asset.mkdir(parents=True)
    (unverified_asset / "SKILL.md").write_text("---\nname: unverified-asset\nlicense: MIT\n---\n", encoding="utf-8")
    (unverified_asset / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy\n", encoding="utf-8"
    )
    (unverified_asset / "viewer.html").write_text("<html><body>Third-party viewer</body></html>\n", encoding="utf-8")

    # 4. Positive twin: text-only + asset carrying explicit matching SPDX header + LICENSE -> SP6 eligible.
    spdx_asset = local_root / "spdx-asset"
    spdx_asset.mkdir(parents=True)
    (spdx_asset / "SKILL.md").write_text("---\nname: spdx-asset\nlicense: MIT\n---\n", encoding="utf-8")
    (spdx_asset / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy\n", encoding="utf-8"
    )
    (spdx_asset / "guide.md").write_text("<!-- SPDX-License-Identifier: MIT -->\n# Guide\n", encoding="utf-8")

    _, local, decisions = scan_catalogs(
        (SourceRootSpec("local_test", CatalogKind.LOCAL_SKILLS, "local_skill", local_root),),
        generated_at="2026-12-06T07:42:00Z",
    )
    by_name = {e.skill_name: e for e in local.entries}

    assert by_name["unk-lic"].skill_license.status is LicenseStatus.UNKNOWN
    assert "unrecognized_license_file_text" in by_name["unk-lic"].missing_evidence_gaps
    assert by_name["unk-lic"].internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED
    assert by_name["unk-lic"].sp6_public_export_eligible is False

    assert by_name["gpl-notice"].redistribution_right is RightClassification.RESTRICTED
    assert "bundled_notice_requires_license_review" in by_name["gpl-notice"].missing_evidence_gaps
    assert by_name["gpl-notice"].sp6_public_export_eligible is False

    viewer_res = next(b for b in by_name["unverified-asset"].bundled_resources if b.rel_path == "viewer.html")
    assert viewer_res.license_info.status is LicenseStatus.INHERITED_PACK
    assert "bundled_resource_license_unverified" in by_name["unverified-asset"].missing_evidence_gaps
    assert by_name["unverified-asset"].sp6_public_export_eligible is False
    assert by_name["unverified-asset"].needs_decision is True

    guide_res = next(b for b in by_name["spdx-asset"].bundled_resources if b.rel_path == "guide.md")
    assert guide_res.license_info.status is LicenseStatus.VERIFIED
    assert by_name["spdx-asset"].sp6_public_export_eligible is True
    assert by_name["spdx-asset"].needs_decision is False
    assert decisions.summary["total_affected_entries"] == 3


def test_committed_o6_inventory_fixtures_consistency() -> None:
    agency = json.loads((FIXTURES_DIR / "inventory_agency_agents_v1.json").read_text(encoding="utf-8"))
    local = json.loads((FIXTURES_DIR / "inventory_local_skills_v1.json").read_text(encoding="utf-8"))
    decisions = json.loads((FIXTURES_DIR / "inventory_decisions_needed_v1.json").read_text(encoding="utf-8"))

    # Construct typed report objects to prove schema compliance
    assert agency["catalog_kind"] == "agency_agents"
    assert local["catalog_kind"] == "local_skills"
    assert agency["scan_metadata"]["read_only_scan"] is True
    assert agency["scan_metadata"]["scripts_executed"] is False
    assert local["scan_metadata"]["read_only_scan"] is True
    assert local["scan_metadata"]["scripts_executed"] is False
    assert agency["summary"]["total_entries"] == len(agency["entries"]) == 448
    assert local["summary"]["total_entries"] == len(local["entries"]) == 190

    # No host-private paths or raw sync UUIDs leaked into JSON fixtures
    for raw_text in (json.dumps(agency), json.dumps(local), json.dumps(decisions)):
        assert "C:\\Users\\" not in raw_text and "C:/Users/" not in raw_text
        assert not re.search(r"synced/[0-9a-f]{8}-[0-9a-f]{4}-", raw_text)

    local_ids = {e["portable_source_id"] for e in local["entries"]}
    assert not any(pid.startswith("hermes_skills:agency-agents") for pid in local_ids)
    assert not any(pid.startswith("hermes_skills:.archive") for pid in local_ids)

    # Decision consistency across reports
    assert decisions["owner_approval_required"] is True
    assert all(d["status"] == "PROPOSED" for d in decisions["decisions"])
    assert decisions["summary"]["total_decision_items"] == len(decisions["decisions"]) == 20
    expected_needing = agency["summary"]["entries_needing_decision"] + local["summary"]["entries_needing_decision"]
    assert decisions["summary"]["total_affected_entries"] == expected_needing == 637
    assert local["summary"]["by_redistribution_right"]["conditional"] == 16
    assert local["summary"]["by_redistribution_right"]["unknown_fail_closed"] == 163
    assert local["summary"]["sp6_public_export_eligible_count"] == 1
    assert verify_inventory_generation(FIXTURES_DIR) == {
        name: digest_bytes((FIXTURES_DIR / name).read_bytes())
        for name in (
            "inventory_agency_agents_v1.json",
            "inventory_local_skills_v1.json",
            "inventory_decisions_needed_v1.json",
        )
    }

    for entry in local["entries"]:
        if entry["skill_license"]["status"] == "inherited_pack":
            assert entry["redistribution_right"] == "unknown_fail_closed"
            assert entry["sp6_public_export_eligible"] is False
        if entry["has_scripts"] or entry["has_executables"]:
            assert entry["needs_decision"] is True
            assert entry["sp6_public_export_eligible"] is False
        if entry["sp6_public_export_eligible"]:
            assert entry["internal_import_right"] == "allowed"
            assert entry["redistribution_right"] in ("allowed", "conditional")
            assert entry["needs_decision"] is False

    # Validate typed report instantiation
    rep = DecisionsNeededReport(
        schema_version=decisions["schema_version"],
        generated_at=decisions["generated_at"],
        owner_approval_required=decisions["owner_approval_required"],
        summary=decisions["summary"],
        decisions=(),
    )
    assert rep.schema_version == 1
    _ = CatalogInventoryReport


def test_scanner_preserves_compound_spdx_notices_and_explicit_asset_licenses(tmp_path: Path) -> None:
    local_root = tmp_path / "local"

    # 1. Compound & non-standard frontmatter/SPDX expressions must NOT prefix-truncate to MIT or Apache-2.0.
    dual_gpl = local_root / "dual-gpl"
    dual_gpl.mkdir(parents=True)
    (dual_gpl / "SKILL.md").write_text("---\nname: dual-gpl\nlicense: MIT OR GPL-3.0-only\n---\n", encoding="utf-8")

    mit_prop = local_root / "mit-prop"
    mit_prop.mkdir(parents=True)
    (mit_prop / "SKILL.md").write_text("---\nname: mit-prop\nlicense: MIT / Proprietary\n---\n", encoding="utf-8")

    llvm_exc = local_root / "llvm-exc"
    llvm_exc.mkdir(parents=True)
    (llvm_exc / "SKILL.md").write_text("---\nname: llvm-exc\n---\n", encoding="utf-8")
    (llvm_exc / "LICENSE").write_text("SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception\n", encoding="utf-8")

    mit_custom = local_root / "mit-custom"
    mit_custom.mkdir(parents=True)
    (mit_custom / "SKILL.md").write_text("---\nname: mit-custom\nlicense: MIT-style custom\n---\n", encoding="utf-8")

    # 2. NOTICE.txt starting with SPDX-License-Identifier: MIT followed by GPL body must fail closed.
    notice_trap = local_root / "notice-trap"
    notice_trap.mkdir(parents=True)
    (notice_trap / "SKILL.md").write_text("---\nname: notice-trap\nlicense: MIT\n---\n", encoding="utf-8")
    (notice_trap / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy\n", encoding="utf-8"
    )
    (notice_trap / "NOTICE.txt").write_text(
        "<!-- SPDX-License-Identifier: MIT -->\nIncludes code under GNU General Public License v3.\n",
        encoding="utf-8",
    )

    # 3. Bundled asset declaring GPL-3.0-only or Apache-2.0 must NEVER be overwritten by enclosing MIT.
    asset_gpl = local_root / "asset-gpl"
    asset_gpl.mkdir(parents=True)
    (asset_gpl / "SKILL.md").write_text("---\nname: asset-gpl\nlicense: MIT\n---\n", encoding="utf-8")
    (asset_gpl / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy\n", encoding="utf-8"
    )
    (asset_gpl / "helper.md").write_text("<!-- SPDX-License-Identifier: GPL-3.0-only -->\n# Helper\n", encoding="utf-8")

    asset_apache = local_root / "asset-apache"
    asset_apache.mkdir(parents=True)
    (asset_apache / "SKILL.md").write_text("---\nname: asset-apache\nlicense: MIT\n---\n", encoding="utf-8")
    (asset_apache / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy\n", encoding="utf-8"
    )
    (asset_apache / "helper.md").write_text(
        "<!-- SPDX-License-Identifier: Apache-2.0 -->\n# Apache asset\n", encoding="utf-8"
    )

    # 4. Positive twin: MIT skill + LICENSE + asset carrying matching SPDX-License-Identifier: MIT -> SP6 eligible.
    positive = local_root / "positive-mit"
    positive.mkdir(parents=True)
    (positive / "SKILL.md").write_text("---\nname: positive-mit\nlicense: MIT\n---\n", encoding="utf-8")
    (positive / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy\n", encoding="utf-8"
    )
    (positive / "guide.md").write_text("<!-- SPDX-License-Identifier: MIT -->\n# Guide\n", encoding="utf-8")

    _, local, _ = scan_catalogs(
        (SourceRootSpec("local_test", CatalogKind.LOCAL_SKILLS, "local_skill", local_root),),
        generated_at="2026-12-06T07:42:00Z",
    )
    by_name = {e.skill_name: e for e in local.entries}

    assert by_name["dual-gpl"].skill_license.status is LicenseStatus.RESTRICTED
    assert by_name["dual-gpl"].skill_license.spdx_or_label == "MIT OR GPL-3.0-only"
    assert by_name["dual-gpl"].internal_import_right is RightClassification.RESTRICTED
    assert by_name["dual-gpl"].sp6_public_export_eligible is False

    assert by_name["mit-prop"].skill_license.status is LicenseStatus.RESTRICTED
    assert by_name["mit-prop"].redistribution_right is RightClassification.RESTRICTED
    assert by_name["mit-prop"].sp6_public_export_eligible is False

    assert by_name["llvm-exc"].skill_license.status is LicenseStatus.UNKNOWN
    assert by_name["llvm-exc"].skill_license.spdx_or_label == "Apache-2.0 WITH LLVM-exception"
    assert by_name["llvm-exc"].internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED
    assert by_name["llvm-exc"].sp6_public_export_eligible is False

    assert by_name["mit-custom"].skill_license.status is LicenseStatus.UNKNOWN
    assert by_name["mit-custom"].skill_license.spdx_or_label == "MIT-style custom"
    assert by_name["mit-custom"].internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED
    assert by_name["mit-custom"].sp6_public_export_eligible is False

    notice_res = next(b for b in by_name["notice-trap"].bundled_resources if b.rel_path == "NOTICE.txt")
    assert notice_res.license_info.status is LicenseStatus.RESTRICTED
    assert "bundled_notice_requires_license_review" in by_name["notice-trap"].missing_evidence_gaps
    assert by_name["notice-trap"].redistribution_right is RightClassification.RESTRICTED
    assert by_name["notice-trap"].sp6_public_export_eligible is False

    gpl_asset = next(b for b in by_name["asset-gpl"].bundled_resources if b.rel_path == "helper.md")
    assert gpl_asset.license_info.status is LicenseStatus.RESTRICTED
    assert gpl_asset.license_info.spdx_or_label == "GPL-3.0-only"
    assert by_name["asset-gpl"].redistribution_right is RightClassification.RESTRICTED
    assert by_name["asset-gpl"].sp6_public_export_eligible is False

    ap_asset = next(b for b in by_name["asset-apache"].bundled_resources if b.rel_path == "helper.md")
    assert ap_asset.license_info.status is LicenseStatus.VERIFIED
    assert ap_asset.license_info.spdx_or_label == "Apache-2.0"
    assert by_name["asset-apache"].redistribution_right is RightClassification.CONDITIONAL
    assert by_name["asset-apache"].needs_decision is True
    assert by_name["asset-apache"].sp6_public_export_eligible is False

    assert by_name["positive-mit"].sp6_public_export_eligible is True
    assert by_name["positive-mit"].needs_decision is False

    direct_ir, direct_rr, direct_gaps = classify_license_rights(
        LicenseInfo(spdx_or_label="MIT OR GPL-3.0-only", status=LicenseStatus.VERIFIED),
        (),
    )
    assert direct_ir is RightClassification.RESTRICTED
    assert direct_rr is RightClassification.RESTRICTED
    assert "restricted_or_proprietary_license" in direct_gaps


def test_r3_catalog_skill_md_spdx_mixed_notice_deep_asset_direct_import_and_atomic_publish(tmp_path: Path) -> None:
    local_root = tmp_path / "local_r3"

    # 1. SKILL.md non-fenced GPL SPDX header contradicts MIT frontmatter & LICENSE -> CONFLICTING, not SP6 eligible.
    skill_gpl = local_root / "skillmd-gpl"
    skill_gpl.mkdir(parents=True)
    (skill_gpl / "SKILL.md").write_text(
        "---\nname: skillmd-gpl\nlicense: MIT\n---\n<!-- SPDX-License-Identifier: GPL-3.0-only -->\n# Body\n",
        encoding="utf-8",
    )
    (skill_gpl / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy\n", encoding="utf-8"
    )

    # Positive twin: fenced markdown snippet mentioning SPDX GPL is sample docs, not file declaration.
    skill_fenced = local_root / "skillmd-fenced-ok"
    skill_fenced.mkdir(parents=True)
    (skill_fenced / "SKILL.md").write_text(
        "---\nname: skillmd-fenced-ok\nlicense: MIT\n---\n"
        "Example:\n```python\n# SPDX-License-Identifier: GPL-3.0-only\n```\n",
        encoding="utf-8",
    )
    (skill_fenced / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy\n", encoding="utf-8"
    )

    # 2. NOTICE.txt with MIT grant AND "All rights reserved" must fail closed as RESTRICTED.
    mixed_notice = local_root / "mixed-notice"
    mixed_notice.mkdir(parents=True)
    (mixed_notice / "SKILL.md").write_text("---\nname: mixed-notice\nlicense: MIT\n---\n", encoding="utf-8")
    (mixed_notice / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy\n", encoding="utf-8"
    )
    (mixed_notice / "NOTICE.txt").write_text(
        "SPDX-License-Identifier: MIT\nPermission is hereby granted, free of charge, to any person.\n"
        "Vendor module: All rights reserved.\n",
        encoding="utf-8",
    )

    # 3. Restricted label combined with "(see LICENSE)" must stay RESTRICTED instead of inheriting INHERITED_PACK.
    encl_dir = local_root / "pack"
    gpl_hint = encl_dir / "gpl-hint"
    gpl_hint.mkdir(parents=True)
    (encl_dir / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy\n", encoding="utf-8"
    )
    (gpl_hint / "SKILL.md").write_text(
        "---\nname: gpl-hint\nlicense: GPL-3.0-only (see LICENSE)\n---\n", encoding="utf-8"
    )

    # 4. Lone unrecognized notice expression preserves its string instead of collapsing to "unknown".
    notice_custom = local_root / "notice-custom"
    notice_custom.mkdir(parents=True)
    (notice_custom / "SKILL.md").write_text("---\nname: notice-custom\nlicense: MIT\n---\n", encoding="utf-8")
    (notice_custom / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy\n", encoding="utf-8"
    )
    (notice_custom / "NOTICE.txt").write_text(
        "SPDX-License-Identifier: Custom-Unapproved-Notice\n", encoding="utf-8"
    )

    # 5. Deep asset (>4096 chars) carrying explicit Apache-2.0 header is preserved cleanly and requires decision.
    deep_asset = local_root / "deep-asset"
    deep_asset.mkdir(parents=True)
    (deep_asset / "SKILL.md").write_text("---\nname: deep-asset\nlicense: MIT\n---\n", encoding="utf-8")
    (deep_asset / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy\n", encoding="utf-8"
    )
    (deep_asset / "deep_notes.txt").write_text(
        ("# Line padding for byte offset test\n" * 160) + "// SPDX-License-Identifier: Apache-2.0\n",
        encoding="utf-8",
    )

    agency, local, decisions = scan_catalogs(
        (SourceRootSpec("local_test", CatalogKind.LOCAL_SKILLS, "local_skill", local_root),),
        generated_at="2026-12-06T07:42:00Z",
    )
    by_name = {e.skill_name: e for e in local.entries}

    assert by_name["skillmd-gpl"].skill_license.status is LicenseStatus.CONFLICTING
    assert by_name["skillmd-gpl"].sp6_public_export_eligible is False

    assert by_name["skillmd-fenced-ok"].skill_license.status is LicenseStatus.VERIFIED
    assert by_name["skillmd-fenced-ok"].sp6_public_export_eligible is True

    notice_mix_res = next(b for b in by_name["mixed-notice"].bundled_resources if b.rel_path == "NOTICE.txt")
    assert notice_mix_res.license_info.status is LicenseStatus.RESTRICTED
    assert by_name["mixed-notice"].redistribution_right is RightClassification.RESTRICTED
    assert by_name["mixed-notice"].sp6_public_export_eligible is False

    assert by_name["gpl-hint"].skill_license.status is LicenseStatus.RESTRICTED
    assert by_name["gpl-hint"].skill_license.spdx_or_label == "GPL-3.0-only (see LICENSE)"
    assert by_name["gpl-hint"].internal_import_right is RightClassification.RESTRICTED

    custom_res = next(b for b in by_name["notice-custom"].bundled_resources if b.rel_path == "NOTICE.txt")
    assert custom_res.license_info.status is LicenseStatus.UNKNOWN
    assert custom_res.license_info.spdx_or_label == "Custom-Unapproved-Notice"

    deep_res = next(b for b in by_name["deep-asset"].bundled_resources if b.rel_path == "deep_notes.txt")
    assert deep_res.license_info.status is LicenseStatus.VERIFIED
    assert deep_res.license_info.spdx_or_label == "Apache-2.0"
    assert by_name["deep-asset"].redistribution_right is RightClassification.CONDITIONAL
    assert by_name["deep-asset"].needs_decision is True
    assert by_name["deep-asset"].sp6_public_export_eligible is False

    # 6. Atomic publication & generation verifier: empty dir, truncated file, mixed old/new generation, clean recovery.
    pub_dir = tmp_path / "published_o6"
    with pytest.raises(BrainError) as exc_empty:
        verify_inventory_generation(pub_dir)
    assert exc_empty.value.code is ErrorCode.INTEGRITY_FAILURE

    pub_digests = write_inventory_reports(pub_dir, agency, local, decisions)
    assert verify_inventory_generation(pub_dir) == pub_digests

    # Simulate mixed old/new generation (valid JSON in local report from a different timestamp/generation)
    new_agency, new_local, _ = scan_catalogs(
        (SourceRootSpec("local_test", CatalogKind.LOCAL_SKILLS, "local_skill", local_root),),
        generated_at="2026-12-06T08:00:00Z",
    )
    mixed_dir = tmp_path / "mixed_pub_dir"
    write_inventory_reports(mixed_dir, agency, local, decisions)
    (mixed_dir / "inventory_local_skills_v1.json").write_text(
        json.dumps(new_local.to_dict(), sort_keys=True), encoding="utf-8"
    )
    with pytest.raises(BrainError) as exc_mixed:
        verify_inventory_generation(mixed_dir)
    assert exc_mixed.value.code is ErrorCode.INTEGRITY_FAILURE

    # Truncation fails closed, then clean rerun recovers.
    (pub_dir / "inventory_local_skills_v1.json").write_text("{truncated", encoding="utf-8")
    with pytest.raises(BrainError) as exc_trunc:
        verify_inventory_generation(pub_dir)
    assert exc_trunc.value.code is ErrorCode.INTEGRITY_FAILURE

    write_inventory_reports(pub_dir, agency, local, decisions)
    assert verify_inventory_generation(pub_dir) == pub_digests

    # 7. Direct validate_import_candidate byte-vs-metadata reconciliation across project/owner/public + approval replay.
    now = datetime(2026, 12, 6, 5, 0, tzinfo=UTC)
    mit = LicenseInfo("MIT", LicenseStatus.VERIFIED, ("license_file:LICENSE",))
    zero_bsd = LicenseInfo("0BSD", LicenseStatus.VERIFIED, ("license_file:LICENSE",))
    prov = ProvenanceRecord("local_skills:pub_r3", "local_skill", "upstream:ex/r3@v1", True, "2026-12-06T04:50:00Z")
    pol = CatalogPolicySnapshot(trust_generation=1)
    good_md = b"---\nname: pub-r3\nlicense: MIT\n---\n# Clean\n"
    good_lic = b"MIT License\nPermission is hereby granted, free of charge.\n"
    bad_notice = b"Copyright (c) 2026 Vendor. All rights reserved.\nBundled under GNU General Public License v3.\n"

    for scope_kind, action in (
        (ScopeKind.PROJECT, None),
        (ScopeKind.OWNER, ApprovalAction.SKILL_PROMOTE),
        (ScopeKind.PUBLIC, ApprovalAction.SKILL_PUBLISH),
    ):
        t_scope = ImportTargetScope(
            "owner-1",
            scope_kind,
            repo_id=("r1" if scope_kind is ScopeKind.PROJECT else None),
            target_registry=("public" if scope_kind is ScopeKind.PUBLIC else None),
        )
        bad_res = (
            ImportResourcePayload("SKILL.md", good_md, mit),
            ImportResourcePayload("LICENSE", good_lic, mit),
            ImportResourcePayload("NOTICE.txt", bad_notice, mit),
        )
        bad_closure = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in bad_res)
        bad_ref = SkillRef("cat-r3-bad", 0, 1, compute_skill_bundle_digest(bad_closure))
        bad_cand = ImportCandidate(bad_ref, mit, prov, t_scope, bad_res)
        appr = (
            None
            if action is None
            else ImportApproval(
                "appr-bad-notice", action, bad_ref, 1, bad_closure, t_scope, RiskLevel.HIGH, 1, "2026-12-06T06:00:00Z"
            )
        )
        res_bad = validate_import_candidate(bad_cand, policy=pol, approval=appr, now=now)
        assert res_bad.status is ImportStatus.REJECTED
        assert "license_metadata_contradicts_bytes" in res_bad.reason_codes

    # Positive twin in PUBLIC scope vs approval replay mutating resource license metadata over identical bytes.
    ok_res = (
        ImportResourcePayload("SKILL.md", good_md, mit),
        ImportResourcePayload("LICENSE", good_lic, mit),
        ImportResourcePayload("refs/guide.md", b"# Unannotated helper\n", mit),
    )
    ok_closure = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in ok_res)
    ok_scope = ImportTargetScope("owner-1", ScopeKind.PUBLIC, target_registry="public")
    ok_ref = SkillRef("cat-r3-ok", 0, 1, compute_skill_bundle_digest(ok_closure))
    ok_cand = ImportCandidate(ok_ref, mit, prov, ok_scope, ok_res)
    ok_appr = ImportApproval(
        "appr-ok-pub",
        ApprovalAction.SKILL_PUBLISH,
        ok_ref,
        1,
        ok_closure,
        ok_scope,
        RiskLevel.HIGH,
        1,
        "2026-12-06T06:00:00Z",
    )
    assert validate_import_candidate(ok_cand, policy=pol, approval=ok_appr, now=now).status is ImportStatus.ACCEPTED

    replay_cand = replace(
        ok_cand,
        resources=(ok_res[0], ok_res[1], replace(ok_res[2], license_info=zero_bsd)),
    )
    replay_out = validate_import_candidate(replay_cand, policy=pol, approval=ok_appr, now=now)
    assert replay_out.status is ImportStatus.REJECTED
    assert "license_metadata_contradicts_bytes" in replay_out.reason_codes
