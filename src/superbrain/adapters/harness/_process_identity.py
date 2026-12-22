"""OS process creation-time identity, descendant snapshot discovery, and exit observation."""

from __future__ import annotations

import math
import time
from collections.abc import Sequence
from typing import Any

from superbrain.adapters.os._o9_process_identity import (
    ProcessIdentity,
    ProcessProbeState,
    ProcessTreeExitObservation,
    collect_descendant_identities_os,
    filetime_ticks_to_utc_rfc3339,
    probe_process_alive_os,
    process_started_at_for_pid_os,
    started_at_to_floor_ticks,
    terminate_single_verified_identity_os,
    win32_creation_ticks_for_handle_os,
    win32_creation_ticks_for_pid_os,
    win32_inherited_parent_pid_os,
    win32_is_process_in_job_os,
    win32_kernel32,
    win32_snapshot_process_parents_os,
)
from superbrain.core.errors import BrainError, ErrorCode

_started_at_to_floor_ticks = started_at_to_floor_ticks

__all__ = [
    "ProcessIdentity",
    "ProcessProbeState",
    "ProcessTreeExitObservation",
    "capture_process_identity",
    "collect_descendant_identities",
    "filetime_ticks_to_utc_rfc3339",
    "is_process_identity_alive",
    "observe_process_tree_exit",
    "probe_process_alive",
    "process_started_at_for_pid",
    "terminate_verified_identities",
    "win32_creation_ticks_for_handle",
    "win32_is_process_in_job",
]


def _win32_kernel32() -> Any:
    return win32_kernel32()


def win32_is_process_in_job(handle: int, job: int) -> bool:
    """Return True iff the open Win32 process ``handle`` is currently assigned to ``job``."""
    return win32_is_process_in_job_os(handle, job)


def _win32_inherited_parent_pid(handle: int) -> int | None:
    return win32_inherited_parent_pid_os(handle)


def win32_creation_ticks_for_handle(handle: int) -> int | None:
    """Return raw 100ns FILETIME creation ticks for an open Win32 process handle."""
    return win32_creation_ticks_for_handle_os(handle, kernel32_factory=_win32_kernel32)


def _win32_creation_ticks_for_pid(pid: int) -> int | None:
    return win32_creation_ticks_for_pid_os(
        pid,
        kernel32_factory=_win32_kernel32,
        creation_ticks_fn=win32_creation_ticks_for_handle,
    )


def _win32_snapshot_process_parents() -> dict[int, int] | None:
    return win32_snapshot_process_parents_os(kernel32_factory=_win32_kernel32)


def process_started_at_for_pid(pid: int) -> str | None:
    """Return canonical UTC RFC3339 OS creation timestamp for ``pid``, or ``None`` if unavailable."""
    return process_started_at_for_pid_os(pid, creation_ticks_for_pid_fn=_win32_creation_ticks_for_pid)


def capture_process_identity(pid: int) -> ProcessIdentity | None:
    """Capture ``ProcessIdentity(pid, started_at)`` for a live process, or ``None``."""
    started = process_started_at_for_pid(pid)
    return ProcessIdentity(pid=pid, started_at=started) if started is not None else None


def probe_process_alive(identity: ProcessIdentity) -> ProcessProbeState:
    """Inspect OS process table by ``(pid, started_at)``; returns ``exited``, ``alive``, or ``unverifiable``."""
    return probe_process_alive_os(
        identity,
        kernel32_factory=_win32_kernel32,
        creation_ticks_fn=win32_creation_ticks_for_handle,
        snapshot_parents_fn=_win32_snapshot_process_parents,
    )


def is_process_identity_alive(identity: ProcessIdentity) -> bool:
    """Fail-closed liveness check: returns ``False`` ONLY when OS proves ``identity`` exited."""
    if not isinstance(identity, ProcessIdentity):
        raise BrainError(ErrorCode.INVALID_INPUT, "identity must be a ProcessIdentity")
    return probe_process_alive(identity) != "exited"


def observe_process_tree_exit(
    identities: Sequence[ProcessIdentity],
    *,
    timeout_s: float = 0.5,
) -> ProcessTreeExitObservation:
    """Verify via OS PID + creation-time identity that every process in ``identities`` exited."""
    if (
        isinstance(timeout_s, bool)
        or not isinstance(timeout_s, (int, float))
        or not math.isfinite(timeout_s)
        or timeout_s < 0
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, "timeout_s must be a non-negative finite number")
    unique: list[ProcessIdentity] = []
    seen: set[tuple[int, str]] = set()
    for item in identities:
        if not isinstance(item, ProcessIdentity):
            raise BrainError(ErrorCode.INVALID_INPUT, "identities must contain ProcessIdentity values")
        key = (item.pid, item.started_at)
        if key not in seen:
            seen.add(key)
            unique.append(item)

    if not unique:
        return ProcessTreeExitObservation(passed=False, detail_code="no_process_identities_observed")

    timeout_val = max(0.0, float(timeout_s))
    deadline = time.monotonic() + timeout_val
    alive: list[ProcessIdentity] = []
    unverifiable: list[ProcessIdentity] = []
    completed_pass = False
    while True:
        if completed_pass and time.monotonic() >= deadline:
            break
        pass_alive: list[ProcessIdentity] = []
        pass_unverifiable: list[ProcessIdentity] = []
        prev_alive = set(alive)
        budget_exhausted = False
        for idx, ident in enumerate(unique):
            if timeout_val <= 0 or time.monotonic() >= deadline:
                for rem in unique[idx:]:
                    if rem in prev_alive:
                        pass_alive.append(rem)
                    else:
                        pass_unverifiable.append(rem)
                budget_exhausted = True
                break
            state = probe_process_alive(ident)
            if state == "alive":
                pass_alive.append(ident)
            elif state == "unverifiable":
                pass_unverifiable.append(ident)
        alive, unverifiable = pass_alive, pass_unverifiable
        completed_pass = True
        if not alive and not unverifiable:
            return ProcessTreeExitObservation(passed=True, detail_code="ok", observed_identities=tuple(unique))
        remaining = deadline - time.monotonic()
        if budget_exhausted or remaining <= 0:
            break
        time.sleep(min(0.01, remaining))

    detail_code = "process_tree_survived" if alive else "process_identity_unverifiable"
    return ProcessTreeExitObservation(
        passed=False,
        detail_code=detail_code,
        observed_identities=tuple(unique),
        surviving_identities=tuple(alive),
        unverifiable_identities=tuple(unverifiable),
    )


def collect_descendant_identities(
    seeds: Sequence[ProcessIdentity],
    *,
    job_handle: int | None = None,
) -> list[ProcessIdentity]:
    """Discover descendant process identities of ``seeds`` verifying creator/job membership + creation time."""
    return collect_descendant_identities_os(
        seeds,
        job_handle=job_handle,
        snapshot_parents_fn=_win32_snapshot_process_parents,
        kernel32_factory=_win32_kernel32,
        is_in_job_fn=win32_is_process_in_job,
        creation_ticks_fn=win32_creation_ticks_for_handle,
        inherited_ppid_fn=_win32_inherited_parent_pid,
        capture_identity_fn=capture_process_identity,
    )


def terminate_verified_identities(
    identities: Sequence[ProcessIdentity],
    *,
    job_handle: int | None = None,
) -> None:
    """Terminate only processes whose live ``(pid, started_at)`` (and optional job) still match ``identities``."""
    for ident in identities:
        if probe_process_alive(ident) != "alive":
            continue
        terminate_single_verified_identity_os(
            ident,
            job_handle=job_handle,
            kernel32_factory=_win32_kernel32,
            is_in_job_fn=win32_is_process_in_job,
            creation_ticks_fn=win32_creation_ticks_for_handle,
            capture_identity_fn=capture_process_identity,
        )
