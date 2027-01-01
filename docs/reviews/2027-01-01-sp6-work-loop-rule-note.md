# Work loop rule, `--help`, and a daemon that outlives a shortage

Three small changes found by the closing runs of SP6 step 4.

## 1. The rule agents read (`SKILL_LOOP_RULE_TEXT`)

Real tasks given to Claude Code and Codex on the owner's PC: 2 of 5 sessions never called the brain, and one asked for
so short an answer that every lesson was cut. The old text said to "check skills at 3 moments", which reads as advice
for someone looking for a skill.

Comparison on trial stores that began empty, 2027-01-01, three short real tasks, 3 sessions per tool and text, scoring rule written first:

| | Old text | New text |
|---|---|---|
| `prepare_task` before other work | 0 of 6 | 6 of 6 |
| Outcome recorded | 1 of 6 | 6 of 6 |
| `context_budget_tokens` sent | 2 of 6 | 0 of 6 |
| Lessons written | 1, useful | 7: 2 useless, 1 near duplicate |
| Skills written | 0 | 0 |

Claude Code cost about 16% more with the new text, Codex did not. Limits: few sessions, and one old-text session whose
stand had stopped before it could record (at best 2 of 6). Neither text made an agent write a skill.

Changed after the comparison, so not measured: "only what someone on a different task will need" (because of the useless
lessons); the `continue_call` of a handoff; `search_knowledge` among the tools to load; wrong lessons are named in
`submit_episode`, where the contract takes them, and helpful ones in `record_outcome`. The unused constant
`SKILL_LOOP_MOMENTS` is removed.

The owner chose the new text on 2027-01-01; area `tool contract shown to agents` is past its stop, so nothing else there
was changed. Connected repositories become outdated and need one `brain bootstrap --outdated`.

## 2. `brain <command> --help`

It answered `invalid_input`. It now prints the usage lines and starts nothing. `--help` anywhere in the arguments wins,
so a command that would change something is only explained.

## 3. `accept` fails for want of resources

**Invariant.** A shortage that passes must not end the daemon.
**Seen.** 2026-12-27 18:49 (+07): `WinError 10055` at `accept`; the real daemon stopped and stayed down until 2027-01-01.
**Change.** For a fixed list of such errors, and for `MemoryError`, the loop logs, waits half a second and tries again,
until the daemon is stopped. It logs the 1st, 2nd, 4th, 8th... failure in a row, so a long shortage does not push older
incidents out of the log. Any other error stops it, such as 10038 when the listener is gone. A connection whose
worker can't start is let go and its slot freed.
**Found in our own check of the first version (round 1 of area `daemon accept loop`, total 1).** A `MemoryError` left the
loop but not the daemon: it looked alive and answered nobody. Invariant: whatever leaves the accept loop is either waited
out or stops the daemon. Swept: `accept`, building and starting the worker, every other exception in the loop. Not
covered: releasing a connection while memory is short (F200).
**Sibling sweep.** `review_web/server.py` has its own accept loop: it lives for one review and is started by the owner,
left as it is. Background work that raises `MemoryError` still
ends the owner loop, and nothing restarts a stopped daemon: F200.
**Test changed.** The shutdown test used `ECONNABORTED` as its crash; that error is now waited out, so it uses `EBADF`.

## Lenses

| Lens | 1 | 2 | 3 |
|---|---|---|---|
| 1 crash between steps | n/a, text | n/a, writes nothing | holds, no state |
| 2 restore and rollback | n/a | n/a | n/a, no stored state |
| 3 old binaries and data | holds, old text is reported as outdated | n/a | n/a |
| 4 every path | holds, both tools use one constant | holds, every command is tested | sweep above |
| 5 concurrency, shutdown | n/a | n/a | holds, a stop signal ends the wait; `quiesce` alone waits out the half second |
| 6 authority | holds, "never approve your own changes" kept | holds, runs before parsing and starts nothing | n/a |
| 7 limits and unknown | n/a | holds, unknown command still `invalid_input` | holds, unlisted errors stop it |
| 8 what left | holds, no private text | n/a | holds, a fixed message; the incident log adds the error number |
| 9 outside world | holds, files change only after the owner signs | n/a | fixed here |
| 10 evidence | limits above | holds, mutation: no child process may start | holds, both directions tested |
| 11 documents agree | deferred work F200 to F202 | n/a | F200 |

## Independent review of 642e40b6 (agy, read-only; Codex had no credits): 10 findings

| Finding | Answer |
|---|---|
| The rule sent wrong lessons to `record_outcome`, which has no field for them | Fixed. Invariant: the rule names the channel the contract accepts. Sweep: every tool and field the three rule paragraphs name was compared with the schema |
| `MemoryError` leaves a daemon that answers nobody, or a slot taken for good | Fixed, section 3. Area `daemon accept loop`, lens 7: round 1 (area total: 1) |
| A listed error that never ends is retried for ever, one line a second | Log lines thinned out. It still retries: stopping would not help, since nothing restarts `serve` (F200) |
| Two failures at startup use up the ready wait | The wait is half a second now, so four do |
| `winerror` 14 missing; a peer that left costs new clients the same wait | 14 added. The half second is accepted |
| `quiesce` does not wake the wait | Accepted: the default grace is 5 s. Table corrected |
| The code comment and the note claimed too much | Corrected |
| `--help` after wrong words prints usage, exit 0 | Accepted: nothing runs |
| Usage lines | Agree with the parser |
| `continue_call` and `search_knowledge` missing in the rule | Added. A `skill_draft` can't go with a handoff in one call; the refusal names the field in its hint, not the way out (F203) |

## Second review, 642e40b6..3e93e63f (agy): 9 findings, `daemon accept loop` / lens 7 round 2 (area total: 2)

Fixed: a quiet poll now ends a row of failures, so a later shortage is logged again; the "will retry" line may itself
find no memory without ending the daemon (invariant as in section 3; sweep: the only log call on that path). Tests now
also check the slot count, the sockets and `winerror` 14. Recorded in F200: a shortage while a connection is taken or
released, and no log line for a worker that can't start. No change: the flag set without the lock (the stop event follows
at once); `get_artifact` is not in the rule's list of tools to load.
