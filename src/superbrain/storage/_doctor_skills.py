"""Skills for ``brain doctor``: how many there are in each state, and the ones whose files cannot be read back."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from pathlib import Path

from superbrain.core.errors import describe_exception
from superbrain.ports.doctor import DoctorSkillStats
from superbrain.ports.os import OsAdapters
from superbrain.storage._doctor_rotation import from_a_new_place
from superbrain.storage._doctor_storage_probes import damaged_texts, read_policy_blocks, table_exists
from superbrain.storage._policy_skills_schema import query_skill_revocations

# The states whose text brain can still hand out: a dormant version is served where a repository pinned it.
_IN_USE = ("active", "pending_approval", "dormant")
_ROWS = (
    "SELECT r.skill_id, r.revision_epoch, r.revision, r.digest, r.status, r.l1_ref, r.l1_holder_id, r.resources_json, "
    "EXISTS (SELECT 1 FROM skill_heads AS h WHERE (h.head_skill_id, h.head_revision_epoch, h.head_revision, "
    "h.head_digest) = (r.skill_id, r.revision_epoch, r.revision, r.digest)) "
    "FROM skill_revisions AS r ORDER BY r.skill_id, r.revision_epoch, r.revision"
)


def probe_skills(
    store: sqlite3.Connection | None, policy: sqlite3.Connection | None, cas_dir: Path, os_: OsAdapters, *, room: int,
    errors: list[str],
) -> DoctorSkillStats | None:
    """None when they could not be counted. What the owner withdrew, erased or quarantined is not counted."""
    if store is None or policy is None:
        return None
    try:
        if not table_exists(store, "skill_revisions"):
            return DoctorSkillStats(by_state={})
        erased, quarantined = read_policy_blocks(policy)
        revoked = {
            (one.skill_id, one.revision_epoch, one.revision, one.digest) for one in query_skill_revocations(policy)
        }
        states: Counter[str] = Counter()
        texts: list[tuple[str, str]] = []
        for skill_id, epoch, revision, digest, state, body, holder, resources, latest in store.execute(_ROWS):
            files = [(body, holder), *((item["digest"], item["holder_id"]) for item in json.loads(resources))]
            if state not in _IN_USE or (skill_id, epoch, revision, digest) in revoked:
                continue
            if digest in quarantined or any(one in quarantined or ("event", held) in erased for one, held in files):
                continue
            if state != "pending_approval" or latest:  # `brain skill list` asks about the latest version only
                states[state] += 1
            texts += [(skill_id, one) for one, _held in files]
    except (sqlite3.Error, ValueError, KeyError, TypeError) as exc:
        errors.append(f"skill list error: {describe_exception(exc)}")
        return None
    unreadable: list[str] = []  # a warning about skills, not a fault of the database
    damaged, unchecked = damaged_texts(cas_dir, os_, from_a_new_place(texts), room, unreadable, kind="skill")
    return DoctorSkillStats(
        by_state=dict(states), damaged=tuple(dict.fromkeys(damaged)), unchecked_files=unchecked,
        read_errors=tuple(unreadable),
    )


__all__ = ["probe_skills"]
