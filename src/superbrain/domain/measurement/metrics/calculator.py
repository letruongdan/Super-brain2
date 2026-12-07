"""Pure SP6 subsystem calculators for funnel, passive signals, skill loop, and Jev cost."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

import superbrain.domain.measurement.metrics.models as m
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import InvocationState, SelectorPath
from superbrain.domain.measurement.metrics._funnel_helpers import (
    BindKey as _BindKey,
)
from superbrain.domain.measurement.metrics._funnel_helpers import (
    NomCtxKey,
    SlicePKey,
    WorkCtx,
    ack_rank_key,
    is_redacted_in_work_ctx,
    patch_allowed_and_acked,
)
from superbrain.domain.measurement.metrics._funnel_helpers import (
    SliceAcc as _SliceAcc,
)
from superbrain.domain.measurement.metrics._funnel_helpers import (
    dedup_by_key as dedup_by_key,
)
from superbrain.domain.measurement.metrics._funnel_helpers import (
    res_key as _res_key,
)

_MAX_DIAGNOSTIC_IDS = 32
_SliceKey = tuple[tuple[str, int, int, str], str, str, str]
@dataclass(frozen=True, slots=True)
class FunnelLevelCounts:
    selected: int
    selected_tasks: int
    served: int
    served_tasks: int
    read_ack: int
    read_ack_tasks: int
    served_only: int
    served_only_tasks: int
    agent_claimed: int
    agent_claimed_tasks: int
    observed: int
    observed_tasks: int

@dataclass(frozen=True, slots=True)
class SkillSliceUsage:
    skill_ref: m.SkillRef
    meta: m.SkillVersionMeta | None
    variant_id: str
    repo_id: str
    harness_id: str
    os_name: str
    levels: FunnelLevelCounts
    rules_selected: int
    jev_selected: int
    explicit_served_count: int
    blocked_no_longer_eligible_count: int
    unattributed_local_digest_match_count: int
    cross_repo_reuse_loads: int | None
    cross_harness_reuse_loads: int | None
    patches_after_read_ack: int
    patches_without_read_ack: int
    post_use_patch_rate: float | None
    post_use_patch_status: m.MetricStatus
    claim_label: m.ClaimLabel = m.ClaimLabel.CORRELATIONAL


@dataclass(frozen=True, slots=True)
class PassiveSliceMetrics:
    repo_id: str
    harness_id: str
    task_kind: str
    automatic_capture_enabled: bool
    manual_submission_enabled: bool
    status: m.MetricStatus
    reason: str
    task_count: int
    known_outcome_count: int
    unknown_outcome_count: int
    success_count: int
    failure_count: int
    user_correction_rate: float | None
    user_correction_events: int
    repeat_error_after_lesson_rate: float | None
    repeat_error_known_tasks: int
    tool_error_rate: float | None
    tool_calls_success: int
    tool_calls_failed: int
    tool_calls_unknown: int
    time_to_green_mean_ms: float | None
    time_to_green_tasks: int
    handoff_agent_updates_per_task: float | None
    handoff_worker_refreshes_per_task: float | None
    handoff_staleness_mean_s: float | None
    handoff_no_agent_takeovers: int
    user_constraint_change_proposals: int
    session_count: int
    turns_mean: float | None
    turns_unavailable_count: int
    tokens_mean: float | None
    tokens_unavailable_count: int
    duration_mean_ms: float | None
    duration_unavailable_count: int
    capture_tier: str
    capture_gaps_count: int
    capture_gaps_estimated_events: int
    denominator: int
    unknown_count: int
    unavailable_count: int
    claim_label: m.ClaimLabel


@dataclass(frozen=True, slots=True)
class ErrorSignatureBeforeAfterRow:
    repo_id: str
    harness_id: str
    error_signature: str
    before_tasks: int
    before_repeat_tasks: int
    before_repeat_rate: float | None
    after_tasks: int
    after_repeat_tasks: int
    after_repeat_rate: float | None
    status: m.MetricStatus
    claim_label: m.ClaimLabel


@dataclass(frozen=True, slots=True)
class SkillLoopAggregate:
    material_task_count: int
    agent_authored_count: int
    review_authored_count: int
    unauthored_or_pending_count: int
    agent_authored_rate: float | None
    review_authored_rate: float | None
    authoring_status: m.MetricStatus
    rehearsal_total: int
    rehearsal_native_passed: int
    rehearsal_native_failed: int
    rehearsal_native_not_run: int
    rehearsal_fixture_count: int
    error_before_after: tuple[ErrorSignatureBeforeAfterRow, ...]
    claim_label: m.ClaimLabel = m.ClaimLabel.CORRELATIONAL


@dataclass(frozen=True, slots=True)
class JevCostSummary:
    invocation_count: int
    settled_count: int
    known_cost: str
    unknown_cost_count: int
    unknown_cost_reserved_exposure: str
    reserved_count: int
    reserved_amount: str
    outcome_unknown_count: int
    outcome_unknown_amount: str
    unreconciled_reservation_count: int
    unreconciled_reservation_amount: str
    conservative_total_exposure: str
    price_drift_warning: bool
    price_drift_count: int
    price_drift_invocation_ids: tuple[str, ...]
    price_drift_ids_truncated: bool
    unresolved_accounting_locks_count: int
    cost_ceiling: str | None
    skill_review_invocation_count: int
    skill_review_unknown_cost_count: int

def fmt_decimal(val: Decimal) -> str:
    txt = format(val.normalize(), "f")
    c = txt.rstrip("0").rstrip(".") if "." in txt else txt
    return "0" if c in ("", "-0") else c


def _mean(vals: Sequence[int]) -> float | None:
    return (sum(vals) / len(vals)) if vals else None

def _sk(ref: m.SkillRef, repo: str, harness: str, os_name: str) -> _SliceKey:
    return (ref.key(), repo, harness, os_name)

def outcome_known(t: m.TaskObservationRecord) -> bool:
    return (t.capture_tier is not m.CaptureTier.UNAVAILABLE
            and t.observation_completeness is m.ObservationCompleteness.COMPLETE
            and t.observed_outcome in (m.OutcomeValue.SUCCESS, m.OutcomeValue.FAILURE))
def compute_funnel(
    inp: m.MetricsOracleInput,
) -> tuple[dict[str, m.SkillDeliveryRecord], dict[str, m.SkillSendReceiptRecord], dict[str, m.SkillReadAckRecord],
           tuple[SkillSliceUsage, ...], m.FunnelAuditCounts]:
    meta_by_ref, _ = dedup_by_key(inp.skill_versions, lambda x: x.ref.key(), "skill_version")
    all_d, deliv_rep = dedup_by_key(
        [replace(d, replayed=False) for d in inp.deliveries], lambda d: d.delivery_id, "delivery_id")
    work_d = {k: v for k, v in all_d.items() if v.mode == "work"}
    work_ctx = {(d.task_id, d.principal_id, d.repo_id, d.harness_id, d.os_name) for d in work_d.values()}
    rcpts, rcpt_rep = dedup_by_key(inp.send_receipts, lambda r: r.served_receipt_id, "served_receipt_id")
    acc: dict[_SliceKey, _SliceAcc] = defaultdict(_SliceAcc)
    work_ctx_by_delivery = {d.delivery_id: (d.task_id, d.principal_id, d.repo_id, d.harness_id, d.os_name)
                            for d in work_d.values()}
    redacted_by_delivery = {d.delivery_id: frozenset(d.redacted_skill_ids)
                            for d in work_d.values() if d.redacted_skill_ids}
    redacted_by_work_ctx: dict[WorkCtx, set[str]] = defaultdict(set)
    work_principals_by_slice: dict[SlicePKey, set[str]] = defaultdict(set)
    nom_pairs: set[tuple[str, tuple[str, int, int, str]]] = set()
    valid_nom_ctx_refs: set[NomCtxKey] = set()
    def _is_nom_bound(
        did: str | None, tid: str, pid: str, rid: str, hid: str, osn: str, rk: tuple[str, int, int, str],
    ) -> bool:
        d_rec = work_d.get(did) if did is not None else None
        return (d_rec is not None and (did, rk) in nom_pairs and (
            d_rec.task_id, d_rec.principal_id, d_rec.repo_id, d_rec.harness_id, d_rec.os_name)
            == (tid, pid, rid, hid, osn))
    for d in work_d.values():
        ctx_d: WorkCtx = (d.task_id, d.principal_id, d.repo_id, d.harness_id, d.os_name)
        work_principals_by_slice[(d.task_id, d.repo_id, d.harness_id, d.os_name)].add(d.principal_id)
        if red := redacted_by_delivery.get(d.delivery_id, frozenset()):
            redacted_by_work_ctx[ctx_d].update(red)
        for ref in d.nominated_skills:
            if ref.skill_id not in red:
                nom_pairs.add((d.delivery_id, ref.key()))
                valid_nom_ctx_refs.add((d.task_id, ref.key(), d.principal_id, d.repo_id, d.harness_id, d.os_name))
                a = acc[_sk(ref, d.repo_id, d.harness_id, d.os_name)]
                a.sel_d.add(d.delivery_id)
                a.sel_t.add(d.task_id)
                (a.rules_d if d.selector_path is SelectorPath.RULES else a.jev_d).add(d.delivery_id)
    def _is_red(sid: str, ctx: WorkCtx, did: str | None) -> bool:
        return is_redacted_in_work_ctx(sid, ctx, did, redacted_by_delivery=redacted_by_delivery,
                                        redacted_by_work_ctx=redacted_by_work_ctx,
                                        work_ctx_by_delivery=work_ctx_by_delivery)
    valid_rcpts: dict[str, m.SkillSendReceiptRecord] = {}
    inv_r = unv_s = exp_tot = blk_tot = 0
    for r in rcpts.values():
        r_ctx: WorkCtx = (r.task_id, r.principal_id, r.repo_id, r.harness_id, r.os_name)
        r_did = None if r.read_mode is m.ReadMode.EXPLICIT else r.delivery_id
        if _is_red(r.skill_ref.skill_id, r_ctx, r_did):
            inv_r += 1
            continue
        skey = _sk(r.skill_ref, r.repo_id, r.harness_id, r.os_name)
        if r.read_mode is m.ReadMode.EXPLICIT:
            if r.state is m.SendStatus.SERVED_ONLY:
                acc[skey].explicit, exp_tot = acc[skey].explicit + 1, exp_tot + 1
            else:
                unv_s += 1
            continue
        assert r.delivery_id is not None
        if not _is_nom_bound(r.delivery_id, r.task_id, r.principal_id, r.repo_id,
                             r.harness_id, r.os_name, r.skill_ref.key()):
            inv_r += 1
        elif r.state is m.SendStatus.NO_LONGER_ELIGIBLE:
            acc[skey].blocked, blk_tot = acc[skey].blocked + 1, blk_tot + 1
        elif r.state in (m.SendStatus.PENDING, m.SendStatus.UNKNOWN):
            unv_s += 1
        else:
            valid_rcpts[r.served_receipt_id], a = r, acc[skey]
            a.srv_d.add(r.delivery_id)
            a.srv_t.add(r.task_id)
    valid_acks: dict[str, m.SkillReadAckRecord] = {}
    ack_seq_by_rcpt: dict[str, int | None] = {}
    dup_a = inv_a = 0
    for ack in dedup_by_key(inp.read_acks, lambda x: x.ack_id, "ack_id")[0].values():
        rid = ack.served_receipt_id
        rcpt = valid_rcpts.get(rid)
        if (rcpt is None or (ack.task_id, ack.principal_id) != (rcpt.task_id, rcpt.principal_id)
                or ack.skill_ref != rcpt.skill_ref
                or _res_key(ack.resource_digests) != _res_key(rcpt.required_resources)):
            inv_a += 1
            continue
        if (prev := valid_acks.get(rid)) is not None:
            if (prev.task_id, prev.principal_id, prev.skill_ref, _res_key(prev.resource_digests)) != (
                ack.task_id, ack.principal_id, ack.skill_ref, _res_key(ack.resource_digests)):
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, "conflicting ReadAck for same served_receipt_id")
            dup_a += 1
            if ack_rank_key(ack) < ack_rank_key(prev):
                valid_acks[rid], ack_seq_by_rcpt[rid] = ack, ack.event_seq
            continue
        valid_acks[rid], ack_seq_by_rcpt[rid] = ack, ack.event_seq
    for rid in valid_acks:
        rcpt = valid_rcpts[rid]
        assert rcpt.delivery_id is not None
        a = acc[_sk(rcpt.skill_ref, rcpt.repo_id, rcpt.harness_id, rcpt.os_name)]
        a.ack_d.add(rcpt.delivery_id)
        a.ack_t.add(rcpt.task_id)
        a.ack_tp.add((rcpt.task_id, rcpt.principal_id))
        a.ack_seqs.setdefault((rcpt.task_id, rcpt.principal_id), []).append(ack_seq_by_rcpt[rid])
    by_bind: dict[_BindKey, list[m.SkillSendReceiptRecord]] = defaultdict(list)
    for rcpt in valid_rcpts.values():
        by_bind[(rcpt.delivery_id or "", rcpt.task_id, rcpt.principal_id,
                 rcpt.repo_id, rcpt.harness_id, rcpt.os_name, rcpt.skill_ref.key())].append(rcpt)
    for c in dedup_by_key(inp.agent_claims, lambda x: x.claim_id, "claim_id")[0].values():
        c_ctx: WorkCtx = (c.task_id, c.principal_id, c.repo_id, c.harness_id, c.os_name)
        ok = (c_ctx in work_ctx and not _is_red(c.skill_ref.skill_id, c_ctx, None)) if (
            c.delivery_id is None) else _is_nom_bound(
            c.delivery_id, c.task_id, c.principal_id, c.repo_id, c.harness_id, c.os_name, c.skill_ref.key())
        if ok:
            a = acc[_sk(c.skill_ref, c.repo_id, c.harness_id, c.os_name)]
            a.clm_d.add((c.task_id, c.delivery_id or ""))
            a.clm_t.add(c.task_id)

    loc_tot = unv_o = obs_no_ack = 0
    for obs in dedup_by_key(inp.observed_skill_uses, lambda o: o.observation_id, "observation_id")[0].values():
        sid, rk = obs.skill_ref.skill_id, obs.skill_ref.key()
        o_ctx: WorkCtx = (obs.task_id, obs.principal_id, obs.repo_id, obs.harness_id, obs.os_name)
        ok_deliv = (not obs.local_only_without_delivery) and _is_nom_bound(
            obs.delivery_id, obs.task_id, obs.principal_id, obs.repo_id, obs.harness_id, obs.os_name, rk)
        red_local = _is_red(sid, o_ctx, None)
        if obs.source_verification is not m.CaptureTier.VERIFIED_HOST or (not ok_deliv and red_local):
            unv_o += 1
            continue
        skey = _sk(obs.skill_ref, obs.repo_id, obs.harness_id, obs.os_name)
        bkey = (obs.delivery_id or "", obs.task_id, obs.principal_id, obs.repo_id, obs.harness_id, obs.os_name, rk)
        matched = [] if (not ok_deliv or not obs.resource_digests) else [
            r for r in by_bind.get(bkey, []) if _res_key(r.required_resources) == _res_key(obs.resource_digests)]
        if not matched:
            if obs.resource_digests and not red_local:
                acc[skey].local_match, loc_tot = acc[skey].local_match + 1, loc_tot + 1
            else:
                unv_o += 1
        else:
            a = acc[skey]
            a.obs_d.add(obs.delivery_id or "")
            a.obs_t.add(obs.task_id)
            obs_no_ack += int(not any(r.served_receipt_id in valid_acks for r in matched))
    for p_ev in dedup_by_key(inp.skill_patches, lambda x: x.patch_id, "patch_id")[0].values():
        skey = _sk(p_ev.base_ref, p_ev.repo_id, p_ev.harness_id, p_ev.os_name)
        existing_acc = acc.get(skey)
        allowed, acked = patch_allowed_and_acked(
            p_ev, ack_tp=(existing_acc.ack_tp if existing_acc is not None else frozenset()),
            ack_seqs=(existing_acc.ack_seqs if existing_acc is not None else {}),
            redacted_by_work_ctx=redacted_by_work_ctx,
            valid_nom_ctx_refs=valid_nom_ctx_refs, work_principals_by_slice=work_principals_by_slice)
        if allowed:
            a = acc[skey]
            (a.p_ack if acked else a.p_no).add(p_ev.task_id if acked else p_ev.patch_id)
    slices = tuple(SkillSliceUsage(
        m.SkillRef(*rk), meta := meta_by_ref.get(rk), meta.variant_id if meta is not None else "unregistered",
        repo_id, harness_id, os_name,
        FunnelLevelCounts(len(a.sel_d), len(a.sel_t), len(a.srv_d), len(a.srv_t), ac := len(a.ack_d),
                          at := len(a.ack_t), len(a.srv_d - a.ack_d), len(a.srv_t - a.ack_t),
                          len(a.clm_d), len(a.clm_t), len(a.obs_d), len(a.obs_t)),
        len(a.rules_d), len(a.jev_d), a.explicit, a.blocked, a.local_match,
        None if meta is None else (ac if repo_id != meta.origin_repo_id else 0),
        None if meta is None else (ac if harness_id != meta.origin_harness_id else 0),
        pa := len(a.p_ack), len(a.p_no), (pa / at) if at > 0 else None,
        m.MetricStatus.OK if at > 0 else m.MetricStatus.INSUFFICIENT_DATA,
    ) for rk, repo_id, harness_id, os_name in sorted(acc) for a in (acc[(rk, repo_id, harness_id, os_name)],))
    return (work_d, valid_rcpts, valid_acks, slices, m.FunnelAuditCounts(
        len(all_d) - len(work_d), deliv_rep, rcpt_rep, dup_a, inv_r, inv_a, blk_tot, unv_s, exp_tot, loc_tot,
        unv_o, obs_no_ack, sum(len(d.redacted_skill_ids) for d in work_d.values())))
def compute_passive(
    repo_cfg: dict[str, m.RepoObservationConfig], tasks_by_id: dict[str, m.TaskObservationRecord],
    sessions_by_id: dict[str, m.SessionTelemetryRecord],
) -> tuple[tuple[PassiveSliceMetrics, ...], bool, tuple[str, ...]]:
    t_grp: dict[tuple[str, str, str], list[m.TaskObservationRecord]] = defaultdict(list)
    s_grp: dict[tuple[str, str, str], list[m.SessionTelemetryRecord]] = defaultdict(list)
    tiers_h: dict[str, set[m.CaptureTier]] = defaultdict(set)
    gaps_h: dict[str, int] = defaultdict(int)
    for t in tasks_by_id.values():
        t_grp[(t.repo_id, t.harness_id, t.task_kind)].append(t)
        if (cfg := repo_cfg.get(t.repo_id)) is not None and cfg.automatic_capture:
            tiers_h[t.harness_id].add(t.capture_tier)
            if t.capture_tier is not m.CaptureTier.UNAVAILABLE:
                gaps_h[t.harness_id] += t.capture_gaps_count
    for s in sessions_by_id.values():
        raw_t = tasks_by_id.get(s.task_id)
        st_t = raw_t if (raw_t is not None and (raw_t.repo_id, raw_t.harness_id, raw_t.os_name)
                         == (s.repo_id, s.harness_id, s.os_name)) else None
        s_grp[(s.repo_id, s.harness_id, st_t.task_kind if st_t is not None else "unknown")].append(s)
    keys = set(t_grp) | set(s_grp) | {
        (c.repo_id, "all", "all") for c in repo_cfg.values()
        if not c.automatic_capture and not any(t.repo_id == c.repo_id for t in tasks_by_id.values())}
    out: list[PassiveSliceMetrics] = []
    for rk in sorted(keys):
        repo_id, harness_id, task_kind = rk
        cfg = repo_cfg.get(repo_id)
        auto_on, manual_on = (cfg.automatic_capture, cfg.manual_submission) if cfg is not None else (False, False)
        tl, sl = t_grp.get(rk, []), s_grp.get(rk, [])
        nt, ns, tl_on = len(tl), len(sl), (tl if auto_on else [])
        obs_tl = [t for t in tl_on if t.capture_tier is not m.CaptureTier.UNAVAILABLE]
        sl_obs = [] if (not auto_on or not obs_tl) else [
            s for s in sl if (raw_t := tasks_by_id.get(s.task_id)) is None
            or (raw_t.repo_id, raw_t.harness_id, raw_t.os_name) != (s.repo_id, s.harness_id, s.os_name)
            or raw_t.capture_tier is not m.CaptureTier.UNAVAILABLE]
        tiers = {t.capture_tier for t in tl_on}
        tier_s = next(iter(tiers)).value if len(tiers) == 1 else ("mixed" if tiers else m.CaptureTier.UNAVAILABLE.value)
        succ = sum(1 for t in obs_tl if outcome_known(t) and t.observed_outcome is m.OutcomeValue.SUCCESS)
        fail = sum(1 for t in obs_tl if outcome_known(t) and t.observed_outcome is m.OutcomeValue.FAILURE)
        unk, obs_t, corr_ev = nt - succ - fail, len(obs_tl), sum(t.user_correction_count for t in obs_tl)
        rep_vals = [t.repeat_error_after_lesson for t in obs_tl if t.repeat_error_after_lesson is not None]
        tc_s, tc_f = sum(t.tool_calls_success for t in obs_tl), sum(t.tool_calls_failed for t in obs_tl)
        ttg = [t.time_to_green_ms for t in obs_tl if t.time_to_green_ms is not None]
        turns = [s.turns for s in sl_obs if s.turns is not None]
        toks = [s.tokens for s in sl_obs if s.tokens is not None]
        durs = [s.duration_ms for s in sl_obs if s.duration_ms is not None]
        st = (m.MetricStatus.UNAVAILABLE if not auto_on else m.MetricStatus.OK if obs_t > 0
              else (m.MetricStatus.UNKNOWN if unk > 0 else m.MetricStatus.UNAVAILABLE))
        st_reason = (("repo_policy_missing" if cfg is None else "automatic_capture_disabled") if not auto_on
                     else ("ok" if obs_t > 0 else "no_observed_tasks"))
        claim = m.ClaimLabel.CORRELATIONAL if (auto_on and obs_t > 0) else m.ClaimLabel.UNAVAILABLE
        out.append(PassiveSliceMetrics(
            repo_id, harness_id, task_kind, auto_on, manual_on, st, st_reason, nt, succ + fail, unk, succ, fail,
            (sum(1 for t in obs_tl if t.user_correction_count > 0) / obs_t) if obs_t > 0 else None, corr_ev,
            (sum(int(v) for v in rep_vals) / len(rep_vals)) if rep_vals else None, len(rep_vals),
            (tc_f / (tc_s + tc_f)) if (tc_s + tc_f) > 0 else None, tc_s, tc_f,
            sum(t.tool_calls_unknown for t in obs_tl), _mean(ttg), len(ttg),
            (sum(t.handoff_agent_updates for t in obs_tl) / obs_t) if obs_t > 0 else None,
            (sum(t.handoff_worker_refreshes for t in obs_tl) / obs_t) if obs_t > 0 else None,
            _mean([v for t in obs_tl for v in t.handoff_takeover_staleness_s]),
            sum(t.handoff_no_agent_takeovers for t in obs_tl), sum(t.user_constraint_change_proposals for t in obs_tl),
            ns, _mean(turns), ns - len(turns), _mean(toks), ns - len(toks), _mean(durs), ns - len(durs),
            tier_s, sum(t.capture_gaps_count for t in obs_tl), sum(t.capture_gaps_estimated_events for t in obs_tl),
            nt, unk, nt - obs_t, claim))
    reasons: list[str] = []
    if len(tiers_h) > 1:
        if len({frozenset(v) for v in tiers_h.values()}) > 1:
            reasons.append("capture_tier_differs_across_harnesses")
        if any(g > 0 for g in gaps_h.values()) and any(g == 0 for g in gaps_h.values()):
            reasons.append("capture_gaps_asymmetric_across_harnesses")
    return tuple(out), bool(reasons), tuple(reasons)

def compute_skill_loop(
    repo_cfg: dict[str, m.RepoObservationConfig], tasks_by_id: dict[str, m.TaskObservationRecord],
    rehearsals: Sequence[m.HandoffRehearsalRecord],
) -> SkillLoopAggregate:
    mat = ag = rev = unauth = 0
    bef_t: dict[tuple[str, str, str], int] = defaultdict(int)
    bef_r: dict[tuple[str, str, str], int] = defaultdict(int)
    aft_t: dict[tuple[str, str, str], int] = defaultdict(int)
    aft_r: dict[tuple[str, str, str], int] = defaultdict(int)
    for t in tasks_by_id.values():
        cfg = repo_cfg.get(t.repo_id)
        if cfg is None or not cfg.automatic_capture or t.capture_tier is m.CaptureTier.UNAVAILABLE:
            continue
        if t.has_skill_material:
            mat += 1
            ag += int(t.skill_authored_by is m.SkillAuthorKind.AGENT)
            rev += int(t.skill_authored_by is m.SkillAuthorKind.POST_SESSION_REVIEW)
            unauth += int(t.skill_authored_by is None or t.skill_authored_by is m.SkillAuthorKind.CATALOG_IMPORT)
        if t.repeat_error_after_lesson is not None:
            tt, tr = (aft_t, aft_r) if t.related_skill_refs else (bef_t, bef_r)
            for sig in dict.fromkeys(t.error_signatures):
                sk = (t.repo_id, t.harness_id, sig)
                tt[sk], tr[sk] = tt[sk] + 1, tr[sk] + int(t.repeat_error_after_lesson is True)
    sig_rows = tuple(ErrorSignatureBeforeAfterRow(
        sk[0], sk[1], sk[2], bef_t[sk], bef_r[sk], (bef_r[sk] / bef_t[sk]) if bef_t[sk] > 0 else None,
        aft_t[sk], aft_r[sk], (aft_r[sk] / aft_t[sk]) if aft_t[sk] > 0 else None,
        m.MetricStatus.OK if (bef_t[sk] > 0 and aft_t[sk] > 0) else m.MetricStatus.INSUFFICIENT_DATA,
        m.ClaimLabel.CORRELATIONAL) for sk in sorted(set(bef_t) | set(aft_t)))
    reh = dedup_by_key(rehearsals, lambda r: r.rehearsal_id, "rehearsal_id")[0]
    nat = [r for r in reh.values() if r.evidence_kind == "native"]
    return SkillLoopAggregate(
        mat, ag, rev, unauth, (ag / mat) if mat > 0 else None, (rev / mat) if mat > 0 else None,
        m.MetricStatus.OK if mat > 0 else m.MetricStatus.INSUFFICIENT_DATA, len(reh),
        sum(r.outcome is m.RehearsalOutcome.PASSED for r in nat),
        sum(r.outcome is m.RehearsalOutcome.FAILED for r in nat),
        sum(r.outcome is m.RehearsalOutcome.NOT_RUN for r in nat), len(reh) - len(nat), sig_rows)

def compute_jev_cost(
    invocations: dict[str, m.JevInvocationRecord], tol_ratio: str, cost_ceiling: str | None, locks_count: int
) -> JevCostSummary:
    tol = Decimal(tol_ratio)
    known = unk_exp = res_amt = unk_res_amt = Decimal(0)
    jev_n = settled_n = unk_cost_n = res_n = unk_out_n = rev_n = rev_unk_n = 0
    drift_ids: list[str] = []
    for inv in invocations.values():
        if inv.invocation_kind == "skill_review":
            rev_n += 1
            rev_unk_n += int(inv.state is not InvocationState.SETTLED or inv.actual_amount is None)
            continue
        jev_n += 1
        max_amt = Decimal(inv.reserved_max_amount)
        if inv.state is InvocationState.RESERVED:
            res_n, res_amt = res_n + 1, res_amt + max_amt
        elif inv.state is InvocationState.OUTCOME_UNKNOWN:
            unk_out_n, unk_res_amt = unk_out_n + 1, unk_res_amt + max_amt
        elif inv.actual_amount is None:
            unk_cost_n, unk_exp = unk_cost_n + 1, unk_exp + max_amt
        else:
            settled_n += 1
            act = Decimal(inv.actual_amount)
            known += act
            if inv.pinned_expected_amount is not None:
                exp = Decimal(inv.pinned_expected_amount)
                if (abs(act - exp) > 0) if exp == 0 else (abs(act - exp) > exp * tol):
                    drift_ids.append(inv.invocation_id)
    return JevCostSummary(
        jev_n, settled_n, fmt_decimal(known), unk_cost_n, fmt_decimal(unk_exp), res_n, fmt_decimal(res_amt), unk_out_n,
        fmt_decimal(unk_res_amt), res_n + unk_out_n, fmt_decimal(unrec := res_amt + unk_res_amt),
        fmt_decimal(known + unk_exp + unrec), bool(drift_ids), len(drift_ids),
        tuple(sorted(drift_ids)[:_MAX_DIAGNOSTIC_IDS]), len(drift_ids) > _MAX_DIAGNOSTIC_IDS,
        locks_count, cost_ceiling, rev_n, rev_unk_n)
