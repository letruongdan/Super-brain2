# SP6 Public Skill Bundle & Revocation Oracle (Stream C Design Spec)

**Status:** Stream C design & executable oracle specification (SP6 parallel prep, standalone mock/oracle)  
**`spec_path`:** `docs/superpowers/specs/2026-10-30-super-brain2-system-design.md`  
**`spec_sha256`:** `46DC446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344`  
**`base_commit`:** `ea38307d415a539d7c2194e62f6ecb25585cb760`  
**Spec Sections:** §§5.3–5.8, 8.6–8.9, 11.3, 14.2, 18 (`O1`, `O6`), 19 (`SP6`), 20#104, 21 (`R17-13`, `R18-08`, `R20-07`)  
**Plan Source:** `docs/superpowers/plans/2026-12-06-sp6-parallel-work.md` (§C)

---

## 1. Scope, Boundaries & Ownership

This oracle defines the fail-closed export staging, content filtering, `skill_publish` approval binding, durable export-intent state machine, and revocation ledger semantics for Super-brain2 **public** skill bundles (scope `owner` -> public destination such as GitHub).

- **Layering (`tests/architecture/test_imports.py`):**
  - Domain package [`src/superbrain/domain/improvement/public_bundle/`](../../src/superbrain/domain/improvement/public_bundle/__init__.py) imports only `core` (`superbrain.core.*`) and standard library modules; zero imports from `application`, `storage`, `composition`, `cli_api`, or `cli`.
  - Application service [`src/superbrain/application/sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py) wires SP1's [`PrivacyFilter`](../../src/superbrain/application/privacy.py) into the domain `PublicFilterFn` protocol and exposes typed frozen dataclasses with canonical `.to_json()` (`superbrain.core.canonical.canonical_json`).
  - No `src/superbrain/cli/` commands are added or modified before owner CLI review.
- **SP5 Adapter Compatibility:** Accepts `Sp5InventoryRecord` inputs from future SP5 local-skill / catalog imports via fail-closed `to_distribution_entry()`, while standalone JSON fixtures supply deterministic per-resource provenance and rights data in parallel before SP5 lands.

---

## 2. Synthetic Manifest Specification & Stable Public Identifier

### 2.1 Public Identifier (`PublicSkillId`)

- Format: `<public_name>@<bundle_digest>`
  - `public_name`: validated public slug (`^[a-z0-9][a-z0-9-]{0,63}$`), never derived from internal `skill_id`.
  - `bundle_digest`: `sha256:<hex>` computed via `canonical_json` over:
    `{"format": "superbrain-public-skill-v1", "public_name": ..., "resources": [{"path", "sha256", "size_bytes", "license_spdx"}]}` sorted by `path`, using **strictly filtered export bytes** (never raw/internal bytes).
- **Zero-Internal-Ref Rule:** `PublicSkillId`, `PublicManifestSkillEntry`, `PublicRevocationEntry`, `PublicBundleManifest`, `PublicBundleFile`, and `PublicBundleArchive` contain **no** `skill_id`, `revision_epoch`, `revision`, `owner_id`, `repo_id`, `checkout_id`, `task_id`, `episode_id`, `evidence`, `handoff_id`, `session_id`, `lineage`, `store_id`, `sp5_inventory_ref`, or local filesystem paths.
- Changing any exported byte (even metadata/line-ending or license attribution text if reflected in bytes) yields a strictly distinct `bundle_digest`, enabling exact per-artifact revocation even if `public_name` stays unchanged across revisions.

### 2.2 Synthetic Manifest (`superbrain-public-bundle-manifest-v1`)

Canonical JSON payload validated with `validate_json(..., reject_floats=True)` and pinned by `manifest_digest()`:

| Field | Type / Format | Invariant |
| --- | --- | --- |
| `manifest_version` | `"superbrain-public-bundle-manifest-v1"` | Rejects unknown versions (`UNSUPPORTED_VERSION`). |
| `bundle_sequence` | Positive `int` (`>= 1`) | Strictly monotonic with `PolicyBundleState.next_bundle_sequence` and `LockHwmState.export_sequence_hwm`. |
| `published_at` | Canonical UTC ISO-8601 (`Z`, 6 fractional digits) | Validated via `require_canonical_timestamp`. |
| `target_destination` | Non-traversal slug/host path (`github.com/org/repo`) | Must match `SkillPublishApproval.target_destination` (`APPROVAL_DESTINATION_MISMATCH`). |
| `bundle_license` | Valid SPDX / owner identifier (e.g., `Apache-2.0`) | Requires `O1DecisionStatus != UNRESOLVED` before staging/publishing. |
| `skills` | Sorted list by `(public_name, bundle_digest)` | Unique `public_name` per manifest; `1..256` entries; each embeds `resources` sorted by `bundle_path`. |
| `revocations` | Sorted list by `(public_id.public_name, bundle_digest)` | Derived fail-closed from ALL `ExportIntentRecord` rows (`exported` **and** `maybe_exported`) plus reconciled public IDs. |

`PublicBundleArchive` (`superbrain-public-bundle-archive-v1`) wraps `manifest_digest`, `manifest`, and sorted `files` (`bundle_path`, `sha256`, `size_bytes`, `encoding`, `content`). `skill_publish` binds `ApprovalMessage.subject_id` via `skill_publish_subject_id(...)` to `(target_destination, manifest_digest, sorted source SkillRef[], sorted filtered ResourceDigest[])` with `ApprovalAction.SKILL_PUBLISH`, `RiskLevel.HIGH`, `RecoveryScope.NONE`, signer channels (`passkey_uv`, `ssh_sk_verified`, `ssh_sk`, `ssh_key`, `terminal`), and `trust_generation` + `risk_policy_version` match.

---

## 3. Synthetic Resource Set & Source / Distribution-Rights Matrix

Representative resources defined in [`tests/fixtures/sp6/public_bundle/manifest_and_rights_cases.json`](../../tests/fixtures/sp6/public_bundle/manifest_and_rights_cases.json):

| Resource Path | Fixture Role | Origin | Provenance Verified | Rights Status | License SPDX | Redist. Permitted | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `SKILL.md` (`clean-guide`) | Owner-authored public skill markdown | `owner_authored` | `True` | `verified` | `Apache-2.0` | `True` | **Eligible** |
| `guides/checklist.md` | Third-party catalog reference doc (MIT) | `third_party_catalog` | `True` | `verified` | `MIT` | `True` | **Eligible** |
| `notes/sp5-local.md` | SP5 inventory verified import (`Sp5InventoryRecord`) | `local_import` | `True` | `verified` | `BSD-3-Clause` | `True` | **Eligible** |
| `notes/sp5-unverified.md` | SP5 import before license audit (`O6`) | `unknown` (mapped) | `False` | `unverified` | `MIT` | `False` | **Reject** (`PROVENANCE_UNKNOWN` / `RIGHTS_UNVERIFIED`) |
| `vendor/unknown-snippet.md` | Unknown provenance snippet | `unknown` | `False` | `unverified` | `null` | `False` | **Reject** (`PROVENANCE_UNKNOWN`) |
| `vendor/missing-rights.md` | Missing from rights matrix | — | — | — | — | — | **Reject** (`RIGHTS_UNVERIFIED`) |
| `vendor/no-redistrib.md` | Verified provenance, `DISALLOWED` redistribution | `third_party_catalog` | `True` | `disallowed` | `MIT` | `False` | **Reject** (`RIGHTS_DISALLOWED`) |
| `vendor/copyleft.md` | Incompatible license (`GPL-3.0-only` vs bundle `Apache-2.0`) | `third_party_catalog` | `True` | `verified` | `GPL-3.0-only` | `True` | **Reject** (`LICENSE_INCOMPATIBLE`) |
| `scripts/helper.sh` (`revoked-src`) | Revoked source skill (`SkillLifecycleState.REVOKED` / policy revocation) | `owner_authored` | `True` | `verified` | `Apache-2.0` | `True` | **Reject** (`SKILL_REVOKED`) |
| `lib/shared.py` (`quarantined-blob`) | Component resource digest quarantined in policy store | `owner_authored` | `True` | `verified` | `Apache-2.0` | `True` | **Reject** (`RESOURCE_QUARANTINED`) |
| `notes/private-repo.md` (`no-egress`) | Lineage references repo with `provider_egress=false` | `owner_authored` | `True` | `verified` | `Apache-2.0` | `True` | **Reject** (`EGRESS_DISALLOWED`) |
| `notes/leak-ref.md` (`internal-leak`) | Content embeds internal `skill_id`, `/Users/...`, or `<private>` | `owner_authored` | `True` | `verified` | `Apache-2.0` | `True` | **Reject** (`PRIVACY_FILTER_REJECTED` / `INTERNAL_REF_LEAK`) |

---

## 4. Fail-Closed Verification Rules & Positive / Negative Test Twins

Every negative check pairs with a minimal positive twin differing only on the condition under test:

| Twin Pair | Negative Case (Fail-Closed Verdict) | Positive Twin | Enforced Function |
| --- | --- | --- | --- |
| `T-SCOPE` | `scope="project"` or foreign `owner_id` -> `INVALID_SCOPE` | `scope="owner"`, matching `owner_id` -> staged | `_verify_candidate_eligibility` |
| `T-O1` | `O1DecisionStatus.UNRESOLVED` -> `O1_LICENSE_UNRESOLVED` | `FIXTURE_PROVISIONAL` (`Apache-2.0`) -> staged | `_require_export_ready` |
| `T-PROV` | Missing rights entry -> `RIGHTS_UNVERIFIED`; `UNKNOWN` -> `PROVENANCE_UNKNOWN`; `DISALLOWED` -> `RIGHTS_DISALLOWED`; `GPL-3.0-only` -> `LICENSE_INCOMPATIBLE` | Verified `MIT` / `Apache-2.0` + `Sp5InventoryRecord(verified=True)` -> staged | `_verify_resource_rights` |
| `T-STATE` | `REVOKED` -> `SKILL_REVOKED`; `QUARANTINED` -> `SKILL_QUARANTINED`; component blob quarantined -> `RESOURCE_QUARANTINED` | `ACTIVE` + unquarantined source & component digests -> staged | `is_skill_or_resource_blocked` |
| `T-EGRESS` | Empty lineage / `unknown_source` -> `LINEAGE_UNKNOWN`; `provider_egress=false` or `public_export_allowed=false` -> `EGRESS_DISALLOWED` | Lineage bound to owner repos with both egress flags `True` -> staged | `_verify_candidate_lineage_egress` |
| `T-LEAK` | Secret token, `<private>`, `/Users/...`, `task_id=`, `skill_id` -> `PRIVACY_FILTER_REJECTED` / `INTERNAL_REF_LEAK` | Clean public markdown/code + `scan_for_internal_leaks == ()` -> staged | `make_privacy_public_filter`, `scan_for_internal_leaks` |
| `T-POST-SIGN` | Resource byte or `main_store` blob modified after signing -> `RESOURCE_CHANGED_AFTER_APPROVAL` | Exact staged bytes + `manifest_digest` match approval -> published | `verify_pre_publish` |
| `T-APPROVAL` | Wrong channel (`terminal`), expired TTL, wrong `trust_generation`, wrong `risk_policy_version`, wrong destination -> respective `APPROVAL_*` reject | Fresh `passkey_uv` / `ssh_sk_verified` `HIGH` approval -> published | `_verify_approval_binding` |
| `T-STALE-REV` | Skill revoked AFTER next manifest was signed -> `REVOCATION_LIST_STALE` until rebuilt & re-approved | Manifest rebuilt with updated `revocations` and newly signed -> published | `verify_pre_publish` |

---

## 5. Export & Revocation Crash / Restore State Table (Case 104 & Process-Death / Power-Loss Model)

### 5.1 Failure-Mode Model

- **Process death (`SIGKILL` / daemon crash):** Any state written synchronously with `fsync` to the SQLite WAL / policy store before the bundle leaves the daemon remains durable across restart. Because `commit_export_intent` writes `status="maybe_exported"`, advances `next_bundle_sequence`, burns the approval `nonce`, and updates `writer.lock` `export_sequence_hwm` **before** `emit_fn` transmits a single byte externally, a crash immediately after `emit_fn` and before `record_export_completed` leaves the bundle's `PublicSkillId`s durably tracked in `maybe_exported`.
- **Power loss / stale snapshot restore (main store or policy store):** Policy export history lives in the **policy store**, independent of `brain.db` (**main store**). `writer.lock` holds monotonic HWMs (`trust_generation_hwm`, `export_sequence_hwm`, `reconciliation_required`). Any policy-store restore that regresses `export_intents`, misses `live_policy` records, or finds `lock.export_sequence_hwm > backup_max_seq` sets `reconciliation_required = True` persistently across repeated restores until the owner executes `policy_change`-approved `reconcile_policy_exports`.

### 5.2 Case 104 State Transition Table

| ID | Pre-State | Operation / Fault | Post-State (`policy` + `lock` + `main_store`) | Next Export & Manifest Effect |
| --- | --- | --- | --- | --- |
| `104-INTENT` | Normal ready (`seq=1`, `trust_gen=1`) | `commit_export_intent` -> `emit_fn` delivers archive -> **process crash before `record_export_completed`** | `intent.status == MAYBE_EXPORTED`; `next_bundle_sequence == 2`; `export_sequence_hwm == 1`; `nonce` burned | All `PublicSkillId`s in crashed intent stay known; if owner revokes `skill_id` or withdraws intent, `compute_required_revocations` emits `MAYBE_EXPORTED_WITHDRAWN` / `SOURCE_QUARANTINED` / `COMPONENT_RESOURCE_QUARANTINED` on all future manifests. Replay of `record_export_completed` only promotes explicitly when transmission is confirmed. |
| `104-MAIN-RESTORE` | Main backup taken (`epoch=1`); export `seq=1` emits skill `R` (`EXPORTED`); `R` quarantined & revoked (`quarantined_digests`, `revoked_skill_refs`) | **Restore `main_store` from pre-quarantine backup** (`restore_epoch -> 2`) | `main_store` sees backup `R` as `ACTIVE` again, **but `policy` still holds quarantine/revocation + `export_intents[seq=1]`** | Re-export of backup `R` is rejected (`SKILL_REVOKED` / `SKILL_QUARANTINED`); next manifest (`seq=2`) STILL lists `R`'s exported `PublicSkillId` in `revocations`. |
| `104-COMP-QUAR` | Multi-skill exports using shared component blob `B` (`source_digest`, `filtered_digest` indexed in `ResourceExportMapping`); main store restored to pre-quarantine snapshot | **Quarantine component blob `B`** (`quarantine_digest`), then restore main store (`epoch -> 2`) | `policy.quarantined_digests` retains `B`; `find_affected_public_ids_for_resource(policy, B)` maps `B` to every affected `PublicSkillId` | Every exported `PublicSkillId` containing `B` (as raw CAS blob or filtered output) appears in `revocations` with `COMPONENT_RESOURCE_QUARANTINED`; new candidates sharing `B` fail staging (`RESOURCE_QUARANTINED`). |
| `104-POLICY-LOSS` | `policy` exported `seq=1` (`export_sequence_hwm=1`); backup taken before `seq=1` | **Restore `policy_store` from backup losing `seq=1`**; optionally restore again repeatedly | `trust_generation` advances monotonically (`max(...) + 1`); `reconciliation_required=True` latched in both `policy` & `lock` (survives repeated restores); `next_bundle_sequence >= hwm + 1` | Next `stage_public_bundle` and `verify_pre_publish` **fail closed** (`RECONCILIATION_REQUIRED`). Pre-restore approvals fail (`APPROVAL_TRUST_GENERATION_MISMATCH`). |
| `104-RECONCILE` | `reconciliation_required=True` (`trust_gen=2`, `hwm=1`) | Owner inspects published registry manifests and submits `ApprovalAction.POLICY_CHANGE` (`HIGH`) bound to `reconcile_subject_id` -> `reconcile_policy_exports` (with optional `known_candidates` matching in `reconcile_public_bundle_history`) | `export_intents` backfilled for observed manifests (and `SkillRef`/resource links restored where matching); prior revocations + `additional_revoked_public_ids` recorded; `reconciliation_required=False`; `next_bundle_sequence = 2` | Next export (`seq=2`) unblocks and includes all reconciled revocations in its manifest. |
| `104-POST-SIGN-REV` | Manifest `seq=2` staged & signed by owner **before** skill `R` is revoked | **Revoke `R` (or quarantine component of `R`) after signing manifest `seq=2`**, then call `verify_pre_publish` | Policy holds new revocation/quarantine while signed `staged.manifest.revocations` is stale | `verify_pre_publish` fails closed with `REVOCATION_LIST_STALE` (or `SKILL_REVOKED` / `RESOURCE_QUARANTINED` if `R` is inside the bundle); publish stays blocked until rebuilt and re-signed with fresh revocations. |

---

## 6. Typed Application Layer DTOs (`src/superbrain/application/sp6_public_bundle.py`)

All application entry points return frozen dataclasses inheriting `_JsonDto` (`to_dict()`, `to_json() -> canonical_json(...)`):
- `ResourceRightsMatrixReport` (`build_rights_matrix`): merges standalone rights entries and `Sp5InventoryRecord` entries with pinned spec metadata.
- `PublicBundleReadinessReport` (`inspect_public_bundle_readiness`): read-only preflight check over candidate skills, pending `maybe_exported` count, O1 status, `real_api_prerequisites`, and `open_policy_decisions`.
- `PublicBundleOperationResult` (`stage_public_bundle_for_approval`, `publish_public_bundle_checked`, `reconcile_public_bundle_history`): typed outcome (`staged` / `published` / `maybe_exported_after_crash` / `reconciled` / `rejected`) with canonical manifest/archive digests, `leak_scan_passed`, `reconciliation_required`, and `open_policy_decisions`.
- `RevocationLedgerReport` (`query_revocation_ledger`): complete active revocation list, durable export records, and per-resource-digest-to-`PublicSkillId` index.

---

## 7. Real-API Prerequisites & Open Policy Decisions

### 7.1 Real-API Prerequisites (Before Wiring Production GitHub Export / Live SP5 & Policy DB)

1. **Pinned source refs & policy flags from SP3/SP4/SP5:** Every exported candidate must supply server-authoritative `SkillRef(skill_id, revision_epoch, revision, digest)` and read live `RepoExportPolicy` (`provider_egress`, `public_export_allowed`) from policy store.
2. **Verified provenance & rights matrix (SP5 + owner audit):** All resources—especially ~70 local skills covered by `O6`—must carry verified provenance and license records before export; `unknown` or `unverified` must remain blocked.
3. **Policy-store schema & lock integration:** Production SQLite policy store must persist `export_intents`, `ResourceExportMapping` (component digest index), revocation tables, and `writer.lock` HWMs (`trust_generation_hwm`, `export_sequence_hwm`, `reconciliation_required`), plus a signed `policy_change` reconciliation CLI/daemon flow.
4. **Resolved O1 license decision:** Owner must finalize project & public skill bundle SPDX license before replacing `FIXTURE_PROVISIONAL`.

### 7.2 Open Policy Decisions Tracked in Code & Fixtures

| Decision ID | Status | Blocking Real API? | Summary & Fixture Handling |
| --- | --- | --- | --- |
| `O1` | `open_before_first_github_public_release` | Yes | Fixtures test both `UNRESOLVED` (blocked) and `FIXTURE_PROVISIONAL` (`Apache-2.0`) positive/negative twins. |
| `O6` | `open_until_sp5_local_skill_import` | Yes | Tested via `Sp5InventoryRecord`: unverified local import fails closed; verified SPDX local import succeeds. |
| `SP6-PUBLIC-EGRESS-FLAG` | `provisional_fail_closed` | No (confirm) | Requires BOTH `provider_egress=True` (§14.2) and `public_export_allowed=True`; owner decides whether a 6th repo flag is surfaced separately. |
| `SP6-REVOCATION-GRANULARITY` | `provisional_dual_key` | No (confirm) | Supports revoking by `skill_id`, immutable `SkillRef`, component digest, or reconciled `PublicSkillId`; owner confirms CLI default. |
| `SP6-BUNDLE-WIRE-PACKAGING` | `provisional_canonical_json_archive` | No (packaging) | Domain oracle emits deterministic `PublicBundleArchive` JSON (`sha256` pinned); release transport can wrap `.tar.gz` + detached signature over identical filtered bytes. |

---

## 8. 11-Lens Self-Check Table

Checked across [`models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py), [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py), [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py), [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py), fixtures, and oracle tests:

| # | Lens | Status | Verification / Reasoning |
| --- | --- | --- | --- |
| 1 | **Boundary & Ownership** | `holds` | `domain` imports only `core`; `application` wires `PrivacyFilter` and outputs canonical frozen DTOs; `src/superbrain/cli/` untouched; `improvement/__init__.py` matches byte-exact spec comment. |
| 2 | **Identity & Pinning** | `holds` | `PublicSkillId` pins `public_name` + filtered-bytes digest (`no skill_id`, `no revision_epoch`). `skill_publish` binds full `SkillRef`, `manifest_digest`, `target_destination`, `trust_generation`, `risk_policy_version`, and filtered `ResourceDigest`s. Fixtures & docs pin `spec_path`, `spec_sha256`, `base_commit`. |
| 3 | **State Monotonicity & Epoch/Generation** | `holds` | `bundle_sequence`, `lock.export_sequence_hwm`, `trust_generation` (on policy restore), and `restore_epoch` (on main-store restore) advance monotonically; `reconciliation_required` latches persistently across repeated restores until owner `policy_change` reconciliation. |
| 4 | **Crash & Partial-Write Safety** | `holds` | `commit_export_intent` durably writes `MAYBE_EXPORTED` and consumes the approval `nonce` **before** `emit_fn` transmits bundle bytes; crash before `record_export_completed` keeps `PublicSkillId`s in all future revocation calculations. |
| 5 | **Fail-Closed Defaults** | `holds` | Unknown provenance, missing rights row, unverified SP5 record, unresolved `O1`, missing repo policy, disallowed egress, stale revocation list, post-sign byte change, and `reconciliation_required` all raise explicit `RejectCode` errors—never default-allow. |
| 6 | **Information Leakage & Privacy** | `holds` | `PrivacyFilter` rejects `<private>`/secret redactions; `scan_for_internal_leaks` recursively inspects `str`/`bytes`/`list`/`tuple`/`Mapping` (keys & values) in archive manifest, paths, and files for forbidden keys, internal tokens (`skill_id`, `owner_id`, `repo_id`, `evidence`, `task_id`, `checkout_id`), secrets, and absolute host paths. |
| 7 | **Canonicalization & Digest Stability** | `holds` | Manifest, `PublicSkillId`, `skill_publish_subject_id`, `reconcile_subject_id`, and `PublicBundleArchive` serialize via `superbrain.core.canonical.canonical_json` + sorted keys/sequences and reject floats (`validate_json(..., reject_floats=True)`). |
| 8 | **Concurrency, Locking & Idempotency** | `holds` | `commit_export_intent` rejects duplicate `export_id` (`IDEMPOTENCY_CONFLICT`) and burned nonces (`APPROVAL_INVALID`); `record_export_completed` is idempotent once `EXPORTED`; HWM lock state enforces sequence and generation monotonicity. |
| 9 | **Contract Symmetry & Sibling Coverage** | `holds` | Staging and pre-publish both run `_require_export_ready`, `_verify_candidate_eligibility`, `compute_required_revocations`, and `scan_for_internal_leaks`; both `source_resource_digest` and `filtered_digest` are indexed in `ResourceExportMapping` and scanned by `find_affected_public_ids_for_resource` / `_select_revocation_for_skill`. |
| 10 | **Input Validation & Type Hygiene** | `holds` | Strict runtime guards (`require_public_slug`, `require_destination`, `normalize_bundle_rel_path`, `require_sha256_digest`, `require_canonical_timestamp`, `type(b) is bytes`) and strict `mypy` (`0` errors) + `ruff` (`0` errors, no `BLE`/`S110`/`S112`). |
| 11 | **Test Oracle & Twin Completeness** | `holds` | Positive/negative twin matrix in [`tests/domain/test_sp6_public_bundle_oracle.py`](../../tests/domain/test_sp6_public_bundle_oracle.py) backed by pinned JSON fixtures exercises every eligibility failure, leak class, post-approval tamper, and all Case 104 crash/restore/reconciliation/stale-revocation scenarios through the real `PrivacyFilter`. |
