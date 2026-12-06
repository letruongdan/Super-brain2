"""SP5 Stream A offline eval corpus, blind labels, snapshot pinning, and replay harness (§12.2)."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import TypeVar

from superbrain.core import kernel as _k
from superbrain.core.canonical import canonical_digest, canonical_json, digest_bytes, validate_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports import selection_eval as _p
from superbrain.ports.selection_eval import DisagreementResolution, EvalCandidateView, EvalTaskStratum, JsonDictMixin

_T = TypeVar("_T")
_FORBIDDEN_LABEL_KEYS = frozenset({"legacy_served_ids", "selector_outputs", "selector_scores", "exposure_history"})


def _invalid(message: str = "invalid offline eval data") -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, message)

def _req(raw: object, spec: str | None, label: str) -> Mapping[str, JsonValue]:
    if not isinstance(raw, Mapping) or (spec is not None and set(raw) != set(spec.split())):
        raise _invalid(f"{label} fields")
    return raw

def _s(raw: Mapping[str, JsonValue], key: str) -> str:
    if not isinstance(val := raw.get(key), str):
        raise _invalid(f"invalid str {key}")
    return val

def _b(raw: Mapping[str, JsonValue], key: str) -> bool:
    if type(val := raw.get(key)) is not bool:
        raise _invalid(f"invalid bool {key}")
    return val

def _sl(raw: Mapping[str, JsonValue], key: str, *, allow_empty: bool = False) -> tuple[str, ...]:
    val = raw.get(key)
    if (not isinstance(val, list) or (not allow_empty and not val)
            or any(not isinstance(x, str) or not x.strip() for x in val)):
        raise _invalid(f"invalid string list {key}")
    return tuple(x for x in val if isinstance(x, str))

def _clean_grades(raw: object) -> Mapping[str, int]:
    m, clean = _req(raw, None, "relevant_grades"), dict[str, int]()
    for cid in m:
        _k.require_opaque_id(cid, label="candidate_id")
    for cid, grade in sorted(m.items()):
        if not _k.is_strict_int(grade) or grade not in (0, 1, 2):
            raise _invalid("relevance grade must be 0, 1, or 2")
        assert isinstance(grade, int)
        clean[cid] = grade
    return MappingProxyType(clean)

def _parse_list(raw: object, parser: Callable[[Mapping[str, JsonValue]], _T], label: str) -> tuple[_T, ...]:
    if not isinstance(raw, list) or any(not isinstance(e, Mapping) for e in raw):
        raise _invalid(label)
    return tuple(parser(e) for e in raw if isinstance(e, Mapping))


@dataclass(frozen=True)
class AnnotatorJudgment(JsonDictMixin):
    """One independent annotator's blinded judgment for a task."""
    annotator_id: str
    no_suitable_skill: bool
    relevant_grades: Mapping[str, int]
    note: str

    def __post_init__(self) -> None:
        _k.require_opaque_id(self.annotator_id, label="annotator_id")
        if type(self.no_suitable_skill) is not bool:
            raise _invalid("no_suitable_skill")
        _p.require_non_empty_text(self.note, label="note", max_len=2048)
        clean = _clean_grades(self.relevant_grades)
        if self.no_suitable_skill and any(g > 0 for g in clean.values()):
            raise _invalid("no_suitable_skill judgment cannot have positive grades")
        object.__setattr__(self, "relevant_grades", clean)

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> AnnotatorJudgment:
        r = _req(raw, "annotator_id no_suitable_skill relevant_grades note", "judgment")
        grades = _clean_grades(r["relevant_grades"])
        return cls(_s(r, "annotator_id"), _b(r, "no_suitable_skill"), grades, _s(r, "note"))


@dataclass(frozen=True)
class IndependentLabel(JsonDictMixin):
    """Independent ground-truth label blind to serving history and selector outputs (§12.2)."""
    task_id: str
    label_version: str
    annotator_id: str
    blind_to_serving_history: bool
    blind_to_selector_outputs: bool
    no_suitable_skill: bool
    relevant_grades: Mapping[str, int]
    rationale: str
    disagreement_resolution: DisagreementResolution
    annotator_judgments: tuple[AnnotatorJudgment, ...]
    adjudication_note: str | None = None

    def __post_init__(self) -> None:
        _k.require_opaque_id(self.task_id, label="task_id")
        _k.require_opaque_id(self.annotator_id, label="annotator_id")
        _p.require_non_empty_text(self.label_version, label="label_version", max_len=128)
        _p.require_non_empty_text(self.rationale, label="rationale", max_len=4096)
        if self.blind_to_serving_history is not True or self.blind_to_selector_outputs is not True:
            raise _invalid("labels must be strictly blind")
        if (type(self.no_suitable_skill) is not bool
                or not isinstance(self.disagreement_resolution, DisagreementResolution)
                or not self.annotator_judgments
                or not all(isinstance(j, AnnotatorJudgment) for j in self.annotator_judgments)):
            raise _invalid("label flags or annotator_judgments")
        if self.disagreement_resolution is not DisagreementResolution.AGREED or self.adjudication_note is not None:
            _p.require_non_empty_text(self.adjudication_note, label="adjudication_note", max_len=4096)
        clean = _clean_grades(self.relevant_grades)
        if self.no_suitable_skill == any(g > 0 for g in clean.values()):
            raise _invalid("no_suitable_skill conflicts with relevant_grades")
        object.__setattr__(self, "relevant_grades", clean)

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> IndependentLabel:
        if any(k in _FORBIDDEN_LABEL_KEYS for k in raw):
            raise _invalid("label contains forbidden non-blind keys")
        r = _req(raw, "task_id label_version annotator_id blind_to_serving_history blind_to_selector_outputs "
                 "no_suitable_skill relevant_grades rationale disagreement_resolution annotator_judgments "
                 "adjudication_note", "label")
        adj = r["adjudication_note"]
        if adj is not None and not isinstance(adj, str):
            raise _invalid("adjudication_note")
        return cls(
            _s(r, "task_id"), _s(r, "label_version"), _s(r, "annotator_id"), _b(r, "blind_to_serving_history"),
            _b(r, "blind_to_selector_outputs"), _b(r, "no_suitable_skill"), _clean_grades(r["relevant_grades"]),
            _s(r, "rationale"), DisagreementResolution(_s(r, "disagreement_resolution")),
            _parse_list(r["annotator_judgments"], AnnotatorJudgment.from_dict, "judgments"), adj,
        )


@dataclass(frozen=True)
class EvalTaskRecord(JsonDictMixin):
    """Versioned offline evaluation task with stratification metadata."""
    task_id: str
    version: str
    stratum: EvalTaskStratum
    repo_id: str
    harness_id: str
    task_description: str
    candidate_ids: tuple[str, ...]
    legacy_served_ids: tuple[str, ...]
    data_source: str
    inclusion_criteria: str

    def __post_init__(self) -> None:
        for val, lbl in ((self.task_id, "task_id"), (self.repo_id, "repo_id"), (self.harness_id, "harness_id")):
            _k.require_opaque_id(val, label=lbl)
        if not isinstance(self.stratum, EvalTaskStratum):
            raise _invalid("stratum")
        for val, lbl, mx in (
            (self.version, "version", 128), (self.task_description, "task_description", 8192),
            (self.data_source, "data_source", 1024), (self.inclusion_criteria, "inclusion_criteria", 1024),
        ):
            _p.require_non_empty_text(val, label=lbl, max_len=mx)
        if not self.candidate_ids or len(set(self.candidate_ids)) != len(self.candidate_ids):
            raise _invalid("candidate_ids must be non-empty and unique")
        for cid in (*self.candidate_ids, *self.legacy_served_ids):
            _k.require_opaque_id(cid, label="candidate_id")

    def to_prompt(self, candidates_by_id: Mapping[str, EvalCandidateView]) -> _p.EvalTaskPrompt:
        """Build a blinded prompt omitting ``stratum``, ``legacy_served_ids``, and ground-truth labels."""
        cands = tuple(candidates_by_id[cid] for cid in self.candidate_ids)
        return _p.EvalTaskPrompt(
            self.task_id, self.version, self.repo_id, self.harness_id, self.task_description, cands
        )

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> EvalTaskRecord:
        spec = ("task_id version stratum repo_id harness_id task_description candidate_ids "
                "legacy_served_ids data_source inclusion_criteria")
        r = _req(raw, spec, "task")
        return cls(
            _s(r, "task_id"), _s(r, "version"), EvalTaskStratum(_s(r, "stratum")), _s(r, "repo_id"),
            _s(r, "harness_id"), _s(r, "task_description"), _sl(r, "candidate_ids"),
            _sl(r, "legacy_served_ids", allow_empty=True), _s(r, "data_source"), _s(r, "inclusion_criteria"),
        )

@dataclass(frozen=True)
class CorpusSnapshotPin(JsonDictMixin):
    """SHA-256 snapshot pin covering versions, tasks, candidates, and independent labels (§12.2)."""
    corpus_version: str
    task_list_version: str
    candidate_set_version: str
    label_set_version: str
    evaluator_self_test_version: str
    tasks_digest: str
    candidates_digest: str
    labels_digest: str
    snapshot_digest: str

    def __post_init__(self) -> None:
        for val in (self.corpus_version, self.task_list_version, self.candidate_set_version,
                    self.label_set_version, self.evaluator_self_test_version):
            _p.require_non_empty_text(val, label="version", max_len=256)
        for dig in (self.tasks_digest, self.candidates_digest, self.labels_digest, self.snapshot_digest):
            _k.require_sha256_digest(dig)

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> CorpusSnapshotPin:
        spec = ("corpus_version task_list_version candidate_set_version label_set_version "
                "evaluator_self_test_version tasks_digest candidates_digest labels_digest snapshot_digest")
        r = _req(raw, spec, "snapshot pin")
        return cls(**{k: _s(r, k) for k in spec.split()})

def _candidate_from_dict(raw: Mapping[str, JsonValue]) -> EvalCandidateView:
    r = _req(raw, "candidate_id version kind topic title l0_summary l0_tokens scope tags", "candidate")
    kind, scope, tokens = _s(r, "kind"), _s(r, "scope"), r["l0_tokens"]
    if (kind not in ("skill", "lesson", "tool_guide", "persona")
            or scope not in ("project", "owner", "public") or not _k.is_strict_int(tokens)):
        raise _invalid("candidate kind/scope/tokens")
    assert isinstance(tokens, int)
    return EvalCandidateView(
        _s(r, "candidate_id"), _s(r, "version"), kind, _s(r, "topic"), _s(r, "title"),  # type: ignore[arg-type]
        _s(r, "l0_summary"), tokens, scope, _sl(r, "tags", allow_empty=True),  # type: ignore[arg-type]
    )


def _validate_corpus_tasks(
    tasks: Sequence[EvalTaskRecord], cands: Mapping[str, EvalCandidateView], labels: Mapping[str, IndependentLabel],
) -> None:
    seen: set[EvalTaskStratum] = set()
    for t in tasks:
        seen.add(t.stratum)
        lbl = labels[t.task_id]
        if not (set(t.candidate_ids) <= set(cands) and set(t.legacy_served_ids) <= set(cands)
                and set(lbl.relevant_grades) <= set(t.candidate_ids)):
            raise _invalid("unknown candidate_id in task or label")
        if t.stratum is EvalTaskStratum.NEVER_SERVED_BY_LEGACY:
            pos = {cid for cid, g in lbl.relevant_grades.items() if g > 0}
            if lbl.no_suitable_skill or not (pos - set(t.legacy_served_ids)):
                raise _invalid("never_served_by_legacy needs relevant unserved skill")
        elif t.stratum is EvalTaskStratum.NO_MATCH and not lbl.no_suitable_skill:
            raise _invalid("no_match task requires no_suitable_skill=True")
        elif t.stratum is EvalTaskStratum.MULTI_CANDIDATE_SAME_TOPIC and (
            len({cands[cid].topic for cid in t.candidate_ids}) == len(t.candidate_ids)
        ):
            raise _invalid("multi_candidate_same_topic needs >= 2 candidates sharing topic")
    req = {EvalTaskStratum.NEVER_SERVED_BY_LEGACY, EvalTaskStratum.NO_MATCH, EvalTaskStratum.MULTI_CANDIDATE_SAME_TOPIC}
    if not req <= seen:
        raise _invalid("corpus missing required strata")


@dataclass(frozen=True)
class OfflineEvalCorpus(JsonDictMixin):
    """Complete versioned corpus of tasks, candidates, and blind labels."""
    schema_version: str
    corpus_version: str
    task_list_version: str
    candidate_set_version: str
    label_set_version: str
    evaluator_self_test_version: str
    data_source: str
    inclusion_criteria: Mapping[str, str]
    candidates: tuple[EvalCandidateView, ...]
    tasks: tuple[EvalTaskRecord, ...]
    labels: tuple[IndependentLabel, ...]
    pinned_snapshot: CorpusSnapshotPin | None = None

    def __post_init__(self) -> None:
        if self.schema_version != _p.EVAL_CORPUS_SCHEMA_VERSION:
            raise _invalid("unsupported corpus schema_version")
        for val in (self.corpus_version, self.task_list_version, self.candidate_set_version,
                    self.label_set_version, self.evaluator_self_test_version, self.data_source):
            _p.require_non_empty_text(val, label="corpus metadata", max_len=1024)
        clean_inc = {_p.require_non_empty_text(k, label="criterion_key", max_len=128):
                     _p.require_non_empty_text(v, label="criterion_val", max_len=1024)
                     for k, v in sorted(self.inclusion_criteria.items())}
        object.__setattr__(self, "inclusion_criteria", MappingProxyType(clean_inc))
        cands, tasks, labels = self.candidates_by_id(), {t.task_id: t for t in self.tasks}, self.labels_by_task()
        if (not cands or not tasks or not labels or len(cands) != len(self.candidates)
                or len(tasks) != len(self.tasks) or len(labels) != len(self.labels) or set(labels) != set(tasks)):
            raise _invalid("empty corpus, duplicate IDs, or task/label mismatch")
        _validate_corpus_tasks(self.tasks, cands, labels)
        if self.pinned_snapshot is not None:
            verify_corpus_pin(self, self.pinned_snapshot)

    def candidates_by_id(self) -> dict[str, EvalCandidateView]:
        return {c.candidate_id: c for c in self.candidates}

    def labels_by_task(self) -> dict[str, IndependentLabel]:
        return {lbl.task_id: lbl for lbl in self.labels}

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> OfflineEvalCorpus:
        spec = ("schema_version corpus_version task_list_version candidate_set_version label_set_version "
                "evaluator_self_test_version data_source inclusion_criteria candidates tasks labels pinned_snapshot")
        r = _req(raw, spec, "corpus")
        inc, pin_raw = _req(r["inclusion_criteria"], None, "inclusion_criteria"), r["pinned_snapshot"]
        criteria = {k: v for k, v in inc.items() if isinstance(k, str) and isinstance(v, str)}
        if len(criteria) != len(inc) or (pin_raw is not None and not isinstance(pin_raw, Mapping)):
            raise _invalid("corpus criteria or pin")
        pin = CorpusSnapshotPin.from_dict(pin_raw) if isinstance(pin_raw, Mapping) else None
        return cls(
            _s(r, "schema_version"), _s(r, "corpus_version"), _s(r, "task_list_version"),
            _s(r, "candidate_set_version"), _s(r, "label_set_version"), _s(r, "evaluator_self_test_version"),
            _s(r, "data_source"), criteria, _parse_list(r["candidates"], _candidate_from_dict, "candidates"),
            _parse_list(r["tasks"], EvalTaskRecord.from_dict, "tasks"),
            _parse_list(r["labels"], IndependentLabel.from_dict, "labels"), pin)

def _block_digest(rows: Sequence[dict[str, JsonValue]]) -> str:
    jb: JsonValue = list(rows)
    validate_json(jb, reject_floats=True)
    return digest_bytes(canonical_json(jb))

def compute_corpus_pin(corpus: OfflineEvalCorpus) -> CorpusSnapshotPin:
    """Compute canonical SHA-256 snapshot pin digests over tasks, candidates, and independent labels."""
    td = _block_digest([t.to_dict() for t in sorted(corpus.tasks, key=lambda x: x.task_id)])
    cd = _block_digest([c.to_dict() for c in sorted(corpus.candidates, key=lambda x: x.candidate_id)])
    ld = _block_digest([lb.to_dict() for lb in sorted(corpus.labels, key=lambda x: x.task_id)])
    vers = (corpus.corpus_version, corpus.task_list_version, corpus.candidate_set_version,
            corpus.label_set_version, corpus.evaluator_self_test_version)
    snap_d = canonical_digest("sp5-eval-snapshot-v1", {
        "corpus_version": vers[0], "task_list_version": vers[1], "candidate_set_version": vers[2],
        "label_set_version": vers[3], "evaluator_self_test_version": vers[4],
        "data_source": corpus.data_source, "inclusion_criteria": dict(corpus.inclusion_criteria),
        "tasks_digest": td, "candidates_digest": cd, "labels_digest": ld})
    return CorpusSnapshotPin(*vers, td, cd, ld, snap_d)

def verify_corpus_pin(corpus: OfflineEvalCorpus, expected_pin: CorpusSnapshotPin) -> CorpusSnapshotPin:
    """Verify ``corpus`` matches ``expected_pin`` across all component SHA-256 digests (fail closed)."""
    if not isinstance(expected_pin, CorpusSnapshotPin) or compute_corpus_pin(corpus) != expected_pin:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "corpus snapshot pin mismatch")
    return expected_pin


@dataclass(frozen=True)
class TaskDeliveryEvaluation(JsonDictMixin):
    """Per-task replay evaluation outcome after applying cap and context-token budget."""
    task_id: str
    stratum: EvalTaskStratum
    delivered_ids: tuple[str, ...]
    pre_cap_count: int
    tokens_used: int
    truncated_by_cap: bool
    truncated_by_budget: bool
    recall: float | None
    ndcg: float | None
    reciprocal_rank: float | None
    no_match_abstained: bool | None
    latency_ms: float


@dataclass(frozen=True)
class SelectorEvalMetrics(JsonDictMixin):
    """Aggregate offline evaluation metrics for one selector."""
    selector_id: str
    evaluator_version: str
    total_tasks: int
    matched_tasks_count: int
    no_match_tasks_count: int
    never_served_tasks_count: int
    multi_candidate_tasks_count: int
    disagreement_task_count: int
    recall_at_cap: float
    ndcg_at_cap: float
    mrr: float
    no_match_abstention_accuracy: float
    no_match_false_positive_rate: float
    never_served_recall: float
    multi_candidate_ndcg: float
    mean_tokens_used: float
    mean_latency_ms: float
    within_budget_rate: float
    budget_truncated_count: int
    cap_truncated_count: int


@dataclass(frozen=True)
class ProposedComparisonThresholds(JsonDictMixin):
    """Proposed §12.2 'better-than-local' thresholds; MUST remain non-authorizing until owner-approved."""
    approval_status: _p.ThresholdApprovalStatus = _p.ThresholdApprovalStatus.PROPOSED_PENDING_OWNER
    min_sample_size: int = 30
    min_ndcg_gain: float = 0.05
    min_recall_gain: float = 0.03
    min_never_served_recall_gain: float = 0.10
    max_no_match_fp_regression: float = 0.0

    def __post_init__(self) -> None:
        if not isinstance(self.approval_status, _p.ThresholdApprovalStatus):
            raise _invalid("approval_status")
        _k.require_positive_int(self.min_sample_size)
        for val in (self.min_ndcg_gain, self.min_recall_gain,
                    self.min_never_served_recall_gain, self.max_no_match_fp_regression):
            _p.require_finite_score(val, label="threshold")


@dataclass(frozen=True)
class ComparisonGateResult(JsonDictMixin):
    """Comparison decision showing deltas, sample sufficiency, and governance status."""
    approval_status: _p.ThresholdApprovalStatus
    ndcg_delta: float
    recall_delta: float
    mrr_delta: float
    never_served_recall_delta: float
    no_match_fp_delta: float
    metrics_better_than_baseline: bool
    sample_size_sufficient: bool
    rollout_authorized: bool


@dataclass(frozen=True)
class OfflineReplayReport(JsonDictMixin):
    """Structured canonical output of comparing two selectors on a pinned offline corpus."""
    evaluator_version: str
    snapshot_pin: CorpusSnapshotPin
    budget: _p.ReplayBudgetConfig
    thresholds: ProposedComparisonThresholds
    baseline: SelectorEvalMetrics
    candidate: SelectorEvalMetrics
    gate: ComparisonGateResult
    per_task_baseline: tuple[TaskDeliveryEvaluation, ...]
    per_task_candidate: tuple[TaskDeliveryEvaluation, ...]


def _score_task(
    task: EvalTaskRecord, label: IndependentLabel, ranking: _p.SelectorRanking,
    cands: Mapping[str, EvalCandidateView], budget: _p.ReplayBudgetConfig,
) -> TaskDeliveryEvaluation:
    if ranking.task_id != task.task_id:
        raise _invalid("selector ranking task_id mismatch")
    pool, seen = set(task.candidate_ids), set()
    for entry in ranking.ranked:
        if entry.candidate_id not in pool or entry.candidate_id in seen:
            raise _invalid(f"selector emitted unknown or duplicate candidate_id {entry.candidate_id}")
        seen.add(entry.candidate_id)
    tokens_used, trunc_cap, trunc_budget, kept = 0, False, False, list[str]()
    for entry in ranking.ranked:
        if len(kept) >= budget.candidate_count_cap:
            trunc_cap = True
            break
        cost = cands[entry.candidate_id].l0_tokens
        if tokens_used + cost > budget.context_token_budget:
            trunc_budget = True
            break
        kept.append(entry.candidate_id)
        tokens_used += cost
    delivered, abstained = tuple(kept), (len(kept) == 0) if label.no_suitable_skill else None
    recall = ndcg = rr = None
    if not label.no_suitable_skill:
        rel = {cid for cid, g in label.relevant_grades.items() if g > 0}
        recall = sum(1 for cid in delivered if cid in rel) / len(rel)
        rr_val, dcg = 0.0, 0.0
        for idx, cid in enumerate(delivered):
            if (g := label.relevant_grades.get(cid, 0)) > 0:
                rr_val, dcg = (rr_val or 1.0 / (idx + 1)), dcg + ((2**g) - 1) / math.log2(idx + 2)
        ideal = sorted((g for g in label.relevant_grades.values() if g > 0), reverse=True)[: budget.candidate_count_cap]
        idcg = sum(((2**g) - 1) / math.log2(idx + 2) for idx, g in enumerate(ideal))
        ndcg, rr = (dcg / idcg if idcg > 0.0 else 0.0), rr_val
    return TaskDeliveryEvaluation(
        task.task_id, task.stratum, delivered, len(ranking.ranked), tokens_used,
        trunc_cap, trunc_budget, recall, ndcg, rr, abstained, ranking.latency_ms,
    )


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0

def _fmean(evals: Sequence[TaskDeliveryEvaluation], getter: Callable[[TaskDeliveryEvaluation], float | None]) -> float:
    return _mean([val for e in evals if (val := getter(e)) is not None])

def _evaluate_selector(
    corpus: OfflineEvalCorpus, selector: _p.EvalSelectorPort, cands: Mapping[str, EvalCandidateView],
    labels: Mapping[str, IndependentLabel], cfg: _p.ReplayBudgetConfig,
) -> tuple[SelectorEvalMetrics, tuple[TaskDeliveryEvaluation, ...]]:
    evals = tuple(_score_task(t, labels[t.task_id], selector.rank(t.to_prompt(cands), cfg), cands, cfg)
                  for t in corpus.tasks)
    matched = [e for e in evals if e.recall is not None]
    no_match = [e for e in evals if e.no_match_abstained is not None]
    never = [e for e in matched if e.stratum is EvalTaskStratum.NEVER_SERVED_BY_LEGACY]
    multi = [e for e in matched if e.stratum is EvalTaskStratum.MULTI_CANDIDATE_SAME_TOPIC]
    abst_acc = _mean([1.0 if e.no_match_abstained else 0.0 for e in no_match])
    disagreed = sum(1 for lb in labels.values() if lb.disagreement_resolution is not DisagreementResolution.AGREED)
    within = sum(1 for e in evals if len(e.delivered_ids) <= cfg.candidate_count_cap
                 and e.tokens_used <= cfg.context_token_budget)
    return SelectorEvalMetrics(
        selector.selector_id, _p.EVALUATOR_VERSION, len(evals), len(matched), len(no_match), len(never), len(multi),
        disagreed, _fmean(matched, lambda e: e.recall), _fmean(matched, lambda e: e.ndcg),
        _fmean(matched, lambda e: e.reciprocal_rank), abst_acc, (1.0 - abst_acc if no_match else 0.0),
        _fmean(never, lambda e: e.recall), _fmean(multi, lambda e: e.ndcg),
        _mean([float(e.tokens_used) for e in evals]), _mean([e.latency_ms for e in evals]), within / len(evals),
        sum(1 for e in evals if e.truncated_by_budget), sum(1 for e in evals if e.truncated_by_cap),
    ), evals

def run_offline_replay(
    corpus: OfflineEvalCorpus, *, baseline_selector: _p.EvalSelectorPort, candidate_selector: _p.EvalSelectorPort,
    budget: _p.ReplayBudgetConfig | None = None, expected_pin: CorpusSnapshotPin | None = None,
    thresholds: ProposedComparisonThresholds | None = None,
) -> OfflineReplayReport:
    """Run two selectors under identical cap/budget over a pinned corpus snapshot (§12.2)."""
    pin = expected_pin if expected_pin is not None else corpus.pinned_snapshot
    if pin is None:
        raise _invalid("corpus snapshot must be pinned before comparison")
    verified_pin, cfg = verify_corpus_pin(corpus, pin), (budget if budget is not None else _p.ReplayBudgetConfig())
    thresh = thresholds if thresholds is not None else ProposedComparisonThresholds()
    cands, labels = corpus.candidates_by_id(), corpus.labels_by_task()
    bm, b_evals = _evaluate_selector(corpus, baseline_selector, cands, labels, cfg)
    cm, c_evals = _evaluate_selector(corpus, candidate_selector, cands, labels, cfg)
    ndcg_d, rec_d = cm.ndcg_at_cap - bm.ndcg_at_cap, cm.recall_at_cap - bm.recall_at_cap
    ns_d = cm.never_served_recall - bm.never_served_recall
    fp_d = cm.no_match_false_positive_rate - bm.no_match_false_positive_rate
    better = (ndcg_d >= thresh.min_ndcg_gain - 1e-12 and rec_d >= thresh.min_recall_gain - 1e-12
              and ns_d >= thresh.min_never_served_recall_gain - 1e-12
              and fp_d <= thresh.max_no_match_fp_regression + 1e-12)
    sample_ok, mrr_d = len(corpus.tasks) >= thresh.min_sample_size, cm.mrr - bm.mrr
    auth = better and sample_ok and thresh.approval_status is _p.ThresholdApprovalStatus.APPROVED
    gate = ComparisonGateResult(thresh.approval_status, ndcg_d, rec_d, mrr_d, ns_d, fp_d, better, sample_ok, auth)
    return OfflineReplayReport(_p.EVALUATOR_VERSION, verified_pin, cfg, thresh, bm, cm, gate, b_evals, c_evals)

def _rank_entry(raw: Mapping[str, JsonValue]) -> _p.RankedCandidate:
    return _p.RankedCandidate(_s(raw, "candidate_id"), _p.require_finite_score(raw.get("score")))

class _ScriptedSelector:
    def __init__(self, selector_id: str, raw: object) -> None:
        self.selector_id = selector_id
        self._r = {k: _parse_list(v, _rank_entry, "rank") for k, v in _req(raw, None, "rankings map").items()}

    def rank(self, prompt: _p.EvalTaskPrompt, budget: _p.ReplayBudgetConfig) -> _p.SelectorRanking:
        _ = budget
        if prompt.task_id not in self._r:
            raise _invalid(f"missing scripted ranking for {prompt.task_id}")
        return _p.SelectorRanking(prompt.task_id, self._r[prompt.task_id], latency_ms=0.0)

@dataclass(frozen=True)
class SyntheticVerificationReport(JsonDictMixin):
    """Result of self-verifying the offline evaluator against known synthetic rankings."""
    schema_version: str
    evaluator_version: str
    passed: bool
    mismatches: tuple[str, ...]
    report: OfflineReplayReport

_REQ_METRIC_KEYS = frozenset(
    "total_tasks matched_tasks_count no_match_tasks_count never_served_tasks_count "
    "multi_candidate_tasks_count disagreement_task_count recall_at_cap ndcg_at_cap mrr "
    "no_match_abstention_accuracy no_match_false_positive_rate never_served_recall "
    "multi_candidate_ndcg mean_tokens_used within_budget_rate budget_truncated_count cap_truncated_count".split()
)
_REQ_GATE_KEYS = frozenset(
    "approval_status ndcg_delta recall_delta mrr_delta never_served_recall_delta "
    "no_match_fp_delta metrics_better_than_baseline sample_size_sufficient rollout_authorized".split()
)

def verify_evaluator_against_synthetic(raw_fixture: Mapping[str, JsonValue]) -> SyntheticVerificationReport:
    """Self-verify the offline evaluator on ``eval_synthetic_rankings_v1.json`` (§12.2)."""
    f = _req(raw_fixture, None, "synthetic fixture")
    sv, tv = f.get("schema_version"), f.get("target_evaluator_version")
    if sv != _p.SYNTHETIC_EVAL_SCHEMA_VERSION or tv != _p.EVALUATOR_VERSION:
        raise _invalid("synthetic fixture header")
    corpus = OfflineEvalCorpus.from_dict(_req(f.get("corpus"), None, "corpus"))
    pin = corpus.pinned_snapshot if corpus.pinned_snapshot is not None else compute_corpus_pin(corpus)
    b_raw = _req(f.get("budget"), "candidate_count_cap context_token_budget", "budget")
    exp_raw = _req(f.get("expected_metrics"), "baseline candidate gate", "expected_metrics")
    cap, tok = b_raw["candidate_count_cap"], b_raw["context_token_budget"]
    if not _k.is_strict_int(cap) or not _k.is_strict_int(tok):
        raise _invalid("synthetic budget ints")
    assert isinstance(cap, int) and isinstance(tok, int)
    report = run_offline_replay(
        corpus, baseline_selector=_ScriptedSelector("synthetic-baseline", f.get("baseline_rankings")),
        candidate_selector=_ScriptedSelector("synthetic-candidate", f.get("candidate_rankings")),
        budget=_p.ReplayBudgetConfig(candidate_count_cap=cap, context_token_budget=tok), expected_pin=pin,
    )
    mismatches: list[str] = []
    checks = (("baseline", report.baseline.to_dict(), _REQ_METRIC_KEYS),
              ("candidate", report.candidate.to_dict(), _REQ_METRIC_KEYS),
              ("gate", report.gate.to_dict(), _REQ_GATE_KEYS))
    for sec, actual, req_keys in checks:
        sec_exp = _req(exp_raw[sec], None, f"expected_metrics.{sec}")
        if not (req_keys <= set(sec_exp)) or not (set(sec_exp) <= set(actual)):
            raise _invalid(f"expected_metrics.{sec} missing or unexpected keys")
        for key, exp_val in sec_exp.items():
            act_val = actual.get(key)
            if isinstance(exp_val, (int, float)) and not isinstance(exp_val, bool):
                if isinstance(act_val, (int, float)) and not isinstance(act_val, bool) and (
                    abs(float(act_val) - float(exp_val)) <= 1e-9
                ):
                    continue
                mismatches.append(f"{sec}.{key}: expected {exp_val!r}, got {act_val!r}")
            elif act_val != exp_val:
                mismatches.append(f"{sec}.{key}: expected {exp_val!r}, got {act_val!r}")
    return SyntheticVerificationReport(
        _p.SYNTHETIC_EVAL_SCHEMA_VERSION, _p.EVALUATOR_VERSION, (not mismatches), tuple(mismatches), report)


__all__ = [
    "AnnotatorJudgment", "ComparisonGateResult", "CorpusSnapshotPin", "EvalTaskRecord", "IndependentLabel",
    "OfflineEvalCorpus", "OfflineReplayReport", "ProposedComparisonThresholds", "SelectorEvalMetrics",
    "SyntheticVerificationReport", "TaskDeliveryEvaluation", "compute_corpus_pin", "run_offline_replay",
    "verify_corpus_pin", "verify_evaluator_against_synthetic",
]
