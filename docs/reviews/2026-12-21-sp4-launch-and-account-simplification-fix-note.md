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
| R3-04 | A test of a launch rule must reach the last check before the launch. | The spy runner calls the gate it is given, like the real runner. Each change of state is made before the first and before the last check. |

**Sibling sweep.** The gate is one function for the worker, `execute_review_job_op` and
`process_service_next_queued_review`; the item comparison is inside it. Waiting without a limit: a stop and a restore both
wake the worker; the owner's join at shutdown keeps its own limit; the thread is a daemon thread, so a dead owner cannot
keep the process alive. Completed results during a stop: discarded as before, through the same flag. Repeated
`begin_stop()` calls only move the generation of a worker that is already stopped. A stop declared while the gate is
running can still be followed by the launch for milliseconds; the owner accepted that class of gap.

## Claude account settings

| ID | Invariant | Change |
|---|---|---|
| R3-05 | Every M2 task runs on the account and model the receipt names. | Settings are read once, checked against the receipt and passed to both launches. The child environment has no `ANTHROPIC*` or `CLAUDE*` variable. |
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
| 10. Evidence and oracles | fixed here | R3-02 and R3-03 failed on the old code. Of ten broken variants nine are caught. The tenth, without the first check, is equivalent: the last check refuses the same cases. |
| 11. Documents agree | fixed here | The earlier notes are corrected where they were wrong. |

## Verification

- 3.14: launch 31; Stream A 16; Stream D and M2 25; host profile 147; native probe, G2, Stream B and review input 53;
  architecture and config store 436 passed, 4 skipped.
- 3.11: launch, Stream A, M2, admission and commit/restore 104.
- `ruff`, `mypy --strict`, `lint-imports` clean.
- The launch test file is now 15 500 ms with 31 cases; its reference and shard weight are updated by the existing rule.
- Pending: Codex confirmation, reseal, local 3B, hosted run, native run with a real token.
