"""Pure domain selection, outbound projection, pre-send recheck, and fallback for SP4-2 (§8.10, §14.2)."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import replace
from datetime import datetime

from superbrain.core import canonical, jsonvalue, kernel
from superbrain.core.incidents import log_failure
from superbrain.domain.improvement._review_models import (
    ALLOWED_SOURCE_KINDS,
    ALLOWED_SUMMARY_KINDS,
    FORBIDDEN_OUTBOUND_CONTENT_KEYS,
    MAX_REVIEW_OUTBOUND_BYTES,
    REVIEW_INPUT_SCHEMA_VERSION,
    REVIEW_PROMPT_VERSION,
    REVIEW_WINDOW_DIGEST_SCHEMA_VERSION,
    ExcludedReviewItem,
    ExclusionReason,
    NewRecipientApproval,
    OutboundReviewItem,
    PreparedReviewJob,
    ReviewCandidateItem,
    ReviewJobInternalMetadata,
    ReviewLiveContext,
    ReviewOutboundPayload,
    ReviewPolicyStoreView,
    ReviewPreparationOutcome,
    ReviewSendBranch,
    ReviewSendExecutionOutcome,
    ReviewSendGateOutcome,
    ReviewSourceKind,
    SelectedReviewItem,
    SkillReviewFallback,
    build_internal_metadata,
    candidate_pool,
    clone_json,
    decode_verified_json,
    dedup_event_refs,
    fingerprint_tokens,
    invalid_input,
    parse_utc,
    policy_read_failed_fallback,
    profile_digests,
    req_ids,
    require_aware_utc,
    require_event_refs,
)
from superbrain.ports import continuity, skill_review

__all__ = [
    "ALLOWED_SUMMARY_KINDS", "FORBIDDEN_OUTBOUND_CONTENT_KEYS", "MAX_REVIEW_OUTBOUND_BYTES",
    "REVIEW_INPUT_SCHEMA_VERSION", "REVIEW_PROMPT_VERSION", "REVIEW_WINDOW_DIGEST_SCHEMA_VERSION",
    "ExcludedReviewItem", "ExclusionReason", "NewRecipientApproval", "OutboundReviewItem",
    "PreparedReviewJob", "ReviewCandidateItem", "ReviewJobInternalMetadata", "ReviewLiveContext",
    "ReviewOutboundPayload", "ReviewPolicyStoreView", "ReviewPreparationOutcome", "ReviewSendBranch",
    "ReviewSendExecutionOutcome", "ReviewSendGateOutcome", "ReviewSourceKind", "SelectedReviewItem",
    "SkillReviewFallback", "build_skill_review_fallback", "compute_review_window_digest",
    "execute_prepared_review", "prepare_review_job", "recheck_before_send", "verify_review_profile_receipt",
]


def compute_review_window_digest(
    *, task_id: str, session_ref: str, source_refs: Sequence[kernel.ObjectRef]
) -> str:
    """Compute canonical SHA-256 window digest pinning task, session, and ordered event refs."""
    req_ids(task_id)
    kernel.require_sha256_digest(session_ref)
    require_event_refs(source_refs)
    refs: list[jsonvalue.JsonValue] = [r.to_dict() for r in source_refs]
    return canonical.digest_bytes(canonical.canonical_json({
        "schema_version": REVIEW_WINDOW_DIGEST_SCHEMA_VERSION, "task_id": task_id,
        "session_ref": session_ref, "event_refs": refs,
    }))


def verify_review_profile_receipt(
    receipt: skill_review.ReviewHostReceipt | None, *, current_fingerprint: skill_review.ReviewProfileFingerprint,
    registered_observer_channels: AbstractSet[str], now: datetime, max_age_s: float | None = None,
    command_argv_matcher: Callable[[tuple[str, ...], tuple[str, ...]], bool] | None = None,
) -> skill_review.ReviewProfileVerdict:
    """Fail-closed O9 check rejecting ``fixture`` receipts; pass trusted root-store receipt & finite ``max_age_s``."""
    now_dt = require_aware_utc(now)
    unk, verdict = skill_review.ReviewProfileState.UNKNOWN, skill_review.ReviewProfileVerdict
    if receipt is None:
        return verdict(unk, "receipt_missing")
    rfp, cfp = receipt.fingerprint, current_fingerprint
    rp, cp = rfp.recipient_profile, cfp.recipient_profile
    argv_ok = (command_argv_matcher or (lambda a, b: a == b))(rfp.command_argv, cfp.command_argv)
    checks = (
        (receipt.schema_version != skill_review.REVIEW_HOST_RECEIPT_SCHEMA_VERSION, "schema_version_mismatch"),
        (receipt.compute_digest() != receipt.receipt_digest, "invalid_receipt_digest"),
        (receipt.receipt_kind is not skill_review.ReviewReceiptKind.NATIVE, "fixture_receipt_not_allowed"),
        (receipt.observer_channel_id not in registered_observer_channels, "observer_channel_unregistered"),
        (not rp.is_complete or not cp.is_complete, "incomplete_recipient_profile"),
        (rp.segment_key() != cp.segment_key(), "recipient_profile_changed"),
        (rfp.os_name != cfp.os_name, "os_changed"), (rfp.harness_id != cfp.harness_id, "harness_changed"),
        (rfp.host_version != cfp.host_version, "host_version_changed"),
        (not argv_ok, "command_argv_changed"),
        (rfp.profile_config_digest != cfp.profile_config_digest, "profile_config_digest_changed"),
    )
    if bad := next((msg for cond, msg in checks if cond), None):
        return verdict(unk, bad)
    if max_age_s is None or isinstance(max_age_s, bool) or not isinstance(max_age_s, (int, float)):
        return verdict(unk, "receipt_expired")
    try:
        limit_s = float(max_age_s)
    except OverflowError:
        return verdict(unk, "receipt_expired")
    age = (now_dt - parse_utc(receipt.observed_at)).total_seconds()
    if not math.isfinite(limit_s) or limit_s <= 0 or age < -60.0 or age > limit_s:
        return verdict(unk, "receipt_expired")
    by_kind = {p.probe_kind: p for p in receipt.probes}
    if len(by_kind) != len(receipt.probes):
        return verdict(unk, "duplicate_probe")
    if missing := tuple(k for k in skill_review.O9ProbeKind if k not in by_kind):
        return verdict(unk, "missing_required_probes", missing_probes=missing)
    if failed := tuple(k for k in skill_review.O9ProbeKind if not by_kind[k].passed):
        return verdict(skill_review.ReviewProfileState.UNSUPPORTED, "probe_failed", failed_probes=failed)
    return verdict(skill_review.ReviewProfileState.VERIFIED, "verified")


def _item_internal_tokens(item: ReviewCandidateItem) -> tuple[str, ...]:
    seg, mx = item.source_segment, item.model_exchange
    raw = (
        item.item_id, item.owner_id, item.repo_id, item.checkout_id, item.task_id, item.holder_id or "",
        item.source_ref.id, item.source_ref.digest, item.content_digest, item.session_ref, *item.internal_receipt_ids,
        *(tok for r in item.lineage for tok in (r.owner_id, r.repo_id, r.source.id, r.source.digest)),
        *((seg.segment_id, *profile_digests(seg.profile)) if seg is not None else ()),
        *((mx.segment_id, mx.completed_model_call_id, mx.item_digest, *profile_digests(mx.recipient_profile))
          if mx is not None else ()),
    )
    return tuple(tok for tok in raw if tok)


def _live_internal_tokens(live: ReviewLiveContext, pool: Sequence[ReviewCandidateItem] = ()) -> frozenset[str]:
    hr, sr = live.host_receipt, live.session_record
    toks = {
        live.owner_id, live.repo_id, live.checkout_id, live.task_id, live.session_ref, live.job_id,
        live.principal.principal_id, live.principal.machine_id, live.principal.owner_id,
        sr.active_segment_id or "", *live.registered_observer_channels,
        *fingerprint_tokens(live.current_fingerprint), *profile_digests(live.target_profile),
        *((hr.receipt_id, hr.observer_channel_id, hr.receipt_digest, hr.build_digest,
           *fingerprint_tokens(hr.fingerprint)) if hr is not None else ()),
    }
    for cand in pool:
        toks.update(_item_internal_tokens(cand))
    return frozenset(tok for tok in toks if tok)


def _content_carries_internal_ref(
    item: ReviewCandidateItem,
    extra_tokens: AbstractSet[str] = frozenset(),
    *,
    content_override: object | None = None,
) -> bool:
    if item.carries_internal_ref or item.summary_kind.strip().lower() in FORBIDDEN_OUTBOUND_CONTENT_KEYS:
        return True
    tokens = tuple(tok for tok in (*_item_internal_tokens(item), *extra_tokens) if tok)
    content = item.content if content_override is None else content_override
    stack: list[object] = [item.summary_kind, content]
    while stack:
        cur = stack.pop()
        if isinstance(cur, Mapping):
            for k, val in cur.items():
                if (
                    not isinstance(k, str)
                    or k.strip().lower() in FORBIDDEN_OUTBOUND_CONTENT_KEYS
                    or any(tok in k for tok in tokens)
                ):
                    return True
                stack.append(val)
        elif isinstance(cur, (list, tuple)):
            stack.extend(cur)
        elif isinstance(cur, str) and any(tok in cur for tok in tokens):
            return True
    return False


def _source_access_error(
    item: ReviewCandidateItem, principal: kernel.Principal, policy: ReviewPolicyStoreView
) -> ExclusionReason | None:
    refs = (item.source_ref, *(r.source for r in item.lineage))
    hid0 = item.source_ref.id if item.holder_id is None else item.holder_id
    holders = dict.fromkeys((
        (item.source_ref.kind, item.source_ref.id),
        (item.holder_kind, hid0),
        *((r.source.kind, r.source.id) for r in item.lineage),
    ))
    acls = ((item.owner_id, item.repo_id, item.checkout_id, item.source_ref),
            *((r.owner_id, r.repo_id, None, r.source) for r in item.lineage))
    checks = (
        (any(policy.is_quarantined(ref.digest) for ref in refs), ExclusionReason.SOURCE_QUARANTINED),
        (any(policy.is_tombstoned(kind, hid) for kind, hid in holders), ExclusionReason.SOURCE_TOMBSTONED),
        (any(policy.is_source_expired(ref) for ref in refs), ExclusionReason.SOURCE_EXPIRED),
        (any(not policy.has_read_acl(principal, owner_id=o, repo_id=rp, checkout_id=chk, source_ref=ref)
             for o, rp, chk, ref in acls), ExclusionReason.READ_ACL_DENIED),
    )
    return next((reason for cond, reason in checks if cond), None)


def _get_verified_repo_policy(
    policy_view: ReviewPolicyStoreView, *, owner_id: str, repo_id: str
) -> kernel.RepoPolicy | None:
    policy = policy_view.get_repo_policy(repo_id)
    if policy is None or policy.repo_id != repo_id or policy.owner_id != owner_id:
        return None
    return policy


def _lineage_policies_valid(item: ReviewCandidateItem, live: ReviewLiveContext, *, require_egress: bool) -> bool:
    if item.unknown_lineage or not item.lineage:
        return False
    if not any(r.owner_id == item.owner_id and r.repo_id == item.repo_id for r in item.lineage):
        return False
    own_rp = _get_verified_repo_policy(live.policy_view, owner_id=item.owner_id, repo_id=item.repo_id)
    if own_rp is None or (require_egress and not own_rp.provider_egress_enabled):
        return False
    for ref in item.lineage:
        rp = _get_verified_repo_policy(live.policy_view, owner_id=ref.owner_id, repo_id=ref.repo_id)
        if rp is None or (require_egress and not rp.provider_egress_enabled):
            return False
    return True


def _check_new_recipient_lineage(item: ReviewCandidateItem, live: ReviewLiveContext) -> ExclusionReason | None:
    tp = live.target_profile
    appr = live.policy_view.find_new_recipient_approval(
        owner_id=live.owner_id, repo_id=live.repo_id, target_profile=tp
    )
    if (
        appr is None or appr.approved is not True or appr.revoked is not False
        or not tp.is_complete or not appr.target_profile.is_complete
        or (appr.owner_id, appr.repo_id) != (live.owner_id, live.repo_id)
        or appr.target_profile.segment_key() != tp.segment_key()
        or (appr.expires_at is not None and parse_utc(appr.expires_at) <= require_aware_utc(live.now))
    ):
        return ExclusionReason.RECIPIENT_MISMATCH_UNAPPROVED
    if not _lineage_policies_valid(item, live, require_egress=True):
        return ExclusionReason.FORBIDDEN_LINEAGE_SOURCE
    return None


def _authorize_item_policy(
    item: ReviewCandidateItem, live: ReviewLiveContext, branch: ReviewSendBranch
) -> ExclusionReason | None:
    if err := _source_access_error(item, live.principal, live.policy_view):
        return err
    if not _lineage_policies_valid(item, live, require_egress=False):
        return ExclusionReason.FORBIDDEN_LINEAGE_SOURCE
    if branch is ReviewSendBranch.APPROVED_NEW_RECIPIENT:
        return _check_new_recipient_lineage(item, live)
    return None


def _evaluate_candidate(
    item: ReviewCandidateItem, live: ReviewLiveContext, *, extra_tokens: AbstractSet[str] = frozenset()
) -> tuple[SelectedReviewItem | None, ExclusionReason | None]:
    sk, seg, mx, exp = item.source_kind, item.source_segment, item.model_exchange, item.declared_exposure
    snap_obj = clone_json(item.content)
    snap_bytes = canonical.canonical_json(snap_obj)
    actual = canonical.digest_bytes(snap_bytes)
    seq_cut, at_cut = live.last_verified_model_call_seq, live.last_verified_model_call_at
    after = (
        seq_cut is None or type(seq_cut) is not int or seq_cut <= 0 or item.sequence > seq_cut
        or at_cut is None or parse_utc(item.recorded_at) > parse_utc(at_cut)
    )
    has_ref = sk is ReviewSourceKind.DERIVED_FIELD or _content_carries_internal_ref(
        item, _live_internal_tokens(live) | frozenset(extra_tokens), content_override=snap_obj
    )
    expected_backing = (
        item.backing_content_digest
        if (sk is ReviewSourceKind.OBSERVED_HANDOFF_ITEM and item.backing_content_digest is not None)
        else item.content_digest
    )
    early_checks = (
        ((item.owner_id, item.repo_id, item.checkout_id, item.task_id)
         != (live.owner_id, live.repo_id, live.checkout_id, live.task_id), ExclusionReason.WRONG_BINDING),
        (item.session_ref != live.session_ref or (seg is not None and seg.session_ref != live.session_ref),
         ExclusionReason.CROSS_SESSION_EVENT),
        (sk is ReviewSourceKind.HANDOFF_AGENT_PATCH, ExclusionReason.BRAIN_ONLY_HANDOFF_PATCH),
        (has_ref, ExclusionReason.DERIVED_FIELD_CARRYING_REF),
        (sk.value not in ALLOWED_SOURCE_KINDS or item.summary_kind not in ALLOWED_SUMMARY_KINDS
         or item.source_ref.kind != "event", ExclusionReason.DISALLOWED_CONTENT_KIND),
        (item.content_digest != actual or item.source_ref.digest != expected_backing
         or (mx is not None and mx.item_digest != expected_backing), ExclusionReason.DIGEST_MISMATCH),
        (after, ExclusionReason.AFTER_LAST_VERIFIED_MODEL_CALL),
        (item.channel_kind == "local_capture" or exp is continuity.ExposureEvidence.LOCAL_ONLY,
         ExclusionReason.LOCAL_ONLY_EXPOSURE),
    )
    if early := next((reason for cond, reason in early_checks if cond), None):
        return None, early
    if seg is None:
        return None, ExclusionReason.UNKNOWN_EXPOSURE
    if not seg.profile.is_complete:
        return None, ExclusionReason.INCOMPLETE_SOURCE_PROFILE
    if (item.channel_kind != "model_io" or mx is None or mx.completed is not True or mx.segment_id != seg.segment_id
            or not mx.recipient_profile.is_complete or mx.recipient_profile.segment_key() != seg.profile.segment_key()
            or (exp is not None and exp is not continuity.ExposureEvidence.SENT_TO_RECIPIENT)):
        return None, ExclusionReason.UNKNOWN_EXPOSURE
    branch = (
        ReviewSendBranch.RESEND
        if seg.profile.segment_key() == live.target_profile.segment_key()
        else ReviewSendBranch.APPROVED_NEW_RECIPIENT
    )
    if err := _authorize_item_policy(item, live, branch):
        return None, err
    return SelectedReviewItem(item, branch, snap_bytes), None


def _readable_binding_refs(
    bind: tuple[str, str, str, str, str], candidates: Sequence[ReviewCandidateItem],
    principal: kernel.Principal, policy_view: ReviewPolicyStoreView,
) -> tuple[kernel.ObjectRef, ...]:
    refs: dict[tuple[str, str, int, str], kernel.ObjectRef] = {}
    for item in sorted(candidates, key=lambda c: (c.sequence, c.source_ref.id, c.item_id)):
        if ((item.owner_id, item.repo_id, item.checkout_id, item.task_id, item.session_ref) == bind
                and (item.source_segment is None or item.source_segment.session_ref == bind[4])
                and item.source_kind.value in ALLOWED_SOURCE_KINDS and item.source_ref.kind == "event"):
            actual = canonical.digest_bytes(canonical.canonical_json(item.content))
            if (item.content_digest == actual and item.source_ref.digest == actual
                    and _source_access_error(item, principal, policy_view) is None):
                ref = item.source_ref
                refs.setdefault((ref.kind, ref.id, ref.revision, ref.digest), ref)
    return tuple(refs.values())


def _manual_allowed_for(
    owner_id: str, repo_id: str, policy_view: ReviewPolicyStoreView
) -> tuple[kernel.RepoPolicy | None, bool]:
    policy = _get_verified_repo_policy(policy_view, owner_id=owner_id, repo_id=repo_id)
    return policy, policy is not None and policy.manual_submission_enabled


def _build_fallback_from_refs(
    *, task_id: str, session_ref: str, source_window_digest: str, reason: str,
    manual_allowed: bool, refs: tuple[kernel.ObjectRef, ...],
) -> SkillReviewFallback:
    if not manual_allowed:
        return SkillReviewFallback(
            "skill_review_pending", task_id, session_ref, source_window_digest, "blocked_by_policy", None, False
        )
    return SkillReviewFallback("skill_review_pending", task_id, session_ref, source_window_digest, reason, refs, True)


def build_skill_review_fallback(
    *, owner_id: str, repo_id: str, checkout_id: str, task_id: str, session_ref: str,
    reason: str, manual_submission_enabled: bool, principal: kernel.Principal,
    candidates: Sequence[ReviewCandidateItem], policy_view: ReviewPolicyStoreView,
    source_window_digest: str | None = None,
) -> SkillReviewFallback:
    """Build fallback (§8.10); callers must back policy_view with a fresh SQLite read snapshot."""
    req_ids(owner_id, repo_id, checkout_id, task_id)
    kernel.require_sha256_digest(session_ref)
    if source_window_digest is not None:
        kernel.require_sha256_digest(source_window_digest)
    _, pre_manual = _manual_allowed_for(owner_id, repo_id, policy_view)
    manual_allowed = manual_submission_enabled and pre_manual
    bind = (owner_id, repo_id, checkout_id, task_id, session_ref)
    refs = (
        _readable_binding_refs(bind, candidates, principal, policy_view)
        if (manual_allowed or source_window_digest is None) else ()
    )
    if manual_allowed:
        manual_allowed = _manual_allowed_for(owner_id, repo_id, policy_view)[1]
    dig = source_window_digest or compute_review_window_digest(
        task_id=task_id, session_ref=session_ref, source_refs=refs
    )
    return _build_fallback_from_refs(
        task_id=task_id, session_ref=session_ref, source_window_digest=dig,
        reason=reason, manual_allowed=manual_allowed, refs=refs,
    )


def _check_live_execution_gates(
    live: ReviewLiveContext, *, pinned_fingerprint: skill_review.ReviewProfileFingerprint | None = None
) -> tuple[str | None, bool, bool]:
    policy, manual = _manual_allowed_for(live.owner_id, live.repo_id, live.policy_view)
    sr, fp, tp = live.session_record, live.current_fingerprint, live.target_profile
    bad_bind = (sr.session_ref, sr.repo_id, sr.checkout_id, sr.principal_id) != (
        live.session_ref, live.repo_id, live.checkout_id, live.principal.principal_id
    )
    active_ok = sr.state is continuity.SessionState.ENDED or sr.state is continuity.SessionState.IN_PROGRESS_UNKNOWN
    discard_checks = (
        (bad_bind, "binding_mismatch"), (live.agent_submitted_skill, "agent_already_submitted_skill"),
        (live.review_success_marker_set, "review_success_marker_set"),
        (live.history_unknown_marker_set, "skill_review_history_unknown"),
        (not active_ok, "session_still_active"), (not live.has_review_material, "no_review_material"),
    )
    if discard := next((code for flag, code in discard_checks if flag), None):
        return discard, True, manual
    if not manual or policy is None:
        return "blocked_by_policy", False, False
    prof_bad = (
        not tp.is_complete or fp.recipient_profile.segment_key() != tp.segment_key() or fp.harness_id != tp.harness_id
    )
    quota_bad = live.quota_remaining is None or type(live.quota_remaining) is not int or live.quota_remaining <= 0
    block_checks = (
        (not policy.post_session_review_enabled, "post_session_review_disabled"),
        (live.accounting_locked, "accounting_locked"), (quota_bad, "quota_exhausted"),
        (prof_bad or (pinned_fingerprint is not None and fp != pinned_fingerprint), "profile_unverified"),
    )
    if block := next((reason for cond, reason in block_checks if cond), None):
        return block, False, True
    verdict = verify_review_profile_receipt(
        live.host_receipt, current_fingerprint=fp, registered_observer_channels=live.registered_observer_channels,
        now=live.now, max_age_s=live.max_receipt_age_s, command_argv_matcher=live.command_argv_matcher,
    )
    ok = verdict.state is skill_review.ReviewProfileState.VERIFIED
    return (None, False, True) if ok else ("profile_unverified", False, True)


def _fb(
    live: ReviewLiveContext, win_digest: str, reason: str, manual: bool, pool: Sequence[ReviewCandidateItem]
) -> SkillReviewFallback:
    return build_skill_review_fallback(
        owner_id=live.owner_id, repo_id=live.repo_id, checkout_id=live.checkout_id, task_id=live.task_id,
        session_ref=live.session_ref, source_window_digest=win_digest, reason=reason,
        manual_submission_enabled=manual, principal=live.principal, candidates=pool, policy_view=live.policy_view,
    )


def _build_outbound_payload(selected: Sequence[SelectedReviewItem]) -> ReviewOutboundPayload:
    out_items = tuple(
        OutboundReviewItem(
            s.candidate.source_kind.value, s.candidate.summary_kind, decode_verified_json(s.verified_content_json)
        )
        for s in selected
    )
    raw = canonical.canonical_json({
        "schema_version": REVIEW_INPUT_SCHEMA_VERSION, "prompt_version": REVIEW_PROMPT_VERSION,
        "items": [i.to_dict() for i in out_items],
    })
    dig = canonical.digest_bytes(raw)
    return ReviewOutboundPayload(REVIEW_INPUT_SCHEMA_VERSION, REVIEW_PROMPT_VERSION, out_items, raw, dig)


def _post_scan_confirm(selected: Sequence[SelectedReviewItem], live: ReviewLiveContext) -> str | None:
    for sel in selected:
        if _authorize_item_policy(sel.candidate, live, sel.branch) is not None:
            return "source_unavailable"
    for sel in selected:
        if canonical.canonical_json(sel.candidate.content) != sel.verified_content_json:
            return "source_unavailable"
    policy, manual = _manual_allowed_for(live.owner_id, live.repo_id, live.policy_view)
    if not manual or policy is None:
        return "blocked_by_policy"
    has_new = any(s.branch is ReviewSendBranch.APPROVED_NEW_RECIPIENT for s in selected)
    if has_new and not policy.provider_egress_enabled:
        return "source_unavailable"
    return None if policy.post_session_review_enabled else "post_session_review_disabled"


def prepare_review_job(
    *, live: ReviewLiveContext, candidates: Sequence[ReviewCandidateItem]
) -> ReviewPreparationOutcome:
    """Filter candidates, verify O9 + policy gates, and build outbound payload + internal Job metadata.

    SP4-1/SP4-3 runtime must back ``live.policy_view`` with a fresh per-call SQLite read snapshot,
    rehydrate SQLite provenance, and extend ``ReviewCandidateItem``/digest checks when integrating
    derived ``OBSERVED_HANDOFF_ITEM`` projections whose bytes differ from backing ``CaptureEventRecord``.
    """
    ordered = tuple(sorted(candidates, key=lambda c: (c.sequence, c.source_ref.id, c.item_id)))
    bind = (live.owner_id, live.repo_id, live.checkout_id, live.task_id, live.session_ref)
    gate_reason, discarded, manual = _check_live_execution_gates(live)

    def fail_with_prelim(
        excl: tuple[ExcludedReviewItem, ...], reason: str, disc: bool = False
    ) -> ReviewPreparationOutcome:
        prelim = _readable_binding_refs(bind, ordered, live.principal, live.policy_view)
        p_digest = compute_review_window_digest(task_id=live.task_id, session_ref=live.session_ref, source_refs=prelim)
        if disc:
            return ReviewPreparationOutcome(None, excl, p_digest, reason, None)
        _, live_manual = _manual_allowed_for(live.owner_id, live.repo_id, live.policy_view)
        fb = _build_fallback_from_refs(
            task_id=live.task_id, session_ref=live.session_ref, source_window_digest=p_digest,
            reason=reason, manual_allowed=manual and live_manual, refs=prelim,
        )
        return ReviewPreparationOutcome(None, excl, p_digest, fb.reason, fb)

    if gate_reason is not None:
        return fail_with_prelim((), gate_reason, discarded)
    sibling_tokens = _live_internal_tokens(live, ordered)
    selected: list[SelectedReviewItem] = []
    exclusions: list[ExcludedReviewItem] = []
    for item in ordered:
        sel, reason = _evaluate_candidate(item, live, extra_tokens=sibling_tokens)
        if sel is not None:
            selected.append(sel)
        else:
            assert reason is not None
            exclusions.append(ExcludedReviewItem(item.item_id, item.source_ref, reason))
    excl_t = tuple(exclusions)
    if not selected:
        unapproved = any(e.reason is ExclusionReason.RECIPIENT_MISMATCH_UNAPPROVED for e in excl_t)
        return fail_with_prelim(excl_t, "no_eligible_recipient" if unapproved else "no_eligible_material")
    if post_block := _post_scan_confirm(selected, live):
        return fail_with_prelim(excl_t, post_block)
    sel_refs = dedup_event_refs(s.candidate.source_ref for s in selected)
    win_digest = compute_review_window_digest(task_id=live.task_id, session_ref=live.session_ref, source_refs=sel_refs)
    outbound = _build_outbound_payload(selected)
    if len(outbound.canonical_bytes) > MAX_REVIEW_OUTBOUND_BYTES:
        fb = _fb(live, win_digest, "input_too_large", manual, ordered)
        return ReviewPreparationOutcome(None, excl_t, win_digest, fb.reason, fb)
    internal = build_internal_metadata(live, selected, win_digest)
    return ReviewPreparationOutcome(
        PreparedReviewJob(internal, tuple(selected), excl_t, outbound, ordered), excl_t, win_digest, None, None
    )


def recheck_before_send(
    *, job: PreparedReviewJob, live: ReviewLiveContext, fallback_candidates: Sequence[ReviewCandidateItem] | None = None
) -> ReviewSendGateOutcome:
    """Re-verify policy, O9 receipt, ACL/quarantine, and payload/metadata before send/retry.

    SP4-1/SP4-3 callers must back ``live.policy_view`` with a fresh per-attempt SQLite read
    snapshot and rehydrate authoritative provenance before every send/retry attempt.
    """
    meta, pool = job.internal_metadata, candidate_pool(job, fallback_candidates)

    def fail(reason_code: str, disc: bool = False) -> ReviewSendGateOutcome:
        fb = None if disc else _fb(live, meta.window_digest, reason_code, manual, pool)
        return ReviewSendGateOutcome(False, None, fb.reason if fb is not None else reason_code, disc, fb)

    if (live.job_id, live.owner_id, live.repo_id, live.checkout_id, live.task_id, live.session_ref) != (
        meta.job_id, meta.owner_id, meta.repo_id, meta.checkout_id, meta.task_id, meta.session_ref
    ):
        return ReviewSendGateOutcome(False, None, "binding_mismatch", True, None)
    sel0 = dedup_event_refs(s.candidate.source_ref for s in job.selected_items)
    pre_win = compute_review_window_digest(task_id=meta.task_id, session_ref=meta.session_ref, source_refs=sel0)
    if pre_win != meta.window_digest:
        raise invalid_input("prepared outbound payload or internal metadata tampered")
    reason, discarded, manual = _check_live_execution_gates(live, pinned_fingerprint=meta.pinned_fingerprint)
    if reason is None and live.target_profile.segment_key() != meta.target_profile.segment_key():
        reason = "profile_unverified"
    if reason is not None:
        return fail(reason, discarded)
    if not job.selected_items:
        return fail("no_eligible_material")
    token_pool = (*job.fallback_pool, *(s.candidate for s in job.selected_items), *(fallback_candidates or ()))
    sibling_tokens = _live_internal_tokens(live, token_pool)
    rechecked: list[SelectedReviewItem] = []
    for selected in job.selected_items:
        re_sel, err = _evaluate_candidate(selected.candidate, live, extra_tokens=sibling_tokens)
        if re_sel is None or re_sel.branch is not selected.branch or err is not None:
            return fail("source_unavailable")
        rechecked.append(re_sel)
    expected = _build_outbound_payload(rechecked)
    payload_items_bytes = canonical.canonical_json({
        "schema_version": job.outbound_payload.schema_version, "prompt_version": job.outbound_payload.prompt_version,
        "items": [i.to_dict() for i in job.outbound_payload.items]})
    sel_refs = dedup_event_refs(s.candidate.source_ref for s in rechecked)
    win = compute_review_window_digest(task_id=meta.task_id, session_ref=meta.session_ref, source_refs=sel_refs)
    exp_meta = build_internal_metadata(live, rechecked, win)
    if (
        job.outbound_payload != expected or payload_items_bytes != expected.canonical_bytes
        or len(expected.canonical_bytes) > MAX_REVIEW_OUTBOUND_BYTES or win != meta.window_digest
        or meta.branch is not exp_meta.branch
        or (meta.source_refs, meta.lineage, meta.internal_receipt_ids, meta.item_lineages)
        != (exp_meta.source_refs, exp_meta.lineage, exp_meta.internal_receipt_ids, exp_meta.item_lineages)
    ):
        raise invalid_input("prepared outbound payload or internal metadata tampered")
    if post_block := _post_scan_confirm(rechecked, live):
        return fail(post_block)
    return ReviewSendGateOutcome(True, expected.canonical_bytes, None, False, None)


def execute_prepared_review(
    *, job: PreparedReviewJob, live: ReviewLiveContext, runner: skill_review.ReviewRunnerPort,
    request_template: skill_review.ReviewRunRequest, fallback_candidates: Sequence[ReviewCandidateItem] | None = None,
    post_run_policy_view_factory: Callable[[], ReviewPolicyStoreView] | None = None,
) -> ReviewSendExecutionOutcome:
    """Recheck live gates, run runner if eligible, else build fallback using fresh ``post_run_policy_view_factory``."""
    gate = recheck_before_send(job=job, live=live, fallback_candidates=fallback_candidates)
    if not gate.allowed_to_send:
        return ReviewSendExecutionOutcome(False, gate, None, gate.fallback)
    assert gate.outbound_bytes is not None
    req = replace(request_template, prompt_text=gate.outbound_bytes.decode("utf-8"))
    res = runner.run(receipt=live.host_receipt, current_fingerprint=live.current_fingerprint, request=req, now=live.now)
    if not res.spawned or res.timed_out or res.exit_code != 0:
        win_dig = job.internal_metadata.window_digest
        # Preserve res for §8.10 accounting even if opening/reading the post-run policy snapshot fails.
        try:
            if post_run_policy_view_factory is not None:
                post_view = post_run_policy_view_factory()
                if post_view is None:
                    raise invalid_input("post-run policy view factory returned None")
                live = replace(live, policy_view=post_view)
            fb = _fb(live, win_dig, res.fallback_reason or "runner_failed", True,
                     candidate_pool(job, fallback_candidates))
        except Exception:  # noqa: BLE001
            log_failure("review_post_run_policy")
            fb = policy_read_failed_fallback(live.task_id, live.session_ref, win_dig)
            return ReviewSendExecutionOutcome(True, gate, res, fb, "post_run_policy_read_failed")
        return ReviewSendExecutionOutcome(True, gate, res, fb)
    return ReviewSendExecutionOutcome(True, gate, res, None)
