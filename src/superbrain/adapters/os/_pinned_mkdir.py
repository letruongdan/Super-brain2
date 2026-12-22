"""Handle-pinned directory creation bound to an open verified parent directory (R29)."""

from __future__ import annotations

import errno
import hashlib
import os
import stat
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import (
    OsAdapters,
    PhysicalFsPort,
    PhysicalObjectId,
    PinnedDirectoryCreator,
    PinnedDirectoryPermissionGuard,
)


def _validate_child_name(path: Path) -> tuple[Path, str]:
    parent = path.parent
    name = path.name
    if (
        parent == path
        or not name
        or name in (".", "..")
        or "/" in name
        or "\\" in name
        or "\x00" in name
        or len(name.encode("utf-16-le")) > 0xFFFE
    ):
        raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe path")
    return parent, name


def _check_parent_identity(
    parent: Path,
    parent_id: PhysicalObjectId,
    *,
    expected_vol: str | None,
    expected_parent_id: PhysicalObjectId,
) -> None:
    if expected_parent_id is None:
        raise BrainError(ErrorCode.UNSAFE_PATH, "parent directory identity pin is required")
    if parent_id.is_link:
        raise BrainError(ErrorCode.UNSAFE_PATH, f"unsafe path: {parent}")
    if not parent_id.is_dir:
        raise BrainError(ErrorCode.INVALID_INPUT, f"staging path parent is not a directory: {parent}")
    if expected_vol is not None and parent_id.volume_id != expected_vol:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "staging directory is not on target volume")
    if parent_id.token() != expected_parent_id.token():
        raise BrainError(ErrorCode.UNSAFE_PATH, "parent directory identity changed before creation")


def validate_parent_dir_id(
    parent_id: PhysicalObjectId | None, parent: Path, expected_vol: str | None
) -> PhysicalObjectId:
    """Validate an already-captured non-link directory ``PhysicalObjectId`` on ``expected_vol``."""
    if parent_id is None or parent_id.is_link:
        raise BrainError(ErrorCode.UNSAFE_PATH, f"unsafe path: {parent}")
    if not parent_id.is_dir:
        raise BrainError(ErrorCode.INVALID_INPUT, f"staging path parent is not a directory: {parent}")
    if expected_vol is not None and parent_id.volume_id != expected_vol:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "staging directory is not on target volume")
    return parent_id


def require_parent_dir_id(phys: PhysicalFsPort, parent: Path, expected_vol: str | None) -> PhysicalObjectId:
    """Capture and verify the live non-link ``PhysicalObjectId`` of ``parent`` before handle creation."""
    return validate_parent_dir_id(phys.stat_physical_identity(parent), parent, expected_vol)


def pin_verified_parent_dir(
    phys: PhysicalFsPort,
    parent: Path,
    expected_vol: str | None,
    os_: OsAdapters,
    *,
    check_ancestors_target: Path | None = None,
    check_object_problems: bool = False,
    initial_id: PhysicalObjectId | None,
    reject_links_target: Path | None = None,
    reject_links_entries: Sequence[Path] = (),
) -> PhysicalObjectId:
    """Bind ``parent`` to the same physical object across link, ancestor, and handle-pinned ACL checks."""
    before_id = validate_parent_dir_id(initial_id, parent, expected_vol)
    if not isinstance(os_.permissions, PinnedDirectoryPermissionGuard):
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "directory permission guard lacks handle-identity pinning")
    with os_.permissions.pin_directory_identity(parent, before_id):
        os_.paths.reject_links(reject_links_target or parent, entries=reject_links_entries)
        if check_ancestors_target is not None and os_.permissions.check_ancestors(check_ancestors_target):
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "insecure permissions")
        if check_object_problems and os_.permissions.object_problems(parent):
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "insecure permissions")
    after_id = require_parent_dir_id(phys, parent, expected_vol)
    if after_id.token() != before_id.token():
        raise BrainError(ErrorCode.UNSAFE_PATH, "parent directory identity changed during verification")
    return after_id


def select_staging_base_and_pin(
    target_root: Path,
    data_root: Path,
    owner_id: str,
    os_: OsAdapters,
    phys: PhysicalFsPort,
    approved_vol: str,
    on_data_vol: bool,
    pre_target_parent_id: PhysicalObjectId | None,
    pre_data_root_id: PhysicalObjectId | None,
) -> tuple[Path, PhysicalObjectId]:
    """Select same- or cross-volume staging base and bind its parent identity across checks."""
    if on_data_vol:
        base = data_root / "apply_staging"
        pin = pin_verified_parent_dir(
            phys,
            data_root,
            approved_vol,
            os_,
            check_ancestors_target=data_root,
            check_object_problems=True,
            initial_id=pre_data_root_id,
        )
        return base, pin
    tag = hashlib.sha256(owner_id.encode("utf-8")).hexdigest()[:12]
    base = target_root.parent / f".ensemble-brain-apply-{tag}"
    pin = pin_verified_parent_dir(
        phys,
        base.parent,
        approved_vol,
        os_,
        check_ancestors_target=target_root,
        initial_id=pre_target_parent_id,
        reject_links_target=target_root,
        reject_links_entries=[target_root.parent],
    )
    return base, pin


def _check_child_identity(
    path: Path,
    child_id: PhysicalObjectId,
    *,
    expected_vol: str | None,
) -> PhysicalObjectId:
    if child_id.is_link:
        raise BrainError(ErrorCode.UNSAFE_PATH, "staging directory identity changed before hardening")
    if not child_id.is_dir:
        raise BrainError(ErrorCode.INVALID_INPUT, f"staging path is not a directory: {path}")
    if expected_vol is not None and child_id.volume_id != expected_vol:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "staging directory is not on target volume")
    return child_id


_HAS_WIN32_MKDIR = sys.platform == "win32"

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _NTDLL = ctypes.WinDLL("ntdll")
    _K32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _INV_H = ctypes.c_void_p(-1).value
    _OPEN_EXISTING = 3
    _FILE_OPEN_IF = 3
    _DIR_ACCESS = 0x0001 | 0x0080 | 0x00100000  # FILE_LIST_DIRECTORY | FILE_READ_ATTRIBUTES | SYNCHRONIZE
    _CHILD_ACCESS = 0x0080 | 0x00100000  # FILE_READ_ATTRIBUTES | SYNCHRONIZE
    _SHARE_ALL = 0x1 | 0x2 | 0x4
    _OPEN_NOFOLLOW_DIR = 0x02000000 | 0x00200000  # BACKUP_SEMANTICS | OPEN_REPARSE_POINT
    _NT_DIR_OPTS = 0x00000001 | 0x00200000 | 0x00000020  # DIRECTORY_FILE | OPEN_REPARSE_POINT | SYNCHRONOUS_IO_NONALERT
    _OBJ_CASE_INSENSITIVE = 0x40
    _ATTR_DIR = 0x10
    _WIN_NOT_FOUND = frozenset({2, 3})
    _NT_NOT_A_DIR = frozenset({0xC0000103, 0xC0000035})  # STATUS_NOT_A_DIRECTORY, STATUS_OBJECT_NAME_COLLISION

    class _UnicodeString(ctypes.Structure):
        _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", wintypes.LPWSTR)]

    class _ObjectAttributes(ctypes.Structure):
        _fields_ = [
            ("Length", wintypes.ULONG),
            ("RootDirectory", wintypes.HANDLE),
            ("ObjectName", ctypes.POINTER(_UnicodeString)),
            ("Attributes", wintypes.ULONG),
            ("SecurityDescriptor", ctypes.c_void_p),
            ("SecurityQualityOfService", ctypes.c_void_p),
        ]

    class _IoStatusBlock(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("Status", ctypes.c_long), ("Pointer", ctypes.c_void_p)]

        _anonymous_ = ("_u",)
        _fields_ = [("_u", _U), ("Information", ctypes.c_size_t)]

    _NT_CREATE_FILE = _NTDLL.NtCreateFile
    _NT_CREATE_FILE.argtypes = [
        ctypes.POINTER(wintypes.HANDLE),
        wintypes.ULONG,
        ctypes.POINTER(_ObjectAttributes),
        ctypes.POINTER(_IoStatusBlock),
        ctypes.c_void_p,
        wintypes.ULONG,
        wintypes.ULONG,
        wintypes.ULONG,
        wintypes.ULONG,
        ctypes.c_void_p,
        wintypes.ULONG,
    ]
    _NT_CREATE_FILE.restype = ctypes.c_long
    _CREATE_FILE_W = _K32.CreateFileW
    _CREATE_FILE_W.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    _CREATE_FILE_W.restype = wintypes.HANDLE
    _CLOSE_HANDLE = _K32.CloseHandle
    _CLOSE_HANDLE.argtypes = [wintypes.HANDLE]
    _CLOSE_HANDLE.restype = wintypes.BOOL


def ensure_dir_on_volume_impl(
    path: Path,
    *,
    expected_vol: str | None,
    expected_parent_id: PhysicalObjectId,
    mode: int,
    win_id_from_handle: Callable[[int, Path], PhysicalObjectId],
    stat_fn: Any = None,
) -> PhysicalObjectId:
    """Create or open ``path`` anchored to its verified open parent directory handle."""
    parent, name = _validate_child_name(path)
    if expected_parent_id is None:
        raise BrainError(ErrorCode.UNSAFE_PATH, "parent directory identity pin is required")
    if _HAS_WIN32_MKDIR and sys.platform == "win32":
        p_handle = _CREATE_FILE_W(
            os.fspath(parent), _DIR_ACCESS, _SHARE_ALL, None, _OPEN_EXISTING, _OPEN_NOFOLLOW_DIR, None
        )
        if p_handle == _INV_H or not p_handle:
            err = ctypes.get_last_error()
            if err in _WIN_NOT_FOUND and expected_vol is not None:
                raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, f"cannot verify volume for {path}")
            raise BrainError(ErrorCode.IO_ERROR, f"cannot open parent dir {parent}: winerror {err}")
        c_handle = wintypes.HANDLE()
        try:
            parent_id = win_id_from_handle(int(p_handle), parent)
            _check_parent_identity(parent, parent_id, expected_vol=expected_vol, expected_parent_id=expected_parent_id)
            buf = ctypes.create_unicode_buffer(name)
            utf16_len = len(name.encode("utf-16-le"))
            us = _UnicodeString(utf16_len, utf16_len, ctypes.cast(buf, wintypes.LPWSTR))
            oa = _ObjectAttributes(
                ctypes.sizeof(_ObjectAttributes), p_handle, ctypes.pointer(us), _OBJ_CASE_INSENSITIVE, None, None
            )
            iosb = _IoStatusBlock()
            status = int(
                _NT_CREATE_FILE(
                    ctypes.byref(c_handle),
                    _CHILD_ACCESS,
                    ctypes.byref(oa),
                    ctypes.byref(iosb),
                    None,
                    _ATTR_DIR,
                    _SHARE_ALL,
                    _FILE_OPEN_IF,
                    _NT_DIR_OPTS,
                    None,
                    0,
                )
            ) & 0xFFFFFFFF
            if status in _NT_NOT_A_DIR:
                raise BrainError(ErrorCode.INVALID_INPUT, f"staging path is not a directory: {path}")
            if status != 0:
                raise BrainError(ErrorCode.IO_ERROR, f"cannot create staging dir {path}: ntstatus 0x{status:08x}")
            child_raw = int(c_handle.value or 0)
            child_id = win_id_from_handle(child_raw, path)
            return _check_child_identity(path, child_id, expected_vol=expected_vol)
        finally:
            if c_handle.value:
                _CLOSE_HANDLE(c_handle)
            _CLOSE_HANDLE(p_handle)

    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        parent_fd = os.open(parent, flags)
    except OSError as err:
        if err.errno == errno.ELOOP:
            raise BrainError(ErrorCode.UNSAFE_PATH, f"unsafe path: {parent}") from err
        if err.errno == errno.ENOTDIR:
            raise BrainError(ErrorCode.INVALID_INPUT, f"staging path parent is not a directory: {parent}") from err
        if err.errno == errno.ENOENT and expected_vol is not None:
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, f"cannot verify volume for {path}") from err
        raise BrainError(ErrorCode.IO_ERROR, f"cannot open parent dir {parent}: {err}") from err
    try:
        try:
            pst = os.fstat(parent_fd)
        except OSError as err:
            raise BrainError(ErrorCode.IO_ERROR, f"cannot stat parent dir {parent}: {err}") from err
        parent_id = PhysicalObjectId(
            volume_id=f"dev:{pst.st_dev}",
            object_id=f"ino:{pst.st_ino}",
            is_link=stat.S_ISLNK(pst.st_mode),
            is_dir=stat.S_ISDIR(pst.st_mode),
        )
        _check_parent_identity(parent, parent_id, expected_vol=expected_vol, expected_parent_id=expected_parent_id)
        try:
            os.mkdir(name, mode=mode, dir_fd=parent_fd)
        except FileExistsError:
            pass
        except OSError as err:
            raise BrainError(ErrorCode.IO_ERROR, f"cannot create staging dir {path}: {err}") from err
        child_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            child_fd = os.open(name, child_flags, dir_fd=parent_fd)
        except OSError as err:
            if err.errno in (errno.ENOENT, errno.ELOOP):
                raise BrainError(
                    ErrorCode.UNSAFE_PATH, "staging directory vanished or became a link after creation"
                ) from err
            if err.errno == errno.ENOTDIR:
                raise BrainError(ErrorCode.INVALID_INPUT, f"staging path is not a directory: {path}") from err
            raise BrainError(ErrorCode.IO_ERROR, f"cannot open staging dir {path}: {err}") from err
        try:
            try:
                cst = os.fstat(child_fd)
            except OSError as err:
                raise BrainError(ErrorCode.IO_ERROR, f"cannot stat staging dir {path}: {err}") from err
            child_id = PhysicalObjectId(
                volume_id=f"dev:{cst.st_dev}",
                object_id=f"ino:{cst.st_ino}",
                is_link=stat.S_ISLNK(cst.st_mode),
                is_dir=stat.S_ISDIR(cst.st_mode),
            )
            return _check_child_identity(path, child_id, expected_vol=expected_vol)
        finally:
            os.close(child_fd)
    finally:
        os.close(parent_fd)


def _check_expected_volume(
    phys: PhysicalFsPort,
    anchor_vol_fn: Callable[[PhysicalFsPort, Path], str],
    vol_id: str,
    volume_anchor: Path | None,
    expected_vol: str | None,
) -> None:
    if expected_vol is not None and (
        vol_id != expected_vol
        or (volume_anchor is not None and anchor_vol_fn(phys, volume_anchor) != expected_vol)
    ):
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "staging directory is not on target volume")


def ensure_trusted_dir_impl(
    path: Path,
    os_: OsAdapters,
    *,
    default_phys: Callable[[], PhysicalFsPort],
    anchor_vol_fn: Callable[[PhysicalFsPort, Path], str],
    volume_anchor: Path | None = None,
    approved_vol: str | None = None,
    expected_parent_id: PhysicalObjectId,
) -> PhysicalObjectId:
    """Create/open and ACL-harden ``path`` pinned to its verified parent and volume."""
    if expected_parent_id is None:
        raise BrainError(ErrorCode.UNSAFE_PATH, "parent directory identity pin is required")
    phys = os_.physical if os_.physical is not None else default_phys()
    expected_vol = approved_vol
    if expected_vol is None and volume_anchor is not None:
        expected_vol = anchor_vol_fn(phys, volume_anchor)
    if expected_vol is not None:
        _check_expected_volume(phys, anchor_vol_fn, anchor_vol_fn(phys, path), volume_anchor, expected_vol)
    os_.paths.reject_links(path)
    if not isinstance(phys, PinnedDirectoryCreator):
        raise BrainError(
            ErrorCode.CAPABILITY_UNAVAILABLE, "physical filesystem adapter lacks pinned directory creator"
        )
    created_id = phys.ensure_dir_on_volume(
        path, expected_vol=expected_vol, expected_parent_id=expected_parent_id, mode=0o700
    )
    os_.paths.reject_links(path)
    pre_id = phys.stat_physical_identity(path)
    if pre_id is None or pre_id.is_link:
        raise BrainError(ErrorCode.UNSAFE_PATH, "staging directory identity changed before hardening")
    _check_expected_volume(phys, anchor_vol_fn, pre_id.volume_id, volume_anchor, expected_vol)
    if pre_id.token() != created_id.token():
        raise BrainError(ErrorCode.UNSAFE_PATH, "staging directory identity changed before hardening")
    if not pre_id.is_dir or not path.is_dir():
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if not isinstance(os_.permissions, PinnedDirectoryPermissionGuard):
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "directory permission guard lacks handle-identity pinning")
    with (
        os_.permissions.pin_directory_identity(path.parent, expected_parent_id),
        os_.permissions.pin_directory_identity(path, pre_id),
    ):
        os_.permissions.secure_directory(path)
        post_id = phys.stat_physical_identity(path)
        if post_id is None or post_id.is_link or not post_id.is_dir or post_id.token() != pre_id.token():
            raise BrainError(ErrorCode.UNSAFE_PATH, "staging directory identity changed during hardening")
        _check_expected_volume(phys, anchor_vol_fn, post_id.volume_id, volume_anchor, expected_vol)
        if os_.permissions.check_ancestors(path) or os_.permissions.object_problems(path):
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "insecure permissions")
    return post_id
