"""Which lessons agents may receive (spec 8.3): one rule for offering, searching and reading by reference.

A lesson an agent wrote is usable at once in the repository it was written in. What later tasks say about it decides
whether it stays in use. Nothing here is stored as a state: it is worked out again each time, so it cannot get stuck.
"""

from __future__ import annotations

from superbrain.ports.lesson_store import LessonTally, ServingFacts
from superbrain.ports.lessons import Lesson, LessonState


def is_stopped(tally: LessonTally) -> bool:
    """One task that says "wrong" is enough while no task has said "useful"; after that it takes two."""
    return tally.wrong >= 2 or (tally.wrong == 1 and tally.useful == 0)


class ServingRule:
    def __init__(self, facts: ServingFacts) -> None:
        self._stopped = frozenset(lesson_id for lesson_id, tally in facts.tallies.items() if is_stopped(tally))
        self._closed_texts = facts.withdrawn_texts | {
            tally.text_key for tally in (*facts.tallies.values(), *facts.earlier) if is_stopped(tally)
        }

    def refusal(self, lesson: Lesson, *, written_here: bool) -> str:
        """Why agents may not receive this lesson now, or an empty string. ``written_here`` says that a task of the
        asking repository submitted it.

        The words of a lesson that was withdrawn or stopped stay closed for candidates, whatever conditions they come
        back with, also after the owner narrowed the stopped one. An active lesson has the owner's word for it, so
        there only its own reports count.
        """
        if lesson.state is LessonState.REVOKED:
            return "revoked"
        if lesson.state not in (LessonState.ACTIVE, LessonState.CANDIDATE):
            return "not_active"
        if lesson.lesson_id in self._stopped:
            return "reported_wrong"
        if lesson.state is LessonState.CANDIDATE:
            if not written_here:
                return "not_active"
            if lesson.text_key in self._closed_texts:
                return "text_withdrawn"
        return ""


__all__ = ["ServingRule", "is_stopped"]
