"""Interrupted-turn rollback pre-verification and recovery execution for ``ReviewApplyService`` (I3-2, I3-3)."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from pathlib import Path

from superbrain.application._review_apply_acl import verified_bak_kept
from superbrain.application._review_apply_exec_checks import (
    reverify_before_move_revert,
    reverify_interrupted_rb_after_mutation,
    reverify_interrupted_rb_replacement_before_hold,
    verify_restored_interrupted_target,
)
from superbrain.application._review_apply_ops import (
    BackupInspectionIoError,
    file_digest,
    mark_recovery_required_state,
    publish_no_replace,
    require_physical_fs,
    save_rolling_back_journal,
    stat_backup_identity,
    target_path,
    verified_move_to_backup,
    verify_active_grant,
    verify_backup_file,
    verify_legacy_acls_present,
    verify_target,
    with_journal_entry,
)
from superbrain.core._kernel_approval import RecoveryScope
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.faults import crashpoint
from superbrain.core.proposals import (
    ApplyJournal,
    FileJournalEntry,
    FileJournalPhase,
    FileOriginalState,
    JournalDirection,
    ProposalStatus,
)
from superbrain.ports.os import OsAdapters, PhysicalFsPort
from superbrain.ports.proposals import ApplyAuthorityPort, ProposalStorePort

__all__ = ["execute_interrupted_rollback", "verify_settled_interrupted_hold"]


def _invalid(message: str = "invalid input") -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, message)


def _conflict(message: str = "revision conflict") -> BrainError:
    return BrainError(ErrorCode.REVISION_CONFLICT, message)


_save_rolling_back = save_rolling_back_journal


def verify_settled_interrupted_hold(
    entry: FileJournalEntry,
    idx: int,
    journal_staging_dir: str,
    os_: OsAdapters,
    phys: PhysicalFsPort,
) -> None:
    """Ensure ``rb-hold-{idx}`` of a settled ``RESTORED`` or ``DELETED`` entry remains verified."""
    entry_staging = (
        Path(entry.replacement_staging_path).parent
        if entry.replacement_staging_path
        else Path(journal_staging_dir)
    )
    hold_path = entry_staging / f"rb-hold-{idx}"
    try:
        os_.paths.reject_links(hold_path)
        hold_id = phys.stat_physical_identity(hold_path)
    except OSError as err:
        raise _conflict("rollback hold file unsafe") from err
    if hold_id is not None:
        if not verify_backup_file(
            hold_path,
            os_,
            expected_digest=entry.replacement_digest,
            expected_physical_id=entry.replacement_physical_id,
        ):
            raise _conflict("rollback hold file changed")
        return
    if entry.hold_required:
        raise _conflict("rollback hold file missing")
    if entry.phase is FileJournalPhase.RESTORED:
        if entry.untouched or (entry.backup_path is None and entry.replacement_physical_id is None):
            return
    elif not entry.replacement_staging_path or entry.replacement_physical_id is None:
        return
    if entry.legacy_missing_hold_required:
        raise _conflict("rollback hold file missing")
    if not entry.replacement_staging_path or not verify_backup_file(
        Path(entry.replacement_staging_path),
        os_,
        expected_digest=entry.replacement_digest,
        expected_physical_id=entry.replacement_physical_id,
    ):
        raise _conflict("rollback hold file missing")


def _plan_interrupted_entry(
    entry: FileJournalEntry, idx: int, journal_staging_dir: str, os_: OsAdapters, phys: PhysicalFsPort
) -> tuple[str, Path | None]:
    root = Path(entry.target_root)
    tgt = target_path(root, entry.normalized_rel_path)
    p_id, curr_id, p_existed = verify_target(root, entry.normalized_rel_path, os_, allow_missing_parent=True)
    if entry.parent_physical_id is not None and (not p_existed or p_id.token() != entry.parent_physical_id):
        raise _conflict("target parent identity changed")
    if entry.phase is FileJournalPhase.RESTORED:
        if (
            entry.original is not FileOriginalState.PRESENT
            or curr_id is None
            or curr_id.is_link
            or curr_id.is_dir
            or entry.original_physical_id is None
            or curr_id.token() != entry.original_physical_id
            or file_digest(tgt) != entry.original_digest
            or (entry.untouched and entry.backup_path is not None)
        ):
            raise _conflict()
        actual_acl = os_.permissions.file_acl(tgt)
        if entry.untouched:
            return "done", None
        if entry.legacy_missing_original_acl:
            if actual_acl is not None and entry.backup_path is not None:
                raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "missing original_acl on Windows rollback")
        elif (entry.original_acl is not None or entry.backup_path is not None) and actual_acl != entry.original_acl:
            raise _conflict("restored target ACL changed")
        verify_settled_interrupted_hold(entry, idx, journal_staging_dir, os_, phys)
        return "done", None
    if entry.phase is FileJournalPhase.DELETED:
        if entry.original is not FileOriginalState.ABSENT or curr_id is not None:
            raise _conflict()
        verify_settled_interrupted_hold(entry, idx, journal_staging_dir, os_, phys)
        return "done", None

    entry_staging = (
        Path(entry.replacement_staging_path).parent
        if entry.replacement_staging_path
        else Path(journal_staging_dir)
    )
    bak_path = Path(entry.backup_path) if entry.backup_path is not None else (entry_staging / f"bak-{idx}")
    hold_path = entry_staging / f"rb-hold-{idx}"

    if entry.phase is FileJournalPhase.PLANNED:
        if entry.original is FileOriginalState.PRESENT:
            if curr_id is not None:
                if (
                    curr_id.token() != entry.original_physical_id
                    or file_digest(tgt) != entry.original_digest
                    or stat_backup_identity(bak_path, os_, reject_links=False) is not None
                ):
                    raise _conflict()
                os_.permissions.file_acl(tgt)
                return "noop_untouched", None
            if verify_backup_file(
                bak_path,
                os_,
                expected_digest=entry.original_digest,
                expected_physical_id=entry.original_physical_id,
                propagate_io_error=True,
            ):
                return "restore_bak", bak_path
            raise _conflict()
        if curr_id is None:
            return "noop_deleted", None
        if curr_id.token() == entry.replacement_physical_id and file_digest(tgt) == entry.replacement_digest:
            return "hold_only", None
        raise _conflict()

    if entry.phase is FileJournalPhase.ORIGINAL_MOVED:
        if entry.original is not FileOriginalState.PRESENT or entry.backup_path is None:
            raise _conflict()
        if (
            curr_id is not None
            and not curr_id.is_link
            and not curr_id.is_dir
            and entry.original_physical_id is not None
            and curr_id.token() == entry.original_physical_id
            and file_digest(tgt) == entry.original_digest
            and stat_backup_identity(bak_path, os_, propagate_io_error=True, reject_links=False) is None
        ):
            return "noop_restored", None
        if not verify_backup_file(
            bak_path,
            os_,
            expected_digest=entry.original_digest,
            expected_physical_id=entry.original_physical_id,
            propagate_io_error=True,
        ):
            raise _conflict()
        if curr_id is None:
            return "restore_bak", bak_path
        if curr_id.token() == entry.replacement_physical_id and file_digest(tgt) == entry.replacement_digest:
            return "hold_then_restore", bak_path
        raise _conflict()

    if entry.phase is FileJournalPhase.REPLACEMENT_PUBLISHED:
        if curr_id is None and verify_backup_file(
            hold_path,
            os_,
            expected_digest=entry.replacement_digest,
            expected_physical_id=entry.replacement_physical_id,
            propagate_io_error=True,
        ):
            if entry.original is FileOriginalState.PRESENT:
                if entry.backup_path is None or not verify_backup_file(
                    bak_path,
                    os_,
                    expected_digest=entry.original_digest,
                    expected_physical_id=entry.original_physical_id,
                    propagate_io_error=True,
                ):
                    raise _conflict()
                return "restore_bak", bak_path
            return "noop_deleted", None
        if (
            entry.original is FileOriginalState.PRESENT
            and curr_id is not None
            and not curr_id.is_link
            and not curr_id.is_dir
            and entry.original_physical_id is not None
            and curr_id.token() == entry.original_physical_id
            and file_digest(tgt) == entry.original_digest
            and stat_backup_identity(bak_path, os_, propagate_io_error=True, reject_links=False) is None
            and verify_backup_file(
                hold_path,
                os_,
                expected_digest=entry.replacement_digest,
                expected_physical_id=entry.replacement_physical_id,
                propagate_io_error=True,
            )
        ):
            return "noop_restored", None
        if (
            curr_id is None
            or curr_id.token() != entry.replacement_physical_id
            or file_digest(tgt) != entry.replacement_digest
        ):
            raise _conflict()
        if entry.original is FileOriginalState.PRESENT:
            if entry.backup_path is None or not verify_backup_file(
                bak_path,
                os_,
                expected_digest=entry.original_digest,
                expected_physical_id=entry.original_physical_id,
                propagate_io_error=True,
            ):
                raise _conflict()
            return "hold_then_restore", bak_path
        return "hold_only", None

    raise _conflict()


def execute_interrupted_rollback(
    proposals: ProposalStorePort,
    authority: ApplyAuthorityPort,
    os_: OsAdapters,
    *,
    now_utc: str,
    done_utc_fn: Callable[[], str],
    journal_id: str,
    check_q25_fn: Callable[[Path, str], str] | None = None,
    emit_crashpoints: bool = False,
    allow_rollback_journal: bool = False,
) -> ApplyJournal:
    """Verify every required backup before touching file 1, then roll back interrupted apply in reverse order."""
    journal = proposals.get_journal(journal_id)
    allowed_dirs = (
        (JournalDirection.APPLY, JournalDirection.ROLLBACK)
        if allow_rollback_journal
        else (JournalDirection.APPLY,)
    )
    if journal.direction not in allowed_dirs or journal.status not in (
        ProposalStatus.APPLYING,
        ProposalStatus.PARTIALLY_APPLIED,
        ProposalStatus.ROLLING_BACK,
    ):
        raise _conflict()
    mut_entries = list(journal.files)
    try:
        grant = verify_active_grant(authority, journal.grant_id)
    except BrainError:
        mark_recovery_required_state(proposals, authority, journal, mut_entries, now_utc, os_=os_)
        raise
    if grant.recovery_scope not in (RecoveryScope.ROLLBACK, RecoveryScope.CONTINUE_OR_ROLLBACK):
        raise _invalid("recovery_grant scope does not allow rollback")

    phys = require_physical_fs(os_)
    planned_actions: list[tuple[str, Path | None]] = []
    for idx, entry in enumerate(mut_entries):
        try:
            if check_q25_fn is not None:
                check_q25_fn(Path(entry.target_root), entry.normalized_rel_path)
            planned_actions.append(_plan_interrupted_entry(entry, idx, journal.staging_dir, os_, phys))
        except BrainError as err:
            if isinstance(err, BackupInspectionIoError):
                raise
            mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT)
            mark_recovery_required_state(proposals, authority, journal, mut_entries, now_utc, os_=os_)
            raise

    verify_legacy_acls_present(
        proposals,
        authority,
        os_,
        journal,
        mut_entries,
        now_utc,
        [
            (idx, True)
            for idx, entry in enumerate(mut_entries)
            if planned_actions[idx][0] in ("restore_bak", "hold_then_restore", "noop_restored")
            or (entry.phase is FileJournalPhase.RESTORED and not entry.untouched and entry.backup_path is not None)
        ],
    )
    authority.open_turn_intent(
        journal_id=journal.journal_id, approval_id=grant.approval_id, direction=JournalDirection.ROLLBACK
    )
    if emit_crashpoints:
        crashpoint("rollback.before_first_move")

    for idx in range(len(mut_entries) - 1, -1, -1):
        entry = mut_entries[idx]
        action, bak_path = planned_actions[idx]
        if action == "done":
            continue
        root = Path(entry.target_root)
        tgt = target_path(root, entry.normalized_rel_path)
        entry_staging = (
            Path(entry.replacement_staging_path).parent
            if entry.replacement_staging_path
            else Path(journal.staging_dir)
        )
        chk_bak = Path(entry.backup_path) if entry.backup_path is not None else (entry_staging / f"bak-{idx}")
        hold_path = entry_staging / f"rb-hold-{idx}"
        try:
            verify_active_grant(authority, grant.grant_id)
            if check_q25_fn is not None:
                check_q25_fn(root, entry.normalized_rel_path)
            p_id, curr_id, p_existed = verify_target(root, entry.normalized_rel_path, os_, allow_missing_parent=True)
            if entry.parent_physical_id is not None and (not p_existed or p_id.token() != entry.parent_physical_id):
                raise _conflict("target parent identity changed")
            if action in ("noop_restored", "noop_untouched") and (
                curr_id is None
                or curr_id.is_link
                or curr_id.is_dir
                or entry.original_physical_id is None
                or curr_id.token() != entry.original_physical_id
                or file_digest(tgt) != entry.original_digest
                or stat_backup_identity(chk_bak, os_, reject_links=False) is not None
            ):
                raise _conflict("restored target changed after planning")
            if action == "noop_deleted" and curr_id is not None:
                raise _conflict("deleted target reappeared after planning")
            if action in ("noop_restored", "noop_deleted", "restore_bak") and (
                entry.phase is FileJournalPhase.REPLACEMENT_PUBLISHED
                and not verify_backup_file(
                    hold_path,
                    os_,
                    expected_digest=entry.replacement_digest,
                    expected_physical_id=entry.replacement_physical_id,
                )
            ):
                raise _conflict("rollback hold file changed after planning")
            if action in ("restore_bak", "hold_then_restore"):
                if bak_path is None or not verify_backup_file(
                    bak_path,
                    os_,
                    expected_digest=entry.original_digest,
                    expected_physical_id=entry.original_physical_id,
                    propagate_io_error=True,
                ):
                    raise _conflict("rollback backup changed after planning")
                if action == "restore_bak" and curr_id is not None:
                    raise _conflict("target reappeared after planning")
            if action in ("hold_then_restore", "hold_only") and (
                curr_id is None
                or curr_id.is_link
                or curr_id.is_dir
                or entry.replacement_physical_id is None
                or curr_id.token() != entry.replacement_physical_id
                or file_digest(tgt) != entry.replacement_digest
            ):
                raise _conflict("replacement target changed after planning")
        except BrainError as err:
            if isinstance(err, BackupInspectionIoError):
                raise
            mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT)
            mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc_fn(), os_=os_)
            raise

        needs_hold = (
            entry.hold_required
            or action in ("hold_then_restore", "hold_only")
            or entry.phase is FileJournalPhase.REPLACEMENT_PUBLISHED
        )
        if action in ("hold_then_restore", "hold_only"):
            if entry.phase is not FileJournalPhase.REPLACEMENT_PUBLISHED:
                mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.REPLACEMENT_PUBLISHED)
                entry = mut_entries[idx]
                journal = _save_rolling_back(proposals, journal, mut_entries, done_utc_fn())
                try:
                    reverify_interrupted_rb_replacement_before_hold(
                        os_,
                        entry,
                        root=root,
                        tgt=tgt,
                        bak_path=bak_path if action == "hold_then_restore" else None,
                        authority=authority,
                        grant_id=grant.grant_id,
                        check_q25_fn=check_q25_fn,
                    )
                except BrainError as err:
                    if isinstance(err, BackupInspectionIoError):
                        raise
                    mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT)
                    mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc_fn(), os_=os_)
                    raise
            holding = entry_staging / f"rb-hold-{idx}"
            ok, _ = verified_move_to_backup(
                os_,
                tgt=tgt,
                bak=holding,
                expected_digest=entry.replacement_digest,
                expected_physical_id=entry.replacement_physical_id,
                reverify_before_revert_fn=partial(
                    reverify_before_move_revert,
                    os_,
                    authority,
                    grant_id=grant.grant_id,
                    check_q25_fn=check_q25_fn,
                    entry=entry,
                    root=root,
                    bak=holding,
                ),
            )
            if not ok:
                mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT)
                mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc_fn(), os_=os_)
                raise _conflict()
            if emit_crashpoints:
                crashpoint("rollback.after_move_replacement")
            try:
                reverify_interrupted_rb_after_mutation(
                    os_,
                    entry,
                    root=root,
                    bak_path=bak_path if action == "hold_then_restore" else None,
                    hold_path=holding,
                    require_hold=True,
                    authority=authority,
                    grant_id=grant.grant_id,
                    check_q25_fn=check_q25_fn,
                )
            except BrainError as err:
                if isinstance(err, BackupInspectionIoError):
                    raise
                kept = (
                    verified_bak_kept(os_, phys, entry, chk_bak, propagate_io_error=True)
                    if entry.original is FileOriginalState.PRESENT
                    else None
                )
                mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT, backup_path=kept)
                mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc_fn(), os_=os_)
                raise

        if action in ("restore_bak", "hold_then_restore"):
            assert bak_path is not None
            if action == "restore_bak" and (
                entry.phase is FileJournalPhase.PLANNED or journal.status is not ProposalStatus.ROLLING_BACK
            ):
                if entry.phase is FileJournalPhase.PLANNED:
                    entry = with_journal_entry(entry, phase=FileJournalPhase.ORIGINAL_MOVED, backup_path=str(bak_path))
                    mut_entries[idx] = entry
                journal = _save_rolling_back(proposals, journal, mut_entries, done_utc_fn())
                try:
                    reverify_interrupted_rb_after_mutation(
                        os_,
                        entry,
                        root=root,
                        bak_path=bak_path,
                        hold_path=hold_path,
                        require_hold=(entry.phase is FileJournalPhase.REPLACEMENT_PUBLISHED),
                        authority=authority,
                        grant_id=grant.grant_id,
                        check_q25_fn=check_q25_fn,
                    )
                except BrainError as err:
                    if isinstance(err, BackupInspectionIoError):
                        raise
                    mut_entries[idx] = with_journal_entry(
                        entry,
                        phase=FileJournalPhase.CONFLICT,
                        backup_path=verified_bak_kept(os_, phys, entry, bak_path, propagate_io_error=True),
                    )
                    mark_recovery_required_state(
                        proposals, authority, journal, mut_entries, done_utc_fn(), os_=os_
                    )
                    raise
            try:
                publish_no_replace(os_, bak_path, tgt)
            except FileExistsError as err:
                mut_entries[idx] = with_journal_entry(
                    entry,
                    phase=FileJournalPhase.CONFLICT,
                    backup_path=verified_bak_kept(os_, phys, entry, bak_path, propagate_io_error=True),
                )
                mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc_fn(), os_=os_)
                raise _conflict() from err
            try:
                verify_restored_interrupted_target(
                    os_,
                    phys,
                    entry,
                    root=root,
                    tgt=tgt,
                    authority=authority,
                    grant_id=grant.grant_id,
                    check_q25_fn=check_q25_fn,
                )
            except BrainError as err:
                if isinstance(err, BackupInspectionIoError):
                    raise
                mut_entries[idx] = with_journal_entry(
                    entry,
                    phase=FileJournalPhase.CONFLICT,
                    backup_path=verified_bak_kept(os_, phys, entry, bak_path, propagate_io_error=True),
                )
                mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc_fn(), os_=os_)
                raise
            # A transient failure while restoring permissions after verified publish remains resumable.
            os_.permissions.restore_file_mode(tgt, entry.original_mode)  # the backup was owner-only
            os_.permissions.restore_file_acl(tgt, entry.original_acl)
            mut_entries[idx] = with_journal_entry(
                entry, phase=FileJournalPhase.RESTORED, hold_required=needs_hold
            )
        elif action == "noop_restored":
            verify_active_grant(authority, grant.grant_id)
            if check_q25_fn is not None:
                check_q25_fn(root, entry.normalized_rel_path)
            os_.permissions.restore_file_mode(tgt, entry.original_mode)  # a crash after the restore, before this
            os_.permissions.restore_file_acl(tgt, entry.original_acl)
            mut_entries[idx] = with_journal_entry(
                entry, phase=FileJournalPhase.RESTORED, hold_required=needs_hold
            )
        elif action == "noop_untouched":
            try:
                os_.permissions.file_acl(tgt)
            except BrainError:
                mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT)
                mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc_fn(), os_=os_)
                raise
            mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.RESTORED, untouched=True)
        else:
            mut_entries[idx] = with_journal_entry(
                entry, phase=FileJournalPhase.DELETED, hold_required=needs_hold
            )
        journal = _save_rolling_back(proposals, journal, mut_entries, done_utc_fn())

    if emit_crashpoints:
        crashpoint("rollback.after_restore_last_original")
    verify_active_grant(authority, grant.grant_id)
    for idx, entry in enumerate(mut_entries):
        if entry.phase in (FileJournalPhase.RESTORED, FileJournalPhase.DELETED):
            try:
                if check_q25_fn is not None:
                    check_q25_fn(Path(entry.target_root), entry.normalized_rel_path)
                verify_settled_interrupted_hold(entry, idx, journal.staging_dir, os_, phys)
            except BrainError:
                mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT)
                mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc_fn(), os_=os_)
                raise
    done_at = done_utc_fn()
    authority.end_recovery_grant(grant_id=grant.grant_id, reason="journal_closed", final_status="rolled_back")
    final_j = ApplyJournal(
        journal_id=journal.journal_id,
        proposal_id=journal.proposal_id,
        direction=journal.direction,
        status=ProposalStatus.ROLLED_BACK,
        grant_id=journal.grant_id,
        staging_dir=journal.staging_dir,
        files=tuple(mut_entries),
        created_at=journal.created_at,
        updated_at=done_at,
    )
    final_j = proposals.update_journal(final_j)
    proposals.update_proposal_status(
        journal.proposal_id, ProposalStatus.ROLLED_BACK, active_journal_id=None, updated_at=done_at
    )
    return final_j
