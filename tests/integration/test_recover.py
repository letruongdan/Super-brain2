"""F108: after a restore that lost the policy store, the owner sees everything and unlocks it with one signature.

Requirement sources: docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (5.7, 8.3, 8.7) and
docs/superpowers/specs/2026-12-26-sp6-step6-public-bundle-design.md (part A).
"""

from __future__ import annotations

import contextlib
import json
import sys
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.application import recovery
from superbrain.application.approvals import OperatorService
from superbrain.cli.main import _parse_cli_args
from superbrain.composition import recover_entry
from superbrain.composition._doctor_bootstrap import with_recovery_status
from superbrain.composition._lesson_wiring import build_recovery, build_skill_catalog
from superbrain.composition.skill_entry import SubjectBackend
from superbrain.core._kernel_approval import ApprovalAction, RecoveryScope
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.policy import IntentKind
from superbrain.ports.recovery import KnownLesson, KnownSkill, LessonDisposition, LessonFate
from superbrain.storage.backup import create_policy_backup, create_store_backup
from superbrain.storage.cas import blob_path
from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.restore import restore_policy
from superbrain.storage.sqlite import db_files
from tests.integration.test_connect_harness import _keypair, _run
from tests.integration.test_lesson_approvals import _Keygen
from tests.integration.test_skill_catalog import LIST as SKILLS
from tests.integration.test_skill_catalog import REMOVE, Desk, refused, skill
from tests.storage.conftest import maintenance_lease
from tests.support.inc2_cli import InstalledServeProcess
from tests.support.kernel_auth import seed_principal_and_credential

LIST, UNLOCK, STATUS = "/v2/operator/recover/list", "/v2/operator/recover", "/v2/operator/recover/status"
GOOD: dict[str, JsonValue] = {"title": "Encode before hashing", "content": "Encode strictly.", "conditions": []}
BAD: dict[str, JsonValue] = {"title": "Skip the encoder", "content": "Hash the raw text.", "conditions": []}


class LockedDesk(Desk):
    def _bind(self) -> None:
        super()._bind()
        self.operator = OperatorService(
            self.rt.policy, ssh_verifier=_Keygen, skill_catalog=build_skill_catalog(rt=self.rt, clock=self.clock),
            recovery=build_recovery(self.rt),
        )

    def policy_backup(self) -> Path:
        return create_policy_backup(self.rt.policy, self.os, self.clock.now())

    def disaster(self, backup: Path) -> None:
        self.lose_policy("corrupt")
        self.restore_policy(backup, disaster=True)

    def rows_by_name(self, **body: JsonValue) -> dict[str, dict[str, Any]]:
        return {row["name"]: row for row in self.ask(LIST, body)["rows"]}

    def groups(self, **body: JsonValue) -> dict[str, str]:
        return {name: row["group"] for name, row in self.rows_by_name(**body).items()}

    def offered(self) -> set[str]:
        """The lessons that a search in their own repository finds."""
        env = self.call(
            "search_knowledge", {"workspace_id": self.scope.repo_id, "query": "encode hashing encoder raw text"}
        )
        assert env["ok"] is True, env
        found = {item["artifact_id"] for item in env["data"]["items"] if item["kind"] == "lesson"}
        return {str(self.read(lesson_id).title) for lesson_id in found}


@contextlib.contextmanager
def _desk(base: Path) -> Iterator[LockedDesk]:
    desk = LockedDesk(base)
    try:
        yield desk
    finally:
        if not desk.rt.store.closed:
            desk.rt.close()


def test_what_the_owner_confirms_is_used_again_and_what_the_owner_drops_is_not(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        assert desk.ask(LIST, {}) == {"locked": False}
        assert desk.ask(STATUS, {}) == {"locked": False}
        with refused(ErrorCode.REVISION_CONFLICT):  # nothing to unlock, so nothing to sign
            desk.ask(UNLOCK, {})
        desk.add(skill(), skill("draft-notes"))
        task = desk.task("one")
        good, bad = desk.lesson_id(task, "good", lesson=GOOD), desk.lesson_id(task, "bad", lesson=BAD)
        assert desk.offered() == {GOOD["title"], BAD["title"]}
        gone = desk.skill_id("draft-notes")

        desk.disaster(desk.policy_backup())
        assert desk.ask(STATUS, {}) == {"locked": True}
        search = desk.call("search_knowledge", {"workspace_id": desk.scope.repo_id, "query": "encode hashing"})
        assert search["ok"] is False
        assert set(desk.groups().values()) == {"active_again"}
        body: dict[str, JsonValue] = {"drop": [bad, gone]}
        assert desk.groups(**body) == {
            "tidy-branch": "active_again", "draft-notes": "dropped",
            GOOD["title"]: "active_again", BAD["title"]: "dropped",
        }
        done = desk.sign(UNLOCK, body)
        assert done == {
            "locked": False, "counts": {"active_again": 2, "could_later": 0, "still_blocked": 0, "dropped": 2},
        }
        for _ in range(2):  # and after a restart
            assert desk.offered() == {GOOD["title"]}
            assert {item["name"]: item["state"] for item in desk.ask(SKILLS, {})["skills"]} == {
                "tidy-branch": "active", "draft-notes": "removed",
            }
            desk.restart()
        # the same words under a new lesson stay out of use
        desk.submit(desk.task("two"), "again", lesson={**BAD, "conditions": ["windows"]})
        assert desk.offered() == {GOOD["title"]}
        assert desk.read(good).state.value == "candidate"


def test_a_removal_the_backup_does_not_know_is_shown_and_never_confirmed_in_silence(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        early = desk.policy_backup()
        desk.sign(REMOVE, {"skill_id": desk.skill_id()})
        desk.disaster(early)
        # the brain has forgotten the removal, so the owner has to see the skill among those that come back
        assert desk.groups() == {"tidy-branch": "active_again"}
        desk.sign(UNLOCK, {"drop": [desk.rows_by_name()["tidy-branch"]["id"]]})
        assert desk.found() == []


def test_blocks_the_brain_still_knows_stay_and_are_not_called_confirmed(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill(), skill("draft-notes"), skill("write-tests"))
        task = desk.task("one")
        desk.lesson_id(task, "good", lesson=GOOD)
        bad = desk.lesson_id(task, "bad", lesson=BAD)
        desk.sign(REMOVE, {"skill_id": desk.skill_id("draft-notes")})
        listed = {item["name"]: item for item in desk.ask(SKILLS, {})["skills"]}
        for digest in (listed["write-tests"]["text_digest"], desk.read(bad).body_digest):
            desk.rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": digest})
        desk.disaster(desk.policy_backup())
        rows = desk.ask(LIST, {})["rows"]
        assert sorted(row["group"] for row in rows) == ["active_again"] * 2 + ["still_blocked"] * 3
        desk.sign(UNLOCK, {})
        assert desk.offered() == {GOOD["title"]}
        states = {item["name"]: item["state"] for item in desk.ask(SKILLS, {})["skills"]}
        assert states == {"tidy-branch": "active", "draft-notes": "removed", "write-tests": "quarantined"}


def test_a_quarantine_covers_every_skill_that_holds_the_file(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill(), skill("draft-notes"), skill("write-tests", license_text=skill()["license_text"] + "x"))  # type: ignore[operator]
        lesson = desk.lesson_id(desk.task("one"), "good", lesson=GOOD)
        body_digest = desk.read(lesson).body_digest
        desk.disaster(desk.policy_backup())
        files = {item["name"]: item["digest"] for item in desk.rows_by_name()["tidy-branch"]["files"]}
        body: dict[str, JsonValue] = {"quarantine": [files["LICENSE.txt"], body_digest]}
        assert desk.groups(**body) == {
            "tidy-branch": "still_blocked", "draft-notes": "still_blocked", "write-tests": "active_again",
            GOOD["title"]: "still_blocked",
        }
        desk.sign(UNLOCK, body)
        assert {item["name"]: item["state"] for item in desk.ask(SKILLS, {})["skills"]} == {
            "tidy-branch": "quarantined", "draft-notes": "quarantined", "write-tests": "active",
        }
        assert desk.offered() == set()


@pytest.mark.parametrize("change", ["new_lesson", "other_drop", "other_quarantine"])
def test_a_signature_is_only_good_for_the_list_it_was_made_for(trusted_tmp: Path, change: str) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        task = desk.task("one")
        lesson = desk.lesson_id(task, "good", lesson=GOOD)
        desk.disaster(desk.policy_backup())
        body: dict[str, JsonValue] = {}
        approval = desk.approval(desk.ask(UNLOCK, body))
        if change == "new_lesson":
            desk.lesson_id(task, "late", lesson=BAD)
        elif change == "other_drop":
            body = {"drop": [lesson]}
        else:
            body = {"quarantine": [desk.read(lesson).body_digest]}
        with refused(ErrorCode.REVISION_CONFLICT):
            desk.ask(UNLOCK, {**body, "approval": approval})
        assert desk.ask(STATUS, {}) == {"locked": True}
        desk.sign(UNLOCK, body)
        assert desk.ask(STATUS, {}) == {"locked": False}


def test_the_policy_store_refuses_an_answer_without_the_lessons(trusted_tmp: Path) -> None:
    """The gate itself, whatever its caller forgot."""
    with _desk(trusted_tmp) as desk:
        desk.lesson_id(desk.task("one"), "good", lesson=GOOD)
        desk.disaster(desk.policy_backup())
        service = desk.operator._recovery
        assert service is not None
        whole = service._reader
        service._reader = MagicMock(wraps=whole, lessons=lambda: ())
        with refused(ErrorCode.REVISION_CONFLICT):
            desk.sign(UNLOCK, {})
        assert desk.ask(STATUS, {}) == {"locked": True}
        service._reader = whole
        desk.sign(UNLOCK, {})
        assert desk.ask(STATUS, {}) == {"locked": False}


def _reads(
    desk: LockedDesk, *, skill: Callable[[KnownSkill], KnownSkill] = lambda item: item,
    lesson: Callable[[KnownLesson], KnownLesson] = lambda item: item,
) -> None:
    """From now on the main store seems to hold these records instead."""
    service = desk.operator._recovery
    assert service is not None
    whole = service._reader
    service._reader = MagicMock(
        wraps=whole, skills=lambda: tuple(map(skill, whole.skills())),
        lessons=lambda: tuple(map(lesson, whole.lessons())),
    )


@pytest.mark.parametrize("blocked", ["revoked", "quarantined"])
def test_the_policy_store_refuses_to_confirm_a_lesson_that_it_blocks(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, blocked: str
) -> None:
    """The gate itself, whatever its caller worked out."""
    with _desk(trusted_tmp) as desk:
        lesson = desk.lesson_id(desk.task("one"), "good", lesson=GOOD)
        digest, backup = desk.read(lesson).body_digest, desk.policy_backup()
        desk.disaster(backup)
        if blocked == "quarantined":
            desk.rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": digest})
        else:
            desk.sign(UNLOCK, {"drop": [lesson]})
            desk.disaster(desk.policy_backup())
        service = desk.operator._recovery
        assert service is not None
        with monkeypatch.context() as patch:
            patch.setattr(service, "_answer", lambda item, *_: LessonDisposition(item, LessonFate.CONFIRMED))
            with refused(ErrorCode.REVISION_CONFLICT):
                desk.sign(UNLOCK, {})
        assert desk.ask(STATUS, {}) == {"locked": True}
        desk.sign(UNLOCK, {})
        assert desk.offered() == set()


def test_what_only_one_of_the_two_stores_knows_as_blocked_stays_blocked(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        lesson = desk.lesson_id(desk.task("one"), "good", lesson=GOOD)
        desk.disaster(desk.policy_backup())
        desk.rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": desk.read(lesson).body_digest})
        _reads(
            desk, skill=lambda item: replace(item, status="revoked"), lesson=lambda item: replace(item, erased=False)
        )
        assert [row["group"] for row in desk.ask(LIST, {})["rows"]] == ["still_blocked"] * 2
        desk.sign(UNLOCK, {})
        assert desk.found() == []
        assert desk.offered() == set()


def test_a_signature_covers_the_names_and_states_that_were_shown(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        desk.disaster(desk.policy_backup())
        approval = desk.approval(desk.ask(UNLOCK, {}))
        _reads(desk, skill=lambda item: replace(item, status="dormant"))
        with refused(ErrorCode.REVISION_CONFLICT):
            desk.ask(UNLOCK, {"approval": approval})
        assert desk.ask(STATUS, {}) == {"locked": True}


def test_a_later_disaster_or_restore_of_the_main_store_locks_again(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        backup, main = desk.policy_backup(), create_store_backup(desk.rt.store, desk.os, desk.clock.now())
        desk.disaster(backup)
        desk.sign(UNLOCK, {})
        desk.restore(main)
        assert desk.ask(STATUS, {}) == {"locked": True}
        desk.sign(UNLOCK, {})
        desk.disaster(backup)
        assert desk.ask(STATUS, {}) == {"locked": True}
        desk.sign(UNLOCK, {})
        assert desk.ask(STATUS, {}) == {"locked": False}
        assert [item["state"] for item in desk.ask(SKILLS, {})["skills"]] == ["active"]


def test_a_lesson_whose_text_is_lost_is_listed_and_can_be_dropped(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        lesson = desk.lesson_id(desk.task("one"), "good", lesson=GOOD)
        key = desk.read(lesson).text_key
        blob_path(desk.rt.store.root.cas_dir, desk.read(lesson).body_digest).unlink()
        desk.disaster(desk.policy_backup())
        [row] = desk.ask(LIST, {})["rows"]
        assert (row["id"], row["name"], row["group"]) == (lesson, None, "could_later")
        desk.sign(UNLOCK, {"drop": [lesson]})
        assert (lesson, key) in desk.rt.policy.lesson_revocation_keys()


def test_only_the_owner_of_the_store_sees_the_list_and_bad_requests_change_nothing(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        other = seed_principal_and_credential(
            desk.rt.policy, owner_id="eve", harness_id=desk.cli.principal.harness_id, machine_id="m1"
        )
        desk.disaster(desk.policy_backup())
        for path in (LIST, UNLOCK, STATUS):
            with refused(ErrorCode.NOT_FOUND):
                desk.operator.handle(path, other.principal, {}, token=other.token)
        bodies: tuple[tuple[str, dict[str, JsonValue], ErrorCode], ...] = (
            (LIST, {"drop": ["0" * 32]}, ErrorCode.NOT_FOUND),
            (UNLOCK, {"quarantine": ["sha256:" + "0" * 64]}, ErrorCode.NOT_FOUND),
            (LIST, {"start": -1}, ErrorCode.INVALID_INPUT), (LIST, {"start": True}, ErrorCode.INVALID_INPUT),
            (UNLOCK, {"start": 0}, ErrorCode.INVALID_INPUT), (UNLOCK, {"drop": "x"}, ErrorCode.INVALID_INPUT),
            (UNLOCK, {"drop": [""]}, ErrorCode.INVALID_INPUT), (STATUS, {"x": 1}, ErrorCode.INVALID_INPUT),
        )
        for path, body, code in bodies:
            with refused(code):
                desk.ask(path, body)
        assert desk.ask(STATUS, {}) == {"locked": True}


def test_a_long_list_comes_in_pages_of_one_list(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(*(skill(f"skill-{number}") for number in range(5)))
        desk.disaster(desk.policy_backup())
        whole = desk.ask(LIST, {})
        assert whole["next"] is None
        monkeypatch.setattr(recovery, "MAX_PAGE_BYTES", 1_200)

        class _Client:
            def call(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
                return {"ok": True, "data": desk.ask(path, body)}

        assert desk.ask(LIST, {})["next"] is not None
        rows, digest = recover_entry._read_list(_Client(), {})  # type: ignore[arg-type]
        assert (rows, digest) == (whole["rows"], whole["list_digest"])


def test_the_command_signs_only_the_list_it_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = iter([
        {"locked": True, "rows": [{}], "next": 1, "list_digest": "sha256:a"},
        {"locked": True, "rows": [{}], "next": None, "list_digest": "sha256:b"},
    ])
    client = MagicMock(call=lambda *_: {"ok": True, "data": next(pages)})
    with pytest.raises(BrainError) as caught:
        recover_entry._read_list(client, {})
    assert caught.value.code is ErrorCode.REVISION_CONFLICT

    backend = recover_entry._ShownListBackend(client, UNLOCK, {})
    backend.shown = "sha256:a"
    answer = MagicMock()
    for digest, accepted in (("sha256:a", True), ("sha256:b", False), (None, False)):
        monkeypatch.setattr(
            SubjectBackend, "request_challenge", lambda *_, d=digest, **__: (answer, {"list_digest": d})
        )
        call = {"proposal_id": "", "action": ApprovalAction.POLICY_CHANGE, "recovery_scope": RecoveryScope.NONE}
        if accepted:
            assert backend.request_challenge(**call) == (answer, {"list_digest": digest})  # type: ignore[arg-type]
        else:
            with pytest.raises(BrainError) as caught:
                backend.request_challenge(**call)  # type: ignore[arg-type]
            assert caught.value.code is ErrorCode.REVISION_CONFLICT


def test_doctor_names_the_lock_and_the_command() -> None:
    report: dict[str, JsonValue] = {"overall_status": "warn", "checks": [], "remediations": []}
    found = with_recovery_status(report, {"ok": True, "data": {"locked": True}})
    assert found["overall_status"] == "fail"
    assert "brain recover" in json.dumps(found["remediations"])
    answers: tuple[dict[str, JsonValue], ...] = ({"ok": True, "data": {"locked": False}}, {"ok": False})
    for quiet in answers:
        assert with_recovery_status(report, quiet) == report
    assert with_recovery_status({"job_id": "x"}, {"ok": True, "data": {"locked": True}}) == {"job_id": "x"}


def test_the_command_line(trusted_tmp: Path) -> None:
    profile, key = str(trusted_tmp / "operator.json"), str(trusted_tmp / "key")
    assert _parse_cli_args(["recover", "--profile", profile]) is not None
    parsed = recover_entry.parse_args(
        ["recover", "--profile", profile, "--drop", "a", "--ssh-key", key, "--drop", "b", "--quarantine", "sha256:c"]
    )
    assert parsed == recover_entry.ParsedRecoverCli(Path(profile), ("a", "b"), ("sha256:c",), Path(key))
    for wrong in (
        ["recover"], ["recover", "--profile"], ["recover", "--profile", "relative"], ["recover", "x"],
        ["recover", "--profile", profile, "--profile", profile], ["recover", "--profile", profile, "--drop"],
        ["recover", "--profile", profile, "--drop", "--ssh-key"],
    ):
        assert recover_entry.parse_args(wrong) is None


def test_the_installed_command_works_with_the_real_daemon(trusted_tmp: Path) -> None:
    os_ = os_adapters()
    folders = {name: trusted_tmp / name for name in ("cfg", "app", "keys")}
    for path in folders.values():
        path.mkdir()
        os_.permissions.secure_directory(path)
    key, public_key = _keypair(folders["keys"])
    init_file, data = folders["cfg"] / "init.json", trusted_tmp / "data"
    init_file.write_bytes(canonical_json({
        "version": 1, "data_root": str(data), "config_dir": str(folders["cfg"]), "owner_id": "dan",
        "machine_id": "m1", "signer": {"channel": "ssh_key", "public_key": public_key},
    }))
    os_.permissions.secure_file(init_file)

    def brain(module: str, *args: str, code: int = 0) -> str:
        done = _run(module, *args)
        assert done.returncode == code, (args, done.stdout[-2000:], done.stderr)
        return done.stdout

    @contextlib.contextmanager
    def serve() -> Iterator[None]:
        argv = [sys.executable, "-I", "-m", "superbrain.composition.owner_entry", "serve", "--config",
                str(folders["cfg"] / "daemon.json")]
        with InstalledServeProcess(argv, data_root=data, cwd=trusted_tmp) as process:
            process.wait_ready(30.0)
            yield

    brain("init_entry", "init", "--config", str(init_file))
    operator = json.loads(brain(
        "connect_entry", "init", "--connect", "codex", "--config", str(init_file), "--checkout", str(folders["app"]),
        "--name", "app",
    ))["data"]["operator_profile"]
    owner, sign = ("--profile", operator), ("--ssh-key", str(key))
    (trusted_tmp / "LICENSE").write_text(str(skill()["license_text"]), encoding="utf-8")
    entry = {name: skill()[name] for name in ("summary", "source", "version", "license", "changes")}
    names = ("tidy-branch", "draft-notes")
    skills = []
    for name in names:
        folder = trusted_tmp / name
        folder.mkdir()
        (folder / "SKILL.md").write_text(f"# {name}\n\nĐọc kỹ rồi mới ghép.\n", encoding="utf-8")
        skills.append({**entry, "name": name, "file": f"{name}/SKILL.md", "license_file": "LICENSE"})
    path = trusted_tmp / "list.json"
    path.write_text(json.dumps({"skills": skills}), encoding="utf-8")
    with serve():
        brain("skill_entry", "skill", "import", str(path), *owner, *sign)
        assert "Nothing is locked" in brain("recover_entry", "recover", *owner)
        ids = {item["name"]: item["skill_id"] for item in json.loads(brain(
            "skill_entry", "skill", "list", *owner))["skills"]}

    with maintenance_lease(data, os_) as (root, lease):
        policy = PolicyStore.open(root, lease, os_, migrations=KERNEL_POLICY_MIGRATIONS)
        store_id, backup = policy.store_id, create_policy_backup(policy, os_, os_.clock.now())
        policy.close()
        for file in db_files(root.policy_db):
            file.unlink(missing_ok=True)
        restore_policy(
            root, lease, os_, backup, store_id=store_id, now=os_.clock.now(), migrations=KERNEL_POLICY_MIGRATIONS
        )

    with serve():
        shown = brain("recover_entry", "recover", *owner)
        assert "WILL BE USED AGAIN" in shown and all(name in shown for name in names)
        assert "skills_and_lessons_locked" in _run("doctor_entry", "doctor", *owner).stdout
        drop = ("--drop", ids["draft-notes"])
        brain("recover_entry", "recover", *owner, "--drop", "unknown", code=1)
        done = brain("recover_entry", "recover", *owner, *drop, *sign)
        assert "WILL BE DROPPED" in done and '"locked": false' in done
        assert "Nothing is locked" in brain("recover_entry", "recover", *owner)
        assert {item["name"]: item["state"] for item in json.loads(brain(
            "skill_entry", "skill", "list", *owner))["skills"]} == {"tidy-branch": "active", "draft-notes": "removed"}
