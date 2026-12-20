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

## Fix (round 4, after Codex R1-R3)

Scope (narrowed in round 4 after three rounds in this area, as the review lens and Codex R3 recommend): one run per
tree at a time, where a run is one pytest invocation or one gate run with its parallel shards, at optimization level 0.
Another run started concurrently on the same tree (optimized or not, with or without an early probe-importing plugin),
like a source edited mid-run, is outside the guarantee. The gate copies the project to its own temp tree per run and CI
checks out a fresh tree, so both are inside the scope. Within a run, test-owned cache mutation is moved to private
copies (R3-F3).

`tests/support/pyc_precompile.py`:

- Scope: test sessions run at optimization level 0 (pytest under `-O` strips every `assert`). `precompile_tracked_sources`
  raises before touching the lock or any file when `sys.flags.optimize` is set, so no cooperating session or child
  creates level-1/2 caches; one that is initially absent stays `__ABSENT__` in the snapshot and absent on disk (an
  existing one is handled in the next bullets but one).
- Targets per source (`cache_targets`): the local level-0 `__pycache__` cache (what `python -I`/`-E` children write,
  ignoring `PYTHONPYCACHEPREFIX`) and the `cache_from_source` level-0 cache (which follows the prefix).
- Existing optimization-level caches (`existing_optimized_caches`): nothing in scope creates level-1/2 caches, but the
  probe validates every existing candidate, so an existing stale or corrupt one is rewritten at its own level.
- Freshness (`is_fresh`, conservative importer readiness plus structural payload validity, not semantic equality with
  the source; see the guarantee boundary): magic, flags 0, source mtime and size, and a body consumed entirely by one
  code object (the probe's `bio.tell()` rule; the importer alone would accept trailing bytes). It is
  stricter than the importer (flags must be 0): a cache the importer would accept but `is_fresh` rejects is rewritten
  once, before any snapshot. A truncated or corrupt body is rewritten rather than left for a later import to trip on.
  Writes use `PycInvalidationMode.TIMESTAMP`, also under `SOURCE_DATE_EPOCH`. A fresh cache is never rewritten.
- Lock: `src/superbrain/__pycache__/.precompile.lock` (ignored directory: one lock per tree whatever `TEMP` is),
  non-blocking attempts retried only on contention errnos (`EACCES`, `EAGAIN`/`EWOULDBLOCK`, `EDEADLK`) until one
  120 s deadline on every OS, then `RuntimeError`; any other locking error propagates at once.
- Fail closed on order (R5): whenever a probe loaded from the same tree is already imported, the helper raises before
  taking the lock, whether or not anything is left to write, because that snapshot predates preparation and a cache
  may already have been written in between (an explicit plugin that imports the probe before conftest is refused,
  not silently broken). Only a caller that re-captures the snapshot passes
  `voids_live_probe_snapshot=True` (the positive twin below).
- Entry points: `tests/conftest.py` calls it at import; the only module importing the probe imports
  `tests.support.pyc_ready` first, so it holds without the root conftest.

Tests:
- `test_probe_import_snapshot_holds_every_level0_cache_importer_valid_and_unchanged`: paths and checks derived in the
  test, not from the helper. The snapshot's source set equals every tracked source (more than 100); for the local and
  `cache_from_source` level-0 path of each, the recorded state is a digest, the importer's own checks
  (`_classify_pyc`, `_validate_timestamp_pyc` / `_validate_hash_pyc`, as `get_code` calls them) accept the cache and
  its body unmarshals to a code object, and the current digest equals the recorded one; at least one path per source
  is checked. Mutations on a fresh tree: `cache_targets` returning `[]` FAIL; `is_fresh` always true FAIL; helper
  returning early FAIL. `PYTHONOPTIMIZE=1` session: refused at conftest.
- `test_probe_snapshot_rejects_a_late_cache_only_when_it_was_missing_at_snapshot`: one child, environment without
  `PYTHONOPTIMIZE`/`PYTHONDONTWRITEBYTECODE`/`PYTHONPYCACHEPREFIX`, no `assert` on the checked path, explicit
  precondition results. Copy of the tree with this session's caches minus `composition/__pycache__` and
  `cli/__pycache__`. Negative twin: late import of `superbrain.composition.doctor_probes_sp2`, the probe raises
  "unexpected bytecode cache appeared post-import" for one of that package's caches ("changed" or another file would
  fail the test). Positive twin: `cli/main`'s cache is absent, `precompile_tracked_sources(copy)` makes it
  importer-fresh, the snapshot is re-captured, the late import of `superbrain.cli.main` passes, the cache is unchanged,
  and the pin map holds both `cli/main.py` and its cache with current digests. Mutations: no-op repair FAIL; pin map
  without `cli/main` FAIL. About 9 s.
- Full host_profile file on fresh caches: 147 passed (Python 3.14, 126 s; Python 3.11, 164 s).
- `ruff check src tests scripts`, `mypy` with `--platform win32/linux/darwin` (684 files) and lint-imports: clean.

## Fix note

Guarantee boundary (R4-F1): the helper guarantees snapshot stability (no tracked cache appears or changes after the
snapshot within a run). It does not prove that a pre-existing, importer-valid cache is semantically equal to its
source: a cache compiled under other settings (`-X no_debug_ranges`) or restored from foreign code with matching
mtime and size still fails the probe's code comparison ("bytecode object diverges from source"), exactly as before
this fix. That is the product guard working, not a snapshot invalidation; clean trees (CI, the gate's copy) never hold
such caches, and proving equality would recompile every source in every session (about 6 s).

**Invariant.** A pre-import integrity snapshot taken inside a test process must not be invalidated by bytecode written
later in the same test session; every cache any cooperating interpreter of that session could write must exist,
importer-valid, before the snapshot is taken, and nothing that could void a live snapshot may write.

**Sibling sweep.**
- Writers after the snapshot: in-process imports, test subprocesses (`python -I` children in `tests/support/crash.py`,
  `tests/integration/test_apply_backup_mode.py`, ordinary `sys.executable` children), parallel gate shards, the gate's
  `--collect-only` step. All belong to one run, run at level 0 and find both level-0 targets valid. Checked.
  Independent runs on the same tree at the same time are outside the scope (see Scope).
- Optimization: explicit `-O`/`-OO` children: `grep '"-O"'` over src, tests, scripts finds none. `PYTHONOPTIMIZE` makes
  the session refuse at conftest before writing; children inherit the session's level 0.
- `PYTHONPYCACHEPREFIX` (R6): a relative prefix is refused at preparation, because a recorded relative cache path
  names another file after any chdir (two host_profile tests chdir), and children would inherit it. With an absolute
  prefix both the redirected and the local level-0 cache are written; the whole host_profile file passes under an
  absolute prefix (149 passed). The r21 test uses its own prefix
  on a copied tree outside the snapshot.
- Restored or foreign caches (hash-based, flags 2, other magic, truncated header or body): not fresh, rewritten under
  the lock before any snapshot.
- Same-second source edit with a different size: size is part of the check.
- Processes of one run that start the helper together (collect step and shards): serialized by the per-tree lock;
  the later ones find every target fresh and write nothing. Python 3.11 and 3.14 caches carry distinct tags.
- Order: a same-tree probe already imported when the helper is called makes it refuse outright (fail closed), even
  with every cache fresh. Legitimate calls: conftest (before any test module) and `pyc_ready` (imported just before
  the probe, once per interpreter); the gate tests that call `pytest.main` twice run in a subprocess that never loads
  the probe.
- Other probe snapshots (`_PRE_IMPORT_SHAS`, `_IMPORTED_CODE_SHAS`): sources, which no test edits in place.
- Other in-process importers of the probe: only `test_sp4_review_host_profile.py` (grep `from scripts import
  probe_o9_hosts`). Product code imports `_doctor_sp2_eval`, not the probe.
- The guard itself: `test_s2_r16_f4_*` and the new negative twin still fire.
- r21 (child sees `sys.dont_write_bytecode is False`): unaffected, no environment variable is set.
- Rejected alternatives: `PYTHONDONTWRITEBYTECODE=1` (ignored by `-I` children, about 0.4 s per CLI subprocess);
  precompiling level 1/2 as well (triples fresh-tree compile, about 6.3 s per level, for configurations the suite
  cannot run under).

**Lens table.**

| # | Lens | Status |
|---|------|--------|
| 1 | Crash between two durable steps | holds: `py_compile` writes each cache atomically; a crash leaves missing/stale targets rewritten by the next session before its snapshot |
| 2 | Restore, rollback, migration | not applicable: no store or durable state |
| 3 | Old binaries, version fences | holds: other magic or foreign headers are not fresh and are rewritten; caches carry the interpreter tag |
| 4 | Every path to the same invariant | fixed here: all writer kinds, prefix, optimization (refused), restored caches, same-second size, no-conftest entry, early probe import (refused) |
| 5 | Concurrency, shutdown, cutoffs | fixed here: per-tree lock independent of `TEMP`, one 120 s bounded wait on every OS, only compilation under the lock |
| 6 | Authority, identity, scope | not applicable: no authority decision |
| 7 | Fail closed at limits / unknown | fixed here: optimized session, early probe import, lock timeout and compile errors all raise; unknown header or body counts as stale |
| 8 | What left, and to whom | not applicable: nothing is sent or logged |
| 9 | The world outside | holds: lock and caches live in the ignored `__pycache__`; processes outside the test session (a user's own `python -O` on the tree, a source edited mid-session) are out of scope, and the source snapshot would flag an edit |
| 10 | Evidence and oracles | fixed here: oracle independent of the helper, importer's own checks, three mutations caught, twins without `assert` on the checked path. Gate budget: checked by the 3B rerun, not claimed here |
| 11 | Document agrees with itself | holds: G5 in `C:\Users\letru\sb2-trusted-local\evidence\70096f01\a1\1c\classification.md` names this defect; no spec clause covers test-session caching |

## Codex R1 findings

| Finding | Response |
|---|---|
| F1 (P1) `-I` children and prefix/optimize variants still write caches | Fixed: local and redirected level-0 caches; optimized sessions refused (R2) |
| F2 (P1) `compileall` fast path omits size; hash caches rewritten each session | Fixed: own full check incl. size and body, timestamp mode forced, fresh caches never rewritten |
| F3 (P2) weak oracle | Fixed: independent oracle (R2) |
| F4 (P2) lock give-up asymmetry; TEMP-keyed lock | Fixed: one 120 s deadline everywhere; lock in the tree |
| F5 (P2) depends on root conftest | Fixed: `pyc_ready` import; early probe import refused (R2) |
| F6 (P3) claims overstated | Accepted: claims limited to what ran; full-partition timing from the 3B rerun |

## Codex R2 findings

| Finding | Response |
|---|---|
| R2-F1 (P1) concurrent session at another optimization level writes level-1/2 caches | Fixed within one run: helper refuses any optimized session before touching the lock or files, so level 0 is the only level a run's processes write; a concurrent independent run is out of scope (R3-F1) |
| R2-F2 (P2) `is_fresh` accepts truncated body; rejects flags 2 | Fixed: body must unmarshal to a code object; stricter-than-importer flags documented (only causes a pre-snapshot rewrite) |
| R2-F3 (P2) oracle shares `cache_targets`/`is_fresh`, passes on empty targets | Fixed: paths derived in the test, importer's own validators, checked-count assertion; empty-targets and always-fresh mutations now FAIL |
| R2-F4 (P2) child check inside `assert`; positive twin cache state assumed | Fixed: no `assert` on the checked path, `PYTHONOPTIMIZE` dropped, explicit precondition output; positive twin runs the helper on the copy before re-capturing |
| R2-F5 (P3) explicit plugin importing the probe first | Fixed as fail closed: helper refuses to write while a probe from the same tree is loaded |

## Codex R3 findings

| Finding | Response |
|---|---|
| R3-F1 (P1) an optimized concurrent session with an early probe-importing plugin writes an opt cache before refusal | Scope narrowed (Codex's option): one run per tree at a time; concurrent runs on one tree are out of scope like mid-run source edits. Within a run every process is level 0 (refused otherwise, children inherit) |
| R3-F2 (P2) positive twin passes with a no-op repair | Fixed: `cli` caches also removed; the child proves `cli/main` cache absent before repair, importer-fresh after, unchanged after the late import, and checks the negative's cache filename. No-op repair mutation: FAIL (`ABSENT True, FRESH False, POS RAISED`) |
| R3-F3 (P2) `test_s2_r11_f2_*` overwrites the shared `review_profile` cache | Fixed: the tampered cache is a private copy that `__spec__.cached` points at (monkeypatched); the shared cache is never written. Sweep: every other `py_compile`/`write_bytes` on a cache in tests targets `tmp_path` |
| R3-F4 (P2) existing stale opt caches; trailing payload bytes | Fixed: existing level-1/2 caches validated and rewritten at their level; full-consumption rule in helper and oracle. Planted junk-suffixed level-0 and stale opt-1 caches: repaired (PASS); with both checks removed: oracle FAIL |
| R3-F5 (P3) permanent lock errors consume the deadline | Fixed: only contention errnos are retried |

## Codex R4 findings

| Finding | Response |
|---|---|
| R4-F1 (P2) importer-valid caches from other compile settings fail the probe's code comparison | Excluded explicitly (Codex's second option): guarantee boundary paragraph above; product guard preserved and unchanged |
| R4-F2 (P3) positive twin accepts any non-empty pin map | Fixed: the pin map must hold `cli/main.py` and its cache with current digests; omission mutation FAIL |
| R4-F3 (P3) sweep still claims concurrent independent sessions; twin description stale | Fixed: sweep limited to one run's cooperating processes; twin description synced |

## Codex R5 findings

| Finding | Response |
|---|---|
| R5-F1 (P2) an early probe snapshot can already be void when nothing is left to write | Fixed by a simpler contract: refuse whenever a same-tree probe is loaded, unless the caller re-captures; new test `test_bytecode_preparation_refuses_once_the_probe_is_loaded_even_with_nothing_left_to_write` (all caches fresh, still refused) |
| R5-F2 (P3) wording promises probe acceptance; absent-optimized statement unqualified | Fixed: `is_fresh` docstring and fix note describe conservative importer readiness and structural validity; absent statement limited to initially absent caches. Archived R4 review trailing whitespace stripped |

## Codex R6 findings

| Finding | Response |
|---|---|
| R6-F1 (P2) relative cache prefix loses identity after chdir | Fixed by explicit startup rejection (Codex's second option): `precompile_tracked_sources` raises on a relative `sys.pycache_prefix` before anything else touches the tree; test `test_bytecode_preparation_refuses_a_relative_cache_prefix` (relative refused, absolute passes that check); a real session with `PYTHONPYCACHEPREFIX=relpfx` stops at conftest; the full file passes under an absolute prefix. Variants: nested start directory and children with another cwd see only an absolute prefix; `__spec__.cached` derives from it |

## Reviewer request

For each finding please include: the invariant, the lens it belongs to, and the adjacent variants you would check next
round.
