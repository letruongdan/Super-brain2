# SP7 steps 4 and 5: tool calls and token numbers of OpenCode and Antigravity

Areas `agent capture` (new) and `doctor privacy rescan` (round 3, area total 3, finding F214). Design:
[SP7](../superpowers/specs/2027-01-01-sp7-design.md), section 9.

**Adversary:** none new. The hook runs as the user and reads what the host already wrote. A program that could forge an
event or a transcript can write to the queue itself. What is guarded against is a wrong number or outcome taken for a
fact, and words of the user that were never meant to be stored.

**What is new**

- `agent_events.py`: each host's event in the field names of a Claude Code hook. An outcome that is not stated stays
  unknown.
- `agent_usage.py`: the numbers of a request, under one meaning: input without cache, output with reasoning.
- `opencode_plugin.py`: the plugin file. It never throws and gives up after 8 seconds.
- `READABLE_TOOLS`: the one list of tools whose notifications say how a command ended. Lessons and the session report
  use it.
- `COST_TOOLS`: the one list of tools in `brain report cost`; what is incomplete is counted for each tool.

## F214

**Invariant.** A name that the brain itself makes up is never a reason for the doctor to suspect a secret.

**Sibling sweep.** Other names that the brain makes: paths (already excepted), `sha256:` digests and UUIDs (not found by
the entropy rule in the doctor's report), `hook-<tool>-<16 hex>` (fixed here, for all four tools). Only the search for
random text skips the name; every rule that knows a form of secret still sees it. Measured before the fix on 2,000 names:
16% to 99% false alarms; after it, none in the four new cases.

## Capture and numbers

**Invariant.** What the brain stores about a tool call or a request is what the host stated, in one meaning for each
field, or it is unknown.

**Sibling sweep**

| Place that names tools | Result |
|---|---|
| `HOOK_HARNESSES`, hook entry, config digest, drain of the queue, hook command builder | fixed here: all connectable tools |
| Lessons (`_lesson_work`), `report sessions` | fixed here: `READABLE_TOOLS`. Codex stays out: it states no outcome |
| `report cost`: SQL, status, incomplete records, text | fixed here: `COST_TOOLS` |
| `_session_answer` | checked, fine: only Claude Code reads an answer; the shim fills in the session for the others |
| `host_version`, layer 2, unattended review | on purpose not: out of scope of SP7 |

**Lens**

| Lens | Result |
|---|---|
| 1 Crash between two steps | holds: the queue is written as before; a hook that dies loses one event, which shows as a gap or not at all |
| 2 Restore | holds: no new stored state |
| 3 Old binaries and data | holds: no schema change. An older brain stores the new records and leaves them out of its reports. The command line and the running brain must be of one version for `report cost`, as they are after an install |
| 4 Every path | fixed here: see the sweep |
| 5 Concurrency | holds: parallel calls are paired by the call id; the plugin sends the numbers one after the other |
| 6 Authority | holds: captured words are data. Nothing here approves, and the guard hook of Antigravity is unchanged |
| 7 Fail closed on the unknown | fixed here: no exit code, no number, a cut or growing transcript, five zeros and a missing model all stay unknown |
| 8 What actually left | holds: nothing. The user's last message, which Antigravity adds to every event, and the text of a transcript are dropped before the queue; the rest passes the privacy filter |
| 9 The world outside the daemon | holds: a slow, missing or failing host program never fails a call. Bounds: 8 MiB of a transcript, 500 requests in a record, the deadline of the hook, 8 seconds in the plugin |
| 10 Evidence and oracles | holds: the meaning of each number was checked against real runs, and what was not run is named in the design. The F214 cases fail without the fix; the plugin and the generated files run in the tests, down to the queue |
| 11 The document agrees with itself | fixed here: runbooks, design and the follow-up list say what each tool gives |

**Known limits.** On Windows `%NAME%` in a path of the install is expanded by `cmd`. `patch` of OpenCode is stored as a
call but not counted as an edit inside the checkout. Antigravity reports 1 for every exit code that is not 0.
