"""Standalone lesson values shared by domain and storage (spec 8.1-8.5): lesson, evidence, conditions, decisions.

The source of a piece of evidence is its type, and each type is built by one server channel: ``AgentReport`` from
``submit_episode``, ``RedGreenProof`` from captured host events, ``OwnerApproval`` from the approval gate. A client
payload therefore has no field with which it could claim a stronger source.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from typing import TypeAlias

from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    check_utf8_strict,
    require_non_negative_int,
    require_opaque_id,
    require_positive_int,
    require_sha256_digest,
)

MAX_LESSON_TITLE_CHARS = 256
MAX_LESSON_CONTENT_BYTES = 65_536
MAX_CONDITION_VALUES = 64
MAX_CONDITION_CHARS = 256
_TOOL_RE = re.compile(r"@?[a-z0-9.][a-z0-9.+#/_-]*(?:@[^@\s]+)?")
"""``name`` or ``name@version``, normalized. ``python==3.11`` and ``python 3.11`` would read as another tool."""


def invalid_lesson(message: str = "invalid input") -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, message)


class LessonKind(StrEnum):
    """What a lesson claims. ``PREFERENCE`` is the ``preference`` claim type of spec 8.2; the others are technical."""

    BUGFIX = "bugfix"
    PREFERENCE = "preference"
    WORLD = "world"
    STRATEGY = "strategy"


class LessonState(StrEnum):
    """Spec 8.3 states. ``dormant`` arrives with the SP6 demotion rule that leads to it."""

    CANDIDATE = "candidate"
    VERIFIED = "verified"
    PENDING_CONFLICT_CHECK = "pending_conflict_check"
    ACTIVE = "active"
    CONFLICTED = "conflicted"
    SUSPENDED = "suspended"
    SUPERSEDED = "superseded"
    REVOKED = "revoked"


WITHDRAWN_STATES: frozenset[LessonState] = frozenset(
    {LessonState.SUPERSEDED, LessonState.REVOKED, LessonState.SUSPENDED, LessonState.CONFLICTED}
)
"""The owner or a policy took the lesson out of use."""


class LessonActor(StrEnum):
    AGENT = "agent"
    SYSTEM = "system"
    OWNER = "owner"
    POLICY = "policy"


class LessonBasis(StrEnum):
    """Why a lesson counts as verified. Only ``TOOL_OBSERVED`` may be described as measured."""

    TOOL_OBSERVED = "tool_observed"
    OWNER_CONFIRMED = "owner_confirmed"


class LessonDecision(StrEnum):
    """What the owner decided. Each approval carries exactly one, so it cannot serve for a different step."""

    CONFIRM = "confirm"
    NARROW = "narrow"
    NOT_CONFLICTING = "not_conflicting"
    CONFLICTING = "conflicting"
    SUSPEND = "suspend"
    REOPEN = "reopen"
    SUPERSEDE = "supersede"
    REVOKE = "revoke"


class OsFamily(StrEnum):
    WINDOWS = "windows"
    LINUX = "linux"
    MACOS = "macos"


class RunOutcome(StrEnum):
    """``UNKNOWN`` covers every run whose end the host did not state, such as one moved to the background."""

    FAILED = "failed"
    PASSED = "passed"
    UNKNOWN = "unknown"


def _require_enum(value: object, kind: type[StrEnum]) -> None:
    if not isinstance(value, kind):
        raise invalid_lesson()


def _require_bool(*values: object) -> None:
    if any(type(value) is not bool for value in values):
        raise invalid_lesson()


def _require_tuple_of(values: object, *kinds: type) -> None:
    if not isinstance(values, tuple) or not all(isinstance(value, kinds) for value in values):
        raise invalid_lesson()


def _collapse_spaces(text: str) -> str:
    return " ".join(text.split())


def _normal_spelling(text: str) -> str:
    visible = "".join(char for char in text if unicodedata.category(char) != "Cf")
    return _collapse_spaces(unicodedata.normalize("NFKC", visible).casefold())


def _condition_values(values: object) -> tuple[str, ...]:
    """Every accepted value is its own normal spelling, so a stored lesson always loads as the same lesson."""
    if not isinstance(values, tuple) or len(values) > MAX_CONDITION_VALUES:
        raise invalid_lesson()
    normalized: set[str] = set()
    for value in values:
        text = _normal_spelling(check_utf8_strict(value))
        if not text or text == "*" or len(text) > MAX_CONDITION_CHARS or _normal_spelling(text) != text:
            raise invalid_lesson()
        normalized.add(text)
    return tuple(sorted(normalized))


@dataclass(frozen=True)
class LessonConditions:
    """Where a lesson applies. An empty field means "not stated", never "does not matter".

    ``tools`` holds ``name`` or ``name@version``. ``other`` keeps conditions nobody can compare automatically: they are
    part of the lesson, but never a reason to say that two lessons do not overlap.
    """

    repo_id: str | None = None
    os_families: tuple[OsFamily, ...] = ()
    tools: tuple[str, ...] = ()
    topics: tuple[str, ...] = ()
    other: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.repo_id is not None:
            require_opaque_id(self.repo_id, label="repo_id")
        _require_tuple_of(self.os_families, OsFamily)
        object.__setattr__(self, "os_families", tuple(sorted(set(self.os_families))))
        for name in ("tools", "topics", "other"):
            object.__setattr__(self, name, _condition_values(getattr(self, name)))
        tools = {tool.replace(" @", "@").replace("@ ", "@") for tool in self.tools}
        if any(not _TOOL_RE.fullmatch(tool) or tool.endswith("@*") for tool in tools):
            raise invalid_lesson()
        object.__setattr__(self, "tools", tuple(sorted(tools)))

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "repo_id": self.repo_id,
            "os_families": [family.value for family in self.os_families],
            "tools": list(self.tools),
            "topics": list(self.topics),
            "other": list(self.other),
        }


@dataclass(frozen=True)
class LessonRef:
    """The full identity of one lesson revision; ``digest`` covers its exact text and conditions."""

    lesson_id: str
    revision_epoch: int
    revision: int
    digest: str

    def __post_init__(self) -> None:
        require_opaque_id(self.lesson_id, label="lesson_id")
        require_non_negative_int(self.revision_epoch)
        require_positive_int(self.revision)
        require_sha256_digest(self.digest)


@dataclass(frozen=True)
class AgentReport:
    """An agent said so. Kept as origin; never enough to verify anything."""

    task_id: str
    session_id: str

    def __post_init__(self) -> None:
        require_opaque_id(self.task_id, label="task_id")
        require_opaque_id(self.session_id, label="session_id")


@dataclass(frozen=True)
class CommandRun:
    """One captured run. ``check_digest`` covers the exact command, working directory and shell."""

    event_id: str
    sequence: int
    outcome: RunOutcome
    exit_code: int | None
    check_digest: str
    output_digest: str
    output_may_be_truncated: bool

    def __post_init__(self) -> None:
        require_opaque_id(self.event_id, label="event_id")
        require_positive_int(self.sequence)
        _require_enum(self.outcome, RunOutcome)
        if self.exit_code is not None and type(self.exit_code) is not int:
            raise invalid_lesson()
        if self.outcome is RunOutcome.FAILED and self.exit_code in (None, 0):
            raise invalid_lesson()
        if self.outcome is RunOutcome.PASSED and self.exit_code not in (None, 0):
            raise invalid_lesson()
        require_sha256_digest(self.check_digest)
        require_sha256_digest(self.output_digest)
        _require_bool(self.output_may_be_truncated)


@dataclass(frozen=True)
class RedGreenProof:
    """A check that failed, captured edits, then the same check passing, all in one capture stream of one task.

    The value states what was observed; ``superbrain.domain.lessons`` decides whether that is enough. Sequences are the
    capture sequences of that one stream, so they can be compared.
    """

    claim_key: str
    repo_id: str
    os_family: OsFamily
    task_id: str
    session_id: str
    red: CommandRun
    edit_sequences: tuple[int, ...]
    green: CommandRun
    host_verified: bool
    single_command: bool
    capture_gap: bool

    def __post_init__(self) -> None:
        require_sha256_digest(self.claim_key)
        for value in (self.repo_id, self.task_id, self.session_id):
            require_opaque_id(value)
        _require_enum(self.os_family, OsFamily)
        _require_tuple_of((self.red, self.green), CommandRun)
        _require_tuple_of(self.edit_sequences, int)
        for sequence in self.edit_sequences:
            require_positive_int(sequence)
        _require_bool(self.host_verified, self.single_command, self.capture_gap)


@dataclass(frozen=True)
class OwnerApproval:
    """One decision the approval gate already authenticated, for one exact lesson revision.

    ``others`` are the other lessons the decision is about: the overlaps cleared, the lesson contradicted, the
    replacement, or for ``NARROW`` the revision being narrowed. The gate owns signature, expiry and single use.
    """

    approval_id: str
    decision: LessonDecision
    subject: LessonRef
    others: tuple[LessonRef, ...] = ()

    def __post_init__(self) -> None:
        require_opaque_id(self.approval_id, label="approval_id")
        _require_enum(self.decision, LessonDecision)
        _require_tuple_of((self.subject,), LessonRef)
        _require_tuple_of(self.others, LessonRef)
        if len(set(self.others)) != len(self.others):
            raise invalid_lesson()


LessonEvidence: TypeAlias = AgentReport | RedGreenProof | OwnerApproval


@dataclass(frozen=True)
class Lesson:
    """One lesson at its current revision. Changes go through ``superbrain.domain.lessons``."""

    lesson_id: str
    revision_epoch: int
    revision: int
    owner_id: str
    kind: LessonKind
    title: str
    content: str
    conditions: LessonConditions
    state: LessonState
    evidence: tuple[LessonEvidence, ...] = ()
    merged_from: tuple[LessonRef, ...] = ()
    replaced_by: LessonRef | None = None

    def __post_init__(self) -> None:
        require_opaque_id(self.lesson_id, label="lesson_id")
        require_non_negative_int(self.revision_epoch)
        require_positive_int(self.revision)
        require_opaque_id(self.owner_id, label="owner_id")
        _require_enum(self.kind, LessonKind)
        if len(check_utf8_strict(self.title)) > MAX_LESSON_TITLE_CHARS:
            raise invalid_lesson()
        check_utf8_strict(self.content, max_bytes=MAX_LESSON_CONTENT_BYTES)
        _require_tuple_of((self.conditions,), LessonConditions)
        _require_enum(self.state, LessonState)
        _require_tuple_of(self.evidence, AgentReport, RedGreenProof, OwnerApproval)
        _require_tuple_of(self.merged_from, LessonRef)
        if self.replaced_by is not None:
            _require_tuple_of((self.replaced_by,), LessonRef)
        if (self.state is LessonState.SUPERSEDED) != (self.replaced_by is not None):
            raise invalid_lesson()

    @property
    def ref(self) -> LessonRef:
        """The exact text: this is what an owner approval names."""
        digest = _digest(
            "lesson_revision", self.owner_id, self.kind.value, self.title, self.content, self.conditions.to_dict()
        )
        return LessonRef(self.lesson_id, self.revision_epoch, self.revision, digest)

    @property
    def claim_key(self) -> str:
        """The claim without its conditions, spacing ignored: this is what a tool-observed proof supports."""
        return _digest(
            "lesson_claim", self.owner_id, self.kind.value, _collapse_spaces(self.title), _collapse_spaces(self.content)
        )

    @property
    def text_key(self) -> str:
        """The words alone, spacing ignored: this recognizes a withdrawn text whatever kind or conditions an agent
        declares for it now."""
        return _digest("lesson_text", self.owner_id, _collapse_spaces(self.title), _collapse_spaces(self.content))

    @property
    def duplicate_key(self) -> str:
        """Equal exactly for the lessons that merge automatically: same claim and same conditions."""
        return _digest("lesson_duplicate", self.claim_key, self.conditions.to_dict())

    @property
    def body(self) -> bytes:
        """The text and conditions of this revision, as storage keeps them."""
        return canonical_json({"title": self.title, "content": self.content, "conditions": self.conditions.to_dict()})

    @property
    def body_digest(self) -> str:
        return digest_bytes(self.body)


def _digest(*parts: JsonValue) -> str:
    return digest_bytes(canonical_json(list(parts)))


@dataclass(frozen=True)
class LessonStep:
    """One ledger-ready record: who moved which revision where, why, and on what evidence."""

    subject: LessonRef
    from_state: LessonState | None
    to_state: LessonState
    actor: LessonActor
    reason: str
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class LessonChange:
    """The lesson after a change and every step taken; storage writes both in one transaction."""

    lesson: Lesson
    steps: tuple[LessonStep, ...]
