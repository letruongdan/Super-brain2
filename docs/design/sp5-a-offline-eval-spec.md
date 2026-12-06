# SP5 Stream A — Offline Eval Corpus, Blind Labels, Replay Harness & Jev Stub Contract

**Baseline:** SP2 `bd4ef4b`
**Status:** Draft for SP5 Stream A (`PROPOSED / pending owner approval` for selection metrics & Jev rollout thresholds)
**Spec References:** [System Design rev 22](../superpowers/specs/2026-10-30-super-brain2-system-design.md) (§9, §12.2, §14.2, §18 O5, §19 R17-12, §20 cases 10, 29, 30, 91, 103) · SP5 Parallel Plan (`2026-12-06-sp5-parallel-work.md`, Section A)

---

## 1. Versioned Evaluation Corpus & Inclusion Criteria

**Artifact:** [eval_corpus_v1.json](../notes/sp5-fixtures/eval_corpus_v1.json) (`schema_version = "sp5-eval-corpus-v1"`)

| Artifact Component | Version | Evaluator Self-Test Pin |
|---|---|---|
| Corpus Bundle | `v1.0.0` | `sp5-eval-synthetic-v1 / offline-eval-v1` |
| Task List | `tasks-v1.0.0` | Verified against `eval_synthetic_rankings_v1.json` |
| Candidate Set | `candidates-v1.0.0` | Tokenized under `utf8-byte-v1` |
| Blind Label Set | `labels-v1.0.0` | SHA-256 pinned prior to any replay |

**Data Source:** Curated synthetic Super-brain2 SP1–SP4 engineering task scenarios paired with anonymized workflow candidate L0 cards (no raw user transcripts, secrets, or live checkout paths).

**Mandatory Strata & Inclusion Criteria:**
1. **`never_served_by_legacy`** (§12.2, §20 case 103): Tasks where at least one positively graded relevant candidate exists in the candidate pool (`grade >= 1`) and is explicitly absent from `task.legacy_served_ids`. Prevents circular evaluation biased toward historical exposure.
2. **`no_match`** (§9): Tasks for which no candidate in the pool is suitable (`no_suitable_skill = true`, all relevance grades `0`). Tests confidence gating (`0.30` threshold) and false-positive abstention.
3. **`multi_candidate_same_topic`**: Tasks containing `>= 2` candidates sharing the same `topic` (e.g., `sqlite-durability`, `windows-acl`, `handoff-merge`), requiring graded ranking accuracy (`2` = exact match, `1` = partial/related, `0` = wrong variant).
4. **`standard_served`**: Baseline regression tasks where legacy selection previously surfaced a relevant candidate.

---

## 2. Blind Labeling & SHA-256 Snapshot Pinning

**Blinding Invariants (`IndependentLabel`):**
- Both `blind_to_serving_history` and `blind_to_selector_outputs` MUST be `true` on every label record (enforced fail-closed in `offline_eval.py`).
- Forbidden keys (`legacy_served_ids`, `selector_outputs`, `selector_scores`, `exposure_history`) are rejected from label objects at parse time.
- Selectors during replay receive `EvalTaskPrompt` only — `stratum`, `legacy_served_ids`, and `IndependentLabel` are stripped before dispatch.
- Every task records `rationale` plus individual `annotator_judgments` (`annotator-a`, `annotator-b`) and explicit `disagreement_resolution` (`agreed`, `resolved_by_adjudication`, or `unresolved_disagreement` with `adjudication_note`).

**Snapshot Pinning (`CorpusSnapshotPin`):**
- Before any comparison runs, `compute_corpus_pin` computes canonical-JSON (`reject_floats=True`) SHA-256 digests:
  - `tasks_digest`
  - `candidates_digest`
  - `labels_digest`
  - `snapshot_digest` (binding corpus/task/candidate/label/self-test versions, `data_source`, `inclusion_criteria`, and the three component digests)
- `run_offline_replay` requires a pinned snapshot and calls `verify_corpus_pin` immediately before invoking either selector; any mutation raises `BrainError(ErrorCode.INTEGRITY_FAILURE)`.

---

## 3. Replay Harness, Proposed Metrics & Synthetic Self-Verification

### 3.1 Identical Replay Constraints (§12.2, §18 O5)
Both selectors (`baseline` vs `candidate`) run on identical blinded `EvalTaskPrompt` inputs under identical `ReplayBudgetConfig`:
- `candidate_count_cap = 10` (default per §9 / O5)
- `context_token_budget = 4000` (default per §10 / O5, `tokenizer = "utf8-byte-v1"`)
- `confidence_threshold = 0.30` (default per §9)
- Prefix packing stops without splitting an item if `tokens_used + candidate.l0_tokens > context_token_budget`.
- Duplicate or unknown `candidate_id`s in a selector output fail closed with `BrainError(ErrorCode.INVALID_INPUT)`.

### 3.2 Metrics & "Better-Than-Local" Thresholds (`PROPOSED / pending owner approval`)

> [!IMPORTANT]
> All metrics and rollout thresholds below carry status **`PROPOSED / pending owner approval`** per §12.2 and §19 R17-12. Until `approval_status` is explicitly changed to `APPROVED` by the project owner, `ComparisonGateResult.rollout_authorized` MUST remain `False` even when `metrics_better_than_baseline` is `True`.

| Metric | Definition / Scope | Proposed Gate Threshold (`PROPOSED / pending owner approval`) |
|---|---|---|
| `ndcg_at_cap` | Mean nDCG over matched tasks (`(2^grade - 1) / log2(rank + 1)` vs ideal top `cap`) | `candidate - baseline >= +0.05` |
| `recall_at_cap` | Mean recall of `grade >= 1` items within `cap` & token budget over matched tasks | `candidate - baseline >= +0.03` |
| `never_served_recall` | Mean recall over `never_served_by_legacy` stratum | `candidate - baseline >= +0.10` |
| `no_match_false_positive_rate` | Fraction of `no_match` tasks where selector returns `>= 1` item | `candidate - baseline <= +0.00` (zero regression) |
| `mrr` | Mean reciprocal rank of first `grade >= 1` item over matched tasks | Diagnostic (`mrr_delta` reported) |
| `multi_candidate_ndcg` | Mean nDCG over `multi_candidate_same_topic` stratum | Diagnostic (disambiguation tracking) |
| `min_sample_size` | Minimum tasks required for rollout decision (§12.2 floor) | `>= 30` tasks (`sample_size_sufficient`) |

### 3.3 Evaluator Self-Verification
- **Fixture:** [eval_synthetic_rankings_v1.json](../notes/sp5-fixtures/eval_synthetic_rankings_v1.json) (`schema_version = "sp5-eval-synthetic-v1"`, `target_evaluator_version = "offline-eval-v1"`).
- **Coverage:** 4 synthetic tasks exercising `never_served_by_legacy`, `no_match` false positive vs abstention, `multi_candidate_same_topic` with `context_token_budget` truncation (`300` tokens), and `standard_served`, verified against hand-computed `expected_metrics` to `< 1e-9` tolerance by `verify_evaluator_against_synthetic`. Deterministic concurrency verification avoids timing sleeps, synchronizing directly on reservation/cancellation/release events and asserting `max_concurrent` slot contention alongside a positive parallel twin.

---

## 4. Jev Default OFF & Stub Contract (§9, §14.2)

### 4.1 Default OFF Invariant
- `JevPolicySnapshot.jev_enabled` defaults to `False`.
- When OFF, `JevSelectionPolicyEngine.select` returns local rule-scored results (`SelectorPath.RULES`, `SelectorReason.PROVIDER_UNAVAILABLE`, `stop_reason = "jev_disabled"`) and records **0 `ProviderInvocation`** entries and **0 transport calls**.

### 4.2 Strict Allowlist Projection (§14.2 Table)
`JevOutboundPayload` rejects any disallowed fields at construction and never includes L2 content, raw evidence, handoff/continuity state, raw transcripts, or internal `LineageRef` objects:

| `JevRequestKind` | Allowlisted Fields Sent | Hard Caps & Exclusions |
|---|---|---|
| `select` (Request 1) | `filtered_task_description`, `repo_label`, `candidates[{candidate_id, kind, l0_text}]` | `skill`/`lesson` only; local-only/handoff/unknown excluded |
| `rerank` (Request 2) | `filtered_task_description`, `rerank_skills[{skill_id, l1_description}]` | `1..3` skills max; Request 2 timeout/error falls back to Request 1 |
| `classify_correction` | `filtered_user_message`, `prior_turns` | `<= 2` filtered prior turns; blocked if lineage disallowed |
| `conflict_review` | `conflict_pair{lesson_a_l0, lesson_a_conditions, lesson_b_l0, lesson_b_conditions}` | Exactly 2 distinct egress-eligible lessons |

### 4.3 Local-Only Lineage Separation
- Any task field or candidate with `provider_egress = False` on any `LineageRef`, missing `RepoPolicy`, owner mismatch, `is_restricted(ref) = True`, `unknown_source = True`, empty lineage, or `derived_from_handoff = True` is `local_only`.
- Local-only candidates are excluded from `JevOutboundPayload`, scored locally by rules (`local_score >= confidence_threshold`), merged into final ranked delivery within cap & token budget, and recorded in `SelectionTrace.local_only_candidate_ids` as **IDs only** (zero titles/L0/L1/prose).

### 4.4 Retry, Policy Epoch, Accounting & Late Responses
- **429 / 529 Retry:** Retries `RATE_LIMITED` (429) and `OVERLOADED` (529) with exponential backoff inside shared `deadline_ns`. Before every attempt and after backoff sleep, re-checks `jev_enabled`, `policy_epoch`, live egress lineage, budget cap, concurrency cap (`_in_flight` atomic check-and-add bounded by `max_concurrent`), and `deadline_ns`; never sleeps or sends past `deadline_ns`.
- **`policy_epoch` Invalidation:** Cache keys bind `(model, selector_version, prompt_schema_version, policy_epoch, state_digest, candidates_digest)`. Any policy/restriction mutation bumps `policy_epoch`, invalidating cached entries and blocking queued/unsent calls (`POLICY_EPOCH_CHANGED`, 0 transport calls).
- **Pre-Send Accounting & Unknown Usage:** Each outbound call reserves `JEV_MAX_REQUEST_COST_USD = "0.002688"` (`64,000 * $0.042 / 1,000,000`) BEFORE sending. Missing/unknown usage transitions to `InvocationState.OUTCOME_UNKNOWN` (`cost_status = "unknown"`, `settled_cost_usd = None`) and **retains `"0.002688"` reservation (never `0`)** until reconciled. Monthly caps block background calls at `>= 80%` and all Jev calls at `>= 100%`.
- **Late Responses:** Finalized `SelectionDelivery` snapshots are immutable and keyed by `delivery_id` with `delivery_digest`. `on_late_response` settles the `ProviderInvocation` (retaining `"0.002688"` if late usage is still unknown), never mutates the finalized `SelectionDelivery`, and never writes to the selection cache.

---

## 5. Layering & Guardrails
- `src/superbrain/ports/selection_eval.py`: imports only `superbrain.core.*` and stdlib.
- `src/superbrain/domain/selection/{offline_eval,jev_policy}.py`: imports only `superbrain.core.*`, `superbrain.ports.*`, sibling internal helpers `superbrain.domain.selection.{_eval_helpers,_jev_types}`, and stdlib (zero `adapters` imports).
- `src/superbrain/adapters/jev/stub_transport.py`: imports only `superbrain.core.*`, `superbrain.ports.*`, and stdlib (zero `domain` imports, zero network imports).
- Every `src/` file stays strictly `<= 600` lines.
