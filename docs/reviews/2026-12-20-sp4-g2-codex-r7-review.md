# SP4 G2 — Independent review R7

**HEAD** `44217613` · **Parent** `8e0fe40f`
**Findings** 0 P1, 0 P2, 0 P3.

### R6-F1 — Closed

Verified `_exited_pair()` at `tests/integration/test_sp4_g2_deadline_readiness.py:224–236` through independent fault injection.

| Injected failure | Parent cleanup | HEAD cleanup |
|---|---:|---:|
| Fallback `wait()` timeout | 1/2 | 2/2 |
| `kill()` raises `PermissionError` | 1/2 | 2/2 |
| `communicate()` raises `OSError` | 1/2 | 2/2 |
| `communicate()` raises `ValueError` | 1/2 | 2/2 |
| Both communication calls time out | 2/2 | 2/2 |
| Six processes with mixed failures | 1/6 | 6/6 |

All 36 two-process fault combinations passed. Partial creation, identity lookup failure and replacement exhaustion also passed. The first cleanup exception was preserved and propagated after all cleanup attempts.

Two real subprocesses exited successfully with closed stdin.

### Regression assessment

Reviewed the complete diff and all eleven lenses. The remediation satisfies the cleanup invariant under the tested failures. The R6 response agrees with the implementation. No new findings identified.

Verification was scoped to the changed helper and documentation. Graphify was unavailable, so I inspected the Git revisions directly. The full integration and dual-Python gates were not rerun.

No repository files were modified.

**Verdict — Approve**