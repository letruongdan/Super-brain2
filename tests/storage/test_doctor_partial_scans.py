"""A scan of ``brain doctor`` that reads a part says so, reads another part next time, and never skips the logs.

Requirement sources: F83, F96, F117 and F227 in docs/deferred-work.md; the owner chose the design on 2027-01-02.
"""

from __future__ import annotations

import builtins
import os
from pathlib import Path
from typing import Any

import pytest

from superbrain.application._privacy_canary import _OVERLAP, KernelPrivacyScanner, _pieces
from superbrain.application._privacy_rules import MAX_TEXT_BYTES
from superbrain.application.privacy import PrivacyFilter
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.ids import new_id
from superbrain.core.kernel import FilterPolicy
from superbrain.ports.doctor import DoctorScanLimits, PrivacyRescanSummary
from superbrain.storage._doctor_probes import run_privacy_rescan
from superbrain.storage._doctor_rotation import collect_cas_digests
from superbrain.storage._doctor_storage_probes import _sample_cas_blobs
from superbrain.storage.layout import DataRoot
from tests.integration.test_doctor_fix import _make_dir_link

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
    (elsewhere := tmp_path / "elsewhere").mkdir()
    _make_dir_link(root.logs_dir / "link.log", elsewhere)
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


_TORN = [
    "--password hunter2-canary", "Bearer q7Zk2Vx9Lm4Rt8Wb1Ny6Pd3H", "ghp_CanaryHookToken9876543210abcdef",
    "password=hunter2-canary", "AKIAIOSFODNN7CANARY9", "x-api-key: q7Zk2Vx9Lm4Rt8Wb", "q7Zk2Vx9Lm4Rt8Wb1Ny6Pd3Hs5Jf0Gc",
    "-----BEGIN RSA PRIVATE KEY-----",
]


@pytest.mark.parametrize("words", _TORN)
@pytest.mark.parametrize("plain", ["plain words ", "ký tự "])
def test_a_secret_is_found_wherever_a_long_text_is_cut(words: str, plain: str) -> None:
    """Plain text is read in pieces, so every cut must leave the secret whole in one of them."""
    scanner = KernelPrivacyScanner()
    long = plain * (150_000 // len(plain))
    assert scanner.scan_stored_bytes(long.encode()) == ()
    first = len(next(_pieces(long)))
    assert first < len(long) // 2
    for at in (first, first - _OVERLAP // 2, first - _OVERLAP, 2 * first - _OVERLAP // 2, 2 * first - _OVERLAP):
        for split in range(0, len(words) + 1, 5):
            torn = f"{long[: at - split - 1]} {words} {long[at:]}"
            assert scanner.scan_stored_bytes(torn.encode()), (at, split)


_LONG_RUNS = [
    "https://user:" + "a" * 6000 + "@example.com", "eyJaaaa." + "a" * 6000 + ".abcd",
    "key " + "plain words " * 1400 + "ThunderBlue_SpringMountain29!",
]


@pytest.mark.parametrize("words", _LONG_RUNS, ids=["url", "token", "far"])
def test_what_the_filter_hides_in_a_whole_text_is_found_in_it(words: str) -> None:
    text = "plain words " * 1000 + words
    assert PrivacyFilter().apply(text, FilterPolicy(allow_code_tokens=True)).value != text
    assert KernelPrivacyScanner().scan_stored_bytes(text.encode())


def test_a_secret_up_to_the_length_of_the_overlap_is_found_in_an_unbroken_run() -> None:
    for before in range(61_000, 66_000, 250):
        text = "a" * before + ",https://user:" + "a" * 3000 + "@example.com," + "a" * 5000
        assert KernelPrivacyScanner().scan_stored_bytes(text.encode()), before


def test_what_the_filter_keeps_in_a_whole_text_is_not_suspected_in_a_part_of_it() -> None:
    text = "a" * 14_336 + "q7Zk2Vx9Lm4Rt8Wb1Ny6Pd3Hs5Jf0Gc" + " " * 2100
    assert PrivacyFilter().apply(text, FilterPolicy(allow_code_tokens=True)).value == text
    assert KernelPrivacyScanner().scan_stored_bytes(text.encode()) == ()


def test_the_pieces_hold_all_of_the_text_and_fit_the_filter() -> None:
    numbers = [str(number) for number in range(20_000)]
    signs = "".join(chr(0x10000 + number) for number in range(40_000))
    runs = f"{','.join(numbers)} {','.join(numbers[::-1])}"
    for text in ("", "one", ",".join(numbers), " ".join(numbers), runs, signs):
        pieces, at = list(_pieces(text)), 0
        for piece in pieces:
            assert len(piece.encode()) <= MAX_TEXT_BYTES
            start = text.index(piece, max(0, at - _OVERLAP * 3 // 2), at + len(piece))
            assert start <= max(0, at - _OVERLAP), "each piece begins with what the one before it ended with"
            at = start + len(piece)
        assert at == len(text)


def test_a_long_stored_event_is_read_whole_and_as_the_filter_saw_it(tmp_path: Path) -> None:
    """Cut in the middle it is no JSON any more: its names and marks then looked like one random run."""
    lines = [{"file": f"src/a{n}.py", "line": n, "kind": "x" * (n % 7)} for n in range(1000)]
    clean = canonical_json({"rows": lines, "more": [lines[:900]]})
    assert len(clean) > MAX_TEXT_BYTES
    for data, suspected in (
        (clean, False), (canonical_json({"rows": [*lines, "password=hunter2-canary"], "more": [lines[:900]]}), True)
    ):
        (path := tmp_path / "blob").write_bytes(data)
        summary = _scan(tmp_path, [(digest_bytes(data), path, len(data))])
        assert bool(summary.findings) is suspected and not summary.truncated


def test_a_large_file_is_read_though_the_scan_starts_at_a_small_one(tmp_path: Path) -> None:
    items = _blobs(tmp_path, 8)
    data = canonical_json({"rows": ["plain words " * 5000] * 10, "last": "password=hunter2-canary"})
    (path := tmp_path / "large").write_bytes(data)
    items.append((digest_bytes(data), path, len(data)))
    assert all(_scan(tmp_path, items, max_privacy_rescan_bytes=len(data)).findings for _ in range(30))


def test_a_value_behind_a_second_use_of_its_name_is_found() -> None:
    assert KernelPrivacyScanner().scan_stored_bytes(b'{"note": "password=hunter2-canary", "note": "fine"}')


def test_the_id_of_an_mcp_server_is_not_suspected_and_what_stands_beside_it_is() -> None:
    scanner = KernelPrivacyScanner()
    tool = "mcp__872592da-67d0-4b93-9ac2-f1eb4ab73420__search_files"
    for text, suspected in (
        (tool, False), (f"{tool}({tool})", False), (f"mcp__872592da-67d0-4b93-9ac2-f1eb4ab73420__{_TORN[6]}", True),
        (f"{tool} {_TORN[6]}", True),
    ):
        assert bool(scanner.scan_stored_bytes(canonical_json({"allow": [text]}))) is suspected, text
        assert bool(scanner.scan_stored_bytes(text.encode())) is suspected, text


@pytest.mark.parametrize("closed", ["cas", "ab", "b" * 64])
def test_a_stored_file_that_cannot_be_looked_at_is_counted_and_is_no_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, closed: str
) -> None:
    cas = tmp_path / "cas"
    (cas / "ab").mkdir(parents=True)
    for name in ("a", "b"):
        (cas / "ab" / (name * 64)).write_bytes(b"")
    (elsewhere := tmp_path / "elsewhere").mkdir()
    _make_dir_link(cas / "cd", elsewhere)
    _make_dir_link(cas / "ab" / ("c" * 64), elsewhere)
    unread: list[str] = []
    assert len(collect_cas_digests(cas, unread)) == 2 and unread == [], "a link is left out"
    real = os.lstat

    def refuse(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
        if Path(path).name == closed:
            raise PermissionError(13, "denied")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", refuse)
    assert len(collect_cas_digests(cas, unread)) == (1 if closed[0] == "b" else 0)
    assert len(unread) == 1 and unread[0].startswith(closed)


def test_an_event_id_that_brain_made_is_not_suspected() -> None:
    scanner = KernelPrivacyScanner()
    ids = [f"ev-{new_id()}" for _ in range(2000)]
    assert [one for one in ids if scanner.scan_stored_bytes(canonical_json({"source_event_id": one}))] == []
    # only the whole value: what is joined to it is still looked at
    joined = [canonical_json({"n": f"{one}+q7Zk2Vx9Lm4Rt8Wb1Ny6"}) for one in ids]
    assert all(scanner.scan_stored_bytes(one) for one in joined)
    assert scanner.scan_stored_bytes(canonical_json({"n": "ev-q7Zk2Vx9Lm4Rt8Wb1Ny6Pd3Hs5Jf0Gc"}))
