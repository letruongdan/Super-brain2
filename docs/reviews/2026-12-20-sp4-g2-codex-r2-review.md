# Independent review — SP4 G2, Round 2

**Branch** `sp4_review_promotion`
**HEAD** `2180044c` · **Parent** `c8fa90aa` · **Cumulative base** `b5338901`

I found **1 P1, 2 P2 and 2 P3 findings**. The remediation substantially improves retry safety, but two evidence gaps remain in the host and fixture paths.

## R1 disposition

| Finding | R2 assessment |
|---|---|
| F1 — Repeated model invocation | Partially resolved. Reported partial resumes are conclusive, but the underlying resume observation has an ambiguity. |
| F2 — Stale fixture identities | Partially resolved. Per-attempt isolation works. Evidence validation and cleanup still have gaps. |
| F3 — Timing-dependent regression test | Resolved for the reported scenario. |
| F4 — Calibration metadata | Resolved. Arithmetic and case count agree. |

## Findings

### F1 — P1 · An already-running thread can be classified as never resumed

**Location** `src/superbrain/adapters/os/_o9_win32_job.py:170–181`, `src/superbrain/adapters/harness/_process_tree.py:412–418`, `scripts/probe_o9_hosts.py:539–553`

**Lenses** 5 — Concurrency and cutoffs, 8 — External disclosure, 9 — External behavior.

**Invariant.** A real-host retry requires positive evidence that the preceding invocation could not have executed.

The revised classifier correctly rejects `process_resumed=True` with `process_fully_resumed=False`. However, its safety depends on what `process_resumed=False` establishes.

The Windows implementation increments `resumed` only when `ResumeThread` returns `1`. A return value of `0` means the thread was already unsuspended, according to [Microsoft’s ResumeThread documentation](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-resumethread).

**Failure scenario**

1. The host is created suspended.
2. Another controller or debugger resumes its primary thread.
3. The host begins executing and potentially dispatches a request.
4. The probe calls `ResumeThread` and receives `0`.
5. The deadline expires during enumeration. The helper returns `(False, False)`.
6. Successful timeout cleanup makes the classifier authorize another invocation.

This requires external interference. I found no equivalent repeat in the ordinary single-controller partial-resume path. Nevertheless, the stated requirement is proof of non-execution.

**Required change.** Treat an already-unsuspended thread as potentially executed for retry purposes. Preserve the distinction between successful full resume and possible execution.

**Adjacent variants.** An already-running primary thread, mixed suspend counts, failed thread inspection, external resume during enumeration, deadline expiry after inspection, and both credentialed host adapters.

### F2 — P2 · Fixture acceptance does not establish child identity provenance

**Location** `scripts/probe_o9_hosts.py:410–425, 863–873, 518–522`

**Lenses** 6 — Identity and scope, 7 — Fail closed, 10 — Evidence and oracles.

**Invariant.** Every identity supporting a successful fixture cleanup verdict must belong to the tree exercised by the conclusive attempt.

The parent membership check closes the original stale-parent counterexample. The child must have a valid timestamp and a distinct PID, but its relationship to the current attempt is never independently established.

**Failure scenario**

A replaced or corrupted identity file contains the genuine current parent and an unrelated, already-exited child. The parent membership check succeeds. The exit observer accepts the unrelated child as exited and the verdict can become `VERIFIED`.

I reproduced this acceptance using the committed verdict block in memory with a successful exit observer.

The parent check also accepts any observed job member. The job-drain implementation appends additional identities at `_o9_win32_job.py:282–288`, so membership alone does not establish root identity.

**Required change.** Establish the provenance of both recorded identities using the current attempt's trusted process observations or an equivalent authenticated publication mechanism. Account for Windows Python launchers when defining the expected parent.

**Adjacent variants.** Current parent with stale child, swapped roles, another observed descendant as parent, duplicate PIDs, reused PID with different creation time, and incomplete job enumeration.

### F3 — P2 · An inaccessible identity file can still be classified as absent

**Location** `scripts/probe_o9_hosts.py:392–403, 855–861`

**Lenses** 4 — Every path, 7 — Fail closed, 9 — External behavior.

**Invariant.** Retry is permitted only when absence is established. Unreadable or unverifiable evidence must be conclusive.

The new guard uses two separate observations:

```python
ids_present = os.path.lexists(hang_pids_path)
recorded_tree, hang_pids_phys = _load_fixture_tree_identities_with_id(hang_pids_path)
```

The loader collapses access failures and missing files into the same empty result. `lexists()` also cannot reliably distinguish absence from every filesystem lookup error.

**Failure scenario**

The fixture publishes an identity file. A filesystem access failure prevents both the existence check and the pinned read from establishing its presence. The classifier receives `identities_ready=False` and permits another attempt, potentially masking the failure.

The malformed JSON test covers a file that remains discoverable. It does not exercise this uncertainty.

**Required change.** Return an explicit `missing`, `valid`, or `unsafe` result from the pinned inspection and read path. Retry only the confirmed missing state. The existing `PinnedScratchDir.inspect_regular_child` interface already exposes this distinction.

**Adjacent variants.** Sharing violations, access denied, file replacement between observations, dangling reparse points, invalid UTF-8, truncated JSON and one-PID payloads.

### F4 — P3 · Earlier successful identity publications are omitted from temporary cleanup

**Location** `scripts/probe_o9_hosts.py:845–864, 969`, `src/superbrain/adapters/harness/_env_isolation.py:484–490`

**Lenses** 4 — Every path, 5 — Cleanup, 9 — External state.

**Invariant.** Each verified file created by a retry must remain accounted for until safe workspace cleanup.

Only the final attempt's identity file is registered through `record_verified_child_file_id`.

**Failure scenario**

The second attempt publishes `hang_tree_pids-2.json` and reports partial resume. The third succeeds and registers `hang_tree_pids-3.json`. Cleanup encounters the unregistered second file, refuses deletion and leaves the temporary workspace behind.

The new recovery test deliberately creates this situation but does not assert workspace cleanup.

**Required change.** Register every successfully verified identity file before deciding whether to retry. Preserve the existing refusal to delete unverified files.

**Adjacent variants.** Multiple partial publications, abandoned temporary files, exhausted ladders, successful recovery and physical-file replacement before cleanup.

### F5 — P3 · The test documentation still claims zero possible model calls

**Location** `tests/integration/test_sp4_g2_deadline_readiness.py:3–6`

**Lenses** 8 — External disclosure, 11 — Document consistency.

**Invariant.** Documentation must describe only the execution guarantees established by the implementation.

The module docstring still states that the short host deadline ensures a model call can never start inside the probe.

The remediation correctly acknowledges that even partial execution can dispatch a request. Both real-host deadline probes retain their actual prompts and configured provider access.

**Failure scenario.** A fast host dispatches a request before the deadline. The implementation correctly stops retrying, yet the documented zero-call guarantee is false.

**Required change.** Describe the bounded retry and non-repetition guarantee, and explicitly acknowledge that an executed deadline probe may issue a request.

**Adjacent variants.** Host adapter comments, probe documentation, acceptance criteria and receipt descriptions.

## Verification results

### Identity handling

| Check | Result |
|---|---|
| Distinct filenames for successive attempts | Pass |
| Runner receives appended filename at `sys.argv[4]` | Pass |
| Existing positive, adversarial and child argv | Pass |
| Parent PID reuse with different `started_at` | Rejected |
| Runner and captured identity timestamp formatting | Identical UTC microsecond formatting |
| Missing parent or child | Rejected when presence established |
| Duplicate PID | Rejected |
| Malformed JSON with detectable file | Conclusive failure |
| Current parent combined with unrelated exited child | **Accepted — F2** |
| Unknown file presence combined with failed read | **Retry permitted — F3** |

### Regression tests and mutations

The recovery test now injects the intended readiness failures deterministically. Its patched ladder `(0.5, 0.75, 5.0, 20.0)` is appropriate for the injected attempts. The prefix assertion requires at least one real attempt and permits legitimate additional rungs. The separate bounded test checks the production ladder.

I independently exercised the classifier and fixture decision blocks in memory.

| Mutation | Observed effect |
|---|---|
| Permit partial host resume retry | Classifier oracle fails |
| Remove parent binding | Stale identities change from rejection to acceptance |
| Remove unreadable-file guard | One attempt becomes three attempts |

The three mutations are meaningful. The new recovery test does not independently prove per-attempt filename isolation because a successful real runner can overwrite a shared filename.

### Calibration

| Metric | Verified |
|---|---:|
| Test functions | 5 |
| Reference measurement | 18,900 ms |
| Multiplier | 1.4× |
| Gate weight | 26,460 ms |
| Existing gate weights raised | 17 |
| Existing gate weights lowered | 0 |
| Reference increases exceeding 2 seconds | 28 |

The calibration tables and arithmetic agree with the fix note. I did not independently reproduce the underlying timing measurements.

## Review limitations

I inspected both requested commit ranges and applied all eleven review lenses. No files were modified.

The repository-required Graphify query failed because its launcher could not resolve the script path. The escalation request was rejected. I continued using the supplied review references and Git diffs.

The read-only review included isolated in-memory checks. I did not rerun the full Windows suites, loaded-host experiments, live provider probes or 3B matrix. Those execution claims remain supported by the owner's note rather than independent execution in this round.

## Verdict

**Request changes.** Close F1–F3 before resealing and proceeding to final acceptance. F4 and F5 should be addressed in the same revision.