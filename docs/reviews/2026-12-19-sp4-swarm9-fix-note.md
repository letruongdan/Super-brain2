# SP4 swarm-9 review: fix note (Codex round 1)

Scope: the 9 files changed between the last test-seal reseal `2609932c` and `83398d6a`
(scripts/gate.py, scripts/probe_o9_hosts.py, scripts/rehearse_m2.py,
tests/architecture/test_sp4_remed_e_gate_f19.py, tests/conftest.py,
tests/integration/test_sp4_remed_c_promotion.py, tests/integration/test_sp4_remed_d_m2.py,
tests/integration/test_sp4_skill_promotion_content_gate.py, tests/support/sp4_promotion_fixtures.py),
reviewed before resealing `.verification/task9-seal.json`. Codex review, verbatim:
`docs/reviews/2026-12-19-sp4-swarm9-codex-r1-review.md` (9 findings: P1 x3, P2 x3, P3 x3).

Every new test below was run against the pre-fix code and observed to fail. For SW9-1..3 and SW9-6
the check ran in a separate checkout of `0082d821` (the probe script is unchanged since then);
for SW9-4/5/9 it ran in the same checkout with the old fixtures; for SW9-8 the old `gate.py`
from HEAD was loaded from `git show`. SW9-7 is an oracle-strength fix: the new test asserts its
own discriminating power by running two mutants (serial split disabled; serial cost zeroed) and
requiring a different placement.

Lens numbers refer to `skills/review-lens/SKILL.md`:
1 crash between durable steps, 2 restore/rollback, 3 old binaries/data, 4 every path,
5 concurrency/shutdown, 6 authority/identity/scope, 7 fail closed at limits, 8 what left and to whom,
9 world outside the daemon, 10 evidence and oracles, 11 document agrees with itself.

---

## SW9-1 (P1): retry could publish changed temp bytes

**Fix.** `_atomic_write_bytes` re-reads the staged temp under the pin before every replace attempt
and requires `(physical id, bytes) == (tmp_phys, payload)`; after the replace it re-reads the
destination and requires the same, raising `published content differs` otherwise.

**Invariant.** The bytes an atomic write reports as published are the payload it was asked to write.

**Sibling sweep.**
- First attempt: covered too (the check runs on every attempt, not only on retries).
- Post-replace: new content check; the replace stays claimed in the ledger so rollback sees it
  (`written_phys == cur_phys`, `written_sha != cur_sha`, so rollback refuses with "edited in-place"
  and does not delete).
- Rollback writes go through the same function, so they get the same checks.
- Batch post-replace check in `main()` (identity only): now also requires a ledger entry, which
  exists only when this call replaced. Content is verified inside `_atomic_write_bytes`.
- Remaining window: an in-place edit after the post-replace read is outside what a writer can
  prove. Readers of receipts verify the receipt signature/digest themselves.

**Lens table.**

| Lens | Status |
|---|---|
| 1 | fixed here: ledger entry written before replace, so an interruption after replace keeps the claim |
| 2 | holds: rollback refuses a destination whose bytes are not the claimed write |
| 3 | not applicable: no persisted format change |
| 4 | fixed here: first attempt, retries, rollback writes share one check |
| 5 | fixed here: edits during the retry sleep are detected |
| 6 | holds: physical id compared on every read |
| 7 | holds: bounded read `max_bytes=len(payload)` raises on growth |
| 8 | fixed here: what was published is re-read and compared |
| 9 | fixed here: concurrent writer in the output dir is the modelled actor |
| 10 | fixed here: two RED tests (`..._never_publishes_changed_temp_bytes`, `..._fails_when_published_bytes_differ`) |
| 11 | holds: docstring unchanged and still accurate |

## SW9-2 (P1): retry could overwrite a destination that appeared or changed

**Fix.** Before the first attempt the function records the destination state
(`inspect_regular_child_identity`: missing / valid+id / unsafe); every attempt requires the same
state, so a retry can only replace what the first attempt would have replaced.

**Invariant.** A retried write may only replace the destination state observed before its first attempt.

**Sibling sweep.**
- Guarded batch writes (`_EXPECTED_TARGET_GUARD`) already checked identity and content; the new
  check also covers unguarded calls: the staging path in `main()` and direct `_persist_receipt_json` callers.
- Rollback writes are guarded and now also get the state check.
- In-place edit of an existing destination between attempts: for guarded paths the content check
  catches it. For unguarded writes the first attempt would overwrite it anyway, so a retry does the same.

| Lens | Status |
|---|---|
| 1 | holds: refusal leaves no claim (ledger restored to prior entries) |
| 2 | holds: see SW9-3 for the rollback side |
| 3 | not applicable |
| 4 | fixed here: guarded and unguarded callers share the check |
| 5 | fixed here: change during the retry sleep refused |
| 6 | fixed here: destination identity/absence bound across attempts |
| 7 | holds: "unsafe" initial state must stay identical; any change refuses |
| 8 | holds |
| 9 | fixed here |
| 10 | fixed here: parametrised RED test for absent and present destinations |
| 11 | holds |

## SW9-3 (P1): rollback could delete a foreign file that had the intended bytes

**Fix.** The ledger entry is written immediately before `os.replace` (and restored to its prior
value if the replace raises), so "this batch replaced the destination" is recorded exactly. Rollback
no longer uses the recomputed receipt digest (`fallback_new_sha`, removed) as ownership proof: with
no ledger entry it never deletes or rewrites; a destination still equal to its prior state is
skipped first.

**Invariant.** Rollback only undoes a destination this batch is recorded as having replaced.

**Sibling sweep.**
- `persisted_history` entries, forward-pass post-replace check, rollback delete path and rollback
  rewrite path all checked.
- An interruption after the ledger write but before the replace leaves a claim with a different
  physical id. Rollback then either skips (prior unchanged, or still missing) or refuses with
  "identity drifted". It fails closed and never deletes.
- Staging ledger (`stage_ledger`) uses the same function; claims now exist only for real replaces.

| Lens | Status |
|---|---|
| 1 | fixed here: claim recorded before the replace |
| 2 | fixed here: rollback ownership by recorded identity only |
| 3 | not applicable |
| 4 | holds: delete and rewrite rollback branches share the ownership rule |
| 5 | holds |
| 6 | fixed here: ownership by physical id, not by content |
| 7 | holds: unknown ownership leaves the file |
| 8 | holds |
| 9 | fixed here: identical-bytes concurrent writer |
| 10 | fixed here: `test_swarm9_batch_rollback_keeps_foreign_receipt_with_intended_bytes` drives `main()` |
| 11 | holds |

## SW9-6 (P2): failed temp deletion was silent

**Fix.** If deleting the staged temp fails after a failed write, the raised exception gets a note
(`staged temp file left behind after failed write: <name>`). The original exception type is kept,
so a `KeyboardInterrupt` is not turned into an `OSError`.

**Invariant.** A failed write reports every temp file it owns and could not remove.

**Sibling sweep.** Rollback delete failures already raise ("failed deleting newly written receipt").
The other `delete_regular_child` callers in the script were checked: rollback and empty-dir cleanup
both report failures. Temps from non-retryable errors and interrupted sleeps go through the same handler.

| Lens | Status |
|---|---|
| 1 | holds |
| 2 | not applicable |
| 3 | not applicable |
| 4 | fixed here: one handler for every failure path |
| 5 | holds: interrupt type preserved |
| 6 | holds: delete bound to `tmp_phys` |
| 7 | fixed here: unknown leftover reported |
| 8 | fixed here |
| 9 | holds |
| 10 | fixed here: `test_swarm9_atomic_write_reports_temp_left_behind` |
| 11 | holds |

## SW9-4 (P2): failed module-store root removal lost tracking

**Fix.** `RuntimePromotionStore.close()` re-adds its root to `_CREATED_DIRS` when removal fails, so
per-test or exit cleanup retries it.

**Invariant.** A temp root stays tracked until its removal succeeds or its absence is confirmed.

**Sibling sweep.** `retain_across_tests`, per-test cleanup loop, atexit store loop, and template
dirs were all checked. Template dirs are removed only at exit (best effort, errors cannot be
reported there); they are never deleted while the process runs.

| Lens | Status |
|---|---|
| 1 | not applicable: test-only |
| 2 | not applicable |
| 3 | not applicable |
| 4 | fixed here: per-test and module stores share `close()` |
| 5 | fixed here: teardown failure leaves a retry path |
| 6 | not applicable |
| 7 | fixed here |
| 8 | not applicable |
| 9 | holds: AV/lock modelled by failing rmtree |
| 10 | fixed here: `test_swarm9_promotion_cleanup_keeps_failed_module_root_tracked` |
| 11 | holds |

## SW9-5 (P2): `Path.exists()` could hide an inaccessible root

**Fix.** New `_remove_tree()` calls `shutil.rmtree` and treats only `FileNotFoundError` as
"absent"; both `close()` and the per-test loop use it instead of `exists()` + `rmtree`.

**Invariant.** Only confirmed absence counts as removal.

**Sibling sweep.** The one remaining `exists()` is in the atexit template loop, which is
best-effort with `ignore_errors` and suppressed; nothing reads its result afterwards.

| Lens | Status |
|---|---|
| 1-3 | not applicable: test-only |
| 4 | fixed here: both removal paths use `_remove_tree` |
| 5 | holds |
| 6 | not applicable |
| 7 | fixed here |
| 8 | not applicable |
| 9 | holds |
| 10 | fixed here: `test_swarm9_promotion_cleanup_never_takes_an_inaccessible_root_as_removed` |
| 11 | holds |

## SW9-9 (P3): one failed root reported twice

**Fix.** The per-test loop skips roots of stores whose `close()` failed in this pass, as well as
roots of stores still open.

**Invariant.** Cleanup reports each failed resource once.

**Sibling sweep.** Store-close failure, rmtree failure inside `close()`, and the plain-dir failure
paths were all checked; existing combined-failure assertions still pass.

| Lens | Status |
|---|---|
| 1-3, 6, 8 | not applicable: test diagnostics |
| 4 | fixed here |
| 5 | holds |
| 7 | holds |
| 9 | holds |
| 10 | fixed here: `test_swarm9_promotion_cleanup_reports_one_locked_root_once` |
| 11 | holds |

## SW9-7 (P3): serial-tail oracle did not exercise serial accounting

**Fix.** The mixed inventory in `test_partition_files_is_independent_of_worker_cpu_count` now uses
real serial node IDs. The new test `test_swarm9_partition_files_counts_serial_tail_on_multi_shard_path`
asserts that the inventory really has serial nodes, pins the exact placement for `shards=4`, and
shows that both mutants change it.

**Invariant.** A scheduling oracle must fail when the behaviour it names is removed.

**Sibling sweep.** The `m4a` assertion (single-shard bypass) and CPU-independence oracles were checked
and kept; the bad-shard loop now also covers `True`, `1.5`, `2.0` and `"4"` (see SW9-8).

| Lens | Status |
|---|---|
| 1-3, 5, 6, 8, 9 | not applicable: test oracle |
| 4 | holds |
| 7 | holds |
| 10 | fixed here |
| 11 | fixed here: test docstring states the real inventory |

## SW9-8 (P3): non-integer shard counts accepted

**Fix.** `_is_positive_shard_count()` (int, not bool, `>= 1`) is used by both `partition_files` and
`run_gate`. The CLI's `type=int` parser already rejects fractions.

**Invariant.** A shard count is a positive integer at every entry point.

**Sibling sweep.** `partition_files`, `run_gate`, `main` and `shard_files` (internal, fed by validated values) were all checked.

| Lens | Status |
|---|---|
| 1-3, 5, 6, 8, 9 | not applicable |
| 4 | fixed here: one predicate for both entry points |
| 7 | fixed here |
| 10 | fixed here: bad-shard loop extended; old `gate.py` shown to accept `1.5` and `2.0` |
| 11 | holds |

---

## Not changed, with reason

- Codex's timing estimate (two execution shards: 354-462 s) is a scheduling model, not a
  measurement; the hosted CI uses the four-shard partition. Hosted budget compliance is unverified
  here, as Codex also states.
- Format drift reported by `ruff format --check` predates this change (old `gate.py` fails the same
  check); `ruff check` is clean.

## Verification

Python 3.14.3: SP4 set (tests/architecture plus host_profile, o9_config_store, review_admission, review_input, review_commit_restore, m2_rehearsal, remed_a_o9_daemon, remed_c_promotion, remed_d_m2, skill_promotion_content_gate): 904 passed, 4 skipped. ruff check and `mypy src tests scripts` (682 files) clean. POSIX not run.
