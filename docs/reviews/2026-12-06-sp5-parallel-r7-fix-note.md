# SP5 Parallel Work — Round 7 Remediation Fix Note

- **Target Commit:** Round 8 remediation commit on `sp5_parallel_work` (following R7 `52481cc693b5e508255ccad7a956275ac49e0c95`)
- **Review Inputs Closed:** Independent `research` subagent `9dce90dd` R7 review (`R7-1`–`R7-6`)
- **Methodology:** `AGENTS.md` + `skills/review-lens/SKILL.md` (11 individual lens rows per finding)

---

## Summary Table

| Finding ID | Severity | Area | Status |
|---|---|---|---|
| R7-1 | P2 | CommonMark tab list markers (`-\t`), container-bound `<!--` comments, and `<!-->`/`<!--->` end checks | Fixed & tested |
| R7-2 | P2 | `make_bounded_license_info` bounding `spdx_or_label`, `evidence_sources`, `conflicts`, and `obligations` to `<= 256` | Fixed & tested |
| R7-3 | P2 | Unconditional pointer+absent-`LICENSE*` fail-closed parity and bare `license:` YAML scalar detection | Fixed & tested |
| R7-4 | P2 | Post-narrowing `check_policy_admission` enforcement on `resolve_conflicted_lesson` `ACTIVE` outputs | Fixed & tested |
| R7-5 | P3 | Pre-write per-entry `catalog_kind` and `_summarize_entries` validation in `_validate_coherent_reports` | Fixed & tested |
| R7-6 | P3 | Exact `_INVENTORY_REPORT_KEYS` top-level schema check in `load_verified_inventory_generation` | Fixed & tested |

---

## Detailed 3-Part Fix Notes

### 1. R7-1 — Tab List Markers, Container-Bound HTML Comments, and CommonMark `<!-->` End Condition

- **Invariant:** Container-scoped Markdown structures must respect exact tab stop geometry and terminate when their enclosing container closes or when their CommonMark closing delimiter appears anywhere in the opener line.
- **Sibling sweep:** Audited `src/superbrain/domain/catalog/_markdown_fence.py` (`strip_markdown_fenced_blocks`, `_expand_cols_from`, `_peel_blockquotes`, `_leading_cols`), `src/superbrain/domain/catalog/_license_evidence.py`, `src/superbrain/domain/catalog/import_validator.py`, and `scripts/inventory_sp5_catalog.py`. Updated `_LIST_MARKER_RE` to match `[ \t]+` and computed column-aware width via `_expand_cols_from` (`-\t`, `1.\t`, `* \t` open sub-5-col fences while >=5 spaces remain indented code blocks). Added `comment_bq_depth` and `comment_min_indent` container exit guards around `in_html_comment` mirroring fence exit semantics (`c_bq < comment_bq_depth` or dedent past `comment_min_indent`), and checked `"-->" not in` against the full comment line/tail (preserving the `<!--` prefix so CommonMark §4.6 abrupt comments `<!-->` and `<!--->` close on line 1).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure in-memory text transformation).
  2. Restore, rollback & migration: `not applicable` (stateless helper).
  3. Old binaries / version fences: `not applicable` (internal parser helper).
  4. Every path to the same invariant: `fixed here` (unified through `strip_markdown_fenced_blocks` across `SKILL.md`, Markdown `LICENSE*`, and bundled Markdown scans).
  5. Concurrency, shutdown & cutoffs: `holds` (single bounded pass over lines).
  6. Authority, identity & scope: `holds` (prevents fenced permissive SPDX lines behind `-\t`, `> <!--`, `- <!--`, or `<!-->` from being promoted to `VERIFIED` / `ALLOWED`).
  7. Fail closed at limits & unknown: `fixed here` (all four `R7-1` edge cases close HTML comments cleanly and strip inner fenced blocks).
  8. What actually left & to whom: `not applicable` (no outbound I/O).
  9. The world outside the daemon: `holds` (operates purely on decoded bundle `bytes`).
  10. Evidence & oracles: `fixed here` (`test_r7_commonmark_tabs_container_comments_bounds_and_report_validation` tests `-\t```sh`, `1.\t```sh`, `* \t```sh`, `-     ```sh`, `> <!--`, `- <!--`, `<!-->`, `<!--->` vs `> <!--\n> ```\n> -->\n> SPDX-License-Identifier: GPL-3.0`).
  11. The document agrees with itself: `holds` (`sp5-b-license-import-inventory.md` §3.1 CommonMark description remains accurate).

---

### 2. R7-2 — Centralized `<= 256`-Char Bounding Across All `LicenseInfo` Fields

- **Invariant:** All untrusted text strings copied into structured license diagnostic records must satisfy length invariants before record construction so long inputs or valid long bundle paths degrade to typed classifications rather than uncaught validation crashes.
- **Sibling sweep:** Audited every `LicenseInfo(` instantiation via `rg -n` across `src/superbrain/domain/catalog/` and `scripts/inventory_sp5_catalog.py` (found 21 call sites in `inventory_sp5_catalog.py`, 0 unbounded internal constructions in `_license_evidence.py` or `import_validator.py`). Added `make_bounded_license_info` in `_license_evidence.py` capping `spdx_or_label`, every item of `evidence_sources`, every item of `obligations`, and every item of `conflicts` via `bound_license_label` (`<= 256` chars), and switched all 21 `LicenseInfo(...)` calls in `scripts/inventory_sp5_catalog.py` to `make_bounded_license_info(...)`.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (in-memory classification).
  2. Restore, rollback & migration: `holds` (schema v1 `<= 256` field invariants preserved; committed O6 fixtures unaffected).
  3. Old binaries / version fences: `holds` (`LicenseInfo.to_dict` / `from_dict` formats remain valid schema v1).
  4. Every path to the same invariant: `fixed here` (`_detect_skill_license`, `_resolve_resource_label_set`, and `_classify_bundled_resource_license` all construct `LicenseInfo` exclusively through `make_bounded_license_info`).
  5. Concurrency, shutdown & cutoffs: `holds` (`O(n)` string slicing).
  6. Authority, identity & scope: `holds` (capped conflict/unknown statuses stay `UNKNOWN` / `CONFLICTING` / `RESTRICTED`, never relaxed).
  7. Fail closed at limits & unknown: `fixed here` (277-char single SPDX label, MIT + 277-char conflict, and valid ~238-char nested `NOTICE.txt` path all fail closed without raising `INVALID_INPUT`).
  8. What actually left & to whom: `holds` (no secrets introduced).
  9. The world outside the daemon: `holds` (handles valid long OS bundle paths safely).
  10. Evidence & oracles: `fixed here` (`single-oversized`, `conflict-oversized`, and `long-notice-path` twins in `test_sp5_catalog_import.py`).
  11. The document agrees with itself: `holds` (`sp5-b-license-import-inventory.md` §3.1 matches behavior).

---

### 3. R7-3 — Scanner/Importer Parity on Standalone See-License Pointers & Bare Empty `license:` Keys

- **Invariant:** A declaration that explicitly defers to an unprovided local license file or leaves its YAML key bare/empty cannot accept fallback sibling evidence or pack inheritance regardless of other files in the bundle.
- **Sibling sweep:** Audited `src/superbrain/domain/catalog/_license_evidence.py` (`_iter_frontmatter_license_tokens`, `parse_frontmatter_license_values`, `has_frontmatter_see_license_pointer`, `reconcile_bundle_license_bytes`) and `scripts/inventory_sp5_catalog.py` (`_detect_skill_license`). Updated `_iter_frontmatter_license_tokens` to emit `(True, "")` whenever `in_lic_block` closes (on next key or frontmatter EOF) without yielding any non-comment items (`license:\nauthor: alice`). Moved `has_frontmatter_see_license_pointer(skill_md_text) and not local_lic_items` inside `_detect_skill_license` ahead of agency/pack fallback so missing local `LICENSE*` unconditionally appends `missing_referenced_local_license_file` + `UNRECOGNIZED_LABEL` (`observations`), matching `reconcile_bundle_license_bytes` fail-closed parity even with `package.json`, list siblings, or body SPDX headers.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure classification).
  2. Restore, rollback & migration: `holds` (0 real O6 skills use bare empty `license:` or pointer without local `LICENSE*`; O6 parity verified 0 diff).
  3. Old binaries / version fences: `holds` (`InventoryEntry` schema v1 preserved).
  4. Every path to the same invariant: `fixed here` (`_detect_skill_license` and `reconcile_bundle_license_bytes` both fail closed with `missing_referenced_local_license_file` whenever a pure pointer lacks a root `LICENSE*`).
  5. Concurrency, shutdown & cutoffs: `holds` (single pass over tokens/files).
  6. Authority, identity & scope: `fixed here` (bare `license:` and missing-target pointers cannot inherit parent pack `MIT`).
  7. Fail closed at limits & unknown: `fixed here` (`ptr-with-pkg`, `ptr-with-list`, `ptr-with-body`, and `bare-empty-lic` all classify `UNKNOWN_FAIL_CLOSED`).
  8. What actually left & to whom: `holds` (blocked from `sp6_public_export_eligible`).
  9. The world outside the daemon: `holds` (verified strictly against local bundle contents).
  10. Evidence & oracles: `fixed here` (scanner + `validate_import_candidate` twins verify `ptr-with-pkg`, `ptr-with-list`, `ptr-with-body`, and `bare-empty-lic`).
  11. The document agrees with itself: `holds` (`sp5-b-license-import-inventory.md` §3.1 standalone pointer contract holds unconditionally).

---

### 4. R7-4 — Post-Narrowing Policy Admission Guard in `resolve_conflicted_lesson`

- **Invariant:** No transition may emit `LessonState.ACTIVE` until the post-mutation `LessonRecord` (`content_digest`, `applicability`, `proof_lineage`, `provenance`) passes live policy admission, quarantine, and approval checks.
- **Sibling sweep:** Audited all `LessonState.ACTIVE` transition emitters across `src/superbrain/domain/lessons/`: `activate_checked` (`_egress_utils.py` — checks candidate with final `policy` after fields are fixed), `reactivate_from_suspended` (`conflict_and_merge.py` — does not mutate `content_digest`/`applicability`), and `resolve_conflicted_lesson` (`conflict_and_merge.py`). Added `_lc.check_policy_admission(updated, policy=policy, merge_approval=post_merge_appr)` inside `resolve_conflicted_lesson` strictly after building `updated` (so narrowed `target_digest` in `policy.quarantined_digests` raises `BrainError(INVALID_INPUT, "ineligible_policy_quarantined")`).
- **Lens table:**
  1. Crash between durable steps: `holds` (pure function raises before returning updated `(LessonRecord, LessonLedgerEntry)`).
  2. Restore, rollback & migration: `holds` (checks both pre-existing and post-narrowing policy state).
  3. Old binaries / version fences: `holds` (transition signature and ledger structure preserved).
  4. Every path to the same invariant: `fixed here` (all 3 `ACTIVE`-emitting transitions in lessons domain check post-update admission).
  5. Concurrency, shutdown & cutoffs: `holds` (synchronous pure check).
  6. Authority, identity & scope: `fixed here` (`TOOL_OBSERVED`, direct `USER_CONFIRMED`, and merged `USER_CONFIRMED` lessons cannot transition to `ACTIVE` on a quarantined narrowed `target_digest`).
  7. Fail closed at limits & unknown: `fixed here` (`ineligible_policy_quarantined` fails closed before returning `ACTIVE`).
  8. What actually left & to whom: `holds` (cannot mark a quarantined narrowed digest `conflict_review_passed=True`).
  9. The world outside the daemon: `holds` (pure domain contract).
  10. Evidence & oracles: `fixed here` (`test_r7_resolve_conflicted_narrowing_post_quarantine_fail_closed` tests negative/positive twins across `TOOL_OBSERVED`, direct `USER_CONFIRMED`, and merged `USER_CONFIRMED`).
  11. The document agrees with itself: `fixed here` (`sp5-c-lesson-lifecycle-oracle.md:131` statement on `resolve_conflicted_lesson` enforcing `quarantined_digests` before `active` now holds unconditionally).

---

### 5. R7-5 & R7-6 — Pre-Write Report Summary/Entry Kind Validation & Top-Level Report Key Checking

- **Invariant:** Multi-file report writers and readers must enforce closed JSON schemas and exact entry-to-summary/catalog identity invariants before filesystem mutation and before returning verified payloads.
- **Sibling sweep:** Checked `scripts/inventory_sp5_catalog.py` (`_validate_coherent_reports`, `write_inventory_reports`, `_parse_inventory_entry_from_dict`, `load_verified_inventory_generation`). Updated `_validate_coherent_reports` to reject per-entry `catalog_kind` mismatches and diverged `agency_report.summary` / `local_report.summary` dicts prior to `output_dir.mkdir`, and added exact `_INVENTORY_REPORT_KEYS` checking to `load_verified_inventory_generation` for both `inventory_agency_agents_v1.json` and `inventory_local_skills_v1.json` (`decisions_doc` already compared `== expected_dec`).
- **Lens table:**
  1. Crash between durable steps: `fixed here` (`_validate_coherent_reports` fails before `output_dir.mkdir` or temp file creation).
  2. Restore, rollback & migration: `holds` (O6 committed reports match exact `_INVENTORY_REPORT_KEYS` and entry summaries cleanly).
  3. Old binaries / version fences: `fixed here` (rogue top-level keys in v1 reports fail closed with `INTEGRITY_FAILURE`).
  4. Every path to the same invariant: `fixed here` (enforced symmetrically on write `_validate_coherent_reports` and read `load_verified_inventory_generation`).
  5. Concurrency, shutdown & cutoffs: `holds` (in-memory pre-write check + locked read check).
  6. Authority, identity & scope: `fixed here` (forged summary counters or mismatched entry catalog kinds cannot publish).
  7. Fail closed at limits & unknown: `fixed here` (unknown top-level keys raise `INTEGRITY_FAILURE`).
  8. What actually left & to whom: `holds` (verified SP6 consumers receive exact closed-schema reports).
  9. The world outside the daemon: `holds` (tampered top-level keys with recomputed `source_report_digests` are rejected).
  10. Evidence & oracles: `fixed here` (twins in `test_sp5_catalog_import.py` verify pre-`mkdir` abort on bad summary/entry kind and rejection of rogue top-level key).
  11. The document agrees with itself: `holds` (`sp5-b-license-import-inventory.md` §4 contract aligns with writer and reader validation).
