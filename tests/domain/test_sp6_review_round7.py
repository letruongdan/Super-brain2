"""Regression suite (positive + negative twins) for SP6 Round-7 Stream C fixes."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import replace
from typing import cast

import pytest

from superbrain.application import sp6_public_bundle as app
from superbrain.application import sp6_report
from superbrain.application.privacy import PrivacyFilter
from superbrain.core._kernel_base import LineageRef, ObjectRef
from superbrain.core._kernel_workspace import FilterPolicy
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.improvement import proposal_gen as pg
from superbrain.domain.improvement import public_bundle as pb
from superbrain.domain.improvement.public_bundle._leak_scan import scan_for_internal_leaks
from superbrain.domain.measurement import holdout as ho

TS = "2026-12-06T12:00:00.000000Z"
DEST = "github.com/superbrain-public/skills"


def _cand(
    *,
    pname: str = "clean-skill",
    rel_paths: tuple[str, ...] = ("SKILL.md",),
    raw_prefix: bytes = b"# Clean\nGuide.\n",
    sid: str = "sk-r7",
) -> tuple[pb.SkillCandidate, pb.PolicyBundleState, dict[str, pb.ResourceDistributionEntry]]:
    resources: list[pb.SkillResourceInput] = []
    mat: dict[str, pb.ResourceDistributionEntry] = {}
    for idx, rel_path in enumerate(rel_paths):
        raw = raw_prefix + f"\n<!-- item {idx} -->\n".encode()
        dig = digest_bytes(raw)
        resources.append(pb.SkillResourceInput(rel_path, raw, dig, False, False))
        mat[dig] = pb.ResourceDistributionEntry(
            dig, pb.ResourceOrigin.OWNER_AUTHORED, pb.RightsStatus.VERIFIED,
            "Apache-2.0", True, True, "owner-authored",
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


def _assert_path_rejected(
    rel_path: str, *, custom_policy: FilterPolicy | None = None, pname: str = "clean-skill", dest: str = DEST
) -> None:
    cand, pol, mat = _cand(pname=pname, rel_paths=(rel_path,))
    staged, op = app.stage_public_bundle_for_approval(
        [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
        target_destination=dest, published_at=TS, filter_policy=custom_policy,
    )
    assert staged is None and op.outcome == "rejected"
    assert op.reject_code == pb.RejectCode.PRIVACY_FILTER_REJECTED.value

    raw_staged = pb.stage_public_bundle(
        [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
        target_destination=dest, published_at=TS, filter_fn=lambda b, _p: b,
    )
    with pytest.raises(pb.PublicBundleError) as exc_arch:
        app.assert_archive_privacy_clean(raw_staged.archive, custom_policy)
    assert exc_arch.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED


def test_round7_p1_split_compound_and_non_terminal_extensions() -> None:
    """Finding #1: split compound extensions and non-terminal extension dirs match unsplit SP1 behavior."""
    ext_cases: tuple[tuple[str, FilterPolicy | None], ...] = (
        ("references/id_/rsa.tar.gz", None),
        ("references/cert.pe/m.tar.gz", None),
        ("references/id_/rsa.md/guide.md", None),
        ("references/cert.pe/m.bak/guide.md", None),
        ("references/id_/rsa.a.b.c.d.e/guide.md", None),
        ("references/.aws/cred/entials.tar.gz", None),
        ("references/.aws/cred/entials.md/guide.md", None),
        ("references/co/rp/sec/ret/ke/ys.json.tar.gz", FilterPolicy(blocked_path_patterns=("corp/secret/keys.json",))),
        (
            "references/co/rp/sec/ret/ke/ys.json.bak/guide.md",
            FilterPolicy(blocked_path_patterns=("corp/secret/keys.json",)),
        ),
        ("references/cert_/" + "a" * 100 + "/.pe/m.tar.gz", FilterPolicy(blocked_path_patterns=("cert_*.pem",))),
    )
    for sec_path, fpol in ext_cases:
        with pytest.raises(pb.PublicBundleError) as exc_f:
            app.make_privacy_public_filter(fpol)(b"# Clean\n", sec_path)
        assert exc_f.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED
        _assert_path_rejected(sec_path, custom_policy=fpol)

    for pname, rel_path in (
        ("cert", ".pe/m.tar.gz"),
        ("id", "_rsa.tar.gz"),
        ("id", "_rsa.md/guide.md"),
    ):
        _assert_path_rejected(rel_path, pname=pname)

    for clean_path in (
        "references/v1.2.3/release.tar.gz",
        "references/registry.example.org/guide.md",
        "references/a.pe/m_other/guide.md",
        "references/pem/guide.md",
    ):
        cand, pol, mat = _cand(rel_paths=(clean_path,))
        assert app.make_privacy_public_filter()(cand.resources[0].raw_bytes, clean_path) == cand.resources[0].raw_bytes
        staged, op = app.stage_public_bundle_for_approval(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=DEST, published_at=TS,
        )
        assert staged is not None and op.outcome == "staged"
        app.assert_archive_privacy_clean(staged.archive)


def test_round7_p1_zero_fail_open_above_limits_and_linear_scaling() -> None:
    """Finding #2: zero fail-open bounds across >256-char / >64-seg / >4096-byte paths in O(N) time."""
    jwt = (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIn0."
        "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    )
    over_limit_cases: tuple[tuple[str, FilterPolicy | None], ...] = (
        ("references/" + "a" * 255 + ".pe/m/readme.md", None),
        ("references/" + "a" * 240 + "-AKIA/IOSFODNN7EXAMPLE/readme.md", None),
        ("references/" + "a" * 260 + "-github_pat_/1234567890/abcdefghij/readme.md", None),
        ("references/cert_/" + "a" * 260 + "/.pe/m.tar.gz", FilterPolicy(blocked_path_patterns=("cert_*.pem",))),
        ("references/corp/" + "a" * 260 + "/ke/ys.json", FilterPolicy(blocked_path_patterns=("corp/*/keys.json",))),
        ("d/" * 2100 + "/".join(jwt), None),
        ("references/sec/ret_x_k/ey.tar.gz", FilterPolicy(blocked_path_patterns=("secret_?_key",))),
        ("d/" * 130 + "guide.md", FilterPolicy(blocked_path_patterns=("secret_?_key",))),
    )
    for bad_path, pol in over_limit_cases:
        cand, st_pol, mat = _cand(rel_paths=("SKILL.md",))
        with pytest.raises(pb.PublicBundleError) as exc_f:
            app.make_privacy_public_filter(pol)(b"# Clean\n", bad_path)
        assert exc_f.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED
        staged = pb.stage_public_bundle(
            [cand], policy=st_pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=DEST, published_at=TS, filter_fn=lambda b, _p: b,
        )
        bad_file = replace(staged.archive.files[0])
        object.__setattr__(bad_file, "bundle_path", f"skills/clean-skill/{bad_path}")
        bad_res = replace(staged.archive.manifest.skills[0].resources[0])
        object.__setattr__(bad_res, "bundle_path", f"skills/clean-skill/{bad_path}")
        bad_arch = replace(
            staged.archive,
            manifest=replace(staged.manifest, skills=(replace(staged.manifest.skills[0], resources=(bad_res,)),)),
            files=(bad_file,),
        )
        with pytest.raises(pb.PublicBundleError) as exc_a:
            app.assert_archive_privacy_clean(bad_arch, pol)
        assert exc_a.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

    exotic_pol = FilterPolicy(blocked_path_patterns=("secret_?_key",))
    assert app.make_privacy_public_filter(exotic_pol)(b"# Clean\n", "references/v1/guide.md") == b"# Clean\n"

    priv_fn = app.make_privacy_public_filter()
    for adv_clean in (
        "docs/" * 3000 + "guide.md",
        "references/" + "a." * 5000 + "md",
        "sk-.x/" * 500 + "guide.md",
        "token/" * 500 + "guide.md",
    ):
        t0 = time.perf_counter()
        assert priv_fn(b"# Clean\n", adv_clean) == b"# Clean\n"
        assert time.perf_counter() - t0 < 1.0


def test_round7_p1_unpaired_surrogates_fail_closed_everywhere() -> None:
    """Finding #3: unpaired UTF-8 surrogates fail closed across models, digests, filters, staging, readiness, DTOs."""
    raw = b"# Clean\n"
    dig = digest_bytes(raw)
    cand, pol, mat = _cand()

    with pytest.raises(BrainError) as e_path:
        pb.normalize_bundle_rel_path("references/\ud800.md")
    assert e_path.value.code is ErrorCode.INVALID_INPUT

    bad_calls: tuple[Callable[[], object], ...] = (
        lambda: pb.SkillResourceInput("references/\ud800.md", raw, dig),
        lambda: replace(cand, summary="Clean \ud800 guide."),
        lambda: replace(cand, internal_forbidden_tokens=("tok\ud800",)),
        lambda: pb.Sp5InventoryRecord("inv-1", dig, "owner\ud800", True, "Apache-2.0", True, True),
        lambda: pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "Apache-2.0", decision_note="note\ud800"),
        lambda: pb.PublicManifestSkillEntry(pb.PublicSkillId("clean-skill", dig), "bad\ud800", "Apache-2.0", ()),
    )
    for fn_call in bad_calls:
        with pytest.raises(BrainError) as exc_m:
            fn_call()
        assert exc_m.value.code is ErrorCode.INVALID_INPUT

    forflt: tuple[Callable[[], bytes], ...] = (
        lambda: pb.default_public_filter(raw, "references/\ud800.md"),
        lambda: app.make_privacy_public_filter()(raw, "references/\ud800.md"),
    )
    for filter_call in forflt:
        with pytest.raises(pb.PublicBundleError) as exc_flt:
            filter_call()
        assert exc_flt.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

    bypass_res = pb.SkillResourceInput("SKILL.md", raw, dig)
    object.__setattr__(bypass_res, "rel_path", "references/\ud800.md")
    with pytest.raises(BrainError) as exc_sd:
        pb.compute_skill_source_digest((bypass_res,))
    assert exc_sd.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(BrainError) as exc_bd:
        pb.compute_public_skill_bundle_digest("clean-skill", [("references/\ud800.md", raw, "Apache-2.0")])
    assert exc_bd.value.code is ErrorCode.INVALID_INPUT

    # Bypassed SkillCandidate fails cleanly in staging and readiness without raw UnicodeEncodeError.
    bypass_cand = pb.SkillCandidate(
        cand.skill_ref, cand.public_name, cand.summary, cand.owner_id,
        cand.scope, cand.lifecycle_state, (bypass_res,), cand.lineage,
    )
    for c_bad in (bypass_cand, replace(cand)):
        if c_bad is not bypass_cand:
            object.__setattr__(c_bad, "summary", "Clean \ud800 guide.")
        st_bad, op_bad = app.stage_public_bundle_for_approval(
            [c_bad], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=DEST, published_at=TS,
        )
        assert st_bad is None and op_bad.outcome == "rejected" and op_bad.error_code == "invalid_input"
        assert json.loads(op_bad.to_json())["error_code"] == "invalid_input"
        rep = app.inspect_public_bundle_readiness(
            [c_bad], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=DEST, published_at=TS,
        )
        assert not rep.ready_for_staging and rep.blocked_skills == (("clean-skill", "invalid_input"),)
        assert json.loads(rep.to_json())["ready_for_staging"] is False

    # Rejected target_destination containing a surrogate omits unsafe destination from DTO so .to_json() succeeds.
    st_dest, op_dest = app.stage_public_bundle_for_approval(
        [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
        target_destination="github.com/org/\ud800", published_at=TS,
    )
    assert st_dest is None and op_dest.outcome == "rejected"
    assert op_dest.error_code == "invalid_input" and op_dest.destination is None
    assert json.loads(op_dest.to_json())["destination"] is None

    # Archive.to_dict / .archive_digest also reject bypassed surrogates cleanly with BrainError.
    clean_staged = pb.stage_public_bundle(
        [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
        target_destination=DEST, published_at=TS,
    )
    bad_skill = replace(clean_staged.manifest.skills[0])
    object.__setattr__(bad_skill, "summary", "Clean \ud800 guide.")
    bad_arch = replace(clean_staged.archive, manifest=replace(clean_staged.manifest, skills=(bad_skill,)))
    with pytest.raises(BrainError) as exc_ad:
        bad_arch.archive_digest()
    assert exc_ad.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(pb.PublicBundleError) as exc_aa:
        app.assert_archive_privacy_clean(bad_arch)
    assert exc_aa.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED


def test_round7_p2_target_destination_dot_segments() -> None:
    """Finding #4: ``/./`` dot segments in target_destination normalize identically to SP1 _PathMatcher."""
    for bad_dest in (
        "github.com/.a/./w/s/credentials",
        "github.com/.a/w/s/./cred/entials",
        "github.com/AKIA/./IOSF/ODNN/7EXA/MPLE",
        "github.com/sk-/./a1b2c3d4e5f6g7h8/repo",
        "github.com/id_/./rsa/repo",
        "github.com/.en/./v/repo",
    ):
        _assert_path_rejected("SKILL.md", dest=bad_dest)

    cand, pol, mat = _cand()
    staged, op = app.stage_public_bundle_for_approval(
        [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
        target_destination="github.com/org/./repo", published_at=TS,
    )
    assert staged is not None and op.outcome == "staged"
    app.assert_archive_privacy_clean(staged.archive)


def test_round8_p1_compound_keyword_shadowing_and_linear_keyword_scaling() -> None:
    """Round-8 P1s: compound keyword suffixes reject cleanly; benign keyword-space paths stay strictly O(N)."""
    shadow_paths = (
        ("references/myclient_/sec/ret=hunter2/readme.md", DEST),
        ("references/myaccess_/to/ken 12345678/readme.md", DEST),
        ("references/access_/to/ken 12345678/readme.md", DEST),
        ("references/myrefresh_/to/ken hunter2a/readme.md", DEST),
        ("references/myauth_/to/ken hunter2a/readme.md", DEST),
        ("references/myproxy-/authori/zation=x/readme.md", DEST),
        ("SKILL.md", "github.com/myclient_/sec/ret:hunter2"),
        ("SKILL.md", "github.com/myproxy-/authori/zation:x"),
    )
    priv_fn = app.make_privacy_public_filter()
    for rel_path, dest in shadow_paths:
        target = rel_path if dest == DEST else dest
        with pytest.raises(pb.PublicBundleError) as exc_f:
            priv_fn(b"# Clean\n", target)
        assert exc_f.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED
        _assert_path_rejected(rel_path, dest=dest)

    for adv_benign in (
        "token a/" * 8000 + "guide",
        "token x/" * 8000 + "guide",
        "secret notes/" * 4000 + "readme.md",
        "password guide/" * 4000 + "readme.md",
        "authorization notes/" * 3000 + "readme.md",
    ):
        t0 = time.perf_counter()
        assert priv_fn(b"# Clean\n", adv_benign) == b"# Clean\n"
        assert time.perf_counter() - t0 < 1.0

    for adv_secret in (
        "secret=a/" * 4000 + "readme.md",
        "token abcdefgh/" * 4000 + "guide",
    ):
        t0 = time.perf_counter()
        with pytest.raises(pb.PublicBundleError) as exc_kv:
            priv_fn(b"# Clean\n", adv_secret)
        assert exc_kv.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED
        assert time.perf_counter() - t0 < 1.0


def test_round8_p2_dot_destination_sp1_parity_trailing_star_and_reconcile_surrogate() -> None:
    """Round-8 P2s: benign /./ destinations pass, trailing /* requires a component, reconcile checks UTF-8."""
    cand, pol, mat = _cand()
    for benign_dest in (
        "github.com/org/./pem",
        "github.com/org/./key",
        "github.com/org/./env",
        "github.com/org/./p12",
        "github.com/org/./pfx",
        "github.com/org/./env/repo",
    ):
        staged, op = app.stage_public_bundle_for_approval(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=benign_dest, published_at=TS,
        )
        assert staged is not None and op.outcome == "staged"
        app.assert_archive_privacy_clean(staged.archive)

    jwt_dot_dest = (
        "github.com/eyJhbGciOiJIUzI1NiJ9/./"
        "eyJzdWIiOiIxMjM0NTY3ODkwIn0/./"
        "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    )
    _assert_path_rejected("SKILL.md", dest=jwt_dot_dest)

    for pattern, allow_path, reject_path in (
        ("a/*", "references/a", "references/a/b"),
        ("*/*", "SKILL.md", "dir/file.md"),
        ("corp/*", "references/corp", "references/corp/keys.json"),
        ("corp/*/*", "references/corp/readme.md", "references/corp/sub/readme.md"),
    ):
        p_fn = app.make_privacy_public_filter(FilterPolicy(blocked_path_patterns=(pattern,)))
        assert p_fn(b"# Clean\n", allow_path) == b"# Clean\n"
        with pytest.raises(pb.PublicBundleError) as exc_star:
            p_fn(b"# Clean\n", reject_path)
        assert exc_star.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

    bad_pid = pb.PublicSkillId("clean-skill", "sha256:" + "a" * 64)
    object.__setattr__(bad_pid, "public_name", "clean\ud800")
    with pytest.raises(BrainError) as exc_rec:
        pb.reconcile_subject_id(
            store_id="st-1", trust_generation=1, observed_manifests=(), additional_revoked_public_ids=(bad_pid,),
        )
    assert exc_rec.value.code is ErrorCode.INVALID_INPUT

    with pytest.raises(BrainError) as exc_rep:
        sp6_report.OpenPolicyDecision("A-P1\ud800", "t", "p").to_json()
    assert exc_rep.value.code is ErrorCode.INVALID_INPUT


def test_round9_unicode_casefold_eyj_linear_and_all_canonical_json_guards() -> None:
    """Round-9 P1+P2: Unicode re.IGNORECASE parity, O(N) eyJ JWTs, and holdout/proposal validate_json."""
    priv_fn = app.make_privacy_public_filter()
    for rel_path in (
        "references/ba/\u017fic 12345678/readme.md",
        "references/bas/\u0130c 12345678/readme.md",
        "references/bas/\u0131c 12345678/readme.md",
        "references/author/\u0130zation=x/readme.md",
        "references/author/\u0131zation=x/readme.md",
        "references/to/\u212aen 12345678/readme.md",
    ):
        with pytest.raises(pb.PublicBundleError) as exc_u:
            priv_fn(b"# Clean\n", rel_path)
        assert exc_u.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED
        _assert_path_rejected(rel_path)

    for eyj_benign in (
        "eyJ/" * 16000 + "b",
        "eyJaaaa/" * 5000 + "bbbb",
        "eyJaaaa." + "eyJaaaa/" * 4000 + "bbbb",
        "eyJ/" * 15000 + "aaaa.bbbb",
        "eyJ/" * 15000 + "./b",
    ):
        t0 = time.perf_counter()
        assert priv_fn(b"# Clean\n", eyj_benign) == b"# Clean\n"
        assert time.perf_counter() - t0 < 0.5

    for eyj_secret in (
        "references/eyJ123.eyJ1234/5678.9012.3456/readme.md",
        "references/" + "eyJ/" * 1000 + "eyJ1234/5678.9012/abcd.efgh/readme.md",
    ):
        t0 = time.perf_counter()
        with pytest.raises(pb.PublicBundleError) as exc_j:
            priv_fn(b"# Clean\n", eyj_secret)
        assert exc_j.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED
        assert time.perf_counter() - t0 < 0.5

    for bad_key in ("bad\ud800", float("nan"), cast(JsonValue, ("a",))):
        with pytest.raises(BrainError) as exc_duf:
            ho.deterministic_unit_float(1, "v1", "dom", bad_key)
        assert exc_duf.value.code is ErrorCode.INVALID_INPUT
        with pytest.raises(BrainError) as exc_pg:
            pg.generator._cjson(bad_key)
        assert exc_pg.value.code is ErrorCode.INVALID_INPUT

    with pytest.raises(BrainError) as exc_crd:
        ho.compute_request_digest(
            mode=ho.PrepareTaskMode.WORK, task_id="t\ud800",
            principal_id="p", repo_id="r", checkout_id="c", candidates=(),
        )
    assert exc_crd.value.code is ErrorCode.INVALID_INPUT


def test_round10_eyj_linear_everywhere_and_blocked_pattern_isolation() -> None:
    """Round-10 P1/P2: O(N) eyJ scanning everywhere and blocked_path_patterns isolation vs eyK masking."""
    eyj_15k = "eyJ-" * 15000 + ".a.bb.cc.dd"
    for benign_leak in ("eyJ-" * 30000 + ".aaaa", "eyJ-" * 260000 + ".aaaa", "foo_eyJ1234.5678.9012"):
        t0 = time.perf_counter()
        assert scan_for_internal_leaks(benign_leak) == ()
        assert time.perf_counter() - t0 < 0.8 if len(benign_leak) > 500_000 else time.perf_counter() - t0 < 0.5
    for bad_leak in ("eyJ1234.5678.9012", "foo-eyJ1234.5678.9012", "eyJ-" * 15000 + ".aaaa.bbbb"):
        t0 = time.perf_counter()
        assert scan_for_internal_leaks(bad_leak) == ("root:secret_pattern",)
        assert time.perf_counter() - t0 < 0.5

    priv_fn = app.make_privacy_public_filter()
    for b_path in ("eyJ" * 20000 + ".a.bb.cc.dd", eyj_15k, "references/" + eyj_15k):
        t0 = time.perf_counter()
        assert priv_fn(b"# Clean\n", b_path) == b"# Clean\n"
        assert time.perf_counter() - t0 < 0.5
    t0 = time.perf_counter()
    assert priv_fn(eyj_15k.encode("utf-8"), "references/readme.md") == eyj_15k.encode("utf-8")
    assert time.perf_counter() - t0 < 0.5

    for raw_b, rel_p in (
        (b"# Clean\n", "eyJ-" * 15000 + ".aaaa.bbbb"),
        (b"eyJ-" * 15000 + b".aaaa.bbbb", "references/readme.md"),
        (b"# Clean\n", "references/<pri/vate>/" + eyj_15k),
        (("eyJ-" * 15000 + ".a <private>x</private>").encode("utf-8"), "references/readme.md"),
        (b"eyJ-benign aB3$cD4%eF5^gH6&iJ7*kL8(mN9)", "references/readme.md"),
    ):
        t0 = time.perf_counter()
        with pytest.raises(pb.PublicBundleError) as exc_bad:
            priv_fn(raw_b, rel_p)
        assert exc_bad.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED
        assert time.perf_counter() - t0 < 0.5

    cand, pol, mat = _cand(rel_paths=("eyJ-" * 50 + ".a.bb.cc.dd",), raw_prefix=eyj_15k.encode("utf-8"))
    cand = replace(cand, summary="Summary " + "eyJ-" * 200 + ".a.bb.cc.dd")
    staged = pb.stage_public_bundle(
        [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
        target_destination=DEST, published_at=TS, filter_fn=lambda b, _p: b,
    )
    pol_ex = FilterPolicy(blocked_path_patterns=("*exj*", "*eyk*"))
    pol_eyj = FilterPolicy(blocked_path_patterns=("*eyj*",))
    t0 = time.perf_counter()
    app.assert_archive_privacy_clean(staged.archive)
    app.assert_archive_privacy_clean(staged.archive, pol_ex)
    assert time.perf_counter() - t0 < 0.5
    with pytest.raises(pb.PublicBundleError) as exc_arch:
        app.assert_archive_privacy_clean(staged.archive, pol_eyj)
    assert exc_arch.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

    pub_ex, pub_eyj = app.make_privacy_public_filter(pol_ex), app.make_privacy_public_filter(pol_eyj)
    benign_angle = "references/<a>/eyJ/readme.md"
    assert PrivacyFilter().apply(benign_angle, pol_ex).redacted_count == 0
    assert pub_ex(b"# Clean\n", benign_angle) == b"# Clean\n"
    assert pub_ex(b"eyJ-benign-header", "references/readme.md") == b"eyJ-benign-header"
    for rej_fn, raw_b, rel_p in (
        (pub_eyj, b"# Clean\n", benign_angle),
        (pub_eyj, b"eyJ-benign-header", "references/readme.md"),
        (pub_ex, b"# Clean\n", "references/<pri/vate>/eyJ/readme.md"),
        (pub_ex, b"# Clean\n", "references/<pri/vate>/eyJ1234.5678.9012/readme.md"),
    ):
        with pytest.raises(pb.PublicBundleError) as exc_p:
            rej_fn(raw_b, rel_p)
        assert exc_p.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED
