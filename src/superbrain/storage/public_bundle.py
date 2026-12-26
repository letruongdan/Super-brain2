"""Reads what publishing a skill needs from the main store: the served revision and the proof of where it came from."""

from __future__ import annotations

import json
import sqlite3

from superbrain.core._kernel_skills import SkillRef, SkillSource
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import LineageRef, ObjectRef
from superbrain.ports._skill_ports import SkillRevisionView
from superbrain.ports.public_bundle import Provenance, PublicRevocations
from superbrain.storage._skill_models import (
    _resolve_evidence_ref,
    collect_transitive_ancestors_sql,
    read_skill_evidence_lineage_sql,
)
from superbrain.storage._skill_review_provenance import _read_task_lineage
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
        try:
            return _provenance(self._store._db, ref)
        except (sqlite3.Error, ValueError, KeyError, TypeError) as exc:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "the origin of a skill cannot be read") from exc

    def _lesson_exists(self, ref: LineageRef) -> bool:
        """A lesson that turned out wrong is no reason to keep a skill at home; one that was erased or put in
        quarantine is."""
        lesson = self._lessons.tx_readable(self._lessons.reader(), ref.source.id, owner_id=ref.owner_id)
        if lesson is None or ref.source.revision_epoch is None:
            return False
        now, then = (lesson.revision_epoch, lesson.revision), (ref.source.revision_epoch, ref.source.revision)
        return now > then or (now, lesson.ref.digest) == (then, ref.source.digest)

    def _evidence_exists(self, ref: LineageRef) -> bool:
        try:
            return _resolve_evidence_ref(self._store._db, ref.source.id) == ref
        except sqlite3.Error as exc:
            raise sqlite_error("cannot read the evidence of a skill", exc) from exc


def _provenance(db: sqlite3.Connection, ref: SkillRef) -> Provenance:
    chain, missing, merges = collect_transitive_ancestors_sql(db, ref)
    unknown = ["ancestor_missing"] if missing or not chain else []
    merged = {(item.new_skill_id, item.merged_ref_digest) for item in merges}
    submitted, unreadable = _submissions(db)
    sources: set[LineageRef] = set()
    third_party = False
    for revision in chain:
        if revision.source is SkillSource.CATALOG_IMPORTED:  # the owner signed its origin, and nothing is before it
            third_party |= revision.ref != ref
            continue
        if (revision.ref.skill_id, revision.ref.digest) in merged:
            continue
        found = submitted.get(revision.ref, [])
        if len(found) != 1 or found[0][1] != revision.owner_id:
            unknown.append("submission_unreadable" if unreadable and not found else "submission_missing")
            continue
        [(episode_id, owner_id, repo_id)] = found
        at = revision.ref
        sources.add(LineageRef(owner_id, repo_id, ObjectRef(
            "skill", at.skill_id, revision=at.revision, digest=at.digest, revision_epoch=at.revision_epoch
        )))
        task = db.execute(
            "SELECT task_id FROM episodes WHERE episode_id = ? AND owner_id = ? AND repo_id = ?",
            (episode_id, owner_id, repo_id),
        ).fetchone()
        if task is None:
            unknown.append("task_missing")
            continue
        used, not_known = _read_task_lineage(db, str(task[0]))
        sources |= used
        if not_known:
            unknown.append("task_used_unknown_source")
    evidence, evidence_missing = read_skill_evidence_lineage_sql(db, ref)
    if evidence_missing:
        unknown.append("evidence_missing")
    return Provenance(frozenset((*sources, *evidence)), tuple(dict.fromkeys(unknown)), third_party)


def _submissions(db: sqlite3.Connection) -> tuple[dict[SkillRef, list[tuple[str, str, str]]], bool]:
    """``(episode, owner, repository)`` by the revision it stored, and whether some record cannot be read."""
    found: dict[SkillRef, list[tuple[str, str, str]]] = {}
    unreadable = False
    for episode_id, owner_id, repo_id, raw in db.execute(
        "SELECT episode_id, owner_id, repo_id, payload_json FROM skill_submission_outcomes"
    ):
        try:
            payload = json.loads(raw)
            ref = SkillRef.from_dict(payload["skill_ref"]) if payload.get("skill_ref") else None
        except (ValueError, AttributeError, TypeError, BrainError):
            unreadable = True
            continue
        if ref is not None:
            found.setdefault(ref, []).append((episode_id, owner_id, repo_id))
    return found, unreadable


__all__ = ["BundleReader"]
