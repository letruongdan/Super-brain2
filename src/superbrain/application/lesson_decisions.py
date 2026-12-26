"""The owner's decisions about lessons (spec 8.3, 8.5, 11.3): look, get a challenge, sign, apply.

A request is one string, ``lesson.<decision>.<lesson_id>[.<argument>...]``. It is the ``subject_id`` of the approval, so
the signature covers the decision and its arguments; the digests of the approval cover the exact lesson revisions it is
about and the outcome shown. A decision changes the lesson it names and no other. Terminal approvals are refused,
because no agent-side rule blocks every one of these commands.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace

from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RecoveryScope,
    RiskLevel,
    strict_b64url_decode,
)
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import log_failure
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import ResourceDigest
from superbrain.domain.lessons.lifecycle import (
    add_evidence,
    clear_overlap,
    declare_conflict,
    narrow,
    reopen,
    review,
    revoke_by_owner,
    supersede,
    suspend,
    verification_basis,
    verify,
)
from superbrain.domain.lessons.observed_fixes import ObservedFix, find_observed_fixes
from superbrain.domain.lessons.serving import ServingRule
from superbrain.ports.clock import Clock
from superbrain.ports.lesson_store import LessonDecisionStorePort, LessonPolicyPort, LessonRevocation, OwnedLessons
from superbrain.ports.lessons import (
    AgentReport,
    Lesson,
    LessonChange,
    LessonConditions,
    LessonDecision,
    LessonRef,
    LessonState,
    OsFamily,
    OwnerApproval,
    invalid_lesson,
)

MAX_LISTED_LESSONS = 200
MAX_RELATED_TEXT_BYTES = 262_144
MAX_ANSWER_BYTES = 850_000
"""Below the 1 MiB limit of one message, or the owner could never decide about the lesson."""
MAX_SHOWN_FIXES = 3
MAX_SHOWN_FILES = 5
MAX_SHOWN_COMMAND_CHARS = 300
MAX_SHOWN_PATH_CHARS = 200
FIXES_NOTE = (
    "Commands that failed, then passed after a file in the checkout was edited, seen while this lesson was worked on. "
    "This does not show that the edit made them pass or that they check this lesson. It is not part of what you sign."
)
_UNSIGNED = "not-signed-yet"
_CONDITION_FIELDS = frozenset({"repo_id", "os_families", "tools", "topics", "other"})
_D, _S = LessonDecision, LessonState
_DECISIONS: dict[LessonState, tuple[LessonDecision, ...]] = {
    _S.CANDIDATE: (_D.CONFIRM, _D.REVOKE),
    _S.PENDING_CONFLICT_CHECK: (_D.NOT_CONFLICTING, _D.NARROW, _D.CONFLICTING, _D.REVOKE),
    _S.CONFLICTED: (_D.REOPEN, _D.REVOKE),
    _S.ACTIVE: (_D.SUSPEND, _D.SUPERSEDE, _D.REVOKE),
    _S.SUSPENDED: (_D.REOPEN, _D.REVOKE),
}
"""What the owner can be offered; ``domain.lessons`` decides what is allowed."""


@dataclass(frozen=True)
class _Request:
    decision: LessonDecision
    lesson_id: str
    others: tuple[str, ...] = ()
    conditions: Mapping[str, JsonValue] | None = None


def _parse(proposal_id: str) -> _Request:
    parts = proposal_id.split(".")
    if len(parts) < 3 or parts[0] != "lesson" or not all(parts):
        raise invalid_lesson()
    try:
        decision = LessonDecision(parts[1])
    except ValueError as err:
        raise invalid_lesson() from err
    arguments = tuple(parts[3:])
    if decision is _D.NARROW:
        if len(arguments) != 1:
            raise invalid_lesson()
        try:
            conditions = json.loads(strict_b64url_decode(arguments[0]))
        except ValueError as err:
            raise invalid_lesson() from err
        if not isinstance(conditions, dict) or not conditions or not set(conditions) <= _CONDITION_FIELDS:
            raise invalid_lesson()
        return _Request(decision, parts[2], conditions=conditions)
    allowed = {_D.SUPERSEDE: len(arguments) == 1, _D.CONFLICTING: bool(arguments)}.get(decision, not arguments)
    if not allowed or len(set(arguments)) != len(arguments):
        raise invalid_lesson()
    return _Request(decision, parts[2], others=arguments)


def narrow_request(lesson_id: str, conditions: Mapping[str, JsonValue]) -> str:
    """The request that sets the named conditions of a lesson and keeps the rest."""
    argument = base64.urlsafe_b64encode(canonical_json(dict(conditions))).rstrip(b"=").decode("ascii")
    return f"lesson.{_D.NARROW.value}.{lesson_id}.{argument}"


def _narrowed(old: LessonConditions, given: Mapping[str, JsonValue]) -> LessonConditions:
    lists: dict[str, tuple[str, ...]] = {}
    for name in _CONDITION_FIELDS - {"repo_id"}:
        value = given.get(name, list(getattr(old, name)))
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise invalid_lesson()
        lists[name] = tuple(str(item) for item in value)
    repo_id = given.get("repo_id", old.repo_id)
    if repo_id is not None and not isinstance(repo_id, str):
        raise invalid_lesson()
    try:
        families = tuple(OsFamily(item) for item in lists.pop("os_families"))
    except ValueError as err:
        raise invalid_lesson() from err
    return LessonConditions(repo_id=repo_id, os_families=families, **lists)


@dataclass(frozen=True)
class _Plan:
    approval: OwnerApproval
    before: Lesson
    after: Lesson
    change: LessonChange
    related: tuple[LessonRef, ...]


class LessonDecisions:
    """Everything runs on the owner thread. Each decision reads and writes in one transaction of the main store."""

    def __init__(self, store: LessonDecisionStorePort, policy: LessonPolicyPort, clock: Clock) -> None:
        self._store = store
        self._policy = policy
        self._clock = clock

    # --- looking -----------------------------------------------------------------------------------------------------

    def list_lessons(self, owner_id: str, state: JsonValue = None, after: str | None = None) -> dict[str, JsonValue]:
        """Newest first, continuing behind the lesson ``after``. ``total`` counts every match. A lesson whose
        text is lost is named whatever ``state`` asks for."""
        try:
            wanted = None if state is None else LessonState(state)  # type: ignore[arg-type]
        except ValueError as err:
            raise invalid_lesson() from err
        with self._store.transaction() as tx:
            owned = self._store.tx_owned(tx, owner_id)
            serving = self._serving(tx, owner_id)
        lessons = owned.readable
        found = [item for item in reversed(lessons) if wanted is None or item.state is wanted]
        rest = found
        if after is not None:
            behind = lessons[: lessons.index(_find(owned, after))]
            rest = [item for item in reversed(behind) if wanted is None or item.state is wanted]
        return {
            "total": len(found),
            "lessons": [{**_summary(item), "serving": serving(item)} for item in rest[:MAX_LISTED_LESSONS]],
            **_damaged(owned),
        }

    def show_lesson(self, owner_id: str, lesson_id: str) -> dict[str, JsonValue]:
        with self._store.transaction() as tx:
            owned = self._store.tx_owned(tx, owner_id)
            serving = self._serving(tx, owner_id)
        lesson = _find(owned, lesson_id)
        waits_for: tuple[LessonRef, ...] = ()
        if lesson.state is _S.PENDING_CONFLICT_CHECK:
            waits_for = review(lesson, owned.readable, self._revoked(lesson)).waiting_on
        return {
            "lesson": _full(lesson), "serving": serving(lesson), "observed_fixes": self._observed_fixes(lesson),
            **_related(lesson, waits_for, owned.readable), **_damaged(owned),
        }

    def show(self, owner_id: str, proposal_id: str) -> dict[str, JsonValue]:
        """What signing this request would do. It changes nothing."""
        plan, lessons = self._preview(owner_id, _parse(proposal_id))
        return self._proposal(proposal_id, plan, lessons)

    # --- deciding ----------------------------------------------------------------------------------------------------

    def challenge(self, owner_id: str, proposal_id: str) -> dict[str, JsonValue]:
        plan, lessons = self._preview(owner_id, _parse(proposal_id))
        issued = self._policy.issue_nonce(
            action=ApprovalAction.LESSON_CONFIRM, subject_id=proposal_id, risk_level=RiskLevel.LOW
        )
        message = ApprovalMessage(
            store_id=self._policy.store_id,
            owner_id=owner_id,
            trust_generation=issued.trust_generation,
            action=ApprovalAction.LESSON_CONFIRM,
            subject_id=proposal_id,
            subject_revision=plan.approval.subject.revision,
            resource_digests=_digests(plan, lessons),
            target_files=(),
            risk_level=RiskLevel.LOW,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.NONE,
            nonce=issued.nonce,
            expires_at=issued.expires_at,
        )
        return {"challenge": message.to_dict(), "proposal": self._proposal(proposal_id, plan, lessons)}

    def commit(
        self, owner_id: str, proposal_id: str, message: ApprovalMessage, *, signer_id: str | None,
        channel: ApprovalChannel, new_sign_count: int | None,
    ) -> dict[str, JsonValue]:
        """Spend the approval and apply the decision to what the store holds now.

        The policy store commits first. If the main store then fails, a revocation is already in force and any other
        decision has no effect, so the owner just asks again: there is no half-done state to repair.
        """
        request = _parse(proposal_id)
        if request.decision is _D.NARROW:
            draft, lessons = self._preview(owner_id, request)
            _check_message(message, owner_id, proposal_id, draft, lessons)
            self._store.stage_body(draft.after)
        with self._store.transaction() as tx:
            owned = self._store.tx_owned(tx, owner_id)
            lessons, plan_for = owned.readable, self._planner(tx, request, owned)
            draft = plan_for(_UNSIGNED)
            _check_message(message, owner_id, proposal_id, draft, lessons)
            revocation = None
            if request.decision is _D.REVOKE:
                revocation = LessonRevocation(draft.before.ref, draft.before.text_key)
            receipt = self._policy.consume_lesson_approval(
                message, signer_id=signer_id, channel=channel, new_sign_count=new_sign_count, revocation=revocation
            )
            plan = plan_for(receipt.approval_id)
            self._store.tx_apply(tx, plan.before, plan.change, now=self._clock.now())
        return _view(proposal_id, plan, lessons)

    def _serving(self, tx: object, owner_id: str) -> Callable[[Lesson], dict[str, JsonValue]]:
        """Whether agents receive a lesson now where it applies, and what they said about it."""
        blocked = self._store.serving_blocked()
        facts = self._store.tx_serving_facts(tx, owner_id)
        given, rule = self._store.tx_handout_counts(tx, owner_id), ServingRule(facts)

        def told(lesson: Lesson) -> dict[str, JsonValue]:
            reason = "revocation_history_unknown" if blocked else rule.refusal(lesson, written_here=True)
            tally = facts.tallies.get(lesson.lesson_id)
            return {
                "served": not reason,
                "reason": reason or None,
                "handed_out_in_tasks": given.get(lesson.lesson_id, 0),
                "said_useful_in_tasks": 0 if tally is None else tally.useful,
                "said_wrong_in_tasks": 0 if tally is None else tally.wrong,
            }

        return told

    # --- internals ---------------------------------------------------------------------------------------------------

    def _proposal(self, proposal_id: str, plan: _Plan, lessons: Sequence[Lesson]) -> dict[str, JsonValue]:
        view = _view(proposal_id, plan, lessons)
        if plan.approval.decision is _D.CONFIRM:
            view["observed_fixes"] = self._observed_fixes(plan.before)
        return view

    def _observed_fixes(self, lesson: Lesson) -> dict[str, JsonValue]:
        """Help for the owner, outside the signature. Not being able to read it never blocks a decision."""
        reports = tuple(item for item in lesson.evidence if isinstance(item, AgentReport))
        try:
            with self._store.transaction() as tx:
                stretches = self._store.tx_work_on(tx, reports, lesson.owner_id)
            each = [fix for part in stretches for fix in find_observed_fixes(part.calls, part.gaps)]
            # Stretches may overlap: a fix read twice is told by the one that read all of it.
            each.sort(key=lambda fix: fix.may_be_incomplete, reverse=True)
            once = {(fix.tool, fix.command, fix.failed_at, fix.passed_at): fix for fix in each}
            found = sorted(once.values(), key=lambda fix: fix.passed_at, reverse=True)
        except Exception:  # noqa: BLE001
            log_failure("lesson_observed_fixes")
            return {"status": "unavailable"}
        shown: list[JsonValue] = [_fix(item) for item in found[:MAX_SHOWN_FIXES]]
        return {"status": "available", "note": FIXES_NOTE, "total": len(found), "newest": shown}

    def _revoked(self, lesson: Lesson) -> tuple[LessonRef, ...]:
        return self._policy.revoked_with_text(lesson.owner_id, lesson.text_key)

    def _preview(self, owner_id: str, request: _Request) -> tuple[_Plan, tuple[Lesson, ...]]:
        with self._store.transaction() as tx:
            owned = self._store.tx_owned(tx, owner_id)
            return self._planner(tx, request, owned)(_UNSIGNED), owned.readable

    def _planner(self, tx: object, request: _Request, owned: OwnedLessons) -> Callable[[str], _Plan]:
        """A pure function of the approval ID. The revoked claims are read here, before a revocation is recorded."""
        lesson, lessons = _find(owned, request.lesson_id), owned.readable
        revoked = self._revoked(lesson)
        epoch = self._store.current_restore_epoch()

        def plan(approval_id: str) -> _Plan:
            approval, change = _decide(request, lesson, owned, revoked, epoch, approval_id)
            if change.lesson.state is not _S.PENDING_CONFLICT_CHECK:
                if len(_shown(change.lesson, approval.others, lessons)) < len(approval.others):
                    raise invalid_lesson("this decision is about more lessons than can be shown")
                return _Plan(approval, lesson, change.lesson, change, approval.others)
            if change.lesson.body_digest != lesson.body_digest:
                self._store.tx_check_new_text(tx, change.lesson)
            others = tuple(item for item in lessons if item.lesson_id != lesson.lesson_id)
            result = review(change.lesson, others, revoked)
            if result.change is not None:
                change = LessonChange(result.change.lesson, (*change.steps, *result.change.steps))
            return _Plan(approval, lesson, change.lesson, change, result.waiting_on)

        def checked(approval_id: str) -> _Plan:
            made = plan(approval_id)
            if made.after.state is _S.ACTIVE and self._store.serving_blocked():
                # The restored policy store may have lost revocations this lesson should be compared with.
                raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "policy_locked")
            if made.after.state is _S.ACTIVE and owned.damaged:
                # It was not compared with those, and nothing would look again once they are repaired.
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, "a damaged lesson could not be compared with this one")
            return made

        return checked


def _find(owned: OwnedLessons, lesson_id: str) -> Lesson:
    for item in owned.readable:
        if item.lesson_id == lesson_id:
            return item
    if lesson_id in owned.damaged:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "this lesson is damaged")
    raise BrainError(ErrorCode.NOT_FOUND, "not found")


def _decide(
    request: _Request, lesson: Lesson, owned: OwnedLessons, revoked: tuple[LessonRef, ...], epoch: int,
    approval_id: str,
) -> tuple[OwnerApproval, LessonChange]:
    decision, lessons = request.decision, owned.readable

    def approve(others: tuple[LessonRef, ...] = (), subject: LessonRef = lesson.ref) -> OwnerApproval:
        return OwnerApproval(approval_id, decision, subject, others)

    if decision is _D.CONFIRM:
        approval = approve()
        verified = verify(add_evidence(lesson, approval)).change
        if verified is None:
            raise invalid_lesson("lesson is not verified")
        return approval, verified
    if decision is _D.NARROW:
        conditions = _narrowed(lesson.conditions, request.conditions or {})
        target = replace(lesson, revision_epoch=epoch, revision=lesson.revision + 1, conditions=conditions)
        approval = approve((lesson.ref,), target.ref)
        return approval, narrow(lesson, conditions, epoch, approval)
    if decision is _D.NOT_CONFLICTING:
        approval = approve(review(lesson, lessons, revoked).waiting_on)
        return approval, clear_overlap(lesson, approval, lessons, revoked)
    named = tuple(_find(owned, other) for other in request.others)
    approval = approve(tuple(item.ref for item in named))
    if decision is _D.CONFLICTING:
        return approval, declare_conflict(lesson, approval, lessons)
    if decision is _D.SUPERSEDE:
        return approval, supersede(lesson, named[0], approval)
    simple = {_D.SUSPEND: suspend, _D.REOPEN: reopen, _D.REVOKE: revoke_by_owner}
    return approval, simple[decision](lesson, approval)


def _digests(plan: _Plan, lessons: Sequence[Lesson]) -> tuple[ResourceDigest, ...]:
    """``lesson`` is the text the owner agrees to; ``decision`` binds every revision involved, whatever their number,
    with its state, and the outcome they were shown."""
    subject = plan.approval.subject
    states = {item.lesson_id: item.state for item in lessons}

    def rows(refs: tuple[LessonRef, ...]) -> list[JsonValue]:
        return [
            [ref.lesson_id, ref.revision_epoch, ref.revision, ref.digest, states.get(ref.lesson_id, _S.REVOKED).value]
            for ref in refs
        ]

    bound = canonical_json(
        {
            "decision": plan.approval.decision.value, "lessons": rows((subject, *plan.approval.others)),
            "outcome": plan.after.state.value, "related": rows(plan.related),
        }
    )
    return (ResourceDigest("lesson", subject.digest), ResourceDigest("decision", digest_bytes(bound)))


def _check_message(
    message: ApprovalMessage, owner_id: str, proposal_id: str, plan: _Plan, lessons: Sequence[Lesson]
) -> None:
    signed = (
        message.action, message.owner_id, message.subject_id, message.subject_revision, message.target_files,
        message.risk_level, message.recovery_scope, frozenset(message.resource_digests),
    )
    current = (
        ApprovalAction.LESSON_CONFIRM, owner_id, proposal_id, plan.approval.subject.revision, (),
        RiskLevel.LOW, RecoveryScope.NONE, frozenset(_digests(plan, lessons)),
    )
    if signed != current:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "the lessons changed since this approval was asked for")


# --- what the owner sees ---------------------------------------------------------------------------------------------


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + " [cut]"


def _fix(found: ObservedFix) -> dict[str, JsonValue]:
    return {
        "command": _cut(found.command, MAX_SHOWN_COMMAND_CHARS),
        "command_partly_hidden": found.command_partly_hidden,
        "tool": found.tool,
        "exit_code": found.exit_code,
        "failed_at": found.failed_at,
        "passed_at": found.passed_at,
        "edited_files": [_cut(path, MAX_SHOWN_PATH_CHARS) for path in found.edited_files[:MAX_SHOWN_FILES]],
        "edited_files_total": len(found.edited_files),
        "may_be_incomplete": found.may_be_incomplete,
    }


def _summary(lesson: Lesson) -> dict[str, JsonValue]:
    return {
        "lesson_id": lesson.lesson_id,
        "revision": lesson.revision,
        "state": lesson.state.value,
        "kind": lesson.kind.value,
        "title": lesson.title,
    }


def _full(lesson: Lesson) -> dict[str, JsonValue]:
    basis = verification_basis(lesson)
    return {
        **_summary(lesson),
        "revision_epoch": lesson.revision_epoch,
        "digest": lesson.ref.digest,
        "content": lesson.content,
        "conditions": lesson.conditions.to_dict(),
        "verified_by": None if basis is None else basis.value,
        "replaced_by": None if lesson.replaced_by is None else lesson.replaced_by.lesson_id,
        "decisions": [item.value for item in _DECISIONS.get(lesson.state, ())],
    }


def _damaged(owned: OwnedLessons) -> dict[str, JsonValue]:
    """While there are any, no lesson becomes active."""
    return {"damaged": list(owned.damaged[:MAX_LISTED_LESSONS]), "damaged_total": len(owned.damaged)}


def _related(lesson: Lesson, refs: Sequence[LessonRef], lessons: Sequence[Lesson]) -> dict[str, JsonValue]:
    return {"related": _shown(lesson, refs, lessons), "related_total": len(refs)}


def _shown(lesson: Lesson, refs: Sequence[LessonRef], lessons: Sequence[Lesson]) -> list[JsonValue]:
    """What a decision about ``lesson`` is also about. Past the size limits an entry has no text (``brain lesson show``
    has it), then entries are left out; ``related_total`` counts them all. A revoked lesson the main store no longer
    has is only named."""
    known = {item.lesson_id: item for item in lessons}
    entries: list[JsonValue] = []
    text_room, room = MAX_RELATED_TEXT_BYTES, MAX_ANSWER_BYTES - len(canonical_json(_full(lesson)))
    for ref in refs[:MAX_LISTED_LESSONS]:
        found = known.get(ref.lesson_id)
        entry: dict[str, JsonValue]
        if found is None:
            entry = {
                "lesson_id": ref.lesson_id, "revision": ref.revision, "digest": ref.digest, "state": _S.REVOKED.value
            }
        else:
            entry = _full(found)
            text_room -= len(canonical_json(entry))
            if text_room < 0:
                entry = _summary(found)
        room -= len(canonical_json(entry)) + 1
        if room < 0:
            break
        entries.append(entry)
    return entries


def _view(proposal_id: str, plan: _Plan, lessons: Sequence[Lesson]) -> dict[str, JsonValue]:
    return {
        "proposal_id": proposal_id,
        "owner_id": plan.before.owner_id,
        "kind": f"lesson_{plan.approval.decision.value}",
        "reason": plan.before.title,
        "status": plan.before.state.value,
        "subject_revision": plan.approval.subject.revision,
        "risk_level": RiskLevel.LOW.value,
        "lesson": _full(plan.after),
        **_related(plan.after, plan.related, lessons),
        "outcome": {"state": plan.after.state.value},
    }


__all__ = ["MAX_LISTED_LESSONS", "MAX_RELATED_TEXT_BYTES", "LessonDecisions", "narrow_request"]
