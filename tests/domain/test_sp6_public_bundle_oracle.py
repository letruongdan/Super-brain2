"""Executable SP6 Stream C oracle tests verifying public bundle staging, filtering, approvals, and Case 104."""

from __future__ import annotations

import base64
import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest

from superbrain.application import sp6_public_bundle as app
from superbrain.core import _kernel_approval as ka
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
    assert isinstance(data := json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8")), dict)
    return cast(JsonDict, data)
def _s(o: JsonDict, k: str) -> str:
    assert isinstance(v := o[k], str)
    return v
def _os(o: JsonDict, k: str) -> str | None:
    assert (v := o[k]) is None or isinstance(v, str)
    return v
def _i(o: JsonDict, k: str) -> int:
    assert type(v := o[k]) is int
    return v
def _b(o: JsonDict, k: str) -> bool:
    assert isinstance(v := o[k], bool)
    return v
def _dl(o: object) -> list[JsonDict]:
    assert isinstance(o, list)
    return [cast(JsonDict, x) for x in o]
def _sl(o: object) -> list[str]:
    assert isinstance(o, list)
    return [str(x) for x in o]
def _mk_hooks(
    tr: list[str], pol: pb.PolicyBundleState, mat: Mapping[str, pb.ResourceDistributionEntry],
    ms: pb.MainStoreSkillSnapshot | None,
):
    st_live = [(pol, pb.LockHwmState())]
    def em(_a: pb.PublicBundleArchive) -> bool:
        tr.append("emit")
        return True
    def cm(p: pb.PolicyBundleState, lk: pb.LockHwmState) -> None:
        st_live[0] = (p, lk)
        tr.append("commit")
    return em, cm, (lambda _p, _b: tr.append("done")), (lambda: (st_live[0][0], mat, ms, st_live[0][1]))


def _build_resources(
    rows: list[JsonDict],
) -> tuple[dict[str, pb.SkillResourceInput], dict[str, pb.ResourceDistributionEntry], list[pb.Sp5InventoryRecord]]:
    inputs: dict[str, pb.SkillResourceInput] = {}
    standalone: list[pb.ResourceDistributionEntry] = []
    sp5: list[pb.Sp5InventoryRecord] = []
    for row in rows:
        key, dig = _s(row, "resource_key"), _s(row, "source_digest")
        raw = (base64.b64decode(_s(row, "content_base64"))
               if "content_base64" in row else _s(row, "content_utf8").encode())
        assert digest_bytes(raw) == dig
        inputs[key] = pb.SkillResourceInput(_s(row, "rel_path"), raw, dig, _b(row, "executable"),
                                            _b(row, "command_reference"))
        mode = _s(row, "rights_source")
        if mode == "standalone":
            standalone.append(pb.ResourceDistributionEntry(
                dig, pb.ResourceOrigin(_s(row, "origin")), pb.RightsStatus(_s(row, "rights_status")),
                _os(row, "license_spdx"), _b(row, "redistribution_permitted"),
                _b(row, "provenance_verified"), _os(row, "attribution")))
        elif mode == "sp5_inventory":
            sp5.append(pb.Sp5InventoryRecord(
                _s(row, "catalog_entry_id"), dig, _s(row, "sp5_source_kind"), _b(row, "provenance_verified"),
                _os(row, "license_spdx"), _b(row, "license_verified"), _b(row, "redistribution_allowed"),
                _os(row, "attribution")))
    matrix: dict[str, pb.ResourceDistributionEntry] = {r.resource_digest: r.to_distribution_entry() for r in sp5}
    matrix.update({e.resource_digest: e for e in standalone})
    return inputs, matrix, sp5


def _cand(spec: JsonDict, inputs: dict[str, pb.SkillResourceInput], *, owner_id: str = OWNER_ID) -> pb.SkillCandidate:
    resources = tuple(inputs[k] for k in _sl(spec["resource_keys"]))
    lineage = frozenset(
        LineageRef(owner_id=owner_id, repo_id=rid, source=ObjectRef(
            kind="skill_blob", id=f"obj-{rid}-{_s(spec, 'public_name')}",
            revision=1, digest=resources[0].source_digest))
        for rid in _sl(spec.get("lineage_repos", ["repo-public-ok"])))
    src_dig = pb.compute_skill_source_digest(resources)
    if "source_digest" in spec:
        assert src_dig == _s(spec, "source_digest")
    return pb.SkillCandidate(
        skill_ref=pb.SkillRef(_s(spec, "skill_id"), _i(spec, "revision_epoch"), _i(spec, "revision"), src_dig),
        public_name=_s(spec, "public_name"), summary=_s(spec, "summary"), owner_id=owner_id,
        scope=pb.SkillScope(_s(spec, "scope")) if "scope" in spec else pb.SkillScope.OWNER,
        lifecycle_state=(pb.SkillLifecycleState(_s(spec, "lifecycle_state"))
                         if "lifecycle_state" in spec else pb.SkillLifecycleState.ACTIVE),
        resources=resources, lineage=lineage,
        unknown_source=_b(spec, "unknown_source") if "unknown_source" in spec else False,
        internal_forbidden_tokens=tuple(_sl(spec.get("internal_forbidden_tokens", []))))


def _sign_pub(
    staged: pb.StagedPublicBundle, policy: pb.PolicyBundleState, refs: tuple[pb.SkillRef, ...], *, nonce: str,
    channel: ka.ApprovalChannel = ka.ApprovalChannel.PASSKEY_UV, destination: str = DEST, expired: bool = False,
) -> pb.SkillPublishApproval:
    msg = ka.ApprovalMessage(
        store_id=policy.store_id, owner_id=policy.owner_id, trust_generation=policy.trust_generation,
        action=ka.ApprovalAction.SKILL_PUBLISH, subject_id=staged.approval_subject_id, subject_revision=1,
        resource_digests=staged.approval_resource_digests, target_files=(), risk_level=ka.RiskLevel.HIGH,
        risk_policy_version=policy.risk_policy_version, recovery_scope=ka.RecoveryScope.NONE,
        nonce=nonce, expires_at=NOW - timedelta(seconds=1) if expired else NOW + timedelta(minutes=5),
    )
    return pb.SkillPublishApproval(
        f"apr-{nonce}", SIGNER_ID, channel, ka.assurance_for(channel), msg,
        destination, staged.manifest_digest, dict(staged.filtered_bytes_by_path), refs,
    )


def _sign_rec(policy: pb.PolicyBundleState, subject_id: str, *, nonce: str) -> ka.ApprovalMessage:
    return ka.ApprovalMessage(
        policy.store_id, policy.owner_id, policy.trust_generation, ka.ApprovalAction.POLICY_CHANGE, subject_id, 1,
        (), (), ka.RiskLevel.HIGH, policy.risk_policy_version, ka.RecoveryScope.NONE, nonce, NOW + timedelta(minutes=5))
def _base_policy(owner_id: str = OWNER_ID) -> pb.PolicyBundleState:
    return pb.PolicyBundleState(
        STORE_ID, owner_id, 1, pb.O1LicensePolicy(pb.O1DecisionStatus.FIXTURE_PROVISIONAL, "Apache-2.0"),
        repo_policies={"repo-public-ok": pb.RepoExportPolicy("repo-public-ok", owner_id, True, True),
                       "repo-egress-off": pb.RepoExportPolicy("repo-egress-off", owner_id, False, True),
                       "repo-export-off": pb.RepoExportPolicy("repo-export-off", owner_id, True, False)})
def _assert_no_leaks(archive_text: str) -> None:
    toks = ('"skill_id"', '"revision_epoch"', '"owner_id"', '"repo_id"', '"checkout_id"', '"task_id"', '"evidence"',
            '"lineage"', '"sp5_inventory_ref"', "sk-internal-secret-99", "chk-internal-01", "ev-internal-02",
            "own-alpha-1", "repo-public-ok")
    assert all(tok not in archive_text for tok in toks)
def test_fixtures_pin_spec_and_open_decisions() -> None:
    expected_ids = {d.decision_id for d in app.DEFAULT_OPEN_POLICY_DECISIONS}
    assert len(expected_ids) == 5
    for fname, list_key in (("manifest_and_rights_cases.json", "cases"),
                            ("revocation_crash_restore_cases.json", "scenarios")):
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
        policy=_base_policy(), sp5_records=sp5,
        standalone_entries=[e for e in matrix.values() if e.sp5_inventory_ref is None])
    assert len(built) == report.total_resources and report.verified_count == 10
    rc0, c0 = inputs["res_clean_skill"], _cand(cast(JsonDict, _dl(fx["cases"])[0]["candidate"]), inputs)
    for iso_st, iso_perm in ((pb.RightsStatus.DISALLOWED, True), (pb.RightsStatus.VERIFIED, False)):
        m_iso = {**built, rc0.source_digest: pb.ResourceDistributionEntry(
            rc0.source_digest, pb.ResourceOrigin.OWNER_AUTHORED, iso_st, "MIT", iso_perm, True)}
        assert app.stage_public_bundle_for_approval(
            [c0], policy=_base_policy(), lock=pb.LockHwmState(), rights_matrix=m_iso,
            target_destination=DEST, published_at=PUBLISHED_AT)[1].reject_code == pb.RejectCode.RIGHTS_DISALLOWED.value
    assert report.to_json_bytes() == canonical_json(report.to_dict())
    assert report.to_json() == report.to_json_bytes().decode("utf-8")
    real_filter = app.make_privacy_public_filter()
    for case in _dl(fx["cases"]):
        cid, cspec, o1_spec = _s(case, "case_id"), cast(JsonDict, case["candidate"]), cast(JsonDict, case["o1_policy"])
        repos = {_s(r, "repo_id"): pb.RepoExportPolicy(
            _s(r, "repo_id"), _s(r, "owner_id"), _b(r, "provider_egress"), _b(r, "public_export_allowed"),
        ) for r in _dl(case["repo_policies"])}
        q_digs = frozenset(inputs[k].source_digest for k in _sl(case["quarantine_resource_keys"]))
        o1 = pb.O1LicensePolicy(pb.O1DecisionStatus(_s(o1_spec, "decision_status")),
                                _os(o1_spec, "bundle_license_spdx"))
        pol = pb.PolicyBundleState(STORE_ID, _s(case, "policy_owner_id"), 1, o1,
                                   repo_policies=repos, quarantined_digests=q_digs)
        cand = _cand(cspec, inputs, owner_id=_s(cspec, "owner_id"))
        if _b(case, "revoke_skill_ref"):
            pol = pb.revoke_skill_ref(pol, cand.skill_ref, revoked_at=PUBLISHED_AT)
        if _b(case, "revoke_skill_id"):
            pol = pb.revoke_skill_id(pol, cand.skill_ref.skill_id, revoked_at=PUBLISHED_AT)
        assert cand.skill_ref.digest == pb.compute_skill_source_digest(cand.resources)
        store = pb.MainStoreSkillSnapshot(1, {cand.skill_ref: cand},
                                          {r.source_digest: r.raw_bytes for r in cand.resources})
        staged, st_dto = app.stage_public_bundle_for_approval(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=built,
            target_destination=DEST, published_at=PUBLISHED_AT, filter_fn=real_filter, main_store=store,
        )
        mut = cast(JsonDict | None, case["post_sign_mutation"])
        apr_over = cast(JsonDict | None, case["approval_override"])
        if staged is None:
            assert _s(case, "kind") == "negative" and st_dto.outcome == "rejected"
            assert st_dto.reject_code == _s(case, "expected_reject_code"), cid
            assert case["expected_public_id"] is None and st_dto.public_skill_ids == (), cid
            continue
        assert mut is not None or apr_over is not None or _s(case, "kind") == "positive", cid
        ch = (ka.ApprovalChannel(_s(apr_over, "channel")) if apr_over and "channel" in apr_over
              else ka.ApprovalChannel.PASSKEY_UV)
        dst = _s(apr_over, "destination") if apr_over and "destination" in apr_over else DEST
        exp_flag = _b(apr_over, "expired") if apr_over and "expired" in apr_over else False
        apr = _sign_pub(staged, pol, (cand.skill_ref,), nonce=f"n-{cid}", channel=ch, destination=dst, expired=exp_flag)
        cur_cand, cur_store = cand, store
        if mut is not None:
            new_b = _s(mut, "new_text").encode("utf-8")
            if _s(mut, "kind") == "candidate_byte_edit":
                rel = _s(mut, "rel_path")
                edited = tuple(pb.SkillResourceInput(r.rel_path, new_b, digest_bytes(new_b))
                               if r.rel_path == rel else r for r in cand.resources)
                cur_cand = pb.SkillCandidate(
                    pb.SkillRef(cand.skill_ref.skill_id, cand.skill_ref.revision_epoch,
                                cand.skill_ref.revision, pb.compute_skill_source_digest(edited)),
                    cand.public_name, cand.summary, cand.owner_id, cand.scope,
                    cand.lifecycle_state, edited, cand.lineage)
            else:
                cur_store = pb.MainStoreSkillSnapshot(
                    1, store.skills, {**store.blob_bytes, inputs[_s(mut, "resource_key")].source_digest: new_b})
        trace: list[str] = []
        em, cm, dn, pre_st = _mk_hooks(trace, pol, built, cur_store)
        out, pub_dto = app.publish_public_bundle_checked(
            staged, export_id=f"exp-{cid}", approval=apr, current_candidates=[cur_cand], policy=pol,
            lock=pb.LockHwmState(), rights_matrix=built, now=NOW, completed_at=COMPLETED_AT, filter_fn=real_filter,
            main_store=cur_store, emit_fn=em, on_intent_committed=cm, on_export_completed=dn,
            pre_emit_state_fn=pre_st, dispatch_now_fn=lambda: NOW)
        if _s(case, "kind") == "positive":
            assert case["expected_reject_code"] is None and pub_dto.reject_code is None, cid
            assert out is not None and pub_dto.outcome == "published" and pub_dto.leak_scan_passed and (
                trace == ["commit", "emit", "done"]) and pub_dto.public_skill_ids == (_s(case, "expected_public_id"),)
            assert pub_dto.to_json_bytes() == canonical_json(pub_dto.to_dict()) and (
                pub_dto.to_json() == pub_dto.to_json_bytes().decode("utf-8"))
            _assert_no_leaks(json.dumps(out.archive.to_dict(), sort_keys=True))
        else:
            assert out is None and pub_dto.reject_code == _s(case, "expected_reject_code") and trace == [], cid
            assert case["expected_public_id"] is None and pub_dto.public_skill_ids == (), cid
def test_public_id_ignores_internal_epochs_and_readiness() -> None:
    fx = _load("manifest_and_rights_cases.json")
    inputs, matrix, _ = _build_resources(_dl(fx["resources"]))
    pol = _base_policy()
    base: JsonDict = {"revision": 42, "public_name": "clean-guide", "summary": "Same public bytes.",
                      "resource_keys": ["res_clean_skill", "res_third_party_mit", "res_sp5_verified"]}
    ca, cb = _cand({**base, "skill_id": "sk-a", "revision_epoch": 1}, inputs), _cand(
        {**base, "skill_id": "sk-b", "revision_epoch": 88}, inputs)
    (sa, _), (sb, _) = _st(ca, pol, pb.LockHwmState(), matrix), _st(cb, pol, pb.LockHwmState(), matrix)
    assert sa is not None and sb is not None and sa.manifest.skills[0].public_id == sb.manifest.skills[0].public_id
    assert sa.manifest_digest == sb.manifest_digest and sa.approval_subject_id != sb.approval_subject_id
    rdy = app.inspect_public_bundle_readiness([ca], policy=pol, lock=pb.LockHwmState(), rights_matrix=matrix,
                                              target_destination=DEST, published_at=PUBLISHED_AT)
    assert rdy.ready_for_staging and json.loads(rdy.to_json())["real_api_prerequisites"] == list(
        app.REAL_API_PREREQUISITES)
    with pytest.raises(pb.PublicBundleError) as pbe:
        pb.default_public_filter(b"\xff\xfesecret", "assets/bin.dat")
    assert pbe.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED and (
        pb.default_public_filter(b"clean", "SKILL.md") == b"clean")
    def bad_ver(_b_in: bytes, _p: str) -> bytes:
        raise BrainError(ErrorCode.UNSUPPORTED_VERSION, "bad version")
    _, ver_dto = app.stage_public_bundle_for_approval([ca], policy=pol, lock=pb.LockHwmState(), rights_matrix=matrix,
                                                      target_destination=DEST, published_at=PUBLISHED_AT,
                                                      filter_fn=bad_ver)
    assert ver_dto.reject_code is None and ver_dto.error_code == ErrorCode.UNSUPPORTED_VERSION.value
    with pytest.raises(BrainError):
        pb.LockHwmState(schema_version=99)
    with pytest.raises(BrainError):
        pb.PolicyBundleState(STORE_ID, OWNER_ID, 1, pol.o1_policy, schema_version=99)
def _rev_ctx() -> tuple[JsonDict, dict[str, pb.SkillResourceInput], dict[str, pb.ResourceDistributionEntry],
                        pb.PolicyBundleState, dict[str, pb.SkillCandidate]]:
    m_fx, rev_fx = _load("manifest_and_rights_cases.json"), _load("revocation_crash_restore_cases.json")
    inputs, matrix, _ = _build_resources(_dl(m_fx["resources"]))
    raw_skills = cast(JsonDict, rev_fx["skills"])
    return rev_fx, inputs, matrix, _base_policy(), {k: _cand(cast(JsonDict, raw_skills[k]), inputs) for k in raw_skills}
def _st(
    cand: pb.SkillCandidate, pol: pb.PolicyBundleState, lock: pb.LockHwmState,
    matrix: dict[str, pb.ResourceDistributionEntry], ts: str = PUBLISHED_AT,
    ms: pb.MainStoreSkillSnapshot | None = None,
) -> tuple[pb.StagedPublicBundle | None, app.PublicBundleOperationResult]:
    return app.stage_public_bundle_for_approval(
        [cand], policy=pol, lock=lock, rights_matrix=matrix, target_destination=DEST, published_at=ts, main_store=ms)
def _rec(
    pol: pb.PolicyBundleState, lock: pb.LockHwmState, obs: list[pb.PublicBundleManifest], *,
    nonce: str, extra: tuple[pb.PublicSkillId, ...] = (), known: tuple[pb.SkillCandidate, ...] = (),
) -> tuple[pb.PolicyBundleState, pb.LockHwmState, app.PublicBundleOperationResult]:
    k_recs = app.match_known_export_records(obs, known) if known else ()
    sub = pb.reconcile_subject_id(
        store_id=pol.store_id, trust_generation=pol.trust_generation, observed_manifests=obs, known_records=k_recs,
        additional_revoked_public_ids=extra, repo_policies=pol.repo_policies, o1_policy=pol.o1_policy)
    return app.reconcile_public_bundle_history(
        pol, lock, observed_manifests=obs, approval=_sign_rec(pol, sub, nonce=nonce),
        channel=ka.ApprovalChannel.PASSKEY_UV, now=NOW, additional_revoked_public_ids=extra, known_candidates=known)
def _pub(
    cand: pb.SkillCandidate, *, pol: pb.PolicyBundleState, lock: pb.LockHwmState,
    matrix: dict[str, pb.ResourceDistributionEntry], export_id: str, nonce: str,
    main_store: pb.MainStoreSkillSnapshot | None = None, reg: list[pb.ExternalPublishedRegistry] | None = None,
    crash: bool = False,
) -> tuple[pb.PolicyBundleState, pb.LockHwmState, pb.PublicBundleArchive, pb.SkillPublishApproval]:
    st, _ = _st(cand, pol, lock, matrix, ms=main_store)
    assert st is not None
    apr, trace, live_st = _sign_pub(st, pol, (cand.skill_ref,), nonce=nonce), [], [(pol, lock)]
    def commit_cb(p: pb.PolicyBundleState, lk: pb.LockHwmState) -> None:
        assert export_id in p.export_intents
        live_st[0] = (p, lk)
        trace.append("commit")
    def emit_cb(arch: pb.PublicBundleArchive) -> bool:
        assert trace == ["commit"]
        trace.append("emit")
        if reg is not None:
            reg[0] = reg[0].record_received(arch)
        return True
    out, _ = app.publish_public_bundle_checked(
        st, export_id=export_id, approval=apr, current_candidates=[cand], policy=pol, lock=lock,
        rights_matrix=matrix, now=NOW, completed_at=COMPLETED_AT, main_store=main_store, emit_fn=emit_cb,
        crash_after_emit_before_complete=crash, on_intent_committed=commit_cb,
        on_export_completed=(None if crash else lambda _p, _b: trace.append("done")),
        pre_emit_state_fn=lambda: (live_st[0][0], matrix, main_store, live_st[0][1]), dispatch_now_fn=lambda: NOW)
    assert out is not None and trace == (["commit", "emit"] if crash else ["commit", "emit", "done"])
    return out.policy, out.lock, out.archive, apr
def _scenarios_by_id(rev_fx: JsonDict) -> dict[str, JsonDict]:
    items = _dl(rev_fx["scenarios"])
    sids = [_s(s, "scenario_id") for s in items]
    assert len(sids) == len(set(sids))
    return dict(zip(sids, items, strict=True))
def test_case104_crash_main_restore_and_component_quarantine() -> None:
    rev_fx, inputs, matrix, pol, cands = _rev_ctx()
    scens = _scenarios_by_id(rev_fx)
    assert set(scens) == {
        "case104_crash_after_emit_before_complete", "case104_backup_main_export_quarantine_restore_main",
        "case104_component_quarantine_restore_main", "case104_policy_restore_loses_export_history_and_repeats",
        "case104_revoke_published_after_next_manifest_signed", "case104_policy_restore_marker_regression",
        "case104_reconcile_rejects_empty_or_gapped_manifests"}
    s_crash = scens["case104_crash_after_emit_before_complete"]
    s_main = scens["case104_backup_main_export_quarantine_restore_main"]
    s_comp = scens["case104_component_quarantine_restore_main"]
    reg = [pb.ExternalPublishedRegistry(DEST)]
    p_crash, l_crash, _, apr = _pub(cands["skill_r"], pol=pol, lock=pb.LockHwmState(), matrix=matrix,
                                    export_id="exp-104a", nonce="n-104a", reg=reg, crash=True)
    assert len(reg[0].published_bundles) == 1 and l_crash.export_sequence_hwm == 1
    assert (p_crash.export_intents["exp-104a"].status.value == _s(s_crash, "expected_status_on_crash")
            and p_crash.next_bundle_sequence == _i(s_crash, "expected_next_bundle_sequence"))
    revs = pb.compute_required_revocations(pb.revoke_skill_id(
        p_crash, cands["skill_r"].skill_ref.skill_id, revoked_at=COMPLETED_AT), fallback_timestamp=COMPLETED_AT)
    assert len(revs) == 1 and revs[0].reason_code.value == _s(s_crash, "expected_revocation_reason_on_withdraw")
    st_r, _ = _st(cands["skill_r"], pol, pb.LockHwmState(), matrix)
    assert st_r is not None
    rep_tr: list[str] = []
    em_r, cm_r, dn_r, pre_r = _mk_hooks(rep_tr, p_crash, matrix, None)
    _, rep_dto = app.publish_public_bundle_checked(
        st_r, export_id="exp-104a-dup", approval=apr, current_candidates=[cands["skill_r"]], policy=p_crash,
        lock=l_crash, rights_matrix=matrix, now=NOW, completed_at=COMPLETED_AT, emit_fn=em_r,
        on_intent_committed=cm_r, on_export_completed=dn_r, pre_emit_state_fn=pre_r, dispatch_now_fn=lambda: NOW)
    assert rep_dto.reject_code == pb.RejectCode.APPROVAL_INVALID.value and not rep_tr
    done = pb.record_export_completed(p_crash, export_id="exp-104a", completed_at=COMPLETED_AT)
    assert done.export_intents["exp-104a"].status.value == _s(s_crash, "expected_status_after_replay_complete")
    assert pb.record_export_completed(done, export_id="exp-104a", completed_at=COMPLETED_AT) == done
    sr, sc = cands["skill_r"], cands["skill_clean"]
    bkp = pb.MainStoreSkillSnapshot(_i(s_main, "backup_restore_epoch"), {sr.skill_ref: sr},
                                    {r.source_digest: r.raw_bytes for r in sr.resources})
    pr, lr, arch_r, _ = _pub(sr, pol=pol, lock=pb.LockHwmState(), matrix=matrix,
                             export_id="exp-104b", nonce="n-104b", main_store=bkp)
    pq = pb.revoke_skill_id(
        pb.quarantine_digest(pr, sr.skill_ref.digest), sr.skill_ref.skill_id, revoked_at=COMPLETED_AT)
    with pytest.raises(BrainError):
        pb.restore_main_store(bkp, new_writer_epoch=1)
    restored = pb.restore_main_store(bkp, new_writer_epoch=_i(s_main, "restored_writer_epoch"))
    assert _st(restored.skills[sr.skill_ref], pq, lr, matrix, ms=restored)[1].reject_code == _s(
        s_main, "expected_reexport_reject_code")
    nxt_st, _ = _st(sc, pq, lr, matrix, ts=COMPLETED_AT)
    assert nxt_st is not None and (
        nxt_st.manifest.revocations[0].public_id == arch_r.manifest.skills[0].public_id
    ) is _b(s_main, "expected_next_manifest_lists_r")
    pc, lc, ca, cb = pol, pb.LockHwmState(), cands["skill_alpha"], cands["skill_beta"]
    for idx, cand_i in enumerate((ca, cb), start=1):
        pc, lc, _, _ = _pub(cand_i, pol=pc, lock=lc, matrix=matrix, export_id=f"e104c-{idx}", nonce=f"n104c-{idx}")
    s_dig = inputs[_s(s_comp, "quarantined_resource_key")].source_digest
    pcq = pb.quarantine_digest(pc, s_dig)
    c_bkp = pb.MainStoreSkillSnapshot(1, {ca.skill_ref: ca, cb.skill_ref: cb},
                                      {r.source_digest: r.raw_bytes for c in (ca, cb) for r in c.resources})
    c_rest = pb.restore_main_store(c_bkp, new_writer_epoch=2)
    exp_names = set(_sl(s_comp["affected_public_names"]))
    exp_pids = pb.find_affected_public_ids_for_resource(pcq, s_dig)
    assert {p.public_name for p in exp_pids} == exp_names
    nxt_comp, _ = _st(sc, pcq, lc, matrix, ts=COMPLETED_AT)
    assert nxt_comp is not None and len(nxt_comp.manifest.revocations) == len(exp_pids) and (
        {r.public_id for r in nxt_comp.manifest.revocations} == set(exp_pids))
    ledger = app.query_revocation_ledger(pcq, lc, fallback_timestamp=COMPLETED_AT)
    assert {e.public_name for e in ledger.active_revocations} == exp_names and (
        all(e.reason_code == _s(s_comp, "expected_revocation_reason") for e in ledger.active_revocations))
    assert ledger.to_json_bytes() == canonical_json(ledger.to_dict())
    _, cq_dto = _st(c_rest.skills[ca.skill_ref], pcq, lc, matrix, ts=COMPLETED_AT, ms=c_rest)
    assert cq_dto.reject_code == _s(s_comp, "expected_restage_reject_code")
    assert {r.reason_code for r in pb.compute_required_revocations(
        pb.revoke_distribution_rights(pc, s_dig, revoked_at=COMPLETED_AT))} == {
        pb.RevocationReasonCode.DISTRIBUTION_RIGHTS_REVOKED}
def test_case104_policy_restore_and_post_sign_revocation() -> None:
    rev_fx, _, matrix, backup_pol, cands = _rev_ctx()
    scens = _scenarios_by_id(rev_fx)
    s_loss = scens["case104_policy_restore_loses_export_history_and_repeats"]
    s_stale = scens["case104_revoke_published_after_next_manifest_signed"]
    reg = [pb.ExternalPublishedRegistry(DEST)]
    pol1, lock1, arch1, _ = _pub(cands["skill_r"], pol=backup_pol, lock=pb.LockHwmState(), matrix=matrix,
                                 export_id="exp-loss-1", nonce="n-loss-1", reg=reg)
    sc = cands["skill_clean"]
    st_pre, _ = _st(sc, pol1, lock1, matrix, ts=COMPLETED_AT)
    assert st_pre is not None
    pre_apr = _sign_pub(st_pre, pol1, (sc.skill_ref,), nonce="n-pre")
    live_pol, live_lock, gens = pol1, lock1, []
    for _ in range(_i(s_loss, "restore_iterations")):
        live_pol, live_lock = pb.restore_policy_store(live_pol, live_lock, backup_pol)
        gens.append(live_pol.trust_generation)
        assert live_pol.reconciliation_required and live_lock.reconciliation_required
    exp_gens = [int(x) for x in cast(list[object], s_loss["expected_trust_generations"]) if type(x) is int]
    assert gens == exp_gens and _st(sc, live_pol, live_lock, matrix, ts=COMPLETED_AT)[1].reject_code == _s(
        s_loss, "expected_blocked_reject_code")
    pre_tr: list[str] = []
    em_p, cm_p, dn_p, pre_p = _mk_hooks(pre_tr, live_pol, matrix, None)
    _, pre_dto = app.publish_public_bundle_checked(
        st_pre, export_id="exp-pre-rest", approval=pre_apr, current_candidates=[sc], policy=live_pol,
        lock=live_lock, rights_matrix=matrix, now=NOW, completed_at=COMPLETED_AT, dispatch_now_fn=lambda: NOW,
        emit_fn=em_p, on_intent_committed=cm_p, on_export_completed=dn_p, pre_emit_state_fn=pre_p)
    assert pre_dto.reject_code == _s(s_loss, "expected_pre_restore_approval_reject_code") and not pre_tr
    obs, r1_pid = [b.manifest for b in reg[0].published_bundles], arch1.manifest.skills[0].public_id
    _, _, nomatch_dto = _rec(live_pol, live_lock, obs, nonce="n-rec-0", extra=(r1_pid,))
    assert r1_pid.canonical_id in nomatch_dto.revoked_public_ids
    rec_pol, rec_lock, rec_dto = _rec(live_pol, live_lock, obs, nonce="n-rec-1", known=(cands["skill_r"],))
    assert not rec_pol.reconciliation_required and rec_pol.next_bundle_sequence == 2 and rec_dto.outcome == "reconciled"
    st2, _ = _st(sc, rec_pol, rec_lock, matrix, ts=COMPLETED_AT)
    assert st2 is not None and not st2.manifest.revocations
    def pub_c(st: pb.StagedPublicBundle, eid: str, apr: pb.SkillPublishApproval, p: pb.PolicyBundleState,
        cand_obj: pb.SkillCandidate = sc, lock_obj: pb.LockHwmState = rec_lock,
    ) -> tuple[str | None, pb.PublishLifecycleOutcome | None]:
        trace: list[str] = []
        em_c, cm_c, dn_c, pre_c = _mk_hooks(trace, p, matrix, None)
        out, dto = app.publish_public_bundle_checked(
            st, export_id=eid, approval=apr, current_candidates=[cand_obj], policy=p, lock=lock_obj,
            rights_matrix=matrix, now=NOW, completed_at=COMPLETED_AT, dispatch_now_fn=lambda: NOW,
            emit_fn=em_c, on_intent_committed=cm_c, on_export_completed=dn_c, pre_emit_state_fn=pre_c)
        if dto.outcome == "rejected":
            assert not trace
            return dto.reject_code, out
        assert trace == ["commit", "emit", "done"] and dto.outcome == "published"
        return f"ok:{len(dto.revoked_public_ids)}", out

    old_apr = _sign_pub(st2, backup_pol, (sc.skill_ref,), nonce="n-og")
    assert pub_c(st2, "exp-old", old_apr, rec_pol)[0] == pb.RejectCode.APPROVAL_TRUST_GENERATION_MISMATCH.value
    apr2_stale = _sign_pub(st2, rec_pol, (sc.skill_ref,), nonce="n-seq2-stale")
    pol_rev = pb.revoke_skill_id(rec_pol, cands["skill_r"].skill_ref.skill_id, revoked_at=COMPLETED_AT)
    assert pub_c(st2, "exp-seq2-bad", apr2_stale, pol_rev)[0] == _s(s_stale, "expected_stale_reject_code")

    st2_new, _ = _st(sc, pol_rev, rec_lock, matrix, ts=COMPLETED_AT)
    assert st2_new is not None and (st2_new.manifest.revocations[0].public_id == r1_pid) is _b(
        s_stale, "expected_rebuilt_contains_r_revocation")
    assert pub_c(st2_new, "exp-seq2-mismatch", apr2_stale, pol_rev)[0] == _s(s_stale, "expected_reused_sig_reject_code")
    ok_res, out_ok = pub_c(st2_new, "exp-seq2-ok", _sign_pub(st2_new, pol_rev, (sc.skill_ref,), nonce="n-ok"), pol_rev)
    assert ok_res == "ok:1" and out_ok is not None
    st3, _ = _st(cands["skill_alpha"], out_ok.policy, out_ok.lock, matrix, ts=COMPLETED_AT)
    assert st3 is not None
    burn_apr = _sign_pub(st3, out_ok.policy, (cands["skill_alpha"].skill_ref,), nonce="n-ok")
    assert pub_c(st3, "exp-seq3-reuse", burn_apr, out_ok.policy, cands["skill_alpha"],
                 out_ok.lock)[0] == pb.RejectCode.APPROVAL_INVALID.value
    bad_dup = [obs[0], pb.PublicBundleManifest(1, COMPLETED_AT, DEST, "Apache-2.0", st2_new.manifest.skills, ())]
    with pytest.raises(BrainError) as dup_exc:
        _rec(live_pol, live_lock, bad_dup, nonce="n-dup", known=(cands["skill_r"], sc))
    assert dup_exc.value.code is ErrorCode.INTEGRITY_FAILURE and "conflicts" in dup_exc.value.message.lower()
    assert isinstance(ResourceDigest, type) and ErrorCode.INVALID_INPUT.value == "invalid_input"
def test_case104_marker_restore_hwm_fence_and_reconcile_coverage() -> None:
    rev_fx, inputs, matrix, bkp_pol, cands = _rev_ctx()
    scens = _scenarios_by_id(rev_fx)
    s_mark = scens["case104_policy_restore_marker_regression"]
    s_cov = scens["case104_reconcile_rejects_empty_or_gapped_manifests"]
    q_dig = inputs["res_shared_component"].source_digest
    live_mark = pb.revoke_skill_id(pb.quarantine_digest(bkp_pol, q_dig), "sk-mark-1", revoked_at=COMPLETED_AT)
    rest, r_lock = pb.restore_policy_store(live_mark, pb.LockHwmState(), bkp_pol)
    assert rest.reconciliation_required is _b(s_mark, "expected_reconciliation_required")
    exp_mark = _b(s_mark, "expected_security_markers_preserved")
    assert (q_dig in rest.quarantined_digests) is exp_mark and ("sk-mark-1" in rest.revoked_skill_ids) is exp_mark
    rest2, r_lock2 = pb.restore_policy_store(rest, r_lock, bkp_pol)
    assert rest2.reconciliation_required and q_dig in rest2.quarantined_digests
    cold, cold_lock = pb.restore_policy_store(None, pb.LockHwmState(security_epoch_hwm=2), bkp_pol)
    assert cold.reconciliation_required and cold_lock.security_epoch_hwm == 2
    _, hwm_dto = _st(cands["skill_clean"], bkp_pol, pb.LockHwmState(trust_generation_hwm=2), matrix, ts=COMPLETED_AT)
    assert hwm_dto.reject_code == pb.RejectCode.RECONCILIATION_REQUIRED.value
    clr, _, clr_dto = _rec(rest2, r_lock2, [], nonce="n-zero")
    assert clr_dto.outcome == "reconciled" and not clr.reconciliation_required
    p1, l1, a1, _ = _pub(cands["skill_r"], pol=bkp_pol, lock=pb.LockHwmState(), matrix=matrix,
                         export_id="e1", nonce="n1")
    p2, l2, a2, _ = _pub(cands["skill_clean"], pol=p1, lock=l1, matrix=matrix, export_id="e2", nonce="n2")
    lost_pol, lost_lock = pb.restore_policy_store(p2, l2, bkp_pol)
    for bad_obs, nonce, kn in (([], "n-empty", ()), ([a2.manifest], "n-gap", (cands["skill_clean"],))):
        with pytest.raises(BrainError) as err:
            _rec(lost_pol, lost_lock, bad_obs, nonce=nonce, known=kn)
        assert err.value.code.value == _s(s_cov, "expected_error_code") and (
            not bad_obs or "missing" in err.value.message.lower())
        assert lost_pol.reconciliation_required is _b(s_cov, "expected_reconciliation_remains_true")
    ok_pol, _, ok_dto = _rec(
        lost_pol, lost_lock, [a1.manifest, a2.manifest], nonce="n-full", known=(cands["skill_r"], cands["skill_clean"]))
    assert ok_pol.next_bundle_sequence == 3 and not ok_pol.reconciliation_required and ok_dto.outcome == "reconciled"
