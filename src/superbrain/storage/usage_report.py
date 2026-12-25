"""Read the records behind ``brain report`` (spec 12.3). It writes nothing and asks no model."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import require_decimal
from superbrain.ports.capture_slots import MODEL_REQUEST_KIND
from superbrain.ports.usage_report import (
    UNKNOWN_TOOL,
    ApprovalFact,
    CaptureFact,
    CostFact,
    GapFact,
    LessonFact,
    RepoFact,
    SkillVersion,
    TaskFact,
    UsageFacts,
    Use,
    UseStep,
)
from superbrain.storage._skill_review_commit import SKILL_REVIEW_ACTOR
from superbrain.storage.errors import sqlite_error
from superbrain.storage.ledger import canonical_time_sql, utc_timestamp
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.sqlite import open_readonly
from superbrain.storage.store import Store

_START = "0001-01-01T00:00:00.000000Z"

# One row per logical read, however often its reply was sent again.
_SENDS = """
SELECT logical_result_id AS result_id,
       MAX(state = 'served_only') AS sent,
       MAX(EXISTS (SELECT 1 FROM artifact_read_ack AS k WHERE k.served_receipt_id = a.id)) AS acked
FROM artifact_send_attempt AS a GROUP BY logical_result_id
"""
_SKILL_READS = f"""
SELECT g.skill_id || '.' || g.revision_epoch || '.' || g.revision, g.task_id, g.repo_id, g.principal_id, g.created_at,
       g.read_mode = 'explicit', s.sent, s.acked
FROM skill_get_results AS g JOIN ({_SENDS}) AS s ON s.result_id = g.result_id
WHERE g.owner_id = ? AND g.created_at >= ? AND g.level <> 'L0'
"""
# An offered lesson is kept in the same table under "<delivery>.<number>", and its text is in the offer itself.
_LESSON_READS = f"""
SELECT g.artifact_id, g.task_id, g.repo_id, g.principal_id, g.created_at, 1, s.sent, s.acked
FROM artifact_get_results AS g JOIN lessons AS l ON l.lesson_id = g.artifact_id AND l.owner_id = g.owner_id
JOIN ({_SENDS}) AS s ON s.result_id = g.result_id
WHERE g.owner_id = ? AND g.created_at >= ? AND g.level <> 'L0'
"""
_LESSON_OFFERS = """
SELECT g.artifact_id, g.task_id, g.repo_id, g.principal_id, g.created_at
FROM artifact_get_results AS g JOIN lessons AS l ON l.lesson_id = g.artifact_id AND l.owner_id = g.owner_id
WHERE g.owner_id = ? AND g.created_at >= ? AND instr(g.result_id, '.') > 0
"""
_SKILL_OFFERS = """
SELECT i.skill_id || '.' || i.revision_epoch || '.' || i.revision, d.task_id, d.repo_id, d.principal_id, d.delivered_at
FROM skill_deliveries AS d JOIN skill_delivery_items AS i ON i.delivery_id = d.delivery_id
WHERE d.owner_id = ? AND d.delivered_at >= ?
"""
_DECLARED = """
SELECT e.skill_id || '.' || e.revision_epoch || '.' || e.revision, d.task_id, d.repo_id, d.principal_id, d.created_at,
       e.detail_json
FROM skill_usage_events AS e JOIN deliveries AS d ON d.delivery_id = e.delivery_id
WHERE d.owner_id = ? AND d.created_at >= ? AND e.level = 'declared_applied'
"""
_TASKS = "SELECT task_id, repo_id, principal_id, created_at FROM deliveries WHERE owner_id = ? AND created_at >= ?"
_FIRST_TASK = "SELECT MIN(created_at) FROM deliveries WHERE owner_id = ?"
_VERSIONS = """
SELECT skill_id, revision_epoch, revision, digest, family_id, variant_key, title, scope, repo_key, source, status,
       base_skill_id, base_revision_epoch, base_revision, created_at, created_by_principal, l1_ref, resources_json,
       EXISTS (SELECT 1 FROM skill_heads AS h WHERE h.family_id = r.family_id AND h.variant_key = r.variant_key
               AND h.scope = r.scope AND h.repo_key = r.repo_key AND h.active_skill_id = r.skill_id
               AND h.active_revision_epoch = r.revision_epoch AND h.active_revision = r.revision
               AND h.active_digest = r.digest)
FROM skill_revisions AS r WHERE owner_id = ? ORDER BY created_at, skill_id, revision_epoch, revision
"""


def _time(value: object) -> datetime:
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError as exc:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "a stored time cannot be read") from exc
    if moment.tzinfo is None:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "a stored time has no time zone")
    return moment.astimezone(UTC)


def _amount(value: object) -> str | None:
    if value is None:
        return None
    try:
        return require_decimal(value)
    except BrainError as exc:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "a stored cost cannot be read") from exc


def _resource_digests(raw: object) -> list[str]:
    parts = _json(raw)
    if not isinstance(parts, list):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "a stored skill has no list of files")
    digests = [part["digest"] for part in parts if isinstance(part, dict) and isinstance(part.get("digest"), str)]
    if len(digests) != len(parts):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "a stored skill has a file without a digest")
    return digests


def _json(raw: object) -> Any:
    try:
        return json.loads(str(raw))
    except (ValueError, RecursionError) as exc:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "a stored record is not JSON") from exc


class UsageFactsReader:
    """Runs on the owner thread, like every reader of a live store."""

    def __init__(self, store: Store, policy: PolicyStore) -> None:
        self._store = store
        self._policy = policy

    def read_facts(self, owner_id: str, since: datetime | None) -> UsageFacts:
        self._store._check()
        start = _START if since is None else utc_timestamp(since)
        snapshot = self._policy.snapshot()
        tools = {key: item.harness_id for key, item in snapshot.principals.items()}
        captured = {
            key: item.automatic_capture_enabled
            for key, item in snapshot.repo_policies.items() if item.owner_id == owner_id
        }
        try:
            db = open_readonly(self._store.root.store_db)
            try:
                db.execute("BEGIN")  # every count below is of the same moment
                capture, gaps = _coverage(db, start, frozenset(captured))
                [first] = db.execute(_FIRST_TASK, (owner_id,)).fetchone()
                return UsageFacts(
                    tasks=tuple(
                        TaskFact(row[0], row[1], tools.get(row[2], UNKNOWN_TOOL), _time(row[3]))
                        for row in db.execute(_TASKS, (owner_id, start))
                    ),
                    first_task=None if first is None else _time(first),
                    skills=self._versions(db, owner_id, tools),
                    skill_uses=(
                        *_offers(db, _SKILL_OFFERS, owner_id, start, tools),
                        *_reads(db, _SKILL_READS, owner_id, start, tools),
                        *_declared(db, owner_id, start, tools),
                    ),
                    lessons=self._lessons(db, owner_id),
                    lesson_uses=(
                        *_offers(db, _LESSON_OFFERS, owner_id, start, tools),
                        *_reads(db, _LESSON_READS, owner_id, start, tools),
                    ),
                    approvals=self._approvals(owner_id, start),
                    costs=self._costs(owner_id, start),
                    capture=capture,
                    gaps=gaps,
                    repos=_repos(db, captured),
                )
            finally:
                db.close()
        except sqlite3.Error as exc:
            raise sqlite_error("cannot read the usage records", exc, busy=True) from exc

    def read_versions(self, db: sqlite3.Connection, owner_id: str) -> tuple[SkillVersion, ...]:
        """For another report that has to agree on which skills are in use."""
        return self._versions(db, owner_id, {})

    def read_lessons(self, db: sqlite3.Connection, owner_id: str) -> tuple[LessonFact, ...]:
        return self._lessons(db, owner_id)

    def _versions(self, db: sqlite3.Connection, owner_id: str, tools: Mapping[str, str]) -> tuple[SkillVersion, ...]:
        written: dict[str, tuple[str, str]] = {}
        for repo_id, principal_id, raw in db.execute(
            "SELECT repo_id, principal_id, payload_json FROM skill_submission_outcomes WHERE owner_id = ?"
            " ORDER BY created_at DESC, episode_id DESC", (owner_id,)
        ):
            payload = _json(raw)
            ref = payload.get("skill_ref") if isinstance(payload, dict) else None
            if isinstance(ref, dict):  # the first record of a version is the one that made it
                written[f"{ref.get('skill_id')}.{ref.get('revision_epoch')}.{ref.get('revision')}"] = (
                    repo_id, principal_id
                )
        revoked = self._policy.list_revoked_skill_digests()
        out = []
        for row in db.execute(_VERSIONS, (owner_id,)):
            item = f"{row[0]}.{row[1]}.{row[2]}"
            imported = row[9] == "catalog_imported"
            repo = None if imported else (row[8] or written.get(item, ("", ""))[0] or None)
            digests = (row[3], row[16], *_resource_digests(row[17]))
            state = "replaced" if row[10] == "active" and not row[18] else row[10]
            if any(map(self._policy.is_quarantined, digests)):
                state = "quarantined"
            if row[3] in revoked:
                state = "revoked"
            out.append(SkillVersion(
                item=item, family_id=row[4], variant=row[5], revision=row[2], title=row[6], scope=row[7], state=state,
                author="import" if imported else "review" if row[15] == SKILL_REVIEW_ACTOR else "agent",
                created_at=_time(row[14]),
                base=None if row[11] is None else f"{row[11]}.{row[12]}.{row[13]}",
                origin_repo=repo, origin_tool=tools.get(row[15]),
            ))
        return tuple(out)

    def _lessons(self, db: sqlite3.Connection, owner_id: str) -> tuple[LessonFact, ...]:
        rows = db.execute(
            "SELECT lesson_id, kind, state FROM lessons WHERE owner_id = ? ORDER BY created_at, lesson_id", (owner_id,)
        )
        revoked = {key for key, _ in self._policy.lesson_revocation_keys()}
        return tuple(LessonFact(row[0], row[1], "revoked" if row[0] in revoked else row[2]) for row in rows)

    def _approvals(self, owner_id: str, start: str) -> tuple[ApprovalFact, ...]:
        rows: list[tuple[Any, ...]] = self._policy._query(
            "SELECT r.created_at, r.action, r.subject_id, r.risk_level, r.channel, r.assurance"
            " FROM approval_receipt_meta AS r JOIN approval_nonce AS n ON n.nonce = r.nonce"
            " WHERE n.owner_id = ? AND r.created_at >= ? ORDER BY r.created_at, r.approval_id", (owner_id, start)
        )
        return tuple(ApprovalFact(_time(row[0]), *row[1:]) for row in rows)

    def _costs(self, owner_id: str, start: str) -> tuple[CostFact, ...]:
        tables = [str(name) for (name,) in self._policy._query(  # a restore moves runs with a clashing id to the second
            "SELECT name FROM sqlite_master WHERE type = 'table'"
            " AND name IN ('skill_review_invocations', 'skill_review_restore_conflicts') ORDER BY name", ()
        )]
        jobs = " UNION ".join(f"SELECT job_id FROM {table}" for table in tables)
        jev: list[tuple[Any, ...]] = self._policy._query(
            "SELECT recorded_at, CASE state WHEN 'settled' THEN settled_amount END FROM accounting_invocations"
            " WHERE owner_id = ? AND recorded_at >= ?"  # the runs below are booked here too
            f" AND job_id NOT IN ({jobs})", (owner_id, start)
        )
        reviews: list[tuple[Any, ...]] = [
            row for table in tables for row in self._policy._query(  # the rule the daily limit uses, too
                f"SELECT reserved_at, CASE cost_usd WHEN 'unknown' THEN NULL ELSE cost_usd END FROM {table}"
                " WHERE owner_id = ? AND reserved_at >= ? AND counted = 1", (owner_id, start)
            )
        ]
        return tuple(
            CostFact(source, _time(at), _amount(amount))
            for source, rows in (("jev", jev), ("session_review", reviews)) for at, amount in rows
        )


def _offers(
    db: sqlite3.Connection, sql: str, owner_id: str, start: str, tools: Mapping[str, str]
) -> list[Use]:
    return [
        Use(UseStep.OFFERED, item, task, repo, tools.get(principal, UNKNOWN_TOOL), _time(at))
        for item, task, repo, principal, at in db.execute(sql, (owner_id, start))
    ]


def _reads(db: sqlite3.Connection, sql: str, owner_id: str, start: str, tools: Mapping[str, str]) -> list[Use]:
    out = []
    for item, task, repo, principal, at, direct, sent, acked in db.execute(sql, (owner_id, start)):
        steps = [UseStep.SENT if sent else UseStep.SEND_UNKNOWN]
        if acked:
            steps.append(UseStep.ACKNOWLEDGED)
        tool = tools.get(principal, UNKNOWN_TOOL)
        out += [Use(step, item, task, repo, tool, _time(at), direct=bool(direct)) for step in steps]
    return out


def _declared(db: sqlite3.Connection, owner_id: str, start: str, tools: Mapping[str, str]) -> list[Use]:
    out = []
    for item, task, repo, principal, at, raw in db.execute(_DECLARED, (owner_id, start)):
        detail = _json(raw)
        outcome = detail.get("outcome") if isinstance(detail, dict) else None
        out.append(Use(
            UseStep.DECLARED, item, task, repo, tools.get(principal, UNKNOWN_TOOL), _time(at),
            outcome=outcome if outcome in ("success", "failure") else "unknown",
        ))
    return out


def _coverage(
    db: sqlite3.Connection, start: str, owned: frozenset[str]
) -> tuple[tuple[CaptureFact, ...], tuple[GapFact, ...]]:
    events = db.execute(
        "SELECT repo_id, harness_id, source_verification, COUNT(*), COUNT(DISTINCT session_ref) FROM capture_events"
        " WHERE committed_at >= ? AND kind != ? GROUP BY repo_id, harness_id, source_verification"
        " ORDER BY repo_id, harness_id, source_verification", (start, MODEL_REQUEST_KIND)
    ).fetchall()
    gaps = db.execute(  # a host writes this time itself, with fewer digits
        f"SELECT repo_id, status, COUNT(*), SUM(estimated_count) FROM capture_gaps"
        f" WHERE {canonical_time_sql('recorded_at')} >= ? GROUP BY repo_id, status ORDER BY repo_id, status", (start,)
    ).fetchall()
    return (
        tuple(CaptureFact(*row) for row in events if row[0] in owned),
        tuple(GapFact(*row) for row in gaps if row[0] is None or row[0] in owned),
    )


def _repos(db: sqlite3.Connection, captured: Mapping[str, bool]) -> dict[str, RepoFact]:
    names: dict[str, set[str]] = {}
    for repo_id, alias in db.execute("SELECT repo_id, alias FROM p_workspace_registry_checkouts"):
        names.setdefault(repo_id, set()).add(alias)
    return {key: RepoFact(tuple(sorted(names.get(key, ()))), captured[key]) for key in sorted(captured)}


__all__ = ["UsageFactsReader"]
