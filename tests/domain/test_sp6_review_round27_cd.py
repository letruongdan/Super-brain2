"""Regression tests closing Round-27 Stream C direct dataclass, mutator, and reconcile sibling findings."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from typing import Any, cast

import pytest

from superbrain.core._kernel_base import LineageRef, ObjectRef
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.improvement import public_bundle as pb
from superbrain.domain.improvement.public_bundle import _reconcile as pb_rec

_D1, _D2 = "sha256:" + "1" * 64, "sha256:" + "2" * 64
_TS = "2026-12-06T00:00:00.000000Z"
_DEST = "github.com/superbrain/public-skills"


def _ctx():
    src_d = digest_bytes(b"# Skill\nClean.\n")
    ri = pb.SkillResourceInput("SKILL.md", b"# Skill\nClean.\n", src_d, False)
    sref = pb.SkillRef("sk-1", 0, 1, pb.compute_skill_source_digest((ri,)))
    lin = frozenset((LineageRef("dan", "repo-1", ObjectRef("skill_blob", "o1", 1, src_d)),))
    cand = pb.SkillCandidate(sref, "clean-skill", "Clean.", "dan", pb.SkillScope.OWNER,
                             pb.SkillLifecycleState.ACTIVE, (ri,), lin)
    rdy = pb.ResourceDistributionEntry(src_d, pb.ResourceOrigin.OWNER_AUTHORED,
                                       pb.RightsStatus.VERIFIED, "MIT", True, True, "sp5-1", None)
    o1 = pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "Apache-2.0", frozenset({"MIT"}))
    pol = pb.PolicyBundleState("st-pb", "dan", 1, o1, repo_policies={
        "repo-1": pb.RepoExportPolicy("repo-1", "dan", True, True)})
    return pol, cand, {src_d: rdy}, ri, sref, o1


def test_r27_p2_1_direct_dataclass_and_policy_collection_fail_closed() -> None:
    """Direct public_bundle dataclass and PolicyBundleState construction reject corrupt types/collections."""
    pol, cand, mat, ri, sref, o1 = _ctx()
    st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                               target_destination=_DEST, published_at=_TS)
    pid = st.skill_records[0].public_id
    rev_ok = pb.PublicRevocationEntry(pid, pb.RevocationReasonCode.OWNER_REVOKED, _TS)
    man_res = st.manifest.skills[0].resources[0]
    bypass_sk = dataclasses.replace(st.skill_records[0])
    object.__setattr__(bypass_sk, "resource_mappings", "bad")
    bypass_rec = dataclasses.replace(pol.repo_policies["repo-1"])
    object.__setattr__(bypass_rec, "repo_id", "bad/repo")
    bad_calls: list[Any] = [
        lambda: pb.PublicRevocationEntry(cast(Any, "bad-pid"), pb.RevocationReasonCode.OWNER_REVOKED, _TS),
        lambda: pb.ExportedSkillRecord(cast(Any, "bad-ref"), pid, st.skill_records[0].resource_mappings),
        lambda: pb.ExportedSkillRecord(sref, cast(Any, "bad-pid"), st.skill_records[0].resource_mappings),
        lambda: pb.ExportedSkillRecord(sref, pid, cast(Any, "bad")),
        lambda: pb.ExportedSkillRecord(sref, pid, cast(Any, ("bad-map",))),
        lambda: pb.ExportIntentRecord("e1", 1, _DEST, _D1, pb.ExportIntentStatus.EXPORTED,
                                      cast(Any, ("bad-sk",)), (), _TS, _TS),
        lambda: pb.ExportIntentRecord("e1", 1, _DEST, _D1, pb.ExportIntentStatus.EXPORTED,
                                      (bypass_sk,), (), _TS, _TS),
        lambda: pb.ExportIntentRecord("e1", 1, _DEST, _D1, pb.ExportIntentStatus.EXPORTED,
                                      st.skill_records, cast(Any, ("bad-rev",)), _TS, _TS),
        lambda: pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "Apache-2.0", cast(Any, "MIT")),
        lambda: pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "Apache-2.0", cast(Any, [123])),
        lambda: pb.PublicManifestResourceEntry("SKILL.md", _D1, 1, "MIT", cast(Any, 123)),
        lambda: pb.PublicManifestResourceEntry("SKILL.md", _D1, 1, "MIT", cast(Any, None)),
        lambda: pb.Sp5InventoryRecord("c1", _D1, "owner_skill", True, "MIT", True, True, cast(Any, 123)),
        lambda: pb.ResourceDistributionEntry(_D1, pb.ResourceOrigin.OWNER_AUTHORED,
                                             pb.RightsStatus.VERIFIED, "MIT", True, True, cast(Any, 123)),
        lambda: pb.PublicManifestSkillEntry(cast(Any, "bad-pid"), "Summary", "MIT", (man_res,)),
        lambda: pb.PublicManifestSkillEntry(pid, "Summary", "MIT", cast(Any, ("bad-res",))),
        lambda: pb.PublicBundleManifest(1, _TS, _DEST, "Apache-2.0", cast(Any, ("bad-sk",)), ()),
        lambda: pb.PublicBundleManifest(1, _TS, _DEST, "Apache-2.0", st.manifest.skills, cast(Any, ("bad-rv",))),
        lambda: pb.PublicBundleArchive(cast(Any, "bad-man"), st.archive.files),
        lambda: pb.PublicBundleArchive(st.manifest, cast(Any, ("bad-file",))),
        lambda: pb.SkillCandidate(cast(Any, "bad-ref"), "clean-skill", "Clean.", "dan", pb.SkillScope.OWNER,
                                  pb.SkillLifecycleState.ACTIVE, (ri,), cand.lineage),
        lambda: pb.SkillCandidate(sref, "clean-skill", "Clean.", "dan", pb.SkillScope.OWNER,
                                  pb.SkillLifecycleState.ACTIVE, cast(Any, ("bad-ri",)), cand.lineage),
        lambda: pb.PolicyBundleState("st", "dan", 1, cast(Any, "bad-o1")),
        lambda: pb.PolicyBundleState("st", "dan", 1, o1, used_nonces=cast(Any, ["n1"])),
        lambda: pb.PolicyBundleState("st", "dan", 1, o1, used_nonces=frozenset({"bad/nonce"})),
        lambda: pb.PolicyBundleState("st", "dan", 1, o1, quarantined_digests=cast(Any, [_D1])),
        lambda: pb.PolicyBundleState("st", "dan", 1, o1, quarantined_digests=frozenset({"not-sha"})),
        lambda: pb.PolicyBundleState("st", "dan", 1, o1, revoked_skill_ids=cast(
            Any, [("s1", (rev_ok.reason_code, _TS))])),
        lambda: pb.PolicyBundleState("st", "dan", 1, o1, repo_policies=cast(
            Any, [("r1", pol.repo_policies["repo-1"])])),
        lambda: pb.PolicyBundleState("st", "dan", 1, o1, repo_policies={"repo-1": bypass_rec}),
        lambda: pb.PolicyBundleState("st", "dan", 1, o1, export_intents=cast(Any, ["bad"])),
        lambda: pb.PolicyBundleState("st", "dan", 1, o1, export_intents={"e-bad": cast(Any, "bad")}),
        lambda: pb.PolicyBundleState("st", "dan", 1, o1, export_intents={
            "wrong": pb.ExportIntentRecord("e1", 1, _DEST, _D1, pb.ExportIntentStatus.EXPORTED,
                                           st.skill_records, (), _TS, _TS)}),
        lambda: pb.MainStoreSkillSnapshot(1, skills=cast(Any, [])),
        lambda: pb.MainStoreSkillSnapshot(1, blob_bytes=cast(Any, [])),
    ]
    for fn in bad_calls:
        with pytest.raises(BrainError) as exc:
            fn()
        assert exc.value.code is ErrorCode.INVALID_INPUT


def test_r27_p2_1_mutators_reconcile_subject_and_v1_duplicate_sequence() -> None:
    """Revoke replay str reason, unhashable keys, reconcile_subject_id inputs & v1 dup sequence fail closed."""
    pol, cand, mat, _, sref, _ = _ctx()
    st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                               target_destination=_DEST, published_at=_TS)
    pid = st.skill_records[0].public_id
    p_rev = pb.revoke_public_id(
        pb.revoke_skill_ref(pb.revoke_skill_id(pol, "sk-1", revoked_at=_TS), sref, revoked_at=_TS),
        pid, revoked_at=_TS)
    str_reason = cast(Any, "owner_revoked")
    bypass_sk = dataclasses.replace(st.skill_records[0])
    object.__setattr__(bypass_sk, "resource_mappings", "bad")
    for fn in (
        lambda: pb.revoke_skill_id(p_rev, "sk-1", revoked_at=_TS, reason=str_reason),
        lambda: pb.revoke_skill_ref(p_rev, sref, revoked_at=_TS, reason=str_reason),
        lambda: pb.revoke_public_id(p_rev, pid, revoked_at=_TS, reason=str_reason),
        lambda: pb.revoke_skill_ref(p_rev, cast(Any, {"skill_id": "sk-1"}), revoked_at=_TS),
        lambda: pb.revoke_public_id(p_rev, cast(Any, ["bad"]), revoked_at=_TS),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1,
                                        observed_manifests=cast(Any, ["bad-man"])),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        additional_revoked_public_ids=cast(Any, ["bad-pid"])),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        known_records=[bypass_sk]),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        repo_policies=cast(Any, ["bad"])),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        o1_policy=cast(Any, "bad-o1")),
    ):
        with pytest.raises(BrainError) as exc:
            fn()
        assert exc.value.code is ErrorCode.INVALID_INPUT

    ph = {
        "export_id": "reconciled-unemitted-seq-1", "bundle_sequence": 1,
        "destination": pb_rec._UNEMITTED_DEST, "manifest_digest": pb_rec._ZERO_DIGEST,
        "status": "maybe_exported", "skills": [], "revocations_included": [], "created_at": _TS, "completed_at": None,
    }
    raw_p = {
        "schema_version": 1, "store_id": "st-pb", "owner_id": "dan", "trust_generation": 1,
        "o1_policy": {"decision_status": "owner_approved", "bundle_license_spdx": "Apache-2.0",
                      "compatible_resource_licenses": ["MIT"]},
        "export_intents": {
            "reconciled-unemitted-seq-1": ph,
            "e-dup": {
                "export_id": "e-dup", "bundle_sequence": 1, "destination": _DEST,
                "manifest_digest": st.manifest_digest, "status": "exported",
                "skills": list(st.skill_records), "revocations_included": [], "created_at": _TS, "completed_at": _TS,
            },
        },
    }
    with pytest.raises(BrainError) as exc_dup:
        pb.migrate_v1_store_state(raw_p, {"schema_version": 1, "trust_generation_hwm": 1, "export_sequence_hwm": 1})
    assert exc_dup.value.code is ErrorCode.INTEGRITY_FAILURE
    assert datetime.fromisoformat(_TS).tzinfo is UTC
