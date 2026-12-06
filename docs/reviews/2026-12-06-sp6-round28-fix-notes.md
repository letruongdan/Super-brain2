# SP6 Round-28 Fix Notes (`sp6_parallel_work`)

Responses and 3-part review notes (`1. Invariant`, `2. Sibling Sweep`, `3. Lens Table`) closing all `3` findings (`0 P0, 0 P1, 3 P2`) and all adjacent variants raised by `Round-28 SP6 Independent Reviewer` (`c5c21a59` against `f2e5c5b94fdca7992c745dd0c5cfb3fdd66fbb12`), committed as code/test **Commit R28-1** (`fee20a2c292350abae747ff9e098c88dabc3fd7e`) followed by docs-only **Commit R28-2**.

## Remediation Summary

- **Code & Test Fixes (`Commit R28-1` = `fee20a2c292350abae747ff9e098c88dabc3fd7e`, `4` files):**
  1. `P2-1` ([`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py), [`test_sp6_review_round27_cd.py`](../../tests/domain/test_sp6_review_round27_cd.py)): Added `_chk_seq` (rejecting non-`Sequence` and `str`/`bytes`/`bytearray` across all sequence inputs including empty `""`/`b""` and valid-char `"ab"`), explicit `Mapping` validation on `known_records_by_sequence` (`None` -> `{}` while `[]`/`["bad"]`/`{1: 123}`/`{1: "bad"}` fail closed), and unified `Mapping`/container/element guards across `validate_recovery_markers`, `_index_known_records`, `_validate_unemitted_sequences`, `reconcile_subject_id`, and `collect_manifest_reconciliation`.
  2. `P2-2` ([`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py), [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py), [`test_sp6_review_round27_cd.py`](../../tests/domain/test_sp6_review_round27_cd.py)): Enforced strict container and element/key/value invariants across `MainStoreSkillSnapshot.__post_init__` (preserving CAS-tamper mismatch tolerance while validating `SkillRef`/`SkillCandidate` identity match, `require_sha256_digest`, and bounded `bytes`), `ExternalPublishedRegistry.__post_init__` + `record_received`, `SkillPublishApproval.__post_init__`, `skill_publish_subject_id`, `StagedPublicBundle.__post_init__`, and `PublishLifecycleOutcome.__post_init__`.
- **Docs-Only Fixes (`Commit R28-2`, zero edits under `src/` or `tests/`):**
  3. `P2-3` ([`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md), [`round23`](2026-12-06-sp6-round23-fix-notes.md)/[`round24`](2026-12-06-sp6-round24-fix-notes.md)/[`round26`](2026-12-06-sp6-round26-fix-notes.md)/[`round27`](2026-12-06-sp6-round27-fix-notes.md)-fix-notes, `round28-fix-notes.md`): Corrected `Sp5InventoryRecord` link at [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) `:229` (formerly `:228`, `models.py#L223-L257` -> `#L208-L237`), updated §1.2/§1.3 (`100` files, `56` `.py`, `133` tests), §5.1/§5.2/§6, and resynced all shifted `#L...` / `:line` references across design and fix-note documents with automated AST symbol-range verification.

---

### Finding R28-P2-1: Non-`Mapping` / scalar / `str` container inputs across `_index_known_records_by_sequence`, `reconcile_subject_id`, and `collect_manifest_reconciliation`

#### 1. Invariant
Every collection or mapping parameter accepted by public-bundle reconciliation and subject-ID helpers must enforce its exact container type (`Sequence` excluding `str`/`bytes`/`bytearray`, or `Mapping`) and element/key invariants fail-closed with `BrainError(ErrorCode.INVALID_INPUT)` before falsy early returns, iteration, indexing, or `.items()` calls.

#### 2. Sibling Sweep
Audited every `Sequence`, `Mapping`, and `AbstractSet` entry point across [`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L103-L199) (`:216-280`, `:338-411`, `:475-499`; `499L`), [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L433-L492) (`492L`), and [`test_sp6_review_round27_cd.py`](../../tests/domain/test_sp6_review_round27_cd.py#L163-L274) (`274L`):
- Extracted [`_chk_seq`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L103-L105), [`_chk_manifests_and_pids`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L107-L118), [`_chk_rev_map`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L119-L128), and [`_chk_intent_map`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L130-L135) inside `_reconcile.py` (`R28_M2`).
- Fixed [`_index_known_records_by_sequence`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L176-L190) (`R28_M1`): replaced `if not known_records_by_sequence: return out` with `if known_records_by_sequence is None: return out` followed by `if not isinstance(known_records_by_sequence, Mapping): raise BrainError(ErrorCode.INVALID_INPUT, "invalid known_records_by_sequence")`, eliminating silent acceptance of `[]`, uncaught `AttributeError` on `["bad"]`, and uncaught `TypeError` on `{1: 123}` or `{1: "bad"}`.
- Enforced `_chk_seq` (plus strict `SkillRef.__post_init__()` / element checks) across ALL sibling sequence inputs: [`validate_recovery_markers`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L137-L161) (all 4 `restored_*` parameters), [`_index_known_records`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L162-L174), [`_validate_unemitted_sequences`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L192-L199), and [`reconcile_subject_id`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L216-L280).
- Hardened [`collect_manifest_reconciliation`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L338-L411) (`:350-359`) with `_chk_manifests_and_pids`, `_chk_intent_map`, `_chk_rev_map(..., PublicSkillId)`, and strict `int`/`>= 0` validation on `expected_hwm` before dict copying or sorting; confirmed [`reconcile_policy_exports`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L433-L492) validates recovery markers first and propagates identical fail-closed checks through `reconcile_subject_id` and `collect_manifest_reconciliation`.
- Checked [`test_sp6_review_round27_cd.py`](../../tests/domain/test_sp6_review_round27_cd.py#L163-L274): added assertions covering `known_records_by_sequence` (`[]`, `["bad"]`, `{1: 123}`, `{1: "bad"}`) on both `reconcile_subject_id` and `reconcile_policy_exports`, empty/byte/valid-char strings (`""`, `b""`, `"ab"`) on `_chk_seq`, scalar/set/`dict` inputs on every `reconcile_subject_id` sequence param, and bad `existing_intents`/`existing_rev_public_ids` on `collect_manifest_reconciliation`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | `reconcile_policy_exports` validates all container/marker arguments before updating policy or lock HWM state (`revocation.py:449-492`). |
| 2. Restore, rollback and migration rewind state | fixed here | Corrupt/scalar restore inputs (`known_records_by_sequence=[]`, `["bad"]`, `{1: 123}`) fail closed with `BrainError(ErrorCode.INVALID_INPUT)` rather than bypassing recovery digest checks. |
| 3. Old binaries, old data, version fences | holds | `None` remains accepted for optional `known_records_by_sequence=None`, while any non-`Mapping` collection (even empty `[]`) is rejected. |
| 4. Every path to the same invariant | fixed here | Shared `_chk_seq`, `_chk_manifests_and_pids`, `_chk_intent_map`, and `_chk_rev_map` protect `validate_recovery_markers`, `reconcile_subject_id`, `collect_manifest_reconciliation`, and `validate_policy_collections` uniformly. |
| 5. Concurrency, shutdown and cutoffs | holds | `_reconcile.py` deduplicates helper loops and remains `499L <= 500` lines. |
| 6. Authority, identity and scope | fixed here | `reconcile_subject_id` rejects `"ab"` / `""` / `b""` `str`/`bytes` arguments ahead of computing owner-signed policy approval subjects (`R28_M2`). |
| 7. Fail closed at limits and on the unknown | fixed here | Zero `AttributeError`/`TypeError` leaks on non-iterable scalars (`123`), `str`/`bytes`, sets (`{sref}`), `list` for `Mapping`, or bad nested sequences (`{1: 123}`, `{1: "bad"}`). |
| 8. What actually left, and to whom | holds | Malformed reconciliation inputs fail before clearing `reconciliation_required` or producing an export manifest (`0` bytes emitted). |
| 9. The world outside the daemon | not applicable | Pure in-memory reconciliation verification with zero external I/O. |
| 10. Evidence and oracles | fixed here | `PART 1A` `P1..P4` RED on `f2e5c5b9:src`, `PART 1B` RED, `PART 1C` `13 passed`, and `R28_M1`/`R28_M2` mutation kills (`0.33s`/`0.21s`, `survived=[]`). |
| 11. The document agrees with itself | fixed here | Documented in [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) `:106` and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) `:282-289`. |

---

### Finding R28-P2-2: Missing element/type invariants in `MainStoreSkillSnapshot`, `ExternalPublishedRegistry`, `SkillPublishApproval`, `StagedPublicBundle`, `PublishLifecycleOutcome`, and `skill_publish_subject_id`

#### 1. Invariant
Every remaining `public_bundle` dataclass and subject-ID builder holding typed mappings, tuples, enums, `ApprovalMessage`, or nested domain records must validate container and element/key/value types fail-closed in `__post_init__` or entry (with `BrainError(ErrorCode.INVALID_INPUT)`) while preserving CAS-tamper mismatch representation in `MainStoreSkillSnapshot` and semantic `RejectCode` classification in `verify_pre_publish`.

#### 2. Sibling Sweep
Audited every remaining class and helper across [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L123-L166) (`492L`) and [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L33-L58) (`:169-254`, `:447-459`; `496L`):
- [`MainStoreSkillSnapshot`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L123-L142) (`:130-142`, `R28_M3`): Validated every `(sr, cand)` in `skills` (`isinstance(sr, SkillRef)`, `isinstance(cand, SkillCandidate)`, `sr == cand.skill_ref`, plus `.__post_init__()`) and every `(bdig, raw)` in `blob_bytes` (`require_sha256_digest(bdig)`, `type(raw) is bytes`, `len(raw) <= MAX_RESOURCE_BYTES`) without enforcing `digest_bytes(raw) == bdig`, keeping `test_sp6_public_bundle_oracle.py:218-219` CAS tamper detection intact.
- [`ExternalPublishedRegistry`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L145-L166) (`:151-166`, `R28_M4`): Added `__post_init__` checking `require_destination(self.destination)`, `tuple` of `PublicBundleArchive` (calling `arch.__post_init__()`), and guarded `record_received(archive)` against non-`PublicBundleArchive` arguments before dereferencing `.manifest.target_destination`.
- [`SkillPublishApproval`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L33-L58) (`:45-58`, `R28_M5`): Added runtime checks for `_ka.ApprovalChannel`, `_ka.AssuranceLevel`, `_ka.ApprovalMessage`, `Mapping[str, bytes]` on `approved_filtered_bytes`, and non-empty `tuple` of valid `SkillRef`s (with `r.__post_init__()`) while keeping semantic policy checks (such as `TERMINAL` channel or digest mismatches) routed to their exact `RejectCode`s in `_verify_approval_binding`.
- [`skill_publish_subject_id`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L169-L191): Enforced `require_sha256_digest(manifest_digest)`, `_chk_seq` + `SkillRef`/`ResourceDigest` element validation on `source_skill_refs` and `filtered_resource_digests`.
- [`StagedPublicBundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L194-L254) (`:205-216`, `R28_M6`): Prepended structural type checks on `manifest`, `archive`, `str` digests/subject, `tuple` of `ExportedSkillRecord`, `Mapping[str, bytes]`, and `tuple` of `ResourceDigest` before attribute dereferencing while preserving `RejectCode.APPROVAL_SUBJECT_MISMATCH` for well-typed mismatched digests.
- [`PublishLifecycleOutcome`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L447-L459) (`:455-459`, `R28_M7`): Added `__post_init__` enforcing `require_opaque_id(export_id)`, `PolicyBundleState`, `LockHwmState`, `PublicBundleArchive`, and strict `type(completed) is bool`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | `PublishLifecycleOutcome` and `ExternalPublishedRegistry` reject malformed post-emit/receipt records cleanly before downstream consumption (`exporter.py:455-459`, `revocation.py:151-166`). |
| 2. Restore, rollback and migration rewind state | fixed here | Restored `MainStoreSkillSnapshot` snapshots cannot hold invalid `SkillRef`/`SkillCandidate` pairs or non-`bytes`/oversized CAS entries while legitimate tampered-CAS fixtures stay valid (`revocation.py:130-142`). |
| 3. Old binaries, old data, version fences | holds | Nested `PublicBundleArchive`/`PolicyBundleState`/`LockHwmState` version checks remain preserved across `__post_init__`. |
| 4. Every path to the same invariant | fixed here | Closed every remaining `public_bundle` dataclass & subject builder not yet hardened in Round-27 (`MainStoreSkillSnapshot`, `ExternalPublishedRegistry`, `SkillPublishApproval`, `StagedPublicBundle`, `PublishLifecycleOutcome`, `skill_publish_subject_id`). |
| 5. Concurrency, shutdown and cutoffs | holds | `revocation.py` (`492L`), `exporter.py` (`496L`), and `_reconcile.py` (`499L`) enforce `len(raw) <= MAX_RESOURCE_BYTES` and stay `<= 500` lines. |
| 6. Authority, identity and scope | fixed here | `SkillPublishApproval` & `skill_publish_subject_id` reject non-`ApprovalMessage`/non-`ApprovalChannel`/bad digest/ref inputs ahead of `verify_pre_publish` (`exporter.py:45-58,169-191`). |
| 7. Fail closed at limits and on the unknown | fixed here | Eliminated `TypeError` / `AttributeError` crashes when passing lists/bad objects into `SkillPublishApproval`, `StagedPublicBundle`, `ExternalPublishedRegistry.record_received`, or `PublishLifecycleOutcome` (`P5..P8`). |
| 8. What actually left, and to whom | holds | `ExternalPublishedRegistry.record_received` and `PublishLifecycleOutcome` fail closed on non-archive / invalid destination inputs. |
| 9. The world outside the daemon | holds | CAS tamper simulation (`test_sp6_public_bundle_oracle.py:218-219`) continues passing with `133 passed` total. |
| 10. Evidence and oracles | fixed here | `PART 1A` `P5..P8` RED on `f2e5c5b9:src`, `PART 1C` `13 passed in 0.86s`, `R28_M3..M7` all killed (`survived=[]`), and full 4-gate pass (`c1-r28-gates.txt`: `133 passed`). |
| 11. The document agrees with itself | fixed here | Synced in [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) `:106` and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) `:282-289`. |

---

### Finding R28-P2-3: Shifted `Sp5InventoryRecord` link (`models.py#L223-L257`) in `sp6-handover-ledger.md` and live citation sync

#### 1. Invariant
Every `#L...` and `:line` reference across SP6 design specs, `sp6-handover-ledger.md`, and active fix-notes (`round23`..`round28`) must resolve in-bounds and point to the exact lines of the named symbol/table row at `HEAD`, while historical provenance sections explicitly name their pre-edit commit SHA.

#### 2. Sibling Sweep
Audited EVERY `#L...` and `:line` link across [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) (`307L`), [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) (`186L`), [`round23-fix-notes.md`](2026-12-06-sp6-round23-fix-notes.md) (`302L`), [`round24-fix-notes.md`](2026-12-06-sp6-round24-fix-notes.md) (`137L`), [`round26-fix-notes.md`](2026-12-06-sp6-round26-fix-notes.md) (`99L`), and [`round27-fix-notes.md`](2026-12-06-sp6-round27-fix-notes.md) (`108L`):
- [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) (`307L`): Fixed [`Sp5InventoryRecord`](../../src/superbrain/domain/improvement/public_bundle/models.py#L208-L237) link at `:229` (was `:228`, `#L223-L257`), updated §1.2 (`:24`: `fee20a2c`, `100` files, `27` fix-notes, **`133 passed`**), §1.3 (`:28`, `:55-59` `_reconcile.py` `499L`, `exporter.py` `496L`, `revocation.py` `492L`, `:96` `test_sp6_review_round27_cd.py` `274L`, `:123` Round-28 row), §5.2 Lenses `4/5/7/10/11` (`:282-289`), and §6 primary/historical receipts (`:293-307`).
- [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) (`186L`): Updated `:106` with `_chk_seq` / `known_records_by_sequence` / `collect_manifest_reconciliation` container guards and `MainStoreSkillSnapshot` (noting intentional CAS-tamper compatibility), `ExternalPublishedRegistry`, `SkillPublishApproval`, `StagedPublicBundle`, `PublishLifecycleOutcome`, and `skill_publish_subject_id` invariants.
- [`2026-12-06-sp6-round23-fix-notes.md`](2026-12-06-sp6-round23-fix-notes.md) (`302L`): Resynced `_reconcile.py#L22-L79,L216-L314,L338-L465`, `revocation.py#L78-L120,L274-L359,L433-L492`, and `exporter.py#L461-L496` (`publish_approved_bundle`, shifted from `#L486-L500`) across `:142-146,172`.
- [`2026-12-06-sp6-round24-fix-notes.md`](2026-12-06-sp6-round24-fix-notes.md) (`137L`), [`2026-12-06-sp6-round26-fix-notes.md`](2026-12-06-sp6-round26-fix-notes.md) (`99L`), & [`2026-12-06-sp6-round27-fix-notes.md`](2026-12-06-sp6-round27-fix-notes.md) (`108L`): Resynced all live `_reconcile.py`, `revocation.py`, `exporter.py`, `round27_cd.py`, and `sp6-handover-ledger.md` (`:56,59,95,96,122,130,269,271,281,285,288-307`) references and scoped historical R26/R27 blob SHAs explicitly to `bd69c02b`/`e8e9ad60` and `06e1785a`/`f2e5c5b9`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure documentation & citation update; runtime semantics unchanged from `fee20a2c`. |
| 2. Restore, rollback and migration rewind state | holds | [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) `:106` and ledger §5.2 accurately describe CAS tamper simulation vs `MainStoreSkillSnapshot` validation. |
| 3. Old binaries, old data, version fences | holds | Version-fence documentation across §5.1 `:106` and §5.2 `:281` matches runtime v2 enforcement. |
| 4. Every path to the same invariant | fixed here | Swept ALL `#L...` links across ALL SP6 design & Round-23..28 fix-note files, catching `exporter.py#L461-L496` in `round23:172` and shifted ledger lines alongside `Sp5InventoryRecord` (`:229`). |
| 5. Concurrency, shutdown and cutoffs | holds | Verified `56` SP6 `.py` files all `<= 500` lines (`_reconcile.py` `499L`, `revocation.py` `492L`, `exporter.py` `496L`, `round27_cd.py` `274L`). |
| 6. Authority, identity and scope | holds | Preserved exact `c6` `oracle.py#L199-L209` link at `sp6-handover-ledger.md:271`. |
| 7. Fail closed at limits and on the unknown | fixed here | Updated Lens 7 (`:285`) and `:106` to match all new fail-closed R28 invariants. |
| 8. What actually left, and to whom | holds | Zero absolute OS paths or local-URI schemes, 100% relative portable markdown links (`check_docs_portability.py`: `ALL_DOCS_PORTABLE_AND_VALID=True`). |
| 9. The world outside the daemon | not applicable | Markdown edits only with zero external I/O. |
| 10. Evidence and oracles | fixed here | Verified via `check_docs_portability.py` plus automated AST symbol-to-line verification on every named `#L...` link across design and Round-23..28 docs. |
| 11. The document agrees with itself | fixed here | Fixed `Sp5InventoryRecord` (`models.py#L208-L237` at `:229`), `exporter.py#L461-L496` (`round23:172`), `100` files / `56` `.py` / `133` tests, and all Round-23..28 cross-references. |

---

## Verification Receipts & Blob Provenance

- **Tracked File Blob SHAs & Line Counts (Commit R28-1 `fee20a2c` Code/Tests + Docs before Commit R28-2):**
  - `src/superbrain/domain/improvement/public_bundle/_reconcile.py`: `499` lines (`08edf2db6b74f6d2134fb320279606546ba51fca`)
  - `src/superbrain/domain/improvement/public_bundle/revocation.py`: `492` lines (`ca9a8f716715da649128be5f3a64286c29fc881b`)
  - `src/superbrain/domain/improvement/public_bundle/exporter.py`: `496` lines (`af7606425a59ebfcaac35325cbc09b3ac0253812`)
  - `src/superbrain/domain/improvement/public_bundle/models.py`: `490` lines (`4d409e2215fc894b861c78d321144660e1d6d6a4`)
  - `src/superbrain/domain/improvement/public_bundle/_schema.py`: `310` lines (`556e72b4348802ea95f64483b7981bb72e9f9635`)
  - `tests/domain/test_sp6_review_round23_cd.py`: `500` lines (`458020f07eed0885af7b59d1f0b051ba471973bf`)
  - `tests/domain/test_sp6_review_round27_cd.py`: `274` lines (`d9b13af2f204f40bad959032167864e4f6fb5190`)
  - `docs/design/sp6-public-bundle-revocation.md`: `186` lines (`6e38b04f19e99c17d216476c13c4c64a2ae5b15c`)
  - `docs/design/sp6-handover-ledger.md`: `307` lines (`7c3617bb2d1b9de1eace9b7e74ce982b9824d75f`)
  - `docs/reviews/2026-12-06-sp6-round23-fix-notes.md`: `302` lines (`1264f367a2f234903b4dd3d31342c5a3d826589a`)
  - `docs/reviews/2026-12-06-sp6-round24-fix-notes.md`: `137` lines (`5ef90aefdbec18484995ff2dbe6c06646d6fc4fa`)
  - `docs/reviews/2026-12-06-sp6-round26-fix-notes.md`: `99` lines (`70423887e46805a4af3cde243b41d2a4a1aecc4b`)
  - `docs/reviews/2026-12-06-sp6-round27-fix-notes.md`: `108` lines (`c3189f29b120d47946e11da1414f2eb72b319f6a`)
- **Commit R28-1 4-Gate Check (`fee20a2c292350abae747ff9e098c88dabc3fd7e`; `c1-r28-gates.txt`):**
  - `SP6_PY_COUNT: 56`, `OVER500: []`, `tests/domain/__init__.py exists: False`, `FORBIDDEN_DIFF: ''`
  - `ruff check` (`56` `.py` files): `RC: 0` (`All checks passed!`)
  - `lint-imports`: `RC: 0` (`Analyzed 215 files, 1349 dependencies`, `Contracts: 2 kept, 0 broken`)
  - `mypy` (`34` SP6 source files): `RC: 0` (`Success: no issues found in 34 source files`; also verified `mypy` on all `8` files incl. `test_sp6_review_round27_cd.py` `RC: 0`)
  - `pytest -q` (`tests/architecture/test_imports.py` + `22` `test_sp6*.py` files = `23` test files): `RC: 0` (`133 passed, 11 warnings in 17.43s`; `0` SP6 warnings)
- **Round-28 Behavioral RED & Strict Single-Site Mutation Receipts (`mutation-receipts-r28.txt`):**
  - `PART 1A` (`f2e5c5b9:src`): `RC_BEHAVIORAL_RED: 1`, `BEHAVIORAL_RED_COUNT=8/8` (`P1_krec_seq_empty_list`, `P2_krec_seq_bad_list`, `P3_krec_seq_non_iter_val`, `P4_obs_manifests_scalar`, `P5_main_store_bad_entries`, `P6_ext_registry_bad_bundles`, `P7_approval_bad_filtered_bytes`, `P8_publish_outcome_bad_types`)
  - `PART 1B` (`f2e5c5b9:src` on `test_sp6_review_round27_cd.py`): `RC: 1` (`1 failed, 2 passed in 0.18s`)
  - `PART 1C` (`fee20a2c:src` on `test_sp6_public_bundle_oracle.py`, `test_sp6_review_round23_cd.py`, `test_sp6_review_round27_cd.py`): `RC: 0` (`13 passed in 0.86s`)
  - `PART 2` (`7/7` strict single-site mutations on `fee20a2c:src`, `cnt == 1`, `killed=7/7 survived=[]`):
    - `R28_M1` (`_reconcile.py` `_index_known_records_by_sequence` `Mapping` guard reverted): `RC: 1` (`1 failed, 2 passed in 0.33s`)
    - `R28_M2` (`_reconcile.py` `_chk_seq` `(str, bytes, bytearray)` exclusion dropped): `RC: 1` (`1 failed, 2 passed in 0.21s`)
    - `R28_M3` (`revocation.py` `MainStoreSkillSnapshot` `skills` entry loop -> `pass`): `RC: 1` (`1 failed, 2 passed in 0.22s`)
    - `R28_M4` (`revocation.py` `ExternalPublishedRegistry.__post_init__` -> `pass`): `RC: 1` (`1 failed, 2 passed in 0.22s`)
    - `R28_M5` (`exporter.py` `SkillPublishApproval` `approved_filtered_bytes` check dropped): `RC: 1` (`1 failed, 2 passed in 0.22s`)
    - `R28_M6` (`exporter.py` `StagedPublicBundle` structural type guard -> `pass`): `RC: 1` (`AttributeError` at `exporter.py:217`, `1 failed, 2 passed in 0.18s`)
    - `R28_M7` (`exporter.py` `PublishLifecycleOutcome.__post_init__` -> `pass`): `RC: 1` (`1 failed, 2 passed in 0.20s`)
