# SP4 second hosted run: stale rerun artifacts and Windows budget — fix note

Date: 2026-12-21. Branch `sp4_review_promotion`, PR #4. Owner decision: "Làm vòng sửa" (fix the stale artifact,
recalibrate weights from both hosted runs, raise Windows to eleven partitions, then review, reseal, 3B, push and CI
variable).

## Hosted run 50741890732 at `b6ef9bf7`

- Ubuntu (two workers plus aggregate) and all macOS workers passed.
- Attempt 1 failures:
  - Windows 3.14 part 0/9 spent the 300 s budget (two shards timed out).
  - Windows 3.11 parts 3/9 and 8/9 each had one failing test, different from the two one-off failures of run
    50712261905.
  - The macOS benchmark was not accepted on either interpreter.
- Attempt 2 ("rerun failed jobs"):
  - Every rerun Windows worker passed (3.14 part 0 in 267.8 s).
  - The Windows 3.11 aggregate still failed: it consumed the attempt-1 artifact of part 3 (H1).
  - The macOS 3.14 benchmark passed, and the 3.11 one failed again.
- Windows 3.11 parts 1 and 2 passed, but took 289.3 s and 290.0 s (H2).

## H1: a rerun aggregate consumed a stale worker artifact

**Invariant:** Within one workflow run, a worker's artifact name identifies exactly one upload: its latest attempt.

**Fix:** Every `upload-artifact` step of the six gate jobs sets `overwrite: true`, which deletes the same-named
artifact before uploading. The canonical template `tests/architecture/ci_gate_jobs.txt` carries it, so the contract
test fails if any of them drops it.

**Evidence:** The run holds two `gate-worker-windows-3.11-part-3` artifacts: 17413445971 (attempt 1, rejected
receipt) and 17413019343 (attempt 2, accepted, 227.3 s). The attempt-2 aggregate reported the attempt-1 reasons.

**Residual:** `upload-artifact` deletes on a best-effort basis. If the deletion fails, the aggregate may again read the
older receipt. The PR cannot turn green that way: an older failing receipt fails the aggregate, and if an older
passing receipt hides a newer failure, the failed worker job itself is red.

**Sibling sweep:**
- All 18 uploads in the six gate jobs are covered: worker evidence, seal evidence, gate receipt, gate evidence and
  benchmark evidence.
- `windows-m1.yml` uploads are not read by any other job, so a stale duplicate there has no consumer. That workflow
  is pinned whole and is left unchanged.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Every upload in every gate job overwrites; no per-platform exception. |
| 5. Concurrency, shutdown, cutoffs | holds | A failed worker still fails its own check, independent of the aggregate. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | holds | The aggregate keeps its commit, partition-count and receipt checks, and the residual case above leaves at least one red check. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | fixed here | The behaviour of `overwrite` was checked in the upload-artifact documentation, including the best-effort deletion. The next rerun on GitHub is its first live test. |
| 10. Evidence and oracles | fixed here | Dropping `overwrite` or setting it false on a worker upload fails the canonical contract. |
| 11. The document agrees with itself | fixed here | The template and the workflow agree on every upload step. |

## H2: hosted Windows timing varies more than the calibration allowed for

**Invariant:** The partition count and weights leave every Windows job under 300 s on the slowest measured hosted
run, with the largest single file fitting in one shard.

**Evidence:** Hosted times for the same file moved by up to about 1.6x between the two runs. For example,
`test_sp4_skill_promotion_content_gate.py` took 135 s in the first run and up to 217 s in the second, and
`test_kernel_migration.py` went from 76 s to 113 s.

**Fix:**
- Windows moves from nine to eleven partitions (`ci.yml` matrix, names, gate arguments and two more aggregate
  downloads).
- Every parallel weight is recomputed from four Windows runs: hosted 50712261905 and 50741890732 (both attempts), and
  the local 3B runs at cf4541dd and 57f2fd9e. Each run and interpreter contributes its largest attempt.
- 121 weights rose and none fell. The largest are now `test_sp4_remed_d_m2.py` 227.2 s,
  `test_sp4_skill_promotion_content_gate.py` 216.7 s and `test_apply_backup_mode.py` 215.9 s.
- The in-gate floor oracle and its reviewed membership now cover 28 files.
- Two contract checks matched partition numbers one digit at a time, so `part-1` also matched `part-10`. They now
  compare exact artifact names.

**Predicted Windows job times** (measured file times of each hosted run, placed by the new plan, plus the largest
measured overhead of 53.5 s, and the largest serial phase of 39.4 s where a partition has serial tests):

| Partitions | Run 1, 3.11 | Run 2, 3.11 | Run 1, 3.14 | Run 2, 3.14 |
|---|---|---|---|---|
| 9 | 309 s | 309 s | 309 s | 287 s |
| 11 | 284 s | 270 s | 284 s | 284 s |

These are predictions from the largest observed overheads, so they lean high; the next hosted run decides the claim.

**Remaining risk:** one hosted file of about 217 s leaves roughly 30 s after overhead. If a later runner is slower
still, that file must be split; more partitions cannot help it.

**Sibling sweep:**
- Ubuntu (two partitions) passed, so its layout is unchanged.
- macOS (three partitions) workers passed; its aggregates failed only on the benchmark, which is separate (below).
- The local 3B uses the same eleven-partition layout.
- The gate's own aggregation reads partition numbers from receipts, so two-digit indices need no change there.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Workflow, aggregate, contract tests and floor table move to eleven together. |
| 5. Concurrency, shutdown, cutoffs | fixed here | The 300 s budget and per-test deadlines are unchanged; only placement and cell count change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | holds | The gate still refuses any job at or over 300 s. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | fixed here | Weights take the slowest of two hosted runs, rerun attempts included, and two local runs. |
| 10. Evidence and oracles | fixed here | The reconstruction script accepts only the pinned evidence and reproduces the table exactly (see "Codex R2 response"). |
| 11. The document agrees with itself | fixed here | The `gate.py` comment and the floor comments name the four runs and eleven partitions. |

## Out of scope, not claimed fixed

These need their own investigation:
- Windows 3.11 failures seen once each in the hosted runs. The last two passed on rerun; the first was in run
  50712261905 and did not recur in run 50741890732:
  - `test_f18_read_ack_single_field_mismatch_fails_across_x_and_y[ack_revision]`;
  - `test_r06_and_n4_online_policy_restore_reconciles_partial_journal_and_forwards_service_cls`;
  - `test_production_loopback_daemon_l0_l1_l2_served_receipt_read_ack_and_resume`.
- An Ubuntu 3.11 failure in run 50712261905 that did not recur:
  `test_m1_all_five_surfaces_end_to_end_daemon_mcp_operator_and_cli`.
- The macOS benchmark: its first wire sample reports `deadline_exceeded`. The benchmark step also failed
  intermittently on hosted macOS on 2026-12-06, and it runs again now because the macOS aggregates pass.

## Verification

- `pytest tests/architecture`: 412 passed, 4 skipped on Windows 3.14 and on 3.11.
- `ruff` clean; `mypy` clean on win32, linux and darwin; `lint-imports` 2 contracts kept.
- CI mutation battery: 26 of 26 caught, including a dropped or false `overwrite`, a missing `part-10` download and a
  matrix back at nine; both comment controls pass.
- Codex rerun R3 approved with two P3 wording findings, which stay open for the owner (see the R3 section).
- Reseal: `efd228c4`, 341 files, digest `sha256:7db8715f83d55ed627f3bfaa2541ad0a8f086ded31297d81d78e6ba76dadbcd4`.
- Local 3B at `efd228c4` in a clean checkout, eleven partitions: accepted on 3.11 and 3.14, 5356 passed and 60 skipped on
  each. Aggregate and benchmark accepted; the seal check passed before and after. The slowest partition step took 219 s on
  3.11 (part 10) and 235 s on 3.14 (part 6), on the local machine only.
- Hosted run 50767382188 at `247354ab`: attempt 1 failed on one Windows 3.11 test
  (`test_a1_1_lost_lease_ack_wakes_idle_doctor_daemon_and_settles`, 5 s wait) and on two macOS jobs that got no runner.
  With the owner's approval the failed jobs were rerun without a code change, and all of them passed except the macOS 3.11
  benchmark. That test stays an open intermittent risk; the slowest Windows gate step took 272 s.
- `overwrite` worked on the rerun: the artifact `gate-worker-windows-3.11-part-7` was replaced under the same name.
- The macOS benchmark is handled in `2026-12-21-sp4-json-depth-scan-cost-fix-note.md`.

## Codex R1 response (`docs/reviews/2026-12-21-sp4-hosted-rerun-codex-r1-review.md`)

> Superseded by the redesign in "Codex R2 response": the checks described in this section exist only in the script
> version committed at `728c8de8`.

All three findings are in the reconstruction script. The script corrected in that round still reproduces the committed table
exactly, so no weight changed.

### R1-F1 (P2): missing rerun attempts were silently accepted

**Invariant:** A run contributes only when its complete, expected attempt inventory is present, each attempt once.

**Sibling sweep:**
- Each of the four runs now declares its expected directories, and the directories on disk must equal that set.
- For run 50741890732 the 21 artifact ids GitHub lists are pinned per Python and partition.
- The other three runs have exactly one attempt per partition; the first hosted run had a single attempt.
- An attempt name may be read only once per run, so a copied attempt under another id is refused.
- Negative cases: attempt 1 missing, attempt 2 missing, an unexpected id, one attempt under both ids, and a flat
  directory beside the attempt directories.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Offline evidence script and documentation only; no durable state, store or outbound data. |
| 2. Restore, rollback, migration | not applicable | Offline evidence script and documentation only; no durable state, store or outbound data. |
| 3. Old binaries, old data | not applicable | Offline evidence script and documentation only; no durable state, store or outbound data. |
| 4. Every path to the same invariant | fixed here | The same inventory check runs for every run, before any arithmetic. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | fixed here | Attempts are identified by GitHub artifact id and by attempt name. |
| 7. Fail closed at limits | fixed here | A missing or extra directory stops the script. |
| 8. What actually left | not applicable | Offline evidence script and documentation only; no durable state, store or outbound data. |
| 9. The world outside the daemon | fixed here | The pinned ids come from the GitHub artifact listing of the run. |
| 10. Evidence and oracles | fixed here | Five negative cases exit 1. |
| 11. The document agrees with itself | fixed here | The script docstring states the inventory rule. |

### R1-F2 (P2): shard coverage accepted duplicate measurements

**Invariant:** Each parallel file and each testcase contributes exactly once per attempt, through one shard.

**Sibling sweep:**
- A repeated shard index, or a file named by two shards, is refused.
- A shard's JUnit must hold testcases of exactly the files on its command line, each testcase once.
- No shard report may be on disk beyond those of the exited shards.
- Partitions with fewer than four shards stay valid (indices 0..n-1).
- Negative cases: a duplicated shard step, a file on two shards, an unexpected report, and a testcase reported twice.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Offline evidence script and documentation only; no durable state, store or outbound data. |
| 2. Restore, rollback, migration | not applicable | Offline evidence script and documentation only; no durable state, store or outbound data. |
| 3. Old binaries, old data | not applicable | Offline evidence script and documentation only; no durable state, store or outbound data. |
| 4. Every path to the same invariant | fixed here | Shard index, file, testcase and report are each checked for uniqueness. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | fixed here | Any duplicate or unmatched measurement stops the script. |
| 8. What actually left | not applicable | Offline evidence script and documentation only; no durable state, store or outbound data. |
| 9. The world outside the daemon | not applicable | Evidence files only. |
| 10. Evidence and oracles | fixed here | Four negative cases exit 1. |
| 11. The document agrees with itself | fixed here | The script docstring states the exact-match rule. |

### R1-F3 (P2): the backup-mode split exception applied to post-split runs

**Invariant:** File attribution follows the source layout of the measured revision.

**Sibling sweep:**
- Each run declares whether it predates the split: cf4541dd and 50712261905 do; 57f2fd9e and 50741890732 do not.
- Moved-function attribution and shared timeout attribution apply only to the two pre-split runs.
- The exemption that let a part2 shard lack part2 testcases is gone; the exact-match rule of R1-F2 covers both files.
- `test_sp4_review_host_native_probe.py`, the other split file, was already separate in all four runs, so it needs no
  rule.
- Checks: a part2 shard holding only original-file testcases exits 1, and the timeout attribution line yields both
  files for a pre-split run and only the named file for a later one.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Offline evidence script and documentation only; no durable state, store or outbound data. |
| 2. Restore, rollback, migration | not applicable | Offline evidence script and documentation only; no durable state, store or outbound data. |
| 3. Old binaries, old data | fixed here | Old-layout handling is limited to the revisions that had the old layout. |
| 4. Every path to the same invariant | fixed here | Both the measurement and the timeout path use the same per-run flag. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | fixed here | After the split, a file without its own measurement or timeout is an error. |
| 8. What actually left | not applicable | Offline evidence script and documentation only; no durable state, store or outbound data. |
| 9. The world outside the daemon | not applicable | Evidence files only. |
| 10. Evidence and oracles | fixed here | One negative case and one direct check of the attribution line. |
| 11. The document agrees with itself | fixed here | The script docstring names the two pre-split runs. |

## Codex R2 response: redesign (`docs/reviews/2026-12-21-sp4-hosted-rerun-codex-r2-review.md`)

`calibration reconstruction script / 10. Evidence and oracles: round 8 (area total: 8)`

The rounds are CI R1 to R6 and rerun R1 and R2. The hard stop in `.agents/rules/stop-patching-redesign.md` applied from
CI R3 and was missed until now; the count line was also missing. Work stopped at this round and the owner chose the
simpler design on 2026-12-21, over removing the script or accepting the risk.

### R2-F1 (P2): renamed duplicate attempts bypassed inventory validation

**Invariant:** The weights are computed from exactly the reviewed evidence.

**Adversary:** None. The evidence is our own, and anyone able to edit it can also edit the weights. The script guards
against accidents: a missing, extra, mixed-up or altered file.

**Redesign:** The script no longer judges evidence. It pins one sha256 per run over the path and content of every
receipt and shard report it reads, then sums and compares with the table in `scripts/gate.py`. The 273-line validator
is replaced by about 70 lines.

**Sibling sweep:**
- Rerun R1-F1, R1-F2 and R2-F1 (missing, duplicated, renamed or copied attempts and reports) all change the digest.
- R1-F3 (the split layout) is a flag beside each pin.
- Earlier rounds' checks (commit, platform, interpreter, checkout, exit codes, reasons, manifest digests) were
  properties of the evidence. They cannot change without changing the digest.

**Protection given up:** The new script cannot tell good evidence from bad. The full validator accepted these exact
inputs, including the receipt-name check R2-F1 asked for, immediately before they were pinned. A later calibration
needs its own check of the new evidence before pinning it.

**Verification:**
- 265 weights recomputed, 0 differ from `scripts/gate.py`.
- The 111 local x 1.35 fallbacks are the same set the full validator derived from recorded timeouts.
- 42 altered-evidence cases exit 1, including both R2-F1 variants (copied attempt, with and without its receipt
  renamed). Two earlier cases now pass by design, because the script never reads what they add: an empty extra attempt
  directory, and a copy placed outside the evidence pattern. Neither adds a measurement.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Offline script; no durable state. |
| 2. Restore, rollback, migration | not applicable | Nothing is restored or migrated. |
| 3. Old binaries, old data | holds | The old single-file layout is a flag on the two pre-split runs; the pin fixes which runs those are. |
| 4. Every path to the same invariant | fixed here | All four runs, every attempt and both file kinds go through the one digest. |
| 5. Concurrency, shutdown, cutoffs | fixed here | Each file is read once; the bytes hashed are the bytes parsed. |
| 6. Authority, identity, scope | fixed here | Evidence is identified by content and relative path, not by names or fields inside it. |
| 7. Fail closed at limits | fixed here | Any digest mismatch exits before arithmetic. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | fixed here | Paths are compared with forward slashes; line endings are not converted, because bytes are hashed. |
| 10. Evidence and oracles | fixed here | 42 altered-evidence cases exit 1, and the table and fallback list equal those of the full validator. |
| 11. The document agrees with itself | fixed here | The script docstring, `gate.py` comment and this section state the same rule. |

## Codex R3: approved (`docs/reviews/2026-12-21-sp4-hosted-rerun-codex-r3-review.md`)

`calibration reconstruction script / 11. The document agrees with itself: round 9 (area total: 9)`

`b6ef9bf7..2eb401e5` is approved with two P3 wording findings. Because of the hard stop, the script is left as approved
and both findings stay open for the owner. Read the text with these two limits:

- **R3-F1.** Invariant: a verification claim covers only the entries compared. Exit 0 means the 265 parallel weights
  match. The one other table entry, serial-only `test_hook_deadline_gap.py`, is not compared. Sweep: the counts in this
  note already say 265.
- **R3-F2.** Invariant: the text states when evidence is checked. Each run's digest is checked before that run is
  processed, so a mismatch in a later run exits 1 after earlier runs were summed. No comparison is printed in that
  case. Sweep: the lens 7 row above ("before arithmetic") holds per run only.

Lenses 1 to 10 are unaffected, because neither finding changes behaviour; lens 11 is the one left open.

## Reconstruction script

```python
"""Recompute scripts/gate.py _HEAVY_FILE_COST_MS from the four pinned Windows runs and compare it with the table.

Usage, at the repository root: python calibrate.py <repo> <local-cf4541dd> <local-57f2fd9e> <hosted-50712261905>
<hosted-50741890732>. Exit 0 means the evidence is the pinned evidence and the table matches it exactly.

The evidence is identified by content only: PINNED holds, per run, sha256 over the sorted lines "<relative path>
<sha256>" of every attempt's receipt.json and junit-shard-*.xml. A missing, extra, moved, copied or edited file changes
the digest; files outside that pattern are never read. The script does not judge whether evidence is good: that was checked once, before pinning. New evidence
needs its own check and a new pin.

Weight = ceil_100(max(REFERENCE_CALIBRATION ms, every run and interpreter)). A run's value for a file is its largest
per-attempt JUnit sum; a file a hosted run never measured (its shard timed out) takes 1.35 x its largest local sum.
"""
import ast, collections, glob, hashlib, math, os, sys, xml.etree.ElementTree as ET

# (name, evidence directories, predates the test_apply_backup_mode.py split, sha256 of the evidence)
PINNED = (
    ("local 3B cf4541dd", "py3*/workers/part-*", True, "59edd899c17b02f3bf4d8daaedb487e0272786ff819a2983d90c2a49703ef83c"),
    ("local 3B 57f2fd9e", "py3*/workers/part-*", False, "d6650203378524126edb587bdc6c330ff22fa0617c6e2d161f5abeccd3943f45"),
    ("hosted run 50712261905", "win3*", True, "2b71abbfe88d5b88c3059c6c69cce863a30af026df1c0e77014f4759a8c79f2c"),
    ("hosted run 50741890732", "gate-worker-windows-*", False, "1eb0da165c37ef6b9801f9e2658bb5a3bad52043c2baf84c62050cb2ca91cd87"),
)
A = "tests/integration/test_apply_backup_mode.py"
P2 = "tests/integration/test_apply_backup_mode_part2.py"
repo, *roots = sys.argv[1:]


def tree(path):
    return ast.parse(open(f"{repo}/{path}", encoding="utf-8").read())


def table(path, name):
    return next(ast.literal_eval(n.value) for n in tree(path).body
                if isinstance(n, ast.AnnAssign) and n.target.id == name)


moved = {n.name for n in tree(P2).body if isinstance(n, ast.FunctionDef)}
reference = table("tests/architecture/test_sp4_remed_e_gate_f19.py", "REFERENCE_CALIBRATION")
weights = {f: row[0] for f, row in reference.items() if row[1]}  # files with parallel cases
local = collections.Counter()
for (name, where, presplit, pin), root in zip(PINNED, roots, strict=True):  # local runs first
    paths = [p for leaf in ("receipt.json", "junit-shard-*.xml") for p in glob.glob(f"{root}/{where}/attempt-*/{leaf}")]
    evidence = {os.path.relpath(p, root).replace(os.sep, "/"): open(p, "rb").read() for p in paths}
    lines = sorted(f"{path} {hashlib.sha256(data).hexdigest()}" for path, data in evidence.items())
    digest = hashlib.sha256("\n".join(lines).encode()).hexdigest()
    if digest != pin:
        sys.exit(f"{name}: evidence {digest} is not the pinned {pin}")
    attempts = collections.defaultdict(collections.Counter)
    for path, data in evidence.items():
        for case in ET.fromstring(data).iter("testcase") if path.endswith(".xml") else ():
            f = "tests/" + "/".join(case.get("classname").split(".")[1:3]) + ".py"
            if presplit and f == A and case.get("name").split("[")[0] in moved:
                f = P2
            attempts[os.path.dirname(path)][f] += float(case.get("time")) * 1000
    for py in ("3.11", "3.14"):
        prefixes = (f"py{py.replace('.', '')}/", f"win{py}-", f"gate-worker-windows-{py}-")
        cells = [sums for path, sums in attempts.items() if path.startswith(prefixes)]
        for f in weights:
            ms = max(sums[f] for sums in cells)
            if name.startswith("local"):
                local[f] = max(local[f], ms)
            elif not any(f in sums for sums in cells):
                print(f"{name} {py}: 1.35 x local for {f}")
                ms = local[f] * 1.35
            weights[f] = max(weights[f], ms)

current = table("scripts/gate.py", "_HEAVY_FILE_COST_MS")
wrong = {f: (current.get(f), w) for f, ms in weights.items() if current.get(f) != (w := math.ceil(ms / 100) * 100)}
print(f"{len(weights)} weights recomputed, {len(wrong)} differ from scripts/gate.py: {wrong}")
sys.exit(bool(wrong))
```
