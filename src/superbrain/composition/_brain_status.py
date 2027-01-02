"""``/v2/operator/report/status``: what the brain already knows about itself. It starts no check and writes nothing."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from superbrain.composition._daemon_health import find_latest_valid_doctor_run
from superbrain.core._kernel_approval import canonical_utc
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.storage.proposals import count_waiting_proposals
from superbrain.storage.prune import newest_backup_at
from superbrain.storage.runtime import Runtime
from superbrain.storage.skills import SkillStore


def brain_status(rt: Runtime, owner_id: str, now: datetime) -> dict[str, JsonValue]:
    skills = SkillStore(rt.store, rt.policy)
    return {
        "doctor": _latest_doctor(rt, owner_id, now),
        "backups": {kind: _stamp(newest_backup_at(rt.root.backups_dir, kind)) for kind in ("store", "policy")},
        "waiting": {
            "settings": count_waiting_proposals(rt.store, owner_id),
            "skills": len(skills.list_pending_revisions(owner_id=owner_id))
            + len(skills.list_pending_variant_merges(owner_id)),
        },
    }


def _latest_doctor(rt: Runtime, owner_id: str, now: datetime) -> dict[str, JsonValue] | None:
    """The newest stored run, whatever its age: the reader sees when it was. ``None`` if there is none."""
    found = find_latest_valid_doctor_run(rt, owner_id, now, checkout_root=None)
    if found is None:
        return None
    run, doc = found
    report = doc.get("report")
    checks = report.get("checks") if isinstance(report, Mapping) else doc.get("checks_summary")
    if not isinstance(checks, list) or not all(isinstance(check, Mapping) for check in checks):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "doctor run without a list of checks")
    return {
        "recorded_at": _stamp(run.recorded_at),
        "checks": [
            {"name": check.get("name"), "status": check.get("status")}
            for check in checks if isinstance(check, Mapping)
        ],
    }


def _stamp(moment: datetime | None) -> str | None:
    return None if moment is None else canonical_utc(moment)


__all__ = ["brain_status"]
