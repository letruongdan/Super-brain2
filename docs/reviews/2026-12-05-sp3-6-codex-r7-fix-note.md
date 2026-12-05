# SP3-6 Codex Round 7 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` for independent review on branch `execute_sprint_3_plan` (on top of `8ebfc4a29dae850bdde34171d6685630b576b969`).

---

## 1. P1 (I8) — Explicit Handoff `artifact_kind` Preservation Across Normalization, Pre-Queue Admission, and Legacy HMAC Verification

1. **Invariant.** Normalization-driven default omission on structured wire lists must preserve enough metadata out-of-band through queued dispatch and replay verification that legacy signature checks reconstruct the exact pre-normalization item forms without exponential ambiguity.
2. **Sibling sweep.**
   - Updated `src/superbrain/core/_kernel_base.py` (`validate_nonneg_int_tuple`): validates non-boolean strict `int` tuples with non-negative indices (`ErrorCode.INVALID_INPUT` otherwise).
   - Updated `src/superbrain/core/kernel.py` (`Call`): added `explicit_handoff_ack_indices: tuple[int, ...] = field(default=(), repr=False, compare=False)` validated via `validate_nonneg_int_tuple` in `Call.__post_init__`. Because `repr=False, compare=False`, equality, hashing, and serialized `Call` semantics remain unchanged.
   - Updated `src/superbrain/core/_kernel_deadlines.py` (`QueuedKernelRequest`): mirrored `explicit_handoff_ack_indices: tuple[int, ...] = field(default=(), repr=False, compare=False)` with `validate_nonneg_int_tuple` validation so pre-queued requests retain explicit handoff index state cleanly.
   - Updated `src/superbrain/core/wire.py` (`_validate_read_acks`) and `src/superbrain/core/_wire_normalize.py` (`_normalize_submit_episode`, `normalize_call`): `_validate_read_acks` records and returns `tuple[int, ...]` of indices whose wire dict explicitly supplied `"artifact_kind": "handoff"` before popping default `"artifact_kind"`, and `normalize_call` propagates `explicit_handoff_ack_indices` into `Call`.
   - Updated `src/superbrain/application/_prequeue.py` (`admit_prequeue_request`, `reconstruct_queued_call`): carries `explicit_handoff_ack_indices` across queue admission into `QueuedKernelRequest` and reconstructs `Call(..., explicit_handoff_ack_indices=queued.explicit_handoff_ack_indices)` before kernel execution.
   - Updated `src/superbrain/application/idempotency.py` (`_match_k1_read_ack_outlier`, `_verify_legacy_read_ack_hmac`): tracks `exp_set = frozenset(call.explicit_handoff_ack_indices)` to form verbatim pre-normalization and cross-era legacy item candidates alongside `"exp_verbatim"` base selection in `_match_k1_read_ack_outlier`, while routing every non-verbatim handoff entry through `resolve_send_attempt` cross-checks (`principal_id`, `task_id`, `artifact_kind == "handoff"`, `artifact_id`, `revision_epoch`, `revision`, and `resource_digests`).
   - Checked `src/superbrain/application/dispatch.py` (`KernelDispatcher`) and `src/superbrain/application/_handoff_prepare.py` (`_prepare_submit_episode`, `_prepare_get_artifact`): `submit_episode` and `record_outcome` enter via `normalize_call` -> `admit_prequeue_request` -> `reconstruct_queued_call` -> `verify_request_hmac`; `prepare_task` and `get_artifact` do not carry `read_acks`.
   - Checked `tests/integration/test_i2_close_01_wire_replay.py` and updated `tests/application/test_kernel_send_attempts.py`: added tests covering 2+ explicit handoff ACKs (`exp_set` of indices `0, 512`) inside 1,024-ACK `submit_episode` and pre-queue replay paths plus cross-binding negative variants.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Out-of-band `explicit_handoff_ack_indices` rides only in memory across normalization, pre-queue, and verification before durable transaction commit. |
| 2. Restore, rollback and migration rewind state | holds | Stored `send_attempts` rows in `brain.db` remain untouched and authoritative for cross-checks. |
| 3. Old binaries, old data, version fences | fixed here | Pre-upgrade raw rows containing 2 or more explicit `"artifact_kind": "handoff"` items among up to 1,024 ACKs verify identically through direct and queued paths. |
| 4. Every path to the same invariant | fixed here | Direct `normalize_call`, `admit_prequeue_request`, `reconstruct_queued_call`, `submit_episode`, and `record_outcome` all preserve `explicit_handoff_ack_indices`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Pre-queue admission carries `explicit_handoff_ack_indices` safely across queue handoffs; `exp_set` runs in `O(N)` within the `1,024`-ACK cap. |
| 6. Authority, identity and scope | fixed here | Non-verbatim legacy handoff entries always pass `resolve_send_attempt` authority, task, kind, epoch, revision, and resource digest checks. |
| 7. Fail closed at limits and on the unknown | fixed here | `validate_nonneg_int_tuple` rejects booleans, negative ints, and non-ints; mismatched principals, revisions, or skill receipts mislabeled `"handoff"` fail closed. |
| 8. What actually left, and to whom | holds | Direct HMAC matching applies only to verbatim canonical bytes or verified legacy `send_attempts` entries. |
| 9. The world outside the daemon | not applicable | Pure request normalization and HMAC verification across wire/pre-queue boundary. |
| 10. Evidence and oracles | fixed here | `tests/application/test_kernel_send_attempts.py` exercises 2 explicit `"handoff"` ACKs in 1,024-ACK `submit_episode` (`verify_request_hmac`) and `admit_prequeue_request`/`reconstruct_queued_call`, plus negative cross-binding cases. |
| 11. The document agrees with itself | holds | Matches `schemas/mcp-tools-v2.json` `read_acks` max `1,024` and default `"handoff"` normalization. |

---

## 2. P1 (I9) — Readable Wrong-`store_id` & `UNSUPPORTED_VERSION` Rejection Under `allow_corrupt_live=True` and CLI `--preview`

1. **Invariant.** Disaster-recovery corruption tolerance must apply strictly to unreadable or structurally corrupt storage metadata and must never mask valid, readable version-ceiling violations or cross-store identity mismatches on any live or preview path.
2. **Sibling sweep.**
   - Updated `src/superbrain/storage/restore.py` (`_raise_unless_corrupt_allowed`, `_open_live_meta_or_none`, `_live_policy`, `check_store_restore_fences`, `_check_live_store_fence`; kept `restore.py` at 599 lines `<= 600`):
     - Version bounds (`ErrorCode.UNSUPPORTED_VERSION`) are evaluated BEFORE `store_id` checks on readable `meta` tables so higher-schema live DBs fail with `UNSUPPORTED_VERSION` even if their `store_id` also differs.
     - `_open_live_meta_or_none` catches only unreadable SQLite handles or corrupt/missing `meta` structures (`sqlite3.DatabaseError`, `OSError`, and corrupt-meta `BrainError`), returning `None` when `allow_corrupt_live=True`. Once `meta` and `schema` are readable, `UNSUPPORTED_VERSION` and wrong-`store_id` `INTEGRITY_FAILURE` ALWAYS raise regardless of `allow_corrupt_live`.
     - Inside `_live_policy`, `allow_corrupt_live=True` only tolerates unreadable `policy.db` / `meta` or invalid `trust` generation/history rows, preserving `(0, os.path.lexists(root.store_db))` fallback only for actual structural corruption.
   - Updated `src/superbrain/storage/_maintenance_adapter.py`: extracted `_preflight_restore_fences` calling `_check_restore_fences` cleanly across all four preflight/apply entry points (`preview_restore`, `offline_preview_with_challenge`, `validate_online_target`, `verify_offline_backup_and_ceilings`), closing the gap where CLI `restore --offline --preview` previously skipped `_check_restore_fences` on wrong-`store_id` or higher-version live DBs.
   - Checked `src/superbrain/storage/store.py` (`Store.open`) and `src/superbrain/storage/policy_store.py` (`PolicyStore.open`): normal openings do not accept `allow_corrupt_live` and fail closed on version and `store_id` mismatches before `WriterLease` epoch bumps.
   - Strengthened `tests/storage/test_sp3_skill_restore.py`: added readable `allow_corrupt_live=True` negative checks covering wrong-`store_id` sibling `policy.db` v10 and `store.db` v13, higher-version `store.db` v14 (including wrong `store_id`), CLI `restore --offline --preview` rejection on wrong-`store_id` live `store.db` v13, and true corrupt-SQLite (`allow_corrupt_live=True`) recovery verification.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | All live fence and preflight checks complete read-only before staging directory creation or approval consumption. |
| 2. Restore, rollback and migration rewind state | fixed here | Wrong-`store_id` or newer-schema live sibling DBs cannot enter DR restore or preview even under `allow_corrupt_live=True`. |
| 3. Old binaries, old data, version fences | fixed here | Higher-version live DBs fail `UNSUPPORTED_VERSION` deterministically before `store_id` checks across both `allow_corrupt_live=False` and `True`. |
| 4. Every path to the same invariant | fixed here | `_preflight_restore_fences` unifies `preview_restore`, `offline_preview_with_challenge`, `validate_online_target`, and `verify_offline_backup_and_ceilings`, matching `restore_store`/`restore_policy`/`check_*_restore_fences`. |
| 5. Concurrency, shutdown and cutoffs | holds | All checks open read-only with zero writes to `writer.lock`, DBs, or `READY` directories. |
| 6. Authority, identity and scope | fixed here | Readable wrong-`store_id` DBs (`INTEGRITY_FAILURE`) never get reclassified as recoverable corruption under DR flags. |
| 7. Fail closed at limits and on the unknown | fixed here | Version ceiling checks run before identity checks; unreadable SQLite / missing `meta` still cleanly falls back under `allow_corrupt_live=True`. |
| 8. What actually left, and to whom | holds | Rejected DR previews/restores leave approval files, staging directories, and `writer.lock` untouched. |
| 9. The world outside the daemon | fixed here | CLI subprocess `restore --offline --preview` fails cleanly on wrong-`store_id` live `store.db`. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c1_c3_i6_i9_m2` tests both low-level `check_*_restore_fences(..., allow_corrupt_live=True)` and CLI `--offline --preview` on readable wrong-`store_id` and v14 DBs plus corrupt SQLite recovery. |
| 11. The document agrees with itself | holds | Matches `docs/design/sp3-restore-and-crash-matrix.md` §2 live version and identity fence guarantees. |

---

## 3. P2 (I10) — Title-First Boundary Resolution Before Per-Candidate Body Fence Scanning (`_kernel_skills.py`)

1. **Invariant.** Legacy structural section recovery must locate title boundaries without letting unclosed code-fence syntax in title text hide section headings or cross-contaminate fence state across distinct candidate splits.
2. **Sibling sweep.**
   - Updated `src/superbrain/core/_kernel_skills.py` (`extract_sections_strict`):
     - Moved `w_candidates = _filter_when_candidates(lines, raw_w)` BEFORE body fence scanning (using raw `## When to Use` preceded by a blank line at `idx >= 2`, capped by `MAX_SKILL_TITLE_CHARS == 128`).
     - Scanned fence state independently per candidate `w_i in w_candidates` starting with `fence = None` at `idx = w_i + 1` through `n - 1`. Multi-line titles containing literal fence markers (e.g., `~~~ notes` or ```` ```note ````) no longer leak fence state into body sections, while any unclosed or unbalanced code fence inside the body starting after `w_i` still causes that candidate to fail and results in `ErrorCode.REVISION_CONFLICT`.
   - Checked `src/superbrain/storage/skills.py` (`_derive_strict_sections_json`) and `src/superbrain/application/skills.py` (`SkillService`): section parsing delegates directly to `extract_sections_strict` without duplicate parsers.
   - Strengthened `tests/integration/test_sp3_skill_submission.py`: added multi-line title fence tests (`"Multi-line title\n~~~ notes"` and backtick variant) across `extract_sections_strict`, `SkillStore.create_and_activate_revision(sections=None)`, and legacy `sections_json = NULL` `skill_patch`, alongside negative tests for unclosed fences in the title prefix after `## When to Use` (`"## When to Use"` + unclosed fence inside `when_to_use`) and unclosed body fences.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Deterministic pure markdown extraction executes in memory prior to any persistence write. |
| 2. Restore, rollback and migration rewind state | fixed here | Legacy rows with fence-like text in multi-line titles recover cleanly across restores and migrations. |
| 3. Old binaries, old data, version fences | fixed here | Preserves compatibility with valid historical markdown titles containing tilde or backtick lines (`render_skill_md` with `sections=None`). |
| 4. Every path to the same invariant | fixed here | Verified via direct `extract_sections_strict`, `SkillStore.create_and_activate_revision(sections=None)`, and `submit_episode` `skill_patch`. |
| 5. Concurrency, shutdown and cutoffs | holds | `w_candidates` remains bounded by `MAX_SKILL_TITLE_CHARS == 128` (`O(1)` candidates in practice, linear `O(N)` per candidate scan). |
| 6. Authority, identity and scope | holds | Privacy/secret checks continue to run on recovered sections before storage. |
| 7. Fail closed at limits and on the unknown | fixed here | Unclosed fences inside `when_to_use`, `procedure`, `pitfalls`, `verification`, or `harness_notes` continue to fail with `ErrorCode.REVISION_CONFLICT`. |
| 8. What actually left, and to whom | holds | Extracted multi-line title remains non-empty and uncorrupted while `when_to_use`..`harness_notes` stay verbatim. |
| 9. The world outside the daemon | not applicable | In-memory legacy markdown parsing. |
| 10. Evidence and oracles | fixed here | `test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` covers multi-line fenced titles (`~~~` & ```` ``` ````), legacy patch path, and unclosed fence rejection. |
| 11. The document agrees with itself | holds | Matches `MAX_SKILL_TITLE_CHARS` (`128`) and fail-closed `REVISION_CONFLICT` recovery specification. |

---

## 4. P2 (I9) — Per-Field Independent `writer.lock` Monotonicity Oracle (`test_sp3_skill_restore.py`)

1. **Invariant.** Lock-counter monotonicity assertions must validate each monotonic field independently so an increase in a higher-order tuple element can never mask a rewind in a lower-order counter.
2. **Sibling sweep.**
   - Updated `tests/storage/test_sp3_skill_restore.py`:
     - Extracted `_assert_lock_monotonic(before, after, ctx="")` asserting `after[0] >= before[0]` (`seq`), `after[1] >= before[1]` (`writer_epoch`), and `after[2] >= before[2]` (`trust_generation_hwm`) independently with explicit field context on failure (replacing lexicographic tuple `>=` comparisons across every lock assertion site in `test_sp3_skill_restore.py`).
     - Added negative self-checks confirming `_assert_lock_monotonic` raises `AssertionError` if `seq` drops, if `writer_epoch` drops while `seq` increases, or if `trust_generation_hwm` drops while `seq` and `writer_epoch` increase.
     - Added dual-slot CRC fallback check verifying `_read_lock_info` falls back to the older valid slot when a higher-`seq` slot carries a corrupted CRC32, and raises when both slots carry invalid CRCs.
   - Checked `src/superbrain/storage/writer.py` (`_read_slots`, `acquire_writer`, `acquire_writer_unbumped`): production code validates CRC32 per slot and preserves independent monotonic counters (`seq`, `writer_epoch`, `trust_generation_hwm`).
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Dual-slot CRC fallback check verifies recovery from a torn write in the higher-`seq` slot back to the intact sibling slot. |
| 2. Restore, rollback and migration rewind state | fixed here | `trust_generation_hwm` is checked independently of `seq` and `writer_epoch` so generation rewinds fail immediately. |
| 3. Old binaries, old data, version fences | fixed here | Applied uniformly across current-HEAD and frozen `bd4ef4b` / `04e51fc` lock assertions. |
| 4. Every path to the same invariant | fixed here | Swept all lock monotonicity assertions in `tests/storage/test_sp3_skill_restore.py` onto `_assert_lock_monotonic`. |
| 5. Concurrency, shutdown and cutoffs | holds | Lock slots stay guarded by CRC32 checksums and advisory file leases. |
| 6. Authority, identity and scope | holds | `trust_generation_hwm` protects trust-generation authority across restarts and restores. |
| 7. Fail closed at limits and on the unknown | fixed here | Negative checks prove single-field rewinds cannot pass hidden behind a larger `seq`; double-CRC failure raises cleanly. |
| 8. What actually left, and to whom | holds | Only valid higher-`seq` lock slots supersede older slots. |
| 9. The world outside the daemon | not applicable | Binary lock file oracle and storage lock reader. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c1_c3_i6_i9_m2` and `test_r4_v12_r1_upgrade_to_v13_and_04e51fc_rejection_and_null_budget` both enforce `_assert_lock_monotonic`. |
| 11. The document agrees with itself | holds | Matches `writer.lock` dual-slot CRC32 specification. |

---

## 5. P2 (I9) — Historical Binary Entrypoint Alignment in Crash Matrix & Frozen-Binary Staging Guarantees (`sp3-restore-and-crash-matrix.md`, `test_sp3_skill_restore.py`)

1. **Invariant.** Architecture compatibility matrices must specify exact entrypoint behavior per historical commit and be backed by byte-level preservation checks across every documented rejection path.
2. **Sibling sweep.**
   - Updated `docs/design/sp3-restore-and-crash-matrix.md` (§2): split the historical `bd4ef4b` (`<=11/8`) and `04e51fc` (`12/9`) rows accurately by entrypoint:
     - `open_runtime` on both `bd4ef4b` and `04e51fc` executes `recover_interrupted_swaps(...)` and advances `writer.lock` before hitting `UNSUPPORTED_VERSION` (though `bd4ef4b` never performs swap recovery after `UNSUPPORTED_VERSION` — swap recovery precedes version checking).
     - CLI `serve` and `migrate --offline` invoke `admit_existing_pair` / read-only schema checks before `bump_epoch()` or `recover_interrupted_swaps`, returning `writer.lock` byte-identical with zero staging consumption.
     - CLI `restore --offline` runs live schema ceiling checks for both DBs in preflight before staging or `recover_interrupted_swaps`.
   - Checked `src/superbrain/storage/_maintenance_adapter.py` and `src/superbrain/storage/restore.py`: current-HEAD behavior matches the current-HEAD row in §2 (`UNSUPPORTED_VERSION` enforced across both live DB ceilings and low-level restore entrypoints).
   - Strengthened `tests/storage/test_sp3_skill_restore.py`: updated `bd4ef4b` (`11/8`) and `04e51fc` (`12/9`) subprocess probes for `serve`, `migrate --offline`, and `restore --offline` to seed a `READY` staged `policy.restoring` / `store.restoring` marker and assert BOTH byte-identical `writer.lock` AND intact staged `READY` tree / sentinel before and after CLI rejection.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | CLI `serve`, `migrate --offline`, and `restore --offline` on `bd4ef4b`/`04e51fc` leave pre-existing `READY` staging markers untouched when rejecting higher schemas. |
| 2. Restore, rollback and migration rewind state | fixed here | Prevents historical `restore`/`migrate` invocations from triggering premature swap recovery or lock advancement on rejected pairs. |
| 3. Old binaries, old data, version fences | fixed here | Matrix rows distinguish `open_runtime` (swap recovery before version check) from CLI `serve`/`migrate` (`admit_existing_pair`) and CLI `restore --offline` (dual-ceiling preflight) on both `bd4ef4b` and `04e51fc`. |
| 4. Every path to the same invariant | fixed here | Covers current-HEAD APIs + CLI and frozen `bd4ef4b` (`11/8`) & `04e51fc` (`12/9`) subprocess paths. |
| 5. Concurrency, shutdown and cutoffs | holds | Verified under subprocess process boundaries with TLS client/server configs and clean DB closure. |
| 6. Authority, identity and scope | holds | `writer.lock` remains byte-identical across every CLI rejection path on frozen binaries. |
| 7. Fail closed at limits and on the unknown | fixed here | Unrecognized higher schema versions fail closed with exit code != 0 and zero staging promotion. |
| 8. What actually left, and to whom | holds | Zero writes occur to `writer.lock` or staged `READY` directories on CLI rejection. |
| 9. The world outside the daemon | fixed here | Subprocess probes run directly against `git archive bd4ef4b src` and `git archive 04e51fc src`. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c1_c3_i6_i9_m2` and `test_r4_v12_r1_upgrade_to_v13_and_04e51fc_rejection_and_null_budget` assert both byte-identical `writer.lock` and untouched `READY` sentinel trees. |
| 11. The document agrees with itself | fixed here | `docs/design/sp3-restore-and-crash-matrix.md` §2 aligns verbatim with every probed entrypoint on `bd4ef4b`, `04e51fc`, and current HEAD. |

---

## 6. Observed RED -> GREEN & Isolated Behavioral Mutation Receipts

### 6.1 Original RED (observed on Round 8 test cases BEFORE Round 8 `src/` / `docs/` edits)

1. **I10 (`task-1973`):** `tests/integration/test_sp3_skill_submission.py:2480` — `BrainError: revision_conflict: ambiguous legacy skill markdown; supply all content fields in skill_patch` when `"Multi-line title\n~~~ notes"` triggered title-line fence state leakage before `## When to Use`.
2. **I8 (`task-1981`):** `tests/application/test_kernel_send_attempts.py:4590` — `AssertionError: (1023, 2, 'submit_episode')` when a 1,024-ACK batch contained `2` explicit `"artifact_kind": "handoff"` items at indices `0` and `512`.
3. **I9 (`task-1981`):** `tests/storage/test_sp3_skill_restore.py:2446` — `Failed: DID NOT RAISE BrainError` on `check_policy_restore_fences(..., allow_corrupt_live=True)` against a readable wrong-`store_id` `store.db` v13.
4. *(Note: During test expansion in `task-2018`, `preview_restore` / `restore --offline --preview` against a readable wrong-`store_id` `store.db` also failed to reject until `_preflight_restore_fences` unified adapter preflighting; Finding 4 and Finding 5 tightened test oracles and documentation alignment.)*

### 6.2 Final GREEN & Static Checks (after all edits and mutation restorations)

- Targeted 10-file pytest run:
  `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb-r8-fixer" tests/architecture/test_remediation_i2_os01.py tests/storage/test_remediation_i2_os01.py tests/architecture/test_imports.py tests/contract/test_mcp_v2_schema.py tests/application/test_kernel_send_attempts.py tests/integration/test_sp3_skill_usage.py tests/integration/test_sp3_skill_submission.py tests/storage/test_sp3_skill_restore.py tests/integration/test_sp3_skill_delivery.py tests/integration/test_i2_close_01_wire_replay.py`
  -> **`91 passed in 159.06s (0:02:39)`**.
- `uv run ruff check src/ tests/` -> **`All checks passed!`**.
- `uv run mypy src/` -> **`Success: no issues found in 300 source files`**.
- `uv run lint-imports` -> **`Contracts: 2 kept, 0 broken.`** (`Analyzed 300 files, 2061 dependencies.`).
- Source file line-count ceiling check (`src/**/*.py <= 600` lines) -> **`OVER600: []`** (`src/superbrain/storage/restore.py`: `599` lines).

### 6.3 Isolated Behavioral Code Mutation Check Receipts (one at a time, each restored & re-verified PASS)

1. **Mutant 1 (`I8` `src/superbrain/application/_prequeue.py` — queued forwarding):** Removed `explicit_handoff_ack_indices=call.explicit_handoff_ack_indices` in `admit_prequeue_request` -> `test_i8_mixed_handoff_and_skill_read_ack_batches_and_tamper_twins` **FAILED** (`task-2052`, `tests/application/test_kernel_send_attempts.py:4605: AssertionError: ('prequeue', 1023, 2, 'submit_episode')`) -> restored -> **PASSED** (`task-2058`, `1 passed in 26.46s`).
2. **Mutant 2 (`I8` `src/superbrain/application/idempotency.py` — `exp_set` legacy candidate):** Guarded `if call.explicit_handoff_ack_indices:` with `if False and ...` in `_verify_legacy_read_ack_hmac` -> `test_i8_mixed_handoff_and_skill_read_ack_batches_and_tamper_twins` **FAILED** (`task-2068`, `tests/application/test_kernel_send_attempts.py:4589: AssertionError: (1023, 2, 'submit_episode')`) -> restored -> **PASSED** (`task-2074`, `1 passed in 26.28s`).
3. **Mutant 3 (`I9` `src/superbrain/storage/_maintenance_adapter.py` — unified preflight fences):** Skipped `_check_restore_fences(...)` inside `_preflight_restore_fences` -> `test_codex_remediation_c1_c3_i6_i9_m2` **FAILED** (`task-2082`, `tests/storage/test_sp3_skill_restore.py:2482: AssertionError: ('dr-wrong-id-13', ['restore', '--offline', '--preview', ...])`) -> restored -> **PASSED** (`task-2090`, `1 passed in 29.57s`).
4. **Mutant 4 (`I10` `src/superbrain/core/_kernel_skills.py` — title-first fence isolation):** Initialized `fence` by scanning title lines `1..w_i - 1` prior to the body loop in `extract_sections_strict` -> `test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` **FAILED** (`tests/integration/test_sp3_skill_submission.py:2480: BrainError: revision_conflict`) -> restored -> **PASSED** (`1 passed in 5.61s`).
5. **Mutant 5 (`I9` `src/superbrain/storage/restore.py` — `allow_corrupt_live=True` readable wrong-ID guard):** Temporarily suppressed `ErrorCode.INTEGRITY_FAILURE` from `_check_live_store_fence` inside `check_policy_restore_fences` when `allow_corrupt_live=True` -> `test_codex_remediation_c1_c3_i6_i9_m2` **FAILED** (`task-2113`, `tests/storage/test_sp3_skill_restore.py:2450: Failed: DID NOT RAISE BrainError`) -> restored -> **PASSED** (verified in final 10-file green run `91 passed in 159.06s (0:02:39)`).
