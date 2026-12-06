# SP6 Parallel Work — Round-14 Review Fix Notes

- **Scope / Branch:** `sp6_parallel_work`
- **Production code diff:** None — all Streams A–D `src/` modules were carried unchanged from Round-13 commit `18af411bf90e456a64ca057f423856dc0cdb4506` (`18af411b`) into Round-14 oracle commit `e4948baa1e56e8ad93570239b92ab2647be7249a` (`e4948baa`); Round-14 scoped only to the multi-collision privacy cap oracle (subsequent cross-stream Codex CLI Round-15 findings were remediated in [`2026-12-06-sp6-round15-fix-notes.md`](2026-12-06-sp6-round15-fix-notes.md)).
- **Remediated Artifact:** [`tests/domain/test_sp6_review_round11.py`](../../tests/domain/test_sp6_review_round11.py) (`309` lines, `<= 500`), [`docs/design/sp6-handover-ledger.md`](../design/sp6-handover-ledger.md).

---

## Finding 1 `[P2]`: Weak Multi-Collision Cap Oracle & Overclaimed Round-13 Note

- **Reported Defect:** [`test_round13_p2_same_target_multi_collision_exact_cap_parity`](../../tests/domain/test_sp6_review_round11.py) previously placed its large byte padding in non-colliding top-level `"pad_rows"` / `"pad_tail"` keys instead of inside the colliding key diverted to `extra`, allowing Round-12 (`c12b4a9a`) to pass the test; [`docs/reviews/2026-12-06-sp6-round13-fix-notes.md`](2026-12-06-sp6-round13-fix-notes.md) L39 overclaimed that the suite caught that regression directly.

### 1. Invariant

A boundary-regression oracle verifying that diverted entries avoid container inflation must place its budget-saturating payload inside the diverted entries themselves, so any regression that adds per-entry container overhead overflows the budget and fails on the unfixed implementation.

### 2. Sibling Sweep

- **Updated test helper & cases ([`tests/domain/test_sp6_review_round11.py`](../../tests/domain/test_sp6_review_round11.py)):** Replaced `_pad_dict_input_bytes` with `_pad_colliding_entry_input_bytes`, placing `[""] * 1024` list chunks plus `"a" * fill` directly inside the colliding target entry `target_dict[pad_key]` across:
  - `8`-key same-target collision (`_eyj_eyk_keys(3)` with `keys_8[0..6] = 0` and padded `keys_8[7]` at exact `_input_bytes == 1,048,576` vs `1,048,577`),
  - `257`-key same-target collision (`_eyj_eyk_keys(9, 257)` with `keys_257[0..255] = "x"` and padded `keys_257[256]` at `1,048,100` and exact `1,048,576` vs `1,048,577`),
  - nested `16`-key same-target collision (`{"outer": inner_16}` with padded `inner_16[keys_16[-1]]` at exact `1,048,576` vs `1,048,577`),
  - collided escaped `canonical_json` boundary twin (`esc_list[-1]` inside `d_esc` modified in place from `1,048,576` `<=` cap to `1,048,577` `>` cap over-cap check within `keys_8[-1]` with `_input_bytes < 1,048,576`),
  - retained `513`-key clean + `<private>x</private>`, `float("nan")`, `2**63`, and `"sk-" + "a" * 20` rejection twins.
- **Sibling regression suites:** Checked `test_round11_p1_*`, `test_round11_p2_*`, and `test_round12_p2_*` in [`tests/domain/test_sp6_review_round11.py`](../../tests/domain/test_sp6_review_round11.py) (`4 passed`), left [`tests/domain/test_sp6_review_round7.py`](../../tests/domain/test_sp6_review_round7.py) immutable per repository rules.
- **Documentation siblings:** Explicitly superseded the historical L39 coverage claim in [`docs/reviews/2026-12-06-sp6-round13-fix-notes.md`](2026-12-06-sp6-round13-fix-notes.md) via this Round-14 note and updated [`docs/design/sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) so file inventory (`66` files), line count (`309` lines), and status remain aligned without modifying `src/`.

### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure in-memory test oracle & Markdown doc update; no durable state transitions changed. |
| 2. Restore, rollback and migration rewind state | not applicable | No store persistence, epochs, or migrations touched. |
| 3. Old binaries, old data, version fences | not applicable | No persisted schema, envelope format, or binary wire changes. |
| 4. Every path to the same invariant | holds | Checked `8`-key, `257`-key, nested `16`-key, escaped `canonical_json`, and `513`-key paths against both SP1 (`_sp1_allows`) and strict SP6 (`_apply_strict`). |
| 5. Concurrency, shutdown and cutoffs | not applicable | Single-threaded synchronous unit tests; runtime remains well within CI budget. |
| 6. Authority, identity and scope | not applicable | Privacy filter boundary test only; no capability or scope checks modified. |
| 7. Fail closed at limits and on the unknown | holds | Exact `1,048,576` accept vs `1,048,577` `PRIVACY_FILTER_REJECTED` twins on both `_input_bytes` and `canonical_json`, plus `NaN` / `2**63` fail-closed checks. |
| 8. What actually left, and to whom | holds | Verified secret / `<private>` rejection on multi-colliding dicts with zero changes to `src/` sanitization. |
| 9. The world outside the daemon | not applicable | Pure in-process test inputs and repository documentation; no OS path or daemon races involved. |
| 10. Evidence and oracles | **fixed here** | Observed RED (`PublicBundleError privacy_filter_rejected`) in-memory against Round-12 `c12b4a9a:src` on `8_key_1048576`, `257_key_1048100`, `257_key_1048576`, `nested16_1048576`, and `test_round13_p2_same_target_multi_collision_exact_cap_parity` (`Windows-11-10.0.26300-SP0 \| Python 3.14.3`; re-verified under Round-15 automated `uv run --locked pytest -q` as `1 failed in 1.50s` on `git archive c12b4a9a:src` vs `8fa25533:tests/domain/test_sp6_review_round11.py::test_round13_p2_same_target_multi_collision_exact_cap_parity`), and GREEN (`4 passed in 22.08s`) on Round-14 oracle snapshot `e4948baa` (`src/` unchanged from `18af411b`). |
| 11. The document agrees with itself | **fixed here** | Supersedes [`docs/reviews/2026-12-06-sp6-round13-fix-notes.md`](2026-12-06-sp6-round13-fix-notes.md) L39 overclaim and synchronizes [`docs/design/sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) counts (`66` files, `309` lines in Round-11/14 suite). |

---

## Verification Receipts

- **Environment:** `Windows-11-10.0.26300-SP0 | Python 3.14.3`
- **Historical Round-14 RED (`git show c12b4a9a:src/superbrain/application/_sp6_bundle_privacy.py` vs `e4948baa:tests/domain/test_sp6_review_round11.py`, zero repo `src/` edits):**
  - Inline witness checks under `Windows-11-10.0.26300-SP0 | Python 3.14.3` failed RED with `PublicBundleError privacy_filter_rejected` on `8_key_1048576`, `257_key_1048100`, `257_key_1048576`, `nested16_1048576`, and `test_round13_p2_same_target_multi_collision_exact_cap_parity()` (`RED_FAIL PublicBundleError privacy_filter_rejected invalid_input: rejected`; original inline script elapsed seconds were not captured at Round-14 close).
- **Re-Verified Automated RED (`git archive c12b4a9a:src` vs `8fa25533:tests/domain/test_sp6_review_round11.py::test_round13_p2_same_target_multi_collision_exact_cap_parity` + `8fa25533:tests/fixtures`):**
  - Command: `uv run --locked pytest -q <staged_c12b4a9a_src>/tests/domain/test_sp6_review_round11.py -k test_round13_p2_same_target_multi_collision_exact_cap_parity` -> **`1 failed in 1.50s`** (`PublicBundleError: invalid_input: rejected`).
- **GREEN on Round-14 Oracle (`e4948baa`, `src/` unchanged from `18af411b`):**
  - Command: `uv run --locked pytest -q tests/domain/test_sp6_review_round11.py` (`e4948baa`) -> **`4 passed in 22.08s`** (`309` lines `<= 500`), including `8_key_1048576`, `257_key_1048100`, `257_key_1048576`, `nested16_1048576`, `esc_1048576` PASS and `esc_1048577` `REJECTED: PublicBundleError privacy_filter_rejected`.
