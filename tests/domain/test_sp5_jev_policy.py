"""Tests for SP5 Stream A Jev default-OFF policy, allowlist projection, epoch/cache, retry, budget, and late safety."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from superbrain.adapters.jev import (
    InMemoryJevAccountingStore,
    InMemoryJevPolicyStore,
    ScriptedJevOutcome,
    StubJevTransport,
    StubMonotonicClock,
)
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import (
    InvocationState,
    LineageRef,
    ObjectRef,
    RepoPolicy,
    SelectorPath,
    SelectorReason,
)
from superbrain.domain.selection.jev_policy import (
    JevResponseCache,
    JevSelectionPolicyEngine,
    SelectionCandidateRecord,
    SelectionTaskInput,
    build_classify_correction_payload,
    build_conflict_review_payload,
)
from superbrain.ports.selection_eval import (
    JEV_MAX_REQUEST_COST_USD,
    JEV_MAX_REQUEST_TOKENS,
    JEV_PINNED_MODEL,
    JevAllowlistedCandidate,
    JevAllowlistedSkillL1,
    JevInvocationAccountingRecord,
    JevOutboundPayload,
    JevPeriodAccountingSummary,
    JevPolicySnapshot,
    JevPolicyStopReason,
    JevRequestKind,
    JevTransportResponse,
    JevTransportStatus,
    JevUsageReport,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
_PERIOD = "2026-12"


def _ref(owner: str, repo: str, kind: str, obj_id: str) -> LineageRef:
    return LineageRef(owner, repo, ObjectRef(kind, obj_id, 1, digest_bytes(obj_id.encode("utf-8"))))


def _policy(repo: str, owner: str, *, egress: bool) -> RepoPolicy:
    return RepoPolicy(repo_id=repo, owner_id=owner, provider_egress_enabled=egress)


def _cand(
    cid: str,
    *,
    kind: str = "skill",
    score: float = 0.85,
    tokens: int = 40,
    lineage: frozenset[LineageRef] | None = None,
    l1: str | None = "L1 procedure body for rerank",
    unknown_source: bool = False,
    local_only_reason: str | None = None,
    derived_from_handoff: bool = False,
) -> SelectionCandidateRecord:
    lin = frozenset({_ref("owner-1", "repo-ok", "skill", cid)}) if lineage is None else lineage
    return SelectionCandidateRecord(
        candidate_id=cid,
        kind=kind,  # type: ignore[arg-type]
        title=f"Title for {cid}",
        l0_text=f"Safe summary for {cid}",
        l0_tokens=tokens,
        local_score=score,
        lineage=lin,
        l1_description=l1,
        unknown_source=unknown_source,
        local_only_reason=local_only_reason,
        derived_from_handoff=derived_from_handoff,
    )


def _task(
    *candidates: SelectionCandidateRecord,
    delivery_id: str = "del-1",
    task_id: str = "task-1",
    repo_id: str = "repo-ok",
    description: str = "Configure SQLite WAL checkpoint safely",
    cap: int = 5,
    token_budget: int = 500,
    threshold: float = 0.30,
    is_background: bool = False,
    task_lineage: frozenset[LineageRef] | None = None,
    task_unknown: bool = False,
    task_handoff: bool = False,
) -> SelectionTaskInput:
    tlin = frozenset({_ref("owner-1", "repo-ok", "task", task_id)}) if task_lineage is None else task_lineage
    return SelectionTaskInput(
        delivery_id=delivery_id,
        task_id=task_id,
        repo_id=repo_id,
        repo_label="repo-ok-label",
        filtered_task_description=description,
        task_lineage=tlin,
        period_key=_PERIOD,
        candidates=candidates,
        task_unknown_source=task_unknown,
        task_derived_from_handoff=task_handoff,
        candidate_count_cap=cap,
        context_token_budget=token_budget,
        confidence_threshold=threshold,
        is_background=is_background,
    )


def _engine(
    *,
    jev_enabled: bool = False,
    egress_repos: tuple[str, ...] = ("repo-ok",),
    monthly_cap_usd: str | None = None,
    max_concurrent: int = 2,
    outcomes: tuple[ScriptedJevOutcome, ...] = (),
) -> tuple[
    JevSelectionPolicyEngine, InMemoryJevPolicyStore, InMemoryJevAccountingStore, StubJevTransport, StubMonotonicClock
]:
    clock = StubMonotonicClock(initial_ns=1_000_000_000)
    repos = {r: _policy(r, "owner-1", egress=True) for r in egress_repos}
    policy = InMemoryJevPolicyStore(
        jev_enabled=jev_enabled, repo_policies=repos, monthly_cap_usd=monthly_cap_usd, max_concurrent=max_concurrent,
    )
    accounting = InMemoryJevAccountingStore()
    transport = StubJevTransport(outcomes, clock=clock)
    engine = JevSelectionPolicyEngine(
        policy_port=policy, accounting_port=accounting, transport=transport, clock=clock,
        advance_ns=clock.advance, base_backoff_ns=10_000_000, max_retries=3,
    )
    return engine, policy, accounting, transport, clock


def test_jev_default_off_returns_local_results_and_zero_invocations() -> None:
    snap_default = JevPolicySnapshot(policy_epoch=1)
    assert snap_default.jev_enabled is False

    engine, _pol, accounting, transport, clock = _engine(jev_enabled=False)
    c_high = _cand("cand-high", score=0.88, tokens=50)
    c_mid = _cand("cand-mid", score=0.45, tokens=40)
    c_low = _cand("cand-below-thresh", score=0.29, tokens=30)

    out = engine.select(_task(c_low, c_mid, c_high), deadline_ns=clock.monotonic_ns() + 500_000_000)

    assert [it.candidate_id for it in out.delivery.items] == ["cand-high", "cand-mid"]
    assert all(it.source_path is SelectorPath.RULES for it in out.delivery.items)
    assert out.delivery.selector_path is SelectorPath.RULES
    assert out.delivery.selector_reason is SelectorReason.PROVIDER_UNAVAILABLE
    assert out.trace.stop_reason is JevPolicyStopReason.JEV_DISABLED
    assert out.invocations == ()
    assert transport.calls == ()
    assert accounting.list_invocations() == ()
    assert accounting.period_summary(_PERIOD).committed_total_usd == "0"


def test_jev_adapter_and_domain_contain_no_live_network_imports() -> None:
    for rel in (
        "src/superbrain/adapters/jev/stub_transport.py",
        "src/superbrain/domain/selection/_jev_types.py",
        "src/superbrain/domain/selection/jev_policy.py",
        "src/superbrain/ports/selection_eval.py",
    ):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        for forbidden in ("urllib", "http.client", "httpx", "requests", "socket", "aiohttp"):
            assert forbidden not in text


def test_allowlist_projection_across_all_four_request_kinds_and_rejections() -> None:
    # 1. Select + 2. Rerank positive chain when need_skill=True.
    ok_select = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200,
        selected_candidate_ids=("cand-1", "cand-2"), candidate_confidences={"cand-1": 0.91, "cand-2": 0.65},
        need_skill=True, need_procedure=True, text_only_sufficient=False,
        usage=JevUsageReport(input_tokens=400, output_tokens=30),
    )
    ok_rerank = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200,
        selected_candidate_ids=("cand-2", "cand-1"), candidate_confidences={"cand-2": 0.95, "cand-1": 0.72},
        usage=JevUsageReport(input_tokens=500, output_tokens=20),
    )
    engine, policy, accounting, transport, clock = _engine(jev_enabled=True, outcomes=(ok_select, ok_rerank))
    c1 = _cand("cand-1", score=0.50, l1="L1 content for cand-1")
    c2 = _cand("cand-2", score=0.40, l1="L1 content for cand-2")
    out = engine.select(_task(c1, c2), deadline_ns=clock.monotonic_ns() + 1_000_000_000)

    assert [it.candidate_id for it in out.delivery.items] == ["cand-2", "cand-1"]
    assert out.trace.request_2_attempted is True
    assert out.trace.request_2_succeeded is True
    assert [c.request_kind for c in transport.calls] == [JevRequestKind.SELECT, JevRequestKind.RERANK]

    w1 = transport.calls[0].wire_payload
    assert set(w1) == {"request_kind", "model", "filtered_task_description", "repo_label", "candidates"}
    w2 = transport.calls[1].wire_payload
    assert set(w2) == {"request_kind", "model", "filtered_task_description", "rerank_skills"}

    # Request 2 failure falls back gracefully to Request 1 selection instead of failing delivery.
    fail_rerank = ScriptedJevOutcome(status=JevTransportStatus.ERROR, http_status=500, error_code="upstream_err")
    transport.enqueue(ok_select, fail_rerank)
    out2 = engine.select(
        _task(c1, c2, delivery_id="del-2", task_id="task-2", description="Task 2 rerank failure fallback"),
        deadline_ns=clock.monotonic_ns() + 10**9,
    )
    assert [it.candidate_id for it in out2.delivery.items] == ["cand-1", "cand-2"]
    assert out2.trace.request_2_attempted is True
    assert out2.trace.request_2_succeeded is False

    # 3. classify_correction + 4. conflict_review builders and send_allowlisted_request.
    snap = policy.current_snapshot()
    ok_lin = frozenset({_ref("owner-1", "repo-ok", "msg", "m-1")})
    bad_lin = frozenset({_ref("owner-1", "repo-private", "msg", "m-secret")})
    p_cls = build_classify_correction_payload(
        filtered_user_message="Never suggest force push",
        message_lineage=ok_lin,
        prior_turns=[("turn-ok", ok_lin, False, False), ("turn-secret-excluded", bad_lin, False, False)],
        snapshot=snap,
        policy_port=policy,
    )
    assert p_cls is not None
    assert p_cls.prior_turns == ("turn-ok",)
    assert set(p_cls.to_dict()) == {"request_kind", "model", "filtered_user_message", "prior_turns"}

    ok_cls_resp = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200, classification_label="explicit_correction",
        usage=JevUsageReport(input_tokens=150, output_tokens=10),
    )
    transport.enqueue(ok_cls_resp)
    resp_cls, stop_cls, inv_cls = engine.send_allowlisted_request(
        p_cls, period_key=_PERIOD, deadline_ns=clock.monotonic_ns() + 10**9,
        sources=[(ok_lin, False, False)],
    )
    assert stop_cls is None and resp_cls is not None and len(inv_cls) == 1

    p_conf = build_conflict_review_payload(
        lesson_a_id="les-a", lesson_a_l0="A l0", lesson_a_conditions="when sqlite",
        lesson_a_lineage=ok_lin, lesson_b_id="les-b", lesson_b_l0="B l0",
        lesson_b_conditions="when wal", lesson_b_lineage=ok_lin, snapshot=snap, policy_port=policy,
    )
    assert p_conf is not None
    conf_wire = p_conf.to_dict()
    assert set(conf_wire) == {"request_kind", "model", "conflict_pair"}
    assert isinstance(conf_wire["conflict_pair"], dict)
    assert set(conf_wire["conflict_pair"]) == {
        "lesson_a_l0", "lesson_a_conditions", "lesson_b_l0", "lesson_b_conditions",
    }
    assert "les-a" not in json.dumps(conf_wire) and "les-b" not in json.dumps(conf_wire)
    ok_conf_resp = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200, conflict_verdict="complementary",
        usage=JevUsageReport(input_tokens=180, output_tokens=12),
    )
    transport.enqueue(ok_conf_resp)
    resp_conf, stop_conf, inv_conf = engine.send_allowlisted_request(
        p_conf, period_key=_PERIOD, deadline_ns=clock.monotonic_ns() + 10**9,
        sources=[(ok_lin, False, False)],
    )
    assert stop_conf is None and resp_conf is not None and len(inv_conf) == 1
    assert build_conflict_review_payload(
        lesson_a_id="les-a", lesson_a_l0="A l0", lesson_a_conditions="when sqlite",
        lesson_a_lineage=ok_lin, lesson_b_id="les-b", lesson_b_l0="B l0",
        lesson_b_conditions="when wal", lesson_b_lineage=bad_lin, snapshot=snap, policy_port=policy,
    ) is None

    # Disallowed outbound payload combinations and caps fail closed.
    with pytest.raises(BrainError):
        JevOutboundPayload(
            JevRequestKind.SELECT, JEV_PINNED_MODEL, filtered_task_description="t", repo_label="r",
            candidates=(JevAllowlistedCandidate("c1", "skill", "l0"),),
            rerank_skills=(JevAllowlistedSkillL1("c1", "l1"),),
        )
    with pytest.raises(BrainError):
        JevOutboundPayload(
            JevRequestKind.RERANK, JEV_PINNED_MODEL, filtered_task_description="t",
            rerank_skills=tuple(JevAllowlistedSkillL1(f"s{i}", "l1") for i in range(4)),
        )
    with pytest.raises(BrainError):
        JevOutboundPayload(
            JevRequestKind.CLASSIFY_CORRECTION, JEV_PINNED_MODEL,
            filtered_user_message="msg", prior_turns=("t1", "t2", "t3"),
        )
    with pytest.raises(BrainError):
        JevOutboundPayload(
            JevRequestKind.CLASSIFY_CORRECTION, JEV_PINNED_MODEL,
            filtered_user_message="msg", filtered_task_description="",
        )
    with pytest.raises(BrainError):
        build_conflict_review_payload(
            lesson_a_id="same", lesson_a_l0="l0", lesson_a_conditions="c", lesson_a_lineage=ok_lin,
            lesson_b_id="same", lesson_b_l0="l0", lesson_b_conditions="c", lesson_b_lineage=ok_lin,
            snapshot=snap, policy_port=policy,
        )

    # Empty source_checks or bumped expected_epoch MUST fail closed on send_allowlisted_request.
    resp_empty, stop_empty, inv_empty = engine.send_allowlisted_request(
        p_cls, period_key=_PERIOD, deadline_ns=clock.monotonic_ns() + 10**9, sources=(),
    )
    assert resp_empty is None and inv_empty == ()
    assert stop_empty is JevPolicyStopReason.EGRESS_INELIGIBLE

    resp_stale, stop_stale, inv_stale = engine.send_allowlisted_request(
        p_cls, period_key=_PERIOD, deadline_ns=clock.monotonic_ns() + 10**9,
        sources=[(ok_lin, False, False)], expected_epoch=snap.policy_epoch - 1 if snap.policy_epoch > 1 else 999,
    )
    assert resp_stale is None and inv_stale == ()
    assert stop_stale is JevPolicyStopReason.POLICY_EPOCH_CHANGED
    _ = accounting


def test_local_only_lineage_excluded_from_payload_and_trace_content() -> None:
    secret_tok = "TOP-SECRET-LINEAGE-TEXT"
    ok_resp = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200,
        selected_candidate_ids=("cand-public",), candidate_confidences={"cand-public": 0.75},
        need_skill=False, need_procedure=False, text_only_sufficient=False,
        usage=JevUsageReport(input_tokens=300, output_tokens=10),
    )
    engine, policy, _acc, transport, clock = _engine(jev_enabled=True, outcomes=(ok_resp,))
    policy.set_repo_policy(_policy("repo-no-egress", "owner-1", egress=False))
    restricted_ref = _ref("owner-1", "repo-ok", "skill", "restricted-secret")
    policy.restrict_ref(restricted_ref)

    cand_ok = _cand("cand-public", score=0.70, tokens=40)
    cand_no_egress = SelectionCandidateRecord(
        candidate_id="cand-no-egress", kind="skill", title=f"{secret_tok}-title",
        l0_text=f"{secret_tok}-no-egress", l0_tokens=40, local_score=0.92,
        lineage=frozenset({_ref("owner-1", "repo-no-egress", "skill", "s-no-eg")}),
    )
    cand_restricted = SelectionCandidateRecord(
        candidate_id="cand-restricted", kind="skill", title=f"{secret_tok}-restr",
        l0_text=f"{secret_tok}-restricted", l0_tokens=40, local_score=0.60,
        lineage=frozenset({restricted_ref}),
    )
    cand_unknown = SelectionCandidateRecord(
        candidate_id="cand-unknown", kind="lesson", title=f"{secret_tok}-unk",
        l0_text=f"{secret_tok}-unknown", l0_tokens=40, local_score=0.50,
        lineage=frozenset(), unknown_source=True,
    )
    cand_handoff = SelectionCandidateRecord(
        candidate_id="cand-handoff", kind="lesson", title=f"{secret_tok}-ho",
        l0_text=f"{secret_tok}-handoff", l0_tokens=40, local_score=0.45,
        lineage=frozenset({_ref("owner-1", "repo-ok", "handoff", "ho-1")}), derived_from_handoff=True,
    )

    out = engine.select(
        _task(cand_ok, cand_no_egress, cand_restricted, cand_unknown, cand_handoff),
        deadline_ns=clock.monotonic_ns() + 10**9,
    )

    assert len(transport.calls) == 1
    sent_wire = json.dumps(transport.calls[0].wire_payload)
    assert secret_tok not in sent_wire
    assert transport.calls[0].wire_payload["candidates"] == [
        {"candidate_id": "cand-public", "kind": "skill", "l0_text": "Safe summary for cand-public"}
    ]

    trace_json = json.dumps(out.trace.to_dict())
    assert secret_tok not in trace_json
    assert out.trace.jev_sent_candidate_ids == ("cand-public",)
    assert set(out.trace.local_only_candidate_ids) == {
        "cand-no-egress", "cand-restricted", "cand-unknown", "cand-handoff",
    }
    # Local-only items remain locally scored and merged cleanly into Delivery!
    assert out.delivery.items[0].candidate_id == "cand-no-egress"
    assert out.delivery.items[0].source_path is SelectorPath.RULES
    assert any(it.candidate_id == "cand-public" and it.source_path is SelectorPath.JEV for it in out.delivery.items)

    # Egress-ineligible task triggers zero transport calls and rules fallback.
    out_task_ho = engine.select(
        _task(cand_ok, delivery_id="del-ho", task_id="task-ho", task_handoff=True),
        deadline_ns=clock.monotonic_ns() + 10**9,
    )
    assert len(transport.calls) == 1
    assert out_task_ho.trace.stop_reason is JevPolicyStopReason.EGRESS_INELIGIBLE
    assert out_task_ho.delivery.selector_path is SelectorPath.RULES


def test_429_and_529_retry_backoff_and_deadline_cutoff() -> None:
    r429 = ScriptedJevOutcome(
        status=JevTransportStatus.RATE_LIMITED, http_status=429, retry_after_ns=15_000_000, elapsed_ns=5_000_000,
    )
    r529 = ScriptedJevOutcome(status=JevTransportStatus.OVERLOADED, http_status=529, elapsed_ns=5_000_000)
    r200 = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200,
        selected_candidate_ids=("cand-1",), candidate_confidences={"cand-1": 0.88},
        need_skill=False, need_procedure=False, text_only_sufficient=False,
        usage=JevUsageReport(input_tokens=600, output_tokens=20),
    )
    engine, _pol, accounting, transport, clock = _engine(jev_enabled=True, outcomes=(r429, r529, r200))
    c1 = _cand("cand-1", score=0.40)

    t0 = clock.monotonic_ns()
    out = engine.select(_task(c1), deadline_ns=t0 + 200_000_000)

    assert len(transport.calls) == 3
    assert [inv.attempt_number for inv in out.invocations] == [1, 2, 3]
    assert out.invocations[0].state is InvocationState.OUTCOME_UNKNOWN
    assert out.invocations[0].reserved_cost_usd == JEV_MAX_REQUEST_COST_USD
    assert out.invocations[1].state is InvocationState.OUTCOME_UNKNOWN
    assert out.invocations[1].reserved_cost_usd == JEV_MAX_REQUEST_COST_USD
    assert out.invocations[2].state is InvocationState.SETTLED
    # Elapsed = 5ms + max(10ms, 15ms) + 5ms + 20ms = 45ms.
    assert clock.monotonic_ns() - t0 == 45_000_000
    assert out.delivery.selector_path is SelectorPath.JEV

    # Deadline cutoff stops before sleeping past deadline or making extra call.
    transport.enqueue(
        ScriptedJevOutcome(status=JevTransportStatus.RATE_LIMITED, http_status=429, retry_after_ns=50_000_000),
        r200,
    )
    t1 = clock.monotonic_ns()
    out_dl = engine.select(
        _task(c1, delivery_id="del-dl", task_id="task-dl", description="Deadline cutoff retry task"),
        deadline_ns=t1 + 30_000_000,
    )
    assert len(transport.calls) == 4  # only 1 call attempted before backoff exceeded deadline!
    assert out_dl.delivery.selector_path is SelectorPath.RULES
    assert out_dl.delivery.selector_reason is SelectorReason.JEV_DEADLINE
    assert out_dl.trace.stop_reason is JevPolicyStopReason.DEADLINE_EXCEEDED
    _ = accounting


def test_policy_epoch_invalidates_cache_and_blocks_queued_calls() -> None:
    ok_resp = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200,
        selected_candidate_ids=("cand-1",), candidate_confidences={"cand-1": 0.90},
        need_skill=False, need_procedure=False, text_only_sufficient=False,
        usage=JevUsageReport(input_tokens=250, output_tokens=15),
    )
    engine, policy, accounting, transport, clock = _engine(jev_enabled=True, outcomes=(ok_resp,))
    c1 = _cand("cand-1", score=0.60)
    t_epoch1 = _task(c1)

    # First call populates epoch-pinned cache; second hits cache with 0 transport calls.
    out1 = engine.select(t_epoch1, deadline_ns=clock.monotonic_ns() + 10**9)
    out2 = engine.select(_task(c1, delivery_id="del-cache"), deadline_ns=clock.monotonic_ns() + 10**9)
    assert len(transport.calls) == 1
    assert out1.trace.cache_hit is False
    assert out2.trace.cache_hit is True

    # Enqueue call under epoch 1, then bump policy_epoch -> queued dispatch is blocked cleanly!
    queued = engine.enqueue_select(_task(c1, delivery_id="del-q"), deadline_ns=clock.monotonic_ns() + 10**9)
    old_epoch = queued.submitted_policy_epoch
    new_epoch = policy.bump_policy_epoch()
    assert new_epoch == old_epoch + 1

    # Also prove cache misses under new epoch by checking JevResponseCache key/get behavior.
    cache_key_old = JevResponseCache.build_key(
        model=JEV_PINNED_MODEL, selector_version="sp5-jev-policy-v1", state_digest=t_epoch1.state_digest,
        prompt_schema_version="jev-eval-prompt-v1", policy_epoch=old_epoch,
        candidates_digest=transport.calls[0].payload_digest,
    )
    cache_key_new = JevResponseCache.build_key(
        model=JEV_PINNED_MODEL, selector_version="sp5-jev-policy-v1", state_digest=t_epoch1.state_digest,
        prompt_schema_version="jev-eval-prompt-v1", policy_epoch=new_epoch,
        candidates_digest=transport.calls[0].payload_digest,
    )
    assert cache_key_old != cache_key_new

    out_q = engine.dispatch_queued_select(queued)
    assert len(transport.calls) == 1  # zero extra transport calls
    assert out_q.invocations == ()
    assert out_q.trace.stop_reason is JevPolicyStopReason.POLICY_EPOCH_CHANGED
    assert out_q.delivery.selector_path is SelectorPath.RULES
    assert len(accounting.list_invocations()) == 1


def test_unknown_usage_retains_max_reservation_until_reconciled_and_monthly_caps() -> None:
    unk_resp = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200,
        selected_candidate_ids=("cand-1",), candidate_confidences={"cand-1": 0.90},
        need_skill=False, need_procedure=False, text_only_sufficient=False,
        usage=None,  # unknown usage!
    )
    engine, _pol, accounting, _tr, clock = _engine(jev_enabled=True, outcomes=(unk_resp,))
    c1 = _cand("cand-1", score=0.60)
    out = engine.select(_task(c1), deadline_ns=clock.monotonic_ns() + 10**9)

    assert len(out.invocations) == 1
    inv = out.invocations[0]
    assert inv.state is InvocationState.OUTCOME_UNKNOWN
    assert inv.cost_status == "unknown"
    assert inv.reserved_cost_usd == JEV_MAX_REQUEST_COST_USD
    assert Decimal(inv.reserved_cost_usd) > Decimal("0")
    assert inv.settled_cost_usd is None

    summary_before = accounting.period_summary(_PERIOD)
    assert summary_before.active_reserved_cost_usd == JEV_MAX_REQUEST_COST_USD
    assert summary_before.committed_total_usd == JEV_MAX_REQUEST_COST_USD
    assert summary_before.unknown_count == 1

    # Reconcile unknown invocation -> exact settled cost, reservation cleared cleanly.
    reconciled = accounting.reconcile_invocation(inv.invocation_id, input_tokens=10_000, output_tokens=200)
    assert reconciled.state is InvocationState.SETTLED
    assert reconciled.cost_status == "known"
    assert reconciled.reserved_cost_usd == "0"
    assert reconciled.settled_cost_usd == "0.00042"
    summary_after = accounting.period_summary(_PERIOD)
    assert summary_after.unknown_count == 0
    assert summary_after.committed_total_usd == "0.00042"

    # Monthly cap enforcement: 80% background cutoff + 100% hard cutoff.
    eng2, pol2, acc2, tr2, clk2 = _engine(jev_enabled=True, monthly_cap_usd="0.01")
    acc2.reserve_invocation(
        invocation_id="inv-pre", delivery_id=None, request_kind=JevRequestKind.SELECT,
        period_key=_PERIOD, policy_epoch=pol2.current_snapshot().policy_epoch,
        max_reservation_usd="0.0085",
    )
    out_bg = eng2.select(_task(c1, delivery_id="del-bg", is_background=True), deadline_ns=clk2.monotonic_ns() + 10**9)
    assert tr2.calls == ()
    assert out_bg.trace.stop_reason is JevPolicyStopReason.BACKGROUND_CUTOFF_80PCT

    acc2.reserve_invocation(
        invocation_id="inv-pre-2", delivery_id=None, request_kind=JevRequestKind.SELECT,
        period_key=_PERIOD, policy_epoch=pol2.current_snapshot().policy_epoch,
        max_reservation_usd="0.002",
    )
    out_fg = eng2.select(_task(c1, delivery_id="del-fg", is_background=False), deadline_ns=clk2.monotonic_ns() + 10**9)
    assert tr2.calls == ()
    assert out_fg.trace.stop_reason is JevPolicyStopReason.BUDGET_EXHAUSTED


def test_late_response_never_mutates_finalized_delivery() -> None:
    late_ok = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200,
        selected_candidate_ids=("cand-jev-only",), candidate_confidences={"cand-jev-only": 0.99},
        need_skill=False, need_procedure=False, text_only_sufficient=False,
        usage=JevUsageReport(input_tokens=1_000, output_tokens=50),
    )
    timeout_outcome = ScriptedJevOutcome(
        status=JevTransportStatus.TIMEOUT, elapsed_ns=50_000_000, late_response_after_timeout=late_ok,
    )
    engine, _pol, accounting, transport, clock = _engine(jev_enabled=True, outcomes=(timeout_outcome,))
    c_local = _cand("cand-local", score=0.75)
    c_jev = _cand("cand-jev-only", score=0.20)  # below local 0.30 threshold; only selected by late Jev!

    out = engine.select(_task(c_local, c_jev), deadline_ns=clock.monotonic_ns() + 100_000_000)

    assert out.delivery.selector_path is SelectorPath.RULES
    assert [it.candidate_id for it in out.delivery.items] == ["cand-local"]
    digest_before = out.delivery.delivery_digest
    assert len(out.invocations) == 1
    inv_id = out.invocations[0].invocation_id
    assert out.invocations[0].state is InvocationState.OUTCOME_UNKNOWN
    assert out.invocations[0].reserved_cost_usd == JEV_MAX_REQUEST_COST_USD
    assert transport.pending_late_invocations() == (inv_id,)

    settlement = transport.deliver_late_response(inv_id, engine.on_late_response)
    assert settlement is not None
    settled_rec = accounting.list_invocations()[0]
    assert settled_rec.late_response_recorded is True
    assert settled_rec.state is InvocationState.SETTLED
    assert settled_rec.settled_cost_usd == "0.000042"

    finalized = engine.finalized_delivery(out.delivery.delivery_id)
    assert finalized is not None
    assert finalized.delivery_digest == digest_before
    assert [it.candidate_id for it in finalized.items] == ["cand-local"]

    # Subsequent identical request must NOT hit any late-response-polluted cache.
    transport.enqueue(
        ScriptedJevOutcome(
            status=JevTransportStatus.OK, http_status=200,
            selected_candidate_ids=("cand-jev-only",), candidate_confidences={"cand-jev-only": 0.99},
            need_skill=False, need_procedure=False, text_only_sufficient=False,
            usage=JevUsageReport(input_tokens=1_000, output_tokens=50),
        )
    )
    out_next = engine.select(
        _task(c_local, c_jev, delivery_id="del-next"), deadline_ns=clock.monotonic_ns() + 100_000_000,
    )
    assert out_next.trace.cache_hit is False
    assert len(transport.calls) == 2

    # Late OK response with missing usage MUST retain max-request reservation without mutating delivery.
    late_ok_unk = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200,
        selected_candidate_ids=("cand-jev-only",), candidate_confidences={"cand-jev-only": 0.99},
        need_skill=False, need_procedure=False, text_only_sufficient=False, usage=None,
    )
    transport.enqueue(
        ScriptedJevOutcome(
            status=JevTransportStatus.TIMEOUT, elapsed_ns=50_000_000, late_response_after_timeout=late_ok_unk,
        ),
    )
    out3 = engine.select(
        _task(c_local, c_jev, delivery_id="del-late-unk", description="Late unknown usage task"),
        deadline_ns=clock.monotonic_ns() + 100_000_000,
    )
    inv3_id = out3.invocations[0].invocation_id
    digest3 = out3.delivery.delivery_digest
    res3 = transport.deliver_late_response(inv3_id, engine.on_late_response)
    assert res3 is not None
    finalized3 = engine.finalized_delivery("del-late-unk")
    assert finalized3 is not None and finalized3.delivery_digest == digest3
    rec3 = next(r for r in accounting.list_invocations() if r.invocation_id == inv3_id)
    assert rec3.late_response_recorded is True
    assert rec3.state is InvocationState.OUTCOME_UNKNOWN
    assert rec3.reserved_cost_usd == JEV_MAX_REQUEST_COST_USD


class _HookTransport:
    def __init__(
        self,
        inner: StubJevTransport,
        before_send: Callable[[int, JevOutboundPayload, str], object] | None = None,
        override_response: Callable[[int, str], JevTransportResponse] | None = None,
    ) -> None:
        self._inner = inner
        self._before_send = before_send
        self._override_response = override_response
        self._count = 0

    def send(self, payload: JevOutboundPayload, *, invocation_id: str, deadline_ns: int) -> JevTransportResponse:
        self._count += 1
        if self._before_send is not None:
            self._before_send(self._count, payload, invocation_id)
        if self._override_response is not None:
            return self._override_response(self._count, invocation_id)
        return self._inner.send(payload, invocation_id=invocation_id, deadline_ns=deadline_ns)


class _HookPolicy:
    def __init__(
        self,
        inner: InMemoryJevPolicyStore,
        *,
        on_snapshot: Callable[[int, JevPolicySnapshot], JevPolicySnapshot] | None = None,
        on_restrict: Callable[[int, LineageRef, bool], bool] | None = None,
    ) -> None:
        self._inner = inner
        self._on_snapshot = on_snapshot
        self._on_restrict = on_restrict
        self.snapshot_calls = 0
        self.restrict_calls = 0

    def reset_counters(self) -> None:
        self.snapshot_calls = 0
        self.restrict_calls = 0

    def current_snapshot(self) -> JevPolicySnapshot:
        self.snapshot_calls += 1
        snap = self._inner.current_snapshot()
        if self._on_snapshot is not None:
            return self._on_snapshot(self.snapshot_calls, snap)
        return snap

    def is_restricted(self, ref: LineageRef) -> bool:
        self.restrict_calls += 1
        res = self._inner.is_restricted(ref)
        if self._on_restrict is not None:
            return self._on_restrict(self.restrict_calls, ref, res)
        return res


def test_f1_429_529_unknown_vs_zero_usage_budget_and_resettlement_guards() -> None:
    r429_unk = ScriptedJevOutcome(status=JevTransportStatus.RATE_LIMITED, http_status=429, usage=None)
    r200 = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200,
        selected_candidate_ids=("cand-1",), candidate_confidences={"cand-1": 0.90},
        need_skill=False, need_procedure=False, text_only_sufficient=False,
        usage=JevUsageReport(input_tokens=600, output_tokens=20),
    )
    # 0.0027 cap: 429(unknown=0.002688) + 200(settled=0.0000252) = 0.0027132 >= 0.0027 -> next call blocked!
    engine, _pol, accounting, _tr, clock = _engine(
        jev_enabled=True, monthly_cap_usd="0.0027", outcomes=(r429_unk, r200, r200),
    )
    c1 = _cand("cand-1", score=0.45)

    out1 = engine.select(_task(c1, delivery_id="del-1"), deadline_ns=clock.monotonic_ns() + 10**9)
    assert out1.delivery.selector_path is SelectorPath.JEV
    assert out1.invocations[0].state is InvocationState.OUTCOME_UNKNOWN
    assert out1.invocations[1].state is InvocationState.SETTLED
    assert accounting.period_summary(_PERIOD).committed_total_usd == "0.0027132"

    out_blocked = engine.select(_task(c1, delivery_id="del-blocked", description="Second task"),
                                deadline_ns=clock.monotonic_ns() + 10**9)
    assert out_blocked.delivery.selector_path is SelectorPath.RULES
    assert out_blocked.trace.stop_reason is JevPolicyStopReason.BUDGET_EXHAUSTED

    # Reconciling unknown 429 to 0 tokens frees reserved capacity so call 3 runs cleanly.
    accounting.reconcile_invocation(out1.invocations[0].invocation_id, input_tokens=0, output_tokens=0)
    out_ok = engine.select(_task(c1, delivery_id="del-after-rec", description="Second task"),
                           deadline_ns=clock.monotonic_ns() + 10**9)
    assert out_ok.delivery.selector_path is SelectorPath.JEV

    # Explicit JevUsageReport(0, 0) settles at 0 cleanly instead of OUTCOME_UNKNOWN.
    r429_zero = ScriptedJevOutcome(
        status=JevTransportStatus.RATE_LIMITED, http_status=429, usage=JevUsageReport(0, 0),
    )
    eng_z, _pz, acc_z, _tz, clk_z = _engine(jev_enabled=True, outcomes=(r429_zero, r200))
    out_z = eng_z.select(_task(c1), deadline_ns=clk_z.monotonic_ns() + 10**9)
    assert out_z.invocations[0].state is InvocationState.SETTLED
    assert out_z.invocations[0].settled_cost_usd == "0"
    assert out_z.invocations[0].reserved_cost_usd == "0"

    # Settled invocations cannot be overwritten by settle, mark_outcome_unknown, or duplicate late response.
    settled_id = out_z.invocations[0].invocation_id
    with pytest.raises(BrainError) as exc_res:
        acc_z.settle_invocation(
            settled_id, outcome="ok", usage=JevUsageReport(10, 0), pinned_price_per_million_usd="0.042",
        )
    assert exc_res.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(BrainError) as exc_unk:
        acc_z.mark_outcome_unknown(settled_id)
    assert exc_unk.value.code is ErrorCode.INVALID_INPUT
    late_resp = JevTransportResponse(
        invocation_id=settled_id, status=JevTransportStatus.OK, http_status=200,
        selected_candidate_ids=("cand-1",), candidate_confidences={"cand-1": 0.9},
        usage=JevUsageReport(100, 0),
    )
    with pytest.raises(BrainError) as exc_late_dup:
        eng_z.on_late_response(settled_id, late_resp)
    assert exc_late_dup.value.code is ErrorCode.INVALID_INPUT

    # Even when first late response has usage=None (stays OUTCOME_UNKNOWN), a duplicate on_late_response raises!
    late_unk = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200, selected_candidate_ids=("cand-1",),
        candidate_confidences={"cand-1": 0.9}, usage=None,
    )
    eng_l, _pl, _al, tr_l, clk_l = _engine(
        jev_enabled=True,
        outcomes=(ScriptedJevOutcome(status=JevTransportStatus.TIMEOUT, late_response_after_timeout=late_unk),),
    )
    out_l = eng_l.select(_task(c1), deadline_ns=clk_l.monotonic_ns() + 10**9)
    timeout_id = out_l.invocations[0].invocation_id
    assert tr_l.deliver_late_response(timeout_id, eng_l.on_late_response) is not None
    dup_payload = JevTransportResponse(
        invocation_id=timeout_id, status=JevTransportStatus.OK, http_status=200,
        selected_candidate_ids=("cand-1",), candidate_confidences={"cand-1": 0.9}, usage=JevUsageReport(100, 0),
    )
    with pytest.raises(BrainError) as exc_dup_unk:
        eng_l.on_late_response(timeout_id, dup_payload)
    assert exc_dup_unk.value.code is ErrorCode.INVALID_INPUT


def test_f1_timeout_and_transport_exception_release_inflight_slots() -> None:
    clock = StubMonotonicClock(initial_ns=1_000_000_000)
    policy = InMemoryJevPolicyStore(
        jev_enabled=True, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)}, max_concurrent=1,
    )
    accounting = InMemoryJevAccountingStore()
    ok_resp = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200, selected_candidate_ids=("cand-1",),
        candidate_confidences={"cand-1": 0.91}, need_skill=False, need_procedure=False, text_only_sufficient=False,
        usage=JevUsageReport(input_tokens=200, output_tokens=10),
    )
    stub = StubJevTransport(
        (ScriptedJevOutcome(status=JevTransportStatus.TIMEOUT, late_response_after_timeout=None), ok_resp, ok_resp),
        clock=clock,
    )

    def _boom_on_call_3(call_no: int, _payload: JevOutboundPayload, _inv: str) -> None:
        if call_no == 3:
            raise RuntimeError("transient transport exception")

    hook_tr = _HookTransport(stub, before_send=_boom_on_call_3)
    engine = JevSelectionPolicyEngine(
        policy_port=policy, accounting_port=accounting, transport=hook_tr, clock=clock, advance_ns=clock.advance,
    )
    c1 = _cand("cand-1", score=0.45)

    out_to = engine.select(_task(c1, delivery_id="del-1"), deadline_ns=clock.monotonic_ns() + 10**9)
    assert out_to.trace.stop_reason is JevPolicyStopReason.DEADLINE_EXCEEDED
    assert out_to.invocations[0].state is InvocationState.OUTCOME_UNKNOWN

    # max_concurrent=1 MUST still admit next call after TIMEOUT without deadlock.
    out_after_to = engine.select(_task(c1, delivery_id="del-2", description="After timeout"),
                                 deadline_ns=clock.monotonic_ns() + 10**9)
    assert out_after_to.delivery.selector_path is SelectorPath.JEV

    # Transport raising RuntimeError releases _in_flight, marks OUTCOME_UNKNOWN, and falls back cleanly.
    out_err = engine.select(_task(c1, delivery_id="del-3", description="After exc"),
                            deadline_ns=clock.monotonic_ns() + 10**9)
    assert out_err.delivery.selector_path is SelectorPath.RULES
    assert out_err.trace.stop_reason is JevPolicyStopReason.TRANSPORT_ERROR
    assert out_err.invocations[0].state is InvocationState.OUTCOME_UNKNOWN
    assert out_err.invocations[0].reserved_cost_usd == JEV_MAX_REQUEST_COST_USD

    out_after_err = engine.select(_task(c1, delivery_id="del-4", description="Final"),
                                  deadline_ns=clock.monotonic_ns() + 10**9)
    assert out_after_err.delivery.selector_path is SelectorPath.JEV


def test_f2_policy_unavailable_and_cache_key_binds_threshold_and_l1() -> None:
    clock = StubMonotonicClock(initial_ns=1_000_000_000)
    raw_policy = InMemoryJevPolicyStore(
        jev_enabled=True, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
    )
    accounting = InMemoryJevAccountingStore()
    ok_resp = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200, selected_candidate_ids=("cand-1",),
        candidate_confidences={"cand-1": 0.70}, need_skill=False, need_procedure=False, text_only_sufficient=False,
        usage=JevUsageReport(input_tokens=200, output_tokens=10),
    )
    transport = StubJevTransport((ok_resp, ok_resp, ok_resp), clock=clock)
    fail_mode = {"fail": True}

    def _maybe_fail(_n: int, snap: JevPolicySnapshot) -> JevPolicySnapshot:
        if fail_mode["fail"]:
            raise BrainError(ErrorCode.STORE_BUSY, "policy store unavailable")
        return snap

    hook_policy = _HookPolicy(raw_policy, on_snapshot=_maybe_fail)
    engine = JevSelectionPolicyEngine(
        policy_port=hook_policy, accounting_port=accounting, transport=transport, clock=clock, advance_ns=clock.advance,
    )
    c_v1 = _cand("cand-1", score=0.45, l1="L1 version one")

    out_unavail = engine.select(_task(c_v1, delivery_id="del-unavail"), deadline_ns=clock.monotonic_ns() + 10**9)
    assert transport.calls == ()
    assert out_unavail.delivery.selector_path is SelectorPath.RULES
    assert out_unavail.delivery.selector_reason is SelectorReason.PROVIDER_UNAVAILABLE
    assert out_unavail.trace.stop_reason is JevPolicyStopReason.POLICY_UNAVAILABLE

    p_cls = JevOutboundPayload(JevRequestKind.CLASSIFY_CORRECTION, JEV_PINNED_MODEL, filtered_user_message="msg")
    resp_unavail, stop_unavail, inv_unavail = engine.send_allowlisted_request(
        p_cls, period_key=_PERIOD, deadline_ns=clock.monotonic_ns() + 10**9,
        sources=[(frozenset({_ref("owner-1", "repo-ok", "msg", "m1")}), False, False)],
    )
    assert resp_unavail is None and inv_unavail == () and stop_unavail is JevPolicyStopReason.POLICY_UNAVAILABLE
    with pytest.raises(BrainError) as exc_enq:
        engine.enqueue_select(_task(c_v1), deadline_ns=clock.monotonic_ns() + 10**9)
    assert exc_enq.value.code is ErrorCode.STORE_BUSY

    # Recover policy store and verify cache key misses on confidence_threshold or l1_description changes.
    fail_mode["fail"] = False
    out1 = engine.select(_task(c_v1, delivery_id="del-1", threshold=0.30), deadline_ns=clock.monotonic_ns() + 10**9)
    assert out1.trace.cache_hit is False and len(transport.calls) == 1
    out2 = engine.select(_task(c_v1, delivery_id="del-2", threshold=0.80), deadline_ns=clock.monotonic_ns() + 10**9)
    assert out2.trace.cache_hit is False and len(transport.calls) == 2
    assert out2.delivery.items == ()  # 0.70 confidence filtered out at 0.80 threshold!
    c_v2 = _cand("cand-1", score=0.45, l1="L1 version two changed")
    out3 = engine.select(_task(c_v2, delivery_id="del-3", threshold=0.30), deadline_ns=clock.monotonic_ns() + 10**9)
    assert out3.trace.cache_hit is False and len(transport.calls) == 3


def test_f2_midflight_revocation_aborts_request2_and_blocks_cache_and_cache_hits() -> None:
    clock = StubMonotonicClock(initial_ns=1_000_000_000)
    raw_policy = InMemoryJevPolicyStore(
        jev_enabled=True, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
    )
    accounting = InMemoryJevAccountingStore()
    c_ref = _ref("owner-1", "repo-ok", "skill", "cand-1")
    c1 = _cand("cand-1", score=0.50, lineage=frozenset({c_ref}), l1="L1 text")

    ok_select_need_skill = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200,
        selected_candidate_ids=("cand-1",), candidate_confidences={"cand-1": 0.90},
        need_skill=True, need_procedure=True, text_only_sufficient=False,
        usage=JevUsageReport(input_tokens=200, output_tokens=10),
    )
    ok_rerank = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200,
        selected_candidate_ids=("cand-1",), candidate_confidences={"cand-1": 0.95},
        usage=JevUsageReport(input_tokens=250, output_tokens=10),
    )

    # 1. Disable Jev mid-flight during Request 2 (RERANK) -> abort JEV completely (no Req1 fallback, no cache!).
    stub1 = StubJevTransport((ok_select_need_skill, ok_rerank, ok_select_need_skill), clock=clock)
    tr1 = _HookTransport(
        stub1, before_send=lambda call_no, _p, _i: raw_policy.set_jev_enabled(False) if call_no == 2 else None,
    )
    eng1 = JevSelectionPolicyEngine(
        policy_port=raw_policy, accounting_port=accounting, transport=tr1, clock=clock, advance_ns=clock.advance,
    )
    out_r2 = eng1.select(_task(c1, delivery_id="del-r2"), deadline_ns=clock.monotonic_ns() + 10**9)
    assert out_r2.delivery.selector_path is SelectorPath.RULES
    assert out_r2.trace.stop_reason is JevPolicyStopReason.JEV_DISABLED
    raw_policy.set_jev_enabled(True)
    # Must NOT have cached Request 1 despite Request 1 succeeding earlier.
    assert eng1.select(_task(c1, delivery_id="del-r2-after"),
                       deadline_ns=clock.monotonic_ns() + 10**9).trace.cache_hit is False

    # 2. Restrict ref during Request 1 mid-flight -> Step 6 blocks Delivery (epoch changed) & avoids polluting cache.
    raw_policy2 = InMemoryJevPolicyStore(
        jev_enabled=True, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
    )
    ok_no_skill = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200, selected_candidate_ids=("cand-1",),
        candidate_confidences={"cand-1": 0.90}, need_skill=False, need_procedure=False, text_only_sufficient=False,
        usage=JevUsageReport(input_tokens=200, output_tokens=10),
    )
    stub2 = StubJevTransport((ok_no_skill,), clock=clock)
    tr2 = _HookTransport(stub2, before_send=lambda _n, _p, _i: raw_policy2.restrict_ref(c_ref))
    eng2 = JevSelectionPolicyEngine(
        policy_port=raw_policy2, accounting_port=accounting, transport=tr2, clock=clock, advance_ns=clock.advance,
    )
    out_r1 = eng2.select(_task(c1, delivery_id="del-r1"), deadline_ns=clock.monotonic_ns() + 10**9)
    assert out_r1.delivery.selector_path is SelectorPath.RULES
    assert out_r1.trace.stop_reason is JevPolicyStopReason.POLICY_EPOCH_CHANGED

    # Same-epoch restriction discovered at Step 6 stops specifically with EGRESS_INELIGIBLE.
    raw_policy2b = InMemoryJevPolicyStore(
        jev_enabled=True, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
    )
    hook_pol2b = _HookPolicy(
        raw_policy2b,
        on_restrict=lambda n, ref, res: (True if n >= 3 and ref == c_ref else res),
    )
    stub2b = StubJevTransport((ok_no_skill,), clock=clock)
    eng2b = JevSelectionPolicyEngine(
        policy_port=hook_pol2b, accounting_port=accounting, transport=stub2b, clock=clock, advance_ns=clock.advance,
    )
    out_r1_eg = eng2b.select(_task(c1, delivery_id="del-r1-eg"), deadline_ns=clock.monotonic_ns() + 10**9)
    assert out_r1_eg.delivery.selector_path is SelectorPath.RULES
    assert out_r1_eg.trace.stop_reason is JevPolicyStopReason.EGRESS_INELIGIBLE

    # 3. Cache-hit Step 6 live verification: disable on 2nd snapshot read inside engine.select after cache populate.
    raw_policy3 = InMemoryJevPolicyStore(
        jev_enabled=True, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
    )
    flip_state = {"disable_step6": False}

    def _flip_step6(call_no: int, snap: JevPolicySnapshot) -> JevPolicySnapshot:
        if flip_state["disable_step6"] and call_no >= 2:
            return JevPolicySnapshot(
                policy_epoch=snap.policy_epoch, jev_enabled=False, repo_policies=snap.repo_policies,
                monthly_cap_usd=snap.monthly_cap_usd, max_concurrent=snap.max_concurrent,
                max_queue_depth=snap.max_queue_depth, pinned_model=snap.pinned_model,
                pinned_price_per_million_usd=snap.pinned_price_per_million_usd,
            )
        return snap

    hook_pol3 = _HookPolicy(raw_policy3, on_snapshot=_flip_step6)
    stub3 = StubJevTransport((ok_no_skill,), clock=clock)
    eng3 = JevSelectionPolicyEngine(
        policy_port=hook_pol3, accounting_port=accounting, transport=stub3, clock=clock, advance_ns=clock.advance,
    )
    assert eng3.select(_task(c1, delivery_id="del-cache-pop"),
                       deadline_ns=clock.monotonic_ns() + 10**9).delivery.selector_path is SelectorPath.JEV
    hook_pol3.reset_counters()
    flip_state["disable_step6"] = True
    out_hit_revoked = eng3.select(_task(c1, delivery_id="del-cache-hit-revoked"),
                                  deadline_ns=clock.monotonic_ns() + 10**9)
    assert len(stub3.calls) == 1
    assert hook_pol3.snapshot_calls == 2  # Read 1 passed Step 3 + hit cache; Read 2 blocked at Step 6!
    assert out_hit_revoked.delivery.selector_path is SelectorPath.RULES
    assert out_hit_revoked.trace.stop_reason is JevPolicyStopReason.JEV_DISABLED

    # 4. send_allowlisted_request also blocks stale responses if policy_epoch changes mid-flight.
    raw_policy4 = InMemoryJevPolicyStore(
        jev_enabled=True, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
    )
    ok_cls = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200, classification_label="explicit_correction",
        usage=JevUsageReport(input_tokens=150, output_tokens=10),
    )
    tr4 = _HookTransport(
        StubJevTransport((ok_cls,), clock=clock),
        before_send=lambda _n, _p, _i: raw_policy4.bump_policy_epoch(),
    )
    eng4 = JevSelectionPolicyEngine(
        policy_port=raw_policy4, accounting_port=accounting, transport=tr4, clock=clock, advance_ns=clock.advance,
    )
    p_cls = JevOutboundPayload(JevRequestKind.CLASSIFY_CORRECTION, JEV_PINNED_MODEL, filtered_user_message="msg")
    resp_mid, stop_mid, inv_mid = eng4.send_allowlisted_request(
        p_cls, period_key=_PERIOD, deadline_ns=clock.monotonic_ns() + 10**9,
        sources=[(frozenset({c_ref}), False, False)],
    )
    assert resp_mid is None
    assert stop_mid is JevPolicyStopReason.POLICY_EPOCH_CHANGED
    assert len(inv_mid) == 1


def test_f3_outbound_token_cap_snapshot_validation_and_all_confidence_scores() -> None:
    # Oversized SELECT (> JEV_MAX_REQUEST_TOKENS = 64_000 estimated tokens) fails closed.
    big_cands = tuple(
        JevAllowlistedCandidate(f"cand-{i:03d}", "skill", "x" * 1900)
        for i in range(140)
    )
    assert sum(len(c.l0_text.encode("utf-8")) // 4 for c in big_cands) > JEV_MAX_REQUEST_TOKENS
    with pytest.raises(BrainError) as exc_tok:
        JevOutboundPayload(
            JevRequestKind.SELECT, JEV_PINNED_MODEL,
            filtered_task_description="Choose best skill", repo_label="repo-ok", candidates=big_cands,
        )
    assert exc_tok.value.code is ErrorCode.INVALID_INPUT

    # JevPolicySnapshot validation: non-positive price and repo_policies key mismatch fail closed.
    for bad_price in ("0", "-0.01"):
        with pytest.raises(BrainError) as exc_price:
            JevPolicySnapshot(policy_epoch=1, jev_enabled=True, pinned_price_per_million_usd=bad_price)
        assert exc_price.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(BrainError) as exc_repo:
        JevPolicySnapshot(
            policy_epoch=1, jev_enabled=True,
            repo_policies={"wrong-key": _policy("repo-ok", "owner-1", egress=True)},
        )
    assert exc_repo.value.code is ErrorCode.INVALID_INPUT

    # Engine validates ALL entries of candidate_confidences, even unselected ones (unknown ID / >1.0 / NaN / bool).
    bad_confs: list[dict[str, float]] = [
        {"cand-1": 0.9, "not-in-pool": 0.5},
        {"cand-1": 0.9, "cand-2": 1.5},
        {"cand-1": 0.9, "cand-2": float("nan")},
    ]
    c1, c2 = _cand("cand-1", score=0.45), _cand("cand-2", score=0.40)
    for conf_map in bad_confs:
        outcome = ScriptedJevOutcome(
            status=JevTransportStatus.OK, http_status=200,
            selected_candidate_ids=("cand-1",), candidate_confidences=conf_map,
            need_skill=False, need_procedure=False, text_only_sufficient=False,
            usage=JevUsageReport(100, 10),
        )
        eng, _pol, _acc, _tr, clk = _engine(jev_enabled=True, outcomes=(outcome,))
        out = eng.select(_task(c1, c2), deadline_ns=clk.monotonic_ns() + 10**9)
        assert out.delivery.selector_path is SelectorPath.RULES
        assert out.trace.stop_reason is JevPolicyStopReason.INVALID_RESPONSE

    # Bool confidence passed in transport response is normalized to NaN and rejected as INVALID_RESPONSE.
    resp_bool = JevTransportResponse(
        invocation_id="inv-b", status=JevTransportStatus.OK, http_status=200,
        selected_candidate_ids=("cand-1",), candidate_confidences={"cand-1": 0.9, "cand-2": True},
        need_skill=False, need_procedure=False, text_only_sufficient=False,
        usage=JevUsageReport(100, 10),
    )
    assert resp_bool.candidate_confidences["cand-2"] != resp_bool.candidate_confidences["cand-2"]  # NaN!
    clk_b = StubMonotonicClock(initial_ns=1_000_000_000)
    pol_b = InMemoryJevPolicyStore(
        jev_enabled=True, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
    )
    acc_b = InMemoryJevAccountingStore()
    tr_b = _HookTransport(
        StubJevTransport((), clock=clk_b),
        override_response=lambda _n, inv_id: JevTransportResponse(
            invocation_id=inv_id, status=JevTransportStatus.OK, http_status=200,
            selected_candidate_ids=("cand-1",), candidate_confidences={"cand-1": 0.9, "cand-2": True},
            need_skill=False, need_procedure=False, text_only_sufficient=False, usage=JevUsageReport(100, 10),
        ),
    )
    eng_b = JevSelectionPolicyEngine(
        policy_port=pol_b, accounting_port=acc_b, transport=tr_b, clock=clk_b, advance_ns=clk_b.advance,
    )
    out_bool = eng_b.select(_task(c1, c2), deadline_ns=clk_b.monotonic_ns() + 10**9)
    assert out_bool.delivery.selector_path is SelectorPath.RULES
    assert out_bool.trace.stop_reason is JevPolicyStopReason.INVALID_RESPONSE


def test_r1_f3_deadline_enforced_on_cache_hit_queued_and_allowlisted_step6() -> None:
    ok_resp = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200,
        selected_candidate_ids=("cand-1",), candidate_confidences={"cand-1": 0.90},
        need_skill=False, need_procedure=False, text_only_sufficient=False,
        usage=JevUsageReport(input_tokens=200, output_tokens=10),
    )
    engine, _pol, _acc, transport, clock = _engine(jev_enabled=True, outcomes=(ok_resp,))
    c1 = _cand("cand-1", score=0.45)

    # Populate cache first.
    out_pop = engine.select(_task(c1, delivery_id="del-pop"), deadline_ns=clock.monotonic_ns() + 10**9)
    assert out_pop.delivery.selector_path is SelectorPath.JEV
    assert len(transport.calls) == 1

    # Positive twin: cache hit before deadline returns JEV_SELECTED.
    out_hit_ok = engine.select(_task(c1, delivery_id="del-hit-ok"), deadline_ns=clock.monotonic_ns() + 100)
    assert out_hit_ok.delivery.selector_path is SelectorPath.JEV
    assert out_hit_ok.trace.cache_hit is True
    assert len(transport.calls) == 1

    # Negative twin: cache hit with expired deadline falls back to RULES / DEADLINE_EXCEEDED.
    out_hit_exp = engine.select(_task(c1, delivery_id="del-hit-exp"), deadline_ns=clock.monotonic_ns())
    assert out_hit_exp.delivery.selector_path is SelectorPath.RULES
    assert out_hit_exp.delivery.selector_reason is SelectorReason.JEV_DEADLINE
    assert out_hit_exp.trace.stop_reason is JevPolicyStopReason.DEADLINE_EXCEEDED
    assert out_hit_exp.trace.cache_hit is False
    assert len(transport.calls) == 1

    # Queued selection whose deadline expires before dispatch on a cached key also falls back cleanly.
    queued = engine.enqueue_select(_task(c1, delivery_id="del-q-exp"), deadline_ns=clock.monotonic_ns() + 50)
    clock.advance(50)
    out_q_exp = engine.dispatch_queued_select(queued)
    assert out_q_exp.delivery.selector_path is SelectorPath.RULES
    assert out_q_exp.trace.stop_reason is JevPolicyStopReason.DEADLINE_EXCEEDED
    assert len(transport.calls) == 1

    # send_allowlisted_request whose clock crosses deadline during transport stops at Step 6.
    ok_cls = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200, classification_label="explicit_correction",
        elapsed_ns=100, usage=JevUsageReport(100, 10),
    )
    transport.enqueue(ok_cls)
    p_cls = JevOutboundPayload(JevRequestKind.CLASSIFY_CORRECTION, JEV_PINNED_MODEL, filtered_user_message="msg")
    lin_ok = frozenset({_ref("owner-1", "repo-ok", "msg", "m1")})
    resp_dl, stop_dl, inv_dl = engine.send_allowlisted_request(
        p_cls, period_key=_PERIOD, deadline_ns=clock.monotonic_ns() + 100, sources=[(lin_ok, False, False)],
    )
    assert resp_dl is None
    assert stop_dl is JevPolicyStopReason.DEADLINE_EXCEEDED
    assert len(inv_dl) == 1


def test_r1_f5_delivery_id_immutable_and_rerank_drops_omitted_skills() -> None:
    ok_s1 = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200,
        selected_candidate_ids=("skill-drop", "skill-keep", "les-keep"),
        candidate_confidences={"skill-drop": 0.92, "skill-keep": 0.70, "les-keep": 0.65},
        need_skill=True, need_procedure=True, text_only_sufficient=False,
        usage=JevUsageReport(300, 20),
    )
    ok_r2 = ScriptedJevOutcome(
        status=JevTransportStatus.OK, http_status=200,
        selected_candidate_ids=("skill-keep",),
        candidate_confidences={"skill-keep": 0.88, "skill-drop": 0.12},
        usage=JevUsageReport(250, 10),
    )
    engine, _pol, _acc, transport, clock = _engine(jev_enabled=True, outcomes=(ok_s1, ok_r2))
    s_drop = _cand("skill-drop", score=0.40, l1="L1 drop")
    s_keep = _cand("skill-keep", score=0.40, l1="L1 keep")
    l_keep = SelectionCandidateRecord(
        candidate_id="les-keep", kind="lesson", title="Lesson keep", l0_text="Safe lesson", l0_tokens=20,
        local_score=0.40, lineage=frozenset({_ref("owner-1", "repo-ok", "lesson", "les-keep")}),
    )

    out = engine.select(_task(s_drop, s_keep, l_keep, delivery_id="del-immutable"),
                        deadline_ns=clock.monotonic_ns() + 10**9)
    assert [it.candidate_id for it in out.delivery.items] == ["skill-keep", "les-keep"]
    digest_before = out.delivery.delivery_digest
    assert len(transport.calls) == 2

    # Duplicate select() or queued dispatch with the same delivery_id fails closed without mutating Delivery or sending.
    with pytest.raises(BrainError) as exc_dup:
        engine.select(_task(s_keep, delivery_id="del-immutable"), deadline_ns=clock.monotonic_ns() + 10**9)
    assert exc_dup.value.code is ErrorCode.INVALID_INPUT
    queued_dup = engine.enqueue_select(
        _task(s_keep, delivery_id="del-immutable"), deadline_ns=clock.monotonic_ns() + 10**9,
    )
    with pytest.raises(BrainError) as exc_q_dup:
        engine.dispatch_queued_select(queued_dup)
    assert exc_q_dup.value.code is ErrorCode.INVALID_INPUT
    assert len(transport.calls) == 2
    finalized = engine.finalized_delivery("del-immutable")
    assert finalized is not None and finalized.delivery_digest == digest_before


class _HookedAccountingStore(InMemoryJevAccountingStore):
    def __init__(self, on_reserve: Callable[[int], object]) -> None:
        super().__init__()
        self._on_reserve = on_reserve
        self._count = 0

    def reserve_invocation(
        self,
        *,
        invocation_id: str,
        delivery_id: str | None,
        request_kind: JevRequestKind,
        period_key: str,
        policy_epoch: int,
        max_reservation_usd: str,
        attempt_number: int = 1,
    ) -> JevInvocationAccountingRecord:
        rec = super().reserve_invocation(
            invocation_id=invocation_id,
            delivery_id=delivery_id,
            request_kind=request_kind,
            period_key=period_key,
            policy_epoch=policy_epoch,
            max_reservation_usd=max_reservation_usd,
            attempt_number=attempt_number,
        )
        self._count += 1
        self._on_reserve(self._count)
        return rec


def test_r3_jev_pre_send_boundary_recheck_cancellation_and_accurate_sent_trace() -> None:
    def _ok(sel: tuple[str, ...], confs: dict[str, float], *, need_skill: bool = False) -> ScriptedJevOutcome:
        return ScriptedJevOutcome(
            status=JevTransportStatus.OK, http_status=200, selected_candidate_ids=sel,
            candidate_confidences=confs, need_skill=need_skill, need_procedure=False, text_only_sufficient=False,
            usage=JevUsageReport(input_tokens=200, output_tokens=20),
        )

    c1 = _cand("cand-1", score=0.45, l1="L1 c1")
    c2 = _cand("cand-2", score=0.40, l1="L1 c2")

    # 1. Policy disabled during reserve_invocation -> 0 transport calls, cancelled_unsent, $0 cost, empty sent trace.
    clock1 = StubMonotonicClock(initial_ns=1_000)
    pol1 = InMemoryJevPolicyStore(
        jev_enabled=True, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)}
    )
    acc1 = _HookedAccountingStore(lambda _: pol1.set_jev_enabled(False))
    tr1 = StubJevTransport(outcomes=[_ok(("cand-1",), {"cand-1": 0.9})], clock=clock1)
    eng1 = JevSelectionPolicyEngine(policy_port=pol1, accounting_port=acc1, transport=tr1, clock=clock1)
    out1 = eng1.select(_task(c1, delivery_id="r3-dis"), deadline_ns=2_000)
    assert out1.delivery.selector_path is SelectorPath.RULES
    assert out1.trace.stop_reason is JevPolicyStopReason.JEV_DISABLED
    assert out1.trace.jev_sent_candidate_ids == ()
    assert len(tr1.calls) == 0
    assert len(out1.invocations) == 1 and out1.invocations[0].outcome == "cancelled_unsent"
    assert acc1.period_summary(_PERIOD).committed_total_usd == "0"

    # 2. Clock crosses deadline during reserve_invocation -> 0 transport calls, DEADLINE_EXCEEDED, cancelled_unsent.
    clock2 = StubMonotonicClock(initial_ns=1_000)
    pol2 = InMemoryJevPolicyStore(
        jev_enabled=True, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)}
    )
    acc2 = _HookedAccountingStore(lambda _: clock2.advance(500))
    tr2 = StubJevTransport(outcomes=[_ok(("cand-1",), {"cand-1": 0.9})], clock=clock2)
    eng2 = JevSelectionPolicyEngine(policy_port=pol2, accounting_port=acc2, transport=tr2, clock=clock2)
    out2 = eng2.select(_task(c1, delivery_id="r3-dl"), deadline_ns=1_500)
    assert out2.delivery.selector_path is SelectorPath.RULES
    assert out2.trace.stop_reason is JevPolicyStopReason.DEADLINE_EXCEEDED
    assert out2.trace.jev_sent_candidate_ids == ()
    assert len(tr2.calls) == 0
    assert out2.invocations[0].outcome == "cancelled_unsent"

    # 3. Request 2 rerank: policy_epoch bumps during 2nd reserve_invocation -> only 1 call, 2nd cancelled_unsent.
    clock3 = StubMonotonicClock(initial_ns=1_000)
    pol3 = InMemoryJevPolicyStore(
        jev_enabled=True, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)}
    )
    acc3 = _HookedAccountingStore(lambda n: pol3.bump_policy_epoch() if n == 2 else None)
    tr3 = StubJevTransport(outcomes=[_ok(("cand-1",), {"cand-1": 0.9}, need_skill=True)], clock=clock3)
    eng3 = JevSelectionPolicyEngine(policy_port=pol3, accounting_port=acc3, transport=tr3, clock=clock3)
    out3 = eng3.select(_task(c1, delivery_id="r3-rr"), deadline_ns=5_000)
    assert out3.delivery.selector_path is SelectorPath.RULES
    assert out3.trace.stop_reason is JevPolicyStopReason.POLICY_EPOCH_CHANGED
    assert len(tr3.calls) == 1
    assert out3.trace.jev_sent_candidate_ids == ("cand-1",)
    assert out3.invocations[1].outcome == "cancelled_unsent"

    # 4. Queued dispatch restricted + send_allowlisted_request disabled during reserve_invocation.
    clock4 = StubMonotonicClock(initial_ns=1_000)
    pol4 = InMemoryJevPolicyStore(
        jev_enabled=True, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)}
    )
    acc4 = _HookedAccountingStore(lambda _: pol4.restrict_ref(next(iter(c1.lineage))))
    tr4 = StubJevTransport(outcomes=[_ok(("cand-1",), {"cand-1": 0.9})], clock=clock4)
    eng4 = JevSelectionPolicyEngine(policy_port=pol4, accounting_port=acc4, transport=tr4, clock=clock4)
    q_req = eng4.enqueue_select(_task(c1, delivery_id="r3-q"), deadline_ns=5_000)
    out4 = eng4.dispatch_queued_select(q_req)
    assert out4.trace.stop_reason is JevPolicyStopReason.POLICY_EPOCH_CHANGED
    assert out4.trace.jev_sent_candidate_ids == ()
    assert len(tr4.calls) == 0

    clock5 = StubMonotonicClock(initial_ns=1_000)
    pol5 = InMemoryJevPolicyStore(
        jev_enabled=True, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)}
    )
    acc5 = _HookedAccountingStore(lambda _: pol5.set_jev_enabled(False))
    tr5 = StubJevTransport(
        outcomes=[ScriptedJevOutcome(status=JevTransportStatus.OK, http_status=200, classification_label="ok")],
        clock=clock5,
    )
    eng5 = JevSelectionPolicyEngine(policy_port=pol5, accounting_port=acc5, transport=tr5, clock=clock5)
    p_cls = JevOutboundPayload(JevRequestKind.CLASSIFY_CORRECTION, JEV_PINNED_MODEL, filtered_user_message="msg")
    lin_ok = frozenset({_ref("owner-1", "repo-ok", "msg", "m1")})
    r5, s5, inv5 = eng5.send_allowlisted_request(
        p_cls, period_key=_PERIOD, deadline_ns=5_000, sources=[(lin_ok, False, False)]
    )
    assert r5 is None and s5 is JevPolicyStopReason.JEV_DISABLED
    assert len(tr5.calls) == 0 and inv5[0].outcome == "cancelled_unsent"

    # 5. Trace accuracy across send/retry, cache hit, deadline cutoff, budget cutoff, and concurrency cutoff.
    retry_429 = ScriptedJevOutcome(status=JevTransportStatus.RATE_LIMITED, http_status=429, retry_after_ns=10)
    eng6, pol6, _acc6, tr6, clock6 = _engine(
        jev_enabled=True, outcomes=(retry_429, _ok(("cand-1", "cand-2"), {"cand-1": 0.9, "cand-2": 0.8})),
    )
    out6_send = eng6.select(_task(c1, c2, delivery_id="r3-send"), deadline_ns=clock6.monotonic_ns() + 10**9)
    assert out6_send.delivery.selector_path is SelectorPath.JEV
    assert out6_send.trace.jev_sent_candidate_ids == ("cand-1", "cand-2")
    assert len(tr6.calls) == 2

    out6_hit = eng6.select(_task(c1, c2, delivery_id="r3-hit"), deadline_ns=clock6.monotonic_ns() + 10**9)
    assert out6_hit.trace.cache_hit is True
    assert out6_hit.trace.jev_sent_candidate_ids == ()
    assert len(tr6.calls) == 2

    out6_dl = eng6.select(_task(c1, c2, delivery_id="r3-dl0"), deadline_ns=clock6.monotonic_ns())
    assert out6_dl.trace.stop_reason is JevPolicyStopReason.DEADLINE_EXCEEDED
    assert out6_dl.trace.jev_sent_candidate_ids == ()
    assert len(tr6.calls) == 2

    pol6.set_monthly_cap("0.000001")  # committed spend from out6_send exceeds tiny positive cap -> exhausted
    c3 = _cand("cand-3", score=0.50)
    out6_bgt = eng6.select(_task(c3, delivery_id="r3-bgt"), deadline_ns=clock6.monotonic_ns() + 10**9)
    assert out6_bgt.trace.stop_reason is JevPolicyStopReason.BUDGET_EXHAUSTED
    assert out6_bgt.trace.jev_sent_candidate_ids == ()
    assert len(tr6.calls) == 2

    # 6. Concurrency exhaustion during reserve_invocation cancels cleanly without sending.
    clock7 = StubMonotonicClock(initial_ns=1_000)
    pol7 = InMemoryJevPolicyStore(
        jev_enabled=True, max_concurrent=1, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)}
    )
    eng7_box: list[JevSelectionPolicyEngine] = []
    acc7 = _HookedAccountingStore(lambda _: eng7_box[0]._in_flight.add("other-inflight"))
    tr7 = StubJevTransport(outcomes=[_ok(("cand-1",), {"cand-1": 0.9})], clock=clock7)
    eng7 = JevSelectionPolicyEngine(policy_port=pol7, accounting_port=acc7, transport=tr7, clock=clock7)
    eng7_box.append(eng7)
    out7 = eng7.select(_task(c1, delivery_id="r3-conc"), deadline_ns=5_000)
    assert out7.trace.stop_reason is JevPolicyStopReason.CONCURRENCY_OR_QUEUE_FULL
    assert out7.trace.jev_sent_candidate_ids == ()
    assert len(tr7.calls) == 0 and out7.invocations[0].outcome == "cancelled_unsent"


def test_r4_post_reservation_lookup_failure_and_atomic_concurrency_slot() -> None:
    def _ok(sel: tuple[str, ...], confs: dict[str, float], *, need_skill: bool = False) -> ScriptedJevOutcome:
        return ScriptedJevOutcome(
            status=JevTransportStatus.OK, http_status=200, selected_candidate_ids=sel,
            candidate_confidences=confs, need_skill=need_skill, need_procedure=False, text_only_sufficient=False,
            usage=JevUsageReport(input_tokens=200, output_tokens=20),
        )

    class _FailingRestrictPolicyStore(InMemoryJevPolicyStore):
        def __init__(self, fail_on_call: int, exc_factory: Callable[[], Exception], **kwargs: object) -> None:
            super().__init__(**kwargs)  # type: ignore[arg-type]
            self._fail_on_call = fail_on_call
            self._exc_factory = exc_factory
            self._calls = 0

        def is_restricted(self, ref: LineageRef) -> bool:
            self._calls += 1
            if self._calls == self._fail_on_call:
                raise self._exc_factory()
            return super().is_restricted(ref)

    c1 = _cand("cand-1", score=0.45, l1="L1 c1")
    lin_ok = frozenset({_ref("owner-1", "repo-ok", "msg", "m1")})

    # 1. Post-reservation is_restricted failures (BrainError & OSError) settle reservation as cancelled_unsent ($0).
    # select() calls is_restricted for c1(1), task(2), pre-send [task(3), c1(4)], then post-reservation [task(5), ...].
    for label, fail_call, exc_fn in (
        ("direct_brain_error", 5, lambda: BrainError(ErrorCode.STORE_BUSY, "transient lock")),
        ("direct_os_error", 5, lambda: OSError("disk read failed")),
    ):
        clock = StubMonotonicClock(initial_ns=1_000)
        pol = _FailingRestrictPolicyStore(
            fail_on_call=fail_call, exc_factory=exc_fn, jev_enabled=True,
            repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
        )
        acc = InMemoryJevAccountingStore()
        tr = StubJevTransport(outcomes=[_ok(("cand-1",), {"cand-1": 0.9})], clock=clock)
        eng = JevSelectionPolicyEngine(policy_port=pol, accounting_port=acc, transport=tr, clock=clock)
        out = eng.select(_task(c1, delivery_id=f"r4-{label}"), deadline_ns=5_000)
        assert out.delivery.selector_path is SelectorPath.RULES, label
        assert out.trace.stop_reason is JevPolicyStopReason.POLICY_UNAVAILABLE, label
        assert out.trace.jev_sent_candidate_ids == (), label
        assert len(tr.calls) == 0, label
        assert len(out.invocations) == 1 and out.invocations[0].outcome == "cancelled_unsent", label
        assert Decimal(acc.period_summary(_PERIOD).committed_total_usd) == Decimal("0"), label

    # Request 2 rerank post-reservation lookup error settles 2nd invocation cleanly without blocking Request 1 trace.
    clock_rr = StubMonotonicClock(initial_ns=1_000)
    # Calls: select c1(1)+task(2)+pre(3,4)+post(5,6), rerank pre(7,8), rerank post(9,10) -> fail at 9.
    pol_rr = _FailingRestrictPolicyStore(
        fail_on_call=9, exc_factory=lambda: BrainError(ErrorCode.STORE_BUSY, "rerank lookup error"),
        jev_enabled=True, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
    )
    acc_rr = InMemoryJevAccountingStore()
    tr_rr = StubJevTransport(outcomes=[_ok(("cand-1",), {"cand-1": 0.9}, need_skill=True)], clock=clock_rr)
    eng_rr = JevSelectionPolicyEngine(policy_port=pol_rr, accounting_port=acc_rr, transport=tr_rr, clock=clock_rr)
    out_rr = eng_rr.select(_task(c1, delivery_id="r4-rr"), deadline_ns=5_000)
    assert out_rr.trace.stop_reason is JevPolicyStopReason.POLICY_UNAVAILABLE
    assert len(tr_rr.calls) == 1
    assert out_rr.trace.jev_sent_candidate_ids == ("cand-1",)
    assert out_rr.invocations[1].outcome == "cancelled_unsent"

    # Retry attempt 2 post-reservation lookup error cancels attempt 2 cleanly.
    clock_rt = StubMonotonicClock(initial_ns=1_000)
    # Attempt 1: c1(1)+task(2)+pre(3,4)+post(5,6), Attempt 2: pre(7,8)+post(9,10) -> fail at 9.
    pol_rt = _FailingRestrictPolicyStore(
        fail_on_call=9, exc_factory=lambda: OSError("retry restriction failure"),
        jev_enabled=True, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
    )
    acc_rt = InMemoryJevAccountingStore()
    tr_rt = StubJevTransport(
        outcomes=[ScriptedJevOutcome(status=JevTransportStatus.RATE_LIMITED, http_status=429, retry_after_ns=10)],
        clock=clock_rt,
    )
    eng_rt = JevSelectionPolicyEngine(
        policy_port=pol_rt, accounting_port=acc_rt, transport=tr_rt, clock=clock_rt,
        advance_ns=clock_rt.advance, max_retries=1,
    )
    out_rt = eng_rt.select(_task(c1, delivery_id="r4-rt"), deadline_ns=1_000_000_000)
    assert out_rt.trace.stop_reason is JevPolicyStopReason.POLICY_UNAVAILABLE
    assert len(tr_rt.calls) == 1
    assert out_rt.invocations[1].outcome == "cancelled_unsent"

    # Queued dispatch and allowlisted request post-reservation lookup failures settle as cancelled_unsent ($0).
    def _mk_busy_exc(msg: str) -> Callable[[], Exception]:
        return lambda: BrainError(ErrorCode.STORE_BUSY, msg)

    for kind_lbl, is_q in (("queued", True), ("allowlisted", False)):
        fail_idx = 5 if is_q else 2  # queued mirrors select(); allowlisted calls pre(1) then post(2)
        clock_qa = StubMonotonicClock(initial_ns=1_000)
        pol_qa = _FailingRestrictPolicyStore(
            fail_on_call=fail_idx,
            exc_factory=_mk_busy_exc(f"{kind_lbl} fail"),
            jev_enabled=True, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
        )
        acc_qa = InMemoryJevAccountingStore()
        ok_out = (
            _ok(("cand-1",), {"cand-1": 0.9})
            if is_q
            else ScriptedJevOutcome(status=JevTransportStatus.OK, http_status=200, classification_label="ok")
        )
        tr_qa = StubJevTransport(outcomes=[ok_out], clock=clock_qa)
        eng_qa = JevSelectionPolicyEngine(policy_port=pol_qa, accounting_port=acc_qa, transport=tr_qa, clock=clock_qa)
        if is_q:
            q_req = eng_qa.enqueue_select(_task(c1, delivery_id="r4-qd"), deadline_ns=5_000)
            q_out = eng_qa.dispatch_queued_select(q_req)
            assert q_out.trace.stop_reason is JevPolicyStopReason.POLICY_UNAVAILABLE
            assert q_out.trace.jev_sent_candidate_ids == ()
            assert q_out.invocations[0].outcome == "cancelled_unsent"
        else:
            p_cls = JevOutboundPayload(JevRequestKind.CLASSIFY_CORRECTION, JEV_PINNED_MODEL, filtered_user_message="hi")
            resp_a, stop_a, inv_a = eng_qa.send_allowlisted_request(
                p_cls, period_key=_PERIOD, deadline_ns=5_000, sources=[(lin_ok, False, False)],
            )
            assert resp_a is None and stop_a is JevPolicyStopReason.POLICY_UNAVAILABLE
            assert inv_a[0].outcome == "cancelled_unsent"
        assert len(tr_qa.calls) == 0
        assert Decimal(acc_qa.period_summary(_PERIOD).committed_total_usd) == Decimal("0")

    # 2. Concurrent senders racing for max_concurrent=1: atomic check-and-add guarantees <= 1 active dispatch.
    class _BlockingTransport(StubJevTransport):
        def __init__(
            self, *, entered: threading.Event, release: threading.Event,
            barrier: threading.Barrier | None = None,
            outcomes: Sequence[ScriptedJevOutcome] = (),
            clock: StubMonotonicClock | None = None,
        ) -> None:
            super().__init__(outcomes=outcomes, clock=clock)
            self._clock: StubMonotonicClock | None = clock
            self._entered = entered
            self._release = release
            self._send_barrier = barrier
            self._lock = threading.Lock()
            self._active = 0
            self.peak_in_flight = 0
            self.dispatched_count = 0

        def send(
            self, payload: JevOutboundPayload, *, invocation_id: str, deadline_ns: int,
        ) -> JevTransportResponse:
            with self._lock:
                self.dispatched_count += 1
                self._active += 1
                if self._active > self.peak_in_flight:
                    self.peak_in_flight = self._active
            try:
                self._entered.set()
                if self._send_barrier is not None:
                    self._send_barrier.wait(timeout=2.0)
                self._release.wait(timeout=2.0)
                out = (
                    _ok(("cand-1",), {"cand-1": 0.9})
                    if payload.request_kind is JevRequestKind.SELECT
                    else ScriptedJevOutcome(status=JevTransportStatus.OK, http_status=200, classification_label="ok")
                )
                return StubJevTransport(outcomes=[out], clock=self._clock).send(
                    payload, invocation_id=invocation_id, deadline_ns=deadline_ns,
                )
            finally:
                with self._lock:
                    self._active -= 1

    class _BarrierAccountingStore(InMemoryJevAccountingStore):
        def __init__(self, barrier: threading.Barrier, cancelled: threading.Event) -> None:
            super().__init__()
            self._barrier = barrier
            self._cancelled = cancelled

        def reserve_invocation(
            self, *, invocation_id: str, delivery_id: str | None, request_kind: JevRequestKind,
            period_key: str, policy_epoch: int, max_reservation_usd: str, attempt_number: int = 1,
        ) -> JevInvocationAccountingRecord:
            rec = super().reserve_invocation(
                invocation_id=invocation_id, delivery_id=delivery_id, request_kind=request_kind,
                period_key=period_key, policy_epoch=policy_epoch, max_reservation_usd=max_reservation_usd,
                attempt_number=attempt_number,
            )
            self._barrier.wait(timeout=2.0)
            return rec

        def cancel_unsent_reservation(self, invocation_id: str) -> JevInvocationAccountingRecord:
            rec = super().cancel_unsent_reservation(invocation_id)
            self._cancelled.set()
            return rec

    for race_mode in ("direct_vs_direct", "queued_vs_allowlisted"):
        clock_c = StubMonotonicClock(initial_ns=1_000)
        pol_c = InMemoryJevPolicyStore(
            jev_enabled=True, max_concurrent=1, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
        )
        entered = threading.Event()
        cancelled = threading.Event()
        release = threading.Event()
        acc_c = _BarrierAccountingStore(threading.Barrier(2), cancelled)
        tr_c = _BlockingTransport(entered=entered, release=release, clock=clock_c, outcomes=[])
        eng_c = JevSelectionPolicyEngine(policy_port=pol_c, accounting_port=acc_c, transport=tr_c, clock=clock_c)
        if race_mode == "direct_vs_direct":
            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(eng_c.select, _task(c1, delivery_id="r4-d1"), deadline_ns=5_000)
                f2 = pool.submit(eng_c.select, _task(c1, delivery_id="r4-d2"), deadline_ns=5_000)
                assert entered.wait(timeout=2.0)
                assert cancelled.wait(timeout=2.0)
                release.set()
                o1, o2 = f1.result(timeout=2.0), f2.result(timeout=2.0)
            stops = [o1.trace.stop_reason, o2.trace.stop_reason]
            assert stops.count(None) == 1 and stops.count(JevPolicyStopReason.CONCURRENCY_OR_QUEUE_FULL) == 1
            loser = o1 if o1.trace.stop_reason is JevPolicyStopReason.CONCURRENCY_OR_QUEUE_FULL else o2
            assert loser.trace.jev_sent_candidate_ids == ()
            assert loser.invocations[0].outcome == "cancelled_unsent"
            assert tr_c.dispatched_count == 1
            assert tr_c.peak_in_flight == 1
            assert len(acc_c.list_invocations()) == 2
        else:
            q_item = eng_c.enqueue_select(_task(c1, delivery_id="r4-qa"), deadline_ns=5_000)
            p_allow = JevOutboundPayload(
                JevRequestKind.CLASSIFY_CORRECTION, JEV_PINNED_MODEL, filtered_user_message="classify",
            )
            with ThreadPoolExecutor(max_workers=2) as pool:
                fq = pool.submit(eng_c.dispatch_queued_select, q_item)
                fa = pool.submit(
                    eng_c.send_allowlisted_request, p_allow, period_key=_PERIOD,
                    deadline_ns=5_000, sources=[(lin_ok, False, False)],
                )
                assert entered.wait(timeout=2.0)
                assert cancelled.wait(timeout=2.0)
                release.set()
                oq = fq.result(timeout=2.0)
                _, stop_a, inv_a = fa.result(timeout=2.0)
            both_stops = [oq.trace.stop_reason, stop_a]
            assert both_stops.count(None) == 1
            assert both_stops.count(JevPolicyStopReason.CONCURRENCY_OR_QUEUE_FULL) == 1
            if oq.trace.stop_reason is JevPolicyStopReason.CONCURRENCY_OR_QUEUE_FULL:
                assert oq.invocations[0].outcome == "cancelled_unsent"
            else:
                assert inv_a[0].outcome == "cancelled_unsent"
            assert tr_c.dispatched_count == 1
            assert tr_c.peak_in_flight == 1
            assert len(acc_c.list_invocations()) == 2

    # Positive twin for max_concurrent=2: two concurrent callers overlap in flight without spurious cap rejection.
    clock_p2 = StubMonotonicClock(initial_ns=1_000)
    pol_p2 = InMemoryJevPolicyStore(
        jev_enabled=True, max_concurrent=2, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
    )
    entered_p2 = threading.Event()
    release_p2 = threading.Event()
    release_p2.set()
    tr_p2 = _BlockingTransport(
        entered=entered_p2, release=release_p2, barrier=threading.Barrier(2), clock=clock_p2, outcomes=[],
    )
    eng_p2 = JevSelectionPolicyEngine(
        policy_port=pol_p2, accounting_port=InMemoryJevAccountingStore(), transport=tr_p2, clock=clock_p2,
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        fp1 = pool.submit(eng_p2.select, _task(c1, delivery_id="r5-p2-1"), deadline_ns=5_000)
        fp2 = pool.submit(eng_p2.select, _task(c1, delivery_id="r5-p2-2"), deadline_ns=5_000)
        op1, op2 = fp1.result(timeout=2.0), fp2.result(timeout=2.0)
    assert op1.trace.stop_reason is None and op2.trace.stop_reason is None
    assert tr_p2.dispatched_count == 2 and tr_p2.peak_in_flight == 2

    # 3. Transport error releases the in-flight slot cleanly so next dispatch succeeds (positive twin).
    clock_rel = StubMonotonicClock(initial_ns=1_000)
    pol_rel = InMemoryJevPolicyStore(
        jev_enabled=True, max_concurrent=1, repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
    )
    acc_rel = InMemoryJevAccountingStore()

    class _OnceErrTransport(StubJevTransport):
        def __init__(self, **kwargs: object) -> None:
            super().__init__(**kwargs)  # type: ignore[arg-type]
            self._n = 0

        def send(
            self, payload: JevOutboundPayload, *, invocation_id: str, deadline_ns: int,
        ) -> JevTransportResponse:
            self._n += 1
            if self._n == 1:
                raise OSError("socket reset")
            return super().send(payload, invocation_id=invocation_id, deadline_ns=deadline_ns)

    tr_rel = _OnceErrTransport(outcomes=[_ok(("cand-1",), {"cand-1": 0.9})], clock=clock_rel)
    eng_rel = JevSelectionPolicyEngine(
        policy_port=pol_rel, accounting_port=acc_rel, transport=tr_rel, clock=clock_rel, max_retries=0,
    )
    err_out = eng_rel.select(_task(c1, delivery_id="r4-err1"), deadline_ns=5_000)
    assert err_out.trace.stop_reason is JevPolicyStopReason.TRANSPORT_ERROR
    assert len(eng_rel._in_flight) == 0
    ok_next = eng_rel.select(_task(c1, delivery_id="r4-ok2"), deadline_ns=5_000)
    assert ok_next.delivery.selector_path is SelectorPath.JEV
    assert ok_next.trace.stop_reason is None


def test_r9_concurrent_budget_cutoff_admission_and_shared_store_serialization() -> None:
    """Codex #9 twins: atomic check+admission prevents concurrent requests crossing budget caps."""
    c1 = _cand("cand-1", score=0.45)

    class _BarrierAccountingStore(InMemoryJevAccountingStore):
        def __init__(
            self, pre_barrier: threading.Barrier, res_barrier: threading.Barrier, cancelled: threading.Event
        ) -> None:
            super().__init__()
            self._pre_barrier = pre_barrier
            self._res_barrier = res_barrier
            self._cancelled = cancelled
            self._pre_lock = threading.Lock()
            self._pre_count = 0

        def period_summary(self, period_key: str) -> JevPeriodAccountingSummary:
            summary = super().period_summary(period_key)
            wait_pre = False
            with self._pre_lock:
                if self._pre_count < 2:
                    self._pre_count += 1
                    wait_pre = True
            if wait_pre:
                self._pre_barrier.wait(timeout=2.0)
            return summary

        def reserve_invocation(
            self, *, invocation_id: str, delivery_id: str | None, request_kind: JevRequestKind,
            period_key: str, policy_epoch: int, max_reservation_usd: str, attempt_number: int = 1,
        ) -> JevInvocationAccountingRecord:
            rec = super().reserve_invocation(
                invocation_id=invocation_id, delivery_id=delivery_id, request_kind=request_kind,
                period_key=period_key, policy_epoch=policy_epoch, max_reservation_usd=max_reservation_usd,
                attempt_number=attempt_number,
            )
            self._res_barrier.wait(timeout=2.0)
            return rec

        def cancel_unsent_reservation(self, invocation_id: str) -> JevInvocationAccountingRecord:
            rec = super().cancel_unsent_reservation(invocation_id)
            self._cancelled.set()
            return rec

    class _CountingTransport(StubJevTransport):
        def __init__(
            self,
            *,
            entered: threading.Event,
            release: threading.Event,
            clock: StubMonotonicClock,
            barrier: threading.Barrier | None = None,
        ) -> None:
            super().__init__(outcomes=[], clock=clock)
            self._lock = threading.Lock()
            self._entered = entered
            self._release = release
            self._barrier = barrier
            self.dispatched_count = 0
            self.peak_in_flight = 0
            self._active = 0

        def send(
            self, payload: JevOutboundPayload, *, invocation_id: str, deadline_ns: int,
        ) -> JevTransportResponse:
            with self._lock:
                self.dispatched_count += 1
                self._active += 1
                self.peak_in_flight = max(self.peak_in_flight, self._active)
            try:
                self._entered.set()
                if self._barrier is not None:
                    self._barrier.wait(timeout=2.0)
                self._release.wait(timeout=2.0)
                ok_out = ScriptedJevOutcome(
                    status=JevTransportStatus.OK, http_status=200,
                    selected_candidate_ids=("cand-1",), candidate_confidences={"cand-1": 0.9},
                    need_skill=False, need_procedure=False, text_only_sufficient=False,
                    usage=JevUsageReport(input_tokens=600, output_tokens=20),
                )
                return StubJevTransport(outcomes=[ok_out], clock=self._clock).send(
                    payload, invocation_id=invocation_id, deadline_ns=deadline_ns,
                )
            finally:
                with self._lock:
                    self._active -= 1

    # 1. Hard 100% cap ("0.0025" < "0.002688") & 80% background cutoff ("0.003" * 0.8 = "0.0024")
    for cap_usd, is_bg, exp_stop in (
        ("0.0025", False, JevPolicyStopReason.BUDGET_EXHAUSTED),
        ("0.003", True, JevPolicyStopReason.BACKGROUND_CUTOFF_80PCT),
    ):
        clk = StubMonotonicClock(initial_ns=1_000)
        pol = InMemoryJevPolicyStore(
            jev_enabled=True, max_concurrent=2, monthly_cap_usd=cap_usd,
            repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
        )
        entered = threading.Event()
        cancelled = threading.Event()
        release = threading.Event()
        acc = _BarrierAccountingStore(threading.Barrier(2), threading.Barrier(2), cancelled)
        tr = _CountingTransport(entered=entered, release=release, clock=clk)
        eng = JevSelectionPolicyEngine(policy_port=pol, accounting_port=acc, transport=tr, clock=clk)
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(eng.select, _task(c1, delivery_id="bgt-1", is_background=is_bg), deadline_ns=5_000)
            f2 = pool.submit(eng.select, _task(c1, delivery_id="bgt-2", is_background=is_bg), deadline_ns=5_000)
            assert entered.wait(timeout=2.0)
            assert cancelled.wait(timeout=2.0)
            release.set()
            o1, o2 = f1.result(timeout=2.0), f2.result(timeout=2.0)
        stops = [o1.trace.stop_reason, o2.trace.stop_reason]
        assert stops.count(None) == 1 and stops.count(exp_stop) == 1
        assert tr.dispatched_count == 1
        loser = o1 if o1.trace.stop_reason is exp_stop else o2
        assert loser.invocations[0].outcome == "cancelled_unsent"

    # 2. Two separate engines sharing one accounting store also serialize budget admission cleanly
    clk_s = StubMonotonicClock(initial_ns=1_000)
    pol_s = InMemoryJevPolicyStore(
        jev_enabled=True, max_concurrent=2, monthly_cap_usd="0.0025",
        repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
    )
    entered_s = threading.Event()
    cancelled_s = threading.Event()
    release_s = threading.Event()
    acc_shared = _BarrierAccountingStore(threading.Barrier(2), threading.Barrier(2), cancelled_s)
    tr_s = _CountingTransport(entered=entered_s, release=release_s, clock=clk_s)
    eng_a = JevSelectionPolicyEngine(policy_port=pol_s, accounting_port=acc_shared, transport=tr_s, clock=clk_s)
    eng_b = JevSelectionPolicyEngine(policy_port=pol_s, accounting_port=acc_shared, transport=tr_s, clock=clk_s)
    with ThreadPoolExecutor(max_workers=2) as pool:
        fa = pool.submit(eng_a.select, _task(c1, delivery_id="sh-1"), deadline_ns=5_000)
        fb = pool.submit(eng_b.select, _task(c1, delivery_id="sh-2"), deadline_ns=5_000)
        assert entered_s.wait(timeout=2.0)
        assert cancelled_s.wait(timeout=2.0)
        release_s.set()
        oa, ob = fa.result(timeout=2.0), fb.result(timeout=2.0)
    assert [oa.trace.stop_reason, ob.trace.stop_reason].count(JevPolicyStopReason.BUDGET_EXHAUSTED) == 1
    assert tr_s.dispatched_count == 1

    # 3. Positive twin: ample cap ("0.01") + max_concurrent=2 dispatches both concurrently
    clk_ok = StubMonotonicClock(initial_ns=1_000)
    pol_ok = InMemoryJevPolicyStore(
        jev_enabled=True, max_concurrent=2, monthly_cap_usd="0.01",
        repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
    )
    release_ok = threading.Event()
    release_ok.set()
    tr_ok = _CountingTransport(
        entered=threading.Event(), release=release_ok, clock=clk_ok, barrier=threading.Barrier(2)
    )
    eng_ok = JevSelectionPolicyEngine(
        policy_port=pol_ok, accounting_port=InMemoryJevAccountingStore(), transport=tr_ok, clock=clk_ok
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        p1 = pool.submit(
            eng_ok.select, _task(c1, delivery_id="pos-1", description="Positive task 1"), deadline_ns=5_000
        )
        p2 = pool.submit(
            eng_ok.select, _task(c1, delivery_id="pos-2", description="Positive task 2"), deadline_ns=5_000
        )
        r_ok1, r_ok2 = p1.result(timeout=2.0), p2.result(timeout=2.0)
    assert r_ok1.trace.stop_reason is None and r_ok2.trace.stop_reason is None
    assert tr_ok.dispatched_count == 2 and tr_ok.peak_in_flight == 2


def test_r10_denied_invocation_lifecycle_and_post_admission_policy_recheck() -> None:
    """Codex F7 twins: denied-ID reuse rejected & live policy flip inside commit_budget_admission aborts pre-send."""
    # 1. Denied & admitted invocation lifecycle guards
    acc = InMemoryJevAccountingStore()
    acc.reserve_invocation(
        invocation_id="inv-seed", delivery_id="d-0", request_kind=JevRequestKind.SELECT,
        period_key=_PERIOD, policy_epoch=1, max_reservation_usd="0.005",
    )
    assert acc.commit_budget_admission("inv-seed", monthly_cap_usd="0.01", is_background=False) is None
    with pytest.raises(BrainError) as exc_double_adm:
        acc.commit_budget_admission("inv-seed", monthly_cap_usd="0.01", is_background=False)
    assert exc_double_adm.value.code is ErrorCode.INVALID_INPUT

    acc.reserve_invocation(
        invocation_id="inv-den", delivery_id="d-1", request_kind=JevRequestKind.SELECT,
        period_key=_PERIOD, policy_epoch=1, max_reservation_usd="0.005",
    )
    den_stop = acc.commit_budget_admission("inv-den", monthly_cap_usd="0.004", is_background=False)
    assert den_stop is JevPolicyStopReason.BUDGET_EXHAUSTED
    for fn in (
        lambda: acc.commit_budget_admission("inv-den", monthly_cap_usd="1.00", is_background=False),
        lambda: acc.settle_invocation(
            "inv-den", outcome="ok", usage=JevUsageReport(10, 5), pinned_price_per_million_usd="0.15"
        ),
        lambda: acc.mark_outcome_unknown("inv-den"),
    ):
        with pytest.raises(BrainError) as exc_den:
            fn()
        assert exc_den.value.code is ErrorCode.INVALID_INPUT

    # 2. Policy flips during commit_budget_admission abort with 0 transport sends and free _in_flight + reservation
    c1 = _cand("cand-1", score=0.45)

    class _FlippingAccountingStore(InMemoryJevAccountingStore):
        def __init__(self, on_commit: Callable[[], None]) -> None:
            super().__init__()
            self._on_commit = on_commit

        def commit_budget_admission(
            self, invocation_id: str, *, monthly_cap_usd: str, is_background: bool,
        ) -> JevPolicyStopReason | None:
            res = super().commit_budget_admission(
                invocation_id, monthly_cap_usd=monthly_cap_usd, is_background=is_background
            )
            self._on_commit()
            return res

    def _disable_jev(store: InMemoryJevPolicyStore) -> None:
        store.set_jev_enabled(False)

    def _bump_epoch(store: InMemoryJevPolicyStore) -> None:
        store.bump_policy_epoch()

    flips: tuple[tuple[JevPolicyStopReason, Callable[[InMemoryJevPolicyStore], None]], ...] = (
        (JevPolicyStopReason.JEV_DISABLED, _disable_jev),
        (JevPolicyStopReason.POLICY_EPOCH_CHANGED, _bump_epoch),
    )
    for expected_stop, flip_fn in flips:
        clk = StubMonotonicClock(initial_ns=1_000)
        pol = InMemoryJevPolicyStore(
            jev_enabled=True, max_concurrent=1, monthly_cap_usd="0.05",
            repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
        )

        def _do_flip(
            store: InMemoryJevPolicyStore = pol, fn: Callable[[InMemoryJevPolicyStore], None] = flip_fn,
        ) -> None:
            fn(store)

        flip_acc = _FlippingAccountingStore(_do_flip)
        tr = StubJevTransport(
            outcomes=[
                ScriptedJevOutcome(
                    status=JevTransportStatus.OK, http_status=200, selected_candidate_ids=("cand-1",),
                    candidate_confidences={"cand-1": 0.9}, need_skill=False, need_procedure=False,
                    text_only_sufficient=False, usage=JevUsageReport(100, 10),
                )
            ],
            clock=clk,
        )
        eng = JevSelectionPolicyEngine(policy_port=pol, accounting_port=flip_acc, transport=tr, clock=clk)
        out = eng.select(_task(c1, delivery_id=f"f7-{expected_stop.value}"), deadline_ns=5_000)
        assert out.delivery.selector_path is SelectorPath.RULES
        assert out.trace.stop_reason is expected_stop
        assert len(tr.calls) == 0 and len(eng._in_flight) == 0
        assert out.invocations[0].outcome == "cancelled_unsent"

    # R11-5: port calls never hold _concurrency_lock; post-is_restricted & budget-deadline expiry fail closed.
    ref_a = _ref("owner-1", "repo-ok", "doc", "src-a")
    lin_a = frozenset({ref_a})
    lin_b = frozenset({_ref("owner-1", "repo-ok", "doc", "src-b")})
    p_cls_r11 = JevOutboundPayload(JevRequestKind.CLASSIFY_CORRECTION, JEV_PINNED_MODEL, filtered_user_message="r11-5")

    class _CheckingAccountingStore(InMemoryJevAccountingStore):
        def __init__(
            self, engine_box: list[JevSelectionPolicyEngine], on_commit: Callable[[], None],
        ) -> None:
            super().__init__()
            self._engine_box = engine_box
            self._on_commit = on_commit

        def commit_budget_admission(
            self, invocation_id: str, *, monthly_cap_usd: str, is_background: bool,
        ) -> JevPolicyStopReason | None:
            acquired = self._engine_box[0]._concurrency_lock.acquire(blocking=False)
            assert acquired, "commit_budget_admission must not hold _concurrency_lock"
            self._engine_box[0]._concurrency_lock.release()
            res = super().commit_budget_admission(
                invocation_id, monthly_cap_usd=monthly_cap_usd, is_background=is_background
            )
            self._on_commit()
            return res

    class _FinalSourceMutPolicyStore(InMemoryJevPolicyStore):
        def __init__(
            self,
            engine_box: list[JevSelectionPolicyEngine],
            on_final_source: Callable[[InMemoryJevPolicyStore], None] | None,
            *,
            jev_enabled: bool = True,
            max_concurrent: int = 1,
            monthly_cap_usd: str | None = None,
            repo_policies: dict[str, RepoPolicy] | None = None,
        ) -> None:
            super().__init__(
                jev_enabled=jev_enabled,
                max_concurrent=max_concurrent,
                monthly_cap_usd=monthly_cap_usd,
                repo_policies=repo_policies,
            )
            self._engine_box = engine_box
            self._on_final_source = on_final_source
            self._calls = 0

        def is_restricted(self, ref: LineageRef) -> bool:
            acquired = self._engine_box[0]._concurrency_lock.acquire(blocking=False)
            assert acquired, "is_restricted must not hold _concurrency_lock"
            self._engine_box[0]._concurrency_lock.release()
            self._calls += 1
            if self._calls == 4 and self._on_final_source is not None:
                self._on_final_source(self)
            return super().is_restricted(ref)

    def _disable_jev_mut(store: InMemoryJevPolicyStore, _c: StubMonotonicClock) -> None:
        store.set_jev_enabled(False)

    def _bump_epoch_mut(store: InMemoryJevPolicyStore, _c: StubMonotonicClock) -> None:
        store.bump_policy_epoch()

    def _expire_clk(clk_ref: StubMonotonicClock) -> None:
        clk_ref.advance(5_000)

    def _expire_clk_mut(_s: InMemoryJevPolicyStore, clk_ref: StubMonotonicClock) -> None:
        _expire_clk(clk_ref)

    def _restrict_a_mut(store: InMemoryJevPolicyStore, _c: StubMonotonicClock) -> None:
        store.restrict_ref(ref_a)

    def _mutate_cap_same_epoch(store: InMemoryJevPolicyStore, _c: StubMonotonicClock) -> None:
        store._snapshot = replace(store._snapshot, monthly_cap_usd="0.01")

    r11_cases: tuple[
        tuple[JevPolicyStopReason, Callable[[InMemoryJevPolicyStore, StubMonotonicClock], None]], ...
    ] = (
        (JevPolicyStopReason.JEV_DISABLED, _disable_jev_mut),
        (JevPolicyStopReason.POLICY_EPOCH_CHANGED, _bump_epoch_mut),
        (JevPolicyStopReason.DEADLINE_EXCEEDED, _expire_clk_mut),
        (JevPolicyStopReason.POLICY_EPOCH_CHANGED, _restrict_a_mut),
        (JevPolicyStopReason.POLICY_EPOCH_CHANGED, _mutate_cap_same_epoch),
    )
    for exp_r11, src_mut_fn in r11_cases:
        clk_r11 = StubMonotonicClock(initial_ns=1_000)
        box_r11: list[JevSelectionPolicyEngine] = []

        def _invoke_mut(
            st: InMemoryJevPolicyStore,
            c: StubMonotonicClock = clk_r11,
            fn: Callable[[InMemoryJevPolicyStore, StubMonotonicClock], None] = src_mut_fn,
        ) -> None:
            fn(st, c)

        pol_r11 = _FinalSourceMutPolicyStore(
            box_r11,
            _invoke_mut,
            jev_enabled=True, max_concurrent=1, monthly_cap_usd="0.05",
            repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
        )
        acc_r11 = _CheckingAccountingStore(box_r11, lambda: None)
        tr_r11 = StubJevTransport(
            outcomes=[ScriptedJevOutcome(status=JevTransportStatus.OK, http_status=200, classification_label="ok")],
            clock=clk_r11,
        )
        eng_r11 = JevSelectionPolicyEngine(
            policy_port=pol_r11, accounting_port=acc_r11, transport=tr_r11, clock=clk_r11
        )
        box_r11.append(eng_r11)
        resp_r11, stop_r11, inv_r11 = eng_r11.send_allowlisted_request(
            p_cls_r11, period_key=_PERIOD, deadline_ns=5_000,
            sources=[(lin_a, False, False), (lin_b, False, False)],
        )
        assert resp_r11 is None and stop_r11 is exp_r11
        assert len(tr_r11.calls) == 0 and len(eng_r11._in_flight) == 0
        assert inv_r11[0].outcome == "cancelled_unsent"

    # Budget admission deadline expiration aborts safely outside lock before dispatch.
    clk_bd = StubMonotonicClock(initial_ns=1_000)
    box_bd: list[JevSelectionPolicyEngine] = []
    pol_bd = _FinalSourceMutPolicyStore(
        box_bd, None, jev_enabled=True, max_concurrent=1, monthly_cap_usd="0.05",
        repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
    )
    acc_bd = _CheckingAccountingStore(box_bd, lambda: _expire_clk(clk_bd))
    tr_bd = StubJevTransport(
        outcomes=[ScriptedJevOutcome(status=JevTransportStatus.OK, http_status=200, classification_label="ok")],
        clock=clk_bd,
    )
    eng_bd = JevSelectionPolicyEngine(policy_port=pol_bd, accounting_port=acc_bd, transport=tr_bd, clock=clk_bd)
    box_bd.append(eng_bd)
    resp_bd, stop_bd, inv_bd = eng_bd.send_allowlisted_request(
        p_cls_r11, period_key=_PERIOD, deadline_ns=5_000, sources=[(lin_a, False, False), (lin_b, False, False)],
    )
    assert resp_bd is None and stop_bd is JevPolicyStopReason.DEADLINE_EXCEEDED
    assert len(tr_bd.calls) == 0 and len(eng_bd._in_flight) == 0
    assert inv_bd[0].outcome == "cancelled_unsent"

    # Positive twin: 2 clean sources + budget cap, both port calls execute lock-free and dispatch succeeds.
    clk_ok11 = StubMonotonicClock(initial_ns=1_000)
    box_ok11: list[JevSelectionPolicyEngine] = []
    pol_ok11 = _FinalSourceMutPolicyStore(
        box_ok11, None, jev_enabled=True, max_concurrent=1, monthly_cap_usd="0.05",
        repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
    )
    acc_ok11 = _CheckingAccountingStore(box_ok11, lambda: None)
    tr_ok11 = StubJevTransport(
        outcomes=[ScriptedJevOutcome(status=JevTransportStatus.OK, http_status=200, classification_label="ok")],
        clock=clk_ok11,
    )
    eng_ok11 = JevSelectionPolicyEngine(
        policy_port=pol_ok11, accounting_port=acc_ok11, transport=tr_ok11, clock=clk_ok11
    )
    box_ok11.append(eng_ok11)
    resp_ok11, stop_ok11, inv_ok11 = eng_ok11.send_allowlisted_request(
        p_cls_r11, period_key=_PERIOD, deadline_ns=5_000, sources=[(lin_a, False, False), (lin_b, False, False)],
    )
    assert resp_ok11 is not None and stop_ok11 is None
    assert len(tr_ok11.calls) == 1 and len(eng_ok11._in_flight) == 0
    assert inv_ok11[0].outcome == "ok"

    # R12-4: Isolate post-slot _live_snap_stop after pre-slot checks have passed (mutation at slot insert).
    class _HookedInFlightSet(set[str]):
        def __init__(self, on_add: Callable[[], None]) -> None:
            super().__init__()
            self._on_add = on_add

        def add(self, element: str) -> None:
            super().add(element)
            self._on_add()

    post_slot_cases: tuple[
        tuple[JevPolicyStopReason, Callable[[InMemoryJevPolicyStore, StubMonotonicClock], None]], ...
    ] = (
        (JevPolicyStopReason.JEV_DISABLED, _disable_jev_mut),
        (JevPolicyStopReason.POLICY_EPOCH_CHANGED, _bump_epoch_mut),
        (JevPolicyStopReason.DEADLINE_EXCEEDED, _expire_clk_mut),
    )
    for exp_ps, ps_mut_fn in post_slot_cases:
        clk_ps = StubMonotonicClock(initial_ns=1_000)
        pol_ps = InMemoryJevPolicyStore(
            jev_enabled=True, max_concurrent=1, monthly_cap_usd="0.05",
            repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
        )
        acc_ps = InMemoryJevAccountingStore()
        tr_ps = StubJevTransport(
            outcomes=[ScriptedJevOutcome(status=JevTransportStatus.OK, http_status=200, classification_label="ok")],
            clock=clk_ps,
        )
        eng_ps = JevSelectionPolicyEngine(policy_port=pol_ps, accounting_port=acc_ps, transport=tr_ps, clock=clk_ps)

        def _on_slot_add(
            st: InMemoryJevPolicyStore = pol_ps,
            c: StubMonotonicClock = clk_ps,
            fn: Callable[[InMemoryJevPolicyStore, StubMonotonicClock], None] = ps_mut_fn,
        ) -> None:
            fn(st, c)

        eng_ps._in_flight = _HookedInFlightSet(_on_slot_add)
        resp_ps, stop_ps, inv_ps = eng_ps.send_allowlisted_request(
            p_cls_r11, period_key=_PERIOD, deadline_ns=5_000, sources=[(lin_a, False, False)],
        )
        assert resp_ps is None and stop_ps is exp_ps
        assert len(tr_ps.calls) == 0 and len(eng_ps._in_flight) == 0
        assert inv_ps[0].outcome == "cancelled_unsent"

    # Positive twin: no-op post-slot hook dispatches cleanly and clears _in_flight.
    clk_ps_ok = StubMonotonicClock(initial_ns=1_000)
    pol_ps_ok = InMemoryJevPolicyStore(
        jev_enabled=True, max_concurrent=1, monthly_cap_usd="0.05",
        repo_policies={"repo-ok": _policy("repo-ok", "owner-1", egress=True)},
    )
    tr_ps_ok = StubJevTransport(
        outcomes=[ScriptedJevOutcome(status=JevTransportStatus.OK, http_status=200, classification_label="ok")],
        clock=clk_ps_ok,
    )
    eng_ps_ok = JevSelectionPolicyEngine(
        policy_port=pol_ps_ok, accounting_port=InMemoryJevAccountingStore(), transport=tr_ps_ok, clock=clk_ps_ok
    )
    eng_ps_ok._in_flight = _HookedInFlightSet(lambda: None)
    resp_ps_ok, stop_ps_ok, inv_ps_ok = eng_ps_ok.send_allowlisted_request(
        p_cls_r11, period_key=_PERIOD, deadline_ns=5_000, sources=[(lin_a, False, False)],
    )
    assert resp_ps_ok is not None and stop_ps_ok is None
    assert len(tr_ps_ok.calls) == 1 and len(eng_ps_ok._in_flight) == 0
    assert inv_ps_ok[0].outcome == "ok"

