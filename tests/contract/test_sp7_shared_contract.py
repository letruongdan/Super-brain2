"""Contract tests for SP7 shared pin, capture invariants, exposure twins, ACK separation, and receipt gating."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from superbrain.core.canonical import canonical_json, digest_bytes
from tests.support.sp7_contract import (
    AUTHORITY_ASK_COMMANDS,
    CAPTURE_GAP_REASONS,
    FORBIDDEN_CLIENT_CAPTURE_KEYS,
    MAX_CAPTURE_BATCH_EVENTS,
    MAX_CAPTURE_ENTRY_BYTES,
    MAX_CAPTURE_SEQUENCE,
    PINNED_CONTRACT_PIN,
    CaptureBatchAckModel,
    ModelExchangeProof,
    RecipientProfile,
    SessionSegment,
    Sp7ContractError,
    classify_exposure_evidence,
    compute_contiguous_event_acked_through,
    compute_receipt_digest,
    should_open_new_segment,
    validate_ack_separation,
    validate_capture_batch_size,
    validate_capture_event_record,
    validate_capture_fixture_pack,
    validate_contract_pin,
    validate_layer2_matrix_pack,
    validate_native_survey_receipt,
    validate_producer_capture_gap,
    verify_live_schema_pin,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES_DIR = REPO_ROOT / "tests" / "fixtures" / "sp7" / "templates"
CURSOR_DIR = REPO_ROOT / "tests" / "fixtures" / "sp7" / "cursor"


def _sha(tag: str) -> str:
    return str(digest_bytes(tag.encode("utf-8")))


def _sample_event(**overrides: Any) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "record_kind": "event",
        "event_id": "evt-shared-01",
        "producer_stream": "stream-shared-01",
        "sequence": 1,
        "harness_id": "cursor",
        "kind": "user_prompt",
        "recorded_at": "2026-12-06T04:00:00Z",
        "payload": {"text": "hello"},
        "session_ref": _sha("sess-shared-01"),
        "source_metadata": {"probe": "unit"},
    }
    ev.update(overrides)
    return ev


def _sample_gap(**overrides: Any) -> dict[str, Any]:
    gap: dict[str, Any] = {
        "record_kind": "capture_gap",
        "gap_id": "gap-shared-01",
        "producer_stream": "stream-shared-01",
        "sequence": 2,
        "reason": "hook_timeout",
        "recorded_at": "2026-12-06T04:01:00Z",
        "estimated_count": 1,
        "duration_ms": 2001,
    }
    gap.update(overrides)
    return gap


def _complete_profile(tag: str = "a") -> RecipientProfile:
    return RecipientProfile(
        harness_id="cursor",
        provider_endpoint_digest=_sha(f"ep-{tag}"),
        model_config_digest=_sha(f"model-{tag}"),
        account_digest=_sha(f"acct-{tag}"),
    )


def _signed_native_receipt(**overrides: Any) -> dict[str, Any]:
    rcpt: dict[str, Any] = {
        "schema_version": "sp7-native-host-receipt-v1",
        "receipt_kind": "native",
        "receipt_id": "rcpt-unit-native-01",
        "host_id": "synthetic-harness",
        "host_version": "2.1.0",
        "observed_surface": "synthetic_native_surface",
        "os": "win32",
        "shim_build_digest": _sha("shim-wheel"),
        "config_digest": _sha("checkout-cfg"),
        "contract_pin": dict(PINNED_CONTRACT_PIN),
        "task": "sp7_unit_native_layer2_gate",
        "observation_channel": "registered_d8_native_channel",
        "observed_calls": [
            {
                "call_id": "call-01",
                "command_redacted": "brain init --dry-run",
                "exit_code": 0,
                "observed_at": "2026-12-06T04:00:00Z",
                "output_digest": _sha("out-01"),
            }
        ],
        "layer2_verdict": "verified",
        "outcome": "passed",
        "unverified_points": [],
        "observed_at": "2026-12-06T04:00:00Z",
    }
    rcpt.update(overrides)
    rcpt["receipt_digest"] = compute_receipt_digest(rcpt)
    return rcpt


def test_sp7_contract_pin_positive_and_negative() -> None:
    live_pin = verify_live_schema_pin(REPO_ROOT)
    assert live_pin == PINNED_CONTRACT_PIN
    validate_contract_pin(live_pin)

    for bad_key, bad_val in (
        ("sp2_commit", "0" * 40),
        ("mcp_contract", "mcp-tools-v1"),
        ("schema_digest", _sha("wrong-raw")),
        ("schema_canonical_sha256", _sha("wrong-canon")),
        ("sp7_fixture_schema_version", "sp7-harness-fixture-v0"),
    ):
        mutated = {**PINNED_CONTRACT_PIN, bad_key: bad_val}
        with pytest.raises(Sp7ContractError) as exc_info:
            validate_contract_pin(mutated)
        assert exc_info.value.reason_code == "contract_pin_mismatch"


def test_capture_records_forbidden_keys_and_limits_twins() -> None:
    # Positive: valid event, exact MAX_CAPTURE_SEQUENCE, exact MAX_CAPTURE_ENTRY_BYTES, exact batch=1024
    ok_ev = validate_capture_event_record(_sample_event(sequence=MAX_CAPTURE_SEQUENCE))
    assert ok_ev["sequence"] == MAX_CAPTURE_SEQUENCE

    base_ev = _sample_event(payload={"blob": ""})
    overhead = len(canonical_json(validate_capture_event_record(base_ev)))
    exact_max_ev = _sample_event(payload={"blob": "a" * (MAX_CAPTURE_ENTRY_BYTES - overhead)})
    assert len(canonical_json(validate_capture_event_record(exact_max_ev))) == MAX_CAPTURE_ENTRY_BYTES

    over_max_ev = _sample_event(payload={"blob": "a" * (MAX_CAPTURE_ENTRY_BYTES - overhead + 1)})
    with pytest.raises(Sp7ContractError) as size_exc:
        validate_capture_event_record(over_max_ev)
    assert size_exc.value.reason_code == "entry_size_exceeded"

    # Positive & negative gap checks
    for reason in CAPTURE_GAP_REASONS:
        assert validate_producer_capture_gap(_sample_gap(reason=reason, duration_ms=None))["reason"] == reason
    for bad_gap in (
        _sample_gap(reason="unknown_reason"),
        _sample_gap(estimated_count=0),
        _sample_gap(estimated_count=True),
        _sample_gap(duration_ms=-1),
        _sample_gap(duration_ms=False),
    ):
        with pytest.raises(Sp7ContractError):
            validate_producer_capture_gap(bad_gap)

    # Sequence bounds (including bool trap)
    for bad_seq in (0, -1, MAX_CAPTURE_SEQUENCE + 1, True, False, "1"):
        with pytest.raises(Sp7ContractError):
            validate_capture_event_record(_sample_event(sequence=bad_seq))

    # Batch cap 1024 passes, 1025 fails
    batch_1024 = [_sample_event(event_id=f"evt-{i}", sequence=i + 1) for i in range(MAX_CAPTURE_BATCH_EVENTS)]
    validate_capture_batch_size(batch_1024)
    with pytest.raises(Sp7ContractError) as batch_exc:
        validate_capture_batch_size([*batch_1024, _sample_event(event_id="evt-overflow", sequence=1025)])
    assert batch_exc.value.reason_code == "batch_limit_exceeded"

    # Every FORBIDDEN_CLIENT_CAPTURE_KEYS rejected at top-level, nested payload, and source_metadata
    for key in FORBIDDEN_CLIENT_CAPTURE_KEYS:
        for bad_ev in (
            _sample_event(**{key: "forged"}),
            _sample_event(payload={"nested": [{key: "forged"}]}),
            _sample_event(source_metadata={key: "forged"}),
        ):
            with pytest.raises(Sp7ContractError) as fk_exc:
                validate_capture_event_record(bad_ev)
            assert fk_exc.value.reason_code == "forbidden_client_capture_key"


def test_ack_separation_and_out_of_order_watermark_twins() -> None:
    # Positive: out-of-order {1, 3} keeps contiguous at 1; late {2} advances contiguous to 3
    assert compute_contiguous_event_acked_through([1, 3]) == 1
    assert compute_contiguous_event_acked_through([1, 2, 3]) == 3

    ack_ooo = CaptureBatchAckModel(
        producer_stream="stream-1",
        repo_id="repo-1",
        checkout_id="chk-1",
        committed_event_sequences=(1, 3),
        contiguous_event_acked_through=1,
        acked_producer_gap_sequences=(2,),
        accepted_count=3,
        deduped_count=0,
    )
    # Wait: sequence 2 cannot be both missing event AND acked producer gap only if gap was emitted;
    # here gap 2 acked only evicts capture_gap(2), NEVER event(2) or event(4) via closed_gaps=(4,)
    validate_ack_separation(ack_ooo, closed_gap_sequences=(4,))
    assert ack_ooo.allows_eviction("event", 1) is True
    assert ack_ooo.allows_eviction("event", 3) is True
    assert ack_ooo.allows_eviction("capture_gap", 2) is True
    assert ack_ooo.allows_eviction("event", 2) is False
    assert ack_ooo.allows_eviction("event", 4) is False
    assert ack_ooo.allows_eviction("capture_gap", 1) is False
    assert ack_ooo.allows_eviction("capture_gap", 3) is False

    # Negative 1: gap sequence placed into committed_event_sequences
    with pytest.raises(Sp7ContractError) as sep_exc:
        validate_ack_separation(
            CaptureBatchAckModel(
                producer_stream="stream-1", repo_id="repo-1", checkout_id="chk-1",
                committed_event_sequences=(1, 2), contiguous_event_acked_through=2,
                acked_producer_gap_sequences=(2,), accepted_count=2, deduped_count=0,
            )
        )
    assert sep_exc.value.reason_code == "ack_separation_violation"

    # Negative 2: contiguous watermark jumped over missing seq 2, or missing seq 1 / empty without prior history
    for bad_ack in (
        CaptureBatchAckModel(
            producer_stream="stream-1", repo_id="repo-1", checkout_id="chk-1",
            committed_event_sequences=(1, 3), contiguous_event_acked_through=3,
            acked_producer_gap_sequences=(), accepted_count=2, deduped_count=0,
        ),
        CaptureBatchAckModel(
            producer_stream="stream-1", repo_id="repo-1", checkout_id="chk-1",
            committed_event_sequences=(2, 3), contiguous_event_acked_through=3,
            acked_producer_gap_sequences=(), accepted_count=2, deduped_count=0,
        ),
        CaptureBatchAckModel(
            producer_stream="stream-1", repo_id="repo-1", checkout_id="chk-1",
            committed_event_sequences=(), contiguous_event_acked_through=99,
            acked_producer_gap_sequences=(), accepted_count=0, deduped_count=0,
        ),
    ):
        with pytest.raises(Sp7ContractError) as wm_exc:
            validate_ack_separation(bad_ack)
        assert wm_exc.value.reason_code == "watermark_violation"

    # Positive counter-twin: missing seq 1 without prior history stays watermark=0; with prior=(1,) advances to 3
    validate_ack_separation(
        CaptureBatchAckModel("stream-1", "repo-1", "chk-1", (2, 3), 0, (), 2, 0),
    )
    validate_ack_separation(
        CaptureBatchAckModel("stream-1", "repo-1", "chk-1", (2, 3), 3, (), 2, 0), prior_committed=(1,),
    )


def test_exposure_evidence_and_segment_boundary_twins() -> None:
    prof_a = _complete_profile("a")
    prof_b = _complete_profile("b")
    seg_a = SessionSegment(segment_id="seg-a", segment_index=1, session_ref=_sha("s1"), recipient_profile=prof_a)
    assert should_open_new_segment(None, prof_a) is True
    assert should_open_new_segment(seg_a, prof_a) is False
    assert should_open_new_segment(seg_a, prof_b) is True

    item_dig = _sha("item-1")
    valid_proof = ModelExchangeProof(
        item_digest=item_dig, segment_id="seg-a", completed_model_call_id="mcall-1",
        completed=True, recipient_profile=prof_a,
    )

    # Positive twins
    assert classify_exposure_evidence(
        item_digest=item_dig, active_segment=seg_a, channel_kind="local_capture",
        model_exchange=valid_proof, client_claimed_exposure="sent_to_recipient",
    ) == "local_only"
    assert classify_exposure_evidence(
        item_digest=item_dig, active_segment=seg_a, channel_kind="model_io", model_exchange=valid_proof,
    ) == "sent_to_recipient"

    # Negative twins -> must NEVER return sent_to_recipient (must return "unknown")
    incomplete_profiles = (
        RecipientProfile("unknown", prof_a.provider_endpoint_digest, prof_a.model_config_digest, prof_a.account_digest),
        RecipientProfile("cursor", "unknown", prof_a.model_config_digest, prof_a.account_digest),
        RecipientProfile("cursor", prof_a.provider_endpoint_digest, "unknown", prof_a.account_digest),
        RecipientProfile("cursor", prof_a.provider_endpoint_digest, prof_a.model_config_digest, "unknown"),
    )
    for inc in incomplete_profiles:
        inc_seg = SessionSegment("seg-inc", 1, _sha("s1"), inc)
        inc_proof = ModelExchangeProof(item_dig, "seg-inc", "mcall-inc", True, inc)
        assert classify_exposure_evidence(
            item_digest=item_dig, active_segment=inc_seg, channel_kind="model_io", model_exchange=inc_proof,
        ) == "unknown"

    for bad_proof in (
        None,
        ModelExchangeProof(item_dig, "seg-a", "mcall-1", False, prof_a),
        ModelExchangeProof(_sha("other-item"), "seg-a", "mcall-1", True, prof_a),
        ModelExchangeProof(item_dig, "seg-other", "mcall-1", True, prof_a),
        ModelExchangeProof(item_dig, "seg-a", "mcall-1", True, prof_b),
    ):
        assert classify_exposure_evidence(
            item_digest=item_dig, active_segment=seg_a, channel_kind="model_io", model_exchange=bad_proof,
        ) == "unknown"

    # Fixture-level negative twins enforcing segment, session_ref, outcome, and dedup invariants
    cursor_pack = json.loads((CURSOR_DIR / "cursor_capture_fixtures.json").read_text(encoding="utf-8"))

    def _run_bad_fixture(case_id: str, expected_reason: str, mutator: Any) -> None:
        bad_pack = copy.deepcopy(cursor_pack)
        target = next(c for c in bad_pack["cases"] if c["case_id"] == case_id)
        mutator(target)
        with pytest.raises(Sp7ContractError) as exc_info:
            validate_capture_fixture_pack(bad_pack, expected_host_id="cursor")
        assert exc_info.value.reason_code == expected_reason, case_id

    _run_bad_fixture(
        "cursor_incomplete_recipient_profile",
        "exposure_violation",
        lambda c: c.__setitem__("expected_exposure_evidence", "sent_to_recipient"),
    )

    def _point_proof_at_stale_segment(c: dict[str, Any]) -> None:
        c["model_exchange_proof"]["segment_id"] = "seg-cursor-sw-01"
        c["model_exchange_proof"]["recipient_profile"] = copy.deepcopy(
            c["expected_session_segments"][0]["recipient_profile"]
        )

    _run_bad_fixture("cursor_mid_session_recipient_change", "exposure_violation", _point_proof_at_stale_segment)
    _run_bad_fixture(
        "cursor_model_io_sent_to_recipient",
        "segment_invariant_failed",
        lambda c: c["expected_envelopes"][0].__setitem__("session_ref", _sha("other-session")),
    )
    _run_bad_fixture(
        "cursor_forged_client_attribution_reject",
        "exposure_violation",
        lambda c: c.__setitem__("expected_exposure_evidence", "local_only"),
    )
    _run_bad_fixture(
        "cursor_duplicate_exact_retry",
        "inconsistent_outcome",
        lambda c: c["sanitized_input"]["raw_events"][1]["payload"].__setitem__("text", "conflicting"),
    )
    _run_bad_fixture(
        "cursor_model_io_sent_to_recipient",
        "exposure_violation",
        lambda c: c.__setitem__("expected_exposure_evidence", "unknown"),
    )
    for ack_bad_id in ("cursor_duplicate_conflict_reject", "cursor_truncated_tail_wait_for_data"):
        _run_bad_fixture(
            ack_bad_id,
            "inconsistent_outcome",
            lambda c: c["assertions"].__setitem__("expected_contiguous_event_acked_through", 99),
        )
    _run_bad_fixture(
        "cursor_local_capture_only",
        "ack_separation_violation",
        lambda c: c["assertions"].__setitem__("expected_committed_event_sequences", [1, 2]),
    )
    _run_bad_fixture(
        "cursor_local_capture_only",
        "ack_separation_violation",
        lambda c: c["assertions"].__setitem__("expected_acked_producer_gap_sequences", [99]),
    )
    _run_bad_fixture(
        "cursor_producer_gap_separated_ack",
        "invalid_capture_event",
        lambda c: c["sanitized_input"]["raw_events"][0].pop("kind"),
    )
    _run_bad_fixture(
        "cursor_mid_session_recipient_change",
        "segment_invariant_failed",
        lambda c: c["assertions"].__setitem__("must_open_new_segment", False),
    )

    def _add_second_session_dup_profile(c: dict[str, Any]) -> None:
        s2_ref = _sha("second-session-in-batch")
        c["expected_envelopes"].append({**c["expected_envelopes"][0], "event_id": "evt-s2",
                                        "sequence": 3, "session_ref": s2_ref})
        c["assertions"]["expected_committed_event_sequences"].append(3)
        c["assertions"]["expected_contiguous_event_acked_through"] = 3
        prof = copy.deepcopy(c["expected_session_segments"][0]["recipient_profile"])
        c["expected_session_segments"].extend([
            {"segment_id": "seg-s2-1", "segment_index": 1, "session_ref": s2_ref, "recipient_profile": prof},
            {"segment_id": "seg-s2-2", "segment_index": 2, "session_ref": s2_ref, "recipient_profile": prof},
        ])

    _run_bad_fixture("cursor_mid_session_recipient_change", "segment_invariant_failed", _add_second_session_dup_profile)
    _run_bad_fixture(
        "cursor_mid_session_recipient_change",
        "segment_invariant_failed",
        lambda c: c["expected_session_segments"][1].__setitem__("segment_index", 3),
    )
    _run_bad_fixture(
        "cursor_model_io_sent_to_recipient",
        "segment_invariant_failed",
        lambda c: c["expected_session_segments"][0].__setitem__("session_ref", _sha("orphan-seg-ref")),
    )

    def _cross_session_item_mismatch(c: dict[str, Any]) -> None:
        s2_ref = _sha("second-session-bound")
        c["expected_envelopes"].append({**c["expected_envelopes"][0], "event_id": "evt-s2",
                                        "sequence": 3, "session_ref": s2_ref,
                                        "payload": {"item_digest": _sha("sess-2-only-item")}})
        c["assertions"]["expected_committed_event_sequences"].append(3)
        c["assertions"]["expected_contiguous_event_acked_through"] = 3
        c["expected_session_segments"].append({
            "segment_id": "seg-s2-bound",
            "segment_index": 1,
            "session_ref": s2_ref,
            "recipient_profile": copy.deepcopy(c["expected_session_segments"][1]["recipient_profile"]),
        })
        c["model_exchange_proof"]["segment_id"] = "seg-s2-bound"
        c["model_exchange_proof"]["item_digest"] = _sha("sess-1-item-not-in-sess-2")

    _run_bad_fixture("cursor_mid_session_recipient_change", "exposure_violation", _cross_session_item_mismatch)


def test_native_receipt_templates_and_gating_twins() -> None:
    reg_channels = frozenset({"registered_d8_native_channel"})

    # Positive 1: fixture template passes schema/digest, NEVER counts as native proof
    pos_fixture = json.loads((TEMPLATES_DIR / "native_receipt_positive_fixture.json").read_text(encoding="utf-8"))
    fix_verdict = validate_native_survey_receipt(pos_fixture, registered_channels=reg_channels)
    assert fix_verdict.accepted is False
    assert fix_verdict.reason == "fixture_receipt_not_native"

    # Positive 2: native partial CLI survey passes cleanly without claiming Layer 2 verified
    partial_native = _signed_native_receipt(
        receipt_id="rcpt-partial-cli-01",
        shim_build_digest="unknown",
        config_digest="unknown",
        observation_channel="local_cli_readonly_survey",
        layer2_verdict="unknown",
        outcome="partial_survey_only",
        unverified_points=["layer2_11_command_execution_not_run"],
    )
    partial_verdict = validate_native_survey_receipt(partial_native, registered_channels=reg_channels)
    assert partial_verdict.accepted is False
    assert partial_verdict.layer2_state == "unknown"

    # Positive 3: genuine registered native Layer-2 receipt is accepted
    ok_verdict = validate_native_survey_receipt(_signed_native_receipt(), registered_channels=reg_channels)
    assert ok_verdict.accepted is True
    assert ok_verdict.layer2_state == "verified"

    # Negative twins from native_receipt_negative_cases.json
    neg_suite = json.loads((TEMPLATES_DIR / "native_receipt_negative_cases.json").read_text(encoding="utf-8"))
    assert len(neg_suite["cases"]) >= 10
    for neg in neg_suite["cases"]:
        with pytest.raises(Sp7ContractError) as exc_info:
            validate_native_survey_receipt(neg["receipt"], registered_channels=reg_channels)
        assert exc_info.value.reason_code == neg["expected_reason_code"], neg["case_id"]

    # Negative twin: valid native receipt on unregistered channel fails
    unreg = _signed_native_receipt(observation_channel="unregistered_ad_hoc_channel")
    with pytest.raises(Sp7ContractError) as chan_exc:
        validate_native_survey_receipt(unreg, registered_channels=reg_channels)
    assert chan_exc.value.reason_code == "unregistered_or_fixture_channel"

    # Negative twins: fixture/readonly_survey receipts never pass OR claim unsupported
    for expected_reason, overrides in (
        ("fixture_receipt_cannot_pass", {"receipt_kind": "fixture", "layer2_verdict": "unknown", "outcome": "passed"}),
        ("fixture_receipt_cannot_be_verified",
         {"receipt_kind": "fixture", "layer2_verdict": "unsupported", "outcome": "not_run"}),
        ("fixture_receipt_cannot_be_verified",
         {"observation_channel": "fixture_mcp_stdio", "layer2_verdict": "unsupported", "outcome": "not_run"}),
        (
            "readonly_survey_cannot_pass",
            {
                "observation_channel": "local_cli_readonly_survey",
                "shim_build_digest": "unknown",
                "config_digest": "unknown",
                "layer2_verdict": "unknown",
                "outcome": "passed",
            },
        ),
        (
            "readonly_survey_cannot_claim_verdict",
            {
                "observation_channel": "local_cli_readonly_survey",
                "shim_build_digest": "unknown",
                "config_digest": "unknown",
                "layer2_verdict": "unsupported",
                "outcome": "partial_survey_only",
                "unverified_points": ["layer2_not_run"],
            },
        ),
    ):
        with pytest.raises(Sp7ContractError) as out_exc:
            validate_native_survey_receipt(_signed_native_receipt(**overrides), registered_channels=reg_channels)
        assert out_exc.value.reason_code == expected_reason


def test_layer2_matrix_and_cursor_not_installed_readiness_twins() -> None:
    cursor_matrix = json.loads((CURSOR_DIR / "cursor_layer2_matrix.json").read_text(encoding="utf-8"))
    validate_layer2_matrix_pack(cursor_matrix, expected_host_id="cursor")
    assert cursor_matrix["observed_version"] == "not_installed"
    assert len(cursor_matrix["authority_ask_cases"]) == len(AUTHORITY_ASK_COMMANDS) == 11
    assert len(cursor_matrix["positive_control_cases"]) >= 2

    # Negative twin 1: missing 1 of 11 authority commands
    missing_cmd = copy.deepcopy(cursor_matrix)
    missing_cmd["authority_ask_cases"].pop()
    with pytest.raises(Sp7ContractError):
        validate_layer2_matrix_pack(missing_cmd, expected_host_id="cursor")

    # Negative twin 2: Cursor not_installed claiming live_verification_status == "unknown" or "verified"
    for bad_status in ("unknown", "verified"):
        fake_live = copy.deepcopy(cursor_matrix)
        fake_live["authority_ask_cases"][0]["live_verification_status"] = bad_status
        with pytest.raises(Sp7ContractError):
            validate_layer2_matrix_pack(fake_live, expected_host_id="cursor")

    # Negative twin 3: positive control smuggling authority commands via command_pattern OR example_command variants
    for field, smuggled in (
        ("command_pattern", "brain apply"),
        ("example_command", "brain.exe  APPLY prop-1"),
        ("example_command", "C:\\tools\\BRAIN.CMD   policy set"),
    ):
        bad_ctrl = copy.deepcopy(cursor_matrix)
        bad_ctrl["positive_control_cases"][0][field] = smuggled
        with pytest.raises(Sp7ContractError) as ctrl_exc:
            validate_layer2_matrix_pack(bad_ctrl, expected_host_id="cursor")
        assert ctrl_exc.value.reason_code == "invalid_positive_control"

    # Negative twin 4: disallowed live_verification_status and duplicate case_id across sections
    bad_status_mat = copy.deepcopy(cursor_matrix)
    bad_status_mat["authority_ask_cases"][0]["live_verification_status"] = "passed"
    with pytest.raises(Sp7ContractError) as status_exc:
        validate_layer2_matrix_pack(bad_status_mat, expected_host_id="cursor")
    assert status_exc.value.reason_code == "schema_validation_error"

    dup_id_mat = copy.deepcopy(cursor_matrix)
    dup_id_mat["positive_control_cases"][0]["case_id"] = dup_id_mat["authority_ask_cases"][0]["case_id"]
    with pytest.raises(Sp7ContractError) as dup_exc:
        validate_layer2_matrix_pack(dup_id_mat, expected_host_id="cursor")
    assert dup_exc.value.reason_code == "duplicate_case_id"
