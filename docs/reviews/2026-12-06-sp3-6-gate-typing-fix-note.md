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
   - Checked `SkillActivationGrantView` (`src/superbrain/ports/_skill_ports.py:133-160` at `HEAD`) against `SkillActivationGrantRecord` (`src/superbrain/storage/_policy_skills_schema.py:83-103`) and all callers in `src/superbrain/application/_skills_activate.py`: `grant.sections` was never read anywhere in `application/` -> removed the dead property from `SkillActivationGrantView`.
   - Removed `cast(SkillStorePort, ...)` and `cast(SkillPolicyPort, ...)` from `src/superbrain/composition/_daemon_handoff_factory.py` (`e38e91d3:27-60` -> `HEAD:25-59`) so mypy enforces structural conformance directly. Other `cast(...)` calls in `src/superbrain/composition/` (`kernel_bridge.py`, `review_web_entry.py`, `doctor_probes_sp2.py`, `_daemon_deep_health.py`) target runtime-validated JSON/callback boundaries and were left unchanged.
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
   - Checked `scripts/gate.py`: `_win_final_path_from_handle`, `_win_oserror_from_ntstatus`, and `_win_nt_open_relative` were defined outside `if sys.platform == "win32":` (`e38e91d3:1904-1972`), and `_GATE_CLOSE_HANDLE` was selected via inline ternary at `e38e91d3:2040` and `e38e91d3:2154` (all runtime callers were already Win32-only) -> moved the 3 helpers inside `if sys.platform == "win32":` (`HEAD:1903-1971`) and split both close loops into explicit `if sys.platform == "win32":` / `else:` (`HEAD:2033`, `HEAD:2152`).
   - Checked `tests/architecture/test_gate_receipt.py`: `_win_handle_final_path` (`HEAD:4978`) used an early negative return and `_spy_create_w` (`HEAD:6597`) referenced `_OBS_INVALID_HANDLE` without `sys.platform == "win32"`; sibling `_wrapped_gate_create` (`HEAD:5279`) and `HEAD:6847` already guarded with `sys.platform == "win32"`. Fixed both `_win_handle_final_path` and `_spy_create_w`.
   - Checked `tests/integration/test_apply_backup_mode.py`: `e38e91d3:17607` called `if sys.platform != "win32": pytest.skip(...)` without `else:`, leaving `WindowsPermissionGuard` (`src/superbrain/adapters/os/permissions.py:383`) unnarrowed on POSIX -> moved Win32 body into `else:` (`HEAD:17607-17676`). Verified `0` OS branching outside `src/superbrain/adapters/os/`.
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
   - Verified `tests/architecture/test_gate_receipt.py:2902` (`_FakeReparseStat`) already set `st_mode = orig_lstat.st_mode`, while `tests/integration/test_i4_r7_remediation.py` wraps real `os.stat_result` objects (`st_mode` preserved).
   - Fixed `_FakeReparseStat` (`test_sp3_skill_restore.py` @HEAD:`2889`) and `_NonMountReparseStat` (`test_sp3_skill_restore.py` @HEAD:`3012`) to define `st_mode = stat.S_IFDIR`, matching directory reparse points when CPython 3.14 POSIX `Path.is_symlink()` -> `os.path.islink()` (imported by `posixpath.py` from `genericpath.py`) calls `os.lstat()` and reads `st.st_mode` outside the `try/except AttributeError`, without disturbing reparse-tag precedence in `_classify_fs_entry` (`HEAD:93-120`).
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

1. **Invariant.** Test assertions over raw OS `os.readlink` symlink targets must match the exact expected target and permit OS-canonicalized extended-length `\\?\` prefixes only on Windows (`sys.platform == "win32"`), never on POSIX.
2. **Sibling sweep.**
   - Checked all `os.symlink(` and `Path.symlink_to(` calls across `tests/` (`test_gate_receipt.py`, `test_apply_backup_mode.py`, `test_doctor_fix.py`, `test_doctor_snapshot.py`, `test_remediation_c08_r8_root_links.py`, `test_i3_1_review_regressions.py`, `test_i3_4_restore_regressions.py`, `test_i4_r9_doctor_payload_fault_classification.py`, `test_outbox_r8/r9`, `test_kernel_workspaces.py`, `test_kernel_daemon.py`, `test_kernel_native_receipt_contract.py`, `test_remediation_c01/c04`, `test_sp2_5_production_wiring.py`, `test_restore_epoch_and_expiry.py`, `test_t9_*`, `test_sp3_skill_restore.py` @HEAD:`1414,1457,2944`).
   - All other tests verify error refusal (`IDENTITY_MISMATCH` / `UNSAFE_PATH`) or path canonicalization rather than raw `os.readlink` snapshot string equality; only `test_sp3_skill_restore.py` (`e38e91d3:2911`, moved to `HEAD:2944-2949`) asserted raw `("real_dangling", f"symlink:{missing_dst}")` against `os.symlink(str(missing_dst), str(real_sym))`.
   - Replaced with `_matches_symlink_dst(snap, name, dst)` (`HEAD:2922-2928`) gated by `if sys.platform == "win32": expected.add(f"symlink:\\\\?\\{dst}")`, paired with deterministic probes (`HEAD:2931-2937`) confirming `\\?\` matches only on `win32` and wrong targets (`other_does_not_exist`) never match.
3. **Lens table.**
   | Lens | Status | Notes |
   | --- | --- | --- |
   | 1. Crash between two durable steps | not applicable | Test assertion on symlink snapshot format only. |
   | 2. Restore, rollback & migration rewind | holds | `_snapshot_root_tree` raw target comparison unchanged. |
   | 3. Old binaries, old data, version fences | not applicable | Test oracle only. |
   | 4. Every path to the same invariant | fixed here | Swept all `os.symlink(` and `Path.symlink_to(` calls in `tests/`. |
   | 5. Concurrency, shutdown & cutoffs | not applicable | Synchronous test assertion. |
   | 6. Authority, identity & scope | not applicable | Does not weaken path confinement; only accepts OS `\\?\` spelling of exact `dst` on `win32`. |
   | 7. Fail closed at limits & unknown | fixed here | POSIX rejects `\\?\`-prefixed targets (`assert _matches_symlink_dst(...) is (sys.platform == "win32")`), and wrong targets fail on all OSes. |
   | 8. What actually left, and to whom | not applicable | Local filesystem test only. |
   | 9. World outside the daemon | fixed here | Matches Windows NTFS `os.readlink` behavior on hosts with `SeCreateSymbolicLinkPrivilege` (`windows-2022`). |
   | 10. Evidence & oracles | fixed here | On the unprivileged local Windows dev account, `os.symlink` at `HEAD:2944` raises `OSError` and enters `except (OSError, NotImplementedError): pass`; deterministic probes (`HEAD:2931-2937`) verify Win32 `\\?\` acceptance, POSIX `\\?\` rejection (`sys.platform == "win32"`), and wrong-target rejection locally on Py 3.11 & Py 3.14; live unmocked `os.symlink` execution awaits hosted `windows-2022` & POSIX CI after reseal. |
   | 11. Document agrees with itself | holds | Revision-qualified citations (`@e38e91d3` vs `@HEAD`) and OS privilege scope accurately documented. |

---

## Class 5: Strict Test Typing, Verifier Contract & List Item Oracle (`tests/integration/test_sp3_skill_submission.py`, `test_sp3_skill_usage.py`, `test_kernel_send_attempts.py`, `test_mcp_v2_schema.py`, `test_sp3_skill_restore.py`)

1. **Invariant.** Test helpers and test doubles checked under `[tool.mypy] strict = true` must validate every element of collection assertions, type `JsonValue` containers accurately, narrow optional handles/dicts before access, and fail closed with valid contract `BrainError` codes (`ErrorCode.INVALID_INPUT` for malformed inputs/keys, `ErrorCode.UNAUTHENTICATED` for failed signature verification) on every rejected input path instead of leaking raw stdlib exceptions or referencing nonexistent enum members (`AssuranceLevel.NONE`).
2. **Sibling sweep.**
   - Checked all occurrences of `AssuranceLevel` across `src/` and `tests/`: `_kernel_approval.py:57-61` defines only `HUMAN_VERIFIED`, `HUMAN_PRESENT`, `KEY_AUTHORIZATION`, and `CONFIRM_ONLY`. Production `SshSigVerifier.verify` (`src/superbrain/adapters/auth/ssh_sig.py:128-156`) raises `BrainError(ErrorCode.INVALID_INPUT, ...)` for bad channels/arguments/malformed public keys (`parse_ssh_public_key`) and `BrainError(ErrorCode.UNAUTHENTICATED, ...)` for cryptographic verification failure (`InvalidSignature`). Updated `_EdSshVerifier.verify` (`test_sp3_skill_submission.py` @HEAD:`1563-1589`) to use `parse_ssh_public_key`, validate channel `SSH_KEY`, non-empty `bytes` signature, `"ssh-ed25519"` key type, exact `blob` header/payload bounds (`len(raw_pub) == pub_len == 32`), and `ValueError` from `Ed25519PublicKey.from_public_bytes`, raising `BrainError(ErrorCode.INVALID_INPUT, ...)` on malformed inputs and `BrainError(ErrorCode.UNAUTHENTICATED, ...)` on `InvalidSignature` so no `binascii.Error` / `struct.error` / `ValueError` / `AttributeError` leaks.
   - Checked all list comprehensions with `if isinstance(...)` across the modified test files: `test_sp3_skill_submission.py:1910` (pre-fix) was the only filtering comprehension -> replaced at `HEAD:1917-1925` with an explicit loop asserting `isinstance(item, dict)` and `isinstance(item["proposal_id"], str)` for every item before `listed_ids.add(pid)`.
   - Applied strict mypy annotations and narrowing across `test_sp3_skill_submission.py` (`full_patch`, typed `_KernelTxR9` tx helpers replacing untyped lambdas), `test_sp3_skill_usage.py` (`assert domain is not None` in 3 tests covering 8 `.render_stored` calls), `test_sp3_skill_restore.py` (`_get_attr`/`_swap_attr`, `_UnreadableTarget` return hints, `Literal["store", "policy"]`, `trust_generation is not None`, `Any` callback signatures, `JsonValue` args, removing stale `# type: ignore`s), `test_kernel_send_attempts.py` (`JsonValue`-typed payload tuples/lists), and `test_mcp_v2_schema.py` (`JsonValue`-typed bad/good schema parity cases).
3. **Lens table.**
   | Lens | Status | Notes |
   | --- | --- | --- |
   | 1. Crash between two durable steps | holds | Crashpoint & replay test assertions are unchanged; only static types narrowed. |
   | 2. Restore, rollback & migration rewind | holds | All restore/race/pin/epoch assertions in `test_sp3_skill_restore.py` preserved intact. |
   | 3. Old binaries, old data, version fences | holds | Schema/wire parity and legacy ReadAck HMAC tests remain full coverage. |
   | 4. Every path to the same invariant | fixed here | Fixed all 595 files checked by `mypy --platform win32/linux/darwin` (`0` errors, `0` unused ignores); swept `if isinstance` filters and `AssuranceLevel` usages across `src/` & `tests/`. |
   | 5. Concurrency, shutdown & cutoffs | holds | Mid-tx lock contention probes (`_mutating_hold_lock`, `_racing_apply_reconcile`, `_r9_race_acq`) preserve identical synchronization. |
   | 6. Authority, identity & scope | fixed here | `_EdSshVerifier.verify` separates `ErrorCode.INVALID_INPUT` (bad channel/key/blob/signature shape) from `ErrorCode.UNAUTHENTICATED` (`InvalidSignature`), matching `SshSigVerifier`. |
   | 7. Fail closed at limits & unknown | fixed here | Truncated blobs, trailing key bytes, bad base64, wrong key type, and non-`dict`/non-`str` `proposals_dan` elements all fail closed explicitly. |
   | 8. What actually left, and to whom | holds | Redaction & outbound receipt checks preserved intact. |
   | 9. World outside the daemon | holds | Filesystem link/reparse/enumeration error tests remain fail-closed. |
   | 10. Evidence & oracles | fixed here | Verified via `ruff check src/ tests/ scripts/` (`exit 0`), `lint-imports` (`2 kept, 0 broken`), `mypy` x 3 platforms (`0` errors / 595 files), and `test_sp3_skill_restore.py` + `test_sp3_skill_submission.py` (`21 passed` on both Windows Py 3.14 and Windows Py 3.11 after Codex R1 fixes). |
   | 11. Document agrees with itself | holds | All revision-qualified lines, verifier contract details, and verification claims match current HEAD (`HEAD` commit alongside this fix note). |
