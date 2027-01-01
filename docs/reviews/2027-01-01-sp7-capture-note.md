# SP7 steps 4 and 5: tool calls and token numbers of OpenCode and Antigravity

Areas `agent capture` (new) and `doctor privacy rescan` (area total 5, redesigned by the owner's choice, finding F214). Design:
[SP7](../superpowers/specs/2027-01-01-sp7-design.md), section 9.

**Adversary:** none new. The hook runs as the user and reads what the host already wrote. A program that could forge an
event or a transcript can write to the queue itself. What is guarded against is a wrong number or outcome taken for a
fact, and words of the user that were never meant to be stored.

**What is new**

- `agent_events.py`: each host's event in the field names of a Claude Code hook. An outcome that is not stated stays
  unknown.
- `agent_usage.py`: the numbers of a request, under one meaning: input without cache, output with reasoning.
- `opencode_plugin.py`: the plugin file. Nothing it does can throw into OpenCode, and each time OpenCode
  waits for it, that is 8 seconds at most.
- `READABLE_TOOLS`: the one list of tools whose notifications say how a command ended. Lessons and the session report
  use it.
- `COST_TOOLS`: the one list of tools in `brain report cost`; what is incomplete is counted for each tool.

## F214

**Invariant.** A name that the brain itself makes up is never a reason for the doctor to suspect a secret.

**Sibling sweep.** Other names that the brain makes: paths (already excepted), `sha256:` digests and UUIDs (not found by
the entropy rule in the doctor's report), `hook-<tool>-<16 hex>` (fixed here, for all four tools). Only the search for
random text skips the name; every rule that knows a form of secret still sees it. Measured before the fix on 2,000 names:
16% to 99% false alarms; after it, none for a name that is the whole value of a JSON record, as the brain stores it.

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

## Review round 1 (Codex on 579d6000: 12 findings, all real)

Counts: `agent capture`: round 1 (area total: 1). `doctor privacy rescan` / lens 4: round 2 (area total: 4); one more
round there stops the patching.

| Finding | Invariant | Fix and sibling sweep |
|---|---|---|
| 1 The id of the session above is stored | No raw session id that the hook was told is stored | The bridge hides every id it knows. OpenCode names the parent only with the numbers, and there only its presence is stored. Claude Code and Codex name one id |
| 2 F214 hides a random word that holds a stream name | Sparing a name must not spare what is joined to it | Only a word that is the name and nothing else is spared, with quotes, brackets or a line number around it. Tested with seven separators on both sides. The older exception for paths has the same weakness in theory and was not touched |
| 3 A request without `input_tokens` is left out | A missing number leaves the request and its other numbers | An answer is known by its type or by its numbers |
| 4 A request changes its name when `response_id` appears | One request has one name, and two requests never share one | `step_index` names it. An answer without one is left out and the record is incomplete |
| 5 The last step of OpenCode is lost | What OpenCode closes on is handed over within the limit | `opencode run` never calls the cleanup function; it waits for `experimental.idle`, so the plugin waits there for the open steps of that session. Seen live: 4 of 4 runs lost the step before |
| 6 The limit can double; a refused registration escapes | One limit for each time the host waits, and no error reaches it | One wait around everything; each registration by itself |
| 7 Output that OpenCode cut is compared as a whole | Only output known to be whole is compared | The text says that lines are truncated, which the comparison already knows. Antigravity does not state it |
| 8 Words of the host become an exit code | Only a stated outcome is an outcome | The host's own words get a prefix, for both tools and every kind of call |
| 9 A transcript without an answer raises | Each readable transcript gives a record | The empty case is incomplete; tested with none, a system line and a user line |
| 10 `D:\` swallows the next word on Windows | A path reaches the program unchanged | A backslash at the end is doubled. The guard command has no such word. The plugin runs without a shell |
| 11 The reply of `report cost` changed its fields | A field keeps its meaning for an older reader | The old fields are back; the numbers by tool are a new field, and a reply without it is understood |
| 12 The report does not say what two missed Stops lose | The report names each loss it cannot count | Said in the report, for both tools |

**Lenses on the fixes.** 3: fixed here (11). 4: fixed here (1, 2, 8). 5: fixed here (5, 6); the steps of another session
are not waited for. 6: fixed here (4). 7: fixed here (3, 7, 8, 9). 8: fixed here (1). 9: fixed here (5, 10). 10: each fix has a
test that fails without it. 11: fixed here (12). 1 and 2: not applicable, no stored state was added.

## Review round 2 (Codex on 6ba7dc70: 5 of the 12 closed, 11 findings)

Counts: `agent capture`: round 2 (area total: 2). `doctor privacy rescan` / lens 7: round 3 (**area total: 5, hard
stop**). On 2027-01-01 the owner chose a simpler design over no exception and over accepting the risk.

| Finding | Invariant | Fix and sibling sweep |
|---|---|---|
| R2-01 The id of the session above stays in the name of a model | No raw session id that the hook was told is in the stored record | Replaced in round 3 (F1, F4) |
| R2-02 A stream name that ends at a 32 KB cut hides what follows | Cutting the input does not change what is spared | Redesigned. The search for a name inside a text is gone: only a value of a JSON record that is the name and nothing else is spared, and plain text, which is the only input that is cut, has no exception. Price: a name inside a sentence or a log can still be suspected. The filter that runs before storing never had the exception |
| R2-03 An answer with an invalid place vanishes and the record looks complete | Each answer has a valid place or the record is incomplete | The number of answers must equal the number of requests, and each place is an integer. Tested with none, a float, a text and one above the limit |
| R2-04 A last step whose start was not seen is not waited for | What is being handed over is waited for, whatever came before | It is entered when it ends. The test has such a step beside the matched ones |
| R2-05 A registration that never settles blocks the plugin | Each wait on the host has a limit | One limit around the three registrations together; tested |
| R2-06 A refused subscription escapes | No error of the optional capture reaches OpenCode | The promise is awaited inside the `try`; tested. Not seen in OpenCode 2.6.7 |
| R2-07 Steps that never end pile up without `experimental.idle` | What is kept for unfinished work is bounded | A session takes one step at a time, so a new step retires the older one that is not being sent: at most one left per session, as before |
| R2-08 Two commands that differ only in the id look the same | Hiding does not make two things equal | The id of the session above gets its own mark, `[session above]`. Claude Code and Codex know one id. Limits: see F3 of round 3 |
| R2-09 An older reader puts losses of Antigravity on Claude Code | An old field keeps its population | `incomplete` and its time are about Claude Code only; the rest is in `incomplete_by_tool` |
| R2-10 The warning about the last turn is gone for Antigravity | Each tool's report names each loss it cannot count | It is back; OpenCode has its own sentence about closing |
| R2-11 The plugin test depends on the order of arrival | A test takes each order that is allowed | The numbers are taken by the id of the event |

**Lenses on the fixes.** 3: fixed here (R2-09). 4: fixed here (R2-08). 5: fixed here (R2-04, R2-05, R2-07). 7: fixed here
(R2-03, R2-02). 8: fixed here (R2-01). 9: fixed here (R2-06). 10: fixed here (R2-11). 11: fixed here (R2-10). 6: holds,
nothing here approves. 1 and 2: not applicable, no stored state was added.

**Live, on 6ba7dc70.** OpenCode handed over 14 of 14 steps, both last steps of a session with a child included; the
numbers of the 13 already stored match, the last was still in the queue. Closing takes 0.5 to 0.9 s longer. One turn of
Antigravity matches its own JSON output. On 95b6e09e 17 of 17 steps and the turn of Antigravity match
again, and `report sessions` shows the failed command that passed after an edit, for both tools.

## Review round 3 (Codex on 95b6e09e: 8 of the 11 closed, 5 findings, all P3)

Counts: `agent capture`: round 3 (area total: 3). `doctor privacy rescan`: no finding, total stays 5. Codex could not
show F1 to F4 with the installed tools, only with inputs made by hand.

| Finding | Invariant | Fix and sibling sweep |
|---|---|---|
| F1 The id of the session above OpenCode names stays in a model name | No raw session id that the hook was told is in the stored record | The model name is the only word of the host among the facts; the rest are digests, times, counts and fixed words. A name that holds any id of the event becomes `unknown`, for both tools |
| F4 The cleaning of round 2 could rename `input_tokens` or `usage_ref` | Hiding an id does not change a number or its name | That cleaning is gone. Tested with ids that are field names |
| F5 Two tests could pass without their fix | A test fails when what it protects is taken out | The id is one that the filter does not hide by itself, with a control; the step without a start is still being asked about when OpenCode rests. Taking the fix out fails the test |
| F2 Steps that never end stay, one for each session | What is kept for unfinished work is bounded | **Not changed (F217).** One small entry for each session that broke off, and only where `experimental.idle` does not run; it runs in the OpenCode in use. Gone when OpenCode closes |
| F3 A mark in the text can make two things look the same | Hiding does not make two things equal | **Not changed (F217).** It takes a command that has the words `[session]` or `[session above]` typed in it, or the same error in two sessions that differs only in an id; the report then counts that error as one, which is also how a person would read it |

**Lenses on the fixes.** 4 and 8: fixed here (F1). 7: fixed here (F4). 10: fixed here (F5). 5: F2 stays open. 11: the
note no longer says that comparisons stay inside one session. 1, 2, 3, 6, 9: not touched by these fixes; no stored state,
field or authority changed.

Codex on ca8e8810: no blocking finding. One P3, fixed: the test of F4 compared two `Stop` events that count as one. Full
suite on Windows at 95b6e09e: 8,234 passed, 0 failed; the affected tests again at ca8e8810: 321 passed.

**Known limits.** On Windows `%NAME%` in a path of the install is expanded by `cmd`. `patch` of OpenCode is stored as a
call but not counted as an edit inside the checkout. Antigravity reports 1 for every exit code that is not 0. The id of a call
inside a script of OpenCode is hidden by the privacy filter in the stored text; commands and edits are paired by
`call_ref`, which is not.
