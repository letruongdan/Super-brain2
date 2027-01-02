"""Composition of the ``/v2/operator/*`` surface: verifiers, ``OperatorService`` and the owner-thread executor."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FuturesTimeoutError
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

from superbrain.adapters.auth.ssh_sig import SshSigVerifier
from superbrain.adapters.harness_config.bootstrap_templates import AdapterBootstrapPlanner
from superbrain.adapters.os import find_ssh_keygen, os_adapters
from superbrain.application.approvals import (
    BootstrapProposalHandler,
    DoctorOperatorHandler,
    OperatorHandle,
    OperatorService,
    PreparedOperatorCall,
    RestoreHandler,
    SkillActivationOperatorPort,
    SkillPromotionOperatorPort,
)
from superbrain.application.lesson_decisions import LessonDecisions
from superbrain.application.owner_loop import OwnerLoop
from superbrain.application.recovery import Recovery
from superbrain.application.review_apply import ReviewApplyService
from superbrain.application.skill_catalog import SkillCatalog
from superbrain.application.usage_report import UsageReport
from superbrain.cli_api.operator import DAEMON_STOP_PATH, OperatorExecutor, OperatorRequest
from superbrain.composition._bootstrap_wiring import make_default_bootstrap_handler
from superbrain.core._kernel_approval import ApprovalMessage, strict_b64url_decode
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import CallResult
from superbrain.core.wire import make_error_envelope, make_success_envelope
from superbrain.ports.approval import ApprovalPolicyPort, SshApprovalVerifierPort, WebAuthnApprovalVerifierPort
from superbrain.ports.os import OsAdapters
from superbrain.storage.layout import ensure_private_directory_tree

if TYPE_CHECKING:
    from superbrain.adapters.auth.webauthn_verifier import WebAuthnResult

if TYPE_CHECKING:
    from superbrain.adapters.auth.webauthn_verifier import WebAuthnResult

__all__ = ["build_operator_service", "make_default_bootstrap_handler", "make_operator_executor"]

_T = TypeVar("_T")
_SLICE_S = 0.005
# A doctor fix stops this long before the request deadline so its "interrupted" answer still reaches the client.
DOCTOR_FIX_CUTOFF_RESERVE_NS = 500_000_000


def _verified_ssh_scratch_dir(adapters: OsAdapters) -> Path:
    base = adapters.traits.resolved_default_scratch_base()
    if base is None:
        raw_tmp = adapters.traits.resolved_temp_dir()
        if raw_tmp is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        resolved_tmp = raw_tmp.resolve() if adapters.traits.resolve_temp_links else Path(os.path.abspath(raw_tmp))
        base = resolved_tmp / "superbrain-scratch"
    else:
        adapters.paths.reject_unsafe_path(str(base))
        base = Path(os.path.abspath(base))
    scratch = base / "ssh-verify"
    ensure_private_directory_tree(
        scratch,
        adapters,
        label="ssh scratch directory",
        ancestor_label="scratch ancestor is not trusted",
    )
    return scratch


def make_lazy_ssh_verifier(os_: OsAdapters | None = None) -> Callable[[], SshApprovalVerifierPort | None]:
    """Return a lazy ``ssh-keygen`` approval verifier factory with verified scratch dir."""

    def _lazy_ssh_verifier() -> SshApprovalVerifierPort | None:
        keygen = find_ssh_keygen()
        if keygen is None:
            return None
        adapters = os_ if os_ is not None else os_adapters()
        scratch = _verified_ssh_scratch_dir(adapters)
        return SshSigVerifier(ssh_keygen=keygen, scratch_dir=scratch, os_=adapters)

    return _lazy_ssh_verifier


_LOCALHOST_ORIGIN_RE = re.compile(r"\Ahttp://localhost:([1-9][0-9]{0,4})\Z")


class _LocalhostWebAuthnVerifier(WebAuthnApprovalVerifierPort):
    """WebAuthn verifier enforcing RP ID ``localhost`` and a valid ``http://localhost:<port>`` origin."""

    def verify(
        self,
        message: ApprovalMessage,
        *,
        response_json: str,
        credential_id: bytes,
        credential_public_key: bytes,
        stored_sign_count: int,
    ) -> WebAuthnResult:
        if not isinstance(response_json, str) or len(response_json) > 64 * 1024:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        try:
            payload = json.loads(response_json)
            if not isinstance(payload, dict):
                raise BrainError(ErrorCode.UNAUTHENTICATED, "unauthenticated")
            resp = payload.get("response")
            if not isinstance(resp, dict):
                raise BrainError(ErrorCode.UNAUTHENTICATED, "unauthenticated")
            raw_cdj = resp.get("clientDataJSON")
            if not isinstance(raw_cdj, str):
                raise BrainError(ErrorCode.UNAUTHENTICATED, "unauthenticated")
            cdj = json.loads(strict_b64url_decode(raw_cdj).decode("utf-8"))
            if not isinstance(cdj, dict):
                raise BrainError(ErrorCode.UNAUTHENTICATED, "unauthenticated")
            origin = cdj.get("origin")
        except BrainError:
            raise
        except Exception as err:
            raise BrainError(ErrorCode.UNAUTHENTICATED, "unauthenticated") from err
        if not isinstance(origin, str):
            raise BrainError(ErrorCode.UNAUTHENTICATED, "unauthenticated")
        match = _LOCALHOST_ORIGIN_RE.match(origin)
        if match is None or not 1 <= int(match.group(1)) <= 65535:
            raise BrainError(ErrorCode.UNAUTHENTICATED, "unauthenticated")
        # Imported on first use: ``webauthn`` adds ~0.15 s to every process that never verifies a WebAuthn approval.
        from superbrain.adapters.auth.webauthn_verifier import WebAuthnApprovalVerifier

        return WebAuthnApprovalVerifier(rp_id="localhost", origin=origin).verify(
            message,
            response_json=response_json,
            credential_id=credential_id,
            credential_public_key=credential_public_key,
            stored_sign_count=stored_sign_count,
        )


def build_operator_service(
    policy: ApprovalPolicyPort,
    *,
    os_: OsAdapters | None = None,
    webauthn_verifier: WebAuthnApprovalVerifierPort | None = None,
    review_apply: ReviewApplyService | None = None,
    restore_handler: RestoreHandler | None = None,
    bootstrap_handler: BootstrapProposalHandler | None = None,
    doctor_handler: DoctorOperatorHandler | None = None,
    expected_endpoint_path: Path | None = None,
    expected_leaf_cert_sha256: str | None = None,
    server_cert_path: Path | None = None,
    live_layer2_check: Callable[[], None] | None = None,
    skill_activation: SkillActivationOperatorPort | None = None,
    skill_promotion: SkillPromotionOperatorPort | None = None,
    lessons: LessonDecisions | None = None,
    skill_catalog: SkillCatalog | None = None,
    recovery: Recovery | None = None,
    usage_report: UsageReport | None = None,
) -> OperatorService:
    """The operator service over ``policy`` with real SSH, localhost WebAuthn, and bootstrap wiring."""
    return OperatorService(
        policy,
        ssh_verifier=make_lazy_ssh_verifier(os_),
        webauthn_verifier=webauthn_verifier if webauthn_verifier is not None else _LocalhostWebAuthnVerifier(),
        review_apply=review_apply,
        restore_handler=restore_handler,
        live_layer2_check=live_layer2_check,
        doctor_handler=doctor_handler,
        skill_activation=skill_activation,
        skill_promotion=skill_promotion,
        lessons=lessons,
        skill_catalog=skill_catalog,
        recovery=recovery,
        usage_report=usage_report,
        bootstrap_planner=AdapterBootstrapPlanner(),
        bootstrap_handler=(
            bootstrap_handler
            if bootstrap_handler is not None
            else make_default_bootstrap_handler(
                policy,
                os_,
                expected_endpoint_path=expected_endpoint_path,
                expected_leaf_cert_sha256=expected_leaf_cert_sha256,
                server_cert_path=server_cert_path,
            )
        ),
    )


def _check_live_budget(owner: OwnerLoop, monotonic_ns: Callable[[], int], deadline_ns: int) -> None:
    if owner.is_stopping or owner.ready is None:
        raise BrainError(ErrorCode.DAEMON_UNAVAILABLE, "daemon unavailable")
    if int(monotonic_ns()) >= deadline_ns:
        raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "deadline exceeded")


def _await_owner_future(
    fut: Future[_T], owner: OwnerLoop, monotonic_ns: Callable[[], int], deadline_ns: int
) -> _T:
    while True:
        _check_live_budget(owner, monotonic_ns, deadline_ns)
        rem_ns = deadline_ns - int(monotonic_ns())
        wait_s = min(_SLICE_S, max(0.001, rem_ns / 1_000_000_000.0))
        try:
            return fut.result(timeout=wait_s)
        except FuturesTimeoutError:
            continue


def make_operator_executor(
    owner: OwnerLoop, handle: OperatorHandle, monotonic_ns: Callable[[], int],
    request_stop: Callable[[], None] = lambda: None,
) -> OperatorExecutor:
    """Execute admitted operator requests in 3 phases so crypto verification never blocks ``OwnerLoop``."""

    def execute(request: OperatorRequest, deadline_ns: int) -> CallResult:
        try:
            _check_live_budget(owner, monotonic_ns, deadline_ns)

            def _phase1() -> PreparedOperatorCall:
                _check_live_budget(owner, monotonic_ns, deadline_ns)
                service = handle.service()
                if service is None:
                    raise BrainError(ErrorCode.DAEMON_UNAVAILABLE, "daemon unavailable")
                return service.prepare_call(request.path, request.principal, request.body, token=request.token)

            prepared = _await_owner_future(owner.run_owner_action(_phase1), owner, monotonic_ns, deadline_ns)
            if prepared.immediate is not None:
                if request.path == DAEMON_STOP_PATH:  # asks as Ctrl+C does: requests under way still get their answer
                    request_stop()
                return make_success_envelope(prepared.immediate)
            if prepared.pending_fix is not None:
                pending_fix = prepared.pending_fix
                service = handle.service()
                if service is None:
                    raise BrainError(ErrorCode.DAEMON_UNAVAILABLE, "daemon unavailable")
                cutoff_ns = deadline_ns - DOCTOR_FIX_CUTOFF_RESERVE_NS

                def _fix_should_stop() -> bool:
                    return owner.is_stopping or int(monotonic_ns()) >= cutoff_ns

                def _fix_on_owner(fn: Callable[[], _T]) -> _T:
                    # ``fn`` re-checks ``_fix_should_stop`` when the owner starts it, not when it was queued.
                    return _await_owner_future(owner.run_owner_action(fn), owner, monotonic_ns, deadline_ns)

                return make_success_envelope(
                    service.execute_doctor_fix(pending_fix, should_stop=_fix_should_stop, run_on_owner=_fix_on_owner)
                )
            if prepared.pending_doctor is not None:
                pending_doc = prepared.pending_doctor
                _check_live_budget(owner, monotonic_ns, deadline_ns)
                service = handle.service()
                if service is None:
                    raise BrainError(ErrorCode.DAEMON_UNAVAILABLE, "daemon unavailable")
                rem_s = (deadline_ns - int(monotonic_ns())) / 1_000_000_000.0
                wait_s = min(pending_doc.wait_timeout_ms / 1000.0, max(0.0, rem_s - 0.5))
                service.verify_doctor(pending_doc, timeout_s=wait_s)

                _check_live_budget(owner, monotonic_ns, deadline_ns)

                def _phase3_doctor() -> dict[str, JsonValue]:
                    _check_live_budget(owner, monotonic_ns, deadline_ns)
                    svc = handle.service()
                    if svc is None:
                        raise BrainError(ErrorCode.DAEMON_UNAVAILABLE, "daemon unavailable")
                    return svc.commit_doctor(pending_doc)

                committed_doc = _await_owner_future(
                    owner.run_owner_action(_phase3_doctor), owner, monotonic_ns, deadline_ns
                )
                return make_success_envelope(committed_doc)

            pending = prepared.pending
            assert pending is not None
            _check_live_budget(owner, monotonic_ns, deadline_ns)
            service = handle.service()
            if service is None:
                raise BrainError(ErrorCode.DAEMON_UNAVAILABLE, "daemon unavailable")
            rem_s = (deadline_ns - int(monotonic_ns())) / 1_000_000_000.0
            new_sign_count = service.verify_pending(pending, timeout_s=rem_s)

            _check_live_budget(owner, monotonic_ns, deadline_ns)

            def _phase3() -> dict[str, JsonValue]:
                _check_live_budget(owner, monotonic_ns, deadline_ns)
                svc = handle.service()
                if svc is None:
                    raise BrainError(ErrorCode.DAEMON_UNAVAILABLE, "daemon unavailable")
                return svc.commit_call(pending, new_sign_count=new_sign_count)

            committed = _await_owner_future(owner.run_owner_action(_phase3), owner, monotonic_ns, deadline_ns)
            return make_success_envelope(committed)
        except BrainError as err:
            return make_error_envelope(err)

    return execute
