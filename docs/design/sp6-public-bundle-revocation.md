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
  - Domain package [`src/superbrain/domain/improvement/public_bundle/`](../../src/superbrain/domain/improvement/public_bundle/__init__.py) (`__init__.py`, `models.py`, `revocation.py`, `_reconcile.py`, `exporter.py`, `_leak_scan.py`) imports only `core` (`superbrain.core.*`) and standard library modules; zero imports from `application`, `storage`, `composition`, `cli_api`, or `cli`.
  - Application service [`src/superbrain/application/sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py) (with helpers in [`_sp6_bundle_helpers.py`](../../src/superbrain/application/_sp6_bundle_helpers.py) and [`_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py)) wires SP1's [`PrivacyFilter`](../../src/superbrain/application/privacy.py) into the domain `PublicFilterFn` protocol and exposes typed frozen dataclasses with canonical `.to_json() -> str` and `.to_json_bytes() -> bytes` (`superbrain.core.canonical.canonical_json`).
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
| `manifest_version` | `"superbrain-public-bundle-manifest-v1"` | Rejects unknown versions (`BrainError(ErrorCode.UNSUPPORTED_VERSION)`, preserved with `reject_code=None` in `_run_checked`). |
| `bundle_sequence` | Positive `int` (`>= 1`) | Strictly monotonic with `PolicyBundleState.next_bundle_sequence` and `LockHwmState.export_sequence_hwm`. |
| `published_at` | Canonical UTC ISO-8601 (`Z`, 6 fractional digits) | Validated via `require_canonical_timestamp`. |
| `target_destination` | Non-traversal slug/host path (`github.com/org/repo`) | Must match `SkillPublishApproval.target_destination` (`APPROVAL_DESTINATION_MISMATCH`). |
| `bundle_license` | Valid SPDX / owner identifier (e.g., `Apache-2.0`) | Requires `O1DecisionStatus != UNRESOLVED` before staging/publishing. |
| `skills` | Sorted list by `(public_name, bundle_digest)` | Unique `public_name` per manifest; `1..256` entries; each embeds `resources` sorted by `bundle_path`. |
| `revocations` | Sorted list by `(public_id.public_name, bundle_digest)` | Derived fail-closed from ALL `ExportIntentRecord` rows (`exported` **and** `maybe_exported`) plus reconciled public IDs; both staging and `verify_pre_publish` check `SKILL_REVOKED` ahead of `REVOCATION_LIST_STALE` so any staged candidate whose computed `PublicSkillId` is revoked rejects with `RejectCode.SKILL_REVOKED` (while unrelated newer revocations reject with `RejectCode.REVOCATION_LIST_STALE`). |

`PublicBundleArchive` (`superbrain-public-bundle-archive-v1`) wraps `manifest_digest`, `manifest`, and sorted `files` (`bundle_path`, `sha256`, `size_bytes`, `encoding`, `content`). `skill_publish` binds `ApprovalMessage.subject_id` via `skill_publish_subject_id(...)` to `(target_destination, manifest_digest, sorted source SkillRef[], sorted filtered ResourceDigest[])` with `ApprovalAction.SKILL_PUBLISH`, `RiskLevel.HIGH`, `RecoveryScope.NONE`, empty `target_files`, `SIGNER_CHANNELS` (`passkey_uv`, `ssh_sk_verified`, `ssh_sk`, `ssh_key` — never `terminal`, which is `CONFIRM_ONLY` and rejected as `APPROVAL_CHANNEL_DISALLOWED`), and `trust_generation` + `risk_policy_version` match. All staged/published skill resources MUST be inspectable UTF-8 text: non-UTF-8/binary resource bytes fail closed with `PRIVACY_FILTER_REJECTED` across `make_privacy_public_filter`, `default_public_filter`, `_stage_one_candidate`, and `verify_pre_publish`.

- **Path & Metadata Privacy Boundary (SP1 D6):** [`make_privacy_public_filter`](../../src/superbrain/application/_sp6_bundle_privacy.py) and [`assert_archive_privacy_clean`](../../src/superbrain/application/_sp6_bundle_privacy.py) enforce the shared SP1 `PrivacyFilter` (D6) rule uniformly across `rel_path`, `target_destination`, full `skills/<public_name>/<rel_path>`, stripped `rel_path`, file contents, and complete outbound manifest/resource/revocation records, while [`scan_for_internal_leaks`](../../src/superbrain/domain/improvement/public_bundle/_leak_scan.py) gates `_PRIVATE_TAG_RE`, split secret regexes (`_SECRET_FIXED_RE`, `_SECRET_AUTH_RE`, `_SECRET_KV_RE`), `_BLOCKED_SECRET_FILENAME_RE`, `_ABS_PATH_RE`, `_INTERNAL_REF_MARKER_RE`, and `_INTERNAL_STORE_MARKER_RE` behind Unicode-safe (`\u0130`/`\u0131`/`\u017f`/`\u212a`) C-level literal prefilters alongside linear `_has_jwt_token` and `_has_url_userinfo` so outbound `<= 1 MiB` blob scans never backtrack and finish cleanly in milliseconds. Within `_sp6_bundle_privacy.py`, non-entropy SP1 rules (`github_pat_`, `gh*_`, `sk-`, `AKIA`, `ASIA`, `xox*-`, `AIza`, `eyJ` via linear `_build_eyj_spans` / `_has_sp1_eyj`, `_AUTH_HEADER`, `_AUTH_SCHEME`, `_KEY_VALUE_SECRET` dispatched directly via SP1 Unicode `(?i)` regexes without `.lower()` drift, URL userinfo, `<private>`, PEM headers, and `blocked_path_patterns`) execute in linear `O(N)` time via cursor-advancing lazy trigger extraction (`_iter_trigger_snippets` advancing `cursor = pos + 1` so compound keywords never shadow suffix triggers on segment boundaries) and normalized `/./` segment matching (`_match_blocked_linear` on `norm_segs`, requiring `seg_i < n` for trailing `/*`, unlimited `is_final_end` dot-peels, zero fail-open caps, fail-closed exotic globs above `128` segs / `4096` chars, and `raw_segs`-only trigger extraction preserving `/./`-split tokens without synthesizing filename dots). Whenever any payload contains `"eyJ"` (`_contains_eyj`), `_apply_strict` verifies `project_manual_submission` on the unmutated value first (when `manual_submission=False`), walks containers recursively via `_mask_eyj_tree`—checking `_pr.MAX_DEPTH`, `_pr.MAX_ARRAY_ITEMS`, `_pr.MAX_OBJECT_KEYS`, UTF-8 `MAX_TEXT_BYTES`, `_Run._sensitive_key`, `structural_id_fields` exemptions, linear `_has_sp1_eyj`, unmutated SP1 `blocked_path_patterns`, and unmutated `_Run._entropy`—and replaces `"eyJ"` -> `"eyK"` in-place under `replace(policy, blocked_path_patterns=(), sensitive_keys=frozenset(), entropy_min_length=4096, entropy_min_bits=8.0, manual_submission=True)` (plus `run._measure(payload, 1)` exact SP1 `_input_bytes` accounting, per-entry `{mk: mv}` isolation, and `_json_bytes_within_cap(..., MAX_TOTAL_BYTES)` for colliding keys) so exact SP1 input-budget / `canonical_json` byte bounds and container projection match SP1 without triggering `fast.eyj` backtracking; similarly, collapsed-path `<private>` / PEM structural checks (`"<" in joined or "-----BEGIN " in joined`) run under `replace(path_policy, blocked_path_patterns=())` so pattern rules apply solely to unmutated segments. Full SP1 policy applies to each `/` segment and extension-stripped segment variants. Unpaired UTF-8 surrogates and non-JSON values fail closed across domain models, `default_public_filter`, `validate_json`-backed digests/archives (across all 4 SP6 streams), staging/readiness, and `_run_checked` error DTOs. Known D6 boundary: prefixless high-entropy secrets manually fragmented across `/` into sub-threshold chunks (or diluted with low-entropy decoy segments) fall outside automated D6 detection and are mitigated by owner-signed `HIGH`-risk `skill_publish` manifest review.

---

## 3. Synthetic Resource Set & Source / Distribution-Rights Matrix

Representative resources defined in [`tests/fixtures/sp6/public_bundle/manifest_and_rights_cases.json`](../../tests/fixtures/sp6/public_bundle/manifest_and_rights_cases.json):

| Resource Path | Fixture Role | Origin | Provenance Verified | Rights Status | License SPDX | Redist. Permitted | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `SKILL.md` (`clean-guide`) | Owner-authored public skill markdown | `owner_authored` | `True` | `verified` | `Apache-2.0` | `True` | **Eligible** |
| `guides/checklist.md` | Third-party catalog reference doc (MIT) | `third_party_catalog` | `True` | `verified` | `MIT` | `True` | **Eligible** |
| `notes/sp5-local.md` | SP5 inventory verified import (`Sp5InventoryRecord`) | `local_import` | `True` | `verified` | `BSD-3-Clause` | `True` | **Eligible** |
| `notes/sp5-unverified.md` | SP5 import before origin/license audit (`O6`) | `unknown` (mapped) | `False` | `unverified` | `MIT` | `False` | **Reject** (`PROVENANCE_UNKNOWN`) |
| `notes/sp5-unverified-license.md` | SP5 import with `origin_verified=True`, `license_verified=False` (`O6`) | `local_import` | `True` | `unverified` | `MIT` | `True` | **Reject** (`RIGHTS_UNVERIFIED`) |
| `assets/blob.bin` (`non-utf8`) | Non-UTF-8 `b"\xff\xfe..."` + high-entropy suffix bypass attempt | `owner_authored` | `True` | `verified` | `Apache-2.0` | `True` | **Reject** (`PRIVACY_FILTER_REJECTED`) |
| `notes/high-entropy.md` | High-entropy secret-like UTF-8 string caught by `PrivacyFilter` | `owner_authored` | `True` | `verified` | `Apache-2.0` | `True` | **Reject** (`PRIVACY_FILTER_REJECTED`) |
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
| `T-LEAK` | Non-UTF-8 `b"\xff..."` binary, high-entropy token, `<private>`, `/Users/...`, `task_id=`, `skill_id` -> `PRIVACY_FILTER_REJECTED` / `INTERNAL_REF_LEAK` | Clean UTF-8 public markdown/code + `scan_for_internal_leaks == ()` -> staged | `make_privacy_public_filter`, `default_public_filter`, `scan_for_internal_leaks` |
| `T-POST-SIGN` | Resource byte or `main_store` blob modified after signing -> `RESOURCE_CHANGED_AFTER_APPROVAL` | Exact staged bytes + `manifest_digest` match approval -> published | `verify_pre_publish` |
| `T-APPROVAL` | Wrong channel (`terminal`), expired TTL, wrong `trust_generation`, wrong `risk_policy_version`, wrong destination -> respective `APPROVAL_*` reject | Fresh `passkey_uv` / `ssh_sk_verified` `HIGH` approval -> published | `_verify_approval_binding` |
| `T-STALE-REV` | Skill revoked AFTER next manifest was signed -> `REVOCATION_LIST_STALE` until rebuilt & re-approved | Manifest rebuilt with updated `revocations` and newly signed -> published | `verify_pre_publish` |

---

## 5. Export & Revocation Crash / Restore State Table (Case 104 & Process-Death / Power-Loss Model)

### 5.1 Failure-Mode Model

- **Process death (`SIGKILL` / daemon crash):** Any state written synchronously with `fsync` to the SQLite WAL / policy store before the bundle leaves the daemon remains durable across restart. Because `commit_export_intent` writes `status="maybe_exported"`, advances `next_bundle_sequence`, burns the approval `nonce`, and updates `writer.lock` `export_sequence_hwm` **before** `emit_fn` transmits a single byte externally (`publish_approved_bundle` fails closed with `BrainError(ErrorCode.POLICY_UNAVAILABLE)` if `emit_fn is not None` without an `on_intent_committed` persistence hook, leaves `completed=False` and `outcome="intent_committed_unemitted"` when `emit_fn=None`, and invokes `on_export_completed` only after `record_export_completed`), a crash immediately after `emit_fn` and before `record_export_completed` leaves the bundle's `PublicSkillId`s durably tracked in `maybe_exported`.
- **Power loss / stale snapshot restore (main store or policy store) & schema version fences:** Policy export history and security markers live in the **policy store**, independent of `brain.db` (**main store**). Persisted structures enforce explicit version fences (`POLICY_SCHEMA_VERSION=1`, `LOCK_SCHEMA_VERSION=1`, `EXPORT_INTENT_SCHEMA_VERSION=1`, plus `manifest_version` and `archive_version`) rejecting unsupported/future schemas (`ErrorCode.UNSUPPORTED_VERSION`) before any mutation. `writer.lock` holds monotonic HWMs (`trust_generation_hwm`, `export_sequence_hwm`, `security_epoch_hwm`, `reconciliation_required`, `security_markers_unverified`), updated explicitly via `sync_lock_security_hwm(policy, lock)` as security markers change. Any cold restore (`live_policy is None`) latches `reconciliation_required = True` and `security_markers_unverified = True` unconditionally (even at `security_epoch_hwm == 0`) while keeping `restored.security_epoch` separate from `lock.security_epoch_hwm` so `epoch_regressed = restored.security_epoch < lock.security_epoch_hwm` stays preserved; any warm restore merges live security markers and preserves any existing `security_markers_unverified` latch. Clearing `security_markers_unverified` requires owner-approved `security_markers_reverified=True` AND—whenever `epoch_regressed` or recovery markers are supplied—genuine `markers_changed=True` across recovered `restored_quarantined_digests`, `restored_revoked_rights_digests`, `restored_revoked_skill_ids`, `restored_revoked_skill_refs`, and `additional_revoked_public_ids` bound into `reconcile_subject_id` (plus authoritative `known_records` binding via unambiguous `match_known_export_records`, rejecting unmapped unrevoked skills, many-to-one `PublicSkillId` ambiguity, and `reconciled-seq-*` collisions with `ErrorCode.INTEGRITY_FAILURE`).
- **World outside the daemon:** Once a public bundle crosses `emit_fn` to an external repository (e.g., GitHub), external clones/forks cannot be retracted by daemon deletion. Accordingly: (a) exported `PublicSkillId`s remain append-only revocable in every subsequent manifest (`maybe_exported` and `exported`), (b) candidate staging reads immutable `MainStoreSkillSnapshot` CAS blobs and re-verifies exact source & filtered bytes immediately before `commit_export_intent` and emission so host/filesystem tampering between approval and emit fails closed.

### 5.2 Case 104 State Transition Table

| ID | Pre-State | Operation / Fault | Post-State (`policy` + `lock` + `main_store`) | Next Export & Manifest Effect |
| --- | --- | --- | --- | --- |
| `104-INTENT` | Normal ready (`seq=1`, `trust_gen=1`) | `commit_export_intent` -> `emit_fn` delivers archive -> **process crash before `record_export_completed`** | `intent.status == MAYBE_EXPORTED`; `next_bundle_sequence == 2`; `export_sequence_hwm == 1`; `nonce` burned | All `PublicSkillId`s in crashed intent stay known; if owner revokes `skill_id` or withdraws intent, `compute_required_revocations` emits `MAYBE_EXPORTED_WITHDRAWN` / `SOURCE_QUARANTINED` / `COMPONENT_RESOURCE_QUARANTINED` on all future manifests. Replay of `record_export_completed` only promotes explicitly when transmission is confirmed. |
| `104-MAIN-RESTORE` | Main backup taken (`epoch=1`); export `seq=1` emits skill `R` (`EXPORTED`); `R` quarantined & revoked (`quarantined_digests`, `revoked_skill_refs`) | **Restore `main_store` from pre-quarantine backup** (`restore_epoch -> 2`) | `main_store` sees backup `R` as `ACTIVE` again, **but `policy` still holds quarantine/revocation + `export_intents[seq=1]`** | Re-export of backup `R` is rejected (`SKILL_REVOKED` / `SKILL_QUARANTINED`); next manifest (`seq=2`) STILL lists `R`'s exported `PublicSkillId` in `revocations`. |
| `104-COMP-QUAR` | Multi-skill exports using shared component blob `B` (`source_digest`, `filtered_digest` indexed in `ResourceExportMapping`); main store restored to pre-quarantine snapshot | **Quarantine component blob `B`** (`quarantine_digest`), then restore main store (`epoch -> 2`) | `policy.quarantined_digests` retains `B`; `find_affected_public_ids_for_resource(policy, B)` maps `B` to every affected `PublicSkillId` | Every exported `PublicSkillId` containing `B` (as raw CAS blob or filtered output) appears in `revocations` with `COMPONENT_RESOURCE_QUARANTINED`; new candidates sharing `B` fail staging (`RESOURCE_QUARANTINED`). |
| `104-POLICY-LOSS` | `policy` exported `seq=1` (`export_sequence_hwm=1`), or accumulated post-backup quarantines/revocations/nonces (`security_epoch > backup`, even without calling `sync_lock_security_hwm`) | **Restore `policy_store` from older backup** (even with identical `export_intents`, or `live_policy=None`); optionally transition warm->cold or cold->warm repeatedly | `trust_generation` advances monotonically (`max(...) + 1`); `reconciliation_required=True` and `security_markers_unverified=True` latch persistently on any `live_policy=None` cold restore (and `warm <- cold` preserves the latch) while `restored.security_epoch < lock.security_epoch_hwm` preserves `epoch_regressed=True`; live restores merge markers | Next `inspect_public_bundle_readiness`, `stage_public_bundle`, `commit_export_intent`, and `verify_pre_publish` **fail closed** (`RECONCILIATION_REQUIRED`). Pre-restore approvals fail (`APPROVAL_TRUST_GENERATION_MISMATCH`). |
| `104-RECONCILE` | `reconciliation_required=True` (`trust_gen=2`, `hwm=1`) | Owner inspects published registry manifests and submits `ApprovalAction.POLICY_CHANGE` (`HIGH`) bound to `reconcile_subject_id` (including `known_records`) -> `reconcile_policy_exports` (with `known_candidates` 1-to-1 matching and cold-restore `security_markers_reverified=True` + new marker evidence when `epoch_regressed`) | Empty/gapped `observed_manifests` missing `1..expected_hwm`, sequences `> expected_hwm`, unmapped unrevoked skills, many-to-one `known_candidates` ambiguity, `reconciled-seq-*` collisions, or missing `markers_changed=True` on `epoch_regressed`/recovery fail closed (`ErrorCode.INTEGRITY_FAILURE`); contiguous verified coverage backfills intents/mappings and clears latches | Next export (`seq=max_seq+1`) unblocks and enforces restored quarantines + revocations (including derived cross-source `PublicSkillId` revocations) in its manifest. |
| `104-POST-SIGN-REV` | Manifest `seq=2` staged & signed by owner **before** skill `R` is revoked | **Revoke `R` (or quarantine component of `R`) after signing manifest `seq=2`**, then call `verify_pre_publish` | Policy holds new revocation/quarantine while signed `staged.manifest.revocations` is stale | `verify_pre_publish` fails closed with `REVOCATION_LIST_STALE` (or `SKILL_REVOKED` / `RESOURCE_QUARANTINED` if `R` is inside the bundle); publish stays blocked until rebuilt and re-signed with fresh revocations. |

---

## 6. Typed Application Layer DTOs (`src/superbrain/application/sp6_public_bundle.py`)

All application entry points return frozen dataclasses inheriting `_JsonDto` (`to_dict()`, `to_json() -> str`, `to_json_bytes() -> bytes` via `canonical_json`). In `_run_checked`, `PublicBundleError` preserves `reject_code` + `error_code`, whereas structural `BrainError`s (`UNSUPPORTED_VERSION`, `INTEGRITY_FAILURE`, `IDEMPOTENCY_CONFLICT`) preserve `reject_code=None` and exact `error_code`:
- `ResourceRightsMatrixReport` (`build_rights_matrix`): merges standalone rights entries and `Sp5InventoryRecord` entries with pinned spec metadata.
- `PublicBundleReadinessReport` (`inspect_public_bundle_readiness`): read-only preflight check over candidate skills **and** combined multi-skill internal-ref leaks (`("__bundle__", "internal_ref_leak")`), `policy`/`lock` skew readiness fences, pending `maybe_exported` count, O1 status, `real_api_prerequisites`, and `open_policy_decisions`.
- `PublicBundleOperationResult` (`stage_public_bundle_for_approval`, `publish_public_bundle_checked`, `reconcile_public_bundle_history`): typed outcome (`staged` / `published` / `intent_committed_unemitted` / `reconciled` / `rejected`) with canonical manifest/archive digests, destination redacted (`destination=None`) whenever `stage_public_bundle_for_approval` or `reconcile_public_bundle_history` fails destination or privacy checks, real `are_observed_manifests_privacy_clean` scan before setting `leak_scan_passed`, `reconciliation_required`, and `open_policy_decisions`.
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

## 8. Canonical 11-Lens Self-Check Table

Checked across [`models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py), [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py), [`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py), [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py), [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py), fixtures, and oracle tests using the exact 11 lenses in [`.agents/skills/review-lens/SKILL.md`](../../.agents/skills/review-lens/SKILL.md):

| # | Lens | Status | Verification / Reasoning |
| --- | --- | --- | --- |
| 1 | **Crash between two durable steps** | `fixed here` | `publish_approved_bundle` requires `on_intent_committed` (`POLICY_UNAVAILABLE`) before verifying/emitting when `emit_fn is not None`, synchronously writes `MAYBE_EXPORTED`, advances `next_bundle_sequence`, burns `nonce`, and updates `lock.export_sequence_hwm` before `emit_fn`, keeps `completed=False` (`intent_committed_unemitted`) when `emit_fn=None`, and fires `on_export_completed` only after `record_export_completed`. |
| 2 | **Restore, rollback and migration rewind state** | `fixed here` | `restore_policy_store` unions live security markers (`used_nonces`, `quarantined_digests`, `revoked_*`), keeps `restored.security_epoch` separate from `lock.security_epoch_hwm` (`sync_lock_security_hwm`), unconditionally latches `security_markers_unverified` across cold `live_policy=None` restores (zero-HWM included) and `cold -> warm`, and requires `security_markers_reverified=True` + genuine `markers_changed=True` (when `epoch_regressed` or recovery supplied) bound into `reconcile_subject_id` before clearing latches. |
| 3 | **Old binaries, old data, version fences** | `fixed here` | `POLICY_SCHEMA_VERSION=1`, `LOCK_SCHEMA_VERSION=1`, `EXPORT_INTENT_SCHEMA_VERSION=1`, `PUBLIC_MANIFEST_VERSION`, `PUBLIC_ARCHIVE_VERSION`, and `risk_policy_version` are checked before mutation in dataclasses, `_require_export_ready`, `commit_export_intent`, `restore_policy_store`, and `reconcile_policy_exports`; `writer.lock` HWMs fence stale policy snapshots (`trust_generation < lock.trust_generation_hwm`, `next_bundle_sequence <= lock.export_sequence_hwm`, `security_epoch < lock.security_epoch_hwm`, plus `is_export_reconcile_required`). |
| 4 | **Every path to the same invariant** | `fixed here` | `default_public_filter`, `make_privacy_public_filter`, `_stage_one_candidate`, `verify_pre_publish`, and `_match_known_records` reject non-UTF-8 payloads (`PRIVACY_FILTER_REJECTED`). Readiness runs `_require_export_ready` + combined-bundle `("__bundle__", ...)` leak scan; `commit_export_intent` enforces readiness & HWM skew; `verify_pre_publish` checks `SKILL_REVOKED` ahead of `REVOCATION_LIST_STALE` uniformly across direct and derived revocations. |
| 5 | **Concurrency, shutdown and cutoffs** | `holds` | Pure immutable domain state transitions with `writer.lock` HWM monotonicity (`export_sequence_hwm`, `trust_generation_hwm`, `security_epoch_hwm`), duplicate `export_id` and `reconciled-seq-*` collision rejection (`IDEMPOTENCY_CONFLICT` / `INTEGRITY_FAILURE`), burned `nonce` replay rejection (`APPROVAL_INVALID`), and bounded caps (`MAX_BUNDLE_SKILLS=256`, `MAX_SKILL_RESOURCES=256`, `MAX_RESOURCE_BYTES=1 MiB`). |
| 6 | **Authority, identity and scope** | `fixed here` | `PublicSkillId` binds `public_name` + filtered-bytes digest (`no skill_id`/`revision_epoch`); `reconcile_subject_id` binds `known_records` (`INTEGRITY_FAILURE` on unmapped skills or many-to-one candidate ambiguity) so reconciled `skill_ref`s keep derived `skill_id`/`SkillRef` revocations working across sources; `skill_publish` binds `store_id`, `owner_id`, `trust_generation`, `risk_policy_version`, `SIGNER_CHANNELS` (excluding `terminal`), `HIGH` risk, `RecoveryScope.NONE`, empty `target_files`, destination, manifest digest, full `SkillRef`s, and filtered `ResourceDigest`s. |
| 7 | **Fail closed at limits and on the unknown** | `fixed here` | Non-UTF-8 bytes, unresolved `O1`, unverified SP5 `origin_verified`/`license_verified`, missing rights rows, `UNKNOWN` origin/lineage, disallowed egress, stale revocation lists, unmapped/ambiguous/gapped reconciliations, `emit_fn` without persistence hook, and post-sign byte drift all fail closed (`no default-allow`). |
| 8 | **What actually left, and to whom** | `fixed here` | Zero uninspected bytes leave: non-UTF-8 assets fail `PRIVACY_FILTER_REJECTED`, `PrivacyFilter` + `scan_for_internal_leaks` block secrets/internal tokens across archives & manifests, `reconcile_public_bundle_history` executes real `are_observed_manifests_privacy_clean` scans, and rejected DTOs set `destination=None` when blocked on destination or privacy failures. |
| 9 | **The world outside the daemon** | `fixed here` | External copies published to registries cannot be deleted once emitted; therefore external revocation is strictly append-only (`PublicRevocationEntry` in all future manifests for both `exported` and `maybe_exported`), and candidate bytes are pinned from immutable `MainStoreSkillSnapshot` CAS blobs and re-checked immediately before `commit_export_intent` + `emit_fn`. |
| 10 | **Evidence and oracles** | `fixed here` | Unaliased `Sp5InventoryRecord` builder fields (`origin_verified`, `license_verified`, `redistribution_allowed`), positive/negative twins for non-UTF-8 binary smuggling, high-entropy strings, `O6` license-unverified SP5 imports, marker-loss restores, contiguous reconciliation gaps, `UNSUPPORTED_VERSION` preservation, and Case 104 state transitions. |
| 11 | **The document agrees with itself** | `fixed here` | `SIGNER_CHANNELS` (no `terminal`), `_run_checked` error mapping, DTO `.to_json() -> str` / `.to_json_bytes() -> bytes`, all 5 `DEFAULT_OPEN_POLICY_DECISIONS`, schema version fences, and the canonical 11 lenses are aligned 1-to-1 across code, design doc, fixtures, and oracle tests. |

---

## 9. Round-1 Review Remediation Summary (Findings 1–4)

1. **Finding 1 (Byte-encoding privacy filter completeness & error classification):**
   - *Invariant:* Every resource payload entering staging, verification, or reconciliation must undergo inspectable UTF-8 content filtering (failing closed otherwise), and structural `BrainError`s must preserve their exact `ErrorCode` without being mislabeled as privacy-filter rejections.
   - *Sibling sweep:* Audited `make_privacy_public_filter`, `_run_checked`, and `_match_known_records` (`sp6_public_bundle.py`), `default_public_filter`, `_stage_one_candidate`, and `verify_pre_publish` (`exporter.py`), plus `PublicBundleFile.to_dict` (`models.py`); hardened every UTF-8 filter/staging/verification path and added `b"\xff..."`, high-entropy, and `UNSUPPORTED_VERSION` twins.
2. **Finding 2 (Policy-store security marker non-rewinding & contiguous reconciliation):**
   - *Invariant:* Security markers (`used_nonces`, `quarantined_digests`, revocations, rights withdrawals, and monotonic `security_epoch`) and sequence coverage `1..expected_hwm` must never rewind on policy restore or be cleared by empty/incomplete reconciliation.
   - *Sibling sweep:* Audited `LockHwmState`, `PolicyBundleState`, `commit_export_intent`, all five `quarantine_*`/`revoke_*` mutators, `restore_policy_store`, and `reconcile_policy_exports` (`revocation.py`), plus `_require_export_ready` (`exporter.py`) and `restore_main_store` (`revocation.py`, already monotonic via `restore_epoch`).
3. **Finding 3 (Design doc contract & canonical 11-lens parity):**
   - *Invariant:* Authoritative design documentation, error mappings, version fences, external trust boundaries, and pre-review tables must agree 1-to-1 with codebase contracts and the canonical 11 lenses in `.agents/skills/review-lens/SKILL.md`.
   - *Sibling sweep:* Audited §1, §2.2, §3, §4, §5.1, §5.2, §6, §7.2, and §8 of `docs/design/sp6-public-bundle-revocation.md` alongside `_kernel_approval.py`, `models.py`, `revocation.py`, `exporter.py`, `sp6_public_bundle.py`, and `.agents/skills/review-lens/SKILL.md`.
4. **Finding 4 (Independent SP5 fixture builder flags & cross-stream DTO alignment):**
   - *Invariant:* Rights-matrix fixture builders must map provenance, license-verification, and redistribution flags independently so every partially verified `O6` state is representable and tested alongside canonical DTO serialization contracts.
   - *Sibling sweep:* Audited `_build_resources` (`test_sp6_public_bundle_oracle.py`), `Sp5InventoryRecord` (`models.py`, already independent), all rows in `manifest_and_rights_cases.json`, and `_JsonDto.to_json()`/`to_json_bytes()` (`sp6_public_bundle.py`, aligned to `str`/`bytes` matching Streams B and D).
