"""Windows DACL verification and legacy v2 full-revert helpers for rollback recovery."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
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
    "finish_interrupted_hardened_bak_revert",
    "is_legacy_full_revert",
    "plan_applied_rb_entry",
    "reconcile_unrecorded_backups",
    "stat_bak_kept",
    "verify_applied_rb_executor_entry",
    "verify_entry_base_acl",
    "verify_mark_published_executor_target",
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


def stat_bak_kept(phys: PhysicalFsPort, bak: Path) -> str | None:
    try:
        return str(bak) if phys.stat_physical_identity(bak) is not None else None
    except (BrainError, OSError):
        return None


def finish_interrupted_hardened_bak_revert(
    os_: OsAdapters,
    entry: FileJournalEntry,
    phys: PhysicalFsPort,
) -> tuple[FileJournalEntry, bool]:
    """Complete pre-staging permission restore if crash hit right after returning hardened ``rb-bak-*``."""
    if entry.phase not in (FileJournalPhase.PLANNED, FileJournalPhase.CONFLICT) or entry.backup_path is None:
        return entry, False
    from superbrain.application._review_apply_ops import file_digest, target_path, with_journal_entry

    bak = Path(entry.backup_path)
    if phys.stat_physical_identity(bak) is not None:
        return entry, False
    tgt = target_path(Path(entry.target_root), entry.normalized_rel_path)
    curr_id = phys.stat_physical_identity(tgt)
    if (
        curr_id is None
        or curr_id.is_link
        or curr_id.is_dir
        or entry.original_physical_id is None
        or curr_id.token() != entry.original_physical_id
        or file_digest(tgt) != entry.original_digest
        or os_.permissions.object_problems(tgt)
    ):
        return entry, False
    restore_acl = entry.base_acl if entry.base_acl is not None else entry.original_acl
    os_.permissions.restore_file_mode(tgt, entry.original_mode)
    os_.permissions.restore_file_acl(tgt, restore_acl)
    return with_journal_entry(entry, phase=FileJournalPhase.CONFLICT, backup_path=None), True


def verify_planned_applied_rb_bak(
    os_: OsAdapters,
    entry: FileJournalEntry,
    bak: Path,
    tgt: Path,
    *,
    phys: PhysicalFsPort,
    allow_legacy_missing_base_acl: bool = False,
    before_hardened_revert_fn: Callable[[], None] | None = None,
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
    except BrainError as exc:
        return False, stat_bak_kept(phys, bak), exc.code
    if bak_was_hardened and before_hardened_revert_fn is not None:
        before_hardened_revert_fn()
    try:
        publish_no_replace(os_, bak, tgt)
    except (FileExistsError, OSError, BrainError):
        return False, stat_bak_kept(phys, bak), err_code
    if bak_was_hardened:
        restore_acl = entry.base_acl if entry.base_acl is not None else entry.original_acl
        try:
            os_.permissions.restore_file_mode(tgt, entry.original_mode)
            os_.permissions.restore_file_acl(tgt, restore_acl)
        except BrainError as exc:
            try:
                publish_no_replace(os_, tgt, bak)
            except (FileExistsError, OSError, BrainError):
                pass
            fallback = str(bak) if before_hardened_revert_fn is not None else entry.backup_path
            kept = stat_bak_kept(phys, bak) or fallback
            return False, kept, exc.code
    return False, stat_bak_kept(phys, bak), err_code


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
    allowed_phases = (FileJournalPhase.PLANNED, FileJournalPhase.ORIGINAL_MOVED, FileJournalPhase.CONFLICT)
    for idx, entry in enumerate(out):
        if journal.direction is JournalDirection.ROLLBACK:
            try:
                fixed, changed = finish_interrupted_hardened_bak_revert(os_, entry, phys)
            except (BrainError, OSError):
                changed = False
            else:
                if changed:
                    out[idx] = fixed
                    continue
        if entry.backup_path is not None or entry.phase not in allowed_phases:
            continue
        if journal.direction is JournalDirection.APPLY and entry.original is not FileOriginalState.PRESENT:
            continue
        staging = (
            Path(entry.replacement_staging_path).parent
            if entry.replacement_staging_path
            else Path(journal.staging_dir)
        )
        candidate = staging / f"{prefix}{idx}"
        try:
            bak_id = phys.stat_physical_identity(candidate)
            verified = (
                bak_id is not None
                and not bak_id.is_link
                and not bak_id.is_dir
                and verify_backup_file(
                    candidate,
                    os_,
                    expected_digest=entry.original_digest,
                    expected_physical_id=entry.original_physical_id,
                )
            )
        except (BrainError, OSError):
            continue
        if verified:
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


def verify_mark_published_executor_target(
    os_: OsAdapters,
    entry: FileJournalEntry,
    tgt: Path,
    bak: Path,
    *,
    curr_id: PhysicalObjectId | None,
) -> None:
    """Pin target physical identity, replacement digest, and ``rb-bak-*`` right before permission restore."""
    from superbrain.application._review_apply_ops import file_digest, verify_backup_file

    if (
        not entry.replacement_staging_path
        or curr_id is None
        or curr_id.is_link
        or curr_id.is_dir
        or entry.replacement_physical_id is None
        or curr_id.token() != entry.replacement_physical_id
        or file_digest(tgt) != entry.replacement_digest
        or not verify_backup_file(
            bak,
            os_,
            expected_digest=entry.original_digest,
            expected_physical_id=entry.original_physical_id,
        )
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "published rollback target changed after planning")


def verify_applied_rb_executor_entry(
    os_: OsAdapters,
    entry: FileJournalEntry,
    *,
    action: str,
    root: Path,
    tgt: Path,
    bak: Path,
    curr_id: PhysicalObjectId | None,
    allow_legacy_full: bool,
) -> None:
    """Re-verify every planned asset immediately before executor mutates target or backup."""
    from superbrain.application._review_apply_ops import file_digest, verify_backup_file

    if entry.replacement_staging_path and action in ("move_and_publish", "publish_only"):
        if not verify_backup_file(
            Path(entry.replacement_staging_path),
            os_,
            expected_digest=entry.replacement_digest,
            expected_physical_id=entry.replacement_physical_id,
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "rollback replacement staging changed after planning")

    if action == "move_and_publish":
        if (
            curr_id is None
            or curr_id.is_link
            or curr_id.is_dir
            or entry.original_physical_id is None
            or curr_id.token() != entry.original_physical_id
            or file_digest(tgt) != entry.original_digest
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "rollback target changed after planning")
        verify_entry_base_acl(os_, entry, tgt, allow_legacy_missing_base_acl=allow_legacy_full)
    elif action == "publish_only":
        if curr_id is not None or not verify_backup_file(
            bak,
            os_,
            expected_digest=entry.original_digest,
            expected_physical_id=entry.original_physical_id,
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "rollback backup changed after planning")
        if (
            entry.phase is FileJournalPhase.ORIGINAL_MOVED
            and entry.legacy_missing_base_acl
            and entry.base_acl is None
            and entry.replacement_staging_path
            and not allow_legacy_full
            and _platform_uses_acl(os_, root)
        ):
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "missing base_acl on Windows rollback")
    elif action == "mark_published":
        verify_mark_published_executor_target(os_, entry, tgt, bak, curr_id=curr_id)
        if (
            entry.legacy_missing_base_acl
            and entry.base_acl is None
            and not allow_legacy_full
            and _platform_uses_acl(os_, root)
        ):
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "missing base_acl on Windows rollback")
