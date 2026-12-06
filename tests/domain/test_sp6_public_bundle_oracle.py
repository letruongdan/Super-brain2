"""Executable SP6 Stream C oracle tests verifying public bundle staging, filtering, approvals, and Case 104."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest

from superbrain.application import sp6_public_bundle as app
from superbrain.core._kernel_approval import (
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RecoveryScope,
    RiskLevel,
    assurance_for,
)
from superbrain.core._kernel_base import LineageRef, ObjectRef, ResourceDigest
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.improvement import public_bundle as pb

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "sp6" / "public_bundle"
NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=UTC)
PUBLISHED_AT = "2026-12-06T12:00:00.000000Z"
COMPLETED_AT = "2026-12-06T12:00:05.000000Z"
DEST = "github.com/superbrain-public/skills"
STORE_ID, OWNER_ID, SIGNER_ID = "store-sp6-oracle", "own-alpha-1", "owner-signer-1"
JsonDict = dict[str, object]


def _load(name: str) -> JsonDict:
    data = json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return cast(JsonDict, data)


def _s(obj: JsonDict, key: str) -> str:
    val = obj[key]
    assert isinstance(val, str)
    return val


def _os(obj: JsonDict, key: str) -> str | None:
    val = obj[key]
    assert val is None or isinstance(val, str)
    return val


def _i(obj: JsonDict, key: str) -> int:
    val = obj[key]
    assert type(val) is int
    return val


def _b(obj: JsonDict, key: str) -> bool:
    val = obj[key]
    assert isinstance(val, bool)
    return val


def _dl(obj: object) -> list[JsonDict]:
    assert isinstance(obj, list)
    return [cast(JsonDict, x) for x in obj]


def _sl(obj: object) -> list[str]:
    assert isinstance(obj, list)
    return [str(x) for x in obj]


def _build_resources(
    rows: list[JsonDict],
) -> tuple[dict[str, pb.SkillResourceInput], dict[str, pb.ResourceDistributionEntry], list[pb.Sp5InventoryRecord]]:
    inputs: dict[str, pb.SkillResourceInput] = {}
    standalone: list[pb.ResourceDistributionEntry] = []
    sp5: list[pb.Sp5InventoryRecord] = []
    for row in rows:
        key, raw_s, dig = _s(row, "resource_key"), _s(row, "content_utf8"), _s(row, "source_digest")
        raw = raw_s.encode("utf-8")
        assert digest_bytes(raw) == dig
        inputs[key] = pb.SkillResourceInput(
            _s(row, "rel_path"), raw, dig, _b(row, "executable"), _b(row, "command_reference")
        )
        mode = _s(row, "rights_source")
        if mode == "standalone":
            standalone.append(
                pb.ResourceDistributionEntry(
                    dig, pb.ResourceOrigin(_s(row, "origin")), pb.RightsStatus(_s(row, "rights_status")),
                    _os(row, "license_spdx"), _b(row, "redistribution_permitted"),
                    _b(row, "provenance_verified"), _os(row, "attribution"),
                )
            )
        elif mode == "sp5_inventory":
            sp5.append(
                pb.Sp5InventoryRecord(
                    _s(row, "catalog_entry_id"), dig, _s(row, "sp5_source_kind"),
                    _b(row, "provenance_verified"), _os(row, "license_spdx"),
                    _b(row, "redistribution_permitted"), _b(row, "redistribution_permitted"), _os(row, "attribution"),
                )
            )
    matrix: dict[str, pb.ResourceDistributionEntry] = {r.resource_digest: r.to_distribution_entry() for r in sp5}
    matrix.update({e.resource_digest: e for e in standalone})
    return inputs, matrix, sp5


def _cand(spec: JsonDict, inputs: dict[str, pb.SkillResourceInput], *, owner_id: str = OWNER_ID) -> pb.SkillCandidate:
    resources = tuple(inputs[k] for k in _sl(spec["resource_keys"]))
    lineage = frozenset(
        LineageRef(
            owner_id=owner_id, repo_id=rid,
            source=ObjectRef(kind="skill_blob", id=f"obj-{rid}-{_s(spec, 'public_name')}",
                             revision=1, digest=resources[0].source_digest),
        )
        for rid in _sl(spec.get("lineage_repos", ["repo-public-ok"]))
    )
    return pb.SkillCandidate(
        skill_ref=pb.SkillRef(
            _s(spec, "skill_id"), _i(spec, "revision_epoch"), _i(spec, "revision"),
            pb.compute_skill_source_digest(resources),
        ),
        public_name=_s(spec, "public_name"), summary=_s(spec, "summary"), owner_id=owner_id,
        scope=pb.SkillScope(_s(spec, "scope")) if "scope" in spec else pb.SkillScope.OWNER,
        lifecycle_state=(
            pb.SkillLifecycleState(_s(spec, "lifecycle_state"))
            if "lifecycle_state" in spec else pb.SkillLifecycleState.ACTIVE
        ),
        resources=resources, lineage=lineage,
        unknown_source=_b(spec, "unknown_source") if "unknown_source" in spec else False,
        internal_forbidden_tokens=tuple(_sl(spec.get("internal_forbidden_tokens", []))),
    )


def _sign_pub(
    staged: pb.StagedPublicBundle, policy: pb.PolicyBundleState, refs: tuple[pb.SkillRef, ...], *, nonce: str,
    channel: ApprovalChannel = ApprovalChannel.PASSKEY_UV, destination: str = DEST, expired: bool = False,
) -> pb.SkillPublishApproval:
    msg = ApprovalMessage(
        store_id=policy.store_id, owner_id=policy.owner_id, trust_generation=policy.trust_generation,
        action=ApprovalAction.SKILL_PUBLISH, subject_id=staged.approval_subject_id, subject_revision=1,
        resource_digests=staged.approval_resource_digests, target_files=(), risk_level=RiskLevel.HIGH,
        risk_policy_version=policy.risk_policy_version, recovery_scope=RecoveryScope.NONE,
        nonce=nonce, expires_at=NOW - timedelta(seconds=1) if expired else NOW + timedelta(minutes=5),
    )
    return pb.SkillPublishApproval(
        f"apr-{nonce}", SIGNER_ID, channel, assurance_for(channel), msg,
        destination, staged.manifest_digest, dict(staged.filtered_bytes_by_path), refs,
    )


def _sign_rec(policy: pb.PolicyBundleState, subject_id: str, *, nonce: str) -> ApprovalMessage:
    return ApprovalMessage(
        store_id=policy.store_id, owner_id=policy.owner_id, trust_generation=policy.trust_generation,
        action=ApprovalAction.POLICY_CHANGE, subject_id=subject_id, subject_revision=1,
        resource_digests=(), target_files=(), risk_level=RiskLevel.HIGH,
        risk_policy_version=policy.risk_policy_version, recovery_scope=RecoveryScope.NONE,
        nonce=nonce, expires_at=NOW + timedelta(minutes=5),
    )


def _base_policy(owner_id: str = OWNER_ID) -> pb.PolicyBundleState:
    return pb.PolicyBundleState(
        store_id=STORE_ID, owner_id=owner_id, trust_generation=1,
        o1_policy=pb.O1LicensePolicy(pb.O1DecisionStatus.FIXTURE_PROVISIONAL, "Apache-2.0"),
        repo_policies={
            "repo-public-ok": pb.RepoExportPolicy("repo-public-ok", owner_id, True, True),
            "repo-egress-off": pb.RepoExportPolicy("repo-egress-off", owner_id, False, True),
            "repo-export-off": pb.RepoExportPolicy("repo-export-off", owner_id, True, False),
        },
    )


def _assert_no_leaks(archive_text: str) -> None:
    for tok in (
        '"skill_id"', '"revision_epoch"', '"owner_id"', '"repo_id"', '"checkout_id"', '"task_id"',
        '"evidence"', '"lineage"', '"sp5_inventory_ref"', "sk-internal-secret-99",
        "chk-internal-01", "ev-internal-02", "own-alpha-1", "repo-public-ok",
    ):
        assert tok not in archive_text


def test_fixtures_pin_spec_and_open_decisions() -> None:
    expected_ids = {d.decision_id for d in app.DEFAULT_OPEN_POLICY_DECISIONS}
    assert len(expected_ids) == 5
    for fname, list_key in (
        ("manifest_and_rights_cases.json", "cases"),
        ("revocation_crash_restore_cases.json", "scenarios"),
    ):
        fx = _load(fname)
        assert fx["spec_path"] == pb.SPEC_PATH and fx["spec_sha256"] == pb.SPEC_SHA256
        assert fx["base_commit"] == pb.BASE_COMMIT
        assert {_s(d, "decision_id") for d in _dl(fx["open_policy_decisions"])} == expected_ids
        for item in _dl(fx[list_key]):
            assert _dl(item["open_policy_decisions"]), f"missing open decisions in {item}"


def test_manifest_rights_matrix_and_fail_closed_twins() -> None:
    fx = _load("manifest_and_rights_cases.json")
    inputs, matrix, sp5 = _build_resources(_dl(fx["resources"]))
    built, report = app.build_rights_matrix(
        policy=_base_policy(), standalone_entries=[e for e in matrix.values() if e.sp5_inventory_ref is None],
        sp5_records=sp5,
    )
    assert len(built) == report.total_resources and report.verified_count == 8
    assert report.to_json() == canonical_json(report.to_dict())
    real_filter = app.make_privacy_public_filter()

    for case in _dl(fx["cases"]):
        cid = _s(case, "case_id")
        cspec, o1_spec = cast(JsonDict, case["candidate"]), cast(JsonDict, case["o1_policy"])
        repos = {
            _s(r, "repo_id"): pb.RepoExportPolicy(
                _s(r, "repo_id"), _s(r, "owner_id"), _b(r, "provider_egress"), _b(r, "public_export_allowed")
            )
            for r in _dl(case["repo_policies"])
        }
        q_digs = frozenset(inputs[k].source_digest for k in _sl(case["quarantine_resource_keys"]))
        o1 = pb.O1LicensePolicy(
            pb.O1DecisionStatus(_s(o1_spec, "decision_status")), _os(o1_spec, "bundle_license_spdx")
        )
        pol = pb.PolicyBundleState(
            store_id=STORE_ID, owner_id=_s(case, "policy_owner_id"), trust_generation=1,
            repo_policies=repos, quarantined_digests=q_digs, o1_policy=o1,
        )
        cand = _cand(cspec, inputs, owner_id=_s(cspec, "owner_id"))
        blobs = {r.source_digest: r.raw_bytes for r in cand.resources}
        store = pb.MainStoreSkillSnapshot(1, {cand.skill_ref: cand}, blobs)
        staged, st_dto = app.stage_public_bundle_for_approval(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=built,
            target_destination=DEST, published_at=PUBLISHED_AT, filter_fn=real_filter, main_store=store,
        )
        mut = cast(JsonDict | None, case["post_sign_mutation"])
        apr_over = cast(JsonDict | None, case["approval_override"])
        if staged is None:
            assert _s(case, "kind") == "negative" and st_dto.outcome == "rejected"
            assert st_dto.reject_code == _s(case, "expected_reject_code"), cid
            continue

        assert mut is not None or apr_over is not None or _s(case, "kind") == "positive", cid
        ch = (
            ApprovalChannel(_s(apr_over, "channel"))
            if apr_over and "channel" in apr_over else ApprovalChannel.PASSKEY_UV
        )
        dst = _s(apr_over, "destination") if apr_over and "destination" in apr_over else DEST
        exp_flag = _b(apr_over, "expired") if apr_over and "expired" in apr_over else False
        apr = _sign_pub(staged, pol, (cand.skill_ref,), nonce=f"n-{cid}", channel=ch, destination=dst, expired=exp_flag)
        cur_cand, cur_store = cand, store
        if mut is not None:
            new_b = _s(mut, "new_text").encode("utf-8")
            if _s(mut, "kind") == "candidate_byte_edit":
                rel = _s(mut, "rel_path")
                edited = tuple(
                    pb.SkillResourceInput(r.rel_path, new_b, digest_bytes(new_b)) if r.rel_path == rel else r
                    for r in cand.resources
                )
                cur_cand = pb.SkillCandidate(
                    pb.SkillRef(cand.skill_ref.skill_id, cand.skill_ref.revision_epoch,
                                cand.skill_ref.revision, pb.compute_skill_source_digest(edited)),
                    cand.public_name, cand.summary, cand.owner_id, cand.scope,
                    cand.lifecycle_state, edited, cand.lineage,
                )
            else:
                rk = _s(mut, "resource_key")
                cur_store = pb.MainStoreSkillSnapshot(
                    1, store.skills, {**store.blob_bytes, inputs[rk].source_digest: new_b}
                )
        out, pub_dto = app.publish_public_bundle_checked(
            staged, export_id=f"exp-{cid}", approval=apr, current_candidates=[cur_cand], policy=pol,
            lock=pb.LockHwmState(), rights_matrix=built, now=NOW, completed_at=COMPLETED_AT,
            filter_fn=real_filter, main_store=cur_store,
        )
        if _s(case, "kind") == "positive":
            assert out is not None and pub_dto.outcome == "published" and pub_dto.leak_scan_passed
            assert pub_dto.public_skill_ids == (_s(case, "expected_public_id"),)
            assert pub_dto.to_json() == canonical_json(pub_dto.to_dict())
            _assert_no_leaks(json.dumps(out.archive.to_dict(), sort_keys=True))
        else:
            assert out is None and pub_dto.reject_code == _s(case, "expected_reject_code"), cid


def test_public_id_ignores_internal_epochs_and_readiness() -> None:
    fx = _load("manifest_and_rights_cases.json")
    inputs, matrix, _ = _build_resources(_dl(fx["resources"]))
    pol = _base_policy()
    base: JsonDict = {
        "revision": 42, "public_name": "clean-guide", "summary": "Same public bytes.",
        "resource_keys": ["res_clean_skill", "res_third_party_mit", "res_sp5_verified"],
    }
    ca = _cand({**base, "skill_id": "sk-a", "revision_epoch": 1}, inputs)
    cb = _cand({**base, "skill_id": "sk-b", "revision_epoch": 88}, inputs)
    sa, _ = app.stage_public_bundle_for_approval([ca], policy=pol, lock=pb.LockHwmState(), rights_matrix=matrix,
                                                target_destination=DEST, published_at=PUBLISHED_AT)
    sb, _ = app.stage_public_bundle_for_approval([cb], policy=pol, lock=pb.LockHwmState(), rights_matrix=matrix,
                                                target_destination=DEST, published_at=PUBLISHED_AT)
    assert sa is not None and sb is not None
    assert sa.manifest.skills[0].public_id == sb.manifest.skills[0].public_id
    assert sa.manifest_digest == sb.manifest_digest and sa.approval_subject_id != sb.approval_subject_id
    rdy = app.inspect_public_bundle_readiness(
        [ca], policy=pol, lock=pb.LockHwmState(), rights_matrix=matrix,
        target_destination=DEST, published_at=PUBLISHED_AT,
    )
    assert rdy.ready_for_staging
    assert json.loads(rdy.to_json())["real_api_prerequisites"] == list(app.REAL_API_PREREQUISITES)


def _rev_ctx() -> tuple[
    JsonDict, dict[str, pb.SkillResourceInput], dict[str, pb.ResourceDistributionEntry],
    pb.PolicyBundleState, dict[str, pb.SkillCandidate],
]:
    m_fx, rev_fx = _load("manifest_and_rights_cases.json"), _load("revocation_crash_restore_cases.json")
    inputs, matrix, _ = _build_resources(_dl(m_fx["resources"]))
    raw_skills = cast(JsonDict, rev_fx["skills"])
    return rev_fx, inputs, matrix, _base_policy(), {k: _cand(cast(JsonDict, raw_skills[k]), inputs) for k in raw_skills}


def _pub(
    cand: pb.SkillCandidate, *, pol: pb.PolicyBundleState, lock: pb.LockHwmState,
    matrix: dict[str, pb.ResourceDistributionEntry], export_id: str, nonce: str,
    main_store: pb.MainStoreSkillSnapshot | None = None, reg: list[pb.ExternalPublishedRegistry] | None = None,
    crash: bool = False,
) -> tuple[pb.PolicyBundleState, pb.LockHwmState, pb.PublicBundleArchive, pb.SkillPublishApproval]:
    st, _ = app.stage_public_bundle_for_approval(
        [cand], policy=pol, lock=lock, rights_matrix=matrix,
        target_destination=DEST, published_at=PUBLISHED_AT, main_store=main_store,
    )
    assert st is not None
    apr = _sign_pub(st, pol, (cand.skill_ref,), nonce=nonce)
    def emit_cb(arch: pb.PublicBundleArchive) -> None:
        if reg is not None:
            reg[0] = reg[0].record_received(arch)
    out, _ = app.publish_public_bundle_checked(
        st, export_id=export_id, approval=apr, current_candidates=[cand], policy=pol, lock=lock,
        rights_matrix=matrix, now=NOW, completed_at=COMPLETED_AT, main_store=main_store,
        emit_fn=emit_cb if reg is not None else None, crash_after_emit_before_complete=crash,
    )
    assert out is not None
    return out.policy, out.lock, out.archive, apr


def test_case104_crash_main_restore_and_component_quarantine() -> None:
    rev_fx, inputs, matrix, pol, cands = _rev_ctx()
    scens = {s["scenario_id"]: s for s in _dl(rev_fx["scenarios"])}
    s_crash = scens["case104_crash_after_emit_before_complete"]
    s_main = scens["case104_backup_main_export_quarantine_restore_main"]
    s_comp = scens["case104_component_quarantine_restore_main"]

    reg = [pb.ExternalPublishedRegistry(DEST)]
    p_crash, l_crash, _, apr = _pub(cands["skill_r"], pol=pol, lock=pb.LockHwmState(), matrix=matrix,
                                    export_id="exp-104a", nonce="n-104a", reg=reg, crash=True)
    assert len(reg[0].published_bundles) == 1 and l_crash.export_sequence_hwm == 1
    assert p_crash.export_intents["exp-104a"].status is pb.ExportIntentStatus.MAYBE_EXPORTED
    assert p_crash.next_bundle_sequence == _i(s_crash, "expected_next_bundle_sequence")
    revs = pb.compute_required_revocations(
        pb.revoke_skill_id(p_crash, cands["skill_r"].skill_ref.skill_id, revoked_at=COMPLETED_AT),
        fallback_timestamp=COMPLETED_AT,
    )
    assert len(revs) == 1 and revs[0].reason_code.value == _s(s_crash, "expected_revocation_reason_on_withdraw")
    st_r, _ = app.stage_public_bundle_for_approval(
        [cands["skill_r"]], policy=pol, lock=pb.LockHwmState(),
        rights_matrix=matrix, target_destination=DEST, published_at=PUBLISHED_AT,
    )
    assert st_r is not None
    _, rep_dto = app.publish_public_bundle_checked(
        st_r, export_id="exp-104a-dup", approval=apr, current_candidates=[cands["skill_r"]],
        policy=p_crash, lock=l_crash, rights_matrix=matrix, now=NOW, completed_at=COMPLETED_AT,
    )
    assert rep_dto.reject_code == pb.RejectCode.APPROVAL_INVALID.value
    done = pb.record_export_completed(p_crash, export_id="exp-104a", completed_at=COMPLETED_AT)
    assert done.export_intents["exp-104a"].status.value == _s(s_crash, "expected_status_after_replay_complete")
    assert pb.record_export_completed(done, export_id="exp-104a", completed_at=COMPLETED_AT) == done

    sr, sc = cands["skill_r"], cands["skill_clean"]
    bkp = pb.MainStoreSkillSnapshot(_i(s_main, "backup_restore_epoch"), {sr.skill_ref: sr},
                                    {r.source_digest: r.raw_bytes for r in sr.resources})
    pr, lr, arch_r, _ = _pub(sr, pol=pol, lock=pb.LockHwmState(), matrix=matrix,
                             export_id="exp-104b", nonce="n-104b", main_store=bkp)
    pq = pb.revoke_skill_id(
        pb.quarantine_digest(pr, sr.skill_ref.digest), sr.skill_ref.skill_id, revoked_at=COMPLETED_AT
    )
    with pytest.raises(BrainError):
        pb.restore_main_store(bkp, new_writer_epoch=1)
    restored = pb.restore_main_store(bkp, new_writer_epoch=_i(s_main, "restored_writer_epoch"))
    _, re_dto = app.stage_public_bundle_for_approval(
        [sr], policy=pq, lock=lr, rights_matrix=matrix,
        target_destination=DEST, published_at=PUBLISHED_AT, main_store=restored,
    )
    assert re_dto.reject_code == _s(s_main, "expected_reexport_reject_code")
    nxt_st, _ = app.stage_public_bundle_for_approval(
        [sc], policy=pq, lock=lr, rights_matrix=matrix, target_destination=DEST, published_at=COMPLETED_AT
    )
    assert nxt_st is not None and nxt_st.manifest.revocations[0].public_id == arch_r.manifest.skills[0].public_id

    pc, lc = pol, pb.LockHwmState()
    for idx, name in enumerate(("skill_alpha", "skill_beta"), start=1):
        pc, lc, _, _ = _pub(
            cands[name], pol=pc, lock=lc, matrix=matrix, export_id=f"exp-104c-{idx}", nonce=f"n-104c-{idx}"
        )
    s_dig = inputs[_s(s_comp, "quarantined_resource_key")].source_digest
    pcq = pb.quarantine_digest(pc, s_dig)
    _ = pb.restore_main_store(pb.MainStoreSkillSnapshot(1, {}, {}), new_writer_epoch=2)
    affected = pb.find_affected_public_ids_for_resource(pcq, s_dig)
    assert {pid.public_name for pid in affected} == set(_sl(s_comp["affected_public_names"]))
    ledger = app.query_revocation_ledger(pcq, lc, fallback_timestamp=COMPLETED_AT)
    assert {e.public_name for e in ledger.active_revocations} == set(_sl(s_comp["affected_public_names"]))
    assert all(e.reason_code == _s(s_comp, "expected_revocation_reason") for e in ledger.active_revocations)
    assert ledger.to_json() == canonical_json(ledger.to_dict())
    _, cq_dto = app.stage_public_bundle_for_approval([cands["skill_alpha"]], policy=pcq, lock=lc, rights_matrix=matrix,
                                                     target_destination=DEST, published_at=COMPLETED_AT)
    assert cq_dto.reject_code == _s(s_comp, "expected_restage_reject_code")
    r_pol = pb.revoke_distribution_rights(pc, s_dig, revoked_at=COMPLETED_AT)
    assert {r.reason_code for r in pb.compute_required_revocations(r_pol)} == {
        pb.RevocationReasonCode.DISTRIBUTION_RIGHTS_REVOKED
    }


def test_case104_policy_restore_and_post_sign_revocation() -> None:
    rev_fx, _, matrix, backup_pol, cands = _rev_ctx()
    scens = {s["scenario_id"]: s for s in _dl(rev_fx["scenarios"])}
    s_loss = scens["case104_policy_restore_loses_export_history_and_repeats"]
    s_stale = scens["case104_revoke_published_after_next_manifest_signed"]
    reg = [pb.ExternalPublishedRegistry(DEST)]
    pol1, lock1, arch1, _ = _pub(cands["skill_r"], pol=backup_pol, lock=pb.LockHwmState(), matrix=matrix,
                                 export_id="exp-loss-1", nonce="n-loss-1", reg=reg)
    live_pol, live_lock = pol1, lock1
    gens: list[int] = []
    for _ in range(_i(s_loss, "restore_iterations")):
        live_pol, live_lock = pb.restore_policy_store(live_pol, live_lock, backup_pol)
        gens.append(live_pol.trust_generation)
        assert live_pol.reconciliation_required and live_lock.reconciliation_required
    assert gens == [2, 3, 4]
    _, blk_dto = app.stage_public_bundle_for_approval(
        [cands["skill_clean"]], policy=live_pol, lock=live_lock,
        rights_matrix=matrix, target_destination=DEST, published_at=COMPLETED_AT,
    )
    assert blk_dto.reject_code == _s(s_loss, "expected_blocked_reject_code")

    obs = [b.manifest for b in reg[0].published_bundles]
    r1_pid = arch1.manifest.skills[0].public_id
    sub_no_match = pb.reconcile_subject_id(
        store_id=live_pol.store_id, trust_generation=live_pol.trust_generation,
        observed_manifests=obs, additional_revoked_public_ids=(r1_pid,),
    )
    _, _, nomatch_dto = app.reconcile_public_bundle_history(
        live_pol, live_lock, observed_manifests=obs, approval=_sign_rec(live_pol, sub_no_match, nonce="n-rec-0"),
        channel=ApprovalChannel.PASSKEY_UV, now=NOW, additional_revoked_public_ids=(r1_pid,),
    )
    assert r1_pid.canonical_id in nomatch_dto.revoked_public_ids
    sub_id = pb.reconcile_subject_id(
        store_id=live_pol.store_id, trust_generation=live_pol.trust_generation, observed_manifests=obs
    )
    rec_pol, rec_lock, rec_dto = app.reconcile_public_bundle_history(
        live_pol, live_lock, observed_manifests=obs, approval=_sign_rec(live_pol, sub_id, nonce="n-rec-1"),
        channel=ApprovalChannel.PASSKEY_UV, now=NOW, known_candidates=[cands["skill_r"]],
    )
    assert rec_dto.outcome == "reconciled" and not rec_pol.reconciliation_required and rec_pol.next_bundle_sequence == 2

    sc = cands["skill_clean"]
    st2, _ = app.stage_public_bundle_for_approval(
        [sc], policy=rec_pol, lock=rec_lock, rights_matrix=matrix, target_destination=DEST, published_at=COMPLETED_AT
    )
    assert st2 is not None and not st2.manifest.revocations
    def pub_c(st: pb.StagedPublicBundle, eid: str, apr: pb.SkillPublishApproval, p: pb.PolicyBundleState) -> str | None:
        _, dto = app.publish_public_bundle_checked(
            st, export_id=eid, approval=apr, current_candidates=[sc], policy=p, lock=rec_lock,
            rights_matrix=matrix, now=NOW, completed_at=COMPLETED_AT,
        )
        return dto.reject_code if dto.outcome == "rejected" else f"ok:{len(dto.revoked_public_ids)}"

    assert pub_c(st2, "exp-old", _sign_pub(st2, backup_pol, (sc.skill_ref,), nonce="n-og"), rec_pol) == (
        pb.RejectCode.APPROVAL_TRUST_GENERATION_MISMATCH.value
    )
    apr2_stale = _sign_pub(st2, rec_pol, (sc.skill_ref,), nonce="n-seq2-stale")
    pol_rev = pb.revoke_skill_id(rec_pol, cands["skill_r"].skill_ref.skill_id, revoked_at=COMPLETED_AT)
    assert pub_c(st2, "exp-seq2-bad", apr2_stale, pol_rev) == _s(s_stale, "expected_stale_reject_code")

    st2_new, _ = app.stage_public_bundle_for_approval(
        [sc], policy=pol_rev, lock=rec_lock, rights_matrix=matrix, target_destination=DEST, published_at=COMPLETED_AT
    )
    assert st2_new is not None and st2_new.manifest.revocations[0].public_id == arch1.manifest.skills[0].public_id
    assert pub_c(st2_new, "exp-seq2-reuse", apr2_stale, pol_rev) == _s(s_stale, "expected_reused_sig_reject_code")
    assert pub_c(st2_new, "exp-seq2-ok", _sign_pub(st2_new, pol_rev, (sc.skill_ref,), nonce="n-ok"), pol_rev) == "ok:1"
    bad_dup = [obs[0], pb.PublicBundleManifest(1, COMPLETED_AT, DEST, "Apache-2.0", st2_new.manifest.skills, ())]
    dup_sub = pb.reconcile_subject_id(
        store_id=live_pol.store_id, trust_generation=live_pol.trust_generation, observed_manifests=bad_dup
    )
    with pytest.raises(BrainError):
        app.reconcile_public_bundle_history(
            live_pol, live_lock, observed_manifests=bad_dup,
            approval=_sign_rec(live_pol, dup_sub, nonce="n-dup"), channel=ApprovalChannel.PASSKEY_UV, now=NOW,
        )
    assert isinstance(ResourceDigest, type) and ErrorCode.INVALID_INPUT.value == "invalid_input"
