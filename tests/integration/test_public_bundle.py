"""The owner publishes skills as one file that strangers may use, and what was published is never forgotten.

Requirement sources: docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (8.7, 14.2, scenario 104) and
docs/superpowers/specs/2026-12-26-sp6-step6-public-bundle-design.md (part B).
"""

from __future__ import annotations

import contextlib
import json
import re
import sys
import zipfile
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.application import public_bundle
from superbrain.application.approvals import OperatorService
from superbrain.application.public_bundle import PublicBundle
from superbrain.application.skill_promotion import SkillPromotionService
from superbrain.cli.main import _parse_cli_args
from superbrain.composition import publish_entry
from superbrain.composition._lesson_wiring import build_recovery, build_skill_catalog
from superbrain.composition.skill_entry import SubjectBackend
from superbrain.core._json_parse import _validate_wire_structure
from superbrain.core._kernel_approval import ApprovalAction, ApprovalMessage, RecoveryScope
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import LineageRef, ObjectRef, ResourceDigest, SkillScope
from superbrain.domain.public_bundle import (
    PublicSkill,
    build_manifest,
    checked_public_ids,
    internal_reference,
    is_public_address,
    public_name,
    published_ids,
)
from superbrain.domain.skills.promotion import CanonicalPromotionItem, CanonicalPromotionManifest
from superbrain.ports.policy import IntentKind
from superbrain.ports.public_bundle import PublicRevocations
from superbrain.storage.backup import create_store_backup
from superbrain.storage.skills import SkillStore
from tests.integration.test_connect_harness import _keypair, _run
from tests.integration.test_lesson_approvals import _Keygen
from tests.integration.test_recover import GOOD, UNLOCK, LockedDesk
from tests.integration.test_skill_catalog import LIST as SKILLS
from tests.integration.test_skill_catalog import MIT, REMOVE, Desk, refused, skill
from tests.support.inc2_cli import InstalledServeProcess
from tests.support.sp4_promotion_helpers import _manifest_payload

PUBLISH, PREVIEW = "/v2/operator/skill/publish", "/v2/operator/skill/publish/preview"
TO = "https://github.com/dan/skills"
DRAFT: dict[str, JsonValue] = {
    "title": "Review a parser", "when_to_use": "When a parser changes", "pitfalls": "Skipping empty input.",
    "procedure": "Read the grammar, then the tests.", "verification": "Run the parser tests.",
}
NOTE: dict[str, JsonValue] = {"kind": "note", "data": {"text": "the parser tests pass"}}


class PublishDesk(LockedDesk):
    def _bind(self) -> None:
        super()._bind()
        self.operator = OperatorService(
            self.rt.policy, ssh_verifier=_Keygen, skill_catalog=build_skill_catalog(rt=self.rt, clock=self.clock),
            recovery=build_recovery(self.rt),
            skill_promotion=SkillPromotionService(
                store=self.rt.store, skills=SkillStore(self.rt.store, self.rt.policy), policy=self.rt.policy,
                clock=self.clock, ssh_verifier=_Keygen(),
            ),
        )

    @property
    def bundle(self) -> PublicBundle:
        catalog = self.operator._skill_catalog
        assert catalog is not None and isinstance(catalog.bundle, PublicBundle)
        return catalog.bundle

    def draft(self, task: str, /, promote: bool = True, **change: JsonValue) -> str:
        """An agent writes a skill at the end of a task, and the owner shares it with every repository."""
        reply = self.submit(
            task, f"draft-{task[-6:]}", extra={"evidence": [NOTE], "skill_draft": {**DRAFT, **change}}
        )
        assert reply["ok"] is True, reply
        skill_id = str(reply["data"]["skill_ref"]["skill_id"])
        [row] = [
            row for row in SkillStore(self.rt.store, self.rt.policy).list_scope_head_rows(
                owner_id="dan", scope=SkillScope.PROJECT, repo_key=self.scope.repo_id
            ) if row.ref.skill_id == skill_id
        ]
        if promote:
            files = sorted([("SKILL.md", row.l1_ref), *((item.relpath, item.digest) for item in row.resources)])
            item = CanonicalPromotionItem(
                skill_ref=row.ref, group_id=row.family_id, variant_id=row.variant_key, expected_owner_head_ref=None,
                closure_resource_digests=tuple(ResourceDigest(name, digest) for name, digest in files),
            )
            manifest = CanonicalPromotionManifest(
                schema_version=1, store_id=self.store_id, owner_id="dan", source_repo_id=self.scope.repo_id,
                target_scope="owner", items=(item,),
            )
            self.sign("/v2/operator/proposal/approve", {
                "proposal_id": f"skill_promote.batch.{manifest.manifest_digest()}",
                "promotion": _manifest_payload(manifest),
            })
        return skill_id

    def informed_task(self) -> str:
        """A task that is given the lesson ``GOOD``, so whatever it writes comes from that lesson too."""
        reply = self.call("prepare_task", {
            "mode": "work", "workspace_id": self.scope.repo_id, "checkout_id": self.scope.checkout_id,
            "description": "encode strictly before hashing the raw text", "idempotency_key": "informed-task-0001",
        })
        assert [item["kind"] for item in reply["data"]["lessons"]] == ["lesson"], reply
        return str(reply["data"]["task_id"])

    def show(self, *skill_ids: str, to: str = TO) -> dict[str, Any]:
        return self.ask(PREVIEW, {"to": to, "skill_ids": list(skill_ids)})

    def reasons(self, skill_id: str) -> list[str]:
        [item] = self.show(skill_id)["skills"]
        assert item["status"] == ("refused" if item["reasons"] else "ready")
        assert ("files" in item) == (item["status"] == "ready")
        return list(item["reasons"])

    def publish(self, *skill_ids: str) -> dict[str, str]:
        done = self.sign(PUBLISH, {"to": TO, "skill_ids": list(skill_ids)})
        return {item["name"]: "".join(item["parts"]) for item in done["files"]}

    def revoked(self) -> set[str]:
        return set(self.show()["revoked"])

    def quarantine(self, digest: str) -> None:
        self.rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": digest})


@contextlib.contextmanager
def _desk(base: Path) -> Iterator[PublishDesk]:
    desk = PublishDesk(base)
    try:
        yield desk
    finally:
        if not desk.rt.store.closed:
            desk.rt.close()


def _public_id(files: dict[str, str], name: str) -> str:
    return next(str(item["public_id"]) for item in json.loads(files["manifest.json"])["skills"] if item["name"] == name)


def test_the_bundle_holds_the_exact_bytes_and_nothing_internal(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill(changes="shortened"))
        desk.lesson_id(desk.task("one"), "good", lesson=GOOD)
        task = desk.informed_task()  # it gets the lesson, which the skill then comes from
        assert desk.rows("SELECT source_kind FROM p_task_lineage_sources WHERE task_id = ?", task) == [("lesson",)]
        written, imported = desk.draft(task), desk.skill_id()
        view = desk.show(written, imported)
        assert view["can_publish"] is True and view["problems"] == []
        files = desk.publish(written, imported)

        assert list(files) == [
            "manifest.json", "LICENSE", "skills/review-a-parser/SKILL.md", "skills/tidy-branch/SKILL.md",
            "skills/tidy-branch/LICENSE.txt", "skills/tidy-branch/ORIGIN.json",
        ]
        manifest = json.loads(files["manifest.json"])
        assert set(manifest) == {"format", "recipient", "created_at", "skills", "revoked"}
        assert (manifest["format"], manifest["recipient"], manifest["revoked"]) == (1, TO, [])
        assert [(item["name"], item["license"]) for item in manifest["skills"]] == [
            ("review-a-parser", "MIT"), ("tidy-branch", "MIT"),
        ]
        for item in manifest["skills"]:
            assert set(item) == {"public_id", "name", "summary", "license", "files"}
            for file in item["files"]:
                assert digest_bytes(files[f"skills/{item['name']}/{file['name']}"].encode()) == file["digest"]
        assert files["skills/tidy-branch/SKILL.md"] == skill()["text"]
        assert files["skills/tidy-branch/LICENSE.txt"] == MIT
        assert "MIT License" in files["LICENSE"]
        everything = "\n".join(files.values())
        for secret in (*desk.rt.policy.private_names(), written, imported, task):
            assert re.search(rf"(?<!\w){re.escape(secret)}(?!\w)", everything) is None, secret

        # it was written down before it was handed over
        record = desk.rt.policy._read().execute("SELECT owner_id, recipient, manifest FROM skill_exports").fetchall()
        assert record == [("dan", TO, files["manifest.json"].encode())]


@pytest.mark.parametrize(("change", "reason"), [
    ({}, None),
    ({"changes": "taken from C:\\Users\\someone\\notes"}, "P1_ABSOLUTE_PATH:ORIGIN.json"),
    ({"changes": "for repo-transport-a"}, "names_something_private:ORIGIN.json"),
    ({"changes": "for\nrepo-transport-a"}, "names_something_private:ORIGIN.json"),
    ({"version": "1\trepo-transport-a"}, "names_something_private:ORIGIN.json"),
    ({"changes": "for\nPR #12"}, "P4_INTERNAL_REF_OR_INCIDENT:ORIGIN.json"),
    ({"changes": "for\nyou\tand C:\\new"}, "P1_ABSOLUTE_PATH:ORIGIN.json"),
    ({"changes": "shorter\nand clearer"}, None),
    ({"text": "# T\n\nhttps://docs.example.org/home/guide, http://a.example/x and `print(\"Total:\\n\")`.\n"}, None),
    ({"text": "# Tidy\n\nSee https://docs.example.org/guide or /home/someone/x.\n"}, "P1_ABSOLUTE_PATH:SKILL.md"),
    ({"text": "# Tidy\n\nSee file://server/share/x.\n"}, "P1_ABSOLUTE_PATH:SKILL.md"),
    ({"text": "# Tidy\n\nSee (https://a.example/x)C:/work/x.\n"}, "P1_ABSOLUTE_PATH:SKILL.md"),
    ({"summary": "Use when work in repo-transport-a ends"}, "names_something_private:summary"),
    ({"license_text": MIT + "\nsee /home/someone/notes"}, None),  # the words of the author stay as they are
    ({"license_text": MIT + "\nfor repo-transport-a"}, "names_something_private:LICENSE.txt"),
    ({"text": "# Tidy\n\nSee task 01a2b266-9dce-7698-a0fe-f9d18a1e2b2d.\n"}, "names_something_private:SKILL.md"),
    ({"text": "# Tidy\n\nWrite to someone@example.com.\n"}, "P2_HOST_OR_USER_IDENTITY:SKILL.md"),
    ({"source": "https://git.corp/skills"}, "source_not_a_public_https_address"),
    ({"source": "https://127.1/skills"}, "source_not_a_public_https_address"),
    ({"source": "https://a.example/team", "changes": "see https://a.example/team/issues/12"},
     "P4_INTERNAL_REF_OR_INCIDENT:ORIGIN.json"),
    ({"source": "https://a.example/team/issues/12"}, None),  # the address of the author itself
    ({"license_text": "MZ " + MIT}, "has_a_script"),
    ({"text": "MZ\n\nTidy up.\n"}, "has_a_script"),
])
def test_private_content_is_refused_and_named(
    trusted_tmp: Path, change: dict[str, JsonValue], reason: str | None
) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill(**change))
        skill_id = desk.skill_id()
        found = desk.reasons(skill_id)
        assert found == [] if reason is None else reason in found
        if reason is not None:
            with refused(ErrorCode.REVISION_CONFLICT):
                desk.ask(PUBLISH, {"to": TO, "skill_ids": [skill_id]})


@pytest.mark.parametrize(("change", "reason"), [
    ({}, None),
    ({"title": "Repo Transport A"}, "names_something_private:public_name"),
    ({"title": "Répo_transport: a"}, "names_something_private:public_name"),
    ({"title": "Phoenix: labs"}, "names_something_private:public_name"),
    ({"title": "Inc 123 of the parser"}, "P4_INTERNAL_REF_OR_INCIDENT:public_name"),
    ({"title": "Repo transports"}, None),
    ({"resources": ["LICENSE.txt"]}, "has_a_licence_or_origin_file"),
    ({"resources": ["license.TXT"]}, "has_a_licence_or_origin_file"),
    ({"resources": ["origin.json"]}, "has_a_licence_or_origin_file"),
    ({"resources": ["data.md"], "text": '{"a": "one\\nrepo-transport-a"}'}, "names_something_private:data.md"),
    ({"resources": ["data.md"], "text": '{"a": "one\\u0020repo-transport-a"}'}, "names_something_private:data.md"),
    ({"resources": ["data.md"], "text": "x%20repo-transport-a"}, "names_something_private:data.md"),
    ({"resources": ["notes.md", "licensed-parsers.md"]}, None),
    ({"resources": ["data.md"], "text": '{"source": "INC-12"}'},
     "P4_INTERNAL_REF_OR_INCIDENT:data.md"),
])
def test_what_an_agent_may_not_name(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, change: dict[str, Any], reason: str | None
) -> None:
    change = dict(change)
    names, text = change.pop("resources", []), change.pop("text", "{}")
    files: list[JsonValue] = [
        {"name": name, "encoding": "utf-8", "content": text, "executable": False} for name in names
    ]
    with _desk(trusted_tmp) as desk:
        known = desk.rt.policy.private_names()
        monkeypatch.setattr(desk.rt.policy, "private_names", lambda: known | {"phoenix_labs"})
        assert desk.reasons(desk.draft(desk.task("one"), resources=files, **change)) == ([reason] if reason else [])


def test_everything_ever_published_fits_in_one_statement(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill(), skill("draft-notes"))
        first, second = desk.skill_id(), desk.skill_id("draft-notes")
        desk.publish(first)
        monkeypatch.setattr(public_bundle, "MAX_PUBLIC_IDS", 1)
        assert desk.show(first)["problems"] == []
        assert desk.show(second)["problems"] == ["too_many_published"]


@pytest.mark.parametrize("change", ["recipient", "manifest", "signed elsewhere", "files", "ref", "revoked"])
def test_the_store_records_only_what_was_signed(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    other: dict[str, object] = {
        "recipient": TO + "/x", "manifest": b"{}", "files": (), "revoked": {"a@sha256:" + "0" * 64},
    }
    empty = canonical_json({"format": 1, "recipient": TO, "revoked": [], "skills": []})
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        store = desk.rt.policy.record_skill_export

        def record(approval: ApprovalMessage, **given: Any) -> object:
            if change == "signed elsewhere":  # a file of a skill that looks like a manifest
                file = ResourceDigest("skills/a/SKILL.md", digest_bytes(empty))
                approval = replace(approval, resource_digests=(*approval.resource_digests, file))
                given |= {"manifest": empty, "files": ()}
            elif change == "ref":
                [first, *others] = given["files"]
                other_ref = replace(first.ref, digest="sha256:" + "0" * 64)
                given["files"] = (replace(first, ref=other_ref), *others)
            else:
                given[change] = other[change]
            return store(approval, **given)

        with monkeypatch.context() as patch:
            patch.setattr(desk.rt.policy, "record_skill_export", record)
            with refused(ErrorCode.REVISION_CONFLICT):
                desk.publish(desk.skill_id())
        assert desk.rt.policy._read().execute("SELECT count(*) FROM skill_exports").fetchone() == (0,)
        desk.publish(desk.skill_id())


def _holding(monkeypatch: pytest.MonkeyPatch, desk: PublishDesk, **files: str) -> None:
    """The store seems to hold these files of the skill instead."""
    whole = desk.bundle._skills
    names = {name.replace("_", "."): text.encode("utf-8", "surrogateescape") for name, text in files.items()}
    stand_in = MagicMock(wraps=whole)
    stand_in.read_revision_content = lambda ref, now: (
        names.get("SKILL.md", whole.read_revision_content(ref, now=now)[0]),
        {**whole.read_revision_content(ref, now=now)[1], **{key: v for key, v in names.items() if key != "SKILL.md"}},
    )
    monkeypatch.setattr(desk.bundle, "_skills", stand_in)


@pytest.mark.parametrize(("files", "reason"), [
    ({"notes_md": "plain"}, None),
    ({"SKILL_md": "# Another text"}, "origin_of_another_text"),
    ({"notes_md": "pla\0in"}, "has_a_script"),
    ({"SKILL_md": "#!/bin/sh\nrm x\n"}, "has_a_script"),
    ({"run_sh": "echo"}, "has_a_script"),
    ({"SKILL_md": "token ghp_" + "a1B2" * 9 + "\n"}, "secret_found:SKILL.md"),
    ({"ORIGIN_json": '{"changes": "ghp_' + "a1B2" * 9 + '", "license": "MIT", "source": "https://a.example"}'},
     "secret_found:ORIGIN.json"),
    ({"SKILL_md": "\udcff"}, "content_not_readable_text"),
    ({"notes_md": "a", "Notes_md": "b"}, "file_names_differ_only_in_case"),
    ({"LICENSE_txt": " "}, "licence_or_origin_missing"),
    ({"ORIGIN_json": "{}"}, "licence_or_origin_missing"),
    ({"ORIGIN_json": '{"license": "MIT", "source": "https://a.example", "text_digest": "sha256:0"}'},
     "origin_of_another_text"),
    ({"ORIGIN_json": '{"license": "GPL-3.0", "source": "https://a.example"}'}, "licence_or_origin_missing"),
])
def test_what_a_file_may_not_be(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, files: dict[str, str], reason: str | None
) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        _holding(monkeypatch, desk, **files)
        found = desk.reasons(desk.skill_id())
        assert found == [] if reason is None else reason in found


def test_only_a_skill_in_use_everywhere_is_published_and_no_two_under_one_name(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        local = desk.draft(desk.task("one"), promote=False)
        assert desk.reasons(local) == ["not_in_use_in_every_repository"]
        first, second = desk.draft(desk.task("two"), title="Read a file"), desk.draft(desk.task("three"))
        assert desk.reasons(first) == desk.reasons(second) == []
        third = desk.draft(desk.task("four"), title="Read a FILE!")
        assert [item["reasons"] for item in desk.show(first, second, third)["skills"]] == [
            ["name_used_twice"], [], ["name_used_twice"],
        ]
        assert desk.reasons(desk.draft(desk.task("five"), title="???")) == ["title_gives_no_name"]
        with refused(ErrorCode.NOT_FOUND):
            desk.show("unknown")


def test_an_origin_that_is_not_known_or_may_not_leave_stops_the_skill(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        lesson = desk.lesson_id(desk.task("one"), "good", lesson=GOOD)
        skill_id = desk.draft(desk.informed_task())
        assert desk.reasons(skill_id) == []
        reader = desk.bundle._reader
        [ref] = [row.ref for row in SkillStore(desk.rt.store, desk.rt.policy).list_revisions_by_skill_id(
            skill_id, owner_id="dan")]
        whole = reader.provenance(ref)
        for change, reason in (
            (replace(whole, unknown=("task_missing",)), "origin_unknown:task_missing"),
            (replace(whole, third_party=True), "derived_from_third_party"),
            (replace(whole, sources=frozenset()), "origin_may_not_leave"),
            (replace(whole, sources=frozenset(replace(item, owner_id="eve") for item in whole.sources)),
             "origin_may_not_leave"),
            (replace(whole, sources=frozenset(replace(item, repo_id="gone") for item in whole.sources)),
             "origin_may_not_leave"),
        ):
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(reader, "provenance", lambda _ref, found=change: found)
                assert desk.reasons(skill_id) == [reason]
        desk.quarantine(desk.read(lesson).body_digest)
        assert desk.reasons(skill_id) == ["origin_may_not_leave"]


@pytest.mark.parametrize(("sql", "unknown"), [
    ("SELECT 1", ()),
    ("DELETE FROM skill_submission_outcomes", ("submission_missing",)),
    ("UPDATE skill_submission_outcomes SET payload_json = 'x'", ("submission_unreadable",)),
    ("INSERT INTO p_task_lineage_unknown SELECT task_id, '' FROM episodes", ("task_used_unknown_source",)),
])
def test_the_record_of_who_wrote_a_skill_has_to_be_there(
    trusted_tmp: Path, sql: str, unknown: tuple[str, ...]
) -> None:
    with _desk(trusted_tmp) as desk:
        skill_id = desk.draft(desk.task("one"))
        [row] = SkillStore(desk.rt.store, desk.rt.policy).list_revisions_by_skill_id(skill_id, owner_id="dan")
        with desk.rt.store.transaction() as txn:
            txn.db.execute(sql)
        found = desk.bundle._reader.provenance(row.ref)
        assert found.unknown == unknown and found.third_party is False


def test_a_change_to_a_skill_of_someone_else_is_not_ours_to_give(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        [item] = desk.found()
        base = {key: item[key] for key in ("revision_epoch", "revision", "digest")}
        base["skill_id"] = item["artifact_id"]
        changed = desk.draft(desk.task("one"), variant_of=base, title="Tidy a branch quickly")
        assert "derived_from_third_party" in desk.reasons(changed)


def test_a_withdrawn_skill_is_refused_and_named_in_every_later_bundle(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill(), skill("draft-notes"), skill("never-published"))
        ids = {name: desk.skill_id(name) for name in ("tidy-branch", "draft-notes", "never-published")}
        files = desk.publish(ids["tidy-branch"], ids["draft-notes"])
        assert desk.revoked() == set()
        assert desk.show()["problems"] == ["nothing_to_publish"]
        before = desk.show(ids["draft-notes"])["subject_id"]
        for name in ("tidy-branch", "never-published"):
            desk.sign(REMOVE, {"skill_id": ids[name]})
        gone = _public_id(files, "tidy-branch")
        assert desk.reasons(ids["tidy-branch"]) == ["withdrawn"]
        assert desk.reasons(ids["draft-notes"]) == []
        assert desk.show(ids["draft-notes"])["subject_id"] != before  # what is withdrawn is part of what is signed
        assert json.loads(desk.publish()["manifest.json"])["revoked"] == [gone]  # one that only withdraws
        assert json.loads(desk.publish(ids["draft-notes"])["manifest.json"])["revoked"] == [gone]


@pytest.mark.parametrize("order", ["main", "policy", "main policy", "policy main"])
def test_no_restore_forgets_what_was_published_and_withdrawn(trusted_tmp: Path, order: str) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill(), skill("draft-notes"), skill("write-tests"))
        ids = {name: desk.skill_id(name) for name in ("tidy-branch", "draft-notes", "write-tests")}
        early = desk.policy_backup()
        files = desk.publish(*ids.values())
        main, late = create_store_backup(desk.rt.store, desk.os, desk.clock.now()), desk.policy_backup()
        desk.sign(REMOVE, {"skill_id": ids["tidy-branch"]})
        desk.quarantine(digest_bytes(files["skills/draft-notes/SKILL.md"].encode()))
        withdrawn = {_public_id(files, name) for name in ("tidy-branch", "draft-notes")}
        assert desk.revoked() == withdrawn
        for backup in (late, early):  # and a second time
            for store in order.split():
                desk.restore(main) if store == "main" else desk.restore_policy(backup)
                if desk.rt.policy.is_skill_serving_blocked_by_dr_lock(desk.bundle._skills.current_restore_epoch()):
                    with refused(ErrorCode.POLICY_UNAVAILABLE):
                        desk.show()
                    desk.sign(UNLOCK, {})
                assert desk.revoked() == withdrawn
                assert desk.reasons(ids["write-tests"]) == []
                assert "withdrawn" in desk.reasons(ids["tidy-branch"])
                assert "withdrawn" in desk.reasons(ids["draft-notes"])
        desk.sign(REMOVE, {"skill_id": ids["write-tests"]})  # the record of the third one is still there as well
        assert desk.revoked() == withdrawn | {_public_id(files, "write-tests")}


def test_what_a_bundle_called_withdrawn_stays_withdrawn(trusted_tmp: Path) -> None:
    """Even when the main store, which alone knew why, does not know it any more."""
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        gone = _public_id(desk.publish(desk.skill_id()), "tidy-branch")

        def _status(value: str) -> None:
            with desk.rt.store.transaction() as txn:
                txn.db.execute("UPDATE skill_revisions SET status = ?", (value,))

        _status("revoked")
        assert desk.revoked() == {gone}
        _status("active")
        assert desk.revoked() == set()
        _status("revoked")
        desk.publish()
        _status("active")
        assert desk.revoked() == {gone}


def test_an_export_that_the_restored_policy_store_still_knows_need_not_be_named(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        gone = _public_id(desk.publish(desk.skill_id()), "tidy-branch")
        desk.disaster(desk.policy_backup())
        with monkeypatch.context() as patch:  # the store itself refuses, whatever its caller forgot to ask
            patch.setattr(desk.rt.policy, "published_statement_needed", lambda: False)
            with refused(ErrorCode.REVISION_CONFLICT):
                desk.sign(UNLOCK, {})
        desk.sign(UNLOCK, {"published": []})
        assert desk.revoked() == {gone}


def test_a_lesson_counts_while_its_text_may_be_read(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.lesson_id(desk.task("one"), "good", lesson=GOOD)
        lesson, exists = desk.read(lesson_id), desk.bundle._reader._lesson_exists  # type: ignore[attr-defined]
        source = ObjectRef(
            "lesson", lesson_id, revision=lesson.revision, digest=lesson.ref.digest, revision_epoch=0
        )
        ref = LineageRef("dan", desk.scope.repo_id, source)
        other = "sha256:" + "0" * 64
        assert exists(ref)
        for wrong in (
            replace(source, revision=lesson.revision + 1), replace(source, revision_epoch=1),
            replace(source, digest=other), replace(source, id="unknown"), replace(source, revision_epoch=None),
        ):
            assert not exists(replace(ref, source=wrong)), wrong
        newer = replace(lesson, revision=lesson.revision + 1, title="Encode strictly before hashing")
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(desk.bundle._reader._lessons, "tx_readable", lambda *_, **__: newer)  # type: ignore[attr-defined]
            assert exists(ref)  # a lesson that was merged with another one since


def test_after_a_lost_policy_store_everything_published_counts_as_withdrawn(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill(), skill("draft-notes"))
        early, main = desk.policy_backup(), create_store_backup(desk.rt.store, desk.os, desk.clock.now())
        files = desk.publish(desk.skill_id())
        named: list[JsonValue] = [*published_ids(json.loads(files["manifest.json"]))]
        assert named == [_public_id(files, "tidy-branch")]
        desk.disaster(early)
        with refused(ErrorCode.POLICY_UNAVAILABLE):
            desk.show()
        assert desk.ask("/v2/operator/recover/list", {})["published_needed"] is True
        with refused(ErrorCode.INVALID_INPUT):
            Desk.ask(desk, UNLOCK, {})
        with refused(ErrorCode.INVALID_INPUT):
            desk.ask(UNLOCK, {"published": ["not-a-public-id"]})
        approval = desk.approval(desk.ask(UNLOCK, {"published": named}))
        with refused(ErrorCode.REVISION_CONFLICT):  # the statement is part of what was signed
            desk.ask(UNLOCK, {"published": [], "approval": approval})
        desk.sign(UNLOCK, {"published": named})
        for _ in range(3):
            assert desk.revoked() == set(named)
            assert desk.reasons(desk.skill_id()) == ["withdrawn"]  # the same bytes cannot come back under that name
            assert desk.reasons(desk.skill_id("draft-notes")) == []
            desk.restore(main)
            assert desk.ask("/v2/operator/recover/list", {})["published_needed"] is False
            with refused(ErrorCode.INVALID_INPUT):  # nothing was lost this time
                desk.ask(UNLOCK, {"published": []})
            desk.sign(UNLOCK, {})


@pytest.mark.parametrize("change", ["recipient", "withdrawn", "quarantined", "fewer", "nothing"])
def test_a_signature_is_only_good_for_what_was_shown(trusted_tmp: Path, change: str) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill(), skill("draft-notes"), skill("write-tests"))
        published = desk.publish(desk.skill_id("write-tests"))
        ids: list[JsonValue] = [desk.skill_id(), desk.skill_id("draft-notes")]
        body: dict[str, JsonValue] = {"to": TO, "skill_ids": ids}
        challenge = desk.ask(PUBLISH, body)
        approval = desk.approval(challenge)
        assert challenge["proposal"]["subject_id"] == desk.show(*map(str, ids))["subject_id"]
        if change == "recipient":
            body = {**body, "to": TO + "2"}
        elif change == "withdrawn":  # another skill, but the list of withdrawn ones is part of the bundle
            desk.sign(REMOVE, {"skill_id": desk.skill_id("write-tests")})
        elif change == "quarantined":
            desk.quarantine(digest_bytes(str(skill()["text"]).encode()))
        elif change == "fewer":
            body = {**body, "skill_ids": ids[:1]}
        if change == "nothing":
            assert len(desk.ask(PUBLISH, {**body, "approval": approval})["files"]) == 8
        with pytest.raises(BrainError):  # also a second time
            desk.ask(PUBLISH, {**body, "approval": approval})
        count = desk.rt.policy._read().execute("SELECT COUNT(*) FROM skill_exports").fetchone()[0]
        assert count == (2 if change == "nothing" else 1), published


def test_a_bundle_that_never_arrived_counts_as_published(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        policy = desk.rt.policy
        record = policy.record_skill_export

        def _then_die(*args: Any, **kwargs: Any) -> None:
            record(*args, **kwargs)
            raise OSError("the power went out")

        monkeypatch.setattr(policy, "record_skill_export", _then_die)
        with pytest.raises(OSError, match="power"):
            desk.publish(desk.skill_id())
        desk.restart()
        public_id = str(desk.show(desk.skill_id())["skills"][0]["public_id"])
        desk.sign(REMOVE, {"skill_id": desk.skill_id()})
        assert desk.revoked() == {public_id}


def test_a_bundle_with_too_much_in_it_or_for_no_public_place(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        skill_id = desk.skill_id()
        for limit, value, problem in (
            ("MAX_BUNDLE_BYTES", 100, "bundle_too_large"), ("MAX_BUNDLE_FILES", 4, "too_many_files"),
            ("MAX_NAME_CHARS", 20, "file_name_too_long"), ("MAX_PUBLIC_IDS", 0, "too_many_published"),
        ):
            with monkeypatch.context() as patch:
                patch.setattr(public_bundle, limit, value)
                view = desk.show(skill_id)
                assert (view["can_publish"], view["problems"]) == (False, [problem])
        assert desk.show(skill_id, to="http://github.com/x")["problems"] == ["recipient_not_a_public_https_address"]
        assert desk.show(skill_id, to=TO + "/repo-transport-a")["problems"] == ["recipient_names_something_private"]
        for place in ("/INC-123", "/C:/work", "/joe@example.com", "/pull/12", "/a%20repo-transport-a"):
            assert desk.show(skill_id, to=TO + place)["problems"] == ["recipient_names_something_private"], place
        assert desk.show(skill_id)["can_publish"] is True
        bodies: tuple[dict[str, JsonValue], ...] = (
            {}, {"to": TO}, {"to": TO, "skill_ids": [skill_id, skill_id]}, {"to": 1, "skill_ids": []},
            {"to": TO, "skill_ids": [""]}, {"to": TO, "skill_ids": [str(number) for number in range(21)]},
            {"to": TO, "skill_ids": [], "more": 1},
        )
        for body in bodies:
            with refused(ErrorCode.INVALID_INPUT):
                desk.ask(PREVIEW, body)


def test_the_longest_manifest_still_reaches_the_owner(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Once the record is written the bundle counts as published, so an answer that cannot be sent loses it."""
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        gone = frozenset(f"{'x' * 60}-{number}@sha256:{number:064x}" for number in range(1_023))
        policy = desk.rt.policy
        monkeypatch.setattr(policy, "public_revocations", lambda *_: PublicRevocations(frozenset(), gone))
        body: dict[str, JsonValue] = {"to": TO, "skill_ids": [desk.skill_id()]}
        _validate_wire_structure({"ok": True, "data": desk.ask(PREVIEW, body)})
        done = desk.sign(PUBLISH, body)
        _validate_wire_structure({"ok": True, "data": done})
        manifest = publish_entry._joined(done["files"][0]["parts"])
        assert len(manifest) > 65_536 and set(json.loads(manifest)["revoked"]) == gone


def test_a_file_cannot_print_a_heading(capsys: pytest.CaptureFixture[str]) -> None:
    false = "===== other@sha256:0 (MIT): SKILL.md ====="
    file: dict[str, JsonValue] = {"name": "SKILL.md", "digest": "d", "text": f"one\r\n{false}\n"}
    publish_entry._print_bundle({"skills": [{"public_id": "a", "license": "MIT", "files": [file]}]})
    lines = capsys.readouterr().out.splitlines()
    assert lines[:4] == ["===== a (MIT): SKILL.md =====", "| one", f"| {false}", "| "]


def test_public_names_addresses_and_ids() -> None:
    assert public_name("Đọc kỹ: Parser / Lexer!") == "doc-ky-parser-lexer"
    assert public_name("..") == "" and len(public_name("a" * 90)) == 64
    for good in (TO, "https://github.com:443/x", "https://github.com./x", "https://a-b.xn--p1ai/x"):
        assert is_public_address(good), good
    for bad in (
        "http://github.com/x", "https://me@github.com/x", "https://github.com/x?token=1", "https://github.com/x#a",
        "https://github.com/x?", "https://localhost/x", "https://git/x", "https://git.local/x", "https://git.local./x",
        "https://192.168.1.2/x", "https://[::1]/x", "https://127.0.0.1/", "https://github.com/a b", "https://a\\b.com",
        "https://gít.com", "https://github.com:x/", "https:///x", "https://github.com/" + "x" * 500,
        "https://127.1/x", "https://10.1/x", "https://0x7f.1/x", "https://2130706433/x", "https://1.0x7f/x",
        "https://8.8.8.8/x", "https://[::ffff:127.0.0.1]/x", "https://127.0.0.%31/x", "https://a..com/x",
        "https://-a.com/x", "https://a.example.../x", "https://a.test-/x", f"https://a.{'b' * 64}/x",
        f"https://{'b' * 64}.com/x", "https://[v1.a.example]/x", f"https://{'a.' * 130}com/x", "https://a.com:/x",
    ):
        assert not is_public_address(bad), bad
    names = ("C:\\work\\Secret-App", "ws")
    for text in ("in c:/WORK/secret-app/x", "in C:\\\\work\\\\Secret-App", "the ws repo", "0" * 32):
        assert internal_reference(text, names), text
    for text in ("in C:/work/other", "news", "sha256:" + "0" * 64, "ws2"):
        assert not internal_reference(text, names), text

    item = PublicSkill("a", "sha256:" + "0" * 64, "", "MIT", ())
    manifest = json.loads(build_manifest(recipient=TO, created_at="2026", skills=[item], revoked=["b@" + item.digest]))
    assert published_ids(manifest) == {item.public_id, "b@" + item.digest}
    for wrong in (None, {}, {**manifest, "format": 2}, {**manifest, "skills": [1]}, {**manifest, "revoked": ["x"]}):
        with refused(ErrorCode.INVALID_INPUT):
            published_ids(wrong)
    with refused(ErrorCode.INVALID_INPUT):
        checked_public_ids([item.public_id] * 1_025)


def test_the_command_signs_only_the_bundle_it_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    backend = publish_entry._ShownBundleBackend(MagicMock(), PUBLISH, {})
    backend.shown = "skill_publish.a"
    call: dict[str, Any] = {
        "proposal_id": "", "action": ApprovalAction.SKILL_PUBLISH, "recovery_scope": RecoveryScope.NONE,
    }
    digests = (ResourceDigest("a.md", digest_bytes(b"text")),)
    for subject, accepted in (("skill_publish.b", False), ("skill_publish.a", True)):
        message = MagicMock(subject_id=subject, resource_digests=digests)
        monkeypatch.setattr(SubjectBackend, "request_challenge", lambda *_, m=message, **__: (m, {}))
        with contextlib.nullcontext() if accepted else refused(ErrorCode.REVISION_CONFLICT):
            backend.request_challenge(**call)
    answers: tuple[tuple[list[dict[str, Any]], bool], ...] = (
        ([{"name": "a.md", "parts": ["other"]}], False), ([], False),
        ([{"name": "a.md", "parts": ["te", "xt"]}] * 2, False), ([{"name": "a.md", "parts": ["te", "xt"]}], True),
    )
    for files, accepted in answers:
        monkeypatch.setattr(SubjectBackend, "submit_approval", lambda *_, f=files, **__: {"files": f})
        with contextlib.nullcontext() if accepted else refused(ErrorCode.INTEGRITY_FAILURE):
            done = backend.submit_approval(proposal_id="", action=ApprovalAction.SKILL_PUBLISH, raw_approval={})
            assert done == {"published": ["a.md"]} and backend.files == (("a.md", b"text"),)


def test_the_command_line(trusted_tmp: Path) -> None:
    profile, key, out = (str(trusted_tmp / name) for name in ("operator.json", "key", "out.zip"))
    show = ["skill", "publish", "--profile", profile, "--to", TO]
    assert _parse_cli_args([*show, "a"]) == ("superbrain.composition.publish_entry", [*show, "a"])
    assert publish_entry.parse_args([*show, "a", "b"]) == publish_entry.ParsedPublishCli(Path(profile), TO, ("a", "b"))
    signed = publish_entry.parse_args([*show, "--ssh-key", key, "--out", out])
    assert signed == publish_entry.ParsedPublishCli(Path(profile), TO, (), Path(key), Path(out))
    for wrong in (
        ["skill", "publish"], ["skill", "publish", "--profile", profile], ["skill", "publish", "--to", TO],
        [*show, "--ssh-key", key], [*show, "--out", out], [*show, "--to", TO], [*show, "--more"], [*show, "--ssh-key"],
        [*show, "--ssh-key", key, "--out", "out.zip"], ["skill", "list"],
    ):
        assert publish_entry.parse_args(wrong) is None, wrong


def test_the_installed_command_works_with_the_real_daemon(trusted_tmp: Path) -> None:
    os_ = os_adapters()
    folders = {name: trusted_tmp / name for name in ("cfg", "checkout-one", "keys")}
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

    brain("init_entry", "init", "--config", str(init_file))
    operator = json.loads(brain(
        "connect_entry", "init", "--connect", "codex", "--config", str(init_file), "--checkout",
        str(folders["checkout-one"]), "--name", "secret-app",
    ))["data"]["operator_profile"]
    owner, sign = ("--profile", operator), ("--ssh-key", str(key))
    text = "# Ghép nhánh\r\n\nĐọc kỹ rồi mới ghép.\n"
    entries = []
    for name, words in (("tidy-branch", text), ("draft-notes", "# Notes\n\nKeep them short.\n"),
                        ("private-one", "# Notes\n\nOnly for secret-app.\n")):
        (trusted_tmp / name).mkdir()
        (trusted_tmp / name / "SKILL.md").write_bytes(words.encode())
        entries.append({
            "name": name, "summary": "Use when a branch is finished", "file": f"{name}/SKILL.md", "version": "1",
            "source": "https://github.com/someone/skills", "license": "MIT", "license_file": "LICENSE", "changes": "",
        })
    (trusted_tmp / "LICENSE").write_text(MIT, encoding="utf-8")
    path = trusted_tmp / "list.json"
    path.write_text(json.dumps({"skills": entries}), encoding="utf-8")
    out = trusted_tmp / "bundle.zip"

    with InstalledServeProcess(
        [sys.executable, "-I", "-m", "superbrain.composition.owner_entry", "serve", "--config",
         str(folders["cfg"] / "daemon.json")], data_root=data, cwd=trusted_tmp,
    ) as serve:
        serve.wait_ready(30.0)
        brain("skill_entry", "skill", "import", str(path), *owner, *sign)
        ids = {item["name"]: item["skill_id"] for item in json.loads(brain(
            "skill_entry", "skill", "list", *owner))["skills"]}
        publish = ("publish_entry", "skill", "publish", *owner, "--to", TO)
        shown = brain(*publish, ids["tidy-branch"], ids["draft-notes"])
        assert "Đọc kỹ rồi mới ghép." in shown and '"can_publish": true' in shown and not out.exists()
        wrong = brain(*publish, ids["private-one"], *sign, "--out", str(out), code=1)
        assert "names_something_private:SKILL.md" in wrong and not out.exists()
        signed = brain(*publish, ids["tidy-branch"], ids["draft-notes"], *sign, "--out", str(out))
        assert "I have the right to distribute" in signed
        first = out.read_bytes()
        brain(*publish, ids["draft-notes"], *sign, "--out", str(out), code=1)  # never over a file that is there
        assert out.read_bytes() == first
        with zipfile.ZipFile(out) as bundle:
            files = {name: bundle.read(name) for name in bundle.namelist()}
        assert files["skills/tidy-branch/SKILL.md"] == text.encode()
        assert not internal_reference(
            "\n".join(data.decode() for data in files.values()), (*ids.values(), str(trusted_tmp), "secret-app")
        )
        manifest = json.loads(files["manifest.json"])
        brain("skill_entry", "skill", "remove", ids["tidy-branch"], *owner, *sign)
        later = trusted_tmp / "later.zip"
        brain(*publish, *sign, "--out", str(later))
        with zipfile.ZipFile(later) as bundle:
            assert json.loads(bundle.read("manifest.json"))["revoked"] == [manifest["skills"][0]["public_id"]]


def test_a_skill_that_is_listed_keeps_working_after_it_was_published(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        desk.publish(desk.skill_id())
        assert [item["state"] for item in desk.ask(SKILLS, {})["skills"]] == ["active"]
        assert len(desk.found()) == 1
