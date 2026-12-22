"""Helpers for SP4-5 M2 rehearsal: sanitization, MCP stdio shim, SSH signing, and native host drivers."""

from __future__ import annotations

import base64
import contextlib
import datetime as dt
import json
import os
import queue
import re
import signal
import stat
import subprocess
import threading
import time
import tomllib
import uuid
from collections.abc import Iterator, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, cast

from superbrain.adapters.harness._profile_binding import build_authorized_profile_binding
from superbrain.adapters.harness._profile_config_checks import check_env_mapping_against_recipient
from superbrain.adapters.harness._profile_digest import derive_profile_config_digest
from superbrain.adapters.harness._receipt_verify import read_claude_account_settings, verify_review_host_receipt
from superbrain.adapters.harness._strict_json import strict_json_loads
from superbrain.adapters.harness._win32_job import (
    WIN32_CREATE_SUSPENDED,
    win32_assign_kill_job,
    win32_close_job,
    win32_resume_process,
)
from superbrain.adapters.harness.host_version import probe_installed_host_version
from superbrain.adapters.harness.review_profile import GuardedReviewRunner
from superbrain.adapters.os import find_ssh_keygen
from superbrain.adapters.os._o9_platform import current_platform_name
from superbrain.adapters.os.host_probe import find_host_executable
from superbrain.adapters.os.physical_fs import stat_physical_identity as _fallback_stat_physical_identity
from superbrain.composition._operator_client import OperatorEndpointClient
from superbrain.core._kernel_approval import (
    APPROVAL_NAMESPACE,
    ApprovalChannel,
    ApprovalMessage,
    SignerEnrollment,
)
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.client_profile import CLIENT_PROFILE_VERSION
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    DaemonConfig,
    Principal,
    Ready,
    Scope,
    WorkspaceBinding,
    require_sha256_digest,
)
from superbrain.domain.improvement.admission import (
    DEFAULT_OBSERVER_CHANNEL_ID,
    DEFAULT_RECEIPT_MAX_AGE_S,
)
from superbrain.ports.clock import Clock
from superbrain.ports.os import OsAdapters
from superbrain.ports.skill_review import (
    ReviewHostReceipt,
    ReviewProfileFingerprint,
    ReviewProfileState,
    ReviewReceiptKind,
)
from superbrain.storage.runtime import Runtime
from tests.support.kernel_auth import SeededCredential

_CLAUDE_RECEIPT_REL = Path("docs/notes/sp4-0-receipts/claude-code-o9-receipt.json")


class OffsetUtcClock:
    """Thread-safe UTC wall clock with explicit forward advance for idle-kill rehearsal checks."""

    def __init__(self, base: dt.datetime | None = None) -> None:
        self._lock = threading.Lock()
        self._base = base if base is not None else dt.datetime.now(dt.UTC)
        self._mono_start = time.monotonic()
        self._offset = dt.timedelta(0)

    def now(self) -> dt.datetime:
        with self._lock:
            elapsed = dt.timedelta(seconds=time.monotonic() - self._mono_start)
            return self._base + elapsed + self._offset

    def advance(self, delta: dt.timedelta) -> dt.datetime:
        with self._lock:
            self._offset += delta
            elapsed = dt.timedelta(seconds=time.monotonic() - self._mono_start)
            return self._base + elapsed + self._offset


_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"sk-or-v1-[A-Za-z0-9_-]{8,}"), "<API_TOKEN>"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), "<API_TOKEN>"),
    (re.compile(r"\b(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{16,}"), "<API_TOKEN>"),
    (re.compile(r"\bsb_tok_[A-Za-z0-9_.-]+"), "<CRED_TOKEN>"),
    (re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9_.+/=-]{12,}"), r"\1<CRED_TOKEN>"),
    (re.compile(r"(?i)[A-Za-z]:[/\\]Users[/\\](?:[^/\\\"\'\r\n\t,;]+(?=[/\\])|[^/\\\"\'\s,;]+)"), "<USER_HOME>"),
    (re.compile(r"/(?:Users|home)/(?:[^/\"\'\r\n\t,;]+(?=/)|[^/\"\'\s,;]+)"), "<USER_HOME>"),
)


def replace_literals(text: str, replacements: Sequence[tuple[str, str]]) -> str:
    """Replace each given string, longest first, in any letter case and with either slash."""
    out = text
    for raw, tag in sorted(replacements, key=lambda item: len(item[0]), reverse=True):
        if not raw:
            continue
        out = out.replace(raw, tag)
        fwd = raw.replace("\\", "/")
        if fwd != raw:
            out = out.replace(fwd, tag)
        low = raw.lower()
        if low != raw and low in out.lower():
            idx = out.lower().find(low)
            while idx != -1:
                out = out[:idx] + tag + out[idx + len(raw) :]
                idx = out.lower().find(low, idx + len(tag))
    return out


def redact_text(text: str, replacements: Sequence[tuple[str, str]]) -> str:
    """Replace private paths and secrets deterministically in serialized strings."""
    out = replace_literals(text, replacements)
    for pat, repl in _SECRET_PATTERNS:
        out = pat.sub(repl, out)
    return out


def sanitize_json(value: Any, replacements: Sequence[tuple[str, str]]) -> JsonValue:
    """Recursively redact sensitive strings/paths inside JSON receipts."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return redact_text(value, replacements)
    if isinstance(value, Path):
        return redact_text(str(value), replacements)
    if isinstance(value, Mapping):
        return {redact_text(str(k), replacements): sanitize_json(v, replacements) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [sanitize_json(item, replacements) for item in value]
    return redact_text(str(value), replacements)


def write_client_profile(
    *,
    profile_path: Path,
    cred_path: Path,
    cred: SeededCredential,
    cfg: DaemonConfig,
    tls_ca_path: Path,
    leaf_cert_sha256: str,
    ws: WorkspaceBinding,
    checkout_dir: Path,
    os_: OsAdapters,
) -> Path:
    """Write an owner-only credential file and bound ``ClientProfile`` JSON for ``shim_entry``."""
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    os_.permissions.secure_directory(profile_path.parent)
    cred_path.write_text(cred.token, encoding="utf-8")
    os_.permissions.secure_file(cred_path)
    payload: dict[str, JsonValue] = {
        "version": CLIENT_PROFILE_VERSION,
        "endpoint_path": str(cfg.data_root / "endpoint.json"),
        "expected_store_id": cfg.expected_store_id,
        "ca_file": str(tls_ca_path),
        "leaf_cert_sha256": leaf_cert_sha256,
        "credential_file": str(cred_path),
        "workspace": {
            "alias": ws.alias,
            "checkout_path": str(checkout_dir),
            "expected_workspace_id": ws.repo_id,
            "expected_checkout_id": ws.checkout_id,
        },
    }
    profile_path.write_bytes(canonical_json(payload))
    os_.permissions.secure_file(profile_path)
    return profile_path


class McpStdioClient:
    """Real JSON-RPC client driving ``python -m superbrain.composition.shim_entry --profile ...``."""

    def __init__(self, *, python_exe: Path, profile_path: Path, cwd: Path, repo_root: Path) -> None:
        self._python_exe = python_exe
        self._profile_path = profile_path
        self._cwd = cwd
        self._repo_root = repo_root
        self._proc: subprocess.Popen[bytes] | None = None
        self._next_id = 1

    def __enter__(self) -> McpStdioClient:
        env = dict(os.environ)
        src_dir = str(self._repo_root / "src")
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing}" if existing else src_dir
        self._proc = subprocess.Popen(
            [str(self._python_exe), "-m", "superbrain.composition.shim_entry", "--profile", str(self._profile_path)],
            cwd=str(self._cwd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        init_res = self._request(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "m2-harness", "version": "1.0"},
            },
        )
        if "result" not in init_res:
            raise RuntimeError(f"MCP initialize failed: {init_res}")
        self._notify("notifications/initialized", {})
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def _send(self, frame: Mapping[str, JsonValue]) -> None:
        assert self._proc is not None and self._proc.stdin is not None
        self._proc.stdin.write(canonical_json(frame) + b"\n")
        self._proc.stdin.flush()

    def _notify(self, method: str, params: Mapping[str, JsonValue]) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": dict(params)})

    def _request(self, method: str, params: Mapping[str, JsonValue]) -> dict[str, Any]:
        assert self._proc is not None and self._proc.stdout is not None
        req_id = self._next_id
        self._next_id += 1
        self._send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": dict(params)})
        line = self._proc.stdout.readline()
        if not line:
            stderr = self._proc.stderr.read().decode("utf-8", errors="replace") if self._proc.stderr else ""
            raise RuntimeError(f"MCP stdio EOF on {method}: stderr={stderr}")
        return cast(dict[str, Any], json.loads(line.decode("utf-8")))

    def call_tool(self, name: str, arguments: Mapping[str, JsonValue]) -> dict[str, Any]:
        idem = arguments.get("idempotency_key")
        backoffs_s = (0.5, 1.0, 2.0, 4.0) if isinstance(idem, str) and bool(idem) else ()
        max_attempts = len(backoffs_s) + 1
        for attempt in range(max_attempts):
            res = self._request("tools/call", {"name": name, "arguments": dict(arguments)})
            if "result" not in res:
                raise RuntimeError(f"MCP tools/call error: {res}")
            result = res["result"]
            sc = result.get("structuredContent")
            if isinstance(sc, dict):
                parsed = cast(dict[str, Any], sc)
            else:
                content = result.get("content", [])
                if content and isinstance(content[0], dict) and isinstance(content[0].get("text"), str):
                    parsed = cast(dict[str, Any], json.loads(content[0]["text"]))
                else:
                    parsed = cast(dict[str, Any], result)
            err_obj = parsed.get("error")
            if (
                attempt < len(backoffs_s)
                and parsed.get("ok") is False
                and isinstance(err_obj, Mapping)
                and err_obj.get("code") in (ErrorCode.DEADLINE_EXCEEDED.value, ErrorCode.IN_PROGRESS.value)
            ):
                time.sleep(backoffs_s[attempt])
                continue
            return parsed
        raise AssertionError("unreachable")

    def kill_abruptly(self) -> bool:
        """Terminate single-owner shim subprocess and reap it; return False on natural exit."""
        if self._proc is None:
            return False
        killed = _terminate_if_alive(self._proc)
        rc = self._proc.wait(timeout=5)
        return killed and _killed_by_signal_or_win32(self._proc, rc)

    def close(self) -> None:
        if self._proc is not None:
            if self._proc.stdin is not None:
                with contextlib.suppress(OSError):
                    self._proc.stdin.close()
            if self._proc.poll() is None:
                with contextlib.suppress(subprocess.TimeoutExpired, OSError):
                    self._proc.wait(timeout=5)
                if _terminate_if_alive(self._proc) or self._proc.poll() is None:
                    self._proc.wait(timeout=5)
            self._proc = None


@dataclass(frozen=True)
class SshOperatorKey:
    private_key_path: Path
    public_key_line: str
    enrollment: SignerEnrollment


def generate_ssh_operator_key(ssh_dir: Path, owner_id: str, os_: OsAdapters) -> SshOperatorKey:
    """Create a real Ed25519 OpenSSH keypair in ``ssh_dir`` for real ``ssh-keygen`` signing."""
    keygen = find_ssh_keygen()
    if keygen is None:
        raise RuntimeError("ssh-keygen binary not available for real SSH approval")
    ssh_dir.mkdir(parents=True, exist_ok=True)
    os_.permissions.secure_directory(ssh_dir)
    key_path = ssh_dir / "m2_operator_ed25519"
    proc = subprocess.run(
        [str(keygen), "-t", "ed25519", "-N", "", "-C", f"{owner_id}@m2-rehearsal", "-f", str(key_path)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ssh-keygen failed: rc={proc.returncode} {proc.stderr}")
    pub_line = (key_path.with_suffix(".pub")).read_text(encoding="ascii").strip()
    enrollment = SignerEnrollment(owner_id=owner_id, channel=ApprovalChannel.SSH_KEY, public_key=pub_line)
    return SshOperatorKey(private_key_path=key_path, public_key_line=pub_line, enrollment=enrollment)


def sign_approval_with_ssh_keygen(msg: ApprovalMessage, key_path: Path) -> bytes:
    """Sign ``ApprovalMessage.canonical_bytes()`` via real ``ssh-keygen -Y sign``."""
    keygen = find_ssh_keygen()
    if keygen is None:
        raise RuntimeError("ssh-keygen binary not available")
    payload_file = key_path.parent / f"approve_{uuid.uuid4().hex[:8]}.bin"
    sig_file = Path(f"{payload_file}.sig")
    try:
        payload_file.write_bytes(msg.canonical_bytes())
        proc = subprocess.run(
            [str(keygen), "-Y", "sign", "-f", str(key_path), "-n", APPROVAL_NAMESPACE, str(payload_file)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if proc.returncode != 0 or not sig_file.exists():
            raise RuntimeError(f"ssh-keygen -Y sign failed: rc={proc.returncode} {proc.stderr}")
        return sig_file.read_bytes()
    finally:
        payload_file.unlink(missing_ok=True)
        sig_file.unlink(missing_ok=True)


def operator_approve_skill_promote(
    *,
    operator_profile_path: Path,
    proposal_ref: str,
    manifest_payload: Mapping[str, JsonValue],
    signer_id: str,
    ssh_key_path: Path,
    os_: OsAdapters,
) -> dict[str, JsonValue]:
    """Execute live two-step ``/v2/operator/proposal/approve`` against ``OperatorService``."""
    client = OperatorEndpointClient(operator_profile_path, os_=os_)
    chal_res = client.call(
        "/v2/operator/proposal/approve",
        {"proposal_id": proposal_ref, "promotion": dict(manifest_payload)},
    )
    if chal_res.get("ok") is not True:
        raise RuntimeError(f"operator challenge failed: {chal_res}")
    chal_data = cast(dict[str, JsonValue], chal_res["data"])
    msg = ApprovalMessage.from_dict(cast(Mapping[str, JsonValue], chal_data["challenge"]))
    sig_bytes = sign_approval_with_ssh_keygen(msg, ssh_key_path)
    commit_res = client.call(
        "/v2/operator/proposal/approve",
        {
            "proposal_id": proposal_ref,
            "promotion": dict(manifest_payload),
            "approval": {
                "message": msg.to_dict(),
                "channel": ApprovalChannel.SSH_KEY.value,
                "signer_id": signer_id,
                "signature": base64.b64encode(sig_bytes).decode("ascii"),
            },
        },
    )
    if commit_res.get("ok") is not True:
        raise RuntimeError(f"operator promotion commit failed: {commit_res}")
    return cast(dict[str, JsonValue], commit_res["data"])


def _claude_child_env() -> dict[str, str]:
    """The parent environment without anything that could select another account, provider or model."""
    return {k: v for k, v in os.environ.items() if not k.upper().startswith(("ANTHROPIC", "CLAUDE"))}


def is_synthetic_or_fixture_receipt_label(value: object) -> bool:
    """Return True if a receipt id, channel, digest, or gate label carries synthetic/fixture provenance."""
    if not isinstance(value, str):
        return False
    low = value.strip().lower()
    return "fixture" in low or "synthetic" in low


def resolve_independent_accepted_build_digests(
    *,
    repo_root: Path,
    accepted_build_digests: AbstractSet[str] | None = None,
) -> frozenset[str]:
    """Resolve trusted O9 ``build_digest`` allowlist from explicit arg, env, or pinned repo allowlist."""
    if accepted_build_digests is not None:
        out = {require_sha256_digest(d) for d in accepted_build_digests}
        if not out:
            raise RuntimeError("accepted_build_digests allowlist must not be empty")
        return frozenset(out)
    env_digs = os.environ.get("SUPERBRAIN_REVIEW_ACCEPTED_BUILD_DIGESTS", "").strip()
    if env_digs:
        out = {require_sha256_digest(tok.strip()) for tok in env_digs.split(",") if tok.strip()}
        if not out:
            raise RuntimeError("SUPERBRAIN_REVIEW_ACCEPTED_BUILD_DIGESTS is empty")
        return frozenset(out)
    allow_path = repo_root / "review_accepted_build_digests.json"
    if allow_path.exists() and not allow_path.is_symlink() and allow_path.is_file():
        raw_allow = strict_json_loads(allow_path.read_text(encoding="utf-8"))
        if not isinstance(raw_allow, list) or not all(isinstance(x, str) for x in raw_allow):
            raise RuntimeError("review_accepted_build_digests.json must be a JSON list of sha256 strings")
        out = {require_sha256_digest(x) for x in raw_allow}
        if not out:
            raise RuntimeError("review_accepted_build_digests.json must not be empty")
        return frozenset(out)
    raise RuntimeError(
        "independent accepted_build_digests allowlist required "
        "(pass accepted_build_digests, set SUPERBRAIN_REVIEW_ACCEPTED_BUILD_DIGESTS, "
        "or provide review_accepted_build_digests.json)"
    )


def build_native_o9_review_context(
    *,
    work_dir: Path,
    repo_root: Path,
    clock: Clock,
    os_: OsAdapters,
    accepted_build_digests: AbstractSet[str] | None = None,
) -> tuple[ReviewHostReceipt, ReviewProfileFingerprint, GuardedReviewRunner, dict[str, str], dict[str, str]]:
    """Verify the native O9 receipt; the last item is the verified settings every M2 Claude task must use."""
    rcpt_path = repo_root / _CLAUDE_RECEIPT_REL
    if not rcpt_path.exists() or rcpt_path.is_symlink() or not rcpt_path.is_file():
        raise RuntimeError("O9 claude-code native receipt file missing or unsafe")
    raw_obj = strict_json_loads(rcpt_path.read_text(encoding="utf-8"))
    if not isinstance(raw_obj, Mapping):
        raise RuntimeError("O9 claude-code receipt must be a JSON object")
    rcpt = ReviewHostReceipt.from_dict(cast(Mapping[str, JsonValue], raw_obj))
    if rcpt.receipt_kind is not ReviewReceiptKind.NATIVE:
        raise RuntimeError("O9 claude-code receipt must be native")
    if (
        is_synthetic_or_fixture_receipt_label(rcpt.receipt_id)
        or is_synthetic_or_fixture_receipt_label(rcpt.observer_channel_id)
        or is_synthetic_or_fixture_receipt_label(rcpt.build_digest)
    ):
        raise RuntimeError("O9 native context rejects fixture-synthesized receipt")
    if rcpt.observer_channel_id != DEFAULT_OBSERVER_CHANNEL_ID:
        raise RuntimeError(f"O9 native receipt observer channel unregistered: {rcpt.observer_channel_id}")
    require_sha256_digest(rcpt.build_digest)
    eff_builds = resolve_independent_accepted_build_digests(
        repo_root=repo_root,
        accepted_build_digests=accepted_build_digests,
    )
    if rcpt.build_digest not in eff_builds:
        raise RuntimeError(f"O9 native receipt build_digest untrusted: {rcpt.build_digest}")
    if rcpt.fingerprint.harness_id != "claude-code":
        raise RuntimeError(f"O9 native receipt harness mismatch: {rcpt.fingerprint.harness_id}")
    live_os = current_platform_name()
    if rcpt.fingerprint.os_name != live_os:
        raise RuntimeError(f"O9 native receipt os mismatch: {rcpt.fingerprint.os_name} != {live_os}")
    claude_exe = find_host_executable("claude")
    if claude_exe is None:
        raise RuntimeError("claude executable not found")
    claude_res = claude_exe.resolve(strict=True)
    claude_sha = digest_bytes(claude_res.read_bytes())
    live_ver = probe_installed_host_version("claude-code")
    if not live_ver or live_ver != rcpt.fingerprint.host_version:
        raise RuntimeError(f"claude host version drift: receipt={rcpt.fingerprint.host_version} live={live_ver}")

    o9_cfg_dir = work_dir / "o9_review_cfg"
    o9_cfg_dir.mkdir(parents=True, exist_ok=True)
    os_.permissions.secure_directory(o9_cfg_dir)

    claude_env = read_claude_account_settings()
    if check_env_mapping_against_recipient(claude_env, rcpt.fingerprint, require_complete=True) is not None:
        raise RuntimeError("Claude review settings do not match the O9 receipt recipient")
    settings_bytes = canonical_json({"env": dict(claude_env)})
    settings_file = o9_cfg_dir / "claude_review_settings.json"
    settings_file.write_bytes(settings_bytes)
    os_.permissions.secure_file(settings_file)
    settings_sha = digest_bytes(settings_bytes)

    empty_mcp_bytes = b'{"mcpServers":{}}'
    empty_mcp_file = o9_cfg_dir / "empty_mcp.json"
    empty_mcp_file.write_bytes(empty_mcp_bytes)
    os_.permissions.secure_file(empty_mcp_file)
    empty_mcp_sha = digest_bytes(empty_mcp_bytes)

    concrete_argv = (
        str(claude_res),
        "--restricted",
        "--tools",
        "",
        "--strict-mcp-config",
        "--mcp-config",
        str(empty_mcp_file),
        "--settings",
        str(settings_file),
        "--disable-slash-commands",
        "--no-session-persistence",
        "--permission-mode",
        "dontAsk",
        "--output-format",
        "stream-json",
        "--verbose",
        "-p",
    )
    cfg_digest = derive_profile_config_digest(
        harness_id="claude-code",
        command_argv=concrete_argv,
        executable_path=claude_res,
        executable_sha256=claude_sha,
        settings_bytes_list=(settings_bytes,),
        mcp_config_bytes_list=(empty_mcp_bytes,),
        use_isolated_home_placeholders=True,
    )
    if cfg_digest != rcpt.fingerprint.profile_config_digest:
        raise RuntimeError("O9 profile_config_digest mismatch against the Claude review settings file")

    live_fp = ReviewProfileFingerprint(
        os_name=live_os,
        harness_id="claude-code",
        host_version=live_ver,
        command_argv=concrete_argv,
        profile_config_digest=cfg_digest,
        recipient_profile=rcpt.fingerprint.recipient_profile,
    )
    verdict = verify_review_host_receipt(
        rcpt,
        current_fingerprint=live_fp,
        registered_observer_channels=frozenset({DEFAULT_OBSERVER_CHANNEL_ID}),
        accepted_build_digests=eff_builds,
        allow_fixture=False,
        now=clock.now(),
        max_age_s=DEFAULT_RECEIPT_MAX_AGE_S,
    )
    if verdict.state is not ReviewProfileState.VERIFIED:
        raise RuntimeError(f"O9 native receipt verification failed: {verdict.reason}")
    binding = build_authorized_profile_binding(
        fingerprint=live_fp,
        receipt=rcpt,
        expected_executable_sha256=claude_sha,
        pinned_files=((claude_res, claude_sha), (settings_file, settings_sha), (empty_mcp_file, empty_mcp_sha)),
        isolate_scratch_home=True,
    )
    runner = GuardedReviewRunner(
        registered_observer_channels=frozenset({DEFAULT_OBSERVER_CHANNEL_ID}),
        accepted_build_digests=eff_builds,
        profile_binding=binding,
        max_age_s=DEFAULT_RECEIPT_MAX_AGE_S,
    )
    meta = {
        "receipt_id": rcpt.receipt_id,
        "build_digest": rcpt.build_digest,
        "observer_channel_id": rcpt.observer_channel_id,
        "host_version": live_ver,
        "model": claude_env["ANTHROPIC_MODEL"],
        "receipt_kind_for_gate": "native",
    }
    return rcpt, live_fp, runner, meta, claude_env


def _extract_claude_stream_event_fields(raw_line: str) -> dict[str, Any] | None:
    """Parse one Claude ``stream-json`` NDJSON line into structured event fields."""
    raw_s = raw_line.strip()
    if not raw_s:
        return None
    try:
        evt = json.loads(raw_s)
    except ValueError:
        return None
    if not isinstance(evt, dict):
        return None
    evt_type = evt.get("type")
    session_id = evt["session_id"] if isinstance(evt.get("session_id"), str) else ""
    final_result = (
        evt["result"] if evt_type == "result" and isinstance(evt.get("result"), str) else None
    )
    tool_uses: list[dict[str, Any]] = []
    tool_results: list[dict[str, Any]] = []
    msg = evt.get("message")
    message_id = msg["id"] if isinstance(msg, dict) and isinstance(msg.get("id"), str) else ""
    # The client writes its own assistant lines (model ``<synthetic>``, or an ``error``) and those of subagents.
    model = msg.get("model") if isinstance(msg, dict) else None
    from_main_model = (
        isinstance(model, str)
        and bool(model)
        and not model.startswith("<")
        and evt.get("parent_tool_use_id") is None
        and not evt.get("error")
    )
    if isinstance(msg, dict) and isinstance(msg.get("content"), list):
        for block in msg["content"]:
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype == "tool_use":
                tool_uses.append(
                    {"id": block.get("id"), "name": block.get("name"), "input": block.get("input")}
                )
            elif btype == "tool_result":
                tool_results.append(
                    {
                        "tool_use_id": block.get("tool_use_id"),
                        "is_error": block.get("is_error"),
                        "content": block.get("content"),
                    }
                )
    return {
        "type": evt_type,
        "session_id": session_id,
        "message_id": message_id,
        "from_main_model": from_main_model,
        "final_result": final_result,
        "tool_uses": tool_uses,
        "tool_results": tool_results,
    }


def _iter_tool_result_payload_dicts(raw_content: Any) -> list[dict[str, Any]]:
    """Decode JSON payload dicts from Claude MCP ``tool_result`` content blocks."""
    out: list[dict[str, Any]] = []
    if isinstance(raw_content, dict):
        out.append(raw_content)
    elif isinstance(raw_content, str):
        stripped = raw_content.strip()
        if stripped:
            try:
                parsed = json.loads(stripped)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                out.append(parsed)
    elif isinstance(raw_content, list):
        for item in raw_content:
            if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
                out.extend(_iter_tool_result_payload_dicts(item["text"]))
    return out


def _is_valid_prepare_task_tool_result(raw_content: Any) -> bool:
    """Return True iff ``tool_result`` content proves non-error ``prepare_task`` with ``delivery_id``."""
    payloads = _iter_tool_result_payload_dicts(raw_content)
    if not payloads:
        return False
    has_delivery_id = False
    for payload in payloads:
        if payload.get("ok") is False or payload.get("error") is not None:
            return False
        deliv = payload.get("delivery_id")
        if not isinstance(deliv, str) or not deliv.strip():
            data = payload.get("data")
            if isinstance(data, dict):
                deliv = data.get("delivery_id")
        if isinstance(deliv, str) and deliv.strip():
            has_delivery_id = True
    return has_delivery_id


class ClaudePrepareKillTracker:
    """Track ``mcp__superbrain__prepare_task`` calls and arm kill only on valid ``tool_result``."""

    def __init__(self) -> None:
        self.tool_names_by_id: dict[str, str] = {}
        self.ambiguous_tool_use_ids: set[str] = set()
        self.saw_prepare: bool = False

    @property
    def prepare_tool_use_ids(self) -> set[str]:
        """Return unambiguous ``tool_use_id``s currently bound to ``prepare_task``."""
        return {
            bid
            for bid, name in self.tool_names_by_id.items()
            if name == "mcp__superbrain__prepare_task" and bid not in self.ambiguous_tool_use_ids
        }

    def observe_line(self, raw_line: str) -> bool:
        """Observe one ``stream-json`` line; return True only when safe to kill mid-task."""
        parsed = _extract_claude_stream_event_fields(raw_line)
        if parsed is None:
            return False
        if parsed["type"] == "assistant":
            for block in parsed["tool_uses"]:
                bid = block.get("id")
                bname = block.get("name")
                if not isinstance(bid, str) or not bid:
                    continue
                if not isinstance(bname, str) or not bname:
                    self.ambiguous_tool_use_ids.add(bid)
                elif bid in self.tool_names_by_id and self.tool_names_by_id[bid] != bname:
                    self.ambiguous_tool_use_ids.add(bid)
                else:
                    self.tool_names_by_id[bid] = bname
        elif parsed["type"] == "user":
            for block in parsed["tool_results"]:
                tuid = block.get("tool_use_id")
                if (
                    isinstance(tuid, str)
                    and tuid not in self.ambiguous_tool_use_ids
                    and self.tool_names_by_id.get(tuid) == "mcp__superbrain__prepare_task"
                    and not block.get("is_error")
                    and _is_valid_prepare_task_tool_result(block.get("content"))
                ):
                    self.saw_prepare = True
                    return True
        return False


def _parse_claude_stream_json(stdout_text: str) -> dict[str, Any]:
    """Extract tool calls, tool results, and final assistant result from Claude stream-json."""
    tool_uses: list[dict[str, Any]] = []
    tool_results: list[dict[str, Any]] = []
    final_result = ""
    session_id = ""
    for raw in stdout_text.split("\n"):
        parsed = _extract_claude_stream_event_fields(raw)
        if parsed is None:
            continue
        if parsed["session_id"] and not session_id:
            session_id = str(parsed["session_id"])
        if parsed["final_result"] is not None:
            final_result = str(parsed["final_result"])
        for tu in parsed["tool_uses"]:
            tool_uses.append({"id": tu.get("id"), "name": tu.get("name"), "input": tu.get("input")})
        for tr in parsed["tool_results"]:
            tool_results.append(
                {"tool_use_id": tr.get("tool_use_id"), "is_error": tr.get("is_error")}
            )
    return {
        "session_id": session_id,
        "tool_uses": tool_uses,
        "tool_results": tool_results,
        "final_result": final_result,
    }


def _parse_codex_jsonl(stdout_text: str) -> dict[str, Any]:
    """Extract MCP tool calls, command executions, and final message from Codex --json."""
    mcp_calls: list[dict[str, Any]] = []
    command_executions: list[dict[str, Any]] = []
    agent_messages: list[str] = []
    thread_id = ""
    for raw in stdout_text.split("\n"):
        raw_s = raw.strip()
        if not raw_s:
            continue
        try:
            evt = json.loads(raw_s)
        except ValueError:
            continue
        if not isinstance(evt, dict):
            continue
        if evt.get("type") == "thread.started" and isinstance(evt.get("thread_id"), str):
            thread_id = evt["thread_id"]
        if evt.get("type") == "item.completed" and isinstance(evt.get("item"), dict):
            item = evt["item"]
            if item.get("type") == "mcp_tool_call":
                mcp_calls.append(
                    {
                        "server": item.get("server"),
                        "tool": item.get("tool"),
                        "status": item.get("status"),
                        "arguments": item.get("arguments"),
                        "result": item.get("result"),
                        "error": item.get("error"),
                    }
                )
            elif item.get("type") == "command_execution":
                command_executions.append(
                    {
                        "command": item.get("command"),
                        "status": item.get("status"),
                        "exit_code": item.get("exit_code"),
                    }
                )
            elif item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                agent_messages.append(item["text"])
    return {
        "thread_id": thread_id,
        "mcp_calls": mcp_calls,
        "command_executions": command_executions,
        "agent_messages": agent_messages,
    }


def extract_codex_mcp_tool_payload(call: Mapping[str, Any]) -> dict[str, Any] | None:
    """Extract parsed JSON payload from a non-error Codex ``mcp_tool_call`` result."""
    if call.get("error") is not None:
        return None
    status = call.get("status")
    if status is not None and status != "completed":
        return None
    res = call.get("result")
    if isinstance(res, Mapping):
        if res.get("isError") is True or res.get("is_error") is True:
            return None
        if "ok" in res:
            return dict(res)
        sc = res.get("structured_content")
        if isinstance(sc, Mapping):
            return dict(sc)
        content = res.get("content")
        if isinstance(content, list):
            for chunk in content:
                if isinstance(chunk, Mapping) and isinstance(chunk.get("text"), str):
                    try:
                        loaded = json.loads(chunk["text"])
                    except ValueError:
                        continue
                    if isinstance(loaded, Mapping):
                        return dict(loaded)
    if isinstance(res, str):
        try:
            loaded = json.loads(res)
        except ValueError:
            return None
        if isinstance(loaded, Mapping):
            return dict(loaded)
    return None


def _build_claude_mcp_cmd(
    *,
    work_dir: Path,
    prefix: str,
    profile_path: Path,
    python_exe: Path,
    repo_root: Path,
    prompt: str,
    claude_env: Mapping[str, str],
) -> list[str]:
    """Create isolated Claude Code settings + MCP config and command argv."""
    claude_exe = find_host_executable("claude")
    if claude_exe is None:
        raise RuntimeError("claude executable unavailable")
    cfg_dir = work_dir / f"{prefix}_{uuid.uuid4().hex[:8]}"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    settings_path = cfg_dir / "settings.json"
    settings_path.write_bytes(canonical_json({"env": dict(claude_env)}))
    mcp_cfg = cfg_dir / "mcp.json"
    mcp_cfg.write_bytes(
        canonical_json(
            {
                "mcpServers": {
                    "superbrain": {
                        "command": str(python_exe),
                        "args": ["-m", "superbrain.composition.shim_entry", "--profile", str(profile_path)],
                        "env": {"PYTHONPATH": str(repo_root / "src")},
                    }
                }
            }
        )
    )
    return [
        str(claude_exe),
        "--settings",
        str(settings_path),
        "--setting-sources",
        "",
        "--strict-mcp-config",
        "--mcp-config",
        str(mcp_cfg),
        "--disable-slash-commands",
        "--no-session-persistence",
        "--permission-mode",
        "bypassPermissions",
        "--tools",
        "Bash,Read,Edit,Write",
        "--output-format",
        "stream-json",
        "--verbose",
        "-p",
        prompt,
    ]


def run_claude_mcp_task(
    *,
    work_dir: Path,
    repo_dir: Path,
    profile_path: Path,
    python_exe: Path,
    repo_root: Path,
    prompt: str,
    claude_env: Mapping[str, str],
    timeout_s: float = 180.0,
) -> dict[str, Any]:
    """Execute real ``claude.EXE`` connected to ``shim_entry`` on ``repo_dir``."""
    cmd = _build_claude_mcp_cmd(
        work_dir=work_dir,
        prefix="claude_run",
        profile_path=profile_path,
        python_exe=python_exe,
        repo_root=repo_root,
        prompt=prompt,
        claude_env=claude_env,
    )
    proc = subprocess.run(
        cmd,
        cwd=str(repo_dir),
        env=_claude_child_env(),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        check=False,
    )
    parsed = _parse_claude_stream_json(proc.stdout)
    return {
        "returncode": proc.returncode,
        "parsed": parsed,
        "stderr_tail": proc.stderr[-500:] if proc.stderr else "",
    }


_ALLOWED_CLAUDE_DIAG_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "Bash",
        "Read",
        "Edit",
        "Write",
        "mcp__superbrain__prepare_task",
        "mcp__superbrain__record_outcome",
        "mcp__superbrain__get_artifact",
    }
)


def _terminate_if_alive(proc: subprocess.Popen[Any]) -> bool:
    """Dispatch kill when child appears alive (dispatch outcome only; POSIX zombies need post-wait check)."""
    if proc.poll() is not None:
        return False
    sigkill = cast(int | None, getattr(signal, "SIGKILL", None))
    try:
        if os.name != "nt" and isinstance(proc, subprocess.Popen) and sigkill is not None:
            # On POSIX, call os.kill directly so ProcessLookupError isn't masked by Popen.send_signal;
            # assumes single-owner reaping (no competing reaper/PID reuse or external SIGKILL).
            os.kill(proc.pid, sigkill)
        else:
            proc.kill()
    except ProcessLookupError:
        return False
    except OSError:
        if proc.poll() is not None:
            return False
        raise
    if proc.returncode is not None:
        return False
    return True


def _killed_by_signal_or_win32(proc: subprocess.Popen[Any], rc: int) -> bool:
    """Reject POSIX natural zombie exit (``rc != -SIGKILL``); assumes no competing external SIGKILL."""
    sigkill = cast(int | None, getattr(signal, "SIGKILL", None))
    if os.name != "nt" and isinstance(proc, subprocess.Popen) and sigkill is not None:
        return rc == -sigkill
    return True



class KillTracker(Protocol):
    """Watches a host stream and decides when the driver kills the host."""

    @property
    def saw_prepare(self) -> bool: ...

    def observe_line(self, raw_line: str) -> bool: ...


def _start_contained_host(cmd: Sequence[str], *, cwd: Path) -> tuple[subprocess.Popen[str], list[int | None]]:
    """Start a host whose whole process tree can be ended: a Win32 kill-job, or a session of its own on POSIX."""
    job: list[int | None] = [None]
    windows = os.name == "nt"
    # On Windows the host starts suspended, so it cannot start a child before it is inside the job.
    proc = subprocess.Popen(
        list(cmd),
        cwd=str(cwd),
        env=_claude_child_env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
        errors="replace",
        creationflags=WIN32_CREATE_SUSPENDED if windows else 0,
        start_new_session=not windows,
    )
    if windows:
        try:
            win32_assign_kill_job(int(cast(Any, proc)._handle), job_slot=job)
            if job[0] is None or not win32_resume_process(proc.pid):
                raise RuntimeError("claude.EXE could not be started inside a kill-on-close job")
        except BaseException:
            _end_host_tree(proc, job)
            raise
    return proc, job


def _end_host_tree(proc: subprocess.Popen[str], job: list[int | None]) -> None:
    """End the host and what it started; safe to call when all of it is already gone.

    On Windows the job holds every descendant. On POSIX a child that moved to a session of its own is not reached.
    """
    if os.name == "nt":
        try:
            if job[0] is not None:
                win32_close_job(job[0], terminate=True, job_slot=job)
        finally:
            with contextlib.suppress(OSError):
                proc.kill()
    else:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            cast(Any, os).killpg(proc.pid, cast(Any, signal).SIGKILL)
    proc.wait(timeout=10)


def _read_until_kill(
    proc: subprocess.Popen[str], tracker: KillTracker, deadline: float
) -> tuple[list[str], bool, int | None]:
    """Feed the stream to ``tracker``; kill on its signal. Returns lines, killed while alive, exit code of that kill.

    A thread reads the pipe, so neither a silent host nor a child that keeps the pipe open can hold this past
    ``deadline``. Reaching the deadline or the end of the stream is never the planned kill.
    """
    stdout = proc.stdout
    assert stdout is not None
    incoming: queue.Queue[str | None] = queue.Queue()

    def _pump() -> None:
        with contextlib.suppress(OSError, ValueError):
            for line in stdout:
                incoming.put(line)
        incoming.put(None)

    threading.Thread(target=_pump, name="m2-host-stdout", daemon=True).start()
    lines: list[str] = []
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            line = incoming.get(timeout=remaining)
        except queue.Empty:
            break
        if line is None:
            break
        lines.append(line)
        if tracker.observe_line(line):
            if not _terminate_if_alive(proc):
                break
            rc_kill = proc.wait(timeout=10)
            return lines, _killed_by_signal_or_win32(proc, rc_kill), rc_kill
    return lines, False, None


def run_claude_kill_mid_task(
    *,
    work_dir: Path,
    repo_dir: Path,
    profile_path: Path,
    python_exe: Path,
    repo_root: Path,
    prompt: str,
    claude_env: Mapping[str, str],
    timeout_s: float = 90.0,
    tracker: KillTracker | None = None,
) -> dict[str, Any]:
    """Start real ``claude.EXE`` with MCP and kill it mid-task when ``tracker`` says so (default: after prepare)."""
    cmd = _build_claude_mcp_cmd(
        work_dir=work_dir,
        prefix="claude_kill",
        profile_path=profile_path,
        python_exe=python_exe,
        repo_root=repo_root,
        prompt=prompt,
        claude_env=claude_env,
    )
    if tracker is None:
        tracker = ClaudePrepareKillTracker()
    proc, job = _start_contained_host(cmd, cwd=repo_dir)
    try:
        lines, killed_while_alive, reaped_rc = _read_until_kill(proc, tracker, time.monotonic() + timeout_s)
    finally:
        _end_host_tree(proc, job)
    if not killed_while_alive:
        rc_fail = reaped_rc if reaped_rc is not None else proc.returncode
        diag = _parse_claude_stream_json("\n".join(lines))
        raw_uses = cast(list[dict[str, Any]], diag.get("tool_uses", []))
        raw_results = cast(list[dict[str, Any]], diag.get("tool_results", []))
        allowed_tool_names = sorted(
            {
                name
                for u in raw_uses
                for name in (u.get("name"),)
                if isinstance(name, str) and name in _ALLOWED_CLAUDE_DIAG_TOOL_NAMES
            }
        )
        unknown_tool_count = sum(
            1
            for u in raw_uses
            if not (isinstance(u.get("name"), str) and u.get("name") in _ALLOWED_CLAUDE_DIAG_TOOL_NAMES)
        )
        err_results = sum(1 for r in raw_results if r.get("is_error"))
        raise RuntimeError(
            f"claude.EXE did not reach the planned kill point while alive before timeout/exit "
            f"(prepared={tracker.saw_prepare}) "
            f"(rc={rc_fail} events={len(lines)} "
            f"tool_use_count={len(raw_uses)} tool_names={allowed_tool_names} "
            f"unknown_tool_count={unknown_tool_count} "
            f"tool_result_count={len(raw_results)} tool_result_error_count={err_results})"
        )
    parsed_stream = _parse_claude_stream_json("\n".join(lines))
    claude_session_id = str(parsed_stream.get("session_id") or "").strip()
    if not claude_session_id:
        raise RuntimeError("killed claude.EXE stream-json did not contain non-empty session_id")
    return {
        "os_pid": proc.pid,
        "killed_mid_task": True,
        "killed_while_alive": killed_while_alive,
        "saw_prepare_before_kill": tracker.saw_prepare,
        "returncode": reaped_rc,
        "captured_events_count": len(lines),
        "claude_session_id": claude_session_id,
        "pre_kill_tool_names": [str(u.get("name")) for u in parsed_stream.get("tool_uses", [])],
    }


def run_codex_mcp_task(
    *,
    repo_dir: Path,
    profile_path: Path | None,
    python_exe: Path,
    repo_root: Path,
    prompt: str,
    timeout_s: float = 120.0,
) -> dict[str, Any]:
    """Execute real ``codex.EXE exec`` connected to ``shim_entry`` (or without MCP for local control)."""
    codex_exe = find_host_executable("codex")
    if codex_exe is None:
        raise RuntimeError("codex executable unavailable")
    cmd: list[str] = [
        str(codex_exe),
        "exec",
        "--dangerously-bypass-approvals-and-sandbox",
        "--ephemeral",
        "--ignore-user-config",
        "--ignore-rules",
        "--skip-git-repo-check",
        "-c",
        'approval_policy="never"',
    ]
    if profile_path is not None:
        shim_args = ["-m", "superbrain.composition.shim_entry", "--profile", str(profile_path)]
        cmd.extend(
            [
                "-c",
                f"mcp_servers.superbrain.command={json.dumps(str(python_exe))}",
                "-c",
                f"mcp_servers.superbrain.args={json.dumps(shim_args)}",
                "-c",
                f"mcp_servers.superbrain.env.PYTHONPATH={json.dumps(str(repo_root / 'src'))}",
            ]
        )
    cmd.extend(["-C", str(repo_dir), "--json", prompt])
    proc = subprocess.run(
        cmd,
        cwd=str(repo_dir),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        check=False,
    )
    return {
        "returncode": proc.returncode,
        "parsed": _parse_codex_jsonl(proc.stdout),
        "stderr_tail": proc.stderr[-500:] if proc.stderr else "",
    }


@contextlib.contextmanager
def live_m2_daemon(
    *,
    cfg: DaemonConfig,
    adapters: OsAdapters,
    clock: Clock,
    mono: Any,
    hooks: Any = None,
) -> Iterator[Ready]:
    """Run ``daemon_entry.serve`` on a background thread and stop cleanly on exit."""
    import superbrain.composition.daemon_entry as daemon_entry

    ready_evt = threading.Event()
    stop_evt = threading.Event()
    box: dict[str, Any] = {}
    exits: list[int] = []

    def _on_ready(ready: Ready, loop: Any) -> None:
        box["ready"] = ready
        box["loop"] = loop
        ready_evt.set()

    thr = threading.Thread(
        target=lambda: exits.append(
            daemon_entry.serve(
                cfg,
                os_=adapters,
                clock=clock,
                monotonic_clock=mono,
                stop_event=stop_evt,
                shutdown_grace_s=2.0,
                on_ready=_on_ready,
                hooks=hooks,
            )
        ),
        name="m2-live-daemon",
        daemon=True,
    )
    thr.start()
    try:
        if not ready_evt.wait(timeout=20.0):
            raise RuntimeError(f"daemon failed to start: exits={exits}")
        yield cast(Ready, box["ready"])
    finally:
        stop_evt.set()
        thr.join(timeout=10.0)
        if exits != [0]:
            raise RuntimeError(f"daemon exited uncleanly: {exits}")


_REAL_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_SYNTHETIC_CHECK_MARKERS: tuple[str, ...] = ("check_x.py", "check_y.py")


class NativeTaskSpecError(ValueError):
    """Raised when native real-checkout spec, checkout admission, or baseline validation fails."""


@dataclass(frozen=True)
class NativeRealTaskSpec:
    """Owner-approved specification binding two real git checkouts and tasks for native M2."""

    repo_x_dir: Path
    repo_y_dir: Path
    repo_x_label: str = "Super-brain2"
    repo_y_label: str = "shared-agent-brain"
    task_x_description: str = (
        "Inspect pyproject.toml, uv.lock, git HEAD, and tracked src Python modules, "
        "and record ground-truth repo metadata."
    )
    task_y_description: str = (
        "Inspect pyproject.toml, uv.lock, git HEAD, and tracked src Python modules, "
        "and record ground-truth repo metadata."
    )
    artifact_rel_path: str = ".m2_task_report.json"
    kill_read_target_rel_path: str = "pyproject.toml"


def _stat_phys_id(path: Path, os_: Any | None = None) -> Any:
    """Resolve physical object identity via ``os_.physical`` (or fallback adapter)."""
    phys_port = getattr(os_, "physical", None) or getattr(os_, "fs", None)
    if phys_port is not None and hasattr(phys_port, "stat_physical_identity"):
        return phys_port.stat_physical_identity(path)
    return _fallback_stat_physical_identity(path)


def _is_symlink_or_reparse(path: Path, os_: Any | None = None) -> bool:
    """Return True if ``path`` is a symlink, Win32 reparse point, or link reported by physical stat."""
    if path.is_symlink():
        return True
    try:
        st = path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    if isinstance(attrs, int) and bool(reparse_flag and (attrs & reparse_flag)):
        return True
    try:
        phys = _stat_phys_id(path, os_)
    except OSError:
        return True
    if phys is not None and bool(getattr(phys, "is_link", False)):
        return True
    return False


def _validate_safe_rel_path(rel_path: str, *, field_name: str) -> Path:
    """Validate a clean relative path under a repository without traversal or drive prefixes."""
    if not isinstance(rel_path, str) or not rel_path.strip() or "\x00" in rel_path:
        raise NativeTaskSpecError(f"{field_name} must be a non-empty relative path string")
    if rel_path != rel_path.strip():
        raise NativeTaskSpecError(f"{field_name} must not have leading or trailing whitespace")
    if ":" in rel_path or rel_path.startswith(("/", "\\")):
        raise NativeTaskSpecError(f"{field_name} must be strictly relative without drive or root prefix")
    norm = rel_path.replace("\\", "/")
    parts = [p for p in norm.split("/")]
    if not parts or any(p in ("", ".", "..") for p in parts):
        raise NativeTaskSpecError(f"{field_name} contains unsafe path traversal or empty segments")
    rel = Path(*parts)
    if rel.is_absolute():
        raise NativeTaskSpecError(f"{field_name} must be relative")
    return rel


def stat_root_identity_token(repo_dir: Path, os_: Any) -> str:
    """Return non-following physical directory identity token for ``repo_dir``."""
    try:
        if not repo_dir.exists() or not repo_dir.is_dir() or _is_symlink_or_reparse(repo_dir, os_=os_):
            raise NativeTaskSpecError("repository root missing, non-directory, or link/reparse")
        phys = _stat_phys_id(repo_dir, os_)
    except NativeTaskSpecError:
        raise
    except (OSError, RuntimeError) as exc:
        raise NativeTaskSpecError("repository root physical stat failed") from exc
    if phys is None or bool(getattr(phys, "is_link", False)) or not bool(getattr(phys, "is_dir", False)):
        raise NativeTaskSpecError("repository root invalid physical identity")
    return str(phys.token())


def _resolve_repo_relative_path(
    repo_dir: Path,
    rel_path: str,
    *,
    field_name: str,
    os_: Any | None = None,
    expected_root_identity: str | None = None,
) -> tuple[Path, Path]:
    """Validate ``repo_dir`` and ``rel_path``, ensuring no root swap, symlink, reparse, or hardlink escape."""
    try:
        if not repo_dir.exists() or not repo_dir.is_dir() or _is_symlink_or_reparse(repo_dir, os_=os_):
            raise NativeTaskSpecError(f"repository directory missing, non-directory, or link/reparse: {field_name}")
        if expected_root_identity is not None and os_ is not None:
            if stat_root_identity_token(repo_dir, os_) != expected_root_identity:
                raise NativeTaskSpecError(f"repository root physical identity changed: {field_name}")
        resolved_repo = repo_dir.resolve(strict=True)
        if expected_root_identity is not None and os_ is not None:
            if stat_root_identity_token(resolved_repo, os_) != expected_root_identity:
                raise NativeTaskSpecError(f"resolved repository root physical identity mismatch: {field_name}")
        rel = _validate_safe_rel_path(rel_path, field_name=field_name)
        cur = resolved_repo
        for part in rel.parts[:-1]:
            cur = cur / part
            if _is_symlink_or_reparse(cur, os_=os_):
                raise NativeTaskSpecError(f"{field_name} traverses symlink or reparse directory")
            if cur.exists():
                if not cur.is_dir():
                    raise NativeTaskSpecError(f"{field_name} parent component is not a directory")
                resolved_cur = cur.resolve(strict=True)
                if resolved_cur != resolved_repo and not resolved_cur.is_relative_to(resolved_repo):
                    raise NativeTaskSpecError(f"{field_name} escapes repository root")
        target = resolved_repo / rel
        if _is_symlink_or_reparse(target, os_=os_):
            raise NativeTaskSpecError(f"{field_name} target must not be a symlink or reparse point")
        if target.exists():
            st = target.lstat()
            if st.st_nlink > 1:
                raise NativeTaskSpecError(f"{field_name} target must not be hard-linked (st_nlink={st.st_nlink})")
        resolved_parent = target.parent.resolve(strict=False)
        if resolved_parent != resolved_repo and not resolved_parent.is_relative_to(resolved_repo):
            raise NativeTaskSpecError(f"{field_name} escapes repository root")
        return resolved_repo, target
    except NativeTaskSpecError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise NativeTaskSpecError(f"{field_name} path resolution failed: {type(exc).__name__}") from exc


def _clean_git_env() -> dict[str, str]:
    """Build sanitized env stripping inherited ``GIT_*`` overrides that could redirect git."""
    keep_git_vars = {"GIT_EXEC_PATH", "GIT_PYTHON_GIT_EXECUTABLE"}
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith("GIT_") or k.upper() in keep_git_vars
    }
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def _git_output(repo_dir: Path, *args: str) -> str:
    """Run ``git -C <repo_dir>`` cleanly with stripped ``GIT_*`` env and return stdout."""
    res = subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        check=True,
        capture_output=True,
        text=True,
        env=_clean_git_env(),
    )
    return res.stdout.rstrip("\r\n")


def _git_output_bytes(repo_dir: Path, *args: str) -> bytes:
    """Run ``git -C <repo_dir>`` cleanly with stripped ``GIT_*`` env and return raw bytes."""
    res = subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        check=True,
        capture_output=True,
        env=_clean_git_env(),
    )
    return res.stdout


def _parse_porcelain_z(raw: bytes) -> list[tuple[str, str, str | None]]:
    """Parse ``git status --porcelain=v1 -z`` records preserving both paths on rename/copy."""
    if not raw:
        return []
    tokens = raw.split(b"\x00")
    entries: list[tuple[str, str, str | None]] = []
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        idx += 1
        if not tok:
            continue
        rec = tok.decode("utf-8", errors="strict")
        if len(rec) < 4 or rec[2] != " ":
            raise NativeTaskSpecError("malformed git status -z porcelain record")
        xy = rec[:2]
        path1 = rec[3:].replace("\\", "/")
        path2: str | None = None
        if "R" in xy or "C" in xy:
            if idx >= len(tokens) or not tokens[idx]:
                raise NativeTaskSpecError("missing source path in git status -z rename/copy record")
            path2 = tokens[idx].decode("utf-8", errors="strict").replace("\\", "/")
            idx += 1
        entries.append((xy, path1, path2))
    return entries


_HARNESS_RELEVANT_BASE_PATHS: tuple[str, ...] = (
    ".mcp.json",
    "CLAUDE.md",
    ".claude/settings.local.json",
    "AGENTS.md",
    ".codex/config.toml",
    ".codex/hooks.json",
    "pyproject.toml",
    "uv.lock",
    "graphify-out/cache/last_query_stamp",
)


def _compute_repo_ground_truth(resolved_repo: Path) -> dict[str, Any]:
    """Compute independent repository ground truth from non-shallow git, pyproject.toml, and uv.lock."""
    try:
        if _git_output(resolved_repo, "rev-parse", "--is-inside-work-tree").strip() != "true":
            raise NativeTaskSpecError("directory is not a git work tree")
        toplevel = Path(_git_output(resolved_repo, "rev-parse", "--show-toplevel").strip()).resolve(strict=True)
        if toplevel != resolved_repo:
            raise NativeTaskSpecError("repo_dir must be exact git repository root (not a subdirectory)")
        if _git_output(resolved_repo, "rev-parse", "--is-shallow-repository").strip() != "false":
            raise NativeTaskSpecError("git repository must not be a shallow clone")
        raw_git_dir = Path(_git_output(resolved_repo, "rev-parse", "--git-dir").strip())
        git_dir_path = raw_git_dir if raw_git_dir.is_absolute() else (resolved_repo / raw_git_dir)
        if (git_dir_path / "shallow").exists():
            raise NativeTaskSpecError("git repository contains shallow boundary file")
        head_sha = _git_output(resolved_repo, "rev-parse", "HEAD").strip()
        if not _REAL_HEX40_RE.fullmatch(head_sha):
            raise NativeTaskSpecError(f"invalid git HEAD sha: {head_sha!r}")
        tree_sha = _git_output(resolved_repo, "rev-parse", "HEAD^{tree}").strip()
        if not _REAL_HEX40_RE.fullmatch(tree_sha):
            raise NativeTaskSpecError(f"invalid git HEAD tree sha: {tree_sha!r}")
        roots = [
            ln.strip()
            for ln in _git_output(resolved_repo, "rev-list", "--max-parents=0", "HEAD").splitlines()
            if ln.strip()
        ]
        if not roots or not all(_REAL_HEX40_RE.fullmatch(r) for r in roots):
            raise NativeTaskSpecError("git repository has missing or invalid root commits")

        pyproject_path = resolved_repo / "pyproject.toml"
        uv_lock_path = resolved_repo / "uv.lock"
        for req_p, req_lbl in ((pyproject_path, "pyproject.toml"), (uv_lock_path, "uv.lock")):
            if not req_p.is_file() or _is_symlink_or_reparse(req_p) or req_p.lstat().st_nlink > 1:
                raise NativeTaskSpecError(f"{req_lbl} missing, link/reparse, or hard-linked")

        parsed_toml = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
        project_tbl = parsed_toml.get("project")
        if not isinstance(project_tbl, Mapping):
            raise NativeTaskSpecError("pyproject.toml missing [project] table")
        proj_name = project_tbl.get("name")
        req_py = project_tbl.get("requires-python")
        if not isinstance(proj_name, str) or not proj_name.strip():
            raise NativeTaskSpecError("pyproject.toml missing non-empty [project].name")
        if not isinstance(req_py, str) or not req_py.strip():
            raise NativeTaskSpecError("pyproject.toml missing non-empty [project].requires-python")

        raw_src = _git_output_bytes(resolved_repo, "ls-files", "-z", "--", "src/*.py", "src/**/*.py")
        tracked_src = sorted(
            {
                tok.decode("utf-8", errors="strict")
                for tok in raw_src.split(b"\x00")
                if tok
            }
        )
        uv_lock_sha = digest_bytes(uv_lock_path.read_bytes())
    except NativeTaskSpecError:
        raise
    except (
        OSError,
        RuntimeError,
        tomllib.TOMLDecodeError,
        UnicodeDecodeError,
        ValueError,
        subprocess.CalledProcessError,
    ) as exc:
        raise NativeTaskSpecError(f"ground truth computation failed: {type(exc).__name__}") from exc
    return {
        "resolved_repo": resolved_repo,
        "git_head": head_sha,
        "git_tree": tree_sha,
        "root_commits": roots,
        "project_name": proj_name.strip(),
        "requires_python": req_py.strip(),
        "uv_lock_sha256": uv_lock_sha,
        "tracked_src_py_count": len(tracked_src),
    }


def _find_ignored_harness_paths(
    resolved_repo: Path,
    *,
    extra_paths: Sequence[str] = (),
    exclude_paths: AbstractSet[str] = frozenset(),
) -> list[str]:
    """Detect untracked ignored/excluded files at harness paths or Python files even under ignored dirs."""
    check_paths = [
        p
        for p in dict.fromkeys([*_HARNESS_RELEVANT_BASE_PATHS, *extra_paths])
        if p.replace("\\", "/") not in exclude_paths
    ]
    hits: list[str] = []
    if check_paths:
        ign_raw = _git_output_bytes(
            resolved_repo,
            "-c",
            "core.excludesfile=",
            "ls-files",
            "-z",
            "-o",
            "-i",
            "--exclude-standard",
            "--",
            *check_paths,
        )
        for tok in ign_raw.split(b"\x00"):
            if not tok:
                continue
            rel = tok.decode("utf-8", errors="strict").replace("\\", "/")
            if rel not in exclude_paths:
                hits.append(rel)
    if (resolved_repo / "src").exists():
        src_ign_raw = _git_output_bytes(
            resolved_repo,
            "-c",
            "core.excludesfile=",
            "ls-files",
            "-z",
            "-o",
            "-i",
            "--exclude-standard",
            "--",
            "src",
        )
        for tok in src_ign_raw.split(b"\x00"):
            if not tok:
                continue
            rel = tok.decode("utf-8", errors="strict").replace("\\", "/")
            if rel.endswith(".py") and "/__pycache__/" not in f"/{rel}/" and rel not in exclude_paths:
                hits.append(rel)
    return hits


def _check_submodule_cleanliness(
    resolved_repo: Path,
    *,
    role: str,
    extra_harness_paths: Sequence[str] = (),
) -> None:
    """Check initialized gitlink submodules for dirty trees, hidden index flags, or ignored Python/harness files."""
    stage_raw = _git_output_bytes(resolved_repo, "ls-files", "-z", "--stage")
    for tok in stage_raw.split(b"\x00"):
        if not tok:
            continue
        rec = tok.decode("utf-8", errors="strict")
        if rec.startswith("160000 "):
            parts = rec.split("\t", 1)
            if len(parts) != 2:
                continue
            sub_dir = resolved_repo / parts[1]
            if not sub_dir.exists() or not (sub_dir / ".git").exists():
                continue
            sub_entries = _parse_porcelain_z(
                _git_output_bytes(
                    sub_dir,
                    "-c",
                    "core.fsmonitor=false",
                    "-c",
                    "core.untrackedCache=false",
                    "-c",
                    "status.showUntrackedFiles=all",
                    "-c",
                    "status.ignoreSubmodules=none",
                    "-c",
                    "diff.ignoreSubmodules=none",
                    "-c",
                    "core.excludesfile=",
                    "status",
                    "--porcelain=v1",
                    "-z",
                    "-uall",
                    "--ignore-submodules=none",
                )
            )
            if sub_entries:
                raise NativeTaskSpecError(f"{role} has dirty submodule")
            for lv in _git_output(sub_dir, "ls-files", "-v").splitlines():
                if lv and not lv.startswith("H "):
                    raise NativeTaskSpecError(f"{role} has hidden index flag in submodule")
            sub_ignored = _find_ignored_harness_paths(sub_dir, extra_paths=extra_harness_paths)
            if sub_ignored:
                raise NativeTaskSpecError(f"{role} submodule has ignored/excluded harness or Python files")
            _check_submodule_cleanliness(sub_dir, role=role, extra_harness_paths=extra_harness_paths)


def _check_clean_git_tree_strict(
    resolved_repo: Path,
    *,
    role: str,
    extra_harness_paths: Sequence[str] = (),
    expected_head: str | None = None,
    expected_tree: str | None = None,
    expected_root_identity: str | None = None,
    os_: Any | None = None,
) -> None:
    """Enforce clean status, root identity, zero hidden flags/ignores, and baseline HEAD/tree equality."""
    try:
        if expected_root_identity is not None and os_ is not None:
            if stat_root_identity_token(resolved_repo, os_) != expected_root_identity:
                raise NativeTaskSpecError(f"{role} physical root identity drifted")
        porcelain_entries = _parse_porcelain_z(
            _git_output_bytes(
                resolved_repo,
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.untrackedCache=false",
                "-c",
                "status.showUntrackedFiles=all",
                "-c",
                "status.ignoreSubmodules=none",
                "-c",
                "diff.ignoreSubmodules=none",
                "-c",
                "core.excludesfile=",
                "status",
                "--porcelain=v1",
                "-z",
                "-uall",
                "--ignore-submodules=none",
            )
        )
        if porcelain_entries:
            raise NativeTaskSpecError(f"{role} must have a clean git working tree")
        for line in _git_output(resolved_repo, "ls-files", "-v").splitlines():
            if line and not line.startswith("H "):
                raise NativeTaskSpecError(f"{role} has hidden git index flag (e.g. skip-worktree or assume-unchanged)")
        _check_submodule_cleanliness(resolved_repo, role=role, extra_harness_paths=extra_harness_paths)
        ignored_hits = _find_ignored_harness_paths(resolved_repo, extra_paths=extra_harness_paths)
        if ignored_hits:
            raise NativeTaskSpecError(f"{role} has ignored/excluded files at harness-relevant paths")
        if expected_head is not None:
            cur_head = _git_output(resolved_repo, "rev-parse", "HEAD").strip()
            if cur_head != expected_head:
                raise NativeTaskSpecError(f"{role} git HEAD drifted from approved baseline")
            diff_raw = _git_output_bytes(
                resolved_repo, "-c", "diff.ignoreSubmodules=none", "diff", "--name-only", "-z",
                "--ignore-submodules=none", expected_head,
            )
            if diff_raw:
                raise NativeTaskSpecError(f"{role} checkout differs from baseline commit")
        if expected_tree is not None:
            cur_tree = _git_output(resolved_repo, "rev-parse", "HEAD^{tree}").strip()
            if cur_tree != expected_tree:
                raise NativeTaskSpecError(f"{role} git tree drifted from approved baseline")
    except NativeTaskSpecError:
        raise
    except (OSError, RuntimeError, UnicodeDecodeError, ValueError, subprocess.CalledProcessError) as exc:
        raise NativeTaskSpecError(f"{role} git tree verification failed: {type(exc).__name__}") from exc


def verify_repo_baseline_pinned(
    repo_dir: Path,
    *,
    role: str,
    expected_head: str | None = None,
    expected_tree: str | None = None,
    expected_root_identity: str | None = None,
    os_: Any | None = None,
) -> None:
    """Re-verify root physical identity, ``HEAD``, and ``HEAD^{tree}`` right before a cleanup mutation."""
    try:
        if expected_root_identity is not None and os_ is not None:
            if stat_root_identity_token(repo_dir, os_) != expected_root_identity:
                raise NativeTaskSpecError(f"{role} root physical identity drifted before mutation")
        resolved_repo = repo_dir.resolve(strict=True)
        if expected_root_identity is not None and os_ is not None:
            if stat_root_identity_token(resolved_repo, os_) != expected_root_identity:
                raise NativeTaskSpecError(f"{role} resolved root identity drifted before mutation")
        if expected_head is not None and _git_output(resolved_repo, "rev-parse", "HEAD").strip() != expected_head:
            raise NativeTaskSpecError(f"{role} git HEAD drifted before mutation")
        if (
            expected_tree is not None
            and _git_output(resolved_repo, "rev-parse", "HEAD^{tree}").strip() != expected_tree
        ):
            raise NativeTaskSpecError(f"{role} git tree drifted before mutation")
    except NativeTaskSpecError:
        raise
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        raise NativeTaskSpecError(f"{role} baseline re-check failed: {type(exc).__name__}") from exc


def verify_pre_cleanup_checkout_state(
    repo_dir: Path,
    *,
    role: str,
    expected_head: str,
    expected_tree: str,
    expected_root_identity: str | None,
    os_: Any,
    allowed_rels: AbstractSet[str],
) -> None:
    """Verify physical root, baseline HEAD/tree, and that only run-owned paths changed BEFORE mutating disk."""
    try:
        if not repo_dir.exists() or not repo_dir.is_dir() or _is_symlink_or_reparse(repo_dir, os_=os_):
            raise NativeTaskSpecError(f"{role} missing or symlink/reparse before cleanup")
        if expected_root_identity is not None and stat_root_identity_token(repo_dir, os_) != expected_root_identity:
            raise NativeTaskSpecError(f"{role} root physical identity changed before cleanup")
        resolved_repo = repo_dir.resolve(strict=True)
        if (
            expected_root_identity is not None
            and stat_root_identity_token(resolved_repo, os_) != expected_root_identity
        ):
            raise NativeTaskSpecError(f"{role} resolved root physical identity changed before cleanup")
        cur_head = _git_output(resolved_repo, "rev-parse", "HEAD").strip()
        if cur_head != expected_head:
            raise NativeTaskSpecError(f"{role} git HEAD drifted before cleanup")
        cur_tree = _git_output(resolved_repo, "rev-parse", "HEAD^{tree}").strip()
        if cur_tree != expected_tree:
            raise NativeTaskSpecError(f"{role} git tree drifted before cleanup")
        porcelain_entries = _parse_porcelain_z(
            _git_output_bytes(
                resolved_repo,
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.untrackedCache=false",
                "-c",
                "status.showUntrackedFiles=all",
                "-c",
                "status.ignoreSubmodules=none",
                "-c",
                "diff.ignoreSubmodules=none",
                "-c",
                "core.excludesfile=",
                "status",
                "--porcelain=v1",
                "-z",
                "-uall",
                "--ignore-submodules=none",
            )
        )
        for xy, p1, p2 in porcelain_entries:
            if "R" in xy or "C" in xy:
                raise NativeTaskSpecError(f"{role} unauthorized rename/copy before cleanup: {p1}")
            if p1 not in allowed_rels or (p2 is not None and p2 not in allowed_rels):
                raise NativeTaskSpecError(f"{role} unauthorized dirty path before cleanup: {p1}")
        for lv in _git_output(resolved_repo, "ls-files", "-v").splitlines():
            if lv and not lv.startswith("H "):
                raise NativeTaskSpecError(f"{role} hidden git index flag before cleanup")
        _check_submodule_cleanliness(resolved_repo, role=role, extra_harness_paths=tuple(allowed_rels))
        ign_hits = _find_ignored_harness_paths(
            resolved_repo,
            extra_paths=tuple(allowed_rels),
            exclude_paths=frozenset(allowed_rels),
        )
        if ign_hits:
            raise NativeTaskSpecError(f"{role} ignored/excluded dirty path before cleanup")
    except NativeTaskSpecError:
        raise
    except (OSError, RuntimeError, UnicodeDecodeError, ValueError, subprocess.CalledProcessError) as exc:
        raise NativeTaskSpecError(f"{role} pre-cleanup state check failed: {type(exc).__name__}") from exc


def _inspect_real_git_checkout(
    repo_dir: Path,
    *,
    role: str,
    resolved_work: Path,
    artifact_rel_path: str,
    kill_read_target_rel_path: str,
    os_: Any,
) -> dict[str, Any]:
    """Validate one real external git checkout against all F16 safety and provenance checks."""
    try:
        if not repo_dir.exists() or not repo_dir.is_dir() or _is_symlink_or_reparse(repo_dir, os_=os_):
            raise NativeTaskSpecError(f"{role} must be an existing non-symlink directory")
        resolved_repo = repo_dir.resolve(strict=True)
        if (
            resolved_repo == resolved_work
            or resolved_repo.is_relative_to(resolved_work)
            or resolved_work.is_relative_to(resolved_repo)
        ):
            raise NativeTaskSpecError(f"{role} must reside strictly outside work_dir without overlap")
        root_identity = stat_root_identity_token(resolved_repo, os_)
        truth = _compute_repo_ground_truth(resolved_repo)
        _check_clean_git_tree_strict(
            resolved_repo,
            role=role,
            extra_harness_paths=(artifact_rel_path, kill_read_target_rel_path),
            expected_root_identity=root_identity,
            os_=os_,
        )
        if int(truth["tracked_src_py_count"]) < 1:
            raise NativeTaskSpecError(f"{role} must track at least one Python file under src/")

        for marker in _SYNTHETIC_CHECK_MARKERS:
            if (resolved_repo / marker).exists() or _is_symlink_or_reparse(resolved_repo / marker, os_=os_):
                raise NativeTaskSpecError(f"{role} contains synthetic marker {marker} on disk")
            tracked_marker = _git_output(resolved_repo, "ls-files", "--", marker).strip()
            if tracked_marker:
                raise NativeTaskSpecError(f"{role} tracks synthetic marker {marker} in git index")

        for req_tracked in ("pyproject.toml", "uv.lock"):
            if not _git_output(resolved_repo, "ls-files", "--", req_tracked).strip():
                raise NativeTaskSpecError(f"{role} must track {req_tracked} in git")

        _, art_target = _resolve_repo_relative_path(
            resolved_repo, artifact_rel_path, field_name="artifact_rel_path", os_=os_,
            expected_root_identity=root_identity,
        )
        if art_target.exists() or _git_output(resolved_repo, "ls-files", "--", artifact_rel_path).strip():
            raise NativeTaskSpecError(f"{role} artifact_rel_path must not pre-exist or be git-tracked before task run")

        _, kill_target = _resolve_repo_relative_path(
            resolved_repo, kill_read_target_rel_path, field_name="kill_read_target_rel_path", os_=os_,
            expected_root_identity=root_identity,
        )
        if not kill_target.is_file():
            raise NativeTaskSpecError(f"{role} kill_read_target_rel_path does not exist as a regular file")
        if not _git_output(resolved_repo, "ls-files", "--", kill_read_target_rel_path).strip():
            raise NativeTaskSpecError(f"{role} kill_read_target_rel_path must be git-tracked")
    except NativeTaskSpecError:
        raise
    except (OSError, RuntimeError, UnicodeDecodeError, ValueError, subprocess.CalledProcessError) as exc:
        raise NativeTaskSpecError(f"{role} checkout validation failed: {type(exc).__name__}") from exc
    return truth


def load_native_real_task_spec(
    spec_path: Path,
    *,
    repo_x_override: Path | None = None,
    repo_y_override: Path | None = None,
) -> NativeRealTaskSpec:
    """Load and type-validate a ``NativeRealTaskSpec`` JSON file with optional CLI path overrides."""
    try:
        if not spec_path.exists() or _is_symlink_or_reparse(spec_path) or not spec_path.is_file():
            raise NativeTaskSpecError("task-spec file missing, non-regular, or symlink/reparse")
        raw = strict_json_loads(spec_path.read_text(encoding="utf-8"))
    except NativeTaskSpecError:
        raise
    except (OSError, UnicodeDecodeError, BrainError, ValueError, RecursionError) as exc:
        raise NativeTaskSpecError(f"failed to load task-spec: {type(exc).__name__}") from exc
    if not isinstance(raw, Mapping):
        raise NativeTaskSpecError("task-spec root must be a JSON object")

    def _req_str(key: str, default: str | None = None) -> str:
        if key in raw:
            val = raw[key]
            if not isinstance(val, str) or not val.strip():
                raise NativeTaskSpecError(f"task-spec {key} must be a non-empty string")
            return val.strip()
        if default is not None:
            return default
        raise NativeTaskSpecError(f"task-spec missing required string {key}")

    rx = repo_x_override if repo_x_override is not None else Path(_req_str("repo_x_dir"))
    ry = repo_y_override if repo_y_override is not None else Path(_req_str("repo_y_dir"))
    defaults = NativeRealTaskSpec(repo_x_dir=rx, repo_y_dir=ry)
    return NativeRealTaskSpec(
        repo_x_dir=rx,
        repo_y_dir=ry,
        repo_x_label=_req_str("repo_x_label", defaults.repo_x_label),
        repo_y_label=_req_str("repo_y_label", defaults.repo_y_label),
        task_x_description=_req_str("task_x_description", defaults.task_x_description),
        task_y_description=_req_str("task_y_description", defaults.task_y_description),
        artifact_rel_path=_req_str("artifact_rel_path", defaults.artifact_rel_path),
        kill_read_target_rel_path=_req_str("kill_read_target_rel_path", defaults.kill_read_target_rel_path),
    )


def validate_native_real_task_spec(
    spec: NativeRealTaskSpec,
    *,
    work_dir: Path,
    os_: Any,
) -> dict[str, JsonValue]:
    """Validate distinct, clean, external real git checkouts and return sanitized provenance."""
    for fname, fval in (
        ("repo_x_label", spec.repo_x_label),
        ("repo_y_label", spec.repo_y_label),
        ("task_x_description", spec.task_x_description),
        ("task_y_description", spec.task_y_description),
    ):
        if not isinstance(fval, str) or not fval.strip():
            raise NativeTaskSpecError(f"{fname} must be a non-empty string")
    _validate_safe_rel_path(spec.artifact_rel_path, field_name="artifact_rel_path")
    _validate_safe_rel_path(spec.kill_read_target_rel_path, field_name="kill_read_target_rel_path")

    try:
        if work_dir.exists() and _is_symlink_or_reparse(work_dir, os_=os_):
            raise NativeTaskSpecError("work_dir must not be a symlink or reparse point")
        resolved_work = work_dir.resolve(strict=False)
    except NativeTaskSpecError:
        raise
    except (OSError, RuntimeError) as exc:
        raise NativeTaskSpecError(f"work_dir resolution failed: {type(exc).__name__}") from exc

    tx = _inspect_real_git_checkout(
        spec.repo_x_dir,
        role="repo_x_dir",
        resolved_work=resolved_work,
        artifact_rel_path=spec.artifact_rel_path,
        kill_read_target_rel_path=spec.kill_read_target_rel_path,
        os_=os_,
    )
    ty = _inspect_real_git_checkout(
        spec.repo_y_dir,
        role="repo_y_dir",
        resolved_work=resolved_work,
        artifact_rel_path=spec.artifact_rel_path,
        kill_read_target_rel_path=spec.kill_read_target_rel_path,
        os_=os_,
    )

    rx_res = cast(Path, tx["resolved_repo"])
    ry_res = cast(Path, ty["resolved_repo"])
    if rx_res == ry_res or rx_res.is_relative_to(ry_res) or ry_res.is_relative_to(rx_res):
        raise NativeTaskSpecError("repo_x_dir and repo_y_dir must be non-overlapping distinct checkouts")
    if not set(cast(list[str], tx["root_commits"])).isdisjoint(set(cast(list[str], ty["root_commits"]))):
        raise NativeTaskSpecError("repo_x_dir and repo_y_dir must have distinct git root commits")
    if tx["project_name"] == ty["project_name"]:
        raise NativeTaskSpecError("repo_x_dir and repo_y_dir must have distinct [project].name values")

    provenance: dict[str, JsonValue] = {
        "repo_origin_kind": "real_git_checkout",
        "synthetic_repos_seeded": False,
        "artifact_rel_path": spec.artifact_rel_path,
        "kill_read_target_rel_path": spec.kill_read_target_rel_path,
        "repo_x": {
            "label": spec.repo_x_label.strip(),
            "git_head": str(tx["git_head"]),
            "git_tree": str(tx["git_tree"]),
            "root_commit": str(cast(list[str], tx["root_commits"])[0]),
            "project_name": str(tx["project_name"]),
            "requires_python": str(tx["requires_python"]),
            "uv_lock_sha256": str(tx["uv_lock_sha256"]),
            "tracked_src_py_count": int(tx["tracked_src_py_count"]),
        },
        "repo_y": {
            "label": spec.repo_y_label.strip(),
            "git_head": str(ty["git_head"]),
            "git_tree": str(ty["git_tree"]),
            "root_commit": str(cast(list[str], ty["root_commits"])[0]),
            "project_name": str(ty["project_name"]),
            "requires_python": str(ty["requires_python"]),
            "uv_lock_sha256": str(ty["uv_lock_sha256"]),
            "tracked_src_py_count": int(ty["tracked_src_py_count"]),
        },
    }
    redact_pairs = [
        (str(Path.home()), "<USER_HOME>"),
        (str(work_dir), "<WORK_DIR>"),
        (str(spec.repo_x_dir), "<REPO_X>"),
        (str(spec.repo_y_dir), "<REPO_Y>"),
        (str(rx_res), "<REPO_X>"),
        (str(ry_res), "<REPO_Y>"),
    ]
    return cast(dict[str, JsonValue], sanitize_json(provenance, redact_pairs))


def verify_real_task_artifact(
    repo_dir: Path,
    *,
    artifact_rel_path: str,
    expected_truth: Mapping[str, Any] | None = None,
    required_extra_fields: Mapping[str, str] | None = None,
    allowed_modified_rels: Sequence[str] = (),
) -> dict[str, JsonValue]:
    """Verify agent-written task artifact JSON against repo ground truth and optional baseline; never raise."""
    errors: list[JsonValue] = []
    observed: dict[str, JsonValue] = {}
    art_sha: JsonValue = None
    try:
        resolved_repo, art_path = _resolve_repo_relative_path(
            repo_dir, artifact_rel_path, field_name="artifact_rel_path"
        )
        truth = _compute_repo_ground_truth(resolved_repo)
        if expected_truth is not None:
            for key in ("project_name", "requires_python", "uv_lock_sha256", "git_head"):
                if str(truth[key]) != str(expected_truth.get(key, "")):
                    errors.append(f"checkout baseline drift for {key}")
            if "git_tree" in expected_truth and str(truth["git_tree"]) != str(expected_truth.get("git_tree", "")):
                errors.append("checkout baseline drift for git_tree")
            exp_base_cnt = expected_truth.get("tracked_src_py_count")
            if (
                isinstance(exp_base_cnt, bool)
                or not isinstance(exp_base_cnt, int)
                or int(truth["tracked_src_py_count"]) != exp_base_cnt
            ):
                errors.append("checkout baseline drift for tracked_src_py_count")
            norm_art_rel = artifact_rel_path.replace("\\", "/")
            allowed_rels = {norm_art_rel, *(r.replace("\\", "/") for r in allowed_modified_rels)}
            porcelain_entries = _parse_porcelain_z(
                _git_output_bytes(
                    resolved_repo,
                    "-c",
                    "core.fsmonitor=false",
                    "-c",
                    "core.untrackedCache=false",
                    "-c",
                    "status.showUntrackedFiles=all",
                    "-c",
                    "status.ignoreSubmodules=none",
                    "-c",
                    "diff.ignoreSubmodules=none",
                    "-c",
                    "core.excludesfile=",
                    "status",
                    "--porcelain=v1",
                    "-z",
                    "-uall",
                    "--ignore-submodules=none",
                )
            )
            for xy, p1, p2 in porcelain_entries:
                if "R" in xy or "C" in xy:
                    errors.append(f"checkout contains unauthorized rename/copy: {p1}")
                    continue
                if p1 not in allowed_rels:
                    errors.append(f"checkout dirty outside allowed task outputs: {p1}")
                if p2 is not None and p2 not in allowed_rels:
                    errors.append(f"checkout dirty outside allowed task outputs: {p2}")
            for lv in _git_output(resolved_repo, "ls-files", "-v").splitlines():
                if lv and not lv.startswith("H "):
                    errors.append("checkout has hidden git index flag")
                    break
            _check_submodule_cleanliness(
                resolved_repo, role="verify_checkout", extra_harness_paths=(norm_art_rel,)
            )
            ign_hits = _find_ignored_harness_paths(
                resolved_repo,
                extra_paths=(norm_art_rel,),
                exclude_paths=frozenset(allowed_rels),
            )
            if ign_hits:
                errors.append("checkout has ignored/excluded files at harness-relevant paths")
        if not art_path.exists() or _is_symlink_or_reparse(art_path) or not art_path.is_file():
            return {
                "ok": False,
                "errors": errors + ["artifact missing, non-regular, or symlink/reparse"],
                "observed_fields": observed,
                "artifact_sha256": art_sha,
            }
        art_bytes = art_path.read_bytes()
        art_sha = digest_bytes(art_bytes)
        parsed = strict_json_loads(art_bytes.decode("utf-8"))
        if not isinstance(parsed, Mapping):
            return {
                "ok": False,
                "errors": errors + ["artifact JSON root must be an object"],
                "observed_fields": observed,
                "artifact_sha256": art_sha,
            }
        ref_truth: Mapping[str, Any] = expected_truth if expected_truth is not None else truth
        for key in ("project_name", "requires_python", "uv_lock_sha256", "git_head"):
            got_val = parsed.get(key)
            exp_val = str(ref_truth.get(key, ""))
            if not isinstance(got_val, str) or got_val.strip() != exp_val:
                errors.append(f"field mismatch or invalid type for {key}")
            else:
                observed[key] = got_val.strip()
        got_cnt = parsed.get("tracked_src_py_count")
        raw_exp_cnt = ref_truth.get("tracked_src_py_count")
        exp_cnt = int(raw_exp_cnt) if isinstance(raw_exp_cnt, int) and not isinstance(raw_exp_cnt, bool) else -1
        if isinstance(got_cnt, bool) or not isinstance(got_cnt, int) or got_cnt != exp_cnt:
            errors.append("field mismatch or invalid type for tracked_src_py_count")
        else:
            observed["tracked_src_py_count"] = got_cnt
        if required_extra_fields is not None:
            for ek, ev in required_extra_fields.items():
                got_ev = parsed.get(ek)
                if not isinstance(got_ev, str) or got_ev.strip() != ev:
                    errors.append(f"field mismatch or invalid type for {ek}")
                else:
                    observed[ek] = got_ev.strip()
    except (OSError, ValueError, BrainError, UnicodeDecodeError, RecursionError, subprocess.CalledProcessError) as exc:
        errors.append(f"artifact verification error: {type(exc).__name__}")
    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "observed_fields": observed,
        "artifact_sha256": art_sha,
    }


def dummy_runtime_type_anchor(_rt: Runtime, _prin: Principal, _scope: Scope) -> None:
    """Keep type imports explicitly referenced."""
    _ = (_rt, _prin, _scope)
