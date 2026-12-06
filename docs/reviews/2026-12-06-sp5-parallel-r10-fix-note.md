# SP5 Parallel Work — Round 10 Remediation Fix Note

- **Target Commit:** Round 11 remediation commit on `sp5_parallel_work` (following R10 `eb20ddffa73d7bcad59572314aba7db85a65f14d`)
- **Review Inputs Closed:** Codex CLI R10 (`codex-sp5-review-r10.md` F1–F10) + Independent `research` subagent `6ee9006d` R10 review (`Subagent F1–F4`)
- **Methodology:** `AGENTS.md` + `skills/review-lens/SKILL.md` (11 individual numbered lens rows per finding)
- **Prior Note Correction:** Clarifies `docs/reviews/2026-12-06-sp5-parallel-r9-fix-note.md` §5 where a helper in `conflict_and_merge.py` was named as `_check_parent_proofs`; in code the check sits in `conflict_and_merge.py` (`merge_lessons` combined-target validation + `uc_proof_subject_error` and `_parent_confirmed_keys`).

---

## Summary Table

| Finding IDs | Severity | Area | Status |
|---|---|---|---|
| Codex F1 / Subagent F4 | P2 | Strip valid CommonMark tilde fences (`~~~text~demo`) unconditionally while preserving restricted detection on ambiguous repeated-char spans | Fixed & tested |
| Subagent F1 | P2 | Bounded CommonMark block parser (`_MAX_NESTING = 64`), `_BoundedBlockParser` truncation detection, and fail-closed `UNRECOGNIZED_LABEL` + raw restricted fallback | Fixed & tested |
| Subagent F2 | P2 | Isolate YAML frontmatter (`split_yaml_frontmatter`) before CommonMark body parsing across scanner and importer | Fixed & tested |
| Codex F2 / Subagent F3 | P2 / P3 | Iterative `_walk_manifest_license` stack with `"licenses"` key support and `RecursionError` fail-closed handling | Fixed & tested |
| Codex F3 | P2 | Classify `SKILL.md` script/command-ref/executable bits BEFORE `if name == "SKILL.md": continue` in `_build_entry` | Fixed & tested |
| Codex F4 | P2 | Validate outer `proof` AND inner `proof.approval.(lesson_id, lesson_revision)` unconditionally across verify, admission, and merge | Fixed & tested |
| Codex F5 | P2 | Bind `lesson_revision_epoch` in `LessonApprovalEvidence`, `LessonProvenance.merged_from_epochs`, `validate_approval_subject/tuple`, and `merge_lessons` | Fixed & tested |
| Codex F6 | P2 | Compare active conflict-review peers using `peer_identity_key = (lesson_id, revision, revision_epoch, content_digest)` | Fixed & tested |
| Codex F7 | P2 | Enforce denied/admitted `invocation_id` lifecycle in `InMemoryJevAccountingStore` and post-admission live snapshot/policy re-check before transport dispatch | Fixed & tested |
| Codex F8 | P2 | Sort `corpus.tasks` by `task_id` in `_evaluate_selector` so execution order matches `compute_corpus_pin` | Fixed & tested |
| Codex F9 | P3 | Reject duplicate JSON keys and deep-nesting `RecursionError` fail-closed in `load_verified_inventory_generation` | Fixed & tested |
| Codex F10 | P3 | Positive twin (`NOTICE`-only `ScopeKind.PUBLIC`), `True` vs `1` exact-count bool check, `Barrier(2)` `peak_in_flight == 2`, `write_inventory_reports` docstring, R9 note fix | Fixed & tested |

---

## Detailed 3-Part Fix Notes

### 1. Codex F1 & Subagent F4 — Unconditional Valid Tilde Fence Stripping & Restricted Ambiguous-Span Retention

- **Invariant:** Valid CommonMark fenced code blocks must always be excluded from permissive license extraction regardless of characters inside their info string, while ambiguous repeated-delimiter spans may contribute only restricted/copyleft signals.
- **Sibling sweep:** Audited every Markdown stripping/extraction path in `src/superbrain/domain/catalog/_markdown_fence.py` (`scan_markdown_fences`, `strip_markdown_fenced_blocks`), `_license_evidence.py` (`extract_spdx_headers`, `extract_markdown_body_restricted_labels`, `extract_license_file_labels`, `reconcile_bundle_license_bytes`), and `scripts/inventory_sp5_catalog.py` (`_detect_skill_license`, `_classify_bundled_resource_license`). Backtick fences already exclude `` ` `` in CommonMark info strings; only tilde fences could legitimately contain `~` in info strings (`~~~text~demo`). Both scanner and importer share the same helpers.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure stateless parser).
  2. Restore, rollback & migration: `holds` (existing O6 inventory outputs across all 448 + 190 entries match with 0 diff).
  3. Old binaries / version fences: `not applicable` (in-memory string parsing only).
  4. Every path to the same invariant: `fixed here` (`scan_markdown_fences` strips every `fence` token unconditionally and separates `ambiguous_tilde_text` for restricted-only scanning across scanner and importer).
  5. Concurrency, shutdown & cutoffs: `holds` (single linear pass).
  6. Authority, identity & scope: `fixed here` (`~~~text~demo` and `~~~foo~~~` containing `SPDX-License-Identifier: MIT` no longer promote permissive status).
  7. Fail closed at limits & unknown: `fixed here` (`~~~foo~~~` followed by unfenced `GPL-3.0-only` continues to fail closed as `RESTRICTED`).
  8. What actually left & to whom: `holds` (no outbound changes; importer blocks disguised permissive claims).
  9. The world outside the daemon: `holds` (untrusted CommonMark `SKILL.md` / notice inputs).
  10. Evidence & oracles: `fixed here` (`test_r10_tildes_nesting_frontmatter_manifests_scripts_and_loader_hardening` tests `tilde-attr-mit`, `tilde-ambig-mit`, and preserves `inline-tildes` `GPL-3.0-only`).
  11. The document agrees with itself: `fixed here` (`docs/design/sp5-b-license-import-inventory.md` §3.1 updated).

### 2. Subagent F1 — Bounded CommonMark Nesting (`_MAX_NESTING = 64`) & Over-Limit Fail-Closed Handling

- **Invariant:** Container-nesting bounds in block Markdown parsing must treat any nesting-limit truncation identically to an unrecognized license signal for permissive promotion while still surfacing raw restricted/copyleft labels without timing amplification.
- **Sibling sweep:** Inspected `markdown_it.parser_block.ParserBlock.tokenize`, `_BoundedBlockParser.tokenize` (`_markdown_fence.py`), `extract_spdx_headers`, `extract_markdown_body_restricted_labels`, and `extract_license_file_labels` (`_license_evidence.py`), as well as `scripts/inventory_sp5_catalog.py::_detect_skill_license` and `_classify_bundled_resource_license`. No other Markdown block parser exists in the repository.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure parsing).
  2. Restore, rollback & migration: `holds` (O6 fixtures unchanged, 0 diff).
  3. Old binaries / version fences: `not applicable` (no durable schema change).
  4. Every path to the same invariant: `fixed here` (all `SKILL.md` and Markdown notice/asset checks read `MarkdownFenceScan.depth_exceeded` via the shared helpers).
  5. Concurrency, shutdown & cutoffs: `fixed here` (`_MAX_NESTING = 64` caps Python recursion safely while scanning `"- " * 5000` vs `"- " * 40000` in O(N) linear time well under 0.5s).
  6. Authority, identity & scope: `fixed here` (fenced `MIT` at 10 lists / 20 blockquotes strips cleanly; fenced `MIT` past depth 64 emits `UNRECOGNIZED_LABEL` and never promotes `VERIFIED`/`ALLOWED`).
  7. Fail closed at limits & unknown: `fixed here` (over-limit parsing refuses permissive `MIT` and scans raw body for restricted clauses/SPDX headers).
  8. What actually left & to whom: `holds` (importer rejects deeply nested fenced `MIT`).
  9. The world outside the daemon: `holds` (handles adversarial deeply nested Markdown without stack overflow).
  10. Evidence & oracles: `fixed here` (`test_r10_...` verifies `nest-list-10`, `nest-bq-20`, `over-limit-70`, positive `nest-pos`, and O(N) scaling across 5k/40k markers).
  11. The document agrees with itself: `fixed here` (`docs/design/sp5-b-license-import-inventory.md` §3.1 updated with exact `maxNesting = 64` limit and over-limit behavior).

### 3. Subagent F2 — YAML Frontmatter Isolation Before CommonMark Body Parsing

- **Invariant:** Metadata delimiter headers (YAML frontmatter) must be separated from Markdown prose before block-level fence parsing so constructs inside frontmatter scalars cannot open or mask fences across the closing delimiter.
- **Sibling sweep:** Audited `split_yaml_frontmatter` and `scan_markdown_fences` (`_markdown_fence.py`), `parse_frontmatter`, `_iter_frontmatter_license_tokens`, `extract_spdx_headers`, `extract_markdown_body_restricted_labels`, `extract_license_file_labels`, and `reconcile_bundle_license_bytes` (`_license_evidence.py`), plus `_detect_skill_license` and `_classify_bundled_resource_license` (`scripts/inventory_sp5_catalog.py`). Frontmatter without a closing `---` returns `(None, norm)` so everything is parsed safely as body. Non-`license:` frontmatter scalars cannot assert permissive `SPDX-License-Identifier:` while still scanned for restricted labels.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure parsing).
  2. Restore, rollback & migration: `holds` (existing O6 fixtures reproduce identically with 0 diff).
  3. Old binaries / version fences: `not applicable` (pure in-memory parsing).
  4. Every path to the same invariant: `fixed here` (unified `split_yaml_frontmatter` used by frontmatter extraction, SPDX scanning, license files, and body restricted scanning across scanner and importer).
  5. Concurrency, shutdown & cutoffs: `holds` (single O(N) pass).
  6. Authority, identity & scope: `fixed here` (`example: |\n  ```sh` inside YAML frontmatter cannot mask body `GPL-3.0-only`, and `SPDX-License-Identifier: MIT` inside non-`license:` frontmatter scalars cannot smuggle `VERIFIED / MIT`).
  7. Fail closed at limits & unknown: `fixed here` (handles BOM, CRLF, trailing spaces, empty `---\n---`, and unclosed `---`).
  8. What actually left & to whom: `holds` (importer rejects `fm-fence-gpl`).
  9. The world outside the daemon: `holds` (resists crafted `SKILL.md` YAML block scalars).
  10. Evidence & oracles: `fixed here` (`test_r10_...` covers `fm-fence-gpl`, `fm-fence-pos`, `fm-smuggle-mit`, and importer parity).
  11. The document agrees with itself: `fixed here` (`sp5-b-license-import-inventory.md` §3.1 updated).

### 4. Codex F2 & Subagent F3 — Iterative Manifest License Walk (`"licenses"` Key + Recursion Safety)

- **Invariant:** Structured manifest license traversal must inspect all documented nested license containers without stack depth proportional to untrusted nesting and fail closed on parser recursion exhaustion.
- **Sibling sweep:** Audited `_license_evidence.py` (`_walk_manifest_license`, `extract_manifest_license_values`, `reconcile_bundle_license_bytes`), `scripts/inventory_sp5_catalog.py::_detect_skill_license`, and all `json.loads` call sites across `scripts/inventory_sp5_catalog.py`. `parse_frontmatter_license_values` iterates line-by-line (non-recursive); `load_verified_inventory_generation` also catches `RecursionError` (`Codex F9`).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure manifest reader).
  2. Restore, rollback & migration: `holds` (O6 fixtures unchanged).
  3. Old binaries / version fences: `not applicable` (reads external skill manifests).
  4. Every path to the same invariant: `fixed here` (both scanner and importer call `extract_manifest_license_values` using the iterative stack walker).
  5. Concurrency, shutdown & cutoffs: `fixed here` (explicit stack removes Python call-stack limit on deep nested arrays under 2 MiB; `RecursionError` from C parser returns `(UNRECOGNIZED_LABEL,)` fail-closed).
  6. Authority, identity & scope: `fixed here` (nested `"licenses"` inside `"license"` objects is inspected instead of emitting spurious `UNRECOGNIZED` without noticing embedded `"GPL-3.0-only"`).
  7. Fail closed at limits & unknown: `fixed here` (catches both `json.JSONDecodeError` and `RecursionError` as `(UNRECOGNIZED_LABEL,)`).
  8. What actually left & to whom: `holds` (importer rejects nested restricted `"licenses"` payloads).
  9. The world outside the daemon: `holds` (handles arbitrarily nested untrusted JSON cleanly).
  10. Evidence & oracles: `fixed here` (`test_r10_...` verifies `manifest-nested-licenses`, `manifest-licenses-pos`, 1200-deep array walk, and 50k-deep safe fallback).
  11. The document agrees with itself: `fixed here` (`sp5-b-license-import-inventory.md` §3.1 specifies `"license"`/`"licenses"` iterative stack walk).

### 5. Codex F3 — Evaluating `SKILL.md` Script/Executable Bits in `_build_entry`

- **Invariant:** Risk flags indicating embedded scripts, executables, or command references must inspect every resource hashed into the skill bundle including the root `SKILL.md` entrypoint.
- **Sibling sweep:** Audited `scripts/inventory_sp5_catalog.py::_build_entry` and `src/superbrain/domain/catalog/import_validator.py` (`_inspect_all_resources`, `detect_indirect_command_references`). `import_validator.py` already inspects `SKILL.md` for shebangs/executable flags/indirect command references; `_build_entry` now matches it by running `if insp.is_script or insp.command_reference` and `if insp.is_executable` above `if name == "SKILL.md": continue`.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (stateless per-bundle scan).
  2. Restore, rollback & migration: `holds` (verified 0 diff across all 448 + 190 real O6 fixture entries).
  3. Old binaries / version fences: `not applicable` (scanner entry construction).
  4. Every path to the same invariant: `fixed here` (aligned `_build_entry` with `import_validator.py` so every file in `files` updates `has_scripts` and `has_executables`).
  5. Concurrency, shutdown & cutoffs: `holds` (no change to scan complexity).
  6. Authority, identity & scope: `fixed here` (`SKILL.md` carrying `#!` or executable bit forces `has_scripts=True` / `has_executables=True`, triggering high-risk approval gating).
  7. Fail closed at limits & unknown: `holds` (clean `SKILL.md` retains `False`).
  8. What actually left & to whom: `holds` (routes script-bearing `SKILL.md` entries to `inventory_decisions_needed_v1.json`).
  9. The world outside the daemon: `holds` (inspects raw bytes and POSIX executable mode bits).
  10. Evidence & oracles: `fixed here` (`test_r10_...` tests `skill-shebang` vs clean `fm-fence-pos`).
  11. The document agrees with itself: `holds` (`sp5-b-license-import-inventory.md` §3.1 states all bundle files are inspected for shebang/executable/command-ref vectors).

### 6. Codex F4 — Inner `proof.approval` Subject Validation Without Multi-Proof Masking

- **Invariant:** Every approval-backed proof attached to a lesson must bind both its outer proof identity and its nested approval subject `(lesson_id, lesson_revision)` to the lesson or its verified merge ancestors before any multi-proof or fallback path can pass.
- **Sibling sweep:** Audited `src/superbrain/ports/lessons.py` (`LessonProofRecord`, `LessonApprovalEvidence`), `src/superbrain/domain/lessons/_lifecycle_types.py` (`uc_proof_subject_error`, `check_user_confirmed_admission`), `src/superbrain/domain/lessons/lifecycle.py` (`verify_lesson_proof`, `validate_approval_tuple`), and `src/superbrain/domain/lessons/conflict_and_merge.py` (`_parent_confirmed_keys`, `merge_lessons`). `resolve_conflicted_lesson`, `reactivate_from_suspended`, and `rebind_narrowed_confirm_proof` validate passed approvals directly via `validate_approval_tuple` (`holds`).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure domain oracle checks).
  2. Restore, rollback & migration: `holds` (recheck runs whenever verifying, serving, or merging).
  3. Old binaries / version fences: `holds` (no breaking schema change to serialized proofs).
  4. Every path to the same invariant: `fixed here` (`uc_proof_subject_error` runs unconditionally across `verify_lesson_proof`, `check_user_confirmed_admission`, `merge_lessons`, and `_parent_confirmed_keys`; direct `USER_CONFIRMED` validation failures fail closed via `direct_uc_failures` instead of being masked by a second proof).
  5. Concurrency, shutdown & cutoffs: `holds` (deterministic pure validation).
  6. Authority, identity & scope: `fixed here` (mismatched inner `proof.approval.(lesson_id, lesson_revision)` fails with `rejected_approval_subject_mismatch` everywhere even alongside a valid direct approval).
  7. Fail closed at limits & unknown: `fixed here` (missing `proof.approval` fails with `rejected_missing_approval`).
  8. What actually left & to whom: `fixed here` (`evaluate_lesson_egress` inherits `evaluate_serving_eligibility` rejection).
  9. The world outside the daemon: `holds` (tampered `proof_lineage` entries are rejected).
  10. Evidence & oracles: `fixed here` (`test_r10_inner_approval_subject_revision_epoch_and_peer_identity_key` covers verify, serving, egress, and merge).
  11. The document agrees with itself: `holds` (`sp5-c-lesson-lifecycle-oracle.md` requires full identity binding).

### 7. Codex F5 — Binding `lesson_revision_epoch` Across Approvals & Merged Provenance

- **Invariant:** Every human approval bound to a mutable or restorable lesson identity must match the exact `(lesson_id, revision, revision_epoch)` tuple so approvals from a prior epoch cannot authorize restored or recreated lessons.
- **Sibling sweep:** Audited `src/superbrain/ports/lessons.py` (`LessonApprovalEvidence.lesson_revision_epoch`, `LessonProvenance.merged_from_epochs`), `_lifecycle_types.py` (`merged_target_map`, `uc_proof_subject_error`, `check_user_confirmed_admission`), `lifecycle.py` (`validate_approval_subject`, `validate_approval_tuple`, `_verify_user_confirmed_proof`, `revoke_lesson`), `_egress_utils.py` (`rebind_narrowed_confirm_proof`), and `conflict_and_merge.py` (`_collect_subject_targets`, `_parent_confirmed_keys`, `merge_lessons`, `resolve_conflicted_lesson`, `reactivate_from_suspended`). Also checked Stream B (`SkillRef.revision_epoch` already enforced in `catalog_import`).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure transition & oracle validation).
  2. Restore, rollback & migration: `fixed here` (`lesson_revision_epoch` on `LessonApprovalEvidence` and `merged_from_epochs` on `LessonProvenance` prevent cross-epoch replay across restore/reset).
  3. Old binaries / version fences: `holds` (`lesson_revision_epoch: int = 0` and `merged_from_epochs: tuple = ()` default cleanly for un-bumped epoch 0 fixtures).
  4. Every path to the same invariant: `fixed here` (`validate_approval_tuple`, `validate_approval_subject`, `uc_proof_subject_error`, `check_user_confirmed_admission`, `merge_lessons`, `resolve_conflicted_lesson`, `reactivate_from_suspended`, and `revoke_lesson`).
  5. Concurrency, shutdown & cutoffs: `holds` (pure equality check).
  6. Authority, identity & scope: `fixed here` (epoch mismatch returns `rejected_approval_epoch_mismatch` instead of silently accepting).
  7. Fail closed at limits & unknown: `fixed here` (`require_non_negative_int` validates `lesson_revision_epoch` and `merged_from_epochs` entries; mismatched/duplicate ancestor epochs raise `INVALID_INPUT`).
  8. What actually left & to whom: `holds` (`evaluate_lesson_egress` and `send_egress_lesson_batch` deny serving when epoch mismatches).
  9. The world outside the daemon: `holds` (store restore changing `revision_epoch` invalidates prior-epoch approvals).
  10. Evidence & oracles: `fixed here` (`test_r10_...` exercises epoch 2 vs 1 across verify, serving, conflict resolve, suspend reactivation, and merged ancestor epoch checks).
  11. The document agrees with itself: `holds` (`sp5-c-lesson-lifecycle-oracle.md` aligns with `AGENTS.md` §Restore/epoch rules).

### 8. Codex F6 — Full Peer Identity Keying in `run_conflict_review`

- **Invariant:** Mid-review stability checks over overlapping active lessons must compare complete immutable lesson identity tuples `(lesson_id, revision, revision_epoch, content_digest)` rather than `lesson_id` alone so newly admitted revisions or digests under the same ID cannot bypass conflict evaluation.
- **Sibling sweep:** Audited `src/superbrain/domain/lessons/_egress_utils.py` (`peer_identity_key`, `admissible_overlapping`), `conflict_and_merge.py` (`run_conflict_review` zero-overlap, loop, and final-policy checks; `reactivate_from_suspended`; `send_egress_lesson_batch`), and `eval_corpus` (`send_egress_lesson_batch` already rejects duplicate `lesson_id` in a single batch).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure conflict review evaluation).
  2. Restore, rollback & migration: `fixed here` (`revision_epoch` and `content_digest` are included in `peer_identity_key`, detecting restored/updated versions under an existing `lesson_id`).
  3. Old binaries / version fences: `not applicable` (in-memory domain check).
  4. Every path to the same invariant: `fixed here` (both `cur_pol` loop check and `final_pol` pre-activation check in `run_conflict_review` diff `peer_identity_key` sets against `init_peer_keys`).
  5. Concurrency, shutdown & cutoffs: `fixed here` (live policy change admitting another revision/epoch/digest of an existing `lesson_id` holds as `rules_overlap_policy_peers_changed`).
  6. Authority, identity & scope: `holds` (candidate still verified under live owner/store/trust context).
  7. Fail closed at limits & unknown: `holds` (holds in `pending_conflict_check` rather than activating unreviewed overlap).
  8. What actually left & to whom: `holds` (new peer versions undergo Jev conflict checks before activation).
  9. The world outside the daemon: `fixed here` (live store updates un-quarantining another revision of the same `lesson_id` during Jev RPC hold activation safely).
  10. Evidence & oracles: `fixed here` (`test_r10_...` tests `peer_r1` + un-quarantined `peer_r2` sharing `lesson_id`, plus clean single-peer activation twin).
  11. The document agrees with itself: `holds` (`sp5-c-lesson-lifecycle-oracle.md` states active corpus changes abort activation).

### 9. Codex F7 — Budget-Denied Invocation Lifecycle & Post-Admission Live Policy Re-Check

- **Invariant:** A reservation denied by budget admission must remain permanently ineligible for settlement or re-admission, and outbound Jev dispatch must re-verify live policy, snapshot state, source restrictions, and deadline immediately after blocking in budget admission before calling transport.
- **Sibling sweep:** Audited `src/superbrain/adapters/jev/stub_transport.py` (`InMemoryJevAccountingStore`: `_budget_admitted`, `_budget_denied`, `commit_budget_admission`, `cancel_unsent_reservation`, `settle_invocation`, `mark_outcome_unknown`, `reconcile_invocation`), `src/superbrain/domain/selection/jev_policy.py` (`_send_with_retry`, `_step6_verify`, `send_allowlisted_request`, `select`), and `src/superbrain/ports/selection_eval.py`. Notice `send_allowlisted_request` and `_run_remote_select` both funnel exclusively through `_send_with_retry`.
- **Lens table:**
  1. Crash between durable steps: `holds` (unsent aborts after admission execute `finally:` slot release and `cancel_unsent_reservation` cleanly).
  2. Restore, rollback & migration: `fixed here` (`live_snap != post_snap` detects policy snapshot/cap/model/price changes that occurred while blocked in `commit_budget_admission`).
  3. Old binaries / version fences: `not applicable` (in-memory runtime stores).
  4. Every path to the same invariant: `fixed here` (both `SELECT`, `RERANK`, and `send_allowlisted_request` traverse `_send_with_retry`; both `settle_invocation` and `mark_outcome_unknown` reject `_budget_denied` IDs).
  5. Concurrency, shutdown & cutoffs: `fixed here` (`_budget_denied` and `_budget_admitted` enforced under `self._lock`; `live_snap`, `_policy_stop`, and `deadline_ns` re-verified right after `_concurrency_lock` / `commit_budget_admission` before `_dispatch_once`).
  6. Authority, identity & scope: `fixed here` (revoked `jev_enabled`, bumped `policy_epoch`, or restricted source mid-admission aborts with 0 transport calls).
  7. Fail closed at limits & unknown: `fixed here` (denied IDs can neither re-enter `commit_budget_admission` nor transition to `SETTLED`/`OUTCOME_UNKNOWN`).
  8. What actually left & to whom: `fixed here` (zero bytes sent when live policy flips during budget admission).
  9. The world outside the daemon: `holds` (external policy mutations observed before socket send).
  10. Evidence & oracles: `fixed here` (`test_r10_denied_invocation_lifecycle_and_post_admission_policy_recheck` verifies denied-ID reuse, double admission, `jev_enabled=False` flip, `bump_policy_epoch`, and zero sends).
  11. The document agrees with itself: `holds` (`sp5-a-jev-policy-eval.md` requires pre-send policy & cap recheck).

### 10. Codex F8 — Canonical Task Ordering Inside Offline Eval Replay Matching `compute_corpus_pin`

- **Invariant:** Offline replay execution and metrics computation must evaluate corpus tasks in the same canonical key-sorted order hashed into the snapshot pin so selector determinism is invariant to input array permutation.
- **Sibling sweep:** Audited `src/superbrain/domain/selection/offline_eval.py` (`compute_corpus_pin`, `_evaluate_selector`, `run_offline_replay`, `verify_evaluator_against_synthetic`) and `src/superbrain/ports/selection_eval.py` (`OfflineEvalCorpus`). `compute_corpus_pin` already sorted `tasks`, `candidates`, and `labels` by ID; `_evaluate_selector` now iterates `sorted(corpus.tasks, key=lambda x: x.task_id)`. (`EvalTaskRecord.to_prompt` preserves candidate order pinned via `task.candidate_ids`, whose permutation changes `tasks_digest` and the pin.)
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure read-only evaluation).
  2. Restore, rollback & migration: `holds` (canonical `task_id` sort leaves existing sorted fixture metrics unchanged).
  3. Old binaries / version fences: `not applicable` (existing corpus pin schema unchanged).
  4. Every path to the same invariant: `fixed here` (`_evaluate_selector` serves both baseline and candidate runs in `run_offline_replay` and `verify_evaluator_against_synthetic`).
  5. Concurrency, shutdown & cutoffs: `holds` (deterministic single-threaded replay).
  6. Authority, identity & scope: `holds` (snapshot pin binds `tasks`, `candidates`, and `labels`).
  7. Fail closed at limits & unknown: `holds` (`verify_corpus_pin` fails closed on mismatch).
  8. What actually left & to whom: `holds` (no external egress in offline replay).
  9. The world outside the daemon: `holds` (handles arbitrarily ordered task arrays cleanly).
  10. Evidence & oracles: `fixed here` (`test_r10_stateful_selector_canonical_task_order_matches_pin` verifies reversed `corpus.tasks` with a stateful counter selector produces identical `per_task_*` and `SelectorEvalMetrics`).
  11. The document agrees with itself: `holds` (`sp5-a-jev-policy-eval.md` specifies pin-identical determinism).

### 11. Codex F9 & F10 — Duplicate-Key Inventory Loader, Notice Public Twin, Bool Count Check, Barrier Positive Twin & Doc Alignment

- **Invariant:** Serialized report loaders must reject duplicate member names and nesting exhaustion symmetrically with schema writers, and test/doc artifacts must exercise exact boundary conditions and describe single-file atomic swaps honestly.
- **Sibling sweep:** Audited `scripts/inventory_sp5_catalog.py` (`load_verified_inventory_generation`, `_no_duplicate_pairs_hook`, `write_inventory_reports` docstring, `verify_inventory_generation`), `tests/domain/test_sp5_catalog_import.py`, `tests/domain/test_sp5_jev_policy.py`, and `docs/reviews/2026-12-06-sp5-parallel-r9-fix-note.md`.
- **Lens table:**
  1. Crash between durable steps: `holds` (`write_inventory_reports` docstring now states per-file `os.replace` swaps + fail-closed mixed-generation reader).
  2. Restore, rollback & migration: `holds` (tampered/duplicated report files fail closed).
  3. Old binaries / version fences: `holds` (schema validation intact).
  4. Every path to the same invariant: `fixed here` (`load_verified_inventory_generation` uses `_no_duplicate_pairs_hook` and catches `RecursionError` on all three JSON artifacts).
  5. Concurrency, shutdown & cutoffs: `fixed here` (`threading.Barrier(2)` added to `test_r9` concurrent positive twin asserting `peak_in_flight == 2`).
  6. Authority, identity & scope: `fixed here` (`test_r10` covers `ScopeKind.PUBLIC` with `NOTICE`-only `MIT` moving `PENDING_APPROVAL` -> `ACCEPTED` under `SKILL_PUBLISH`).
  7. Fail closed at limits & unknown: `fixed here` (`test_r10` checks `True` vs `1` exact integer count check on single-decision report; `_no_duplicate_pairs_hook` rejects repeated keys).
  8. What actually left & to whom: `holds` (public notice test confirms `missing_full_license_text_file` absence).
  9. The world outside the daemon: `holds` (corrupted/hand-edited report JSON rejected).
  10. Evidence & oracles: `fixed here` (new tests added in `test_sp5_catalog_import.py` and `test_sp5_jev_policy.py`; O6 CLI regeneration verified with `0` diff).
  11. The document agrees with itself: `fixed here` (`write_inventory_reports` docstring and R9 note `_check_parent_proofs` naming clarified).
