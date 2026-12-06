"""Tests for SP5 Stream A offline eval corpus, blind labels, pinning, replay, and synthetic verification."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import pytest

from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.selection.offline_eval import (
    OfflineEvalCorpus,
    ProposedComparisonThresholds,
    compute_corpus_pin,
    run_offline_replay,
    verify_corpus_pin,
    verify_evaluator_against_synthetic,
)
from superbrain.ports.selection_eval import (
    EVAL_CORPUS_SCHEMA_VERSION,
    EVALUATOR_VERSION,
    SYNTHETIC_EVAL_SCHEMA_VERSION,
    DisagreementResolution,
    EvalTaskPrompt,
    EvalTaskStratum,
    RankedCandidate,
    ReplayBudgetConfig,
    SelectorRanking,
    ThresholdApprovalStatus,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "docs" / "notes" / "sp5-fixtures"


def _load_json(name: str) -> dict[str, JsonValue]:
    raw = json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    return cast(dict[str, JsonValue], raw)


class _ScriptedReplaySelector:
    def __init__(self, selector_id: str, rankings: Mapping[str, tuple[RankedCandidate, ...]]) -> None:
        self.selector_id = selector_id
        self._rankings = rankings
        self.seen_prompts: list[EvalTaskPrompt] = []
        self.seen_budgets: list[ReplayBudgetConfig] = []

    def rank(self, prompt: EvalTaskPrompt, budget: ReplayBudgetConfig) -> SelectorRanking:
        self.seen_prompts.append(prompt)
        self.seen_budgets.append(budget)
        return SelectorRanking(prompt.task_id, self._rankings.get(prompt.task_id, ()), latency_ms=2.5)


def test_eval_corpus_v1_schema_provenance_and_strata() -> None:
    raw = _load_json("eval_corpus_v1.json")
    corpus = OfflineEvalCorpus.from_dict(raw)

    assert corpus.schema_version == EVAL_CORPUS_SCHEMA_VERSION
    assert corpus.evaluator_self_test_version == EVALUATOR_VERSION
    assert corpus.data_source
    assert "target_evaluator_version" in corpus.inclusion_criteria
    assert corpus.inclusion_criteria["target_evaluator_version"] == EVALUATOR_VERSION

    strata = {t.stratum for t in corpus.tasks}
    assert EvalTaskStratum.NEVER_SERVED_BY_LEGACY in strata
    assert EvalTaskStratum.NO_MATCH in strata
    assert EvalTaskStratum.MULTI_CANDIDATE_SAME_TOPIC in strata
    assert EvalTaskStratum.STANDARD_SERVED in strata

    labels = corpus.labels_by_task()
    cands = corpus.candidates_by_id()
    for task in corpus.tasks:
        lbl = labels[task.task_id]
        if task.stratum is EvalTaskStratum.NEVER_SERVED_BY_LEGACY:
            pos = {cid for cid, g in lbl.relevant_grades.items() if g > 0}
            assert pos - set(task.legacy_served_ids)
        if task.stratum is EvalTaskStratum.MULTI_CANDIDATE_SAME_TOPIC:
            topics = [cands[cid].topic for cid in task.candidate_ids]
            assert len(set(topics)) < len(topics)


def test_eval_corpus_rejects_missing_stratum_or_bad_header() -> None:
    raw = _load_json("eval_corpus_v1.json")
    raw["pinned_snapshot"] = None
    no_never = copy.deepcopy(raw)
    tasks = [t for t in cast(list[dict[str, JsonValue]], no_never["tasks"]) if t["stratum"] != "never_served_by_legacy"]
    keep_ids = {t["task_id"] for t in tasks}
    no_never["tasks"] = cast(JsonValue, tasks)
    no_never["labels"] = cast(JsonValue, [
        lb for lb in cast(list[dict[str, JsonValue]], no_never["labels"]) if lb["task_id"] in keep_ids
    ])
    with pytest.raises(BrainError) as exc_info:
        OfflineEvalCorpus.from_dict(no_never)
    assert exc_info.value.code is ErrorCode.INVALID_INPUT

    bad_ver = copy.deepcopy(raw)
    bad_ver["schema_version"] = "wrong-version"
    with pytest.raises(BrainError) as exc_ver:
        OfflineEvalCorpus.from_dict(bad_ver)
    assert exc_ver.value.code is ErrorCode.INVALID_INPUT


def test_blind_labels_and_disagreement_provenance() -> None:
    raw = _load_json("eval_corpus_v1.json")
    corpus = OfflineEvalCorpus.from_dict(raw)

    resolutions = {lb.disagreement_resolution for lb in corpus.labels}
    assert DisagreementResolution.AGREED in resolutions
    assert DisagreementResolution.RESOLVED_BY_ADJUDICATION in resolutions
    assert DisagreementResolution.UNRESOLVED_DISAGREEMENT in resolutions

    for lb in corpus.labels:
        assert lb.blind_to_serving_history is True
        assert lb.blind_to_selector_outputs is True
        assert lb.rationale.strip()
        assert len(lb.annotator_judgments) >= 2
        if lb.disagreement_resolution is not DisagreementResolution.AGREED:
            assert lb.adjudication_note is not None and lb.adjudication_note.strip()

    prompt_dict = corpus.tasks[0].to_prompt(corpus.candidates_by_id()).to_dict()
    assert "legacy_served_ids" not in prompt_dict
    assert "stratum" not in prompt_dict


@pytest.mark.parametrize("bad_field,bad_val", [
    ("blind_to_serving_history", False),
    ("blind_to_selector_outputs", False),
])
def test_non_blind_label_rejected(bad_field: str, bad_val: bool) -> None:
    raw = _load_json("eval_corpus_v1.json")
    raw["pinned_snapshot"] = None
    labels = cast(list[dict[str, JsonValue]], raw["labels"])
    labels[0][bad_field] = bad_val
    with pytest.raises(BrainError) as exc_info:
        OfflineEvalCorpus.from_dict(raw)
    assert exc_info.value.code is ErrorCode.INVALID_INPUT


@pytest.mark.parametrize("forbidden_key", [
    "legacy_served_ids", "selector_outputs", "selector_scores", "exposure_history",
])
def test_forbidden_history_key_in_label_rejected(forbidden_key: str) -> None:
    raw = _load_json("eval_corpus_v1.json")
    raw["pinned_snapshot"] = None
    labels = cast(list[dict[str, JsonValue]], raw["labels"])
    labels[0][forbidden_key] = ["cand-sqlite-wal-ckpt"]
    with pytest.raises(BrainError) as exc_info:
        OfflineEvalCorpus.from_dict(raw)
    assert exc_info.value.code is ErrorCode.INVALID_INPUT


def test_label_rejects_missing_adjudication_note_and_bool_grade() -> None:
    raw = _load_json("eval_corpus_v1.json")
    raw["pinned_snapshot"] = None
    labels = cast(list[dict[str, JsonValue]], raw["labels"])
    adj_idx = next(i for i, lb in enumerate(labels) if lb["disagreement_resolution"] == "resolved_by_adjudication")

    no_note = copy.deepcopy(raw)
    cast(list[dict[str, JsonValue]], no_note["labels"])[adj_idx]["adjudication_note"] = None
    with pytest.raises(BrainError):
        OfflineEvalCorpus.from_dict(no_note)

    bad_grade = copy.deepcopy(raw)
    grades = cast(dict[str, JsonValue], cast(list[dict[str, JsonValue]], bad_grade["labels"])[0]["relevant_grades"])
    first_key = next(iter(grades))
    grades[first_key] = True
    with pytest.raises(BrainError):
        OfflineEvalCorpus.from_dict(bad_grade)


def test_sha256_snapshot_pin_tamper_detection_and_unpinned_rejection() -> None:
    raw = _load_json("eval_corpus_v1.json")
    corpus = OfflineEvalCorpus.from_dict(raw)
    assert corpus.pinned_snapshot is not None
    assert verify_corpus_pin(corpus, corpus.pinned_snapshot) == corpus.pinned_snapshot
    assert compute_corpus_pin(corpus) == corpus.pinned_snapshot

    for section, key in (("tasks", "task_description"), ("candidates", "l0_summary"), ("labels", "rationale")):
        tampered = copy.deepcopy(raw)
        entry = cast(list[dict[str, JsonValue]], tampered[section])[0]
        entry[key] = f"{entry[key]}!"
        with pytest.raises(BrainError) as exc_info:
            OfflineEvalCorpus.from_dict(tampered)
        assert exc_info.value.code is ErrorCode.INTEGRITY_FAILURE

    # Mutating provenance fields (data_source or inclusion_criteria) also fails snapshot pin verification.
    bad_src = copy.deepcopy(raw)
    bad_src["data_source"] = f"{bad_src['data_source']} (tampered)"
    with pytest.raises(BrainError) as exc_src:
        OfflineEvalCorpus.from_dict(bad_src)
    assert exc_src.value.code is ErrorCode.INTEGRITY_FAILURE

    bad_inc = copy.deepcopy(raw)
    cast(dict[str, JsonValue], bad_inc["inclusion_criteria"])["blinding_policy"] = "relaxed"
    with pytest.raises(BrainError) as exc_inc:
        OfflineEvalCorpus.from_dict(bad_inc)
    assert exc_inc.value.code is ErrorCode.INTEGRITY_FAILURE

    unpinned_raw = copy.deepcopy(raw)
    unpinned_raw["pinned_snapshot"] = None
    unpinned = OfflineEvalCorpus.from_dict(unpinned_raw)
    sel = _ScriptedReplaySelector("s", {t.task_id: () for t in unpinned.tasks})
    with pytest.raises(BrainError) as exc_unpinned:
        run_offline_replay(unpinned, baseline_selector=sel, candidate_selector=sel)
    assert exc_unpinned.value.code is ErrorCode.INVALID_INPUT


def _corpus_replay_selectors(corpus: OfflineEvalCorpus) -> tuple[_ScriptedReplaySelector, _ScriptedReplaySelector]:
    cands, labels = corpus.candidates_by_id(), corpus.labels_by_task()
    base_map: dict[str, tuple[RankedCandidate, ...]] = {}
    cand_map: dict[str, tuple[RankedCandidate, ...]] = {}
    for t in corpus.tasks:
        lb = labels[t.task_id]
        if lb.no_suitable_skill:
            base_map[t.task_id] = (RankedCandidate(t.candidate_ids[0], 0.55),)
            cand_map[t.task_id] = ()
        elif t.stratum is EvalTaskStratum.NEVER_SERVED_BY_LEGACY:
            legacy_first = tuple(RankedCandidate(cid, 0.80) for cid in t.legacy_served_ids)
            base_map[t.task_id] = legacy_first
            rel = sorted(t.candidate_ids, key=lambda cid: (-lb.relevant_grades.get(cid, 0), cid))
            cand_map[t.task_id] = tuple(RankedCandidate(cid, 0.90) for cid in rel[:3])
        else:
            worst = sorted(t.candidate_ids, key=lambda cid: (lb.relevant_grades.get(cid, 0), cid))
            best = sorted(t.candidate_ids, key=lambda cid: (-lb.relevant_grades.get(cid, 0), cid))
            base_map[t.task_id] = tuple(RankedCandidate(cid, 0.60) for cid in worst[:2])
            cand_map[t.task_id] = tuple(RankedCandidate(cid, 0.90) for cid in best)
        _ = cands
    return _ScriptedReplaySelector("legacy-baseline", base_map), _ScriptedReplaySelector("proposed-candidate", cand_map)


def test_replay_enforces_identical_cap_budget_and_proposed_gate() -> None:
    corpus = OfflineEvalCorpus.from_dict(_load_json("eval_corpus_v1.json"))
    baseline, candidate = _corpus_replay_selectors(corpus)
    budget = ReplayBudgetConfig(candidate_count_cap=2, context_token_budget=135)

    report = run_offline_replay(corpus, baseline_selector=baseline, candidate_selector=candidate, budget=budget)

    assert baseline.seen_prompts == candidate.seen_prompts
    assert baseline.seen_budgets == candidate.seen_budgets == [budget] * len(corpus.tasks)
    assert report.candidate.within_budget_rate == pytest.approx(1.0)
    assert report.baseline.within_budget_rate == pytest.approx(1.0)
    assert report.candidate.ndcg_at_cap > report.baseline.ndcg_at_cap
    assert report.candidate.never_served_recall > report.baseline.never_served_recall
    assert report.candidate.no_match_false_positive_rate < report.baseline.no_match_false_positive_rate

    # Never splits items past budget or cap.
    assert any(e.truncated_by_budget or e.truncated_by_cap for e in report.per_task_candidate)
    assert all(e.tokens_used <= 135 and len(e.delivered_ids) <= 2 for e in report.per_task_candidate)

    # Governance gate stays non-authorizing until explicit owner approval & min sample size >= 30.
    assert report.thresholds.approval_status is ThresholdApprovalStatus.PROPOSED_PENDING_OWNER
    assert report.gate.metrics_better_than_baseline is True
    assert report.gate.sample_size_sufficient is False
    assert report.gate.rollout_authorized is False

    # Canonical JSON round-trip check.
    encoded = canonical_json(report.to_dict())
    assert b"PROPOSED / pending owner approval" in encoded


def test_replay_rejects_duplicate_unknown_candidates_and_requires_owner_approval() -> None:
    corpus = OfflineEvalCorpus.from_dict(_load_json("eval_corpus_v1.json"))
    baseline, candidate = _corpus_replay_selectors(corpus)

    dup_map = {
        t.task_id: (RankedCandidate(t.candidate_ids[0], 0.9), RankedCandidate(t.candidate_ids[0], 0.8))
        for t in corpus.tasks
    }
    with pytest.raises(BrainError) as exc_dup:
        run_offline_replay(
            corpus, baseline_selector=_ScriptedReplaySelector("dup", dup_map), candidate_selector=candidate,
        )
    assert exc_dup.value.code is ErrorCode.INVALID_INPUT

    unk_map = {t.task_id: (RankedCandidate("nonexistent-candidate-id", 0.9),) for t in corpus.tasks}
    with pytest.raises(BrainError) as exc_unk:
        run_offline_replay(
            corpus, baseline_selector=_ScriptedReplaySelector("unk", unk_map), candidate_selector=candidate,
        )
    assert exc_unk.value.code is ErrorCode.INVALID_INPUT

    # Even if min_sample_size is satisfied, PROPOSED_PENDING_OWNER still keeps rollout_authorized=False.
    proposed_thresh = ProposedComparisonThresholds(
        approval_status=ThresholdApprovalStatus.PROPOSED_PENDING_OWNER, min_sample_size=len(corpus.tasks),
    )
    rep_proposed = run_offline_replay(
        corpus, baseline_selector=baseline, candidate_selector=candidate, thresholds=proposed_thresh,
    )
    assert rep_proposed.gate.metrics_better_than_baseline is True
    assert rep_proposed.gate.sample_size_sufficient is True
    assert rep_proposed.gate.rollout_authorized is False

    approved_thresh = ProposedComparisonThresholds(
        approval_status=ThresholdApprovalStatus.APPROVED, min_sample_size=len(corpus.tasks),
    )
    rep_approved = run_offline_replay(
        corpus, baseline_selector=baseline, candidate_selector=candidate, thresholds=approved_thresh,
    )
    assert rep_approved.gate.rollout_authorized is True


def test_synthetic_evaluator_self_verification_and_mutation_detection() -> None:
    raw = _load_json("eval_synthetic_rankings_v1.json")
    assert raw["schema_version"] == SYNTHETIC_EVAL_SCHEMA_VERSION
    assert raw["target_evaluator_version"] == EVALUATOR_VERSION

    res = verify_evaluator_against_synthetic(raw)
    assert res.passed is True
    assert res.mismatches == ()
    assert res.report.baseline.budget_truncated_count == 1
    assert res.report.candidate.cap_truncated_count == 1
    assert res.report.gate.rollout_authorized is False

    # Mutate an expected metric -> evaluator self-check catches mismatch cleanly.
    bad_metric = copy.deepcopy(raw)
    exp_metrics = cast(dict[str, JsonValue], bad_metric["expected_metrics"])
    cast(dict[str, JsonValue], exp_metrics["candidate"])["ndcg_at_cap"] = 0.75
    bad_res = verify_evaluator_against_synthetic(bad_metric)
    assert bad_res.passed is False
    assert any("candidate.ndcg_at_cap" in msg for msg in bad_res.mismatches)

    bad_header = copy.deepcopy(raw)
    bad_header["target_evaluator_version"] = "offline-eval-v99"
    with pytest.raises(BrainError):
        verify_evaluator_against_synthetic(bad_header)


def test_replay_validates_tail_candidates_beyond_cap_and_budget() -> None:
    corpus = OfflineEvalCorpus.from_dict(_load_json("eval_corpus_v1.json"))
    cands = corpus.candidates_by_id()
    multi = next(t for t in corpus.tasks if len(t.candidate_ids) >= 2)
    c0, c1 = multi.candidate_ids[0], multi.candidate_ids[1]
    assert cands[c0].l0_tokens >= 1 and cands[c1].l0_tokens >= 1
    empty_sel = _ScriptedReplaySelector("empty", {t.task_id: () for t in corpus.tasks})

    for bad_tail in (RankedCandidate("tail-unknown-id", 0.5), RankedCandidate(c0, 0.5)):
        rankings = {t.task_id: (() if t.task_id != multi.task_id else (RankedCandidate(c0, 0.9), bad_tail))
                    for t in corpus.tasks}
        bad_sel = _ScriptedReplaySelector("bad-tail", rankings)
        for budget in (
            ReplayBudgetConfig(candidate_count_cap=1, context_token_budget=10_000),
            ReplayBudgetConfig(candidate_count_cap=5, context_token_budget=cands[c0].l0_tokens),
        ):
            with pytest.raises(BrainError) as exc_info:
                run_offline_replay(corpus, baseline_selector=bad_sel, candidate_selector=empty_sel, budget=budget)
            assert exc_info.value.code is ErrorCode.INVALID_INPUT


def test_synthetic_verifier_rejects_empty_missing_and_unexpected_sections() -> None:
    raw = _load_json("eval_synthetic_rankings_v1.json")

    empty_sec = copy.deepcopy(raw)
    cast(dict[str, JsonValue], empty_sec["expected_metrics"])["baseline"] = {}
    with pytest.raises(BrainError) as exc_empty:
        verify_evaluator_against_synthetic(empty_sec)
    assert exc_empty.value.code is ErrorCode.INVALID_INPUT

    missing_key = copy.deepcopy(raw)
    cast(dict[str, JsonValue], cast(dict[str, JsonValue], missing_key["expected_metrics"])["candidate"]).pop("mrr")
    with pytest.raises(BrainError) as exc_missing:
        verify_evaluator_against_synthetic(missing_key)
    assert exc_missing.value.code is ErrorCode.INVALID_INPUT

    extra_metric = copy.deepcopy(raw)
    cast(dict[str, JsonValue], cast(dict[str, JsonValue], extra_metric["expected_metrics"])["gate"])["extra"] = True
    with pytest.raises(BrainError) as exc_extra_m:
        verify_evaluator_against_synthetic(extra_metric)
    assert exc_extra_m.value.code is ErrorCode.INVALID_INPUT

    extra_budget = copy.deepcopy(raw)
    cast(dict[str, JsonValue], extra_budget["budget"])["extra"] = 1
    with pytest.raises(BrainError) as exc_extra_b:
        verify_evaluator_against_synthetic(extra_budget)
    assert exc_extra_b.value.code is ErrorCode.INVALID_INPUT


def test_r3_offline_replay_enforces_confidence_threshold_and_standard_served() -> None:
    corpus_dict = _load_json("eval_corpus_v1.json")

    # 1. Missing standard_served stratum fails closed.
    no_std = copy.deepcopy(corpus_dict)
    no_std["pinned_snapshot"] = None
    orig_tasks = cast(list[dict[str, JsonValue]], corpus_dict["tasks"])
    std_ids = {t_row["task_id"] for t_row in orig_tasks if t_row["stratum"] == "standard_served"}
    no_std["tasks"] = [
        t_row for t_row in cast(list[dict[str, JsonValue]], no_std["tasks"]) if t_row["stratum"] != "standard_served"
    ]
    no_std["labels"] = [
        lbl for lbl in cast(list[dict[str, JsonValue]], no_std["labels"]) if lbl["task_id"] not in std_ids
    ]
    with pytest.raises(BrainError) as exc_missing_std:
        OfflineEvalCorpus.from_dict(no_std)
    assert exc_missing_std.value.code is ErrorCode.INVALID_INPUT

    # 2. Mislabeled standard_served whose legacy_served_ids contains zero relevant candidates fails closed.
    bad_std = copy.deepcopy(corpus_dict)
    bad_std["pinned_snapshot"] = None
    for t_row in cast(list[dict[str, JsonValue]], bad_std["tasks"]):
        if t_row["stratum"] == "standard_served":
            t_row["legacy_served_ids"] = []
            break
    with pytest.raises(BrainError) as exc_bad_std:
        OfflineEvalCorpus.from_dict(bad_std)
    assert exc_bad_std.value.code is ErrorCode.INVALID_INPUT

    # 3. confidence_threshold filters scores below threshold (0.29) while admitting == (0.30) and > (0.31).
    corpus = OfflineEvalCorpus.from_dict(corpus_dict)
    empty_sel = _ScriptedReplaySelector("empty", {tk.task_id: () for tk in corpus.tasks})
    labels = corpus.labels_by_task()
    rank_map: dict[str, tuple[RankedCandidate, ...]] = {}
    nomatch_id = next(tk.task_id for tk in corpus.tasks if tk.stratum is EvalTaskStratum.NO_MATCH)
    std_task = next(tk for tk in corpus.tasks if tk.stratum is EvalTaskStratum.STANDARD_SERVED)
    rel_cids = [cid for cid, g in labels[std_task.task_id].relevant_grades.items() if g > 0]
    non_rel = [cid for cid in std_task.candidate_ids if cid not in rel_cids]
    target_rel = rel_cids[0]
    other_cid = non_rel[0] if non_rel else std_task.candidate_ids[-1]
    for tk in corpus.tasks:
        if tk.task_id == nomatch_id:
            rank_map[tk.task_id] = (RankedCandidate(tk.candidate_ids[0], 0.29),)
        elif tk.task_id == std_task.task_id:
            rank_map[tk.task_id] = (
                RankedCandidate(target_rel, 0.29),
                RankedCandidate(other_cid, 0.30),
            )
        else:
            rank_map[tk.task_id] = ()

    cand_sel = _ScriptedReplaySelector("threshold-cand", rank_map)
    rep = run_offline_replay(
        corpus,
        baseline_selector=empty_sel,
        candidate_selector=cand_sel,
        budget=ReplayBudgetConfig(candidate_count_cap=5, context_token_budget=4000, confidence_threshold=0.30),
    )
    by_task = {e.task_id: e for e in rep.per_task_candidate}
    assert by_task[nomatch_id].delivered_ids == ()
    assert by_task[nomatch_id].no_match_abstained is True
    assert by_task[std_task.task_id].delivered_ids == (other_cid,)
    assert by_task[std_task.task_id].recall == (0.0 if other_cid not in rel_cids else by_task[std_task.task_id].recall)

    # 3b. Tight cap=1 and exact token budget equal to the 0.30 relevant candidate proves filtering runs BEFORE packing:
    # if 0.29 were packed first, it would consume the sole slot/token budget and leave delivered_ids empty.
    tok_by_id = {c.candidate_id: c.l0_tokens for c in corpus.candidates}
    tight_ranks: dict[str, tuple[RankedCandidate, ...]] = {
        tk.task_id: (
            (RankedCandidate(other_cid, 0.29), RankedCandidate(target_rel, 0.30))
            if tk.task_id == std_task.task_id
            else ()
        )
        for tk in corpus.tasks
    }
    tight_rep = run_offline_replay(
        corpus,
        baseline_selector=empty_sel,
        candidate_selector=_ScriptedReplaySelector("tight-threshold", tight_ranks),
        budget=ReplayBudgetConfig(
            candidate_count_cap=1,
            context_token_budget=tok_by_id[target_rel],
            confidence_threshold=0.30,
        ),
    )
    tight_std = {e.task_id: e for e in tight_rep.per_task_candidate}[std_task.task_id]
    assert tight_std.delivered_ids == (target_rel,)
    assert tight_std.recall == pytest.approx(1.0 / len(rel_cids))
    assert tight_std.ndcg == pytest.approx(1.0)

    # 4. Synthetic verifier passes ALL metrics against updated expected_metrics under confidence_threshold=0.70.
    syn = _load_json("eval_synthetic_rankings_v1.json")
    syn_thr = copy.deepcopy(syn)
    cast(dict[str, JsonValue], syn_thr["budget"])["confidence_threshold"] = 0.70
    syn_exp = cast(dict[str, JsonValue], syn_thr["expected_metrics"])
    base_exp = cast(dict[str, JsonValue], syn_exp["baseline"])
    cand_exp = cast(dict[str, JsonValue], syn_exp["candidate"])
    gate_exp = cast(dict[str, JsonValue], syn_exp["gate"])
    # Under confidence_threshold=0.70: baseline's syn-c2 (0.6) in syn-t2-nomatch is dropped (tokens 122.5 -> 97.5),
    # and candidate's syn-c6 (0.4) in syn-t3-multi is dropped before cap=2 (cap_truncated_count 1 -> 0).
    base_exp["no_match_abstention_accuracy"] = 1.0
    base_exp["no_match_false_positive_rate"] = 0.0
    base_exp["mean_tokens_used"] = 97.5
    cand_exp["cap_truncated_count"] = 0
    gate_exp["no_match_fp_delta"] = 0.0
    syn_res = verify_evaluator_against_synthetic(syn_thr)
    assert syn_res.passed is True, syn_res.mismatches
    assert syn_res.mismatches == ()
    assert syn_res.report.baseline.no_match_false_positive_rate == 0.0


def test_r10_stateful_selector_canonical_task_order_matches_pin() -> None:
    """Codex F8 twin: identical pinned corpus with reordered tasks yields identical replay outcomes."""
    corpus_fwd = OfflineEvalCorpus.from_dict(_load_json("eval_corpus_v1.json"))
    rev_raw = _load_json("eval_corpus_v1.json")
    rev_tasks = list(cast(list[JsonValue], rev_raw["tasks"]))
    rev_tasks.reverse()
    rev_raw["tasks"] = rev_tasks
    corpus_rev = OfflineEvalCorpus.from_dict(rev_raw)
    assert compute_corpus_pin(corpus_fwd) == compute_corpus_pin(corpus_rev)

    class _StatefulCounterSelector:
        def __init__(self, selector_id: str) -> None:
            self.selector_id = selector_id
            self._call_idx = 0

        def rank(self, prompt: EvalTaskPrompt, budget: ReplayBudgetConfig) -> SelectorRanking:
            _ = budget
            self._call_idx += 1
            step = 0.05 * self._call_idx
            ranked = tuple(
                RankedCandidate(c.candidate_id, min(1.0, max(0.0, 0.95 - (0.1 * idx) - step)))
                for idx, c in enumerate(prompt.candidates)
            )
            return SelectorRanking(prompt.task_id, ranked, latency_ms=1.0 + float(self._call_idx))

    budget = ReplayBudgetConfig(candidate_count_cap=3, context_token_budget=2000, confidence_threshold=0.30)
    rep_fwd = run_offline_replay(
        corpus_fwd,
        baseline_selector=_StatefulCounterSelector("base-stateful"),
        candidate_selector=_StatefulCounterSelector("cand-stateful"),
        budget=budget,
    )
    rep_rev = run_offline_replay(
        corpus_rev,
        baseline_selector=_StatefulCounterSelector("base-stateful"),
        candidate_selector=_StatefulCounterSelector("cand-stateful"),
        budget=budget,
    )
    assert rep_fwd.per_task_candidate == rep_rev.per_task_candidate
    assert rep_fwd.per_task_baseline == rep_rev.per_task_baseline
    assert rep_fwd.candidate == rep_rev.candidate
    assert rep_fwd.baseline == rep_rev.baseline
