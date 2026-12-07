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
import os
import re
import stat
import subprocess
import sys
import threading
import time
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest

import scripts.inventory_sp5_catalog as inv_mod
from scripts.inventory_sp5_catalog import (
    SourceRootSpec,
    _detect_skill_license,
    _format_restricted_labels,
    _serialize_report_bytes,
    load_verified_inventory_generation,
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
    BundledResourceSpec,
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
from superbrain.domain.catalog._license_evidence import (
    UNRECOGNIZED_LABEL,
    extract_license_file_labels,
    extract_manifest_license_values,
    extract_markdown_body_restricted_labels,
    extract_spdx_headers,
    parse_frontmatter,
    strip_markdown_fenced_blocks,
)
from superbrain.domain.catalog._markdown_fence import split_yaml_frontmatter
from superbrain.ports.catalog_import import (
    MAX_IMPORT_RESOURCES,
    MAX_IMPORT_TOTAL_BYTES,
    contains_host_path,
    normalize_bundle_rel_path,
    parse_iso_utc,
)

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


def test_r4_catalog_filename_variants_commonmark_fences_inherited_pack_notices_and_coherent_publish(
    tmp_path: Path,
) -> None:
    # 1. Generalized filenames, CommonMark fences, LICENSE.md/NOTICE.md fences, and deterministic order.
    local_root = tmp_path / "r4_local"

    def _mk_mit_skill(name: str, rel_file: str, file_text: str) -> None:
        sdir = local_root / name
        sdir.mkdir(parents=True)
        (sdir / "SKILL.md").write_text(f"---\nname: {name}\nlicense: MIT\n---\n# {name}\n", encoding="utf-8")
        (sdir / "LICENSE").write_text(
            "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy.\n",
            encoding="utf-8",
        )
        target = sdir / rel_file
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(file_text, encoding="utf-8")

    # NOTICE* and COPYING* suffix/hyphen variants with All rights reserved / Proprietary / GPL fail closed.
    _mk_mit_skill("notice-dot-arr", "NOTICE.vendor.txt", "SPDX-License-Identifier: MIT\nAll rights reserved.\n")
    _mk_mit_skill("notice-dash-rst", "NOTICE-vendor.rst", "Proprietary third-party vendor text.\n")
    _mk_mit_skill("copying-lesser", "vendor/COPYING.LESSER", "GNU Lesser General Public License\n")
    (local_root / "copying-md-gpl").mkdir(parents=True)
    (local_root / "copying-md-gpl" / "SKILL.md").write_text("---\nname: copying-md-gpl\n---\n", encoding="utf-8")
    (local_root / "copying-md-gpl" / "COPYING.md").write_text("GNU General Public License\n", encoding="utf-8")
    # Positive twins for NOTICE-vendor.txt & COPYING.md (clean MIT)
    _mk_mit_skill(
        "notice-clean",
        "NOTICE-vendor.txt",
        "SPDX-License-Identifier: MIT\nPermission is hereby granted, free of charge.\n",
    )
    (local_root / "copying-md-clean").mkdir(parents=True)
    (local_root / "copying-md-clean" / "SKILL.md").write_text(
        "---\nname: copying-md-clean\nlicense: MIT\n---\n", encoding="utf-8"
    )
    (local_root / "copying-md-clean" / "COPYING.md").write_text(
        "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy.\n",
        encoding="utf-8",
    )

    # Enclosing LICENSE.GPL variant detected when walking parent directory
    encl_gpl = local_root / "gpl-pack"
    encl_gpl.mkdir(parents=True)
    (encl_gpl / "LICENSE.GPL").write_text("SPDX-License-Identifier: GPL-3.0-only\n", encoding="utf-8")
    gpl_child = encl_gpl / "child-skill"
    gpl_child.mkdir(parents=True)
    (gpl_child / "SKILL.md").write_text("---\nname: child-skill\n---\n", encoding="utf-8")

    # Inline backticks / tildes, 4-space indent, closed/unclosed blockquote & list fences, 4-backtick outer fences
    for case_name, md_body in (
        ("inline-ticks", "```foo```\n<!-- SPDX-License-Identifier: GPL-3.0-only -->\n"),
        ("inline-tildes", "~~~foo~~~\n<!-- SPDX-License-Identifier: GPL-3.0-only -->\n"),
        ("indent-4sp", "    ```python\n<!-- SPDX-License-Identifier: GPL-3.0-only -->\n"),
        ("bq-closed-then-gpl", "> ```python\n> # safe\n> ```\n<!-- SPDX-License-Identifier: GPL-3.0-only -->\n"),
        ("bq-ended-before-gpl", "> ```python\n> # unclosed in quote\n<!-- SPDX-License-Identifier: GPL-3.0-only -->\n"),
        ("list-dedent-then-gpl", "- ```python\n  # item\n<!-- SPDX-License-Identifier: GPL-3.0-only -->\n"),
    ):
        sdir = local_root / case_name
        sdir.mkdir(parents=True)
        (sdir / "SKILL.md").write_text(f"---\nname: {case_name}\nlicense: MIT\n---\n{md_body}", encoding="utf-8")
        (sdir / "LICENSE").write_text(
            "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy.\n",
            encoding="utf-8",
        )

    # Positive twin: outer 4-backtick block containing 3-backtick inner lines & closed blockquoted fence keep MIT.
    fenced_ok = local_root / "fenced-outer4-ok"
    fenced_ok.mkdir(parents=True)
    (fenced_ok / "SKILL.md").write_text(
        "---\nname: fenced-outer4-ok\nlicense: MIT\n---\n"
        "````markdown\n```\n# SPDX-License-Identifier: GPL-3.0-only\n```\n"
        "# SPDX-License-Identifier: AGPL-3.0-only\n````\n"
        "> ```bash\n> # SPDX-License-Identifier: GPL-3.0-only\n> ```\n"
        "- ```text\n  # SPDX-License-Identifier: LGPL-3.0-only\n  ```\n",
        encoding="utf-8",
    )
    (fenced_ok / "LICENSE.md").write_text(
        "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy.\n"
        "Example snippet:\n```text\n# SPDX-License-Identifier: GPL-3.0-only\n```\n",
        encoding="utf-8",
    )
    assert "GPL-3.0-only" not in strip_markdown_fenced_blocks((fenced_ok / "SKILL.md").read_text(encoding="utf-8"))

    # Stray NOTICE.txt declaring Apache-2.0 under MIT skill with no Apache resource -> CONFLICTING in scanner
    _mk_mit_skill("stray-apache-notice", "NOTICE.txt", "SPDX-License-Identifier: Apache-2.0\n")

    # Order-independent chosen_restricted regardless of whether shorter or longer filename sorts first
    for rev_name, first_fn, second_fn in (
        ("order-short-first", "SKILL.md", "LICENSE"),
        ("order-long-first", "LICENSE", "SKILL.md"),
    ):
        rdir = local_root / rev_name
        rdir.mkdir(parents=True)
        short_lbl = "CC-BY-NC-4.0"
        long_lbl = "CC-BY-NC-4.0 (vendor dataset restriction)"
        (rdir / "SKILL.md").write_text(
            f"---\nname: {rev_name}\nlicense: {short_lbl if first_fn == 'SKILL.md' else long_lbl}\n---\n",
            encoding="utf-8",
        )
        (rdir / "LICENSE").write_text(
            f"SPDX-License-Identifier: {short_lbl if second_fn == 'SKILL.md' else long_lbl}\n",
            encoding="utf-8",
        )

    agency, local, decisions = scan_catalogs(
        (SourceRootSpec("local_r4", CatalogKind.LOCAL_SKILLS, "local_skill", local_root),),
        generated_at="2026-12-06T07:42:00Z",
    )
    by_name = {e.skill_name: e for e in local.entries}
    assert by_name["notice-dot-arr"].redistribution_right is RightClassification.RESTRICTED
    assert by_name["notice-dash-rst"].redistribution_right is RightClassification.RESTRICTED
    assert by_name["copying-lesser"].redistribution_right is RightClassification.RESTRICTED
    assert by_name["copying-md-gpl"].redistribution_right is RightClassification.RESTRICTED
    assert by_name["notice-clean"].sp6_public_export_eligible is True
    assert by_name["copying-md-clean"].sp6_public_export_eligible is True
    assert by_name["child-skill"].skill_license.status is LicenseStatus.RESTRICTED
    fence_cases = (
        "inline-ticks",
        "inline-tildes",
        "indent-4sp",
        "bq-closed-then-gpl",
        "bq-ended-before-gpl",
        "list-dedent-then-gpl",
    )
    for nm in fence_cases:
        assert by_name[nm].skill_license.status is LicenseStatus.CONFLICTING, nm
        assert by_name[nm].sp6_public_export_eligible is False, nm
    assert by_name["fenced-outer4-ok"].skill_license.status is LicenseStatus.VERIFIED
    assert by_name["fenced-outer4-ok"].sp6_public_export_eligible is True
    stray_not = next(b for b in by_name["stray-apache-notice"].bundled_resources if b.rel_path == "NOTICE.txt")
    assert stray_not.license_info.status is LicenseStatus.CONFLICTING
    assert by_name["stray-apache-notice"].sp6_public_export_eligible is False
    assert (
        by_name["order-short-first"].skill_license.spdx_or_label
        == by_name["order-long-first"].skill_license.spdx_or_label
        == "CC-BY-NC-4.0 (vendor dataset restriction)"
    )

    # 2. Direct import: filenames, PUBLIC per-resource notice gate, SKILL.md metadata replay, INHERITED_PACK.
    now = datetime(2026, 12, 6, 5, 0, tzinfo=UTC)
    mit = LicenseInfo("MIT", LicenseStatus.VERIFIED, ("license_file:LICENSE",))
    zero_bsd = LicenseInfo("0BSD", LicenseStatus.VERIFIED, ("license_file:LICENSE",))
    apache = LicenseInfo("Apache-2.0", LicenseStatus.VERIFIED, ("spdx_header:refs/ap.md",))
    inh_mit = LicenseInfo("MIT", LicenseStatus.INHERITED_PACK, ("enclosing_license:LICENSE",))
    prov = ProvenanceRecord("local_skills:r4_imp", "local_skill", "upstream:ex/r4@v1", True, "2026-12-06T04:50:00Z")
    pol = CatalogPolicySnapshot(trust_generation=1)
    proj_scope = ImportTargetScope("owner-1", ScopeKind.PROJECT, repo_id="r1")
    owner_scope = ImportTargetScope("owner-1", ScopeKind.OWNER)
    pub_scope = ImportTargetScope("owner-1", ScopeKind.PUBLIC, target_registry="public")

    def _pub_appr(ref: SkillRef, clos: tuple[ResourceDigest, ...], aid: str) -> ImportApproval:
        return ImportApproval(
            aid, ApprovalAction.SKILL_PUBLISH, ref, 1, clos, pub_scope, RiskLevel.HIGH, 1, "2026-12-06T06:00:00Z"
        )

    def _own_appr(ref: SkillRef, clos: tuple[ResourceDigest, ...], aid: str) -> ImportApproval:
        return ImportApproval(
            aid, ApprovalAction.SKILL_PROMOTE, ref, 1, clos, owner_scope, RiskLevel.LOW, 1, "2026-12-06T06:00:00Z"
        )

    # 0BSD + VERIFIED Apache-2.0 asset without Apache notice fails PUBLIC; passes with NOTICE-apache.txt.
    z_md = b"---\nname: zbsd\nlicense: 0BSD\n---\n# ZBSD\n"
    z_lic = b"SPDX-License-Identifier: 0BSD\nPermission to use, copy, modify, and/or distribute for any purpose.\n"
    ap_md = b"<!-- SPDX-License-Identifier: Apache-2.0 -->\n# Apache component\n"
    ap_notice = b"SPDX-License-Identifier: Apache-2.0\nApache License\nVersion 2.0\n"
    no_ap_not = (
        ImportResourcePayload("SKILL.md", z_md, zero_bsd),
        ImportResourcePayload("LICENSE", z_lic, zero_bsd),
        ImportResourcePayload("refs/ap.md", ap_md, apache),
    )
    c_no_not = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in no_ap_not)
    ref_no_not = SkillRef("cat-r4-nonot", 0, 1, compute_skill_bundle_digest(c_no_not))
    out_no_not = validate_import_candidate(
        ImportCandidate(ref_no_not, zero_bsd, prov, pub_scope, no_ap_not),
        policy=pol, approval=_pub_appr(ref_no_not, c_no_not, "ap-nonot"), now=now,
    )
    assert out_no_not.status is ImportStatus.REJECTED
    assert "missing_notice_or_license_file_for_public_export" in out_no_not.reason_codes

    with_ap_not = (*no_ap_not, ImportResourcePayload("NOTICE-apache.txt", ap_notice, apache))
    c_with_not = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in with_ap_not)
    ref_with_not = SkillRef("cat-r4-withnot", 0, 1, compute_skill_bundle_digest(c_with_not))
    out_with_not = validate_import_candidate(
        ImportCandidate(ref_with_not, zero_bsd, prov, pub_scope, with_ap_not),
        policy=pol, approval=_pub_appr(ref_with_not, c_with_not, "ap-withnot"), now=now,
    )
    assert out_with_not.status is ImportStatus.ACCEPTED
    assert out_with_not.redistribution_right is RightClassification.CONDITIONAL

    # SKILL.md frontmatter MIT vs mutated 0BSD + NOTICE.vendor.txt All rights reserved + stray NOTICE.
    clean_mit_md = b"---\nname: r4-mit\nlicense: MIT\n---\n# Clean\n"
    clean_mit_lic = b"MIT License\nPermission is hereby granted, free of charge.\n"
    replay_skill_res = (
        ImportResourcePayload("SKILL.md", clean_mit_md, zero_bsd),
        ImportResourcePayload("LICENSE", clean_mit_lic, mit),
    )
    c_rep = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in replay_skill_res)
    ref_rep = SkillRef("cat-r4-skrep", 0, 1, compute_skill_bundle_digest(c_rep))
    assert (
        "license_metadata_contradicts_bytes"
        in validate_import_candidate(
            ImportCandidate(ref_rep, mit, prov, proj_scope, replay_skill_res), policy=pol, now=now
        ).reason_codes
    )

    for bad_fn, bad_bytes, bad_lic in (
        ("NOTICE.vendor.txt", b"SPDX-License-Identifier: MIT\nVendor: All rights reserved.\n", mit),
        ("LICENSE.GPL", b"SPDX-License-Identifier: GPL-3.0-only\n", mit),
        ("NOTICE.txt", b"SPDX-License-Identifier: Apache-2.0\n", apache),
    ):
        res_v = (
            ImportResourcePayload("SKILL.md", clean_mit_md, mit),
            ImportResourcePayload("LICENSE", clean_mit_lic, mit),
            ImportResourcePayload(bad_fn, bad_bytes, bad_lic),
        )
        c_v = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in res_v)
        r_v = SkillRef("cat-r4-badf", 0, 1, compute_skill_bundle_digest(c_v))
        out_v = validate_import_candidate(
            ImportCandidate(r_v, mit, prov, pub_scope, res_v),
            policy=pol, approval=_pub_appr(r_v, c_v, "ap-badf"), now=now,
        )
        assert out_v.status is ImportStatus.REJECTED, bad_fn
        assert "license_metadata_contradicts_bytes" in out_v.reason_codes, bad_fn

    # INHERITED_PACK contradictions in PROJECT and OWNER fail closed; matching INHERITED_PACK passes PROJECT.
    inh_bad_res = (
        ImportResourcePayload("SKILL.md", b"---\nname: inh\nlicense: Apache-2.0\n---\n", inh_mit),
        ImportResourcePayload("refs/h.md", b"<!-- SPDX-License-Identifier: Apache-2.0 -->\n# H\n", inh_mit),
    )
    c_ib = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in inh_bad_res)
    r_ib = SkillRef("cat-r4-ib", 0, 1, compute_skill_bundle_digest(c_ib))
    for sc, appr_opt in ((proj_scope, None), (owner_scope, _own_appr(r_ib, c_ib, "ap-ib"))):
        out_ib = validate_import_candidate(
            ImportCandidate(r_ib, inh_mit, prov, sc, inh_bad_res),
            policy=pol, approval=appr_opt, now=now,
        )
        assert out_ib.status is ImportStatus.REJECTED
        assert "license_metadata_contradicts_bytes" in out_ib.reason_codes

    inh_ok_res = (
        ImportResourcePayload("SKILL.md", b"---\nname: inh-ok\n---\n# Inherited\n", inh_mit),
        ImportResourcePayload("refs/guide.md", b"# Unannotated\n", inh_mit),
    )
    c_io = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in inh_ok_res)
    r_io = SkillRef("cat-r4-io", 0, 1, compute_skill_bundle_digest(c_io))
    out_io = validate_import_candidate(
        ImportCandidate(r_io, inh_mit, prov, proj_scope, inh_ok_res), policy=pol, now=now
    )
    assert out_io.status is ImportStatus.ACCEPTED and out_io.internal_import_right is RightClassification.ALLOWED

    # 3. Coherent inventory write/load verification & malformed/stale/unlinked/concurrent rejections.
    pub_dir = tmp_path / "r4_pub"
    pub_digs = write_inventory_reports(pub_dir, agency, local, decisions)
    la, ll, ld, ldigs = load_verified_inventory_generation(pub_dir)
    assert ldigs == pub_digs
    assert la["summary"] == agency.summary
    assert ll["summary"] == local.summary
    assert ld["generated_at"] == "2026-12-06T07:42:00Z"

    # Stale decisions report sharing identical generated_at fails write_inventory_reports fail-closed.
    alt_root = tmp_path / "r4_alt"
    (alt_root / "only-one").mkdir(parents=True)
    (alt_root / "only-one" / "SKILL.md").write_text("---\nname: only-one\n---\n", encoding="utf-8")
    _, _, alt_dec = scan_catalogs(
        (SourceRootSpec("alt", CatalogKind.LOCAL_SKILLS, "local_skill", alt_root),),
        generated_at="2026-12-06T07:42:00Z",
    )
    with pytest.raises(BrainError) as exc_stale_dec:
        write_inventory_reports(pub_dir, agency, local, alt_dec)
    assert exc_stale_dec.value.code is ErrorCode.INTEGRITY_FAILURE

    # Non-str generated_at raises INTEGRITY_FAILURE (not TypeError), as does unlinked legacy v1 report.
    bad_dir = tmp_path / "r4_bad_meta"
    write_inventory_reports(bad_dir, agency, local, decisions)
    dec_obj = json.loads((bad_dir / "inventory_decisions_needed_v1.json").read_text(encoding="utf-8"))
    dec_list_ts = dict(dec_obj)
    dec_list_ts["generated_at"] = ["2026-12-06T07:42:00Z"]
    (bad_dir / "inventory_decisions_needed_v1.json").write_text(json.dumps(dec_list_ts), encoding="utf-8")
    with pytest.raises(BrainError) as exc_list_ts:
        verify_inventory_generation(bad_dir)
    assert exc_list_ts.value.code is ErrorCode.INTEGRITY_FAILURE

    legacy_unlinked = dict(dec_obj)
    legacy_sum = dict(dec_obj["summary"])
    legacy_sum.pop("source_report_digests", None)
    legacy_unlinked["summary"] = legacy_sum
    (bad_dir / "inventory_decisions_needed_v1.json").write_text(json.dumps(legacy_unlinked), encoding="utf-8")
    with pytest.raises(BrainError) as exc_legacy:
        verify_inventory_generation(bad_dir)
    assert exc_legacy.value.code is ErrorCode.INTEGRITY_FAILURE

    # Concurrent writers + verified readers serialize cleanly without corruption.
    conc_dir = tmp_path / "r4_conc"
    a2, l2, d2 = scan_catalogs(
        (SourceRootSpec("alt", CatalogKind.LOCAL_SKILLS, "local_skill", alt_root),),
        generated_at="2026-12-06T09:00:00Z",
    )
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [
            pool.submit(write_inventory_reports, conc_dir, *(a2, l2, d2) if i % 2 else (agency, local, decisions))
            for i in range(6)
        ]
        for f in futs:
            f.result(timeout=5.0)
    _, _, _, final_digs = load_verified_inventory_generation(conc_dir)
    assert verify_inventory_generation(conc_dir) == final_digs


def test_r5_scanner_commonmark_legal_files_parity_tamper_and_cross_process_lock(tmp_path: Path) -> None:
    """R5 twins covering scanner/importer legal parsing, parity, tamper checks, and 2-proc lock."""
    # 1. R5-1 & Subagent F1: CommonMark fence/comment/nested-list stripping, versioned filenames,
    #    NOTICE.*.json legal scan, duplicate/list frontmatter, and structured manifest license/licenses.
    r5_root = tmp_path / "r5_catalog"

    # (a) Nested-list dedent: fenced example inside nested list, then real unfenced GPL SPDX after dedent.
    (r5_root / "dedent-gpl").mkdir(parents=True)
    (r5_root / "dedent-gpl" / "SKILL.md").write_text(
        "---\nname: dedent-gpl\n---\n"
        "- outer\n"
        "  - inner\n"
        "    ```text\n"
        "    SPDX-License-Identifier: Apache-2.0\n"
        "    ```\n"
        "- after-dedent\n"
        "SPDX-License-Identifier: GPL-3.0\n",
        encoding="utf-8",
    )

    # (b) Positive & negative twins for HTML comments, blockquote fence depth, and list-tab fences:
    #     - Unclosed backtick fence inside <!-- ... --> cannot eat real SPDX-License-Identifier AFTER -->.
    #     - Blockquote `> ```` ` inside root ` ```` ` and nested `> > ```` ` inside `> ```` ` do not close outer fences.
    #     - Tab-indented fence inside list (`  \t```sh`) expands tab to col 4 (<= list col 2 + 3).
    (r5_root / "comment-unclosed-gpl").mkdir(parents=True)
    (r5_root / "comment-unclosed-gpl" / "SKILL.md").write_text(
        "---\nname: comment-unclosed-gpl\n---\n"
        "<!--\n```\nexample marker inside comment\n-->\n"
        "SPDX-License-Identifier: GPL-3.0\n",
        encoding="utf-8",
    )

    (r5_root / "fenced-mit-v2").mkdir(parents=True)
    (r5_root / "fenced-mit-v2" / "SKILL.md").write_text(
        "---\nname: fenced-mit-v2\nlicense: Complete terms in LICENSEv2\n---\n"
        "<!--\n```\n-->\n"
        "````markdown\n"
        "> ````\n"
        "SPDX-License-Identifier: GPL-3.0\n"
        "````\n"
        "> ````markdown\n"
        "> > ````\n"
        "> SPDX-License-Identifier: GPL-3.0\n"
        "> ````\n"
        "- item\n"
        "  \t```sh\n"
        "  \t# SPDX-License-Identifier: AGPL-3.0\n"
        "  \t```\n",
        encoding="utf-8",
    )
    (r5_root / "fenced-mit-v2" / "LICENSEv2").write_text(
        "MIT License\nPermission is hereby granted, free of charge, ...\n", encoding="utf-8"
    )

    # (c) COPYINGv3 + NOTICE.vendor.json with GPL clause + structured package.json licenses array.
    (r5_root / "copyingv3-skill").mkdir(parents=True)
    (r5_root / "copyingv3-skill" / "SKILL.md").write_text("---\nname: copyingv3-skill\n---\n# Body\n", encoding="utf-8")
    (r5_root / "copyingv3-skill" / "COPYINGv3").write_text("GNU GENERAL PUBLIC LICENSE\nVersion 3\n", encoding="utf-8")

    (r5_root / "notice-json-gpl").mkdir(parents=True)
    (r5_root / "notice-json-gpl" / "SKILL.md").write_text(
        "---\nname: notice-json-gpl\nlicense: MIT\n---\n# Clean\n", encoding="utf-8"
    )
    (r5_root / "notice-json-gpl" / "NOTICE.vendor.json").write_text(
        '{"third_party": "GNU General Public License v3 applies to vendor helper"}', encoding="utf-8"
    )

    (r5_root / "dup-fm").mkdir(parents=True)
    (r5_root / "dup-fm" / "SKILL.md").write_text(
        "---\nname: dup-fm\nlicense: MIT\nlicense: Apache-2.0\n---\n", encoding="utf-8"
    )

    (r5_root / "manifest-arr").mkdir(parents=True)
    (r5_root / "manifest-arr" / "SKILL.md").write_text("---\nname: manifest-arr\n---\n", encoding="utf-8")
    (r5_root / "manifest-arr" / "package.json").write_text(
        '{"name": "manifest-arr", "licenses": [{"type": "MIT"}, {"spdx": "GPL-3.0"}]}', encoding="utf-8"
    )
    (r5_root / "manifest-gpl").mkdir(parents=True)
    (r5_root / "manifest-gpl" / "SKILL.md").write_text("---\nname: manifest-gpl\n---\n", encoding="utf-8")
    (r5_root / "manifest-gpl" / "package.json").write_text(
        '{"name": "manifest-gpl", "license": {"type": "GPL-3.0"}}', encoding="utf-8"
    )

    # (d) R5-2: 0BSD skill + Apache-2.0 bundled asset WITHOUT vs WITH NOTICE-apache.txt (exact parity twin)
    (r5_root / "zbsd-no-notice").mkdir(parents=True)
    (r5_root / "zbsd-no-notice" / "SKILL.md").write_text(
        "---\nname: zbsd-no-notice\nlicense: 0BSD\n---\n", encoding="utf-8"
    )
    (r5_root / "zbsd-no-notice" / "LICENSE").write_text("SPDX-License-Identifier: 0BSD\n", encoding="utf-8")
    (r5_root / "zbsd-no-notice" / "guide.md").write_text(
        "<!-- SPDX-License-Identifier: Apache-2.0 -->\n", encoding="utf-8"
    )

    (r5_root / "zbsd-with-notice").mkdir(parents=True)
    (r5_root / "zbsd-with-notice" / "SKILL.md").write_text(
        "---\nname: zbsd-with-notice\nlicense: 0BSD\n---\n", encoding="utf-8"
    )
    (r5_root / "zbsd-with-notice" / "LICENSE").write_text("SPDX-License-Identifier: 0BSD\n", encoding="utf-8")
    (r5_root / "zbsd-with-notice" / "guide.md").write_text(
        "<!-- SPDX-License-Identifier: Apache-2.0 -->\n", encoding="utf-8"
    )
    (r5_root / "zbsd-with-notice" / "NOTICE-apache.txt").write_text(
        "Apache License, Version 2.0\nLicensed under the Apache License, Version 2.0\n", encoding="utf-8"
    )

    # (e) Subagent F2: 3+ mixed restricted labels order-independent superstring selection
    (r5_root / "multi-res-a").mkdir(parents=True)
    (r5_root / "multi-res-a" / "SKILL.md").write_text(
        "---\nname: multi-res-a\nlicense: [CC-BY-NC-4.0, GPL-3.0, GPL-3.0-or-later]\n---\n", encoding="utf-8"
    )
    (r5_root / "multi-res-b").mkdir(parents=True)
    (r5_root / "multi-res-b" / "SKILL.md").write_text(
        "---\nname: multi-res-b\nlicense: [GPL-3.0-or-later, GPL-3.0, CC-BY-NC-4.0]\n---\n", encoding="utf-8"
    )

    a_r5, local_r5, dec_r5 = scan_catalogs(
        (SourceRootSpec("r5_loc", CatalogKind.LOCAL_SKILLS, "local_skill", r5_root),),
        generated_at="2026-12-06T12:00:00Z",
    )
    by_name = {e.skill_name: e for e in local_r5.entries}
    assert by_name["dedent-gpl"].internal_import_right is RightClassification.RESTRICTED
    assert by_name["dedent-gpl"].skill_license.spdx_or_label == "GPL-3.0"
    assert by_name["comment-unclosed-gpl"].internal_import_right is RightClassification.RESTRICTED
    assert by_name["comment-unclosed-gpl"].skill_license.spdx_or_label == "GPL-3.0"
    assert by_name["fenced-mit-v2"].skill_license.spdx_or_label == "MIT"
    assert by_name["fenced-mit-v2"].internal_import_right is RightClassification.ALLOWED
    assert by_name["copyingv3-skill"].skill_license.spdx_or_label == "GPL-3.0"
    assert by_name["copyingv3-skill"].internal_import_right is RightClassification.RESTRICTED
    assert by_name["notice-json-gpl"].internal_import_right is RightClassification.RESTRICTED
    assert by_name["dup-fm"].skill_license.status is LicenseStatus.CONFLICTING
    assert by_name["dup-fm"].internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED
    assert by_name["manifest-arr"].skill_license.status is LicenseStatus.CONFLICTING
    assert "GPL-3.0" in by_name["manifest-arr"].skill_license.spdx_or_label
    assert by_name["manifest-arr"].internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED
    assert by_name["manifest-gpl"].internal_import_right is RightClassification.RESTRICTED
    assert by_name["zbsd-no-notice"].internal_import_right is RightClassification.ALLOWED
    assert "bundled_resource_requires_license_review" in by_name["zbsd-no-notice"].missing_evidence_gaps
    assert by_name["zbsd-no-notice"].sp6_public_export_eligible is False
    assert by_name["zbsd-with-notice"].internal_import_right is RightClassification.ALLOWED
    assert "bundled_resource_requires_license_review" not in by_name["zbsd-with-notice"].missing_evidence_gaps
    assert by_name["zbsd-with-notice"].sp6_public_export_eligible is True
    assert by_name["multi-res-a"].skill_license.spdx_or_label == by_name["multi-res-b"].skill_license.spdx_or_label

    # bundle_files TOCTOU parity: _detect_skill_license reads supplied bundle_files, not stale disk LICENSE.
    stale_dir = tmp_path / "stale_disk_lic"
    stale_dir.mkdir()
    (stale_dir / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge, ...\n", encoding="utf-8"
    )
    bundle_lic, _ = _detect_skill_license(
        stale_dir,
        SourceRootSpec("r5_loc", CatalogKind.LOCAL_SKILLS, "local_skill", r5_root),
        {},
        "---\nname: stale\n---\n",
        bundle_files=[
            ("SKILL.md", b"---\nname: stale\n---\n", False),
            ("LICENSE", b"GNU GENERAL PUBLIC LICENSE\nVersion 3\n", False),
        ],
    )
    assert bundle_lic.spdx_or_label == "GPL-3.0"

    # Domain importer parity for NOTICE.vendor.json GPL rejection, fenced MIT, and 0BSD+Apache+NOTICE-apache.txt
    now = datetime(2026, 12, 6, 5, 0, tzinfo=UTC)
    pol = CatalogPolicySnapshot(trust_generation=1)
    prov = ProvenanceRecord("local_skills:r5_imp", "local_skill", "upstream:ex/r5@v1", True, "2026-12-06T04:50:00Z")
    pub_scope = ImportTargetScope("owner-1", ScopeKind.PUBLIC, target_registry="public")
    mit_lic = LicenseInfo("MIT", LicenseStatus.VERIFIED, ("license_file:LICENSE",))
    z_lic = LicenseInfo("0BSD", LicenseStatus.VERIFIED, ("license_file:LICENSE",))
    ap_lic = LicenseInfo("Apache-2.0", LicenseStatus.VERIFIED, ("spdx_header:guide.md",))

    bad_notice_res = (
        ImportResourcePayload("SKILL.md", b"---\nname: n\nlicense: MIT\n---\n", mit_lic),
        ImportResourcePayload("LICENSE", b"MIT License\nPermission is hereby granted, free of charge.\n", mit_lic),
        ImportResourcePayload(
            "NOTICE.vendor.json", b'{"notice": "GNU General Public License v3"}',
            LicenseInfo("MIT", LicenseStatus.VERIFIED, ("notice_file:NOTICE.vendor.json",)),
        ),
    )
    bad_digs = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in bad_notice_res)
    bad_ref = SkillRef("s-nj", 0, 1, compute_skill_bundle_digest(bad_digs))
    bad_appr = ImportApproval(
        "appr-nj", ApprovalAction.SKILL_PUBLISH, bad_ref, 1, bad_digs, pub_scope, RiskLevel.HIGH, 1,
        "2026-12-06T06:00:00Z",
    )
    bad_res = validate_import_candidate(
        ImportCandidate(bad_ref, mit_lic, prov, pub_scope, bad_notice_res),
        policy=pol, approval=bad_appr, now=now,
    )
    assert bad_res.status is ImportStatus.REJECTED
    assert "license_metadata_contradicts_bytes" in bad_res.reason_codes

    zbsd_ok_res = (
        ImportResourcePayload("SKILL.md", b"---\nname: ok\nlicense: 0BSD\n---\n", z_lic),
        ImportResourcePayload("LICENSE", b"SPDX-License-Identifier: 0BSD\n", z_lic),
        ImportResourcePayload("guide.md", b"<!-- SPDX-License-Identifier: Apache-2.0 -->\n", ap_lic),
        ImportResourcePayload(
            "NOTICE-apache.txt",
            b"Apache License, Version 2.0\nLicensed under the Apache License, Version 2.0\n",
            ap_lic,
        ),
    )
    zbsd_digs = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in zbsd_ok_res)
    zbsd_ref = SkillRef("s-zbsd", 0, 1, compute_skill_bundle_digest(zbsd_digs))
    zbsd_appr = ImportApproval(
        "appr-zbsd", ApprovalAction.SKILL_PUBLISH, zbsd_ref, 1, zbsd_digs, pub_scope, RiskLevel.HIGH, 1,
        "2026-12-06T06:00:00Z",
    )
    zbsd_out = validate_import_candidate(
        ImportCandidate(zbsd_ref, z_lic, prov, pub_scope, zbsd_ok_res),
        policy=pol, approval=zbsd_appr, now=now,
    )
    assert zbsd_out.status is ImportStatus.ACCEPTED
    assert zbsd_out.redistribution_right is RightClassification.CONDITIONAL

    # 2. Subagent F3: write_inventory_reports rejects swapped/wrong catalog_kind before touching disk.
    empty_out = tmp_path / "wrong_kind_out"
    agency_rep, _, _ = scan_catalogs(
        (SourceRootSpec("r5_ag", CatalogKind.AGENCY_AGENTS, "agency_pack", r5_root),),
        generated_at="2026-12-06T12:00:00Z",
    )
    with pytest.raises(BrainError) as exc_kind:
        write_inventory_reports(empty_out, local_r5, agency_rep, dec_r5)
    assert exc_kind.value.code is ErrorCode.INTEGRITY_FAILURE
    assert not any(empty_out.iterdir()) if empty_out.exists() else True

    # 3. R5-6: Recomputed source_report_digests still fails on mutated entry/summary/decisions.
    tamper_dir = tmp_path / "r5_tamper"
    write_inventory_reports(tamper_dir, a_r5, local_r5, dec_r5)
    dec_path = tamper_dir / "inventory_decisions_needed_v1.json"
    loc_path = tamper_dir / "inventory_local_skills_v1.json"
    orig_loc_bytes = loc_path.read_bytes()
    mut_loc = json.loads(orig_loc_bytes.decode("utf-8"))
    mut_loc["summary"]["total_entries"] = 999
    mut_loc_bytes = (json.dumps(mut_loc, indent=2, sort_keys=True) + "\n").encode("utf-8")
    loc_path.write_bytes(mut_loc_bytes)
    mut_dec = json.loads(dec_path.read_text(encoding="utf-8"))
    mut_dec["summary"]["source_report_digests"]["inventory_local_skills_v1.json"] = digest_bytes(mut_loc_bytes)
    dec_path.write_text(json.dumps(mut_dec, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    with pytest.raises(BrainError) as exc_recomp:
        load_verified_inventory_generation(tamper_dir)
    assert exc_recomp.value.code is ErrorCode.INTEGRITY_FAILURE

    # Clean sibling positive twin passes full entry+summary+decisions check.
    loc_path.write_bytes(orig_loc_bytes)
    orig_dec = dict(mut_dec)
    orig_dec["summary"]["source_report_digests"]["inventory_local_skills_v1.json"] = digest_bytes(orig_loc_bytes)
    dec_path.write_text(json.dumps(orig_dec, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    _, verified_loc_dict, _, _ = load_verified_inventory_generation(tamper_dir)
    assert verified_loc_dict["summary"] == local_r5.summary

    # 4. R5-7: Two real OS subprocesses with DIFFERENT TEMP/TMP + concurrent verified reader thread.
    proc_dir = tmp_path / "r5_proc_lock"
    root_a = tmp_path / "proc_a"
    root_b = tmp_path / "proc_b"
    for rt, nm in ((root_a, "proc-skill-a"), (root_b, "proc-skill-b")):
        (rt / nm).mkdir(parents=True)
        (rt / nm / "SKILL.md").write_text(f"---\nname: {nm}\nlicense: MIT\n---\n", encoding="utf-8")
    child_code = (
        "import sys; from pathlib import Path; sys.path.insert(0, 'scripts'); "
        "from inventory_sp5_catalog import CatalogKind, SourceRootSpec, scan_catalogs, write_inventory_reports; "
        "out, rt, alias, ts = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4]; "
        "a, l, d = scan_catalogs((SourceRootSpec(alias, CatalogKind.LOCAL_SKILLS, 'local_skill', rt),), "
        "generated_at=ts); "
        "write_inventory_reports(out, a, l, d)"
    )
    reader_stop = threading.Event()
    reader_errors: list[str] = []

    def _reader() -> None:
        while not reader_stop.is_set():
            if (proc_dir / "inventory_decisions_needed_v1.json").exists():
                try:
                    load_verified_inventory_generation(proc_dir)
                except Exception as exc:  # noqa: BLE001
                    reader_errors.append(f"{type(exc).__name__}: {exc}")

    rt_thread = threading.Thread(target=_reader, daemon=True)
    rt_thread.start()
    try:
        tmp_1, tmp_2 = tmp_path / "env_tmp_1", tmp_path / "env_tmp_2"
        tmp_1.mkdir()
        tmp_2.mkdir()
        env1 = {**os.environ, "TMP": str(tmp_1), "TEMP": str(tmp_1)}
        env2 = {**os.environ, "TMP": str(tmp_2), "TEMP": str(tmp_2)}
        p1 = subprocess.Popen(
            [sys.executable, "-c", child_code, str(proc_dir), str(root_a), "pa", "2026-12-06T13:01:00Z"],
            env=env1,
        )
        p2 = subprocess.Popen(
            [sys.executable, "-c", child_code, str(proc_dir), str(root_b), "pb", "2026-12-06T13:02:00Z"],
            env=env2,
        )
        assert p1.wait(timeout=15) == 0
        assert p2.wait(timeout=15) == 0
    finally:
        reader_stop.set()
        rt_thread.join(timeout=5)
    assert reader_errors == []
    assert not (proc_dir / ".inventory_sp5_catalog.lock").exists()
    _, final_loc, _, _ = load_verified_inventory_generation(proc_dir)
    final_loc_summary = final_loc["summary"]
    assert isinstance(final_loc_summary, dict)
    assert final_loc_summary["total_entries"] == 1


def test_r6_markdown_html_comment_see_license_and_entry_integrity_twins(tmp_path: Path) -> None:
    """R6 twins covering R6-1 HTML/tab/comment fence parsing, R6-2 pure pointer rules, and R6-4 checks."""
    # 1. R6-1 & adjacent variants: mid-line <!--, info-string <!--, 4-sp indent <!--, <!-- a --> <!--, >\t fence
    r6_pack = tmp_path / "r6_pack"
    r6_pack.mkdir(parents=True)
    for name, body in (
        ("prose-comment-hint", "Use <!-- for comments\n\n```markdown\nSPDX-License-Identifier: MIT\n```\n"),
        ("info-comment-hint", "```markdown <!-- demo\nSPDX-License-Identifier: MIT\n```\n"),
        ("indented-4sp-comment", "    <!--\n```markdown\nSPDX-License-Identifier: MIT\n```\n"),
        ("closed-then-open-comment", "<!-- a --> <!--\n```markdown\nSPDX-License-Identifier: MIT\n```\n"),
    ):
        (r6_pack / name).mkdir()
        (r6_pack / name / "SKILL.md").write_text(f"---\nname: {name}\n---\n{body}", encoding="utf-8")

    (r6_pack / "bq-tab-fence").mkdir()
    (r6_pack / "bq-tab-fence" / "SKILL.md").write_text(
        "---\nname: bq-tab-fence\nlicense: MIT\n---\n>\t```sh\n>\t# SPDX-License-Identifier: GPL-3.0\n>\t```\n",
        encoding="utf-8",
    )
    (r6_pack / "real-block-comment").mkdir()
    (r6_pack / "real-block-comment" / "SKILL.md").write_text(
        "---\nname: real-block-comment\n---\n<!--\n```\n-->\nSPDX-License-Identifier: GPL-3.0\n",
        encoding="utf-8",
    )

    # 2. R6-2: see-license must match pure pointers only; empty quotes fail closed; 256-char cap never crashes
    (r6_pack / "expr-see-license").mkdir()
    (r6_pack / "expr-see-license" / "SKILL.md").write_text(
        "---\nname: expr-see-license\nlicense: Apache-2.0 (see LICENSE)\n---\n", encoding="utf-8"
    )
    (r6_pack / "expr-see-license" / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge.\n", encoding="utf-8"
    )

    (r6_pack / "exception-see-license").mkdir()
    (r6_pack / "exception-see-license" / "SKILL.md").write_text(
        "---\nname: exception-see-license\nlicense: Apache-2.0 WITH LLVM-exception (see LICENSE)\n---\n",
        encoding="utf-8",
    )
    (r6_pack / "exception-see-license" / "LICENSE").write_text(
        "Apache License, Version 2.0\nLicensed under the Apache License, Version 2.0\n", encoding="utf-8"
    )

    (r6_pack / "over-256-spdx").mkdir()
    long_spdx = "\n".join(f"SPDX-License-Identifier: Custom-License-Identifier-Variant-{i:02d}" for i in range(12))
    (r6_pack / "over-256-spdx" / "SKILL.md").write_text(
        f"---\nname: over-256-spdx\n---\n{long_spdx}\n", encoding="utf-8"
    )

    # Enclosing MIT pack tests: Custom (see LICENSE), pointer without local LICENSE*, and empty quotes never inherit MIT
    enc_mit = tmp_path / "r6_enc_mit"
    enc_mit.mkdir()
    (enc_mit / "LICENSE").write_text("MIT License\nPermission is hereby granted, free of charge.\n", encoding="utf-8")
    (enc_mit / "custom-see-pack").mkdir()
    (enc_mit / "custom-see-pack" / "SKILL.md").write_text(
        "---\nname: custom-see-pack\nlicense: Custom-Unapproved (see LICENSE)\n---\n", encoding="utf-8"
    )
    (enc_mit / "ptr-missing-local").mkdir()
    (enc_mit / "ptr-missing-local" / "SKILL.md").write_text(
        "---\nname: ptr-missing-local\nlicense: Complete terms in LICENSE.txt\n---\n", encoding="utf-8"
    )
    (enc_mit / "ptr-has-local").mkdir()
    (enc_mit / "ptr-has-local" / "SKILL.md").write_text(
        "---\nname: ptr-has-local\nlicense: Complete terms in LICENSE.txt\n---\n", encoding="utf-8"
    )
    (enc_mit / "ptr-has-local" / "LICENSE.txt").write_text(
        "Apache License, Version 2.0\nLicensed under the Apache License, Version 2.0\n", encoding="utf-8"
    )
    (enc_mit / "empty-quoted-scalar").mkdir()
    (enc_mit / "empty-quoted-scalar" / "SKILL.md").write_text(
        '---\nname: empty-quoted-scalar\nlicense: ""\n---\n', encoding="utf-8"
    )
    (enc_mit / "empty-list-item").mkdir()
    (enc_mit / "empty-list-item" / "SKILL.md").write_text(
        '---\nname: empty-list-item\nlicense:\n  - ""\n---\n', encoding="utf-8"
    )

    # 3. R6-4(a): NOTICEv2.* matching (GPL rejected; Apache notice satisfies public export)
    (r6_pack / "noticev2-bad").mkdir()
    (r6_pack / "noticev2-bad" / "SKILL.md").write_text("---\nname: noticev2-bad\nlicense: MIT\n---\n", encoding="utf-8")
    (r6_pack / "noticev2-bad" / "NOTICEv2.txt").write_text(
        "GNU GENERAL PUBLIC LICENSE Version 3\n", encoding="utf-8"
    )

    (r6_pack / "noticev2-ok").mkdir()
    (r6_pack / "noticev2-ok" / "SKILL.md").write_text("---\nname: noticev2-ok\nlicense: 0BSD\n---\n", encoding="utf-8")
    (r6_pack / "noticev2-ok" / "LICENSE").write_text("SPDX-License-Identifier: 0BSD\n", encoding="utf-8")
    (r6_pack / "noticev2-ok" / "guide.md").write_text(
        "<!-- SPDX-License-Identifier: Apache-2.0 -->\n", encoding="utf-8"
    )
    (r6_pack / "noticev2-ok" / "NOTICEv2.txt").write_text(
        "Apache License, Version 2.0\nLicensed under the Apache License, Version 2.0\n", encoding="utf-8"
    )

    _, rep_pack, _ = scan_catalogs(
        (SourceRootSpec("r6_p", CatalogKind.LOCAL_SKILLS, "local_skill", r6_pack),),
        generated_at="2026-12-06T14:00:00Z",
    )
    p_map = {e.skill_name: e for e in rep_pack.entries}
    for unk_name in (
        "prose-comment-hint", "info-comment-hint", "indented-4sp-comment", "closed-then-open-comment"
    ):
        assert p_map[unk_name].skill_license.status is LicenseStatus.UNKNOWN, unk_name
        assert p_map[unk_name].internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED, unk_name
    assert p_map["bq-tab-fence"].skill_license.spdx_or_label == "MIT"
    assert p_map["bq-tab-fence"].internal_import_right is RightClassification.ALLOWED
    assert p_map["real-block-comment"].skill_license.spdx_or_label == "GPL-3.0"
    assert p_map["real-block-comment"].internal_import_right is RightClassification.RESTRICTED
    assert p_map["expr-see-license"].skill_license.status is LicenseStatus.CONFLICTING
    assert p_map["exception-see-license"].skill_license.status is LicenseStatus.CONFLICTING
    assert len(p_map["over-256-spdx"].skill_license.spdx_or_label) <= 256
    assert p_map["noticev2-bad"].internal_import_right is RightClassification.RESTRICTED
    assert "bundled_resource_requires_license_review" not in p_map["noticev2-ok"].missing_evidence_gaps
    assert p_map["noticev2-ok"].sp6_public_export_eligible is True

    _, rep_enc, _ = scan_catalogs(
        (SourceRootSpec("r6_e", CatalogKind.LOCAL_SKILLS, "local_skill", enc_mit),),
        generated_at="2026-12-06T14:00:00Z",
    )
    e_map = {e.skill_name: e for e in rep_enc.entries}
    assert e_map["custom-see-pack"].internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED
    assert e_map["custom-see-pack"].skill_license.status is not LicenseStatus.INHERITED_PACK
    assert e_map["ptr-missing-local"].internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED
    assert "missing_referenced_local_license_file" in e_map["ptr-missing-local"].missing_evidence_gaps
    assert e_map["ptr-has-local"].skill_license.spdx_or_label == "Apache-2.0"
    assert e_map["ptr-has-local"].internal_import_right is RightClassification.ALLOWED
    for emp in ("empty-quoted-scalar", "empty-list-item"):
        assert e_map[emp].skill_license.status is LicenseStatus.UNKNOWN, emp
        assert e_map[emp].internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED, emp

    # Importer parity for pointer without local LICENSE* under INHERITED_PACK
    now = datetime(2026, 12, 6, 5, 0, tzinfo=UTC)
    pol = CatalogPolicySnapshot(trust_generation=1)
    prov = ProvenanceRecord("local_skills:r6_imp", "local_skill", "upstream:ex/r6@v1", True, "2026-12-06T04:50:00Z")
    proj = ImportTargetScope("owner-1", ScopeKind.PROJECT, repo_id="r1")
    inh_mit = LicenseInfo("MIT", LicenseStatus.INHERITED_PACK, ("enclosing_license:LICENSE",))
    ptr_res = (
        ImportResourcePayload("SKILL.md", b"---\nname: ptr\nlicense: Complete terms in LICENSE.txt\n---\n", inh_mit),
    )
    ptr_digs = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in ptr_res)
    ptr_out = validate_import_candidate(
        ImportCandidate(SkillRef("s-ptr", 0, 1, compute_skill_bundle_digest(ptr_digs)), inh_mit, prov, proj, ptr_res),
        policy=pol, now=now,
    )
    assert (
        ptr_out.status is ImportStatus.REJECTED
        and "license_metadata_contradicts_bytes" in ptr_out.reason_codes
        and "missing_referenced_local_license_file" in ptr_out.missing_evidence_gaps
    )

    # 4. R6-4(b,c): pre-mkdir failure leaves output_dir absent; mismatched entry.catalog_kind and extra keys fail
    never_dir = tmp_path / "never_created"
    ag_rep, loc_rep, dec_rep = scan_catalogs(
        (SourceRootSpec("r6_p", CatalogKind.LOCAL_SKILLS, "local_skill", r6_pack),),
        generated_at="2026-12-06T14:00:00Z",
    )
    with pytest.raises(BrainError) as exc_pre:
        write_inventory_reports(never_dir, loc_rep, ag_rep, dec_rep)
    assert exc_pre.value.code is ErrorCode.INTEGRITY_FAILURE and not never_dir.exists()

    ag_only_dir = tmp_path / "r6_ag_dir"
    ag_scan, _, _ = scan_catalogs(
        (SourceRootSpec("r6_ag", CatalogKind.AGENCY_AGENTS, "agency_pack", enc_mit),),
        generated_at="2026-12-06T14:00:00Z",
    )
    # Build matching decisions for ag_scan (with wrong entry catalog_kind injected via file tamper + digest recompute)
    good_dir = tmp_path / "r6_good_pub"
    ag0, loc0, dec0 = scan_catalogs(
        (
            SourceRootSpec("r6_ag", CatalogKind.AGENCY_AGENTS, "agency_pack", enc_mit),
            SourceRootSpec("r6_p", CatalogKind.LOCAL_SKILLS, "local_skill", r6_pack),
        ),
        generated_at="2026-12-06T14:00:00Z",
    )
    write_inventory_reports(good_dir, ag0, loc0, dec0)
    _ = ag_only_dir, ag_scan

    ag_path = good_dir / "inventory_agency_agents_v1.json"
    dec_path = good_dir / "inventory_decisions_needed_v1.json"
    orig_ag_bytes = ag_path.read_bytes()
    orig_dec_bytes = dec_path.read_bytes()

    # Case A: swap entry catalog_kind inside agency file to local_skills and update digest link
    ag_swapped = json.loads(orig_ag_bytes.decode("utf-8"))
    ag_swapped["entries"][0]["catalog_kind"] = "local_skills"
    swapped_bytes = (json.dumps(ag_swapped, indent=2, sort_keys=True) + "\n").encode("utf-8")
    ag_path.write_bytes(swapped_bytes)
    dec_swapped = json.loads(orig_dec_bytes.decode("utf-8"))
    dec_swapped["summary"]["source_report_digests"]["inventory_agency_agents_v1.json"] = digest_bytes(swapped_bytes)
    dec_path.write_bytes((json.dumps(dec_swapped, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    with pytest.raises(BrainError) as exc_kind_entry:
        load_verified_inventory_generation(good_dir)
    assert exc_kind_entry.value.code is ErrorCode.INTEGRITY_FAILURE

    # Case B: inject extra unknown key on entry dict with recomputed digest
    ag_extra = json.loads(orig_ag_bytes.decode("utf-8"))
    ag_extra["entries"][0]["rogue_extra"] = True
    extra_bytes = (json.dumps(ag_extra, indent=2, sort_keys=True) + "\n").encode("utf-8")
    ag_path.write_bytes(extra_bytes)
    dec_extra = json.loads(orig_dec_bytes.decode("utf-8"))
    dec_extra["summary"]["source_report_digests"]["inventory_agency_agents_v1.json"] = digest_bytes(extra_bytes)
    dec_path.write_bytes((json.dumps(dec_extra, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    with pytest.raises(BrainError) as exc_extra_key:
        load_verified_inventory_generation(good_dir)
    assert exc_extra_key.value.code is ErrorCode.INTEGRITY_FAILURE

    # Positive twin: restore unmodified files and verified load passes
    ag_path.write_bytes(orig_ag_bytes)
    dec_path.write_bytes(orig_dec_bytes)
    la, _, _, _ = load_verified_inventory_generation(good_dir)
    assert la["summary"] == ag0.summary


def test_r7_commonmark_tabs_container_comments_bounds_and_report_validation(tmp_path: Path) -> None:
    """R7 twins covering R7-1, R7-2, R7-3, R7-5, and R7-6."""
    # 1. R7-1: tab list markers, 5-space code list item, container-bound <!--, and <!--> / <!--->
    r7_pack = tmp_path / "r7_pack"
    r7_pack.mkdir()
    for nm, body in (
        ("tab-bullet", "-\t```sh\n\tSPDX-License-Identifier: MIT\n\t```\n"),
        ("tab-ordered", "1.\t```sh\n\tSPDX-License-Identifier: MIT\n\t```\n"),
        ("space-tab-bullet", "* \t```sh\n\tSPDX-License-Identifier: MIT\n\t```\n"),
        ("bq-comment-blank", "> <!-- comment\n\n```markdown\nSPDX-License-Identifier: MIT\n```\n"),
        ("bq-comment-exit", "> <!-- unclosed\n```markdown\nSPDX-License-Identifier: MIT\n```\n"),
        ("list-comment-dedent", "- <!-- comment\n\n```markdown\nSPDX-License-Identifier: MIT\n```\n"),
        ("abrupt-comment-3", "<!-->\n```markdown\nSPDX-License-Identifier: MIT\n```\n"),
        ("abrupt-comment-4", "<!--->\n```markdown\nSPDX-License-Identifier: MIT\n```\n"),
    ):
        (r7_pack / nm).mkdir()
        (r7_pack / nm / "SKILL.md").write_text(f"---\nname: {nm}\n---\n{body}", encoding="utf-8")

    (r7_pack / "five-sp-list").mkdir()
    (r7_pack / "five-sp-list" / "SKILL.md").write_text(
        "---\nname: five-sp-list\n---\n-     ```sh\n      SPDX-License-Identifier: MIT\n",
        encoding="utf-8",
    )
    (r7_pack / "bq-multiline-gpl").mkdir()
    (r7_pack / "bq-multiline-gpl" / "SKILL.md").write_text(
        "---\nname: bq-multiline-gpl\n---\n> <!--\n> ```\n> -->\n> SPDX-License-Identifier: GPL-3.0\n",
        encoding="utf-8",
    )

    # 2. R7-2: single 277-char SPDX, conflicting MIT + 277-char SPDX, and valid 245-char NOTICE path
    oversized = "Custom-" + ("A" * 270)
    (r7_pack / "single-oversized").mkdir()
    (r7_pack / "single-oversized" / "SKILL.md").write_text(
        f"---\nname: single-oversized\n---\nSPDX-License-Identifier: {oversized}\n", encoding="utf-8"
    )
    (r7_pack / "conflict-oversized").mkdir()
    (r7_pack / "conflict-oversized" / "SKILL.md").write_text(
        f"---\nname: conflict-oversized\nlicense: MIT\n---\nSPDX-License-Identifier: {oversized}\n",
        encoding="utf-8",
    )
    (r7_pack / "long-notice-path").mkdir()
    (r7_pack / "long-notice-path" / "SKILL.md").write_text(
        "---\nname: long-notice-path\nlicense: MIT\n---\n", encoding="utf-8"
    )
    (r7_pack / "long-notice-path" / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge.\n", encoding="utf-8"
    )
    nested_dir = r7_pack / "long-notice-path" / ("a/" * 115)
    nested_dir.mkdir(parents=True)
    (nested_dir / "NOTICE.txt").write_text("Custom attribution block without SPDX\n", encoding="utf-8")

    # 3. R7-3: see-license pointer + package.json/list/body SPDX without LICENSE* + bare `license:` scalar
    (r7_pack / "ptr-with-pkg").mkdir()
    (r7_pack / "ptr-with-pkg" / "SKILL.md").write_text(
        "---\nname: ptr-with-pkg\nlicense: Complete terms in LICENSE.txt\n---\n", encoding="utf-8"
    )
    (r7_pack / "ptr-with-pkg" / "package.json").write_text('{"license": "MIT"}', encoding="utf-8")

    (r7_pack / "ptr-with-list").mkdir()
    (r7_pack / "ptr-with-list" / "SKILL.md").write_text(
        "---\nname: ptr-with-list\nlicense: [MIT, Complete terms in LICENSE.txt]\n---\n", encoding="utf-8"
    )
    (r7_pack / "ptr-with-body").mkdir()
    (r7_pack / "ptr-with-body" / "SKILL.md").write_text(
        "---\nname: ptr-with-body\nlicense: Complete terms in LICENSE.txt\n---\nSPDX-License-Identifier: MIT\n",
        encoding="utf-8",
    )

    enc_mit = tmp_path / "r7_enc_mit"
    enc_mit.mkdir()
    (enc_mit / "LICENSE").write_text("MIT License\nPermission is hereby granted, free of charge.\n", encoding="utf-8")
    (enc_mit / "bare-empty-lic").mkdir()
    (enc_mit / "bare-empty-lic" / "SKILL.md").write_text(
        "---\nname: bare-empty-lic\nlicense:\nauthor: alice\n---\n", encoding="utf-8"
    )

    _, rep7, dec7 = scan_catalogs(
        (SourceRootSpec("r7_p", CatalogKind.LOCAL_SKILLS, "local_skill", r7_pack),),
        generated_at="2026-12-06T18:00:00Z",
    )
    m7 = {e.skill_name: e for e in rep7.entries}
    for nm in (
        "tab-bullet", "tab-ordered", "space-tab-bullet",
        "bq-comment-blank", "bq-comment-exit", "list-comment-dedent",
        "abrupt-comment-3", "abrupt-comment-4",
    ):
        assert m7[nm].skill_license.status is LicenseStatus.UNKNOWN, nm
        assert m7[nm].internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED, nm
    assert m7["five-sp-list"].skill_license.spdx_or_label == "MIT"
    assert m7["bq-multiline-gpl"].skill_license.spdx_or_label == "GPL-3.0"
    assert m7["bq-multiline-gpl"].internal_import_right is RightClassification.RESTRICTED

    assert len(m7["single-oversized"].skill_license.spdx_or_label) <= 256
    assert m7["single-oversized"].skill_license.status is LicenseStatus.UNKNOWN
    assert m7["conflict-oversized"].skill_license.status is LicenseStatus.CONFLICTING
    assert len(m7["conflict-oversized"].skill_license.spdx_or_label) <= 256
    assert all(len(c) <= 256 for c in m7["conflict-oversized"].skill_license.conflicts)
    lnp = next(b for b in m7["long-notice-path"].bundled_resources if b.rel_path.endswith("NOTICE.txt"))
    assert all(len(s) <= 256 for s in lnp.license_info.evidence_sources)

    for ptr_nm in ("ptr-with-pkg", "ptr-with-list", "ptr-with-body"):
        assert m7[ptr_nm].internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED, ptr_nm
        assert "missing_referenced_local_license_file" in m7[ptr_nm].missing_evidence_gaps, ptr_nm

    _, rep_enc7, _ = scan_catalogs(
        (SourceRootSpec("r7_e", CatalogKind.LOCAL_SKILLS, "local_skill", enc_mit),),
        generated_at="2026-12-06T18:00:00Z",
    )
    bare_ent = rep_enc7.entries[0]
    assert bare_ent.skill_license.status is LicenseStatus.UNKNOWN
    assert bare_ent.internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED

    # Importer parity for ptr + package.json MIT without root LICENSE*
    now = datetime(2026, 12, 6, 18, 0, tzinfo=UTC)
    pol = CatalogPolicySnapshot(trust_generation=1)
    prov = ProvenanceRecord("local_skills:r7_imp", "local_skill", "upstream:ex/r7@v1", True, "2026-12-06T17:50:00Z")
    proj = ImportTargetScope("owner-1", ScopeKind.PROJECT, repo_id="r1")
    mit_v = LicenseInfo("MIT", LicenseStatus.VERIFIED, ("manifest:package.json",))
    pkg_res = (
        ImportResourcePayload("SKILL.md", b"---\nname: ptr-pkg\nlicense: Complete terms in LICENSE.txt\n---\n", mit_v),
        ImportResourcePayload("package.json", b'{"license": "MIT"}', mit_v),
    )
    pkg_digs = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in pkg_res)
    pkg_out = validate_import_candidate(
        ImportCandidate(SkillRef("s-ptr-pkg", 0, 1, compute_skill_bundle_digest(pkg_digs)), mit_v, prov, proj, pkg_res),
        policy=pol, now=now,
    )
    assert (
        pkg_out.status is ImportStatus.REJECTED
        and "missing_referenced_local_license_file" in pkg_out.missing_evidence_gaps
    )

    # 4. R7-5 & R7-6: pre-write summary/entry catalog_kind check + top-level key rejection on load
    ag_r7, loc_r7, dec_r7 = scan_catalogs(
        (
            SourceRootSpec("r7_ag", CatalogKind.AGENCY_AGENTS, "agency_pack", enc_mit),
            SourceRootSpec("r7_p", CatalogKind.LOCAL_SKILLS, "local_skill", r7_pack),
        ),
        generated_at="2026-12-06T18:00:00Z",
    )
    for bad_ag, bad_loc in (
        (replace(ag_r7, summary={"total_entries": 999}), loc_r7),
        (replace(ag_r7, entries=(loc_r7.entries[0],)), loc_r7),
    ):
        no_dir = tmp_path / "r7_never_dir"
        with pytest.raises(BrainError) as exc_pre:
            write_inventory_reports(no_dir, bad_ag, bad_loc, dec_r7)
        assert exc_pre.value.code is ErrorCode.INTEGRITY_FAILURE and not no_dir.exists()

    pub7 = tmp_path / "r7_pub_top"
    write_inventory_reports(pub7, ag_r7, loc_r7, dec_r7)
    ag7_p = pub7 / "inventory_agency_agents_v1.json"
    dec7_p = pub7 / "inventory_decisions_needed_v1.json"
    orig_ag7 = ag7_p.read_bytes()
    orig_dec7 = dec7_p.read_bytes()
    mut_top = json.loads(orig_ag7.decode("utf-8"))
    mut_top["rogue_top"] = 1
    mut_top_bytes = (json.dumps(mut_top, indent=2, sort_keys=True) + "\n").encode("utf-8")
    ag7_p.write_bytes(mut_top_bytes)
    dec_mut_top = json.loads(orig_dec7.decode("utf-8"))
    dec_mut_top["summary"]["source_report_digests"]["inventory_agency_agents_v1.json"] = digest_bytes(mut_top_bytes)
    dec7_p.write_bytes((json.dumps(dec_mut_top, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    with pytest.raises(BrainError) as exc_top:
        load_verified_inventory_generation(pub7)
    assert exc_top.value.code is ErrorCode.INTEGRITY_FAILURE
    _ = rep7, dec7


def test_r8_commonmark_blockquote_tab_columns_and_nested_containers(tmp_path: Path) -> None:
    """R8-1 positive/negative twins for unified CommonMark tab-stop & container stack parsing."""
    r8_pack = tmp_path / "r8_pack"
    r8_pack.mkdir()

    # Positive twins (fenced MIT stripped -> LicenseStatus.UNKNOWN / UNKNOWN_FAIL_CLOSED)
    fenced_cases = (
        ("bq-sp-tab", "> \t```sh\n> \tSPDX-License-Identifier: MIT\n> \t```\n"),
        ("sp1-bq-sp-tab", " > \t```sh\n > \tSPDX-License-Identifier: MIT\n > \t```\n"),
        ("sp3-bq-sp-tab", "   > \t```sh\n   > \tSPDX-License-Identifier: MIT\n   > \t```\n"),
        ("bq-sp2-tab", ">  \t```sh\n>  \tSPDX-License-Identifier: MIT\n>  \t```\n"),
        ("bq-sp-tab-tilde", "> \t~~~sh\n> \tSPDX-License-Identifier: MIT\n> \t~~~\n"),
        ("bq2-sp2-tab", ">  > \t```sh\n>  > \tSPDX-License-Identifier: MIT\n>  > \t```\n"),
        ("bq-list-tab", "> -\t```sh\n> \tSPDX-License-Identifier: MIT\n> \t```\n"),
        ("list-bq-fence", "- > ```sh\n  > SPDX-License-Identifier: MIT\n  > ```\n"),
        ("nested-list-fence", "- - ```sh\n    SPDX-License-Identifier: MIT\n    ```\n"),
        ("bq-list-bq-fence", "> - > ```sh\n>   > SPDX-License-Identifier: MIT\n>   > ```\n"),
        ("ordered-empty-fence", "10.\n    ```sh\n    SPDX-License-Identifier: MIT\n    ```\n"),
    )
    for nm, body in fenced_cases:
        (r8_pack / nm).mkdir()
        (r8_pack / nm / "SKILL.md").write_text(f"---\nname: {nm}\n---\n{body}", encoding="utf-8")

    # Negative twins (non-fence / closed-fence / HTML-comment-protected GPL kept -> GPL-3.0 / RESTRICTED)
    unprotected_gpl_cases = (
        ("bq-tab-comment-gpl", "> \t<!--\n> ```\n> -->\n> SPDX-License-Identifier: GPL-3.0\n"),
        ("bq-tab-close-gpl", "> ```sh\n> SPDX-License-Identifier: MIT\n> \t```\n> SPDX-License-Identifier: GPL-3.0\n"),
        ("nested-bq-tab-4sp", ">\t>\t  ```sh\n>\t>\t  SPDX-License-Identifier: GPL-3.0\n"),
        ("sp2-bq-tab-4sp", "  > \t```sh\n  > \tSPDX-License-Identifier: GPL-3.0\n"),
        ("bq2-sp-tab-4sp", "> > \t```sh\n> > \tSPDX-License-Identifier: GPL-3.0\n"),
        ("bq-list-tab-short", ">  - ```sh\n> \tSPDX-License-Identifier: GPL-3.0\n> \t```\n"),
        ("bq-list-tab-ws3", "> -\t  ```sh\n>   SPDX-License-Identifier: GPL-3.0\n>   ```\n"),
        ("pre-block-gpl", "<pre>\n```sh\n</pre>\nSPDX-License-Identifier: GPL-3.0\n"),
        ("ordered-2blank-gpl", "10.\n\n    ```sh\n    SPDX-License-Identifier: GPL-3.0\n"),
    )
    for nm, body in unprotected_gpl_cases:
        (r8_pack / nm).mkdir()
        (r8_pack / nm / "SKILL.md").write_text(f"---\nname: {nm}\n---\n{body}", encoding="utf-8")

    _, rep8, _ = scan_catalogs(
        (SourceRootSpec("r8_p", CatalogKind.LOCAL_SKILLS, "local_skill", r8_pack),),
        generated_at="2026-12-06T21:40:00Z",
    )
    m8 = {e.skill_name: e for e in rep8.entries}
    for nm, _ in fenced_cases:
        assert m8[nm].skill_license.status is LicenseStatus.UNKNOWN, nm
        assert m8[nm].internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED, nm
    for nm, _ in unprotected_gpl_cases:
        assert m8[nm].skill_license.spdx_or_label == "GPL-3.0", nm
        assert m8[nm].internal_import_right is RightClassification.RESTRICTED, nm

    # Importer parity check (claimed MIT overridden by copyleft outside > \t<!-- comment)
    now = datetime(2026, 12, 6, 21, 40, tzinfo=UTC)
    pol = CatalogPolicySnapshot(trust_generation=1)
    prov = ProvenanceRecord("local_skills:r8_imp", "local_skill", "upstream:ex/r8@v1", True, "2026-12-06T21:30:00Z")
    proj = ImportTargetScope("owner-1", ScopeKind.PROJECT, repo_id="r1")
    mit_v = LicenseInfo("MIT", LicenseStatus.VERIFIED, ("frontmatter:license",))
    imp_res = (
        ImportResourcePayload(
            "SKILL.md",
            b"---\nname: r8-imp\nlicense: MIT\n---\n> \t<!--\n> ```\n> -->\n> SPDX-License-Identifier: GPL-3.0\n",
            mit_v,
        ),
    )
    imp_digs = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in imp_res)
    imp_out = validate_import_candidate(
        ImportCandidate(SkillRef("s-r8-imp", 0, 1, compute_skill_bundle_digest(imp_digs)), mit_v, prov, proj, imp_res),
        policy=pol, now=now,
    )
    assert imp_out.status is ImportStatus.REJECTED
    assert {
        "restricted_or_proprietary_license",
        "license_metadata_contradicts_bytes",
    }.issubset(imp_out.reason_codes)


def test_r9_commonmark_dos_duplicate_manifests_notice_parity_and_closed_decisions(tmp_path: Path) -> None:
    """R9 positive/negative twins for markdown-it-py CommonMark, duplicate manifests, notice parity, and schema."""
    r9_pack = tmp_path / "r9_pack"
    r9_pack.mkdir()

    # 1. R9-1, R9-2, Codex #1, #2: Setext =/--, lazy ordered lists, nested bq>list, link-ref-def, 01., Type 7 HTML, \x0b
    unprotected_gpl = (
        (
            "setext-eq",
            "Heading\n=======\n2. ```sh\n   SPDX-License-Identifier: MIT\n   ```\n\nSPDX-License-Identifier: GPL-3.0\n",
        ),
        (
            "setext-dash2",
            "Heading\n--\n2. ```sh\n   SPDX-License-Identifier: MIT\n   ```\n\nSPDX-License-Identifier: GPL-3.0\n",
        ),
        (
            "lazy-ordered",
            "1. foo\nlazy\n2. ```sh\n   SPDX-License-Identifier: MIT\n   ```\n\nSPDX-License-Identifier: GPL-3.0\n",
        ),
        ("nested-bq-list", "> -\tfirst\n\tsecond\n>  \t~~~sh\n > <!-->\nSPDX-License-Identifier: GPL-3.0\n"),
        (
            "link-ref-def",
            "[mit]: https://example.com\n2. ```sh\n   SPDX-License-Identifier: MIT\n   ```\n\n"
            "SPDX-License-Identifier: GPL-3.0\n",
        ),
        ("html-type7-svg", "<svg>\n```sh\nSPDX-License-Identifier: GPL-3.0\n```\n"),
        ("html-type7-pre", "</pre>\n```sh\nSPDX-License-Identifier: GPL-3.0\n```\n"),
        (
            "vtab-shift",
            "hello\x0bworld\n```sh\nSPDX-License-Identifier: MIT\n```\n\nSPDX-License-Identifier: GPL-3.0\n",
        ),
    )
    for nm, body in unprotected_gpl:
        (r9_pack / nm).mkdir()
        (r9_pack / nm / "SKILL.md").write_text(f"---\nname: {nm}\n---\n{body}", encoding="utf-8")

    fenced_only = (
        ("zero-one-list", "foo\n01. ```sh\n    SPDX-License-Identifier: MIT\n    ```\n"),
        ("prose-svg-type7", "prose\n<svg>\n```sh\nSPDX-License-Identifier: MIT\n```\n"),
    )
    for nm, body in fenced_only:
        (r9_pack / nm).mkdir()
        (r9_pack / nm / "SKILL.md").write_text(f"---\nname: {nm}\n---\n{body}", encoding="utf-8")

    # Bounded O(N) scan under 20k repeated list markers
    (r9_pack / "deep-nested-lists").mkdir()
    (r9_pack / "deep-nested-lists" / "SKILL.md").write_text(
        "---\nname: deep-nested-lists\n---\n" + ("- " * 20000) + "SPDX-License-Identifier: GPL-3.0\n",
        encoding="utf-8",
    )

    # 2. Codex #3: Duplicate JSON keys & explicit null across package.json and importer
    for nm, raw_json in (
        ("dup-gpl-mit", '{"license": "GPL-3.0", "license": "MIT"}'),
        ("dup-mit-gpl", '{"license": "MIT", "license": "GPL-3.0"}'),
        ("dup-nested", '{"license": {"type": "GPL-3.0", "type": "MIT"}}'),
        ("dup-agpl-gpl", '{"license": "AGPL-3.0", "license": "GPL-3.0"}'),
        ("null-lic", '{"license": null}'),
        ("lic-vs-lics", '{"license": "MIT", "licenses": ["GPL-3.0"]}'),
    ):
        (r9_pack / nm).mkdir()
        (r9_pack / nm / "SKILL.md").write_text(f"---\nname: {nm}\n---\n", encoding="utf-8")
        (r9_pack / nm / "package.json").write_text(raw_json, encoding="utf-8")

    # 3. Codex #4: NOTICE-only coverage for skill license clears missing_full_license_text_file matching importer
    (r9_pack / "notice-only-mit").mkdir()
    (r9_pack / "notice-only-mit" / "SKILL.md").write_text(
        "---\nname: notice-only-mit\nlicense: MIT\n---\n", encoding="utf-8"
    )
    (r9_pack / "notice-only-mit" / "NOTICE").write_text(
        "MIT License\nPermission is hereby granted, free of charge.\n", encoding="utf-8"
    )

    t0 = time.perf_counter()
    ag_r9, rep9, dec9 = scan_catalogs(
        (SourceRootSpec("r9_p", CatalogKind.LOCAL_SKILLS, "local_skill", r9_pack),),
        generated_at="2026-12-06T22:00:00Z",
    )
    elapsed_s = time.perf_counter() - t0
    assert elapsed_s < 5.0
    m9 = {e.skill_name: e for e in rep9.entries}
    for nm, _ in unprotected_gpl:
        assert m9[nm].skill_license.spdx_or_label == "GPL-3.0", nm
        assert m9[nm].internal_import_right is RightClassification.RESTRICTED, nm
    for nm, _ in fenced_only:
        assert m9[nm].skill_license.status is LicenseStatus.UNKNOWN, nm
        assert m9[nm].internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED, nm
    assert m9["deep-nested-lists"].skill_license.spdx_or_label == "GPL-3.0"
    assert m9["deep-nested-lists"].internal_import_right is RightClassification.RESTRICTED

    for nm in ("dup-gpl-mit", "dup-mit-gpl", "dup-nested", "lic-vs-lics"):
        ent = m9[nm]
        assert ent.skill_license.status is LicenseStatus.CONFLICTING, nm
        assert "GPL-3.0" in ent.skill_license.spdx_or_label, nm
        assert ent.internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED, nm
        assert "skill_license_conflict" in ent.missing_evidence_gaps, nm
        assert ent.sp6_public_export_eligible is False, nm
    assert m9["dup-agpl-gpl"].skill_license.status is LicenseStatus.RESTRICTED
    assert m9["dup-agpl-gpl"].internal_import_right is RightClassification.RESTRICTED
    assert m9["null-lic"].skill_license.status is LicenseStatus.UNKNOWN
    assert m9["null-lic"].internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED

    nom = m9["notice-only-mit"]
    assert "missing_full_license_text_file" not in nom.missing_evidence_gaps
    assert nom.needs_decision is False and nom.sp6_public_export_eligible is True

    # Order-independent restricted label parity
    assert (
        _format_restricted_labels(("GPL-3.0", "GPL-3.0-or-later"))
        == _format_restricted_labels(("GPL-3.0-or-later", "GPL-3.0"))
        == "GPL-3.0-or-later"
    )

    # Importer parity for duplicate JSON keys & public NOTICE-only
    now = datetime(2026, 12, 6, 22, 0, tzinfo=UTC)
    pol = CatalogPolicySnapshot(trust_generation=1)
    prov = ProvenanceRecord("local_skills:r9_imp", "local_skill", "upstream:ex/r9@v1", True, "2026-12-06T21:50:00Z")
    proj = ImportTargetScope("owner-1", ScopeKind.PROJECT, repo_id="r1")
    mit_v = LicenseInfo("MIT", LicenseStatus.VERIFIED, ("manifest:package.json",))
    dup_res = (
        ImportResourcePayload("SKILL.md", b"---\nname: dup\nlicense: MIT\n---\n", mit_v),
        ImportResourcePayload("package.json", b'{"license": "GPL-3.0", "license": "MIT"}', mit_v),
    )
    dup_digs = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in dup_res)
    dup_out = validate_import_candidate(
        ImportCandidate(SkillRef("s-dup", 0, 1, compute_skill_bundle_digest(dup_digs)), mit_v, prov, proj, dup_res),
        policy=pol, now=now,
    )
    assert dup_out.status is ImportStatus.REJECTED and "restricted_or_proprietary_license" in dup_out.reason_codes

    # 4. Codex #5: _validate_coherent_reports rejects extra dec summary key, explicit None digest link, bool-as-int
    enc_dir = tmp_path / "r9_ag"
    enc_dir.mkdir()
    (enc_dir / "s1").mkdir()
    (enc_dir / "s1" / "SKILL.md").write_text("---\nname: ag-s1\n---\n", encoding="utf-8")
    ag_clean, _, dec_clean = scan_catalogs(
        (
            SourceRootSpec("r9_ag", CatalogKind.AGENCY_AGENTS, "agency_pack", enc_dir),
            SourceRootSpec("r9_p", CatalogKind.LOCAL_SKILLS, "local_skill", r9_pack),
        ),
        generated_at="2026-12-06T22:00:00Z",
    )
    bad_extra_sum = replace(dec_clean, summary={**dict(dec_clean.summary), "rogue_key": 1})
    bad_none_dig = replace(dec_clean, summary={**dict(dec_clean.summary), "source_report_digests": None})
    bad_bool_int = replace(dec_clean, summary={**dict(dec_clean.summary), "total_decision_items": True})
    for bad_dec in (bad_extra_sum, bad_none_dig, bad_bool_int):
        no_out = tmp_path / "never_r9"
        with pytest.raises(BrainError) as exc_coh:
            write_inventory_reports(no_out, ag_clean, rep9, bad_dec)
        assert exc_coh.value.code is ErrorCode.INTEGRITY_FAILURE and not no_out.exists()
    _ = ag_r9, dec9


def test_r10_tildes_nesting_frontmatter_manifests_scripts_and_loader_hardening(tmp_path: Path) -> None:
    """R10 twins for tilde fences, maxNesting, frontmatter, manifests, SKILL scripts, and duplicate JSON keys."""
    # 1. Codex F1 & Subagent F4: Valid tilde fences (~~~text~demo) and ~~~foo~~~ never leak permissive MIT,
    # while ambiguous ~~~foo~~~ with GPL-3.0 still fails closed as RESTRICTED.
    assert extract_spdx_headers("~~~text~demo\nSPDX-License-Identifier: MIT\n~~~\n", is_markdown=True) == []
    assert extract_spdx_headers("~~~foo~~~\nSPDX-License-Identifier: MIT\n~~~\n", is_markdown=True) == []
    assert extract_spdx_headers("~~~foo~~~\n<!-- SPDX-License-Identifier: GPL-3.0-only -->\n", is_markdown=True) == [
        "GPL-3.0-only"
    ]

    r10_pack = tmp_path / "r10_pack"
    r10_pack.mkdir()
    for nm, body in (
        ("tilde-attr-mit", "~~~text~demo\nSPDX-License-Identifier: MIT\n~~~\n"),
        ("tilde-ambig-mit", "~~~foo~~~\nSPDX-License-Identifier: MIT\n~~~\n"),
        (
            "nest-list-10",
            ("- " * 10) + "```text\n" + ("  " * 10) + "SPDX-License-Identifier: MIT\n" + ("  " * 10) + "```\n",
        ),
        (
            "nest-bq-20",
            ("> " * 20) + "```text\n" + ("> " * 20) + "SPDX-License-Identifier: MIT\n" + ("> " * 20) + "```\n",
        ),
        ("over-limit-70", ("- " * 70) + "```text\nSPDX-License-Identifier: MIT\n```\n"),
    ):
        (r10_pack / nm).mkdir()
        (r10_pack / nm / "SKILL.md").write_text(f"---\nname: {nm}\n---\n{body}", encoding="utf-8")

    # Subagent F1 positive twin: normal nested fenced GPL + unfenced MIT stays VERIFIED/MIT
    (r10_pack / "nest-pos").mkdir()
    (r10_pack / "nest-pos" / "SKILL.md").write_text(
        "---\nname: nest-pos\n---\n> - ```text\n>   SPDX-License-Identifier: GPL-3.0\n>   ```\n\n"
        "SPDX-License-Identifier: MIT\n",
        encoding="utf-8",
    )

    # Subagent F2: YAML frontmatter unclosed fence cannot swallow body GPL-3.0; frontmatter MIT example cannot promote.
    (r10_pack / "fm-fence-gpl").mkdir()
    (r10_pack / "fm-fence-gpl" / "SKILL.md").write_text(
        "---\nname: fm-fence-gpl\nexample: |\n  ```sh\n  demo\n---\nSPDX-License-Identifier: GPL-3.0-only\n",
        encoding="utf-8",
    )
    (r10_pack / "fm-fence-pos").mkdir()
    (r10_pack / "fm-fence-pos" / "SKILL.md").write_text(
        "---\nname: fm-fence-pos\nlicense: MIT\nexample: |\n  ```sh\n  demo\n---\n# Clean body\n",
        encoding="utf-8",
    )
    (r10_pack / "fm-fence-pos" / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge.\n", encoding="utf-8"
    )
    (r10_pack / "fm-smuggle-mit").mkdir()
    (r10_pack / "fm-smuggle-mit" / "SKILL.md").write_text(
        "---\nname: fm-smuggle-mit\nexample: |\n  ```sh\n  SPDX-License-Identifier: MIT\n  ```\n---\n",
        encoding="utf-8",
    )

    # Codex F2 & Subagent F3: JSON manifest nested "licenses" key and deep nesting
    (r10_pack / "manifest-nested-licenses").mkdir()
    (r10_pack / "manifest-nested-licenses" / "SKILL.md").write_text(
        "---\nname: manifest-nested-licenses\n---\n", encoding="utf-8"
    )
    (r10_pack / "manifest-nested-licenses" / "package.json").write_text(
        '{"license": {"licenses": ["MIT", "GPL-3.0-only"]}}', encoding="utf-8"
    )
    (r10_pack / "manifest-licenses-pos").mkdir()
    (r10_pack / "manifest-licenses-pos" / "SKILL.md").write_text(
        "---\nname: manifest-licenses-pos\n---\n", encoding="utf-8"
    )
    (r10_pack / "manifest-licenses-pos" / "package.json").write_text(
        '{"license": {"licenses": ["MIT"]}}', encoding="utf-8"
    )
    (r10_pack / "manifest-licenses-pos" / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge.\n", encoding="utf-8"
    )
    deep_json = ('{"license": ' + ("[" * 1200) + '["MIT", "GPL-3.0-only"]' + ("]" * 1200) + "}").encode("utf-8")
    assert extract_manifest_license_values(deep_json) == ("MIT", "GPL-3.0-only")
    very_deep_json = ('{"license": ' + ("[" * 50000) + '"MIT"' + ("]" * 50000) + "}").encode("utf-8")
    assert extract_manifest_license_values(very_deep_json) == (UNRECOGNIZED_LABEL,)

    # Codex F3: SKILL.md with shebang sets has_scripts and has_executables
    (r10_pack / "skill-shebang").mkdir()
    (r10_pack / "skill-shebang" / "SKILL.md").write_text(
        "#!/usr/bin/env bash\n---\nname: skill-shebang\n---\n", encoding="utf-8"
    )

    ag_r10, rep_r10, dec_r10 = scan_catalogs(
        (SourceRootSpec("r10_p", CatalogKind.LOCAL_SKILLS, "local_skill", r10_pack),),
        generated_at="2026-12-06T22:30:00Z",
    )
    m10 = {e.skill_name: e for e in rep_r10.entries}
    for nm in ("tilde-attr-mit", "tilde-ambig-mit", "nest-list-10", "nest-bq-20", "over-limit-70", "fm-smuggle-mit"):
        assert m10[nm].skill_license.status is LicenseStatus.UNKNOWN, nm
        assert m10[nm].internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED, nm
        assert m10[nm].sp6_public_export_eligible is False, nm
    assert m10["nest-pos"].skill_license.status is LicenseStatus.VERIFIED
    assert m10["nest-pos"].skill_license.spdx_or_label == "MIT"
    assert m10["fm-fence-gpl"].skill_license.spdx_or_label == "GPL-3.0-only"
    assert m10["fm-fence-gpl"].internal_import_right is RightClassification.RESTRICTED
    assert m10["fm-fence-pos"].skill_license.status is LicenseStatus.VERIFIED
    assert m10["fm-fence-pos"].sp6_public_export_eligible is True
    assert m10["manifest-nested-licenses"].skill_license.status is LicenseStatus.CONFLICTING
    assert "GPL-3.0-only" in m10["manifest-nested-licenses"].skill_license.spdx_or_label
    assert m10["manifest-licenses-pos"].skill_license.status is LicenseStatus.VERIFIED
    assert m10["manifest-licenses-pos"].internal_import_right is RightClassification.ALLOWED
    assert extract_manifest_license_values(b'{"license": {"licenses": ["MIT"]}}') == ("MIT",)
    assert m10["skill-shebang"].has_scripts is True and m10["skill-shebang"].has_executables is True
    assert m10["fm-fence-pos"].has_scripts is False and m10["fm-fence-pos"].has_executables is False

    # Importer parity: tilde-attr-mit, over-limit-70, fm-fence-gpl fail closed; NOTICE-only PUBLIC accepts.
    now = datetime(2026, 12, 6, 22, 30, tzinfo=UTC)
    pol = CatalogPolicySnapshot(trust_generation=1)
    prov = ProvenanceRecord("local_skills:r10", "local_skill", "upstream:ex/r10@v1", True, "2026-12-06T22:00:00Z")
    proj = ImportTargetScope("owner-1", ScopeKind.PROJECT, repo_id="r1")
    pub = ImportTargetScope("owner-1", ScopeKind.PUBLIC, target_registry="public-skill-registry")
    mit_v = LicenseInfo("MIT", LicenseStatus.VERIFIED, ("skill_md_spdx",))
    for bad_id, md_bytes in (
        ("r10-tilde", b"---\nname: r10-tilde\n---\n~~~text~demo\nSPDX-License-Identifier: MIT\n~~~\n"),
        ("r10-deep", b"---\nname: r10-deep\n---\n" + (b"- " * 70) + b"```text\nSPDX-License-Identifier: MIT\n```\n"),
        ("r10-fm-gpl", b"---\nname: r10-fm\nexample: |\n  ```sh\n  demo\n---\nSPDX-License-Identifier: GPL-3.0-only\n"),
    ):
        res_t = (ImportResourcePayload("SKILL.md", md_bytes, mit_v),)
        dig_t = compute_skill_bundle_digest((ResourceDigest("SKILL.md", res_t[0].actual_digest()),))
        cand_bad = ImportCandidate(SkillRef(bad_id, 0, 1, dig_t), mit_v, prov, proj, res_t)
        out_t = validate_import_candidate(cand_bad, policy=pol, now=now)
        assert out_t.status is ImportStatus.REJECTED, bad_id

    # Codex F10: Importer positive twin for NOTICE-only ScopeKind.PUBLIC (pending_approval -> accepted)
    notice_lic = LicenseInfo("MIT", LicenseStatus.VERIFIED, ("notice_file:NOTICE",))
    notice_only_res = (
        ImportResourcePayload("SKILL.md", b"---\nname: r10-pub-notice\nlicense: MIT\n---\n", mit_v),
        ImportResourcePayload("NOTICE", b"MIT License\nPermission is hereby granted, free of charge.\n", notice_lic),
    )
    no_digs = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in notice_only_res)
    no_ref = SkillRef("r10-pub-notice", 0, 1, compute_skill_bundle_digest(no_digs))
    cand_pub = ImportCandidate(no_ref, mit_v, prov, pub, notice_only_res)
    out_pending = validate_import_candidate(cand_pub, policy=pol, now=now)
    assert out_pending.status is ImportStatus.PENDING_APPROVAL
    assert out_pending.redistribution_right is RightClassification.CONDITIONAL
    assert "missing_full_license_text_file" not in out_pending.missing_evidence_gaps
    pub_appr = ImportApproval(
        approval_id="appr-pub-notice", action=ApprovalAction.SKILL_PUBLISH, skill_ref=no_ref, revision=1,
        all_resource_digests=no_digs, target_scope=pub, risk_level=out_pending.risk_level, trust_generation=1,
        expires_at="2026-12-07T22:25:00Z",
    )
    out_acc = validate_import_candidate(cand_pub, policy=pol, approval=pub_appr, now=now)
    assert out_acc.status is ImportStatus.ACCEPTED and out_acc.redistribution_right is RightClassification.CONDITIONAL

    # Codex F9 & F10: duplicate JSON key in inventory report rejected; bool True rejected even against count == 1.
    one_dir = tmp_path / "r10_one"
    one_dir.mkdir()
    (one_dir / "s_one").mkdir()
    (one_dir / "s_one" / "SKILL.md").write_text("---\nname: s_one\n---\n", encoding="utf-8")
    ag_1, loc_1, dec_1 = scan_catalogs(
        (SourceRootSpec("r10_1", CatalogKind.LOCAL_SKILLS, "local_skill", one_dir),),
        generated_at="2026-12-06T22:30:00Z",
    )
    assert dec_1.summary["total_decision_items"] == 1
    bad_true_eq_1 = replace(dec_1, summary={**dict(dec_1.summary), "total_decision_items": True})
    with pytest.raises(BrainError) as exc_b1:
        write_inventory_reports(tmp_path / "never_bool1", ag_1, loc_1, bad_true_eq_1)
    assert exc_b1.value.code is ErrorCode.INTEGRITY_FAILURE

    out_dup = tmp_path / "r10_dup_load"
    write_inventory_reports(out_dup, ag_r10, rep_r10, dec_r10)
    loaded_ag, loaded_loc, loaded_dec, loaded_digs = load_verified_inventory_generation(out_dup)
    assert loaded_ag["entries"] == [e.to_dict() for e in ag_r10.entries]
    assert loaded_loc["entries"] == [e.to_dict() for e in rep_r10.entries]
    assert loaded_dec["decisions"] == [d.to_dict() for d in dec_r10.decisions]
    expected_digs = {
        fn: digest_bytes((out_dup / fn).read_bytes())
        for fn in (
            "inventory_agency_agents_v1.json",
            "inventory_local_skills_v1.json",
            "inventory_decisions_needed_v1.json",
        )
    }
    assert loaded_digs == expected_digs
    loc_file = out_dup / "inventory_local_skills_v1.json"
    raw_txt = loc_file.read_text(encoding="utf-8")
    loc_file.write_text(raw_txt.replace('"entries":', '"entries": [], "entries":', 1), encoding="utf-8")
    with pytest.raises(BrainError) as exc_dup:
        load_verified_inventory_generation(out_dup)
    assert exc_dup.value.code is ErrorCode.INTEGRITY_FAILURE and "duplicate JSON key" in str(exc_dup.value)
    nested_objs = ('{"schema_version": 1, "entries": ' + ('{"k": ' * 15000) + "1" + ("}" * 15000) + "}")
    loc_file.write_text(nested_objs, encoding="utf-8")
    with pytest.raises(BrainError) as exc_rec:
        load_verified_inventory_generation(out_dup)
    assert (
        exc_rec.value.code is ErrorCode.INTEGRITY_FAILURE
        and "corrupt or truncated inventory report" in str(exc_rec.value)
    )

    # Subagent F1 O(N) linear bound check: 8x deeper list markers remain bounded cleanly well below 1s.
    t_5k = time.perf_counter()
    s5k = "---\nname: s5k\n---\n" + ("- " * 5000) + "SPDX-License-Identifier: GPL-3.0\n"
    assert extract_spdx_headers(s5k, is_markdown=True) == ["GPL-3.0"]
    dt_5k = time.perf_counter() - t_5k
    t_40k = time.perf_counter()
    s40k = "---\nname: s40k\n---\n" + ("- " * 40000) + "SPDX-License-Identifier: GPL-3.0\n"
    assert extract_spdx_headers(s40k, is_markdown=True) == ["GPL-3.0"]
    assert (time.perf_counter() - t_40k) < max(0.5, dt_5k * 20.0)


def test_r11_catalog_license_json_and_path_hardening(tmp_path: Path) -> None:
    # R11-1: Degraded Markdown body paths still detect restricted acronyms & proprietary phrases.
    tilde_gpl = "---\nname: r11-tilde-gpl\nlicense: MIT\n---\n~~~foo~~~\nGPL-3.0-only\n"
    tilde_arr = "---\nname: r11-tilde-arr\nlicense: MIT\n---\n~~~foo~~~\nAll rights reserved\n"
    deep_prop = "---\nname: r11-deep-prop\nlicense: MIT\n---\n" + ("- " * 70) + "Proprietary\n"
    assert "GPL-3.0" in extract_markdown_body_restricted_labels(tilde_gpl)
    assert "proprietary" in [x.lower() for x in extract_markdown_body_restricted_labels(tilde_arr)]
    assert "Proprietary" in [x for x in extract_markdown_body_restricted_labels(deep_prop)]
    safe_fenced = "---\nname: r11-fenced-ok\nlicense: MIT\n---\n```text\nGPL-3.0-only\nAll rights reserved\n```\n"
    assert extract_markdown_body_restricted_labels(safe_fenced) == []

    r11_pack = tmp_path / "r11_pack"
    r11_pack.mkdir()
    for sname, content, with_lic in (
        ("tilde-gpl", tilde_gpl, True),
        ("tilde-arr", tilde_arr, True),
        ("deep-prop", deep_prop, True),
        ("tilde-gpl-pure", "---\nname: r12-tilde-gpl-pure\n---\n~~~foo~~~\nGPL-3.0-only\n", False),
        ("tilde-arr-pure", "---\nname: r12-tilde-arr-pure\n---\n~~~foo~~~\nAll rights reserved\n", False),
        ("deep-prop-pure", "---\nname: r12-deep-prop-pure\n---\n" + ("- " * 70) + "Proprietary\n", False),
        ("fenced-clean", safe_fenced + "SPDX-License-Identifier: MIT\n", True),
        (
            "fenced-spdx-deep-prop",
            "---\nname: fenced-spdx-deep-prop\n---\n```text\nSPDX-License-Identifier: MIT\n```\n"
            + ("- " * 70)
            + "Proprietary\n",
            False,
        ),
        (
            "real-bad-spdx-deep-prop",
            "---\nname: real-bad-spdx-deep-prop\n---\nSPDX-License-Identifier: CustomBad\n"
            + ("- " * 70)
            + "Proprietary\n",
            False,
        ),
    ):
        (r11_pack / sname).mkdir()
        (r11_pack / sname / "SKILL.md").write_text(content, encoding="utf-8")
        if with_lic:
            (r11_pack / sname / "LICENSE").write_text(
                "MIT License\nPermission is hereby granted, free of charge.\n", encoding="utf-8"
            )
    (r11_pack / "asset-tilde-gpl").mkdir()
    (r11_pack / "asset-tilde-gpl" / "SKILL.md").write_text(
        "---\nname: asset-tilde-gpl\nlicense: MIT\n---\nSPDX-License-Identifier: MIT\n", encoding="utf-8"
    )
    (r11_pack / "asset-tilde-gpl" / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge.\n", encoding="utf-8"
    )
    (r11_pack / "asset-tilde-gpl" / "references").mkdir()
    (r11_pack / "asset-tilde-gpl" / "references" / "guide.md").write_text(
        "~~~foo~~~\nAll rights reserved\nGPL-3.0-only\n", encoding="utf-8"
    )

    # R11-7: Host paths in frontmatter / names are scrubbed in entries and decisions; clean names pass intact.
    (r11_pack / "win-leak").mkdir()
    (r11_pack / "win-leak" / "SKILL.md").write_text(
        "---\nname: C:\\Users\\alice\\secret-skill\nversion: /home/alice/v1.0\n---\n", encoding="utf-8"
    )
    (r11_pack / "clean-name").mkdir()
    (r11_pack / "clean-name" / "SKILL.md").write_text(
        "---\nname: clean-skill-v1\nversion: 1.2.3\n---\n", encoding="utf-8"
    )

    # R11-8 / R12-5: Frontmatter-only BOM/CRLF/trailing-spaces (no LICENSE fallback) + empty/unclosed checks.
    for edge_dir, raw_bytes in (
        ("edge-bom", b"\xef\xbb\xbf---\nname: fm-bom-only\nversion: 2.0.1\nlicense: MIT\n---\n"),
        ("edge-crlf", b"---\r\nname: fm-crlf-only\r\nversion: 2.0.2\r\nlicense: MIT\r\n---\r\n"),
        ("edge-spaces", b"---   \nname: fm-spaces-only\nversion: 2.0.3\nlicense: MIT\n---   \n"),
        ("edge-empty", b"---\n---\n"),
        ("edge-unclosed", b"---\nname: fm-unclosed-ignored\nlicense: MIT\n"),
    ):
        (r11_pack / edge_dir).mkdir()
        (r11_pack / edge_dir / "SKILL.md").write_bytes(raw_bytes)

    _, r11_rep, r11_dec = scan_catalogs(
        (SourceRootSpec("r11_p", CatalogKind.LOCAL_SKILLS, "local_skill", r11_pack),),
        generated_at="2026-12-06T22:55:00Z",
    )
    by_rel = {e.portable_source_id.split(":", 1)[1]: e for e in r11_rep.entries}
    for blocked_key, exp_rest in (("tilde-gpl", "GPL-3.0"), ("tilde-arr", "Proprietary"), ("deep-prop", "Proprietary")):
        blk_e = by_rel[blocked_key]
        assert blk_e.skill_license.status is LicenseStatus.CONFLICTING, blocked_key
        assert blk_e.skill_license.spdx_or_label == f"MIT / {exp_rest} (conflict)", blocked_key
        assert blk_e.skill_license.evidence_sources == (
            "license_file:LICENSE",
            "skill_frontmatter",
            "skill_md_clause",
        ), blocked_key
        assert blk_e.skill_license.conflicts == (
            "license_file:LICENSE:MIT",
            "skill_frontmatter:MIT",
            f"skill_md_clause:{exp_rest}",
        ), blocked_key
        assert blk_e.skill_license.obligations == (), blocked_key
        assert blk_e.internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED, blocked_key
        assert blk_e.redistribution_right is RightClassification.UNKNOWN_FAIL_CLOSED, blocked_key
        assert blk_e.missing_evidence_gaps == ("skill_license_conflict",), blocked_key
    for pure_key, exp_rest in (
        ("tilde-gpl-pure", "GPL-3.0"),
        ("tilde-arr-pure", "Proprietary"),
        ("deep-prop-pure", "Proprietary"),
    ):
        pe = by_rel[pure_key]
        assert pe.skill_license.status is LicenseStatus.RESTRICTED, pure_key
        assert pe.skill_license.spdx_or_label == exp_rest, pure_key
        assert pe.skill_license.evidence_sources == ("skill_md_clause",), pure_key
        assert pe.skill_license.conflicts == (), pure_key
        assert pe.skill_license.obligations == (), pure_key
        assert pe.internal_import_right is RightClassification.RESTRICTED, pure_key
        assert pe.redistribution_right is RightClassification.RESTRICTED, pure_key
        assert pe.missing_evidence_gaps == ("restricted_or_proprietary_license",), pure_key
    fspdx_e = by_rel["fenced-spdx-deep-prop"]
    assert fspdx_e.skill_license.status is LicenseStatus.RESTRICTED
    assert fspdx_e.skill_license.spdx_or_label == "Proprietary"
    assert fspdx_e.skill_license.evidence_sources == ("skill_md_clause",)
    assert fspdx_e.skill_license.conflicts == ()
    assert fspdx_e.skill_license.obligations == ()
    assert fspdx_e.internal_import_right is RightClassification.RESTRICTED
    assert fspdx_e.redistribution_right is RightClassification.RESTRICTED
    assert fspdx_e.missing_evidence_gaps == ("restricted_or_proprietary_license",)
    rspdx_e = by_rel["real-bad-spdx-deep-prop"]
    assert rspdx_e.skill_license.status is LicenseStatus.CONFLICTING
    assert rspdx_e.skill_license.spdx_or_label == "Proprietary / unrecognized (conflict)"
    assert rspdx_e.skill_license.evidence_sources == ("skill_md_clause", "skill_md_spdx_unrecognized")
    assert rspdx_e.skill_license.conflicts == (
        "skill_md_clause:Proprietary",
        "skill_md_spdx_unrecognized:unrecognized",
    )
    assert rspdx_e.skill_license.obligations == ()
    assert rspdx_e.internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED
    assert rspdx_e.redistribution_right is RightClassification.UNKNOWN_FAIL_CLOSED
    assert rspdx_e.missing_evidence_gaps == ("unrecognized_license_file_text", "skill_license_conflict")
    asset_e = by_rel["asset-tilde-gpl"]
    assert asset_e.skill_license == LicenseInfo(
        "MIT",
        LicenseStatus.VERIFIED,
        ("license_file:LICENSE", "skill_frontmatter", "skill_md_spdx"),
        (),
        ("preserve_license_and_notice",),
    )
    assert len(asset_e.bundled_resources) == 2
    asset_res = {r.rel_path: r for r in asset_e.bundled_resources}
    assert set(asset_res) == {"LICENSE", "references/guide.md"}
    assert asset_res["LICENSE"].license_info == LicenseInfo(
        "MIT",
        LicenseStatus.VERIFIED,
        ("resource_file:LICENSE",),
        (),
        ("preserve_license_and_notice",),
    )
    assert asset_res["references/guide.md"].license_info == LicenseInfo(
        "GPL-3.0 / Proprietary",
        LicenseStatus.RESTRICTED,
        ("license_clause:references/guide.md",),
        (),
        (),
    )
    assert asset_e.missing_evidence_gaps == ("bundled_resource_license_restricted",)
    assert asset_e.internal_import_right is RightClassification.RESTRICTED
    assert asset_e.redistribution_right is RightClassification.RESTRICTED
    assert asset_e.sp6_public_export_eligible is False
    fclean_e = by_rel["fenced-clean"]
    assert fclean_e.skill_license == LicenseInfo(
        "MIT",
        LicenseStatus.VERIFIED,
        ("license_file:LICENSE", "skill_frontmatter", "skill_md_spdx"),
        (),
        ("preserve_license_and_notice",),
    )
    assert len(fclean_e.bundled_resources) == 1
    assert fclean_e.bundled_resources[0].rel_path == "LICENSE"
    assert fclean_e.bundled_resources[0].license_info == LicenseInfo(
        "MIT",
        LicenseStatus.VERIFIED,
        ("resource_file:LICENSE",),
        (),
        ("preserve_license_and_notice",),
    )
    assert fclean_e.internal_import_right is RightClassification.ALLOWED
    assert fclean_e.redistribution_right is RightClassification.CONDITIONAL
    assert fclean_e.missing_evidence_gaps == ()
    assert fclean_e.sp6_public_export_eligible is True

    # Importer parity for R11-1 degraded Markdown (tilde-gpl, deep-prop, bundled guide.md)
    now_11 = datetime(2026, 12, 6, 22, 55, tzinfo=UTC)
    pol_11 = CatalogPolicySnapshot(trust_generation=1)
    prov_11 = ProvenanceRecord("local_skills:r11", "local_skill", "upstream:ex/r11@v1", True, "2026-12-06T22:50:00Z")
    proj_11 = ImportTargetScope("owner-1", ScopeKind.PROJECT, repo_id="r1")
    mit_v11 = LicenseInfo("MIT", LicenseStatus.VERIFIED, ("skill_md_spdx",))
    for imp_id, res_tuple in (
        ("r11-imp-tilde", (ImportResourcePayload("SKILL.md", tilde_gpl.encode("utf-8"), mit_v11),)),
        ("r11-imp-deep", (ImportResourcePayload("SKILL.md", deep_prop.encode("utf-8"), mit_v11),)),
        (
            "r11-imp-asset",
            (
                ImportResourcePayload("SKILL.md", b"---\nname: ok\n---\nSPDX-License-Identifier: MIT\n", mit_v11),
                ImportResourcePayload("references/guide.md", b"~~~foo~~~\nGPL-3.0-only\n", mit_v11),
            ),
        ),
    ):
        dig_tuple = tuple(ResourceDigest(r.rel_path, r.actual_digest()) for r in res_tuple)
        cand_11 = ImportCandidate(
            SkillRef(imp_id, 0, 1, compute_skill_bundle_digest(dig_tuple)), mit_v11, prov_11, proj_11, res_tuple
        )
        res_imp = validate_import_candidate(cand_11, policy=pol_11, now=now_11)
        assert res_imp.status is ImportStatus.REJECTED, imp_id
        assert res_imp.internal_import_right is RightClassification.RESTRICTED, imp_id
        assert res_imp.redistribution_right is RightClassification.RESTRICTED, imp_id

    leak_e = by_rel["win-leak"]
    assert "C:\\" not in leak_e.skill_name and "alice" not in leak_e.skill_name
    assert leak_e.version is None
    for dec_item in r11_dec.decisions:
        assert "C:\\" not in dec_item.subject_name and "/home/" not in dec_item.subject_name
    clean_e = by_rel["clean-name"]
    assert clean_e.skill_name == "clean-skill-v1" and clean_e.version == "1.2.3"

    # Direct domain __post_init__ & syntax-based filter reject Windows, UNC (\\ & //), POSIX, and file:// paths.
    sample_dec = r11_dec.decisions[0]
    guide_digest = digest_bytes(b"doc")

    def _assert_host_paths_rejected(bp: str, *, prose_embed: bool = True) -> None:
        assert contains_host_path(bp) is True, bp
        iso_licenses = (
            ("spdx_or_label", LicenseInfo(bp, LicenseStatus.UNKNOWN, ("bundle_doc",))),
            ("evidence_sources", LicenseInfo("MIT", LicenseStatus.VERIFIED, (bp,))),
            ("conflicts", LicenseInfo("MIT", LicenseStatus.CONFLICTING, ("bundle_doc",), conflicts=(bp,))),
            ("obligations", LicenseInfo("MIT", LicenseStatus.VERIFIED, ("bundle_doc",), obligations=(bp,))),
        )
        for fld_name, bad_lic in iso_licenses:
            with pytest.raises(BrainError) as exc_br:
                BundledResourceSpec("references/guide.md", guide_digest, 3, bad_lic)
            assert exc_br.value.code is ErrorCode.INVALID_INPUT, (fld_name, bp)
        checks: list[Callable[[], object]] = [
            lambda: replace(clean_e, entry_id=bp),
            lambda: replace(clean_e, skill_name=bp),
            lambda: replace(clean_e, version=bp),
            lambda: replace(clean_e, portable_source_id=bp),
            lambda: replace(clean_e, source_origin=bp),
            lambda: replace(clean_e, missing_evidence_gaps=(bp,)),
            lambda: replace(sample_dec, decision_id=bp),
            lambda: replace(sample_dec, subject_name=bp),
            lambda: replace(sample_dec, proposed_action=bp),
            lambda: CatalogInventoryReport(
                CATALOG_SCHEMA_VERSION, CatalogKind.LOCAL_SKILLS, "2026-12-06T22:55:00Z", {"root": bp}, {}, ()
            ),
            lambda: CatalogInventoryReport(
                CATALOG_SCHEMA_VERSION, CatalogKind.LOCAL_SKILLS, "2026-12-06T22:55:00Z", {"n": {"k": bp}}, {}, ()
            ),
            lambda: CatalogInventoryReport(
                CATALOG_SCHEMA_VERSION, CatalogKind.LOCAL_SKILLS, "2026-12-06T22:55:00Z", {"n": {bp: "ok"}}, {}, ()
            ),
            lambda: CatalogInventoryReport(
                CATALOG_SCHEMA_VERSION, CatalogKind.LOCAL_SKILLS, "2026-12-06T22:55:00Z", {"items": [bp]}, {}, ()
            ),
            lambda: CatalogInventoryReport(
                CATALOG_SCHEMA_VERSION, CatalogKind.LOCAL_SKILLS, "2026-12-06T22:55:00Z", {}, {"note": bp}, ()
            ),
            lambda: CatalogInventoryReport(
                CATALOG_SCHEMA_VERSION, CatalogKind.LOCAL_SKILLS, "2026-12-06T22:55:00Z", {}, {"n": {bp: 1}}, ()
            ),
            lambda: DecisionsNeededReport(CATALOG_SCHEMA_VERSION, "2026-12-06T22:55:00Z", False, {"note": bp}, ()),
            lambda: DecisionsNeededReport(
                CATALOG_SCHEMA_VERSION, "2026-12-06T22:55:00Z", False, {"n": {"k": bp}}, ()
            ),
            lambda: DecisionsNeededReport(CATALOG_SCHEMA_VERSION, "2026-12-06T22:55:00Z", False, {"n": {bp: 1}}, ()),
            lambda: DecisionsNeededReport(
                CATALOG_SCHEMA_VERSION, "2026-12-06T22:55:00Z", False, {"items": [bp]}, ()
            ),
        ]
        if prose_embed:
            checks.append(lambda: replace(sample_dec, proposed_action=f"See {bp}"))
        for fn in checks:
            with pytest.raises(BrainError) as exc_ie:
                fn()
            assert exc_ie.value.code is ErrorCode.INVALID_INPUT, bp

    # Isolate BundledResourceSpec.rel_path contains_host_path guard with input accepted by normalize_bundle_rel_path.
    assert normalize_bundle_rel_path("foo(/Users/alice)/guide.md") == "foo(/Users/alice)/guide.md"
    with pytest.raises(BrainError) as exc_rel:
        BundledResourceSpec(
            "foo(/Users/alice)/guide.md",
            guide_digest,
            3,
            LicenseInfo("MIT", LicenseStatus.VERIFIED, ("bundle_doc",)),
        )
    assert exc_rel.value.code is ErrorCode.INVALID_INPUT
    assert "host path prohibited in bundled resource metadata" in str(exc_rel.value)

    for bad_path in (
        "C:\\Users\\alice\\skill",
        "\\Users\\alice\\skill",
        "\\",
        "[\\Users\\alice\\skill]",
        "\\Program Files (x86)\\Vendor\\tool.ini",
        "foo\\Users\\bar",
        "\\a/b",
        "\\\\srv\\share\\priv",
        "//srv/share/priv",
        "/home/alice/x",
        "/workspaces/team/project",
        "[/etc/passwd]",
        "[/etc]",
        "/[foo]",
        "/(bar)",
        "`/workspaces/team/project`",
        "</etc/passwd>",
        "~/secret/skill",
        "/usr/local/bin/tool",
        "/資料/技能",
        "/用户/用户",
        "/@team/secret",
        "/$HOME/secret",
        "/~user/secret",
        '"/ my folder"',
        "(/ my folder)",
        "[/ my folder]",
        "</ my folder>",
        "`/ my folder`",
        'path=/ my folder/file',
        "(https://example.org)/ my folder/file",
        "https://example.org/repo)/ my folder/file",
        '"/ my folder/file"',
        "(/ my folder/file)",
        "</ my folder/file>",
        "foo(/Users/alice)",
        "file:///etc/passwd",
        "https:///etc/passwd",
        "https://[not-ipv6]/repo",
        "https://example.org|/etc/passwd",
        "İ https://example.org|/etc/passwd",
        "https://example.org^/etc/passwd",
        "'https://example.org/repo'/etc/passwd",
        "https://example.org/foo(/Users/alice",
        "https://example.org/C:\\Users\\alice",
        "See https://ex.org/org//repo and /workspaces/team",
        "See https://[2001:db8::1]/repo and /資料/技能",
        "local_skills:D:\\secret",
        "https://example.org(/local)",
        "https://example.org:8443(/local)",
        "https://example.org[/local]",
        "https://example.org:\u00b2/repo",
        "https://[::1]:\u00b2/repo",
        "https://example.org:\u0661\u0662/etc/passwd",
        "https://[::1]:\u0661\u0662/etc/passwd",
        "https://example.org:0/repo",
        "https://example.org:080/repo",
        "https://example.org:65536/repo",
        "https://example.org / my folder/file",
        "https://example.org / my folder",
        "https://example.org:8443 / my folder/file",
        "https://example.org:8443 / my folder",
        "https://[2001:db8::1]/repo / my folder/file",
        "https://[2001:db8::1]:8443/repo / my folder",
        "https://example.org   /   my folder",
        "See https://example.org / my folder/file",
        "(https://example.org) / my folder/file",
        "[https://example.org] / my folder",
        "a / / b",
    ):
        _assert_host_paths_rejected(bad_path)
        for pv_args in (
            (bad_path, "local_skill", "upstream:ex/ok@v1"),
            ("local_skills:ok", bad_path, "upstream:ex/ok@v1"),
            ("local_skills:ok", "local_skill", bad_path),
        ):
            with pytest.raises(BrainError) as exc_pv:
                ProvenanceRecord(pv_args[0], pv_args[1], pv_args[2], True, "2026-12-06T22:50:00Z")
            assert exc_pv.value.code is ErrorCode.UNSAFE_PATH, bad_path

    # Oversized port (>4300 digits), NUL-after-URL, and newline-slash reject cleanly without ValueError.
    assert contains_host_path("https://example.org:" + ("9" * 5000) + "/repo") is True
    assert contains_host_path("https://example.org\x00/etc/passwd") is True
    assert contains_host_path("a\n/ etc/passwd") is True
    assert contains_host_path("a\n / etc/passwd") is True

    # Bare "/", " / ", trailing-slash tokens, and bare space-prefixed POSIX roots fail closed cleanly.
    for bare_root in ("/", " / ", "https://example.org / ", "a / ", "a /", "/ my folder", "/ my folder/file"):
        _assert_host_paths_rejected(bare_root, prose_embed=False)
        for pv_args in (
            (bare_root, "local_skill", "upstream:ex/ok@v1"),
            ("local_skills:ok", bare_root, "upstream:ex/ok@v1"),
            ("local_skills:ok", "local_skill", bare_root),
        ):
            with pytest.raises(BrainError) as exc_sp:
                ProvenanceRecord(pv_args[0], pv_args[1], pv_args[2], True, "2026-12-06T22:50:00Z")
            assert exc_sp.value.code is ErrorCode.UNSAFE_PATH, bare_root

    # Long (>64 char) URL + POSIX path also fails contains_host_path, OriginRef UNSAFE_PATH, and Entry INVALID_INPUT.
    long_mix = "See https://example.org/org//repo/releases and /workspaces/team/project"
    _assert_host_paths_rejected(long_mix)
    with pytest.raises(BrainError) as exc_lm:
        ProvenanceRecord("local_skills:ok", "local_skill", long_mix, True, "2026-12-06T22:50:00Z")
    assert exc_lm.value.code is ErrorCode.UNSAFE_PATH

    # Linear O(N) performance guarantees across adversarial whitespace and parenthesis inputs (R15-2).
    for is_bad, s_20, s_100 in (
        (True, '"/ ' + (" " * 20_000) + "x", '"/ ' + (" " * 100_000) + "x"),
        (False, "a / " + (" " * 20_000) + "x", "a / " + (" " * 100_000) + "x"),
        (True, "https://example.org/(" * 800, "https://example.org/(" * 4_000),
        (
            False,
            "https://example.org/" + ("(" * 50) + ("a" * 20_000) + (")" * 50),
            "https://example.org/" + ("(" * 50) + ("a" * 100_000) + (")" * 50),
        ),
    ):
        t0 = time.perf_counter()
        assert contains_host_path(s_20) is is_bad
        dt20 = time.perf_counter() - t0
        t1 = time.perf_counter()
        assert contains_host_path(s_100) is is_bad
        assert (time.perf_counter() - t1) < max(0.5, dt20 * 12.0)

    t_rep_start = time.perf_counter()
    with pytest.raises(BrainError) as exc_redos_rep:
        CatalogInventoryReport(
            CATALOG_SCHEMA_VERSION, CatalogKind.LOCAL_SKILLS, "2026-12-06T22:55:00Z",
            {"note": '"/ ' + (" " * 16_000) + "x"}, {}, (),
        )
    assert exc_redos_rep.value.code is ErrorCode.INVALID_INPUT
    assert (time.perf_counter() - t_rep_start) < 0.5

    # Positive twins: RFC 3986 HTTP/HTTPS URLs (IPv6, userinfo, trailing dot, nested parens, //) & license slashes.
    for safe_val in (
        "https://example.org/org//repo/releases",
        "https://github.com/users/alice/repo",
        "(https://example.org/org//repo/releases)",
        "[https://example.org/org//repo/releases]",
        "[https://example.org]",
        "[https://[2001:db8::1]]",
        "[https://[2001:db8::1]:8443]",
        "upstream:https://example.org/org//repo/releases",
        "İ https://example.org/org//repo/releases",
        "https://[2001:db8::1]/repo",
        "https://[2001:db8::1]:8443/org//repo",
        "https://example.org:1/repo",
        "https://example.org:65535/repo",
        "https://user@[2001:db8::1]:8443/org//repo",
        "https://example.org/a / https://example.org/b",
        "https://example.org / https://example.org/bar",
        "http://[::1]:8080/a/b",
        "https://user:pass@example.org./org//repo",
        "https://example.org./repo",
        "https://en.wikipedia.org/wiki/MIT_License_(software)",
        "https://example.org/docs/v1(beta)/readme",
        "https://example.org/docs/v1(beta(rc))/readme",
        "[link](https://example.org/docs/v1(beta(rc)))",
        "[link](https://en.wikipedia.org/wiki/MIT_(license))",
        "Apache-2.0 / MIT (conflict)",
        "MIT / Apache-2.0 / BSD-3-Clause",
        "(Apache-2.0 / MIT)",
        "Apache-2.0/MIT",
        "GPL-3.0+/MIT",
        "scripts/executables",
        "LICENSE/NOTICE",
        "upstream:ex/r10@v1",
        "FinLang/investopedia-embedding-dataset",
        "references/guide.md",
        "từ/ngữ",
    ):
        assert contains_host_path(safe_val) is False, safe_val

    for safe_url in (
        "https://example.org/org//repo/releases",
        "https://github.com/users/alice/repo",
        "https://[2001:db8::1]:8443/org//repo",
        "https://user:pass@example.org./org//repo",
        "https://example.org/docs/v1(beta(rc))/readme",
        "https://en.wikipedia.org/wiki/MIT_License_(software)",
    ):
        ok_pv = ProvenanceRecord("local_skills:ok", "local_skill", safe_url, True, "2026-12-06T22:50:00Z")
        reloaded_pv = ProvenanceRecord.from_dict(ok_pv.to_dict())
        assert reloaded_pv == ok_pv and reloaded_pv.origin_ref == safe_url

    # Deep immutability & symmetric == / != across aliases, proxies, replace(), and to_dict() (R14-2/R15-3).
    raw_nested_meta: dict[str, Any] = {"nested": {"k": "ok"}, "items": ["clean"]}
    raw_nested_sum: dict[str, Any] = {"nested": {"k": "ok"}, "items": ["clean"]}
    frozen_inv = CatalogInventoryReport(
        CATALOG_SCHEMA_VERSION, CatalogKind.LOCAL_SKILLS, "2026-12-06T22:55:00Z", raw_nested_meta, raw_nested_sum, ()
    )
    frozen_dec = DecisionsNeededReport(
        CATALOG_SCHEMA_VERSION, "2026-12-06T22:55:00Z", False, raw_nested_sum, ()
    )
    raw_nested_meta["nested"]["k"] = "/資料/技能"
    raw_nested_meta["items"].append("/etc/passwd")
    raw_nested_sum["nested"]["k"] = "/etc/passwd"
    raw_nested_sum["items"].append("/etc/passwd")
    assert frozen_inv.scan_metadata == {"nested": {"k": "ok"}, "items": ["clean"]}
    assert not (frozen_inv.scan_metadata != {"nested": {"k": "ok"}, "items": ["clean"]})
    assert not ({"nested": {"k": "ok"}, "items": ["clean"]} != frozen_inv.scan_metadata)
    assert frozen_inv.summary == {"nested": {"k": "ok"}, "items": ["clean"]}
    assert frozen_dec.summary == {"nested": {"k": "ok"}, "items": ["clean"]}
    assert isinstance(frozen_inv.scan_metadata["items"], tuple)
    assert frozen_inv.scan_metadata["items"] == ["clean"] and ["clean"] == frozen_inv.scan_metadata["items"]
    assert not (frozen_inv.scan_metadata["items"] != ["clean"])
    assert not (["clean"] != frozen_inv.scan_metadata["items"])
    assert frozen_inv.scan_metadata["items"] != ["other"] and ["other"] != frozen_inv.scan_metadata["items"]
    replaced_inv = replace(frozen_inv, generated_at="2026-12-06T22:56:00Z")
    assert replaced_inv.scan_metadata == frozen_inv.scan_metadata
    assert not (replaced_inv.scan_metadata != frozen_inv.scan_metadata)
    with pytest.raises(TypeError):
        cast(dict[str, Any], frozen_inv.scan_metadata["nested"])["k"] = "/etc/passwd"
    with pytest.raises(TypeError):
        cast(dict[str, Any], frozen_inv.summary["nested"])["k"] = "/etc/passwd"
    with pytest.raises(TypeError):
        cast(dict[str, Any], frozen_dec.summary["nested"])["k"] = "/etc/passwd"
    out_inv = frozen_inv.to_dict()
    assert isinstance(out_inv["scan_metadata"], dict)
    assert isinstance(out_inv["summary"], dict)
    out_inv_meta: Any = out_inv["scan_metadata"]
    out_inv_sum: Any = out_inv["summary"]
    out_inv_meta["nested"]["k"] = "/etc/passwd"
    out_inv_meta["items"].append("/etc/passwd")
    out_inv_sum["nested"]["k"] = "/etc/passwd"
    out_dec: Any = frozen_dec.to_dict()
    out_dec["summary"]["nested"]["k"] = "/etc/passwd"
    out_dec["summary"]["items"].append("/etc/passwd")
    assert frozen_inv.to_dict()["scan_metadata"] == {"nested": {"k": "ok"}, "items": ["clean"]}
    assert frozen_inv.to_dict()["summary"] == {"nested": {"k": "ok"}, "items": ["clean"]}
    assert frozen_dec.to_dict()["summary"] == {"nested": {"k": "ok"}, "items": ["clean"]}

    # Isolated _serialize_report_bytes guard test double (R15-5 / R16-7).
    class _StubReport:
        def __init__(self, payload: dict[str, Any]) -> None:
            self._payload = payload

        def to_dict(self) -> dict[str, Any]:
            return self._payload

    with pytest.raises(BrainError) as exc_ser_bad:
        _serialize_report_bytes(cast(CatalogInventoryReport, _StubReport({"scan_metadata": {"leak": "/資料/技能"}})))
    assert exc_ser_bad.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_ser_bad.value) == "integrity_failure: host path prohibited in serialized report"
    for bad_float in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(BrainError) as exc_ser_nan:
            _serialize_report_bytes(cast(CatalogInventoryReport, _StubReport({"scan_metadata": {"score": bad_float}})))
        assert exc_ser_nan.value.code is ErrorCode.INTEGRITY_FAILURE
        assert str(exc_ser_nan.value) == "integrity_failure: non-standard float prohibited in serialized report"
    ser_ok = _serialize_report_bytes(
        cast(
            CatalogInventoryReport,
            _StubReport(
                {
                    "url": "https://example.org/docs/v1(beta(rc))/readme",
                    "pair": "https://example.org/a / https://example.org/b",
                }
            ),
        )
    )
    assert json.loads(ser_ok.decode("utf-8")) == {
        "url": "https://example.org/docs/v1(beta(rc))/readme",
        "pair": "https://example.org/a / https://example.org/b",
    }

    # Report write + reload positive twin with URLs/float & digest-synced tamper checks (R14-3/R15-4/R15-5/R17-1).
    url_pack = tmp_path / "url_pack"
    url_pack.mkdir()
    (url_pack / "s_url").mkdir()
    (url_pack / "s_url" / "SKILL.md").write_text("---\nname: s-url-skill\n---\n", encoding="utf-8")
    ag_u, loc_u, dec_u = scan_catalogs(
        (SourceRootSpec("r13_u", CatalogKind.LOCAL_SKILLS, "local_skill", url_pack),),
        generated_at="2026-12-06T22:55:00Z",
    )
    meta_urls: list[str] = [
        "https://example.org/org//repo/releases",
        "https://[2001:db8::1]:8443/org//repo",
        "https://example.org/docs/v1(beta(rc))/readme",
        "https://en.wikipedia.org/wiki/MIT_License_(software)",
        "https://example.org/a / https://example.org/b",
        "https://example.org / https://example.org/bar",
    ]
    caller_loc_meta: dict[str, Any] = {
        **dict(loc_u.scan_metadata),
        "upstream_urls": meta_urls,
        "nested": {"note": "clean", "score": 1.25},
    }
    url_entry = replace(loc_u.entries[0], source_origin="https://example.org/org//repo/releases")
    loc_url_rep = replace(loc_u, scan_metadata=caller_loc_meta, entries=(url_entry,))
    meta_urls.append("/etc/passwd")
    caller_loc_meta["nested"]["note"] = "/資料/技能"
    dec_url_rep = replace(
        dec_u,
        summary={k: v for k, v in dec_u.summary.items() if k != "source_report_digests"},
    )
    url_out = tmp_path / "url_roundtrip"
    write_inventory_reports(url_out, ag_u, loc_url_rep, dec_url_rep)
    _, reloaded_loc, _, _ = load_verified_inventory_generation(url_out)
    reloaded_entries = reloaded_loc["entries"]
    reloaded_meta = reloaded_loc["scan_metadata"]
    assert isinstance(reloaded_entries, list) and isinstance(reloaded_meta, dict)
    assert reloaded_entries[0]["source_origin"] == "https://example.org/org//repo/releases"
    assert reloaded_meta["upstream_urls"] == [
        "https://example.org/org//repo/releases",
        "https://[2001:db8::1]:8443/org//repo",
        "https://example.org/docs/v1(beta(rc))/readme",
        "https://en.wikipedia.org/wiki/MIT_License_(software)",
        "https://example.org/a / https://example.org/b",
        "https://example.org / https://example.org/bar",
    ]
    assert reloaded_meta["nested"] == {"note": "clean", "score": 1.25}

    loc_path = url_out / "inventory_local_skills_v1.json"
    dec_path = url_out / "inventory_decisions_needed_v1.json"
    orig_loc_doc = json.loads(loc_path.read_text(encoding="utf-8"))
    orig_dec_doc = json.loads(dec_path.read_text(encoding="utf-8"))

    def _sync_dec_digest_for_loc_bytes(raw_bytes: bytes) -> None:
        loc_path.write_bytes(raw_bytes)
        synced_dec = json.loads(json.dumps(orig_dec_doc))
        synced_dec["summary"]["source_report_digests"]["inventory_local_skills_v1.json"] = digest_bytes(raw_bytes)
        dec_path.write_text(json.dumps(synced_dec, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def _write_tampered_and_sync_digest(tampered_loc: dict[str, Any]) -> None:
        _sync_dec_digest_for_loc_bytes((json.dumps(tampered_loc, indent=2, sort_keys=True) + "\n").encode("utf-8"))

    tamper_entry = json.loads(json.dumps(orig_loc_doc))
    tamper_entry["entries"][0]["source_origin"] = "/資料/技能"
    _write_tampered_and_sync_digest(tamper_entry)
    with pytest.raises(BrainError) as exc_rl1:
        load_verified_inventory_generation(url_out)
    assert exc_rl1.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_rl1.value) == (
        "integrity_failure: malformed inventory entry payload in inventory_local_skills_v1.json: "
        "invalid_input: host path prohibited in inventory entry"
    )

    tamper_val = json.loads(json.dumps(orig_loc_doc))
    tamper_val["scan_metadata"]["nested"] = {"leak": "\\Program Files (x86)\\Vendor\\tool.ini"}
    _write_tampered_and_sync_digest(tamper_val)
    with pytest.raises(BrainError) as exc_rl2:
        load_verified_inventory_generation(url_out)
    assert exc_rl2.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_rl2.value) == "integrity_failure: invalid or unsafe scan_metadata in inventory_local_skills_v1.json"

    tamper_key = json.loads(json.dumps(orig_loc_doc))
    tamper_key["scan_metadata"]["nested"] = {"/workspaces/team/project": "ok"}
    _write_tampered_and_sync_digest(tamper_key)
    with pytest.raises(BrainError) as exc_rl3:
        load_verified_inventory_generation(url_out)
    assert exc_rl3.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_rl3.value) == "integrity_failure: invalid or unsafe scan_metadata in inventory_local_skills_v1.json"

    tamper_type = json.loads(json.dumps(orig_loc_doc))
    tamper_type["scan_metadata"] = ["not-a-dict"]
    _write_tampered_and_sync_digest(tamper_type)
    with pytest.raises(BrainError) as exc_rl4:
        load_verified_inventory_generation(url_out)
    assert exc_rl4.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_rl4.value) == "integrity_failure: invalid or unsafe scan_metadata in inventory_local_skills_v1.json"

    # Non-standard constants (NaN/Infinity/-Infinity), overflow floats (1e999/-1e999), Unicode port (R16-2/R16-5).
    for nonstd_tok in ("NaN", "Infinity", "-Infinity"):
        tamper_const = json.loads(json.dumps(orig_loc_doc))
        tamper_const["scan_metadata"]["nested"] = {"score": "__NONSTD__"}
        raw_const = (
            json.dumps(tamper_const, indent=2, sort_keys=True).replace('"__NONSTD__"', nonstd_tok, 1) + "\n"
        ).encode("utf-8")
        _sync_dec_digest_for_loc_bytes(raw_const)
        with pytest.raises(BrainError) as exc_const:
            load_verified_inventory_generation(url_out)
        assert exc_const.value.code is ErrorCode.INTEGRITY_FAILURE
        assert str(exc_const.value) == (
            "integrity_failure: corrupt or truncated inventory report: inventory_local_skills_v1.json"
        )
    for overflow_tok in ("1e999", "-1e999"):
        tamper_ov = json.loads(json.dumps(orig_loc_doc))
        tamper_ov["scan_metadata"]["nested"] = {"score": "__OVF__"}
        raw_ov = (
            json.dumps(tamper_ov, indent=2, sort_keys=True).replace('"__OVF__"', overflow_tok, 1) + "\n"
        ).encode("utf-8")
        _sync_dec_digest_for_loc_bytes(raw_ov)
        with pytest.raises(BrainError) as exc_ov:
            load_verified_inventory_generation(url_out)
        assert exc_ov.value.code is ErrorCode.INTEGRITY_FAILURE
        assert str(exc_ov.value) == (
            "integrity_failure: invalid or unsafe scan_metadata in inventory_local_skills_v1.json"
        )
    tamper_uport = json.loads(json.dumps(orig_loc_doc))
    tamper_uport["scan_metadata"]["nested"] = {"url": "https://example.org:\u00b2/repo"}
    _write_tampered_and_sync_digest(tamper_uport)
    with pytest.raises(BrainError) as exc_uport:
        load_verified_inventory_generation(url_out)
    assert exc_uport.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_uport.value) == (
        "integrity_failure: invalid or unsafe scan_metadata in inventory_local_skills_v1.json"
    )
    tamper_url_path = json.loads(json.dumps(orig_loc_doc))
    tamper_url_path["scan_metadata"]["nested"] = {"leak": "https://example.org / my folder/file"}
    _write_tampered_and_sync_digest(tamper_url_path)
    with pytest.raises(BrainError) as exc_urlp:
        load_verified_inventory_generation(url_out)
    assert exc_urlp.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_urlp.value) == (
        "integrity_failure: invalid or unsafe scan_metadata in inventory_local_skills_v1.json"
    )
    assert extract_manifest_license_values(b'{"license": "MIT", "bad": NaN}') == (UNRECOGNIZED_LABEL,)
    assert extract_manifest_license_values(b'{"license": "MIT", "bad": -Infinity}') == (UNRECOGNIZED_LABEL,)
    assert extract_manifest_license_values(b'{"license": "MIT", "ok": 1.25}') == ("MIT",)

    for dir_k, exp_name, exp_ver in (
        ("edge-bom", "fm-bom-only", "2.0.1"),
        ("edge-crlf", "fm-crlf-only", "2.0.2"),
        ("edge-spaces", "fm-spaces-only", "2.0.3"),
    ):
        edge_e = by_rel[dir_k]
        assert edge_e.skill_name == exp_name and edge_e.version == exp_ver
        assert edge_e.skill_license.status is LicenseStatus.VERIFIED
        assert edge_e.skill_license.spdx_or_label == "MIT"
        assert "skill_frontmatter" in edge_e.skill_license.evidence_sources
        assert "missing_full_license_text_file" in edge_e.missing_evidence_gaps
    assert by_rel["edge-empty"].skill_license.status is LicenseStatus.UNKNOWN
    assert by_rel["edge-unclosed"].skill_name == "edge-unclosed"
    assert by_rel["edge-unclosed"].skill_license.status is LicenseStatus.UNKNOWN
    assert by_rel["edge-unclosed"].internal_import_right is RightClassification.UNKNOWN_FAIL_CLOSED
    assert parse_frontmatter("---\n---\n") == {}
    assert split_yaml_frontmatter("---\n---\nBody\n") == ("", "Body\n")
    assert split_yaml_frontmatter("---\n---\n") == ("", "")
    assert split_yaml_frontmatter("Body\n") == (None, "Body\n")
    assert parse_frontmatter("---\nname: fm-unclosed\nlicense: MIT\n") == {}
    assert split_yaml_frontmatter("---\nname: fm-unclosed\nlicense: MIT\n") == (
        None,
        "---\nname: fm-unclosed\nlicense: MIT\n",
    )

    # R11-2 / R12-3: _has_standalone_mit_line O(N) benchmark without left-hand short-circuit phrase.
    pure_mit_hdr = b"The MIT License (MIT)\n"
    t20_start = time.perf_counter()
    assert extract_license_file_labels((b"  \t  \n" * 20_000) + pure_mit_hdr) == ("MIT",)
    dt_20 = time.perf_counter() - t20_start
    t100_start = time.perf_counter()
    assert extract_license_file_labels((b"  \t  \n" * 100_000) + pure_mit_hdr) == ("MIT",)
    assert (time.perf_counter() - t100_start) < max(0.5, dt_20 * 12.0)
    t_neg_20 = time.perf_counter()
    assert extract_license_file_labels((b"  \t  \n" * 20_000) + b"No license granted here.\n") == ()
    dt_neg_20 = time.perf_counter() - t_neg_20
    t_neg_100 = time.perf_counter()
    assert extract_license_file_labels((b"  \t  \n" * 100_000) + b"No license granted here.\n") == ()
    assert (time.perf_counter() - t_neg_100) < max(0.5, dt_neg_20 * 12.0)
    assert extract_license_file_labels(b"Submit or permit changes without warranty.\n") == ()
    assert extract_license_file_labels(b"SPDX-License-Identifier: Apache-2.0\nSubmit or permit changes\n") == (
        "Apache-2.0",
    )
    assert extract_license_file_labels(b"  The   MIT   License   (MIT)  \n") == ("MIT",)
    assert extract_license_file_labels(b"MIT License(MIT)\n") == ("MIT",)
    assert extract_license_file_labels(b"The MIT License(MIT)\n") == ("MIT",)

    # R11-6: Oversized integer string (>4300 digits) fails closed in manifest parser and inventory loader.
    huge_int_manifest = b'{"n": ' + (b"9" * 4301) + b', "license": "MIT"}'
    assert extract_manifest_license_values(huge_int_manifest) == (UNRECOGNIZED_LABEL,)
    huge_dir = tmp_path / "r11_huge_int"
    ag_11, loc_11, dec_11 = scan_catalogs(
        (SourceRootSpec("r11_h", CatalogKind.LOCAL_SKILLS, "local_skill", r11_pack / "clean-name"),),
        generated_at="2026-12-06T22:55:00Z",
    )
    write_inventory_reports(huge_dir, ag_11, loc_11, dec_11)
    huge_file = huge_dir / "inventory_local_skills_v1.json"
    huge_raw = huge_file.read_text(encoding="utf-8")
    huge_file.write_text(
        huge_raw.replace('"schema_version": 1', '"schema_version": 1, "extra_big": ' + ("9" * 4301), 1),
        encoding="utf-8",
    )
    with pytest.raises(BrainError) as exc_huge:
        load_verified_inventory_generation(huge_dir)
    assert (
        exc_huge.value.code is ErrorCode.INTEGRITY_FAILURE
        and "corrupt or truncated inventory report" in str(exc_huge.value)
    )


def test_r16_inventory_size_bounds_and_agency_entry_diagnostics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify exact MAX_INVENTORY_REPORT_BYTES writer/reader parity, single-handle read, and agency entry errors."""
    report_names = (
        "inventory_agency_agents_v1.json",
        "inventory_local_skills_v1.json",
        "inventory_decisions_needed_v1.json",
    )

    # Empty-entries coherent generation natively makes inventory_decisions_needed_v1.json the largest of the 3 files.
    empty_ag = tmp_path / "empty_ag"
    empty_loc = tmp_path / "empty_loc"
    empty_ag.mkdir()
    empty_loc.mkdir()
    empty_roots = (
        SourceRootSpec("e_ag", CatalogKind.AGENCY_AGENTS, "agency_agent", empty_ag),
        SourceRootSpec("e_loc", CatalogKind.LOCAL_SKILLS, "local_skill", empty_loc),
    )
    e_ag1_raw, e_loc1_raw, e_dec1_raw = scan_catalogs(empty_roots, generated_at="2026-12-06T22:55:00Z")
    e_ag1 = replace(e_ag1_raw, scan_metadata={})
    e_loc1 = replace(e_loc1_raw, scan_metadata={})
    e_dec1 = replace(
        e_dec1_raw,
        summary={k: v for k, v in e_dec1_raw.summary.items() if k != "source_report_digests"},
    )
    dec_dir = tmp_path / "r16_dec_out"
    write_inventory_reports(dec_dir, e_ag1, e_loc1, e_dec1)
    e1_bytes = {fname: (dec_dir / fname).read_bytes() for fname in report_names}
    dec_len = len(e1_bytes["inventory_decisions_needed_v1.json"])
    assert dec_len > len(e1_bytes["inventory_agency_agents_v1.json"])
    assert dec_len > len(e1_bytes["inventory_local_skills_v1.json"])

    # Exact MAX_INVENTORY_REPORT_BYTES succeeds via single os.open + fstat + raw os.read(<= limit + 1).
    monkeypatch.setattr(inv_mod, "MAX_INVENTORY_REPORT_BYTES", dec_len)
    open_flags_seen: list[tuple[str, int]] = []
    raw_read_reqs: list[tuple[str, int]] = []
    raw_read_bytes: dict[str, int] = {}
    target_fds: dict[int, str] = {}
    orig_os_open = os.open
    orig_os_read = os.read
    orig_os_close = os.close
    orig_is_file = Path.is_file
    orig_path_open = Path.open

    def _spy_os_open(p: str | os.PathLike[str], flags: int, *args: Any, **kwargs: Any) -> int:
        fd = orig_os_open(p, flags, *args, **kwargs)
        p_name = Path(os.fspath(p)).name
        if p_name.endswith("_v1.json"):
            open_flags_seen.append((p_name, flags))
            target_fds[fd] = p_name
            raw_read_bytes.setdefault(p_name, 0)
        return fd

    def _spy_os_read(fd: int, n: int) -> bytes:
        data = orig_os_read(fd, n)
        fname = target_fds.get(fd)
        if fname is not None:
            raw_read_reqs.append((fname, n))
            raw_read_bytes[fname] += len(data)
        return data

    def _spy_os_close(fd: int) -> None:
        target_fds.pop(fd, None)
        orig_os_close(fd)

    def _forbid_is_file(self: Path) -> bool:
        if self.name.endswith("_v1.json"):
            raise AssertionError(f"load_verified_inventory_generation must not call Path.is_file(): {self}")
        return orig_is_file(self)

    def _forbid_path_open(self: Path, *args: Any, **kwargs: Any) -> Any:
        if self.name.endswith("_v1.json"):
            raise AssertionError(f"load_verified_inventory_generation must not call Path.open(): {self}")
        return orig_path_open(self, *args, **kwargs)

    def _forbid_read_bytes(self: Path) -> bytes:
        raise AssertionError(f"load_verified_inventory_generation must not call read_bytes(): {self}")

    with monkeypatch.context() as mp:
        mp.setattr(os, "open", _spy_os_open)
        mp.setattr(os, "read", _spy_os_read)
        mp.setattr(os, "close", _spy_os_close)
        mp.setattr(Path, "is_file", _forbid_is_file)
        mp.setattr(Path, "open", _forbid_path_open)
        mp.setattr(Path, "read_bytes", _forbid_read_bytes)
        probe_lock = dec_dir / ".posix_lock_probe.lock"
        with probe_lock.open("a+b") as lock_fh:
            lock_fh.write(b"x")
        assert probe_lock.is_file() is True
        probe_lock.unlink()
        with pytest.raises(AssertionError):
            (dec_dir / "inventory_local_skills_v1.json").open("rb")
        load_verified_inventory_generation(dec_dir)
    expected_flags = (
        os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    )
    assert open_flags_seen == [(fname, expected_flags) for fname in report_names]
    assert all(n <= dec_len + 1 for _, n in raw_read_reqs) and len(raw_read_reqs) >= 3
    assert raw_read_bytes == {fname: len(e1_bytes[fname]) for fname in report_names}

    e_ag2_raw, e_loc2_raw, e_dec2_raw = scan_catalogs(empty_roots, generated_at="2026-12-06T22:56:00Z")
    e_ag2 = replace(e_ag2_raw, scan_metadata={})
    e_loc2 = replace(e_loc2_raw, scan_metadata={})
    e_dec2 = replace(
        e_dec2_raw,
        summary={k: v for k, v in e_dec2_raw.summary.items() if k != "source_report_digests"},
    )
    write_inventory_reports(dec_dir, e_ag2, e_loc2, e_dec2)
    e2_bytes = {fname: (dec_dir / fname).read_bytes() for fname in report_names}
    assert len(e2_bytes["inventory_decisions_needed_v1.json"]) == dec_len
    assert digest_bytes(e2_bytes["inventory_decisions_needed_v1.json"]) != digest_bytes(
        e1_bytes["inventory_decisions_needed_v1.json"]
    )

    monkeypatch.setattr(inv_mod, "MAX_INVENTORY_REPORT_BYTES", dec_len - 1)
    with pytest.raises(BrainError) as exc_rd_dec:
        load_verified_inventory_generation(dec_dir)
    assert exc_rd_dec.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_rd_dec.value) == "integrity_failure: oversized inventory report: inventory_decisions_needed_v1.json"

    pad_ag_ovf = replace(e_ag1, scan_metadata={**dict(e_ag1.scan_metadata), "pad": "a" * 3000})
    pad_loc_ovf = replace(e_loc1, scan_metadata={**dict(e_loc1.scan_metadata), "pad": "l" * 3000})
    untouched_dir = tmp_path / "never_created"
    for cand_ag, cand_loc, cand_dec, cap, exp_name in (
        (e_ag1, e_loc1, e_dec1, dec_len - 1, "inventory_decisions_needed_v1.json"),
        (pad_ag_ovf, e_loc1, e_dec1, len(_serialize_report_bytes(pad_ag_ovf)) - 1, "inventory_agency_agents_v1.json"),
        (e_ag1, pad_loc_ovf, e_dec1, len(_serialize_report_bytes(pad_loc_ovf)) - 1, "inventory_local_skills_v1.json"),
    ):
        monkeypatch.setattr(inv_mod, "MAX_INVENTORY_REPORT_BYTES", cap)
        with pytest.raises(BrainError) as exc_wr_ovf:
            write_inventory_reports(dec_dir, cand_ag, cand_loc, cand_dec)
        assert exc_wr_ovf.value.code is ErrorCode.INTEGRITY_FAILURE
        assert str(exc_wr_ovf.value) == f"integrity_failure: oversized inventory report: {exp_name}"
        for fname in report_names:
            assert (dec_dir / fname).read_bytes() == e2_bytes[fname]
        with pytest.raises(BrainError) as exc_wr_new:
            write_inventory_reports(untouched_dir, cand_ag, cand_loc, cand_dec)
        assert exc_wr_new.value.code is ErrorCode.INTEGRITY_FAILURE
        assert not untouched_dir.exists()

    # Exact agency & local writer and reader boundaries (exact limit PASS, limit - 1 FAIL preserving prior files).
    ag_pack = tmp_path / "ag_pack"
    loc_pack = tmp_path / "loc_pack"
    for idx in range(2):
        ag_dir_i = ag_pack / "engineering" / f"agent-{idx}"
        ag_dir_i.mkdir(parents=True)
        (ag_dir_i / "SKILL.md").write_text(
            f"---\nname: ag-{idx}\n---\nUnlicensed draft {idx}\n",
            encoding="utf-8",
        )
        if idx == 0:
            (ag_dir_i / "references").mkdir()
            (ag_dir_i / "references" / "guide.md").write_text("MIT reference\n", encoding="utf-8")
        skill_dir = loc_pack / f"skill-{idx}"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            f"---\nname: loc-{idx}\n---\nUnlicensed local {idx}\n",
            encoding="utf-8",
        )
    roots = (
        SourceRootSpec("r16_ag", CatalogKind.AGENCY_AGENTS, "agency_agent", ag_pack),
        SourceRootSpec("r16_loc", CatalogKind.LOCAL_SKILLS, "local_skill", loc_pack),
    )
    ag_1, loc_1, dec_1 = scan_catalogs(roots, generated_at="2026-12-06T22:55:00Z")
    monkeypatch.setattr(inv_mod, "MAX_INVENTORY_REPORT_BYTES", 1024 * 1024)

    # Agency report as largest: exact limit succeeds for BOTH writer and reader; limit - 1 rejects both cleanly.
    ag_max_rep = replace(ag_1, scan_metadata={**dict(ag_1.scan_metadata), "pad": "a" * 3000})
    ag_max_dec = replace(dec_1, summary={k: v for k, v in dec_1.summary.items() if k != "source_report_digests"})
    ag_max_len = len(_serialize_report_bytes(ag_max_rep))
    assert ag_max_len > len(_serialize_report_bytes(loc_1))
    ag_cap_out = tmp_path / "ag_exact_cap"
    monkeypatch.setattr(inv_mod, "MAX_INVENTORY_REPORT_BYTES", ag_max_len)
    write_inventory_reports(ag_cap_out, ag_max_rep, loc_1, ag_max_dec)
    load_verified_inventory_generation(ag_cap_out)
    ag_cap_bytes = {fname: (ag_cap_out / fname).read_bytes() for fname in report_names}
    assert len(ag_cap_bytes["inventory_decisions_needed_v1.json"]) < ag_max_len
    monkeypatch.setattr(inv_mod, "MAX_INVENTORY_REPORT_BYTES", ag_max_len - 1)
    with pytest.raises(BrainError) as exc_rd_ag:
        load_verified_inventory_generation(ag_cap_out)
    assert exc_rd_ag.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_rd_ag.value) == "integrity_failure: oversized inventory report: inventory_agency_agents_v1.json"
    with pytest.raises(BrainError) as exc_wr_ag:
        write_inventory_reports(ag_cap_out, ag_max_rep, loc_1, ag_max_dec)
    assert exc_wr_ag.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_wr_ag.value) == "integrity_failure: oversized inventory report: inventory_agency_agents_v1.json"
    for fname in report_names:
        assert (ag_cap_out / fname).read_bytes() == ag_cap_bytes[fname]

    # Local report as largest (>16 KiB): exact limit succeeds; limit - 1 rejects; raw os.read stops at cap + 1.
    monkeypatch.setattr(inv_mod, "MAX_INVENTORY_REPORT_BYTES", 1024 * 1024)
    padded_ag = replace(ag_1, scan_metadata={**dict(ag_1.scan_metadata), "pad": "a" * 2000})
    padded_loc = replace(loc_1, scan_metadata={**dict(loc_1.scan_metadata), "pad": "l" * 20000})
    pad_dec = replace(dec_1, summary={k: v for k, v in dec_1.summary.items() if k != "source_report_digests"})
    pad_out = tmp_path / "pad_reader"
    pad_loc_len = len(_serialize_report_bytes(padded_loc))
    pad_ag_len = len(_serialize_report_bytes(padded_ag))
    assert pad_ag_len < 8191 < pad_loc_len
    monkeypatch.setattr(inv_mod, "MAX_INVENTORY_REPORT_BYTES", pad_loc_len)
    write_inventory_reports(pad_out, padded_ag, padded_loc, pad_dec)
    load_verified_inventory_generation(pad_out)
    pad_bytes = {fname: (pad_out / fname).read_bytes() for fname in report_names}
    assert pad_loc_len > len(pad_bytes["inventory_decisions_needed_v1.json"])
    monkeypatch.setattr(inv_mod, "MAX_INVENTORY_REPORT_BYTES", pad_loc_len - 1)
    with pytest.raises(BrainError) as exc_rd_loc:
        load_verified_inventory_generation(pad_out)
    assert exc_rd_loc.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_rd_loc.value) == "integrity_failure: oversized inventory report: inventory_local_skills_v1.json"
    with pytest.raises(BrainError) as exc_wr_loc:
        write_inventory_reports(pad_out, padded_ag, padded_loc, pad_dec)
    assert exc_wr_loc.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_wr_loc.value) == "integrity_failure: oversized inventory report: inventory_local_skills_v1.json"
    for fname in report_names:
        assert (pad_out / fname).read_bytes() == pad_bytes[fname]

    def _measure_oversized_raw_read(raw_cap: int) -> tuple[BrainError, dict[str, int], list[int]]:
        monkeypatch.setattr(inv_mod, "MAX_INVENTORY_REPORT_BYTES", raw_cap)
        cap_counts: dict[str, int] = {}
        cap_max_reqs: list[int] = []
        cap_fds: dict[int, str] = {}

        def _cap_open(p: str | os.PathLike[str], flags: int, *args: Any, **kwargs: Any) -> int:
            fd = orig_os_open(p, flags, *args, **kwargs)
            p_name = Path(os.fspath(p)).name
            if p_name.endswith("_v1.json"):
                cap_fds[fd] = p_name
                cap_counts.setdefault(p_name, 0)
            return fd

        def _cap_read(fd: int, n: int) -> bytes:
            data = orig_os_read(fd, n)
            fn = cap_fds.get(fd)
            if fn is not None:
                cap_max_reqs.append(n)
                cap_counts[fn] += len(data)
            return data

        def _cap_close(fd: int) -> None:
            cap_fds.pop(fd, None)
            orig_os_close(fd)

        with monkeypatch.context() as mp:
            mp.setattr(os, "open", _cap_open)
            mp.setattr(os, "read", _cap_read)
            mp.setattr(os, "close", _cap_close)
            with pytest.raises(BrainError) as exc_raw_cap:
                load_verified_inventory_generation(pad_out)
        return exc_raw_cap.value, cap_counts, cap_max_reqs

    for raw_cap, exp_over_name in (
        (100, "inventory_agency_agents_v1.json"),
        (8191, "inventory_local_skills_v1.json"),
    ):
        err_cap, cap_counts, cap_max_reqs = _measure_oversized_raw_read(raw_cap)
        assert err_cap.code is ErrorCode.INTEGRITY_FAILURE
        assert str(err_cap) == f"integrity_failure: oversized inventory report: {exp_over_name}"
        assert cap_counts[exp_over_name] == raw_cap + 1
        assert max(cap_max_reqs) <= raw_cap + 1

    # Simulated non-regular fd (S_IFIFO) closes fd cleanly, fails closed, and releases publish lock (R17-2).
    monkeypatch.setattr(inv_mod, "MAX_INVENTORY_REPORT_BYTES", 1024 * 1024)
    closed_fds: list[int] = []
    orig_fstat = os.fstat
    orig_close = os.close

    def _fifo_fstat(fd: int) -> os.stat_result:
        st = orig_fstat(fd)
        return os.stat_result((stat.S_IFIFO | 0o600, *list(st)[1:]))

    def _spy_close(fd: int) -> None:
        closed_fds.append(fd)
        orig_close(fd)

    with monkeypatch.context() as mp:
        mp.setattr(os, "fstat", _fifo_fstat)
        mp.setattr(os, "close", _spy_close)
        with pytest.raises(BrainError) as exc_fifo:
            load_verified_inventory_generation(pad_out)
    assert exc_fifo.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_fifo.value) == (
        "integrity_failure: corrupt or truncated inventory report: inventory_agency_agents_v1.json"
    )
    assert len(closed_fds) == 1
    assert not (pad_out / ".inventory_sp5_catalog.lock").exists()
    load_verified_inventory_generation(pad_out)

    # Tampered entries, non-list containers, summary mismatches, and static sentinels (R16-6/R17-4/R17-5).
    monkeypatch.setattr(inv_mod, "MAX_INVENTORY_REPORT_BYTES", 1024 * 1024)
    ag_dir = tmp_path / "r16_ag_tamper"
    write_inventory_reports(ag_dir, ag_1, loc_1, dec_1)
    ag_path = ag_dir / "inventory_agency_agents_v1.json"
    loc_out_path = ag_dir / "inventory_local_skills_v1.json"
    dec_out_path = ag_dir / "inventory_decisions_needed_v1.json"
    clean_ag_raw = ag_path.read_bytes()
    clean_loc_raw = loc_out_path.read_bytes()
    clean_dec_raw = dec_out_path.read_bytes()
    clean_ag_doc = json.loads(clean_ag_raw.decode("utf-8"))
    clean_loc_doc = json.loads(clean_loc_raw.decode("utf-8"))
    clean_dec_doc = json.loads(clean_dec_raw.decode("utf-8"))

    def _restore_ag_dir() -> None:
        ag_path.write_bytes(clean_ag_raw)
        loc_out_path.write_bytes(clean_loc_raw)
        dec_out_path.write_bytes(clean_dec_raw)

    def _sync_report_tamper(target_key: str, raw_bad: bytes) -> None:
        target_path = ag_dir / target_key
        target_path.write_bytes(raw_bad)
        dec_copy = json.loads(json.dumps(clean_dec_doc))
        dec_copy["summary"]["source_report_digests"][target_key] = digest_bytes(raw_bad)
        dec_out_path.write_text(json.dumps(dec_copy, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def _sync_ag_tamper(bad_ag_doc: dict[str, Any]) -> None:
        _sync_report_tamper(
            "inventory_agency_agents_v1.json",
            (json.dumps(bad_ag_doc, indent=2, sort_keys=True) + "\n").encode("utf-8"),
        )

    bad_ag_entry = json.loads(json.dumps(clean_ag_doc))
    bad_ag_entry["entries"][0]["source_origin"] = "/資料/技能"
    _sync_ag_tamper(bad_ag_entry)
    with pytest.raises(BrainError) as exc_ag_host:
        load_verified_inventory_generation(ag_dir)
    assert exc_ag_host.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_ag_host.value) == (
        "integrity_failure: malformed inventory entry payload in inventory_agency_agents_v1.json: "
        "invalid_input: host path prohibited in inventory entry"
    )

    bad_ag_type = json.loads(json.dumps(clean_ag_doc))
    bad_ag_type["entries"][0] = "not-a-dict"
    _sync_ag_tamper(bad_ag_type)
    with pytest.raises(BrainError) as exc_ag_type:
        load_verified_inventory_generation(ag_dir)
    assert exc_ag_type.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_ag_type.value) == (
        "integrity_failure: invalid inventory entry object in inventory_agency_agents_v1.json"
    )

    # Enum/field errors & duplicate keys keep static messages AND suppress value echo in tracebacks (R17-5/R18-2).
    assert clean_ag_doc["entries"][0]["bundled_resources"]
    enum_tamper_cases: tuple[tuple[str, str, str], ...] = (
        ("catalog_kind", "invalid entry field", "SENTINEL_SECRET_ENUM_99"),
        ("internal_import_right", "invalid entry field", "SENTINEL_SECRET_ENUM_99"),
        ("skill_license", "invalid_input: invalid input", "SENTINEL_SECRET_ENUM_99"),
        ("bundled_license", "invalid_input: invalid input", "SENTINEL_SECRET_BUNDLE_99"),
    )
    for mode, exp_suffix, sentinel in enum_tamper_cases:
        bad_enum_doc = json.loads(json.dumps(clean_ag_doc))
        if mode == "skill_license":
            bad_enum_doc["entries"][0]["skill_license"]["status"] = sentinel
        elif mode == "bundled_license":
            bad_enum_doc["entries"][0]["bundled_resources"][0]["license_info"]["status"] = sentinel
        else:
            bad_enum_doc["entries"][0][mode] = sentinel
        _sync_ag_tamper(bad_enum_doc)
        with pytest.raises(BrainError) as exc_enum:
            load_verified_inventory_generation(ag_dir)
        assert exc_enum.value.code is ErrorCode.INTEGRITY_FAILURE
        assert str(exc_enum.value) == (
            f"integrity_failure: malformed inventory entry payload in inventory_agency_agents_v1.json: {exp_suffix}"
        )
        tb_enum = "".join(traceback.format_exception(exc_enum.type, exc_enum.value, exc_enum.tb))
        assert sentinel not in tb_enum

    dup_raw = clean_ag_raw.decode("utf-8").replace(
        '"schema_version": 1,',
        '"schema_version": 1,\n  "SENTINEL_SECRET_DUP_KEY": 1,\n  "SENTINEL_SECRET_DUP_KEY": 2,',
        1,
    ).encode("utf-8")
    _sync_report_tamper("inventory_agency_agents_v1.json", dup_raw)
    with pytest.raises(BrainError) as exc_dup_static:
        load_verified_inventory_generation(ag_dir)
    assert exc_dup_static.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_dup_static.value) == "integrity_failure: duplicate JSON key in inventory_agency_agents_v1.json"
    tb_dup = "".join(traceback.format_exception(exc_dup_static.type, exc_dup_static.value, exc_dup_static.tb))
    assert "SENTINEL_SECRET_DUP_KEY" not in tb_dup

    # Non-list entries containers, summary divergence, & decisions verification name exact .json files (R17-4/R18-4).
    bad_containers: tuple[object, ...] = (None, {}, "not-a-list")
    for r_key, base_doc in (
        ("inventory_agency_agents_v1.json", clean_ag_doc),
        ("inventory_local_skills_v1.json", clean_loc_doc),
    ):
        for bad_container in bad_containers:
            _restore_ag_dir()
            bad_c_doc = json.loads(json.dumps(base_doc))
            bad_c_doc["entries"] = bad_container
            _sync_report_tamper(r_key, (json.dumps(bad_c_doc, indent=2, sort_keys=True) + "\n").encode("utf-8"))
            with pytest.raises(BrainError) as exc_c:
                load_verified_inventory_generation(ag_dir)
            assert exc_c.value.code is ErrorCode.INTEGRITY_FAILURE
            assert str(exc_c.value) == f"integrity_failure: invalid inventory entries list in {r_key}"
        _restore_ag_dir()
        bad_s_doc = json.loads(json.dumps(base_doc))
        bad_s_doc["summary"]["total_entries"] = 999
        _sync_report_tamper(r_key, (json.dumps(bad_s_doc, indent=2, sort_keys=True) + "\n").encode("utf-8"))
        with pytest.raises(BrainError) as exc_s:
            load_verified_inventory_generation(ag_dir)
        assert exc_s.value.code is ErrorCode.INTEGRITY_FAILURE
        assert str(exc_s.value) == f"integrity_failure: summary diverges from entries in {r_key}"

    for dec_tamper_field in ("total_decision_items", "source_report_digests"):
        _restore_ag_dir()
        bad_dec_doc = json.loads(json.dumps(clean_dec_doc))
        if dec_tamper_field == "total_decision_items":
            bad_dec_doc["summary"]["total_decision_items"] = 999
        else:
            bad_dec_doc["summary"]["source_report_digests"]["inventory_agency_agents_v1.json"] = "sha256:" + ("0" * 64)
        dec_out_path.write_text(json.dumps(bad_dec_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        with pytest.raises(BrainError) as exc_dec_tamper:
            load_verified_inventory_generation(ag_dir)
        assert exc_dec_tamper.value.code is ErrorCode.INTEGRITY_FAILURE
        assert str(exc_dec_tamper.value) == (
            "integrity_failure: decisions report fails derivation or schema verification in "
            "inventory_decisions_needed_v1.json"
        )

    _restore_ag_dir()
    # Missing report suppresses OS path in traceback, and directory at report path fails closed cleanly (R18-2).
    ag_path.unlink()
    with pytest.raises(BrainError) as exc_ag_miss:
        load_verified_inventory_generation(ag_dir)
    assert exc_ag_miss.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_ag_miss.value) == "integrity_failure: missing inventory report: inventory_agency_agents_v1.json"
    tb_miss = "".join(traceback.format_exception(exc_ag_miss.type, exc_ag_miss.value, exc_ag_miss.tb))
    assert str(ag_dir) not in tb_miss

    ag_path.mkdir()
    with pytest.raises(BrainError) as exc_ag_dir:
        load_verified_inventory_generation(ag_dir)
    assert exc_ag_dir.value.code is ErrorCode.INTEGRITY_FAILURE
    assert str(exc_ag_dir.value) == "integrity_failure: missing inventory report: inventory_agency_agents_v1.json"



