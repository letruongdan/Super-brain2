## Review summary

Reviewed `b0d5d2ff..72f123d3` and the cumulative product diff `69373651..72f123d3`.

**Five findings closed, one remains open.** No additional P1/P2 product defects identified. R4-06 and the other owner-accepted risks are excluded.

Read-only inspection. No tests, network requests or model calls executed. Graphify's launcher failed, so I inspected the Git diffs and referenced files directly.

## 1. Previous findings

| ID | Status | Evidence |
|---|---|---|
| R4-01 | **CLOSED** | `_m2_helpers.py:475–478,509–520,561` verifies and returns the same settings. `rehearse_m2.py:2301,2546,3375` passes that mapping to both launches without rereading it. |
| R4-02 | **CLOSED** | `_m2_helpers.py:847–848` disables additional settings sources. `test_sp4_m2_rehearsal.py:264–295` checks the empty argument and filtered environment for both launch paths. |
| R4-03 | **CLOSED** | `test_sp4_remed_a_o9_daemon.py:268–295` exercises the production runner, withdraws policy inside it, and requires `blocked_by_policy` with zero recorded spawns. Removing the production callback defeats these assertions. |
| R4-04 | **CLOSED** | `test_sp4_review_launch_owner_gate.py:88–115,201–245,258–263,370–411` requires scheduled mutations to execute, distinguishes receipt failure from quota failure, and adds an unchanged two-item positive control. |
| R4-05 | **OPEN** | The new test establishes receipt-to-command-builder continuity. The orchestration that selects settings for both actual task launches remains untested. See below. |
| R4-07 | **CLOSED** | The fix note at lines 21, 34 and 57 corrects all three historical claims. Lines 91–92 explicitly acknowledge the remaining orchestration coverage gap. |

## 2. Outstanding finding

### R4-05 — P2 — CONFIRMED — Receipt-to-task orchestration remains outside the regression oracle

**Locations**

- `tests/integration/test_sp4_remed_d_m2.py:124–144`
- `tests/integration/test_sp4_m2_rehearsal.py:264–295`
- `scripts/rehearse_m2.py:2301–2307,2546,3375`
- `docs/reviews/2026-12-21-sp4-launch-and-account-simplification-fix-note.md:91–92`

**Concrete failure scenario**

1. Keep `build_native_o9_review_context()` and both launch helpers unchanged.
2. In `_run_m2_rehearsal_inner()`, substitute a different valid settings mapping at either task call, for example by overriding the verified output budget.
3. The new receipt test still passes because it supplies `claude_env` directly to `_build_claude_mcp_cmd()`.
4. The parametrized launch test still passes because it independently supplies its own dictionary directly to each helper.
5. The affected native task receives settings different from those verified against the receipt.

The production wiring is currently correct by inspection. The original regression scenario remains undetected by the tests. The fix note explicitly acknowledges this limitation.

**Invariant** — Regression evidence must establish that each task launched by the native orchestration receives the configuration verified against its receipt.

**Review lenses** — 4 (every path), 6 (authority and identity), 8 (recipient), 10 (evidence and oracles).

**Adjacent variants** — Normal task only, interrupted task only, budget-only substitution, account rotation between tasks, and replacement of the complete mapping after verification.

**Closure criterion** — Exercise the orchestration with controlled launch boundaries and assert the verified settings at both calls. Independently substituting either call's settings must fail the regression test. This can be demonstrated without a live provider call.

## 3. Additional defects

- **Current commit:** No additional defects identified beyond the incomplete R4-05 remediation.
- **Cumulative `src` diff:** No previously unreported P1/P2 identified.
- **Accepted risks:** Excluded as instructed, including R4-06 and test-duration failures.

The remaining P2 concerns regression evidence. I found no current production settings substitution.

VERDICT: REQUEST CHANGES