"""Volume and physical-identity checks for staged directory creation in ``_review_apply_ops``."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from pathlib import Path

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import (
    OsAdapters,
    PermissionProbe,
    PhysicalFsPort,
    PhysicalObjectId,
    PinnedDirectoryPermissionGuard,
)


def require_replaceable(tgt: Path, os_: OsAdapters, *, exists: bool = True) -> None:
    """Refuse a target that could not be backed up privately and written again, while it is still in its place.

    ``verified_move_to_backup`` asks this right before every move, so no path to a move can leave it out. It is also
    asked before an approval is used, so that a refusal does not cost the owner a signature.
    """
    guard, phys = os_.permissions, os_.physical
    if not isinstance(guard, PermissionProbe) or phys is None:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "permission guard cannot tell what it may secure")
    parent = tgt.parent
    while parent != parent.parent and phys.stat_physical_identity(parent) is None:
        parent = parent.parent
    if (exists and not guard.can_secure(tgt)) or not guard.can_add_to(parent, a_folder=parent != tgt.parent):
        raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "insecure permissions")


def resolve_volume_id(phys: PhysicalFsPort, anchor: Path) -> str:
    """Resolve the filesystem/volume identifier for ``anchor`` or its nearest existing parent."""
    try:
        cur = anchor
        while cur != cur.parent and phys.stat_physical_identity(cur) is None:
            cur = cur.parent
        ident = phys.stat_physical_identity(cur)
    except BrainError:
        raise
    except OSError as err:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, f"cannot verify volume for {anchor}: {err}") from err
    if ident is None:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "staging directory is not on target volume")
    return ident.volume_id


def assert_same_volume(
    phys: PhysicalFsPort, anchor: Path, candidate: Path, expected_vol: str | None = None
) -> str:
    """Verify ``anchor`` and ``candidate`` share a volume matching ``expected_vol`` when given."""
    try:
        same_vol = phys.same_volume(anchor, candidate)
        anchor_vol = resolve_volume_id(phys, anchor)
        cand_vol = resolve_volume_id(phys, candidate)
    except BrainError:
        raise
    except OSError as err:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, f"cannot verify volume for {candidate}: {err}") from err
    if not same_vol or (expected_vol is not None and (anchor_vol != expected_vol or cand_vol != expected_vol)):
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "staging directory is not on target volume")
    return anchor_vol


def check_trusted_dir_vol(
    phys: PhysicalFsPort, path: Path, vol_id: str | None, volume_anchor: Path | None, expected_vol: str | None
) -> None:
    """Verify live anchor volume agreement and object ``vol_id`` against ``expected_vol``."""
    if volume_anchor is not None:
        assert_same_volume(phys, volume_anchor, path, expected_vol)
    if expected_vol is not None and vol_id is not None and vol_id != expected_vol:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "staging directory is not on target volume")


def validate_parent_dir_id(
    parent_id: PhysicalObjectId | None, parent: Path, expected_vol: str | None
) -> PhysicalObjectId:
    """Validate an already-captured non-link directory ``PhysicalObjectId`` on ``expected_vol``."""
    if parent_id is None or parent_id.is_link:
        raise BrainError(ErrorCode.UNSAFE_PATH, f"unsafe path: {parent}")
    if not parent_id.is_dir:
        raise BrainError(ErrorCode.INVALID_INPUT, f"staging path parent is not a directory: {parent}")
    if expected_vol is not None and parent_id.volume_id != expected_vol:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "staging directory is not on target volume")
    return parent_id


def require_parent_dir_id(phys: PhysicalFsPort, parent: Path, expected_vol: str | None) -> PhysicalObjectId:
    """Capture and verify the live non-link ``PhysicalObjectId`` of ``parent`` before handle creation."""
    return validate_parent_dir_id(phys.stat_physical_identity(parent), parent, expected_vol)


def pin_verified_parent_dir(
    phys: PhysicalFsPort,
    parent: Path,
    expected_vol: str | None,
    os_: OsAdapters,
    *,
    check_ancestors_target: Path | None = None,
    check_object_problems: bool = False,
    initial_id: PhysicalObjectId | None,
    reject_links_target: Path | None = None,
    reject_links_entries: Sequence[Path] = (),
) -> PhysicalObjectId:
    """Bind ``parent`` to the same physical object across link, ancestor, and handle-pinned ACL checks."""
    before_id = validate_parent_dir_id(initial_id, parent, expected_vol)
    if not isinstance(os_.permissions, PinnedDirectoryPermissionGuard):
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "directory permission guard lacks handle-identity pinning")
    with os_.permissions.pin_directory_identity(parent, before_id):
        os_.paths.reject_links(reject_links_target or parent, entries=reject_links_entries)
        if check_ancestors_target is not None and os_.permissions.check_ancestors(check_ancestors_target):
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "insecure permissions")
        if check_object_problems and os_.permissions.object_problems(parent):
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "insecure permissions")
    after_id = require_parent_dir_id(phys, parent, expected_vol)
    if after_id.token() != before_id.token():
        raise BrainError(ErrorCode.UNSAFE_PATH, "parent directory identity changed during verification")
    return after_id


def select_staging_base_and_pin(
    target_root: Path,
    data_root: Path,
    owner_id: str,
    os_: OsAdapters,
    phys: PhysicalFsPort,
    approved_vol: str,
    on_data_vol: bool,
    pre_target_parent_id: PhysicalObjectId | None,
    pre_data_root_id: PhysicalObjectId | None,
) -> tuple[Path, PhysicalObjectId]:
    """Select same- or cross-volume staging base and bind its parent identity across checks."""
    if on_data_vol:
        base = data_root / "apply_staging"
        pin = pin_verified_parent_dir(
            phys,
            data_root,
            approved_vol,
            os_,
            check_ancestors_target=data_root,
            check_object_problems=True,
            initial_id=pre_data_root_id,
        )
        return base, pin
    tag = hashlib.sha256(owner_id.encode("utf-8")).hexdigest()[:12]
    base = target_root.parent / f".ensemble-brain-apply-{tag}"
    pin = pin_verified_parent_dir(
        phys,
        base.parent,
        approved_vol,
        os_,
        initial_id=pre_target_parent_id,
        reject_links_target=target_root,
        reject_links_entries=[target_root.parent],
    )
    return base, pin
