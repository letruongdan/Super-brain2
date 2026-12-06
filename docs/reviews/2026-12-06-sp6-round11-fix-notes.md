# SP6 Round-11 Independent Review Fix Notes

- **Target branch:** `sp6_parallel_work`
- **Remediated baseline:** `3a502c7543baecc5a8e941cabf636e8a699f6761` (Round-10 remediation commit)
- **Independent reviewer:** Fresh `research` subagent (`e571881f-4081-4d48-a700-492e6114400b`)
- **Regression suite:** [`tests/domain/test_sp6_review_round11.py`](../../tests/domain/test_sp6_review_round11.py) *(alongside unmodified [`tests/domain/test_sp6_review_round7.py`](../../tests/domain/test_sp6_review_round7.py))*

All findings below follow the mandatory 3-part structure from [`skills/review-lens/SKILL.md`](../../skills/review-lens/SKILL.md): **Invariant**, **Sibling sweep**, and complete **11-Lens table**.

---

## Finding 1 (`[P1]`) — Unicode-Safe Literal Prefilters in `_leak_scan.py` for Deterministic `<= 1 MiB` Runtime

### 1. Invariant
Every `<= 1 MiB` outbound leak scan must gate multi-branch regex engines behind cheap literal prefilters (while preserving 100% Python `re.IGNORECASE` Unicode case-folding parity across `\u0130`, `\u0131`, `\u017f`, `\u212a`) so non-matching payloads complete in tens of milliseconds without breaching deterministic timing budgets.

### 2. Sibling Sweep
- [`src/superbrain/domain/improvement/public_bundle/_leak_scan.py`](../../src/superbrain/domain/improvement/public_bundle/_leak_scan.py):
  - Split `_SECRET_VALUE_RE` into `_SECRET_FIXED_RE`, `_SECRET_AUTH_RE`, and `_SECRET_KV_RE`, keeping identical pattern semantics with zero `superbrain.application` imports (`lint-imports` clean).
  - Updated `_scan_text_findings` to compute `lowered` (`text.lower()` on ASCII, `text.casefold()` otherwise) and `re_lower` (`lowered.replace("i\u0307", "i").replace("\u0131", "i")` when `\u0130`/`\u0131` appear, verified exact across all Unicode `0x80..0x10FFFF` `re.IGNORECASE` codepoints) once per string, reusing `lowered` for `[redacted]` and `forbidden_tokens`.
  - Gated every regex behind exact C-level literal prefilters (`_FIXED_SECRET_NEEDLES`, `":"`/`"="` + `"authorization"`, `":"`/`"="` + `_KV_SECRET_NEEDLES`, `"<"` + `"private>"`, `"."` + `_FILENAME_NEEDLES` / `"id_"`, `_ABS_UNIX_NEEDLES` / drive / UNC delimiters, `":"`/`"="` + `"_"` + `"_id"`/`"_ref"`/`"revision_epoch"`, `"."` + `_STORE_NEEDLES`) inside short-circuiting `_has_secret_value` and `_scan_text_findings`.
- Checked all callers and sibling regex scanners:
  - [`_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py) (`_check_public_path_privacy`, `make_privacy_public_filter`, `assert_archive_privacy_clean`): delegates string redaction to SP1 (`_privacy_scan.py` already prefiltered) and uses linear `_build_eyj_spans` / `_has_sp1_eyj` (`60 KiB` paths `< 0.05s`, `60 KiB` bodies `< 0.01s`).
  - `stage_public_bundle`, `stage_public_bundle_for_approval`, and `verify_pre_publish` invoke `scan_for_internal_leaks`; `16 x ~60 KiB` (`~1 MiB`) staged skill completes `< 0.35s`.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Outbound scanning remains synchronous and pre-commit. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Pure stateless string/mapping leak scanner. |
| 3 | Old binaries, old data, version fences | `holds` | Archive/manifest schema versions and `1 MiB` `MAX_RESOURCE_BYTES` unchanged. |
| 4 | Every path to the same invariant | `fixed here` | Exact `re_lower` prefilters (`\u0130`, `\u0131`, `\u017f`, `\u212a`) verified against unprefiltered reference regexes (`0` mismatches across `5,000` randomized Unicode/secret samples). |
| 5 | Concurrency, shutdown and cutoffs | `fixed here` | `1 MiB` benign adversarial payloads drop from `0.43–0.86s` to `~7–119 ms`, and existing [`test_round10_eyj_linear_everywhere_and_blocked_pattern_isolation`](../../tests/domain/test_sp6_review_round7.py) passes `10/10` consecutive gate runs without relaxing its `< 0.8s` bound. |
| 6 | Authority, identity and scope | `holds` | Forbidden JSON keys and token rules preserved without widening allowlists. |
| 7 | Fail closed at limits and on the unknown | `holds` | All positive secret, Unicode `(?i)`, JWT, userinfo, absolute path, store path, and internal ref cases still reject cleanly. |
| 8 | What actually left, and to whom | `holds` | Zero false negatives on leaked tokens, keys, or Unicode variants across differential testing. |
| 9 | The world outside the daemon | `holds` | Zero filesystem or network side effects. |
| 10 | Evidence and oracles | `fixed here` | [`test_round11_p1_leak_scan_1mib_prefilters_and_unicode_parity`](../../tests/domain/test_sp6_review_round11.py) verifies all 8 `1 MiB` non-matching shapes `< 0.5s`, 15 Unicode `(?i)` twins, and `~1 MiB` `stage_public_bundle_for_approval` `< 1.0s`; `10x` full-suite stability loop passes `10/10`. |
| 11 | The document agrees with itself | `fixed here` | Updated [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2, these Round-11 fix notes, and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |

---

## Finding 2 (`[P2]`) — Recursive In-Place Container & `manual_submission=False` Parity in `_apply_strict`

### 1. Invariant
Masking `"eyJ"` inside `_apply_strict` to avoid SP1 regex backtracking must preserve 100% exact SP1 `PrivacyFilter.apply` semantics across nested containers, `FilterPolicy(manual_submission=False)`, `sensitive_keys`, `structural_id_fields`, literal key collisions, array/dict/depth bounds, and `canonical_json` `MAX_TOTAL_BYTES` escape expansion.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py) (`_contains_eyj`, `_mask_eyj_tree`, `_apply_strict`):
  - Replaced split-list/split-dict space substitution in `_apply_strict` with `_contains_eyj` fast-path + recursive `_mask_eyj_tree` matching SP1 `privacy._Run.value` / `privacy._Run._object`:
    - When `not policy.manual_submission`, evaluates `project_manual_submission(payload, policy) != payload` on the unmutated container first so `STATUS_FIELDS` and `_low_entropy_opaque_id` dicts (e.g., `{"status": "eyJ-123"}`, `{"task_id": "eyJ-" + "a" * 30}`) accept and non-exempt dicts reject identically to SP1.
    - `_mask_eyj_tree` walks up to `_pr.MAX_DEPTH`, enforces `_pr.MAX_ARRAY_ITEMS` / `_pr.MAX_OBJECT_KEYS` / `_pr.MAX_TEXT_BYTES`, runs `_Run._sensitive_key` on dict keys before masking, respects `_pr._exempt_structural` + `_pr._is_structural_id`, checks linear `_has_sp1_eyj`, unmutated `blocked_path_patterns`, and unmutated `_Run._entropy`, and replaces `"eyJ"` -> `"eyK"` **in-place** inside the copied tree so exact UTF-8 and `canonical_json` escape lengths are preserved under `masked_pol = replace(policy, blocked_path_patterns=(), sensitive_keys=frozenset(), entropy_min_length=4096, entropy_min_bits=8.0, manual_submission=True)`.
    - Colliding keys produced by `"eyJ"` -> `"eyK"` alongside existing `"eyK"` keys are routed to bounded `512`-item `extra` chunks plus explicit `_json_bytes_within_cap(payload, _pr.MAX_TOTAL_BYTES)` verification.
- Checked siblings:
  - `_apply_strict_str_batches`, `_check_public_path_privacy`, `make_privacy_public_filter`, and `assert_archive_privacy_clean`: all route through `_apply_strict`; `assert_archive_privacy_clean` also enforces manifest/archive metadata and `revocations` dictionaries through `_apply_strict`.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Synchronous validation executes before any bundle intent or publish emit. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Pure stateless JSON privacy evaluator. |
| 3 | Old binaries, old data, version fences | `holds` | Shares SP1 `MAX_DEPTH`, `MAX_ARRAY_ITEMS`, `MAX_OBJECT_KEYS`, `MAX_TEXT_BYTES`, and `MAX_TOTAL_BYTES` constants directly from `_privacy_rules`. |
| 4 | Every path to the same invariant | `fixed here` | Unifies `str`, `list`, `dict`, nested containers, `manual_submission=False`, `sensitive_keys`, and colliding-key caps with SP1 (`0` diffs across `5,000` randomized fuzz cases covering both `manual_submission=True` and `False`). |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Avoids SP1 `fast.eyj` quadratic backtracking on every nested `"eyJ"` string while bounding depth/items/bytes linearly. |
| 6 | Authority, identity and scope | `holds` | `project_manual_submission` projection and `structural_id_fields` / `sensitive_keys` policies enforce SP1 rules before masking. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Escape-expanded dicts `> 1 MiB` (`canonical_json`), `1025`-item mixed lists, `> MAX_DEPTH`, colliding secret keys, and non-JSON primitives fail closed with `PRIVACY_FILTER_REJECTED`. |
| 8 | What actually left, and to whom | `holds` | Unmutated secrets, JWTs, `<private>`, PEM, userinfo, and blocked paths never leak across any container shape. |
| 9 | The world outside the daemon | `holds` | Zero external I/O. |
| 10 | Evidence and oracles | `fixed here` | [`test_round11_p2_apply_strict_container_manual_submission_and_escape_parity`](../../tests/domain/test_sp6_review_round11.py) tests `manual_submission=False` twins, `sensitive_keys=frozenset({"ey_k"})`, `1 MiB` quote-escape dicts (with/without key collision), `1025`-element mixed list, and nested containers against `PrivacyFilter.apply`. |
| 11 | The document agrees with itself | `fixed here` | Documented in [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2, these Round-11 fix notes, and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |
