# SP3-6 Codex Round 4 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` for independent review on branch `execute_sprint_3_plan`.

---

## 1. Critical #1 (C1) — DB-Derived Metadata, Unconditional Reparse/Junction Guards & Mid-Tx Writer Lock Proof

1. **Invariant.** Disaster-recovery unlock must derive schema version, epoch, and snapshot identity exclusively from the verified non-aliased canonical database and retain its write lock until the authority transaction commits.
2. **Sibling sweep.**
   - Updated `src/superbrain/storage/_policy_skills_snapshot.py` and `src/superbrain/storage/_policy_skills.py`:
     - Removed `explicit_ver` and all inspection of caller `store.schema_version` across `resolve_canonical_live_store_db`, `extract_live_store_snapshot_from_conn`, `read_live_store_snapshot_details`, and `PolicySkillMixin.reconcile_skill_blocks`; `extract_live_store_snapshot_from_conn` reads `schema_version` strictly from `main.meta` (requiring positive ASCII integer, else `ErrorCode.IDENTITY_MISMATCH`) and resolves `restore_epoch` strictly from canonical `expected_root` (`self._root`).
     - Extracted `_has_symlink_or_reparse_chain(db_path)` checking `os.path.islink` and `getattr(os.lstat(p), "st_file_attributes", 0) & _REPARSE_POINT` across `(db_path, db_path.parent, db_path.parent.parent)` **unconditionally** (no `os.name`, no `norm_cand != norm_exp` skip) inside `_strict_canonical_db_match` (both `candidate` and `expected`), `resolve_canonical_live_store_db` (`expected_store_db is None` path), and `hold_live_store_snapshot_lock` (both `canon_db` and resolved `real_db`).
   - Checked `src/superbrain/storage/restore.py` (`check_store_restore_fences`, `_check_live_store_fence`) and `src/superbrain/storage/store.py` (`reconcile_policy`): both read schema version directly from DB `meta` via `read_schema_info` and canonical `DataRoot`.
   - Checked `src/superbrain/storage/_policy_accounting.py`: no external store object or caller schema version argument.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Authority revocations, quarantines, lock unlock, and `policy_revision` commit atomically inside `_authority_tx()`. |
| 2. Restore, rollback and migration rewind state | holds | `restore_epoch` is read strictly from canonical `self._root` gated by `main.meta` `schema_version`. |
| 3. Old binaries, old data, version fences | fixed here | Spoofed `store.schema_version = 4` on an object cannot downgrade `read_restore_epoch` validation on a v13 store. |
| 4. Every path to the same invariant | fixed here | `Store`, `Path`, and `Connection` callers all resolve to canonical `canon_db` and read `main.meta` unconditionally. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Mid-tx writer race hook between Phase 2 read and `policy.db` commit confirms second SQLite writer hits `OperationalError` (`locked`) while DR unlock succeeds cleanly. |
| 6. Authority, identity and scope | fixed here | Missing/non-numeric `main.meta` `schema_version` fails `IDENTITY_MISMATCH`; missing `restore_epoch.json` on v13 fails `INTEGRITY_FAILURE`. |
| 7. Fail closed at limits and on the unknown | fixed here | Directory symlinks and Windows junctions fail `IDENTITY_MISMATCH` even when candidate path spelling matches expected spelling. |
| 8. What actually left, and to whom | holds | Skill serving stays locked whenever canonical validation or snapshot verification fails. |
| 9. The world outside the daemon | fixed here | Tested with a real directory junction (`mklink /J` / directory symlink) and external concurrent SQLite writer connection. |
| 10. Evidence and oracles | fixed here | `tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2` proves spoofed `schema_version=4`, same-spelling junction rejection, and mid-tx concurrent writer lock enforcement. |
| 11. The document agrees with itself | holds | Matches `docs/design/sp3-restore-and-crash-matrix.md` §1 R6 atomic DR reconcile contract. |

---

## 2. Important #1 (I8) — Scaled Mixed Handoff & Skill `read_acks` Replay (Up to 1,024 ACKs)

1. **Invariant.** Legacy idempotency signature compatibility must support every valid whole-batch and cross-era transformation across the full allowed batch bound while verifying every converted or augmented acknowledgement against durable send records.
2. **Sibling sweep.**
   - Updated `src/superbrain/application/idempotency.py` (`_verify_legacy_read_ack_hmac`):
     - Classifies each ACK into `"fixed"` (`artifact_digest` present or non-`"handoff"` `"artifact_kind"`), `"has_kind"` (`artifact_kind == "handoff"`), or `"no_kind"` (omits `"artifact_kind"`, carries `"artifact_id"` and `"revision_epoch"`).
     - Fixed `strip_kind_all` so `no_kind` items remain untouched `orig` instead of wrongly transforming `no_kind` items.
     - Generates all 7 `O(N)` whole-batch and cross-era 2-class group transforms (`strip_kind_all`, `add_kind_all`, `strip_legacy_all`, and all 4 `(has_kind, no_kind)` era combinations up to 1,024 ACKs), plus exact `itertools.product` whenever `math.prod(len(opts)) <= 1024`.
     - Records every modified/augmented element in `converted_indices` and checks `resolve_send_attempt(receipt_id)` (`attempt.artifact_kind == "handoff"`, `principal_id`, `task_id`, `artifact_id`, `revision_epoch`, `revision`, exact `resource_digests`).
   - Checked `src/superbrain/application/dispatch.py` and `src/superbrain/application/_handoff_prepare.py`: both `submit_episode` and `record_outcome` call `verify_request_hmac` with `principal_id` and `resolve_send_attempt`.
   - Checked `prepare_task` and `get_artifact`: neither accepts `read_acks`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Verification runs read-only before replay or conflict rejection. |
| 2. Restore, rollback and migration rewind state | holds | Send attempt records persist in `brain.db` across restarts/restores. |
| 3. Old binaries, old data, version fences | fixed here | Cross-era batches mixing 4-key, 6-key, and 7-key handoff ACKs with skill ACKs replay cleanly up to schema bound `1,024`. |
| 4. Every path to the same invariant | fixed here | Covers `submit_episode` and `record_outcome` (including legacy `applied_refs` normalization). |
| 5. Concurrency, shutdown and cutoffs | fixed here | `math.prod <= 1024` bounds Cartesian expansion while `O(N)` group transforms stay linear up to `1,024` ACKs. |
| 6. Authority, identity and scope | fixed here | Every converted/augmented handoff ACK verifies `principal_id == attempt.principal_id` and `attempt.artifact_kind == "handoff"`. |
| 7. Fail closed at limits and on the unknown | fixed here | Wrong `principal_id`, wrong `artifact_id`, wrong `revision_epoch`, or skill receipt presented as handoff returns `False`. |
| 8. What actually left, and to whom | holds | Preserves non-handoff ACKs under strict HMAC binding. |
| 9. The world outside the daemon | not applicable | Request HMAC verification boundary. |
| 10. Evidence and oracles | fixed here | `tests/application/test_kernel_send_attempts.py::test_i8_mixed_handoff_and_skill_read_ack_batches_and_tamper_twins` tests 5, 6, and 1,023 handoffs + 1 skill ACK (1,024 total), cross-era 2-class 6-handoff mix, and all negative twins. |
| 11. The document agrees with itself | holds | Matches `schemas/mcp-tools-v2.json` `maxItems: 1024` on `read_acks`. |

---

## 3. Important #2 (I10) — Verbatim Legacy Body Bytes & Strict Ambiguity Rejection

1. **Invariant.** Partial skill edits must preserve every omitted section byte-for-byte or fail closed when legacy rendered text admits more than one valid structural split.
2. **Sibling sweep.**
   - Updated `src/superbrain/core/_kernel_skills.py`:
     - Updated `extract_sections` to split solely on `"\n"` (`raw_lines`) without stripping `"\r"` from section body lines, preserving embedded `\r\n` bytes verbatim.
     - Added `extract_sections_strict(md_text)`: enforces exact `render_skill_md` top alignment (`# title`, `""`, `## When to Use`), fails closed `ErrorCode.REVISION_CONFLICT` if any code fence remains unclosed at EOF, enumerates all valid ordered 4/5-section boundary tuples with non-empty bodies preceded by `""`, and raises `ErrorCode.REVISION_CONFLICT` whenever `len(valid_splits) != 1`.
   - Updated `src/superbrain/application/skills.py` (`SkillService._prepare_skill_patch`): uses `parent.sections` when non-`None`; for legacy `parent.sections is None` rows, skips parsing only if all 5 content fields (`when_to_use`, `procedure`, `pitfalls`, `verification`, `harness_notes`) are explicitly provided, otherwise calls `extract_sections_strict`.
   - Checked `src/superbrain/storage/_skill_ops.py` and `src/superbrain/storage/skills.py`: all current revision creation paths write canonical `sections_json`, so legacy strict parsing triggers strictly for pre-v13 rows.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Strict parsing runs in memory before transaction staging/commit. |
| 2. Restore, rollback and migration rewind state | fixed here | Legacy `sections_json IS NULL` rows remain patchable unambiguously or via full replacement, never silently corrupted. |
| 3. Old binaries, old data, version fences | fixed here | Preserves verbatim `\r\n` bytes in unambiguous legacy 4-section rows and rejects ambiguous splits cleanly. |
| 4. Every path to the same invariant | fixed here | Current revisions use lossless `parent.sections`; legacy `NULL` revisions require unambiguous split or full 5-field patch. |
| 5. Concurrency, shutdown and cutoffs | holds | Pure deterministic parsing with no shared mutable state. |
| 6. Authority, identity and scope | holds | Content privacy checks still apply to all normalized sections after resolution. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing headers, unclosed code fences, unfenced duplicate headings, and `## Harness Notes` boundary ambiguity all fail `REVISION_CONFLICT`. |
| 8. What actually left, and to whom | holds | Zero silent data shifts between `when_to_use`, `procedure`, `verification`, and `harness_notes`. |
| 9. The world outside the daemon | not applicable | Skill Markdown parsing and patch construction. |
| 10. Evidence and oracles | fixed here | `tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` checks current verbatim preservation (`\r\n`, unfenced headings, unclosed fence), legacy `\r\n` byte identity, `REVISION_CONFLICT` on ambiguous legacy markdown, and full replacement patch success. |
| 11. The document agrees with itself | holds | Aligns with lossless partial patch and fail-closed recovery semantics. |

---

## 4. Important #3 (I7) — Authentic Historical `c20c37a` Legacy Provenance Oracle

1. **Invariant.** Legacy compatibility recovery may authorize replay only while surviving durable rows uniquely determine the originating checkout, failing closed once mutable links are overwritten or ambiguous.
2. **Sibling sweep.**
   - Added `tests/integration/test_sp3_skill_usage.py::test_i7_authentic_c20c37a_legacy_shape_and_overwrites` constructing exact `c20c37a`-shape rows (`skill_submission_outcomes.checkout_id = NULL`, `_checkout_id` stripped from `payload_json`, AND `skill_usage_events.detail_json` containing only `{"outcome": "success", "task_id": task_id}` with no `"outcome_id"`).
   - Verified `src/superbrain/storage/_skill_models.py::resolve_legacy_outcome_checkout_in_db`, `_skill_usage_store.py`, and `_skill_queries.py`: no production changes needed; current writer records immutable `checkout_id` + `detail_json.outcome_id`, while historical `c20c37a` rows gracefully survive partial overwrites (`ref_b`), fail closed `NOT_FOUND` on full mutable `skill_usage.outcome_id` overwrite (`ref_a` & `ref_b` overwritten), fail closed on ambiguous `>1` checkouts, and fail closed after checkout deletion.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | All outcome/usage updates remain single-`KernelTx` atomic. |
| 2. Restore, rollback and migration rewind state | holds | Migration backfills recoverable rows; unrecoverable legacy rows fail closed safely. |
| 3. Old binaries, old data, version fences | fixed here | Oracle exercises authentic `c20c37a` `detail_json` schema lacking `"outcome_id"`. |
| 4. Every path to the same invariant | fixed here | Tested both `record_outcome` dispatch replay and `domain.render_stored(kind="outcome_result")` after full `c20c37a` overwrite. |
| 5. Concurrency, shutdown and cutoffs | holds | Partial vs full sequential overwrite limits documented and enforced deterministically. |
| 6. Authority, identity and scope | holds | Ambiguous (`>1` checkouts) and deleted-checkout cases fail closed `NOT_FOUND`. |
| 7. Fail closed at limits and on the unknown | holds | Zero guessing when mutable `skill_usage` provenance is exhausted. |
| 8. What actually left, and to whom | holds | Eliminates unauthorized replay when provenance cannot be uniquely proven. |
| 9. The world outside the daemon | not applicable | Store provenance query logic. |
| 10. Evidence and oracles | fixed here | `test_i7_authentic_c20c37a_legacy_shape_and_overwrites` covers pre-overwrite, partial overwrite, full overwrite (`NOT_FOUND`), ambiguous provenance, and deleted checkout alongside `test_i7_two_outcomes_same_delivery_immutable_checkout_provenance`. |
| 11. The document agrees with itself | holds | Documents exact historical compatibility envelope. |

---

## 5. Important #4 (I9) — Accurate `recover_interrupted_swaps` Contract, R7 Doc & Symmetric `bd4ef4b`/`04e51fc` Probes

1. **Invariant.** Version-fence documentation and compatibility suites must faithfully reflect every pre-check filesystem transition, lock state, and failure mode across every frozen shipped binary and maintenance entrypoint.
2. **Sibling sweep.**
   - Updated `docs/design/sp3-restore-and-crash-matrix.md`: updated R7 target version `store v12` -> `store v13` (`policy v10`) and §2 `recover_interrupted_swaps` behavior (abandoning `*.abandoned-*` when live exists; publishing `READY` staging when live is absent) and low-level `backup`/`gc` row parity before `UNSUPPORTED_VERSION`.
   - Strengthened `tests/storage/test_sp3_skill_restore.py`:
     - Upgraded `_read_lock_info` to verify CRC32-authenticated `writer.lock` JSON structure (`seq`, `writer_epoch`, `trust_generation_hwm` strict non-negative ints).
     - Added non-preview `restore --offline --kind store --approval-file` CLI probe on frozen `bd4ef4b` (`superbrain.cli.main._parse_cli_args` + `owner_entry.main`).
     - Verified both interrupted-swap cases on `bd4ef4b` WITHOUT excluding `restoring` from file assertions: Case A (`store.restoring/partial.txt` moved to `store.restoring.abandoned-*`) and Case B (`store/` missing + `store.restoring/READY` published to `store/` matching staged SHA-256 before `UNSUPPORTED_VERSION`).
     - Added full symmetric frozen `04e51fc` (`(12, 9)`) probes in `test_r4_v12_r1_upgrade_to_v13_and_04e51fc_rejection_and_null_budget` (`Store.open`, `PolicyStore.open`, `migrate_database`, `restore_store`, `restore_policy`, `create_policy_backup`, `cas.collect_garbage`, mixed pairs `(13, 9)` & `(12, 10)`, `open_runtime`, and `serve`/`migrate`/`restore --preview`/`restore` CLI).
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Both interrupted-swap crash states (unfinished vs `READY`-marked missing live) probed directly on frozen `bd4ef4b`. |
| 2. Restore, rollback and migration rewind state | fixed here | Both `(13, 8)/(11, 10)` on `bd4ef4b` and `(13, 9)/(12, 10)` on `04e51fc` tested across restore/migrate APIs. |
| 3. Old binaries, old data, version fences | fixed here | Full symmetric fence matrix verified across both `bd4ef4b` `(11, 8)` and `04e51fc` `(12, 9)`. |
| 4. Every path to the same invariant | fixed here | Low-level APIs (`Store`, `PolicyStore`, `migrate_database`, `restore_*`, `backup`, `gc`), `admit_existing_pair`, `open_runtime`, and CLI (`serve`, `migrate`, `restore --preview`, `restore`) all probed. |
| 5. Concurrency, shutdown and cutoffs | fixed here | `writer.lock` CRC32 JSON structure + slot integrity validated before and after probes. |
| 6. Authority, identity and scope | holds | Refusal occurs at `meta` version fence before any domain read/write. |
| 7. Fail closed at limits and on the unknown | fixed here | Every unsupported full and mixed pair fails `UNSUPPORTED_VERSION` with zero DB/CAS mutations. |
| 8. What actually left, and to whom | holds | Zero protected data leaks or corrupt writes. |
| 9. The world outside the daemon | fixed here | Subprocesses execute against isolated `git archive bd4ef4b src` and `git archive 04e51fc src` extracts. |
| 10. Evidence and oracles | fixed here | Full recursive tree SHA-256 verification without masking `store.restoring` paths. |
| 11. The document agrees with itself | fixed here | `docs/design/sp3-restore-and-crash-matrix.md` R7 (`store v13`/`policy v10`) and §2 match actual `swap.py`/`runtime.py` execution order. |

---

## 6. Minor #1 (M1) — Trailing Control Characters & Unicode Casefold in JSON Schema

1. **Invariant.** Published wire JSON Schema constraints must enforce the exact syntactic character and case-folding prohibitions advertised for client-side rejection.
2. **Sibling sweep.**
   - Updated `schemas/mcp-tools-v2.json` (`SkillResourceInput.properties.name.allOf`):
     - Added `{"not": {"pattern": "[\\x00-\\x1f\\x7f]"}}` so trailing `\n` / `\r` / control characters are rejected despite regex `$` matching before trailing newline.
     - Updated the `SKILL.md` prohibition to `^[sS\u017f][kK\u212a][iI][lL][lL]\.[mM][dD]$`.
     - Programmatically verified Unicode `casefold()` / `lower()` across all `0..0x10ffff` codepoints for all Win32 reserved device characters (`c,o,n,p,r,a,u,x,l,t`) and `skill.md`: confirmed `ſ` (`\u017f`) and `K` (`\u212a`) are the complete non-ASCII equivalence set.
   - Checked `HandoffPatchInput` and `SkillPinInput` in `schemas/mcp-tools-v2.json`: neither accepts resource file paths.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Input schema validation. |
| 2. Restore, rollback and migration rewind state | not applicable | Input schema validation. |
| 3. Old binaries, old data, version fences | holds | Schema 2.0 remains backward-compatible for all legal POSIX relative paths (`refs/a.txt`, `sub/..foo`). |
| 4. Every path to the same invariant | fixed here | Both `submit_episode.skill_draft` and `submit_episode.skill_patch` reject `refs/a.txt\n`, `refs/a\nb.txt`, `refs/a.txt\r`, `ſkill.md`, and `SKILL.md`. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Stateless schema validation. |
| 6. Authority, identity and scope | holds | Blocks trailing-newline path tricks and `SKILL.md` homoglyph collisions at schema layer. |
| 7. Fail closed at limits and on the unknown | fixed here | Matches `_kernel_skills.py` path and `casefold()` checks cleanly. |
| 8. What actually left, and to whom | holds | No schema-accepted invalid control/casefold payloads reach wire normalization. |
| 9. The world outside the daemon | holds | Protects host filesystem consumers against control chars and `SKILL.md` collisions. |
| 10. Evidence and oracles | fixed here | `tests/contract/test_mcp_v2_schema.py::test_sp2_1_schema_and_normalizer_extensions` verifies parity for both `skill_draft` and `skill_patch`. |
| 11. The document agrees with itself | fixed here | `schemas/mcp-tools-v2.json` regex rules match `SkillResourceInput.description` and `_kernel_skills.py`. |

---

## Observed Original RED -> GREEN & Isolated Behavioral Mutation Receipts (`bug-proof-testing`)

### 1. Observed Original RED (Before Production Edits on Round 5 Bugs)
Running the newly added Round 5 assertions against pre-fix `afdd68a` produced 4/4 expected failures:
- **C1 RED (`test_sp3_skill_restore.py:1342`):** `AssertionError: assert <ErrorCode.REVISION_CONFLICT: 'revision_conflict'> is <ErrorCode.INTEGRITY_FAILURE: 'integrity_failure'>` (spoofed `store.schema_version = 4` bypassed missing `restore_epoch.json` `INTEGRITY_FAILURE` check).
- **I8 RED (`test_kernel_send_attempts.py:4143`):** `AssertionError: (6, 'submit_episode') assert False is True` (6-handoff mixed `strip_kind` + `no_kind` + skill ACK batch rejected while 5-handoff batch passed via bounded combo search).
- **I10 RED (`test_sp3_skill_submission.py:2221`):** `assert res_ambig_err["ok"] is False` (`assert True is False` — legacy `sections_json = NULL` partial patch on ambiguous unfenced headings committed silently instead of raising `REVISION_CONFLICT`).
- **M1 RED (`test_mcp_v2_schema.py:1739`):** `AssertionError: ('skill_draft', {'name': 'refs/a.txt\n', ...}) assert not True` (`Draft202012Validator` accepted trailing `\n`).

### 2. Observed Clean GREEN After Fixes
- `uv run ruff check src/ tests/` -> `All checks passed!`
- `uv run mypy src/` -> `Success: no issues found in 300 source files`
- `src/**/*.py <= 600` lines check -> `OVER_600: []` (plus `tests/architecture/test_imports.py` & `tests/architecture/test_remediation_i2_os01.py` passed)
- Targeted 8-file R5 verification gate (`uv run pytest -q -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb-r5-fixer" tests/architecture/test_remediation_i2_os01.py tests/architecture/test_imports.py tests/contract/test_mcp_v2_schema.py tests/application/test_kernel_send_attempts.py tests/integration/test_sp3_skill_usage.py tests/integration/test_sp3_skill_submission.py tests/storage/test_sp3_skill_restore.py tests/integration/test_sp3_skill_delivery.py`) -> **72 passed in 77.75s (0:01:17)**.

### 3. Isolated Behavioral Mutation Receipts (5 Mutants Killed & Restored)

1. **Mutant 1 (C1 — skip `BEGIN IMMEDIATE` in `src/superbrain/storage/_policy_skills_snapshot.py:180`):**
   - **Mutation:** Replaced `conn.execute("BEGIN IMMEDIATE")` with `pass`.
   - **Targeted run:** `test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2` -> **FAILED (KILLED)** at `tests/storage/test_sp3_skill_restore.py:1378` (`Failed: DID NOT RAISE BrainError`, `1 failed in 1.85s`).
   - **Restored & verified GREEN.**

2. **Mutant 1b (C1 mid-tx writer race — early lock release in `src/superbrain/storage/_policy_skills_snapshot.py:189`):**
   - **Mutation:** Added `conn.execute("ROLLBACK")` immediately before `yield conn` inside `hold_live_store_snapshot_lock` (passing the pre-tx `busy_conn` check while releasing the lock prior to Phase 2 / `policy.db` commit).
   - **Targeted run:** `test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2` -> **FAILED (KILLED)** specifically by `_racing_apply_reconcile` at `tests/storage/test_sp3_skill_restore.py:1468` (`Failed: DID NOT RAISE OperationalError`, `1 failed in 2.06s`).
   - **Restored & verified GREEN:** `1 passed in 20.11s`.

3. **Mutant 2 (C1 — override `main.meta` `schema_version` in `src/superbrain/storage/_policy_skills_snapshot.py:115`):**
   - **Mutation:** Replaced `sch_ver = int(ver_raw)` with `sch_ver = 4`.
   - **Targeted run:** `test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2` -> **FAILED (KILLED)** at `tests/storage/test_sp3_skill_restore.py:1342` (`AssertionError: assert REVISION_CONFLICT is INTEGRITY_FAILURE`, `1 failed in 1.83s`).
   - **Restored & verified GREEN:** `1 passed in 18.44s`.

4. **Mutant 3 (I8 — break `no_kind` preservation in `strip_kind_all` in `src/superbrain/application/idempotency.py:162`):**
   - **Mutation:** Changed `("strip_kind", "orig")` to `("strip_kind", "add_kind")` in `group_specs`.
   - **Targeted run:** `test_kernel_send_attempts.py::test_i8_mixed_handoff_and_skill_read_ack_batches_and_tamper_twins` -> **FAILED (KILLED)** at `tests/application/test_kernel_send_attempts.py:4143` (`AssertionError: (1023, 'submit_episode')`, `1 failed in 1.38s`).
   - **Restored & verified GREEN:** `1 passed in 1.98s`.

5. **Mutant 4 (I10 — bypass `extract_sections_strict` in `src/superbrain/application/skills.py:251`):**
   - **Mutation:** Replaced `extract_sections_strict(...)` with permissive `extract_sections(...)` for `parent.sections is None`.
   - **Targeted run:** `test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` -> **FAILED (KILLED)** at `tests/integration/test_sp3_skill_submission.py:2231` (`assert True is False`, `1 failed in 1.31s`).
   - **Restored & verified GREEN:** `1 passed in 5.09s`.
