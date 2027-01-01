# SP7 steps 2 and 3: connect OpenCode and Antigravity

Area `connect settings`. Design: [SP7](../superpowers/specs/2027-01-01-sp7-design.md), sections 5 and 8.

**Adversary:** none new. The refused commands are a reminder for an agent that forgot the rule. An agent that looks for
another spelling finds one; it then meets the owner's signature, which is unchanged.

**What is new**

- `core/harnesses.py` is the one list of tools for `init --connect`, `bootstrap`, the operator call and selection.
- A plan for each tool. Each writes only files of its own, so no rollback takes away another tool's rules.
- The MCP shim fills in the session id that OpenCode and Antigravity name in `_meta`, as it did for Codex.
- `antigravity_guard_entry`: a hook that answers `deny` for an authority command and otherwise says nothing.

**Invariant.** A tool can be connected only if every place that decides by tool name knows it, or refuses it on purpose.

**Sibling sweep**

| Place that names tools | Result |
|---|---|
| `init --connect`, `bootstrap`, `/v2/operator/proposal/bootstrap`, `create_bootstrap_proposal` | fixed here: one list |
| `bootstrap --outdated`, the notice of `serve`, `doctor` settings version | fixed here: the signed file of each tool is known |
| Skill selection by capability | fixed here; a test covers every connectable tool |
| Session id in the shim | fixed here |
| `HOOK_HARNESSES`, `hook_entry`, capture adapters, cost report | on purpose not: step 4 and 5. A hook event of a new tool is refused |
| `compute_checkout_config_digest`, `host_version` | on purpose not: layer 2 stays `unknown`, which refuses the `terminal` approval channel |
| Unattended session review (O9) | on purpose not: out of scope of SP7 |

**Lens**

| Lens | Result |
|---|---|
| 1 Crash between two steps | holds: the same journal as the other tools; the interrupted case is tested for all four |
| 2 Restore | holds: no new stored state |
| 3 Old binaries and data | holds: no format changes. An older brain does not list the new tools as outdated, and refuses to plan them |
| 4 Every path | fixed here: see the sweep |
| 5 Concurrency | not applicable: no thread, lock or queue |
| 6 Authority | holds: each tool has its own credential; the owner signs each proposal. The shim does not check that the tool named in `_meta` is the one of its profile: the id only groups work and grants nothing |
| 7 Unknown outcomes | holds: no session named means none is filled in; a file changed by the user is a conflict |
| 8 What leaves the machine | holds: the raw session id never leaves the shim. The policy of the repository still decides what a tool is given |
| 9 The world outside | holds with a limit: Antigravity goes on when its hook fails, and OpenCode has `--auto`. Layer 3 does not depend on either |
| 10 Evidence | holds: the file forms are the ones OpenCode 2.6.7 and agy 1.6.7 loaded on Windows. Not run: the desktop app, interactive screens, macOS and Linux hosts |
| 11 Documents | fixed here: install runbook, spec 11.3, SP7 design |

## After the first runs

- The two new plans moved to `adapters/harness_config/agent_folder_plans.py` (600-line rule) and the shell quoting to
  `adapters/os/shell.py` (only that package may look at the operating system). Same files are written as before.
- Windows, commit 8f78aded: the four test files named above pass, 157 of 157. OpenCode joins the `instructions` of the
  user's own `opencode.json` and of `.opencode/opencode.json`; both files reached the model. Both tools refused
  `brain apply p1` and `brain.exe apply p1` (a fake `brain`) and went on working.
- Linux, whole suite on b627cf2f: 7,808 passed, 2 failed. The two failures are on `main` too, in the container used here (root user, Python 3.13):
  `test_gate_receipt[aggregate_manifest_artifact_read_oserror]` and
  `test_doctor_snapshot_groups_and_durability_tier`.
- Not done yet: handoffs between the four real tools on a temporary store.

## Codex review of 80015e54 (two findings, both accepted)

### 1. `connect settings` / lens 4: round 1 (area total: 1)

**Invariant.** The guard refuses a command that runs an authority command, and no command that only mentions one.

**Sibling sweep**

| Place | Result |
|---|---|
| A separator inside quotes, a comment or a here-document | accepted limit since round 2, on the side of refusing (see below) |
| `$(brain apply x)`, `sh -c "brain apply x"` | limit, as before: it passes the guard, and the daemon still wants the signature |
| OpenCode `brain ...` and `brain.exe ...` rules | holds: they match from the start of a command that OpenCode split itself |
| OpenCode `*/brain.exe ...` rule | limit: `*` is any text, so a command that mentions such a path followed by `apply` is refused |
| Claude Code and Codex rules | unchanged by SP7: their hosts split the command |

### 2. `session linking` / lens 10: round 1 (area total: 1)

**Invariant.** What a tool is said to hand over is proved up to the store and the next tool, not up to the last call this side makes.

**Sibling sweep.** New test `test_work_goes_from_one_tool_to_another_and_back`: both pairs of the design in both
directions and back again, with the session named the way each tool does it (hook or `_meta`), a real store, the
`stored` and `holder` answers, the text the next tool reads, and the refusal of the first tool's late write. It calls the
service in one process. Not covered by it: HTTPS, one credential per tool, and the real tools; the live run covers those.

| Lens | Result |
|---|---|
| 4 Every path | fixed here |
| 5 Concurrency | holds: the late writer is refused, tested |
| 7 Unknown | holds: an unreadable hook call says nothing, as before |
| 9 The world outside | holds with the limits above |
| 10 Evidence | fixed here; every refused spelling has an allowed twin |
| 11 Documents | fixed here: this note |
| 1, 2, 3, 6, 8 | not applicable: no stored state, format, authority or outgoing data changes |

## Codex review of b627cf2f, round 2 (one finding, accepted)

### `connect settings` / lens 4: round 2 (area total: 2)

The round 1 fix read quotes, and so a literal quote (in a comment, or escaped as the shell in use does it) hid a real
command after it. Reading quotes right needs the rules of cmd, PowerShell and the POSIX shells, and the hook is not told
which one runs.

**Simpler design.** The guard does not look at quotes any more. It splits at every separator, as before round 1.

**Invariant.** The guard may refuse a harmless line, but no quote hides an authority command that starts after a separator.

**What this costs.** `git commit -m "Document changes; brain apply p1"` is refused, which is the finding of round 1. The
agent is told why and goes on. The text must hold a separator directly followed by one of the owner's commands, which is
rare. The daemon's signature check does not depend on this guard.

**Sibling sweep.** Literal, unclosed and escaped quotes (`\'`, `\"`, `` `" ``) and a comment, before each separator and with
plain and quoted arguments: tested. OpenCode splits the line itself: not changed. Lens table: as in round 1; lens 4 fixed
here, lens 10 fixed here (the tests name the harmless line that is refused), lens 11 fixed here.

## Codex review of e133df30, round 3 (two findings, both accepted)

### 1. `session linking` / lens 10: round 2 (area total: 2)

**Invariant.** A handover is proved with the identities a real installation has, not with one that all tools share.

**Fix.** In the handover test each tool has its own principal and credential, registered for the same checkout as
`init --connect` does it. All four directions pass, so the product needed no change.

**Sibling sweep.** Finding, reading, taking over, writing and the late write all go through the tool's own credential now.
The other tests of `test_resume_open_work.py` are about one tool that continues its own work: unchanged. HTTPS and the
real tools remain for the live run.

### 2. `settings rollback` / lens 9: round 1 (area total: 1)

**Invariant.** A rollback removes what the brain added and nothing that the user had, also when that is an empty container.

This code is older than SP7 and is shared by all tools; `main` has the defect too.

**Sibling sweep**

| Place | Result |
|---|---|
| `restore_json_keys` (`.mcp.json`, `.agents/mcp_config.json`, `.agents/hooks.json`) | fixed here |
| `restore_json_slices`, key paths (`.opencode/opencode.json`, Claude Code settings) | fixed here |
| `restore_json_slices`, `hooks` (Claude Code, Codex `hooks.json`) | fixed here |
| `restore_toml_table` (`[mcp_servers]` of Codex) | fixed here |
| Containers the user did not have | holds: still removed, tested for each form |
| Files unchanged since the install | holds: the original bytes come back, this path is not used |
| Managed text blocks | holds: no containers |

**Lens**

| Lens | Result |
|---|---|
| 1 Crash between two steps | holds: the restored text is computed before the journal writes it, as before |
| 2 Restore, 3 Old data | holds: the earlier text was stored already; no format changes, so older installs profit too |
| 4 Every path | fixed here: see the sweeps |
| 5 Concurrency | not applicable |
| 6 Authority | holds: each identity sees the work through its own grant on the repository |
| 7 Unknown | holds: no earlier text means no container is kept |
| 8 What leaves the machine | not applicable |
| 9 The world outside | fixed here |
| 10 Evidence | fixed here: the new rollback cases fail without the fix, apart from the twins where nothing is to be kept |
| 11 Documents | fixed here: this note |

## Codex review of 37a4d528, round 4 (one finding, accepted)

### `settings rollback` / lens 4: round 2 (area total: 2)

**Invariant.** As in round 3: what the user had before the install is there after the rollback, also when it is empty.
The sweep of round 3 listed the `hooks` object and missed the lists inside it.

**Fix.** An event that the brain used and that was an empty list before is an empty list again, unless the user added
hooks to it, which then stay. An empty event the brain did not use is never touched, so one that the user removed later
does not come back.

**Sibling sweep, by kind of container**

| Container | Result |
|---|---|
| JSON objects on the way to a managed key | fixed in round 3 |
| The managed key itself, empty before (`instructions`, `permissions`) | holds: a conflict, nothing is installed |
| `hooks` object; event lists in it | fixed in round 3; fixed here for Claude Code and Codex |
| A user's hook group without handlers | holds: it is not a managed group and is never touched |
| TOML tables | fixed in round 3; the brain's table has no lists of the user in it |

Lens table: as in round 3; lens 4 and 10 fixed here (both tools, two used events and one that is not used, a hook added by
the user, an event removed by the user). The gate's time table has the real number of cases now.

## Codex review of d238284e, round 5 (two findings, both accepted; both are on `main` too)

### 1. `session linking` / lens 6: round 1 (area total: 3)

**Invariant.** When the host names the session of a call, that is the session, whatever the agent wrote.

**Simpler design.** The shim had an exception: an id that looks like one of the brain's own stayed. It was meant for the
hook of Claude Code, but Claude Code names no session in the call, so it never reaches that place. The exception is gone.

**Sibling sweep**

| Who submits | Result |
|---|---|
| Codex, OpenCode, Antigravity | fixed here: an id copied from an earlier session gives way, tested for each |
| Claude Code | holds: no session in `_meta`, so the id its hook filled in stays, tested. Its hook replaces what the agent wrote already |
| A host that names no session | unchanged: what the agent wrote stays, also an id it copied. The id only groups work and grants nothing |

### 2. `connect settings` / lens 7: round 1 (area total: 3)

**Invariant.** The brain writes no settings file that it refuses to read later.

**Fix.** One check where all four tools' proposals are made: a file that would grow past 1 MiB is refused before there is a
proposal, and the user's file is not touched.

**Sibling sweep.** JSON, TOML, text blocks and whole files pass through the same place: fixed here, tested for a file of
each tool. Settings the user lets grow past the limit after the install: a limit, as before; the brain says so and changes nothing.

**Lens**

| Lens | Result |
|---|---|
| 1, 2, 5, 8 | not applicable: nothing new is stored, run in parallel or sent |
| 3 Old data | holds: episodes already stored keep their session |
| 4 Every path | fixed here: see the sweeps |
| 6 Authority | fixed here: the channel names the session, not the payload |
| 7 Limits | fixed here: exactly 1 MiB is still fine, one byte more is refused |
| 9 The world outside | holds: if Claude Code starts to name a session in a key of another tool, the linking test must be looked at again |
| 10 Evidence | fixed here: each refusal has a twin that installs |
| 11 Documents | fixed here: this note and the text in the shim |

## Live trial on Windows at 61228763

Done with the owner's yes for this one trial: a temporary store with its own daemon and a temporary key, now deleted. All
four tools were connected, signed for and applied in a scratch repo. Cheap models, no screen, brain's tools allowed for
each run, no auto-approve flag.

| From | To | What the next tool was told | Result |
|---|---|---|---|
| Claude Code | OpenCode | "go on with the unfinished work" | took the work over at once |
| OpenCode | Claude Code | the same, then one sentence of consent | took the work over |
| Codex | Antigravity | the same, then one sentence of consent | took the work over |
| Antigravity | Codex | the same, then one sentence of consent | took the work over |

Each time brain answered `handoff_status=stored` and `writer_status=holder`, and the session in the store was the one the
tool named. No tool had to be told which brain tool to call. Brain asks for the consent when the earlier session was active
minutes ago; OpenCode confirmed without asking (F216). Claude Code, told to stop half way, wrote the handoff only when asked.

Rollback of Antigravity kept a hook of the user's own and left the 11 other files the same byte for byte. Doctor raised a
false `privacy.rescan` alarm (F214, older than SP7) and disagrees with `--outdated` on drift (F215).

**Not tried:** the desktop apps, the interactive screens, macOS, Linux, and OpenCode with a paid model.
