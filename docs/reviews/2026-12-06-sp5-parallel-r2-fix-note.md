# SP5 Parallel Work — Round 2 Review Fix Note (`SP5-R2-F1`, `SP5-R2-F2`)

**Baseline commit:** `bd4ef4bab7e0066589565de88935e0f97e6d683b` (`bd4ef4b`)  
**Previous R1 remediation commit:** `f1d80f3668fbd5359b3bf62c9cffc1115d145201` (`f1d80f3`)  
**Review Round 2 source:** Read-only independent `research` subagent review (`a42055ff`)

---

## Finding 1 — `SP5-R2-F1` (P1): Catalog Scanner & License Classifier Expression Preservation and Fail-Closed Resource Evaluation

### 1. Invariant
Every license-bearing declaration (`SPDX-License-Identifier:` header, frontmatter/manifest `license` field, license/notice text, or enclosing pack license) across a skill and any bundled resource must preserve the complete declared expression and evaluate all restriction, conflict, and unrecognized signals fail-closed—never truncating compound expressions, prefix-matching permissive names onto non-permissive variants, short-circuiting on an early permissive header when contradictory or copyleft clauses follow, or letting an enclosing/skill-level license overwrite an explicit bundled-resource declaration.

### 2. Sibling Sweep
Checked every license parsing, classification, and reporting path across Stream B:
- `scripts/inventory_sp5_catalog.py`:
  - `_SPDX_HEADER_RE`, `_clean_spdx_header_value`, `_extract_spdx_headers`: previously matched only the first identifier token (`[A-Za-z0-9.+_-]+`), dropping trailing `OR ...` / `WITH ...` / `/ ...` clauses. Now captures full header lines (`[^\r\n]+`), strips only comment closers (`-->`, `*/`) and outer quotes, and extracts all SPDX headers present.
  - `_normalize_license_label`: removed the `startswith(...)` prefix loop that falsely mapped `"MIT OR GPL-3.0-only"`, `"MIT / Proprietary"`, `"Apache-2.0 WITH LLVM-exception"`, and `"MIT-style custom"` to `"MIT"` or `"Apache-2.0"`. Keeps exact alias lookup in `_SPDX_ALIAS_MAP`, handles `_SEE_LICENSE_FILE_HINTS` (while retaining `"Proprietary"` if `"proprietary"` / `"all rights reserved"` appears alongside a see-file hint, matching existing `Proprietary. LICENSE.txt has complete terms` frontmatter), and otherwise returns the complete label untruncated.
  - `_extract_license_file_labels` & `_detect_body_restricted_labels`: replaces the single-return short-circuit in `_classify_license_file_bytes` so `LICENSE*`, `NOTICE*`, and `THIRD_PARTY*` files scan all SPDX headers and all body clauses (including restricted copyleft/NC/Proprietary markers even when preceded by `SPDX-License-Identifier: MIT`). `_classify_license_file_bytes` delegates to `_extract_license_file_labels`.
  - `_detect_skill_license`: checks both local `LICENSE*` files and enclosing ancestor `LICENSE*` files using `_extract_license_file_labels`; fails closed (`LicenseStatus.UNKNOWN` + `"unrecognized_license_spdx"`) whenever `chosen not in PERMISSIVE_SPDX_LICENSES` after restricted checks, rather than falsely tagging custom/extended expressions as `LicenseStatus.VERIFIED`.
  - `_classify_bundled_resource_license` (shared helper called from `_build_entry` using `_resolve_resource_label_set`): cleanly separates `LICENSE*` files, `NOTICE`/`THIRD_PARTY*` files, and general bundled assets; scans the full asset for restricted/conflicting SPDX headers or copyleft license boilerplate (`GNU ... General Public License`, `CC-BY-NC`), uses top-of-file preamble `text[:4096]` for standalone permissive SPDX headers (avoiding false `VERIFIED` promotion from documentation code examples deep in `.md` files such as `cua-driver/EMBEDDING.md` line 321), and never overwrites explicit asset SPDX declarations (`GPL-3.0-only`, `Apache-2.0`, `MIT OR GPL-3.0-only`, `Apache-2.0 WITH LLVM-exception`, `MIT-style custom`) with `INHERITED_PACK` or `skill_license`.
- `src/superbrain/domain/catalog/import_validator.py` & `src/superbrain/domain/catalog/__init__.py`:
  - Extracted and exported `is_restricted_license_label` (wrapping `_RESTRICTED_TOKEN_RE` + `RESTRICTED_SPDX_LABELS` + proprietary/NC markers) so scanner and import domain share one source of truth; direct `classify_license_rights` now also treats `"MIT OR GPL-3.0-only"` / `"GPL-3.0-only"` uniformly as `RESTRICTED`. Verified `_classify_single_license` already uses exact membership against `PERMISSIVE_SPDX_LICENSES`.
- `docs/notes/sp5-fixtures/inventory_{agency_agents,local_skills,decisions_needed}_v1.json` & `docs/design/sp5-b-license-import-inventory.md`:
  - Regenerated O6 fixtures with `--generated-at "2026-12-06T07:42:00Z"`: `agency_total=448` (`sha256:aecde157...` unchanged), `local_total=190`, `decision_groups=20`, `total_affected_entries=637`, `sp6_public_export_eligible_count=1`. Local skill `tai-chinh-investopedia` now preserves its untruncated frontmatter string `"CC-BY-NC-4.0 (dữ liệu từ FinLang/investopedia-embedding-dataset)"` (`RESTRICTED`), `references/dataset-sources.md` records `license_clause`, and `resource_file:LICENSE` carries `obligations: ["preserve_license_and_notice"]`. Updated `docs/design/sp5-b-license-import-inventory.md` lines 54 and 69 to match (`dec:local:restricted:66f037cc`).
- `tests/domain/test_sp5_catalog_import.py`:
  - Added `test_scanner_preserves_compound_spdx_notices_and_explicit_asset_licenses` covering compound/custom SPDX expressions, contradictory `NOTICE.txt`, explicit restricted and mismatching permissive asset headers, `import_validator.classify_license_rights`, and a positive `MIT` + matching SPDX asset twin.

### 3. Lens Table

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | not applicable | Catalog scan is read-only/in-memory JSON emission and pure validation; no multi-step store writes. |
| 2 | Restore, rollback and migration rewind state | not applicable | Read-only catalog scan with no cached approval/epoch state; decisions remain `PROPOSED`. |
| 3 | Old binaries, old data, version fences | holds | Fixture `schema_version=1` preserved; regenerated fixtures keep schema compatibility (`test_committed_o6_inventory_fixtures_consistency`). |
| 4 | Every path to the same invariant | fixed here | Frontmatter, manifests, local/ancestor `LICENSE*`, `NOTICE*`, general bundled assets, and `import_validator.classify_license_rights` all enforce full-expression & `is_restricted_license_label` rules through shared helpers. |
| 5 | Concurrency, shutdown and cutoffs | not applicable | Pure synchronous domain validation and single-process read-only file walk bounded against symlink/junction loops. |
| 6 | Authority, identity and scope | holds | Enclosing/parent license never overrides explicit bundled resource/notice declarations; owner decision still required (`needs_decision=True`) whenever any gap or unverified asset exists. |
| 7 | Fail closed at limits and on the unknown | fixed here | Compound (`MIT OR GPL-3.0-only`, `MIT / Proprietary`) and unapproved/custom strings (`Apache-2.0 WITH LLVM-exception`, `MIT-style custom`), contradictory notice bodies, and mismatching asset headers fail closed (`RESTRICTED` / `CONFLICTING` / `UNKNOWN`, `sp6_public_export_eligible=False`). |
| 8 | What actually left, and to whom | holds | Host paths/UUIDs remain normalized via `_normalize_rel_for_portable_id`; checked `inventory_local_skills_v1.json` still contains zero raw user paths or UUIDs. |
| 9 | The world outside the daemon | holds | Zero script execution or mutation of scanned roots; inert bytes read only, and real disk local/agency skills verified deterministic. |
| 10 | Evidence and oracles | fixed here | Positive twin (`positive-mit`) verified `sp6_public_export_eligible=True` alongside negative twins for compound SPDX, contradictory notice, GPL asset, Apache-in-MIT asset, and custom license labels. |
| 11 | The document agrees with itself | fixed here | Updated `docs/design/sp5-b-license-import-inventory.md` (`dec:local:restricted:66f037cc` and full `CC-BY-NC-4.0 (dữ liệu từ FinLang/investopedia-embedding-dataset)` observation) to match regenerated O6 fixtures. |

---

## Finding 2 — `SP5-R2-F2` (P2): Multi-Hop Lesson Merge Provenance Closure and Ancestor Confirmation Preservation

### 1. Invariant
Merging lessons must preserve the transitive closure of contributing identity (`origin_lesson_ids` contains every ID referenced in `merged_from`, preventing self-referential ancestor reuse) and must validate `USER_CONFIRMED` owner confirmations against both direct parents and transitive `merged_from` ancestor revisions and digests rather than silently dropping multi-hop confirmations or bypassing trust/digest checks.

### 2. Sibling Sweep
Checked all lesson merge, proof matching, approval validation, and lifecycle entry points:
- `src/superbrain/domain/lessons/conflict_and_merge.py`:
  - `merge_lessons`: updated `origins` to `sorted(set(lesson_a.provenance.origin_lesson_ids) | set(lesson_b.provenance.origin_lesson_ids) | {lesson_a.lesson_id, lesson_b.lesson_id})` so multi-hop merges (`merge(merge(A, B), C)`, `merge(merge(A, B), merge(C, D))`) satisfy `LessonRecord.__post_init__` (`{pid for pid, _, _ in merged_from}.issubset(origin_lesson_ids)`); widened self-reference guard from `(lesson_a.lesson_id, lesson_b.lesson_id)` to `merged_lesson_id in origins` to block ancestor-ID cycles. Checked diamond merges (`same ancestor appearing via both branches`): `merged_from` set union deduplicates cleanly, while conflicting `(pid, prev)` digests fail closed in `_parent_confirmed_keys`.
  - `_parent_confirmed_keys`: built `subject_targets` over both direct `(parent.lesson_id, parent.revision) -> parent.content_digest` (already digest-verified by `check_policy_admission`) and ancestor `(pid, prev) -> pdigest` from `parent.provenance.merged_from` (raising `INVALID_INPUT` on conflicting `(pid, prev)` digests), and validates every `USER_CONFIRMED` confirmation via shared `lifecycle.validate_approval_subject(...)`.
- `src/superbrain/domain/lessons/lifecycle.py`:
  - Extracted pure `validate_approval_subject(...)` and delegated `validate_approval_tuple(...)` to it after `has_valid_content_digest(lesson)`, giving direct and ancestor confirmation checks a single validation path for `(action, owner_id, lesson_id, lesson_revision, content_digest, store_id, current_trust_generation)`.
  - Checked siblings in `lifecycle.py` & `ports/lessons.py` (`turned out fine`): `_proof_matches_subject` (`lifecycle.py:146-151`) already checks both `(lesson.lesson_id, lesson.revision)` and all `(pid, prev, _)` in `lesson.provenance.merged_from`, so `TOOL_OBSERVED` proof verification handles transitive `merged_from` tuples once `origin_lesson_ids` and ancestor `USER_CONFIRMED` handling are complete. Checked `LessonRecord.__post_init__` (`ports/lessons.py`): `pids.issubset(origins)` and collection size caps remain enforced. Checked `reactivate_from_dormant`, `reactivate_from_suspended`, `resolve_conflicted_lesson`: operate on single restored/conflicted records using live `validate_approval_tuple` and `check_policy_admission`; turned out fine.
- `docs/design/sp5-c-lesson-lifecycle-oracle.md`:
  - Updated §4 item 1 (`origin_lesson_ids` transitive closure including `{A.lesson_id, B.lesson_id}` across multi-hop merges and direct + ancestor `merged_from` validation of `USER_CONFIRMED` approvals).
- `tests/domain/test_sp5_lesson_conflict_merge.py`:
  - Added `test_r2_f2_multi_hop_merge_preserves_origins_and_ancestor_user_confirmations` verifying `merge(merge(A, B), C)` and `merge(merge(A, B), merge(C, D))` (`TOOL_OBSERVED`), ancestor-ID cycle rejection, multi-hop `USER_CONFIRMED` failures (missing merge approval, stale ancestor `trust_generation`, tampered ancestor digest in `merged_from`), and positive twins (`merge(pm1, unconfirmed_cand)` retaining `USER_CONFIRMED` count=2 and `merge(pm1, pc)` retaining count=3).

### 3. Lens Table

| # | Lens | Status | Notes |
|---|---|---|---|
| 1 | Crash between two durable steps | holds | `merge_lessons` remains pure, validating admission, transitions, approval, and ancestor lineage before emitting atomic superseded records + merged child + ledger entry. |
| 2 | Restore, rollback and migration rewind state | fixed here | `_parent_confirmed_keys` enforces live `current_trust_generation` and `store_id` on both direct parent and ancestor `USER_CONFIRMED` proofs, failing closed on stale generation after rewind/restore. |
| 3 | Old binaries, old data, version fences | holds | `LessonProvenance`, `LessonRecord`, and fixture schemas unchanged; ancestor `merged_from` tuples remain exact 3-tuples `(lesson_id, revision, content_digest)`. |
| 4 | Every path to the same invariant | fixed here | Direct parents and transitive ancestors share `validate_approval_subject`; `TOOL_OBSERVED` (`_proof_matches_subject`) and `USER_CONFIRMED` (`_parent_confirmed_keys`) now agree on transitive `merged_from` lineage. |
| 5 | Concurrency, shutdown and cutoffs | not applicable | Pure synchronous domain computation; merged children enter `PENDING_CONFLICT_CHECK` (or `CANDIDATE`) before any serving or Jev dispatch. |
| 6 | Authority, identity and scope | fixed here | Merge checks same `owner_id`, enforces `lesson_confirm` for ancestor/parent proofs and `approve` binding new `content_digest`, rejects ancestor ID cycles (`merged_lesson_id in origins`), and rejects conflicting ancestor digests across branches. |
| 7 | Fail closed at limits and on the unknown | fixed here | Missing merge approval, stale `trust_generation`, tampered `merged_from` digest, conflicting diamond digests, and missing/invalid proofs all raise `BrainError(INVALID_INPUT)` or stay at `CANDIDATE`. |
| 8 | What actually left, and to whom | holds | Merged `lineage` stays monotonic union; no internal IDs/lineage enter outbound Jev payloads (`PENDING_CONFLICT_CHECK` still runs egress + allowlist sanitization). |
| 9 | The world outside the daemon | holds | Pure domain module with zero filesystem, subprocess, or network I/O. |
| 10 | Evidence and oracles | fixed here | Added multi-hop `TOOL_OBSERVED` (`A+B+C`, `A+B+C+D`), negative twins (cycle, missing merge approval, stale trust generation, tampered `merged_from` digest), and positive twins (`pm1+cand`, `pm1+pc`). |
| 11 | The document agrees with itself | fixed here | Updated `docs/design/sp5-c-lesson-lifecycle-oracle.md` §4 to match transitive `origin_lesson_ids` closure and ancestor `USER_CONFIRMED` validation. |
