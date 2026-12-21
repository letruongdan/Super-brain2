# SP4 fix note: the JSON depth check consumed the local request budget (2026-12-21)

`JSON depth scan / 7. Fail closed at limits and on the unknown: round 2 (area total: 3)`

Rounds: F19 added the scan (`a3564c14`, `docs/notes/2026-12-11-sp4-remed-stream-e.md`); `462d6190` made it cheaper; this
round answers the Codex review of `462d6190`. The round-3 hard stop applied. The owner was offered finishing this fix,
removing the scan from the request path, or accepting the risk, and approved exactly one more round of the first option.

## Finding (found from CI, not by a reviewer)

The macOS benchmark failed on hosted CI: `wire privacy sample 0 did not exercise the real filter`, status
`deadline_exceeded`. Work before the queue and work after the owner claims the request share a 100 ms local budget; time
spent waiting in the queue is not charged to it. In the four SP4 rejections of 2026-12-21 the filter was cut 101 to 109 ms
after the daemon began reading the request.

Time from that read to `prepare_mutation` for the 1 MiB benchmark request, one sample per run and interpreter. The span
includes admission, queueing and the owner work before `prepare_mutation`:

| Hosted runner | Runs before SP4 (2026-11-26 to 2026-12-06) | SP4 runs of 2026-12-21 |
|---|---|---|
| macOS | 16.8 to 37.6 ms, one at 56.2 ms | 43.3 to 79.2 ms |
| Windows | 21.9 to 34.0 ms | 54.4 ms (one sample) |
| Ubuntu | 13.8 to 31.9 ms | 27.1 and 37.4 ms |

`json_nesting_depth_exceeded` is the only added work found in the request path since `4f399307` that grows with the body.
`parse_json` runs it on every call, at least twice per successful request: `_loopback_wire` and `reconstruct_queued_call`.
It made one Python-level regex call per string and per escape.

SP4 also added owner-loop work that does not grow with the body and can precede a request: the review worker step, which
reads the queued review jobs in a transaction, and the periodic review scan. Its cost was not measured separately and it
is not changed here.

## Invariant

A structural check must read the same characters as the parser it protects, give the same verdict as before, and must not
run Python code per string or per escape of a large body.

This is narrower than "cheap for every admitted input"; see "Known limits".

## Fix

`src/superbrain/core/_json_parse.py`:
- Return early when the text has no more openers than the limit; the depth cannot exceed the number of openers.
- Otherwise one regex match skips everything up to the next bracket, string literals included. Python code runs once
  per bracket.
- Every match ends at a bracket or at the end of the text. A draft without the end-of-text alternative was quadratic
  and was rejected.

No limit, deadline, budget, error code or message changed. Nothing was added to durable state.

## Measurements

Local Windows machine. "Before" is `247354ab`, "after" is this round's code. Inputs are about 1 MiB; median of 3 to 15
calls. Each cell gives Python 3.11.9 / 3.14.3.

| Input | Before | After |
|---|---|---|
| Benchmark frame, scan only | 6.2 / 6.4 ms | 0.5 / 0.8 ms |
| Benchmark frame, `parse_json` | 7.9 / 7.9 ms | 1.9 / 2.3 ms |
| Only escapes, scan only | 125 / 122 ms | 0.5 / 0.7 ms |
| Only empty strings, scan only | 219 / 227 ms | 0.5 / 0.7 ms |
| Only `[]` pairs, scan only | 260 / 281 ms | 174 / 189 ms |
| Valid dense arrays (341 groups of 1,024 `[]`), `parse_json` | 333 / 297 ms | 291 / 239 ms |

Real daemon and wheel, benchmark request, 10 interleaved rounds per version on 3.14.3 with nothing else running, medians:

| Version | Read to `prepare_mutation` | Read to filter end | `deadline_exceeded` |
|---|---|---|---|
| `4f399307` (before SP4) | 33.0 ms | 72.1 ms | 1 of 10 |
| `57f2fd9e` (SP4, same `src` as `247354ab`) | 56.4 ms | 96.0 ms | 0 of 10 |
| `462d6190` (first version of this fix) | 38.2 ms | 79.5 ms | 1 of 10 |

So the fix recovers about 18 of the 23 ms that SP4 added on this machine. The remaining 5 ms are within the spread of the
samples and were not attributed. This round changes only how `count` is called, so the daemon runs were not repeated.

The scripts and raw outputs of these measurements are not committed. The committed tests are the reproducible evidence.

## Known limits, not claimed fixed

- Bracket-dense bodies stay expensive. The valid 1,048,235-byte array above passes `parse_json` after 239 to 291 ms;
  about half of that is parsing and structure validation, which predate SP4. As a request it would exhaust the local budget.
- `"[]"` repeated 524,288 times is refused by `parse_json` as `invalid_input` (malformed JSON), not as
  `deadline_exceeded`, after about 180 ms of scanning.
- The version before SP4 also missed the 100 ms budget once in ten local runs, and hosted macOS was rejected before SP4 in
  runs 46659022772 (2026-12-01) and 47652169300 (2026-12-06). This change does not guarantee that a slow macOS runner always
  meets 100 ms.

## Adversary

A local client holding a valid token can send bodies up to 1 MiB. It could already make the daemon spend this time, and
the size limit bounds it. The change lowers the cost and adds no defence. The string subclass of R1-F1 cannot come from
the wire, where the text is always a built-in `str`; only code inside the process can pass one.

## Codex R1 response (`docs/reviews/2026-12-21-sp4-json-depth-scan-codex-r1-review.md`)

| Finding | Answer |
|---|---|
| R1-F1 (P2) early return calls an overridable `count` | Fixed: `str.count(text, ...)`. Tested at limits 0, 32 and 64 and through `strict_json_loads`. |
| R1-F2 (P2) tests accept the previous implementation | Fixed: one test proves that few openers skip the scan; another counts calls and rejects one call per string or escape. The previous implementation now fails 3 of 24 cases. |
| R1-F3 (P2) wrong rejection outcome, invariant too broad | Fixed in this note: outcomes corrected, dense input measured, invariant narrowed. |
| R1-F4 (P3) owner-thread work omitted, budget described wrongly | Fixed in this note: owner-loop work named, queue time and measured span described. |
| R1-F5 (P3) conflicting ranges, missing provenance | Fixed in this note: one measurement set with revision, interpreter and population. |

Each finding's invariant:
- R1-F1: the guard and the parser must read the same characters.
- R1-F2: a performance fix needs a test that rejects the defect it fixed.
- R1-F3: documented outcomes and guarantees must match the control flow and the inputs that are admitted.
- R1-F4: a cost attribution must name every added cost on the measured span.
- R1-F5: a number must state its revision, interpreter and population.

## Sibling sweep

- `parse_json` callers (wire, operator, daemon config, health, doctor, jobs, MCP stdio, harness configuration): all use
  the same function and get the change without edits.
- `strict_json_loads` (limit 64) and `scripts/gate.py::_loads_bounded_json` (limit 32) call the same function.
- Other overridable calls on this path: the regex and `json.loads` read the real characters of a `str` subclass.
  `parse_json` decodes `bytes`; a `bytes` subclass overriding `decode` supplies one text to both the guard and the parser,
  so they still agree.
- `domain/improvement/review_output.py::check_json_nesting_depth` has its own character loop. It is linear and runs on
  reviewer output, outside the request budget. Left unchanged.
- `_validate_wire_structure` and the privacy filter: not changed by SP4 on this path.
- Other numbers in this note were rechecked against the measurement outputs.

## Lens table

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Pure function; no durable write. |
| 2. Restore, rollback, migration | not applicable | No stored state. |
| 3. Old binaries, old data | holds | Same verdict for the same text, so retained payloads parse as before. |
| 4. Every path to the same invariant | fixed here | All callers share the one function; the early return now reads the same characters as the scan. |
| 5. Concurrency, shutdown, cutoffs | fixed here | The check leaves more of the shared 100 ms to the filter; the deadline itself is unchanged. |
| 6. Authority, identity, scope | not applicable | No authority decision. |
| 7. Fail closed at limits | fixed here | Limit + 1 is refused before `json.loads`, also for a `str` subclass; stray closers cannot lower the depth below zero. |
| 8. What actually left | not applicable | Nothing is sent or logged. |
| 9. The world outside the daemon | holds | Deep input still never reaches the C-recursive parser. |
| 10. Evidence and oracles | fixed here | 11 of 11 variants are caught, among them the previous implementation; the unchanged control passes. |
| 11. The document agrees with itself | fixed here | One measurement set, corrected outcomes, narrower invariant; the spec's 100 ms rule is unchanged. |

## Verification

- `tests/core/test_json_nesting_depth.py`: 24 passed on 3.11 and 3.14.
- Variants caught: previous implementation, no early return, `text.count`, quadratic pattern, no clamp on stray closers, no
  escape handling, early return off by one, early return counting only `{`, limit off by one, no unclosed-string handling,
  no `DOTALL`.
- Old and new code agree on about 4.0 million random texts and 45 texts of about 1 MiB per interpreter.
- `tests/architecture`: 412 passed, 4 skipped on 3.14. Core, wire, contract and shard-table tests: 185 passed on 3.11.
- `ruff`, `mypy` (688 files) and `lint-imports` clean.
- The new test file is registered in the reference table (300 ms, 24 cases).
- Codex R2: all five R1 findings closed; two P2 and three P3 are open and accepted by the owner (next section).
- Reseal `000d7406`: 342 files, manifest digest
  `sha256:e404883c4cd2fd1164b1968f4a546ed126e7355ac3eaa93ef55cf1e114036ce6`; two entries changed, none removed.
- Local 3B at `000d7406` (eleven partitions, sequential, clean checkout): 5380 passed, 60 skipped on 3.11.9 and on 3.14.3;
  aggregate and benchmark accepted, seal unchanged before and after. Slowest partition 214 s on 3.11 and 242 s on 3.14.
- Pending: the hosted run. The local benchmark ran on Windows only, so it does not prove the macOS benchmark.

## Codex R2: risk accepted by the owner, no fix written (`docs/reviews/2026-12-21-sp4-json-depth-scan-codex-r2-review.md`)

The approved extra round is used, so nothing was patched. On 2026-12-21 the owner accepted these five open points and
approved reseal, 3B, push and the CI variable update. The Codex verdict stays "Request changes"; this is not an approval.

| Finding | Assessment |
|---|---|
| R2-F1 (P2) an `int` subclass passed as `max_depth` can defeat the early return | Reproduced by the reviewer. Every caller in `src` and `scripts` passes an `int` constant or the default; only code inside the process could pass such an object. |
| R2-F2 (P2) the call-count test does not reject a Python character loop | Correct. The previous implementation is rejected; a new loop without C calls is not. |
| R2-F3 (P3) a garbage-collection callback can inflate the call count | Correct for a process that installs such a callback. |
| R2-F4 (P3) `check_json_nesting_depth` trusts an overridden `__iter__` | Existed before this change; needs a `bytes` subclass created inside the process. |
| R2-F5 (P3) "one regex call per string" is imprecise | Correct: two searches per complete string and one per escape. "Same verdict" also needs the qualifier "for built-in strings". |
