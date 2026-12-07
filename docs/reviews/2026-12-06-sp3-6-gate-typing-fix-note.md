# SP3-6 Gate, Cross-Platform Typing & Python 3.14 Remediation Fix Note

- **Base sealed SHA:** `e38e91d3f06963bff12c973a597a732da208d139`
- **Triggering failures:**
  - Local `scripts/gate.py --python 3.11 --time-budget-s 600` at `e38e91d3` (`task-5652`, exited 1): `mypy` 103 errors in 6 files on Windows (`pyproject.toml` sets `[tool.mypy] files = ["src", "tests", "scripts"]`, `strict = true`), `pytest-shard-0` contention fail on `test_sp2_4_wheel_crash_matrix[handoff-serve@handoff.after_commit_before_ack]`, and `pytest-shard-1` timeout at `555.78s` (`test_job_seconds=600.219s`).
  - Hosted CI run `47624417505` at `e38e91d3`: `mypy` 138 errors in 9 files on Linux/macOS; Python 3.14 Linux/macOS `pytest` failed 2 tests (`test_snapshot_root_tree_junction_and_broken_symlink`, `test_snapshot_root_tree_root_entry_type_and_unreadable_reparse`); `windows-2022` Py 3.11 & Py 3.14 `part 2/6` failed 1 test (`test_snapshot_root_tree_junction_and_broken_symlink` at `e38e91d3:2911`).
  - Pre-SP3 baseline comparison: CI run `47313864341` on `bd4ef4b` also failed; `scripts/gate.py`, `tests/architecture/test_gate_receipt.py`, and `tests/integration/test_apply_backup_mode.py` (`e38e91d3:17611`) pre-existed with unnarrowed Windows-only symbols under `--platform linux`/`darwin`.

---

## Class 1: SP3 Port/Store Structural Protocol Conformance (`src/`)

1. **Invariant.** Concrete storage row/record models exposed through `SkillStorePort` and `SkillPolicyPort` must match the exact property set required by those protocols so production composition and tests pass `mypy` statically without `cast(...)` bypasses.
2. **Sibling sweep.**
   - Checked `src/superbrain/ports/_skill_ports.py`: `SkillRevisionView` declares `sections` (`HEAD:72`), which `SkillRevisionRow` (`src/superbrain/storage/_skill_models.py:62`) already provides; `SkillCandidateRow` (`src/superbrain/storage/_skill_delivery_store.py:27-95` at `e38e91d3`) wrapped `SkillRevisionRow` without forwarding `sections` -> added `@property def sections` (`HEAD:96-97`).
   - Checked `SkillActivationGrantView` (`src/superbrain/ports/_skill_ports.py:133-159` at `HEAD`) against `SkillActivationGrantRecord` (`src/superbrain/storage/_policy_skills_schema.py:83-103`) and all callers in `src/superbrain/application/_skills_activate.py`: `grant.sections` was never read anywhere in `application/` -> removed the dead property from `SkillActivationGrantView`.
   - Removed `cast(SkillStorePort, ...)` and `cast(SkillPolicyPort, ...)` from `src/superbrain/composition/_daemon_handoff_factory.py` (`e38e91d3:27-60` -> `HEAD:16-59`, covering `build_default_handoff_domain` `HEAD:16-45` and `build_default_skill_service` `HEAD:48-59`) so mypy enforces structural conformance directly. Other `cast(...)` calls in `src/superbrain/composition/` (`kernel_bridge.py`, `review_web_entry.py`, `doctor_probes_sp2.py`, `_daemon_deep_health.py`) target runtime-validated JSON/callback boundaries and were left unchanged.
3. **Lens table.**
   | Lens | Status | Notes |
   | --- | --- | --- |
   | 1. Crash between two durable steps | not applicable | Pure Protocol/property alignment; no durable write ordering changed. |
   | 2. Restore, rollback & migration rewind | not applicable | Exposes existing immutable `SkillRevisionRow.sections`; no migration/restore state altered. |
   | 3. Old binaries, old data, version fences | holds | Removed dead unreferenced field from View protocol and exposed existing DB row field (`None` on legacy rows). |
   | 4. Every path to the same invariant | fixed here | Removed composition `cast()` bypasses so production factories and tests enforce the same Port contract. |
   | 5. Concurrency, shutdown & cutoffs | not applicable | Side-effect-free property accessor; no locks or concurrency changes. |
   | 6. Authority, identity & scope | holds | Preserves exact `SkillStorePort` / `SkillPolicyPort` authorization & fence surface. |
   | 7. Fail closed at limits & unknown | holds | `SkillCandidateRow.sections` preserves `None` for legacy rows without guessing markdown sections. |
   | 8. What actually left, and to whom | not applicable | Internal read DTO conformance only; outbound serialization unchanged. |
   | 9. World outside the daemon | not applicable | No filesystem or external process boundary touched. |
   | 10. Evidence & oracles | fixed here | `mypy --platform win32/linux/darwin` checks all 595 files cleanly; `lint-imports` keeps `2 kept, 0 broken`. |
   | 11. Document agrees with itself | holds | `ports/_skill_ports.py`, `storage/_skill_delivery_store.py`, and `_daemon_handoff_factory.py` agree cleanly. |

---

## Class 2: Cross-Platform `sys.platform` Type Narrowing (`scripts/gate.py`, `test_gate_receipt.py`, `test_apply_backup_mode.py`)

1. **Invariant.** Platform-conditional definitions gated by `if sys.platform == "win32":` must only be referenced inside positively narrowed `sys.platform == "win32"` scopes (never behind negative-skip patterns or top-level unguarded helpers), without platform-specific `# type: ignore` comments that become unused on Windows.
2. **Sibling sweep.**
   - Checked `scripts/gate.py`: `_win_final_path_from_handle`, `_win_oserror_from_ntstatus`, and `_win_nt_open_relative` were defined outside `if sys.platform == "win32":` (`e38e91d3:1904-1972`), and `_GATE_CLOSE_HANDLE` was selected via inline ternary at `e38e91d3:2040` and `e38e91d3:2154` (all runtime callers were already Win32-only) -> moved the 3 helpers inside `if sys.platform == "win32":` (`HEAD:1903-1969`) and split both close loops into explicit `if sys.platform == "win32":` / `else:` (`HEAD:2033-2044`, `HEAD:2151-2160`).
   - Checked `tests/architecture/test_gate_receipt.py`: `_win_handle_final_path` (`HEAD:4983-5000`) used an early negative return and `_spy_create_w` (`HEAD:6602-6611`) referenced `_OBS_INVALID_HANDLE` without `sys.platform == "win32"`; sibling `_wrapped_gate_create` (`HEAD:5279-5299`) and `HEAD:6852` already guarded with `sys.platform == "win32"`. Fixed both `_win_handle_final_path` and `_spy_create_w`.
   - Checked `tests/integration/test_apply_backup_mode.py`: `e38e91d3:17607` called `if sys.platform != "win32": pytest.skip(...)` without `else:`, leaving `WindowsPermissionGuard` (`src/superbrain/adapters/os/permissions.py:383`) unnarrowed on POSIX -> moved Win32 body into `else:` (`HEAD:17607-17677`). Verified `0` OS branching outside `src/superbrain/adapters/os/`.
3. **Lens table.**
   | Lens | Status | Notes |
   | --- | --- | --- |
   | 1. Crash between two durable steps | not applicable | Control-flow narrowing preserves exact runtime execution on all OSes. |
   | 2. Restore, rollback & migration rewind | not applicable | No store/restore state altered. |
   | 3. Old binaries, old data, version fences | not applicable | Gate runner and tests only. |
   | 4. Every path to the same invariant | fixed here | Swept all `_GATE_*` and `_OBS_*` win32 references in `scripts/` and `tests/`. |
   | 5. Concurrency, shutdown & cutoffs | not applicable | Handle/fd close order and exception handling preserved verbatim. |
   | 6. Authority, identity & scope | holds | Confined handle identity checks in `scripts/gate.py` preserved unchanged. |
   | 7. Fail closed at limits & unknown | holds | Non-Win32 `_win_handle_final_path` still returns `None` explicitly. |
   | 8. What actually left, and to whom | not applicable | No outbound channel touched. |
   | 9. World outside the daemon | holds | No changes to confined walk/pin semantics on Win32 or POSIX. |
   | 10. Evidence & oracles | fixed here | `mypy` exited 0 on `--platform win32`, `--platform linux`, and `--platform darwin`; Win ACL checks passed on Py 3.11 & Py 3.14; `test_gate_receipt.py` & `test_gate_time_budget.py` passed. |
   | 11. Document agrees with itself | holds | Runtime skip/platform guards match mypy static types across OSes. |

---

## Class 3: Python 3.14 POSIX Fake Stat `st_mode` Compatibility (`tests/storage/test_sp3_skill_restore.py`)

1. **Invariant.** Test doubles replacing `os.lstat` results must expose standard `stat_result` fields read by the standard library across all supported Python versions (`3.11`–`3.14`) and platforms (`win32`, `linux`, `darwin`), including `st_mode`.
2. **Sibling sweep.**
   - Searched `tests/` for all `class _.*Stat|st_reparse_tag` (`test_sp3_skill_restore.py`, `test_gate_receipt.py`, `test_i4_r7_remediation.py`).
   - Verified `tests/architecture/test_gate_receipt.py` @HEAD:`2907-2911` (`_FakeReparseStat`) already set `st_mode = orig_lstat.st_mode`, while `tests/integration/test_i4_r7_remediation.py` wraps real `os.stat_result` objects (`st_mode` preserved).
   - Fixed `_FakeReparseStat` (`test_sp3_skill_restore.py` @HEAD:`2907-2910`) and `_NonMountReparseStat` (`test_sp3_skill_restore.py` @HEAD:`3071-3074`) to define `st_mode = stat.S_IFDIR`, matching directory reparse points when CPython 3.14 POSIX `Path.is_symlink()` -> `os.path.islink()` (imported by `posixpath.py` from `genericpath.py`) calls `os.lstat()` and reads `st.st_mode` outside the `try/except AttributeError`, without disturbing reparse-tag precedence in `_classify_fs_entry` (`HEAD:95-121`).
3. **Lens table.**
   | Lens | Status | Notes |
   | --- | --- | --- |
   | 1. Crash between two durable steps | not applicable | Test helper mock stat object only. |
   | 2. Restore, rollback & migration rewind | holds | `_classify_fs_entry` still detects junctions (`tag == 0xA0000003`) and non-mount reparse tags (`0x80000018`) before inspecting `st_mode`. |
   | 3. Old binaries, old data, version fences | not applicable | Test oracle only. |
   | 4. Every path to the same invariant | fixed here | Swept all fake stat doubles across `tests/`. |
   | 5. Concurrency, shutdown & cutoffs | not applicable | Pure synchronous stat test. |
   | 6. Authority, identity & scope | not applicable | Synthetic reparse point test double. |
   | 7. Fail closed at limits & unknown | holds | Unreadable reparse targets (`_UnreadableTarget`) remain non-equal across both unreadable roots. |
   | 8. What actually left, and to whom | not applicable | Local filesystem snapshot oracle test. |
   | 9. World outside the daemon | holds | Correctly exercises POSIX `Path.is_symlink()` and fallback `os.lstat()` paths. |
   | 10. Evidence & oracles | fixed here | `test_sp3_skill_restore.py` passes cleanly locally on Windows Py 3.11 & Py 3.14; POSIX `AttributeError` closure verified directly against CPython 3.14 `Lib/genericpath.py` (`islink` imported by `Lib/posixpath.py`) and awaits hosted Linux/macOS Py 3.14 CI runtime confirmation; negative reparse assertions remain intact. |
   | 11. Document agrees with itself | holds | Test docstrings and reparse oracle match CPython 3.14 `genericpath.islink` behavior. |

---

## Class 4: Windows Real Symlink Extended-Length `\\?\` Target Assertion (`tests/storage/test_sp3_skill_restore.py`)

1. **Invariant.** Test assertions over raw OS `os.readlink` symlink targets must match the exact expected target for the single expected entry (treating absent, duplicate, wrong, or unreadable `_UnreadableTarget` entries as non-matches without raising `TypeError`), permit `\\?\`-prefixed targets only when `sys.platform == "win32"`, and never swallow unexpected creation errors or skip native symlink verification on hosted CI.
2. **Sibling sweep.**
   - Checked via AST every `os.symlink(` call (**13 call sites across 8 files**: `test_gate_receipt.py` @HEAD:`4928,6226,7240,7241`, `test_i4_r9_doctor_payload_fault_classification.py`, `test_outbox_r8_migration_and_limits.py`, `test_outbox_r9_ack_cursor_bounds.py`, `test_kernel_daemon.py`, `test_kernel_native_receipt_contract.py`, `test_remediation_c04_r8_backup_files.py`, `test_sp3_skill_restore.py` @HEAD:`1433,1476,2995`) and every `Path.symlink_to(` call (**26 call sites across 24 files**: `test_apply_backup_mode.py:16449,18048`, `test_remediation_c04_r2_cas_siblings.py:59,214`, `test_doctor_fix.py`, `test_doctor_snapshot.py`, `test_remediation_c08_r8_root_links.py`, `test_i3_1_review_regressions.py`, `test_i3_4_restore_regressions.py`, `test_kernel_workspaces.py`, `test_remediation_c01_r4_reading_leftovers.py`, `test_remediation_c04_cas_shard_boundary.py`, `test_remediation_c04_r5_backup_cas_link.py`, `test_remediation_c04_r8_backup_files.py`, `test_kernel_native_receipt_contract.py`, `test_sp2_5_production_wiring.py`, `test_restore_epoch_and_expiry.py`, `test_i3_5_bootstrap_doctor_regressions.py`, `test_i3_3_review_regressions.py`, `test_change_proposal_and_journal.py`, `test_operator_service_and_verifiers_r2.py`, `test_bootstrap_and_doctor.py`, `test_t9_reserved_sibling_casefold.py`, `test_t9_endpoint_casefold.py`, `test_i3_2_hygiene_regressions.py`, `test_physical_fs_and_no_replace.py:39`). All other symlink/link tests verify physical-identity / confinement rejection (`IDENTITY_MISMATCH` / `UNSAFE_PATH`) or path-based link detection rather than raw `os.readlink` string equality.
   - Isolated helper `_matches_symlink_dst` (`HEAD:155-169`) verifies `len(vals) == 1` and `isinstance(vals[0], str)` before set lookup (`expected = {f"symlink:{dst}"}` + `f"symlink:\\\\?\\{dst}"` only when `win` is True).
   - Split native creation out of `test_snapshot_root_tree_junction_and_broken_symlink` (`HEAD:2881-2985`) into standalone `test_snapshot_root_tree_real_broken_symlink` (`HEAD:2988-3008`), which only skips in non-CI hosts (`GITHUB_ACTIONS != "true"`) on `NotImplementedError` / `WinError 1314` / `EPERM` / `EACCES` / `ENOTSUP` / `EOPNOTSUPP`, re-raises any other `OSError` (including unexpected errors like `FileNotFoundError`), and refuses to skip under `GITHUB_ACTIONS == "true"`.
3. **Lens table.**
   | Lens | Status | Notes |
   | --- | --- | --- |
   | 1. Crash between two durable steps | not applicable | Test assertion on symlink snapshot format only. |
   | 2. Restore, rollback & migration rewind | holds | `_snapshot_root_tree` raw target comparison unchanged. |
   | 3. Old binaries, old data, version fences | not applicable | Test oracle only. |
   | 4. Every path to the same invariant | fixed here | Swept via AST all 8 `os.symlink(` files (`13` call sites) and all 24 `Path.symlink_to(` files (`26` call sites, including 2 calls each in `test_apply_backup_mode.py:16449,18048` and `test_remediation_c04_r2_cas_siblings.py:59,214`, plus `tests/adapters/test_physical_fs_and_no_replace.py:39`) across `tests/`. |
   | 5. Concurrency, shutdown & cutoffs | not applicable | Synchronous test assertion. |
   | 6. Authority, identity & scope | not applicable | Does not weaken path confinement; only accepts OS `\\?\` spelling of exact `dst` on `win32`. |
   | 7. Fail closed at limits & unknown | fixed here | Missing entry, duplicate entry (both matching, mixed wrong target, and mixed `_UnreadableTarget`), `_UnreadableTarget` sentinel, wrong target, and `\\?\` prefix with `is_win=False` all return `False` without `TypeError`. Unexpected `os.symlink` errors raise instead of being swallowed. |
   | 8. What actually left, and to whom | not applicable | Local filesystem test only. |
   | 9. World outside the daemon | fixed here | Matches Windows NTFS `os.readlink` behavior on hosts with `SeCreateSymbolicLinkPrivilege` (`windows-2022`) while distinguishing missing local symlink privilege (`WinError 1314` / POSIX errno) from unexpected FS failures. |
   | 10. Evidence & oracles | fixed here | Verified locally on **Windows** Py 3.11 & Py 3.14: `test_snapshot_root_tree_junction_and_broken_symlink` passes all deterministic probes (`\\?\` present in snapshot, accepted with `is_win=True`, rejected with `is_win=False` simulating POSIX logic, wrong-target / absent-entry / `_UnreadableTarget` rejected); `test_snapshot_root_tree_real_broken_symlink` reports an honest `SKIPPED [1] ... OS symlink creation unavailable in non-CI host: OSError` on this unprivileged local Windows account. Live unmocked POSIX OS execution and privileged `windows-2022` OS execution (`GITHUB_ACTIONS == "true"`, non-skippable) await hosted 6-cell CI verification after reseal. |
   | 11. Document agrees with itself | holds | Revision-qualified citations (`@e38e91d3` vs `@HEAD`) and environment/privilege limits stated separately. |

---

## Class 5: Strict Test Typing, Verifier Contract & List Item Oracle (`tests/integration/test_sp3_skill_submission.py`, `test_sp3_skill_usage.py`, `test_kernel_send_attempts.py`, `test_mcp_v2_schema.py`, `test_sp3_skill_restore.py`)

1. **Invariant.** Test helpers and test doubles checked under `[tool.mypy] strict = true` must validate every element of collection assertions, type `JsonValue` containers accurately, narrow optional handles/dicts before access, and fail closed with the documented `BrainError` code for each rejection layer (`ErrorCode.INVALID_INPUT` for invalid arguments, over-cap inputs, or parser/wire-structure rejections; `ErrorCode.UNAUTHENTICATED` for failed signature verification or rejected OpenSSH verification exit codes) instead of leaking stdlib exceptions or referencing nonexistent enum members (`AssuranceLevel.NONE`).
2. **Sibling sweep.**
   - Checked all occurrences of `AssuranceLevel` across `src/` and `tests/`: `_kernel_approval.py:57-61` defines only `HUMAN_VERIFIED`, `HUMAN_PRESENT`, `KEY_AUTHORIZATION`, and `CONFIRM_ONLY`. For the `ApprovalChannel.SSH_KEY` Ed25519 path it represents, `_EdSshVerifier` (`test_sp3_skill_submission.py` @HEAD:`1563-1595`, `.verify` @HEAD:`1567-1595`) and `SshSigVerifier.verify` (`src/superbrain/adapters/auth/ssh_sig.py:34-35,119-156`) share pre-verification contract checks (`ErrorCode.INVALID_INPUT` for wrong channel/arguments, empty or `> 16 KiB` (`16 * 1024`) signatures, `parse_ssh_public_key` failures including bad Base64/header, and `> 8 MiB` (`8 * 1024 * 1024`) canonical messages), and diverge at inner key parsing/verification:
     - Production `SshSigVerifier` passes `public_key` onward to OpenSSH `ssh-keygen -Y verify`, returns `AssuranceLevel.KEY_AUTHORIZATION` (for `ssh-ed25519`) when OpenSSH exits `0`, and maps any non-zero OpenSSH exit code (`ssh_sig.py:209-210`) — whether from a mismatched signature or an inner key-blob/point rejection — to `ErrorCode.UNAUTHENTICATED`.
     - In-process `_EdSshVerifier` (`HEAD:1577-1595`) separates wire-blob parsing/key load from cryptographic verification: (a) structurally malformed inner SSH wire blobs (truncated body, `len(raw_pub) != pub_len`, `len(raw_pub) != 32`, trailing bytes; `HEAD:1580-1585`) and any `ValueError` from `Ed25519PublicKey.from_public_bytes(raw_pub)` (`HEAD:1594-1595`) are mapped by `_EdSshVerifier.verify` to `ErrorCode.INVALID_INPUT`; (b) `Ed25519PublicKey.from_public_bytes(raw_pub)` accepts 32-byte raw key payloads (both valid Ed25519 keys and non-canonical 32-byte point encodings), `Ed25519PublicKey.verify(signature, data)` then returns `None` for a valid key with a matching signature or raises `InvalidSignature` for a mismatched signature or non-canonical 32-byte point encoding, and `_EdSshVerifier.verify` returns `AssuranceLevel.KEY_AUTHORIZATION` after `Ed25519PublicKey.verify` succeeds (`HEAD:1590-1591`) or catches `InvalidSignature` and raises `ErrorCode.UNAUTHENTICATED` (`HEAD:1592-1593`).
     - FIDO `SSH_SK` / `SSH_SK_VERIFIED` flag checks remain covered separately by `SshSigVerifier` and `tests/adapters/test_approval_verifiers.py`. Inline boundary probes (`HEAD:1644-1803`) verify empty sig (`INVALID_INPUT`), `16 KiB` invalid sig (`UNAUTHENTICATED`), `16 KiB + 1` sig (`INVALID_INPUT`), exact `8 MiB` canonical message (`KEY_AUTHORIZATION` on valid sig, `UNAUTHENTICATED` on invalid sig), `8 MiB + 1` ASCII & multi-byte UTF-8 canonical messages (`INVALID_INPUT`), unsupported channels, bad base64/truncated/short/trailing-byte keys, and valid short signature (`KEY_AUTHORIZATION`).
   - Checked via AST all comprehensions filtering with `if isinstance(...)` across all 7 test files modified in `e38e91d3..HEAD` (`test_kernel_send_attempts.py`, `test_gate_receipt.py`, `test_mcp_v2_schema.py`, `test_apply_backup_mode.py`, `test_sp3_skill_submission.py`, `test_sp3_skill_usage.py`, `test_sp3_skill_restore.py`):
     - Full-collection assertions replaced with explicit per-element assertions: `test_sp3_skill_submission.py` (`7078be5:1910` -> `HEAD:2087-2092`) asserts `isinstance(item, dict)` and `isinstance(item["proposal_id"], str)` before `listed_ids.add(pid)`, and `test_gate_receipt.py` (`e38e91d3:195` -> `HEAD:195-200`) asserts `isinstance(p, dict)` for every element in `receipt["phases"]` before checking `phase_names == list(REQUIRED_PHASES)`.
     - Heterogeneous-dict / single-item selectors checked and left intact in `test_gate_receipt.py`: `HEAD:1233` (extracting string artifact paths from mixed-type `step.values()`), `HEAD:1251` (single matching `step` lookup by `command == call.argv`), and `HEAD:1778` (selecting `name == "pytest"` step dicts); `0` unvalidated homogeneous-collection assertions remain.
     - Remaining 5 modified test files: `0` `if isinstance(...)` comprehensions.
   - Applied strict mypy annotations and narrowing across `test_sp3_skill_submission.py` (`full_patch`, typed `_KernelTxR9` tx helpers replacing untyped lambdas), `test_sp3_skill_usage.py` (`assert domain is not None` in 3 tests covering 8 `.render_stored` calls), `test_sp3_skill_restore.py` (`_get_attr`/`_swap_attr`, `_UnreadableTarget` return hints, `Literal["store", "policy"]`, `trust_generation is not None`, `Any` callback signatures, `JsonValue` args, removing stale `# type: ignore`s), `test_kernel_send_attempts.py` (`JsonValue`-typed payload tuples/lists), and `test_mcp_v2_schema.py` (`JsonValue`-typed bad/good schema parity cases).
3. **Lens table.**
   | Lens | Status | Notes |
   | --- | --- | --- |
   | 1. Crash between two durable steps | holds | Crashpoint & replay test assertions are unchanged; only static types narrowed. |
   | 2. Restore, rollback & migration rewind | holds | All restore/race/pin/epoch assertions in `test_sp3_skill_restore.py` preserved intact. |
   | 3. Old binaries, old data, version fences | holds | Schema/wire parity and legacy ReadAck HMAC tests remain full coverage. |
   | 4. Every path to the same invariant | fixed here | Fixed all 595 files checked by `mypy --platform win32/linux/darwin` (`0` errors, `0` unused ignores); swept via AST all `if isinstance(...)` comprehensions across all 7 modified test files and `AssuranceLevel` usages across `src/` & `tests/`; scoped `_EdSshVerifier` comparison strictly to shared checks vs post-`parse_ssh_public_key` divergence (`SshSigVerifier` OpenSSH delegation vs local blob parsing). |
   | 5. Concurrency, shutdown & cutoffs | holds | Mid-tx lock contention probes (`_mutating_hold_lock`, `_racing_apply_reconcile`, `_r9_race_acq`) preserve identical synchronization. |
   | 6. Authority, identity & scope | fixed here | `_EdSshVerifier.verify` shares `INVALID_INPUT` (bad channel/args, empty/`> 16 KiB` sig, `parse_ssh_public_key` failure, `> 8 MiB` message) with `SshSigVerifier`; during verification it returns `KEY_AUTHORIZATION` only for a valid key with a matching signature, maps inner wire-blob/length errors and `from_public_bytes` `ValueError` to `INVALID_INPUT`, and maps failed cryptographic verify (`InvalidSignature`, including mismatched signatures and non-canonical 32-byte point encodings) to `UNAUTHENTICATED` (aligning with OpenSSH non-zero exit -> `UNAUTHENTICATED` at `ssh_sig.py:209-210`). |
   | 7. Fail closed at limits & unknown | fixed here | Signature `> 16 KiB` (`<= 16 KiB` accepted into verify), canonical message `> 8 MiB` (`== 8 MiB` accepted into verify), empty signature, bad Base64, truncated/trailing wire blobs, `pub_len != 32`, `ValueError` on key load, wrong key type, and non-`dict`/non-`str` `proposals_dan` or `receipt["phases"]` elements all fail closed with `INVALID_INPUT` / assertion failure; mismatched signatures and non-canonical 32-byte points fail closed at verification with `UNAUTHENTICATED`. |
   | 8. What actually left, and to whom | holds | Redaction & outbound receipt checks preserved intact. |
   | 9. World outside the daemon | holds | Filesystem link/reparse/enumeration error tests remain fail-closed. |
   | 10. Evidence & oracles | fixed here | Verified on local Windows Py 3.14 after R4 fixes via `ruff check src/ tests/ scripts/` (`exit 0`), `lint-imports` (`2 kept, 0 broken`), `mypy` x 3 platforms (`0` errors / 595 files), and `test_gate_receipt.py::test_receipt_binds_source_phases_and_platform` + `test_imports.py` + `test_sp3_skill_contract.py` + `test_sp3_skill_restore.py` + `test_sp3_skill_submission.py` (`32 passed, 1 skipped` [non-CI OS symlink privilege]); Windows Py 3.11 (`21 passed, 1 skipped` on `test_sp3_skill_restore.py` + `test_sp3_skill_submission.py`) verified at `3182d54` (SP3 tests unchanged at HEAD). |
   | 11. Document agrees with itself | holds | All revision-qualified lines, verifier branch scope/limits, and Windows-only vs CI-pending evidence match current HEAD. |
