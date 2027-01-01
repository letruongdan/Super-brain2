# Creating a private directory while another program holds it (F202)

Found by a real work session on Windows; area `private directory creation`, lens 9, round 1 (area total: 1).

**Adversary:** none. An antivirus, an indexer or any program that opens the new directory without delete sharing.

**Invariant.** A rename of our own file or directory waits out a short open by another program, and names that cause if it
lasts.

**Cause.** `_create_private_directory` in `storage/layout.py` published its staged directory with a bare `os.rename`. One
short open by another program made the call fail with `io_error`. Reproduced on Windows with a program that opens new
directories: without delete sharing the unchanged test fails within about a minute, with it the test does not fail.

**Fix.** The rename now goes through `os_.publisher.rename_dir`, which already retries `WinError` 32 and 5 (about 1.5 s
for each missing directory level) and then reports `filesystem_busy`. No new mechanism; the "target exists" answer stays `FileExistsError`.

**Sibling sweep.** Other renames in `src`:

- `storage/_outbox_durable.py` `replace_file_resilient`: retries already.
- `storage/_outbox_io.py` `_fallback_rename_dir`: only used when no renamer is passed in.
- `application/_log_rotate.py`: handles a busy file already.
- `storage/prune.py`, `storage/swap.py`: use `rename_dir` already.
- `adapters/os/durable.py`: this is the mechanism itself.

| Lens | Result |
| --- | --- |
| 1 Crash between steps | holds: still one rename; a leftover stage is removed as before |
| 2 Restore, rollback | not applicable: no stored state |
| 3 Old binaries | not applicable: no format change |
| 4 Every path | fixed here for both callers (`storage/runtime.py`, `composition/operator_entry.py`), which share the function |
| 5 Concurrency | holds: two callers racing still end in one directory; each wait is bounded, but not taken from the caller's deadline (F204) |
| 6 Authority | holds: the staged directory is secured and checked before the rename, as before |
| 7 Unknown | holds: every other error fails at once |
| 8 What left | not applicable |
| 9 Outside world | fixed here |
| 10 Evidence | the new test fails on the old code; it simulates the other program |
| 11 Documents | fixed here: F202, F203, F204 |

**Limit.** A real permission problem (`WinError` 5) is now reported about 1.5 s later and as `filesystem_busy`. Which
program does this on the CI machines is not known.

## Independent review (a separate Claude session, Codex and agy being unavailable): 7 findings, round 1

1. Fixed: the new test file had dropped out of the seal when this fix was sealed. **Invariant:** every test file is
   sealed. Sweep: `tests/integration/test_capture_drain.py` had never been sealed either; both are now.
2. Note corrected, limit in F204: the wait is per directory level and does not count against the caller's deadline
   (`approvals.py`, daemon start, restore). A request past its deadline is still refused.
3. Recorded in F204: removing a stage that is still held leaves it behind. The new test simulates only the rename.
4. No change: a racer whose own stage is held for the whole wait reports busy although the other one created the
   directory. It failed before too, and the next call works.
5. Recorded in F204: the doctor worker does not retry `filesystem_busy`. It failed before too, as `io_error`.
6. Fixed: F203 now names the 0 of 6 and where the evidence is.
7. Fixed: F202 names its commit; the sweep lists the two other users of `rename_dir`.

## F207(7) Scratch rename regression test

Private directory creation / lens 10: round 1 (area total: 2).

**Invariant.** The regression must detect loss of retry handling for each supported Windows busy error,
both when the hold clears and when it persists.

**Sibling sweep.** Runtime scratch creation and SSH verification use the same private directory tree helper.
The race and ACL tests cover concurrent creation. Prune and swap also use the publisher but do not create
scratch directories. The adapter tests distinguish existing targets, disk full and unrelated I/O errors.
The gap was the single error injected at the move boundary in the F202 test.

| Lens | Result |
|---|---|
| 1 Crash | not applicable, no new durable steps |
| 2 Restore | not applicable, no store changes |
| 3 Versions | not applicable, no format changes |
| 4 Paths | fixed here, both 32 and 5 cross both hold durations |
| 5 Concurrency | holds, deterministic failures and no real sleep |
| 6 Authority | holds, success still requires a private directory |
| 7 Limits | holds, a persistent hold must retry and end busy without publishing |
| 8 Disclosure | not applicable, no outbound data |
| 9 External programs | holds, only the move failure is simulated. F204 still covers a hold during cleanup |
| 10 Evidence | fixed here, dropping 5 from retries passed the old test. Dropping either code now fails its two cases |
| 11 Documents | fixed here, F207 tracks this item separately and CI timing reflects all 83 cases |
