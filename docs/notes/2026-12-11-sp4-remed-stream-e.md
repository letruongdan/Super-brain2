# SP4 Whole-Review Remediation — Stream E (`F19`) Fix Note & Evidence

- **Finding:** `F19` (P1 · Restoring Standard Windows Python `3.11.9` Full Gate + Seal Readiness)
- **Owner:** `sp4-stream-e`
- **Baseline:** `sp4_review_promotion` at `5187987ebe24dedd12d1af2e5c3e7c9682d6f832` (ledger `b9dc1e27`, sealed RED `9a6a49f5`, v5 reseal `1c97f1db4605e9cd3574ae6affbefcc5daffb87f`, v5 seal `sha256:b95680e71dfb488db5c4e1a230013182c63b8e5d8c340dca541c1069f00db784`)
- **Owned / Edited Files:**
  - `src/superbrain/core/_json_parse.py` (`json_nesting_depth_exceeded`, pre-`json.loads` depth cap in `parse_json`)
  - `src/superbrain/adapters/harness/_strict_json.py` (pre-`json.loads` depth cap in `strict_json_loads`)
  - `scripts/gate.py` (`_loads_bounded_json` across preflight and `aggregate_partition_receipts`)
  - Joint-approved sealed test update (`#574`–`#576`, `#588`–`#590`): `tests/adapters/test_durable.py` (`mypy.api.run` subprocess isolation)

---

## 1. Three-Part Fix Note (`skills/review-lens/SKILL.md`)

### 1.1 Invariant
No test or runner step may mutate process-global interpreter limits (`sys.setrecursionlimit`) for the remainder of the process, and every untrusted or depth-bounded JSON parser boundary must enforce its nesting-depth limit iteratively before invoking C-recursive `json.loads`.

### 1.2 Sibling Sweep
- **`mypy.api` / `sys.setrecursionlimit` callers (`src/`, `tests/`, `scripts/`):** Searched repository-wide (`rg -n "setrecursionlimit|mypy\.api|from mypy|import mypy"`). `tests/adapters/test_durable.py:596` is the sole caller (`mypy/main.py:88` executes `sys.setrecursionlimit(16384)` permanently in-process). Joint-approved (`#574`–`#576`) and landed in v5 reseal (`1c97f1db`, `#588`–`#590`): `mypy.api.run` for `("linux", "darwin")` now executes inside a child `subprocess.run([sys.executable, "-c", ...])`, verified in-suite alongside `test_sp4_remed_e_gate_f19.py` (`337 passed, 2 skipped` on both Py `3.14.3` and Py `3.11.9`).
- **`src/superbrain/core/_json_parse.py:107` (`parse_json`) & `core/wire.py`:** Previously called `json.loads` before iterative `_validate_wire_structure` (`MAX_WIRE_DEPTH = 32`). Fixed here by running `json_nesting_depth_exceeded(text, max_depth=MAX_WIRE_DEPTH)` before `json.loads`, preserving `BrainError(ErrorCode.INVALID_INPUT, "nesting depth exceeded")`. Covers `core/wire.py` (`parse_jsonrpc_request` / `parse_jsonrpc_frame`) transitively.
- **`src/superbrain/adapters/harness/_strict_json.py:40` (`strict_json_loads`):** Previously relied on `json.loads` raising `RecursionError`. Fixed here by running `json_nesting_depth_exceeded(raw_text, max_depth=_MAX_STRICT_JSON_DEPTH)` (`_MAX_STRICT_JSON_DEPTH = 64`) before `json.loads`, preserving `ValueError("JSON nesting limit exceeded")`. Covers `_claude_stream.py`, `_profile_config_checks.py`, `_profile_digest.py`, `_daemon_handoff_factory.py`, and `scripts/probe_o9_hosts.py` transitively.
- **`scripts/gate.py` (`L1585`, `L2596`, `L2782`, `L2812`):** Previously called `json.loads` directly on preflight stdout, worker `receipt.json`, `collected-full.json`, and `collected-partition.json`. Fixed here via `_loads_bounded_json(text, max_depth=MAX_WIRE_DEPTH)` raising `RecursionError` when lexical depth exceeds `32` before `json.loads`, while still calling `json.loads` on shallow inputs so `test_gate_receipt.py` monkeypatch tests remain intact. JUnit XML parsing (`_parse_junit`, `_parse_junit_items`) already enforces iterative depth limit `64`.
- **`src/superbrain/domain/improvement/review_output.py:131` (`parse_review_output_v1`):** Owned by Stream B (`F09`); verified `superbrain.core._json_parse.json_nesting_depth_exceeded` is importable from `domain` under `test_imports.py` and coordinated on the board.
- **Other `json.loads` sites (`storage/*.py`, `adapters/os/daemon_config.py`, `adapters/harness/review_profile.py`):** Checked; `storage/*` parses kernel-written canonical records, and Stream A/B runtime modules remain untouched under stream ownership boundaries.

### 1.3 Eleven-Lens Table

| # | Lens | Status | Reason / Evidence |
|---|---|---|---|
| 1 | Crash between two durable steps | `not applicable` | Change touches stateless lexical JSON depth validation, gate receipt pre-parse checks, and test subprocess isolation; no multi-step durable storage write is introduced. |
| 2 | Restore, rollback and migration rewind | `not applicable` | No database schema, migration, restore hook, or persistent epoch/state store is modified. |
| 3 | Old binaries, old data, version fences | `not applicable` | Wire format, receipt schema, and version fences are unchanged; valid JSON up to `MAX_WIRE_DEPTH=32` (`_strict_json` `64`) parses identically. |
| 4 | Every path to the same invariant | `fixed here` | Applied the shared lexical depth helper `json_nesting_depth_exceeded` across `core/_json_parse.py`, `adapters/harness/_strict_json.py`, and all 4 `json.loads` sites in `scripts/gate.py`, paired with subprocess isolation for `test_durable.py`. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | `json_nesting_depth_exceeded` is pure, reentrant, $O(N)$ bounded, and uses no locks or shared mutable state; `test_durable.py` subprocess isolation uses an explicit `timeout=60`. |
| 6 | Authority, identity and scope | `not applicable` | No principal, ACL, workspace scope, or approval boundary is modified. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Lexical scan clamps unmatched closing brackets (`depth > 0`) so prefixes like `]]][[[...` cannot underflow past `max_depth`, tracks JSON string/escape state (`\\.` / `"`), fails closed at `max_depth + 1` before `json.loads`, and handles `max_depth < 0` explicitly. |
| 8 | What actually left, and to whom | `not applicable` | No outbound LLM payload, MCP response projection, or external disclosure channel is changed; receipt `reasons` use static error strings without raw JSON payloads (`scripts/gate.py:1599` `log.append(output)` on `RecursionError` only appends local `python -I -c PREFLIGHT_CODE` subprocess diagnostics to local stderr `log`). |
| 9 | The world outside the daemon | `holds` | Untrusted worker `receipt.json`, `collected-*.json`, wire payloads, and host streams cannot trigger a process-terminating Win32 `0xC00000FD` C-stack overflow even if `sys.getrecursionlimit()` were raised externally. |
| 10 | Evidence and oracles | `fixed here` | Verified baseline `0xC00000FD` reproduction on `5187987`, post-v5 single-process sequential verification (`337 passed, 2 skipped` in `87.66s` on Py `3.14.3` and `109.86s` on Py `3.11.9`) with v5 seal checks (`sha256:b95680e7...`, `310` files `ok: true`) before & after, and 3 killed isolated behavioral mutants (`rc=1`, `AssertionError`, `0xC00000FD`). |
| 11 | The document agrees with itself | `fixed here` | Reconciled §1.2/§1.3/§2 to reference the landed v5 reseal (`1c97f1db`) and unified post-v5 counts (`337 passed, 2 skipped`); measured gate/partition timings, `test_sp4_skill_promotion.py` (`703.35s`), and LOC (`_json_parse.py`: 180, `_strict_json.py`: 80) match observed tool outputs. |

---

## 2. Verification & Gate Topology / Budget Findings

- **Baseline RED (`5187987` / `9a6a49f5`):**
  - `mypy/main.py:88` permanently bumps `sys.setrecursionlimit(16384)` (`before: 1000 -> after: 16384`), causing `json.loads` on deep JSON in `test_gate_receipt.py:4757` and `test_sp4_review_input.py:4549` to overflow Windows Py `3.11.9`'s 2 MB C stack (`rc=-1073741571` / `0xC00000FD`), while passing isolated at `1000` (`4 passed in 1.48s`) and on Py `3.14.3` (`3 passed in 8.45s`).
  - Both `tests/architecture/test_gate_receipt.py` and `tests/adapters/test_durable.py` reside in the same CI `partition 2/6` (`shard 1` at `shards=4`, `shard 0` at `shards=1,2`), surviving CI only when `test_gate_receipt.py` runs earlier by weight.
- **Static & Suite Checks (after v5 merge `1c97f1db`, v5 seal `sha256:b95680e71dfb488db5c4e1a230013182c63b8e5d8c340dca541c1069f00db784` `ok: true` before & after):**
  - `ruff check src tests scripts` -> `All checks passed!` (`rc=0`)
  - `mypy --strict src tests scripts` -> `Success: no issues found in 674 source files` (`rc=0`)
  - `lint-imports` -> `Contracts: 2 kept, 0 broken.` (`361 files, 2583 dependencies`)
  - `tests/adapters/test_durable.py` + `tests/architecture/test_sp4_remed_e_gate_f19.py` + `tests/architecture/test_gate_receipt.py` + `test_gate_time_budget.py` + `test_t9_ci_seal.py` + `test_imports.py` + `tests/contract/test_mcp_v2_schema.py` + `test_s2_r12_bounded_json_recursion_surrogates_and_dup_keys` + `test_sp4_2_stage2_json_depth_and_duplicate_keys_fail_closed` (single-process sequential!):
    - Python `3.14.3`: **`337 passed, 2 skipped in 87.66s`** (`rc=0`)
    - Python `3.11.9`: **`337 passed, 2 skipped in 109.86s`** (`rc=0`)
- **Isolated `test_durable.py` Subprocess Probe + Mutants (`$env:TEMP\sp4-e-probe\`):**
  - Probe (`test_durable.py` + `test_sp4_remed_e_gate_f19.py`): Py `3.14.3` `66 passed, 2 skipped in 12.65s`; Py `3.11.9` `66 passed, 2 skipped in 13.34s`; `ruff` + `mypy --strict src tests/adapters/test_durable.py` `rc=0`.
  - Mutant 1 (restore in-process `mypy.api.run`): killed `rc=1` by `test_sp4_remed_e_gate_f19.py` on Py `3.11.9`.
  - Mutant 2 (bypass `core/_json_parse.py` lexical check): killed `rc=1` (`AssertionError: F09/F19: json.loads invoked before depth pre-check`).
  - Mutant 3a/3b (bypass `scripts/gate.py` & `_strict_json.py` lexical check at `recursionlimit=16384`, `depth=16434`): both killed `rc=3221225725 (0xC00000FD)`; unmutated control under `recursionlimit=16384` passed `rc=0`.
- **Gate Topology / Calibration Finding (`scripts/gate.py`):**
  - Local 4-shard Py `3.11.9` (`--time-budget-s 600`) timed out at `600.234s` (`default_pytest_shards() = min(4, cpus) = 4`, asserted by `test_gate_receipt.py:1945`).
  - CI `partition 2/6` Py `3.11.9` (`300s` default) timed out at `300.172s` because uncalibrated `test_sp3_skill_restore.py` (`135.20s` in `part 2/6`) overloaded `shard-1` (`212.19s`) vs `shard-2`/`3`/`0` (`113–140s`).
  - Extracting SP3/SP4 timings from `sp4-6-junit-py314.xml` revealed `tests/integration/test_sp4_skill_promotion.py` (`557` cases) alone takes **`703.35s`** in one file: adding `703,349 ms` to `_HEAVY_FILE_COST_MS` pushes `_wheel_shard_count()` from `2` to `1` (breaking `test_gate_receipt.py:2588`), and any single `703.35s` file exceeds both the `300s` CI partition budget and `MAX_TEST_JOB_BUDGET_S = 600s` regardless of `--shards`. Final `_HEAVY_FILE_COST_MS` calibration and `test_sp4_skill_promotion.py` splitting/budget decision remain deferred to Step 4/5 integration after A–D land.

---

## 3. Step 4 Gate Sharding Calibration (`scripts/gate.py` `_HEAVY_FILE_COST_MS`)

- **Context (`#704` / `#705` / `#708` / `#710` / `#713` / `#714`):** Merged converged candidate `1a5b9c77` + `@sp4-test-author`'s `#704`/`#710` (`8c5186c0`) zero-weakening 4-way promotion split (`557 == 557` tests: `promotion` `31.68s`, `defaults` `37.19s`, `content_gate` `43.07s`, `content_wrappers` `39.21s` on Py `3.14.3`, down from `703.35s`; `content_wrappers.py:331` sends `17` `default_switch` items out of `17 x 3 = 51` clean block cases plus `53` negative items at `:703`, i.e. `70` total `seed_admitted_delivery_acks_batch` wrapper items), and calibrated `_HEAVY_FILE_COST_MS` across `255` of `262` `test_*.py` files (`7` remaining small files use `_DEFAULT_CASE_COST_MS = 20 ms`; `0` edits to `tests/`, `src/`, `pyproject.toml`, `.verification/`, or `docs/notes/2026-12-10-sp4-remediation-ledger.md`).

### 3.1 Three-Part Fix Note (`skills/review-lens/SKILL.md` — Initial Calibration + `#708-3` + `#713-2`)

1. **Invariant:** Gate sharding and CI partitioning must weight every parallel test module accurately from measured runtime while preserving wheel-shard concurrency (`[0, 1]`), setup-inclusive 4-shard LPT balance (`<= 5,000 ms`), the `TEST_JOB_BUDGET_S = 300.0` threshold, and exact numeric agreement between §3.1/§3.2 projections and committed `scripts/gate.py` outputs.
2. **Sibling sweep:** Audited all consumers of `_HEAVY_FILE_COST_MS` and `_WHEEL_FIXTURE_FILES` in `scripts/gate.py` (`_estimated_file_cost_ms`, `_wheel_shard_count`, `shard_files`, `partition_files`, `_order_bucket_for_io_stagger`, `split_serial`) plus `tests/architecture/test_gate_receipt.py:2538-2615` (`test_gate_wheel_fixture_files_and_weights_stay_aligned_with_tests`). Verified `0` new `_WHEEL_FIXTURE_FILES` fixtures were introduced by `8c5186c0` or `test_sp4_remed_*.py`, kept all `15` wheel entries at hosted CI weights (`562,813 ms`), and calibrated the `240` heavy non-wheel entries (`1,652,456 ms`) from `sp4-6-junit-py314.xml`, `#710` split-promotion Py `3.14.3` pytest timings (`43070`, `39210`, `37190`, `31680`), and `task-457` remediation timings, leaving `7` small non-wheel files at `20 ms` fallback (`140 ms` total -> **`1,652,596 ms` non-wheel total** `< 1,697,438 ms` ceiling, **`44,842 ms` headroom**). Distinguished raw dummy file-cost sums from `test_gate_receipt.py:2606`'s `+3,000 ms` `_WHEEL_SETUP_COST_MS` oracle loads, and reconciled all §3.1/§3.2 projections directly from committed `scripts/gate.py` `shard_files` / `partition_files`, per-partition `sp4-6-junit-py314.xml` serial durations, and `PREPHASES_314`.
3. **Eleven-Lens Table:**

| # | Lens | Status | Reason / Evidence |
|---|---|---|---|
| 1 | Crash between two durable steps | `not applicable` | Calibration updates a read-only static dictionary (`_HEAVY_FILE_COST_MS`) in `scripts/gate.py`; no durable write ordering changes. |
| 2 | Restore, rollback and migration rewind | `not applicable` | No database schema, migration, restore hook, or persistent epoch state is touched. |
| 3 | Old binaries, old data, version fences | `not applicable` | Receipt schema, wire contracts, and CLI flags are unchanged. |
| 4 | Every path to the same invariant | `fixed here` | Both `shard_files` (local) and `partition_files` (CI 6-partition) consume the same calibrated `_HEAVY_FILE_COST_MS` mapping. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | `test_gate_receipt.py` 4-shard LPT (`262` `test_*.py` dummy items) yields `wheel_shard_indices = [0, 1]`, raw dummy file-cost loads `[552353, 552352, 555352, 555352]` (`3,000 ms` spread), setup-inclusive oracle loads (`+3,000 ms` on wheel shards `[0, 1]` per `:2606`) `[555353, 555352, 555352, 555352]` (`1 ms <= 5,000 ms` imbalance), and all 6 CI partitions stay `171.7–236.0s << 300s` even with a `74s` cold pre-phase allowance. |
| 6 | Authority, identity and scope | `not applicable` | No principal, ACL, or seal boundary is relaxed (`TEST_JOB_BUDGET_S = 300.0` and `default_pytest_shards()` stay untouched). |
| 7 | Fail closed at limits and on the unknown | `holds` | The `7` unlisted small files fall back to `count * 20 ms` (`140 ms` across `262` files); `test_gate_wheel_fixture_files_and_weights_stay_aligned_with_tests` fails closed if any path goes stale or wheel/non-wheel balance breaks. |
| 8 | What actually left, and to whom | `not applicable` | Static dictionary update in `scripts/gate.py` emits no external payloads or private paths (`0` leaks verified). |
| 9 | The world outside the daemon | `holds` | Measured real runtime across local 12-CPU Windows (`task-457`, `#710`, `PREPHASES_314`) and `sp4-6-junit-py314.xml` without mocking or skipping any test. |
| 10 | Evidence and oracles | `fixed here` | Verified `ruff check src tests scripts`, `mypy --strict src scripts/gate.py`, `lint-imports`, dual-Py `3.14.3`/`3.11.9` targeted + promotion suites (`test_t9_ci_checkout_bytes.py` LF check included; `17 + 53 = 70` wrapper items in `#710`/`#714`), and isolated calibration mutant (`CAL_MUTANT_RC=1`). |
| 11 | The document agrees with itself | `fixed here` | §3.1/§3.2 counts (`262 = 15 wheel + 240 heavy non-wheel + 7 fallback`, `1,652,596 ms` non-wheel total, `44,842 ms` headroom), raw dummy `[552353, 552352, 555352, 555352]` vs setup-inclusive `[555353, 555352, 555352, 555352]`, real shard loads (`553.985s` / `369.324s` / `277.368s`), 6-partition `max_par_s + ser_s + pre-phases`, and seal counts (`312 + 22 = 334`) match committed `scripts/gate.py` outputs verbatim. |

### 3.2 Budget & Seal Readiness Summary (Exact `scripts/gate.py` Projections)
- **Inventory & Pre-Phases:** `5,311` collected (`5,279` parallel, `32` serial totaling `116.951s` in `sp4-6-junit-py314.xml`). Warm pre-phases (`PREPHASES_314`): `collect=4.97s + ruff=0.08s + mypy=20.73s + lint_imports=0.63s = 26.41s`; cold-worktree `run_gate` pre-phase allowance `~74s`.
- **CI 6-Partition (`--partition 0/6..5/6`, `--shards 4`, `TEST_JOB_BUDGET_S=300.0`):**
  - `0/6`: `max_par_s=110.000s` (`[110000, 86436, 86424, 86425]`) + `ser_s=34.501s` (`14` nodes) = `144.501s` (`170.9s` warm / `~218.5s` @74s cold)
  - `1/6`: `max_par_s=93.822s` (`[90822, 90821, 93820, 93822]`) + `ser_s=68.141s` (`9` nodes) = `161.963s` (`188.4s` warm / `~236.0s` @74s cold)
  - `2/6`: `max_par_s=110.720s` (`[88482, 110720, 85042, 85041]`) + `ser_s=2.978s` (`1` node) = `113.698s` (`140.1s` warm / `~187.7s` @74s cold)
  - `3/6`: `max_par_s=93.883s` (`[90799, 90801, 93883, 93802]`) + `ser_s=3.795s` (`1` node) = `97.678s` (`124.1s` warm / `~171.7s` @74s cold)
  - `4/6`: `max_par_s=129.287s` (`[88183, 129287, 73025, 73020]`) + `ser_s=6.461s` (`6` nodes) = `135.748s` (`162.2s` warm / `~209.7s` @74s cold)
  - `5/6`: `max_par_s=130.603s` (`[87972, 130603, 75356, 75353]`) + `ser_s=1.075s` (`1` node) = `131.678s` (`158.1s` warm / `~205.7s` @74s cold)
- **Local Non-Partitioned (`gate.shard_files(par, N)` + `116.951s` serial + `26.41s` warm / `~74s` cold):**
  - `--shards 4`: `[550985, 550985, 553985, 553984]` (`max_par_s=553.985s`, `imbalance=3,000 ms`) -> `~697.3s` warm / `~744.9s` cold `> MAX_TEST_JOB_BUDGET_S (600s)`.
  - `--shards 6`: `[366324, 366323, 369324, 369323, 369323, 369322]` (`max_par_s=369.324s`, `imbalance=3,001 ms`) -> `~512.7s` warm / `~560.3s` cold `<= 600s`.
  - `--shards 8`: `[274368, 274367, 274367, 277367, 277368, 277367, 277367, 277368]` (`max_par_s=277.368s`, `imbalance=3,001 ms`) -> `~420.7s` warm / `~468.3s` cold `<= 600s` (both `--shards 6` and `--shards 8` require `--time-budget-s 600` per `2026-11-10` §Ngân sách full gate).
- **`.verification/task9-seal.json` Step 4/5 Selector Delta:** Currently `312` files (`0` removed on disk); `22` SP4 files are outside `task9-seal.json` (`19` in `tests/` including the 3 new split promotion files + `tests/support/sp4_promotion_helpers.py` + `tests/support/_sp4_runtime_proxies.py` + 5 `test_sp4_remed_*.py` + `sp4_remed_fixtures.py` + pre-existing SP4 suites/fixtures, plus `3` in `scripts/`: `_m2_helpers.py`, `probe_o9_hosts.py`, `rehearse_m2.py`), yielding `312 + 22 = 334` files alongside updated `tests/adapters/test_durable.py`, `scripts/gate.py`, `tests/integration/test_sp4_skill_promotion.py`, and `tests/support/sp4_promotion_fixtures.py`.
