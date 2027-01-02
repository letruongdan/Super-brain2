"""``brain report``: what the stores recorded about skills, lessons, approvals and cost (spec 12.3). Read only."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime

from superbrain.application.cost_report import cost_reply
from superbrain.application.session_report import overview_reply, part_reply
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import log_failure
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.usage_report import build_report
from superbrain.ports.clock import Clock
from superbrain.ports.os import DurabilityReport
from superbrain.ports.session_report import SessionFactsPort
from superbrain.ports.usage_report import UsageFactsPort

REPORT_PATH = "/v2/operator/report"
STATUS_PATH = "/v2/operator/report/status"


class UsageReport:
    """Everything runs on the owner thread."""

    def __init__(
        self, facts: UsageFactsPort, sessions: SessionFactsPort, clock: Clock, *,
        durability: Callable[[], DurabilityReport], status: Callable[[str, datetime], dict[str, JsonValue]],
    ) -> None:
        self._facts = facts
        self._sessions = sessions
        self._clock = clock
        self._durability = durability
        self._status = status

    def report(self, owner_id: str, body: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
        now, since = self._period(body)
        facts = self._facts.read_facts(owner_id, since)
        return {**build_report(facts, now=now, since=since), "durability": self._tier()}

    def sessions(self, owner_id: str, body: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
        return overview_reply(self._sessions, owner_id, *self._period(body))

    def session_part(self, owner_id: str, body: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
        return part_reply(self._sessions, owner_id, body)

    def cost(self, owner_id: str, body: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
        now, since = self._period({key: value for key, value in body.items() if key != "before"})
        return cost_reply(self._sessions, owner_id, now, since, body)

    def status(self, owner_id: str, body: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
        """What is known already. The report of the doctor is the last one that was stored: this starts no check."""
        if body:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        return self._status(owner_id, self._clock.now())

    def _period(self, body: Mapping[str, JsonValue]) -> tuple[datetime, datetime | None]:
        if set(body) - {"since"}:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        now = self._clock.now()
        since = parse_since(body["since"]) if "since" in body else None
        if since is not None and since > now:
            raise BrainError(ErrorCode.INVALID_INPUT, "since is in the future")
        return now, since

    def _tier(self) -> dict[str, JsonValue]:
        try:
            found = self._durability()
        except (BrainError, OSError, RuntimeError):
            log_failure("report_durability")
            return {"tier": "unavailable", "reasons": [], "basis": "not known"}
        return {"tier": found.tier.value, "reasons": list(found.reasons), "basis": "settings only, no test write"}


def parse_since(value: JsonValue) -> datetime:
    """A moment with its time zone, or a day, which starts at midnight UTC."""
    try:
        moment = datetime.fromisoformat(value) if isinstance(value, str) else None
        if moment is not None and moment.tzinfo is None and len(str(value)) == len("2026-12-25"):
            moment = moment.replace(tzinfo=UTC)
        if moment is not None and moment.tzinfo is not None:
            return moment.astimezone(UTC)
    except (ValueError, OverflowError):
        pass
    raise BrainError(ErrorCode.INVALID_INPUT, "since is not a time with a time zone")


__all__ = ["REPORT_PATH", "STATUS_PATH", "UsageReport", "parse_since"]
