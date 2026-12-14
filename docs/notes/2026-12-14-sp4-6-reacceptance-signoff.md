# SP4-6 · Whole-SP4 Remediation Re-Acceptance & Windows Sign-Off Dossier (`2026-12-14`)

- **Branch:** `sp4_review_promotion`
- **SP3 Merge Base:** `4f399307e099ecd7906bb7bfc094c5c22052c22b`
- **Pre-Remediation Review Baseline (`5187987`):** `5187987ebe24dedd12d1af2e5c3e7c9682d6f832` (superseded historical dossier: [`2026-12-07-sp4-6-acceptance-handover.md`](2026-12-07-sp4-6-acceptance-handover.md))
- **Locked Candidate Code/Tests/Scripts SHA (`CANDIDATE_SHA`):** `149250e7d4cf8d34cc8cf241569591aa3c09e9b0`
- **Candidate Build Digest (`CANDIDATE_BUILD_DIGEST`):** `sha256:a265324a2aae0cb812569c9b090288095bcd87376584c1e9a79da081c65e3f89`
- **Docs-Only Non-Code Drift Check (`149250e7..HEAD`):** `git diff 149250e7..HEAD -- src/ scripts/ tests/ pyproject.toml uv.lock schemas/ .verification/` is empty (only `docs/notes/` receipts, ledger closure, and this sign-off dossier added after `CANDIDATE_SHA`).
- **Host OS & Interpreters:** `win32` (`Windows 10.0.26300`, `AMD64`); Python `3.11.9` and Python `3.14.3` (locked sequential virtual environments via `uv run --locked`).
- **M2 Claim Scope:** *Committed M2 receipts prove only the specific observed runs recorded herein on Windows (`win32`); they do not establish general skill utility or broader cross-OS/cross-model generalization.*

---

## 1. Commit Chain, Config/Schema Digests & Seal Manifests

### 1.1 Merge & Lock Progression (`5187987..149250e7`)

| Stage / Stream | Exact Merge / Head SHA | Key Deliverable | Stage-1 / Stage-2 Sign-Off |
|---|---|---|---|
| **Step 0 · RED Baseline** | `9a6a49f51d9026cb02b368a5763815772eb669f5` | Sealed independent `F01`–`F19` RED oracles (`da4610f6` on `5187987`) | `sp4-reviewer` (`#546` `v1`) |
| **Stream E (`F19`)** | `b7a5d1b536229795657878b1f7e6a1f039175882` | `test_durable.py` mypy subprocess isolation + lexical JSON depth pre-check (`4add530c`) | `#600` / `#615` |
| **Stream B (`F04`–`F10`)** | `15cf3b03c7a866068decce7edede425afb156c6f` | Review admission, pinned W1/W2 snapshot, Event ACL/expiry provenance, quota reservation, session fence (`6b354a1b`) | `#649` / `#650` |
| **Stream D (`F16`–`F18`)** | `804485801d4a5035392dec6c1143b680447ec84b` | Native M2 fail-closed build digest, session-ref fallback, `ack_events` multi-row parity (`ce91be51`) | `#667` / `#668` (`#669`) |
| **Stream A (`F01`–`F03` + Step 1)** | `e82c4fe14fa3503d3ee5dfbc8cb7989ab4e8e201` | Default daemon O9 resolver, pinned exe probe, invocation-owned `input_dir`, `prelaunch_gate` (`fa74e48b`) | `#670` / `#671` (`#672`) |
| **Stream C (`F11`–`F15`)** | `99e4136e4168a098b94e31eae0bbf1076e60e251` | Dormant warning, scripted resource check, `__owner__:` & `(owner_id, proposal_digest)` guards, batch mutual exclusion (`77b8f65f`) | `#694` / `#695` (`#696`) |
| **Step 4 · A+B Wire** | `1a5b9c771553818d359b3064182caa0a48063104` | Synchronized `prelaunch_gate` re-enforced inside `GuardedReviewRunner._invoke_spawn` right before `Popen` (`71359b22`) | `#700` / `#701` (`#702`) |
| **Step 4 · Promotion Split & Gate Calibration** | `37a8647eaecfc0d5e36323ac0367f38c739310da` | 4-way split of `test_sp4_skill_promotion.py` (`8c5186c0`, `557 == 557`) + `_HEAVY_FILE_COST_MS` calibration (`cfa03094`) | `#716` / `#717` |
| **Step 5.1 · Task9 Reseal (Initial)** | `701afb5e8e6e0962a3af042bb47a75ec2a31f0da` | Initial `334`-file `.verification/task9-seal.json` (`sha256:2e84ef85...`) + graphify `4d179bd8` | `#720` (`v9` `#718`) |
| **Step 5.2 · Stream A Architecture Fix** | `bf01e221338bf4a38fb29ade414794651c361322` | `pid_is_alive_os` & `_o9_scratch_win32` boundary (`I2-OS-01` + acyclicity `203f4ac6`, merged `78bbbc7e`) + 6-partition record | `#723` / `#726` (`#727`) |
| **Step 5.3 · Stream D Kill-Driver & Reseal (`CANDIDATE_SHA`)** | `149250e7d4cf8d34cc8cf241569591aa3c09e9b0` | Merged `363bd8b5` (`f4311368`), `graphify update .`, resealed `.verification/task9-seal.json` (`334` files) | `#748` / `#751` (`#749`) |

### 1.2 Frozen Config, Lock, Schema & Seal Digests (`CANDIDATE_SHA = 149250e7`)

| Artifact / Manifest | Exact SHA-256 Digest | Verification Status on `149250e7` |
|---|---|---|
| [`pyproject.toml`](../../pyproject.toml) | `sha256:5f98be772da9a8370c1339446fbb8565851a0b496f357d25d96d0a63b14bfab0` | Locked under `v9` & `task9-seal.json` |
| [`uv.lock`](../../uv.lock) | `sha256:febc7807b116dfca4da05b9d4ee3e6464c675057f547a7d9c6716859093b1e5b` | Enforced via `uv run --locked` |
| [`schemas/mcp-tools-v2.json`](../../schemas/mcp-tools-v2.json) | `sha256:109906c1da27b9a35af6bd4a7ae374c83e769e81d30674d7baadcbe267db0b46` | Frozen wire schema (`schemas/` directory digest `sha256:5f3628f7255c4013c8a919e95cfac75f03764bea8ac749fc5261b5c9c17883ff`, `1` file) |
| **`v9` Scratch Test Seal** (`pyproject.toml` + `tests/`, `314` files) | `sha256:c8cb2fe3bb9d1a1672719311ca441367c08a3f96be18018da572b937d6d6cb2e` | `{"ok": true}` before & after BOTH Py `3.11.9` and Py `3.14.3` runs (`sp4-reviewer` `#718`, co-auth `#710`/`#714`/`#717`) |
| **`.verification/task9-seal.json`** (`$sp4ApprovedSealDigest`, `334` files) | `sha256:5b9ff1257dc4aaf88cfad18328621b602736da9a03d545b0c5e9efb62a8096f7` | `{"ok": true}` before & after BOTH Py `3.11.9` and Py `3.14.3` runs (`sp4-reviewer` `#751`, co-auth `#748`) |

- **`.verification/task9-seal.json` Delta Audit (`#720 -> #751`):** Exact `334` selectors preserved (`332` identical hashes from `701afb5e`; updated solely `scripts/_m2_helpers.py` `458c9def... -> 77d78682db1c562079793a80b44bfec071a69f68bb24846720ed406b1de2d41e` and `scripts/rehearse_m2.py` `53bc4a03... -> a80dfd45b28877eef835be6b2de28a08bfb29ccd13b36a7a15f6eb2c14a5fa7a`).
- **CI Variable Guidance (`T9_TEST_SEAL_R19_SHA256`):** `.github/workflows/ci.yml` (`lines 16, 69, ...`) passes `$T9_TEST_SEAL_R19_SHA256` directly to `test_lock.py check --expected-digest`. Before running hosted workflows on pushed `sp4_review_promotion`, update repository variable **`T9_TEST_SEAL_R19_SHA256`** to **`sha256:5b9ff1257dc4aaf88cfad18328621b602736da9a03d545b0c5e9efb62a8096f7`**.
- **Hosted CI & Cross-OS Honest Status:** Hosted GitHub Actions CI (`windows-2022`, `ubuntu-latest`, `macos-latest`) has **NOT** run on `149250e7` because branch push awaits explicit user direction and the `T9_TEST_SEAL_R19_SHA256` CI variable update. Per [`2026-11-10-super-brain2-parallel-development.md`](../superpowers/plans/2026-11-10-super-brain2-parallel-development.md) and [`2026-12-10-sp4-whole-review-remediation.md`](../superpowers/plans/2026-12-10-sp4-whole-review-remediation.md) §5, local Windows verification uses the exact 6-partition CI Windows topology, while Linux/macOS hosted CI jobs execute upon push.

---

## 2. Full Dual-Python Acceptance Gates & Benchmark Results (`CANDIDATE_SHA = 149250e7`)

Both Python versions ran strictly sequentially using the official CI Windows topology (`scripts/gate.py --partition 0/6..5/6`, strict default `TEST_JOB_BUDGET_S = 300.0`, default `--shards 4`, `scripts/gate.py aggregate --partition-count 6 --expected-commit 149250e7d4cf8d34cc8cf241569591aa3c09e9b0`, and `python -m tests.integration.test_kernel_performance --evidence-dir ...`), with before/after `.verification/task9-seal.json` and `v9` seal checks passing `{"ok": true}` on both runs.

| Metric / Partition | Python `3.11.9` (`win32`) | Python `3.14.3` (`win32`) |
|---|---|---|
| **Aggregate Verdict (`accepted`)** | **`True`** (`reasons: []`) | **`True`** (`reasons: []`) |
| **Counts (`passed / skipped / failed / error / xfailed / xpassed`)** | **`5251 / 60 / 0 / 0 / 0 / 0`** | **`5251 / 60 / 0 / 0 / 0 / 0`** |
| **`test_inventory_digest` (`5311` collected)** | `sha256:fac9deb2ae1464bb5fffeda368040b92968ab701ef3134f1802469f60b0a3c92` | `sha256:fac9deb2ae1464bb5fffeda368040b92968ab701ef3134f1802469f60b0a3c92` |
| **Partition `0/6` (`677 passed, 13 skipped`)** | `216.469s` `< 300.0s` | `211.613s` `< 300.0s` |
| **Partition `1/6` (`1208 passed, 11 skipped`)** | `269.016s` `< 300.0s` | `262.298s` `< 300.0s` |
| **Partition `2/6` (`629 passed, 9 skipped`)** | `224.062s` `< 300.0s` | `226.236s` `< 300.0s` |
| **Partition `3/6` (`791 passed, 2 skipped`)** | `207.828s` `< 300.0s` | `211.801s` `< 300.0s` |
| **Partition `4/6` (`932 passed, 5 skipped`)** | `237.828s` `< 300.0s` | `230.751s` `< 300.0s` |
| **Partition `5/6` (`1014 passed, 20 skipped`)** | `226.500s` `< 300.0s` | `180.352s` `< 300.0s` |
| **`worker_sum_seconds` / `max test_job_seconds`** | `1381.703s` / `269.016s` | `1323.050s` / `262.298s` |
| **Aggregate `receipt_digest`** | `sha256:3b8cb1d34f11b9a64d5dc2b1367d811466fa39ae2b1a0b7e12a0a789f0604ecf` | `sha256:61329c25e099135608d7c681ec22058f554e1f2cacf0f8a440792a847396a163` |
| **`test_kernel_performance` (`accepted`)** | **`True`** (`brain mcp` p50/p95/p99: `337.33`/`380.60`/`407.94` ms; `brain-mcp`: `250.62`/`274.80`/`295.61` ms) | **`True`** (`brain mcp` p50/p95/p99: `372.89`/`401.06`/`433.17` ms; `brain-mcp`: `274.82`/`287.36`/`302.68` ms) |

- **Exact Inventory & Skip Reconciliation vs Pre-Remediation `5187987`:**
  - Pre-remediation `5187987`: `5212 passed, 60 skipped` (`5272` collected).
  - Post-remediation `149250e7`: `5251 passed, 60 skipped` (`5311` collected, **`+39` new remediation tests passing on both interpreters, `+0` extra skips**).
  - Identical `60` platform/non-CI-symlink skips across Py `3.11.9`, Py `3.14.3`, and baseline `5187987`: `42` `POSIX-only`, `6` `real Linux proc/FD identity`, `2` `POSIX file modes; Windows keeps its ACL behaviour`, `1` `Windows has no separate directory sync`, `1` `POSIX lockf path`, `1` `POSIX CLI entry replaces the process via os.execv`, `1` `real Linux procfs and child TCP socket`, `1` `actual Linux or macOS socket holder with unavailable exact creation metadata`, `4` `[WinError 1314] A required privilege is not held by the client` (S4 symlink covered on POSIX), and `1` `OS symlink creation unavailable in non-CI host: OSError`.
- **Superseded Pre-Fix Runs Preserved Honestly:**
  1. `701afb5e`: Local unpartitioned Py `3.11.9` `--shards 8 --time-budget-s 600` (`failed=1` `I2-OS-01`/`test_package_graph_is_acyclic`, `600.312s` timeout). Remediated at `203f4ac6` (`78bbbc7e`) + official 6-partition runs.
  2. `bf01e221`: Full Py `3.11.9` & Py `3.14.3` 6-partition runs passed (`5251 passed, 60 skipped`), and live native M2 failed Criterion 5b at `rehearse_m2.py:1839` due to `run_claude_kill_mid_task` substring match on line-1 `system/init`. Remediated by Stream D `363bd8b5` (`149250e7`).

---

## 3. Live Windows O9 Host Support & 2-Host M2 Re-Acceptance (`CANDIDATE_SHA = 149250e7`)

### 3.1 O9 Host Profile Verdicts ([`docs/notes/sp4-0-receipts/`](sp4-0-receipts/))

| Target Profile | Receipt File | Receipt ID (`Kind`) | Verdict & Probes | Host Version | File SHA-256 / `receipt_digest` |
|---|---|---|---|---|---|
| **`claude-openrouter`** | [`claude-code-openrouter-o9-receipt.json`](sp4-0-receipts/claude-code-openrouter-o9-receipt.json) | `rcpt-sp4-o9-claude-openrouter-2a972b3b` (`native`) | **`verified` (`7/7` passed)**; `deadline_cleanup=ok_win32_job_resumed_contained_n2` | `2.1.337` | `sha256:53a889cb...` / `sha256:0dff7f5d...` |
| **`codex`** | [`codex-cli-o9-receipt.json`](sp4-0-receipts/codex-cli-o9-receipt.json) | `rcpt-sp4-o9-codex-cli-0af1b6f3` (`native`) | **`unsupported` (`3/7` passed, `shell_tool_executed`)**; `deadline_cleanup=ok_win32_job_resumed_contained_n2` (**0 spawns for post-session review**; MCP client role only) | `0.174.0` | `sha256:fa84a153...` / `sha256:f455573b...` |
| **`fixture`** | [`fixture-o9-receipt.json`](sp4-0-receipts/fixture-o9-receipt.json) | `rcpt-sp4-o9-fixture-46796ee5` (`fixture`) | **`verified` (`7/7` passed)**; `deadline_cleanup=ok_win32_job_resumed_contained_n5` | `1.0.0` | `sha256:4cdc9fa7...` / `sha256:fa947fe4...` |

All three receipts carry `build_digest = sha256:a265324a2aae0cb812569c9b090288095bcd87376584c1e9a79da081c65e3f89` (`CANDIDATE_SHA = 149250e7`) and `0` private-path or credential leaks.

### 3.2 Live Native & Fixture 2-Host M2 Rehearsals ([`docs/notes/sp4-5-m2-receipts/`](sp4-5-m2-receipts/))

| Criterion / Field | [`native-m2-receipt.json`](sp4-5-m2-receipts/native-m2-receipt.json) (`sha256:6301b1cf...`) | [`fixture-m2-receipt.json`](sp4-5-m2-receipts/fixture-m2-receipt.json) (`sha256:bc9e06da...`) |
|---|---|---|
| **`code_sha` / `passed`** | `149250e7d4cf8d34cc8cf241569591aa3c09e9b0` / **`True`** | `149250e7d4cf8d34cc8cf241569591aa3c09e9b0` / **`True`** |
| **`receipt_kind` / `live_layer2_verified` / `used_default_daemon_config`** | `native` / **`True`** / **`True`** | `fixture` / `False` / `False` |
| **O9 Review Profile** | `rcpt-sp4-o9-claude-openrouter-2a972b3b` (`claude-code` `2.1.337`) | `rcpt-m2-fixture-synthetic-o9` (`fixture-review-runner`) |
| **`read_ack_verified`** | **`{"repo_x": true, "repo_y": true}`** | **`{"repo_x": true, "repo_y": true}`** |
| **Criterion 1a · Repo X Create & Harness B Use** | Real `claude-code` created `fam-strict-json-state-v2-migration-01a27222ac0d`; real `codex-cli` (`0.174.0`) loaded via MCP `Delivery -> ServedReceipt -> ReadAck` (`ack_events` len `1`, `outcome_record` declared) | `fixture-claude-shim` created; `fixture-codex-shim` loaded via MCP `Delivery -> ServedReceipt -> ReadAck` (`ack_events` len `1`) |
| **Criterion 1b · Repo Y Pre-Approval Deny & Post-Promotion 5-Level** | Pre-approval: `direct_get_artifact_error_code="not_found"`, `omitted_from_prepare_task=True`. Real `ApprovalAction.SKILL_PROMOTE` committed (`status="committed"`). Post-promotion `repo_y_5_level_evidence`: `1_selected`, `2_served`, `3_read_ack` (`len=1`), `4_claimed_applied`, `5_observed_behavior` (`state_sha256=sha256:d69387...`, `ack_events` len `1`). | Identical pre-approval fail-closed denial, real TX promotion commit, and all 5 levels verified on Repo Y |
| **Criterion 2 · Disconnect Control** | `status="served_only"`, `counted_as_loaded=False`, `valid_read_ack=False` (`deliveries 4->5`, `served_receipts 2->3`, `read_acks=2`) | `status="served_only"`, `counted_as_loaded=False`, `valid_read_ack=False` (`deliveries 4->5`, `served_receipts 2->3`, `read_acks=2`) |
| **Criterion 3 · Local File Same-Digest Control** | `status="local_file_not_brain_delivery"`, `digest_equal=True`, `counted_as_brain_loaded=False` | `status="local_file_not_brain_delivery"`, `digest_equal=True`, `counted_as_brain_loaded=False` |
| **Criterion 4 · Variant Coexistence & Pin Isolation** | `pin_preserved=True`, `default` (`declared_applied_count=2`, `read_ack_count=2`) vs `var-d8b740c91b` (`1`, `1`) | `pin_preserved=True`, `default` (`2`, `2`) vs `var-6e8d4fbb19` (`1`, `1`) |
| **Criterion 5 · Killed Mid-Task Host + Seam** | **`criterion5_verified=True`**, real `claude.EXE` (`os_pid=15756`, `raw_session_id=c05066dc-beb0-40f9-8659-38bb3f3112af`), `saw_prepare_before_kill=True`, `killed_while_alive=True`, `killed_mid_task=True`, `pre_kill_tool_uses=[mcp__superbrain__prepare_task]`, `branch_taken="skill_review_pending_fallback"`, `skill_review_seam.reason="profile_unverified"` under default daemon config (`live_killed_host_stream_bound_by_driver`) | **`criterion5_verified=True`**, `branch_taken="post_session_review_draft"` (`succeeded_draft`, `verified_episode_linked=True`, `verified_revision_linked=True`) + `fixture_alternate_review_branch` (`skill_review_pending_fallback` with valid session/task/digest bindings) |

- **Operational Environment Notes Observed on Native Run:**
  1. **Trusted Data Root:** Native/fixture rehearsals require a non-junction ACL-clean `--work-dir` created via `tests.support.inc2_transport.make_trusted_test_dir(...)` because `%TEMP%` fails `prepare_data_root` ACL ancestry checks.
  2. **Standalone `codex.exe` PATH Prefix vs NTFS Junction (`SP5` Backlog):** Under `F02`, `_is_non_symlink_dir_tree` rightly rejects the default Codex desktop NTFS junction wrapper on `%LOCALAPPDATA%\Programs\OpenAI\Codex\bin`; native rehearsal prepended the physical standalone release binary (`0.174.0-x86_64-pc-windows-msvc\bin`) to `PATH`. Enhance `find_host_executable` in SP5 to skip junction `PATH` entries and fall through to a non-junction sibling automatically.
  3. **OpenRouter Token Budget:** Earlier `b6471949` dry-run hit OpenRouter `402` (`requested up to 128000 tokens, but can only afford 123823`) due to `CLAUDE_CODE_MAX_OUTPUT_TOKENS` vs key balance; after user adjusted the OpenRouter limit, both `probe_o9_hosts.py` and `rehearse_m2.py --mode native` passed cleanly on `149250e7`.

---

## 4. Whole-Remediation 11-Lens Audit (`F01`–`F19` Closed)

| # | Lens | Status | Verified Re-Acceptance Summary (`149250e7` + `FINAL_HEAD`) |
|---|---|---|---|
| 1 | **Crash between two durable steps** | `holds` | Atomic reservations, store/policy outbox markers, commit-time TX fences, and `.tmp-<pid>-<hex>` O9 staging survive mid-flight crashes with fail-closed recovery. |
| 2 | **Restore, rollback & migration rewind** | `holds` | `SkillReviewRestoreStageHook` (`brain.db v14`), `SkillReviewPolicyRestoreStageHook` (`policy.db v11`), epoch fences, and missing-live `history_unknown`/`accounting_locked` holds verified across dual-Python gates. |
| 3 | **Old binaries, old data, version fences** | `holds` | Schema (`v14`/`v11`), `mcp-tools-v2.json`, O9 receipt, review prompt/output, and legacy `__owner__:` / `proposal_id` boundaries preserved cleanly. |
| 4 | **Every path to the same invariant** | `holds` | `prelaunch_gate` enforced across sync & daemon `Popen` spawn; `adapters.os` vs `adapters.harness` (`I2-OS-01`) + package acyclicity verified across all `394` architecture tests; M2 kill/termination helpers consolidated cleanly. |
| 5 | **Concurrency, shutdown & cutoffs** | `holds` | Off-thread `DaemonReviewWorker`, generation fences, live quota reservation `(job_id, attempt)`, `TimeoutExpired` propagation, Win32/POSIX termination dispatch separation, and strict `< 300s` per-partition CI timing (`max 269.016s`). |
| 6 | **Authority, identity & scope** | `holds` | Pinned executable/config/input-dir identity, `authorized` O9 receipt + build digest matching, ACL-checked Event provenance, `__owner__:<len>:<owner_id>:<proposal_id>` & `(owner_id, proposal_digest)` scoping, and `SKILL_PROMOTE` high-risk gates. |
| 7 | **Fail closed at limits & on the unknown** | `holds` | `0` spawns on unverified/drifted/expired/fixture O9 profiles (`profile_unverified`), lexical depth bounds (`MAX_WIRE_DEPTH` / no `sys.setrecursionlimit` leak), ambiguous `tool_use_id` rejection, and explicit `""`/whitespace `proposal_id` rejection. |
| 8 | **What actually left, and to whom** | `holds` | `skill_review_prompt_v1` leaks zero unverified Events, `allowlisted` failure diagnostics omit raw stream strings, and zero secrets/private user paths appear in O9/M2 receipts, ledger, or sign-off docs. |
| 9 | **The world outside the daemon** | `holds` | Physical Win32/POSIX handle pinning against TOCTOU swaps, live Windows O9 (`claude.EXE 2.1.337` `verified 7/7`, `codex.exe 0.174.0` `unsupported`), and live Windows M2 (`native-m2-receipt.json`) verified on `149250e7`. |
| 10 | **Evidence & oracles** | `holds` | All `19/19` findings closed from independent RED (`5187987`/`da4610f6`) -> GREEN (`149250e7`) + isolated behavioral mutants + dual-Python `5251 passed, 60 skipped` + benchmark `accepted=True` + live M2 `passed=True` + intact `.verification/task9-seal.json` (`334` files) & `v9` (`314` files). |
| 11 | **The document agrees with itself** | `fixed here` | Ledger [`2026-12-10-sp4-remediation-ledger.md`](2026-12-10-sp4-remediation-ledger.md), Stream A–E notes, O9/M2 JSON receipts, seal manifests, and this SP4-6 dossier align across SHAs, counts, CI variable guidance, honest gaps, and SP5 backlog items. |

---

## 5. SP5 / SP6 Handover Summary & Final Dual Sign-Off

- **Handover to SP5/SP6:** Contracts documented in [`2026-12-07-sp4-6-acceptance-handover.md`](2026-12-07-sp4-6-acceptance-handover.md) §6–§7 (`brain.db v14`, `policy.db v11`, `schemas/mcp-tools-v2.json`, `request_improvement(job_kind="skill_review")`, `prepare_task` `SkillReviewSeam`, O9 non-win32/Codex boundaries) remain valid and strengthened by `F01`–`F19`, plus SP5 backlog items:
  1. Single-command unpartitioned `scripts/gate.py` `< 300.0s` speed optimization (`32` serial tests, `test_sp4_review_host_profile.py`, `test_sp4_remed_d_m2.py`).
  2. `find_host_executable` NTFS junction fallback when a non-junction binary exists on `PATH`.
- **Stage-1 Independent Review (`@sp4-reviewer`):** Submitted for final SP4-6 verification on docs-only `FINAL_HEAD` (zero code/test/script/seal delta vs `CANDIDATE_SHA = 149250e7`).
- **Stage-2 Independent Codex CLI Review (`@sp4-codex`):** Submitted for final SP4-6 sign-off via `codex exec --sandbox read-only` on `FINAL_HEAD`.
