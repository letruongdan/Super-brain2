"""``brain restore --offline --ssh-key``: show what the restore changes, sign it with ``ssh-keygen``, and restore."""

from __future__ import annotations

import base64
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Literal, cast

from superbrain.application.maintenance import restore_offline, restore_offline_preview_payload
from superbrain.composition._ssh_approval import _sign, _signer_for
from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalMessage,
    RecoveryScope,
    RiskLevel,
)
from superbrain.core._kernel_base import ResourceDigest
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import DaemonConfig
from superbrain.ports.maintenance import MaintenanceStoragePort, RestoreOutcome
from superbrain.ports.os import OsAdapters
from superbrain.storage._restore_preview import restore_signers
from superbrain.storage.layout import DataRoot

__all__ = ["restore_with_ssh_key"]


def restore_with_ssh_key(
    config: DaemonConfig,
    os_: OsAdapters,
    *,
    target: Literal["store", "policy"],
    backup: Path,
    key: Path,
    backend: MaintenanceStoragePort,
    show: Callable[[Mapping[str, JsonValue]], None],
) -> RestoreOutcome:
    """The preview is shown before ``ssh-keygen`` asks for the passphrase, which is where the owner can still stop.

    It comes before anything else, because it verifies ``backup``.
    """
    from superbrain.composition.operator_entry import make_lazy_ssh_verifier

    shown = restore_offline_preview_payload(
        config.data_root, os_, target=target, backup=backup, store_id=config.expected_store_id, backend=backend
    )
    signer = _signer_for(key, restore_signers(DataRoot.at(config.data_root), backup))
    challenge = cast(Mapping[str, JsonValue], shown["challenge"])
    message = ApprovalMessage(
        store_id=config.expected_store_id,
        owner_id=signer.owner_id,
        trust_generation=cast(int, challenge["trust_generation"]),
        action=ApprovalAction.RESTORE,
        subject_id=str(challenge["subject_id"]),
        subject_revision=1,
        resource_digests=(ResourceDigest("backup", str(shown["backup_db_digest"])),),
        target_files=(),
        risk_level=RiskLevel.HIGH,
        risk_policy_version=RISK_POLICY_VERSION,
        recovery_scope=RecoveryScope.NONE,
        nonce=str(challenge["nonce"]),
        expires_at=datetime.fromisoformat(str(challenge["expires_at"]).replace("Z", "+00:00")),
    )
    details = {name: value for name, value in shown.items() if name != "challenge"}
    show({"restore": details, "signing": message.to_dict()})
    return restore_offline(
        config.data_root,
        config.expected_store_id,
        os_,
        target=target,
        backup=backup,
        approval_payload={
            "message": message.to_dict(),
            "channel": signer.channel.value,
            "signer_id": signer.signer_id,
            "signature": base64.b64encode(_sign(message, key)).decode("ascii"),
        },
        ssh_verifier=make_lazy_ssh_verifier(os_),
        backend=backend,
    )
