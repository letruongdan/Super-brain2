"""Application use case for checkout-scoped harness bootstrap proposals (spec 11.3, I3-5)."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

from superbrain.application.bootstrap_status import MCP_TARGETS
from superbrain.application.review_apply import ReviewApplyService, TargetBasePrecondition, TargetWriteInput
from superbrain.core._json_parse import MAX_WIRE_BODY_BYTES
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.harnesses import CONNECTABLE_HARNESSES, HarnessId
from superbrain.core.proposals import ChangeProposal, ProposalStatus
from superbrain.ports.bootstrap import BootstrapPlannerPort, HarnessProfileValidatorPort
from superbrain.ports.os import OsAdapters

__all__ = ["BootstrapHarnessId", "create_bootstrap_proposal"]

BootstrapHarnessId = HarnessId


def _validate_abs_path(path: Path, os_: OsAdapters) -> None:
    raw = str(path)
    if not raw or "\x00" in raw or not path.is_absolute():
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if ".." in path.parts:
        raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe path")
    os_.paths.reject_unsafe_path(raw)
    if os.path.lexists(path):
        os_.paths.reject_links(path)


def _first_spelling(
    review_apply: ReviewApplyService, os_: OsAdapters, owner_id: str, harness_id: str, on_disk: Path
) -> Path:
    """The checkout as the last bootstrap of this harness spelled it, else as the disk does.

    The path names the queue of the hooks. Another spelling of the same checkout would start a second queue that
    counts from 1, and the store refuses its events as numbers it already has (F130). A bootstrap that was rolled back
    counts only when none is installed: its queue is still there.
    """
    proposals = review_apply.list_proposals_by_apply()
    last_choice_first = [
        target.target_root
        for status in (ProposalStatus.ROLLED_BACK, ProposalStatus.APPLIED)
        for proposal in proposals
        if proposal.owner_id == owner_id and proposal.kind == "bootstrap" and proposal.status is status
        for target in proposal.targets
        if MCP_TARGETS.get(target.normalized_rel_path) == harness_id
    ]
    physical = os_.physical
    here = physical.stat_physical_identity(on_disk) if physical is not None else None
    for spelling in reversed(last_choice_first):
        root = Path(spelling)
        with contextlib.suppress(BrainError):  # another checkout that cannot be looked at is not this one
            if str(root) == str(on_disk) or (physical and here and physical.stat_physical_identity(root) == here):
                return root
    return on_disk


def create_bootstrap_proposal(
    review_apply: ReviewApplyService,
    *,
    owner_id: str,
    harness_id: BootstrapHarnessId,
    checkout_root: Path,
    harness_profile_path: Path,
    planner: BootstrapPlannerPort,
    profile_validator: HarnessProfileValidatorPort,
    os_: OsAdapters,
    reason: str | None = None,
) -> ChangeProposal:
    """Validate harness profile, plan checkout-scoped edits, and store a ``HIGH``-risk ``PENDING`` proposal."""
    if harness_id not in CONNECTABLE_HARNESSES:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    _validate_abs_path(checkout_root, os_)
    _validate_abs_path(harness_profile_path, os_)
    if not checkout_root.is_dir():
        raise BrainError(ErrorCode.NOT_FOUND, "checkout root not found")
    if reason is not None and (not isinstance(reason, str) or not reason or "\x00" in reason):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")

    on_disk = profile_validator.validate_harness_profile(
        owner_id=owner_id,
        harness_id=harness_id,
        checkout_root=checkout_root,
        harness_profile_path=harness_profile_path,
    )
    checkout_root = _first_spelling(review_apply, os_, owner_id, harness_id, on_disk)
    expected_digests = review_apply.active_slice_digests(checkout_root, owner_id=owner_id)
    plan = planner.plan_bootstrap(
        harness_id=harness_id,
        checkout_root=checkout_root,
        profile_path=harness_profile_path,
        expected_slice_digests=expected_digests,
    )
    if any(len(t.preview_text.encode("utf-8")) > MAX_WIRE_BODY_BYTES for t in plan.targets):
        # the next bootstrap and the rollback could not read such a file
        raise BrainError(ErrorCode.INVALID_INPUT, "bootstrap target would exceed the size limit")
    writes = tuple(
        TargetWriteInput(
            root_path=checkout_root,
            rel_path=t.rel_path,
            replacement_bytes=t.preview_text.encode("utf-8"),
            managed_format=t.managed_format,
            slice_id=t.slice_id,
            managed_slice_digest=t.slice_digest,
            base_precondition=TargetBasePrecondition(
                None if t.base_text is None else digest_bytes(t.base_text.encode("utf-8"))
            ),
        )
        for t in plan.targets
    )
    reason = reason if reason is not None else f"bootstrap {harness_id}"
    if plan.kept_approvals:  # names of the brain's own tools; the owner reads this line before signing
        reason += f"; keeps your Codex approvals: {', '.join(plan.kept_approvals)}"
    return review_apply.create_proposal(
        owner_id=owner_id,
        kind="bootstrap",
        reason=reason,
        resources=plan.resources,
        targets=writes,
    )
