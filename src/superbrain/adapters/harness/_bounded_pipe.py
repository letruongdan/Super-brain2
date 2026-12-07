"""Bounded pipe readers and deadline-aware wait helper for child subprocess capture (SP4-0)."""

from __future__ import annotations

import contextlib
import ctypes
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from ctypes import wintypes
from typing import IO

from superbrain.adapters.harness._process_identity import ProcessIdentity, ProcessTreeExitObservation


def _read_stream_bounded(
    stream: IO[str] | None,
    *,
    remaining_budget: list[int],
    budget_lock: threading.Lock,
    chunks: list[bytes],
    overflow_flag: list[bool],
    wake_event: threading.Event,
) -> None:
    if stream is None:
        return
    raw_reader = getattr(stream, "buffer", None)
    try:
        while True:
            with budget_lock:
                rem = remaining_budget[0]
            if overflow_flag[0] or rem < 0:
                return
            read_size = min(4096, rem + 1)
            if raw_reader is not None:
                read1_fn = getattr(raw_reader, "read1", None)
                raw_chunk = read1_fn(read_size) if callable(read1_fn) else raw_reader.read(read_size)
            else:
                read1_text = getattr(stream, "read1", None)
                raw_chunk = read1_text(read_size) if callable(read1_text) else stream.read(read_size)
            if not raw_chunk:
                return
            chunk_bytes = (
                raw_chunk if isinstance(raw_chunk, bytes) else str(raw_chunk).encode("utf-8", errors="replace")
            )
            with budget_lock:
                remaining_budget[0] -= len(chunk_bytes)
                over = remaining_budget[0] < 0
            if over:
                overflow_flag[0] = True
                wake_event.set()
                return
            chunks.append(chunk_bytes)
    except (OSError, ValueError):
        return


def _wait_proc_done(
    proc: subprocess.Popen[str],
    exit_slot: list[int | None],
    proc_done_event: threading.Event,
    wake_event: threading.Event,
) -> None:
    try:
        exit_slot[0] = int(proc.wait())
    except (OSError, subprocess.SubprocessError):
        exit_slot[0] = None
    finally:
        proc_done_event.set()
        wake_event.set()


def communicate_bounded_or_timeout(
    proc: subprocess.Popen[str],
    *,
    timeout_s: float,
    max_output_bytes: int,
    real_communicate: object,
) -> tuple[int | None, str, str, bool]:
    """Capture ``proc`` stdout/stderr within ``max_output_bytes`` and ``timeout_s``, flagging overflow."""
    deadline = time.monotonic() + max(0.0, timeout_s)
    if getattr(type(proc), "communicate", None) is not real_communicate:
        rem_s = deadline - time.monotonic()
        if rem_s <= 0:
            raise subprocess.TimeoutExpired(proc.args, timeout=timeout_s)
        stdout_text, stderr_text = proc.communicate(timeout=rem_s)
        if time.monotonic() >= deadline:
            raise subprocess.TimeoutExpired(proc.args, timeout=timeout_s)
        total = len((stdout_text or "").encode("utf-8", errors="replace")) + len(
            (stderr_text or "").encode("utf-8", errors="replace")
        )
        if time.monotonic() >= deadline:
            raise subprocess.TimeoutExpired(proc.args, timeout=timeout_s)
        if total > max_output_bytes:
            return int(proc.returncode), "", "", True
        return int(proc.returncode), stdout_text or "", stderr_text or "", False

    out_chunks: list[bytes] = []
    err_chunks: list[bytes] = []
    remaining_budget = [max_output_bytes]
    budget_lock = threading.Lock()
    overflow_flag = [False]
    exit_slot: list[int | None] = [None]
    proc_done_event = threading.Event()
    wake_event = threading.Event()

    t_out = threading.Thread(
        target=_read_stream_bounded,
        args=(proc.stdout,),
        kwargs={
            "remaining_budget": remaining_budget,
            "budget_lock": budget_lock,
            "chunks": out_chunks,
            "overflow_flag": overflow_flag,
            "wake_event": wake_event,
        },
        daemon=True,
    )
    t_err = threading.Thread(
        target=_read_stream_bounded,
        args=(proc.stderr,),
        kwargs={
            "remaining_budget": remaining_budget,
            "budget_lock": budget_lock,
            "chunks": err_chunks,
            "overflow_flag": overflow_flag,
            "wake_event": wake_event,
        },
        daemon=True,
    )
    t_wait = threading.Thread(target=_wait_proc_done, args=(proc, exit_slot, proc_done_event, wake_event), daemon=True)
    t_out.start()
    t_err.start()
    t_wait.start()
    while not proc_done_event.is_set() and not overflow_flag[0]:
        rem = deadline - time.monotonic()
        if rem <= 0:
            raise subprocess.TimeoutExpired(proc.args, timeout=timeout_s)
        wake_event.wait(timeout=rem)

    if time.monotonic() >= deadline:
        raise subprocess.TimeoutExpired(proc.args, timeout=timeout_s)
    if overflow_flag[0]:
        return exit_slot[0], "", "", True

    t_out.join(timeout=max(0.0, deadline - time.monotonic()))
    t_err.join(timeout=max(0.0, deadline - time.monotonic()))
    if t_out.is_alive() or t_err.is_alive() or time.monotonic() >= deadline:
        raise subprocess.TimeoutExpired(proc.args, timeout=timeout_s)
    if overflow_flag[0]:
        return exit_slot[0], "", "", True
    out_text = b"".join(out_chunks).decode("utf-8", errors="replace")
    err_text = b"".join(err_chunks).decode("utf-8", errors="replace")
    if time.monotonic() >= deadline:
        raise subprocess.TimeoutExpired(proc.args, timeout=timeout_s)
    return exit_slot[0], out_text, err_text, False


def finalize_cleanup_observation(
    collected: Sequence[ProcessIdentity],
    *,
    containment_established: bool,
    drained_empty: bool,
    timeout_s: float,
    observer_fn: Callable[..., ProcessTreeExitObservation],
) -> tuple[ProcessTreeExitObservation, bool]:
    """Verify tracked process-tree exit and fail closed if containment or job drain failed."""
    obs = observer_fn(collected, timeout_s=timeout_s)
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


def _safe_close_stream(stream: IO[str]) -> None:
    with contextlib.suppress(OSError, ValueError):
        stream.close()


def drain_terminated_popen(proc: subprocess.Popen[str], *, timeout_s: float = 1.0) -> None:
    """Drain or kill terminated ``Popen`` within ``timeout_s`` without blocking on inherited pipes."""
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
    if proc.stdin is not None:
        with contextlib.suppress(OSError):
            proc.stdin.close()
    if proc.poll() is None:
        with contextlib.suppress(subprocess.SubprocessError, OSError):
            proc.kill()
    rem_wait = drain_deadline - time.monotonic()
    with contextlib.suppress(subprocess.SubprocessError, OSError):
        if rem_wait > 0:
            proc.wait(timeout=rem_wait)
        else:
            proc.poll()
    if sys.platform == "win32":
        raw_handle = getattr(proc, "_handle", None)
        if raw_handle is not None:
            try:
                handle_int = int(raw_handle)
            except (TypeError, ValueError):
                handle_int = 0
            rem_os = drain_deadline - time.monotonic()
            if handle_int > 0 and rem_os > 0:
                wait_ms = max(1, int(rem_os * 1000))
                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
                k32.WaitForSingleObject.restype = wintypes.DWORD
                k32.WaitForSingleObject(wintypes.HANDLE(handle_int), wintypes.DWORD(wait_ms))
    if proc.poll() is not None:
        close_threads: list[threading.Thread] = []
        for stream in (proc.stdout, proc.stderr):
            if stream is None or drain_deadline - time.monotonic() <= 0:
                continue
            t_close = threading.Thread(target=_safe_close_stream, args=(stream,), daemon=True)
            try:
                t_close.start()
            except (RuntimeError, OSError):
                continue
            close_threads.append(t_close)
        for t_close in close_threads:
            rem_close = drain_deadline - time.monotonic()
            if rem_close <= 0:
                break
            t_close.join(timeout=rem_close)


__all__ = ["communicate_bounded_or_timeout", "drain_terminated_popen", "finalize_cleanup_observation"]
