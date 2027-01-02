"""Build the services behind the commands ``lesson``, ``skill``, ``recover`` and ``report`` over an open runtime."""

from __future__ import annotations

import os

from superbrain.application.lesson_decisions import LessonDecisions
from superbrain.application.public_bundle import PublicBundle
from superbrain.application.recovery import Recovery
from superbrain.application.skill_catalog import SkillCatalog
from superbrain.application.skill_sharing import SkillSharing
from superbrain.application.usage_report import UsageReport
from superbrain.composition._brain_status import brain_status
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.clock import Clock
from superbrain.ports.os import DurabilityReport, OsAdapters
from superbrain.storage.lessons import LessonStore
from superbrain.storage.public_bundle import BundleReader
from superbrain.storage.recovery import RecoveryReader
from superbrain.storage.runtime import Runtime
from superbrain.storage.session_report import SessionFactsReader
from superbrain.storage.skills import SkillStore
from superbrain.storage.usage_report import UsageFactsReader


def build_lesson_store(rt: Runtime) -> LessonStore | None:
    """``None`` for a pair of stores older than v17 and v14, which cannot hold what agents say about lessons."""
    if rt.store.schema_version < 17 or rt.policy.schema_version < 14:
        return None
    return LessonStore(rt.store, rt.policy)


def build_lesson_decisions(*, rt: Runtime, clock: Clock) -> LessonDecisions | None:
    store = build_lesson_store(rt)
    return None if store is None else LessonDecisions(store, rt.policy, clock)


def build_skill_catalog(*, rt: Runtime, clock: Clock) -> SkillCatalog | None:
    """``None`` for stores too old for skills that are shared by every repository."""
    if rt.store.schema_version < 14 or rt.policy.schema_version < 11:
        return None
    skills, bundle = SkillStore(rt.store, rt.policy), None
    if rt.store.schema_version >= 18 and rt.policy.schema_version >= 15:  # older stores cannot record an export
        bundle = PublicBundle(BundleReader(rt.store, rt.policy, skills), skills, rt.policy, clock)
    sharing = SkillSharing(skills, rt.policy, clock)
    return SkillCatalog(rt.store, skills, rt.policy, clock, sharing=sharing, bundle=bundle)


def build_recovery(rt: Runtime) -> Recovery | None:
    """``None`` for a pair of stores that cannot record a revoked lesson."""
    if rt.store.schema_version < 16 or rt.policy.schema_version < 13:
        return None
    return Recovery(rt.store, RecoveryReader(rt.store, rt.policy), rt.policy)


def build_usage_report(*, rt: Runtime, clock: Clock, os_: OsAdapters) -> UsageReport | None:
    """``None`` for stores that lack one of the tables it reads."""
    if rt.store.schema_version < 16 or rt.policy.schema_version < 13:
        return None

    def durability() -> DurabilityReport:
        ask = getattr(os_.publisher, "durability_readonly", None)
        if ask is None:  # the other question writes a probe file, and a report writes nothing
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
        found: DurabilityReport = ask(rt.root.root, os.environ)
        return found

    usage = UsageFactsReader(rt.store, rt.policy)
    sessions = SessionFactsReader(rt.store, rt.policy, usage, clock, os_.monotonic.monotonic_ns)
    return UsageReport(
        usage, sessions, clock, durability=durability, status=lambda owner_id, now: brain_status(rt, owner_id, now))


__all__ = [
    "build_lesson_decisions",
    "build_lesson_store",
    "build_recovery",
    "build_skill_catalog",
    "build_usage_report",
]
