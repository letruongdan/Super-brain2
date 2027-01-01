# Creating a private directory while another program holds it (F202)

Found by a real work session on Windows; area `private directory creation`, lens 9, round 1 (area total: 1).

**Adversary:** none. An antivirus, an indexer or any program that opens the new directory without delete sharing.

**Invariant.** A rename of our own file or directory waits out a short open by another program, and names that cause if it
lasts.

**Cause.** `_create_private_directory` in `storage/layout.py` published its staged directory with a bare `os.rename`. One
short open by another program made the call fail with `io_error`. Reproduced on Windows with a program that opens new
directories: without delete sharing the unchanged test fails within about a minute, with it the test does not fail.

**Fix.** The rename now goes through `os_.publisher.rename_dir`, which already retries `WinError` 32 and 5 (about 1.5 s in
all) and then reports `filesystem_busy`. No new mechanism; the "target exists" answer stays `FileExistsError`.

**Sibling sweep.** Other renames in `src`:

- `storage/_outbox_durable.py` `replace_file_resilient`: retries already.
- `storage/_outbox_io.py` `_fallback_rename_dir`: only used when no renamer is passed in.
- `application/_log_rotate.py`: handles a busy file already.
- `adapters/os/durable.py`: this is the mechanism itself.

| Lens | Result |
| --- | --- |
| 1 Crash between steps | holds: still one rename; a leftover stage is removed as before |
| 2 Restore, rollback | not applicable: no stored state |
| 3 Old binaries | not applicable: no format change |
| 4 Every path | fixed here for both callers (`storage/runtime.py`, `composition/operator_entry.py`), which share the function |
| 5 Concurrency | holds: two callers racing still end in one directory; the wait is bounded |
| 6 Authority | holds: the staged directory is secured and checked before the rename, as before |
| 7 Unknown | holds: every other error fails at once |
| 8 What left | not applicable |
| 9 Outside world | fixed here |
| 10 Evidence | the new test fails on the old code; it simulates the other program |
| 11 Documents | fixed here: F202, F203 |

**Limit.** A real permission problem (`WinError` 5) is now reported about 1.5 s later and as `filesystem_busy`. Which
program does this on the CI machines is not known.
