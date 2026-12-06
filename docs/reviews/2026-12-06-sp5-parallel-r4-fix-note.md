# SP5 Parallel Round 4 Remediation Fix Note

**Target baseline prior to remediation:** `b9db469b99984a3c20386bf5f9a9a44f3c505ac0` (branch `sp5_parallel_work`)  
**Reviewers answered:** Codex CLI R4 (`codex-sp5-review-r4.md`, Verdict `CHANGES_REQUESTED`, blocking `F1`–`F8` + `F9`) and Read-Only Research Subagent R4 (`0cc4486d`, Verdict `CHANGES_REQUESTED`, blocking `Findings 1`–`3` + parity `Finding 4`).

---

## Finding 1 — `Codex F1` + `Subagent F2` + `Subagent F3` (Legal Filename Variants & CommonMark Fenced Block Stripping)

1. **Invariant:** License extraction across every legal filename variant and Markdown container must inspect all authoritative declarations while stripping only valid fenced sample blocks.
2. **Sibling sweep:**
   - `src/superbrain/domain/catalog/_license_evidence.py`: replaced exact-set `LICENSE_FILENAMES` / finite `is_notice_candidate_name` lookups with suffix-safe regex matchers `is_license_filename` and `is_notice_candidate_name` (excluding non-legal code/binary/structured suffixes via `_NON_LEGAL_SUFFIXES` while capturing `NOTICE.*`/`NOTICE-*`/`LICENSE.*`/`LICENCE.*`/`COPYING*`, unifying `COPYING.md` as a root/bundled license artifact); replaced naive `_FENCE_START_RE` in `strip_markdown_fenced_blocks` with CommonMark 0–3 indent, blockquote container (`>`), list-item container indent, backtick/tilde inline-span rejection (`marker[0] not in info`), and outer-fence length rules; passed `is_markdown=True` into `extract_license_file_labels` for `.md`/`.markdown` legal files; wired `is_license_filename` across local/enclosing/resource paths in `reconcile_bundle_license_bytes`.
   - `scripts/inventory_sp5_catalog.py`: updated `_detect_skill_license` (local dir and nearest enclosing dir walk), `_build_entry`, and `_classify_bundled_resource_license` to use `is_license_filename` and pass `is_markdown=True` to `extract_license_file_labels`.
   - `src/superbrain/domain/catalog/import_validator.py`: inherits generalized filename/fence classification directly via `reconcile_bundle_license_bytes` (checked no parallel filename list exists here).
   - `src/superbrain/ports/catalog_import.py`: checked `SCRIPT_EXTENSIONS` / `normalize_bundle_rel_path` (no separate notice/license filename filter present).
3. **Lens table:**
   | # | Lens | Status & Reason |
   |---|---|---|
   | 1 | Crash between two durable steps | `not applicable` — pure byte classification & regex/line-parser helpers without durable state. |
   | 2 | Restore, rollback and migration rewind state | `not applicable` — pure stateless text/filename classification independent of persisted generations. |
   | 3 | Old binaries, old data, version fences | `holds` — scanner & O6 fixtures retain `schema_version = 1`; existing clean bundles classify identically. |
   | 4 | Every path to the same invariant | `fixed here` — shared helpers (`is_license_filename`, `is_notice_candidate_name`, CommonMark `strip_markdown_fenced_blocks`, `extract_license_file_labels(..., is_markdown=is_md)`) serve both direct import validation and O6 scanning. |
   | 5 | Concurrency, shutdown and cutoffs | `holds` — single-pass linear line scan preserves unbounded full-file coverage without regex backtracking or caps. |
   | 6 | Authority, identity and scope | `holds` — filename normalization passes through `normalize_bundle_rel_path` and cannot escape bundle scope. |
   | 7 | Fail closed at limits and on the unknown | `fixed here` — variant legal filenames (`NOTICE.vendor.txt`, `LICENSE.GPL`, `COPYING.LESSER`, `COPYING.md`), inline backtick/tilde spans, 4-space lines, and ended containers now reach strict copyleft/`All rights reserved`/unrecognized checks. |
   | 8 | What actually left, and to whom | `fixed here` — restricted `NOTICE*`/`LICENSE*`/`COPYING*` variants and un-fenced declarations block public admission (`ScopeKind.PUBLIC` and `sp6_public_export_eligible`). |
   | 9 | The world outside the daemon | `holds` — operates solely on decoded in-memory bytes; non-legal extension guard prevents misclassifying scripts/binaries. |
   | 10 | Evidence and oracles | `fixed here` — added positive & negative twins in `test_sp5_catalog_import.py` (`test_r4_catalog_*`) and verified O6 fixtures (`448`/`190`/`637`/`20`/`1`). |
   | 11 | The document agrees with itself | `fixed here` — updated `docs/design/sp5-b-license-import-inventory.md` §3.1 and §5 Lens #4/#7 rows. |

---

## Finding 2 — `Codex F2` + `Subagent F1` + `Subagent F4` (Admitted Byte Reconciliation, Per-Resource Public Notice & Parity)

1. **Invariant:** Every admitted license claim across both skill and bundled resources—including conditional redistribution notice obligations and inherited-pack claims—must be reconciled against the hashed bytes under identical scanner and direct-import rules.
2. **Sibling sweep:**
   - `src/superbrain/domain/catalog/_license_evidence.py`: widened `_record_contradiction` and `reconcile_bundle_license_bytes` via `_ADMITTED_PERMISSIVE_STATUSES = (LicenseStatus.VERIFIED, LicenseStatus.INHERITED_PACK)` so `INHERITED_PACK` metadata in `PROJECT`/`OWNER` scopes cannot bypass conflicting, unrecognized, or mismatched bytes; included `SKILL.md` frontmatter in `SKILL.md` resource metadata checks and checked empty-body metadata mismatches (`SKILL.md`, manifests, ordinary assets); returned `verified_notice_labels: frozenset[str]` mapping every permissive label backed by verified non-empty `LICENSE*`/`NOTICE*` bytes; rejected stray permissive `NOTICE*` files declaring a permissive license absent from all non-notice declarations (`Subagent F4` parity).
   - `src/superbrain/domain/catalog/import_validator.py`: updated `ScopeKind.PUBLIC` gate in `validate_import_candidate` to require `required_notice_labels <= verified_notice_labels` across **all** conditional licenses on both `skill_license` and bundled `resources`.
   - `scripts/inventory_sp5_catalog.py`: updated `_build_entry` and `_classify_bundled_resource_license` so `NOTICE*` matches declared non-notice resource licenses too, `sp6_eligible`/`needs_decision` verify `required_notice_labels <= verified_notice_labels`, and `_detect_skill_license` selects `chosen_restricted` deterministically via `max(unique_labels, key=lambda s: (len(s), s))`.
   - Checked `src/superbrain/ports/catalog_import.py` (`ATTRIBUTION_OR_NOTICE_LICENSES`, `PERMISSIVE_SPDX_LICENSES`): shared single source of truth across all callers.
3. **Lens table:**
   | # | Lens | Status & Reason |
   |---|---|---|
   | 1 | Crash between two durable steps | `not applicable` — stateless validation and classification over in-memory byte payloads. |
   | 2 | Restore, rollback and migration rewind state | `holds` — approval replay over identical bytes with mutated `SKILL.md` frontmatter-only resource labels or notice metadata fails closed. |
   | 3 | Old binaries, old data, version fences | `holds` — all 19 existing `import_cases_v1.json` fixtures (including `case_11` `INHERITED_PACK` rejection) keep exact contract semantics. |
   | 4 | Every path to the same invariant | `fixed here` — `VERIFIED` and `INHERITED_PACK`, `SKILL.md`/manifest/notice/asset paths, and scanner-vs-validator `NOTICE*` permissive mismatch rules now align. |
   | 5 | Concurrency, shutdown and cutoffs | `holds` — deterministic resource iteration and order-independent `chosen_restricted` label selection. |
   | 6 | Authority, identity and scope | `fixed here` — `PROJECT` / `OWNER` scopes no longer exempt `INHERITED_PACK` from byte reconciliation; `PUBLIC` binds conditional resource notices. |
   | 7 | Fail closed at limits and on the unknown | `fixed here` — missing resource notice in `PUBLIC`, conflicting `NOTICE*` permissive label, `INHERITED_PACK` byte contradictions, and `SKILL.md` frontmatter replay mismatch fail closed. |
   | 8 | What actually left, and to whom | `fixed here` — notice-free skill (`0BSD`) cannot export conditional (`Apache-2.0`) asset publicly without verified notice bytes in bundle closure. |
   | 9 | The world outside the daemon | `holds` — checks inspect caller-supplied hashed resource bytes directly without trusting external claims. |
   | 10 | Evidence and oracles | `fixed here` — added positive & negative twins for every path (`test_r4_catalog_*`), including multi-license notices and order-reversed restricted files. |
   | 11 | The document agrees with itself | `fixed here` — aligned `docs/design/sp5-b-license-import-inventory.md` §3.1 bullet 4 and §4 bullet 2 to require verified notice bytes across skill and every conditional bundled resource. |

---

## Finding 3 — `Codex F3` + `SP5-R3-N1` (Live Proof Reassessment, Merge Receipt Requirement & Serving/Egress Gating)

1. **Invariant:** Lifecycle transitions, serving eligibility, and egress eligibility that rely on human confirmation approvals or merged provenance must always verify live authority and bound approval receipts before activation or serving.
2. **Sibling sweep:**
   - `src/superbrain/domain/lessons/lifecycle.py`: updated `_verify_user_confirmed_proof` to require explicit valid `merge_approval` matching `provenance.merge_approval_id` across **all** lifecycle states (not only `CANDIDATE`/`DORMANT`); added explicit `merge_approval` validation inside `verify_lesson_proof` whenever provided; updated `check_policy_admission` to enforce live `(policy.store_id, policy.trust_generation)` on non-`CANDIDATE`/`DORMANT` `USER_CONFIRMED` lessons (while preserving dormant reactivation via a fresh direct current-generation confirmation).
   - `src/superbrain/domain/lessons/conflict_and_merge.py`: updated `evaluate_lesson_lifecycle_oracle` so `run_conflict_review` executes strictly when `proof_res.verified` is `True` (setting `NOT_RUN_UNVERIFIED` when proof fails); updated `run_conflict_review` directly to accept `merge_approval`/`allow_proposed_taxonomy` and reject invalid/stale `USER_CONFIRMED` candidates fail-closed.
   - Sibling callers checked: `_egress_utils.evaluate_lesson_egress`, `evaluate_serving_eligibility`, `reactivate_from_dormant`, `resolve_conflicted_lesson`, `reactivate_from_suspended` (all enforce `check_policy_admission` or `validate_approval_tuple` against live `policy`).
3. **Lens table:**
   | # | Lens | Status & Reason |
   |---|---|---|
   | 1 | Crash between two durable steps | `not applicable` — pure domain state transitions emitting immutable `(LessonRecord, LessonLedgerEntry)` tuples. |
   | 2 | Restore, rollback and migration rewind state | `fixed here` — generation advances (`trust_generation` 1 -> 2) block stale pending reassessment activation, active `USER_CONFIRMED` serving/egress, and unreceipted ancestor verification. |
   | 3 | Old binaries, old data, version fences | `holds` — `LessonEgressPolicy.trust_generation` defaults cleanly to `1`. |
   | 4 | Every path to the same invariant | `fixed here` — `verify_lesson_proof`, `verify_and_queue_conflict_check`, `run_conflict_review`, `evaluate_lesson_lifecycle_oracle`, `evaluate_serving_eligibility`, and `evaluate_lesson_egress` enforce identical live authority + receipt checks. |
   | 5 | Concurrency, shutdown and cutoffs | `holds` — pure synchronous checks without bypassing or partial state updates. |
   | 6 | Authority, identity and scope | `fixed here` — no merged `USER_CONFIRMED` record can verify or activate without its matching `merge_approval` receipt and live `(store_id, trust_generation)`. |
   | 7 | Fail closed at limits and on the unknown | `fixed here` — missing receipts, invalid `merge_approval` receipts, and failed proofs fail closed (`NOT_RUN_UNVERIFIED`). |
   | 8 | What actually left, and to whom | `fixed here` — gen-1 `USER_CONFIRMED` lessons are excluded from `send_egress_lesson_batch` under gen-2 while unaffected `L3` still ships. |
   | 9 | The world outside the daemon | `holds` — pure domain checks independent of external adapters. |
   | 10 | Evidence and oracles | `fixed here` — updated lines 1065 & 1179 in `test_sp5_lesson_conflict_merge.py` and added `test_r4_lifecycle_reassessment_*` including dormant ancestor + new direct gen-2 reactivation twins. |
   | 11 | The document agrees with itself | `fixed here` — updated `docs/design/sp5-c-lesson-lifecycle-oracle.md` §4 with mandatory receipt & proof-gated Conflict Review rules. |

---

## Finding 4 — `Codex F4` (Mixed-Proof Parent Branch Validation & Merge-Time / Reassessment Parity)

1. **Invariant:** Merge admission must validate every branch's confirmation lineage unconditionally regardless of the branch's primary source label and admit children only when standalone proof verification passes.
2. **Sibling sweep:**
   - `src/superbrain/domain/lessons/conflict_and_merge.py` (`merge_lessons`): made `if src_errs: raise _invalid(src_errs[0])` unconditional across every branch regardless of `src.source` (preventing a `TOOL_OBSERVED` mixed parent from carrying stale `USER_CONFIRMED` ancestors past merge); deleted the bespoke `elif approval is not None and parent_uc_keys and uc_allowed:` fallback so merge admission relies solely on `verify_lesson_proof` parity.
   - `src/superbrain/domain/lessons/lifecycle.py` (`verify_lesson_proof`, `_verify_user_confirmed_proof`, `check_policy_admission`): aligned ancestor confirmation verification and live authority checks across direct and mixed-lineage records.
3. **Lens table:**
   | # | Lens | Status & Reason |
   |---|---|---|
   | 1 | Crash between two durable steps | `not applicable` — `merge_lessons` validates all parents and proofs before emitting any transition result. |
   | 2 | Restore, rollback and migration rewind state | `fixed here` — stale `trust_generation` confirmations on `TOOL_OBSERVED` mixed parents fail closed after generation bump. |
   | 3 | Old binaries, old data, version fences | `holds` — schema version and `LessonProvenance` shape unchanged. |
   | 4 | Every path to the same invariant | `fixed here` — deleted the divergent merge-only fallback so `merge_lessons` and standalone `verify_lesson_proof` agree 100%. |
   | 5 | Concurrency, shutdown and cutoffs | `holds` — linear check across `(lesson_a, lesson_b)` and deduped proofs before superseding. |
   | 6 | Authority, identity and scope | `fixed here` — empirical proof presence or valid sibling branch can no longer promote/preserve a branch holding invalid/stale confirmations. |
   | 7 | Fail closed at limits and on the unknown | `fixed here` — any single stale/missing branch confirmation raises `BrainError(INVALID_INPUT)`. |
   | 8 | What actually left, and to whom | `holds` — unapproved or stale merges remain non-egressible (`CANDIDATE`). |
   | 9 | The world outside the daemon | `holds` — pure domain validation. |
   | 10 | Evidence and oracles | `fixed here` — added `WORLD` mixed `TOOL_OBSERVED`+`USER_CONFIRMED` parent gen-2 re-merge negative twin in `test_r4_lifecycle_reassessment_*`. |
   | 11 | The document agrees with itself | `fixed here` — updated `docs/design/sp5-c-lesson-lifecycle-oracle.md` §4 bullet 1. |

---

## Finding 5 — `Codex F5` (Post-Reservation Policy Lookup Failure Cleanup in `JevSelectionPolicyEngine`)

1. **Invariant:** Any error or denial raised after an invocation budget reservation must settle that reservation as cancelled-unsent with zero transport dispatch and zero committed spend.
2. **Sibling sweep:**
   - `src/superbrain/domain/selection/jev_policy.py`: added `_safe_lineage_ok` catching `(BrainError, RuntimeError, LookupError, OSError)` inside both `_policy_stop` and `select`; wrapped the entire post-reservation verification and slot-acquisition section of `_send_with_retry` in `try ... finally` keyed on `dispatched` + `slot_acquired` so **any** failure or exception between `reserve_invocation` and `_dispatch_once` calls `cancel_unsent_reservation(inv_id)` and releases `self._in_flight`.
   - Checked all callers of `_send_with_retry` (`_run_remote_select` Request 1, Request 2 rerank, `select`, `dispatch_queued_select`, `send_allowlisted_request`): all traverse this single `try ... finally` boundary.
   - Checked `_dispatch_once`: already wraps `self._transport.send` with `try ... finally` marking unknown outcome and discarding `inv_id` under lock.
3. **Lens table:**
   | # | Lens | Status & Reason |
   |---|---|---|
   | 1 | Crash between two durable steps | `fixed here` — reservation created in `reserve_invocation` is deterministically cancelled if post-reservation policy/lineage lookup fails before dispatch. |
   | 2 | Restore, rollback and migration rewind state | `holds` — `policy_epoch` and `is_restricted` lookup errors map cleanly to `POLICY_UNAVAILABLE` fallback. |
   | 3 | Old binaries, old data, version fences | `holds` — `SelectionTrace` and `JevInvocationAccountingRecord` schemas unchanged. |
   | 4 | Every path to the same invariant | `fixed here` — direct select, Request 2 rerank, retries, queued select, and allowlisted requests share `_send_with_retry` cleanup. |
   | 5 | Concurrency, shutdown and cutoffs | `fixed here` — acquired slots are also discarded under `_concurrency_lock` on abort before `_dispatch_once`. |
   | 6 | Authority, identity and scope | `holds` — uncertain `is_restricted` lookup fails closed without leaking to transport. |
   | 7 | Fail closed at limits and on the unknown | `fixed here` — `BrainError`, `OSError`, `RuntimeError`, and `LookupError` from `is_restricted` degrade to `SelectorPath.RULES` (`POLICY_UNAVAILABLE`). |
   | 8 | What actually left, and to whom | `fixed here` — zero outbound transport payloads leave when post-reservation `is_restricted` raises. |
   | 9 | The world outside the daemon | `holds` — accounting store receives `cancelled_unsent` (`$0` committed) instead of dangling reserved charge. |
   | 10 | Evidence and oracles | `fixed here` — added R4 twin tests across direct, rerank, retry, queued, and allowlisted paths (`test_r4_post_reservation_lookup_failure_*`). |
   | 11 | The document agrees with itself | `holds` — matches `docs/design/sp5-a-offline-eval-spec.md` §4.4 pre-send accounting guarantees. |

---

## Finding 6 — `Codex F6` (Atomic Concurrency Cap Enforcement in `JevSelectionPolicyEngine`)

1. **Invariant:** Checking remaining concurrency headroom and acquiring the in-flight dispatch slot must execute as one atomic step before outbound transport.
2. **Sibling sweep:**
   - `src/superbrain/domain/selection/jev_policy.py`: added `self._concurrency_lock = threading.Lock()`, performed check-and-insert (`len(self._in_flight) >= post_snap.max_concurrent` else `self._in_flight.add(inv_id)`) strictly inside `with self._concurrency_lock:` without holding the lock across external port/clock/transport callbacks (preventing deadlock on reentrant callbacks), guarded `_pre_send_stop_reason` reads and `_dispatch_once` `self._in_flight.discard(inv_id)` with `self._concurrency_lock`, and rechecked `deadline_ns` after slot acquisition with automatic lock-guarded rollback on cutoff.
   - Checked `enqueue_select` / `dispatch_queued_select` / `send_allowlisted_request`: all concurrent dispatch callers share `_send_with_retry` and `_dispatch_once`.
3. **Lens table:**
   | # | Lens | Status & Reason |
   |---|---|---|
   | 1 | Crash between two durable steps | `fixed here` — slot rollback and `cancel_unsent_reservation` remain coupled in `try ... finally`. |
   | 2 | Restore, rollback and migration rewind state | `holds` — no persistent state mutated on concurrency rejection. |
   | 3 | Old binaries, old data, version fences | `holds` — no wire/schema changes. |
   | 4 | Every path to the same invariant | `fixed here` — select, rerank, retries, queued select, and allowlisted requests share `_concurrency_lock`. |
   | 5 | Concurrency, shutdown and cutoffs | `fixed here` — two racing senders cannot both acquire the final `max_concurrent=1` slot; transport errors deterministically release slots in `finally`. |
   | 6 | Authority, identity and scope | `holds` — lock is held strictly in-memory around `_in_flight`, never across external ports. |
   | 7 | Fail closed at limits and on the unknown | `fixed here` — excess concurrent request returns `CONCURRENCY_OR_QUEUE_FULL` cleanly. |
   | 8 | What actually left, and to whom | `fixed here` — losing concurrent request performs zero transport sends and records `jev_sent_candidate_ids == ()`. |
   | 9 | The world outside the daemon | `holds` — outbound transport sees at most `max_concurrent` concurrent calls. |
   | 10 | Evidence and oracles | `fixed here` — added real 2-thread `threading.Barrier` race tests (`direct_vs_direct`, `queued_vs_allowlisted`) + error slot-release test. |
   | 11 | The document agrees with itself | `holds` — matches `docs/design/sp5-a-offline-eval-spec.md` §4.4 concurrency cap rules. |

---

## Finding 7 — `Codex F7` (Coherent Inventory Publication, Writer Serialization, Malformed Timestamp Handling & Verified Read Binding)

1. **Invariant:** Inventory generation verification must certify only a serialized, schema-valid snapshot whose decisions derive from those exact inventory bytes, and consumers must act strictly on those verified payloads.
2. **Sibling sweep:**
   - `scripts/inventory_sp5_catalog.py`:
     - Embedded `source_report_digests` directly at `scan_catalogs` derivation time.
     - Added `_validate_coherent_reports` in `write_inventory_reports`: verifies valid matching ISO-UTC `generated_at` across all three inputs, recomputes `_build_decisions_report(agency.entries, local.entries, ts)` to verify `decisions` and summary counts match the supplied inventories even when `generated_at` collides, and verifies any preset `source_report_digests` matches exact serialized digests.
     - Added `_inventory_publish_lock(output_dir)` (per-resolved-dir `threading.Lock` + temp-dir OS file lock via `msvcrt.locking` on Windows / `fcntl.flock` on POSIX) serializing writers and verified readers without creating untracked `.lock` files inside `docs/notes/sp5-fixtures`.
     - Added `load_verified_inventory_generation(output_dir)` performing locked single-read byte hashing, JSON parsing, strict `schema_version == 1` & `catalog_kind` checks, `isinstance(gen_val, str)` + `parse_iso_utc` validation before set construction (raising `BrainError(INTEGRITY_FAILURE)` instead of `TypeError`), and `source_report_digests` verification (failing closed on unlinked legacy v1 reports); `verify_inventory_generation` delegates to `load_verified_inventory_generation`.
   - `docs/design/sp5-b-license-import-inventory.md` (§4, §5): mandated `load_verified_inventory_generation` for SP6 consumption without TOCTOU re-open and documented fail-closed handling for unlinked legacy v1 reports.
3. **Lens table:**
   | # | Lens | Status & Reason |
   |---|---|---|
   | 1 | Crash between two durable steps | `fixed here` — locked staging, `fsync`ed temps, `decisions` promoted last, and cohesive pre-write digest/content checks ensure interrupted or mismatched writes cannot verify. |
   | 2 | Restore, rollback and migration rewind state | `fixed here` — stale decisions sharing an identical `generated_at` are rejected at write time. |
   | 3 | Old binaries, old data, version fences | `fixed here` — legacy unlinked v1 reports and wrong `schema_version` / `catalog_kind` fail closed with `BrainError(INTEGRITY_FAILURE)` with explicit regeneration contract documented in §4. |
   | 4 | Every path to the same invariant | `fixed here` — `scan_catalogs`, `write_inventory_reports`, `load_verified_inventory_generation`, `verify_inventory_generation`, and §4 SP6 contract align on the same coherent generation invariant. |
   | 5 | Concurrency, shutdown and cutoffs | `fixed here` — `_inventory_publish_lock` serializes concurrent writers and verified readers per target directory. |
   | 6 | Authority, identity and scope | `holds` — lock files reside in OS temp dir hashed by resolved path; zero stray workspace files. |
   | 7 | Fail closed at limits and on the unknown | `fixed here` — list/dict/bad `generated_at`, truncated JSON, wrong `schema_version`, mismatched `decisions`, and missing `source_report_digests` all raise `BrainError(INTEGRITY_FAILURE)`. |
   | 8 | What actually left, and to whom | `fixed here` — SP6 cannot export against unverified or mismatched inventory artifacts. |
   | 9 | The world outside the daemon | `fixed here` — consumers receive the parsed objects from the exact hashed bytes (`load_verified_inventory_generation`), eliminating TOCTOU re-open. |
   | 10 | Evidence and oracles | `fixed here` — added tests for stale matching-timestamp decisions, list `generated_at`, unlinked legacy v1, `load_verified_inventory_generation`, and 4-worker concurrent `write_inventory_reports`. |
   | 11 | The document agrees with itself | `fixed here` — updated `docs/design/sp5-b-license-import-inventory.md` §4 & §5 Lens #1/#3/#5/#9 rows. |

---

## Finding 8 — `Codex F8` (Live Policy Authority Rechecks on Stream C Outbound Entry Points)

1. **Invariant:** Every external outbound invocation or batch dispatch must authorize its payload against live policy immediately before dispatch.
2. **Sibling sweep:**
   - `src/superbrain/domain/lessons/conflict_and_merge.py`: defined `PolicyProvider = Callable[[], LessonEgressPolicy]` and `_read_live_policy` catching `(BrainError, RuntimeError, LookupError, OSError)`; added optional `policy_provider` across `run_conflict_review`, `evaluate_lesson_lifecycle_oracle`, and `send_egress_lesson_batch`.
     - `run_conflict_review` re-reads `policy_provider` before **every** `conflict_checker.check_conflict(payload)` call (checking `cur_pol` non-None, `policy_epoch`, `jev_enabled`, `check_policy_admission`, `check_lineage_egress`, and outbound sanitization) AND immediately before `activate_checked`.
     - `send_egress_lesson_batch` re-reads `policy_provider` immediately before `receiver.send_batch(batch)` and re-filters via `_filter_egress_batch` whenever live policy changes so newly revoked items stay local-only while unaffected lessons (e.g. `L3`) still ship cleanly (and provider errors yield 0 outbound calls).
   - `src/superbrain/domain/lessons/__init__.py`: exported `PolicyProvider`.
   - Stream A comparison (`jev_policy.py`): already wraps `policy_port.current_snapshot()` & `is_restricted()` per send; Stream C now provides matching dynamic re-read semantics at both direct domain outbound boundaries.
3. **Lens table:**
   | # | Lens | Status & Reason |
   |---|---|---|
   | 1 | Crash between two durable steps | `not applicable` — domain functions do not persist partial batches; failed live checks leave lessons `PENDING_CONFLICT_CHECK` or emit `sent=False`. |
   | 2 | Restore, rollback and migration rewind state | `fixed here` — policy epoch/egress changes during conflict checks halt remaining outbound calls cleanly. |
   | 3 | Old binaries, old data, version fences | `holds` — optional `policy_provider: PolicyProvider | None = None` preserves source compatibility with snapshot callers. |
   | 4 | Every path to the same invariant | `fixed here` — both `run_conflict_review` and `send_egress_lesson_batch` (and `evaluate_lesson_lifecycle_oracle`) support live re-read via `policy_provider`. |
   | 5 | Concurrency, shutdown and cutoffs | `fixed here` — callback #2 is skipped immediately if callback #1 mutated/disabled Jev or revoked egress. |
   | 6 | Authority, identity and scope | `fixed here` — live `policy_epoch`, `trust_generation`, admission, and `repo_policies` re-verified immediately before each outbound call. |
   | 7 | Fail closed at limits and on the unknown | `fixed here` — `policy_provider` failures or `None` fail closed (`policy_unavailable` / `held_pending_result`) with 0 calls. |
   | 8 | What actually left, and to whom | `fixed here` — revoked source in `send_egress_lesson_batch` is dropped prior to `send_batch` while unaffected sources still ship. |
   | 9 | The world outside the daemon | `fixed here` — outbound ports receive only items still authorized under live authority at dispatch time. |
   | 10 | Evidence and oracles | `fixed here` — added tests for multi-overlap `policy_provider` mutation during callback #1 (revoked repo & disabled Jev) + positive twin, plus pre-send `send_egress_lesson_batch` revocation & provider error twins. |
   | 11 | The document agrees with itself | `fixed here` — updated `docs/design/sp5-c-lesson-lifecycle-oracle.md` §4 bullet 2 to document `policy_provider` live re-check. |

---

## Finding 9 — `Codex F9` (Isolated Authority Tests, Pre-Packing Threshold Twin, Synthetic Full Pass & Design Doc Parity)

1. **Invariant:** Every security/filter claim must have a test reaching its specific guard and matching documentation across design specs.
2. **Sibling sweep:**
   - `tests/domain/test_sp5_lesson_conflict_merge.py`: updated `test_r3_lifecycle_reassessment_per_branch_authority_and_diamond_merge` to supply a matching-subject `LessonApprovalEvidence` for `r3-no-ctx`, asserting `rejected_missing_store_id` when only `expected_store_id` is omitted and `rejected_missing_trust_generation` when only `current_trust_generation` is omitted.
   - `tests/domain/test_sp5_offline_eval.py`: added `candidate_count_cap=1` + exact-token-budget threshold twin proving `0.29` items are filtered BEFORE cap/token packing; updated `syn_thr` `expected_metrics` (`mean_tokens_used=97.5`, `no_match_abstention_accuracy=1.0`, `no_match_false_positive_rate=0.0`, `cap_truncated_count=0`, `no_match_fp_delta=0.0`) and asserted `syn_res.passed is True` and `syn_res.mismatches == ()`.
   - Design specs updated: `docs/design/sp5-a-offline-eval-spec.md` §5 (sibling `_eval_helpers`/`_jev_types` imports), `docs/design/sp5-b-license-import-inventory.md` §3.1 & §4 (conditional notice bytes, verified generation load, legacy v1 error contract), and `docs/design/sp5-c-lesson-lifecycle-oracle.md` §4 (`"owner_approved"` alongside `"proposed_pending_owner_approval"`, `policy_provider`).
3. **Lens table:**
   | # | Lens | Status & Reason |
   |---|---|---|
   | 1 | Crash between two durable steps | `not applicable` — test assertions and markdown documentation alignment only. |
   | 2 | Restore, rollback and migration rewind state | `fixed here` — isolated `rejected_missing_trust_generation` assertion reaches the trust-generation guard directly. |
   | 3 | Old binaries, old data, version fences | `fixed here` — Stream B docs explicitly specify fail-closed handling for unlinked legacy v1 reports. |
   | 4 | Every path to the same invariant | `fixed here` — tight cap/token test proves pre-pack filtering path vs post-pack path; doc §3.1 agrees with §4. |
   | 5 | Concurrency, shutdown and cutoffs | `fixed here` — tight `cap=1` + exact token budget directly distinguishes cutoff ordering. |
   | 6 | Authority, identity and scope | `fixed here` — isolated `store_id` vs `trust_generation` tests reach exact authority guards without earlier subject mismatch masking them. |
   | 7 | Fail closed at limits and on the unknown | `holds` — offline replay & synthetic verification fail closed on threshold violations and unexpected metrics. |
   | 8 | What actually left, and to whom | `holds` — outbound Stream B/C contracts in §4 match implemented restrictions. |
   | 9 | The world outside the daemon | `holds` — synthetic verification checks end-to-end JSON fixture metrics. |
   | 10 | Evidence and oracles | `fixed here` — `syn_res.passed is True` and isolated guard twins eliminate weak assertions. |
   | 11 | The document agrees with itself | `fixed here` — all three Stream A/B/C design documents updated to match code and tests verbatim. |
