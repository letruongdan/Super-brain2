# Round 8 — Approve

**Overall verdict: Approve** for `sp4_review_promotion`, covering all 11 commits in `3f7e41e0..e6063cd7`.

**R7-F1 is closed.** No remaining P1, P2 or P3 findings identified.

## R7 verification

Reviewed `git show e6063cd7`, the [archived R7 review](docs/reviews/2026-12-21-sp4-ci-codex-r7-review.md), and the [R7 response and lens table](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#codex-ci-r7-response).

| Contract | Verdict |
|---|---|
| Canonical CI header, triggers and environment | Pass |
| External reviewer-controlled T9 seal | Pass |
| Complete canonical Windows M1 workflow | Pass |
| External Windows M1 seal | Pass |
| Printable ASCII enforcement | Pass |
| YAML structural comment normalization | Pass |
| Verbatim shell-block preservation | Pass |

I independently executed the actual contract tests against in-memory workflow mutations.

| Workflow | Negative mutations rejected | Positive controls passed |
|---|---:|---:|
| `ci.yml` | 16/16 | 4/4 |
| `windows-m1.yml` | 14/14 | 4/4 |
| **Total** | **30/30** | **8/8** |

These included all four original R7 counterexamples, alternate and duplicate seal assignments, trigger restrictions, environment overrides, Unicode whitespace, checkout changes and shell-block modifications.

## Whole-range verification

- Confirmed all **99 original top-level definitions** survive the backup-mode split byte-for-byte, including decorators and multiplicities.
- Reviewed the POSIX process-observation fixtures, physical-identity handling and Windows-specific probe boundaries.
- Executed the canonical six-job comparison, platform wiring, evidence uploads, seal sequencing and checkout contracts.
- Confirmed Ubuntu **2**, Windows **9** and macOS **3** partitions.
- Executed the reference calibration, scheduling floor, CPU-count independence and serial-tail placement tests successfully.
- Executed the Windows M1 scope and portability contracts successfully.
- Checked all 11 review lenses against the new surface. No additional finding emerged.

## Verification limits

Graphify's launcher failed and escalation was unavailable. I inspected the identified files directly and ran targeted checks using Python 3.14 with the repository dependencies.

I did not independently rerun the complete architecture suites, reconstruct historical measurements from the original archives, or execute hosted CI. Untracked artifact directories were ignored. No reviewed files were modified.

**Approved to proceed with reseal and 3B.** Final hosted acceptance remains subject to its required execution evidence.