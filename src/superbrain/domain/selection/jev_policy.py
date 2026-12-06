"""SP5 Stream A Jev optional selector policy, allowlist projection, epoch/cache, retry/budget, and late safety."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType
from typing import Literal

from superbrain.core import kernel as _k
from superbrain.core.canonical import canonical_digest, canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports import selection_eval as _p
from superbrain.ports.clock import MonotonicClock
from superbrain.ports.selection_eval import JevPolicyStopReason, JevTransportStatus, JsonDictMixin

SELECTOR_VERSION = "sp5-jev-policy-v1"
_DEFAULT_BASE_BACKOFF_NS = 10_000_000
_DEFAULT_MAX_RETRIES = 3

_STOP_TO_SELECTOR_REASON: Mapping[JevPolicyStopReason, _k.SelectorReason] = MappingProxyType({
    JevPolicyStopReason.JEV_DISABLED: _k.SelectorReason.PROVIDER_UNAVAILABLE,
    JevPolicyStopReason.POLICY_UNAVAILABLE: _k.SelectorReason.PROVIDER_UNAVAILABLE,
    JevPolicyStopReason.EGRESS_INELIGIBLE: _k.SelectorReason.EGRESS_INELIGIBLE,
    JevPolicyStopReason.POLICY_EPOCH_CHANGED: _k.SelectorReason.EGRESS_INELIGIBLE,
    JevPolicyStopReason.DEADLINE_EXCEEDED: _k.SelectorReason.JEV_DEADLINE,
})
_POLICY_ABORT_STOPS = frozenset({
    JevPolicyStopReason.JEV_DISABLED, JevPolicyStopReason.POLICY_UNAVAILABLE,
    JevPolicyStopReason.POLICY_EPOCH_CHANGED, JevPolicyStopReason.EGRESS_INELIGIBLE,
})
_AllowlistSendResult = tuple[
    _p.JevTransportResponse | None, JevPolicyStopReason | None, tuple[_p.JevInvocationAccountingRecord, ...]]
def _invalid(message: str = "invalid Jev policy input") -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, message)

def _check_bools(*flags: bool) -> None:
    if any(type(flag) is not bool for flag in flags):
        raise _invalid("boolean flag")

@dataclass(frozen=True)
class SelectionCandidateRecord:
    """Internal candidate record carrying lineage and local-only boundaries (never sent raw to Jev)."""
    candidate_id: str
    kind: Literal["skill", "lesson", "tool_guide", "persona"]
    title: str
    l0_text: str
    l0_tokens: int
    local_score: float
    lineage: _k.LineageSet
    l1_description: str | None = None
    unknown_source: bool = False
    local_only_reason: str | None = None
    derived_from_handoff: bool = False
    active: bool = True
    quarantined: bool = False
    pinned_selected: bool = True

    def __post_init__(self) -> None:
        _k.require_opaque_id(self.candidate_id, label="candidate_id")
        if self.kind not in ("skill", "lesson", "tool_guide", "persona") or not isinstance(self.lineage, frozenset):
            raise _invalid("candidate kind/lineage")
        _p.require_non_empty_text(self.title, label="title", max_len=256)
        _p.require_non_empty_text(self.l0_text, label="l0_text", max_len=2048)
        _k.require_positive_int(self.l0_tokens)
        _p.require_unit_score(self.local_score, label="local_score")
        if self.l1_description is not None:
            _p.require_non_empty_text(self.l1_description, label="l1_description", max_len=16384)
        _check_bools(self.unknown_source, self.derived_from_handoff,
                     self.active, self.quarantined, self.pinned_selected)


@dataclass(frozen=True)
class SelectionTaskInput:
    """Selection request input passed to ``JevSelectionPolicyEngine``."""
    delivery_id: str
    task_id: str
    repo_id: str
    repo_label: str
    filtered_task_description: str
    task_lineage: _k.LineageSet
    period_key: str
    candidates: tuple[SelectionCandidateRecord, ...]
    task_unknown_source: bool = False
    task_derived_from_handoff: bool = False
    candidate_count_cap: int = _p.DEFAULT_OFFLINE_CANDIDATE_CAP
    context_token_budget: int = _p.DEFAULT_OFFLINE_CONTEXT_BUDGET_TOKENS
    confidence_threshold: float = _p.JEV_DEFAULT_CONFIDENCE_THRESHOLD
    is_background: bool = False

    def __post_init__(self) -> None:
        for oid, lbl in ((self.delivery_id, "delivery_id"), (self.task_id, "task_id"), (self.repo_id, "repo_id")):
            _k.require_opaque_id(oid, label=lbl)
        _p.require_non_empty_text(self.repo_label, label="repo_label", max_len=256)
        _p.require_non_empty_text(self.filtered_task_description, label="filtered_task_description")
        _p.require_period_key(self.period_key)
        cands = self.candidates
        if not isinstance(self.task_lineage, frozenset) or not isinstance(cands, tuple) or (
            len({c.candidate_id for c in cands}) != len(cands)
        ):
            raise _invalid("invalid task_lineage or candidates")
        _k.require_positive_int(self.candidate_count_cap)
        _k.require_positive_int(self.context_token_budget)
        _p.require_unit_score(self.confidence_threshold, label="confidence_threshold")
        _check_bools(self.task_unknown_source, self.task_derived_from_handoff, self.is_background)

    @property
    def state_digest(self) -> str:
        return canonical_digest("jev-state-v1", {
            "repo_id": self.repo_id, "repo_label": self.repo_label,
            "filtered_task_description": self.filtered_task_description,
            "candidate_count_cap": self.candidate_count_cap, "context_token_budget": self.context_token_budget,
            "confidence_threshold": format(self.confidence_threshold, ".17g"),
        })


@dataclass(frozen=True)
class DeliveredCandidateItem(JsonDictMixin):
    """One candidate included in a finalized ``SelectionDelivery``."""
    candidate_id: str
    kind: Literal["skill", "lesson", "tool_guide", "persona"]
    score: float
    source_path: _k.SelectorPath
    l0_tokens: int


@dataclass(frozen=True)
class SelectionDelivery(JsonDictMixin):
    """Immutable finalized Delivery snapshot (never mutated by late Jev responses)."""
    delivery_id: str
    task_id: str
    selector_path: _k.SelectorPath
    selector_reason: _k.SelectorReason
    items: tuple[DeliveredCandidateItem, ...]
    tokens_used: int
    finalized: bool = True

    @property
    def delivery_digest(self) -> str:
        return digest_bytes(canonical_json(self.to_dict()))


@dataclass(frozen=True)
class SelectionTrace(JsonDictMixin):
    """Trace record containing IDs ONLY for local-only items (never local-only content or raw payload)."""
    delivery_id: str
    task_id: str
    selector_path: _k.SelectorPath
    selector_reason: _k.SelectorReason
    stop_reason: JevPolicyStopReason | None
    policy_epoch: int
    cache_hit: bool
    jev_sent_candidate_ids: tuple[str, ...]
    local_only_candidate_ids: tuple[str, ...]
    invocation_ids: tuple[str, ...]
    request_2_attempted: bool
    request_2_succeeded: bool


@dataclass(frozen=True)
class JevSelectionOutcome(JsonDictMixin):
    """Combined selection delivery, safe trace, and created ProviderInvocations."""
    delivery: SelectionDelivery
    trace: SelectionTrace
    invocations: tuple[_p.JevInvocationAccountingRecord, ...]


@dataclass(frozen=True)
class QueuedJevSelectRequest:
    """Enqueued selection call bound to ``submitted_policy_epoch`` for pre-dispatch re-validation."""
    queue_id: str
    task_input: SelectionTaskInput
    submitted_policy_epoch: int
    deadline_ns: int


@dataclass(frozen=True)
class LateResponseSettlement(JsonDictMixin):
    """Proof that a late Jev response settled ``ProviderInvocation`` without mutating ``SelectionDelivery``."""
    invocation: _p.JevInvocationAccountingRecord
    delivery_id: str | None
    delivery_mutated: bool
    delivery_digest_before: str | None
    delivery_digest_after: str | None


class JevResponseCache:
    """Policy-epoch-pinned Jev selection cache (§9)."""
    def __init__(self) -> None:
        self._entries: dict[str, tuple[int, tuple[str, ...], Mapping[str, float]]] = {}

    @staticmethod
    def build_key(
        *, model: str, selector_version: str, prompt_schema_version: str,
        policy_epoch: int, state_digest: str, candidates_digest: str,
    ) -> str:
        return canonical_digest("jev-cache-key-v1", {
            "model": model, "selector_version": selector_version, "prompt_schema_version": prompt_schema_version,
            "policy_epoch": policy_epoch, "state_digest": state_digest, "candidates_digest": candidates_digest,
        })

    def get(self, key: str, *, current_policy_epoch: int) -> tuple[tuple[str, ...], Mapping[str, float]] | None:
        entry = self._entries.get(key)
        return None if (entry is None or entry[0] != current_policy_epoch) else (entry[1], entry[2])

    def put(self, key: str, *, policy_epoch: int, selected_ids: tuple[str, ...], scores: Mapping[str, float]) -> None:
        self._entries[key] = (policy_epoch, selected_ids, MappingProxyType(dict(scores)))

def is_lineage_egress_eligible(
    sources: _k.LineageSet, *, unknown_source: bool, derived_from_handoff: bool,
    snapshot: _p.JevPolicySnapshot, policy_port: _p.JevPolicyStatePort,
) -> bool:
    """Check current ``provider_egress`` and restriction status across every lineage source (§14.2)."""
    if derived_from_handoff or unknown_source or not sources:
        return False
    for ref in sorted(sources, key=repr):
        repo = snapshot.repo_policies.get(ref.repo_id)
        if (repo is None or repo.owner_id != ref.owner_id
                or not _k.RepoFlags.from_repo_policy(repo).provider_egress or policy_port.is_restricted(ref)):
            return False
    return True

def _ok_lineage(s: _k.LineageSet, u: bool, h: bool, snap: _p.JevPolicySnapshot, p: _p.JevPolicyStatePort) -> bool:
    return is_lineage_egress_eligible(s, unknown_source=u, derived_from_handoff=h, snapshot=snap, policy_port=p)

def build_classify_correction_payload(
    *, filtered_user_message: str, message_lineage: _k.LineageSet,
    prior_turns: Sequence[tuple[str, _k.LineageSet, bool, bool]], snapshot: _p.JevPolicySnapshot,
    policy_port: _p.JevPolicyStatePort, message_unknown: bool = False, message_from_handoff: bool = False,
) -> _p.JevOutboundPayload | None:
    """Build allowlisted ``classify_correction`` payload when sources permit egress (§14.2)."""
    if len(prior_turns) > _p.JEV_CLASSIFY_MAX_PRIOR_TURNS:
        raise _invalid("prior_turns exceeds 2 turns")
    if not snapshot.jev_enabled or not _ok_lineage(message_lineage, message_unknown,
                                                  message_from_handoff, snapshot, policy_port):
        return None
    allowed = tuple(t for t, ls, u, h in prior_turns if _ok_lineage(ls, u, h, snapshot, policy_port))
    return _p.JevOutboundPayload(_p.JevRequestKind.CLASSIFY_CORRECTION, snapshot.pinned_model,
                                 filtered_user_message=filtered_user_message, prior_turns=allowed)

def build_conflict_review_payload(
    *, lesson_a_id: str, lesson_a_l0: str, lesson_a_conditions: str, lesson_a_lineage: _k.LineageSet,
    lesson_b_id: str, lesson_b_l0: str, lesson_b_conditions: str, lesson_b_lineage: _k.LineageSet,
    snapshot: _p.JevPolicySnapshot, policy_port: _p.JevPolicyStatePort,
) -> _p.JevOutboundPayload | None:
    """Build allowlisted ``conflict_review`` payload if both lessons allow egress (§14.2, no internal IDs sent)."""
    if _k.require_opaque_id(lesson_a_id, label="lesson_a_id") == _k.require_opaque_id(lesson_b_id, label="lesson_b_id"):
        raise _invalid("conflict review requires two distinct lessons")
    if not snapshot.jev_enabled or not (_ok_lineage(lesson_a_lineage, False, False, snapshot, policy_port)
                                        and _ok_lineage(lesson_b_lineage, False, False, snapshot, policy_port)):
        return None
    pair = _p.JevAllowlistedLessonPair(lesson_a_l0, lesson_a_conditions, lesson_b_l0, lesson_b_conditions)
    return _p.JevOutboundPayload(_p.JevRequestKind.CONFLICT_REVIEW, snapshot.pinned_model, conflict_pair=pair)

def _pack_within_budget(
    ordered: Sequence[DeliveredCandidateItem], cap: int, token_budget: int,
) -> tuple[tuple[DeliveredCandidateItem, ...], int]:
    kept, tokens = list[DeliveredCandidateItem](), 0
    for item in ordered:
        if len(kept) >= cap or tokens + item.l0_tokens > token_budget:
            break
        kept.append(item)
        tokens += item.l0_tokens
    return tuple(kept), tokens

def _validate_candidate_scores(
    resp: _p.JevTransportResponse, allowed_ids: set[str], *, require_gates: bool,
) -> tuple[tuple[str, ...], dict[str, float]] | None:
    gates = (resp.need_skill, resp.need_procedure, resp.text_only_sufficient)
    if (require_gates and any(type(f) is not bool for f in gates)) or (
        len(set(resp.selected_candidate_ids)) != len(resp.selected_candidate_ids)
    ):
        return None
    scores: dict[str, float] = {}
    for cid, raw in resp.candidate_confidences.items():
        if cid not in allowed_ids:
            return None
        try:
            scores[cid] = _p.require_unit_score(raw, label="confidence")
        except BrainError:
            return None
    if any(cid not in scores for cid in resp.selected_candidate_ids):
        return None
    return tuple(resp.selected_candidate_ids), {c: scores[c] for c in resp.selected_candidate_ids}

def _source_checks(
    task: SelectionTaskInput, cands: Sequence[SelectionCandidateRecord]
) -> list[tuple[_k.LineageSet, bool, bool]]:
    return [(task.task_lineage, task.task_unknown_source, task.task_derived_from_handoff),
            *((c.lineage, c.unknown_source, c.derived_from_handoff) for c in cands)]

class JevSelectionPolicyEngine:
    """Domain policy engine enforcing Jev-off default, allowlist, epoch/cache, retry/deadline, and late safety."""

    def __init__(
        self, *, policy_port: _p.JevPolicyStatePort, accounting_port: _p.JevAccountingPort,
        transport: _p.JevTransportPort, clock: MonotonicClock, advance_ns: Callable[[int], object] | None = None,
        cache: JevResponseCache | None = None, base_backoff_ns: int = _DEFAULT_BASE_BACKOFF_NS,
        max_retries: int = _DEFAULT_MAX_RETRIES,
    ) -> None:
        self._policy, self._accounting, self._transport, self._clock = policy_port, accounting_port, transport, clock
        self._advance_ns, self._cache = advance_ns, (cache if cache is not None else JevResponseCache())
        self._base_backoff_ns = _k.require_positive_int(base_backoff_ns)
        self._max_retries = _k.require_non_negative_int(max_retries)
        self._queue: list[QueuedJevSelectRequest] = []
        self._finalized_deliveries: dict[str, SelectionDelivery] = {}
        self._invocation_delivery: dict[str, tuple[str | None, str]] = {}
        self._in_flight: set[str] = set()
        self._awaiting_late: set[str] = set()

    def _safe_snapshot(self) -> _p.JevPolicySnapshot | None:
        try:
            return self._policy.current_snapshot()
        except (BrainError, RuntimeError, LookupError, OSError):
            return None

    def _delivery_digest(self, delivery_id: str | None) -> str | None:
        rec = None if delivery_id is None else self._finalized_deliveries.get(delivery_id)
        return None if rec is None else rec.delivery_digest

    def finalized_delivery(self, delivery_id: str) -> SelectionDelivery | None:
        return self._finalized_deliveries.get(delivery_id)

    def _invocations_for(self, ids: Sequence[str]) -> tuple[_p.JevInvocationAccountingRecord, ...]:
        m = {rec.invocation_id: rec for rec in self._accounting.list_invocations()}
        return tuple(m[i] for i in ids if i in m)

    def _policy_stop(
        self, snap: _p.JevPolicySnapshot | None, snap_epoch: int,
        source_checks: Sequence[tuple[_k.LineageSet, bool, bool]], expected_epoch: int | None = None,
    ) -> JevPolicyStopReason | None:
        if snap is None:
            return JevPolicyStopReason.POLICY_UNAVAILABLE
        if not snap.jev_enabled:
            return JevPolicyStopReason.JEV_DISABLED
        if snap.policy_epoch != snap_epoch or (expected_epoch is not None and snap.policy_epoch != expected_epoch):
            return JevPolicyStopReason.POLICY_EPOCH_CHANGED
        if not source_checks or any(not _ok_lineage(lin, u, h, snap, self._policy) for lin, u, h in source_checks):
            return JevPolicyStopReason.EGRESS_INELIGIBLE
        return None

    def _pre_send_stop_reason(
        self, snap: _p.JevPolicySnapshot | None, expected_epoch: int, period_key: str, *,
        is_background: bool, deadline_ns: int, source_checks: Sequence[tuple[_k.LineageSet, bool, bool]],
    ) -> JevPolicyStopReason | None:
        if (stop := self._policy_stop(snap, expected_epoch, source_checks)) is not None:
            return stop
        assert snap is not None
        if snap.monthly_cap_usd is not None:
            spent = Decimal(self._accounting.period_summary(period_key).committed_total_usd)
            cap = Decimal(snap.monthly_cap_usd)
            if spent >= cap * _p.JEV_BUDGET_HARD_CUTOFF_RATIO:
                return JevPolicyStopReason.BUDGET_EXHAUSTED
            if is_background and spent >= cap * _p.JEV_BUDGET_BACKGROUND_CUTOFF_RATIO:
                return JevPolicyStopReason.BACKGROUND_CUTOFF_80PCT
        if len(self._in_flight) >= snap.max_concurrent:
            return JevPolicyStopReason.CONCURRENCY_OR_QUEUE_FULL
        return JevPolicyStopReason.DEADLINE_EXCEEDED if self._clock.monotonic_ns() >= deadline_ns else None

    def _finalize(
        self, task: SelectionTaskInput, *, path: _k.SelectorPath, reason: _k.SelectorReason,
        stop_reason: JevPolicyStopReason | None, policy_epoch: int, cache_hit: bool,
        items: tuple[DeliveredCandidateItem, ...], tokens: int, jev_sent_ids: tuple[str, ...],
        local_only_ids: tuple[str, ...], invocation_ids: tuple[str, ...], req2_att: bool = False, req2_ok: bool = False,
    ) -> JevSelectionOutcome:
        delivery = SelectionDelivery(task.delivery_id, task.task_id, path, reason, items, tokens)
        self._finalized_deliveries[task.delivery_id] = delivery
        trace = SelectionTrace(task.delivery_id, task.task_id, path, reason, stop_reason, policy_epoch,
                               cache_hit, jev_sent_ids, local_only_ids, invocation_ids, req2_att, req2_ok)
        return JevSelectionOutcome(delivery, trace, self._invocations_for(invocation_ids))

    def _rules_fallback(
        self, task: SelectionTaskInput, eligible: Sequence[SelectionCandidateRecord], *,
        stop_reason: JevPolicyStopReason, policy_epoch: int, jev_sent_ids: tuple[str, ...] = (),
        local_only_ids: tuple[str, ...] = (), invocation_ids: tuple[str, ...] = (),
    ) -> JevSelectionOutcome:
        raw = [DeliveredCandidateItem(c.candidate_id, c.kind, c.local_score, _k.SelectorPath.RULES, c.l0_tokens)
               for c in sorted((x for x in eligible if x.local_score >= task.confidence_threshold),
                               key=lambda x: (-x.local_score, x.candidate_id))]
        items, tokens = _pack_within_budget(raw, task.candidate_count_cap, task.context_token_budget)
        rsn = _STOP_TO_SELECTOR_REASON.get(stop_reason, _k.SelectorReason.JEV_FAILED)
        return self._finalize(task, path=_k.SelectorPath.RULES, reason=rsn, stop_reason=stop_reason,
                              policy_epoch=policy_epoch, cache_hit=False, items=items, tokens=tokens,
                              jev_sent_ids=jev_sent_ids, local_only_ids=local_only_ids, invocation_ids=invocation_ids)

    def _dispatch_once(
        self, payload: _p.JevOutboundPayload, inv_id: str, price: str, deadline_ns: int
    ) -> tuple[_p.JevTransportResponse | None, JevPolicyStopReason | None]:
        settled, acct = False, self._accounting
        try:
            try:
                resp = self._transport.send(payload, invocation_id=inv_id, deadline_ns=deadline_ns)
            except (BrainError, OSError, TimeoutError, RuntimeError):
                return None, JevPolicyStopReason.TRANSPORT_ERROR
            if resp.status is JevTransportStatus.TIMEOUT:
                return None, JevPolicyStopReason.DEADLINE_EXCEEDED
            out: Literal["ok", "failed"] = "ok" if resp.status is JevTransportStatus.OK else "failed"
            acct.settle_invocation(inv_id, outcome=out, usage=resp.usage, pinned_price_per_million_usd=price)
            settled = True
            return resp, None
        finally:
            self._in_flight.discard(inv_id)
            if not settled:
                acct.mark_outcome_unknown(inv_id)
                self._awaiting_late.add(inv_id)

    def _send_with_retry(
        self, payload: _p.JevOutboundPayload, *, delivery_id: str | None, period_key: str, is_background: bool,
        expected_epoch: int, deadline_ns: int, source_checks: Sequence[tuple[_k.LineageSet, bool, bool]],
        invocation_ids: list[str],
    ) -> tuple[_p.JevTransportResponse | None, JevPolicyStopReason | None]:
        for attempt in range(1, self._max_retries + 2):
            snap = self._safe_snapshot()
            stop = self._pre_send_stop_reason(snap, expected_epoch, period_key, is_background=is_background,
                                              deadline_ns=deadline_ns, source_checks=source_checks)
            if stop is not None:
                return None, stop
            assert snap is not None
            inv_id, price = new_id(), snap.pinned_price_per_million_usd
            self._accounting.reserve_invocation(
                invocation_id=inv_id, delivery_id=delivery_id, request_kind=payload.request_kind, period_key=period_key,
                policy_epoch=snap.policy_epoch, max_reservation_usd=_p.JEV_MAX_REQUEST_COST_USD, attempt_number=attempt)
            self._invocation_delivery[inv_id] = (delivery_id, price)
            self._in_flight.add(inv_id)
            invocation_ids.append(inv_id)
            resp, err_stop = self._dispatch_once(payload, inv_id, price, deadline_ns)
            if resp is None:
                return None, err_stop
            if resp.status is JevTransportStatus.OK:
                return resp, None
            retryable = resp.status in (JevTransportStatus.RATE_LIMITED, JevTransportStatus.OVERLOADED)
            backoff_ns = max(self._base_backoff_ns * (2 ** (attempt - 1)), resp.retry_after_ns or 0)
            if not retryable or attempt > self._max_retries:
                return None, JevPolicyStopReason.TRANSPORT_ERROR
            if self._clock.monotonic_ns() + backoff_ns >= deadline_ns:
                return None, JevPolicyStopReason.DEADLINE_EXCEEDED
            if self._advance_ns is not None:
                self._advance_ns(backoff_ns)
        return None, JevPolicyStopReason.TRANSPORT_ERROR

    def enqueue_select(self, task: SelectionTaskInput, *, deadline_ns: int) -> QueuedJevSelectRequest:
        """Enqueue a selection call pinned to ``submitted_policy_epoch``."""
        snap = self._safe_snapshot()
        if snap is None or len(self._queue) >= snap.max_queue_depth:
            raise BrainError(ErrorCode.STORE_BUSY, "jev policy unavailable or queue full")
        self._queue.append(req := QueuedJevSelectRequest(new_id(), task, snap.policy_epoch, deadline_ns))
        return req

    def dispatch_queued_select(self, req: QueuedJevSelectRequest) -> JevSelectionOutcome:
        """Execute a queued selection call, blocking transport if ``policy_epoch`` changed."""
        if req in self._queue:
            self._queue.remove(req)
        return self.select(req.task_input, deadline_ns=req.deadline_ns, expected_epoch=req.submitted_policy_epoch)

    def send_allowlisted_request(
        self, payload: _p.JevOutboundPayload, *, period_key: str, deadline_ns: int,
        sources: Sequence[tuple[_k.LineageSet, bool, bool]], is_background: bool = False,
        expected_epoch: int | None = None,
    ) -> _AllowlistSendResult:
        """Execute any allowlisted Jev request (including ``classify_correction`` / ``conflict_review``)."""
        snap, inv_ids = self._safe_snapshot(), list[str]()
        if snap is None:
            return None, JevPolicyStopReason.POLICY_UNAVAILABLE, ()
        ep = snap.policy_epoch if expected_epoch is None else expected_epoch
        resp, stop = self._send_with_retry(
            payload, delivery_id=None, period_key=period_key, is_background=is_background,
            expected_epoch=ep, deadline_ns=deadline_ns, source_checks=sources, invocation_ids=inv_ids)
        if resp is not None and (stop6 := self._policy_stop(self._safe_snapshot(), ep, sources)) is not None:
            return None, stop6, self._invocations_for(inv_ids)
        return resp, stop, self._invocations_for(inv_ids)

    def _step6_verify(
        self, task: SelectionTaskInput, *, snap_epoch: int, expected_epoch: int | None,
        jev_cands: Sequence[SelectionCandidateRecord],
    ) -> tuple[_p.JevPolicySnapshot | None, JevPolicyStopReason | None]:
        live = self._safe_snapshot()
        return live, self._policy_stop(live, snap_epoch, _source_checks(task, jev_cands), expected_epoch)

    def _run_remote_select(
        self, task: SelectionTaskInput, snap: _p.JevPolicySnapshot, jev_cands: Sequence[SelectionCandidateRecord],
        deadline_ns: int, inv_ids: list[str],
    ) -> tuple[tuple[str, ...] | None, dict[str, float], bool, bool, bool, JevPolicyStopReason | None, str | None]:
        l0s = tuple(_p.JevAllowlistedCandidate(c.candidate_id, c.kind, c.l0_text) for c in jev_cands)  # type: ignore[arg-type]
        p1 = _p.JevOutboundPayload(_p.JevRequestKind.SELECT, snap.pinned_model,
                                   task.filtered_task_description, task.repo_label, l0s)
        l1s: list[JsonValue] = [[c.candidate_id, c.l1_description or ""]
                                for c in sorted(jev_cands, key=lambda x: x.candidate_id)]
        key = JevResponseCache.build_key(
            model=snap.pinned_model, selector_version=SELECTOR_VERSION, state_digest=task.state_digest,
            prompt_schema_version=_p.SELECTOR_EVAL_PROMPT_SCHEMA_VERSION, policy_epoch=snap.policy_epoch,
            candidates_digest=canonical_digest("jev-cands-v1", {"p1": p1.payload_digest, "l1": l1s}))
        if (cached := self._cache.get(key, current_policy_epoch=snap.policy_epoch)) is not None:
            return cached[0], dict(cached[1]), True, False, False, None, None
        resp1, stop1 = self._send_with_retry(
            p1, delivery_id=task.delivery_id, period_key=task.period_key, is_background=task.is_background,
            expected_epoch=snap.policy_epoch, deadline_ns=deadline_ns,
            source_checks=_source_checks(task, jev_cands), invocation_ids=inv_ids)
        if resp1 is None:
            return None, {}, False, False, False, stop1, None
        parsed1 = _validate_candidate_scores(resp1, {c.candidate_id for c in jev_cands}, require_gates=True)
        if parsed1 is None:
            return None, {}, False, False, False, JevPolicyStopReason.INVALID_RESPONSE, None
        selected_ids, jev_scores = parsed1
        cm = {c.candidate_id: c for c in jev_cands}
        rerank = [cm[i] for i in selected_ids if cm[i].kind == "skill" and cm[i].l1_description is not None
                  and jev_scores[i] >= task.confidence_threshold][: _p.JEV_RERANK_MAX_SKILLS]
        r2a = r2o = False
        if resp1.need_skill and rerank and self._clock.monotonic_ns() < deadline_ns:
            r2a = True
            p2 = _p.JevOutboundPayload(
                _p.JevRequestKind.RERANK, snap.pinned_model, task.filtered_task_description,
                rerank_skills=tuple(_p.JevAllowlistedSkillL1(c.candidate_id, c.l1_description or "") for c in rerank))
            resp2, stop2 = self._send_with_retry(
                p2, delivery_id=task.delivery_id, period_key=task.period_key, is_background=task.is_background,
                expected_epoch=snap.policy_epoch, deadline_ns=deadline_ns,
                source_checks=_source_checks(task, rerank), invocation_ids=inv_ids)
            if resp2 is None and stop2 in _POLICY_ABORT_STOPS:
                return None, {}, False, r2a, False, stop2, None
            parsed2 = None if resp2 is None else _validate_candidate_scores(
                resp2, {c.candidate_id for c in rerank}, require_gates=False)
            if parsed2 is not None:
                r2o = True
                reranked, rr_scores = parsed2
                selected_ids = tuple([*reranked, *(cid for cid in selected_ids if cid not in reranked)])
                jev_scores.update(rr_scores)
        return selected_ids, jev_scores, False, r2a, r2o, None, key

    def select(
        self, task: SelectionTaskInput, *, deadline_ns: int, expected_epoch: int | None = None
    ) -> JevSelectionOutcome:
        """Select candidates using local rules by default, or Jev when explicitly enabled and eligible."""
        eligible = [c for c in task.candidates if c.active and not c.quarantined and c.pinned_selected]
        all_ids, snap = tuple(c.candidate_id for c in eligible), self._safe_snapshot()
        early = None if snap is not None else (JevPolicyStopReason.POLICY_UNAVAILABLE, 0)
        if snap is not None and expected_epoch is not None and snap.policy_epoch != expected_epoch:
            early = (JevPolicyStopReason.POLICY_EPOCH_CHANGED, snap.policy_epoch)
        elif snap is not None and not snap.jev_enabled:
            early = (JevPolicyStopReason.JEV_DISABLED, snap.policy_epoch)
        if early is not None:
            return self._rules_fallback(task, eligible, stop_reason=early[0], policy_epoch=early[1],
                                        local_only_ids=all_ids)
        assert snap is not None
        jev_cands = [c for c in eligible if c.kind in ("skill", "lesson") and c.local_only_reason is None
                     and _ok_lineage(c.lineage, c.unknown_source, c.derived_from_handoff, snap, self._policy)]
        jev_set = {c.candidate_id for c in jev_cands}
        local_only = [c for c in eligible if c.candidate_id not in jev_set]
        if not jev_cands or not _ok_lineage(task.task_lineage, task.task_unknown_source,
                                            task.task_derived_from_handoff, snap, self._policy):
            return self._rules_fallback(task, eligible, stop_reason=JevPolicyStopReason.EGRESS_INELIGIBLE,
                                        policy_epoch=snap.policy_epoch, local_only_ids=all_ids)
        local_ids = tuple(c.candidate_id for c in local_only)
        jev_ids, inv_ids = tuple(c.candidate_id for c in jev_cands), list[str]()
        sel, scores, hit, r2a, r2o, stop, put_key = self._run_remote_select(task, snap, jev_cands, deadline_ns, inv_ids)
        live, stop6 = (self._safe_snapshot(), stop) if sel is None else self._step6_verify(
            task, snap_epoch=snap.policy_epoch, expected_epoch=expected_epoch, jev_cands=jev_cands)
        if sel is None or stop6 is not None:
            assert stop6 is not None
            return self._rules_fallback(
                task, eligible, stop_reason=stop6, policy_epoch=(0 if live is None else live.policy_epoch),
                jev_sent_ids=jev_ids, local_only_ids=local_ids, invocation_ids=tuple(inv_ids))
        if not hit and put_key is not None:
            self._cache.put(put_key, policy_epoch=snap.policy_epoch, selected_ids=sel, scores=scores)
        cm = {c.candidate_id: c for c in eligible}
        merged = sorted([
            *[DeliveredCandidateItem(i, cm[i].kind, scores[i], _k.SelectorPath.JEV, cm[i].l0_tokens)
              for i in sel if scores[i] >= task.confidence_threshold],
            *[DeliveredCandidateItem(c.candidate_id, c.kind, c.local_score, _k.SelectorPath.RULES, c.l0_tokens)
              for c in local_only if c.local_score >= task.confidence_threshold],
        ], key=lambda item: (-item.score, item.candidate_id))
        items, tok = _pack_within_budget(merged, task.candidate_count_cap, task.context_token_budget)
        return self._finalize(
            task, path=_k.SelectorPath.JEV, reason=_k.SelectorReason.JEV_SELECTED, stop_reason=None,
            policy_epoch=snap.policy_epoch, cache_hit=hit, items=items, tokens=tok,
            jev_sent_ids=jev_ids, local_only_ids=local_ids, invocation_ids=tuple(inv_ids), req2_att=r2a, req2_ok=r2o)

    def on_late_response(self, invocation_id: str, response: _p.JevTransportResponse) -> LateResponseSettlement:
        """Record late Jev ``ProviderInvocation`` outcome/usage without mutating finalized ``Delivery`` (§9)."""
        if response.invocation_id != invocation_id or invocation_id not in self._awaiting_late:
            raise _invalid("late response invocation mismatch or already finalized")
        delivery_id, pinned_price = self._invocation_delivery[invocation_id]
        before = self._delivery_digest(delivery_id)
        self._awaiting_late.discard(invocation_id)
        if response.status is JevTransportStatus.TIMEOUT:
            updated = self._accounting.mark_outcome_unknown(invocation_id, late=True)
        else:
            out: Literal["ok", "failed"] = "ok" if response.status is JevTransportStatus.OK else "failed"
            updated = self._accounting.settle_invocation(invocation_id, outcome=out, usage=response.usage,
                                                         pinned_price_per_million_usd=pinned_price, late=True)
        after = self._delivery_digest(delivery_id)
        return LateResponseSettlement(updated, delivery_id, (before != after), before, after)
__all__ = [
    "DeliveredCandidateItem", "JevResponseCache", "JevSelectionOutcome", "JevSelectionPolicyEngine",
    "LateResponseSettlement", "QueuedJevSelectRequest", "SELECTOR_VERSION", "SelectionCandidateRecord",
    "SelectionDelivery", "SelectionTaskInput", "SelectionTrace", "build_classify_correction_payload",
    "build_conflict_review_payload", "is_lineage_egress_eligible",
]
