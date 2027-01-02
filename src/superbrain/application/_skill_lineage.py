"""Whether what a skill was made from lets it leave its project."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from superbrain.core.kernel import LineageRef, SkillRef

if TYPE_CHECKING:
    from superbrain.application._skill_promotion_eval import (
        PromotionPolicyReadPort,
        PromotionStoreReadPort,
        SourceRestrictionsCheckPort,
    )


def has_restricted_skill_lineage(
    skills: PromotionStoreReadPort,
    ref: SkillRef,
    *,
    policy: PromotionPolicyReadPort | None = None,
    restrictions: SourceRestrictionsCheckPort | None = None,
    extra_lineage: Sequence[LineageRef] = (),
) -> bool:
    """Return True if ``ref`` depends on unknown or restricted skill/evidence lineage sources."""
    anc_blocked = getattr(skills, "has_blocked_skill_ancestors", None)
    if callable(anc_blocked) and anc_blocked(ref):
        return True
    sources, has_unknown = skills.skill_lineage_sources(ref)
    if has_unknown:
        return True
    ev_getter = getattr(skills, "read_skill_evidence_lineage", None)
    ev_sources: tuple[LineageRef, ...] = ()
    if callable(ev_getter):
        res_ev = ev_getter(ref)
        if isinstance(res_ev, tuple) and len(res_ev) == 2:
            ev_list, ev_missing = res_ev
            if ev_missing:
                return True
            if isinstance(ev_list, tuple):
                ev_sources = ev_list
    tomb_fn = None if policy is None else getattr(policy, "is_tombstoned", None)
    for src in (*sources, *ev_sources, *extra_lineage):
        if src.source.kind == "skill" and not skills.resolve_skill_source_for_egress(src):
            return True
        if policy is not None:
            if policy.is_quarantined(src.source.digest):
                return True
            if src.source.kind == "skill" and src.source.revision_epoch is not None and policy.is_skill_revoked(
                skill_id=src.source.id, revision_epoch=src.source.revision_epoch,
                revision=src.source.revision, digest=src.source.digest,
            ):
                return True
            if callable(tomb_fn) and (tomb_fn("event", src.source.id) or tomb_fn(src.source.kind, src.source.id)):
                return True
        if restrictions is not None and restrictions.is_restricted(src):
            return True
    return False


def may_not_leave_project(
    skills: PromotionStoreReadPort,
    ref: SkillRef,
    *,
    policy: PromotionPolicyReadPort,
    restrictions: SourceRestrictionsCheckPort | None = None,
    extra_lineage: Sequence[LineageRef] = (),
) -> bool:
    """Not known counts as not allowed: every record between ``ref`` and its sources must be there and readable."""
    found = skills.skill_provenance(ref)
    return bool(found.unknown) or has_restricted_skill_lineage(
        skills, ref, policy=policy, restrictions=restrictions, extra_lineage=(*found.sources, *extra_lineage)
    )
