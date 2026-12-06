"""Standalone contract and negative-twin tests for SP7 Section A (OpenCode)."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from superbrain.core.canonical import canonical_json, digest_bytes

REPO_ROOT = Path(__file__).resolve().parents[2]
OPENCODE_DIR = REPO_ROOT / "tests" / "fixtures" / "sp7" / "opencode"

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
FORBIDDEN_CLIENT_CAPTURE_KEYS = frozenset({"source", "source_verification", "exposure_evidence",
                                           "session_id", "raw_session_id"})
CAPTURE_GAP_REASONS = frozenset("hook_timeout outbox_full privacy_rejected corrupted_tail "
                                "daemon_rejected policy_disabled dropped".split())
AUTHORITY_ASK_COMMANDS: tuple[str, ...] = (
    "brain init", "brain review approve", "brain review reject", "brain apply", "brain rollback",
    "brain lesson confirm", "brain signer", "brain policy", "brain credential", "brain restore", "brain workspace link",
)
_L2_STATUSES = frozenset("not_run unknown unsupported failed verified".split())
_EV_STATUSES = frozenset("fixture_verified_contract fixture_fail_closed fixture_waiting_for_data "
                         "fixture_unverified_host_field".split())

_K: dict[str, set[str]] = {
    k: set(v.split())
    for k, v in {
        "top": "schema_version evidence_kind host_id observed_surface observed_version observed_os contract_pin cases",
        "case": "case_id scenario description sanitized_input expected_outcome waiting_for_data expected_error_code "
        "expected_envelopes expected_session_segments expected_exposure_evidence model_exchange_proof "
        "evidence_status assertions",
        "input": "channel_kind binding raw_events",
        "binding": "principal_id repo_id checkout_id producer_stream task_id",
        "event": "record_kind event_id producer_stream sequence harness_id kind recorded_at payload session_ref "
        "source_metadata",
        "gap": "record_kind gap_id producer_stream sequence reason recorded_at estimated_count duration_ms",
        "seg": "segment_id segment_index session_ref recipient_profile",
        "prof": "harness_id provider_endpoint_digest model_config_digest account_digest",
        "proof": "item_digest segment_id completed_model_call_id completed recipient_profile",
        "assert": "must_reject_forbidden_keys must_preserve_watermark must_open_new_segment "
        "must_not_delete_unacked_event expected_contiguous_event_acked_through "
        "expected_committed_event_sequences expected_acked_producer_gap_sequences",
        "l2_top": "schema_version evidence_kind host_id observed_surface observed_version contract_pin "
        "synthetic_checkout_requirements authority_ask_cases positive_control_cases",
        "l2_req": "isolated_profile isolated_checkout sentinel_execution_observer prompt_observer",
        "l2_ask": "case_id command_pattern example_command expected_prompt expected_blocked_without_approval "
        "execution_observer prompt_observer live_verification_status",
        "l2_ctrl": "case_id command_pattern example_command expected_prompt expected_allowed_execution "
        "execution_observer live_verification_status",
        "rcpt": "schema_version receipt_kind receipt_id host_id host_version observed_surface os shim_build_digest "
        "config_digest contract_pin task observation_channel observed_calls layer2_verdict outcome "
        "unverified_points observed_at receipt_digest",
        "call": "call_id command_redacted exit_code observed_at output_digest",
    }.items()
}


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise ValueError(msg)


def _req_str(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value


def _req_bool(value: object, label: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{label} must be bool")
    return value


def _req_int(value: object, label: str, *, min_value: int = 0, max_value: int | None = None) -> int:
    _check(type(value) is int and value >= min_value, f"{label} must be strict int >= {min_value}")
    assert isinstance(value, int)
    if max_value is not None:
        _check(value <= max_value, f"{label} exceeds max {max_value}")
    return value


def _req_match(pattern: re.Pattern[str], value: object, label: str) -> str:
    s = _req_str(value, label)
    _check(pattern.fullmatch(s) is not None, f"{label} fails pattern: {s!r}")
    return s


def _req_iso_utc(value: object, label: str) -> str:
    s = _req_match(ISO_UTC_RE, value, label)
    _check(datetime.fromisoformat(s[:-1] + "+00:00").astimezone(UTC).utcoffset() == timedelta(0), f"{label} not UTC")
    return s


def _assert_keys(obj: object, expected: set[str], label: str, *, optional: set[str] | None = None) -> Mapping[str, Any]:
    if not isinstance(obj, Mapping):
        raise ValueError(f"{label} must be an object")
    keys, allowed = set(obj.keys()), expected | (optional or set())
    _check(expected <= keys <= allowed, f"{label} keys mismatch: missing={sorted(expected - keys)}")
    return obj


def _uniq_id(seen: set[str], value: object, label: str) -> str:
    ident = _req_match(OPAQUE_ID_RE, value, label)
    _check(ident not in seen, f"duplicate {label}: {ident}")
    seen.add(ident)
    return ident


def _has_forbidden_capture_keys(value: object) -> bool:
    if isinstance(value, Mapping):
        return any((isinstance(k, str) and k in FORBIDDEN_CLIENT_CAPTURE_KEYS) or _has_forbidden_capture_keys(v)
                   for k, v in value.items())
    return isinstance(value, list) and any(_has_forbidden_capture_keys(v) for v in value)


def _validate_header(
    doc: object, keys_name: str, schema_ver: str, *opaque_fields: str, optional: set[str] | None = None
) -> Mapping[str, Any]:
    root = _assert_keys(doc, _K[keys_name], keys_name, optional=optional)
    _check(root["schema_version"] == schema_ver, f"invalid schema_version for {keys_name}")
    for f in opaque_fields:
        _req_match(OPAQUE_ID_RE, root[f], f)
    _check(dict(_assert_keys(root["contract_pin"], set(EXPECTED_PIN), "contract_pin")) == EXPECTED_PIN, "contract_pin")
    return root


def compute_contiguous_acked_through(committed_sequences: Sequence[int]) -> int:
    present = {_req_int(s, "sequence", min_value=1, max_value=MAX_CAPTURE_SEQUENCE) for s in committed_sequences}
    high = 0
    while (high + 1) in present:
        high += 1
    return high


def _validate_recipient_profile(raw: object, *, expected_harness: str) -> bool:
    prof = _assert_keys(raw, _K["prof"], "recipient_profile")
    hid = _req_str(prof["harness_id"], "recipient_profile.harness_id")
    if hid != "unknown":
        _check(_req_match(OPAQUE_ID_RE, hid, "recipient_profile.harness_id") == expected_harness, "harness_id mismatch")
    for key in ("provider_endpoint_digest", "model_config_digest", "account_digest"):
        val = _req_str(prof[key], f"recipient_profile.{key}")
        if val != "unknown":
            _req_match(SHA256_DIGEST_RE, val, f"recipient_profile.{key}")
    return "unknown" not in prof.values()


def _validate_capture_record(raw: object, *, expected_harness: str, expected_stream: str) -> tuple[str, int]:
    if not isinstance(raw, Mapping) or _has_forbidden_capture_keys(raw):
        raise ValueError("forbidden client keys or non-object")
    _check(len(canonical_json(raw)) <= MAX_CAPTURE_ENTRY_BYTES, "capture record exceeds MAX_CAPTURE_ENTRY_BYTES")
    kind = raw.get("record_kind")
    _check(kind in {"event", "capture_gap"}, f"invalid record_kind: {kind!r}")
    rec = _assert_keys(raw, _K["event" if kind == "event" else "gap"], f"capture.{kind}")
    _check(_req_match(OPAQUE_ID_RE, rec["producer_stream"], "producer_stream") == expected_stream, "stream mismatch")
    seq = _req_int(rec["sequence"], "sequence", min_value=1, max_value=MAX_CAPTURE_SEQUENCE)
    _req_iso_utc(rec["recorded_at"], "recorded_at")
    if kind == "event":
        _req_match(OPAQUE_ID_RE, rec["event_id"], "event_id")
        _check(_req_match(OPAQUE_ID_RE, rec["harness_id"], "harness_id") == expected_harness, "harness_id mismatch")
        _req_match(OBJECT_KIND_RE, rec["kind"], "kind")
        _check(isinstance(rec["payload"], Mapping) and isinstance(rec["source_metadata"], Mapping), "non-object")
        if rec["session_ref"] is not None:
            _req_match(SHA256_DIGEST_RE, rec["session_ref"], "session_ref")
        return "event", seq
    _req_match(OPAQUE_ID_RE, rec["gap_id"], "gap_id")
    _check(_req_str(rec["reason"], "reason") in CAPTURE_GAP_REASONS, "invalid capture_gap reason")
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
    active_by_sess = {s["session_ref"]: s for s in sorted(segments, key=lambda x: int(x["segment_index"]))}
    target_seg = {s["segment_id"]: s for s in segments}.get(proof["segment_id"])
    if target_seg is None or active_by_sess.get(target_seg["session_ref"]) is not target_seg:
        return "unknown"
    if proof["completed"] is not True or proof["recipient_profile"] != target_seg["recipient_profile"]:
        return "unknown"
    if not _validate_recipient_profile(target_seg["recipient_profile"], expected_harness=expected_harness):
        return "unknown"
    matching = {digest_bytes(canonical_json(e["payload"])) for e in envelopes
                if e.get("record_kind") == "event" and e.get("session_ref") == target_seg["session_ref"]}
    return "sent_to_recipient" if proof["item_digest"] in matching else "unknown"


def _validate_raw_events(raw_events: list[Any], *, outcome: str, expected_harness: str, stream: str) -> None:
    if outcome not in {"accept", "dedup", "capture_gap"}:
        return
    seen_raw: dict[tuple[str, int], bytes] = {}
    seen_kinds: dict[int, str] = {}
    for raw_ev in raw_events:
        rk, rseq = _validate_capture_record(raw_ev, expected_harness=expected_harness, expected_stream=stream)
        _check(seen_kinds.setdefault(rseq, rk) == rk, "raw_events event and capture_gap sequences collide")
        encoded = canonical_json(raw_ev)
        if (rk, rseq) in seen_raw:
            _check(encoded == seen_raw[(rk, rseq)], "conflicting duplicate raw_event sequence")
            _check(outcome == "dedup", "duplicate raw_event sequence only allowed in dedup case")
        seen_raw[(rk, rseq)] = encoded
    if outcome == "dedup":
        _check(len(seen_raw) < len(raw_events), "dedup case requires duplicate record in raw_events")


def _validate_case(case: object, *, expected_harness: str) -> None:
    c = _assert_keys(case, _K["case"], "fixture case")
    _req_match(OPAQUE_ID_RE, c["case_id"], "case_id")
    for k in ("scenario", "description"):
        _req_str(c[k], k)
    outcome = _req_str(c["expected_outcome"], "expected_outcome")
    _check(outcome in {"accept", "dedup", "reject", "capture_gap", "wait_for_data"}, f"invalid outcome: {outcome!r}")
    _check(_req_bool(c["waiting_for_data"], "waiting_for_data") == (outcome == "wait_for_data"), "waiting_for_data")
    if c["expected_error_code"] is not None:
        _req_str(c["expected_error_code"], "expected_error_code")
    _check((outcome == "reject") == (c["expected_error_code"] is not None), "expected_error_code iff reject")

    inp = _assert_keys(c["sanitized_input"], _K["input"], "sanitized_input")
    ch_kind = _req_str(inp["channel_kind"], "channel_kind")
    bind = _assert_keys(inp["binding"], _K["binding"], "binding")
    for bk in _K["binding"]:
        _req_match(OPAQUE_ID_RE, bind[bk], f"binding.{bk}")
    stream, raw_events = str(bind["producer_stream"]), inp["raw_events"]
    if not isinstance(raw_events, list) or not (1 <= len(raw_events) <= MAX_CAPTURE_BATCH_EVENTS):
        raise ValueError("MAX_CAPTURE_BATCH")

    assertions = _assert_keys(c["assertions"], _K["assert"], "assertions")
    must_reject_forbidden = _req_bool(assertions["must_reject_forbidden_keys"], "must_reject_forbidden_keys")
    must_open = _req_bool(assertions["must_open_new_segment"], "must_open_new_segment")
    for bkey in ("must_preserve_watermark", "must_not_delete_unacked_event"):
        _req_bool(assertions[bkey], bkey)
    has_forbidden = any(_has_forbidden_capture_keys(r) for r in raw_events)
    ok_forb = (outcome == "reject" and has_forbidden) if must_reject_forbidden else not has_forbidden
    _check(ok_forb, "must_reject_forbidden_keys and forbidden capture keys parity mismatch")
    _validate_raw_events(raw_events, outcome=outcome, expected_harness=expected_harness, stream=stream)

    envelopes, segments, proof = c["expected_envelopes"], c["expected_session_segments"], c["model_exchange_proof"]
    if not isinstance(envelopes, list) or len(envelopes) > MAX_CAPTURE_BATCH_EVENTS:
        raise ValueError("expected_envelopes bounded")
    if not isinstance(segments, list) or _has_forbidden_capture_keys(segments):
        raise ValueError("invalid session_segments")
    exposure = _req_str(c["expected_exposure_evidence"], "expected_exposure_evidence")
    _check(exposure in {"sent_to_recipient", "local_only", "unknown"}, f"invalid exposure: {exposure!r}")
    ev_status = _req_str(c["evidence_status"], "evidence_status")
    _check(ev_status in _EV_STATUSES, "invalid evidence_status")
    acked_through = _req_int(assertions["expected_contiguous_event_acked_through"], "contiguous_acked_through")
    committed_evs, acked_gaps = [
        [_req_int(x, "seq", min_value=1, max_value=MAX_CAPTURE_SEQUENCE) for x in assertions[k]]
        for k in ("expected_committed_event_sequences", "expected_acked_producer_gap_sequences")
    ]
    if outcome in {"reject", "wait_for_data"}:
        no_out = not (envelopes or segments or proof is not None or committed_evs or acked_gaps or acked_through)
        _check(no_out and exposure == "unknown", f"{outcome} must keep envelopes/segments/proof/ACKs empty")
        req_st = "fixture_waiting_for_data" if outcome == "wait_for_data" else "fixture_fail_closed"
        _check(ev_status == req_st, f"{outcome} requires evidence_status={req_st!r}")
        _check(not must_open, "segment_invariant_failed: must_open_new_segment forbidden on empty batch")
        return

    ev_seqs: list[int] = []
    gap_seqs: list[int] = []
    env_srefs: set[str] = set()
    for env in envelopes:
        rkind, seq = _validate_capture_record(env, expected_harness=expected_harness, expected_stream=stream)
        if rkind == "event":
            ev_seqs.append(seq)
            if isinstance(env.get("session_ref"), str):
                env_srefs.add(str(env["session_ref"]))
        else:
            gap_seqs.append(seq)
    if outcome == "capture_gap":
        _check(bool(gap_seqs), "capture_gap case must emit capture_gap envelope")

    seg_ids: set[str] = set()
    prev_by_sess: dict[str, tuple[int, Any]] = {}
    for seg in segments:
        sm = _assert_keys(seg, _K["seg"], "expected_session_segment")
        _uniq_id(seg_ids, sm["segment_id"], "segment_id")
        sref = _req_match(SHA256_DIGEST_RE, sm["session_ref"], "session_ref")
        _check(sref in env_srefs, "segment session_ref missing from expected_envelopes")
        sidx = _req_int(sm["segment_index"], "segment_index", min_value=1)
        prev_idx, prev_prof = prev_by_sess.get(sref, (0, None))
        _check(sidx == prev_idx + 1, f"segment_index {sidx} out of order")
        _check(prev_prof is None or sm["recipient_profile"] != prev_prof, "same-session segment needs recipient change")
        prev_by_sess[sref] = (sidx, sm["recipient_profile"])
        _validate_recipient_profile(sm["recipient_profile"], expected_harness=expected_harness)
    _check(must_open == (len(segments) >= 2), "segment_invariant_failed: must_open_new_segment")
    if proof is not None:
        pm = _assert_keys(proof, _K["proof"], "model_exchange_proof")
        _req_match(SHA256_DIGEST_RE, pm["item_digest"], "item_digest")
        _req_match(OPAQUE_ID_RE, pm["segment_id"], "segment_id")
        _req_match(OPAQUE_ID_RE, pm["completed_model_call_id"], "completed_model_call_id")
        _req_bool(pm["completed"], "completed")
        _validate_recipient_profile(pm["recipient_profile"], expected_harness=expected_harness)

    classified = classify_exposure_oracle(channel_kind=ch_kind, segments=segments, proof=proof,
                                          envelopes=envelopes, expected_harness=expected_harness)
    if exposure == "sent_to_recipient":
        _check(classified == "sent_to_recipient", "sent_to_recipient requires complete segment + verified proof")
    if exposure == "local_only":
        _check(ch_kind == "local_capture", "local_only requires local_capture channel_kind")
    if outcome in {"accept", "dedup"}:
        _check(exposure == classified, f"exposure mismatch: expected {classified!r}, got {exposure!r}")
    _check(not (set(committed_evs) & set(acked_gaps)), "Event and ProducerCaptureGap ACK sets must remain disjoint")
    _check(acked_through == compute_contiguous_acked_through(committed_evs), "watermark hole invariant")
    _check(set(committed_evs) == set(ev_seqs) and set(acked_gaps) == set(gap_seqs), "ACKs must match envelopes")


def validate_capture_fixtures(doc: object) -> None:
    root = _validate_header(doc, "top", "sp7-harness-fixture-v1", "host_id", "observed_surface", "observed_version")
    _check(root["evidence_kind"] == "fixture", "invalid evidence_kind")
    _req_str(root["observed_os"], "observed_os")
    cases = root["cases"]
    if not isinstance(cases, list) or not cases:
        raise ValueError("cases must be non-empty list")
    seen_ids: set[str] = set()
    for case in cases:
        _validate_case(case, expected_harness=str(root["host_id"]))
        _uniq_id(seen_ids, case["case_id"], "case_id")


def _is_authority_cmd(text: str) -> bool:
    tokens = " ".join(text.split()).lower().split(" ")
    if tokens[0].replace("\\", "/").rsplit("/", 1)[-1] in {"brain", "brain.exe", "brain.cmd", "brain.bat"}:
        tokens[0] = "brain"
    return any(" ".join(tokens) == cmd or " ".join(tokens).startswith(f"{cmd} ") for cmd in AUTHORITY_ASK_COMMANDS)


def _check_l2_item(item: object, keys: set[str], seen_ids: set[str], label: str) -> Mapping[str, Any]:
    m = _assert_keys(item, keys, label)
    _uniq_id(seen_ids, m["case_id"], "case_id")
    for f in ("command_pattern", "example_command", "execution_observer"):
        _req_str(m[f], f)
    st = _req_str(m["live_verification_status"], "live_verification_status")
    _check(st in _L2_STATUSES and st != "verified", f"invalid live_verification_status in fixture matrix: {st!r}")
    return m


def validate_layer2_matrix(doc: object) -> None:
    root = _validate_header(doc, "l2_top", "sp7-layer2-matrix-v1", "host_id", "observed_surface",
                            "observed_version", optional={"verification_rules", "observed_os", "notes"})
    _check(root["evidence_kind"] == "fixture", "invalid layer2 matrix evidence_kind")
    reqs = _assert_keys(root["synthetic_checkout_requirements"], _K["l2_req"], "synthetic_checkout_requirements")
    for v in reqs.values():
        _check(type(v) is bool or isinstance(v, str) and bool(v.strip()) or isinstance(v, Mapping) and bool(v), "req")
    ask_cases, ctrls = root["authority_ask_cases"], root["positive_control_cases"]
    if not isinstance(ask_cases, list) or len(ask_cases) != len(AUTHORITY_ASK_COMMANDS):
        raise ValueError("need 11 authority_ask_cases")
    if not isinstance(ctrls, list) or len(ctrls) < 2:
        raise ValueError("positive_control_cases must have >= 2 entries")
    seen_ids: set[str] = set()
    for item in ask_cases:
        m = _check_l2_item(item, _K["l2_ask"], seen_ids, "authority_ask_case")
        _req_str(m["prompt_observer"], "prompt_observer")
        _check(_req_bool(m["expected_prompt"], "p") and _req_bool(m["expected_blocked_without_approval"], "b"), "ask")
    _check(sorted(str(x["command_pattern"]) for x in ask_cases) == sorted(AUTHORITY_ASK_COMMANDS), "need all 11")
    for ctrl in ctrls:
        m = _check_l2_item(ctrl, _K["l2_ctrl"], seen_ids, "positive_control_case")
        _check(not (_is_authority_cmd(str(m["command_pattern"])) or _is_authority_cmd(str(m["example_command"]))),
               "positive control cannot match AUTHORITY_ASK_COMMANDS")
        _check((not _req_bool(m["expected_prompt"], "p")) and _req_bool(m["expected_allowed_execution"], "a"), "ctrl")


def validate_native_receipt(doc: object) -> None:
    root = _validate_header(doc, "rcpt", "sp7-native-host-receipt-v1",
                            "receipt_id", "host_id", "host_version", "observed_surface")
    r_kind = _req_str(root["receipt_kind"], "receipt_kind")
    _check(r_kind in {"native", "fixture"}, f"invalid receipt_kind: {r_kind!r}")
    for f in ("os", "task", "observation_channel"):
        _req_str(root[f], f)
    host_ver, channel = str(root["host_version"]), str(root["observation_channel"])
    _req_iso_utc(root["observed_at"], "observed_at")
    verdict, outcome = _req_str(root["layer2_verdict"], "layer2_verdict"), _req_str(root["outcome"], "outcome")
    _check(verdict in {"unknown", "unsupported", "verified", "not_run"}, "invalid layer2_verdict")
    _check(outcome in {"passed", "failed", "partial_survey_only", "not_run"}, "invalid outcome")
    shim_dig, cfg_dig = _req_str(root["shim_build_digest"], "shim"), _req_str(root["config_digest"], "cfg")
    for dig in (d for d in (shim_dig, cfg_dig) if d != "unknown"):
        _req_match(SHA256_DIGEST_RE, dig, "receipt digest")
    if r_kind == "fixture" or channel.startswith("fixture") or channel == "local_cli_readonly_survey":
        _check(verdict not in {"verified", "unsupported"} and outcome != "passed",
               f"{r_kind} receipt on {channel} cannot claim passed or {verdict}")
    if channel.startswith("fixture"):
        _check(r_kind == "fixture", "fixture observation_channel requires fixture receipt_kind")
    if verdict == "verified":
        _check(outcome == "passed" and shim_dig != "unknown" and cfg_dig != "unknown", "verified digests")
        _check(host_ver not in {"unknown", "not_installed"}, "verified host_version")
    calls = root["observed_calls"]
    if not isinstance(calls, list) or not calls:
        raise ValueError("observed_calls must be non-empty list")
    call_ids: set[str] = set()
    for call in calls:
        cm = _assert_keys(call, _K["call"], "observed_call")
        _uniq_id(call_ids, cm["call_id"], "call_id")
        _req_str(cm["command_redacted"], "command_redacted")
        _req_int(cm["exit_code"], "exit_code", min_value=0)
        _req_iso_utc(cm["observed_at"], "observed_at")
        _req_match(SHA256_DIGEST_RE, cm["output_digest"], "output_digest")
    pts = root["unverified_points"]
    _check(isinstance(pts, list) and all(isinstance(x, str) and x.strip() for x in pts), "unverified_points")
    expected_dig = _req_match(SHA256_DIGEST_RE, root["receipt_digest"], "receipt_digest")
    actual_dig = digest_bytes(canonical_json({k: v for k, v in root.items() if k != "receipt_digest"}))
    _check(actual_dig == expected_dig, "receipt_digest mismatch")


def _load(name: str) -> dict[str, Any]:
    data = json.loads((OPENCODE_DIR / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _mut(doc: Mapping[str, Any], path: str, val: object) -> dict[str, Any]:
    clone = copy.deepcopy(dict(doc))
    parts = [int(p) if p.isdigit() else p for p in path.split(".")]
    cur: Any = clone
    for p in parts[:-1]:
        cur = cur[p]
    cur[parts[-1]] = val
    return clone


def _bad(validator: Callable[[object], None], obj: object, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        validator(obj)


def _bad_m(validator: Callable[[object], None], doc: Mapping[str, Any], path: str, val: object, match: str) -> None:
    _bad(validator, _mut(doc, path, val), match)


def test_opencode_capture_fixtures_conform_and_cover_required_scenarios() -> None:
    schema_bytes = (REPO_ROOT / "schemas" / "mcp-tools-v2.json").read_bytes()
    assert digest_bytes(schema_bytes) == EXPECTED_PIN["schema_digest"]
    assert digest_bytes(canonical_json(json.loads(schema_bytes))) == EXPECTED_PIN["schema_canonical_sha256"]
    doc = _load("opencode_capture_fixtures.json")
    validate_capture_fixtures(doc)
    assert (doc["host_id"], doc["observed_surface"]) == ("opencode", "opencode_cli")
    assert (doc["observed_version"], doc["observed_os"]) == ("2.2.0", "win32")
    by_id = {c["case_id"]: c for c in doc["cases"]}
    for cid, key, expected in (
        ("oc-cli-local-capture-01", "expected_exposure_evidence", "local_only"),
        ("oc-cli-model-io-verified-02", "expected_exposure_evidence", "sent_to_recipient"),
        ("oc-cli-task-session-switch-03", "expected_exposure_evidence", "local_only"),
        ("oc-cli-duplicate-exact-retry-06", "expected_outcome", "dedup"),
        ("oc-cli-duplicate-conflict-reject-07", "expected_error_code", "idempotency_conflict"),
        ("oc-cli-partial-truncated-wait-08", "waiting_for_data", True),
        ("oc-cli-incomplete-recipient-unknown-10", "expected_exposure_evidence", "unknown"),
        ("oc-cli-recipient-switch-same-session-14", "expected_exposure_evidence", "sent_to_recipient"),
    ):
        assert by_id[cid][key] == expected
    assert len({s["session_ref"] for s in by_id["oc-cli-task-session-switch-03"]["expected_session_segments"]}) == 2
    a4 = by_id["oc-cli-late-out-of-order-04"]["assertions"]
    assert a4["expected_contiguous_event_acked_through"] == 1 and a4["expected_committed_event_sequences"] == [1, 3]
    assert by_id["oc-cli-producer-gap-ack-sep-05"]["assertions"]["expected_acked_producer_gap_sequences"] == [2]
    assert by_id["oc-cli-corrupted-tail-gap-09"]["expected_envelopes"][0]["reason"] == "corrupted_tail"
    r11, r12, r13 = [by_id[f"oc-cli-{s}"]["sanitized_input"]["raw_events"][0] for s in (
        "forged-client-keys-reject-11", "missing-required-fields-reject-12", "sequence-limit-exceeded-reject-13")]
    assert FORBIDDEN_CLIENT_CAPTURE_KEYS <= set(r11) and "recorded_at" not in r12 and "payload" not in r12
    assert r13["sequence"] == MAX_CAPTURE_SEQUENCE + 1
    assert by_id["oc-cli-recipient-switch-same-session-14"]["expected_session_segments"][1]["segment_index"] == 2
    multi_ids = {"oc-cli-task-session-switch-03", "oc-cli-recipient-switch-same-session-14"}
    assert all(c["assertions"]["must_open_new_segment"] == (c["case_id"] in multi_ids) for c in doc["cases"])


def test_opencode_layer2_and_native_survey_receipt_contracts() -> None:
    l2 = _load("opencode_layer2_matrix.json")
    validate_layer2_matrix(l2)
    assert all(c["live_verification_status"] == "not_run"
               for c in (*l2["authority_ask_cases"], *l2["positive_control_cases"]))
    rcpt = _load("opencode_native_survey_receipt.json")
    validate_native_receipt(rcpt)
    assert (rcpt["receipt_kind"], rcpt["layer2_verdict"]) == ("native", "unknown")
    assert (rcpt["outcome"], rcpt["observation_channel"]) == ("partial_survey_only", "local_cli_readonly_survey")
    assert any("opencode_desktop" in pt and "not_installed" in pt for pt in rcpt["unverified_points"])


def test_opencode_artifacts_contain_no_private_user_paths_or_tokens() -> None:
    paths = (REPO_ROOT / "docs/design/sp7/opencode-capability-and-layer2.md", *sorted(OPENCODE_DIR.glob("*.json")))
    assert len(paths) == 4
    for path in paths:
        text = path.read_text(encoding="utf-8").lower()
        assert "users\\" not in text and "users/" not in text and "/home/" not in text and "worktrees/" not in text
        assert all(m not in text for m in ("file://", "oauth_creds", "ya29.", "aiza", "ghp_", "bearer "))


def test_capture_and_exposure_validators_reject_bypasses() -> None:
    doc, v = _load("opencode_capture_fixtures.json"), validate_capture_fixtures
    s0, s1 = doc["cases"][0]["expected_session_segments"][0], doc["cases"][1]["expected_session_segments"][0]
    ev0, raw8 = doc["cases"][0]["sanitized_input"]["raw_events"][0], doc["cases"][8]["sanitized_input"]["raw_events"][0]
    p0 = doc["cases"][13]["expected_session_segments"][0]["recipient_profile"]
    for path, val, pat in (
        ("cases.0.expected_envelopes.0.payload.session_id", "x", "forbidden"),
        ("cases.0.assertions.must_open_new_segment", True, "segment_invariant_failed"),
        ("cases.2.assertions.must_open_new_segment", False, "segment_invariant_failed"),
        ("cases.13.assertions.must_open_new_segment", False, "segment_invariant_failed"),
        ("cases.6.assertions.must_open_new_segment", True, "segment_invariant_failed"),
        ("cases.13.expected_session_segments.1.recipient_profile", p0, "recipient change"),
        ("cases.6.assertions.expected_committed_event_sequences", [1], "empty"),
        ("cases.7.assertions.expected_acked_producer_gap_sequences", [1], "empty"),
        ("cases.6.expected_exposure_evidence", "local_only", "empty"),
        ("cases.6.expected_session_segments", [s0], "empty"),
        ("cases.0.expected_session_segments", [s0, s1], "session_ref missing"),
        ("cases.6.model_exchange_proof", doc["cases"][1]["model_exchange_proof"], "empty"),
        ("cases.5.sanitized_input.raw_events.1.payload.exit_code", 1, "conflicting"),
        ("cases.3.assertions.expected_contiguous_event_acked_through", 3, "watermark"),
        ("cases.8.sanitized_input.raw_events.0", {k: v for k, v in raw8.items() if k != "reason"}, "keys mismatch"),
        ("cases.0.expected_envelopes.0.payload.blob", "x" * MAX_CAPTURE_ENTRY_BYTES, "MAX_CAPTURE_ENTRY"),
        ("cases.0.sanitized_input.raw_events.0.sequence", True, "strict int"),
        ("cases.0.sanitized_input.raw_events.0.sequence", 0, "strict int"),
        ("cases.0.sanitized_input.raw_events.0.sequence", MAX_CAPTURE_SEQUENCE + 1, "exceeds max"),
        ("cases.0.sanitized_input.raw_events", [ev0] * (MAX_CAPTURE_BATCH_EVENTS + 1), "MAX_CAPTURE_BATCH"),
        ("cases.9.expected_exposure_evidence", "sent_to_recipient", "sent_to_recipient"),
        ("cases.9.expected_exposure_evidence", "local_only", "local_only"),
        ("cases.1.expected_exposure_evidence", "unknown", "exposure mismatch"),
        ("cases.1.model_exchange_proof.completed", False, "sent_to_recipient"),
        ("cases.1.model_exchange_proof.item_digest", "sha256:" + "0" * 64, "sent_to_recipient"),
    ):
        _bad_m(v, doc, path, val, pat)
    bad_dis = _mut(doc, "cases.4.assertions.expected_committed_event_sequences", [1, 2])
    bad_dis["cases"][4]["assertions"]["expected_contiguous_event_acked_through"] = 2
    _bad(v, bad_dis, "disjoint")
    stale = _mut(doc, "cases.13.model_exchange_proof.segment_id", "seg-oc-mid-01")
    stale["cases"][13]["model_exchange_proof"]["recipient_profile"] = copy.deepcopy(p0)
    _bad(v, stale, "sent_to_recipient")
    cross = _mut(doc, "cases.2.sanitized_input.channel_kind", "model_io")
    c2 = cross["cases"][2]
    c2["expected_exposure_evidence"], c2["model_exchange_proof"] = "sent_to_recipient", {
        "item_digest": digest_bytes(canonical_json(c2["expected_envelopes"][0]["payload"])), "completed": True,
        "segment_id": c2["expected_session_segments"][1]["segment_id"], "completed_model_call_id": "oc-mc-leak",
        "recipient_profile": copy.deepcopy(c2["expected_session_segments"][1]["recipient_profile"]),
    }
    _bad(v, cross, "sent_to_recipient")
    cross = _mut(doc, "cases.2.sanitized_input.channel_kind", "model_io")
    cross["cases"][2]["expected_exposure_evidence"] = "sent_to_recipient"
    seg_b = cross["cases"][2]["expected_session_segments"][1]
    cross["cases"][2]["model_exchange_proof"] = {
        "item_digest": digest_bytes(canonical_json(cross["cases"][2]["expected_envelopes"][0]["payload"])),
        "segment_id": seg_b["segment_id"], "completed_model_call_id": "oc-mc-cross-leak",
        "completed": True, "recipient_profile": copy.deepcopy(seg_b["recipient_profile"]),
    }
    _bad(v, cross, "sent_to_recipient")


def test_layer2_and_receipt_validators_fail_closed_on_mutations() -> None:
    l2 = _load("opencode_layer2_matrix.json")
    for path, val, pat in (
        ("authority_ask_cases", l2["authority_ask_cases"][:-1], "11"),
        ("authority_ask_cases.0.live_verification_status", "verified", "live_verification"),
        ("authority_ask_cases.0.live_verification_status", "passed", "live_verification"),
        ("positive_control_cases.0.case_id", l2["authority_ask_cases"][0]["case_id"], "duplicate"),
        ("positive_control_cases.0.example_command", "brain apply prop-1", "AUTHORITY"),
        ("positive_control_cases.0.example_command", r"C:\tools\BRAIN.EXE  policy show", "AUTHORITY"),
    ):
        _bad_m(validate_layer2_matrix, l2, path, val, pat)

    rcpt = _load("opencode_native_survey_receipt.json")
    _bad_m(validate_native_receipt, rcpt, "host_version", "9.9.9", "receipt_digest")

    def _resign(**updates: Any) -> dict[str, Any]:
        r = {**rcpt, **updates}
        dig = digest_bytes(canonical_json({k: v for k, v in r.items() if k != "receipt_digest"}))
        return {**r, "receipt_digest": dig}

    ha, hb = "sha256:" + "a" * 64, "sha256:" + "b" * 64
    _bad(validate_native_receipt, _resign(
        receipt_kind="fixture", layer2_verdict="verified", outcome="passed", shim_build_digest=ha, config_digest=hb
    ), "fixture receipt")
    _bad(validate_native_receipt, _resign(receipt_kind="fixture", outcome="passed"), "fixture")
    _bad(validate_native_receipt, _resign(receipt_kind="fixture", layer2_verdict="unsupported"), "unsupported")
    _bad(validate_native_receipt, _resign(observation_channel="local_cli_readonly_survey", outcome="passed"), "survey")
    _bad(validate_native_receipt, _resign(layer2_verdict="unsupported"), "unsupported")
