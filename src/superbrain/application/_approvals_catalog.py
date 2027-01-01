"""OperatorService paths ``/v2/operator/skill/*`` and ``/v2/operator/recover*``."""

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
SKILL_SHARE_PREVIEW_PATH = "/v2/operator/skill/share/preview"
PUBLISH_PREVIEW_PATH = "/v2/operator/skill/publish/preview"
PUBLISH_PATH = "/v2/operator/skill/publish"
PUBLISH_PATHS = frozenset({PUBLISH_PREVIEW_PATH, PUBLISH_PATH})
RECOVER_PATH = "/v2/operator/recover"
RECOVER_LIST_PATH = "/v2/operator/recover/list"
RECOVER_STATUS_PATH = "/v2/operator/recover/status"
RECOVER_PATHS = frozenset({RECOVER_PATH, RECOVER_LIST_PATH, RECOVER_STATUS_PATH})
CATALOG_PATHS = (
    frozenset({SKILL_LIST_PATH, SKILL_PREVIEW_PATH, SKILL_IMPORT_PATH, SKILL_REMOVE_PATH, SKILL_SHARE_PREVIEW_PATH})
    | PUBLISH_PATHS | RECOVER_PATHS
)


def _prepare_catalog(
    self: _m.OperatorService, path: str, principal: Principal, token: str | None, body: Mapping[str, JsonValue]
) -> PreparedOperatorCall:
    if path in RECOVER_PATHS:
        return _prepare_recover(self, path, principal, token, body)
    catalog, owner_id = self._skill_catalog, principal.owner_id
    if catalog is None:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
    if path in PUBLISH_PATHS:
        if catalog.bundle is None:
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
        if path == PUBLISH_PREVIEW_PATH:
            return PreparedOperatorCall(immediate=catalog.bundle.preview(owner_id, body))
        wanted = {name: value for name, value in body.items() if name != "approval"}
        if "approval" not in body:
            return PreparedOperatorCall(immediate=catalog.bundle.challenge(owner_id, wanted))
        return _awaiting_signature(self, path, principal, token, body["approval"], wanted)
    if path == SKILL_LIST_PATH:
        if body:
            raise _invalid()
        return PreparedOperatorCall(immediate=catalog.list_skills(owner_id))
    if path == SKILL_SHARE_PREVIEW_PATH:
        if set(body) != {"skill_id"}:
            raise _invalid()
        return PreparedOperatorCall(immediate=catalog.sharing.preview(owner_id, _skill_id(body["skill_id"])))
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
    return _awaiting_signature(self, path, principal, token, body["approval"], subject)


def _prepare_recover(
    self: _m.OperatorService, path: str, principal: Principal, token: str | None, body: Mapping[str, JsonValue]
) -> PreparedOperatorCall:
    recovery, owner_id = self._recovery, principal.owner_id
    if recovery is None:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
    if path == RECOVER_STATUS_PATH:
        if body:
            raise _invalid()
        return PreparedOperatorCall(immediate=recovery.status(owner_id))
    if path == RECOVER_LIST_PATH:
        return PreparedOperatorCall(immediate=recovery.show(owner_id, body))
    subject = {name: value for name, value in body.items() if name != "approval"}
    if "approval" not in body:
        return PreparedOperatorCall(immediate=recovery.challenge(owner_id, subject))
    return _awaiting_signature(self, path, principal, token, body["approval"], subject)


def _awaiting_signature(
    self: _m.OperatorService, path: str, principal: Principal, token: str | None, approval: JsonValue,
    subject: JsonValue,
) -> PreparedOperatorCall:
    message, channel, signer, raw_approval = self._parse_approval(principal, approval)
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
    if pending.path == RECOVER_PATH and self._recovery is not None and isinstance(subject, dict):
        return self._recovery.commit(
            owner_id, subject, pending.message,
            signer_id=signer_id, channel=pending.channel, new_sign_count=new_sign_count,
        )
    if catalog is None or pending.path in RECOVER_PATHS:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
    if pending.path == PUBLISH_PATH and catalog.bundle is not None and isinstance(subject, dict):
        return catalog.bundle.commit(
            owner_id, subject, pending.message,
            signer_id=signer_id, channel=pending.channel, new_sign_count=new_sign_count,
        )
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
