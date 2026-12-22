# Change note: machine speed no longer decides a gate run

Owner decision, 2026-12-21: speed limits become warnings, hang limits become wide, product deadlines stay.
Policy: `docs/superpowers/plans/2026-11-10-super-brain2-parallel-development.md`.
`gate timing policy / 7: round 3 (area total: 3)`. Hard stop: nothing more is patched without the owner.

## Invariant

The gate job limit and the benchmark verdict refuse a run for a wrong, missing or unproven result, never only because the machine was slow.

## What changed

- `scripts/gate.py`: job limit 300 s → 1200 s; 300 s and more goes to the new receipt list `warnings` (worker and aggregate).
  A job stopped at the limit is still refused, because its results are missing. The timing contract name now says 1200 s.
- `scripts/perf_gate.py`: privacy p95, growth ratio and a wire sample the daemon refused with `deadline_exceeded` are warnings. The wire sample must
  have reached the real filter, and any result it reports must be correct.
- `ci.yml`: worker jobs 15 → 45 minutes and Windows M1 60 → 90, so sync (600 s) and the gate's own limit fit inside.
- Tests: the hook backlog test (T8) checks the product's 2 s cap instead of 0.5 s. The A1.1 wake wait (T6) is 30 s instead of 5 s:
  that idle doctor daemon has no other timer below 24 h, so the longer wait cannot hide a missed wake. Two SP3 latency targets are gone and
  a clean stop is checked against its 2 s grace.
- Nothing in `src` changed.

## Sibling sweep

- Left as it was: warm `prepare_task` p95 against 1.5 s, because that is a product deadline; the `ruff`, `mypy`, `lint-imports`,
  preflight and sync caps, which only stop hangs; the Windows M1 hosted limit of 3600 s; the CI aggregate jobs at 15 minutes.
- Partition weights keep the 300 s mark as their goal, so parts stay balanced.
- T2 and T3 still depend on the product's client deadline and stay open in the backlog.

## Lens table

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | No durable state is written differently. |
| 2. Restore, rollback and migration | not applicable | No store or migration is touched. |
| 3. Old binaries, old data, version fences | holds | Receipts gain a key and the contract name changes; both ends of the aggregate run from the same commit. |
| 4. Every path to the same invariant | fixed here | Single run, worker, aggregate and benchmark follow the rule. Speed checks inside older tests are listed as B7. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Outer CI limits contain the inner ones; shards still share one deadline. |
| 6. Authority, identity and scope | not applicable | No change. |
| 7. Fail closed at limits and on the unknown | fixed here | A stopped job, an unexercised filter or a wrong result is refused. |
| 8. What actually left, and to whom | not applicable | Nothing is sent. |
| 9. The world outside the daemon | fixed here | A slow runner gives a warning. |
| 10. Evidence and oracles | fixed here | Tests cover both sides of the mark and the limit, and what a deadline does not excuse. |
| 11. The document agrees with itself | fixed here | Spec 17.2, the plan, the backlog and the deferred-work list say the same. |

## Codex review, round 1

| Finding | Invariant | Result |
|---|---|---|
| F1 (P1) a deadline excused any wire sample | A deadline excuses only a missing completion, never missing or wrong evidence. | Fixed in two steps. Round 2 found that size and elapsed time were still not checked; the sample must now show at least 1,000,000 filtered bytes inside the request and an elapsed time equal to its timestamps. Thirteen variants are refused. Local samples never had the excuse. |
| F2 (P2) older tests still measure speed | A functional test does not fail on speed unless a specified deadline is broken. | Partly fixed: the SP3 targets and the clean-stop check. About 45 others stay open as B7; most catch quadratic work or a hang, so each needs proof that the wider value still does. |
| F3 (P2) the longer wake wait covered cases with other timers | A wake test must tell the wake apart from later recovery. | Fixed: only A1.1 waits 30 s. All other uses keep 5 s. |
| F4 (P2) CI limit below sync plus gate | An outer limit contains every inner one. | Fixed for all workers and, as the sibling, for Windows M1. Aggregates run no test job. |

Residual: if a machine is so slow that admission alone uses the 100 ms, the filter never starts and the benchmark is still refused, because nothing
was proven.

## Open after round 3: risk accepted by the owner on 2026-12-21, no fix written

A deadline sample is still accepted when its request is less than 104 bytes larger than the filtered body, which the real MCP frame cannot
produce, or when `elapsed_ns` is the boolean `True`. Only code inside the benchmark process could write such a sample; the collector takes these
values from the real frame and the real timestamps. Verdict of Codex: REQUEST CHANGES for this point only.

## Accepted cost

Code can get slower while CI stays green (D14 in `docs/deferred-work.md`).
