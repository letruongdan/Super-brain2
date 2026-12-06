# SP5 Parallel Work — Round 6 Remediation Fix Note

- **Target Commit:** Round 7 remediation commit on `sp5_parallel_work` (following R6 `b5d904a117d03fc90438a079e491c300d1ba45cb`)
- **Review Inputs Closed:** Independent `research` subagent `6eca14bc` R6 review (`R6-1`–`R6-4`) + R5 fix-note formatting alignment (`§11`)
- **Methodology:** `AGENTS.md` + `skills/review-lens/SKILL.md` (11 individual lens rows per finding)

---

## Summary Table

| Finding ID | Severity | Area | Status |
|---|---|---|---|
| R6-1 | P2 | CommonMark Type-2 block HTML comment boundaries, fence info-strings, and `>\t` blockquote tab stops | Fixed & tested |
| R6-2 | P2 | Pure standalone see-license pointers, preserving `(see LICENSE)` expressions, empty-value handling, and `256`-char label capping | Fixed & tested |
| R6-3 | P2 | Narrowed `resolve_conflicted_lesson(..., confirm_approval=...)` confirmation re-binding across `USER_CONFIRMED` & mixed lessons | Fixed & tested |
| R6-4 | P3 | Symmetric `NOTICEv*` filename matching, pre-`mkdir` coherence validation, and strict entry key/kind verification | Fixed & tested |

---

## Detailed 3-Part Fix Notes

### 1. R6-1 — Type-2 Block HTML Comment Boundaries, Blockquote `>\t` Tab Expansion, and Fence Info-Strings

- **Invariant:** Only a block-level HTML comment opening at line start (`<= 3` indent columns after container markers) may suppress fenced code recognition until its closing `-->`, so inline prose mentions and fence info strings never disable downstream fenced-block stripping.
- **Sibling sweep:** Audited `src/superbrain/domain/catalog/_markdown_fence.py` (`strip_markdown_fenced_blocks`, `_peel_blockquotes`, `_leading_cols`), `src/superbrain/domain/catalog/_license_evidence.py` (`extract_spdx_headers`, `extract_license_file_labels`, `reconcile_bundle_license_bytes`), `src/superbrain/domain/catalog/import_validator.py` (`detect_indirect_command_references`), and `scripts/inventory_sp5_catalog.py` (`_detect_skill_license`, `_classify_bundled_resource_license`). Replaced `_BQ_ONE_RE` with `_BQ_PREFIX_RE` and CommonMark column-aware tab expansion so `>\t```sh` expands `\t` to the next 4-column boundary (`>` consumes 1 optional space from the tab stop). Removed the mid-line `"<!--" in rest` shortcut and gated Type-2 HTML comment detection strictly on `after_cols <= 3 and after[after_chars:].startswith("<!--")` (inside list items) or `lead_cols <= cur_base + 3 and rest[lead_chars:].startswith("<!--")`, ending `in_html_comment` on `"-->" in rest`. Checked tilde fences (`~~~foo~~~` in `test_sp5_catalog_import.py`), 4-space indented `<!--`, and single-line `<!-- a --> <!--`.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure text transformation).
  2. Restore, rollback & migration: `not applicable` (stateless parser).
  3. Old binaries / version fences: `not applicable` (internal helper).
  4. Every path to the same invariant: `fixed here` (all Markdown SPDX, restricted clause, `LICENSE*.md`, and notice scans route through `_markdown_fence.strip_markdown_fenced_blocks`).
  5. Concurrency, shutdown & cutoffs: `holds` (single linear scan over lines).
  6. Authority, identity & scope: `holds` (prevents fenced MIT/permissive examples following prose `<!--` or fence info-string `<!--` from promoting an unlicensed `UNKNOWN` skill to `VERIFIED` / `ALLOWED`).
  7. Fail closed at limits & unknown: `fixed here` (4-space indented `    <!--`, mid-line `<!--`, fence info-string `` ```markdown <!-- ``, and single-line `<!-- a --> <!--` no longer suppress subsequent fences, while multiline Type-2 comments still prevent embedded backticks from swallowing later unfenced licenses).
  8. What actually left & to whom: `not applicable` (pure in-memory text stripping).
  9. The world outside the daemon: `holds` (operates purely on UTF-8 decoded bundle bytes).
  10. Evidence & oracles: `fixed here` (`test_r6_markdown_html_comment_see_license_and_entry_integrity_twins` adds negative & positive twins for prose `<!--`, info-string `<!--`, 4-sp `<!--`, `<!-- a --> <!--`, `>\t```sh`, and multiline `<!-- ... -->` + real GPL-3.0).
  11. The document agrees with itself: `fixed here` (documented in `docs/design/sp5-b-license-import-inventory.md` §3.1).

---

### 2. R6-2 — Pure Standalone See-License Pointers, Empty Value Rejection, and Label Length Bounding

- **Invariant:** Deferring a metadata declaration to a local `LICENSE*` file is valid only when the entire declaration is a standalone pointer without additional SPDX identifiers or custom terms, and when an actual root `LICENSE*` file is present in the bundle.
- **Sibling sweep:** Audited `src/superbrain/domain/catalog/_license_evidence.py` (`is_pure_see_license_pointer`, `normalize_license_label`, `_iter_frontmatter_license_tokens`, `has_frontmatter_see_license_pointer`, `parse_frontmatter_license_values`, `extract_manifest_license_values`, `bound_license_label`, `reconcile_bundle_license_bytes`) and `scripts/inventory_sp5_catalog.py` (`_detect_skill_license`, `_resolve_resource_label_set`, `_classify_bundled_resource_license`). Replaced substring `_SEE_LICENSE_FILE_HINTS` with `_PURE_SEE_LICENSE_RE` while keeping narrow `"Proprietary"` normalization for restricted phrases (`"Proprietary. LICENSE.txt has complete terms"`). Preserved exact compound declarations like `"Apache-2.0 (see LICENSE)"`, `"Apache-2.0 WITH LLVM-exception (see LICENSE)"`, and `"Custom-Unapproved (see LICENSE)"` so conflicts/unrecognized labels fail closed. Blocked enclosing pack inheritance in BOTH scanner (`_detect_skill_license`) and importer (`reconcile_bundle_license_bytes`) when `has_frontmatter_see_license_pointer` is True without any local root `LICENSE*` file. Standardized quoted empty scalars (`""` / `''`) and empty list items to `UNRECOGNIZED_LABEL`, and capped compound `spdx_or_label` strings at `256` chars via `bound_license_label`.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure validation/parsing).
  2. Restore, rollback & migration: `holds` (no persisted state mutated; real O6 committed fixtures maintain 0 diff).
  3. Old binaries / version fences: `holds` (schema v1 `LicenseInfo` `<= 256`-char invariant preserved without overflow).
  4. Every path to the same invariant: `fixed here` (frontmatter tokens, manifest walk, scanner `_detect_skill_license`, and importer `reconcile_bundle_license_bytes` share exact pure-pointer & absent-`LICENSE*` rules).
  5. Concurrency, shutdown & cutoffs: `holds` (bounded single-pass helpers).
  6. Authority, identity & scope: `fixed here` (custom/compound declarations cannot vanish behind `"see license"` or inherit parent `MIT`).
  7. Fail closed at limits & unknown: `fixed here` (`missing_referenced_local_license_file` blocks pack fallback; empty quoted YAML scalars fail closed; >256-char conflicting header sets truncate cleanly with `...` under `LicenseInfo` limit).
  8. What actually left & to whom: `holds` (`UNKNOWN_FAIL_CLOSED` / `CONFLICTING` items stay blocked from SP6 public export).
  9. The world outside the daemon: `holds` (validated directly against in-memory bundle bytes).
  10. Evidence & oracles: `fixed here` (`expr-see-license`, `exception-see-license`, `custom-see-pack`, `ptr-missing-local` vs `ptr-has-local`, importer `INHERITED_PACK` pointer rejection, `empty-quoted-scalar`, `empty-list-item`, and `over-256-spdx` twins added, plus live O6 0-diff parity).
  11. The document agrees with itself: `fixed here` (documented in `docs/design/sp5-b-license-import-inventory.md` §3.1).

---

### 3. R6-3 — Narrowed `resolve_conflicted_lesson` Confirmation Re-Binding

- **Invariant:** Any transition activating a `USER_CONFIRMED`-backed lesson under a narrowed `content_digest` must require and bind a matching live confirmation receipt to the new digest so all downstream serving, egress, oracle, reactivation, and merge gates remain mutually consistent.
- **Sibling sweep:** Audited `src/superbrain/domain/lessons/conflict_and_merge.py` (`resolve_conflicted_lesson`, `reactivate_from_suspended`, `merge_lessons`, `evaluate_lesson_lifecycle_oracle`, `send_egress_lesson_batch`), `src/superbrain/domain/lessons/_egress_utils.py` (`rebind_narrowed_confirm_proof`, `evaluate_lesson_egress`), `src/superbrain/domain/lessons/_lifecycle_types.py` (`check_user_confirmed_admission`), `src/superbrain/domain/lessons/lifecycle.py` (`evaluate_serving_eligibility`, `verify_lesson_proof`, `reactivate_from_dormant`), and `docs/design/sp5-c-lesson-lifecycle-oracle.md` (§2 & §4). Added `confirm_approval: _lp.LessonApprovalEvidence | None = None` to `resolve_conflicted_lesson` and extracted `rebind_narrowed_confirm_proof` in `_egress_utils.py`. When narrowing (`target_digest != lesson.content_digest`) a direct or mixed `USER_CONFIRMED` lesson to `ACTIVE`, `resolve_conflicted_lesson` requires a distinct `confirm_approval` (`action="lesson_confirm"`, unique `approval_id`, validated via `validate_approval_tuple` against `(store_id, trust_generation, target_digest)` whether `policy` or explicit parameters are passed), replaces direct pre-narrowing confirmations on `(lesson_id, revision)` with a normalized `APPROVAL_GATE` proof bound to `new_app` (using deterministic 24-hex-char SHA-256 tag matching `OPAQUE_ID_PATTERN`), retains ancestor `merged_from` and empirical proofs, and updates `merge_approval_id` to `approval.approval_id` when previously set.
- **Lens table:**
  1. Crash between durable steps: `holds` (pure function returns atomically updated `(LessonRecord, LessonLedgerEntry)` pair with both receipt IDs recorded in `evidence_refs`).
  2. Restore, rollback & migration: `holds` (`confirm_approval` binds live `(store_id, trust_generation)`; rotating to `trust_generation=2` immediately rejects the narrowed lesson cleanly).
  3. Old binaries / version fences: `holds` (non-narrowed overrides and `TOOL_OBSERVED`-only resolutions remain backward-compatible with `confirm_approval=None`).
  4. Every path to the same invariant: `fixed here` (narrowed `ACTIVE` lesson is admitted by `evaluate_serving_eligibility`, `evaluate_lesson_egress`, `send_egress_lesson_batch`, `reactivate_from_suspended`, `merge_lessons`, and `evaluate_lesson_lifecycle_oracle`).
  5. Concurrency, shutdown & cutoffs: `holds` (pure synchronous transition validation).
  6. Authority, identity & scope: `fixed here` (requires distinct `approve` receipt for conflict override and `lesson_confirm` receipt for narrowed `content_digest`; stale pre-narrowing `merge_approval` is rejected if replayed to oracle).
  7. Fail closed at limits & unknown: `fixed here` (missing/duplicate-ID/wrong-action/wrong-digest `confirm_approval` raises `INVALID_INPUT`).
  8. What actually left & to whom: `holds` (`evaluate_lesson_egress` and `send_egress_lesson_batch` evaluate exact narrowed `applicability` and live proof lineage).
  9. The world outside the daemon: `holds` (pure domain contract).
  10. Evidence & oracles: `fixed here` (`test_r6_resolve_conflicted_narrowing_rebinds_user_confirmed_proofs` tests both direct and merged narrowed `USER_CONFIRMED` lessons, `policy=None` with explicit store/trust args, all 6 downstream paths, gen-2 revocation, stale `m_broad_appr` rejection, and negative `confirm_approval` twins).
  11. The document agrees with itself: `fixed here` (updated `docs/design/sp5-c-lesson-lifecycle-oracle.md` §2 & §4 so `conflicted -> active` reflects `confirm_approval` requirement and `serving_eligible=True` holds).

---

### 4. R6-4 — Symmetric `NOTICEv*` Matching, Pre-`mkdir` Coherence Validation, and Entry Integrity Checks

- **Invariant:** Legal notice detection, coherent multi-file report staging, and verified report loading must enforce symmetric version patterns, validate before filesystem mutation, and enforce per-report catalog identity and closed key schemas.
- **Sibling sweep:** Checked `src/superbrain/domain/catalog/_license_evidence.py` (`_NOTICE_NAME_RE`, `_LICENSE_NAME_RE`), `scripts/inventory_sp5_catalog.py` (`write_inventory_reports`, `_validate_coherent_reports`, `_parse_inventory_entry_from_dict`, `load_verified_inventory_generation`), and `src/superbrain/ports/catalog_import.py` (`LicenseInfo.from_dict`). Updated `_NOTICE_NAME_RE` to `(?:v?\d.*)?` matching `_LICENSE_NAME_RE`; moved `_validate_coherent_reports` strictly ahead of `output_dir.mkdir(parents=True, exist_ok=True)` inside `write_inventory_reports`; added exact `_INVENTORY_ENTRY_KEYS` / `_BUNDLED_RESOURCE_KEYS` set validation and `expected_catalog_kind` checking inside `_parse_inventory_entry_from_dict` invoked with explicit `CatalogKind` per file by `load_verified_inventory_generation`.
- **Lens table:**
  1. Crash between durable steps: `fixed here` (swapped or incoherent reports abort before `output_dir.mkdir` or lock creation).
  2. Restore, rollback & migration: `holds` (committed O6 JSON fixtures match strict key sets and `catalog_kind` cleanly).
  3. Old binaries / version fences: `fixed here` (unexpected extra keys or cross-catalog rows in tampered v1 files fail closed with `INTEGRITY_FAILURE`).
  4. Every path to the same invariant: `fixed here` (`_NOTICE_NAME_RE` matches `_LICENSE_NAME_RE` `v?\d` convention; entry parser enforces exact schema in both `agency_agents` and `local_skills`).
  5. Concurrency, shutdown & cutoffs: `holds` (validation runs synchronously before lock acquisition or on locked read snapshot).
  6. Authority, identity & scope: `fixed here` (`entry.catalog_kind` cannot mismatch enclosing `inventory_agency_agents_v1.json` or `inventory_local_skills_v1.json`).
  7. Fail closed at limits & unknown: `fixed here` (unknown JSON fields in entries or bundled specs fail closed instead of being silently dropped).
  8. What actually left & to whom: `holds` (verified SP6 handoff contains only schema-validated entries).
  9. The world outside the daemon: `holds` (on-disk tampered entry kind or injected key fails even with recomputed digests).
  10. Evidence & oracles: `fixed here` (`noticev2-bad`, `noticev2-ok`, pre-`mkdir` `assert not never_dir.exists()`, swapped-entry `catalog_kind`, and extra-key injection twins in `test_sp5_catalog_import.py`, plus live `load_verified_inventory_generation` pass).
  11. The document agrees with itself: `fixed here` (updated `docs/design/sp5-b-license-import-inventory.md` §3.1 & §4, plus split lenses 1–10 in `r5-fix-note.md` §11).
