# SP4 G2 fix note: deadline-cleanup probes and a target that was not yet running

Date: 2026-12-20. Base: `b5338901` (G1 calibration, seven Windows partitions, Codex R6 approved).
Revision history:
- R0 `c8fa90aa`.
- R1 `2180044c`, answering `docs/reviews/2026-12-20-sp4-g2-codex-r1-review.md`.
- R2 `af2f1322`, answering `docs/reviews/2026-12-20-sp4-g2-codex-r2-review.md`.
- R3 `f2358be8`, answering `docs/reviews/2026-12-20-sp4-g2-codex-r3-review.md`.
- R4 `68b392e1`, answering `docs/reviews/2026-12-20-sp4-g2-codex-r4-review.md`.
- R5 `8e0fe40f`, answering `docs/reviews/2026-12-20-sp4-g2-codex-r5-review.md` (Approve with findings, 3 P3).
- R6: this revision, answering `docs/reviews/2026-12-20-sp4-g2-codex-r6-review.md` (Approve with findings, 1 P3).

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
- Fixture evidence must be provably the attempt's own before it is used for anything, a retry decision included.
  Both recorded processes must be members of that attempt's own job, and the parent must predate its child. The
  file read must be the very file inspected. Identity evidence counts as absent only when the pinned inspection
  proves it absent.
- A known containment or cleanup failure keeps its own detail, whatever the identity evidence is. So does a survivor
  among the recorded identities, whatever the resume state or provenance.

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
   - `_fixture_tree_belongs_to_run(recorded, result)` holds when both recorded processes, parent and child, are
     among the identities that attempt's own job observed, and the parent's creation time strictly precedes the
     child's (R2, F2). Job membership rather than "is the root" allows a Windows Python launcher to be the observed
     root; the real runs record the venv `python.exe` child as the parent.
   - The check runs at two points:
     - in the retry loop, before the retry decision, so valid but foreign evidence is conclusive whatever the
       resume state (R3, F1);
     - in the verdict, where foreign evidence is reported as `fixture_tree_identity_mismatch`.
   - The fixture verdict is one decision sequence, `_fixture_deadline_verdict(result, recorded)` (R3, F3; R4, F1):
     1. a containment or cleanup failure the run reported keeps its own detail;
     2. fewer than two recorded identities: `missing_fixture_tree_identities`;
     3. any survivor among the run's and the recorded identities keeps its detail, observed before any resume or
        provenance verdict;
     4. an unenforced deadline: `deadline_not_enforced`;
     5. foreign evidence: `fixture_tree_identity_mismatch`;
     6. not resumed in full: `deadline_before_resume`;
     7. otherwise, the pass.
   - Real hosts keep `_evaluate_deadline_cleanup`, which the fixture no longer uses.
   - `_load_fixture_tree_identities_with_state` returns `missing`, `valid`, `invalid` or `unsafe`. Only `missing`
     comes from `PinnedScratchDir.inspect_regular_child_identity` proving absence. A pin or read failure is `unsafe`.
     So is a verified read whose physical identity differs from the inspected one, which means the file was
     replaced in between (R3, F2). Only `missing` may be "not ready"; `invalid` and `unsafe` are conclusive
     (R2, F3).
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
   - Gate weight for the new file: 34 720 ms, exactly 1.4× its standalone maximum. That maximum is 24 800 ms, the
     largest summed call time measured, at R3 (3.11, 24.74 s). At R5 the file has 19 cases (6 functions, one
     parametrized 13 ways); at R4 it had 17 and and measured 22.91 s (3.11) and 21.36 s (3.14). The maximum is kept, so nothing is
     lowered. The factor is recorded in `scripts/gate.py` and in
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
  reports `process_tree_survived`, because cleanup failures are checked before provenance.
- The scratch-pinning test `test_s2_r19_f3_temp_tree_records_verified_ids_without_reopen_and_ignores_malformed`
  pairs a failed cleanup (`timeout`) with a malformed identity file. Its detail assertion changed from
  `missing_fixture_tree_identities` to `timeout` (R3, F3). Its real checks are unchanged and still pass: the
  malformed file is neither recorded nor deleted, and the pin is opened exactly 3 times.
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
| 6 | Authority, identity and scope | fixed here: both recorded identities are bound to the attempt's own job, parent strictly first, before retry and verdict; the read file must be the inspected file; each attempt reads its own identity file |
| 7 | Fail closed at limits and on the unknown | fixed here: only proven absence is "missing"; invalid, unsafe, replaced and foreign evidence is conclusive before any retry; a known cleanup failure keeps its detail |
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

## Response to Codex R3 (Request changes)

| Finding | Invariant | Response |
|---|---|---|
| R3-F1 (P2): foreign identities could still authorise a fixture retry | Present foreign identity evidence is conclusive regardless of resume state | Fixed. Provenance is checked in the retry loop before the retry decision, and foreign valid evidence breaks out. The recovery test now publishes a well-formed pair that its partly resumed attempt observed: two real exited processes, created in order. New case `foreign_ids_partly_resumed`: one attempt, then `fixture_tree_identity_mismatch`. Mutation "no provenance before retry" fails. |
| R3-F2 (P2): physical identity could change between inspection and read | Evidence accepted and registered keeps the physical identity established at inspection | Fixed. The loader compares the inspected `PhysicalObjectId` with the verified read's; any difference, or a missing id, is `unsafe`, so nothing is registered. The state test substitutes a different object id with the same bytes and expects `unsafe`. Mutation "no physical continuity" fails. |
| R3-F3 (P2): missing identities masked a genuine cleanup failure | A known cleanup failure keeps its detail regardless of evidence availability | Fixed. The verdict checks the run's containment and cleanup failure first. `cleanup_failed` and the new `cleanup_failed_with_ids` expect `process_tree_survived`. The existing scratch-pinning test's detail assertion is now `timeout` (see the sweep). Mutation "missing masks cleanup" fails. |
| R3-F4 (P3): the recovery oracle bypassed the provenance checks | A positive recovery oracle supplies evidence that meets every provenance condition | Fixed. `_exited_pair()` supplies an observed, ordered pair. New case `equal_timestamps`: both identities observed with the same creation time, rejected with `fixture_tree_identity_mismatch`. Mutation "`<=` instead of `<`" fails. |

The extra blank line at the end of the archived R1 review is left as is: archived reviews are verbatim apart from
stripped trailing whitespace.

## Response to Codex R4 (Request changes)

| Finding | Invariant | Response |
|---|---|---|
| R4-F1 (P2): partial resume bypassed the recorded-survivor check | A survivor identified by fixture evidence keeps its cleanup detail regardless of resume state | Fixed. Following the reviewer's advice, the verdict is consolidated into `_fixture_deadline_verdict`, one ordered sequence; survivors are observed before any resume or provenance verdict. `test_fixture_deadline_verdict_precedence` covers 11 combinations: runner cleanup failed or uncontained, missing identities, a survivor when fully, partly or never resumed, a foreign survivor, unenforced, foreign partly resumed, own partly resumed, and pass. Mutation "resume verdict before survivors" fails 4 precedence cases (and the bounded-retry test). |
| R4-F2 (P3): recovery pair depended on PID allocation | A positive recovery oracle deterministically meets every identity constraint | Fixed. `_exited_pair()` keeps both processes alive, blocked on stdin, while it captures their identities. That guarantees distinct PIDs. It then drains both with a bounded `communicate`, and asserts distinct PIDs and strictly ordered timestamps. |

## Response to Codex R5 (Approve with findings)

| Finding | Invariant | Response |
|---|---|---|
| R5-F1 (P3): the uncontained precedence case did not exercise containment alone | Each independent rejection reason has an oracle that detects removal of its guard | Fixed. `runner_uncontained_cleanup_passed` keeps a passing cleanup and expects `job_containment_unavailable`; the combined case is renamed `runner_uncontained_and_failed`. Also added `survivor_runner_only`: a launcher that is observed but never recorded survives. That covers the reviewer's "observe only recorded identities" mutation. Mutations "drop the containment guard" and "observe recorded only" each fail one precedence case. |
| R5-F2 (P3): the pair helper could abandon cleanup after one timeout | Every subprocess a test helper creates gets bounded cleanup, even when another fails to exit | Fixed. Each process is reaped separately: `communicate(timeout=10)`, and on timeout `kill` then `wait(timeout=10)`. Strict ordering is now guaranteed by construction: the second process is respawned, at most 5 times, until its creation time is strictly later. Distinct PIDs come from both being alive at capture. |
| R5-F3 (P3): mutation count not reproducible | Verification claims name a reproducible mutation and its observed failures | Fixed. Moving the resume guard before the survivor observation fails 4 precedence cases: survivor partly resumed, survivor never resumed, survivor foreign, and foreign partly resumed. My run also failed the bounded-retry test, which is the fifth failure I had counted. The text now says so. |

## Response to Codex R6 (Approve with findings)

| Finding | Invariant | Response |
|---|---|---|
| R6-F1 (P3): a failing cleanup fallback could abandon the remaining processes | Every subprocess a test helper creates gets bounded cleanup, whatever happens while cleaning up another | Fixed. Each process's whole cleanup sequence (`communicate`, then on timeout `kill` and `wait`) runs in its own `try`. Errors are kept and the first is raised only after every process was attempted. Fault injection, with the first process timing out and then its `kill` raising `PermissionError`: 2 processes created, 2 cleanups attempted, and the error raised afterwards. |

## Verification

- RED (R0): with the probe at `b5338901`, all four probe tests failed. R1 mutations: host partial-resume retry, no parent binding, and retrying unreadable identities each fail at least one G2 test. R2 mutations: hosts retry a not-resumed process, parent-only binding, no parent-before-child ordering, unsafe treated as missing, and registering only the final file each fail at least one G2 test. R3 mutations: no provenance check before the retry decision, no physical-identity continuity, missing identities masking a cleanup failure, and `<=` timestamp ordering each fail at least one G2 test. R4 mutation: checking the resume state before survivors fails 4 precedence cases and the bounded-retry test. R5 mutations: dropping the containment guard from the verdict, and observing only the recorded identities, each fail one precedence case.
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
