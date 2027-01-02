"""``brain doctor`` counts the skills and names the ones that wait for the owner or cannot be read back (F9).

Requirement source: docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (section 13).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from superbrain.application._privacy_canary import KernelPrivacyScanner
from superbrain.application.doctor import inspect_doctor_snapshot
from superbrain.ports.doctor import DoctorScanLimits
from superbrain.ports.policy import IntentKind
from superbrain.storage import _doctor_storage_probes
from superbrain.storage._doctor_reader import StorageDoctorReader
from superbrain.storage.cas import blob_path
from tests.integration.test_public_bundle import PublishDesk
from tests.integration.test_skill_catalog import REMOVE
from tests.integration.test_skill_sharing import SCRIPT, _desk, _patch

_OK = ("PASS", "ok")


def _doctor(desk: PublishDesk, limits: DoctorScanLimits | None = None) -> tuple[str, str, str, str | None]:
    snapshot = StorageDoctorReader(desk.os).read_snapshot(desk.data, limits=limits)
    [check] = [item for item in inspect_doctor_snapshot(snapshot).checks if item.name == "skill.status"]
    return check.status, check.reason, check.detail, check.remediation


def _damage(desk: PublishDesk, skill_id: str, how: str) -> None:
    [(text,)] = desk.rows("SELECT l1_ref FROM skill_revisions WHERE skill_id = ?", skill_id)
    path = blob_path(desk.rt.store.root.cas_dir, str(text))
    path.chmod(0o600)
    path.unlink()
    if how == "changed":
        path.write_bytes(b"{}")
        path.chmod(0o600)


def test_a_store_without_skills_is_fine(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        assert _doctor(desk) == (*_OK, "0 active, 0 pending_approval, 0 dormant", None)


def test_a_skill_that_waits_for_the_owner_is_a_warning_until_it_is_decided(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        first = desk.draft(desk.task("one"), promote=False)
        assert _doctor(desk)[:2] == _OK and "1 active, 0 pending" in _doctor(desk)[2]
        waiting = _patch(desk, first, "two", resources=[SCRIPT])
        status, reason, detail, remediation = _doctor(desk)
        assert (status, reason) == ("WARN", "skills_waiting") and "1 active, 1 pending_approval" in detail
        assert remediation is not None and "brain skill list" in remediation
        desk.sign(REMOVE, {"skill_id": waiting})
        assert _doctor(desk)[:2] == _OK


def test_a_waiting_version_that_was_replaced_is_not_waiting(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        first = desk.draft(desk.task("one"), promote=False)
        _patch(desk, first, "two", resources=[SCRIPT])
        _patch(desk, first, "three", resources=[{**SCRIPT, "content": "#!/bin/sh\necho ho\n"}])
        assert "1 pending_approval" in _doctor(desk)[2]


@pytest.mark.parametrize("how", ["missing", "changed"])
def test_the_damaged_skills_are_named(trusted_tmp: Path, how: str) -> None:
    with _desk(trusted_tmp) as desk:
        good = desk.draft(desk.task("one"), promote=False)
        bad = desk.draft(desk.task("two"), promote=False, title="Write a parser", procedure="Write the tests first.")
        _damage(desk, bad, how)
        status, reason, detail, remediation = _doctor(desk)
        assert (status, reason) == ("FAIL", "skills_damaged")
        assert bad in detail and good not in detail and "1 damaged" in detail
        assert remediation is not None and "brain restore" in remediation
        desk.sign(REMOVE, {"skill_id": bad})
        assert _doctor(desk)[:2] == _OK, "a withdrawn skill is never handed out, so its text does not matter"


def test_erased_text_is_not_damage(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        skill_id = desk.draft(desk.task("one"), promote=False)
        _damage(desk, skill_id, "missing")
        [(holder,)] = desk.rows("SELECT l1_holder_id FROM skill_revisions")
        desk.rt.policy.record_intent(IntentKind.TOMBSTONE, {"holder_kind": "event", "holder_id": holder})
        assert _doctor(desk)[:2] == _OK and "0 active" in _doctor(desk)[2]


def test_what_was_not_read_is_counted(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.draft(desk.task("one"), promote=False)
        desk.draft(desk.task("two"), promote=False, title="Write a parser", procedure="Write the tests first.")
        status, reason, detail, _ = _doctor(desk, DoctorScanLimits(max_cas_sample_bytes=1))
        assert (status, reason) == ("PASS", "sampled") and "1 file(s) not checked for damage" in detail


def test_a_skill_that_cannot_be_read_is_not_called_fine_and_is_no_fault_of_the_database(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_path: Path) -> str:
        raise PermissionError(13, "denied")

    with _desk(trusted_tmp) as desk:
        skill_id = desk.draft(desk.task("one"), promote=False)
        monkeypatch.setattr(_doctor_storage_probes, "file_digest", refuse)
        status, reason, detail, remediation = _doctor(desk)
        assert (status, reason) == ("WARN", "skills_not_readable") and skill_id in detail and remediation is not None
        snapshot = StorageDoctorReader(desk.os).read_snapshot(desk.data)
        report = {one.name: (one.status, one.reason) for one in inspect_doctor_snapshot(snapshot).checks}
        assert snapshot.integrity_errors == ()
        assert report["storage.sqlite_integrity"] == ("PASS", "ok")
        assert report["storage.cas_sample"] == ("WARN", "files_not_readable")


@pytest.mark.parametrize("what", ["file", "folder", "cas"])
def test_what_cannot_be_looked_at_is_neither_a_fault_nor_clean(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, what: str
) -> None:
    with _desk(trusted_tmp) as desk:
        desk.draft(desk.task("one"), promote=False)
        cas = desk.rt.store.root.cas_dir
        [found, *_] = sorted(cas.glob("*/*"))
        closed = {"file": found, "folder": found.parent, "cas": cas}[what]
        real = os.lstat

        def refuse(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
            if Path(path) == closed:
                raise PermissionError(13, "denied")
            return real(path, *args, **kwargs)

        monkeypatch.setattr(os, "lstat", refuse)
        snapshot = StorageDoctorReader(desk.os).read_snapshot(desk.data, privacy_scanner=KernelPrivacyScanner())
        report = {one.name: one for one in inspect_doctor_snapshot(snapshot).checks}
        assert snapshot.integrity_errors == () and snapshot.permission_problems == ()
        assert (report["storage.sqlite_integrity"].status, report["permissions.tree"].status) == ("PASS", "FAIL")
        assert report["permissions.tree"].reason == "could_not_check", "it may have missed a file that is open to all"
        for name in ("storage.cas_sample", "privacy.rescan", "storage.orphan_blobs"):
            assert (report[name].status, report[name].reason) == ("WARN", "files_not_readable"), name
            assert "link" not in report[name].detail
        if what == "cas":
            assert (report["skill.status"].status, report["skill.status"].reason) == ("WARN", "skills_not_readable")


def test_a_list_that_cannot_be_read_is_not_called_fine(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.draft(desk.task("one"), promote=False)
        with desk.rt.store.transaction() as tx:
            tx.db.execute("UPDATE skill_revisions SET resources_json = '{'")
        assert _doctor(desk)[:2] == ("WARN", "schema_unreadable")
