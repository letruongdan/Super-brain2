# SP3-6 Gate, Cross-Platform Typing & Python 3.14 Remediation Fix Note

- **Base sealed SHA:** `e38e91d3f06963bff12c973a597a732da208d139`
- **Triggering failures:**
  - Local `scripts/gate.py --python 3.11 --time-budget-s 600` (`task-5652`, exited 1): `mypy` 103 errors in 6 files on Windows (previous checks only ran `mypy src/`; `pyproject.toml` sets `[tool.mypy] files = ["src", "tests", "scripts"]`, `strict = true`), `pytest-shard-0` contention fail on `test_sp2_4_wheel_crash_matrix[handoff-serve@handoff.after_commit_before_ack]`, and `pytest-shard-1` timeout at `555.78s` (`test_job_seconds=600.219s`).
  - Hosted CI run `47624417505` (`e38e91d3`): `mypy` 138 errors in 9 files on Linux/macOS; Python 3.14 Linux/macOS `pytest` failed 2 tests (`test_snapshot_root_tree_junction_and_broken_symlink`, `test_snapshot_root_tree_root_entry_type_and_unreadable_reparse`); `windows-2022` Py 3.11 & Py 3.14 `part 2/6` failed 1 test (`test_snapshot_root_tree_junction_and_broken_symlink` at line 2911).
  - Pre-SP3 baseline comparison: CI run `47313864341` on `bd4ef4b` also failed; `scripts/gate.py`, `tests/architecture/test_gate_receipt.py`, and `tests/integration/test_apply_backup_mode.py` (`L17611`) pre-existed with unnarrowed Windows-only symbols under `--platform linux`/`darwin`.

---

## Class 1: SP3 Port/Store Structural Protocol Conformance (`src/`)

1. **Invariant.** Concrete storage row/record models exposed through `SkillStorePort` and `SkillPolicyPort` must match the exact property set required by those protocols so production composition and tests pass `mypy` statically without `cast(...)` bypasses.
2. **Sibling sweep.**
   - Checked `src/superbrain/ports/_skill_ports.py`: `SkillRevisionView` declares `sections` (`L72`), which `SkillRevisionRow` (`src/superbrain/storage/_skill_models.py:62`) already provides; `SkillCandidateRow` (`src/superbrain/storage/_skill_delivery_store.py:27-95`) wrapped `SkillRevisionRow` without forwarding `sections` -> added `@property def sections` (`L96-97`).
   - Checked `SkillActivationGrantView` (`src/superbrain/ports/_skill_ports.py:133-160`) against `SkillActivationGrantRecord` (`src/superbrain/storage/_policy_skills_schema.py:83-103`) and all callers in `src/superbrain/application/_skills_activate.py`: `grant.sections` was never read anywhere in `application/` -> removed the dead property from `SkillActivationGrantView`.
   - Removed `cast(SkillStorePort, ...)` and `cast(SkillPolicyPort, ...)` from `src/superbrain/composition/_daemon_handoff_factory.py:27-60` so mypy enforces structural conformance directly. Other `cast(...)` calls in `src/superbrain/composition/` (`kernel_bridge.py`, `review_web_entry.py`, `doctor_probes_sp2.py`, `_daemon_deep_health.py`) target runtime-validated JSON/callback boundaries and were left unchanged.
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
   - Checked `scripts/gate.py`: `_win_final_path_from_handle`, `_win_oserror_from_ntstatus`, and `_win_nt_open_relative` were defined outside `if sys.platform == "win32":` (`L1904-1972`), and `_GATE_CLOSE_HANDLE` was selected via inline ternary at `L2040` and `L2154` (all runtime callers were already Win32-only) -> moved the 3 helpers inside the `if sys.platform == "win32":` block (`L1903-1971`) and split both close loops into explicit `if sys.platform == "win32":` / `else:`.
   - Checked `tests/architecture/test_gate_receipt.py`: `_win_handle_final_path` (`L4978`) used an early negative return and `_spy_create_w` (`L6597`) referenced `_OBS_INVALID_HANDLE` without `sys.platform == "win32"`; sibling `_wrapped_gate_create` (`L5279`) and `L6847` already guarded with `sys.platform == "win32"`. Fixed both `_win_handle_final_path` and `_spy_create_w`.
   - Checked `tests/integration/test_apply_backup_mode.py`: `L17607` called `if sys.platform != "win32": pytest.skip(...)` without `else:`, leaving `WindowsPermissionGuard` (`src/superbrain/adapters/os/permissions.py:383`) unnarrowed on POSIX -> moved Win32 body into `else:`. Verified `0` OS branching outside `src/superbrain/adapters/os/`.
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
   | 10. Evidence & oracles | fixed here | `mypy` exited 0 on `--platform win32`, `--platform linux`, and `--platform darwin`; Win ACL checks passed on Py 3.11 & 3.14; `test_gate_receipt.py` & `test_gate_time_budget.py` passed. |
   | 11. Document agrees with itself | holds | Runtime skip/platform guards match mypy static types across OSes. |

---

## Class 3: Python 3.14 POSIX Fake Stat `st_mode` Compatibility (`tests/storage/test_sp3_skill_restore.py`)

1. **Invariant.** Test doubles replacing `os.lstat` results must expose standard `stat_result` fields read by the standard library across all supported Python versions (`3.11`–`3.14`) and platforms (`win32`, `linux`, `darwin`), including `st_mode`.
2. **Sibling sweep.**
   - Searched `tests/` for all `class _.*Stat|st_reparse_tag` (`test_sp3_skill_restore.py`, `test_gate_receipt.py`, `test_i4_r7_remediation.py`).
   - Verified `test_gate_receipt.py:2902` (`_FakeReparseStat`) already set `st_mode = orig_lstat.st_mode`, while `test_i4_r7_remediation.py` wraps real `os.stat_result` objects (`st_mode` preserved).
   - Fixed `_FakeReparseStat` (`test_sp3_skill_restore.py:2888`) and `_NonMountReparseStat` (`test_sp3_skill_restore.py:2990`) to define `st_mode = stat.S_IFDIR`, matching directory reparse points under POSIX Python 3.14 `os.path.islink()` without disturbing reparse-tag precedence in `_classify_fs_entry`.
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
   | 10. Evidence & oracles | fixed here | `test_sp3_skill_restore.py` passes cleanly locally on Windows Py 3.11 & Py 3.14; POSIX `AttributeError` closure verified directly in CPython 3.14 `Lib/posixpath.py` and awaits hosted Linux/macOS Py 3.14 CI confirmation; negative reparse assertions remain intact. |
   | 11. Document agrees with itself | holds | Test docstrings and reparse oracle match production expectation. |

---

## Class 4: Windows Real Symlink Extended-Length `\\?\` Target Assertion (`tests/storage/test_sp3_skill_restore.py`)

1. **Invariant.** Test assertions over raw OS `os.readlink` symlink targets must preserve full link fidelity in the snapshot oracle while accounting for OS-canonicalized extended-length prefixes (`\\?\`) when the OS grants real symlink creation.
2. **Sibling sweep.**
   - Checked all `os.symlink(` occurrences across `tests/` (`test_gate_receipt.py`, `test_i4_r9_doctor_payload_fault_classification.py`, `test_outbox_r8/r9`, `test_kernel_daemon.py`, `test_kernel_native_receipt_contract.py`, `test_remediation_c04_r8_backup_files.py`, and `test_sp3_skill_restore.py:1414,1457`).
   - Other tests either assert `IDENTITY_MISMATCH` / `UNSAFE_PATH` errors or run under `os.symlink` escape scenarios; only `test_sp3_skill_restore.py:2925-2927` asserted exact string `("real_dangling", f"symlink:{missing_dst}")` against raw `os.readlink` output on Windows-2022 (`\\?\` prefix).
3. **Lens table.**
   | Lens | Status | Notes |
   | --- | --- | --- |
   | 1. Crash between two durable steps | not applicable | Test assertion on symlink snapshot format only. |
   | 2. Restore, rollback & migration rewind | holds | `_snapshot_root_tree` raw target comparison unchanged. |
   | 3. Old binaries, old data, version fences | not applicable | Test oracle only. |
   | 4. Every path to the same invariant | fixed here | All other `os.symlink` tests checked. |
   | 5. Concurrency, shutdown & cutoffs | not applicable | Synchronous test assertion. |
   | 6. Authority, identity & scope | not applicable | Does not weaken path confinement; only accepts OS `\\?\` spelling of exact `missing_dst`. |
   | 7. Fail closed at limits & unknown | holds | Arbitrary targets or wrong prefixes still fail the exact set match `expected_real_targets`. |
   | 8. What actually left, and to whom | not applicable | Local filesystem test only. |
   | 9. World outside the daemon | fixed here | Matches Windows NTFS `os.readlink` behavior on hosts with Developer/SeCreateSymbolicLinkPrivilege (`windows-2022`). |
   | 10. Evidence & oracles | fixed here | Deterministic probe (`missing/target`) and real OS symlink check both preserved; verified locally on Win Py 3.11 & 3.14 (and will be verified on hosted `windows-2022`). |
   | 11. Document agrees with itself | holds | Assertion matches Windows `os.readlink` semantics. |

---

## Class 5: Strict Test Typing & Verifier Error Semantics (`tests/integration/test_sp3_skill_submission.py`, `test_sp3_skill_usage.py`, `test_kernel_send_attempts.py`, `test_mcp_v2_schema.py`, `test_sp3_skill_restore.py`)

1. **Invariant.** Test helpers and fixtures checked under `[tool.mypy] strict = true` must construct `JsonValue` containers accurately, narrow optional handles/dicts before access, and fail closed with valid domain `ErrorCode` exceptions (`UNAUTHENTICATED`) rather than referencing nonexistent enum members (`AssuranceLevel.NONE`).
2. **Sibling sweep.**
   - Checked all occurrences of `AssuranceLevel` across `src/` and `tests/`: `_kernel_approval.py:57-61` defines only `HUMAN_VERIFIED`, `HUMAN_PRESENT`, `KEY_AUTHORIZATION`, and `CONFIRM_ONLY`; `SshApprovalVerifierPort.verify` (`ports/approval.py:29`) specifies raising `UNAUTHENTICATED` on failure (`ssh_sig.py:105,153-155`). Fixed `_EdSshVerifier.verify` (`test_sp3_skill_submission.py:1563-1580`) to raise `BrainError(ErrorCode.UNAUTHENTICATED, ...)`.
   - Fixed strict mypy annotations and narrowing across `test_sp3_skill_submission.py` (`proposals_dan`, `full_patch`, typed `_KernelTxR9` tx helpers replacing untyped lambdas), `test_sp3_skill_usage.py` (`assert domain is not None` in 3 tests covering 8 `.render_stored` calls), `test_sp3_skill_restore.py` (`_get_attr`/`_swap_attr`, `_UnreadableTarget` return hints, `Literal["store", "policy"]`, `trust_generation is not None`, `Any` callback signatures, `JsonValue` args, removing stale `# type: ignore`s), `test_kernel_send_attempts.py` (`JsonValue`-typed payload tuples/lists), and `test_mcp_v2_schema.py` (`JsonValue`-typed bad/good schema parity cases).
3. **Lens table.**
   | Lens | Status | Notes |
   | --- | --- | --- |
   | 1. Crash between two durable steps | holds | Crashpoint & replay test assertions are unchanged; only static types narrowed. |
   | 2. Restore, rollback & migration rewind | holds | All restore/race/pin/epoch assertions in `test_sp3_skill_restore.py` preserved intact. |
   | 3. Old binaries, old data, version fences | holds | Schema/wire parity and legacy ReadAck HMAC tests remain full coverage. |
   | 4. Every path to the same invariant | fixed here | Fixed all 595 files checked by `mypy --platform win32/linux/darwin` (`0` errors, `0` unused ignores). |
   | 5. Concurrency, shutdown & cutoffs | holds | Mid-tx lock contention probes (`_mutating_hold_lock`, `_racing_apply_reconcile`, `_r9_race_acq`) preserve identical synchronization. |
   | 6. Authority, identity & scope | fixed here | `_EdSshVerifier.verify` now fails closed with `ErrorCode.UNAUTHENTICATED` matching `SshApprovalVerifierPort` and `SshSigVerifier`. |
   | 7. Fail closed at limits & unknown | holds | All rejection, ambiguous fence, and limit+1 checks remain strict. |
   | 8. What actually left, and to whom | holds | Redaction & outbound receipt checks preserved intact. |
   | 9. World outside the daemon | holds | Filesystem link/reparse/enumeration error tests remain fail-closed. |
   | 10. Evidence & oracles | fixed here | Verified via `ruff check src/ tests/ scripts/` (`exit 0`), `lint-imports` (`2 kept, 0 broken`), `mypy` x 3 platforms (`0` errors / 595 files), Py 3.14 & Py 3.11 targeted pytest suites (`312 passed` on 3.11 + `267 + 44 + 16 + 2` passed on 3.14), and `test_sp3_skill_contract.py` + `test_imports.py` (`10 passed`). |
   | 11. Document agrees with itself | holds | All citations verified directly in post-edit files and tool runs. |
