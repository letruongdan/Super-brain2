# SP4 review launch: hard stop and redesign proposal

**Status:** approved by the owner on 2026-12-21 and implemented; see
`docs/reviews/2026-12-21-sp4-review-launch-redesign-fix-note.md`. The text below is the proposal as approved.
**Source:** `docs/reviews/2026-12-21-sp4-final-code-codex-review.md` (reviewed at `2b8c6395`, verdict REQUEST CHANGES).

## Why this is a proposal and not a fix

`background review launch and accounting / 4. Every path to the same invariant: round >= 5 (area total: >= 5)`

Codex reviews #614, #627, #633 and #645 already produced fix rounds for F04-F10 in this area. This review finds the same
class again: the background path does not check what the owner path checks. `.agents/rules/stop-patching-redesign.md`
rule 4 therefore applies.

## Findings checked against the code

| ID | Severity | Result of the check |
|---|---|---|
| S2-01 | P1 | Confirmed by reading. `_prelaunch_gate` runs `recheck_before_send` only on the owner thread; the worker thread uses `verify_worker_launch_barrier`, which never checks the recipient approval, its expiry or provider egress for the lineage. |
| S2-02 | P1 | Confirmed by reading. When `inv.utc_day != today` the barrier only needs one free slot today. Neither the barrier nor settlement moves the reservation to today, so today's count misses this launch. |
| S2-03 | P1 | Confirmed by reading. `_worker` turns every exception into `spawned=False`. Settlement then records a complete usage of 0, also when the host had run and only the cleanup failed. |
| S2-04 | P2 | Confirmed by reading; Codex also reproduced it. `_pending` and `_thread` are published before `start()`, so a failed start leaves a thread that cannot be joined and a reservation that is never settled. |
| S2-05 | P2 | The missing check is confirmed: the barrier does not verify the running lease. No reachable interleaving is proven. |

## Cause

There are two implementations of one decision, "may this review be sent now". The owner path has the complete one. The
worker path has a second, hand-written copy in SQL that has to be extended for every new condition. S2-01, S2-02 and
S2-05 are conditions missing from the copy.

Adversary: none. These are ordinary races between time, policy changes and the daemon's own threads.

## Proposal: one decision, made by the owner thread

1. **Ask the owner.** Right before `Popen` the worker posts a launch request and waits. `DaemonReviewWorker.step`, on the
   owner thread, answers it with the existing complete gate. The answer is a refusal when the daemon is stopping, after a
   restore, or when the wait times out.
2. **Delete the copy.** `verify_worker_launch_barrier`, its port method and its adapter are removed.
3. **Check the lease there.** The gate also requires the running lease, with the check that reservation already uses.
4. **A changed UTC day refuses the launch.** The job ends as not started and yesterday's reservation is released. No
   reservation is moved between days at this point.
5. **Granted means spawned.** After a grant, any exception is settled as spawned, counted and unknown cost. If `Popen`
   itself then fails, one use is counted although nothing ran; that is the safe direction.
6. **Start the thread before publishing it.** If the start fails, the job is settled as not started.

No new table, marker or registry. The launch request lives in memory and ends with the worker. A few milliseconds remain
between the owner's answer and `Popen`; a policy change inside that window is not seen.

## Alternatives

- **Extend the SQL copy** with recipient, day and lease checks. Smaller diff, but it keeps the cause. Rejected by the rule.
- **Remove background review** for SP4. A killed session would then only leave the pending fallback. Simplest, but it
  drops the draft path that the specification describes.
- **Accept the risk.** S2-01 can send material to a recipient whose approval has just expired; S2-02 can exceed the
  daily cap by one; S2-03 can report no cost for a call that was made.

## Tests before the code

One failing test per finding through the real daemon worker: approval expiring between preparation and launch, provider
egress withdrawn, UTC midnight after reservation, cleanup failure after a spawn, failed thread start followed by
shutdown, and a cancelled job. The existing F04-F10 tests stay and must pass unchanged.

## Second change: Claude Code with its default account instead of OpenRouter

Owner instruction, 2026-12-21: use Claude Code with its default model and stop using OpenRouter. This replaces the entry
"Anthropic direct: not probed, not authorised" in `docs/notes/2026-12-05-sp4-0-o9-and-decisions.md`.

It is a code change, not only a setting. The O9 probe, the M2 driver and the account check accept only an OpenRouter URL
and token, and the review host runs in an isolated home that does not contain the user's login. Copying the login
file there is not proposed: a token refresh in the copy could sign the user out. `claude setup-token` creates a separate
token meant for this use, and the owner has to run it. The model has to be fixed to one exact name in the receipt, taken
from the default the host reports.

Both changes alter the build digest. The order is therefore: both changes, review, reseal, local 3B, push, and only then
the native O9/M2 run.
