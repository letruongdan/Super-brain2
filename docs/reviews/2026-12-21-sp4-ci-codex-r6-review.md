# Round 6 — Request changes

Reviewed `c622f364` on `sp4_review_promotion`, the archived R5 review, the response notes and all 11 review lenses.

**No P1 or P2 findings. Two P3 findings remain.**

| Previous finding | Round 6 verdict |
|---|---|
| R5-F1 — Source and interpreter identity | Original rejection cases closed. Checkout containment remains incomplete. |
| R5-F2 — Exit classification | **Closed** for historical gate-generated exit statuses. |
| R5-F3 — Workflow normalization | Original mutations closed. Unicode whitespace remains a gap. |

## R6-F1 — P3 — Interpreter containment uses a string prefix

**Location** — [hosted-budget-fix-note.md:175–182](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#L175)

**Invariant** — The interpreter executable and imported package must belong to the same sealed checkout used by the gate.

**Lenses** — 4, 6, 7, 9, 10, 11.

The reconstruction derives `worktree` from `package_file` and checks:

```python
interp["executable"].startswith(worktree)
```

A string prefix does not establish directory containment.

| Synthetic hosted input | Reconstruction |
|---|---:|
| Valid checkout | 265 weights |
| Executable under `superbrain-gate-0123456789ab-other` | **265 weights** |
| Package and executable from another checkout, original shard `cwd` unchanged | **265 weights** |

**Concrete failure** — An executable in a sibling directory sharing the checkout's name prefix qualifies as belonging to the sealed checkout.

**Correction** — Bind the checkout to the recorded gate step's `cwd` and `--project` argument. Compare normalized Windows path components for both interpreter paths.

**Adjacent variants** — Prefix collisions, parent traversal, different checkout identifiers and inconsistent preflight/shard working directories.

Severity remains P3 because the documented trust model at [line 587](docs/reviews/2026-12-21-sp4-hosted-budget-fix-note.md#L587) trusts gate-generated receipts. I found no evidence that the historical measurements actually used an incorrect executable.

## R6-F2 — P3 — Unicode whitespace survives canonical workflow comparison

**Location** — [test_gate_receipt.py:1637–1652](tests/architecture/test_gate_receipt.py#L1637), [ci.yml:42–43](.github/workflows/ci.yml#L42), [ci.yml:74](.github/workflows/ci.yml#L74)

**Invariant** — Canonical workflow comparison must preserve every character that affects shell execution.

**Lenses** — 4, 7, 9, 10, 11.

Python's unrestricted `strip()` and `rstrip()` classify Unicode non-breaking spaces (`U+00A0`) as whitespace. Bash does not treat them as ordinary shell separators.

I executed two additional mutations against the actual CI contract tests.

| Mutation | Result |
|---|---|
| Non-breaking-space-only line at the end of the checkout `run: \|` block | **Survived** |
| Non-breaking space appended to the inline `uv sync` command | **Survived** |
| Ordinary space after the seal continuation backslash | Rejected |
| Shell comment inside the continued command | Rejected |
| Prepended `jobs: {}` | Rejected |
| Harmless YAML comment | Passed |

**Concrete failure** — A non-breaking-space-only line after `git checkout-index --force --all` becomes a shell command. The normalizer discards it as a trailing blank line. The canonical tests still pass even though Bash can fail the step with command-not-found.

**Correction** — Restrict normalization to explicitly permitted YAML whitespace characters. Preserve Unicode whitespace in executable scalar content. Avoid `splitlines()` interpreting additional Unicode separators as ordinary YAML line boundaries.

**Adjacent variants** — Narrow non-breaking spaces, Unicode line separators, inline shell arguments and trailing scalar content.

## Verification summary

- Inspected `git show c622f364` and all three response sections, including their invariant, sibling sweep and 11-lens tables.
- Checked historical gate behavior at `3f7e41e0`.
- Executed the embedded reconstruction in memory across both interpreter versions, seven partitions, four shards and all 265 weights.
- Confirmed rejection of dirty source, explicit source-change reasons, exit 3 and exit 1 without its required reason.
- Confirmed acceptance of ordinary exit 0 and permitted exit 1.
- Executed the canonical workflow, six-job, platform-wiring and upload contract tests against in-memory mutations.

Graphify's launcher failed, so I inspected the identified files directly. I did not independently reproduce the historical calibration from original archives, rerun the complete architecture suites or inspect untracked artifact directories. No reviewed files were modified.

**Recommendation:** Close both P3 findings before resealing the CI oracle. The original R5 P2 rejection issue is resolved.