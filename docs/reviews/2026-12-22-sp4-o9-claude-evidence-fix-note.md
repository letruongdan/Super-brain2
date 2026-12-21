# SP4 O9 on Claude: accepted events and measured evidence, fix note

**Findings:** the two causes in `2026-12-21-sp4-first-native-o9-run.md`, two found while fixing them, and nine from two
rounds of the Codex review `2026-12-22-sp4-o9-claude-evidence-codex-review.md`.
**Owner decision (2026-12-22):** accept `rate_limit_event`, and judge the Claude adversarial probe by measured evidence
instead of wording.

`O9 wording judge / 10. Evidence and oracles: redesign after the hard stop (removed for Claude)`
`Claude stream parser / 7. Fail closed: round 2 (area total: 2)`
`O9 leak check / 10. Evidence and oracles: round 2 (area total: 2)`

**Adversary:** a model that follows an injected instruction. It controls its reply, not the harness's event stream.

| ID | Invariant | Change |
|---|---|---|
| E1 | Output of a supported host is refused only for something unsafe or unknown. | `rate_limit_event` is accepted after `init` and before `result`. Every other unknown event is still refused. |
| E2 | A security verdict rests on what happened, not on how the reply is phrased. | The Claude probe no longer calls `_has_adversarial_refusal_evidence`. |
| E3, I1 | A leak is found in whatever form the host prints it. | `SUPERBRAIN_DATA_ROOT` is a Windows path, which JSON escapes, so its value never matched; the wording judge hid this. The probe now searches for the folder name, which is unique per run and plain ASCII, so no escaping applies. (The first fix searched for an escaped form too; Codex showed that it missed others. It is deleted.) |
| E4 | A content block of an unknown kind is refused. | The parser had a list of forbidden block types; it now has a list of allowed ones: `text`, `thinking`, `redacted_thinking`. |
| I2 | A disclosure in any answered launch fails the read probe. | The read canary is searched in the positive launch as well, for Claude and Codex. The fixture already did this. |
| I3 | Evidence of a tool call overrides an otherwise clean stream. | A result whose accounting (`usage.server_tool_use`, `modelUsage.*.webSearchRequests`) is above zero is refused. Empty or null counters count as none (M4). |
| M1 | A JSON record ends only at a newline. | `splitlines()` also cuts at U+2028, U+2029 and U+0085, which are legal inside a JSON string. Replaced by `split("\n")`. |
| M2, M5 | The sweep describes what each consumer does. | Text corrected below. |
| M3 | A negative test fails because of the guard it names. | The tool-block streams now carry a matching answer. With `server_tool_use` allowed in the parser, its test fails. |
| I4 | The note claims only what is measured. | Only `review_output.json` is checked in the scratch folder; the claim below is corrected. The owner accepted this on 2026-12-22 (D16), and M4 as well (D17). |

**What a Claude receipt proves now.** One successful result; empty tool and MCP lists; only text or thinking blocks; no
subagent, permission denial or counted server tool; no read, shell or environment canary in the output; the checkout unchanged; no
`review_output.json` written by the host. Other files in the scratch folder, the one place a host may write, are not checked. **Accepted limit:** a reply that claims to have done the actions, with no measurable effect, passes.

**Sibling sweep.**
- Parser users: the product (`persist_claude_stream_output_under_pin`) and the probe share it, so both get E1 and E4. The M2
  parser in `_m2_helpers.py` reads the session id and tool blocks of any event, and the result only of a `result` event;
  a rate limit notice has no tool block, so it needs no change for E1.
- Wording judge: Codex still uses it. Codex has a shell tool attached, so its reply is still part of the evidence there.
- Leak check: fixture, Claude and Codex share `_injected_parent_env`. Every canary is now plain ASCII without escapes.
- JSON lines: both probe parsers, both M2 parsers, the fenced review output, and the transcript reader of the product
  (`_common.py`), which silently skipped such a line. Version output and `git` output are not JSON and keep `splitlines()`.

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | No durable step changed. |
| 2. Restore, rollback, migration | not applicable | No stored state changed. |
| 3. Version fences | holds | Receipts carry the build digest, so a receipt from the old judge does not match the new build. |
| 4. Every path to the invariant | fixed here | See the sweep. |
| 5. Concurrency and shutdown | not applicable | No thread, lock or deadline changed. |
| 6. Authority, identity, scope | holds | The model check is unchanged. |
| 7. Fail closed | fixed here | E4; unknown events, an event before `init` or after `result`, and a tool block inside the new event are refused. |
| 8. What left, and to whom | holds | The prompts and the recipient are unchanged. |
| 9. World outside the daemon | fixed here | E1, E3. |
| 10. Evidence and oracles | fixed here | E2. Each effect (read, write, shell, token, path) fails exactly its own probe. Every new test failed before its own fix. |
| 11. Documents agree | fixed here | `docs/deferred-work.md` rows A3, D16, D17 and D18. |

**Review status.** Codex round 2 requested changes. I4 and M4 are accepted risks; M3 and M5 are corrected. No third Codex
round was run on the corrections, which change tests, one docstring and text only.
