# Work loop rule, `--help`, and a daemon that outlives a shortage

Three small changes found by the closing runs of SP6 step 4.

## 1. The rule agents read (`SKILL_LOOP_RULE_TEXT`)

Real tasks given to Claude Code and Codex on the owner's PC: 2 of 5 sessions never called the brain, and one asked for
so short an answer that every lesson was cut. The old text said to "check skills at 3 moments", which reads as advice
for someone looking for a skill.

Comparison on a store copy, 2027-01-01, three short real tasks, 3 sessions per tool and text, scoring rule written first:

| | Old text | New text |
|---|---|---|
| `prepare_task` before other work | 0 of 6 | 6 of 6 |
| Outcome recorded | 1 of 6 | 6 of 6 |
| `context_budget_tokens` sent | 2 of 6 | 0 of 6 |
| Lessons written | 1, useful | 7: 2 useless, 1 near duplicate |
| Skills written | 0 | 0 |

Claude Code cost about 16% more with the new text, Codex did not. Limits: few sessions, stores that began empty, and
one old-text session whose stand had stopped before it could record (at best 2 of 6). The sentence "only what someone on
a different task will need" was added after the comparison, because of the useless lessons, and is not measured. Neither
text made an agent write a skill.

The owner chose the new text on 2027-01-01; area `tool contract shown to agents` is past its stop, so nothing else there
was changed. Connected repositories become outdated and need one `brain bootstrap --outdated`.

## 2. `brain <command> --help`

It answered `invalid_input`. It now prints the usage lines and starts nothing. `--help` anywhere in the arguments wins,
so a command that would change something is only explained.

## 3. `accept` fails for want of resources

**Invariant.** A shortage that passes must not end the daemon.
**Seen.** 2026-12-27 18:49 (+07): `WinError 10055` at `accept`; the real daemon stopped and stayed down until 2027-01-01.
**Change.** For a fixed list of such errors the loop logs, waits one second and tries again, until the daemon is stopped.
Any other error still stops it, such as 10038 when the listener is gone.
**Sibling sweep.** `review_web/server.py` has its own accept loop: it lives for one review and is started by the owner,
left as it is. A connection worker that can't start is already released. Background work that raises `MemoryError` still
ends the owner loop, and nothing restarts a stopped daemon: F200.
**Test changed.** The shutdown test used `ECONNABORTED` as its crash; that error is now waited out, so it uses `EBADF`.

## Lenses

| Lens | 1 | 2 | 3 |
|---|---|---|---|
| 1 crash between steps | n/a, text | n/a, writes nothing | holds, no state |
| 2 restore and rollback | n/a | n/a | n/a, no stored state |
| 3 old binaries and data | holds, old text is reported as outdated | n/a | n/a |
| 4 every path | holds, both tools use one constant | holds, every command is tested | sweep above |
| 5 concurrency, shutdown | n/a | n/a | holds, the wait ends when the daemon stops |
| 6 authority | holds, "never approve your own changes" kept | holds, runs before parsing and starts nothing | n/a |
| 7 limits and unknown | n/a | holds, unknown command still `invalid_input` | holds, unlisted errors stop it |
| 8 what left | holds, no private text | n/a | holds, a fixed message; the incident log adds the error number |
| 9 outside world | holds, files change only after the owner signs | n/a | fixed here |
| 10 evidence | limits above | holds, mutation: no child process may start | holds, both directions tested |
| 11 documents agree | deferred work F200 to F202 | n/a | F200 |
