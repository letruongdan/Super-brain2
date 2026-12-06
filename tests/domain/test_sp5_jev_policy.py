"""Tests for SP5 Stream A Jev default-OFF policy, allowlist projection, epoch/cache, retry, budget, and late safety."""

from __future__ import annotations

import json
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
from superbrain.core.errors import BrainError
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
    JEV_PINNED_MODEL,
    JevAllowlistedCandidate,
    JevAllowlistedLessonPair,
    JevAllowlistedSkillL1,
    JevOutboundPayload,
    JevPolicySnapshot,
    JevPolicyStopReason,
    JevRequestKind,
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
    assert set(p_conf.to_dict()) == {"request_kind", "model", "conflict_pair"}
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
        JevAllowlistedLessonPair("same", "l0", "c", "same", "l0", "c")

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
