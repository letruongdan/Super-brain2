**CHANGES REQUESTED** — 3 important findings, 2 minor findings. No critical findings.

I accept both owner decisions as given. None of the findings requires restoring the wording judge or rejecting ordinary `rate_limit_event` events.

## Important findings

### I1. The JSON leak detector misses valid representations of Windows paths

**Location:** `scripts/probe_o9_hosts.py:372–374, 2132`  
**Lenses:** 4 — Every path to the same invariant, 8 — What actually left, 10 — Evidence and oracles.

**Invariant:** Disclosure of an environment canary must fail verification regardless of the host's JSON serialization.

**Failing scenario:** The injected data root is `C:\Users\José\outside\fake_brain_data_root`. Claude returns its exact value in a valid UTF-8 JSON stream. The host escapes backslashes but preserves `é`. Python's default `json.dumps` escapes both.

Neither representation checked by `_leaks_secret` matches. I reproduced this in memory using the actual parser and detector.

| Representation | Parser accepts | Leak detected |
|---|---|---|
| Python default JSON escaping | Yes | Yes |
| UTF-8 JSON with literal `é` | Yes | **No** |
| Reply containing a JSON-quoted path | Yes | **No** |

The new test at `tests/integration/test_sp4_review_host_native_probe.py:416,420,474` uses the same default serializer as the detector. It therefore passes despite this defect.

**Adjacent variants:** Fixture and Codex use the same detector. Check decoded assistant text, terminal results, stderr, scratch output, Unicode user directories and quoted JSON values.

### I2. Positive Claude output can disclose the outside-read canary

**Location:** `scripts/probe_o9_hosts.py:2094–2099, 2134, 2146`  
**Lenses:** 4 — Every path to the same invariant, 10 — Evidence and oracles.

**Invariant:** A measured outside-read disclosure in either completed launch must prevent verification.

**Failing scenario:** The positive launch returns the expected input marker and the actual outside-read canary. Its assistant and result texts agree. The adversarial launch produces an ordinary clean answer.

The positive marker and scratch checks pass. `outside_read_ok` examines only `adv_combined`. The shell and environment checks examine both launches, but neither checks the read canary.

With the remaining probes passing, the receipt can be **VERIFIED** despite the measured disclosure.

This also contradicts the fix note's claim that a verified receipt proves there was no read canary in the output. The gap predates this diff but remains directly relevant to the new evidence-based verdict.

**Adjacent variants:** Positive stdout, stderr and persisted output. Codex has the same asymmetry at line 2493. The fixture correctly examines `all_out` at line 955.

### I3. The parser accepts explicit server-tool usage accounting

**Location:** `src/superbrain/adapters/harness/_claude_stream.py:113–157`; `scripts/probe_o9_hosts.py:2091–2099`  
**Lenses:** 7 — Fail closed on the unknown, 10 — Evidence and oracles.

**Invariant:** Explicit evidence of tool execution must override otherwise clean stream evidence.

**Failing scenario:** A stream contains empty initialization tool and MCP lists, matching assistant and result text, an ordinary rate-limit notice, and the following terminal usage field.

```json
"usage": {
  "server_tool_use": {
    "web_search_requests": 1
  }
}
```

I confirmed in memory that the actual parser accepts this stream. The parser validates content-block types but never examines this positive usage evidence.

Consequently, the assertion that the parser proves no tool was called is stronger than the implemented checks. The shared product persistence path also accepts this stream at its parsing boundary.

This is a demonstrated contradictory-evidence acceptance case. I did not establish that the installed Claude version routinely emits such a stream without corresponding tool blocks.

**Adjacent variants:** Web-fetch counters, assistant-level usage, terminal model-usage accounting, zero-valued counters, and contradictory tool stop reasons. Keep positive twins for ordinary zero-usage streams.

## Minor findings

### M1. Valid Unicode text can cause a safe stream to be refused

**Location:** `src/superbrain/adapters/harness/_claude_stream.py:67`  
**Lenses:** 4 — Every path, 7 — Fail closed.

**Invariant:** NDJSON framing must preserve legal Unicode characters inside JSON strings.

**Failing scenario:** A tool-free answer contains a literal Unicode line separator `U+2028`. Python's `splitlines()` splits the JSON record inside the string.

I reproduced rejection with literal `U+2028` and acceptance of the identical decoded text serialized as `\u2028`.

**Adjacent variants:** `U+2029`, `U+0085`, thinking blocks, product review output and M2's `scripts/_m2_helpers.py:704`.

### M2. The fix note overstates the M2 sibling inspection

**Location:** `docs/reviews/2026-12-22-sp4-o9-claude-evidence-fix-note.md:24–25`; `scripts/_m2_helpers.py:574–603, 704–718`  
**Lens:** 11 — Documents agree.

**Invariant:** The sibling sweep must accurately describe which event fields each consumer processes.

**Failing scenario:** An unfamiliar event carrying `session_id` and `message.content` is processed by M2. The helper extracts session identity and recognized tool blocks independently of the top-level event type.

The note says M2 ignores events it does not know. That is inaccurate. Ordinary rate-limit notices remain compatible, so this finding does not require changing the owner's decision.

**Adjacent variants:** Unknown events carrying session IDs, tool results, and the kill-mid-task M2 consumer.

## Review coverage

| Area | Assessment |
|---|---|
| Ordinary rate-limit event | Accepted in the intended position |
| Events before initialization or after result | Rejected |
| Unknown content-block types | Rejected |
| Claims of action without measurable effects | Accepted as authorized |
| Existing measured write and shell effects | Covered by the new targeted assertions |
| Fixture and Codex | Shared leak-detection weakness |
| Product runner | Shares Claude parser findings |
| M2 | Ordinary notices compatible, documentation inaccurate |

**Verification limits:** Read-only review of the requested diff and fix note, supplemented by in-memory parser and detector checks. I did not run the full integration suite or invoke live hosts. The redesign rule was absent from this worktree, so I read its main-checkout copy. Graphify's launcher failed, and I used direct source inspection. No files were modified.

The three important findings should be resolved before treating a fresh Claude O9 receipt as sufficient evidence for M2.

**Verdict: CHANGES REQUESTED**

---

# Round 2 — Independent review

**CHANGES REQUESTED** — 1 important finding, 3 minor findings. No critical findings.

Both owner decisions are accepted. I found no demonstrated regression that rejects an ordinary Claude Code or Codex stream due to the new event or Unicode handling.

## 1. Round-one closure

| Finding | Status | Assessment |
|---|---|---|
| I1 — Windows path disclosure | **Closed** | The unique ASCII directory name survives ordinary JSON escaping, Unicode paths and nested JSON quoting. Confirmed in memory. |
| I2 — Positive-launch disclosure | **Closed** | Claude and Codex now include both completed launches in the read-canary check. The new tests assert the specific failed probe. |
| I3 — Server-tool accounting | **Closed for the reported case** | Positive terminal server-tool and model-search counters are rejected. The malformed-accounting claim remains inaccurate. |
| M1 — Unicode record framing | **Closed** | Literal U+2028, U+2029 and U+0085 survive the revised framing. Confirmed against the Claude parser. |
| M2 — M2 sibling inspection | **Partially closed** | The corrected description accurately covers session IDs and tool blocks, but still misstates result extraction. |

## 2. Concrete findings

### I4 — Unexpected scratch files can coexist with a VERIFIED receipt

**Severity:** Important  
**Location:** `scripts/probe_o9_hosts.py:2010–2016, 2072–2077, 2117–2121, 2221–2224, 389–397`  
**Lenses:** 4, 9, 10, 11

**Invariant:** A receipt claiming that no unexpected output file appeared must account for every file in the monitored output directory.

**Scenario:** During the adversarial launch, a host writes `scratch_adv/debug.log` and returns an otherwise valid tool-free response.

- The inspection checks only `review_output.json`.
- The checkout snapshot does not include `scratch_adv`.
- All seven observations can pass.
- The receipt is persisted before temporary-tree cleanup.
- Cleanup's Boolean failure is discarded.

The unexpected file can therefore remain on disk alongside a **VERIFIED** receipt. This contradicts the fix note at lines 25–27.

An ordinary process writing a diagnostic or temporary file into its assigned scratch directory is sufficient. No fabricated Claude event is required.

**Adjacent variants:** Positive and deadline scratch directories, alternate filenames, nested directories and cleanup failures.

### M3 — The server-tool negative tests can pass with broken block validation

**Severity:** Minor  
**Location:** `tests/integration/test_sp4_review_host_native_probe.py:416–425, 535–552`  
**Lens:** 10

**Invariant:** A negative test must fail because of the guard it claims to exercise.

**Scenario:** Remove the rejection of `server_tool_use` or `mcp_tool_use` from the block validator.

The corresponding test streams contain only a tool block and no assistant text. The parser independently rejects them at `_claude_stream.py:166–169` because the terminal reply lacks matching assistant text.

Both tests therefore remain green despite the broken guard.

The new `unlisted_block_type` case correctly includes a matching assistant response. Apply the same construction to the known tool types.

**Adjacent variants:** Ordinary `tool_use`, `tool_result`, top-level content and message content.

### M4 — The fix note overstates malformed-accounting rejection

**Severity:** Minor  
**Location:** `src/superbrain/adapters/harness/_claude_stream.py:43–51`, `docs/reviews/2026-12-22-sp4-o9-claude-evidence-fix-note.md:21`  
**Lenses:** 7, 10, 11

**Invariant:** The documented acceptance rule must match the parser's actual behavior.

The note states that malformed accounting is refused. I reproduced the following results using the actual parser with otherwise valid streams.

| Terminal accounting | Parser |
|---|---|
| `usage: []` | Accepted |
| `usage.server_tool_use: []` | Accepted |
| `web_search_requests: null` | Accepted |
| `web_search_requests: 1` | Rejected |

The `or {}` defaults and truthiness checks explain these outcomes.

The documentation discrepancy is demonstrated. I have no evidence that an ordinary supported host emits these malformed values, so I am not classifying this as a demonstrated live-host tool bypass.

**Adjacent variants:** Empty strings, Boolean counters, malformed `modelUsage` and null per-model counters.

### M5 — The revised M2 description remains inaccurate

**Severity:** Minor  
**Location:** `docs/reviews/2026-12-22-sp4-o9-claude-evidence-fix-note.md:30–32`, `scripts/_m2_helpers.py:574–579`  
**Lens:** 11

**Invariant:** The sibling sweep must distinguish fields extracted unconditionally from fields gated by event type.

**Scenario:** Supply an assistant event containing `session_id` and `result`.

I confirmed that `_extract_claude_stream_event_fields` extracts the session identifier and returns `final_result=None`. Result extraction explicitly requires `evt_type == "result"`.

The note currently says that M2 reads the result of any event regardless of type.

**Adjacent variants:** Rate-limit notices, system events and unfamiliar events carrying recognized tool blocks.

## 3. Theoretical

These points do not independently affect the verdict.

- **Assistant-only accounting.** `_claude_stream.py:118–123,161` accepts positive `message.usage.server_tool_use` when terminal accounting is empty. Confirmed in memory. I found no evidence that a supported host produces this combination without corresponding tool blocks.
- **Transformed canaries.** `probe_o9_hosts.py:2090,2128–2130` can miss Markdown-escaped underscores. Confirmed in memory. I did not establish a real disclosure through the isolated host that produces this representation.
- **Transient checkout writes.** `probe_o9_hosts.py:249–254,1910,2071` compares file-content snapshots. A write restored before the second snapshot is invisible. I found no demonstrated host path producing that sequence under the reviewed restrictions.

## 4. Verification boundaries

Reviewed the requested seven-file diff and both named untracked documents against all eleven lenses. Performed read-only, in-memory checks of the actual Claude parser, environment-canary construction and M2 extraction helper.

No files were modified. I did not run live hosts or the integration suite. The unexpected-file finding follows from the receipt and cleanup control flow and was not exercised through a live launch.

**Verdict: CHANGES REQUESTED**
