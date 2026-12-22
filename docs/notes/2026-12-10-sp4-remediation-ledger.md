# SP4 · Whole-Review Remediation & Re-Acceptance Ledger (`2026-12-10`)

- **Plan:** [`docs/superpowers/plans/2026-12-10-sp4-whole-review-remediation.md`](../superpowers/plans/2026-12-10-sp4-whole-review-remediation.md)
- **Baseline Branch / Tip:** `sp4_review_promotion` at `5187987ebe24dedd12d1af2e5c3e7c9682d6f832`
- **SP3 Merge Base:** `4f399307e099ecd7906bb7bfc094c5c22052c22b`
- **Converged Candidate (`CANDIDATE_SHA`):** `149250e7d4cf8d34cc8cf241569591aa3c09e9b0` (`CANDIDATE_BUILD_DIGEST = sha256:a265324a2aae0cb812569c9b090288095bcd87376584c1e9a79da081c65e3f89`)
- **Sign-Off Dossier:** [`docs/notes/2026-12-14-sp4-6-reacceptance-signoff.md`](2026-12-14-sp4-6-reacceptance-signoff.md)
- **Skills:** `bug-proof-testing` (local skill + repo ledger; `dan/shared-brain` MCP binding remains unconfirmed per `2026-11-10` plan) + `skills/review-lens/SKILL.md` (11 lenses, 3-part fix notes)
- **Integration Coordinator:** `coordinator`
- **Independent Test Author:** `sp4-test-author`
- **Independent Reviewers:** `sp4-reviewer` (Stage-1 + test-seal custody; pre-remediation `reviewer`) & `sp4-codex` (Stage-2 Codex CLI `codex exec --sandbox read-only`; pre-remediation `codex-reviewer`)
- **Status (2026-12-14, historical):** Remediation complete on `CANDIDATE_SHA = 149250e7`; all `F01`–`F19` `closed`, full Step 5 gates & live M2 passed; submitted on docs-only `FINAL_HEAD` for final SP4-6 dual re-acceptance sign-off.

- **2026-12-22:** candidate cuối là `dff0b8cd` trên `main`. Trạng thái hiện tại của `F01`–`F19`, O9, M2 và CI: [hồ sơ ký cuối](2026-12-22-sp4-6-final-signoff.md). Các số liệu `149250e7` bên dưới là lịch sử.

---

## Step 1 · Shared Launch & Binding Contract (Stream A <-> Stream B)

Before Streams A (`F01–F03`) and B (`F04–F10`) modify runtime wiring:
1. **Stream A owns (`F01–F03`):**
   - `default_review_profile_resolver` + `build_default_skill_review_service` in `src/superbrain/composition/_daemon_handoff_factory.py` (resolving account/config/argv + `AuthorizedProfileBinding` for default `GuardedReviewRunner` without injected test runner/resolver; fail-closed fallback + `0` spawns on missing/fixture/expired/drifted receipt, account, or config).
   - `probe_installed_host_version` (`src/superbrain/adapters/harness/host_version.py`) + `src/superbrain/adapters/os/host_probe.py`: bind version check strictly to the pinned `executable_path` (`cmd0`) with deadline-bounded isolated env, isolated empty scratch/data-root, and pinned non-daemon CWD.
   - `GuardedReviewRunner` & spawn/pin primitives (`src/superbrain/adapters/harness/review_profile.py`, `_profile_seal.py`, `_profile_binding.py`, `_scratch_pin.py`, `_process_identity.py`): validate `input_dir` is owned by the exact invocation workspace, disjoint from `scratch_dir`, non-symlink/reparse, and holds its physical handle identity across setup through subprocess launch `cwd` and `input_path`.
2. **Stream B owns (`F04–F10`):**
   - Final synchronized launch/generation/epoch/ACL/policy/session/shutdown recheck gate inside `_daemon_review_worker.py` + `_skill_review_exec.py` (`prelaunch_gate` callback invoked across `ReviewRunnerPort.run` / `GuardedReviewRunner` **before** child process spawn so barrier mutations yield `0` invocations and release reservation cleanly while keeping the daemon owner thread / `get_health` responsive during runner execution).
   - Window material pinning (`event_ref`, `digest`) & W2 trigger rules (`_skill_review_preflight.py`, `_skill_review_exec.py`, `_skill_review_store.py`), full Event holder/ACL/expiry/tombstone/quarantine provenance (`_skill_review_provenance.py`), single shared `submit_episode` outcome predicate (`_skill_review_store.py`), live quota reservation & UTC/restore handling (`_skill_review_context.py`, `_policy_skill_review.py`), pre-launch release vs post-launch unknown settlement + bounded output parse (`_daemon_review_worker.py`, `_skill_review_finish.py`), and commit-time session activity/epoch fencing (`_skill_review_commit.py`, `_skill_review_store.py`).
3. **Coordinator shared integration surface:**
   - Any shared edits touching `prepare_task` (`_handoff_render.py`, `handoff_service.py`), schema/migrations, multi-store `restore.py`, `daemon_entry.py`, `operator_entry.py`, or `.verification/task9-seal.json` are reviewed and integrated by `coordinator`.

---

## Finding Ledger (`F01`–`F19`)

| ID | Prio | Stream | Owner | Test Author | State | Oracle / Sealed Suite | RED (`5187987`) | GREEN SHA | Mutation | Reviewer Sign-off |
|---|---|---|---|---|---|---|---|---|---|---|
| **F01** | P1 | A | `sp4-stream-a` | `sp4-test-author` | `closed` | `test_sp4_remed_a_o9_daemon.py` | `da4610f6` (RED on `5187987`) | `fa74e48b` / `149250e7` | `m1_f01_drop_profile_binding` (`rc=1`) | `#670` / `#671` (+ `#723`/`#726`) |
| **F02** | P1 | A | `sp4-stream-a` | `sp4-test-author` | `closed` | `test_sp4_remed_a_o9_daemon.py` | `da4610f6` (RED on `5187987`) | `fa74e48b` / `149250e7` | `m2_f02_ignore_executable_path` + `m5` + `pid_is_alive_os` (`rc=1`) | `#670` / `#671` (+ `#723`/`#726`) |
| **F03** | P2 | A | `sp4-stream-a` | `sp4-test-author` | `closed` | `test_sp4_remed_a_o9_daemon.py` | `da4610f6` (RED on `5187987`) | `fa74e48b` / `149250e7` | `m3_f03_bypass_input_scope` + `m4` (`rc=1`) | `#670` / `#671` (+ `#723`/`#726`) |
| **F04** | P1 | B | `sp4-stream-b` | `sp4-test-author` | `closed` | `test_sp4_remed_b_review_flow.py` | `da4610f6` (RED on `5187987`) | `6b354a1b` + `71359b22` / `149250e7` | `F04` + pre-`Popen` drift (`rc=1`) | `#649` / `#650` + `#700`–`#702` |
| **F05** | P1 | B | `sp4-stream-b` | `sp4-test-author` | `closed` | `test_sp4_remed_b_review_flow.py` | `da4610f6` (RED on `5187987`) | `6b354a1b` / `149250e7` | `filter_snapshot_to_pinned` (`rc=1`) | `#649` / `#650` |
| **F06** | P1 | B | `sp4-stream-b` | `sp4-test-author` | `closed` | `test_sp4_remed_b_review_flow.py` | `da4610f6` (RED on `5187987`) | `6b354a1b` / `149250e7` | `event_source_expired_conn` (`rc=1`) | `#649` / `#650` |
| **F07** | P1 | B | `sp4-stream-b` | `sp4-test-author` | `closed` | `test_sp4_remed_b_review_flow.py` | `da4610f6` (RED on `5187987`) | `6b354a1b` / `149250e7` | `is_agent_skill_submission_payload` (`rc=1`) | `#649` / `#650` |
| **F08** | P1 | B | `sp4-stream-b` | `sp4-test-author` | `closed` | `test_sp4_remed_b_review_flow.py` | `da4610f6` (RED on `5187987`) | `6b354a1b` / `149250e7` | `_evaluate_live_quota` (`rc=1`) | `#649` / `#650` |
| **F09** | P1 | B | `sp4-stream-b` | `sp4-test-author` | `closed` | `test_sp4_remed_b_review_flow.py` | `da4610f6` (RED on `5187987`) | `6b354a1b` / `149250e7` | `parse_review_output_v1` depth (`rc=1`) | `#649` / `#650` |
| **F10** | P1 | B | `sp4-stream-b` | `sp4-test-author` | `closed` | `test_sp4_remed_b_review_flow.py` | `da4610f6` (RED on `5187987`) | `6b354a1b` / `149250e7` | `tx_verify_session_fence` (`rc=1`) | `#649` / `#650` |
| **F11** | P1 | C | `sp4-stream-c` | `sp4-test-author` | `closed` | `test_sp4_remed_c_promotion.py` | `da4610f6` (RED on `5187987`) | `77b8f65f` / `149250e7` | `M1_F11_skip_dormant_warning` (`rc=1`) | `#694` / `#695` |
| **F12** | P1 | C | `sp4-stream-c` | `sp4-test-author` | `closed` | `test_sp4_remed_c_promotion.py` | `da4610f6` (RED on `5187987`) | `77b8f65f` / `149250e7` | `M2_F12_ignore_proposed_scripted` (`rc=1`) | `#694` / `#695` |
| **F13** | P1 | C | `sp4-stream-c` | `sp4-test-author` | `closed` | `test_sp4_remed_c_promotion.py` | `da4610f6` (RED on `5187987`) | `77b8f65f` / `149250e7` | `M3` + `M6` + `M12` + `M15` + `M16` (`rc=1`) | `#694` / `#695` |
| **F14** | P1 | C | `sp4-stream-c` | `sp4-test-author` | `closed` | `test_sp4_remed_c_promotion.py` | `da4610f6` (RED on `5187987`) | `77b8f65f` / `149250e7` | `M4_F14_double_insert_result` + `M8`–`M10` (`rc=1`) | `#694` / `#695` |
| **F15** | P2 | C | `sp4-stream-c` | `sp4-test-author` | `closed` | `test_sp4_remed_c_promotion.py` | `da4610f6` (RED on `5187987`) | `77b8f65f` / `149250e7` | `M5` + `M7` + `M11` + `M13` + `M14` (`rc=1`) | `#694` / `#695` |
| **F16** | P1 | D | `sp4-stream-d` | `sp4-test-author` | `closed` | `test_sp4_remed_d_m2.py` | `da4610f6` (RED on `5187987`) | `ce91be51` + `363bd8b5` / `149250e7` | `m1_f16` + 10 Step 5 kill-driver mutants (`rc=1`) | `#667` / `#668` + `#748` / `#751` |
| **F17** | P1 | D | `sp4-stream-d` | `sp4-test-author` | `closed` | `test_sp4_remed_d_m2.py` | `da4610f6` (RED on `5187987`) | `ce91be51` / `149250e7` | `m2_f17` + `m3_f17` (`rc=1`) | `#667` / `#668` |
| **F18** | P2 | D | `sp4-stream-d` | `sp4-test-author` | `closed` | `test_sp4_remed_d_m2.py` | `da4610f6` (RED on `5187987`) | `ce91be51` / `149250e7` | `m4_f18`–`m7_f18` (`rc=1`) | `#667` / `#668` |
| **F19** | P1 | E | `sp4-stream-e` | `sp4-test-author` | `closed` | `test_sp4_remed_e_gate_f19.py` | `da4610f6` (RED on `5187987`) | `4add530c` + `cfa03094` / `149250e7` | 4 F19 probes (`rc=1`/`0xC00000FD`) + `CAL_MUTANT_RC=1` | `#600` / `#615` + `#716` / `#717` |

---

## Sealed Test Manifests (Retained Outside Implementer Edit Scope)

- Seal tool: local `bug-proof-testing/scripts/test_lock.py` and `.verification/test_lock.py`
- Manifest output path (outside repo inputs): `<artifact-dir>/scratch/sp4-remediation-test-seal.json`
- Retained `v1` baseline digest (`sp4-reviewer` `#546`): `sha256:b95cf6581b5184b3efc7c9e5501613019d59e534ce1c881098e97130446b8b6b` (`310` files, `selectors: ["pyproject.toml", "tests"]`)
- Current `v9` Step 4 converged digest (`sp4-reviewer` `#718`, jointly authorized with `@sp4-codex` `#717` & `@sp4-test-author` `#710`/`#714`): `sha256:c8cb2fe3bb9d1a1672719311ca441367c08a3f96be18018da572b937d6d6cb2e` (`314` files, `selectors: ["pyproject.toml", "tests"]`; `v1`–`v8` history preserved in `sp4-remediation-test-seal.history.json`)
- Step 4 `.verification/task9-seal.json` digest (`701afb5e`, `@sp4-reviewer` `#720`, jointly authorized `#716`/`#717`): `sha256:2e84ef85877a36b7e1345e719309471f119a60374d9603d7f2509e5821e89a44` (`334` files: `312` preserved selectors + `22` added SP4 `tests/`/`scripts/` selectors).
- **Final Step 5 Resealed `.verification/task9-seal.json` (`149250e7`, `$sp4ApprovedSealDigest`, `@sp4-reviewer` `#751`, jointly authorized `#748`/`#751`):** `sha256:5b9ff1257dc4aaf88cfad18328621b602736da9a03d545b0c5e9efb62a8096f7` (`334` files; `332` identical hashes preserved, updating solely `scripts/_m2_helpers.py` and `scripts/rehearse_m2.py` after Stream D's Criterion 5a kill-driver remediation). CI repository variable `T9_TEST_SEAL_R19_SHA256` must be updated to `sha256:5b9ff1257dc4aaf88cfad18328621b602736da9a03d545b0c5e9efb62a8096f7` alongside pushing.

## Step 5 · Gate Topology, Superseded Attempts & Final Acceptance Receipts (`2026-12-14`)

Recorded per [`2026-11-10-super-brain2-parallel-development.md`](../superpowers/plans/2026-11-10-super-brain2-parallel-development.md#ngân-sách-full-gate) §Ngân sách full gate #2 and [`2026-12-10-sp4-whole-review-remediation.md`](../superpowers/plans/2026-12-10-sp4-whole-review-remediation.md) §5:

- **Superseded Attempt 1 (`701afb5e`, Local Unpartitioned):** `scripts/gate.py --python 3.11 --shards 8 --time-budget-s 600` (`failed=1` on `I2-OS-01` + `test_package_graph_is_acyclic`, `600.312s` timeout under 8-worker Windows SSD contention; fixed by Stream A `203f4ac6` / merged `78bbbc7e`).
- **Superseded Attempt 2 (`bf01e221`, Full 6-Partition Gates Passed Before M2 Driver Fix):** Sequential Py `3.11.9` (`5251 passed, 60 skipped`, partitions `209.62s`–`272.70s`, benchmark `accepted=True`) and Py `3.14.3` (`5251 passed, 60 skipped`, partitions `180.19s`–`263.99s`, benchmark `accepted=True`), plus O9 probes (`claude-openrouter` `verified` `7/7`, `codex` `unsupported` `0.174.0`); native M2 failed Criterion 5b at `rehearse_m2.py:1839` because `run_claude_kill_mid_task` matched line-1 `system/init` `"tools":[...]` and killed `claude.EXE` prematurely (remediated at `363bd8b5` / `149250e7`).
- **Official Step 5 Gate Topology (`CANDIDATE_SHA = 149250e7d4cf8d34cc8cf241569591aa3c09e9b0`):** Sequential CI Windows 6-partition + `aggregate` + benchmark topology (`.github/workflows/ci.yml:142-358`) on BOTH Python `3.11.9` and Python `3.14.3` (`--partition 0/6..5/6`, strict default `TEST_JOB_BUDGET_S = 300.0`, default `--shards 4`, `scripts/gate.py aggregate --partition-count 6 --expected-commit 149250e7d4cf8d34cc8cf241569591aa3c09e9b0`, `python -m tests.integration.test_kernel_performance --evidence-dir ...`). Both `.verification/task9-seal.json` (`sha256:5b9ff125...`) and `v9` (`sha256:c8cb2fe3...`) passed `{"ok": true}` before and after each Python run.
- **Accepted Gate Results on `149250e7`:**
  - **Python `3.11.9`:** `accepted=True`, **`5251 passed, 60 skipped, 0 failed, 0 error, 0 xfailed, 0 xpassed`**, partitions `[216.469s, 269.016s, 224.062s, 207.828s, 237.828s, 226.500s]` (`max=269.016s < 300.0s`), `receipt_digest=sha256:3b8cb1d34f11b9a64d5dc2b1367d811466fa39ae2b1a0b7e12a0a789f0604ecf`, `test_inventory_digest=sha256:fac9deb2ae1464bb5fffeda368040b92968ab701ef3134f1802469f60b0a3c92`, benchmark `accepted=True`.
  - **Python `3.14.3`:** `accepted=True`, **`5251 passed, 60 skipped, 0 failed, 0 error, 0 xfailed, 0 xpassed`**, partitions `[211.613s, 262.298s, 226.236s, 211.801s, 230.751s, 180.352s]` (`max=262.298s < 300.0s`), `receipt_digest=sha256:61329c25e099135608d7c681ec22058f554e1f2cacf0f8a440792a847396a163`, identical `test_inventory_digest` and exact `60` baseline-reconciled platform/symlink skips, benchmark `accepted=True`.
- **Live O9 & 2-Host M2 Rehearsals on `149250e7`:**
  - Note: OpenRouter API returned `402` during Stream D `b6471949` dry-run due to remaining credit vs `CLAUDE_CODE_MAX_OUTPUT_TOKENS`; after user updated OpenRouter limit, live probes and M2 rehearsals succeeded cleanly on `149250e7`.
  - O9 receipts ([`sp4-0-receipts/`](sp4-0-receipts/)): `claude-openrouter` (`rcpt-sp4-o9-claude-openrouter-2a972b3b`, `verified`, `7/7`, `2.1.337`), `codex` (`rcpt-sp4-o9-codex-cli-0af1b6f3`, `unsupported`/`shell_tool_executed`, `3/7`, `0.174.0`, MCP client only), `fixture` (`rcpt-sp4-o9-fixture-46796ee5`, `verified`, `7/7`).
  - M2 receipts ([`sp4-5-m2-receipts/`](sp4-5-m2-receipts/)): `native-m2-receipt.json` (`passed=True`, `live_layer2_verified=True`, `used_default_daemon_config=True`, `read_ack_verified={"repo_x": true, "repo_y": true}`, `criterion5_verified=True`, `saw_prepare_before_kill=True`, `killed_while_alive=True`, `os_pid=15756`, `branch_taken="skill_review_pending_fallback"`) and `fixture-m2-receipt.json` (`passed=True`, `criterion5_verified=True`, `branch_taken="post_session_review_draft"` + `fixture_alternate_review_branch="skill_review_pending_fallback"`).
- **SP5 Backlog Items:** (1) Optimize `32` serial tests (`116.951s`), `test_sp4_review_host_profile.py`, and `test_sp4_remed_d_m2.py` so local non-partitioned single-command `scripts/gate.py` returns `< 300.0s`; (2) Enhance `find_host_executable` (`src/superbrain/adapters/os/host_probe.py`) to skip NTFS junction `PATH` entries (e.g., Codex desktop wrapper junction) when a physical standalone executable exists later on `PATH`.

---

## Baseline Evidence (Pre-Remediation Historical Reference Only)

- Prior `sp4_review_promotion` tip at `5187987ebe24dedd12d1af2e5c3e7c9682d6f832` (kept purely for comparison until SP4-6 re-signoff).
- Prior `.verification/task9-seal.json` (`312` selectors, `sha256:a1bac62ddff931c0e259ee74e754018fe24b8e3948c326a5e75042c2df23ccd7`).
- Prior Python `3.14.3` JUnit (`5212 passed, 60 skipped`) & Python `3.11.9` stack-overflow trace + 3-batch diagnostic JUnit (`5212 passed, 60 skipped`).
- Prior M2 receipts (`docs/notes/sp4-5-m2-receipts/{native,fixture}-m2-receipt.json`) kept under their stated initial scope.

---

## Per-Finding Receipts (`F01`–`F19`)

Full 3-part 11-lens fix notes, sibling sweeps, dual-Python run logs, and behavioral mutant details reside in each stream's permanent record:

### Stream A · O9 & Daemon Wiring (`F01`–`F03` + Step 1 + Step 5.2 `I2-OS-01`)
- **Note:** [`docs/notes/2026-12-11-sp4-remed-stream-a.md`](2026-12-11-sp4-remed-stream-a.md)
- **Commits:** `fa74e48b` (merged `e82c4fe1`), plus Step 5.2 boundary fix `203f4ac6` (merged `78bbbc7e`)
- **Summary (`F01`–`F03`):**
  - `F01`: Added `default_review_profile_resolver` + `AuthorizedProfileBinding` wiring in `build_default_skill_review_service`, enforcing real native O9 receipt + matching `DEFAULT_OBSERVER_CHANNEL_ID` + `review_accepted_build_digests` (`0` spawns on missing/fixture/expired/drifted receipt, account, or config).
  - `F02`: Bound `probe_installed_host_version` (`host_version.py` + `adapters/os/host_probe.py`) to pinned physical executable identity (`cmd0`, non-junction/symlink), isolated empty scratch/data-root, non-daemon CWD, and bounded deadline.
  - `F03`: Enforced physical invocation-owned `input_dir` binding (`validate_invocation_input_dir_scope` + `scratch_pin.physical_id` check before lock), atomic `.tmp-<pid>-<hex>` stage handling with `<60s` grace pruning, and Step 1 `prelaunch_gate` spawn contract.
  - Step 5.2 (`I2-OS-01` & Acyclicity): Moved `pid_is_alive_os` (`ctypes` + `sys.platform`) from `adapters/harness/_receipt_verify.py` into `adapters/os/host_probe.py` (with POSIX `PermissionError -> True` fail-closed check) and switched `_pinned_exe_probe_handle` to `superbrain.adapters.os._o9_scratch_win32`, breaking the `adapters.os -> adapters.harness` cycle.
- **Verification & Mutants:** `126 + 1 + 12` passed dual-Python (`5/5` Round-5 mutants killed `rc=1`) and `394 passed, 4 skipped` `tests/architecture/` + `138 passed` host/daemon dual-Python + `pid_is_alive_os` mutant killed (`rc=1`). Dual review: `#670`/`#671` and `#723`/`#726`.

### Stream B · Review Admission, Provenance & Outcome Convergence (`F04`–`F10` + Step 4 `A+B`)

> **2026-12-21:** the final Codex review reopened the launch part of `F04`, `F08` and `F09` (S2-01 to S2-05). The owner
> approved a redesign that replaces the worker's separate launch check. Current behaviour and evidence:
> `docs/reviews/2026-12-21-sp4-review-launch-redesign-fix-note.md`. Closed 2026-12-22: the final code review of `5f372f2e` accepted this part.
- **Note:** [`docs/notes/2026-12-11-sp4-remed-stream-b.md`](2026-12-11-sp4-remed-stream-b.md)
- **Commits:** `6b354a1b` (merged `15cf3b03`), plus Step 4 `A+B` `prelaunch_gate` wire `71359b22` (merged `1a5b9c77`)
- **Summary (`F04`–`F10`):**
  - `F04`: Synchronized `prelaunch_gate` across owner/worker launch and right at `GuardedReviewRunner._invoke_spawn` `Popen` boundary (`0` spawns on mid-staging drift).
  - `F05`: Pinned `(event_ref, digest)` snapshot at admission (`filter_snapshot_to_pinned`) so late arrivals never leak into W1/W2 outbound prompts.
  - `F06`: Enforced full Event holder/ACL/expiry/tombstone/quarantine provenance alongside single `submit_episode` outcome predicate.
  - `F07`: Tightened `is_agent_skill_submission_payload` against legacy, null, pin-only, missing-`skill_ref`, and deep/corrupt payloads.
  - `F08`: Reserved live `(job_id, attempt)` quota atomically across UTC/restore paths (`_evaluate_live_quota`).
  - `F09`: Replaced raw `json.loads` pre-parse with lexical nesting-depth pre-check (`core._json_parse`) in `parse_review_output_v1` and released pre-launch reservations vs post-launch unknown settlement.
  - `F10`: Enforced unconditional `tx_verify_session_fence` in commit preconditions (`brain.db`, failing closed even if `sessions` absent).
- **Verification & Mutants:** `test_sp4_remed_b_review_flow.py` + `76` legacy SP4 tests + Step 4 `217 passed` dual-Python; `7/7` Stream B mutants + Step 4 `Popen`-boundary drift mutant killed (`rc=1`). Dual review: `#649`/`#650` and `#700`–`#702`.

### Stream C · Skill Promotion, Default Switch & Dormant Variants (`F11`–`F15`)
- **Note:** [`docs/notes/2026-12-11-sp4-remed-stream-c.md`](2026-12-11-sp4-remed-stream-c.md)
- **Commit:** `77b8f65f` (merged `99e4136e`)
- **Summary (`F11`–`F15`):**
  - `F11`: Surfaced `"pinned_variant_dormant"` warning in `prepare_task` when pinned variant is dormant.
  - `F12`: Enforced activated scripted-resource checks on proposed variant transitions.
  - `F13`: Preserved deterministic active variant ordering (`_skill_models.py`), valid `__owner__:<len>:<owner_id>:<proposal_id>` owner-scoped PK isolation (rejecting explicit empty/whitespace or reserved `__owner__:` `proposal_id`s), and cleared/dormant default-pointer semantics.
  - `F14`: Enforced `UNIQUE` idempotency (`skill_get_results`), atomic TX claim + mutual exclusion on batch approval/rejection (`__batch_reject__`), and owner scoping on default rejection.
  - `F15`: Enforced strict relative-path, duplicate operator digest, missing-revision high-risk, and digest-scoped (`(owner_id, proposal_digest)`) conflict guards.
- **Verification & Mutants:** `562 passed` dual-Python (`test_sp4_remed_c_promotion.py` + `test_sp4_skill_promotion.py`), earlier 10-file `623 passed, 1 skipped`, and `16/16` behavioral mutants (`M1`–`M16`) killed (`rc=1`). Dual review: `#694`/`#695`.

### Stream D · M2 Harness Fail-Closed Fidelity & Mid-Task Kill Driver (`F16`–`F18`)
- **Note:** [`docs/notes/2026-12-11-sp4-remed-stream-d.md`](2026-12-11-sp4-remed-stream-d.md)
- **Commits:** `ce91be51` (merged `80448580`), plus Step 5 Criterion 5a kill-driver & retry fix `363bd8b5` (merged `f4311368`)
- **Summary (`F16`–`F18`):**
  - `F16`: Blocked fixture/synthetic self-authorization and stale O9 build digests; fixed `run_claude_kill_mid_task` (`ClaudePrepareKillTracker` + `_extract_claude_stream_event_fields`) to correlate unique non-ambiguous `tool_use_id` across `assistant` `tool_use` (`mcp__superbrain__prepare_task`) and non-error `user` `tool_result` with `delivery_id`, tightened `_terminate_if_alive` (no `assert`, propagated `TimeoutExpired`, Win32 `returncode` + POSIX `os.kill` `SIGKILL` & `-SIGKILL` post-wait checks under single-owner rehearsal assumptions), bounded `McpStdioClient.call_tool` idempotent retries, and allowlisted failure diagnostics.
  - `F17`: Enforced candidate/session provenance and non-empty `session_ref` on pending fallback seams.
  - `F18`: Enforced strict `owner_id`, multi-row `ack_events` (`len == 1`), `revision_epoch` parity, and serialized `ack_events` across all `observed_behavior` blocks (`X` and `Y`, native and fixture).
- **Verification & Mutants:** `19 passed` dual-Python (`test_sp4_remed_d_m2.py` + `test_sp4_m2_rehearsal.py`), `7/7` Stream D mutants (`ce91be51`) + `10/10` Step 5 kill-driver mutants (`363bd8b5`) killed (`rc=1`), and live Windows `--mode native` + `--mode fixture` `passed=true` on `149250e7`. Dual review: `#667`/`#668` and `#748`/`#751`.

### Stream E · Gate Isolation, Deep JSON & LPT Sharding (`F19` + Step 4 Split/Calibration)
- **Note:** [`docs/notes/2026-12-11-sp4-remed-stream-e.md`](2026-12-11-sp4-remed-stream-e.md)
- **Commits:** `4add530c` (merged `b7a5d1b5`), plus Step 4 gate calibration `cfa03094` & 4-way split `8c5186c0` (merged `37a8647e`)
- **Summary (`F19` + Step 4):**
  - `F19`: Isolated `mypy.api.run` in `tests/adapters/test_durable.py` into a subprocess so Python `3.11.9` does not inherit `sys.setrecursionlimit(16384)` onto subsequent `_json` tests; added lexical JSON nesting-depth pre-check in `core/_json_parse.py` and `scripts/gate.py`.
  - Step 4: Converged `@sp4-test-author`'s zero-weakening 4-way split of `test_sp4_skill_promotion.py` (`EXACT_557_PARITY=True`) and calibrated `scripts/gate.py` `_HEAVY_FILE_COST_MS` (`255/262` files) so all `6` official Windows CI partitions complete well under `TEST_JOB_BUDGET_S = 300.0s`.
- **Verification & Mutants:** `337 passed, 2 skipped` (`F19`) and `315 passed, 2 skipped` (`Step 4`) dual-Python, `4` F19 probe/mutant checks killed (`rc=1` / `0xC00000FD`), `CAL_MUTANT_RC=1`, and official `6`-partition Py `3.11.9` & Py `3.14.3` gates all `< 300.0s` on `149250e7`. Dual review: `#600`/`#615` and `#716`/`#717`.
