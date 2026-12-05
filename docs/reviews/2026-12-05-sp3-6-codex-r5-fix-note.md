# SP3-6 Codex Round 5 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` for independent review on branch `execute_sprint_3_plan` (on top of `d03c24e`).

---

## 1. P1 + P2 (I10) — Cross-Section Fence Isolation, Ambiguous `## When to Use`, `O(N)` Saturated DP & Strict Storage Derivation

1. **Invariant.** Legacy structural section recovery must fail closed whenever any ordering of canonical headings produces zero or more than one valid split, without allowing unclosed fences in one section to conceal headers in later sections or exceed linear parsing complexity.
2. **Sibling sweep.**
   - Updated `src/superbrain/core/_kernel_skills.py` (`extract_sections_strict`, `_build_stage_suffix`, `_step_stage_dp`):
     - Removed cross-section fence tracking from candidate header scanning so lines matching canonical section headers preceded by a blank line are always recorded unconditionally.
     - Included all valid `## When to Use` candidates whose preceding title prefix fits within `MAX_SKILL_TITLE_CHARS`, rejecting ambiguous title/when-to-use splits with `ErrorCode.REVISION_CONFLICT`.
     - Replaced the nested 4-loop split search with linear `next_nz` body-presence precomputation and saturated `{0, 1, 2}` backward suffix dynamic programming (`O(N)` time/space, fast-failing in `< 0.2s` even on 50+ repeated headings per section).
     - Preserved per-section fence balance checks on the uniquely selected split ranges so unclosed fences inside any single section still fail closed with `ErrorCode.REVISION_CONFLICT`.
   - Updated `src/superbrain/storage/skills.py` (`_derive_strict_sections_json` used by both `create_and_activate_revision` and `tx_create_revision`): attempts `extract_sections_strict(...)` when `sections is None` and persists `sections_json = None` upon `BrainError(ErrorCode.REVISION_CONFLICT)` instead of calling lossy `extract_sections`.
   - Checked `src/superbrain/application/skills.py` (`_prepare_skill_patch`): already delegates legacy `parent.sections is None` recovery to `extract_sections_strict` unless all 5 content fields are explicitly supplied.
   - Checked `src/superbrain/core/_kernel_skills.py::extract_sections`: retains backward-compatible best-effort behavior solely for non-authoritative callers; authoritative storage and patch paths no longer invoke it.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Strict section parsing runs in memory before transaction staging or commit. |
| 2. Restore, rollback and migration rewind state | fixed here | Stored revisions created from ambiguous raw markdown now store `sections_json = None` rather than a lossy fallback guess. |
| 3. Old binaries, old data, version fences | fixed here | Legacy `sections_json IS NULL` rows fail `REVISION_CONFLICT` on cross-section fences or ambiguous `## When to Use` splits unless all 5 content fields are supplied. |
| 4. Every path to the same invariant | fixed here | Both `create_and_activate_revision`, `tx_create_revision`, and `_prepare_skill_patch` share the same strict extraction boundary. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Replaced worst-case quartic header enumeration with strict `O(N)` suffix DP (`50` repeated headers per section completes in `< 0.2s`). |
| 6. Authority, identity and scope | holds | Privacy checks still execute on all resolved normalized sections before persistence. |
| 7. Fail closed at limits and on the unknown | fixed here | Cross-section fences, unclosed single-section fences, empty titles, missing headers, and ambiguous splits all fail closed (`REVISION_CONFLICT` on patch, `None` on raw storage). |
| 8. What actually left, and to whom | holds | Prevents silent section truncation or misattribution during partial patches. |
| 9. The world outside the daemon | not applicable | Pure in-memory markdown parsing and DB row serialization. |
| 10. Evidence and oracles | fixed here | `tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` checks backtick & tilde cross-section fences, ambiguous `## When to Use`, `create_and_activate_revision(sections=None)` storing `None`, and 50x repeated headers `< 0.2s`. |
| 11. The document agrees with itself | holds | Matches lossless partial patch and fail-closed recovery semantics. |

---

## 2. P1 (I8) — Bidirectional Mixed-Era `read_acks` Verification (`("strip_kind", "add_kind")`)

1. **Invariant.** Request HMAC compatibility verification must cover every ordered combination of historical acknowledgement payload encodings across mixed-era batches up to the full batch limit while verifying every modified entry against durable send records.
2. **Sibling sweep.**
   - Updated `src/superbrain/application/idempotency.py` (`_verify_legacy_read_ack_hmac`): added `("strip_kind", "add_kind")` to `group_specs` so all 8 non-identity `(has_kind, no_kind)` era combinations evaluate in `O(N)` time up to the 1,024-ACK bound (complementing `itertools.product` for batches with `math.prod <= 1024`).
   - Checked `src/superbrain/application/dispatch.py`, `src/superbrain/application/_handoff_prepare.py`, `prepare_task`, and `get_artifact`: `submit_episode` and `record_outcome` (including `applied_refs`) share `verify_request_hmac`; the other two endpoints do not carry `read_acks`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Verification runs read-only before replay or conflict handling. |
| 2. Restore, rollback and migration rewind state | holds | Durable send-attempt commitments persist in `brain.db` across restarts and restores. |
| 3. Old binaries, old data, version fences | fixed here | Bidirectional cross-era batches (`has_kind` downgraded to 6-key + `no_kind` upgraded to 7-key) replay cleanly at both `8` (`7+1`) and `1,024` (`1023+1`) ACKs. |
| 4. Every path to the same invariant | fixed here | Verified across `submit_episode`, `record_outcome`, and legacy `applied_refs` normalization. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Evaluating 8 `O(N)` group transforms remains linear across the full `1,024`-ACK schema limit. |
| 6. Authority, identity and scope | holds | Every modified or augmented handoff entry validates `principal_id`, `task_id`, `artifact_kind == "handoff"`, `artifact_id`, `revision_epoch`, `revision`, and `resource_digests` against `resolve_send_attempt`. |
| 7. Fail closed at limits and on the unknown | fixed here | Negative variant twins (substituted `principal_id`, mutated `revision_epoch`, non-handoff receipt) still fail `False` in bidirectional mode. |
| 8. What actually left, and to whom | holds | Unmodified non-handoff ACKs stay under strict direct HMAC verification. |
| 9. The world outside the daemon | not applicable | Request signature verification boundary. |
| 10. Evidence and oracles | fixed here | `tests/application/test_kernel_send_attempts.py::test_i8_mixed_handoff_and_skill_read_ack_batches_and_tamper_twins` asserts bidirectional swaps and negative twins at `7+1` (`8`) and `1023+1` (`1,024`) ACKs. |
| 11. The document agrees with itself | holds | Matches `schemas/mcp-tools-v2.json` `maxItems: 1024` on `read_acks`. |

---

## 3. P2 (I9) — Frozen `04e51fc` `(12, 9)` Backup Probes & `bd4ef4b` `READY` Swap Tree Verification

1. **Invariant.** Forward compatibility and crash-swap recovery probes must demonstrate via genuine predecessor-format backups, mixed schema pairs, and full pre/post recursive file digests that every older entrypoint enforces its version fence before altering target state and promotes `READY`-staged directories intact.
2. **Sibling sweep.**
   - Strengthened `tests/storage/test_sp3_skill_restore.py`:
     - In `test_codex_remediation_c1_c3_i6_i9_m2` (`bd4ef4b` `staged_b` `READY` probe): captured pre-run recursive SHA-256 digests of `store.restoring/` (excluding `READY`) and all non-`store.restoring` tree files (excluding `writer.lock`), pre-run `_read_lock_info`, and asserted 1:1 file set and digest equality of published `store/` plus untouched `policy/`/`cas/`/`backups/`/`store.replaced-1/` and monotonic CRC32 lock epoch afterward.
     - In `test_r4_v12_r1_upgrade_to_v13_and_04e51fc_rejection_and_null_budget`: captured genuine `04e51fc`-compatible `(12, 9)` backups (`s_bkp_12`, `p_bkp_9`) on `r1_root` prior to `migrate_offline`, upgraded `r1_root` to `(13, 10)`, and verified frozen `04e51fc` rejects `restore_store(..., s_bkp_12)`, `restore_policy(..., p_bkp_9)`, `open_runtime`, and CLI `restore --preview` / `restore --approval-file` against upgraded `(13, 10)` `r1_up_probe` and mixed pairs `r1_m13_9` & `r1_m12_10` with `UNSUPPORTED_VERSION` and zero DB/CAS mutations; also expanded `cur_m13_9` and `cur_m12_10` mixed-pair coverage across low-level APIs (`Store.open`/`PolicyStore.open`/`migrate_database`/`restore_*`), `open_runtime`, and CLI (`serve`, `migrate`, `restore --preview`).
   - Checked `src/superbrain/storage/` and `docs/design/sp3-restore-and-crash-matrix.md`: no production code or doc gaps found; version fences and interrupted-swap semantics match observed behavior.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Full pre/post recursive tree digest check verifies `bd4ef4b` promotes every non-`READY` file in `store.restoring/` into `store/` atomically before hitting `UNSUPPORTED_VERSION`. |
| 2. Restore, rollback and migration rewind state | fixed here | Genuine `(12, 9)` backups (`s_bkp_12`, `p_bkp_9`) fail `UNSUPPORTED_VERSION` on `04e51fc` against live `(13, 10)` and mixed pairs `(13, 9)` / `(12, 10)` due to the live DB fence, never backup incompatibility. |
| 3. Old binaries, old data, version fences | fixed here | Both frozen `bd4ef4b` (`(11, 8)`) and frozen `04e51fc` (`(12, 9)`) fail closed across low-level APIs, pair admission, runtime open, and CLI commands on full and mixed upgraded roots. |
| 4. Every path to the same invariant | fixed here | Covers low-level `Store.open`, `PolicyStore.open`, `migrate_database`, `restore_store`, `restore_policy`, `admit_existing_pair`, `open_runtime`, and CLI `serve`/`migrate`/`restore --preview`/`restore --approval-file`. |
| 5. Concurrency, shutdown and cutoffs | holds | `writer.lock` CRC32 slot invariants verified before and after probes (`ep_b2_after >= ep_b2_before`). |
| 6. Authority, identity and scope | holds | Refusal fires at schema-version fences before domain reads or approval consumption. |
| 7. Fail closed at limits and on the unknown | fixed here | Mixed `(13, 9)` and `(12, 10)` pairs fail `UNSUPPORTED_VERSION` across every pair-level and targeted maintenance command. |
| 8. What actually left, and to whom | holds | Zero unguarded reads or writes on unsupported versions. |
| 9. The world outside the daemon | fixed here | Subprocesses execute against extracted `git archive` snapshots (`bd4ef4b` and `04e51fc`). |
| 10. Evidence and oracles | fixed here | Full recursive SHA-256 tree equality asserted on `staged_b` and all `cur_*` / `r1_*` CLI/restore targets. |
| 11. The document agrees with itself | holds | Matches `docs/design/sp3-restore-and-crash-matrix.md` §2 and R7 (`store v13` / `policy v10`). |

---

## 4. P2 (C1) — Bounded Integer Parsing for `main.meta.schema_version` (`> 18` Digits / `ValueError`)

1. **Invariant.** Metadata integer decoding on untrusted or corrupted database connections must enforce explicit length bounds and convert parsing errors into domain `IDENTITY_MISMATCH` errors rather than propagating uncaught runtime exceptions.
2. **Sibling sweep.**
   - Updated `src/superbrain/storage/_policy_skills_snapshot.py` (`extract_live_store_snapshot_from_conn`): added `len(ver_raw) > 18` guard alongside `.isascii()`/`.isdigit()` and wrapped `int(ver_raw)` in `try ... except ValueError` raising `BrainError(ErrorCode.IDENTITY_MISMATCH, "store missing valid schema_version")`.
   - Checked `src/superbrain/storage/schema.py` (`read_schema_info`) and `src/superbrain/storage/_restore_epoch.py` (`read_restore_epoch`): `read_schema_info` uses `_parse_version` / JSON schema checks with explicit `BrainError(INTEGRITY_FAILURE)` handling; no uncaught `int(str)` conversion exceeds `sys.set_int_max_str_digits`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Snapshot metadata validation occurs read-only prior to authority transaction mutations. |
| 2. Restore, rollback and migration rewind state | holds | `schema_version` length and range checks remain consistent across restored DBs. |
| 3. Old binaries, old data, version fences | holds | Valid versions (`1`–`999999999999999999`) remain unaffected; non-schema or overlong values fail `IDENTITY_MISMATCH`. |
| 4. Every path to the same invariant | fixed here | All `extract_live_store_snapshot_from_conn` callers (`read_live_store_snapshot_details`, `hold_live_store_snapshot_lock`, `reconcile_skill_blocks`) share the guard. |
| 5. Concurrency, shutdown and cutoffs | holds | `len(ver_raw) > 18` short-circuits in `O(1)` without scanning 4,300+ digit strings during integer conversion. |
| 6. Authority, identity and scope | fixed here | Overlong `4301`-digit `schema_version` in `main.meta` fails cleanly with `ErrorCode.IDENTITY_MISMATCH` instead of crashing with `ValueError`. |
| 7. Fail closed at limits and on the unknown | fixed here | Overlong numeric strings fail closed with `IDENTITY_MISMATCH` while holding the DR lock closed. |
| 8. What actually left, and to whom | holds | Skill serving remains blocked when `main.meta.schema_version` is malformed or overlong. |
| 9. The world outside the daemon | not applicable | SQLite `meta` table string validation. |
| 10. Evidence and oracles | fixed here | `tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2` probes `"9" * 4301` in `main.meta` and asserts `BrainError(ErrorCode.IDENTITY_MISMATCH)`. |
| 11. The document agrees with itself | holds | Consistent with `IDENTITY_MISMATCH` contract on invalid live store identity/metadata. |

---

## 5. P3 (M1) — Base64 Trailing Newline Rejection in `schemas/mcp-tools-v2.json`

1. **Invariant.** Schema string-format patterns anchored with `$` must reject embedded or trailing newline characters (`\n`, `\r`) identically to programmatic validators.
2. **Sibling sweep.**
   - Updated `schemas/mcp-tools-v2.json` (`SkillResourceInput.allOf[0].then.properties.content`): added `"not": {"pattern": "[^A-Za-z0-9+/=]"}` alongside the Base64 regex so trailing `\n` / `\r` / `\r\n` no longer pass JSON Schema `$` matching.
   - Checked other `pattern` properties in `schemas/mcp-tools-v2.json`: other `pattern` entries already use character classes or are paired with Python normalizer checks (`require_opaque_id`, `validate_skill_resource`), and `SkillResourceInput` Base64 content now enforces strict Base64 alphabet parity across both JSON Schema and `normalize_call`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Stateless schema validation before dispatch. |
| 2. Restore, rollback and migration rewind state | not applicable | Input validation schema only. |
| 3. Old binaries, old data, version fences | holds | Schema `2.0` external valid Base64 payloads (`"YQ=="`, `"YWI="`, `"YWJj"`, `""`) remain accepted. |
| 4. Every path to the same invariant | fixed here | Applies uniformly across `skill_draft.resources[*]` and `skill_patch.resources[*]` via `$defs.SkillResourceInput`. |
| 5. Concurrency, shutdown and cutoffs | holds | Linear regex negation with no backtracking blowup. |
| 6. Authority, identity and scope | holds | Schema contract aligns with `normalize_call` Base64 validation. |
| 7. Fail closed at limits and on the unknown | fixed here | Rejects trailing `"\n"`, `"\r"`, `"\r\n"`, and invalid padding (`"YQ="`) at schema validation time. |
| 8. What actually left, and to whom | holds | Malformed Base64 strings never reach storage handlers. |
| 9. The world outside the daemon | not applicable | MCP JSON Schema validator boundary. |
| 10. Evidence and oracles | fixed here | `tests/contract/test_mcp_v2_schema.py::test_sp2_1_schema_and_normalizer_extensions` verifies `"YQ==\n"`, `"YQ==\r"`, `"YQ==\r\n"`, `"YQ="` fail and `"YQ=="`, `"YWI="`, `"YWJj"`, `""` pass across both `skill_draft` and `skill_patch`. |
| 11. The document agrees with itself | holds | Schema validation and Python normalizer agree on strict Base64 syntax. |

---

## 6. Important (I7) — Previously Verified `c20c37a` Legacy Provenance Oracle

- Confirmed clean and unchanged from `d03c24e`: `tests/integration/test_sp3_skill_usage.py::test_i7_authentic_c20c37a_legacy_shape_and_overwrites` and `test_i7_two_outcomes_same_delivery_immutable_checkout_provenance` pass cleanly with no production gaps remaining.

---

## 7. Observed RED -> GREEN & Isolated Code Mutation Check Receipts

### 7.1 Original RED (observed on Round 6 tests BEFORE any `src/` or `schemas/` edits)

Command:
`uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb-r6-fixer" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences" "tests/application/test_kernel_send_attempts.py::test_i8_mixed_handoff_and_skill_read_ack_batches_and_tamper_twins" "tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2" tests/contract/test_mcp_v2_schema.py`

1. **I10 RED:** `tests/integration/test_sp3_skill_submission.py:2301` — `assert res_cf_ambig["ok"] is False` (`AssertionError: assert True is False` when cross-section fence hid real `## Pitfalls`).
2. **I8 RED:** `tests/application/test_kernel_send_attempts.py:4311` — `AssertionError: (7, 'submit_episode')` (`verify_request_hmac(...) is False` on bidirectional `("strip_kind", "add_kind")`).
3. **C1 RED:** `tests/storage/test_sp3_skill_restore.py:1381` — `ValueError: Exceeds the limit (4300 digits) for integer string conversion: value has 4301 digits` in `extract_live_store_snapshot_from_conn`.
4. **M1 RED:** `tests/contract/test_mcp_v2_schema.py:1743` — `AssertionError: ('skill_draft', {'name': 'refs/raw.bin', 'encoding': 'base64', 'content': 'YQ==\n'})` (`is_valid` returned `True`).

### 7.2 Observed GREEN & Static Checks (after all fixes & `I9` test enhancements)

- `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb-r6-fixer" tests/architecture/test_remediation_i2_os01.py tests/storage/test_remediation_i2_os01.py tests/architecture/test_imports.py tests/contract/test_mcp_v2_schema.py tests/application/test_kernel_send_attempts.py tests/integration/test_sp3_skill_usage.py tests/integration/test_sp3_skill_submission.py tests/storage/test_sp3_skill_restore.py tests/integration/test_sp3_skill_delivery.py` -> **`81 passed in 108.11s (0:01:48)`**.
- `uv run ruff check src/ tests/` -> **`All checks passed!`**.
- `uv run mypy src/` -> **`Success: no issues found in 300 source files`**.
- Line-count check (`src/**/*.py <= 600` lines) -> **`OVER600: []`**.

### 7.3 Isolated Behavioral Code Mutation Check Receipts (one at a time, each restored & re-verified PASS)

1. **Mutant 1 (`I10` cross-section fence):** Re-enabled `_strip_single_fence_marker` header skipping inside `extract_sections_strict` (`src/superbrain/core/_kernel_skills.py`) -> ran `test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` -> **FAILED** at `tests/integration/test_sp3_skill_submission.py:2302` (`AssertionError: assert True is False`) -> restored immediately -> **PASSED** (`1 passed in 5.47s`).
2. **Mutant 2 (`I8` bidirectional swap):** Removed `("strip_kind", "add_kind"),` from `group_specs` (`src/superbrain/application/idempotency.py`) -> ran `test_i8_mixed_handoff_and_skill_read_ack_batches_and_tamper_twins` -> **FAILED** at `tests/application/test_kernel_send_attempts.py:4311` (`AssertionError: (7, 'submit_episode')`) -> restored immediately -> **PASSED** (`1 passed in 2.96s`).
3. **Mutant 3 (`C1` overlong `schema_version`):** Removed `or len(ver_raw) > 18` and `try ... except ValueError` in `extract_live_store_snapshot_from_conn` (`src/superbrain/storage/_policy_skills_snapshot.py`) -> ran `test_codex_remediation_c1_c3_i6_i9_m2` -> **FAILED** at `tests/storage/test_sp3_skill_restore.py:1381` (`ValueError: Exceeds the limit (4300 digits)`) -> restored immediately -> **PASSED** (`1 passed in 18.16s`).
4. **Mutant 4 (`M1` Base64 trailing newline):** Removed `"not": {"pattern": "[^A-Za-z0-9+/=]"}` from `schemas/mcp-tools-v2.json` -> ran `test_sp2_1_schema_and_normalizer_extensions` -> **FAILED** at `tests/contract/test_mcp_v2_schema.py:1743` (`AssertionError: ('skill_draft', {'name': 'refs/raw.bin', 'encoding': 'base64', 'content': 'YQ==\n'})`) -> restored immediately -> **PASSED** (`1 passed in 0.28s`).
