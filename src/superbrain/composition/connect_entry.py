"""``brain init --connect``: let a coding tool use this brain from one checkout (spec 11.3).

Offline under the writer lock like the rest of ``brain init``: it registers the checkout, issues the harness its own
credential and writes the owner-only client profiles that ``brain bootstrap`` and the other commands ask for. Host
files are not touched: ``brain bootstrap`` proposes those and the owner signs.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.daemon_config import (
    publish_new_owner_file,
    read_client_ca,
    read_client_credential,
    read_client_profile,
    read_daemon_config,
)
from superbrain.adapters.os.workspaces import (
    build_registration,
    canonical_remote_locator,
    physical_checkout,
    verify_launch_checkout,
)
from superbrain.composition._autostart import (
    ask_autostart,
    read_autostart,
    write_autostart,
)
from superbrain.composition._bootstrap_wiring import PolicyHarnessProfileValidator, check_endpoint_path
from superbrain.composition._maintenance_wiring import ensure_maintenance_backend
from superbrain.composition._operator_client import write_error_code
from superbrain.composition._owner_scratch import scratch_beside_store
from superbrain.composition._tls_identity import (
    ExpectedDaemonIdentity,
    resolve_expected_identity,
    verify_profile_tls_identity,
)
from superbrain.composition._unsafe_place import explain_unsafe_places
from superbrain.composition.init_entry import (
    CLI_CREDENTIAL_NAME,
    DAEMON_CONFIG_NAME,
    TLS_DIR_NAME,
    InitRequest,
    read_init_request,
)
from superbrain.composition.kernel_projections import kernel_store_extensions
from superbrain.core._kernel_approval import CLI_HARNESS_ID
from superbrain.core._kernel_base import require_workspace_alias
from superbrain.core.canonical import canonical_json
from superbrain.core.client_profile import CLIENT_PROFILE_VERSION
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.harnesses import CONNECTABLE_HARNESSES, HarnessId
from superbrain.core.ids import new_id
from superbrain.core.incidents import print_failure_detail
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import BootstrapAuthorization, DaemonConfig, WorkspaceBinding, parse_bearer_token
from superbrain.ports.os import OsAdapters
from superbrain.storage.runtime import Runtime, admit_existing_pair, open_runtime_under_lease

__all__ = ["OPERATOR_PROFILE_NAME", "ConnectReport", "ConnectRequest", "connect_harness", "main"]

ensure_maintenance_backend()

OPERATOR_PROFILE_NAME = "operator.profile.json"
_AUTHORIZATION_TTL = timedelta(minutes=10)


@dataclass(frozen=True)
class ConnectRequest:
    harness: HarnessId
    checkout: Path
    name: str
    """The workspace alias of the checkout: one name for one checkout, shared by every harness."""
    remote: str | None = None
    """The Git remote, so that two checkouts of one repository share their skills and lessons; fixed when the
    checkout is first connected."""
    autostart: bool | None = None
    """The owner's answer to whether a coding tool may start the brain, ``None`` to ask them."""


@dataclass(frozen=True)
class ConnectReport:
    harness_profile_path: Path
    operator_profile_path: Path


def _mismatch() -> BrainError:
    return BrainError(ErrorCode.IDENTITY_MISMATCH, "identity mismatch")


def _require_same_store(rt: Runtime, init: InitRequest) -> None:
    """The init file must describe this store: a wrong owner or machine would create a second identity."""
    owners = {
        (c.principal.owner_id, c.principal.machine_id)
        for c in rt.policy.snapshot().credentials.values()
        if c.principal.harness_id == CLI_HARNESS_ID and not c.revoked
    }
    if rt.policy.store_owner() != init.owner_id or (init.owner_id, init.machine_id) not in owners:
        raise _mismatch()


def _require_same_workspace(rt: Runtime, init: InitRequest, request: ConnectRequest, checkout_path: str) -> None:
    """One name, one checkout, one remote: a later connection repeats what the first one said."""
    remote = None if request.remote is None else canonical_remote_locator(request.remote).locator_digest
    for binding in rt.policy.snapshot().checkouts.values():
        if binding.machine_id != init.machine_id:
            continue
        same_name, same_path = binding.alias == request.name, Path(binding.checkout_path) == Path(checkout_path)
        if same_name != same_path or (same_path and binding.locator_digest != remote):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict")


def _check_operator_profile(
    path: Path, rt: Runtime, init: InitRequest, identity: ExpectedDaemonIdentity, os_: OsAdapters
) -> None:
    """The operator profile must sign in to this store as its owner's CLI, whoever wrote the file."""
    profile = read_client_profile(path, os_)
    if profile.workspace is not None or profile.expected_store_id != rt.store.store_id:
        raise _mismatch()
    check_endpoint_path(profile, os_)
    principal = rt.policy.snapshot().resolve_credential(read_client_credential(profile.credential_file, os_))
    if (principal.owner_id, principal.machine_id, principal.harness_id) != (
        init.owner_id, init.machine_id, CLI_HARNESS_ID
    ):
        raise _mismatch()
    verify_profile_tls_identity(profile, identity, read_client_ca(profile.ca_file, os_))


def _write_profile(
    path: Path,
    init: InitRequest,
    store_id: str,
    identity: ExpectedDaemonIdentity,
    credential: Path,
    os_: OsAdapters,
    workspace: WorkspaceBinding | None = None,
) -> None:
    payload: dict[str, JsonValue] = {
        "version": CLIENT_PROFILE_VERSION,
        "endpoint_path": str(identity.endpoint_path),
        "expected_store_id": store_id,
        "ca_file": str(init.config_dir / TLS_DIR_NAME / "ca.pem"),
        "leaf_cert_sha256": identity.leaf_cert_sha256,
        "credential_file": str(credential),
    }
    if workspace is not None:
        payload["workspace"] = {
            "alias": workspace.alias,
            "checkout_path": str(workspace.checkout_path),
            "expected_workspace_id": workspace.repo_id,
            "expected_checkout_id": workspace.checkout_id,
        }
    publish_new_owner_file(path, canonical_json(payload), os_)


def _register(
    rt: Runtime, init: InitRequest, request: ConnectRequest, checkout_path: str, os_: OsAdapters
) -> tuple[WorkspaceBinding, Path]:
    """Issue the credential, register the checkout, and store the token under a name no other file has."""
    principal, token = rt.policy.provision_credential(
        owner_id=init.owner_id, harness_id=request.harness, machine_id=init.machine_id
    )
    registration = build_registration(
        owner_id=init.owner_id,
        principal_id=principal.principal_id,
        machine_id=init.machine_id,
        alias=request.name,
        raw_path=checkout_path,
        raw_remote=request.remote,
    )
    binding = rt.policy.register_authorized_workspace(
        registration,
        BootstrapAuthorization(
            intent_id=new_id(),
            store_id=rt.store.store_id,
            owner_id=init.owner_id,
            action="workspace_register",
            subject_id=registration.subject_id,
            trust_generation=rt.policy.trust_generation(),
            expires_at=os_.clock.now() + _AUTHORIZATION_TTL,
            issuer_id="owner:local-bootstrap",
        ),
    )
    rt.store.reconcile_policy()
    credential = init.config_dir / f"{request.harness}.{parse_bearer_token(token)[0]}.credential"
    publish_new_owner_file(credential, f"{token}\n".encode("ascii"), os_)
    return binding, credential


def connect_harness(init: InitRequest, request: ConnectRequest, os_: OsAdapters) -> ConnectReport:
    """Connect one harness to one checkout; running it again changes nothing.

    The profile is written last and never replaced, so an interrupted run is simply repeated. Both profiles are
    checked against the store, whether they were just written or already there.
    """
    require_workspace_alias(request.name)
    verify_launch_checkout(request.checkout, request.checkout, os_)
    checkout_path = physical_checkout(str(request.checkout)).checkout_path
    config = read_daemon_config(init.config_dir / DAEMON_CONFIG_NAME, os_)
    if config.data_root != init.data_root:
        raise _mismatch()
    with scratch_beside_store(os_, config.data_root) as adapters:
        return _connect_offline(init, request, config, checkout_path, adapters)


def _connect_offline(
    init: InitRequest, request: ConnectRequest, config: DaemonConfig, checkout_path: str, os_: OsAdapters
) -> ConnectReport:
    profile = init.config_dir / f"{request.harness}.{request.name}.profile.json"
    operator_profile = init.config_dir / OPERATOR_PROFILE_NAME
    admitted = admit_existing_pair(config.data_root, config.expected_store_id, os_, purpose="serve")
    handlers, kinds = kernel_store_extensions()
    rt = open_runtime_under_lease(admitted, handlers=handlers, kinds=kinds)
    try:
        _require_same_store(rt, init)
        _require_same_workspace(rt, init, request, checkout_path)
        store_id = rt.store.store_id
        identity = resolve_expected_identity(
            rt.policy, endpoint_path=None, leaf_cert_sha256=None, server_cert_path=None
        )
        if not os.path.lexists(operator_profile):
            _write_profile(operator_profile, init, store_id, identity, init.config_dir / CLI_CREDENTIAL_NAME, os_)
        _check_operator_profile(operator_profile, rt, init, identity, os_)
        if not os.path.lexists(profile):
            binding, credential = _register(rt, init, request, checkout_path, os_)
            _write_profile(profile, init, store_id, identity, credential, os_, binding)
        PolicyHarnessProfileValidator(rt.policy, os_).validate_harness_profile(
            owner_id=init.owner_id,
            harness_id=request.harness,
            checkout_root=request.checkout,
            harness_profile_path=profile,
        )
    finally:
        rt.close()
    return ConnectReport(harness_profile_path=profile, operator_profile_path=operator_profile)


def parse_args(args: Sequence[str]) -> tuple[Path, ConnectRequest] | None:
    """``init --connect <harness> --config <init file> --checkout <dir> --name <name> [--remote <url>]
    [--autostart on|off]``."""
    if len(args) < 3 or args[0] != "init" or args[1] != "--connect" or args[2] not in CONNECTABLE_HARNESSES:
        return None
    given: dict[str, str] = {}
    rest = list(args[3:])
    if len(rest) % 2:
        return None
    for flag, value in zip(rest[::2], rest[1::2], strict=True):
        if flag not in ("--config", "--checkout", "--name", "--remote", "--autostart") or flag in given or not value:
            return None
        given[flag] = value
    paths = [given.get(name, "") for name in ("--config", "--checkout")]
    if "--name" not in given or any("\x00" in raw or not Path(raw).is_absolute() for raw in paths):
        return None
    if given.get("--autostart", "on") not in ("on", "off"):
        return None
    answer = given["--autostart"] == "on" if "--autostart" in given else None
    harness = args[2]
    return Path(paths[0]), ConnectRequest(harness, Path(paths[1]), given["--name"], given.get("--remote"), answer)


def _settle_autostart(config_dir: Path, answer: bool | None, os_: OsAdapters) -> bool:
    """Record whether a coding tool may start the brain: the answer given, the one on file, or the one typed now.

    Nobody at the terminal is a no for now and is not recorded, so the next connection asks again.
    """
    if answer is None:
        try:
            known = read_autostart(config_dir, os_)
        except BrainError as err:
            if err.code is not ErrorCode.INVALID_INPUT:
                raise
            known = None  # damaged: what it said is lost, so ask as if nobody had
        if known is not None:
            return known
        answer = ask_autostart()
        if answer is None:
            return False
    write_autostart(config_dir, answer, os_)
    return answer


def main(argv: Sequence[str] | None = None) -> int:
    parsed = parse_args(list(sys.argv[1:] if argv is None else argv))
    if parsed is None:
        write_error_code(ErrorCode.INVALID_INPUT)
        return 2
    config_path, request = parsed
    os_ = os_adapters()
    places: tuple[Path, ...] = (config_path,)
    try:
        init = read_init_request(config_path, os_)
        places = (config_path, init.config_dir, init.data_root)
        report = connect_harness(init, request, os_)
        data: dict[str, Any] = {
            "harness_profile": str(report.harness_profile_path),
            "operator_profile": str(report.operator_profile_path),
            "autostart": _settle_autostart(init.config_dir, request.autostart, os_),
        }
        sys.stdout.buffer.write(canonical_json({"ok": True, "data": data}) + b"\n")
        sys.stdout.buffer.flush()
    except BrainError as err:
        write_error_code(err.code)
        explain_unsafe_places(err, places, os_)
        print_failure_detail()
        return 1
    except OSError:
        write_error_code(ErrorCode.IO_ERROR)
        print_failure_detail()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
