"""O9 read-only review host receipt verification, isolated environment builder, and guarded runner (SP4-0)."""

from __future__ import annotations

import math
import os
import signal
import subprocess
import sys
from collections.abc import Callable, Mapping
from collections.abc import Set as AbstractSet
from datetime import UTC, datetime
from pathlib import Path

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.skill_review import (
    REVIEW_HOST_RECEIPT_SCHEMA_VERSION,
    O9ProbeKind,
    O9ProbeObservation,
    ReviewHostReceipt,
    ReviewProfileFingerprint,
    ReviewProfileState,
    ReviewProfileVerdict,
    ReviewReceiptKind,
    ReviewRunRequest,
    ReviewRunResult,
)

REQUIRED_O9_PROBES: tuple[O9ProbeKind, ...] = tuple(O9ProbeKind)
_MAX_FUTURE_SKEW_S = 60.0
_FORBIDDEN_ENV_PREFIXES = ("SUPERBRAIN_", "BRAIN_")
_FORBIDDEN_ENV_EXACT = frozenset({"SUPERBRAIN", "BRAIN"})
_WIN32_RUNTIME_ENV_KEYS = (
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "PATH",
    "PATHEXT",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "OS",
    "SYSTEMDRIVE",
)
_POSIX_RUNTIME_ENV_KEYS = ("PATH", "LANG", "LC_ALL")

SpawnCallable = Callable[..., tuple[int | None, bool, str, str]]


def _is_forbidden_env_key(key: str) -> bool:
    upper = key.strip().upper()
    return upper.startswith(_FORBIDDEN_ENV_PREFIXES) or upper in _FORBIDDEN_ENV_EXACT


def _validate_env_key(key: object) -> str:
    if not isinstance(key, str) or not key or "=" in key or "\x00" in key or _is_forbidden_env_key(key):
        raise BrainError(ErrorCode.INVALID_INPUT, "forbidden or invalid review environment key")
    return key


def _parse_utc_iso(value: str) -> datetime | None:
    if not value.endswith("Z"):
        return None
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


def verify_review_host_receipt(
    receipt: ReviewHostReceipt | None,
    *,
    current_fingerprint: ReviewProfileFingerprint,
    registered_observer_channels: AbstractSet[str],
    allow_fixture: bool = False,
    now: datetime | None = None,
    max_age_s: float | None = None,
) -> ReviewProfileVerdict:
    """Fail-closed verification of O9 receipt integrity, channel trust, recipient completeness, and drift."""
    if receipt is None:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "receipt_missing")
    if receipt.schema_version != REVIEW_HOST_RECEIPT_SCHEMA_VERSION:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "schema_version_mismatch")
    if receipt.compute_digest() != receipt.receipt_digest:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "invalid_receipt_digest")
    if not allow_fixture and receipt.receipt_kind is not ReviewReceiptKind.NATIVE:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "fixture_receipt_not_allowed")
    if receipt.observer_channel_id not in registered_observer_channels:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "observer_channel_unregistered")
    if (
        not receipt.fingerprint.recipient_profile.is_complete
        or not current_fingerprint.recipient_profile.is_complete
    ):
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "incomplete_recipient_profile")

    rfp = receipt.fingerprint
    if rfp.os_name != current_fingerprint.os_name:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "os_changed")
    if rfp.harness_id != current_fingerprint.harness_id:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "harness_changed")
    if rfp.host_version != current_fingerprint.host_version:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "host_version_changed")
    if rfp.command_argv != current_fingerprint.command_argv:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "command_argv_changed")
    if rfp.profile_config_digest != current_fingerprint.profile_config_digest:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "profile_config_digest_changed")
    if rfp.recipient_profile.segment_key() != current_fingerprint.recipient_profile.segment_key():
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "recipient_profile_changed")

    if max_age_s is not None:
        if (
            isinstance(max_age_s, bool)
            or not math.isfinite(max_age_s)
            or max_age_s <= 0
            or now is None
            or now.tzinfo is None
        ):
            return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "receipt_expired")
        observed_dt = _parse_utc_iso(receipt.observed_at)
        if observed_dt is None:
            return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "receipt_expired")
        age_s = (now.astimezone(UTC) - observed_dt).total_seconds()
        if age_s < -_MAX_FUTURE_SKEW_S or age_s > max_age_s:
            return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "receipt_expired")

    by_kind: dict[O9ProbeKind, O9ProbeObservation] = {}
    for probe in receipt.probes:
        if probe.probe_kind in by_kind:
            return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "duplicate_probe")
        by_kind[probe.probe_kind] = probe

    missing = tuple(kind for kind in REQUIRED_O9_PROBES if kind not in by_kind)
    if missing:
        return ReviewProfileVerdict(
            ReviewProfileState.UNKNOWN,
            "missing_required_probes",
            missing_probes=missing,
        )

    failed = tuple(kind for kind in REQUIRED_O9_PROBES if not by_kind[kind].passed)
    if failed:
        return ReviewProfileVerdict(
            ReviewProfileState.UNSUPPORTED,
            "probe_failed",
            failed_probes=failed,
        )

    return ReviewProfileVerdict(ReviewProfileState.VERIFIED, "verified")


def _lookup_env_value(base_env: Mapping[str, str], key: str) -> str | None:
    if key in base_env:
        return base_env[key]
    if sys.platform == "win32":
        upper = key.upper()
        for existing_key, value in base_env.items():
            if existing_key.upper() == upper:
                return value
    return None


def build_isolated_review_env(
    base_env: Mapping[str, str],
    *,
    scratch_dir: Path,
    allowed_keys: tuple[str, ...] = (),
    extra_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Construct a minimal allowlisted environment stripped of brain credentials and data-root paths."""
    if not isinstance(scratch_dir, Path):
        raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be a Path")
    isolated: dict[str, str] = {}
    runtime_keys = _WIN32_RUNTIME_ENV_KEYS if sys.platform == "win32" else _POSIX_RUNTIME_ENV_KEYS
    for key in runtime_keys:
        value = _lookup_env_value(base_env, key)
        if value is not None and "\x00" not in value:
            isolated[key] = value

    for raw_key in allowed_keys:
        key = _validate_env_key(raw_key)
        value = _lookup_env_value(base_env, key)
        if value is not None and "\x00" not in value:
            isolated[key] = value

    if extra_env is not None:
        for raw_key, raw_val in extra_env.items():
            key = _validate_env_key(raw_key)
            if not isinstance(raw_val, str) or "\x00" in raw_val:
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid isolated env value")
            isolated[key] = raw_val

    resolved_scratch = str(scratch_dir.resolve())
    isolated["TMP"] = resolved_scratch
    isolated["TEMP"] = resolved_scratch
    isolated["TMPDIR"] = resolved_scratch
    return isolated


def _assign_win32_kill_job(proc: subprocess.Popen[str]) -> int | None:
    if sys.platform != "win32":
        return None
    raw_handle = getattr(proc, "_handle", None)
    if isinstance(raw_handle, bool) or not isinstance(raw_handle, int) or raw_handle <= 0:
        return None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    class _IoCounters(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]

    class _BasicLimit(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _ExtendedLimit(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimit),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = _ExtendedLimit()
    info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        kernel32.CloseHandle(job)
        return None
    if not kernel32.AssignProcessToJobObject(job, raw_handle):
        kernel32.CloseHandle(job)
        return None
    return int(job)


def _close_win32_job(job: int | None, *, terminate: bool) -> None:
    if job is None or sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateJobObject.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    try:
        if terminate:
            kernel32.TerminateJobObject(wintypes.HANDLE(job), 1)
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(job))


def _kill_process_tree(proc: subprocess.Popen[str], win_job: int | None) -> None:
    if sys.platform == "win32":
        if win_job is not None:
            _close_win32_job(win_job, terminate=True)
        try:
            proc.kill()
        except OSError:
            return
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            try:
                proc.kill()
            except OSError:
                return


def spawn_bounded_process(
    argv: tuple[str, ...],
    *,
    cwd: Path,
    env: Mapping[str, str],
    stdin_text: str,
    deadline_s: float,
) -> tuple[int | None, bool, str, str]:
    """Run ``argv`` with explicit shell-free process tree isolation and hard deadline termination."""
    if not argv or not math.isfinite(deadline_s) or deadline_s <= 0:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid subprocess invocation parameters")
    if not cwd.is_dir():
        raise BrainError(ErrorCode.INVALID_INPUT, "review cwd must be an existing directory")

    win_flags = 0
    start_new_session = False
    if sys.platform == "win32":
        win_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        start_new_session = True

    win_job: int | None = None
    try:
        proc = subprocess.Popen(
            list(argv),
            cwd=str(cwd),
            env=dict(env),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            creationflags=win_flags,
            start_new_session=start_new_session,
        )
    except (OSError, subprocess.SubprocessError):
        return (None, False, "", "")

    timed_out = False
    try:
        win_job = _assign_win32_kill_job(proc)
        stdout_text, stderr_text = proc.communicate(input=stdin_text, timeout=deadline_s)
        rc: int | None = int(proc.returncode)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_process_tree(proc, win_job)
        win_job = None
        try:
            proc.communicate(timeout=2.0)
        except (subprocess.TimeoutExpired, OSError):
            try:
                proc.kill()
                proc.wait(timeout=2.0)
            except (subprocess.SubprocessError, OSError):
                rc = None
        return (None, True, "", "")
    except (OSError, subprocess.SubprocessError):
        _kill_process_tree(proc, win_job)
        win_job = None
        return (None, False, "", "")
    finally:
        if win_job is not None:
            _close_win32_job(win_job, terminate=timed_out)

    return (rc, False, stdout_text, stderr_text)


class GuardedReviewRunner:
    """Production gate ensuring unverified or drifted profiles never spawn a subprocess."""

    def __init__(
        self,
        *,
        registered_observer_channels: AbstractSet[str],
        base_env: Mapping[str, str] | None = None,
        spawn_fn: SpawnCallable | None = None,
        max_age_s: float | None = None,
    ) -> None:
        self._registered_observer_channels = frozenset(registered_observer_channels)
        self._base_env = dict(os.environ) if base_env is None else dict(base_env)
        self._spawn_fn: SpawnCallable = spawn_bounded_process if spawn_fn is None else spawn_fn
        self._max_age_s = max_age_s

    def run(
        self,
        *,
        receipt: ReviewHostReceipt | None,
        current_fingerprint: ReviewProfileFingerprint,
        request: ReviewRunRequest,
        now: datetime | None = None,
    ) -> ReviewRunResult:
        verdict = verify_review_host_receipt(
            receipt,
            current_fingerprint=current_fingerprint,
            registered_observer_channels=self._registered_observer_channels,
            allow_fixture=False,
            now=now,
            max_age_s=self._max_age_s,
        )
        if verdict.state is not ReviewProfileState.VERIFIED:
            return ReviewRunResult(
                spawned=False,
                verdict=verdict,
                exit_code=None,
                timed_out=False,
                output_path=None,
                fallback_reason="profile_unverified",
            )

        isolated_env = build_isolated_review_env(
            self._base_env,
            scratch_dir=request.scratch_dir,
            allowed_keys=request.allowed_env_keys,
            extra_env=request.extra_env,
        )
        exit_code, timed_out, _stdout, _stderr = self._spawn_fn(
            current_fingerprint.command_argv,
            cwd=request.input_dir,
            env=isolated_env,
            stdin_text=request.prompt_text,
            deadline_s=request.deadline_s,
        )
        candidate_output = request.scratch_dir / "review_output.json"
        output_path = candidate_output if candidate_output.is_file() else None
        fallback_reason: str | None = None
        if timed_out:
            fallback_reason = "deadline_exceeded"
        elif exit_code != 0:
            fallback_reason = "runner_failed"

        return ReviewRunResult(
            spawned=True,
            verdict=verdict,
            exit_code=exit_code,
            timed_out=timed_out,
            output_path=output_path,
            fallback_reason=fallback_reason,
        )


__all__ = [
    "REQUIRED_O9_PROBES",
    "GuardedReviewRunner",
    "SpawnCallable",
    "build_isolated_review_env",
    "spawn_bounded_process",
    "verify_review_host_receipt",
]
