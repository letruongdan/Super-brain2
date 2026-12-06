# SP6 Round-4 Independent Review Fix Notes

- **Target branch:** `sp6_parallel_work`
- **Remediated baseline:** `6adaf2b5fe89ddad14d769d19f5b3f682ee5ae32` (Round-3 remediation commit)
- **Independent reviewer:** Fresh `research` subagent (`61269ead-cf9d-438b-8f85-8126d73b9d49`)
- **Regression suite:** [`tests/domain/test_sp6_review_round4.py`](../../tests/domain/test_sp6_review_round4.py) *(Note: Round-4 `P1` heuristic projections were superseded by the owner-approved SP1 D6 boundary in [`2026-12-06-sp6-round5-fix-notes.md`](2026-12-06-sp6-round5-fix-notes.md); Round-4 `P2` `_leak_scan._has_url_userinfo` SP1 parity was verified CLOSED in Round-5 review.)*

All findings below follow the mandatory 3-part structure from [`skills/review-lens/SKILL.md`](../../skills/review-lens/SKILL.md): **Invariant**, **Sibling sweep**, and complete **11-Lens table**.

---

## P1 — Stream C Coherent Public Path Privacy Across All Split Widths, Staging/Archive Boundaries & Array Caps

### 1. Invariant
Public bundle path filtering and post-stage archive verification must enforce one consistent, fail-closed SP1-backed boundary that rejects any secret or credential regardless of `/` split width or `public_name`/`rel_path` boundary, handles arbitrarily many skills/resources up to bundle caps without array-limit overflow, and allows valid tech abbreviations, dates, versions, and human slugs.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py):
  - Removed the per-counterexample segment allowlist (`_HUMAN_WORD_RE`, `_HEX_RE`, `_is_opaque_token_segment`, `_extract_opaque_runs`) and replaced it with a single coherent per-path 3-layer validator `_check_public_path_privacy(privacy, path, policy, path_policy, err_msg)`:
    - **Layer 1 (SP1 structural scan):** validates raw `path` plus every `/`-collapsed segment and stem suffix under `path_policy` (`entropy_min_length=4096`), catching fixed secret prefixes (`ghp_`, `github_pat_`, `sk-`, `AKIA`, `ASIA`, `xox`, `AIza`, `eyJ`), PEM headers, auth headers, `key=val`, URL userinfo, `<private>`, and blocked paths even when split across `/` or across `skills/{public_name}/{rel_path}`.
    - **Layer 2 (Per-segment entropy):** validates every individual `/` segment and stripped final stem via SP1 full `policy`.
    - **Layer 3 (Cross-segment split-secret projections):** over `payload = stems[1:] if len(stems) >= 2 and stems[0] == "skills" else stems`, evaluates SP1 `policy` across four complementary projections (`s_case` for case/symbol tokens at any split width, `hex_stream` for multi-segment hex, `short_parts` for `<= 5`-char chunks, and `non_slug` via `_PLAIN_SLUG_SUBTOKEN_RE` allowing standard tech numeronyms `a11y`/`i18n`/`l10n`/`k8s`/`sha256`/`oauth2`/`rfc-1234` while joining `ab12cdef`/`gh34ijkl` past decoy folders like `/docs/`), plus a fail-closed hex entropy ceiling check (`>= 10` hex chars with letters and digits at `len >= policy.entropy_min_length`) and an exact `O(len(text))` sliding-window Shannon entropy check (`_max_window_entropy` vs `policy.entropy_min_bits + 0.35`).
  - Checked staging vs archive symmetry in `assert_archive_privacy_clean`:
    - Deduplicates all resource and file `bundle_path`s, validates each full archive path via `_check_public_path_privacy`, and for `skills/{public_name}/{rel_path}` ALSO validates `rel_path` independently so a low-entropy `public_name` can never dilute `rel_path` while cross-boundary `public_name + rel_path` tokens remain blocked.
    - Chunks skill resource metadata (`_METADATA_CHUNK_SIZE = 128`) and revocations (`_METADATA_CHUNK_SIZE = 128`) and checks one path per call rather than packing `1 + 2 * total_resources` paths into single arrays, avoiding SP1 `MAX_ARRAY_ITEMS = 1024` overflow below `MAX_BUNDLE_SKILLS = 256` / `MAX_SKILL_RESOURCES = 256`.
- Checked all callers in [`src/superbrain/application/sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py) (`inspect_public_bundle_readiness`, `stage_public_bundle_for_approval`, `publish_public_bundle_checked`, `reconcile_public_bundle_history`) and [`src/superbrain/domain/improvement/public_bundle/exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py) (`default_public_filter`, `stage_public_bundle`, `verify_pre_publish`): all staging, readiness, and publish paths go through `make_privacy_public_filter` and/or `assert_archive_privacy_clean` consistently.
- Checked [`src/superbrain/application/privacy.py`](../../src/superbrain/application/privacy.py): SP1 `PrivacyFilter` and `FilterPolicy` remain untouched.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | All path and chunked archive checks execute strictly before write-ahead intent commit or external emit. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Path classification and archive scanning hold no persistent sequence or epoch state. |
| 3 | Old binaries, old data, version fences | `holds` | `assert_archive_privacy_clean` verifies `PUBLIC_MANIFEST_VERSION` and `PUBLIC_ARCHIVE_VERSION` before checking skills/files. |
| 4 | Every path to the same invariant | `fixed here` | Both `make_privacy_public_filter` (`rel_path`) and `assert_archive_privacy_clean` (`target_destination`, `skills/{public_name}/{rel_path}`, and stripped `rel_path`) invoke the single `_check_public_path_privacy` implementation with monotonic enforcement. |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | `_max_window_entropy` and suffix projections run in bounded linear time per path; `_METADATA_CHUNK_SIZE = 128` keeps every SP1 array well below `MAX_ARRAY_ITEMS = 1024` even at full bundle/skill capacity. |
| 6 | Authority, identity and scope | `holds` | `sk-a1b2c3d4` + `ef56gh78/ij90kl12.md` cross-boundary credentials and internal filesystem paths fail closed. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Closes `<= 5`-char Base32/AWS/hex splits, interleaved `/docs/` splits, hyphenated `ab-12-cd-34` splits, hex entropy ceiling bypasses, and custom `FilterPolicy` thresholds. |
| 8 | What actually left, and to whom | `fixed here` | Neither split-path credentials nor cross-`public_name` tokens can escape `make_privacy_public_filter`, `stage_public_bundle_for_approval`, or `assert_archive_privacy_clean`. |
| 9 | The world outside the daemon | `holds` | Zero filesystem or network I/O occurs inside path filtering or archive verification. |
| 10 | Evidence and oracles | `fixed here` | [`test_round4_p1_split_secrets_blocked_across_all_widths_and_tech_slugs_allowed`](../../tests/domain/test_sp6_review_round4.py) and [`test_round4_p1_cross_boundary_and_large_clean_bundle`](../../tests/domain/test_sp6_review_round4.py) verify 14 split-secret negative shapes, 3 cross-boundary/dilution cases, 5 benign tech-abbreviation cases (`a11y`, `i18n`, `l10n`, `k8s`, `sha256`, `utf8`, `oauth2`, `s3`), and a 290-file / ~2030-segment clean bundle. |
| 11 | The document agrees with itself | `fixed here` | Documented here, cross-referenced in [`2026-12-06-sp6-round3-fix-notes.md`](2026-12-06-sp6-round3-fix-notes.md), and reconciled with exact line counts in [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |

---

## P2 — Stream C Exact SP1 `_userinfo` Parity in Domain URL Leak Scanner

### 1. Invariant
Domain-level URL userinfo scanning must enforce the exact same credential/authority boundary as SP1 `_privacy_scan._userinfo` in strictly `O(n)` time so every credential-bearing URL form rejected by SP1 is also rejected directly by `scan_for_internal_leaks`.

### 2. Sibling Sweep
- [`src/superbrain/domain/improvement/public_bundle/_leak_scan.py`](../../src/superbrain/domain/improvement/public_bundle/_leak_scan.py):
  - Replaced `_is_scheme_char` + manual lookback/jump scanner in `_has_url_userinfo` with `_URL_SEGMENT_RE = re.compile(r"\S*")` and cached `(seg_end, seg_last_at)` traversal mirroring [`src/superbrain/application/_privacy_scan.py`](../../src/superbrain/application/_privacy_scan.py) `_userinfo`.
  - Computes `cred = colon != -1 and "/" not in [start, colon] and "?" not in [start, colon] and "#" not in [start, colon]` (handling empty usernames like `:pa/ss@host` and empty passwords like `user:@host` and `:@host`), checks `seg_last_at` when `cred` holds (catching `alice:pass@/path` and `://user:pass@host`) or `stop` before `/`, `?`, `#` otherwise, and advances `index = find("://", start)` with cached segment bounds so nested `://` inside one whitespace-delimited segment is never skipped and scanning remains strictly `O(n)`.
- Checked siblings:
  - [`src/superbrain/domain/improvement/public_bundle/exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py) (`default_public_filter`, `stage_public_bundle`, `verify_pre_publish`) and [`src/superbrain/domain/improvement/public_bundle/models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py) (`scan_for_internal_leaks` re-exports) all call `_has_url_userinfo` through `scan_for_internal_leaks`.
  - [`src/superbrain/application/_privacy_scan.py`](../../src/superbrain/application/_privacy_scan.py) (`_userinfo`): exact behavioral oracle verified side-by-side without modification.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `not applicable` | Pure stateless string scan on archive/manifest dictionaries. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Stateless scanner with no persisted state. |
| 3 | Old binaries, old data, version fences | `holds` | Independent of manifest schema version; rejects credential URLs across all bundle payloads. |
| 4 | Every path to the same invariant | `fixed here` | Domain `scan_for_internal_leaks` and application SP1 `PrivacyFilter` (`_userinfo`) agree on all tested positive and negative credential URL forms (`user:@host`, `:pa/ss@host`, `alice:pass@/path`, `://user:pass@host`, nested `://`, non-ASCII whitespace). |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | Caching `(seg_end, seg_last_at)` preserves strictly `O(n)` scan latency (`< 1s` on 12k–15k char adversarial `http://a/://...` inputs). |
| 6 | Authority, identity and scope | `holds` | Strips/flags embedded URL credentials regardless of destination scheme or surrounding path context. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Empty username (`:pa/ss@host`), empty password (`user:@host`), credential before `/`, empty scheme (`://user:pass@host`), and nested `://` fail closed identically to SP1. |
| 8 | What actually left, and to whom | `fixed here` | Direct domain archive scans block outbound URL credential forms before application wrapper invocation. |
| 9 | The world outside the daemon | `holds` | Pure in-memory string scanning with zero external calls. |
| 10 | Evidence and oracles | `fixed here` | [`test_round4_p2_url_userinfo_sp1_parity_and_linear_time`](../../tests/domain/test_sp6_review_round4.py) checks 19 URL shapes directly against `PrivacyFilter.apply` and benchmarks 3 adversarial `3000`-segment `://` inputs. |
| 11 | The document agrees with itself | `fixed here` | Fix notes recorded here and cross-referenced in [`2026-12-06-sp6-round3-fix-notes.md`](2026-12-06-sp6-round3-fix-notes.md) and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |
