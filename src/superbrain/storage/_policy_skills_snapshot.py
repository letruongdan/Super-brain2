"""Canonical live main-store snapshot verification and lock helpers for policy DR reconciliation."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from superbrain.core._kernel_skills import SkillRef
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.storage._restore_epoch import read_restore_epoch
from superbrain.storage.sqlite import open_readonly

_REPARSE_POINT = 0x400


def _strict_canonical_db_match(candidate: Path, expected: Path) -> bool:
    """Return True only when ``candidate`` is the exact non-aliased on-disk canonical DB path."""
    try:
        if os.path.islink(candidate) or os.path.islink(expected):
            return False
        if not (os.path.lexists(candidate) and os.path.lexists(expected)):
            return False
        if not os.path.samefile(candidate, expected):
            return False
        if os.path.realpath(candidate) != os.path.realpath(expected):
            return False
        if not os.path.samefile(candidate.parent, expected.parent):
            return False
        if candidate.name != expected.name:
            return False
        norm_cand = os.path.normcase(os.path.abspath(candidate))
        norm_exp = os.path.normcase(os.path.abspath(expected))
        if norm_cand != norm_exp:
            # Reject directory symlinks or Windows junctions aliasing the store directory.
            if os.path.islink(candidate.parent) or os.path.islink(candidate.parent.parent):
                return False
            if os.name == "nt":
                for p in (candidate, candidate.parent, candidate.parent.parent):
                    if getattr(os.lstat(p), "st_file_attributes", 0) & _REPARSE_POINT:
                        return False
        return True
    except OSError:
        return False


def _resolve_epoch_from_root_or_dir(epoch_root: object, *, sch_ver: int) -> int:
    if epoch_root is None:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "cannot resolve restore_epoch without on-disk store root")
    if hasattr(epoch_root, "restore_epoch_path") or isinstance(epoch_root, Path):
        return read_restore_epoch(epoch_root, schema_version=sch_ver)  # type: ignore[arg-type]
    raise BrainError(ErrorCode.REVISION_CONFLICT, "cannot resolve restore_epoch from invalid store root")


def resolve_canonical_live_store_db(
    store: object,
    *,
    expected_store_db: Path | None = None,
) -> tuple[Path, int | None]:
    """Validate caller ``store`` without querying it and return ``(canon_db, explicit_schema_version)``."""
    explicit_ver: int | None = None
    if isinstance(store, sqlite3.Connection):
        if store.in_transaction:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "store connection has uncommitted transaction")
        main_file = ""
        for _seq, name, filename in store.execute("PRAGMA database_list").fetchall():
            if str(name) == "main" and isinstance(filename, str):
                main_file = filename
                break
        if not main_file:
            raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store connection must target live on-disk brain.db")
        cand_path = Path(main_file)
        if expected_store_db is not None:
            if not _strict_canonical_db_match(cand_path, expected_store_db):
                raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store connection does not target live brain.db")
            canon_db = Path(os.path.realpath(expected_store_db))
        else:
            if os.path.islink(cand_path):
                raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store connection targets a symlinked brain.db")
            canon_db = Path(os.path.realpath(cand_path))
    elif isinstance(store, Path):
        if expected_store_db is not None:
            if not _strict_canonical_db_match(store, expected_store_db):
                raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store path does not target live brain.db")
            canon_db = Path(os.path.realpath(expected_store_db))
        else:
            if os.path.islink(store):
                raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store path targets a symlinked brain.db")
            canon_db = Path(os.path.realpath(store))
    else:
        root = getattr(store, "root", None)
        store_db_path = getattr(root, "store_db", None)
        if not isinstance(store_db_path, Path):
            raise BrainError(ErrorCode.INVALID_INPUT, "store must expose root.store_db, Path, or Connection")
        if expected_store_db is not None:
            if not _strict_canonical_db_match(store_db_path, expected_store_db):
                raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store object does not target live brain.db")
            canon_db = Path(os.path.realpath(expected_store_db))
        else:
            if os.path.islink(store_db_path):
                raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store object targets a symlinked brain.db")
            canon_db = Path(os.path.realpath(store_db_path))
        ver = getattr(store, "schema_version", None)
        explicit_ver = int(ver) if ver is not None else 13
    return canon_db, explicit_ver


def extract_live_store_snapshot_from_conn(
    conn: sqlite3.Connection,
    *,
    expected_store_id: str,
    epoch_root: object,
    explicit_ver: int | None = None,
) -> tuple[int, tuple[SkillRef, ...], dict[SkillRef, tuple[str, tuple[str, ...]]]]:
    """Read live epoch + 100% skill snapshot via ``main.*``-qualified queries on ``conn``."""
    has_meta = conn.execute("SELECT 1 FROM main.sqlite_master WHERE type = 'table' AND name = 'meta'").fetchone()
    if has_meta is None:
        raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store missing meta table")
    sid_row = conn.execute("SELECT value FROM main.meta WHERE key = 'store_id'").fetchone()
    if sid_row is None or str(sid_row[0]) != expected_store_id:
        raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store_id mismatch")
    sch_ver = explicit_ver
    if sch_ver is None:
        ver_row = conn.execute("SELECT value FROM main.meta WHERE key = 'schema_version'").fetchone()
        sch_ver = int(str(ver_row[0])) if ver_row is not None else 13
    live_epoch = _resolve_epoch_from_root_or_dir(epoch_root, sch_ver=sch_ver)
    has_tbl = conn.execute(
        "SELECT 1 FROM main.sqlite_master WHERE type = 'table' AND name = 'skill_revisions'"
    ).fetchone()
    if has_tbl is None:
        return live_epoch, (), {}
    rows = conn.execute(
        "SELECT skill_id, revision_epoch, revision, digest, l1_ref, resources_json FROM main.skill_revisions "
        "ORDER BY skill_id, revision_epoch, revision, digest"
    ).fetchall()
    refs: list[SkillRef] = []
    details: dict[SkillRef, tuple[str, tuple[str, ...]]] = {}
    for r in rows:
        ref = SkillRef(
            skill_id=str(r[0]),
            revision_epoch=int(str(r[1])),
            revision=int(str(r[2])),
            digest=str(r[3]),
        )
        res_digests = tuple(
            str(item.get("digest", ""))
            for item in json.loads(str(r[5]))
            if isinstance(item, dict) and item.get("digest")
        )
        refs.append(ref)
        details[ref] = (str(r[4]), res_digests)
    return live_epoch, tuple(refs), details


def read_live_store_snapshot_details(
    store: object,
    *,
    expected_store_id: str,
    expected_store_db: Path | None = None,
    expected_root: object = None,
) -> tuple[int, tuple[SkillRef, ...], dict[SkillRef, tuple[str, tuple[str, ...]]]]:
    """Read live main-store epoch & 100% skill snapshot strictly from the canonical on-disk ``brain.db``."""
    canon_db, explicit_ver = resolve_canonical_live_store_db(store, expected_store_db=expected_store_db)
    epoch_root = expected_root if expected_root is not None else canon_db.parent
    conn = open_readonly(canon_db)
    try:
        return extract_live_store_snapshot_from_conn(
            conn,
            expected_store_id=expected_store_id,
            epoch_root=epoch_root,
            explicit_ver=explicit_ver,
        )
    finally:
        conn.close()


@contextmanager
def hold_live_store_snapshot_lock(canon_db: Path) -> Iterator[sqlite3.Connection]:
    """Acquire and hold a SQLite ``BEGIN IMMEDIATE`` snapshot lock on canonical ``brain.db`` across commit."""
    real_db = Path(os.path.realpath(canon_db))
    if not os.path.lexists(real_db):
        raise BrainError(ErrorCode.IDENTITY_MISMATCH, "canonical live brain.db does not exist")
    conn = sqlite3.connect(f"{real_db.absolute().as_uri()}?mode=rw", uri=True, isolation_level=None)
    try:
        conn.execute("PRAGMA busy_timeout=100")
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if "locked" in msg or "busy" in msg:
                raise BrainError(
                    ErrorCode.REVISION_CONFLICT,
                    "live brain.db is locked by concurrent write transaction",
                ) from exc
            raise
        yield conn
    finally:
        try:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        conn.close()
