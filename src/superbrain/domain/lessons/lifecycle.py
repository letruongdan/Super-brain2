"""Lifecycle rules of standalone lessons (spec 8.2, 8.3, 8.5): pure functions, no storage, no clock, no provider.

Every way to ``active`` passes ``_activate``, which needs a pending lesson, valid evidence and a finished overlap check.
The caller supplies every lesson of the owner that is active or was withdrawn, and applies the result in the transaction
that read them.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType

from superbrain.domain.lessons.conditions import conditions_may_overlap, is_narrower
from superbrain.ports.lessons import (
    AgentReport,
    Lesson,
    LessonActor,
    LessonBasis,
    LessonChange,
    LessonConditions,
    LessonDecision,
    LessonEvidence,
    LessonKind,
    LessonRef,
    LessonState,
    LessonStep,
    OwnerApproval,
    RedGreenProof,
    RunOutcome,
    invalid_lesson,
)

_S = LessonState
_OWNER = frozenset({LessonActor.OWNER})
_SYSTEM = frozenset({LessonActor.SYSTEM})
_REVOKERS = frozenset({LessonActor.OWNER, LessonActor.POLICY})

TERMINAL_STATES: frozenset[LessonState] = frozenset({_S.SUPERSEDED, _S.REVOKED})

ALLOWED_TRANSITIONS: Mapping[tuple[LessonState | None, LessonState], frozenset[LessonActor]] = MappingProxyType(
    {
        (None, _S.CANDIDATE): frozenset({LessonActor.AGENT}),
        (_S.CANDIDATE, _S.VERIFIED): _SYSTEM | _OWNER,
        (_S.VERIFIED, _S.PENDING_CONFLICT_CHECK): _SYSTEM,
        (_S.PENDING_CONFLICT_CHECK, _S.PENDING_CONFLICT_CHECK): _OWNER,  # narrowed conditions, a new revision
        (_S.PENDING_CONFLICT_CHECK, _S.ACTIVE): _SYSTEM | _OWNER,
        (_S.PENDING_CONFLICT_CHECK, _S.CONFLICTED): _OWNER,
        (_S.CONFLICTED, _S.PENDING_CONFLICT_CHECK): _OWNER,
        (_S.ACTIVE, _S.SUSPENDED): _OWNER,
        (_S.ACTIVE, _S.SUPERSEDED): _OWNER,
        (_S.SUSPENDED, _S.PENDING_CONFLICT_CHECK): _OWNER,
        **{(state, _S.REVOKED): _REVOKERS for state in LessonState if state not in TERMINAL_STATES},
    }
)
"""The whole state machine; a pair that is not here does not exist."""

_WITHDRAWN = TERMINAL_STATES | {_S.SUSPENDED, _S.CONFLICTED}


@dataclass(frozen=True)
class VerifyResult:
    """``change`` is ``None`` while the lesson stays a candidate; ``reason`` then says what is missing."""

    change: LessonChange | None
    reason: str


@dataclass(frozen=True)
class ReviewResult:
    """``change`` is ``None`` while the lesson waits; ``waiting_on`` then names the lessons the owner must look at."""

    change: LessonChange | None
    waiting_on: tuple[LessonRef, ...]


def _step(
    lesson: Lesson, to_state: LessonState, actor: LessonActor, reason: str, evidence_ids: tuple[str, ...] = ()
) -> LessonStep:
    if actor not in ALLOWED_TRANSITIONS.get((lesson.state, to_state), frozenset()):
        raise invalid_lesson("lesson state does not allow this change")
    return LessonStep(lesson.ref, lesson.state, to_state, actor, reason, evidence_ids)


def _by_owner(lesson: Lesson, to_state: LessonState, approval: OwnerApproval) -> LessonStep:
    return _step(lesson, to_state, LessonActor.OWNER, f"owner_{approval.decision.value}", (approval.approval_id,))


def _require_decision(
    approval: OwnerApproval, decision: LessonDecision, subject: LessonRef, others: tuple[LessonRef, ...] | None = ()
) -> None:
    """The approval must be this decision about exactly these lessons; ``others=None`` leaves them to the caller."""
    if (
        not isinstance(approval, OwnerApproval)
        or approval.decision is not decision
        or approval.subject != subject
        or (others is not None and approval.others != others)
    ):
        raise invalid_lesson("approval does not match this decision and lesson revision")


def propose(
    *, lesson_id: str, revision_epoch: int, owner_id: str, kind: LessonKind, title: str, content: str,
    conditions: LessonConditions, report: AgentReport,
) -> LessonChange:
    """A new lesson written by an agent. It starts as a candidate with nothing but that agent's word."""
    if not isinstance(report, AgentReport):
        raise invalid_lesson()
    lesson = Lesson(
        lesson_id, revision_epoch, 1, owner_id, kind, title, content, conditions, _S.CANDIDATE, (report,)
    )
    step = LessonStep(lesson.ref, None, _S.CANDIDATE, LessonActor.AGENT, "agent_proposed", ())
    return LessonChange(lesson, (step,))


# --- evidence --------------------------------------------------------------------------------------------------------


def _evidence_key(evidence: LessonEvidence) -> tuple[str, ...]:
    """Two pieces of evidence with one key are the same observation, whatever lesson they arrived with."""
    if isinstance(evidence, RedGreenProof):
        return ("runs", evidence.red.event_id, evidence.green.event_id)
    if isinstance(evidence, OwnerApproval):
        return ("approval", evidence.approval_id)
    return ("report", evidence.task_id, evidence.session_id)


def _united(first: tuple[LessonEvidence, ...], second: tuple[LessonEvidence, ...]) -> tuple[LessonEvidence, ...]:
    known = {_evidence_key(item): item for item in first}
    for item in second:
        if known.setdefault(_evidence_key(item), item) != item:
            raise invalid_lesson("the same observation was recorded differently")
    return tuple(known.values())


def add_evidence(lesson: Lesson, evidence: LessonEvidence) -> Lesson:
    """Attach evidence about this lesson. It never moves the state; ``verify`` does."""
    if lesson.state in TERMINAL_STATES:
        raise invalid_lesson("lesson state does not allow this change")
    if isinstance(evidence, OwnerApproval):
        _require_decision(evidence, LessonDecision.CONFIRM, lesson.ref)
    elif isinstance(evidence, RedGreenProof):
        if evidence.claim_key != lesson.claim_key:
            raise invalid_lesson("proof is about another lesson")
    elif not isinstance(evidence, AgentReport):
        raise invalid_lesson()
    return replace(lesson, evidence=_united(lesson.evidence, (evidence,)))


def _proof_problem(lesson: Lesson, proof: RedGreenProof) -> str | None:
    """Why ``proof`` does not verify ``lesson``, or ``None``. It shows an order of events, not a cause."""
    red, green, conditions = proof.red, proof.green, lesson.conditions
    if lesson.kind is not LessonKind.BUGFIX:
        return "kind_needs_owner_confirmation"
    if proof.claim_key != lesson.claim_key:
        return "proof_of_another_claim"
    if proof.task_id not in {item.task_id for item in lesson.evidence if isinstance(item, AgentReport)}:
        return "proof_from_another_task"
    if not proof.host_verified:
        return "host_not_verified"
    if proof.capture_gap:
        return "capture_gap"
    if not proof.single_command:
        return "not_a_single_command"
    if red.outcome is not RunOutcome.FAILED or red.exit_code != 1:
        return "red_is_not_a_failed_check"  # other codes mean a missing file or command, not a failed check
    if green.outcome is not RunOutcome.PASSED:
        return "green_did_not_pass"
    if red.check_digest != green.check_digest:
        return "different_check"
    if not proof.edit_sequences or not all(red.sequence < edit < green.sequence for edit in proof.edit_sequences):
        return "no_edit_between_runs"
    if conditions.repo_id not in (None, proof.repo_id) or not set(conditions.os_families) <= {proof.os_family}:
        return "observed_outside_conditions"
    return None


def _confirms(lesson: Lesson, approval: OwnerApproval) -> bool:
    return approval.decision in (LessonDecision.CONFIRM, LessonDecision.NARROW) and approval.subject == lesson.ref


def _judge(lesson: Lesson) -> tuple[LessonBasis | None, str, tuple[str, ...]]:
    problems: list[str] = []
    observed: list[str] = []
    for item in lesson.evidence:
        if isinstance(item, RedGreenProof):
            problem = _proof_problem(lesson, item)
            if problem is None:
                observed += [item.red.event_id, item.green.event_id]
            else:
                problems.append(problem)
    if observed:
        return LessonBasis.TOOL_OBSERVED, "verified_tool_observed", tuple(dict.fromkeys(observed))
    confirmed = tuple(
        item.approval_id for item in lesson.evidence if isinstance(item, OwnerApproval) and _confirms(lesson, item)
    )
    if confirmed:
        return LessonBasis.OWNER_CONFIRMED, "verified_owner_confirmed", confirmed
    return None, problems[0] if problems else "agent_reports_only", ()


def verification_basis(lesson: Lesson) -> LessonBasis | None:
    """Computed from the evidence each time, so it cannot disagree with the lesson it describes."""
    return _judge(lesson)[0]


def verify(lesson: Lesson) -> VerifyResult:
    """``candidate`` to ``pending_conflict_check`` through ``verified``, in one change, when the evidence suffices."""
    if lesson.state is not _S.CANDIDATE:
        raise invalid_lesson("lesson state does not allow this change")
    basis, reason, evidence_ids = _judge(lesson)
    if basis is None:
        return VerifyResult(None, reason)
    actor = LessonActor.OWNER if basis is LessonBasis.OWNER_CONFIRMED else LessonActor.SYSTEM
    verified = replace(lesson, state=_S.VERIFIED)
    steps = (
        _step(lesson, _S.VERIFIED, actor, reason, evidence_ids),
        _step(verified, _S.PENDING_CONFLICT_CHECK, LessonActor.SYSTEM, "conflict_check_queued"),
    )
    return VerifyResult(LessonChange(replace(verified, state=_S.PENDING_CONFLICT_CHECK), steps), reason)


# --- conflict review -------------------------------------------------------------------------------------------------


def _overlapping(lesson: Lesson, lessons: Sequence[Lesson]) -> tuple[Lesson, ...]:
    return tuple(
        other for other in lessons
        if other.state is _S.ACTIVE
        and other.owner_id == lesson.owner_id
        and other.lesson_id != lesson.lesson_id
        and conditions_may_overlap(lesson.conditions, other.conditions)
    )


def _withdrawn_twins(lesson: Lesson, lessons: Sequence[Lesson]) -> tuple[Lesson, ...]:
    """Lessons with this very claim that the owner or a policy took out of use, whatever their conditions."""
    return tuple(
        other for other in lessons
        if other.state in _WITHDRAWN and other.claim_key == lesson.claim_key
    )


def _activate(lesson: Lesson, step: LessonStep) -> LessonChange:
    if verification_basis(lesson) is None:
        raise invalid_lesson("lesson is not verified")
    return LessonChange(replace(lesson, state=_S.ACTIVE), (step,))


def _held_by(lesson: Lesson, lessons: Sequence[Lesson], revoked: Sequence[LessonRef]) -> tuple[LessonRef, ...]:
    known = [other.ref for other in _overlapping(lesson, lessons) + _withdrawn_twins(lesson, lessons)]
    seen = {lesson.lesson_id, *(ref.lesson_id for ref in known)}
    return (*known, *(ref for ref in revoked if ref.lesson_id not in seen))


def review(lesson: Lesson, lessons: Sequence[Lesson], revoked: Sequence[LessonRef] = ()) -> ReviewResult:
    """Conflict review without a model: no overlap passes, any overlap waits for the owner.

    A claim that was withdrawn before waits too, so that new conditions alone cannot bring it back. ``revoked`` names
    the revoked lessons with this very claim that the caller remembers although ``lessons`` may no longer hold them.
    """
    step = _step(lesson, _S.ACTIVE, LessonActor.SYSTEM, "no_overlap")
    held_by = _held_by(lesson, lessons, revoked)
    if held_by:
        return ReviewResult(None, held_by)
    return ReviewResult(_activate(lesson, step), ())


def clear_overlap(
    lesson: Lesson, approval: OwnerApproval, lessons: Sequence[Lesson], revoked: Sequence[LessonRef] = ()
) -> LessonChange:
    """The owner says the lessons ``review`` named, each at the revision they were shown, do not stand in the way."""
    _require_decision(approval, LessonDecision.NOT_CONFLICTING, lesson.ref, None)
    if not set(_held_by(lesson, lessons, revoked)) <= set(approval.others):
        raise invalid_lesson("a lesson that holds this one up was not part of the approval")
    for other in _overlapping(lesson, lessons) + _withdrawn_twins(lesson, lessons):
        if other.duplicate_key == lesson.duplicate_key:
            raise invalid_lesson("an identical lesson already exists")
    return _activate(lesson, _by_owner(lesson, _S.ACTIVE, approval))


def declare_conflict(lesson: Lesson, approval: OwnerApproval, lessons: Sequence[Lesson]) -> LessonChange:
    """The owner says this lesson contradicts active ones. Only this lesson changes."""
    _require_decision(approval, LessonDecision.CONFLICTING, lesson.ref, None)
    if not approval.others or not set(approval.others) <= {other.ref for other in _overlapping(lesson, lessons)}:
        raise invalid_lesson("a conflict must name active lessons that overlap")
    return LessonChange(replace(lesson, state=_S.CONFLICTED), (_by_owner(lesson, _S.CONFLICTED, approval),))


def narrow(
    lesson: Lesson, conditions: LessonConditions, revision_epoch: int, approval: OwnerApproval
) -> LessonChange:
    """The owner limits where a waiting lesson applies. The new revision still has to pass ``review``.

    ``revision_epoch`` is the restore epoch of the store now, so that a revision number reused after a restore does not
    name the same revision. The approval names the new revision, so it also counts as the owner's confirmation of it.
    A tool-observed proof keeps counting only while it was observed inside the new conditions.
    """
    if not isinstance(conditions, LessonConditions) or not is_narrower(lesson.conditions, conditions):
        raise invalid_lesson("new conditions must be narrower")
    narrowed = replace(lesson, revision_epoch=revision_epoch, revision=lesson.revision + 1, conditions=conditions)
    if revision_epoch < lesson.revision_epoch:
        raise invalid_lesson("restore epoch cannot go back")
    _require_decision(approval, LessonDecision.NARROW, narrowed.ref, (lesson.ref,))
    step = _by_owner(lesson, _S.PENDING_CONFLICT_CHECK, approval)
    if lesson.state is not _S.PENDING_CONFLICT_CHECK:
        raise invalid_lesson("lesson state does not allow this change")
    return LessonChange(replace(narrowed, evidence=_united(lesson.evidence, (approval,))), (step,))


# --- owner and policy decisions --------------------------------------------------------------------------------------


def suspend(lesson: Lesson, approval: OwnerApproval) -> LessonChange:
    _require_decision(approval, LessonDecision.SUSPEND, lesson.ref)
    return LessonChange(replace(lesson, state=_S.SUSPENDED), (_by_owner(lesson, _S.SUSPENDED, approval),))


def reopen(lesson: Lesson, approval: OwnerApproval) -> LessonChange:
    """Bring a suspended or conflicted lesson back, but only as far as a new conflict review."""
    _require_decision(approval, LessonDecision.REOPEN, lesson.ref)
    if lesson.state not in (_S.SUSPENDED, _S.CONFLICTED):
        raise invalid_lesson("lesson state does not allow this change")
    step = _by_owner(lesson, _S.PENDING_CONFLICT_CHECK, approval)
    return LessonChange(replace(lesson, state=_S.PENDING_CONFLICT_CHECK), (step,))


def supersede(lesson: Lesson, replacement: Lesson, approval: OwnerApproval) -> LessonChange:
    """Retire a lesson in favour of a verified one, which may still be waiting because of this very lesson."""
    _require_decision(approval, LessonDecision.SUPERSEDE, lesson.ref, (replacement.ref,))
    if (
        replacement.lesson_id == lesson.lesson_id
        or replacement.owner_id != lesson.owner_id
        or replacement.state not in (_S.PENDING_CONFLICT_CHECK, _S.CONFLICTED, _S.ACTIVE)
    ):
        raise invalid_lesson("replacement is not usable")
    step = _by_owner(lesson, _S.SUPERSEDED, approval)
    return LessonChange(replace(lesson, state=_S.SUPERSEDED, replaced_by=replacement.ref), (step,))


def revoke_by_owner(lesson: Lesson, approval: OwnerApproval) -> LessonChange:
    _require_decision(approval, LessonDecision.REVOKE, lesson.ref)
    return LessonChange(replace(lesson, state=_S.REVOKED), (_by_owner(lesson, _S.REVOKED, approval),))


def revoke_by_policy(lesson: Lesson, reason: str) -> LessonChange:
    """``reason`` is a fixed code of the policy that fired, never text taken from input."""
    if not isinstance(reason, str) or not reason.strip():
        raise invalid_lesson()
    step = _step(lesson, _S.REVOKED, LessonActor.POLICY, reason)
    return LessonChange(replace(lesson, state=_S.REVOKED), (step,))


# --- exact duplicates ------------------------------------------------------------------------------------------------


def absorb_duplicate(lesson: Lesson, duplicate: Lesson) -> Lesson:
    """Fold a newly proposed, identical lesson into the one that already exists.

    The existing lesson keeps its text and its state, also when that state is final: proposing a revoked lesson again
    does not bring it back. Its origins and evidence grow by what the duplicate brought, each observation once.
    An owner's confirmation of the duplicate stays on record but does not count for this text,
    which may be spaced differently.
    """
    if (
        duplicate.lesson_id == lesson.lesson_id
        or duplicate.state is not _S.CANDIDATE
        or duplicate.duplicate_key != lesson.duplicate_key
    ):
        raise invalid_lesson("not a new identical lesson")
    origins = (*lesson.merged_from, duplicate.ref, *duplicate.merged_from)
    return replace(
        lesson, merged_from=tuple(dict.fromkeys(origins)), evidence=_united(lesson.evidence, duplicate.evidence)
    )
