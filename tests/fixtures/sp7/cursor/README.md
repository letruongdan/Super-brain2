# Cursor SP7 Readiness Fixture Pack & Layer-2 Matrix

- **Status:** `not_installed` on current Windows survey host (`win32`, verified read-only on `2026-12-06`).
- **Probe Evidence (read-only binary/package existence only; zero private config reads):**
  - `Get-Command cursor`, `Get-Command cursor.cmd`, `Get-Command cursor-agent` -> not found on `PATH`.
  - `%LOCALAPPDATA%\Programs\cursor`, `%LOCALAPPDATA%\Programs\Cursor`, `%ProgramFiles%\Cursor`, `%ProgramFiles(x86)%\Cursor` -> all `False`.
  - `Get-AppxPackage *cursor*` -> empty.
  - Windows `Uninstall` registry keys (`HKLM`, `WOW6432Node`, `HKCU`) matching `*Cursor*` -> `0` entries.
  - Private user directories (`~/.cursor`, `%APPDATA%\Cursor`) were intentionally **not** accessed.

## Files in This Directory

1. `cursor_capture_fixtures.json` (`sp7-harness-fixture-v1`) — Synthetic capture continuity, `SessionSegment`, `ExposureEvidence`, Event-vs-CaptureGap ACK separation, out-of-order watermark, and fail-closed rejection fixtures pinned to SP2 `bd4ef4b`.
2. `cursor_layer2_matrix.json` (`sp7-layer2-matrix-v1`) — Synthetic Layer-2 probe matrix covering all 11 `AUTHORITY_ASK_COMMANDS` plus 3 positive controls, gated on installation (`observed_version: "not_installed"`, all `live_verification_status: "not_run"`).

## Upgrade Gate Before Live Survey

No `cursor_native_survey_receipt.json` may be issued with `receipt_kind: "native"` or `layer2_verdict: "verified"` until:
1. Cursor is installed on the target Windows host and its exact binary version is observed read-only (`--version` / installer metadata).
2. A D8-scoped synthetic checkout + isolated user-data/profile probe plan is approved by the project owner.
3. Live Layer-2 execution proves all 11 `AUTHORITY_ASK_COMMANDS` prompt and block without approval while positive controls execute without spurious prompts, and a signed `sp7-native-host-receipt-v1` receipt is captured.
