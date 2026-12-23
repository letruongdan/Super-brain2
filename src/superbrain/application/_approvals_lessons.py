"""OperatorService paths ``/v2/operator/lesson/*``."""

from __future__ import annotations

from collections.abc import Mapping

from superbrain.application import approvals as _m
from superbrain.application._approvals_types import PendingApprovalCall, PreparedOperatorCall, _invalid
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import Principal

LESSON_LIST_PATH = "/v2/operator/lesson/list"
LESSON_SHOW_PATH = "/v2/operator/lesson/show"
LESSON_CONFIRM_PATH = "/v2/operator/lesson/confirm"
LESSON_PATHS = frozenset({LESSON_LIST_PATH, LESSON_SHOW_PATH, LESSON_CONFIRM_PATH})


def _text(body: Mapping[str, JsonValue], name: str) -> str:
    value = body.get(name)
    if not isinstance(value, str) or not value:
        raise _invalid()
    return value


def _prepare_lesson(
    self: _m.OperatorService, path: str, principal: Principal, token: str | None, body: Mapping[str, JsonValue]
) -> PreparedOperatorCall:
    lessons, owner_id = self._lessons, principal.owner_id
    if lessons is None:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
    if path == LESSON_LIST_PATH:
        if not set(body) <= {"state", "after"}:
            raise _invalid()
        after = _text(body, "after") if "after" in body else None
        return PreparedOperatorCall(immediate=lessons.list_lessons(owner_id, body.get("state"), after))
    if path == LESSON_SHOW_PATH:
        if set(body) == {"lesson_id"}:
            return PreparedOperatorCall(immediate=lessons.show_lesson(owner_id, _text(body, "lesson_id")))
        if set(body) == {"proposal_id"}:
            return PreparedOperatorCall(immediate={"proposal": lessons.show(owner_id, _text(body, "proposal_id"))})
        raise _invalid()
    proposal_id = _text(body, "proposal_id")
    if set(body) == {"proposal_id"}:
        return PreparedOperatorCall(immediate=lessons.challenge(owner_id, proposal_id))
    if set(body) != {"proposal_id", "approval"}:
        raise _invalid()
    message, channel, signer, raw_approval = self._parse_approval(principal, body["approval"])
    if signer is None:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
    return PreparedOperatorCall(
        pending=PendingApprovalCall(
            path=path, principal=principal, token=token, enrollment=None, revoke_signer_id=None,
            message=message, channel=channel, signer=signer, raw_approval=raw_approval, proposal_id=proposal_id,
        )
    )


def _commit_lesson(
    self: _m.OperatorService, pending: PendingApprovalCall, *, signer_id: str | None, new_sign_count: int | None
) -> dict[str, JsonValue]:
    if self._lessons is None or pending.proposal_id is None:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
    return self._lessons.commit(
        pending.principal.owner_id, pending.proposal_id, pending.message,
        signer_id=signer_id, channel=pending.channel, new_sign_count=new_sign_count,
    )
