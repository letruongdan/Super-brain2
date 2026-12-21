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
| 10. Evidence and oracles | fixed here | The reconstruction script reproduces the table exactly. Thirty negative input cases exit 1, including a missing partition, a wrong commit and an incomplete shard file list in the second hosted run. |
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
- Pending: Codex review, reseal, local 3B with eleven partitions on 3.11 and 3.14, push, and the CI variable update.

## Reconstruction script

```python
"""Rebuild scripts/gate.py _HEAVY_FILE_COST_MS (2026-12-21 hosted recalibration, eleven Windows partitions).

Fails closed on incomplete or unverified inputs.

Usage: python calibrate.py <repo> <local-cf4541dd> <local-57f2fd9e> <hosted-50712261905> <hosted-50741890732>
- local runs: 3B evidence, laid out py311/ and py314/ with workers/part-<p>/attempt-*/ (7 and 9 partitions).
- hosted run 50712261905: gate-worker-windows-<py>-part-<p> artifacts, each extracted into win<py>-<p> (7 partitions).
- hosted run 50741890732: every Windows worker artifact of its attempts 1 and 2, each extracted into
  gate-worker-windows-<py>-part-<p>-<artifact id> (9 partitions, one or more attempts per partition).
Every attempt directory holds the gate's receipt.json. Before any arithmetic, per receipt: interpreter, partition index
and count; an accepted environment; a clean tree whose commit and tracked, config and lock digests are unchanged from
start to end; the run's pinned commit (hosted: GitHub's merge of the PR head into main) on win32 for hosted runs;
CPython of the requested minor version, one exact version per run, whose executable and package are exactly the .venv
python and src package of the one superbrain-gate-* checkout every step ran in and uv synced (--project); and every
reason in the allow-list below. Local receipts must be accepted with no reasons.
The shard steps are numbered 0..n-1 and together name exactly the partition's files that have parallel cases. Every
pytest shard step either exited 0 (no reason naming it) or 1 (only "exited with 1"), with its junit-shard-<k>.xml
present, equal to the manifest digest, and holding testcases of every file named on its command line; or is a
report-free timeout (exit code null, exactly the three timeout reasons, no JUnit on disk or in the manifest).
Per interpreter and attempt, JUnit testcase time is summed per file (testcases of test_apply_backup_mode.py whose
function was moved are attributed to test_apply_backup_mode_part2.py by function name). Within a run a file takes the
largest sum of any attempt that measured it; a file never measured in that run is an error unless a timed-out shard
named it, in which case its hosted value is the local sum x 1.35. Weight = ceil_100(max(reference ms, max over local
runs and interpreters, max over hosted runs and interpreters)). Files without parallel cases are not emitted.
"""
import ast, collections, glob, hashlib, json, math, ntpath, os, re, sys, xml.etree.ElementTree as ET

repo, local_a, local_b, hosted_a, hosted_b = sys.argv[1:6]
PYS = ("3.11", "3.14")
A = "tests/integration/test_apply_backup_mode.py"; P2 = "tests/integration/test_apply_backup_mode_part2.py"
moved = {n.name for n in ast.parse(open(f"{repo}/{P2}", encoding="utf-8").read()).body
         if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")}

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

src = open(f"{repo}/tests/architecture/test_sp4_remed_e_gate_f19.py", encoding="utf-8").read()
i = src.index("REFERENCE_CALIBRATION: dict"); j = src.index("\n}\n", i)
ref = eval(src[src.index("{", i):j + 2])

class Run:
    def __init__(self, name, local, where, commit, parts):
        self.name, self.local, self.where, self.commit, self.parts = name, local, where, commit, parts

    def dirs(self, py, p):
        if self.local:
            return [f"{self.where}/py{py.replace('.', '')}/workers/part-{p}"]
        flat = f"{self.where}/win{py}-{p}"
        if os.path.isdir(flat):
            return [flat]
        return sorted(glob.glob(f"{self.where}/gate-worker-windows-{py}-part-{p}-*/"))


# Hosted commits are GitHub's merges of the PR heads 3f7e41e0 and b6ef9bf7 into main 25d22f23.
RUNS = (
    Run("local 3B cf4541dd", True, local_a, "cf4541dd10b4f6d481835ccbe9dc035de483c1d4", 7),
    Run("local 3B 57f2fd9e", True, local_b, "57f2fd9e05493de7bea19ad3a775204e90fc9cba", 9),
    Run("hosted run 50712261905", False, hosted_a, "88fcb497a459cb7bfd997cf3aadcc25aae38b39d", 7),
    Run("hosted run 50741890732", False, hosted_b, "43558a1b22ead94b820c81f11dcb84aeee39cdba", 9),
)


def fail(msg):
    sys.exit(f"calibrate: {msg}")


def file_of(case_id):
    f, name = case_id.split("::", 1)
    return P2 if f == A and name.split("[")[0] in moved else f


def norm(path):
    return ntpath.normcase(ntpath.normpath(path))


def attempt(run, where, py, p):
    """One verified worker attempt: (python version, {file: ms} from exited shards, files on timed-out shards)."""
    tag = f"{run.name} {py} part {p} ({os.path.basename(os.path.normpath(where))})"
    found = glob.glob(f"{where}/attempt-*/")
    if len(found) != 1:
        fail(f"{tag}: expected exactly one attempt-*/ directory, found {len(found)}")
    att = found[0]
    r = json.load(open(f"{att}/receipt.json", encoding="utf-8"))
    if (r["requested_python"], r["partition"]["index"], r["partition"]["count"]) != (py, p, run.parts):
        fail(f"{tag}: receipt is for {r['requested_python']} part {r['partition']['index']}/{r['partition']['count']}")
    if r["resolved_commit"] != run.commit or r["platform"] != "win32":
        fail(f"{tag}: receipt is not win32 at {run.commit}")
    if run.local and (not r["accepted"] or r["reasons"]):
        fail(f"{tag}: local receipt not accepted without reasons")
    start, end, interp = r["start"], r["end"], r["interpreter"]
    if not (r["environment"]["accepted"] and start["tree_clean"] and end["tree_clean"]
            and start["commit"] == end["commit"] == r["resolved_commit"]
            and all(start[key] == end[key] for key in ("tracked_digest", "config_digest", "lock_digest"))):
        fail(f"{tag}: environment or source identity not verified unchanged")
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
    measured, timed_out, shards, on_shards = {}, set(), {}, set()
    for s in r["steps"]:
        if not s["name"].startswith("pytest-shard-"):
            continue
        k = int(s["name"].rsplit("-", 1)[1])
        named = {c for c in s["command"] if c.startswith("tests/") and c.endswith(".py")}
        on_shards |= named
        files = {file_of(c + "::x") for c in named}
        junit = f"{att}/junit-shard-{k}.xml"
        shard_reasons = {x for x in r["reasons"] if f"pytest-shard-{k}" in x}
        if s["exit_code"] is None:
            report_free_timeout = {
                f"phase pytest-shard-{k} timed out",
                f"junit pytest-shard-{k}: pytest wrote no JUnit report",
                f"inventory pytest-shard-{k}: JUnit node IDs differ from this shard's collected IDs",
            }
            if (run.local or shard_reasons != report_free_timeout or os.path.exists(junit)
                    or f"junit-shard-{k}.xml" in manifest):
                fail(f"{tag}: shard {k} has no exit code but is not a recorded report-free timeout")
            shards[k] = False
            timed_out |= files
            continue
        expected = {0: set(), 1: {f"phase pytest-shard-{k} exited with 1"}}.get(s["exit_code"])
        if shard_reasons != expected:
            fail(f"{tag}: shard {k} exit {s['exit_code']} with reasons {sorted(shard_reasons)} voids its timing")
        if not os.path.exists(junit):
            fail(f"{tag}: shard {k} exited but junit-shard-{k}.xml is missing")
        digest = "sha256:" + hashlib.sha256(open(junit, "rb").read()).hexdigest()
        if manifest.get(f"junit-shard-{k}.xml") != digest:
            fail(f"{tag}: junit-shard-{k}.xml does not match the receipt manifest")
        shards[k] = True
        shard_sums = {}
        for c in ET.parse(junit).iter("testcase"):
            f = file_of("tests/" + "/".join(c.get("classname").split(".")[1:3]) + ".py::" + c.get("name"))
            shard_sums[f] = shard_sums.get(f, 0.0) + float(c.get("time")) * 1000
        missing = files - set(shard_sums) - {P2}
        if missing:
            fail(f"{tag} shard {k}: no testcases for {sorted(missing)}")
        for f, v in shard_sums.items():
            measured[f] = measured.get(f, 0.0) + v
    # The gate makes min(4, files) shards; together they must name exactly the partition's files, apart from files
    # that have no parallel cases (serial-only), which run in the serial phase.
    planned = set(r["partition"]["files"])
    serial_only = {f for f in planned if f in ref and not ref[f][1]}
    if (not shards or sorted(shards) != list(range(len(shards))) or on_shards != planned - serial_only
            or (run.local and not all(shards.values()))):
        fail(f"{tag}: shard steps {sorted(shards)} do not cover the partition's files")
    allowed = ALLOWED_REASONS + (() if all(shards.values()) else TIMEOUT_CONSEQUENCES)
    unexplained = [x for x in r["reasons"] if not any(re.fullmatch(a, x) for a in allowed)]
    if unexplained:
        fail(f"{tag}: receipt reasons void its timings: {unexplained}")
    return r["python"], measured, timed_out


def run_sums(run, py):
    """{file: largest measured ms over attempts}, files named by a timed-out shard, for one run and interpreter."""
    measured, timed_out, versions = {}, set(), set()
    for p in range(run.parts):
        dirs = run.dirs(py, p)
        if not dirs or (run.local and len(dirs) != 1):
            fail(f"{run.name} {py} part {p}: expected attempt directories, found {len(dirs)}")
        for d in dirs:
            version, sums, late = attempt(run, d, py, p)
            versions.add(version)
            timed_out |= late
            for f, v in sums.items():
                measured[f] = max(measured.get(f, 0.0), v)
    if len(versions) != 1:
        fail(f"{run.name} {py}: mixed interpreters {sorted(versions)}")
    if A in timed_out:
        timed_out.add(P2)  # the moved half shares the original file's timed-out command-line entry
    return measured, timed_out


files = [f for f, (_par, cases, _s, _c) in ref.items() if cases]
local_term, hosted_term, fallbacks = collections.Counter(), collections.Counter(), []
for run in (r for r in RUNS if r.local):
    for py in PYS:
        sums, _late = run_sums(run, py)
        for f in files:
            if f not in sums:
                fail(f"{f}: no {run.name} {py} measurement")
            local_term[f] = max(local_term[f], sums[f])
for run in (r for r in RUNS if not r.local):
    for py in PYS:
        sums, late = run_sums(run, py)
        for f in files:
            if f in sums:
                hosted_term[f] = max(hosted_term[f], sums[f])
            elif f in late:
                hosted_term[f] = max(hosted_term[f], local_term[f] * 1.35)
                fallbacks.append((run.name, py, f))
            else:
                fail(f"{f}: no {run.name} {py} measurement and not named by a timed-out shard")
out = {f: math.ceil(max(ref[f][0], hosted_term[f], local_term[f]) / 100) * 100 for f in files}
print(f"calibrate: {len(out)} weights; local x 1.35 fallback for {sorted(fallbacks)}", file=sys.stderr)
json.dump(out, sys.stdout, indent=0, sort_keys=True)
```
