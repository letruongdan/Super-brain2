"""Port-only physical path checks, staging selection, and no-replace file ops for ``ReviewApplyService``."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import cast

from superbrain.application._review_apply_acl import (
    acl_matches_moved_backup,
    applied_entries_map,
    is_legacy_full_revert,
    is_link_loop_oserror,
    reconcile_unrecorded_backups,
    verify_entry_base_acl,
    verify_planned_applied_rb_bak,
    verify_published_rollback_entry,
)
from superbrain.application._review_apply_dirs import check_trusted_dir_vol as _check_trusted_dir_vol
from superbrain.application._review_apply_dirs import pin_verified_parent_dir as _pin_verified_parent_dir
from superbrain.application._review_apply_dirs import require_parent_dir_id as _require_parent_dir_id
from superbrain.application._review_apply_dirs import require_replaceable
from superbrain.application._review_apply_dirs import resolve_volume_id as _resolve_volume_id
from superbrain.application._review_apply_dirs import select_staging_base_and_pin as _select_staging_base_and_pin
from superbrain.core._kernel_approval import RecoveryGrant, TargetFile
from superbrain.core._kernel_base import ResourceDigest
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import (
    ApplyJournal,
    FileJournalEntry,
    FileJournalPhase,
    FileOriginalState,
    ProposalStatus,
    normalize_proposal_rel_path,
    validate_journal_id,
)
from superbrain.ports.os import (
    NoReplacePublisher,
    OsAdapters,
    PhysicalFsPort,
    PhysicalObjectId,
    PinnedDirectoryCreator,
    PinnedDirectoryPermissionGuard,
)
from superbrain.ports.proposals import ApplyAuthorityPort, ProposalStorePort, RollbackPlan

__all__ = [
    "BackupInspectionIoError", "acl_matches_moved_backup", "applied_entries_map",
    "ensure_parent_dirs", "file_digest", "is_legacy_full_revert", "kept_backup_by_identity",
    "mark_recovery_required_state", "platform_uses_acl", "publish_no_replace",
    "read_utf8_text", "require_physical_fs", "rollback_resource_digest",
    "save_rolling_back_journal", "select_staging_dir", "stat_backup_identity", "target_path",
    "verified_move_to_backup", "verify_active_grant", "verify_applied_rollback_base_acls",
    "verify_applied_rollback_plan", "verify_backup_file", "verify_entry_base_acl",
    "verify_legacy_acls_present", "verify_planned_applied_rb_bak",
    "verify_published_rollback_entry", "verify_target", "with_journal_entry",
]


class BackupInspectionIoError(BrainError):
    """Backup stat/read I/O error that must leave custody open instead of dropping ``backup_path``."""

    def __init__(self, message: str) -> None:
        super().__init__(ErrorCode.IO_ERROR, message)


def target_path(root: Path, norm_rel: str) -> Path:
    return root.joinpath(*norm_rel.split("/"))


def require_physical_fs(os_: OsAdapters) -> PhysicalFsPort:
    if os_.physical is None:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "physical fs adapter unavailable")
    return os_.physical


def platform_uses_acl(os_: OsAdapters, root: Path) -> bool:
    """Return True when ``os_.permissions`` manages platform DACLs for ``root`` (Windows), False on POSIX."""
    return os_.permissions.file_acl(root) is not None


def rollback_resource_digest(
    target_root: str, normalized_rel_path: str, *, delete_target: bool,
    content_digest: str, rep_acl: str | None, base_acl: str | None = None,
) -> str:
    """Bind target path, rollback operation, content digest, replacement ACL, and base ACL into ResourceDigest."""
    return digest_bytes(canonical_json({
        "target_root": target_root, "path": normalized_rel_path,
        "action": "delete" if delete_target else "replace",
        "content": content_digest, "acl": rep_acl, "base_acl": base_acl,
    }))


def verify_applied_rollback_plan(
    plan: RollbackPlan, os_: OsAdapters, *, check_q25_fn: Callable[[Path, str], str] | None = None
) -> None:
    """Verify ``plan.targets`` match live target state, ``target_files``, and ``resource_digests`` before consume."""
    if len(plan.targets) != len(plan.resource_digests) or len(plan.targets) != len(plan.target_files):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "rollback plan target count mismatch")
    for idx, pt in enumerate(plan.targets):
        root = Path(pt.target_root)
        if check_q25_fn is not None:
            check_q25_fn(root, pt.normalized_rel_path)
        p_id, curr_id, _ = verify_target(root, pt.normalized_rel_path, os_)
        tgt = target_path(root, pt.normalized_rel_path)
        if curr_id is None or curr_id.token() != pt.base_physical_id or file_digest(tgt) != pt.base_digest:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict")
        if pt.base_acl is not None and os_.permissions.file_acl(tgt) != pt.base_acl:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "target ACL changed since rollback plan")
        expected_tf = TargetFile(
            root_path=pt.target_root, normalized_rel_path=pt.normalized_rel_path,
            parent_physical_id=p_id.token(), target_physical_id=pt.base_physical_id,
            original_digest=pt.base_digest, original_present=pt.base_present,
        )
        if plan.target_files[idx] != expected_tf:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "rollback plan target mismatch")
        if pt.replacement_bytes is None:
            if pt.replacement_digest is not None or pt.replacement_acl is not None or pt.base_acl is not None:
                raise BrainError(ErrorCode.REVISION_CONFLICT, "rollback delete target cannot specify replacement data")
        elif digest_bytes(pt.replacement_bytes) != pt.replacement_digest:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "rollback plan replacement digest mismatch")
        content_digest = pt.replacement_digest or pt.base_digest
        if content_digest is None:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "missing rollback content digest")
        expected_rd = ResourceDigest(f"rollback:{idx}", rollback_resource_digest(
            pt.target_root, pt.normalized_rel_path, delete_target=(pt.replacement_bytes is None),
            content_digest=content_digest, rep_acl=pt.replacement_acl, base_acl=pt.base_acl,
        ))
        if plan.resource_digests[idx] != expected_rd:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "rollback plan resource digest mismatch")
        if pt.replacement_bytes is not None and platform_uses_acl(os_, root) and pt.replacement_acl is None:
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "missing replacement_acl on Windows rollback plan")


def verify_legacy_acls_present(
    proposals: ProposalStorePort, authority: ApplyAuthorityPort | None, os_: OsAdapters, journal: ApplyJournal,
    mut_entries: list[FileJournalEntry], now: str, indices_and_modes: Sequence[tuple[int, bool]],
) -> None:
    """Fail closed before disk mutation when Windows recovery hits legacy entries lacking required ACLs."""
    for idx, needs_original_acl in indices_and_modes:
        entry = mut_entries[idx]
        root = Path(entry.target_root)
        try:
            uses_acl = platform_uses_acl(os_, root)
        except BrainError:
            mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT)
            mark_recovery_required_state(proposals, authority, journal, mut_entries, now, os_=os_)
            raise
        if not uses_acl:
            continue
        orig_miss = entry.original is FileOriginalState.PRESENT and entry.original_acl is None
        rep_miss = bool(entry.replacement_staging_path) and entry.replacement_acl is None
        missing = (
            (orig_miss and entry.legacy_missing_original_acl)
            if needs_original_acl
            else (rep_miss and entry.legacy_missing_replacement_acl)
        )
        if missing:
            mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT)
            mark_recovery_required_state(proposals, authority, journal, mut_entries, now, os_=os_)
            what = "original_acl" if needs_original_acl else "replacement_acl"
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"missing {what} on Windows rollback")


def reject_path_spelling(raw: str, os_: OsAdapters) -> None:
    if not raw or "\x00" in raw:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if raw.startswith(("\\\\", "//")):
        raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe path")
    drive_colon = 1 if len(raw) >= 2 and raw[0].isalpha() and raw[1] == ":" else -1
    if any(i != drive_colon for i, ch in enumerate(raw) if ch == ":"):
        raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe path")
    os_.paths.reject_unsafe_path(raw)


def file_digest(path: Path) -> str:
    try:
        return digest_bytes(path.read_bytes())
    except FileNotFoundError as err:
        raise BrainError(ErrorCode.NOT_FOUND, "not found") from err
    except OSError as err:
        raise BrainError(ErrorCode.IO_ERROR, f"cannot read {path}: {err}") from err


def verify_target(
    root: Path, rel_path: str, os_: OsAdapters, *, allow_missing_parent: bool = False
) -> tuple[PhysicalObjectId, PhysicalObjectId | None, bool]:
    """Verify the target and return ``(parent_or_ancestor_id, target_id_or_None, parent_existed)``.

    Who else may change the folders of a checkout is the user's choice of place (spec 5.9), so it is not checked. What
    a write relies on is that the path has no link and that the caller compares the identities returned here.
    """
    reject_path_spelling(str(root), os_)
    if not root.is_absolute():
        raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe path")
    norm_rel = normalize_proposal_rel_path(rel_path)
    tgt = target_path(root, norm_rel)
    os_.paths.reject_links(tgt)

    phys = require_physical_fs(os_)
    parent_id = phys.stat_physical_identity(tgt.parent)
    parent_existed = parent_id is not None
    if parent_id is None:
        if not allow_missing_parent:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        anc = tgt.parent.parent
        while anc != anc.parent and phys.stat_physical_identity(anc) is None:
            anc = anc.parent
        parent_id = phys.stat_physical_identity(anc)
        if parent_id is None:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
    if parent_id.is_link:
        raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe path")
    if not parent_id.is_dir:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")

    tgt_id = phys.stat_physical_identity(tgt)
    if tgt_id is not None:
        if tgt_id.is_link:
            raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe path")
        if tgt_id.is_dir:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    return parent_id, tgt_id, parent_existed


def _ensure_trusted_dir(
    path: Path, os_: OsAdapters, *, volume_anchor: Path | None = None,
    approved_vol: str | None = None, expected_parent_id: PhysicalObjectId, in_data_root: bool = False,
    private: bool = True,
) -> PhysicalObjectId:
    if expected_parent_id is None:
        raise BrainError(ErrorCode.UNSAFE_PATH, "parent directory identity pin is required")
    phys = require_physical_fs(os_)
    expected_vol = approved_vol or (_resolve_volume_id(phys, volume_anchor) if volume_anchor is not None else None)
    _check_trusted_dir_vol(phys, path, None, volume_anchor, expected_vol)
    os_.paths.reject_links(path)
    if not isinstance(phys, PinnedDirectoryCreator):
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "physical filesystem adapter lacks pinned directory creator")
    created_id = phys.ensure_dir_on_volume(path, expected_vol=expected_vol, expected_parent_id=expected_parent_id)
    os_.paths.reject_links(path)
    pre_id = phys.stat_physical_identity(path)
    if pre_id is None or pre_id.is_link:
        raise BrainError(ErrorCode.UNSAFE_PATH, "staging directory identity changed before hardening")
    _check_trusted_dir_vol(phys, path, pre_id.volume_id, volume_anchor, expected_vol)
    if pre_id.token() != created_id.token():
        raise BrainError(ErrorCode.UNSAFE_PATH, "staging directory identity changed before hardening")
    if not pre_id.is_dir or not path.is_dir():
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if not isinstance(os_.permissions, PinnedDirectoryPermissionGuard):
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "directory permission guard lacks handle-identity pinning")
    with (
        os_.permissions.pin_directory_identity(path.parent, expected_parent_id),
        os_.permissions.pin_directory_identity(path, pre_id),
    ):
        if private:
            os_.permissions.secure_directory(path)
        _check_trusted_dir_vol(phys, path, None, volume_anchor, expected_vol)
        post_id = phys.stat_physical_identity(path)
        if post_id is None or post_id.is_link or not post_id.is_dir or post_id.token() != pre_id.token():
            raise BrainError(ErrorCode.UNSAFE_PATH, "staging directory identity changed during hardening")
        _check_trusted_dir_vol(phys, path, post_id.volume_id, None, expected_vol)
        insecure = private and os_.permissions.object_problems(path)
        if insecure or (in_data_root and os_.permissions.check_ancestors(path)):
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "insecure permissions")
    return post_id


def ensure_parent_dirs(directory: Path, root: Path, os_: OsAdapters) -> None:
    """Create missing folders under ``root`` without following links; on Windows they inherit its permissions."""
    if ".." in directory.parts or ".." in root.parts or (directory != root and root not in directory.parents):
        raise BrainError(ErrorCode.UNSAFE_PATH, f"unsafe path outside root: {directory}")
    os_.paths.reject_links(directory)
    phys = require_physical_fs(os_)
    root_id = _require_parent_dir_id(phys, root, None)
    approved_vol = root_id.volume_id
    missing: list[Path] = []
    cur = directory
    cur_id: PhysicalObjectId | None = root_id if cur == root else None
    while cur != root and cur != cur.parent:
        cur_id = phys.stat_physical_identity(cur)
        if cur_id is not None:
            break
        missing.append(cur)
        cur = cur.parent
    if not missing:
        os_.paths.reject_links(directory)
        return
    parent_id = _pin_verified_parent_dir(phys, cur, approved_vol, os_, initial_id=root_id if cur == root else cur_id)
    private = os_.traits.platform != "win32"
    for sub in reversed(missing):
        parent_id = _ensure_trusted_dir(
            sub, os_, volume_anchor=root, approved_vol=approved_vol, expected_parent_id=parent_id, private=private
        )
    os_.paths.reject_links(directory)


def select_staging_dir(
    target_root: Path,
    data_root: Path,
    journal_id: str,
    owner_id: str,
    os_: OsAdapters,
    *,
    target_anchor: Path | None = None,
) -> Path:
    """Validate data_root ancestors and select/create same- or cross-volume staging dir."""
    reject_path_spelling(str(target_root), os_)
    reject_path_spelling(str(data_root), os_)
    if not target_root.is_absolute() or not data_root.is_absolute():
        raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe path")
    validate_journal_id(journal_id)
    os_.paths.reject_links(target_root, entries=[target_root.parent])
    os_.paths.reject_links(data_root)
    phys = require_physical_fs(os_)
    pre_target_parent_id = phys.stat_physical_identity(target_root.parent)
    pre_data_root_id = phys.stat_physical_identity(data_root)
    if os_.permissions.check_ancestors(data_root):
        raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "insecure permissions")

    anchor = target_anchor if target_anchor is not None else target_root
    try:
        approved_vol = _resolve_volume_id(phys, anchor)
        on_data_vol = phys.same_volume(anchor, data_root)
    except BrainError:
        raise
    except OSError as err:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, f"cannot verify volume for {anchor}: {err}") from err
    base, base_parent_id = _select_staging_base_and_pin(
        target_root, data_root, owner_id, os_, phys, approved_vol, on_data_vol, pre_target_parent_id, pre_data_root_id
    )
    base_id = _ensure_trusted_dir(
        base, os_, volume_anchor=anchor, approved_vol=approved_vol, expected_parent_id=base_parent_id,
        in_data_root=on_data_vol,
    )
    staging = base / journal_id
    _ensure_trusted_dir(
        staging, os_, volume_anchor=anchor, approved_vol=approved_vol, expected_parent_id=base_id,
        in_data_root=on_data_vol,
    )
    return staging


def publish_no_replace(os_: OsAdapters, staging: Path, final: Path) -> None:
    pub = cast(NoReplacePublisher, os_.publisher)
    if not hasattr(pub, "publish_no_replace"):
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "no-replace publisher unavailable")
    pub.publish_no_replace(staging, final)


def read_utf8_text(path: Path) -> str:
    try:
        raw = path.read_bytes()
    except FileNotFoundError as err:
        raise BrainError(ErrorCode.NOT_FOUND, "not found") from err
    except OSError as err:
        raise BrainError(ErrorCode.IO_ERROR, f"cannot read {path}: {err}") from err
    try:
        return raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as err:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid UTF-8 encoding") from err


_UNSET: object = object()


def with_journal_entry(
    entry: FileJournalEntry,
    *,
    phase: FileJournalPhase | None = None,
    backup_path: str | None | object = _UNSET,
    replacement_physical_id: str | None | object = _UNSET,
    parent_physical_id: str | None | object = _UNSET,
    untouched: bool | None = None,
    hold_required: bool | None = None,
) -> FileJournalEntry:
    new_bak = entry.backup_path if backup_path is _UNSET else backup_path
    new_rep_id = (
        entry.replacement_physical_id if replacement_physical_id is _UNSET else replacement_physical_id
    )
    new_par_id = entry.parent_physical_id if parent_physical_id is _UNSET else parent_physical_id
    return FileJournalEntry(
        normalized_rel_path=entry.normalized_rel_path,
        target_root=entry.target_root,
        managed_format=entry.managed_format,
        slice_id=entry.slice_id,
        original=entry.original,
        phase=entry.phase if phase is None else phase,
        original_digest=entry.original_digest,
        original_physical_id=entry.original_physical_id,
        replacement_digest=entry.replacement_digest,
        replacement_staging_path=entry.replacement_staging_path,
        backup_path=new_bak if isinstance(new_bak, str) or new_bak is None else entry.backup_path,
        replacement_physical_id=(
            new_rep_id if isinstance(new_rep_id, str) or new_rep_id is None else entry.replacement_physical_id
        ),
        parent_physical_id=(
            new_par_id if isinstance(new_par_id, str) or new_par_id is None else entry.parent_physical_id
        ),
        original_mode=entry.original_mode,
        original_acl=entry.original_acl,
        replacement_acl=entry.replacement_acl,
        legacy_missing_original_acl=entry.legacy_missing_original_acl,
        legacy_missing_replacement_acl=entry.legacy_missing_replacement_acl,
        base_acl=entry.base_acl,
        legacy_missing_base_acl=entry.legacy_missing_base_acl,
        untouched=entry.untouched if untouched is None else untouched,
        hold_required=entry.hold_required if hold_required is None else hold_required,
        legacy_missing_hold_required=(
            entry.legacy_missing_hold_required if hold_required is None else False
        ),
    )


def save_rolling_back_journal(
    proposals: ProposalStorePort, journal: ApplyJournal, entries: Sequence[FileJournalEntry], now: str
) -> ApplyJournal:
    """Persist an updated ``ROLLING_BACK`` journal state."""
    return proposals.update_journal(
        ApplyJournal(
            journal_id=journal.journal_id,
            proposal_id=journal.proposal_id,
            direction=journal.direction,
            status=ProposalStatus.ROLLING_BACK,
            grant_id=journal.grant_id,
            staging_dir=journal.staging_dir,
            files=tuple(entries),
            created_at=journal.created_at,
            updated_at=now,
        )
    )


def verify_applied_rollback_base_acls(
    proposals: ProposalStorePort,
    authority: ApplyAuthorityPort | None,
    os_: OsAdapters,
    journal: ApplyJournal,
    mut_entries: list[FileJournalEntry],
    now: str,
) -> None:
    """Verify live target DACLs still match pinned ``base_acl`` before any rollback move."""
    applied_map = applied_entries_map(proposals, journal.proposal_id)
    for idx, entry in enumerate(mut_entries):
        if entry.phase is not FileJournalPhase.PLANNED:
            continue
        tgt = target_path(Path(entry.target_root), entry.normalized_rel_path)
        try:
            verify_entry_base_acl(
                os_, entry, tgt, allow_legacy_missing_base_acl=is_legacy_full_revert(entry, applied_map)
            )
        except BrainError:
            mut_entries[idx] = with_journal_entry(entry, phase=FileJournalPhase.CONFLICT)
            mark_recovery_required_state(proposals, authority, journal, mut_entries, now, os_=os_)
            raise


def mark_recovery_required_state(
    proposals: ProposalStorePort,
    authority: ApplyAuthorityPort | None,
    journal: ApplyJournal,
    entries: list[FileJournalEntry],
    now: str,
    *,
    os_: OsAdapters | None = None,
    data_root: Path | None = None,
) -> None:
    owner_id: str | None = None
    if os_ is not None:
        try:
            owner_id = proposals.get_proposal(journal.proposal_id).owner_id
        except BrainError:
            owner_id = None
    saved_entries = (
        reconcile_unrecorded_backups(journal, entries, os_, owner_id=owner_id, data_root=data_root)
        if os_ is not None
        else entries
    )
    if authority is not None:
        try:
            g = authority.recovery_grant(journal.grant_id)
            if g.state == "active":
                authority.end_recovery_grant(
                    grant_id=journal.grant_id, reason="journal_closed", final_status="recovery_required"
                )
        except BrainError:
            pass
    updated = ApplyJournal(
        journal_id=journal.journal_id,
        proposal_id=journal.proposal_id,
        direction=journal.direction,
        status=ProposalStatus.RECOVERY_REQUIRED,
        grant_id=journal.grant_id,
        staging_dir=journal.staging_dir,
        files=tuple(saved_entries),
        created_at=journal.created_at,
        updated_at=now,
    )
    proposals.update_journal(updated)


def verify_active_grant(authority: ApplyAuthorityPort, grant_id: str) -> RecoveryGrant:
    grant = authority.recovery_grant(grant_id)
    if grant.state != "active" or grant.trust_generation != authority.trust_generation():
        raise BrainError(ErrorCode.UNAUTHENTICATED, "unauthenticated")
    return grant


def stat_backup_identity(
    bak_path: Path, os_: OsAdapters, *, propagate_io_error: bool = True,
    reject_links: bool = True, swallow_non_io_errors: bool = False,
) -> PhysicalObjectId | None:
    """Reject links and stat ``bak_path``, translating any ``IO_ERROR`` into ``BackupInspectionIoError``."""
    phys = require_physical_fs(os_)
    try:
        if reject_links:
            os_.paths.reject_links(bak_path)
        return phys.stat_physical_identity(bak_path)
    except BrainError as err:
        if (
            err.code is ErrorCode.IO_ERROR
            or (err.code is ErrorCode.UNSAFE_PATH and isinstance(err.__cause__, OSError))
        ) and not is_link_loop_oserror(err.__cause__):
            if propagate_io_error:
                raise BackupInspectionIoError(str(err)) from err
            return None
        if swallow_non_io_errors or not propagate_io_error:
            return None
        raise
    except OSError as err:
        if is_link_loop_oserror(err):
            if swallow_non_io_errors or not propagate_io_error:
                return None
            raise BrainError(ErrorCode.UNSAFE_PATH, f"link loop inspecting {bak_path}: {err}") from err
        if propagate_io_error:
            raise BackupInspectionIoError(f"cannot stat backup {bak_path}: {err}") from err
        return None


def verify_backup_file(
    bak_path: Path, os_: OsAdapters, *, expected_digest: str | None,
    expected_physical_id: str | None, propagate_io_error: bool = False,
) -> bool:
    bak_id = stat_backup_identity(
        bak_path, os_, propagate_io_error=propagate_io_error, swallow_non_io_errors=True
    )
    if bak_id is None or bak_id.is_link or bak_id.is_dir:
        return False
    if expected_physical_id is not None and bak_id.token() != expected_physical_id:
        return False
    try:
        return file_digest(bak_path) == expected_digest
    except BrainError as err:
        if propagate_io_error and err.code is ErrorCode.IO_ERROR:
            raise BackupInspectionIoError(str(err)) from err
        return False


def kept_backup_by_identity(bak: Path, os_: OsAdapters, expected_physical_id: str | None) -> str | None:
    """Return ``str(bak)`` when ``bak`` still exists on disk matching ``expected_physical_id``."""
    if expected_physical_id is None:
        return None
    bak_id = stat_backup_identity(bak, os_, propagate_io_error=True, swallow_non_io_errors=True)
    if bak_id is not None and not bak_id.is_link and not bak_id.is_dir and bak_id.token() == expected_physical_id:
        return str(bak)
    return None


def verified_move_to_backup(
    os_: OsAdapters, *, tgt: Path, bak: Path, expected_digest: str | None, expected_physical_id: str | None,
    expected_acl: str | None = None, secure: bool = True, reverify_before_revert_fn: Callable[[], None] | None = None,
) -> tuple[bool, str | None]:
    """Move ``tgt -> bak`` and verify `(no-link, PhysicalObjectId, digest[, expected_acl])`.

    On mismatch, re-verifies gates and attempts ``publish_no_replace(bak, tgt)``; if gated, occupied, or
    revert fails, preserves ``bak`` when present (propagating stat ``IO_ERROR``) and returns ``(False, str(bak))``.
    """
    require_replaceable(tgt, os_)
    os_.publisher.publish(tgt, bak)
    acl_ok = True
    if expected_acl is not None:
        try:
            acl_ok = acl_matches_moved_backup(os_.permissions.file_acl(bak), expected_acl)
        except BrainError:
            acl_ok = False
    if acl_ok and verify_backup_file(
        bak, os_, expected_digest=expected_digest, expected_physical_id=expected_physical_id, propagate_io_error=True
    ):
        if secure:
            os_.permissions.secure_file(bak)  # inside the data root the user's bytes are owner-only
        return True, str(bak)
    try:
        if reverify_before_revert_fn is not None:
            reverify_before_revert_fn()
        publish_no_replace(os_, bak, tgt)
        return False, None
    except BackupInspectionIoError:
        raise
    except (FileExistsError, OSError, BrainError):
        return False, kept_backup_by_identity(bak, os_, expected_physical_id)
