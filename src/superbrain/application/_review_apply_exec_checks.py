"""Post-mutation and post-harden executor re-verification helpers for apply/rollback recovery."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Sequence
from pathlib import Path

from superbrain.application._review_apply_acl import verified_bak_kept, verify_mark_published_executor_target
from superbrain.application._review_apply_ops import (
    file_digest,
    mark_recovery_required_state,
    platform_uses_acl,
    publish_no_replace,
    require_physical_fs,
    verify_active_grant,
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
    "resolve_entry_staging_dir",
    "reverify_after_harden_for_publish",
    "reverify_before_rb_bak_revert",
    "reverify_continue_published_after_harden",
    "reverify_interrupted_rb_after_mutation",
    "reverify_interrupted_rb_replacement_before_hold",
    "reverify_mark_published_after_harden",
    "revert_planned_applied_rb_bak",
    "target_matches_restored_perms",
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


def target_matches_restored_perms(
    os_: OsAdapters,
    tgt: Path,
    entry: FileJournalEntry,
) -> bool:
    """Return ``True`` when ``tgt`` already matches the pre-staging mode and ACL recorded on ``entry``."""
    expected_acl = entry.base_acl if entry.base_acl is not None else entry.original_acl
    mode_ok = entry.original_mode is None or os_.permissions.file_mode(tgt) == entry.original_mode
    acl_ok = expected_acl is None or os_.permissions.file_acl(tgt) == expected_acl
    if not (mode_ok and acl_ok):
        return False
    if entry.original_mode is None and expected_acl is None:
        return not os_.permissions.object_problems(tgt)
    return True


def resolve_entry_staging_dir(
    entry: FileJournalEntry,
    *,
    entries: Sequence[FileJournalEntry],
    journal_staging_dir: str,
    journal_id: str,
    os_: OsAdapters,
    owner_id: str | None = None,
    data_root: Path | None = None,
) -> Path:
    """Resolve per-volume staging directory for ``entry`` (handling delete-only cross-volume entries)."""
    if entry.replacement_staging_path:
        return Path(entry.replacement_staging_path).parent
    if entry.backup_path:
        return Path(entry.backup_path).parent
    for sibling in entries:
        if sibling.target_root != entry.target_root:
            continue
        if sibling.replacement_staging_path:
            return Path(sibling.replacement_staging_path).parent
        if sibling.backup_path:
            return Path(sibling.backup_path).parent
    phys = require_physical_fs(os_)
    entry_root = Path(entry.target_root)
    j_staging = Path(journal_staging_dir)
    try:
        if phys.same_volume(entry_root, j_staging):
            return j_staging
    except (BrainError, OSError):
        pass
    if data_root is not None:
        try:
            if phys.same_volume(entry_root, data_root):
                return data_root / "apply_staging" / journal_id
        except (BrainError, OSError):
            pass
    if owner_id is not None:
        tag = hashlib.sha256(owner_id.encode("utf-8")).hexdigest()[:12]
        return entry_root.parent / f".ensemble-brain-apply-{tag}" / journal_id
    return j_staging


def reverify_before_rb_bak_revert(
    os_: OsAdapters,
    authority: ApplyAuthorityPort,
    *,
    grant_id: str,
    check_q25_fn: Callable[[Path, str], str] | None,
    entry: FileJournalEntry,
    root: Path,
    tgt: Path,
    bak: Path,
    expect_empty_target: bool,
) -> None:
    """Re-check grant, Q25, parent pin, and target/backup state right before reverting ``bak <-> tgt``."""
    verify_active_grant(authority, grant_id)
    if check_q25_fn is not None:
        check_q25_fn(root, entry.normalized_rel_path)
    _, curr_id, _ = verify_target_and_parent(
        root,
        entry.normalized_rel_path,
        os_,
        expected_parent_id=entry.parent_physical_id,
        parent_err_msg="rollback parent identity changed",
    )
    if expect_empty_target:
        if curr_id is not None:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "target appeared before hardened revert")
        if not verify_backup_file(
            bak,
            os_,
            expected_digest=entry.original_digest,
            expected_physical_id=entry.original_physical_id,
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "rollback backup changed before hardened revert")
    elif (
        curr_id is None
        or curr_id.is_link
        or curr_id.is_dir
        or entry.original_physical_id is None
        or curr_id.token() != entry.original_physical_id
        or file_digest(tgt) != entry.original_digest
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "reverted target changed before compensating move")


def reverify_interrupted_rb_replacement_before_hold(
    os_: OsAdapters,
    entry: FileJournalEntry,
    *,
    root: Path,
    tgt: Path,
    bak_path: Path | None,
) -> None:
    """Re-verify replacement target, parent pin, and original backup before moving ``tgt -> rb-hold-*``."""
    _, curr_id, _ = verify_target_and_parent(
        root,
        entry.normalized_rel_path,
        os_,
        expected_parent_id=entry.parent_physical_id,
        allow_missing_parent=True,
        parent_err_code=ErrorCode.REVISION_CONFLICT,
        parent_err_msg="target parent identity changed",
    )
    if (
        curr_id is None
        or curr_id.is_link
        or curr_id.is_dir
        or entry.replacement_physical_id is None
        or curr_id.token() != entry.replacement_physical_id
        or file_digest(tgt) != entry.replacement_digest
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "replacement target changed before hold")
    if bak_path is not None and not verify_backup_file(
        bak_path,
        os_,
        expected_digest=entry.original_digest,
        expected_physical_id=entry.original_physical_id,
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "rollback backup changed before hold")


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
    data_root: Path | None = None,
) -> None:
    """Restore checkout permissions after interrupted hardened revert, clean up verified hardlink, and close journal."""
    restore_acl = entry.base_acl if entry.base_acl is not None else entry.original_acl
    if not target_matches_restored_perms(os_, tgt, entry):
        os_.permissions.restore_file_mode(tgt, entry.original_mode)
        os_.permissions.restore_file_acl(tgt, restore_acl)
    try:
        os_.paths.reject_links(bak)
        bak_id = phys.stat_physical_identity(bak)
    except (BrainError, OSError) as err:
        mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT, backup_path=None)
        mark_recovery_required_state(
            proposals, authority, journal, mut_entries, done_utc, os_=os_, data_root=data_root
        )
        raise BrainError(ErrorCode.REVISION_CONFLICT, "leftover rollback backup unsafe before unlink") from err
    if bak_id is not None:
        try:
            _, tgt_id, _ = verify_target_and_parent(
                root,
                entry.normalized_rel_path,
                os_,
                expected_parent_id=entry.parent_physical_id,
            )
            tgt_ok = (
                tgt_id is not None
                and not tgt_id.is_link
                and not tgt_id.is_dir
                and entry.original_physical_id is not None
                and tgt_id.token() == entry.original_physical_id
                and file_digest(tgt) == entry.original_digest
            )
            bak_ok = (
                not bak_id.is_link
                and not bak_id.is_dir
                and verify_backup_file(
                    bak,
                    os_,
                    expected_digest=entry.original_digest,
                    expected_physical_id=entry.original_physical_id,
                )
            )
        except (BrainError, OSError):
            tgt_ok = False
            bak_ok = False
        if not (tgt_ok and bak_ok):
            mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT, backup_path=None)
            mark_recovery_required_state(
                proposals, authority, journal, mut_entries, done_utc, os_=os_, data_root=data_root
            )
            raise BrainError(ErrorCode.REVISION_CONFLICT, "leftover rollback backup changed before unlink")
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
    mark_recovery_required_state(
        proposals, authority, journal, mut_entries, done_utc, os_=os_, data_root=data_root
    )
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
    data_root: Path | None = None,
) -> FileJournalPhase:
    """Re-verify assets post-harden, publish staged replacement (or delete), and restore target permissions."""

    def _fail_conflict() -> None:
        bak_kept = entry.backup_path if entry.backup_path is not None else verified_bak_kept(os_, phys, entry, bak)
        mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT, backup_path=bak_kept)
        mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc, os_=os_, data_root=data_root)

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


def _verified_target_after_revert(
    os_: OsAdapters,
    phys: PhysicalFsPort,
    entry: FileJournalEntry,
    tgt: Path,
) -> bool:
    os_.paths.reject_links(tgt)
    tgt_id = phys.stat_physical_identity(tgt)
    if tgt_id is None:
        return False
    return (
        not tgt_id.is_link
        and not tgt_id.is_dir
        and entry.original_physical_id is not None
        and tgt_id.token() == entry.original_physical_id
        and file_digest(tgt) == entry.original_digest
    )


def revert_planned_applied_rb_bak(
    os_: OsAdapters,
    entry: FileJournalEntry,
    bak: Path,
    tgt: Path,
    *,
    phys: PhysicalFsPort,
    err_code: ErrorCode,
    before_hardened_revert_fn: Callable[[], None] | None,
    reverify_before_revert_fn: Callable[[], None] | None,
    reverify_before_compensate_fn: Callable[[], None] | None,
) -> tuple[bool, str | None, ErrorCode, bool]:
    """Revert unhardened/hardened ``PLANNED`` backup to checkout on ACL drift with post-intent re-checks."""
    try:
        bak_was_hardened = not os_.permissions.object_problems(bak)
    except BrainError as exc:
        return False, verified_bak_kept(os_, phys, entry, bak), exc.code, True
    if bak_was_hardened and before_hardened_revert_fn is not None:
        before_hardened_revert_fn()
    if reverify_before_revert_fn is not None:
        try:
            reverify_before_revert_fn()
        except BrainError as exc:
            return False, verified_bak_kept(os_, phys, entry, bak), exc.code, True
    try:
        publish_no_replace(os_, bak, tgt)
    except (FileExistsError, OSError, BrainError) as pub_exc:
        if bak_was_hardened:
            code = pub_exc.code if isinstance(pub_exc, BrainError) else ErrorCode.IO_ERROR
            try:
                tgt_reverted = _verified_target_after_revert(os_, phys, entry, tgt)
            except (BrainError, OSError):
                return False, str(bak), code, False
            if tgt_reverted:
                return False, str(bak), code, False
        return False, verified_bak_kept(os_, phys, entry, bak), err_code, True
    if bak_was_hardened:
        root = Path(entry.target_root)
        try:
            _, curr_id, _ = verify_target_and_parent(
                root, entry.normalized_rel_path, os_, expected_parent_id=entry.parent_physical_id
            )
            tgt_valid = (
                curr_id is not None
                and not curr_id.is_link
                and not curr_id.is_dir
                and entry.original_physical_id is not None
                and curr_id.token() == entry.original_physical_id
                and file_digest(tgt) == entry.original_digest
            )
        except (BrainError, OSError) as ver_exc:
            code = ver_exc.code if isinstance(ver_exc, BrainError) else ErrorCode.IO_ERROR
            if isinstance(ver_exc, BrainError) and ver_exc.code in (
                ErrorCode.UNSAFE_PATH,
                ErrorCode.INSECURE_PERMISSIONS,
            ):
                return False, verified_bak_kept(os_, phys, entry, bak), code, True
            return False, str(bak), code, False
        if not tgt_valid:
            return False, verified_bak_kept(os_, phys, entry, bak), ErrorCode.REVISION_CONFLICT, True
        restore_acl = entry.base_acl if entry.base_acl is not None else entry.original_acl
        try:
            os_.permissions.restore_file_mode(tgt, entry.original_mode)
            os_.permissions.restore_file_acl(tgt, restore_acl)
        except BrainError as exc:
            can_compensate = False
            try:
                if reverify_before_compensate_fn is not None:
                    reverify_before_compensate_fn()
                _, curr_id, _ = verify_target_and_parent(
                    root, entry.normalized_rel_path, os_, expected_parent_id=entry.parent_physical_id
                )
                can_compensate = (
                    curr_id is not None
                    and not curr_id.is_link
                    and not curr_id.is_dir
                    and entry.original_physical_id is not None
                    and curr_id.token() == entry.original_physical_id
                    and file_digest(tgt) == entry.original_digest
                )
            except (BrainError, OSError):
                can_compensate = False
            if can_compensate:
                try:
                    publish_no_replace(os_, tgt, bak)
                except (FileExistsError, OSError, BrainError):
                    pass
            try:
                tgt_gone = phys.stat_physical_identity(tgt) is None
            except (BrainError, OSError):
                tgt_gone = False
            if verified_bak_kept(os_, phys, entry, bak) == str(bak) and tgt_gone:
                return False, str(bak), exc.code, True
            return False, str(bak), exc.code, False
    return False, verified_bak_kept(os_, phys, entry, bak), err_code, True
