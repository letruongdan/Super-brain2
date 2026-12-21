# SP4 launch decision and Claude settings: simplification fix note

**Findings:** R3-01 to R3-08 in `2026-12-21-sp4-launch-and-account-codex-review.md`.
**Design:** `../superpowers/specs/2026-12-21-sp4-launch-and-account-simplification-proposal.md`, approved by the owner on
2026-12-21 for both parts after the hard stop.

`background review launch and accounting / 5. Concurrency and shutdown: redesign after round >= 6 (area total: >= 6)`
`Claude settings loading (probe, M2, product) / 4. Every path to the same invariant: redesign after round >= 4 (area total: >= 4)`

A further finding in either area goes to the owner before any fix.

**Adversary:** none. The cases are ordinary timing, a changed file and a changed policy.

## Launch

| ID | Invariant | Change |
|---|---|---|
| R3-01 | A launch uses a decision that is current when it is given. | The 30 s limit and its refusal reason are deleted, so no answer can be late. The gate reads state when the owner answers. |
| R3-02 | After the daemon declares a stop, no launch is granted. | `step(is_stopping=True)` stops the worker before it does anything else. The two separate `is_stopping` checks are gone. |
| R3-03 | Only items this task still holds, unchanged, are sent. | The gate refuses unless every prepared item equals one it has just loaded. |
| R3-04 | A test of a launch rule must reach the last check before the launch. | The spy runner calls the gate it is given, like the real runner. Each change of state is made before the first and before the last check (enforced by the test only since R4-04). |

**Sibling sweep.** The gate is one function for the worker, `execute_review_job_op` and
`process_service_next_queued_review`; the item comparison is inside it. Waiting without a limit: a stop and a restore both
wake the worker; the owner's join at shutdown keeps its own limit; the thread is a daemon thread, so a dead owner cannot
keep the process alive. Completed results during a stop: discarded as before, through the same flag. Repeated
`begin_stop()` calls only move the generation of a worker that is already stopped. A stop declared while the gate is
running can still be followed by the launch for milliseconds; the owner accepted that class of gap.

## Claude account settings

| ID | Invariant | Change |
|---|---|---|
| R3-05 | Every M2 task runs on the account and model the receipt names. | Settings are checked against the receipt and passed to both launches (read once only since R4-01, see below). The child environment has no `ANTHROPIC*` or `CLAUDE*` variable. |
| R3-06 | A file that O9 accepts gives the same configuration in the product. | `read_claude_account_settings` is the only reader and derives the auxiliary models. |
| R3-07 | All components agree on which file is valid. | The reader accepts three keys and two optional budgets, exact values only. A second credential, a case variant or a top-level `model` is refused. |
| R3-08 | The credential file is never read through a link. | The reader uses the pinned reader, with a 64 KiB limit. |

**Sibling sweep.** Probe, product receipt resolver, M2 review context, M2 normal task and M2 killed task: all use the one
reader. The first-party branches in the two script loaders are deleted; the OpenRouter loader has its earlier text again.
M2 redaction uses the verified settings, not a new read. Codex tasks do not use this file.
Not covered: the settings copy written for an M2 task stays in the M2 work folder until that folder is removed, as before.

## Lens table

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | holds | No durable step was added or moved. |
| 2. Restore, rollback, migration | holds | A restore still changes the generation and wakes the worker. |
| 3. Version fences | not applicable | No stored format or schema changed. |
| 4. Every path to the invariant | fixed here | One gate and one settings reader. |
| 5. Concurrency and shutdown | fixed here | R3-01, R3-02. |
| 6. Authority, identity, scope | fixed here | R3-03, R3-05. |
| 7. Fail closed | fixed here | An unmatched item, an unknown key or another account refuses. |
| 8. What left, and to whom | fixed here | The items sent are the items just loaded; M2 tasks keep the verified recipient. |
| 9. World outside the daemon | fixed here | Links are refused; inherited provider variables are removed. |
| 10. Evidence and oracles | fixed here | R3-02 and R3-03 failed on the old code. Of ten broken variants nine are caught. The tenth, without the first check, is not caught. The last check still refuses the send, but the job would enter the runner first, and an exception there would count one use. |
| 11. Documents agree | fixed here | The earlier notes are corrected where they were wrong. |

## Verification

- 3.14: launch 31; Stream A 16; Stream D and M2 25; host profile 147; native probe, G2, Stream B and review input 53;
  architecture and config store 436 passed, 4 skipped.
- 3.11: launch, Stream A, M2, admission and commit/restore 104.
- `ruff`, `mypy --strict`, `lint-imports` clean.
- The launch test file is now 15 500 ms with 31 cases; its reference and shard weight are updated by the existing rule.
- Pending: Codex confirmation, reseal, local 3B, hosted run, native run with a real token.

# Last round: R4-01 to R4-07

**Findings:** `2026-12-21-sp4-simplification-codex-confirmation.md`. **Owner decision (2026-12-21):** one last round without
product code changes, and R4-06 accepted as a known risk.

`background review launch and accounting / 10. Evidence and oracles: owner-approved last round (area total: >= 7)`
`Claude settings loading (probe, M2, product) / 4. Every path to the same invariant: owner-approved last round (area total: >= 5)`

| ID | Invariant | Change |
|---|---|---|
| R4-01 | A task uses exactly the configuration that was checked against the receipt. | `build_native_o9_review_context` returns the settings it verified; the second read is deleted. |
| R4-02 | No other configuration source can choose the recipient. | M2 Claude tasks run with an empty `--setting-sources`. On Claude Code 2.1.353 with a made-up token, `local` let a file in the repository change the model; the empty value did not. |
| R4-03 | A boundary test fails when the real boundary stops asking. | A compiled host is run through the real `GuardedReviewRunner`; policy changes inside the runner, and nothing is spawned. |
| R4-04 | A negative test proves that its own change caused the refusal. | `drive()` fails if the change was not made at the intended check. The condition cases, midnight and the item cases also assert the recorded reason. An unchanged two-item job is sent with both items. |
| R4-05 | The tested settings come from the receipt check. | The staged task settings are compared byte for byte with those of the verified context, after the owner's file has changed. |
| R4-06 | A waiting launch gets a decision while the owner works. | **Accepted risk.** The owner thread empties its internal queue before review work. Continuous internal work could delay a review; nothing is sent wrongly, and a stop or a restore still ends the wait. |
| R4-07 | Notes state what was shown. | Three statements above are corrected. |

**Sibling sweep.** Settings readers: probe and product resolve their own copy and compare the configuration digest, so a
changed file refuses. M2 has one read. `--setting-sources` is used only by the shared M2 command builder. The review host
uses `--restricted`, which ignores user, project and local settings. Launch tests that do not use `change_at`: they assert
the settled state directly.
Not shown by a test: that `rehearse_m2` hands this exact value to both tasks in a native run. It is one variable, assigned
once from the verified context; the native run is the evidence.

**Lenses.** 4, 6, 8, 9: fixed here (R4-01, R4-02). 5: accepted risk (R4-06). 10: fixed here (R4-03 to R4-05); six more broken
variants are all caught, including a real runner that skips the gate. 11: fixed here (R4-07). 7: holds, a changed file or an
unknown recipient still refuses. 1, 2, 3: not applicable, no product code, stored state or format changed in this round.

**Verification.** 3.14: Stream D 17; M2, G2 and launch 61; Stream A, B and admission 62; architecture 412 passed, 4 skipped.
3.11: Stream A, launch and M2 58. `ruff` and `mypy --strict` clean.

## Outcome

The last Codex confirmation (`2026-12-21-sp4-last-round-codex-confirmation.md`) closed R4-01 to R4-04 and R4-07 and found no
new P1 or P2 in the product code. Its verdict stays REQUEST CHANGES because of R4-05.

**R4-05, accepted by the owner on 2026-12-21 as a known test gap.** The wiring in `rehearse_m2` is correct by inspection,
but no test would notice if one of its two Claude task calls were given other settings. Whoever changes those two calls
(`run_claude_mcp_task`, `run_claude_kill_mid_task`) must check by reading that both still get `claude_env` from
`build_native_o9_review_context`.
