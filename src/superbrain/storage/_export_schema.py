"""Tables of the public skill bundle (spec 8.7): policy v15 holds what was published, store v18 is its fence."""

from __future__ import annotations

import sqlite3

from superbrain.storage.schema import Migration


def apply_export_policy_v15(db: sqlite3.Connection) -> None:
    """``skill_export_files`` maps every published file back to the skill it came from, by digest."""
    db.execute(
        "CREATE TABLE IF NOT EXISTS skill_exports ("
        "export_id TEXT PRIMARY KEY, "
        "owner_id TEXT NOT NULL, "
        "approval_id TEXT NOT NULL UNIQUE, "
        "recipient TEXT NOT NULL, "
        "manifest BLOB NOT NULL, "
        "exported_at TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS skill_export_files ("
        "export_id TEXT NOT NULL REFERENCES skill_exports(export_id), "
        "file_order INTEGER NOT NULL CHECK (file_order >= 0), "
        "public_id TEXT NOT NULL, "
        "family_id TEXT NOT NULL, "
        "skill_id TEXT NOT NULL, "
        "revision_epoch INTEGER NOT NULL CHECK (revision_epoch >= 0), "
        "revision INTEGER NOT NULL CHECK (revision >= 1), "
        "digest TEXT NOT NULL, "
        "name TEXT NOT NULL, "
        "file_digest TEXT NOT NULL, "
        "PRIMARY KEY (export_id, file_order))"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS public_skill_revocations ("
        "owner_id TEXT NOT NULL, "
        "public_id TEXT NOT NULL, "
        "revoked_at TEXT NOT NULL, "
        "PRIMARY KEY (owner_id, public_id))"
    )


def _store_v18(db: sqlite3.Connection) -> None:
    """Store v18 capability fence paired with policy v15 for cross-store restore protection."""


EXPORT_STORE_MIGRATIONS: tuple[Migration, ...] = (
    Migration(to_version=18, min_reader_version=18, apply=_store_v18),
)
EXPORT_POLICY_MIGRATIONS: tuple[Migration, ...] = (
    Migration(to_version=15, min_reader_version=15, apply=apply_export_policy_v15),
)


__all__ = ["EXPORT_POLICY_MIGRATIONS", "EXPORT_STORE_MIGRATIONS", "apply_export_policy_v15"]
