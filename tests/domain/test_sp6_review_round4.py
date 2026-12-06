"""Regression suite (positive + negative twins) for SP6 Round-4 independent review findings."""

from __future__ import annotations

import time
from datetime import UTC, datetime

import pytest

from superbrain.application import sp6_public_bundle as app
from superbrain.application.privacy import PrivacyFilter
from superbrain.core._kernel_base import LineageRef, ObjectRef
from superbrain.core._kernel_workspace import FilterPolicy
from superbrain.core.canonical import digest_bytes
from superbrain.domain.improvement import public_bundle as pb

TS = "2026-12-06T12:00:00.000000Z"
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
DEST = "github.com/superbrain-public/skills"


def _cand(
    *,
    pname: str = "clean-skill",
    rel_paths: tuple[str, ...] = ("SKILL.md",),
    raw_prefix: bytes = b"# Clean\nGuide.\n",
    sid: str = "sk-1",
) -> tuple[pb.SkillCandidate, pb.PolicyBundleState, dict[str, pb.ResourceDistributionEntry]]:
    resources: list[pb.SkillResourceInput] = []
    mat: dict[str, pb.ResourceDistributionEntry] = {}
    for idx, rel_path in enumerate(rel_paths):
        raw = raw_prefix + f"\n<!-- item {idx} -->\n".encode()
        dig = digest_bytes(raw)
        resources.append(pb.SkillResourceInput(rel_path, raw, dig, False, False))
        mat[dig] = pb.ResourceDistributionEntry(
            dig, pb.ResourceOrigin.OWNER_AUTHORED, pb.RightsStatus.VERIFIED, "Apache-2.0", True, True, "owner-authored"
        )
    sref = pb.SkillRef(sid, 1, 1, pb.compute_skill_source_digest(tuple(resources)))
    first_dig = resources[0].source_digest
    lin = frozenset({LineageRef("own-1", "repo-1", ObjectRef("skill_blob", f"obj-{sid}", 1, first_dig))})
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


def test_round4_p1_split_secrets_blocked_across_all_widths_and_tech_slugs_allowed() -> None:
    """P1: /-split credentials at any chunk width fail; standard tech abbreviations pass."""
    priv_fn = app.make_privacy_public_filter()
    benign_cases = (
        ("a11y-k8s-guide", "references/a11y-guide/i18n-rules/l10n-check/k8s-setup.md", DEST),
        (
            "k8s-v2-a11y",
            "references/sha256-utf8-oauth2-s3/guide-2026/rfc-1234.md",
            "registry.example.org/public/org-2026/bundle-v1",
        ),
        ("guide-2026", "references/2026-12-06/org-2026/guide-2026/notes.md", DEST),
        ("rfc-1234", "references/python3/http2/tls13/aes256-gcm-notes.md", DEST),
        ("log4j-guide", "references/log4j/base64url/utf8mb4/x86-64-guide.md", DEST),
    )
    for pname, rel_path, dest in benign_cases:
        cand, pol, mat = _cand(pname=pname, rel_paths=(rel_path,))
        assert priv_fn(cand.resources[0].raw_bytes, rel_path) == cand.resources[0].raw_bytes
        staged, op = app.stage_public_bundle_for_approval(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=dest, published_at=TS,
        )
        assert staged is not None and op.outcome == "staged"
        app.assert_archive_privacy_clean(staged.archive)

    split_secret_cases = (
        ("references/JBSW/Y3DP/FQQF/O33S/NRSC/C4TB/MZXW/6YTN.md", None),
        ("references/JBSWY/3DPFQ/QFO33/SNRSC/C4TBM/ZXW6Y/TN234.md", None),
        ("references/JBSWY/3DPFQ/QFO33/SNRSC.md", FilterPolicy(entropy_min_length=16, entropy_min_bits=3.5)),
        ("references/wJal/rXUt/nFEM/IK7M/DENG/bPxR/fiCY/EXAM/PLEK/EY.md", None),
        ("references/wJa/lrX/Utn/FEM/IK7/MDE/NGb/PxR/fiC/YEX/AMP/LEK/EY.md", None),
        ("references/deadb/eefca/febab/e1234/56789/0abcd/ef.md", None),
        ("references/deadb/eefca/docs/febab/e1234/56789/0abcd/ef.md", None),
        ("references/01234/56789/abcde/f0123/45678/9abcd/ef.md", None),
        ("references/ab12cdef/gh34ijkl/docs/mn56opqr/st78uvwx.md", None),
        ("references/ab-12-cd-34/ef-56-gh-78/ij-90-kl-12/mn-34-op-56.md", None),
        ("references/abc-123-def-456/ghi-789-jkl-012/mno-345-pqr-678.md", None),
        ("references/qwertyu/iopasdf/ghjklzx/cvbnmqa.md", None),
        ("references/jbsw/y3dp/fqqf/o33s/nrsc/c4tb/mzxw/6ytn.md", None),
        ("references/AKIA/IOSF/ODNN/7EXA/MPLE.md", None),
    )
    for sec_path, custom_policy in split_secret_cases:
        sec_fn = app.make_privacy_public_filter(custom_policy)
        cand, pol, mat = _cand(rel_paths=(sec_path,))
        with pytest.raises(pb.PublicBundleError) as exc_filter:
            sec_fn(cand.resources[0].raw_bytes, sec_path)
        assert exc_filter.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

        raw_staged = pb.stage_public_bundle(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=DEST, published_at=TS, filter_fn=lambda b, _p: b,
        )
        with pytest.raises(pb.PublicBundleError) as exc_archive:
            app.assert_archive_privacy_clean(raw_staged.archive, custom_policy)
        assert exc_archive.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED


def test_round4_p1_cross_boundary_and_large_clean_bundle() -> None:
    """P1: public_name+rel_path secrets fail; low-entropy pname never dilutes; >1024 segments pass."""
    for pname, rel_path in (
        ("sk-a1b2c3d4", "ef56gh78/ij90kl12.md"),
        ("a1b2c3d4", "ef56gh78/ij90kl12.md"),
        ("a1a-a1a-a1a-a1a-a1a", "references/ab12cdef/gh34ijkl/docs/mn56opqr/st78uvwx.md"),
    ):
        cand, pol, mat = _cand(pname=pname, rel_paths=(rel_path,))
        staged, op = app.stage_public_bundle_for_approval(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=DEST, published_at=TS,
        )
        assert staged is None
        assert op.outcome == "rejected"
        assert op.reject_code == pb.RejectCode.PRIVACY_FILTER_REJECTED.value

        raw_staged = pb.stage_public_bundle(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=DEST, published_at=TS, filter_fn=lambda b, _p: b,
        )
        with pytest.raises(pb.PublicBundleError) as exc_arch:
            app.assert_archive_privacy_clean(raw_staged.archive)
        assert exc_arch.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

    # Clean large bundle: 1 skill * 150 resources + 14 skills * 10 resources = 290 files (~2030 path segments > 1024).
    cands: list[pb.SkillCandidate] = []
    merged_mat: dict[str, pb.ResourceDistributionEntry] = {}
    base_pol: pb.PolicyBundleState | None = None
    for s_idx in range(15):
        n_res = 150 if s_idx == 0 else 10
        paths = tuple(
            f"references/a11y-guide/i18n-rules/part-{s_idx:02d}/doc-{r_idx:03d}.md"
            for r_idx in range(n_res)
        )
        cand, pol, mat = _cand(pname=f"clean-skill-{s_idx:02d}", rel_paths=paths, sid=f"sk-{s_idx:02d}")
        cands.append(cand)
        merged_mat.update(mat)
        base_pol = pol
    assert base_pol is not None
    staged, op = app.stage_public_bundle_for_approval(
        cands, policy=base_pol, lock=pb.LockHwmState(), rights_matrix=merged_mat,
        target_destination=DEST, published_at=TS,
    )
    assert staged is not None and op.outcome == "staged"
    app.assert_archive_privacy_clean(staged.archive)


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
