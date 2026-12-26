"""Post-mutation and post-harden executor re-verification helpers for apply/rollback recovery."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from superbrain.application._review_apply_acl import (
    is_perm_restore_drift_error,
    restore_pinned_target_permissions,
    verified_bak_kept,
    verify_mark_published_executor_target,
)
from superbrain.application._review_apply_ops import (
    BackupInspectionIoError,
    file_digest,
    mark_recovery_required_state,
    publish_no_replace,
    verify_active_grant,
    verify_backup_file,
    verify_target,
    with_journal_entry,
)
from superbrain.application._review_apply_revert import (
    execute_finish_hardened_revert,
    resolve_entry_staging_dir,
    revert_planned_applied_rb_bak,
    target_matches_restored_perms,
)
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import (
    ApplyJournal,
    FileJournalEntry,
    FileJournalPhase,
    FileOriginalState,
)
from superbrain.ports.os import OsAdapters, PermissionProbe, PhysicalFsPort, PhysicalObjectId
from superbrain.ports.proposals import ApplyAuthorityPort, ProposalStorePort

__all__ = [
    "execute_finish_hardened_revert",
    "is_perm_restore_drift_error",
    "publish_and_verify_rb_target",
    "resolve_entry_staging_dir",
    "restore_pinned_target_permissions",
    "restore_rollback_permissions",
    "reverify_after_harden_for_publish",
    "reverify_before_move_revert",
    "reverify_before_rb_bak_revert",
    "reverify_continue_published_after_harden",
    "reverify_interrupted_rb_after_mutation",
    "reverify_interrupted_rb_replacement_before_hold",
    "reverify_mark_published_after_harden",
    "revert_planned_applied_rb_bak",
    "target_matches_restored_perms",
    "verify_and_restore_interrupted_target",
    "verify_restored_interrupted_target",
    "verify_target_and_parent",
]


def _check_authority_and_q25(
    authority: ApplyAuthorityPort | None,
    grant_id: str | None,
    check_q25_fn: Callable[[Path, str], str] | None,
    root: Path,
    rel_path: str,
) -> None:
    if authority is not None and grant_id is not None:
        verify_active_grant(authority, grant_id)
    if check_q25_fn is not None:
        check_q25_fn(root, rel_path)


def reverify_before_move_revert(
    os_: OsAdapters,
    authority: ApplyAuthorityPort | None,
    *,
    grant_id: str | None,
    check_q25_fn: Callable[[Path, str], str] | None,
    entry: FileJournalEntry,
    root: Path,
    bak: Path,
) -> None:
    """Re-verify authority, Q25, parent pin, and ``bak`` link safety before compensating revert."""
    _check_authority_and_q25(authority, grant_id, check_q25_fn, root, entry.normalized_rel_path)
    verify_target_and_parent(
        root, entry.normalized_rel_path, os_, expected_parent_id=entry.parent_physical_id
    )
    os_.paths.reject_links(bak)


def require_replaceable(tgt: Path, os_: OsAdapters) -> None:
    """Refuse a file whose backup could not be secured, before anything is moved: it stays where the user has it."""
    if not isinstance(os_.permissions, PermissionProbe):
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "permission guard cannot tell what it may secure")
    if not os_.permissions.can_secure(tgt):
        raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "insecure permissions")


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
    authority: ApplyAuthorityPort | None = None,
    grant_id: str | None = None,
    check_q25_fn: Callable[[Path, str], str] | None = None,
) -> None:
    """Re-verify authority, Q25, target, parent directory, and hardened backup right after ``secure_file(bak)``."""
    _check_authority_and_q25(authority, grant_id, check_q25_fn, root, entry.normalized_rel_path)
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
    authority: ApplyAuthorityPort | None = None,
    grant_id: str | None = None,
    check_q25_fn: Callable[[Path, str], str] | None = None,
) -> PhysicalObjectId:
    """Re-verify authority, Q25, empty target, parent pin, backup, and staged replacement before publish/delete."""
    _check_authority_and_q25(authority, grant_id, check_q25_fn, root, entry.normalized_rel_path)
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
        propagate_io_error=True,
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "backup changed after hardening")
    if entry.replacement_staging_path and not verify_backup_file(
        Path(entry.replacement_staging_path),
        os_,
        expected_digest=entry.replacement_digest,
        expected_physical_id=entry.replacement_physical_id,
        propagate_io_error=True,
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
    authority: ApplyAuthorityPort | None = None,
    grant_id: str | None = None,
    check_q25_fn: Callable[[Path, str], str] | None = None,
) -> None:
    """Re-verify authority, Q25, target absence, parent pin, backup, and hold file after an intervening mutation."""
    _check_authority_and_q25(authority, grant_id, check_q25_fn, root, entry.normalized_rel_path)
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
        propagate_io_error=True,
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "rollback backup changed after mutation")
    if require_hold and (
        hold_path is None
        or not verify_backup_file(
            hold_path,
            os_,
            expected_digest=entry.replacement_digest,
            expected_physical_id=entry.replacement_physical_id,
            propagate_io_error=True,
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
    authority: ApplyAuthorityPort | None = None,
    grant_id: str | None = None,
    check_q25_fn: Callable[[Path, str], str] | None = None,
) -> None:
    """Re-verify authority, Q25, published target, parent pin, and backup after ``secure_file(bak)`` on resume."""
    _check_authority_and_q25(authority, grant_id, check_q25_fn, root, entry.normalized_rel_path)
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
        propagate_io_error=True,
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "backup changed after hardening")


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
    _check_authority_and_q25(authority, grant_id, check_q25_fn, root, entry.normalized_rel_path)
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
            propagate_io_error=True,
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
    authority: ApplyAuthorityPort | None = None,
    grant_id: str | None = None,
    check_q25_fn: Callable[[Path, str], str] | None = None,
) -> None:
    """Re-verify authority, Q25, replacement target, parent pin, and original backup before moving to hold."""
    _check_authority_and_q25(authority, grant_id, check_q25_fn, root, entry.normalized_rel_path)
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
        propagate_io_error=True,
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "rollback backup changed before hold")


def restore_rollback_permissions(
    os_: OsAdapters, tgt: Path, entry: FileJournalEntry, *, verified_id: str | None = None
) -> None:
    """Restore POSIX mode and Windows DACL (when specified) using handle pinning after publishing rollback bytes."""
    restore_pinned_target_permissions(
        os_,
        tgt,
        mode=entry.original_mode,
        acl=entry.replacement_acl,
        expected_physical_id=verified_id or entry.replacement_physical_id,
        expected_parent_id=entry.parent_physical_id,
    )


def verify_restored_interrupted_target(
    os_: OsAdapters,
    phys: PhysicalFsPort,
    entry: FileJournalEntry,
    *,
    root: Path,
    tgt: Path,
    authority: ApplyAuthorityPort | None,
    grant_id: str | None,
    check_q25_fn: Callable[[Path, str], str] | None,
) -> PhysicalObjectId:
    """Verify active authority, Q25, parent pin, physical identity, and digest after atomic restore."""
    _check_authority_and_q25(authority, grant_id, check_q25_fn, root, entry.normalized_rel_path)
    _, restored_id, _ = verify_target_and_parent(
        root,
        entry.normalized_rel_path,
        os_,
        expected_parent_id=entry.parent_physical_id,
        allow_missing_parent=False,
        parent_err_code=ErrorCode.REVISION_CONFLICT,
        parent_err_msg="restored target parent changed after publication",
    )
    if (
        restored_id is None
        or restored_id.is_link
        or restored_id.is_dir
        or (entry.original_physical_id is not None and restored_id.token() != entry.original_physical_id)
        or file_digest(tgt) != entry.original_digest
    ):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "restored target verification failed")
    return restored_id


def verify_and_restore_interrupted_target(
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
    bak_path: Path | None,
    done_utc: str,
    grant_id: str | None,
    check_q25_fn: Callable[[Path, str], str] | None,
) -> None:
    """Verify restored target authority/pin/digest then apply handle-pinned permissions; fail closed on drift."""

    def _mark_conflict() -> None:
        kept = (
            verified_bak_kept(os_, phys, entry, bak_path, propagate_io_error=True)
            if bak_path is not None
            else None
        )
        mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT, backup_path=kept)
        mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc, os_=os_)

    try:
        restored_id = verify_restored_interrupted_target(
            os_, phys, entry, root=root, tgt=tgt, authority=authority, grant_id=grant_id, check_q25_fn=check_q25_fn,
        )
    except BrainError as err:
        if isinstance(err, BackupInspectionIoError):
            raise
        _mark_conflict()
        raise
    # A transient permission-restore failure after verified publish stays resumable; drift fails closed.
    try:
        restore_pinned_target_permissions(
            os_,
            tgt,
            mode=entry.original_mode,
            acl=entry.original_acl,
            expected_physical_id=restored_id.token(),
            expected_parent_id=entry.parent_physical_id,
        )
    except BrainError as err:
        if is_perm_restore_drift_error(err):
            _mark_conflict()
        raise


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
    grant_id: str | None = None,
    check_q25_fn: Callable[[Path, str], str] | None = None,
) -> FileJournalPhase:
    """Re-verify authority and assets, publish staged replacement (or delete), and restore target permissions."""

    def _fail_conflict() -> None:
        bak_check = Path(entry.backup_path) if entry.backup_path is not None else bak
        bak_kept = verified_bak_kept(os_, phys, entry, bak_check, propagate_io_error=True)
        mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT, backup_path=bak_kept)
        mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc, os_=os_, data_root=data_root)

    try:
        reverify_after_harden_for_publish(
            os_,
            entry,
            root=root,
            bak=bak,
            require_bak=True,
            authority=authority,
            grant_id=grant_id,
            check_q25_fn=check_q25_fn,
        )
    except BrainError as err:
        if isinstance(err, BackupInspectionIoError):
            raise
        _fail_conflict()
        raise

    if not entry.replacement_staging_path:
        return FileJournalPhase.DELETED

    try:
        publish_no_replace(os_, Path(entry.replacement_staging_path), tgt)
    except FileExistsError as err:
        _fail_conflict()
        raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict") from err

    try:
        _check_authority_and_q25(authority, grant_id, check_q25_fn, root, entry.normalized_rel_path)
        _, pub_id, _ = verify_target_and_parent(
            root,
            entry.normalized_rel_path,
            os_,
            expected_parent_id=entry.parent_physical_id,
            allow_missing_parent=False,
            parent_err_code=ErrorCode.REVISION_CONFLICT,
            parent_err_msg="published rollback parent changed",
        )
        if (
            pub_id is None
            or pub_id.is_link
            or pub_id.is_dir
            or (entry.replacement_physical_id is not None and pub_id.token() != entry.replacement_physical_id)
            or file_digest(tgt) != entry.replacement_digest
        ):
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "published rollback verification failed")
    except BrainError as err:
        if isinstance(err, BackupInspectionIoError):
            raise
        _fail_conflict()
        raise
    # A transient permission-restore failure after verified publish stays resumable in ROLLING_BACK;
    # identity/parent drift during pinned restore fails closed.
    try:
        restore_rollback_permissions(os_, tgt, entry, verified_id=pub_id.token())
    except BrainError as err:
        if is_perm_restore_drift_error(err):
            _fail_conflict()
        raise
    return FileJournalPhase.REPLACEMENT_PUBLISHED
