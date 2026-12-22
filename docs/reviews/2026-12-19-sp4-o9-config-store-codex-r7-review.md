## Round 7 independent review

**Branch** `sp4_review_promotion` · **HEAD** `0082d821`  
**Full range** `83398d6a..HEAD` · **Priority range** `0197dd1d..HEAD`

**Findings — 0 P1, 0 P2, 0 P3.**

### CX7-1 closure

**Closed**, including the outstanding latch-coverage note.

| Check | Assessment |
|---|---|
| POSIX symlink ensure fails closed | Pass |
| Windows junction ensure fails closed | Pass |
| Original-directory ensure followed by linked-directory sweep | Pass |
| Windows extended-length ensure followed by original-directory sweep | Pass |
| Independent unswept directory for each case | Pass |
| Successful latch shared across spellings | Pass |
| Unknown identity leaves latch untouched | Pass |
| Restored identity permits subsequent cleanup | Pass |

The reworked tests address both defects in the previous coverage.

- [test_ensure_through_alias_and_once_sweep_both_directions](tests/integration/test_sp4_o9_config_store.py#L483) correctly distinguishes linked parents from supported extended-length paths. Separate directories prevent an earlier successful sweep from masking a later case.
- [test_once_sweep_latch_is_shared_by_every_spelling](tests/integration/test_sp4_o9_config_store.py#L500) introduces a stale digest after consuming the latch, making an erroneous second sweep observable. Its separate identity-recovery case establishes that cleanup remains possible after an inconclusive attempt.

### Full-range assessment

| Area | Result |
|---|---|
| Write-once publication and collision verification | Pass |
| Crash windows and abandoned temporary files | Pass |
| Windows hard-link and sharing semantics | Pass |
| PID reuse and inconclusive liveness checks | Conservative retention |
| Bounded verification and corrupt digest recovery | Pass |
| Physical directory identity and accumulated protection | Pass |
| Daemon materialization and fallback | Pass |
| CX1-1 through CX1-6 | Closed by redesign and replacement coverage |
| CX2 through CX6 | No reopened finding |
| Removed stage modules and remaining dependencies | No dangling dependency identified |
| Removed tests and retained deadline-parsing behavior | Replacement coverage identified |
| Amended design conformance | Pass |
| Changed source files ≤600 lines | Pass, maximum 597 |

### Production versus store API

I found **no remaining demonstrated correctness defect in either the production daemon path or the separately callable store API** under the declared trust boundary.

The documented retention of abandoned own-PID temporary files and exceptional Win32 orphan handles remains a known limitation. Neither establishes a violation of the two stated safety invariants.

### Verification limits

I independently exercised Windows physical-directory identity, extended-length pinned reads, cross-spelling protection, latch sharing and unknown-identity retry using read-only probes with destructive operations mocked.

I did not execute the filesystem-writing pytest suite or a native POSIX run. Graphify’s launcher failed, and automatic approval review rejected the retry. I reviewed the Git ranges and source directly. No files were edited.

This approval covers the reviewed changes. It does not independently certify the pending reseal or full regression gates.

VERDICT: APPROVE