# SP6 Round-6 Independent Review Fix Notes

- **Target branch:** `sp6_parallel_work`
- **Remediated baseline:** `64608f68aba94a6f2c83714077c9d0fdd81a2134` (Round-5 remediation commit)
- **Independent reviewer:** Fresh `research` subagent (`270737af-5e6a-41c7-9086-d23fd42f2e69`)
- **Regression suite:** [`tests/domain/test_sp6_review_round4.py`](../../tests/domain/test_sp6_review_round4.py)

All findings below follow the mandatory 3-part structure from [`skills/review-lens/SKILL.md`](../../skills/review-lens/SKILL.md): **Invariant**, **Sibling sweep**, and complete **11-Lens table**.

---

## P1 — Non-Terminal Interior `/` Span Collapsing & Split Multi-Component Blocked Paths (`O(N)`)

### 1. Invariant
Non-entropy SP1 D6 checks over `/`-separated public paths must fail closed on any contiguous span of segments that reconstructs an SP1 secret pattern or blocked path component in linear time, regardless of whether trailing path segments follow that span or separators divide multi-component blocked paths.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py):
  - Updated `_check_public_path_privacy`: in addition to full `path`, full collapsed `"".join(segs)`/`"".join(stems)`, and bounded full suffixes (`len(path) <= _MAX_FULL_SUFFIX_BYTES = 4096`), evaluates every contiguous interior window `segs[idx:end]` bounded by `_MAX_SPAN_SEGS = 64` segments and `_MAX_SPAN_CHARS = 256` characters (plus stem variant at `end == n`), preventing trailing `/readme.md`, `/SKILL.md`, or `/repo` from destroying `\b` word boundaries on `\b(?:AKIA|ASIA)[0-9A-Z]{16}\b` or exact component matches (`.env`, `id_rsa`, `*.pem`).
  - Added `_split_multi_component_hits(segs, policy)`: reads multi-component patterns (`len(blocked_path_components(p)) >= 2`) from `policy.blocked_path_patterns`, runs memoized `O(N * k * _MAX_SPAN_SEGS)` segment-merge DFS over lowercase segments (`_MAX_SPAN_SEGS = 64`, `_MAX_SPAN_CHARS = 256`), and emits normalized `/`-joined hits (e.g., `".aws/credentials"`, `"corp/secret/keys.json"`) directly into the SP1 non-entropy check.
- Checked [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2, [`src/superbrain/application/sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py), and [`src/superbrain/domain/improvement/public_bundle/exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py): `make_privacy_public_filter`, `stage_public_bundle_for_approval`, `assert_archive_privacy_clean`, and `publish_public_bundle_checked` share this exact path check cleanly. Note documented in §2.2: collapsing `/` spans conservatively rejects prefixes matching SP1 patterns (such as `sk-...` folders followed by slugs).

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Interior span and component checks execute strictly before commit/emit. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Stateless path classification with zero persistent state. |
| 3 | Old binaries, old data, version fences | `holds` | Archive/manifest format version checks remain first in `assert_archive_privacy_clean`. |
| 4 | Every path to the same invariant | `fixed here` | `make_privacy_public_filter`, `stage_public_bundle_for_approval`, `assert_archive_privacy_clean`, and `publish_public_bundle_checked` reject non-terminal split `AKIA`/`ASIA`, split blocked filenames (`id_/rsa/readme.md`, `.en/v/readme.md`, `cert.pe/m/readme.md`), cross-boundary `id`+`_rsa/readme.md`, destination `github.com/AKIA/.../repo`, and split multi-component paths (`.aws/cred/entials`, `.ss/h/config`, custom 3-component patterns). |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | Memoized DFS (`_MAX_SPAN_SEGS = 64`, `_MAX_SPAN_CHARS = 256`) and `_MAX_FULL_SUFFIX_BYTES = 4096` preserve `O(N)` scaling across 514–3000 segment paths. |
| 6 | Authority, identity and scope | `holds` | Respects custom `FilterPolicy.blocked_path_patterns` and blocks cross-`public_name` non-terminal blocked names. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Closes all `1..12`-char split widths for `\b`-terminated tokens followed by subdirectories and split multi-component patterns. |
| 8 | What actually left, and to whom | `fixed here` | Neither non-terminal `/`-split `AKIA`/`ASIA` nor split blocked directories/files can reach outbound archives or destinations. |
| 9 | The world outside the daemon | `holds` | Zero external I/O. |
| 10 | Evidence and oracles | `fixed here` | [`test_round4_p1_deep_benign_paths_and_d6_negative_twins`](../../tests/domain/test_sp6_review_round4.py), [`test_round4_p1_cross_boundary_and_wrapper_key_safety`](../../tests/domain/test_sp6_review_round4.py), and [`test_round4_p2_batching_single_long_path_and_large_bundle_tail_violations`](../../tests/domain/test_sp6_review_round4.py) exercise non-terminal splits, destination splits, cross-boundary splits, custom 3-component patterns, 514/1025-segment paths, and 290-file `stage_public_bundle_for_approval`. |
| 11 | The document agrees with itself | `fixed here` | [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2 documents interior spans, component reconstruction, and `sk-` prefix span behavior. |

---

## P2 (a) — Fail-Closed Handling of Unpaired UTF-8 Surrogates in Path Batching

### 1. Invariant
Every invalid or non-encodable input entering public bundle privacy validation must fail closed with static `PublicBundleError(RejectCode.PRIVACY_FILTER_REJECTED, ...)` and never leak raw `UnicodeEncodeError` tracebacks or strings.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py) (`_apply_strict_str_batches`): wrapped `item.encode("utf-8")` in `try ... except UnicodeEncodeError as exc:` raising `PublicBundleError(RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, err_msg) from exc`.
- Checked siblings in Round-6 / completed in Round-7: `make_privacy_public_filter` and `assert_archive_privacy_clean` converted direct `\ud800` paths in Round-6; remaining domain/application entry points (`normalize_bundle_rel_path`, `SkillResourceInput`, `SkillCandidate`, `default_public_filter`, canonical JSON digests, `stage_public_bundle_for_approval`, `inspect_public_bundle_readiness`, and `_run_checked` error DTOs) were hardened in Round-7 (see [`2026-12-06-sp6-round7-fix-notes.md`](2026-12-06-sp6-round7-fix-notes.md) Finding 3).

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Rejects malformed surrogates before commit/emit. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Stateless input encoding check. |
| 3 | Old binaries, old data, version fences | `holds` | Independent of format versions. |
| 4 | Every path to the same invariant | `fixed here` | Round-6 closed direct `make_privacy_public_filter` and `assert_archive_privacy_clean`; full domain/app closure across models, digests, staging, readiness, and DTOs completed in [`2026-12-06-sp6-round7-fix-notes.md`](2026-12-06-sp6-round7-fix-notes.md) Finding 3. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Single linear `O(len(item))` UTF-8 encode per string. |
| 6 | Authority, identity and scope | `holds` | Prevents raw surrogate strings from escaping into unhandled exception logs. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Unpaired surrogates (`references/\ud800.md`) fail closed with `RejectCode.PRIVACY_FILTER_REJECTED` in privacy filters (and `ErrorCode.INVALID_INPUT` / `PRIVACY_FILTER_REJECTED` across all entry points after Round-7 Finding 3). |
| 8 | What actually left, and to whom | `fixed here` | Returns static `RejectCode` without echoing the surrogate path. |
| 9 | The world outside the daemon | `holds` | Zero external I/O. |
| 10 | Evidence and oracles | `fixed here` | [`test_round4_p1_cross_boundary_and_wrapper_key_safety`](../../tests/domain/test_sp6_review_round4.py) verifies `\ud800` rejection in `make_privacy_public_filter` and `assert_archive_privacy_clean`; end-to-end staging/readiness/digest tests added in [`test_sp6_review_round7.py`](../../tests/domain/test_sp6_review_round7.py). |
| 11 | The document agrees with itself | `fixed here` | Updated to note Round-6 scope alongside Round-7 Finding 3 follow-up in [`2026-12-06-sp6-round7-fix-notes.md`](2026-12-06-sp6-round7-fix-notes.md) and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |

---

## P2 (b) — Segment-Wide Extension-Stripped Entropy Variants (`.aaaaaa`, `.MD`, `.tar.gz`, Intermediate Dirs)

### 1. Invariant
A high-entropy token in any path segment (filename or directory) must not evade per-segment SP1 entropy checks by appending long, uppercase, or compound dot extensions.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py): replaced final-only `1..5`-char lowercase `_strip_benign_ext` with `_segment_entropy_variants(segs)`, which across **every** segment emits the raw segment, `parts[0]` (before the first dot), up to `_MAX_EXT_STRIPS = 4` trailing `.ext` peels via `rpartition(".")`, and non-empty dot-separated subparts, deduplicated in `O(len(path))` time while keeping `v1.2.3/release.tar.gz`, `registry.example.org`, and standard filenames clean.
- Checked all callers: both `make_privacy_public_filter` and `assert_archive_privacy_clean` invoke `_check_public_path_privacy` -> `_segment_entropy_variants`.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Executed pre-commit/pre-emit via `_check_public_path_privacy`. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Stateless helper. |
| 3 | Old binaries, old data, version fences | `holds` | Independent of format versions. |
| 4 | Every path to the same invariant | `fixed here` | Applies uniformly to intermediate directories and final filenames across `make_privacy_public_filter` and `assert_archive_privacy_clean`. |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | Deduplication + bounded `_MAX_EXT_STRIPS = 4` handles pathological dotted inputs (`"a." * 5000 + "md"`) in milliseconds. |
| 6 | Authority, identity and scope | `holds` | Respects active `FilterPolicy` entropy settings. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Catches `.aaaaaa`, `.MD`, `.tar.gz`, `.secrets`, and intermediate-directory extension dilution while preserving benign `v1.2.3/release.tar.gz`. |
| 8 | What actually left, and to whom | `fixed here` | Blocks extension-diluted high-entropy tokens in directories and filenames from staging or archive emission. |
| 9 | The world outside the daemon | `holds` | Pure string processing. |
| 10 | Evidence and oracles | `fixed here` | [`test_round4_p1_deep_benign_paths_and_d6_negative_twins`](../../tests/domain/test_sp6_review_round4.py) tests `.aaaaaa`, `.MD`, `.tar.gz`, intermediate-dir dilution, and benign `references/v1.2.3/release.tar.gz`. |
| 11 | The document agrees with itself | `fixed here` | Updated [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2, these fix notes, and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |
