# SP4 · Whole-Review Remediation & Re-Acceptance Ledger (`2026-12-10`)

- **Plan:** [`docs/superpowers/plans/2026-12-10-sp4-whole-review-remediation.md`](../../d:/ensemble-agents/Super-brain2/docs/superpowers/plans/2026-12-10-sp4-whole-review-remediation.md)
- **Baseline Branch / Tip:** `sp4_review_promotion` at `5187987ebe24dedd12d1af2e5c3e7c9682d6f832`
- **SP3 Merge Base:** `4f399307e099ecd7906bb7bfc094c5c22052c22b`
- **Skills:** `bug-proof-testing` (local skill + repo ledger; `dan/shared-brain` MCP binding remains unconfirmed per `2026-11-10` plan) + `skills/review-lens/SKILL.md` (11 lenses, 3-part fix notes)
- **Integration Coordinator:** `coordinator`
- **Independent Test Author:** `sp4-test-author`
- **Independent Reviewers:** `reviewer` (Stage-1 + test-seal custody) & `codex-reviewer` (Stage-2 Codex CLI `codex exec --sandbox read-only`)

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
| **F01** | P1 | A | `sp4-stream-a` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_a_o9_daemon.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F02** | P1 | A | `sp4-stream-a` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_a_o9_daemon.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F03** | P2 | A | `sp4-stream-a` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_a_o9_daemon.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F04** | P1 | B | `sp4-stream-b` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_b_review_flow.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F05** | P1 | B | `sp4-stream-b` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_b_review_flow.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F06** | P1 | B | `sp4-stream-b` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_b_review_flow.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F07** | P1 | B | `sp4-stream-b` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_b_review_flow.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F08** | P1 | B | `sp4-stream-b` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_b_review_flow.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F09** | P1 | B | `sp4-stream-b` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_b_review_flow.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F10** | P1 | B | `sp4-stream-b` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_b_review_flow.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F11** | P1 | C | `sp4-stream-c` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_c_promotion.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F12** | P1 | C | `sp4-stream-c` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_c_promotion.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F13** | P1 | C | `sp4-stream-c` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_c_promotion.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F14** | P1 | C | `sp4-stream-c` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_c_promotion.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F15** | P2 | C | `sp4-stream-c` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_c_promotion.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F16** | P1 | D | `sp4-stream-d` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_d_m2.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F17** | P1 | D | `sp4-stream-d` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_d_m2.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F18** | P2 | D | `sp4-stream-d` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_d_m2.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |
| **F19** | P1 | E | `sp4-stream-e` | `sp4-test-author` | `red_sealed` | `test_sp4_remed_e_gate_f19.py` | `da4610f6` (RED on `5187987`) | pending | pending | pending |

---

## Sealed Test Manifests (Retained Outside Implementer Edit Scope)

- Seal tool: `C:/Users/letru/.agents/skills/bug-proof-testing/scripts/test_lock.py` and `.verification/test_lock.py`
- Manifest output path (outside repo inputs): `C:/Users/letru/.gemini/antigravity/brain/c3b9a06f-88c1-428c-8aa7-b2fc16923deb/scratch/sp4-remediation-test-seal.json`
- Retained `v1` baseline digest (`sp4-reviewer` `#546`): `sha256:b95cf6581b5184b3efc7c9e5501613019d59e534ce1c881098e97130446b8b6b` (`310` files, `selectors: ["pyproject.toml", "tests"]`)
- Current `v9` Step 4 converged digest (`sp4-reviewer` `#718`, jointly authorized with `@sp4-codex` `#717` & `@sp4-test-author` `#710`/`#714`): `sha256:c8cb2fe3bb9d1a1672719311ca441367c08a3f96be18018da572b937d6d6cb2e` (`314` files, `selectors: ["pyproject.toml", "tests"]`; `v1`–`v8` history preserved in `sp4-remediation-test-seal.history.json`)
- Updated `.verification/task9-seal.json` digest (`$sp4ApprovedSealDigest`, `@sp4-reviewer` `#720`, jointly authorized `#716`/`#717`): `sha256:2e84ef85877a36b7e1345e719309471f119a60374d9603d7f2509e5821e89a44` (`334` files: `312` preserved selectors with updated `tests/adapters/test_durable.py`, `scripts/gate.py`, `tests/integration/test_sp4_skill_promotion.py`, `tests/support/sp4_promotion_fixtures.py` + `22` added SP4 `tests/`/`scripts/` selectors).

## Step 5 · Pre-Gate Local Topology & Budget Record (`2026-12-14`, Before Official Gate Runs)

Recorded prior to running official Step 5 sequential local Windows full gates per [`2026-11-10-super-brain2-parallel-development.md`](../superpowers/plans/2026-11-10-super-brain2-parallel-development.md#ngân-sách-full-gate) §Ngân sách full gate #2 and [`2026-12-10-sp4-whole-review-remediation.md`](../superpowers/plans/2026-12-10-sp4-whole-review-remediation.md) §5:

- **Previous Attempt Note (Superseded):** An earlier Py `3.11.9` local run on `701afb5e` used unpartitioned `--shards 8 --time-budget-s 600` (`receipt-701afb5e8e6e-cpython3.11.9-win32-febc7807b116.json`, `failed=1` on `I2-OS-01` + `test_package_graph_is_acyclic`, `600.312s` timeout under 8-worker Windows SSD contention + `117s` serial phase + unweighted `test_sp4_review_host_profile.py` / `test_sp4_remed_d_m2.py` / `test_sp4_review_admission.py`).
- **Official Step 5 Gate Topology (Superseding Local Unpartitioned Run):** Use the exact CI Windows 6-partition + `aggregate` + benchmark topology (`.github/workflows/ci.yml:142-358`) sequentially on BOTH Python `3.11` and Python `3.14` (`--partition 0/6..5/6` with strict default `TEST_JOB_BUDGET_S = 300.0` and default `--shards 4`, followed by `scripts/gate.py aggregate --partition-count 6 --expected-commit <CANDIDATE_SHA>` and `python -m tests.integration.test_kernel_performance`).
- **Scope & Invariant:** Zero relaxed budgets (`300.0s` enforced on every partition and aggregate), zero weakened tests, zero added skips/xfails, identical `334`-file `.verification/task9-seal.json` (`$sp4ApprovedSealDigest = sha256:2e84ef85877a36b7e1345e719309471f119a60374d9603d7f2509e5821e89a44`) verified before and after each Python's run.
- **Return Target (`SP5` backlog):** Keep local non-partitioned single-command `scripts/gate.py` below `300.0s` in SP5/test-speed backlog by optimizing the `32` serial tests (`116.951s`), `test_sp4_review_host_profile.py`, and `test_sp4_remed_d_m2.py`.

---

## Baseline Evidence (Pre-Remediation Historical Reference Only)

- Prior `sp4_review_promotion` tip at `5187987ebe24dedd12d1af2e5c3e7c9682d6f832` (kept purely for comparison until SP4-6 re-signoff).
- Prior `.verification/task9-seal.json` (`312` selectors, `sha256:a1bac62ddff931c0e259ee74e754018fe24b8e3948c326a5e75042c2df23ccd7`).
- Prior Python `3.14.3` JUnit (`5212 passed, 60 skipped`) & Python `3.11.9` stack-overflow trace + 3-batch diagnostic JUnit (`5212 passed, 60 skipped`).
- Prior M2 receipts (`docs/notes/sp4-5-m2-receipts/{native,fixture}-m2-receipt.json`) kept under their stated initial scope.

---

## Per-Finding Receipts (`F01`–`F19`)

*(Populated cleanly with RED, Fix/GREEN, Mutation, 3-part Fix Note, Sibling Sweep, and Dual-Review Verdict as each stream executes.)*
