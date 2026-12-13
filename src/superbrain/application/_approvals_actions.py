"""OperatorService restore, enroll and proposal approve/reject preparation and commit."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from superbrain.application import approvals as _m
from superbrain.application._approvals_types import (
    PendingApprovalCall,
    PreparedOperatorCall,
    _invalid,
    _journal_json,
    _proposal_json,
    prepare_proposal_challenge,
    prepare_skill_promotion_challenge,
    prepare_skill_proposal_challenge,
    skill_proposal_json,
)
from superbrain.application._skills_activate import parse_skill_proposal_ref
from superbrain.core._kernel_approval import (
    SIGNER_CHANNELS,
    ApprovalAction,
    ApprovalChannel,
    RiskLevel,
    SignerEnrollment,
)
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import Principal, SkillStatus


def _prepare_restore(
    self: _m.OperatorService, principal: Principal, token: str | None, body: Mapping[str, JsonValue]
) -> PreparedOperatorCall:
    if not set(body) <= {"target", "backup", "approval"}:
        raise _invalid()
    raw_target = body.get("target")
    raw_backup = body.get("backup")
    if (
        raw_target not in ("store", "policy")
        or not isinstance(raw_backup, str)
        or not raw_backup
        or "\x00" in raw_backup
    ):
        raise _invalid()
    backup_path = Path(raw_backup)
    if ".." in backup_path.parts:
        raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe path")
    if not backup_path.is_absolute():
        raise _invalid()
    if self._restore_handler is None:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
    target_kind: Literal["store", "policy"] = "store" if raw_target == "store" else "policy"
    if "approval" not in body:
        return PreparedOperatorCall(immediate=self._restore_handler.preview(target_kind, backup_path))
    message, channel_used, signer, raw_approval = self._parse_approval(principal, body["approval"])
    if channel_used is ApprovalChannel.TERMINAL:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
    if message.action is not ApprovalAction.RESTORE or message.risk_level is not RiskLevel.HIGH:
        raise _invalid()
    self._restore_handler.validate_execute(target_kind, backup_path, message)
    return PreparedOperatorCall(
        pending=PendingApprovalCall(
            path="/v2/operator/restore",
            principal=principal,
            token=token,
            enrollment=None,
            revoke_signer_id=None,
            message=message,
            channel=channel_used,
            signer=signer,
            raw_approval=raw_approval,
            restore_target=target_kind,
            restore_backup=backup_path,
        )
    )


def _prepare_enroll(
    self: _m.OperatorService, principal: Principal, token: str | None, body: Mapping[str, JsonValue]
) -> PreparedOperatorCall:
    if not set(body) <= {"enrollment", "approval"} or "enrollment" not in body:
        raise _invalid()
    raw = body["enrollment"]
    if (
        not isinstance(raw, Mapping)
        or not set(raw) <= _m._ENROLLMENT_FIELDS
        or not {"channel", "public_key"} <= set(raw)
    ):
        raise _invalid()
    channel, key, credential = raw["channel"], raw["public_key"], raw.get("credential_id")
    if (
        not isinstance(channel, str)
        or not isinstance(key, str)
        or not (credential is None or isinstance(credential, str))
    ):
        raise _invalid()
    try:
        parsed = ApprovalChannel(channel)
    except ValueError as err:
        raise _invalid() from err
    enrollment = SignerEnrollment(
        owner_id=principal.owner_id, channel=parsed, public_key=key, credential_id=credential
    )
    self._refresh_live_layer2()
    if "approval" not in body:
        return PreparedOperatorCall(immediate=self._challenge(ApprovalAction.SIGNER_ENROLL, enrollment.subject_id))
    message, channel_used, signer, raw_approval = self._parse_approval(principal, body["approval"])
    return PreparedOperatorCall(
        pending=PendingApprovalCall(
            path="/v2/operator/signer/enroll",
            principal=principal,
            token=token,
            enrollment=enrollment,
            revoke_signer_id=None,
            message=message,
            channel=channel_used,
            signer=signer,
            raw_approval=raw_approval,
        )
    )


def _prepare_proposal_action(
    self: _m.OperatorService, path: str, principal: Principal, token: str | None, body: Mapping[str, JsonValue]
) -> PreparedOperatorCall:
    pid = body.get("proposal_id")
    if not isinstance(pid, str) or not pid:
        raise _invalid()
    is_promo = pid.startswith("skill_promote.")
    allowed_keys = (
        {"proposal_id", "approval", "promotion"}
        if is_promo and "approval" in body
        else {"proposal_id", "promotion"}
        if is_promo
        else {"proposal_id", "approval"}
        if "approval" in body
        else {"proposal_id", "recovery_scope"}
    )
    if not set(body) <= allowed_keys:
        raise _invalid()
    action = _m._PROPOSAL_PATH_ACTIONS[path]
    if is_promo:
        if path not in {"/v2/operator/proposal/approve", "/v2/operator/proposal/reject"}:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "skill promotion only supports approve or reject")
        if self._skill_promotion is None:
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
        raw_promo = body.get("promotion")
        if raw_promo is not None and not isinstance(raw_promo, Mapping):
            raise _invalid()
        view = self._skill_promotion.find_promotion_proposal_view(
            pid, owner_id=principal.owner_id, payload=raw_promo
        )
        if view is None:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        self._refresh_live_layer2()
        if "approval" not in body:
            if view.get("status") not in {"pending_review", "open", "pending"}:
                raise BrainError(ErrorCode.REVISION_CONFLICT, "promotion proposal is not pending")
            return prepare_skill_promotion_challenge(self._policy, view, action=action)
        message, channel_used, signer, raw_approval = self._parse_approval(principal, body["approval"])
        if channel_used not in SIGNER_CHANNELS or signer is None:
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
        expected_promo_action = (
            ApprovalAction.REJECT if action is ApprovalAction.REJECT else ApprovalAction.SKILL_PROMOTE
        )
        if message.action is not expected_promo_action or message.subject_id != str(view["subject_id"]):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict")
        return PreparedOperatorCall(
            pending=PendingApprovalCall(
                path=path, principal=principal, token=token, enrollment=None, revoke_signer_id=None,
                message=message, channel=channel_used, signer=signer, raw_approval=raw_approval,
                proposal_id=pid, promotion_ref=pid, promotion_payload=raw_promo,
            )
        )
    if pid.startswith("skill_activate."):
        if path not in {"/v2/operator/proposal/approve", "/v2/operator/proposal/reject"}:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "skill proposals only support approve or reject")
        if self._skill_activation is None:
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
        if "approval" not in body:
            rev = self._skill_activation.find_proposal_revision(pid, owner_id=principal.owner_id)
            if rev is None:
                raise BrainError(ErrorCode.NOT_FOUND, "not found")
            canonical_pid = f"skill_activate.{rev.ref.skill_id}.{rev.ref.revision_epoch}.{rev.ref.revision}"
            self._refresh_live_layer2()
            if rev.status is not SkillStatus.PENDING_APPROVAL:
                raise BrainError(ErrorCode.REVISION_CONFLICT, "skill proposal is not pending_approval")
            return prepare_skill_proposal_challenge(self._policy, rev, proposal_id=canonical_pid, action=action)
        lookup_pid = pid
        if len(short_parts := pid.split(".")) == 2:
            raw_app = body["approval"]
            raw_msg = raw_app.get("message") if isinstance(raw_app, Mapping) else None
            raw_subj = raw_msg.get("subject_id") if isinstance(raw_msg, Mapping) else None
            if isinstance(raw_subj, str):
                parsed_subj = parse_skill_proposal_ref(raw_subj)
                if parsed_subj is not None and parsed_subj[0] == short_parts[1]:
                    lookup_pid = raw_subj
        rev = self._skill_activation.find_proposal_revision(lookup_pid, owner_id=principal.owner_id)
        if rev is None:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        canonical_pid = f"skill_activate.{rev.ref.skill_id}.{rev.ref.revision_epoch}.{rev.ref.revision}"
        message, channel_used, signer, raw_approval = self._parse_approval(principal, body["approval"])
        if channel_used not in SIGNER_CHANNELS:
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
        self._refresh_live_layer2()
        expected_msg_action = (
            ApprovalAction.SKILL_ACTIVATE if action is ApprovalAction.APPROVE else ApprovalAction.REJECT
        )
        if message.action is not expected_msg_action or message.subject_id != canonical_pid:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict")
        return PreparedOperatorCall(
            pending=PendingApprovalCall(
                path=path, principal=principal, token=token, enrollment=None, revoke_signer_id=None,
                message=message, channel=channel_used, signer=signer, raw_approval=raw_approval,
                proposal_id=canonical_pid, skill_ref=rev.ref,
            )
        )
    if self._review_apply is None:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
    prop = self._review_apply.get_proposal(pid)
    if prop.owner_id != principal.owner_id:
        raise BrainError(ErrorCode.NOT_FOUND, "not found")
    self._review_apply.assert_proposal_targets_safe(prop)
    self._refresh_live_layer2()
    if "approval" not in body:
        return prepare_proposal_challenge(self._policy, self._review_apply, prop, action=action, body=body)
    message, channel_used, signer, raw_approval = self._parse_approval(principal, body["approval"])
    if message.action is not action:
        raise _invalid()
    if message.subject_id != pid or message.subject_revision != prop.subject_revision:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict")
    return PreparedOperatorCall(
        pending=PendingApprovalCall(
            path=path,
            principal=principal,
            token=token,
            enrollment=None,
            revoke_signer_id=None,
            message=message,
            channel=channel_used,
            signer=signer,
            raw_approval=raw_approval,
            proposal_id=pid,
        )
    )


def _commit_proposal_action(
    self: _m.OperatorService, pending: PendingApprovalCall, *, signer_id: str | None, new_sign_count: int | None
) -> dict[str, JsonValue]:
    if pending.promotion_ref is not None:
        if self._skill_promotion is None or signer_id is None:
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
        proof_key = (pending.message.canonical_bytes(), signer_id, pending.channel.value)
        if proof_key not in self._verified_promotions:
            raise BrainError(ErrorCode.UNAUTHENTICATED, "unverified promotion approval")
        self._verified_promotions.discard(proof_key)
        from superbrain.application._skill_promotion_eval import _mint_verified_operator_proof

        op_proof = _mint_verified_operator_proof(
            approval=pending.message, signer_id=signer_id, channel=pending.channel
        )
        return self._skill_promotion.commit_operator_promotion(
            proposal_ref=pending.promotion_ref,
            owner_id=pending.principal.owner_id,
            actor=pending.principal,
            approval=pending.message,
            signer_id=signer_id,
            channel=pending.channel,
            payload=dict(pending.promotion_payload or {}),
            new_sign_count=new_sign_count,
            verified_proof=op_proof,
            reject=(pending.path == "/v2/operator/proposal/reject"),
        )
    if pending.skill_ref is not None:
        if self._skill_activation is None:
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
        if pending.path == "/v2/operator/proposal/approve":
            updated = self._skill_activation.activate_skill(
                ref=pending.skill_ref, approval=pending.message, signer_id=signer_id,
                channel=pending.channel, new_sign_count=new_sign_count,
            )
            return {"proposal": skill_proposal_json(updated)}
        if pending.path == "/v2/operator/proposal/reject":
            updated = self._skill_activation.reject_skill(
                ref=pending.skill_ref, approval=pending.message, signer_id=signer_id,
                channel=pending.channel, new_sign_count=new_sign_count,
            )
            return {"proposal": skill_proposal_json(updated)}
        raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict")
    if self._review_apply is None or pending.proposal_id is None:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
    pid = pending.proposal_id
    if pending.path == "/v2/operator/proposal/approve":
        prop = self._review_apply.approve_proposal(
            pid,
            approval=pending.message,
            signer_id=signer_id,
            channel=pending.channel,
            new_sign_count=new_sign_count,
        )
        return {"proposal": _proposal_json(prop)}
    if pending.path == "/v2/operator/proposal/reject":
        prop = self._review_apply.reject_proposal(
            pid,
            approval=pending.message,
            signer_id=signer_id,
            channel=pending.channel,
            new_sign_count=new_sign_count,
        )
        return {"proposal": _proposal_json(prop)}
    if pending.path == "/v2/operator/proposal/apply":
        journal = self._review_apply.apply_proposal(
            pid,
            approval=pending.message,
            signer_id=signer_id,
            channel=pending.channel,
            new_sign_count=new_sign_count,
        )
        return {"journal": _journal_json(journal)}
    plan = self._review_apply.plan_rollback_targets(pid)
    journal = self._review_apply.rollback_applied_proposal(
        pid,
        approval=pending.message,
        signer_id=signer_id,
        channel=pending.channel,
        plan=plan,
        new_sign_count=new_sign_count,
    )
    return {"journal": _journal_json(journal)}
