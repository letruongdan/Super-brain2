"""OperatorService paths ``/v2/operator/skill/*``."""

from __future__ import annotations

from collections.abc import Mapping

from superbrain.application import approvals as _m
from superbrain.application._approvals_types import PendingApprovalCall, PreparedOperatorCall, _invalid
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import Principal

SKILL_LIST_PATH = "/v2/operator/skill/list"
SKILL_PREVIEW_PATH = "/v2/operator/skill/preview"
SKILL_IMPORT_PATH = "/v2/operator/skill/import"
SKILL_REMOVE_PATH = "/v2/operator/skill/remove"
CATALOG_PATHS = frozenset({SKILL_LIST_PATH, SKILL_PREVIEW_PATH, SKILL_IMPORT_PATH, SKILL_REMOVE_PATH})


def _prepare_catalog(
    self: _m.OperatorService, path: str, principal: Principal, token: str | None, body: Mapping[str, JsonValue]
) -> PreparedOperatorCall:
    catalog, owner_id = self._skill_catalog, principal.owner_id
    if catalog is None:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
    if path == SKILL_LIST_PATH:
        if body:
            raise _invalid()
        return PreparedOperatorCall(immediate=catalog.list_imported(owner_id))
    field = "skill_id" if path == SKILL_REMOVE_PATH else "skills"
    if set(body) - {"approval"} != {field}:
        raise _invalid()
    subject = body[field]
    if path == SKILL_PREVIEW_PATH:
        if "approval" in body:
            raise _invalid()
        return PreparedOperatorCall(immediate=catalog.preview(owner_id, subject))
    if "approval" not in body:
        if path == SKILL_IMPORT_PATH:
            return PreparedOperatorCall(immediate=catalog.challenge_import(owner_id, subject))
        return PreparedOperatorCall(immediate=catalog.challenge_remove(owner_id, _skill_id(subject)))
    message, channel, signer, raw_approval = self._parse_approval(principal, body["approval"])
    if signer is None:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
    return PreparedOperatorCall(
        pending=PendingApprovalCall(
            path=path, principal=principal, token=token, enrollment=None, revoke_signer_id=None,
            message=message, channel=channel, signer=signer, raw_approval=raw_approval, catalog_subject=subject,
        )
    )


def _commit_catalog(
    self: _m.OperatorService, pending: PendingApprovalCall, *, signer_id: str | None, new_sign_count: int | None
) -> dict[str, JsonValue]:
    catalog, owner_id, subject = self._skill_catalog, pending.principal.owner_id, pending.catalog_subject
    if catalog is None:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
    if pending.path == SKILL_REMOVE_PATH:
        return catalog.commit_remove(
            owner_id, _skill_id(subject), pending.message,
            signer_id=signer_id, channel=pending.channel, new_sign_count=new_sign_count,
        )
    return catalog.commit_import(
        owner_id, subject, pending.message,
        signer_id=signer_id, channel=pending.channel, new_sign_count=new_sign_count,
    )


def _skill_id(value: JsonValue) -> str:
    if not isinstance(value, str) or not value:
        raise _invalid()
    return value
