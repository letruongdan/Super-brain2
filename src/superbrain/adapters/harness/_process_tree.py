"""Bounded subprocess execution and Win32 Job Object containment for O9 review runs."""

from __future__ import annotations

import contextlib
import math
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from superbrain.adapters.harness._process_identity import (
    ProcessIdentity,
    ProcessTreeExitObservation,
    capture_process_identity,
    filetime_ticks_to_utc_rfc3339,
    observe_process_tree_exit,
    win32_creation_ticks_for_handle,
)
from superbrain.adapters.harness._win32_job import (
    WIN32_CREATE_SUSPENDED,
    WIN32_JOB_DRAIN_TIMEOUT_S,
    win32_assign_kill_job,
    win32_close_job,
    win32_job_pids,
    win32_resume_process,
)
from superbrain.core.errors import BrainError, ErrorCode


@dataclass(frozen=True)
class BoundedProcessRunResult:
    """Outcome of ``spawn_bounded_process_observed`` including tracked process-tree cleanup."""

    exit_code: int | None
    timed_out: bool
    stdout: str
    stderr: str
    observed_identities: tuple[ProcessIdentity, ...]
    cleanup_observation: ProcessTreeExitObservation
    containment_established: bool = False


def _capture_popen_root_identity(proc: subprocess.Popen[str]) -> ProcessIdentity | None:
    if sys.platform == "win32":
        raw_handle = getattr(proc, "_handle", None)
        if not isinstance(raw_handle, bool) and isinstance(raw_handle, int) and raw_handle > 0:
            ticks = win32_creation_ticks_for_handle(raw_handle)
            if ticks is not None:
                return ProcessIdentity(pid=proc.pid, started_at=filetime_ticks_to_utc_rfc3339(ticks))
    return capture_process_identity(proc.pid)


def _assign_win32_kill_job(proc: subprocess.Popen[str]) -> int | None:
    raw_handle = getattr(proc, "_handle", None)
    if isinstance(raw_handle, bool) or not isinstance(raw_handle, int) or raw_handle <= 0:
        return None
    return win32_assign_kill_job(raw_handle)


def _resume_win32_process(pid: int) -> bool:
    return win32_resume_process(pid)


def _win32_job_pids(job: int) -> list[int] | None:
    return win32_job_pids(job)


def _close_win32_job(
    job: int | None,
    *,
    terminate: bool,
    collected: list[ProcessIdentity] | None = None,
    deadline_monotonic: float | None = None,
) -> bool:
    return win32_close_job(
        job,
        terminate=terminate,
        collected=collected,
        deadline_monotonic=deadline_monotonic,
    )


def is_reparse_or_symlink(path: Path) -> bool:
    """Return True if ``path`` itself is a POSIX symlink or Windows symlink/junction reparse point."""
    if path.is_symlink():
        return True
    try:
        st = path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return bool(reparse_flag and (attrs & reparse_flag))


def is_valid_non_symlink_dir(path: Path) -> bool:
    """Return True iff ``path`` exists as a real non-symlink/non-junction directory."""
    if not isinstance(path, Path) or is_reparse_or_symlink(path):
        return False
    return path.is_dir()


def _resolve_validated_stdin_dir(env: Mapping[str, str]) -> Path:
    for key in ("TMP", "TEMP", "TMPDIR"):
        cand = env.get(key)
        if cand is not None:
            cand_path = Path(cand)
            if is_valid_non_symlink_dir(cand_path):
                return cand_path
            raise BrainError(ErrorCode.INVALID_INPUT, "stdin scratch directory must be an existing non-symlink dir")
    raise BrainError(ErrorCode.INVALID_INPUT, "non-empty stdin requires an existing non-symlink scratch directory")


def _prepare_stdin_source(
    stdin_text: str,
    scratch_dir: Path | None,
) -> tuple[int | IO[bytes], IO[bytes] | None]:
    if stdin_text == "":
        return subprocess.DEVNULL, None
    if scratch_dir is None or not is_valid_non_symlink_dir(scratch_dir):
        raise BrainError(ErrorCode.INVALID_INPUT, "non-empty stdin requires an existing non-symlink scratch directory")
    fh = tempfile.TemporaryFile(mode="w+b", dir=str(scratch_dir))
    try:
        fh.write(stdin_text.encode("utf-8"))
        fh.flush()
        fh.seek(0)
    except BaseException:
        fh.close()
        raise
    return fh, fh


def _kill_process_tree(
    proc: subprocess.Popen[str],
    win_job: int | None,
    collected: list[ProcessIdentity] | None = None,
    *,
    deadline_monotonic: float | None = None,
) -> bool:
    if sys.platform != "win32":
        return False
    drained = (
        _close_win32_job(
            win_job,
            terminate=True,
            collected=collected,
            deadline_monotonic=deadline_monotonic,
        )
        if win_job is not None
        else False
    )
    with contextlib.suppress(OSError):
        proc.kill()
    return drained


def _drain_terminated_popen(proc: subprocess.Popen[str], *, timeout_s: float = 1.0) -> None:
    wait_s = max(0.01, float(timeout_s))
    try:
        proc.communicate(timeout=wait_s)
    except (subprocess.TimeoutExpired, OSError):
        with contextlib.suppress(subprocess.SubprocessError, OSError):
            proc.kill()
            proc.wait(timeout=min(0.25, wait_s))
        # Do not call stdout.close()/stderr.close() after TimeoutExpired: Python's
        # communicate() reader thread holds the BufferedReader lock while any surviving
        # descendant keeps the write end open, which would block past the cutoff.
        if proc.stdin is not None:
            with contextlib.suppress(OSError):
                proc.stdin.close()
        return
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is not None:
            with contextlib.suppress(OSError):
                stream.close()


def _finalize_cleanup_observation(
    collected: Sequence[ProcessIdentity],
    *,
    containment_established: bool,
    drained_empty: bool,
    timeout_s: float,
) -> tuple[ProcessTreeExitObservation, bool]:
    obs = observe_process_tree_exit(collected, timeout_s=timeout_s)
    if not containment_established:
        detail = "job_containment_unavailable" if obs.passed else obs.detail_code
        return (
            ProcessTreeExitObservation(
                passed=False,
                detail_code=detail,
                observed_identities=obs.observed_identities,
                surviving_identities=obs.surviving_identities,
                unverifiable_identities=obs.unverifiable_identities,
            ),
            False,
        )
    if not drained_empty:
        detail = "job_drain_incomplete" if obs.passed else obs.detail_code
        return (
            ProcessTreeExitObservation(
                passed=False,
                detail_code=detail,
                observed_identities=obs.observed_identities,
                surviving_identities=obs.surviving_identities,
                unverifiable_identities=obs.unverifiable_identities,
            ),
            False,
        )
    return obs, obs.passed


def spawn_bounded_process_observed(
    argv: tuple[str, ...],
    *,
    cwd: Path,
    env: Mapping[str, str],
    stdin_text: str,
    deadline_s: float,
) -> BoundedProcessRunResult:
    """Run ``argv`` inside fail-closed OS containment and observe exit of the entire process tree."""
    if not argv or isinstance(deadline_s, bool) or not math.isfinite(deadline_s) or deadline_s <= 0:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid subprocess invocation parameters")
    if not cwd.is_dir():
        raise BrainError(ErrorCode.INVALID_INPUT, "review cwd must be an existing directory")

    stdin_scratch = _resolve_validated_stdin_dir(env) if stdin_text != "" else None

    if sys.platform != "win32":
        return BoundedProcessRunResult(
            exit_code=None,
            timed_out=False,
            stdout="",
            stderr="",
            observed_identities=(),
            cleanup_observation=ProcessTreeExitObservation(
                passed=False,
                detail_code="job_containment_unavailable",
            ),
            containment_established=False,
        )

    win_flags = (
        getattr(subprocess, "CREATE_NO_WINDOW", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | WIN32_CREATE_SUSPENDED
    )

    run_deadline = time.monotonic() + float(deadline_s)
    stdin_handle: IO[bytes] | None = None
    proc: subprocess.Popen[str] | None = None
    win_job: int | None = None
    root_identity: ProcessIdentity | None = None
    collected: list[ProcessIdentity] = []
    cleanup_completed = False
    containment_established = False
    try:
        stdin_arg, stdin_handle = _prepare_stdin_source(stdin_text, stdin_scratch)
        if run_deadline - time.monotonic() <= 0:
            cleanup_completed = True
            return BoundedProcessRunResult(
                exit_code=None,
                timed_out=False,
                stdout="",
                stderr="",
                observed_identities=(),
                cleanup_observation=ProcessTreeExitObservation(passed=False, detail_code="spawn_failed"),
                containment_established=False,
            )
        try:
            proc = subprocess.Popen(
                list(argv),
                cwd=str(cwd),
                env=dict(env),
                stdin=stdin_arg,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
                creationflags=win_flags,
            )
        except (OSError, subprocess.SubprocessError):
            cleanup_completed = True
            return BoundedProcessRunResult(
                exit_code=None,
                timed_out=False,
                stdout="",
                stderr="",
                observed_identities=(),
                cleanup_observation=ProcessTreeExitObservation(passed=False, detail_code="spawn_failed"),
                containment_established=False,
            )

        root_identity = _capture_popen_root_identity(proc)
        collected = [root_identity] if root_identity is not None else []
        win_job = _assign_win32_kill_job(proc)
        resumed = _resume_win32_process(proc.pid) if win_job is not None else False
        if win_job is None or not resumed:
            cleanup_deadline = time.monotonic() + WIN32_JOB_DRAIN_TIMEOUT_S
            if win_job is not None:
                _close_win32_job(win_job, terminate=True, collected=collected, deadline_monotonic=cleanup_deadline)
                win_job = None
            with contextlib.suppress(OSError):
                proc.kill()
            _drain_terminated_popen(proc, timeout_s=max(0.05, cleanup_deadline - time.monotonic()))
            cleanup_completed = True
            cleanup_obs, _ = _finalize_cleanup_observation(
                collected,
                containment_established=False,
                drained_empty=False,
                timeout_s=max(0.01, cleanup_deadline - time.monotonic()),
            )
            return BoundedProcessRunResult(
                exit_code=None,
                timed_out=False,
                stdout="",
                stderr="",
                observed_identities=tuple(collected),
                cleanup_observation=cleanup_obs,
                containment_established=False,
            )
        containment_established = True

        stdout_text, stderr_text = proc.communicate(timeout=max(0.001, run_deadline - time.monotonic()))
        rc: int | None = int(proc.returncode)
        cleanup_deadline = time.monotonic() + WIN32_JOB_DRAIN_TIMEOUT_S
        job_pids = _win32_job_pids(win_job)
        should_terminate = bool(job_pids is None or job_pids)
        drained_empty = _close_win32_job(
            win_job,
            terminate=should_terminate,
            collected=collected,
            deadline_monotonic=cleanup_deadline,
        )
        win_job = None
        cleanup_completed = True
        cleanup_obs, full_contained = _finalize_cleanup_observation(
            collected,
            containment_established=containment_established,
            drained_empty=drained_empty,
            timeout_s=max(0.01, cleanup_deadline - time.monotonic()),
        )
        return BoundedProcessRunResult(
            exit_code=rc,
            timed_out=False,
            stdout=stdout_text,
            stderr=stderr_text,
            observed_identities=tuple(collected),
            cleanup_observation=cleanup_obs,
            containment_established=full_contained,
        )
    except subprocess.TimeoutExpired:
        cleanup_deadline = time.monotonic() + WIN32_JOB_DRAIN_TIMEOUT_S
        assert proc is not None
        drained_empty = _kill_process_tree(proc, win_job, collected, deadline_monotonic=cleanup_deadline)
        win_job = None
        _drain_terminated_popen(proc, timeout_s=max(0.05, cleanup_deadline - time.monotonic()))
        cleanup_completed = True
        cleanup_obs, full_contained = _finalize_cleanup_observation(
            collected,
            containment_established=containment_established,
            drained_empty=drained_empty,
            timeout_s=max(0.01, cleanup_deadline - time.monotonic()),
        )
        return BoundedProcessRunResult(
            exit_code=None,
            timed_out=True,
            stdout="",
            stderr="",
            observed_identities=tuple(collected),
            cleanup_observation=cleanup_obs,
            containment_established=full_contained,
        )
    except (OSError, subprocess.SubprocessError):
        cleanup_deadline = time.monotonic() + WIN32_JOB_DRAIN_TIMEOUT_S
        if proc is not None:
            drained_empty = _kill_process_tree(proc, win_job, collected, deadline_monotonic=cleanup_deadline)
            win_job = None
            _drain_terminated_popen(proc, timeout_s=max(0.05, cleanup_deadline - time.monotonic()))
        else:
            drained_empty = False
        cleanup_completed = True
        cleanup_obs, full_contained = _finalize_cleanup_observation(
            collected,
            containment_established=containment_established,
            drained_empty=drained_empty,
            timeout_s=max(0.01, cleanup_deadline - time.monotonic()),
        )
        return BoundedProcessRunResult(
            exit_code=None,
            timed_out=False,
            stdout="",
            stderr="",
            observed_identities=tuple(collected),
            cleanup_observation=cleanup_obs,
            containment_established=full_contained,
        )
    finally:
        if win_job is not None:
            _close_win32_job(win_job, terminate=True)
            win_job = None
        if proc is not None and not cleanup_completed:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                proc.kill()
            _drain_terminated_popen(proc, timeout_s=0.25)
        if stdin_handle is not None:
            with contextlib.suppress(OSError):
                stdin_handle.close()


def spawn_bounded_process(
    argv: tuple[str, ...],
    *,
    cwd: Path,
    env: Mapping[str, str],
    stdin_text: str,
    deadline_s: float,
) -> tuple[int | None, bool, str, str]:
    """Run ``argv`` with explicit shell-free process tree isolation and hard deadline termination."""
    res = spawn_bounded_process_observed(
        argv,
        cwd=cwd,
        env=env,
        stdin_text=stdin_text,
        deadline_s=deadline_s,
    )
    if not res.containment_established or not res.cleanup_observation.passed:
        return (None, res.timed_out, "", "")
    return (res.exit_code, res.timed_out, res.stdout, res.stderr)
