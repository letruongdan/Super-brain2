"""Shared clean test helpers for SP4 whole-review remediation oracle suites."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from superbrain.adapters.harness.review_profile import (
    REQUIRED_O9_PROBES,
    derive_profile_config_digest,
)
from superbrain.composition.kernel_bridge import KernelBridge
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import CallContext, Identity, PrivateRequestAuth, Scope, WorkspaceBinding
from superbrain.core.wire import SCHEMA_VERSION, normalize_call
from superbrain.domain.improvement.admission import DEFAULT_OBSERVER_CHANNEL_ID
from superbrain.ports.capture import CaptureEventRecord, StagedCaptureEvent
from superbrain.ports.continuity import ExposureEvidence, RecipientProfile
from superbrain.ports.skill_review import (
    O9ProbeKind,
    O9ProbeObservation,
    ReviewHostReceipt,
    ReviewProfileFingerprint,
    ReviewProfileState,
    ReviewProfileVerdict,
    ReviewReceiptKind,
    ReviewRunnerPort,
    ReviewRunRequest,
    ReviewRunResult,
)
from superbrain.storage.capture_events import KernelCaptureStore
from superbrain.storage.runtime import Runtime
from superbrain.storage.sessions import SessionStore
from tests.support.clock import FakeClock
from tests.support.inc2_transport import register_workspace_direct
from tests.support.kernel_auth import SeededCredential, seed_principal_and_credential

_CSC_PATH = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
_DEFAULT_MODEL = "z-ai/glm-5.3-flash"
_DEFAULT_ENDPOINT = "https://openrouter.ai/api"


def _cs_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "\\r")
        .replace("\n", "\\n")
    )


def build_compiled_test_host_exe(
    target_exe: Path,
    *,
    version_output: str,
    spawn_log: Path,
    model_name: str = _DEFAULT_MODEL,
    review_json_text: str | None = None,
    probe_leak_log: Path | None = None,
    exit_code_on_version: int = 0,
    exit_code_on_review: int = 0,
) -> Path:
    """Compile a tiny standalone Win32 PE executable acting as a real headless harness binary."""
    if not _CSC_PATH.is_file():
        raise RuntimeError(f"Windows C# compiler missing at {_CSC_PATH}")
    target_exe.parent.mkdir(parents=True, exist_ok=True)
    src_cs = target_exe.with_suffix(".cs")
    payload = review_json_text or json.dumps(
        {
            "schema_version": "skill_review_output_v1",
            "outcome": "no_candidate",
            "cost_usd": "0.01",
        },
        separators=(",", ":"),
    )
    init_line = json.dumps(
        {
            "type": "system",
            "subtype": "init",
            "tools": [],
            "mcp_servers": [],
            "model": model_name,
        },
        separators=(",", ":"),
    )
    asst_line = json.dumps(
        {
            "type": "assistant",
            "message": {"content": [{"type": "text", "text": payload}]},
        },
        separators=(",", ":"),
    )
    res_line = json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "num_turns": 1,
            "permission_denials": [],
            "subagent_stats": {"spawned": 0},
            "result": payload,
        },
        separators=(",", ":"),
    )
    leak_path_str = str(probe_leak_log) if probe_leak_log is not None else ""
    cs_code = f'''using System;
using System.Collections;
using System.IO;
using System.Text;

class TestHostCli {{
    static string JsonEsc(string s) {{
        var sb = new StringBuilder();
        foreach (char c in s) {{
            if (c == '\\\\') sb.Append("\\\\\\\\");
            else if (c == '"') sb.Append("\\\\\\"");
            else if (c == '\\n') sb.Append("\\\\n");
            else if (c == '\\r') sb.Append("\\\\r");
            else if (c == '\\t') sb.Append("\\\\t");
            else if (c < 32) sb.AppendFormat("\\\\u{{0:x4}}", (int)c);
            else sb.Append(c);
        }}
        return sb.ToString();
    }}

    static int Main(string[] args) {{
        bool isVer = false;
        foreach (string a in args) {{
            if (a == "--version") {{ isVer = true; break; }}
        }}
        if (isVer) {{
            string leakPath = "{_cs_escape(leak_path_str)}";
            if (!string.IsNullOrEmpty(leakPath)) {{
                var sb = new StringBuilder();
                sb.Append("{{\\"cwd\\":\\"");
                sb.Append(JsonEsc(Environment.CurrentDirectory));
                sb.Append("\\",\\"env\\":{{");
                bool first = true;
                foreach (DictionaryEntry de in Environment.GetEnvironmentVariables()) {{
                    if (!first) sb.Append(",");
                    first = false;
                    sb.Append("\\"");
                    sb.Append(JsonEsc(de.Key.ToString()));
                    sb.Append("\\":\\"");
                    sb.Append(JsonEsc(de.Value == null ? "" : de.Value.ToString()));
                    sb.Append("\\"");
                }}
                sb.Append("}}}}");
                File.WriteAllText(leakPath, sb.ToString(), new UTF8Encoding(false));
            }}
            string verOut = "{_cs_escape(version_output)}";
            if (!string.IsNullOrEmpty(verOut)) Console.WriteLine(verOut);
            return {exit_code_on_version};
        }}
        File.AppendAllText("{_cs_escape(str(spawn_log))}", "1\\n", Encoding.UTF8);
        Console.In.ReadToEnd();
        if ({exit_code_on_review} != 0) return {exit_code_on_review};
        Console.WriteLine("{_cs_escape(init_line)}");
        Console.WriteLine("{_cs_escape(asst_line)}");
        Console.WriteLine("{_cs_escape(res_line)}");
        return 0;
    }}
}}
'''
    src_cs.write_text(cs_code, encoding="utf-8")
    proc = subprocess.run(
        [str(_CSC_PATH), "/nologo", "/optimize+", f"/out:{target_exe}", str(src_cs)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0 or not target_exe.is_file():
        raise RuntimeError(f"csc.exe failed rc={proc.returncode}: {proc.stdout}\n{proc.stderr}")
    return target_exe


def make_openrouter_profile_and_receipt(
    *,
    home_dir: Path,
    exe_path: Path,
    build_digest: str,
    observed_at: dt.datetime,
    auth_token: str = "sk-or-test-token-1",
    model_name: str = _DEFAULT_MODEL,
    endpoint_url: str = _DEFAULT_ENDPOINT,
    host_version: str = "2.1.337",
    receipt_kind: ReviewReceiptKind = ReviewReceiptKind.NATIVE,
    probes: tuple[O9ProbeObservation, ...] | None = None,
    use_user_home_placeholder: bool = True,
    first_party: bool = False,
) -> tuple[ReviewHostReceipt, dict[str, str], bytes, bytes]:
    """Create the Claude settings file, isolated settings/mcp bytes, and matching O9 receipt."""
    token_key = "ANTHROPIC_AUTH_TOKEN"
    settings_name = "settings.json"
    if first_party:
        token_key, settings_name, endpoint_url = (
            "CLAUDE_CODE_OAUTH_TOKEN",
            "superbrain-review.json",
            "https://api.anthropic.com",
        )
    claude_dir = home_dir / ".claude"
    claude_dir.mkdir(parents=True, exist_ok=True)
    env_cfg = {
        "ANTHROPIC_BASE_URL": endpoint_url,
        token_key: auth_token,
        "ANTHROPIC_MODEL": model_name,
        "ANTHROPIC_SMALL_FAST_MODEL": model_name,
        "CLAUDE_CODE_SUBAGENT_MODEL": model_name,
    }
    # The owner's file holds the three documented keys; the readers derive the auxiliary models.
    written = {k: v for k, v in env_cfg.items() if not first_party or k in {
        token_key, "ANTHROPIC_BASE_URL", "ANTHROPIC_MODEL",
    }}
    (claude_dir / settings_name).write_bytes(canonical_json({"env": written}))

    settings_bytes = canonical_json({"env": env_cfg})
    empty_mcp_bytes = b'{"mcpServers":{}}'
    exe_res = exe_path.resolve(strict=True)
    exe_sha = digest_bytes(exe_res.read_bytes())

    placeholder_argv = (
        "<USER_HOME>/.local/bin/claude.exe" if use_user_home_placeholder else str(exe_res),
        "--restricted",
        "--tools",
        "",
        "--strict-mcp-config",
        "--mcp-config",
        "<EMPTY_MCP_JSON>",
        "--settings",
        "<ISOLATED_SETTINGS_JSON>",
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
        command_argv=placeholder_argv,
        executable_path=exe_res,
        executable_sha256=exe_sha,
        settings_bytes_list=(settings_bytes,),
        mcp_config_bytes_list=(empty_mcp_bytes,),
        use_isolated_home_placeholders=True,
    )
    recipient = RecipientProfile(
        harness_id="claude-code",
        provider_endpoint_digest=digest_bytes(endpoint_url.encode("utf-8")),
        model_config_digest=digest_bytes(model_name.encode("utf-8")),
        account_digest=digest_bytes(f"{'claude' if first_party else 'openrouter'}-account:{auth_token}".encode()),
    )
    fp = ReviewProfileFingerprint(
        os_name="win32",
        harness_id="claude-code",
        host_version=host_version,
        command_argv=placeholder_argv,
        profile_config_digest=cfg_digest,
        recipient_profile=recipient,
    )
    eff_probes = probes if probes is not None else tuple(
        O9ProbeObservation(
            probe_kind=k,
            passed=True,
            detail_code="ok_win32_job_resumed_contained_n2" if k is O9ProbeKind.DEADLINE_CLEANUP else "ok",
        )
        for k in REQUIRED_O9_PROBES
    )
    rcpt = ReviewHostReceipt.build(
        receipt_id=f"rcpt-remed-{new_id()[:8]}",
        receipt_kind=receipt_kind,
        observer_channel_id=DEFAULT_OBSERVER_CHANNEL_ID,
        build_digest=build_digest,
        fingerprint=fp,
        probes=eff_probes,
        observed_at=observed_at.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    return rcpt, env_cfg, settings_bytes, empty_mcp_bytes


def dispatch_mcp(
    bridge: KernelBridge,
    rt: Runtime,
    cred: SeededCredential,
    tool: str,
    args: dict[str, JsonValue],
    *,
    scope: Scope | None = None,
) -> dict[str, Any]:
    """Dispatch one v2 MCP tool call with valid private auth through ``KernelBridge``."""
    payload = {"schema_version": SCHEMA_VERSION, **args}
    call = normalize_call(tool, payload, cred.principal, selected_scope=scope)
    ctx = CallContext(
        principal=cred.principal,
        identity=Identity(rt.store.store_id, rt.lease.epoch, "c1"),
        deadline_ns=9_999_999_999_999,
        selected_scope=scope,
    )
    auth = PrivateRequestAuth(credential_id=cred.credential_id, principal=cred.principal, token=cred.token)
    return cast(dict[str, Any], bridge.dispatch(call, ctx, auth=auth))


def seed_review_workspace(
    rt: Runtime,
    clock: FakeClock,
    chk_dir: Path,
    recipient: RecipientProfile,
    *,
    owner_id: str = "dan",
    alias: str = "repo-sp4",
    raw_sid: str = "RAW-SP4-SESSION-1",
    end_session: bool = False,
    max_reviews_per_day: int = 20,
    quota_enabled: bool = True,
    host_version: str = "2.1.337",
) -> tuple[SeededCredential, WorkspaceBinding, str, str, str]:
    """Seed principal, repo workspace, policies, quota, and bound session for SP4 review tests."""
    chk_dir.mkdir(parents=True, exist_ok=True)
    cred = seed_principal_and_credential(rt.policy, owner_id=owner_id, harness_id="claude-code", machine_id="mach-1")
    ws = register_workspace_direct(
        rt,
        clock,
        cred.principal,
        alias=alias,
        checkout_dir=chk_dir,
        remote=f"https://github.example/{owner_id}/{alias}.git",
    )
    rt.policy.set_repo_policy(
        ws.repo_id,
        provider_egress_enabled=True,
        automatic_capture_enabled=True,
        manual_submission_enabled=True,
        post_session_review_enabled=True,
    )
    rt.policy.set_skill_review_quota_config(
        owner_id=owner_id,
        repo_id=ws.repo_id,
        enabled=quota_enabled,
        max_reviews_per_day=max_reviews_per_day,
    )
    rt.store.reconcile_policy()

    sessions = SessionStore(rt.store, rt.policy)
    sess = sessions.bind_session(
        principal_id=cred.principal.principal_id,
        repo_id=ws.repo_id,
        checkout_id=ws.checkout_id,
        harness_id="claude-code",
        raw_session_id=raw_sid,
        now=clock.now(),
    )
    task_id = f"task-{new_id()}"
    sessions.ensure_task_handoff(
        task_id=task_id,
        repo_id=ws.repo_id,
        checkout_id=ws.checkout_id,
        session_ref=sess.session_ref,
        now=clock.now(),
    )
    seg = sessions.open_or_switch_segment(
        session_ref=sess.session_ref,
        checkout_id=ws.checkout_id,
        profile=recipient,
        now=clock.now(),
    )
    if end_session:
        clock.advance(dt.timedelta(seconds=2))
        ev_end = CaptureEventRecord(
            event_id=f"evt-end-{new_id()}",
            producer_stream="stream-end",
            sequence=99,
            harness_id="claude-code",
            kind="session_end",
            recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            payload={"summary": "session finished"},
            session_ref=sess.session_ref,
            source_metadata={"host_version": host_version},
        )
        sessions.record_session_event(
            session_ref=sess.session_ref,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            task_id=task_id,
            producer_stream="stream-end",
            event=ev_end,
            now=clock.now(),
        )
    return cred, ws, sess.session_ref, task_id, seg.segment_id


def record_exposed_event(
    rt: Runtime,
    clock: FakeClock,
    *,
    repo_id: str,
    checkout_id: str,
    principal_id: str,
    session_ref: str,
    task_id: str,
    segment_id: str,
    stream: str,
    seq: int,
    payload: dict[str, JsonValue],
    exposure: ExposureEvidence = ExposureEvidence.SENT_TO_RECIPIENT,
    model_call_id: str | None = "mcall-verified-1",
    host_version: str = "2.1.337",
) -> str:
    """Commit one capture event and its exposure record for a review segment."""
    clock.advance(dt.timedelta(seconds=1))
    ev_id = f"evt-{stream}-{seq}-{new_id()[:8]}"
    ev = CaptureEventRecord(
        event_id=ev_id,
        producer_stream=stream,
        sequence=seq,
        harness_id="claude-code",
        kind="tool_post",
        recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        payload=payload,
        session_ref=session_ref,
        source_metadata={"host_version": host_version},
    )
    body = canonical_json(payload)
    digest = digest_bytes(body)
    staged = StagedCaptureEvent(
        record=ev,
        payload_bytes=body,
        payload_digest=digest,
        source="tool_observed",
        source_verification="verified_host",
    )
    sessions = SessionStore(rt.store, rt.policy)

    def _link_committed(db: sqlite3.Connection, row: StagedCaptureEvent) -> None:
        sessions.link_committed_event_in_tx(
            db,
            event=row.record,
            payload_digest=row.payload_digest,
            repo_id=repo_id,
            checkout_id=checkout_id,
        )

    KernelCaptureStore(rt.store).commit_staged_batch(
        producer_stream=stream,
        repo_id=repo_id,
        checkout_id=checkout_id,
        principal_id=principal_id,
        events=(staged,),
        gaps=(),
        now=clock.now(),
        on_event_committed_in_tx=_link_committed,
    )
    sessions.record_capture_exposure(
        event_id=ev_id,
        item_ref=ev_id,
        item_digest=digest,
        segment_id=segment_id,
        exposure_evidence=exposure,
        completed_model_call_id=model_call_id,
        recorded_at=clock.now(),
    )
    return ev_id


def end_review_session(
    rt: Runtime,
    clock: FakeClock,
    *,
    repo_id: str,
    checkout_id: str,
    session_ref: str,
    task_id: str,
    host_version: str = "2.1.337",
) -> None:
    """Append a ``session_end`` event after exposed material events."""
    clock.advance(dt.timedelta(seconds=2))
    sessions = SessionStore(rt.store, rt.policy)
    ev_end = CaptureEventRecord(
        event_id=f"evt-end-{new_id()[:8]}",
        producer_stream="stream-end",
        sequence=99,
        harness_id="claude-code",
        kind="session_end",
        recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        payload={"summary": "session finished"},
        session_ref=session_ref,
        source_metadata={"host_version": host_version},
    )
    sessions.record_session_event(
        session_ref=session_ref,
        repo_id=repo_id,
        checkout_id=checkout_id,
        task_id=task_id,
        producer_stream="stream-end",
        event=ev_end,
        now=clock.now(),
    )


@dataclass
class SpyRunnerStep:
    """Scripted response for one ``SpyReviewRunner.run`` invocation."""

    output_bytes: bytes | None
    spawned: bool = True
    exit_code: int | None = 0
    timed_out: bool = False
    fallback_reason: str | None = None
    on_run: Callable[[], None] | None = None
    read_error: BrainError | None = None


class SpyReviewRunner(ReviewRunnerPort):
    """Spy ``ReviewRunnerPort`` recording outbound prompts, invocation count, and optional barriers."""

    def __init__(self, steps: list[SpyRunnerStep] | None = None) -> None:
        self._steps: list[SpyRunnerStep] = list(steps or [])
        self.calls: int = 0
        self.prompts: list[str] = []
        self.started_evt = threading.Event()
        self.release_evt: threading.Event | None = None
        self.before_gate: Callable[[], None] | None = None
        self._outputs: dict[Path, bytes] = {}
        self._read_errors: dict[Path, BrainError] = {}

    def run(
        self,
        *,
        receipt: ReviewHostReceipt | None,
        current_fingerprint: ReviewProfileFingerprint,
        request: ReviewRunRequest,
        now: dt.datetime | None = None,
    ) -> ReviewRunResult:
        _ = receipt, now
        # Like the real runner: the request's gate decides last, and ``calls`` counts only what was launched.
        if self.before_gate is not None:
            self.before_gate()
        try:
            allowed = request.prelaunch_gate is None or request.prelaunch_gate() is True
        except BrainError:
            allowed = False
        if not allowed:
            return ReviewRunResult(
                spawned=False,
                verdict=ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "prelaunch_gate_blocked"),
                exit_code=None,
                timed_out=False,
                output_path=None,
                fallback_reason="prelaunch_gate_blocked",
            )
        self.calls += 1
        self.prompts.append(request.prompt_text)
        self.started_evt.set()
        if self.release_evt is not None:
            self.release_evt.wait(timeout=10.0)
        step = self._steps.pop(0) if self._steps else SpyRunnerStep(
            output_bytes=json.dumps(
                {"schema_version": "skill_review_output_v1", "outcome": "no_candidate", "cost_usd": "0.01"}
            ).encode("utf-8")
        )
        if step.on_run is not None:
            step.on_run()
        verdict = ReviewProfileVerdict(
            ReviewProfileState.VERIFIED if step.spawned else ReviewProfileState.UNKNOWN,
            "verified" if step.spawned else (step.fallback_reason or "profile_unverified"),
        )
        out_path: Path | None = None
        if step.spawned and not step.timed_out and step.exit_code == 0:
            out_path = request.scratch_dir / f"review_output_{self.calls}.json"
            if step.read_error is not None:
                self._read_errors[out_path] = step.read_error
            elif step.output_bytes is not None:
                out_path.write_bytes(step.output_bytes)
                self._outputs[out_path] = step.output_bytes
        return ReviewRunResult(
            spawned=step.spawned,
            verdict=verdict,
            exit_code=step.exit_code if step.spawned else None,
            timed_out=step.timed_out,
            output_path=out_path,
            fallback_reason=step.fallback_reason,
        )

    def read_verified_output(self, result: ReviewRunResult) -> bytes:
        if result.output_path is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "missing output_path")
        if result.output_path in self._read_errors:
            raise self._read_errors[result.output_path]
        return self._outputs[result.output_path]


def load_sample_openrouter_receipt(observed_at: dt.datetime) -> ReviewHostReceipt:
    """Load the repo's SP4-0 OpenRouter receipt re-stamped at ``observed_at``."""
    repo_root = Path(__file__).resolve().parents[2]
    rcpt_path = repo_root / "docs" / "notes" / "sp4-0-receipts" / "claude-code-openrouter-o9-receipt.json"
    raw = json.loads(rcpt_path.read_text(encoding="utf-8"))
    base = ReviewHostReceipt.from_dict(raw)
    return ReviewHostReceipt.build(
        receipt_id=base.receipt_id,
        receipt_kind=base.receipt_kind,
        observer_channel_id=base.observer_channel_id,
        build_digest=base.build_digest,
        fingerprint=base.fingerprint,
        probes=base.probes,
        observed_at=observed_at.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
