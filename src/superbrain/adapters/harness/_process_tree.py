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


def _lookup_env_ci(env: Mapping[str, str], key: str) -> str | None:
    if key in env:
        return env[key]
    if sys.platform == "win32":
        upper = key.upper()
        for existing_key, value in env.items():
            if existing_key.upper() == upper:
                return value
    return None


def _resolve_validated_stdin_dir(env: Mapping[str, str]) -> Path:
    for key in ("TMP", "TEMP", "TMPDIR"):
        cand = _lookup_env_ci(env, key)
        if cand is not None:
            if not isinstance(cand, str) or not cand.strip() or "\x00" in cand:
                raise BrainError(ErrorCode.INVALID_INPUT, "stdin scratch directory must be an existing non-symlink dir")
            cand_path = Path(cand)
            if cand_path.is_absolute() and is_valid_non_symlink_dir(cand_path):
                return cand_path
            raise BrainError(ErrorCode.INVALID_INPUT, "stdin scratch directory must be an existing non-symlink dir")
    raise BrainError(ErrorCode.INVALID_INPUT, "non-empty stdin requires an existing non-symlink scratch directory")


def _resolve_optional_scratch_dir(env: Mapping[str, str]) -> Path | None:
    if any(_lookup_env_ci(env, key) is not None for key in ("TMP", "TEMP", "TMPDIR")):
        return _resolve_validated_stdin_dir(env)
    return None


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


def _drain_terminated_popen(proc: subprocess.Popen[str], *, timeout_s: float = 1.0) -> None:
    remaining_s = max(0.0, float(timeout_s))
    if remaining_s <= 0:
        try:
            with contextlib.suppress(subprocess.SubprocessError, OSError):
                proc.kill()
                proc.poll()
        finally:
            if proc.stdin is not None:
                with contextlib.suppress(OSError):
                    proc.stdin.close()
        return
    drain_deadline = time.monotonic() + remaining_s
    try:
        proc.communicate(timeout=remaining_s)
    except (subprocess.TimeoutExpired, OSError):
        with contextlib.suppress(subprocess.SubprocessError, OSError):
            proc.kill()
            rem_wait = drain_deadline - time.monotonic()
            if rem_wait > 0:
                proc.wait(timeout=rem_wait)
            else:
                proc.poll()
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
    scratch_pin: PinnedScratchDir | None = None,
) -> BoundedProcessRunResult:
    """Run ``argv`` inside fail-closed OS containment and observe exit of the entire process tree."""
    if not argv or isinstance(deadline_s, bool) or not math.isfinite(deadline_s) or deadline_s <= 0:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid subprocess invocation parameters")
    if not cwd.is_dir():
        raise BrainError(ErrorCode.INVALID_INPUT, "review cwd must be an existing directory")

    stdin_scratch = _resolve_validated_stdin_dir(env) if stdin_text != "" else _resolve_optional_scratch_dir(env)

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
            cleanup_obs, _ = _finalize_cleanup_observation(
                collected,
                containment_established=False,
                drained_empty=False,
                timeout_s=max(0.0, cleanup_deadline - time.monotonic()),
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
        if run_deadline - time.monotonic() <= 0:
            raise subprocess.TimeoutExpired(proc.args, timeout=0.0)

        resumed, any_resumed = _resume_bounded_win32_process(proc.pid, deadline_monotonic=run_deadline)
        process_resumed = any_resumed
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
            cleanup_obs, _ = _finalize_cleanup_observation(
                collected,
                containment_established=False,
                drained_empty=False,
                timeout_s=max(0.0, cleanup_deadline - time.monotonic()),
            )
            return BoundedProcessRunResult(
                exit_code=None,
                timed_out=False,
                stdout="",
                stderr="",
                observed_identities=tuple(collected),
                cleanup_observation=cleanup_obs,
                containment_established=False,
                process_resumed=process_resumed,
            )

        process_resumed = True
        remaining_run_s = run_deadline - time.monotonic()
        if remaining_run_s <= 0:
            raise subprocess.TimeoutExpired(proc.args, timeout=0.0)
        stdout_text, stderr_text = proc.communicate(timeout=remaining_run_s)
        rc: int | None = int(proc.returncode)
        cleanup_deadline = time.monotonic() + WIN32_JOB_DRAIN_TIMEOUT_S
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
        cleanup_obs, full_contained = _finalize_cleanup_observation(
            collected,
            containment_established=containment_established,
            drained_empty=drained_empty,
            timeout_s=max(0.0, cleanup_deadline - time.monotonic()),
        )
        return BoundedProcessRunResult(
            exit_code=rc,
            timed_out=False,
            stdout=stdout_text,
            stderr=stderr_text,
            observed_identities=tuple(collected),
            cleanup_observation=cleanup_obs,
            containment_established=full_contained,
            process_resumed=process_resumed,
        )
    except subprocess.TimeoutExpired:
        cleanup_deadline = time.monotonic() + WIN32_JOB_DRAIN_TIMEOUT_S
        assert proc is not None
        drained_empty = _kill_process_tree(proc, win_job_slot, collected, deadline_monotonic=cleanup_deadline)
        _drain_terminated_popen(proc, timeout_s=max(0.0, cleanup_deadline - time.monotonic()))
        cleanup_completed = True
        cleanup_obs, full_contained = _finalize_cleanup_observation(
            collected,
            containment_established=containment_established,
            drained_empty=drained_empty,
            timeout_s=max(0.0, cleanup_deadline - time.monotonic()),
        )
        return BoundedProcessRunResult(
            exit_code=None,
            timed_out=True,
            stdout="",
            stderr="",
            observed_identities=tuple(collected),
            cleanup_observation=cleanup_obs,
            containment_established=full_contained,
            process_resumed=process_resumed,
        )
    except (OSError, subprocess.SubprocessError):
        cleanup_deadline = time.monotonic() + WIN32_JOB_DRAIN_TIMEOUT_S
        if proc is not None:
            drained_empty = _kill_process_tree(proc, win_job_slot, collected, deadline_monotonic=cleanup_deadline)
            _drain_terminated_popen(proc, timeout_s=max(0.0, cleanup_deadline - time.monotonic()))
        else:
            drained_empty = False
        cleanup_completed = True
        cleanup_obs, full_contained = _finalize_cleanup_observation(
            collected,
            containment_established=containment_established,
            drained_empty=drained_empty,
            timeout_s=max(0.0, cleanup_deadline - time.monotonic()),
        )
        return BoundedProcessRunResult(
            exit_code=None,
            timed_out=False,
            stdout="",
            stderr="",
            observed_identities=tuple(collected),
            cleanup_observation=cleanup_obs,
            containment_established=full_contained,
            process_resumed=process_resumed,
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
