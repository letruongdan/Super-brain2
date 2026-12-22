## Verdict — Request changes

Reviewed all four commits in `3f7e41e0..49f824d1` on `sp4_review_promotion`, read-only.

**3 P2 findings and 2 P3 findings. No P1 finding.** The test split is structurally sound, and the current CI layout is internally consistent. The remaining issues concern lost POSIX coverage, incomplete CI regression protection and calibration evidence.

| ID | Severity | Finding |
|---|---|---|
| F1 | P2 | Whole-test Windows skips remove portable assertions |
| F2 | P2 | CI contract tests accept broken artifact wiring and dependencies |
| F3 | P2 | Hosted calibration rule cannot reproduce the split-file weights |
| F4 | P3 | G1 permits substantial regression from the new calibrated weights |
| F5 | P3 | Calibration comments and fix-note claims contradict the implementation |

## F1 — P2 — Windows skips remove portable assertions

**Locations:** [test_sp4_review_host_profile.py:8575](tests/integration/test_sp4_review_host_profile.py#L8575), [9515](tests/integration/test_sp4_review_host_profile.py#L9515), [11117](tests/integration/test_sp4_review_host_profile.py#L11117).

**Invariant:** Platform-specific gating must preserve every independently executable portable assertion.

**Lenses:** Every-path, evidence, outside-world.

The skip marks encompass mixed-purpose tests.

| Test | Portable coverage now skipped on POSIX |
|---|---|
| `r11` | Tampered verified bytes must prevent stream persistence and remove the candidate, lines 8587–8625. |
| `r12` | The injected runner must reject a vanished persisted output, lines 9527–9611. |
| `r15` | Cleanup must preserve unrecorded directories, delete the owned file using physical IDs and refuse unowned cleanup, lines 11130–11182. |

The strongest example is `r15`. Its Windows-specific parent-lock assertion already has its own `hasattr(sys, "getwindowsversion")` guard. The surrounding cleanup assertions exercise portable functionality.

The scratch implementation also has explicit POSIX descriptor-based paths, including [verified reads](src/superbrain/adapters/harness/_scratch_pin.py#L405) and [pinned directory opening](src/superbrain/adapters/harness/_scratch_pin.py#L569).

**Concrete failure:** A regression in POSIX cleanup that adopts and deletes an unrecorded nested directory can escape this test entirely. The Linux fixture refusal assertion cited by the fix note exercises a different invariant.

**Correction:** Separate the portable subcases from the Win32-dependent probe subcases. Retain narrowly scoped platform guards where required.

**Adjacent variants:** Tampered bytes, vanished output, same-content physical replacement, unowned root, nested foreign directories and missing expected physical IDs.

I found no equivalent concern with the `r20` Win32 receipt-handle skip.

## F2 — P2 — CI contract tests accept broken workflow wiring

**Location:** [test_gate_receipt.py:1550–1560](tests/architecture/test_gate_receipt.py#L1550).

**Invariant:** The CI contract must bind every worker to its corresponding aggregate through exact dependency, artifact identity, interpreter, partition and destination.

**Lenses:** Evidence, every-path, fail-closed.

The POSIX checks count downloads and search for partition substrings. They do not establish the complete producer-to-consumer relationship.

I performed four additional in-memory mutations. **All four survived** the relevant workflow contract, evidence-upload and seal assertions.

| Mutation | Result |
|---|---|
| Remove Ubuntu aggregate `needs: [gate-ubuntu-worker]` | Survived |
| Change Ubuntu partition 1 download to Python `3.10` | Survived |
| Rename the Ubuntu worker artifact to `gate-worker-ubuntu-BAD` | Survived |
| Insert `false` into the aggregate job condition while retaining `always()` | Survived |

The two mutations reported in the fix note remain useful. They cover fewer failure modes than the stated workflow contract.

**Concrete failure:** An aggregate loses its worker dependency and starts before its artifacts exist. All three inspected architecture assertions still accept the workflow.

**Correction:** Validate exact `needs`, worker upload names, aggregate download names and paths, interpreter expressions, job conditions, aggregate arguments and expected commit binding. Apply the same contract to all three platforms.

**Adjacent variants:** Duplicate downloads, swapped partition destinations, static Python versions, missing `--expected-commit`, conditional uploads and benchmarks accidentally running after failure.

The actual workflow at `49f824d1` has the expected wiring. This finding concerns regression protection.

## F3 — P2 — The hosted calibration rule is not reproducible for the split

**Locations:** [gate.py:355–369](scripts/gate.py#L355), [hosted-budget fix note:25–44](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#L25).

**Invariant:** A documented calibration rule must reproduce the committed weights from identified measurements and transformations.

**Lenses:** Evidence, document, outside-world.

The note states that both halves take approximately 109 seconds each using local in-gate maxima. It also specifies a `1.35×` fallback for missing hosted JUnit.

The committed values do not follow directly from those numbers.

| File | Documented approximate local time | Expected at 1.35× | Committed |
|---|---:|---:|---:|
| Original half | 109 s | 147.2 s | 140.5 s |
| Part 2 | 109 s | 147.2 s | 135.8 s |

I also verified that `cf4541dd` contains the original `test_apply_backup_mode.py` and lacks `test_apply_backup_mode_part2.py`. The hosted run predates this split as well.

Consequently, measuring the new files requires an additional transformation of historical testcase records. That transformation is unspecified.

**Concrete failure:** A reviewer rebuilding the weights from the documented inputs obtains different values or cannot locate any historical JUnit records under the part-2 filename.

**Correction:** Record the exact per-interpreter input sums, testcase-to-half mapping, treatment of missing measurements, maximum and rounding order, and resulting weights. Identify the receipts or reconstruction script.

**Adjacent variants:** Parametrized testcase IDs, skipped cases, setup/teardown timing, partially missing interpreter results, native-probe splitting and historical filename changes.

This is an evidence defect. I have not established that the committed weights themselves are incorrect.

## F4 — P3 — G1 permits substantial calibration regression

**Location:** [test_sp4_remed_e_gate_f19.py:635–670](tests/architecture/test_sp4_remed_e_gate_f19.py#L635).

**Invariant:** Regression protection must distinguish the minimum standalone measurement from the scheduling calibration relied upon for hosted budget predictions.

**Lens:** Evidence.

I directly executed the G1 reference check and SW9-7 placement oracle. Both passed.

I then lowered both split-file weights in memory to their standalone references.

| File | Committed | Mutated |
|---|---:|---:|
| Original half | 140,500 ms | 73,800 ms |
| Part 2 | 135,800 ms | 66,300 ms |

`_estimates_below_reference()` returned `{}`.

**Concrete failure:** Approximately 136 seconds of aggregate estimated scheduling cost disappears while G1 remains green. The resulting placement can invalidate the hosted budget prediction.

**Correction:** Preserve G1 as the standalone measurement floor. Add an independently derived hosted calibration check if preserving the hosted scheduling assumptions is required.

**Adjacent variants:** Deleted entries falling back to per-case costs, changed multipliers, underestimated slow hosted files and stale split references.

The SW9-7 decision to pin its four historical inputs is reasonable. It isolates placement behavior from calibration changes.

## F5 — P3 — Documentation contradicts current values

**Locations:** [gate.py:354](scripts/gate.py#L354), [gate.py:415](scripts/gate.py#L415), [test_sp4_remed_e_gate_f19.py:349–350](tests/architecture/test_sp4_remed_e_gate_f19.py#L349), [cross-OS fix note:89](docs/reviews/2026-12-21-sp4-cross-os-tests-fix-note.md#L89).

**Invariant:** Active comments and fix notes must accurately describe current executable behavior and platform conditions.

**Lens:** Document.

Three discrepancies remain.

- G2 is described as exactly `1.4 × 24,800 = 34,720 ms`. The committed value is **26,800 ms**.
- The cross-OS note describes `test_r5_f3_scratch_pin_…` as `skipif(win32)`. Its actual condition is `sys.platform != "win32"`.
- The hosted-budget note says neither environment is under-weighted. Missing hosted measurements are estimates, so this universal statement exceeds the available evidence.

**Concrete failure:** A subsequent maintainer relies on the documented G2 multiplier or platform condition when evaluating a timing regression and reaches the wrong conclusion.

**Correction:** Identify superseded historical rules explicitly, correct the skip condition and qualify claims involving estimated measurements.

**Adjacent variants:** Other historical multipliers, hosted-versus-local measurement claims, seal sequencing and references to obsolete partition counts.

---

## Verification of the requested areas

### 1. Fake process identities and containment

**Acceptable with F1 outstanding.**

- All four new `_stub_fake_tree_exit` usages belong to fake-run scenarios.
- The helper is scoped through `monkeypatch`.
- Existing G2 survivor and precedence oracles retain their own observation behavior.
- The Linux fixture branch still checks `UNKNOWN` and `job_containment_unavailable`.
- Both inode-reuse corrections preserve the intended physical mismatch.
- No production containment logic or deadline was changed.

I found no demonstrated survivor assertion masked by the new helper.

### 2. Apply-backup-mode split

**Verified structurally and through collection.**

| Check | Before | After |
|---|---:|---:|
| Top-level definitions | 99 | 99 |
| Test functions | 78 | 35 + 43 |
| Collected cases | 288 | 119 + 169 |
| Duplicate normalized cases | 0 | 0 |
| Missing normalized cases | — | 0 |
| Changed definition bodies or decorators | — | 0 |

The comparison included parameter IDs and resolved fixture names.

- `_wal_race_template` remains in the original module with its consumer.
- Both modules expose the imported `e2e` fixture.
- The repository-wide autouse cleanup fixture remains applicable.
- No module-level mutable state requiring shared execution was introduced.
- Windows M1 includes part 2 in both its suite and selector.

The collection comparison used an in-memory harness with bytecode precompilation suppressed because the read-only environment prevented pytest from acquiring its precompilation lock. This establishes collection equivalence within that harness. It does not establish runtime equivalence on every supported platform.

### 3. Current CI workflow

**Internally consistent, with F2 outstanding.**

| Platform | Workers per Python | Downloads per aggregate | Aggregate count |
|---|---:|---:|---:|
| Ubuntu | 2 | 2 | 2 |
| Windows | 9 | 9 | 9 |
| macOS | 3 | 3 | 3 |

I checked the Python matrices, worker artifacts, corresponding download paths, dependencies, aggregate invocation, commit binding, seal ordering, benchmark placement and job conditions.

### 4. Budget and calibration

- All 266 heavy-table entries correspond to the reference table.
- No committed parallel weight falls below its reference.
- All heavy weights are multiples of 100 ms.
- G1 and SW9-7 passed direct execution.
- The 300-second budget and per-test deadlines remain unchanged.
- Hosted timing remains unverified.

### 5. Acceptance boundary

The fix note appropriately labels the principal timing figures as predictions. The stronger claims identified in F3 and F5 need correction.

I did not modify files, reseal tests, change CI variables, execute 3B or initiate hosted CI. Graphify's launcher failed under the sandbox, and the escalation request failed, so this review used Git history and targeted structural inspection.

**Recommendation:** Resolve F1–F3 before approval. Correct F4–F5 alongside them. Retain the owner's existing 300-second budget, per-test deadlines and post-3B seal/CI-variable sequencing.

