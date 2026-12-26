"""Owner-only permission adapters (POSIX modes, Windows DACLs)."""

import os
import stat
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, cast

from superbrain.adapters.os._pinned_perm_check import (
    _pin_directory_identity,
    _pin_file_identity,
    _pinned_dir_identity,
    _pinned_file_identity,
    posix_pinned_restore_file_mode,
    posix_pinned_stat,
    win_pinned_restore_file_acl,
    win_pinned_security_descriptor,
)
from superbrain.core._fs_walk import (
    MAX_TRANSIENT_WALK_ATTEMPTS,
    classify_below_root_failure,
    stat_reparse_or_link,
)
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import PermissionProblem, PhysicalObjectId

_SYSTEM_SID = "S-1-5-18"
_ADMINISTRATORS_SID = "S-1-5-32-544"
_TRUSTED_INSTALLER_SID = "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"
_INHERIT_ONLY_ACE = 0x08
_NOT_FOUND_ERRORS = (2, 3)  # ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND
_ORIG_PATH_IS_SYMLINK = Path.is_symlink


def _is_reparse_or_link(st: os.stat_result) -> bool:
    return stat_reparse_or_link(st)


def _inspect_error(path: Path, err: BaseException) -> BrainError:
    return BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot inspect permissions of {path}: {err}")


def _scandir_walk_entries(current: Path, root: Path) -> list[os.DirEntry[str]] | None:
    """List ``current`` retrying transient not-found-then-recreate races strictly below ``root``."""
    for attempt in range(MAX_TRANSIENT_WALK_ATTEMPTS):
        try:
            with os.scandir(current) as it:
                return list(it)
        except OSError as err:
            failed = Path(err.filename or current)
            state = classify_below_root_failure(failed, root, err)
            if state == "vanished":
                return None
            if state == "recreated_link":
                raise BrainError(ErrorCode.UNSAFE_PATH, f"unsafe link: {failed}") from err
            if state == "recreated" and attempt + 1 < MAX_TRANSIENT_WALK_ATTEMPTS:
                continue
            raise _inspect_error(failed, err) from err
    raise AssertionError("unreachable")  # pragma: no cover


def _iter_non_link_paths(root: Path, *, check_path_is_symlink: bool) -> Iterator[Path]:
    """Yield ``root`` and non-link descendants, tolerating transient vanish/recreate strictly below ``root``."""
    try:
        root_st = os.lstat(root)
    except FileNotFoundError as err:
        if check_path_is_symlink:
            yield root
            return
        raise _inspect_error(root, err) from err
    except OSError as err:
        if check_path_is_symlink:
            yield root
            return
        raise _inspect_error(root, err) from err

    root_is_link = (check_path_is_symlink and root.is_symlink()) or _is_reparse_or_link(root_st)
    if check_path_is_symlink:
        yield root
        if root_is_link or not stat.S_ISDIR(root_st.st_mode):
            return
    else:
        if root_is_link:
            return
        yield root
        if not stat.S_ISDIR(root_st.st_mode):
            return

    stack: list[Path] = [root]
    while stack:
        current = stack.pop()
        raw_entries = _scandir_walk_entries(current, root)
        if raw_entries is None:
            continue
        children: list[Path] = []
        subdirs: list[Path] = []
        for entry in raw_entries:
            epath = Path(entry.path)
            if entry.is_symlink() or (check_path_is_symlink and epath.is_symlink()):
                continue
            try:
                est = entry.stat(follow_symlinks=False)
            except OSError as err:
                state = classify_below_root_failure(epath, root, err)
                if state == "vanished":
                    continue  # removed after it was listed
                if state == "recreated_link":
                    raise BrainError(ErrorCode.UNSAFE_PATH, f"unsafe link: {epath}") from err
                if state == "recreated":
                    try:
                        est = os.lstat(epath)
                    except FileNotFoundError:
                        continue
                    except OSError as lstat_err:
                        raise _inspect_error(epath, lstat_err) from lstat_err
                    if _is_reparse_or_link(est) or (check_path_is_symlink and epath.is_symlink()):
                        raise BrainError(ErrorCode.UNSAFE_PATH, f"unsafe link: {epath}") from err
                else:
                    raise _inspect_error(epath, err) from err
            if _is_reparse_or_link(est):
                continue
            children.append(epath)
            if stat.S_ISDIR(est.st_mode):
                subdirs.append(epath)
        yield from children
        stack.extend(reversed(subdirs))


def _tree(root: Path) -> Iterator[Path]:
    """``root`` and everything below it, without following links; unreadable directories raise."""
    yield from _iter_non_link_paths(root, check_path_is_symlink=True)


def _non_symlink_tree(root: Path) -> Iterator[Path]:
    """Yield non-symlink paths under ``root`` via ``scandir`` when ``Path.is_symlink`` is unpatched."""
    if Path.is_symlink is not _ORIG_PATH_IS_SYMLINK:
        for path in _tree(root):
            try:
                st = path.lstat()
            except OSError:
                st = None
            if not path.is_symlink() and (st is None or not _is_reparse_or_link(st)):
                yield path
        return
    yield from _iter_non_link_paths(root, check_path_is_symlink=False)


def _collect_problems(
    paths: Iterator[Path],
    root: Path,
    inspect_entry: Callable[[Path], list[PermissionProblem]],
) -> list[PermissionProblem]:
    """Inspect walked entries, skipping vanished ones and re-verifying recreated entries below ``root``."""
    found: list[PermissionProblem] = []
    for path in paths:
        for attempt in range(MAX_TRANSIENT_WALK_ATTEMPTS):
            try:
                found.extend(inspect_entry(path))
                break
            except BrainError as exc:
                state = classify_below_root_failure(path, root, exc)
                if state == "vanished":
                    break
                if state == "recreated_link":
                    raise BrainError(ErrorCode.UNSAFE_PATH, f"unsafe link: {path}") from exc
                if state == "recreated" and attempt + 1 < MAX_TRANSIENT_WALK_ATTEMPTS:
                    continue
                raise
    return found


def _ancestors(path: Path) -> list[Path]:
    return list(Path(os.path.abspath(path)).parents)


if sys.platform != "win32":

    class PosixPermissionGuard:
        @staticmethod
        def pin_directory_identity(path: Path, expected_id: PhysicalObjectId) -> Any:
            return _pin_directory_identity(path, expected_id)

        @staticmethod
        def pin_file_identity(path: Path, expected_id: str, *, expected_parent_id: str | None = None) -> Any:
            return _pin_file_identity(path, expected_id, expected_parent_id=expected_parent_id)

        def secure_directory(self, path: Path) -> None:
            expected = _pinned_dir_identity(path)
            if expected is None:
                self._chmod(path, 0o700)
                return
            flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
            try:
                fd = os.open(os.fspath(path), flags)
            except OSError as err:
                raise BrainError(ErrorCode.UNSAFE_PATH, f"cannot pin directory {path}: {err}") from err
            try:
                st = os.fstat(fd)
                if not stat.S_ISDIR(st.st_mode) or f"dev:{st.st_dev}:ino:{st.st_ino}" != expected.token():
                    raise BrainError(ErrorCode.UNSAFE_PATH, f"directory identity changed before hardening: {path}")
                os.fchmod(fd, 0o700)
            except BrainError:
                raise
            except OSError as err:
                raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot restrict {path}: {err}") from err
            finally:
                os.close(fd)

        def secure_file(self, path: Path) -> None:
            self._chmod(path, 0o600)

        def file_mode(self, path: Path) -> int | None:
            try:
                return stat.S_IMODE(os.lstat(path).st_mode)
            except OSError as err:
                raise _inspect_error(path, err) from err

        def restore_file_mode(self, path: Path, mode: int | None) -> None:
            if mode is not None:
                if (pin := _pinned_file_identity(path)) is not None:
                    posix_pinned_restore_file_mode(path, mode, pin[0], pin[1])
                    return
                self._chmod(path, mode)

        def file_acl(self, path: Path) -> str | None:
            return None

        def restore_file_acl(self, path: Path, acl: str | None) -> None:
            return None

        @staticmethod
        def _chmod(path: Path, mode: int) -> None:
            try:
                os.chmod(path, mode)
            except OSError as err:
                raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot restrict {path}: {err}") from err

        def problems(self, root: Path) -> list[PermissionProblem]:
            return _collect_problems(_tree(root), root, self.object_problems)

        def object_problems(self, path: Path) -> list[PermissionProblem]:
            if (exp := _pinned_dir_identity(path)) is not None:
                st = posix_pinned_stat(path, exp)
            else:
                try:
                    st = path.lstat()
                except OSError as err:
                    raise _inspect_error(path, err) from err
            if stat.S_ISLNK(st.st_mode):
                return []
            if st.st_mode & 0o077:
                mode = stat.S_IMODE(st.st_mode)
                return [PermissionProblem(path, f"mode {mode:04o} grants group/other access")]
            if st.st_uid != os.geteuid():
                return [PermissionProblem(path, f"owned by uid {st.st_uid}, not the current user")]
            return []

        def check_ancestors(self, path: Path) -> list[PermissionProblem]:
            found: list[PermissionProblem] = []
            euid = os.geteuid()
            for ancestor in _ancestors(path):
                if (exp := _pinned_dir_identity(ancestor)) is not None:
                    st = posix_pinned_stat(ancestor, exp)
                else:
                    try:
                        st = ancestor.stat()
                    except FileNotFoundError:
                        continue
                    except OSError as err:
                        raise _inspect_error(ancestor, err) from err
                if st.st_mode & 0o022 and not st.st_mode & stat.S_ISVTX:
                    found.append(PermissionProblem(ancestor, "writable by group/other without the sticky bit"))
                elif st.st_uid not in (0, euid):
                    reason = f"owned by uid {st.st_uid}, neither root nor the current user"
                    found.append(PermissionProblem(ancestor, reason))
            return found

    def owned_by_current_user(path: Path) -> bool:
        """Whether ``path`` (links followed) is owned by the current user."""
        try:
            return os.stat(path).st_uid == os.geteuid()
        except OSError as err:
            raise _inspect_error(path, err) from err


if sys.platform == "win32":
    import ntsecuritycon
    import pywintypes
    import win32api
    import win32con
    import win32file
    import win32security

    _USER_SID_CACHE: list[str] = []
    _SECURE_PYSID_CACHE: dict[str, tuple[Any, Any]] = {}
    _KNOWN_PYSIDS: list[tuple[Any, str]] = [
        (win32security.ConvertStringSidToSid(_SYSTEM_SID), _SYSTEM_SID),
        (win32security.ConvertStringSidToSid(_ADMINISTRATORS_SID), _ADMINISTRATORS_SID),
        (win32security.ConvertStringSidToSid(_TRUSTED_INSTALLER_SID), _TRUSTED_INSTALLER_SID),
    ]

    def _current_user_sid() -> str:
        if _USER_SID_CACHE:
            return _USER_SID_CACHE[0]
        token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
        try:
            sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
            user_sid = str(win32security.ConvertSidToStringSid(sid))
        finally:
            win32api.CloseHandle(token)
        _USER_SID_CACHE.append(user_sid)
        _KNOWN_PYSIDS.insert(0, (win32security.ConvertStringSidToSid(user_sid), user_sid))
        return user_sid

    def _sid_str(sid: Any) -> str:
        for known_pysid, known_str in _KNOWN_PYSIDS:
            if sid == known_pysid:
                return known_str
        return str(win32security.ConvertSidToStringSid(sid))

    def _security_descriptor(path: Path, info: int) -> Any:
        try:
            return win32security.GetNamedSecurityInfo(os.fspath(path), win32security.SE_FILE_OBJECT, info)
        except pywintypes.error as err:
            if err.winerror in _NOT_FOUND_ERRORS:
                raise FileNotFoundError(str(path)) from err
            raise _inspect_error(path, err) from err

    def _owner_sid(path: Path) -> str:
        """Owner SID string of ``path``; kept small and module-level so tests can substitute it."""
        sd = _security_descriptor(path, win32security.OWNER_SECURITY_INFORMATION)
        return _sid_str(sd.GetSecurityDescriptorOwner())

    def owned_by_current_user(path: Path) -> bool:
        """Whether ``path`` is the current user's; an elevated shell gives what it makes to the Administrators."""
        try:
            return _owner_sid(path) in (_current_user_sid(), _ADMINISTRATORS_SID)
        except FileNotFoundError as err:
            raise _inspect_error(path, err) from err

    def _decode_allowed_aces(path: Path, sd: Any) -> list[tuple[int, int, str]] | None:
        dacl = sd.GetSecurityDescriptorDacl()
        if dacl is None:
            return None
        aces: list[tuple[int, int, str]] = []
        try:
            for index in range(dacl.GetAceCount()):
                (ace_type, flags), mask, sid = dacl.GetAce(index)[:3]
                if ace_type == ntsecuritycon.ACCESS_ALLOWED_ACE_TYPE:
                    aces.append((flags, mask, _sid_str(sid)))
        except (NotImplementedError, pywintypes.error, OSError) as err:
            # e.g. conditional/callback ACEs, which pywin32 cannot decode
            raise _inspect_error(path, err) from err
        return aces

    def _allowed_aces(path: Path) -> list[tuple[int, int, str]] | None:
        """(ace flags, access mask, sid) of every access-allowed ACE, or ``None`` for a NULL DACL."""
        sd = _security_descriptor(path, win32security.DACL_SECURITY_INFORMATION)
        return _decode_allowed_aces(path, sd)

    _ORIG_OWNER_SID = _owner_sid
    _ORIG_SECURITY_DESCRIPTOR = _security_descriptor
    _ORIG_ALLOWED_ACES = _allowed_aces

    def _owner_and_allowed_aces(path: Path) -> tuple[str, list[tuple[int, int, str]] | None]:
        if (exp := _pinned_dir_identity(path)) is not None:
            sd = win_pinned_security_descriptor(path, exp)
            return _sid_str(sd.GetSecurityDescriptorOwner()), _decode_allowed_aces(path, sd)
        if (
            _owner_sid is _ORIG_OWNER_SID
            and _security_descriptor is _ORIG_SECURITY_DESCRIPTOR
            and _allowed_aces is _ORIG_ALLOWED_ACES
        ):
            sd = _security_descriptor(
                path,
                win32security.OWNER_SECURITY_INFORMATION | win32security.DACL_SECURITY_INFORMATION,
            )
            owner = _sid_str(sd.GetSecurityDescriptorOwner())
            return owner, _decode_allowed_aces(path, sd)
        return _owner_sid(path), _allowed_aces(path)

    def _is_volume_root(path: Path) -> bool:
        """Whether ``path`` is the root of a real volume; a ``subst`` drive is a folder that can be renamed."""
        return path == path.parent and Path(os.path.realpath(path)) == path

    class WindowsPermissionGuard:
        @staticmethod
        def pin_directory_identity(path: Path, expected_id: PhysicalObjectId) -> Any:
            return _pin_directory_identity(path, expected_id)

        @staticmethod
        def pin_file_identity(path: Path, expected_id: str, *, expected_parent_id: str | None = None) -> Any:
            return _pin_file_identity(path, expected_id, expected_parent_id=expected_parent_id)

        def secure_directory(self, path: Path) -> None:
            inherit_flags = ntsecuritycon.OBJECT_INHERIT_ACE | ntsecuritycon.CONTAINER_INHERIT_ACE
            expected = _pinned_dir_identity(path)
            if expected is None:
                self._secure(path, inherit_flags)
                return
            self._secure_directory_by_handle(path, inherit_flags, expected)

        def secure_file(self, path: Path) -> None:
            self._secure(path, 0)

        def file_mode(self, path: Path) -> int | None:
            return None  # access is the file's ACL; Windows keeps its earlier behaviour (spec 5.9)

        def restore_file_mode(self, path: Path, mode: int | None) -> None:
            return None

        def file_acl(self, path: Path) -> str | None:
            try:
                sd = _security_descriptor(path, win32security.DACL_SECURITY_INFORMATION)
                return str(
                    win32security.ConvertSecurityDescriptorToStringSecurityDescriptor(
                        sd, win32security.SDDL_REVISION_1, win32security.DACL_SECURITY_INFORMATION
                    )
                )
            except (OSError, pywintypes.error) as err:
                raise _inspect_error(path, err) from err

        def restore_file_acl(self, path: Path, acl: str | None) -> None:
            if acl is None:
                return None
            if Path.is_symlink is not _ORIG_PATH_IS_SYMLINK and path.is_symlink():
                raise BrainError(ErrorCode.UNSAFE_PATH, f"unsafe link: {path}")
            if (pin := _pinned_file_identity(path)) is not None:
                win_pinned_restore_file_acl(path, acl, pin[0], pin[1])
                return None
            try:
                if _is_reparse_or_link(os.lstat(path)):
                    raise BrainError(ErrorCode.UNSAFE_PATH, f"unsafe link: {path}")
                sd = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(
                    acl, win32security.SDDL_REVISION_1
                )
                dacl = sd.GetSecurityDescriptorDacl()
                control, _ = sd.GetSecurityDescriptorControl()
                flags = win32security.DACL_SECURITY_INFORMATION | (
                    win32security.PROTECTED_DACL_SECURITY_INFORMATION
                    if (control & win32security.SE_DACL_PROTECTED)
                    else win32security.UNPROTECTED_DACL_SECURITY_INFORMATION
                )
                win32security.SetNamedSecurityInfo(
                    os.fspath(path), win32security.SE_FILE_OBJECT, flags, None, None, dacl, None
                )
            except (pywintypes.error, OSError) as err:
                raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot restore {path}: {err}") from err

        @staticmethod
        def _build_owner_only_dacl(inherit_flags: int) -> tuple[Any, Any]:
            user_sid = _current_user_sid()
            cached_sids = _SECURE_PYSID_CACHE.get(user_sid)
            if cached_sids is None:
                user = win32security.ConvertStringSidToSid(user_sid)
                system = win32security.ConvertStringSidToSid(_SYSTEM_SID)
                if _USER_SID_CACHE and user_sid == _USER_SID_CACHE[0]:
                    _SECURE_PYSID_CACHE[user_sid] = (user, system)
            else:
                user, system = cached_sids
            dacl = win32security.ACL()
            for sid in (user, system):
                dacl.AddAccessAllowedAceEx(
                    win32security.ACL_REVISION_DS, inherit_flags, ntsecuritycon.FILE_ALL_ACCESS, sid
                )
            return user, dacl

        @classmethod
        def _secure_directory_by_handle(
            cls, path: Path, inherit_flags: int, expected: PhysicalObjectId
        ) -> None:
            from superbrain.adapters.os.physical_fs import win_physical_id_from_handle

            sec_info = (
                win32security.OWNER_SECURITY_INFORMATION
                | win32security.DACL_SECURITY_INFORMATION
                | win32security.PROTECTED_DACL_SECURITY_INFORMATION
            )
            access = (
                win32con.READ_CONTROL | win32con.WRITE_DAC | win32con.WRITE_OWNER
                | ntsecuritycon.FILE_READ_ATTRIBUTES
            )
            share = win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE | win32con.FILE_SHARE_DELETE
            flags = win32con.FILE_FLAG_BACKUP_SEMANTICS | 0x00200000  # FILE_FLAG_OPEN_REPARSE_POINT
            try:
                handle = win32file.CreateFile(os.fspath(path), access, share, None, win32con.OPEN_EXISTING, flags, None)
            except pywintypes.error as err:
                if err.winerror in _NOT_FOUND_ERRORS:
                    raise BrainError(ErrorCode.UNSAFE_PATH, f"directory disappeared before hardening: {path}") from err
                raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot restrict {path}: {err}") from err
            try:
                ident = win_physical_id_from_handle(int(handle), path)
                if ident.is_link or not ident.is_dir or ident.token() != expected.token():
                    raise BrainError(ErrorCode.UNSAFE_PATH, f"directory identity changed before hardening: {path}")
                user, dacl = cls._build_owner_only_dacl(inherit_flags)
                win32security.SetSecurityInfo(
                    int(handle), win32security.SE_FILE_OBJECT, sec_info, user, cast(Any, None), dacl, cast(Any, None)
                )
            except BrainError:
                raise
            except pywintypes.error as err:
                if err.winerror in _NOT_FOUND_ERRORS:
                    fnf = FileNotFoundError(str(path))
                    fnf.__cause__ = err
                    raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot restrict {path}: {err}") from fnf
                raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot restrict {path}: {err}") from err
            finally:
                handle.Close()

        @classmethod
        def _secure(cls, path: Path, inherit_flags: int) -> None:
            try:
                user, dacl = cls._build_owner_only_dacl(inherit_flags)
                win32security.SetNamedSecurityInfo(
                    os.fspath(path),
                    win32security.SE_FILE_OBJECT,
                    win32security.OWNER_SECURITY_INFORMATION
                    | win32security.DACL_SECURITY_INFORMATION
                    | win32security.PROTECTED_DACL_SECURITY_INFORMATION,
                    user,
                    None,
                    dacl,
                    None,
                )
            except pywintypes.error as err:
                if err.winerror in _NOT_FOUND_ERRORS:
                    fnf = FileNotFoundError(str(path))
                    fnf.__cause__ = err
                    raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot restrict {path}: {err}") from fnf
                raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot restrict {path}: {err}") from err

        def problems(self, root: Path) -> list[PermissionProblem]:
            user = _current_user_sid()
            allowed = {user, _SYSTEM_SID}

            def inspect_entry(path: Path) -> list[PermissionProblem]:
                reason = self._entry_problem(path, user, allowed)
                return [PermissionProblem(path, reason)] if reason else []

            return _collect_problems(_non_symlink_tree(root), root, inspect_entry)

        def object_problems(self, path: Path) -> list[PermissionProblem]:
            user = _current_user_sid()
            return self._object_problems(path, user)

        def _object_problems(self, path: Path, user: str) -> list[PermissionProblem]:
            if _pinned_dir_identity(path) is None:
                if Path.is_symlink is _ORIG_PATH_IS_SYMLINK:
                    try:
                        if stat.S_ISLNK(os.lstat(path).st_mode):
                            return []
                    except OSError:
                        pass
                elif path.is_symlink():
                    return []
            reason = self._entry_problem(path, user, {user, _SYSTEM_SID})
            return [PermissionProblem(path, reason)] if reason else []

        @staticmethod
        def _entry_problem(path: Path, user: str, allowed: set[str]) -> str | None:
            try:
                owner, aces = _owner_and_allowed_aces(path)
            except FileNotFoundError as err:
                raise _inspect_error(path, err) from err
            if owner != user:
                return f"owned by {owner}, not the current user"
            if aces is None:
                return "NULL DACL grants everyone access"
            for _flags, _mask, sid in aces:
                if sid not in allowed:
                    return f"ACE grants access to {sid}"
            return None

        def check_ancestors(self, path: Path) -> list[PermissionProblem]:
            # Rights that let a holder rename/delete the ancestor or its entries, or rewrite its DACL or owner.
            # DELETE on the ancestor itself suffices to rename it away (given add-subdirectory elsewhere), except for
            # the root of a volume, which nobody can rename or delete.
            child_or_acl = ntsecuritycon.FILE_DELETE_CHILD | ntsecuritycon.WRITE_DAC | ntsecuritycon.WRITE_OWNER
            takeover = child_or_acl | ntsecuritycon.GENERIC_ALL
            found: list[PermissionProblem] = []
            trusted = {_current_user_sid(), _SYSTEM_SID, _ADMINISTRATORS_SID, _TRUSTED_INSTALLER_SID}
            for ancestor in _ancestors(path):
                try:
                    owner, aces = _owner_and_allowed_aces(ancestor)
                except FileNotFoundError:
                    continue
                if owner not in trusted:
                    found.append(PermissionProblem(ancestor, f"owned by {owner}, who can rewrite its DACL"))
                elif aces is None:
                    found.append(PermissionProblem(ancestor, "NULL DACL grants everyone full access"))
                else:
                    rights = takeover if _is_volume_root(ancestor) else takeover | ntsecuritycon.DELETE
                    for flags, mask, sid in aces:
                        if sid not in trusted and not flags & _INHERIT_ONLY_ACE and mask & rights:
                            found.append(
                                PermissionProblem(ancestor, f"ACE grants takeover rights to {sid} (mask {mask:#x})")
                            )
                            break
            return found
