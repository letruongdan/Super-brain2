# SP6 Round-13 Independent Review Fix Notes

- **Target branch:** `sp6_parallel_work`
- **Remediated baseline:** `c12b4a9abe707fd1f1df9d85cf974356c5d20b17` (Round-12 remediation commit)
- **Independent reviewer:** Fresh `research` subagent (`c55eda3e-7df0-4dce-8b8f-909768f10553`)
- **Regression suite:** [`tests/domain/test_sp6_review_round11.py`](../../tests/domain/test_sp6_review_round11.py)

All findings below follow the mandatory 3-part structure from [`skills/review-lens/SKILL.md`](../../skills/review-lens/SKILL.md): **Invariant**, **Sibling sweep**, and complete **11-Lens table**.

---

## Finding 1 (`[P2]`) — Zero-Overhead Per-Entry `{mk: mv}` Isolation Eliminates Colliding-Key `_NODE_OVERHEAD` False Rejections

### 1. Invariant
A validation wrapper that splits colliding dictionary entries into auxiliary structures before calling SP1 `PrivacyFilter.apply` must preserve SP1's exact `_Run._input_bytes <= MAX_TOTAL_BYTES` acceptance boundary over the un-deduplicated tree—neither under-counting oversized inputs nor injecting auxiliary list-element `_NODE_OVERHEAD` that falsely rejects valid `<= 1,048,576` multi-colliding payloads.

### 2. Sibling Sweep
- [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py) (`_mask_eyj_tree`, `_apply_strict`):
  - Changed `extra` from a flattened `list[JsonValue]` (where SP1 charged `+2` list-item `_NODE_OVERHEAD` per colliding key) to `list[tuple[str, JsonValue]]`.
  - In `_apply_strict` (`if extra:`): retains `run._measure(payload, 1)` BEFORE scanning colliding entries (enforcing exact cumulative `_input_bytes <= MAX_TOTAL_BYTES`), validates each colliding pair `(mk, mv)` directly as a single-key dictionary `{mk: mv}` via `_apply_strict_raw(privacy, {mk: mv}, masked_pol, err_msg)`, and verifies `_json_bytes_within_cap(payload, _pr.MAX_TOTAL_BYTES)`.
  - Because `{mk: mv}` is a `1`-key dictionary whose outer dict, key, value, and nesting depth never exceed `payload` (`_input_bytes({mk: mv}) <= _input_bytes(payload)`, `canonical_json({mk: mv}) <= canonical_json(payload)`, and `depth({mk: mv}) <= depth(payload)` unconditionally), zero synthetic `_NODE_OVERHEAD` can be introduced on `8`, `16`, `257`, or `513+` same-target colliding dicts while every leaf/secret check runs natively through SP1.
- Checked siblings:
  - Non-colliding `masked` trees execute `_apply_strict_raw(privacy, masked, masked_pol, err_msg)` in-place with unchanged keys/values (`0` overhead).
  - Non-`"eyJ"` containers and `_apply_strict_str_batches` / `_check_public_path_privacy` / `assert_archive_privacy_clean`: inherit `_apply_strict` directly.

### 3. Lens Table (`skills/review-lens/SKILL.md`)

| # | Lens | Status | Concrete Evidence / Reason |
| --- | --- | --- | --- |
| 1 | Crash between two durable steps | `holds` | All validation and accounting run synchronously prior to any bundle intent or emission. |
| 2 | Restore, rollback and migration rewind state | `not applicable` | Pure stateless JSON size/privacy validator. |
| 3 | Old binaries, old data, version fences | `holds` | Shares SP1 `MAX_DEPTH`, `MAX_ARRAY_ITEMS`, `MAX_OBJECT_KEYS`, `MAX_TEXT_BYTES`, and `MAX_TOTAL_BYTES` (`1,048,576`) without divergence. |
| 4 | Every path to the same invariant | `fixed here` | Eliminates `+2` list-element `_NODE_OVERHEAD` by checking `{mk: mv}` directly after `run._measure(payload, 1)`, matching SP1 across `8`-key, nested `16`-key, `257`-key, and `513`-key same-target colliding dicts at exact `1,048,576` / `1,048,577` boundaries. |
| 5 | Concurrency, shutdown and cutoffs | `holds` | Sum of per-entry bytes across `extra` is strictly `<= MAX_TOTAL_BYTES` (`1 MiB`), so `_apply_strict_raw(privacy, {mk: mv}, ...)` executes in `O(total bytes)`. |
| 6 | Authority, identity and scope | `holds` | `project_manual_submission`, `sensitive_keys`, `structural_id_fields`, `blocked_path_patterns`, and `run._measure` evaluate over unmutated keys/values prior to `"eyJ"` -> `"eyK"` projection. |
| 7 | Fail closed at limits and on the unknown | `fixed here` | Both `1,048,577` `_input_bytes` / `canonical_json` inputs and `513th`-key secrets (`<private>`, `float("nan")`, `2**63`, `sk-...`) fail closed with `PRIVACY_FILTER_REJECTED`, while `<= 1,048,576` multi-colliding trees succeed identically to SP1. |
| 8 | What actually left, and to whom | `holds` | Every `{mk: mv}` in `extra` undergoes complete SP1 secret/marker/type validation under `masked_pol`. |
| 9 | The world outside the daemon | `holds` | Pure in-memory validation; `core/`, `cli/`, `cli_api/`, and `schemas/` untouched. |
| 10 | Evidence and oracles | `fixed here` | *(Superseded by [`2026-12-06-sp6-round14-fix-notes.md`](2026-12-06-sp6-round14-fix-notes.md) and [`2026-12-06-sp6-round15-fix-notes.md`](2026-12-06-sp6-round15-fix-notes.md))* [`test_round13_p2_same_target_multi_collision_exact_cap_parity`](../../tests/domain/test_sp6_review_round11.py) verifies exact `1,048,576` vs `1,048,577` `_input_bytes` parity for `8`-key, `257`-key (`1,048,100` & `1,048,576`), nested `16`-key, and `513`-key colliding dicts with `<private>`/`NaN`/`2**63`/`sk-...` secret twins. |
| 11 | The document agrees with itself | `fixed here` | Updated [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §2.2, these Round-13 fix notes, and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md). |
