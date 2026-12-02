"""Volume and physical-identity checks for staged directory creation in ``_review_apply_ops``."""

from __future__ import annotations

from pathlib import Path

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import PhysicalFsPort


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
