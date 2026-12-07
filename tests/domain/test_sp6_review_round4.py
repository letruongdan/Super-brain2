"""Regression suite (positive + negative twins) for SP6 Round-4/Round-5 Stream C privacy & leak fixes."""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from superbrain.application import sp6_public_bundle as app
from superbrain.application.privacy import PrivacyFilter
from superbrain.core import _kernel_approval as ka
from superbrain.core._kernel_base import LineageRef, ObjectRef
from superbrain.core._kernel_workspace import FilterPolicy
from superbrain.core.canonical import digest_bytes
from superbrain.domain.improvement import public_bundle as pb

TS, DONE_TS = "2026-12-06T12:00:00.000000Z", "2026-12-06T12:00:05.000000Z"
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
DEST = "github.com/superbrain-public/skills"


def _cand(
    *,
    pname: str = "clean-skill",
    rel_paths: tuple[str, ...] = ("SKILL.md",),
    raw_prefix: bytes = b"# Clean\nGuide.\n",
    attribution: str = "owner-authored",
    sid: str = "sk-1",
) -> tuple[pb.SkillCandidate, pb.PolicyBundleState, dict[str, pb.ResourceDistributionEntry]]:
    resources: list[pb.SkillResourceInput] = []
    mat: dict[str, pb.ResourceDistributionEntry] = {}
    for idx, rel_path in enumerate(rel_paths):
        raw = raw_prefix + f"\n<!-- item {idx} -->\n".encode()
        dig = digest_bytes(raw)
        resources.append(pb.SkillResourceInput(rel_path, raw, dig, False, False))
        mat[dig] = pb.ResourceDistributionEntry(
            dig, pb.ResourceOrigin.OWNER_AUTHORED, pb.RightsStatus.VERIFIED, "Apache-2.0", True, True, attribution
        )
    sref = pb.SkillRef(sid, 1, 1, pb.compute_skill_source_digest(tuple(resources)))
    obj_ref = ObjectRef("skill_blob", f"obj-{sid}", 1, resources[0].source_digest)
    lin = frozenset({LineageRef("own-1", "repo-1", obj_ref)})
    cand = pb.SkillCandidate(
        sref, pname, "Clean public skill guide.", "own-1", pb.SkillScope.OWNER, pb.SkillLifecycleState.ACTIVE,
        tuple(resources), lin,
    )
    pol = pb.PolicyBundleState(
        store_id="st-1", owner_id="own-1", trust_generation=1,
        o1_policy=pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "Apache-2.0"),
        repo_policies={"repo-1": pb.RepoExportPolicy("repo-1", "own-1", True, True)},
    )
    return cand, pol, mat


def _sign(st: pb.StagedPublicBundle, pol: pb.PolicyBundleState, refs: tuple[pb.SkillRef, ...], dest: str) -> (
    pb.SkillPublishApproval
):
    msg = ka.ApprovalMessage(
        store_id=pol.store_id, owner_id=pol.owner_id, action=ka.ApprovalAction.SKILL_PUBLISH,
        risk_level=ka.RiskLevel.HIGH, risk_policy_version=pol.risk_policy_version,
        trust_generation=pol.trust_generation, subject_id=st.approval_subject_id, subject_revision=1,
        resource_digests=st.approval_resource_digests, target_files=(), recovery_scope=ka.RecoveryScope.NONE,
        expires_at=NOW + timedelta(minutes=10), nonce="n-r5",
    )
    return pb.SkillPublishApproval(
        "apr-r5", "sig-1", ka.ApprovalChannel.PASSKEY_UV, ka.assurance_for(ka.ApprovalChannel.PASSKEY_UV),
        msg, dest, st.manifest_digest, st.filtered_bytes_by_path, refs,
    )


def test_round4_p1_deep_benign_paths_and_d6_negative_twins() -> None:
    """Option 1 SP1 D6: deep benign technical paths pass filter/stage/publish; D6 secrets fail all gates."""
    priv_fn = app.make_privacy_public_filter()
    benign_cases = (
        ("a11y-k8s-guide", "references/docs/api/v1/sdk/py/src/app/auth/flow/step1/step2/readme.md", DEST),
        ("a11y-notes", "references/2026/12/06/api/v1/docs/en/us/k8s/s3/a11y/notes.md", DEST),
        ("i18n-guide", "references/e2e/b2b/p2p/c4/s3/k8s/a11y/i18n/l10n/v1/v2/guide.md", DEST),
        ("chapter-notes", "references/ch01/sec02/part03/fig04/ex05/tab06/app07/notes.md", DEST),
        ("release-tar", "references/v1.2.3/release.tar.gz", DEST),
        (
            "k8s-v2-a11y",
            "references/sha256-utf8-oauth2-s3/guide-2026/rfc-1234.md",
            "github.com/org/docs/v1/api/sdk/py/src/app/auth/flow/step1/step2",
        ),
    )
    for idx, (pname, rel_path, dest) in enumerate(benign_cases):
        cand, pol, mat = _cand(pname=pname, rel_paths=(rel_path,), sid=f"sk-pos-{idx}")
        assert priv_fn(cand.resources[0].raw_bytes, rel_path) == cand.resources[0].raw_bytes
        staged, stage_op = app.stage_public_bundle_for_approval(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=dest, published_at=TS,
        )
        assert staged is not None and stage_op.outcome == "staged"
        app.assert_archive_privacy_clean(staged.archive)
        committed: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
        done_pols: list[pb.PolicyBundleState] = []
        emitted: list[pb.PublicBundleArchive] = []

        def _rec_ok(p: pb.PolicyBundleState, lk: pb.LockHwmState,
                    dst: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = committed) -> None:
            dst.append((p, lk))

        def _done_ok(p: pb.PolicyBundleState, _b: pb.PolicyBundleState,
                     dst: list[pb.PolicyBundleState] = done_pols) -> None:
            dst.append(p)

        outcome, pub_op = app.publish_public_bundle_checked(
            staged, export_id=f"exp-{idx}", approval=_sign(staged, pol, (cand.skill_ref,), dest),
            current_candidates=[cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            now=NOW, completed_at=DONE_TS, emit_fn=lambda a, dst=emitted: dst.append(a) or True,
            dispatch_now_fn=lambda: NOW,
            on_intent_committed=lambda p, lk, dst=committed: dst.append((p, lk)),
            on_export_completed=_done_ok,
            pre_emit_state_fn=lambda c=committed, m=mat: (c[-1][0], m, None, c[-1][1]),
        )
        assert (outcome is not None and pub_op.outcome == "published"
                and len(committed) == 1 and len(done_pols) == 1 and len(emitted) == 1)

    d6_secret_cases = (
        ("references/AKIA/IOSF/ODNN/7EXA/MPLE.md", None),
        ("references/AKIA/IOSF/ODNN/7EXA/MPLE/readme.md", None),
        ("references/A/K/I/A/I/O/S/F/O/D/N/N/7/E/X/A/M/P/L/E/readme.md", None),
        ("references/ASIA/IOSF/ODNN/7EXA/MPLE/SKILL.md", None),
        ("references/ghp_1234/5678/90ab/cdef/12345678.md", None),
        ("references/sk-proj-/a1b2/c3d4/e5f6/g7h8/i9j0.md", None),
        ("references/xoxb-/1234/5678/90ab/cdef.md", None),
        ("references/AIza/SyDa/GmWK/a4Js/XZ-HjGw7ISLn_3namBGewQe.md", None),
        ("references/id_/rsa/readme.md", None),
        ("references/.en/v/readme.md", None),
        ("references/cert.pe/m/readme.md", None),
        ("references/.aws/cred/entials", None),
        ("references/.a/w/s/c/r/e/d/e/n/t/i/a/l/s/readme.md", None),
        ("references/.ss/h/config", None),
        ("references/.ss/h/id_/rsa", None),
        (
            "references/co/rp/sec/ret/ke/ys.json/readme.md",
            FilterPolicy(blocked_path_patterns=("corp/secret/keys.json",)),
        ),
        ("references/aabbccddeeffggijklmnopqr.aaaaaa", None),
        ("references/MMDDaabbccddpqrstuvwxyz1.aaaaaa/guide.md", None),
        ("references/aabbccddeeffggijklmnopqr.MD", None),
        ("references/aabbccddeeffggijklmnopqr.tar.gz", None),
        ("references/JBSWY3DPFQQFO33SNRSCC4TBMZXW6YTN.md", None),
        ("references/JBSWY3DPFQQFO33SNRSC.md", FilterPolicy(entropy_min_length=16, entropy_min_bits=3.5)),
    )
    for sec_path, custom_policy in d6_secret_cases:
        sec_fn = app.make_privacy_public_filter(custom_policy)
        cand, pol, mat = _cand(rel_paths=(sec_path,))
        with pytest.raises(pb.PublicBundleError) as exc_filter:
            sec_fn(cand.resources[0].raw_bytes, sec_path)
        assert exc_filter.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

        staged_app, op_app = app.stage_public_bundle_for_approval(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=DEST, published_at=TS, filter_policy=custom_policy,
        )
        assert staged_app is None and op_app.outcome == "rejected"
        assert op_app.reject_code == pb.RejectCode.PRIVACY_FILTER_REJECTED.value

        raw_staged = pb.stage_public_bundle(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=DEST, published_at=TS, filter_fn=lambda b, _p: b,
        )
        with pytest.raises(pb.PublicBundleError) as exc_archive:
            app.assert_archive_privacy_clean(raw_staged.archive, custom_policy)
        assert exc_archive.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED
        bad_committed: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
        bad_emitted: list[pb.PublicBundleArchive] = []

        def _rec_bad(
            p: pb.PolicyBundleState, lk: pb.LockHwmState,
            dst: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = bad_committed,
        ) -> None:
            dst.append((p, lk))

        pub_out, pub_op = app.publish_public_bundle_checked(
            raw_staged, export_id="exp-bad", approval=_sign(raw_staged, pol, (cand.skill_ref,), DEST),
            current_candidates=[cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            now=NOW, completed_at=DONE_TS, filter_policy=custom_policy,
            emit_fn=lambda a, dst=bad_emitted: dst.append(a) or True, dispatch_now_fn=lambda: NOW,
            on_intent_committed=_rec_bad, on_export_completed=lambda _p, _b: None,
            pre_emit_state_fn=lambda c=bad_committed, p=pol, m=mat: (
                c[-1][0] if c else p, m, None, c[-1][1] if c else pb.LockHwmState()),
        )
        assert pub_out is None and pub_op.outcome == "rejected" and not bad_committed and not bad_emitted
        assert pub_op.reject_code == pb.RejectCode.PRIVACY_FILTER_REJECTED.value

    # Blocked secret filename rejected at both make_privacy_public_filter and assert_archive_privacy_clean.
    env_cand, env_pol, env_mat = _cand(rel_paths=("references/.env.local",))
    with pytest.raises(pb.PublicBundleError) as exc_env_f:
        priv_fn(env_cand.resources[0].raw_bytes, "references/.env.local")
    assert exc_env_f.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED
    env_staged, env_op = app.stage_public_bundle_for_approval(
        [env_cand], policy=env_pol, lock=pb.LockHwmState(), rights_matrix=env_mat,
        target_destination=DEST, published_at=TS,
    )
    assert env_staged is None and env_op.reject_code == pb.RejectCode.PRIVACY_FILTER_REJECTED.value
    env_ok_cand, env_ok_pol, env_ok_mat = _cand(rel_paths=("SKILL.md",))
    ok_st = pb.stage_public_bundle(
        [env_ok_cand], policy=env_ok_pol, lock=pb.LockHwmState(), rights_matrix=env_ok_mat,
        target_destination=DEST, published_at=TS, filter_fn=priv_fn,
    )
    env_res = pb.PublicManifestResourceEntry(
        "skills/clean-skill/references/.env.local", env_ok_cand.resources[0].source_digest,
        len(env_ok_cand.resources[0].raw_bytes), "Apache-2.0", "owner-authored",
    )
    env_man = replace(
        ok_st.manifest,
        skills=(replace(ok_st.manifest.skills[0], resources=(env_res,)),),
    )
    env_arch = pb.PublicBundleArchive(
        env_man, (pb.PublicBundleFile("skills/clean-skill/references/.env.local", env_ok_cand.resources[0].raw_bytes),),
    )
    with pytest.raises(pb.PublicBundleError) as exc_env_a:
        app.assert_archive_privacy_clean(env_arch)
    assert exc_env_a.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED


def test_round4_p1_cross_boundary_and_wrapper_key_safety() -> None:
    """P1+P2: cross-boundary tokens/dest fail; bare wrappers avoid stripping; manifest keys checked."""
    for pname, rel_path, dest in (
        ("sk-a1b2c3d4", "ef56gh78/ij90kl12.md", DEST),
        ("id", "_rsa/readme.md", DEST),
        ("a1a-a1a-a1a-a1a", "references/JBSWY3DPFQQFO33SNRSCC4TBMZXW6YTN.md", DEST),
        ("clean-skill", "SKILL.md", "github.com/AKIA/IOSF/ODNN/7EXA/MPLE"),
        ("clean-skill", "SKILL.md", "github.com/AKIA/IOSF/ODNN/7EXA/MPLE/repo"),
    ):
        cand, pol, mat = _cand(pname=pname, rel_paths=(rel_path,))
        staged, op = app.stage_public_bundle_for_approval(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=dest, published_at=TS,
        )
        assert staged is None and op.outcome == "rejected"
        assert op.reject_code == pb.RejectCode.PRIVACY_FILTER_REJECTED.value

        raw_staged = pb.stage_public_bundle(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=dest, published_at=TS, filter_fn=lambda b, _p: b,
        )
        with pytest.raises(pb.PublicBundleError) as exc_cross:
            app.assert_archive_privacy_clean(raw_staged.archive)
        assert exc_cross.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

    # Unpaired surrogates fail closed with PublicBundleError (never raw UnicodeEncodeError).
    with pytest.raises(pb.PublicBundleError) as exc_sur_f:
        app.make_privacy_public_filter()(b"# Clean\n", "references/\ud800.md")
    assert exc_sur_f.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

    # Bare str/list wrappers prevent synthetic key stripping under aggressive custom FilterPolicy.
    tight_fn = app.make_privacy_public_filter(FilterPolicy(entropy_min_length=10, entropy_min_bits=3.0))
    assert tight_fn(b"# Clean\nSafe.\n", "references/docs/api/readme.md") == b"# Clean\nSafe.\n"

    cand, pol, mat = _cand(rel_paths=("SKILL.md",))
    clean_staged = pb.stage_public_bundle(
        [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
        target_destination=DEST, published_at=TS, filter_fn=app.make_privacy_public_filter(),
    )
    app.assert_archive_privacy_clean(clean_staged.archive, FilterPolicy(entropy_min_length=16, entropy_min_bits=3.5))
    # Real outbound manifest key "bundle_digest" remains governed by SP1 under length=12, bits=3.2;
    # unpaired surrogates inside archive paths fail closed cleanly with PublicBundleError.
    sur_file = pb.PublicBundleFile("skills/clean-skill/SKILL.md", clean_staged.archive.files[0].content_bytes)
    object.__setattr__(sur_file, "bundle_path", "skills/clean-skill/\ud800.md")
    sur_res = clean_staged.archive.manifest.skills[0].resources[0]
    sur_res_bad = replace(sur_res)
    object.__setattr__(sur_res_bad, "bundle_path", "skills/clean-skill/\ud800.md")
    sur_man = replace(
        clean_staged.archive.manifest,
        skills=(replace(clean_staged.archive.manifest.skills[0], resources=(sur_res_bad,)),),
    )
    with pytest.raises(pb.PublicBundleError) as exc_sur_a:
        app.assert_archive_privacy_clean(pb.PublicBundleArchive(sur_man, (sur_file,)))
    assert exc_sur_a.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

    tight_manifest_pol = FilterPolicy(entropy_min_length=12, entropy_min_bits=3.2)
    with pytest.raises(pb.PublicBundleError) as exc_key:
        app.assert_archive_privacy_clean(clean_staged.archive, tight_manifest_pol)
    assert exc_key.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED


def test_round4_p2_batching_single_long_path_and_large_bundle_tail_violations() -> None:
    """P2: 514-seg single path & 290-file/150-revocation clean bundle pass; equivalent tail violations fail closed."""
    priv_fn = app.make_privacy_public_filter()
    for seg_count in (513, 1024):
        prefix = "/".join(["docs"] * seg_count)
        assert priv_fn(b"# Clean\n", f"{prefix}/guide.md") == b"# Clean\n"
        with pytest.raises(pb.PublicBundleError) as exc_tail_path:
            priv_fn(b"# Clean\n", f"{prefix}/ghp_1234567890abcdef12345678.md")
        assert exc_tail_path.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

    cands: list[pb.SkillCandidate] = []
    merged_mat: dict[str, pb.ResourceDistributionEntry] = {}
    for s_idx in range(15):
        n_res = 150 if s_idx == 0 else 10
        paths = tuple(f"references/a11y-guide/i18n-rules/part-{s_idx:02d}/doc-{r_idx:03d}.md" for r_idx in range(n_res))
        cand, _p, mat = _cand(pname=f"clean-skill-{s_idx:02d}", rel_paths=paths, sid=f"sk-{s_idx:02d}")
        cands.append(cand)
        merged_mat.update(mat)
    revs = tuple(
        pb.PublicRevocationEntry(
            pb.PublicSkillId(f"revoked-skill-{i:03d}", "sha256:" + "a" * 64),
            pb.RevocationReasonCode.OWNER_REVOKED,
            TS,
        )
        for i in range(150)
    )
    lock_revs = pb.LockHwmState()
    pol = pb.PolicyBundleState(
        store_id="st-1", owner_id="own-1", trust_generation=1,
        o1_policy=pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "Apache-2.0"),
        repo_policies={"repo-1": pb.RepoExportPolicy("repo-1", "own-1", True, True)},
    )
    staged_290, stage_op = app.stage_public_bundle_for_approval(
        cands, policy=pol, lock=lock_revs, rights_matrix=merged_mat,
        target_destination=DEST, published_at=TS,
    )
    assert staged_290 is not None and stage_op.outcome == "staged"
    clean_manifest = replace(staged_290.manifest, revocations=revs)
    clean_archive = replace(staged_290.archive, manifest=clean_manifest)
    app.assert_archive_privacy_clean(clean_archive)

    # Tail violation 1: secret in very last resource attribution.
    bad_skills = list(clean_manifest.skills)
    last_skill = bad_skills[-1]
    bad_res = list(last_skill.resources)
    bad_res[-1] = replace(bad_res[-1], attribution="token ghp_1234567890abcdef12345678")
    bad_skills[-1] = replace(last_skill, resources=tuple(bad_res))
    m_res_bad = replace(clean_manifest, skills=tuple(bad_skills))
    with pytest.raises(pb.PublicBundleError) as e_tail_res:
        app.assert_archive_privacy_clean(replace(clean_archive, manifest=m_res_bad))
    assert e_tail_res.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

    # Tail violation 2: secret in very last revocation public_name.
    bad_revs = list(revs)
    bad_revs[-1] = replace(bad_revs[-1], public_id=pb.PublicSkillId("sk-abcdefghij12345678", "sha256:" + "a" * 64))
    m_rev_bad = replace(clean_manifest, revocations=tuple(bad_revs))
    with pytest.raises(pb.PublicBundleError) as e_tail_rev:
        app.assert_archive_privacy_clean(replace(clean_archive, manifest=m_rev_bad))
    assert e_tail_rev.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

    # Tail violation 3: secret in very last archive file content.
    bad_files = list(clean_archive.files)
    bad_files[-1] = replace(bad_files[-1], content_bytes=b"secret ghp_1234567890abcdef12345678\n")
    with pytest.raises(pb.PublicBundleError) as e_tail_file:
        app.assert_archive_privacy_clean(replace(clean_archive, files=tuple(bad_files)))
    assert e_tail_file.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED


def test_round4_p2_url_userinfo_sp1_parity_and_linear_time() -> None:
    """P2: _leak_scan URL userinfo matches SP1 _privacy_scan._userinfo on every shape in O(n) time."""
    pf = PrivacyFilter()
    pol = FilterPolicy(entropy_min_length=4096, entropy_min_bits=8.0)
    url_cases = (
        ("https://user:@git.example/repo", True),
        ("http://a:@b", True),
        ("https://:@git.example/repo", True),
        ("https://:pa/ss@git.example/repo", True),
        ("https://alice:pass@/path", True),
        ("://user:pass@host", True),
        ("https://ok.example?url=https://user:pass@evil.com", True),
        ("https://clean.example/https://alice:pass@evil.com", True),
        ("://https://user:pass@evil.com", True),
        ("https://alice:pa/ss@git.example/repo", True),
        ("https://alice:p@ss/1@git.example/repo", True),
        ("https://token@git.example/repo", True),
        ("https://clean.example\u00a0https://user:@evil.com", True),
        ("https://docs.example.com/start", False),
        ("https://docs.example.com/user:pass@ignored", False),
        ("https://docs.example.com/path/user@example.com", False),
        ("https://@git.example/repo", False),
        ("https://example.com:8443/user@example.com", True),
        ("https://docs.example.com/path?q=1", False),
    )
    for sample, expected_secret in url_cases:
        sp1_secret = pf.apply({"text": sample}, pol).redacted_count > 0
        domain_findings = pb.scan_for_internal_leaks({"text": sample})
        assert sp1_secret is expected_secret, sample
        assert bool(domain_findings) is expected_secret, f"SP1 parity mismatch for {sample!r}: {domain_findings}"

    for adv_sep in ("a://", "a/://", "a?://"):
        adv = "http://" + adv_sep * 3000 + "@"
        t0 = time.perf_counter()
        dom = pb.scan_for_internal_leaks({"text": adv})
        elapsed = time.perf_counter() - t0
        sp1 = pf.apply({"text": adv}, pol).redacted_count > 0
        assert bool(dom) is sp1
        assert elapsed < 1.0
