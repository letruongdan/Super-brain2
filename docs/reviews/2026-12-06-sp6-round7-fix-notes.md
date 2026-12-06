# SP6 Round-7 Independent Review Fix Notes

- **Target branch:** `sp6_parallel_work`
- **Remediated baseline:** `d2bc4a9f9b1fa5d87b40b75132ba1cc02989df74` (Round-6 remediation commit)
- **Independent reviewer:** Fresh `research` subagent (`a239c03c-d3dd-4f5a-8848-6ee449a88d64`)
- **Regression suite:** [`tests/domain/test_sp6_review_round7.py`](../../tests/domain/test_sp6_review_round7.py)

All findings below follow the mandatory 3-part structure from [`skills/review-lens/SKILL.md`](../../skills/review-lens/SKILL.md): **Invariant**, **Sibling sweep**, and complete **11-Lens table**.

---

## Finding 1 (`[P1]`) — Split Blocked Filenames With Compound Extensions or Non-Terminal Extension-Diluted Directories

### 1. Invariant
Non-entropy SP1 D6 checks over `/`-separated public path spans must reject the exact same blocked filenames and patterns on collapsed contiguous segment spans as `_segment_entropy_variants` rejects on unsplit segments, regardless of single vs compound dot extensions (`.tar.gz`, `.bak.md`, `>= 2` suffixes) or non-terminal directory placement.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py) (`_match_blocked_linear`, `is_final_end`): replaced the final-segment-only single-dot `last_stem` calculation and separate `_split_multi_component_hits` DFS with unified component dynamic programming across both single-component and multi-component `policy.blocked_path_patterns`. For final components (`is_last`), `is_final_end(pos)` accepts both segment boundaries (`pos in end_to_next`) and any dot extension boundary (`pos < total and joined[pos] == "."`) anywhere along the collapsed string, catching unlimited trailing dot suffixes (`.tar.gz`, `.bak/guide.md`, `.a.b.c.d.e/guide.md`) while preserving benign dotted directory/file names (`v1.2.3/release.tar.gz`, `registry.example.org/guide.md`, `a.pe/m_other/guide.md`).
- Checked callers: `make_privacy_public_filter`, `stage_public_bundle_for_approval`, `assert_archive_privacy_clean` (over full `skills/<public_name>/<rel_path>`, stripped `rel_path`, and `target_destination`), and `publish_public_bundle_checked` all invoke `_check_public_path_privacy` -> `_match_blocked_linear`.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Path validation executes pre-commit/pre-emit on staging and publish. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Pure stateless path matcher; does not touch store snapshots or HWMs. |
| 3 | Old binaries, old data, version fences | `holds` | Uses active `FilterPolicy.blocked_path_patterns` without altering format versions. |
| 4 | Every path to the same invariant | `fixed here` | `_match_blocked_linear` applies identical dot-peel terminal rules across resource `rel_path`, cross-boundary `skills/<public_name>/<rel_path>`, and `target_destination` across filter, staging, archive, and publish gates. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Linear `O(N)` scan per pattern with zero exponential dot-prefix enumeration. |
| 6 | Authority, identity and scope | `holds` | Respects caller `FilterPolicy` patterns and catches cross-`public_name` split patterns (`cert` + `.pe/m.tar.gz`, `id` + `_rsa.tar.gz`). |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Compound extensions (`.tar.gz`), non-terminal extension dirs (`.md/guide.md`, `.bak/guide.md`), and multi-component suffixes (`.aws/cred/entials.tar.gz`) all reject with `PRIVACY_FILTER_REJECTED`. |
| 8 | What actually left, and to whom | `fixed here` | Prevents split compound/diluted blocked filenames from entering staged manifests or outbound archives. |
| 9 | The world outside the daemon | `holds` | Zero external I/O. |
| 10 | Evidence and oracles | `fixed here` | [`test_round7_p1_split_compound_and_non_terminal_extensions`](../../tests/domain/test_sp6_review_round7.py) covers single/multi-component `.tar.gz`, `.bak/guide.md`, 5-dot suffixes, cross-`public_name` splits, and benign dotted twins. |
| 11 | The document agrees with itself | `fixed here` | Documented in [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2, these fix notes, and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |

---

## Finding 2 (`[P1]`) — Zero Fail-Open Span and Suffix Caps Across Arbitrary Path Lengths in `O(N)` Time

### 1. Invariant
Security-scan parsing limits must either continue evaluating valid matches across the full input in linear time or fail closed at limit + 1; no size, segment, or suffix bound may silently turn a rejected pattern match into an allow decision above the cap.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py):
  - Removed the fail-open constants `_MAX_SPAN_SEGS = 64`, `_MAX_SPAN_CHARS = 256`, and `_MAX_FULL_SUFFIX_BYTES = 4096` and replaced the bounded window loop + DFS with two linear passes:
    1. `_match_blocked_linear` handles `"*"`, literal (`lit`), prefix (`pre`), suffix (`suf`), substring (`sub`), and single-wildcard prefix+suffix (`pre_suf`) components across unlimited segment counts and character lengths in `O(N)` time, while exotic multi-wildcard/glob components (`glob`, e.g., `?`/`[` or multiple internal `*`) evaluate exact matches up to `_MAX_EXOTIC_GLOB_SEGS = 128` / `_MAX_EXOTIC_GLOB_CHARS = 4096` and **fail closed (`return True`)** above the cap rather than failing open.
    2. `_trigger_snippets` scans the full joined path string once with `_FIXED_TRIGGER_RE` and extracts SP1-class triggers (`AKIA`/`ASIA`, `github_pat_`, `gh[pousr]_`, `sk-`, `xox[baprs]-`, `AIza`, `eyJ`, auth/kv keywords) at segment or word boundaries regardless of path depth or total length before passing deduplicated items to batched SP1 validation (`_apply_strict_str_batches`).
- Checked sibling [`src/superbrain/domain/improvement/public_bundle/_leak_scan.py`](../../src/superbrain/domain/improvement/public_bundle/_leak_scan.py) (`_scan_value`, `_has_url_userinfo`): already linear `O(N)` with no fail-open span/suffix caps (re-verified in Round 7).

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Executed synchronously before `commit_export_intent` / `emit_fn`. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Pure stateless path scanning. |
| 3 | Old binaries, old data, version fences | `holds` | Format/schema version checks precede scanning. |
| 4 | Every path to the same invariant | `fixed here` | Unbounded linear matching applies uniformly to `make_privacy_public_filter`, `stage_public_bundle_for_approval`, `assert_archive_privacy_clean`, and `publish_public_bundle_checked`. |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | Linear `O(N)` matching runs in milliseconds on 3,000-segment paths, 5,000-dot names, and repeated `sk-.x/` / `token/` paths. |
| 6 | Authority, identity and scope | `holds` | Enforces active `FilterPolicy` uniformly without length exemptions. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Removed all fail-open break/skip caps; `> 256`-char prefixes, `> 64`-seg/`> 4096`-byte JWTs, and `pre_suf` / wildcard patterns match without cutoff, and exotic globs fail closed above `128` segs / `4096` chars. |
| 8 | What actually left, and to whom | `fixed here` | Over-limit paths containing split keys, tokens, or JWTs can no longer slip through privacy filters into manifests or archives. |
| 9 | The world outside the daemon | `holds` | Zero external I/O. |
| 10 | Evidence and oracles | `fixed here` | [`test_round7_p1_zero_fail_open_above_limits_and_linear_scaling`](../../tests/domain/test_sp6_review_round7.py) verifies all over-limit bypass witnesses, exotic-glob fail-closed behavior, and `< 1.0s` linear scaling. |
| 11 | The document agrees with itself | `fixed here` | Documented in [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2, these fix notes, and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |

---

## Finding 3 (`[P1]`) — Complete Fail-Closed Handling of Unpaired UTF-8 Surrogates Across Models, Digests, Filters, Staging, Readiness, and Error DTOs

### 1. Invariant
Every non-UTF-8-encodable string (such as unpaired surrogates `"\ud800"`) entering any public-bundle domain model, filter, canonical JSON digest, staging, readiness, publish, or rejected-DTO serialization path must fail closed with typed `BrainError(ErrorCode.INVALID_INPUT)` or `PublicBundleError(RejectCode.PRIVACY_FILTER_REJECTED)` and never raise unhandled `UnicodeEncodeError`.

### 2. Sibling Sweep
- [`src/superbrain/domain/improvement/public_bundle/models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py): added `_no_surrogates` (`not ("\ud800" <= ch <= "\udfff")`) and enforced it in `_req_text`, `normalize_bundle_rel_path`, `Sp5InventoryRecord.attribution`, `O1LicensePolicy.decision_note`, `SkillCandidate.internal_forbidden_tokens`, and `PublicManifestSkillEntry.__post_init__`; added `validate_json(payload, reject_floats=True)` to `PublicBundleArchive.to_dict` (matching `PublicBundleManifest.to_dict`).
- [`src/superbrain/domain/improvement/public_bundle/exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py): replaced `_ = rel_path` in `default_public_filter` with explicit surrogate rejection (`reject(RejectCode.PRIVACY_FILTER_REJECTED)`) and routed `compute_skill_source_digest`, `compute_public_skill_bundle_digest`, and `skill_publish_subject_id` through `_cjson` (`validate_json` + `canonical_json`). (Domain sibling [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py) `reconcile_subject_id` already builds its body strictly from validated `store_id`, `int`, `target_destination`, `manifest_digest`, and `PublicSkillId.canonical_id` strings; [`_leak_scan.py`](../../src/superbrain/domain/improvement/public_bundle/_leak_scan.py) operates on pure Python strings/regexes.)
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py): added an early surrogate guard in `_check_public_path_privacy` before splitting/scanning, complementing `_apply_strict_str_batches`'s `UnicodeEncodeError` trap and `_apply_strict`'s `PrivacyFilter` trap.
- [`src/superbrain/application/sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py): added `validate_json(data, reject_floats=True)` inside `_JsonDto.to_json_bytes` and sanitized `safe_dest` inside `_run_checked` so rejected `PublicBundleOperationResult` DTOs omit raw surrogate `target_destination` values and `.to_json()` always returns canonical UTF-8 JSON.
- Checked sibling SP6 application/domain encoders (`sp6_report.py`, `sp6_holdout_report.py`, `sp6_proposals.py`): `sp6_holdout_report.py` and `sp6_proposals.py` already call `validate_json` (and domain IDs/texts on those paths do not store unsanitized caller `destination` strings in rejected DTOs; no surrogate exposure).
- Corrected [`docs/reviews/2026-12-06-sp6-round6-fix-notes.md`](2026-12-06-sp6-round6-fix-notes.md) (`P2 (a)`) so Round-6 notes no longer overclaim complete staging/readiness surrogate closure and explicitly link here for full closure.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Surrogates fail at model construction, digest computation, or staging before any intent commit or `emit_fn`. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Input encoding validation; store snapshots cannot carry non-UTF-8 JSON strings. |
| 3 | Old binaries, old data, version fences | `holds` | Version checks remain first; `validate_json` rejects invalid JSON types uniformly. |
| 4 | Every path to the same invariant | `fixed here` | Model construction (`BrainError(INVALID_INPUT)`), bypassed digests/archives (`BrainError(INVALID_INPUT)` via `validate_json`), `default_public_filter` / `make_privacy_public_filter` / `assert_archive_privacy_clean` (`PublicBundleError(PRIVACY_FILTER_REJECTED)`), and `stage_public_bundle_for_approval` / `inspect_public_bundle_readiness` / `.to_json()` all fail closed cleanly. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Single linear codepoint scan per string. |
| 6 | Authority, identity and scope | `holds` | Sanitized `safe_dest = None` prevents caller-crafted surrogate destinations from breaking audit/error serialization. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Zero paths raise raw `UnicodeEncodeError` on `\ud800`..`\udfff` inputs (even under `object.__setattr__` model bypasses). |
| 8 | What actually left, and to whom | `fixed here` | Rejected DTOs return static `error_code` / `reject_code` without raw codec crash exceptions or surrogate strings. |
| 9 | The world outside the daemon | `holds` | No malformed non-UTF-8 JSON bytes can be emitted externally. |
| 10 | Evidence and oracles | `fixed here` | [`test_round7_p1_unpaired_surrogates_fail_closed_everywhere`](../../tests/domain/test_sp6_review_round7.py) exercises model inputs, `default_public_filter`, `make_privacy_public_filter`, direct/bypassed digests, archive digest, staging, readiness, and surrogate `target_destination` `.to_json()`. |
| 11 | The document agrees with itself | `fixed here` | Updated [`2026-12-06-sp6-round6-fix-notes.md`](2026-12-06-sp6-round6-fix-notes.md), [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md), and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |

---

## Finding 4 (`[P2]`) — Normalize `/./` Dot Segments in `target_destination` Matching SP1 `_PathMatcher`

### 1. Invariant
Public path splitting for SP1 D6 checks must normalize empty and `.` segments identically to SP1 `_PathMatcher` (`[p for p in _PATH_SPLIT.split(low) if p and p != "."]`) across both unsplit and `/`-collapsed secret and blocked-path checks.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py) (`_check_public_path_privacy`): splits `raw_segs = [seg for seg in path.split("/") if seg]` and `norm_segs = [seg for seg in raw_segs if seg != "."]`, and evaluates both `[norm_segs]` and `raw_segs` (when `.` segments are present, so literal `.` tokens such as JWT boundaries also stay intact while `/./`-separated secrets and blocked patterns like `github.com/.a/./w/s/credentials` and `github.com/AKIA/./IOSF/ODNN/7EXA/MPLE` are normalized and rejected identically to SP1).
- Checked siblings: resource `rel_path` and manifest `bundle_path` already ban `.` segments in `normalize_proposal_rel_path`; only `require_destination` allowed `.` segments, so normalizing in `_check_public_path_privacy` closes `target_destination` and any direct `make_privacy_public_filter` / `assert_archive_privacy_clean` caller uniformly.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Destination validation occurs prior to intent commit and emission. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Stateless normalization of destination path segments. |
| 3 | Old binaries, old data, version fences | `holds` | Compatible with `require_destination` syntax (benign `github.com/org/./repo` still accepted). |
| 4 | Every path to the same invariant | `fixed here` | `_check_public_path_privacy` normalizes `.` segments before both `_match_blocked_linear`, `_trigger_snippets`, and `_segment_entropy_variants` across staging and archive verification. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Single linear pass over path segments. |
| 6 | Authority, identity and scope | `holds` | Blocks spoofed destinations hiding SP1 secrets or blocked patterns across `/./`. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Rejects `github.com/.a/./w/s/credentials`, `github.com/.a/w/s/./cred/entials`, `github.com/AKIA/./IOSF/ODNN/7EXA/MPLE`, `github.com/sk-/./a1b2c3d4e5f6g7h8/repo`, `github.com/id_/./rsa/repo`, and `github.com/.en/./v/repo`. |
| 8 | What actually left, and to whom | `fixed here` | Prevents sensitive `target_destination` strings disguised with `/./` from being approved or emitted. |
| 9 | The world outside the daemon | `holds` | Pure input normalization. |
| 10 | Evidence and oracles | `fixed here` | [`test_round7_p2_target_destination_dot_segments`](../../tests/domain/test_sp6_review_round7.py) verifies all 6 `/./` bypass vectors alongside benign `github.com/org/./repo`. |
| 11 | The document agrees with itself | `fixed here` | Documented in [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2, these fix notes, and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |
