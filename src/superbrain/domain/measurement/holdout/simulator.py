"""Deterministic seeded holdout simulator comparing spec §12.2 Option (i) vs Option (ii)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import require_opaque_id
from superbrain.domain.measurement.holdout._validate import (
    compute_request_digest_for_fields,
    require_finite_float,
    require_probability,
)
from superbrain.domain.measurement.holdout._validate import (
    deterministic_unit_float as deterministic_unit_float,
)
from superbrain.domain.measurement.holdout.models import (
    CandidateAssignment,
    CandidateKind,
    DeliveryHoldoutRecord,
    DeliveryRequest,
    ExposureEvidence,
    FocalSelectionStrategy,
    HoldoutArm,
    HoldoutCandidate,
    HoldoutPolicyConfig,
    HoldoutPolicyMode,
    HoldoutTrialObservation,
    LessonExclusionReason,
    LessonLifecycleState,
    LessonRef,
    ObservationCompleteness,
    PrepareTaskMode,
    TaskOutcomeValue,
    dataclass_to_dict,
)


def compute_request_digest(
    *, mode: PrepareTaskMode, task_id: str, principal_id: str, repo_id: str, checkout_id: str,
    candidates: Sequence[HoldoutCandidate],
) -> str:
    """Compute canonical request digest for idempotency conflict detection."""
    if (type(mode) is not PrepareTaskMode or not isinstance(candidates, Sequence)
            or isinstance(candidates, (str, bytes, bytearray, memoryview))
            or not all(isinstance(c, HoldoutCandidate) for c in candidates)):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid request digest inputs")
    for ident, lbl in ((task_id, "task_id"), (principal_id, "principal_id"),
                       (repo_id, "repo_id"), (checkout_id, "checkout_id")):
        require_opaque_id(ident, label=lbl)
    return compute_request_digest_for_fields(
        mode_value=mode.value, task_id=task_id, principal_id=principal_id,
        repo_id=repo_id, checkout_id=checkout_id, candidate_dicts=[c.to_dict() for c in candidates])


def _make_assignment(
    candidate: HoldoutCandidate, *, arm: HoldoutArm, delivered: bool, selection_probability: float,
    assignment_probability: float, focal_selected: bool, policy_version: str, in_denominator: bool,
    carryover_detected: bool = False, exclusion_reason: LessonExclusionReason = LessonExclusionReason.NONE,
) -> CandidateAssignment:
    return CandidateAssignment(
        ref=candidate.ref, kind=candidate.kind, arm=arm, delivered=delivered,
        selection_probability=selection_probability, assignment_probability=assignment_probability,
        focal_selected=focal_selected, exclusion_reason=exclusion_reason, policy_version=policy_version,
        in_denominator=in_denominator, carryover_detected=carryover_detected, lifecycle_state=candidate.lifecycle_state)


def _non_eligible_assignment(
    candidate: HoldoutCandidate, *, policy_version: str, carryover_detected: bool = False
) -> CandidateAssignment | None:
    if candidate.lifecycle_state is not LessonLifecycleState.ACTIVE:
        return _make_assignment(
            candidate, arm=HoldoutArm.INELIGIBLE_INACTIVE, delivered=False, selection_probability=0.0,
            assignment_probability=0.0, focal_selected=False, policy_version=policy_version,
            in_denominator=False, carryover_detected=False,
        )
    if candidate.is_never_held_out:
        return _make_assignment(
            candidate, arm=HoldoutArm.EXCLUDED_ALWAYS_SHOW, delivered=True, selection_probability=0.0,
            assignment_probability=1.0, focal_selected=False, policy_version=policy_version,
            in_denominator=False, carryover_detected=carryover_detected, exclusion_reason=candidate.exclusion_reason,
        )
    if candidate.kind is CandidateKind.SKILL:
        return _make_assignment(
            candidate, arm=HoldoutArm.NOT_ELIGIBLE_SKILL, delivered=True, selection_probability=0.0,
            assignment_probability=1.0, focal_selected=False, policy_version=policy_version,
            in_denominator=False, carryover_detected=carryover_detected,
        )
    return None


class HoldoutSimulator:
    """Stateful deterministic assignment engine enforcing task consistency and retry idempotency."""

    def __init__(self, *, seed: int, policy: HoldoutPolicyConfig) -> None:
        if type(seed) is not int or not isinstance(policy, HoldoutPolicyConfig):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid simulator seed or HoldoutPolicyConfig")
        self.seed, self.policy = seed, policy
        self._idempotency: dict[tuple[str, str], tuple[str, DeliveryHoldoutRecord]] = {}
        self._emitted_delivery_ids: dict[str, str] = {}
        self._delivery_seq: int = 0
        self._task_focal: dict[str, tuple[LessonRef, HoldoutArm, float, FocalSelectionStrategy]] = {}
        self._task_lesson_arms: dict[tuple[str, LessonRef], HoldoutArm] = {}
        self._task_context: dict[str, tuple[str, str, str]] = {}
        self._task_prior_arms: dict[str, dict[LessonRef, HoldoutArm]] = {}
        self._task_inactive_refs: set[tuple[str, LessonRef]] = set()
        self._task_inconsistent_refs: set[tuple[str, LessonRef]] = set()
        self._checkout_delivery_counter: dict[tuple[str, str, str], int] = {}
        self._lesson_visit_counter: dict[tuple[tuple[str, str, str], LessonRef], int] = {}
        self._lesson_task_visit_seq: dict[tuple[tuple[str, str, str], str, LessonRef], int] = {}
        self._lesson_task_first_eval: dict[tuple[tuple[str, str, str], str, LessonRef], int] = {}
        self._lesson_shows_by_vseq: dict[tuple[tuple[str, str, str], LessonRef], dict[int, tuple[str, int]]] = {}

    def __setattr__(self, name: str, value: object) -> None:
        if name in ("seed", "policy") and name in self.__dict__:
            raise BrainError(ErrorCode.INVALID_INPUT, f"simulator {name} is immutable")
        object.__setattr__(self, name, value)

    def __delattr__(self, name: str) -> None:
        if name in ("seed", "policy"):
            raise BrainError(ErrorCode.INVALID_INPUT, f"simulator {name} is immutable")
        object.__delattr__(self, name)

    def _next_checkout_deliv(self, request: DeliveryRequest) -> tuple[tuple[str, str, str], int]:
        checkout_key = (request.principal_id, request.repo_id, request.checkout_id)
        deliv_seq = self._checkout_delivery_counter.get(checkout_key, 0) + 1
        self._checkout_delivery_counter[checkout_key] = deliv_seq
        return checkout_key, deliv_seq

    def _has_cooldown_carryover(
        self, checkout_key: tuple[str, str, str], task_id: str, cur_deliv: int, ref: LessonRef,
    ) -> bool:
        vkey = (checkout_key, task_id, ref)
        if (v_seq := self._lesson_task_visit_seq.get(vkey)) is None:
            v_seq = self._lesson_visit_counter.get((checkout_key, ref), 0) + 1
            self._lesson_visit_counter[(checkout_key, ref)] = v_seq
            self._lesson_task_visit_seq[vkey] = v_seq
        first_eval = self._lesson_task_first_eval.setdefault(vkey, cur_deliv)
        cooldown = self.policy.carryover_cooldown_tasks
        shows = self._lesson_shows_by_vseq.get((checkout_key, ref))
        if cooldown <= 0 or not shows:
            return False
        for prev_v in range(max(1, v_seq - cooldown), v_seq):
            if (hit := shows.get(prev_v)) is not None and hit[0] != task_id and hit[1] < first_eval:
                return True
        return False

    def _finalize_work_record(
        self, request: DeliveryRequest, checkout_key: tuple[str, str, str],
        assignments: Sequence[CandidateAssignment], *, focal_ref: LessonRef | None,
        reactivated: set[LessonRef] | None = None,
    ) -> DeliveryHoldoutRecord:
        self._delivery_seq += 1
        req_ctx = (request.principal_id, request.repo_id, request.checkout_id)
        self._task_context.setdefault(request.task_id, req_ctx)
        prior_arms = self._task_prior_arms.get(request.task_id)
        react = reactivated or set()
        if prior_arms is None:
            consistent = not any(a.ref in react for a in assignments)
            self._task_prior_arms[request.task_id] = {a.ref: a.arm for a in assignments}
        else:
            def _arm_ok(a: CandidateAssignment) -> bool:
                if (request.task_id, a.ref) in self._task_inconsistent_refs or a.ref in react:
                    return False
                prev = prior_arms.get(a.ref)
                if prev is None or prev is a.arm:
                    return True
                return (prev in (HoldoutArm.SHOW, HoldoutArm.HOLDOUT, HoldoutArm.EXCLUDED_ALWAYS_SHOW,
                                 HoldoutArm.NOT_ELIGIBLE_SKILL)
                        and a.arm is HoldoutArm.INELIGIBLE_INACTIVE and not a.delivered and not a.in_denominator)
            consistent = (self._task_context[request.task_id] == req_ctx) and all(_arm_ok(a) for a in assignments)
            for a in assignments:
                if not _arm_ok(a):
                    self._task_inconsistent_refs.add((request.task_id, a.ref))
                prior_arms[a.ref] = a.arm
        deliv_seq = self._checkout_delivery_counter[checkout_key]
        for a in assignments:
            if a.arm is HoldoutArm.INELIGIBLE_INACTIVE:
                self._task_inactive_refs.add((request.task_id, a.ref))
            if a.arm is HoldoutArm.SHOW and a.delivered:
                v_seq = self._lesson_task_visit_seq[(checkout_key, request.task_id, a.ref)]
                self._lesson_shows_by_vseq.setdefault((checkout_key, a.ref), {}).setdefault(
                    v_seq, (request.task_id, deliv_seq))
        assign_tuple = tuple(assignments)
        strat = (self._task_focal[request.task_id][3] if request.task_id in self._task_focal
                 else self.policy.focal_strategy)
        return DeliveryHoldoutRecord(
            request.delivery_id, request.task_id, self.seed, self.policy.policy_version, self.policy.mode,
            PrepareTaskMode.WORK, assign_tuple, request.request_digest, request.idempotency_key,
            any(a.in_denominator for a in assign_tuple), focal_lesson_ref=focal_ref,
            consistent_with_prior_task_delivery=consistent,
            carryover_detected=any(a.carryover_detected for a in assign_tuple), delivery_sequence=self._delivery_seq,
            focal_strategy=(strat if self.policy.mode is HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK else None))

    def assign_delivery(self, request: DeliveryRequest) -> DeliveryHoldoutRecord:
        """Assign holdout arms for one ``prepare_task`` request deterministically."""
        if not isinstance(request, DeliveryRequest):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid DeliveryRequest")
        actual_digest = compute_request_digest(
            mode=request.mode, task_id=request.task_id, principal_id=request.principal_id,
            repo_id=request.repo_id, checkout_id=request.checkout_id, candidates=request.candidates,
        )
        if request.request_digest != actual_digest:
            raise BrainError(ErrorCode.INVALID_INPUT, "request_digest mismatch")
        req_ctx = (request.principal_id, request.repo_id, request.checkout_id)
        prior_ctx = self._task_context.get(request.task_id)
        if prior_ctx is not None and prior_ctx != req_ctx:
            raise BrainError(ErrorCode.IDENTITY_MISMATCH, "task context mismatch")
        if request.mode is PrepareTaskMode.DISCOVER:
            if request.delivery_id in self._emitted_delivery_ids:
                raise BrainError(ErrorCode.IDEMPOTENCY_CONFLICT, "duplicate delivery_id")
            self._task_context.setdefault(request.task_id, req_ctx)
            self._delivery_seq += 1
            self._emitted_delivery_ids[request.delivery_id] = request.task_id
            return replace(self._discover_record(request), delivery_sequence=self._delivery_seq)
        assert request.idempotency_key is not None
        idem_key = (request.principal_id, request.idempotency_key)
        cached = self._idempotency.get(idem_key)
        if cached is not None:
            saved_digest, saved_record = cached
            if saved_digest != actual_digest:
                raise BrainError(ErrorCode.IDEMPOTENCY_CONFLICT, "idempotency conflict")
            return replace(saved_record, replayed_from_idempotency=True)
        if request.delivery_id in self._emitted_delivery_ids:
            raise BrainError(ErrorCode.IDEMPOTENCY_CONFLICT, "duplicate delivery_id")
        record = (self._assign_option_i(request) if self.policy.mode is HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK
                  else self._assign_option_ii(request))
        self._idempotency[idem_key] = (actual_digest, record)
        self._emitted_delivery_ids[request.delivery_id] = request.task_id
        return record

    def _discover_record(self, request: DeliveryRequest) -> DeliveryHoldoutRecord:
        assignments = tuple(
            _make_assignment(
                c, arm=HoldoutArm.OUT_OF_SCOPE_DISCOVER,
                delivered=(c.kind is CandidateKind.HANDOFF and c.lifecycle_state is LessonLifecycleState.ACTIVE),
                selection_probability=0.0, assignment_probability=0.0, focal_selected=False,
                policy_version=self.policy.policy_version, in_denominator=False, exclusion_reason=c.exclusion_reason,
            )
            for c in request.candidates
        )
        return DeliveryHoldoutRecord(
            delivery_id=request.delivery_id, task_id=request.task_id, seed=self.seed,
            policy_version=self.policy.policy_version, policy_mode=self.policy.mode,
            prepare_task_mode=PrepareTaskMode.DISCOVER, assignments=assignments,
            request_digest=request.request_digest, idempotency_key=None, in_denominator=False,
            focal_strategy=None,
        )

    def _assign_option_i(self, request: DeliveryRequest) -> DeliveryHoldoutRecord:
        checkout_key, deliv_seq = self._next_checkout_deliv(request)
        eligible = sorted(
            (c for c in request.candidates if c.is_holdout_eligible
             and (request.task_id, c.ref) not in self._task_inactive_refs),
            key=lambda c: (c.selector_rank, -c.selector_score, c.ref.sort_key()))
        prior, focal_ref, focal_arm = self._task_focal.get(request.task_id), None, None
        uniform = self.policy.focal_strategy is FocalSelectionStrategy.UNIFORM_ELIGIBLE
        if prior is not None:
            focal_ref, focal_arm, p_select, _ = prior
        elif eligible:
            p_select = (1.0 / float(len(eligible))) if uniform else 1.0
            chosen = eligible[min(int(deterministic_unit_float(
                self.seed, self.policy.policy_version, "option_i_focal_select", {"task_id": request.task_id}
            ) * len(eligible)), len(eligible) - 1)] if uniform else eligible[0]
            u_arm = deterministic_unit_float(self.seed, self.policy.policy_version, "option_i_arm",
                                           {"task_id": request.task_id, "lesson_ref": chosen.ref.to_dict()})
            focal_arm = HoldoutArm.HOLDOUT if u_arm < self.policy.holdout_probability else HoldoutArm.SHOW
            focal_ref = chosen.ref
            self._task_focal[request.task_id] = (focal_ref, focal_arm, p_select, self.policy.focal_strategy)
        else:
            p_select = 0.0
        assignments, reactivated, p_hold = [], set[LessonRef](), self.policy.holdout_probability
        for candidate in request.candidates:
            if (request.task_id, candidate.ref) in self._task_inactive_refs:
                if candidate.lifecycle_state is LessonLifecycleState.ACTIVE:
                    reactivated.add(candidate.ref)
                assignments.append(_make_assignment(
                    candidate, arm=HoldoutArm.INELIGIBLE_INACTIVE, delivered=False, selection_probability=0.0,
                    assignment_probability=0.0, focal_selected=False, policy_version=self.policy.policy_version,
                    in_denominator=False, carryover_detected=False))
                continue
            static_decision = _non_eligible_assignment(candidate, policy_version=self.policy.policy_version)
            if static_decision is not None:
                assignments.append(static_decision)
                continue
            carryover = self._has_cooldown_carryover(checkout_key, request.task_id, deliv_seq, candidate.ref)
            if focal_ref is not None and candidate.ref == focal_ref and focal_arm is not None:
                p_assign = p_hold if focal_arm is HoldoutArm.HOLDOUT else 1.0 - p_hold
                assignments.append(_make_assignment(
                    candidate, arm=focal_arm, delivered=(focal_arm is HoldoutArm.SHOW),
                    selection_probability=p_select, assignment_probability=p_assign, focal_selected=True,
                    policy_version=self.policy.policy_version, in_denominator=True, carryover_detected=carryover))
            else:
                assignments.append(_make_assignment(
                    candidate, arm=HoldoutArm.SHOW, delivered=True,
                    selection_probability=p_select if uniform else 0.0, assignment_probability=1.0,
                    focal_selected=False, policy_version=self.policy.policy_version, in_denominator=False,
                    carryover_detected=carryover))
        return self._finalize_work_record(
            request, checkout_key, assignments, focal_ref=focal_ref, reactivated=reactivated)

    def _assign_option_ii(self, request: DeliveryRequest) -> DeliveryHoldoutRecord:
        checkout_key, deliv_seq = self._next_checkout_deliv(request)
        assignments, reactivated, p_hold = [], set[LessonRef](), self.policy.holdout_probability
        for candidate in request.candidates:
            if (request.task_id, candidate.ref) in self._task_inactive_refs:
                if candidate.lifecycle_state is LessonLifecycleState.ACTIVE:
                    reactivated.add(candidate.ref)
                assignments.append(_make_assignment(
                    candidate, arm=HoldoutArm.INELIGIBLE_INACTIVE, delivered=False, selection_probability=0.0,
                    assignment_probability=0.0, focal_selected=False, policy_version=self.policy.policy_version,
                    in_denominator=False, carryover_detected=False))
                continue
            static_decision = _non_eligible_assignment(candidate, policy_version=self.policy.policy_version)
            if static_decision is not None:
                assignments.append(static_decision)
                continue
            carryover = self._has_cooldown_carryover(checkout_key, request.task_id, deliv_seq, candidate.ref)
            key = (request.task_id, candidate.ref)
            arm = self._task_lesson_arms.get(key)
            if arm is None:
                u_arm = deterministic_unit_float(self.seed, self.policy.policy_version, "option_ii_arm",
                                               {"task_id": request.task_id, "lesson_ref": candidate.ref.to_dict()})
                arm = HoldoutArm.HOLDOUT if u_arm < p_hold else HoldoutArm.SHOW
                self._task_lesson_arms[key] = arm
            p_assign = p_hold if arm is HoldoutArm.HOLDOUT else 1.0 - p_hold
            assignments.append(_make_assignment(
                candidate, arm=arm, delivered=(arm is HoldoutArm.SHOW), selection_probability=1.0,
                assignment_probability=p_assign, focal_selected=False,
                policy_version=self.policy.policy_version, in_denominator=True, carryover_detected=carryover))
        return self._finalize_work_record(request, checkout_key, assignments, focal_ref=None, reactivated=reactivated)


@dataclass(frozen=True)
class PolicyExecutionSummary:
    """Quantitative summary of executing one §12.2 policy across a shared request stream."""

    policy_mode: HoldoutPolicyMode
    total_requests: int
    work_deliveries: int
    discover_deliveries: int
    idempotent_replays: int
    randomized_assignments: int
    distinct_tasks_randomized: int
    distinct_lessons_randomized: int
    show_assignments: int
    holdout_assignments: int
    max_holdouts_per_task: int
    tasks_with_multiple_holdouts: int
    excluded_always_show_count: int
    skills_never_held_out_count: int
    multi_delivery_consistent: bool
    records: tuple[DeliveryHoldoutRecord, ...]

    def to_dict(self) -> dict[str, JsonValue]:
        return dataclass_to_dict(self, exclude=frozenset({"records"}))


@dataclass(frozen=True)
class OptionComparisonResult:
    """Side-by-side comparison of §12.2 Option (i) vs Option (ii) on shared fixtures."""

    seed: int
    holdout_probability: float
    option_i: PolicyExecutionSummary
    option_ii: PolicyExecutionSummary

    def to_dict(self) -> dict[str, JsonValue]:
        return dataclass_to_dict(self)


def run_policy_stream(
    *, seed: int, policy: HoldoutPolicyConfig, requests: Sequence[DeliveryRequest]
) -> PolicyExecutionSummary:
    """Execute ``requests`` sequentially on a fresh ``HoldoutSimulator`` and verify task consistency."""
    if not isinstance(requests, Sequence) or isinstance(requests, (str, bytes, bytearray, memoryview)):
        raise BrainError(ErrorCode.INVALID_INPUT, "requests must be a non-string Sequence")
    sim = HoldoutSimulator(seed=seed, policy=policy)
    records = tuple(sim.assign_delivery(req) for req in requests)
    task_lesson_arm: dict[tuple[str, LessonRef], HoldoutArm] = {}
    task_held_lessons: dict[str, set[LessonRef]] = {}
    distinct_tasks: set[str] = set()
    distinct_lessons: set[LessonRef] = set()
    consistent = True
    randomized_count = show_count = holdout_count = excluded_count = skill_count = 0

    for rec in records:
        if rec.prepare_task_mode is PrepareTaskMode.DISCOVER or rec.replayed_from_idempotency:
            continue
        if not rec.consistent_with_prior_task_delivery:
            consistent = False
        for item in rec.assignments:
            if item.arm is HoldoutArm.EXCLUDED_ALWAYS_SHOW:
                excluded_count += 1
            elif item.arm is HoldoutArm.NOT_ELIGIBLE_SKILL:
                skill_count += 1
            if not item.in_denominator:
                continue
            randomized_count += 1
            distinct_tasks.add(rec.task_id)
            distinct_lessons.add(item.ref)
            key = (rec.task_id, item.ref)
            prev_arm = task_lesson_arm.get(key)
            if prev_arm is not None and prev_arm is not item.arm:
                consistent = False
            task_lesson_arm[key] = item.arm
            if item.arm is HoldoutArm.SHOW:
                show_count += 1
            elif item.arm is HoldoutArm.HOLDOUT:
                holdout_count += 1
                task_held_lessons.setdefault(rec.task_id, set()).add(item.ref)

    holdouts_per_task = [len(refs) for refs in task_held_lessons.values()]
    return PolicyExecutionSummary(
        policy_mode=policy.mode, total_requests=len(requests),
        work_deliveries=sum(1 for r in records if r.prepare_task_mode is PrepareTaskMode.WORK),
        discover_deliveries=sum(1 for r in records if r.prepare_task_mode is PrepareTaskMode.DISCOVER),
        idempotent_replays=sum(1 for r in records if r.replayed_from_idempotency),
        randomized_assignments=randomized_count, distinct_tasks_randomized=len(distinct_tasks),
        distinct_lessons_randomized=len(distinct_lessons), show_assignments=show_count,
        holdout_assignments=holdout_count, max_holdouts_per_task=max(holdouts_per_task, default=0),
        tasks_with_multiple_holdouts=sum(1 for cnt in holdouts_per_task if cnt > 1),
        excluded_always_show_count=excluded_count, skills_never_held_out_count=skill_count,
        multi_delivery_consistent=consistent, records=records,
    )


def compare_option_i_vs_option_ii(
    *, seed: int, policy_version_prefix: str, holdout_probability: float, requests: Sequence[DeliveryRequest],
    focal_strategy: FocalSelectionStrategy = FocalSelectionStrategy.TOP_RANK_DETERMINISTIC,
) -> OptionComparisonResult:
    """Run §12.2 Option (i) and Option (ii) side-by-side on the exact same request sequence."""
    require_opaque_id(policy_version_prefix, label="policy_version_prefix")
    prob = require_probability(holdout_probability, label="holdout_probability")
    policy_i = HoldoutPolicyConfig(f"{policy_version_prefix}-opt1", HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
                                   prob, focal_strategy=focal_strategy)
    policy_ii = HoldoutPolicyConfig(f"{policy_version_prefix}-opt2", HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON,
                                    prob, focal_strategy=focal_strategy)
    return OptionComparisonResult(seed=seed, holdout_probability=prob,
                                  option_i=run_policy_stream(seed=seed, policy=policy_i, requests=requests),
                                  option_ii=run_policy_stream(seed=seed, policy=policy_ii, requests=requests))


def simulate_trial_observations(
    *, seed: int, policy: HoldoutPolicyConfig, lesson_ref: LessonRef, num_tasks: int,
    baseline_success_rate: float, true_effect: float, read_ack_rate: float = 0.70,
    served_only_rate: float = 0.20, missing_rate_show: float = 0.05,
    missing_rate_holdout: float = 0.05, carryover_rate: float = 0.0,
) -> tuple[HoldoutTrialObservation, ...]:
    """Generate deterministic synthetic trial observations for one focal lesson."""
    for val, lbl in ((baseline_success_rate, "baseline_success_rate"), (read_ack_rate, "read_ack_rate"),
                     (served_only_rate, "served_only_rate"), (missing_rate_show, "missing_rate_show"),
                     (missing_rate_holdout, "missing_rate_holdout"), (carryover_rate, "carryover_rate")):
        require_probability(val, label=lbl)
    require_finite_float(true_effect, label="true_effect")
    if (type(seed) is not int or type(num_tasks) is not int or num_tasks <= 0
            or read_ack_rate + served_only_rate > 1.0 + 1e-9):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid simulation parameters")
    show_success_prob = min(max(baseline_success_rate + true_effect, 0.0), 1.0)
    sim = HoldoutSimulator(seed=seed, policy=policy)
    candidate, observations = HoldoutCandidate(lesson_ref, CandidateKind.LESSON), []
    for idx in range(num_tasks):
        task_id, delivery_id, idem_key = f"task-{idx + 1:04d}", f"del-{idx + 1:04d}", f"sim-idem-{idx + 1:08d}"
        req_digest = compute_request_digest(
            mode=PrepareTaskMode.WORK, task_id=task_id, principal_id="prin-sim-1",
            repo_id="repo-sim-1", checkout_id="co-sim-1", candidates=(candidate,))
        rec = sim.assign_delivery(DeliveryRequest(
            delivery_id, task_id, "prin-sim-1", "repo-sim-1", "co-sim-1", idem_key,
            PrepareTaskMode.WORK, (candidate,), req_digest))
        item = rec.assignments[0]
        if item.arm is HoldoutArm.SHOW:
            u_exp = deterministic_unit_float(seed, policy.policy_version, "exposure", task_id)
            exposure = (ExposureEvidence.READ_ACK if u_exp < read_ack_rate
                        else (ExposureEvidence.SERVED_ONLY if u_exp < read_ack_rate + served_only_rate
                              else ExposureEvidence.UNKNOWN))
        else:
            exposure = ExposureEvidence.UNKNOWN
        miss_thresh = missing_rate_show if item.arm is HoldoutArm.SHOW else missing_rate_holdout
        if deterministic_unit_float(seed, policy.policy_version, "missing", task_id) < miss_thresh:
            completeness, outcome = ObservationCompleteness.MISSING, TaskOutcomeValue.UNKNOWN
        else:
            completeness = ObservationCompleteness.COMPLETE
            p_win = show_success_prob if item.arm is HoldoutArm.SHOW else baseline_success_rate
            outcome = (TaskOutcomeValue.SUCCESS
                       if deterministic_unit_float(seed, policy.policy_version, "outcome", task_id) < p_win
                       else TaskOutcomeValue.FAILURE)
        carryover = item.carryover_detected or (
            deterministic_unit_float(seed, policy.policy_version, "carryover", task_id) < carryover_rate)
        observations.append(HoldoutTrialObservation(
            task_id, delivery_id, seed, policy.policy_version, policy.mode, lesson_ref, item.arm, item.delivered,
            item.selection_probability, item.assignment_probability, exposure, completeness, outcome,
            within_outcome_window=True, carryover_detected=carryover, in_denominator=item.in_denominator,
            is_excluded=False, prepare_task_mode=PrepareTaskMode.WORK, candidate_kind=CandidateKind.LESSON,
            consistent_with_prior_task_delivery=rec.consistent_with_prior_task_delivery,
            delivery_sequence=rec.delivery_sequence, lifecycle_state=item.lifecycle_state,
            focal_strategy=rec.focal_strategy))
    return tuple(observations)
