# SP4 launch decision and Claude settings: second hard stop, simplification proposal

**Status:** approved by the owner on 2026-12-21 for both parts and implemented; see
`docs/reviews/2026-12-21-sp4-launch-and-account-simplification-fix-note.md`. The text below is the proposal as approved.
**Source:** `docs/reviews/2026-12-21-sp4-launch-and-account-codex-review.md` (reviewed at `94aed3af`, REQUEST CHANGES).

`background review launch and accounting / 5. Concurrency and shutdown: round >= 6 (area total: >= 6)`
`Claude settings loading (probe, M2, product) / 4. Every path to the same invariant: round >= 4 (area total: >= 4)`

The second line counts the earlier O9 rounds on the same loaders (base URL, model pinning, auxiliary model, token budgets).
The OAuth account is new, but it was added to loaders with that history, so the count is not reset.

## Findings checked against the code

| ID | Codex | Checked | Note |
|---|---|---|---|
| R3-01 | P1 | true, P3 in effect | A late grant can be accepted. The gate is evaluated when the owner answers, so the grant is still fresh. The note's sentence is false. |
| R3-02 | P1 | true | The owner can grant between `mark_stopping()` and the worker's own `begin_stop()`. |
| R3-03 | P1 | gap true, reachability not shown | The gate does not compare prepared items with the freshly loaded ones. The deleted check bound task and session per event. |
| R3-04 | P2 | true | The spy runner never calls the second gate, so no test covers it. |
| R3-05 | P1 | true | M2 task launches reread the file and inherit the parent environment. |
| R3-06 | P2 | true | With the documented three keys, the product computes another digest and refuses every review. |
| R3-07 | P2 | true | Probe and M2 drop a second credential silently; the product refuses it. |
| R3-08 | P2 | true | Probe and M2 follow links; the note says links are refused. |

## Proposal A: launch, fewer states

1. **Remove the 30-second limit** and its refusal reason. The worker waits until the owner answers, stops or restores. No
   deadline means no late answer. Shutdown already joins the worker with its own limit.
2. **One stopping signal.** `step()` receives `is_stopping`; when it is true it stops the worker before anything else, so
   no request is answered. A stop declared while the gate runs stays possible for milliseconds, the class of gap the owner
   already accepted.
3. **Compare, do not re-derive.** The gate requires every prepared item to be present, unchanged, in the items it has just
   loaded for that task and session. Anything else refuses. This replaces the per-event check that was deleted.
4. **Tests at the last boundary.** The spy runner calls the gate it is given, as the real runner does, and each existing
   change of state is also made between the two calls.

## Proposal B: one reader for the Claude account file

One function reads `superbrain-review.json` with the pinned reader and returns the exact settings bytes. Probe, product
and M2 use those bytes unchanged. It accepts the three documented keys and the two optional budgets, and refuses anything
else, including a second credential. It adds the auxiliary model keys itself, so all three get the same digest.
M2 task launches receive the bytes already verified against the receipt, and a child environment without `ANTHROPIC_*`
and `CLAUDE_*` variables. The first-party branches added to the two script loaders are removed.

## Alternatives

- **Remove background review launch.** Run reviews only on the owner thread. Simplest, but one review can block the daemon
  for its whole deadline.
- **Accept the risks.** Possible for R3-01. Not recommended for R3-02, R3-05 and R3-06; R3-06 makes the feature unusable.

## After approval

Tests first, then code, fix note with all 11 lenses, one Codex confirmation, reseal, local 3B, push.
