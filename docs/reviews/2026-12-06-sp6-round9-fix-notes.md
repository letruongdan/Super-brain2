# SP6 Round-9 Independent Review Fix Notes

- **Target branch:** `sp6_parallel_work`
- **Remediated baseline:** `2db3f0dc5003bb7acbd5cf5c8db312246f481970` (Round-8 remediation commit)
- **Independent reviewer:** Fresh `research` subagent (`ec3a21b0-d6be-4702-b935-f62ee9606a02`)
- **Regression suite:** [`tests/domain/test_sp6_review_round7.py`](../../tests/domain/test_sp6_review_round7.py)

All findings below follow the mandatory 3-part structure from [`skills/review-lens/SKILL.md`](../../skills/review-lens/SKILL.md): **Invariant**, **Sibling sweep**, and complete **11-Lens table**.

---

## Finding 1 (`[P1]`) — Unicode `re.IGNORECASE` Dispatch Parity in `_iter_trigger_snippets`

### 1. Invariant
Every SP1 non-entropy trigger rule matched across `/`-collapsed public path segments must dispatch and extract using Python `re.IGNORECASE` Unicode case-folding semantics identical to SP1 `PrivacyFilter`, never dropping a matched keyword because `str.lower()` or `str.casefold()` differs from regex `(?i)` equivalence.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py) (`_iter_trigger_snippets`): removed `low_tok = tok.lower()` dispatch completely and matched directly using `_AUTH_HEADER_AT.match(joined, pos) or _AUTH_SCHEME_AT.match(joined, pos) or _KV_SECRET_AT.match(joined, pos)`. Since all three regexes use the same `(?i)` Unicode folding as `_FIXED_TRIGGER_RE` and SP1 `_privacy_rules` over disjoint keyword sets, `\u017f` (`ſ`), `\u0130` (`İ`), `\u0131` (`ı`), and `\u212a` (`K`) dispatch identically to SP1 across `ba\u017fic`, `bas\u0130c`, `bas\u0131c`, `author\u0130zation`, `author\u0131zation`, and `\u212a`-substituted keys.
- Checked siblings:
  - `_match_blocked_linear`: matches filesystem `blocked_path_patterns` case-insensitively via `.lower()`, matching SP1 `_PathMatcher._matches` (`token.lower()`) verbatim.
  - `_leak_scan.py` (`scan_for_internal_leaks`, `_has_url_userinfo`): evaluates unsplit values directly without `.lower()` keyword dispatch.
  - `make_privacy_public_filter`, `stage_public_bundle_for_approval`, `assert_archive_privacy_clean`, and `publish_public_bundle_checked`: all delegate path scanning to `_check_public_path_privacy` -> `_iter_trigger_snippets`.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Executed synchronously prior to `commit_export_intent` and `emit_fn`. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Pure stateless path scanning. |
| 3 | Old binaries, old data, version fences | `holds` | Schema/manifest version checks precede scanning. |
| 4 | Every path to the same invariant | `fixed here` | Eliminating `tok.lower()` dispatch aligns `_iter_trigger_snippets` 100% with SP1 `(?i)` Unicode folding across filter, staging, archive, and publish gates. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Anchored `.match(joined, pos)` attempts are `O(1)` at keyword match positions. |
| 6 | Authority, identity and scope | `holds` | Prevents Unicode `(?i)` equivalents of secret headers/schemes from bypassing `FilterPolicy`. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | All six Unicode `(?i)` variants (`ba\u017fic`, `bas\u0130c`, `bas\u0131c`, `author\u0130zation`, `author\u0131zation`, `to\u212aen`) fail closed with `PRIVACY_FILTER_REJECTED`. |
| 8 | What actually left, and to whom | `fixed here` | Blocks Unicode-folded split credentials from reaching staged manifests or outbound archives. |
| 9 | The world outside the daemon | `holds` | Zero external I/O. |
| 10 | Evidence and oracles | `fixed here` | [`test_round9_unicode_casefold_eyj_linear_and_all_canonical_json_guards`](../../tests/domain/test_sp6_review_round7.py) exercises all 6 Unicode variants across filter, staging, and archive verification. |
| 11 | The document agrees with itself | `fixed here` | Updated [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2, these fix notes, and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |

---

## Finding 2 (`[P1]`) — Linear `O(N)` `eyJ` JWT Span Extraction Across All Valid `< 64 KiB` Paths

### 1. Invariant
Every trigger validator and non-entropy scan stage in `_check_public_path_privacy` / `_iter_trigger_snippets` must execute in strictly `O(N)` aggregate time and memory across all valid `< 64 KiB` paths, including repeated `"eyJ"` segments lacking dot delimiters.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py) (`_JWT_RUN_RE`, `_build_eyj_spans`, `_iter_trigger_snippets`, `_check_public_path_privacy`):
  - Replaced repeated per-match `_TOKEN_CHAR_RE["eyJ"].match(joined, pos)` regex backtracking with `_build_eyj_spans(joined)`, initialized lazily at most once per path on the first `"eyJ"` trigger: scans maximal `[A-Za-z0-9_.-]+` runs once, splits runs containing `>= 2` dots and `"eyJ"`, and maps every valid `eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}` start offset to its exact match end in `O(N)`.
  - In `_check_public_path_privacy` (`_iter_non_ent`), avoids passing synthetic `/`free `joined` runs containing `15k+` `"eyJ"` repeats into SP1's unsplit string scanner unless structural markers (`<`, `-----BEGIN `, or `://` + `@`) appear—and when they do, sanitizes `"eyJ"` on the `joined` structural copy after `_iter_trigger_snippets` has already extracted all valid JWTs—cutting `64 KB` `"eyJ/" * 16000` runtime from `1.90s` (`> 2.3s` in staging) down to `< 0.08s`.
- Checked all remaining patterns in `_TOKEN_PREFIX_RES` (`github_pat_`, `gh`, `sk-`, `xox`, `AIza`), `_AKIA_AT`, `_AUTH_HEADER_AT`, `_AUTH_SCHEME_AT`, and `_KV_SECRET_AT`: each is single-class greedy with no nested quantifier backtracking.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Executed pre-commit/pre-emit without side effects. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Pure stateless path validator. |
| 3 | Old binaries, old data, version fences | `holds` | Format version gates unchanged. |
| 4 | Every path to the same invariant | `fixed here` | `_build_eyj_spans` matches identical substrings to SP1 `_FIXED_TOKENS[6]` (`eyJ...`) for filter, staging, destination, and archive checks. |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | Eliminated `O(N^2)` backtracking both in `_iter_trigger_snippets` and on synthetic `/`stripped `joined`; `"eyJ/" * 16000 + "b"`, `"eyJ/" * 15000 + "./b"`, and `"https://u:p@host/" + "eyJ/" * 15000` execute in `< 0.08s`. |
| 6 | Authority, identity and scope | `holds` | Enforces active `FilterPolicy` uniformly across all path lengths. |
| 7 | Fail closed at limits and on the unknown | `holds` | Split and nested valid JWTs fail closed cleanly; SP1 `MAX_TEXT_BYTES` continues rejecting `> 64 KiB` inputs. |
| 8 | What actually left, and to whom | `fixed here` | Rejects valid split and nested JWTs (`eyJ123.eyJ1234/5678.9012.3456`) deterministically without timeout risk. |
| 9 | The world outside the daemon | `holds` | Zero external I/O. |
| 10 | Evidence and oracles | `fixed here` | [`test_round9_unicode_casefold_eyj_linear_and_all_canonical_json_guards`](../../tests/domain/test_sp6_review_round7.py) benchmarks all 5 repeated `"eyJ"` shapes `< 0.5s` alongside split/nested JWT rejection twins. |
| 11 | The document agrees with itself | `fixed here` | Documented in [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2 and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |

---

## Finding 3 (`[P2]`) — Uniform `validate_json` Guards Across `holdout/simulator.py` and `proposal_gen/generator.py`

### 1. Invariant
Every canonical JSON digest and serialization helper over SP6 domain and application models must run `validate_json` before invoking `canonical_json`, failing closed with `BrainError(ErrorCode.INVALID_INPUT)` rather than raising raw `UnicodeEncodeError`/`ValueError` or coercing Python tuples.

### 2. Sibling Sweep
- [`src/superbrain/domain/measurement/holdout/simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py): added `validate_json(payload, reject_floats=True)` in `deterministic_unit_float` and `validate_json(payload)` (allowing finite `HoldoutCandidate` float scores while rejecting `NaN`/`Inf`, unpaired UTF-8 surrogates, and non-JSON tuples, matching `sp6_holdout_report.py`) prior to `canonical_json` in `compute_request_digest`. Verified all internal holdout simulator callers pass JSON dicts/strings only.
- [`src/superbrain/domain/improvement/proposal_gen/generator.py`](../../src/superbrain/domain/improvement/proposal_gen/generator.py): added `_cjson` (`validate_json(payload, reject_floats=True)` + `canonical_json(payload)`) and applied it at both `canonical_json` digest sites (`skill_scope` digest and resource risk digest).
- Exhaustive repo scan confirmed every remaining SP6 `canonical_json` call site across Streams A–D (`metrics`, `holdout`, `public_bundle`, `proposal_gen`, and all 4 `sp6_*.py` application modules) already invokes `validate_json`.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Validation precedes digest emission / assignment persistence. |
| 2 | Restore, rollback and migration rewind state | `holds` | Deterministically rejects malformed inputs before seed/digest computation. |
| 3 | Old binaries, old data, version fences | `holds` | Rejects `float` / non-JSON types uniformly alongside existing schema checks. |
| 4 | Every path to the same invariant | `fixed here` | 100% of SP6 `canonical_json` call sites (9/9 modules across domain & application) now invoke `validate_json` prior to canonical serialization. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Linear input validation. |
| 6 | Authority, identity and scope | `holds` | Prevents bypassed surrogate/tuple payloads from distorting PRNG seeds or `ChangeProposal` digests. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | `deterministic_unit_float`, `compute_request_digest`, and `generator._cjson` raise `BrainError(ErrorCode.INVALID_INPUT)` on `"\ud800"`, `float("nan")`, and `tuple`. |
| 8 | What actually left, and to whom | `fixed here` | Zero raw `UnicodeEncodeError` / `ValueError` exceptions or unvalidated bytes can escape SP6 digest helpers. |
| 9 | The world outside the daemon | `holds` | Pure in-memory JSON validation. |
| 10 | Evidence and oracles | `fixed here` | [`test_round9_unicode_casefold_eyj_linear_and_all_canonical_json_guards`](../../tests/domain/test_sp6_review_round7.py) covers surrogates, `NaN`, and `tuple` inputs on `holdout` and `proposal_gen` digest helpers. |
| 11 | The document agrees with itself | `fixed here` | Updated [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2, these fix notes, and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |
