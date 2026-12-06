# SP5 Parallel Work — Round 5 Remediation Fix Note

- **Target Commit:** Round 6 remediation commit on `sp5_parallel_work` (following R5 `6ce4669d005b9e0c6c8a1db768e4eeea0751f909`)
- **Review Inputs Closed:** Codex CLI R5 (`codex-sp5-review-r5.md`: `R5-1`–`R5-9`) and independent `research` subagent R5 (`F1`–`F4`)
- **Methodology:** `AGENTS.md` + `skills/review-lens/SKILL.md` (11 lenses per finding)

---

## Summary Table

| Finding ID | Severity | Area | Status |
|---|---|---|---|
| Codex R5-1 | P1 | Legal filename matching, `NOTICE.*.json` scan, frontmatter/manifest parsing, fence stripping | Fixed & tested |
| Subagent F1 | P2 | CommonMark nested-list dedent, HTML comments, blockquote depth, tab expansion | Fixed & tested |
| Codex R5-2 | P1 | Scanner/importer bundled-resource notice parity & `bundle_files` single-read binding | Fixed & tested |
| Codex R5-3 | P2 | `run_conflict_review` universal proof check & zero-overlap / peer / same-epoch live policy guards | Fixed & tested |
| Codex R5-4 | P2 | Fail-closed mixed `USER_CONFIRMED` proofs before empirical fallback & foreign-branch merge rejection | Fixed & tested |
| Codex R5-5 | P2 | Live `USER_CONFIRMED` & `merge_approval` / `merge_approvals` admission across serving/egress/oracle/resolve/reactivate | Fixed & tested |
| Codex R5-6 | P2 | `load_verified_inventory_generation` entry validation & full summary/decisions re-derivation | Fixed & tested |
| Codex R5-7 | P2 | Target-dir `.inventory_sp5_catalog.lock` (independent of `TEMP`/`TMP`, resolved dir, in-process `finally` cleanup) | Fixed & tested |
| Codex R5-8 | P3 | Design docs & twin coverage aligned with scanner/lifecycle contracts and honest lock semantics | Fixed & tested |
| Codex R5-9 / Subagent F4 | P3 | Deterministic Jev concurrency cancellation synchronization (no sleep) + slot-cap contention & parallel twin | Fixed & tested |
| Subagent F2 | P3 | Order-independent `chosen_restricted` superstring selection for 3+ restricted labels | Fixed & tested |
| Subagent F3 | P3 | Pre-write `catalog_kind` validation inside `_validate_coherent_reports` | Fixed & tested |

---

## Detailed 3-Part Fix Notes

### 1. Codex R5-1 — Generalized Legal Artifact Coverage, Frontmatter/Manifest Parsing, and Scanner-Importer Byte Reconciliation

- **Invariant:** Every machine-readable and prose license declaration within an inert skill bundle must be parsed and reconciled against exact hashed bytes using non-bypassable filename patterns and structured field traversal without allowing formatting, suffix, or duplicate-key variants to suppress restricted clauses.
- **Sibling sweep:** Checked `src/superbrain/domain/catalog/_license_evidence.py` (`_LICENSE_NAME_RE`, `_NON_LEGAL_SUFFIXES`, `_SEE_LICENSE_FILE_HINTS`, `parse_frontmatter_license_values`, `extract_manifest_license_values`, `reconcile_bundle_license_bytes`), `src/superbrain/domain/catalog/_markdown_fence.py`, `src/superbrain/domain/catalog/import_validator.py` (`validate_import_candidate`), and `scripts/inventory_sp5_catalog.py` (`_detect_skill_license`, `_classify_bundled_resource_license`). Generalized `"complete terms in license"` so valid see-license pointers (`Complete terms in LICENSE.txt`, `Complete terms in LICENSEv2`, `See LICENSE`) defer to local `LICENSE*` without triggering false unrecognized conflicts, while empty list elements / non-hint unrecognized strings still fail closed. `_LICENSE_NAME_RE` and `_NOTICE_NAME_RE` cover versioned stems (`COPYINGv3`, `LICENSEv2`), and `.json` is excluded from `_NON_LEGAL_SUFFIXES` so `NOTICE.vendor.json` reaches full legal scanning in both scanner and importer.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure in-memory parsing of hashed bundle bytes).
  2. Restore, rollback & migration: `holds` (no durable state mutated; bundle digests still bind all resource bytes).
  3. Old binaries / version fences: `holds` (outputs remain `CatalogInventoryReport`/`LicenseInfo` schema v1).
  4. Every path to the same invariant: `fixed here` (aligned frontmatter duplicate/list/block YAML, recursive JSON manifest `license`/`licenses`, versioned `LICENSEv*`/`COPYINGv*`, `NOTICE.*.json`, and CommonMark fence stripping across scanner and importer).
  5. Concurrency, shutdown & cutoffs: `holds` (bounded iterative traversal over caller-supplied `bytes`).
  6. Authority, identity & scope: `holds` (frontmatter/manifest metadata can narrow or conflict, never override restricted/unrecognized byte evidence).
  7. Fail closed at limits & unknown: `fixed here` (malformed JSON manifests, empty list entries, structured non-SPDX fields, and conflicting duplicate frontmatter keys emit `__UNRECOGNIZED__` / `CONFLICTING`).
  8. What actually left & to whom: `holds` (no outbound secrets or local paths added to `LicenseInfo`).
  9. The world outside the daemon: `fixed here` (all checks consume in-memory bytes without executing scripts or parsing YAML via dynamic tags).
  10. Evidence & oracles: `fixed here` (`test_r5_scanner_commonmark_legal_files_parity_tamper_and_cross_process_lock` adds positive & negative twins for `COPYINGv3`, `LICENSEv2`, `NOTICE.vendor.json`, duplicate frontmatter keys, `package.json` arrays/dicts, and importer rejection parity; live O6 fixture parity verified at 0 diff).
  11. The document agrees with itself: `fixed here` (updated `docs/design/sp5-b-license-import-inventory.md` §3.1).

---

### 2. Subagent F1 — CommonMark Fenced Block, Blockquote Depth, HTML Comment, and Nested-List Dedent Handling

- **Invariant:** Markdown fenced-code stripping must follow CommonMark container boundaries (HTML comments, blockquote depth, tab stops to 4-column boundaries, and nested-list indent stacks) so neither nested closing markers nor comment-embedded backticks hide unfenced legal clauses outside the fence.
- **Sibling sweep:** Checked `src/superbrain/domain/catalog/_markdown_fence.py` (`strip_markdown_fenced_blocks`), `src/superbrain/domain/catalog/_license_evidence.py` (`extract_spdx_headers`, `reconcile_bundle_license_bytes`), `src/superbrain/domain/catalog/import_validator.py` (`detect_indirect_command_references`), and `scripts/inventory_sp5_catalog.py` (`_detect_skill_license`, `_classify_bundled_resource_license`). Both `extract_spdx_headers` and `detect_body_restricted_labels` scan the stripped Markdown output uniformly for `SKILL.md`, Markdown `LICENSE*` files, and `.md`/`.markdown` assets.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure text transformation).
  2. Restore, rollback & migration: `not applicable` (stateless helper).
  3. Old binaries / version fences: `not applicable` (internal parser helper).
  4. Every path to the same invariant: `fixed here` (`strip_markdown_fenced_blocks` extracted to `_markdown_fence.py` and shared by `_license_evidence.py`, `import_validator.py`, and `scripts/inventory_sp5_catalog.py`).
  5. Concurrency, shutdown & cutoffs: `holds` (single linear pass over lines).
  6. Authority, identity & scope: `holds` (cannot widen license rights; ensures unfenced legal notices/clauses cannot be hidden inside comment or container tricks).
  7. Fail closed at limits & unknown: `fixed here` (HTML comments keep inner text intact without allowing `` ``` `` inside comments to consume the rest of the document; `max_depth=fence_bq_depth` prevents deeper `> > ```` ` markers from closing outer fences; `list_indents` stack pops properly on dedent).
  8. What actually left & to whom: `not applicable` (no outbound I/O).
  9. The world outside the daemon: `holds` (operates purely on decoded UTF-8 `bytes`).
  10. Evidence & oracles: `fixed here` (tested with `dedent-gpl`, `comment-unclosed-gpl`, and `fenced-mit-v2` covering HTML comments, root + blockquote ```` ```` ```` markers, and list-tab `\t```sh`).
  11. The document agrees with itself: `fixed here` (documented in `sp5-b-license-import-inventory.md` §3.1).

---

### 3. Codex R5-2 — Scanner/Importer Notice-Coverage Parity and Single-Read `bundle_files` Binding

- **Invariant:** A skill bundle classified from a content snapshot must evaluate every license and notice check from that exact hashed byte snapshot using identical notice-satisfaction criteria across both inventory scanner and import validator.
- **Sibling sweep:** Checked `scripts/inventory_sp5_catalog.py` (`_build_entry`, `_detect_skill_license`, `_classify_bundled_resource_license`) and `src/superbrain/domain/catalog/import_validator.py` / `_license_evidence.py` (`reconcile_bundle_license_bytes`). `_detect_skill_license` now accepts `bundle_files` from `_collect_bundle_files` (never re-opening local `LICENSE*` or manifest files after hashing), and `bundled_resource_requires_license_review` is evaluated in `_build_entry` only after all queued notice files populate `verified_notice_labels` (using `differing_verified_assets` + `ATTRIBUTION_OR_NOTICE_LICENSES` parity). Notice parent-directory enclosing `LICENSE` inheritance still walks ancestors only when local bundle evidence is absent.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (in-memory bundle inspection).
  2. Restore, rollback & migration: `not applicable` (read-only classification).
  3. Old binaries / version fences: `holds` (existing `InventoryEntry` JSON schema v1 preserved; 0 diff on O6 committed fixtures).
  4. Every path to the same invariant: `fixed here` (local `LICENSE*` and manifest files inside the skill root use `bundle_files` bytes; `bundled_resource_requires_license_review` matches `validate_import_candidate` notice checks).
  5. Concurrency, shutdown & cutoffs: `holds` (bounded single pass over `bundle_files`).
  6. Authority, identity & scope: `holds` (`0BSD` skill + `Apache-2.0` bundled asset stays blocked from `sp6_public_export_eligible` without `NOTICE-apache.txt` and becomes eligible with verified `NOTICE-apache.txt`).
  7. Fail closed at limits & unknown: `fixed here` (missing notice for conditional differing asset always flags `bundled_resource_requires_license_review` and `needs_decision=True`).
  8. What actually left & to whom: `holds` (`sp6_public_export_eligible` aligns 1-to-1 with `ScopeKind.PUBLIC` gate).
  9. The world outside the daemon: `fixed here` (eliminates TOCTOU drift between `_collect_bundle_files` hash and `_detect_skill_license` classification).
  10. Evidence & oracles: `fixed here` (`zbsd-no-notice` vs `zbsd-with-notice` scanner+importer parity twins + `_detect_skill_license(..., bundle_files=...)` overriding stale disk `LICENSE` test).
  11. The document agrees with itself: `fixed here` (updated `sp5-b-license-import-inventory.md` §3.1).

---

### 4. Subagent F2 — Order-Independent Superstring Restricted Label Selection

- **Invariant:** Selecting the canonical representation of multiple restricted license labels must be commutative with respect to filesystem traversal or declaration order.
- **Sibling sweep:** Checked `scripts/inventory_sp5_catalog.py` (`_detect_skill_license` and `_resolve_resource_label_set`) and `src/superbrain/domain/catalog/_license_evidence.py` (`reconcile_bundle_license_bytes`). `_resolve_resource_label_set` and `_detect_skill_license` both sort restricted labels deterministically (`(len(s), s)`) and retain the longest label only if every other label is a case-folded substring of it, otherwise joining `sorted(set(...))`.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure string normalization).
  2. Restore, rollback & migration: `not applicable` (stateless helper).
  3. Old binaries / version fences: `holds` (all restricted labels remain `LicenseStatus.RESTRICTED`).
  4. Every path to the same invariant: `fixed here` (symmetric logic in `_detect_skill_license` and `_resolve_resource_label_set`).
  5. Concurrency, shutdown & cutoffs: `holds` (deterministic `O(n log n)` sort over small label sets).
  6. Authority, identity & scope: `holds` (`RESTRICTED` status and `RightClassification.RESTRICTED` preserved regardless of label string order).
  7. Fail closed at limits & unknown: `holds` (disjoint restricted sets join all labels rather than dropping any).
  8. What actually left & to whom: `holds` (canonical SPDX-normalized labels only).
  9. The world outside the daemon: `holds` (independent of OS directory enumeration order).
  10. Evidence & oracles: `fixed here` (`multi-res-a` vs `multi-res-b` 3-label `[CC-BY-NC-4.0, GPL-3.0, GPL-3.0-or-later]` permutation test).
  11. The document agrees with itself: `fixed here` (`sp5-b-license-import-inventory.md` §3.1).

---

### 5. Subagent F3 — Pre-Write `catalog_kind` Validation in Report Serialization

- **Invariant:** Coherent report publication must reject semantically invalid or swapped report kinds before creating any directory entries or temporary files on disk.
- **Sibling sweep:** Checked `scripts/inventory_sp5_catalog.py` (`_validate_coherent_reports`, `write_inventory_reports`, `load_verified_inventory_generation`, `verify_inventory_generation`) and `src/superbrain/domain/catalog/_report_types.py`. `_validate_coherent_reports` now verifies `agency_report.catalog_kind is CatalogKind.AGENCY_AGENTS` and `local_report.catalog_kind is CatalogKind.LOCAL_SKILLS` immediately before lock acquisition and file staging, and `_load_verified_payloads` enforces the same `catalog_kind` checks on read.
- **Lens table:**
  1. Crash between durable steps: `holds` (validation runs strictly before creating target directory or temp files).
  2. Restore, rollback & migration: `holds` (pre-existing target files stay untouched when swapped reports are passed).
  3. Old binaries / version fences: `holds` (`CatalogKind` enums checked against schema v1 report format).
  4. Every path to the same invariant: `fixed here` (validated both pre-write in `_validate_coherent_reports` and post-read in `verify_inventory_generation` / `load_verified_inventory_generation`).
  5. Concurrency, shutdown & cutoffs: `holds` (fast in-memory check before acquiring lock).
  6. Authority, identity & scope: `holds` (prevents `agency_agents` pack metadata masquerading as `local_skills` or vice versa).
  7. Fail closed at limits & unknown: `fixed here` (raises `BrainError(ErrorCode.INTEGRITY_FAILURE)`).
  8. What actually left & to whom: `holds` (nothing written on failure).
  9. The world outside the daemon: `holds` (empty target dir verified untouched on failure).
  10. Evidence & oracles: `fixed here` (swapped `local_r5`/`agency_rep` call raises `INTEGRITY_FAILURE` with empty output directory).
  11. The document agrees with itself: `fixed here` (noted in `sp5-b-license-import-inventory.md` §4 & §5).

---

### 6. Codex R5-6 — Full Entry Validation and Summary/Decisions Re-Derivation on Verified Generation Load

- **Invariant:** Consuming a multi-file report generation must verify internal consistency of every entry, derived counter, and derived decision group from parsed bytes rather than trusting self-consistent file hashes alone.
- **Sibling sweep:** Checked `scripts/inventory_sp5_catalog.py` (`_parse_license_info_from_dict`, `_parse_inventory_entry_from_dict`, `verify_inventory_generation`, `load_verified_inventory_generation`, `_summarize_entries`, `_build_decisions_report`). `load_verified_inventory_generation` parses all `agency_agents` and `local_skills` entries, recomputes both `summary` dicts via `_summarize_entries`, reconstructs the expected decisions payload via `_build_decisions_report`, and verifies exact structural equality with the parsed JSON documents inside the generation lock. Also verified `verify_inventory_generation` continues returning verified SHA-256 digests and calls clean digest/timestamp/schema checks.
- **Lens table:**
  1. Crash between durable steps: `holds` (read holds target lock and inspects a single coherent generation snapshot).
  2. Restore, rollback & migration: `holds` (recomputing summaries/decisions catches partial rollback or mixed-generation snapshots).
  3. Old binaries / version fences: `fixed here` (unlinked or syntactically tampered v1 reports fail closed with `INTEGRITY_FAILURE`).
  4. Every path to the same invariant: `fixed here` (same `_summarize_entries` and `_build_decisions_report` functions enforce writer/reader bijection).
  5. Concurrency, shutdown & cutoffs: `holds` (runs under target lock on already-read immutable byte buffers).
  6. Authority, identity & scope: `holds` (validates `portable_source_id`, `LicenseInfo`, `RightClassification`, `needs_decision`, and `sp6_public_export_eligible` types/ranges).
  7. Fail closed at limits & unknown: `fixed here` (any schema drift, missing field, wrong summary count, or mismatched decision group raises `BrainError(INTEGRITY_FAILURE)`).
  8. What actually left & to whom: `holds` (downstream SP6 consumers receive verified dicts matching re-derived entries).
  9. The world outside the daemon: `fixed here` (recomputed `source_report_digests` on tampered JSON bytes are rejected).
  10. Evidence & oracles: `fixed here` (positive clean load vs negative tampered-`total_entries` with recomputed `source_report_digests` twin in `test_sp5_catalog_import.py`, plus live `load_verified_inventory_generation(Path('docs/notes/sp5-fixtures'))` verification).
  11. The document agrees with itself: `fixed here` (documented in `sp5-b-license-import-inventory.md` §4).

---

### 7. Codex R5-7 — Target-Directory Publish Lock Independent of `TEMP`/`TMP`

- **Invariant:** Inter-process serialization guarding writes to a directory must place its OS lock anchor inside the canonical resolved target directory itself rather than per-process temporary directories.
- **Sibling sweep:** Checked `scripts/inventory_sp5_catalog.py` (`_inventory_publish_lock`, `write_inventory_reports`, `verify_inventory_generation`, `load_verified_inventory_generation`). All publish/verify/load functions resolve `output_dir.resolve()` once (`resolved_dir`), serialize threads via an in-process per-`resolved_dir` `threading.Lock`, and hold an OS file lock on `resolved_dir / ".inventory_sp5_catalog.lock"` (`msvcrt.locking` on Windows / `fcntl.flock` with inode verification loop on POSIX). Cleanup of `.inventory_sp5_catalog.lock` is best-effort in-process `finally` stack-unwinding cleanup (does not recover a leftover file after abrupt `SIGKILL`/process termination, which `os.open`/`flock` or Windows byte-range lock on reuse handles cleanly while normal exit unlinks it).
- **Lens table:**
  1. Crash between durable steps: `holds` (lock protects atomic temp staging + `os.replace`; data files stay consistent even if a lockfile lingers after hard kill, and Windows/POSIX re-lock on reopen cleanly).
  2. Restore, rollback & migration: `holds` (lockfile carries no durable domain state; excluded from report outputs).
  3. Old binaries / version fences: `not applicable` (internal writer/reader coordination artifact).
  4. Every path to the same invariant: `fixed here` (`write_inventory_reports`, `verify_inventory_generation`, and `load_verified_inventory_generation` all share `_inventory_publish_lock(resolved_dir)`).
  5. Concurrency, shutdown & cutoffs: `fixed here` (combined `threading.Lock` + OS file lock prevents both intra-process descriptor aliasing and cross-process races across differing `TEMP`/`TMP`).
  6. Authority, identity & scope: `holds` (`resolved_dir` prevents symlink/relative-path alias split).
  7. Fail closed at limits & unknown: `holds` (non-reentrant timeout/IO failures are not silently ignored).
  8. What actually left & to whom: `holds` (`git status --short` stays clean of `.lock` files on normal runs via in-process `finally` unlink).
  9. The world outside the daemon: `fixed here` (tested across two real OS subprocesses with distinct `TMP`/`TEMP` env vars plus a concurrent verified reader thread).
  10. Evidence & oracles: `fixed here` (2-subprocess `Popen` + reader thread test confirms 0 reader errors, final valid generation, and `.inventory_sp5_catalog.lock` cleanup).
  11. The document agrees with itself: `fixed here` (documented honestly in `sp5-b-license-import-inventory.md` §4 & §5).

---

### 8. Codex R5-3 — Universal Proof Check & Live Policy / Peer Guards in Conflict Review

- **Invariant:** No candidate lesson may advance to active Conflict Review clearance unless its own proof binds the current policy context AND live policy, trust generation, store identity, and all overlapping peers remain admitted up through final activation.
- **Sibling sweep:** Checked `src/superbrain/domain/lessons/conflict_and_merge.py` (`run_conflict_review`, `evaluate_lesson_lifecycle_oracle`, `resolve_conflicted_lesson`, `reactivate_from_suspended`) and `src/superbrain/domain/lessons/_egress_utils.py` (`verify_live_review_guard`, `activate_checked`, `read_live_policy`). Removed the `USER_CONFIRMED`/`merge_approval` condition so `verify_lesson_proof` runs unconditionally inside `run_conflict_review`; added `verify_live_review_guard` checks on zero-overlap local activation (`require_jev_egress=False`), per-iteration overlap loop, and final pre-activation check across **all** `overlapping` peers (`require_jev_egress=True`), explicitly checking same-epoch `store_id` and `trust_generation` drift (`rules_overlap_trust_context_changed` / `not_run_trust_context_changed`). Active peers pass `require_merge_approval=False` when filtering `overlapping` so valid owner-approved merged peers remain visible for conflict checking while still enforcing digest, quarantine, tombstone, owner, store, and trust-generation admission.
- **Lens table:**
  1. Crash between durable steps: `holds` (returns immutable `ConflictReviewResult` + `LessonTransitionResult` pair).
  2. Restore, rollback & migration: `fixed here` (`store_id` and `trust_generation` mutations in same `policy_epoch` now block zero-overlap, mid-loop, and pre-activation paths).
  3. Old binaries / version fences: `holds` (preserves transition table state invariants).
  4. Every path to the same invariant: `fixed here` (zero-overlap path, per-peer check loop, and all-peer pre-activation guard share `verify_live_review_guard`).
  5. Concurrency, shutdown & cutoffs: `fixed here` (`policy_provider` is re-read at entry, zero-overlap exit, before every `check_conflict`, and before final `activate_checked`).
  6. Authority, identity & scope: `fixed here` (unverified `TOOL_OBSERVED` and tampered-digest candidates fail `verify_lesson_proof` before activation even with 0 overlaps).
  7. Fail closed at limits & unknown: `fixed here` (unavailable policy, `None` verdict, `BrainError`, epoch/trust drift, and quarantined peer #1 all hold at `PENDING_CONFLICT_CHECK`).
  8. What actually left & to whom: `holds` (egress checks still run before every `check_conflict` invocation).
  9. The world outside the daemon: `holds` (live `policy_provider` models external policy store revocation between calls).
  10. Evidence & oracles: `fixed here` (`test_r5_conflict_review_guards_mixed_and_foreign_proofs_and_merge_approval_gates` tests unverified tool proof vs positive twin, 4 zero-overlap live mutations, same-epoch `trust_generation` mid-loop stop, and peer #1 quarantine at final pre-activation check).
  11. The document agrees with itself: `fixed here` (documented in `sp5-c-lesson-lifecycle-oracle.md` §4).

---

### 9. Codex R5-4 — Fail Closed on Invalid Mixed `USER_CONFIRMED` & Foreign-Branch Proofs

- **Invariant:** A lesson or merge combining empirical observations with user-confirmed or ancestor evidence cannot fall back to empirical sufficiency when any non-superseded branch confirmation is stale, unapproved, or foreign to the lesson's provenance.
- **Sibling sweep:** Checked `src/superbrain/domain/lessons/lifecycle.py` (`verify_lesson_proof`, `_verify_user_confirmed_proof`), `src/superbrain/domain/lessons/_lifecycle_types.py` (`check_user_confirmed_admission`), and `src/superbrain/domain/lessons/conflict_and_merge.py` (`_parent_confirmed_keys`, `merge_lessons`). `verify_lesson_proof` now fails closed immediately on `not direct_uc_valid and uc_failures` *before* checking `is_proposed` (`WORLD`/`SUCCESSFUL_STRATEGY`) or `tool_keys` (`BUGFIX`/`verified_tool_observed`). `check_user_confirmed_admission` runs whenever `lesson.source is EvidenceSource.USER_CONFIRMED` OR any proof in `proof_lineage` is `USER_CONFIRMED` (catching mixed `TOOL_OBSERVED`-labeled lessons carrying stale ancestors). `_parent_confirmed_keys` records `"rejected_foreign_branch_proof"` whenever `target_digest is None`, and `merge_lessons` validates every parent proof against `combined_targets` (`_collect_subject_targets((lesson_a, lesson_b))`), raising `INVALID_INPUT` on any foreign-branch empirical or confirmed proof while preserving shared proofs between the two merge parents.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure oracle verification).
  2. Restore, rollback & migration: `fixed here` (stale `trust_generation` on an ancestor `USER_CONFIRMED` proof cannot be laundered via `TOOL_OBSERVED` proofs).
  3. Old binaries / version fences: `holds` (`merged_from` binding preserves existing provenance tuples).
  4. Every path to the same invariant: `fixed here` (`verify_lesson_proof`, `check_policy_admission`, `_parent_confirmed_keys`, and `merge_lessons` all reject stale/foreign proofs).
  5. Concurrency, shutdown & cutoffs: `holds` (synchronous bounded checks).
  6. Authority, identity & scope: `fixed here` (foreign-branch proofs never silently dropped; fresh direct `lesson_confirm` at current `trust_generation` on `DORMANT` reactivation remains admitted cleanly).
  7. Fail closed at limits & unknown: `fixed here` (missing `merged_from` entry or digest conflict raises/returns rejection).
  8. What actually left & to whom: `holds` (disqualified lessons cannot be stamped active/eligible).
  9. The world outside the daemon: `holds` (no external mutations).
  10. Evidence & oracles: `fixed here` (`ver_mix_stale` vs `ver_mix_ok`, foreign `USER_CONFIRMED` on active & dormant parents, and foreign `TOOL_OBSERVED` merge twins added).
  11. The document agrees with itself: `fixed here` (documented in `sp5-c-lesson-lifecycle-oracle.md` §4).

---

### 10. Codex R5-5 — Live `merge_approval` / `merge_approvals` Admission Across Serving, Egress, Oracle, Resolve, and Reactivate

- **Invariant:** Every serving, egress, batch dispatch, conflict-resolution, suspended-reactivation, and oracle assessment path must re-verify live store/trust binding, subject digest integrity, and owner merge approval whenever an active/resolving lesson relies on ancestor user-confirmed provenance.
- **Sibling sweep:** Checked `src/superbrain/domain/lessons/_lifecycle_types.py` (`check_user_confirmed_admission`), `src/superbrain/domain/lessons/lifecycle.py` (`check_policy_admission`, `evaluate_serving_eligibility`, `reactivate_from_dormant`), `src/superbrain/domain/lessons/_egress_utils.py` (`evaluate_lesson_egress`, `activate_checked`, `filter_egress_batch`), and `src/superbrain/domain/lessons/conflict_and_merge.py` (`run_conflict_review`, `resolve_conflicted_lesson`, `reactivate_from_suspended`, `evaluate_lesson_lifecycle_oracle`, `send_egress_lesson_batch`). `check_user_confirmed_admission` validates full `(action, owner_id, lesson_id, lesson_revision, content_digest, store_id, trust_generation)` on direct confirmations and every ancestor `uc_p`, checks `store_id`/`trust_generation` before `merge_approval` presence (preserving `"rejected_stale_trust_generation"` precedence on batch exclusion when generation rotates), enforces `merge_rule_status == "owner_approved"` and `merge_approval` matching `merge_approval_id` when `require_merge_approval=True`, and `evaluate_lesson_lifecycle_oracle` gates `serving_eligibility` / `egress_eligibility` to `False` if `not proof_res.verified`.
- **Lens table:**
  1. Crash between durable steps: `holds` (pure admission decision before transition/send).
  2. Restore, rollback & migration: `fixed here` (checks `store_id` and `trust_generation` on both direct `lesson_confirm`, ancestor `uc_p`, and `merge_approval` `approve` receipt).
  3. Old binaries / version fences: `holds` (`merge_approval=None` default keeps existing non-merged and `TOOL_OBSERVED` callers compatible while failing closed on unreceipted merged `USER_CONFIRMED`).
  4. Every path to the same invariant: `fixed here` (covered `evaluate_serving_eligibility`, `evaluate_lesson_egress`, `send_egress_lesson_batch(..., merge_approvals=...)`, `resolve_conflicted_lesson`, `reactivate_from_suspended`, `run_conflict_review`, `evaluate_lesson_lifecycle_oracle`).
  5. Concurrency, shutdown & cutoffs: `holds` (`send_egress_lesson_batch` re-evaluates `filter_egress_batch` with `merge_approvals` on live policy drift before send).
  6. Authority, identity & scope: `fixed here` (invalid `merge_approvals` map raises `INVALID_INPUT`; forged digest/action/approval_id rejected).
  7. Fail closed at limits & unknown: `fixed here` (missing `merge_approval` denies serving and egress on `no_receipt_active` as well as `no_receipt_pending`).
  8. What actually left & to whom: `fixed here` (`send_egress_lesson_batch` excludes unreceipted/stale merged `USER_CONFIRMED` items).
  9. The world outside the daemon: `holds` (no external I/O).
  10. Evidence & oracles: `fixed here` (updated `no_receipt_active` + positive twin with `merge_approval=pm1_appr`, added `send_egress_lesson_batch(..., merge_approvals=...)`, `resolve_conflicted_lesson`, and `reactivate_from_suspended` twins).
  11. The document agrees with itself: `fixed here` (documented in `sp5-c-lesson-lifecycle-oracle.md` §4).

---

### 11. Codex R5-8 — Documentation Clarity & Parity Alignment

- **Invariant:** Architectural specifications and review claims must match exact code behavior, file patterns, and verification scope with zero overclaims.
- **Sibling sweep:** Audited `docs/design/sp5-a-offline-eval-spec.md`, `docs/design/sp5-b-license-import-inventory.md`, and `docs/design/sp5-c-lesson-lifecycle-oracle.md` against `src/superbrain/**`, `scripts/inventory_sp5_catalog.py`, and `tests/domain/test_sp5_*.py`. Removed any overclaiming of OS crash lock recovery (replaced with accurate in-process `finally` cleanup description) and documented all newly generalized patterns (`COPYINGv*`, `LICENSEv*`, `NOTICE.*.json`, CommonMark fence/comment rules, live `verify_live_review_guard`, `merge_approvals`, and deterministic concurrency verification).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (documentation & verification-claim alignment only).
  2. Restore, rollback & migration: `not applicable` (documentation & verification-claim alignment only).
  3. Old binaries / version fences: `not applicable` (documentation & verification-claim alignment only).
  4. Every path to the same invariant: `not applicable` (code paths documented; no runtime logic altered under R5-8).
  5. Concurrency, shutdown & cutoffs: `not applicable` (lock documentation aligned accurately with in-process `finally` behavior).
  6. Authority, identity & scope: `not applicable` (doc alignment only).
  7. Fail closed at limits & unknown: `not applicable` (doc alignment only).
  8. What actually left & to whom: `not applicable` (doc alignment only).
  9. The world outside the daemon: `not applicable` (doc alignment only).
  10. Evidence & oracles: `not applicable` (receipts verified separately in §1–§10 and §12).
  11. The document agrees with itself: `fixed here` (all three design specs, R5 fix note, code, and test twins use identical contract names and semantics).

---

### 12. Codex R5-9 & Subagent F4 — Deterministic Jev Concurrency Synchronization Without Timing Sleeps

- **Invariant:** Concurrency tests must synchronize directly on observed state transitions and enforce capacity limits without wall-clock sleeps whose outcome depends on OS scheduler timing.
- **Sibling sweep:** Audited `tests/domain/test_sp5_jev_policy.py` (searched all test files in `tests/domain/test_sp5_*.py` for `wait(`/`sleep(`/`time.sleep`). Replaced `threading.Event().wait(0.05)` in both `direct_vs_direct` and `queued_vs_allowlisted` modes of `test_r4_*` concurrency race test with `_BarrierAccountingStore(..., cancelled)` signaling `cancelled.set()` inside `cancel_unsent_reservation(...)`, plus `_BlockingTransport` tracking `active` and `peak_in_flight` (`assert tr_c.peak_in_flight == 1`), alongside a positive `max_concurrent=2` twin with transport `Barrier(2)` proving `peak_in_flight == 2`. Checked other `wait(` calls in `test_sp5_jev_policy.py` (bounded `timeout=2.0` event/barrier waits) — none use blind timing sleeps.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (test harness synchronization).
  2. Restore, rollback & migration: `not applicable` (test-only concurrency probe).
  3. Old binaries / version fences: `not applicable` (test code only).
  4. Every path to the same invariant: `fixed here` (both `direct_vs_direct` and `queued_vs_allowlisted` paths + positive `max_concurrent=2` twin synchronize deterministically).
  5. Concurrency, shutdown & cutoffs: `fixed here` (zero `sleep`/`wait(0.05)` races; lock-protected `peak_in_flight` counter verifies true slot exclusion).
  6. Authority, identity & scope: `holds` (accounting cancellation verified before releasing transport).
  7. Fail closed at limits & unknown: `holds` (loser cleanly transitions to `cancelled_unsent` at `$0` committed cost).
  8. What actually left & to whom: `holds` (`tr_c.dispatched_count == 1`).
  9. The world outside the daemon: `holds` (immune to loaded Windows CI scheduler jitter).
  10. Evidence & oracles: `fixed here` (`peak_in_flight == 1` on cap=1 contention and `peak_in_flight == 2` on cap=2 parallel twin).
  11. The document agrees with itself: `fixed here` (noted in `docs/design/sp5-a-offline-eval-spec.md` §3.3).
