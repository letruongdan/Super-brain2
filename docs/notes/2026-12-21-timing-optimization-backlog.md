# Timing failures deferred to post-completion optimisation

**Owner decision (2026-12-21):** failures caused by exceeded time are recorded here and optimised after the project is
basically complete. They are open, not fixed.

**Second owner decision (2026-12-21), which replaces the first bullet below:** machine speed no longer decides a run.
A job of 300 s or more, and a benchmark over the 100 ms local budget, are warnings; the job limit is 1200 s and only stops a hang.
Product deadlines are unchanged. Policy: `docs/superpowers/plans/2026-11-10-super-brain2-parallel-development.md`.
Effect: T1, T4, T5, T9, T10 and T11 would now pass with a warning. T8 now checks the product's hook limit (6 s since 2026-12-26, F152), and T6 waits 30 s. Other tests that compare real time are item B7.
T2 and T3 stay open (they hit the product's own client deadline), and T7 stays unexplained.

What the first decision did not change:

- Every limit stays as it is: the 300 s test-job budget, the 100 ms local budget and every per-test deadline.
- A red gate stays red. This note is not an acceptance of a red run or a permission to merge on one.
- Only a failure shown to be about time belongs here. A wrong result, or a failure whose cause is unknown, is
  investigated when it appears.

## Open items

Evidence: PR #4, hosted run 50796551746 attempt 1 at `a9eea262`, unless another run is named.

| ID | Where | Observed | Classification |
|---|---|---|---|
| T1 | Windows 3.11, part 0/11 | 300.25 s against 300 s; 26 of 208 tests in the written reports. Its pytest phase took 199 s in run 50767382188; the same part on 3.14 passed in 204 s. | time |
| T2 | Windows 3.14, part 8/11, `test_sp2_5_production_wiring.py::test_r4_finding1_malformed_host_version_and_resolver_error_fail_closed` | client `deadline exceeded`; the test took 18.6 s, 4.0 s in run 50767382188 | time |
| T3 | Windows 3.14, part 10/11, `test_kernel_receipts.py::test_commit_cutoff_is_single_terminal_transition` | client `deadline exceeded` | time |
| T4 | macOS benchmark, 3.14 | direct 1 MiB filter samples: median 45 ms, two of 30 at 167 and 289 ms; wire sample: 33 ms between admission and filter, filter cut 101 ms after the read | time |
| T5 | macOS benchmark, 3.11, run 50767382188 | wire sample cut 101 ms after the read (admission 62.9 ms) | time |
| T6 | Windows 3.11, part 7/11, `test_a1_1_lost_lease_ack_wakes_idle_doctor_daemon_and_settles`, run 50767382188 attempt 1 | 5 s wait expired; passed on the rerun | time |
| T7 | Windows 3.14, part 6/11, `test_sp4_remed_d_m2.py::test_f18_read_ack_positive_control_and_behavior_claim_separation` | `daemon exited uncleanly: [1]` with a 2 s shutdown grace | **not proven** |
| T8 | Windows 3.11, part 4/11, `test_capture_envelope_and_privacy.py::test_hook_entry_backlog_stays_within_budget_and_preserves_idempotency`, run 50801977144 | `run_hook` on 2,000 frames took 0.765 s against 0.5 s | time |
| T9 | same part and run | second pytest shard timed out; 300.06 s against 300 s, 170 tests without a result | time |
| T10 | macOS benchmark, 3.14, run 50801977144 | wire sample `deadline_exceeded`: admission 53.0 ms, filter 45.6 ms, filter end 103.0 ms after the read (as T5) | time |
| T11 | local full run at `f3039016`, 3.11, part 10/11 | 300.3 s against 300 s (202.7 s at `000d7406`); the `test_sp4_review_host_profile.py` shard was cut two tests before its end. Alone it passes: 185 s now, and 184 s now on the old code `000d7406`, which took 138 s in its own full run. The machine was slower; no test hung. One retry of part 10 stopped at 300 s again. Python 3.14 passed the full run at the same commit (part 10: 266 s) | time |
| T12 | Windows 3.14, part 10/11, `test_kernel_receipts.py::test_writable_shim_observes_commit_unknown_before_release`, run 50838805814 | error frame at 1,580 ms against 1,500 ms | time |
| T13 | same part and run, `test_sp3_skill_submission.py::test_sp3_skill_activation_validation_daemon_startup_and_episode_replay_authz` | client `daemon unavailable`: connection aborted (10053) while reading the identity reply. The test took 9.0 s (2.3 s locally). The server closes a connection after its 1 s handshake budget; shrinking that budget locally gives the same abort, one step earlier | **not proven** |

Run 50801977144 at `2b8c6395` also has two macOS 3.11 parts (0/3, 2/3) that GitHub never gave a runner ("not acquired by
Runner of type hosted"), so that aggregate is red without having run those tests. This is runner capacity, not a result.

T7 is listed so that it is not lost, but it is not classified as time. `serve` returns 1 for a shutdown overrun, for an
endpoint that was not removed and for a transport that did not finish, and the log does not say which one happened. The
part was not slower than in the previous run. If it fails again it is investigated as a real defect, not deferred.

**Update 2026-12-22.** T7 (on Windows) and T13 were reproduced with probes: the hosted runner's C: drive stalls for over a second on a
flush, and the test stores lived there. CI now keeps them on the work drive:
[fix note](../reviews/2026-12-22-ci-windows-work-drive-fix-note.md). T2, T3 and T12 may share the cause; that is not proven.

## What the measurements show

- T1 to T3: in the red Windows jobs `ruff` and `mypy` were not slower than in run 50767382188, while pytest was up to
  about 1.5 times slower and single tests 4 to 9 times slower. Other parts of the same run were faster than before. This points to
  a slow runner; it does not prove it.
- T2, T3 and T7 passed 4 of 4 local repetitions on 3.14, and the local 3B passed on both Pythons.
- T4, T5: 2 of the 14 older macOS benchmark reports at hand, from 2026-11-26 to 2026-12-06 and so before the JSON depth
  check was added (`a3564c14`), were red for the same reason. The benchmark sends one 1 MiB request through the daemon, so
  one stall is enough to fail it.

## Work for the optimisation phase

Candidates, not decisions. Changing a limit or how something is measured needs the owner's approval first.

1. Log why `serve` returns 1, so that T7 can be classified.
2. T4, T5: lower the admission and filter cost for a 1 MiB request, or measure several wire samples with a stated rule.
   The `JSON depth scan` area is at its three-round stop and needs the owner's explicit approval for any further change.
3. T1: more headroom under 300 s for the slowest Windows parts. Slowest passing gate step in this run: 275 s.
4. T2, T3, T6: separate the time a test needs to observe an event from the product deadline it checks.

Done means: ten consecutive hosted runs of unchanged code with no failure from T1 to T6, with every limit unchanged or
changed only by a recorded owner decision. The number ten is a proposal for the owner to confirm.
