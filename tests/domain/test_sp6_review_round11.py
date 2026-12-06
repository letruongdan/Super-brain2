"""Regression suite (Round 11 P1/P2): _leak_scan Unicode prefilters and _apply_strict container parity."""

from __future__ import annotations

import itertools
import time

import pytest

from superbrain.application import sp6_public_bundle as app
from superbrain.application._sp6_bundle_privacy import _apply_strict
from superbrain.application.privacy import PrivacyFilter, _Run
from superbrain.core._kernel_base import LineageRef, ObjectRef
from superbrain.core._kernel_workspace import FilterPolicy
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.improvement import public_bundle as pb
from superbrain.domain.improvement.public_bundle._leak_scan import scan_for_internal_leaks

TS = "2026-12-06T12:00:00.000000Z"
DEST = "github.com/superbrain-public/skills"


def test_round11_p1_leak_scan_1mib_prefilters_and_unicode_parity() -> None:
    """Round-11 P1: 1 MiB non-matching shapes stay fast and Unicode (?i) tokens stay exact."""
    benign_1m_cases = (
        "eyJ-" * 260000 + ".aaaa",
        "eyJ." * 260000 + "aaaa",
        "https://a?b" * 100000 + "@",
        " ://a?b" * 140000 + "@",
        "a.envx " * 150000,
        "-----" * 200000,
        "authorization " * 75000,
        "skill_id " * 115000,
    )
    for txt in benign_1m_cases:
        t0 = time.perf_counter()
        assert scan_for_internal_leaks(txt) == ()
        assert time.perf_counter() - t0 < 0.5
    t0 = time.perf_counter()
    assert scan_for_internal_leaks("://a?b" * 170000 + "@") == ("root:absolute_path",)
    assert time.perf_counter() - t0 < 0.5

    unicode_twins = (
        ("\u017fecret=1", "root:secret_pattern"),
        ("pa\u017f\u017fword=1", "root:secret_pattern"),
        ("api_\u212aey=1", "root:secret_pattern"),
        ("author\u0130zation: x", "root:secret_pattern"),
        ("author\u0131zation: x", "root:secret_pattern"),
        ("<pr\u0130vate>", "root:private_marker"),
        ("<pr\u0131vate>", "root:private_marker"),
        ("sk\u0130ll_id: 1", "root:internal_ref_marker"),
        ("sk\u0131ll_id: 1", "root:internal_ref_marker"),
        ("\u0130d_rsa", "root:blocked_secret_filename"),
        (".env.\u017f", "root:blocked_secret_filename"),
        ("secret\u017f.yml", "root:blocked_secret_filename"),
        ("wr\u0130ter.lock", "root:internal_store_path"),
        ("bra\u0131n.db", "root:internal_store_path"),
        (".agent\u017f/skills", "root:internal_store_path"),
    )
    for sample, expected_tag in unicode_twins:
        assert scan_for_internal_leaks(sample) == (expected_tag,)

    resources: list[pb.SkillResourceInput] = []
    mat: dict[str, pb.ResourceDistributionEntry] = {}
    for idx in range(16):
        raw = ("eyJ-" * 14500 + f".a.bb.{idx:02d}\n").encode("utf-8")
        dig = digest_bytes(raw)
        resources.append(pb.SkillResourceInput(f"docs/part_{idx:02d}.md", raw, dig, False, False))
        mat[dig] = pb.ResourceDistributionEntry(
            dig, pb.ResourceOrigin.OWNER_AUTHORED, pb.RightsStatus.VERIFIED, "Apache-2.0", True, True, "owner"
        )
    sref = pb.SkillRef("sk-r11", 1, 1, pb.compute_skill_source_digest(tuple(resources)))
    lin = frozenset({LineageRef("own-1", "repo-1", ObjectRef("skill_blob", "obj-r11", 1, resources[0].source_digest))})
    cand = pb.SkillCandidate(
        sref, "clean-1m", "Clean 1 MiB skill.", "own-1", pb.SkillScope.OWNER,
        pb.SkillLifecycleState.ACTIVE, tuple(resources), lin,
    )
    pol = pb.PolicyBundleState(
        store_id="st-1", owner_id="own-1", trust_generation=1,
        o1_policy=pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "Apache-2.0"),
        repo_policies={"repo-1": pb.RepoExportPolicy("repo-1", "own-1", True, True)},
    )
    t0 = time.perf_counter()
    staged, op = app.stage_public_bundle_for_approval(
        [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
        target_destination=DEST, published_at=TS,
    )
    assert staged is not None and op.outcome == "staged"
    assert time.perf_counter() - t0 < 1.0


def _sp1_allows(pf: PrivacyFilter, val: JsonValue, pol: FilterPolicy) -> bool:
    try:
        safe = pf.apply(val, pol)
    except BrainError:
        return False
    return safe.redacted_count == 0 and safe.stripped_keys_count == 0 and safe.value == val


def test_round11_p2_apply_strict_container_manual_submission_and_escape_parity() -> None:
    """Round-11 P2: _apply_strict matches SP1 across manual_submission=False, sensitive_keys, escapes, and nesting."""
    pf = PrivacyFilter()
    pol_ms_false = FilterPolicy(manual_submission=False)
    allowed_cases: tuple[JsonValue, ...] = (
        {"status": "eyJ-123"},
        {"outcome": "eyJ-ok"},
        {"state": "eyJ-1"},
        {"schema_version": "eyJ-v1"},
        {"task_id": "eyJ-" + "a" * 30},
        {"task_id": "eyJ-" + "0123456789abcdefghijklm"},
        {"status": "eyJ-1", "task_id": "eyJ-" + "a" * 30},
    )
    for allowed in allowed_cases:
        assert _sp1_allows(pf, allowed, pol_ms_false)
        _apply_strict(pf, allowed, pol_ms_false, "rejected")

    rejected_cases: tuple[JsonValue, ...] = (
        {"status": "eyJ1234.5678.9012"},
        {"task_id": "eyJ1234.5678.9012"},
        {"extra": "eyJ-123"},
        {"task_id": "eyJ-" + "0123456789abcdefghijklmn"},
        "eyJ-123",
    )
    for rejected in rejected_cases:
        assert not _sp1_allows(pf, rejected, pol_ms_false)
        with pytest.raises(pb.PublicBundleError) as exc_r:
            _apply_strict(pf, rejected, pol_ms_false, "rejected")
        assert exc_r.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

    pol_sk = FilterPolicy(sensitive_keys=frozenset({"ey_k"}))
    assert _sp1_allows(pf, {"eyJ": "clean"}, pol_sk)
    _apply_strict(pf, {"eyJ": "clean"}, pol_sk, "rejected")
    blocked_cases: tuple[JsonValue, ...] = ({"eyK": "clean"}, {"eyk": "clean"})
    for blocked_key in blocked_cases:
        assert not _sp1_allows(pf, blocked_key, pol_sk)
        with pytest.raises(pb.PublicBundleError):
            _apply_strict(pf, blocked_key, pol_sk, "rejected")

    esc_eyj = "eyJ" + '"' * 30000
    over_cap: dict[str, JsonValue] = {"k0": esc_eyj, **{f"p{i}": '"' * 30000 for i in range(1, 18)}}
    over_cap_collide: dict[str, JsonValue] = {"eyJ": '"' * 30000, "eyK": '"' * 30000,
                                              **{f"p{i}": '"' * 30000 for i in range(1, 17)}}
    for big in (over_cap, over_cap_collide):
        assert len(canonical_json(big)) > 1024 * 1024
        assert not _sp1_allows(pf, big, FilterPolicy())
        with pytest.raises(pb.PublicBundleError):
            _apply_strict(pf, big, FilterPolicy(), "rejected")

    mixed_1025: list[JsonValue] = [*("ok" for _ in range(600)), *("eyJ-ok" for _ in range(425))]
    assert not _sp1_allows(pf, mixed_1025, FilterPolicy())
    with pytest.raises(pb.PublicBundleError):
        _apply_strict(pf, mixed_1025, FilterPolicy(), "rejected")

    nested_ok_cases: tuple[JsonValue, ...] = ([{"a": "eyJ-ok"}], {"eyJ": "ok", "eyK": "ok"})
    for nested_ok in nested_ok_cases:
        assert _sp1_allows(pf, nested_ok, FilterPolicy())
        _apply_strict(pf, nested_ok, FilterPolicy(), "rejected")

    nested_bad_cases: tuple[JsonValue, ...] = (
        [{"status": "eyJ1234.5678.9012"}],
        {"a": ["eyJ-ok", ".env"]},
        {"eyJ": "ok", "eyK": "<private>x</private>"},
    )
    for nested_bad in nested_bad_cases:
        assert not _sp1_allows(pf, nested_bad, FilterPolicy())
        with pytest.raises(pb.PublicBundleError):
            _apply_strict(pf, nested_bad, FilterPolicy(), "rejected")


def test_round12_p2_colliding_key_input_bytes_and_multi_level_parity() -> None:
    """Round-12 P2: colliding eyJ/eyK dict keys enforce SP1 _input_bytes alongside canonical_json <= 1 MiB."""
    pf, pol = PrivacyFilter(), FilterPolicy()

    over_inputs: tuple[JsonValue, ...] = (
        {"eyJ": [[""] * 1024 for _ in range(135)], "eyK": [[""] * 1024 for _ in range(135)]},
        {"eyJ": [["a"] * 1024 for _ in range(108)], "eyK": [["a"] * 1024 for _ in range(108)]},
        {
            "outer": {"eyJ": [[""] * 1024 for _ in range(70)], "eyK": [[""] * 1024 for _ in range(70)]},
            "eyJ": [[""] * 1024 for _ in range(70)],
            "eyK": [[""] * 1024 for _ in range(70)],
        },
        {**{f"eyJ{i}": [""] * 450 for i in range(300)}, **{f"eyK{i}": [""] * 450 for i in range(300)}},
    )
    for item in over_inputs:
        assert len(canonical_json(item)) <= 1024 * 1024
        assert not _sp1_allows(pf, item, pol)
        with pytest.raises(pb.PublicBundleError) as exc_oi:
            _apply_strict(pf, item, pol, "rejected")
        assert exc_oi.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

    under_inputs: tuple[JsonValue, ...] = (
        {"eyJ": [[""] * 1024 for _ in range(120)], "eyK": [[""] * 1024 for _ in range(120)]},
        {
            "outer": {"eyJ": [[""] * 1024 for _ in range(50)], "eyK": [[""] * 1024 for _ in range(50)]},
            "eyJ": [[""] * 1024 for _ in range(50)],
            "eyK": [[""] * 1024 for _ in range(50)],
        },
        {**{f"eyJ{i}": "clean" for i in range(300)}, **{f"eyK{i}": "clean" for i in range(300)}},
    )
    for item in under_inputs:
        assert _sp1_allows(pf, item, pol)
        _apply_strict(pf, item, pol, "rejected")

    chunk2_secret: JsonValue = {
        **{f"eyJ{i}": "clean" for i in range(300)},
        **{f"eyK{i}": ("<private>x</private>" if i == 299 else "clean") for i in range(300)},
    }
    assert not _sp1_allows(pf, chunk2_secret, pol)
    with pytest.raises(pb.PublicBundleError):
        _apply_strict(pf, chunk2_secret, pol, "rejected")


def _sp1_input_bytes(pf: PrivacyFilter, pol: FilterPolicy, val: JsonValue) -> int:
    run = _Run(pol, pf._monotonic_ns, None)
    run._measure(val, 1)
    return run._input_bytes


def _eyj_eyk_keys(power: int, count: int | None = None) -> list[str]:
    gen = ("".join(parts) for parts in itertools.product(("eyJ", "eyK"), repeat=power))
    return list(itertools.islice(gen, count)) if count is not None else list(gen)


def _pad_colliding_entry_input_bytes(
    pf: PrivacyFilter,
    pol: FilterPolicy,
    root: dict[str, JsonValue],
    target_dict: dict[str, JsonValue],
    pad_key: str,
    target: int,
) -> list[JsonValue]:
    pad_list: list[JsonValue] = []
    target_dict[pad_key] = pad_list
    need = target - _sp1_input_bytes(pf, pol, root)
    while need >= 4102:
        pad_list.append([""] * 1024)
        need -= 4098
    fill = need - 4
    assert fill >= 0
    pad_list.append("a" * fill)
    assert _sp1_input_bytes(pf, pol, root) == target
    return pad_list


def test_round13_p2_same_target_multi_collision_exact_cap_parity() -> None:
    """Round-13 P2 / Round-14 oracle: colliding-entry padding matches SP1 at <= and > 1,048,576."""
    pf, pol = PrivacyFilter(), FilterPolicy()
    keys_8 = _eyj_eyk_keys(3)
    d8: dict[str, JsonValue] = {k: 0 for k in keys_8[:-1]}
    cases: tuple[tuple[dict[str, JsonValue], dict[str, JsonValue], str, int], ...] = (
        (d8, d8, keys_8[-1], 1048576),
    )
    keys_257 = _eyj_eyk_keys(9, 257)
    d257_low: dict[str, JsonValue] = {k: "x" for k in keys_257[:-1]}
    d257_cap: dict[str, JsonValue] = {k: "x" for k in keys_257[:-1]}
    keys_16 = _eyj_eyk_keys(4)
    inner_16: dict[str, JsonValue] = {k: "x" for k in keys_16[:-1]}
    outer_16: dict[str, JsonValue] = {"outer": inner_16}
    cases = cases + (
        (d257_low, d257_low, keys_257[-1], 1048100),
        (d257_cap, d257_cap, keys_257[-1], 1048576),
        (outer_16, inner_16, keys_16[-1], 1048576),
    )
    for root, target_dict, pad_key, target in cases:
        pad_list = _pad_colliding_entry_input_bytes(pf, pol, root, target_dict, pad_key, target)
        assert len(canonical_json(root)) <= 1048576
        assert _sp1_allows(pf, root, pol)
        _apply_strict(pf, root, pol, "rejected")
        if target == 1048576:
            tail = pad_list[-1]
            assert isinstance(tail, str)
            pad_list[-1] = f"{tail}z"
            assert not _sp1_allows(pf, root, pol)
            with pytest.raises(pb.PublicBundleError) as exc_ov:
                _apply_strict(pf, root, pol, "rejected")
            assert exc_ov.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

    esc_list: list[JsonValue] = ['"' * 30000 for _ in range(17)]
    d_esc: dict[str, JsonValue] = {k: 0 for k in keys_8[:-1]}
    d_esc[keys_8[-1]] = esc_list
    esc_list.append("")
    gap = 1048576 - len(canonical_json(d_esc))
    assert 0 <= gap < 65536
    esc_list[-1] = "a" * gap
    assert len(canonical_json(d_esc)) == 1048576
    assert _sp1_input_bytes(pf, pol, d_esc) < 1048576
    assert _sp1_allows(pf, d_esc, pol)
    _apply_strict(pf, d_esc, pol, "rejected")
    esc_tail = esc_list[-1]
    assert isinstance(esc_tail, str)
    esc_list[-1] = f"{esc_tail}z"
    assert len(canonical_json(d_esc)) == 1048577
    assert not _sp1_allows(pf, d_esc, pol)
    with pytest.raises(pb.PublicBundleError) as exc_esc:
        _apply_strict(pf, d_esc, pol, "rejected")
    assert exc_esc.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

    keys_514 = _eyj_eyk_keys(10, 514)
    d514: dict[str, JsonValue] = {k: "clean" for k in keys_514}
    assert _sp1_allows(pf, d514, pol)
    _apply_strict(pf, d514, pol, "rejected")
    for bad_val in ("<private>x</private>", float("nan"), 2**63, "sk-" + "a" * 20):
        d514_bad = dict(d514)
        d514_bad[keys_514[-1]] = bad_val
        assert not _sp1_allows(pf, d514_bad, pol)
        with pytest.raises(pb.PublicBundleError) as exc_514:
            _apply_strict(pf, d514_bad, pol, "rejected")
        assert exc_514.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED
