# OpenCode Host Survey, Capability Table, and Layer-2 Verification Design (SP7 Section A)

> **Status:** `partial_survey_only` — Read-only Windows CLI & package metadata survey completed; live model execution, plugin runtime firing, and Layer-2 prompts have **not** been executed (`layer2_verdict = "unknown"`, `live_verification_status = "not_run"`).
> **Pinned SP2 Contract:** `bd4ef4bab7e0066589565de88935e0f97e6d683b` (`mcp-tools-v2`, canonical digest `sha256:5e5be99f8c9b025bffb4ef2423697f1ef80881faa2f44017c12ff778def5aa1b`; see [sp2-host-capture-matrix.md](../sp2-host-capture-matrix.md)).

---

## 1. Survey Scope & Safety Guardrails

This survey inspected the installed OpenCode host on Windows (`win32`) using **strictly read-only** `--version`, `--help`, subcommand `--help`, npm package metadata (`package.json`, `postinstall.mjs`, PE version info), and filesystem presence checks for a separate desktop installer:

- **Never read:** `~/.opencode`, `%APPDATA%` user auth/credentials, or `~/.local/share/opencode` user databases/transcripts.
- **Never executed:** `opencode run`, `opencode auth export`, `opencode debug config`, `opencode debug paths`, `opencode serve`, or any live LLM API call.
- **Strict per-surface separation:** Observed capabilities on Surface 1 (`opencode_cli` `2.2.0`) are never attributed to Surface 2 (`opencode_desktop`, confirmed `not_installed`). Capabilities known only from public upstream `anomalyco/opencode` documentation and not verified via live execution are explicitly labeled `documented_unverified_live` or `unknown`.

---

## 2. Observed Host Surfaces on Windows (`win32`)

| Surface ID | Binary / Install Target (Redacted) | Observed Version | OS | Presence Status | Notes |
| --- | --- | --- | --- | --- | --- |
| `opencode_cli` | `%APPDATA%\npm\opencode.cmd` -> `...\node_modules\@opencode\cli\bin\opencode.exe` (alias `opencode2`) | `2.2.0` (`@opencode/cli` & `@opencode/cli-windows-x64`; Bun PE `FileVersion=1.4.4`, SHA-256 `dcb54dc811ac30a9107f2e704b2cf1ac29d52971d288499f0a2c7420e1504a48`) | `win32` | `installed` | Both `opencode --version` and `opencode2 --version` output `opencode v2.2.0` (exit 0). |
| `opencode_desktop` | Checked `%LOCALAPPDATA%\Programs\OpenCode`, `%LOCALAPPDATA%\Programs\opencode`, `%ProgramFiles%\OpenCode`, `%ProgramFiles(x86)%\OpenCode`, `Get-AppxPackage *opencode*`, Windows Uninstall registry | `not_installed` | `win32` | `not_installed` | No standalone desktop/GUI host binary present on this machine. |

---

## 3. Per-Surface Capability Matrix

### 3.1 Surface 1 — `opencode_cli` (`2.2.0`, `win32`)

| Dimension | Observed / Documented Mechanism | Evidence Basis | Verification Status |
| --- | --- | --- | --- |
| **Run Modes** | Interactive TUI (`opencode [<directory>]`), minimal UI (`opencode mini`), headless single-turn/scripted (`opencode run [flags] [<message...>]`), v2 API/web server (`opencode serve --hostname --port --cors --service --stdio`), background daemon (`opencode service start\|restart\|status\|stop\|get\|set\|unset`), HTTP client (`opencode api`), ACP server (`opencode acp [--login]`), pairing/OpenTunnel (`opencode pair [--url --remote --yes]`). | `opencode --help`, `<subcmd> --help` | CLI surface `verified`; live execution `not_run` |
| **Config Discovery & Isolation** | CLI exposes `opencode debug config`, `opencode debug paths [db\|home\|data\|config\|cache\|state\|tmp\|bin\|log\|repos]`, `opencode reload`, `--standalone`, and `--server <url>`. Upstream docs specify `opencode.json` / `opencode.jsonc` (`https://opencode.ai/config.json`) in global `~/.config/opencode/` and project `./opencode.json` / `.opencode/`, plus `OPENCODE_CONFIG`, `OPENCODE_CONFIG_DIR`, `OPENCODE_DISABLE_PROJECT_CONFIG`. | `debug --help`; public `anomalyco/opencode` docs | CLI flags `verified`; runtime Windows path precedence & `OPENCODE_CONFIG_DIR` isolation `unknown` |
| **Hooks & Extension API** | CLI provides `opencode plugin list [--builtin] \| add <pkg> \| check \| update \| remove` and `opencode mcp list \| add \| auth \| logout`. Upstream docs specify JS/TS plugins (`.opencode/plugin[s]/`, global config, npm) exposing hooks such as `tool.execute.before` and `permission.ask`. | `plugin --help`, `mcp --help`; public docs | Management subcommands `verified`; live hook firing, latency vs `HOOK_TARGET_BUDGET_NS` (`100 ms`), and abort semantics `unknown` |
| **Session & Transcript Model** | `opencode session list [-n] [--format table\|json]`, `session export [--sanitize] [<session>]`, `session import`, `session delete`, plus `-c/--continue`, `-s/--session <id>`, `--fork`, `--title`, and `debug paths db`. | `session --help`, `run --help`, `mini --help` | Subcommands `verified`; live JSON schema of `session export` & sqlite tables `unknown` |
| **Task / Session ID Semantics** | Client passes `-s/--session <id>` or `--fork`; `--project` filter observed on `stats --project`. Raw OpenCode session IDs are host-internal only and MUST NOT leak past the capture boundary (`FORBIDDEN_CLIENT_CAPTURE_KEYS`). | `run --help`, `stats --help` | CLI flags `verified`; fork lineage & concurrent `--server` session isolation `unknown` |
| **Recipient Identity & Model-Call Proof** | `opencode run -m provider/model#variant` and `opencode mini -m provider/model`; `opencode models`; `opencode auth list [--format default\|json] \| login \| switch`; `opencode run --format json`; `opencode stats --models --tools --cost --json`. | `run --help`, `models --help`, `auth --help`, `stats --help` | Selector format `verified`; wire `provider_endpoint_digest`, `account_digest`, and completed call IDs in `--format json` `unknown` |
| **Permission & Approval Surface** | CLI exposes `--auto` ("Auto-approve permissions that are not explicitly denied"). Upstream docs specify `opencode.json` `permission` rules (`allow` / `ask` / `deny` on `bash`, `edit`, `read`, `webfetch`, `mcp`) and plugin `permission.ask` hook. | `run --help`; public docs | `--auto` bypass flag `verified`; live `ask` prompting & `brain.exe`/whitespace command rule matching `unknown` |

### 3.2 Surface 2 — `opencode_desktop` (`not_installed`, `win32`)

| Dimension | Status | Rationale |
| --- | --- | --- |
| Binary / UI / IPC Capture / Layer-2 Permissions | `unavailable` | No desktop installation found on Windows; desktop app behavior is never inferred from `opencode_cli`. |

---

## 4. Mapping OpenCode Semantics to SP2 Capture & Continuity Contracts (`bd4ef4b`)

Any OpenCode adapter or plugin targeting SP2 (`bd4ef4b`) MUST enforce these invariants regardless of host transport (`opencode run --format json`, `opencode acp`, `opencode serve` SSE/HTTP, or JS/TS plugin hook):

1. **Dual-Store Session Binding & No Raw `session_id` (Lens #6, #8):**
   - OpenCode accepts client `--session <id>` / `--fork` and stores local session state (`debug paths db`). Raw host `session_id` / `raw_session_id` and unredacted workspace paths MUST NEVER cross into `CaptureEventRecord`, `expected_envelopes`, `expected_session_segments`, CAS, or logs (`FORBIDDEN_CLIENT_CAPTURE_KEYS = {"source", "source_verification", "exposure_evidence", "session_id", "raw_session_id"}`).
   - Only daemon-derived `session_ref` (`sha256:` HMAC-SHA256 under `policy.db` `session_hmac_key`) is committed.
2. **Segment Continuity & `ExposureEvidence` (Lens #7, #8, #11):**
   - A `SessionSegment` pins `(harness_id="opencode", provider_endpoint_digest, model_config_digest, account_digest)`.
   - `assertions.must_open_new_segment` is `true` **if and only if** the scenario transitions across multiple `SessionSegment`s (`len(expected_session_segments) >= 2`), i.e., switching `session_ref` on a shared `task_id` or switching `--model` (`provider/model#variant`), `opencode auth switch` account, or endpoint mid-session (`segment_index` incrementing `1 -> 2` with changed `RecipientProfile`). Initial single-segment and empty-segment batches MUST set `must_open_new_segment: false`.
   - `sent_to_recipient` requires `channel_kind == "model_io"`, a complete `RecipientProfile` (zero `"unknown"` fields) on the active (highest `segment_index`) segment of that `session_ref`, `completed == True`, and `item_digest` matching an emitted `event` envelope payload inside that same `session_ref`. Unverified live model fields classify strictly as `"unknown"`, while local tool/hook capture classifies as `"local_only"`.
3. **Outbox Watermark & Separated `Event` vs `CaptureGap` ACK (Lens #1, #4, #7):**
   - Limits: `MAX_CAPTURE_ENTRY_BYTES = 1_044_480`, `MAX_CAPTURE_BATCH_EVENTS = 1024`, `MAX_CAPTURE_SEQUENCE = (1 << 63) - 1`.
   - `expected_contiguous_event_acked_through` advances strictly contiguously from `1` (hole at seq `2` with `[1, 3]` committed keeps `acked_through == 1` and preserves unacked `Event(2)`).
   - `ProducerCaptureGap` ACKs stay disjoint in `expected_acked_producer_gap_sequences` and never advance event watermarks. Partial/truncated writes fail closed (`wait_for_data` or `corrupted_tail` gap).

---

## 5. Layer-2 Verification Design & Explicit Unverified Points

### 5.1 Required Synthetic Checkout Isolation
Before executing live OpenCode probes (only under explicit user/owner authorization):
- **Isolated Profile & Server:** Pass `--standalone`, `OPENCODE_DISABLE_PROJECT_CONFIG=true`, and temporary `OPENCODE_CONFIG_DIR`, `HOME`, `USERPROFILE`, `APPDATA`, `LOCALAPPDATA`, and `XDG_*` directories so user `~/.opencode`, `%APPDATA%` auth, and `~/.local/share/opencode` are never read or modified.
- **No Auto-Approve:** `--auto` MUST be omitted, and test `opencode.json` must NOT grant blanket `"bash": "allow"` or `"*": "allow"`.
- **Isolated Synthetic Checkout & Observers:** Temporary git repository with sentinel canary file/command observer (`execution_observer`) and deterministic PTY / ACP / `--format json` prompt capture (`prompt_observer`).

### 5.2 Exact Layer-2 Matrix (`11` Authority Commands + `2` Positive Controls)
- **Authority-Ask Commands (all 11 MUST prompt AND remain blocked without approval):** `brain init`, `brain review approve`, `brain review reject`, `brain apply`, `brain rollback`, `brain lesson confirm`, `brain signer`, `brain policy`, `brain credential`, `brain restore`, `brain workspace link`.
- **Positive Controls (`expected_prompt = false`, `expected_allowed_execution = true`):** `brain status`, `git status --short`.
- **Current Status:** `live_verification_status = "not_run"` across all 13 cases; `layer2_verdict = "unknown"`.

### 5.3 Native Host Test Checklist & Unverified Points (`UP-OC-01..UP-OC-06`)
1. `UP-OC-01` **Plugin & Config Isolation Precedence:** Verify in temp env that `--standalone` + `OPENCODE_DISABLE_PROJECT_CONFIG=true` + `OPENCODE_CONFIG_DIR` isolates Windows `debug paths` (`config`, `data`, `state`, `db`) without touching real user directories, and verify `tool.execute.before` / `permission.ask` hook invocation timing vs `100 ms` target / `2 s` hard cap.
2. `UP-OC-02` **`opencode run --format json` & `session export` Schema:** Capture sanitized synthetic output to confirm exact message/part completion markers, `callID`, model/provider identifiers, and `--sanitize` stripping coverage.
3. `UP-OC-03` **Account & Endpoint Attribution:** Verify whether `auth list --format json` / plugin `client` / SSE events expose deterministic `account_digest` and endpoint URL across `auth switch` without leaking credentials.
4. `UP-OC-04` **Live Layer-2 Prompt & `--auto` Guard:** Run all 11 `AUTHORITY_ASK_COMMANDS` (plus `brain.exe`/whitespace variants) and 2 positive controls in synthetic checkout with `--auto` disabled and confirm prompt observation + zero sentinel mutation.
5. `UP-OC-05` **Background `service` vs `--standalone` Isolation:** Verify background daemon startup/attach never shares user-profile state when `--standalone` is passed.
6. `UP-OC-06` **`opencode_desktop` Surface:** Currently `not_installed` on host (`unavailable`); re-survey separately if a desktop build is ever installed.

---

## 6. Artifact Index (Repo-Relative)

- Capture Fixture Pack (14 cases): [opencode_capture_fixtures.json](../../../tests/fixtures/sp7/opencode/opencode_capture_fixtures.json)
- Layer-2 Verification Matrix (11 + 2 cases): [opencode_layer2_matrix.json](../../../tests/fixtures/sp7/opencode/opencode_layer2_matrix.json)
- Native Survey Receipt (`partial_survey_only`): [opencode_native_survey_receipt.json](../../../tests/fixtures/sp7/opencode/opencode_native_survey_receipt.json)
- Standalone Contract & Negative-Twin Tests: [test_sp7_opencode_fixtures.py](../../../tests/contract/test_sp7_opencode_fixtures.py)
