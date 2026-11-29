"""Windows DACL verification and legacy v2 full-revert helpers for rollback recovery."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import (
    ApplyJournal,
    FileJournalEntry,
    FileJournalPhase,
    FileOriginalState,
    JournalDirection,
    ManagedFormat,
)
from superbrain.ports.os import OsAdapters, PhysicalFsPort, PhysicalObjectId
from superbrain.ports.proposals import ProposalStorePort

__all__ = [
    "acl_matches_moved_backup",
    "applied_entries_map",
    "entry_bak_path",
    "is_legacy_full_revert",
    "plan_applied_rb_entry",
    "reconcile_unrecorded_backups",
    "verify_entry_base_acl",
    "verify_planned_applied_rb_bak",
    "verify_published_rollback_entry",
]


def acl_matches_moved_backup(actual: str | None, expected: str | None) -> bool:
    """Compare live ``bak`` ACL right after atomic rename (allowing NTFS inherited-to-protected materialization)."""
    if actual == expected:
        return True
    if actual is None or expected is None:
        return False
    if ";ID;" in expected and not expected.startswith(("D:P", "D:PAI")) and actual.startswith("D:P"):
        materialized = expected.replace("D:AI", "D:P", 1).replace("D:(", "D:P(", 1).replace(";ID;", ";;")
        return materialized == actual
    return False


def applied_entries_map(
    proposals: ProposalStorePort,
    proposal_id: str,
) -> Mapping[tuple[str, str], FileJournalEntry] | None:
    """Return latest forward-apply entries keyed by ``(target_root, normalized_rel_path)``, or ``None``."""
    try:
        applied_j = proposals.find_latest_apply_journal(proposal_id)
    except BrainError:
        return None
    mapping: dict[tuple[str, str], FileJournalEntry] = {}
    for ae in applied_j.files:
        mapping[(ae.target_root, ae.normalized_rel_path)] = ae
        if not ae.target_root:
            mapping.setdefault(("", ae.normalized_rel_path), ae)
    return mapping


def is_legacy_full_revert(
    entry: FileJournalEntry,
    applied_map: Mapping[tuple[str, str], FileJournalEntry] | None,
) -> bool:
    """Return ``True`` when a legacy ``fa5571d`` entry without ``base_acl`` is unambiguously a full revert or delete."""
    if not entry.replacement_staging_path:
        return True
    if entry.managed_format is ManagedFormat.RAW:
        return True
    if applied_map is None:
        return False
    ae = applied_map.get((entry.target_root, entry.normalized_rel_path)) or applied_map.get(
        ("", entry.normalized_rel_path)
    )
    if ae is None or ae.original is not FileOriginalState.PRESENT:
        return False
    return (
        entry.original_digest is not None
        and entry.original_physical_id is not None
        and entry.original_digest == ae.replacement_digest
        and entry.original_physical_id == ae.replacement_physical_id
        and entry.replacement_digest == ae.original_digest
        and entry.replacement_acl == ae.original_acl
    )


def verify_entry_base_acl(
    os_: OsAdapters,
    entry: FileJournalEntry,
    tgt: Path,
    *,
    allow_legacy_missing_base_acl: bool = False,
) -> None:
    """Verify live target DACL against ``entry.base_acl`` and reject legacy slice entries missing ``base_acl``."""
    if not entry.replacement_staging_path:
        return
    if entry.base_acl is not None:
        if os_.permissions.file_acl(tgt) != entry.base_acl:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "target ACL changed since rollback plan")
        return
    if (
        entry.legacy_missing_base_acl
        and not allow_legacy_missing_base_acl
        and _platform_uses_acl(os_, Path(entry.target_root))
    ):
        raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "missing base_acl on Windows rollback")


def verify_published_rollback_entry(
    os_: OsAdapters,
    entry: FileJournalEntry,
    tgt: Path,
    curr_id: PhysicalObjectId | None,
) -> None:
    """Verify ``REPLACEMENT_PUBLISHED`` applied-rollback identity, digest, and live DACL match."""
    from superbrain.application._review_apply_ops import file_digest

    if (
        not entry.replacement_staging_path
        or curr_id is None
        or curr_id.token() != entry.replacement_physical_id
        or file_digest(tgt) != entry.replacement_digest
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict")
    actual_acl = os_.permissions.file_acl(tgt)
    if actual_acl is not None and entry.replacement_acl is None and entry.legacy_missing_replacement_acl:
        raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "missing replacement_acl on Windows rollback")
    if actual_acl != entry.replacement_acl:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "rollback target ACL changed")


def verify_planned_applied_rb_bak(
    os_: OsAdapters,
    entry: FileJournalEntry,
    bak: Path,
    tgt: Path,
    *,
    phys: PhysicalFsPort,
    allow_legacy_missing_base_acl: bool = False,
) -> tuple[bool, str | None, ErrorCode]:
    """Verify unhardened ``PLANNED`` backup DACL before ``secure_file(bak)``; revert ``bak -> tgt`` on failure."""
    from superbrain.application._review_apply_ops import publish_no_replace

    err_code = ErrorCode.REVISION_CONFLICT
    if entry.base_acl is not None:
        try:
            ok = acl_matches_moved_backup(os_.permissions.file_acl(bak), entry.base_acl)
        except BrainError as exc:
            ok = False
            err_code = exc.code
    elif entry.legacy_missing_base_acl and entry.replacement_staging_path and not allow_legacy_missing_base_acl:
        try:
            uses_acl = _platform_uses_acl(os_, Path(entry.target_root))
        except BrainError as exc:
            ok = False
            err_code = exc.code
        else:
            if not uses_acl:
                return True, str(bak), err_code
            ok = False
            err_code = ErrorCode.INSECURE_PERMISSIONS
    else:
        return True, str(bak), err_code

    if ok:
        return True, str(bak), err_code
    try:
        bak_was_hardened = not os_.permissions.object_problems(bak)
    except BrainError:
        bak_was_hardened = False
    try:
        publish_no_replace(os_, bak, tgt)
    except (FileExistsError, OSError, BrainError):
        pass
    else:
        if bak_was_hardened:
            restore_acl = entry.base_acl if entry.base_acl is not None else entry.original_acl
            try:
                os_.permissions.restore_file_mode(tgt, entry.original_mode)
                os_.permissions.restore_file_acl(tgt, restore_acl)
            except BrainError:
                pass
    kept = str(bak) if phys.stat_physical_identity(bak) is not None else None
    return False, kept, err_code


def reconcile_unrecorded_backups(
    journal: ApplyJournal,
    entries: Sequence[FileJournalEntry],
    os_: OsAdapters,
) -> list[FileJournalEntry]:
    """Record verified backups present on disk onto ``entries`` before transitioning to ``RECOVERY_REQUIRED``."""
    from superbrain.application._review_apply_ops import (
        require_physical_fs,
        verify_backup_file,
        with_journal_entry,
    )

    phys = require_physical_fs(os_)
    out = list(entries)
    prefix = "rb-bak-" if journal.direction is JournalDirection.ROLLBACK else "bak-"
    for idx, entry in enumerate(out):
        if entry.backup_path is not None or entry.phase is not FileJournalPhase.PLANNED:
            continue
        if journal.direction is JournalDirection.APPLY and entry.original is not FileOriginalState.PRESENT:
            continue
        staging = (
            Path(entry.replacement_staging_path).parent
            if entry.replacement_staging_path
            else Path(journal.staging_dir)
        )
        candidate = staging / f"{prefix}{idx}"
        bak_id = phys.stat_physical_identity(candidate)
        if (
            bak_id is not None
            and not bak_id.is_link
            and not bak_id.is_dir
            and verify_backup_file(
                candidate,
                os_,
                expected_digest=entry.original_digest,
                expected_physical_id=entry.original_physical_id,
            )
        ):
            out[idx] = with_journal_entry(entry, backup_path=str(candidate))
    return out


def entry_bak_path(entry: FileJournalEntry, idx: int, journal_staging_dir: str) -> Path:
    """Resolve the deterministic backup path ``rb-bak-{idx}`` for an applied-rollback journal entry."""
    entry_staging = (
        Path(entry.replacement_staging_path).parent
        if entry.replacement_staging_path
        else Path(journal_staging_dir)
    )
    return Path(entry.backup_path) if entry.backup_path is not None else (entry_staging / f"rb-bak-{idx}")


def plan_applied_rb_entry(
    entry: FileJournalEntry,
    idx: int,
    journal_staging_dir: str,
    os_: OsAdapters,
    phys: PhysicalFsPort,
    *,
    allow_legacy_missing_base_acl: bool = False,
) -> tuple[str, Path]:
    """Read-only resume planner for a single ``ROLLING_BACK`` entry (never mutates target or backup)."""
    from superbrain.application._review_apply_ops import (
        file_digest,
        target_path,
        verify_backup_file,
        verify_target,
    )

    root = Path(entry.target_root)
    tgt = target_path(root, entry.normalized_rel_path)
    p_id, curr_id, p_existed = verify_target(root, entry.normalized_rel_path, os_)
    if entry.parent_physical_id is not None and (not p_existed or p_id.token() != entry.parent_physical_id):
        raise BrainError(ErrorCode.UNSAFE_PATH, "rollback parent identity changed")

    bak = entry_bak_path(entry, idx, journal_staging_dir)

    if entry.phase is FileJournalPhase.REPLACEMENT_PUBLISHED:
        verify_published_rollback_entry(os_, entry, tgt, curr_id)
        return "done", bak
    if entry.phase is FileJournalPhase.DELETED:
        if entry.replacement_staging_path or curr_id is not None:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict")
        return "done", bak

    if (
        entry.phase in (FileJournalPhase.PLANNED, FileJournalPhase.ORIGINAL_MOVED)
        and entry.replacement_staging_path
        and curr_id is not None
        and not curr_id.is_link
        and not curr_id.is_dir
        and entry.replacement_physical_id is not None
        and curr_id.token() == entry.replacement_physical_id
        and file_digest(tgt) == entry.replacement_digest
        and verify_backup_file(
            bak, os_, expected_digest=entry.original_digest, expected_physical_id=entry.original_physical_id
        )
    ):
        return "mark_published", bak

    if entry.replacement_staging_path:
        staged = Path(entry.replacement_staging_path)
        if not verify_backup_file(
            staged,
            os_,
            expected_digest=entry.replacement_digest,
            expected_physical_id=entry.replacement_physical_id,
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict")

    if entry.phase is FileJournalPhase.PLANNED:
        if curr_id is not None:
            if curr_id.token() != entry.original_physical_id or file_digest(tgt) != entry.original_digest:
                raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict")
            verify_entry_base_acl(
                os_, entry, tgt, allow_legacy_missing_base_acl=allow_legacy_missing_base_acl
            )
            return "move_and_publish", bak
        if verify_backup_file(
            bak, os_, expected_digest=entry.original_digest, expected_physical_id=entry.original_physical_id
        ):
            return "publish_only", bak
        raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict")

    if entry.phase is FileJournalPhase.ORIGINAL_MOVED:
        if curr_id is not None or not verify_backup_file(
            bak, os_, expected_digest=entry.original_digest, expected_physical_id=entry.original_physical_id
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict")
        return "publish_only", bak

    raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict")


def _platform_uses_acl(os_: OsAdapters, root: Path) -> bool:
    from superbrain.application._review_apply_ops import platform_uses_acl

    return platform_uses_acl(os_, root)
