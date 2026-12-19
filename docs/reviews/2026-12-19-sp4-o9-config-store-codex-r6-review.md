## Round 6 independent review

**Branch** `sp4_review_promotion` · **HEAD** `0197dd1d`  
**Full range** `83398d6a..HEAD` · **Priority range** `6abea172..HEAD`

I found **one P3 finding in the new POSIX test**. CX6-1 is closed at the implementation level. I found no remaining production daemon defect or separately callable store API defect under the declared trust boundary.

## CX7-1 — P3 — POSIX alias test expects an invalid ensure to succeed

**Location** [test_sp4_o9_config_store.py:483–488](tests/integration/test_sp4_o9_config_store.py#L483)

**Lens 10 — Evidence and oracles**  
Related lenses 4 and 9 — Entry points and filesystem behavior.

**Invariant** — Cross-platform regression tests must exercise supported directory spellings while preserving the pinned reader’s rejection of symlink ancestors.

The new test selects its alias using:

```python
alias = _aliases(tmp_path, cfg)[-1]
assert store.ensure_o9_config_file(alias, PAYLOAD) is not None
```

On Windows, the selected alias is an extended-length path. On POSIX, `_aliases()` returns only a directory symlink.

**Concrete failure scenario**

1. Run the test on Linux.
2. `_aliases()` creates and returns the symlink `cfg_alias`.
3. `ensure_o9_config_file()` publishes the digest through that alias.
4. `_verify_locked()` calls `resolve_pinned_file_and_bytes()`.
5. [is_pinned_regular_file():120](src/superbrain/adapters/harness/_profile_config_checks.py#L120) rejects the symlink parent through [is_valid_non_symlink_dir():65–74](src/superbrain/adapters/harness/_scratch_pin.py#L65).
6. Ensure returns `None`. The assertion fails before the once-sweep protection is exercised.

The preceding alias test already correctly recognizes that the pinned reader refuses symlink and junction paths.

**Impact** — Test-suite regression on POSIX only. The production daemon and store API are behaving correctly in this scenario.

**Recommended correction** — Ensure through the original directory and invoke the once-sweep through the symlink on POSIX. Retain the reverse-direction extended-length test on Windows. Explicitly assert that ensuring through a symlink fails closed.

**Adjacent variants for the next round**

- Windows junction and POSIX symlink in both directions.
- Extended-length Windows paths in both directions.
- A successful once-sweep followed by another spelling of the same directory, with a newly introduced stale digest proving that the latch was shared.
- Unknown identity followed by restored identity, proving that the unsuccessful attempt did not consume the latch.

## CX6-1 closure assessment

**Closed as a class within the stated trust boundary.**

| Check | Assessment |
|---|---|
| Physical directory identity | Pass |
| Direct ensure registers returned digest | Pass |
| Direct sweep shares accumulated protection | Pass |
| Once-sweep shares accumulated protection | Pass |
| Unknown identity prevents deletion | Pass |
| Unknown identity prevents successful ensure | Pass |
| Unknown identity leaves latch untouched | Pass |
| Cross-platform regression tests | CX7-1 |

I independently confirmed that the ordinary and extended-length Windows paths produce the same physical identity using the actual store module. A read-only probe with the destructive sweep body mocked also confirmed shared latch behavior, accumulated protection and conservative handling of a stat failure.

## Full-range assessment

| Area | Result |
|---|---|
| Write-once publication and collision verification | No new finding |
| Crash windows and abandoned temporary files | No new finding |
| Windows hard-link and reader-sharing semantics | No new finding |
| PID reuse and inconclusive liveness | Conservative retention |
| Bounded verification and corrupt digest recovery | No new finding |
| Daemon materialization and fallback | No new finding |
| CX1-1 through CX1-6 | Closed by redesign and replacement coverage |
| CX2 through CX5 | No reopened finding identified |
| Removed stage modules and references | No remaining live dependency identified |
| Amended design conformance | Consistent with implementation |
| Changed source files ≤600 lines | Pass, maximum 597 lines |

The new alias tests also have a coverage limitation. The test named `test_directory_aliases_share_protection_and_latch` invokes the direct sweep, which bypasses the latch. The implementation passed my separate latch probe, but the committed tests should demonstrate that property directly.

**Verification limits** — Read-only review and targeted Windows probes. I did not execute the filesystem-writing pytest suite or a native POSIX run. CX7-1 follows directly from the POSIX branch and pinned-reader checks. Graphify's launcher failed, and the escalation request was rejected. No files were edited.

**Final assessment** — Zero P1, zero P2, one P3. The outstanding change concerns the regression test exclusively. The production daemon path and separately callable store API have no demonstrated remaining correctness defect in this review.

VERDICT: CHANGES REQUESTED