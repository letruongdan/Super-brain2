"""Rollback planning and applied rollback execution for ``ReviewApplyService`` (I3-2, I3-3)."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from superbrain.application._review_apply_acl import (
    applied_entries_map,
    entry_bak_path,
    is_legacy_full_revert,
    plan_applied_rb_entry,
)
from superbrain.application._review_apply_ops import (
    file_digest,
    mark_recovery_required_state,
    platform_uses_acl,
    publish_no_replace,
    read_utf8_text,
    require_physical_fs,
    rollback_resource_digest,
    save_rolling_back_journal,
    select_staging_dir,
    target_path,
    verified_move_to_backup,
    verify_active_grant,
    verify_applied_rollback_base_acls,
    verify_applied_rollback_plan,
    verify_backup_file,
    verify_entry_base_acl,
    verify_legacy_acls_present,
    verify_planned_applied_rb_bak,
    verify_target,
    with_journal_entry,
)
from superbrain.application._review_apply_rollback_int import execute_interrupted_rollback
from superbrain.core._kernel_approval import (
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RecoveryGrant,
    RecoveryScope,
    TargetFile,
)
from superbrain.core._kernel_base import ResourceDigest
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.faults import crashpoint
from superbrain.core.ids import new_id
from superbrain.core.proposals import (
    ApplyJournal,
    ChangeProposal,
    FileJournalEntry,
    FileJournalPhase,
    FileOriginalState,
    JournalDirection,
    ManagedFormat,
    ProposalStatus,
)
from superbrain.ports.os import OsAdapters
from superbrain.ports.proposals import (
    ApplyAuthorityPort,
    ConfigMergerPort,
    ProposalStorePort,
    RollbackPlan,
    RollbackPlanTarget,
)

__all__ = [
    "execute_applied_rollback",
    "execute_interrupted_rollback",
    "plan_rollback_targets_impl",
    "run_applied_rollback_entries",
    "stage_applied_rollback_journal",
]


def _invalid(message: str = "invalid input") -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, message)


def _conflict(message: str = "revision conflict") -> BrainError:
    return BrainError(ErrorCode.REVISION_CONFLICT, message)


_save_rolling_back = save_rolling_back_journal


def _restore_target_permissions(os_: OsAdapters, tgt: Path, entry: FileJournalEntry) -> None:
    """Restore POSIX mode and Windows DACL (when specified) after publishing rollback bytes."""
    os_.permissions.restore_file_mode(tgt, entry.original_mode)
    os_.permissions.restore_file_acl(tgt, entry.replacement_acl)


def plan_rollback_targets_impl(
    proposals: ProposalStorePort,
    os_: OsAdapters,
    config_merger: ConfigMergerPort | None,
    proposal_id: str,
    *,
    check_q25_fn: Callable[[Path, str], str] | None = None,
) -> RollbackPlan:
    prop = proposals.get_proposal(proposal_id)
    if prop.status is not ProposalStatus.APPLIED:
        raise _conflict()
    applied_j = proposals.find_latest_apply_journal(proposal_id)
    all_manifests = proposals.list_manifests(proposal_id)
    manifests = {(m.target_root, m.normalized_rel_path, m.managed_format, m.slice_id): m for m in all_manifests}
    legacy_manifests = {
        (m.normalized_rel_path, m.managed_format, m.slice_id): m for m in all_manifests if not m.target_root
    }

    plan_targets: list[RollbackPlanTarget] = []
    target_files: list[TargetFile] = []
    res_digests: list[ResourceDigest] = []
    for idx, entry in enumerate(applied_j.files):
        root = Path(entry.target_root)
        if check_q25_fn is not None:
            check_q25_fn(root, entry.normalized_rel_path)
        parent_id, curr_id, _ = verify_target(root, entry.normalized_rel_path, os_)
        if entry.parent_physical_id is not None and parent_id.token() != entry.parent_physical_id:
            raise BrainError(ErrorCode.UNSAFE_PATH, "target parent identity changed")
        tgt = target_path(root, entry.normalized_rel_path)
        if curr_id is None or curr_id.is_link or curr_id.is_dir:
            raise _conflict()
        curr_digest = file_digest(tgt)

        if curr_digest == entry.replacement_digest and curr_id.token() == entry.replacement_physical_id:
            if entry.original is FileOriginalState.PRESENT:
                assert entry.original_digest is not None
                if platform_uses_acl(os_, root) and entry.original_acl is None and entry.legacy_missing_original_acl:
                    raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "missing original_acl on Windows apply journal")
                rep_bytes: bytes | None = proposals.read_payload_bytes(entry.original_digest)
                rep_digest: str | None = entry.original_digest
                rep_acl: str | None = entry.original_acl
                base_acl: str | None = None
            else:
                rep_bytes = None
                rep_digest = None
                rep_acl = None
                base_acl = None
        else:
            if entry.managed_format is ManagedFormat.RAW or config_merger is None:
                raise _conflict()
            manifest = manifests.get(
                (entry.target_root, entry.normalized_rel_path, entry.managed_format, entry.slice_id)
            ) or legacy_manifests.get((entry.normalized_rel_path, entry.managed_format, entry.slice_id))
            if manifest is None:
                raise _conflict("missing managed slice manifest")
            curr_text = read_utf8_text(tgt)
            removed = config_merger.remove_slice(
                curr_text,
                managed_format=entry.managed_format,
                slice_id=entry.slice_id,
                expected_slice_digest=manifest.slice_digest,
            )
            rep_bytes = removed.updated_text.encode("utf-8")
            rep_digest = digest_bytes(rep_bytes)
            live_acl = os_.permissions.file_acl(tgt)
            rep_acl = live_acl
            base_acl = live_acl

        plan_targets.append(
            RollbackPlanTarget(
                normalized_rel_path=entry.normalized_rel_path,
                target_root=entry.target_root,
                managed_format=entry.managed_format,
                slice_id=entry.slice_id,
                base_present=True,
                base_digest=curr_digest,
                base_physical_id=curr_id.token(),
                replacement_bytes=rep_bytes,
                replacement_digest=rep_digest,
                replacement_acl=rep_acl,
                base_acl=base_acl,
            )
        )
        target_files.append(
            TargetFile(
                root_path=entry.target_root,
                normalized_rel_path=entry.normalized_rel_path,
                parent_physical_id=parent_id.token(),
                target_physical_id=curr_id.token(),
                original_digest=curr_digest,
                original_present=True,
            )
        )
        res_digests.append(
            ResourceDigest(
                f"rollback:{idx}",
                rollback_resource_digest(
                    entry.target_root,
                    entry.normalized_rel_path,
                    delete_target=(rep_bytes is None),
                    content_digest=(rep_digest or curr_digest),
                    rep_acl=rep_acl,
                    base_acl=base_acl,
                ),
            )
        )

    return RollbackPlan(
        proposal_id=prop.proposal_id,
        subject_revision=prop.subject_revision,
        resource_digests=tuple(res_digests),
        targets=tuple(plan_targets),
        target_files=tuple(target_files),
    )


def stage_applied_rollback_journal(
    proposals: ProposalStorePort,
    os_: OsAdapters,
    *,
    prop: ChangeProposal,
    plan: RollbackPlan,
    journal_id: str,
    grant: RecoveryGrant,
    data_root: Path,
    now_utc: str,
    check_q25_fn: Callable[[Path, str], str] | None = None,
) -> ApplyJournal:
    """Stage ``rb-rep-*`` files per volume, pin IDs, and save ``ROLLING_BACK`` journal + proposal."""
    phys = require_physical_fs(os_)
    staging_by_root: dict[str, Path] = {}
    for pt in plan.targets:
        if pt.target_root not in staging_by_root:
            staging_by_root[pt.target_root] = select_staging_dir(
                Path(pt.target_root), data_root, journal_id, prop.owner_id, os_
            )
    staging_dir = staging_by_root[plan.targets[0].target_root]

    entries: list[FileJournalEntry] = []
    for idx, pt in enumerate(plan.targets):
        if check_q25_fn is not None:
            check_q25_fn(Path(pt.target_root), pt.normalized_rel_path)
        p_id, _, p_existed = verify_target(Path(pt.target_root), pt.normalized_rel_path, os_)
        if not p_existed:
            raise _conflict()
        expected_parent_id = plan.target_files[idx].parent_physical_id if idx < len(plan.target_files) else None
        if expected_parent_id and p_id.token() != expected_parent_id:
            raise BrainError(ErrorCode.UNSAFE_PATH, "target parent identity changed")
        entry_staging = staging_by_root[pt.target_root]
        staged_path = ""
        rep_phys_id: str | None = None
        if pt.replacement_bytes is not None:
            staged = entry_staging / f"rb-rep-{idx}"
            os_.paths.reject_links(staged)
            if not os.path.lexists(staged):
                os_.publisher.write_new(staged, pt.replacement_bytes)
            os_.permissions.secure_file(staged)
            staged_id = phys.stat_physical_identity(staged)
            if (
                staged_id is None
                or staged_id.is_link
                or staged_id.is_dir
                or file_digest(staged) != pt.replacement_digest
            ):
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, "staged rollback replacement verification failed")
            staged_path = str(staged)
            rep_phys_id = staged_id.token()
        entries.append(
            FileJournalEntry(
                normalized_rel_path=pt.normalized_rel_path,
                target_root=pt.target_root,
                managed_format=pt.managed_format,
                slice_id=pt.slice_id,
                original=FileOriginalState.PRESENT,
                phase=FileJournalPhase.PLANNED,
                original_digest=pt.base_digest,
                original_physical_id=pt.base_physical_id,
                replacement_digest=pt.replacement_digest,
                replacement_staging_path=staged_path,
                backup_path=None,
                replacement_physical_id=rep_phys_id,
                parent_physical_id=p_id.token(),
                original_mode=os_.permissions.file_mode(target_path(Path(pt.target_root), pt.normalized_rel_path)),
                original_acl=os_.permissions.file_acl(target_path(Path(pt.target_root), pt.normalized_rel_path)),
                replacement_acl=pt.replacement_acl if pt.replacement_bytes is not None else None,
                base_acl=pt.base_acl,
            )
        )
    journal = ApplyJournal(
        journal_id=journal_id,
        proposal_id=prop.proposal_id,
        direction=JournalDirection.ROLLBACK,
        status=ProposalStatus.ROLLING_BACK,
        grant_id=grant.grant_id,
        staging_dir=str(staging_dir),
        files=tuple(entries),
        created_at=now_utc,
        updated_at=now_utc,
    )
    saved = proposals.save_journal(journal)
    proposals.update_proposal_status(
        prop.proposal_id, ProposalStatus.ROLLING_BACK, active_journal_id=journal_id, updated_at=now_utc
    )
    return saved


def run_applied_rollback_entries(
    proposals: ProposalStorePort,
    authority: ApplyAuthorityPort,
    os_: OsAdapters,
    *,
    prop: ChangeProposal,
    journal: ApplyJournal,
    grant: RecoveryGrant,
    done_utc_fn: Callable[[], str],
    check_q25_fn: Callable[[Path, str], str] | None = None,
    emit_crashpoints: bool,
    resume: bool,
) -> ApplyJournal:
    """Verify and execute ``ROLLING_BACK`` entries through policy-before-store closure."""
    phys = require_physical_fs(os_)
    mut_entries = list(journal.files)
    applied_map = applied_entries_map(proposals, journal.proposal_id)
    actions: list[tuple[str, Path]] = []
    if resume:
        for idx, entry in enumerate(mut_entries):
            bak_hint = entry_bak_path(entry, idx, journal.staging_dir)
            try:
                actions.append(
                    plan_applied_rb_entry(
                        entry,
                        idx,
                        journal.staging_dir,
                        os_,
                        phys,
                        allow_legacy_missing_base_acl=is_legacy_full_revert(entry, applied_map),
                    )
                )
            except BrainError:
                bak_kept = (
                    str(bak_hint)
                    if entry.backup_path is None and phys.stat_physical_identity(bak_hint) is not None
                    else entry.backup_path
                )
                mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT, backup_path=bak_kept)
                mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc_fn(), os_=os_)
                raise
    else:
        for idx, entry in enumerate(mut_entries):
            entry_staging = (
                Path(entry.replacement_staging_path).parent
                if entry.replacement_staging_path
                else Path(journal.staging_dir)
            )
            actions.append(("move_and_publish", entry_staging / f"rb-bak-{idx}"))
        verify_applied_rollback_base_acls(proposals, authority, os_, journal, mut_entries, done_utc_fn())

    verify_legacy_acls_present(
        proposals,
        authority,
        os_,
        journal,
        mut_entries,
        done_utc_fn(),
        [(idx, False) for idx in range(len(mut_entries))],
    )

    if emit_crashpoints:
        crashpoint("rollback.before_first_move")

    for idx, entry in enumerate(mut_entries):
        action, bak = actions[idx]
        if action == "done":
            continue
        root = Path(entry.target_root)
        tgt = target_path(root, entry.normalized_rel_path)
        allow_legacy_full = is_legacy_full_revert(entry, applied_map)
        try:
            verify_active_grant(authority, grant.grant_id)
            if check_q25_fn is not None:
                check_q25_fn(root, entry.normalized_rel_path)
            p_id, curr_id, p_existed = verify_target(root, entry.normalized_rel_path, os_)
            if entry.parent_physical_id is not None and (not p_existed or p_id.token() != entry.parent_physical_id):
                raise BrainError(ErrorCode.UNSAFE_PATH, "rollback parent identity changed")
            if action == "move_and_publish":
                verify_entry_base_acl(os_, entry, tgt, allow_legacy_missing_base_acl=allow_legacy_full)
            elif action == "publish_only" and entry.phase is FileJournalPhase.ORIGINAL_MOVED:
                if (
                    entry.legacy_missing_base_acl
                    and entry.base_acl is None
                    and entry.replacement_staging_path
                    and not allow_legacy_full
                    and platform_uses_acl(os_, root)
                ):
                    raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "missing base_acl on Windows rollback")
            elif action == "mark_published":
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
                    raise _conflict("published rollback target changed after planning")
                if (
                    entry.legacy_missing_base_acl
                    and entry.base_acl is None
                    and not allow_legacy_full
                    and platform_uses_acl(os_, root)
                ):
                    raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "missing base_acl on Windows rollback")
        except BrainError:
            bak_on_disk = (
                str(bak)
                if action in ("publish_only", "mark_published") and phys.stat_physical_identity(bak) is not None
                else entry.backup_path
            )
            mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT, backup_path=bak_on_disk)
            mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc_fn(), os_=os_)
            raise
        if action == "mark_published":
            os_.permissions.secure_file(bak)
            _restore_target_permissions(os_, tgt, entry)
            mut_entries[idx] = with_journal_entry(
                entry, phase=FileJournalPhase.REPLACEMENT_PUBLISHED, backup_path=str(bak)
            )
            journal = _save_rolling_back(proposals, journal, mut_entries, done_utc_fn())
            continue

        if action == "move_and_publish":
            ok, bak_kept = verified_move_to_backup(
                os_,
                tgt=tgt,
                bak=bak,
                expected_digest=entry.original_digest,
                expected_physical_id=entry.original_physical_id,
                expected_acl=entry.base_acl,
                secure=False,
            )
            if not ok:
                mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT, backup_path=bak_kept)
                mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc_fn(), os_=os_)
                if bak_kept is not None:
                    raise _conflict("rollback backup verification failed")
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, "rollback backup verification failed")
            if emit_crashpoints:
                crashpoint("rollback.after_move_replacement")
            mut_entries[idx] = with_journal_entry(
                entry, phase=FileJournalPhase.ORIGINAL_MOVED, backup_path=str(bak)
            )
            entry = mut_entries[idx]
            journal = _save_rolling_back(proposals, journal, mut_entries, done_utc_fn())
            os_.permissions.secure_file(bak)
        elif action == "publish_only":
            if entry.phase is FileJournalPhase.PLANNED:
                ok, bak_kept, err_code = verify_planned_applied_rb_bak(
                    os_, entry, bak, tgt, phys=phys, allow_legacy_missing_base_acl=allow_legacy_full
                )
                if not ok:
                    mut_entries[idx] = with_journal_entry(
                        entry, phase=FileJournalPhase.CONFLICT, backup_path=bak_kept
                    )
                    mark_recovery_required_state(
                        proposals, authority, journal, mut_entries, done_utc_fn(), os_=os_
                    )
                    if err_code is ErrorCode.INSECURE_PERMISSIONS:
                        raise BrainError(err_code, "missing base_acl on Windows rollback")
                    raise _conflict("target ACL changed since rollback plan")
                mut_entries[idx] = with_journal_entry(
                    entry, phase=FileJournalPhase.ORIGINAL_MOVED, backup_path=str(bak)
                )
                entry = mut_entries[idx]
                journal = _save_rolling_back(proposals, journal, mut_entries, done_utc_fn())
            os_.permissions.secure_file(bak)

        if entry.replacement_staging_path:
            try:
                publish_no_replace(os_, Path(entry.replacement_staging_path), tgt)
            except FileExistsError as err:
                mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT)
                mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc_fn(), os_=os_)
                raise _conflict() from err
            pub_id = phys.stat_physical_identity(tgt)
            if (
                pub_id is None
                or pub_id.is_link
                or pub_id.is_dir
                or (entry.replacement_physical_id is not None and pub_id.token() != entry.replacement_physical_id)
                or file_digest(tgt) != entry.replacement_digest
            ):
                mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT)
                mark_recovery_required_state(proposals, authority, journal, mut_entries, done_utc_fn(), os_=os_)
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, "published rollback verification failed")
            _restore_target_permissions(os_, tgt, entry)
            phase = FileJournalPhase.REPLACEMENT_PUBLISHED
        else:
            phase = FileJournalPhase.DELETED
        mut_entries[idx] = with_journal_entry(entry, phase=phase)
        journal = _save_rolling_back(proposals, journal, mut_entries, done_utc_fn())

    if emit_crashpoints:
        crashpoint("rollback.after_restore_last_original")
    done_at = done_utc_fn()
    authority.end_recovery_grant(grant_id=grant.grant_id, reason="journal_closed", final_status="rolled_back")
    final_j = ApplyJournal(
        journal_id=journal.journal_id,
        proposal_id=journal.proposal_id,
        direction=JournalDirection.ROLLBACK,
        status=ProposalStatus.ROLLED_BACK,
        grant_id=journal.grant_id,
        staging_dir=journal.staging_dir,
        files=tuple(mut_entries),
        created_at=journal.created_at,
        updated_at=done_at,
    )
    final_j = proposals.update_journal(final_j)
    proposals.update_proposal_status(
        prop.proposal_id, ProposalStatus.ROLLED_BACK, active_journal_id=None, updated_at=done_at
    )
    return final_j


def execute_applied_rollback(
    proposals: ProposalStorePort,
    authority: ApplyAuthorityPort,
    os_: OsAdapters,
    *,
    data_root: Path,
    now_utc: str,
    done_utc_fn: Callable[[], str],
    validate_fn: Callable[..., None],
    proposal_id: str,
    approval: ApprovalMessage,
    signer_id: str | None,
    channel: ApprovalChannel,
    plan: RollbackPlan,
    new_sign_count: int | None = None,
    check_q25_fn: Callable[[Path, str], str] | None = None,
    emit_crashpoints: bool = False,
) -> ApplyJournal:
    prop = proposals.get_proposal(proposal_id)
    if prop.status is not ProposalStatus.APPLIED or plan.proposal_id != proposal_id:
        raise _conflict()
    validate_fn(
        prop,
        approval,
        expected_action=ApprovalAction.ROLLBACK,
        expected_targets=plan.target_files,
        expected_digests=plan.resource_digests,
    )
    if approval.recovery_scope is not RecoveryScope.ROLLBACK:
        raise _invalid()

    verify_applied_rollback_plan(plan, os_, check_q25_fn=check_q25_fn)

    journal_id = new_id()
    receipt = authority.consume_approval(
        approval, signer_id=signer_id, channel=channel, new_sign_count=new_sign_count
    )
    grant, _ = authority.begin_journal_turn(
        approval_id=receipt.approval_id, journal_id=journal_id, direction=JournalDirection.ROLLBACK
    )
    if emit_crashpoints:
        crashpoint("rollback.after_policy_turn_intent")

    journal = stage_applied_rollback_journal(
        proposals,
        os_,
        prop=prop,
        plan=plan,
        journal_id=journal_id,
        grant=grant,
        data_root=data_root,
        now_utc=now_utc,
        check_q25_fn=check_q25_fn,
    )
    return run_applied_rollback_entries(
        proposals,
        authority,
        os_,
        prop=prop,
        journal=journal,
        grant=grant,
        done_utc_fn=done_utc_fn,
        check_q25_fn=check_q25_fn,
        emit_crashpoints=emit_crashpoints,
        resume=False,
    )
