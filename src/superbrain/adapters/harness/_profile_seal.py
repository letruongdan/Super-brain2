"""Sealed profile-binding dataclass, receipt placeholder matching, and config digest seal helpers (SP4-0)."""

from __future__ import annotations

import contextlib
import hmac
import os
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from superbrain.adapters.harness._profile_config_checks import is_pinned_regular_file
from superbrain.adapters.harness._scratch_pin import _has_valid_object_id, open_pinned_scratch_dir
from superbrain.adapters.harness._scratch_win32 import (
    USE_WIN32_HANDLES,
    win_close_handle,
    win_open_pinned_readonly_file,
    win_physical_id_or_raise,
    win_read_handle_bytes,
)
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.os import PhysicalObjectId

_BINDING_SEAL: object = object()
_BINDING_SECRET: bytes = os.urandom(32)


def _compute_seal_mac(
    *,
    fingerprint_digest: str,
    profile_config_digest: str,
    executable_path: Path,
    executable_sha256: str,
    authorized_env_digest: str,
    receipt_digest: str,
    pinned_files: tuple[tuple[Path, str], ...],
    expected_mcp_config_sha256: str | None,
    profile_config_base_items: tuple[tuple[str, JsonValue], ...],
) -> str:
    payload = canonical_json(
        {
            "fingerprint_digest": fingerprint_digest,
            "profile_config_digest": profile_config_digest,
            "executable_path": str(executable_path),
            "executable_sha256": executable_sha256,
            "authorized_env_digest": authorized_env_digest,
            "receipt_digest": receipt_digest,
            "pinned_files": [[str(p), s] for p, s in pinned_files],
            "expected_mcp_config_sha256": expected_mcp_config_sha256,
            "profile_config_base_items": [[k, v] for k, v in profile_config_base_items],
        }
    )
    return hmac.new(_BINDING_SECRET, payload, "sha256").hexdigest()


@dataclass(frozen=True)
class VerifiedReviewOutput:
    """Immutable run-owned output identity and bytes captured under physical scratch pin."""

    output_path: Path
    output_sha256: str
    dir_physical_id: PhysicalObjectId
    file_physical_id: PhysicalObjectId
    content_bytes: bytes


@dataclass(frozen=True)
class AuthorizedProfileBinding:
    """Cryptographic binding linking verified receipt, executable, config files, and authorized_env."""

    fingerprint_digest: str
    profile_config_digest: str
    executable_path: Path
    executable_sha256: str
    authorized_env_digest: str
    receipt_digest: str
    pinned_files: tuple[tuple[Path, str], ...] = ()
    expected_mcp_config_sha256: str | None = None
    profile_config_base_items: tuple[tuple[str, JsonValue], ...] = ()
    _seal: object = field(default=None, repr=False, compare=False)
    _seal_mac: str = field(default="", repr=False, compare=False)

    def __post_init__(self) -> None:
        if not verify_binding_seal(self):
            raise BrainError(ErrorCode.INVALID_INPUT, "profile binding requires sealed construction")


def verify_binding_seal(binding: AuthorizedProfileBinding) -> bool:
    """Return True if ``binding`` carries the private module seal and valid runtime MAC."""
    if not isinstance(binding, AuthorizedProfileBinding):
        return False
    if binding._seal is not _BINDING_SEAL or not binding.receipt_digest or not binding._seal_mac:
        return False
    expected = _compute_seal_mac(
        fingerprint_digest=binding.fingerprint_digest,
        profile_config_digest=binding.profile_config_digest,
        executable_path=binding.executable_path,
        executable_sha256=binding.executable_sha256,
        authorized_env_digest=binding.authorized_env_digest,
        receipt_digest=binding.receipt_digest,
        pinned_files=binding.pinned_files,
        expected_mcp_config_sha256=binding.expected_mcp_config_sha256,
        profile_config_base_items=binding.profile_config_base_items,
    )
    return hmac.compare_digest(binding._seal_mac, expected)


def create_sealed_profile_binding(
    *,
    fingerprint_digest: str,
    profile_config_digest: str,
    executable_path: Path,
    executable_sha256: str,
    authorized_env_digest: str,
    receipt_digest: str,
    pinned_files: tuple[tuple[Path, str], ...],
    expected_mcp_config_sha256: str | None,
    profile_config_base_items: tuple[tuple[str, JsonValue], ...],
) -> AuthorizedProfileBinding:
    """Create a sealed ``AuthorizedProfileBinding`` tagged with this module's private sentinel and MAC."""
    seal_mac = _compute_seal_mac(
        fingerprint_digest=fingerprint_digest,
        profile_config_digest=profile_config_digest,
        executable_path=executable_path,
        executable_sha256=executable_sha256,
        authorized_env_digest=authorized_env_digest,
        receipt_digest=receipt_digest,
        pinned_files=pinned_files,
        expected_mcp_config_sha256=expected_mcp_config_sha256,
        profile_config_base_items=profile_config_base_items,
    )
    return AuthorizedProfileBinding(
        fingerprint_digest=fingerprint_digest,
        profile_config_digest=profile_config_digest,
        executable_path=executable_path,
        executable_sha256=executable_sha256,
        authorized_env_digest=authorized_env_digest,
        receipt_digest=receipt_digest,
        pinned_files=pinned_files,
        expected_mcp_config_sha256=expected_mcp_config_sha256,
        profile_config_base_items=profile_config_base_items,
        _seal=_BINDING_SEAL,
        _seal_mac=seal_mac,
    )


def compute_executable_bound_config_digest(
    base_config: Mapping[str, JsonValue],
    *,
    executable_path: Path,
    executable_sha256: str,
) -> str:
    """Compute canonical ``profile_config_digest`` pinning non-secret config plus resolved exe path and bytes."""
    resolved = executable_path.resolve(strict=True)
    payload: dict[str, JsonValue] = {
        **base_config,
        "executable_path_sha256": digest_bytes(str(resolved).encode("utf-8")),
        "executable_sha256": executable_sha256,
    }
    return digest_bytes(canonical_json(payload))


def open_pinned_readonly_bytes(
    file_path: Path,
    *,
    failure_reason: str,
    stack: contextlib.ExitStack,
) -> tuple[Path, bytes]:
    """Open and lock regular file with Win32 share-read handle (or verified regular read on non-win32)."""
    if not is_pinned_regular_file(file_path):
        raise BrainError(ErrorCode.INVALID_INPUT, failure_reason)
    try:
        resolved = file_path.resolve(strict=True)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, failure_reason) from exc
    if not is_pinned_regular_file(resolved):
        raise BrainError(ErrorCode.INVALID_INPUT, failure_reason)
    if not USE_WIN32_HANDLES:
        try:
            return resolved, resolved.read_bytes()
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, failure_reason) from exc
    try:
        raw_h = win_open_pinned_readonly_file(resolved)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, failure_reason) from exc
    stack.callback(win_close_handle, raw_h)
    try:
        cid = win_physical_id_or_raise(raw_h, resolved)
        if cid.is_link or cid.is_dir or not _has_valid_object_id(cid):
            raise BrainError(ErrorCode.INVALID_INPUT, failure_reason)
        return resolved, win_read_handle_bytes(raw_h)
    except (OSError, BrainError) as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, failure_reason) from exc


@contextlib.contextmanager
def pin_readonly_files_for_launch(
    expected_files: Mapping[Path, str] | Sequence[tuple[Path, str]],
    *,
    failure_reason: str = "pinned_config_drifted",
) -> Iterator[None]:
    """Hold non-writable/non-deletable Win32 read handles on expected files across child launch."""
    items: Sequence[tuple[Path, str]] = (
        tuple(expected_files.items()) if isinstance(expected_files, Mapping) else tuple(expected_files)
    )
    with contextlib.ExitStack() as stack:
        for file_path, expected_sha in items:
            _, raw_bytes = open_pinned_readonly_bytes(file_path, failure_reason=failure_reason, stack=stack)
            if digest_bytes(raw_bytes) != expected_sha:
                raise BrainError(ErrorCode.INVALID_INPUT, failure_reason)
        yield


def read_verified_run_output(verified: VerifiedReviewOutput) -> bytes:
    """Re-verify physical directory and output file identity on disk before returning verified bytes."""
    with open_pinned_scratch_dir(verified.output_path.parent) as pin:
        if pin.physical_id != verified.dir_physical_id:
            raise BrainError(ErrorCode.INVALID_INPUT, "verified output directory changed after run")
        file_phys, live_bytes = pin.read_regular_child_verified(
            verified.output_path.name,
            verified.output_path,
        )
        if file_phys != verified.file_physical_id:
            raise BrainError(ErrorCode.INVALID_INPUT, "verified output file identity changed after run")
        if digest_bytes(live_bytes) != verified.output_sha256 or live_bytes != verified.content_bytes:
            raise BrainError(ErrorCode.INVALID_INPUT, "verified output content tampered after run")
        return live_bytes
