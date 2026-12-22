# SP4 G1 — Independent review, Round 5

**Branch:** `sp4_review_promotion`
**HEAD:** `9978f112`
**Compared against:** `2e185a8f` and `819ae93d`

The remediation fixes both R4 findings in the implementation and documentation. Two new P3 findings remain in the regression test. No P1 or P2 findings identified.

## 1. Findings

### P3-01 — The scan recorder can pass vacuously

**Location:** `tests/architecture/test_sp4_remed_e_gate_f19.py:684–701`

**Invariant:** A negative traversal assertion must establish that its instrumentation observes ordinary traversal before accepting the absence of prohibited traversal.

**Lens:** 10 — Evidence and oracles.

The positive discovery control at line 684 runs before `os.scandir` is patched. Neither subsequent invocation requires the recorder to observe any scan.

I reproduced this weakness using the actual test function, the parent implementation and an in-memory filesystem simulation.

| Implementation | Traversal observed independently | Test result |
|---|---|---|
| HEAD | `tests`, `nested` | PASS |
| Parent `2e185a8f` | Includes `linked_suite/deeper` | FAIL |
| Parent using a cached `scandir` reference | Includes both prohibited traversals | **PASS** |

**Concrete failure scenario:** A future refactor binds `scandir` before monkeypatching or uses a traversal implementation that bypasses the patched attribute. Discovery reintroduces collect-then-reject behavior, while the recorder remains empty and the test passes.

**Recommended correction:** Require the nested-link invocation to record the ordinary root and nested parent. Retain the independent zero-scan assertion for the linked root. Exercise a mutation bypassing the recorder.

**Adjacent variants to check next round:**

- Cached or imported `scandir` references.
- `Path.iterdir()` and alternative traversal implementations.
- Immediate unconditional rejection.
- Linked-root rejection with the nested-link branch disabled.
- A recorder deliberately prevented from observing traversal.

### P3-02 — Substring matching produces false positives for ordinary ancestor paths

**Location:** `tests/architecture/test_sp4_remed_e_gate_f19.py:700`

**Invariant:** Traversal assertions must identify prohibited paths independently of unrelated ancestor directory names.

**Lenses:** 4 — Every path to the same invariant, 9 — The world outside the daemon, 10 — Evidence and oracles.

The assertion searches the entire recorded pathname for `"linked_suite"` or `"elsewhere"`.

**Concrete failure scenario:** A developer runs pytest with a temporary directory beneath `D:\elsewhere\`. HEAD correctly scans only the ordinary `tests` and `tests\nested` directories. Both paths contain `elsewhere`, so the test fails.

I reproduced this failure in memory against HEAD.

**Recommended correction:** Compare normalized paths against the actual prohibited directories and their descendants. Alternatively, assert the exact expected ordinary scan paths for this controlled fixture, which also addresses P3-01.

**Adjacent variants to check next round:**

- `--basetemp` containing `elsewhere` or `linked_suite`.
- Substrings such as `elsewhere_backup`.
- Windows case normalization and separators.
- Ordinary siblings sharing a prohibited directory's name prefix.

## 2. R4 remediation assessment

| Area | Assessment |
|---|---|
| Linked root | **Closed** — rejected before entering `os.walk` |
| Nested junction | **Closed** — raises before generator resumption |
| Nested directory symlink | **Closed** — same rejection path |
| Ancestor cycle | **Closed** for detected directory links |
| Multiple aliases | **Closed** — first detected alias terminates discovery |
| Other directory reparse points | Attribute-based rejection preserved |
| Original collect-then-raise mutation | Correctly detected with functioning instrumentation |
| Recorder non-vacuity | **Open — P3-01** |
| Temporary path independence | **Open — P3-02** |
| Stale collection count | **Closed** |

The implementation at `tests/architecture/test_gate_receipt.py:2537–2544` correctly performs the root check before walking and the child check before resuming the top-down generator.

This assessment assumes a stable directory tree during discovery. The helper does not provide atomic protection against concurrent filesystem replacement.

## 3. Fix-note accuracy

The revised collection counts reconcile with independent collection.

| Measurement | Result |
|---|---:|
| Baseline `819ae93d` | 5,381 |
| Historical pin comparison `a8143af9` | 5,383 |
| HEAD `9978f112` | **5,384** |
| Architecture cases at HEAD | 404 |
| Collected test modules | 263 |
| Calibration reference modules | 263 |
| Module inventory differences | 0 |

The remaining references to 5,383 at lines 86 and 141–142 describe the historical pin comparison. The current verification at line 229 is correct.

The documented parent mutation is reproducible with functioning instrumentation. Its success does not establish recorder non-vacuity.

## 4. Cumulative regression review against `819ae93d`

| Check | Result |
|---|---|
| Full pytest collection | PASS |
| Calibration inventory equality | PASS — 263/263 |
| Effective cost floor and embedded mutations | PASS |
| Real-tree wheel-fixture alignment | PASS |
| Synthetic scheduling inventory | PASS |
| Reference scheduling inventory | PASS |
| Exact allocation conservation | PASS |
| CI workflow contract | PASS |
| Windows seven-partition configuration | Preserved |
| macOS two-partition configuration | Preserved |
| 300-second worker budget | Preserved |
| `git diff --check` | PASS |

No additional scheduling or calibration regression was identified. The previously documented 295-second predicted Windows partition remains a timing risk pending actual 3B/3C evidence.

## 5. Review boundaries

All 11 review lenses were considered. The remaining findings concern test reliability and evidence quality.

Verification used Windows Python 3.14.7 and pytest 9.2.0. Collection disabled bytecode precompilation in memory to maintain read-only operation. Traversal mutations used simulated directory entries with the installed runtime's walker. The wheel checks excluded the fixture-writing section.

The Graphify launcher failed. I relied on the requested diffs, targeted source inspection and read-only probes.

I did not create physical junctions, execute the complete architecture suite, rerun mypy, or independently execute Python 3.11, POSIX or hosted CI.

No files were modified.

## Verdict: **Approve with findings**

Both original R4 defects are closed. The two remaining P3 findings weaken the regression test's reliability without demonstrating a current scheduling or traversal defect.