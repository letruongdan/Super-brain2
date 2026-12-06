# SP6 Round-27 Fix Notes (`sp6_parallel_work`)

Responses and 3-part review notes (`1. Invariant`, `2. Sibling Sweep`, `3. Lens Table`) closing all `2` findings (and all adjacent variants) raised by `Round-27 SP6 Independent Reviewer` (`40376d7f` against `e8e9ad60f2a572668dfe34bf242787a1de8475d7`), committed as code/test **Commit R27-1** (`06e1785a5b28c0a718fb0fe3de35cce2633c0940`) followed by docs-only **Commit R27-2**.

## Remediation Summary

- **Code & Test Fixes (`Commit R27-1` = `06e1785a5b28c0a718fb0fe3de35cce2633c0940`, `6` files):**
  1. `P2-1` ([`public_bundle/models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py), [`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py), [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py), [`_schema.py`](../../src/superbrain/domain/improvement/public_bundle/_schema.py), [`test_sp6_review_round23_cd.py`](../../tests/domain/test_sp6_review_round23_cd.py), [`test_sp6_review_round27_cd.py`](../../tests/domain/test_sp6_review_round27_cd.py)): Enforced runtime element/collection invariants on all direct `public_bundle` dataclasses (`PublicRevocationEntry`, `ExportedSkillRecord`, `ExportIntentRecord`, `O1LicensePolicy` `frozenset` SPDX, `PublicManifestSkillEntry`, `PublicBundleManifest`, `PublicBundleArchive`, `SkillCandidate`, `_req_attr`), `PolicyBundleState.__post_init__` (`validate_policy_collections`), `MainStoreSkillSnapshot.__post_init__`, `revoke_*` mutators (`RevocationReasonCode` and key-type validation before lookup/`cur.get(key) == entry` `StrEnum == str` replay), `reconcile_subject_id` element/mapping guards, and `migrate_v1_store_state` duplicate `bundle_sequence` fail-closed `INTEGRITY_FAILURE`.
- **Docs-Only Fixes (`Commit R27-2`, zero edits under `src/` or `tests/`):**
  2. `P2-2` ([`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), [`round23-fix-notes.md`](2026-12-06-sp6-round23-fix-notes.md), [`round24-fix-notes.md`](2026-12-06-sp6-round24-fix-notes.md), [`round26-fix-notes.md`](2026-12-06-sp6-round26-fix-notes.md), `round27-fix-notes.md`): Updated §5.1 `:106`, ledger §1.2/§1.3/§5.2/§6 (`99` total files / `56` `.py` / `132` tests as of Round-27; now `101` files / `134` tests as of Round-29), all shifted live `#L...` / `:line` citations across Round-23/24/26 fix notes (correcting the stale `round26-fix-notes.md:23` `models.py` note), and verified post-edit 4-gate, RED/GREEN, and `8/8` mutation receipts.

---

### Finding R27-P2-1: Direct dataclass construction, collection/mutator type guards, `reconcile_subject_id` validation, and duplicate v1 `bundle_sequence`

#### 1. Invariant
Every public-bundle domain record, state container, revocation mutator, reconciliation subject builder, and v1->v2 migration path must validate container types (`frozenset`, `tuple`, `Mapping`), element types (`PublicSkillId`, `SkillRef`, `ExportedSkillRecord`, `ExportIntentRecord`, `PublicRevocationEntry`, `PublicBundleManifest`, `RepoExportPolicy`, `O1LicensePolicy`, `RevocationReasonCode`), key consistency (`k == rec.export_id`, `k == p.repo_id`), and `bundle_sequence` uniqueness fail-closed with `BrainError` (`INVALID_INPUT` / `INTEGRITY_FAILURE`) before dereferencing attributes, looking up dictionary keys, comparing `StrEnum == str`, or overwriting `by_seq` slots.

#### 2. Sibling Sweep
Audited every domain dataclass, collection container, mutator, subject-ID builder, and migration loop across [`public_bundle/models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py#L109-L498), [`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L157-L497), [`PolicyBundleState`..`MainStoreSkillSnapshot`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L81-L155), [`_update_rev_map`..`revoke_public_id`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L318-L367), [`_schema.py`](../../src/superbrain/domain/improvement/public_bundle/_schema.py#L175-L315), [`test_sp6_review_round23_cd.py`](../../tests/domain/test_sp6_review_round23_cd.py#L212-L243), and [`test_sp6_review_round27_cd.py`](../../tests/domain/test_sp6_review_round27_cd.py#L44-L163):
- [`public_bundle/models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py#L109-L498) (`498L` in `412e9180`, `500L` in `d1c61cdb`, `490L` in `06e1785a`): Extracted shared `_req_attr` (`:109-111`, guarding `ResourceDistributionEntry` and `Sp5InventoryRecord` attribution fields), enforced `isinstance(..., frozenset)` + `_SPDX_RE` on `O1LicensePolicy` (`L251-L265`, `R27_M2`), full tuple/frozenset/element checks on `SkillCandidate` (`L267-L292`), `PublicManifestSkillEntry` (`L314-L332`), `PublicRevocationEntry` (`L334-L348`: `PublicSkillId` + `RevocationReasonCode` + `require_canonical_timestamp`, `R27_M1`), `PublicBundleManifest` (`L350-L391`: `tuple` of `PublicManifestSkillEntry` and `PublicRevocationEntry`), `PublicBundleArchive` (`L413-L433`), `ExportedSkillRecord.__post_init__` (`L447-L460`: `SkillRef`, `PublicSkillId`, `tuple` of `ResourceExportMapping`, strengthened with nested element `.__post_init__()` in Round-29 `d1c61cdb`, `R27_M3`), and `ExportIntentRecord` (`L462-L498`: `ExportIntentStatus`, `tuple` of `ExportedSkillRecord` + nested `.__post_init__()`, `tuple` of `PublicRevocationEntry` via `validate_header()` + `__post_init__()`).
- [`_index_known_records`..`reconcile_subject_id`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L157-L266) & [`validate_policy_collections`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L465-L497) (`497L` in `412e9180`, `498L` in `d1c61cdb`, `483L` at `06e1785a`): Added `_validate_repo_policies` (`L465-L471`) and `validate_policy_collections` (`L473-L497`, guarding `O1LicensePolicy`, `frozenset` `used_nonces`/`quarantined_digests`, `Mapping` + key/type checks on `repo_policies`, `export_intents`, and all 4 `revoked_*` maps incl. `RevocationReasonCode`, canonical timestamps, `SkillRef`/`PublicSkillId` `.__post_init__()`, `require_opaque_id(skill_id)`, and `require_sha256_digest` — killed by `R27_M4`, `R27_M5`); added `krec.__post_init__()` in `_index_known_records` (`:163-175`) alongside `reconcile_subject_id` element/mapping validation (`:215-279`, `R27_M7`); flattened duplicate branch logic in `collect_manifest_reconciliation` (`:345-418`).
- [`PolicyBundleState`..`MainStoreSkillSnapshot`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L81-L155) & [`_update_rev_map`..`revoke_public_id`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L318-L367) (`498L` in `412e9180`, `499L` in `d1c61cdb`, `495L` at `06e1785a`): Delegated `PolicyBundleState.__post_init__` (`L81-L120`) to `_rec.validate_policy_collections`; guarded `MainStoreSkillSnapshot.__post_init__` `Mapping` fields (`L134-L155`, strengthened with element/entry checks in Round-28 `fee20a2c`); checked `isinstance(entry[0], RevocationReasonCode)` in `_update_rev_map` (`:320-322`, `R27_M6`) BEFORE `cur.get(key) == entry` (`:322`, eliminating `StrEnum == str` replay acceptance on already-revoked keys) alongside `SkillRef` / `PublicSkillId` checks in `revoke_skill_ref` (`:343-344`) and `revoke_public_id` (`:366-367`) ahead of dict lookup (`TypeError` on unhashable dict/list keys eliminated).
- [`_schema.py`](../../src/superbrain/domain/improvement/public_bundle/_schema.py#L173-L313) (`313L` at `HEAD`, `310L` at `06e1785a`): Delegated pre-built `PublicRevocationEntry`/`ExportedSkillRecord` checks in `_parse_intent` (`:194-196,207-209`) to `.__post_init__()` and added duplicate `bundle_sequence` `ErrorCode.INTEGRITY_FAILURE` detection inside `migrate_v1_store_state` (`:281-282`, `R27_M8`) so silent dictionary overwrites across conflicting v1 intents (e.g. a legacy unemitted placeholder sharing `bundle_sequence` with an exported intent) fail closed.
- [`test_sp6_review_round23_cd.py`](../../tests/domain/test_sp6_review_round23_cd.py#L212-L243) (`500L`) & [`test_sp6_review_round27_cd.py`](../../tests/domain/test_sp6_review_round27_cd.py#L44-L163) (`431L` at `HEAD`, `156L` in Commit R27-1): Preserved bypassed-field coverage via `dataclasses.replace` + `object.__setattr__` (`round23_cd.py:212-215`) and added 2 comprehensive tests (`round27_cd.py:44-163`, with Round-28/29 tests appended at `:166-431`) killing all `10` behavioral RED probes and `8/8` strict single-site mutations.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | `PolicyBundleState.__post_init__`, `ExportIntentRecord.validate_header()`, and `migrate_v1_store_state` fail closed before persisting partial or overwritten state (`revocation.py:98-114`, `_schema.py:281-282`). |
| 2. Restore, rollback and migration rewind state | fixed here | Duplicate `bundle_sequence` entries in restored/migrated v1 `export_intents` now raise `BrainError(ErrorCode.INTEGRITY_FAILURE)` instead of silently losing the earlier slot (`R27_M8`). |
| 3. Old binaries, old data, version fences | fixed here | Direct v2 dataclasses, `PolicyBundleState`, `MainStoreSkillSnapshot`, and v1->v2 migration enforce identical schema, type, `frozenset`, `Mapping`, key, and sequence invariants (`models.py`, `_reconcile.py:474-498`, `_schema.py`). |
| 4. Every path to the same invariant | fixed here | Closed all 4 adjacent gaps alongside reported sites: attribution helpers (`_req_attr`), sibling dataclasses (`O1LicensePolicy`, `SkillCandidate`, `PublicManifestSkillEntry`, `PublicBundleManifest`, `PublicBundleArchive`), `MainStoreSkillSnapshot`, `revoke_skill_ref`/`revoke_public_id` hashability checks, and `reconcile_subject_id` element guards. |
| 5. Concurrency, shutdown and cutoffs | holds | Deterministic bounded validation across `models.py` (`500L`, `490L` at `06e1785a`), `_reconcile.py` (`498L`, `483L` at `06e1785a`), `revocation.py` (`499L`, `495L` at `06e1785a`), and `_schema.py` (`313L`, `310L` at `06e1785a`), all remaining `<= 500` lines. |
| 6. Authority, identity and scope | fixed here | `reconcile_subject_id` rejects forged/malformed `observed_manifests`, `additional_revoked_public_ids`, `known_records`, `repo_policies`, and `o1_policy` ahead of digest hashing (`_reconcile.py:215-279`, `R27_M7`). |
| 7. Fail closed at limits and on the unknown | fixed here | `list`/`set` replacements for `frozenset`/`tuple`/`Mapping`, raw `str` reasons replayed on existing keys, unhashable keys, invalid attribution strings, and corrupt pre-built dataclasses all fail closed with `BrainError` (zero `AttributeError`/`TypeError` leaks). |
| 8. What actually left, and to whom | holds | Malformed `PublicBundleManifest` / `PublicBundleArchive` / `ExportIntentRecord` objects fail closed in `__post_init__` before staging or emission (`0` bytes emitted). |
| 9. The world outside the daemon | holds | Pure domain validation with zero host/network I/O. |
| 10. Evidence and oracles | fixed here | `PART 1A` `10/10` RED on `e8e9ad60:src`, `PART 1B` `test_sp6_review_round27_cd.py` `RC=1` (`2 failed in 0.18s`), `PART 1C` `RC=0` (`6 passed in 0.84s`), `8/8` strict single-site mutations killed (`R27_M1..M8`, `survived=[]`), and full 4-gate pass (`132 passed in 17.97s`). |
| 11. The document agrees with itself | fixed here | [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) (`:106`), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), and fix-notes recorded `06e1785a` in Round-27 (live citations kept synced to `d1c61cdb` at Round-29). |

---

### Finding R27-P2-2: Spec/ledger sync, stale Round-26 `models.py` claim, and shifted line citations across fix-notes

#### 1. Invariant
Design specs, `sp6-handover-ledger.md`, and review fix-notes (`round23`, `round24`, `round26`, `round27`) must accurately describe live code behavior, aggregate inventory/test counts, and current `#L...` / `:line` citations against committed `HEAD` (while scoping historical commit receipts explicitly to their recorded SHAs), with zero stale misstatements or broken/non-portable links.

#### 2. Sibling Sweep
Audited every live line reference, inventory count, design clause, and receipt across [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), [`2026-12-06-sp6-round23-fix-notes.md`](2026-12-06-sp6-round23-fix-notes.md), [`2026-12-06-sp6-round24-fix-notes.md`](2026-12-06-sp6-round24-fix-notes.md), [`2026-12-06-sp6-round26-fix-notes.md`](2026-12-06-sp6-round26-fix-notes.md), and `2026-12-06-sp6-round27-fix-notes.md`:
- [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) (`186L`): Extended §5.1 `:106` to document direct `public_bundle` dataclass invariants (`O1LicensePolicy` `frozenset` SPDX, `PublicRevocationEntry`, `ExportedSkillRecord`, `ExportIntentRecord`, `PublicManifestSkillEntry`, `PublicBundleManifest`, `PublicBundleArchive`, `SkillCandidate`, attribution fields), `PolicyBundleState.__post_init__` (`_rec.validate_policy_collections`), `MainStoreSkillSnapshot.__post_init__`, `reconcile_subject_id` validation, `revoke_*` `RevocationReasonCode` + key checks before lookup, and duplicate `bundle_sequence` `INTEGRITY_FAILURE` in `migrate_v1_store_state`.
- [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) (`308L` at `HEAD`, `306L` in Commit R27-2): Updated §1.2 (`:24`: `d1c61cdb` at `HEAD` / `fee20a2c` in R28 / `06e1785a` in R27), §1.3 (`:28`, `:55-59` live `.py` line counts — `models.py` `490`, `_reconcile.py` `499`, `exporter.py` `496`, `revocation.py` `492`, `_schema.py` `310`, `round27_cd.py` `274` in R28; `500`/`498`/`499`/`499`/`313`/`431` in `d1c61cdb`), §5.2 Lens 3/4/5/7/10/11 (`:282-290`), and §6 receipts (`:294-308`).
- [`2026-12-06-sp6-round23-fix-notes.md`](2026-12-06-sp6-round23-fix-notes.md) (`302L`): Kept live `_reconcile.py`, `revocation.py`, and `exporter.py` links at `:142-146,172` synced across rounds while preserving untouched `round23_ab.py` / `round23_cd.py` and `102dfb15` historical receipts.
- [`2026-12-06-sp6-round24-fix-notes.md`](2026-12-06-sp6-round24-fix-notes.md) (`137L`): Updated live `_schema.py`, `public_bundle/models.py` (`O1LicensePolicy` `L251-L265`), `revocation.py`, `_reconcile.py`, and `sp6-handover-ledger.md` citations (`:24-132, 268-308`, Lens 3, Stream A) across `:20,40,82-84,92-94,101,108-109`.
- [`2026-12-06-sp6-round26-fix-notes.md`](2026-12-06-sp6-round26-fix-notes.md) (`99L`): Updated `:10,20-24,31-35,41,52-55,66,71,77` so all live `_schema.py`, `revocation.py`, `_reconcile.py`, `models.py`, `sp6-handover-ledger.md` (`:55,56,59,95,272,282,289-308`), and `round23`/`round24` citations match `HEAD`, fixed `:23` to drop the inaccurate pre-R27 claim that `PublicRevocationEntry.__post_init__` / `ExportIntentRecord.__post_init__` already validated instances before Round-27 (recording the actual Commit R26-1 inline guards unified into `.__post_init__()` in `06e1785a`), and scoped `:77-84` explicitly as pre-R27 historical `bd69c02b`/`e8e9ad60` snapshots.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure markdown documentation sync; runtime crash/recovery paths unchanged from Commit R27-1. |
| 2. Restore, rollback and migration rewind state | fixed here | `sp6-public-bundle-revocation.md:106` and `sp6-handover-ledger.md:282` record duplicate `bundle_sequence` failure semantics alongside strict v1->v2 rules. |
| 3. Old binaries, old data, version fences | fixed here | Ledger §5.2 Lens 3 (`:282`) and §5.1 `:106` document direct v2 dataclass + collection invariants uniformly with v1 migration. |
| 4. Every path to the same invariant | fixed here | Swept ALL live `#L...` / `:line` references across `round23`, `round24`, `round26`, `sp6-public-bundle-revocation.md`, and `sp6-handover-ledger.md`. |
| 5. Concurrency, shutdown and cutoffs | holds | Recorded `56` SP6 `.py` files all `<= 500` lines (`models.py` `490L`->`500L`, `_reconcile.py` `499L`->`498L`, `exporter.py` `496L`->`499L`, `revocation.py` `492L`->`499L`, `_schema.py` `310L`->`313L`, `round23_cd.py` `500L`, `round27_cd.py` `274L`->`431L`). |
| 6. Authority, identity and scope | fixed here | Documented `reconcile_subject_id` fail-closed element/mapping validation and kept `c6` [`oracle.py`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L200-L209) ledger link synced. |
| 7. Fail closed at limits and on the unknown | fixed here | Updated Lens 7 (`sp6-handover-ledger.md:286`) and `:106` to state exact fail-closed direct dataclass, mapping, and `revoke_*` replay protections. |
| 8. What actually left, and to whom | holds | Verified zero non-portable URIs (`file:`), zero local drive/worktree paths, and 100% relative portable links across docs (`check_docs_portability.py`). |
| 9. The world outside the daemon | not applicable | Documentation edits only with zero external I/O. |
| 10. Evidence and oracles | fixed here | Automated line-count, `git hash-object` blob SHA, `#L...` bounds, semantic ledger line-number, and 3-part fix-note format checks verified post-edit. |
| 11. The document agrees with itself | fixed here | Resolved stale `round26-fix-notes.md:23` `models.py` claim, synced `99` files / `56` `.py` / `132` tests for R27 (`101` / `56` / `134` at `HEAD`), and aligned all shifted line refs. |

---

## Verification Receipts & Blob Provenance

- **Historical Tracked File Blob SHAs & Line Counts (Commit R27-1 `06e1785a` Code/Tests + Docs at Commit R27-2 `f2e5c5b9` prior to Round-28 `fee20a2c`):**
  - `src/superbrain/domain/improvement/public_bundle/models.py`: `490` lines (`4d409e2215fc894b861c78d321144660e1d6d6a4`)
  - `src/superbrain/domain/improvement/public_bundle/_reconcile.py`: `483` lines (`d3e3e4b28eae436263fb752a04463fd8d731e74c`)
  - `src/superbrain/domain/improvement/public_bundle/revocation.py`: `495` lines (`34478032fc79585fd523cb39be6fed8de94c6eee`)
  - `src/superbrain/domain/improvement/public_bundle/_schema.py`: `310` lines (`556e72b4348802ea95f64483b7981bb72e9f9635`)
  - `tests/domain/test_sp6_review_round23_cd.py`: `500` lines (`458020f07eed0885af7b59d1f0b051ba471973bf`)
  - `tests/domain/test_sp6_review_round27_cd.py`: `156` lines (`84d6016eff1f0860343a5e23ae8600fbdb178c84`)
  - `docs/design/sp6-public-bundle-revocation.md`: `186` lines (`d3eff3225ba04fd2fb5b4fdb88e9b4fb53db3a98`)
  - `docs/design/sp6-handover-ledger.md`: `306` lines (`56f1abab4d805da6d5b38e1a8eefbdadb4264ba8`)
  - `docs/reviews/2026-12-06-sp6-round23-fix-notes.md`: `302` lines (`213cf09e0f8718c3ddffffe49ec2d181fe302f31`)
  - `docs/reviews/2026-12-06-sp6-round24-fix-notes.md`: `137` lines (`30b08381692194e409e6ba92b4dd8a8696a51436`)
  - `docs/reviews/2026-12-06-sp6-round26-fix-notes.md`: `99` lines (`b2f5d142aa5e34c5f2cd28abdea897c3c99641c9`)
- **Commit R27-1 4-Gate Check (`06e1785a5b28c0a718fb0fe3de35cce2633c0940`; `c1-r27-gates.txt`):**
  - `SP6_PY_COUNT: 56`, `OVER500: []`, `tests/domain/__init__.py exists: False`, `FORBIDDEN_DIFF: ''`
  - `ruff check` (`56` `.py` files): `RC: 0` (`All checks passed!`)
  - `lint-imports`: `RC: 0` (`Analyzed 215 files, 1348 dependencies`, `Contracts: 2 kept, 0 broken`)
  - `mypy` (`34` SP6 source files): `RC: 0` (`Success: no issues found in 34 source files`)
  - `pytest -q` (`tests/architecture/test_imports.py` + `22` `test_sp6*.py` files = `23` test files): `RC: 0` (`132 passed, 11 warnings in 17.97s`; `0` SP6 warnings)
- **Round-27 Behavioral RED & Strict Single-Site Mutation Receipts (`mutation-receipts-r27.txt`):**
  - `PART 1A` (`e8e9ad60:src`): `RC_BEHAVIORAL_RED: 1`, `BEHAVIORAL_RED_COUNT=10/10` (`P1_rev_entry_bad_pid`, `P2_exported_skill_bad_mappings`, `P3_export_intent_bad_skills_elem`, `P4_o1_bare_str_licenses`, `P5_manifest_bad_revocations`, `P6_pol_list_revoked_skill_ids`, `P7_pol_bad_nonces_type`, `P8_revoke_replay_str_reason`, `P9_reconcile_subject_bad_add_pid`, `P10_v1_duplicate_bundle_seq`)
  - `PART 1B` (`e8e9ad60:src` on `test_sp6_review_round27_cd.py`): `RC: 1` (`2 failed in 0.18s`)
  - `PART 1C` (`06e1785a:src` on `test_sp6_review_round23_cd.py` + `test_sp6_review_round27_cd.py`): `RC: 0` (`6 passed in 0.84s`)
  - `PART 2` (`8/8` strict single-site mutations on `06e1785a:src`, `cnt == 1`, `killed=8/8 survived=[]`):
    - `R27_M1` (`models.py` `PublicRevocationEntry` `PublicSkillId` guard removed): `RC: 1` (`1 failed, 1 passed in 0.32s`)
    - `R27_M2` (`models.py` `O1LicensePolicy` `frozenset` guard removed): `RC: 1` (`1 failed, 1 passed in 0.20s`)
    - `R27_M3` (`models.py` `ExportedSkillRecord.__post_init__` bypassed): `RC: 1` (`AttributeError` at `_reconcile.py:179` in `06e1785a`, `2 failed in 0.20s`)
    - `R27_M4` (`_reconcile.py` `validate_policy_collections` `frozenset` nonces/quarantine guard removed): `RC: 1` (`1 failed, 1 passed in 0.34s`)
    - `R27_M5` (`_reconcile.py` `validate_policy_collections` `export_intents` key/type guard removed): `RC: 1` (`1 failed, 1 passed in 0.15s`)
    - `R27_M6` (`revocation.py` `_update_rev_map` `RevocationReasonCode` guard removed): `RC: 1` (`1 failed, 1 passed in 0.22s`)
    - `R27_M7` (`_reconcile.py` `reconcile_subject_id` `PublicSkillId` guard removed): `RC: 1` (`AttributeError` at `_reconcile.py:222` in `06e1785a`, `1 failed, 1 passed in 0.24s`)
    - `R27_M8` (`_schema.py` `migrate_v1_store_state` duplicate `bundle_sequence` check removed): `RC: 1` (`1 failed, 1 passed in 0.22s`)
