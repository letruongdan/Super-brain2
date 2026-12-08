"""Win32 Job Object and suspended-process wrappers delegating OS calls to ``adapters.os._o9_win32_job``."""

from __future__ import annotations

import time

from superbrain.adapters.harness._process_identity import (
    ProcessIdentity,
    win32_creation_ticks_for_handle,
    win32_is_process_in_job,
)
from superbrain.adapters.os._o9_win32_job import (
    WIN32_CREATE_SUSPENDED,
    WIN32_JOB_DRAIN_TIMEOUT_S,
    WIN32_MAX_JOB_PIDS,
    win32_assign_kill_job_os,
    win32_close_job_os,
    win32_job_pids_os,
    win32_resume_process_status_os,
)

__all__ = [
    "WIN32_CREATE_SUSPENDED",
    "WIN32_JOB_DRAIN_TIMEOUT_S",
    "WIN32_MAX_JOB_PIDS",
    "win32_assign_kill_job",
    "win32_close_job",
    "win32_job_pids",
    "win32_resume_process",
    "win32_resume_process_status",
]


def win32_assign_kill_job(raw_handle: int, *, job_slot: list[int | None] | None = None) -> int | None:
    """Create a kill-on-close Win32 Job Object and assign ``raw_handle`` before resume."""
    return win32_assign_kill_job_os(raw_handle, job_slot=job_slot)


def win32_resume_process_status(pid: int, *, deadline_monotonic: float | None = None) -> tuple[bool, bool]:
    """Resume newly spawned suspended Win32 threads; return ``(fully_resumed, any_resumed)``."""
    return win32_resume_process_status_os(
        pid,
        deadline_monotonic=deadline_monotonic,
        monotonic_fn=lambda: time.monotonic(),
    )


def win32_resume_process(pid: int, *, deadline_monotonic: float | None = None) -> bool:
    """Resume all initial threads of a newly spawned suspended Win32 process within an optional deadline."""
    fully_resumed, _any = win32_resume_process_status(pid, deadline_monotonic=deadline_monotonic)
    return fully_resumed


def win32_job_pids(job: int) -> list[int] | None:
    """Return active PIDs reported inside ``job``, or ``None`` if query fails."""
    return win32_job_pids_os(job)


def win32_close_job(
    job: int | None,
    *,
    terminate: bool,
    collected: list[ProcessIdentity] | None = None,
    deadline_monotonic: float | None = None,
    job_slot: list[int | None] | None = None,
) -> bool:
    """Terminate/drain verified members of ``job`` under a shared wall-clock deadline and close handle once."""
    return win32_close_job_os(
        job,
        terminate=terminate,
        collected=collected,
        deadline_monotonic=deadline_monotonic,
        job_slot=job_slot,
        job_pids_fn=win32_job_pids,
        is_in_job_fn=win32_is_process_in_job,
        creation_ticks_fn=win32_creation_ticks_for_handle,
        monotonic_fn=lambda: time.monotonic(),
    )
