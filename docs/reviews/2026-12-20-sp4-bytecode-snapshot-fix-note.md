# SP4 fix note: probe bytecode snapshot invalidated inside the test session (2026-12-20)

## Finding

Step 3B of `docs/superpowers/plans/2026-12-20-sp4-final-closure.md` (local Windows full gate on clean checkout
`70096f01`) failed partition 2 on Python 3.11 and 3.14: the pytest phase hit the 300 s budget. Rerunning shard 3 alone
gave 14 failures, all in `tests/integration/test_sp4_review_host_profile.py`, all raising
`RuntimeError: unexpected bytecode cache appeared post-import: _doctor_sp2_eval.cpython-314.pyc`.

Cause: `scripts/probe_o9_hosts.py`, when imported as a module, snapshots the cache state of every `src/superbrain`
source and of itself (`_capture_pre_import_shas`), recording a missing cache as `__ABSENT__`, then restores
`sys.dont_write_bytecode`. Any later write of a tracked cache (an in-process import, a test subprocess, a parallel
shard) makes the next probe check (`_check_pyc_pre_import_safety`) report tampering. The defect only shows on a tree
without caches (CI, the gate's temp copy). The same class explains the Windows host_profile group G5 of CI run
49292823871. The probe's CLI path (`__main__`) keeps bytecode writing off and was never affected; the probe is unchanged.

## Fix (round 2, after Codex R1)

`tests/support/pyc_precompile.py` writes, before the probe's snapshot, every cache a later interpreter could write for
every tracked source, in a form the importer accepts without rewriting:

- Targets per source (`cache_targets`): the local `__pycache__` cache and the `cache_from_source` cache (which follows
  `PYTHONPYCACHEPREFIX`), each at optimization 0 and at the current level. `python -I`/`-E` children ignore the prefix
  and `PYTHONOPTIMIZE` and write the local level-0 cache, so that one is always included.
- Freshness (`is_fresh`): the full 16-byte header must match what the importer checks for a timestamp cache: magic,
  flags 0, source mtime and source size. Anything else (missing, stale, other magic, hash-based) is recompiled with
  `PycInvalidationMode.TIMESTAMP`, also under `SOURCE_DATE_EPOCH`. A fresh cache is never rewritten.
- Lock: `src/superbrain/__pycache__/.precompile.lock` (ignored directory, so one lock per tree whatever `TEMP` is),
  non-blocking attempts (`msvcrt.LK_NBLCK` / `flock(LOCK_EX|LOCK_NB)`) retried until one shared 120 s deadline on every
  OS, then `RuntimeError`.
- Entry points: `tests/conftest.py` calls it at import (before any plugin, test module or subprocess), and the only
  module that imports the probe imports `tests.support.pyc_ready` first, so it holds without the root conftest
  (`--confcutdir`, `--noconftest`).

Tests:
- `test_probe_import_snapshot_holds_every_tracked_cache_fresh_and_unchanged`: the snapshot's source set equals every
  tracked source (more than 100, so an empty snapshot fails); for every target the recorded state is a digest, the file
  is importer-fresh, and its current digest equals the recorded one. Mutation "helper returns early" on a fresh tree:
  FAIL; with the helper: PASS.
- `test_probe_snapshot_rejects_a_late_cache_only_when_it_was_missing_at_snapshot`: one child on a copy that carries the
  session caches (mtimes preserved) minus `composition/__pycache__`. Negative twin: a real late import
  (`superbrain.composition.doctor_probes_sp2`) makes the probe raise "unexpected bytecode cache appeared post-import".
  Positive twin: after a snapshot with every cache present, a real late import (`superbrain.cli.main`) passes. Both
  preconditions assert the module was not loaded yet. 7.9 s.
- Full host_profile file on fresh caches: 147 passed (Python 3.14, 130 s; Python 3.11, 160 s).
- `ruff check src tests scripts`, `mypy` with `--platform win32/linux/darwin` (684 files) and lint-imports: clean.

## Fix note

**Invariant.** A pre-import integrity snapshot taken inside a test process must not be invalidated by bytecode written
later in the same test session; every cache any later interpreter could write must exist, importer-fresh, before the
snapshot is taken.

**Sibling sweep.**
- Writers after the snapshot: in-process imports, test subprocesses (`python -I` children in `tests/support/crash.py`,
  `tests/integration/test_apply_backup_mode.py`, and ordinary `sys.executable` children), parallel gate shards, the
  gate's `--collect-only` step. Each finds the local level-0 cache and the current-level cache fresh. Checked.
- Explicit `-O`/`-OO` children: `grep '"-O"'` over src, tests, scripts finds none, so level 1/2 caches stay
  `__ABSENT__` and are never written. Under `PYTHONOPTIMIZE` the current level is precompiled too.
- `PYTHONPYCACHEPREFIX`: both the redirected and the local cache are written. The r21 test uses its own prefix on a
  copied tree outside the snapshot.
- `SOURCE_DATE_EPOCH` and caches restored from elsewhere (hash-based, other magic, truncated): not fresh by the full
  header check, so rewritten once as timestamp caches under the lock, before any snapshot.
- Same-second source edit with a different size: the size is part of the check (the `compileall` fast path omitted it).
- Concurrent sessions on one tree: serialized by the per-tree lock; the second session finds every target fresh and
  writes nothing, so it cannot rewrite a cache another session snapshotted. Python 3.11 and 3.14 caches have distinct
  tags and do not interact.
- Other probe snapshots (`_PRE_IMPORT_SHAS`, `_IMPORTED_CODE_SHAS`): sources, which no test edits in place.
- Other in-process importers of the probe: only `test_sp4_review_host_profile.py` (grep `from scripts import
  probe_o9_hosts`). Product code imports `_doctor_sp2_eval`, not the probe.
- The guard itself: `test_s2_r16_f4_*` (absent cache that appears raises) and the new negative twin both still fire.
- r21 (child sees `sys.dont_write_bytecode is False`): unaffected, no environment variable is set.
- Rejected alternative: `PYTHONDONTWRITEBYTECODE=1` for all processes. `-I` children ignore it (Codex R1 F1), and it
  costs about 0.4 s per CLI subprocess (0.55 s vs 0.95 s import, measured).

**Lens table.**

| # | Lens | Status |
|---|------|--------|
| 1 | Crash between two durable steps | holds: `py_compile` writes each cache atomically; a crash leaves missing/stale targets that the next session rewrites under the lock before its snapshot |
| 2 | Restore, rollback, migration | not applicable: no store or durable state |
| 3 | Old binaries, version fences | holds: caches carry the interpreter tag and magic; another magic is not fresh and is rewritten |
| 4 | Every path to the same invariant | fixed here: all writer kinds, prefix and optimization variants, hash-based and same-second-size cases, and the no-conftest entry; see sweep |
| 5 | Concurrency, shutdown, cutoffs | fixed here: per-tree lock independent of `TEMP`, same 120 s bounded wait on every OS, only compilation under the lock |
| 6 | Authority, identity, scope | not applicable: no authority decision |
| 7 | Fail closed at limits / unknown | holds: compile errors raise (`doraise=True`), a lock timeout raises, an unknown header is treated as stale; the probe still fails closed |
| 8 | What left, and to whom | not applicable: nothing is sent or logged |
| 9 | The world outside | holds: lock and caches live in the ignored `__pycache__`, so the tree stays git-clean; a source edited mid-session is out of scope (the source snapshot would also flag it) |
| 10 | Evidence and oracles | fixed here: oracle checks complete coverage, freshness and unchanged digest; mutation and negative/positive twins as above. Gate budget: rechecked by the 3B rerun, not claimed here |
| 11 | Document agrees with itself | holds: G5 in `C:\Users\letru\sb2-trusted-local\evidence\70096f01\a1\1c\classification.md` names this defect; no spec clause covers test-session caching |

## Codex R1 findings

| Finding | Response |
|---|---|
| F1 (P1) `-I` children and prefix/optimize variants still write caches | Fixed: local level-0 cache always written, plus redirected and current-level caches |
| F2 (P1) `compileall` fast path omits size; hash caches rewritten each session | Fixed: own full-header freshness check, timestamp mode forced; fresh caches never rewritten |
| F3 (P2) oracle passes on empty snapshot / bogus header / no digest compare | Fixed: source-set equality (more than 100), digest prefix, importer-fresh header, digest equality; real late-import twins in a child |
| F4 (P2) Windows `LK_LOCK` ~10 s give-up vs unbounded `flock`; TEMP-keyed lock | Fixed: non-blocking attempts until one 120 s deadline on every OS; lock in the tree's ignored `__pycache__` |
| F5 (P2) precompile depends on root conftest discovery | Fixed: the probe-importing module imports `tests.support.pyc_ready` first |
| F6 (P3) gate cost and platform closure overstated | Accepted: claims cut to what ran (Windows, 3.11 and 3.14); full-partition timing comes from the 3B rerun; fresh-tree precompile measured at 6.3 s once per tree, 0.2 s warm |

## Reviewer request

For each finding please include: the invariant, the lens it belongs to, and the adjacent variants you would check next
round.
