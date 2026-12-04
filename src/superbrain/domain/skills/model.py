"""Pure domain skill DTOs, parsers, and §19 boundary helpers (SP3-1)."""

from __future__ import annotations

from collections.abc import Mapping

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.skills import (
    MAX_CLOSURE_BYTES,
    MAX_L0_SUMMARY_BYTES,
    MAX_RESOURCE_BYTES,
    MAX_RESOURCE_COUNT,
    MAX_RESOURCE_PATH_BYTES,
    MAX_SIMILAR_SKILL_REFS,
    MAX_SKILL_CAPABILITIES,
    MAX_SKILL_MD_BYTES,
    MAX_SKILL_TAGS,
    MAX_SKILL_TITLE_CHARS,
    MAX_WHEN_TO_USE_BYTES,
    LocalSelectionTraceDTO,
    SkillDetailDTO,
    SkillDraft,
    SkillNotStoredPolicyResult,
    SkillPatch,
    SkillPinChange,
    SkillPinChangedSubmissionResult,
    SkillPinState,
    SkillPinStateDTO,
    SkillRef,
    SkillResourceInput,
    SkillReviewSeam,
    SkillScope,
    SkillSource,
    SkillStatus,
    SkillStoredSubmissionResult,
    SkillSubmissionResult,
    SkillSummaryDTO,
    SkillUsageBreakdownDTO,
    SkillVariantGroupDTO,
    compute_skill_closure_digest,
    render_skill_md,
    truncate_l0_summary,
)

__all__ = [
    "MAX_CLOSURE_BYTES",
    "MAX_L0_SUMMARY_BYTES",
    "MAX_RESOURCE_BYTES",
    "MAX_RESOURCE_COUNT",
    "MAX_RESOURCE_PATH_BYTES",
    "MAX_SIMILAR_SKILL_REFS",
    "MAX_SKILL_CAPABILITIES",
    "MAX_SKILL_MD_BYTES",
    "MAX_SKILL_TAGS",
    "MAX_SKILL_TITLE_CHARS",
    "MAX_WHEN_TO_USE_BYTES",
    "LocalSelectionTraceDTO",
    "SkillDetailDTO",
    "SkillDraft",
    "SkillNotStoredPolicyResult",
    "SkillPatch",
    "SkillPinChange",
    "SkillPinChangedSubmissionResult",
    "SkillPinState",
    "SkillPinStateDTO",
    "SkillRef",
    "SkillResourceInput",
    "SkillReviewSeam",
    "SkillScope",
    "SkillSource",
    "SkillStatus",
    "SkillStoredSubmissionResult",
    "SkillSubmissionResult",
    "SkillSummaryDTO",
    "SkillUsageBreakdownDTO",
    "SkillVariantGroupDTO",
    "compute_skill_closure_digest",
    "parse_skill_draft",
    "parse_skill_patch",
    "parse_skill_pin_change",
    "render_skill_md",
    "truncate_l0_summary",
]


def _parse_resources(raw: object) -> tuple[SkillResourceInput, ...]:
    if not isinstance(raw, list):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    out: list[SkillResourceInput] = []
    for item in raw:
        if not isinstance(item, Mapping):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        out.append(SkillResourceInput.from_dict(item))
    return tuple(out)


def _parse_str_tuple(raw: object) -> tuple[str, ...]:
    if not isinstance(raw, list) or not all(isinstance(v, str) for v in raw):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    return tuple(raw)


def parse_skill_draft(raw: Mapping[str, JsonValue]) -> SkillDraft:
    """Parse validated wire ``skill_draft`` dict into a domain ``SkillDraft``."""
    if not isinstance(raw, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    raw_variant = raw.get("variant_of")
    variant_of = SkillRef.from_dict(raw_variant) if isinstance(raw_variant, Mapping) else None
    if raw_variant is not None and variant_of is None:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    raw_notes = raw.get("harness_notes")
    if raw_notes is not None and not isinstance(raw_notes, str):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    raw_hint = raw.get("client_risk_hint")
    if raw_hint is not None and not isinstance(raw_hint, str):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    adopt = raw.get("adopt", False)
    if not isinstance(adopt, bool):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    return SkillDraft(
        title=str(raw.get("title", "")),
        when_to_use=str(raw.get("when_to_use", "")),
        procedure=str(raw.get("procedure", "")),
        pitfalls=str(raw.get("pitfalls", "")),
        verification=str(raw.get("verification", "")),
        harness_notes=raw_notes,
        tags=_parse_str_tuple(raw["tags"]) if "tags" in raw else (),
        capabilities=_parse_str_tuple(raw["capabilities"]) if "capabilities" in raw else (),
        resources=_parse_resources(raw["resources"]) if "resources" in raw else (),
        variant_of=variant_of,
        adopt=adopt,
        client_risk_hint=raw_hint,
    )


def parse_skill_patch(raw: Mapping[str, JsonValue]) -> SkillPatch:
    """Parse validated wire ``skill_patch`` dict into a domain ``SkillPatch``."""
    if not isinstance(raw, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    raw_base = raw.get("base_ref")
    if not isinstance(raw_base, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    adopt = raw.get("adopt", False)
    if not isinstance(adopt, bool):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    raw_hint = raw.get("client_risk_hint")
    if raw_hint is not None and not isinstance(raw_hint, str):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")

    def _opt_str(key: str) -> str | None:
        if key not in raw:
            return None
        val = raw[key]
        if not isinstance(val, str):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        return val

    return SkillPatch(
        base_ref=SkillRef.from_dict(raw_base),
        title=_opt_str("title"),
        when_to_use=_opt_str("when_to_use"),
        procedure=_opt_str("procedure"),
        pitfalls=_opt_str("pitfalls"),
        verification=_opt_str("verification"),
        harness_notes=_opt_str("harness_notes"),
        tags=_parse_str_tuple(raw["tags"]) if "tags" in raw else None,
        capabilities=_parse_str_tuple(raw["capabilities"]) if "capabilities" in raw else None,
        resources=_parse_resources(raw["resources"]) if "resources" in raw else None,
        adopt=adopt,
        client_risk_hint=raw_hint,
    )


def parse_skill_pin_change(raw: Mapping[str, JsonValue]) -> SkillPinChange:
    """Parse validated wire ``skill_pin`` dict into a domain ``SkillPinChange``."""
    if not isinstance(raw, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    raw_target = raw.get("target_ref")
    target_ref = SkillRef.from_dict(raw_target) if isinstance(raw_target, Mapping) else None
    if raw_target is not None and target_ref is None:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    return SkillPinChange(
        family_id=str(raw.get("family_id", "")),
        action=str(raw.get("action", "")),
        target_ref=target_ref,
    )
