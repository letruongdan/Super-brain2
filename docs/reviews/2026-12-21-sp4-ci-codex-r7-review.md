# Round 7 — Request changes

Reviewed `sp4_review_promotion` at `dfa5b607`, including all 10 commits in `3f7e41e0..dfa5b607`, the archived R6 review, both response notes and all 11 review lenses.

**Both R6 findings are closed. One P2 finding remains in the broader CI contract.**

| Finding | Verdict |
|---|---|
| R6-F1 — Checkout identity | **Closed** |
| R6-F2 — Unicode whitespace | **Closed** |
| R7-F1 — Workflow-level execution and seal contract | **P2 — Open** |

## R7-F1 — P2 — Workflow header escapes canonical validation

**Locations** — [test_gate_receipt.py:1700–1701](tests/architecture/test_gate_receipt.py#L1700), [test_t9_ci_seal.py:32–34](tests/architecture/test_t9_ci_seal.py#L32), [ci.yml:3–16](.github/workflows/ci.yml#L3).

**Invariant** — The reviewed workflow must preserve its execution triggers and obtain its acceptance seal exclusively from the reviewer-controlled external variable.

**Lenses** — 4, 6, 7, 9, 10, 11.

The canonical comparison covers the entire `jobs:` section. Before that section, it checks only the names of the three top-level keys. The seal test separately searches the complete workflow text with a regex that also matches comments.

I executed the following mutations against the actual workflow contract, seal and checkout tests.

| Mutation | Result |
|---|---|
| Comment out the external seal assignment and supply a literal 64-character digest | **Survived** |
| Add `paths: ["docs/**"]` under `pull_request` | **Survived** |
| Add workflow-level `UV_OFFLINE: "true"` | **Survived** |
| Add workflow-level `PYTHONOPTIMIZE: "1"` | **Survived** |
| Unmodified workflow | Passed |

**Concrete failure scenario**

The following replacement passes the existing architecture checks.

```yaml
env:
  # T9_TEST_SEAL_R19_SHA256: ${{ vars.T9_TEST_SEAL_R19_SHA256 }}
  T9_TEST_SEAL_R19_SHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
```

The commented line satisfies the seal regex. Every canonical job remains unchanged. A literal digest matching a newly generated manifest would allow the workflow to supply its own expected digest, defeating external approval.

Independently, a PR path filter can prevent the entire acceptance workflow from running on code-only changes while preserving all six canonical jobs.

**Correction** — Extend the existing canonical template mechanism to cover the workflow header, including the complete `on` and `env` sections. Require the effective seal assignment to equal the external variable expression. Preserve harmless YAML-comment controls.

**Adjacent variants** — Changed branch filters, `paths-ignore`, restricted PR event types, commented or shadowed seal assignments, alternate variable references, and workflow-level environment overrides affecting Python, uv or pytest.

The committed workflow currently contains the correct triggers and external anchor. This finding concerns the strength of the regression oracle.

## R6 verification

### R6-F1 — Closed

Executed the embedded reconstruction script with synthetic receipts covering both interpreter versions, seven partitions, four shards and all 265 weighted files.

| Case | Result |
|---|---|
| Valid checkout | 265 weights, exact synthetic control |
| Prefix-sharing sibling | Rejected |
| Both interpreter paths from another checkout | Rejected |
| Parent traversal outside checkout | Rejected |
| One inconsistent step directory | Rejected |
| Different uv project | Rejected |
| Equivalent case and separator spelling | Accepted |

The normalized equality checks close the reported containment defect.

### R6-F2 — Closed

| Mutation | Result |
|---|---|
| NBSP-only trailing shell line | Rejected |
| NBSP after inline command | Rejected |
| Narrow NBSP after continuation | Rejected |
| U+2028 separator | Rejected |
| Additional shell comment inside a run block | Rejected |
| Harmless YAML structural comment | Accepted |

## Whole-range verification

- Confirmed all **99 original top-level definitions** survive the backup-mode split byte-for-byte, with matching multiplicities.
- Reviewed the POSIX fake-process handling, physical-identity fixtures and Windows-specific probe boundaries.
- Executed the canonical six-job comparison, platform wiring, upload, seal sequencing and checkout contract checks.
- Confirmed Ubuntu 2, Windows 9 and macOS 3 partition configurations.
- Executed the scheduling floor, reference calibration, CPU-count independence and serial-tail placement tests successfully.
- Executed the Windows M1 workflow scope and portability contract successfully.
- Reviewed the R6 invariant statements, sibling sweeps and both 11-lens tables.

**Verification limits** — Graphify's launcher failed, so I inspected the identified files directly. I did not independently reconstruct historical measurements from the original archives, rerun the complete architecture suites, execute hosted CI or inspect untracked artifact directories. No reviewed files were modified.

## Overall verdict

**Request changes before reseal and 3B.** Close R7-F1 with a canonical workflow-header contract and negative mutation coverage. I found no additional blocking defect in the cross-OS changes, test split, scheduling weights or R6 corrections.