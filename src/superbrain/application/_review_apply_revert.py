"""Hardened-revert, permission-match, and per-volume staging resolution helpers for ``ReviewApplyService``."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Sequence
from pathlib import Path

from superbrain.application._review_apply_acl import verified_bak_kept
from superbrain.application._review_apply_ops import (
    BackupInspectionIoError,
    file_digest,
    mark_recovery_required_state,
    platform_uses_acl,
    publish_no_replace,
    require_physical_fs,
    save_rolling_back_journal,
    target_path,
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
    JournalDirection,
)
from superbrain.ports.os import OsAdapters, PhysicalFsPort
from superbrain.ports.proposals import ApplyAuthorityPort, ProposalStorePort

__all__ = [
    "execute_finish_hardened_revert",
    "guard_planned_rb_publish_only",
    "keep_existing_backup_path",
    "resolve_entry_staging_dir",
    "revert_planned_applied_rb_bak",
    "target_matches_restored_perms",
]


def guard_planned_rb_publish_only(
    proposals: ProposalStorePort,
    authority: ApplyAuthorityPort,
    os_: OsAdapters,
    phys: PhysicalFsPort,
    *,
    journal: ApplyJournal,
    mut_entries: list[FileJournalEntry],
    idx: int,
    root: Path,
    tgt: Path,
    bak: Path,
    grant_id: str,
    allow_legacy_full: bool,
    done_utc_fn: Callable[[], str],
    check_q25_fn: Callable[[Path, str], str] | None,
    data_root: Path | None,
) -> tuple[ApplyJournal, FileJournalEntry]:
    """Verify unhardened ``PLANNED`` backup DACL before hardening; persist ``ORIGINAL_MOVED`` or close safely."""
    from functools import partial

    from superbrain.application._review_apply_acl import verify_planned_applied_rb_bak
    from superbrain.application._review_apply_exec_checks import reverify_before_rb_bak_revert

    entry = mut_entries[idx]

    def _persist_intent() -> None:
        nonlocal journal
        mut_entries[idx] = with_journal_entry(entry, backup_path=str(bak))
        journal = save_rolling_back_journal(proposals, journal, mut_entries, done_utc_fn())

    def _reverify_auth() -> None:
        verify_active_grant(authority, grant_id)
        if check_q25_fn is not None:
            check_q25_fn(root, entry.normalized_rel_path)

    ok, bak_kept, err_code, close_to_recovery = verify_planned_applied_rb_bak(
        os_, entry, bak, tgt, phys=phys,
        allow_legacy_missing_base_acl=allow_legacy_full,
        before_hardened_revert_fn=_persist_intent,
        reverify_before_revert_fn=partial(
            reverify_before_rb_bak_revert,
            os_, authority, grant_id=grant_id, check_q25_fn=check_q25_fn,
            entry=entry, root=root, tgt=tgt, bak=bak, expect_empty_target=True,
        ),
        reverify_before_compensate_fn=partial(
            reverify_before_rb_bak_revert,
            os_, authority, grant_id=grant_id, check_q25_fn=check_q25_fn,
            entry=entry, root=root, tgt=tgt, bak=bak, expect_empty_target=False,
        ),
        reverify_authority_fn=_reverify_auth,
    )
    if not ok:
        if not close_to_recovery:
            raise BrainError(err_code, "rollback backup recovery interrupted")
        mut_entries[idx] = with_journal_entry(mut_entries[idx], phase=FileJournalPhase.CONFLICT, backup_path=bak_kept)
        mark_recovery_required_state(
            proposals, authority, journal, mut_entries, done_utc_fn(), os_=os_, data_root=data_root
        )
        if err_code is ErrorCode.INSECURE_PERMISSIONS and entry.legacy_missing_base_acl:
            raise BrainError(err_code, "missing base_acl on Windows rollback")
        if err_code is not ErrorCode.REVISION_CONFLICT:
            raise BrainError(err_code, "rollback backup recovery failed")
        raise BrainError(ErrorCode.REVISION_CONFLICT, "target ACL changed since rollback plan")
    mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.ORIGINAL_MOVED, backup_path=str(bak))
    return save_rolling_back_journal(proposals, journal, mut_entries, done_utc_fn()), mut_entries[idx]


def keep_existing_backup_path(
    journal: ApplyJournal,
    entry: FileJournalEntry,
    os_: OsAdapters,
    phys: PhysicalFsPort,
) -> str | None:
    """Validate an existing ``entry.backup_path`` across phases before persisting ``RECOVERY_REQUIRED``."""
    if entry.backup_path is None or entry.phase is FileJournalPhase.RESTORED:
        return None
    bak = Path(entry.backup_path)
    valid_bak = verified_bak_kept(os_, phys, entry, bak, propagate_io_error=True)
    if valid_bak is not None:
        return valid_bak
    if (
        journal.direction is JournalDirection.APPLY
        and entry.phase is FileJournalPhase.CONFLICT
        and entry.original is FileOriginalState.PRESENT
        and entry.original_physical_id is not None
    ):
        try:
            os_.paths.reject_links(bak)
            bak_id = phys.stat_physical_identity(bak)
            tgt = target_path(Path(entry.target_root), entry.normalized_rel_path)
            tgt_id = phys.stat_physical_identity(tgt)
        except (BrainError, OSError):
            return None
        if (
            bak_id is not None
            and not bak_id.is_link
            and not bak_id.is_dir
            and bak_id.token() == entry.original_physical_id
            and tgt_id is not None
        ):
            return str(bak)
    if journal.direction is JournalDirection.ROLLBACK and entry.phase is FileJournalPhase.PLANNED:
        try:
            bak_id = phys.stat_physical_identity(bak)
        except OSError as err:
            raise BackupInspectionIoError(f"cannot stat rollback backup {bak}: {err}") from err
        if bak_id is None:
            if not bak.parent.exists():
                raise BackupInspectionIoError(f"rollback backup staging directory missing: {bak.parent}")
            os_.paths.reject_links(bak.parent)
            os_.publisher.sync_directory(bak.parent)
    return None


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


def _check_same_volume(phys: PhysicalFsPort, anchor: Path, candidate: Path) -> bool:
    try:
        return phys.same_volume(anchor, candidate)
    except BrainError:
        raise
    except OSError as err:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, f"cannot verify volume for {candidate}: {err}") from err


def _require_same_volume(phys: PhysicalFsPort, anchor: Path, candidate: Path) -> Path:
    if not _check_same_volume(phys, anchor, candidate):
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, f"staging directory {candidate} is not on target volume")
    return candidate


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
    """Resolve per-volume staging directory for ``entry`` pinned to its actual physical target volume."""
    phys = require_physical_fs(os_)
    entry_root = Path(entry.target_root)
    anchor = target_path(entry_root, entry.normalized_rel_path)
    j_staging = Path(journal_staging_dir)

    if entry.replacement_staging_path:
        return _require_same_volume(phys, anchor, Path(entry.replacement_staging_path).parent)
    if entry.backup_path:
        return _require_same_volume(phys, anchor, Path(entry.backup_path).parent)
    for sibling in entries:
        if sibling.target_root != entry.target_root:
            continue
        sib_path = sibling.replacement_staging_path or sibling.backup_path
        if sib_path:
            sib_parent = Path(sib_path).parent
            if _check_same_volume(phys, anchor, sib_parent):
                return sib_parent

    if data_root is not None:
        if _check_same_volume(phys, anchor, data_root):
            base = _require_same_volume(phys, anchor, data_root / "apply_staging")
            return _require_same_volume(phys, anchor, base / journal_id)
        if owner_id is not None:
            tag = hashlib.sha256(owner_id.encode("utf-8")).hexdigest()[:12]
            base = _require_same_volume(phys, anchor, entry_root.parent / f".ensemble-brain-apply-{tag}")
            return _require_same_volume(phys, anchor, base / journal_id)
    elif owner_id is not None:
        tag = hashlib.sha256(owner_id.encode("utf-8")).hexdigest()[:12]
        cand = entry_root.parent / f".ensemble-brain-apply-{tag}" / journal_id
        if cand.exists() and _check_same_volume(phys, anchor, cand.parent) and _check_same_volume(phys, anchor, cand):
            return cand

    if _check_same_volume(phys, anchor, j_staging):
        return j_staging
    if owner_id is not None:
        tag = hashlib.sha256(owner_id.encode("utf-8")).hexdigest()[:12]
        base = _require_same_volume(phys, anchor, entry_root.parent / f".ensemble-brain-apply-{tag}")
        return _require_same_volume(phys, anchor, base / journal_id)
    raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, f"staging directory {j_staging} is not on target volume")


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
    grant_id: str | None = None,
    check_q25_fn: Callable[[Path, str], str] | None = None,
) -> None:
    """Restore checkout permissions after interrupted hardened revert, clean up verified hardlink, and close journal."""

    def _check_authority() -> None:
        if grant_id is not None:
            verify_active_grant(authority, grant_id)
        if check_q25_fn is not None:
            check_q25_fn(root, entry.normalized_rel_path)

    restore_acl = entry.base_acl if entry.base_acl is not None else entry.original_acl
    if not target_matches_restored_perms(os_, tgt, entry):
        _check_authority()
        os_.permissions.restore_file_mode(tgt, entry.original_mode)
        os_.permissions.restore_file_acl(tgt, restore_acl)
    try:
        os_.paths.reject_links(bak)
        bak_id = phys.stat_physical_identity(bak)
    except BrainError as err:
        if err.code is ErrorCode.IO_ERROR:
            raise BackupInspectionIoError(str(err)) from err
        mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT, backup_path=None)
        mark_recovery_required_state(
            proposals, authority, journal, mut_entries, done_utc, os_=os_, data_root=data_root
        )
        raise BrainError(ErrorCode.REVISION_CONFLICT, "leftover rollback backup unsafe before unlink") from err
    except OSError as err:
        raise BackupInspectionIoError(f"cannot stat rollback backup {bak}: {err}") from err
    if bak_id is not None:
        try:
            p_id, tgt_id, p_existed = verify_target(root, entry.normalized_rel_path, os_)
            if entry.parent_physical_id is not None and (not p_existed or p_id.token() != entry.parent_physical_id):
                raise BrainError(ErrorCode.UNSAFE_PATH, "target parent identity changed")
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
                    propagate_io_error=True,
                )
            )
        except BrainError as err:
            if isinstance(err, BackupInspectionIoError):
                raise
            tgt_ok = False
            bak_ok = False
        except OSError as err:
            raise BackupInspectionIoError(f"cannot read rollback backup {bak}: {err}") from err
        if not (tgt_ok and bak_ok):
            mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT, backup_path=None)
            mark_recovery_required_state(
                proposals, authority, journal, mut_entries, done_utc, os_=os_, data_root=data_root
            )
            raise BrainError(ErrorCode.REVISION_CONFLICT, "leftover rollback backup changed before unlink")
        _check_authority()
        try:
            os.unlink(bak)
        except FileNotFoundError:
            pass
        except OSError as err:
            raise BackupInspectionIoError(f"cannot unlink leftover backup {bak}: {err}") from err
    if not bak.parent.exists():
        raise BackupInspectionIoError(f"rollback backup staging directory missing: {bak.parent}")
    os_.paths.reject_links(bak.parent)
    os_.publisher.sync_directory(bak.parent)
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
    reverify_authority_fn: Callable[[], None] | None = None,
) -> tuple[bool, str | None, ErrorCode, bool]:
    """Revert unhardened/hardened ``PLANNED`` backup to checkout on ACL drift with post-intent re-checks."""
    try:
        bak_was_hardened = not os_.permissions.object_problems(bak)
    except BrainError as exc:
        return False, verified_bak_kept(os_, phys, entry, bak, propagate_io_error=True), exc.code, True
    if bak_was_hardened and before_hardened_revert_fn is not None:
        before_hardened_revert_fn()
    if reverify_before_revert_fn is not None:
        try:
            reverify_before_revert_fn()
        except BrainError as exc:
            return False, verified_bak_kept(os_, phys, entry, bak, propagate_io_error=True), exc.code, True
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
        return False, verified_bak_kept(os_, phys, entry, bak, propagate_io_error=True), err_code, True
    if bak_was_hardened:
        root = Path(entry.target_root)
        try:
            p_id, curr_id, p_existed = verify_target(root, entry.normalized_rel_path, os_)
            if entry.parent_physical_id is not None and (not p_existed or p_id.token() != entry.parent_physical_id):
                raise BrainError(ErrorCode.UNSAFE_PATH, "target parent identity changed")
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
                return False, verified_bak_kept(os_, phys, entry, bak, propagate_io_error=True), code, True
            return False, str(bak), code, False
        if not tgt_valid:
            kept = verified_bak_kept(os_, phys, entry, bak, propagate_io_error=True)
            return False, kept, ErrorCode.REVISION_CONFLICT, True
        if reverify_authority_fn is not None:
            try:
                reverify_authority_fn()
            except BrainError as auth_exc:
                return False, str(bak), auth_exc.code, False
        restore_acl = entry.base_acl if entry.base_acl is not None else entry.original_acl
        try:
            os_.permissions.restore_file_mode(tgt, entry.original_mode)
            os_.permissions.restore_file_acl(tgt, restore_acl)
        except BrainError as exc:
            can_compensate = False
            try:
                if reverify_before_compensate_fn is not None:
                    reverify_before_compensate_fn()
                p_id2, curr_id, p_existed2 = verify_target(root, entry.normalized_rel_path, os_)
                if entry.parent_physical_id is not None and (
                    not p_existed2 or p_id2.token() != entry.parent_physical_id
                ):
                    raise BrainError(ErrorCode.UNSAFE_PATH, "target parent identity changed")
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
            if verified_bak_kept(os_, phys, entry, bak, propagate_io_error=True) == str(bak) and tgt_gone:
                return False, str(bak), exc.code, True
            return False, str(bak), exc.code, False
    return False, verified_bak_kept(os_, phys, entry, bak, propagate_io_error=True), err_code, True
