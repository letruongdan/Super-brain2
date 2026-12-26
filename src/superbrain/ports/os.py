"""OS-facing ports."""

from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable

from superbrain.ports.clock import Clock, MonotonicClock


class PathSafety(Protocol):
    def reject_unsafe_path(self, raw: str) -> None:
        """Raise ``BrainError(UNSAFE_PATH)`` for path spellings that bypass normal path rules."""
        ...

    def reject_links(self, path: Path, *, entries: Sequence[Path] = ()) -> None:
        """Raise ``BrainError(UNSAFE_PATH)`` if ``path``, an existing ancestor or an existing entry is a link."""
        ...


@dataclass(frozen=True)
class PermissionProblem:
    path: Path
    reason: str


class PermissionGuard(Protocol):
    def secure_directory(self, path: Path) -> None:
        """Make ``path`` accessible to the current user (and SYSTEM on Windows) only."""
        ...

    def secure_file(self, path: Path) -> None:
        """Make the file ``path`` accessible to the current user (and SYSTEM on Windows) only."""
        ...

    def problems(self, root: Path) -> list[PermissionProblem]:
        """Recursively report entries under ``root`` (including ``root``) that others can access."""
        ...

    def object_problems(self, path: Path) -> list[PermissionProblem]:
        """Like ``problems``, for ``path`` itself only (never its children)."""
        ...

    def check_ancestors(self, path: Path) -> list[PermissionProblem]:
        """Report ancestors of ``path`` where another account could rename, delete or replace entries."""
        ...

    def file_mode(self, path: Path) -> int | None:
        """Permission bits the user gave the file ``path``; ``None`` where access is an ACL (Windows)."""
        ...

    def restore_file_mode(self, path: Path, mode: int | None) -> None:
        """Give the file ``path`` back the bits ``file_mode`` reported; ``None`` changes nothing."""
        ...

    def file_acl(self, path: Path) -> str | None:
        """Platform ACL string the user gave ``path`` (Windows SDDL DACL); ``None`` on POSIX."""
        ...

    def restore_file_acl(self, path: Path, acl: str | None) -> None:
        """Restore the platform ACL string ``file_acl`` reported; ``None`` changes nothing."""
        ...


@runtime_checkable
class PermissionProbe(Protocol):
    def can_secure(self, path: Path) -> bool:
        """Whether ``secure_file`` would leave ``path`` this account's alone; changes nothing."""
        ...

    def can_add_to(self, directory: Path, *, a_folder: bool) -> bool:
        """Whether this account may create a file (or a folder) in ``directory``; changes nothing."""
        ...


class DurabilityTier(StrEnum):
    POWER_LOSS = "power_loss_durable"
    PROCESS_CRASH = "process_crash_durable"


@dataclass(frozen=True)
class DurabilityReport:
    tier: DurabilityTier
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class FsInfo:
    fs_type: str
    remote: bool


@dataclass(frozen=True)
class PhysicalObjectId:
    """Non-following filesystem object identity used to detect replacement and link swaps."""

    volume_id: str
    object_id: str
    is_link: bool
    is_dir: bool

    def token(self) -> str:
        """Stable serialized identity combining volume and object identifiers."""
        return f"{self.volume_id}:{self.object_id}"


@runtime_checkable
class PinnedDirectoryPermissionGuard(PermissionGuard, Protocol):
    def pin_directory_identity(self, path: Path, expected_id: PhysicalObjectId) -> AbstractContextManager[None]:
        """Bind subsequent ``secure_directory(path)`` to write ACL/mode only via a handle matching ``expected_id``."""
        ...


@runtime_checkable
class PinnedFilePermissionGuard(PermissionGuard, Protocol):
    def pin_file_identity(
        self,
        path: Path,
        expected_id: str,
        *,
        expected_parent_id: str | None = None,
    ) -> AbstractContextManager[None]:
        """Bind subsequent ``restore_file_mode``/``restore_file_acl`` on ``path`` to an open handle matching ID."""
        ...


class DurablePublisher(Protocol):
    def write_new(self, path: Path, data: bytes) -> None:
        """Create ``path`` exclusively, write all of ``data`` and make the content durable."""
        ...

    def publish(self, staging: Path, final: Path) -> None:
        """Atomically move ``staging`` to ``final`` (replacing it), then make the directory entry durable."""
        ...

    def rename_dir(self, src: Path, dst: Path) -> None:
        """Rename a directory; ``FileExistsError`` if ``dst`` exists; then make the parent durable."""
        ...

    def sync_directory(self, directory: Path) -> None:
        """Make the entries of ``directory`` durable (a no-op where the OS does that on rename)."""
        ...

    def flush_file(self, path: Path) -> None:
        """Make the content of the existing file ``path``, which nothing else is writing, durable."""
        ...

    def durability(self, directory: Path, env: Mapping[str, str]) -> DurabilityReport:
        """Report the tier ``directory`` can honestly claim, with reasons for anything below power-loss."""
        ...


class NoReplacePublisher(DurablePublisher, Protocol):
    def publish_no_replace(self, staging: Path, final: Path) -> None:
        """Atomically move ``staging`` to ``final`` without replacing an existing target (``FileExistsError``)."""
        ...


class PhysicalFsPort(Protocol):
    def stat_physical_identity(self, path: Path) -> PhysicalObjectId | None:
        """Inspect ``path`` without following links; ``None`` if absent."""
        ...

    def same_volume(self, first: Path, second: Path) -> bool:
        """Whether ``first`` and ``second`` reside on the same filesystem/volume."""
        ...


@runtime_checkable
class PinnedDirectoryCreator(PhysicalFsPort, Protocol):
    def ensure_dir_on_volume(
        self,
        path: Path,
        *,
        expected_vol: str | None = None,
        expected_parent_id: PhysicalObjectId,
        mode: int = 0o700,
    ) -> PhysicalObjectId:
        """Create/open ``path`` anchored to its verified parent handle on ``expected_vol``."""
        ...


class LockHandle(Protocol):
    """An exclusive inter-process lock on a lock file, plus its payload (the bytes after the lock region)."""

    def read_payload(self) -> bytes:
        """The whole payload; payload offset 0 is the first byte after the lock region (empty for a new file)."""
        ...

    def write_payload(self, offset: int, data: bytes) -> None:
        """Write ``data`` at payload ``offset`` and make it durable before returning."""
        ...

    def release(self) -> None:
        """Unlock and close; never deletes the lock file. Idempotent."""
        ...


class LockFactory(Protocol):
    def acquire(self, path: Path) -> LockHandle:
        """Lock the existing file ``path`` without waiting; ``BrainError(WRITER_HELD)`` if another holder has it."""
        ...


class LockProbePort(Protocol):
    def probe_held(self, path: Path) -> bool:
        """Return True iff another process holds an exclusive writer lock on ``path`` without acquiring one.

        Never creates or modifies ``path``; returns False if missing and raises ``UNSAFE_PATH`` on symlinks/links.
        """
        ...


@dataclass(frozen=True)
class PlatformTraits:
    sqlite_full_fsync: bool
    restrict_umask: bool
    default_scratch_base: Path | Callable[[], Path | None] | None = None
    resolve_temp_links: bool = False
    temp_dir: Path | Callable[[], Path] | None = None
    stage_private_dirs: bool = False
    platform: str = "unknown"

    def resolved_default_scratch_base(self) -> Path | None:
        """Evaluate ``default_scratch_base`` when callable, or return it directly."""
        value = self.default_scratch_base
        if value is None or isinstance(value, Path):
            return value
        return value()

    def resolved_temp_dir(self) -> Path | None:
        """Evaluate ``temp_dir`` when callable, or return it directly."""
        value = self.temp_dir
        if value is None or isinstance(value, Path):
            return value
        return value()


@dataclass(frozen=True)
class OsAdapters:
    paths: PathSafety
    permissions: PermissionGuard
    publisher: DurablePublisher
    locks: LockFactory
    clock: Clock
    traits: PlatformTraits
    monotonic: MonotonicClock
    physical: PhysicalFsPort | None = None
