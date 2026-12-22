# Independent review — REQUEST CHANGES

Reviewed exactly `69373651..94aed3af`, covering commits `8595232f` and `94aed3af`. Read-only review, with no network calls, model calls, test execution or repository changes.

I found **four P1 findings and four P2 findings**. Six are confirmed by code inspection, and two require targeted reproduction.

The hard-stop rule was absent from this worktree. I read its copy in the main repository checkout. Graphify's launcher failed, so I used the diff and the relevant source files directly.

## Part 1 — Review launch redesign

### Previous findings

| Finding | Assessment |
|---|---|
| S2-01 | **Partially closed.** Recipient approval and egress are rechecked, but the gate still evaluates previously prepared provenance. |
| S2-02 | **Closed.** A reservation from another UTC day is refused. |
| S2-03 | **Closed for the reported failure.** Runner exceptions retain the invocation and unknown cost across all three callers. |
| S2-04 | **Closed.** Failed thread startup is settled before publication. |
| S2-05 | **Closed.** The shared gate checks the running lease through `JobRecord.matches`. |

The worker and both synchronous entry points share `run_prepared_review_subprocess`. The condition variable also handles ordinary wake-before-wait, generation changes and spurious wake-ups correctly. I found no unconditional deadlock in that mechanism.

### R3-01 — P1 — CONFIRMED — A late owner answer can authorize launch

**Locations:** `src/superbrain/composition/_daemon_review_worker.py:87–104,106–121`  
**Test:** `tests/integration/test_sp4_review_launch_owner_gate.py:305–316`

`Condition.wait_for()` does not establish that the answer arrived before the deadline. The request records neither an absolute deadline nor the time of the answer.

Concrete failure:

1. The worker publishes its final launch request.
2. The owner begins checking it.
3. The 30-second deadline passes while the worker is descheduled or waiting to reacquire the condition lock.
4. The owner acquires the lock first and publishes a grant.
5. The worker observes `request.answered == True` and accepts the grant.

The notification callback also runs before the timed wait begins.

The new timeout test joins the worker before driving the owner again. It exercises an unanswered request, but never an owner answering concurrently with expiration.

**Invariant:** A launch requires an affirmative decision delivered within the permitted decision interval.

**Lenses:** 5, 7, 10, 11.

**Adjacent variants:** Slow owner gate, delayed notification callback, owner response exactly at cutoff, delayed lock reacquisition, and timeout during the second launch request.

The fix note's line 71 claim that a late answer has no effect is too strong.

### R3-02 — P1 — CONFIRMED — Shutdown can authorize an outstanding launch

**Locations:** `src/superbrain/composition/_daemon_review_worker.py:106–121,159–165`  
**Supporting locations:** `src/superbrain/application/owner_loop.py:335–347,507–519`, `src/superbrain/composition/_daemon_session.py:494–496,517–524`, `src/superbrain/composition/_daemon_session_work.py:234–241`

`step()` answers outstanding launch requests before consulting its `is_stopping` argument.

There is a production interval between `session.mark_stopping()` and `_review_worker.begin_stop()`. The latter happens after the listener, authorization gate, bridge admissions, claim gate and doctor shutdown operations.

Concrete failure:

1. A worker is waiting for its final launch decision.
2. The stopping thread marks the session stopping.
3. Before worker shutdown is signalled, the owner executes `step(..., is_stopping=True)`.
4. `_answer_launch_request()` sees the worker's independent `_stopping` flag still false.
5. The worker receives the grant and launches.

This occurs before the owner's answer and therefore falls outside the accepted answer-to-`Popen` gap.

**Invariant:** Once daemon shutdown has been declared, no outstanding request may receive new launch authority.

**Lenses:** 4, 5, 6, 10.

**Adjacent variants:** Stop during gate execution, blocked listener closure, drain-only owner iterations, shutdown overrun and concurrent restore.

### R3-03 — P1 — PLAUSIBLE — Deleting the SQL barrier weakens exact provenance binding

**Locations:** `src/superbrain/application/_skill_review_exec.py:324–344`, `src/superbrain/domain/improvement/review_input.py:542–549`, `src/superbrain/application/_skill_review_context.py:203–223`  
**Supporting locations:** `src/superbrain/storage/_skill_review_fence.py:245–286,289–318`, `src/superbrain/storage/_skill_review_provenance.py:377–397,537–563`

The new gate reloads `gate_cands`, but `recheck_before_send()` reevaluates `selected.candidate`, which belongs to the previously prepared job. The fresh candidates contribute to the internal-token pool. They are not required to contain each selected item with unchanged provenance.

The deleted barrier additionally supplied `task_id` and `session_ref` when checking each pinned event's ACL and expiry. The shared policy-view calls omit those parameters.

Concrete candidate failure:

1. A prepared review contains two eligible events.
2. One event loses its task association, or the task acquires unknown/additional lineage, while another event remains eligible.
3. The freshly loaded snapshot still reports review material.
4. The old selected candidate retains its original lineage. Its underlying event and holder remain readable.
5. The gate can authorize the original outbound bytes without establishing their current task association or complete current lineage.

The weaker check is visible in the code. I have not established which ordinary production operation can produce every proposed state transition.

**Invariant:** Every transmitted item must remain bound to the approved task, session, exact source and complete current lineage.

**Lenses:** 2, 4, 6, 8.

**Adjacent variants:** Newly unknown lineage, added source with disabled egress, removal of one of several selected events, changed exposure evidence, and shared-digest events.

### R3-04 — P2 — CONFIRMED — The regression suite does not exercise the final runner gate

**Locations:** `tests/integration/test_sp4_review_launch_owner_gate.py:79–89,121–223`, `tests/support/sp4_remed_fixtures.py:533–557`  
**Production locations:** `src/superbrain/application/_skill_review_finish.py:165–197`, `src/superbrain/adapters/harness/review_profile.py:403–432`

There are two decision points:

1. The outer gate before entering the runner.
2. The callback invoked by the guarded runner immediately before spawning.

The new tests mutate state after preparation, before the outer gate. `SpyReviewRunner.run()` records the prompt and invokes its scripted behavior without calling `request.prelaunch_gate`.

Consequently, removing the second gate from this execution path would leave the new approval-expiry, midnight and cancellation tests passing.

**Invariant:** Regression evidence must demonstrate authorization at the last external-effect boundary.

**Lenses:** 4, 8, 10.

**Adjacent variants:** Expiry during executable verification, cancellation during settings pinning, midnight between the two decisions, restore while awaiting the second answer, and shutdown after runner entry.

## Part 2 — Claude Code account

### R3-05 — P1 — PLAUSIBLE — Native M2 task launches do not enforce the approved account

**Locations:** `scripts/_m2_helpers.py:383–402,840–883,897–913,977–992`  
**Supporting locations:** `scripts/rehearse_m2.py:2301–2307,2543`

The guarded review path binds the settings to the receipt. The separate native Claude MCP task launches reconstruct their settings by rereading the account file, without receiving or comparing the approved account digest.

Both subprocess calls also inherit the parent environment and select local settings sources.

Concrete failure:

1. Native M2 verifies account A and constructs the O9 review context.
2. The settings file changes to account B before a subsequent Claude MCP task.
3. `_build_claude_mcp_cmd()` stages account B without comparing it to the original receipt.
4. The task launches under the newly supplied credentials if Claude accepts those settings.

The missing comparison is confirmed. Actual credential precedence and the resulting native account require host-level verification, which was excluded from this review.

**Invariant:** Every native task entrusted with the approved rehearsal material must retain the approved recipient and account identity throughout the run.

**Lenses:** 4, 6, 8, 9.

**Adjacent variants:** Ambient API credentials, alternate provider variables, local settings overrides, token rotation between normal and killed tasks, and a different account with the same provider and model.

### R3-06 — P2 — CONFIRMED — The documented settings file cannot reproduce the probe's configuration digest

**Locations:** `scripts/probe_o9_hosts.py:1133–1138,1959–1966`, `src/superbrain/adapters/harness/_receipt_verify.py:173–200,330–336`, `src/superbrain/adapters/harness/_profile_digest.py:144–159`  
**Tests:** `tests/support/sp4_remed_fixtures.py:214–223`, `tests/integration/test_sp4_remed_a_o9_daemon.py:280–310`

The account change note documents three environment keys. With precisely those three keys:

- The probe adds `ANTHROPIC_SMALL_FAST_MODEL` and `CLAUDE_CODE_SUBAGENT_MODEL`.
- M2 also adds both keys.
- The product receipt resolver preserves the original three-key mapping.

Both additional model keys participate in `profile_config_digest`. The product therefore cannot reproduce the probe's digest from the documented configuration and refuses the runtime specification.

The compiled-host fixture conceals the mismatch by writing all five keys beforehand. The three-key probe test only checks the loader.

**Invariant:** A valid configuration accepted by O9 must reproduce the same approved effective configuration in the product and M2.

**Lenses:** 4, 7, 10, 11.

**Adjacent variants:** Top-level `model` fallback, explicitly supplied auxiliary models, whitespace normalization, optional budgets and rotation of only the token.

### R3-07 — P2 — CONFIRMED — Probe and M2 silently discard conflicting credentials

**Locations:** `scripts/probe_o9_hosts.py:1099–1138`, `scripts/_m2_helpers.py:385–402`  
**Documentation:** `docs/reviews/2026-12-21-sp4-claude-default-account-change-note.md:39–41,55`

The product checks every recognized token in the supplied environment. The probe and M2 loaders extract their preferred token and construct a new mapping that discards competing credential keys.

For example, a file containing the correct first-party URL, model, OAuth token A, and `ANTHROPIC_API_KEY` B passes these loaders. The compiled product path rejects that same file.

The helper-level test for competing credentials does not exercise either loader.

I found no evidence that the discarded second token is transmitted by these loaders. The confirmed defect is inconsistent admission and the false claim that a second token always refuses before launch.

**Invariant:** Every component must agree on whether a credential configuration is admissible before external execution.

**Lenses:** 4, 6, 7, 10, 11.

**Adjacent variants:** `ANTHROPIC_AUTH_TOKEN`, case variants, duplicate JSON keys, non-string credential values and multiple credentials with identical text.

### R3-08 — P2 — CONFIRMED — The account note overstates settings-file protection

**Locations:** `scripts/probe_o9_hosts.py:1073–1078`, `scripts/_m2_helpers.py:383–385`  
**Documentation:** `docs/reviews/2026-12-21-sp4-claude-default-account-change-note.md:57`

Both loaders use ordinary `Path.read_text()`. The product uses `resolve_pinned_file_and_bytes()`.

A linked `superbrain-review.json` can therefore supply credentials to the probe or M2 even though the product rejects the same linked file. The change note explicitly states that the pinned reader is used and links are refused.

**Invariant:** Credential-source identity protections claimed for native execution must hold at every credential-loading entry point.

**Lenses:** 4, 9, 10, 11.

**Adjacent variants:** Symlinked file, junction parent, replacement between context creation and task launch, and link migration between probe and product.

## Token confidentiality and accounting

I verified the following positive properties in the reviewed code:

- The OAuth token key is included in `_SECRET_ENV_KEYS` and excluded from the published profile configuration digest.
- First-party and OpenRouter account identities use separate digest prefixes.
- The product requires the exact first-party endpoint when an OAuth token is supplied.
- The probe's receipt construction uses account identity and fixed observation codes.
- M2 adds the OAuth credential to its explicit redaction list.
- The shared runner-exception handler conservatively retains quota and unknown cost.

I did not establish a direct plaintext token leak into a published receipt or log. The account digest and private file-integrity hashes remain credential-dependent by design.

The accepted pre-spawn exception accounting, cancelled-job reconciliation and answer-to-`Popen` gap are excluded from the findings.

## Sign-off

The launch redesign improves the original duplicated authorization mechanism considerably. Approval remains blocked by the cutoff and shutdown races, the unresolved provenance regression, and the inconsistent native account configuration paths.

The repository's hard-stop rule applies to the recurring launch and accounting findings. They should return to the owner for a design decision before another remediation cycle.

VERDICT: REQUEST CHANGES