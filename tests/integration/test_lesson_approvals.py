"""SP5 step 4a: the owner confirms, withdraws and sorts out lessons through the approval gate.

Requirement sources: docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (8.1-8.5, 11.3, 14.2).
"""

from __future__ import annotations

import base64
import contextlib
import datetime as dt
import json
import re
import sqlite3
import unicodedata
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock

import pytest

from superbrain.application import lesson_decisions
from superbrain.application.approvals import OperatorService
from superbrain.application.doctor import inspect_doctor_snapshot
from superbrain.application.lesson_decisions import LessonDecisions, narrow_request
from superbrain.composition import lesson_entry
from superbrain.composition._daemon_restore import DaemonRestoreHandler
from superbrain.composition._lesson_wiring import build_lesson_decisions
from superbrain.composition.operator_entry import _LocalhostWebAuthnVerifier
from superbrain.composition.review_web_entry import DaemonReviewBackend, open_review_session
from superbrain.core._json_parse import MAX_WIRE_BODY_BYTES
from superbrain.core._kernel_approval import (
    CLI_HARNESS_ID,
    ApprovalChannel,
    ApprovalMessage,
    AssuranceLevel,
    SignerEnrollment,
    SignerRecord,
    assurance_for,
)
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.visible_text import visible_text
from superbrain.ports.doctor import MAX_LIST_FINDINGS_PER_GROUP, DoctorScanLimits
from superbrain.ports.lesson_store import OwnedLessons, ServingFacts
from superbrain.ports.lessons import (
    Lesson,
    LessonConditions,
    LessonKind,
    LessonRef,
    LessonState,
    OsFamily,
    OwnerApproval,
)
from superbrain.ports.policy import IntentKind
from superbrain.review_web.assets import REVIEW_JS, render_review_html
from superbrain.storage._doctor_reader import StorageDoctorReader
from superbrain.storage.backup import create_policy_backup, create_store_backup
from superbrain.storage.cas import blob_path
from superbrain.storage.lessons import LessonStore
from superbrain.storage.runtime import Runtime
from tests.cli_api.test_review_web import _SyntheticPasskey
from tests.integration.test_lesson_store import LESSON, Rig
from tests.support.clock import FakeClock
from tests.support.inc2_fixture import open_kernel_job_runtime, reopen_kernel_job_runtime
from tests.support.kernel_auth import SeededCredential, seed_principal_and_credential
from tests.support.rereview_1d666f5 import ssh_enrollment

CONFIRM = "/v2/operator/lesson/confirm"
LINUX: dict[str, JsonValue] = {
    "title": "Linux only", "content": "Use fsync on the directory.", "os_families": ["linux"],
}
WINDOWS: dict[str, JsonValue] = {
    "title": "Windows only", "content": "Close the file first.", "os_families": ["windows"],
}


class _Keygen:
    """Stands in for ``ssh-keygen -Y verify``: the bytes ``good`` are the only valid signature."""

    def verify(
        self, message: ApprovalMessage, *, channel: ApprovalChannel, public_key: str, signature: bytes
    ) -> AssuranceLevel:
        return assurance_for(channel) if signature == b"good" else AssuranceLevel.CONFIRM_ONLY


class Desk(Rig):
    """The rig of step 3 plus the owner's command line."""

    cli: SeededCredential
    signer: SignerRecord

    def __init__(self, base: Path, enrollment: SignerEnrollment | None = None) -> None:
        super().__init__(base)
        self.cli = seed_principal_and_credential(
            self.rt.policy, owner_id="dan", harness_id=CLI_HARNESS_ID, machine_id="m1"
        )
        self.signer = self.rt.policy.enroll_first_signer(enrollment or ssh_enrollment("dan"))

    def _bind(self) -> None:
        super()._bind()
        self.operator = OperatorService(
            self.rt.policy, ssh_verifier=_Keygen, webauthn_verifier=_LocalhostWebAuthnVerifier(),
            lessons=build_lesson_decisions(rt=self.rt, clock=self.clock),
        )

    def ask(self, path: str, body: dict[str, JsonValue], *, cred: SeededCredential | None = None) -> dict[str, Any]:
        caller = self.cli if cred is None else cred
        return self.operator.handle(path, caller.principal, body, token=caller.token)

    def challenge(self, proposal_id: str) -> dict[str, Any]:
        return self.ask(CONFIRM, {"proposal_id": proposal_id})

    def sign(self, challenge: dict[str, Any], proposal_id: str, *, signature: bytes = b"good") -> dict[str, Any]:
        approval: dict[str, JsonValue] = {
            "message": challenge["challenge"],
            "channel": self.signer.channel.value,
            "signer_id": self.signer.signer_id,
            "signature": base64.b64encode(signature).decode(),
        }
        return self.ask(CONFIRM, {"proposal_id": proposal_id, "approval": approval})

    def decide(self, proposal_id: str) -> dict[str, Any]:
        return self.sign(self.challenge(proposal_id), proposal_id)

    def candidate(self, tag: str, lesson: dict[str, JsonValue]) -> str:
        return self.lesson_id(self.task(tag), tag, lesson=lesson)

    def active(self, tag: str, lesson: dict[str, JsonValue]) -> str:
        lesson_id = self.candidate(tag, lesson)
        assert self.decide(f"lesson.confirm.{lesson_id}")["lesson"]["state"] == "active"
        return lesson_id

    def state(self, lesson_id: str) -> str:
        return self.read(lesson_id).state.value


@contextmanager
def _desk(base: Path, enrollment: SignerEnrollment | None = None) -> Iterator[Desk]:
    desk = Desk(base, enrollment)
    try:
        yield desk
    finally:
        desk.rt.close()


def _fail(*args: object, **kwargs: object) -> None:
    raise BrainError(ErrorCode.IO_ERROR, "disk")


def _code(call: Callable[[], object]) -> ErrorCode:
    with pytest.raises(BrainError) as err:
        call()
    return err.value.code


def _text(name: str) -> dict[str, JsonValue]:
    return {"title": name, "content": f"text of {name}"}


# --- confirm ---------------------------------------------------------------------------------------------------------


def test_the_owner_confirms_a_lesson_and_it_stays_active(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.candidate("a", LESSON)
        done = desk.decide(f"lesson.confirm.{lesson_id}")
        assert done["lesson"]["state"] == "active"
        desk.restart()
        lesson = desk.read(lesson_id)
        assert lesson.state is LessonState.ACTIVE
        approvals = [item for item in lesson.evidence if isinstance(item, OwnerApproval)]
        assert [item.subject for item in approvals] == [lesson.ref]
        steps = desk.rows("SELECT meta FROM ledger WHERE kind = 'lesson.step' ORDER BY sequence")
        assert len(steps) == 4 and approvals[0].approval_id in str(steps[1][0])


def test_the_owner_sees_the_whole_lesson_before_signing_and_looking_changes_nothing(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.candidate("a", {**LINUX, "kind": "bugfix", "tools": ["Git"], "topics": ["storage"]})
        shown = desk.challenge(f"lesson.confirm.{lesson_id}")["proposal"]
        assert (shown["lesson"]["title"], shown["lesson"]["content"]) == (LINUX["title"], LINUX["content"])
        assert shown["lesson"]["kind"] == "bugfix"
        assert shown["lesson"]["conditions"] == {
            "repo_id": None, "os_families": ["linux"], "tools": ["git"], "topics": ["storage"], "other": [],
        }
        assert shown["outcome"] == {"state": "active"}
        assert desk.state(lesson_id) == "candidate"


@pytest.mark.parametrize("signature", [b"bad", b""])
def test_a_wrong_signature_changes_nothing(trusted_tmp: Path, signature: bytes) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.candidate("a", LESSON)
        pid = f"lesson.confirm.{lesson_id}"
        challenge = desk.challenge(pid)
        assert _code(lambda: desk.sign(challenge, pid, signature=signature)) in (
            ErrorCode.UNAUTHENTICATED, ErrorCode.INVALID_INPUT,
        )
        assert desk.state(lesson_id) == "candidate"


def test_the_terminal_alone_cannot_decide(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        pid = f"lesson.confirm.{desk.candidate('a', LESSON)}"
        approval: dict[str, JsonValue] = {"message": desk.challenge(pid)["challenge"], "channel": "terminal"}
        assert _code(lambda: desk.ask(CONFIRM, {"proposal_id": pid, "approval": approval})) is (
            ErrorCode.CAPABILITY_UNAVAILABLE
        )


def test_an_agent_cannot_reach_the_lesson_commands(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        pid = f"lesson.confirm.{desk.candidate('a', LESSON)}"
        calls: list[tuple[str, dict[str, JsonValue]]] = [
            (CONFIRM, {"proposal_id": pid}), ("/v2/operator/lesson/list", {}), ("/v2/operator/lesson/show", {}),
        ]
        for path, body in calls:
            assert _code(partial(desk.ask, path, body, cred=desk.cred)) is ErrorCode.IDENTITY_MISMATCH


def test_an_approval_works_once(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.active("a", LESSON)
        pid = f"lesson.suspend.{lesson_id}"
        challenge = desk.challenge(pid)
        desk.sign(challenge, pid)
        desk.decide(f"lesson.reopen.{lesson_id}")
        assert _code(lambda: desk.sign(challenge, pid)) is ErrorCode.UNAUTHENTICATED
        assert desk.state(lesson_id) == "active"


def test_an_approval_is_only_good_for_its_decision_and_its_lesson(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        first, second = desk.candidate("a", LINUX), desk.candidate("b", WINDOWS)
        challenge = desk.challenge(f"lesson.confirm.{first}")
        for other in (f"lesson.revoke.{first}", f"lesson.confirm.{second}"):
            assert _code(partial(desk.sign, challenge, other)) is ErrorCode.REVISION_CONFLICT
        assert (desk.state(first), desk.state(second)) == ("candidate", "candidate")


@pytest.mark.parametrize(
    "proposal_id",
    [
        "lesson.confirm", "lesson.erase.{id}", "lesson.confirm.{id}.{id}", "lesson.supersede.{id}", "confirm.{id}",
        "lesson.conflicting.{id}", "lesson.narrow.{id}", "lesson.narrow.{id}.%%%", "lesson.narrow.{id}.e30",
        "lesson.supersede.{id}.{id}.{id}",
    ],
)
def test_a_malformed_request_is_refused(trusted_tmp: Path, proposal_id: str) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.candidate("a", LESSON)
        assert _code(lambda: desk.challenge(proposal_id.format(id=lesson_id))) is ErrorCode.INVALID_INPUT


def test_an_unknown_lesson_or_one_of_another_owner_is_not_found(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.candidate("a", LESSON)
        assert _code(lambda: desk.challenge("lesson.confirm.00000000-0000-7000-8000-0000000000aa")) is (
            ErrorCode.NOT_FOUND
        )
        with sqlite3.connect(desk.rt.root.store_db) as db:
            db.execute("UPDATE lessons SET owner_id = 'eve'")
        db.close()
        assert _code(lambda: desk.challenge(f"lesson.confirm.{lesson_id}")) is ErrorCode.NOT_FOUND
        assert desk.ask("/v2/operator/lesson/list", {})["lessons"] == []


# --- lessons that wait -----------------------------------------------------------------------------------------------


def _waiting(desk: Desk) -> tuple[str, str]:
    """An active lesson and a confirmed one that waits because the two may overlap."""
    first = desk.active("a", _text("first"))
    second = desk.candidate("b", _text("second"))
    done = desk.decide(f"lesson.confirm.{second}")
    assert done["lesson"]["state"] == "pending_conflict_check"
    assert [item["lesson_id"] for item in done["related"]] == [first]
    return first, second


def test_the_owner_says_two_lessons_do_not_conflict(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        first, second = _waiting(desk)
        shown = desk.challenge(f"lesson.not_conflicting.{second}")["proposal"]
        assert [(item["title"], item["content"]) for item in shown["related"]] == [("first", "text of first")]
        desk.decide(f"lesson.not_conflicting.{second}")
        assert (desk.state(first), desk.state(second)) == ("active", "active")


def test_long_lessons_in_the_way_never_make_the_answer_too_large_to_send(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lesson_decisions, "MAX_RELATED_TEXT_BYTES", 3_600)
    monkeypatch.setattr(lesson_decisions, "MAX_LISTED_LESSONS", 3)
    with _desk(trusted_tmp) as desk:
        for index in range(4):
            lesson_id = desk.candidate(str(index), {"title": f"t{index}", "content": f"{index}" * 1_000})
            desk.decide(f"lesson.confirm.{lesson_id}")
            if index:
                desk.decide(f"lesson.not_conflicting.{lesson_id}")
        last = desk.candidate("last", LESSON)
        shown = desk.decide(f"lesson.confirm.{last}")
        assert shown["related_total"] == 4
        assert [item["title"] for item in shown["related"]] == ["t0", "t1", "t2"]
        assert ["content" in item for item in shown["related"]] == [True, True, False]
        # The text left out is one command away, but nobody signs away a lesson that was not even named.
        assert desk.ask("/v2/operator/lesson/show", {"lesson_id": shown["related"][2]["lesson_id"]})
        assert _code(lambda: desk.challenge(f"lesson.not_conflicting.{last}")) is ErrorCode.INVALID_INPUT
        desk.decide(f"lesson.suspend.{shown['related'][0]['lesson_id']}")
        assert desk.decide(f"lesson.not_conflicting.{last}")["lesson"]["state"] == "active"


def test_the_largest_lessons_still_fit_in_one_answer() -> None:
    """Characters that JSON writes as six bytes, in every field, with as many lessons in the way as are shown."""
    hostile = "\x01" * 250
    many = tuple(f"{n}{hostile}" for n in range(64))
    basis = [
        Lesson(
            lesson_id=str(uuid.uuid4()), owner_id="dan", kind=LessonKind.WORLD, title=f"{index}{hostile}",
            content="c" if index else "\x01" * 43_000, conditions=LessonConditions(), state=LessonState.ACTIVE,
            revision=1, revision_epoch=0, evidence=(),
        )
        for index in range(lesson_decisions.MAX_LISTED_LESSONS + 1)
    ]
    last = replace(
        basis[0], lesson_id=str(uuid.uuid4()), content="\x01" * 65_500, state=LessonState.PENDING_CONFLICT_CHECK,
        conditions=LessonConditions(topics=many, other=many),
    )

    class Store:
        def transaction(self) -> AbstractContextManager[None]:
            return nullcontext()

        def tx_owned(self, _tx: object, _owner_id: str) -> OwnedLessons:
            return OwnedLessons((*basis, last), tuple(str(uuid.uuid4()) for _ in range(1000)))

        def serving_blocked(self) -> bool:
            return False

        def tx_serving_facts(self, _tx: object, _owner_id: str) -> ServingFacts:
            return ServingFacts({}, frozenset())

        def tx_handout_counts(self, _tx: object, _owner_id: str) -> dict[str, int]:
            return {}

    class Policy:
        def revoked_with_text(self, _owner_id: str, _text_key: str) -> tuple[LessonRef, ...]:
            return ()

    decisions = LessonDecisions(cast(Any, Store()), cast(Any, Policy()), FakeClock(dt.datetime.now(dt.UTC)))
    answer = decisions.show_lesson("dan", last.lesson_id)
    assert answer["related_total"] == len(basis)
    damaged = cast(list[JsonValue], answer["damaged"])
    assert (len(damaged), answer["damaged_total"]) == (lesson_decisions.MAX_LISTED_LESSONS, 1000)
    assert 800_000 < len(canonical_json(answer)) < MAX_WIRE_BODY_BYTES - 65_536


def test_a_lesson_that_became_active_after_the_challenge_is_not_covered_by_it(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        _first, second = _waiting(desk)
        third = desk.candidate("c", _text("third"))
        desk.decide(f"lesson.confirm.{third}")
        pid = f"lesson.not_conflicting.{second}"
        challenge = desk.challenge(pid)
        desk.decide(f"lesson.not_conflicting.{third}")
        assert _code(lambda: desk.sign(challenge, pid)) is ErrorCode.REVISION_CONFLICT
        assert desk.state(second) == "pending_conflict_check"


def test_a_conflict_is_recorded_and_can_be_reopened(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        first, second = _waiting(desk)
        assert desk.decide(f"lesson.conflicting.{second}.{first}")["lesson"]["state"] == "conflicted"
        desk.restart()
        assert (desk.state(first), desk.state(second)) == ("active", "conflicted")
        assert desk.decide(f"lesson.reopen.{second}")["lesson"]["state"] == "pending_conflict_check"


def test_a_new_lesson_replaces_the_one_that_held_it_back(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        first, second = _waiting(desk)
        assert desk.decide(f"lesson.supersede.{first}.{second}")["outcome"] == {"state": "superseded"}
        desk.restart()
        old = desk.read(first)
        assert old.state is LessonState.SUPERSEDED and old.replaced_by == desk.read(second).ref
        assert desk.decide(f"lesson.not_conflicting.{second}")["lesson"]["state"] == "active"


@pytest.mark.parametrize("decision", ["suspend", "revoke"])
def test_a_decision_changes_only_the_lesson_it_names(trusted_tmp: Path, decision: str) -> None:
    with _desk(trusted_tmp) as desk:
        first, second = _waiting(desk)
        desk.decide(f"lesson.{decision}.{first}")
        # Nothing holds the second one any more, but its own approval is still needed, and still possible.
        assert desk.state(second) == "pending_conflict_check"
        assert desk.ask("/v2/operator/lesson/show", {"lesson_id": second})["related"] == []
        assert desk.decide(f"lesson.not_conflicting.{second}")["lesson"]["state"] == "active"


@pytest.mark.parametrize("change", ["obstacle_gone", "obstacle_new"])
def test_an_approval_covers_the_outcome_the_owner_saw(trusted_tmp: Path, change: str) -> None:
    with _desk(trusted_tmp) as desk:
        first = desk.active("a", _text("first"))
        if change == "obstacle_new":
            desk.decide(f"lesson.suspend.{first}")
        second = desk.candidate("b", _text("second"))
        pid = f"lesson.confirm.{second}"
        challenge = desk.challenge(pid)
        desk.decide(f"lesson.suspend.{first}" if change == "obstacle_gone" else f"lesson.reopen.{first}")
        assert _code(lambda: desk.sign(challenge, pid)) is ErrorCode.REVISION_CONFLICT
        assert desk.state(second) == "candidate"


def test_an_approval_covers_the_state_of_every_lesson_it_showed(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        first = desk.active("a", LINUX)
        desk.decide(f"lesson.suspend.{first}")
        second = desk.candidate("b", {**LINUX, "os_families": ["windows"]})
        desk.decide(f"lesson.confirm.{second}")
        pid = f"lesson.not_conflicting.{second}"
        challenge = desk.challenge(pid)
        assert [item["state"] for item in challenge["proposal"]["related"]] == ["suspended"]
        desk.decide(f"lesson.revoke.{first}")
        assert _code(lambda: desk.sign(challenge, pid)) is ErrorCode.REVISION_CONFLICT
        assert desk.state(second) == "pending_conflict_check"


def test_a_replacement_that_became_conflicted_needs_a_new_approval(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        first, second = _waiting(desk)
        pid = f"lesson.supersede.{first}.{second}"
        challenge = desk.challenge(pid)
        desk.decide(f"lesson.conflicting.{second}.{first}")
        assert _code(lambda: desk.sign(challenge, pid)) is ErrorCode.REVISION_CONFLICT
        assert desk.state(first) == "active"


@pytest.mark.parametrize("decision", ["suspend", "revoke"])
@pytest.mark.parametrize("restored", [False, True])
def test_another_declared_kind_does_not_hide_that_the_text_was_withdrawn(
    trusted_tmp: Path, decision: str, restored: bool
) -> None:
    with _desk(trusted_tmp) as desk:
        store_backup, _policy_backup = _backups(desk)
        first = desk.active("a", LESSON)
        desk.decide(f"lesson.{decision}.{first}")
        if restored and decision == "revoke":
            desk.restore(store_backup)
        again = desk.candidate("again", {**LESSON, "kind": "strategy"})
        assert again != first
        done = desk.decide(f"lesson.confirm.{again}")
        assert done["lesson"]["state"] == "pending_conflict_check"
        assert [item["lesson_id"] for item in done["related"]] == [first]


def test_narrowing_makes_a_new_revision_that_no_longer_overlaps(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.active("a", LINUX)
        second = desk.candidate("b", _text("second"))
        assert desk.decide(f"lesson.confirm.{second}")["lesson"]["state"] == "pending_conflict_check"
        before = desk.read(second)
        done = desk.decide(narrow_request(second, {"os_families": ["windows"]}))
        assert done["lesson"]["state"] == "active"
        desk.restart()
        after = desk.read(second)
        assert after.revision == before.revision + 1 and after.ref.digest != before.ref.digest
        assert after.conditions.to_dict()["os_families"] == ["windows"]
        assert (after.title, after.content, after.state) == (before.title, before.content, LessonState.ACTIVE)


@pytest.mark.parametrize("twin", ["candidate", "revoked", "erased"])
def test_narrowing_never_makes_a_second_lesson_with_the_same_text_and_conditions(
    trusted_tmp: Path, twin: str
) -> None:
    with _desk(trusted_tmp) as desk:
        desk.active("a", WINDOWS)
        broad = desk.candidate("b", {"title": LINUX["title"], "content": LINUX["content"]})
        assert desk.decide(f"lesson.confirm.{broad}")["lesson"]["state"] == "pending_conflict_check"
        pid = narrow_request(broad, {"os_families": ["linux"]})
        challenge = desk.challenge(pid)
        other = desk.candidate("c", LINUX)
        assert other != broad
        if twin == "revoked":
            desk.decide(f"lesson.revoke.{other}")
        elif twin == "erased":
            desk.rt.policy.record_intent(IntentKind.TOMBSTONE, {"holder_kind": "lesson", "holder_id": other})
            desk.rt.store.reconcile_policy()
        before = desk.rows("SELECT lesson_id, duplicate_key FROM lessons ORDER BY lesson_id")
        assert _code(lambda: desk.sign(challenge, pid)) is ErrorCode.INVALID_INPUT
        assert _code(lambda: desk.challenge(pid)) is ErrorCode.INVALID_INPUT
        assert desk.rows("SELECT lesson_id, duplicate_key FROM lessons ORDER BY lesson_id") == before


def test_an_outdated_approval_to_narrow_writes_no_text(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        _first, second = _waiting(desk)
        pid = narrow_request(second, {"topics": ["storage"]})
        challenge = desk.challenge(pid)
        desk.decide(f"lesson.suspend.{_first}")
        before = sorted(desk.rt.store.root.cas_dir.rglob("*"))
        assert _code(lambda: desk.sign(challenge, pid)) is ErrorCode.REVISION_CONFLICT
        assert sorted(desk.rt.store.root.cas_dir.rglob("*")) == before


def test_narrowing_does_not_write_quarantined_text_again(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.active("a", WINDOWS)
        broad = desk.candidate("b", {"title": LINUX["title"], "content": LINUX["content"]})
        desk.decide(f"lesson.confirm.{broad}")
        pid = narrow_request(broad, {"os_families": ["linux"]})
        challenge = desk.challenge(pid)
        old = desk.read(broad)
        body = replace(old, conditions=replace(old.conditions, os_families=(OsFamily.LINUX,))).body_digest
        desk.rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": body})
        desk.rt.store.reconcile_policy()
        assert _code(lambda: desk.sign(challenge, pid)) is ErrorCode.INVALID_INPUT
        assert _code(lambda: desk.challenge(pid)) is ErrorCode.INVALID_INPUT
        assert not blob_path(desk.rt.store.root.cas_dir, body).exists()
        assert desk.state(broad) == "pending_conflict_check"


def test_a_decision_the_state_does_not_allow_spends_no_approval(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.candidate("a", LESSON)
        assert _code(lambda: desk.challenge(f"lesson.suspend.{lesson_id}")) is ErrorCode.INVALID_INPUT
        assert desk.ask("/v2/operator/lesson/show", {"lesson_id": lesson_id})["lesson"]["decisions"] == [
            "confirm", "revoke",
        ]


# --- revoke ----------------------------------------------------------------------------------------------------------


def test_a_revoked_lesson_is_final_and_a_new_copy_does_not_revive_it(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.active("a", LESSON)
        assert desk.decide(f"lesson.revoke.{lesson_id}")["lesson"]["state"] == "revoked"
        assert desk.candidate("again", LESSON) == lesson_id
        assert desk.state(lesson_id) == "revoked"
        for decision in ("confirm", "reopen", "suspend", "revoke"):
            assert _code(partial(desk.challenge, f"lesson.{decision}.{lesson_id}")) is ErrorCode.INVALID_INPUT


def _backups(desk: Desk) -> tuple[Path, Path]:
    now = desk.clock.now()
    return (
        create_store_backup(desk.rt.store, desk.os, now),
        create_policy_backup(desk.rt.policy, desk.os, now),
    )


@pytest.mark.parametrize("which", ["store", "policy", "both"])
def test_a_revocation_survives_a_restore(trusted_tmp: Path, which: str) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.active("a", LESSON)
        store_backup, policy_backup = _backups(desk)
        desk.decide(f"lesson.revoke.{lesson_id}")
        if which != "store":
            desk.restore_policy(policy_backup)
        if which != "policy":
            desk.restore(store_backup)
        assert desk.state(lesson_id) == "revoked"
        assert desk.candidate("again", LESSON) == lesson_id, "an identical proposal still joins the revoked lesson"
        assert desk.state(lesson_id) == "revoked"
        listed = desk.ask("/v2/operator/lesson/list", {"state": "revoked"})["lessons"]
        assert [item["lesson_id"] for item in listed] == [lesson_id]


@pytest.mark.parametrize(("damage", "disaster"), [("corrupt", True), ("lost", True), ("lost", False)])
def test_a_revocation_survives_the_loss_of_the_policy_store(trusted_tmp: Path, damage: str, disaster: bool) -> None:
    with _desk(trusted_tmp) as desk:
        kept = desk.active("a", LINUX)
        empty_backup, _ = _backups(desk)
        lesson_id = desk.active("b", WINDOWS)
        store_backup, policy_backup = _backups(desk)
        desk.decide(f"lesson.revoke.{lesson_id}")
        desk.lose_policy(damage)
        desk.restore_policy(policy_backup, disaster=disaster)
        assert desk.state(lesson_id) == "revoked"
        desk.restore(store_backup)
        assert (desk.state(kept), desk.state(lesson_id)) == ("active", "revoked")
        desk.restore(empty_backup)
        again = desk.candidate("again", {**WINDOWS, "conditions": ["elsewhere"]})
        related = desk.decide(f"lesson.confirm.{again}")["related"]
        assert lesson_id in [item["lesson_id"] for item in related], "the claim is remembered too"


def test_no_lesson_becomes_active_while_a_restored_policy_store_is_locked(trusted_tmp: Path) -> None:
    """The restored policy store may have lost revocations, so the comparison with revoked claims is not complete."""
    with _desk(trusted_tmp) as desk:
        kept, waiting = desk.active("a", LINUX), desk.candidate("b", WINDOWS)
        _store_backup, policy_backup = _backups(desk)
        asked = desk.challenge(f"lesson.confirm.{waiting}")
        desk.lose_policy("corrupt")
        desk.restore_policy(policy_backup, disaster=True)
        request = f"lesson.confirm.{waiting}"
        for attempt in (
            lambda: desk.ask("/v2/operator/lesson/show", {"proposal_id": request}),
            lambda: desk.challenge(request),
            lambda: desk.sign(asked, request),
        ):
            assert _code(attempt) is ErrorCode.POLICY_UNAVAILABLE
        assert desk.state(waiting) == "candidate"
        assert desk.decide(f"lesson.suspend.{kept}")["lesson"]["state"] == "suspended", "withdrawing stays possible"
        assert desk.decide(f"lesson.revoke.{kept}")["lesson"]["state"] == "revoked"
        assert desk.decide(f"lesson.revoke.{waiting}")["lesson"]["state"] == "revoked"


@pytest.mark.parametrize("how", ["not_conflicting", "narrow", "reopen"])
def test_every_way_to_activate_is_refused_while_locked_and_spends_no_approval(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    with _desk(trusted_tmp) as desk:
        if how == "reopen":
            subject = desk.active("a", LINUX)
            desk.decide(f"lesson.suspend.{subject}")
        else:
            other, subject = _waiting(desk)
            if how == "narrow":
                desk.decide(f"lesson.suspend.{other}")
        request = narrow_request(subject, {"os_families": ["macos"]}) if how == "narrow" else f"lesson.{how}.{subject}"
        asked = desk.challenge(request)
        with monkeypatch.context() as locked:
            locked.setattr(type(desk.rt.policy), "is_skill_serving_blocked_by_dr_lock", lambda *_a: True)
            assert _code(lambda: desk.sign(asked, request)) is ErrorCode.POLICY_UNAVAILABLE
        assert desk.sign(asked, request)["lesson"]["state"] == "active", "a refused approval was not spent"


def test_a_claim_revoked_after_the_backup_still_waits_for_the_owner(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        store_backup, _policy_backup = _backups(desk)
        revoked = desk.active("a", LESSON)
        desk.decide(f"lesson.revoke.{revoked}")
        desk.restore(store_backup)
        again = desk.candidate("again", {**LESSON, "conditions": ["somewhere else"]})
        assert again != revoked
        done = desk.decide(f"lesson.confirm.{again}")
        assert done["lesson"]["state"] == "pending_conflict_check"
        assert [(item["lesson_id"], item["state"]) for item in done["related"]] == [(revoked, "revoked")]
        assert desk.decide(f"lesson.not_conflicting.{again}")["lesson"]["state"] == "active"


def test_a_crash_after_the_policy_write_still_leaves_the_lesson_revoked(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id, confirmed = desk.active("a", LINUX), desk.candidate("b", WINDOWS)

        with monkeypatch.context() as patch:
            patch.setattr(LessonStore, "tx_apply", _fail)
            assert _code(lambda: desk.decide(f"lesson.revoke.{lesson_id}")) is ErrorCode.IO_ERROR
            assert _code(lambda: desk.decide(f"lesson.confirm.{confirmed}")) is ErrorCode.IO_ERROR
        desk.restart()
        assert desk.state(lesson_id) == "revoked"
        assert desk.state(confirmed) == "candidate"
        assert desk.decide(f"lesson.confirm.{confirmed}")["lesson"]["state"] == "active", "the owner can ask again"


def _interrupted_revoke(desk: Desk, monkeypatch: pytest.MonkeyPatch, lesson_id: str) -> None:
    """The process dies after the policy store recorded the revocation and before the main store did."""
    with monkeypatch.context() as patch:
        patch.setattr(LessonStore, "tx_apply", _fail)
        assert _code(lambda: desk.decide(f"lesson.revoke.{lesson_id}")) is ErrorCode.IO_ERROR


def _steps(desk: Desk, lesson_id: str) -> list[dict[str, Any]]:
    metas = [json.loads(meta) for (meta,) in desk.rows(
        "SELECT meta FROM ledger WHERE kind = 'lesson.step' ORDER BY sequence"
    )]
    return [meta for meta in metas if meta["lesson_id"] == lesson_id]


def _row_state(desk: Desk, lesson_id: str) -> object:
    [(state,)] = desk.rows(f"SELECT state FROM lessons WHERE lesson_id = '{lesson_id}'")
    return state


def _damage(desk: Desk, lesson_id: str, how: str = "missing") -> None:
    [(body,)] = desk.rows(f"SELECT body_digest FROM lessons WHERE lesson_id = '{lesson_id}'")
    path = blob_path(desk.rt.store.root.cas_dir, str(body))
    path.chmod(0o600)
    path.unlink()
    if how == "changed":
        path.write_bytes(b"{}")
        path.chmod(0o600)


@pytest.mark.parametrize("text", ["intact", "damaged", "erased"])
def test_an_interrupted_revocation_is_finished_at_the_next_start(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    """So the main store can give it back when the policy store is lost later."""
    with _desk(trusted_tmp) as desk:
        lesson_id, other = desk.active("a", LINUX), desk.active("b", WINDOWS)
        _store_backup, policy_backup = _backups(desk)
        _interrupted_revoke(desk, monkeypatch, lesson_id)
        assert _row_state(desk, lesson_id) == "active"
        if text == "damaged":
            _damage(desk, lesson_id)
        elif text == "erased":
            desk.rt.policy.record_intent(IntentKind.TOMBSTONE, {"holder_kind": "lesson", "holder_id": lesson_id})
        desk.restart()
        assert (_row_state(desk, lesson_id), _row_state(desk, other)) == ("revoked", "active")
        last = _steps(desk, lesson_id)[-1]
        assert (last["from_state"], last["to_state"], last["actor"]) == ("active", "revoked", "policy")
        assert "approval_id" not in last
        count = len(_steps(desk, lesson_id))
        desk.restart()
        assert len(_steps(desk, lesson_id)) == count, "it is finished once"
        desk.lose_policy("lost")
        desk.restore_policy(policy_backup)
        assert desk.rt.policy.is_lesson_revoked(lesson_id)
        assert not desk.rt.policy.is_lesson_revoked(other)


@pytest.mark.parametrize("how", ["policy", "main"])
def test_one_unreadable_revocation_never_stops_the_brain_from_opening(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    with _desk(trusted_tmp) as desk:
        bad, good = desk.active("a", LINUX), desk.active("b", WINDOWS)
        store_backup, policy_backup = _backups(desk)
        _interrupted_revoke(desk, monkeypatch, good)
        if how == "policy":  # the restore below copies the bad row from the main store
            desk.decide(f"lesson.revoke.{bad}")
            with desk.rt.store.transaction() as txn:
                txn.db.execute("UPDATE lessons SET digest = 'broken' WHERE lesson_id = ?", (bad,))
            desk.restart()
            desk.lose_policy("lost")
            desk.restore_policy(policy_backup)
            desk.restore(store_backup)
            assert _row_state(desk, bad) == "revoked"
        else:
            _interrupted_revoke(desk, monkeypatch, bad)
            with desk.rt.store.transaction() as txn:
                txn.db.execute("UPDATE lessons SET digest = 'broken' WHERE lesson_id = ?", (bad,))
            desk.restart()
            assert _row_state(desk, bad) == "active", "left alone, and never readable again"
        assert _row_state(desk, good) == "revoked"


@pytest.mark.parametrize("damage", [
    "UPDATE lessons SET state = 'bogus' WHERE lesson_id = ?",
    "UPDATE lessons SET state = CAST(X'FF' AS TEXT) WHERE lesson_id = ?",
    "UPDATE lesson_revocations SET text_key = CAST(X'FF' AS TEXT) WHERE lesson_id = ?",
])
def test_a_damaged_database_row_never_stops_the_brain_from_opening(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    with _desk(trusted_tmp) as desk:
        bad, good = desk.active("a", LINUX), desk.active("b", WINDOWS)
        _interrupted_revoke(desk, monkeypatch, bad)
        _interrupted_revoke(desk, monkeypatch, good)
        in_policy = "lesson_revocations" in damage
        root = desk.rt.store.root
        desk.rt.close()
        with contextlib.closing(sqlite3.connect(root.policy_db if in_policy else root.store_db)) as db, db:
            db.execute("PRAGMA ignore_check_constraints = ON")
            assert db.execute(damage, (bad,)).rowcount == 1
        desk.rt = reopen_kernel_job_runtime(desk.data, desk.store_id, desk.os)
        desk._bind()
        assert _row_state(desk, good) == ("active" if in_policy else "revoked"), "the other rows are finished"
        assert desk.rt.policy.is_lesson_revoked(bad) and desk.rt.policy.is_lesson_revoked(good)


def test_a_revocation_that_cannot_be_written_is_left_whole_for_the_next_start(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.active("a", LINUX)
        _interrupted_revoke(desk, monkeypatch, lesson_id)
        with monkeypatch.context() as patch:
            patch.setattr("superbrain.storage.lessons._append_step", _fail)
            desk.restart()
            assert _row_state(desk, lesson_id) == "active", "never the state without its step in the ledger"
        desk.restart()
        assert _row_state(desk, lesson_id) == "revoked"


def test_opening_a_store_without_the_service_finishes_the_revocation_too(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.active("a", LINUX)
        _interrupted_revoke(desk, monkeypatch, lesson_id)
        desk.rt.close()
        desk.rt = open_kernel_job_runtime(desk.data, desk.os, use_template=False)
        assert _row_state(desk, lesson_id) == "revoked"


def test_the_recorded_step_names_the_revision_this_store_holds(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        _first, second = _waiting(desk)
        store_backup, _policy = _backups(desk)
        desk.decide(narrow_request(second, {"os_families": ["macos"]}))
        desk.decide(f"lesson.revoke.{second}")
        desk.restore(store_backup)
        [(epoch, revision, digest)] = desk.rows(
            f"SELECT revision_epoch, revision, digest FROM lessons WHERE lesson_id = '{second}'"
        )
        step = _steps(desk, second)[-1]
        assert (step["actor"], step["revision_epoch"], step["revision"], step["digest"]) == (
            "policy", epoch, revision, digest)


def test_a_restored_older_main_store_learns_the_revocation_again(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.active("a", LESSON)
        store_backup, policy_backup = _backups(desk)
        desk.decide(f"lesson.revoke.{lesson_id}")
        desk.restore(store_backup)
        assert _row_state(desk, lesson_id) == "revoked"
        desk.lose_policy("corrupt")
        desk.restore_policy(policy_backup, disaster=True)
        assert desk.state(lesson_id) == "revoked"


def test_a_restored_main_store_in_which_the_revoked_lesson_was_replaced(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        first, second = _waiting(desk)
        before, _policy = _backups(desk)
        desk.decide(f"lesson.not_conflicting.{second}")
        desk.decide(f"lesson.supersede.{first}.{second}")
        desk.clock.advance(dt.timedelta(seconds=5))
        replaced, _policy = _backups(desk)
        desk.restore(before)
        assert desk.state(first) == "active"
        desk.decide(f"lesson.revoke.{first}")
        desk.restore(replaced)
        assert (_row_state(desk, first), desk.state(first), desk.state(second)) == ("revoked", "revoked", "active")
        assert desk.ask("/v2/operator/lesson/list", {})["damaged"] == []


def test_the_running_service_restores_an_older_main_store_with_the_revocation(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.active("a", LESSON)
        store_backup, _policy_backup = _backups(desk)
        desk.decide(f"lesson.revoke.{lesson_id}")

        def rebind(_handler: object, rt: Runtime) -> MagicMock:
            desk.rt = rt
            return MagicMock()

        monkeypatch.setattr(DaemonRestoreHandler, "_rebind_live", rebind)
        handler = DaemonRestoreHandler(
            session=MagicMock(rt=desk.rt), adapters=desk.os, clock=desk.clock, executor=None,
            composite_domain=MagicMock(), instance_id="inst", operator=MagicMock(),
        )
        desk.clock.advance(dt.timedelta(seconds=5))
        handler._execute_store_restore(desk.rt, store_backup, desk.clock.now())
        assert _row_state(desk, lesson_id) == "revoked"


def test_finishing_a_revocation_remembers_the_claim_of_an_old_row(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rows written before store v16 have no ``text_key``, and recovery only takes rows that have one."""
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.active("a", LESSON)
        [(key,)] = desk.rows("SELECT text_key FROM lessons")
        with desk.rt.store.transaction() as txn:
            txn.db.execute("UPDATE lessons SET text_key = NULL")
        _interrupted_revoke(desk, monkeypatch, lesson_id)
        desk.restart()
        assert desk.rows("SELECT state, text_key FROM lessons") == [("revoked", key)]


# --- one damaged lesson ----------------------------------------------------------------------------------------------


MACOS: dict[str, JsonValue] = {"title": "Mac only", "content": "Use F_FULLFSYNC.", "os_families": ["macos"]}


@pytest.mark.parametrize("how", ["missing", "changed"])
def test_a_damaged_lesson_is_named_and_does_not_block_the_others(trusted_tmp: Path, how: str) -> None:
    with _desk(trusted_tmp) as desk:
        damaged, active, other = desk.active("a", LINUX), desk.active("b", WINDOWS), desk.active("c", MACOS)
        _damage(desk, damaged, how)
        for body in cast(list[dict[str, JsonValue]], [{}, {"state": "active"}]):
            listed = desk.ask("/v2/operator/lesson/list", body)
            assert sorted(item["lesson_id"] for item in listed["lessons"]) == sorted([active, other])
            assert (listed["damaged"], listed["damaged_total"]) == ([damaged], 1)
        shown = desk.ask("/v2/operator/lesson/show", {"lesson_id": active})
        assert (shown["lesson"]["lesson_id"], shown["damaged"]) == (active, [damaged])
        assert desk.decide(f"lesson.suspend.{other}")["lesson"]["state"] == "suspended"
        assert desk.decide(f"lesson.revoke.{active}")["lesson"]["state"] == "revoked"


def test_no_lesson_becomes_active_while_one_cannot_be_compared(trusted_tmp: Path) -> None:
    """Otherwise it could be in force next to a lesson that contradicts it, and nothing would look again."""
    with _desk(trusted_tmp) as desk:
        damaged, suspended = desk.active("x", LINUX), desk.active("y", WINDOWS)
        desk.decide(f"lesson.suspend.{suspended}")
        waiting = desk.candidate("w", _text("anywhere"))
        desk.decide(f"lesson.confirm.{waiting}")
        fresh = desk.candidate("z", MACOS)
        narrowed = narrow_request(waiting, {"os_families": ["macos"]})
        requests = [
            f"lesson.confirm.{fresh}", f"lesson.reopen.{suspended}", f"lesson.not_conflicting.{waiting}", narrowed,
        ]
        challenges = {request: desk.challenge(request) for request in requests}
        assert {item["proposal"]["outcome"]["state"] for item in challenges.values()} == {"active"}
        [(body,)] = desk.rows(f"SELECT body_digest FROM lessons WHERE lesson_id = '{damaged}'")
        path = blob_path(desk.rt.store.root.cas_dir, str(body))
        text = path.read_bytes()
        _damage(desk, damaged)
        states = desk.rows("SELECT lesson_id, state, revision FROM lessons ORDER BY lesson_id")
        for request in requests:
            assert _code(partial(desk.sign, challenges[request], request)) is ErrorCode.INTEGRITY_FAILURE
            assert _code(partial(desk.challenge, request)) is ErrorCode.INTEGRITY_FAILURE
        assert desk.rows("SELECT lesson_id, state, revision FROM lessons ORDER BY lesson_id") == states
        path.write_bytes(text)
        path.chmod(0o600)
        done = desk.sign(challenges[requests[0]], requests[0])
        assert done["lesson"]["state"] == "active", "a refused approval was not spent"


@pytest.mark.parametrize("column", [
    "evidence_json = '['", "state = 'bogus'", "digest = 'broken'", "body_digest = 'broken'",
    f"body_digest = 'sha256:{'0' * 64}'",
])
def test_a_damaged_database_row_stops_the_lesson_commands(trusted_tmp: Path, column: str) -> None:
    """Never taken for erased text or left out: the lesson may contradict the one that would become active."""
    with _desk(trusted_tmp) as desk:
        broken, fresh = desk.active("a", LINUX), desk.candidate("b", {**LINUX, "content": "Never use fsync."})
        request = f"lesson.confirm.{fresh}"
        challenge = desk.challenge(request)
        with desk.rt.store.transaction() as txn:
            txn.db.execute("PRAGMA ignore_check_constraints = ON")
            txn.db.execute(f"UPDATE lessons SET {column} WHERE lesson_id = ?", (broken,))
        for call in (
            partial(desk.ask, "/v2/operator/lesson/list", {}),
            partial(desk.challenge, request),
            partial(desk.sign, challenge, request),
        ):
            assert _code(call) is ErrorCode.INTEGRITY_FAILURE
        assert _row_state(desk, fresh) == "candidate"


def test_a_damaged_lesson_that_was_revoked_holds_nothing_back(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        revoked = desk.active("a", LINUX)
        desk.decide(f"lesson.revoke.{revoked}")
        _damage(desk, revoked)
        assert desk.ask("/v2/operator/lesson/list", {})["damaged"] == []
        assert desk.active("b", WINDOWS)


def test_naming_the_damaged_lesson_says_that_it_is_damaged(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        damaged, active = desk.active("a", LINUX), desk.active("b", WINDOWS)
        _damage(desk, damaged)
        for call in (
            partial(desk.ask, "/v2/operator/lesson/show", {"lesson_id": damaged}),
            partial(desk.challenge, f"lesson.revoke.{damaged}"),
            partial(desk.challenge, f"lesson.supersede.{active}.{damaged}"),
            partial(desk.ask, "/v2/operator/lesson/list", {"after": damaged}),
        ):
            assert _code(call) is ErrorCode.INTEGRITY_FAILURE


@pytest.mark.parametrize("code", [
    ErrorCode.STORE_BUSY, ErrorCode.IO_ERROR, ErrorCode.INSECURE_PERMISSIONS, ErrorCode.UNSAFE_PATH,
])
def test_a_failure_to_read_is_not_taken_for_damage(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, code: ErrorCode
) -> None:
    """It may be about the whole store, or over in a moment."""
    def fail(*_args: object, **_kwargs: object) -> None:
        raise BrainError(code, "not now")

    with _desk(trusted_tmp) as desk:
        desk.candidate("a", LINUX)
        monkeypatch.setattr("superbrain.storage.ledger.Txn.read_held_blob", fail)
        assert _code(lambda: desk.ask("/v2/operator/lesson/list", {})) is code


# --- looking ---------------------------------------------------------------------------------------------------------


def test_the_list_filters_by_state_and_show_returns_one_lesson(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        first, second = _waiting(desk)
        everything = desk.ask("/v2/operator/lesson/list", {})
        assert {item["lesson_id"] for item in everything["lessons"]} == {first, second}
        assert everything["total"] == 2
        waiting = desk.ask("/v2/operator/lesson/list", {"state": "pending_conflict_check"})["lessons"]
        assert [(item["lesson_id"], item["title"]) for item in waiting] == [(second, "second")]
        shown = desk.ask("/v2/operator/lesson/show", {"lesson_id": second})
        assert shown["lesson"]["content"] == "text of second"
        assert [item["lesson_id"] for item in shown["related"]] == [first]
        assert _code(lambda: desk.ask("/v2/operator/lesson/list", {"state": "lost"})) is ErrorCode.INVALID_INPUT


def test_the_list_continues_after_a_lesson(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lesson_decisions, "MAX_LISTED_LESSONS", 2)
    with _desk(trusted_tmp) as desk:
        ids = [desk.candidate(str(index), _text(f"t{index}")) for index in range(5)]
        seen: list[str] = []
        body: dict[str, JsonValue] = {}
        for _ in range(3):
            page = desk.ask("/v2/operator/lesson/list", body)
            assert page["total"] == 5
            seen += [item["lesson_id"] for item in page["lessons"]]
            body = {"after": seen[-1]}
        assert sorted(seen) == sorted(ids) and len(seen) == 5
        assert _code(lambda: desk.ask("/v2/operator/lesson/list", {"after": "unknown"})) is ErrorCode.NOT_FOUND


@pytest.mark.parametrize("mark", ["\x7f", "\x9b", "\u200b", "\u202e", "\u2028", "\ufeff"])
def test_the_command_line_shows_characters_that_could_hide_text(
    capfd: pytest.CaptureFixture[str], mark: str
) -> None:
    lesson_entry._print({"content": f"Sửa{mark}lỗi"})
    out = capfd.readouterr().out
    assert mark not in out and "Sửa" in out
    assert json.loads(out) == {"content": f"Sửa{mark}lỗi"}


def test_the_review_page_shows_characters_that_could_hide_text() -> None:
    assert "visible(JSON.stringify(data.subject_summary || {}, null, 2))" in REVIEW_JS
    page = render_review_html({"reason": "safe\u202eevil"}, default_action="lesson_confirm")
    assert "\u202e" not in page and "safe\\u202eevil" in page


def test_letters_marks_and_symbols_that_draw_nothing_are_shown_too() -> None:
    """Default_Ignorable_Code_Point of Unicode outside the control and format categories, and the blank symbols."""
    ranges = [(0x34F, 0x34F), (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180F), (0x2800, 0x2800)]
    ranges += [(0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFFA0, 0xFFA0), (0x13441, 0x13442), (0x16FE4, 0x16FE4)]
    ranges += [(0x1D159, 0x1D159), (0xE0100, 0xE01EF)]
    marks = [chr(code) for low, high in ranges for code in range(low, high + 1)]
    assert [hex(ord(mark)) for mark in marks if mark in visible_text(mark)] == []
    assert all(json.loads(f'"{visible_text(mark)}"') == mark for mark in marks)
    page = re.search(r"text\.replace\(/\[(.*?)\]/gu", REVIEW_JS)
    assert page is not None
    drawn_by_page = re.sub(r"\\p\{\w+\}", "", page[1])
    shown = re.compile("[" + re.sub(r"\\u\{(\w+)\}", lambda code: chr(int(code[1], 16)), drawn_by_page) + "]")
    named = {mark for mark in marks if unicodedata.category(mark) not in {"Cc", "Cf", "Zl", "Zp", "Co", "Cs", "Cn"}}
    assert [hex(ord(mark)) for mark in sorted(named) if not shown.match(mark)] == []
    assert visible_text("Sửa lỗi 日本語 한국어 ไทย हिन्दी 🙂") == "Sửa lỗi 日本語 한국어 ไทย हिन्दी 🙂"


def test_erased_text_is_neither_listed_nor_decided_on(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.candidate("a", LESSON)
        desk.rt.policy.record_intent(IntentKind.TOMBSTONE, {"holder_kind": "lesson", "holder_id": lesson_id})
        desk.rt.store.reconcile_policy()
        assert desk.ask("/v2/operator/lesson/list", {})["lessons"] == []
        assert _code(lambda: desk.challenge(f"lesson.confirm.{lesson_id}")) is ErrorCode.NOT_FOUND


@pytest.mark.parametrize("kind", [IntentKind.TOMBSTONE, IntentKind.QUARANTINE])
def test_text_blocked_by_the_policy_store_is_not_damage_before_the_main_store_follows(
    trusted_tmp: Path, kind: IntentKind
) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.active("a", LINUX)
        [(body,)] = desk.rows("SELECT body_digest FROM lessons")
        holder: dict[str, JsonValue] = {"holder_kind": "lesson", "holder_id": lesson_id}
        desk.rt.policy.record_intent(kind, holder if kind is IntentKind.TOMBSTONE else {"digest": body})
        listed = desk.ask("/v2/operator/lesson/list", {})
        assert (listed["lessons"], listed["damaged"]) == ([], [])
        assert desk.active("b", WINDOWS)


# --- the owner's commands --------------------------------------------------------------------------------------------


class _Client:
    """The loopback client without the socket: the same paths and bodies reach the same service."""

    def __init__(self, desk: Desk) -> None:
        self._desk = desk

    def call(self, path: str, body: Mapping[str, object]) -> dict[str, JsonValue]:
        return {"ok": True, "data": self._desk.ask(path, json.loads(json.dumps(body)))}


def test_the_owner_decides_with_a_passkey_on_the_review_page(trusted_tmp: Path) -> None:
    passkey = _SyntheticPasskey()
    origin = "http://localhost:4321"
    with _desk(trusted_tmp, passkey.enrollment) as desk:
        lesson_id = desk.candidate("a", LINUX)
        session = open_review_session(DaemonReviewBackend(_Client(desk)), f"lesson.confirm.{lesson_id}")
        session.bind_origin(origin)
        state: dict[str, Any] = session.render_state()
        summary = state["subject_summary"]
        assert summary["lesson"]["content"] == LINUX["content"] and summary["outcome"]["state"] == "active"
        challenge = ApprovalMessage.from_dict(state["challenge"])
        response = passkey.sign_assertion(challenge.canonical_bytes(), origin=origin)
        session.submit_passkey(
            action=session.default_action, signer_id=desk.signer.signer_id,
            challenge_message=state["challenge"], response_json=response,
        )
        assert desk.state(lesson_id) == "active"


def test_the_review_page_of_a_lesson_offers_only_that_decision(trusted_tmp: Path) -> None:
    page = render_review_html({"proposal_id": "lesson.revoke.x", "reason": "<b>"}, default_action="lesson_confirm")
    assert page.count("<option") == 1 and 'value="lesson_confirm" selected' in page and "<b>" not in page


def _brain(desk: Desk, monkeypatch: pytest.MonkeyPatch, *args: str) -> int:
    monkeypatch.setattr(lesson_entry, "load_operator_client", lambda path, os_=None: _Client(desk))
    return lesson_entry.main(["lesson", *args, "--profile", str(desk.base / "profile.json")])


def test_the_owner_decides_from_the_command_line_with_a_signed_file(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.candidate("a", {**LESSON, "title": "Gi\u1eef k\u1ebft qu\u1ea3"})
        assert _brain(desk, monkeypatch, "list", "--state", "candidate") == 0
        assert [item["lesson_id"] for item in json.loads(capfd.readouterr().out)["lessons"]] == [lesson_id]
        assert _brain(desk, monkeypatch, "show", lesson_id) == 0
        assert json.loads(capfd.readouterr().out)["lesson"]["title"] == "Gi\u1eef k\u1ebft qu\u1ea3"
        assert _brain(desk, monkeypatch, "confirm", lesson_id, "--challenge") == 0
        challenge = json.loads(capfd.readouterr().out)["challenge"]
        signed = {
            "message": challenge, "channel": desk.signer.channel.value, "signer_id": desk.signer.signer_id,
            "signature": base64.b64encode(b"good").decode(),
        }
        monkeypatch.setattr(lesson_entry, "read_owner_json_object", lambda path, os_: signed)
        approval_file = str(desk.base / "approval.json")
        assert _brain(desk, monkeypatch, "confirm", lesson_id, "--approval-file", approval_file) == 0
        assert json.loads(capfd.readouterr().out)["outcome"]["state"] == "active"
        assert desk.state(lesson_id) == "active"


@pytest.mark.parametrize(
    ("args", "proposal_id"),
    [
        (["confirm", "L"], "lesson.confirm.L"),
        (["not-conflicting", "L"], "lesson.not_conflicting.L"),
        (["conflicting", "L", "--with", "A", "--with", "B"], "lesson.conflicting.L.A.B"),
        (["supersede", "L", "--with", "N"], "lesson.supersede.L.N"),
        (
            ["narrow", "L", "--os", "windows", "--tool", "python@3.11", "--topic", "x", "--topic", "y"],
            narrow_request("L", {"os_families": ["windows"], "tools": ["python@3.11"], "topics": ["x", "y"]}),
        ),
    ],
)
def test_each_command_names_one_decision(tmp_path: Path, args: list[str], proposal_id: str) -> None:
    parsed = lesson_entry.parse_args(["lesson", *args, "--profile", str(tmp_path / "p.json")])
    assert parsed is not None and parsed.proposal_id == proposal_id


@pytest.mark.parametrize(
    "args",
    [
        [], ["erase", "L"], ["confirm"], ["confirm", "L", "M"], ["show"], ["list", "L"], ["supersede", "L"],
        ["conflicting", "L"], ["confirm", "L", "--with", "A"], ["narrow", "L"], ["confirm", "L", "--os", "windows"],
        ["confirm", "L", "--challenge", "--approval-file", "/a"], ["list", "--challenge"], ["confirm", "L.M"],
        ["confirm", "L", "--approval-file", "relative.json"], ["list", "--state"],
    ],
)
def test_a_wrong_command_line_is_refused(tmp_path: Path, args: list[str]) -> None:
    assert lesson_entry.parse_args(["lesson", *args, "--profile", str(tmp_path / "p.json")]) is None
    assert lesson_entry.parse_args(["lesson", "list"]) is None


# --- doctor ----------------------------------------------------------------------------------------------------------


def _doctor(desk: Desk) -> tuple[str, str, str, str | None]:
    snapshot = StorageDoctorReader(desk.os).read_snapshot(desk.data)
    check = next(item for item in inspect_doctor_snapshot(snapshot).checks if item.name == "lessons.status")
    return check.status, check.reason, check.detail, check.remediation


def test_doctor_counts_the_lessons_that_wait_for_the_owner(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        assert _doctor(desk)[:2] == ("PASS", "ok")
        first, second = _waiting(desk)
        desk.candidate("c", _text("third"))
        status, reason, detail, remediation = _doctor(desk)
        assert (status, reason) == ("WARN", "lessons_waiting")
        assert "1 pending_conflict_check" in detail and "0 conflicted" in detail and "1 candidate" in detail
        assert remediation is not None and "brain lesson list" in remediation
        desk.decide(f"lesson.conflicting.{second}.{first}")
        assert "1 conflicted" in _doctor(desk)[2]
        desk.decide(f"lesson.revoke.{second}")
        assert _doctor(desk)[:2] == ("PASS", "ok")


@pytest.mark.parametrize("how", ["revoked", "erased"])
def test_doctor_does_not_count_a_lesson_only_the_policy_store_has_closed(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    with _desk(trusted_tmp) as desk:
        _first, second = _waiting(desk)
        if how == "erased":
            desk.rt.policy.record_intent(IntentKind.TOMBSTONE, {"holder_kind": "lesson", "holder_id": second})
        else:
            with monkeypatch.context() as patch:
                patch.setattr(LessonStore, "tx_apply", _fail)
                assert _code(lambda: desk.decide(f"lesson.revoke.{second}")) is ErrorCode.IO_ERROR
        assert "0 pending_conflict_check" in _doctor(desk)[2]


def test_doctor_does_not_count_erased_text_after_the_policy_store_alone_is_restored(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        _first, second = _waiting(desk)
        _store_backup, policy_backup = _backups(desk)
        desk.rt.policy.record_intent(IntentKind.TOMBSTONE, {"holder_kind": "lesson", "holder_id": second})
        desk.rt.store.reconcile_policy()
        desk.restore_policy(policy_backup, disaster=True)
        listed = desk.ask("/v2/operator/lesson/list", {"state": "pending_conflict_check"})
        assert listed["total"] == 0 and "0 pending_conflict_check" in _doctor(desk)[2]


@pytest.mark.parametrize("how", ["missing", "changed"])
def test_doctor_names_the_damaged_lessons(trusted_tmp: Path, how: str) -> None:
    with _desk(trusted_tmp) as desk:
        damaged, second = desk.active("a", LINUX), desk.candidate("b", _text("second"))
        _damage(desk, damaged, how)
        status, reason, detail, remediation = _doctor(desk)
        assert (status, reason) == ("FAIL", "lessons_damaged")
        assert damaged in detail and second not in detail and "1 active" in detail
        assert remediation is not None and "brain restore" in remediation
        desk.rt.policy.record_intent(IntentKind.TOMBSTONE, {"holder_kind": "lesson", "holder_id": damaged})
        assert _doctor(desk)[:2] == ("PASS", "ok"), "erased text is not damage"


def _storage_errors(desk: Desk) -> str:
    return "; ".join(StorageDoctorReader(desk.os).read_snapshot(desk.data).integrity_errors)


@pytest.mark.parametrize("where", ["blob", "cas"])
def test_doctor_does_not_call_a_text_behind_a_link_damaged(trusted_tmp: Path, where: str) -> None:
    """Restoring a backup is no cure for it, and the lesson commands stop instead of naming it."""
    with _desk(trusted_tmp) as desk:
        lesson_id = desk.active("a", LINUX)
        [(body,)] = desk.rows("SELECT body_digest FROM lessons")
        cas = desk.rt.store.root.cas_dir
        moved, outside = blob_path(cas, str(body)).parent if where == "blob" else cas, trusted_tmp / "outside"
        moved.rename(outside)
        try:
            moved.symlink_to(outside, target_is_directory=True)
        except OSError:
            pytest.skip("this account may not create links")
        status, _reason, detail, _remediation = _doctor(desk)
        assert status == "PASS" and "1 not checked for damage" in detail
        assert (f"lesson text read error {lesson_id}: unsafe_path" in _storage_errors(desk)) is (where == "blob")
        assert _code(lambda: desk.ask("/v2/operator/lesson/list", {})) is ErrorCode.UNSAFE_PATH


def test_doctor_reports_a_momentary_read_failure_apart_from_damage(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def busy(*_args: object) -> None:
        raise OSError(5, "in use")

    with _desk(trusted_tmp) as desk:
        count = MAX_LIST_FINDINGS_PER_GROUP + 1
        for number in range(count):
            desk.candidate(str(number), _text(str(number)))
        monkeypatch.setattr("superbrain.storage._doctor_storage_probes.check_blob_location", busy)
        status, reason, detail, _remediation = _doctor(desk)
        assert (status, reason) == ("PASS", "ok") and f"{count} not checked for damage" in detail
        assert _storage_errors(desk).count("lesson text read error") == MAX_LIST_FINDINGS_PER_GROUP


def test_doctor_says_how_many_lessons_it_did_not_read(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.active("a", LINUX)
        _damage(desk, desk.active("b", WINDOWS))
        limits = DoctorScanLimits(max_cas_sample_bytes=1)
        snapshot = StorageDoctorReader(desk.os).read_snapshot(desk.data, limits=limits)
        check = next(item for item in inspect_doctor_snapshot(snapshot).checks if item.name == "lessons.status")
        assert "1 not checked for damage" in check.detail
