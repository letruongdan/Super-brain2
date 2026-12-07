"""Isolated-home provisioning, Win32 directory-handle pinning, and Codex home policy helpers (SP4-0)."""

from __future__ import annotations

import contextlib
import os
import stat
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from superbrain.adapters.harness._env_isolation import (
    _HARNESS_ISOLATED_HOME_SUBDIR,
    _ISOLATED_HOME_SUBDIRS,
    cleanup_owned_isolated_home_tree,
    validate_clean_codex_home_dir,
    validate_clean_isolated_home_tree,
)
from superbrain.adapters.harness._profile_config_checks import (
    extract_codex_account_digest_bytes,
    resolve_pinned_file_and_bytes,
)
from superbrain.adapters.harness._scratch_pin import (
    _has_valid_object_id,
    is_reparse_or_symlink,
    is_valid_non_symlink_dir,
    open_pinned_scratch_dir,
)
from superbrain.adapters.harness._scratch_win32 import (
    USE_WIN32_HANDLES,
    win_close_handle,
    win_open_pinned_dir_handle,
    win_physical_id_or_raise,
)
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import PhysicalObjectId


@dataclass(frozen=True)
class OwnedIsolatedHomeTree:
    """Provisioned per-launch isolated home tree with captured OS physical directory identities."""

    root_path: Path
    root_physical_id: PhysicalObjectId
    dir_physical_ids: tuple[tuple[Path, PhysicalObjectId], ...]
    env_map: dict[str, str]
    pre_existing: bool
    source_pinned_file: tuple[Path, str] | None = None


def _lookup_ci(env_map: Mapping[str, str] | None, key: str) -> str | None:
    if not env_map:
        return None
    upper = key.upper()
    for existing_k, val in env_map.items():
        if existing_k.upper() == upper:
            return val
    return None


def codex_allows_auth_json(
    harness_id: str | None,
    account_digest: str,
    authorized_env: Mapping[str, str] | None,
) -> bool:
    """Return True iff Codex relies on ``auth.json`` rather than ``OPENAI_API_KEY`` or unknown auth."""
    if harness_id != "codex" or account_digest == "unknown":
        return False
    return _lookup_ci(authorized_env, "OPENAI_API_KEY") is None


def resolve_effective_codex_home(
    authorized_env: Mapping[str, str] | None,
    isolated_home_env: Mapping[str, str] | None,
) -> tuple[str | None, str | None, str | None]:
    """Return ``(explicit_codex_home, scratch_codex_home, effective_codex_home)``."""
    explicit_codex = _lookup_ci(authorized_env, "CODEX_HOME")
    scratch_codex = _lookup_ci(isolated_home_env, "CODEX_HOME")
    return explicit_codex, scratch_codex, (explicit_codex or scratch_codex)


def pin_non_symlink_dir_in_stack(
    dir_path: Path,
    stack: contextlib.ExitStack,
    *,
    expected_phys: PhysicalObjectId | None = None,
    failure_reason: str = "pinned_config_drifted",
) -> tuple[Path, PhysicalObjectId]:
    """Open and lock non-symlink directory handle in ``stack`` against swap/delete/rename across launch."""
    if not is_valid_non_symlink_dir(dir_path):
        raise BrainError(ErrorCode.INVALID_INPUT, failure_reason)
    try:
        resolved = dir_path.resolve(strict=True)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, failure_reason) from exc
    if resolved != dir_path or not is_valid_non_symlink_dir(resolved):
        raise BrainError(ErrorCode.INVALID_INPUT, failure_reason)

    if USE_WIN32_HANDLES:
        try:
            raw_h = win_open_pinned_dir_handle(resolved)
        except BrainError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, failure_reason) from exc
        stack.callback(win_close_handle, raw_h)
        try:
            cid = win_physical_id_or_raise(raw_h, resolved)
        except (BrainError, OSError) as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, failure_reason) from exc
        if cid.is_link or not cid.is_dir or not _has_valid_object_id(cid):
            raise BrainError(ErrorCode.INVALID_INPUT, failure_reason)
    else:
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(resolved, flags)
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, failure_reason) from exc
        stack.callback(os.close, fd)
        try:
            fst = os.fstat(fd)
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, failure_reason) from exc
        if stat.S_ISLNK(fst.st_mode) or not stat.S_ISDIR(fst.st_mode) or fst.st_ino <= 0:
            raise BrainError(ErrorCode.INVALID_INPUT, failure_reason)
        cid = PhysicalObjectId(f"dev:{fst.st_dev}", f"ino:{fst.st_ino}", False, True)

    if not is_valid_non_symlink_dir(dir_path):
        raise BrainError(ErrorCode.INVALID_INPUT, failure_reason)
    if expected_phys is not None and cid != expected_phys:
        raise BrainError(ErrorCode.INVALID_INPUT, failure_reason)
    return resolved, cid


def pin_isolated_home_tree_for_launch(
    iso_root: Path,
    stack: contextlib.ExitStack,
    *,
    harness_id: str | None,
    allow_codex_auth_json: bool,
    expected_root_phys: PhysicalObjectId | None = None,
    expected_dir_phys: Mapping[Path, PhysicalObjectId] | None = None,
) -> Callable[[], None]:
    """Pin ``iso_root`` and every subdir in ``stack`` and return clean-tree re-validator."""
    resolved_root, _ = pin_non_symlink_dir_in_stack(iso_root, stack, expected_phys=expected_root_phys)
    dir_specs = dict(_ISOLATED_HOME_SUBDIRS)
    extra = _HARNESS_ISOLATED_HOME_SUBDIR.get(harness_id or "")
    if extra is not None:
        dir_specs[extra[0]] = extra[1]
    pinned_pairs: list[tuple[Path, PhysicalObjectId]] = []
    for rel in sorted({r for r in dir_specs.values() if r != "."}):
        sub_dir = resolved_root / rel
        exp_sub = expected_dir_phys.get(sub_dir) if expected_dir_phys is not None else None
        sub_res, sub_cid = pin_non_symlink_dir_in_stack(sub_dir, stack, expected_phys=exp_sub)
        pinned_pairs.append((sub_res, sub_cid))

    def _revalidate() -> None:
        if not is_valid_non_symlink_dir(resolved_root):
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
        for sub_res, _sub_cid in pinned_pairs:
            if not is_valid_non_symlink_dir(sub_res):
                raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
        validate_clean_isolated_home_tree(
            resolved_root,
            harness_id=harness_id,
            allow_codex_auth_json=allow_codex_auth_json,
        )

    _revalidate()
    return _revalidate


def provision_owned_isolated_home_tree(
    base_dir: Path,
    *,
    harness_id: str | None = None,
    root_name: str | None = None,
    allow_codex_auth_json: bool = False,
    require_preexisting: bool = False,
) -> OwnedIsolatedHomeTree:
    """Create fresh per-launch private isolated home tree (or validate explicit pre-staged codex auth tree)."""
    if not is_valid_non_symlink_dir(base_dir):
        raise BrainError(ErrorCode.INVALID_INPUT, "isolated home base_dir must be an existing non-symlink directory")
    actual_name = root_name if root_name is not None else f".sp4_iso_{uuid.uuid4().hex[:12]}"
    iso_root = base_dir / actual_name
    dir_specs = dict(_ISOLATED_HOME_SUBDIRS)
    extra = _HARNESS_ISOLATED_HOME_SUBDIR.get(harness_id or "")
    if extra is not None:
        dir_specs[extra[0]] = extra[1]

    if require_preexisting:
        if is_reparse_or_symlink(iso_root) or not is_valid_non_symlink_dir(iso_root):
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
        with contextlib.ExitStack() as stack:
            resolved_root, root_phys = pin_non_symlink_dir_in_stack(iso_root, stack)
            env_map: dict[str, str] = {}
            dir_phys_list: list[tuple[Path, PhysicalObjectId]] = []
            for env_key, rel in dir_specs.items():
                if rel == ".":
                    env_map[env_key] = str(resolved_root)
                    continue
                sub_res, sub_cid = pin_non_symlink_dir_in_stack(resolved_root / rel, stack)
                env_map[env_key] = str(sub_res)
                dir_phys_list.append((sub_res, sub_cid))
            validate_clean_isolated_home_tree(
                resolved_root,
                harness_id=harness_id,
                allow_codex_auth_json=allow_codex_auth_json,
            )
            return OwnedIsolatedHomeTree(
                root_path=resolved_root,
                root_physical_id=root_phys,
                dir_physical_ids=tuple(dir_phys_list),
                env_map=env_map,
                pre_existing=True,
            )

    if iso_root.exists() or is_reparse_or_symlink(iso_root):
        raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
    try:
        iso_root.mkdir(parents=False, exist_ok=False)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted") from exc

    created_root_phys: PhysicalObjectId | None = None
    created_sub_phys: list[tuple[Path, PhysicalObjectId]] = []
    try:
        with open_pinned_scratch_dir(iso_root) as root_pin:
            resolved_root = root_pin.resolved_path
            created_root_phys = root_pin.physical_id
            env_map = {}
            for env_key, rel in dir_specs.items():
                if rel == ".":
                    env_map[env_key] = str(resolved_root)
                    continue
                sub_dir = resolved_root / rel
                sub_dir.mkdir(parents=False, exist_ok=False)
                with open_pinned_scratch_dir(sub_dir) as sub_pin:
                    created_sub_phys.append((sub_pin.resolved_path, sub_pin.physical_id))
                    env_map[env_key] = str(sub_pin.resolved_path)
            validate_clean_isolated_home_tree(
                resolved_root,
                harness_id=harness_id,
                allow_codex_auth_json=allow_codex_auth_json,
            )
            return OwnedIsolatedHomeTree(
                root_path=resolved_root,
                root_physical_id=created_root_phys,
                dir_physical_ids=tuple(created_sub_phys),
                env_map=env_map,
                pre_existing=False,
            )
    except BaseException as exc:
        if created_root_phys is not None:
            cleanup_owned_isolated_home_tree(
                iso_root,
                expected_root_phys=created_root_phys,
                expected_dir_phys=dict(created_sub_phys),
            )
        if isinstance(exc, BrainError):
            raise
        raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted") from exc


def validate_codex_dir_pin(
    codex_home: Path,
    stack: contextlib.ExitStack,
    *,
    allow_auth_json: bool,
) -> tuple[Path, Callable[[], None]]:
    """Pin ``codex_home`` dir handle in ``stack`` and return clean-dir validator."""
    resolved, _ = pin_non_symlink_dir_in_stack(codex_home, stack)

    def _recheck() -> None:
        validate_clean_codex_home_dir(resolved, allow_auth_json=allow_auth_json)

    _recheck()
    return resolved, _recheck


def prepare_runner_isolated_home(
    pinned_scratch: Path,
    *,
    harness_id: str,
    account_digest: str,
    authorized_env: Mapping[str, str] | None,
) -> OwnedIsolatedHomeTree:
    """Provision unshared per-launch isolated home tree, staging legacy Codex auth.json into a fresh tree."""
    explicit_codex = _lookup_ci(authorized_env, "CODEX_HOME")
    allow_auth = codex_allows_auth_json(harness_id, account_digest, authorized_env) and explicit_codex is None
    legacy_iso = pinned_scratch / "isolated_home"
    legacy_exists = legacy_iso.exists() or is_reparse_or_symlink(legacy_iso)
    if legacy_exists:
        if not allow_auth:
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
        with contextlib.ExitStack() as leg_stack:
            pin_isolated_home_tree_for_launch(
                legacy_iso,
                leg_stack,
                harness_id="codex",
                allow_codex_auth_json=True,
            )
            legacy_auth_res, legacy_auth_bytes = resolve_pinned_file_and_bytes(
                legacy_iso / "codex_home" / "auth.json",
                error_msg="pinned_config_drifted",
            )
            if extract_codex_account_digest_bytes(legacy_auth_bytes) != account_digest:
                raise BrainError(ErrorCode.INVALID_INPUT, "recipient_env_mismatch")
            legacy_auth_sha = digest_bytes(legacy_auth_bytes)
        fresh = provision_owned_isolated_home_tree(
            pinned_scratch,
            harness_id="codex",
            root_name=None,
            allow_codex_auth_json=False,
            require_preexisting=False,
        )
        try:
            fresh_auth = Path(fresh.env_map["CODEX_HOME"]) / "auth.json"
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
            if hasattr(os, "O_BINARY"):
                flags |= os.O_BINARY
            fd = os.open(fresh_auth, flags, 0o600)
            try:
                os.write(fd, legacy_auth_bytes)
            finally:
                os.close(fd)
            validate_clean_isolated_home_tree(fresh.root_path, harness_id="codex", allow_codex_auth_json=True)
            return OwnedIsolatedHomeTree(
                root_path=fresh.root_path,
                root_physical_id=fresh.root_physical_id,
                dir_physical_ids=fresh.dir_physical_ids,
                env_map=fresh.env_map,
                pre_existing=False,
                source_pinned_file=(legacy_auth_res, legacy_auth_sha),
            )
        except BaseException as exc:
            cleanup_owned_isolated_home_tree(
                fresh.root_path,
                expected_root_phys=fresh.root_physical_id,
                expected_dir_phys=dict(fresh.dir_physical_ids),
            )
            if isinstance(exc, BrainError):
                raise
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted") from exc
    return provision_owned_isolated_home_tree(
        pinned_scratch,
        harness_id=harness_id,
        root_name=None,
        allow_codex_auth_json=False,
        require_preexisting=False,
    )


def verify_codex_home_preflight(
    *,
    harness_id: str,
    account_digest: str,
    authorized_env: Mapping[str, str] | None,
    isolated_home_env: Mapping[str, str] | None,
) -> str | None:
    """Validate effective ``CODEX_HOME`` (explicit vs isolated) and ``auth.json`` parity consistently."""
    if harness_id != "codex":
        return None
    explicit_codex, iso_codex, effective_codex = resolve_effective_codex_home(authorized_env, isolated_home_env)
    if explicit_codex is not None and iso_codex is not None:
        try:
            validate_clean_codex_home_dir(Path(iso_codex), allow_auth_json=False)
        except BrainError:
            return "pinned_config_drifted"
    if effective_codex is None:
        return None
    allow_auth = codex_allows_auth_json(harness_id, account_digest, authorized_env)
    try:
        validate_clean_codex_home_dir(Path(effective_codex), allow_auth_json=allow_auth)
    except BrainError:
        return "pinned_config_drifted"
    if allow_auth:
        codex_auth = Path(effective_codex) / "auth.json"
        try:
            _, auth_bytes = resolve_pinned_file_and_bytes(codex_auth, error_msg="recipient_env_mismatch")
        except BrainError:
            return "recipient_env_mismatch"
        if extract_codex_account_digest_bytes(auth_bytes) != account_digest:
            return "recipient_env_mismatch"
    return None


def pin_codex_home_for_spawn(
    *,
    harness_id: str,
    account_digest: str,
    authorized_env: Mapping[str, str] | None,
    isolated_home_env: Mapping[str, str] | None,
    stack: contextlib.ExitStack,
    get_locked_fn: Callable[[Path], tuple[Path, bytes]],
) -> Callable[[], None] | None:
    """Pin ``CODEX_HOME`` dir handle + optional ``auth.json`` lock in ``stack`` and return re-check callback."""
    explicit_codex, _, effective_codex = resolve_effective_codex_home(authorized_env, isolated_home_env)
    if harness_id != "codex" or effective_codex is None:
        return None
    allow_auth = codex_allows_auth_json(harness_id, account_digest, authorized_env)
    codex_resolved, codex_recheck = validate_codex_dir_pin(
        Path(effective_codex),
        stack,
        allow_auth_json=allow_auth,
    )
    codex_auth = codex_resolved / "auth.json"
    if is_reparse_or_symlink(codex_auth) or explicit_codex is not None or codex_auth.exists() or allow_auth:
        if account_digest == "unknown":
            raise BrainError(ErrorCode.INVALID_INPUT, "recipient_env_mismatch")
        if allow_auth:
            _, auth_bytes = get_locked_fn(codex_auth)
            if extract_codex_account_digest_bytes(auth_bytes) != account_digest:
                raise BrainError(ErrorCode.INVALID_INPUT, "recipient_env_mismatch")
        codex_recheck()
    return codex_recheck


__all__ = [
    "OwnedIsolatedHomeTree",
    "codex_allows_auth_json",
    "pin_codex_home_for_spawn",
    "pin_isolated_home_tree_for_launch",
    "pin_non_symlink_dir_in_stack",
    "prepare_runner_isolated_home",
    "provision_owned_isolated_home_tree",
    "resolve_effective_codex_home",
    "validate_codex_dir_pin",
    "verify_codex_home_preflight",
]
