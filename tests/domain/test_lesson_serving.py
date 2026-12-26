"""SP6 step 4: which lessons agents may receive, and what makes a lesson stop (spec 8.3, 8.4)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from superbrain.domain.lessons.serving import ServingRule, is_stopped
from superbrain.ports.lesson_store import LessonTally, ServingFacts
from superbrain.ports.lessons import (
    AgentReport,
    Lesson,
    LessonConditions,
    LessonKind,
    LessonRef,
    LessonState,
)

LESSON = Lesson(
    "lesson-1", 0, 1, "dan", LessonKind.BUGFIX, "Encode first", "Encode before hashing.", LessonConditions(),
    LessonState.CANDIDATE, (AgentReport("task-1", "session-1"),),
)


def _in_state(state: LessonState) -> Lesson:
    replaced_by = LessonRef("lesson-9", 0, 1, "sha256:" + "0" * 64) if state is LessonState.SUPERSEDED else None
    return replace(LESSON, state=state, replaced_by=replaced_by)


def _facts(*tallies: tuple[Lesson, int, int], withdrawn: tuple[Lesson, ...] = ()) -> ServingFacts:
    return ServingFacts(
        {lesson.lesson_id: LessonTally(lesson.text_key, useful, wrong) for lesson, useful, wrong in tallies},
        frozenset(lesson.text_key for lesson in withdrawn),
    )


@pytest.mark.parametrize(
    ("useful", "wrong", "stopped"),
    [(0, 0, False), (5, 0, False), (0, 1, True), (1, 1, False), (9, 1, False), (1, 2, True), (9, 2, True)],
)
def test_one_wrong_stops_an_unproven_lesson_and_two_stop_any(useful: int, wrong: int, stopped: bool) -> None:
    assert is_stopped(LessonTally("k", useful, wrong)) is stopped
    for state in (LessonState.CANDIDATE, LessonState.ACTIVE):
        lesson = _in_state(state)
        reason = ServingRule(_facts((lesson, useful, wrong))).refusal(lesson, written_here=True)
        assert reason == ("reported_wrong" if stopped else "")


@pytest.mark.parametrize("state", list(LessonState))
@pytest.mark.parametrize("written_here", [True, False])
def test_only_active_lessons_and_candidates_written_here_are_served(state: LessonState, written_here: bool) -> None:
    served = state is LessonState.ACTIVE or (state is LessonState.CANDIDATE and written_here)
    expected = "" if served else "revoked" if state is LessonState.REVOKED else "not_active"
    assert ServingRule(_facts()).refusal(_in_state(state), written_here=written_here) == expected


def test_the_words_of_a_stopped_or_withdrawn_lesson_do_not_return_under_new_conditions() -> None:
    again = replace(LESSON, lesson_id="lesson-2", conditions=LessonConditions(topics=("hashing",)))
    other = replace(LESSON, lesson_id="lesson-3", content="Something else.")
    narrowed = ServingFacts({}, frozenset(), (LessonTally(LESSON.text_key, 0, 1),))
    for facts in (_facts((LESSON, 0, 1)), _facts(withdrawn=(LESSON,)), narrowed):
        rule = ServingRule(facts)
        assert rule.refusal(again, written_here=True) == "text_withdrawn"
        assert rule.refusal(other, written_here=True) == ""
        signed = replace(again, state=LessonState.ACTIVE)
        assert rule.refusal(signed, written_here=False) == "", "the owner signed these words with these conditions"
    praised = ServingFacts({}, frozenset(), (LessonTally(LESSON.text_key, 1, 1),))
    assert ServingRule(praised).refusal(again, written_here=True) == "", "that revision was never stopped"
