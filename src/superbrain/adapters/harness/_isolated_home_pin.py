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
    file_physical_ids: tuple[tuple[Path, PhysicalObjectId], ...] = ()
    staged_pinned_file: tuple[Path, str] | None = None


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
    staged_codex_auth_bytes: bytes | None = None,
    pin_stack: contextlib.ExitStack | None = None,
) -> OwnedIsolatedHomeTree:
    """Create fresh per-launch private isolated home tree, staging Codex ``auth.json`` under pinned dir handle."""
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
    created_file_phys: list[tuple[Path, PhysicalObjectId]] = []
    staged_pin_file: tuple[Path, str] | None = None
    env_map = {}
    prov_stack = contextlib.ExitStack()
    try:
        root_pin = prov_stack.enter_context(open_pinned_scratch_dir(iso_root))
        resolved_root = root_pin.resolved_path
        created_root_phys = root_pin.physical_id
        for env_key, rel in dir_specs.items():
            if rel == ".":
                env_map[env_key] = str(resolved_root)
                continue
            sub_dir = resolved_root / rel
            sub_dir.mkdir(parents=False, exist_ok=False)
            sub_pin = prov_stack.enter_context(open_pinned_scratch_dir(sub_dir))
            created_sub_phys.append((sub_pin.resolved_path, sub_pin.physical_id))
            env_map[env_key] = str(sub_pin.resolved_path)
            if env_key == "CODEX_HOME" and staged_codex_auth_bytes is not None:
                auth_p, auth_cid = sub_pin.create_exclusive_regular_child("auth.json", staged_codex_auth_bytes)
                created_file_phys.append((auth_p, auth_cid))
                staged_pin_file = (auth_p, digest_bytes(staged_codex_auth_bytes))
        eff_allow_auth = allow_codex_auth_json or (harness_id == "codex" and staged_codex_auth_bytes is not None)
        validate_clean_isolated_home_tree(
            resolved_root,
            harness_id=harness_id,
            allow_codex_auth_json=eff_allow_auth,
        )
        if pin_stack is not None:
            pin_stack.push(prov_stack.pop_all())
        else:
            prov_stack.close()
        return OwnedIsolatedHomeTree(
            root_path=resolved_root,
            root_physical_id=created_root_phys,
            dir_physical_ids=tuple(created_sub_phys),
            env_map=env_map,
            pre_existing=False,
            file_physical_ids=tuple(created_file_phys),
            staged_pinned_file=staged_pin_file,
        )
    except BaseException as exc:
        with contextlib.suppress(BaseException):
            prov_stack.close()
        if created_root_phys is not None:
            staged_auth_p: Path | None = (
                staged_pin_file[0]
                if staged_pin_file is not None
                else (Path(env_map["CODEX_HOME"]) / "auth.json" if "CODEX_HOME" in env_map else None)
            )
            try:
                ensure_owned_tree_cleaned(
                    iso_root,
                    expected_root_phys=created_root_phys,
                    expected_dir_phys=dict(created_sub_phys),
                    expected_file_phys=dict(created_file_phys),
                    allow_unrecorded_files=False,
                    staged_auth_path=staged_auth_p,
                )
            except BrainError as cleanup_exc:
                raise cleanup_exc from exc
        if isinstance(exc, BrainError):
            raise
        raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted") from exc


def verify_cleaned_owned_tree_or_raise(
    cleaned: bool,
    owned_root: Path,
    staged_auth_path: Path | None = None,
) -> None:
    """Raise ``pinned_config_cleanup_incomplete`` if cleanup failed or root/credential remains."""
    root_left = owned_root.exists() or is_reparse_or_symlink(owned_root)
    auth_left = staged_auth_path is not None and (
        staged_auth_path.exists() or is_reparse_or_symlink(staged_auth_path)
    )
    if not cleaned or root_left or auth_left:
        raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_cleanup_incomplete")


def ensure_owned_tree_cleaned(
    owned_root: Path,
    *,
    expected_root_phys: PhysicalObjectId,
    expected_dir_phys: Mapping[Path, PhysicalObjectId] | None,
    expected_file_phys: Mapping[Path, PhysicalObjectId] | None,
    allow_unrecorded_files: bool,
    allow_unrecorded_dirs: bool = False,
    staged_auth_path: Path | None = None,
) -> None:
    """Verify cleanup of ``owned_root`` and any staged ``auth.json`` or fail loudly."""
    cleaned = cleanup_owned_isolated_home_tree(
        owned_root,
        expected_root_phys=expected_root_phys,
        expected_dir_phys=expected_dir_phys,
        expected_file_phys=expected_file_phys,
        allow_unrecorded_files=allow_unrecorded_files,
        allow_unrecorded_dirs=allow_unrecorded_dirs,
    )
    verify_cleaned_owned_tree_or_raise(cleaned, owned_root, staged_auth_path)


def cleanup_runner_isolated_home(owned: OwnedIsolatedHomeTree) -> None:
    """Remove runner-created ``OwnedIsolatedHomeTree`` and raise if cleanup or auth removal failed."""
    if owned.pre_existing:
        return
    auth_p = owned.staged_pinned_file[0] if owned.staged_pinned_file is not None else None
    if auth_p is None and "CODEX_HOME" in owned.env_map:
        auth_p = Path(owned.env_map["CODEX_HOME"]) / "auth.json"
    ensure_owned_tree_cleaned(
        owned.root_path,
        expected_root_phys=owned.root_physical_id,
        expected_dir_phys=dict(owned.dir_physical_ids),
        expected_file_phys=(dict(owned.file_physical_ids) if owned.file_physical_ids else None),
        allow_unrecorded_files=True,
        allow_unrecorded_dirs=True,
        staged_auth_path=auth_p,
    )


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


def _stage_verified_codex_auth_into_fresh(
    pinned_scratch: Path,
    source_dir: Path,
    *,
    account_digest: str,
    allow_auth: bool,
) -> OwnedIsolatedHomeTree:
    source_pin_file: tuple[Path, str] | None = None
    staged_bytes: bytes | None = None
    with open_pinned_scratch_dir(source_dir) as src_pin:
        validate_clean_codex_home_dir(src_pin.resolved_path, allow_auth_json=allow_auth)
        if allow_auth:
            auth_candidate = src_pin.resolved_path / "auth.json"
            _auth_cid, auth_bytes = src_pin.read_regular_child_verified("auth.json", auth_candidate)
            if extract_codex_account_digest_bytes(auth_bytes) != account_digest:
                raise BrainError(ErrorCode.INVALID_INPUT, "recipient_env_mismatch")
            staged_bytes = auth_bytes
            source_pin_file = (auth_candidate, digest_bytes(auth_bytes))
    fresh = provision_owned_isolated_home_tree(
        pinned_scratch,
        harness_id="codex",
        root_name=None,
        allow_codex_auth_json=allow_auth,
        require_preexisting=False,
        staged_codex_auth_bytes=staged_bytes,
    )
    return OwnedIsolatedHomeTree(
        root_path=fresh.root_path,
        root_physical_id=fresh.root_physical_id,
        dir_physical_ids=fresh.dir_physical_ids,
        env_map=fresh.env_map,
        pre_existing=False,
        source_pinned_file=source_pin_file,
        file_physical_ids=fresh.file_physical_ids,
        staged_pinned_file=fresh.staged_pinned_file,
    )


def prepare_runner_isolated_home(
    pinned_scratch: Path,
    *,
    harness_id: str,
    account_digest: str,
    authorized_env: Mapping[str, str] | None,
) -> OwnedIsolatedHomeTree:
    """Provision unshared per-launch isolated home tree, staging legacy/explicit Codex auth.json under handle pins."""
    explicit_codex = _lookup_ci(authorized_env, "CODEX_HOME")
    allow_auth = codex_allows_auth_json(harness_id, account_digest, authorized_env)
    legacy_iso = pinned_scratch / "isolated_home"
    legacy_exists = legacy_iso.exists() or is_reparse_or_symlink(legacy_iso)
    if explicit_codex is not None:
        if legacy_exists:
            with contextlib.ExitStack() as leg_chk_stack:
                pin_isolated_home_tree_for_launch(
                    legacy_iso,
                    leg_chk_stack,
                    harness_id=harness_id,
                    allow_codex_auth_json=False,
                )
        if harness_id != "codex":
            raise BrainError(ErrorCode.INVALID_INPUT, "recipient_env_mismatch")
        return _stage_verified_codex_auth_into_fresh(
            pinned_scratch,
            Path(explicit_codex),
            account_digest=account_digest,
            allow_auth=allow_auth,
        )
    if legacy_exists:
        if not allow_auth:
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
        with contextlib.ExitStack() as leg_stack:
            pin_isolated_home_tree_for_launch(legacy_iso, leg_stack, harness_id="codex", allow_codex_auth_json=True)
            return _stage_verified_codex_auth_into_fresh(
                pinned_scratch,
                legacy_iso / "codex_home",
                account_digest=account_digest,
                allow_auth=True,
            )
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
    """Validate effective ``CODEX_HOME`` (staged isolated vs explicit) and ``auth.json`` parity consistently."""
    if harness_id != "codex":
        return None
    explicit_codex, iso_codex, effective_codex = resolve_effective_codex_home(authorized_env, isolated_home_env)
    allow_auth = codex_allows_auth_json(harness_id, account_digest, authorized_env)
    if explicit_codex is not None and iso_codex is not None:
        # When both exist, validate source explicit_codex AND staged iso_codex (which holds staged auth.json)
        for src_p in (Path(explicit_codex), Path(iso_codex)):
            try:
                validate_clean_codex_home_dir(src_p, allow_auth_json=allow_auth)
            except BrainError:
                return "pinned_config_drifted"
            if allow_auth:
                try:
                    _, b = resolve_pinned_file_and_bytes(src_p / "auth.json", error_msg="recipient_env_mismatch")
                except BrainError:
                    return "recipient_env_mismatch"
                if extract_codex_account_digest_bytes(b) != account_digest:
                    return "recipient_env_mismatch"
        return None
    if effective_codex is None:
        return None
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
    expected_auth_shas: Mapping[Path, str] | None = None,
) -> Callable[[], None] | None:
    """Pin active ``CODEX_HOME`` (staged isolated when present, else explicit) + ``auth.json`` lock in ``stack``."""
    explicit_codex, iso_codex, _ = resolve_effective_codex_home(authorized_env, isolated_home_env)
    active_codex = iso_codex if iso_codex is not None else explicit_codex
    if harness_id != "codex" or active_codex is None:
        return None
    allow_auth = codex_allows_auth_json(harness_id, account_digest, authorized_env)
    resolved_exp_shas = {p.resolve(strict=False): s for p, s in (expected_auth_shas or {}).items()}
    recheck_fns: list[Callable[[], None]] = []
    targets = [Path(active_codex)]
    if iso_codex is not None and explicit_codex is not None and Path(explicit_codex) != Path(iso_codex):
        targets.append(Path(explicit_codex))
    for tgt_dir in targets:
        codex_resolved, tgt_recheck = validate_codex_dir_pin(tgt_dir, stack, allow_auth_json=allow_auth)
        codex_auth = codex_resolved / "auth.json"
        if is_reparse_or_symlink(codex_auth) or explicit_codex is not None or codex_auth.exists() or allow_auth:
            if account_digest == "unknown":
                raise BrainError(ErrorCode.INVALID_INPUT, "recipient_env_mismatch")
            if allow_auth:
                locked_auth_p, auth_bytes = get_locked_fn(codex_auth)
                exp_sha = resolved_exp_shas.get(locked_auth_p)
                if exp_sha is not None and digest_bytes(auth_bytes) != exp_sha:
                    raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
                if extract_codex_account_digest_bytes(auth_bytes) != account_digest:
                    raise BrainError(ErrorCode.INVALID_INPUT, "recipient_env_mismatch")
            tgt_recheck()
        recheck_fns.append(tgt_recheck)

    def _recheck_all() -> None:
        for fn in recheck_fns:
            fn()

    return _recheck_all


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
