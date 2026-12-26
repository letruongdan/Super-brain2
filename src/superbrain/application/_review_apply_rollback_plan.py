"""What a rollback of an applied proposal will write, for the owner to sign (I3-2, I3-3).

Rolling back undoes the newest change: the file and the record of what the brain manages in it both return to the
state before that change, also when the file was edited around the managed part.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from superbrain.application._review_apply_exec_checks import require_replaceable
from superbrain.application._review_apply_ops import (
    file_digest,
    platform_uses_acl,
    read_utf8_text,
    rollback_resource_digest,
    target_path,
    verify_target,
)
from superbrain.core._kernel_approval import TargetFile
from superbrain.core._kernel_base import ResourceDigest
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import (
    ChangeProposal,
    FileJournalEntry,
    FileOriginalState,
    ManagedFormat,
    ManagedSliceManifest,
    ProposalStatus,
)
from superbrain.ports.os import OsAdapters
from superbrain.ports.proposals import ConfigMergerPort, ProposalStorePort, RollbackPlan, RollbackPlanTarget

__all__ = ["newest_manifests", "plan_rollback_targets_impl"]


def _conflict(message: str = "revision conflict") -> BrainError:
    return BrainError(ErrorCode.REVISION_CONFLICT, message)


def newest_manifests(
    proposals: ProposalStorePort, os_: OsAdapters, checkout_root: Path, *, owner_id: str
) -> dict[tuple[str, str], tuple[ManagedSliceManifest, ProposalStatus]]:
    """Per ``(normalized_rel_path, slice_id)`` of this checkout, however its path is spelled, the newest record that
    was not rolled back; the newest comes first."""
    phys = os_.physical
    target_id = phys.stat_physical_identity(checkout_root) if phys is not None else None
    resolved_root = str(checkout_root.resolve())
    newest: dict[tuple[str, str], tuple[ManagedSliceManifest, ProposalStatus]] = {}
    for manifest, status in proposals.list_latest_manifests_for_owner(owner_id):
        m_root = Path(manifest.target_root)
        m_id = phys.stat_physical_identity(m_root) if target_id is not None and phys is not None else None
        if m_id == target_id if m_id is not None else str(m_root.resolve()) == resolved_root:
            newest.setdefault((manifest.normalized_rel_path, manifest.slice_id), (manifest, status))
    return newest


def _has_later_change(
    proposals: ProposalStorePort, os_: OsAdapters, prop: ChangeProposal, entry: FileJournalEntry
) -> bool:
    """A newer proposal is in place, or is not finished, in the same part of this file."""
    parts = set(entry.slice_id.split(","))
    newest = newest_manifests(proposals, os_, Path(entry.target_root), owner_id=prop.owner_id)
    for (rel_path, slice_id), (manifest, status) in newest.items():
        if rel_path == entry.normalized_rel_path and parts & set(slice_id.split(",")):
            if status is ProposalStatus.APPLIED and manifest.proposal_id != prop.proposal_id:
                return True
            break
    return any(
        (other.target_root, other.normalized_rel_path) == (entry.target_root, entry.normalized_rel_path)
        and parts & set(other.slice_id.split(","))
        for journal in proposals.list_incomplete_journals() if journal.proposal_id != prop.proposal_id
        for other in journal.files
    )


def _put_back_by_a_rollback(proposals: ProposalStorePort, entry: FileJournalEntry, physical_id: str) -> bool:
    """The file at the target is the one a rollback of a later change published to give this proposal's bytes back."""
    return any(
        (put.replacement_physical_id, put.replacement_digest, put.normalized_rel_path)
        == (physical_id, entry.replacement_digest, entry.normalized_rel_path)
        for journal in proposals.list_finished_rollbacks() for put in journal.files
    )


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
        if _has_later_change(proposals, os_, prop, entry):
            raise _conflict("a later change of this file is in place: roll that one back first")
        tgt = target_path(root, entry.normalized_rel_path)
        if curr_id is None or curr_id.is_link or curr_id.is_dir:
            raise _conflict()
        require_replaceable(tgt, os_)
        curr_digest = file_digest(tgt)

        if curr_digest == entry.replacement_digest and (
            curr_id.token() == entry.replacement_physical_id
            or _put_back_by_a_rollback(proposals, entry, curr_id.token())
        ):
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
                earlier_text=None if entry.original_digest is None
                else proposals.read_payload_bytes(entry.original_digest).decode("utf-8"),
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
