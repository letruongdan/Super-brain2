"""O9 read-only review host receipt verification, isolated environment builder, and guarded runner (SP4-0)."""

from __future__ import annotations

import math
import os
import sys
from collections.abc import Callable, Mapping
from collections.abc import Set as AbstractSet
from datetime import UTC, datetime
from pathlib import Path

from superbrain.adapters.harness._process_identity import (
    ProcessIdentity,
    ProcessTreeExitObservation,
    capture_process_identity,
    is_process_identity_alive,
    observe_process_tree_exit,
    process_started_at_for_pid,
)
from superbrain.adapters.harness._process_tree import (
    BoundedProcessRunResult,
    is_valid_non_symlink_dir,
    spawn_bounded_process,
    spawn_bounded_process_observed,
)
from superbrain.adapters.harness._scratch_pin import (
    is_reparse_or_symlink as is_reparse_or_symlink,
)
from superbrain.adapters.harness._scratch_pin import open_pinned_scratch_dir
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
_PROFILE_BOUND_ENV_PREFIXES = (
    "ANTHROPIC_",
    "OPENAI_",
    "OPENROUTER_",
    "CLAUDE_",
    "CODEX_",
    "XDG_",
    "MCP_",
    "GIT_",
    "SSH_",
    "NODE_",
    "PYTHON",
    "LD_",
    "DYLD_",
    "SSL_",
    "UV_",
    "PIP_",
    "NPM_",
    "LC_",
)
_PROFILE_BOUND_ENV_EXACT = frozenset(
    {
        "HOME",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMDATA",
        "PATH",
        "PATHEXT",
        "COMSPEC",
        "SHELL",
        "SYSTEMROOT",
        "WINDIR",
        "SYSTEMDRIVE",
        "OS",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
        "LANG",
        "TMP",
        "TEMP",
        "TMPDIR",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "FTP_PROXY",
        "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
        "VIRTUAL_ENV",
    }
)
_ISOLATED_HOME_ENV_KEYS = frozenset({"HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "CODEX_HOME"})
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


def _is_profile_bound_env_key(key: str) -> bool:
    upper = key.strip().upper()
    return upper.startswith(_PROFILE_BOUND_ENV_PREFIXES) or upper in _PROFILE_BOUND_ENV_EXACT


def _validate_env_key(key: object) -> str:
    if (
        not isinstance(key, str)
        or not key
        or key != key.strip()
        or any(ch.isspace() for ch in key)
        or "=" in key
        or "\x00" in key
        or _is_forbidden_env_key(key)
    ):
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


def _is_valid_win32_deadline_detail(detail_code: str) -> bool:
    prefix = "ok_win32_job_contained_n"
    if not detail_code.startswith(prefix):
        return False
    suffix = detail_code[len(prefix) :]
    return suffix.isdigit() and int(suffix) >= 1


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

    failed = tuple(
        kind
        for kind in REQUIRED_O9_PROBES
        if not by_kind[kind].passed
        or (
            kind is O9ProbeKind.DEADLINE_CLEANUP
            and rfp.os_name == "win32"
            and not _is_valid_win32_deadline_detail(by_kind[kind].detail_code)
        )
    )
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
    isolated_home_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Construct a minimal allowlisted environment stripped of brain credentials and profile overrides."""
    if not isinstance(scratch_dir, Path) or not is_valid_non_symlink_dir(scratch_dir):
        raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be an existing non-symlink directory")
    isolated: dict[str, str] = {}
    runtime_keys = _WIN32_RUNTIME_ENV_KEYS if sys.platform == "win32" else _POSIX_RUNTIME_ENV_KEYS
    for key in runtime_keys:
        value = _lookup_env_value(base_env, key)
        if value is not None and "\x00" not in value:
            isolated[key] = value

    if isolated_home_env is not None:
        for raw_key, raw_val in isolated_home_env.items():
            key = _validate_env_key(raw_key)
            if key.upper() not in _ISOLATED_HOME_ENV_KEYS:
                raise BrainError(ErrorCode.INVALID_INPUT, "isolated_home_env may only bind home directory vars")
            if not isinstance(raw_val, str) or not raw_val or "\x00" in raw_val:
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid isolated_home_env directory value")
            dir_path = Path(raw_val)
            if not is_valid_non_symlink_dir(dir_path):
                raise BrainError(ErrorCode.INVALID_INPUT, "isolated_home_env values must be existing non-symlink dirs")
            isolated[key] = str(dir_path.resolve(strict=True))

    for raw_key in allowed_keys:
        key = _validate_env_key(raw_key)
        if _is_profile_bound_env_key(key):
            raise BrainError(ErrorCode.INVALID_INPUT, "profile-bound review environment key cannot be overridden")
        value = _lookup_env_value(base_env, key)
        if value is not None and "\x00" not in value:
            isolated[key] = value

    if extra_env is not None:
        for raw_key, raw_val in extra_env.items():
            key = _validate_env_key(raw_key)
            if _is_profile_bound_env_key(key):
                raise BrainError(ErrorCode.INVALID_INPUT, "profile-bound review environment key cannot be overridden")
            if not isinstance(raw_val, str) or "\x00" in raw_val:
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid isolated env value")
            isolated[key] = raw_val

    try:
        resolved_path = scratch_dir.resolve(strict=True)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be an existing non-symlink directory") from exc
    if not is_valid_non_symlink_dir(resolved_path):
        raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be an existing non-symlink directory")
    resolved_scratch = str(resolved_path)
    isolated["TMP"] = resolved_scratch
    isolated["TEMP"] = resolved_scratch
    isolated["TMPDIR"] = resolved_scratch
    return isolated


class GuardedReviewRunner:
    """Production gate ensuring unverified or drifted profiles never spawn a subprocess."""

    def __init__(
        self,
        *,
        registered_observer_channels: AbstractSet[str],
        base_env: Mapping[str, str] | None = None,
        spawn_fn: SpawnCallable | None = None,
        max_age_s: float | None = None,
        authorized_env: Mapping[str, str] | None = None,
    ) -> None:
        self._registered_observer_channels = frozenset(registered_observer_channels)
        self._base_env = dict(os.environ) if base_env is None else dict(base_env)
        self._custom_spawn_fn: SpawnCallable | None = spawn_fn
        self._max_age_s = max_age_s
        validated_auth: dict[str, str] = {}
        if authorized_env is not None:
            for raw_k, raw_v in authorized_env.items():
                key = _validate_env_key(raw_k)
                if key.upper() in {"TMP", "TEMP", "TMPDIR"}:
                    raise BrainError(ErrorCode.INVALID_INPUT, "authorized_env must not override TMP/TEMP/TMPDIR")
                if not isinstance(raw_v, str) or "\x00" in raw_v:
                    raise BrainError(ErrorCode.INVALID_INPUT, "invalid authorized_env value")
                validated_auth[key] = raw_v
        self._authorized_env = validated_auth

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

        override_keys: list[str] = []
        for raw_key in request.allowed_env_keys:
            override_keys.append(_validate_env_key(raw_key))
        if request.extra_env is not None:
            for raw_key, raw_val in request.extra_env.items():
                key = _validate_env_key(raw_key)
                if not isinstance(raw_val, str) or "\x00" in raw_val:
                    raise BrainError(ErrorCode.INVALID_INPUT, "invalid isolated env value")
                override_keys.append(key)
        if any(_is_profile_bound_env_key(k) for k in override_keys):
            return ReviewRunResult(
                spawned=False,
                verdict=ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "unverified_env_override"),
                exit_code=None,
                timed_out=False,
                output_path=None,
                fallback_reason="unverified_env_override",
            )

        if not is_valid_non_symlink_dir(request.scratch_dir):
            raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be an existing non-symlink directory")
        if current_fingerprint.os_name != sys.platform:
            return ReviewRunResult(
                spawned=False,
                verdict=ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "host_os_mismatch"),
                exit_code=None,
                timed_out=False,
                output_path=None,
                fallback_reason="host_os_mismatch",
            )
        if sys.platform != "win32":
            return ReviewRunResult(
                spawned=False,
                verdict=verdict,
                exit_code=None,
                timed_out=False,
                output_path=None,
                fallback_reason="job_containment_unavailable",
            )

        with open_pinned_scratch_dir(request.scratch_dir) as scratch_pin:
            pinned_scratch = scratch_pin.resolved_path

            isolated_env = build_isolated_review_env(
                self._base_env,
                scratch_dir=pinned_scratch,
                allowed_keys=request.allowed_env_keys,
                extra_env=request.extra_env,
            )
            if self._authorized_env:
                isolated_env.update(self._authorized_env)
                resolved_scratch_str = str(pinned_scratch)
                isolated_env["TMP"] = resolved_scratch_str
                isolated_env["TEMP"] = resolved_scratch_str
                isolated_env["TMPDIR"] = resolved_scratch_str

            candidate_output = pinned_scratch / "review_output.json"
            if not scratch_pin.verify_path_matches(request.scratch_dir) or not scratch_pin.delete_regular_child(
                "review_output.json"
            ):
                return ReviewRunResult(
                    spawned=False,
                    verdict=verdict,
                    exit_code=None,
                    timed_out=False,
                    output_path=None,
                    fallback_reason="unsafe_output_path",
                )
            if not scratch_pin.verify_path_matches(request.scratch_dir):
                return ReviewRunResult(
                    spawned=False,
                    verdict=verdict,
                    exit_code=None,
                    timed_out=False,
                    output_path=None,
                    fallback_reason="unsafe_output_path",
                )

            if self._custom_spawn_fn is None:
                run_res = spawn_bounded_process_observed(
                    current_fingerprint.command_argv,
                    cwd=request.input_dir,
                    env=isolated_env,
                    stdin_text=request.prompt_text,
                    deadline_s=request.deadline_s,
                )
                detail = run_res.cleanup_observation.detail_code
                if detail in {"job_containment_unavailable", "spawn_failed"}:
                    return ReviewRunResult(
                        spawned=False,
                        verdict=verdict,
                        exit_code=None,
                        timed_out=False,
                        output_path=None,
                        fallback_reason=detail,
                    )
                if not run_res.containment_established or not run_res.cleanup_observation.passed:
                    reason = detail if not run_res.cleanup_observation.passed else "job_containment_unavailable"
                    return ReviewRunResult(
                        spawned=True,
                        verdict=verdict,
                        exit_code=None,
                        timed_out=run_res.timed_out,
                        output_path=None,
                        fallback_reason=reason,
                    )
                exit_code = run_res.exit_code
                timed_out = run_res.timed_out
            else:
                exit_code, timed_out, _stdout, _stderr = self._custom_spawn_fn(
                    current_fingerprint.command_argv,
                    cwd=request.input_dir,
                    env=isolated_env,
                    stdin_text=request.prompt_text,
                    deadline_s=request.deadline_s,
                )
                if exit_code is None and not timed_out:
                    return ReviewRunResult(
                        spawned=False,
                        verdict=verdict,
                        exit_code=None,
                        timed_out=False,
                        output_path=None,
                        fallback_reason="runner_failed",
                    )

            output_path: Path | None = None
            fallback_reason: str | None = None
            if timed_out:
                fallback_reason = "deadline_exceeded"
            elif exit_code != 0:
                fallback_reason = "runner_failed"
            else:
                child_state = scratch_pin.inspect_regular_child("review_output.json", candidate_output)
                if child_state == "unsafe":
                    fallback_reason = "unsafe_output_path"
                elif child_state == "valid":
                    output_path = candidate_output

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
    "BoundedProcessRunResult",
    "GuardedReviewRunner",
    "ProcessIdentity",
    "ProcessTreeExitObservation",
    "SpawnCallable",
    "build_isolated_review_env",
    "capture_process_identity",
    "is_process_identity_alive",
    "observe_process_tree_exit",
    "process_started_at_for_pid",
    "spawn_bounded_process",
    "spawn_bounded_process_observed",
    "verify_review_host_receipt",
]
