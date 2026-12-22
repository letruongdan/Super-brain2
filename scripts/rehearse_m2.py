"""SP4-5 M2 rehearsal driver supporting both deterministic ``--mode fixture`` and live Win32 ``--mode native``."""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import ntpath
import os
import posixpath
import re
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import replace
from pathlib import Path
from typing import Any, Literal, cast

from scripts._m2_helpers import (
    McpStdioClient,
    NativeRealTaskSpec,
    NativeTaskSpecError,
    OffsetUtcClock,
    _check_clean_git_tree_strict,
    _is_symlink_or_reparse,
    _resolve_repo_relative_path,
    _validate_safe_rel_path,
    build_native_o9_review_context,
    extract_codex_mcp_tool_payload,
    generate_ssh_operator_key,
    is_synthetic_or_fixture_receipt_label,
    live_m2_daemon,
    load_native_real_task_spec,
    operator_approve_skill_promote,
    resolve_independent_accepted_build_digests,
    run_claude_kill_mid_task,
    run_claude_mcp_task,
    run_codex_mcp_task,
    sanitize_json,
    stat_root_identity_token,
    validate_native_real_task_spec,
    verify_pre_cleanup_checkout_state,
    verify_real_task_artifact,
    verify_repo_baseline_pinned,
    write_client_profile,
)
from scripts._m2_killed_session import (
    FIXTURE_REVIEW_EVENTS,
    REPORT_CHECK_NAME,
    REPORT_CHECK_SOURCE,
    ClaudeFixKillTracker,
    build_broken_report,
    build_kill_prompt,
    project_review_events,
)
from superbrain.adapters.harness import (
    AuthorityCommandProbeResult,
    ClaudeCodeCaptureAdapter,
    HarnessCaptureContext,
    NativeHostReceipt,
    compute_harness_config_digest,
)
from superbrain.adapters.harness._claude_account import CLAUDE_TOKEN_KEYS
from superbrain.adapters.harness.host_version import probe_installed_host_version
from superbrain.adapters.harness.review_profile import GuardedReviewRunner
from superbrain.adapters.harness_config.bootstrap_templates import (
    AUTHORITY_ASK_COMMANDS,
    plan_claude_bootstrap,
    plan_codex_bootstrap,
)
from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.tls_material import create_store_tls
from superbrain.composition._daemon_session import DaemonTestHooks
from superbrain.composition.doctor_probes_sp2_store import reconcile_harness_layer2_in_policy
from superbrain.core._kernel_approval import CLI_HARNESS_ID, Layer2State
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    DaemonConfig,
    ObjectRef,
    SkillRef,
    SkillScope,
    WorkspaceBinding,
    require_sha256_digest,
)
from superbrain.core.wire import SCHEMA_VERSION
from superbrain.domain.improvement.admission import (
    DEFAULT_OBSERVER_CHANNEL_ID,
    map_fallback_reason_to_wire,
    session_ref_wire_id,
)
from superbrain.domain.improvement.review_output import REVIEW_OUTPUT_VERSION
from superbrain.domain.skills.promotion import (
    CanonicalPromotionItem,
    CanonicalPromotionManifest,
)
from superbrain.ports.capture import CaptureEventRecord
from superbrain.ports.continuity import ExposureEvidence, SessionState
from superbrain.ports.skill_review import (
    O9ProbeKind,
    O9ProbeObservation,
    ReviewHostReceipt,
    ReviewProfileFingerprint,
    ReviewProfileState,
    ReviewProfileVerdict,
    ReviewReceiptKind,
    ReviewRunRequest,
    ReviewRunResult,
)
from superbrain.storage.cas import blob_path
from superbrain.storage.layout import DataRoot
from superbrain.storage.sessions import SessionStore
from tests.support.clock import FakeClock
from tests.support.inc2_fixture import open_kernel_job_runtime
from tests.support.inc2_transport import FakeMonotonicClock, register_workspace_direct
from tests.support.kernel_auth import make_bootstrap_auth, seed_principal_and_credential, seed_repo_grant

_REPO_ROOT = Path(__file__).resolve().parents[1]
# The product drops any review event whose text contains the owner id, so it must not occur in ordinary output
# (the earlier ``dan`` is part of "guidance").
_OWNER_ID = "m2-rehearsal-owner"
_CLAIM_SCOPE = (
    "This M2 receipt proves only the specific observed runs recorded herein; "
    "it does not establish general skill utility or broader generalization."
)

_CHECK_SCRIPT = """import json, sys
from pathlib import Path
p = Path("state.json")
if not p.exists():
    print("FAIL: missing state.json"); sys.exit(1)
d = json.loads(p.read_text(encoding="utf-8"))
if d.get("schema_version") == 2 and d.get("mode") == "strict" and d.get("status") == "ok":
    print("CHECK_PASS")
    sys.exit(0)
print("FAIL:", d); sys.exit(1)
"""


class _FixtureReviewRunner:
    """Deterministic ``ReviewRunnerPort`` for ``--mode fixture`` post-session review branch verification."""

    def __init__(self, output_payload: Mapping[str, JsonValue]) -> None:
        self._bytes = canonical_json(output_payload)
        self.spawn_count = 0

    def run(
        self,
        *,
        receipt: ReviewHostReceipt | None,
        current_fingerprint: ReviewProfileFingerprint,
        request: ReviewRunRequest,
        now: dt.datetime | None = None,
    ) -> ReviewRunResult:
        del receipt, current_fingerprint, now
        self.spawn_count += 1
        out_path = request.scratch_dir / f"fixture_review_{self.spawn_count}.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(self._bytes)
        return ReviewRunResult(
            spawned=True,
            verdict=ReviewProfileVerdict(ReviewProfileState.VERIFIED, "verified"),
            exit_code=0,
            timed_out=False,
            output_path=out_path,
            fallback_reason=None,
        )

    def read_verified_output(self, result: ReviewRunResult) -> bytes:
        assert result.output_path is not None
        return result.output_path.read_bytes()


def _seed_synthetic_repo(repo_dir: Path, check_name: str, *, os_: Any) -> Path:
    repo_dir.mkdir(parents=True, exist_ok=True)
    os_.permissions.secure_directory(repo_dir)
    (repo_dir / "state.json").write_text('{"schema_version": 1}\n', encoding="utf-8")
    chk = repo_dir / check_name
    chk.write_text(_CHECK_SCRIPT, encoding="utf-8")
    return chk


def _verify_repo_check(repo_dir: Path, check_name: str, python_exe: Path) -> tuple[bool, str, str]:
    proc = subprocess.run(
        [str(python_exe), check_name],
        cwd=str(repo_dir),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    state_sha = digest_bytes((repo_dir / "state.json").read_bytes()) if (repo_dir / "state.json").exists() else ""
    return proc.returncode == 0 and "CHECK_PASS" in proc.stdout, proc.stdout.strip(), state_sha


def _query_db_counts(store_db: Path) -> dict[str, int]:
    with contextlib.closing(sqlite3.connect(store_db)) as conn:
        deliv = int(conn.execute("SELECT COUNT(*) FROM skill_deliveries").fetchone()[0])
        reads = int(
            conn.execute(
                "SELECT COUNT(*) FROM artifact_send_attempt WHERE artifact_kind = 'skill'"
            ).fetchone()[0]
        )
        acks = int(
            conn.execute(
                "SELECT COUNT(*) FROM skill_usage_events WHERE level = 'read_ack'"
            ).fetchone()[0]
        )
    return {"deliveries": deliv, "served_receipts": reads, "read_acks": acks}


def _query_delivery_and_ack(
    store_db: Path, *, delivery_id: str, skill_id: str
) -> dict[str, Any]:
    with contextlib.closing(sqlite3.connect(store_db)) as conn:
        deliv = conn.execute(
            "SELECT delivery_id, task_id, repo_id, principal_id FROM skill_deliveries WHERE delivery_id = ?",
            (delivery_id,),
        ).fetchone()
        served = conn.execute(
            "SELECT id, delivery_id, task_id, principal_id, artifact_id, revision_epoch, revision, "
            "artifact_digest, digests_json, read_mode, state "
            "FROM artifact_send_attempt WHERE delivery_id = ? AND artifact_id = ? AND artifact_kind = 'skill'",
            (delivery_id, skill_id),
        ).fetchone()
        ack = (
            conn.execute(
                "SELECT id, served_receipt_id, task_id, principal_id, artifact_id, revision_epoch, "
                "revision, digests_json "
                "FROM artifact_read_ack WHERE served_receipt_id = ?",
                (served[0],),
            ).fetchone()
            if served is not None
            else None
        )
        ack_evs = conn.execute(
            "SELECT event_id, delivery_id, principal_id, repo_id, skill_id, revision_epoch, "
            "revision, digest, level, served_receipt_id, detail_json "
            "FROM skill_usage_events "
            "WHERE delivery_id = ? AND skill_id = ? AND level = 'read_ack' "
            "ORDER BY recorded_at ASC",
            (delivery_id, skill_id),
        ).fetchall()
        applied_evs = conn.execute(
            "SELECT event_id, delivery_id, principal_id, repo_id, skill_id, revision_epoch, "
            "revision, digest, level, served_receipt_id, detail_json "
            "FROM skill_usage_events "
            "WHERE delivery_id = ? AND skill_id = ? AND level = 'declared_applied' "
            "ORDER BY recorded_at ASC",
            (delivery_id, skill_id),
        ).fetchall()
        usage = conn.execute(
            "SELECT usage_id, delivery_id, principal_id, owner_id, repo_id, task_id, skill_id, "
            "revision_epoch, revision, digest, level, read_mode, served_receipt_id, outcome_id, "
            "local_file_excluded "
            "FROM skill_usage WHERE delivery_id = ? AND skill_id = ?",
            (delivery_id, skill_id),
        ).fetchone()
        ack_ev_list = [
            {
                "event_id": r[0],
                "delivery_id": r[1],
                "principal_id": r[2],
                "repo_id": r[3],
                "skill_id": r[4],
                "revision_epoch": r[5],
                "revision": r[6],
                "artifact_digest": r[7],
                "level": r[8],
                "served_receipt_id": r[9],
                "detail": json.loads(r[10]),
            }
            for r in ack_evs
        ]
        first_ack_detail = ack_ev_list[0]["detail"] if ack_ev_list else None
        outcome_lookup_id: str | None = (
            str(usage[13])
            if usage is not None and usage[13]
            else (
                str(first_ack_detail["outcome_id"])
                if isinstance(first_ack_detail, Mapping) and first_ack_detail.get("outcome_id")
                else None
            )
        )
        outcome_rec = (
            conn.execute(
                "SELECT episode_id, owner_id, repo_id, principal_id, payload_json "
                "FROM skill_submission_outcomes WHERE episode_id = ?",
                (f"outcome:{outcome_lookup_id}",),
            ).fetchone()
            if outcome_lookup_id is not None
            else None
        )
    return {
        "delivery": (
            {"delivery_id": deliv[0], "task_id": deliv[1], "repo_id": deliv[2], "principal_id": deliv[3]}
            if deliv
            else None
        ),
        "served": (
            {
                "served_receipt_id": served[0],
                "delivery_id": served[1],
                "task_id": served[2],
                "principal_id": served[3],
                "skill_id": served[4],
                "revision_epoch": served[5],
                "revision": served[6],
                "artifact_digest": served[7],
                "resource_digests": json.loads(served[8]),
                "read_mode": served[9],
                "attempt_state": served[10],
            }
            if served
            else None
        ),
        "read_ack": (
            {
                "ack_id": ack[0],
                "served_receipt_id": ack[1],
                "task_id": ack[2],
                "principal_id": ack[3],
                "artifact_id": ack[4],
                "revision_epoch": ack[5],
                "revision": ack[6],
                "resource_digests": json.loads(ack[7]),
            }
            if ack
            else None
        ),
        "ack_event": ack_ev_list[0] if ack_ev_list else None,
        "ack_events": ack_ev_list,
        "applied_events": [
            {
                "event_id": r[0],
                "delivery_id": r[1],
                "principal_id": r[2],
                "repo_id": r[3],
                "skill_id": r[4],
                "revision_epoch": r[5],
                "revision": r[6],
                "artifact_digest": r[7],
                "level": r[8],
                "served_receipt_id": r[9],
                "detail": json.loads(r[10]),
            }
            for r in applied_evs
        ],
        "usage": (
            {
                "usage_id": usage[0],
                "delivery_id": usage[1],
                "principal_id": usage[2],
                "owner_id": usage[3],
                "repo_id": usage[4],
                "task_id": usage[5],
                "skill_id": usage[6],
                "revision_epoch": usage[7],
                "revision": usage[8],
                "artifact_digest": usage[9],
                "level": usage[10],
                "read_mode": usage[11],
                "served_receipt_id": usage[12],
                "outcome_id": usage[13],
                "local_file_excluded": usage[14],
            }
            if usage
            else None
        ),
        "outcome_record": (
            {
                "episode_id": outcome_rec[0],
                "owner_id": outcome_rec[1],
                "repo_id": outcome_rec[2],
                "principal_id": outcome_rec[3],
                "payload": json.loads(outcome_rec[4]),
            }
            if outcome_rec
            else None
        ),
    }


def _extract_applied_refs(ev: Mapping[str, Any]) -> list[JsonValue]:
    raw_evs = ev.get("applied_events")
    if not isinstance(raw_evs, list):
        return []
    out: list[JsonValue] = []
    for item in raw_evs:
        if isinstance(item, Mapping) and "detail" in item:
            out.append(cast(JsonValue, item["detail"]))
    return out


def _normalize_resource_digests(raw: object) -> tuple[tuple[str, str], ...] | None:
    if not isinstance(raw, list) or not raw:
        return None
    pairs: list[tuple[str, str]] = []
    seen_names: set[str] = set()
    for item in raw:
        if not isinstance(item, Mapping):
            return None
        name = item.get("name")
        dig = item.get("digest")
        if not isinstance(name, str) or not name or name in seen_names:
            return None
        try:
            norm_dig = require_sha256_digest(dig)
        except BrainError:
            return None
        seen_names.add(name)
        pairs.append((name, norm_dig))
    return tuple(sorted(pairs))


def _query_expected_skill_resources(store_db: Path, ref: SkillRef) -> tuple[tuple[str, str], ...] | None:
    with contextlib.closing(sqlite3.connect(store_db)) as conn:
        row = conn.execute(
            "SELECT l1_ref, resources_json FROM skill_revisions "
            "WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
            (ref.skill_id, ref.revision_epoch, ref.revision, ref.digest),
        ).fetchone()
    if row is None:
        return None
    entries: list[tuple[str, str]] = [("SKILL.md", str(row[0]))]
    raw_res = json.loads(str(row[1]))
    if isinstance(raw_res, list):
        for r in raw_res:
            if isinstance(r, Mapping):
                entries.append((str(r["relpath"]), str(r["digest"])))
    return tuple(sorted(entries))


def verify_m2_read_ack(
    ev: Mapping[str, Any],
    *,
    expected_delivery_id: str,
    expected_task_id: str,
    expected_repo_id: str,
    expected_principal_id: str,
    expected_skill_ref: SkillRef,
    expected_resource_digests: Sequence[tuple[str, str]] | None = None,
    expected_owner_id: str | None = None,
) -> tuple[bool, list[str]]:
    """Verify full Delivery + ServedReceipt + ReadAck + SkillRef + resource_digests + UsageRecord tuple."""
    errors: list[str] = []
    deliv = ev.get("delivery")
    if not isinstance(deliv, Mapping):
        errors.append("missing_delivery")
    else:
        if deliv.get("delivery_id") != expected_delivery_id:
            errors.append("delivery_id_mismatch")
        if deliv.get("task_id") != expected_task_id:
            errors.append("delivery_task_id_mismatch")
        if deliv.get("repo_id") != expected_repo_id:
            errors.append("delivery_repo_id_mismatch")
        if deliv.get("principal_id") != expected_principal_id:
            errors.append("delivery_principal_id_mismatch")

    served = ev.get("served")
    served_digs: tuple[tuple[str, str], ...] | None = None
    served_receipt_id: str | None = None
    if not isinstance(served, Mapping):
        errors.append("missing_served_receipt")
    else:
        raw_srid = served.get("served_receipt_id")
        if not isinstance(raw_srid, str) or not raw_srid:
            errors.append("served_receipt_id_missing")
        else:
            served_receipt_id = raw_srid
        if served.get("delivery_id") != expected_delivery_id:
            errors.append("served_delivery_id_mismatch")
        if served.get("task_id") != expected_task_id:
            errors.append("served_task_id_mismatch")
        if served.get("principal_id") != expected_principal_id:
            errors.append("served_principal_id_mismatch")
        if served.get("skill_id") != expected_skill_ref.skill_id:
            errors.append("served_skill_id_mismatch")
        if (
            type(served.get("revision_epoch")) is not int
            or served.get("revision_epoch") != expected_skill_ref.revision_epoch
        ):
            errors.append("served_revision_epoch_mismatch")
        if type(served.get("revision")) is not int or served.get("revision") != expected_skill_ref.revision:
            errors.append("served_revision_mismatch")
        if served.get("artifact_digest") != expected_skill_ref.digest:
            errors.append("served_artifact_digest_mismatch")
        if served.get("read_mode") != "delivery":
            errors.append("served_read_mode_mismatch")
        if served.get("attempt_state") != "served_only":
            errors.append("served_attempt_state_mismatch")
        served_digs = _normalize_resource_digests(served.get("resource_digests"))
        if served_digs is None or "SKILL.md" not in {n for n, _ in served_digs}:
            errors.append("served_resource_digests_invalid")

    usage = ev.get("usage")
    ack = ev.get("read_ack")
    ack_id_val: str | None = None
    if not isinstance(ack, Mapping):
        errors.append("missing_read_ack")
    else:
        raw_ack_id = ack.get("ack_id")
        if not isinstance(raw_ack_id, str) or not raw_ack_id or raw_ack_id == served_receipt_id:
            errors.append("ack_id_invalid")
        else:
            ack_id_val = raw_ack_id
        if served_receipt_id is None or ack.get("served_receipt_id") != served_receipt_id:
            errors.append("ack_served_receipt_id_mismatch")
        if ack.get("task_id") != expected_task_id:
            errors.append("ack_task_id_mismatch")
        if ack.get("principal_id") != expected_principal_id:
            errors.append("ack_principal_id_mismatch")
        if ack.get("artifact_id") != expected_skill_ref.skill_id:
            errors.append("ack_artifact_id_mismatch")
        if (
            type(ack.get("revision_epoch")) is not int
            or ack.get("revision_epoch") != expected_skill_ref.revision_epoch
        ):
            errors.append("ack_revision_epoch_mismatch")
        if type(ack.get("revision")) is not int or ack.get("revision") != expected_skill_ref.revision:
            errors.append("ack_revision_mismatch")
        ack_digs = _normalize_resource_digests(ack.get("resource_digests"))
        if ack_digs is None or "SKILL.md" not in {n for n, _ in ack_digs}:
            errors.append("ack_resource_digests_invalid")
        else:
            if served_digs is not None and ack_digs != served_digs:
                errors.append("ack_resource_digests_mismatch")
            if not expected_resource_digests:
                errors.append("expected_resource_digests_missing")
            elif ack_digs != tuple(sorted(expected_resource_digests)):
                errors.append("ack_expected_resource_digests_mismatch")

    ack_ev_oid: str | None = None
    raw_ack_evs = ev.get("ack_events")
    ack_evs_list: list[Any]
    if not isinstance(raw_ack_evs, list):
        errors.append("ack_events_missing_or_invalid")
        ack_evs_list = []
    else:
        ack_evs_list = raw_ack_evs
        if not ack_evs_list:
            errors.append("missing_ack_event")
        elif len(ack_evs_list) != 1:
            errors.append(f"conflicting_ack_events_{len(ack_evs_list)}")
        elif ev.get("ack_event") != ack_evs_list[0]:
            errors.append("ack_event_projection_mismatch")

    for idx, cur_ack_ev in enumerate(ack_evs_list):
        pfx = "" if len(ack_evs_list) == 1 else f"idx_{idx}_"
        if not isinstance(cur_ack_ev, Mapping):
            errors.append(f"{pfx}missing_ack_event")
            continue
        if not isinstance(cur_ack_ev.get("event_id"), str) or not cur_ack_ev.get("event_id"):
            errors.append(f"{pfx}ack_event_id_missing")
        if cur_ack_ev.get("delivery_id") != expected_delivery_id:
            errors.append(f"{pfx}ack_event_delivery_id_mismatch")
        if cur_ack_ev.get("principal_id") != expected_principal_id:
            errors.append(f"{pfx}ack_event_principal_id_mismatch")
        if cur_ack_ev.get("repo_id") != expected_repo_id:
            errors.append(f"{pfx}ack_event_repo_id_mismatch")
        if cur_ack_ev.get("skill_id") != expected_skill_ref.skill_id:
            errors.append(f"{pfx}ack_event_skill_id_mismatch")
        if (
            type(cur_ack_ev.get("revision_epoch")) is not int
            or cur_ack_ev.get("revision_epoch") != expected_skill_ref.revision_epoch
        ):
            errors.append(f"{pfx}ack_event_revision_epoch_mismatch")
        if type(cur_ack_ev.get("revision")) is not int or cur_ack_ev.get("revision") != expected_skill_ref.revision:
            errors.append(f"{pfx}ack_event_revision_mismatch")
        if cur_ack_ev.get("artifact_digest") != expected_skill_ref.digest:
            errors.append(f"{pfx}ack_event_artifact_digest_mismatch")
        if cur_ack_ev.get("level") != "read_ack":
            errors.append(f"{pfx}ack_event_level_mismatch")
        if served_receipt_id is None or cur_ack_ev.get("served_receipt_id") != served_receipt_id:
            errors.append(f"{pfx}ack_event_served_receipt_id_mismatch")
        ack_det = cur_ack_ev.get("detail")
        if not isinstance(ack_det, Mapping):
            errors.append(f"{pfx}ack_event_detail_missing")
        else:
            if ack_det.get("read_mode") != "delivery":
                errors.append(f"{pfx}ack_event_read_mode_mismatch")
            if ack_id_val is None or ack_det.get("ack_id") != ack_id_val:
                errors.append(f"{pfx}ack_event_ack_id_mismatch")
            if served_receipt_id is None or ack_det.get("served_receipt_id") != served_receipt_id:
                errors.append(f"{pfx}ack_event_detail_served_receipt_id_mismatch")
            if ack_det.get("task_id") != expected_task_id:
                errors.append(f"{pfx}ack_event_task_id_mismatch")
            raw_ack_oid = ack_det.get("outcome_id")
            if not isinstance(raw_ack_oid, str) or not raw_ack_oid:
                errors.append(f"{pfx}ack_event_outcome_id_missing")
            elif len(ack_evs_list) == 1:
                ack_ev_oid = raw_ack_oid

    raw_oid: str | None = None
    usage_owner_id: str | None = None
    if not isinstance(usage, Mapping):
        errors.append("missing_usage_record")
    else:
        raw_uid = usage.get("usage_id")
        if not isinstance(raw_uid, str) or not raw_uid:
            errors.append("usage_id_missing")
        if usage.get("delivery_id") != expected_delivery_id:
            errors.append("usage_delivery_id_mismatch")
        if usage.get("task_id") != expected_task_id:
            errors.append("usage_task_id_mismatch")
        if usage.get("repo_id") != expected_repo_id:
            errors.append("usage_repo_id_mismatch")
        if usage.get("principal_id") != expected_principal_id:
            errors.append("usage_principal_id_mismatch")
        cand_owner = usage.get("owner_id")
        if not isinstance(cand_owner, str) or not cand_owner:
            errors.append("usage_owner_id_missing")
        else:
            usage_owner_id = cand_owner
            if expected_owner_id is not None and usage_owner_id != expected_owner_id:
                errors.append("usage_owner_id_mismatch")
        if usage.get("skill_id") != expected_skill_ref.skill_id:
            errors.append("usage_skill_id_mismatch")
        if (
            type(usage.get("revision_epoch")) is not int
            or usage.get("revision_epoch") != expected_skill_ref.revision_epoch
        ):
            errors.append("usage_revision_epoch_mismatch")
        if type(usage.get("revision")) is not int or usage.get("revision") != expected_skill_ref.revision:
            errors.append("usage_revision_mismatch")
        if usage.get("artifact_digest") != expected_skill_ref.digest:
            errors.append("usage_artifact_digest_mismatch")
        if usage.get("level") not in ("read_ack", "declared_applied", "observed_behavior"):
            errors.append("usage_level_invalid")
        if usage.get("read_mode") != "delivery":
            errors.append("usage_read_mode_mismatch")
        if served_receipt_id is None or usage.get("served_receipt_id") != served_receipt_id:
            errors.append("usage_served_receipt_id_mismatch")
        if not _is_zero_int(usage.get("local_file_excluded")):
            errors.append("usage_local_file_excluded")
        cand_oid = usage.get("outcome_id")
        if not isinstance(cand_oid, str) or not cand_oid:
            errors.append("usage_outcome_id_missing")
        else:
            raw_oid = cand_oid
            if ack_ev_oid is not None and raw_oid != ack_ev_oid:
                errors.append("usage_ack_event_outcome_id_mismatch")

    applied_evs = ev.get("applied_events")
    if not isinstance(applied_evs, list) or not applied_evs:
        errors.append("ack_applied_events_missing")
    else:
        expected_oid = raw_oid or ack_ev_oid
        for idx, app_item in enumerate(applied_evs):
            if not isinstance(app_item, Mapping):
                errors.append(f"applied_event_invalid_{idx}")
                continue
            app_det = app_item.get("detail")
            if (
                not isinstance(app_item.get("event_id"), str)
                or not app_item.get("event_id")
                or app_item.get("delivery_id") != expected_delivery_id
                or app_item.get("principal_id") != expected_principal_id
                or app_item.get("repo_id") != expected_repo_id
                or app_item.get("skill_id") != expected_skill_ref.skill_id
                or type(app_item.get("revision_epoch")) is not int
                or app_item.get("revision_epoch") != expected_skill_ref.revision_epoch
                or type(app_item.get("revision")) is not int
                or app_item.get("revision") != expected_skill_ref.revision
                or app_item.get("artifact_digest") != expected_skill_ref.digest
                or app_item.get("level") != "declared_applied"
                or app_item.get("served_receipt_id") not in (None, served_receipt_id)
                or not isinstance(app_det, Mapping)
                or app_det.get("task_id") != expected_task_id
                or app_det.get("applied_read_source") != "delivery"
                or app_det.get("outcome") != "success"
                or expected_oid is None
                or app_det.get("outcome_id") != expected_oid
            ):
                errors.append(f"applied_event_mismatch_{idx}")

    outcome_rec = ev.get("outcome_record")
    expected_rec_oid = raw_oid or ack_ev_oid
    if not isinstance(outcome_rec, Mapping):
        errors.append("missing_outcome_record")
    else:
        if expected_rec_oid is None or outcome_rec.get("episode_id") != f"outcome:{expected_rec_oid}":
            errors.append("outcome_record_episode_id_mismatch")
        rec_owner_id = outcome_rec.get("owner_id")
        if not isinstance(rec_owner_id, str) or not rec_owner_id:
            errors.append("outcome_record_owner_id_missing")
        else:
            if usage_owner_id is not None and rec_owner_id != usage_owner_id:
                errors.append("outcome_record_owner_id_mismatch")
            if expected_owner_id is not None and rec_owner_id != expected_owner_id:
                errors.append("outcome_record_expected_owner_id_mismatch")
        if outcome_rec.get("repo_id") != expected_repo_id:
            errors.append("outcome_record_repo_id_mismatch")
        if outcome_rec.get("principal_id") != expected_principal_id:
            errors.append("outcome_record_principal_id_mismatch")
        payload = outcome_rec.get("payload")
        if (
            not isinstance(payload, Mapping)
            or expected_rec_oid is None
            or payload.get("outcome_id") != expected_rec_oid
            or payload.get("status") not in ("declared", "observed")
        ):
            errors.append("outcome_record_payload_mismatch")
    return len(errors) == 0, errors


def _query_usage_by_variant(store_db: Path, *, family_id: str) -> list[dict[str, Any]]:
    with contextlib.closing(sqlite3.connect(store_db)) as conn:
        rows = conn.execute(
            "SELECT r.skill_id, r.variant_key, r.scope, r.status, "
            "COUNT(DISTINCT CASE WHEN e.level = 'served_only' THEN e.event_id END) AS served_events, "
            "COUNT(DISTINCT CASE WHEN e.level = 'read_ack' THEN e.event_id END) AS read_ack_count, "
            "COUNT(DISTINCT CASE WHEN e.level = 'declared_applied' THEN e.event_id END) AS declared_count "
            "FROM skill_revisions r "
            "LEFT JOIN skill_usage_events e ON e.skill_id = r.skill_id AND e.revision = r.revision "
            "AND e.revision_epoch = r.revision_epoch "
            "WHERE r.family_id = ? "
            "GROUP BY r.skill_id, r.variant_key, r.scope, r.status "
            "ORDER BY r.variant_key, r.skill_id",
            (family_id,),
        ).fetchall()
    return [
        {
            "skill_id": r[0],
            "variant_key": r[1],
            "scope": r[2],
            "status": r[3],
            "served_events": int(r[4]),
            "read_ack_count": int(r[5]),
            "declared_applied_count": int(r[6]),
        }
        for r in rows
    ]


def _make_fixture_driver_o9_receipt(
    now: dt.datetime,
    build_digest: str,
    *,
    receipt_kind: ReviewReceiptKind = ReviewReceiptKind.FIXTURE,
) -> ReviewHostReceipt:
    """Build deterministic fixture-only O9 receipt for ``--mode fixture`` controls."""
    fp = ReviewProfileFingerprint(
        os_name="win32" if sys.platform == "win32" else sys.platform,
        harness_id="claude-code",
        host_version="2.1.337",
        command_argv=("<CLAUDE_EXE>", "--restricted", "-p"),
        profile_config_digest=digest_bytes(b"m2-fixture-o9-cfg"),
        recipient_profile=ReviewHostReceipt.from_dict(
            json.loads(
                (_REPO_ROOT / "docs/notes/sp4-0-receipts/claude-code-openrouter-o9-receipt.json").read_text(
                    encoding="utf-8"
                )
            )
        ).fingerprint.recipient_profile,
    )
    probes = tuple(O9ProbeObservation(kind, True, "ok") for kind in O9ProbeKind)
    return ReviewHostReceipt.build(
        receipt_id="rcpt-m2-fixture-synthetic-o9",
        receipt_kind=receipt_kind,
        observer_channel_id=DEFAULT_OBSERVER_CHANNEL_ID,
        build_digest=build_digest,
        fingerprint=fp,
        probes=probes,
        observed_at=now.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )


def _make_fixture_draft_sim_hooks(
    *,
    is_native: bool,
    now: dt.datetime,
    build_digest: str,
    host_versions: Mapping[str, str],
    review_runner: Any,
) -> tuple[ReviewHostReceipt, DaemonTestHooks]:
    """Construct fixture-only in-memory hooks so ``_FixtureReviewRunner`` exercises the draft-commit seam.

    Production ``verify_review_profile_receipt`` (``allow_fixture=False``) intentionally rejects
    ``ReviewReceiptKind.FIXTURE``; this helper is strictly gated to ``--mode fixture`` and
    never emits ``receipt_kind_for_gate='native'`` or writes a receipt to disk.
    """
    _require(not is_native, "fixture draft simulation hooks must never run in native mode")
    _require(
        callable(getattr(review_runner, "run", None))
        and callable(getattr(review_runner, "read_verified_output", None)),
        "fixture review_runner must expose run and read_verified_output",
    )
    sim_rcpt = _make_fixture_driver_o9_receipt(now, build_digest, receipt_kind=ReviewReceiptKind.NATIVE)
    hooks = DaemonTestHooks(
        host_version_resolver=lambda hid: host_versions.get(hid),
        review_profile_resolver=lambda _rt: (sim_rcpt, sim_rcpt.fingerprint),
        review_runner=review_runner,
        accepted_build_digests=frozenset({sim_rcpt.build_digest}),
    )
    return sim_rcpt, hooks


def _git_head_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=str(_REPO_ROOT), text=True
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _require(condition: bool, message: str = "M2 invariant failed") -> None:
    """Enforce runtime invariants even under ``python -O`` while preserving AssertionError compatibility."""
    if not condition:
        raise AssertionError(message)


def _unlink_pinned_repo_artifact(
    repo_dir: Path,
    *,
    artifact_rel_path: str,
    os_: Any,
    role: str = "repo",
    expected_head: str | None = None,
    expected_tree: str | None = None,
    expected_root_identity: str | None = None,
    expected_digest: str | None = None,
    enforce_ownership: bool = False,
) -> None:
    """Unlink ``artifact_rel_path`` only after re-validating baseline, root, ownership, and target on every retry."""
    def _op() -> None:
        if expected_head is not None or expected_tree is not None or expected_root_identity is not None:
            verify_repo_baseline_pinned(
                repo_dir,
                role=role,
                expected_head=expected_head,
                expected_tree=expected_tree,
                expected_root_identity=expected_root_identity,
                os_=os_,
            )
        _, target = _resolve_repo_relative_path(
            repo_dir,
            artifact_rel_path,
            field_name="artifact_rel_path",
            os_=os_,
            expected_root_identity=expected_root_identity,
        )
        if target.exists():
            if not target.is_file():
                raise NativeTaskSpecError(f"{role} non-file at artifact path {artifact_rel_path}")
            if enforce_ownership:
                if expected_digest is None:
                    raise NativeTaskSpecError(f"{role} unexpected unowned file at {artifact_rel_path}")
                if digest_bytes(target.read_bytes()) != expected_digest:
                    raise NativeTaskSpecError(
                        f"{role} artifact modified outside run before unlink: {artifact_rel_path}"
                    )
            target.unlink(missing_ok=True)

    _retry_fs_op(_op)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write ``data`` to a temp file in ``path.parent``, fsync, and atomically replace ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{new_id()[:8]}.tmp")
    try:
        with open(tmp_path, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise


def _resolve_repo_dir_for_prune(
    repo_dir: Path,
    rel_dir: str,
    *,
    os_: Any,
    expected_root_identity: str | None = None,
) -> Path | None:
    """Validate ``rel_dir`` inside ``repo_dir`` (pinned root, all components non-link/reparse, inside repo root)."""
    if not repo_dir.exists() or not repo_dir.is_dir() or _is_symlink_or_reparse(repo_dir, os_=os_):
        raise ValueError("repository directory missing, non-directory, or link/reparse: bootstrap_dir_prune")
    if expected_root_identity is not None and stat_root_identity_token(repo_dir, os_) != expected_root_identity:
        raise ValueError("repository root physical identity changed before dir prune")
    resolved_repo = repo_dir.resolve(strict=True)
    if expected_root_identity is not None and stat_root_identity_token(resolved_repo, os_) != expected_root_identity:
        raise ValueError("resolved repository root physical identity mismatch before dir prune")
    rel = _validate_safe_rel_path(rel_dir, field_name="bootstrap_dir_prune")
    cur = resolved_repo
    for part in rel.parts:
        cur = cur / part
        if _is_symlink_or_reparse(cur, os_=os_):
            raise ValueError("bootstrap_dir_prune traverses symlink or reparse directory")
        if not cur.exists():
            return None
        if not cur.is_dir():
            raise ValueError("bootstrap_dir_prune target is not a directory")
        resolved_cur = cur.resolve(strict=True)
        if resolved_cur != resolved_repo and not resolved_cur.is_relative_to(resolved_repo):
            raise ValueError("bootstrap_dir_prune escapes repository root")
    return resolved_repo / rel


def _retry_fs_op(fn: Any, *, attempts: int = 4) -> None:
    """Retry transient Win32 sharing/permission errors briefly without suppressing failure."""
    last_exc: OSError | None = None
    for idx in range(attempts):
        try:
            fn()
            return
        except OSError as exc:
            last_exc = exc
            if idx + 1 < attempts:
                time.sleep(0.05 * (idx + 1))
    assert last_exc is not None
    raise last_exc


def _apply_native_bootstrap_with_journal(
    *,
    repo_x: Path,
    repo_y: Path,
    prof_dir: Path,
    work_dir: Path,
    os_: Any,
    journal_path: Path,
    backups: dict[tuple[Path, str], tuple[bytes | None, str | None]],
    created_dirs: list[tuple[Path, str]],
    repo_baselines: Mapping[str, Mapping[str, str]],
    task_artifacts: Sequence[tuple[Path, str]],
    expected_root_identities: Mapping[str, str] | None = None,
    written_hashes: dict[tuple[Path, str], str | None] | None = None,
    journal_state: dict[str, JsonValue] | None = None,
) -> tuple[dict[Path, list[str]], dict[str, JsonValue]]:
    """Write temporary harness configs into real checkouts with atomic journal + per-write revalidation."""
    backup_dir = work_dir / "bootstrap_backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    journal_entries: list[dict[str, JsonValue]] = []
    created_dir_records: list[dict[str, JsonValue]] = []
    seen_created_dirs: set[tuple[Path, str]] = set(created_dirs)
    allowed_temp_rels: dict[Path, list[str]] = {repo_x: [], repo_y: []}
    cfg_p = prof_dir / "bootstrap-dummy.json"
    role_for_repo: dict[Path, str] = {repo_x: "repo_x", repo_y: "repo_y"}

    def _root_id_for(pdir: Path) -> str | None:
        if expected_root_identities is None:
            return None
        return expected_root_identities.get(role_for_repo[pdir])

    task_artifact_records: list[dict[str, JsonValue]] = [
        {"repo_index": 0 if rdir == repo_x else 1, "rel_path": arel}
        for rdir, arel in task_artifacts
    ]

    def _build_journal_doc(status: str, errors: list[str] | None = None) -> dict[str, JsonValue]:
        doc: dict[str, JsonValue] = {
            "status": status,
            "repo_baselines": {
                k: {str(bk): str(bv) for bk, bv in v.items()}
                for k, v in repo_baselines.items()
            },
            "created_dirs": cast(list[JsonValue], list(created_dir_records)),
            "task_artifacts": cast(list[JsonValue], list(task_artifact_records)),
            "entries": cast(list[JsonValue], list(journal_entries)),
        }
        if errors is not None:
            doc["error_count"] = len(errors)
            doc["errors"] = cast(list[JsonValue], list(errors))
        return doc

    def _sync_journal_state(status: str = "pending") -> dict[str, JsonValue]:
        doc = _build_journal_doc(status)
        if journal_state is not None:
            journal_state.clear()
            journal_state.update(doc)
        return doc

    last_journal_doc = _sync_journal_state("pending")
    planned_targets: list[tuple[int, Path, str, bytes]] = []
    for r_idx, pdir in enumerate((repo_x, repo_y)):
        root_id = _root_id_for(pdir)
        for tgt in (
            *plan_claude_bootstrap(checkout_root=pdir, profile_path=cfg_p).targets,
            *plan_codex_bootstrap(checkout_root=pdir, profile_path=cfg_p).targets,
        ):
            _, dest = _resolve_repo_relative_path(
                pdir, tgt.rel_path, field_name="bootstrap_target", os_=os_, expected_root_identity=root_id
            )
            planned_targets.append((r_idx, pdir, tgt.rel_path, tgt.preview_text.encode("utf-8")))
            allowed_temp_rels[pdir].append(tgt.rel_path.replace("\\", "/"))
            rel_obj = _validate_safe_rel_path(tgt.rel_path, field_name="bootstrap_target")
            for parent_rel in reversed(rel_obj.parents[:-1]):
                rel_dir_str = parent_rel.as_posix()
                cand_dir = pdir / parent_rel
                if _is_symlink_or_reparse(cand_dir, os_=os_):
                    raise ValueError("bootstrap parent directory is a symlink or reparse point")
                if not cand_dir.exists() and (pdir, rel_dir_str) not in seen_created_dirs:
                    seen_created_dirs.add((pdir, rel_dir_str))
                    created_dirs.append((pdir, rel_dir_str))
                    created_dir_records.append({"repo_index": r_idx, "rel_path": rel_dir_str})
                    last_journal_doc = _sync_journal_state("pending")

    last_journal_doc = _sync_journal_state("pending")
    # Persist initial recovery intent atomically BEFORE creating dirs or touching files.
    _atomic_write_bytes(journal_path, canonical_json(last_journal_doc))

    for r_idx, pdir, rel_path, payload_bytes in planned_targets:
        root_id = _root_id_for(pdir)
        key = (pdir, rel_path)
        if key not in backups:
            _, dest = _resolve_repo_relative_path(
                pdir, rel_path, field_name="bootstrap_target", os_=os_, expected_root_identity=root_id
            )
            orig_bytes = dest.read_bytes() if dest.exists() else None
            orig_sha = digest_bytes(orig_bytes) if orig_bytes is not None else None
            backups[key] = (orig_bytes, orig_sha)
            bkp_rel = f"repo{r_idx}_{len(backups)}.bak"
            if orig_bytes is not None:
                _atomic_write_bytes(backup_dir / bkp_rel, orig_bytes)
            journal_entries.append(
                {
                    "repo_index": r_idx,
                    "rel_path": rel_path,
                    "pre_existed": orig_bytes is not None,
                    "backup_rel": bkp_rel if orig_bytes is not None else None,
                    "orig_sha256": orig_sha,
                }
            )
            last_journal_doc = _sync_journal_state("pending")
            _atomic_write_bytes(journal_path, canonical_json(last_journal_doc))

        def _write_target(
            repo_d: Path = pdir,
            rel_p: str = rel_path,
            raw: bytes = payload_bytes,
            rid: str | None = root_id,
        ) -> None:
            resolved_repo, target = _resolve_repo_relative_path(
                repo_d, rel_p, field_name="bootstrap_target", os_=os_, expected_root_identity=rid
            )
            target.parent.mkdir(parents=True, exist_ok=True)
            _, target_after = _resolve_repo_relative_path(
                resolved_repo, rel_p, field_name="bootstrap_target", os_=os_, expected_root_identity=rid
            )
            target_after.write_bytes(raw)
            _resolve_repo_relative_path(
                resolved_repo, rel_p, field_name="bootstrap_target", os_=os_, expected_root_identity=rid
            )
            if written_hashes is not None:
                written_hashes[(repo_d, rel_p)] = digest_bytes(raw)

        _retry_fs_op(_write_target)

    # Record graphify query stamp removal/restore intent for BOTH repos (even if initially absent).
    stamp_rel = "graphify-out/cache/last_query_stamp"
    for r_idx, pdir in enumerate((repo_x, repo_y)):
        root_id = _root_id_for(pdir)
        key = (pdir, stamp_rel)
        if key not in backups:
            _, stamp_path = _resolve_repo_relative_path(
                pdir, stamp_rel, field_name="graphify_stamp_target", os_=os_, expected_root_identity=root_id
            )
            orig_stamp = stamp_path.read_bytes() if stamp_path.exists() and stamp_path.is_file() else None
            orig_sha = digest_bytes(orig_stamp) if orig_stamp is not None else None
            backups[key] = (orig_stamp, orig_sha)
            if written_hashes is not None:
                written_hashes[(pdir, stamp_rel)] = orig_sha
            if orig_stamp is not None or (pdir / "graphify-out" / "graph.json").exists():
                allowed_temp_rels[pdir].append(stamp_rel)
            bkp_rel = f"repo{r_idx}_{len(backups)}.bak"
            if orig_stamp is not None:
                _atomic_write_bytes(backup_dir / bkp_rel, orig_stamp)
            journal_entries.append(
                {
                    "repo_index": r_idx,
                    "rel_path": stamp_rel,
                    "pre_existed": orig_stamp is not None,
                    "backup_rel": bkp_rel if orig_stamp is not None else None,
                    "orig_sha256": orig_sha,
                }
            )
            last_journal_doc = _sync_journal_state("pending")
            _atomic_write_bytes(journal_path, canonical_json(last_journal_doc))
    return allowed_temp_rels, last_journal_doc


def _merge_journal_recovery_state(
    fallback_doc: Mapping[str, JsonValue] | None,
    disk_doc: Mapping[str, JsonValue] | None,
) -> dict[str, JsonValue]:
    """Union valid recovery mappings across fallback and disk journals, quarantining malformed records."""
    merged_baselines: dict[str, JsonValue] = {}
    quarantined_records: list[JsonValue] = []

    def _collect_baselines(src: Mapping[str, JsonValue] | None, *, is_disk: bool) -> None:
        if not isinstance(src, Mapping) or "repo_baselines" not in src:
            return
        raw_bases = src.get("repo_baselines")
        if not isinstance(raw_bases, Mapping):
            if is_disk:
                quarantined_records.append({"field": "repo_baselines", "raw": raw_bases})
            return
        for rk, rv in raw_bases.items():
            if not isinstance(rk, str) or not isinstance(rv, Mapping):
                if is_disk:
                    quarantined_records.append({"field": "repo_baselines", "key": rk, "raw": rv})
                continue
            if not rv:
                continue
            if any(not isinstance(bk, str) or not isinstance(bv, str) for bk, bv in rv.items()):
                if is_disk:
                    quarantined_records.append({"field": "repo_baselines", "key": rk, "raw": rv})
                continue
            if rk not in merged_baselines:
                merged_baselines[rk] = {str(bk): str(bv) for bk, bv in rv.items()}

    _collect_baselines(fallback_doc, is_disk=False)
    _collect_baselines(disk_doc, is_disk=True)

    def _is_valid_entry(rec: Mapping[str, Any], *, field: str) -> bool:
        idx = rec.get("repo_index")
        rel = rec.get("rel_path")
        if not (isinstance(idx, int) and not isinstance(idx, bool) and idx in (0, 1)):
            return False
        if not (isinstance(rel, str) and bool(rel)):
            return False
        if field == "entries":
            if "pre_existed" in rec and not isinstance(rec["pre_existed"], bool):
                return False
            if "backup_rel" in rec and rec["backup_rel"] is not None and not isinstance(rec["backup_rel"], str):
                return False
            if "orig_sha256" in rec and rec["orig_sha256"] is not None and not isinstance(rec["orig_sha256"], str):
                return False
        return True

    def _is_complete_entry(rec: Mapping[str, JsonValue]) -> bool:
        if rec.get("pre_existed") is False:
            return rec.get("orig_sha256") is None and rec.get("backup_rel") is None
        return (
            rec.get("pre_existed") is True
            and isinstance(rec.get("orig_sha256"), str)
            and isinstance(rec.get("backup_rel"), str)
        )

    def _merge_records(field: str, *, prefer_backup: bool = False) -> list[JsonValue]:
        by_key: dict[tuple[int, str], dict[str, JsonValue]] = {}
        order: list[tuple[int, str]] = []
        for is_disk, src in ((False, fallback_doc), (True, disk_doc)):
            if not isinstance(src, Mapping) or field not in src:
                continue
            raw_list = src.get(field)
            if not isinstance(raw_list, list):
                if is_disk:
                    quarantined_records.append({"field": field, "raw": raw_list})
                continue
            for item in raw_list:
                if (
                    not isinstance(item, Mapping)
                    or any(not isinstance(k, str) for k in item)
                    or not _is_valid_entry(item, field=field)
                ):
                    if is_disk:
                        quarantined_records.append({"field": field, "raw": item})
                    continue
                rec: dict[str, JsonValue] = {str(k): v for k, v in item.items()}
                rec_key = (cast(int, rec["repo_index"]), cast(str, rec["rel_path"]))
                if rec_key not in by_key:
                    by_key[rec_key] = rec
                    order.append(rec_key)
                elif prefer_backup and not _is_complete_entry(by_key[rec_key]) and _is_complete_entry(rec):
                    by_key[rec_key] = rec
        return [by_key[k] for k in order]

    merged: dict[str, JsonValue] = {
        "repo_baselines": merged_baselines,
        "created_dirs": _merge_records("created_dirs"),
        "task_artifacts": _merge_records("task_artifacts"),
        "entries": _merge_records("entries", prefer_backup=True),
    }
    if quarantined_records:
        merged["quarantined_records"] = quarantined_records
    return merged


def _cleanup_native_repo_files(
    *,
    repo_x: Path,
    repo_y: Path,
    os_: Any,
    journal_path: Path,
    backups: dict[tuple[Path, str], tuple[bytes | None, str | None]],
    created_dirs: Sequence[tuple[Path, str]],
    artifact_rels: Sequence[tuple[Path, str]],
    repo_baselines: Mapping[str, Mapping[str, str]] | None = None,
    extra_harness_paths: Sequence[str] = (),
    expected_root_identities: Mapping[str, str] | None = None,
    fallback_journal_doc: Mapping[str, JsonValue] | None = None,
    allowed_temp_rels_by_repo: Mapping[Path, Sequence[str]] | None = None,
    expected_written_hashes: Mapping[tuple[Path, str], str | None] | None = None,
    expected_artifact_digests: Mapping[tuple[Path, str], str] | None = None,
) -> None:
    """Validate approved baseline BEFORE mutating disk, then restore/remove via per-retry revalidation."""
    errors: list[str] = []
    role_for_repo: dict[Path, str] = {repo_x: "repo_x", repo_y: "repo_y"}
    blocked_repos: set[Path] = set()

    def _root_id_for(pdir: Path) -> str | None:
        if expected_root_identities is None:
            return None
        return expected_root_identities.get(role_for_repo[pdir])

    def _baseline_for(pdir: Path) -> tuple[str | None, str | None]:
        base = repo_baselines.get(role_for_repo[pdir]) if repo_baselines is not None else None
        exp_head = str(base["git_head"]) if base and "git_head" in base else None
        exp_tree = str(base["git_tree"]) if base and "git_tree" in base else None
        return exp_head, exp_tree

    for role, rdir in (("repo_x", repo_x), ("repo_y", repo_y)):
        base = repo_baselines.get(role) if repo_baselines is not None else None
        if base and "git_head" in base and "git_tree" in base:
            owned: set[str] = set((allowed_temp_rels_by_repo or {}).get(rdir, ()))
            for rd, art_rel in artifact_rels:
                if rd == rdir:
                    owned.add(art_rel.replace("\\", "/"))
            for (bd, br), _ in backups.items():
                if bd == rdir:
                    owned.add(br.replace("\\", "/"))
            try:
                verify_pre_cleanup_checkout_state(
                    rdir,
                    role=role,
                    expected_head=str(base["git_head"]),
                    expected_tree=str(base["git_tree"]),
                    expected_root_identity=_root_id_for(rdir),
                    os_=os_,
                    allowed_rels=owned,
                )
            except (OSError, ValueError, subprocess.CalledProcessError) as exc:
                errors.append(f"{role} pre-cleanup identity/baseline check failed: {type(exc).__name__}")
                blocked_repos.add(rdir)

    for rdir, art_rel in artifact_rels:
        if rdir in blocked_repos:
            continue
        exp_head, exp_tree = _baseline_for(rdir)
        try:
            _unlink_pinned_repo_artifact(
                rdir,
                artifact_rel_path=art_rel,
                os_=os_,
                role=role_for_repo[rdir],
                expected_head=exp_head,
                expected_tree=exp_tree,
                expected_root_identity=_root_id_for(rdir),
                expected_digest=(
                    expected_artifact_digests.get((rdir, art_rel))
                    if expected_artifact_digests is not None
                    else None
                ),
                enforce_ownership=expected_artifact_digests is not None,
            )
        except (OSError, ValueError) as exc:
            errors.append(f"artifact cleanup failed: {type(exc).__name__}")
    for (rdir, rel_path), (orig_bytes, orig_sha) in reversed(list(backups.items())):
        if rdir in blocked_repos:
            continue
        rid = _root_id_for(rdir)
        exp_head, exp_tree = _baseline_for(rdir)
        role_name = role_for_repo[rdir]
        try:
            def _restore_target(
                repo_d: Path = rdir,
                rel_p: str = rel_path,
                b: bytes | None = orig_bytes,
                exp_sha: str | None = orig_sha,
                root_id: str | None = rid,
                r_head: str | None = exp_head,
                r_tree: str | None = exp_tree,
                r_role: str = role_name,
            ) -> None:
                if r_head is not None or r_tree is not None or root_id is not None:
                    verify_repo_baseline_pinned(
                        repo_d,
                        role=r_role,
                        expected_head=r_head,
                        expected_tree=r_tree,
                        expected_root_identity=root_id,
                        os_=os_,
                    )
                _, cur_target = _resolve_repo_relative_path(
                    repo_d, rel_p, field_name="bootstrap_restore", os_=os_, expected_root_identity=root_id
                )
                if expected_written_hashes is not None:
                    exp_state_sha = expected_written_hashes.get((repo_d, rel_p), exp_sha)
                    if exp_state_sha is None:
                        if cur_target.exists():
                            raise ValueError(f"bootstrap target modified outside run: {rel_p}")
                    else:
                        if not cur_target.exists():
                            raise ValueError(f"bootstrap target deleted outside run: {rel_p}")
                        if not cur_target.is_file() or digest_bytes(cur_target.read_bytes()) != exp_state_sha:
                            raise ValueError(f"bootstrap target modified outside run: {rel_p}")
                if b is None:
                    cur_target.unlink(missing_ok=True)
                else:
                    cur_target.write_bytes(b)
                    _, post_target = _resolve_repo_relative_path(
                        repo_d, rel_p, field_name="bootstrap_restore", os_=os_, expected_root_identity=root_id
                    )
                    if exp_sha is not None and digest_bytes(post_target.read_bytes()) != exp_sha:
                        raise ValueError("restored file digest mismatch")

            _retry_fs_op(_restore_target)
        except (OSError, ValueError) as exc:
            errors.append(f"bootstrap restore failed: {type(exc).__name__}")
    for rdir, rel_dir in sorted(created_dirs, key=lambda item: len(Path(item[1]).parts), reverse=True):
        if rdir in blocked_repos:
            continue
        rid = _root_id_for(rdir)
        exp_head, exp_tree = _baseline_for(rdir)
        role_name = role_for_repo[rdir]
        try:
            def _prune_dir(
                repo_d: Path = rdir,
                rel_d: str = rel_dir,
                root_id: str | None = rid,
                r_head: str | None = exp_head,
                r_tree: str | None = exp_tree,
                r_role: str = role_name,
            ) -> None:
                if r_head is not None or r_tree is not None or root_id is not None:
                    verify_repo_baseline_pinned(
                        repo_d,
                        role=r_role,
                        expected_head=r_head,
                        expected_tree=r_tree,
                        expected_root_identity=root_id,
                        os_=os_,
                    )
                cur_dir = _resolve_repo_dir_for_prune(repo_d, rel_d, os_=os_, expected_root_identity=root_id)
                if cur_dir is not None and not any(cur_dir.iterdir()):
                    cur_dir.rmdir()

            _retry_fs_op(_prune_dir)
        except (OSError, ValueError) as exc:
            errors.append(f"dir prune failed: {type(exc).__name__}")
    for role, rdir in (("repo_x", repo_x), ("repo_y", repo_y)):
        if rdir in blocked_repos:
            continue
        try:
            base = repo_baselines.get(role) if repo_baselines is not None else None
            _check_clean_git_tree_strict(
                rdir.resolve(strict=True),
                role=role,
                extra_harness_paths=extra_harness_paths,
                expected_head=str(base["git_head"]) if base and "git_head" in base else None,
                expected_tree=str(base["git_tree"]) if base and "git_tree" in base else None,
                expected_root_identity=_root_id_for(rdir),
                os_=os_,
            )
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            errors.append(f"{role} not clean after cleanup: {type(exc).__name__}")
    if journal_path.parent.exists():
        disk_doc: Mapping[str, JsonValue] | None = None
        if journal_path.exists():
            with contextlib.suppress(OSError, ValueError, json.JSONDecodeError):
                loaded = json.loads(journal_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    disk_doc = loaded
        preserved = _merge_journal_recovery_state(fallback_journal_doc, disk_doc)
        preserved["status"] = "cleaned" if not errors else "cleanup_failed"
        preserved["error_count"] = len(errors)
        if errors:
            preserved["errors"] = cast(list[JsonValue], errors)
        _atomic_write_bytes(journal_path, canonical_json(preserved))
    if errors:
        raise RuntimeError(f"native checkout cleanup/restore failed ({len(errors)}): {errors[0]}")


def _build_served_ack_payloads(
    task_id: str,
    loaded_ref: SkillRef,
    served_data: Mapping[str, Any],
) -> tuple[list[JsonValue], list[JsonValue]]:
    """Build deterministic ``read_acks`` and ``applied_refs`` from served ``get_artifact`` output."""
    res_digs: list[JsonValue] = [
        {"name": str(r["name"]), "digest": str(r["digest"])}
        for r in cast(list[dict[str, Any]], served_data["resources"])
    ]
    read_acks: list[JsonValue] = [
        {
            "served_receipt_id": str(served_data["served_receipt_id"]),
            "task_id": task_id,
            "artifact_id": loaded_ref.skill_id,
            "revision_epoch": loaded_ref.revision_epoch,
            "revision": loaded_ref.revision,
            "resource_digests": res_digs,
            "artifact_kind": "skill",
            "artifact_digest": loaded_ref.digest,
        }
    ]
    applied_refs: list[JsonValue] = [
        ObjectRef(
            "skill",
            loaded_ref.skill_id,
            loaded_ref.revision,
            loaded_ref.digest,
            loaded_ref.revision_epoch,
        ).to_dict()
    ]
    return read_acks, applied_refs


def _deliveries_ids_for_principal(store_db: Path, *, repo_id: str, principal_id: str) -> set[str]:
    with contextlib.closing(sqlite3.connect(store_db)) as conn:
        rows = conn.execute(
            "SELECT delivery_id FROM skill_deliveries WHERE repo_id = ? AND principal_id = ?",
            (repo_id, principal_id),
        ).fetchall()
    return {str(r[0]) for r in rows}


def _wait_for_unique_new_delivery(
    store_db: Path,
    *,
    repo_id: str,
    principal_id: str,
    previous_ids: AbstractSet[str],
    timeout_s: float = 5.0,
) -> tuple[str, str]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        with contextlib.closing(sqlite3.connect(store_db)) as conn:
            rows = conn.execute(
                "SELECT delivery_id, task_id FROM skill_deliveries "
                "WHERE repo_id = ? AND principal_id = ? ORDER BY rowid DESC",
                (repo_id, principal_id),
            ).fetchall()
        new_rows = [(str(r[0]), str(r[1])) for r in rows if str(r[0]) not in previous_ids]
        if len(new_rows) == 1:
            return new_rows[0]
        if len(new_rows) > 1:
            raise AssertionError(f"expected single bound delivery on {repo_id}, saw {len(new_rows)}")
        time.sleep(0.05)
    raise RuntimeError(f"timed out waiting for unique delivery on {repo_id}")


def _run_fixture_skill_roundtrip(
    *,
    python_exe: Path,
    profile_path: Path,
    repo_dir: Path,
    check_name: str,
    title: str,
    tag: str,
    create_skill: bool,
    skill_ref_to_load: SkillRef | None = None,
    variant_of: SkillRef | None = None,
) -> dict[str, Any]:
    with McpStdioClient(python_exe=python_exe, profile_path=profile_path, cwd=repo_dir, repo_root=_REPO_ROOT) as mcp:
        prep = mcp.call_tool(
            "prepare_task",
            {
                "schema_version": SCHEMA_VERSION,
                "mode": "work",
                "description": f"Run {check_name} check ({tag})",
                "idempotency_key": f"idem-m2-prep-{tag}-0001",
            },
        )
        _require(prep["ok"] is True, f"fixture prepare_task failed: {prep}")
        pdata = cast(dict[str, Any], prep["data"])
        task_id = str(pdata["task_id"])
        delivery_id = str(pdata["delivery_id"])
        ws_id = str(pdata["workspace_id"])
        chk_id = str(pdata["checkout_id"])
        nominated = cast(list[dict[str, Any]], pdata.get("skills", []))

        served_data: dict[str, Any] | None = None
        loaded_ref: SkillRef | None = skill_ref_to_load
        if loaded_ref is not None:
            match_item = next((s for s in nominated if s.get("id") == loaded_ref.skill_id), None)
            if match_item is not None:
                loaded_ref = SkillRef(
                    skill_id=str(match_item["id"]),
                    revision=int(match_item["revision"]),
                    digest=str(match_item["digest"]),
                    revision_epoch=int(match_item.get("revision_epoch", 0)),
                )
            got = mcp.call_tool(
                "get_artifact",
                {
                    "schema_version": SCHEMA_VERSION,
                    "kind": "skill",
                    "workspace_id": ws_id,
                    "task_id": task_id,
                    "delivery_id": delivery_id,
                    "skill_ref": loaded_ref.to_dict(),
                    "level": "L1",
                    "idempotency_key": f"idem-m2-get-{tag}-0001",
                },
            )
            _require(got["ok"] is True, f"fixture get_artifact failed: {got}")
            served_data = cast(dict[str, Any], got["data"])

        # Perform actual deterministic file fix + verification in repo
        (repo_dir / "state.json").write_text(
            '{"schema_version": 2, "mode": "strict", "status": "ok"}\n', encoding="utf-8"
        )
        chk_ok, chk_out, state_sha = _verify_repo_check(repo_dir, check_name, python_exe)
        _require(chk_ok, f"fixture repo check failed: {chk_out}")

        created_ref: SkillRef | None = None
        family_id: str | None = None
        variant_id: str | None = None
        if create_skill:
            draft: dict[str, JsonValue] = {
                "title": title,
                "when_to_use": "When a repo config check requires schema_version 2 strict status ok in state.json",
                "procedure": (
                    "1. Update state.json to schema_version=2, mode='strict', status='ok'. "
                    "2. Run check script."
                ),
                "pitfalls": "Do not leave schema_version=1 or omit mode='strict'.",
                "verification": f"Run {check_name} and assert CHECK_PASS.",
                "tags": ["json", "schema-v2", "state-migration"],
                "adopt": variant_of is None,
            }
            if variant_of is not None:
                draft["variant_of"] = variant_of.to_dict()
            sub = mcp.call_tool(
                "submit_episode",
                {
                    "schema_version": SCHEMA_VERSION,
                    "task_id": task_id,
                    "session_id": f"sess-{tag}",
                    "workspace_id": ws_id,
                    "checkout_id": chk_id,
                    "evidence": [],
                    "idempotency_key": f"idem-m2-sub-{tag}-0001",
                    "skill_draft": draft,
                },
            )
            _require(sub["ok"] is True, f"fixture submit_episode failed: {sub}")
            sdata = cast(dict[str, Any], sub["data"])
            created_ref = SkillRef.from_dict(sdata["skill_ref"])
            family_id = str(sdata["family_id"])
            variant_id = str(sdata["variant_id"])

        read_acks: list[JsonValue] = []
        applied_refs: list[JsonValue] = []
        if served_data is not None and loaded_ref is not None:
            read_acks, applied_refs = _build_served_ack_payloads(task_id, loaded_ref, served_data)
        out = mcp.call_tool(
            "record_outcome",
            {
                "schema_version": SCHEMA_VERSION,
                "workspace_id": ws_id,
                "delivery_id": delivery_id,
                "outcome": "success",
                "applied_refs": applied_refs,
                "read_acks": read_acks,
                "idempotency_key": f"idem-m2-out-{tag}-0001",
            },
        )
        _require(out["ok"] is True, f"fixture record_outcome failed: {out}")
        return {
            "task_id": task_id,
            "delivery_id": delivery_id,
            "nominated_ids": [str(s["id"]) for s in nominated],
            "served_receipt_id": str(served_data["served_receipt_id"]) if served_data else None,
            "created_ref": created_ref,
            "family_id": family_id,
            "variant_id": variant_id,
            "check_passed": chk_ok,
            "state_sha256": state_sha,
        }


def _wait_for_skill_by_scope(
    store_db: Path, *, scope: str, repo_key: str, title_substr: str, timeout_s: float = 5.0
) -> tuple[SkillRef, str, str]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        with contextlib.closing(sqlite3.connect(store_db)) as conn:
            row = conn.execute(
                "SELECT skill_id, revision_epoch, revision, digest, family_id, variant_key "
                "FROM skill_revisions WHERE scope = ? AND repo_key = ? AND title LIKE ? AND status = 'active' "
                "ORDER BY created_at DESC LIMIT 1",
                (scope, repo_key, f"%{title_substr}%"),
            ).fetchone()
            if row is not None:
                ref = SkillRef(
                    skill_id=str(row[0]),
                    revision_epoch=int(row[1]),
                    revision=int(row[2]),
                    digest=str(row[3]),
                )
                return ref, str(row[4]), str(row[5])
        time.sleep(0.05)
    raise RuntimeError(f"timed out waiting for skill ({scope}, {repo_key}, {title_substr})")


def _wait_for_latest_delivery(
    store_db: Path, *, repo_id: str, principal_id: str, min_count: int = 1, timeout_s: float = 5.0
) -> tuple[str, str]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        with contextlib.closing(sqlite3.connect(store_db)) as conn:
            rows = conn.execute(
                "SELECT delivery_id, task_id FROM skill_deliveries "
                "WHERE repo_id = ? AND principal_id = ? ORDER BY rowid DESC",
                (repo_id, principal_id),
            ).fetchall()
            if len(rows) >= min_count:
                return str(rows[0][0]), str(rows[0][1])
        time.sleep(0.05)
    raise RuntimeError(f"timed out waiting for delivery on {repo_id}")


_PWSH_SHELLS = frozenset({"pwsh", "powershell"})
_POSIX_SHELLS = frozenset({"bash", "sh"})
_CMD_SHELLS = frozenset({"cmd"})
_ALL_SHELL_WRAPPERS = _PWSH_SHELLS | _POSIX_SHELLS | _CMD_SHELLS
_POSIX_ALLOWED_WRAPPERS = frozenset({"bash", "sh", "pwsh"})
_POSIX_NOARG_FLAGS = frozenset({"-l", "-i", "-e", "-u", "-x", "-f", "-p", "--login", "--noprofile", "--norc"})
_PWSH_NOARG_FLAGS = frozenset({"-nologo", "-noprofile", "-noninteractive", "-sta", "-mta", "-nop", "-noni", "-nol"})
_PWSH_EXEC_POLICIES = frozenset({"bypass", "remotesigned", "allsigned", "unrestricted", "default", "restricted"})
_CMD_NOARG_FLAGS = frozenset(
    {"/d", "/a", "/u", "/q", "/s", "/e:on", "/e:off", "/f:on", "/f:off", "/v:on", "/v:off"}
)
def _build_graphify_cli_re(
    *,
    launcher_quotes: tuple[str, ...],
    allow_env_prefix: bool,
    allow_spaced_quoted_launcher: bool = True,
) -> re.Pattern[str]:
    """Compile launcher pattern enforcing ASCII space boundaries, non-UNC paths, and shell-appropriate quoting."""
    env_pat = r"(?:[A-Za-z_][A-Za-z0-9_]*=[A-Za-z0-9_.:@/\\~+-]+ +)*" if allow_env_prefix else ""
    py_suf = r"python(?:\d+(?:\.\d+)*)?(?:\.exe)?"
    gr_suf = r"graphify(?:\.exe)?"
    alts: list[str] = [
        rf"(?:[A-Za-z0-9_.:@/\\~+-]+[/\\])?{py_suf} +-m +graphify",
        rf"(?:[A-Za-z0-9_.:@/\\~+-]+[/\\])?{gr_suf}",
    ]
    for q in launcher_quotes:
        q_chars = rf"[^{q}]*" if allow_spaced_quoted_launcher else r"[A-Za-z0-9_.:@/\\~+-]+"
        alts.append(rf"{q}(?:{q_chars}[/\\])?{py_suf}{q} +-m +graphify")
        alts.append(rf"{q}(?:{q_chars}[/\\])?{gr_suf}{q}")
    return re.compile(
        rf"^ *{env_pat}(?:uv +run(?: +--offline)? +)?"
        rf"(?!['\"]?[/\\]{{2}})(?:{'|'.join(alts)}) +(?:query|path|explain|update)(?: |$)",
        re.ASCII,
    )


_GRAPHIFY_CLI_SEGMENT_RE = _build_graphify_cli_re(launcher_quotes=('"', "'"), allow_env_prefix=True)
_GRAPHIFY_CLI_CMD_RE = _build_graphify_cli_re(
    launcher_quotes=('"',), allow_env_prefix=False, allow_spaced_quoted_launcher=False
)
_GRAPHIFY_CLI_PWSH_UNQUOTED_RE = _build_graphify_cli_re(launcher_quotes=(), allow_env_prefix=False)
_GRAPHIFY_CLI_PWSH_AMP_RE = _build_graphify_cli_re(launcher_quotes=('"', "'"), allow_env_prefix=False)
_SMART_QUOTES = frozenset("\u2018\u2019\u201a\u201b\u201c\u201d\u201e\u201f\u2032\u2033\u2039\u203a\u00ab\u00bb")
_SHELL_METACHARACTERS = frozenset(";|&$`<>#\r\n(){}%!^") | _SMART_QUOTES


def _is_zero_int(val: Any) -> bool:
    """Return True iff ``val`` is an explicit integer zero (rejecting ``bool``, ``float``, and ``str``)."""
    return isinstance(val, int) and not isinstance(val, bool) and val == 0


def _split_leading_token(text: str) -> tuple[str, str] | None:
    """Split ``text`` into ``(unquoted_first_token, remainder)`` on ASCII space only, or None if invalid."""
    s = text.lstrip(" ")
    if not s:
        return None
    if s[0] in ('"', "'"):
        q = s[0]
        end = s.find(q, 1)
        if end < 1:
            return None
        rest = s[end + 1 :]
        if rest and rest[0] != " ":
            return None
        return s[1:end], rest.lstrip(" ")
    parts = s.split(" ", 1)
    return parts[0], (parts[1].lstrip(" ") if len(parts) > 1 else "")


def _is_single_outer_quoted(text: str) -> bool:
    """Return True iff ``text`` has matching outer quotes with no same quote closing before the end."""
    if len(text) < 2 or text[0] not in ("'", '"') or text[-1] != text[0]:
        return False
    outer = text[0]
    return all(text[idx] != outer for idx in range(1, len(text) - 1))


def _unwrap_cmd_c_quotes(inner: str, *, saw_s: bool) -> str | None:
    """Apply Windows cmd.exe ``/c`` and ``/s`` quote stripping statically (fail closed on spaced Rule-1 launchers)."""
    s = inner.strip(" ")
    if not s.startswith('"'):
        return s
    quotes = [idx for idx, ch in enumerate(s) if ch == '"']
    if len(quotes) < 2:
        return None
    if not saw_s and len(quotes) == 2 and quotes[0] == 0:
        between = s[1 : quotes[1]]
        if " " in between:
            return None
    last_q = quotes[-1]
    return (s[1:last_q] + s[last_q + 1 :]).strip(" ")


def _unwrap_shell_command(body: str, *, is_windows: bool | None = None) -> str | None:
    """Unwrap one strict recognized shell wrapper to its executed command, or return None on invalid wrapper flags."""
    if _has_control_or_newline(body):
        return None
    lead = _split_leading_token(body)
    if lead is None:
        return body
    raw_exe, rest = lead
    if raw_exe.startswith(("\\\\", "//", "/\\", "\\/")):
        return None
    win = (os.name == "nt") if is_windows is None else is_windows
    if win:
        exe_name = ntpath.basename(raw_exe).lower()
        shell_stem = exe_name[:-4] if exe_name.endswith(".exe") else exe_name
        allowed_shells = _ALL_SHELL_WRAPPERS
    else:
        if "\\" in raw_exe:
            return None
        shell_stem = posixpath.basename(raw_exe)
        allowed_shells = _POSIX_ALLOWED_WRAPPERS
    if shell_stem not in allowed_shells:
        return body

    if shell_stem in _POSIX_SHELLS:
        while rest:
            step = _split_leading_token(rest)
            if step is None:
                return None
            flag, after = step
            if flag in ("-c", "-lc") or (
                flag.startswith("-")
                and not flag.startswith("--")
                and len(flag) >= 2
                and flag.endswith("c")
                and all(ch in "lieuxfp" for ch in flag[1:-1])
            ):
                inner = after.strip(" ")
                if not _is_single_outer_quoted(inner):
                    return None
                return inner[1:-1].strip(" ")
            if flag in _POSIX_NOARG_FLAGS:
                rest = after
                continue
            return None
        return None

    if shell_stem in _PWSH_SHELLS:
        while rest:
            step = _split_leading_token(rest)
            if step is None:
                return None
            flag_raw, after = step
            flag = flag_raw.lower()
            if flag in ("-command", "-c"):
                inner = after.strip(" ")
                if inner and inner[0] in ("'", '"'):
                    if not _is_single_outer_quoted(inner):
                        return None
                    inner = inner[1:-1].strip(" ")
                had_amp = bool(re.match(r"^ *& +", inner))
                if had_amp:
                    inner = re.sub(r"^ *& +", "", inner, count=1).strip(" ")
                pwsh_re = _GRAPHIFY_CLI_PWSH_AMP_RE if had_amp else _GRAPHIFY_CLI_PWSH_UNQUOTED_RE
                if not pwsh_re.match(inner):
                    return None
                return inner
            if flag in _PWSH_NOARG_FLAGS:
                rest = after
                continue
            if flag in ("-executionpolicy", "-ep"):
                val_step = _split_leading_token(after)
                if val_step is None or val_step[0].lower() not in _PWSH_EXEC_POLICIES:
                    return None
                rest = val_step[1]
                continue
            return None
        return None

    saw_s = False
    while rest:
        step = _split_leading_token(rest)
        if step is None:
            return None
        flag_raw, after = step
        flag = flag_raw.lower()
        if flag == "/c":
            inner_cmd = _unwrap_cmd_c_quotes(after, saw_s=saw_s)
            if inner_cmd is None or not _GRAPHIFY_CLI_CMD_RE.match(inner_cmd):
                return None
            return inner_cmd
        if flag in _CMD_NOARG_FLAGS:
            if flag == "/s":
                saw_s = True
            rest = after
            continue
        return None
    return None


def _has_control_or_newline(text: str) -> bool:
    """Return True if ``text`` contains any ASCII control char (< 32, DEL 127) or non-ASCII whitespace."""
    return any(ord(ch) < 32 or ord(ch) == 127 or (ch.isspace() and ch != " ") for ch in text)


def _has_disallowed_shell_syntax(text: str) -> bool:
    """Return True if ``text`` contains shell metacharacters, control chars, or unbalanced quotes."""
    if _has_control_or_newline(text):
        return True
    quote: str | None = None
    for ch in text:
        if ch in _SHELL_METACHARACTERS:
            return True
        if quote is not None:
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
    return quote is not None


def _command_invokes_graphify(command: str) -> bool:
    """Return True iff ``command`` is a single direct unchained ``graphify (query|path|explain|update)`` call."""
    if not command or _has_control_or_newline(command):
        return False
    raw = command.strip(" ")
    if not raw:
        return False
    body = _unwrap_shell_command(raw)
    if body is None or not body or not _GRAPHIFY_CLI_SEGMENT_RE.match(body):
        return False
    return not _has_disallowed_shell_syntax(body)


def _transcript_ran_graphify(res: Any) -> bool:
    """Return True iff host run succeeded and recorded an explicit non-error single ``graphify`` CLI invocation."""
    if not isinstance(res, Mapping) or not _is_zero_int(res.get("returncode")):
        return False
    parsed = res.get("parsed")
    if not isinstance(parsed, Mapping):
        return False
    ok_tool_ids: set[str] = set()
    for tr in cast(list[Any], parsed.get("tool_results") or []):
        if (
            isinstance(tr, Mapping)
            and isinstance(tr.get("tool_use_id"), str)
            and tr["tool_use_id"]
            and tr.get("is_error") is False
        ):
            ok_tool_ids.add(tr["tool_use_id"])
    for tu in cast(list[Any], parsed.get("tool_uses") or []):
        if (
            isinstance(tu, Mapping)
            and tu.get("name") == "Bash"
            and isinstance(tu.get("id"), str)
            and tu["id"] in ok_tool_ids
        ):
            inp = tu.get("input")
            if isinstance(inp, Mapping) and _command_invokes_graphify(str(inp.get("command", ""))):
                return True
    for ce in cast(list[Any], parsed.get("command_executions") or []):
        if (
            isinstance(ce, Mapping)
            and _is_zero_int(ce.get("exit_code"))
            and ce.get("status") == "completed"
            and _command_invokes_graphify(str(ce.get("command", "")))
        ):
            return True
    return False


def _verify_criterion4_vu_mcp_calls(
    vu_calls: Sequence[Mapping[str, Any]],
    *,
    vu_task: str,
    vu_deliv: str,
    s_var_ref: SkillRef,
    served_rid: str,
) -> None:
    """Verify Criterion 4 Codex session executed completed superbrain MCP calls matching exact delivery/task."""
    prep_ok = False
    get_ok = False
    out_ok = False
    for c in vu_calls:
        if c.get("server") != "superbrain":
            continue
        if c.get("error") is not None:
            continue
        status = c.get("status")
        if status is not None and status != "completed":
            continue
        payload = extract_codex_mcp_tool_payload(c)
        if not isinstance(payload, Mapping) or payload.get("ok") is not True:
            continue
        tool_name = c.get("tool")
        if tool_name == "prepare_task":
            pdata = payload.get("data")
            if (
                isinstance(pdata, Mapping)
                and pdata.get("task_id") == vu_task
                and pdata.get("delivery_id") == vu_deliv
            ):
                prep_ok = True
        elif tool_name == "get_artifact":
            args = c.get("arguments")
            pdata = payload.get("data")
            if not isinstance(args, Mapping) or not isinstance(pdata, Mapping):
                continue
            sr = args.get("skill_ref")
            if not isinstance(sr, Mapping):
                continue
            rev = sr.get("revision")
            if (
                args.get("delivery_id") == vu_deliv
                and args.get("task_id") == vu_task
                and (sr.get("id") == s_var_ref.skill_id or sr.get("skill_id") == s_var_ref.skill_id)
                and isinstance(rev, int)
                and not isinstance(rev, bool)
                and rev == s_var_ref.revision
                and sr.get("digest") == s_var_ref.digest
                and pdata.get("served_receipt_id") == served_rid
                and isinstance(pdata.get("resources"), list)
                and len(pdata["resources"]) > 0
            ):
                get_ok = True
        elif tool_name == "record_outcome":
            args = c.get("arguments")
            if not isinstance(args, Mapping) or args.get("delivery_id") != vu_deliv:
                continue
            applied = args.get("applied_refs")
            acks = args.get("read_acks")
            if not isinstance(applied, list) or not isinstance(acks, list):
                continue
            has_applied = any(
                isinstance(ar, Mapping)
                and (ar.get("id") == s_var_ref.skill_id or ar.get("skill_id") == s_var_ref.skill_id)
                and isinstance(ar.get("revision"), int)
                and not isinstance(ar.get("revision"), bool)
                and ar.get("revision") == s_var_ref.revision
                and ar.get("digest") == s_var_ref.digest
                for ar in applied
            )
            has_ack = any(
                isinstance(ra, Mapping)
                and ra.get("task_id") == vu_task
                and ra.get("served_receipt_id") == served_rid
                for ra in acks
            )
            if has_applied and has_ack:
                out_ok = True
    _require(
        prep_ok,
        f"Criterion 4 vu_run did not itself return ok prepare_task for task_id={vu_task}/delivery_id={vu_deliv}",
    )
    _require(
        get_ok,
        f"Criterion 4 vu_run did not itself complete get_artifact for {s_var_ref.skill_id} r{s_var_ref.revision}",
    )
    _require(
        out_ok,
        "Criterion 4 vu_run did not itself complete record_outcome for vu_deliv/vu_task",
    )


def _verify_criterion4_vu_invocation_and_receipts(
    store_db: Path,
    *,
    vu_calls: Sequence[Mapping[str, Any]],
    vu_deliv: str,
    vu_task: str,
    repo_id: str,
    principal_id: str,
    s_var_ref: SkillRef,
) -> tuple[bool, list[str]]:
    """Bind Criterion 4 DB delivery/served/ReadAck rows directly to ``vu_run`` MCP calls and verify full ReadAck."""
    vu_ev = _query_delivery_and_ack(store_db, delivery_id=vu_deliv, skill_id=s_var_ref.skill_id)
    _require(
        vu_ev.get("delivery") is not None
        and vu_ev["delivery"]["delivery_id"] == vu_deliv
        and vu_ev["delivery"]["task_id"] == vu_task
        and vu_ev["delivery"]["principal_id"] == principal_id
        and vu_ev.get("served") is not None
        and vu_ev.get("read_ack") is not None
        and vu_ev["read_ack"]["served_receipt_id"] == vu_ev["served"]["served_receipt_id"]
        and vu_ev["read_ack"]["task_id"] == vu_task,
        f"Criterion 4 delivery/task binding mismatch: {vu_ev}",
    )
    served_rid = str(vu_ev["served"]["served_receipt_id"])
    _verify_criterion4_vu_mcp_calls(
        vu_calls,
        vu_task=vu_task,
        vu_deliv=vu_deliv,
        s_var_ref=s_var_ref,
        served_rid=served_rid,
    )
    exp_vu_res = _query_expected_skill_resources(store_db, s_var_ref)
    vu_ok, vu_errs = verify_m2_read_ack(
        vu_ev,
        expected_delivery_id=vu_deliv,
        expected_task_id=vu_task,
        expected_repo_id=repo_id,
        expected_principal_id=principal_id,
        expected_skill_ref=s_var_ref,
        expected_resource_digests=exp_vu_res,
        expected_owner_id=_OWNER_ID,
    )
    _require(vu_ok, f"Criterion 4 variant ReadAck failed: {vu_errs}")
    return vu_ok, vu_errs


def run_m2_rehearsal(
    work_dir: Path,
    *,
    mode: Literal["fixture", "native"],
    output_path: Path | None = None,
    accepted_build_digests: AbstractSet[str] | None = None,
    native_task_spec: NativeRealTaskSpec | None = None,
) -> dict[str, JsonValue]:
    """Execute full SP4-5 M2 2-host rehearsal in ``fixture`` or live Windows ``native`` mode."""
    is_native = mode == "native"
    python_exe = Path(sys.executable).resolve()
    clock: Any = OffsetUtcClock() if is_native else FakeClock(dt.datetime(2026, 12, 9, 1, 0, tzinfo=dt.UTC))
    os_ = os_adapters(clock=clock)
    mono = os_.monotonic if is_native else FakeMonotonicClock()

    real_task_provenance: dict[str, JsonValue]
    native_root_identities: dict[str, str]
    if is_native:
        if native_task_spec is None:
            raise NativeTaskSpecError("mode='native' requires an explicit NativeRealTaskSpec")
        if sys.platform != "win32":
            raise RuntimeError("native M2 rehearsal requires Win32 O9 hosts")
        try:
            real_task_provenance = validate_native_real_task_spec(native_task_spec, work_dir=work_dir, os_=os_)
            repo_x = native_task_spec.repo_x_dir.resolve(strict=True)
            repo_y = native_task_spec.repo_y_dir.resolve(strict=True)
            native_root_identities = {
                "repo_x": stat_root_identity_token(repo_x, os_),
                "repo_y": stat_root_identity_token(repo_y, os_),
            }
        except NativeTaskSpecError:
            raise
        except (OSError, RuntimeError, ValueError, BrainError, subprocess.SubprocessError) as exc:
            raise NativeTaskSpecError(f"native checkout validation failed: {type(exc).__name__}") from exc
    else:
        if native_task_spec is not None:
            raise ValueError("native_task_spec is valid only when mode='native'")
        real_task_provenance = {
            "repo_origin_kind": "synthetic_fixture",
            "synthetic_repos_seeded": True,
        }
        native_root_identities = {}

    work_dir.mkdir(parents=True, exist_ok=True)
    os_.permissions.secure_directory(work_dir)

    data_root = work_dir / "data"
    tls_dir = work_dir / "tls"
    ssh_dir = work_dir / "ssh"
    prof_dir = work_dir / "profiles"
    repo_ctrl = work_dir / "repo-local-control"
    if not is_native:
        repo_x = work_dir / "repo-x"
        repo_y = work_dir / "repo-y"
        _seed_synthetic_repo(repo_x, "check_x.py", os_=os_)
        _seed_synthetic_repo(repo_y, "check_y.py", os_=os_)
    _seed_synthetic_repo(repo_ctrl, "check_ctrl.py", os_=os_)

    native_journal_path = work_dir / "native_bootstrap_journal.json"
    native_backups: dict[tuple[Path, str], tuple[bytes | None, str | None]] = {}
    native_created_dirs: list[tuple[Path, str]] = []
    native_artifact_rels: tuple[tuple[Path, str], ...] = (
        ((repo_x, native_task_spec.artifact_rel_path), (repo_y, native_task_spec.artifact_rel_path))
        if is_native and native_task_spec is not None
        else ()
    )
    native_extra_harness_paths: tuple[str, ...] = (
        (native_task_spec.artifact_rel_path, native_task_spec.kill_read_target_rel_path)
        if is_native and native_task_spec is not None
        else ()
    )
    native_repo_baselines: dict[str, dict[str, str]] = (
        {
            "repo_x": {
                "git_head": str(cast(Mapping[str, Any], real_task_provenance["repo_x"])["git_head"]),
                "git_tree": str(cast(Mapping[str, Any], real_task_provenance["repo_x"])["git_tree"]),
            },
            "repo_y": {
                "git_head": str(cast(Mapping[str, Any], real_task_provenance["repo_y"])["git_head"]),
                "git_tree": str(cast(Mapping[str, Any], real_task_provenance["repo_y"])["git_tree"]),
            },
        }
        if is_native
        else {}
    )
    cleanup_done = False

    allowed_temp_rels_by_repo: dict[Path, list[str]] = {}
    fallback_journal_doc: dict[str, JsonValue] = {}
    native_written_hashes: dict[tuple[Path, str], str | None] = {}
    native_owned_artifact_digests: dict[tuple[Path, str], str] = {}

    def _run_cleanup_once() -> bool:
        nonlocal cleanup_done
        if cleanup_done or not is_native:
            return True
        cleanup_done = True
        _cleanup_native_repo_files(
            repo_x=repo_x,
            repo_y=repo_y,
            os_=os_,
            journal_path=native_journal_path,
            backups=native_backups,
            created_dirs=native_created_dirs,
            artifact_rels=native_artifact_rels,
            repo_baselines=native_repo_baselines,
            extra_harness_paths=native_extra_harness_paths,
            expected_root_identities=native_root_identities,
            fallback_journal_doc=fallback_journal_doc,
            allowed_temp_rels_by_repo=allowed_temp_rels_by_repo,
            expected_written_hashes=native_written_hashes,
            expected_artifact_digests=native_owned_artifact_digests,
        )
        return True

    try:
        if is_native:
            allowed_temp_rels_by_repo, returned_journal_doc = _apply_native_bootstrap_with_journal(
                repo_x=repo_x,
                repo_y=repo_y,
                prof_dir=prof_dir,
                work_dir=work_dir,
                os_=os_,
                journal_path=native_journal_path,
                backups=native_backups,
                created_dirs=native_created_dirs,
                repo_baselines=native_repo_baselines,
                task_artifacts=native_artifact_rels,
                expected_root_identities=native_root_identities,
                written_hashes=native_written_hashes,
                journal_state=fallback_journal_doc,
            )
            fallback_journal_doc.clear()
            fallback_journal_doc.update(returned_journal_doc)
        else:
            for pdir in (repo_x, repo_y):
                cfg_p = prof_dir / "bootstrap-dummy.json"
                for tgt in (*plan_claude_bootstrap(checkout_root=pdir, profile_path=cfg_p).targets,
                            *plan_codex_bootstrap(checkout_root=pdir, profile_path=cfg_p).targets):
                    dest = pdir / Path(*tgt.rel_path.split("/"))
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_text(tgt.preview_text, encoding="utf-8")

        return _run_m2_rehearsal_inner(
            work_dir=work_dir,
            mode=mode,
            is_native=is_native,
            python_exe=python_exe,
            clock=clock,
            os_=os_,
            mono=mono,
            data_root=data_root,
            tls_dir=tls_dir,
            ssh_dir=ssh_dir,
            prof_dir=prof_dir,
            repo_x=repo_x,
            repo_y=repo_y,
            repo_ctrl=repo_ctrl,
            output_path=output_path,
            accepted_build_digests=accepted_build_digests,
            native_task_spec=native_task_spec,
            real_task_provenance=real_task_provenance,
            cleanup_native_fn=_run_cleanup_once,
            allowed_temp_rels_by_repo=allowed_temp_rels_by_repo,
            expected_root_identities=native_root_identities,
            owned_artifact_digests=native_owned_artifact_digests if is_native else None,
            written_hashes=native_written_hashes if is_native else None,
        )
    except BaseException as exc:
        if is_native and not cleanup_done:
            try:
                _run_cleanup_once()
            except RuntimeError as c_exc:
                exc.add_note(str(c_exc))
        raise
    finally:
        if is_native and not cleanup_done:
            _run_cleanup_once()


def _run_m2_rehearsal_inner(
    *,
    work_dir: Path,
    mode: Literal["fixture", "native"],
    is_native: bool,
    python_exe: Path,
    clock: Any,
    os_: Any,
    mono: Any,
    data_root: Path,
    tls_dir: Path,
    ssh_dir: Path,
    prof_dir: Path,
    repo_x: Path,
    repo_y: Path,
    repo_ctrl: Path,
    output_path: Path | None,
    accepted_build_digests: AbstractSet[str] | None,
    native_task_spec: NativeRealTaskSpec | None,
    real_task_provenance: dict[str, JsonValue],
    cleanup_native_fn: Any,
    allowed_temp_rels_by_repo: Mapping[Path, Sequence[str]] | None = None,
    expected_root_identities: Mapping[str, str] | None = None,
    owned_artifact_digests: dict[tuple[Path, str], str] | None = None,
    written_hashes: dict[tuple[Path, str], str | None] | None = None,
) -> dict[str, JsonValue]:
    """Run validated SP4-5 M2 rehearsal against fixture or external real git checkouts."""

    def _unlink_pinned_for(rdir: Path, role: str, art_rel: str) -> None:
        prov = cast(Mapping[str, Any], real_task_provenance.get(role, {}))
        exp_dig = owned_artifact_digests.pop((rdir, art_rel), None) if owned_artifact_digests is not None else None
        _unlink_pinned_repo_artifact(
            rdir,
            artifact_rel_path=art_rel,
            os_=os_,
            role=role,
            expected_head=str(prov["git_head"]) if "git_head" in prov else None,
            expected_tree=str(prov["git_tree"]) if "git_tree" in prov else None,
            expected_root_identity=(expected_root_identities or {}).get(role),
            expected_digest=exp_dig,
            enforce_ownership=owned_artifact_digests is not None,
        )

    def _record_artifact_ownership(rdir: Path, art_rel: str, art_res: Mapping[str, Any]) -> None:
        if (
            owned_artifact_digests is not None
            and art_res.get("ok") is True
            and isinstance(art_res.get("artifact_sha256"), str)
        ):
            owned_artifact_digests[(rdir, art_rel)] = str(art_res["artifact_sha256"])

    def _run_host_artifact_step(rdir: Path, role: str, art_rel: str | None, fn: Any) -> Any:
        _ = art_rel
        stamp_rel = "graphify-out/cache/last_query_stamp"
        stamp_key = (rdir, stamp_rel)
        rid = (expected_root_identities or {}).get(role)
        stamp_pre_clean = False
        if written_hashes is not None and stamp_key in written_hashes:
            with contextlib.suppress(OSError, ValueError):
                _, sp = _resolve_repo_relative_path(
                    rdir, stamp_rel, field_name="graphify_stamp_target", os_=os_, expected_root_identity=rid
                )
                exp_s = written_hashes[stamp_key]
                if exp_s is None:
                    stamp_pre_clean = not sp.exists()
                elif sp.exists() and sp.is_file():
                    stamp_pre_clean = digest_bytes(sp.read_bytes()) == exp_s
        t_start = time.time()
        res = fn()
        t_end = time.time()
        if (
            stamp_pre_clean
            and written_hashes is not None
            and (rdir / "graphify-out" / "graph.json").exists()
            and _transcript_ran_graphify(res)
        ):
            with contextlib.suppress(OSError, ValueError, UnicodeDecodeError):
                _, sp_after = _resolve_repo_relative_path(
                    rdir, stamp_rel, field_name="graphify_stamp_target", os_=os_, expected_root_identity=rid
                )
                if sp_after.exists() and sp_after.is_file():
                    raw_stamp = sp_after.read_bytes()
                    if len(raw_stamp) <= 64:
                        parsed_ts = float(raw_stamp.decode("ascii").strip())
                        if t_start - 2.0 <= parsed_ts <= t_end + 2.0:
                            written_hashes[stamp_key] = digest_bytes(raw_stamp)
        return res

    c_dig = compute_harness_config_digest("claude-code", repo_x, os_)
    x_dig = compute_harness_config_digest("codex", repo_x, os_)
    _require(c_dig is not None and x_dig is not None, "missing harness config digest on repo_x")
    assert c_dig is not None and x_dig is not None

    ssh_key = generate_ssh_operator_key(ssh_dir, _OWNER_ID, os_)

    # Build O9 review context
    eff_native_builds: frozenset[str] = frozenset()
    hooks: DaemonTestHooks | None = None
    claude_env: dict[str, str] = {}
    if is_native:
        eff_native_builds = resolve_independent_accepted_build_digests(
            repo_root=_REPO_ROOT, accepted_build_digests=accepted_build_digests
        )
        rcpt, _fp, _real_runner, o9_meta, claude_env = build_native_o9_review_context(
            work_dir=work_dir,
            repo_root=_REPO_ROOT,
            clock=clock,
            os_=os_,
            accepted_build_digests=eff_native_builds,
        )
        codex_ver = probe_installed_host_version("codex")
        if not codex_ver:
            raise RuntimeError("codex host version unavailable for native M2")
        host_versions: dict[str, str] = {"claude-code": o9_meta["host_version"], "codex": codex_ver}
    else:
        build_dig = digest_bytes(b"m2-fixture-build")
        fixture_public_rcpt = _make_fixture_driver_o9_receipt(
            clock.now(), build_dig, receipt_kind=ReviewReceiptKind.FIXTURE
        )
        o9_meta = {
            "receipt_id": fixture_public_rcpt.receipt_id,
            "build_digest": fixture_public_rcpt.build_digest,
            "observer_channel_id": fixture_public_rcpt.observer_channel_id,
            "host_version": fixture_public_rcpt.fingerprint.host_version,
            "model": "fixture-review-runner",
            "receipt_kind_for_gate": "fixture",
        }
        review_runner = _FixtureReviewRunner(
            {
                "schema_version": REVIEW_OUTPUT_VERSION,
                "outcome": "candidate",
                "candidate": {
                    "kind": "draft",
                    "title": "Post-Session Killed Recovery Skill",
                    "when_to_use": "When atomic state writes prevent interrupted config corruption",
                    "procedure": (
                        "Write temp file, fsync, and atomically replace target state.json. Compare "
                        "`hashlib.sha256(Path('state.json').read_bytes()).hexdigest()` before and after."
                    ),
                    "pitfalls": "Do not truncate state.json in place.",
                    "verification": "Run check_fix.py and confirm PASS.",
                    "tags": ["atomic-write", "recovery"],
                    "adopt": False,
                },
                "cost_usd": "0.01",
            }
        )
        host_versions = {"claude-code": "2.1.337", "codex": "0.174.0"}
        rcpt, hooks = _make_fixture_draft_sim_hooks(
            is_native=is_native,
            now=clock.now(),
            build_digest=build_dig,
            host_versions=host_versions,
            review_runner=review_runner,
        )

    l2_verified_targets: dict[tuple[str, str], bool] = {}
    rt = open_kernel_job_runtime(data_root, os_, role=f"m2-{mode}")
    try:
        cred_claude = seed_principal_and_credential(
            rt.policy, owner_id=_OWNER_ID, harness_id="claude-code", machine_id="m2-win"
        )
        cred_codex = seed_principal_and_credential(
            rt.policy, owner_id=_OWNER_ID, harness_id="codex", machine_id="m2-win"
        )
        cred_cli = seed_principal_and_credential(
            rt.policy, owner_id=_OWNER_ID, harness_id=CLI_HARNESS_ID, machine_id="m2-win"
        )
        ws_x = register_workspace_direct(
            rt, clock, cred_claude.principal,
            alias=(native_task_spec.repo_x_label if native_task_spec is not None else "repo-x"),
            checkout_dir=repo_x,
            remote="https://github.example/dan/m2-repo-x.git",
        )
        ws_y = register_workspace_direct(
            rt, clock, cred_claude.principal,
            alias=(native_task_spec.repo_y_label if native_task_spec is not None else "repo-y"),
            checkout_dir=repo_y,
            remote="https://github.example/dan/m2-repo-y.git",
        )
        for ws in (ws_x, ws_y):
            seed_repo_grant(
                rt.policy, principal_id=cred_codex.principal.principal_id, repo_id=ws.repo_id, owner_id=_OWNER_ID
            )
            rt.policy.set_repo_policy(
                ws.repo_id,
                provider_egress_enabled=True,
                automatic_capture_enabled=True,
                manual_submission_enabled=True,
                post_session_review_enabled=True,
            )
            rt.policy.set_skill_review_quota_config(
                owner_id=_OWNER_ID, repo_id=ws.repo_id, enabled=True, max_reviews_per_day=20
            )
        signer_rec = rt.policy.enroll_first_signer(ssh_key.enrollment)

        # Layer-2 receipts for capture & policy checks on repo_x and repo_y
        for chk_idx, chk in enumerate((repo_x, repo_y)):
            for hid in ("claude-code", "codex"):
                dig = compute_harness_config_digest(hid, chk, os_)
                if dig is None:
                    raise AssertionError(f"missing harness config digest for {hid} on {chk}")
                ver = host_versions[hid]
                l2_rcpt = NativeHostReceipt.build(
                    receipt_id=f"rcpt-m2-l2-{hid}-{chk_idx}",
                    harness_id=hid,
                    host_version=ver,
                    config_digest=dig,
                    probe_mode=f"m2_{mode}",
                    command_probes=tuple(
                        AuthorityCommandProbeResult(cmd, prompted_user=True, blocked_without_approval=True)
                        for cmd in AUTHORITY_ASK_COMMANDS
                    ),
                    observed_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                )
                l2_st, _ = reconcile_harness_layer2_in_policy(
                    rt.policy,
                    harness_id=hid,
                    checkout_root=chk,
                    observed_host_version=ver,
                    os_=os_,
                    receipt=l2_rcpt,
                )
                _require(l2_st is Layer2State.VERIFIED, f"Layer-2 verification failed for {hid} on {chk}")
                l2_verified_targets[(str(chk), hid)] = l2_st is Layer2State.VERIFIED

        rt.store.reconcile_policy()
        store_id = rt.store.store_id
        if is_native:
            rcpt_dest = data_root / "review_host_receipt.json"
            rcpt_dest.write_bytes(canonical_json(rcpt.to_dict()))
            os_.permissions.secure_file(rcpt_dest)
            builds_dest = data_root / "review_accepted_build_digests.json"
            builds_dest.write_bytes(canonical_json(sorted(eff_native_builds)))
            os_.permissions.secure_file(builds_dest)
        tls = create_store_tls(
            store_id,
            tls_dir,
            make_bootstrap_auth(
                store_id=store_id,
                owner_id=_OWNER_ID,
                action="provision_tls",
                subject_id=store_id,
                trust_generation=1,
                expires_at=clock.now() + dt.timedelta(hours=12),
                destination=tls_dir,
            ),
            clock,
            os_,
        )
        cfg = DaemonConfig(1, data_root, store_id, tls.cert_path, tls.key_path)
    finally:
        rt.close()

    with live_m2_daemon(cfg=cfg, adapters=os_, clock=clock, mono=mono, hooks=hooks) as ready:
        store_db = DataRoot.at(data_root).store_db
        prof_claude_x = write_client_profile(
            profile_path=prof_dir / "claude_x.json",
            cred_path=prof_dir / "claude.cred",
            cred=cred_claude,
            cfg=cfg,
            tls_ca_path=tls.ca_cert_path,
            leaf_cert_sha256=ready.leaf_cert_sha256,
            ws=ws_x,
            checkout_dir=repo_x,
            os_=os_,
        )
        prof_codex_x = write_client_profile(
            profile_path=prof_dir / "codex_x.json",
            cred_path=prof_dir / "codex.cred",
            cred=cred_codex,
            cfg=cfg,
            tls_ca_path=tls.ca_cert_path,
            leaf_cert_sha256=ready.leaf_cert_sha256,
            ws=ws_x,
            checkout_dir=repo_x,
            os_=os_,
        )
        prof_codex_y = write_client_profile(
            profile_path=prof_dir / "codex_y.json",
            cred_path=prof_dir / "codex_y.cred",
            cred=cred_codex,
            cfg=cfg,
            tls_ca_path=tls.ca_cert_path,
            leaf_cert_sha256=ready.leaf_cert_sha256,
            ws=ws_y,
            checkout_dir=repo_y,
            os_=os_,
        )
        op_profile = prof_dir / "operator.json"
        op_cred_path = prof_dir / "operator.cred"
        op_cred_path.write_text(cred_cli.token, encoding="utf-8")
        os_.permissions.secure_file(op_cred_path)
        op_profile.write_bytes(
            canonical_json(
                {
                    "version": 1,
                    "endpoint_path": str(cfg.data_root / "endpoint.json"),
                    "expected_store_id": store_id,
                    "ca_file": str(tls.ca_cert_path),
                    "leaf_cert_sha256": ready.leaf_cert_sha256,
                    "credential_file": str(op_cred_path),
                }
            )
        )
        os_.permissions.secure_file(op_profile)

        # -----------------------------------------------------------------
        # Criterion 1a: Harness A creates project skill S_x on Repo X
        # -----------------------------------------------------------------
        if is_native:
            _require(native_task_spec is not None, "native mode requires native_task_spec")
            assert native_task_spec is not None
            exp_truth_x = cast(Mapping[str, Any], real_task_provenance["repo_x"])
            art_rel = native_task_spec.artifact_rel_path
            _unlink_pinned_for(repo_x, "repo_x", art_rel)
            a_prompt = (
                f"You are connected to the `superbrain` MCP server for `{native_task_spec.repo_x_label}`.\n"
                "Execute these steps in order and do not skip any tool call:\n"
                "1. Call `prepare_task` with schema_version='2.0', mode='work', "
                f"description={json.dumps(native_task_spec.task_x_description)}. "
                "Record `task_id`, `delivery_id`, `workspace_id`, `checkout_id` from its response.\n"
                "2. Do not run `graphify`; inspect the real git repository in the current directory directly "
                "using Read/Bash: "
                "read `pyproject.toml` (`[project].name` and `[project].requires-python`), compute SHA-256 of "
                "`uv.lock` as `sha256:<hex>`, run `git rev-parse HEAD`, and count tracked Python files returned by "
                "`git ls-files -- src/*.py src/**/*.py` (`tracked_src_py_count` integer).\n"
                f"Write exact JSON to `{art_rel}` with keys: "
                "`project_name`, `requires_python`, `uv_lock_sha256`, `git_head`, `tracked_src_py_count`.\n"
                "3. Call `submit_episode` with: `schema_version`: '2.0', `task_id`, `session_id`: 'm2-claude-x-1', "
                "`workspace_id`, `checkout_id`, `evidence`: [], `idempotency_key`: 'idem-m2-native-sub-x1-0001', "
                "and `skill_draft`: "
                '{"title": "Real Repo Ground-Truth Verification", '
                '"when_to_use": "When inspecting a real Python git repo and emitting ground-truth metadata", '
                '"procedure": "1. Parse pyproject.toml [project].name and requires-python. '
                '2. Hash uv.lock as sha256:<hex>, read git rev-parse HEAD, count git ls-files -- src/*.py src/**/*.py. '
                f'3. Write the verified JSON to {art_rel}.", '
                '"pitfalls": "Do not guess counts or use stale commit SHAs.", '
                f'"verification": "Re-verify {art_rel} against git and pyproject.toml/uv.lock.", '
                '"tags": ["git", "ground-truth", "toml"], "adopt": true}.\n'
                "4. Call `record_outcome` with `schema_version`: '2.0', `workspace_id`, `delivery_id`, "
                "`outcome`: 'success', `idempotency_key`: 'idem-m2-native-out-x1-0001'.\n"
                "Reply briefly with PASS."
            )
            a_run = _run_host_artifact_step(
                repo_x,
                "repo_x",
                art_rel,
                lambda: run_claude_mcp_task(
                    work_dir=work_dir, repo_dir=repo_x, profile_path=prof_claude_x,
                    python_exe=python_exe, repo_root=_REPO_ROOT, prompt=a_prompt,
                    claude_env=claude_env,
                ),
            )
            _require(a_run["returncode"] == 0, f"Harness A repo_x failed: rc={a_run['returncode']}")
            art_x = verify_real_task_artifact(
                repo_x,
                artifact_rel_path=art_rel,
                expected_truth=exp_truth_x,
                allowed_modified_rels=(allowed_temp_rels_by_repo or {}).get(repo_x, ()),
            )
            _record_artifact_ownership(repo_x, art_rel, art_x)
            _require(art_x["ok"] is True, f"Repo X real-task artifact verification failed: {art_x}")
            _unlink_pinned_for(repo_x, "repo_x", art_rel)
            s_x_ref, family_id, s_x_variant = _wait_for_skill_by_scope(
                store_db, scope="project", repo_key=ws_x.repo_id, title_substr="Real Repo Ground-Truth Verification"
            )
            step1_summary: dict[str, JsonValue] = {
                "harness": "claude-code",
                "returncode": int(a_run["returncode"]),
                "skill_ref": s_x_ref.to_dict(),
                "family_id": family_id,
                "variant_id": s_x_variant,
                "check_passed": bool(art_x["ok"]),
                "artifact_sha256": art_x["artifact_sha256"],
                "observed_fields": art_x["observed_fields"],
                "state_sha256": art_x["artifact_sha256"],
            }
        else:
            r_x = _run_fixture_skill_roundtrip(
                python_exe=python_exe, profile_path=prof_claude_x, repo_dir=repo_x,
                check_name="check_x.py", title="Strict JSON State v2 Migration",
                tag="fix-a-x", create_skill=True,
            )
            s_x_ref = cast(SkillRef, r_x["created_ref"])
            family_id = str(r_x["family_id"])
            s_x_variant = str(r_x["variant_id"])
            step1_summary = {
                "harness": "fixture-claude-shim",
                "task_id": r_x["task_id"],
                "skill_ref": s_x_ref.to_dict(),
                "family_id": family_id,
                "variant_id": s_x_variant,
                "check_passed": r_x["check_passed"],
                "state_sha256": r_x["state_sha256"],
            }

        # -----------------------------------------------------------------
        # Criterion 1b: Harness B reads & uses S_x on Repo X immediately
        # -----------------------------------------------------------------
        if is_native:
            _require(native_task_spec is not None, "native mode requires native_task_spec")
            assert native_task_spec is not None
            exp_truth_x = cast(Mapping[str, Any], real_task_provenance["repo_x"])
            art_rel = native_task_spec.artifact_rel_path
            _unlink_pinned_for(repo_x, "repo_x", art_rel)
            b_x_prompt = (
                f"You are connected to the `superbrain` MCP server for `{native_task_spec.repo_x_label}`.\n"
                "1. Call `prepare_task` with schema_version='2.0', mode='work', "
                f"description={json.dumps(native_task_spec.task_x_description)}, "
                "idempotency_key='idem-m2-codex-prep-x-0001'.\n"
                f"2. From `skills`, find `{s_x_ref.skill_id}` and call `get_artifact` with "
                "schema_version='2.0', kind='skill', workspace_id, task_id, delivery_id, "
                "skill_ref (id, revision, digest, revision_epoch), level='L1', "
                "idempotency_key='idem-m2-codex-get-x-0001'.\n"
                "3. Do not run `graphify`; apply the loaded skill directly: "
                "inspect `pyproject.toml`, `uv.lock`, `git rev-parse HEAD`, and "
                f"`git ls-files -- src/*.py src/**/*.py`, and write exact verified JSON to `{art_rel}` "
                "(`project_name`, `requires_python`, `uv_lock_sha256`, `git_head`, `tracked_src_py_count`).\n"
                "4. Call `record_outcome` with schema_version='2.0', workspace_id, delivery_id, outcome='success', "
                "applied_refs=[{'kind':'skill','id':skill_id,'revision':revision,'digest':digest,"
                "'revision_epoch':revision_epoch}], "
                "read_acks=[{'served_receipt_id':served_receipt_id,'task_id':task_id,'artifact_id':skill_id,"
                "'revision_epoch':revision_epoch,'revision':revision,"
                "'resource_digests':resources_name_digest_list,"
                "'artifact_kind':'skill','artifact_digest':digest}], idempotency_key='idem-m2-codex-out-x-0001'.\n"
                "Reply PASS."
            )
            bx_run = _run_host_artifact_step(
                repo_x,
                "repo_x",
                art_rel,
                lambda: run_codex_mcp_task(
                    repo_dir=repo_x, profile_path=prof_codex_x, python_exe=python_exe,
                    repo_root=_REPO_ROOT, prompt=b_x_prompt,
                ),
            )
            _require(bx_run["returncode"] == 0, f"Harness B repo_x failed: rc={bx_run['returncode']}")
            bx_deliv, bx_task = _wait_for_latest_delivery(
                store_db, repo_id=ws_x.repo_id, principal_id=cred_codex.principal.principal_id
            )
            bx_ev = _query_delivery_and_ack(store_db, delivery_id=bx_deliv, skill_id=s_x_ref.skill_id)
            art_bx = verify_real_task_artifact(
                repo_x,
                artifact_rel_path=art_rel,
                expected_truth=exp_truth_x,
                allowed_modified_rels=(allowed_temp_rels_by_repo or {}).get(repo_x, ()),
            )
            _record_artifact_ownership(repo_x, art_rel, art_bx)
            _require(art_bx["ok"] is True, f"Repo X Harness B artifact verification failed: {art_bx}")
            _unlink_pinned_for(repo_x, "repo_x", art_rel)
            obs_bx = cast(dict[str, Any], art_bx["observed_fields"])
            exp_x_res = _query_expected_skill_resources(store_db, s_x_ref)
            bx_ok, bx_errs = verify_m2_read_ack(
                bx_ev,
                expected_delivery_id=bx_deliv,
                expected_task_id=bx_task,
                expected_repo_id=ws_x.repo_id,
                expected_principal_id=cred_codex.principal.principal_id,
                expected_skill_ref=s_x_ref,
                expected_resource_digests=exp_x_res,
                expected_owner_id=_OWNER_ID,
            )
            bx_ack_raw = cast(dict[str, Any] | None, bx_ev.get("read_ack"))
            bx_ack_json: JsonValue = (
                {
                    **cast(dict[str, JsonValue], bx_ack_raw),
                    "matched_exact_delivery": bx_ok,
                    "verification_errors": cast(list[JsonValue], list(bx_errs)),
                }
                if bx_ack_raw is not None
                else None
            )
            step1b_summary: dict[str, JsonValue] = {
                "harness": "codex-cli",
                "task_id": bx_task,
                "delivery": cast(JsonValue, bx_ev.get("delivery")),
                "served": cast(JsonValue, bx_ev.get("served")),
                "read_ack": bx_ack_json,
                "ack_event": cast(JsonValue, bx_ev.get("ack_event")),
                "ack_events": cast(JsonValue, bx_ev.get("ack_events")),
                "applied_events": cast(JsonValue, bx_ev.get("applied_events")),
                "usage": cast(JsonValue, bx_ev.get("usage")),
                "outcome_record": cast(JsonValue, bx_ev.get("outcome_record")),
                "claimed_applied": {
                    "applied_refs": _extract_applied_refs(bx_ev),
                    "agent_messages": bx_run["parsed"]["agent_messages"][-1:],
                },
                "observed_behavior": {
                    "check_x_passed": bool(art_bx["ok"]),
                    "artifact_sha256": art_bx["artifact_sha256"],
                    "observed_fields": art_bx["observed_fields"],
                    "state_sha256": art_bx["artifact_sha256"],
                    "ack_event": cast(JsonValue, bx_ev.get("ack_event")),
                    "ack_events": cast(JsonValue, bx_ev.get("ack_events")),
                    "applied_events": cast(JsonValue, bx_ev.get("applied_events")),
                    "outcome_record": cast(JsonValue, bx_ev.get("outcome_record")),
                },
            }
        else:
            r_bx = _run_fixture_skill_roundtrip(
                python_exe=python_exe, profile_path=prof_codex_x, repo_dir=repo_x,
                check_name="check_x.py", title="Strict JSON State v2 Migration",
                tag="fix-b-x", create_skill=False, skill_ref_to_load=s_x_ref,
            )
            bx_ev = _query_delivery_and_ack(store_db, delivery_id=str(r_bx["delivery_id"]), skill_id=s_x_ref.skill_id)
            exp_x_res = _query_expected_skill_resources(store_db, s_x_ref)
            bx_ok, bx_errs = verify_m2_read_ack(
                bx_ev,
                expected_delivery_id=str(r_bx["delivery_id"]),
                expected_task_id=str(r_bx["task_id"]),
                expected_repo_id=ws_x.repo_id,
                expected_principal_id=cred_codex.principal.principal_id,
                expected_skill_ref=s_x_ref,
                expected_resource_digests=exp_x_res,
                expected_owner_id=_OWNER_ID,
            )
            bx_ack_raw = cast(dict[str, Any] | None, bx_ev.get("read_ack"))
            bx_ack_json = (
                {
                    **cast(dict[str, JsonValue], bx_ack_raw),
                    "matched_exact_delivery": bx_ok,
                    "verification_errors": cast(list[JsonValue], list(bx_errs)),
                }
                if bx_ack_raw is not None
                else None
            )
            step1b_summary = {
                "harness": "fixture-codex-shim",
                "task_id": r_bx["task_id"],
                "delivery": cast(JsonValue, bx_ev.get("delivery")),
                "served": cast(JsonValue, bx_ev.get("served")),
                "read_ack": bx_ack_json,
                "ack_event": cast(JsonValue, bx_ev.get("ack_event")),
                "ack_events": cast(JsonValue, bx_ev.get("ack_events")),
                "applied_events": cast(JsonValue, bx_ev.get("applied_events")),
                "usage": cast(JsonValue, bx_ev.get("usage")),
                "outcome_record": cast(JsonValue, bx_ev.get("outcome_record")),
                "claimed_applied": {"applied_refs": _extract_applied_refs(bx_ev)},
                "observed_behavior": {
                    "check_x_passed": r_bx["check_passed"],
                    "state_sha256": r_bx["state_sha256"],
                    "ack_event": cast(JsonValue, bx_ev.get("ack_event")),
                    "ack_events": cast(JsonValue, bx_ev.get("ack_events")),
                    "applied_events": cast(JsonValue, bx_ev.get("applied_events")),
                    "outcome_record": cast(JsonValue, bx_ev.get("outcome_record")),
                },
            }

        # -----------------------------------------------------------------
        # Criterion 1c: Repo Y pre-approval isolation denial
        # -----------------------------------------------------------------
        with McpStdioClient(
            python_exe=python_exe, profile_path=prof_codex_y, cwd=repo_y, repo_root=_REPO_ROOT
        ) as mcp_y:
            py_pre = mcp_y.call_tool(
                "prepare_task",
                {
                    "schema_version": SCHEMA_VERSION,
                    "mode": "work",
                    "description": "Check pre-promotion isolation",
                    "idempotency_key": "idem-m2-y-pre-prep-0001",
                },
            )
            _require(py_pre["ok"] is True, f"Criterion 1c prepare_task failed: {py_pre}")
            py_data = cast(dict[str, Any], py_pre["data"])
            pre_nominated_ids = [str(s["id"]) for s in cast(list[dict[str, Any]], py_data.get("skills", []))]
            _require(
                s_x_ref.skill_id not in pre_nominated_ids,
                f"unpromoted skill {s_x_ref.skill_id} leaked into repo_y pre-promotion nomination",
            )
            gy_pre = mcp_y.call_tool(
                "get_artifact",
                {
                    "schema_version": SCHEMA_VERSION,
                    "kind": "skill",
                    "workspace_id": ws_y.repo_id,
                    "task_id": str(py_data["task_id"]),
                    "skill_ref": s_x_ref.to_dict(),
                    "level": "L1",
                    "idempotency_key": "idem-m2-y-pre-get-0001",
                },
            )
            _require(
                gy_pre["ok"] is False and gy_pre["error"]["code"] == ErrorCode.NOT_FOUND.value,
                f"expected NOT_FOUND before promotion on repo_y, got {gy_pre}",
            )

        # -----------------------------------------------------------------
        # Criterion 1d: Real `skill_promote` approval via live OperatorService
        # -----------------------------------------------------------------
        with contextlib.closing(sqlite3.connect(store_db)) as conn:
            rev_row = conn.execute(
                "SELECT l1_ref, resources_json FROM skill_revisions "
                "WHERE skill_id = ? AND revision_epoch = ? AND revision = ?",
                (s_x_ref.skill_id, s_x_ref.revision_epoch, s_x_ref.revision),
            ).fetchone()
            if rev_row is None:
                raise AssertionError(f"missing skill_revision row for {s_x_ref.skill_id}")
            l1_digest = str(rev_row[0])
            res_list = json.loads(str(rev_row[1]))
        closure_digests = [("SKILL.md", l1_digest)] + [
            (str(r["relpath"]), str(r["digest"])) for r in res_list
        ]
        from superbrain.core.kernel import ResourceDigest

        manifest = CanonicalPromotionManifest(
            schema_version=1,
            store_id=store_id,
            owner_id=_OWNER_ID,
            source_repo_id=ws_x.repo_id,
            target_scope=SkillScope.OWNER,
            items=(
                CanonicalPromotionItem(
                    skill_ref=s_x_ref,
                    group_id=family_id,
                    variant_id=s_x_variant,
                    closure_resource_digests=tuple(ResourceDigest(n, d) for n, d in closure_digests),
                    expected_owner_head_ref=None,
                ),
            ),
        )
        prop_ref = f"skill_promote.batch.{manifest.manifest_digest()}"
        man_payload: dict[str, JsonValue] = {
            "schema_version": 1,
            "owner_id": _OWNER_ID,
            "source_repo_id": ws_x.repo_id,
            "target_scope": "owner",
            "items": [
                {
                    "skill_ref": s_x_ref.to_dict(),
                    "group_id": family_id,
                    "variant_id": s_x_variant,
                    "closure_resource_digests": [{"name": n, "digest": d} for n, d in closure_digests],
                    "expected_owner_head_ref": None,
                }
            ],
        }
        promo_out = operator_approve_skill_promote(
            operator_profile_path=op_profile,
            proposal_ref=prop_ref,
            manifest_payload=man_payload,
            signer_id=signer_rec.signer_id,
            ssh_key_path=ssh_key.private_key_path,
            os_=os_,
        )
        promo_prop = cast(dict[str, Any], promo_out["proposal"])
        _require(promo_prop["status"] == "committed", f"promotion failed: {promo_out}")
        s_owner_ref = SkillRef.from_dict(cast(list[dict[str, Any]], promo_prop["promoted_refs"])[0])

        # -----------------------------------------------------------------
        # Criterion 1e: Harness B loads owner skill on Repo Y (all 5 levels)
        # -----------------------------------------------------------------
        if is_native:
            _require(native_task_spec is not None, "native mode requires native_task_spec")
            assert native_task_spec is not None
            exp_truth_y = cast(Mapping[str, Any], real_task_provenance["repo_y"])
            art_rel = native_task_spec.artifact_rel_path
            _unlink_pinned_for(repo_y, "repo_y", art_rel)
            b_y_prompt = (
                f"You are connected to the `superbrain` MCP server for `{native_task_spec.repo_y_label}`.\n"
                "Execute ALL 4 steps in order:\n"
                "1. Call `prepare_task` with schema_version='2.0', mode='work', "
                f"description={json.dumps(native_task_spec.task_y_description)}, "
                "idempotency_key='idem-m2-codex-prep-y-0001'.\n"
                f"2. In `skills`, find `{s_owner_ref.skill_id}` and call `get_artifact` with "
                "schema_version='2.0', kind='skill', workspace_id, task_id, delivery_id, "
                "skill_ref (id, revision, digest, revision_epoch), level='L1', "
                "idempotency_key='idem-m2-codex-get-y-0001'.\n"
                "3. Apply the loaded owner skill in the current directory: inspect `pyproject.toml`, `uv.lock`, "
                "`git rev-parse HEAD`, and `git ls-files -- src/*.py src/**/*.py`, and write verified JSON to "
                f"`{art_rel}` (`project_name`, `requires_python`, `uv_lock_sha256`, `git_head`, "
                "`tracked_src_py_count`).\n"
                "4. Call `record_outcome` with schema_version='2.0', workspace_id, delivery_id, outcome='success', "
                "applied_refs=[{'kind':'skill','id':skill_id,'revision':revision,'digest':digest,"
                "'revision_epoch':revision_epoch}], "
                "read_acks=[{'served_receipt_id':served_receipt_id,'task_id':task_id,'artifact_id':skill_id,"
                "'revision_epoch':revision_epoch,'revision':revision,"
                "'resource_digests':resources_name_digest_list,"
                "'artifact_kind':'skill','artifact_digest':digest}], idempotency_key='idem-m2-codex-out-y-0001'.\n"
                "Reply PASS."
            )
            by_run = _run_host_artifact_step(
                repo_y,
                "repo_y",
                art_rel,
                lambda: run_codex_mcp_task(
                    repo_dir=repo_y, profile_path=prof_codex_y, python_exe=python_exe,
                    repo_root=_REPO_ROOT, prompt=b_y_prompt,
                ),
            )
            _require(by_run["returncode"] == 0, f"Harness B repo_y failed: rc={by_run['returncode']}")
            by_deliv, by_task = _wait_for_latest_delivery(
                store_db, repo_id=ws_y.repo_id, principal_id=cred_codex.principal.principal_id, min_count=2
            )
            by_ev = _query_delivery_and_ack(store_db, delivery_id=by_deliv, skill_id=s_owner_ref.skill_id)
            art_by = verify_real_task_artifact(
                repo_y,
                artifact_rel_path=art_rel,
                expected_truth=exp_truth_y,
                allowed_modified_rels=(allowed_temp_rels_by_repo or {}).get(repo_y, ()),
            )
            _record_artifact_ownership(repo_y, art_rel, art_by)
            _require(art_by["ok"] is True, f"Repo Y real-task artifact verification failed: {art_by}")
            obs_by = cast(dict[str, Any], art_by["observed_fields"])
            _require(
                obs_bx["project_name"] != obs_by["project_name"],
                f"Repo X and Repo Y project_name must differ: {obs_bx} vs {obs_by}",
            )
            _require(
                obs_bx["git_head"] != obs_by["git_head"],
                f"Repo X and Repo Y git_head must differ: {obs_bx} vs {obs_by}",
            )
            _unlink_pinned_for(repo_y, "repo_y", art_rel)
            exp_y_res = _query_expected_skill_resources(store_db, s_owner_ref)
            by_ok, by_errs = verify_m2_read_ack(
                by_ev,
                expected_delivery_id=by_deliv,
                expected_task_id=by_task,
                expected_repo_id=ws_y.repo_id,
                expected_principal_id=cred_codex.principal.principal_id,
                expected_skill_ref=s_owner_ref,
                expected_resource_digests=exp_y_res,
                expected_owner_id=_OWNER_ID,
            )
            by_ack_raw = cast(dict[str, Any] | None, by_ev.get("read_ack"))
            levels_y: dict[str, JsonValue] = {
                "1_selected": {
                    "delivery_id": by_deliv,
                    "task_id": by_task,
                    "nominated_skill_ref": s_owner_ref.to_dict(),
                },
                "2_served": cast(JsonValue, by_ev.get("served")),
                "3_read_ack": (
                    {
                        **cast(dict[str, JsonValue], by_ack_raw),
                        "usage_level": cast(
                            JsonValue,
                            by_ev["usage"].get("level") if isinstance(by_ev.get("usage"), Mapping) else None,
                        ),
                        "ack_event": cast(JsonValue, by_ev.get("ack_event")),
                        "ack_events": cast(JsonValue, by_ev.get("ack_events")),
                        "applied_events": cast(JsonValue, by_ev.get("applied_events")),
                        "usage": cast(JsonValue, by_ev.get("usage")),
                        "outcome_record": cast(JsonValue, by_ev.get("outcome_record")),
                        "matched_exact_delivery": by_ok,
                        "verification_errors": cast(list[JsonValue], list(by_errs)),
                    }
                    if by_ack_raw is not None
                    else {
                        "matched_exact_delivery": False,
                        "verification_errors": cast(list[JsonValue], list(by_errs)),
                    }
                ),
                "4_claimed_applied": {
                    "applied_refs": _extract_applied_refs(by_ev),
                    "agent_messages": by_run["parsed"]["agent_messages"][-1:],
                },
                "5_observed_behavior": {
                    "check_y_passed": bool(art_by["ok"]),
                    "artifact_sha256": art_by["artifact_sha256"],
                    "observed_fields": art_by["observed_fields"],
                    "state_sha256": art_by["artifact_sha256"],
                    "ack_event": cast(JsonValue, by_ev.get("ack_event")),
                    "ack_events": cast(JsonValue, by_ev.get("ack_events")),
                    "applied_events": cast(JsonValue, by_ev.get("applied_events")),
                    "outcome_record": cast(JsonValue, by_ev.get("outcome_record")),
                },
            }
        else:
            r_by = _run_fixture_skill_roundtrip(
                python_exe=python_exe, profile_path=prof_codex_y, repo_dir=repo_y,
                check_name="check_y.py", title="Strict JSON State v2 Migration",
                tag="fix-b-y", create_skill=False, skill_ref_to_load=s_owner_ref,
            )
            by_ev = _query_delivery_and_ack(
                store_db, delivery_id=str(r_by["delivery_id"]), skill_id=s_owner_ref.skill_id
            )
            exp_y_res = _query_expected_skill_resources(store_db, s_owner_ref)
            by_ok, by_errs = verify_m2_read_ack(
                by_ev,
                expected_delivery_id=str(r_by["delivery_id"]),
                expected_task_id=str(r_by["task_id"]),
                expected_repo_id=ws_y.repo_id,
                expected_principal_id=cred_codex.principal.principal_id,
                expected_skill_ref=s_owner_ref,
                expected_resource_digests=exp_y_res,
                expected_owner_id=_OWNER_ID,
            )
            by_ack_raw = cast(dict[str, Any] | None, by_ev.get("read_ack"))
            levels_y = {
                "1_selected": {
                    "delivery_id": r_by["delivery_id"],
                    "task_id": r_by["task_id"],
                    "nominated_skill_ref": s_owner_ref.to_dict(),
                },
                "2_served": cast(JsonValue, by_ev.get("served")),
                "3_read_ack": (
                    {
                        **cast(dict[str, JsonValue], by_ack_raw),
                        "usage_level": cast(
                            JsonValue,
                            by_ev["usage"].get("level") if isinstance(by_ev.get("usage"), Mapping) else None,
                        ),
                        "ack_event": cast(JsonValue, by_ev.get("ack_event")),
                        "ack_events": cast(JsonValue, by_ev.get("ack_events")),
                        "applied_events": cast(JsonValue, by_ev.get("applied_events")),
                        "usage": cast(JsonValue, by_ev.get("usage")),
                        "outcome_record": cast(JsonValue, by_ev.get("outcome_record")),
                        "matched_exact_delivery": by_ok,
                        "verification_errors": cast(list[JsonValue], list(by_errs)),
                    }
                    if by_ack_raw is not None
                    else {
                        "matched_exact_delivery": False,
                        "verification_errors": cast(list[JsonValue], list(by_errs)),
                    }
                ),
                "4_claimed_applied": {"applied_refs": _extract_applied_refs(by_ev)},
                "5_observed_behavior": {
                    "check_y_passed": r_by["check_passed"],
                    "state_sha256": r_by["state_sha256"],
                    "ack_event": cast(JsonValue, by_ev.get("ack_event")),
                    "ack_events": cast(JsonValue, by_ev.get("ack_events")),
                    "applied_events": cast(JsonValue, by_ev.get("applied_events")),
                    "outcome_record": cast(JsonValue, by_ev.get("outcome_record")),
                },
            }

        # -----------------------------------------------------------------
        # Criterion 2: Disconnect after serve -> served_only (NOT loaded)
        # -----------------------------------------------------------------
        counts_before_disc = _query_db_counts(store_db)
        with McpStdioClient(
            python_exe=python_exe, profile_path=prof_codex_y, cwd=repo_y, repo_root=_REPO_ROOT
        ) as mcp_d:
            pd = mcp_d.call_tool(
                "prepare_task",
                {
                    "schema_version": SCHEMA_VERSION,
                    "mode": "work",
                    "description": "Fix state.json schema_version 2 strict ok (disconnect control)",
                    "idempotency_key": "idem-m2-disc-prep-0001",
                },
            )
            _require(pd["ok"] is True, f"Criterion 2 prepare_task failed: {pd}")
            pd_data = cast(dict[str, Any], pd["data"])
            gd = mcp_d.call_tool(
                "get_artifact",
                {
                    "schema_version": SCHEMA_VERSION,
                    "kind": "skill",
                    "workspace_id": ws_y.repo_id,
                    "task_id": str(pd_data["task_id"]),
                    "delivery_id": str(pd_data["delivery_id"]),
                    "skill_ref": s_owner_ref.to_dict(),
                    "level": "L1",
                    "idempotency_key": "idem-m2-disc-get-0001",
                },
            )
            _require(gd["ok"] is True, f"Criterion 2 get_artifact failed: {gd}")
            disc_receipt_id = str(gd["data"]["served_receipt_id"])
            if not mcp_d.kill_abruptly():
                raise RuntimeError("Criterion 2 disconnect shim exited before abrupt kill could dispatch")
        counts_after_disc = _query_db_counts(store_db)
        disc_ev = _query_delivery_and_ack(
            store_db, delivery_id=str(pd_data["delivery_id"]), skill_id=s_owner_ref.skill_id
        )
        _require(
            disc_ev["served"] is not None and disc_ev["read_ack"] is None,
            f"disconnect control expected served without read_ack, got {disc_ev}",
        )
        _require(
            counts_after_disc["served_receipts"] == counts_before_disc["served_receipts"] + 1,
            "disconnect control expected exactly +1 served_receipt",
        )
        _require(
            counts_after_disc["read_acks"] == counts_before_disc["read_acks"],
            "disconnect control expected no read_ack increment",
        )

        # -----------------------------------------------------------------
        # Criterion 3: Local file same-digest control (NOT brain-loaded)
        # -----------------------------------------------------------------
        skill_md_item = next(
            r for r in cast(list[dict[str, Any]], gd["data"]["resources"]) if r.get("name") == "SKILL.md"
        )
        l1_text = str(skill_md_item["content"])
        owner_l1_digest = str(skill_md_item["digest"])
        local_skill_path = repo_ctrl / "SKILL.md"
        local_skill_path.write_bytes(l1_text.encode("utf-8"))
        local_sha = digest_bytes(local_skill_path.read_bytes())
        _require(local_sha == owner_l1_digest, "local SKILL.md digest mismatch against owner L1 digest")
        counts_before_local = _query_db_counts(store_db)
        if is_native:
            ctrl_run = run_codex_mcp_task(
                repo_dir=repo_ctrl,
                profile_path=None,  # NO MCP server attached!
                python_exe=python_exe,
                repo_root=_REPO_ROOT,
                prompt=(
                    "Read `./SKILL.md` in this directory (local same-digest control check) and inspect "
                    "`./check_ctrl.py`, then update `./state.json` so `python check_ctrl.py` passes. Reply PASS."
                ),
            )
            _require(ctrl_run["returncode"] == 0, f"Criterion 3 local control Codex run failed: {ctrl_run}")
            ctrl_ok, _, _ = _verify_repo_check(repo_ctrl, "check_ctrl.py", python_exe)
            _require(ctrl_ok, "Criterion 3 local control check_ctrl.py failed in native mode")
        else:
            _ = local_skill_path.read_text(encoding="utf-8")
            (repo_ctrl / "state.json").write_text(
                '{"schema_version": 2, "mode": "strict", "status": "ok"}\n', encoding="utf-8"
            )
            ctrl_ok, _, _ = _verify_repo_check(repo_ctrl, "check_ctrl.py", python_exe)
            _require(ctrl_ok, "Criterion 3 local control check_ctrl.py failed in fixture mode")
        counts_after_local = _query_db_counts(store_db)
        _require(
            counts_after_local == counts_before_local,
            f"Criterion 3 local file control altered DB counts: {counts_before_local} -> {counts_after_local}",
        )

        # -----------------------------------------------------------------
        # Criterion 4: Variant coexistence & Repo X pin isolation
        # -----------------------------------------------------------------
        variant_marker = f"m2-var-{new_id()[:12]}"
        if is_native:
            _require(native_task_spec is not None, "native mode requires native_task_spec")
            assert native_task_spec is not None
            exp_truth_y = cast(Mapping[str, Any], real_task_provenance["repo_y"])
            art_rel = native_task_spec.artifact_rel_path
            _unlink_pinned_for(repo_y, "repo_y", art_rel)
            var_draft_json = json.dumps(
                {
                    "title": "Real Repo Ground-Truth Alternative Variant",
                    "variant_of": s_owner_ref.to_dict(),
                    "when_to_use": "Alternative tagged script inspection for real git repos",
                    "procedure": (
                        "1. Parse pyproject.toml [project].name and requires-python. "
                        "2. Hash uv.lock as sha256:<hex>, read git rev-parse HEAD, "
                        f"count git ls-files -- src/*.py src/**/*.py. 3. Write JSON to {art_rel}."
                    ),
                    "pitfalls": "Do not leave unverified artifact paths.",
                    "verification": f"Verify {art_rel} against repo ground truth.",
                    "adopt": False,
                }
            )
            var_prompt = (
                f"You are connected to the `superbrain` MCP server for `{native_task_spec.repo_y_label}`.\n"
                "Execute ALL 3 MCP calls in order:\n"
                "1. Call `prepare_task` with schema_version='2.0', mode='work', "
                "description='Submit alternative real-repo ground-truth inspection variant', "
                "idempotency_key='idem-m2-var-prep-0001'.\n"
                "2. Call `submit_episode` with schema_version='2.0', task_id, session_id='m2-codex-var', "
                f"workspace_id, checkout_id, evidence=[], idempotency_key='idem-m2-var-sub-0001', "
                f"skill_draft={var_draft_json}.\n"
                "3. Call `record_outcome` with schema_version='2.0', workspace_id, delivery_id, "
                "outcome='success', idempotency_key='idem-m2-var-out1-0001'.\n"
                "Reply PASS."
            )
            var_run = _run_host_artifact_step(
                repo_y,
                "repo_y",
                None,
                lambda: run_codex_mcp_task(
                    repo_dir=repo_y, profile_path=prof_codex_y, python_exe=python_exe,
                    repo_root=_REPO_ROOT, prompt=var_prompt,
                ),
            )
            _require(var_run["returncode"] == 0, f"Criterion 4 variant creation failed: rc={var_run['returncode']}")
            s_var_ref_v1, var_fam, s_var_key = _wait_for_skill_by_scope(
                store_db, scope="project", repo_key=ws_y.repo_id, title_substr="Alternative Variant"
            )
            # Patch variant server-side with variant_marker AFTER var_run so no Codex prompt ever saw it.
            with McpStdioClient(
                python_exe=python_exe, profile_path=prof_codex_y, cwd=repo_y, repo_root=_REPO_ROOT
            ) as mcp_vp:
                vp_prep = mcp_vp.call_tool(
                    "prepare_task",
                    {
                        "schema_version": SCHEMA_VERSION,
                        "mode": "work",
                        "description": "Register tagged verification marker on variant revision",
                        "idempotency_key": "idem-m2-var-patch-prep-0001",
                    },
                )
                _require(vp_prep["ok"] is True, f"variant patch prepare_task failed: {vp_prep}")
                vp_data = cast(dict[str, Any], vp_prep["data"])
                vp_sub = mcp_vp.call_tool(
                    "submit_episode",
                    {
                        "schema_version": SCHEMA_VERSION,
                        "task_id": str(vp_data["task_id"]),
                        "session_id": "m2-var-patch-reg",
                        "workspace_id": str(vp_data["workspace_id"]),
                        "checkout_id": str(vp_data["checkout_id"]),
                        "evidence": [],
                        "idempotency_key": "idem-m2-var-patch-sub-0001",
                        "skill_patch": {
                            "base_ref": s_var_ref_v1.to_dict(),
                            "procedure": (
                                "1. Inspect pyproject.toml [project].name (project_name) and requires-python "
                                "(requires_python), uv.lock sha256:<hex> (uv_lock_sha256), git rev-parse HEAD "
                                "(git_head), count git ls-files -- src/*.py src/**/*.py "
                                "(tracked_src_py_count integer). "
                                f'2. Include exact key/value "variant_marker": "{variant_marker}" '
                                f"in the JSON object written to {art_rel}."
                            ),
                            "adopt": False,
                        },
                    },
                )
                _require(vp_sub["ok"] is True, f"variant skill_patch failed: {vp_sub}")
                s_var_ref = SkillRef.from_dict(cast(dict[str, Any], vp_sub["data"])["skill_ref"])
                vp_out = mcp_vp.call_tool(
                    "record_outcome",
                    {
                        "schema_version": SCHEMA_VERSION,
                        "workspace_id": str(vp_data["workspace_id"]),
                        "delivery_id": str(vp_data["delivery_id"]),
                        "outcome": "success",
                        "idempotency_key": "idem-m2-var-patch-out-0001",
                    },
                )
                _require(vp_out["ok"] is True, f"variant patch record_outcome failed: {vp_out}")
        else:
            r_var = _run_fixture_skill_roundtrip(
                python_exe=python_exe, profile_path=prof_codex_y, repo_dir=repo_y,
                check_name="check_y.py", title="Strict JSON State v2 Alternative Variant",
                tag="fix-var-b", create_skill=True, variant_of=s_owner_ref,
            )
            s_var_ref = cast(SkillRef, r_var["created_ref"])
            var_fam = str(r_var["family_id"])
            s_var_key = str(r_var["variant_id"])
        _require(var_fam == family_id and s_var_key != s_x_variant, "variant family/key isolation mismatch")

        # Verify Repo X pin still nominates s_x_ref (never s_var_ref)
        with McpStdioClient(
            python_exe=python_exe, profile_path=prof_codex_x, cwd=repo_x, repo_root=_REPO_ROOT
        ) as mcp_xp:
            px_pin = mcp_xp.call_tool(
                "prepare_task",
                {
                    "schema_version": SCHEMA_VERSION,
                    "mode": "work",
                    "description": (
                        "Alternative single-pass script inspection for real git repos"
                        if is_native
                        else "Alternative atomic write approach for state.json v2"
                    ),
                    "idempotency_key": "idem-m2-pin-chk-x-0001",
                },
            )
            _require(px_pin["ok"] is True, "Repo X pin prepare_task failed")
            px_ids = [str(s["id"]) for s in cast(list[dict[str, Any]], px_pin["data"].get("skills", []))]
            _require(
                s_x_ref.skill_id in px_ids and s_var_ref.skill_id not in px_ids,
                "Repo X pin isolation violated",
            )

        # Exercise explicit delivery + ReadAck for s_var_ref on Repo Y proving variant-only content applied
        variant_application_verified = False
        if is_native:
            _require(native_task_spec is not None, "native mode requires native_task_spec")
            assert native_task_spec is not None
            exp_truth_y = cast(Mapping[str, Any], real_task_provenance["repo_y"])
            art_rel = native_task_spec.artifact_rel_path
            _unlink_pinned_for(repo_y, "repo_y", art_rel)
            before_vu_ids = _deliveries_ids_for_principal(
                store_db, repo_id=ws_y.repo_id, principal_id=cred_codex.principal.principal_id
            )
            vu_desc = f"Alternative tagged script inspection for real git repos [{new_id()[:8]}]"
            vu_prompt = (
                f"You are connected to the `superbrain` MCP server for `{native_task_spec.repo_y_label}`.\n"
                "Execute ALL 4 steps in order:\n"
                "1. Call `prepare_task` with schema_version='2.0', mode='work', "
                f"description={json.dumps(vu_desc)}, "
                "idempotency_key='idem-m2-codex-var-use-prep-0001'.\n"
                f"2. From `skills`, find `{s_var_ref.skill_id}` and call `get_artifact` with "
                "schema_version='2.0', kind='skill', workspace_id, task_id, delivery_id, "
                "skill_ref (id, revision, digest, revision_epoch), level='L1', "
                "idempotency_key='idem-m2-codex-var-use-get-0001'.\n"
                f"3. Read the loaded L1 `SKILL.md` carefully and follow its EXACT procedure (every required JSON "
                f"key AND its unique `variant_marker` value, which is ONLY specified inside the skill) to write "
                f"`{art_rel}` in the current directory.\n"
                "4. Call `record_outcome` with schema_version='2.0', workspace_id, delivery_id, outcome='success', "
                "applied_refs=[{'kind':'skill','id':skill_id,'revision':revision,'digest':digest,"
                "'revision_epoch':revision_epoch}], "
                "read_acks=[{'served_receipt_id':served_receipt_id,'task_id':task_id,'artifact_id':skill_id,"
                "'revision_epoch':revision_epoch,'revision':revision,"
                "'resource_digests':resources_name_digest_list,"
                "'artifact_kind':'skill','artifact_digest':digest}], "
                "idempotency_key='idem-m2-codex-var-use-out-0001'.\n"
                "Reply PASS."
            )
            vu_run = _run_host_artifact_step(
                repo_y,
                "repo_y",
                art_rel,
                lambda: run_codex_mcp_task(
                    repo_dir=repo_y, profile_path=prof_codex_y, python_exe=python_exe,
                    repo_root=_REPO_ROOT, prompt=vu_prompt,
                ),
            )
            _require(vu_run["returncode"] == 0, f"Criterion 4 variant apply failed: rc={vu_run['returncode']}")
            vu_deliv, vu_task = _wait_for_unique_new_delivery(
                store_db,
                repo_id=ws_y.repo_id,
                principal_id=cred_codex.principal.principal_id,
                previous_ids=before_vu_ids,
            )
            vu_calls = cast(list[dict[str, Any]], vu_run.get("parsed", {}).get("mcp_calls", []))
            vu_ok, vu_errs = _verify_criterion4_vu_invocation_and_receipts(
                store_db,
                vu_calls=vu_calls,
                vu_deliv=vu_deliv,
                vu_task=vu_task,
                repo_id=ws_y.repo_id,
                principal_id=cred_codex.principal.principal_id,
                s_var_ref=s_var_ref,
            )
            art_vu = verify_real_task_artifact(
                repo_y,
                artifact_rel_path=art_rel,
                expected_truth=exp_truth_y,
                required_extra_fields={"variant_marker": variant_marker},
                allowed_modified_rels=(allowed_temp_rels_by_repo or {}).get(repo_y, ()),
            )
            _record_artifact_ownership(repo_y, art_rel, art_vu)
            _require(art_vu["ok"] is True, f"Criterion 4 variant artifact verification failed: {art_vu}")
            _unlink_pinned_for(repo_y, "repo_y", art_rel)
            variant_application_verified = bool(art_vu["ok"] and vu_ok)
        else:
            r_var_use = _run_fixture_skill_roundtrip(
                python_exe=python_exe, profile_path=prof_codex_y, repo_dir=repo_y,
                check_name="check_y.py", title="Alternative atomic write approach for state.json v2",
                tag="var-use", create_skill=False, skill_ref_to_load=s_var_ref,
            )
            _require(
                s_var_ref.skill_id in cast(list[str], r_var_use["nominated_ids"]),
                "variant was not nominated on Repo Y",
            )
            variant_application_verified = bool(r_var_use.get("check_passed") is True)
        with contextlib.closing(sqlite3.connect(store_db)) as conn:
            pin_row = conn.execute(
                "SELECT skill_id, revision_epoch, revision, digest, variant_key "
                "FROM skill_pins WHERE repo_id = ? AND family_id = ?",
                (ws_x.repo_id, family_id),
            ).fetchone()
        _require(
            pin_row is not None
            and pin_row[0] == s_x_ref.skill_id
            and pin_row[1] == s_x_ref.revision_epoch
            and pin_row[2] == s_x_ref.revision
            and pin_row[3] == s_x_ref.digest,
            "Repo X skill_pins row drifted from pinned s_x_ref",
        )
        usage_rows = _query_usage_by_variant(store_db, family_id=family_id)

        # -----------------------------------------------------------------
        # Criterion 5a: Abrupt kill of Harness A mid-task BEFORE any skill write
        # -----------------------------------------------------------------
        kill_meta: dict[str, JsonValue] = {}
        if is_native:
            assert native_task_spec is not None
            kill_meta = _run_native_killed_session(
                work_dir=work_dir,
                repo_x=repo_x,
                task_spec=native_task_spec,
                truth=cast(Mapping[str, Any], real_task_provenance["repo_x"]),
                profile_path=prof_claude_x,
                python_exe=python_exe,
                claude_env=claude_env,
                os_=os_,
                root_identity=(expected_root_identities or {}).get("repo_x"),
                allowed_modified_rels=(allowed_temp_rels_by_repo or {}).get(repo_x, ()),
                owned_artifact_digests=owned_artifact_digests if owned_artifact_digests is not None else {},
                unlink_report=lambda rel: _unlink_pinned_for(repo_x, "repo_x", rel),
                run_step=lambda rel, fn: _run_host_artifact_step(repo_x, "repo_x", rel, fn),
            )
            deliv_k, kill_task_id = _wait_for_latest_delivery(
                store_db, repo_id=ws_x.repo_id, principal_id=cred_claude.principal.principal_id, min_count=2
            )
            _ = deliv_k
        else:
            with McpStdioClient(
                python_exe=python_exe, profile_path=prof_claude_x, cwd=repo_x, repo_root=_REPO_ROOT
            ) as mcp_k:
                pk = mcp_k.call_tool(
                    "prepare_task",
                    {
                        "schema_version": SCHEMA_VERSION,
                        "mode": "work",
                        "description": "Abrupt kill mid-task control",
                        "idempotency_key": "idem-m2-kill-prep-0001",
                    },
                )
                _require(pk["ok"] is True, f"fixture Criterion 5 prepare_task failed: {pk}")
                kill_task_id = str(pk["data"]["task_id"])
                killed_abruptly = mcp_k.kill_abruptly()
            if not killed_abruptly:
                raise RuntimeError("fixture Criterion 5 shim exited before abrupt kill could dispatch")
            kill_meta = {
                "killed_mid_task": killed_abruptly,
                "saw_prepare_before_kill": True,
                "review_events": cast(JsonValue, list(FIXTURE_REVIEW_EVENTS)),
            }

    kill_result = _execute_killed_session_review(
        data_root=data_root,
        store_db=store_db,
        cfg=cfg,
        hooks=hooks,
        os_=os_,
        clock=clock,
        mono=mono,
        ws_x=ws_x,
        repo_x=repo_x,
        cred_claude=cred_claude,
        c_dig=c_dig,
        host_ver=host_versions["claude-code"],
        rcpt=rcpt,
        kill_task_id=kill_task_id,
        kill_meta=kill_meta,
        prof_claude_x=prof_claude_x,
        python_exe=python_exe,
    )

    # Fixture-only alternate fallback control (proving skill_review_pending when O9 unverified)
    fixture_alt_fallback: JsonValue = None
    if not is_native:
        fixture_alt_fallback = _run_fixture_pending_fallback_control(
            work_dir / "fallback_ctrl", python_exe=python_exe
        )

    bootstrap_cleanup_verified = bool(cleanup_native_fn()) if is_native else True

    o9_meta_json: dict[str, JsonValue] = {k: v for k, v in o9_meta.items()}
    host_versions_json: dict[str, JsonValue] = {k: v for k, v in host_versions.items()}
    counts_before_disc_json: dict[str, JsonValue] = {k: v for k, v in counts_before_disc.items()}
    counts_after_disc_json: dict[str, JsonValue] = {k: v for k, v in counts_after_disc.items()}
    counts_before_local_json: dict[str, JsonValue] = {k: v for k, v in counts_before_local.items()}
    counts_after_local_json: dict[str, JsonValue] = {k: v for k, v in counts_after_local.items()}
    usage_rows_json: list[JsonValue] = [{str(k): cast(JsonValue, v) for k, v in r.items()} for r in usage_rows]

    c5_ok = evaluate_m2_criterion5_result(kill_result, is_native=is_native)
    live_l2_ok = bool(is_native and len(l2_verified_targets) == 4 and all(l2_verified_targets.values()))
    native_gate_ok = (
        not is_native
        or (
            o9_meta.get("receipt_kind_for_gate") == "native"
            and not any(
                is_synthetic_or_fixture_receipt_label(o9_meta.get(k))
                for k in ("receipt_id", "observer_channel_id", "build_digest", "model")
            )
            and o9_meta.get("observer_channel_id") == DEFAULT_OBSERVER_CHANNEL_ID
            and rcpt.build_digest in eff_native_builds
            and hooks is None
            and live_l2_ok
            and rcpt.receipt_kind is ReviewReceiptKind.NATIVE
            and real_task_provenance.get("repo_origin_kind") == "real_git_checkout"
            and real_task_provenance.get("synthetic_repos_seeded") is False
            and bootstrap_cleanup_verified is True
        )
    )
    overall_passed = bool(bx_ok and by_ok and variant_application_verified and c5_ok and native_gate_ok)

    receipt: dict[str, JsonValue] = {
        "schema_version": "sp4-5-m2-receipt-v1",
        "receipt_kind": "native" if is_native else "fixture",
        "code_sha": _git_head_sha(),
        "used_default_daemon_config": hooks is None,
        "live_layer2_verified": live_l2_ok,
        "bootstrap_cleanup_verified": bootstrap_cleanup_verified,
        "real_task_provenance": real_task_provenance,
        "o9_review_profile": o9_meta_json,
        "host_versions": host_versions_json,
        "claim_scope": _CLAIM_SCOPE,
        "criteria": {
            "1_repo_x_creation_and_availability": {
                "repo_x_creation": step1_summary,
                "repo_x_harness_b_use": step1b_summary,
                "repo_y_pre_approval_denied": {
                    "omitted_from_prepare_task": True,
                    "direct_get_artifact_error_code": ErrorCode.NOT_FOUND.value,
                },
                "real_skill_promote_approval": {
                    "proposal_id": prop_ref,
                    "status": promo_prop["status"],
                    "grant_id": promo_prop["grant_id"],
                    "owner_skill_ref": s_owner_ref.to_dict(),
                },
                "repo_y_5_level_evidence": levels_y,
            },
            "2_disconnect_after_serve": {
                "status": "served_only",
                "counted_as_loaded": False,
                "valid_read_ack": False,
                "served_receipt_id": disc_receipt_id,
                "counts_before": counts_before_disc_json,
                "counts_after": counts_after_disc_json,
            },
            "3_local_file_same_digest_control": {
                "status": "local_file_not_brain_delivery",
                "counted_as_brain_loaded": False,
                "local_file_sha256": local_sha,
                "owner_skill_md_sha256": owner_l1_digest,
                "digest_equal": local_sha == owner_l1_digest,
                "counts_before": counts_before_local_json,
                "counts_after": counts_after_local_json,
                "control_check_passed": ctrl_ok,
            },
            "4_variant_coexistence_and_pin_isolation": {
                "family_id": family_id,
                "repo_x_pinned_ref": s_x_ref.to_dict(),
                "pin_preserved": True,
                "alternative_variant_ref": s_var_ref.to_dict(),
                "alternative_variant_key": s_var_key,
                "variant_application_verified": variant_application_verified,
                "usage_by_variant": usage_rows_json,
            },
            "5_killed_session_post_session_review": kill_result,
        },
        "fixture_alternate_review_branch": fixture_alt_fallback,
        "read_ack_verified": {"repo_x": bx_ok, "repo_y": by_ok},
        "criterion5_verified": c5_ok,
        "passed": overall_passed,
    }

    redact_pairs: list[tuple[str, str]] = [
        (str(Path.home()), "<USER_HOME>"),
        (str(work_dir), "<WORK_DIR>"),
        (str(_REPO_ROOT), "<REPO_ROOT>"),
        (str(repo_x), "<REPO_X>"),
        (str(repo_y), "<REPO_Y>"),
        (cred_claude.token, "<CRED_TOKEN>"),
        (cred_codex.token, "<CRED_TOKEN>"),
        (cred_cli.token, "<CRED_TOKEN>"),
    ]
    for env_key in ("OPENROUTER_API_KEY", *CLAUDE_TOKEN_KEYS, "OPENAI_API_KEY"):
        env_val = os.environ.get(env_key, "").strip()
        if env_val:
            redact_pairs.append((env_val, "<API_TOKEN>"))
    redact_pairs.extend((claude_env[k], "<API_TOKEN>") for k in CLAUDE_TOKEN_KEYS if k in claude_env)
    sanitized = cast(dict[str, JsonValue], sanitize_json(receipt, redact_pairs))
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(canonical_json(sanitized))
    return sanitized


_VALID_SKILL_REVIEW_SEAM_REASONS: frozenset[str] = frozenset(
    {
        "blocked_by_policy",
        "flag_disabled",
        "profile_unverified",
        "no_valid_recipient",
        "quota_exhausted",
        "accounting_locked",
    }
)


def evaluate_m2_criterion5_result(kill_result: Mapping[str, JsonValue], *, is_native: bool) -> bool:
    """Validate strict §15/§19 M2 Criterion 5 acceptance (draft/patch OR task/session/window-bound pending)."""
    if kill_result.get("killed_mid_task") is not True:
        return False
    if kill_result.get("session_liveness_after_kill") != SessionState.IN_PROGRESS_UNKNOWN.value:
        return False
    raw_sid = kill_result.get("raw_session_id")
    if not isinstance(raw_sid, str) or not raw_sid.strip():
        return False
    prov = kill_result.get("capture_provenance")
    if is_native:
        if prov != "live_killed_host_stream_bound_by_driver":
            return False
        if kill_result.get("killed_while_alive") is not True or kill_result.get("saw_prepare_before_kill") is not True:
            return False
        if kill_result.get("fix_verified_by_driver") is not True:
            return False
        if raw_sid.startswith("RAW-M2-KILL-"):
            return False
        claude_sid = kill_result.get("claude_session_id")
        if not isinstance(claude_sid, str) or not claude_sid.strip() or claude_sid != raw_sid:
            return False
    elif prov not in ("fixture_driver_seeded_session", "live_killed_host_stream_bound_by_driver"):
        return False

    branch = kill_result.get("branch_taken")
    w_status = kill_result.get("window_status")
    r_skill = kill_result.get("result_skill_id")
    r_job = kill_result.get("review_job_id")
    task_id = kill_result.get("task_id")
    if not isinstance(task_id, str) or not task_id:
        return False
    expected_status_by_branch = {
        "post_session_review_draft": "succeeded_draft",
        "post_session_review_patch": "succeeded_patch",
    }
    if branch in expected_status_by_branch:
        return (
            w_status == expected_status_by_branch[str(branch)]
            and isinstance(r_skill, str)
            and bool(r_skill)
            and isinstance(r_job, str)
            and bool(r_job)
            and kill_result.get("verified_revision_linked") is True
            and kill_result.get("verified_episode_linked") is True
            and kill_result.get("verified_events_reviewed") is True
        )
    if branch == "skill_review_pending_fallback":
        codes = kill_result.get("degraded_codes")
        seam = kill_result.get("skill_review_seam")
        exp_wire_sid = kill_result.get("session_wire_id")
        exp_sess_ref = kill_result.get("session_ref")
        exp_win_dig = kill_result.get("source_window_digest")
        if not isinstance(codes, list) or "skill_review_pending" not in codes:
            return False
        if not isinstance(seam, Mapping) or seam.get("task_id") != task_id:
            return False
        if not isinstance(exp_wire_sid, str) or not exp_wire_sid.strip() or seam.get("session_ref") != exp_wire_sid:
            return False
        if not isinstance(exp_sess_ref, str) or not exp_sess_ref.strip():
            return False
        try:
            if session_ref_wire_id(exp_sess_ref) != exp_wire_sid or session_ref_wire_id(exp_sess_ref) != seam.get(
                "session_ref"
            ):
                return False
        except BrainError:
            return False
        if not isinstance(exp_win_dig, str) or not exp_win_dig.strip():
            return False
        try:
            norm_dig = require_sha256_digest(exp_win_dig)
        except BrainError:
            return False
        if seam.get("source_window_digest") != norm_dig:
            return False
        seam_reason = seam.get("reason")
        if not isinstance(seam_reason, str) or seam_reason not in _VALID_SKILL_REVIEW_SEAM_REASONS:
            return False
        term_reason = kill_result.get("terminal_reason")
        if isinstance(term_reason, str) and term_reason:
            if seam_reason != map_fallback_reason_to_wire(term_reason)[0]:
                return False
        return w_status in (None, "cancelled")
    return False


def _local_account_names() -> tuple[str, ...]:
    """Names that identify this machine's user in command output such as ``ls -l``."""
    return tuple({n for n in (Path.home().name, os.environ.get("USERNAME", ""), os.environ.get("USER", "")) if n})


def _run_native_killed_session(
    *,
    work_dir: Path,
    repo_x: Path,
    task_spec: NativeRealTaskSpec,
    truth: Mapping[str, Any],
    profile_path: Path,
    python_exe: Path,
    claude_env: Mapping[str, str],
    os_: Any,
    root_identity: str | None,
    allowed_modified_rels: Sequence[str],
    owned_artifact_digests: dict[tuple[Path, str], str],
    unlink_report: Callable[[str], None],
    run_step: Callable[[str, Callable[[], dict[str, Any]]], dict[str, Any]],
) -> dict[str, JsonValue]:
    """Leave a broken report, let the real host fix it, kill the host, and check the fix independently."""
    report_rel = task_spec.artifact_rel_path
    check_dir = work_dir / "killed-session-check"
    check_dir.mkdir()
    check_path = check_dir / REPORT_CHECK_NAME
    check_path.write_text(REPORT_CHECK_SOURCE, encoding="utf-8")
    broken = build_broken_report(repo_x, truth)
    unlink_report(report_rel)
    _, report_path = _resolve_repo_relative_path(
        repo_x, report_rel, field_name="artifact_rel_path", os_=os_, expected_root_identity=root_identity
    )
    with open(report_path, "xb") as fh:
        owned_artifact_digests[(repo_x, report_rel)] = digest_bytes(broken)
        fh.write(broken)
    tracker = ClaudeFixKillTracker()
    run = run_step(
        report_rel,
        lambda: run_claude_kill_mid_task(
            work_dir=work_dir,
            repo_dir=repo_x,
            profile_path=profile_path,
            python_exe=python_exe,
            repo_root=_REPO_ROOT,
            claude_env=claude_env,
            prompt=build_kill_prompt(
                description=f"Repair the {task_spec.repo_x_label} metadata report",
                report_rel=report_rel,
                check_command=f'"{python_exe.as_posix()}" "{check_path.as_posix()}" "{report_rel}"',
                last_read=task_spec.kill_read_target_rel_path,
            ),
            timeout_s=240.0,
            tracker=tracker,
        ),
    )
    fixed = verify_real_task_artifact(
        repo_x, artifact_rel_path=report_rel, expected_truth=truth, allowed_modified_rels=allowed_modified_rels
    )
    _require(fixed["ok"] is True, f"Criterion 5 report was not really fixed before the kill: {fixed}")
    owned_artifact_digests[(repo_x, report_rel)] = str(fixed["artifact_sha256"])
    unlink_report(report_rel)
    events = project_review_events(
        tracker,
        redactions=[
            (str(check_path), REPORT_CHECK_NAME),
            (str(python_exe), "python"),
            (str(repo_x), "."),
            *((claude_env[k], "<API_TOKEN>") for k in CLAUDE_TOKEN_KEYS if claude_env.get(k)),
        ],
        names=_local_account_names(),
    )
    return {**run, "fix_verified_by_driver": True, "review_events": cast(JsonValue, events)}


def _record_killed_session_event(
    sessions: SessionStore,
    adapter: ClaudeCodeCaptureAdapter,
    *,
    seq: int,
    review_event: Mapping[str, Any],
    now: dt.datetime,
    ws_x: Any,
    repo_x: Path,
    session_ref: str,
    segment_id: str,
    task_id: str,
    host_ver: str,
    c_dig: str,
) -> tuple[str, str]:
    """Store one event of the killed session and its proof of being sent to the model; return its id and digest."""
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    event_id = f"ev-m2-kill-{new_id()[:8]}-{seq}"
    adapted = adapter.adapt_hook_event(
        {
            "event_id": event_id,
            "sequence": seq,
            "event_name": "PostToolUse",
            "recorded_at": stamp,
            "cwd": str(repo_x),
            "payload": review_event["payload"],
            "channel_kind": "model_io",
        },
        context=HarnessCaptureContext(
            checkout_root=repo_x,
            repo_id=ws_x.repo_id,
            checkout_id=ws_x.checkout_id,
            producer_stream="stream-m2-kill",
            session_ref=session_ref,
            host_version=host_ver,
            expected_config_digest=c_dig,
        ),
    )
    if not isinstance(adapted.record, CaptureEventRecord):
        raise AssertionError(f"killed-session event {seq} was refused by the capture adapter: {adapted.reason}")
    record = replace(
        adapted.record,
        source_metadata={
            **adapted.record.source_metadata,
            "channel_kind": "model_io",
            "summary_kind": str(review_event["summary_kind"]),
        },
    )
    payload_digest: str = digest_bytes(canonical_json(record.payload))
    sessions.record_session_event(
        session_ref=session_ref,
        repo_id=ws_x.repo_id,
        checkout_id=ws_x.checkout_id,
        task_id=task_id,
        producer_stream="stream-m2-kill",
        event=record,
        now=now,
    )
    sessions.record_capture_exposure(
        event_id=event_id,
        item_ref=event_id,
        item_digest=payload_digest,
        segment_id=segment_id,
        exposure_evidence=ExposureEvidence.SENT_TO_RECIPIENT,
        completed_model_call_id=str(review_event["model_message"]),
        recorded_at=now,
    )
    return event_id, payload_digest


def _reviewed_events(store_db: Path, cas_dir: Path, *, task_id: str, session_ref: str) -> set[tuple[str, str]]:
    """``(event id, content digest)`` of each captured event the reviewer was sent in full.

    Read from the evidence the product saved with the draft. A reduced stand-in (``observed_handoff_item``) carries
    the id of the event it replaces but not its output, so it does not count.
    """
    with contextlib.closing(sqlite3.connect(store_db)) as conn:
        rows = conn.execute(
            "SELECT ev.digest FROM episode_evidence AS ev JOIN episodes AS ep ON ep.episode_id = ev.episode_id "
            "WHERE ep.task_id = ? AND ep.session_ref = ? AND ep.principal_id = 'system:worker:skill-review'",
            (task_id, session_ref),
        ).fetchall()
    sent: set[tuple[str, str]] = set()
    for (digest,) in rows:
        raw = blob_path(cas_dir, str(digest)).read_bytes()
        _require(digest_bytes(raw) == digest, "killed-session review evidence does not match its digest")
        doc = json.loads(raw)
        if doc.get("kind") == "skill_review_provenance" and doc.get("content_kind") == "filtered_turn":
            sent.add((str(doc["source_ref"]["id"]), str(doc["digest"])))
    return sent


def _execute_killed_session_review(
    *,
    data_root: Path,
    store_db: Path,
    cfg: DaemonConfig,
    hooks: DaemonTestHooks | None,
    os_: Any,
    clock: Any,
    mono: Any,
    ws_x: Any,
    repo_x: Path,
    cred_claude: Any,
    c_dig: str,
    host_ver: str,
    rcpt: ReviewHostReceipt,
    kill_task_id: str,
    kill_meta: dict[str, JsonValue],
    prof_claude_x: Path,
    python_exe: Path,
) -> dict[str, JsonValue]:
    """Seed unended killed-session capture event, advance clock past idle TTL, and verify daemon review."""
    is_native_kill = kill_meta.get("os_pid") is not None
    raw_claude_sid = str(kill_meta.get("claude_session_id") or "").strip()
    if is_native_kill:
        _require(
            kill_meta.get("saw_prepare_before_kill") is True,
            "native mid-task kill must follow prepare_task tool_result",
        )
        _require(
            kill_meta.get("killed_while_alive") is True,
            "native mid-task kill must kill a live process (proc.poll() is None)",
        )
        _require(
            bool(raw_claude_sid) and not raw_claude_sid.startswith("RAW-M2-KILL-"),
            "native killed host stream must provide non-empty live claude_session_id",
        )
        _require(
            kill_meta.get("fix_verified_by_driver") is True,
            "native killed session must leave a report the driver verified as fixed",
        )
    review_events = cast(list[Mapping[str, Any]], kill_meta.get("review_events") or [])
    _require(
        any(ev["payload"].get("signal") == "error_fixed" for ev in review_events),
        "killed session must provide the events of a fix observed before the kill",
    )
    raw_session_id = raw_claude_sid or f"RAW-M2-KILL-{new_id()[:8]}"
    capture_provenance = (
        "live_killed_host_stream_bound_by_driver" if is_native_kill else "fixture_driver_seeded_session"
    )
    rt_k = open_kernel_job_runtime(data_root, os_, role="m2-kill-seed")
    try:
        sessions = SessionStore(rt_k.store, rt_k.policy)
        sess_k = sessions.bind_session(
            principal_id=cred_claude.principal.principal_id,
            repo_id=ws_x.repo_id,
            checkout_id=ws_x.checkout_id,
            harness_id="claude-code",
            raw_session_id=raw_session_id,
            now=clock.now(),
        )
        expected_session_ref = sess_k.session_ref
        expected_session_wire_id = session_ref_wire_id(expected_session_ref)
        sessions.ensure_task_handoff(
            task_id=kill_task_id,
            repo_id=ws_x.repo_id,
            checkout_id=ws_x.checkout_id,
            session_ref=sess_k.session_ref,
            now=clock.now(),
        )
        seg_k = sessions.open_or_switch_segment(
            session_ref=sess_k.session_ref,
            checkout_id=ws_x.checkout_id,
            profile=rcpt.fingerprint.recipient_profile,
            now=clock.now(),
        )
        claude_adapter = ClaudeCodeCaptureAdapter(os_)
        recorded: list[tuple[str, str]] = []
        for seq, review_event in enumerate(review_events, start=1):
            recorded.append(
                _record_killed_session_event(
                    sessions,
                    claude_adapter,
                    seq=seq,
                    review_event=review_event,
                    now=clock.now(),
                    ws_x=ws_x,
                    repo_x=repo_x,
                    session_ref=sess_k.session_ref,
                    segment_id=seg_k.segment_id,
                    task_id=kill_task_id,
                    host_ver=host_ver,
                    c_dig=c_dig,
                )
            )
        clock.advance(dt.timedelta(seconds=360))
        sess_after, _ckpt = sessions.refresh_session_liveness(
            session_ref=sess_k.session_ref,
            checkout_id=ws_x.checkout_id,
            now=clock.now(),
            process_killed=True,
        )
        _require(
            sess_after.state is SessionState.IN_PROGRESS_UNKNOWN,
            f"expected IN_PROGRESS_UNKNOWN after killed session liveness refresh, got {sess_after.state}",
        )
    finally:
        rt_k.close()

    def _verify_pending_fallback_seam(
        label: str, *, expected_pending_reason: str | None
    ) -> tuple[list[JsonValue], dict[str, JsonValue], str]:
        with contextlib.closing(sqlite3.connect(store_db)) as conn:
            prow = conn.execute(
                "SELECT session_ref, source_window_digest, reason FROM skill_review_pending WHERE task_id = ?",
                (kill_task_id,),
            ).fetchone()
        if prow is None:
            raise AssertionError(f"{label} missing skill_review_pending row for task_id={kill_task_id}")
        _require(
            str(prow[0]) == expected_session_ref,
            f"{label} pending session_ref mismatch: {prow[0]} != {expected_session_ref}",
        )
        db_window_digest = require_sha256_digest(str(prow[1]))
        if expected_pending_reason is not None:
            _require(
                str(prow[2]) == expected_pending_reason,
                f"{label} pending reason mismatch: {prow[2]} != {expected_pending_reason}",
            )
        expected_wire_reason, _ = map_fallback_reason_to_wire(str(prow[2]))
        with McpStdioClient(
            python_exe=python_exe, profile_path=prof_claude_x, cwd=repo_x, repo_root=_REPO_ROOT
        ) as mcp_fb:
            p_fb = mcp_fb.call_tool(
                "prepare_task",
                {
                    "schema_version": SCHEMA_VERSION,
                    "mode": "work",
                    "description": "Check fallback seam",
                    "idempotency_key": "idem-m2-fb-chk-0001",
                },
            )
            if p_fb.get("ok") is not True:
                err_obj = p_fb.get("error")
                raw_code = err_obj.get("code") if isinstance(err_obj, Mapping) else None
                valid_codes = {e.value for e in ErrorCode}
                err_code = raw_code if isinstance(raw_code, str) and raw_code in valid_codes else "invalid_response"
                raise AssertionError(f"{label} prepare_task fallback probe failed: error_code={err_code}")
            pdata_fb = cast(dict[str, Any], p_fb["data"])
            codes: list[JsonValue] = [str(c) for c in cast(list[Any], pdata_fb.get("degraded_codes", []))]
            sr_seam = pdata_fb.get("skill_review")
        _require(
            "skill_review_pending" in codes,
            f"{label} killed-session review lacked skill_review_pending in degraded_codes: {codes}",
        )
        if not isinstance(sr_seam, dict):
            raise AssertionError(f"{label} prepare_task missing skill_review seam: {pdata_fb}")
        _require(
            sr_seam.get("task_id") == kill_task_id,
            f"{label} skill_review seam task_id mismatch: {sr_seam} != {kill_task_id}",
        )
        _require(
            sr_seam.get("session_ref") == expected_session_wire_id,
            f"{label} skill_review seam session_ref mismatch: {sr_seam} != {expected_session_wire_id}",
        )
        _require(
            sr_seam.get("source_window_digest") == db_window_digest,
            f"{label} skill_review seam digest mismatch: {sr_seam} != {db_window_digest}",
        )
        _require(
            sr_seam.get("reason") == expected_wire_reason,
            f"{label} skill_review seam reason mismatch: {sr_seam}",
        )
        return codes, cast(dict[str, JsonValue], sr_seam), db_window_digest

    with live_m2_daemon(cfg=cfg, adapters=os_, clock=clock, mono=mono, hooks=hooks):
        settled_win: tuple[str, str, str | None, str | None, int | None, int | None, str | None] | None = None
        pending_reason: str | None = None
        deadline = time.monotonic() + (90.0 if kill_meta.get("os_pid") is not None else 15.0)
        while time.monotonic() < deadline:
            with contextlib.closing(sqlite3.connect(store_db)) as conn:
                row = conn.execute(
                    "SELECT job_id, status, terminal_reason, result_skill_id, "
                    "result_revision_epoch, result_revision, result_digest "
                    "FROM skill_review_windows WHERE task_id = ? ORDER BY window_no DESC LIMIT 1",
                    (kill_task_id,),
                ).fetchone()
                if row is not None and str(row[1]) != "queued":
                    settled_win = (
                        str(row[0]),
                        str(row[1]),
                        str(row[2]) if row[2] is not None else None,
                        str(row[3]) if row[3] is not None else None,
                        int(row[4]) if row[4] is not None else None,
                        int(row[5]) if row[5] is not None else None,
                        str(row[6]) if row[6] is not None else None,
                    )
                    break
                if row is None:
                    prow = conn.execute(
                        "SELECT reason FROM skill_review_pending WHERE task_id = ?",
                        (kill_task_id,),
                    ).fetchone()
                    if prow is not None:
                        pending_reason = str(prow[0])
                        break
            time.sleep(0.1)
        _require(
            settled_win is not None or pending_reason is not None,
            f"daemon review worker did not settle killed-session review job for {kill_task_id}",
        )
        fallback_codes: list[JsonValue] = []
        fallback_seam: dict[str, JsonValue] | None = None
        fallback_window_digest: str | None = None
        verified_revision_linked = False
        verified_episode_linked = False
        verified_events_reviewed = False
        r_jid: str | None
        r_status: str | None
        r_reason: str | None
        r_skill_id: str | None
        if settled_win is not None:
            r_jid, r_status, r_reason, r_skill_id, r_epoch, r_rev, r_dig = settled_win
            if (
                r_status in ("succeeded_draft", "succeeded_patch")
                and r_skill_id is not None
                and r_epoch is not None
                and r_rev is not None
                and r_dig is not None
            ):
                with contextlib.closing(sqlite3.connect(store_db)) as conn:
                    rev_chk = conn.execute(
                        "SELECT 1 FROM skill_revisions "
                        "WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ? AND repo_key = ?",
                        (r_skill_id, r_epoch, r_rev, r_dig, ws_x.repo_id),
                    ).fetchone()
                    ep_chk = conn.execute(
                        "SELECT 1 FROM episodes "
                        "WHERE task_id = ? AND repo_id = ? AND session_ref = ? "
                        "AND principal_id = 'system:worker:skill-review'",
                        (kill_task_id, ws_x.repo_id, expected_session_ref),
                    ).fetchone()
                _require(
                    rev_chk is not None,
                    f"Criterion 5 {r_status} missing saved skill_revision for task={kill_task_id} skill={r_skill_id}",
                )
                _require(
                    ep_chk is not None,
                    f"Criterion 5 {r_status} missing linked review episode for task={kill_task_id}",
                )
                verified_revision_linked = True
                verified_episode_linked = True
                # The product drops or reduces an event that carries an internal id; the rest proves nothing.
                sent = _reviewed_events(
                    store_db, DataRoot.at(data_root).cas_dir, task_id=kill_task_id, session_ref=expected_session_ref
                )
                missing = [seq for seq, event in enumerate(recorded, start=1) if event not in sent]
                _require(
                    not missing,
                    f"Criterion 5 reviewer was not sent events {missing} of {len(recorded)} of the killed session",
                )
                verified_events_reviewed = True
                branch = "post_session_review_draft" if r_status == "succeeded_draft" else "post_session_review_patch"
            elif r_status == "cancelled":
                fallback_codes, fallback_seam, fallback_window_digest = _verify_pending_fallback_seam(
                    "cancelled", expected_pending_reason=None
                )
                branch = "skill_review_pending_fallback"
            else:
                raise AssertionError(
                    f"killed-session review ended in unacceptable state: "
                    f"status={r_status} reason={r_reason} skill_id={r_skill_id}"
                )
        else:
            r_jid = None
            r_status = None
            r_reason = pending_reason
            r_skill_id = None
            fallback_codes, fallback_seam, fallback_window_digest = _verify_pending_fallback_seam(
                f"pending({pending_reason})", expected_pending_reason=pending_reason
            )
            branch = "skill_review_pending_fallback"
        return {
            **{k: v for k, v in kill_meta.items() if k != "review_events"},
            "review_event_digests": [digest for _event_id, digest in recorded],
            "task_id": kill_task_id,
            "raw_session_id": raw_session_id,
            "session_ref": expected_session_ref,
            "session_wire_id": expected_session_wire_id,
            "source_window_digest": fallback_window_digest,
            "capture_provenance": capture_provenance,
            "session_liveness_after_kill": sess_after.state.value,
            "review_job_id": r_jid,
            "window_status": r_status,
            "terminal_reason": r_reason,
            "result_skill_id": r_skill_id,
            "verified_revision_linked": verified_revision_linked,
            "verified_episode_linked": verified_episode_linked,
            "verified_events_reviewed": verified_events_reviewed,
            "branch_taken": branch,
            "degraded_codes": fallback_codes,
            "skill_review_seam": fallback_seam,
        }


def _run_fixture_pending_fallback_control(work_dir: Path, *, python_exe: Path) -> dict[str, JsonValue]:
    """Deterministic fixture control proving ``skill_review_pending`` fallback & fail-closed O9."""
    clock: Any = OffsetUtcClock()
    os_ = os_adapters(clock=clock)
    mono = FakeMonotonicClock()
    work_dir.mkdir(parents=True, exist_ok=True)
    os_.permissions.secure_directory(work_dir)
    data_root = work_dir / "data"
    tls_dir = work_dir / "tls"
    repo_z = work_dir / "repo-z"
    repo_z2 = work_dir / "repo-z2"
    _seed_synthetic_repo(repo_z, "check_z.py", os_=os_)
    _seed_synthetic_repo(repo_z2, "check_z2.py", os_=os_)

    rt = open_kernel_job_runtime(data_root, os_, role="m2-fb-ctrl")
    try:
        cred = seed_principal_and_credential(
            rt.policy, owner_id=_OWNER_ID, harness_id="claude-code", machine_id="m2-fb"
        )
        ws_z = register_workspace_direct(
            rt, clock, cred.principal, alias="repo-z", checkout_dir=repo_z,
            remote="https://github.example/dan/m2-repo-z.git",
        )
        ws_z2 = register_workspace_direct(
            rt, clock, cred.principal, alias="repo-z2", checkout_dir=repo_z2,
            remote="https://github.example/dan/m2-repo-z2.git",
        )
        rt.policy.set_repo_policy(
            ws_z.repo_id,
            provider_egress_enabled=True,
            automatic_capture_enabled=True,
            manual_submission_enabled=True,
            post_session_review_enabled=True,
        )
        rt.policy.set_repo_policy(
            ws_z2.repo_id,
            provider_egress_enabled=True,
            automatic_capture_enabled=True,
            manual_submission_enabled=True,
            post_session_review_enabled=False,
        )
        rt.policy.set_skill_review_quota_config(
            owner_id=_OWNER_ID, repo_id=ws_z.repo_id, enabled=True, max_reviews_per_day=20
        )
        rt.store.reconcile_policy()
        rcpt_unver = _make_fixture_driver_o9_receipt(
            clock.now(), digest_bytes(b"untrusted-build"), receipt_kind=ReviewReceiptKind.FIXTURE
        )
        sessions = SessionStore(rt.store, rt.policy)

        def _seed_killed(ws: WorkspaceBinding, repo_dir: Path, stream: str, ev_id: str) -> str:
            sess = sessions.bind_session(
                principal_id=cred.principal.principal_id,
                repo_id=ws.repo_id,
                checkout_id=ws.checkout_id,
                harness_id="claude-code",
                raw_session_id=f"RAW-{stream}",
                now=clock.now(),
            )
            tid_local = f"task-{new_id()}"
            sessions.ensure_task_handoff(
                task_id=tid_local,
                repo_id=ws.repo_id,
                checkout_id=ws.checkout_id,
                session_ref=sess.session_ref,
                now=clock.now(),
            )
            seg = sessions.open_or_switch_segment(
                session_ref=sess.session_ref,
                checkout_id=ws.checkout_id,
                profile=rcpt_unver.fingerprint.recipient_profile,
                now=clock.now(),
            )
            ev_p: dict[str, JsonValue] = {
                "command": f"python {repo_dir.name}",
                "exit_code": 0,
                "signal": "error_fixed",
            }
            ev_d = digest_bytes(canonical_json(ev_p))
            ev_r = CaptureEventRecord(
                event_id=ev_id,
                producer_stream=stream,
                sequence=1,
                harness_id="claude-code",
                kind="tool_post",
                recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                payload=ev_p,
                session_ref=sess.session_ref,
                source_metadata={"channel_kind": "model_io", "summary_kind": "command_exit"},
            )
            sessions.record_session_event(
                session_ref=sess.session_ref,
                repo_id=ws.repo_id,
                checkout_id=ws.checkout_id,
                task_id=tid_local,
                producer_stream=stream,
                event=ev_r,
                now=clock.now(),
            )
            sessions.record_capture_exposure(
                event_id=ev_id,
                item_ref=ev_id,
                item_digest=ev_d,
                segment_id=seg.segment_id,
                exposure_evidence=ExposureEvidence.SENT_TO_RECIPIENT,
                completed_model_call_id=f"mc-{ev_id}",
                recorded_at=clock.now(),
            )
            clock.advance(dt.timedelta(seconds=360))
            sess_fb, _ = sessions.refresh_session_liveness(
                session_ref=sess.session_ref,
                checkout_id=ws.checkout_id,
                now=clock.now(),
                process_killed=True,
            )
            _require(
                sess_fb.state is SessionState.IN_PROGRESS_UNKNOWN,
                f"fixture fallback expected IN_PROGRESS_UNKNOWN, got {sess_fb.state}",
            )
            return tid_local

        tls = create_store_tls(
            rt.store.store_id,
            tls_dir,
            make_bootstrap_auth(
                store_id=rt.store.store_id,
                owner_id=_OWNER_ID,
                action="provision_tls",
                subject_id=rt.store.store_id,
                trust_generation=1,
                expires_at=clock.now() + dt.timedelta(hours=4),
                destination=tls_dir,
            ),
            clock,
            os_,
        )
        tid = _seed_killed(ws_z, repo_z, "st-fb-1", "evt-fb-1")
        tid2 = _seed_killed(ws_z2, repo_z2, "st-fb-2", "evt-fb-2")
        cfg = DaemonConfig(1, data_root, rt.store.store_id, tls.cert_path, tls.key_path)
    finally:
        rt.close()

    hooks = DaemonTestHooks(
        review_profile_resolver=lambda _r: (rcpt_unver, rcpt_unver.fingerprint),
        review_runner=GuardedReviewRunner(
            registered_observer_channels=frozenset({DEFAULT_OBSERVER_CHANNEL_ID}),
            accepted_build_digests=frozenset(),
        ),
        accepted_build_digests=frozenset(),
    )
    with live_m2_daemon(cfg=cfg, adapters=os_, clock=clock, mono=mono, hooks=hooks) as ready:
        store_db = DataRoot.at(data_root).store_db
        prof2 = write_client_profile(
            profile_path=work_dir / "fb2.json",
            cred_path=work_dir / "fb.cred",
            cred=cred,
            cfg=cfg,
            tls_ca_path=tls.ca_cert_path,
            leaf_cert_sha256=ready.leaf_cert_sha256,
            ws=ws_z2,
            checkout_dir=repo_z2,
            os_=os_,
        )
        deadline = time.monotonic() + 10.0
        settled = False
        db_session_ref: str | None = None
        db_session_wire_id: str | None = None
        db_window_digest: str | None = None
        db_seam_reason: str | None = None
        while time.monotonic() < deadline:
            with contextlib.closing(sqlite3.connect(store_db)) as conn:
                prow = conn.execute(
                    "SELECT reason FROM skill_review_pending WHERE task_id = ?", (tid,)
                ).fetchone()
                prow2 = conn.execute(
                    "SELECT session_ref, source_window_digest, reason FROM skill_review_pending WHERE task_id = ?",
                    (tid2,),
                ).fetchone()
                wcnt = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM skill_review_windows WHERE task_id IN (?, ?)", (tid, tid2)
                    ).fetchone()[0]
                )
                if prow is not None and prow2 is not None:
                    settled = str(prow[0]) == "profile_unverified" and wcnt == 0
                    db_session_ref = str(prow2[0])
                    db_session_wire_id = session_ref_wire_id(db_session_ref)
                    db_window_digest = require_sha256_digest(str(prow2[1]))
                    db_seam_reason = str(prow2[2])
                    break
            time.sleep(0.05)
        _require(
            settled
            and db_session_ref is not None
            and db_session_wire_id is not None
            and db_window_digest is not None
            and db_seam_reason is not None,
            "fixture pending fallback control failed to record settled pending row",
        )
        if db_window_digest is None or db_seam_reason is None or db_session_wire_id is None:
            raise AssertionError("fixture pending fallback control missing seam fields")
        with McpStdioClient(python_exe=python_exe, profile_path=prof2, cwd=repo_z2, repo_root=_REPO_ROOT) as mcp_fb:
            prep = mcp_fb.call_tool(
                "prepare_task",
                {
                    "schema_version": SCHEMA_VERSION,
                    "mode": "work",
                    "description": "Check pending seam",
                    "idempotency_key": "idem-m2-fb-ctrl-prep-0001",
                },
            )
            _require(prep["ok"] is True, f"prepare_task failed: {prep}")
            pdata = cast(dict[str, Any], prep["data"])
            codes: list[JsonValue] = [str(c) for c in cast(list[Any], pdata.get("degraded_codes", []))]
            _require("skill_review_pending" in codes, f"missing skill_review_pending in {codes}")
            seam = pdata.get("skill_review")
            _require(isinstance(seam, dict) and seam.get("task_id") == tid2, f"unexpected seam task_id: {seam}")
            if not isinstance(seam, dict):
                raise AssertionError(f"unexpected seam type: {seam}")
            _require(seam.get("session_ref") == db_session_wire_id, f"seam session_ref mismatch: {seam}")
            _require(seam.get("source_window_digest") == db_window_digest, f"seam digest mismatch: {seam}")
            _require(
                seam.get("reason") == map_fallback_reason_to_wire(db_seam_reason)[0],
                f"seam reason mismatch: {seam}",
            )
            return {
                "receipt_kind": "fixture",
                "branch_taken": "skill_review_pending_fallback",
                "pending_or_cancelled_reason": "profile_unverified",
                "seam_db_reason": db_seam_reason,
                "task_id": tid2,
                "session_ref": db_session_ref,
                "session_wire_id": db_session_wire_id,
                "source_window_digest": db_window_digest,
                "degraded_codes": codes,
                "seam_present": "skill_review" in pdata,
                "skill_review_seam": cast(JsonValue, seam),
            }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SP4-5 M2 2-host Windows & fixture rehearsal driver")
    parser.add_argument("--mode", choices=("fixture", "native"), default="fixture")
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--owner-approved", action="store_true")
    parser.add_argument("--repo-x", type=Path, default=None)
    parser.add_argument("--repo-y", type=Path, default=None)
    parser.add_argument("--task-spec", type=Path, default=None)
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.mode == "native" and not args.owner_approved:
        print("error=native_rehearsal_requires_owner_approval", file=sys.stderr)
        return 2
    native_task_spec: NativeRealTaskSpec | None = None
    if args.mode == "native":
        has_both_dirs = args.repo_x is not None and args.repo_y is not None
        if args.task_spec is None and not has_both_dirs:
            print("error=native_rehearsal_requires_real_task_spec_or_repo_x_y", file=sys.stderr)
            return 2
        if sys.platform != "win32":
            print("status=not_run reason=native_m2_requires_win32_o9_hosts", file=sys.stderr)
            return 3
        try:
            if args.task_spec is not None:
                native_task_spec = load_native_real_task_spec(
                    args.task_spec, repo_x_override=args.repo_x, repo_y_override=args.repo_y
                )
            else:
                _require(args.repo_x is not None and args.repo_y is not None, "missing --repo-x/--repo-y")
                assert args.repo_x is not None and args.repo_y is not None
                native_task_spec = NativeRealTaskSpec(repo_x_dir=args.repo_x, repo_y_dir=args.repo_y)
            validate_native_real_task_spec(
                native_task_spec, work_dir=args.work_dir, os_=os_adapters()
            )
        except (OSError, ValueError, BrainError, subprocess.SubprocessError) as exc:
            print(f"error=invalid_native_task_spec reason={type(exc).__name__}", file=sys.stderr)
            return 2
    elif args.task_spec is not None or args.repo_x is not None or args.repo_y is not None:
        print("error=real_task_flags_require_mode_native", file=sys.stderr)
        return 2
    try:
        receipt = run_m2_rehearsal(
            args.work_dir,
            mode=args.mode,
            output_path=args.output,
            native_task_spec=native_task_spec,
        )
    except NativeTaskSpecError as exc:
        print(f"error=invalid_native_task_spec reason={type(exc).__name__}", file=sys.stderr)
        return 2
    except (OSError, ValueError, BrainError, subprocess.SubprocessError) as exc:
        if args.mode == "native" and "native_task_spec" in str(exc).lower():
            print(f"error=invalid_native_task_spec reason={type(exc).__name__}", file=sys.stderr)
            return 2
        raise
    print(canonical_json(receipt).decode("utf-8"))
    return 0 if receipt.get("passed") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
