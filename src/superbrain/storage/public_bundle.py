"""Reads what publishing a skill needs from the main store: the served revision and the proof of where it came from."""

from __future__ import annotations

import sqlite3

from superbrain.core._kernel_skills import SkillRef
from superbrain.core.kernel import LineageRef
from superbrain.ports._skill_ports import SkillRevisionView
from superbrain.ports.public_bundle import Provenance, PublicRevocations
from superbrain.storage._skill_models import _resolve_evidence_ref
from superbrain.storage._skill_origin import lesson_exists, read_provenance
from superbrain.storage.errors import sqlite_error
from superbrain.storage.lessons import LessonStore
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.skills import SkillStore
from superbrain.storage.store import Store
from superbrain.storage.workspaces import StoreSourceRestrictions


class BundleReader:
    def __init__(self, store: Store, policy: PolicyStore, skills: SkillStore) -> None:
        self._store = store
        self._policy = policy
        self._skills = skills
        self._lessons = LessonStore(store, policy)

    def serving_revision(self, skill_id: str, owner_id: str) -> tuple[SkillRevisionView, bool] | None:
        """The newest revision of ``skill_id`` and whether agents get it now."""
        rows = self._skills.list_revisions_by_skill_id(skill_id, owner_id=owner_id)
        return (rows[-1], self._skills.is_revision_head(rows[-1].ref)) if rows else None

    def revocations(self, owner_id: str) -> PublicRevocations:
        return self._policy.public_revocations(self._store._db, owner_id)

    def restrictions(self) -> StoreSourceRestrictions:
        return StoreSourceRestrictions(
            self._store, self._policy,
            resolvers={
                "skill": self._skills.resolve_skill_source_for_egress, "evidence": self._evidence_exists,
                "lesson": self._lesson_exists,
            },
        )

    def provenance(self, ref: SkillRef) -> Provenance:
        """Every revision an agent wrote needs the record of its submission, with its task; every merge its approval."""
        return read_provenance(self._store._db, ref)

    def _lesson_exists(self, ref: LineageRef) -> bool:
        return lesson_exists(self._lessons, ref)

    def _evidence_exists(self, ref: LineageRef) -> bool:
        try:
            return _resolve_evidence_ref(self._store._db, ref.source.id) == ref
        except sqlite3.Error as exc:
            raise sqlite_error("cannot read the evidence of a skill", exc) from exc


__all__ = ["BundleReader"]
