# SP6 Round-29 Fix Notes (`sp6_parallel_work`)

Responses and 3-part review notes (`1. Invariant`, `2. Sibling Sweep`, `3. Lens Table`) closing all `3` findings (`0 P0, 0 P1, 3 P2`) and all adjacent siblings raised by `Round-29 SP6 Independent Reviewer` (`8d8cb4f3` against `f5fe3c4743e364272b9dce2e685341f696d708fd`), committed as code/test **Commit R29-1** (`d1c61cdb6f76499a0a855134acd10e9fe6669c10`) followed by docs-only **Commit R29-2**.

## Remediation Summary

- **Code & Test Fixes (`Commit R29-1` = `d1c61cdb6f76499a0a855134acd10e9fe6669c10`, `8` files):**
  1. `P2-1` ([`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py), [`_sp6_bundle_helpers.py`](../../src/superbrain/application/_sp6_bundle_helpers.py), [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py), [`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py), [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py), [`public_bundle/models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py), [`_schema.py`](../../src/superbrain/domain/improvement/public_bundle/_schema.py), [`test_sp6_review_round27_cd.py`](../../tests/domain/test_sp6_review_round27_cd.py)): Hardened every remaining public-bundle application and domain entry point (`reconcile_public_bundle_history`, `build_rights_matrix`, `stage_public_bundle_for_approval`, `publish_public_bundle_checked`, `query_revocation_ledger`, `inspect_public_bundle_readiness` with `validate_elements=False`, `_sp6_bundle_helpers.py` sequence/mapping/candidate helpers, `stage_public_bundle`, `verify_pre_publish`, `publish_approved_bundle`, `compute_skill_source_digest`, `compute_public_skill_bundle_digest`, `_chk_seq` excluding `memoryview`, `validate_intent_skills_closure`, `validate_reconcile_approval_fields`, `commit_export_intent`, `find_affected_public_ids_for_resource`, `is_skill_or_resource_blocked`, `compute_required_revocations`, `restore_main_store`, `restore_policy_store`, `reconcile_policy_exports`, `ExternalPublishedRegistry.__post_init__` destination parity, `ExportedSkillRecord.__post_init__`, `ExportIntentRecord.validate_header()`, and `_schema._parse_{pid,sref,rmap}`).
  2. `P2-2` ([`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py), [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py), [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py)): Normalized all `\r\n` line endings introduced in `fee20a2c` back to LF `\n` and swept all `56` SP6 `.py` files + `docs/`, verifying `CRLF_FILES=[]` and `git diff --check` exit code `0`.
- **Docs & Bundle Hygiene Fixes (`Commit R29-2` + session scratch scripts, zero edits under `src/` or `tests/`):**
  3. `P2-3` ([`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), [`round23`](2026-12-06-sp6-round23-fix-notes.md)/[`round24`](2026-12-06-sp6-round24-fix-notes.md)/[`round26`](2026-12-06-sp6-round26-fix-notes.md)/[`round27`](2026-12-06-sp6-round27-fix-notes.md)/[`round28`](2026-12-06-sp6-round28-fix-notes.md)-fix-notes, `round29-fix-notes.md`, session `build_codex_r29_bundles.py`): Enforced UTF-8 LF (`newline="\n"`) writes + on-disk `stat().st_size < 795_000` assertions (`== len(content.encode("utf-8"))`, zero CRLF) across all `5` Codex bundles, recorded historical Commit R29-1/R29-2 counts (`101` files, `56` `.py`, `134` tests; superseded at `HEAD` by Round-30), and fixed legacy OOB line 499 citations on `_reconcile.py` in `round24`/`round26`/`round27`.

---

### Finding R29-P2-1: Entry-point scalar/`str`/`memoryview`/mapping/enum/bypassed-record validation gaps across `sp6_public_bundle.py`, `_sp6_bundle_helpers.py`, `exporter.py`, `_reconcile.py`, `revocation.py`, `models.py`, and `_schema.py`

#### 1. Invariant
Every public-bundle application and domain entry point, collection validator, nested dataclass, and schema pre-built parser must fail closed with `BrainError` (`INVALID_INPUT` / `UNSUPPORTED_VERSION` / `INTEGRITY_FAILURE`, or `PublicBundleError` with `ErrorCode.REJECTED`) on invalid container types (including `""`, `b""`, `bytearray`, `memoryview`, `list`-for-`Mapping`), non-enum `ApprovalChannel`/`ApprovalMessage`/naive `datetime` (`now` and reconcile `approval.expires_at`; publish `approval.expires_at` subsequently closed in Round 30)/`bool`, cross-destination `ExternalPublishedRegistry` archives, unvalidated pre-built nested domain records, and bypassed `ExportIntentRecord` headers—without leaking bare `AttributeError` or `TypeError` or regressing bypass-based `test_round7_p1` / `test_r22_c_p1` / `test_cd_r19_p1_3` behavior.

#### 2. Sibling Sweep
Audited every entry point, helper, dataclass, and parser across [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py#L71-L400), [`_sp6_bundle_helpers.py`](../../src/superbrain/application/_sp6_bundle_helpers.py#L43-L359), [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L98-L391), [`_publish_verify.py`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L61-L332), [`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L49-L340), [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L124-L499), [`public_bundle/models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py#L448-L494), [`_schema.py`](../../src/superbrain/domain/improvement/public_bundle/_schema.py#L136-L172), and [`test_sp6_review_round27_cd.py`](../../tests/domain/test_sp6_review_round27_cd.py#L280-L431):
- [`_sp6_bundle_helpers.py`](../../src/superbrain/application/_sp6_bundle_helpers.py#L43-L80): Hardened `_chk_seq` (excluding `str`, `bytes`, `bytearray`, `memoryview`) and added `_chk_cands(..., validate_elements=True)`, `_chk_manifests`, `_chk_str_seq`, and `_chk_rights_map` across `is_export_reconcile_required`, `collect_candidates_forbidden_tokens`, `is_text_privacy_clean`, `sanitize_public_text`, `sanitize_candidate_public_name`, `safe_rejected_destination`, `are_observed_manifests_privacy_clean`, `classify_publish_exception`, `match_known_export_records`, and [`match_known_export_records_by_sequence`](../../src/superbrain/application/_sp6_bundle_helpers.py#L376-L402) (`R29_M8`). Preserved `validate_elements=False` in [`collect_candidates_forbidden_tokens`](../../src/superbrain/application/_sp6_bundle_helpers.py#L107-L113) so [`inspect_public_bundle_readiness`](../../src/superbrain/application/sp6_public_bundle.py#L107-L182) continues classifying bypassed surrogate candidates per-skill (`test_round7_p1`) while still rejecting non-sequence containers (`"ab"`).
- [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py#L71-L400): Guarded [`build_rights_matrix`](../../src/superbrain/application/sp6_public_bundle.py#L71-L104) (`_chk_seq` rejecting `sp5_records=""` / `standalone_entries="ab"` + element `.__post_init__()`, `R29_M6`), [`inspect_public_bundle_readiness`](../../src/superbrain/application/sp6_public_bundle.py#L107-L182) (`validate_elements=False`), [`stage_public_bundle_for_approval`](../../src/superbrain/application/sp6_public_bundle.py#L221-L248), [`publish_public_bundle_checked`](../../src/superbrain/application/sp6_public_bundle.py#L251-L353), [`query_revocation_ledger`](../../src/superbrain/application/sp6_public_bundle.py#L355-L379), and [`reconcile_public_bundle_history`](../../src/superbrain/application/sp6_public_bundle.py#L382-L426) (unconditional `_chk_cands(known_candidates, "known_candidates")` before `if known_candidates:` so `known_candidates=""` fails closed, `R29_M7`).
- [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L98-L391): Added `chk_cands_and_rights` ([`_publish_verify.py`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L61-L77), originally `_chk_cands_and_rights` at R29 before R30 helper extraction) and guarded [`compute_skill_source_digest`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L101-L111), [`compute_public_skill_bundle_digest`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L113-L125), `_require_export_ready`, [`stage_public_bundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L249-L286) (`R29_M5`), [`verify_pre_publish`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L288-L321), and [`publish_approved_bundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L337-L401) (`type(crash_after_emit_before_complete) is not bool`, exact `on_intent_committed`/`archive_check_fn` hook messages for `test_cd_r19_p1_3`, and `emit_fn(staged.archive)` evaluated before `crash_after_emit_before_complete` short-circuit).
- [`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L49-L127): Extended [`_chk_seq`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L95-L96) to exclude `memoryview` (`R29_M1`), guarded `validate_intent_skills_closure`, enforced `rec.validate_header()` inside `_chk_intent_map` (`R29_M3`), and validated `ApprovalChannel`, `ApprovalMessage`, aware `datetime`, iterable `used_nonces` (excluding `str`/`bytes`/`memoryview`), and aware `approval.expires_at` inside [`validate_reconcile_approval_fields`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L314-L340) (`R29_M2`).
- [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L124-L183), [`public_bundle/models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py#L448-L494), & [`_schema.py`](../../src/superbrain/domain/improvement/public_bundle/_schema.py#L136-L172): Added `target_destination` parity enforcement across [`ExternalPublishedRegistry`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L160-L183) (`__post_init__` `L166-L175`, `R29_M4`), extracted `_require_pol_lock_v2`, added `isinstance` type guards across all `revocation.py` queries/mutators/restores/reconcilers; added nested `__post_init__()` calls inside [`ExportedSkillRecord`](../../src/superbrain/domain/improvement/public_bundle/models.py#L453-L466) (`source_skill_ref`, `public_id`, and `resource_mappings`, `R29_M9`) and extracted [`ExportIntentRecord.validate_header`](../../src/superbrain/domain/improvement/public_bundle/models.py#L481-L496) + `PublicRevocationEntry` checks while preserving `skills` closure deferral to `validate_retained_intent_skills` (`test_r22_c_p1`); and called `raw.__post_init__()` on pre-built instances in [`_parse_pid`](../../src/superbrain/domain/improvement/public_bundle/_schema.py#L136-L144), [`_parse_sref`](../../src/superbrain/domain/improvement/public_bundle/_schema.py#L147-L160), and [`_parse_rmap`](../../src/superbrain/domain/improvement/public_bundle/_schema.py#L163-L172).
- [`test_sp6_review_round27_cd.py`](../../tests/domain/test_sp6_review_round27_cd.py#L280-L431) (`431L`): Added [`test_r29_p2_1_public_bundle_app_and_domain_entry_points_fail_closed`](../../tests/domain/test_sp6_review_round27_cd.py#L280-L431) exercising every failing `ErrorCode.INVALID_INPUT`, `ErrorCode.UNSAFE_PATH`, `ErrorCode.UNSUPPORTED_VERSION`, and `RejectCode.APPROVAL_DESTINATION_MISMATCH` case.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | [`publish_approved_bundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L337-L401) rejects non-`bool` crash flags upfront while preserving exact `on_intent_committed` -> `emit_fn` -> `record_export_completed` crash order (`exporter.py:353-391`). |
| 2. Restore, rollback and migration rewind state | fixed here | `_reconcile._chk_intent_map` calls `rec.validate_header()`, `revocation.restore_{main,policy}_store` / `reconcile_policy_exports` validate types upfront, and `_schema._parse_{pid,sref,rmap}` re-validate pre-built objects (`P09..P12`, `R29_M3`). |
| 3. Old binaries, old data, version fences | fixed here | Bypassed `schema_version=1` `ExportIntentRecord` headers fail closed with `BrainError(ErrorCode.UNSUPPORTED_VERSION)` via `_chk_intent_map` -> `validate_header()` (`test_sp6_review_round27_cd.py:426-428`). |
| 4. Every path to the same invariant | fixed here | Closed every sibling across `sp6_public_bundle.py`, `_sp6_bundle_helpers.py`, `exporter.py`, `_reconcile.py`, `revocation.py`, `models.py`, and `_schema.py` via shared `_chk_seq` / `_chk_cands_and_rights` / `validate_header()` helpers (`P01..P12`). |
| 5. Concurrency, shutdown and cutoffs | holds | Refactored helper wrappers (`_filter_utf8`, `_require_pol_lock_v2`) keep every file `<= 500` lines (`models.py` `500L`, `revocation.py` `499L`, `exporter.py` `499L`, `_reconcile.py` `498L`, `_schema.py` `313L`, `_sp6_bundle_helpers.py` `307L`, `sp6_public_bundle.py` `359L`). |
| 6. Authority, identity and scope | fixed here | `validate_reconcile_approval_fields` rejects `str` channels (`"passkey_uv"`), bad `approval`, naive datetimes, and `str`/`memoryview` `used_nonces` (`R29_M2`); `ExternalPublishedRegistry` enforces `target_destination` parity on init (`R29_M4`). |
| 7. Fail closed at limits and on the unknown | fixed here | `sp5_records=""`, `known_candidates=""`, `memoryview` sequences, `list` mappings (`{1: 123}`), non-`SkillCandidate`/`ResourceDistributionEntry`, and bypassed `ResourceExportMapping` fail closed with `BrainError` (zero `AttributeError`/`TypeError` leaks, `P01..P12`). |
| 8. What actually left, and to whom | fixed here | `stage_public_bundle`, `verify_pre_publish`, and `stage_public_bundle_for_approval` reject malformed candidates/rights/main-store snapshots before computing digests or returning `staged` bundles (`R29_M5`). |
| 9. The world outside the daemon | holds | `emit_fn(staged.archive)` still executes before `crash_after_emit_before_complete` short-circuit in `publish_approved_bundle`, keeping Case 104 `MAYBE_EXPORTED` crash testing accurate. |
| 10. Evidence and oracles | fixed here | `12/12` `PART 1A` RED probes on `f5fe3c47:src`, `PART 1B` RED (`RC: 1`, `0.18s`), `PART 1C` (`14 passed in 0.98s`), `9/9` strict single-site mutations killed (`R29_M1..M9`, `survived=[]`), and full 23-file `pytest` pass (`134 passed`). |
| 11. The document agrees with itself | fixed here | Updated [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), `round23..28-fix-notes`, and `round29-fix-notes` with exact entry-point invariants, line counts, and blob SHAs. |

---

### Finding R29-P2-2: CRLF line-ending conversion in `fee20a2c` across `_reconcile.py`, `revocation.py`, and `exporter.py`

#### 1. Invariant
Every SP6 `.py` source/test file and Unix-LF documentation file in the repository must use consistent LF `\n` line endings (matching upstream `HEAD`), yielding `CRLF_FILES=[]` and `git diff --check` exit code `0` with zero whitespace/CRLF noise in code diffs.

#### 2. Sibling Sweep
Checked ALL `56` SP6 `.py` files (`34` `src` + `22` `tests/domain/test_sp6*.py`) plus all `7` modified `docs/` markdown files:
- Normalized all `\r\n` -> `\n` in [`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py), [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py), and [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py), and verified every other SP6 `.py` file (`56/56`) and every updated `.md` file (`8/8` incl. `round29-fix-notes.md`) has `b"\r\n" not in raw_bytes`.
- Verified both `git diff --check f5fe3c47..d1c61cdb` (code/tests) and `git diff --check d1c61cdb..HEAD` / working tree exit `0` with zero CRLF warnings or trailing-whitespace errors.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure file line-ending normalization; runtime control flow identical. |
| 2. Restore, rollback and migration rewind state | not applicable | Pure text EOL normalization with zero runtime behavior changes. |
| 3. Old binaries, old data, version fences | not applicable | Python source/markdown LF normalization only. |
| 4. Every path to the same invariant | fixed here | Swept ALL `56` SP6 `.py` files and ALL `8` updated `docs/` `.md` files (not only the 3 reported `.py` files). |
| 5. Concurrency, shutdown and cutoffs | holds | Verified exact line counts across all `56` `.py` files (`<= 500` lines each). |
| 6. Authority, identity and scope | not applicable | Zero permission or identity code altered by EOL normalization. |
| 7. Fail closed at limits and on the unknown | not applicable | Automated `CRLF_FILES=[]` and `git diff --check` RC `0` checks gate commit readiness. |
| 8. What actually left, and to whom | holds | Diffs stay minimal LF-only without spurious whole-file replacements masking actual code changes. |
| 9. The world outside the daemon | not applicable | Pure git repository working-tree encoding hygiene. |
| 10. Evidence and oracles | fixed here | Verified `CRLF_FILES=[]`, `GIT_DIFF_CHECK_PRE=0`, `GIT_DIFF_CHECK_R27_HEAD=0`, and `git diff --check f2e5c5b9..HEAD` RC `0`. |
| 11. The document agrees with itself | fixed here | Recorded LF line-ending check receipts in both [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) §5.2/§6 and `round29-fix-notes.md`. |

---

### Finding R29-P2-3: Oversized CRLF-inflated Codex review bundles (`codex-r28-{c,d}.txt > 795,000` B on disk) and live docs/ledger citation sync

#### 1. Invariant
Every generated Codex review bundle (`codex-r29-{a,b1,b2,c,d}.txt`) must be written with explicit LF `newline="\n"` encoding and pass strict post-write on-disk `stat().st_size < 795_000` and `== len(content.encode("utf-8"))` assertions (before invoking Codex), AND every live `#L...` / `:line` reference, file count, test count, and portability rule across SP6 design/ledger and `round23..29` fix-note docs must match `HEAD` accurately.

#### 2. Sibling Sweep
Checked session bundle generator logic, [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), [`2026-12-06-sp6-round23-fix-notes.md`](2026-12-06-sp6-round23-fix-notes.md), [`2026-12-06-sp6-round24-fix-notes.md`](2026-12-06-sp6-round24-fix-notes.md), [`2026-12-06-sp6-round26-fix-notes.md`](2026-12-06-sp6-round26-fix-notes.md), [`2026-12-06-sp6-round27-fix-notes.md`](2026-12-06-sp6-round27-fix-notes.md), [`2026-12-06-sp6-round28-fix-notes.md`](2026-12-06-sp6-round28-fix-notes.md), and session `check_docs_portability.py`:
- **Codex Bundle LF & On-Disk Size Cap:** Updated the Round-29 bundle builder (`build_codex_r29_bundles.py`) to write all `5` `codex-r29-{a,b1,b2,c,d}.txt` files using `out_path.write_text(content, encoding="utf-8", newline="\n")` (fixing Windows `\r\n` inflation where `Path.write_text` without `newline="\n"` inflated ~`784 KB` strings to `> 799 KB` on disk) and assert actual on-disk `out_path.stat().st_size < 795_000`, `out_path.stat().st_size == len(content.encode("utf-8"))`, and `b"\r\n" not in out_path.read_bytes()`, with `--ignore-cr-at-eol` stat + stream-scoped diffs keeping `c`/`d` comfortably under budget.
- **Docs & Citation Sync:** Updated [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §5.1, [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), fixed legacy OOB `_reconcile.py` line 499 refs (`498L` at R29) across `round24`/`round26`/`round27`, shifted all live `sp6-handover-ledger.md` line citations, fixed 3 display typos in `round26`, and registered `round29-fix-notes.md` in `check_docs_portability.py`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure docs synchronization and scratch bundle-builder hardening. |
| 2. Restore, rollback and migration rewind state | holds | Updated §5.1 and §5.2 accurately record `_parse_{pid,sref,rmap}` pre-built checks and `ExportIntentRecord.validate_header()`. |
| 3. Old binaries, old data, version fences | holds | Documented v2 `schema_version` enforcement through `_chk_intent_map` -> `validate_header()`. |
| 4. Every path to the same invariant | fixed here | Applied LF `newline="\n"` + on-disk `stat().st_size` assertions to ALL `5` Codex bundles (`a, b1, b2, c, d`), not only `c`/`d`, and swept ALL live `#L...` / `:line` refs across ALL active docs (`round23..29` + design/ledger). |
| 5. Concurrency, shutdown and cutoffs | fixed here | Hard budget `< 795_000` bytes checked against real on-disk byte size via `stat().st_size` after LF write (`== len(utf8)`). |
| 6. Authority, identity and scope | holds | Preserved exact `c6` [`oracle.py`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L199-L209) ledger link (`:272`). |
| 7. Fail closed at limits and on the unknown | fixed here | Builder raises immediately if any `codex-r29-*.txt` exceeds `795_000` bytes on disk or contains `\r\n`. |
| 8. What actually left, and to whom | holds | Verified zero local URIs (`file:`), zero drive/worktree paths, zero `#L...` on `.md` links, and zero multi-range comma anchors in `round29-fix-notes.md`. |
| 9. The world outside the daemon | not applicable | Markdown documentation and local review-bundle generation only. |
| 10. Evidence and oracles | fixed here | Verified via `check_docs_portability.py` (`ALL_DOCS_PORTABLE_AND_VALID=True`), automated `15`-blob SHA/line check, ledger inventory check, and AST `#L...` bounds check. |
| 11. The document agrees with itself | fixed here | Closed legacy `_reconcile.py` line 499 OOBs (`round24/26/27`), aligned Commit R29-2 `101`-file / `56`-`.py` / `134`-test / ledger citations, and recorded exact `d1c61cdb` provenance. |

---

## Verification Receipts & Blob Provenance

- **Tracked File Blob SHAs & Line Counts (Commit R29-1 `d1c61cdb` Code/Tests + Docs before Commit R29-2):**
  - `src/superbrain/domain/improvement/public_bundle/_reconcile.py`: `498` lines (`c42ab2765ffe0acd4bd55faeb4effa9bf2f0b20d`)
  - `src/superbrain/domain/improvement/public_bundle/models.py`: `500` lines (`379c37964ec20b51409c2f7fb74a36e8dc6be739`)
  - `src/superbrain/domain/improvement/public_bundle/_schema.py`: `313` lines (`8d9ec08ee84132dc7966b7c67545296592af4de7`)
  - `src/superbrain/domain/improvement/public_bundle/revocation.py`: `499` lines (`0b9ccff7aa583be685c67f978ed92a427d46d3be`)
  - `src/superbrain/domain/improvement/public_bundle/exporter.py`: `499` lines (`89e7c24eb05e745114981bd88561b69cc71cbead`)
  - `src/superbrain/application/_sp6_bundle_helpers.py`: `307` lines (`e03647ddf0dd8c509565ad0157557467715c8501`)
  - `src/superbrain/application/sp6_public_bundle.py`: `359` lines (`43dfcd075e420511f26205f6a1584761a54d1005`)
  - `tests/domain/test_sp6_review_round27_cd.py`: `431` lines (`42db8bf61e65abec702c180283dce2636888a524`)
  - `docs/design/sp6-public-bundle-revocation.md`: `186` lines (`09ff0dd6ab2d4b959ff2f45baa6f68c9415d5b35`)
  - `docs/design/sp6-handover-ledger.md`: `308` lines (`78bd630310c154892a7cc33b46f1a3bb6c622e78`)
  - `docs/reviews/2026-12-06-sp6-round23-fix-notes.md`: `302` lines (`d56796d0a69a05ffad942f2ec39d7112cd82c841`)
  - `docs/reviews/2026-12-06-sp6-round24-fix-notes.md`: `137` lines (`a4e8b3b8755b903e66b2ec92b0258544d6cc908e`)
  - `docs/reviews/2026-12-06-sp6-round26-fix-notes.md`: `99` lines (`53b213957ed739ffae06b8efd3ea22396e73c66f`)
  - `docs/reviews/2026-12-06-sp6-round27-fix-notes.md`: `108` lines (`e3a1616aff4d31701f925ed9bd8f9a142e6e390f`)
  - `docs/reviews/2026-12-06-sp6-round28-fix-notes.md`: `141` lines (`a1a59906dacd4409e103bb9f678b96e1cd82246e`)
- **Commit R29-1 4-Gate Check (`d1c61cdb6f76499a0a855134acd10e9fe6669c10`; `c1-r29-gates.txt`):**
  - `SP6_PY_COUNT: 56`, `CRLF_FILES: []`, `OVER500: []`, `tests/domain/__init__.py exists: False`, `FORBIDDEN_DIFF: ''`
  - `ruff check` (`56` `.py` files): `RC: 0` (`All checks passed!`)
  - `lint-imports`: `RC: 0` (`Analyzed 215 files, 1349 dependencies`, `Contracts: 2 kept, 0 broken`)
  - `mypy` (`34` SP6 source files; plus all `8` changed files): `RC: 0` (`Success: no issues found`)
  - `pytest -q` (`tests/architecture/test_imports.py` + `22` `test_sp6*.py` files = `23` test files): `RC: 0` (`134 passed, 11 warnings in 17.96s`; `0` SP6 warnings)
- **Round-29 Behavioral RED & Strict Single-Site Mutation Receipts (`mutation-receipts-r29.txt`):**
  - `PART 1A` (`f5fe3c47:src`): `RC_BEHAVIORAL_RED: 1`, `BEHAVIORAL_RED_COUNT=12/12` (`P01_reconcile_app_known_cands_empty_str`, `P02_reconcile_app_krec_seq_list`, `P03_reconcile_app_krec_seq_bad_val`, `P04_stage_domain_str_cands`, `P05_stage_domain_list_rights`, `P06_build_rights_sp5_empty_str`, `P07_approval_str_channel`, `P08_chk_seq_memoryview`, `P09_intent_map_bypassed_dest`, `P10_commit_export_intent_scalar_skills`, `P11_ext_registry_dest_mismatch`, `P12_schema_parse_rmap_bypass`)
  - `PART 1B` (`f5fe3c47:src` on `test_sp6_review_round27_cd.py`): `RC: 1` (`1 failed, 3 passed in 0.18s` at line `411`)
  - `PART 1C` (`d1c61cdb:src` on `test_sp6_public_bundle_oracle.py`, `test_sp6_review_round23_cd.py`, `test_sp6_review_round27_cd.py`): `RC: 0` (`14 passed in 0.98s`)
  - `PART 2` (`9/9` strict single-site mutations on `d1c61cdb:src`, `cnt == 1`, `killed=9/9 survived=[]`):
    - `R29_M1` (`_reconcile.py` `_chk_seq` `memoryview` exclusion removed): `RC: 1` (`1 failed, 3 passed in 0.50s`)
    - `R29_M2` (`_reconcile.py` `validate_reconcile_approval_fields` `ApprovalChannel` guard -> `pass`): `RC: 1` (`1 failed, 3 passed in 0.21s`)
    - `R29_M3` (`_reconcile.py` `_chk_intent_map` `rec.validate_header()` removed): `RC: 1` (`1 failed, 3 passed in 0.30s`)
    - `R29_M4` (`revocation.py` `ExternalPublishedRegistry.__post_init__` destination check removed): `RC: 1` (`1 failed, 3 passed in 0.30s`)
    - `R29_M5` (`exporter.py` `stage_public_bundle` `_chk_cands_and_rights` -> `pass`): `RC: 1` (`AttributeError` at `exporter.py:327`, `1 failed, 3 passed in 0.30s`)
    - `R29_M6` (`sp6_public_bundle.py` `build_rights_matrix` `_chk_seq(sp5_records)` -> `pass`): `RC: 1` (`1 failed, 3 passed in 0.28s`)
    - `R29_M7` (`sp6_public_bundle.py` `reconcile_public_bundle_history` `_chk_cands(known_candidates)` removed): `RC: 1` (`1 failed, 3 passed in 0.20s`)
    - `R29_M8` (`_sp6_bundle_helpers.py` `match_known_export_records_by_sequence` `Mapping`/callable guard -> `pass`): `RC: 1` (`AttributeError` at `_sp6_bundle_helpers.py:291`, `1 failed, 3 passed in 0.25s`)
    - `R29_M9` (`models.py` `ExportedSkillRecord.__post_init__` `m.__post_init__()` loop -> `pass`): `RC: 1` (`1 failed, 3 passed in 0.29s`)
