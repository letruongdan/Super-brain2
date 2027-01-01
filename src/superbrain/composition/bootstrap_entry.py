"""Composition entrypoint for ``brain bootstrap`` (spec 11.3, D3, I3-5)."""

from __future__ import annotations

import hmac
import json
import os
import re
import shlex
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.daemon_config import read_client_profile
from superbrain.application.bootstrap_status import BOOTSTRAP_STATUS_PATH
from superbrain.composition._operator_client import (
    OperatorEndpointClient,
    call_operator_from_profile,
    load_operator_client,
    write_error_code,
)
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.harnesses import CONNECTABLE_HARNESSES
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.os import OsAdapters

__all__ = ["main", "run_bootstrap_cli", "run_outdated_cli"]


@dataclass(frozen=True)
class _ParsedBootstrapCli:
    harness: str
    checkout_root: Path
    profile_path: Path
    harness_profile_path: Path
    as_json: bool


def _is_abs(raw: str) -> bool:
    return bool(raw) and "\x00" not in raw and Path(raw).is_absolute() and ".." not in Path(raw).parts


def _parse_args(args: list[str]) -> _ParsedBootstrapCli | None:
    if not args or args[0] != "bootstrap":
        return None
    harness: str | None = None
    checkout_raw: str | None = None
    profile_raw: str | None = None
    harness_profile_raw: str | None = None
    as_json = False
    i = 1
    while i < len(args):
        tok = args[i]
        if tok == "--json":
            if as_json:
                return None
            as_json = True
            i += 1
        elif tok == "--harness":
            if harness is not None or i + 1 >= len(args) or args[i + 1] not in CONNECTABLE_HARNESSES:
                return None
            harness = args[i + 1]
            i += 2
        elif tok == "--checkout":
            if checkout_raw is not None or i + 1 >= len(args) or not _is_abs(args[i + 1]):
                return None
            checkout_raw = args[i + 1]
            i += 2
        elif tok == "--profile":
            if profile_raw is not None or i + 1 >= len(args) or not _is_abs(args[i + 1]):
                return None
            profile_raw = args[i + 1]
            i += 2
        elif tok == "--harness-profile":
            if harness_profile_raw is not None or i + 1 >= len(args) or not _is_abs(args[i + 1]):
                return None
            harness_profile_raw = args[i + 1]
            i += 2
        else:
            return None
    if harness is None or checkout_raw is None or profile_raw is None or harness_profile_raw is None:
        return None
    return _ParsedBootstrapCli(
        harness=harness,
        checkout_root=Path(checkout_raw),
        profile_path=Path(profile_raw),
        harness_profile_path=Path(harness_profile_raw),
        as_json=as_json,
    )


def _same_endpoint(a: Path, b: Path) -> bool:
    return a.name == b.name and os.path.normcase(os.path.realpath(a.parent)) == os.path.normcase(
        os.path.realpath(b.parent)
    )


def _require_matching_daemon_identity(operator_profile: Path, harness_profile: Path, os_: OsAdapters) -> None:
    """Both profiles must pin the same store, leaf certificate and endpoint before any RPC is sent."""
    op = read_client_profile(operator_profile, os_)
    hp = read_client_profile(harness_profile, os_)
    if (
        op.expected_store_id != hp.expected_store_id
        or not hmac.compare_digest(op.leaf_cert_sha256.lower(), hp.leaf_cert_sha256.lower())
        or not _same_endpoint(op.endpoint_path, hp.endpoint_path)
    ):
        raise BrainError(ErrorCode.IDENTITY_MISMATCH, "identity mismatch")


def run_bootstrap_cli(args: list[str], *, os_: OsAdapters | None = None) -> int:
    parsed = _parse_args(args)
    if parsed is None:
        write_error_code(ErrorCode.INVALID_INPUT)
        return 2
    adapters = os_ if os_ is not None else os_adapters()
    try:
        _require_matching_daemon_identity(parsed.profile_path, parsed.harness_profile_path, adapters)
        result = call_operator_from_profile(
            parsed.profile_path,
            "/v2/operator/proposal/bootstrap",
            {
                "harness": parsed.harness,
                "checkout_root": str(parsed.checkout_root),
                "harness_profile_path": str(parsed.harness_profile_path),
            },
            os_=adapters,
        )
    except BrainError as err:
        write_error_code(err.code)
        return 1

    if result.get("ok") is not True:
        err_obj = result.get("error")
        code_str = err_obj.get("code") if isinstance(err_obj, dict) else ErrorCode.IO_ERROR.value
        write_error_code(str(code_str))
        return 1
    payload = result if parsed.as_json else result.get("data", {})
    sys.stdout.write(json.dumps(payload, sort_keys=True) + "\n")
    sys.stdout.flush()
    return 0


def _outdated_profile(args: list[str]) -> tuple[Path, bool] | None:
    """The operator profile and ``--json`` of ``bootstrap --outdated``, which takes no other option."""
    rest = list(args[1:])
    if rest.count("--outdated") != 1:
        return None
    rest.remove("--outdated")
    as_json = "--json" in rest
    if as_json:
        rest.remove("--json")
    if len(rest) != 2 or rest[0] != "--profile" or not _is_abs(rest[1]):
        return None
    return Path(rest[1]), as_json


def _error_code(result: Mapping[str, JsonValue]) -> str:
    err = result.get("error")
    return str(err.get("code")) if isinstance(err, Mapping) else ErrorCode.IO_ERROR.value


def _propose(client: OperatorEndpointClient, item: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """One line of the answer: a new proposal for an outdated pair, else why there is none."""
    line: dict[str, JsonValue] = {k: item.get(k) for k in ("harness", "checkout_root", "state", "waiting")}
    if item.get("state") != "outdated":
        return line
    try:
        result = client.call("/v2/operator/proposal/bootstrap", {
            k: item.get(k) for k in ("harness", "checkout_root", "harness_profile_path", "reason")
        })
    except BrainError as err:
        return {**line, "error": err.code.value}
    data = result.get("data")
    proposal = data.get("proposal") if result.get("ok") is True and isinstance(data, Mapping) else None
    if not isinstance(proposal, Mapping):
        return {**line, "error": _error_code(result)}
    return {**line, "proposal_id": proposal.get("proposal_id"), "reason": proposal.get("reason")}


def _quoted(path: Path, *, windows: bool = os.sep == "\\") -> str:
    """``path`` as one literal word: of PowerShell on Windows, the shell of the runbook, else of a POSIX shell."""
    text = str(path)
    if not windows:
        return shlex.quote(text)
    if re.fullmatch(r"[\w:\\./-]+", text):
        return text
    # Nothing expands inside single quotes. PowerShell takes the typographic ones for quotes too.
    return "'" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", text) + "'"


def _describe(line: Mapping[str, JsonValue], profile: Path) -> str:
    text = f"{line['harness']} in {line['checkout_root']}: "
    if "proposal_id" in line:
        pid = line["proposal_id"]
        text += f"proposal {pid}\n  {line['reason']}\n"
        for command in ("review show", "review approve", "apply"):
            key = "" if command == "review show" else " --ssh-key <your key>"
            text += f"  brain {command} {pid} --profile {_quoted(profile)}{key}\n"
    elif "error" in line:
        text += f"no proposal, {line['error']}\n"
    else:
        text += "up to date\n" if line["state"] == "current" else f"no proposal, settings are {line['state']}\n"
    waiting = line.get("waiting")
    if isinstance(waiting, list) and waiting:
        text += f"  still waiting, made earlier: {', '.join(str(w) for w in waiting)}\n"
    return text


def run_outdated_cli(profile: Path, *, as_json: bool, os_: OsAdapters | None = None) -> int:
    """Make one proposal for each harness and checkout whose settings an older version wrote; change no file."""
    try:
        client = load_operator_client(profile, os_=os_)
        answer = client.call(BOOTSTRAP_STATUS_PATH, {})
    except BrainError as err:
        write_error_code(err.code)
        return 1
    data = answer.get("data")
    found = data.get("installations") if answer.get("ok") is True and isinstance(data, Mapping) else None
    if not isinstance(found, list):
        write_error_code(_error_code(answer))
        return 1
    lines = [_propose(client, item) for item in found if isinstance(item, Mapping)]
    if as_json:
        sys.stdout.write(json.dumps({"ok": True, "data": {"installations": lines}}, sort_keys=True) + "\n")
    else:
        sys.stdout.write("".join(_describe(x, profile) for x in lines) or "no harness was set up by this brain\n")
    sys.stdout.flush()
    return 0 if all(x["state"] == "current" or "proposal_id" in x for x in lines) else 1


def main(argv: Sequence[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    outdated = _outdated_profile(raw)
    if outdated is not None:
        return run_outdated_cli(outdated[0], as_json=outdated[1])
    return run_bootstrap_cli(raw)


if __name__ == "__main__":
    raise SystemExit(main())
