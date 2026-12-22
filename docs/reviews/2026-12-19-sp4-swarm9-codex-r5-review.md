## P2 — Cleanup ownership

### 1. A failed pin release can authorize deletion of a replacement directory

**`tests/support/sp4_promotion_fixtures.py:179–189, 194–205, 831–841`**  
**Lens 6 — Authority, identity and scope**

**Invariant.** Losing ownership evidence must permanently disable deletion attempts that depend on that evidence.

**Failure scenario.** A tracked directory is replaced. `_remove_tree()` detects the mismatch and calls `_forget_created_dir()`. `_release_dir_id()` removes both registry entries before calling `os.close(fd)`. If that call raises, execution never reaches `_RootReplacedError`.

The generic exception handler in `close()` consequently retains the root for retry. The next cleanup finds no recorded identity and proceeds directly to `shutil.rmtree()` on the replacement.

I reproduced this with the committed functions and in-memory filesystem doubles. The retry invoked `rmtree()` on the foreign directory.

**Adjacent variants.** Release failure after successful deletion, confirmed absence, partial deletion, retained module stores, cloned stores, and both direct and global cleanup retries.

### 2. Unreliable directory identities still authorize recursive deletion

**`tests/support/sp4_promotion_fixtures.py:167–176, 194–205`**  
**Lens 7 — Fail closed at limits and on the unknown**

**Invariant.** Recursive deletion requires a physical identity capable of distinguishing unrelated directory generations.

**Failure scenario.** A filesystem reports `st_ino == 0` for both the original directory and its replacement. `_record_dir_id()` accepts the value, including when `fstat()` agrees with `lstat()`. The subsequent comparison accepts the replacement.

I reproduced the deletion decision with two directory generations reporting `(1, 0)`.

The POSIX descriptor addresses ordinary inode recycling on filesystems with reliable identities. It does not establish uniqueness when the filesystem supplies unusable identifiers. This was an explicit adjacent variant of SW9-R4-1.

**Adjacent variants.** Zero identifiers, synthetic or constant identifiers, Windows filesystems without NTFS identity semantics, and platforms lacking `O_DIRECTORY`.

### 3. Cached templates can be reused after their physical identity changes

**`tests/support/sp4_promotion_fixtures.py:720–731, 2569–2570, 2596`**  
**Lens 4 — Every path to the same invariant**

**Invariant.** Every consumer of a cached physical resource must establish that the resource still belongs to the recorded generation.

**Failure scenario.** A cached template directory is renamed and another directory containing compatible database files appears at its former pathname. The cache lookup accepts `tpl.tpl_dir.is_dir()`. `_from_cloned_template()` then copies the replacement databases while retaining the original template's Python snapshot and payload.

The revised exit cleanup correctly refuses a different recorded identity, but the cache consumer has already accepted the replacement.

**Adjacent variants.** Replacement before cloning, replacement during template initialization, symlink or junction substitution, missing templates, cache rebuilding, and replacement between validating the template and copying its databases.

## P3 — Resource lifecycle

### 4. Failed descriptor inspection leaks the newly acquired pin

**`tests/support/sp4_promotion_fixtures.py:169–175`**  
**Lens 5 — Concurrency, shutdown and cutoffs**

**Invariant.** Every acquired descriptor must either become owned by a cleanup registry or be released on the acquisition failure path.

**Failure scenario.** `os.open()` succeeds and `os.fstat(fd)` raises. The descriptor has not entered `_ROOT_PINS`, and the explicit close only handles a successful inspection returning mismatched identities.

An in-memory fault injection confirmed zero calls to `os.close()` and no registered root after the failure. Repeated failures can exhaust descriptors in a long-running POSIX test process.

**Adjacent variants.** Inspection exceptions, identity mismatch, interrupted acquisition, failed registration, failed template initialization and repeated acquisition failures.

## Round-4 closure assessment

| Finding | Status | Assessment |
|---|---|---|
| SW9-R4-1 | Partial | The ordinary POSIX inode-reuse case is addressed. Findings 1, 2 and 4 remain. |
| SW9-R4-2 | Partial | Template handoff preserves identity and exit deletion checks it. Template reuse remains exposed under finding 3. |
| SW9-R4-3 | Closed | The revised event-order oracle rejects the reported late-hash mutation. |

## Regression-test assessment

| Test | Against round 3 |
|---|---|
| `test_swarm9_r4_tracked_root_identity_cannot_be_reused_while_tracked` | Fails because `_ROOT_PINS` is absent. On Windows this is an implementation-level failure and does not demonstrate actual identity-reuse protection. |
| `test_swarm9_r4_exit_cleanup_never_deletes_a_replaced_template` | Fails because the template handoff discards its identity. The earlier exit implementation also deletes the substituted template. |
| `test_swarm9_r3_payload_hashed_once_before_destination_checks` | Passes unchanged round-3 production code, as expected. Fails against the round-4 late-hash mutant. |

I independently exercised the hash test with isolated in-memory doubles. The late-hash mutant produced the following rejected sequence.

```text
inspect-dest
inspect-dest
hash
replace
```

An injected transient replacement failure also confirmed that the event-count assertion rejects per-attempt hashing when a retry is exercised. The committed test itself exercises the successful first-attempt path.

## Earlier rounds and original scope

SW9-R2-7 and SW9-R3-4 remain partially open through the cleanup ownership findings. I found no additional issue in the examined receipt publication, rollback reconciliation, retry classification, shard validation, serial-tail accounting, M2 changes or normal module-fixture teardown.

I cannot confirm unconditional closure of rounds 1–3 or the original nine-file scope.

**Verification limits.** Confirmed branch `sp4_review_promotion`, HEAD `ac0e7696`, and fix commit `75920afc`. Reviewed the committed changes and exercised selected functions using isolated Python doubles. Graphify's launcher failed, so I inspected the checked-in graph directly. Native POSIX behavior, full pytest execution and hosted CI remain independently unverified. No files were modified.

VERDICT: CHANGES REQUESTED