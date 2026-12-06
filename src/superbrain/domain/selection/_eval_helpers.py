"""Internal parsing and corpus-validation helpers for SP5 Stream A offline evaluation."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import TypeVar

from superbrain.core import kernel as _k
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports import selection_eval as _p
from superbrain.ports.selection_eval import DisagreementResolution, EvalCandidateView, EvalTaskStratum, JsonDictMixin

_T = TypeVar("_T")
_FORBIDDEN_LABEL_KEYS = frozenset({"legacy_served_ids", "selector_outputs", "selector_scores", "exposure_history"})


def invalid_offline_eval(message: str = "invalid offline eval data") -> BrainError:
    """Return canonical INVALID_INPUT BrainError for offline eval validation."""
    return BrainError(ErrorCode.INVALID_INPUT, message)


def req_fields(raw: object, spec: str | None, label: str) -> Mapping[str, JsonValue]:
    if not isinstance(raw, Mapping) or (spec is not None and set(raw) != set(spec.split())):
        raise invalid_offline_eval(f"{label} fields")
    return raw


def req_str(raw: Mapping[str, JsonValue], key: str) -> str:
    if not isinstance(val := raw.get(key), str):
        raise invalid_offline_eval(f"invalid str {key}")
    return val


def req_bool(raw: Mapping[str, JsonValue], key: str) -> bool:
    if type(val := raw.get(key)) is not bool:
        raise invalid_offline_eval(f"invalid bool {key}")
    return val


def req_str_list(raw: Mapping[str, JsonValue], key: str, *, allow_empty: bool = False) -> tuple[str, ...]:
    val = raw.get(key)
    if (
        not isinstance(val, list)
        or (not allow_empty and not val)
        or any(not isinstance(x, str) or not x.strip() for x in val)
    ):
        raise invalid_offline_eval(f"invalid string list {key}")
    return tuple(x for x in val if isinstance(x, str))


def clean_grades(raw: object) -> Mapping[str, int]:
    m, clean = req_fields(raw, None, "relevant_grades"), dict[str, int]()
    for cid in m:
        _k.require_opaque_id(cid, label="candidate_id")
    for cid, grade in sorted(m.items()):
        if not _k.is_strict_int(grade) or grade not in (0, 1, 2):
            raise invalid_offline_eval("relevance grade must be 0, 1, or 2")
        assert isinstance(grade, int)
        clean[cid] = grade
    return MappingProxyType(clean)


def parse_obj_list(raw: object, parser: Callable[[Mapping[str, JsonValue]], _T], label: str) -> tuple[_T, ...]:
    if not isinstance(raw, list) or any(not isinstance(e, Mapping) for e in raw):
        raise invalid_offline_eval(label)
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
            raise invalid_offline_eval("no_suitable_skill")
        _p.require_non_empty_text(self.note, label="note", max_len=2048)
        clean = clean_grades(self.relevant_grades)
        if self.no_suitable_skill and any(g > 0 for g in clean.values()):
            raise invalid_offline_eval("no_suitable_skill judgment cannot have positive grades")
        object.__setattr__(self, "relevant_grades", clean)

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> AnnotatorJudgment:
        r = req_fields(raw, "annotator_id no_suitable_skill relevant_grades note", "judgment")
        grades = clean_grades(r["relevant_grades"])
        return cls(req_str(r, "annotator_id"), req_bool(r, "no_suitable_skill"), grades, req_str(r, "note"))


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
            raise invalid_offline_eval("labels must be strictly blind")
        if (
            type(self.no_suitable_skill) is not bool
            or not isinstance(self.disagreement_resolution, DisagreementResolution)
            or not self.annotator_judgments
            or not all(isinstance(j, AnnotatorJudgment) for j in self.annotator_judgments)
        ):
            raise invalid_offline_eval("label flags or annotator_judgments")
        if self.disagreement_resolution is not DisagreementResolution.AGREED or self.adjudication_note is not None:
            _p.require_non_empty_text(self.adjudication_note, label="adjudication_note", max_len=4096)
        clean = clean_grades(self.relevant_grades)
        if self.no_suitable_skill == any(g > 0 for g in clean.values()):
            raise invalid_offline_eval("no_suitable_skill conflicts with relevant_grades")
        object.__setattr__(self, "relevant_grades", clean)

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> IndependentLabel:
        if any(k in _FORBIDDEN_LABEL_KEYS for k in raw):
            raise invalid_offline_eval("label contains forbidden non-blind keys")
        r = req_fields(
            raw,
            "task_id label_version annotator_id blind_to_serving_history blind_to_selector_outputs "
            "no_suitable_skill relevant_grades rationale disagreement_resolution annotator_judgments "
            "adjudication_note",
            "label",
        )
        adj = r["adjudication_note"]
        if adj is not None and not isinstance(adj, str):
            raise invalid_offline_eval("adjudication_note")
        return cls(
            req_str(r, "task_id"),
            req_str(r, "label_version"),
            req_str(r, "annotator_id"),
            req_bool(r, "blind_to_serving_history"),
            req_bool(r, "blind_to_selector_outputs"),
            req_bool(r, "no_suitable_skill"),
            clean_grades(r["relevant_grades"]),
            req_str(r, "rationale"),
            DisagreementResolution(req_str(r, "disagreement_resolution")),
            parse_obj_list(r["annotator_judgments"], AnnotatorJudgment.from_dict, "judgments"),
            adj,
        )


def candidate_from_dict(raw: Mapping[str, JsonValue]) -> EvalCandidateView:
    r = req_fields(raw, "candidate_id version kind topic title l0_summary l0_tokens scope tags", "candidate")
    kind, scope, tokens = req_str(r, "kind"), req_str(r, "scope"), r["l0_tokens"]
    if (
        kind not in ("skill", "lesson", "tool_guide", "persona")
        or scope not in ("project", "owner", "public")
        or not _k.is_strict_int(tokens)
    ):
        raise invalid_offline_eval("candidate kind/scope/tokens")
    assert isinstance(tokens, int)
    return EvalCandidateView(
        req_str(r, "candidate_id"),
        req_str(r, "version"),
        kind,  # type: ignore[arg-type]
        req_str(r, "topic"),
        req_str(r, "title"),
        req_str(r, "l0_summary"),
        tokens,
        scope,  # type: ignore[arg-type]
        req_str_list(r, "tags", allow_empty=True),
    )


def validate_stratum_constraints(
    stratum: EvalTaskStratum,
    candidate_ids: tuple[str, ...],
    legacy_served_ids: tuple[str, ...],
    lbl: IndependentLabel,
    cands: Mapping[str, EvalCandidateView],
) -> None:
    """Validate task-level stratum invariants including mandatory standard_served positivity."""
    if not (
        set(candidate_ids) <= set(cands)
        and set(legacy_served_ids) <= set(cands)
        and set(lbl.relevant_grades) <= set(candidate_ids)
    ):
        raise invalid_offline_eval("unknown candidate_id in task or label")
    if stratum is EvalTaskStratum.NEVER_SERVED_BY_LEGACY:
        pos = {cid for cid, g in lbl.relevant_grades.items() if g > 0}
        if lbl.no_suitable_skill or not (pos - set(legacy_served_ids)):
            raise invalid_offline_eval("never_served_by_legacy needs relevant unserved skill")
    elif stratum is EvalTaskStratum.NO_MATCH:
        if not lbl.no_suitable_skill:
            raise invalid_offline_eval("no_match task requires no_suitable_skill=True")
    elif stratum is EvalTaskStratum.MULTI_CANDIDATE_SAME_TOPIC:
        if len({cands[cid].topic for cid in candidate_ids}) == len(candidate_ids):
            raise invalid_offline_eval("multi_candidate_same_topic needs >= 2 candidates sharing topic")
    elif stratum is EvalTaskStratum.STANDARD_SERVED:
        pos = {cid for cid, g in lbl.relevant_grades.items() if g > 0}
        if lbl.no_suitable_skill or not (pos & set(legacy_served_ids)):
            raise invalid_offline_eval("standard_served needs relevant candidate in legacy_served_ids")


def require_all_strata(seen: Sequence[EvalTaskStratum] | set[EvalTaskStratum]) -> None:
    """Require every canonical §12.2 evaluation stratum including standard_served."""
    req = {
        EvalTaskStratum.NEVER_SERVED_BY_LEGACY,
        EvalTaskStratum.NO_MATCH,
        EvalTaskStratum.MULTI_CANDIDATE_SAME_TOPIC,
        EvalTaskStratum.STANDARD_SERVED,
    }
    if not req <= set(seen):
        raise invalid_offline_eval("corpus missing required strata")
