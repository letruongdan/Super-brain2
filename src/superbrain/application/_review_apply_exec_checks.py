"""Post-mutation and post-harden executor re-verification helpers for apply/rollback recovery."""

from __future__ import annotations

import os
from pathlib import Path

from superbrain.application._review_apply_acl import verified_bak_kept, verify_mark_published_executor_target
from superbrain.application._review_apply_ops import (
    file_digest,
    mark_recovery_required_state,
    platform_uses_acl,
    publish_no_replace,
    verify_backup_file,
    verify_target,
    with_journal_entry,
)
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import (
    ApplyJournal,
    FileJournalEntry,
    FileJournalPhase,
    FileOriginalState,
)
from superbrain.ports.os import OsAdapters, PhysicalFsPort, PhysicalObjectId
from superbrain.ports.proposals import ApplyAuthorityPort, ProposalStorePort

__all__ = [
    "execute_finish_hardened_revert",
    "publish_and_verify_rb_target",
    "reverify_after_harden_for_publish",
    "reverify_continue_published_after_harden",
    "reverify_interrupted_rb_after_mutation",
    "reverify_mark_published_after_harden",
    "verify_target_and_parent",
]


def verify_target_and_parent(
    root: Path,
    rel_path: str,
    os_: OsAdapters,
    *,
    expected_parent_id: str | None,
    allow_missing_parent: bool = False,
    parent_err_code: ErrorCode = ErrorCode.UNSAFE_PATH,
    parent_err_msg: str = "target parent identity changed",
) -> tuple[PhysicalObjectId, PhysicalObjectId | None, bool]:
    """Verify target path safety and enforce pinned ``parent_physical_id``."""
    p_id, curr_id, p_existed = verify_target(root, rel_path, os_, allow_missing_parent=allow_missing_parent)
    if expected_parent_id is not None and (not p_existed or p_id.token() != expected_parent_id):
        raise BrainError(parent_err_code, parent_err_msg)
    return p_id, curr_id, p_existed


def reverify_mark_published_after_harden(
    os_: OsAdapters,
    entry: FileJournalEntry,
    *,
    root: Path,
    tgt: Path,
    bak: Path,
) -> None:
    """Re-verify target, parent directory, and hardened backup right after ``secure_file(bak)``."""
    _, curr_id_after, _ = verify_target_and_parent(
        root,
        entry.normalized_rel_path,
        os_,
        expected_parent_id=entry.parent_physical_id,
        parent_err_msg="rollback parent identity changed",
    )
    verify_mark_published_executor_target(os_, entry, tgt, bak, curr_id=curr_id_after)


def reverify_after_harden_for_publish(
    os_: OsAdapters,
    entry: FileJournalEntry,
    *,
    root: Path,
    bak: Path,
    require_bak: bool = True,
    allow_missing_parent: bool = False,
) -> PhysicalObjectId:
    """Re-verify empty target, parent pin, backup, and replacement staging before publish or delete."""
    p_id, curr_id, _ = verify_target_and_parent(
        root,
        entry.normalized_rel_path,
        os_,
        expected_parent_id=entry.parent_physical_id,
        allow_missing_parent=allow_missing_parent,
    )
    if curr_id is not None:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "target reappeared before publish")
    if require_bak and not verify_backup_file(
        bak,
        os_,
        expected_digest=entry.original_digest,
        expected_physical_id=entry.original_physical_id,
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "backup changed after hardening")
    if entry.replacement_staging_path and not verify_backup_file(
        Path(entry.replacement_staging_path),
        os_,
        expected_digest=entry.replacement_digest,
        expected_physical_id=entry.replacement_physical_id,
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "staged replacement changed before publish")
    return p_id


def reverify_interrupted_rb_after_mutation(
    os_: OsAdapters,
    entry: FileJournalEntry,
    *,
    root: Path,
    bak_path: Path | None,
    hold_path: Path | None,
    require_hold: bool,
) -> None:
    """Re-verify target absence, parent pin, backup, and hold file after an intervening mutation."""
    _, curr_id, _ = verify_target_and_parent(
        root,
        entry.normalized_rel_path,
        os_,
        expected_parent_id=entry.parent_physical_id,
        allow_missing_parent=True,
        parent_err_code=ErrorCode.REVISION_CONFLICT,
        parent_err_msg="target parent identity changed",
    )
    if curr_id is not None:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "target reappeared after mutation")
    if bak_path is not None and not verify_backup_file(
        bak_path,
        os_,
        expected_digest=entry.original_digest,
        expected_physical_id=entry.original_physical_id,
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "rollback backup changed after mutation")
    if require_hold and (
        hold_path is None
        or not verify_backup_file(
            hold_path,
            os_,
            expected_digest=entry.replacement_digest,
            expected_physical_id=entry.replacement_physical_id,
        )
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "rollback hold file changed after mutation")


def reverify_continue_published_after_harden(
    os_: OsAdapters,
    entry: FileJournalEntry,
    *,
    root: Path,
    tgt: Path,
    bak: Path,
) -> None:
    """Re-verify published target, parent pin, and backup after ``secure_file(bak)`` on apply resume."""
    _, curr_id, _ = verify_target_and_parent(
        root,
        entry.normalized_rel_path,
        os_,
        expected_parent_id=entry.parent_physical_id,
        allow_missing_parent=True,
    )
    if (
        curr_id is None
        or curr_id.is_link
        or curr_id.is_dir
        or (entry.replacement_physical_id is not None and curr_id.token() != entry.replacement_physical_id)
        or file_digest(tgt) != entry.replacement_digest
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "published target changed after hardening")
    if entry.original is FileOriginalState.PRESENT and not verify_backup_file(
        bak,
        os_,
        expected_digest=entry.original_digest,
        expected_physical_id=entry.original_physical_id,
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "backup changed after hardening")


def execute_finish_hardened_revert(
    proposals: ProposalStorePort,
    authority: ApplyAuthorityPort,
    os_: OsAdapters,
    phys: PhysicalFsPort,
    *,
    journal: ApplyJournal,
    mut_entries: list[FileJournalEntry],
    idx: int,
    entry: FileJournalEntry,
    root: Path,
    tgt: Path,
    bak: Path,
    done_utc: str,
    allow_legacy_full: bool,
) -> None:
    """Restore checkout permissions after interrupted hardened revert, clean up hardlink, and close journal."""
    restore_acl = entry.base_acl if entry.base_acl is not None else entry.original_acl
    os_.permissions.restore_file_mode(tgt, entry.original_mode)
    os_.permissions.restore_file_acl(tgt, restore_acl)
    if phys.stat_physical_identity(bak) is not None:
        try:
            os.unlink(bak)
        except FileNotFoundError:
            pass
        except OSError as err:
            raise BrainError(ErrorCode.IO_ERROR, f"cannot unlink leftover backup {bak}: {err}") from err
        try:
            os_.publisher.sync_directory(bak.parent)
        except BrainError:
            pass
    mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT, backup_path=None)
    mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc, os_=os_)
    if (
        entry.legacy_missing_base_acl
        and entry.base_acl is None
        and entry.replacement_staging_path
        and not allow_legacy_full
        and platform_uses_acl(os_, root)
    ):
        raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "missing base_acl on Windows rollback")
    raise BrainError(ErrorCode.REVISION_CONFLICT, "target ACL changed since rollback plan")


def publish_and_verify_rb_target(
    proposals: ProposalStorePort,
    authority: ApplyAuthorityPort,
    os_: OsAdapters,
    phys: PhysicalFsPort,
    *,
    journal: ApplyJournal,
    mut_entries: list[FileJournalEntry],
    idx: int,
    entry: FileJournalEntry,
    root: Path,
    tgt: Path,
    bak: Path,
    done_utc: str,
) -> FileJournalPhase:
    """Re-verify assets post-harden, publish staged replacement (or delete), and restore target permissions."""

    def _fail_conflict() -> None:
        bak_kept = entry.backup_path if entry.backup_path is not None else verified_bak_kept(os_, phys, entry, bak)
        mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT, backup_path=bak_kept)
        mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc, os_=os_)

    try:
        reverify_after_harden_for_publish(os_, entry, root=root, bak=bak, require_bak=True)
    except BrainError:
        _fail_conflict()
        raise

    if not entry.replacement_staging_path:
        return FileJournalPhase.DELETED

    try:
        publish_no_replace(os_, Path(entry.replacement_staging_path), tgt)
    except FileExistsError as err:
        _fail_conflict()
        raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict") from err

    pub_id = phys.stat_physical_identity(tgt)
    if (
        pub_id is None
        or pub_id.is_link
        or pub_id.is_dir
        or (entry.replacement_physical_id is not None and pub_id.token() != entry.replacement_physical_id)
        or file_digest(tgt) != entry.replacement_digest
    ):
        _fail_conflict()
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "published rollback verification failed")
    os_.permissions.restore_file_mode(tgt, entry.original_mode)
    os_.permissions.restore_file_acl(tgt, entry.replacement_acl)
    return FileJournalPhase.REPLACEMENT_PUBLISHED
