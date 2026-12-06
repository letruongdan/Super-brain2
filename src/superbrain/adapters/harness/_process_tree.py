"""Bounded subprocess execution and Win32 Job Object containment for O9 review runs."""

from __future__ import annotations

import contextlib
import math
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from superbrain.adapters.harness._bounded_pipe import (
    communicate_bounded_or_timeout,
    drain_terminated_popen,
    finalize_cleanup_observation,
)
from superbrain.adapters.harness._env_isolation import resolve_validated_scratch_env_dir
from superbrain.adapters.harness._process_identity import (
    ProcessIdentity,
    ProcessTreeExitObservation,
    capture_process_identity,
    filetime_ticks_to_utc_rfc3339,
    observe_process_tree_exit,
    win32_creation_ticks_for_handle,
)
from superbrain.adapters.harness._scratch_pin import (
    PinnedScratchDir,
    open_pinned_scratch_dir,
)
from superbrain.adapters.harness._scratch_pin import (
    is_reparse_or_symlink as is_reparse_or_symlink,
)
from superbrain.adapters.harness._scratch_pin import (
    is_valid_non_symlink_dir as is_valid_non_symlink_dir,
)
from superbrain.adapters.harness._win32_job import (
    WIN32_CREATE_SUSPENDED,
    WIN32_JOB_DRAIN_TIMEOUT_S,
    win32_assign_kill_job,
    win32_close_job,
    win32_job_pids,
    win32_resume_process,
    win32_resume_process_status,
)
from superbrain.core.errors import BrainError, ErrorCode

_drain_terminated_popen = drain_terminated_popen

MAX_PROCESS_OUTPUT_BYTES = 2 * 1024 * 1024
_REAL_POPEN_COMMUNICATE = subprocess.Popen.communicate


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
    process_resumed: bool = False
    process_fully_resumed: bool = False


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


_DEFAULT_ASSIGN_WIN32_KILL_JOB = _assign_win32_kill_job


def _acquire_owned_win32_job(proc: subprocess.Popen[str], job_slot: list[int | None]) -> None:
    if _assign_win32_kill_job is _DEFAULT_ASSIGN_WIN32_KILL_JOB:
        raw_handle = getattr(proc, "_handle", None)
        if isinstance(raw_handle, bool) or not isinstance(raw_handle, int) or raw_handle <= 0:
            job_slot[0] = None
            return
        win32_assign_kill_job(raw_handle, job_slot=job_slot)
        return
    job_slot[0] = _assign_win32_kill_job(proc)


def _resume_win32_process(pid: int) -> bool:
    return win32_resume_process(pid)


_DEFAULT_RESUME_WIN32_PROCESS = _resume_win32_process


def _resume_bounded_win32_process(pid: int, *, deadline_monotonic: float) -> tuple[bool, bool]:
    if _resume_win32_process is _DEFAULT_RESUME_WIN32_PROCESS:
        return win32_resume_process_status(pid, deadline_monotonic=deadline_monotonic)
    resumed = bool(_resume_win32_process(pid))
    return (resumed, resumed)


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


_DEFAULT_CLOSE_WIN32_JOB = _close_win32_job


def _close_owned_win32_job(
    job_slot: list[int | None],
    *,
    terminate: bool,
    collected: list[ProcessIdentity] | None = None,
    deadline_monotonic: float | None = None,
) -> bool:
    if job_slot[0] is None:
        return False
    if _close_win32_job is _DEFAULT_CLOSE_WIN32_JOB:
        return win32_close_job(
            job_slot[0],
            terminate=terminate,
            collected=collected,
            deadline_monotonic=deadline_monotonic,
            job_slot=job_slot,
        )
    job = job_slot[0]
    try:
        return _close_win32_job(
            job,
            terminate=terminate,
            collected=collected,
            deadline_monotonic=deadline_monotonic,
        )
    finally:
        job_slot[0] = None


def _write_stdin_with_pin(pin: PinnedScratchDir, scratch_dir: Path, stdin_text: str) -> tuple[IO[bytes], IO[bytes]]:
    if not pin.verify_path_matches(scratch_dir):
        raise BrainError(
            ErrorCode.INVALID_INPUT, "non-empty stdin requires an existing non-symlink scratch directory"
        )
    fh = pin.create_delete_on_close_binary_file()
    try:
        fh.write(stdin_text.encode("utf-8"))
        fh.flush()
        fh.seek(0)
    except BaseException:
        fh.close()
        raise
    return fh, fh


def _prepare_stdin_source(
    stdin_text: str,
    scratch_dir: Path | None,
    *,
    scratch_pin: PinnedScratchDir | None = None,
) -> tuple[int | IO[bytes], IO[bytes] | None]:
    if stdin_text == "":
        return subprocess.DEVNULL, None
    if scratch_dir is None:
        raise BrainError(ErrorCode.INVALID_INPUT, "non-empty stdin requires an existing non-symlink scratch directory")
    if scratch_pin is not None:
        return _write_stdin_with_pin(scratch_pin, scratch_dir, stdin_text)
    with open_pinned_scratch_dir(scratch_dir) as pin:
        return _write_stdin_with_pin(pin, scratch_dir, stdin_text)


def _kill_process_tree(
    proc: subprocess.Popen[str],
    win_job_slot: list[int | None],
    collected: list[ProcessIdentity] | None = None,
    *,
    deadline_monotonic: float | None = None,
) -> bool:
    if sys.platform != "win32":
        return False
    drained = False
    try:
        drained = _close_owned_win32_job(
            win_job_slot,
            terminate=True,
            collected=collected,
            deadline_monotonic=deadline_monotonic,
        )
    except (OSError, subprocess.SubprocessError):
        drained = False
    finally:
        with contextlib.suppress(OSError):
            proc.kill()
    return drained


def _finalize_cleanup_observation(
    collected: Sequence[ProcessIdentity],
    *,
    containment_established: bool,
    drained_empty: bool,
    timeout_s: float,
) -> tuple[ProcessTreeExitObservation, bool]:
    return finalize_cleanup_observation(
        collected,
        containment_established=containment_established,
        drained_empty=drained_empty,
        timeout_s=timeout_s,
        observer_fn=observe_process_tree_exit,
    )


def _build_observed_result(
    *,
    exit_code: int | None,
    timed_out: bool,
    stdout: str,
    stderr: str,
    collected: Sequence[ProcessIdentity],
    containment_established: bool,
    drained_empty: bool,
    cleanup_deadline: float,
    process_resumed: bool,
    process_fully_resumed: bool,
    override_detail_code: str | None = None,
) -> BoundedProcessRunResult:
    cleanup_obs, full_contained = _finalize_cleanup_observation(
        collected,
        containment_established=containment_established,
        drained_empty=drained_empty,
        timeout_s=max(0.0, cleanup_deadline - time.monotonic()),
    )
    if override_detail_code is not None:
        cleanup_obs = ProcessTreeExitObservation(
            passed=False,
            detail_code=override_detail_code,
            observed_identities=cleanup_obs.observed_identities,
            surviving_identities=cleanup_obs.surviving_identities,
            unverifiable_identities=cleanup_obs.unverifiable_identities,
        )
    return BoundedProcessRunResult(
        exit_code=exit_code,
        timed_out=timed_out,
        stdout=stdout,
        stderr=stderr,
        observed_identities=tuple(collected),
        cleanup_observation=cleanup_obs,
        containment_established=full_contained,
        process_resumed=process_resumed,
        process_fully_resumed=process_fully_resumed,
    )


def spawn_bounded_process_observed(
    argv: tuple[str, ...],
    *,
    cwd: Path,
    env: Mapping[str, str],
    stdin_text: str,
    deadline_s: float,
    scratch_pin: PinnedScratchDir | None = None,
    max_output_bytes: int = MAX_PROCESS_OUTPUT_BYTES,
) -> BoundedProcessRunResult:
    """Run ``argv`` inside fail-closed OS containment and observe exit of the entire process tree."""
    if (
        not argv
        or isinstance(deadline_s, bool)
        or not math.isfinite(deadline_s)
        or deadline_s <= 0
        or isinstance(max_output_bytes, bool)
        or not isinstance(max_output_bytes, int)
        or max_output_bytes <= 0
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid subprocess invocation parameters")
    if not cwd.is_dir():
        raise BrainError(ErrorCode.INVALID_INPUT, "review cwd must be an existing directory")

    stdin_scratch = resolve_validated_scratch_env_dir(env, required=(stdin_text != ""))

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
    win_job_slot: list[int | None] = [None]
    root_identity: ProcessIdentity | None = None
    collected: list[ProcessIdentity] = []
    cleanup_completed = False
    containment_established = False
    process_resumed = False
    process_fully_resumed = False
    local_pin = (
        open_pinned_scratch_dir(stdin_scratch)
        if scratch_pin is None and stdin_scratch is not None
        else None
    )
    active_pin = scratch_pin if scratch_pin is not None else local_pin
    try:
        if active_pin is not None and stdin_scratch is not None and not active_pin.verify_path_matches(stdin_scratch):
            raise BrainError(
                ErrorCode.INVALID_INPUT,
                "stdin scratch directory must match pinned scratch directory",
            )
        stdin_arg, stdin_handle = _prepare_stdin_source(stdin_text, stdin_scratch, scratch_pin=active_pin)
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
        _acquire_owned_win32_job(proc, win_job_slot)
        if win_job_slot[0] is None:
            cleanup_deadline = time.monotonic() + WIN32_JOB_DRAIN_TIMEOUT_S
            with contextlib.suppress(OSError):
                proc.kill()
            _drain_terminated_popen(proc, timeout_s=max(0.0, cleanup_deadline - time.monotonic()))
            cleanup_completed = True
            return _build_observed_result(
                exit_code=None,
                timed_out=False,
                stdout="",
                stderr="",
                collected=collected,
                containment_established=False,
                drained_empty=False,
                cleanup_deadline=cleanup_deadline,
                process_resumed=False,
                process_fully_resumed=False,
            )

        containment_established = True
        if run_deadline - time.monotonic() <= 0:
            raise subprocess.TimeoutExpired(proc.args, timeout=0.0)

        resumed, any_resumed = _resume_bounded_win32_process(proc.pid, deadline_monotonic=run_deadline)
        process_resumed = any_resumed
        process_fully_resumed = bool(resumed) and (run_deadline - time.monotonic() > 0)
        if not resumed:
            if run_deadline - time.monotonic() <= 0:
                raise subprocess.TimeoutExpired(proc.args, timeout=0.0)
            cleanup_deadline = time.monotonic() + WIN32_JOB_DRAIN_TIMEOUT_S
            _close_owned_win32_job(
                win_job_slot,
                terminate=True,
                collected=collected,
                deadline_monotonic=cleanup_deadline,
            )
            with contextlib.suppress(OSError):
                proc.kill()
            _drain_terminated_popen(proc, timeout_s=max(0.0, cleanup_deadline - time.monotonic()))
            cleanup_completed = True
            return _build_observed_result(
                exit_code=None,
                timed_out=False,
                stdout="",
                stderr="",
                collected=collected,
                containment_established=False,
                drained_empty=False,
                cleanup_deadline=cleanup_deadline,
                process_resumed=process_resumed,
                process_fully_resumed=False,
            )

        process_resumed = True
        remaining_run_s = run_deadline - time.monotonic()
        process_fully_resumed = remaining_run_s > 0
        if remaining_run_s <= 0:
            raise subprocess.TimeoutExpired(proc.args, timeout=0.0)
        rc, stdout_text, stderr_text, output_overflow = communicate_bounded_or_timeout(
            proc,
            timeout_s=remaining_run_s,
            max_output_bytes=max_output_bytes,
            real_communicate=_REAL_POPEN_COMMUNICATE,
        )
        cleanup_deadline = time.monotonic() + WIN32_JOB_DRAIN_TIMEOUT_S
        if output_overflow:
            drained_empty = _kill_process_tree(proc, win_job_slot, collected, deadline_monotonic=cleanup_deadline)
            _drain_terminated_popen(proc, timeout_s=max(0.0, cleanup_deadline - time.monotonic()))
            cleanup_completed = True
            return _build_observed_result(
                exit_code=None,
                timed_out=False,
                stdout="",
                stderr="",
                collected=collected,
                containment_established=containment_established,
                drained_empty=drained_empty,
                cleanup_deadline=cleanup_deadline,
                process_resumed=process_resumed,
                process_fully_resumed=process_fully_resumed,
                override_detail_code="process_output_limit_exceeded",
            )
        assert win_job_slot[0] is not None
        job_pids = _win32_job_pids(win_job_slot[0])
        should_terminate = bool(job_pids is None or job_pids)
        drained_empty = _close_owned_win32_job(
            win_job_slot,
            terminate=should_terminate,
            collected=collected,
            deadline_monotonic=cleanup_deadline,
        )
        cleanup_completed = True
        return _build_observed_result(
            exit_code=rc,
            timed_out=False,
            stdout=stdout_text,
            stderr=stderr_text,
            collected=collected,
            containment_established=containment_established,
            drained_empty=drained_empty,
            cleanup_deadline=cleanup_deadline,
            process_resumed=process_resumed,
            process_fully_resumed=process_fully_resumed,
        )
    except subprocess.TimeoutExpired:
        cleanup_deadline = time.monotonic() + WIN32_JOB_DRAIN_TIMEOUT_S
        assert proc is not None
        drained_empty = _kill_process_tree(proc, win_job_slot, collected, deadline_monotonic=cleanup_deadline)
        _drain_terminated_popen(proc, timeout_s=max(0.0, cleanup_deadline - time.monotonic()))
        cleanup_completed = True
        return _build_observed_result(
            exit_code=None,
            timed_out=True,
            stdout="",
            stderr="",
            collected=collected,
            containment_established=containment_established,
            drained_empty=drained_empty,
            cleanup_deadline=cleanup_deadline,
            process_resumed=process_resumed,
            process_fully_resumed=process_fully_resumed,
        )
    except (OSError, subprocess.SubprocessError):
        cleanup_deadline = time.monotonic() + WIN32_JOB_DRAIN_TIMEOUT_S
        if proc is not None:
            drained_empty = _kill_process_tree(proc, win_job_slot, collected, deadline_monotonic=cleanup_deadline)
            _drain_terminated_popen(proc, timeout_s=max(0.0, cleanup_deadline - time.monotonic()))
        else:
            drained_empty = False
        cleanup_completed = True
        return _build_observed_result(
            exit_code=None,
            timed_out=False,
            stdout="",
            stderr="",
            collected=collected,
            containment_established=containment_established,
            drained_empty=drained_empty,
            cleanup_deadline=cleanup_deadline,
            process_resumed=process_resumed,
            process_fully_resumed=process_fully_resumed,
        )
    finally:
        with contextlib.ExitStack() as teardown:
            if local_pin is not None:
                teardown.callback(local_pin.__exit__, None, None, None)
            if stdin_handle is not None:
                teardown.callback(_close_stdin_handle_ignore_oserror, stdin_handle)
            if proc is not None and not cleanup_completed:
                teardown.callback(_cleanup_popen_teardown, proc)
            teardown.callback(_close_owned_win32_job, win_job_slot, terminate=True)


def _cleanup_popen_teardown(proc: subprocess.Popen[str]) -> None:
    try:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            proc.kill()
    finally:
        _drain_terminated_popen(proc, timeout_s=0.25)


def _close_stdin_handle_ignore_oserror(handle: IO[bytes]) -> None:
    with contextlib.suppress(OSError):
        handle.close()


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
