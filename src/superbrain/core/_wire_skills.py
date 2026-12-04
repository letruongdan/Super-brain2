"""Strict MCP v2 wire validators for SP3 skill mutations, reads, and AppliedRefs."""

from __future__ import annotations

from superbrain.core._json_parse import MAX_WIRE_TEXT_BYTES
from superbrain.core._kernel_skills import (
    MAX_CLOSURE_BYTES,
    MAX_RESOURCE_COUNT,
    MAX_SKILL_CAPABILITIES,
    MAX_SKILL_MD_BYTES,
    MAX_SKILL_TAGS,
    MAX_SKILL_TITLE_CHARS,
    MAX_WHEN_TO_USE_BYTES,
    SkillRef,
    check_utf8_strict,
    decode_skill_resource_bytes,
    render_skill_md,
    validate_resource_relpath,
)
from superbrain.core._wire_handoff import check_wire_keys
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    ObjectRef,
    require_non_negative_int,
    require_opaque_id,
    require_positive_int,
)

_NON_SKILL_ARTIFACT_KINDS = frozenset({"handoff", "lesson", "continuity", "context", "gate"})
_VALID_SKILL_PIN_ACTIONS = frozenset({"pin", "unpin", "acknowledge_pin_loss"})
_VALID_CLIENT_RISK_HINTS = frozenset({"low", "high"})


def validate_skill_ref(value: JsonValue) -> SkillRef:
    """Validate canonical 4-field ``SkillRef``."""
    if not isinstance(value, dict):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    return SkillRef.from_dict(value)


def _validate_string_list(value: JsonValue, *, max_items: int, max_chars: int, as_opaque: bool = False) -> None:
    if not isinstance(value, list) or len(value) > max_items:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str) or not (1 <= len(item) <= max_chars):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        if as_opaque:
            require_opaque_id(item)
        else:
            check_utf8_strict(item)
        if item in seen:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        seen.add(item)


def _validate_resources_list(value: JsonValue) -> int:
    if not isinstance(value, list) or len(value) > MAX_RESOURCE_COUNT:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    seen_names: set[str] = set()
    total_bytes = 0
    for item in value:
        if not isinstance(item, dict):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        check_wire_keys(
            item,
            required=frozenset({"name", "encoding", "content"}),
            optional=frozenset({"executable"}),
        )
        name = validate_resource_relpath(item["name"])
        folded = name.casefold()
        if folded in seen_names:
            raise BrainError(ErrorCode.INVALID_INPUT, "duplicate resource digest name")
        seen_names.add(folded)
        raw = decode_skill_resource_bytes(item["encoding"], item["content"])
        total_bytes += len(raw)
        if "executable" not in item:
            item["executable"] = False
        elif not isinstance(item["executable"], bool):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    return total_bytes


def _validate_common_skill_fields(obj: dict[str, JsonValue]) -> int:
    if "title" in obj:
        title = check_utf8_strict(obj["title"])
        if len(title) > MAX_SKILL_TITLE_CHARS:
            raise BrainError(ErrorCode.INVALID_INPUT, "string exceeds size limit")
    if "when_to_use" in obj:
        check_utf8_strict(obj["when_to_use"], max_bytes=MAX_WHEN_TO_USE_BYTES)
    for text_field in ("procedure", "pitfalls", "verification"):
        if text_field in obj:
            check_utf8_strict(obj[text_field], max_bytes=MAX_WIRE_TEXT_BYTES)
    if "harness_notes" in obj:
        check_utf8_strict(obj["harness_notes"], max_bytes=MAX_WIRE_TEXT_BYTES, allow_empty=True)
    if "tags" in obj:
        _validate_string_list(obj["tags"], max_items=MAX_SKILL_TAGS, max_chars=64, as_opaque=False)
    if "capabilities" in obj:
        _validate_string_list(obj["capabilities"], max_items=MAX_SKILL_CAPABILITIES, max_chars=128, as_opaque=True)
    resource_bytes = 0
    if "resources" in obj:
        resource_bytes = _validate_resources_list(obj["resources"])
    if "adopt" not in obj:
        obj["adopt"] = False
    elif not isinstance(obj["adopt"], bool):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if "client_risk_hint" in obj:
        hint = obj["client_risk_hint"]
        if not isinstance(hint, str) or hint not in _VALID_CLIENT_RISK_HINTS:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    return resource_bytes


def validate_skill_draft(value: JsonValue) -> None:
    """Validate and normalize ``SkillDraftInput``."""
    if not isinstance(value, dict):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    check_wire_keys(
        value,
        required=frozenset({"title", "when_to_use", "procedure", "pitfalls", "verification"}),
        optional=frozenset(
            {
                "harness_notes",
                "tags",
                "capabilities",
                "resources",
                "variant_of",
                "adopt",
                "client_risk_hint",
            }
        ),
    )
    if "variant_of" in value:
        validate_skill_ref(value["variant_of"])
    resource_bytes = _validate_common_skill_fields(value)
    harness_notes = value.get("harness_notes")
    skill_md_bytes = render_skill_md(
        title=str(value["title"]),
        when_to_use=str(value["when_to_use"]),
        procedure=str(value["procedure"]),
        pitfalls=str(value["pitfalls"]),
        verification=str(value["verification"]),
        harness_notes=str(harness_notes) if isinstance(harness_notes, str) else None,
    )
    if len(skill_md_bytes) + resource_bytes > MAX_CLOSURE_BYTES:
        raise BrainError(ErrorCode.INVALID_INPUT, "payload exceeds size limit")


def validate_skill_patch(value: JsonValue) -> None:
    """Validate and normalize ``SkillPatchInput``."""
    if not isinstance(value, dict):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    check_wire_keys(
        value,
        required=frozenset({"base_ref"}),
        optional=frozenset(
            {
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
            }
        ),
    )
    if len(value) < 2:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    validate_skill_ref(value["base_ref"])
    resource_bytes = _validate_common_skill_fields(value)
    if resource_bytes + MAX_SKILL_MD_BYTES > MAX_CLOSURE_BYTES and resource_bytes > MAX_CLOSURE_BYTES:
        raise BrainError(ErrorCode.INVALID_INPUT, "payload exceeds size limit")


def validate_skill_pin(value: JsonValue) -> None:
    """Validate ``SkillPinInput``."""
    if not isinstance(value, dict):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    check_wire_keys(
        value,
        required=frozenset({"family_id", "action"}),
        optional=frozenset({"target_ref"}),
    )
    require_opaque_id(value["family_id"], label="family_id")
    action = value["action"]
    if not isinstance(action, str) or action not in _VALID_SKILL_PIN_ACTIONS:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if action == "pin":
        if "target_ref" not in value:
            raise BrainError(ErrorCode.INVALID_INPUT, "missing required field")
        validate_skill_ref(value["target_ref"])
    elif "target_ref" in value:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")


def normalize_get_artifact_args(
    business: dict[str, JsonValue],
    *,
    require_idempotency_key: object,
) -> None:
    """Validate and normalize ``get_artifact`` across handoff and SP3 skill branches."""
    _ = require_idempotency_key
    is_skill_branch = (
        "skill_ref" in business
        or "delivery_id" in business
        or business.get("kind") == "skill"
    )
    if is_skill_branch:
        check_wire_keys(
            business,
            required=frozenset(
                {"schema_version", "workspace_id", "task_id", "skill_ref", "level", "idempotency_key"}
            ),
            optional=frozenset({"kind", "delivery_id"}),
        )
        if "kind" in business and business["kind"] != "skill":
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        require_opaque_id(business["workspace_id"], label="workspace_id")
        require_opaque_id(business["task_id"], label="task_id")
        validate_skill_ref(business["skill_ref"])
        if "delivery_id" in business:
            require_opaque_id(business["delivery_id"], label="delivery_id")
    else:
        check_wire_keys(
            business,
            required=frozenset(
                {"schema_version", "workspace_id", "task_id", "artifact_id", "revision", "level", "idempotency_key"}
            ),
            optional=frozenset({"revision_epoch", "kind"}),
        )
        if "kind" in business:
            kind = business["kind"]
            if not isinstance(kind, str) or kind not in _NON_SKILL_ARTIFACT_KINDS:
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        require_opaque_id(business["workspace_id"], label="workspace_id")
        require_opaque_id(business["task_id"], label="task_id")
        require_opaque_id(business["artifact_id"], label="artifact_id")
        if "revision_epoch" in business:
            require_non_negative_int(business["revision_epoch"])
        require_positive_int(business["revision"])

    level = business["level"]
    if not isinstance(level, str) or level not in {"L0", "L1", "L2"}:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")


def validate_applied_object_ref(raw: JsonValue) -> ObjectRef:
    """Validate ``record_outcome.applied_refs`` item, requiring ``revision_epoch`` when ``kind == 'skill'``."""
    if not isinstance(raw, dict):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    ref = ObjectRef.from_dict(raw)
    if ref.kind == "skill" and ref.revision_epoch is None:
        raise BrainError(ErrorCode.INVALID_INPUT, "missing required field")
    return ref
