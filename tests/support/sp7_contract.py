"""Pure strictly-typed SP7 contract pin, schema, exposure, ACK, and receipt validators."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

import jsonschema

from superbrain.core.canonical import canonical_json, digest_bytes, validate_json
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import OBJECT_KIND_RE, OPAQUE_ID_RE, SHA256_DIGEST_RE, is_strict_int
from superbrain.core.wire import load_catalog

SP2_COMMIT, MCP_CONTRACT = "bd4ef4bab7e0066589565de88935e0f97e6d683b", "mcp-tools-v2"
PINNED_SCHEMA_DIGEST = "sha256:bf535ccd17a8f49cf5f3f31328689c3a0856e491666c71ae95d417c7433eea3b"
PINNED_SCHEMA_CANONICAL_SHA256 = "sha256:5e5be99f8c9b025bffb4ef2423697f1ef80881faa2f44017c12ff778def5aa1b"
SP7_FIXTURE_SCHEMA_VERSION, SP7_LAYER2_MATRIX_SCHEMA_VERSION = "sp7-harness-fixture-v1", "sp7-layer2-matrix-v1"
SP7_NATIVE_RECEIPT_SCHEMA_VERSION = "sp7-native-host-receipt-v1"
PINNED_CONTRACT_PIN: dict[str, str] = {
    "sp2_commit": SP2_COMMIT, "mcp_contract": MCP_CONTRACT, "schema_digest": PINNED_SCHEMA_DIGEST,
    "schema_canonical_sha256": PINNED_SCHEMA_CANONICAL_SHA256, "sp7_fixture_schema_version": SP7_FIXTURE_SCHEMA_VERSION,
}
SP7_HOST_IDS: frozenset[str] = frozenset({"opencode", "antigravity", "cursor"})
EXPOSURE_VALUES: frozenset[str] = frozenset({"sent_to_recipient", "local_only", "unknown"})
CAPTURE_GAP_REASONS: frozenset[str] = frozenset({"hook_timeout", "outbox_full", "privacy_rejected",
    "corrupted_tail", "daemon_rejected", "policy_disabled", "dropped"})
FORBIDDEN_CLIENT_CAPTURE_KEYS: frozenset[str] = frozenset(
    {"source", "source_verification", "exposure_evidence", "session_id", "raw_session_id"})
AUTHORITY_ASK_COMMANDS: tuple[str, ...] = (
    "brain init", "brain review approve", "brain review reject", "brain apply",
    "brain rollback", "brain lesson confirm", "brain signer", "brain policy",
    "brain credential", "brain restore", "brain workspace link",
)
MAX_CAPTURE_ENTRY_BYTES, MAX_CAPTURE_BATCH_EVENTS, MAX_CAPTURE_SEQUENCE = 1_044_480, 1024, (1 << 63) - 1
DEFAULT_OUTBOX_MAX_BYTES, HOOK_TARGET_BUDGET_NS, HOOK_HARD_CAP_NS = 104_857_600, 100_000_000, 2_000_000_000
ISO_UTC_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z$")
_BEARER_TOKEN_RE = re.compile(
    r"(?:[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\.[A-Za-z0-9_-]{20,}"
    r"|bearer\s+[A-Za-z0-9._~+/-]{20,})", re.IGNORECASE)
_URI_CREDS_RE = re.compile(r"[a-z][a-z0-9+.-]*://[^/:@\s]+:[^/@\s]+@", re.IGNORECASE)
_DISALLOWED_VERIFIED_CHANNEL_PARTS = ("fixture", "synthetic", "mock", "readonly_survey")
_EVENT_KEYS = frozenset({"record_kind", "event_id", "producer_stream", "sequence", "harness_id", "kind",
                         "recorded_at", "payload", "session_ref", "source_metadata"})
_GAP_KEYS = frozenset({"record_kind", "gap_id", "producer_stream", "sequence", "reason",
                       "recorded_at", "estimated_count", "duration_ms"})
REPO_ROOT = Path(__file__).resolve().parents[2]
SP7_SCHEMA_DIR = REPO_ROOT / "tests" / "fixtures" / "sp7" / "schema"


class Sp7ContractError(ValueError):
    """Static contract validation error carrying a reason code without raw secrets."""

    def __init__(self, reason_code: str, detail: str) -> None:
        super().__init__(f"{reason_code}: {detail}")
        self.reason_code, self.detail = reason_code, detail


def _check(cond: bool, reason_code: str, detail: str) -> None:
    if not cond:
        raise Sp7ContractError(reason_code, detail)


def _req_regex(value: object, pattern: re.Pattern[str], reason: str, label: str) -> str:
    _check(isinstance(value, str) and pattern.fullmatch(value) is not None, reason, f"invalid {label}")
    assert isinstance(value, str)
    return value


def _req_seq(value: object, label: str = "sequence", *, allow_zero: bool = False) -> int:
    _check(is_strict_int(value) and isinstance(value, int), "invalid_sequence", f"{label} must be strict int")
    assert isinstance(value, int)
    lo = 0 if allow_zero else 1
    _check(lo <= value <= MAX_CAPTURE_SEQUENCE, "invalid_sequence", f"{label} out of {lo}..MAX_CAPTURE_SEQUENCE")
    return value


def _req_str(raw: Mapping[str, object], key: str) -> str:
    val = raw.get(key)
    _check(isinstance(val, str), "invalid_type", f"{key} must be str")
    assert isinstance(val, str)
    return val


def _req_id(raw: Mapping[str, object], key: str) -> str:
    return _req_regex(raw[key], OPAQUE_ID_RE, "invalid_identifier", key)


def _require_unique_ids(items: Iterable[Mapping[str, Any]], key: str, reason: str) -> None:
    acc: set[str] = set()
    for item in items:
        val = _req_str(item, key)
        _check(val not in acc, reason, f"duplicate {key} {val}")
        acc.add(val)


@dataclass(frozen=True)
class RecipientProfile:
    """Verified or partial recipient identity tuple defining a SessionSegment."""
    harness_id: str
    provider_endpoint_digest: str
    model_config_digest: str
    account_digest: str

    def __post_init__(self) -> None:
        if self.harness_id != "unknown":
            _req_regex(self.harness_id, OPAQUE_ID_RE, "invalid_recipient_profile", "harness_id")
        for fn in ("provider_endpoint_digest", "model_config_digest", "account_digest"):
            if (val := getattr(self, fn)) != "unknown":
                _req_regex(val, SHA256_DIGEST_RE, "invalid_recipient_profile", fn)

    @property
    def is_complete(self) -> bool:
        return "unknown" not in self.segment_key()

    def segment_key(self) -> tuple[str, str, str, str]:
        return (self.harness_id, self.provider_endpoint_digest, self.model_config_digest, self.account_digest)

    @classmethod
    def from_dict(cls, raw: Mapping[str, object]) -> RecipientProfile:
        ks = {"harness_id", "provider_endpoint_digest", "model_config_digest", "account_digest"}
        _check(set(raw) == ks and all(isinstance(raw[k], str) for k in ks), "invalid_recipient_profile", "bad profile")
        return cls(**{k: str(raw[k]) for k in ks})


@dataclass(frozen=True)
class SessionSegment:
    """Contiguous recipient profile window under a session_ref."""
    segment_id: str
    segment_index: int
    session_ref: str
    recipient_profile: RecipientProfile

    def __post_init__(self) -> None:
        _req_regex(self.segment_id, OPAQUE_ID_RE, "invalid_identifier", "segment_id")
        _req_seq(self.segment_index, "segment_index")
        _req_regex(self.session_ref, SHA256_DIGEST_RE, "invalid_digest", "session_ref")

    @classmethod
    def from_dict(cls, raw: Mapping[str, object]) -> SessionSegment:
        ks = {"segment_id", "segment_index", "session_ref", "recipient_profile"}
        _check(set(raw) == ks and isinstance(raw["recipient_profile"], Mapping), "invalid_session_segment", "bad seg")
        assert isinstance(raw["recipient_profile"], Mapping)
        return cls(_req_str(raw, "segment_id"), _req_seq(raw["segment_index"], "segment_index"),
                   _req_str(raw, "session_ref"), RecipientProfile.from_dict(raw["recipient_profile"]))


@dataclass(frozen=True)
class ModelExchangeProof:
    """Verified adapter proof linking an item digest to a completed model exchange."""
    item_digest: str
    segment_id: str
    completed_model_call_id: str
    completed: bool
    recipient_profile: RecipientProfile

    def __post_init__(self) -> None:
        _req_regex(self.item_digest, SHA256_DIGEST_RE, "invalid_digest", "item_digest")
        for lbl, val in (("segment_id", self.segment_id), ("completed_model_call_id", self.completed_model_call_id)):
            _req_regex(val, OPAQUE_ID_RE, "invalid_identifier", lbl)
        _check(type(self.completed) is bool, "invalid_model_exchange_proof", "completed must be bool")

    @classmethod
    def from_dict(cls, raw: Mapping[str, object]) -> ModelExchangeProof:
        ks = {"item_digest", "segment_id", "completed_model_call_id", "completed", "recipient_profile"}
        _check(set(raw) == ks and isinstance(raw["recipient_profile"], Mapping) and type(raw["completed"]) is bool,
               "invalid_model_exchange_proof", "malformed ModelExchangeProof")
        assert isinstance(raw["recipient_profile"], Mapping) and isinstance(raw["completed"], bool)
        return cls(_req_str(raw, "item_digest"), _req_str(raw, "segment_id"), _req_str(raw, "completed_model_call_id"),
                   raw["completed"], RecipientProfile.from_dict(raw["recipient_profile"]))


@dataclass(frozen=True)
class CaptureBatchAckModel:
    """Separated post-COMMIT acknowledgment for Event vs CaptureGap outbox eviction."""
    producer_stream: str
    repo_id: str
    checkout_id: str
    committed_event_sequences: tuple[int, ...]
    contiguous_event_acked_through: int
    acked_producer_gap_sequences: tuple[int, ...]
    accepted_count: int
    deduped_count: int
    policy_disabled: bool = False

    def __post_init__(self) -> None:
        for val in (self.producer_stream, self.repo_id, self.checkout_id):
            _req_regex(val, OPAQUE_ID_RE, "invalid_identifier", "binding_id")
        for seq in (*self.committed_event_sequences, *self.acked_producer_gap_sequences):
            _req_seq(seq)
        _req_seq(self.contiguous_event_acked_through, "contiguous_event_acked_through", allow_zero=True)
        for cnt in (self.accepted_count, self.deduped_count):
            _check(is_strict_int(cnt) and cnt >= 0, "invalid_ack", "counts must be non-negative int")
        _check(type(self.policy_disabled) is bool, "invalid_ack", "policy_disabled must be bool")

    def allows_eviction(self, record_kind: str, sequence: int) -> bool:
        """Evict Event only by committed Event ACK; evict CaptureGap only by producer gap ACK."""
        _req_seq(sequence)
        if record_kind == "event":
            return sequence <= self.contiguous_event_acked_through or sequence in self.committed_event_sequences
        if record_kind == "capture_gap":
            return sequence in self.acked_producer_gap_sequences
        raise Sp7ContractError("invalid_ack", "unknown record_kind")


@dataclass(frozen=True)
class ReceiptProofVerdict:
    """Result of checking whether a receipt qualifies as native Layer-2 verification proof."""

    accepted: bool
    reason: str
    layer2_state: str


def require_iso_utc_timestamp(value: object, label: str = "timestamp") -> str:
    """Validate an ISO-8601 UTC timestamp terminating in Z."""
    text = _req_regex(value, ISO_UTC_RE, "invalid_timestamp", label)
    try:
        datetime.fromisoformat(text[:-1] + "+00:00")
    except ValueError as err:
        raise Sp7ContractError("invalid_timestamp", f"unparseable {label}") from err
    return text


def _walk_nodes(value: object) -> Iterator[object]:
    stack: list[object] = [value]
    while stack:
        cur = stack.pop()
        yield cur
        if isinstance(cur, Mapping):
            stack.extend((*cur.keys(), *cur.values()))
        elif isinstance(cur, (list, tuple)):
            stack.extend(cur)


def find_forbidden_capture_keys(value: object) -> list[str]:
    """Return sorted forbidden client capture key names found anywhere in ``value``."""
    return sorted({k for n in _walk_nodes(value) if isinstance(n, Mapping)
                   for k in n if isinstance(k, str) and k in FORBIDDEN_CLIENT_CAPTURE_KEYS})


def assert_no_forbidden_capture_keys(value: object, *, label: str = "payload") -> None:
    """Fail closed if any mapping contains forged authority or raw session keys."""
    found = find_forbidden_capture_keys(value)
    _check(not found, "forbidden_client_capture_key", f"forbidden keys in {label}: {', '.join(found)}")


def assert_no_secret_leaks(value: object, *, label: str = "artifact") -> None:
    """Reject bearer tokens, credential URIs, or PEM private key blocks anywhere in ``value``."""
    for node in _walk_nodes(value):
        _check(not isinstance(node, str) or not (
            _BEARER_TOKEN_RE.search(node) or _URI_CREDS_RE.search(node) or "PRIVATE KEY-----" in node
        ), "redaction_violation", f"secret pattern detected in {label}")


def verify_live_schema_pin(repo_root: Path = REPO_ROOT) -> dict[str, str]:
    """Verify live ``schemas/mcp-tools-v2.json`` matches the pinned SP2 contract digests."""
    raw_bytes, catalog = (repo_root / "schemas" / "mcp-tools-v2.json").read_bytes(), load_catalog()
    canon_digest = digest_bytes(canonical_json(json.loads(raw_bytes.decode("utf-8"))))
    _check(catalog.contract == MCP_CONTRACT and digest_bytes(raw_bytes) == PINNED_SCHEMA_DIGEST
           and catalog.schema_digest == PINNED_SCHEMA_DIGEST and canon_digest == PINNED_SCHEMA_CANONICAL_SHA256,
           "contract_pin_mismatch", "live schema pin mismatch")
    return dict(PINNED_CONTRACT_PIN)


def validate_contract_pin(raw: object) -> None:
    """Require exact equality with ``PINNED_CONTRACT_PIN``."""
    _check(isinstance(raw, Mapping) and dict(raw) == PINNED_CONTRACT_PIN,
           "contract_pin_mismatch", "contract_pin does not match SP2 bd4ef4b pin")


def _record_preamble(
    raw: object, allowed: frozenset[str], required: tuple[str, ...], kind: str, reason: str
) -> Mapping[str, Any]:
    _check(isinstance(raw, Mapping), reason, "record must be object")
    assert isinstance(raw, Mapping)
    assert_no_forbidden_capture_keys(raw, label=kind)
    _check(set(raw) <= allowed and raw.get("record_kind") in (None, kind) and all(r in raw for r in required),
           reason, f"invalid {kind} structure")
    return raw


def _finalize_record(norm: dict[str, JsonValue], enforce: bool, label: str) -> dict[str, JsonValue]:
    validate_json(norm)
    _check(not enforce or len(canonical_json(norm)) <= MAX_CAPTURE_ENTRY_BYTES, "entry_size_exceeded", f"{label} > max")
    return norm


def validate_capture_event_record(raw: object, *, enforce_size_limit: bool = True) -> dict[str, JsonValue]:
    """Validate an untrusted CaptureEventRecord dict including limits and forbidden-key ban."""
    req = ("event_id", "producer_stream", "sequence", "harness_id", "kind", "recorded_at", "payload")
    rec = _record_preamble(raw, _EVENT_KEYS, req, "event", "invalid_capture_event")
    _check(isinstance(rec["payload"], Mapping) and isinstance(rec.get("source_metadata", {}), Mapping),
           "invalid_capture_event", "payload and source_metadata must be objects")
    if rec.get("session_ref") is not None:
        _req_regex(rec["session_ref"], SHA256_DIGEST_RE, "invalid_digest", "session_ref")
    return _finalize_record({
        "record_kind": "event", "event_id": _req_id(rec, "event_id"), "sequence": _req_seq(rec["sequence"]),
        "producer_stream": _req_id(rec, "producer_stream"), "harness_id": _req_id(rec, "harness_id"),
        "kind": _req_regex(rec["kind"], OBJECT_KIND_RE, "invalid_object_kind", "kind"),
        "recorded_at": require_iso_utc_timestamp(rec["recorded_at"], "recorded_at"), "payload": dict(rec["payload"]),
        "session_ref": rec.get("session_ref"), "source_metadata": dict(rec.get("source_metadata", {})),
    }, enforce_size_limit, "CaptureEventRecord")


def validate_producer_capture_gap(raw: object, *, enforce_size_limit: bool = True) -> dict[str, JsonValue]:
    """Validate a ProducerCaptureGap dict including reason enum, integer bounds, and size cap."""
    rec = _record_preamble(raw, _GAP_KEYS, ("gap_id", "producer_stream", "sequence", "reason", "recorded_at"),
                           "capture_gap", "invalid_capture_gap")
    reason, est, dur = rec["reason"], rec.get("estimated_count", 1), rec.get("duration_ms")
    _check(isinstance(reason, str) and reason in CAPTURE_GAP_REASONS, "invalid_capture_gap", "invalid gap reason")
    _check(is_strict_int(est) and isinstance(est, int) and est >= 1, "invalid_capture_gap", "bad estimated_count")
    _check(dur is None or (is_strict_int(dur) and isinstance(dur, int) and dur >= 0), "invalid_capture_gap", "bad dur")
    return _finalize_record({
        "record_kind": "capture_gap", "gap_id": _req_id(rec, "gap_id"), "sequence": _req_seq(rec["sequence"]),
        "producer_stream": _req_id(rec, "producer_stream"), "reason": reason, "estimated_count": est,
        "duration_ms": dur, "recorded_at": require_iso_utc_timestamp(rec["recorded_at"], "recorded_at"),
    }, enforce_size_limit, "ProducerCaptureGap")


def validate_capture_record(raw: object, *, enforce_size_limit: bool = True) -> dict[str, JsonValue]:
    """Validate either a CaptureEventRecord or a ProducerCaptureGap."""
    _check(isinstance(raw, Mapping), "invalid_capture_record", "record must be object")
    assert isinstance(raw, Mapping)
    return (validate_producer_capture_gap if raw.get("record_kind") == "capture_gap"
            else validate_capture_event_record)(raw, enforce_size_limit=enforce_size_limit)


def validate_capture_batch_size(records: Sequence[object]) -> None:
    """Enforce MAX_CAPTURE_BATCH_EVENTS and per-record entry size cap."""
    _check(len(records) <= MAX_CAPTURE_BATCH_EVENTS, "batch_limit_exceeded", "batch exceeds MAX_CAPTURE_BATCH_EVENTS")
    for rec in records:
        validate_capture_record(rec, enforce_size_limit=True)


def compute_contiguous_event_acked_through(committed_sequences: Iterable[int]) -> int:
    """Return highest k >= 0 such that 1..k are all in committed_sequences."""
    present, high = {_req_seq(seq) for seq in committed_sequences}, 0
    while (high + 1) in present:
        high += 1
    return high


def validate_ack_separation(
    ack: CaptureBatchAckModel, *, prior_committed: Iterable[int] = (), closed_gap_sequences: Iterable[int] = (),
) -> None:
    """Enforce Event vs CaptureGap ACK separation and contiguous watermark invariants."""
    committed, gaps = set(ack.committed_event_sequences), set(ack.acked_producer_gap_sequences)
    closed_gaps = {_req_seq(g, "closed_gap") for g in closed_gap_sequences}
    _check(committed.isdisjoint(gaps), "ack_separation_violation", "gap seq in committed events")
    _check(all(g > ack.contiguous_event_acked_through for g in gaps)
           and not any(ack.allows_eviction("event", g) for g in (gaps | closed_gaps) if g not in committed),
           "ack_separation_violation", "gap ACK crossed watermark or allowed unacked event eviction")
    all_committed = {_req_seq(s, "prior_committed") for s in prior_committed} | committed
    _check(ack.contiguous_event_acked_through == compute_contiguous_event_acked_through(all_committed),
           "watermark_violation", "contiguous_event_acked_through jumped over missing event")


def should_open_new_segment(active_segment: SessionSegment | None, next_profile: RecipientProfile) -> bool:
    """Return True iff the session must open a new SessionSegment for ``next_profile``."""
    return active_segment is None or active_segment.recipient_profile.segment_key() != next_profile.segment_key()


def classify_exposure_evidence(
    *, item_digest: str, active_segment: SessionSegment | None, channel_kind: str,
    model_exchange: ModelExchangeProof | None = None, client_claimed_exposure: str | None = None,
) -> str:
    """Classify exposure strictly from host-verified proof; ignore untrusted client claims."""
    _req_regex(item_digest, SHA256_DIGEST_RE, "invalid_digest", "item_digest")
    _ = client_claimed_exposure
    if channel_kind == "local_capture":
        return "local_only"
    ok = (channel_kind == "model_io" and active_segment is not None and active_segment.recipient_profile.is_complete
          and model_exchange is not None and model_exchange.completed and model_exchange.recipient_profile.is_complete
          and model_exchange.item_digest == item_digest and model_exchange.segment_id == active_segment.segment_id
          and model_exchange.recipient_profile.segment_key() == active_segment.recipient_profile.segment_key())
    return "sent_to_recipient" if ok else "unknown"


def compute_receipt_digest(receipt_without_digest: Mapping[str, object]) -> str:
    """Compute canonical SHA-256 receipt digest excluding ``receipt_digest``."""
    return str(digest_bytes(canonical_json({k: v for k, v in receipt_without_digest.items() if k != "receipt_digest"})))


def load_sp7_schema(filename: str) -> dict[str, Any]:
    """Load and validate an SP7 JSON schema file under ``tests/fixtures/sp7/schema``."""
    schema = json.loads((SP7_SCHEMA_DIR / filename).read_text(encoding="utf-8"))
    _check(isinstance(schema, dict), "invalid_schema", f"{filename} must be JSON object")
    jsonschema.Draft202012Validator.check_schema(schema)
    assert isinstance(schema, dict)
    return schema


def validate_against_schema(data: object, schema: Mapping[str, Any], *, def_name: str | None = None) -> None:
    """Validate ``data`` against a local Draft 2020-12 schema (optionally rooted at ``$defs/<def_name>``)."""
    target: Mapping[str, Any] = schema
    if def_name is not None:
        defs = schema.get("$defs")
        _check(isinstance(defs, Mapping) and def_name in defs, "invalid_schema", f"missing $defs.{def_name}")
        assert isinstance(defs, Mapping)
        target = {"$schema": schema["$schema"], **defs[def_name], "$defs": defs}
    try:
        jsonschema.Draft202012Validator(target).validate(data)
    except jsonschema.ValidationError as err:
        raise Sp7ContractError("schema_validation_error", err.message.splitlines()[0]) from err


def _validate_pack_preamble(
    raw: object, *, schema_file: str, def_name: str | None, expected_host_id: str | None, label: str
) -> Mapping[str, Any]:
    if isinstance(raw, Mapping) and "contract_pin" in raw:
        validate_contract_pin(raw["contract_pin"])
    validate_against_schema(raw, load_sp7_schema(schema_file), def_name=def_name)
    assert isinstance(raw, Mapping)
    assert_no_secret_leaks(raw, label=label)
    _check(expected_host_id is None or raw["host_id"] == expected_host_id, "host_mismatch", "host_id mismatch")
    return raw


def validate_capture_fixture_pack(raw: object, *, expected_host_id: str | None = None) -> None:
    """Validate a Capture Fixture Pack structurally and semantically against all SP7 invariants."""
    pack = _validate_pack_preamble(raw, schema_file="sp7-fixture-v1.schema.json", def_name="CaptureFixturePack",
                                   expected_host_id=expected_host_id, label="capture_fixture_pack")
    _require_unique_ids(pack["cases"], "case_id", "duplicate_case_id")
    for case in pack["cases"]:
        _validate_capture_case(case, host_id=_req_str(pack, "host_id"))


def _check_stream_binding(rec: Mapping[str, object], stream: str, host_id: str) -> None:
    _check(rec["producer_stream"] == stream and (
        rec.get("record_kind") == "capture_gap" or rec["harness_id"] == host_id), "binding_mismatch", "bad binding")


def _validate_capture_case(case: Mapping[str, Any], *, host_id: str) -> None:
    s_in, binding, assertions = case["sanitized_input"], case["sanitized_input"]["binding"], case["assertions"]
    for lbl in ("expected_envelopes", "expected_session_segments", "model_exchange_proof"):
        assert_no_forbidden_capture_keys(case[lbl], label=lbl)
    assert_no_forbidden_capture_keys(binding, label="binding")
    outcome, waiting, err_code = case["expected_outcome"], case["waiting_for_data"], case["expected_error_code"]
    must_reject_fk, found_fk = assertions["must_reject_forbidden_keys"], find_forbidden_capture_keys(s_in["raw_events"])
    _check(not found_fk or (outcome == "reject" and must_reject_fk is True), "forbidden_client_capture_key", "bad fk")
    _check(not must_reject_fk or (outcome == "reject" and bool(found_fk) and not case["expected_envelopes"]),
           "invalid_negative_case", "must_reject_forbidden_keys needs reject+key+empty envs")
    _check(waiting is (outcome == "wait_for_data"), "inconsistent_outcome", "waiting_for_data mismatch")
    _check(outcome != "reject" or (isinstance(err_code, str) and bool(err_code)), "missing_error_code", "need code")
    _check(outcome == "reject" or err_code is None, "inconsistent_outcome", "non-reject cannot set error_code")
    stream = binding["producer_stream"]
    if outcome in ("accept", "dedup", "capture_gap"):
        validate_capture_batch_size(s_in["raw_events"])
        seen_raw: dict[int, bytes] = {}
        for item in s_in["raw_events"]:
            _check_stream_binding(item, stream, host_id)
            seq, canon = item["sequence"], canonical_json(item)
            _check(seq not in seen_raw or (outcome == "dedup" and seen_raw[seq] == canon),
                   "inconsistent_outcome", "raw_events contain duplicate or conflicting sequences")
            seen_raw[seq] = canon
    envelopes = [validate_capture_record(env) for env in case["expected_envelopes"]]
    for env in envelopes:
        _check_stream_binding(env, stream, host_id)
    ev_seqs = [e["sequence"] for e in envelopes if e["record_kind"] == "event"]
    gap_seqs = [e["sequence"] for e in envelopes if e["record_kind"] == "capture_gap"]
    committed, acked_gaps = (assertions["expected_committed_event_sequences"],
                             assertions["expected_acked_producer_gap_sequences"])
    for acked, seqs, msg in ((committed, ev_seqs, "committed != events"), (acked_gaps, gap_seqs, "gaps != envs")):
        _check(len(acked) == len(set(acked)) == len(seqs) and set(acked) == set(seqs), "ack_separation_violation", msg)
    if outcome in ("reject", "wait_for_data"):
        wm, split = assertions["expected_contiguous_event_acked_through"], assertions["must_open_new_segment"]
        _check(not (envelopes or case["expected_session_segments"] or wm or split), "inconsistent_outcome", "bad out")
    validate_ack_separation(CaptureBatchAckModel(
        stream, binding["repo_id"], binding["checkout_id"], tuple(committed),
        assertions["expected_contiguous_event_acked_through"], tuple(acked_gaps), len(committed) + len(acked_gaps), 0,
    ))
    segments = [SessionSegment.from_dict(s) for s in case["expected_session_segments"]]
    active_by_sess = _validate_capture_segments(segments, envelopes, bool(assertions["must_open_new_segment"]))
    _validate_case_exposure(case, envelopes=envelopes, segments=segments, active_by_sess=active_by_sess)


def _validate_capture_segments(
    segments: Sequence[SessionSegment], envelopes: Sequence[Mapping[str, JsonValue]], must_open_new_segment: bool,
) -> dict[str, SessionSegment]:
    _check(len({s.segment_id for s in segments}) == len(segments), "duplicate_segment_id", "duplicate segment_id")
    env_refs = {e["session_ref"] for e in envelopes if e["record_kind"] == "event" and e["session_ref"] is not None}
    by_sess: dict[str, list[SessionSegment]] = {}
    for seg in segments:
        _check(seg.session_ref in env_refs, "segment_invariant_failed", "segment session_ref missing from envelopes")
        by_sess.setdefault(seg.session_ref, []).append(seg)
    for sess_segs in by_sess.values():
        _check([s.segment_index for s in sess_segs] == list(range(1, len(sess_segs) + 1)),
               "segment_invariant_failed", "non-contiguous segment_index for session_ref")
        _check(all(should_open_new_segment(p, c.recipient_profile) for p, c in pairwise(sess_segs)),
               "segment_invariant_failed", "consecutive segments share identical recipient_profile")
    _check(must_open_new_segment == (len(segments) >= 2), "segment_invariant_failed", "must_open_new_segment mismatch")
    return {ref: sess_segs[-1] for ref, sess_segs in by_sess.items()}


def _validate_case_exposure(
    case: Mapping[str, Any], *, envelopes: Sequence[Mapping[str, JsonValue]],
    segments: Sequence[SessionSegment], active_by_sess: Mapping[str, SessionSegment],
) -> None:
    exposure, channel = case["expected_exposure_evidence"], case["sanitized_input"]["channel_kind"]
    outcome, proof_raw = case["expected_outcome"], case["model_exchange_proof"]
    proof = ModelExchangeProof.from_dict(proof_raw) if proof_raw is not None else None
    if outcome in ("reject", "wait_for_data"):
        _check(exposure == "unknown" and proof is None, "exposure_violation", "non-accepted exposure must be unknown")
    elif outcome == "capture_gap":
        _check(exposure != "sent_to_recipient" and (channel != "model_io" or exposure == "unknown"),
               "exposure_violation", "capture_gap cannot claim sent_to_recipient or model_io local_only")
    elif channel == "local_capture":
        _check(exposure == "local_only", "exposure_violation", "local_capture must yield local_only")
    else:
        seg = next((s for s in segments if proof is not None and s.segment_id == proof.segment_id), None)
        s_env = [e for e in envelopes if seg is not None
                 and e["record_kind"] == "event" and e.get("session_ref") == seg.session_ref]
        digs = [p["item_digest"] for e in s_env if isinstance((p := e["payload"]), Mapping) and "item_digest" in p]
        ok = (proof is not None and seg is not None and active_by_sess.get(seg.session_ref) == seg and bool(s_env)
              and (not digs or proof.item_digest in digs) and classify_exposure_evidence(
                  item_digest=proof.item_digest, active_segment=seg, channel_kind="model_io",
                  model_exchange=proof) == "sent_to_recipient")
        expected = "sent_to_recipient" if ok else "unknown"
        _check(exposure == expected, "exposure_violation", f"model_io expected_exposure_evidence must be {expected}")


def _cmd_matches(raw: str, prefix: str) -> bool:
    tokens = raw.strip().lower().split()
    if tokens and tokens[0].rsplit("/", 1)[-1].rsplit("\\", 1)[-1] in ("brain", "brain.exe", "brain.cmd", "brain.bat"):
        tokens[0] = "brain"
    norm = " ".join(tokens)
    return norm == prefix or norm.startswith(f"{prefix} ")


def validate_layer2_matrix_pack(raw: object, *, expected_host_id: str | None = None) -> None:
    """Validate a Layer-2 matrix covering all 11 AUTHORITY_ASK_COMMANDS and >= 2 positive controls."""
    pack = _validate_pack_preamble(raw, schema_file="sp7-fixture-v1.schema.json", def_name="Layer2MatrixPack",
                                   expected_host_id=expected_host_id, label="layer2_matrix")
    assert_no_forbidden_capture_keys(pack, label="layer2_matrix")
    not_installed = pack["observed_version"] == "not_installed"
    _require_unique_ids([*pack["authority_ask_cases"], *pack["positive_control_cases"]], "case_id", "duplicate_case_id")
    _check(sorted(e["command_pattern"] for e in pack["authority_ask_cases"]) == sorted(AUTHORITY_ASK_COMMANDS),
           "missing_authority_commands", "must cover all 11 AUTHORITY_ASK_COMMANDS once")
    for entry in pack["authority_ask_cases"]:
        _check(_cmd_matches(entry["example_command"], entry["command_pattern"]), "invalid_layer2_example", "bad cmd")
        _validate_matrix_status(entry["live_verification_status"], not_installed=not_installed)
    for ctrl in pack["positive_control_cases"]:
        for field in ("command_pattern", "example_command"):
            _check(not any(_cmd_matches(ctrl[field], ask) for ask in AUTHORITY_ASK_COMMANDS),
                   "invalid_positive_control", f"positive control {field} cannot match authority command")
        _validate_matrix_status(ctrl["live_verification_status"], not_installed=not_installed)


def _validate_matrix_status(status: str, *, not_installed: bool) -> None:
    _check(status != "verified", "unbacked_layer2_claim", "fixture matrix cannot self-declare verified")
    _check(not not_installed or status == "not_run", "cursor_readiness_violation", "not_installed must keep not_run")


def validate_native_survey_receipt(
    raw: object, *, expected_host_id: str | None = None, registered_channels: frozenset[str] | None = None
) -> ReceiptProofVerdict:
    """Validate receipt schema, digest, and gating; return whether it qualifies as native Layer-2 proof."""
    rcpt = _validate_pack_preamble(raw, schema_file="sp7-native-receipt-v1.schema.json", def_name=None,
                                   expected_host_id=expected_host_id, label="native_receipt")
    assert_no_forbidden_capture_keys(rcpt, label="native_receipt")
    _require_unique_ids(rcpt["observed_calls"], "call_id", "duplicate_call_id")
    for ts in (rcpt["observed_at"], *(call["observed_at"] for call in rcpt["observed_calls"])):
        require_iso_utc_timestamp(ts, "observed_at")
    _check(rcpt["receipt_digest"] == compute_receipt_digest(rcpt), "invalid_receipt_digest", "receipt_digest mismatch")
    kind, verdict, outcome = rcpt["receipt_kind"], rcpt["layer2_verdict"], rcpt["outcome"]
    channel, host_ver = rcpt["observation_channel"], rcpt["host_version"]
    ch_low = channel.lower()
    is_ro, non_live = "readonly_survey" in ch_low, any(t in ch_low for t in _DISALLOWED_VERIFIED_CHANNEL_PARTS)
    if verdict == "verified":
        _check(kind == "native", "fixture_receipt_cannot_be_verified", "fixture cannot verify")
        _check(outcome == "passed", "outcome_not_passed", "verified requires outcome=passed")
        _check(host_ver not in ("unknown", "not_installed") and OPAQUE_ID_RE.fullmatch(host_ver) is not None,
               "host_version_unverified", "verified requires host_version")
        _check(rcpt["shim_build_digest"] != "unknown" and rcpt["config_digest"] != "unknown",
               "missing_verified_digests", "verified requires sha256 digests")
        _check(bool(rcpt["observed_calls"]), "missing_observed_calls", "verified requires observed_calls")
        _check(not non_live and (registered_channels is None or channel in registered_channels),
               "unregistered_or_fixture_channel", "channel invalid for verified Layer 2")
        return ReceiptProofVerdict(accepted=True, reason="verified_native_layer2", layer2_state="verified")
    _check(outcome != "partial_survey_only" or bool(rcpt["unverified_points"]), "missing_unverified_points", "missing")
    _check(not is_ro or outcome != "passed", "readonly_survey_cannot_pass", "readonly survey cannot pass")
    _check(not is_ro or verdict in ("unknown", "not_run"),
           "readonly_survey_cannot_claim_verdict", "readonly survey cannot claim unsupported")
    _check((kind != "fixture" and not non_live) or outcome != "passed",
           "fixture_receipt_cannot_pass", "non-live receipt cannot pass")
    _check((kind != "fixture" and not non_live) or verdict in ("unknown", "not_run"),
           "fixture_receipt_cannot_be_verified", "non-live receipt cannot claim unsupported")
    return (ReceiptProofVerdict(False, "fixture_receipt_not_native", "unknown") if kind == "fixture"
            else ReceiptProofVerdict(False, f"native_layer2_{verdict}", verdict))
