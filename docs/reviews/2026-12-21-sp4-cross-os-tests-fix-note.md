# SP4 cross-OS test fixes after the first hosted CI run of the closure candidate — fix note

Date: 2026-12-21. Branch `sp4_review_promotion`, PR #4. Hosted run
[50712261905](https://github.com/letruongdan/Super-brain2/actions/runs/50712261905) at `3f7e41e0`. Owner instruction:
Auto-fix on PR #4.

## Scope

The hosted run failed on ubuntu, macOS and windows-2022:

- **Ubuntu and macOS (this note).** Up to 10 host_profile/native_probe tests failed.
- **windows-2022 (reported separately).**
  - Partitions 1 and 2 overran the 300 s budget on the hosted runner.
  - `test_f18_read_ack_single_field_mismatch_fails_across_x_and_y[ack_revision]` failed once on 3.11, with the daemon
    exiting uncleanly.
- **Ubuntu 3.11 (reported separately).** `test_m1_all_five_surfaces_end_to_end_daemon_mcp_operator_and_cli` failed
  once.

The two one-off failures did not fail on the other interpreter, and they are left for the next hosted run to confirm
or refute.

All POSIX failures predate the shard split: `_evaluate_deadline_cleanup` was introduced on 2026-12-19 (`4230ac65`),
and the branch had not run hosted CI since `2609932c`.

## F1: faked runs asked the host OS about invented process identities

**Invariant:** A test that fakes a process run must answer every question about that run's processes from the fake,
never from the host's real process table.

**Fix:** The new helper `_stub_fake_tree_exit` in `test_sp4_review_host_profile.py`, also imported by
`test_sp4_review_host_native_probe.py`, makes `probe_o9_hosts.observe_process_tree_exit` report the fake identities
as exited. It is used by `test_native_probe_model_config_binding_and_fallback`, `test_s2_r6_f4_…`, `test_s2_r9_…`
and `test_native_probe_init_tools_codex_pos_stream_and_fixture_guards`. Before, under a simulated `win32`, these
reached `ctypes.WinDLL` on POSIX.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test-only change; no durable state. |
| 2. Restore, rollback, migration | not applicable | No store. |
| 3. Old binaries, old data | not applicable | No format change. |
| 4. Every path to the same invariant | fixed here | Every test that fakes `spawn_bounded_process_observed` with invented identities and then reaches `_evaluate_deadline_cleanup` was swept: the three host_profile tests and the native_probe test now take the stub. The G2 and fixture tests that need a real observation (survivor and precedence oracles) keep the real call and were left untouched. |
| 5. Concurrency, shutdown, cutoffs | holds | No deadline or timeout changes; the stub answers instantly, as a fake identity has no process. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | holds | Product code is unchanged. A real run still calls the real observation, and survivor detection stays covered by the G2 precedence and bounded tests. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | fixed here | The test no longer asks the host OS about invented PIDs, an answer that depended on whatever happens to run on that host. |
| 10. Evidence and oracles | fixed here | Before: 4 failures on Linux 3.14 (reproduced in WSL) and on the CI ubuntu/macOS jobs. After: pass on Linux 3.14/3.11 (WSL) and on Windows 3.14/3.11. |
| 11. The document agrees with itself | holds | The helper docstring states its limit: it applies only to faked runs. |

## F2: Win32-only oracles ran on every OS

**Invariant:** Platform gating must cover only the assertions that need a Win32-only mechanism. Every portable
assertion in the same test keeps running on POSIX, and the fail-closed POSIX behaviour stays covered there.

**Fix (revised after Codex CI R1-F1):**
- `test_s2_r11_…`, `test_s2_r12_…` and `test_s2_r15_f3_…` run their portable sections on every OS:
  - r11: tampered verified bytes are never persisted.
  - r12: the runner rejects a vanished persisted output.
  - r15: cleanup refuses unrecorded directories and unowned roots, and the stream-json cleanup is checked.
- Each of the three returns early before its Win32-only probe section, on the real OS check
  `not hasattr(sys, "getwindowsversion")`, because these tests patch `sys.platform` earlier.
- Only `test_s2_r20_f1_backup_ro_handle_closed_at_most_once` stays whole-test
  `skipif(sys.platform != "win32")`: Win32 read-only receipt handles are selected at import.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 2. Restore, rollback, migration | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 3. Old binaries, old data | not applicable | Test, CI or documentation change only; no durable state, store, format or outbound data. |
| 4. Every path to the same invariant | fixed here | The guards sit exactly before the probe sections that call `_probe_claude_openrouter` with a faked contained run, which needs Win32 job containment. The portable sections before them run on POSIX. r20 is Win32 end to end. The 25 other `skipif` marks in the file were left as they were. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | not applicable | No authority path. |
| 7. Fail closed at limits | holds | On POSIX the probe fails closed as `job_containment_unavailable` / UNKNOWN. That stays pinned by the Linux branch of the native_probe fixture test, which runs on every OS. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | fixed here | The guard reads the real OS, not the patched `sys.platform`. A first attempt that tested `sys.platform` was defeated by r15 patching it, and that was caught on Linux before commit. |
| 10. Evidence and oracles | fixed here | Linux 3.14/3.11 (WSL): 122 passed, 28 skipped. The three tests now run their portable sections there. Windows: all four pass, and so does the whole file. |
| 11. The document agrees with itself | fixed here | This section replaces the earlier whole-test skips for r11, r12 and r15. |

## F3: swap oracles let POSIX reuse the freed inode

**Invariant:** A physical-identity swap oracle must create the foreign object while the original identity is still
allocated, so the two can never share an id.

**Fix:**
- `test_s2_r13_f7_…` creates the foreign tree before the owned root is deleted.
- `test_s2_r16_f3_…` moves the original `auth.json` aside instead of unlinking it.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Test-only change. |
| 2. Restore, rollback, migration | not applicable | No store. |
| 3. Old binaries, old data | not applicable | No format change. |
| 4. Every path to the same invariant | fixed here | Every swap-detection oracle that deletes the owned object and then creates the foreign one was swept: r13_f7 (directory root) and r16_f3 (auth.json). Each now creates the foreign object while the original inode is still in use, by creating it first or by moving the original aside. A script swept every `tests/**` delete-then-recreate near an identity or swap oracle. It found three other sites. `test_r5_f3_scratch_pin_…` (host_profile, unlink and rmdir, then recreate) is already `skipif(sys.platform != "win32")`. `test_apply_backup_mode.py` (link or dir at the backup path) and `test_i4_r7_remediation.py` (file and dir flip) change the object kind, which the product detects without the inode. |
| 5. Concurrency, shutdown, cutoffs | not applicable | No timing change. |
| 6. Authority, identity, scope | holds | The product compares `(device, inode)` physical ids. On POSIX an inode number freed by deletion is reused at once: on WSL ext4, 50/50 for both files and directories. That is a POSIX limit of the identity, not of the cleanup code. The O9 runner never provisions an isolated home on POSIX, because the profile is UNKNOWN there and the runner refuses to spawn, so production does not depend on POSIX inode identity here. |
| 7. Fail closed at limits | holds | The cleanup still refuses any physical-id mismatch. The oracle now actually presents a mismatch on every OS. |
| 8. What actually left | not applicable | No outbound data. |
| 9. The world outside the daemon | fixed here | The test no longer depends on the filesystem allocator choosing a fresh inode. |
| 10. Evidence and oracles | fixed here | CI ubuntu 3.14 and 3.11 failed r16_f3, and ubuntu 3.14 failed r13_f7. Both pass on WSL Linux and on Windows. The allocator behaviour is reproduced in WSL, but the original failure itself was not: WSL passed the old tests. |
| 11. The document agrees with itself | holds | The comments in both tests state why the order matters. |

## Verification

- WSL Ubuntu (ext4), both files: 122 passed, 28 skipped on CPython 3.14 and on 3.11 (after R1-F1; 119 / 31 with the
  earlier whole-test skips). Before the fix: 8 failed on 3.14.
- Windows 11, both files: 150 passed on 3.14 and on 3.11.
- `ruff check` on both files is clean.
- Inode reuse demonstrated on WSL ext4: 50/50 for unlink+create and rmdir+mkdir.
- Not run here: macOS. It is expected to follow Linux, since the same POSIX branches are involved; the next hosted run
  checks it.
