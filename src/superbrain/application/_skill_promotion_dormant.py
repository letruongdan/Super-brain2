"""90-day dormant state machine sweep and owner recovery operations for SP4-4."""

from __future__ import annotations

from datetime import datetime

from superbrain.application._skill_promotion_eval import (
    PromotionPolicyReadPort,
    SourceRestrictionsCheckPort,
    has_restricted_skill_lineage,
    verify_restore_epoch_parity,
)
from superbrain.application._skill_promotion_variants import (
    StoreCasTxPort,
    VariantStorePort,
    parse_iso_utc,
    require_owner_cli,
    utc_iso,
)
from superbrain.core._kernel_skills import SkillRef, SkillScope, SkillStatus
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import Principal
from superbrain.domain.skills.promotion import DormantThresholdConfig, is_idle_for_dormant


def _require_dormant_policy_unlocked(skills: VariantStorePort, policy: PromotionPolicyReadPort) -> None:
    live_epoch = skills.current_restore_epoch()
    verify_restore_epoch_parity(live_epoch, policy.live_restore_epoch())
    if policy.is_skill_serving_blocked_by_dr_lock(live_epoch):
        raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "policy_locked")


def sweep_dormant_variants_op(
    store: StoreCasTxPort,
    skills: VariantStorePort,
    *,
    owner_id: str,
    now: datetime,
    config: DormantThresholdConfig | None = None,
    policy: PromotionPolicyReadPort | None = None,
) -> tuple[SkillRef, ...]:
    """Mark active owner variants dormant iff idle >= ``config.idle_days`` without shifting pins."""
    if policy is not None:
        _require_dormant_policy_unlocked(skills, policy)
    eff_cfg = config or DormantThresholdConfig()
    dorm_map = {(d.group_id, d.variant_key): d for d in skills.list_dormant_states(owner_id)}
    owner_heads = skills.list_scope_head_rows(owner_id=owner_id, scope=SkillScope.OWNER, repo_key="")
    transitioned: list[SkillRef] = []
    seen_variants: set[tuple[str, str]] = set()
    now_iso = utc_iso(now)
    with store.transaction() as tx:
        for head in sorted(owner_heads, key=lambda r: (r.family_id, r.variant_key)):
            gid = head.family_id
            vkey = head.variant_key
            if (gid, vkey) in seen_variants or head.status is not SkillStatus.ACTIVE:
                continue
            seen_variants.add((gid, vkey))
            state = dorm_map.get((gid, vkey))
            last_iso = state.last_activity_at if state is not None else head.created_at
            if state is not None and state.status != "active":
                continue
            if not is_idle_for_dormant(parse_iso_utc(last_iso), now=now, config=eff_cfg):
                continue
            revs = skills.tx_transition_variant_dormancy(
                tx,
                owner_id=owner_id,
                group_id=gid,
                variant_key=vkey,
                from_status="active",
                to_status="dormant",
                last_activity_at=last_iso,
                marked_dormant_at=now_iso,
                recovered_at=None,
                recovered_by=None,
                now=now,
            )
            transitioned.extend(revs)
    return tuple(transitioned)


def restore_dormant_variant_op(
    store: StoreCasTxPort,
    skills: VariantStorePort,
    policy: PromotionPolicyReadPort,
    *,
    actor: Principal,
    owner_id: str,
    group_id: str,
    variant_key: str,
    now: datetime,
    restrictions: SourceRestrictionsCheckPort | None = None,
) -> SkillRef:
    """Recover dormant variant back to ``active`` cleanly without changing ``skill_pins`` or defaults."""
    require_owner_cli(actor, owner_id)
    _require_dormant_policy_unlocked(skills, policy)
    owner_heads = [
        r
        for r in skills.list_scope_head_rows(owner_id=owner_id, scope=SkillScope.OWNER, repo_key="")
        if r.family_id == group_id and r.variant_key == variant_key
    ]
    if not owner_heads:
        raise BrainError(ErrorCode.NOT_FOUND, "owner variant head not found")
    head = owner_heads[0]
    head_ref = head.ref
    dorm_map = {(d.group_id, d.variant_key): d for d in skills.list_dormant_states(owner_id)}
    state = dorm_map.get((group_id, variant_key))
    if head.status is not SkillStatus.DORMANT and (state is None or state.status != "dormant"):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "variant is not dormant")
    sibs = [
        r
        for r in skills.list_owner_variant_revisions(owner_id=owner_id, group_id=group_id, variant_key=variant_key)
        if r.status is not SkillStatus.REJECTED
    ]
    for rev in sibs or [head]:
        r_ref = rev.ref
        if (
            policy.is_skill_revoked(
                skill_id=r_ref.skill_id,
                revision_epoch=r_ref.revision_epoch,
                revision=r_ref.revision,
                digest=r_ref.digest,
            )
            or policy.is_quarantined(r_ref.digest)
            or policy.is_quarantined(rev.l1_ref)
            or any(policy.is_quarantined(meta.digest) for meta in rev.resources)
        ):
            raise BrainError(ErrorCode.QUARANTINED, "cannot restore revoked or quarantined variant")
        if has_restricted_skill_lineage(skills, r_ref, restrictions=restrictions):
            raise BrainError(ErrorCode.QUARANTINED, "cannot restore variant with restricted lineage")
    now_iso = utc_iso(now)
    with store.transaction() as tx:
        skills.tx_transition_variant_dormancy(
            tx,
            owner_id=owner_id,
            group_id=group_id,
            variant_key=variant_key,
            from_status="dormant",
            to_status="active",
            last_activity_at=now_iso,
            marked_dormant_at=None,
            recovered_at=now_iso,
            recovered_by=actor.principal_id,
            now=now,
        )
    return head_ref
