# SP4 hosted gate budget on all three platforms — fix note

Date: 2026-12-21. Branch `sp4_review_promotion`, PR #4. Owner decisions:
- Split `test_apply_backup_mode.py` and move Windows to nine partitions ("Ok").
- Partition Ubuntu into two workers plus an aggregate, and macOS into three ("Ok").

> Superseded in part by `2026-12-21-sp4-hosted-rerun-fix-note.md`: Windows now has eleven partitions, and the weights
> and reconstruction script there replace the ones below, which describe the nine-partition table sealed at `57f2fd9e`.

## Finding (hosted run [50712261905](https://github.com/letruongdan/Super-brain2/actions/runs/50712261905) at `3f7e41e0`)

Several jobs spent the 300 s budget. The worst cell per platform:
- **windows-2022:** partition 1 on 3.11, and partition 2 on both interpreters. The shard holding
  `test_apply_backup_mode.py` timed out at its roughly 248 s shard timeout, because that file alone exceeded a hosted
  shard.
- **ubuntu-latest:** the single unpartitioned job, on both interpreters.
- **macos-latest:** part 1/2 on 3.11.

The local 3B had passed with every job within budget. Hosted runners are slower for most files, but not uniformly.

## Invariant

Every hosted and local gate job must fit its 300 s budget. That requires that no single scheduled file exceeds a
shard's timeout, and that the cell count per platform gives each partition room on the slowest environment it runs on.

## Fix

1. **Split `test_apply_backup_mode.py`.** Its 78 test functions go into two time-balanced halves: 35 stay, 43 move
   verbatim to `test_apply_backup_mode_part2.py`. Measured local in-gate sums at cf4541dd, max over 3.11 and 3.14:
   104.1 s and 100.6 s (inputs and weights in item 4). The split was planned on per-test estimates of about 109 s each;
   that planning estimate is superseded by these measurements.
   - The new file imports the 24 module-level helpers it needs from the original, plus the `e2e` fixture from the
     copied header.
   - All 99 definitions are byte-identical; there are 288 cases in total (119 + 169).
   - The Windows M1 portability suite list and `test_t9_ci_seal.py` name the new file.
2. **Windows: nine partitions** (`ci.yml` worker matrix, worker and aggregate `--partition` and `--partition-count`,
   and two more aggregate downloads). `test_gate_receipt.py` pins this with the owner decision.
3. **Ubuntu: two partitioned workers plus an aggregate.** These are `gate-ubuntu-worker` and `gate-ubuntu-aggregate`,
   mirroring the macOS jobs and replacing the single `gate` job. **macOS: three partitions.** The CI contract tests
   (`test_gate_receipt.py`, `test_t9_ci_seal.py`, `test_t9_ci_checkout_bytes.py`) now check the same worker/aggregate
   contract on all three platforms.
   - `main` has no branch protection or rulesets, so renamed checks break no required check.
4. **Hosted-calibrated weights**, revised after Codex CI R1-F3 so the rule reproduces every value.
   - The weight is computed per interpreter (3.11, 3.14) by summing each file's JUnit testcase times in two sources:
     - (a) the hosted windows-2022 gate workers of run 50712261905, or, for a file that wrote no hosted JUnit there
       because its shard timed out, its local sum x 1.35;
     - (b) the local 3B workers at cf4541dd.
   - Weight = ceil to 100 ms of max(`REFERENCE_CALIBRATION` ms, max over interpreters of (a), max over interpreters
     of (b)).
   - Both runs predate the split, so testcases of `test_apply_backup_mode.py` are attributed to the part2 file by moved
     function name.
   - Files without parallel cases keep their weight, and serial weights are unchanged.
   - The script below regenerates all 265 computed entries exactly.
   - The SW9-7 placement oracle pins the four weights it was derived from, so it tests the algorithm rather than the
     calibration.
   - A new in-gate floor oracle pins the 24 budget-critical weights (R1-F4).

   Split-file inputs (ms, local in-gate sums; neither file has hosted JUnit, because the shard holding the original
   file timed out in run 50712261905):

   | File | 3.11 local | 3.14 local | x 1.35 max | Reference | Weight |
   |---|---|---|---|---|---|
   | `test_apply_backup_mode.py` | 101 464 | 104 091 | 140 523 | 73 800 | 140 600 |
   | `test_apply_backup_mode_part2.py` | 95 565 | 100 612 | 135 826 | 66 300 | 135 900 |

   For comparison, the host-profile pair, which has hosted JUnit, takes (b) because its local in-gate time dominates:
   `host_profile` 186 734 (3.11) gives 186 800; `native_probe` 67 631 (3.11) gives 67 700.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Scheduling, weights and CI layout; no durable state. |
| 2. Restore, rollback, migration | not applicable | No store. |
| 3. Old binaries, old data | not applicable | No payload or schema change. Aggregation verifies the partition count each worker receipt declares, so a 7-partition receipt cannot pass a 9-partition aggregate. |
| 4. Every path to the same invariant | fixed here | Every hosted gate path was swept: Windows workers 0–8 and their aggregate, the Ubuntu workers 0–1 and their aggregate (new), and the macOS workers 0–2 and their aggregate. The Windows M1 portability job runs a suite list, not a timed gate, and it gains the new part2 file. The local 3B runs the Windows nine-partition layout. |
| 5. Concurrency, shutdown, cutoffs | fixed here | The 300 s job budget and the per-test deadlines are unchanged. Only the placement of whole files and the number of cells change. The worst single file on Windows (`test_sp4_remed_d_m2.py`, 207 s hosted) stays below a shard timeout of about 248 s, with no further split. |
| 6. Authority, identity, scope | not applicable | No authority path. The seal and CI variable are handled separately: reseal, then the CI variable update after the 3B pass. |
| 7. Fail closed at limits | holds | The gate still refuses any job over 300 s. Under the G1 oracle every weight stays at or above its local reference; the new weights are maxima. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | holds | Hosted runner speed varies per file (host_profile: 63 s hosted vs 187 s local in-gate). Each weight takes the maximum of both environments' measurements. For files whose hosted shard timed out, the hosted term is an estimate (local x 1.35), not a measurement, so it can under-weight such a file on hosted until the next hosted run measures it. |
| 10. Evidence and oracles | fixed here | Predictions use the hosted JUnit of run 50712261905 and the local JUnit of the 3B run at cf4541dd. Windows, nine partitions: hosted worst about 279 / 272 s and local worst about 255 / 281 s (3.11 / 3.14). macOS, three partitions: about 233 / 205 s. Ubuntu, two partitions: about 263 / 270 s. All of these are predictions; the claim rests only on the fresh 3B receipts and the next hosted run. |
| 11. The document agrees with itself | fixed here | The `gate.py` comment states the recalibration rule. The f19 comment says the weights are not derived from its table alone. The CI contract tests name the owner decision of 2026-12-21. |

## Verification

- `pytest tests/architecture`: 407 passed, 4 skipped on Windows 3.14 and on 3.11 (after the R1 and R2 fixes).
- WSL Linux, on the changed test files plus the gate/CI architecture tests: 507 passed, 171 skipped on 3.14 and on
  3.11.
- Both `apply_backup_mode` files standalone on Windows:
  - 3.11: 119 passed, and 167 passed + 2 skipped.
  - 3.14: the same counts.
- `ruff check` clean. `mypy` clean on win32, linux and darwin (687 files). `lint-imports`: 2 contracts kept.
- CI layout mutations: the contract tests fail on each of these:
  - macOS back to two partitions;
  - Ubuntu missing its part-1 download;
  - after R1-F2: aggregate `needs` removed, a download pinned to Python 3.10, a worker artifact renamed, `false` added
    to the aggregate `if`, a swapped download destination, `--expected-commit` removed, and a duplicated download.
- Pending:
  - reseal;
  - local 3B with nine Windows partitions on 3.11 and 3.14;
  - push;
  - after the 3B pass, the `T9_TEST_SEAL_R19_SHA256` update;
  - the next hosted run, which decides the timing claim on all three platforms.

## Reconstruction script

```python
"""Rebuild scripts/gate.py _HEAVY_FILE_COST_MS (2026-12-21 hosted recalibration). Fails closed on incomplete inputs.

Usage: python calibrate.py <repo> <local-dir> <hosted-dir>
- <local-dir>: the local 3B evidence of cf4541dd, laid out py311/ and py314/ with workers/part-<p>/attempt-*/, p = 0..6.
- <hosted-dir>: the gate-worker-windows-<py>-part-<p> artifacts of CI run 50712261905, each extracted into its own
  directory named win<py>-<p> (for example win3.11-0), p = 0..6.
Every partition directory holds exactly one attempt-*/ with the gate's receipt.json. Before any arithmetic the
script checks, per receipt: interpreter, partition index and count; an accepted environment, a clean tree whose
commit and tracked, config and lock digests are unchanged from start to end, and a CPython of the requested minor
version whose executable and package are exactly the .venv python and src package of the one superbrain-gate-*
checkout that every step ran in and uv synced (--project); that every reason is one the gate
writes for test failures, report-free timeouts or the spent budget (ALLOWED_REASONS); the commit (local: cf4541dd, accepted, no
reasons; hosted: win32 at 88fcb497, GitHub's merge of 3f7e41e0 into main that run 50712261905 tested); and that
every pytest shard step either exited 0 (no reason naming it) or 1 (only "exited with 1") (its junit-shard-<k>.xml
present and equal to the receipt's evidence manifest digest; the gate's own inventory check passed), or is a
report-free timeout: exit code null, exactly the receipt reasons "timed out", "pytest wrote no JUnit report" and
"inventory ... differ", and no junit-shard-<k>.xml on disk or in the manifest.
Per interpreter, JUnit testcase time is summed per file (testcases of test_apply_backup_mode.py whose function was
moved are attributed to test_apply_backup_mode_part2.py by function name). A file named on the command line of an
exited shard must have testcases in that shard's JUnit. The hosted term is the hosted sum (a measured zero counts);
local sum x 1.35 only for a file named on the command line of a timed-out hosted shard; anything else is an error.
Weight = ceil_100(max(reference ms, max over interpreters of the hosted term, max over interpreters of the local
sum)). Files without parallel cases keep their current weight (they are not emitted).
"""
import ast, collections, glob, hashlib, json, math, ntpath, os, re, sys, xml.etree.ElementTree as ET

repo, local_dir, hosted_dir = sys.argv[1:4]
PARTS, PYS, LOCAL_COMMIT = 7, ("3.11", "3.14"), "cf4541dd10b4f6d481835ccbe9dc035de483c1d4"
# CI run 50712261905 (pull_request, head 3f7e41e0) tested GitHub's merge of 3f7e41e0 into main 25d22f23:
HOSTED_COMMIT = "88fcb497a459cb7bfd997cf3aadcc25aae38b39d"
# Every receipt reason the gate may write without voiding the timings it accepts; anything else stops the script.
ALLOWED_REASONS = (
    r"phase pytest-shard-[0-3] exited with 1", r"phase pytest exited with 1", r"\d+ tests did not pass, first: .*",
    r"phase pytest-shard-[0-3] timed out", r"phase pytest timed out",
    r"junit pytest-shard-[0-3]: pytest wrote no JUnit report",
    r"inventory pytest-shard-[0-3]: JUnit node IDs differ from this shard's collected IDs",
    r"phase pytest-serial not started: the 300s test-job budget was spent",
    r"the test job took [\d.]+s, at or over the 300\.0s aggregate budget",
)
# Consequences of a missing timed-out report, allowed only in a partition that has a report-free timeout.
TIMEOUT_CONSEQUENCES = (
    r"JUnit test IDs do not match the collected inventory", r"outcome counts sum to \d+, inventory has \d+",
    r"outcome keys differ from the inventory \(missing .*\)",
)
A = "tests/integration/test_apply_backup_mode.py"; P2 = "tests/integration/test_apply_backup_mode_part2.py"
moved = {n.name for n in ast.parse(open(f"{repo}/{P2}", encoding="utf-8").read()).body
         if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")}

def fail(msg):
    sys.exit(f"calibrate: {msg}")

def file_of(case_id):
    f, name = case_id.split("::", 1)
    return P2 if f == A and name.split("[")[0] in moved else f

def attempt(where, py, p, local):
    found = glob.glob(f"{where}/attempt-*/")
    if len(found) != 1:
        fail(f"{where}: expected exactly one attempt-*/ directory, found {len(found)}")
    att = found[0]; r = json.load(open(f"{att}/receipt.json", encoding="utf-8"))
    tag = f"{'local' if local else 'hosted'} {py} part {p}"
    if (r["requested_python"], r["partition"]["index"], r["partition"]["count"]) != (py, p, PARTS):
        fail(f"{tag}: receipt is for {r['requested_python']} part {r['partition']['index']}/{r['partition']['count']}")
    if local and (not r["accepted"] or r["resolved_commit"] != LOCAL_COMMIT or r["reasons"]):
        fail(f"{tag}: local receipt not accepted at {LOCAL_COMMIT}")
    if not local and (r["resolved_commit"] != HOSTED_COMMIT or r["platform"] != "win32"):
        fail(f"{tag}: hosted receipt is not win32 at {HOSTED_COMMIT}")
    start, end, interp = r["start"], r["end"], r["interpreter"]
    if not (r["environment"]["accepted"] and start["tree_clean"] and end["tree_clean"]
            and start["commit"] == end["commit"] == r["resolved_commit"]
            and all(start[key] == end[key] for key in ("tracked_digest", "config_digest", "lock_digest"))):
        fail(f"{tag}: environment or source identity not verified unchanged")
    # The gate's checkout is the one directory every step ran in and uv synced (--project); the interpreter and the
    # imported package must be exactly its .venv python and its src package, compared as normalized Windows paths.
    norm = lambda path: ntpath.normcase(ntpath.normpath(path))  # noqa: E731
    cwds = {norm(st["cwd"]) for st in r["steps"]}
    sync = [st["command"] for st in r["steps"] if st["name"] == "uv-sync"]
    checkout = cwds.pop() if len(cwds) == 1 else None
    if (checkout is None or len(sync) != 1 or sync[0].count("--project") != 1
            or norm(sync[0][sync[0].index("--project") + 1]) != checkout
            or not ntpath.basename(checkout).startswith("superbrain-gate-")
            or norm(interp["executable"]) != norm(ntpath.join(checkout, ".venv", "Scripts", "python.exe"))
            or norm(interp["package_file"]) != norm(ntpath.join(checkout, "src", "superbrain", "__init__.py"))
            or r["implementation"] != "cpython" or not r["python"].startswith(py + ".")
            or not interp["version"].startswith(r["python"] + " ")):
        fail(f"{tag}: interpreter {r['python']} or its package is not the gate's sealed checkout")
    manifest = r["evidence"]["manifest"]
    shards = {}  # k -> (ran: bool, files named on its command line)
    for s in r["steps"]:
        if not s["name"].startswith("pytest-shard-"):
            continue
        k = int(s["name"].rsplit("-", 1)[1])
        files = {c for c in s["command"] if c.startswith("tests/") and c.endswith(".py")}
        junit = f"{att}/junit-shard-{k}.xml"
        shard_reasons = {x for x in r["reasons"] if f"pytest-shard-{k}" in x}
        if s["exit_code"] is None:
            report_free_timeout = {
                f"phase pytest-shard-{k} timed out",
                f"junit pytest-shard-{k}: pytest wrote no JUnit report",
                f"inventory pytest-shard-{k}: JUnit node IDs differ from this shard's collected IDs",
            }
            if (local or shard_reasons != report_free_timeout or os.path.exists(junit)
                    or f"junit-shard-{k}.xml" in manifest):
                fail(f"{tag}: shard {k} has no exit code but is not a recorded report-free timeout")
            shards[k] = (False, files)
        else:
            # A completed shard may only pass (0) or have failed tests (1); any other status or reason voids it.
            expected = {0: set(), 1: {f"phase pytest-shard-{k} exited with 1"}}.get(s["exit_code"])
            if shard_reasons != expected:
                fail(f"{tag}: shard {k} exit {s['exit_code']} with reasons {sorted(shard_reasons)} voids its timing")
            if not os.path.exists(junit):
                fail(f"{tag}: shard {k} exited but junit-shard-{k}.xml is missing")
            digest = "sha256:" + hashlib.sha256(open(junit, "rb").read()).hexdigest()
            if manifest.get(f"junit-shard-{k}.xml") != digest:
                fail(f"{tag}: junit-shard-{k}.xml does not match the receipt manifest")
            shards[k] = (True, files)
    if sorted(shards) != [0, 1, 2, 3] or (local and not all(ran for ran, _ in shards.values())):
        fail(f"{tag}: shard steps {sorted(shards)} incomplete")
    allowed = ALLOWED_REASONS + (TIMEOUT_CONSEQUENCES if not all(ran for ran, _ in shards.values()) else ())
    unexplained = [x for x in r["reasons"] if not any(re.fullmatch(a, x) for a in allowed)]
    if unexplained:
        fail(f"{tag}: receipt reasons void its timings: {unexplained}")
    return att, (r["resolved_commit"], r["python"]), shards

def junit_sums(path):
    m = {}
    for c in ET.parse(path).iter("testcase"):
        f = file_of("tests/" + "/".join(c.get("classname").split(".")[1:3]) + ".py::" + c.get("name"))
        m[f] = m.get(f, 0.0) + float(c.get("time")) * 1000
    return m

def run_sums(where, py, local):
    sums, timed_out, commits = {}, set(), set()
    for p in range(PARTS):
        d = os.path.join(where, f"py{py.replace('.', '')}", "workers", f"part-{p}") if local \
            else os.path.join(where, f"win{py}-{p}")
        att, commit, shards = attempt(d, py, p, local)
        commits.add(commit)  # (commit, exact interpreter version): one per run
        for k, (ran, files) in shards.items():
            if not ran:
                timed_out |= {file_of(f + "::x") for f in files}
                continue
            m = junit_sums(f"{att}/junit-shard-{k}.xml")
            missing = {file_of(f + "::x") for f in files} - set(m) - {P2}
            if missing:
                fail(f"{'local' if local else 'hosted'} {py} part {p} shard {k}: no testcases for {sorted(missing)}")
            for f, v in m.items():
                sums[f] = sums.get(f, 0.0) + v
    if len(commits) != 1:
        fail(f"{'local' if local else 'hosted'} {py}: mixed commits or interpreters {sorted(commits)}")
    return sums, timed_out, commits.pop()[0]

src = open(f"{repo}/tests/architecture/test_sp4_remed_e_gate_f19.py", encoding="utf-8").read()
i = src.index("REFERENCE_CALIBRATION: dict"); j = src.index("\n}\n", i)
ref = eval(src[src.index("{", i):j + 2])
hosted_term, local_term, fallbacks, hosted_commits = collections.Counter(), collections.Counter(), [], set()
for py in PYS:
    loc, _none, _c = run_sums(local_dir, py, True)
    host, timed_out, hc = run_sums(hosted_dir, py, False)
    hosted_commits.add(hc)
    if timed_out & {A}:
        timed_out.add(P2)  # the split half shares the original file's timed-out command-line entry
    for f, (par, cases, _s, _c) in ref.items():
        if not cases:
            continue
        if f not in loc:
            fail(f"{f}: no local {py} measurement")
        if f in host:
            h = host[f]
        elif f in timed_out:
            h = loc[f] * 1.35
            fallbacks.append((py, f))
        else:
            fail(f"{f}: no hosted {py} measurement and not named by a timed-out hosted shard")
        hosted_term[f] = max(hosted_term[f], h)
        local_term[f] = max(local_term[f], loc[f])
if len(hosted_commits) != 1:
    fail(f"hosted runs on mixed commits {sorted(hosted_commits)}")
out = {f: math.ceil(max(par, hosted_term[f], local_term[f]) / 100) * 100
       for f, (par, cases, _s, _c) in ref.items() if cases}
print(f"calibrate: {len(out)} weights; local x 1.35 fallback for {sorted(fallbacks)}", file=sys.stderr)
json.dump(out, sys.stdout, indent=0, sort_keys=True)
```

## Codex CI R1 response (`docs/reviews/2026-12-21-sp4-ci-codex-r1-review.md`)

### R1-F1 (P2): Windows skips removed portable assertions

**Invariant:** Platform gating covers only assertions that need a Win32-only mechanism.

**Sibling sweep:**
- r11, r12 and r15 now gate only their probe sections, as described in the cross-OS note F2.
- r20 is Win32 end to end, and Codex confirmed it needs no change.
- The other 25 `skipif` marks in host_profile predate this change and were not widened.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | All three mixed tests were split at their probe-section boundary. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | holds | The POSIX fail-closed probe behaviour stays covered by the native_probe Linux branch. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | fixed here | The guard uses the real OS. r15 patches `sys.platform`, and the first attempt failed on Linux for that reason. |
| 10. Evidence and oracles | fixed here | Linux 122 passed, previously 119. Windows: all pass. |
| 11. The document agrees with itself | fixed here | The cross-OS note F2 is rewritten to match. |

### R1-F2 (P2): CI contract tests accepted broken wiring

**Invariant:** Each aggregate depends on exactly its own workers and consumes exactly their artifacts, one per
partition and path, with the exact interpreter and commit binding.

**Sibling sweep:**
- The new `test_ci_worker_aggregate_wiring_is_exact_on_every_platform` covers ubuntu, windows and macOS. It checks:
  - `needs` and both `if` guards (worker and aggregate);
  - the partition and Python matrices;
  - the worker gate arguments and the exact upload name, path and condition;
  - the aggregate downloads, exact name and path per partition and no duplicates;
  - the workers dir and `--expected-commit`.
- The older contract tests are kept.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | All three platforms are checked by one parametrized test, with no per-platform special case. |
| 5. Concurrency, shutdown, cutoffs | holds | The aggregate `if: always() && <guard>` is pinned, so the aggregate still runs after a failed worker and reports it. |
| 6. Authority, identity, scope | not applicable | No authority path; the seal checks are pinned separately in test_t9_ci_seal.py. |
| 7. Fail closed at limits | fixed here | A missing, duplicated or misrouted artifact now fails the contract instead of being tolerated. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | not applicable | Workflow text only. |
| 10. Evidence and oracles | fixed here | Codex's four surviving mutations, plus three more (swapped destination, no `--expected-commit`, duplicate download), are each caught. |
| 11. The document agrees with itself | holds | The fix note lists the mutations. |

### R1-F3 (P2): calibration rule not reproducible for the split

**Invariant:** The documented calibration rule regenerates every committed weight from identified inputs.

**Sibling sweep:**
- The rule is restated exactly (per-interpreter sums, fallback, maximum, then a single ceiling to 100 ms) in
  `gate.py` and in this note.
- The script above regenerated the table. 88 entries moved by at most 100 ms, from the earlier
  round-to-nearest of the hosted term.
- The split-file inputs are tabulated.
- The older rule comments in `gate.py` are marked as history.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Every computed entry comes from one script; the hook-deadline serial-only entry keeps its weight, as stated. |
| 5. Concurrency, shutdown, cutoffs | holds | The regenerated table changes predictions by at most 1 s; the worst predicted job is unchanged. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | holds | G1 still passes: every weight is at least its reference. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | fixed here | The input locations are named: the CI run artifacts and the local evidence directory. |
| 10. Evidence and oracles | fixed here | The script and the inputs are in this note. |
| 11. The document agrees with itself | fixed here | The `gate.py` comment points here. |

### R1-F4 (P3): G1 permitted calibration regression

**Invariant:** The in-gate weights that the partition-budget prediction relies on may not silently drop to the
standalone floor.

**Sibling sweep:**
- `HOSTED_SCHEDULING_FLOOR` in f19 holds the 24 weights of at least 60 s.
- `test_budget_critical_weights_cover_the_in_gate_scheduling_floor` checks every one of them. Its self-check shows
  three things:
  - the standalone reference alone fails it;
  - G1 alone accepts that reference;
  - a deleted entry fails it.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | All budget-critical files are covered. Smaller files cannot move a shard past its timeout on their own. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | fixed here | Lowering a critical weight now fails closed in the architecture suite. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | not applicable | Table data only. |
| 10. Evidence and oracles | fixed here | The self-check is part of the test, and Codex's exact mutation (73 800 ms) is the one asserted. |
| 11. The document agrees with itself | holds | G1 stays the standalone floor, as its comment says. |

### R1-F5 (P3): documentation contradicted the code

**Invariant:** Active comments and fix notes describe the current values and conditions exactly.

**Sibling sweep:**
- The G2 comments in `gate.py` and f19 are now history, and the current rule is named as the source of every weight.
- The cross-OS note gives the exact skip condition.
- The "neither environment is under-weighted" claim is qualified for estimated hosted terms.
- Other historical multipliers in `gate.py` were read; they sit under the "history" line.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Every comment and note that states a weight rule or skip condition was checked. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | not applicable | Documentation only. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | holds | The qualification names the estimate explicitly. |
| 10. Evidence and oracles | fixed here | The claims now match the code and the measurements. |
| 11. The document agrees with itself | fixed here | No active text contradicts the current values. |

## Codex CI R2 response (`docs/reviews/2026-12-21-sp4-ci-codex-r2-review.md`)

### R2-F1 (P2): CI contract still accepted missing execution

**Invariant:** Every declared matrix cell runs its worker and aggregate acceptance steps, and its evidence flows from
the command that writes it to the upload that ships it.

**Sibling sweep:** `test_ci_worker_aggregate_wiring_is_exact_on_every_platform` now also checks, on all three
platforms:
- Each worker and aggregate `strategy` block is exactly `fail-fast: false` plus the declared matrix lines, so there
  is no `include` or `exclude`.
- In every step of both jobs, the only allowed condition is `if: always()`, and only on uploads and the after-seal
  check. Every other step, including the gate, aggregate, downloads, before-seal check and benchmark, has no `if:`.
- `continue-on-error: true` is allowed only on the worker downloads, because the aggregate itself refuses a missing
  partition.
- The gate and aggregate steps each assign `ev` exactly once, to `${{ runner.temp }}/gate-evidence`, and pass it
  exactly once. Exactly one upload in each job ships that path.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | The same rules apply to the worker and aggregate jobs of ubuntu, windows and macOS. The seal steps keep their own order checks in test_t9_ci_seal.py. |
| 5. Concurrency, shutdown, cutoffs | holds | The aggregate still runs after a failed worker (`always()` is pinned) and refuses missing partitions. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | fixed here | A step disabled by a condition, a soft-failing acceptance step, an excluded or extra cell, or redirected evidence each fails the contract. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | not applicable | Workflow text only. |
| 10. Evidence and oracles | fixed here | All 18 mutations are caught: the 7 from R1, Codex's 5 from R2, plus 6 more (gate `continue-on-error`, a Windows aggregate `if`, a macOS `include`, a benchmark condition, an upload changed to `success()`, a moved evidence upload path). |
| 11. The document agrees with itself | holds | The fix note lists the rules and mutations. |

### R2-F2 (P2): reconstruction silently accepted missing evidence

**Invariant:** Calibration refuses absent, misplaced or incomplete inputs, and estimates only for files the evidence
shows were in a timed-out hosted shard.

**Sibling sweep:** The reconstruction script above now:
- documents the exact layout of both inputs;
- requires exactly one attempt directory per interpreter and partition (7 x 2 local, 7 x 2 hosted), and all four
  shard JUnit files locally;
- treats a measured zero as a measurement;
- applies the x 1.35 fallback only to a file in the collected partition of a hosted run that is missing a shard
  JUnit, and lists every such file;
- exits non-zero on any other missing measurement.

On the real inputs it reproduces the committed table exactly. With empty local or hosted directories it exits 1 with
the missing path named.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Both inputs, both interpreters and all partitions are validated before any weight is computed. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | fixed here | A missing interpreter, duplicate attempts, partial local shards, or a file absent outside a timed-out shard each stop the script. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | fixed here | The script reads the layout `gh run download` produces once each artifact is extracted into `win<py>-<p>`, as documented. |
| 10. Evidence and oracles | fixed here | Its stderr lists the fallback files, so the estimate is visible per file. |
| 11. The document agrees with itself | fixed here | The note embeds the exact script that produced the table. |

### R2-F3 (P3): the scheduling floor tolerated deterministic cuts

**Invariant:** A pinned scheduling floor compares deterministic weights exactly.

**Sibling sweep:**
- The floor oracle no longer uses `REFERENCE_TOLERANCE_MS`; G1 keeps it for measured references.
- The self-check now asserts that each critical weight at `floor - 1` fails alone.
- It also asserts that a uniform `floor - 2000` cut fails for all 24 weights.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Every floor row is checked at its boundary. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | fixed here | Any reduction below a pinned weight now fails. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | not applicable | Table data only. |
| 10. Evidence and oracles | fixed here | Boundary mutations are part of the test. |
| 11. The document agrees with itself | holds | G1 and the floor oracle are each described by their own comment. |

### R2-F4 (P3): split timing contradicted the input table

**Invariant:** Active timing statements match the identified measurements.

**Sibling sweep:**
- Fix item 1 now gives the measured maxima (104.1 s and 100.6 s) and marks the 109 s figure as a superseded planning
  estimate.
- A search for 109 finds no other timing statement; the remaining hits are an unrelated weight.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Every active timing statement for the split files was checked. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | not applicable | Documentation only. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | not applicable | Documentation only. |
| 10. Evidence and oracles | holds | The numbers come from item 4's table. |
| 11. The document agrees with itself | fixed here | No active text contradicts the inputs. |

## R2 verification

- `pytest tests/architecture`: 407 passed, 4 skipped on Windows 3.14 and on 3.11.
- `ruff check scripts tests` clean.
- CI contract mutation battery: 18 of 18 caught.
- The reconstruction script reproduces the committed table exactly, and exits 1 on empty inputs.

## Codex CI R3 response (`docs/reviews/2026-12-21-sp4-ci-codex-r3-review.md`)

### R3-F1 (P2): CI contract still accepted disabled or ineffective validation

**Invariant:** Every gate job is exactly the reviewed job for its platform, so no step can be disabled, soft-failed,
redirected, reordered or made to return success after a failure without the contract failing.

**Sibling sweep:**
- As Codex recommended, the accumulated textual guards are now backed by one structured contract.
  `test_ci_gate_jobs_equal_the_canonical_contract` renders the canonical worker and aggregate jobs from
  `tests/architecture/ci_gate_jobs.txt` for each platform (ubuntu 2, windows 9, macos 3 partitions) and requires the
  workflow's jobs to equal them line for line. Blank lines and full-line comments are ignored.
- `test_ci_gate_jobs_are_the_only_jobs` pinned the job list to the six gate jobs (superseded in R4-F3 by
  `test_ci_jobs_section_is_exactly_the_six_canonical_gate_jobs`).
- The six jobs were identical across platforms apart from the OS name, runner, partition count and the number of
  download steps, so one template covers them all; this was checked before the template was written.
- The strategy-block helper now ignores comments too, so a harmless comment passes every CI test (249 passed with
  one inserted).
- The earlier textual tests stay as targeted diagnostics.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Every line of all six gate jobs is pinned: job-level keys, step keys whatever their quoting, command arguments, exit propagation and upload paths. |
| 5. Concurrency, shutdown, cutoffs | holds | The aggregate job keeps `if: always() && <guard>` and `exit $code`, both now pinned exactly. |
| 6. Authority, identity, scope | not applicable | No authority path; seal steps are inside the pinned jobs and also ordered by test_t9_ci_seal.py. |
| 7. Fail closed at limits | fixed here | Any deviation from the reviewed job fails, including job-level `continue-on-error`, quoted `'if'`, an extra `--evidence-dir`, an upload into a subdirectory and `exit 0`. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | holds | Comments and blank lines are the only formatting freedom; the workflow is sealed, so any other change is a reviewed change to the template as well. |
| 10. Evidence and oracles | fixed here | All 24 mutations (R1 7, R2 11, R3 6: Codex's five plus an extra job) fail; a strategy comment passes. |
| 11. The document agrees with itself | holds | The template file names the test that reads it. |

### R3-F2 (P2): missing hosted JUnit was treated as proof of timeout

**Invariant:** An estimate replaces a measurement only for a file that the worker receipt shows ran in a shard the
gate itself reported as timed out.

**Sibling sweep:** The reconstruction script now reads each worker's `receipt.json` and requires, before any
arithmetic:
- The receipt's interpreter, partition index and count match the directory.
- Every hosted partition shares one commit. Local receipts are accepted at cf4541dd.
- Each pytest shard step either exited, with its `junit-shard-<k>.xml` present and its sha256 equal to the
  receipt's evidence manifest, or is reported by the receipt as `phase pytest-shard-<k> timed out` with exit code
  null and no JUnit.
- Every file named on an exited shard's command line has testcases in that shard's JUnit.

The x 1.35 fallback now applies only to files named on a timed-out shard's command line. Eight negative cases each
exit 1 naming the cause: an omitted XML of an exited shard, a truncated XML, an XML added for a timed-out shard, a
missing partition, a duplicate attempt, a removed timeout reason, a mixed commit, and the wrong interpreter's
receipt. The unmodified inputs reproduce the committed table exactly.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Both runs, both interpreters, all partitions and all shards pass the same receipt checks. |
| 5. Concurrency, shutdown, cutoffs | holds | Timed-out shards are recognised only from the gate's own timeout record. |
| 6. Authority, identity, scope | not applicable | No authority path. The receipt is trusted as the gate wrote it; the threat here is incomplete extraction, not forgery, and its JUnit files are bound to it by digest. |
| 7. Fail closed at limits | fixed here | Any absent, extra, truncated, mismatched or unexplained input stops the script. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | fixed here | The documented layout matches `gh run download` output extracted per artifact. |
| 10. Evidence and oracles | fixed here | The eight negative cases and the control were run, and their outcomes are listed here. |
| 11. The document agrees with itself | fixed here | The embedded script is the one that produced the table. |

### R3-F3 (P3): floor membership could silently shrink

**Invariant:** The set of budget-critical files is pinned apart from their floor values.

**Sibling sweep:**
- `REVIEWED_CRITICAL_FILES` in f19 lists the 24 reviewed files independently of `HOSTED_SCHEDULING_FLOOR`.
- The floor rows must equal that set.
- Every file the gate weighs at 60 s or more must belong to it.
- Codex's combined mutation (drop the `test_doctor_fix.py` row and lower its weight to 134 900 ms) now fails.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Deleted rows, newly critical files and renames each break one of the two set checks. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | fixed here | Dropping protection now takes a visible edit to the reviewed set. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | not applicable | Table data only. |
| 10. Evidence and oracles | fixed here | Codex's combined mutation was run and fails. |
| 11. The document agrees with itself | holds | The comment above the set states its role. |

## R3 verification

- `pytest tests/architecture`: 411 passed, 4 skipped on Windows 3.14 and on 3.11; `ruff` and `mypy` (win32, linux) clean.
- CI mutation battery: 24 of 24 caught, and the strategy comment is accepted.
- Calibration negative cases: 8 of 8 exit 1, and the control reproduces the table.

## Codex CI R4 response (`docs/reviews/2026-12-21-sp4-ci-codex-r4-review.md`)

### R4-F1 (P2): reconstruction accepted measurements reported as incomplete

**Invariant:** A measured weight comes only from a shard whose complete testcase inventory ran, as the gate itself
verified.

**Sibling sweep:**
- An exited shard is accepted only if the receipt has no reason naming it apart from `phase pytest-shard-<k> exited
  with <code>`, the test-failure exit. Any other reason voids its timing: an inventory mismatch, a missing or
  unreadable report, duplicated node IDs, a runner error, or a kill hang.
- Local receipts must have no reasons at all.
- The gate's own inventory check (`set(ids) != expected[index]`) is the completeness oracle; the script relies on it
  rather than re-deriving shard inventories.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Both runs, all partitions and all shards are subject to the same rule. |
| 5. Concurrency, shutdown, cutoffs | holds | A shard with failed tests but a complete inventory is still a valid timing; the hosted 3.11 partition 0 is one (one test failed, inventory complete). |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | fixed here | Any receipt evidence of an incomplete or broken shard stops the script. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | not applicable | Evidence files only. |
| 10. Evidence and oracles | fixed here | Negative case: an exited shard reporting an inventory mismatch exits 1. |
| 11. The document agrees with itself | fixed here | The script docstring states the rule. |

### R4-F2 (P2): hosted evidence was not bound to its revision

**Invariant:** Calibration inputs come from the designated run, revision and platform.

**Sibling sweep:**
- Hosted receipts must be `win32` at `88fcb497a459cb7bfd997cf3aadcc25aae38b39d`.
- GitHub confirms that commit is the merge of `3f7e41e0` into main `25d22f23`, which `pull_request` run 50712261905
  (head `3f7e41e0`, attempt 1) tested.
- Local receipts stay pinned to cf4541dd.
- Local evidence copied into the hosted layout fails both the commit and the platform check.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Both evidence sources are now pinned to their own commit. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | fixed here | Evidence from any other revision or platform is refused. |
| 7. Fail closed at limits | fixed here | A whole hosted set at another commit, or one receipt from another platform, each exit 1. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | fixed here | The merge commit was identified from the GitHub API rather than assumed equal to the head. |
| 10. Evidence and oracles | fixed here | Both negative cases were run. |
| 11. The document agrees with itself | fixed here | The script docstring names both commits and the run. |

### R4-F3 (P3): extra jobs could evade the six-job contract

**Invariant:** The workflow's whole `jobs:` section is exactly the six canonical gate jobs.

**Sibling sweep:**
- `test_ci_jobs_section_is_exactly_the_six_canonical_gate_jobs` replaces the key-regex job list. It compares every
  significant line from `jobs:` to the end of the file with the six rendered jobs in order, and requires `jobs:` to
  be the single, last top-level key.
- Five new mutations each fail: a quoted job before the first one, a commented key, a flow-style job between jobs, a
  trailing quoted job, and a top-level key after `jobs:`.
- A comment at the start of `jobs:` passes all 249 CI tests.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Everything in the jobs section is compared, whatever its key spelling. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | fixed here | Any unreviewed content in the jobs section fails. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | not applicable | Workflow text only. |
| 10. Evidence and oracles | fixed here | The 29 mutations fail (24 earlier, 5 new), and the comment control passes. |
| 11. The document agrees with itself | fixed here | The R3 entry names its superseded test. |

### R4-F4 (P3): timeout classification ignored manifest evidence

**Invariant:** The report-free timeout exception needs the report to be absent on disk and in the receipt manifest.

**Sibling sweep:**
- A null-exit shard qualifies only if all of these hold:
  - its receipt reasons are exactly the three the gate writes for a report-free timeout: timed out, no JUnit report,
    and inventory differs;
  - no `junit-shard-<k>.xml` exists on disk;
  - the manifest has no entry for it.
- A manifest-only report, an extra report on disk, or any other reason fails.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Both physical and recorded absence are required. |
| 5. Concurrency, shutdown, cutoffs | holds | A timeout that left a partial report is no longer report-free, so it is not given the fallback. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | fixed here | Negative case: a manifest JUnit digest for a timed-out shard exits 1. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | not applicable | Evidence files only. |
| 10. Evidence and oracles | fixed here | Twelve negative cases exit 1 and the control reproduces the table. |
| 11. The document agrees with itself | fixed here | The docstring lists the three reasons. |

## R4 verification

- `pytest tests/architecture`: 411 passed, 4 skipped on Windows 3.14 and on 3.11; `ruff` clean.
- CI mutation battery: 29 of 29 caught, and both comment controls pass.
- Calibration: 12 negative cases exit 1, and the unmodified inputs reproduce the committed table exactly.

## Codex CI R5 response (`docs/reviews/2026-12-21-sp4-ci-codex-r5-review.md`)

### R5-F1 (P2): hosted measurements survived source and interpreter rejection

**Invariant:** A measurement counts only from a receipt whose source snapshot and interpreter the gate verified, and
whose every reason is one known not to void accepted timings.

**Sibling sweep:** The reconstruction script now checks each receipt as a whole, not only per shard:
- The environment is accepted, and the tree is clean at start and end.
- The start and end commits equal the resolved commit, and the tracked, config and lock digests are unchanged.
- The interpreter is CPython of the requested minor version. Its exact version is the receipt's `python`, and it is
  the same across all partitions of a run.
- The package and executable come from the gate's own `superbrain-gate-*` checkout.
- Every reason fully matches `ALLOWED_REASONS`: test failures (exit 1), report-free timeouts, and the spent budget
  with the serial phase not started.
- The gate's aggregate-inventory consequences of a missing report (`TIMEOUT_CONSEQUENCES`) are allowed only in a
  partition with a report-free timeout.
- Any other reason, including interpreter mismatch, source change or another phase failure, stops the script.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | The same receipt-wide checks apply to every receipt of both runs. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | fixed here | Receipts the gate rejected for source or interpreter reasons can no longer contribute. |
| 7. Fail closed at limits | fixed here | The reason check is an allow-list, so an unknown reason fails closed. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | fixed here | The hosted checkout path and runner interpreter are checked against the gate's own layout. |
| 10. Evidence and oracles | fixed here | Negative cases, each exiting 1: interpreter mismatch reason, changed tracked digest, dirty end tree, unaccepted environment, package outside the gate checkout, another minor version, mixed patch versions, unknown reason, and a timeout consequence without a timeout. |
| 11. The document agrees with itself | fixed here | The script docstring lists every check. |

### R5-F2 (P3): any numeric exit code qualified as a test-failure exit

**Invariant:** Only exit 0 (passed) or exit 1 (failed tests, complete inventory) yields a measured timing.

**Sibling sweep:**
- A completed shard must be either exit 0 with no reason naming it, or exit 1 with exactly `phase pytest-shard-<k>
  exited with 1`.
- Exit 2 to 5 (interrupted, internal error, usage error, no tests collected), any other code, or an inconsistent
  exit/reason pair voids the timing.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | One rule covers every completed shard. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | fixed here | Unknown statuses fail closed. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | not applicable | Evidence files only. |
| 10. Evidence and oracles | fixed here | Negative case: exit 3 with a matching reason exits 1. |
| 11. The document agrees with itself | fixed here | The docstring states the two permitted statuses. |

### R5-F3 (P3): canonical normalization discarded meaningful shell syntax

**Invariant:** The canonical comparison keeps every character that can affect execution, and the workflow has exactly
one top-level `jobs:`.

**Sibling sweep:**
- `_ci_significant` now normalizes only YAML structure lines (blank lines, full-line comments, trailing spaces).
  Lines inside a block scalar (`run: |` and the like) are compared verbatim, including trailing spaces, tabs and shell
  comments; only blank lines at the block's end are dropped, as YAML clips them.
- `test_ci_jobs_section_is_exactly_the_six_canonical_gate_jobs` also pins the top-level keys before `jobs:` to
  `name`, `on`, `env`, so a prepended `jobs: {}` fails.
- New mutations, each failing:
  - a space after a continuation backslash;
  - a tab after a continuation backslash;
  - a comment inside a continued command;
  - a shell comment inside a run block;
  - a prepended `jobs: {}`.
- A YAML comment at the start of `jobs:` and one inside `strategy` still pass.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Every run block in all six jobs is compared byte for byte, line by line. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | fixed here | Whitespace or comment changes that alter what the shell runs now fail. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | holds | Only YAML-level comments and blank lines remain free; the workflow file is sealed besides. |
| 10. Evidence and oracles | fixed here | All 34 mutations fail, and both comment controls pass. |
| 11. The document agrees with itself | fixed here | The helper docstring states what is normalized and what is not. |

## R5 verification

- `pytest tests/architecture`: 411 passed, 4 skipped on Windows 3.14 and on 3.11; `ruff` clean.
- CI mutation battery: 34 of 34 caught, and both YAML-comment controls pass.
- Calibration: 22 negative cases exit 1, and the unmodified inputs reproduce the committed table exactly.

## Codex CI R6 response (`docs/reviews/2026-12-21-sp4-ci-codex-r6-review.md`)

### R6-F1 (P3): interpreter containment used a string prefix

**Invariant:** The interpreter and imported package are exactly those of the single checkout the gate ran in.

**Sibling sweep:**
- The checkout is now the one directory recorded as the `cwd` of every step, which must also be the single
  `--project` argument of the `uv sync` step.
- The interpreter executable must equal `<checkout>\.venv\Scripts\python.exe`, and the package file
  `<checkout>\src\superbrain\__init__.py`, both compared after `ntpath.normcase(ntpath.normpath(...))`.
- These negative cases each exit 1: a prefix-sharing sibling, another checkout for both paths, parent traversal, one
  step in another directory, and `uv sync` of another project.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | The working directory of every step, the sync project and both interpreter paths are bound to one checkout. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | fixed here | Path identity is exact equality of normalized paths, not a prefix. |
| 7. Fail closed at limits | fixed here | Any inconsistency in the recorded locations stops the script. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | holds | Both the hosted (`D:\a\_temp`) and local (`%TEMP%`) gate layouts satisfy the rule unchanged. |
| 10. Evidence and oracles | fixed here | Five negative cases were added; 27 negative cases now exit 1. |
| 11. The document agrees with itself | fixed here | The script docstring states the binding. |

### R6-F2 (P3): Unicode whitespace survived the canonical comparison

**Invariant:** The canonical comparison treats only the ASCII space and `\n` as YAML layout, so every other character
reaches the comparison.

**Sibling sweep:**
- `_ci_significant` now splits on `\n` only. It strips and detects blank lines with the ASCII space only, and treats
  only that space as indentation.
- `test_ci_jobs_section_is_exactly_the_six_canonical_gate_jobs` also requires the jobs section to be printable ASCII,
  and names any other code point it finds.
- These mutations each fail:
  - a non-breaking-space line in a run block;
  - a non-breaking space after an inline command;
  - a narrow non-breaking space after a continuation;
  - a Unicode line separator.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | The same normalization applies to every job and to the canonical template. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | fixed here | Unexpected characters fail the comparison or the ASCII check. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | holds | The workflow is pure ASCII today (checked), so the new requirement changes nothing for it. |
| 10. Evidence and oracles | fixed here | All 38 mutations fail, and both comment controls pass. |
| 11. The document agrees with itself | fixed here | The helper docstring states exactly what is normalized. |

## R6 verification

- `pytest tests/architecture`: 411 passed, 4 skipped on Windows 3.14 and on 3.11; `ruff` clean.
- CI mutation battery: 38 of 38 caught, and both YAML-comment controls pass.
- Calibration: 27 negative cases exit 1, and the unmodified inputs reproduce the committed table exactly.

## Codex CI R7 response (`docs/reviews/2026-12-21-sp4-ci-codex-r7-review.md`)

### R7-F1 (P2): the workflow header escaped canonical validation

**Invariant:** Every acceptance workflow is canonical as a whole, including its triggers, its workflow environment and
the external variable that supplies its seal digest, so no workflow can supply its own expected digest or stop
running on code changes.

**Sibling sweep:**
- `ci.yml`: the canonical template file `tests/architecture/ci_gate_jobs.txt` gains a `header` section (everything
  before `jobs:`). `test_ci_jobs_section_is_exactly_the_six_canonical_gate_jobs` now requires the header to equal it,
  with the same comment-only normalization, and the whole workflow to be printable ASCII.
- The canonical header holds `T9_TEST_SEAL_R19_SHA256: ${{ vars.T9_TEST_SEAL_R19_SHA256 }}`, and the test asserts
  that line is present.
- `windows-m1.yml`, the other acceptance workflow, carries the same defect class: its `SEAL:` anchor was checked
  only by a regex that also matches comments. The new `test_windows_m1_workflow_is_canonical` pins that whole
  workflow to a `windows_m1` section of the same template file.
- The older regex anchors in `test_t9_ci_seal.py` stay as diagnostics.
- New `ci.yml` mutations, each failing:
  - a commented seal line plus a literal digest;
  - a seal taken from another variable;
  - a `paths` filter on `pull_request`;
  - restricted `types`;
  - a dropped push branch;
  - workflow-level `UV_OFFLINE` or `PYTHONOPTIMIZE`;
  - a non-breaking space in the header.
- `windows-m1.yml`: a commented `SEAL` plus a literal, and a `paths` filter, both fail.
- YAML comments in the header, at the start of `jobs:` and in `strategy`, and in `windows-m1.yml`, all pass.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | Both workflows under `.github/workflows` are now canonical end to end; there is no third workflow. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | fixed here | The seal digest of each workflow must come from its reviewer-controlled repository variable; a commented or shadowed assignment fails. |
| 7. Fail closed at limits | fixed here | Any trigger, environment or seal change fails the contract. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | holds | Both workflows are pure ASCII today, so the new requirement changes nothing for them. |
| 10. Evidence and oracles | fixed here | All 46 `ci.yml` mutations and 2 `windows-m1.yml` mutations fail; 4 comment controls pass. |
| 11. The document agrees with itself | fixed here | The template file header names both tests that read it. |

## R7 verification

- `pytest tests/architecture`: 412 passed, 4 skipped on Windows 3.14 and on 3.11; `ruff` clean.
- CI mutation battery: 46 of 46 caught on `ci.yml` and 2 of 2 on `windows-m1.yml`, and all comment controls pass.
- Calibration is unchanged since R6.

## Approval, reseal and local 3B

- Codex CI R8 approved the whole range `3f7e41e0..e6063cd7` with no remaining finding
  (`docs/reviews/2026-12-21-sp4-ci-codex-r8-review.md`).
- Reseal at `57f2fd9e`: manifest digest `sha256:da73fea72e113a01548a30a2f93ee4fc83132921e139a4af7a78ffbabf2ffb54`,
  341 files; `test_lock.py check` passes.
- Local 3B at `57f2fd9e`, clean detached checkout, nine Windows partitions, both seal checks rc 0:

  | Python | Worker test-job seconds (parts 0-8) | Worst | Aggregate |
  |---|---|---|---|
  | 3.11.9 | 217.1, 217.0, 202.9, 241.1, 232.6, 210.4, 183.1, 207.1, 164.3 | 241.1 | ACCEPTED, 5356 passed, 60 skipped |
  | 3.14.3 | 199.7, 195.1, 185.9, 213.8, 200.9, 223.4, 181.7, 203.9, 167.2 | 223.4 | ACCEPTED, 5356 passed, 60 skipped |

  Every worker receipt is accepted with no reasons. The 300 s budget and per-test deadlines are unchanged.
- Still pending: the next hosted run (all three platforms), which decides the hosted timing claim, and whether the two
  one-off failures of run 50712261905 recur.
