# SP6 Round-8 Independent Review Fix Notes

- **Target branch:** `sp6_parallel_work`
- **Remediated baseline:** `d7857222730132ff4df16f0d07a6c7f868090bcd` (Round-7 remediation commit)
- **Independent reviewer:** Fresh `research` subagent (`2f4fa185-8a55-4328-8250-bae6d31713de`)
- **Regression suite:** [`tests/domain/test_sp6_review_round7.py`](../../tests/domain/test_sp6_review_round7.py)

All findings below follow the mandatory 3-part structure from [`skills/review-lens/SKILL.md`](../../skills/review-lens/SKILL.md): **Invariant**, **Sibling sweep**, and complete **11-Lens table**.

---

## Finding 1 (`[P1]`) — Eliminating Compound Keyword Shadowing in `_iter_trigger_snippets`

### 1. Invariant
A scan over `/`-collapsed public path segments must never let an invalid mid-segment match consume or shadow a valid SP1 secret trigger starting cleanly on a subsequent segment boundary within its span.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py) (`_iter_trigger_snippets`): replaced `_FIXED_TRIGGER_RE.finditer(joined)` with an explicit `while (match := _FIXED_TRIGGER_RE.search(joined, cursor)) is not None:` loop that sets `cursor = match.start() + 1` **before** boundary rejection or rule dispatch. As a result, when a compound keyword (`access[_-]?token`, `refresh[_-]?token`, `auth[_-]?token`, `client[_-]?secret`, `proxy-authorization`) matches mid-segment inside a prefix like `myclient_/` or `myaccess_/`, subsequent iterations still inspect `secret` / `token` / `authorization` at the `/` segment boundary.
- Verified SP1 rule parity note: under SP1 `_privacy_rules`, `secret=hunter2`, `access_token=hunter2`, `authorization=x`, `bearer <token>`, `basic <token>`, and `token <8+ tokenish chars>` match `_KEY_VALUE_SECRET` / `_AUTH_HEADER` / `_AUTH_SCHEME`, whereas `token=<val>` without whitespace does not trigger SP1 (`redacted_count == 0`).
- Checked callers: `make_privacy_public_filter`, `stage_public_bundle_for_approval`, `assert_archive_privacy_clean` (covering `target_destination`, `skills/<public_name>/<rel_path>`, and stripped `rel_path`), and `publish_public_bundle_checked` all route through `_check_public_path_privacy` -> `_iter_trigger_snippets`. Sibling `_leak_scan.py` checks full unsplit strings only.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Path checks run synchronously prior to `commit_export_intent` and `emit_fn`. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Pure stateless string scanning. |
| 3 | Old binaries, old data, version fences | `holds` | Format/schema version fences precede scanning. |
| 4 | Every path to the same invariant | `fixed here` | Cursor advancing (`cursor = pos + 1`) closes compound-keyword shadowing across `rel_path`, `skills/<public_name>/<rel_path>`, and `target_destination`. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Paired with bounded SP1 regex matching (`Finding 2`), remains `O(N)` with bounded memory. |
| 6 | Authority, identity and scope | `holds` | Enforces active `FilterPolicy` uniformly across destinations and skill paths. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Rejects `myclient_/sec/ret=hunter2`, `myaccess_/to/ken 12345678`, `myrefresh_/to/ken hunter2a`, `myauth_/to/ken hunter2a`, `myproxy-/authori/zation=x`, and `:secret` destination variants. |
| 8 | What actually left, and to whom | `fixed here` | Blocks split SP1 keyword secrets previously hidden behind compound prefixes. |
| 9 | The world outside the daemon | `holds` | Zero external I/O. |
| 10 | Evidence and oracles | `fixed here` | [`test_round8_p1_compound_keyword_shadowing_and_linear_keyword_scaling`](../../tests/domain/test_sp6_review_round7.py) verifies all compound-shadowed paths and destinations fail closed. |
| 11 | The document agrees with itself | `fixed here` | Documented in [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2, these fix notes, and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |

---

## Finding 2 (`[P1]`) — Restoring Strict Linear `O(N)` CPU & Memory Complexity in `_iter_trigger_snippets`

### 1. Invariant
Path privacy validation must run in strictly `O(N)` time and memory across all valid `< 64 KiB` paths, including repeated benign keyword-space segments matching trigger prefixes without forming SP1 secrets.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py) (`_AKIA_AT`, `_AUTH_HEADER_AT`, `_AUTH_SCHEME_AT`, `_KV_SECRET_AT`, `_iter_trigger_snippets`, `_check_public_path_privacy`):
  - Replaced `_KW_SEP_RE` (which sliced `joined[pos:end_p]` to `total` across benign whitespace phrases) with SP1's exact anchored patterns: `_AUTH_HEADER_AT` (`authorization`/`proxy-authorization` + `[:=]`), `_AUTH_SCHEME_AT` (`bearer`/`basic`/`token` + whitespace + 8+ scheme chars), `_KV_SECRET_AT` (`password|secret|...` + `[=:]` + value, max 512 inside quotes), and `_AKIA_AT`.
  - Made `_iter_trigger_snippets` and `_iter_non_ent` lazy `Iterator[str]` generators consumed incrementally by `_apply_strict_str_batches` (`128` items / `256 KiB`), so repeated benign `<kw> <word>/` segments produce `0` unnecessary tail slices and repeated adversarial secrets abort on batch #1.
- Checked sibling [`_leak_scan.py`](../../src/superbrain/domain/improvement/public_bundle/_leak_scan.py) (`_has_url_userinfo`): already single-pass `O(N)` with `0` allocations per candidate.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Executed pre-commit/pre-emit without side effects. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Pure stateless path validator. |
| 3 | Old binaries, old data, version fences | `holds` | Version gates unchanged. |
| 4 | Every path to the same invariant | `fixed here` | Same bounded SP1-exact trigger extractor runs for all paths and destinations. |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | `"token a/" * 8000`, `"secret notes/" * 4000`, `"password guide/" * 4000`, and `"authorization notes/" * 3000` drop from `O(N^2)` (`13.66s` / `~256MB`) to `< 0.1s`, and `"secret=a/" * 4000` aborts on batch #1 in milliseconds. |
| 6 | Authority, identity and scope | `holds` | Preserves SP1 structural detection rules faithfully. |
| 7 | Fail closed at limits and on the unknown | `holds` | Zero fail-open cutoffs introduced; SP1 `MAX_TEXT_BYTES` (`65536`) continues to fail closed on >64 KiB paths. |
| 8 | What actually left, and to whom | `fixed here` | Blocks `secret=a/...` and `token abcdefgh/...` identically to SP1 in linear time. |
| 9 | The world outside the daemon | `holds` | Zero external I/O. |
| 10 | Evidence and oracles | `fixed here` | [`test_round8_p1_compound_keyword_shadowing_and_linear_keyword_scaling`](../../tests/domain/test_sp6_review_round7.py) benchmarks 5 benign keyword-space paths (`60..64 KB` `< 1s`) plus 2 adversarial rejection cases (`< 1s`). |
| 11 | The document agrees with itself | `fixed here` | Documented in [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2 and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |

---

## Finding 3 (`[P2]`) — Eliminating Synthetic `.` Extension Matching on `raw_segs` in `_match_blocked_linear`

### 1. Invariant
SP1 `blocked_path_patterns` matching over `/`-separated paths must ignore empty and `.` segments before component matching identically to SP1 `_PathMatcher`, never synthesizing filename extension dots from literal `/./` directory segments.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py) (`_check_public_path_privacy`): runs `_match_blocked_linear(norm_segs, policy)` strictly on `norm_segs` (`[seg for seg in path.split("/") if seg and seg != "."]`), never on `raw_segs` or `"".join(raw_segs)`. When `raw_segs` differs from `norm_segs` (`.` segments exist), `_iter_non_ent` still yields `_iter_trigger_snippets(raw_segs)` so literal dot tokens (e.g., `/./`-split JWTs `eyJ..././eyJ..././Sfl...`) are still detected without causing false positives on `"github.com/org/./pem"`.
- Checked siblings: `normalize_bundle_rel_path` already rejects `.` segments; only `target_destination` (`require_destination`) allows `/./`.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Validated before staging/commit. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Stateless path normalization. |
| 3 | Old binaries, old data, version fences | `holds` | Version checks untouched. |
| 4 | Every path to the same invariant | `fixed here` | Blocked-path component matching aligns 100% with SP1 `_PathMatcher` (`norm_segs`) while `_iter_trigger_snippets(raw_segs)` keeps `/./`-split JWTs blocked. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Halves blocked-pattern work when `.` segments appear (`O(N)`). |
| 6 | Authority, identity and scope | `holds` | Benign `github.com/org/./pem` etc. permitted while `.en/./v`, `id_/./rsa`, `.a/./w/s/credentials` still reject. |
| 7 | Fail closed at limits and on the unknown | `holds` | `/./`-split secrets still fail closed cleanly. |
| 8 | What actually left, and to whom | `holds` | Eliminates SP1 false-positive divergence without weakening secret blocking. |
| 9 | The world outside the daemon | `holds` | Zero external I/O. |
| 10 | Evidence and oracles | `fixed here` | [`test_round8_p2_dot_destination_sp1_parity_trailing_star_and_reconcile_surrogate`](../../tests/domain/test_sp6_review_round7.py) covers all 6 benign `/./` destinations (`pem`, `key`, `env`, `p12`, `pfx`, `env/repo`) plus `/./`-split JWT rejection. |
| 11 | The document agrees with itself | `fixed here` | Documented in [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2 and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |

---

## Finding 4 (`[P2]`) — Requiring a Remaining Path Segment for Trailing Wildcard `/*` in `_match_blocked_linear`

### 1. Invariant
Every component in a multi-component `blocked_path_patterns` chain—including a trailing wildcard `"*"`—must consume at least one remaining path segment (`seg_i < n`) rather than accepting the sentinel end-state `reachable == {n}`.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py) (`_match_blocked_linear`, `kind == "star"`): filters `valid = [seg_i for seg_i in reachable if seg_i < n]` before returning `True` or computing `nxt_reach = set(range(min(valid) + 1, n + 1))`.
- Audited all 7 component kinds in `_match_blocked_linear` (`star`, `lit`, `pre`, `suf`, `sub`, `pre_suf`, `glob`): every other handler (`lit`, `pre`, `suf`, `sub`, `pre_suf`, `glob`) already filtered `seg_i < n` before accepting or advancing.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Evaluated pre-commit/pre-emit. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Pure matcher logic. |
| 3 | Old binaries, old data, version fences | `holds` | Policy pattern syntax unchanged. |
| 4 | Every path to the same invariant | `fixed here` | `star` now enforces `seg_i < n` identically to `lit`/`pre`/`suf`/`sub`/`pre_suf`/`glob`. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Remains strictly `O(N)`. |
| 6 | Authority, identity and scope | `holds` | Respects `FilterPolicy.blocked_path_patterns` without over-blocking `"references/a"` under `"a/*"`. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Rejects genuine trailing segments (`"references/a/b"`, `"dir/file.md"`, `"references/corp/keys.json"`) while allowing paths missing the trailing component. |
| 8 | What actually left, and to whom | `holds` | Aligns `_match_blocked_linear` 1-to-1 with SP1 `_PathMatcher`. |
| 9 | The world outside the daemon | `holds` | Zero external I/O. |
| 10 | Evidence and oracles | `fixed here` | [`test_round8_p2_dot_destination_sp1_parity_trailing_star_and_reconcile_surrogate`](../../tests/domain/test_sp6_review_round7.py) tests `"a/*"`, `"*/*"`, `"corp/*"`, and `"corp/*/*"` negative/positive pairs. |
| 11 | The document agrees with itself | `fixed here` | Documented in [`docs/design/sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2 and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |

---

## Finding 5 (`[P2]`) — Uniform `validate_json` UTF-8 Guard Across `reconcile_subject_id` and `sp6_report.py`

### 1. Invariant
Every canonical JSON digest and serialization helper over SP6 models must validate UTF-8 encodability via `validate_json` before invoking `canonical_json`, failing closed with `BrainError(ErrorCode.INVALID_INPUT)` even under `object.__setattr__` or direct construction bypasses.

### 2. Sibling Sweep
- [`src/superbrain/domain/improvement/public_bundle/revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py) (`reconcile_subject_id`): constructs typed `payload: dict[str, JsonValue]`, calls `validate_json(payload, reject_floats=True)`, and encodes via `canonical_json(payload)`.
- [`src/superbrain/application/sp6_report.py`](../../src/superbrain/application/sp6_report.py) (`_Canonical.to_json`): calls `validate_json(payload)` prior to `canonical_json(payload).decode("utf-8")` (allowing finite metric floats while rejecting NaN/Inf and unpaired UTF-8 surrogates, matching `sp6_holdout_report.py` and `sp6_proposals.py`).
- Checked all other SP6 canonical JSON encoders: `PublicBundleManifest.to_dict`, `PublicBundleArchive.to_dict` (`models.py`), `_cjson` (`exporter.py`), `_JsonDto.to_json_bytes` (`sp6_public_bundle.py`), `reconcile_subject_id` (`revocation.py`), `_CanonicalJsonDto.to_json_bytes` (`sp6_holdout_report.py`), and `_encode_canonical_json` (`sp6_proposals.py`) — ALL Stream C encoders enforce `validate_json(payload, reject_floats=True)` and ALL Streams A–D encoders run `validate_json`.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | `reconcile_subject_id` and JSON serialization fail prior to state commit. |
| 2 | Restore, rollback and migration rewind state | `holds` | `reconcile_policy_exports` rejects malformed IDs deterministically before clearing `reconciliation_required`. |
| 3 | Old binaries, old data, version fences | `holds` | Preserves schema/version checks. |
| 4 | Every path to the same invariant | `fixed here` | Stream C `canonical_json` entry points (`exporter.py`, `models.py`, `revocation.py`, `sp6_public_bundle.py`) enforce `validate_json(..., reject_floats=True)`, while `sp6_report.py`, `sp6_holdout_report.py`, and `sp6_proposals.py` enforce `validate_json` (blocking non-finite floats and non-UTF-8 surrogates). |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Linear structural JSON validation. |
| 6 | Authority, identity and scope | `holds` | Prevents bypassed surrogate IDs from crashing `policy_change` reconciliation signing. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Bypassed `PublicSkillId(public_name="clean\ud800")` in `reconcile_subject_id` and `OpenPolicyDecision("A-P1\ud800", ...).to_json()` both raise `BrainError(ErrorCode.INVALID_INPUT)`. |
| 8 | What actually left, and to whom | `fixed here` | Zero unhandled `UnicodeEncodeError` tracebacks or invalid UTF-8 JSON bytes can leave. |
| 9 | The world outside the daemon | `holds` | Zero non-UTF-8 JSON emitted externally. |
| 10 | Evidence and oracles | `fixed here` | [`test_round8_p2_dot_destination_sp1_parity_trailing_star_and_reconcile_surrogate`](../../tests/domain/test_sp6_review_round7.py) asserts `BrainError(INVALID_INPUT)` on both `reconcile_subject_id` and `sp6_report.OpenPolicyDecision.to_json()`. |
| 11 | The document agrees with itself | `fixed here` | Updated [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2 and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |
