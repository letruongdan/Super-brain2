"""POSIX kernel-atomic non-overwrite and handle-pinned subdir primitives for O9 staging."""

from __future__ import annotations

import ctypes
import errno
import os
import platform
import stat
import sys
from pathlib import Path

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import PhysicalObjectId

_RENAME_NOREPLACE = 1
_MACOS_RENAME_EXCL = 0x00000004
_LINUX_RENAMEAT2_SYSCALLS: dict[str, int] = {
    "x86_64": 316,
    "amd64": 316,
    "aarch64": 276,
    "arm64": 276,
    "riscv64": 276,
    "i386": 353,
    "i686": 353,
    "armv7l": 382,
}

if sys.platform != "win32":
    _LIBC = ctypes.CDLL(None, use_errno=True)
    _RENAMEAT2 = getattr(_LIBC, "renameat2", None)
    if _RENAMEAT2 is not None:
        _RENAMEAT2.argtypes = [
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint,
        ]
        _RENAMEAT2.restype = ctypes.c_int
    _RENAMEATX_NP = getattr(_LIBC, "renameatx_np", None)
    if _RENAMEATX_NP is not None:
        _RENAMEATX_NP.argtypes = [
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint,
        ]
        _RENAMEATX_NP.restype = ctypes.c_int

    def _raise_libc_oserror(src_name: str, dst_name: str) -> None:
        err = int(ctypes.get_errno()) or errno.EIO
        raise OSError(err, os.strerror(err), src_name, None, dst_name)

    def posix_create_exclusive_subdir_fd(root_fd: int, tmp_cand: Path) -> tuple[int, PhysicalObjectId]:
        """Atomically mkdir ``tmp_cand.name`` under ``root_fd``, verify identity/empty, and keep fd open."""
        name = tmp_cand.name
        try:
            os.mkdir(name, 0o700, dir_fd=root_fd)
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, f"cannot create exclusive subdir {name}: {exc}") from exc
        flags = (
            os.O_RDONLY
            | getattr(os, "O_DIRECTORY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_CLOEXEC", 0)
        )
        fd: int | None = None
        verified_own_dir = False
        st: os.stat_result | None = None
        try:
            fd = os.open(name, flags, dir_fd=root_fd)
            st = os.fstat(fd)
            if (
                not stat.S_ISDIR(st.st_mode)
                or stat.S_ISLNK(st.st_mode)
                or stat.S_IMODE(st.st_mode) != 0o700
                or st.st_uid != os.geteuid()
                or st.st_nlink != 2
                or st.st_ino <= 0
                or st.st_mtime_ns != st.st_ctime_ns
            ):
                raise BrainError(ErrorCode.INVALID_INPUT, f"invalid exclusive subdir metadata for {name}")
            if os.listdir(fd) != []:
                raise BrainError(ErrorCode.INVALID_INPUT, f"exclusive subdir not empty for {name}")
            phys = PhysicalObjectId(
                volume_id=f"dev:{st.st_dev}",
                object_id=f"ino:{st.st_ino}",
                is_link=False,
                is_dir=True,
            )
            verified_own_dir = True
            return fd, phys
        except BaseException as exc:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            if not verified_own_dir and st is not None:
                try:
                    cur = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
                    if cur.st_dev == st.st_dev and cur.st_ino == st.st_ino and stat.S_ISDIR(cur.st_mode):
                        os.rmdir(name, dir_fd=root_fd)
                except OSError:
                    pass
            elif not verified_own_dir:
                try:
                    os.rmdir(name, dir_fd=root_fd)
                except OSError:
                    pass
            if isinstance(exc, BrainError):
                raise
            raise BrainError(ErrorCode.INVALID_INPUT, f"exclusive subdir open failed for {name}: {exc}") from exc

    def posix_rename_dir_no_overwrite(parent_fd: int, src_name: str, dst_name: str) -> None:
        """Atomically rename ``src_name`` to ``dst_name`` inside ``parent_fd`` refusing any overwrite."""
        src_b = os.fsencode(src_name)
        dst_b = os.fsencode(dst_name)
        ctypes.set_errno(0)
        if sys.platform.startswith("linux"):
            if _RENAMEAT2 is not None:
                if _RENAMEAT2(parent_fd, src_b, parent_fd, dst_b, _RENAME_NOREPLACE) != 0:
                    _raise_libc_oserror(src_name, dst_name)
                return
            sys_nr = _LINUX_RENAMEAT2_SYSCALLS.get(platform.machine().lower())
            if sys_nr is None:
                raise OSError(errno.ENOSYS, "renameat2 syscall number unknown for architecture")
            syscall_fn = _LIBC.syscall
            syscall_fn.restype = ctypes.c_long
            rc = syscall_fn(
                ctypes.c_long(sys_nr),
                ctypes.c_int(parent_fd),
                ctypes.c_char_p(src_b),
                ctypes.c_int(parent_fd),
                ctypes.c_char_p(dst_b),
                ctypes.c_uint(_RENAME_NOREPLACE),
            )
            if rc != 0:
                _raise_libc_oserror(src_name, dst_name)
            return
        if sys.platform == "darwin":
            if _RENAMEATX_NP is None:
                raise OSError(errno.ENOSYS, "renameatx_np unavailable on darwin libc")
            if _RENAMEATX_NP(parent_fd, src_b, parent_fd, dst_b, _MACOS_RENAME_EXCL) != 0:
                _raise_libc_oserror(src_name, dst_name)
            return
        raise OSError(errno.ENOSYS, f"non-overwrite rename unsupported on {sys.platform}")

    def posix_link_file_no_overwrite(parent_fd: int, src_name: str, dst_name: str) -> None:
        """Publish regular file ``src_name`` -> ``dst_name`` inside ``parent_fd`` without overwriting."""
        os.link(src_name, dst_name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd, follow_symlinks=False)
        os.unlink(src_name, dir_fd=parent_fd)

else:

    def posix_create_exclusive_subdir_fd(root_fd: int, tmp_cand: Path) -> tuple[int, PhysicalObjectId]:
        del root_fd, tmp_cand
        raise BrainError(ErrorCode.INVALID_INPUT, "posix_create_exclusive_subdir_fd unsupported on win32")

    def posix_rename_dir_no_overwrite(parent_fd: int, src_name: str, dst_name: str) -> None:
        del parent_fd, src_name, dst_name
        raise OSError(errno.ENOSYS, "posix_rename_dir_no_overwrite unsupported on win32")

    def posix_link_file_no_overwrite(parent_fd: int, src_name: str, dst_name: str) -> None:
        del parent_fd, src_name, dst_name
        raise OSError(errno.ENOSYS, "posix_link_file_no_overwrite unsupported on win32")


__all__ = [
    "posix_create_exclusive_subdir_fd",
    "posix_link_file_no_overwrite",
    "posix_rename_dir_no_overwrite",
]
