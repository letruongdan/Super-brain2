# SP6 Round-5 Independent Review Fix Notes

- **Target branch:** `sp6_parallel_work`
- **Remediated baseline:** `7a6f3b9fc741940880b5e5bddc1200aaaa08bc1d` (Round-4 remediation commit)
- **Independent reviewer:** Fresh `research` subagent (`c34c9cbe-419c-4726-9113-7334d15084dd`)
- **Owner design sign-off:** Option 1 (pure SP1 D6 path privacy without split heuristics; bare internal wrappers; per-record metadata scan + byte/item path batching; explicit D6 boundary docs and oracle reseal ledger)
- **Regression suites:** [`tests/domain/test_sp6_review_round2.py`](../../tests/domain/test_sp6_review_round2.py), [`tests/domain/test_sp6_review_round3.py`](../../tests/domain/test_sp6_review_round3.py), [`tests/domain/test_sp6_review_round4.py`](../../tests/domain/test_sp6_review_round4.py) *(Note: Round-6 follow-ups closing non-terminal interior spans, split multi-component blocked paths, surrogate handling, and multi-extension entropy variants in `_sp6_bundle_privacy.py` are recorded in [`2026-12-06-sp6-round6-fix-notes.md`](2026-12-06-sp6-round6-fix-notes.md); `P2(a)` wrapper/chunking and `P2(b)` doc parity were verified closed in Round-6.)*

All findings below follow the mandatory 3-part structure from [`skills/review-lens/SKILL.md`](../../skills/review-lens/SKILL.md): **Invariant**, **Sibling sweep**, and complete **11-Lens table**.

---

## P1 — Stream C Unified SP1 D6 Public Path Privacy (Removing Fragile Split Heuristics)

### 1. Invariant
Public bundle path validation across resource filtering, destination validation, staging, and post-stage archive verification must enforce one consistent, fail-closed SP1 D6 rule without false positives on deep multi-segment technical paths and without masking patterned credentials split across path separators.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py):
  - Removed Round-4 heuristic projections (`_HEX_CLEAN_RE`, `_SUBTOKEN_SPLIT_RE`, `_PLAIN_SLUG_SUBTOKEN_RE`, `_max_window_entropy`, case/hex/short/non-slug streams, and `+ 0.35` offset) which both allowed 2..8-char decoy-interleaved prefixless tokens and falsely rejected legitimate deep technical paths (`references/docs/api/v1/sdk/py/src/app/auth/flow/step1/step2/readme.md`).
  - Consolidated `_check_public_path_privacy(privacy, path, policy, path_policy, err_msg)` on strictly two SP1-backed checks:
    1. Non-entropy SP1 rules (`path_policy` with `entropy_min_length=4096`) over raw `path` and every `/`-collapsed segment/stem suffix (`"".join(segs[idx:])` and `"".join(stems[idx:])`), catching fixed secret prefixes (`sk-`, `ghp_`, `github_pat_`, `AKIA`, `ASIA`, `xox`, `AIza`, `eyJ`), PEM, credentials, URL userinfo, `<private>`, and blocked paths even across `skills/{public_name}/{rel_path}` or deeper `/` boundaries.
    2. Full SP1 `policy` (including active `FilterPolicy` entropy thresholds) over each individual `/` segment and extension-stripped final filename stem.
  - Applied `_check_public_path_privacy` uniformly in `make_privacy_public_filter` (`rel_path`) and `assert_archive_privacy_clean` (`target_destination`, deduplicated `skills/{public_name}/{rel_path}` resource/file paths, and independent `rel_path` check so a low-entropy `public_name` cannot dilute `rel_path`).
- Checked callers in [`src/superbrain/application/sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py) and [`src/superbrain/domain/improvement/public_bundle/exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py): all filter/stage/pre-publish/readiness paths use `make_privacy_public_filter` and `assert_archive_privacy_clean` consistently.
- Updated [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) to state the exact D6 contract and its explicit boundary: prefixless secrets manually fragmented across `/` into sub-threshold chunks (or decoy-diluted) lie outside automated D6 detection and are mitigated by owner-signed `HIGH`-risk `skill_publish` manifest review.

### 3. Oracle Update Ledger (Round-2..4 Tests Re-Baselined Under Owner Option 1)
1. [`tests/domain/test_sp6_review_round2.py`](../../tests/domain/test_sp6_review_round2.py) (`test_round2_stream_c_privacy_and_leak_scan`): replaced prefixless `/`-split `"references/wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY.md"` (outside SP1 D6 boundary under Option 1) with D6-backed twins `"references/ghp_12345678/90abcdef/12345678.md"` (split prefixed token) and `"references/wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY.md"` (single-segment high-entropy secret).
2. [`tests/domain/test_sp6_review_round3.py`](../../tests/domain/test_sp6_review_round3.py) (`test_round3_p1_1_path_symmetry_digits_and_split_secrets`): replaced the 4 heuristic-only prefixless `/`-split secrets (`ab12cdef/...`, `aBcdefgh/...`, `JBSWY3DP/...`, `xy9zabcd/ef8ghijk.md`) with D6-backed equivalents (`references/AKIA/IOSF/ODNN/7EXA/MPLE.md`, `references/sk-proj-a1b2/c3d4e5f6/g7h8i9j0/k1l2m3n4.md`, `references/JBSWY3DPFQQFO33SNRSCC4TBMZXW6YTN.md`, and `references/xy9zabcdef8ghijk.md` under `FilterPolicy(entropy_min_length=16, entropy_min_bits=3.5)`).
3. [`tests/domain/test_sp6_review_round4.py`](../../tests/domain/test_sp6_review_round4.py): replaced heuristic prefixless chunk tests with deep benign technical paths (`docs/api/v1/sdk/py/src/app/auth/flow/step1/step2/readme.md`, `2026/12/06/...`, `e2e/b2b/...`, `ch01/sec02/...`, deep destination) verified across `make_privacy_public_filter`, `stage_public_bundle_for_approval`, `assert_archive_privacy_clean`, and `publish_public_bundle_checked`, paired with D6-guaranteed split-prefix/cross-boundary/entropy/`.env.local` negative twins.

### 4. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | All path and archive privacy validations run strictly before durable intent commit and external emission. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Path privacy check is stateless with zero persisted epoch/sequence state. |
| 3 | Old binaries, old data, version fences | `holds` | `assert_archive_privacy_clean` rejects mismatched manifest/archive format versions first. |
| 4 | Every path to the same invariant | `fixed here` | `make_privacy_public_filter`, `stage_public_bundle_for_approval`, `assert_archive_privacy_clean`, and `publish_public_bundle_checked` enforce identical `_check_public_path_privacy` rules on `rel_path`, `target_destination`, `skills/<public_name>/<rel_path>`, and stripped `rel_path`. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Removes all custom sliding-window/projection loops in favor of bounded SP1 scans in linear pass count per path. |
| 6 | Authority, identity and scope | `fixed here` | Cross-boundary fixed tokens (`sk-a1b2c3d4` + `ef56gh78/ij90kl12.md`) and `target_destination` prefix secrets (`github.com/AKIA/...`) fail closed; manual prefixless fragmentation falls under signed `HIGH`-risk `skill_publish` owner review. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Deep multi-segment tech paths pass while fixed prefixes split at any depth, single-segment high-entropy tokens, custom `FilterPolicy` thresholds, and blocked paths fail closed with `PRIVACY_FILTER_REJECTED`. |
| 8 | What actually left, and to whom | `fixed here` | Patterned `/`-split secrets across `rel_path`, `public_name + rel_path`, and `target_destination` are rejected identically before publish. |
| 9 | The world outside the daemon | `holds` | Pure in-memory validation with zero filesystem/network calls. |
| 10 | Evidence and oracles | `fixed here` | [`test_round4_p1_deep_benign_paths_and_d6_negative_twins`](../../tests/domain/test_sp6_review_round4.py), [`test_round4_p1_cross_boundary_and_wrapper_key_safety`](../../tests/domain/test_sp6_review_round4.py), and updated Round-2/Round-3 twins verify both staging and `publish_public_bundle_checked`. |
| 11 | The document agrees with itself | `fixed here` | Documented explicitly in [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md), `_sp6_bundle_privacy.py` module docstring, and this Oracle Update Ledger. |

---

## P2 (a) — Bare Internal Wrappers, Complete Per-Record Manifest Scan & Byte/Item Bounded Path Batching

### 1. Invariant
Privacy validation wrappers must never cause clean bundle inputs or arbitrarily deep/large valid bundles within public caps to fail due to synthetic internal dictionary keys or SP1 array/byte bounds, while scanning every resource, revocation, path segment, and file through to the final item.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py):
  - Updated `_apply_strict` to accept bare `JsonValue` (`str`, `list`, `dict`). `make_privacy_public_filter` passes raw file `text: str` directly; `assert_archive_privacy_clean` passes bare `manifest.published_at`, `rev.revoked_at`, and `bundle_file` text directly, while keeping exact real outbound JSON manifest keys (`bundle_sequence`, `bundle_license`, `public_name`, `bundle_digest`, `summary`, `license_spdx`, `sha256`, `size_bytes`, `attribution`, `reason_code`) under SP1 object scanning.
  - Added `_apply_strict_str_batches` passing bare `list[str]` batches bounded by both `_MAX_BATCH_ITEMS = 128` (`<< MAX_ARRAY_ITEMS = 1024`) and `_MAX_BATCH_BYTES = 256 * 1024` (`<< MAX_TOTAL_BYTES = 1 MiB`), ensuring single paths with `>= 513` segments never overflow `MAX_ARRAY_ITEMS` or `MAX_TOTAL_BYTES`.
  - Updated `assert_archive_privacy_clean` to inspect each `manifest.skills`, `skill.resources`, and `manifest.revocations` record completely rather than packing all skills/resources into one giant JSON object.
- Checked [`src/superbrain/domain/improvement/public_bundle/models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py): confirmed `sha256`, `bundle_digest`, `public_name`, `summary`, `license_spdx`, `size_bytes`, `attribution`, `reason_code`, `bundle_sequence`, `bundle_license` match real serialized manifest JSON keys verbatim.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Complete record & batch scans run before intent commit and emit. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Stateless validation loop. |
| 3 | Old binaries, old data, version fences | `holds` | Format version fence runs ahead of all metadata/path loops. |
| 4 | Every path to the same invariant | `fixed here` | Both `make_privacy_public_filter` and `assert_archive_privacy_clean` avoid synthetic dict wrappers; real outbound manifest keys still undergo SP1 inspection. |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | `_apply_strict_str_batches` bounds both item count (`<= 128`) and encoded UTF-8 byte budget (`<= 256 KiB`), passing 514-segment single paths and 290-file/150-revocation bundles. |
| 6 | Authority, identity and scope | `holds` | Real manifest keys remain SP1-checked under tight custom policies (`entropy_min_length=12, entropy_min_bits=3.2` catches `"bundle_digest"`). |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Single 514-segment path with secret at segment 514 and large bundle with tail resource attribution, tail revocation `public_name`, or tail file content secret all fail `PRIVACY_FILTER_REJECTED`. |
| 8 | What actually left, and to whom | `fixed here` | Every record up to the last skill resource, last revocation, and last archive file is inspected with zero truncation. |
| 9 | The world outside the daemon | `holds` | Zero external calls. |
| 10 | Evidence and oracles | `fixed here` | [`test_round4_p1_cross_boundary_and_wrapper_key_safety`](../../tests/domain/test_sp6_review_round4.py) and [`test_round4_p2_batching_single_long_path_and_large_bundle_tail_violations`](../../tests/domain/test_sp6_review_round4.py). |
| 11 | The document agrees with itself | `fixed here` | Reconciled in [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) and these fix notes. |

---

## P2 (b) — Ledger & Holdout Doc Parity (`464 source files` & `normalize_task_trial`)

### 1. Invariant
Handover ledger metrics and design-doc symbol links must reflect the exact committed file set, tool outputs, and current module symbols on the branch.

### 2. Sibling Sweep
- [`docs/design/sp6-holdout-design.md`](../design/sp6-holdout-design.md): updated `_normalize_task_trial` -> [`normalize_task_trial`](../../src/superbrain/domain/measurement/holdout/_classify.py).
- [`docs/design/sp6-handover-ledger.md`](../design/sp6-handover-ledger.md): updated `55` distinct files (`33` Python files, `12` JSON fixtures, `5` design docs, `5` review fix-note docs), exact per-file line counts (`_sp6_bundle_privacy.py` `209`, `sp6-public-bundle-revocation.md` `182`, `test_sp6_review_round2.py` `420`, `test_sp6_review_round4.py` `307`), `mypy` `464 source files`, and `60 passed`.
- Audited [`docs/reviews/2026-12-06-sp6-round2-fix-notes.md`](2026-12-06-sp6-round2-fix-notes.md), [`docs/reviews/2026-12-06-sp6-round3-fix-notes.md`](2026-12-06-sp6-round3-fix-notes.md), and [`docs/reviews/2026-12-06-sp6-round4-fix-notes.md`](2026-12-06-sp6-round4-fix-notes.md): added Round-5 Option 1 superseding cross-references and verified portable relative links.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `not applicable` | Documentation-only parity update. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Documentation-only parity update. |
| 3 | Old binaries, old data, version fences | `not applicable` | Documentation-only parity update. |
| 4 | Every path to the same invariant | `fixed here` | `sp6-holdout-design.md` symbol link and `sp6-handover-ledger.md` tool receipts match code and disk verbatim. |
| 5 | Concurrency, shutdown and cutoffs | `not applicable` | Documentation-only parity update. |
| 6 | Authority, identity and scope | `not applicable` | Documentation-only parity update. |
| 7 | Fail closed at limits and on the unknown | `holds` | Maintains explicit `fixture green` / `reviewed draft` lifecycle honesty (not M3 completion). |
| 8 | What actually left, and to whom | `not applicable` | Documentation-only parity update. |
| 9 | The world outside the daemon | `not applicable` | Documentation-only parity update. |
| 10 | Evidence and oracles | `fixed here` | Verified zero bad links, zero URI links, and 0 ledger line-count mismatches across all SP6 docs. |
| 11 | The document agrees with itself | `fixed here` | All counts (`55` files, `33` Python `<= 500` lines, `464` mypy files, `60 passed`) match observed execution outputs. |
