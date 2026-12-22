## P3 — Regression-test coverage

### 1. The template replacement test does not exercise the post-copy identity check

**Location:** `tests/integration/test_sp4_remed_c_promotion.py:1465–1486`, `tests/support/sp4_promotion_fixtures.py:755–757`

**Invariant.** Each independent identity guard must have a behavioral regression test that fails when that guard is removed.

**Lens 10 — Evidence and oracles**

**Failure scenario.** Remove the post-copy `_dir_identity_matches()` check while retaining the cache lookup check. The new regression test still passes because it replaces the template before cache lookup. The cache rebuilds successfully, and the vulnerable interval during copying is never exercised.

I independently exercised the committed test and cache function with in-memory filesystem doubles. The test passed with an unchecked clone implementation.

The test also selects `templates[0]` and accepts any cached object different from `tpl`. With multiple cached datasets, an unrelated entry can satisfy the rebuild assertion.

**Adjacent variants.** Replace the template during database copying and CAS copying, verify clone refusal and lease cleanup, verify subsequent successful rebuilding, and assert the exact `("repo_xy_batch", 1)` cache entry. Confirm that removing either identity guard independently causes a behavioral failure.

## Round-5 closure assessment

| Finding | Status | Assessment |
|---|---|---|
| SW9-R5-1 | Closed | Suppressing descriptor-close `OSError` preserves replacement refusal and subsequent ownership bookkeeping across direct and global cleanup. |
| SW9-R5-2 | Closed within scope | Zero inodes are rejected before registration. POSIX pins address ordinary inode recycling. Non-unique synthetic identifiers remain a filesystem assumption. |
| SW9-R5-3 | Implementation closed | Cache lookup and post-copy validation reject persistent identity changes. Finding 1 remains open for regression coverage. |
| SW9-R5-4 | Closed | Inspection exceptions and identity mismatches close the newly acquired descriptor before propagating failure. |

## Regression tests against round 4

| Test | Expected result against `ac0e7696` |
|---|---|
| `test_swarm9_r5_lost_identity_never_falls_back_to_path_deletion` | Fails because the simulated close error prevents the expected replacement refusal. |
| `test_swarm9_r5_unusable_identity_is_refused` | Fails because round 4 lacks explicit zero-inode refusal. On POSIX, the injected identity can instead trigger the mismatch error. |
| `test_swarm9_r5_replaced_template_is_not_reused` | Fails with `AttributeError` because `_dir_identity_matches` is absent. This failure alone does not demonstrate the behavioral regression. |
| `test_swarm9_r5_pin_is_closed_when_its_inspection_fails` | Fails because the descriptor remains unclosed following `fstat()` failure. |

All four distinguish round 4 from round 5, with the oracle limitation described above.

## Scope judgment

**I accept the remaining concurrent same-user fixture races as test-infrastructure limitations.** This is consistent with the round-3 receipt rename decision.

Under the private, owner-only test-base assumption, I would not require further implementation hardening against:

- Replacement between the final identity check and recursive deletion.
- Temporary directory substitution followed by restoration before the post-copy check.
- Changes to individual files inside an unchanged template directory.
- Filesystems supplying constant nonzero identifiers or lacking reliable generation semantics.
- Exceptional registry allocation failure or asynchronous interruption during descriptor registration.

The `_release_dir_id()` statement that it never raises should be understood as covering ordinary descriptor-close errors. Likewise, the acquisition guard covers inspection failures, while dictionary registration itself remains outside its `try` block. Neither warrants another fixture-hardening round under the accepted model.

Finding 1 concerns evidence for an already implemented guard. It does not require expanding the threat model.

## Earlier rounds and original scope

I consider SW9-R2-7, SW9-R3-4, SW9-R4-1 and SW9-R4-2 closed under the stated trust model. SW9-R4-3 remains closed.

I found no additional actionable defect in the reviewed receipt publication, rollback reconciliation, retry classification, shard validation, serial-tail accounting, M2 changes or module-fixture teardown within the nine files identified in the fix note.

**Verification limits.** Confirmed branch `sp4_review_promotion`, HEAD `cd65d092` and fix commit `448ad899`. Reviewed the committed changes and exercised the template regression oracle with isolated in-memory doubles. Graphify's launcher failed, so I consulted the checked-in graph directly. Full pytest execution, native POSIX behavior and hosted CI were not independently verified. No files were modified.

VERDICT: CHANGES REQUESTED