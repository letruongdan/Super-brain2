# Cursor SP7 Installation Inventory, Readiness Kit, and Layer-2 Matrix

**Date:** `2026-12-06`  
**OS / Architecture:** Windows (`win32`)  
**Pinned SP2 Contract:** `bd4ef4bab7e0066589565de88935e0f97e6d683b` (`mcp-tools-v2`)  
**Current Readiness Status:** `not_installed` (gated on installation and owner D8 approval)

---

## 1. Read-Only Installation Probe Results (`win32`)

Consistent with SP1 I2 (`sp1-increment2-native-checklist.md` §2) and SP7 privacy guardrails, only read-only binary/package existence checks were executed. Private user directories (`~/.cursor`, `%APPDATA%\Cursor`) were **not** read.

| Probe Target | Command / Check Executed | Observed Result |
| --- | --- | --- |
| `cursor` on `PATH` | `Get-Command cursor` | Absent (empty) |
| `cursor.cmd` on `PATH` | `Get-Command cursor.cmd` | Absent (empty) |
| `cursor-agent` on `PATH` | `Get-Command cursor-agent` | Absent (empty) |
| `%LOCALAPPDATA%\Programs\cursor` / `Cursor` | `Test-Path` | `False` |
| `%ProgramFiles%\Cursor` / `%ProgramFiles(x86)%\Cursor` | `Test-Path` | `False` |
| Windows MSIX / Appx (`*cursor*`) | `Get-AppxPackage *cursor*` | Absent (empty) |
| Windows Uninstall Registry (`HKLM`, `WOW6432Node`, `HKCU`) | DisplayName `-match 'Cursor'` | `0` entries |

**Conclusion:** Cursor is confirmed **`not_installed`** on this Windows survey host. Any future live survey or Layer-2 claim MUST remain gated until Cursor is installed and re-probed.

---

## 2. Surface & Capability Matrix (Fail-Closed Baseline)

Because Cursor is not installed on the current host, all host-specific runtime surfaces remain unverified (`unknown` / `unavailable` / `not_run`). No desktop GUI or CLI behavior is assumed from other editors.

| Capability Area | Observed State (`cursor`) | Fail-Closed Rule While Unverified |
| --- | --- | --- |
| Binary version & surface (`--version` / MSIX) | `not_installed` | Reject any receipt claiming `host_version` other than `"not_installed"` or `"unknown"` |
| Isolated profile / checkout scoping (`--user-data-dir` / per-window MCP shim) | `unknown` | Require explicit D8 multi-checkout probe (`A`, `B` same repo, `C` different repo) before accepting D3 isolation |
| Hook / extension capture API & schema | `unknown` | Never fabricate `sent_to_recipient` or `tool_observed`; fall back to `"unknown"` / `"unavailable"` |
| Local transcript path & permissions | `unknown` | Never read `~/.cursor` or `%APPDATA%\Cursor` without explicit owner D8 scope and physical path/ACL checks |
| Recipient metadata (`provider_endpoint_digest`, `model_config_digest`, `account_digest`) | `unknown` | Incomplete `RecipientProfile` forces `ExposureEvidence == "unknown"` |
| Layer-2 `ask` rule enforcement (11 `AUTHORITY_ASK_COMMANDS`) | `not_run` | `terminal` approvals disabled; `live_verification_status` pinned to `"not_run"` |

---

## 3. Readiness Kit Artifacts

- [README.md](file:///C:/Users/letru/.gemini/antigravity/worktrees/f1ee2160-f09f-4d53-8a7b-a79c953d284d/swarm-sp7-common-f69f777e/tests/fixtures/sp7/cursor/README.md) — Readiness overview and D8 upgrade gate.
- [cursor_capture_fixtures.json](file:///C:/Users/letru/.gemini/antigravity/worktrees/f1ee2160-f09f-4d53-8a7b-a79c953d284d/swarm-sp7-common-f69f777e/tests/fixtures/sp7/cursor/cursor_capture_fixtures.json) — 11 synthetic fixture cases (`schema_version: "sp7-harness-fixture-v1"`, `observed_version: "not_installed"`) covering `local_capture -> local_only`, `model_io` complete proof -> `sent_to_recipient`, incomplete `RecipientProfile` -> `unknown`, mid-session recipient switch -> new `SessionSegment`, exact `dedup`, conflicting duplicate `reject`, missing required fields `reject`, `FORBIDDEN_CLIENT_CAPTURE_KEYS` `reject`, out-of-order watermark preservation, `ProducerCaptureGap` separated ACK, and truncated-tail `wait_for_data`.
- [cursor_layer2_matrix.json](file:///C:/Users/letru/.gemini/antigravity/worktrees/f1ee2160-f09f-4d53-8a7b-a79c953d284d/swarm-sp7-common-f69f777e/tests/fixtures/sp7/cursor/cursor_layer2_matrix.json) — Synthetic Layer-2 probe matrix (`schema_version: "sp7-layer2-matrix-v1"`, `observed_version: "not_installed"`) covering all 11 `AUTHORITY_ASK_COMMANDS` and 3 positive controls, with every `live_verification_status == "not_run"`.

---

## 4. Layer-2 Execution & Upgrade Gate (When Cursor Is Installed)

Before generating `tests/fixtures/sp7/cursor/cursor_native_survey_receipt.json` with `receipt_kind: "native"`:

1. **Read-only installation & surface probe:** Record actual `cursor --version` / package metadata (`observed_surface`, `observed_version`, `win32`) and update `tests/fixtures/sp7/cursor/` matrices without guessing unobserved desktop behavior.
2. **D8 isolated sandbox setup:** Provision an isolated Cursor user-data dir + extensions dir + synthetic checkouts (`A`, `B`, `C`) with no access to `~/.cursor`, sentinel side-effect observers (`sentinel_execution_observer`), and prompt capture (`prompt_observer`).
3. **11-command + positive-control verification:** Execute each of the 11 `AUTHORITY_ASK_COMMANDS` without approval and verify BOTH a user prompt occurs AND sentinel execution is blocked; execute all `>= 2` positive controls and verify they succeed without prompt.
4. **Signed `sp7-native-host-receipt-v1` receipt:** Emit a receipt over a registered non-fixture `observation_channel` containing verified `shim_build_digest`, `config_digest`, redacted `observed_calls`, `outcome: "passed"`, `layer2_verdict: "verified"`, and valid canonical `receipt_digest`.
