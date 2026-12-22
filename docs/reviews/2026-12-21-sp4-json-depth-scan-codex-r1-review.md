# Independent review — SP4 JSON depth scan

**HEAD** `462d6190` against `247354ab`, with historical comparison against `4f399307`.

**Findings — 0 P1, 3 P2, 2 P3.** The optimized regex is sound for ordinary Python strings. I found one semantic regression involving string subclasses, a gap in performance regression coverage, and inaccuracies in the supporting evidence.

No repository files were modified.

## Findings

### 1. P2 — The early return can bypass the depth guard

**Location:** `src/superbrain/core/_json_parse.py:28`

**Reproducer**

```python
class MisleadingText(str):
    def count(self, *args):
        return 0

text = MisleadingText("[" * 65 + "]" * 65)
```

I reproduced the following on Python 3.14.7.

| Operation | Result |
|---|---|
| Previous implementation, limit 64 | `True` |
| HEAD, limit 64 | `False` |
| `strict_json_loads(text)` | Successfully returns a list |

The previous regex inspected the underlying string contents. The new fast path invokes an overridable method.

Ordinary UTF-8 wire decoding produces built-in strings, so this does not establish a remote wire bypass. It does violate the stated equivalence and pre-parser guarantees for accepted Python string subclasses.

**Invariant:** The lexical guard must inspect the same underlying text consumed by the JSON parser.

**Lens:** 4 — Every path to the same invariant. 7 — Fail closed at limits.

**Adjacent variants:** Overridden `count`, string subclasses at limits 0, 32 and 64, direct harness and gate callers, and bytes subclasses overriding `decode`.

**Recommendation:** Use the built-in `str.count(text, ...)` descriptor or explicitly constrain the fast path to exact built-in strings.

### 2. P2 — The performance regression suite accepts the entire previous implementation

**Location:** `tests/core/test_json_nesting_depth.py:65–72`

I substituted the parent implementation in memory and executed all 17 new cases.

**All 17 passed against HEAD~1.**

The linear-cost test detects the rejected quadratic draft, but the original implementation was already linear. Consequently, the test suite permits restoration of the exact performance defect this commit addresses.

**Concrete input:** The existing `build_wire_privacy_sample()` corpus, with approximately 1 MiB and seven raw opening brackets in its canonical arguments.

My local median measurements were:

| Implementation | Scan |
|---|---:|
| HEAD~1 | 7.19 ms |
| HEAD | 0.90 ms |

The improvement is real. Its regression protection is incomplete.

**Invariant:** A performance remediation must have an oracle that rejects the original defective behavior.

**Lens:** 10 — Evidence and oracles.

**Adjacent variants:** Removing the fast path, restoring per-string iteration, restoring per-escape iteration, large escaped strings, bracket-heavy valid JSON, and benchmark-shaped inputs.

**Recommendation:** Add deterministic coverage of the fast path and a benchmark-shaped regression oracle. Retain the existing quadratic-draft probe as separate coverage.

### 3. P2 — The fix note incorrectly describes the rejection outcome and overstates the budget invariant

**Location:** `docs/reviews/2026-12-21-sp4-json-depth-scan-cost-fix-note.md:31–32,60–61,88`

The note states that a bracket-only 1 MiB body is refused with `deadline_exceeded`.

I reproduced three counterexamples.

| Input | Observed result | Local elapsed |
|---|---|---:|
| `"[]" * 524288` | `invalid_input`, malformed JSON | 226 ms |
| `"[" * 1048576` | `invalid_input`, nesting depth exceeded | 1.4 ms |
| Valid nested arrays containing 341 groups of 1,024 empty arrays | Accepted by `parse_json` | 278 ms |

The third input is 1,048,235 bytes.

```python
text = "[" + ",".join(
    ["[" + ",".join(["[]"] * 1024) + "]"] * 341
) + "]"
```

It satisfies the parser's size, depth and individual array-length limits.

`_server_http.py:258–266` maps parsing failures to HTTP admission errors before queued execution. The array limit does not universally reject bracket-dense input.

The cost improvement remains valuable, but the stated invariant covering every size-admitted input is unfulfilled.

**Invariant:** Documented rejection outcomes and performance guarantees must match actual control flow and admissible inputs.

**Lens:** 7 — Fail closed at limits. 10 — Evidence and oracles. 11 — Document consistency.

**Adjacent variants:** Valid object envelopes containing dense arrays, whitespace-padded inputs, repeated empty objects, exact body-size boundaries, and rejection before versus after admission.

### 4. P3 — The request-path explanation omits additional SP4 owner-thread work

**Location:** `docs/reviews/2026-12-21-sp4-json-depth-scan-cost-fix-note.md:10–13,21–23,63`

Compared with `4f399307`, SP4 also introduced additional work before queued request execution.

- `src/superbrain/composition/_daemon_session_work.py:190–195` — review scanning and worker stepping before `process_next_queued`.
- `src/superbrain/composition/_daemon_review_worker.py:144–150` — a transaction checking queued review jobs, including the empty-queue case.
- `src/superbrain/composition/_daemon_session_work.py:211–225` — periodic review scanning.

**Concrete scenario:** A benchmark `submit_episode` request waiting for an owner iteration with the review worker enabled, admission open and no queued review jobs.

The new worker can execute a database transaction before processing the request.

I found no additional directly body-proportional operation in the inspected benchmark path. However, the broader statement that this change removes the cost SP4 added is unsupported.

There is also a timing distinction. `application/deadlines.py:207–211,297–300` deducts prequeue elapsed time and resumes the remaining local budget on owner claim. Queue residence is not uniformly charged against the 100 ms local budget. The benchmark's `admission_done_ns` is recorded at `prepare_mutation` in `scripts/perf_probe.py:96–115`, after owner execution has already begun.

**Invariant:** Performance attribution must distinguish admission CPU cost, owner scheduling, queue residence and measured filter execution.

**Lens:** 5 — Concurrency, shutdown and cutoffs. 10 — Evidence and oracles.

**Adjacent variants:** Idle versus active review workers, continuity-scan due versus not due, empty queues, database contention, and identical benchmark inputs with review processing enabled and disabled.

### 5. P3 — Conflicting measurements and incomplete evidence provenance

**Location:** `docs/reviews/2026-12-21-sp4-json-depth-scan-cost-fix-note.md:25,50,93,98–103`

The reported pre-change `parse_json` median has two different ranges.

- Line 25 reports **8.1–10.0 ms**.
- Line 50 reports **9.7–10.0 ms**.

The note does not identify different measurement populations or commands explaining the discrepancy.

The mutation, randomized differential and hosted timing claims also lack directly traceable receipts in this commit.

**Concrete counterexample:** Reading the reported minimum pre-change parsing median yields either 8.1 ms or 9.7 ms for the same described benchmark.

**Invariant:** Quantitative evidence must identify its population, interpreter, revision and reproducible source.

**Lens:** 10 — Evidence and oracles. 11 — Document consistency.

**Adjacent variants:** Interpreter-specific measurements, different frame representations, intermediate versus final implementations, mutation identities and hosted attempt numbers.

## Semantic and complexity assessment

The regex itself passes my review.

| Check | Assessment |
|---|---|
| Escaped quotes and backslashes | Equivalent |
| Unclosed strings | Equivalent |
| Trailing unmatched backslash | Equivalent |
| Literal and escaped newline | Equivalent through `re.DOTALL` |
| Stray closing brackets | Equivalent |
| Limit zero | Sound for built-in strings |
| Limits 32 and 64 | Sound for built-in strings |
| Non-BMP characters | Equivalent |
| Negative limits | Existing exception preserved |
| String subclasses | Regression described in finding 1 |

I independently compared **223,948** generated text/limit combinations covering short exhaustive suffixes, including newline and non-BMP characters. All ordinary-string comparisons agreed.

The complexity argument holds because:

- The outside-string alternatives consume disjoint character classes.
- The inside-string alternatives consume disjoint character classes.
- Possessive repetitions prevent reconsideration of consumed runs.
- An unfinished string can terminate at end-of-input, including a dangling backslash.
- The final bracket-or-end alternative prevents repeated searches over a failed suffix.

There is a bounded optional-backslash decision, but no unbounded backtracking or quadratic retry path. The construction is linear under the relevant possessive-quantifier semantics in Python 3.11–3.14.

I executed the probes on Python 3.14.7 only. Cross-version runtime confirmation remains outstanding.

## Pre-parser protection

I instrumented `json.loads` in memory.

| Caller | Input depth | Observed `json.loads` calls |
|---|---:|---:|
| `parse_json` | 33 | 0 |
| `strict_json_loads` | 65 | 0 |
| `_loads_bounded_json` | 33 | 0 |

These results confirm ordinary-string protection. Finding 1 qualifies the universal guarantee.

## Test reliability and evidence audit

The five-second linear-cost threshold has generous headroom for the current implementation. It remains technically susceptible to process suspension or severely overloaded runners. I consider ordinary timing flakiness low. Its larger weakness is its inability to distinguish the original linear implementation from the optimized one.

| Fix-note claim | Review result |
|---|---|
| F19 introduced by `a3564c14` | Confirmed |
| Base `4f399307` predates the depth guard | Confirmed |
| Wire and queued reconstruction both parse JSON | Confirmed for the successful benchmark path |
| Structural validator unchanged | Confirmed |
| 17 new cases | Confirmed |
| Reference registration of 400 ms and 17 cases | Confirmed as configured values |
| Only small files change partition | Supported by reference parallel inventory, 38 moved files with maximum reference cost 300 ms |
| Approximately 7 ms before and 0.9 ms after | Independently supported on local benchmark arguments |
| Eight mutation kills | Unverified |
| 2.9 million random texts and 45 large texts | Unverified |
| Architecture 412 passed, 4 skipped | Unverified |
| 688-file mypy and other quality gates | Unverified |
| Hosted timing ranges and rerun outcomes | Unverified from local Git history |

I did not run the complete gate or create new evidence files, consistent with the read-only review. The Graphify launcher also failed to resolve its executable path, and the read-only escalation request was rejected.

## Verdict — Request changes

The optimization is materially effective, and I found no quadratic regex behavior. Before approval, address the string-subclass bypass, add regression coverage that distinguishes the original performance defect, and correct the budget and rejection claims. The additional owner-thread overhead warrants explicit qualification before attributing the hosted regression entirely to the depth scanner.

