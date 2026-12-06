# SP5 Stream B: License & Resource Inventory (O6), Catalog Import Oracle & SP6 Sharing Contract

**Status:** `PROPOSED / pending owner approval` for unresolved license/provenance decisions (O1, O6, unverified agency-agents local snapshots); import validator oracle and fixture suite implemented on SP2 baseline `bd4ef4b`.  
**Spec references:** [System Design Rev 22](../superpowers/specs/2026-10-30-super-brain2-system-design.md) (§3, §8.6, §8.7, §8.8, §11.3, §11.4, §14.1, §14.2, §18 O1/O6, §19) · SP5 Parallel Work Plan (`2026-12-06-sp5-parallel-work.md`, §B) · [SP3–SP6 Structured Data Guideline](../superpowers/plans/2026-11-10-super-brain2-parallel-development.md#định-hướng-dữ-liệu-có-cấu-trúc-ở-sp3sp6-lót-đường-cho-web-dashboard-chỉ-đọc-về-sau)

---

## 1. Read-Only Inventory Methodology & Hygiene Guarantees

Catalog scanning is implemented in [inventory_sp5_catalog.py](../../scripts/inventory_sp5_catalog.py) using strict read-only filesystem traversal (`Path.read_bytes()`, zero writes to scanned roots, zero script execution).

- **Separate catalogs (Req 1):**
  1. **Agency-agents** -> [inventory_agency_agents_v1.json](../notes/sp5-fixtures/inventory_agency_agents_v1.json)
  2. **Local skill catalogs** -> [inventory_local_skills_v1.json](../notes/sp5-fixtures/inventory_local_skills_v1.json)
  3. **Owner decisions required** -> [inventory_decisions_needed_v1.json](../notes/sp5-fixtures/inventory_decisions_needed_v1.json)
- **Normalized portable source IDs & privacy hygiene (Req 2–3, Lens 8):**
  - Scanned entries never record OS usernames, local drive prefixes (`C:\Users\...`), raw transcripts, `.env` secrets, or host session IDs.
  - Every item uses a portable identifier `<source_alias>:<normalized_rel_path>`. Synced multi-harness bundle folders (`synced/<uuid_pair>/<skill>`) are normalized to `synced/bundle_<sha256[:12]>/<skill>` so machine-local identifiers are not leaked.
- **Double-count & noise exclusions:**
  - `hermes_skills:agency-agents` (`agency-tiktok-strategist`) is excluded from `inventory_local_skills_v1.json` and reconciled against `MOVED.json` and `superbrain_agency_pack` (`agency-tiktok-strategist` is counted in `superbrain_agency_pack`).
  - `hermes_skills:.archive` (superseded curator snapshots) plus `.curator_backups`, `.hub`, `.locks`, `.git`, `node_modules`, `__pycache__`, and `.venv` are excluded and recorded in `scan_metadata`.
  - Directory junctions/symlinks are traversed with resolved-path cycle detection and flagged via `is_symlink_or_junction: true`.

---

## 2. Observed Inventory Counts & Fail-Closed License Classification (O6)

Generated snapshot timestamp: `2026-12-06T07:42:00Z`.

### 2.1 Agency-Agents Catalog (`inventory_agency_agents_v1.json`)

| Source Alias | Category | Entries | Scripts / Bundles | License Evidence | `internal_import_right` | `redistribution_right` | Status |
|---|---|---|---|---|---|---|---|
| `hermes_agency_pack` | `agency_pack` | 231 | 0 / 0 | `MIT` via spec §3 (`msitarzewski/agency-agents@b37b5bb`); no local `LICENSE` | `unknown_fail_closed` | `unknown_fail_closed` | `PROPOSED` |
| `superbrain_agency_pack` | `agency_pack` | 217 | 0 / 0 | `MIT` via spec §3; parent repo `Apache-2.0`; no pack `LICENSE` | `unknown_fail_closed` | `unknown_fail_closed` | `PROPOSED` |
| **Total** | — | **448** | **0 / 0** | **448 `cross_referenced_unverified`** | **448 `unknown_fail_closed`** | **448 `unknown_fail_closed`** | **2 `PROPOSED` pack batches** |

*Note on `MOVED.json` reconciliation:* `hermes_agency_pack/MOVED.json` documents moving 231 `agency-*` skills out of `hermes/skills/` while leaving `agency-tiktok-strategist` in `hermes/skills/agency-agents`. That residual folder is excluded from local skills to avoid double-counting, and `agency-tiktok-strategist` is present in `superbrain_agency_pack` (217 entries).

### 2.2 Local Skills Catalog (`inventory_local_skills_v1.json`)

| Source Alias | Category | Entries | Unique Digests | Notes |
|---|---|---|---|---|
| `superbrain_skills` | `local_skill` | 1 | 1 | `bug-proof-testing` (no skill-local `LICENSE` or frontmatter license -> `unknown` fail-closed; contains scripts) |
| `hermes_skills` | `local_skill` | 123 | 123 | Excludes `agency-agents` subfolder & `.archive`; includes 52 `kwp/*` (`Apache-2.0` pack license) |
| `user_agents_skills` | `local_skill` | 34 | 34 | Includes `ui-styling` license conflict, `understand*` junctions, `synced/*` Anthropic `Proprietary` & `skill-creator` (`Apache-2.0`) |
| `user_claude_skills` | `local_skill` | 14 | 14 | Includes `cua-driver` junction and `synced/*` bundle (`Apache-2.0` in `docx`/`pdf`/`pptx`/`xlsx`/`skill-creator`, `Proprietary` in browser/computer-use) |
| `user_gemini_skills` | `local_skill` | 17 | 17 | Includes `ui-ux-pro-max` nested `.claude/skills/*` & `cli/assets/skills/*` |
| `repo_local_skills` | `repo_local` | 1 | 1 | `skills/review-lens` (missing license -> linked to open item §18 O1) |
| **Total** | — | **190** | **180** | **96 with bundled resources · 50 with scripts/executables · 13 via symlink/junction** |

**Exact Rights & License Totals (`190` local entries):**

- **By license observation:** `MIT`: **65**, `Apache-2.0`: **58**, `unknown`: **53**, `Proprietary`: **10**, `Apache-2.0 / MIT (conflict)`: **3**, `CC-BY-NC-4.0 (dữ liệu từ FinLang/investopedia-embedding-dataset)`: **1**.
- **By `internal_import_right`:** `allowed`: **123**, `unknown_fail_closed`: **56**, `restricted`: **11**.
- **By `redistribution_right`:** `conditional`: **16**, `unknown_fail_closed`: **163**, `restricted`: **11**.
- **Decision routing & SP6 readiness:** **189** entries have unresolved license/authorship/notice, unverified bundled-resource, or script-approval gaps routed to `inventory_decisions_needed_v1.json`; **1** text-only entry (`hermes_skills:creative/humanizer`, containing only `SKILL.md` and `LICENSE`) is currently `sp6_public_export_eligible = true`. Unrecognized `LICENSE*` files, `NOTICE` / `*third_party*` files with unknown/copyleft/restricted terms, bundled non-license resources lacking explicit matching `SPDX-License-Identifier`, and script-bearing skills all fail closed onto `inventory_decisions_needed_v1.json`.

### 2.3 Decisions Needed (`inventory_decisions_needed_v1.json`)

All **20** decision groups (**637** total affected entries: 448 agency-agents + 189 local skills) carry `status: "PROPOSED"` and `owner_approval_required: true`:

1. `dec:hermes_agency_pack:mit_upstream_verification` (`231` entries, `cross_referenced_unverified`) — `PROPOSED`: verify local pack against `msitarzewski/agency-agents@b37b5bb` and attach upstream MIT `LICENSE`.
2. `dec:superbrain_agency_pack:mit_upstream_verification` (`217` entries, `cross_referenced_unverified`) — `PROPOSED`: verify local pack against `b37b5bb` (MIT) and reconcile enclosing repo `Apache-2.0` `LICENSE`.
3. `dec:local:inherited_pack:3f2b9366` (`51` `kwp/*` text-only entries, `Apache-2.0` inherited) — `PROPOSED`: confirm per-skill authorship and notice obligations before SP6 export (`redistribution_right = "unknown_fail_closed"`).
4. `dec:local:inherited_pack:2f2f9843` (`1` entry, `create-an-asset`, `Apache-2.0` inherited with bundled assets) — `PROPOSED`: confirm per-skill authorship and resource notices before SP6 export.
5. `dec:local:verified:1dd1ac43` (`6` script/asset entries incl. `skill-creator`, `docx`, `pdf`, `pptx`, `xlsx`, `Apache-2.0` root) — `PROPOSED`: unverified bundled assets/scripts (`bundled_resource_license_unverified`, `contains_scripts_requires_high_risk_approval`); block SP6 export until per-resource provenance & high-risk approval complete.
6. `dec:local:conflicting:196ea496` (`3` `ui-styling` entries, `Apache-2.0 / MIT (conflict)`) — `PROPOSED`: reconcile conflicting frontmatter (`MIT`) vs `LICENSE.txt` (`Apache-2.0`) and script approval.
7. `dec:local:restricted:66f037cc` (`1` entry, `tai-chinh-investopedia`, `CC-BY-NC-4.0 (dữ liệu từ FinLang/investopedia-embedding-dataset)`) — `PROPOSED`: Non-Commercial only; block SP6 public export.
8. `dec:local:inherited_pack:76e3b363` (`5` text-only `understand*` entries, `MIT` inherited) — `PROPOSED`: confirm per-skill authorship and MIT notice before SP6 export.
9. `dec:local:inherited_pack:ead61e6f` (`2` resource-bearing entries, `MIT` inherited) — `PROPOSED`: confirm per-skill authorship, resource licenses, and MIT notice before SP6 export.
10. `dec:local:inherited_pack:81f395d9` (`7` script/resource entries across `understand*` & `ui-ux-pro-max`, `MIT` inherited) — `PROPOSED`: confirm per-skill authorship, resource licenses, and high-risk script approval.
11. `dec:local:verified:3ca59bb5` (`1` script/asset entry, `microsoft-office`, `MIT` verified root) — `PROPOSED`: unverified bundled scripts/assets; block SP6 export until per-resource provenance & high-risk approval complete.
12. `dec:local:verified:ce39aa83` (`15` text-only entries, frontmatter `MIT` only) — `PROPOSED`: pin upstream copyright notice / full `LICENSE` file before SP6 public redistribution.
13. `dec:local:verified:4ce89b1e` (`18` resource-bearing entries, frontmatter `MIT` only) — `PROPOSED`: pin full `LICENSE` file and verify bundled resource provenance for SP6.
14. `dec:local:verified:49fdd6cd` (`16` script/resource entries, frontmatter `MIT` only) — `PROPOSED`: pin full `LICENSE` file, verify bundled resources, and complete high-risk script approval.
15. `dec:local:restricted:84f75279` (`6` text/resource entries, `Proprietary`) — `PROPOSED`: Anthropic All-Rights-Reserved (`synced/*`); block SP6 public export and internal import unless explicitly exempted.
16. `dec:local:restricted:5af08683` (`4` scripted entries, `Proprietary`) — `PROPOSED`: Anthropic All-Rights-Reserved (`synced/*`) with scripts; block SP6 export and internal import.
17. `dec:local:unknown:a7319ed5` (`22` text-only entries, `unknown`) — `PROPOSED`: missing/unknown license; fail closed until explicit license/provenance is supplied.
18. `dec:local:unknown:c9aefae4` (`17` resource-bearing entries, `unknown`) — `PROPOSED`: missing/unknown skill and resource licenses; fail closed until explicit license/provenance is supplied.
19. `dec:local:unknown:7d76d587` (`13` script/resource entries incl. `superbrain_skills:bug-proof-testing`, `unknown`) — `PROPOSED`: missing/unknown skill & resource licenses with scripts; fail closed.
20. `dec:local:unknown:9d32cb82` (`1` entry, `repo_local_skills:review-lens`, `unknown`) — `PROPOSED`: repo-local skill has no `LICENSE` yet; blocked on spec §18 **O1** (`owner_approval_required`).

---

## 3. Typed Port/Domain Oracle & Import Validation Rules

Implemented across:
- [catalog_import.py](../../src/superbrain/ports/catalog_import.py) (`ports` -> `core` only): canonical frozen dataclasses (`SkillRef`, `ImportTargetScope`, `LicenseInfo`, `ProvenanceRecord`, `BundledResourceSpec`, `ImportResourcePayload`, `ImportApproval`, `CatalogPolicySnapshot`, `ImportCandidate`, `ImportValidationResult`) with strict `__post_init__` validation and `.to_dict()` JSON outputs.
- [__init__.py](../../src/superbrain/domain/catalog/__init__.py) and [import_validator.py](../../src/superbrain/domain/catalog/import_validator.py) (`domain` -> `ports, core, domain` only): pure domain validator `validate_import_candidate`, license classifier `classify_license_rights`, inert byte inspector `inspect_resource_inertly`, and indirect command scanner `detect_indirect_command_references`.

### 3.1 Security & Fail-Closed Invariants

1. **Inert data invariant (§8.6, §11.4):** Skill files and scripts are read solely as `bytes` for SHA-256 hashing (`digest_bytes`) and inert classification (`executed=False`, `treated_as_inert_data=True`). Neither `inventory_sp5_catalog.py` nor `import_validator.py` ever invokes `exec`, `eval`, `importlib`, or `subprocess` on skill content.
2. **All script/executable/command-reference vectors classified `HIGH` risk:**
   - Script extensions (`SCRIPT_EXTENSIONS`: `.py`, `.sh`, `.ps1`, `.bat`, `.js`, `.cjs`, `.mjs`, `.ts`, `.tsx`, etc.),
   - Executable permission bits or magic bytes (`#!` shebang including UTF-8 BOM-prefixed `#!`, `MZ`, `\x7fELF`, Mach-O, `\x00asm`),
   - Indirect command references (§8.6): text/markdown resources invoking a bundled file via interpreter/shell (`bash helpers/runner.txt`, `bash --norc helpers/run.txt`, `pwsh -ExecutionPolicy Bypass -File ...`, `cmd /c ...`, `source`/`. `, `env VAR=1 sh ...`, `./tool`), using exact leading `./` stripping so dotfiles like `./.hidden/run.txt` keep their leading dot.
   - `client_risk_hint` is explicitly passed to and ignored by `classify_proposal_risk` (§11.3).
3. **Full approval scope binding (Lens 6, §8.8, §11.3):**
   - Activating any script/executable catalog skill requires `ApprovalAction.SKILL_ACTIVATE` with `RiskLevel.HIGH`, `trust_generation` matching `CatalogPolicySnapshot.trust_generation`, unexpired `expires_at`, and exact tuple match on:
     `(skill_ref, revision, all_resource_digests, target_scope)`
     where `skill_ref = (skill_id, revision_epoch, revision, digest)`.
   - Any change to `revision_epoch` (restore), `revision`, bundle digest, any single resource digest in `all_resource_digests`, or `target_scope` rejects the import fail-closed.
4. **Complete resource closure, provenance, and policy checks:**
   - Rejects empty bundles, over-limit bundles (`> 1024` resources, `> 2 MiB` single file, `> 16 MiB` total — without skipping downstream script inspection or quarantine/revocation checks), case-insensitive duplicate paths, missing `SKILL.md`, mismatch against `expected_resource_names`, any `claimed_sha256 != actual_sha256`, any `bundle_digest != skill_ref.digest`, unverified/missing provenance (`upstream_verified=False` or unknown/host-path `origin_ref`/`portable_source_id`), or any quarantined/revoked digest.
   - For `ScopeKind.PUBLIC` exports, additionally requires `LicenseStatus.VERIFIED` on the skill and every bundled resource (blocking `INHERITED_PACK` fail-closed) and verified, non-empty `LICENSE`/`LICENCE`/`COPYING`/`NOTICE*` byte evidence matching **every** conditional notice-bearing license declared on the skill **and** any bundled resource (`MIT`, `ISC`, `OFL-1.1`, `Apache-2.0`, `BSD-*`, `CC-BY-4.0`). Across all admitted scopes (`project`, `owner`, `public`), both `VERIFIED` and `INHERITED_PACK` caller metadata are reconciled against the exact hashed bytes: `SKILL.md` duplicate/list/block YAML frontmatter `license:` values (isolated before CommonMark body parsing so frontmatter YAML scalars never open body fences; with only standalone pure see-license pointers deferring to local `LICENSE*` without parent inheritance, preserving expressions like `Apache-2.0 (see LICENSE)`), CommonMark 0.31.2 block-level non-fenced headers via `markdown-it-py` configured with bounded `maxNesting = 64` (Setext headings, link reference definitions, lazy ordered lists, HTML block Types 1–7, nested blockquote/list tab-stops, O(N) linear parsing with inline rules disabled, unconditional stripping of valid tilde fences while still scanning ambiguous repeated-char tilde spans for restricted labels, and fail-closed `UNRECOGNIZED_LABEL` + raw restricted-clause scanning when nesting exceeds `64`), JSON manifest `"license"`/`"licenses"` fields via iterative stack walk and `object_pairs_hook` preserving duplicate keys and explicit `null`, and all `LICENSEv*`/`LICENCEv*`/`COPYINGv*`/`NOTICEv*` legal files including structured `.json` notices (e.g., `NOTICE.vendor.json`), with compound label lengths capped safely (`<= 256` chars). Scanner classification clears `missing_full_license_text_file` once a verified matching `LICENSE*`/`NOTICE*` file covers the skill license (matching `validate_import_candidate` eligibility), reuses `bundled_resource_requires_license_review` notice coverage on `bundle_files` bytes, and formats restricted label sets via order-independent `_format_restricted_labels` across skill, resource, and notice classifications.
5. **Q25 MCP-only distribution:** Catalog imports never target harness skill directories; `ImportTargetScope` admits only `project`, `owner`, or `public`.

### 3.2 Import Fixture Suite (`import_cases_v1.json`)

[import_cases_v1.json](../notes/sp5-fixtures/import_cases_v1.json) defines **19** deterministic test cases covering all 4 mandatory scenarios plus positive/negative twins (including `MIT` notice obligations and `ScopeKind.PUBLIC` verification gates):
- Valid text-only acceptance (`project` scope without approval; `owner` scope with `skill_promote` approval),
- Missing/unknown license, conflicting license (`ui-styling`), and unknown bundled resource license fail-closed rejections,
- Tampered resource bytes (both stale-digest and rehashed replay against prior approval) rejected,
- Script/executable skill (`scripts/helper.py` with trap `raise RuntimeError`) and disguised `.txt` shebang + indirect command ref: ignored `client_risk_hint="low"`, `pending_approval` high-risk when unapproved, `accepted` as inert data (`executed=False`) with full approval scope, and `rejected` on partial `all_resource_digests` or mismatched `revision_epoch`/`target_scope`,
- Unverified provenance, incomplete resource closure, quarantined resource digest, and `public` `Apache-2.0` export missing `LICENSE`/`NOTICE` rejections.

---

## 4. SP6 License-Inventory Sharing Contract (§8.7, §14.2, §19)

SP5 hands off the canonical JSON reports (`inventory_agency_agents_v1.json`, `inventory_local_skills_v1.json`, `inventory_decisions_needed_v1.json`) and typed dataclasses (`InventoryEntry`, `DecisionNeededEntry`, `LicenseInfo`, `RightClassification`) to SP6 (`domain.improvement` / `public` package exporter) under the following contract:

1. **Mandatory verified generation load & pre-publish license gate (§8.7):** Before acting on any inventory row or decision item, SP6 MUST load all three artifacts together via `load_verified_inventory_generation` (or equivalent serialized read bound by `verify_inventory_generation`) and consume strictly the verified in-memory payloads parsed from those hashed bytes (no unverified direct reads or TOCTOU re-opens; unlinked legacy v1 reports without `source_report_digests` fail closed with `BrainError(INTEGRITY_FAILURE)` until republished). `write_inventory_reports` validates `catalog_kind`, closed report/decisions summary schemas (no bool-as-int or unexpected summary keys), and decisions coherence before creating `output_dir` or temp files, serializes cross-process/cross-thread writers and verified readers via `resolved_output_dir / ".inventory_sp5_catalog.lock"` (independent of `TEMP`/`TMP`; Win32 exclusive `CreateFileW` with `FILE_FLAG_DELETE_ON_CLOSE` and POSIX lock-held `unlink`), stages `fsync`ed temp files, and swaps each file via per-file `os.replace` (`decisions` last). Note that lock cleanup and per-file `os.replace` cannot auto-restore an older generation if the writer is hard-killed mid-replacement between files; in that failure mode, `load_verified_inventory_generation` fails closed on the mixed digests/timestamps with `BrainError(INTEGRITY_FAILURE)` so callers must republish rather than consuming partial state. `load_verified_inventory_generation` enforces exact top-level, summary, entry, and bundled key sets, per-file `catalog_kind`, strict type equality, and re-derived `summary` + `decisions` grouping so tampered artifacts fail closed even if `source_report_digests` are recomputed. Before `skill_publish` constructs a `public` manifest, SP6 MUST look up every skill and every bundled resource digest in the verified SP5/policy inventory. Any item where `sp6_public_export_eligible == False`, `needs_decision == True` (`DecisionStatus.PROPOSED`), `LicenseStatus != "verified"` (including `inherited_pack`), `redistribution_right not in {"allowed", "conditional"}`, or any resource digest is quarantined/revoked MUST block `skill_publish` fail-closed.
2. **Conditional redistribution obligations:** Notice-free permissive licenses (`0BSD`, `Unlicense`, `CC0-1.0`) classify as `redistribution_right == "allowed"` once `LicenseStatus.VERIFIED`. Notice/attribution-bearing licenses (`MIT`, `ISC`, `OFL-1.1`, `Apache-2.0`, `BSD-*`, `CC-BY-4.0`) classify as `redistribution_right == "conditional"` when `VERIFIED` and MUST include verified, non-empty `LICENSE`/`NOTICE`/`COPYING` artifact evidence covering the skill and every conditional bundled resource inside the exported package closure, with its SHA-256 bound in the `skill_publish` approval manifest.
3. **Outbound privacy boundary (Lens 8, §8.7):** SP6 public packages receive ONLY sanitized bytes, public identifier `(public_name, filtered_digest)`, SPDX license/notice metadata, and revocation status. Local `portable_source_id`, internal `skill_id`, `revision_epoch`, task/checkout/session refs, and local filesystem paths MUST NOT appear in `public` manifests.
4. **Resolution of `PROPOSED` items:** SP6 treats every entry in `inventory_decisions_needed_v1.json` as blocked until an owner-approved decision (`DecisionStatus.APPROVED` with attached `LICENSE`/provenance evidence) updates the policy store. No implicit promotion from `unknown_fail_closed` or `restricted` is permitted.

---

## 5. Self-Check Across All 11 Review Lenses

| Lens | Check Outcome | How Verified / Addressed |
|---|---|---|
| 1. Crash between durable steps | `holds` (pure domain validator; per-file `os.replace` swaps + fail-closed mixed-generation reader) | Domain validator is pure; `write_inventory_reports` validates closed schemas and coherence before `output_dir.mkdir`, stages `fsync`ed temp files under `.inventory_sp5_catalog.lock` (Win32 `FILE_FLAG_DELETE_ON_CLOSE` / POSIX lock-held `unlink`), and updates the three files via per-file `os.replace` (`decisions` last). If terminated between replacements, `load_verified_inventory_generation` detects the mismatch and fails closed (`INTEGRITY_FAILURE`) until republished instead of rolling back automatically. |
| 2. Restore / rollback / epoch | `holds` | `SkillRef` includes `revision_epoch`; stale `revision_epoch` or `trust_generation` in `ImportApproval` is rejected |
| 3. Old binaries / version fences | `holds` | All fixtures & `ImportValidationResult` pin `schema_version = 1`; non-v1, malformed timestamps, and unlinked legacy v1 reports fail closed with `INTEGRITY_FAILURE` / `INVALID_INPUT` |
| 4. Every path to the same invariant | `holds` | Checks applied on both unapproved staging and approved activation across `VERIFIED` and `INHERITED_PACK`; generalized `LICENSE*`/`LICENCE*`/`COPYING*`/`NOTICE*` filenames, CommonMark fences, casefolded duplicate paths, Windows traversal, BOM shebangs, magic bytes, and indirect command refs all checked |
| 5. Concurrency / shutdown / cutoffs | `holds` | Pure bounded synchronous validation (`MAX_IMPORT_RESOURCES=1024`, `MAX_SINGLE_RESOURCE_BYTES=2MiB`, `MAX_IMPORT_TOTAL_BYTES=16MiB`); cycle-safe junction walk; per-directory lock serializes concurrent report writers and verified readers |
| 6. Authority, identity & scope | `holds` | Server-pinned `server_assigned_source="third_party_catalog"`, server-computed `RiskLevel` ignoring `client_risk_hint`, full tuple `(skill_ref, revision, all_resource_digests, target_scope)` verified |
| 7. Fail closed at limits & unknown | `holds` | Unknown/missing/conflicting/unverified/restricted licenses, unknown bundled resource licenses, over-limit bundles, unverified provenance, and mismatched notices all fail closed |
| 8. What actually left & to whom | `holds` | Portable IDs scrub usernames/local paths/raw sync UUIDs; scripts never executed; SP6 sharing contract mandates verified generation load and strips internal refs/lineage |
| 9. World outside the daemon | `holds` | Raw bytes hashed directly (`digest_bytes`); post-approval byte tampering rejected; junctions tracked; Q25 MCP-only scope enforced; verified inventory consumers read parsed bytes directly without TOCTOU re-open |
| 10. Evidence & oracles | `holds` | 19 fixture cases + unit/mutation tests provide positive & negative twins for every guard; trap script body ensures zero execution |
| 11. Document agrees with itself | `holds` | Counts (`448`, `190`, `637`, `20` `PROPOSED` groups, `1` text-only SP6-eligible) match generated JSON fixtures 1-to-1; open decisions explicitly tagged `PROPOSED` |
