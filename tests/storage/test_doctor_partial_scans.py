"""A scan of ``brain doctor`` that reads a part says so, reads another part next time, and never skips the logs.

Requirement sources: F83, F96, F117 and F227 in docs/deferred-work.md; the owner chose the design on 2027-01-02.
"""

from __future__ import annotations

import builtins
import os
from pathlib import Path
from typing import Any

import pytest

from superbrain.application._privacy_canary import KernelPrivacyScanner
from superbrain.application.privacy import PrivacyFilter
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.ids import new_id
from superbrain.core.kernel import FilterPolicy
from superbrain.ports.doctor import DoctorScanLimits, PrivacyRescanSummary
from superbrain.storage._doctor_probes import run_privacy_rescan
from superbrain.storage._doctor_storage_probes import _sample_cas_blobs
from superbrain.storage.layout import DataRoot

SECRET = b"password=hunter2-canary-value\n"


def _blobs(base: Path, count: int, bad: int | None = None) -> list[tuple[str, Path, int]]:
    items = []
    for number in range(count):
        data = SECRET if number == bad else f"plain words {number}".encode()
        path = base / f"blob-{number:03d}"
        path.write_bytes(data)
        items.append((digest_bytes(data), path, len(data)))
    return items


def _scan(base: Path, items: list[tuple[str, Path, int]], **limits: Any) -> PrivacyRescanSummary:
    return run_privacy_rescan(DataRoot.at(base), items, DoctorScanLimits(**limits), KernelPrivacyScanner())


@pytest.mark.parametrize("bad", [0, 7, 19])
def test_a_secret_anywhere_in_a_large_store_is_found_in_the_end(tmp_path: Path, bad: int) -> None:
    items = _blobs(tmp_path, 20, bad)
    found = [_scan(tmp_path, items, max_privacy_rescan_items=5) for _ in range(300)]  # missed by all: 0.75 ** 300
    assert all(one.truncated and one.scanned_items == 5 and one.stored_items == 20 for one in found)
    assert any(one.findings for one in found) and not all(one.findings for one in found)


def test_a_damaged_file_anywhere_in_a_large_store_is_found_in_the_end(tmp_path: Path) -> None:
    items = _blobs(tmp_path, 20)
    items[13][1].write_bytes(b"changed")
    limits = DoctorScanLimits(max_cas_sample_blobs=5)
    results = [_sample_cas_blobs(items, limits, []) for _ in range(300)]
    assert all(sampled == 5 and cut for sampled, _bytes, cut, _bad in results)
    assert any(bad for *_rest, bad in results)


@pytest.mark.parametrize("name", ["brain.log", "brain.log.3", "brain.log.20", "other.log"])
def test_a_large_store_does_not_keep_the_logs_from_being_read(tmp_path: Path, name: str) -> None:
    root = DataRoot.at(tmp_path)
    root.logs_dir.mkdir(parents=True)
    (root.logs_dir / name).write_bytes(SECRET)
    summary = _scan(tmp_path, _blobs(tmp_path, 20), max_privacy_rescan_items=5)
    assert [(one.holder_kind, one.holder_id) for one in summary.findings][:1] == [("log", name)]
    assert summary.truncated and not summary.logs_truncated


def test_every_log_the_daemon_keeps_is_read(tmp_path: Path) -> None:
    root = DataRoot.at(tmp_path)
    root.logs_dir.mkdir(parents=True)
    for name in ("brain.log", *(f"brain.log.{number}" for number in range(1, 21))):
        (root.logs_dir / name).write_bytes(b"")
    summary = _scan(tmp_path, [])
    assert summary.scanned_items == 21 and not summary.truncated


@pytest.mark.parametrize("where", ["store", "log"])
def test_a_file_that_cannot_be_opened_is_not_called_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    items = _blobs(tmp_path, 1)
    root = DataRoot.at(tmp_path)
    root.logs_dir.mkdir(parents=True)
    (root.logs_dir / "brain.log").write_bytes(b"")
    closed = items[0][1] if where == "store" else root.logs_dir / "brain.log"
    real = builtins.open

    def refuse(file: Any, *args: Any, **kwargs: Any) -> Any:
        if Path(file) == closed:
            raise PermissionError(13, "denied")
        return real(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", refuse)
    assert _scan(tmp_path, items).unread_items == 1
    monkeypatch.undo()
    assert _scan(tmp_path, items).unread_items == 0
    closed.unlink()
    assert _scan(tmp_path, items).unread_items == 0, "deleted since the list was made"


def test_the_logs_of_the_hooks_are_read_too(tmp_path: Path) -> None:
    hooks = tmp_path / "config" / "capture-logs"
    hooks.mkdir(parents=True)
    for name in ("codex-0123456789ab.log", "claude-code-0123456789ab.2027-01-02.log"):
        (hooks / name).write_bytes(SECRET)
    summary = run_privacy_rescan(
        DataRoot.at(tmp_path), [], DoctorScanLimits(), KernelPrivacyScanner(), hook_logs_dir=hooks
    )
    assert {one.holder_id for one in summary.findings} == {one.name for one in hooks.iterdir()}


@pytest.mark.parametrize("closed", ["brain.log.1", "logs"])
def test_a_log_that_cannot_be_looked_at_is_not_taken_for_a_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, closed: str
) -> None:
    root = DataRoot.at(tmp_path)
    root.logs_dir.mkdir(parents=True)
    (root.logs_dir / "brain.log.1").write_bytes(b"")
    (root.logs_dir / "link.log").symlink_to(root.logs_dir / "brain.log.1")
    real = os.lstat

    def refuse(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
        if Path(path).name == closed:
            raise PermissionError(13, "denied")
        return real(path, *args, **kwargs)

    assert (_scan(tmp_path, []).scanned_items, _scan(tmp_path, []).unread_items) == (1, 0), "a link is left out"
    monkeypatch.setattr(os, "lstat", refuse)
    assert (_scan(tmp_path, []).scanned_items, _scan(tmp_path, []).unread_items) == (0, 1)


_KEPT = [
    "curl -H 'Authorization: Bearer q7Zk2Vx9Lm4Rt8Wb1Ny6Pd3H' https://example.test/a",
    "tool --password=hunter2-canary --verbose",
    "export API_TOKEN=Zx81kQpLm29VbnTyRe44WqAs77",
    "the token count /srv/app/one went up, and the secret is that nothing is secret",
    "pytest tests/unit/test_a.py::test_reads_the_log_9f8e7d6c5b4a /tmp/agent/872592da-67d0-4b93-9ac2-f1eb4ab73420/out",
]


@pytest.mark.parametrize("words", _KEPT)
@pytest.mark.parametrize("plain", [False, True])
def test_what_the_filter_hid_or_kept_is_not_suspected_later(words: str, plain: bool) -> None:
    """On a real store 58 of 7,131 files were suspected, nearly all for the mark that the filter itself had left."""
    for policy in (FilterPolicy(), FilterPolicy(allow_code_tokens=True)):
        kept = PrivacyFilter().apply({"command": words}, policy).value
        assert isinstance(kept, dict)
        stored = str(kept["command"]).encode() if plain else canonical_json(kept)
        assert KernelPrivacyScanner().scan_stored_bytes(stored) == ()


@pytest.mark.parametrize("words", _KEPT[:3])
def test_a_secret_beside_a_hidden_one_is_still_found(words: str) -> None:
    beside = f"Authorization: [redacted]\n--password=[redacted] {words}"
    for stored in (beside.encode(), canonical_json({"command": beside})):
        assert KernelPrivacyScanner().scan_stored_bytes(stored)


def test_a_value_that_sits_in_another_piece_than_its_name_is_found() -> None:
    """Plain text is read in pieces of 32 KiB."""
    head = ("plain words " * 4000)[: 32 * 1024 - len(" --password ")]
    assert KernelPrivacyScanner().scan_stored_bytes(f"{head} --password hunter2-canary".encode())


def test_an_event_id_that_brain_made_is_not_suspected() -> None:
    scanner = KernelPrivacyScanner()
    ids = [f"ev-{new_id()}" for _ in range(2000)]
    assert [one for one in ids if scanner.scan_stored_bytes(canonical_json({"source_event_id": one}))] == []
    # only the whole value: what is joined to it is still looked at
    joined = [canonical_json({"n": f"{one}+q7Zk2Vx9Lm4Rt8Wb1Ny6"}) for one in ids]
    assert all(scanner.scan_stored_bytes(one) for one in joined)
    assert scanner.scan_stored_bytes(canonical_json({"n": "ev-q7Zk2Vx9Lm4Rt8Wb1Ny6Pd3Hs5Jf0Gc"}))
