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
- Linux: two failures are on `main` too, in the container used here (root user, Python 3.13):
  `test_gate_receipt[aggregate_manifest_artifact_read_oserror]` and
  `test_doctor_snapshot_groups_and_durability_tier`.
- Not done yet: handoffs between the four tools on a temporary store.
