"""Dedicated Round-33 regression & witness tests for Stream A (metrics P2-1..P2-4)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, cast

import pytest

from superbrain.application import sp6_report as m_app
from superbrain.core import kernel as kern
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.measurement import metrics as mt
from superbrain.domain.measurement.metrics import _funnel_helpers as mfh

_ROOT = Path(__file__).resolve().parents[2]
_D1, _D2, _D3 = "sha256:" + "1" * 64, "sha256:" + "2" * 64, "sha256:" + "3" * 64
_RES1 = (kern.ResourceDigest("SKILL.md", _D1),)
_RES2 = (kern.ResourceDigest("SKILL.md", _D2),)
_EXP_HEADERS = [
    "`metric_id`", "Category", "Definition", "Numerator", "Denominator",
    "Scope", "Dedup Key", "Filter Conditions", "Observation Coverage Fields", "Claim Label",
]
_CATS = {m.category for m in mt.METRIC_DICTIONARY}


def _minp(
    deliveries: tuple[mt.SkillDeliveryRecord, ...],
    *,
    receipts: tuple[mt.SkillSendReceiptRecord, ...] = (),
    obs: tuple[mt.ObservedSkillUseRecord, ...] = (),
    tasks: tuple[mt.TaskObservationRecord, ...] = (),
    lessons: tuple[mt.LessonBenefitInput, ...] = (),
) -> mt.MetricsOracleInput:
    return mt.MetricsOracleInput(
        mt.PINNED_SPEC_PATH, mt.PINNED_SPEC_SHA256, mt.PINNED_BASE_COMMIT,
        (mt.RepoObservationConfig("r1"),), (), deliveries, receipts, (), (), obs, (),
        tasks, (), (), (), (), mt.DurabilityObservation(None), lessons,
    )


def _validate_metrics_oracle_markdown(doc_text: str) -> None:
    headings = re.findall(r"^(#{2,3})\s+(.+)$", doc_text, flags=re.MULTILINE)
    assert len(headings) == len(set(headings)), "duplicate level-2 or level-3 headings"
    sample_ids = re.findall(r"^###\s+(Sample [A-Z]):", doc_text, flags=re.MULTILINE)
    assert len(sample_ids) == len(set(sample_ids)), "duplicate sample ID heading"

    def _no_dup(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        keys = [k for k, _ in pairs]
        assert len(keys) == len(set(keys)), "duplicate JSON key"
        return dict(pairs)

    for blk in re.findall(r"```json\n(.*?)\n```", doc_text, flags=re.DOTALL):
        json.loads(blk, object_pairs_hook=_no_dup)

    sec2 = doc_text.split("## 2. Formal Metric Dictionary", 1)[1].split("\n---", 1)[0]
    table_lines = [ln for ln in sec2.splitlines() if ln.strip().startswith("|")]
    assert len(table_lines) == 2 + len(mt.METRIC_DICTIONARY) == 27
    headers = [c.strip() for c in table_lines[0].strip().strip("|").split("|")]
    assert headers == _EXP_HEADERS
    for ln in table_lines[2:]:
        cols = [c.strip() for c in ln.strip().strip("|").split("|")]
        assert len(cols) == 10 and cols[0].startswith("`") and cols[0].endswith("`")
        assert cols[1].strip("`") in _CATS


def test_r33_a_p2_1_fallback_delivery_redaction_six_variants() -> None:
    """A P2-1: unattributed local fallback checks own WORK ctx only across all 6 variants."""
    sk = mt.SkillRef("sk-t", 0, 1, _D1)
    sk_nom = mt.SkillRef("sk-nom", 0, 1, _D2)
    dw_clean = mt.SkillDeliveryRecord("dw-cln", "t-1", "work", "r1", "claude", "linux", "u1",
                                      kern.SelectorPath.RULES, (sk_nom,), ())
    other_delivs = (
        mt.SkillDeliveryRecord("dd-disc", "t-1", "discover", "r1", "claude", "linux", "u1",
                               kern.SelectorPath.RULES, (), ("sk-t",)),
        mt.SkillDeliveryRecord("dw-princ", "t-1", "work", "r1", "claude", "linux", "u2",
                               kern.SelectorPath.RULES, (), ("sk-t",)),
        mt.SkillDeliveryRecord("dw-repo", "t-1", "work", "r2", "claude", "linux", "u1",
                               kern.SelectorPath.RULES, (), ("sk-t",)),
        mt.SkillDeliveryRecord("dw-harn", "t-1", "work", "r1", "codex", "linux", "u1",
                               kern.SelectorPath.RULES, (), ("sk-t",)),
        mt.SkillDeliveryRecord("dw-os", "t-1", "work", "r1", "claude", "windows", "u1",
                               kern.SelectorPath.RULES, (), ("sk-t",)),
        mt.SkillDeliveryRecord("dw-task", "t-2", "work", "r1", "claude", "linux", "u1",
                               kern.SelectorPath.RULES, (), ("sk-t",)),
    )
    delivs = (dw_clean, *other_delivs)
    # 1..4: None, nonexistent ID, DISCOVER, and every foreign WorkCtx stay local fallback (not unverified).
    for did in (None, "no-such-deliv", "dd-disc", "dw-princ", "dw-repo", "dw-harn", "dw-os", "dw-task"):
        for local_flag in (False, True):
            ob = mt.ObservedSkillUseRecord("ob-v", "t-1", did, "r1", "claude", "linux", "u1",
                                           sk, _RES1, mt.CaptureTier.VERIFIED_HOST, local_flag)
            res = mt.compute_metrics_oracle(_minp(delivs, obs=(ob,)))
            sl = next(s for s in res.skill_slices if s.skill_ref == sk)
            assert (sl.levels.observed, sl.unattributed_local_digest_match_count,
                    res.funnel_audit.unattributed_local_digest_match_count,
                    res.funnel_audit.unverified_observed_count) == (0, 1, 1, 0)

    # 5: same-WorkCtx WORK redaction suppresses local fallback into unverified_observed_count.
    dw_red = mt.SkillDeliveryRecord("dw-red", "t-1", "work", "r1", "claude", "linux", "u1",
                                    kern.SelectorPath.RULES, (), ("sk-t",))
    for did in (None, "dw-red", "dd-disc"):
        ob_r = mt.ObservedSkillUseRecord("ob-r", "t-1", did, "r1", "claude", "linux", "u1",
                                         sk, _RES1, mt.CaptureTier.VERIFIED_HOST, False)
        res_r = mt.compute_metrics_oracle(_minp((*delivs, dw_red), obs=(ob_r,)))
        assert not any(s.skill_ref == sk for s in res_r.skill_slices)
        assert (res_r.funnel_audit.unattributed_local_digest_match_count,
                res_r.funnel_audit.unverified_observed_count) == (0, 1)

    ctx1 = ("t-1", "u1", "r1", "claude", "linux")
    ctx2 = ("t-2", "u1", "r1", "claude", "linux")
    assert mfh.is_redacted_in_work_ctx(
        "sk-t", ctx1, "dw-for", redacted_by_delivery={"dw-for": frozenset({"sk-t"})},
        redacted_by_work_ctx={}, work_ctx_by_delivery={"dw-for": ctx2},
    ) is False
    rcpt_red = mt.SkillSendReceiptRecord("rc-red", "dw-red", "t-1", "u1", "r1", "claude", "linux",
                                         sk, mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, _RES1)
    fa_red = mt.compute_metrics_oracle(_minp((dw_red,), receipts=(rcpt_red,))).funnel_audit
    assert fa_red.redacted_delivery_items_count == 1

    # 6: bound Delivery receipt with mismatched digest does NOT promote to observed; counts as unattributed fallback.
    rcpt = mt.SkillSendReceiptRecord("rc-nom", "dw-cln", "t-1", "u1", "r1", "claude", "linux",
                                     sk_nom, mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, _RES2)
    ob_mis = mt.ObservedSkillUseRecord("ob-mis", "t-1", "dw-cln", "r1", "claude", "linux", "u1",
                                       sk_nom, _RES1, mt.CaptureTier.VERIFIED_HOST, False)
    res_mis = mt.compute_metrics_oracle(_minp((dw_clean,), receipts=(rcpt,), obs=(ob_mis,)))
    sl_nom = next(s for s in res_mis.skill_slices if s.skill_ref == sk_nom)
    assert (sl_nom.levels.observed, sl_nom.unattributed_local_digest_match_count,
            res_mis.funnel_audit.unattributed_local_digest_match_count,
            res_mis.funnel_audit.unverified_observed_count) == (0, 1, 1, 0)


def test_r33_a_p2_2_markdown_json_structure_and_multi_lesson_refs() -> None:
    """A P2-2: reject dup ### titles, unbackticked/bad rows, header changes, nested dup JSON keys, & ref collapse."""
    doc_text = (_ROOT / "docs" / "design" / "sp6-metrics-report-oracle.md").read_text(encoding="utf-8")
    _validate_metrics_oracle_markdown(doc_text)

    tampered = (
        doc_text.replace("### Sample A:", "### Sample A: alt\n\n```json\n{}\n```\n\n### Sample A:", 1),
        doc_text + "\n### Sample B: Report\n\n```json\n{}\n```\n",
        doc_text.replace("| `lesson_benefit_holdout` |", "| unbackticked | x |\n| `lesson_benefit_holdout` |", 1),
        doc_text.replace(
            "| `lesson_benefit_holdout` |",
            "| `extra_bad` | `bogus_cat` | d | n | d | s | k | f | c | `l` |\n"
            "| `lesson_benefit_holdout` |", 1,
        ),
        doc_text.replace("| `metric_id` | Category |", "| `metric_id` | Scope |", 1),
        doc_text.replace('"open_policy_decisions": [', '"nested_x": {"k": 1, "k": 2}, "open_policy_decisions": [', 1),
    )
    for bad_doc in tampered:
        with pytest.raises(AssertionError):
            _validate_metrics_oracle_markdown(bad_doc)

    # Nested dict dup inside Sample JSON specifically tested too.
    with pytest.raises(AssertionError):
        _validate_metrics_oracle_markdown(doc_text + '\n```json\n{"outer": {"dup": 1, "dup": 2}}\n```\n')

    # Same lesson_id across distinct (revision_epoch, revision, digest) must remain separate rows.
    l0 = mt.LessonBenefitInput("les-shared", 0, 1, _D1, 35, 35, 0.2, 0.7, 0.5, 0.2, 0.7, True, (), "multi_user")
    l1 = mt.LessonBenefitInput("les-shared", 1, 1, _D2, 35, 35, 0.2, 0.6, 0.4, 0.1, 0.6, True, (), "multi_user")
    res_l = mt.compute_metrics_oracle(_minp((), lessons=(l0, l1)))
    assert [(row.lesson_id, row.revision_epoch, row.digest) for row in res_l.lesson_benefits] == [
        ("les-shared", 0, _D1), ("les-shared", 1, _D2),
    ]


def test_r33_a_p2_3_ap2_full_parity_and_dictionary_keys() -> None:
    """A P2-3: full-string A-P2 equality across code/Sample C/fixture/ledger and 10-field get_metric_dictionary()."""
    ap2_code = next(d.policy for d in m_app.DEFAULT_OPEN_POLICY_DECISIONS if d.decision_id == "A-P2")
    doc_text = (_ROOT / "docs" / "design" / "sp6-metrics-report-oracle.md").read_text(encoding="utf-8")
    m_c = re.search(r"### Sample C:[^\n]*\n\n```json\n(.*?)\n```", doc_text, re.S)
    assert m_c is not None
    sample_c = cast(dict[str, JsonValue], json.loads(m_c.group(1)))
    c_decs = cast(list[dict[str, str]], sample_c["open_policy_decisions"])
    ap2_sample_c = next(d["policy"] for d in c_decs if d["decision_id"] == "A-P2")

    fx_path = _ROOT / "tests" / "fixtures" / "sp6" / "metrics" / "local_file_pin_restore_epochs.json"
    fx = cast(dict[str, JsonValue], json.loads(fx_path.read_text(encoding="utf-8")))
    ap2_fx = next(
        d["policy"] for d in cast(list[dict[str, str]], fx["open_policy_decisions"]) if d["decision_id"] == "A-P2"
    )
    ledger = (_ROOT / "docs" / "design" / "sp6-handover-ledger.md").read_text(encoding="utf-8")
    m_led = re.search(r"^\|\s*`A-P2`\s*\|[^|]+\|[^|]+\|[^|]+\|\s*`([^`]+)`\s*\|", ledger, re.MULTILINE)
    assert m_led is not None
    ap2_ledger = m_led.group(1)

    assert ap2_code == ap2_sample_c == ap2_fx == ap2_ledger
    flipped = ("NEVER count VERIFIED_HOST local files with non-empty resource_digests and not red_local "
               "even in unattributed_local_digest_match_count.")
    assert flipped != ap2_code and all(tok in flipped for tok in ("VERIFIED_HOST", "resource_digests", "not red_local"))

    d_rows = cast(list[dict[str, JsonValue]], m_app.get_metric_dictionary().to_dict()["entries"])
    assert len(d_rows) == 25
    exp_keys = {
        "metric_id", "category", "definition", "numerator", "denominator",
        "scope", "dedup_key", "filter_conditions", "coverage_fields", "claim_label",
    }
    assert all(set(r.keys()) == exp_keys for r in d_rows)


def test_r33_a_p2_4_error_signature_dedup_and_capture_tiers() -> None:
    """A P2-4: dedup error_signatures per (task_id, error_signature) and verify task_observed_outcomes tiers."""
    t_dup = mt.TaskObservationRecord(
        "t-1", "r1", "claude", "linux", "bugfix", "p1", mt.CaptureTier.VERIFIED_HOST,
        observed_outcome=mt.OutcomeValue.FAILURE, observation_completeness=mt.ObservationCompleteness.COMPLETE,
        repeat_error_after_lesson=True, error_signatures=("sig-x", "sig-x", "sig-y"),
    )
    t_two = mt.TaskObservationRecord(
        "t-2", "r1", "claude", "linux", "bugfix", "p1", mt.CaptureTier.UNVERIFIED,
        observed_outcome=mt.OutcomeValue.SUCCESS, observation_completeness=mt.ObservationCompleteness.COMPLETE,
        repeat_error_after_lesson=False, error_signatures=("sig-x",),
    )
    t_unav = mt.TaskObservationRecord(
        "t-3", "r1", "claude", "linux", "bugfix", "p1", mt.CaptureTier.UNAVAILABLE,
        observed_outcome=mt.OutcomeValue.SUCCESS, observation_completeness=mt.ObservationCompleteness.COMPLETE,
        repeat_error_after_lesson=True, error_signatures=("sig-x",),
    )
    res = mt.compute_metrics_oracle(_minp((), tasks=(t_dup, t_two, t_unav)))
    by_sig = {row.error_signature: row for row in res.skill_loop.error_before_after}
    assert by_sig["sig-x"].before_tasks == 2 and by_sig["sig-x"].before_repeat_tasks == 1
    assert by_sig["sig-x"].before_repeat_rate == pytest.approx(0.5)
    assert by_sig["sig-y"].before_tasks == 1 and by_sig["sig-y"].before_repeat_tasks == 1

    ps = res.passive_slices[0]
    assert (ps.task_count, ps.known_outcome_count, ps.unknown_outcome_count,
            ps.success_count, ps.failure_count, ps.unavailable_count) == (3, 2, 1, 1, 1, 1)
    assert next(d.numerator for d in mt.METRIC_DICTIONARY if d.metric_id == "task_observed_outcomes") == (
        "complete known outcomes (capture_tier != unavailable)"
    )
