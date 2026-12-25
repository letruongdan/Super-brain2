"""256-bucket sharded durable dedup binding storage for hook outbox streams (SP2-5)."""

from __future__ import annotations

import json
import os
import stat
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from superbrain.core._kernel_base import require_sha256_digest
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.capture import (
    CAPTURE_GAP_REASONS,
    CaptureEventRecord,
    OutboxDirRenamer,
    OutboxPermissionsPort,
    require_capture_sequence,
    require_iso_utc_timestamp,
)
from superbrain.storage._outbox_durable import raise_storage_error
from superbrain.storage._outbox_io import (
    _O_BINARY,
    _O_NOFOLLOW,
    _PART_SUFFIX,
    _STREAMS_DIR,
    GAP_STAMP_FENCE_VERSION,
    active_deadline_check,
    ensure_dir_tree_atomic,
    entry_is_link,
    is_link_path,
    replace_file_resilient,
    staging_cleanup_allowed,
    streams_fence_version,
    sync_dir,
    unlink_before_deadline,
    verify_owner_only,
    write_all_fd,
)

_BINDINGS_DIR = ".bindings"
_BINDINGS_SCHEMA_VERSION = 3
_GAP_BINDINGS_SCHEMA_VERSION = 4  # a bucket holding a gap-stamped row; 4e33772 reads schema 3 only
_MAX_BUCKET_BYTES = 262_144
DEFAULT_MAX_STREAM_BINDING_KEYS = 65_536


@dataclass(frozen=True)
class HookBindingRecord:
    """Immutable durable dedup binding entry mapping an opaque ``dedup_key`` to its bound event slot."""

    key: str
    sequence: int
    event_id: str
    recorded_at: str
    payload_digest: str | None = None
    # (gap_id, reason, recorded_at, duration_ms) of the fallback gap that stands in for this slot; fixed once written
    gap: tuple[str, str, str, int] | None = None


def binding_row(rec: HookBindingRecord) -> list[JsonValue]:
    """Serialized row: five elements, plus the gap stamp as a sixth when the slot carries a fallback gap."""
    row: list[JsonValue] = [rec.key, rec.sequence, rec.event_id, rec.recorded_at, rec.payload_digest]
    if rec.gap is not None:
        row.append(list(rec.gap))
    return row


def _parse_gap_stamp(raw: object) -> tuple[str, str, str, int]:
    if (
        not isinstance(raw, list) or len(raw) != 4 or not isinstance(raw[0], str) or not raw[0]
        or not isinstance(raw[1], str) or raw[1] not in CAPTURE_GAP_REASONS
        or type(raw[3]) is not int or raw[3] < 0
    ):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "corrupt hook binding gap stamp")
    return raw[0], raw[1], require_iso_utc_timestamp(raw[2]), raw[3]


def _gap_fenced(stream_dir: Path, perms: OutboxPermissionsPort) -> bool:
    return stream_dir.parent.name == _STREAMS_DIR and (
        streams_fence_version(stream_dir.parent, perms) >= GAP_STAMP_FENCE_VERSION
    )


def bucket_name_for_key(dedup_key: str) -> str:
    """Return deterministic two-hex-digit bucket filename for a validated ``sha256:...`` dedup key."""
    require_sha256_digest(dedup_key)
    return f"{dedup_key[7:9]}.json"


def _verify_bindings_dir_node(stream_dir: Path, perms: OutboxPermissionsPort) -> Path | None:
    """Verify ``stream_dir`` and ``.bindings`` node are non-link, typed, and owner-only without full scan."""
    if os.path.lexists(stream_dir) and is_link_path(stream_dir):
        raise BrainError(ErrorCode.UNSAFE_PATH, "stream directory is a link")
    bdir = stream_dir / _BINDINGS_DIR
    if not os.path.lexists(bdir):
        return None
    if is_link_path(bdir):
        raise BrainError(ErrorCode.UNSAFE_PATH, "bindings directory is a link")
    if not stat.S_ISDIR(os.lstat(bdir).st_mode):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "bindings path is not a directory")
    verify_owner_only(bdir, perms)
    return bdir


def verify_bindings_dir(stream_dir: Path, perms: OutboxPermissionsPort, *, sweep: bool = False) -> Path | None:
    """Verify ``.bindings`` directory inside ``stream_dir`` is safe and owner-only; remove ``.part`` only on a sweep."""
    bdir = _verify_bindings_dir_node(stream_dir, perms)
    if bdir is None:
        return None
    with os.scandir(bdir) as it:
        for entry in it:
            if entry_is_link(entry):
                raise BrainError(ErrorCode.UNSAFE_PATH, "binding bucket is a link")
            if sweep and entry.name.endswith(_PART_SUFFIX):
                unlink_before_deadline(Path(entry.path))
    return bdir


def parse_binding_row(row: object) -> HookBindingRecord:
    """Validate and decode a serialized 5-element binding row (6 with a gap stamp)."""
    if (
        not isinstance(row, list)
        or len(row) not in (5, 6)
        or not isinstance(row[0], str)
        or not isinstance(row[2], str)
        or not row[2]
    ):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "corrupt hook binding entry")
    try:
        key = require_sha256_digest(row[0])
    except BrainError as err:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "corrupt hook binding key") from err
    seq = require_capture_sequence(row[1])
    rec_at = require_iso_utc_timestamp(row[3])
    digest_val = row[4]
    if digest_val is not None:
        if not isinstance(digest_val, str):
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "corrupt hook binding digest")
        try:
            require_sha256_digest(digest_val)
        except BrainError as err:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "corrupt hook binding digest") from err
    gap = _parse_gap_stamp(row[5]) if len(row) == 6 else None
    return HookBindingRecord(key, seq, row[2], rec_at, digest_val, gap)


def read_binding_bucket(
    stream_dir: Path, bucket_name: str, perms: OutboxPermissionsPort
) -> dict[str, HookBindingRecord]:
    """Load and validate one shard file ``.bindings/<bucket_name>``."""
    bdir = _verify_bindings_dir_node(stream_dir, perms)
    if bdir is None:
        return {}
    path = bdir / bucket_name
    if not os.path.lexists(path):
        return {}
    if is_link_path(path):
        raise BrainError(ErrorCode.UNSAFE_PATH, "binding bucket is a link")
    if not stat.S_ISREG(os.lstat(path).st_mode):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "binding bucket is not a regular file")
    verify_owner_only(path, perms)
    fd = os.open(path, os.O_RDONLY | _O_BINARY | _O_NOFOLLOW)
    try:
        raw_bytes = os.read(fd, _MAX_BUCKET_BYTES + 1)
    finally:
        os.close(fd)
    if len(raw_bytes) > _MAX_BUCKET_BYTES:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "binding bucket exceeds size bound")
    try:
        obj = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as err:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "corrupt binding bucket") from err
    if (
        not isinstance(obj, dict)
        or type(obj.get("schema_version")) is not int
        or obj.get("schema_version") not in (_BINDINGS_SCHEMA_VERSION, _GAP_BINDINGS_SCHEMA_VERSION)
        or not isinstance(obj.get("entries"), list)
    ):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "corrupt binding bucket schema")
    out: dict[str, HookBindingRecord] = {}
    for row in obj["entries"]:
        rec = parse_binding_row(row)
        if bucket_name_for_key(rec.key) != bucket_name or rec.key in out:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "corrupt binding bucket entry key")
        out[rec.key] = rec
    return out


def count_all_bindings(stream_dir: Path, perms: OutboxPermissionsPort) -> int:
    """Count distinct durable bindings across every ``.bindings/*.json`` shard in ``stream_dir``."""
    bdir = verify_bindings_dir(stream_dir, perms)
    if bdir is None:
        return 0
    total = 0
    with os.scandir(bdir) as it:
        for entry in it:
            if entry.name.endswith(".json"):
                total += len(read_binding_bucket(stream_dir, entry.name, perms))
    return total


def lookup_binding(stream_dir: Path, dedup_key: str, perms: OutboxPermissionsPort) -> HookBindingRecord | None:
    """Look up ``dedup_key`` in its 256-way sharded bucket without loading sibling buckets."""
    rec, _bucket, _entries = lookup_binding_with_bucket(stream_dir, dedup_key, perms)
    return rec


def lookup_binding_with_bucket(
    stream_dir: Path, dedup_key: str, perms: OutboxPermissionsPort
) -> tuple[HookBindingRecord | None, str, dict[str, HookBindingRecord]]:
    """Look up ``dedup_key`` and return ``(record_or_none, bucket_name, bucket_entries)``."""
    bucket = bucket_name_for_key(dedup_key)
    entries = read_binding_bucket(stream_dir, bucket, perms)
    return entries.get(dedup_key), bucket, entries


def _merge_binding(entries: dict[str, HookBindingRecord], binding: HookBindingRecord) -> tuple[bool, bool]:
    """Apply upsert semantics in memory and return ``(changed, added)``; a conflicting slot raises."""
    existing = entries.get(binding.key)
    if existing is None:
        entries[binding.key] = binding
        return True, True
    if existing.sequence != binding.sequence or existing.event_id != binding.event_id:
        raise BrainError(ErrorCode.IDEMPOTENCY_CONFLICT, "idempotency conflict")
    if None not in (existing.payload_digest, binding.payload_digest) and (
        existing.payload_digest != binding.payload_digest
    ):
        raise BrainError(ErrorCode.IDEMPOTENCY_CONFLICT, "idempotency conflict")
    merged = replace(existing, payload_digest=existing.payload_digest or binding.payload_digest,
                     gap=existing.gap or binding.gap)  # a stored gap stamp is never replaced
    if merged != existing:
        entries[binding.key] = merged
        return True, False
    return False, False


def _serialize_bucket(entries: dict[str, HookBindingRecord]) -> bytes:
    rows: list[JsonValue] = [binding_row(e) for _k, e in sorted(entries.items())]
    stamped = any(e.gap is not None for e in entries.values())
    version = _GAP_BINDINGS_SCHEMA_VERSION if stamped else _BINDINGS_SCHEMA_VERSION
    payload = canonical_json({"schema_version": version, "entries": rows})
    if len(payload) > _MAX_BUCKET_BYTES:
        raise BrainError(ErrorCode.STORAGE_FULL, "hook dedup binding bucket full")
    return payload


def place_binding(
    entries: dict[str, HookBindingRecord], binding: HookBindingRecord,
    is_event_acked: Callable[[int], bool] | None = None, *, window_full: bool = False,
) -> tuple[bytes | None, int]:
    """Upsert ``binding`` into ``entries`` and return ``(payload_or_none, change in the number of keys)``.

    At a limit (``window_full``, or the bucket's own bytes) the key takes the place of the oldest key in its bucket
    whose event the brain holds. The limit is thereby how far back a repeat is recognised (each bucket holds about
    1/256 of it), and one bucket write stays the whole change. Recovery calls this too, so a binding that was
    accepted before a crash fits again after it. Events not delivered yet, and slots held by a gap whose event may
    still come, keep their place; ``STORAGE_FULL`` when the bucket holds nothing else.
    """
    before = len(entries)
    changed, added = _merge_binding(entries, binding)
    if not changed:
        return None, 0
    delivered = sorted(
        (rec for rec in entries.values() if rec.key != binding.key and is_event_acked(rec.sequence)),
        key=lambda rec: rec.sequence,
    ) if is_event_acked is not None else []
    if window_full and added:
        if not delivered:
            raise BrainError(ErrorCode.STORAGE_FULL, "hook dedup binding window full")
        del entries[delivered.pop(0).key]
    while True:
        try:
            return _serialize_bucket(entries), len(entries) - before
        except BrainError:
            if not delivered:
                raise
            del entries[delivered.pop(0).key]


def project_recovered_buckets(
    stream_dir: Path, items: Sequence[HookBindingRecord], perms: OutboxPermissionsPort,
    is_event_acked: Callable[[int], bool],
) -> dict[str, dict[str, HookBindingRecord]]:
    """Read-only: each bucket as recovery will publish it after flushing ``items`` in order (size-checked)."""
    projected: dict[str, dict[str, HookBindingRecord]] = {}
    for item in items:
        name = bucket_name_for_key(item.key)
        if name not in projected:
            projected[name] = read_binding_bucket(stream_dir, name, perms)
        place_binding(projected[name], item, is_event_acked)
    return projected


def prepare_binding_upsert(
    stream_dir: Path,
    binding: HookBindingRecord,
    perms: OutboxPermissionsPort,
    *,
    preloaded_entries: dict[str, HookBindingRecord] | None = None,
    is_event_acked: Callable[[int], bool] | None = None,
    window_full: bool = False,
) -> tuple[str, bytes | None, int]:
    """Validate conflicts and bucket capacity read-only; return ``(bucket, payload_or_none, change in key count)``."""
    bucket_name = bucket_name_for_key(binding.key)
    entries = (
        dict(preloaded_entries)
        if preloaded_entries is not None
        else read_binding_bucket(stream_dir, bucket_name, perms)
    )
    payload, change = place_binding(entries, binding, is_event_acked, window_full=window_full)
    if payload is not None and any(e.gap is not None for e in entries.values()) and not _gap_fenced(stream_dir, perms):
        # gap-stamped rows: fence 5 must stop every earlier binary (4e33772 reads five-field rows) before they exist
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "slot reservation requires the version 5 fence")
    return bucket_name, payload, change


def write_prepared_binding_bucket(
    stream_dir: Path,
    bucket_name: str,
    payload: bytes,
    perms: OutboxPermissionsPort,
    *,
    renamer: OutboxDirRenamer | None,
    check_deadline: Callable[[], None] | None = None,
) -> None:
    """Persist validated ``payload`` atomically into ``.bindings/<bucket_name>``."""
    bdir = _verify_bindings_dir_node(stream_dir, perms)
    if bdir is None:
        bdir = stream_dir / _BINDINGS_DIR
        ensure_dir_tree_atomic(bdir, perms, renamer, check_deadline=check_deadline)
    final_path = bdir / bucket_name
    tmp_path = bdir / f".bucket-{uuid.uuid4().hex}{_PART_SUFFIX}"
    fd = -1
    committed = False
    try:
        fd = os.open(tmp_path, os.O_RDWR | os.O_CREAT | os.O_EXCL | _O_BINARY | _O_NOFOLLOW, 0o600)
        write_all_fd(fd, payload)
        perms.secure_file(tmp_path)
        dl = check_deadline or active_deadline_check()
        if dl is not None:
            dl()
        os.fsync(fd)
        os.close(fd)
        fd = -1
        if dl is not None:
            dl()
        replace_file_resilient(tmp_path, final_path)
        sync_dir(bdir)
        committed = True
    except BrainError:
        raise
    except OSError as err:
        raise raise_storage_error(err, "cannot write hook binding bucket") from err
    finally:
        if fd != -1:
            try:
                os.close(fd)
            except OSError:
                pass
        if not committed and staging_cleanup_allowed():
            tmp_path.unlink(missing_ok=True)


def upsert_binding(
    stream_dir: Path,
    binding: HookBindingRecord,
    perms: OutboxPermissionsPort,
    *,
    renamer: OutboxDirRenamer | None,
    check_deadline: Callable[[], None] | None = None,
    is_event_acked: Callable[[int], bool] | None = None,
) -> None:
    """Persist ``binding`` atomically in its shard file. Only a caller that counts the keys again afterwards may pass
    ``is_event_acked``, which lets a full bucket give up delivered keys."""
    bucket_name, payload, _change = prepare_binding_upsert(stream_dir, binding, perms, is_event_acked=is_event_acked)
    if payload is not None:
        write_prepared_binding_bucket(
            stream_dir, bucket_name, payload, perms, renamer=renamer, check_deadline=check_deadline
        )


def backfill_binding_digest_if_missing(
    stream_dir: Path,
    cached: HookBindingRecord | None,
    payload_digest: str,
    perms: OutboxPermissionsPort,
    *,
    renamer: OutboxDirRenamer | None,
    check_deadline: Callable[[], None] | None,
) -> None:
    """Backfill ``payload_digest`` on a v1-migrated binding when first observed on retry."""
    if cached is None or cached.payload_digest is not None:
        return
    updated = replace(cached, payload_digest=payload_digest)
    upsert_binding(stream_dir, updated, perms, renamer=renamer, check_deadline=check_deadline)


def prepare_hook_binding_upsert(
    stream_dir: Path,
    *,
    dedup_key: str | None,
    record: CaptureEventRecord,
    payload_digest: str,
    perms: OutboxPermissionsPort,
    preloaded_entries: dict[str, HookBindingRecord] | None = None,
    is_event_acked: Callable[[int], bool] | None = None,
    window_full: bool = False,
) -> tuple[HookBindingRecord, str, bytes | None, int] | None:
    """Validate and serialize sharded binding update before mutating cursor state."""
    if dedup_key is None:
        return None
    binding = HookBindingRecord(dedup_key, record.sequence, record.event_id, record.recorded_at, payload_digest)
    bucket_name, payload, change = prepare_binding_upsert(
        stream_dir, binding, perms, preloaded_entries=preloaded_entries, is_event_acked=is_event_acked,
        window_full=window_full,
    )
    return binding, bucket_name, payload, change
