"""OS-specific executable lookup, subprocess spawn flags, and Windows Appx host probing."""

from __future__ import annotations

import contextlib
import ctypes
import math
import os
import re
import stat
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

from superbrain.adapters.os._o9_platform import (
    lookup_platform_env_value,
    reject_win32_case_duplicate_keys,
)
from superbrain.adapters.os.physical_fs import stat_physical_identity
from superbrain.core._kernel_base import OPAQUE_ID_RE
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError

__all__ = [
    "find_host_executable",
        "probe_windows_codex_appx_version",
    "run_host_version_command",
]

_REPARSE_POINT = 0x400
_APPX_CODEX_RE = re.compile(r"^OpenAI\.Codex_([0-9]+(?:\.[0-9A-Za-z.-]+)+)_", re.IGNORECASE)
_APPX_REGISTRY_KEY = (
    r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
)
_WIN32_RUNTIME_KEYS = (
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "OS",
    "SYSTEMDRIVE",
)
_POSIX_RUNTIME_KEYS = ("LANG", "LC_ALL")


def _is_link_or_non_regular(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        st = os.lstat(path)
    except OSError:
        return True
    if getattr(st, "st_file_attributes", 0) & _REPARSE_POINT:
        return True
    return not stat.S_ISREG(st.st_mode)


def _is_link_or_non_dir(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        st = os.lstat(path)
    except OSError:
        return True
    if getattr(st, "st_file_attributes", 0) & _REPARSE_POINT:
        return True
    return not stat.S_ISDIR(st.st_mode)


def _is_non_symlink_dir_tree(path: Path) -> bool:
    if not isinstance(path, Path) or not path.is_absolute() or ".." in path.parts or "\x00" in str(path):
        return False
    for ancestor in (path, *path.parents):
        if str(ancestor) == ancestor.anchor:
            continue
        if _is_link_or_non_dir(ancestor):
            return False
    return True


def _is_pinned_regular_exe(path: Path) -> bool:
    if not isinstance(path, Path) or not path.is_absolute() or ".." in path.parts or "\x00" in str(path):
        return False
    if not _is_non_symlink_dir_tree(path.parent) or _is_link_or_non_regular(path):
        return False
    return os.access(path, os.X_OK)


def _build_isolated_probe_env(probe_home: Path, probe_scratch: Path) -> dict[str, str] | None:
    try:
        reject_win32_case_duplicate_keys(os.environ)
        env: dict[str, str] = {}
        runtime_keys = _WIN32_RUNTIME_KEYS if sys.platform == "win32" else _POSIX_RUNTIME_KEYS
        for key in runtime_keys:
            val = lookup_platform_env_value(os.environ, key)
            if val is not None and "\x00" not in val:
                env[key] = val
    except BrainError:
        return None
    if sys.platform == "win32":
        sys_root_raw = env.get("SYSTEMROOT") or env.get("WINDIR")
        path_dirs: list[str] = []
        if sys_root_raw:
            sys_root = Path(sys_root_raw)
            for cand in (sys_root / "System32", sys_root):
                if _is_non_symlink_dir_tree(cand):
                    path_dirs.append(str(cand))
        env["PATH"] = os.pathsep.join(path_dirs)
    else:
        env["PATH"] = "/usr/bin:/bin"
    home_subdirs = {
        "HOME": probe_home,
        "USERPROFILE": probe_home,
        "APPDATA": probe_home / "appdata",
        "LOCALAPPDATA": probe_home / "localappdata",
        "XDG_CONFIG_HOME": probe_home / "xdg_config",
        "XDG_DATA_HOME": probe_home / "xdg_data",
        "XDG_STATE_HOME": probe_home / "xdg_state",
        "XDG_CACHE_HOME": probe_home / "xdg_cache",
        "CLAUDE_CONFIG_DIR": probe_home / "claude_config",
        "CODEX_HOME": probe_home / "codex_home",
    }
    for sub in home_subdirs.values():
        sub.mkdir(parents=True, exist_ok=True)
    for k, p in home_subdirs.items():
        env[k] = str(p)
    scratch_str = str(probe_scratch)
    env["TMP"] = scratch_str
    env["TEMP"] = scratch_str
    env["TMPDIR"] = scratch_str
    return env


def find_host_executable(name: str) -> Path | None:
    """Locate ``name`` strictly in absolute directories of ``PATH`` (never CWD or symlinks)."""
    raw_path = os.environ.get("PATH", "")
    if not raw_path:
        return None
    if sys.platform == "win32":
        raw_exts = [
            ext.strip()
            for ext in os.environ.get("PATHEXT", ".EXE;.CMD;.BAT;.COM").split(os.pathsep)
            if ext.strip()
        ]
        exts: tuple[str, ...] = tuple(raw_exts) or (".EXE", ".CMD", ".BAT")
    else:
        exts = ("",)
    for raw_dir in raw_path.split(os.pathsep):
        if not raw_dir or "\x00" in raw_dir:
            continue
        directory = Path(raw_dir)
        if not directory.is_absolute() or ".." in directory.parts:
            continue
        for ext in exts:
            candidate = directory / f"{name}{ext}"
            if _is_link_or_non_regular(candidate):
                continue
            if os.access(candidate, os.X_OK):
                return candidate
    return None


def probe_windows_codex_appx_version() -> str | None:
    """Inspect HKCU AppModel package keys on Windows for installed MSIX ``OpenAI.Codex`` version."""
    if sys.platform != "win32":
        return None
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _APPX_REGISTRY_KEY) as key:
            idx = 0
            while True:
                try:
                    subkey = winreg.EnumKey(key, idx)
                except OSError:
                    break
                idx += 1
                match = _APPX_CODEX_RE.match(subkey)
                if match is not None:
                    token = match.group(1)
                    if OPAQUE_ID_RE.fullmatch(token):
                        return token
    except OSError:
        return None
    return None


@contextlib.contextmanager
def _pinned_exe_probe_handle(
    resolved_exe: Path,
    expected_sha256: str | None,
) -> Iterator[bool]:
    if sys.platform == "win32":
        from superbrain.adapters.os._o9_scratch_win32 import (
            USE_WIN32_HANDLES,
            win_close_handle,
            win_open_pinned_readonly_file,
            win_physical_id_or_raise,
            win_read_handle_bytes,
            win_stat_physical_id,
        )

        if USE_WIN32_HANDLES:
            handle: int | None = None
            ok = False
            try:
                handle = win_open_pinned_readonly_file(resolved_exe)
                stat_id = win_stat_physical_id(resolved_exe)
                handle_id = win_physical_id_or_raise(handle, resolved_exe)
                ok = not (handle_id != stat_id or handle_id.is_link or handle_id.is_dir)
                if ok and expected_sha256 is not None:
                    ok = digest_bytes(win_read_handle_bytes(handle)) == expected_sha256
            except (BrainError, OSError):
                ok = False
            if not ok:
                if handle is not None:
                    win_close_handle(handle)
                yield False
                return
            assert handle is not None
            try:
                yield True
            finally:
                win_close_handle(handle)
            return
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd: int | None = None
    ok = False
    try:
        fd = os.open(resolved_exe, flags)
        st_fd = os.fstat(fd)
        st_path = os.lstat(resolved_exe)
        phys = stat_physical_identity(resolved_exe)
        ok = (
            stat.S_ISREG(st_fd.st_mode)
            and (st_fd.st_dev, st_fd.st_ino) == (st_path.st_dev, st_path.st_ino)
            and phys is not None
            and not phys.is_link
        )
        if ok and expected_sha256 is not None:
            with os.fdopen(os.dup(fd), "rb", closefd=True) as fh:
                ok = digest_bytes(fh.read()) == expected_sha256
    except OSError:
        ok = False
    if not ok:
        if fd is not None:
            os.close(fd)
        yield False
        return
    assert fd is not None
    try:
        yield True
    finally:
        os.close(fd)


def run_host_version_command(
    exe: Path,
    *,
    timeout_s: float = 2.0,
    expected_sha256: str | None = None,
) -> str | None:
    """Run ``<exe> --version`` in an isolated env/data-root/cwd with pinned exe lock and OS window flags."""
    if isinstance(timeout_s, bool) or not math.isfinite(timeout_s) or timeout_s <= 0:
        return None
    if not _is_pinned_regular_exe(exe):
        return None
    try:
        resolved_exe = exe.resolve(strict=True)
    except OSError:
        return None
    if not _is_pinned_regular_exe(resolved_exe):
        return None
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        with _pinned_exe_probe_handle(resolved_exe, expected_sha256) as pinned_ok:
            if not pinned_ok:
                return None
            with tempfile.TemporaryDirectory(prefix="sp4-ver-probe-") as tmp_dir:
                probe_root = Path(tmp_dir)
                if not _is_non_symlink_dir_tree(probe_root):
                    return None
                probe_root_res = probe_root.resolve(strict=True)
                if not _is_non_symlink_dir_tree(probe_root_res):
                    return None
                probe_cwd = probe_root_res / "cwd"
                probe_scratch = probe_root_res / "scratch"
                probe_home = probe_root_res / "home"
                probe_cwd.mkdir(parents=False, exist_ok=False)
                probe_scratch.mkdir(parents=False, exist_ok=False)
                probe_home.mkdir(parents=False, exist_ok=False)
                isolated_env = _build_isolated_probe_env(probe_home, probe_scratch)
                if isolated_env is None:
                    return None
                proc = subprocess.run(
                    [str(resolved_exe), "--version"],
                    cwd=str(probe_cwd),
                    env=isolated_env,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout_s,
                    check=False,
                    shell=False,
                    creationflags=flags,
                )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def pid_confirmed_dead_os(pid: int) -> bool:
    """Return True only when the OS confirms no live process has ``pid``; any inconclusive query returns False.

    A pid outside ``1..2**31-1`` is never valid on Windows or POSIX and is refused before any native call, so it
    cannot be truncated into another process's identity.
    """
    if not 0 < pid <= 0x7FFFFFFF or pid == os.getpid():
        return False
    if sys.platform == "win32":
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = k32.OpenProcess(0x1000, False, pid)
        if not handle:
            return ctypes.get_last_error() == 87  # ERROR_INVALID_PARAMETER: no such process
        try:
            code = ctypes.c_ulong(0)
            return bool(k32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value != 259
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


