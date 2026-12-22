# SP4 G2 — Independent review R4

**Branch** `sp4_review_promotion`
**HEAD** `f2358be8` · **Parent** `af2f1322` · **Baseline** `b5338901`

**Result — 1 P2, 1 P3.** The remediation closes most of R3, but one cleanup-verdict path remains incomplete.

## 1. R3 remediation assessment

| Finding | Assessment | Evidence |
|---|---|---|
| R3-F1 — Foreign evidence authorizes retry | **Closed** | Provenance is checked before the retry classifier at `probe_o9_hosts.py:892–895`. |
| R3-F2 — Physical identity continuity | **Closed** | Both physical identities must exist and compare equal before evidence is accepted. |
| R3-F3 — Cleanup failure masking | **Partially closed** | Runner-reported failures retain their detail. Recorded survivors can still escape evaluation after partial resume. |
| R3-F4 — Recovery oracle bypasses provenance | **Closed procedurally** | The recovery fixture supplies an observed, ordered pair. Its construction still has a determinism weakness. |

## 2. Findings

### R4-F1 · P2 — Partial resume bypasses recorded-survivor evaluation

**Location:** `scripts/probe_o9_hosts.py:534–541, 901–906`

**Invariant:** A surviving process identified by fixture evidence must retain its cleanup-failure detail regardless of the target's resume state.

**Lenses:** 4 — Every path to the same invariant, 5 — Concurrency and cutoffs, 10 — Evidence and oracles.

`_evaluate_deadline_cleanup()` returns `deadline_before_resume` before calling `observe_process_tree_exit()` on the combined identities. The fixture verdict subsequently converts that result to `fixture_tree_identity_mismatch` for foreign evidence.

**Concrete failure scenario**

1. A contained fixture times out after partial resume.
2. The runner reports successful cleanup for its observed identities.
3. The identity file records an additional child that remains alive.
4. Provenance correctly prevents another attempt.
5. The verdict skips the additional liveness observation and reports `fixture_tree_identity_mismatch`.

I reproduced this distinction using the extracted HEAD implementation and an injected survivor observation.

| Resume state | Liveness calls | Actual detail |
|---|---:|---|
| Fully resumed | 1 | `process_tree_survived` |
| Partly resumed | 0 | `fixture_tree_identity_mismatch` |

Both outcomes fail closed. The defect concerns diagnostic correctness and the explicit survivor-priority guarantee in the fix note.

The existing negative control at `tests/integration/test_sp4_review_host_profile.py:1023–1087` supplies an already-failed cleanup observation and a fully resumed process. It cannot detect this path.

**Required change:** Evaluate recorded-survivor evidence before returning a resume-state verdict when the runner's cleanup otherwise passed. Preserve the existing priority of runner-reported containment and cleanup failures. Add a regression case with a passing runner observation and a surviving recorded child.

**Adjacent variants:** Never resumed, partially resumed, incomplete job enumeration, surviving recorded parent, unverifiable recorded identity, and foreign evidence accompanying an unenforced deadline.

### R4-F2 · P3 — Recovery pair construction depends on PID allocation

**Location:** `tests/integration/test_sp4_g2_deadline_readiness.py:186–205`

**Invariant:** A positive recovery oracle must deterministically produce evidence satisfying every identity constraint imposed by production code.

**Lens:** 10 — Evidence and oracles.

`_exited_pair()` starts two processes sequentially. The first has already exited before the second is created. The helper checks timestamp ordering but does not establish distinct PIDs.

Production parsing explicitly rejects duplicate PIDs.

**Concrete failure scenario:** Windows reuses the first process's PID for the second process after the first handle is released. Both timestamps remain correctly ordered, yet `_parse_fixture_tree_identities()` rejects the pair. The recovery test fails before exercising its intended retry behavior.

**Required change:** Keep the first process alive until the second identity has been captured, then terminate or drain both with bounded cleanup. Assert distinct PIDs and strictly ordered timestamps. An alternative is deterministic synthetic identities with controlled liveness for the injected attempts, retaining the real final attempt.

**Adjacent variants:** PID reuse, equal creation timestamps, delayed identity capture under CPU contention, and exceptions during construction of the second process.

## 3. Physical identity and cleanup registration

The R3-F2 implementation is sound under the repository's existing physical-identity contract.

| Check | Assessment |
|---|---|
| `inspect_regular_child_identity()` | Returns state and optional physical identity. |
| `_read_pinned_scratch_text_verified()` | Returns verified physical identity, decoded text and success flag. |
| Missing inspected identity | Rejected as `unsafe`. |
| Missing verified identity | Rejected as `unsafe`. |
| Different physical identities | Rejected as `unsafe`. |
| Malformed payload | Returns `invalid` without a registrable identity. |
| Cleanup registration | Restricted to `valid` evidence with a non-null physical identity. |

`PhysicalObjectId` at `src/superbrain/ports/os.py:84–94` is a frozen dataclass. Its generated equality compares `volume_id`, `object_id`, `is_link` and `is_dir`. The comparison uses the complete physical identity.

The changed assertion at `tests/integration/test_sp4_review_host_profile.py:14084–14088` preserves the original scratch-pinning intent. The test still requires the malformed file to survive, exactly three scratch-pin opens, an unsupported verdict, and absence of the obsolete reopening API. Expecting `timeout` correctly reflects the injected cleanup failure.

## 4. Mutation verification

I independently executed the relevant HEAD branches and four mutations in memory, without modifying repository files.

| Mutation | Observed effect | Assessment |
|---|---|---|
| Remove provenance before retry | Foreign partial-resume case makes 3 attempts instead of 1 | Detected |
| Remove physical continuity comparison | Replacement becomes `valid` instead of `unsafe` | Detected |
| Allow missing evidence to precede cleanup failure | Returns `missing_fixture_tree_identities` instead of `process_tree_survived` | Detected |
| Replace `<` with `<=` | Equal-timestamp pair becomes acceptable | Detected |

The four mutation claims have meaningful behavioral discriminators. The additional survivor-path counterexample remains uncovered.

## 5. Calibration and cumulative regression review

| Metric | Verified result |
|---|---:|
| G2 test functions | 6 |
| Reference cases | 6 |
| Standalone calibration | 24,800 ms |
| Weight factor | 1.4× |
| Gate weight | 34,720 ms |
| Existing heavy-file estimates raised | 17 |
| Existing heavy-file estimates lowered | 0 |

The arithmetic and metadata agree across `scripts/gate.py`, `REFERENCE_CALIBRATION`, and the R3 fix note.

The cumulative changes also preserve the real-host restriction to `deadline_before_spawn`, the three-attempt limit, the 0.25-second host deadline, and the fixture ladder of 1, 5 and 20 seconds.

`git diff --check af2f1322 HEAD` passed. The cumulative check reports the previously documented blank line at the end of the archived R1 review.

## 6. Verification boundaries

- Reviewed the R3 response, repository review lenses and both requested revision ranges.
- Performed independent read-only branch simulations and mutation checks.
- Did not independently rerun the full Windows integration suite, load reproduction, Python 3.11/3.14 calibration or 3B partitions. Their reported execution results remain unverified in this review.
- The Graphify launcher failed, and escalation was rejected. I used the existing graph JSON directly for source navigation.
- No files were modified.

The remaining P2 warrants correction before resealing. Given the repeated findings around verdict precedence, I recommend consolidating the fixture evidence assessment into one explicit decision sequence and testing each precedence combination.

**Verdict: Request changes**