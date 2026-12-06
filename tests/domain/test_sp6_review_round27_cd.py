"""Regression tests closing Round-27 Stream C direct dataclass, mutator, and reconcile sibling findings."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest

from superbrain.application import _sp6_bundle_helpers as pb_app_h
from superbrain.application import sp6_public_bundle as pb_app
from superbrain.core import _kernel_approval as ka
from superbrain.core._kernel_base import LineageRef, ObjectRef, ResourceDigest
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.improvement import public_bundle as pb
from superbrain.domain.improvement.public_bundle import _reconcile as pb_rec
from superbrain.domain.improvement.public_bundle import _schema as pb_schema

_D1, _D2 = "sha256:" + "1" * 64, "sha256:" + "2" * 64
_TS = "2026-12-06T00:00:00.000000Z"
_DEST = "github.com/superbrain/public-skills"


def _ctx() -> tuple[
    pb.PolicyBundleState, pb.SkillCandidate, dict[str, pb.ResourceDistributionEntry],
    pb.SkillResourceInput, pb.SkillRef, pb.O1LicensePolicy,
]:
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


def test_r28_p2_reconcile_containers_and_snapshot_approval_dataclasses_fail_closed() -> None:
    """Reject invalid reconcile containers and element/type corruption across snapshots, registries & approvals."""
    pol, cand, mat, _, sref, _ = _ctx()
    st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                               target_destination=_DEST, published_at=_TS)
    now = datetime(2026, 12, 6, 0, 1, tzinfo=UTC)
    exp_ok = ka.ApprovalMessage(
        pol.store_id, pol.owner_id, pol.trust_generation, ka.ApprovalAction.POLICY_CHANGE,
        pb.reconcile_subject_id(store_id=pol.store_id, trust_generation=pol.trust_generation,
                                observed_manifests=[], repo_policies=pol.repo_policies, o1_policy=pol.o1_policy),
        1, (ResourceDigest("reconcile", _D1),), (), ka.RiskLevel.HIGH, pol.risk_policy_version,
        ka.RecoveryScope.NONE, "nr-r28", now + timedelta(minutes=10))
    cold_pol = dataclasses.replace(pol, reconciliation_required=True)
    cold_lock = pb.LockHwmState(reconciliation_required=True, export_sequence_hwm=0)
    apr_msg = ka.ApprovalMessage(
        pol.store_id, pol.owner_id, pol.trust_generation, ka.ApprovalAction.SKILL_PUBLISH,
        st.approval_subject_id, 1, st.approval_resource_digests, (), ka.RiskLevel.HIGH,
        pol.risk_policy_version, ka.RecoveryScope.NONE, "np-r28", now + timedelta(minutes=10))
    apr = pb.SkillPublishApproval(
        "apr-r28", "dan", ka.ApprovalChannel.PASSKEY_UV, ka.AssuranceLevel.HUMAN_VERIFIED, apr_msg,
        _DEST, st.manifest_digest, dict(st.filtered_bytes_by_path), tuple(r.source_skill_ref for r in st.skill_records))
    out = pb.PublishLifecycleOutcome("exp-r28", pol, pb.LockHwmState(), st.archive, False)
    bad_sref = pb.SkillRef("sk-other", 0, 1, _D2)
    tampered_snap = pb.MainStoreSkillSnapshot(1, {sref: cand}, {_D1: b"tampered-cas-bytes"})
    assert tampered_snap.blob_bytes[_D1] == b"tampered-cas-bytes"

    bad_calls: list[Any] = [
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        known_records_by_sequence=cast(Any, [])),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        known_records_by_sequence=cast(Any, ["bad"])),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        known_records_by_sequence=cast(Any, {1: 123})),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        known_records_by_sequence=cast(Any, {1: "bad"})),
        lambda: pb.reconcile_policy_exports(
            cold_pol, cold_lock, observed_manifests=[], approval=exp_ok, channel=ka.ApprovalChannel.PASSKEY_UV,
            now=now, known_records_by_sequence=cast(Any, [])),
        lambda: pb.reconcile_policy_exports(
            cold_pol, cold_lock, observed_manifests=[], approval=exp_ok, channel=ka.ApprovalChannel.PASSKEY_UV,
            now=now, known_records_by_sequence=cast(Any, ["bad"])),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=cast(Any, 123)),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        additional_revoked_public_ids=cast(Any, "bad")),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        known_records=cast(Any, 123)),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        unemitted_sequences=cast(Any, 123)),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        unemitted_sequences=cast(Any, "")),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        restored_quarantined_digests=cast(Any, "sha256:" + "1" * 64)),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        restored_revoked_rights_digests=cast(Any, {1})),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        restored_revoked_skill_ids=cast(Any, "sk-1")),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        restored_revoked_skill_ids=cast(Any, "")),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        restored_revoked_skill_ids=cast(Any, b"")),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        restored_revoked_skill_ids=cast(Any, "ab")),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        restored_revoked_skill_refs=cast(Any, {sref})),
        lambda: pb_rec.collect_manifest_reconciliation(
            observed_manifests=[], existing_intents=cast(Any, []), existing_rev_public_ids={},
            expected_hwm=0, known_records=[]),
        lambda: pb_rec.collect_manifest_reconciliation(
            observed_manifests=[], existing_intents={}, existing_rev_public_ids=cast(Any, []),
            expected_hwm=0, known_records=[]),
        lambda: pb.MainStoreSkillSnapshot(1, skills=cast(Any, {"bad": cand})),
        lambda: pb.MainStoreSkillSnapshot(1, skills=cast(Any, {sref: "cand"})),
        lambda: pb.MainStoreSkillSnapshot(1, skills={bad_sref: cand}),
        lambda: pb.MainStoreSkillSnapshot(1, blob_bytes={"not-sha": b"x"}),
        lambda: pb.MainStoreSkillSnapshot(1, blob_bytes={_D1: cast(Any, "not-bytes")}),
        lambda: pb.MainStoreSkillSnapshot(1, blob_bytes={_D1: b"x" * (pb.MAX_RESOURCE_BYTES + 1)}),
        lambda: pb.ExternalPublishedRegistry("not a valid destination"),
        lambda: pb.ExternalPublishedRegistry(_DEST, published_bundles=cast(Any, [])),
        lambda: pb.ExternalPublishedRegistry(_DEST, published_bundles=cast(Any, ("bad",))),
        lambda: pb.ExternalPublishedRegistry(_DEST).record_received(cast(Any, "bad")),
        lambda: dataclasses.replace(apr, channel=cast(Any, "passkey_uv")),
        lambda: dataclasses.replace(apr, assurance=cast(Any, "human_verified")),
        lambda: dataclasses.replace(apr, message=cast(Any, "bad-msg")),
        lambda: dataclasses.replace(apr, approved_filtered_bytes=cast(Any, ["skills/clean-skill/SKILL.md"])),
        lambda: dataclasses.replace(apr, approved_filtered_bytes=cast(Any, {123: b"x"})),
        lambda: dataclasses.replace(apr, approved_filtered_bytes=cast(Any, {"skills/clean-skill/SKILL.md": "not-b"})),
        lambda: dataclasses.replace(apr, approved_source_refs=cast(Any, [sref])),
        lambda: dataclasses.replace(apr, approved_source_refs=cast(Any, ("bad-ref",))),
        lambda: dataclasses.replace(st, manifest=cast(Any, "bad")),
        lambda: dataclasses.replace(st, filtered_bytes_by_path=cast(Any, [])),
        lambda: dataclasses.replace(st, skill_records=cast(Any, ("bad",))),
        lambda: dataclasses.replace(out, export_id="bad/id"),
        lambda: dataclasses.replace(out, policy=cast(Any, "bad")),
        lambda: dataclasses.replace(out, lock=cast(Any, "bad")),
        lambda: dataclasses.replace(out, archive=cast(Any, "bad")),
        lambda: dataclasses.replace(out, completed=cast(Any, 1)),
        lambda: pb.skill_publish_subject_id(
            target_destination=_DEST, manifest_digest="bad", source_skill_refs=[sref], filtered_resource_digests=[]),
        lambda: pb.skill_publish_subject_id(
            target_destination=_DEST, manifest_digest=_D1,
            source_skill_refs=cast(Any, 123), filtered_resource_digests=[]),
        lambda: pb.skill_publish_subject_id(
            target_destination=_DEST, manifest_digest=_D1,
            source_skill_refs=[sref], filtered_resource_digests=cast(Any, ["bad"])),
    ]
    for fn in bad_calls:
        with pytest.raises(BrainError) as exc:
            fn()
        assert exc.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(pb.PublicBundleError) as exc_mm:
        dataclasses.replace(st, manifest_digest=_D2)
    assert exc_mm.value.reject_code is pb.RejectCode.APPROVAL_SUBJECT_MISMATCH


def test_r29_p2_1_public_bundle_app_and_domain_entry_points_fail_closed() -> None:
    """Close Round-29 sibling entry-point leaks, StrEnum/memoryview gaps, and bypassed records."""
    pol, cand, mat, _, sref, _ = _ctx()
    lock = pb.LockHwmState()
    st = pb.stage_public_bundle([cand], policy=pol, lock=lock, rights_matrix=mat,
                               target_destination=_DEST, published_at=_TS)
    now = datetime(2026, 12, 6, 0, 1, tzinfo=UTC)
    naive = datetime(2026, 12, 6, 0, 1)
    cold_pol = dataclasses.replace(pol, reconciliation_required=True)
    cold_lock = pb.LockHwmState(reconciliation_required=True, export_sequence_hwm=0)
    exp_ok = ka.ApprovalMessage(
        pol.store_id, pol.owner_id, pol.trust_generation, ka.ApprovalAction.POLICY_CHANGE,
        pb.reconcile_subject_id(store_id=pol.store_id, trust_generation=pol.trust_generation,
                                observed_manifests=[], repo_policies=pol.repo_policies, o1_policy=pol.o1_policy),
        1, (ResourceDigest("reconcile", _D1),), (), ka.RiskLevel.HIGH, pol.risk_policy_version,
        ka.RecoveryScope.NONE, "nr-r29", now + timedelta(minutes=10))
    apr_msg = ka.ApprovalMessage(
        pol.store_id, pol.owner_id, pol.trust_generation, ka.ApprovalAction.SKILL_PUBLISH,
        st.approval_subject_id, 1, st.approval_resource_digests, (), ka.RiskLevel.HIGH,
        pol.risk_policy_version, ka.RecoveryScope.NONE, "np-r29", now + timedelta(minutes=10))
    apr = pb.SkillPublishApproval(
        "apr-r29", "dan", ka.ApprovalChannel.PASSKEY_UV, ka.AssuranceLevel.HUMAN_VERIFIED, apr_msg,
        _DEST, st.manifest_digest, dict(st.filtered_bytes_by_path), tuple(r.source_skill_ref for r in st.skill_records))
    bad_rmap = pb.ResourceExportMapping("skills/clean-skill/SKILL.md", _D1, _D2)
    object.__setattr__(bad_rmap, "bundle_path", "../escape")
    bad_pid = pb.PublicSkillId("clean-skill", _D1)
    object.__setattr__(bad_pid, "public_name", "Bad Name")
    bad_sref = pb.SkillRef("sk-1", 0, 1, _D1)
    object.__setattr__(bad_sref, "skill_id", "bad/id")
    bad_intent_ver = pb.ExportIntentRecord(
        "exp-v1", 1, _DEST, _D1, pb.ExportIntentStatus.EXPORTED, st.skill_records, (), _TS, _TS)
    object.__setattr__(bad_intent_ver, "schema_version", 1)
    bad_intent_dest = pb.ExportIntentRecord(
        "exp-bd", 1, _DEST, _D1, pb.ExportIntentStatus.EXPORTED, st.skill_records, (), _TS, _TS)
    object.__setattr__(bad_intent_dest, "destination", "bad dest")
    assert len(st.archive.files) >= 1

    bad_calls: list[Any] = [
        lambda: pb_app.reconcile_public_bundle_history(
            cold_pol, cold_lock, observed_manifests=[], approval=exp_ok, channel=ka.ApprovalChannel.PASSKEY_UV,
            now=now, known_candidates=cast(Any, "")),
        lambda: pb_app.reconcile_public_bundle_history(
            cold_pol, cold_lock, observed_manifests=[], approval=exp_ok, channel=ka.ApprovalChannel.PASSKEY_UV,
            now=now, known_candidates=cast(Any, "ab")),
        lambda: pb_app.reconcile_public_bundle_history(
            cold_pol, cold_lock, observed_manifests=[], approval=exp_ok, channel=ka.ApprovalChannel.PASSKEY_UV,
            now=now, known_candidates=cast(Any, 123)),
        lambda: pb_app.reconcile_public_bundle_history(
            cold_pol, cold_lock, observed_manifests=cast(Any, 123), approval=exp_ok,
            channel=ka.ApprovalChannel.PASSKEY_UV, now=now),
        lambda: pb_app.reconcile_public_bundle_history(
            cold_pol, cold_lock, observed_manifests=[], approval=exp_ok, channel=ka.ApprovalChannel.PASSKEY_UV,
            now=now, known_candidates_by_sequence=cast(Any, [])),
        lambda: pb_app.reconcile_public_bundle_history(
            cold_pol, cold_lock, observed_manifests=[], approval=exp_ok, channel=ka.ApprovalChannel.PASSKEY_UV,
            now=now, known_candidates_by_sequence=cast(Any, {1: 123})),
        lambda: pb_app.reconcile_public_bundle_history(
            cold_pol, cold_lock, observed_manifests=[], approval=exp_ok, channel=ka.ApprovalChannel.PASSKEY_UV,
            now=now, known_candidates_by_sequence=cast(Any, {1: "ab"})),
        lambda: pb_app_h.match_known_export_records([], cast(Any, "ab")),
        lambda: pb_app_h.match_known_export_records(cast(Any, 123), []),
        lambda: pb_app_h.match_known_export_records_by_sequence([st.manifest], cast(Any, [])),
        lambda: pb_app_h.match_known_export_records_by_sequence([st.manifest], cast(Any, {1: 123})),
        lambda: pb_app_h.match_known_export_records_by_sequence([st.manifest], cast(Any, {1: "ab"})),
        lambda: pb_app_h.collect_candidates_forbidden_tokens(cast(Any, "")),
        lambda: pb_app_h.collect_candidates_forbidden_tokens(cast(Any, "ab")),
        lambda: pb_app_h.sanitize_candidate_public_name(cast(Any, "bad")),
        lambda: pb_app_h.is_text_privacy_clean("ok", forbidden_tokens=cast(Any, 123)),
        lambda: pb_app_h.are_observed_manifests_privacy_clean(cast(Any, "ab")),
        lambda: pb_app_h.is_export_reconcile_required(cast(Any, "bad"), lock),
        lambda: pb.stage_public_bundle(cast(Any, "ab"), policy=pol, lock=lock, rights_matrix=mat,
                                       target_destination=_DEST, published_at=_TS),
        lambda: pb.stage_public_bundle(cast(Any, 123), policy=pol, lock=lock, rights_matrix=mat,
                                       target_destination=_DEST, published_at=_TS),
        lambda: pb.stage_public_bundle([cand], policy=pol, lock=lock, rights_matrix=cast(Any, []),
                                       target_destination=_DEST, published_at=_TS),
        lambda: pb.verify_pre_publish(st, approval=apr, current_candidates=cast(Any, "ab"),
                                      policy=pol, lock=lock, rights_matrix=mat, now=now),
        lambda: pb.verify_pre_publish(st, approval=apr, current_candidates=[cand],
                                      policy=pol, lock=lock, rights_matrix=cast(Any, []), now=now),
        lambda: pb.verify_pre_publish(st, approval=apr, current_candidates=[cand],
                                      policy=pol, lock=lock, rights_matrix=mat, now=naive),
        lambda: pb.compute_skill_source_digest(cast(Any, "ab")),
        lambda: pb.compute_public_skill_bundle_digest("clean-skill", cast(Any, "ab")),
        lambda: pb.publish_approved_bundle(st, export_id="exp-1", approval=apr, current_candidates=[cand],
                                           policy=pol, lock=lock, rights_matrix=mat, now=now, completed_at=_TS,
                                           crash_after_emit_before_complete=cast(Any, 1)),
        lambda: pb_app.build_rights_matrix(policy=pol, sp5_records=cast(Any, "")),
        lambda: pb_app.build_rights_matrix(policy=pol, sp5_records=cast(Any, "ab")),
        lambda: pb_app.build_rights_matrix(policy=pol, standalone_entries=cast(Any, "ab")),
        lambda: pb_app.inspect_public_bundle_readiness(cast(Any, "ab"), policy=pol, lock=lock, rights_matrix=mat,
                                                       target_destination=_DEST, published_at=_TS),
        lambda: pb_app.query_revocation_ledger(pol, lock, known_candidates=cast(Any, "ab")),
        lambda: pb_app.publish_public_bundle_checked(
            st, export_id="exp-1", approval=apr, current_candidates=cast(Any, "ab"),
            policy=pol, lock=lock, rights_matrix=mat, now=now, completed_at=_TS),
        lambda: pb.commit_export_intent(pol, lock, export_id="exp-1", manifest=st.manifest,
                                        skills=cast(Any, 123), nonce="n-1"),
        lambda: pb_rec.validate_intent_skills_closure(st.manifest, cast(Any, "ab")),
        lambda: pb_rec.validate_intent_skills_closure(cast(Any, "bad"), st.skill_records),
        lambda: pb.reconcile_policy_exports(cold_pol, cold_lock, observed_manifests=[], approval=exp_ok,
                                            channel=cast(Any, "passkey_uv"), now=now),
        lambda: pb_rec.validate_reconcile_approval_fields(
            approval=exp_ok, channel=cast(Any, "passkey_uv"), store_id=pol.store_id, owner_id=pol.owner_id,
            trust_generation=pol.trust_generation, risk_policy_version=pol.risk_policy_version,
            used_nonces=pol.used_nonces, now=now, expected_subject=exp_ok.subject_id),
        lambda: pb_rec.validate_reconcile_approval_fields(
            approval=cast(Any, "bad-msg"), channel=ka.ApprovalChannel.PASSKEY_UV, store_id=pol.store_id,
            owner_id=pol.owner_id, trust_generation=pol.trust_generation, risk_policy_version=pol.risk_policy_version,
            used_nonces=pol.used_nonces, now=now, expected_subject=exp_ok.subject_id),
        lambda: pb_rec.validate_reconcile_approval_fields(
            approval=exp_ok, channel=ka.ApprovalChannel.PASSKEY_UV, store_id=pol.store_id, owner_id=pol.owner_id,
            trust_generation=pol.trust_generation, risk_policy_version=pol.risk_policy_version,
            used_nonces=pol.used_nonces, now=naive, expected_subject=exp_ok.subject_id),
        lambda: pb_rec.validate_reconcile_approval_fields(
            approval=exp_ok, channel=ka.ApprovalChannel.PASSKEY_UV, store_id=pol.store_id, owner_id=pol.owner_id,
            trust_generation=pol.trust_generation, risk_policy_version=pol.risk_policy_version,
            used_nonces=cast(Any, "abc"), now=now, expected_subject=exp_ok.subject_id),
        lambda: pb.reconcile_subject_id(store_id="st-pb", trust_generation=1, observed_manifests=[],
                                        unemitted_sequences=cast(Any, memoryview(b"\x01\x02"))),
        lambda: pb_rec._chk_seq(memoryview(b"\x01\x02"), "seq"),
        lambda: dataclasses.replace(pol, export_intents={"exp-bd": bad_intent_dest}),
        lambda: pb_schema._parse_pid(bad_pid),
        lambda: pb_schema._parse_sref(bad_sref),
        lambda: pb.find_affected_public_ids_for_resource(cast(Any, "bad"), _D1),
        lambda: pb.is_skill_or_resource_blocked(cast(Any, "bad"), cand),
        lambda: pb.compute_required_revocations(cast(Any, "bad")),
        lambda: pb.restore_main_store(cast(Any, "bad"), new_writer_epoch=2),
        lambda: pb.restore_policy_store(cast(Any, "bad"), lock, pol),
    ]
    for fn in bad_calls:
        with pytest.raises(BrainError) as exc:
            fn()
        assert exc.value.code is ErrorCode.INVALID_INPUT

    for unsafe_fn in (
        lambda: pb.ExportedSkillRecord(sref, st.skill_records[0].public_id, (bad_rmap,)),
        lambda: pb_schema._parse_rmap(bad_rmap),
    ):
        with pytest.raises(BrainError) as exc_up:
            unsafe_fn()
        assert exc_up.value.code is ErrorCode.UNSAFE_PATH

    st_none, st_dto = pb_app.stage_public_bundle_for_approval(
        cast(Any, "ab"), policy=pol, lock=lock, rights_matrix=mat, target_destination=_DEST, published_at=_TS)
    assert st_none is None and st_dto.outcome == "rejected" and st_dto.error_code == "invalid_input"
    with pytest.raises(BrainError) as exc_uv:
        dataclasses.replace(pol, export_intents={"exp-v1": bad_intent_ver})
    assert exc_uv.value.code is ErrorCode.UNSUPPORTED_VERSION
    with pytest.raises(pb.PublicBundleError) as exc_ext:
        pb.ExternalPublishedRegistry("github.com/other/repo", published_bundles=(st.archive,))
    assert exc_ext.value.reject_code is pb.RejectCode.APPROVAL_DESTINATION_MISMATCH
