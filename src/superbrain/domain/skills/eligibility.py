"""Pure eligibility, scope ACL, and status precedence rules for SP3 skills (§19 table 3.2)."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from superbrain.ports.skills import SkillRef, SkillScope, SkillStatus


def is_closure_quarantined(
    *,
    closure_digest: str,
    l1_ref: str,
    resource_digests: Iterable[str],
    is_quarantined: Callable[[str], bool],
) -> bool:
    """Return True iff the closure manifest, ``SKILL.md`` blob (``l1_ref``), or any attachment is quarantined."""
    if is_quarantined(closure_digest) or is_quarantined(l1_ref):
        return True
    return any(is_quarantined(d) for d in resource_digests)


def is_readable_in_scope(
    *,
    skill_scope: SkillScope,
    skill_owner_id: str,
    skill_repo_id: str | None,
    caller_owner_id: str,
    caller_repo_id: str,
) -> bool:
    """Return True iff caller ``(caller_owner_id, caller_repo_id)`` has read access to the skill."""
    if skill_scope is SkillScope.PROJECT:
        return skill_owner_id == caller_owner_id and skill_repo_id == caller_repo_id
    if skill_scope is SkillScope.OWNER:
        return skill_owner_id == caller_owner_id
    return False


def is_served_by_selection(status: SkillStatus) -> bool:
    """Return True iff ``status`` may appear in ``prepare_task`` / ``search_knowledge``."""
    return status is SkillStatus.ACTIVE


def is_explicit_read_allowed(status: SkillStatus) -> bool:
    """Return True iff explicit ``get_artifact`` without ``delivery_id`` may serve content."""
    return status in {SkillStatus.ACTIVE, SkillStatus.DORMANT}


def any_digest_quarantined(digests: Iterable[str], quarantined: frozenset[str]) -> bool:
    """Return True iff any closure digest is currently quarantined in ``policy.db``."""
    return any(d in quarantined for d in digests)


def effective_pin_matches(
    *,
    pinned_ref: SkillRef | None,
    candidate_ref: SkillRef,
) -> bool:
    """Return True iff ``candidate_ref`` satisfies the repo's hard pin for its family."""
    if pinned_ref is None:
        return True
    return pinned_ref == candidate_ref
