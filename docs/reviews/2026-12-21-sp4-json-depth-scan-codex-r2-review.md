# Independent re-review — SP4 JSON depth scan, round 2

**HEAD** `21f52c62` against `247354ab`, including `462d6190`.

**Result — 0 P1, 2 P2, 3 P3.** The original `str.count` bypass is fixed. The optimized regex remains sound for ordinary strings. I found a new limit-comparison bypass, a weakness in the performance oracle, and an adjacent pre-existing depth-check bypass.

No files were modified.

## 1. Disposition of R1 findings

| Finding | Status | Evidence |
|---|---|---|
| F1 — Overridable `count` | **Closed** | `_json_parse.py:30` uses `str.count` directly. The original counterexample is rejected, including through `strict_json_loads`. |
| F2 — Tests accept the original implementation | **Closed** | Independently reproduced three failures against `247354ab` and 24 passes against HEAD. Separate oracle weaknesses remain below. |
| F3 — Incorrect rejection and budget claims | **Closed** | Reproduced acceptance of the 1,048,235-byte dense array and `invalid_input: malformed JSON` for 524,288 consecutive `[]` pairs. The revised invariant is appropriately narrower. |
| F4 — Missing owner-thread costs | **Closed** | The explanation now identifies the review worker, periodic scanning, queue residence and the `prepare_mutation` measurement boundary. |
| F5 — Conflicting measurements and provenance | **Closed** | The conflicting ranges are removed. Revision, interpreter and measurement populations are identified, and missing raw outputs are explicitly disclosed. |

## 2. Findings

### R2-F1 — P2 — The new early return trusts an overridable limit comparison

**Location:** `src/superbrain/core/_json_parse.py:30`, `scripts/gate.py:52–56`

**Reproducer**

```python
class MisleadingLimit(int):
    def __ge__(self, other):
        return True

text = "[[]]"
limit = MisleadingLimit(1)
```

Independently reproduced on Python 3.14.7.

| Operation | Result |
|---|---|
| `247354ab`, depth check | `True` |
| HEAD, depth check | `False` |
| HEAD, `_loads_bounded_json(text, max_depth=limit)` | Returns `[[]]` |

The new `opener_count <= max_depth` comparison permits reflected dispatch to the integer subclass's `__ge__`. The original scanner uses `depth > max_depth`, which behaves differently for this input.

The production wire and strict loaders use ordinary integer constants. I found no remote wire bypass through this mechanism.

**Invariant:** An optimization must preserve the original depth verdict for accepted limit values and must never authorize parsing through an independently overridable comparison.

**Lens:** 4 — Every path to the same invariant. 7 — Fail closed at limits.

**Adjacent variants:** Integer subclasses overriding individual comparison methods, caller-supplied gate limits, zero limits, negative limits and exact-boundary inputs.

**Recommendation:** Restrict the early return to exact built-in integer limits. Preserve the existing scanner behavior for other accepted limit types.

### R2-F2 — P2 — The performance oracle accepts Python-level scanning

**Location:** `tests/core/test_json_nesting_depth.py:104–121`, fix note lines 35–36 and 99.

The new counter observes only `c_call` events.

I introduced this behavioral mutation in memory.

```python
def mutated(text, *, max_depth=32):
    for char in text:
        if char == "a":
            pass
    return original(text, max_depth=max_depth)
```

**All 24 cases passed.**

The mutation introduces Python work for every character, including every character of every string and escape. It violates the performance invariant stated in the revised note.

The new tests successfully reject the previous regex implementation. They do not establish the broader invariant against Python-level iteration.

**Invariant:** A regression oracle must distinguish the prohibited computational work regardless of whether that work uses Python iteration or C calls.

**Lens:** 10 — Evidence and oracles.

**Adjacent variants:** Character loops, Python string-state machines, generators, per-string Python callbacks and per-escape Python processing without C calls.

**Recommendation:** Add an isolated behavioral oracle that detects Python-level work growing with string or escape count while bracket count remains fixed. Retain the existing fast-path and quadratic-regression tests.

### R2-F3 — P3 — The profiler test can fail because of unrelated callbacks

**Location:** `tests/core/test_json_nesting_depth.py:109–121`

**Concrete failing configuration**

```python
def callback(phase, info):
    if sys.getprofile() is not None:
        for _ in range(110):
            len([])

gc.callbacks.append(callback)
gc.set_threshold(1, 1, 1)
```

With the unchanged HEAD scanner and the existing `"text",` filler, I reproduced an assertion failure on the third invocation.

The counter attributes every C call on the current thread to the scanner, including unrelated garbage-collection callbacks.

Ordinary execution has considerable headroom. I observed four counted calls on each of ten traced executions.

**Invariant:** A structural performance test must measure work attributable to the implementation under test and preserve surrounding instrumentation.

**Lens:** 5 — Concurrency, shutdown and cutoffs. 10 — Evidence and oracles.

**Adjacent variants:** Garbage-collection hooks, signal handlers, tracing callbacks, existing Python profilers, native profilers and coverage plugins.

**Recommendation:** Isolate the measurement or filter attribution to relevant execution frames and operations.

#### Profiler and coverage compatibility

| Configuration | Assessment |
|---|---|
| Ordinary CPython 3.14.7 | Passed |
| Python tracing through `sys.settrace` | Passed |
| CPython 3.14.7 `cProfile` | Passed |
| Active GC callback | **Reproduced failure** |
| CPython 3.11 native profiler | Compatibility risk, unverified |
| Actual coverage.py execution | Unverified |

The `finally` block is appropriate for ordinary callable profile hooks. Native profiler objects on interpreters using the legacy profiling interface may be non-callable, making direct restoration through `sys.setprofile(previous)` unsafe. I did not reproduce that interpreter-specific failure here.

### R2-F4 — P3 — The adjacent review-output guard trusts overridable iteration

**Location:** `src/superbrain/domain/improvement/review_output.py:129,155–160`, `src/superbrain/application/_skill_review_context.py:169–171`.

**Pre-existing defect**, also present in `247354ab`.

```python
class HiddenText(str):
    def __iter__(self):
        return iter(())

class HiddenBytes(bytes):
    def decode(self, *args, **kwargs):
        return HiddenText(super().decode(*args, **kwargs))

raw = HiddenBytes(b"[" * 33 + b"]" * 33)
```

I instrumented `json.loads` and confirmed that `parse_review_output_v1(raw)` reached it with 33 actual opening brackets despite the limit of 32.

The independent character loop iterates the subclass through `__iter__`. The JSON decoder consumes the underlying characters.

This requires an in-process subclass. Ordinary bytes decoded from the wire do not establish this bypass.

**Invariant:** Every lexical guard must inspect the same underlying characters consumed by its protected JSON decoder.

**Lens:** 4 — Every path to the same invariant. 7 — Fail closed at limits.

**Adjacent variants:** Review output, held-blob admission pins, custom storage adapters, overridden `decode`, overridden `__iter__` and misleading string subclasses.

**Recommendation:** Use the shared scanner or explicitly iterate with the built-in string implementation. Record this separately if the current remediation scope must remain limited to the shared scanner.

### R2-F5 — P3 — The historical regex call count is inaccurate

**Location:** `docs/reviews/2026-12-21-sp4-json-depth-scan-cost-fix-note.md:27`, `tests/core/test_json_nesting_depth.py:106`.

Both descriptions say the previous implementation made one regex call per string and per escape.

I counted the actual regex searches in `247354ab`.

| Input | Regex searches |
|---|---:|
| `'""' * 1000` | 2,000 |
| One string containing 1,000 escapes | 1,002 |

A complete string requires an opening-quote search and a closing-quote search. Each escape adds another search.

**Invariant:** Quantitative descriptions of historical behavior must agree with the implementation being compared.

**Lens:** 10 — Evidence and oracles. 11 — Document consistency.

**Adjacent variants:** Empty strings, consecutive strings, escaped quotes, unterminated strings and trailing backslashes.

**Recommendation:** Describe the previous implementation as making two searches per complete string plus one per escape, with additional searches for structural tokens and unfinished suffixes.

## 3. Semantic equivalence and pre-parser protection

I independently compared **199,290 ordinary-string and limit combinations** against `247354ab`, using exhaustive short inputs containing quotes, backslashes, brackets, braces, newline, non-BMP characters and ordinary text.

All comparisons agreed.

| Case | Assessment |
|---|---|
| Ordinary strings | Equivalent in tested cases |
| Escaped quotes and backslashes | Sound |
| Unclosed strings and dangling escapes | Sound |
| Stray closing brackets | Sound |
| Zero and negative limits with ordinary integers | Preserved |
| Overridden `str.count` | Fixed |
| Overridden `str.__len__` | Behavioral difference described below |
| Overridden integer comparison | Regression, R2-F1 |

### Strict subclass equivalence

The absolute equivalence claim for every `str` subclass is false.

```python
class ShortText(str):
    def __len__(self):
        return 0

text = ShortText("[" * 65 + "]" * 65)
```

The baseline returns `False` because it uses `len(text)` to control scanning. HEAD returns `True` because the optimized implementation reads the actual characters.

This is a **desirable hardening difference**. I would qualify the equivalence claim instead of restoring the previous unsafe behavior.

### Instrumented `json.loads` boundary

I used misleading `count` subclasses, including a bytes subclass whose `decode` returns such a string.

| Caller | Depth | `json.loads` calls |
|---|---:|---:|
| `parse_json` | 32 | 1 |
| `parse_json` | 33 | 0 |
| `strict_json_loads` | 64 | 1 |
| `strict_json_loads` | 65 | 0 |
| `_loads_bounded_json` | 32 | 1 |
| `_loads_bounded_json` | 33 | 0 |
| `parse_review_output_v1`, misleading iteration | 33 | **1** |

The gate helper was executed directly from its extracted source because the full gate module requires unavailable Windows dependencies.

The shared scanner protects the ordinary fixed-limit paths tested here. A universal guarantee covering all adjacent paths and supplied limit subclasses would be incorrect.

## 4. Rewritten fix-note audit

| Claim | Assessment |
|---|---|
| F19 introduced in `a3564c14` | Confirmed |
| `4f399307` predates the lexical guard | Confirmed |
| `57f2fd9e` and `247354ab` have identical `src` | Confirmed |
| 100 ms local budget | Confirmed |
| Queue residence excluded from local-budget accounting | Confirmed, subject to the separate handler deadline |
| Wire decoding and queued reconstruction both parse JSON | Confirmed for the benchmark execution path |
| Review worker transaction and periodic scanning | Confirmed |
| Historical regex calls per string | Incorrect, R2-F5 |
| Possessive regex and end-of-text protection | Sound |
| Existing structural validation unchanged | Confirmed |
| Existing privacy filter unchanged on the inspected path | Supported |
| 1 MiB body, 1,024 array length, depth 32 and strict depth 64 | Confirmed |
| 341 groups of 1,024 empty arrays total 1,048,235 bytes | Confirmed by construction and parsing |
| 524,288 consecutive `[]` pairs produce malformed JSON | Confirmed |
| About 18 ms recovered from 23 ms | Arithmetic correct, 18.2 ms from 23.4 ms |
| Remaining approximately 5 ms | Arithmetic correct, 5.2 ms |
| 24 cases and 300 ms reference registration | Confirmed as configured |
| Previous implementation fails three cases | Independently confirmed |
| Eleven listed mutation variants | Eleven enumerated, complete mutation results unverified |
| Absolute same-verdict claim | Requires qualification for subclasses |
| No durable-state or deadline changes | Confirmed |
| Pending reseal, local 3B and hosted acceptance | No completion inferred |

### Unverified measurements

The following claims have no committed raw outputs in this change. I found no internal numerical contradiction requiring a separate finding.

- Hosted timing ranges for macOS, Ubuntu and Windows, including the four SP4 rejections.
- The 101–109 ms cutoff observations and historical hosted run outcomes.
- All six local microbenchmark rows for both stated interpreters.
- The ten-round daemon and wheel comparison, including deadline failure counts.
- The estimated split between dense-array scanning and structural validation.
- The complete 11-of-11 mutation result.
- Approximately four million randomized inputs and 45 large inputs per interpreter.
- The reported architecture, core, wire, contract, shard-table, Ruff, mypy and import-linter results.
- The reported 300 ms calibration measurement.
- The hosted rerun, artifact replacement and 272-second Windows step.

The revised note appropriately identifies the absence of raw measurement receipts.

## 5. Verification scope

- Read the complete review-lens skill, both requested review documents and the two-commit diff.
- Executed all 24 test cases directly in memory on CPython 3.14.7.
- Confirmed three failures against the baseline.
- Executed differential, subclass, parser-instrumentation, profiler and mutation probes.
- Reviewed all eleven lenses. Durable writes, restore, authority and disclosure have no new relevant surface in the scanner.
- `git diff --check` reports an additional blank line at EOF in the committed R1 review document.

The Graphify and virtual-environment launchers were blocked by sandbox permissions. Automatic approval review rejected the escalation request for the read-only Graphify query and interpreter check. I used the available system interpreter and local source instead. Python 3.11, actual coverage.py execution and the complete project gate remain unverified.

## Verdict — Request changes

All five original findings are closed. Before approval, address **R2-F1** and **R2-F2**, resolve the profiler isolation issue, and correct the remaining documentation inaccuracies. Track the pre-existing review-output bypass explicitly.

The optimized regex itself does not require redesign on the evidence reviewed.
