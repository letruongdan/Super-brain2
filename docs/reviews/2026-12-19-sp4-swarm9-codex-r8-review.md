## Round 8 — Final review

**No P1/P2/P3 findings remain.**

### SW9-R7-1 — Closed

`tests/integration/test_sp4_remed_c_promotion.py:1544–1582`

| Requirement | Assessment |
|---|---|
| Actual acquired `WriterLease` captured | Passed |
| Lease no longer held | Passed |
| No registered open handles | Passed |
| Refused root tracked before cleanup | Passed |
| Physical root removal asserted | Passed |
| Removal from both creation registries | Passed |
| Subsequent exact-cache rebuild | Passed |

I independently exercised the extracted test and cleanup paths with in-memory filesystem doubles, including persistent replacement during database and CAS copying.

| Mutation | Result |
|---|---|
| Unmodified baseline | Passed |
| Remove `lease.release()` | Detected |
| Disable physical root removal | Detected |
| Omit `_CREATED_DIRS` removal | Detected |
| Omit `_CREATED_DIR_IDS` removal | Detected |

### Recording wrappers

The wrappers delegate to the original implementations, preserve their return values, and record acquisitions after cache priming. The exact-count assertions prevent ambiguous captures. Monkeypatch restoration precedes cleanup and rebuilding.

I found no additional order or state dependency.

### Whole-scope assessment

Reviewed the nine original swarm-9 files identified by the fix note and subsequent fixes against all 11 lenses. No additional findings remain within the round-3 and round-6 accepted limits.

**Verification boundaries.** HEAD `3a5c2369`, fix `c42c4192`. Graphify's launcher failed, so I consulted the committed graph directly. Independent mutation checks used in-memory doubles. The reported 923 passed, 4 skipped remain fix-note evidence. I did not independently rerun pytest, native POSIX integration or hosted CI.

No files were modified.

VERDICT: APPROVE