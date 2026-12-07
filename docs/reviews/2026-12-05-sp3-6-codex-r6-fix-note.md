# SP3-6 Codex Round 6 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` for independent review on branch `execute_sprint_3_plan` (on top of `fa9903d`).

---

## 1. P1 (I8) — Canonical Default Handoff `artifact_kind` & `k=1` Outlier Verification (`wire.py`, `idempotency.py`)

1. **Invariant.** Request replay canonicalization and legacy verification must preserve equivalence across every valid combination of default and explicit handoff acknowledgement fields up to the batch limit while verifying every converted acknowledgement against durable send records.
2. **Sibling sweep.**
   - Updated `src/superbrain/core/wire.py` (`_validate_read_acks`): keeps strict `ReadAckInput.from_dict(item)` validation (rejecting `None`, unsupported kinds, and skill entries missing `artifact_digest`), then removes default `"artifact_kind": "handoff"` in place on the cloned `business["read_acks"]` dict while leaving `"artifact_kind": "skill"` and `"artifact_digest"` intact. Matches `normalize_call`'s existing default-omission rule (`limit`, `context_budget_tokens`), so all `2^1024` mixtures of 6-key and 7-key handoff ACKs yield identical `canonical_request_payload`.
   - Updated `src/superbrain/application/idempotency.py` (`_split_read_acks_envelope`, `_match_k1_read_ack_outlier`, `_verify_legacy_read_ack_hmac`): preserves full compatibility for pre-upgrade raw stored rows (4-key SP1 rows, raw `04e51fc` 7-key rows, small mixed batches with `combo_product <= 1024`, and `record_outcome` legacy `applied_refs`), and adds a streaming `hmac.copy()` single-item (`k=1`) outlier scan over uniform base forms (`orig`, `add_kind`, `strip_legacy`, plus `strip_kind` when applicable) whenever `combo_product > 1024` and `len(raw_acks) <= 1024`, verifying every modified index against `resolve_send_attempt` (`principal_id`, `task_id`, `artifact_kind == "handoff"`, `artifact_id`, `revision_epoch`, `revision`, and `resource_digests`).
   - Checked `src/superbrain/application/dispatch.py` and `src/superbrain/application/_handoff_prepare.py`: both `submit_episode` and `record_outcome` call `normalize_call` and `verify_request_hmac`; `prepare_task` and `get_artifact` do not accept `read_acks`.
   - Updated `tests/application/test_kernel_send_attempts.py`: updated line 3824+ negative cross-binding check to test `4-key` and raw `7-key` stored rows plus `canonical_request_payload` 6/7-key equivalence, and added Codex R6 `7 / 8 / 1,024`-ACK single-item drift, multi-item mix, raw `1,024`-ACK `k=1` outlier, and negative variant checks.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Normalization and HMAC verification complete in memory before transaction replay or rejection. |
| 2. Restore, rollback and migration rewind state | holds | Durable `send_attempts` rows persist in `brain.db` across restarts and restores. |
| 3. Old binaries, old data, version fences | fixed here | Pre-upgrade raw 4-key, 6-key, and 7-key batches (including `k=1` single-item differences up to 1,024 ACKs) remain compatible alongside `applied_refs` epoch canonicalization. |
| 4. Every path to the same invariant | fixed here | Both `submit_episode` and `record_outcome` share `_validate_read_acks` and `verify_request_hmac`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | `_match_k1_read_ack_outlier` streams `hmac.copy()` over a single contiguous `memoryview` buffer in `O(N)` item builds within the `1,024`-ACK limit. |
| 6. Authority, identity and scope | fixed here | Every converted/outlier handoff ACK is cross-checked against `resolve_send_attempt` for `principal_id`, `task_id`, `artifact_kind == "handoff"`, `artifact_id`, `revision_epoch`, `revision`, and `resource_digests`. |
| 7. Fail closed at limits and on the unknown | fixed here | Wrong `principal_id`, mutated `artifact_id`/`revision_epoch`, skill receipts labeled `"handoff"`, and `1,025`-ACK batches all fail closed. |
| 8. What actually left, and to whom | holds | Direct HMAC matching applies only to canonicalized requests; legacy converted entries undergo full send-attempt cross-checks. |
| 9. The world outside the daemon | not applicable | Wire normalization and HMAC verification boundary. |
| 10. Evidence and oracles | fixed here | `tests/application/test_kernel_send_attempts.py` exercises 6, 7, 8, and 1,024 ACKs across normalized single-ACK drift, arbitrary multi-mixes, raw uniform + `k=1` outliers, and negative twins. |
| 11. The document agrees with itself | holds | Matches `schemas/mcp-tools-v2.json` `maxItems: 1024` and default handoff `artifact_kind`. |

---

## 2. P1 (I9) — Both-Store Live Version Fences (`restore.py`) & Matrix / Frozen Binary Alignment

1. **Invariant.** Every database restore entrypoint must validate schema version limits of both the target live store and its sibling store before creating any staging directory.
2. **Sibling sweep.**
   - Updated `src/superbrain/storage/restore.py`:
     - `_check_live_store_fence` (line 426): removed `target >= 10` from the early exit (`if not os.path.lexists(root.store_db): return` only), validating `store_id` and rejecting `max_sv > target + 3` (e.g. live `store v14` when `target == 10`) with `ErrorCode.UNSUPPORTED_VERSION`; keeps `_max_ledger_hv` scans scoped to `target < 8`.
     - `check_store_restore_fences` (line 116): rejects `policy_schema > target - 3` for `target >= 13` (e.g. `policy v11` when `target == 13`) AND, when `target >= 13` and `os.path.lexists(root.policy_db)`, reads `root.policy_db` read-only to verify `store_id` (`INTEGRITY_FAILURE`) and `max(schema_version, min_reader_version) <= target - 3` (`UNSUPPORTED_VERSION`) even if called without opening `PolicyStore` first. Kept `restore.py` at 594 lines (`<= 600`).
   - Checked `src/superbrain/storage/_maintenance_adapter.py` (`_check_restore_fences`): calls `check_store_restore_fences` and `check_policy_restore_fences` after `_check_live_schema_ceilings`; inherits both-store checks cleanly.
   - Updated `docs/design/sp3-restore-and-crash-matrix.md` (§2): distinguishes current SP3 (`13/10`) enforcing both live DB ceilings across low-level APIs and CLI on `(14, 10)` and `(13, 11)` from frozen historical binaries (`bd4ef4b` `11/8`, `04e51fc` `12/9`), accurately recording that historical CLI `restore --offline` rejects all upgraded/mixed pairs in both directions while frozen low-level `restore_policy()` alone skips `_check_live_store_fence` when live policy equals `target`.
   - Strengthened `tests/storage/test_sp3_skill_restore.py`: added current-HEAD `(14, 10)` `restore_policy` and `(13, 11)` `PolicyStore.open` + direct `restore_store` fence tests (0 writes, identical `writer.lock`), plus expanded frozen `04e51fc` mixed-pair (`(13, 10)`, `(13, 9)`, `(12, 10)`) CLI probes across `serve`, `migrate`, and both `restore --kind store|policy` (`--preview` & `--approval-file`) with real TLS certs and monotonic 3-field `writer.lock`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Live fence checks execute read-only prior to creating any staging directory. |
| 2. Restore, rollback and migration rewind state | fixed here | Restoring either `store` or `policy` checks live sibling DB versions so incompatible upgraded pairs cannot stage partial rollback state. |
| 3. Old binaries, old data, version fences | fixed here | Current `(13, 10)` code rejects `(14, 10)` and `(13, 11)` in both directions; frozen `bd4ef4b`/`04e51fc` CLI and admission boundaries reject `(13, 10)` and mixed pairs cleanly. |
| 4. Every path to the same invariant | fixed here | Direct `restore_store(..., _FakePol10)` bypassing `PolicyStore.open` still rejects live `policy v11`; `restore_policy` directly rejects live `store v14`. |
| 5. Concurrency, shutdown and cutoffs | holds | All checks execute under held `WriterLease` with zero writes and byte-identical `writer.lock` on rejection. |
| 6. Authority, identity and scope | fixed here | Live sibling `policy.db` and `store.db` `store_id` mismatches fail closed with `ErrorCode.INTEGRITY_FAILURE`. |
| 7. Fail closed at limits and on the unknown | fixed here | Unsupported `max(schema_version, min_reader_version)` fails `ErrorCode.UNSUPPORTED_VERSION` at limit `+ 1` (`14` for policy `10`, `11` for store `13`). |
| 8. What actually left, and to whom | holds | Zero staging directories or approval consumptions occur when version fences fail. |
| 9. The world outside the daemon | fixed here | Subprocesses execute against extracted `git archive bd4ef4b src` and `04e51fc src` with valid TLS configs. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c1_c3_i6_i9_m2` and `test_r4_v12_r1_upgrade_to_v13_and_04e51fc_rejection_and_null_budget` verify both current HEAD `(14, 10)`/`(13, 11)` and frozen `04e51fc` CLI/API matrices. |
| 11. The document agrees with itself | fixed here | `docs/design/sp3-restore-and-crash-matrix.md` §2 accurately matches both current-HEAD and historical binary fence behavior. |

---

## 3. P2 (I10) — Closed-Fence Heading Recovery & `O(N)` `when_to_use` Prefix Scan (`_kernel_skills.py`)

1. **Invariant.** Legacy structural section recovery must accept every uniquely fence-balanced section split while running strictly linear in input size regardless of candidate heading density.
2. **Sibling sweep.**
   - Updated `src/superbrain/core/_kernel_skills.py` (`_filter_when_candidates`, `extract_sections_strict`):
     - Tracked `fence = _strip_single_fence_marker(line, fence)` in one `O(N)` pass from `idx = 1..n-1`, recording canonical section headers only when `idx >= 2 and fence is None` and failing `ErrorCode.REVISION_CONFLICT` whenever `fence is not None` at EOF. Since headings inside closed fences no longer enter `candidates`, valid legacy markdown containing `## Pitfalls` (or other headings) inside closed backtick, tilde, nested 4-backtick, or CRLF fences succeeds verbatim, while unclosed fences and cross-section fences masking real headers without duplicates fail `REVISION_CONFLICT`. (Note: as an information-theoretic property of `render_skill_md`, a cross-section fence closed immediately before a duplicate `## Pitfalls` produces identical markdown bytes to a single closed fence inside `procedure`; `sections_json` preserves the former verbatim, while raw recovery with `sections_json IS NULL` resolves the unique fence-balanced split cleanly.)
     - Removed the redundant post-DP section fence scan (every candidate split boundary already has `fence is None` between balanced sections).
     - Replaced the `"\n".join(lines[: idx - 1])` comprehension with `_filter_when_candidates`, scanning lines `0..max_w-1` at most once while tracking `first_nw` / `last_nw` offsets and breaking as soon as stripped length exceeds `MAX_SKILL_TITLE_CHARS` (`128`).
   - Checked `src/superbrain/storage/skills.py` (`_derive_strict_sections_json`) and `src/superbrain/application/skills.py` (`_prepare_skill_patch`): both delegate directly to `extract_sections_strict` without duplicating parsing logic.
   - Strengthened `tests/integration/test_sp3_skill_submission.py`: added backtick, tilde, nested 4-backtick, and CRLF closed-fence `## Pitfalls` recovery checks across `extract_sections_strict`, `create_and_activate_revision(sections=None)`, and `sections_json = NULL` partial patches; added `800`-heading `## When to Use` performance check (`< 0.05s`), whitespace-padded prefix test, and exact `128`-char vs `129`-char title boundary tests.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Pure deterministic markdown parsing runs before persistence. |
| 2. Restore, rollback and migration rewind state | fixed here | Legacy `sections_json IS NULL` rows containing closed code-fence headings remain cleanly patchable after restores/migrations. |
| 3. Old binaries, old data, version fences | fixed here | Restores legacy `extract_sections_strict` acceptance on valid `render_skill_md` outputs with fenced headings (`backtick`, `tilde`, `nested 4-backtick`, `CRLF`). |
| 4. Every path to the same invariant | fixed here | Verified via direct `extract_sections_strict`, `SkillStore.create_and_activate_revision(sections=None)`, and `submit_episode` legacy `skill_patch`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Single-pass `_filter_when_candidates` + single-pass fence scan + `O(N)` suffix DP eliminates all quadratic loops (`800` headings in `< 0.05s`). |
| 6. Authority, identity and scope | holds | Content privacy checks remain applied after section extraction. |
| 7. Fail closed at limits and on the unknown | fixed here | Exact `128`-char title prefix stays ambiguous (`REVISION_CONFLICT`), `129`-char prefix is cleanly ignored as a title split, and unclosed/crossed fences fail `REVISION_CONFLICT`. |
| 8. What actually left, and to whom | holds | Preserves verbatim `procedure`, `pitfalls`, `verification`, and `\r\n` bytes. |
| 9. The world outside the daemon | not applicable | In-memory markdown recovery. |
| 10. Evidence and oracles | fixed here | `test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` covers all 4 closed-fence variants, cross-section unclosed/crossed fences, `128`/`129`-char boundaries, whitespace padding, and `800`-heading performance. |
| 11. The document agrees with itself | holds | Matches `MAX_SKILL_TITLE_CHARS` (`128`) and `REVISION_CONFLICT` recovery specification. |

---

## 4. P2 (I9) — Distinct `READY` Swap Oracle & 3-Field `writer.lock` Monotonicity (`test_sp3_skill_restore.py`)

1. **Invariant.** Swap recovery verification must prove the published store directory matches the distinct approved staging tree (including `READY`) rather than the retired directory, and must assert monotonicity across every lock state counter.
2. **Sibling sweep.**
   - Updated `tests/storage/test_sp3_skill_restore.py`:
     - Extended `_read_lock_info` to return `(raw, best_seq, best_epoch, best_hwm)` and verified monotonic `(seq, writer_epoch, trust_generation_hwm)` (`>=`) across every `bd4ef4b` `open_runtime` / recovery / CLI probe and `04e51fc` CLI probe, plus a unit check confirming invalid CRC32 lock slots fail `_read_lock_info`.
     - Modified `staged_b / "store.restoring" / "brain.db"` (`meta` marker `('probe_stage_marker', 'staged_ready_v1')`) so `retired_store_b != expected_store_b`, included `READY` in both `expected_store_b` and `actual_store_b`, asserted `actual_store_b == expected_store_b` and `actual_store_b != retired_store_b`, asserted `(staged_b / "store" / "READY").is_file()`, and verified a repeated `open_runtime` keeps hashes identical and lock counters monotonic.
   - Checked `src/superbrain/storage/swap.py` and `writer.py`: production code already preserves `READY` during swap recovery and updates CRC-protected lock slots monotonically.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Distinguishes published `store.restoring` (`expected_store_b`) from retired `store.replaced-1` (`retired_store_b`) via distinct DB content + `READY` file inclusion. |
| 2. Restore, rollback and migration rewind state | fixed here | Checks all 3 lock fields (`seq`, `writer_epoch`, `trust_generation_hwm`) cannot rewind across single or repeated recovery runs. |
| 3. Old binaries, old data, version fences | holds | Verified on real frozen `bd4ef4b` and `04e51fc` subprocesses. |
| 4. Every path to the same invariant | holds | Covers `open_runtime` initial swap, repeated `open_runtime`, Case A abandoned stage, and CLI invocations. |
| 5. Concurrency, shutdown and cutoffs | holds | Corrupted CRC32 slot check validates `_read_lock_info` integrity enforcement. |
| 6. Authority, identity and scope | holds | `trust_generation_hwm` verified monotonic alongside `seq` and `writer_epoch`. |
| 7. Fail closed at limits and on the unknown | holds | Non-matching retired vs staged hashes or corrupted CRC bytes fail assertions immediately. |
| 8. What actually left, and to whom | holds | Only approved `READY` staging directory promotes into `store/`. |
| 9. The world outside the daemon | fixed here | Subprocess `bd4ef4b` rename executed under real Windows `MoveFileExW` file handles after cleanly closing SQLite setup connections. |
| 10. Evidence and oracles | fixed here | Case B (`staged_b`) in `test_codex_remediation_c1_c3_i6_i9_m2` plus `_r1_lock_triple` in `test_r4_v12_r1_upgrade_to_v13_and_04e51fc_rejection_and_null_budget`. |
| 11. The document agrees with itself | holds | Matches `docs/design/sp3-restore-and-crash-matrix.md` §2 contract. |

---

## 5. P3 (M1) — Cross-Python Base64 Syntax Parity (`_kernel_skills.py`, `test_mcp_v2_schema.py`)

1. **Invariant.** Wire schema validation and runtime normalizer decoding must accept and reject the exact same Base64 string grammar across every supported Python version (`>= 3.11`).
2. **Sibling sweep.**
   - Updated `src/superbrain/core/_kernel_skills.py` (`_STRICT_BASE64_RE`, `decode_skill_resource_bytes`): added `\A(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?\Z` check prior to `base64.b64decode(..., validate=True)`, ensuring Python 3.11 rejects `"YWJj="` and `"YWJj=="` identically to Python 3.14 and `schemas/mcp-tools-v2.json`.
   - Checked `schemas/mcp-tools-v2.json` (`SkillResourceInput`) and other Base64 decoders (`src/superbrain/core/`): `decode_skill_resource_bytes` is the single skill-resource Base64 decoder used by `SkillResourceInput.from_dict`.
   - Updated `tests/contract/test_mcp_v2_schema.py`: added `"YWJj="`, `"YWJj=="`, `"YWI=="`, `"YQ=a"`, `"YWJ=YWI="`, `"===="` negative cases across both `skill_draft` and `skill_patch`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Stateless input validation before dispatch. |
| 2. Restore, rollback and migration rewind state | not applicable | Input wire syntax check only. |
| 3. Old binaries, old data, version fences | holds | Valid padded and unpadded Base64 (`"YQ=="`, `"YWI="`, `"YWJj"`, `""`) remain accepted. |
| 4. Every path to the same invariant | fixed here | Enforced identically for `skill_draft.resources[*]` and `skill_patch.resources[*]` on Python 3.11 through 3.14. |
| 5. Concurrency, shutdown and cutoffs | holds | Anchored `fullmatch` regex without backtracking overhead. |
| 6. Authority, identity and scope | holds | Prevents decoder discrepancy between schema check and Python runtime. |
| 7. Fail closed at limits and on the unknown | fixed here | Rejects excess `=` after full 4-char blocks (`"YWJj="`, `"YWJj=="`), mid-string `=`, and `"===="` with `ErrorCode.INVALID_INPUT`. |
| 8. What actually left, and to whom | holds | Malformed Base64 payloads never reach CAS storage. |
| 9. The world outside the daemon | not applicable | Python stdlib `base64` version difference closed by explicit regex. |
| 10. Evidence and oracles | fixed here | `tests/contract/test_mcp_v2_schema.py::test_sp2_1_schema_and_normalizer_extensions` verifies all 6 padding/alphabet variants fail both `is_valid` and `normalize_call`. |
| 11. The document agrees with itself | holds | Regex matches `schemas/mcp-tools-v2.json` `$defs.SkillResourceInput` pattern verbatim. |

---

## 6. C1 Short-Circuit Ordering (`_policy_skills_snapshot.py`)

1. **Invariant.** String length bounds on untrusted metadata fields must execute in `O(1)` before scanning string contents.
2. **Sibling sweep.**
   - Updated `src/superbrain/storage/_policy_skills_snapshot.py` (line 113): reordered condition to `if len(ver_raw) > 18 or not ver_raw.isascii() or not ver_raw.isdigit():`.
   - Checked `src/superbrain/storage/schema.py` (`read_schema_info`): uses SQLite typed metadata checks; no unguarded long string scans before length limits.
   - Strengthened `tests/storage/test_sp3_skill_restore.py`: added 18-digit valid `"9" * 18` pass check alongside 19-digit, 4,301-digit, Unicode digit `"\u0661\u0662"`, and `"a" * 10000` `IDENTITY_MISMATCH` checks.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Metadata validation runs read-only before `_authority_tx()`. |
| 2. Restore, rollback and migration rewind state | holds | Valid 1..18-digit versions continue cleanly into `read_restore_epoch`. |
| 3. Old binaries, old data, version fences | holds | Schema versions 1..13 remain well within 18 digits. |
| 4. Every path to the same invariant | fixed here | All callers of `extract_live_store_snapshot_from_conn` share the `len(ver_raw) > 18` pre-check. |
| 5. Concurrency, shutdown and cutoffs | fixed here | `len(ver_raw) > 18` now genuinely short-circuits in `O(1)` before `.isascii()` or `.isdigit()` scans. |
| 6. Authority, identity and scope | holds | Invalid values return `ErrorCode.IDENTITY_MISMATCH` while holding the DR lock closed. |
| 7. Fail closed at limits and on the unknown | fixed here | Verified at `18` (valid), `19`, `4,301`, Unicode digits, and `10,000`-char non-digits. |
| 8. What actually left, and to whom | holds | Skill serving stays locked when metadata fails validation. |
| 9. The world outside the daemon | not applicable | SQLite `main.meta` string parsing. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c1_c3_i6_i9_m2` covers all 5 boundary inputs directly. |
| 11. The document agrees with itself | holds | Matches C1 `IDENTITY_MISMATCH` and `O(1)` short-circuit specification. |

---

## 7. Observed RED -> GREEN & Isolated Code Mutation Check Receipts

### 7.1 Original RED (observed on Round 7 tests BEFORE Round 7 `src/` / `docs/` edits)

1. **I10 (`task-1741`):** `tests/integration/test_sp3_skill_submission.py:2361` — `BrainError: revision_conflict` when `## Pitfalls` sat inside a closed code fence.
2. **I8 (`task-1762`):** `tests/application/test_kernel_send_attempts.py:4410` — `AssertionError: (1023, 'multi_mix', 'submit_episode')` (`verify_request_hmac(...)` returned `False`).
3. **I9 (`task-1768`):** `tests/storage/test_sp3_skill_restore.py:2324` — `Failed: DID NOT RAISE BrainError` on `restore_policy` against live `(14, 10)` store.
4. *(M1 Python 3.11 parity verified on host Python 3.14.3 + enforced explicitly via `_STRICT_BASE64_RE` for Python 3.11+ compatibility and confirmed via Mutant 5 below.)*

### 7.2 Observed GREEN & Static Checks (after all fixes and restorations)

- `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb-r7-fixer" tests/architecture/test_remediation_i2_os01.py tests/storage/test_remediation_i2_os01.py tests/architecture/test_imports.py tests/contract/test_mcp_v2_schema.py tests/application/test_kernel_send_attempts.py tests/integration/test_sp3_skill_usage.py tests/integration/test_sp3_skill_submission.py tests/storage/test_sp3_skill_restore.py tests/integration/test_sp3_skill_delivery.py` -> **`81 passed in 133.39s (0:02:13)`**.
- `uv run ruff check src/ tests/` -> **`All checks passed!`**.
- `uv run mypy src/` -> **`Success: no issues found in 300 source files`**.
- `uv run lint-imports` -> **`Contracts: 2 kept, 0 broken.`**.
- Line-count check (`src/**/*.py <= 600` lines) -> **`OVER600: []`** (`src/superbrain/storage/restore.py` = 594 lines).

### 7.3 Isolated Behavioral Code Mutation Check Receipts (one at a time, each restored & re-verified PASS)

1. **Mutant 1 (`I8` `wire.py` canonicalization):** Removed `item.pop("artifact_kind", None)` in `_validate_read_acks` -> `test_i8_mixed_handoff_and_skill_read_ack_batches_and_tamper_twins` **FAILED** at line 4428 (`AssertionError: (1023, 'multi_mix', 'submit_episode')`) -> restored -> **PASSED** (`1 passed in 11.84s`).
2. **Mutant 2 (`I8` `idempotency.py` `k=1` outlier scan):** Disabled `combo_product > 1024` outlier pass in `_verify_legacy_read_ack_hmac` -> `test_i8_mixed_handoff_and_skill_read_ack_batches_and_tamper_twins` **FAILED** at line 4484 (`AssertionError: 7with1_6`) -> restored -> **PASSED** (`1 passed in 12.52s`).
3. **Mutant 3 (`I9` `restore.py` live cross-store fence):** Restored `target >= 10` early return in `_check_live_store_fence` -> `test_codex_remediation_c1_c3_i6_i9_m2` **FAILED** at line 2325 (`Failed: DID NOT RAISE BrainError`) -> restored -> **PASSED** (`1 passed in 19.42s`).
4. **Mutant 4 (`I10` `_kernel_skills.py` fenced-heading scan):** Removed `fence is None` guard on header candidate collection in `extract_sections_strict` -> `test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` **FAILED** at line 2316 (`assert res_nd_ambig["ok"] is False`) -> restored -> **PASSED** (`1 passed in 6.28s`).
5. **Mutant 5 (`M1` `_kernel_skills.py` Base64 regex parity):** Bypassed `_STRICT_BASE64_RE.fullmatch` using `validate=False` in `decode_skill_resource_bytes` -> `test_sp2_1_schema_and_normalizer_extensions` **FAILED** at line 1750 (`Failed: DID NOT RAISE BrainError` on `"YWJj="`) -> restored -> **PASSED** (included in final `81 passed`).
