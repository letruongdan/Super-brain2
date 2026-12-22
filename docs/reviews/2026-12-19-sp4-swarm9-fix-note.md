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

---

# Round 2 (Codex: `docs/reviews/2026-12-19-sp4-swarm9-codex-r2-review.md`, 8 findings)

Codex judged SW9-1, SW9-8 and SW9-9 closed and the others partly closed. Every round-2 test was run
against the round-1 code (`b344c553`, in a separate checkout) and observed to fail. The exception is
the extended SW9-7 oracle, which by design passes on both versions; it kills the mixed-file mutant
inside the test.

## SW9-R2-1 (P1): "unsafe" compared equal to "unsafe"

**Fix.** A destination whose initial state is `unsafe` is refused before any attempt. Only
`missing` or a verified regular file may be replaced.
**Invariant.** Replacement requires a positively established destination identity or confirmed absence.
**Sibling sweep.** Guarded batch writes already required `missing` or a matching valid identity.
Staging writes and direct callers now get the same rule. Rollback writes are guarded with the current
valid identity.

| Lens | Status |
|---|---|
| 1-3, 8 | not applicable |
| 4 | fixed here: one rule for guarded and unguarded writes |
| 5 | holds |
| 6 | fixed here |
| 7 | fixed here: unknown state refuses |
| 9 | fixed here: FIFO / unreadable object |
| 10 | fixed here: `test_swarm9_r2_atomic_write_refuses_unsafe_destination_state` |
| 11 | holds |

## SW9-R2-2 (P1): destination could change during the new temp re-read

**Fix.** Each attempt now runs: backup-handle close (first attempt only), temp re-read, expected-target
guard, then destination checks last (parent pin, temp identity, reparse, destination state equal to
the first observation), then an in-memory ledger update and the replace. No filesystem operation sits
between the last destination check and `os.replace`.
**Invariant.** Destination authorization is checked after every other preparatory filesystem operation.
**Residual limit (stated rather than parked; accepted by Codex in round 3 under the owner-only,
trusted-same-user model).** A foreign process that replaces an existing destination in the gap
between the final identity check and `os.replace` (after round 3 that gap holds only in-memory
ledger bookkeeping)
cannot be detected by any rename-based writer. Neither Windows nor POSIX offers a compare-and-swap
rename. This gap existed before the swarm change and is the same for the guarded batch path. For an
absent destination a no-overwrite publish (`os.link`) could close it, but that changes the
publication primitive for every receipt write. It is left to the owner's decision and was not done here.

| Lens | Status |
|---|---|
| 1-3, 8 | not applicable |
| 4 | fixed here: same order on every attempt and for every caller |
| 5 | fixed here: no extra operation inside the window |
| 6 | holds |
| 7 | holds |
| 9 | partly: see residual limit |
| 10 | fixed here: `test_swarm9_r2_atomic_write_checks_destination_after_reading_temp` |
| 11 | fixed here: this note states the residual gap |

## SW9-R2-3 (P1): an error after a completed rename dropped the claim

**Fix.** When `os.replace` raises, the destination is inspected. If it now is our temp (`valid`,
`tmp_phys`), the write counts as replaced: the claim is kept, the temp is not deleted, and the
error propagates so rollback runs. Only otherwise is the ledger restored, and the retry considered.
**Invariant.** An ambiguous publication outcome keeps enough identity evidence to reconcile the real state.
**Sibling sweep.** Retryable errors after a completed rename now stop retrying, because the destination
state has changed. Non-retryable errors and rollback writes take the same path.

| Lens | Status |
|---|---|
| 1 | fixed here |
| 2 | fixed here: rollback sees the claim |
| 3 | not applicable |
| 4 | fixed here |
| 5 | holds |
| 6 | holds: decided by physical id |
| 7 | holds |
| 8 | holds |
| 9 | fixed here: network-filesystem ambiguous rename |
| 10 | fixed here: `test_swarm9_r2_atomic_write_keeps_claim_when_replace_errors_after_publishing` |
| 11 | holds |

## SW9-R2-4 (P2): a staged receipt could escape cleanup

**Fix.** The staging loop records a staged receipt from the ledger in a `finally`, so a probe that
fails after publishing still leaves the file known to `stage_tree.cleanup()`. `_ProbeTempTree.cleanup()`
now returns the result and prints a stderr diagnostic when it leaves anything in place. This covers
all four call sites.
**Invariant.** Every owned staging artifact stays discoverable by cleanup, and incomplete cleanup is reported.
**Sibling sweep.** The other trees (`tmp_tree`, `ver_tree`) were checked: they record via
`write_recorded` and `mkdir_recorded` at creation. Their cleanup results are now reported by the same method.

| Lens | Status |
|---|---|
| 1 | fixed here |
| 2-3 | not applicable |
| 4 | fixed here: all `_ProbeTempTree.cleanup` callers |
| 5 | holds |
| 6 | holds: deletion still bound to recorded identity |
| 7 | fixed here: leftover reported |
| 8 | fixed here |
| 9 | holds |
| 10 | fixed here: `test_swarm9_r2_staged_receipt_is_cleaned_when_the_probe_fails_after_publishing` (real staging publish) |
| 11 | holds |

## SW9-R2-5 (P2): notes lost in rollback; false "left behind" note

**Fix.** Rollback error details join `str(exc)` with the exception's notes. The leftover note is
added only when the temp still exists with our identity. The `BrainError`→`OSError` conversion at
the end of `_atomic_write_bytes` copies notes.
**Invariant.** Cleanup diagnostics are accurate and survive translation and aggregation.
**Sibling sweep.** Rollback aggregation, `BrainError` conversion and the leftover note were checked.
The batch's final `RuntimeError` carries the details string.

| Lens | Status |
|---|---|
| 1-3, 5, 6 | not applicable |
| 4 | fixed here |
| 7 | holds |
| 8 | fixed here |
| 9 | holds |
| 10 | fixed here: `test_swarm9_r2_temp_notes_are_accurate_and_survive_conversion`, `test_swarm9_r2_rollback_errors_keep_exception_notes` |
| 11 | holds |

## SW9-R2-6 (P2): descendant `FileNotFoundError` taken as root removal

**Fix.** `_remove_tree` treats `FileNotFoundError` as success only if `os.lstat(root)` then also
reports the root missing. Otherwise it re-raises.
**Invariant.** Tracking is released only after the tracked root itself is confirmed gone.

| Lens | Status |
|---|---|
| 1-3, 6, 8 | not applicable |
| 3 (Python versions) | fixed here: Python 3.11/3.12 mid-walk behaviour |
| 4 | holds: single helper |
| 5 | holds |
| 7 | fixed here |
| 9 | holds |
| 10 | fixed here: `test_swarm9_r2_remove_tree_only_trusts_root_absence` |
| 11 | holds |

## SW9-R2-7 (P2): repeated `close()` could delete a recreated root

**Fix.** Stores carry `_owns_root`. A successful removal clears it, as does handing the root over as a
template. When `close()` fails to remove the root, the store is registered in
`_PENDING_ROOT_OWNERS`. If the per-test loop later removes that root, it clears the store's
ownership, so neither path deletes a directory recreated after removal.
**Invariant.** Completed cleanup gives up authority over the former location.
**Sibling sweep.** The following were checked: repeated successful close, close-retry after a failed
removal, cleanup-loop removal of a pending root, template seed stores (`_owns_root = False` at
hand-over), retained module stores, and cloned stores (`_owns_root = True`).

| Lens | Status |
|---|---|
| 1-3, 8 | not applicable |
| 4 | fixed here |
| 5 | holds |
| 6 | fixed here |
| 7 | holds |
| 9 | holds |
| 10 | fixed here: `test_swarm9_r2_repeated_close_never_deletes_a_recreated_root` |
| 11 | holds |

## SW9-R2-8 (P3): mixed parallel/serial file not covered

**Fix.** The serial-tail test adds `test_sp2_5_production_wiring.py::test_par`, pins the placement,
and requires that zeroing that mixed file's serial cost changes it (this is Codex's mutant).
**Invariant.** The scheduling oracle detects omitted serial accounting for mixed files.

| Lens | Status |
|---|---|
| 1-9 | not applicable: test oracle |
| 10 | fixed here |
| 11 | holds |

Round-2 verification (Python 3.14.3): same SP4 set, 912 passed, 4 skipped. ruff check and `mypy src tests scripts` (682 files) clean. POSIX not run.

---

# Round 3 (Codex: `docs/reviews/2026-12-19-sp4-swarm9-codex-r3-review.md`, 4 findings)

Codex closed SW9-R2-1, R2-6 and R2-8. It accepted the residual rename gap and does not require
`os.link`. Each round-3 test was run against the round-2 code (`60f7c581`, in a separate checkout)
and observed to fail.

## SW9-R3-1 (P1): an inconclusive post-error look dropped the claim

**Fix.** After `os.replace` raises, the claim is restored (and a retry considered) only when the
destination is positively not ours: missing, or valid with a different identity. If it is ours, the
write counts as replaced. If the look is inconclusive (`unsafe`), the claim is kept and the error
propagates without retry. Rollback, or the staging record in its `finally`, then reconciles by identity.
**Invariant.** An ambiguous publication outcome keeps its ownership evidence until the state is positively reconciled.
**Sibling sweep.** The temp-delete path deletes by identity, so after an actual rename it finds the
name missing and adds no note. Staging cleanup deletes only the recorded identity. Rollback skips a
destination that is missing or still equal to its prior state.

| Lens | Status |
|---|---|
| 1 | fixed here |
| 2 | fixed here: rollback reconciles |
| 3, 8 | not applicable |
| 4 | fixed here: batch, staging, rollback writes |
| 5 | holds |
| 6 | holds |
| 7 | fixed here: unknown keeps the claim |
| 9 | fixed here |
| 10 | fixed here: `test_swarm9_r3_inconclusive_look_after_replace_error_keeps_claim` |
| 11 | holds |

## SW9-R3-2 (P1): payload hashed inside the final window

**Fix.** `payload_sha` is computed once before the attempt loop. The ledger update between the last
destination check and the replace is now dictionary assignment only.
**Invariant.** Payload-dependent work finishes before the final destination check.

| Lens | Status |
|---|---|
| 1-3, 6-8 | holds / not applicable |
| 4 | fixed here: identical keys and aliases share one digest |
| 5 | fixed here |
| 9 | fixed here: residual gap is now bookkeeping only |
| 10 | fixed here: `test_swarm9_r3_payload_hashed_once_before_destination_checks` |
| 11 | fixed here: residual-limit text updated |

## SW9-R3-3 (P2): unverifiable temp cleanup was silent

**Fix.** After a failed temp delete, the temp state decides the note. `valid` with our identity adds
"left behind". `unsafe` adds "cleanup of staged temp file could not be verified". Missing, or a
foreign identity, adds no note.
**Invariant.** A cleanup failure distinguishes confirmed absence or foreign ownership from an unresolved outcome.

| Lens | Status |
|---|---|
| 1-3, 5, 6 | not applicable / holds |
| 4 | fixed here |
| 7 | fixed here |
| 8 | fixed here |
| 9 | holds |
| 10 | fixed here: `test_swarm9_r3_unverifiable_temp_cleanup_is_reported` |
| 11 | holds |

## SW9-R3-4 (P2): pending root ownership was pathname-based

**Fix.** Store roots are tracked with their physical identity, `(st_dev, st_ino)` recorded at creation
by `_track_created_dir`. `_remove_tree` checks it before deleting. A missing root counts as removed.
A different directory at the path raises `_RootReplacedError` and is not deleted. Tracking is dropped,
and the owning store gives up ownership (in `close()` and in the per-test loop via
`_PENDING_ROOT_OWNERS`), so the error is reported once and not retried against the replacement.
**Invariant.** Recursive deletion stays bound to the physical directory the cleanup originally owned.
**Sibling sweep.** The following were checked: first `close()` with no prior failure (identity checked
too), close retry after failure, the per-test loop, retained module stores (identity kept while
untracked), cloned stores (`_track_created_dir`), and template hand-over (identity dropped). Plain
directories appended directly by tests carry no identity and stay pathname-based; each test creates
and owns those. Replacement during the `rmtree` walk itself is outside what a path-based recursive
delete can prevent.

| Lens | Status |
|---|---|
| 1-3, 8 | not applicable: test infrastructure |
| 4 | fixed here: every store-root removal path |
| 5 | holds |
| 6 | fixed here |
| 7 | fixed here: replaced root refuses and reports |
| 9 | holds |
| 10 | fixed here: `test_swarm9_r3_cleanup_never_deletes_a_replaced_root` (pending and first-close cases) |
| 11 | holds |

Round-3 verification (Python 3.14.3): same SP4 set, 916 passed, 4 skipped. ruff check and `mypy src tests scripts` (682 files) clean. POSIX not run.

---

# Round 4 (Codex: `docs/reviews/2026-12-19-sp4-swarm9-codex-r4-review.md`, 3 findings)

Codex closed SW9-R3-1 and R3-3, and judged the R3-2 implementation closed. All three findings are in
test infrastructure or test oracles; none touches the receipt-writing code.

## SW9-R4-1 (P2): a reused inode could authorize deleting a replacement root

**Fix.** `_track_created_dir` records the identity through `_record_dir_id`. Where the platform has
`O_DIRECTORY` (POSIX), it also keeps an open directory fd on the root while the root is tracked. The
fd is checked against the recorded identity and closed by `_release_dir_id` when tracking ends. An
open fd keeps the inode allocated, so a path recreated during that time cannot get the same
`(st_dev, st_ino)`. On Windows, `st_ino` is the NTFS file ID, which carries a sequence number that
changes when an MFT record is reused. A store root holds at most one extra fd, released at close or removal.
**Invariant.** Deletion stays authorized only for the original physical directory for its whole ownership lifetime.
**Sibling sweep.** The following were checked: store roots, cloned roots, retained module stores, the
pending-root retry paths (both go through `_remove_tree`), and templates (see R4-2). Plain dirs added
by tests carry no identity. The POSIX pin is checked only by reasoning and by a POSIX-branch
assertion in the test, because POSIX was not run here.

| Lens | Status |
|---|---|
| 1-3, 8 | not applicable: test infrastructure |
| 4 | fixed here: one tracking helper for every root |
| 5 | holds: pin released on every exit path that releases the identity |
| 6 | fixed here |
| 7 | holds: pin/identity mismatch at tracking time raises |
| 9 | holds |
| 10 | fixed here: `test_swarm9_r4_tracked_root_identity_cannot_be_reused_while_tracked` (POSIX branch asserts the pin) |
| 11 | holds |

## SW9-R4-2 (P2): template hand-over dropped the identity

**Fix.** The hand-over keeps the template's recorded identity (and its POSIX pin). The exit loop now
removes templates through `_remove_tree`, which is identity-checked, instead of a path-based
`rmtree(ignore_errors=True)`. A replaced template path is left alone. Errors stay suppressed at exit.
**Invariant.** Transferring cleanup responsibility keeps the evidence needed to authorize the eventual deletion.

| Lens | Status |
|---|---|
| 1-3, 8 | not applicable |
| 4 | fixed here |
| 5 | holds |
| 6 | fixed here |
| 7 | holds |
| 9 | holds |
| 10 | fixed here: `test_swarm9_r4_exit_cleanup_never_deletes_a_replaced_template` drives the real exit function |
| 11 | holds |

## SW9-R4-3 (P3): hash-count oracle did not pin ordering

**Fix.** The test records `hash`, `inspect-dest` and `replace` events. It requires exactly one hash,
the hash before the last destination check, and nothing recorded between that check and the replace.
Codex's mutant (single hash moved to just before the ledger update) was applied in a separate checkout
and the test failed on it (`['inspect-dest', 'inspect-dest', 'hash', 'replace']`).
**Invariant.** The oracle distinguishes the required ordering from one that violates it.

| Lens | Status |
|---|---|
| 1-9 | not applicable: test oracle |
| 10 | fixed here |
| 11 | holds |

Round-4 verification (Python 3.14.3): same SP4 set, 918 passed, 4 skipped. ruff check and `mypy src tests scripts` (682 files) clean. POSIX not run.

---

# Round 5 (Codex: `docs/reviews/2026-12-19-sp4-swarm9-codex-r5-review.md`, 4 findings)

Codex closed SW9-R4-3. All four findings are in test-fixture cleanup (`tests/support/sp4_promotion_fixtures.py`).
Each round-5 test was run against the round-4 code (`75920afc`, in a separate checkout) and observed to fail.

## SW9-R5-1 (P2): a failing pin release skipped the refusal

**Fix.** `_release_dir_id` never raises. It drops identity and pin first, then closes the fd under
`suppress(OSError)` (a failed close leaves an invalid fd anyway). So the replaced-root path always
raises `_RootReplacedError`, and the root is never re-queued for path-based retry.
**Invariant.** Losing ownership evidence permanently disables deletion that depends on it.
**Sibling sweep.** The following callers were checked: release after successful deletion, after
confirmed absence, after mismatch, and from the descendant-`FileNotFoundError` path. None can now
raise between dropping the identity and finishing the caller's own bookkeeping.

| Lens | Status |
|---|---|
| 1-3, 8 | not applicable |
| 4 | fixed here: every release path |
| 5 | fixed here |
| 6 | fixed here |
| 7 | holds |
| 9 | holds |
| 10 | fixed here: `test_swarm9_r5_lost_identity_never_falls_back_to_path_deletion` |
| 11 | holds |

## SW9-R5-2 (P2): an unusable identity (inode 0) was accepted

**Fix.** `_record_dir_id` refuses `st_ino == 0`. The root is then left in place and untracked, so
these helpers never delete it.
**Invariant.** Recursive deletion requires an identity that can tell directory generations apart.
**Sibling sweep.** Store roots, cloned roots and templates all go through `_record_dir_id`.
Platforms without `O_DIRECTORY` (Windows) rely on NTFS file IDs, which carry a sequence number. No
other filesystem was tested.

| Lens | Status |
|---|---|
| 1-3, 5, 8 | not applicable |
| 4 | holds |
| 6 | fixed here |
| 7 | fixed here |
| 9 | holds |
| 10 | fixed here: `test_swarm9_r5_unusable_identity_is_refused` |
| 11 | holds |

## SW9-R5-3 (P2): a replaced template could be cloned

**Fix.** The cache reuses a template only while `_dir_identity_matches(tpl_dir)`. Otherwise it
rebuilds. `_from_cloned_template` re-checks the identity after copying and fails the clone if the
directory changed meanwhile.
**Invariant.** Every consumer of a cached directory confirms it still is the recorded generation.
**Limit.** Directory identity does not cover files swapped inside the same template directory. The
template is a private, owner-only test directory, and its contents are not re-verified per file.

| Lens | Status |
|---|---|
| 1-3, 8 | not applicable |
| 4 | fixed here: cache lookup and clone |
| 5 | fixed here: re-check after copy |
| 6 | fixed here |
| 7 | holds |
| 9 | partly: see limit |
| 10 | fixed here: `test_swarm9_r5_replaced_template_is_not_reused` |
| 11 | holds |

## SW9-R5-4 (P3): fd leaked when pin inspection failed

**Fix.** `_record_dir_id` closes the fd on any failure between `os.open` and registration.
**Invariant.** Every acquired descriptor is registered or released.

| Lens | Status |
|---|---|
| 1-4, 6-9 | not applicable / holds |
| 5 | fixed here |
| 10 | fixed here: `test_swarm9_r5_pin_is_closed_when_its_inspection_fails` |
| 11 | holds |

Round-5 verification (Python 3.14.3): same SP4 set, 922 passed, 4 skipped. ruff check and `mypy src tests scripts` (682 files) clean. POSIX not run.

---

# Round 6 (Codex: `docs/reviews/2026-12-19-sp4-swarm9-codex-r6-review.md`, 1 finding)

Codex closed SW9-R5-1, R5-2 (within scope) and R5-4, and the R5-3 implementation. It closed
SW9-R2-7, R3-4, R4-1 and R4-2 under the stated trust model. It also accepted, as test-infrastructure
limits under the owner-only, trusted-same-user model, the remaining fixture races:
- replacement between the final identity check and recursive deletion;
- substitution and restoration between template checks;
- file changes inside an unchanged template directory;
- filesystems with constant non-zero identifiers;
- allocation failure or asynchronous interruption during descriptor registration.

## SW9-R6-1 (P3): the post-copy identity check had no behavioural test

**Fix.** The new test `test_swarm9_r6_template_replaced_during_clone_is_refused` replaces the
template directory while it is being copied (after the CAS copy). It requires that the clone is
refused with "replaced during clone", that no store is left open, that the refused clone's root is
removed by cleanup, and that the next build rebuilds the exact `("repo_xy_batch", 1)` cache entry.
`test_swarm9_r5_replaced_template_is_not_reused` now asserts that exact entry.
**Invariant.** Each independent identity guard has a test that fails when that guard alone is removed.
**Evidence.** In a separate checkout of `cd65d092`, each guard was removed in turn:
- post-copy check removed: the R6 test fails;
- cache-lookup check reverted to `is_dir()`: the R5 and R6 tests both fail.

| Lens | Status |
|---|---|
| 1-9 | not applicable: test oracle |
| 10 | fixed here |
| 11 | holds |

Round-6 verification (Python 3.14.3): same SP4 set, 923 passed, 4 skipped. ruff check and `mypy src tests scripts` (682 files) clean. POSIX not run.

---

# Round 7 (Codex: `docs/reviews/2026-12-19-sp4-swarm9-codex-r7-review.md`, 1 finding)

Codex closed SW9-R6-1's guard coverage. It found no other P1/P2/P3 in the whole swarm-9 scope within
the limits accepted in rounds 3 and 6.

## SW9-R7-1 (P3): refused-clone test did not prove lease release or root removal

**Fix.** The test records the actual `WriterLease` (through `acquire_writer`) and the clone root
(through `make_trusted_test_dir`) used by the refused clone. It asserts that the lease is not held
and has no open handles, that the root is still tracked before cleanup, and that after cleanup it
is physically gone and removed from `_CREATED_DIRS` and `_CREATED_DIR_IDS`. This corrects the round-6
note, which claimed root removal was verified when it was not.
**Invariant.** A failed operation releases what it acquired, and its test checks each release independently.
**Evidence.** In a separate checkout of `38895112`, each mutant was applied in turn:
- unmodified code: the test passes;
- `lease.release()` removed: the test fails;
- per-test root removal disabled: the test fails with "cleanup left the refused clone's root behind".

| Lens | Status |
|---|---|
| 1-9 | not applicable: test oracle |
| 10 | fixed here |
| 11 | fixed here: round-6 claim corrected |

Round-7 verification (Python 3.14.3): same SP4 set, 923 passed, 4 skipped (remed_c re-run after a mypy-only import fix: 19 passed). ruff check and `mypy src tests scripts` (682 files) clean. POSIX not run.

---

# Round 8: Codex APPROVE (`docs/reviews/2026-12-19-sp4-swarm9-codex-r8-review.md`)

No P1/P2/P3 remain in the swarm-9 scope (original 9-file diff `2609932c..83398d6a` and all fixes since), within the limits accepted in rounds 3 and 6. This is a reviewer approval, not owner acceptance.
