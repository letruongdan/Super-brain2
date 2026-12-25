"""One-command owner approval with an SSH key: ask for the challenge, sign it with ``ssh-keygen``, hand it in.

The private key is read by ``ssh-keygen`` alone, which also asks for its passphrase. The proposal and the whole message
to be signed (folders, digests, scope) are printed first, so a key with a passphrase leaves the owner a moment to look
and stop.
"""

from __future__ import annotations

import base64
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path

from superbrain.adapters.os import find_ssh_keygen, os_adapters
from superbrain.composition._operator_client import OperatorEndpointClient
from superbrain.composition.review_web_entry import DaemonReviewBackend
from superbrain.core._kernel_approval import (
    APPROVAL_NAMESPACE,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RecoveryScope,
    SignerEnrollment,
    SignerRecord,
)
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.os import OsAdapters

__all__ = ["approve_with_ssh_key"]

_MAX_PUBLIC_KEY_BYTES = 16 * 1024
_SIGN_TIMEOUT_S = 120
"""How long the owner has to read, and to type the passphrase or touch the key."""
_RECOVERY_SCOPES = {
    ApprovalAction.APPLY: RecoveryScope.CONTINUE_OR_ROLLBACK,
    ApprovalAction.ROLLBACK: RecoveryScope.ROLLBACK,
}


def _signer_for(key: Path, signers: tuple[SignerRecord, ...]) -> SignerRecord:
    """The enrolled signer whose public key is ``<key>.pub``."""
    with Path(f"{key}.pub").open("rb") as handle:
        raw = handle.read(_MAX_PUBLIC_KEY_BYTES)
    try:
        public_key = raw.decode("utf-8").strip()
    except UnicodeDecodeError as err:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid UTF-8 encoding") from err
    channel = ApprovalChannel.SSH_SK if public_key.startswith("sk-") else ApprovalChannel.SSH_KEY
    for signer in signers:
        if signer.key_digest == SignerEnrollment(signer.owner_id, channel, public_key).key_digest:
            return signer
    raise BrainError(ErrorCode.UNAUTHENTICATED, "unauthenticated")


def _sign(message: ApprovalMessage, key: Path) -> bytes:
    keygen = find_ssh_keygen()
    if keygen is None:
        raise BrainError(ErrorCode.NOT_FOUND, "not found")
    try:
        done = subprocess.run(
            [str(keygen), "-Y", "sign", "-f", str(key), "-n", APPROVAL_NAMESPACE],
            input=message.canonical_bytes(), stdout=subprocess.PIPE, timeout=_SIGN_TIMEOUT_S, check=False,
        )
    except subprocess.TimeoutExpired as err:  # on Windows ssh-keygen waits for ever when it has no console to ask on
        raise BrainError(ErrorCode.UNAUTHENTICATED, "unauthenticated") from err
    if done.returncode != 0 or not done.stdout:
        raise BrainError(ErrorCode.UNAUTHENTICATED, "unauthenticated")
    return done.stdout.replace(b"\r\n", b"\n")


def approve_with_ssh_key(
    profile_path: Path,
    proposal_id: str,
    action: ApprovalAction,
    key: Path,
    *,
    show: Callable[[Mapping[str, JsonValue]], None],
    os_: OsAdapters | None = None,
    backend: DaemonReviewBackend | None = None,
) -> Mapping[str, JsonValue]:
    if backend is None:
        adapters = os_ if os_ is not None else os_adapters()
        backend = DaemonReviewBackend(OperatorEndpointClient(profile_path, os_=adapters))
    signer = _signer_for(key, backend.list_signers())
    message, proposal = backend.request_challenge(
        proposal_id=proposal_id, action=action, recovery_scope=_RECOVERY_SCOPES.get(action, RecoveryScope.NONE)
    )
    show({"proposal": dict(proposal), "signing": message.to_dict()})
    return backend.submit_approval(
        proposal_id=proposal_id,
        action=action,
        raw_approval={
            "message": message.to_dict(),
            "channel": signer.channel.value,
            "signer_id": signer.signer_id,
            "signature": base64.b64encode(_sign(message, key)).decode("ascii"),
        },
    )
