# SP5 Parallel Work — Round 9 Remediation Fix Note

- **Target Commit:** Round 10 remediation commit on `sp5_parallel_work` (following R9 `2a0db94b0cdfd143a05bfbc029891ab8938beded`)
- **Review Inputs Closed:** Codex CLI R9 (`codex-sp5-review-r9.md` #1–#10) + Independent `research` subagent `afccdbe3` R9 review (`R9-1`–`R9-4`)
- **Methodology:** `AGENTS.md` + `skills/review-lens/SKILL.md` (11 individual numbered lens rows per finding)
- **Superseded Statements in Prior Notes:** Supersedes `docs/reviews/2026-12-06-sp5-parallel-r8-fix-note.md:28` (where the `15,000` differential probe claim omitted CommonMark Type 7 / Setext / lazy-ordered / link-ref-def exclusions; now eliminated altogether by using `markdown-it-py` CommonMark directly) and clarifies `r8-fix-note.md:56` (`_inventory_publish_lock` removes the stale lock file cleanly on kill, while interrupted multi-file swaps fail closed in `load_verified_inventory_generation` rather than auto-recovering).

---

## Summary Table

| Finding IDs | Severity | Area | Status |
|---|---|---|---|
| Codex #1, #2 / Subagent R9-1, R9-2 | P2 | CommonMark 0.31.2 fence stripping via `markdown-it-py` (`disable("inline")`, O(N) linear) | Fixed & tested |
| Codex #3 | P2 | Duplicate JSON keys & explicit `null` in manifest parsing (`_JsonPairs`) | Fixed & tested |
| Codex #4 / Subagent R9-4 | P3 | `NOTICE`-only parity, `_format_restricted_labels`, named Win32 lock constants & UNC long paths | Fixed & tested |
| Codex #5 | P2 | Closed writer/reader schema symmetry (`_strict_json_equal`, decisions summary keys, explicit `None` digests) | Fixed & tested |
| Codex #6 | P2 | Fail-closed `policy=None` in `check_policy_admission` (`evaluate_serving_eligibility`, resolve, reactivate) | Fixed & tested |
| Codex #7 | P2 | Unconditional foreign `USER_CONFIRMED` rejection before fallback/direct match (`verify_lesson_proof` & admission) | Fixed & tested |
| Codex #8 | P2 | Live overlapping-peer re-evaluation (`admissible_overlapping`) in `run_conflict_review` | Fixed & tested |
| Codex #9 | P2 | Atomic Jev budget cutoff admission (`commit_budget_admission` + `InMemoryJevAccountingStore` lock) | Fixed & tested |
| Codex #10 / Subagent R9-3 | P3 | Honest crash/swap documentation in `sp5-b-license-import-inventory.md` & supersession note | Fixed & checked |

---

## Detailed 3-Part Fix Notes

### 1. Codex #1, #2 / Subagent R9-1, R9-2 — CommonMark Block-Only Fence Stripping via `markdown-it-py`

- **Invariant:** Markdown fenced-code extraction must evaluate block container and leaf transitions strictly according to CommonMark block grammar in linear time without heuristic drift across paragraph terminators, HTML blocks, or nested lists.
- **Sibling sweep:** Audited every Markdown consumer in SP5:
  1. `pyproject.toml` + `uv.lock`: Promoted `markdown-it-py>=4,<5` (already locked at `4.2.0` via `dev` -> `import-linter` -> `rich`) to `[project.dependencies]`.
  2. `src/superbrain/domain/catalog/_markdown_fence.py`: Replaced the 249-line hand-rolled parser (which recurred 5 rounds) with `MarkdownIt("commonmark").disable("inline")` normalizing `\r\n`/`\r` -> `\n` (`split("\n")` matching `markdown-it-py` `t.map` line boundaries without `\x0b`/`\u2028` drift) and preserving the fail-closed fence info-string guard (`tok.markup[0] in tok.info` for `~~~foo~~~`).
  3. Callers `_license_evidence.py::extract_spdx_headers`, `extract_license_file_labels`, `reconcile_bundle_license_bytes`, `scripts/inventory_sp5_catalog.py::_detect_skill_license`, and `_classify_bundled_resource_license` all delegate to `strip_markdown_fenced_blocks`. No other Markdown parser exists in `src/` or `scripts/`.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (stateless pure function over in-memory string).
  2. Restore, rollback & migration: `holds` (existing O6 inventory outputs across 448 agency and 190 local entries match 0 diff).
  3. Old binaries / version fences: `not applicable` (pure parsing stage with no serialized on-disk artifacts).
  4. Every path to the same invariant: `fixed here` (all Markdown scanner and importer paths call `strip_markdown_fenced_blocks` backed by `MarkdownIt("commonmark").disable("inline")`).
  5. Concurrency, shutdown & cutoffs: `fixed here` (disabling `"inline"` avoids bracket-matching inline DoS and keeps deep `- ` * 20,000+ marker nesting O(N) linear within `< 0.5s` for 300 KB).
  6. Authority, identity & scope: `holds` (fenced examples never promote permissive licenses; unfenced post-blockquote/Setext/link-ref/Type-7 copyleft labels are retained).
  7. Fail closed at limits & unknown: `fixed here` (retains fail-closed `~~~foo~~~` check, preserves `<svg>`/`</pre>` Type 7 HTML blocks while stripping `prose\n<svg>\n```sh`, handles `01.`, Setext `=`/`--`, lazy ordered lists, link reference definitions, and `\x0b`).
  8. What actually left & to whom: `holds` (`validate_import_candidate` rejects disguised copyleft payloads regardless of container/HTML prefix).
  9. The world outside the daemon: `holds` (untrusted Markdown payloads conform to CommonMark 0.31.2 block parsing).
  10. Evidence & oracles: `fixed here` (`test_r9_commonmark_dos_duplicate_manifests_notice_parity_and_closed_decisions` verifies all 10 Setext/lazy/link-ref/`01.`/Type-7/`\x0b` twins + 20k list markers DoS check).
  11. The document agrees with itself: `fixed here` (`docs/design/sp5-b-license-import-inventory.md` §3.1 updated).

### 2. Codex #3 — Preserving Duplicate JSON Keys and Explicit `null` in Manifest Parsing

- **Invariant:** Byte-level JSON manifest inspection must evaluate every declaration associated with license keys in the raw byte stream so later keys never overwrite earlier conflicting or restricted values.
- **Sibling sweep:** Audited `_license_evidence.py` (`extract_manifest_license_values`, `_walk_manifest_license`, `reconcile_bundle_license_bytes`) and YAML frontmatter parsing (`_iter_frontmatter_license_tokens` already preserves duplicate `license:` lines and blank scalars). Audited all `json.loads` calls in `scripts/inventory_sp5_catalog.py` (only used on canonical generated/verified JSON reports whose schema forbids duplicates by canonical serialization).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure in-memory JSON parser).
  2. Restore, rollback & migration: `holds` (existing O6 manifest fixtures unaffected, 0 diff).
  3. Old binaries / version fences: `not applicable` (reads arbitrary third-party `package.json`/`skill.json`/`plugin.json`).
  4. Every path to the same invariant: `fixed here` (both scanner `_detect_skill_license` and importer `reconcile_bundle_license_bytes` invoke `extract_manifest_license_values`, now using `_JsonPairs` + `object_pairs_hook` at top level and nested objects).
  5. Concurrency, shutdown & cutoffs: `holds` (single O(N) pass bounded by 2 MiB single-file import cap).
  6. Authority, identity & scope: `fixed here` (earlier `"GPL-3.0"` key followed by `"MIT"` or conflicting `"license"` / `"licenses"` keys remain visible and force `RESTRICTED` / `REJECTED`).
  7. Fail closed at limits & unknown: `fixed here` (explicit `"license": null` and nested null/empty keys emit `UNRECOGNIZED_LABEL`).
  8. What actually left & to whom: `holds` (`validate_import_candidate` blocks duplicate-key copyleft smuggling).
  9. The world outside the daemon: `holds` (RFC 8259 allows duplicate JSON member names in untrusted manifests; `_JsonPairs` resists silent last-key-wins overwrite).
  10. Evidence & oracles: `fixed here` (`test_r9_...` verifies `dup-gpl-mit`, `dup-mit-gpl`, `dup-nested`, `null-lic`, `lic-vs-lics`, and importer `REJECTED` parity).
  11. The document agrees with itself: `fixed here` (`sp5-b-license-import-inventory.md` §3.1 updated).

### 3. Codex #4 & Subagent R9-4 — Notice Parity, Order-Independent Restricted Labels & Win32 Lock Constants

- **Invariant:** Scanner and importer notice sufficiency must yield equivalent eligibility outcomes when verified matching notice bytes exist, restricted label selection must be invariant to declaration order across all entry/resource paths, and OS lock helpers must handle UNC paths with explicit constants.
- **Sibling sweep:** Audited `scripts/inventory_sp5_catalog.py` (`_detect_skill_license`, `_format_restricted_labels`, `_resolve_resource_label_set`, `_classify_bundled_resource_license`, `_build_entry`, `_inventory_publish_lock`) and `import_validator.py` / `reconcile_bundle_license_bytes`. Notice `verify_inventory_generation` and POSIX `fcntl` branch also checked (`holds`).
- **Lens table:**
  1. Crash between durable steps: `holds` (Win32 `FILE_FLAG_DELETE_ON_CLOSE` and POSIX lock-held `unlink` clean lock files reliably).
  2. Restore, rollback & migration: `holds` (O6 fixture generation unchanged, 0 diff).
  3. Old binaries / version fences: `not applicable` (transient directory lock + derived report labels).
  4. Every path to the same invariant: `fixed here` (`_format_restricted_labels` shared by skill, resource, and notice restricted paths; `_build_entry` clears `missing_full_license_text_file` once verified notice matches).
  5. Concurrency, shutdown & cutoffs: `fixed here` (named `_WIN_*` constants, bounded `< 200` `ERROR_ACCESS_DENIED` retries, UNC `\\?\UNC\` long-path support).
  6. Authority, identity & scope: `holds` (notice satisfaction still strictly requires `NOTICE` bytes matching a declared permissive license).
  7. Fail closed at limits & unknown: `holds` (unmatched or restricted `NOTICE` files still fail closed onto `decisions`).
  8. What actually left & to whom: `holds` (`sp6_public_export_eligible` aligns cleanly with `import_validator.py`).
  9. The world outside the daemon: `fixed here` (supports UNC share paths `>= 248` chars on Win32).
  10. Evidence & oracles: `fixed here` (`notice-only-mit` and `_format_restricted_labels` permutation tests added).
  11. The document agrees with itself: `fixed here` (`sp5-b-license-import-inventory.md` §3.1 updated).

### 4. Codex #5 — Closed Writer/Reader Schema Symmetry & Strict Type Checking

- **Invariant:** Pre-write report coherence validation must enforce the exact closed schema, keys, and primitive types required by the verified reader before mutating the output directory or replacing any report.
- **Sibling sweep:** Audited `scripts/inventory_sp5_catalog.py` (`_strict_json_equal`, `_validate_coherent_reports`, `write_inventory_reports`, `load_verified_inventory_generation`) covering `agency_report.summary`, `local_report.summary`, `decisions_report.summary`, `decisions_report` top-level/items, and all three JSON report readers.
- **Lens table:**
  1. Crash between durable steps: `fixed here` (extra keys, bool-as-int, or explicit `None` digests abort `_validate_coherent_reports` before `output_dir.mkdir`, preserving any existing valid generation on disk).
  2. Restore, rollback & migration: `holds` (committed O6 reports pass strict reader verification).
  3. Old binaries / version fences: `fixed here` (unlinked or rogue-key summaries fail closed on both write and read).
  4. Every path to the same invariant: `fixed here` (writer `_validate_coherent_reports` checks exact `expected_decisions.summary` keys + `"source_report_digests"`, and builds `linked_summary` strictly from `expected_decisions.summary` rather than copying raw caller dict keys).
  5. Concurrency, shutdown & cutoffs: `holds` (validation executes synchronously in-memory prior to directory creation/locking).
  6. Authority, identity & scope: `fixed here` (forged extra summary fields or `True`/`1` substitutions fail closed with `INTEGRITY_FAILURE`).
  7. Fail closed at limits & unknown: `fixed here` (explicit `"source_report_digests": None` or unexpected keys fail closed).
  8. What actually left & to whom: `holds` (verified SP6 consumers always observe exact schema).
  9. The world outside the daemon: `holds` (on-disk tampered summaries fail `_strict_json_equal` even if digests match).
  10. Evidence & oracles: `fixed here` (negative twins test extra summary key, explicit `None` digest link, and `True`-for-`1` pre-`mkdir` abort).
  11. The document agrees with itself: `fixed here` (`sp5-b-license-import-inventory.md` §4 updated).

### 5. Codex #6 — Fail-Closed `policy=None` Lesson Admission

- **Invariant:** Policy admission must fail closed whenever an active live policy authority snapshot is absent so serving, resolution, and reactivation cannot bypass ownership, quarantine, tombstone, or confirmation-lineage checks.
- **Sibling sweep:** Audited `src/superbrain/domain/lessons/lifecycle.py` (`check_policy_admission`, `evaluate_serving_eligibility`, `reactivate_from_dormant`), `src/superbrain/domain/lessons/conflict_and_merge.py` (`resolve_conflicted_lesson`, `reactivate_from_suspended`, `run_conflict_review`, `merge_lessons`), and `src/superbrain/domain/lessons/_egress_utils.py` (`evaluate_lesson_egress`, `verify_live_review_guard`, `activate_checked`, `filter_egress_batch`). Verified `evaluate_lesson_egress` and `run_conflict_review` already require non-None `policy`; fixing `check_policy_admission` to fail closed on `policy is None` closes EVERY admission entry point uniformly (`evaluate_serving_eligibility`, `resolve_conflicted_lesson(..., ACTIVE)`, `reactivate_from_suspended`, `reactivate_from_dormant`, and `merge_lessons`), while non-ACTIVE `resolve_conflicted_lesson` transitions (`SUSPENDED`/`SUPERSEDED`/`REVOKED`) continue to allow explicit `(store_id, trust_generation)`.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure synchronous domain admission check).
  2. Restore, rollback & migration: `holds` (live policy still required to validate current `store_id`/`trust_generation` and `quarantined_digests`/`tombstoned_holders`).
  3. Old binaries / version fences: `not applicable` (in-memory domain check; ledger schema unchanged).
  4. Every path to the same invariant: `fixed here` (all callers route through `check_policy_admission`, which now returns `("ineligible_policy_unavailable", False)` whenever `policy is None`).
  5. Concurrency, shutdown & cutoffs: `holds` (fail closed immediately when live policy is omitted/unavailable).
  6. Authority, identity & scope: `fixed here` (`evaluate_serving_eligibility(lesson)` and all ACTIVE/merge admission gates reject `policy=None`).
  7. Fail closed at limits & unknown: `fixed here` (missing `policy` fails closed with `ineligible_policy_unavailable`).
  8. What actually left & to whom: `holds` (no lesson can become eligible for serving/egress without live policy admission).
  9. The world outside the daemon: `holds` (callers omitting optional `policy` parameter cannot trigger fail-open transitions).
  10. Evidence & oracles: `fixed here` (twins across `test_sp5_lesson_lifecycle.py` and `test_sp5_lesson_conflict_merge.py` verify `policy=None` rejections across serving/resolve/suspended/dormant/merge, `rejected_missing_store_id`/`rejected_missing_trust_generation` on `verify_lesson_proof`, and live `policy=` positive paths).
  11. The document agrees with itself: `holds` (`sp5-c-lesson-lifecycle-oracle.md` §3 item 3 already specifies ownership, quarantine, and tombstone checks for local serving).

### 6. Codex #7 — Unconditional Foreign `USER_CONFIRMED` Rejection Before Fallback

- **Invariant:** Any unsuperseded `USER_CONFIRMED` evidence item bound to a subject outside the lesson's identity/revision or recorded merge lineage must fail both proof verification and live confirmation admission regardless of other qualifying direct or empirical proofs.
- **Sibling sweep:** Audited `src/superbrain/domain/lessons/lifecycle.py::verify_lesson_proof` (`:295`) and `src/superbrain/domain/lessons/_lifecycle_types.py::check_user_confirmed_admission` (`:233`). Verified `merge_lessons` (`conflict_and_merge.py`) already runs `_check_parent_proofs` rejecting foreign branches cleanly.
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure verification helper).
  2. Restore, rollback & migration: `holds` (`_proof_matches_subject` & `merged_targets` validate against exact `(lesson_id, revision)` and `provenance.merged_from`).
  3. Old binaries / version fences: `not applicable` (no schema change).
  4. Every path to the same invariant: `fixed here` (both `verify_lesson_proof` and `check_user_confirmed_admission` now reject foreign `USER_CONFIRMED` proofs *before* subject filtering, empirical fallback, or direct-match short-circuiting).
  5. Concurrency, shutdown & cutoffs: `holds` (O(P) pure tuple membership checks).
  6. Authority, identity & scope: `fixed here` (foreign-lesson confirmations cannot ride alongside valid tool or direct proofs).
  7. Fail closed at limits & unknown: `fixed here` (returns `rejected_approval_subject_mismatch` immediately).
  8. What actually left & to whom: `holds` (blocks invalid proofs before Conflict Review or serving).
  9. The world outside the daemon: `holds` (blocks spliced proof lists with foreign confirmation records).
  10. Evidence & oracles: `fixed here` (`test_r9_policy_none_fail_closed_and_foreign_user_confirmed_proofs` verifies foreign `USER_CONFIRMED` + valid `TOOL_OBSERVED` and foreign `USER_CONFIRMED` + valid direct confirmation both reject with `rejected_approval_subject_mismatch`).
  11. The document agrees with itself: `holds` (`sp5-c-lesson-lifecycle-oracle.md` §4 item 1 matches unconditional per-branch proof validation).

### 7. Codex #8 — Live Overlapping-Peer Re-Evaluation Under Dynamic Policy Changes

- **Invariant:** Conflict Review activation must re-evaluate which peer active lessons are admissible under the live policy right before activation so newly unadmitted-turned-admissible peers are never bypassed even when epoch, store ID, and trust generation remain unchanged.
- **Sibling sweep:** Audited `src/superbrain/domain/lessons/_egress_utils.py` (`admissible_overlapping`, `verify_live_review_guard`) and `src/superbrain/domain/lessons/conflict_and_merge.py` (`run_conflict_review` zero-overlap branch, per-peer Jev loop, and final pre-activation check; plus `reactivate_from_suspended` which evaluates `active_lessons` synchronously against single live `policy`).
- **Lens table:**
  1. Crash between durable steps: `not applicable` (pure transition oracle without intermediate disk writes).
  2. Restore, rollback & migration: `fixed here` (quarantine/tombstone unrestriction mid-review triggers `rules_overlap_policy_peers_changed` even without an epoch bump).
  3. Old binaries / version fences: `not applicable` (no schema change).
  4. Every path to the same invariant: `fixed here` (shared helper `admissible_overlapping` checks initial, zero-overlap `zero_pol`, per-peer `cur_pol`, and final `final_pol` snapshots uniformly).
  5. Concurrency, shutdown & cutoffs: `fixed here` (interleaved policy mutations while holding the same epoch hold safely at `PENDING_CONFLICT_CHECK`).
  6. Authority, identity & scope: `fixed here` (newly unadmitted/untombstoned overlapping peers cannot be ignored).
  7. Fail closed at limits & unknown: `fixed here` (holds with `rules_overlap_policy_peers_changed` instead of activating unchecked).
  8. What actually left & to whom: `holds` (no unchecked overlapping active lesson enters `ACTIVE`).
  9. The world outside the daemon: `holds` (covers custom/snapshot `PolicyProvider` changes removing restrictions without incrementing `policy_epoch`).
  10. Evidence & oracles: `fixed here` (`test_r9_conflict_policy_none_and_dynamic_peer_recheck` covers both zero-overlap unquarantine and Jev-cleared untombstone negative twins + static positive twin).
  11. The document agrees with itself: `holds` (`sp5-c-lesson-lifecycle-oracle.md` §4 item 2).

### 8. Codex #9 — Atomic Jev Budget Cutoff Admission Across Threads and Shared Accounting Store

- **Invariant:** Monthly budget cutoff evaluation and dispatch admission for a reserved Jev invocation must execute atomically under shared accounting serialization before transport slot acquisition or network dispatch.
- **Sibling sweep:** Audited `src/superbrain/ports/selection_eval.py` (`JevAccountingPort.commit_budget_admission`), `src/superbrain/adapters/jev/stub_transport.py` (`InMemoryJevAccountingStore` lock coverage across all 8 store methods + `_budget_denied` set), and `src/superbrain/domain/selection/jev_policy.py` (`_pre_send_stop_reason`, `_send_with_retry`, `_dispatch_once`, `_concurrency_lock`). Verified lock ordering `_concurrency_lock -> _accounting._lock` is strictly acyclic and `reserve_invocation` remains outside `_concurrency_lock` (preserving `_BarrierAccountingStore` barrier tests).
- **Lens table:**
  1. Crash between durable steps: `holds` (unsent blocked reservations cancel atomically via `finally: cancel_unsent_reservation` at `$0` committed spend; sent slots track unknown holds).
  2. Restore, rollback & migration: `holds` (settled/unknown accounting state preserves non-zero reservations identically).
  3. Old binaries / version fences: `not applicable` (in-memory policy/accounting protocol for SP5).
  4. Every path to the same invariant: `fixed here` (`_send_with_retry` serves `select`, `dispatch_queued_select`, rerank step 2, and `send_allowlisted_request`, so every outbound Jev path passes atomic `commit_budget_admission`).
  5. Concurrency, shutdown & cutoffs: `fixed here` (`_concurrency_lock` + `InMemoryJevAccountingStore._lock` serialize both single-engine threads and multi-engine shared-store threads for 100% hard cutoff and 80% background cutoff).
  6. Authority, identity & scope: `fixed here` (concurrent requests cannot overspend a capped period via stale `period_summary` reads).
  7. Fail closed at limits & unknown: `fixed here` (denials return `BUDGET_EXHAUSTED` / `BACKGROUND_CUTOFF_80PCT` and trigger `cancelled_unsent` with `0` transport dispatches for losers).
  8. What actually left & to whom: `holds` (blocked callers produce 0 `Transport.send` calls).
  9. The world outside the daemon: `holds` (no timing sleeps used; deterministic `Barrier` synchronization proves strict mutual exclusion).
  10. Evidence & oracles: `fixed here` (`test_r9_concurrent_budget_cutoff_admission_and_shared_store_serialization` verifies 100% cap, 80% bg cap, 2-engine shared store, and `max_concurrent=2` positive twin).
  11. The document agrees with itself: `holds` (`sp5-a-offline-eval-spec.md` §4 & §5).

### 9. Codex #10 & Subagent R9-3 — Documentation & Differential Evidence Alignment

- **Invariant:** Technical specifications and review notes must state observable implementation guarantees, exclusion scopes, and crash-failure boundaries accurately without overstating reference parity or recovery semantics.
- **Sibling sweep:** Audited `docs/design/sp5-b-license-import-inventory.md` (§3.1, §4, §5 Lens 1 row), `docs/design/sp5-a-offline-eval-spec.md`, `docs/design/sp5-c-lesson-lifecycle-oracle.md`, and `docs/reviews/2026-12-06-sp5-parallel-r8-fix-note.md`.
- **Lens table:**
  1. Crash between durable steps: `fixed here` (`sp5-b-license-import-inventory.md` §4 & §5 Lens 1 updated from `not applicable / atomic` to `holds` with honest per-file `os.replace` + fail-closed `INTEGRITY_FAILURE` reader semantics).
  2. Restore, rollback & migration: `holds` (spec clearly states republication is required after an interrupted multi-file swap).
  3. Old binaries / version fences: `holds` (unlinked v1 JSON rejection documented).
  4. Every path to the same invariant: `holds` (design doc accurately reflects all scanner/importer/reader behaviors).
  5. Concurrency, shutdown & cutoffs: `holds` (Win32 `FILE_FLAG_DELETE_ON_CLOSE` / POSIX lock-held `unlink` behavior described accurately).
  6. Authority, identity & scope: `holds` (`NOTICE` parity and `_format_restricted_labels` scope stated precisely).
  7. Fail closed at limits & unknown: `holds` (mixed-generation read behavior explicitly fail-closed).
  8. What actually left & to whom: `holds` (no overclaim of automatic generation rollback).
  9. The world outside the daemon: `holds` (Windows handle termination and external partial-write failure modes stated plainly).
  10. Evidence & oracles: `fixed here` (superseded `r8-fix-note.md:28` overstated differential claim in header above; `_markdown_fence.py` now delegates directly to `markdown-it-py`).
  11. The document agrees with itself: `fixed here` (`sp5-b-license-import-inventory.md` §3.1, §4, §5 and `r9-fix-note.md` align with code and tests).
