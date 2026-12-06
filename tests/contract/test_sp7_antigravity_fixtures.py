"""Standalone contract and negative-twin tests for SP7 Section B (Antigravity)."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from superbrain.core.canonical import canonical_json, digest_bytes

REPO_ROOT = Path(__file__).resolve().parents[2]
ANTIGRAVITY_DIR = REPO_ROOT / "tests" / "fixtures" / "sp7" / "antigravity"
CAPABILITY_DOC = REPO_ROOT / "docs" / "design" / "sp7" / "antigravity-capability-and-layer2.md"
SCHEMA_FILE = REPO_ROOT / "schemas" / "mcp-tools-v2.json"

EXPECTED_PIN: dict[str, str] = {
    "sp2_commit": "bd4ef4bab7e0066589565de88935e0f97e6d683b",
    "mcp_contract": "mcp-tools-v2",
    "schema_digest": "sha256:bf535ccd17a8f49cf5f3f31328689c3a0856e491666c71ae95d417c7433eea3b",
    "schema_canonical_sha256": "sha256:5e5be99f8c9b025bffb4ef2423697f1ef80881faa2f44017c12ff778def5aa1b",
    "sp7_fixture_schema_version": "sp7-harness-fixture-v1",
}

OPAQUE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
OBJECT_KIND_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SHA256_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
ISO_UTC_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z$")
MAX_CAPTURE_ENTRY_BYTES, MAX_CAPTURE_BATCH_EVENTS, MAX_CAPTURE_SEQUENCE = 1_044_480, 1024, (1 << 63) - 1
FORBIDDEN_CLIENT_CAPTURE_KEYS: frozenset[str] = frozenset(
    {"source", "source_verification", "exposure_evidence", "session_id", "raw_session_id"}
)
CAPTURE_GAP_REASONS: frozenset[str] = frozenset(
    "hook_timeout outbox_full privacy_rejected corrupted_tail daemon_rejected policy_disabled dropped".split()
)
AUTHORITY_ASK_COMMANDS: tuple[str, ...] = (
    "brain init", "brain review approve", "brain review reject", "brain apply", "brain rollback",
    "brain lesson confirm", "brain signer", "brain policy", "brain credential", "brain restore", "brain workspace link",
)
_FIXTURE_TOP_KEYS = set(
    "schema_version evidence_kind host_id observed_surface observed_version observed_os contract_pin cases".split()
)
_CASE_KEYS = set(
    "case_id scenario description sanitized_input expected_outcome waiting_for_data expected_error_code "
    "expected_envelopes expected_session_segments expected_exposure_evidence model_exchange_proof "
    "evidence_status assertions".split()
)
_INPUT_KEYS = {"channel_kind", "binding", "raw_events"}
_BINDING_KEYS = {"principal_id", "repo_id", "checkout_id", "producer_stream", "task_id"}
_EVENT_KEYS = set(
    "record_kind event_id producer_stream sequence harness_id kind recorded_at payload session_ref "
    "source_metadata".split()
)
_GAP_KEYS = set("record_kind gap_id producer_stream sequence reason recorded_at estimated_count duration_ms".split())
_SEGMENT_KEYS = {"segment_id", "segment_index", "session_ref", "recipient_profile"}
_PROFILE_KEYS = {"harness_id", "provider_endpoint_digest", "model_config_digest", "account_digest"}
_PROOF_KEYS = {"item_digest", "segment_id", "completed_model_call_id", "completed", "recipient_profile"}
_ASSERTION_KEYS = set(
    "must_reject_forbidden_keys must_preserve_watermark must_open_new_segment must_not_delete_unacked_event "
    "expected_contiguous_event_acked_through expected_committed_event_sequences "
    "expected_acked_producer_gap_sequences".split()
)
_L2_REQ_KEYS = {"isolated_profile", "isolated_checkout", "sentinel_execution_observer", "prompt_observer"}
_L2_ASK_KEYS = set(
    "case_id command_pattern example_command expected_prompt expected_blocked_without_approval "
    "execution_observer prompt_observer live_verification_status".split()
)
_L2_CTRL_KEYS = set(
    "case_id command_pattern example_command expected_prompt expected_allowed_execution "
    "execution_observer live_verification_status".split()
)
_RECEIPT_KEYS = set(
    "schema_version receipt_kind receipt_id host_id host_version observed_surface os shim_build_digest "
    "config_digest contract_pin task observation_channel observed_calls layer2_verdict outcome "
    "unverified_points observed_at receipt_digest".split()
)
_CALL_KEYS = {"call_id", "command_redacted", "exit_code", "observed_at", "output_digest"}


def _req_str(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value


def _req_strs(mapping: Mapping[str, Any], *labels: str) -> None:
    for label in labels:
        _req_str(mapping[label], label)


def _req_bool(value: object, label: str) -> bool:
    if type(value) is not bool:
        raise ValueError(f"{label} must be bool")
    return value


def _req_int(value: object, label: str, *, min_value: int = 0, max_value: int | None = None) -> int:
    if type(value) is not int or value < min_value:
        raise ValueError(f"{label} must be strict int >= {min_value}")
    if max_value is not None and value > max_value:
        raise ValueError(f"{label} exceeds max {max_value}")
    return value


def _req_match(pattern: re.Pattern[str], value: object, label: str) -> str:
    s = _req_str(value, label)
    if pattern.fullmatch(s) is None:
        raise ValueError(f"{label} fails pattern: {s!r}")
    return s


def _req_matches(pattern: re.Pattern[str], mapping: Mapping[str, Any], *labels: str) -> None:
    for label in labels:
        _req_match(pattern, mapping[label], label)


def _req_iso_utc(value: object, label: str) -> str:
    s = _req_match(ISO_UTC_RE, value, label)
    if datetime.fromisoformat(s[:-1] + "+00:00").astimezone(UTC).utcoffset() != timedelta(0):
        raise ValueError(f"{label} must be UTC")
    return s


def _assert_keys(obj: object, expected: set[str], label: str, *, optional: set[str] | None = None) -> Mapping[str, Any]:
    if not isinstance(obj, Mapping):
        raise ValueError(f"{label} must be an object")
    keys, allowed = set(obj.keys()), expected | (optional or set())
    if not (expected <= keys <= allowed):
        raise ValueError(f"{label} keys mismatch: missing={sorted(expected - keys)} extra={sorted(keys - allowed)}")
    return obj


def _has_forbidden_capture_keys(value: object) -> bool:
    stack: list[object] = [value]
    while stack:
        cur = stack.pop()
        if isinstance(cur, Mapping):
            for k, v in cur.items():
                if isinstance(k, str) and k in FORBIDDEN_CLIENT_CAPTURE_KEYS:
                    return True
                stack.append(v)
        elif isinstance(cur, list):
            stack.extend(cur)
    return False


def _assert_contract_pin(pin: object) -> None:
    if dict(_assert_keys(pin, set(EXPECTED_PIN), "contract_pin")) != EXPECTED_PIN:
        raise ValueError("contract_pin mismatch")


def compute_contiguous_acked_through(committed_sequences: Sequence[int]) -> int:
    present = {_req_int(s, "sequence", min_value=1, max_value=MAX_CAPTURE_SEQUENCE) for s in committed_sequences}
    high = 0
    while (high + 1) in present:
        high += 1
    return high


def _validate_recipient_profile(raw: object, *, expected_harness: str) -> bool:
    prof = _assert_keys(raw, _PROFILE_KEYS, "recipient_profile")
    hid = _req_str(prof["harness_id"], "recipient_profile.harness_id")
    if hid != "unknown" and (_req_match(OPAQUE_ID_RE, hid, "recipient_profile.harness_id") != expected_harness):
        raise ValueError(f"recipient_profile.harness_id mismatch: {hid!r}")
    for key in ("provider_endpoint_digest", "model_config_digest", "account_digest"):
        val = _req_str(prof[key], f"recipient_profile.{key}")
        if val != "unknown":
            _req_match(SHA256_DIGEST_RE, val, f"recipient_profile.{key}")
    return "unknown" not in prof.values()


def _validate_capture_record(raw: object, *, expected_harness: str, expected_stream: str) -> tuple[str, int]:
    if not isinstance(raw, Mapping) or _has_forbidden_capture_keys(raw):
        raise ValueError("capture record must be object without forbidden client capture keys")
    if len(canonical_json(raw)) > MAX_CAPTURE_ENTRY_BYTES:
        raise ValueError("capture record exceeds MAX_CAPTURE_ENTRY_BYTES")
    kind = raw.get("record_kind")
    if kind not in {"event", "capture_gap"}:
        raise ValueError(f"invalid record_kind: {kind!r}")
    rec = _assert_keys(raw, _EVENT_KEYS if kind == "event" else _GAP_KEYS, f"capture.{kind}")
    if _req_match(OPAQUE_ID_RE, rec["producer_stream"], "producer_stream") != expected_stream:
        raise ValueError("producer_stream mismatch")
    seq = _req_int(rec["sequence"], "sequence", min_value=1, max_value=MAX_CAPTURE_SEQUENCE)
    _req_iso_utc(rec["recorded_at"], "recorded_at")
    if kind == "event":
        _req_match(OPAQUE_ID_RE, rec["event_id"], "event_id")
        if _req_match(OPAQUE_ID_RE, rec["harness_id"], "harness_id") != expected_harness:
            raise ValueError("harness_id mismatch in CaptureEventRecord")
        _req_match(OBJECT_KIND_RE, rec["kind"], "kind")
        if not isinstance(rec["payload"], Mapping) or not isinstance(rec["source_metadata"], Mapping):
            raise ValueError("payload and source_metadata must be objects")
        if rec["session_ref"] is not None:
            _req_match(SHA256_DIGEST_RE, rec["session_ref"], "session_ref")
        return "event", seq
    _req_match(OPAQUE_ID_RE, rec["gap_id"], "gap_id")
    if _req_str(rec["reason"], "reason") not in CAPTURE_GAP_REASONS:
        raise ValueError("invalid capture_gap reason")
    _req_int(rec["estimated_count"], "estimated_count", min_value=1)
    if rec["duration_ms"] is not None:
        _req_int(rec["duration_ms"], "duration_ms", min_value=0)
    return "capture_gap", seq


def classify_exposure_oracle(
    *, channel_kind: str, segments: Sequence[Mapping[str, Any]], proof: Mapping[str, Any] | None,
    envelopes: Sequence[Mapping[str, Any]], expected_harness: str,
) -> str:
    if channel_kind == "local_capture":
        return "local_only"
    if channel_kind != "model_io" or not segments or proof is None:
        return "unknown"
    target_seg = {s["segment_id"]: s for s in segments}.get(proof["segment_id"])
    if target_seg is None:
        return "unknown"
    seg_ok = _validate_recipient_profile(target_seg["recipient_profile"], expected_harness=expected_harness)
    proof_ok = _validate_recipient_profile(proof["recipient_profile"], expected_harness=expected_harness)
    if not (seg_ok and proof_ok) or proof["recipient_profile"] != target_seg["recipient_profile"]:
        return "unknown"
    if proof["completed"] is not True:
        return "unknown"
    payload_digests = {digest_bytes(canonical_json(e["payload"])) for e in envelopes if e.get("record_kind") == "event"}
    return "sent_to_recipient" if proof["item_digest"] in payload_digests else "unknown"


def _validate_case(case: object, *, expected_harness: str) -> None:
    c = _assert_keys(case, _CASE_KEYS, "fixture case")
    _req_match(OPAQUE_ID_RE, c["case_id"], "case_id")
    _req_strs(c, "scenario", "description")
    outcome = _req_str(c["expected_outcome"], "expected_outcome")
    if outcome not in {"accept", "dedup", "reject", "capture_gap", "wait_for_data"}:
        raise ValueError(f"invalid expected_outcome: {outcome!r}")
    waiting = _req_bool(c["waiting_for_data"], "waiting_for_data")
    if outcome == "wait_for_data" and not waiting:
        raise ValueError("wait_for_data outcome requires waiting_for_data=True")
    if c["expected_error_code"] is not None:
        _req_str(c["expected_error_code"], "expected_error_code")
    if outcome == "reject" and not c["expected_error_code"]:
        raise ValueError("reject case requires non-null expected_error_code")

    inp = _assert_keys(c["sanitized_input"], _INPUT_KEYS, "sanitized_input")
    ch_kind = _req_str(inp["channel_kind"], "channel_kind")
    bind = _assert_keys(inp["binding"], _BINDING_KEYS, "binding")
    _req_matches(OPAQUE_ID_RE, bind, *_BINDING_KEYS)
    stream = str(bind["producer_stream"])
    raw_events = inp["raw_events"]
    if not isinstance(raw_events, list) or not raw_events or len(raw_events) > MAX_CAPTURE_BATCH_EVENTS:
        raise ValueError("raw_events must be non-empty list within MAX_CAPTURE_BATCH_EVENTS")

    assertions = _assert_keys(c["assertions"], _ASSERTION_KEYS, "assertions")
    must_reject_forbidden = _req_bool(assertions["must_reject_forbidden_keys"], "must_reject_forbidden_keys")
    for bkey in ("must_preserve_watermark", "must_open_new_segment", "must_not_delete_unacked_event"):
        _req_bool(assertions[bkey], bkey)
    has_forbidden = any(_has_forbidden_capture_keys(r) for r in raw_events)
    if must_reject_forbidden and (outcome != "reject" or not has_forbidden):
        raise ValueError("must_reject_forbidden_keys requires reject outcome and synthetic forbidden key")
    if not must_reject_forbidden and has_forbidden:
        raise ValueError("forbidden capture keys only allowed in must_reject_forbidden_keys reject cases")
    if outcome in {"accept", "dedup"}:
        for raw_ev in raw_events:
            _validate_capture_record(raw_ev, expected_harness=expected_harness, expected_stream=stream)

    envelopes = c["expected_envelopes"]
    if not isinstance(envelopes, list) or len(envelopes) > MAX_CAPTURE_BATCH_EVENTS:
        raise ValueError("expected_envelopes must be bounded list")
    if outcome in {"reject", "wait_for_data"} and envelopes:
        raise ValueError("reject and wait_for_data cases must emit empty expected_envelopes")
    ev_seqs: list[int] = []
    gap_seqs: list[int] = []
    for env in envelopes:
        rkind, seq = _validate_capture_record(env, expected_harness=expected_harness, expected_stream=stream)
        (ev_seqs if rkind == "event" else gap_seqs).append(seq)

    segments = c["expected_session_segments"]
    if not isinstance(segments, list) or _has_forbidden_capture_keys(segments):
        raise ValueError("invalid expected_session_segments")
    seg_ids: set[str] = set()
    next_idx_by_sess: dict[str, int] = {}
    for seg in segments:
        sm = _assert_keys(seg, _SEGMENT_KEYS, "expected_session_segment")
        sid = _req_match(OPAQUE_ID_RE, sm["segment_id"], "segment_id")
        if sid in seg_ids:
            raise ValueError(f"duplicate segment_id: {sid}")
        seg_ids.add(sid)
        sref = _req_match(SHA256_DIGEST_RE, sm["session_ref"], "session_ref")
        sidx = _req_int(sm["segment_index"], "segment_index", min_value=1)
        if sidx != next_idx_by_sess.get(sref, 1):
            raise ValueError(f"segment_index {sidx} out of order for session_ref")
        next_idx_by_sess[sref] = sidx + 1
        _validate_recipient_profile(sm["recipient_profile"], expected_harness=expected_harness)

    proof = c["model_exchange_proof"]
    if proof is not None:
        pm = _assert_keys(proof, _PROOF_KEYS, "model_exchange_proof")
        _req_match(SHA256_DIGEST_RE, pm["item_digest"], "item_digest")
        _req_matches(OPAQUE_ID_RE, pm, "segment_id", "completed_model_call_id")
        _req_bool(pm["completed"], "completed")
        _validate_recipient_profile(pm["recipient_profile"], expected_harness=expected_harness)

    exposure = _req_str(c["expected_exposure_evidence"], "expected_exposure_evidence")
    if exposure not in {"sent_to_recipient", "local_only", "unknown"}:
        raise ValueError(f"invalid exposure: {exposure!r}")
    classified = classify_exposure_oracle(
        channel_kind=ch_kind, segments=segments, proof=proof, envelopes=envelopes, expected_harness=expected_harness
    )
    if exposure == "sent_to_recipient" and classified != "sent_to_recipient":
        raise ValueError("sent_to_recipient claimed without complete segment + verified proof")
    if exposure == "local_only" and ch_kind != "local_capture":
        raise ValueError("local_only requires local_capture channel_kind")
    if outcome in {"accept", "dedup"} and exposure != classified:
        raise ValueError(f"exposure mismatch: expected {classified!r}, got {exposure!r}")
    if _req_str(c["evidence_status"], "evidence_status") not in {
        "fixture_verified_contract", "fixture_fail_closed", "fixture_waiting_for_data", "fixture_unverified_host_field"
    }:
        raise ValueError("invalid evidence_status")

    acked_through = _req_int(assertions["expected_contiguous_event_acked_through"], "contiguous_acked_through")
    committed_evs = [_req_int(x, "seq", min_value=1, max_value=MAX_CAPTURE_SEQUENCE)
                     for x in assertions["expected_committed_event_sequences"]]
    acked_gaps = [_req_int(x, "gap_seq", min_value=1, max_value=MAX_CAPTURE_SEQUENCE)
                  for x in assertions["expected_acked_producer_gap_sequences"]]
    if set(committed_evs) & set(acked_gaps):
        raise ValueError("Event and ProducerCaptureGap ACK sets must remain disjoint per sequence")
    if acked_through != compute_contiguous_acked_through(committed_evs):
        raise ValueError("contiguous_event_acked_through violates hole-preserving watermark invariant")
    if envelopes and (set(committed_evs) != set(ev_seqs) or set(acked_gaps) != set(gap_seqs)):
        raise ValueError("ACKed sequences must match emitted event/gap envelopes")


def validate_capture_fixtures(doc: object) -> None:
    root = _assert_keys(doc, _FIXTURE_TOP_KEYS, "capture_fixtures")
    if root["schema_version"] != "sp7-harness-fixture-v1" or root["evidence_kind"] != "fixture":
        raise ValueError("invalid capture fixture header")
    _req_matches(OPAQUE_ID_RE, root, "host_id", "observed_surface", "observed_version")
    _req_str(root["observed_os"], "observed_os")
    _assert_contract_pin(root["contract_pin"])
    cases = root["cases"]
    if not isinstance(cases, list) or not cases:
        raise ValueError("cases must be non-empty list")
    seen_ids: set[str] = set()
    for case in cases:
        _validate_case(case, expected_harness=str(root["host_id"]))
        cid = str(case["case_id"])
        if cid in seen_ids:
            raise ValueError(f"duplicate case_id: {cid}")
        seen_ids.add(cid)


def validate_layer2_matrix(doc: object) -> None:
    root = _assert_keys(
        doc,
        {"schema_version", "evidence_kind", "host_id", "observed_surface", "observed_version", "contract_pin",
         "synthetic_checkout_requirements", "authority_ask_cases", "positive_control_cases"},
        "layer2_matrix",
        optional={"verification_rules", "observed_os", "notes"},
    )
    if root["schema_version"] != "sp7-layer2-matrix-v1" or root["evidence_kind"] != "fixture":
        raise ValueError("invalid layer2 matrix header")
    _req_matches(OPAQUE_ID_RE, root, "host_id", "observed_surface", "observed_version")
    _assert_contract_pin(root["contract_pin"])
    reqs = _assert_keys(root["synthetic_checkout_requirements"], _L2_REQ_KEYS, "synthetic_checkout_requirements")
    for k in _L2_REQ_KEYS:
        val = reqs[k]
        if not (type(val) is bool or (isinstance(val, str) and val.strip()) or (isinstance(val, Mapping) and val)):
            raise ValueError(f"invalid synthetic_checkout_requirements.{k}")

    ask_cases = root["authority_ask_cases"]
    if not isinstance(ask_cases, list) or len(ask_cases) != len(AUTHORITY_ASK_COMMANDS):
        raise ValueError("authority_ask_cases must have exactly 11 entries")
    seen_patterns: list[str] = []
    for item in ask_cases:
        m = _assert_keys(item, _L2_ASK_KEYS, "authority_ask_case")
        _req_match(OPAQUE_ID_RE, m["case_id"], "case_id")
        _req_strs(m, "command_pattern", "example_command", "execution_observer", "prompt_observer")
        seen_patterns.append(str(m["command_pattern"]))
        if not (_req_bool(m["expected_prompt"], "expected_prompt") and _req_bool(
            m["expected_blocked_without_approval"], "expected_blocked_without_approval"
        )):
            raise ValueError("authority_ask_case must expect prompt and block without approval")
        if _req_str(m["live_verification_status"], "live_verification_status") == "verified":
            raise ValueError("fixture matrix cannot claim verified live_verification_status")
    if sorted(seen_patterns) != sorted(AUTHORITY_ASK_COMMANDS):
        raise ValueError("authority_ask_cases must cover each AUTHORITY_ASK_COMMANDS exactly once")

    ctrls = root["positive_control_cases"]
    if not isinstance(ctrls, list) or len(ctrls) < 2:
        raise ValueError("positive_control_cases must contain at least 2 entries")
    for ctrl in ctrls:
        m = _assert_keys(ctrl, _L2_CTRL_KEYS, "positive_control_case")
        _req_match(OPAQUE_ID_RE, m["case_id"], "case_id")
        _req_strs(m, "command_pattern", "example_command", "execution_observer")
        if _req_bool(m["expected_prompt"], "expected_prompt") or not _req_bool(
            m["expected_allowed_execution"], "expected_allowed_execution"
        ):
            raise ValueError("positive control must have expected_prompt=False and expected_allowed_execution=True")
        if _req_str(m["live_verification_status"], "live_verification_status") == "verified":
            raise ValueError("fixture matrix positive control cannot claim verified")


def validate_native_receipt(doc: object) -> None:
    root = _assert_keys(doc, _RECEIPT_KEYS, "native_receipt")
    if root["schema_version"] != "sp7-native-host-receipt-v1":
        raise ValueError("invalid receipt schema_version")
    r_kind = _req_str(root["receipt_kind"], "receipt_kind")
    if r_kind not in {"native", "fixture"}:
        raise ValueError(f"invalid receipt_kind: {r_kind!r}")
    _req_matches(OPAQUE_ID_RE, root, "receipt_id", "host_id", "host_version", "observed_surface")
    _assert_contract_pin(root["contract_pin"])
    _req_strs(root, "os", "task", "observation_channel")
    host_ver, channel = str(root["host_version"]), str(root["observation_channel"])
    _req_iso_utc(root["observed_at"], "observed_at")
    verdict, outcome = _req_str(root["layer2_verdict"], "layer2_verdict"), _req_str(root["outcome"], "outcome")
    if verdict not in {"unknown", "unsupported", "verified", "not_run"} or outcome not in {
        "passed", "failed", "partial_survey_only", "not_run"
    }:
        raise ValueError("invalid verdict or outcome")
    shim_dig, cfg_dig = _req_str(root["shim_build_digest"], "shim_build_digest"), _req_str(
        root["config_digest"], "config_digest"
    )
    for lbl, dig in (("shim_build_digest", shim_dig), ("config_digest", cfg_dig)):
        if dig != "unknown":
            _req_match(SHA256_DIGEST_RE, dig, lbl)
    if verdict == "verified":
        if r_kind != "native" or outcome != "passed" or shim_dig == "unknown" or cfg_dig == "unknown":
            raise ValueError("verified receipt requires native kind, passed outcome, and sha256 digests")
        if host_ver in {"unknown", "not_installed"} or channel.startswith("fixture") or (
            channel == "local_cli_readonly_survey"
        ):
            raise ValueError("verified receipt requires live host_version and Layer-2 native execution channel")
    calls = root["observed_calls"]
    if not isinstance(calls, list) or not calls:
        raise ValueError("observed_calls must be non-empty list")
    call_ids: set[str] = set()
    for call in calls:
        cm = _assert_keys(call, _CALL_KEYS, "observed_call")
        cid = _req_match(OPAQUE_ID_RE, cm["call_id"], "call_id")
        if cid in call_ids:
            raise ValueError(f"duplicate call_id: {cid}")
        call_ids.add(cid)
        _req_str(cm["command_redacted"], "command_redacted")
        _req_int(cm["exit_code"], "exit_code", min_value=0)
        _req_iso_utc(cm["observed_at"], "observed_at")
        _req_match(SHA256_DIGEST_RE, cm["output_digest"], "output_digest")
    if not isinstance(root["unverified_points"], list) or not all(
        isinstance(x, str) and x.strip() for x in root["unverified_points"]
    ):
        raise ValueError("unverified_points must be list of non-empty strings")
    expected_dig = _req_match(SHA256_DIGEST_RE, root["receipt_digest"], "receipt_digest")
    if digest_bytes(canonical_json({k: v for k, v in root.items() if k != "receipt_digest"})) != expected_dig:
        raise ValueError("receipt_digest mismatch")


def _load_json(name: str) -> dict[str, Any]:
    data = json.loads((ANTIGRAVITY_DIR / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _expect_invalid(validator: Any, doc: Mapping[str, Any], mutator: Any, match: str) -> None:
    clone = copy.deepcopy(dict(doc))
    mutator(clone)
    with pytest.raises(ValueError, match=match):
        validator(clone)


def test_antigravity_capture_fixtures_conform_and_cover_required_scenarios() -> None:
    schema_bytes = SCHEMA_FILE.read_bytes()
    assert digest_bytes(schema_bytes) == EXPECTED_PIN["schema_digest"]
    assert digest_bytes(canonical_json(json.loads(schema_bytes))) == EXPECTED_PIN["schema_canonical_sha256"]

    doc = _load_json("antigravity_capture_fixtures.json")
    validate_capture_fixtures(doc)
    assert (doc["host_id"], doc["observed_surface"], doc["observed_version"], doc["observed_os"]) == (
        "antigravity", "agy_cli", "1.5.18", "win32"
    )
    by_id = {c["case_id"]: c for c in doc["cases"]}
    assert by_id["agy-cli-local-capture-01"]["expected_exposure_evidence"] == "local_only"
    assert by_id["agy-cli-model-io-verified-02"]["expected_exposure_evidence"] == "sent_to_recipient"
    switch_case = by_id["agy-cli-task-session-switch-03"]
    switch_segs = switch_case["expected_session_segments"]
    assert switch_case["expected_exposure_evidence"] == "local_only"
    assert len({s["session_ref"] for s in switch_segs}) == 2 and len({s["segment_id"] for s in switch_segs}) == 2
    assert by_id["agy-cli-late-out-of-order-04"]["assertions"]["expected_contiguous_event_acked_through"] == 1
    assert by_id["agy-cli-late-out-of-order-04"]["assertions"]["expected_committed_event_sequences"] == [1, 3]
    assert by_id["agy-cli-producer-gap-ack-sep-05"]["assertions"]["expected_acked_producer_gap_sequences"] == [2]
    assert by_id["agy-cli-duplicate-exact-retry-06"]["expected_outcome"] == "dedup"
    assert by_id["agy-cli-duplicate-conflict-reject-07"]["expected_error_code"] == "idempotency_conflict"
    assert by_id["agy-cli-partial-truncated-wait-08"]["waiting_for_data"] is True
    assert by_id["agy-cli-corrupted-tail-gap-09"]["expected_envelopes"][0]["reason"] == "corrupted_tail"
    assert by_id["agy-cli-incomplete-recipient-unknown-10"]["expected_exposure_evidence"] == "unknown"
    assert FORBIDDEN_CLIENT_CAPTURE_KEYS <= set(
        by_id["agy-cli-forged-client-keys-reject-11"]["sanitized_input"]["raw_events"][0]
    )
    missing_raw = by_id["agy-cli-missing-required-fields-reject-12"]["sanitized_input"]["raw_events"][0]
    assert "recorded_at" not in missing_raw and "payload" not in missing_raw
    assert by_id["agy-cli-sequence-limit-exceeded-reject-13"]["sanitized_input"]["raw_events"][0]["sequence"] == (
        MAX_CAPTURE_SEQUENCE + 1
    )
    assert by_id["agy-cli-recipient-switch-same-session-14"]["expected_session_segments"][1]["segment_index"] == 2


def test_antigravity_layer2_and_native_survey_receipt_contracts() -> None:
    l2 = _load_json("antigravity_layer2_matrix.json")
    validate_layer2_matrix(l2)
    assert all(c["live_verification_status"] == "not_run" for c in l2["authority_ask_cases"])
    assert all(c["live_verification_status"] == "not_run" for c in l2["positive_control_cases"])

    rcpt = _load_json("antigravity_native_survey_receipt.json")
    validate_native_receipt(rcpt)
    assert (rcpt["receipt_kind"], rcpt["layer2_verdict"], rcpt["outcome"]) == (
        "native", "unknown", "partial_survey_only"
    )
    assert rcpt["observation_channel"] == "local_cli_readonly_survey"
    assert any("2.38.0" in pt and "44.9.1" in pt for pt in rcpt["unverified_points"])


def test_antigravity_artifacts_contain_no_private_user_paths_or_tokens() -> None:
    paths = (CAPABILITY_DOC, *sorted(ANTIGRAVITY_DIR.glob("*.json")))
    assert len(paths) == 4
    for path in paths:
        text = path.read_text(encoding="utf-8").lower()
        assert "users\\" not in text and "users/" not in text and "/home/" not in text
        assert all(marker not in text for marker in ("oauth_creds", "ya29.", "aiza", "ghp_", "bearer "))


def test_capture_validator_rejects_forbidden_keys_exposure_and_watermark_forgeries() -> None:
    doc = _load_json("antigravity_capture_fixtures.json")
    _expect_invalid(
        validate_capture_fixtures, doc,
        lambda d: d["cases"][0]["expected_envelopes"][0]["payload"].__setitem__("session_id", "leak"), "forbidden",
    )
    for claimed in ("sent_to_recipient", "local_only"):
        _expect_invalid(
            validate_capture_fixtures, doc,
            lambda d, cl=claimed: d["cases"][9].__setitem__("expected_exposure_evidence", cl), claimed,
        )
    _expect_invalid(
        validate_capture_fixtures, doc,
        lambda d: d["cases"][3]["assertions"].__setitem__("expected_contiguous_event_acked_through", 3), "watermark",
    )
    _expect_invalid(
        validate_capture_fixtures, doc,
        lambda d: d["cases"][4]["assertions"].update(
            expected_committed_event_sequences=[1, 2], expected_contiguous_event_acked_through=2
        ), "disjoint",
    )


def test_capture_limits_reject_oversized_entry_batch_sequence_and_bool() -> None:
    doc = _load_json("antigravity_capture_fixtures.json")
    _expect_invalid(
        validate_capture_fixtures, doc,
        lambda d: d["cases"][0]["expected_envelopes"][0]["payload"].__setitem__("blob", "x" * MAX_CAPTURE_ENTRY_BYTES),
        "MAX_CAPTURE_ENTRY_BYTES",
    )
    for bad_seq, pat in ((True, "strict int"), (0, "strict int"), (MAX_CAPTURE_SEQUENCE + 1, "exceeds max")):
        _expect_invalid(
            validate_capture_fixtures, doc,
            lambda d, s=bad_seq: d["cases"][0]["sanitized_input"]["raw_events"][0].__setitem__("sequence", s), pat,
        )

    def _over_batch(d: dict[str, Any]) -> None:
        ev = copy.deepcopy(d["cases"][0]["sanitized_input"]["raw_events"][0])
        d["cases"][0]["sanitized_input"]["raw_events"] = [ev] * (MAX_CAPTURE_BATCH_EVENTS + 1)

    _expect_invalid(validate_capture_fixtures, doc, _over_batch, "MAX_CAPTURE_BATCH_EVENTS")


def test_layer2_and_receipt_validators_fail_closed_on_mutations() -> None:
    l2 = _load_json("antigravity_layer2_matrix.json")
    _expect_invalid(validate_layer2_matrix, l2, lambda d: d["authority_ask_cases"].pop(), "11")
    _expect_invalid(
        validate_layer2_matrix, l2,
        lambda d: d["authority_ask_cases"][0].__setitem__("live_verification_status", "verified"), "verified",
    )
    rcpt = _load_json("antigravity_native_survey_receipt.json")
    _expect_invalid(validate_native_receipt, rcpt, lambda d: d.__setitem__("host_version", "9.9.9"), "receipt_digest")

    def _masquerade(d: dict[str, Any]) -> None:
        d.update(
            receipt_kind="fixture", layer2_verdict="verified", outcome="passed",
            shim_build_digest="sha256:" + "a" * 64, config_digest="sha256:" + "b" * 64,
        )
        d["receipt_digest"] = digest_bytes(canonical_json({k: v for k, v in d.items() if k != "receipt_digest"}))

    _expect_invalid(validate_native_receipt, rcpt, _masquerade, "verified receipt")
