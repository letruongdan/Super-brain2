"""What was published, in the policy store (policy v15, spec 8.7), so that restoring the main store never forgets it.

Both tables are only ever added to. An export is recorded before the bundle is handed over, so a recorded one counts as
published for ever, whether or not the owner received the file.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Sequence
from contextlib import closing
from pathlib import Path

from superbrain.core._kernel_approval import (
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    ApprovalReceipt,
    canonical_utc,
)
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.incidents import log_failure
from superbrain.ports.public_bundle import ExportedFile, PublicRevocations
from superbrain.storage import _policy_approvals as approvals
from superbrain.storage.sqlite import open_readonly

_FILE_COLUMNS = (
    "export_id, file_order, public_id, family_id, skill_id, revision_epoch, revision, digest, name, file_digest"
)
_BLOCKED_STATUS = ("revoked", "quarantined")


def _has(db: sqlite3.Connection, table: str) -> bool:
    sql = "SELECT 1 FROM main.sqlite_master WHERE type = 'table' AND name = ?"
    return db.execute(sql, (table,)).fetchone() is not None


def _digests_of_skills(
    policy_db: sqlite3.Connection, store_db: sqlite3.Connection | None
) -> list[tuple[str, str, str, tuple[str, ...]]]:
    """``(owner, skill family, status, digests)`` of every revision that either store still knows."""
    known: list[tuple[str, str, str, tuple[str, ...]]] = [
        (owner, family, "", (digest, file_digest))
        for owner, family, digest, file_digest in policy_db.execute(
            "SELECT e.owner_id, f.family_id, f.digest, f.file_digest"
            " FROM skill_export_files AS f JOIN skill_exports AS e USING (export_id)"
        )
    ]
    if store_db is not None and _has(store_db, "skill_revisions"):
        for owner, family, status, digest, l1_ref, resources in store_db.execute(
            "SELECT owner_id, family_id, status, digest, l1_ref, resources_json FROM skill_revisions"
        ):
            files = (str(item["digest"]) for item in json.loads(resources))
            known.append((owner, family, status, (digest, l1_ref, *files)))
    return known


def public_revocations(
    policy_db: sqlite3.Connection, store_db: sqlite3.Connection | None
) -> dict[str, PublicRevocations]:
    """By owner: the skills that may not be published any more, and every public ID that has to be called withdrawn.

    One bad revision, or one bad file in any revision, withdraws the whole skill (spec 8.7).
    """
    bad = {str(row[0]) for row in policy_db.execute("SELECT digest FROM quarantine")}
    if _has(policy_db, "skill_revocations"):
        bad |= {str(row[0]) for row in policy_db.execute("SELECT digest FROM skill_revocations")}
    blocked = {
        (owner, family) for owner, family, status, digests in _digests_of_skills(policy_db, store_db)
        if status in _BLOCKED_STATUS or not bad.isdisjoint(digests)
    }
    exported = set(policy_db.execute(
        "SELECT DISTINCT e.owner_id, f.family_id, f.public_id"
        " FROM skill_export_files AS f JOIN skill_exports AS e USING (export_id)"
    ))
    withdrawn = set(policy_db.execute("SELECT owner_id, public_id FROM public_skill_revocations"))
    while True:  # two skills can have published the same bytes under the same name
        families = blocked | {
            (owner, family) for owner, family, public_id in exported if (owner, public_id) in withdrawn
        }
        ids = withdrawn | {(owner, public_id) for owner, family, public_id in exported if (owner, family) in families}
        if (families, ids) == (blocked, withdrawn):
            break
        blocked, withdrawn = families, ids
    owners = {row[0] for rows in (blocked, withdrawn, exported) for row in rows}
    return {
        owner: PublicRevocations(
            frozenset(family for who, family in blocked if who == owner),
            frozenset(public_id for who, public_id in withdrawn if who == owner),
            frozenset(public_id for who, _, public_id in exported if who == owner),
        )
        for owner in owners
    }


def write_public_revocations(
    db: sqlite3.Connection, owner_id: str, public_ids: Collection[str], *, stamp: str
) -> None:
    db.executemany(
        "INSERT OR IGNORE INTO public_skill_revocations (owner_id, public_id, revoked_at) VALUES (?, ?, ?)",
        [(owner_id, public_id, stamp) for public_id in sorted(public_ids)],
    )


def published_statement_needed(db: sqlite3.Connection) -> bool:
    """Whether the policy store was lost and nobody has said since what had been published.

    A lock that was opened and closed again because only the main store was restored is not such a loss.
    """
    lost = db.execute("SELECT 1 FROM skill_block_reconcile_locks WHERE state = 'locked'").fetchone() is not None
    return lost and _has(db, "skill_exports")


def settle_published(
    db: sqlite3.Connection, owner_id: str, published: Collection[str] | None, *, stamp: str
) -> None:
    """In the transaction that opens the lock, before it opens: everything ever published counts as withdrawn.

    Which skill a published ID belonged to is lost with the records, and guessing it would be wrong after the next
    restore. What this store still has a record of is added, so the owner need not have those manifests.
    """
    if published_statement_needed(db) != (published is not None):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "what was published before the loss has to be stated")
    if published is None:
        return
    write_public_revocations(db, owner_id, published, stamp=stamp)
    db.execute(
        "INSERT OR IGNORE INTO public_skill_revocations (owner_id, public_id, revoked_at)"
        " SELECT DISTINCT e.owner_id, f.public_id, ? FROM skill_export_files AS f JOIN skill_exports AS e"
        " USING (export_id)", (stamp,)
    )


def _require_signed(
    approval: ApprovalMessage, recipient: str, manifest: bytes, files: Sequence[ExportedFile], revoked: Collection[str]
) -> None:
    """The record says what the signed manifest says, whatever the caller worked out."""
    # the files of a skill are signed as skills/..., so nothing an agent wrote has this name
    is_signed = ("manifest.json", digest_bytes(manifest)) in {(i.name, i.digest) for i in approval.resource_digests}
    said = json.loads(manifest) if is_signed else {"recipient": None, "revoked": [], "skills": []}
    told = sorted(
        (skill["public_id"], skill["public_id"].partition("@")[2], item["name"], item["digest"])
        for skill in said["skills"] for item in skill["files"]
    )
    kept = sorted((item.public_id, item.ref.digest, item.name, item.digest) for item in files)
    if (said["recipient"], said["revoked"], told) != (recipient, sorted(revoked), kept):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "this is not what was signed")


class PolicyExportMixin:
    """``PolicyStore`` methods for the public skill bundle."""

    def published_statement_needed(self: object) -> bool:
        return published_statement_needed(self._read())  # type: ignore[attr-defined]

    def public_revocations(self: object, store_db: sqlite3.Connection, owner_id: str) -> PublicRevocations:
        found = public_revocations(self._read(), store_db)  # type: ignore[attr-defined]
        return found.get(owner_id, PublicRevocations(frozenset(), frozenset()))

    def record_skill_export(
        self: object,
        approval: ApprovalMessage,
        *,
        signer_id: str | None,
        channel: ApprovalChannel,
        new_sign_count: int | None,
        recipient: str,
        manifest: bytes,
        files: Sequence[ExportedFile],
        revoked: Collection[str],
    ) -> ApprovalReceipt:
        """Spend the approval and write the export record, in one transaction, before any byte leaves."""
        if approval.action is not ApprovalAction.SKILL_PUBLISH:
            raise BrainError(ErrorCode.INVALID_INPUT, "approval is not about publishing")
        _require_signed(approval, recipient, manifest, files, revoked)
        with self._authority_tx() as db:  # type: ignore[attr-defined]
            now = self._now()  # type: ignore[attr-defined]
            receipt = approvals.consume_approval(
                db,
                approval,
                store_id=self._store_id,  # type: ignore[attr-defined]
                trust_generation=self.trust_generation(),  # type: ignore[attr-defined]
                signer_id=signer_id,
                channel=channel,
                now=now,
                new_sign_count=new_sign_count,
                terminal_eligible=False,
            )
            export_id, stamp = new_id(), canonical_utc(now)
            db.execute(
                "INSERT INTO skill_exports (export_id, owner_id, approval_id, recipient, manifest, exported_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (export_id, approval.owner_id, receipt.approval_id, recipient, manifest, stamp),
            )
            db.executemany(
                f"INSERT INTO skill_export_files ({_FILE_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (export_id, order, item.public_id, item.family_id, *item.ref.as_tuple(), item.name, item.digest)
                    for order, item in enumerate(files)
                ],
            )
            write_public_revocations(db, approval.owner_id, revoked, stamp=stamp)
        return receipt

    def private_names(self: object) -> frozenset[str]:
        """IDs, names, paths and remotes of every repository, checkout and tool this store has a record of."""
        db = self._read()  # type: ignore[attr-defined]
        found = {str(self._store_id)}  # type: ignore[attr-defined]
        for table, columns in (
            ("repo_policy", "repo_id"), ("workspace_repo_locator", "canonical_locator"),
            ("workspace_checkout", "checkout_id, alias, checkout_path"), ("principal", "id, machine_id"),
        ):
            for row in db.execute(f"SELECT {columns} FROM {table}"):
                found.update(str(value) for value in row if value)
        for path in [str(row[0]) for row in db.execute("SELECT checkout_path FROM workspace_checkout")]:
            found.add(path.replace("\\", "/").rstrip("/").rpartition("/")[2])
        for locator in [str(row[0]) for row in db.execute("SELECT canonical_locator FROM workspace_repo_locator")]:
            found.add(locator.rstrip("/").rpartition("/")[2].removesuffix(".git"))
        return frozenset(name for name in found if name.strip())


def carry_forward_exports(
    live_db: sqlite3.Connection, staged_db: sqlite3.Connection, *, store_path: Path, stamp: str
) -> None:
    """Restoring an older policy store keeps every export record of the live one.

    The backup may lift a quarantine, which the owner saw and signed. What was published stays withdrawn all the same.
    """
    if not all(_has(db, "skill_exports") for db in (live_db, staged_db)):
        return
    for table in ("skill_exports", "skill_export_files", "public_skill_revocations"):
        rows = live_db.execute(f"SELECT * FROM {table}").fetchall()
        if rows:
            marks = ", ".join("?" * len(rows[0]))
            staged_db.executemany(f"INSERT OR IGNORE INTO {table} VALUES ({marks})", rows)
    for owner_id, found in _revocations_with(live_db, store_path).items():
        write_public_revocations(staged_db, owner_id, found.public_ids, stamp=stamp)


def _revocations_with(live_db: sqlite3.Connection, store_path: Path) -> dict[str, PublicRevocations]:
    """The export records alone answer for every published revision; the main store adds the unpublished ones."""
    try:
        with closing(open_readonly(store_path)) as store_db:
            return public_revocations(live_db, store_db)
    except (BrainError, sqlite3.Error):
        log_failure("public_revocations_without_main_store")
        return public_revocations(live_db, None)


__all__ = [
    "PolicyExportMixin",
    "carry_forward_exports",
    "public_revocations",
    "settle_published",
]
