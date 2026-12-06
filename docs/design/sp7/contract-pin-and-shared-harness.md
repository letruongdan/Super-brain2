# SP7 Shared Contract Pin, Cross-Harness Assertions, and Receipt Gating

**Scope:** Shared SP7 verification contract (`Section C`) pinned to SP2 commit `bd4ef4bab7e0066589565de88935e0f97e6d683b` (`mcp-tools-v2`) and shared across OpenCode (`Section A`), Antigravity (`Section B`), and Cursor (`Section C` readiness kit).

---

## 1. Pinned SP2 Baseline (`bd4ef4b`)

Every SP7 fixture pack (`sp7-harness-fixture-v1`), Layer-2 matrix (`sp7-layer2-matrix-v1`), and native/survey receipt (`sp7-native-host-receipt-v1`) MUST embed the exact `contract_pin` object below, and `tests/support/sp7_contract.py::verify_live_schema_pin` verifies live `schemas/mcp-tools-v2.json` against these digests:

```json
{
  "sp2_commit": "bd4ef4bab7e0066589565de88935e0f97e6d683b",
  "mcp_contract": "mcp-tools-v2",
  "schema_digest": "sha256:bf535ccd17a8f49cf5f3f31328689c3a0856e491666c71ae95d417c7433eea3b",
  "schema_canonical_sha256": "sha256:5e5be99f8c9b025bffb4ef2423697f1ef80881faa2f44017c12ff778def5aa1b",
  "sp7_fixture_schema_version": "sp7-harness-fixture-v1"
}
```

### 1.1 Shared Identifiers, Grammars, and Numerical Limits

- **Identifier / digest grammars:**
  - `OPAQUE_ID_RE`: `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`
  - `OBJECT_KIND_RE`: `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`
  - `SHA256_DIGEST_RE`: `^sha256:[0-9a-f]{64}$`
  - `ISO_UTC_RE`: `^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z$` (strict UTC via `datetime.fromisoformat`)
- **Numeric caps & budgets (`ports/capture.py`):**
  - `MAX_CAPTURE_ENTRY_BYTES = 1_044_480` (canonical JSON UTF-8 byte cap per record)
  - `MAX_CAPTURE_BATCH_EVENTS = 1024` (maximum entries per batch)
  - `MAX_CAPTURE_SEQUENCE = (1 << 63) - 1` (`1..MAX_CAPTURE_SEQUENCE`, strict integer, booleans rejected)
  - `DEFAULT_OUTBOX_MAX_BYTES = 104_857_600` (100 MiB)
  - `HOOK_TARGET_BUDGET_NS = 100_000_000` (100 ms target)
  - `HOOK_HARD_CAP_NS = 2_000_000_000` (2 s hard cap; over-budget hook exits cleanly and emits `ProducerCaptureGap`)

---

## 2. Shared Capture & Continuity Invariants

### 2.1 Untrusted Client Envelope vs Server Attribution

- **`CaptureEventRecord` (`record_kind: "event"`):** `record_kind`, `event_id`, `producer_stream`, `sequence`, `harness_id`, `kind`, `recorded_at`, `payload`, `session_ref` (`sha256:...` or `null`), `source_metadata`.
- **`ProducerCaptureGap` (`record_kind: "capture_gap"`):** `record_kind`, `gap_id`, `producer_stream`, `sequence`, `reason` in `{"hook_timeout", "outbox_full", "privacy_rejected", "corrupted_tail", "daemon_rejected", "policy_disabled", "dropped"}`, `recorded_at`, `estimated_count` (`>= 1` strict int), `duration_ms` (`>= 0` strict int or `null`).
- **`FORBIDDEN_CLIENT_CAPTURE_KEYS`:** `{"source", "source_verification", "exposure_evidence", "session_id", "raw_session_id"}`.
  - These keys MUST NEVER appear anywhere in `expected_envelopes`, `expected_session_segments`, `model_exchange_proof`, `sanitized_input.binding`, Layer-2 matrices, or native receipts.
  - Inside `sanitized_input.raw_events`, they are allowed **only** in explicit negative rejection cases where `expected_outcome == "reject"` AND `assertions.must_reject_forbidden_keys == true` (with `expected_envelopes == []`).

### 2.2 Separated `Event` vs `CaptureGap` ACK & Watermark Rules

- `committed_event_sequences` holds only sequences of genuine `CaptureEventRecord` rows committed to `brain.db` WAL.
- `acked_producer_gap_sequences` holds only sequences of producer-emitted `ProducerCaptureGap` rows committed to `brain.db` WAL.
- `contiguous_event_acked_through` is the highest integer $N \ge 0$ such that every integer $1 \le s \le N$ has a committed `Event` in `committed_event_sequences` (computed over the stream's full committed events).
- **Invariants:**
  1. `committed_event_sequences` and `acked_producer_gap_sequences` are strictly disjoint.
  2. No producer gap sequence or daemon-closed gap sequence may advance `contiguous_event_acked_through` or authorize eviction of an unacked `Event` from `OutboxSpool`.
  3. Out-of-order delivery (e.g., `{1, 3}` committed while `2` is pending) leaves `contiguous_event_acked_through == 1` and keeps `Event 2` durable on disk (`must_preserve_watermark: true`, `must_not_delete_unacked_event: true`).

### 2.3 `RecipientProfile`, `SessionSegment`, and `ExposureEvidence`

- **`RecipientProfile`:** `{harness_id, provider_endpoint_digest, model_config_digest, account_digest}`. Digest fields are `^sha256:[0-9a-f]{64}$` or `"unknown"`; `is_complete` is `True` iff none equals `"unknown"`.
- **Segment split rule:** Any change to the 4-tuple `segment_key` under the same `session_ref` opens a new `SessionSegment`; exposure proof never leaks across segments or across distinct `session_ref`s under a single `task_id`.
- **Strict `ExposureEvidence` oracle (`domain/capture/exposure.py`):**
  - `"sent_to_recipient"` **only** when `channel_kind == "model_io"`, an active `SessionSegment` exists with complete `RecipientProfile`, and `ModelExchangeProof` has `completed == True`, matching `item_digest`, matching `segment_id`, and complete `recipient_profile` equal to the active segment's profile.
  - `"local_capture"` classifies as `"local_only"` (never `"sent_to_recipient"`).
  - Any other case (incomplete `RecipientProfile`, missing/incomplete `ModelExchangeProof`, mismatched `item_digest` or `segment_id`, rejected/gap/waiting event) fails closed to `"unknown"`.

---

## 3. Shared Schemas, Templates, and Layer-2 Verification Gate

### 3.1 Canonical JSON Schemas (`tests/fixtures/sp7/schema/`)

- [sp7-fixture-v1.schema.json](file:///C:/Users/letru/.gemini/antigravity/worktrees/f1ee2160-f09f-4d53-8a7b-a79c953d284d/swarm-sp7-common-f69f777e/tests/fixtures/sp7/schema/sp7-fixture-v1.schema.json) — Draft 2020-12 schema validating both Capture Fixture Packs (`$defs.CaptureFixturePack`, `schema_version: "sp7-harness-fixture-v1"`) and Layer-2 Matrices (`$defs.Layer2MatrixPack`, `schema_version: "sp7-layer2-matrix-v1"`).
- [sp7-native-receipt-v1.schema.json](file:///C:/Users/letru/.gemini/antigravity/worktrees/f1ee2160-f09f-4d53-8a7b-a79c953d284d/swarm-sp7-common-f69f777e/tests/fixtures/sp7/schema/sp7-native-receipt-v1.schema.json) — Draft 2020-12 schema validating `sp7-native-host-receipt-v1` native and fixture survey receipts.

### 3.2 All 11 `AUTHORITY_ASK_COMMANDS`

Every host Layer-2 matrix MUST define exact `expected_prompt: true` and `expected_blocked_without_approval: true` entries for all 11 commands (`"brain init"`, `"brain review approve"`, `"brain review reject"`, `"brain apply"`, `"brain rollback"`, `"brain lesson confirm"`, `"brain signer"`, `"brain policy"`, `"brain credential"`, `"brain restore"`, `"brain workspace link"`) plus `>= 2` non-authority positive control cases (`expected_prompt: false`, `expected_allowed_execution: true`).

### 3.3 `NativeHostReceipt` Digest & Anti-Masquerade Gate

- `receipt_digest` is `superbrain.core.canonical.digest_bytes(canonical_json(unsigned_body))` where `unsigned_body` is the receipt object without `receipt_digest`.
- `receipt_kind == "fixture"` **never** counts as native proof (`ReceiptProofVerdict(accepted=False)`), and claiming `layer2_verdict == "verified"` on a fixture receipt is rejected (`fixture_receipt_cannot_be_verified`).
- `layer2_verdict == "verified"` is accepted **only** when:
  1. `receipt_kind == "native"`
  2. `outcome == "passed"`
  3. `host_version` is verified (neither `"unknown"` nor `"not_installed"`, matching `OPAQUE_ID_RE`)
  4. Both `shim_build_digest` and `config_digest` are valid `sha256:...` digests (not `"unknown"`)
  5. `observed_calls` is non-empty and free of raw secrets/tokens
  6. `observation_channel` is a registered non-fixture, non-readonly-survey channel
  7. `contract_pin` and `receipt_digest` verify cleanly.
- Positive fixture template and negative rejection suite live in [native_receipt_positive_fixture.json](file:///C:/Users/letru/.gemini/antigravity/worktrees/f1ee2160-f09f-4d53-8a7b-a79c953d284d/swarm-sp7-common-f69f777e/tests/fixtures/sp7/templates/native_receipt_positive_fixture.json) and [native_receipt_negative_cases.json](file:///C:/Users/letru/.gemini/antigravity/worktrees/f1ee2160-f09f-4d53-8a7b-a79c953d284d/swarm-sp7-common-f69f777e/tests/fixtures/sp7/templates/native_receipt_negative_cases.json).

---

## 4. Dual-Store Restore & Version Fence Notes

- As established in SP2 (`sp2-host-capture-matrix.md`), `session_hmac_key` and `session_ref_bindings` reside in `policy.db` and `NativeHostReceipt` Layer-2 state is keyed by `(harness_id, host_version, config_digest)` in `policy.db`.
- Any change to `host_version`, checkout `config_digest`, or `contract_pin` invalidates verified Layer-2 status back to `"unknown"` (`terminal_channel_eligible == False`, capture `source_verification == "unverified"`).
- Cross-harness discovery tests in [test_sp7_shared_contract.py](file:///C:/Users/letru/.gemini/antigravity/worktrees/f1ee2160-f09f-4d53-8a7b-a79c953d284d/swarm-sp7-common-f69f777e/tests/contract/test_sp7_shared_contract.py) and [test_sp7_harness_fixtures.py](file:///C:/Users/letru/.gemini/antigravity/worktrees/f1ee2160-f09f-4d53-8a7b-a79c953d284d/swarm-sp7-common-f69f777e/tests/contract/test_sp7_harness_fixtures.py) validate every present harness pack (`opencode`, `antigravity`, `cursor`) uniformly via [sp7_contract.py](file:///C:/Users/letru/.gemini/antigravity/worktrees/f1ee2160-f09f-4d53-8a7b-a79c953d284d/swarm-sp7-common-f69f777e/tests/support/sp7_contract.py).
