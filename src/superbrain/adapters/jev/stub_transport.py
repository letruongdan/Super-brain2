"""Deterministic in-memory stub transport and policy/accounting stores for Jev SP5 tests (no live network)."""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from types import MappingProxyType
from typing import Literal

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    InvocationState,
    LineageRef,
    RepoPolicy,
    require_decimal,
    require_non_negative_int,
    require_opaque_id,
)
from superbrain.ports.clock import MonotonicClock
from superbrain.ports.selection_eval import (
    JEV_BUDGET_BACKGROUND_CUTOFF_RATIO,
    JEV_BUDGET_HARD_CUTOFF_RATIO,
    JEV_INPUT_PRICE_PER_MILLION_USD,
    JEV_MAX_REQUEST_COST_USD,
    JevAccountingPort,
    JevInvocationAccountingRecord,
    JevOutboundPayload,
    JevPeriodAccountingSummary,
    JevPolicySnapshot,
    JevPolicyStatePort,
    JevPolicyStopReason,
    JevRequestKind,
    JevTransportPort,
    JevTransportResponse,
    JevTransportStatus,
    JevUsageReport,
    JsonDictMixin,
    require_period_key,
)

_MILLION = Decimal("1000000")


def _invalid(message: str = "invalid stub Jev configuration") -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, message)


def _decimal_str(value: Decimal) -> str:
    if value == 0:
        return "0"
    text = format(value.normalize(), "f")
    return (text.rstrip("0").rstrip(".") or "0") if "." in text else text


def _compute_cost_usd(input_tokens: int, price_per_million_usd: str) -> str:
    require_non_negative_int(input_tokens)
    require_decimal(price_per_million_usd)
    return _decimal_str((Decimal(input_tokens) * Decimal(price_per_million_usd)) / _MILLION)


class StubMonotonicClock(MonotonicClock):
    """Deterministic monotonic nanosecond clock for deadline/backoff/late-response tests."""

    def __init__(self, initial_ns: int = 1_000_000_000) -> None:
        require_non_negative_int(initial_ns)
        self._now_ns = initial_ns

    def monotonic_ns(self) -> int:
        return self._now_ns

    def advance(self, delta_ns: int) -> int:
        require_non_negative_int(delta_ns)
        self._now_ns += delta_ns
        return self._now_ns


@dataclass(frozen=True)
class ScriptedJevOutcome:
    """One scripted stub response for a Jev transport attempt."""

    status: JevTransportStatus
    http_status: int | None = None
    selected_candidate_ids: tuple[str, ...] = ()
    candidate_confidences: Mapping[str, float] = field(default_factory=dict)
    need_skill: bool | None = None
    need_procedure: bool | None = None
    text_only_sufficient: bool | None = None
    classification_label: str | None = None
    conflict_verdict: str | None = None
    usage: JevUsageReport | None = None
    retry_after_ns: int | None = None
    elapsed_ns: int = 0
    late_response_after_timeout: ScriptedJevOutcome | None = None
    error_code: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.status, JevTransportStatus):
            raise _invalid("status")
        require_non_negative_int(self.elapsed_ns)
        if self.retry_after_ns is not None:
            require_non_negative_int(self.retry_after_ns)
        object.__setattr__(self, "candidate_confidences", MappingProxyType(dict(self.candidate_confidences)))
        if self.late_response_after_timeout is not None and not isinstance(
            self.late_response_after_timeout, ScriptedJevOutcome
        ):
            raise _invalid("late_response_after_timeout")

    def materialize(self, invocation_id: str) -> JevTransportResponse:
        return JevTransportResponse(
            invocation_id=invocation_id, status=self.status, http_status=self.http_status,
            selected_candidate_ids=self.selected_candidate_ids, candidate_confidences=self.candidate_confidences,
            need_skill=self.need_skill, need_procedure=self.need_procedure,
            text_only_sufficient=self.text_only_sufficient, classification_label=self.classification_label,
            conflict_verdict=self.conflict_verdict, usage=self.usage, retry_after_ns=self.retry_after_ns,
            error_code=self.error_code,
        )


@dataclass(frozen=True)
class JevRecordedTransportCall(JsonDictMixin):
    """Captured outbound wire payload recorded by ``StubJevTransport``."""

    invocation_id: str
    request_kind: JevRequestKind
    wire_payload: dict[str, JsonValue]
    payload_digest: str
    deadline_ns: int


class StubJevTransport(JevTransportPort):
    """Offline Jev transport stub implementing ``JevTransportPort`` with zero network I/O."""

    def __init__(
        self, outcomes: Sequence[ScriptedJevOutcome] = (), *, clock: StubMonotonicClock | None = None
    ) -> None:
        self._queue: deque[ScriptedJevOutcome] = deque(outcomes)
        self._clock = clock
        self._calls: list[JevRecordedTransportCall] = []
        self._pending_late: dict[str, JevTransportResponse] = {}

    def enqueue(self, *outcomes: ScriptedJevOutcome) -> None:
        """Append scripted outcomes for subsequent transport calls."""
        for item in outcomes:
            if not isinstance(item, ScriptedJevOutcome):
                raise _invalid("expected ScriptedJevOutcome")
            self._queue.append(item)

    @property
    def calls(self) -> tuple[JevRecordedTransportCall, ...]:
        return tuple(self._calls)

    def pending_late_invocations(self) -> tuple[str, ...]:
        return tuple(sorted(self._pending_late))

    def send(
        self, payload: JevOutboundPayload, *, invocation_id: str, deadline_ns: int
    ) -> JevTransportResponse:
        if not isinstance(payload, JevOutboundPayload):
            raise _invalid("payload must be JevOutboundPayload")
        require_opaque_id(invocation_id, label="invocation_id")
        require_non_negative_int(deadline_ns)
        self._calls.append(
            JevRecordedTransportCall(
                invocation_id=invocation_id, request_kind=payload.request_kind,
                wire_payload=payload.to_dict(), payload_digest=payload.payload_digest, deadline_ns=deadline_ns,
            )
        )
        if not self._queue:
            return JevTransportResponse(
                invocation_id=invocation_id, status=JevTransportStatus.ERROR,
                http_status=503, error_code="stub_queue_empty",
            )
        outcome = self._queue.popleft()
        if self._clock is not None and outcome.elapsed_ns > 0:
            self._clock.advance(outcome.elapsed_ns)
        if outcome.status is JevTransportStatus.TIMEOUT and outcome.late_response_after_timeout is not None:
            self._pending_late[invocation_id] = outcome.late_response_after_timeout.materialize(invocation_id)
        return outcome.materialize(invocation_id)

    def deliver_late_response(
        self, invocation_id: str, receiver: Callable[[str, JevTransportResponse], object]
    ) -> object:
        """Deliver a previously timed-out invocation's late response to ``receiver``."""
        require_opaque_id(invocation_id, label="invocation_id")
        resp = self._pending_late.pop(invocation_id, None)
        if resp is None:
            raise _invalid(f"no pending late response for {invocation_id}")
        return receiver(invocation_id, resp)


class InMemoryJevPolicyStore(JevPolicyStatePort):
    """Stateful in-memory policy authority for tests; bumps ``policy_epoch`` on every mutation."""

    def __init__(
        self, *, jev_enabled: bool = False, policy_epoch: int = 1,
        repo_policies: Mapping[str, RepoPolicy] | None = None, monthly_cap_usd: str | None = None,
        max_concurrent: int = 2, max_queue_depth: int = 8,
    ) -> None:
        self._snapshot = JevPolicySnapshot(
            policy_epoch=policy_epoch, jev_enabled=jev_enabled,
            repo_policies={} if repo_policies is None else dict(repo_policies),
            monthly_cap_usd=monthly_cap_usd, max_concurrent=max_concurrent, max_queue_depth=max_queue_depth,
        )
        self._restricted_refs: set[LineageRef] = set()

    def current_snapshot(self) -> JevPolicySnapshot:
        return self._snapshot

    def is_restricted(self, ref: LineageRef) -> bool:
        return ref in self._restricted_refs

    def set_jev_enabled(self, enabled: bool) -> int:
        self._snapshot = replace(
            self._snapshot, policy_epoch=self._snapshot.policy_epoch + 1, jev_enabled=enabled
        )
        return self._snapshot.policy_epoch

    def set_repo_policy(self, policy: RepoPolicy) -> int:
        updated = dict(self._snapshot.repo_policies)
        updated[policy.repo_id] = policy
        self._snapshot = replace(
            self._snapshot, policy_epoch=self._snapshot.policy_epoch + 1, repo_policies=updated
        )
        return self._snapshot.policy_epoch

    def set_monthly_cap(self, monthly_cap_usd: str | None) -> int:
        self._snapshot = replace(
            self._snapshot, policy_epoch=self._snapshot.policy_epoch + 1, monthly_cap_usd=monthly_cap_usd
        )
        return self._snapshot.policy_epoch

    def restrict_ref(self, ref: LineageRef) -> int:
        self._restricted_refs.add(ref)
        return self.bump_policy_epoch()

    def bump_policy_epoch(self) -> int:
        self._snapshot = replace(self._snapshot, policy_epoch=self._snapshot.policy_epoch + 1)
        return self._snapshot.policy_epoch


class InMemoryJevAccountingStore(JevAccountingPort):
    """In-memory Jev accounting store enforcing atomic pre-send reservations, cutoffs, and unknown holds."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._records: dict[str, JevInvocationAccountingRecord] = {}
        self._order: list[str] = []
        self._budget_denied: set[str] = set()
        self._budget_admitted: set[str] = set()

    def _period_summary_locked(
        self, period_key: str, *, exclude_id: str | None = None
    ) -> JevPeriodAccountingSummary:
        settled, reserved, count, unknown_cnt = Decimal("0"), Decimal("0"), 0, 0
        for iid in self._order:
            rec = self._records[iid]
            if (
                rec.period_key != period_key
                or rec.outcome == "cancelled_unsent"
                or iid in self._budget_denied
                or iid == exclude_id
            ):
                continue
            count += 1
            if rec.settled_cost_usd is not None:
                settled += Decimal(rec.settled_cost_usd)
            if rec.state in (InvocationState.RESERVED, InvocationState.OUTCOME_UNKNOWN):
                reserved += Decimal(rec.reserved_cost_usd)
            if rec.state is InvocationState.OUTCOME_UNKNOWN:
                unknown_cnt += 1
        return JevPeriodAccountingSummary(
            period_key=period_key, settled_cost_usd=_decimal_str(settled),
            active_reserved_cost_usd=_decimal_str(reserved), committed_total_usd=_decimal_str(settled + reserved),
            invocation_count=count, unknown_count=unknown_cnt,
        )

    def reserve_invocation(
        self, *, invocation_id: str, delivery_id: str | None, request_kind: JevRequestKind,
        period_key: str, policy_epoch: int, max_reservation_usd: str, attempt_number: int = 1,
    ) -> JevInvocationAccountingRecord:
        with self._lock:
            if invocation_id in self._records or Decimal(require_decimal(max_reservation_usd)) <= Decimal("0"):
                raise _invalid("invalid invocation reservation")
            rec = JevInvocationAccountingRecord(
                invocation_id=invocation_id, delivery_id=delivery_id, request_kind=request_kind, period_key=period_key,
                policy_epoch=policy_epoch, state=InvocationState.RESERVED, reserved_cost_usd=max_reservation_usd,
                settled_cost_usd=None, cost_status="reserved", input_tokens=None, output_tokens=None,
                outcome="pending", attempt_number=attempt_number,
            )
            self._records[invocation_id] = rec
            self._order.append(invocation_id)
            return rec

    def cancel_unsent_reservation(self, invocation_id: str) -> JevInvocationAccountingRecord:
        with self._lock:
            cur = self._records.get(invocation_id)
            if cur is None or cur.outcome != "pending":
                raise _invalid("can only cancel pending unsent reservation")
            rec = replace(
                cur, state=InvocationState.SETTLED, reserved_cost_usd="0", settled_cost_usd="0",
                cost_status="known", input_tokens=0, output_tokens=0, outcome="cancelled_unsent",
            )
            self._records[invocation_id] = rec
            self._budget_denied.discard(invocation_id)
            self._budget_admitted.discard(invocation_id)
            return rec

    def settle_invocation(
        self, invocation_id: str, *, outcome: Literal["ok", "failed"], usage: JevUsageReport | None,
        pinned_price_per_million_usd: str, late: bool = False,
    ) -> JevInvocationAccountingRecord:
        with self._lock:
            cur = self._records.get(invocation_id)
            if cur is None or invocation_id in self._budget_denied:
                raise _invalid("unknown or budget-denied invocation_id")
            if cur.state is InvocationState.SETTLED:
                raise _invalid("cannot re-settle already settled invocation")
            if usage is None or not usage.is_known:
                kept_res = cur.reserved_cost_usd if Decimal(cur.reserved_cost_usd) > 0 else JEV_MAX_REQUEST_COST_USD
                rec = replace(
                    cur, state=InvocationState.OUTCOME_UNKNOWN, reserved_cost_usd=kept_res, settled_cost_usd=None,
                    cost_status="unknown", input_tokens=None,
                    output_tokens=(None if usage is None else usage.output_tokens),
                    outcome=outcome, late_response_recorded=(cur.late_response_recorded or late),
                )
                self._records[invocation_id] = rec
                return rec
            assert usage.input_tokens is not None
            computed = _compute_cost_usd(usage.input_tokens, pinned_price_per_million_usd)
            drift = usage.reported_cost_usd is not None and Decimal(usage.reported_cost_usd) != Decimal(computed)
            rec = replace(
                cur, state=InvocationState.SETTLED, reserved_cost_usd="0", settled_cost_usd=computed,
                cost_status="known", input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                outcome=outcome, late_response_recorded=(cur.late_response_recorded or late),
                price_drift_detected=drift,
            )
            self._records[invocation_id] = rec
            return rec

    def mark_outcome_unknown(self, invocation_id: str, *, late: bool = False) -> JevInvocationAccountingRecord:
        with self._lock:
            cur = self._records.get(invocation_id)
            if cur is None or invocation_id in self._budget_denied:
                raise _invalid("unknown or budget-denied invocation_id")
            if cur.state is InvocationState.SETTLED:
                raise _invalid("cannot mark already settled invocation outcome_unknown")
            kept_res = cur.reserved_cost_usd if Decimal(cur.reserved_cost_usd) > 0 else JEV_MAX_REQUEST_COST_USD
            rec = replace(
                cur, state=InvocationState.OUTCOME_UNKNOWN, reserved_cost_usd=kept_res, settled_cost_usd=None,
                cost_status="unknown", input_tokens=None, output_tokens=None, outcome="outcome_unknown",
                late_response_recorded=(cur.late_response_recorded or late),
            )
            self._records[invocation_id] = rec
            return rec

    def reconcile_invocation(
        self, invocation_id: str, *, input_tokens: int, output_tokens: int = 0,
        reported_cost_usd: str | None = None, pinned_price_per_million_usd: str = JEV_INPUT_PRICE_PER_MILLION_USD,
    ) -> JevInvocationAccountingRecord:
        with self._lock:
            cur = self._records.get(invocation_id)
            if cur is None or cur.state is not InvocationState.OUTCOME_UNKNOWN:
                raise _invalid("only outcome_unknown invocations can be reconciled")
            outcome_val: Literal["ok", "failed"] = "failed" if cur.outcome == "failed" else "ok"
            late_val = cur.late_response_recorded
        usage = JevUsageReport(
            input_tokens=input_tokens, output_tokens=output_tokens, reported_cost_usd=reported_cost_usd
        )
        return self.settle_invocation(
            invocation_id, outcome=outcome_val,
            usage=usage, pinned_price_per_million_usd=pinned_price_per_million_usd, late=late_val,
        )

    def period_summary(self, period_key: str) -> JevPeriodAccountingSummary:
        require_period_key(period_key)
        with self._lock:
            return self._period_summary_locked(period_key)

    def list_invocations(self) -> tuple[JevInvocationAccountingRecord, ...]:
        with self._lock:
            return tuple(self._records[iid] for iid in self._order)

    def commit_budget_admission(
        self, invocation_id: str, *, monthly_cap_usd: str, is_background: bool,
    ) -> JevPolicyStopReason | None:
        with self._lock:
            rec = self._records.get(invocation_id)
            if rec is None or rec.outcome != "pending":
                raise _invalid("unknown invocation_id")
            if invocation_id in self._budget_denied:
                raise _invalid("invocation already budget-denied")
            if invocation_id in self._budget_admitted:
                raise _invalid("invocation already budget-admitted")
            cap = Decimal(require_decimal(monthly_cap_usd))
            other_committed = Decimal(
                self._period_summary_locked(rec.period_key, exclude_id=invocation_id).committed_total_usd
            )
            if other_committed >= cap * JEV_BUDGET_HARD_CUTOFF_RATIO:
                self._budget_denied.add(invocation_id)
                return JevPolicyStopReason.BUDGET_EXHAUSTED
            if is_background and other_committed >= cap * JEV_BUDGET_BACKGROUND_CUTOFF_RATIO:
                self._budget_denied.add(invocation_id)
                return JevPolicyStopReason.BACKGROUND_CUTOFF_80PCT
            self._budget_admitted.add(invocation_id)
            return None


__all__ = [
    "InMemoryJevAccountingStore",
    "InMemoryJevPolicyStore",
    "JevRecordedTransportCall",
    "ScriptedJevOutcome",
    "StubJevTransport",
    "StubMonotonicClock",
]
