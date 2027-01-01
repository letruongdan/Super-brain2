"""The owner sees the skills agents wrote, shares one with every repository by one signature, and takes it back.

Requirement sources: docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (8.2, 8.7) and F194.
"""

from __future__ import annotations

import contextlib
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.composition import skill_entry
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import Scope
from tests.integration.test_connect_harness import _brain as run
from tests.integration.test_connect_harness import _keypair, _run, _server, _tool
from tests.integration.test_public_bundle import DRAFT, NOTE, PublishDesk
from tests.integration.test_skill_catalog import LIST, REMOVE, _brain, refused, skill
from tests.support.inc2_cli import InstalledServeProcess
from tests.support.inc2_transport import register_workspace_direct

SHARE = "/v2/operator/skill/share/preview"
APPROVE, REJECT = "/v2/operator/proposal/approve", "/v2/operator/proposal/reject"
QUERY = "a parser changes"


@contextlib.contextmanager
def _desk(base: Path) -> Iterator[PublishDesk]:
    desk = PublishDesk(base)
    try:
        yield desk
    finally:
        desk.rt.close()


def _written(desk: PublishDesk) -> dict[str, tuple[str, str]]:
    rows = desk.ask(LIST, {})["written_by_agents"]
    return {row["skill_id"]: (row["state"], row["repository"]) for row in rows}


def _reasons(desk: PublishDesk, skill_id: str) -> list[str]:
    view = desk.ask(SHARE, {"skill_id": skill_id})
    assert view["can_share"] is (not view["reasons"])
    return list(view["reasons"])


def _subject(view: dict[str, Any]) -> dict[str, Any]:
    return {"proposal_id": view["proposal_id"], "promotion": view["promotion"]}


def _move_to_another_repository(desk: PublishDesk) -> None:
    other = register_workspace_direct(
        desk.rt, desk.clock, desk.codex.principal, alias="other", checkout_dir=desk.base / "other",
        remote="https://github.example/dan/other.git",
    )
    desk.rt.store.reconcile_policy()
    desk.cred, desk.scope = desk.codex, Scope(other.repo_id, other.checkout_id)


def test_the_owner_lists_reads_shares_and_removes_a_skill_of_an_agent(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    key = str(trusted_tmp / "id")
    with _desk(trusted_tmp) as desk:
        skill_id, home = desk.draft(desk.task("one"), promote=False), desk.scope.repo_id
        assert _brain(desk, monkeypatch, "list") == 0
        [row] = json.loads(capfd.readouterr().out)["written_by_agents"]
        assert (row["skill_id"], row["name"], row["repository"]) == (skill_id, "Review a parser", home)

        assert _brain(desk, monkeypatch, "share", skill_id) == 0
        shown = capfd.readouterr().out
        assert "| Read the grammar, then the tests." in shown and "Nothing was changed." in shown
        assert _written(desk) == {skill_id: ("active", home)}

        assert _brain(desk, monkeypatch, "share", skill_id, "--ssh-key", key) == 0
        shown = capfd.readouterr().out
        assert shown.index("Read the grammar") < shown.index('"signing"') < shown.index('"committed"')
        assert _written(desk) == {skill_id: ("active", "every repository")}
        assert desk.reasons(skill_id) == []  # and may now be published

        assert [item["artifact_id"] for item in desk.found(QUERY)] == [skill_id]
        _move_to_another_repository(desk)
        assert [item["artifact_id"] for item in desk.found(QUERY)] == [skill_id]

        assert _brain(desk, monkeypatch, "remove", skill_id, "--ssh-key", key) == 0
        assert desk.found(QUERY) == [] and _written(desk) == {skill_id: ("removed", "every repository")}


def test_a_skill_that_was_not_shared_stays_in_its_repository_and_can_be_removed(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        skill_id, home = desk.draft(desk.task("one"), promote=False), (desk.cred, desk.scope)
        _move_to_another_repository(desk)
        assert desk.found(QUERY) == []
        desk.cred, desk.scope = home
        assert [item["artifact_id"] for item in desk.found(QUERY)] == [skill_id]
        desk.sign(REMOVE, {"skill_id": skill_id})
        assert desk.found(QUERY) == [] and _reasons(desk, skill_id) == ["withdrawn"]


def test_a_skill_with_private_content_is_named_and_never_signed(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    with _desk(trusted_tmp) as desk:
        skill_id = desk.draft(desk.task("one"), promote=False, procedure=f"Open {desk.scope.repo_id} first.")
        [reason] = _reasons(desk, skill_id)
        assert reason.startswith("SKILL.md:")
        monkeypatch.setattr(skill_entry, "approve_with_ssh_key", lambda *args, **kwargs: pytest.fail("signed"))
        assert _brain(desk, monkeypatch, "share", skill_id, "--ssh-key", str(trusted_tmp / "id")) == 1
        assert reason in capfd.readouterr().out
        with refused(ErrorCode.INVALID_INPUT):  # the service refuses it too, whatever the preview says
            desk.sign(APPROVE, _subject(desk.ask(SHARE, {"skill_id": skill_id})))


def test_only_a_skill_of_an_agent_that_is_in_use_can_be_shared(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        skill_id = desk.draft(desk.task("one"), promote=False)
        cases: tuple[tuple[dict[str, JsonValue], ErrorCode], ...] = (
            ({"skill_id": desk.skill_id()}, ErrorCode.NOT_FOUND), ({"skill_id": "0" * 32}, ErrorCode.NOT_FOUND),
            ({"skill_id": 7}, ErrorCode.INVALID_INPUT), ({}, ErrorCode.INVALID_INPUT),
            ({"skill_id": skill_id, "approval": {}}, ErrorCode.INVALID_INPUT),
        )
        for body, code in cases:
            with refused(code):
                desk.ask(SHARE, body)
        with monkeypatch.context() as patch:
            patch.setattr(type(desk.rt.policy), "repo_policy_flags", lambda self, repo_id: ("dan", False, False))
            assert _reasons(desk, skill_id) == ["repository_is_turned_off"]
        with monkeypatch.context() as patch:
            patch.setattr(type(desk.rt.policy), "is_skill_serving_blocked_by_dr_lock", lambda self, epoch: True)
            assert _reasons(desk, skill_id) == ["blocked_until_recovery"]
        desk.sign(APPROVE, _subject(desk.ask(SHARE, {"skill_id": skill_id})))
        assert _reasons(desk, skill_id) == ["shared_already"]


def test_a_rejected_skill_says_so(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        skill_id = desk.draft(desk.task("one"), promote=False)
        desk.sign(REJECT, _subject(desk.ask(SHARE, {"skill_id": skill_id})))
        assert _reasons(desk, skill_id) == ["rejected_before"]


def test_a_skill_from_claude_code_reaches_codex_in_another_repository_by_installed_commands(trusted_tmp: Path) -> None:
    os_ = os_adapters()
    folders = {name: trusted_tmp / name for name in ("cfg", "keys", "one", "two")}
    for path in folders.values():
        path.mkdir()
        os_.permissions.secure_directory(path)
    key, public_key = _keypair(folders["keys"])
    config, data = folders["cfg"] / "init.json", trusted_tmp / "data"
    config.write_bytes(canonical_json({
        "version": 1, "data_root": str(data), "config_dir": str(folders["cfg"]), "owner_id": "dan",
        "machine_id": "m1", "signer": {"channel": "ssh_key", "public_key": public_key},
    }))
    os_.permissions.secure_file(config)
    run("init_entry", "init", "--config", str(config))
    sides = (("claude-code", folders["one"]), ("codex", folders["two"]))
    profiles = {
        harness: json.loads(run(
            "connect_entry", "init", "--connect", harness, "--config", str(config), "--checkout", str(checkout),
            "--name", checkout.name,
        ))["data"] for harness, checkout in sides
    }
    owner = ("--profile", profiles["codex"]["operator_profile"])
    with InstalledServeProcess(
        [sys.executable, "-I", "-m", "superbrain.composition.owner_entry", "serve", "--config",
         str(folders["cfg"] / "daemon.json")], data_root=data, cwd=trusted_tmp,
    ) as serve:
        serve.wait_ready(30.0)
        for harness, checkout in sides:
            proposal = json.loads(run(
                "bootstrap_entry", "bootstrap", "--harness", harness, "--checkout", str(checkout), *owner,
                "--harness-profile", profiles[harness]["harness_profile"],
            ))["proposal"]["proposal_id"]
            for command in (("review", "approve"), ("apply",)):
                run("review_cli_entry", *command, proposal, *owner, "--ssh-key", str(key))
        write, read = (_server(checkout, harness) for harness, checkout in sides)

        def offered(number: int) -> list[str]:
            reply = _tool(read, "prepare_task", {
                "mode": "work", "description": QUERY, "idempotency_key": f"share-read-00000{number}",
            }, folders["two"])
            return [item["id"] for item in reply["skills"]]

        task = _tool(write, "prepare_task", {
            "mode": "work", "description": QUERY, "idempotency_key": "share-write-0001",
        }, folders["one"])
        skill_id = _tool(write, "submit_episode", {
            "task_id": task["task_id"], "session_id": "session-one", "evidence": [NOTE], "skill_draft": DRAFT,
            "idempotency_key": "share-episode-0001",
        }, folders["one"])["skill_ref"]["skill_id"]
        [row] = json.loads(run("skill_entry", "skill", "list", *owner))["written_by_agents"]
        assert (row["skill_id"], row["state"]) == (skill_id, "active") and offered(1) == []
        share = ("skill", "share", skill_id, *owner)
        assert "Nothing was changed." in run("skill_entry", *share) and offered(2) == []
        run("skill_entry", *share, "--ssh-key", str(key))
        assert offered(3) == [skill_id]
        again = _run("skill_entry", *share, "--ssh-key", str(key))
        assert again.returncode == 1 and "shared_already" in again.stdout
        run("skill_entry", "skill", "remove", skill_id, *owner, "--ssh-key", str(key))
        assert offered(4) == []
