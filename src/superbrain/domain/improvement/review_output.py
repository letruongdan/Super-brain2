"""Strict ``skill_review_output_v1`` JSON output parser for headless SP4-2 skill review (§8.10)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import require_decimal
from superbrain.domain.improvement.admission import REVIEW_OUTPUT_VERSION
from superbrain.domain.skills.model import (
    compute_skill_closure_digest,
    parse_skill_draft,
    parse_skill_patch,
    render_skill_md,
)
from superbrain.ports.skills import SkillDraft, SkillPatch

MAX_REVIEW_OUTPUT_BYTES = 128 * 1024
MAX_REVIEW_OUTPUT_DEPTH = 32

_TOP_LEVEL_KEYS: frozenset[str] = frozenset({"schema_version", "outcome", "candidate", "cost_usd"})
_DRAFT_KEYS: frozenset[str] = frozenset({
    "kind",
    "title",
    "when_to_use",
    "procedure",
    "pitfalls",
    "verification",
    "harness_notes",
    "tags",
    "capabilities",
    "resources",
    "variant_of",
    "adopt",
    "client_risk_hint",
})
_PATCH_KEYS: frozenset[str] = frozenset({
    "kind",
    "base_ref",
    "title",
    "when_to_use",
    "procedure",
    "pitfalls",
    "verification",
    "harness_notes",
    "tags",
    "capabilities",
    "resources",
    "adopt",
    "client_risk_hint",
})

__all__ = [
    "MAX_REVIEW_OUTPUT_BYTES",
    "REVIEW_OUTPUT_VERSION",
    "ParsedReviewOutput",
    "check_json_nesting_depth",
    "parse_review_output_v1",
]


@dataclass(frozen=True)
class ParsedReviewOutput:
    """Validated ``skill_review_output_v1`` payload produced by a verified review runner."""

    schema_version: str
    outcome: Literal["no_candidate", "candidate"]
    candidate_kind: Literal["draft", "patch"] | None
    draft: SkillDraft | None
    patch: SkillPatch | None
    cost_usd: str = "unknown"


def _parse_error(msg: str = "parse_error") -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, msg)


def _reject_json_constant(token: str) -> object:
    raise _parse_error(f"invalid json constant in review output: {token}")


def _reject_dup_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for key, val in pairs:
        if key in out:
            raise _parse_error(f"duplicate json key in review output: {key}")
        out[key] = val
    return out


def _parse_cost_usd(raw_val: object) -> str:
    if raw_val is None:
        return "unknown"
    if isinstance(raw_val, bool) or not isinstance(raw_val, str):
        raise _parse_error("cost_usd must be a canonical decimal string or 'unknown'")
    if raw_val == "unknown":
        return "unknown"
    canonical_dec = require_decimal(raw_val)
    try:
        dec = Decimal(canonical_dec)
    except InvalidOperation as exc:
        raise _parse_error("invalid decimal cost_usd") from exc
    if not dec.is_finite() or dec < 0:
        raise _parse_error("negative or non-finite cost_usd")
    return canonical_dec


def _require_no_adopt(candidate: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    cleaned = dict(candidate)
    if "adopt" in cleaned:
        adopt_val = cleaned["adopt"]
        if adopt_val is not False:
            raise _parse_error("review output may not request adopt=true")
    else:
        cleaned["adopt"] = False
    return cleaned


def check_json_nesting_depth(text: str, *, max_depth: int = MAX_REVIEW_OUTPUT_DEPTH) -> None:
    """Iteratively verify lexical JSON nesting depth <= ``max_depth`` before ``json.loads``."""
    depth = 0
    in_string = False
    escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "{[":
            depth += 1
            if depth > max_depth:
                raise _parse_error("review output JSON nesting depth exceeded")
        elif ch in "}]" and depth > 0:
            depth -= 1


_check_json_nesting_depth = check_json_nesting_depth


def parse_review_output_v1(raw_bytes: bytes) -> ParsedReviewOutput:
    """Parse strict ``skill_review_output_v1`` UTF-8 JSON (max 1 draft|patch or ``no_candidate``)."""
    if not isinstance(raw_bytes, bytes) or not raw_bytes or len(raw_bytes) > MAX_REVIEW_OUTPUT_BYTES:
        raise _parse_error("empty or oversized review output")
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _parse_error("invalid UTF-8 review output") from exc
    _check_json_nesting_depth(text)
    try:
        parsed = json.loads(
            text,
            parse_constant=_reject_json_constant,
            object_pairs_hook=_reject_dup_keys,
        )
    except (ValueError, TypeError, RecursionError, OverflowError, MemoryError) as exc:
        raise _parse_error("invalid JSON review output") from exc
    if not isinstance(parsed, dict):
        raise _parse_error("review output top-level must be JSON object")
    extra_top = set(parsed) - _TOP_LEVEL_KEYS
    if extra_top:
        raise _parse_error(f"unexpected top-level keys: {sorted(extra_top)}")
    if parsed.get("schema_version") != REVIEW_OUTPUT_VERSION:
        raise _parse_error("review output schema_version mismatch")

    cost_usd = _parse_cost_usd(parsed.get("cost_usd"))
    outcome = parsed.get("outcome")
    raw_candidate = parsed.get("candidate")

    if outcome == "no_candidate":
        if raw_candidate is not None:
            raise _parse_error("no_candidate output must not contain candidate")
        return ParsedReviewOutput(
            schema_version=REVIEW_OUTPUT_VERSION,
            outcome="no_candidate",
            candidate_kind=None,
            draft=None,
            patch=None,
            cost_usd=cost_usd,
        )

    if outcome != "candidate" or not isinstance(raw_candidate, Mapping):
        raise _parse_error("invalid review output outcome or candidate")

    kind = raw_candidate.get("kind")
    if kind == "draft":
        extra_cand = set(raw_candidate) - _DRAFT_KEYS
        if extra_cand:
            raise _parse_error(f"unexpected draft keys: {sorted(extra_cand)}")
        draft_obj = parse_skill_draft(_require_no_adopt(raw_candidate))
        md_bytes = render_skill_md(
            title=draft_obj.title,
            when_to_use=draft_obj.when_to_use,
            procedure=draft_obj.procedure,
            pitfalls=draft_obj.pitfalls,
            verification=draft_obj.verification,
            harness_notes=draft_obj.harness_notes,
        )
        res_pairs = tuple((r.name, r.decoded_bytes()) for r in draft_obj.resources)
        compute_skill_closure_digest(md_bytes, res_pairs)
        return ParsedReviewOutput(
            schema_version=REVIEW_OUTPUT_VERSION,
            outcome="candidate",
            candidate_kind="draft",
            draft=draft_obj,
            patch=None,
            cost_usd=cost_usd,
        )

    if kind == "patch":
        extra_cand = set(raw_candidate) - _PATCH_KEYS
        if extra_cand:
            raise _parse_error(f"unexpected patch keys: {sorted(extra_cand)}")
        patch_obj = parse_skill_patch(_require_no_adopt(raw_candidate))
        return ParsedReviewOutput(
            schema_version=REVIEW_OUTPUT_VERSION,
            outcome="candidate",
            candidate_kind="patch",
            draft=None,
            patch=patch_obj,
            cost_usd=cost_usd,
        )

    raise _parse_error("invalid candidate kind in review output")
