# SP6 Round-10 Independent Review Fix Notes

- **Target branch:** `sp6_parallel_work`
- **Remediated baseline:** `3137a5fd98619c7e19994926a620349476863835` (Round-9 remediation commit)
- **Independent reviewer:** Fresh `research` subagent (`d8970b39-5aaa-4a20-a357-c5af90f7043b`)
- **Regression suite:** [`tests/domain/test_sp6_review_round7.py`](../../tests/domain/test_sp6_review_round7.py)

All findings below follow the mandatory 3-part structure from [`skills/review-lens/SKILL.md`](../../skills/review-lens/SKILL.md): **Invariant**, **Sibling sweep**, and complete **11-Lens table**.

---

## Finding 1 (`[P1]`) — Linear `O(N)` `eyJ` / JWT Scanning Everywhere (`_sp6_bundle_privacy.py` and `_leak_scan.py`)

### 1. Invariant
Every SP6 public-bundle privacy scanner and trigger check—across path filters, dot-peel segment checks, bundle file bodies, manifest metadata, and outbound leak scans—must execute in strictly `O(N)` time and memory across all valid payload sizes (`<= 64 KiB` SP1 strings/paths and `<= 1 MiB` resource blobs), never triggering quadratic regex backtracking on repeated `"eyJ"` / `"eyJ-"` segments followed by non-JWT dots.

### 2. Sibling Sweep
- [`src/superbrain/domain/improvement/public_bundle/_leak_scan.py`](../../src/superbrain/domain/improvement/public_bundle/_leak_scan.py):
  - Removed `\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}` from `_SECRET_VALUE_RE`.
  - Added stdlib-only linear `_has_jwt_token(text)` using `_JWT_RUN_RE = re.compile(r"[A-Za-z0-9_.-]+")` and `_WORD_CHAR_RE = re.compile(r"\w")`, invoked from `_scan_text_findings` to append `f"{context}:secret_pattern"`.
  - Audited remaining branches in `_SECRET_VALUE_RE`, `_BLOCKED_SECRET_FILENAME_RE`, `_ABS_PATH_RE`, `_INTERNAL_REF_MARKER_RE`, `_INTERNAL_STORE_MARKER_RE`, and `_has_url_userinfo`: all remain linear with no `superbrain.application` imports preserved (`lint-imports` clean).
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py):
  - Added `_has_sp1_eyj(text)` (backed by linear `_build_eyj_spans`) and central `_sanitize_eyj_str(privacy, text, policy, err_msg)`.
  - Refactored `_apply_strict` around `_apply_strict_raw` so EVERY `"eyJ"`-containing string, list batch, and non-exempt dict value is pre-validated in `O(N)` on unmutated text (`_utf8_len <= MAX_TEXT_BYTES`, `_has_sp1_eyj`, `_Run._path_token` blocked-path check, `_Run._entropy`) and masked `"eyJ"` -> `"eyK"` before entering `PrivacyFilter.apply` under `masked_pol = replace(policy, blocked_path_patterns=(), entropy_min_length=4096, entropy_min_bits=8.0)`.
  - Verified mixed `list` and `dict` containers never weaken `blocked_path_patterns` or `entropy` on non-`"eyJ"` elements or dict keys / size bounds, and structural ID exemptions respect `k in policy.structural_id_fields and _exempt_structural(k, v, policy.entropy_min_length)` just like SP1 `privacy._Run._object`.
- Checked callers across SP6: `make_privacy_public_filter`, `assert_archive_privacy_clean`, `_check_public_path_privacy`, `default_public_filter`, `stage_public_bundle`, `stage_public_bundle_for_approval`, `verify_pre_publish`, and `publish_public_bundle_checked` all route through `_sp6_bundle_privacy.py` and `_leak_scan.py`.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | All scanning and validation remain pure synchronous pre-commit checks. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Pure stateless path, body, and metadata scanners. |
| 3 | Old binaries, old data, version fences | `holds` | Format/manifest version fences and `MAX_TEXT_BYTES` (`64 KiB`) checks preserved identically. |
| 4 | Every path to the same invariant | `fixed here` | `_has_jwt_token` (`_leak_scan.py`) and central `_sanitize_eyj_str` in `_apply_strict` (`_sp6_bundle_privacy.py`) close backtracking across paths, dot-peels, file bodies, archive metadata, and `1 MiB` leak scans. |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | Eliminates multi-second `O(N^2)` CPU stalls (`"eyJ" * 20000 + ".a.bb.cc.dd"` and `"eyJ-" * 15000 + ".a.bb.cc.dd"` run `< 0.05s`; `120 KB` runs `< 0.5s` (~40 ms) and `~1 MiB` runs `< 0.8s` (~375 ms) in leak scans). |
| 6 | Authority, identity and scope | `holds` | Active `FilterPolicy` rules and structural ID exemptions match SP1 authority without weakening policy on non-`"eyJ"` items. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Unpaired UTF-8 surrogates, `> MAX_TEXT_BYTES` inputs, valid JWTs (`\beyJ...`), split `<private>`, unmutated high-entropy strings, and blocked paths fail closed with `PRIVACY_FILTER_REJECTED` / `secret_pattern`. |
| 8 | What actually left, and to whom | `fixed here` | Prevents malicious or benign `"eyJ-"` blobs/paths from bypassing filters or causing DoS prior to bundle staging or outbound leak checks. |
| 9 | The world outside the daemon | `holds` | Zero external I/O. |
| 10 | Evidence and oracles | `fixed here` | [`test_round10_eyj_linear_everywhere_and_blocked_pattern_isolation`](../../tests/domain/test_sp6_review_round7.py) verifies linear timings (`120 KB`, `~1 MiB`, `60 KB` paths & bodies, archive) plus positive JWT & negative boundary twins. |
| 11 | The document agrees with itself | `fixed here` | Updated [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2, these Round-10 fix notes, and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |

---

## Finding 2 (`[P2]`) — Masking Isolation Against `blocked_path_patterns` & Dead Structural Guard (`_sp6_bundle_privacy.py`)

### 1. Invariant
Normalizing or masking tokens on slash-collapsed or JWT-guarded strings to accelerate structural checks (`<private>`, PEM headers) or avoid backtracking must never trigger unrelated `FilterPolicy.blocked_path_patterns` or `entropy` rules that do not match the unmutated input, and structural guards must not retain dead conditions.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py):
  - Removed the ad-hoc `joined.replace("eyJ", "exJ")` expression and dead `or ("://" in joined and "@" in joined)` branch from `_check_public_path_privacy`.
  - Runs slash-collapsed `<private>` / `-----BEGIN ` structural detection on unmutated `joined` with `blocked_path_patterns=()` (`_apply_strict(privacy, joined, replace(path_policy, blocked_path_patterns=()), err_msg)`), because `_match_blocked_linear(norm_segs, policy)` already evaluated `blocked_path_patterns` over normalized path components.
  - Replaced `"eyJ"` -> `"exJ"` everywhere with unmutated `_PathMatcher` (`run._path_token.sub(run._blocked_path, text)`) + unmutated `run._entropy(text)` in `_sanitize_eyj_str`, masking `"eyJ"` -> `"eyK"` only for SP1 rules checked under `replace(policy, blocked_path_patterns=(), entropy_min_length=4096, entropy_min_bits=8.0)`.
- Checked siblings: `assert_archive_privacy_clean` and `make_privacy_public_filter` share `_check_public_path_privacy` and `_apply_strict`, and randomized differential checks across `"eyJ"`, `"eyK"`, `"exJ"`, `<private>`, PEM, credentials, blocked patterns (`*exj*`, `*eyk*`, `*eyj*`, `*secret*`), and entropy tokens confirm 0 SP1-vs-SP6 verdict divergence.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Pre-staging / pre-publish stateless checks. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Stateless per-path / per-payload filter logic. |
| 3 | Old binaries, old data, version fences | `holds` | `FilterPolicy` schema/field validation inherited from `core` and SP1 unchanged. |
| 4 | Every path to the same invariant | `fixed here` | `blocked_path_patterns` runs strictly on unmutated text (`_match_blocked_linear` / `_sanitize_eyj_str`) and is disabled (`()`) on collapsed `joined` structural checks and `"eyK"`-masked scans; dead `"://" in joined` guard removed. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | No regex backtracking or redundant full-path scans. |
| 6 | Authority, identity and scope | `holds` | Custom `FilterPolicy(blocked_path_patterns=...)` rules enforce exact SP1 allow/reject semantics without masking false positives or bypasses. |
| 7 | Fail closed at limits and on the unknown | `holds` | `<private>` + `"eyJ"`, valid JWTs, and matching unmutated `blocked_path_patterns` (`*eyj*`) still fail closed (`PRIVACY_FILTER_REJECTED`). |
| 8 | What actually left, and to whom | `holds` | `"references/<pri/vate>/eyJ/readme.md"` and `"references/<pri/vate>/eyJ1234.5678.9012/readme.md"` continue rejecting cleanly under custom policies. |
| 9 | The world outside the daemon | `holds` | Pure in-memory evaluation. |
| 10 | Evidence and oracles | `fixed here` | [`test_round10_eyj_linear_everywhere_and_blocked_pattern_isolation`](../../tests/domain/test_sp6_review_round7.py) pairs `"references/<a>/eyJ/readme.md"` allow parity under `("*exj*", "*eyk*")` with `*eyj*` and `<pri/vate>` rejection twins. |
| 11 | The document agrees with itself | `fixed here` | [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2 removes dead `"://"` description and accurately documents `_has_jwt_token`, `_sanitize_eyj_str`, `"eyK"` isolation, and `blocked_path_patterns=()`. |
