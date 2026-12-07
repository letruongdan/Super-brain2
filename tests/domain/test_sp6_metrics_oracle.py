"""Executable SP6 metrics oracle and typed JSON report test suite."""

from __future__ import annotations

import copy
import dataclasses
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import pytest

from superbrain.application.sp6_report import (
    DEFAULT_OPEN_POLICY_DECISIONS,
    PINNED_BASE_COMMIT,
    PINNED_SPEC_PATH,
    PINNED_SPEC_SHA256,
    Sp6MetricsReport,
    build_sp6_metrics_report,
    build_sp6_metrics_report_from_dict,
    get_metric_dictionary,
    parse_metrics_input,
    query_jev_cost,
    query_passive_signals,
    query_skill_usage,
)
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.measurement.metrics import (
    ClaimLabel,
    DurabilityObservation,
    MetricStatus,
    SkillRef,
    compute_metrics_oracle,
)
from superbrain.ports.os import DurabilityTier

_FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "sp6" / "metrics"
_FIXTURES = (
    "funnel_retries_and_dups.json", "local_file_pin_restore_epochs.json",
    "passive_missing_capture_flags.json", "jev_cost_approvals_durability.json",
)


def _load_fixture(name: str) -> dict[str, JsonValue]:
    raw = json.loads((_FIXTURE_DIR / name).read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    return cast(dict[str, JsonValue], raw)


def _oracle_dict(fixture: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    raw = copy.deepcopy(fixture["oracle_input"])
    assert isinstance(raw, dict)
    return raw


_EXPECTED_DECISIONS = {
    "funnel_retries_and_dups.json": {"A-P1"},
    "local_file_pin_restore_epochs.json": {"A-P2"},
    "passive_missing_capture_flags.json": {"A-P3", "A-P6"},
    "jev_cost_approvals_durability.json": {"A-P4", "A-P5", "A-P6"},
}


@pytest.mark.parametrize("fixture_name", _FIXTURES)
def test_fixtures_pin_spec_base_commit_and_open_decisions(fixture_name: str) -> None:
    fx = _load_fixture(fixture_name)
    assert fx["spec_path"] == PINNED_SPEC_PATH
    assert fx["spec_sha256"] == PINNED_SPEC_SHA256
    assert fx["base_commit"] == PINNED_BASE_COMMIT
    dto_map = {d.decision_id: d.status for d in DEFAULT_OPEN_POLICY_DECISIONS}
    assert len(DEFAULT_OPEN_POLICY_DECISIONS) == 6 and set(dto_map) == {f"A-P{i}" for i in range(1, 7)}
    doc_text = (Path(__file__).resolve().parents[2] / "docs" / "design" / "sp6-metrics-report-oracle.md").read_text(
        encoding="utf-8")
    doc_rows = re.findall(r"^\|\s*`(A-P\d+)`\s*\|\s*[^|]+\|\s*[^|]+\|\s*`([^`]+)`\s*\|", doc_text, flags=re.MULTILINE)
    assert len(doc_rows) == 6 and {did: st for did, st in doc_rows} == dto_map
    assert {did for s in _EXPECTED_DECISIONS.values() for did in s} == set(dto_map)
    decisions = cast(list[dict[str, str]], fx["open_policy_decisions"])
    fx_map = {d["decision_id"]: d["policy"] for d in decisions}
    assert len(fx_map) == len(decisions) and set(fx_map) == _EXPECTED_DECISIONS[fixture_name]
    if fixture_name == "funnel_retries_and_dups.json":
        assert fx_map["A-P1"] == next(d.policy for d in DEFAULT_OPEN_POLICY_DECISIONS if d.decision_id == "A-P1")
    for did, txt in fx_map.items():
        assert bool(txt.strip()) and (did != "A-P5" or "'unavailable' / unavailable" in txt)
    md = get_metric_dictionary()
    doc_rows_md = re.findall(
        r"^\|\s*`([a-z0-9_]+)`\s*\|\s*`(skill_funnel|skill_loop|passive_signal|cost|governance|storage|holdout|trends)`"
        r"\s*\|[^|]+\|[^|]+\|[^|]+\|[^|]+\|[^|]+\|[^|]+\|[^|]+\|\s*`([^`]+)`\s*\|",
        doc_text, flags=re.MULTILINE)
    assert len(md.entries) == 25 and [
        (r.metric_id, r.category, r.claim_label.value) for r in md.entries] == doc_rows_md
    by_id = {r.metric_id: r for r in md.entries}
    assert "5-tuple work_ctx" in by_id["skill_agent_claimed"].filter_conditions
    lb_row = by_id["lesson_benefit_holdout"]
    assert ("no failure_reasons" in lb_row.filter_conditions and "finite estimate+CI" in lb_row.filter_conditions
            and lb_row.coverage_fields == ("control_n", "treatment_n", "quality_gates_passed"))
    report = build_sp6_metrics_report_from_dict(_oracle_dict(fx))
    assert isinstance(report, Sp6MetricsReport)
    assert report.open_policy_decisions == DEFAULT_OPEN_POLICY_DECISIONS
    parsed = json.loads(report.to_json())
    assert parsed["pins"] == {
        "spec_path": PINNED_SPEC_PATH,
        "spec_sha256": PINNED_SPEC_SHA256,
        "base_commit": PINNED_BASE_COMMIT,
    }


def test_funnel_retries_dups_served_only_explicit_and_discover() -> None:
    fx = _load_fixture("funnel_retries_and_dups.json")
    exp = cast(dict[str, JsonValue], fx["expected"])
    inp = parse_metrics_input(_oracle_dict(fx))
    res = compute_metrics_oracle(inp)
    assert len(res.skill_slices) == exp["slice_count"] == 1
    sl = res.skill_slices[0]
    lv_exp = cast(dict[str, int], exp["levels"])
    assert (sl.levels.selected, sl.levels.selected_tasks) == (lv_exp["selected"], lv_exp["selected_tasks"])
    assert (sl.levels.served, sl.levels.served_tasks) == (lv_exp["served"], lv_exp["served_tasks"])
    assert (sl.levels.read_ack, sl.levels.read_ack_tasks) == (lv_exp["read_ack"], lv_exp["read_ack_tasks"])
    assert (sl.levels.served_only, sl.levels.served_only_tasks) == (
        lv_exp["served_only"], lv_exp["served_only_tasks"])
    assert (sl.levels.agent_claimed, sl.levels.agent_claimed_tasks) == (
        lv_exp["agent_claimed"], lv_exp["agent_claimed_tasks"])
    assert (sl.levels.observed, sl.levels.observed_tasks) == (lv_exp["observed"], lv_exp["observed_tasks"])
    assert (sl.rules_selected, sl.jev_selected, sl.explicit_served_count) == (
        exp["rules_selected"], exp["jev_selected"], exp["explicit_served_count"]) and (
        sl.rules_selected, sl.jev_selected, sl.explicit_served_count) == (2, 2, 1)
    assert sl.variant_id == "var-strict" and sl.claim_label is ClaimLabel.CORRELATIONAL

    aud_exp = cast(dict[str, int], exp["audit"])
    aud_actual = {f.name: getattr(res.funnel_audit, f.name) for f in dataclasses.fields(res.funnel_audit)}
    assert len(aud_actual) == len(aud_exp) == 13 and aud_actual == aud_exp


def test_local_file_without_delivery_pin_change_and_restore_epochs() -> None:
    fx = _load_fixture("local_file_pin_restore_epochs.json")
    exp, raw = cast(dict[str, JsonValue], fx["expected"]), _oracle_dict(fx)
    res = compute_metrics_oracle(parse_metrics_input(raw))
    assert len(res.skill_slices) == exp["slice_count"] == 4
    assert res.funnel_audit.unattributed_local_digest_match_count == exp["audit_unattributed_local_digest_match_count"]
    assert res.funnel_audit.blocked_no_longer_eligible_count == exp["audit_blocked_no_longer_eligible_count"]
    by_key = {(s.skill_ref.skill_id, s.skill_ref.revision_epoch, s.repo_id): s for s in res.skill_slices}
    loc, ls = by_key[("skill-local", 0, "repo-alpha")], cast(dict[str, int], exp["local_slice"])
    assert (loc.levels.selected, loc.levels.read_ack,
            loc.levels.observed, loc.unattributed_local_digest_match_count) == (
        ls["selected"], ls["read_ack"], ls["observed"], ls["unattributed_local_digest_match_count"])
    pin, ps = by_key[("skill-pin", 0, "repo-alpha")], cast(dict[str, JsonValue], exp["pin_slice"])
    assert (pin.levels.selected, pin.levels.served, pin.levels.read_ack, pin.blocked_no_longer_eligible_count,
            pin.variant_id) == (ps["selected"], ps["served"], ps["read_ack"], ps["blocked_no_longer_eligible_count"],
                                ps["variant_id"])
    ep0 = by_key[("skill-restored", 0, "repo-alpha")]
    ep1, es = by_key[("skill-restored", 1, "repo-beta")], cast(dict[str, JsonValue], exp["epoch1_slice"])
    assert ep0.skill_ref.digest != ep1.skill_ref.digest and (ep0.variant_id, ep1.variant_id) == (
        "var-pre-restore", "var-post-restore") and (ep0.cross_repo_reuse_loads, ep0.cross_harness_reuse_loads) == (0, 0)
    assert (ep1.cross_repo_reuse_loads, ep1.cross_harness_reuse_loads, ep1.patches_after_read_ack) == (
        es["cross_repo_reuse_loads"], es["cross_harness_reuse_loads"], es["patches_after_read_ack"])
    assert ep1.post_use_patch_rate == pytest.approx(es["post_use_patch_rate"])

    # Mutation negative check: drop the MCP delivery/receipt/obs for skill-local, keeping ONLY local-only rows.
    raw_neg = _oracle_dict(fx)
    raw_neg["deliveries"] = [d for d in cast(list[dict[str, JsonValue]], raw_neg["deliveries"])
                             if d["delivery_id"] != "d-local-mcp"]
    raw_neg["send_receipts"] = [r for r in cast(list[dict[str, JsonValue]], raw_neg["send_receipts"])
                                if r["served_receipt_id"] != "r-local-mcp"]
    raw_neg["read_acks"] = [a for a in cast(list[dict[str, JsonValue]], raw_neg["read_acks"])
                            if a["ack_id"] != "a-local-mcp"]
    raw_neg["observed_skill_uses"] = [o for o in cast(list[dict[str, JsonValue]], raw_neg["observed_skill_uses"])
                                      if o["observation_id"] != "obs-local-mcp-ok"]
    neg_res = compute_metrics_oracle(parse_metrics_input(raw_neg))
    neg_loc = next(s for s in neg_res.skill_slices if s.skill_ref.skill_id == "skill-local")
    assert (neg_loc.levels.selected, neg_loc.levels.read_ack, neg_loc.levels.observed) == (0, 0, 0)
    assert neg_loc.unattributed_local_digest_match_count == 2


def test_passive_missing_outcomes_capture_off_and_comparability() -> None:
    fx = _load_fixture("passive_missing_capture_flags.json")
    exp, raw = cast(dict[str, JsonValue], fx["expected"]), _oracle_dict(fx)
    res = compute_metrics_oracle(parse_metrics_input(raw))
    assert res.cross_harness_comparability_warning is exp["comparability_warning"]
    assert res.comparability_reasons == tuple(cast(list[str], exp["comparability_reasons"]))
    by_repo = {(p.repo_id, p.harness_id, p.task_kind): p for p in res.passive_slices}
    assert len(res.passive_slices) == 4 and set(by_repo) == {
        ("repo-active", "claude-code", "bugfix"), ("repo-active", "codex", "bugfix"),
        ("repo-disabled", "claude-code", "bugfix"), ("repo-unlisted", "claude-code", "bugfix")}
    cl, ac = by_repo[("repo-active", "claude-code", "bugfix")], cast(dict[str, JsonValue], exp["active_claude_slice"])
    assert cl.status.value == ac["status"] and cl.claim_label.value == ac["claim_label"]
    assert (cl.task_count, cl.known_outcome_count, cl.unknown_outcome_count, cl.success_count,
            cl.failure_count) == (ac["task_count"], ac["known_outcome_count"], ac["unknown_outcome_count"],
                                   ac["success_count"], ac["failure_count"])
    assert cl.user_correction_rate == pytest.approx(ac["user_correction_rate"])
    assert cl.tool_error_rate == pytest.approx(ac["tool_error_rate"])
    assert (cl.tool_calls_success, cl.tool_calls_failed, cl.tool_calls_unknown) == (6, 2, ac["tool_calls_unknown"])
    assert cl.turns_mean == pytest.approx(ac["turns_mean"]) and cl.tokens_mean == pytest.approx(ac["tokens_mean"])
    assert (cl.turns_unavailable_count, cl.tokens_unavailable_count, cl.duration_unavailable_count) == (
        ac["turns_unavailable_count"], ac["tokens_unavailable_count"], ac["duration_unavailable_count"])
    assert cl.handoff_staleness_mean_s == pytest.approx(ac["handoff_staleness_mean_s"])
    assert (cl.handoff_no_agent_takeovers, cl.user_constraint_change_proposals) == (
        ac["handoff_no_agent_takeovers"], ac["user_constraint_change_proposals"])
    cx, ax = by_repo[("repo-active", "codex", "bugfix")], cast(dict[str, JsonValue], exp["active_codex_slice"])
    assert (cx.capture_tier, cx.capture_gaps_count, cx.capture_gaps_estimated_events, cx.failure_count) == (
        ax["capture_tier"], ax["capture_gaps_count"], ax["capture_gaps_estimated_events"], ax["failure_count"])
    dis, ds = by_repo[("repo-disabled", "claude-code", "bugfix")], cast(dict[str, str], exp["disabled_slice"])
    assert (dis.status.value, dis.reason, dis.claim_label.value) == (ds["status"], ds["reason"], ds["claim_label"])
    assert (dis.user_correction_rate, dis.tool_error_rate, dis.turns_mean) == (None, None, None)
    unl, us = by_repo[("repo-unlisted", "claude-code", "bugfix")], cast(dict[str, str], exp["unlisted_slice"])
    assert (unl.status.value, unl.reason, unl.claim_label.value) == (us["status"], us["reason"], us["claim_label"])
    sl, sle = res.skill_loop, cast(dict[str, int], exp["skill_loop"])
    assert (sl.material_task_count, sl.agent_authored_count, sl.review_authored_count, sl.rehearsal_native_passed,
            sl.rehearsal_native_failed, sl.rehearsal_fixture_count) == (
        sle["material_task_count"], sle["agent_authored_count"], sle["review_authored_count"],
        sle["rehearsal_native_passed"], sle["rehearsal_native_failed"], sle["rehearsal_fixture_count"])
    dur_e = cast(dict[str, JsonValue], exp["durability"])
    assert sl.claim_label is ClaimLabel.CORRELATIONAL and res.durability.active_tier == dur_e["active_tier"]
    assert res.durability.power_loss_claim_allowed is dur_e["power_loss_claim_allowed"]
    assert len(sl.error_before_after) == 1 and sl.error_before_after[0].before_repeat_rate == pytest.approx(1.0)


def test_jev_cost_approvals_durability_lessons_and_trends() -> None:
    fx = _load_fixture("jev_cost_approvals_durability.json")
    exp, raw = cast(dict[str, JsonValue], fx["expected"]), _oracle_dict(fx)
    res = compute_metrics_oracle(parse_metrics_input(raw))
    jc, je = res.jev_cost, cast(dict[str, JsonValue], exp["jev_cost"])
    assert (jc.invocation_count, jc.settled_count, jc.known_cost) == (
        je["invocation_count"], je["settled_count"], je["known_cost"])
    assert (jc.unknown_cost_count, jc.unknown_cost_reserved_exposure) == (
        je["unknown_cost_count"], je["unknown_cost_reserved_exposure"])
    assert (jc.reserved_count, jc.reserved_amount, jc.outcome_unknown_count, jc.outcome_unknown_amount) == (
        je["reserved_count"], je["reserved_amount"], je["outcome_unknown_count"], je["outcome_unknown_amount"])
    assert (jc.unreconciled_reservation_count, jc.unreconciled_reservation_amount, jc.conservative_total_exposure) == (
        je["unreconciled_reservation_count"], je["unreconciled_reservation_amount"], je["conservative_total_exposure"])
    assert jc.price_drift_warning is je["price_drift_warning"] and jc.price_drift_invocation_ids == tuple(
        cast(list[str], je["price_drift_invocation_ids"]))
    assert (jc.unresolved_accounting_locks_count, jc.skill_review_invocation_count) == (
        je["unresolved_accounting_locks_count"], je["skill_review_invocation_count"])
    ap, ape = res.approval_assurance, cast(dict[str, int], exp["approvals"])
    assert (ap.total_approvals, ap.high_risk_key_authorization_count, ap.confirm_only_count) == (
        ape["total"], ape["high_risk_key_authorization_count"], ape["confirm_only_count"])
    de = cast(dict[str, JsonValue], exp["durability"])
    assert (res.durability.active_tier == de["active_tier"]
            and res.durability.power_loss_claim_allowed is de["power_loss_claim_allowed"])
    raw_pl = _oracle_dict(fx)
    cast(dict[str, JsonValue], raw_pl["durability"])["tier"] = "power_loss_durable"
    pl_res = compute_metrics_oracle(parse_metrics_input(raw_pl))
    assert pl_res.durability.active_tier == "power_loss_durable" and pl_res.durability.power_loss_claim_allowed is True
    by_lesson = {(b.lesson_id, b.revision_epoch, b.revision, b.digest): b for b in res.lesson_benefits}
    le = cast(dict[str, dict[str, str]], exp["lessons"])
    assert len(res.lesson_benefits) == len(by_lesson) == len(le) > 0
    assert {b.lesson_id: b for b in res.lesson_benefits}.keys() == set(le)
    for b in by_lesson.values():
        assert (b.status.value, b.claim_label.value) == (le[b.lesson_id]["status"], le[b.lesson_id]["claim_label"])
    l_pos = next(x for x in cast(list[dict[str, JsonValue]], raw["lesson_benefits"])
                 if x["lesson_id"] == "lesson-causal-pass")
    raw_iso_pos = {**raw, "lesson_benefits": [
        {**l_pos, "lesson_id": "iso-1", "control_n": 30}, {**l_pos, "lesson_id": "iso-2", "control_n": 30}]}
    raw_iso_neg = {**raw, "lesson_benefits": [
        {**l_pos, "lesson_id": "iso-1", "control_n": 29}, {**l_pos, "lesson_id": "iso-2", "control_n": 30}]}
    pos_b = {b.lesson_id: b.claim_label
             for b in compute_metrics_oracle(parse_metrics_input(raw_iso_pos)).lesson_benefits}
    neg_b = {b.lesson_id: b.claim_label
             for b in compute_metrics_oracle(parse_metrics_input(raw_iso_neg)).lesson_benefits}
    assert pos_b == {"iso-1": ClaimLabel.CAUSAL, "iso-2": ClaimLabel.CAUSAL}
    assert neg_b == {"iso-1": ClaimLabel.CORRELATIONAL, "iso-2": ClaimLabel.CAUSAL}
    assert res.trends_status.value == exp["trends_status"] and len(res.trends) == 2
    assert (res.trends[0].period_id, res.trends[0].delivery_read_acks, res.trends[0].jev_known_cost) == (
        "2026-W48", 1, "0.125")
    assert (res.trends[1].period_id, res.trends[1].served_only, res.trends[1].jev_known_cost,
            res.trends[1].jev_unreconciled_or_unknown) == ("2026-W49", 1, "0.3", 3)


def test_canonical_json_permutation_invariance_and_query_filters() -> None:
    fx = _load_fixture("funnel_retries_and_dups.json")
    raw1 = _oracle_dict(fx)
    raw2 = _oracle_dict(fx)
    for key in ("deliveries", "send_receipts", "read_acks", "agent_claims", "observed_skill_uses"):
        seq = cast(list[JsonValue], raw2[key])
        seq.reverse()
    j1 = build_sp6_metrics_report_from_dict(raw1).to_json()
    j2 = build_sp6_metrics_report_from_dict(raw2).to_json()
    assert j1 == j2
    decoded = json.loads(j1)
    assert decoded["skill_usage"]["claim_label"] == "tương quan"
    assert decoded["skill_usage"]["slices"][0]["selector_breakdown"] == {"rules": 2, "jev": 2}

    inp = parse_metrics_input(raw1)
    q_match = query_skill_usage(inp, skill_id="skill-verify", variant_id="var-strict", os_name="linux")
    assert len(q_match.slices) == 1 and q_match.status is MetricStatus.OK
    q_empty = query_skill_usage(inp, os_name="macos")
    assert len(q_empty.slices) == 0 and q_empty.status is MetricStatus.INSUFFICIENT_DATA

    fx_p = _load_fixture("passive_missing_capture_flags.json")
    inp_p = parse_metrics_input(_oracle_dict(fx_p))
    qp = query_passive_signals(inp_p, repo_id="repo-disabled")
    assert len(qp.slices) == 1 and qp.status is MetricStatus.UNAVAILABLE and qp.claim_label is ClaimLabel.UNAVAILABLE

    fx_j = _load_fixture("jev_cost_approvals_durability.json")
    qj = query_jev_cost(parse_metrics_input(_oracle_dict(fx_j)))
    assert qj.status is MetricStatus.OK and json.loads(qj.to_json())["summary"]["known_cost"] == "0.425"

    md = get_metric_dictionary()
    assert len(md.entries) == 25
    assert json.loads(md.to_json())["pins"]["spec_sha256"] == PINNED_SPEC_SHA256
    assert build_sp6_metrics_report(inp).pins.base_commit == PINNED_BASE_COMMIT


def test_fail_closed_validation_rejects_corrupt_and_conflicting_inputs() -> None:
    fx = _load_fixture("funnel_retries_and_dups.json")

    bad_bool = _oracle_dict(fx)
    cast(list[dict[str, JsonValue]], bad_bool["deliveries"])[0]["nominated_skills"] = [
        {"skill_id": "s1", "revision_epoch": True, "revision": 1, "digest": "sha256:" + ("a" * 64)}
    ]
    with pytest.raises(BrainError) as exc_info:
        parse_metrics_input(bad_bool)
    assert exc_info.value.code is ErrorCode.INVALID_INPUT

    bad_key = _oracle_dict(fx)
    bad_key["unexpected_extra_field"] = 1
    with pytest.raises(BrainError):
        parse_metrics_input(bad_key)

    bad_conflict_deliv = _oracle_dict(fx)
    delivs = cast(list[dict[str, JsonValue]], bad_conflict_deliv["deliveries"])
    delivs[1]["mode"] = "discover"  # Same delivery_id, conflicting payload.
    with pytest.raises(BrainError) as exc_c:
        compute_metrics_oracle(parse_metrics_input(bad_conflict_deliv))
    assert exc_c.value.code is ErrorCode.INTEGRITY_FAILURE

    bad_ack_conflict = _oracle_dict(fx)
    acks = cast(list[dict[str, JsonValue]], bad_ack_conflict["read_acks"])
    acks[1]["resource_digests"] = [{"name": "OTHER.md", "digest": "sha256:" + ("9" * 64)}]
    res_ack_conflict = compute_metrics_oracle(parse_metrics_input(bad_ack_conflict))
    assert res_ack_conflict.funnel_audit.invalid_read_ack_count == 2

    bad_nan = _oracle_dict(_load_fixture("jev_cost_approvals_durability.json"))
    cast(list[dict[str, JsonValue]], bad_nan["lesson_benefits"])[0]["effect_estimate"] = float("nan")
    with pytest.raises(BrainError):
        parse_metrics_input(bad_nan)

    bad_app = _oracle_dict(_load_fixture("jev_cost_approvals_durability.json"))
    cast(list[dict[str, JsonValue]], bad_app["approvals"])[0]["assurance"] = "confirm_only"
    with pytest.raises(BrainError):
        parse_metrics_input(bad_app)

    # Single-period trends + all-unknown tool calls stay insufficient/None (never 0.0) and unknown outcome != success.
    raw_edge = _oracle_dict(_load_fixture("passive_missing_capture_flags.json"))
    raw_edge["tasks"] = [
        {
            "task_id": "t-unk-only",
            "repo_id": "repo-active",
            "harness_id": "claude-code",
            "os_name": "windows",
            "task_kind": "ops",
            "period_id": "2026-W50",
            "capture_tier": "verified_host",
            "observed_outcome": None,
            "repeat_error_after_lesson": None,
            "error_signatures": ["sig-unknown-repeat"],
            "tool_calls_success": 0,
            "tool_calls_failed": 0,
            "tool_calls_unknown": 4,
        }
    ]
    raw_edge["sessions"] = []
    edge_res = compute_metrics_oracle(parse_metrics_input(raw_edge))
    edge_p = next(p for p in edge_res.passive_slices if p.task_kind == "ops")
    assert (edge_p.unknown_outcome_count, edge_p.success_count, edge_p.tool_error_rate) == (1, 0, None)
    assert edge_res.skill_loop.error_before_after == ()
    assert edge_res.trends_status is MetricStatus.INSUFFICIENT_DATA

    # Cross-OS receipt mismatch must fail closed into invalid_send_receipt_count.
    raw_os = _oracle_dict(_load_fixture("funnel_retries_and_dups.json"))
    cast(list[dict[str, JsonValue]], raw_os["send_receipts"])[2]["os_name"] = "windows"
    os_res = compute_metrics_oracle(parse_metrics_input(raw_os))
    assert os_res.funnel_audit.invalid_send_receipt_count == 1

    # Mismatched spec_sha256 in JSON input must fail closed with UNSUPPORTED_VERSION.
    bad_spec = _oracle_dict(fx)
    bad_spec["spec_sha256"] = "0" * 64
    with pytest.raises(BrainError) as exc_spec:
        parse_metrics_input(bad_spec)
    assert exc_spec.value.code is ErrorCode.UNSUPPORTED_VERSION


def test_passive_and_trend_exclude_unavailable_capture_tasks() -> None:
    fx = _load_fixture("passive_missing_capture_flags.json")

    # Mixed (verified_host + unavailable) slice under automatic_capture=True:
    # unavailable task and its session must not pollute passive rates, handoffs, gaps, or trends.
    raw_mix = _oracle_dict(fx)
    raw_mix["tasks"] = [
        {
            "task_id": "t-ok-1",
            "repo_id": "repo-active",
            "harness_id": "claude-code",
            "os_name": "windows",
            "task_kind": "ops",
            "period_id": "2026-W50",
            "capture_tier": "verified_host",
            "observed_outcome": "success",
            "repeat_error_after_lesson": False,
            "tool_calls_success": 3,
            "tool_calls_failed": 1,
            "tool_calls_unknown": 1,
            "time_to_green_ms": 500,
            "handoff_agent_updates": 2,
            "handoff_worker_refreshes": 1,
            "handoff_takeover_staleness_s": [10],
            "handoff_no_agent_takeovers": 0,
            "user_constraint_change_proposals": 1,
            "capture_gaps_count": 1,
            "capture_gaps_estimated_events": 2,
        },
        {
            "task_id": "t-unavail-2",
            "repo_id": "repo-active",
            "harness_id": "claude-code",
            "os_name": "windows",
            "task_kind": "ops",
            "period_id": "2026-W50",
            "capture_tier": "unavailable",
            "observed_outcome": "failure",
            "repeat_error_after_lesson": True,
            "tool_calls_success": 1,
            "tool_calls_failed": 9,
            "tool_calls_unknown": 5,
            "time_to_green_ms": 9000,
            "handoff_agent_updates": 20,
            "handoff_worker_refreshes": 10,
            "handoff_takeover_staleness_s": [999],
            "handoff_no_agent_takeovers": 5,
            "user_constraint_change_proposals": 4,
            "capture_gaps_count": 7,
            "capture_gaps_estimated_events": 12,
        },
    ]
    raw_mix["sessions"] = [
        {
            "session_ref": "sha256:" + ("1" * 64),
            "task_id": "t-ok-1",
            "repo_id": "repo-active",
            "harness_id": "claude-code",
            "os_name": "windows",
            "period_id": "2026-W50",
            "turns": 4,
            "tokens": 400,
            "duration_ms": 1000,
        },
        {
            "session_ref": "sha256:" + ("2" * 64),
            "task_id": "t-unavail-2",
            "repo_id": "repo-active",
            "harness_id": "claude-code",
            "os_name": "windows",
            "period_id": "2026-W50",
            "turns": 100,
            "tokens": 9000,
            "duration_ms": 50000,
        },
    ]
    mix_res = compute_metrics_oracle(parse_metrics_input(raw_mix))
    mp = next(p for p in mix_res.passive_slices if p.task_kind == "ops")
    assert (mp.status, mp.claim_label, mp.capture_tier) == (MetricStatus.OK, ClaimLabel.CORRELATIONAL, "mixed")
    assert (mp.task_count, mp.known_outcome_count, mp.unknown_outcome_count, mp.success_count, mp.failure_count) == (
        2, 1, 1, 1, 0,
    )
    assert mp.repeat_error_known_tasks == 1 and mp.repeat_error_after_lesson_rate == pytest.approx(0.0)
    assert (mp.tool_calls_success, mp.tool_calls_failed, mp.tool_calls_unknown) == (3, 1, 1)
    assert mp.tool_error_rate == pytest.approx(0.25)
    assert mp.time_to_green_tasks == 1 and mp.time_to_green_mean_ms == pytest.approx(500.0)
    assert mp.handoff_agent_updates_per_task == pytest.approx(2.0)
    assert mp.handoff_worker_refreshes_per_task == pytest.approx(1.0)
    assert mp.handoff_staleness_mean_s == pytest.approx(10.0)
    assert (mp.handoff_no_agent_takeovers, mp.user_constraint_change_proposals) == (0, 1)
    assert mp.turns_unavailable_count == 1
    assert mp.turns_mean == pytest.approx(4.0)
    assert mp.tokens_mean == pytest.approx(400.0)
    assert mp.duration_mean_ms == pytest.approx(1000.0)
    assert (mp.capture_gaps_count, mp.capture_gaps_estimated_events, mp.unavailable_count) == (1, 2, 1)
    tr0 = mix_res.trends[0]
    assert (tr0.tasks_observed, tr0.unknown_outcomes) == (1, 1)
    assert tr0.tool_error_rate == pytest.approx(0.25)

    # All-unavailable slice under automatic_capture=True: must be UNKNOWN + UNAVAILABLE claim + None rates (never 0.0).
    raw_all_u = copy.deepcopy(raw_mix)
    raw_all_u["tasks"] = [cast(list[dict[str, JsonValue]], raw_mix["tasks"])[1]]
    raw_all_u["sessions"] = [cast(list[dict[str, JsonValue]], raw_mix["sessions"])[1]]
    u_res = compute_metrics_oracle(parse_metrics_input(raw_all_u))
    up = next(p for p in u_res.passive_slices if p.task_kind == "ops")
    assert (up.status, up.claim_label, up.capture_tier) == (
        MetricStatus.UNKNOWN, ClaimLabel.UNAVAILABLE, "unavailable",
    )
    assert (up.handoff_agent_updates_per_task, up.handoff_worker_refreshes_per_task, up.tool_error_rate,
            up.turns_mean, up.turns_unavailable_count, up.capture_gaps_count) == (None, None, None, None, 1, 0)
    assert (u_res.trends[0].tasks_observed, u_res.trends[0].unknown_outcomes, u_res.trends[0].claim_label) == (
        0, 1, ClaimLabel.UNAVAILABLE,
    )

    assert SkillRef("skill-x", 0, 1, "sha256:" + ("a" * 64)).key() == ("skill-x", 0, 1, "sha256:" + ("a" * 64))
    assert DurabilityObservation(DurabilityTier.POWER_LOSS).tier is DurabilityTier.POWER_LOSS
