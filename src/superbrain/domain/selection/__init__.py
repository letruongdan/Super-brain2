"""Offline local skill & lesson selection and budget packing (SP3-4, O5)."""

from superbrain.domain.selection.local import (
    BM25_B,
    BM25_K1,
    DEFAULT_CANDIDATE_CAP_LESSONS,
    DEFAULT_CANDIDATE_CAP_SKILLS,
    DEFAULT_CONTEXT_BUDGET_TOKENS,
    DEFAULT_RETURN_CAP_LESSONS,
    DEFAULT_RETURN_CAP_SKILLS,
    LessonCandidate,
    LocalSelectionResult,
    SkillCandidate,
    harness_capabilities_for,
    select_local,
)

__all__ = [
    "BM25_B",
    "BM25_K1",
    "DEFAULT_CANDIDATE_CAP_LESSONS",
    "DEFAULT_CANDIDATE_CAP_SKILLS",
    "DEFAULT_CONTEXT_BUDGET_TOKENS",
    "DEFAULT_RETURN_CAP_LESSONS",
    "DEFAULT_RETURN_CAP_SKILLS",
    "LessonCandidate",
    "LocalSelectionResult",
    "SkillCandidate",
    "harness_capabilities_for",
    "select_local",
]
