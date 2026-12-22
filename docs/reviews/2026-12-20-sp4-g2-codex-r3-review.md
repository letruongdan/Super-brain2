# SP4 G2 — Independent review R3

**HEAD** `af2f1322` · **Parent** `2180044c` · **Baseline** `b5338901`

I found **three P2 findings and one P3 finding**. The original P1 real-host retry defect is resolved.

## R2 disposition

| Finding | R3 assessment |
|---|---|
| F1 — Repeated real-host invocation | Resolved |
| F2 — Child identity provenance | Pass condition resolved. Retry classification remains inconsistent |
| F3 — Inaccessible identity classified as absent | Resolved for absence. Physical identity continuity remains open |
| F4 — Earlier identity files omitted from cleanup | Registration resolved |
| F5 — Zero-model-call claim | Resolved |

## Findings

### R3-F1 · P2 — Foreign identities can still authorize a fixture retry

**Location:** [probe_o9_hosts.py:875–895](scripts/probe_o9_hosts.py#L875), [test_sp4_g2_deadline_readiness.py:218–244](tests/integration/test_sp4_g2_deadline_readiness.py#L218)

**Invariant.** Present foreign identity evidence must be conclusive regardless of resume state.

**Lenses:** 4 — Every path, 6 — Identity and scope, 10 — Evidence and oracles, 11 — Document consistency.

The retry decision precedes provenance validation. A syntactically valid identity file is sufficient to reach the retry classifier, which permits retries after partial resume.

**Concrete failure scenario**

1. A contained fixture times out after partial resume.
2. Cleanup succeeds.
3. Its identity file contains two foreign, exited processes.
4. The loader returns `valid`.
5. The classifier authorizes another attempt.
6. A subsequent successful attempt produces `VERIFIED`.

The recovery test deliberately exercises this behavior using stale identities. It contradicts the fix note’s invariant that foreign identities are conclusive.

I reproduced the classifier decision in memory.

**Required change.** Validate available identity provenance before authorizing a retry. Use genuine same-attempt identities for the partial-publication recovery test.

**Adjacent variants:** Foreign parent, foreign child, swapped roles, equal timestamps, incomplete job enumeration and foreign evidence accompanying `deadline_before_spawn`.

### R3-F2 · P2 — Physical identity can change between inspection and verified read

**Location:** [probe_o9_hosts.py:408–422](scripts/probe_o9_hosts.py#L408), [probe_o9_hosts.py:479–492](scripts/probe_o9_hosts.py#L479)

**Invariant.** Evidence accepted and registered for deletion must retain the physical identity established during inspection.

**Lenses:** 6 — Identity and scope, 9 — External state.

The loader discards `_phys` returned by `inspect_regular_child_identity`. The subsequent verified read establishes its own physical identity without comparing it to the initial one.

**Concrete failure scenario**

1. Inspection establishes regular file A.
2. Another process replaces A with regular file B.
3. The verified reader opens B and validates B against the current path.
4. B contains well-formed identities.
5. The loader returns `valid` and registers B for cleanup.

I reproduced this with an in-memory inspection/read substitution. The loader returned `valid` with physical identity B.

A disappearing file correctly becomes `unsafe`. The unresolved case is replacement with another readable regular file.

**Required change.** Reject physical identity disagreement between inspection and read before registration, or establish and consume the identity through one pinned operation.

**Adjacent variants:** Replacement before the second inspection, replacement before handle acquisition, identical-content replacement, directory replacement and replacement after registration.

### R3-F3 · P2 — Missing identities mask a genuine cleanup failure

**Location:** [probe_o9_hosts.py:882–887](scripts/probe_o9_hosts.py#L882), [test_sp4_g2_deadline_readiness.py:265–267](tests/integration/test_sp4_g2_deadline_readiness.py#L265)

**Invariant.** A known process-tree cleanup failure must retain its failure detail independently of evidence availability.

**Lenses:** 4 — Every path, 7 — Fail closed, 10 — Evidence and oracles.

The provenance comparison correctly preserves cleanup failure when two identities exist. However, the preceding missing-identity branch bypasses `_evaluate_deadline_cleanup`.

**Concrete failure scenario.** A contained process survives termination before publishing its identity file. The process runner reports `process_tree_survived`, but the receipt reports `missing_fixture_tree_identities`.

I reproduced the detail substitution directly against the extracted HEAD branch.

The existing `cleanup_failed` test explicitly expects the substituted detail. The receipt remains unsuccessful, but the more serious operational failure is obscured.

**Required change.** Evaluate known containment and cleanup failures before classifying missing identity evidence. Update the negative oracle to require the original cleanup detail.

**Adjacent variants:** Missing, malformed, oversized, inaccessible and partially published evidence combined with surviving or unverifiable processes.

### R3-F4 · P3 — The recovery oracle does not establish timestamp ordering independently

**Location:** [test_sp4_g2_deadline_readiness.py:191–193](tests/integration/test_sp4_g2_deadline_readiness.py#L191), [test_sp4_g2_deadline_readiness.py:235–238](tests/integration/test_sp4_g2_deadline_readiness.py#L235)

**Invariant.** A positive recovery oracle must supply evidence satisfying every provenance condition applicable to its claimed successful publication.

**Lens:** 10 — Evidence and oracles.

`_write_ids` synthesizes a child using `parent.pid + 1` with the same timestamp as the parent. This evidence violates both strict ordering and independently established membership.

The recovery test therefore depends on bypassing the very provenance checks introduced by R2.

**Required change.** Supply an observed, correctly ordered pair for successful partial-publication recovery. Add an explicit equal-timestamp rejection case with both identities observed.

**Adjacent variants:** Equal timestamps, reversed timestamps, valid launcher-plus-parent-plus-child observations and PID reuse with a different creation time.

## Verification results

| Check | Result |
|---|---|
| All `deadline_before_spawn` producers | Pass. One producer, before `Popen` |
| Actual `Popen` failure remains `spawn_failed` | Pass |
| Claude and Codex retry only before creation | Pass |
| Host deadline remains 0.25 s, maximum three attempts | Pass |
| Both recorded identities required for a successful fixture verdict | Pass |
| Launcher root permitted alongside recorded pair | Pass structurally |
| Strict timestamp ordering | Pass |
| Equal timestamps rejected | Pass in in-memory check |
| Missing only on pinned absence | Pass |
| Failed verified read becomes `unsafe` | Pass |
| Physical replacement between inspect and read | **Fail** |
| Registration before retry | Pass |
| Cleanup refuses unregistered or subsequently replaced files | Pass structurally |
| Cleanup failure detail preserved in every state | **Fail** |

The timestamp comparison is sound for the actual Windows producers. Both generate fixed-width UTC timestamps with six fractional digits. Membership binds the recorded strings to observed identities, and strict `<` rejects equal timestamps.

## Tests, mutations and calibration

I independently exercised the extracted HEAD logic in memory without modifying repository files.

| Mutation | Assessment |
|---|---|
| Retry created, never-resumed host | Rejected by the truth-table oracle |
| Parent-only membership | Accepts the foreign-child counterexample |
| Remove ordering | Accepts reversed and equal timestamps |
| Unsafe treated as missing | Covered by the state oracle |
| Register final file only | Covered by the registration spy |

The mutation targets are meaningful. I did not independently execute the complete integration mutation suite or reproduce the reported live Windows runs on both Python versions. The read-only review therefore does not certify those execution claims.

**Calibration is internally consistent.**

- Six test functions.
- Reference maximum of 22,500 ms.
- Gate weight of 31,500 ms, exactly 1.4×.
- Seventeen existing gate estimates increased against `b5338901`.
- No existing gate estimate decreased.

I also found a minor whitespace issue in the cumulative diff, an extra blank line at EOF in the historical R1 review. It has no bearing on acceptance.

## Acceptance recommendation

Keep the real-host remediation. Resolve the fixture retry provenance, physical identity continuity and cleanup-detail precedence findings before resealing. Require regression coverage for the combined states above, followed by the planned dual-Python verification.

No repository files were modified.

**Verdict: Request changes.**