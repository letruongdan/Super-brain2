"""Build the lesson services over an open runtime."""

from __future__ import annotations

from superbrain.application.lesson_decisions import LessonDecisions
from superbrain.ports.clock import Clock
from superbrain.storage.lessons import LessonStore
from superbrain.storage.runtime import Runtime


def build_lesson_store(rt: Runtime) -> LessonStore | None:
    """``None`` for a pair of stores older than v16 and v13, which cannot hold every lesson state."""
    if rt.store.schema_version < 16 or rt.policy.schema_version < 13:
        return None
    return LessonStore(rt.store, rt.policy)


def build_lesson_decisions(*, rt: Runtime, clock: Clock) -> LessonDecisions | None:
    store = build_lesson_store(rt)
    return None if store is None else LessonDecisions(store, rt.policy, clock)


__all__ = ["build_lesson_decisions", "build_lesson_store"]
