"""Whether a file the owner signed a bootstrap for still holds what the brain wrote there (spec 11.1, 11.3)."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import ChangeProposal, ManagedFormat, ProposalTarget
from superbrain.ports.doctor import DoctorBootstrapDrift
from superbrain.ports.os import OsAdapters
from superbrain.ports.proposals import ConfigMergerPort
from superbrain.storage.cas import file_digest

__all__ = ["inspect_target"]

_REPARSE_POINT = 0x400
_MAX_TARGET_BYTES = 1_048_576  # a bootstrap neither reads nor writes a longer file


def _managed_part_intact(path: Path, target: ProposalTarget, config_merger: ConfigMergerPort | None) -> bool:
    """The rest of the file is the user's: what they change there is no drift, as ``bootstrap --outdated`` says too.

    Taking the part out is refused when it is not what was signed, so nothing else has to know how each format is read.
    """
    if config_merger is None or target.managed_format is ManagedFormat.RAW or target.managed_slice_digest is None:
        return False
    try:
        with open(path, "rb") as handle:
            raw = handle.read(_MAX_TARGET_BYTES + 1)
        if len(raw) > _MAX_TARGET_BYTES:
            return False
        config_merger.remove_slice(
            raw.decode("utf-8"),
            managed_format=target.managed_format,
            slice_id=target.slice_id,
            expected_slice_digest=target.managed_slice_digest,
        )
    except (BrainError, OSError, ValueError, RecursionError):
        return False
    return True


def inspect_target(
    prop: ChangeProposal, target: ProposalTarget, os_: OsAdapters, config_merger: ConfigMergerPort | None
) -> DoctorBootstrapDrift | None:
    """What is wrong with the file of ``target``, or ``None``."""
    path = Path(target.target_root) / Path(*target.normalized_rel_path.split("/"))

    def drift(reason: str, current_digest: str | None = None) -> DoctorBootstrapDrift:
        return DoctorBootstrapDrift(
            proposal_id=prop.proposal_id,
            target_root=target.target_root,
            rel_path=target.normalized_rel_path,
            reason=reason,
            current_digest=current_digest,
            expected_digest=target.replacement_digest,
        )

    if not os.path.lexists(path):
        return drift("target_missing")
    try:
        os_.paths.reject_links(path)
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode) or (getattr(st, "st_file_attributes", 0) & _REPARSE_POINT) != 0:
            raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe link")
        if not stat.S_ISREG(st.st_mode):
            raise BrainError(ErrorCode.INVALID_INPUT, "not a regular file")
        actual = file_digest(path)
    except BrainError:
        return drift("unsafe_target")
    if actual == target.replacement_digest or _managed_part_intact(path, target, config_merger):
        return None
    return drift("content_drift", actual)
