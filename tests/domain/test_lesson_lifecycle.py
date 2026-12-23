"""SP5 step 2: standalone lesson lifecycle rules (spec 8.2, 8.3, 8.5), pure logic without storage."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.lessons import (
    ALLOWED_TRANSITIONS,
    absorb_duplicate,
    add_evidence,
    clear_overlap,
    conditions_may_overlap,
    declare_conflict,
    narrow,
    propose,
    reopen,
    review,
    revoke_by_owner,
    revoke_by_policy,
    supersede,
    suspend,
    verification_basis,
    verify,
)
from superbrain.ports.lessons import (
    AgentReport,
    CommandRun,
    Lesson,
    LessonActor,
    LessonBasis,
    LessonConditions,
    LessonDecision,
    LessonKind,
    LessonRef,
    LessonState,
    OsFamily,
    OwnerApproval,
    RedGreenProof,
    RunOutcome,
)

S = LessonState
D = LessonDecision
DIGEST_A = "sha256:" + "a" * 64
DIGEST_B = "sha256:" + "b" * 64
REPORT = AgentReport(task_id="task-1", session_id="session-1")


def _lesson(lesson_id: str = "lesson-1", **changes: object) -> Lesson:
    fields: dict[str, object] = {
        "lesson_id": lesson_id,
        "revision_epoch": 1,
        "owner_id": "owner-1",
        "kind": LessonKind.BUGFIX,
        "title": "Close the store first",
        "content": "Close the store before deleting its folder on Windows.",
        "conditions": LessonConditions(),
        "report": REPORT,
    }
    return propose(**(fields | changes)).lesson  # type: ignore[arg-type]


def _proof(lesson: Lesson, tag: str = "1", **changes: object) -> RedGreenProof:
    red = CommandRun(f"red-{tag}", 10, RunOutcome.FAILED, 1, DIGEST_A, DIGEST_A, False)
    green = CommandRun(f"green-{tag}", 14, RunOutcome.PASSED, None, DIGEST_A, DIGEST_B, False)
    proof = RedGreenProof(
        claim_key=lesson.claim_key, repo_id="repo-1", os_family=OsFamily.WINDOWS, task_id=f"task-{tag}",
        session_id=f"session-{tag}", red=red, edit_sequences=(12,), green=green, host_verified=True,
        single_command=True, capture_gap=False,
    )
    return replace(proof, **changes)  # type: ignore[arg-type]


def _approval(decision: D, lesson: Lesson | LessonRef, *others: Lesson, tag: str = "1") -> OwnerApproval:
    subject = lesson if isinstance(lesson, LessonRef) else lesson.ref
    return OwnerApproval(f"approval-{decision.value}-{tag}", decision, subject, tuple(o.ref for o in others))


def _pending(lesson_id: str = "lesson-1", **changes: object) -> Lesson:
    lesson = _lesson(lesson_id, **changes)
    change = verify(add_evidence(lesson, _approval(D.CONFIRM, lesson))).change
    assert change is not None
    return change.lesson


def _active(lesson_id: str = "lesson-0", **changes: object) -> Lesson:
    change = review(_pending(lesson_id, **changes), ()).change
    assert change is not None
    return change.lesson


def _in_state(state: LessonState, lesson_id: str = "lesson-1") -> Lesson:
    other = _active("lesson-other", content="The opposite advice.")
    if state is S.CANDIDATE:
        return _lesson(lesson_id)
    if state is S.PENDING_CONFLICT_CHECK:
        return _pending(lesson_id)
    if state is S.CONFLICTED:
        pending = _pending(lesson_id)
        return declare_conflict(pending, _approval(D.CONFLICTING, pending, other), (other,)).lesson
    active = _active(lesson_id)
    if state is S.ACTIVE:
        return active
    if state is S.SUSPENDED:
        return suspend(active, _approval(D.SUSPEND, active)).lesson
    if state is S.SUPERSEDED:
        return supersede(active, other, _approval(D.SUPERSEDE, active, other)).lesson
    assert state is S.REVOKED
    return revoke_by_policy(active, "source_removed").lesson


REACHABLE = [s for s in S if s is not S.VERIFIED]
"""``verified`` is only ever passed through: ``verify`` records it and moves on in the same change."""


def _refused(call: Callable[[], object]) -> None:
    with pytest.raises(BrainError) as caught:
        call()
    assert caught.value.code is ErrorCode.INVALID_INPUT


# --- transitions ---------------------------------------------------------------------------------------------------


def test_transition_table_is_the_one_the_owner_approved() -> None:
    owner, system, policy = LessonActor.OWNER, LessonActor.SYSTEM, LessonActor.POLICY
    expected = {
        (None, S.CANDIDATE): {LessonActor.AGENT},
        (S.CANDIDATE, S.VERIFIED): {system, owner},
        (S.VERIFIED, S.PENDING_CONFLICT_CHECK): {system},
        (S.PENDING_CONFLICT_CHECK, S.PENDING_CONFLICT_CHECK): {owner},
        (S.PENDING_CONFLICT_CHECK, S.ACTIVE): {system, owner},
        (S.PENDING_CONFLICT_CHECK, S.CONFLICTED): {owner},
        (S.CONFLICTED, S.PENDING_CONFLICT_CHECK): {owner},
        (S.ACTIVE, S.SUSPENDED): {owner},
        (S.ACTIVE, S.SUPERSEDED): {owner},
        (S.SUSPENDED, S.PENDING_CONFLICT_CHECK): {owner},
    }
    for state in (S.CANDIDATE, S.VERIFIED, S.PENDING_CONFLICT_CHECK, S.ACTIVE, S.CONFLICTED, S.SUSPENDED):
        expected[(state, S.REVOKED)] = {owner, policy}
    assert {pair: set(actors) for pair, actors in ALLOWED_TRANSITIONS.items()} == expected


def _operations(lesson: Lesson, other: Lesson) -> dict[str, tuple[frozenset[S], Callable[[], object]]]:
    narrower = LessonConditions(topics=("sqlite",))
    narrowed_ref = replace(lesson, revision=2, conditions=narrower).ref
    pending, live = frozenset({S.PENDING_CONFLICT_CHECK}), frozenset(S) - {S.SUPERSEDED, S.REVOKED}
    return {
        "verify": (frozenset({S.CANDIDATE}), lambda: verify(lesson)),
        "review": (pending, lambda: review(lesson, ())),
        "clear": (pending, lambda: clear_overlap(lesson, _approval(D.NOT_CONFLICTING, lesson, other), (other,))),
        "conflict": (pending, lambda: declare_conflict(lesson, _approval(D.CONFLICTING, lesson, other), (other,))),
        "narrow": (pending, lambda: narrow(lesson, narrower, 1, _approval(D.NARROW, narrowed_ref, lesson))),
        "suspend": (frozenset({S.ACTIVE}), lambda: suspend(lesson, _approval(D.SUSPEND, lesson))),
        "reopen": (frozenset({S.SUSPENDED, S.CONFLICTED}), lambda: reopen(lesson, _approval(D.REOPEN, lesson))),
        "supersede": (
            frozenset({S.ACTIVE}), lambda: supersede(lesson, other, _approval(D.SUPERSEDE, lesson, other))
        ),
        "revoke_owner": (live, lambda: revoke_by_owner(lesson, _approval(D.REVOKE, lesson))),
        "revoke_policy": (live, lambda: revoke_by_policy(lesson, "source_removed")),
        "add_evidence": (live, lambda: add_evidence(lesson, _proof(lesson))),
    }


@pytest.mark.parametrize("state", REACHABLE)
def test_each_operation_works_only_from_its_own_states(state: LessonState) -> None:
    other = _active("lesson-2", content="Something else.")
    for name, (allowed, call) in _operations(_in_state(state), other).items():
        if state in allowed:
            call()
        else:
            with pytest.raises(BrainError):
                call()
                pytest.fail(f"{name} accepted from {state}")


def test_every_step_records_actor_reason_and_evidence() -> None:
    lesson = _lesson()
    change = verify(add_evidence(lesson, _proof(lesson))).change
    assert change is not None
    assert [(s.from_state, s.to_state, s.actor, s.reason) for s in change.steps] == [
        (S.CANDIDATE, S.VERIFIED, LessonActor.SYSTEM, "verified_tool_observed"),
        (S.VERIFIED, S.PENDING_CONFLICT_CHECK, LessonActor.SYSTEM, "conflict_check_queued"),
    ]
    assert change.steps[0].evidence_ids == ("red-1", "green-1")
    assert change.steps[0].subject == lesson.ref
    active = _active()
    step = suspend(active, _approval(D.SUSPEND, active)).steps[0]
    assert (step.actor, step.reason, step.evidence_ids) == (
        LessonActor.OWNER, "owner_suspend", ("approval-suspend-1",)
    )


# --- verification --------------------------------------------------------------------------------------------------


def test_new_lesson_is_a_candidate_backed_only_by_the_agents_own_report() -> None:
    change = propose(
        lesson_id="lesson-1", revision_epoch=1, owner_id="owner-1", kind=LessonKind.BUGFIX, title="T", content="C",
        conditions=LessonConditions(), report=REPORT,
    )
    assert change.lesson.state is S.CANDIDATE and change.lesson.evidence == (REPORT,)
    assert [(s.from_state, s.to_state, s.actor) for s in change.steps] == [(None, S.CANDIDATE, LessonActor.AGENT)]


@pytest.mark.parametrize("kind", list(LessonKind))
def test_agent_reports_never_verify_however_many(kind: LessonKind) -> None:
    lesson = _lesson(kind=kind)
    for i in range(20):
        lesson = add_evidence(lesson, AgentReport(task_id=f"task-{i}", session_id=f"session-{i}"))
    result = verify(lesson)
    assert result.change is None and result.reason == "agent_reports_only"


def test_complete_red_green_proof_verifies_a_bugfix_as_measured() -> None:
    lesson = _lesson()
    lesson = add_evidence(lesson, _proof(lesson))
    assert verification_basis(lesson) is LessonBasis.TOOL_OBSERVED


def _runs(**red: object) -> dict[str, object]:
    return {"red": replace(_proof(_lesson()).red, **red)}  # type: ignore[arg-type]


_GREEN = _proof(_lesson()).green


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"host_verified": False}, "host_not_verified"),
        ({"capture_gap": True}, "capture_gap"),
        ({"single_command": False}, "not_a_single_command"),
        (_runs(exit_code=2), "red_is_not_a_failed_check"),
        (_runs(exit_code=127), "red_is_not_a_failed_check"),
        (_runs(outcome=RunOutcome.UNKNOWN, exit_code=1), "red_is_not_a_failed_check"),
        (_runs(outcome=RunOutcome.UNKNOWN, exit_code=None), "red_is_not_a_failed_check"),
        (_runs(outcome=RunOutcome.PASSED, exit_code=None), "red_is_not_a_failed_check"),
        ({"green": replace(_GREEN, outcome=RunOutcome.UNKNOWN)}, "green_did_not_pass"),
        ({"green": replace(_GREEN, outcome=RunOutcome.FAILED, exit_code=1)}, "green_did_not_pass"),
        ({"green": replace(_GREEN, check_digest=DIGEST_B)}, "different_check"),
        ({"edit_sequences": ()}, "no_edit_between_runs"),
        ({"edit_sequences": (9,)}, "no_edit_between_runs"),
        ({"edit_sequences": (12, 15)}, "no_edit_between_runs"),
        ({"edit_sequences": (10,)}, "no_edit_between_runs"),
        ({"edit_sequences": (14,)}, "no_edit_between_runs"),
        ({"green": replace(_GREEN, sequence=8)}, "no_edit_between_runs"),
    ],
)
def test_incomplete_red_green_proof_leaves_the_lesson_a_candidate(changes: dict[str, object], reason: str) -> None:
    lesson = _lesson()
    result = verify(add_evidence(lesson, _proof(lesson, **changes)))  # type: ignore[arg-type]
    assert (result.change, result.reason) == (None, reason)


def test_an_incomplete_proof_does_not_spoil_a_complete_one() -> None:
    lesson = _lesson()
    lesson = add_evidence(lesson, _proof(lesson, "1", capture_gap=True))
    lesson = add_evidence(lesson, _proof(lesson, "2", task_id="task-1"))
    change = verify(lesson).change
    assert change is not None and change.steps[0].evidence_ids == ("red-2", "green-2")


@pytest.mark.parametrize(
    ("conditions", "verified"),
    [
        (LessonConditions(), True),
        (LessonConditions(repo_id="repo-1", os_families=(OsFamily.WINDOWS,)), True),
        (LessonConditions(repo_id="repo-2"), False),
        (LessonConditions(os_families=(OsFamily.LINUX,)), False),
        (LessonConditions(os_families=(OsFamily.LINUX, OsFamily.WINDOWS)), False),
    ],
)
def test_proof_must_come_from_where_the_lesson_says_it_applies(conditions: LessonConditions, verified: bool) -> None:
    lesson = _lesson(conditions=conditions)
    result = verify(add_evidence(lesson, _proof(lesson)))
    assert (result.change is not None) is verified
    assert verified or result.reason == "observed_outside_conditions"


@pytest.mark.parametrize("kind", [k for k in LessonKind if k is not LessonKind.BUGFIX])
def test_only_bugfix_lessons_verify_themselves(kind: LessonKind) -> None:
    lesson = _lesson(kind=kind)
    result = verify(add_evidence(lesson, _proof(lesson)))
    assert (result.change, result.reason) == (None, "kind_needs_owner_confirmation")


@pytest.mark.parametrize("kind", list(LessonKind))
def test_owner_confirmation_verifies_as_agreement_not_as_measured(kind: LessonKind) -> None:
    lesson = _lesson(kind=kind)
    confirmed = add_evidence(lesson, _approval(D.CONFIRM, lesson))
    change = verify(confirmed).change
    assert change is not None and verification_basis(confirmed) is LessonBasis.OWNER_CONFIRMED
    assert (change.steps[0].actor, change.steps[0].reason) == (LessonActor.OWNER, "verified_owner_confirmed")


def test_evidence_for_another_claim_or_revision_is_refused() -> None:
    lesson = _lesson()
    reworded = _lesson(content="Other advice.")
    _refused(lambda: add_evidence(lesson, _proof(reworded)))
    _refused(lambda: add_evidence(lesson, _approval(D.SUSPEND, lesson)))
    _refused(lambda: add_evidence(lesson, _approval(D.NARROW, lesson)))
    for wrong in (
        replace(lesson.ref, lesson_id="lesson-9"), replace(lesson.ref, revision_epoch=2),
        replace(lesson.ref, revision=2), replace(lesson.ref, digest=DIGEST_A),
    ):
        _refused(lambda wrong=wrong: add_evidence(lesson, _approval(D.CONFIRM, wrong)))  # type: ignore[misc]


def test_stored_evidence_is_judged_again_not_trusted() -> None:
    """A lesson read back from storage gets no credit for evidence that ``add_evidence`` would have refused."""
    lesson = _lesson()
    foreign, twin = _lesson(content="Other advice."), _lesson("lesson-2")
    merged = absorb_duplicate(lesson, twin)
    for base, evidence in (
        (lesson, _proof(foreign)), (lesson, _approval(D.SUSPEND, lesson)), (lesson, _approval(D.CONFIRM, foreign)),
        (merged, _approval(D.CONFIRM, foreign)),
    ):
        forged = replace(base, evidence=(evidence,))
        assert verification_basis(forged) is None
        pending = replace(forged, state=S.PENDING_CONFLICT_CHECK)
        _refused(lambda pending=pending: review(pending, ()))  # type: ignore[misc]
        _refused(
            lambda pending=pending: clear_overlap(pending, _approval(D.NOT_CONFLICTING, pending), ())  # type: ignore[misc]
        )


def test_unproven_lesson_outside_candidate_is_refused_not_reported_as_waiting() -> None:
    _refused(lambda: verify(revoke_by_policy(_lesson(), "source_removed").lesson))


def test_different_observations_are_all_kept() -> None:
    lesson = _lesson()
    proof = _proof(lesson)
    others = (
        AgentReport("task-1", "session-2"), AgentReport("task-2", "session-1"), proof,
        replace(proof, green=replace(proof.green, event_id="green-2", sequence=16)),
        replace(proof, red=replace(proof.red, event_id="red-2", sequence=11)),
    )
    for item in others:
        lesson = add_evidence(lesson, item)
    assert lesson.evidence == (REPORT, *others)


def test_proof_from_a_task_that_never_reported_the_lesson_does_not_count() -> None:
    lesson = _lesson()
    lesson = add_evidence(lesson, _proof(lesson, "2"))
    assert verify(lesson).reason == "proof_from_another_task"
    assert verify(add_evidence(lesson, AgentReport("task-2", "session-9"))).change is not None


def test_same_evidence_is_kept_once_and_a_changed_copy_is_refused() -> None:
    lesson = _lesson()
    once = add_evidence(lesson, _proof(lesson))
    assert add_evidence(once, _proof(lesson)) == once
    _refused(lambda: add_evidence(once, _proof(lesson, capture_gap=True)))


# --- overlap and conflict review -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "overlap"),
    [
        ({}, {}, True),
        ({"repo_id": "repo-1"}, {}, True),
        ({"repo_id": "repo-1"}, {"repo_id": "repo-1"}, True),
        ({"repo_id": "repo-1"}, {"repo_id": "repo-2"}, False),
        ({"topics": ("locking",)}, {}, True),
        ({"tools": ("pytest",)}, {}, True),
        ({"os_families": (OsFamily.WINDOWS,)}, {}, True),
        ({"os_families": (OsFamily.WINDOWS,)}, {"os_families": (OsFamily.LINUX,)}, False),
        ({"os_families": (OsFamily.WINDOWS, OsFamily.MACOS)}, {"os_families": (OsFamily.MACOS,)}, True),
        ({"topics": ("Locking",)}, {"topics": (" locking ",)}, True),
        ({"topics": ("lock\u200bing",)}, {"topics": ("locking\u2060",)}, True),
        ({"tools": ("py\u00adthon@3.11",)}, {"tools": ("python@\ufeff3.11",)}, True),
        ({"topics": ("locking",)}, {"topics": ("fonts",)}, False),
        ({"tools": ("pytest",)}, {"tools": ("ruff",)}, False),
        ({"tools": ("python@3.11",)}, {"tools": ("Python",)}, True),
        ({"tools": ("python@3.11",)}, {"tools": ("python@3.12",)}, False),
        ({"tools": ("python@3.1",)}, {"tools": ("python@3.11",)}, False),
        ({"tools": ("python@3",)}, {"tools": ("python@3.11",)}, True),
        ({"tools": ("python@3.0",)}, {"tools": ("python@3",)}, True),
        ({"tools": ("python @ 3.11",)}, {"tools": ("python@3.11",)}, True),
        ({"tools": ("python@>=3.12",)}, {"tools": ("python@3.11",)}, True),
        ({"tools": ("@scope/pkg@1.0",)}, {"tools": ("@scope/pkg@2.0",)}, False),
        ({"tools": ("@scope/pkg",)}, {"tools": ("@scope/pkg@2.0",)}, True),
        ({"other": ("only when offline",)}, {"other": ("only when online",)}, True),
    ],
)
def test_conditions_overlap_unless_a_known_dimension_differs(
    a: dict[str, object], b: dict[str, object], overlap: bool
) -> None:
    left, right = LessonConditions(**a), LessonConditions(**b)  # type: ignore[arg-type]
    assert conditions_may_overlap(left, right) is overlap
    assert conditions_may_overlap(right, left) is overlap


@pytest.mark.parametrize("field", ["tools", "topics", "other"])
@pytest.mark.parametrize("value", ["", "  ", "\u200b", "*", "x" * 257, "a\x00b", "\ud800", 3])
def test_meaningless_condition_values_are_refused(field: str, value: object) -> None:
    _refused(lambda: LessonConditions(**{field: (value,)}))  # type: ignore[arg-type]


def test_other_malformed_conditions_are_refused() -> None:
    for tool in (
        "python@", "python==3.11", "python>=3", "@scope/pkg<2", "python 3.11", "python v3", "python @ *", "* @ 3.11",
        "python@@3.11", "python@3.11@x", "@", "@@1", "python@3 11", "visual studio",
    ):
        _refused(lambda tool=tool: LessonConditions(tools=(tool,)))  # type: ignore[misc]
    _refused(lambda: LessonConditions(repo_id="not an id"))
    _refused(lambda: LessonConditions(topics="locking"))  # type: ignore[arg-type]
    _refused(lambda: LessonConditions(os_families=("win32",)))  # type: ignore[arg-type]
    _refused(lambda: LessonConditions(topics=tuple(f"t{i}" for i in range(65))))


@pytest.mark.parametrize(
    "tool", ["Python @ 3.11", "@Scope/Pkg", "@scope/pkg@>=1", "c++", "c#", ".net@8", "node.js@v20", "python@3.*"]
)
def test_accepted_conditions_can_be_read_back_unchanged(tool: str) -> None:
    once = LessonConditions(tools=(tool,), topics=("  File  LOCKING ",), other=("\uff21 only",))
    assert LessonConditions(tools=once.tools, topics=once.topics, other=once.other) == once


def test_condition_text_without_a_stable_spelling_is_refused() -> None:
    _refused(lambda: LessonConditions(topics=("x\u0130\u035c\u0f7c\u0325",)))


def test_order_of_condition_values_does_not_matter() -> None:
    families = (OsFamily.WINDOWS, OsFamily.LINUX)
    assert LessonConditions(os_families=families) == LessonConditions(os_families=families[::-1])


def test_review_activates_without_overlap_and_waits_with_the_names_otherwise() -> None:
    clash = _active("lesson-2", content="The opposite.")
    elsewhere = _active("lesson-3", content="Fonts.", conditions=LessonConditions(repo_id="repo-9"))
    lesson = _pending(conditions=LessonConditions(repo_id="repo-1"))
    passed = review(lesson, (elsewhere,))
    assert passed.change is not None and passed.change.lesson.state is S.ACTIVE and passed.waiting_on == ()
    assert passed.change.steps[0].actor is LessonActor.SYSTEM
    held = review(lesson, (elsewhere, clash))
    assert held.change is None and held.waiting_on == (clash.ref,)


@pytest.mark.parametrize("state", [s for s in REACHABLE if s is not S.ACTIVE])
def test_other_claims_that_are_not_active_do_not_hold_up_a_review(state: LessonState) -> None:
    lesson = _pending("lesson-9", content="New advice.")
    foreign = _active("lesson-8", owner_id="owner-2", content="New advice.")
    result = review(lesson, (_in_state(state), foreign, _active("lesson-9", content="New advice.")))
    assert result.change is not None


@pytest.mark.parametrize("state", [S.CONFLICTED, S.SUSPENDED, S.SUPERSEDED, S.REVOKED])
def test_withdrawn_claim_comes_back_only_through_the_owner(state: LessonState) -> None:
    old = _in_state(state)
    again = _pending("lesson-9", conditions=LessonConditions(other=("offline",)))
    assert review(again, (old,)).waiting_on == (old.ref,)
    _refused(lambda: clear_overlap(again, _approval(D.NOT_CONFLICTING, again), (old,)))
    assert clear_overlap(again, _approval(D.NOT_CONFLICTING, again, old), (old,)).lesson.state is S.ACTIVE
    _refused(lambda: declare_conflict(again, _approval(D.CONFLICTING, again, old), (old,)))


def test_owner_clears_exactly_the_overlaps_they_saw() -> None:
    seen, later = _active("lesson-2", content="Two."), _active("lesson-3", content="Three.")
    lesson = _pending()
    approval = _approval(D.NOT_CONFLICTING, lesson, seen)
    cleared = clear_overlap(lesson, approval, (seen,))
    assert cleared.lesson.state is S.ACTIVE and cleared.steps[0].actor is LessonActor.OWNER
    _refused(lambda: clear_overlap(lesson, approval, (seen, later)))
    _refused(lambda: clear_overlap(lesson, _approval(D.NOT_CONFLICTING, seen, lesson), (seen,)))
    _refused(lambda: clear_overlap(lesson, _approval(D.CONFLICTING, lesson, seen), (seen,)))


def test_identical_active_lesson_cannot_be_waved_through() -> None:
    twin = _active("lesson-2")
    lesson = _pending()
    assert review(lesson, (twin,)).waiting_on == (twin.ref,)
    _refused(lambda: clear_overlap(lesson, _approval(D.NOT_CONFLICTING, lesson, twin), (twin,)))


def test_conflict_marks_only_the_new_lesson_and_names_a_real_overlap() -> None:
    old = _active("lesson-2", content="The opposite.")
    apart = _active("lesson-3", content="Fonts.", conditions=LessonConditions(repo_id="repo-9"))
    lesson = _pending(conditions=LessonConditions(repo_id="repo-1"))
    change = declare_conflict(lesson, _approval(D.CONFLICTING, lesson, old), (old, apart))
    assert change.lesson.state is S.CONFLICTED and old.state is S.ACTIVE
    _refused(lambda: declare_conflict(lesson, _approval(D.CONFLICTING, lesson), (old,)))
    _refused(lambda: declare_conflict(lesson, _approval(D.NOT_CONFLICTING, lesson, old), (old,)))
    _refused(lambda: declare_conflict(lesson, _approval(D.CONFLICTING, _pending("lesson-7"), old), (old,)))
    _refused(lambda: declare_conflict(lesson, _approval(D.CONFLICTING, lesson, apart), (old, apart)))


def test_reopened_lesson_is_reviewed_again() -> None:
    for state in (S.SUSPENDED, S.CONFLICTED):
        lesson = _in_state(state)
        back = reopen(lesson, _approval(D.REOPEN, lesson)).lesson
        assert back.state is S.PENDING_CONFLICT_CHECK
        assert review(back, (_active("lesson-5", content="Newer advice."),)).change is None


# --- narrowing -----------------------------------------------------------------------------------------------------


def _narrowed(lesson: Lesson, conditions: LessonConditions) -> Lesson:
    target = replace(lesson, revision=lesson.revision + 1, conditions=conditions)
    return narrow(lesson, conditions, 1, _approval(D.NARROW, target, lesson)).lesson


def test_narrowing_makes_a_new_revision_that_is_reviewed_again() -> None:
    clash = _active("lesson-2", content="The opposite.", conditions=LessonConditions(os_families=(OsFamily.LINUX,)))
    lesson = _pending()
    assert review(lesson, (clash,)).change is None
    narrowed = _narrowed(lesson, LessonConditions(os_families=(OsFamily.WINDOWS,)))
    assert (narrowed.revision, narrowed.state) == (2, S.PENDING_CONFLICT_CHECK)
    assert verification_basis(narrowed) is LessonBasis.OWNER_CONFIRMED
    assert review(narrowed, (clash,)).change is not None


@pytest.mark.parametrize(
    ("os_family", "basis"),
    [(OsFamily.WINDOWS, LessonBasis.TOOL_OBSERVED), (OsFamily.LINUX, LessonBasis.OWNER_CONFIRMED)],
)
def test_narrowed_lesson_stays_measured_only_where_it_was_measured(os_family: OsFamily, basis: LessonBasis) -> None:
    lesson = _lesson()
    change = verify(add_evidence(lesson, _proof(lesson))).change
    assert change is not None
    assert verification_basis(_narrowed(change.lesson, LessonConditions(os_families=(os_family,)))) is basis


@pytest.mark.parametrize(
    ("old", "new", "ok"),
    [
        ({}, {"repo_id": "repo-1"}, True),
        ({}, {"other": ("offline",)}, True),
        ({"tools": ("python",)}, {"tools": ("python@3.11",)}, True),
        ({"tools": ("python@3",)}, {"tools": ("python@3.11",)}, True),
        ({"topics": ("a", "b")}, {"topics": ("a",)}, True),
        ({}, {}, False),
        ({"repo_id": "repo-1"}, {}, False),
        ({"repo_id": "repo-1"}, {"repo_id": "repo-2"}, False),
        ({"topics": ("a",)}, {"topics": ("a", "b")}, False),
        ({"topics": ("a",)}, {"repo_id": "repo-1"}, False),
        ({"tools": ("python@3.11",)}, {"tools": ("python",)}, False),
        ({"tools": ("python@3.11",)}, {"tools": ("python@3",)}, False),
        ({"other": ("offline",)}, {"repo_id": "repo-1"}, False),
        ({"repo_id": "repo-1"}, {"repo_id": "repo-1", "topics": ("a",)}, True),
        ({"repo_id": "repo-1"}, {"topics": ("a",)}, False),
        ({"os_families": (OsFamily.LINUX,)}, {"os_families": (OsFamily.WINDOWS,)}, False),
        ({"tools": ("python",)}, {"repo_id": "repo-1"}, False),
        ({"tools": ("python",)}, {"tools": ("ruff@1",)}, False),
        ({"tools": ("python@3.11",)}, {"tools": ("python@03.11",)}, False),
        ({"tools": ("python@03.11",)}, {"tools": ("python@3.11",)}, False),
        ({"tools": ("python", "python@3.11")}, {"tools": ("python",)}, False),
        ({"tools": ("python",)}, {"tools": ("python", "python@3.11")}, False),
        ({"tools": ("python@03.11",)}, {"tools": ("python@3.11.2",)}, True),
        ({"tools": ("python@3.11",)}, {"tools": ("python@03.11",), "repo_id": "repo-1"}, True),
        ({"tools": ("python@>=3",)}, {"tools": ("python@>=3",), "repo_id": "repo-1"}, True),
        ({"tools": ("python@>=3",)}, {"tools": ("python@3.11",)}, False),
        ({"tools": ("python@3",)}, {"tools": ("python@>=3.11",)}, False),
    ],
)
def test_narrowing_never_widens(old: dict[str, object], new: dict[str, object], ok: bool) -> None:
    lesson = _pending(conditions=LessonConditions(**old))  # type: ignore[arg-type]
    conditions = LessonConditions(**new)  # type: ignore[arg-type]
    if ok:
        assert _narrowed(lesson, conditions).conditions == conditions
    else:
        _refused(lambda: _narrowed(lesson, conditions))


def test_narrowing_approval_must_name_the_new_and_the_old_revision() -> None:
    lesson, conditions = _pending(), LessonConditions(repo_id="repo-1")
    target = replace(lesson, revision=2, conditions=conditions)
    _refused(lambda: narrow(lesson, conditions, 1, _approval(D.NARROW, lesson, lesson)))
    _refused(lambda: narrow(lesson, conditions, 1, _approval(D.NARROW, target)))
    _refused(lambda: narrow(lesson, LessonConditions(repo_id="repo-2"), 1, _approval(D.NARROW, target, lesson)))


def test_narrowed_revision_carries_the_restore_epoch_it_was_written_in() -> None:
    """Otherwise a restore could give two different revisions one identity, and an old approval would fit both."""
    lesson, conditions = _pending(), LessonConditions(repo_id="repo-1")
    target = replace(lesson, revision_epoch=3, revision=2, conditions=conditions)
    narrowed = narrow(lesson, conditions, 3, _approval(D.NARROW, target, lesson)).lesson
    assert narrowed.ref == target.ref and verification_basis(narrowed) is LessonBasis.OWNER_CONFIRMED
    _refused(lambda: narrow(lesson, conditions, 4, _approval(D.NARROW, target, lesson)))
    earlier = replace(lesson, revision_epoch=2)
    back = replace(earlier, revision_epoch=1, revision=2, conditions=conditions)
    _refused(lambda: narrow(earlier, conditions, 1, _approval(D.NARROW, back, earlier)))


def test_other_lessons_in_an_approval_must_be_the_exact_revisions_the_owner_saw() -> None:
    lesson, other, conditions = _pending(), _active("lesson-2", title="Other"), LessonConditions(repo_id="repo-1")
    target, new = replace(lesson, revision=2, conditions=conditions), _active("lesson-new")

    def decide(decision: LessonDecision, subject: Lesson, seen: LessonRef) -> OwnerApproval:
        return replace(_approval(decision, subject), others=(seen,))

    decisions: list[tuple[LessonRef, Callable[[LessonRef], object]]] = [
        (other.ref, lambda seen: clear_overlap(lesson, decide(D.NOT_CONFLICTING, lesson, seen), (other,))),
        (other.ref, lambda seen: declare_conflict(lesson, decide(D.CONFLICTING, lesson, seen), (other,))),
        (lesson.ref, lambda seen: narrow(lesson, conditions, 1, decide(D.NARROW, target, seen))),
        (new.ref, lambda seen: supersede(other, new, decide(D.SUPERSEDE, other, seen))),
    ]
    for seen, act in decisions:
        act(seen)
        for stale in (
            replace(seen, revision=7), replace(seen, revision_epoch=7), replace(seen, digest=DIGEST_B),
            replace(seen, lesson_id="lesson-7"),
        ):
            _refused(lambda act=act, stale=stale: act(stale))  # type: ignore[misc]


def test_lessons_of_a_store_that_was_never_restored_carry_epoch_zero() -> None:
    """A new store writes ``restore_epoch`` 0, so the first lesson and its next revisions are all born in epoch 0."""
    lesson, conditions = _pending(revision_epoch=0), LessonConditions(repo_id="repo-1")
    assert lesson.ref.revision_epoch == 0
    target = replace(lesson, revision=2, conditions=conditions)
    assert narrow(lesson, conditions, 0, _approval(D.NARROW, target, lesson)).lesson.ref == target.ref
    after = replace(target, revision_epoch=1)
    assert narrow(lesson, conditions, 1, _approval(D.NARROW, after, lesson)).lesson.ref == after.ref


# --- superseding and revoking ----------------------------------------------------------------------------------------


def test_superseded_lesson_names_its_replacement_which_must_be_usable() -> None:
    old = _active()
    for state in (S.PENDING_CONFLICT_CHECK, S.CONFLICTED, S.ACTIVE):
        new = replace(_in_state(state, "lesson-new"))
        change = supersede(old, new, _approval(D.SUPERSEDE, old, new))
        assert (change.lesson.state, change.lesson.replaced_by) == (S.SUPERSEDED, new.ref)
    for state in (S.CANDIDATE, S.SUSPENDED, S.SUPERSEDED, S.REVOKED):
        new = _in_state(state, "lesson-new")
        _refused(lambda new=new: supersede(old, new, _approval(D.SUPERSEDE, old, new)))  # type: ignore[misc]
    foreign = _active("lesson-new", owner_id="owner-2")
    _refused(lambda: supersede(old, foreign, _approval(D.SUPERSEDE, old, foreign)))
    _refused(lambda: supersede(old, old, _approval(D.SUPERSEDE, old, old)))
    new = _active("lesson-new", content="Newer.")
    _refused(lambda: supersede(old, new, _approval(D.SUPERSEDE, old)))


def test_replacing_a_lesson_lets_the_conflicting_new_one_through() -> None:
    old = _active("lesson-2", content="The opposite.")
    new = _pending()
    new = declare_conflict(new, _approval(D.CONFLICTING, new, old), (old,)).lesson
    old = supersede(old, new, _approval(D.SUPERSEDE, old, new)).lesson
    new = reopen(new, _approval(D.REOPEN, new)).lesson
    assert review(new, (old,)).change is not None


def test_revocation_needs_the_owners_approval_or_a_policy_reason() -> None:
    lesson = _active()
    assert revoke_by_owner(lesson, _approval(D.REVOKE, lesson)).lesson.state is S.REVOKED
    step = revoke_by_policy(lesson, "source_removed").steps[0]
    assert (step.actor, step.reason, step.evidence_ids) == (LessonActor.POLICY, "source_removed", ())
    _refused(lambda: revoke_by_owner(lesson, _approval(D.SUSPEND, lesson)))
    _refused(lambda: revoke_by_policy(lesson, " "))


@pytest.mark.parametrize("decision", [D.SUSPEND, D.REOPEN, D.REVOKE])
def test_owner_decision_covers_one_exact_revision(decision: LessonDecision) -> None:
    lesson = _in_state(S.SUSPENDED if decision is D.REOPEN else S.ACTIVE)
    call = {D.SUSPEND: suspend, D.REOPEN: reopen, D.REVOKE: revoke_by_owner}[decision]
    call(lesson, _approval(decision, lesson))
    stale = _approval(decision, replace(lesson.ref, revision_epoch=9))
    _refused(lambda: call(lesson, stale))
    _refused(lambda: call(lesson, _approval(decision, lesson, _active("lesson-7"))))


# --- exact duplicates ------------------------------------------------------------------------------------------------


def test_exact_duplicate_differs_only_in_spacing_id_and_evidence() -> None:
    lesson = _lesson()
    assert _lesson("lesson-2", content=lesson.content.replace(" ", "\n  ")).duplicate_key == lesson.duplicate_key
    for changes in (
        {"content": lesson.content + "!"}, {"content": lesson.content.upper()}, {"title": "Other"},
        {"kind": LessonKind.WORLD}, {"owner_id": "owner-2"}, {"conditions": LessonConditions(other=("offline",))},
    ):
        assert _lesson("lesson-2", **changes).duplicate_key != lesson.duplicate_key


def test_spacing_changes_what_the_owner_signs() -> None:
    assert _lesson().ref.digest != _lesson(content="Close  the store before deleting its folder on Windows.").ref.digest


def test_absorbing_a_duplicate_keeps_both_origins_and_counts_nothing_twice() -> None:
    first, second = _lesson(), _lesson("lesson-2", report=AgentReport("task-2", "session-2"))
    first, second = add_evidence(first, _proof(first)), add_evidence(second, _proof(second))
    second = add_evidence(second, _proof(second, "2"))
    merged = absorb_duplicate(first, second)
    assert merged.merged_from == (second.ref,) and merged.ref == first.ref
    assert len(merged.evidence) == 4
    assert absorb_duplicate(merged, second) == merged
    assert verification_basis(merged) is LessonBasis.TOOL_OBSERVED


def test_confirmation_of_the_absorbed_copy_does_not_move_to_the_other_text() -> None:
    """The copies may differ in indentation, which can change what a snippet does; the owner signed only one."""
    first = _lesson(content="if dry_run: log()\nwipe()")
    second = _lesson("lesson-2", content="if dry_run: log()\n    wipe()")
    merged = absorb_duplicate(first, add_evidence(second, _approval(D.CONFIRM, second)))
    assert verification_basis(merged) is None


def test_absorbing_keeps_every_earlier_origin_of_both_copies() -> None:
    a, b, c, d = (_lesson(f"lesson-{name}") for name in "abcd")
    merged = absorb_duplicate(absorb_duplicate(a, b), absorb_duplicate(c, d))
    assert merged.merged_from == (b.ref, c.ref, d.ref)


def test_only_a_new_identical_candidate_is_absorbed() -> None:
    lesson = _active()
    _refused(lambda: absorb_duplicate(lesson, lesson))
    _refused(lambda: absorb_duplicate(lesson, _lesson("lesson-2", content="Close the store.")))
    _refused(lambda: absorb_duplicate(_lesson(), _lesson()))
    twin = _lesson("lesson-2")
    _refused(lambda: absorb_duplicate(lesson, revoke_by_policy(twin, "source_removed").lesson))
    absorb_duplicate(lesson, twin)


@pytest.mark.parametrize("state", REACHABLE)
def test_absorbing_never_changes_state_so_a_revoked_lesson_stays_revoked(state: LessonState) -> None:
    lesson, fresh = _in_state(state), _lesson("lesson-2")
    merged = absorb_duplicate(lesson, add_evidence(fresh, _proof(fresh)))
    assert merged.state is state
    if state is S.REVOKED:
        with pytest.raises(BrainError):
            verify(merged)


# --- values ----------------------------------------------------------------------------------------------------------


def test_malformed_values_are_refused() -> None:
    lesson, proof = _lesson(), _proof(_lesson())
    changed: Callable[..., object] = replace  # untyped on purpose: these values have the wrong types
    cases: list[Callable[[], object]] = [
        lambda: changed(lesson, title=" "), lambda: changed(lesson, title="x" * 257),
        lambda: changed(lesson, content="\ud800"), lambda: changed(lesson, content="x" * 65_537),
        lambda: changed(lesson, revision=0), lambda: changed(lesson, revision_epoch=True),
        lambda: changed(lesson, revision_epoch=-1), lambda: changed(lesson.ref, revision_epoch=-1),
        lambda: changed(lesson.ref, revision_epoch=False), lambda: changed(lesson.ref, revision=0),
        lambda: changed(lesson, kind="bugfix"), lambda: changed(lesson, state="active"),
        lambda: changed(lesson, evidence=[REPORT]), lambda: changed(lesson, evidence=("x",)),
        lambda: changed(lesson, state=S.SUPERSEDED, replaced_by="lesson-2"),
        lambda: changed(lesson, state=S.SUPERSEDED), lambda: changed(lesson, replaced_by=lesson.ref),
        lambda: changed(proof, host_verified=1), lambda: changed(proof, capture_gap=None),
        lambda: changed(proof, single_command="yes"), lambda: changed(proof, edit_sequences=[12]),
        lambda: changed(proof, os_family="windows"),
        lambda: changed(proof.red, exit_code=0), lambda: changed(proof.red, exit_code=None),
        lambda: changed(proof.green, exit_code=1), lambda: changed(proof.green, output_digest="x"),
        lambda: OwnerApproval("approval-1", "confirm", lesson.ref),  # type: ignore[arg-type]
        lambda: OwnerApproval("approval-1", D.CONFIRM, lesson.ref, (lesson.ref, lesson.ref)),
        lambda: add_evidence(lesson, "agent says so"),  # type: ignore[arg-type]
        lambda: _lesson(report=proof), lambda: changed(proof.red, exit_code="1"),
        lambda: changed(lesson, merged_from=("lesson-2",)), lambda: changed(lesson, conditions=None),
        lambda: revoke_by_policy(lesson, 3),  # type: ignore[arg-type]
        lambda: revoke_by_owner(lesson, "yes"),  # type: ignore[arg-type]
        lambda: narrow(lesson, None, 1, _approval(D.NARROW, lesson)),  # type: ignore[arg-type]
    ]
    for case in cases:
        _refused(case)
