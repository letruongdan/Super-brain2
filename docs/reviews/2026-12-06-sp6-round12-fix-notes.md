# SP6 Round-12 Independent Review Fix Notes

- **Target branch:** `sp6_parallel_work`
- **Remediated baseline:** `e0fde2ce5743466fda0ae0d32c9b620f7185481f` (Round-11 remediation commit)
- **Independent reviewer:** Fresh `research` subagent (`ba2174e2-369e-4bcd-87e2-172cec01441c`)
- **Regression suite:** [`tests/domain/test_sp6_review_round11.py`](../../tests/domain/test_sp6_review_round11.py)

All findings below follow the mandatory 3-part structure from [`skills/review-lens/SKILL.md`](../../skills/review-lens/SKILL.md): **Invariant**, **Sibling sweep**, and complete **11-Lens table**.

---

## Finding 1 (`[P2]`) — Colliding `"eyJ"` / `"eyK"` Key Paths Enforce Cumulative SP1 `_Run._input_bytes <= MAX_TOTAL_BYTES`

### 1. Invariant
Any validation wrapper that deduplicates or splits colliding dictionary entries before invoking SP1 `PrivacyFilter.apply` must enforce SP1's cumulative node and byte input accounting (`_input_bytes <= MAX_TOTAL_BYTES`) over the un-deduplicated input tree alongside `canonical_json` output size.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py) (`_apply_strict`):
  - When `_mask_eyj_tree` encounters colliding dictionary keys after `"eyJ"` -> `"eyK"` normalization (`extra` non-empty), `_apply_strict` now invokes SP1's exact input-budget counter `run._measure(payload, 1)` on the un-deduplicated tree (catching `_pr._Reject` / `UnicodeError` as `PublicBundleError(RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, err_msg)`), then scans `extra` in `512`-element slices under `masked_pol`, and verifies `_json_bytes_within_cap(payload, _pr.MAX_TOTAL_BYTES)`.
  - Verified `_Run._measure` in [`privacy.py`](../../src/superbrain/application/privacy.py#L351-L380) adds identical `_count(0)` (`+2`) and `_check_text(size)` (`+size + 2`, total `+size + 4` per `str` element, `+ksize + 2` per dict key) accounting to `_Run.value` / `_Run._object` across nested lists and dicts, without touching SP1 code.
- Checked sibling callers (`make_privacy_public_filter`, `assert_archive_privacy_clean`, `_check_public_path_privacy`, `_apply_strict_str_batches`): all route through `_apply_strict`; non-colliding `"eyJ"` inputs execute SP1 `PrivacyFilter.apply(masked, masked_pol)` directly (preserving exact `_Run._input_bytes` accounting automatically).

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | Input-budget and privacy validation run synchronously prior to any bundle intent or emission. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Pure stateless JSON size/privacy validator. |
| 3 | Old binaries, old data, version fences | `holds` | Uses SP1's `MAX_TOTAL_BYTES` (`1,048,576`) and `_NODE_OVERHEAD` accounting directly via `run._measure`. |
| 4 | Every path to the same invariant | `fixed here` | Both non-colliding and colliding (`extra`) `"eyJ"`/`"eyK"` paths enforce cumulative `_Run._input_bytes <= MAX_TOTAL_BYTES` and `canonical_json <= MAX_TOTAL_BYTES` identically to SP1. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | `run._measure(payload, 1)` walks bounded JSON trees in strict `O(N)` with `MAX_DEPTH` / `MAX_TOTAL_BYTES` early-exit. |
| 6 | Authority, identity and scope | `holds` | Evaluated via SP1 `_Run._measure` and `FilterPolicy` before `"eyJ"` -> `"eyK"` projection. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Colliding trees exceeding `_input_bytes` while `canonical_json <= 1 MiB` (`small_collide`, `a_collide`, multi-level colliding dicts, `300`-pair colliding dicts) fail closed with `PRIVACY_FILTER_REJECTED` matching SP1. |
| 8 | What actually left, and to whom | `holds` | Both `masked` and all `512`-item `extra` chunks reject hidden `<private>` / secret payloads across `300+` colliding pairs. |
| 9 | The world outside the daemon | `holds` | Pure in-memory validation; `core/`, `cli/`, `cli_api/`, and `schemas/` untouched. |
| 10 | Evidence and oracles | `fixed here` | [`test_round12_p2_colliding_key_input_bytes_and_multi_level_parity`](../../tests/domain/test_sp6_review_round11.py) tests both `small_collide` (`829,997` CJ bytes) and `a_collide` (`885,185` CJ bytes), under-cap positive twins, multi-level colliding dicts, `300`-pair colliding dicts, and a chunk-2 `<private>` twin. |
| 11 | The document agrees with itself | `fixed here` | Updated [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2, these Round-12 fix notes, and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |
