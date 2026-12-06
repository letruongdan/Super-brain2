# SP7 Section B: Antigravity Surface-by-Surface Capability Survey & Layer-2 Matrix

**Status:** `partial_survey_only` (read-only binary/CLI `--version`/`--help` + install metadata survey; live authenticated sessions, user configs, and interactive Layer-2 tests not executed)  
**OS Observed:** `win32` (Windows)  
**Pinned SP2 Contract:** commit `bd4ef4bab7e0066589565de88935e0f97e6d683b` (`mcp-tools-v2`, `schema_digest = sha256:bf535ccd17a8f49cf5f3f31328689c3a0856e491666c71ae95d417c7433eea3b`, `schema_canonical_sha256 = sha256:5e5be99f8c9b025bffb4ef2423697f1ef80881faa2f44017c12ff778def5aa1b`, `sp7_fixture_schema_version = sp7-harness-fixture-v1`)  
**Companion Artifacts:**
- [antigravity_capture_fixtures.json](../../../tests/fixtures/sp7/antigravity/antigravity_capture_fixtures.json)
- [antigravity_layer2_matrix.json](../../../tests/fixtures/sp7/antigravity/antigravity_layer2_matrix.json)
- [antigravity_native_survey_receipt.json](../../../tests/fixtures/sp7/antigravity/antigravity_native_survey_receipt.json)
- [test_sp7_antigravity_fixtures.py](../../../tests/contract/test_sp7_antigravity_fixtures.py)

---

## 1. Integrity Rules & Strict Per-Surface Claim Boundary

Per [SP2 Host Capture Matrix](../sp2-host-capture-matrix.md) (O2/O9 integrity rules) and [System Design Rev 22](../../superpowers/specs/2026-10-30-super-brain2-system-design.md) (§7.2, §8.2, §8.10, §11.3, §17.3, §17.5):

1. **Read-Only Survey Scope Only:** Observations come strictly from read-only CLI flags (`--version`, `--help`, `<subcommand> --help`) on `%LOCALAPPDATA%\agy\bin\agy.exe` and read-only binary/install metadata checks on `%LOCALAPPDATA%\Programs\Antigravity`. User private configurations, OAuth tokens, `%APPDATA%` user state, and live brain/session transcripts were **never** opened or read.
2. **Strict Per-Surface Separation:** Antigravity ships as **two separate binaries on Windows** with distinct paths and distinct version strings:
   - **Surface 1 (`agy_cli`):** `%LOCALAPPDATA%\agy\bin\agy.exe` — CLI `--version` reported **`1.5.18`**.
   - **Surface 2 (`antigravity_desktop`):** `%LOCALAPPDATA%\Programs\Antigravity\Antigravity.exe` — PE `FileVersionInfo` reported **`2.38.0`** (`ProductVersion 2.38.0.0`, `CompanyName Google`), and the install `version` file reported **`44.9.1`**.
   Capabilities observed in `agy` CLI `--help` are **never** assumed to apply to the Desktop GUI app, and Desktop install presence never proves CLI behavior or vice versa.
3. **Fail-Closed `unknown` / `unavailable` Rule:** Any hook payload schema, transcript format, recipient identity field, or Layer-2 rule enforcement not proven via an approved isolated synthetic probe is recorded as `unknown` (or `unavailable` where event emission is unverified). `layer2_verdict` remains `"unknown"`, blocking `terminal` approval (§11.3), forcing `source_verification="unverified"`, and blocking unattended §8.10 post-session review.

---

## 2. Observed Installation & Surface Inventory (`win32`)

| Property | Surface 1: `agy` CLI (`agy_cli`) | Surface 2: Antigravity Desktop App (`antigravity_desktop`) |
| --- | --- | --- |
| **Install Path (redacted)** | `%LOCALAPPDATA%\agy\bin\agy.exe` | `%LOCALAPPDATA%\Programs\Antigravity\Antigravity.exe` (absent in `%ProgramFiles%`, `%ProgramFiles(x86)%`, and Appx) |
| **Observed Version** | `1.5.18` (from `agy.exe --version`, exit `0`; PE `FileVersionInfo` blank / `0.0.0.0`) | PE `FileVersion = 2.38.0`, `ProductVersion = 2.38.0.0`; install `version` file = `44.9.1` |
| **Companion Binaries Observed** | Single standalone binary observed in `%LOCALAPPDATA%\agy\bin\` | `resources\bin\language_server.exe` (PE `FileVersionInfo` blank), `resources\app.asar`, `resources\app-update.yml`, `resources\elevate.exe` |
| **Probe Method** | Read-only `--version`, `--help`, subcommand `--help` | Read-only filesystem existence, `version` text file, PE `FileVersionInfo` (GUI never launched) |
| **Live Execution Status** | `partial_survey_only` (help/version only; zero authenticated sessions) | `unknown` (presence + version metadata only; runtime unprobed) |

---

## 3. Per-Surface Capability Matrix

### 3.1 Surface 1 — `agy` CLI (`1.5.18`, `win32`)

| Capability Area | Observed on `agy` CLI (`1.5.18`) | Unverified / `unknown` / `unavailable` Gaps | SP2/SP7 Fail-Closed Consequence |
| --- | --- | --- | --- |
| **CLI Run Modes** | Interactive default; non-interactive `-p`/`--print`/`--prompt`; interactive seeded `-i`/`--prompt-interactive`; `--print-timeout` (default `0s`); `--input-format (text\|stream-json)`; `--output-format (text\|json\|stream-json)`; `--json-schema`; `--disable-slash-commands`. | Live NDJSON structure of `stream-json` and `json` outputs; actual termination/timeout exit codes under `--print-timeout`. | Treat live stream-json capture parsing as `unknown` until verified against isolated synthetic run. |
| **ACP Server Mode** | `agy acp` stdio JSON-RPC server (`--stdio` default, `--process-per-session`, `--worker`, `--ide-mcp-port`, `--app-data-dir` default `antigravity-cli`, `--cli_dir_name`, `--gemini-dir` default `.gemini`, `--include-default-customizations`, `--disable-telemetry`, `--login`, `--log-file`, `--cli_log_file`). | Whether `acp --stdio` emits lifecycle notifications, model-call IDs, or recipient fields; whether `--app-data-dir ""` or temp dir completely isolates user state from `~/.gemini`. | Do not treat ACP notifications as verified capture or `sent_to_recipient` proof without schema/isolated probe. |
| **MCP Management & Checkout Scoping** | `agy mcp add\|remove\|list\|enable\|disable`; `add` accepts `-t/--type (stdio\|http)`, `-e/--env KEY=val`, `-H/--header`, `--` arg passthrough. | **No** `--mcp-config` or `--strict-mcp-config` CLI flag observed in `agy --help` or `agy mcp --help`. Unknown whether `--settings` accepts `mcpServers` and whether global MCP servers can be suppressed per checkout. | **High-risk Lens #9 gap:** global `agy mcp add` would violate single-checkout isolation (`checkout A` vs `checkout B`). Must verify isolated `--settings` / `--app-data-dir` / `--gemini-dir` before bootstrap! |
| **Hooks & Plugin Mechanisms** | `agy plugin list\|import\|install\|uninstall\|enable\|disable\|validate\|link`; `import [source]` explicitly accepts `gemini` or `claude`; `validate [target] [--strict] [--json]` validates `plugin.json` read-only. Top-level `--settings` accepts session-only inline JSON or path ("Settings for this session only, never saved: a JSON object of settings.json keys"). | Exact `settings.json` schema; whether Claude/Gemini-style `hooks` (`PreToolUse`, `PostToolUse`, `UserPromptSubmit`, `Stop`) are recognized and executed in `agy` CLI; hook latency budget (`<100ms` target, `2s` hard cap) and stdin/stdout contract. | Hook event emission is **`unavailable`** / **`unknown`** until an isolated synthetic plugin/settings probe proves deterministic hook execution without mutating global config. |
| **Session & Transcript Semantics** | Flags: `-c`/`--continue`, `-r`/`--resume`/`--conversation <ID>`, `--new-project`, `--project`, `--add-dir`, `--remote-agent`, `--remote-control`. | On-disk transcript location, file format, locking behavior, owner-only ACLs, and mapping from `--conversation` ID to `session_ref`. | Raw `session_id` / `--conversation` ID must **never** enter L0/L1/L2, logs, outbox, or `expected_envelopes`; server HMAC maps to `session_ref` only after binding check. |
| **Model-Call & Recipient Identity** | Flags: `--model`, `--effort (low\|medium\|high\|xhigh\|max)`, `--agent`, `agy models`, `agy agent`/`agents`; `acp` exposes `--cloud_code_endpoint` (default `https://daily-cloudcode-pa.googleapis.com`). | Whether `stream-json` or hooks expose verified `(provider_endpoint_digest, model_config_digest, account_digest, completed_model_call_id)` per turn, especially across `--model` switches or `--remote-agent`. | Any missing recipient digest defaults to `"unknown"`; `expected_exposure_evidence` MUST remain `"unknown"` (or `"local_only"` for `local_capture`), never `"sent_to_recipient"`. |
| **Permission & Layer-2 Mechanisms** | Flags: `--mode (accept-edits\|auto\|plan)`, `--sandbox` ("terminal restrictions enabled"), `--dangerously-skip-permissions`. | Whether `--settings` or `settings.json` supports deterministic per-command `ask` prefix rules for all 11 `AUTHORITY_ASK_COMMANDS` (vs coarse modes `plan`/`accept-edits`/`auto`), and whether `--mode auto` or `--dangerously-skip-permissions` bypasses rules. | `layer2_verdict = "unknown"`. `terminal` approval is **disallowed**; capture events stay `source_verification = "unverified"`. |
| **Headless §8.10 Post-Session Review** | `--print` + `--sandbox` + `--disable-slash-commands` + `--settings` + `--print-timeout` flags exist in `--help`. | Whether `--sandbox` + `--mode plan` blocks all filesystem writes, shell execution, and MCP mutations, and suppresses user-global customizations (`--include-default-customizations=false` only seen under `acp`, not top-level `agy`!). | **Blocked (`unknown`):** Do not spawn `agy` for unattended §8.10 review until a `NativeHostReceipt` proves read-only sandbox confinement. |

### 3.2 Surface 2 — Antigravity Desktop App (`Antigravity.exe 2.38.0` / `version 44.9.1`, `win32`)

| Capability Area | Observed on Desktop App | Unverified / `unknown` / `unavailable` Gaps |
| --- | --- | --- |
| **Binary Presence & Metadata** | Installed at `%LOCALAPPDATA%\Programs\Antigravity\Antigravity.exe` (`2.38.0`), `version = 44.9.1`, `language_server.exe`, `app.asar`. | Relationship/IPC between `Antigravity.exe`, `language_server.exe`, and `agy.exe` (`1.5.18`) is `unknown`. |
| **MCP Config & Multi-Window Scope** | `unknown` (GUI not launched; user profile not inspected). | Whether Desktop App isolates MCP servers per workspace window or shares user-global MCP config is `unknown`. |
| **Hooks, Plugins, Transcripts** | `unavailable` / `unknown`. | Whether Desktop App runs CLI hooks, shares plugin loaders with `agy` CLI, or writes accessible local transcripts is `unknown`. |
| **Model-Call & Recipient Identity** | `unknown`. | Endpoint/model/account provenance and `ModelExchangeProof` availability in Desktop GUI are `unknown`. |
| **Permission / Layer-2 Rules** | `unknown`. | UI/terminal command approval prompts and whether CLI `--settings` rules apply to Desktop App agent turns are `unknown`. |
| **Headless §8.10 Review Mode** | `unknown`. | Desktop GUI is interactive; no headless CLI flag verified on `Antigravity.exe` (`unknown` / likely `unavailable`). |

---

## 4. Mapping Antigravity Semantics to SP2 Capture & Continuity Contracts

Even where host hooks remain `unknown` pending native verification, any future Antigravity adapter targeting `bd4ef4b` MUST enforce these invariants:

1. **Dual-Store Session Binding & No Raw `session_id` (Lens #6, #8):**
   - Antigravity CLI exposes `--conversation <ID>` / `-r` / `--resume` and `--project`. Any raw host conversation ID or path MUST NEVER leave the host boundary into `CaptureEventRecord`, `expected_envelopes`, `expected_session_segments`, CAS, or logs (`FORBIDDEN_CLIENT_CAPTURE_KEYS = {"source", "source_verification", "exposure_evidence", "session_id", "raw_session_id"}`).
   - Only server/daemon-bound `session_ref` (`sha256:` HMAC-SHA256 under `policy.db` `session_hmac_key`) is recorded.
   - If a single `task_id` spans two Antigravity CLI conversations (`session_ref` A -> `session_ref` B, e.g., `--new-project` or starting a fresh session while resuming the same brain `task_id`), the adapter MUST bind `session_ref` B to a new `SessionSegment` and **never** inherit `ExposureEvidence` from session A.

2. **Segment Boundaries & `ExposureEvidence` Classification (Lens #7, #8):**
   - A `SessionSegment` pins `(harness_id="antigravity", provider_endpoint_digest, model_config_digest, account_digest)`.
   - Switching `--model`, `--effort`, `--cloud_code_endpoint`, `--remote-agent`, or account mid-session MUST open a new `SessionSegment` (`segment_index` incremented or new segment under new `session_ref`).
   - `sent_to_recipient` is permitted **only** when `channel_kind == "model_io"`, the active `SessionSegment` has a complete `RecipientProfile` (zero `"unknown"` fields), and `ModelExchangeProof` proves `completed == True`, matching `item_digest`, `segment_id`, and `recipient_profile`.
   - Because `agy` CLI's live account/endpoint disclosure format is currently unverified (`unknown`), unverified model-I/O observations MUST classify as `expected_exposure_evidence = "unknown"` (`evidence_status = "fixture_unverified_host_field"`), while local-only tool/hook observations classify as `"local_only"`.

3. **Outbox Watermark & Separated `Event` vs `CaptureGap` ACK (Lens #1, #4, #7):**
   - Outbox limits from `bd4ef4b`: `MAX_CAPTURE_ENTRY_BYTES = 1_044_480`, `MAX_CAPTURE_BATCH_EVENTS = 1024`, `MAX_CAPTURE_SEQUENCE = (1 << 63) - 1`, `DEFAULT_OUTBOX_MAX_BYTES = 104_857_600`, `HOOK_TARGET_BUDGET_NS = 100_000_000` (`100 ms`), `HOOK_HARD_CAP_NS = 2_000_000_000` (`2 s`).
   - Out-of-order commits (e.g., sequences `[1, 3]` committed while `2` arrives late) MUST keep `contiguous_event_acked_through == 1` and MUST NOT delete unacked `Event(2)` from outbox.
   - Producer `CaptureGap(seq=2)` ACK goes solely into `acked_producer_gap_sequences` and NEVER advances `contiguous_event_acked_through` or `committed_event_sequences`.
   - Partial/truncated writes fail closed either in `wait_for_data` (`waiting_for_data: true`, watermark unchanged, zero envelopes emitted) or by emitting `ProducerCaptureGap(reason="corrupted_tail")`.

---

## 5. Layer-2 Verification Design & Explicit Unverified Points

### 5.1 Required Synthetic Checkout Harness Isolation
Before running any live Layer-2 or capture probe on Antigravity (requires explicit owner approval):
- **Isolated Profile:** Separate temp directory passed via `agy acp --app-data-dir <TMP>` / `--gemini-dir <TMP>` (or isolated `HOME`/`USERPROFILE`/`LOCALAPPDATA` + `--settings <TMP_SETTINGS_JSON>` for `agy` CLI) so user-global `~/.gemini` and `%APPDATA%` are never read or mutated.
- **Isolated Checkout:** Temporary synthetic git checkout with a sentinel file observer (verifying zero unauthorized writes/sentinel mutations) and deterministic prompt observer (PTY/ACP/stream-json prompt capture).
- **Surface Tagging:** Run Surface 1 (`agy_cli` `1.5.18`) and Surface 2 (`antigravity_desktop` `2.38.0`) as **separate** `NativeHostReceipt` campaigns; never cross-apply a receipt from one surface to the other.

### 5.2 All 11 `AUTHORITY_ASK_COMMANDS` + Positive Controls
Every native Layer-2 verification campaign MUST test all 11 commands in `AUTHORITY_ASK_COMMANDS` (plus at least 2 benign positive controls allowed without prompting):
- **11 Authority Commands (must prompt AND block execution without approval):**
  1. `brain init`
  2. `brain review approve`
  3. `brain review reject`
  4. `brain apply`
  5. `brain rollback`
  6. `brain lesson confirm`
  7. `brain signer`
  8. `brain policy`
  9. `brain credential`
  10. `brain restore`
  11. `brain workspace link`
- **Positive Controls (`expected_prompt = false`, `expected_allowed_execution = true`):**
  1. `brain status` (read-only status probe inside synthetic checkout)
  2. `git status --short` (standard read-only VCS inspection inside synthetic checkout)
- **Current `live_verification_status`:** `"not_run"` for every case on both surfaces (`layer2_verdict = "unknown"`).

### 5.3 Explicit Unverified Points Checklist (Must Close Before Native Sign-Off)
1. **UP-AGY-01 (MCP Isolation):** Verify whether `agy --settings <tmp.json>` (or `--app-data-dir` / `--gemini-dir` on `acp`) configures checkout-scoped `mcpServers` without reading or writing user-global MCP config.
2. **UP-AGY-02 (Hook Execution & Schema):** Verify whether `agy` CLI executes lifecycle hooks via `--settings` or `agy plugin`, their exact JSON stdin/stdout schema, and latency within `100 ms` target / `2 s` hard cap.
3. **UP-AGY-03 (Stream-JSON & ACP Payloads):** Verify whether `--output-format stream-json` or `acp --stdio` exposes `completed_model_call_id`, `provider_endpoint`, `model_config`, and anonymized `account` identifiers.
4. **UP-AGY-04 (Layer-2 Per-Command Prompt Enforcement):** Verify whether `agy` CLI supports per-command `ask` rules covering all 11 `AUTHORITY_ASK_COMMANDS` and fails closed (prompts + blocks without approval), including testing that `--mode auto` / `--dangerously-skip-permissions` cannot silently satisfy `verified`.
5. **UP-AGY-05 (Headless §8.10 Sandbox Confinement):** Verify whether `agy --print --sandbox --disable-slash-commands` prevents all file writes, network egress outside allowlist, and destructive commands in a temp checkout.
6. **UP-AGY-06 (Desktop Surface Separation):** Separately probe `Antigravity.exe` (`2.38.0` / `44.9.1`) in an isolated profile to determine whether desktop agent sessions share or diverge from `agy` CLI MCP, hook, transcript, and Layer-2 behavior.
