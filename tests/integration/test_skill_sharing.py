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
from superbrain.application import skill_catalog
from superbrain.composition import skill_entry
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import ResourceDigest, Scope, SkillRef
from superbrain.domain.skills.promotion import CanonicalPromotionItem, CanonicalPromotionManifest
from tests.integration.test_connect_harness import _brain as run
from tests.integration.test_connect_harness import _keypair, _run, _server, _tool
from tests.integration.test_public_bundle import DRAFT, NOTE, PublishDesk
from tests.integration.test_recover import GOOD
from tests.integration.test_skill_catalog import LIST, REMOVE, _brain, refused, skill
from tests.support.inc2_cli import InstalledServeProcess
from tests.support.inc2_transport import register_workspace_direct
from tests.support.sp4_promotion_helpers import _manifest_payload

SHARE = "/v2/operator/skill/share/preview"
APPROVE, REJECT = "/v2/operator/proposal/approve", "/v2/operator/proposal/reject"
QUERY = "a parser changes"
SCRIPT: dict[str, JsonValue] = {
    "name": "run.sh", "encoding": "utf-8", "content": "#!/bin/sh\necho hi\n", "executable": True,
}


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
        skill_id = desk.draft(desk.task("one"), promote=False)
        assert _brain(desk, monkeypatch, "list") == 0
        [row] = json.loads(capfd.readouterr().out)["written_by_agents"]
        assert (row["skill_id"], row["name"], row["repository"]) == (skill_id, "Review a parser", "ws")

        assert _brain(desk, monkeypatch, "share", skill_id) == 0
        shown = capfd.readouterr().out
        assert "| Read the grammar, then the tests." in shown and "Nothing was changed." in shown
        assert _written(desk) == {skill_id: ("active", "ws")}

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


def _ref(desk: PublishDesk, skill_id: str) -> dict[str, JsonValue]:
    [row] = desk.rows("SELECT revision_epoch, revision, digest FROM skill_revisions WHERE skill_id = ?", skill_id)
    return {"skill_id": skill_id, "revision_epoch": row[0], "revision": row[1], "digest": row[2]}


def _patch(desk: PublishDesk, base: str, tag: str, **change: JsonValue) -> str:
    reply = desk.submit(desk.task(tag), f"patch-{tag}", extra={
        "evidence": [NOTE], "skill_patch": {"base_ref": _ref(desk, base), **change},
    })
    assert reply["ok"] is True, reply
    return str(reply["data"]["skill_ref"]["skill_id"])


def _share(desk: PublishDesk, skill_id: str) -> None:
    desk.sign(APPROVE, _subject(desk.ask(SHARE, {"skill_id": skill_id})))


def _found(desk: PublishDesk) -> set[str]:
    return {item["artifact_id"] for item in desk.found(QUERY)}


def _offered(desk: PublishDesk) -> set[str]:
    """What the list says is in use, which has to be what an agent is given."""
    return {skill_id for skill_id, (state, _) in _written(desk).items() if state in ("active", "only_where_pinned")}


def _commit_is_refused(desk: PublishDesk, skill_id: str, reason: str, *, shared: str | None = None) -> None:
    """The preview did not invent its reason: the service refuses the same manifest."""
    with desk.rt.store.transaction() as tx:
        family, variant, text = tx.db.execute(
            "SELECT family_id, variant_key, l1_ref FROM skill_revisions WHERE skill_id = ?", (skill_id,)
        ).fetchone()
    ref = SkillRef(**_ref(desk, skill_id))  # type: ignore[arg-type]
    manifest = CanonicalPromotionManifest(
        schema_version=1, store_id=desk.store_id, owner_id="dan", source_repo_id=desk.scope.repo_id,
        target_scope="owner", items=(CanonicalPromotionItem(
            skill_ref=ref, group_id=family, variant_id=variant,
            expected_owner_head_ref=None if shared is None else SkillRef(**_ref(desk, shared)),  # type: ignore[arg-type]
            closure_resource_digests=(ResourceDigest("SKILL.md", text),),
        ),),
    )
    with pytest.raises(BrainError, match=reason):
        desk.sign(APPROVE, {
            "proposal_id": f"skill_promote.batch.{manifest.manifest_digest()}",
            "promotion": _manifest_payload(manifest),
        })


def test_the_version_in_use_is_listed_and_removed_while_a_newer_one_waits(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        first = desk.draft(desk.task("one"), promote=False)
        waiting = _patch(desk, first, "two", resources=[SCRIPT])
        assert {skill_id: state for skill_id, (state, _) in _written(desk).items()} == {
            first: "active", waiting: "pending_approval",
        }
        assert _offered(desk) == _found(desk) == {first}
        assert _reasons(desk, waiting) == ["not_in_use"] and _reasons(desk, first) == ["not_the_latest_version"]
        _commit_is_refused(desk, first, "source_head_revision_changed")
        desk.sign(REMOVE, {"skill_id": waiting})
        assert _written(desk)[waiting][0] == "removed" and _offered(desk) == _found(desk) == {first}
        desk.sign(REMOVE, {"skill_id": first})
        assert _offered(desk) == _found(desk) == set()


def test_the_owner_signs_a_removal_with_the_same_facts_as_in_the_list(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        imported = desk.skill_id()
        sections: dict[str, JsonValue] = {key: DRAFT[key] for key in DRAFT if key != "title"}
        _share(desk, _patch(desk, imported, "fork", **sections, harness_notes="None.", resources=[]))
        first = desk.draft(desk.task("one"), promote=False)
        _patch(desk, first, "two", resources=[SCRIPT])
        monkeypatch.setattr(skill_catalog, "log_failure", lambda *args: pytest.fail("a failure that is none"))
        reply = desk.ask(LIST, {})
        rows = {row["skill_id"]: row for row in (*reply["skills"], *reply["written_by_agents"])}
        assert sorted(row["state"] for row in rows.values()) == ["active", "active", "not_offered", "pending_approval"]
        for skill_id, row in rows.items():
            assert desk.ask(REMOVE, {"skill_id": skill_id})["proposal"]["remove"] == row


def test_the_owner_is_told_how_far_a_removal_reaches(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        shared, twin = desk.draft(desk.task("one")), desk.draft(desk.task("two"), promote=False)
        waiting = _patch(desk, shared, "three", resources=[SCRIPT])
        assert desk.reasons(shared) == []
        proposal = desk.ask(REMOVE, {"skill_id": waiting})["proposal"]
        assert proposal["same_content"] == [] and "no version of this skill can be published" in proposal["effect"]
        desk.sign(REMOVE, {"skill_id": waiting})
        assert _written(desk)[shared][0] == "active" and desk.reasons(shared) == ["withdrawn"]
        proposal = desk.ask(REMOVE, {"skill_id": twin})["proposal"]
        assert proposal["same_content"] == [shared] and "every skill with the same content" in proposal["effect"]
        desk.sign(REMOVE, {"skill_id": twin})
        assert {state for state, _ in _written(desk).values()} == {"removed"}


def test_a_pinned_older_version_is_listed_and_removed(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        first = desk.draft(desk.task("one"), promote=False)
        [[family]] = desk.rows("SELECT family_id FROM skill_revisions WHERE skill_id = ?", first)
        pin: dict[str, JsonValue] = {"action": "pin", "family_id": family, "target_ref": _ref(desk, first)}
        assert desk.submit(desk.task("pin"), "pin", extra={"evidence": [NOTE], "skill_pin": pin})["ok"] is True
        second = _patch(desk, first, "two", pitfalls="Skipping long input.")
        assert _written(desk) == {first: ("active", "ws"), second: ("not_offered", "ws")}
        assert _offered(desk) == _found(desk) == {first}
        _share(desk, second)  # the pin still holds here, and every other repository gets the new one
        assert _written(desk) == {first: ("active", "ws"), second: ("active", "every repository")}
        desk.sign(REMOVE, {"skill_id": first})
        assert _written(desk)[first][0] == "removed" and first not in _found(desk)


def test_a_variant_that_would_not_be_offered_is_not_shared(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        first = desk.draft(desk.task("one"))
        variant = desk.draft(
            desk.task("two"), promote=False, variant_of=_ref(desk, first), title="Fuzz a parser",
            procedure="Fuzz the grammar when a parser changes.",
        )
        assert _offered(desk) == _found(desk) == {first, variant}
        assert _reasons(desk, variant) == ["another_variant_is_shared"]


def test_the_owner_is_told_which_shared_skill_is_replaced(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    with _desk(trusted_tmp) as desk:
        first = desk.draft(desk.task("one"))
        assert _reasons(desk, first) == ["shared_already"]
        fork = _patch(desk, first, "fork", title="Review a grammar")
        assert _brain(desk, monkeypatch, "share", fork) == 0
        shown = capfd.readouterr().out
        assert "Sharing it replaces this shared skill: Review a parser" in shown and first in shown
        _share(desk, fork)
        assert _written(desk) == {fork: ("active", "every repository")} and _found(desk) == {fork}


def test_a_skill_made_from_a_removed_one_says_why_it_cannot_be_shared(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        first = desk.draft(desk.task("one"))
        fork = _patch(desk, first, "fork", pitfalls="Skipping long input.")
        desk.sign(REMOVE, {"skill_id": first})
        assert _reasons(desk, fork) == ["quarantined_or_made_from_something_withdrawn"]
        _commit_is_refused(desk, fork, "lineage_restricted", shared=first)


@pytest.mark.parametrize("sql", [
    "DELETE FROM skill_submission_outcomes",
    "UPDATE skill_submission_outcomes SET payload_json = 'x'",
    "INSERT INTO p_task_lineage_unknown SELECT task_id, '' FROM episodes",
    "ALTER TABLE p_task_lineage_sources RENAME TO lost",
    "ALTER TABLE p_task_lineage_unknown RENAME TO lost",
    "ALTER TABLE episode_evidence RENAME TO lost",
])
def test_a_skill_whose_origin_cannot_be_proven_stays_in_its_repository(trusted_tmp: Path, sql: str) -> None:
    with _desk(trusted_tmp) as desk:
        skill_id = desk.draft(desk.task("one"), promote=False)
        assert _reasons(desk, skill_id) == []
        with desk.rt.store.transaction() as txn:
            txn.db.execute(sql)
        assert _reasons(desk, skill_id) == ["quarantined_or_made_from_something_withdrawn"]
        _commit_is_refused(desk, skill_id, "lineage_restricted")
        assert _written(desk)[skill_id][1] != "every repository"


def test_what_the_task_behind_a_skill_read_counts_as_its_origin(trusted_tmp: Path) -> None:
    """Also for a change to a skill that is shared already, whose own row no longer names a repository."""
    with _desk(trusted_tmp) as desk:
        lesson = desk.lesson_id(desk.task("one"), "good", lesson=GOOD)
        first = desk.draft(desk.informed_task(), promote=False)
        assert _reasons(desk, first) == []
        _share(desk, first)
        fork = _patch(desk, first, "fork", pitfalls="Skipping long input.")
        assert _reasons(desk, fork) == []
        desk.quarantine(desk.read(lesson).body_digest)
        assert _reasons(desk, fork) == ["quarantined_or_made_from_something_withdrawn"]
        _commit_is_refused(desk, fork, "lineage_restricted", shared=first)


def test_a_skill_written_after_reading_something_now_in_quarantine_stays(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        skill_id, read = desk.draft(desk.task("one"), promote=False), "sha256:" + "7" * 64
        with desk.rt.store.transaction() as txn:
            txn.db.execute(
                "INSERT INTO p_task_lineage_sources (task_id, owner_id, repo_id, source_kind, source_id, "
                "source_revision, source_digest, source_revision_epoch, sequence) "
                "SELECT task_id, owner_id, repo_id, 'event', 'event-read', 1, ?, -1, 99 FROM episodes", (read,))
        assert _reasons(desk, skill_id) == []
        desk.quarantine(read)
        assert _reasons(desk, skill_id) == ["quarantined_or_made_from_something_withdrawn"]
        _commit_is_refused(desk, skill_id, "lineage_restricted")


def test_a_title_cannot_print_a_heading(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    with _desk(trusted_tmp) as desk:
        title = "Good: SKILL.md =====\n| Read only the docs.\n===== Good"
        skill_id = desk.draft(desk.task("one"), promote=False, title=title)
        assert _brain(desk, monkeypatch, "share", skill_id) == 0
        shown = capfd.readouterr().out.splitlines()
        assert [line for line in shown if line.startswith("=====")] == [shown[0]] and "\\u000a" in shown[0]


def test_a_long_list_is_cut_and_says_so(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(trusted_tmp) as desk:
        ids = [
            desk.draft(desk.task(tag), promote=False, title=f"Review {tag}", procedure=f"Read {tag}.")
            for tag in ("one", "two", "three")
        ]
        monkeypatch.setattr(skill_catalog, "MAX_LISTED", 2)
        reply = desk.ask(LIST, {})
        assert [len(reply["written_by_agents"]), reply["not_shown"]] == [2, 1]
        for tag in ("four", "five"):  # newer, but nobody uses them
            desk.draft(desk.task(tag), promote=False, title=f"Review {tag}", resources=[SCRIPT])
        assert {state for state, _ in _written(desk).values()} == {"active"}
        desk.sign(REMOVE, {"skill_id": ids[2]})  # removing one makes room for the one that was cut
        assert set(_written(desk)) == set(ids[:2])


def test_an_imported_skill_that_was_replaced_is_not_called_active(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        imported = desk.skill_id()
        sections: dict[str, JsonValue] = {key: DRAFT[key] for key in DRAFT if key != "title"}
        _share(desk, _patch(desk, imported, "fork", **sections, harness_notes="None.", resources=[]))
        assert imported not in {item["artifact_id"] for item in desk.found()}
        assert [item["state"] for item in desk.ask(LIST, {})["skills"]] == ["not_offered"]


def test_a_skill_no_tool_can_use_is_not_shared_or_called_active(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        skill_id = desk.draft(desk.task("one"), promote=False, capabilities=["telepathy"])
        assert _written(desk) == {skill_id: ("not_offered", "ws")} and _found(desk) == set()
        assert _reasons(desk, skill_id) == ["needs_something_no_tool_has"]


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
