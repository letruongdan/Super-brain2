# SP6 Round-26 Fix Notes (`sp6_parallel_work`)

Responses and 3-part review notes (`1. Invariant`, `2. Sibling Sweep`, `3. Lens Table`) closing all `2` findings raised by `Round-26 SP6 Independent Reviewer` (`8eaf8847` against `34c9d66fda9dc2b20764243a4ce3654be40d51b7`), committed as code/test Commit R26-1 (`bd69c02bc6f372849469904701c56606ea459ea2`) followed by docs-only Commit R26-2.

## Remediation Summary

- **Code & Test Fixes (`Commit R26-1` = `bd69c02bc6f372849469904701c56606ea459ea2`, `3` files):**
  1. `P2-1` (`_schema.py`, `revocation.py`, `test_sp6_review_round23_cd.py`): Enforced canonical fixed-width UTC timestamps (`require_canonical_timestamp`), opaque `skill_id` (`require_opaque_id(..., label="skill_id")`), and pre-built `PublicRevocationEntry` / `ExportedSkillRecord` field-type invariants across `_rev_entry`, `migrate_v1_store_state`, `_parse_intent`, and `PolicyBundleState.__post_init__` (`_chk_rev_map`).
- **Docs-Only Fixes (`Commit R26-2`, zero edits under `src/` or `tests/`):**
  2. `P2-2` (`round23-fix-notes.md`, `round24-fix-notes.md`, `sp6-public-bundle-revocation.md`, `sp6-handover-ledger.md`, `round26-fix-notes.md`): Corrected shifted [`test_sp6_holdout_oracle.py`](../../tests/domain/test_sp6_holdout_oracle.py#L89-L91,L141-L166,L206-L218) and [`oracle.py`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L199-L209) line citations, resynced live `_schema.py` / `revocation.py` / `round23_cd.py` ranges across Round-23/24 notes, updated revocation design & ledger inventory (`97` total files as of Round-26 Commit R26-2; now `100` as of Round-28), and logged all post-edit 4-gate & mutation receipts.

---

### Finding R26-P2-1: Revocation timestamp, opaque `skill_id`, and pre-built intent-entry validation gaps

#### 1. Invariant
Every revocation map entry (`revoked_skill_ids`, `revoked_skill_refs`, `revoked_rights_digests`, `revoked_public_ids`), every `ExportIntentRecord.revocations_included` element, and every `ExportIntentRecord.skills` element must satisfy the same key, enum, opaque-ID, digest, and canonical fixed-width UTC timestamp invariants whether constructed directly as domain dataclasses or parsed from v1 serialized state (failing closed with `BrainError(ErrorCode.INVALID_INPUT)` rather than accepting invalid data or raising downstream `AttributeError`).

#### 2. Sibling Sweep
Checked [`_schema.py`](../../src/superbrain/domain/improvement/public_bundle/_schema.py#L173-L313), [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L77-L114,L317-L370), [`public_bundle/models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py#L335-L348,L447-L500), [`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L119-L162,L163-L213,L474-L498), and [`test_sp6_review_round23_cd.py`](../../tests/domain/test_sp6_review_round23_cd.py#L212-L243):
- [`_schema.py:246-253`](../../src/superbrain/domain/improvement/public_bundle/_schema.py#L246-L253) (`_rev_entry`): Imported `require_canonical_timestamp` from `superbrain.core._kernel_workspace` (`:15`) and wrapped `_req_str(ts_val, "revocation.revoked_at")` inside `require_canonical_timestamp(...)` (`:252`, `R26_C4`), aligning all 4 `revoked_*` migration maps (`revoked_skill_ids`, `revoked_skill_refs`, `revoked_rights_digests`, `revoked_public_ids`).
- [`_schema.py:295-297`](../../src/superbrain/domain/improvement/public_bundle/_schema.py#L295-L297) (`migrate_v1_store_state`): Enforced `require_opaque_id(_req_str(k, "revoked_skill_ids key"), label="skill_id")` on `revoked_skill_ids` keys alongside existing `_parse_sref`, `require_sha256_digest` (`revoked_rights_digests`), and `_parse_pid` key validation.
- [`_schema.py:189-219`](../../src/superbrain/domain/improvement/public_bundle/_schema.py#L189-L219) (`_parse_intent`): Enforced strict validation on pre-built `PublicRevocationEntry` (`:194-196`) and pre-built `ExportedSkillRecord` (`:207-209`, `R26_C1`), matching the serialized dict branches (`PublicRevocationEntry.__post_init__`, `ExportedSkillRecord.__post_init__`, and `ExportIntentRecord.__post_init__` in [`models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py#L335-L348,L447-L500) were subsequently hardened for direct dataclass instantiation in Round-27 `06e1785a` — pre-R27 Commit R26-1 added inline `_parse_intent` guards later unified into `.__post_init__()` at `:195,208`).
- [`revocation.py:77-114`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L77-L114) + [`_reconcile.py:474-498`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L474-L498) (`PolicyBundleState.__post_init__` -> `validate_policy_collections`, unifying Commit R26-1 `_chk_rev_map`): Enforced uniform `Mapping`, key-type (`str` / `SkillRef` / `PublicSkillId`), 2-`tuple`, `RevocationReasonCode`, and `require_canonical_timestamp(rv[1])` (`R26_C3`) checks across all 4 `revoked_*` maps, plus `require_opaque_id(sid, label="skill_id")` on `revoked_skill_ids` (`_reconcile.py:495-496`, `R26_C2`) and `require_sha256_digest(rdig)` on `revoked_rights_digests` (`_reconcile.py:497-498`). Verified all public mutators (`revoke_skill_id`, `revoke_skill_ref`, `revoke_distribution_rights`, `revoke_public_id` at `revocation.py:317-370`) and `_reconcile.validate_recovery_markers` (`_reconcile.py:138-162`) enforce `require_opaque_id` / `require_sha256_digest` / `require_canonical_timestamp`.
- [`test_sp6_review_round23_cd.py:212-243`](../../tests/domain/test_sp6_review_round23_cd.py#L212-L243): Added fail-closed `ErrorCode.INVALID_INPUT` assertions covering `"bad/skill"`, `"not-a-ts"` in `revoked_skill_ids` and `revoked_public_ids`, pre-built `bad_sk = ExportedSkillRecord(..., cast(Any, "bad"))` under matching `"export_id": "e1"`, direct `pb_schema._rev_entry(("owner_revoked", "not-a-ts"))`, and direct `PolicyBundleState` bad `skill_id` / revocation timestamp construction (`6/6` RED on `34c9d66f:src`, `4/4` strict single-site mutations killed).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Strict v1->v2 migration & `PolicyBundleState.__post_init__` run deterministically before store persistence or export intent transition (`revocation.py:77-114`). |
| 2. Restore, rollback and migration rewind state | fixed here | Restored/migrated v1 snapshots reject malformed revocation timestamps (`"not-a-ts"`), invalid `skill_id`s (`"bad/skill"`), and corrupt pre-built intent entries fail-closed (`_schema.py:189-219,246-253,295-297`). |
| 3. Old binaries, old data, version fences | fixed here | Both `migrate_v1_store_state` and direct v2 `PolicyBundleState` instantiation enforce identical revocation & timestamp grammar (`_reconcile.py:474-498`, `revocation.py:77-114`). |
| 4. Every path to the same invariant | fixed here | Both serialized dict paths and pre-built `PublicRevocationEntry`/`ExportedSkillRecord`/`PolicyBundleState` construction share uniform key, enum, opaque-ID, digest, and timestamp validation (`_schema.py` + `validate_policy_collections`). |
| 5. Concurrency, shutdown and cutoffs | holds | Pure stateless `O(N)` checks across bounded revocation/intent maps; `_schema.py` (`313L`), `revocation.py` (`499L`), and `_reconcile.py` (`498L`) remain `<= 500` lines (`313L`/`498L`/`482L` at `bd69c02b`). |
| 6. Authority, identity and scope | fixed here | Invalid `skill_id` keys (`"bad/skill"`) cannot spoof or poison `revoked_skill_ids` or `PublicSkillId` matching across migration or direct state construction. |
| 7. Fail closed at limits and on the unknown | fixed here | Non-canonical timestamps, invalid `skill_id`s, wrong tuple lengths/types, and corrupt pre-built `ExportedSkillRecord` entries all fail closed with `BrainError(ErrorCode.INVALID_INPUT)` rather than slipping through (`P1..P5`) or crashing with `AttributeError` (`P6`/`R26_C1`). |
| 8. What actually left, and to whom | holds | Corrupt v1 records cannot bypass v2 construction into external bundle manifests or revocation lists (`0` bytes emitted). |
| 9. The world outside the daemon | holds | Domain/schema boundary remains pure with zero host/network I/O. |
| 10. Evidence and oracles | fixed here | `PART 1A` `6/6` RED on `34c9d66f:src`, `PART 1B` `round23_cd.py` `RC=1` (`1 failed, 3 passed in 0.56s`), `PART 1C` `RC=0` (`4 passed in 0.68s`), and `4/4` strict single-site mutation kills (`R26_C1..C4`, `survived=[]`). |
| 11. The document agrees with itself | fixed here | `sp6-public-bundle-revocation.md` (`:106`), `sp6-handover-ledger.md` (`:55,56,59,95,282,289-308`), and `round26-fix-notes.md` document exact enforced invariants alongside historical `bd69c02b` and live `d1c61cdb` metrics. |

---

### Finding R26-P2-2: Shifted line citations across fix-notes and `sp6-handover-ledger.md`

#### 1. Invariant
Every source-line `#L...` / `:line` reference and file line count cited in review fix-notes and `sp6-handover-ledger.md` must match the committed `HEAD` contents (except clearly labeled historical pre-edit snapshot logs), so reviewers can jump straight to the referenced assertion or code guard without landing on unrelated lines.

#### 2. Sibling Sweep
Audited all citation links across [`2026-12-06-sp6-round23-fix-notes.md`](2026-12-06-sp6-round23-fix-notes.md), [`2026-12-06-sp6-round24-fix-notes.md`](2026-12-06-sp6-round24-fix-notes.md), [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md), and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) against `bd69c02bc6f372849469904701c56606ea459ea2`:
- [`2026-12-06-sp6-round23-fix-notes.md`](2026-12-06-sp6-round23-fix-notes.md) (`302L`): Fixed `:109` (`test_sp6_holdout_oracle.py#L89-L91,L144-L162` -> [`test_sp6_holdout_oracle.py#L89-L91,L141-L166,L206-L218`](../../tests/domain/test_sp6_holdout_oracle.py#L89-L91,L141-L166,L206-L218), covering both the `for m in ...` loop `L141-157`, `inv` `L158-166`, and `requests[5:]` `L206-218`), and resynced live `_schema.py` (`:39-41`), `revocation.py` (`#L78-L120,L274-L359,L433-L492`, `:118-120`, `:284`, `:306-313`, `:452-454`, `:455-462`), `_reconcile.py` (`#L22-L79,L216-L314,L338-L465`, `:57-101,264-278,309,355,376,464`), `exporter.py` (`#L461-L496`), and `test_sp6_review_round23_cd.py` (`:80-243`, `:155-173`, `:175-243`, `:246-328`, `:331-400`, `:402-500`) line ranges across `:142-146,161,172,174,189,191,204,207,222,233-237,248,253`. Verified `test_sp6_holdout_oracle.py:89-91` (`_parse_observation`) and `proposal_gen/oracle.py` (`488L`) ranges unchanged.
- [`2026-12-06-sp6-round24-fix-notes.md`](2026-12-06-sp6-round24-fix-notes.md) (`137L`): Updated live `_schema.py` (`#L39-L310`, `:50-88`, `:91-109`, `:112-131`, `:159-167`), `revocation.py` (`#L78-L116`, `:455-462`), `_reconcile.py` (`#L264-L278,L467-L499`), and `round23_cd.py` (`#L175-L243`, `#L212-L243`) ranges at `:20-24,40,82-84,92-94,101,108-109` (preserving historical `584b9143` receipts verbatim).
- [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) (`186L`): Updated `:106` to document non-canonical revocation timestamps, non-opaque `revoked_skill_ids` keys, pre-built `ExportedSkillRecord`/`PublicRevocationEntry` checks, and `PolicyBundleState.__post_init__`.
- [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) (`308L` at `HEAD`, `304L` at Commit R26-2): Fixed `c6` link at `:272` (`:267` in R26; [`oracle.py#L197-L206`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L199-L209) -> `#L199-L209`), live counts (`_reconcile.py` `498`, `_schema.py` `313`, `exporter.py` `499`, `revocation.py` `499`, `round23_cd.py` `500`, `round27_cd.py` `431`), Round-26 inventory (`97` total files incl. `25` fix-notes, clarifying Round-25 verified Commit R24-3 `34c9d66f`; superseded at `HEAD` by Round-29 `101` files), §5.2 Lens 3/10/11, and §6 primary/historical receipts (`308`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure documentation/reference sync; runtime crash semantics unchanged (`sp6-public-bundle-revocation.md:101-105`). |
| 2. Restore, rollback and migration rewind state | fixed here | `sp6-public-bundle-revocation.md:106` and `sp6-handover-ledger.md` Lens 3 align documented migration failure semantics with code. |
| 3. Old binaries, old data, version fences | fixed here | Documented canonical timestamp and opaque `skill_id` checks on both v1 migration and direct v2 state construction. |
| 4. Every path to the same invariant | fixed here | Swept ALL `#L...` / `:line` citations across `round23`, `round24`, `sp6-public-bundle-revocation.md`, and `sp6-handover-ledger.md`, not only the two reported lines. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Documentation update only; zero executable code paths modified. |
| 6. Authority, identity and scope | not applicable | Documentation update only; authorization boundaries unchanged (`c6` matrix slice corrected at `sp6-handover-ledger.md:272`). |
| 7. Fail closed at limits and on the unknown | not applicable | Documentation update only; fail-closed behavior documented in R26-P2-1. |
| 8. What actually left, and to whom | holds | Audited zero non-portable URI schemes, zero local drive/worktree paths, and 100% relative portable markdown links (`check_docs_portability.py`). |
| 9. The world outside the daemon | not applicable | Pure markdown documentation with zero I/O or external calls. |
| 10. Evidence and oracles | fixed here | Automated line-count, `git hash-object` blob SHA, `#L...` range, and 3-part format verification run across all SP6 docs after final edit. |
| 11. The document agrees with itself | fixed here | Fixes `round23-fix-notes.md:109`, `sp6-handover-ledger.md:272`, all shifted `_schema.py`/`revocation.py`/`_reconcile.py`/`exporter.py`/`round23_cd.py` references, and Commit R26-2 inventory totals (`97` files / `55` `.py`; `101` / `56` / `134` at `HEAD`). |

---

## Verification Receipts & Blob Provenance

- **Historical Tracked File Blob SHAs & Line Counts (Commit R26-1 `bd69c02b` + Docs before Commit R26-2 `e8e9ad60`, prior to Round-27 `06e1785a`):**
  - `src/superbrain/domain/improvement/public_bundle/_schema.py`: `313` lines (`c6fb0f804a2ca1aadc7fae3316db51c0aff5daa2`)
  - `src/superbrain/domain/improvement/public_bundle/revocation.py`: `498` lines (`f5b75fdfa8f11d515e3fd7c5ef9a33ab067619fc`)
  - `tests/domain/test_sp6_review_round23_cd.py`: `500` lines (`d5fa969c7d1fb0fb4a9be813ef5e5c05dbd73304`)
  - `docs/design/sp6-public-bundle-revocation.md`: `186` lines (`61deab7f788cb5caaee6bd40262ef44b51d7efd0`)
  - `docs/design/sp6-handover-ledger.md`: `304` lines (`f76a48157f7636d2dc4a25442bb6c97ce9054e39`)
  - `docs/reviews/2026-12-06-sp6-round23-fix-notes.md`: `302` lines (`a15c6a888ced7b2561b240efc74893d784349f77`)
  - `docs/reviews/2026-12-06-sp6-round24-fix-notes.md`: `137` lines (`c0b16a9dc977c559d2347c04f87b336bc8cc1833`)
- **Commit R26-1 4-Gate Check (`bd69c02bc6f372849469904701c56606ea459ea2`; `c1-r26-gates.txt`):**
  - `SP6_PY_COUNT: 55`, `OVER500: []`, `tests/domain/__init__.py exists: False`, `FORBIDDEN_DIFF: ''`
  - `ruff check` (`55` `.py` files): `RC: 0` (`All checks passed!`)
  - `lint-imports`: `RC: 0` (`Analyzed 215 files, 1347 dependencies`, `Contracts: 2 kept, 0 broken`)
  - `mypy` (`34` SP6 source files): `RC: 0` (`Success: no issues found in 34 source files`)
  - `pytest -q` (`tests/architecture/test_imports.py` + `21` `test_sp6_*.py` files): `RC: 0` (`130 passed, 11 warnings in 18.58s`; `0` SP6 warnings)
- **Round-26 Behavioral RED & Strict Single-Site Mutation Receipts (`mutation-receipts-r26.txt`):**
  - `PART 1A` (`34c9d66f:src`): `RC_BEHAVIORAL_RED: 1`, `BEHAVIORAL_RED_COUNT=6/6` (`P1_bad_skill_id_v1`, `P2_bad_skill_rev_ts_v1`, `P3_bad_pub_rev_ts_v1`, `P4_direct_pol_bad_skill_id`, `P5_direct_pol_bad_rev_ts` -> `RED(accepted: ...)` / `P6_prebuilt_bad_exported_skill_v1` -> `RED(non_brain_error:AttributeError: 'str' object has no attribute 'bundle_path')`)
  - `PART 1B` (`34c9d66f:src` on `test_sp6_review_round23_cd.py`): `RC: 1` (`1 failed, 3 passed in 0.56s` at line `241`)
  - `PART 1C` (`bd69c02b:src` on `test_sp6_review_round23_cd.py`): `RC: 0` (`4 passed in 0.68s`)
  - `PART 2` (`4/4` strict single-site mutations on `bd69c02b:src`, `cnt == 1`, `killed=4/4 survived=[]`):
    - `R26_C1` (`_schema.py` pre-built `ExportedSkillRecord` guard removed): `RC: 1` (`AttributeError` at `_reconcile.py:119`, `1 failed, 3 passed in 0.82s`)
    - `R26_C2` (`revocation.py` `require_opaque_id(sid)` -> `pass`): `RC: 1` (`Failed: DID NOT RAISE BrainError`, `1 failed, 3 passed in 0.50s`)
    - `R26_C3` (`revocation.py` `_chk_rev_map` `require_canonical_timestamp(rv[1])` -> `pass`): `RC: 1` (`Failed: DID NOT RAISE BrainError`, `1 failed, 3 passed in 0.47s`)
    - `R26_C4` (`_schema.py` `_rev_entry` `require_canonical_timestamp` removed): `RC: 1` (`Failed: DID NOT RAISE BrainError`, `1 failed, 3 passed in 0.49s`)
