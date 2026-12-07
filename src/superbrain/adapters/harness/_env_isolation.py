"""Allowlisted environment variable stripping and profile-bound override checks (SP4-0)."""

from __future__ import annotations

import os
import stat
import sys
from collections.abc import Mapping
from pathlib import Path

from superbrain.adapters.harness._scratch_pin import (
    is_reparse_or_symlink,
    is_valid_non_symlink_dir,
    open_pinned_scratch_dir,
)
from superbrain.adapters.harness._scratch_win32 import USE_WIN32_HANDLES, win_stat_physical_id
from superbrain.adapters.os.physical_fs import stat_physical_identity
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import PhysicalObjectId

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
_ISOLATED_HOME_ENV_KEYS = frozenset(
    {
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "CODEX_HOME",
        "CLAUDE_CONFIG_DIR",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_STATE_HOME",
        "XDG_CACHE_HOME",
    }
)
_ISOLATED_HOME_SUBDIRS: dict[str, str] = {
    "HOME": ".",
    "USERPROFILE": ".",
    "APPDATA": "appdata",
    "LOCALAPPDATA": "localappdata",
    "XDG_CONFIG_HOME": "xdg_config",
    "XDG_DATA_HOME": "xdg_data",
    "XDG_STATE_HOME": "xdg_state",
    "XDG_CACHE_HOME": "xdg_cache",
}
_HARNESS_ISOLATED_HOME_SUBDIR: dict[str, tuple[str, str]] = {
    "claude-code": ("CLAUDE_CONFIG_DIR", "claude_config"),
    "codex": ("CODEX_HOME", "codex_home"),
}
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


def _lookup_env_value(base_env: Mapping[str, str], key: str) -> str | None:
    if key in base_env and sys.platform != "win32":
        return base_env[key]
    if sys.platform == "win32":
        upper = key.upper()
        matches = [value for existing_key, value in base_env.items() if existing_key.upper() == upper]
        if len(matches) > 1:
            raise BrainError(ErrorCode.INVALID_INPUT, "duplicate case-variant review environment key")
        return matches[0] if matches else None
    return base_env.get(key)


def reject_case_variant_duplicates(mapping: Mapping[str, str]) -> dict[str, str]:
    """Validate keys/values and fail closed if any two keys differ only by ASCII case."""
    seen_upper: dict[str, str] = {}
    cleaned: dict[str, str] = {}
    for raw_key, raw_val in mapping.items():
        key = _validate_env_key(raw_key)
        if not isinstance(raw_val, str) or "\x00" in raw_val:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid review environment value")
        upper = key.upper()
        if upper in seen_upper:
            raise BrainError(ErrorCode.INVALID_INPUT, "duplicate case-variant review environment key")
        seen_upper[upper] = key
        cleaned[key] = raw_val
    return cleaned


def _assign_unique_case_key(target: dict[str, str], seen_upper: set[str], key: str, value: str) -> None:
    upper = key.upper()
    if upper in seen_upper:
        raise BrainError(ErrorCode.INVALID_INPUT, "duplicate case-variant review environment key")
    for existing in list(target):
        if existing.upper() == upper:
            del target[existing]
    seen_upper.add(upper)
    target[key] = value


def assemble_isolated_review_env(
    base_env: Mapping[str, str],
    *,
    scratch_dir: Path,
    allowed_keys: tuple[str, ...] = (),
    extra_env: Mapping[str, str] | None = None,
    isolated_home_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Construct minimal allowlisted environment stripped of brain secrets and profile overrides."""
    if not isinstance(scratch_dir, Path) or not is_valid_non_symlink_dir(scratch_dir):
        raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be an existing non-symlink directory")
    isolated: dict[str, str] = {}
    assigned_caller_upper: set[str] = set()
    runtime_keys = _WIN32_RUNTIME_ENV_KEYS if sys.platform == "win32" else _POSIX_RUNTIME_ENV_KEYS
    for key in runtime_keys:
        value = _lookup_env_value(base_env, key)
        if value is not None and "\x00" not in value:
            isolated[key] = value

    if isolated_home_env is not None:
        cleaned_home = reject_case_variant_duplicates(isolated_home_env)
        for key, raw_val in cleaned_home.items():
            if key.upper() not in _ISOLATED_HOME_ENV_KEYS:
                raise BrainError(ErrorCode.INVALID_INPUT, "isolated_home_env may only bind home directory vars")
            if not raw_val:
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid isolated_home_env directory value")
            dir_path = Path(raw_val)
            if not is_valid_non_symlink_dir(dir_path):
                raise BrainError(ErrorCode.INVALID_INPUT, "isolated_home_env values must be existing non-symlink dirs")
            _assign_unique_case_key(isolated, assigned_caller_upper, key, str(dir_path.resolve(strict=True)))

    for raw_key in allowed_keys:
        key = _validate_env_key(raw_key)
        if _is_profile_bound_env_key(key):
            raise BrainError(ErrorCode.INVALID_INPUT, "profile-bound review environment key cannot be overridden")
        value = _lookup_env_value(base_env, key)
        if value is not None and "\x00" not in value:
            _assign_unique_case_key(isolated, assigned_caller_upper, key, value)
        elif key.upper() in assigned_caller_upper:
            raise BrainError(ErrorCode.INVALID_INPUT, "duplicate case-variant review environment key")
        else:
            assigned_caller_upper.add(key.upper())

    if extra_env is not None:
        cleaned_extra = reject_case_variant_duplicates(extra_env)
        for key, raw_val in cleaned_extra.items():
            if _is_profile_bound_env_key(key):
                raise BrainError(ErrorCode.INVALID_INPUT, "profile-bound review environment key cannot be overridden")
            _assign_unique_case_key(isolated, assigned_caller_upper, key, raw_val)

    try:
        resolved_path = scratch_dir.resolve(strict=True)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be an existing non-symlink directory") from exc
    if not is_valid_non_symlink_dir(resolved_path):
        raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be an existing non-symlink directory")
    resolved_scratch = str(resolved_path)
    for tmp_k in ("TMP", "TEMP", "TMPDIR"):
        for existing in list(isolated):
            if existing.upper() == tmp_k:
                del isolated[existing]
        isolated[tmp_k] = resolved_scratch
    return isolated


def isolated_home_placeholder_mapping(harness_id: str | None = None) -> dict[str, str]:
    """Return canonical ``<ISOLATED_HOME>`` dir placeholder tokens for ``harness_id``."""
    mapping = {
        key: "<ISOLATED_HOME>" if rel == "." else f"<ISOLATED_HOME>/{rel}"
        for key, rel in _ISOLATED_HOME_SUBDIRS.items()
    }
    extra = _HARNESS_ISOLATED_HOME_SUBDIR.get(harness_id or "")
    if extra is not None:
        env_key, rel = extra
        mapping[env_key] = f"<ISOLATED_HOME>/{rel}"
    return mapping


def validate_clean_codex_home_dir(codex_home: Path, *, allow_auth_json: bool) -> None:
    """Reject symlinks/junctions or unapproved config/plugin files inside ``CODEX_HOME``."""
    if not is_valid_non_symlink_dir(codex_home):
        raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
    try:
        resolved = codex_home.resolve(strict=True)
        entries = list(resolved.iterdir())
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted") from exc
    if not is_valid_non_symlink_dir(resolved):
        raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
    for entry in entries:
        if entry.name != "auth.json" or not allow_auth_json or is_reparse_or_symlink(entry):
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
        try:
            entry_resolved = entry.resolve(strict=True)
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted") from exc
        if entry_resolved != resolved / "auth.json" or not entry_resolved.is_file():
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")


def validate_clean_isolated_home_tree(
    iso_root: Path,
    *,
    harness_id: str | None = None,
    allow_codex_auth_json: bool = False,
) -> dict[str, Path]:
    """Verify isolated home root holds only clean non-symlink subdirs (plus validated ``auth.json`` if allowed)."""
    if not is_valid_non_symlink_dir(iso_root):
        raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
    try:
        resolved_root = iso_root.resolve(strict=True)
        top_entries = list(resolved_root.iterdir())
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted") from exc
    if not is_valid_non_symlink_dir(resolved_root):
        raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
    dir_specs = dict(_ISOLATED_HOME_SUBDIRS)
    extra = _HARNESS_ISOLATED_HOME_SUBDIR.get(harness_id or "")
    if extra is not None:
        dir_specs[extra[0]] = extra[1]
    expected_rels = {rel for rel in dir_specs.values() if rel != "."}
    for entry in top_entries:
        if entry.name not in expected_rels or is_reparse_or_symlink(entry) or not is_valid_non_symlink_dir(entry):
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
    subdir_paths: dict[str, Path] = {}
    for env_key, rel in dir_specs.items():
        if rel == ".":
            subdir_paths[env_key] = resolved_root
            continue
        sub_dir = resolved_root / rel
        if not is_valid_non_symlink_dir(sub_dir):
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
        try:
            resolved_sub = sub_dir.resolve(strict=True)
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted") from exc
        if resolved_sub != sub_dir or not is_valid_non_symlink_dir(resolved_sub):
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
        if rel == "codex_home" and harness_id == "codex":
            validate_clean_codex_home_dir(resolved_sub, allow_auth_json=allow_codex_auth_json)
        else:
            try:
                if any(True for _ in resolved_sub.iterdir()):
                    raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
            except OSError as exc:
                raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted") from exc
        subdir_paths[env_key] = resolved_sub
    return subdir_paths


def build_scratch_isolated_home_env(
    base_dir: Path,
    *,
    harness_id: str | None = None,
    root_name: str = "isolated_home",
    allow_codex_auth_json: bool = False,
) -> tuple[Path, dict[str, str]]:
    """Create non-symlink scratch-contained home subdirs and return ``(resolved_root, env_map)``."""
    if not is_valid_non_symlink_dir(base_dir):
        raise BrainError(ErrorCode.INVALID_INPUT, "isolated home base_dir must be an existing non-symlink directory")
    iso_root = base_dir / root_name
    if is_reparse_or_symlink(iso_root) or (iso_root.exists() and not is_valid_non_symlink_dir(iso_root)):
        raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
    try:
        iso_root.mkdir(parents=True, exist_ok=True)
        resolved_root = iso_root.resolve(strict=True)
    except OSError as exc:
        raise BrainError(
            ErrorCode.INVALID_INPUT,
            "isolated_home root must be an existing non-symlink directory",
        ) from exc
    if not is_valid_non_symlink_dir(iso_root) or not is_valid_non_symlink_dir(resolved_root):
        raise BrainError(ErrorCode.INVALID_INPUT, "isolated_home root must be an existing non-symlink directory")
    dir_specs = dict(_ISOLATED_HOME_SUBDIRS)
    extra = _HARNESS_ISOLATED_HOME_SUBDIR.get(harness_id or "")
    if extra is not None:
        dir_specs[extra[0]] = extra[1]
    for env_key, rel in dir_specs.items():
        if rel == ".":
            continue
        sub_dir = resolved_root / rel
        if is_reparse_or_symlink(sub_dir) or (sub_dir.exists() and not is_valid_non_symlink_dir(sub_dir)):
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
        try:
            sub_dir.mkdir(parents=True, exist_ok=True)
            resolved_sub = sub_dir.resolve(strict=True)
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, f"invalid isolated home subdir: {env_key}") from exc
        if not is_valid_non_symlink_dir(sub_dir) or not is_valid_non_symlink_dir(resolved_sub):
            raise BrainError(ErrorCode.INVALID_INPUT, f"invalid isolated home subdir: {env_key}")
    subdir_paths = validate_clean_isolated_home_tree(
        resolved_root,
        harness_id=harness_id,
        allow_codex_auth_json=allow_codex_auth_json,
    )
    return resolved_root, {env_key: str(path_val) for env_key, path_val in subdir_paths.items()}


def normalize_bound_dir_identity(dir_path: Path, *, resolved_iso_root: Path | None = None) -> str:
    """Validate non-symlink ``dir_path`` and normalize scratch-isolated subdirs to ``<ISOLATED_HOME>``."""
    if not str(dir_path) or not is_valid_non_symlink_dir(dir_path):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid isolated directory in authorized_env")
    try:
        resolved_dir = dir_path.resolve(strict=True)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, "unresolvable directory in authorized_env") from exc
    if not is_valid_non_symlink_dir(resolved_dir):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid isolated directory in authorized_env")
    if resolved_iso_root is not None and (
        resolved_dir == resolved_iso_root or resolved_dir.is_relative_to(resolved_iso_root)
    ):
        rel_iso = resolved_dir.relative_to(resolved_iso_root).as_posix()
        return "<ISOLATED_HOME>" if rel_iso == "." else f"<ISOLATED_HOME>/{rel_iso}"
    return str(resolved_dir)


def resolve_validated_scratch_env_dir(env: Mapping[str, str], *, required: bool) -> Path | None:
    """Validate all present TMP/TEMP/TMPDIR entries and reject Win32 case-variant duplicates."""
    if sys.platform == "win32":
        seen_upper: set[str] = set()
        for raw_key in env:
            if not isinstance(raw_key, str) or "\x00" in raw_key:
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid review environment key")
            upper = raw_key.upper()
            if upper in seen_upper:
                raise BrainError(ErrorCode.INVALID_INPUT, "duplicate case-variant review environment key")
            seen_upper.add(upper)
    first_path: Path | None = None
    expected_resolved: Path | None = None
    for key in ("TMP", "TEMP", "TMPDIR"):
        cand = _lookup_env_value(env, key)
        if cand is None:
            continue
        if not isinstance(cand, str) or not cand.strip() or "\x00" in cand:
            raise BrainError(ErrorCode.INVALID_INPUT, "stdin scratch directory must be an existing non-symlink dir")
        cand_path = Path(cand)
        if not cand_path.is_absolute() or not is_valid_non_symlink_dir(cand_path):
            raise BrainError(ErrorCode.INVALID_INPUT, "stdin scratch directory must be an existing non-symlink dir")
        try:
            cand_resolved = cand_path.resolve(strict=True)
        except OSError as exc:
            raise BrainError(
                ErrorCode.INVALID_INPUT,
                "stdin scratch directory must be an existing non-symlink dir",
            ) from exc
        if not is_valid_non_symlink_dir(cand_resolved):
            raise BrainError(ErrorCode.INVALID_INPUT, "stdin scratch directory must be an existing non-symlink dir")
        if expected_resolved is None:
            expected_resolved = cand_resolved
            first_path = cand_path
        elif cand_resolved != expected_resolved:
            raise BrainError(ErrorCode.INVALID_INPUT, "conflicting temp scratch directories in env")
    if first_path is None and required:
        raise BrainError(ErrorCode.INVALID_INPUT, "non-empty stdin requires an existing non-symlink scratch directory")
    return first_path


def _safe_clean_pinned_dir(
    dir_path: Path,
    expected_phys: PhysicalObjectId,
    expected_dir_phys: Mapping[Path, PhysicalObjectId],
    expected_file_phys: Mapping[Path, PhysicalObjectId] | None = None,
    *,
    allow_unrecorded_files: bool = True,
    allow_unrecorded_dirs: bool = False,
) -> bool:
    if is_reparse_or_symlink(dir_path) or not is_valid_non_symlink_dir(dir_path):
        return False
    try:
        with open_pinned_scratch_dir(dir_path, allow_owner_delete=True) as pin:
            if pin.physical_id != expected_phys or not pin.verify_path_matches(dir_path):
                return False
            resolved_dir = pin.resolved_path
            child_dirs: list[tuple[Path, PhysicalObjectId]] = []
            unsafe_entry = False
            try:
                with os.scandir(resolved_dir) as it:
                    entries = list(it)
            except OSError:
                return False
            for entry in entries:
                entry_path = resolved_dir / entry.name
                try:
                    if entry.is_symlink() or is_reparse_or_symlink(entry_path):
                        unsafe_entry = True
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        st = os.lstat(entry_path)
                        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
                            unsafe_entry = True
                            continue
                        exp_sub = expected_dir_phys.get(entry_path)
                        sub_phys = (
                            win_stat_physical_id(entry_path)
                            if USE_WIN32_HANDLES
                            else stat_physical_identity(entry_path)
                        )
                        if sub_phys is None or sub_phys.is_link or not sub_phys.is_dir:
                            unsafe_entry = True
                            continue
                        if exp_sub is None:
                            if not allow_unrecorded_dirs:
                                unsafe_entry = True
                                continue
                            child_dirs.append((entry_path, sub_phys))
                        elif sub_phys != exp_sub:
                            unsafe_entry = True
                            continue
                        else:
                            child_dirs.append((entry_path, exp_sub))
                    else:
                        child_state, child_phys = pin.inspect_regular_child_identity(entry.name, entry_path)
                        if child_state != "valid" or child_phys is None:
                            unsafe_entry = True
                            continue
                        exp_file = expected_file_phys.get(entry_path) if expected_file_phys is not None else None
                        if exp_file is not None and child_phys != exp_file:
                            unsafe_entry = True
                            continue
                        if exp_file is None and not allow_unrecorded_files:
                            unsafe_entry = True
                            continue
                        if not pin.delete_regular_child(entry.name, expected_physical_id=child_phys):
                            unsafe_entry = True
                except (OSError, BrainError):
                    unsafe_entry = True

            for sub_path, sub_phys in child_dirs:
                if not _safe_clean_pinned_dir(
                    sub_path,
                    sub_phys,
                    expected_dir_phys,
                    expected_file_phys,
                    allow_unrecorded_files=allow_unrecorded_files,
                    allow_unrecorded_dirs=allow_unrecorded_dirs,
                ):
                    unsafe_entry = True

            if unsafe_entry:
                return False
            return pin.delete_empty_pinned_dir(dir_path, expected_physical_id=expected_phys)
    except (BrainError, OSError):
        return False


def cleanup_owned_isolated_home_tree(
    iso_root: Path,
    *,
    expected_root_phys: PhysicalObjectId | None = None,
    expected_dir_phys: Mapping[Path, PhysicalObjectId] | None = None,
    expected_file_phys: Mapping[Path, PhysicalObjectId] | None = None,
    allow_unrecorded_files: bool = True,
    allow_unrecorded_dirs: bool = False,
) -> bool:
    """Safely remove run-owned isolated home directory without traversing symlinks/reparses."""
    if expected_root_phys is None:
        return False
    if not iso_root.exists() and not is_reparse_or_symlink(iso_root):
        return True
    if is_reparse_or_symlink(iso_root) or not is_valid_non_symlink_dir(iso_root):
        return False
    return _safe_clean_pinned_dir(
        iso_root,
        expected_root_phys,
        expected_dir_phys if expected_dir_phys is not None else {},
        expected_file_phys,
        allow_unrecorded_files=allow_unrecorded_files,
        allow_unrecorded_dirs=allow_unrecorded_dirs,
    )


__all__ = [
    "_is_profile_bound_env_key",
    "_validate_env_key",
    "assemble_isolated_review_env",
    "build_scratch_isolated_home_env",
    "cleanup_owned_isolated_home_tree",
    "isolated_home_placeholder_mapping",
    "normalize_bound_dir_identity",
    "reject_case_variant_duplicates",
    "resolve_validated_scratch_env_dir",
    "validate_clean_codex_home_dir",
    "validate_clean_isolated_home_tree",
]
