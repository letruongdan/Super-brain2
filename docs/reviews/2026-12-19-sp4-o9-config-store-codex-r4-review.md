# Round 4 independent review

**Branch** `sp4_review_promotion`  
**Reviewed HEAD** `9adfee6a`  
**Full range** `83398d6a..9adfee6a`  
**Priority range** `cfc62ddc..9adfee6a`

I found **one P3 finding**. CX4-2 is closed. CX4-1's locking issue is closed, but its keep-set invariant remains incomplete at the public store interface.

No P1 or P2 defect was demonstrated in the current daemon execution path.

## Finding

### CX5-1 — P3 — Direct ensure does not register the digest it returns

**Location** [\_o9_config_store.py:100–110](src/superbrain/adapters/harness/_o9_config_store.py#L100), [174–186](src/superbrain/adapters/harness/_o9_config_store.py#L174), [213–219](src/superbrain/adapters/harness/_o9_config_store.py#L213)

**Lens 4 — Every path to the same invariant**  
**Related lens 10 — Evidence and oracles**

**Invariant** — Every successfully requested digest must remain protected against subsequent same-process sweeps while its contents remain valid.

`ensure_o9_config_file()` acquires `_STORE_LOCK` but never records the requested digest in `_KEPT`. Only the two sweep entry points call `_kept_locked()`.

Consequently, successful direct use of the documented ensure API does not establish the protection that subsequent sweeps rely on.

**Concrete failure scenario**

1. Caller A invokes `ensure_o9_config_file(cfg, payload_a)` directly.
2. Ensure verifies an existing valid digest A and returns its path.
3. Caller A retains that path for subsequent use.
4. Caller B invokes `sweep_o9_config_dir(cfg, frozenset({digest_b}))`.
5. `_KEPT` contains only B. The sweep classifies A as stale at line 213 and deletes it at line 219 without inspecting its contents.

The same failure occurs with the first invocation of `sweep_o9_config_dir_once()`.

I reproduced both deletion decisions using the actual store function bodies with in-memory filesystem substitutes.

```text
verified reuse True registered {}
sweep_o9_config_dir delete A decision call(...A.json)

verified reuse True registered {}
sweep_o9_config_dir_once delete A decision call(...A.json)
```

The reproduction establishes the classification and unlink decision. It performs no physical deletion.

**Why the new regression misses this**

[tests/integration/test_sp4_o9_config_store.py:422–428](tests/integration/test_sp4_o9_config_store.py#L422) explicitly registers A through `sweep_o9_config_dir_once()` before calling ensure.

That establishes preservation of an already registered digest. It does not establish that ensure itself protects the digest it returns.

**Severity rationale**

The current daemon materialization path pre-registers every staged digest at [\_receipt_verify.py:352](src/superbrain/adapters/harness/_receipt_verify.py#L352). That protects production callers. The defect remains reachable through the separately callable store API.

**Recommended correction**

Register every successfully ensured digest under the existing lock before returning its path, covering both reuse and fresh publication. Add a regression that begins with direct ensure and subsequently performs a disjoint sweep without prior registration.

**Adjacent variants to check next round**

- Direct ensure of an existing valid digest.
- Direct ensure publishing a new digest.
- A losing publisher that successfully verifies the winning file.
- Direct sweep and first once-only sweep with disjoint keep sets.
- Failed ensure followed by reclamation.
- A positive control proving an unrelated, genuinely unused digest is still removed.

## CX4 closure assessment

| Finding | Assessment | Evidence |
|---|---|---|
| CX4-1 — Public operations bypass serialization | **Closed** | All four public file operations acquire `_STORE_LOCK`. |
| CX4-1 — Sweep bypasses accumulated protection | **Partially closed** | Both sweeps consume `_KEPT`, but direct ensure does not populate it. See CX5-1. |
| CX4-2 — Serialization test lacks entry and completion evidence | **Closed** | The counting lock establishes contention, and the test checks termination, exceptions, results, payload and temporary-file cleanup. |

The private lock-required bodies are appropriately separated. `_ensure_locked()` calls `_verify_locked()` directly, avoiding re-entry into the non-reentrant lock.

`prepare_o9_config_dir()` and `o9_config_name()` do not open published config files and do not introduce the original Windows sharing conflict.

## Earlier findings

| Finding group | Assessment |
|---|---|
| CX1-1 through CX1-6 | Original stage publication, deferred prune, marker and guard mechanisms have been removed. No recurrence identified within the declared trust boundary. |
| CX2-1 | Inconclusive reads preserve kept digests. |
| CX2-2 | Protected on daemon materialization and retry paths. The direct-interface variant remains in CX5-1. |
| CX2-3 | Existing-file reads in store verification and corruption classification are bounded. |
| CX2-4 | Deadline parsing and receipt-verdict coverage restored. |
| CX2-5 | Sweep tests explicitly control the relevant PID observation. |
| CX2-6 | Inconclusive process observations preserve temporary files. |
| CX3-1 | PID range validation precedes native calls. |
| CX3-2 | Metadata errors preserve entries and prevent successful latch consumption. |
| CX3-3 | The four public file operations now serialize publication and verification. |

## Additional review results

### Publication, verification and crash recovery

| Transition | Assessment |
|---|---|
| Interrupted temporary write | Final digest remains unpublished. |
| Interrupted after synchronization, before link | Temporary residue remains recoverable through dead-writer classification. |
| Interrupted after link, before temp unlink | Complete final file and an additional temporary name remain. |
| Concurrent publication | No-overwrite hard-link publication followed by verification preserves the intended byte check. |
| Existing mismatching target | Ensure refuses reuse without overwriting the target. |
| Failed sweep | Unsuccessful inspection or intended removal leaves the latch eligible for retry. |
| Recycled live PID | Conservative retention prevents deletion based solely on PID reuse. |

I found no demonstrated wrong-byte host launch under the stated owner-only, trusted-same-user boundary.

An unrelated Windows sharing violation can still prevent temporary-name removal. The documented residual limitation remains applicable.

### Removed implementation and tests

- No remaining references to the deleted stage modules, DACL module, former PID helper or stage writer were found in `src`, `tests` or `scripts`.
- The removed stage tests predominantly exercised machinery that no longer exists.
- The restored deadline-detail test covers both accepted and malformed observations through receipt verification.
- The probe re-snapshot change retains the negative checks for invalid snapshot and bytecode conditions.
- The legacy directory and exceptional orphan-handle retention remain documented limitations.

### Source line limits

All seven surviving changed source files satisfy the 600-line limit.

| File | Lines |
|---|---:|
| `_o9_config_store.py` | 229 |
| `_profile_config_checks.py` | 597 |
| `_receipt_verify.py` | 439 |
| `_scratch_win32.py` | 61 |
| `_o9_scratch_win32.py` | 441 |
| `host_probe.py` | 346 |
| `_daemon_handoff_factory.py` | 594 |

## Verification boundary

This was a read-only review. I inspected both requested Git ranges, the design amendment, implementation plan, fix note, prior findings, supporting implementations and regression changes. I reproduced CX5-1 using an isolated in-memory probe with bytecode generation disabled.

The Graphify launcher failed to canonicalize its script path. The project virtual-environment launcher also failed, and the system interpreter lacked `ntsecuritycon`. I therefore did not execute pytest, native NTFS sharing experiments, POSIX integration tests or architecture gates.

Git status showed a modified Graphify query-stamp file. I left it untouched. No source, documentation or test files were edited.

The remaining issue is narrowly scoped. Resolve CX5-1 and establish its regression before resealing.

VERDICT: CHANGES REQUESTED