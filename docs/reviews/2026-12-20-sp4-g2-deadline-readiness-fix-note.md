# SP4 G2 fix note: deadline-cleanup probes and a target that was not yet running

Date: 2026-12-20. Base: `b5338901` (G1 calibration, seven Windows partitions, Codex R6 approved).
Revision history:
- R0 `c8fa90aa`.
- R1 `2180044c`, answering `docs/reviews/2026-12-20-sp4-g2-codex-r1-review.md`.
- R2: this revision, answering `docs/reviews/2026-12-20-sp4-g2-codex-r2-review.md`.

Owner decision (2026-12-20): direction 1, "Ok". The probe separates "not ready" from "failed" and retries with a
bounded ladder of deadlines (1, 5, 20 s). The 300 s budget and every per-test deadline are unchanged.

## Finding

3B at `b5338901` passed on Python 3.11. Every partition finished under the budget; the longest job took 286 s.
On Python 3.14, partition 6/7 failed one test:
`tests/integration/test_sp4_review_host_profile.py::test_probe_fixture_passes_with_verified_parent_and_child_cleanup`.

- `_probe_fixture` returned `UNSUPPORTED` instead of `VERIFIED`.
- Standalone the probe passed 5/5. Under CPU load (24 busy processes on 12 cores) the first six runs all failed with
  `deadline_cleanup` / `missing_fixture_tree_identities`.
- While the fix was being tested, Python 3.11 showed a second form of the same defect: `spawn_failed`, raised
  because the deadline ran out while stdin was being prepared, before `Popen`.

## Root cause

**The deadline-cleanup probe started its deadline at spawn and judged every outcome as a cleanup verdict.**
- The fixture's deadline is 1 s. Within that second the hang parent must start Python, spawn its child and record
  both identities.
- On a loaded host the deadline fired first. Cleanup worked, but the probe had nothing to check it against, so it
  failed the probe.

**`spawn_bounded_process_observed` reported a deadline spent before `Popen` as `spawn_failed`.**
- That is the same code as a real `OSError`, so no caller could tell "nothing started yet" from "start failed".

**The real-host probes (Claude, Codex; deadline 0.25 s) share the class.**
- A target not yet resumed at the deadline is `deadline_before_resume`.
- A deadline spent before `Popen` was `spawn_failed`.
- Both were verdicts, never retried.

## Invariant

A deadline-cleanup probe concludes only from a run in which the target was running when the deadline fired, and
only from evidence of that same run. "Running" means started, resumed in full and, for the fixture, with its
process-tree identities recorded by the tree this attempt spawned. A run whose deadline ran out before that point
is inconclusive and may be retried, within a bound, but only if retrying cannot repeat an external effect:

- A real host is retried only when it provably never ran: nothing was created (`deadline_before_spawn`).
- Once a process exists, no observation proves that none of its threads ran. `ResumeThread` returning 0 means the
  thread was already running, and that is counted neither as resumed nor as suspended. So any created real host
  is conclusive (R2, F1).
- Fixture evidence must be provably the conclusive attempt's: both recorded processes are members of that
  attempt's own job, and the parent predates its child. Identity evidence counts as absent only when the pinned
  inspection proves it absent.

Every other outcome is conclusive and never retried: a cleanup failure, a spawn failure, missing containment, an
early exit, an unenforced deadline, or present but unreadable, invalid, uninspectable or foreign identities.

## Fix

1. **Distinct outcome for a deadline spent before `Popen`
   (`src/superbrain/adapters/harness/_process_tree.py`).** It now reports `deadline_before_spawn` instead of
   `spawn_failed`. A real `Popen` failure keeps `spawn_failed`.
2. **The review runner (`src/superbrain/adapters/harness/review_profile.py`)** treats `deadline_before_spawn` like
   `spawn_failed`: an early, not-spawned outcome (`spawned=False`, fallback reason `deadline_before_spawn`). Without
   this, the new code would fall through to the "spawned" branch.
3. **Probe classification (`scripts/probe_o9_hosts.py`).**
   `_deadline_target_not_ready(result, *, identities_ready, side_effect_free=False)` returns True only for
   retry-safe outcomes:
   - for every caller: `deadline_before_spawn`, with no exit code and no observed identities;
   - with `side_effect_free`, used only by the fixture, which has no external effect: a clean, enforced deadline
     (containment established, cleanup passed, `timed_out`, no exit code) that fired before the target was resumed
     in full or before its identities were recorded (R1, F1; R2, F1).
4. **Bounded retries (`scripts/probe_o9_hosts.py`).**
   - `_probe_fixture` runs the hang tree with deadlines `_FIXTURE_DEADLINE_LADDER_S = (1.0, 5.0, 20.0)` and stops at
     the first conclusive run. An idle host still takes about 1.6 s.
   - Each fixture attempt has its own identity file (R1, F2): attempt 1 keeps `hang_tree_pids.json`, and attempts 2
     and 3 pass `hang_tree_pids-2.json` and `hang_tree_pids-3.json` as an extra argument to the runner script.
   - A passing verdict needs both recorded processes, parent and child, to be among the identities that attempt's
     own job observed, and the parent's creation time to precede the child's. Otherwise the verdict is
     `fixture_tree_identity_mismatch` (R2, F2). The check runs after the cleanup evaluation, so a real cleanup
     failure keeps its own detail, `process_tree_survived`. Job membership rather than "is the root" allows a
     Windows Python launcher to be the observed root; the real runs record the venv `python.exe` child as the
     parent.
   - `_load_fixture_tree_identities_with_state` returns `missing`, `valid`, `invalid` or `unsafe`. Only `missing`
     comes from `PinnedScratchDir.inspect_regular_child_identity` proving absence. A pin or read failure is `unsafe`.
     Only `missing` may be "not ready"; `invalid` and `unsafe` are conclusive (R2, F3).
   - Every attempt's valid identity file is registered with the temp tree before the retry decision, so workspace
     cleanup can remove it (R2, F4).
   - `_probe_claude_openrouter` and `_probe_codex_cli` retry only `deadline_before_spawn`, up to
     `_HOST_DEADLINE_ATTEMPTS = 3` times, always at 0.25 s. A deadline probe that created a process may have issued
     one request; it is never repeated.
5. **Test placement and gate cost.**
   - The new oracle tests live in `tests/integration/test_sp4_g2_deadline_readiness.py`, a separate scheduling unit.
     Adding about 12 s to `test_sp4_review_host_profile.py` would have pushed its partition (286 s on 3.11) to the
     budget.
   - Only the runner test sits in the host-profile file, for its fixtures; it takes under 0.1 s.
   - Gate weight for the new file: 31 500 ms, exactly 1.4× its standalone maximum. That maximum is 22 500 ms, the
     summed call time of its 6 cases at R2 (3.11). The factor is recorded in `scripts/gate.py` and in
     `REFERENCE_CALIBRATION`.
6. **Calibration refresh.**
   - The 3B run at `b5338901` measured 28 files above their `819ae93d` reference by more than 2 s, run-to-run
     contention noise among them. Examples: `host_profile` 226.4 s against 215.4 s, `test_cas.py` 10.0 s against
     5.9 s.
   - `REFERENCE_CALIBRATION` is now the maximum over both runs, `819ae93d` and `b5338901`, Python 3.11 and 3.14 each.
   - 17 parallel estimates fell below that floor and were raised. Nothing was lowered.
   - Schedule prediction on the `b5338901` measurements with the G2 file at its R2 weight: worst job 295 s (3.11)
     and 285 s (3.14). The model over-predicted partition 6 on 3.11 by 9 s (295 predicted, 286 measured).

## Sibling sweep

- `spawn_bounded_process_observed` callers:
  - the review runner (fixed, item 2);
  - the three probe deadline runs (fixed, items 3 and 4);
  - the legacy wrapper `spawn_bounded_process`. It maps any uncontained or failed-cleanup result to
    `rc=None`. Its callers are run-to-completion steps (fixture positive and adversarial runs at 10 s; host version
    at 2 s; host positive and adversarial runs at 60 s). There, a run that did not finish is a failed step and fails
    closed. Unchanged.
- Other early returns in `spawn_bounded_process_observed`: invalid input raises; non-win32 returns
  `job_containment_unavailable`, which is conclusive. Neither is a deadline outcome. Unchanged.
- `deadline_before_resume` (the target was created but not resumed in full). For the fixture it is not ready. For
  a real host it is conclusive in every form, including "no thread resumed", because `ResumeThread` returning 0
  (already running) is counted neither way (R2, F1). The Windows resume helper is unchanged; the probe no longer
  relies on `process_resumed=False` as proof of non-execution.
- The fixture's scratch state between attempts. R0 claimed that a written identity file prevents a retry. That was
  wrong (R1, F2): a partly resumed attempt can publish identities and still be retried. Now:
  - each attempt reads only its own file;
  - a pass requires both recorded identities to be members of that attempt's job, parent first (R2, F2). This is
    the guard that matters; per-attempt naming is defence in depth;
  - only proven absence is "missing" (R2, F3);
  - every valid file is registered for cleanup (R2, F4).
  The pin-open count of the existing scratch-pinning test (3) still holds, because a cleanup failure is not retried.
  The existing survivor negative control (`test_probe_fixture_fails_when_child_process_survives_win32`) still
  reports `process_tree_survived`, because provenance is checked only after a passing cleanup.
- Other identity consumers: `_load_fixture_tree_identities` (the legacy, identities-only reader) keeps its
  behaviour through `_load_fixture_tree_identities_with_id`, which is now a thin wrapper over the stateful loader.
- Vocabulary: no schema or document enumerates spawn detail codes. `spawn_failed` appears only in
  `review_profile.py` and in one test fake, which is still valid.
- Calibration oracle: the new test file has a reference entry (provenance stated); the on-disk equality holds.

## Lens table

| # | Lens | Status |
|---|---|---|
| 1 | Crash between two durable steps | not applicable: the probe writes its receipt once at the end; retry identity files are temp-tree state, each registered for cleanup |
| 2 | Restore, rollback and migration rewind state | not applicable: no stored state; receipts carry the final attempt's detail |
| 3 | Old binaries, old data, version fences | holds: old receipts never contain `deadline_before_spawn`; the runner accepts both codes |
| 4 | Every path to the same invariant | fixed here: fixture probe, both real-host probes, the review runner, the legacy wrapper (checked, fail closed) |
| 5 | Concurrency, shutdown and cutoffs | fixed here: the defect is a cutoff that fired before readiness under load; bounded ladder (≤ 26 s fixture; 3 × 0.25 s hosts); budget and per-test deadlines unchanged |
| 6 | Authority, identity and scope | fixed here: a fixture pass binds both recorded identities to the attempt's own job and requires parent-before-child; each attempt reads its own identity file |
| 7 | Fail closed at limits and on the unknown | fixed here: only proven absence is "missing"; invalid, unsafe and foreign evidence is conclusive; cleanup failure, spawn failure and missing containment stay conclusive |
| 8 | What actually left, and to whom | fixed here: a real host is retried only when no process was created, so a request can never be repeated; the test docstring states that an executed deadline probe may issue one request |
| 9 | The world outside the daemon | fixed here: a loaded host (CI shards, a busy workstation) no longer fails a correct containment |
| 10 | Evidence and oracles | fixed here: RED/GREEN tests for each change, a reproduction under load before and after (6/6 fail, then 8/8 pass), per-file revert probes |
| 11 | The document agrees with itself | fixed here: probe constants, docstrings, test docstrings, gate comment and the reference provenance agree with this note |

## Response to Codex R1 (Request changes)

| Finding | Invariant | Response |
|---|---|---|
| F1 (P1): real-host retries can repeat a model invocation | A retry must not repeat an externally observable action unless the previous attempt provably could not have performed it | Fixed. The host classifier retries only `deadline_before_spawn` or a target with no resumed thread. A partly resumed host is conclusive (`deadline_before_resume`). Tests: the classifier truth table (partial resume False for hosts, True only with `allow_partial_resume`), and a `partly_resumed` case in the host test (one call, final). Mutation "retry partial resume for hosts" fails both. |
| F2 (P1): fixture retries can accept identities from an earlier attempt | A cleanup verdict uses identities of the exact tree the conclusive attempt exercised | Fixed. Per-attempt identity files; parent binding to the attempt's observed identities (`fixture_tree_identity_mismatch`); present but unreadable is conclusive. Tests: recovery after a partly resumed attempt that published stale identities (the real final attempt verifies); `stale_ids` (an exited process's identities, rejected with the mismatch); `unreadable_ids` (one attempt only). Mutations "no binding" and "retry unreadable" each fail. Real runs on both Pythons still verify (the root identity matches the recorded parent). |
| F3 (P2): the loaded-host test was timing dependent | A regression oracle accepts every valid execution of the retry policy | Fixed. Not-ready attempts are injected deterministically: never resumed; identities unrecorded; partly resumed with stale identities. The final attempt is a real tree. The assertion accepts any ladder prefix longer than the faked attempts, so a loaded host may use a spare rung. The test patches a shorter ladder `(0.5, 0.75, 5.0, 20.0)` for speed; the real ladder `[1, 5, 20]` is asserted by the bounded test. |
| F4 (P3): calibration metadata | Calibration metadata matches its measurements, case counts and factor | Fixed. 5 cases; standalone maximum 18 900 ms; weight exactly 1.4×, 26 460 ms. |

## Response to Codex R2 (Request changes)

| Finding | Invariant | Response |
|---|---|---|
| F1 (P1): an already-running thread could be classified as never resumed | A real-host retry requires positive evidence that the preceding invocation could not have executed | Fixed. A real host retries only `deadline_before_spawn`, the one state with no process at all. Every created process is conclusive, whatever the resume counters say. Tests: the truth table (every created form is False for hosts); the host test's `never_resumed` case is now final after one call, and `never_spawned` uses three calls. Mutation "hosts retry not-resumed" fails both. |
| F2 (P2): child identity provenance | Every identity supporting a fixture pass belongs to the conclusive attempt's tree | Fixed. Both recorded identities must be members of the attempt's own job, and the parent must predate the child (`fixture_tree_identity_mismatch`). The check runs after cleanup evaluation, so survivors keep `process_tree_survived`. Tests: `current_parent_stale_child`, `swapped_roles`, `stale_ids`. Mutations "parent-only binding" and "no ordering" each fail. Real runs verify on both Pythons: the recorded venv `python.exe` pair is in the job after the launcher root. |
| F3 (P2): an inaccessible file could be classified as absent | Retry is permitted only when absence is established | Fixed. The stateful loader uses `inspect_regular_child_identity`; only its `missing` is missing. Pin or read failures are `unsafe`. Tests: `test_identity_state_is_missing_only_when_absence_is_proven` (absent, garbage, directory, and pin failure → `unsafe`) and the `uninspectable_ids` probe case (one attempt). Mutation "unsafe treated as missing" fails. |
| F4 (P3): earlier identity files omitted from cleanup | Each verified file a retry creates stays accounted for until cleanup | Fixed. Every valid file is registered before the retry decision. The recovery test spies on registration and requires the stale attempt's file and the final one. Mutation "register final only" fails. |
| F5 (P3): docstring claimed zero model calls | Documentation states only what the implementation guarantees | Fixed. The module docstring states the non-repetition guarantee and that an executed deadline probe may issue one request. The probe comment was updated too. |

## Verification

- RED (R0): with the probe at `b5338901`, all four probe tests failed. R1 mutations: host partial-resume retry, no parent binding, and retrying unreadable identities each fail at least one G2 test. R2 mutations: hosts retry a not-resumed process, parent-only binding, no parent-before-child ordering, unsafe treated as missing, and registering only the final file each fail at least one G2 test.
- Per-file reverts:
  - `_process_tree.py` reverted: the `deadline_before_spawn` test fails, and so does the fixture-retry test (with
    `spawn_failed`, the 3.11 form).
  - `review_profile.py` reverted: the runner test fails.
- Under 24 CPU burners: 8/8 `VERIFIED`. Before the fix, the same load failed the first 6 of 6.
- The fixture-retry test passed five times in a row on 3.11.
- `tests/architecture`, the G2 file and the host-profile file: 555 passed, 4 skipped on 3.14 and 3.11.
- `ruff check src tests scripts`: clean.
- `mypy` with `--platform` win32, linux and darwin (685 files): clean.
- lint-imports: 2 kept, 0 broken.
- `src` files stay under 600 lines: `_process_tree.py` 573, `review_profile.py` 583.
- Remaining before acceptance: Codex review, then reseal (adding the new test file to the task9 selectors), then 3B
  on both Pythons.
