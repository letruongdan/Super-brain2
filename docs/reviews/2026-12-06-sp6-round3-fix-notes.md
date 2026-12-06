# SP6 Round-3 Independent Review Fix Notes

- **Target branch:** `sp6_parallel_work`
- **Remediated baseline:** `eb7de8d4ff25b8fef2774677083116ff19513e40` (Round-2 remediation commit)
- **Independent reviewer:** Fresh `research` subagent (`e24f039d-f0f9-4e69-a6a8-81f1d2d2ab26`)
- **Regression suite:** [`tests/domain/test_sp6_review_round3.py`](../../tests/domain/test_sp6_review_round3.py) *(Note: Round-3 `P1-1` path privacy was superseded by the owner-approved SP1 D6 boundary in [`2026-12-06-sp6-round5-fix-notes.md`](2026-12-06-sp6-round5-fix-notes.md); `P2-1` URL userinfo was closed in [`2026-12-06-sp6-round4-fix-notes.md`](2026-12-06-sp6-round4-fix-notes.md); `P1-2` and `P2-2` remain closed.)*

All findings below follow the mandatory 3-part structure from [`skills/review-lens/SKILL.md`](../../skills/review-lens/SKILL.md): **Invariant**, **Sibling sweep**, and complete **11-Lens table**.

---

## P1-1 — Stream C Opaque-Run Public Path Privacy (Digit Slugs vs `/`-Split Secrets)

### 1. Invariant
Public bundle path filtering and post-stage archive inspection must apply the exact same path-segment privacy boundary that permits human-readable slugs, dates, and versions containing digits while rejecting any `/`-split high-entropy secret across contiguous opaque segments.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py):
  - Replaced `_is_credential_shaped_segment` (which flagged `>= 3` digits) with `_strip_benign_ext`, `_is_opaque_token_segment`, and `_extract_opaque_runs`.
  - `_is_opaque_token_segment` recognizes human words (`_HUMAN_WORD_RE`: pure lowercase, pure uppercase `< 6` chars, TitleCase, numeric, or `v<digits>`) separated by `[-_.]` after stripping benign lowercase ASCII extensions, while flagging hex/base64/credential-punctuated/mixed-alphanumeric/random-case segments as opaque.
  - `_extract_opaque_runs` collects contiguous runs of `>= 2` opaque segments and feeds both `"/".join(cur)` and `"".join(cur)` into full `PrivacyFilter` policy checks inside `_check_public_path_privacy`, alongside unsplit pattern/blocked-path checking (`path_policy`) and per-segment full policy checking (`path_parts`).
- Checked callers: both `make_privacy_public_filter` and `assert_archive_privacy_clean` delegate all path checks (`rel_path`, `target_destination`, manifest `bundle_path`s, archive `bundle_path`s) through `_check_public_path_privacy`.
- Checked [`src/superbrain/application/privacy.py`](../../src/superbrain/application/privacy.py): SP1 `FilterPolicy` and `PrivacyFilter` remain untouched; custom `FilterPolicy` thresholds (`entropy_min_length`, `entropy_min_bits`) propagate identically to both `path_parts` and `opaque_runs`.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Pure pre-commit/pre-emit path inspection executes identically on staging and checked publish. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Stateless path classification has no persisted revision or epoch state. |
| 3 | Old binaries, old data, version fences | `holds` | `assert_archive_privacy_clean` checks manifest/archive format versions before path/content inspection. |
| 4 | Every path to the same invariant | `fixed here` | Both `make_privacy_public_filter` and `assert_archive_privacy_clean` use `_check_public_path_privacy` with identical segment and opaque-run rules; digit slugs like `guide-2026`, `org-2026`, `v2026`, and `2026-12-06` behave consistently across `rel_path`, `bundle_path`, and `target_destination`. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Bounded regex + single linear pass over `/` path segments per path. |
| 6 | Authority, identity and scope | `holds` | Internal path patterns (`/Users/...`) and blocked files continue failing `path_policy`. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Contiguous opaque `/`-split runs (lowercase+digits `<=2` digits/segment, mixed-case `<=1` transition/segment, base32/AWS splits, and custom `FilterPolicy` bounds) fail closed with `PRIVACY_FILTER_REJECTED`. |
| 8 | What actually left, and to whom | `fixed here` | Prevents `/`-split high-entropy tokens from bypassing outbound archive verification while allowing valid public paths. |
| 9 | The world outside the daemon | `holds` | Zero disk/network I/O performed inside privacy filters. |
| 10 | Evidence and oracles | `fixed here` | [`test_round3_p1_1_path_symmetry_digits_and_split_secrets`](../../tests/domain/test_sp6_review_round3.py) verifies benign `guide-2026`, `org-2026`, `v2026`, `2026-12-06` paths vs 4 `/`-split secret shapes + custom `FilterPolicy`. |
| 11 | The document agrees with itself | `holds` | Aligns with SP6 public bundle privacy redaction gate documented in [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md). |

---

## P1-2 — Stream B Complete Chronological Carryover Tracking Without `[-2:]` Eviction

### 1. Invariant
Cross-task cooldown carryover must record and preserve each task's earliest show delivery sequence per checkout and lesson so any overlapping task whose first delivery follows that earliest show within the cooldown window detects carryover regardless of how many intermediate tasks also display the lesson.

### 2. Sibling Sweep
- [`src/superbrain/domain/measurement/holdout/simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py):
  - Replaced `_lesson_recent_shows` (`[-2:]` truncated tuple) with `_lesson_task_first_show: dict[tuple[tuple[str, str, str], LessonRef], dict[str, tuple[int, int]]]`.
  - `_finalize_work_record` records `self._lesson_task_first_show.setdefault((checkout_key, a.ref), {}).setdefault(request.task_id, (deliv_seq, task_seq))`, preserving the earliest `(first_show_deliv_seq, show_tseq)` per task without tail eviction.
  - `_has_cooldown_carryover` checks all prior shown tasks for `(checkout_key, ref)`: `s_tid != task_id and s_deliv < first_deliv and 0 < (task_seq - s_tseq) <= cooldown`.
  - Checked `_assign_option_i`, `_assign_option_ii`, `_discover_record`, and `simulate_trial_observations`: both work assignment paths call `_has_cooldown_carryover` with `(checkout_key, request.task_id, task_seq, candidate.ref)` and finalize through `_finalize_work_record`; `discover` emits non-denominator records cleanly.
- [`docs/design/sp6-holdout-design.md`](../design/sp6-holdout-design.md) & [`docs/reviews/2026-12-06-sp6-round2-fix-notes.md`](2026-12-06-sp6-round2-fix-notes.md): updated Lens #5 design clause and annotated superseded Round-2 `[-2:]` description.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Idempotent delivery replay (`_idempotency`) returns original assignment and carryover bit unchanged. |
| 2 | Restore, rollback and migration rewind state | `holds` | `_lesson_task_first_show` keys on `(checkout_key, LessonRef)` including `revision_epoch`. |
| 3 | Old binaries, old data, version fences | `holds` | `HoldoutPolicyConfig` pins `carryover_cooldown_tasks` per simulator instance. |
| 4 | Every path to the same invariant | `fixed here` | Both Option (i) and Option (ii) share `_has_cooldown_carryover` and `_finalize_work_record` over `_lesson_task_first_show`. |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | Zero tail eviction across 4+ concurrent overlapping tasks; earliest show delivery per task is preserved on subsequent deliveries of that task. |
| 6 | Authority, identity and scope | `holds` | Show history and delivery sequence counters remain strictly partitioned by `(principal_id, repo_id, checkout_id)`. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Interleaved concurrent tasks cannot drop an earlier causal show from the cooldown window; `carryover_cooldown_tasks == 0` short-circuits cleanly. |
| 8 | What actually left, and to whom | `holds` | Only delivered assignments (`a.delivered`) record show entries into `_lesson_task_first_show`. |
| 9 | The world outside the daemon | `not applicable` | Pure in-memory simulation engine without disk/network I/O. |
| 10 | Evidence and oracles | `fixed here` | [`test_round3_p1_2_carryover_across_four_concurrent_tasks`](../../tests/domain/test_sp6_review_round3.py) tests 4 concurrent overlapping tasks plus a non-carryover negative twin. |
| 11 | The document agrees with itself | `fixed here` | Updated [`docs/design/sp6-holdout-design.md`](../design/sp6-holdout-design.md) Lens #5 and superseded note in [`docs/reviews/2026-12-06-sp6-round2-fix-notes.md`](2026-12-06-sp6-round2-fix-notes.md). |

---

## P2-1 — Stream C Domain URL Userinfo Scan Parity with SP1 `_privacy_scan._userinfo`

### 1. Invariant
Domain-level URL credential scanning must match the application privacy filter's authority boundaries so credentials containing `/`, `?`, `#`, multiple `@` characters, or token-only authorities (`scheme://token@host`) are rejected consistently on direct domain calls as well as application entry points.

### 2. Sibling Sweep
- [`src/superbrain/domain/improvement/public_bundle/_leak_scan.py`](../../src/superbrain/domain/improvement/public_bundle/_leak_scan.py):
  - Updated `_has_url_userinfo` to scan the whitespace-delimited segment `[start, seg_end]`, find `seg_last_at`, treat `user:` before any `/ ? #` as credential userinfo extending to `seg_last_at`, and otherwise check authority before `/ ? #` for `token@host`.
- Checked SP1 sibling [`src/superbrain/application/_privacy_scan.py`](../../src/superbrain/application/_privacy_scan.py) (`_userinfo`): linear scan logic now agrees on `user:pa/ss@host`, `user:p@ss/1@host`, `token@host`, and ignoring `https://host/user:pass@path`.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Pure scan helper runs before intent commit and emission. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Stateless regex/string scanner. |
| 3 | Old binaries, old data, version fences | `not applicable` | Syntactic URL authority check independent of bundle format versions. |
| 4 | Every path to the same invariant | `fixed here` | Direct domain `stage_public_bundle` / `verify_pre_publish` (`scan_for_internal_leaks`) now match SP1 `_privacy_scan._userinfo`. |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | Maintains strict single-pass `O(n)` scanning (`pos = max(seg_end, start)`). |
| 6 | Authority, identity and scope | `holds` | Credential-bearing URLs remain blocked across summaries, attributions, paths, and file contents. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Rejects `alice:pa/ss@host`, `alice:p@ss/1@host`, and `token@host` cleanly while leaving benign URLs untouched. |
| 8 | What actually left, and to whom | `holds` | Blocks leaked credentials from entering any staged or emitted public archive. |
| 9 | The world outside the daemon | `holds` | Zero external network resolution performed. |
| 10 | Evidence and oracles | `fixed here` | [`test_round3_p2_1_url_userinfo_parity`](../../tests/domain/test_sp6_review_round3.py) tests all three credential URL forms and both clean/8000-char twins. |
| 11 | The document agrees with itself | `holds` | Consistent with fail-closed secret scanning rules in [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md). |

---

## P2-2 — Stream C Pre-Commit `completed_at` Validation & Duplicate `skill_ref` Rejection

### 1. Invariant
Every publish timestamp and candidate uniqueness invariant must fail closed before durable intent commit and external archive emission, never silently overwriting duplicate candidates or emitting after an invalid parameter.

### 2. Sibling Sweep
- [`src/superbrain/domain/improvement/public_bundle/exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py):
  - Imported `require_canonical_timestamp` from `superbrain.core._kernel_workspace`.
  - `publish_approved_bundle`: added `require_canonical_timestamp(completed_at)` immediately after `require_opaque_id(export_id, label="export_id")` and prior to `verify_pre_publish`, `commit_export_intent`, `on_intent_committed`, and `emit_fn`.
  - `verify_pre_publish`: added `len(candidate_by_ref) != len(current_candidates)` matching `stage_public_bundle` uniqueness enforcement.
- Checked [`src/superbrain/domain/improvement/public_bundle/revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py) (`commit_export_intent`, `record_export_completed`) and [`src/superbrain/application/sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py) (`publish_public_bundle_checked`): `sp6_public_bundle.py` delegates directly to `publish_approved_bundle` inside `_run_checked`, so pre-validation covers both domain and application layers uniformly.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `fixed here` | `completed_at` validation occurs before `commit_export_intent` and `emit_fn`, preventing unintended `MAYBE_EXPORTED` dangling state or partial emission on malformed timestamps. |
| 2 | Restore, rollback and migration rewind state | `holds` | Sequence HWM and nonce consumption are untouched when pre-commit timestamp or candidate checks fail. |
| 3 | Old binaries, old data, version fences | `holds` | Enforces canonical UTC timestamp format upfront regardless of crash flag. |
| 4 | Every path to the same invariant | `fixed here` | Duplicate `skill_ref` checks match across `stage_public_bundle`, `inspect_public_bundle_readiness`, and `verify_pre_publish`. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Timestamp and candidate checks run synchronously prior to any state mutation. |
| 6 | Authority, identity and scope | `holds` | Duplicate candidates with differing summaries or bytes cannot overwrite earlier refs in `candidate_by_ref`. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Both invalid `completed_at` (`crash_after_emit_before_complete=True` and `False`) and duplicate `skill_ref` raise `BrainError`/`PublicBundleError` before emit. |
| 8 | What actually left, and to whom | `fixed here` | Zero calls reach `emit_fn` or `on_intent_committed` when `completed_at` is malformed or candidates are duplicated. |
| 9 | The world outside the daemon | `holds` | External publisher callback receives zero bytes on pre-check failures. |
| 10 | Evidence and oracles | `fixed here` | [`test_round3_p2_2_exporter_prechecks_before_emit`](../../tests/domain/test_sp6_review_round3.py) verifies zero intents/emissions on bad `completed_at` and rejection of duplicate `skill_ref` alongside a valid twin. |
| 11 | The document agrees with itself | `holds` | Consistent with [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) crash-safe publish sequencing. |
