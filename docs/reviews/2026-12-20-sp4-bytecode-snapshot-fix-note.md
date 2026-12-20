# SP4 fix note: probe bytecode snapshot invalidated inside the test session (2026-12-20)

## Finding

Step 3B of `docs/superpowers/plans/2026-12-20-sp4-final-closure.md` (local Windows full gate on clean checkout
`70096f01`) failed partition 2 on Python 3.11 and 3.14: the pytest phase hit the 300 s budget. Rerunning shard 3 alone
gave 14 failures, all in `tests/integration/test_sp4_review_host_profile.py`, all raising
`RuntimeError: unexpected bytecode cache appeared post-import: _doctor_sp2_eval.cpython-314.pyc`.

Cause: `scripts/probe_o9_hosts.py`, when imported as a module, snapshots the cache state of every `src/superbrain`
source (`_capture_pre_import_shas`), recording a missing cache as `__ABSENT__`, then restores
`sys.dont_write_bytecode`. Any later import in the session writes that cache, and the next probe check
(`_check_pyc_pre_import_safety`) treats it as tampering. The defect only shows on a tree without caches (CI, the gate's
temp copy); a developer tree already holds them. The same class explains the Windows host_profile group G5 of CI run
49292823871. The probe's CLI path (`__main__`) keeps bytecode writing off and was never affected.

## Fix

`tests/conftest.py` now runs `_precompile_tracked_sources()` at import, before any test module (and so before
`scripts/probe_o9_hosts.py`) is imported: `compileall` writes fresh default-level caches for `src/superbrain` and the
probe script under an OS file lock keyed by the tree path (`msvcrt.locking` / `fcntl.flock`), so concurrent sessions on
one tree do not rewrite each other's caches (marshal output is not guaranteed byte-identical). Up-to-date caches are
never rewritten by Python, so nothing can appear or change after the snapshot. The probe itself is unchanged: its
"appeared/changed" check is a product guard.

New test `test_probe_import_snapshot_holds_a_fresh_default_pyc_for_every_tracked_source` asserts that the snapshot holds
a present, fresh default-level cache for every tracked source. RED on a fresh tree before the fix (all sources
`__ABSENT__`); GREEN after. The full host_profile file passes on a fresh tree (146 passed, 118 s, Python 3.14).

## Fix note

**Invariant.** A pre-import integrity snapshot taken inside a test process must not be invalidated by bytecode that the
test session itself writes later; every tracked cache must exist and be fresh before the snapshot is taken.

**Sibling sweep.**
- Writers of caches after the snapshot: the test process (in-process imports), test subprocesses (CLI/daemon spawns
  inherit nothing that disables writes), parallel gate shards, the gate's `--collect-only` step. All see fresh caches
  because each pytest process precompiles before collection, and Python never rewrites a fresh cache. Checked.
- Optimized caches (`.opt-1/.opt-2`): recorded `__ABSENT__`; written only by `-O/-OO` runs. `grep '"-O"'` over src,
  tests, scripts: none. Under `PYTHONOPTIMIZE`, `compileall` (optimize=-1) and `cache_from_source` both follow the
  interpreter level, and subprocesses inherit it. Holds.
- `PYTHONPYCACHEPREFIX`: `compileall` and the probe's `cache_from_source` candidate both honor `sys.pycache_prefix`.
  The r21 test uses its own prefix on a copied tree outside the snapshot. Holds.
- `SOURCE_DATE_EPOCH`: `compileall` writes checked-hash caches; import validates by hash and does not rewrite. Holds.
- Other probe snapshots: `_PRE_IMPORT_SHAS` and `_IMPORTED_CODE_SHAS` cover sources, which no test edits in place.
  Holds.
- Other importers of the probe in-process: only `test_sp4_review_host_profile.py` (grep). Product code
  (`composition/doctor_probes_sp2.py`) imports `_doctor_sp2_eval`, not the probe.
- Tests that need the probe to see an absent or appearing cache (`test_s2_r16_f4_*`) build their own map on a tmp
  module and still pass: the guard is not weakened.
- Test that a subprocess sees `sys.dont_write_bytecode is False` (r21): unaffected, no environment variable is set.
- Cost: the rejected alternative `PYTHONDONTWRITEBYTECODE=1` for all processes adds about 0.4 s per CLI subprocess
  (measured 0.55 s vs 0.95 s import); precompile costs one compile on a fresh tree and stat checks afterwards.

**Lens table.**

| # | Lens | Status |
|---|------|--------|
| 1 | Crash between two durable steps | holds: a crash mid-compile leaves caches written atomically by `py_compile`; the next session recompiles missing/stale ones |
| 2 | Restore, rollback, migration | not applicable: no store or durable state involved |
| 3 | Old binaries, version fences | holds: caches are tagged per interpreter (`cpython-311`/`cpython-314`); each version compiles its own |
| 4 | Every path to the same invariant | fixed here: in-process imports, subprocesses, parallel shards and the collect step all run after the precompile; see sweep |
| 5 | Concurrency, shutdown, cutoffs | fixed here: concurrent sessions on one tree serialize on an OS lock; only `compileall` runs under it; `msvcrt.LK_LOCK` gives up after about 10 s with `OSError` (session aborts, fail closed); `flock` waits |
| 6 | Authority, identity, scope | not applicable: no authority decision; the lock is keyed by tree path only to scope serialization |
| 7 | Fail closed at limits / unknown | holds: a compile failure raises `RuntimeError` and aborts the session; the probe check is unchanged and still fails closed |
| 8 | What left, and to whom | not applicable: nothing is sent or logged beyond compile errors on stderr |
| 9 | The world outside | holds: the lock file lives in the temp dir, outside the tree, so the tree stays clean; a source edited mid-session is out of scope (it would also break the source snapshot) |
| 10 | Evidence and oracles | fixed here: RED on a fresh tree, GREEN after; mutation "drop the precompile call" is the RED state; positive twin `test_s2_r16_f4_*` shows the guard still fires |
| 11 | Document agrees with itself | holds: `C:\Users\letru\sb2-trusted-local\evidence\70096f01\a1\1c\classification.md` G5 corrected to name this defect; no spec clause describes test-session caching |

## Reviewer request

For each finding please include: the invariant, the lens it belongs to, and the adjacent variants you would check next
round.
