# SP3-6 Codex Round 8 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` for independent review on branch `execute_sprint_3_plan` (on top of `dc5a464728ee2f6404257a210bdfe3f0134435df`).

---

## 1. P2 (I10) — Lock First `## When to Use` Boundary Before Balanced Body Fence Scan (`_kernel_skills.py`)

1. **Invariant.** Legacy structural section recovery must anchor the title boundary on the first top-level use-case delimiter and reject any unclosed code fence or ambiguous split within the body rather than allowing body lines to merge into the title.
2. **Sibling sweep.**
   - Updated `src/superbrain/core/_kernel_skills.py` (`extract_sections_strict`, 518 lines `<= 600`):
     - Resolves `w_0 = next((idx for idx in range(2, n) if lines[idx] == "## When to Use" and lines[idx - 1] == ""), None)` first and validates `_filter_when_candidates(lines, [w_0])` (`1 <= len(stripped_title) <= MAX_SKILL_TITLE_CHARS`), raising `ErrorCode.REVISION_CONFLICT` if missing, empty, or over length.
     - Executes one `O(N)` fence-aware pass over `idx = w_0 + 1 .. n - 1` starting with `fence = None` so fence-like text in `title` (`lines[0..w_0 - 1]`) never alters body fence state; collects all five `_ORDERED_SECTION_HEADERS` (`when_to_use`, `procedure`, `pitfalls`, `verification`, `harness_notes`) into `body_cands` only when `fence is None and idx > w_0 + 1 and lines[idx - 1] == ""`; fails `ErrorCode.REVISION_CONFLICT` immediately if `fence is not None` at EOF.
     - Runs the 4-stage `O(N)` suffix DP (`_step_stage_dp`, `_build_stage_suffix`) once, requires `min_pr < n and proc_suf_cnt[min_pr] == 1` for `min_pr = next_nz[w_0 + 1] + 2`, and rejects any additional candidate `w_k` in `_filter_when_candidates(lines, body_cands["when_to_use"])` where `next_nz[w_k + 1] + 2 < n and proc_suf_cnt[next_nz[w_k + 1] + 2] > 0`.
   - Checked `src/superbrain/storage/skills.py` (`_derive_strict_sections_json`, `SkillStore`) and `src/superbrain/application/skills.py` (`SkillService`): both call `extract_sections_strict` directly with no alternative section parser.
   - Strengthened `tests/integration/test_sp3_skill_submission.py` (`test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences`): added tilde and backtick unclosed-fence-plus-inner-`## When to Use` regressions across direct `extract_sections_strict` (`REVISION_CONFLICT`), `SkillStore.create_and_activate_revision(..., sections=None)` (stays `sections is None`), and `sections_json = NULL` partial `skill_patch` (`REVISION_CONFLICT`), plus positive closed-fence `## When to Use` inside `when_to_use` (`~~~md` and ```` ```md ````) while retaining multi-line fenced title, `128`/`129`-char prefix, and `800`-heading (`< 0.05s`) coverage.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Pure in-memory deterministic extraction runs prior to CAS/DB writes. |
| 2. Restore, rollback and migration rewind state | fixed here | Historical `sections_json IS NULL` rows after migrations/restores recover verbatim titles and closed fences while rejecting unclosed body fences cleanly. |
| 3. Old binaries, old data, version fences | fixed here | Preserves multi-line fenced titles (`~~~`, ```` ``` ````, closed, CRLF) and closed-fence body headings while keeping pre-existing legacy ambiguity boundaries intact. |
| 4. Every path to the same invariant | fixed here | Verified via `extract_sections_strict`, `SkillStore.create_and_activate_revision(sections=None)`, and `submit_episode` `skill_patch`. |
| 5. Concurrency, shutdown and cutoffs | holds | Single `O(N)` body fence pass plus single 4-stage `O(N)` suffix DP; `800`-heading input stays under `0.05s`. |
| 6. Authority, identity and scope | holds | Content policy checks continue running on recovered sections before storage writes. |
| 7. Fail closed at limits and on the unknown | fixed here | `title="T"` + `when_to_use="W\n\n~~~text\n\n## When to Use\nX"` (and backtick variant), unclosed fences in all 5 sections, empty/oversize titles, and `128`-char duplicate headings all fail `REVISION_CONFLICT`. |
| 8. What actually left, and to whom | holds | Recovered `title` and body sections remain exact slices without absorbing subsequent sections into `title`. |
| 9. The world outside the daemon | not applicable | Pure in-memory markdown parsing. |
| 10. Evidence and oracles | fixed here | Regression tests directly verify both negative unclosed-fence-inner-heading variants across all 3 paths and positive closed-fence `## When to Use` variants. |
| 11. The document agrees with itself | holds | Matches `MAX_SKILL_TITLE_CHARS` (`128`) and `REVISION_CONFLICT` partial-patch specification. |

---

## 2. P2 (I9) — Enforce `_preflight_restore_fences` Before `issue_nonce` in `online_preview_with_challenge` (`_maintenance_adapter.py`)

1. **Invariant.** Every challenge-issuing restore preview entrypoint must verify live store schema ceilings, backup integrity, and cross-store identity fences prior to persisting any approval nonce.
2. **Sibling sweep.**
   - Updated `src/superbrain/storage/_maintenance_adapter.py` (`StorageMaintenanceAdapter.online_preview_with_challenge`, 547 lines `<= 600`): replaced `_verify_target_backup(...)` with `_preflight_restore_fences(dr, target=target, backup=backup, store_id=store_id, s_migs=s_migs, p_migs=p_migs, os_=os_)` before `_build_preview(...)` and `pol.issue_nonce(...)`.
   - Checked every sibling entrypoint in `StorageMaintenanceAdapter`:
     - `preview_restore`: already calls `_preflight_restore_fences` before `acquire_writer_unbumped` and `_build_preview`.
     - `offline_preview_with_challenge`: already calls `_preflight_restore_fences` before `acquire_writer_unbumped` and `pol.issue_nonce`.
     - `validate_online_target`: already calls `_preflight_restore_fences` before `_build_preview`.
     - `verify_offline_backup_and_ceilings` & `execute_offline_restore`: both already enforce `_check_live_schema_ceilings` and `_check_restore_fences`.
   - Checked `src/superbrain/storage/_policy_approvals.py` (`issue_nonce`): inserts durable `approval_nonce` row in `policy.db` inside caller transaction context; caller must complete preflight before invoking it.
   - Strengthened `tests/storage/test_sp3_skill_restore.py` (`test_codex_remediation_c1_c3_i6_i9_m2`): tests real `StorageMaintenanceAdapter().online_preview_with_challenge` with real `PolicyStore` across both `target="store"` and `target="policy"` on valid `(13, 10)` control (`+1` `approval_nonce` row each) and rejects live `store v14` (`UNSUPPORTED_VERSION`), wrong-`store_id` `store.db` v13 (`INTEGRITY_FAILURE`), and live `policy v11` (`UNSUPPORTED_VERSION`) with `0` `approval_nonce` rows added.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Preflight raises read-only before `_build_preview` or `pol.issue_nonce` writes to `approval_nonce`. |
| 2. Restore, rollback and migration rewind state | fixed here | Prevents challenge issuance for rejected higher-version or mismatched-`store_id` live targets. |
| 3. Old binaries, old data, version fences | fixed here | Live `store v14` and `policy v11` fail `UNSUPPORTED_VERSION` on both `target="store"` and `target="policy"` before nonce persistence. |
| 4. Every path to the same invariant | fixed here | All six restore/preview methods in `StorageMaintenanceAdapter` now run `_check_live_schema_ceilings` and `_check_restore_fences`. |
| 5. Concurrency, shutdown and cutoffs | holds | Runs under held `WriterLease` and existing `PolicyStore` handle without leaking uncommitted writes. |
| 6. Authority, identity and scope | fixed here | Wrong-`store_id` live `store.db` raises `INTEGRITY_FAILURE` with zero `approval_nonce` writes. |
| 7. Fail closed at limits and on the unknown | fixed here | Exceeding either `store` (`> 13`) or `policy` (`> 10`) version ceiling prevents challenge creation across both targets. |
| 8. What actually left, and to whom | fixed here | No `IssuedNonce` leaves `online_preview_with_challenge` and no `approval_nonce` row is written on failure. |
| 9. The world outside the daemon | not applicable | Adapter storage boundary prior to CLI/MCP serialization. |
| 10. Evidence and oracles | fixed here | Test verifies exact `SELECT COUNT(*) FROM approval_nonce` delta (`+1` valid control, `0` on `store v14`, wrong `store_id`, and `policy v11`) across both targets. |
| 11. The document agrees with itself | holds | Aligns online preview behavior with offline preview and target validation contracts. |

---

## 3. P2 (I9) — Version Before `store_id` in `check_store_restore_fences` & Separated `schema_version` / `min_reader_version` Coverage (`restore.py`, `test_sp3_skill_restore.py`)

1. **Invariant.** Every restore fence check reading valid live database metadata must evaluate schema and reader version ceilings prior to cross-store identity comparisons so incompatible higher versions report `UNSUPPORTED_VERSION` symmetrically.
2. **Sibling sweep.**
   - Updated `src/superbrain/storage/restore.py` (`check_store_restore_fences`, lines 233-243; 599 lines `<= 600`): moved `if store_info.schema_version > target or store_info.min_reader_version > target:` (`UNSUPPORTED_VERSION`) ahead of `if store_info.store_id != store_id:` (`INTEGRITY_FAILURE`).
   - Checked all other live metadata fence checks in `src/superbrain/storage/restore.py`:
     - `check_store_restore_fences` live `policy.db` check (lines 154-164): already evaluates `p_max > target - 3` (`UNSUPPORTED_VERSION`) before `p_info.store_id != store_id`.
     - `_live_policy` (lines 412-422): already evaluates `info.schema_version > target or info.min_reader_version > target` before `info.store_id != store_id`.
     - `_check_live_store_fence` (lines 456-478): already evaluates `store_info` version ceilings before `store_info.store_id != store_id`.
   - Checked `src/superbrain/storage/_maintenance_adapter.py` (`_check_ceiling`) and `src/superbrain/storage/schema.py` (`_meta`, `read_schema_info`): `_check_ceiling` evaluates version ceilings before restore fences check `store_id`, while `_meta` enforces `min_reader <= schema_version` (`INTEGRITY_FAILURE` when violated).
   - Strengthened `tests/storage/test_sp3_skill_restore.py`: replaced combined fixture with separate fixtures covering `(schema=14, min_reader=13)` (same `store_id` and wrong `store_id`), `(schema=14, min_reader=14)` (same `store_id` and wrong `store_id`), `(schema=13, min_reader=14)` (inconsistent metadata contract: `INTEGRITY_FAILURE` on `check_policy_restore_fences(..., allow_corrupt_live=False)` and corrupt-target tolerance on `check_store_restore_fences(..., target=13)`), and `v13` ceiling checks against `target=12` / `target=9`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | All fence checks read live metadata read-only prior to creating staging directories. |
| 2. Restore, rollback and migration rewind state | fixed here | Both `restore_store` and `restore_policy` report consistent error codes before mutating state. |
| 3. Old binaries, old data, version fences | fixed here | Higher `schema_version` (`14` with `min_reader=13`) and higher `min_reader_version` (`14` with `schema=14`, plus `v13` at `target=12/9`) raise `UNSUPPORTED_VERSION` ahead of `store_id` across both store and policy restore directions. |
| 4. Every path to the same invariant | fixed here | Store-side `check_store_restore_fences`, policy-side `check_policy_restore_fences`, `_live_policy`, and CLI preflight now match symmetrically. |
| 5. Concurrency, shutdown and cutoffs | holds | Read-only SQLite handles close cleanly in `finally` blocks. |
| 6. Authority, identity and scope | fixed here | Wrong-`store_id` at supported versions (`v13`) remains `INTEGRITY_FAILURE` across `allow_corrupt_live=False/True`. |
| 7. Fail closed at limits and on the unknown | fixed here | `(schema=14, min_reader=13)` isolates schema ceiling `> 13` independently of `min_reader`; inconsistent `min_reader > schema_version` (`(13, 14)`) fails `_meta` `INTEGRITY_FAILURE`. |
| 8. What actually left, and to whom | holds | Error diagnostics expose `UNSUPPORTED_VERSION` first whenever live schema exceeds binary support. |
| 9. The world outside the daemon | holds | Verified via CLI `restore --offline --preview` and `--approval-file` subprocesses as well as low-level APIs. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c1_c3_i6_i9_m2` explicitly checks `(14, 13)`, `(14, 14)`, `(13, 14)`, wrong-`store_id`, and `target=12/9` across both directions. |
| 11. The document agrees with itself | holds | Consistent with SP3 dual-store version-ceiling contract. |

---

## 4. P2 (I9) — Full Recursive `READY` Stage Tree + Lock Preservation Across Frozen `bd4ef4b` & `04e51fc` CLI Entrypoints (`test_sp3_skill_restore.py`)

1. **Invariant.** Historical-binary rejection guarantees covering interrupted `READY` staging states must assert full recursive directory-tree hash equality and lock-byte identity across every documented CLI entrypoint and directory layout variant.
2. **Sibling sweep.**
   - Updated `tests/storage/test_sp3_skill_restore.py`: unified the `READY`-stage loops on BOTH frozen `bd4ef4b` (`11/8`, in `test_codex_remediation_c1_c3_i6_i9_m2`) and frozen `04e51fc` (`12/9`, in `test_r4_v12_r1_upgrade_to_v13_and_04e51fc_rejection_and_null_budget`) to exercise ALL 4 stage layouts (`store.restoring/READY` with live `store/` present, `store.restoring/READY` with `store/` moved to `store.replaced-1/`, `policy.restoring/READY` with live `policy/` present, and `policy.restoring/READY` with `policy/` moved to `policy.replaced-1/`) across ALL 6 CLI commands:
     - `serve --config ...`
     - `migrate --offline --config ...`
     - `restore --offline --preview --kind store ...`
     - `restore --offline --kind store --approval-file ...`
     - `restore --offline --preview --kind policy ...`
     - `restore --offline --kind policy --approval-file ...`
   - Asserts on every combination (`2 commits x 4 layouts x 6 commands = 48` subprocess invocations): `returncode == 1` with `ErrorCode.UNSUPPORTED_VERSION`, `READY` marker present, full recursive SHA-256 hash equality across the entire root (`*.restoring/`, `READY`, `*.replaced-1/`, live dirs, `cas/`, excluding `writer.lock`), and byte-identical `writer.lock`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Proves rejected CLI invocations never publish `READY` stages or create abandoned stage dirs across store or policy targets. |
| 2. Restore, rollback and migration rewind state | fixed here | Interrupted `READY` stages (whether live dir is intact or moved to `*.replaced-1/`) remain untouched on rejected historical binaries. |
| 3. Old binaries, old data, version fences | fixed here | Tested directly via extracted `git archive bd4ef4b src` and `git archive 04e51fc src` subprocesses. |
| 4. Every path to the same invariant | fixed here | Covers all 6 documented CLI commands (`serve`, `migrate`, `restore --preview`/`--approval-file` x `store`/`policy`). |
| 5. Concurrency, shutdown and cutoffs | holds | Subprocesses open cleanly against closed roots without stale WAL handles. |
| 6. Authority, identity and scope | holds | `writer.lock` remains byte-identical on every rejected CLI call (`acquire_writer_unbumped` / preflight). |
| 7. Fail closed at limits and on the unknown | fixed here | Every unsupported upgraded root fails exit code `1` with `UNSUPPORTED_VERSION`. |
| 8. What actually left, and to whom | holds | Zero staging directories promoted or altered on stdout/disk. |
| 9. The world outside the daemon | fixed here | Verified against actual subprocess execution on archived `bd4ef4b` and `04e51fc` source trees. |
| 10. Evidence and oracles | fixed here | Recursive SHA-256 tree comparison (`_ready_tree_hashes` / `_cur_tree`) plus raw `writer.lock` byte comparison across all 48 probes. |
| 11. The document agrees with itself | fixed here | Test matrix now directly verifies every CLI entrypoint and staging variant claimed in `docs/design/sp3-restore-and-crash-matrix.md`. |

---

## 5. P3 (I9) — Align `sp3-restore-and-crash-matrix.md:49` with `sp1-crash-table.md:214` on `READY` Creation Timing (`sp3-restore-and-crash-matrix.md`)

1. **Invariant.** Every documented crashpoint description must match the exact durable ordering of hook staging and `READY` marker publication in production code and sibling recovery tables.
2. **Sibling sweep.**
   - Updated `docs/design/sp3-restore-and-crash-matrix.md` (line 49, `restoring.store.after_pin_loss_stage`): updated the cut-point and recovery description to state that `SkillRestoreStageHook.on_stage_store` fires after writing `skill_pin_losses` to `store.restoring/brain.db` **before `_mark_ready()` (`READY`)** and before swap to `store/`, so `recover_interrupted_swaps` moves the incomplete stage to `store.restoring.abandoned-*` while keeping live `store/` intact (and re-running `restore_store` completes pin-loss staging idempotently), while crashes specifically occurring *between renames after `stage_and_swap` calls `_mark_ready()`* publish `store.restoring/READY` with synchronized pin losses.
   - Checked `docs/design/sp1-crash-table.md` (line 214), `src/superbrain/storage/_skill_restore.py` (`on_stage_store`, line 185), and `src/superbrain/storage/swap.py` (`stage_and_swap`, lines 127-138): all three already agree that `build(stage)` (including `restoring.store.after_pin_loss_stage`) completes before `_mark_ready(stage, os_)`, followed by `restoring.store.after_stage` and the directory renames.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Accurately distinguishes pre-`READY` hook crash (`store.restoring.abandoned-*`, live intact) from post-`_mark_ready` rename crash (`READY` publish). |
| 2. Restore, rollback and migration rewind state | holds | Re-running `restore_store` after pre-`READY` recovery idempotently re-stages pin losses cleanly. |
| 3. Old binaries, old data, version fences | not applicable | SP3-2 current-HEAD crashpoint timing specification. |
| 4. Every path to the same invariant | holds | Matches `_skill_restore.py` and `swap.py` execution order. |
| 5. Concurrency, shutdown and cutoffs | holds | Describes recovery under `WriterLease` before WAL/DB access. |
| 6. Authority, identity and scope | holds | Preserves live pin state if store restore crashes prior to `_mark_ready()`. |
| 7. Fail closed at limits and on the unknown | holds | Unmarked incomplete stages are always quarantined as abandoned, never promoted as `READY`. |
| 8. What actually left, and to whom | holds | Only `_mark_ready`-stamped directories can be published during crash recovery. |
| 9. The world outside the daemon | not applicable | Documentation alignment across crash matrices. |
| 10. Evidence and oracles | holds | Existing `SP3CrashCase` for `restoring.store.after_pin_loss_stage` executes the pre-`READY` stage-hook crash contract. |
| 11. The document agrees with itself | fixed here | `docs/design/sp3-restore-and-crash-matrix.md:49` now matches `docs/design/sp1-crash-table.md:214`, `_skill_restore.py:185`, and `swap.py:127-138`. |

---

## 6. Observed RED -> GREEN & Isolated Behavioral Mutation Receipts

### 6.1 Original RED (observed on Round 9 test cases BEFORE corresponding `src/` edits)

1. **Finding 1 (`I10`, `task-2229`):** `tests/integration/test_sp3_skill_submission.py:2527` (`test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences`) — `Failed: DID NOT RAISE BrainError` when `title="T"` and `when_to_use="W\n\n~~~text\n\n## When to Use\nX"` matched the inner heading inside an unclosed fence before `extract_sections_strict` was fixed.
2. **Finding 3 (`I9`, `task-2229`):** `tests/storage/test_sp3_skill_restore.py:2494` (`test_codex_remediation_c1_c3_i6_i9_m2`) — `AssertionError: ('dr-s14-r13-other', <ErrorCode.INTEGRITY_FAILURE: 'integrity_failure'>)` on `check_store_restore_fences` (`schema=14, min_reader=13` with different `store_id`) before version checks were ordered ahead of `store_id` in `restore.py`.
3. **Finding 2 (`I9`, `task-2263`):** `tests/storage/test_sp3_skill_restore.py:2653` (`test_codex_remediation_c1_c3_i6_i9_m2`) — `Failed: DID NOT RAISE BrainError` on `StorageMaintenanceAdapter().online_preview_with_challenge` against live `store v14` before `_preflight_restore_fences` replaced `_verify_target_backup` in `_maintenance_adapter.py`.

### 6.2 Final GREEN & Static Checks (after all fixes and mutation restorations)

- Targeted 10-file pytest run (`task-2327`):
  `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb-r9-green-final" tests/architecture/test_remediation_i2_os01.py tests/storage/test_remediation_i2_os01.py tests/architecture/test_imports.py tests/contract/test_mcp_v2_schema.py tests/application/test_kernel_send_attempts.py tests/integration/test_sp3_skill_usage.py tests/integration/test_sp3_skill_submission.py tests/storage/test_sp3_skill_restore.py tests/integration/test_sp3_skill_delivery.py tests/integration/test_i2_close_01_wire_replay.py`
  -> **`91 passed in 217.87s (0:03:37)`**.
- `uv run ruff check src/ tests/` -> **`All checks passed!`**.
- `uv run mypy src/` -> **`Success: no issues found in 300 source files`**.
- `uv run lint-imports` -> **`Contracts: 2 kept, 0 broken.`** (`Analyzed 300 files, 2061 dependencies.`).
- Source file line-count ceiling check (`src/**/*.py <= 600` lines) -> **`OVER600: []`** (`src/superbrain/storage/restore.py`: `599` lines; `src/superbrain/core/_kernel_skills.py`: `518` lines; `src/superbrain/storage/_maintenance_adapter.py`: `547` lines).

### 6.3 Isolated Behavioral Code Mutation Check Receipts (one at a time, each restored & re-verified PASS)

1. **Mutant 1 (`I10` `src/superbrain/core/_kernel_skills.py` — first `## When to Use` anchor):** Changed `w_0` from `next(...)` to `_all_w[-1]` inside `extract_sections_strict` -> `test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` **FAILED** at line `2400` (`Failed: DID NOT RAISE BrainError`) -> restored -> **PASSED** (`1 passed in 7.04s`).
2. **Mutant 2 (`I9` `src/superbrain/storage/_maintenance_adapter.py` — online preview preflight):** Restored `_verify_target_backup(...)` in place of `_preflight_restore_fences(...)` inside `online_preview_with_challenge` -> `test_codex_remediation_c1_c3_i6_i9_m2` **FAILED** (`task-2296`, line `2653`: `Failed: DID NOT RAISE BrainError`) -> restored -> **PASSED** (`task-2305`, `1 passed in 59.72s`).
3. **Mutant 3 (`I9` `src/superbrain/storage/restore.py` — version precedence):** Swapped `store_info.store_id != store_id` back ahead of `store_info.schema_version > target or store_info.min_reader_version > target` inside `check_store_restore_fences` -> `test_codex_remediation_c1_c3_i6_i9_m2` **FAILED** (`task-2311`, line `2494`: `AssertionError: ('dr-s14-r13-other', <ErrorCode.INTEGRITY_FAILURE: 'integrity_failure'>)`) -> restored -> **PASSED** (`task-2317`, `1 passed in 56.56s`).
4. **Mutant 4 (`I10` `src/superbrain/core/_kernel_skills.py` — unclosed body fence guard):** Disabled `if fence is not None:` (`if False and fence is not None:`) in `extract_sections_strict` -> `test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` **FAILED** at line `2515` (`Failed: DID NOT RAISE BrainError` on `harness_notes`) -> restored -> **PASSED** (verified in `task-2327` `91 passed in 217.87s`).
