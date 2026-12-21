# SP4 fix note: the JSON depth check consumed the local request budget (2026-12-21)

`JSON depth scan / 7. Fail closed at limits and on the unknown: round 1 (area total: 2)`

The first round in this area was F19, which added the scan (`a3564c14`, `docs/notes/2026-12-11-sp4-remed-stream-e.md`).

## Finding (found from CI, not by a reviewer)

The macOS benchmark failed on hosted CI: `wire privacy sample 0 did not exercise the real filter`, status
`deadline_exceeded`. Admission, filter and observer share 100 ms counted from the moment the daemon reads the request.
In all four SP4 rejections with evidence at hand the filter was cut 101 to 109 ms after that moment.

Time from read to the start of owner work for the 1 MiB benchmark request, one sample per run:

| Host | Runs before SP4 (2026-11-26 to 2026-12-06) | SP4 runs of 2026-12-21 |
|---|---|---|
| macOS | 16.8 to 37.6 ms, one at 56.2 ms | 43.3 to 79.2 ms |
| Windows | 21.9 to 34.0 ms | 54.4 ms (one sample) |
| Ubuntu | 13.8 to 31.9 ms | 27.1 and 37.4 ms |

The standalone filter time did not change in the same way. In the request path between the passing base `4f399307` and
this branch, the only added work that grows with the body is `json_nesting_depth_exceeded`, which `parse_json` runs on
every call. `parse_json` runs at least twice per request: `_loopback_wire` and `reconstruct_queued_call`.

Local cost on the benchmark frame (median): the scan took 6.9 to 7.9 ms, out of 8.1 to 10.0 ms for `parse_json`. The
scan made one Python-level regex call per string and per escape, so 1 MiB of escapes took about 130 ms, more than the
whole local budget.

## Invariant

A structural check on a request must cost little compared with the budget it shares, for every input the size limit
admits, and must give the same verdict as before.

## Fix

`src/superbrain/core/_json_parse.py`:
- Return early when the text has no more openers than the limit; the depth cannot exceed the number of openers.
- Otherwise one regex match skips everything up to the next bracket, string literals included. Python code runs once
  per bracket instead of once per string and per escape.
- Every match ends at a bracket or at the end of the text. A draft without the end-of-text alternative was quadratic
  and was rejected.

No limit, deadline, budget, error code or message changed. Nothing was added to durable state.

Median local cost, 1 MiB inputs (Python 3.11 and 3.14):

| Input | Before | After |
|---|---|---|
| Benchmark frame, scan | 6.9 to 7.9 ms | 0.7 to 0.9 ms |
| Benchmark frame, `parse_json` | 9.7 to 10.0 ms | 2.5 to 2.8 ms |
| Only escapes | 130 to 140 ms | about 12 ms |
| Only empty strings | 268 to 296 ms | 20 to 24 ms |
| Only `[]` pairs | 303 to 308 ms | 189 to 204 ms |

The last three "after" values were measured before the early return was added. For the first two it can only help; the
bracket-only input does not benefit from it.

## Known limits, not claimed fixed

- A 1 MiB body made only of brackets still costs about 190 ms to scan, so it exceeds the local budget and is refused
  with `deadline_exceeded`. It was refused before this change as well, and `json.loads` plus the array limit reject it anyway.
- Hosted macOS was close to the limit before SP4: run 46659022772 (2026-12-01) and run 47652169300 (2026-12-06) were
  rejected with the same status. This change removes the cost SP4 added. It does not guarantee that a slow macOS runner
  always meets 100 ms.

## Adversary

A local client holding a valid token can send bodies up to 1 MiB. It could already make the daemon spend this time, and
the size limit bounds it. The change lowers the cost and adds no defence.

## Sibling sweep

- `parse_json` callers (wire, operator, daemon config, health, doctor, jobs, MCP stdio, harness configuration): all use
  the same function and get the change without edits.
- `strict_json_loads` (limit 64) and `scripts/gate.py::_loads_bounded_json` (limit 32) call the same function.
- `domain/improvement/review_output.py::check_json_nesting_depth` has its own character loop. It is linear and runs on
  reviewer output in the background job, outside the request budget. Left unchanged.
- `_validate_wire_structure` and the privacy filter: not changed by SP4 on this path.

## Lens table

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Pure function; no durable write. |
| 2. Restore, rollback, migration | not applicable | No stored state. |
| 3. Old binaries, old data | holds | Same verdict for the same text, so retained payloads parse as before. |
| 4. Every path to the same invariant | fixed here | All callers share the one function; the separate review-output loop was checked. |
| 5. Concurrency, shutdown, cutoffs | fixed here | The check leaves more of the shared 100 ms to the filter; the deadline itself is unchanged. |
| 6. Authority, identity, scope | not applicable | No authority decision. |
| 7. Fail closed at limits | holds | Limit + 1 is still refused before `json.loads`; stray closers cannot lower the depth below zero; an unclosed string hides its brackets as before. |
| 8. What actually left | not applicable | Nothing is sent or logged. |
| 9. The world outside the daemon | holds | Deep input still never reaches the C-recursive parser. |
| 10. Evidence and oracles | fixed here | The new test compares with a character-by-character reference and has a linear-cost case; 8 of 8 mutants are caught and the unchanged control passes. |
| 11. The document agrees with itself | holds | The spec's 100 ms rule and the F19 note stay true. |

## Verification

- Old and new implementation agree on about 2.9 million random texts and 45 texts of about 1 MiB, on 3.11 and 3.14 together.
- `tests/core/test_json_nesting_depth.py`: 17 passed on both. The linear-cost case fails after 34.5 s against the
  quadratic draft; its limit is 5 s.
- `tests/architecture`: 412 passed, 4 skipped on 3.14. Core, wire and contract tests pass on both.
- `ruff`, `mypy` (688 files) and `lint-imports` clean.
- The new test file is registered in the reference table (400 ms, 17 cases). Only very small files change partition.
- Pending: Codex review, reseal, local 3B with the benchmark on both Pythons, push, CI variable, hosted run.
