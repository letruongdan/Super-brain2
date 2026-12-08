# SP4-4 · Skill Promotion Test Pack & Fixture (`fixture` scope)

**Date:** 2026-12-06 · **Baseline:** `33f017f` · **Scope:** **`fixture`** (`SP4_PROMOTION_SCOPE = "fixture"`)

## 1. Explicit Scope Notice (`fixture` vs `native`)

- **Scope:** Strictly **`fixture`** only (`tests/support/sp4_promotion_fixtures.py` and `tests/integration/test_sp4_skill_promotion.py`).
- SP3 skill storage tables (`SkillVersion`, `SkillPin`, `SkillUsage`, `ReadAck`, `SkillRef` with `revision_epoch`) and SP4-4 production `application/skill_promotion.py` do not exist yet on baseline `33f017f`.
- **Requirement sources in this checkout:** `docs/superpowers/specs/2026-10-30-super-brain2-system-design.md`, `docs/notes/2026-12-05-sp4-0-o9-and-decisions.md`, and `docs/superpowers/plans/2026-11-10-super-brain2-parallel-development.md` (note: the SP4 implementation plan file is external to this `33f017f` checkout).
- **Reusability & `PromotionBackendProtocol` boundary:** `PromotionBackendProtocol` defines the core transaction/read contract (`capture_state`, `issue_nonce`, `commit_batch_promotion`, `prepare_task`, `get_artifact`, `read_evidence`) shared by `CanonicalPromotionManifest`, `build_batch_promotion_manifest`, `build_promotion_approval_message`, `assert_promotion_state_unchanged`, and `assert_batch_promotion_transition`. Queue/discovery/variant-lifecycle APIs (`promotion_queue`, `search_knowledge`, `create_delivery`, `propose_variant_merge`, `approve_variant_merge`, `record_usage`, `evaluate_default_switch`, `apply_default_switch`, `sweep_dormant_variants`, `restore_dormant_variant`) and test setup/fault-injection seams (`register_repo`, `add_skill`, `set_pin`, `set_default_threshold_config`, `quarantine_digest`, `revoke_skill`, `skills`, `consumed_nonces`, `merge_proposals`, `restore_epoch`, `policy_locked`) are currently concrete methods/attributes on `FixturePromotionStore` and will bind to real SP3+SP4 port adapters once SP3 lands. Note that `capture_state(repo_principals=...)` probes `read_evidence` directly through the backend contract instead of deriving ACL booleans from internal dictionaries, snapshots store authority/policy/threshold/revocation (`revoked_skill_refs`, `revoked_skill_digests`)/ack-ledger (`admitted_owner_delivery_indices`, `recorded_usage_event_keys` — lock immutability verified behaviorally via `local_file` -> `mcp_delivery` replay with zero private attribute checks)/sequence state, and only tolerates expected ACL errors (`NOT_FOUND`, `QUARANTINED`), propagating unexpected faults such as `POLICY_UNAVAILABLE` or `STORAGE_CORRUPT`. Every `status="ok"` `get_artifact` call mints a `ServedReceiptRecord` tagged with `read_mode="delivery"|"explicit"`, `issued_scope`, and `issued_status`; qualifying active `OWNER` delivery receipts advance `variant_activity` immediately at server `served_at`; `register_repo` validates all `checkout_ids` atomically via `require_opaque_id` before committing any updates to `repo_policies`, `grants`, `registered_principals`, or `checkout_ids` while pruning stale `(principal_id, repo_id)` grants for principals outside `policy.owner_id`, and `record_usage` (via narrowed `auth_principal_id: str | None`) plus `_verify_receipt_binding` re-verify live `repo_policies[repo_id].owner_id == principal.owner_id` alongside grants so neither former owners holding unpruned grants across direct policy overrides/restores nor channel-switched/post-restore retries (`mcp_delivery`, `mcp_explicit`, `local_file`) can admit or squat identity-scoped `(owner_id, repo_id, principal_id, event_id)` keys (`recorded_usage_event_keys`), while unauthenticated calls (`principal=None`) remain non-locking; `revoke_skill` blocks both `rec.ref` and `rec.ref.digest` across all scopes/epochs/revisions; `_has_restricted_lineage` pins every evidence lineage ref to an unrevoked `EvidenceRecord` matching `(owner_id, repo_id, kind, digest)` with non-quarantined digest, and `_is_blocked` enforces quarantine, revocation, and lineage restrictions uniformly across explicit/delivery `get_artifact`, `prepare_task`, `search_knowledge`, `promotion_queue`, `_verify_receipt_binding`, `_valid_read_ack_events`, `evaluate_default_switch`, and `restore_dormant_variant` (`DORMANT` rows only, leaving historical `REJECTED` siblings outside restore validation and state transition); and `_is_threshold_config_compatible` enforces unified `proposed >= live` policy compatibility across `evaluate_default_switch` and `apply_default_switch`.
- **§8.7 path regex tradeoff (`pending_§19` heuristic):** `_ABS_POSIX_MULTI_RE` and `_ABS_POSIX_ROOT_RE` use `_POSIX_SEG_CHARS` (`[\w\u0300-\u036f\u1dc0-\u1dff.%~+-]+` — note `@` such as `/@scope/pkg` is currently excluded pending §19 scope confirmation) paired with `_POSIX_LEFT_CHARS = frozenset("([\"'=,:`")` and clean boundary delimiters including trailing `<>` (`(?=$|[\s)\]}}\"'.,;!?`:<>])`) plus deterministic `O(N)` block/inline scanning (`_split_commonmark_lines`, `_COMMONMARK_LINE_SPLIT_RE`, `_iter_inline_blocks`, `_try_match_container`, `_match_html_block_open`, `_measure_ws`, `_consume_cols`, `_slice_from_cursor`, `_tail_min_start_for_hr`, `_has_at_least_n_char`, `_is_setext_or_hr`, `_ATX_BODY_RE`, `_ORD_MARKER_RE`, `_FENCE_BODY_RE`, `_HTML_BLOCK_TYPE1_OPEN_RE`, `_HTML_BLOCK_TYPE1_CLOSE_RE`, `_HTML_BLOCK_TYPE2_CLOSE_RE`, `_HTML_BLOCK_TYPE3_CLOSE_RE`, `_HTML_BLOCK_TYPE4_OPEN_RE`, `_HTML_BLOCK_TYPE4_CLOSE_RE`, `_HTML_BLOCK_TYPE5_CLOSE_RE`, `_HTML_BLOCK_TYPE6_OPEN_RE`, `_HTML_TAG_START_RE`, `_HTML_CLOSE_TAG_END_RE`, `_ASCII_HTML_WS`, `_has_candidate_abs_slash`, `_has_raw_abs_posix`, `_peel_markdown_and_boundaries`, `_starts_with_abs_posix`, `_strip_tags_and_scan_attrs`, `_find_html_tag_end`, `_extract_html_attr_values`, `_html_attrs_have_abs_posix`, and `_block_has_abs_posix_path`): `_split_commonmark_lines(text)` splits strictly on CommonMark §2.1 ASCII line endings (`\r\n`, `\n`, `\r`, never splitting Unicode line breaks `\u2028`, `\u2029`, `\x0b`, `\x0c`, or `\x85` so mid-paragraph Unicode separators cannot simulate blank lines or prematurely end Type 6 HTML blocks); `_measure_ws(text, idx, col, virt_sp)`, `_consume_cols(text, idx, col, virt_sp, target_cols)`, and `_slice_from_cursor(text, idx, virt_sp)` compute exact 4-space CommonMark tab-stop visual columns and preserve partial-tab virtual leading spaces (`virt_sp`) across container boundaries; `_try_match_container(line, idx, col, virt_sp, *, in_paragraph, hr_min_start=None)` checks `ws_cols <= 3` at the current cursor, uses per-line cached `_tail_min_start_for_hr(line, ch)` + `_has_at_least_n_char(line, nonws_idx, ch, 3)` (preserving `O(N)` scaling across deeply nested lists without rescanning thematic-break tails), and peels one `>` blockquote marker (including an optional single-column post-`>` space via `_consume_cols`) or bullet/ASCII-only ordered list marker (`"0" <= ch <= "9"` and `_ORD_MARKER_RE = re.compile(r"[0-9]{1,9}[.)]")` rejecting Unicode digits like Arabic-Indic `٢.` / fullwidth `２)` per CommonMark §2.1/§5.2, tracking `1..4`-column continuation widths `ws_cols + m_width + spaces_after` while enforcing CommonMark's `in_paragraph` guard with `in_paragraph=all_matched and in_paragraph and not new_containers` so non-`1.` ordered markers and empty list items cannot interrupt directly inside the same matched paragraph, yet cleanly split when an outer `"list"` or `"quote"` container closes on `not all_matched`). `_iter_inline_blocks` maintains an explicit `(c_kind, c_need, c_has_content)` container stack `containers: list[tuple[str, int, bool]]` plus a `quote_indices: list[int]` index tracker (`_trim_containers(depth)`), `open_fence: tuple[str, int, int] | None` (`(f_char, f_len, f_depth)`), `open_html: tuple[re.Pattern[str] | None, int] | None` (`(close_re, block_depth)`), and `in_indented_code: bool`: on every line it matches open `containers` up to `limit = min(open_fence[2] if open_fence is not None else (open_html[1] if open_html is not None else len(containers)), len(containers))` (jumping blank lines directly via `quote_indices` up to `min(next_q, limit)` while trimming a trailing empty `"list"` whose `not c_has_content`, matching consecutive `"list"` runs in `O(1)` per frame via `run_consumed` and a single `_consume_cols` per whitespace segment, and matching `"quote"` via `ws_cols <= 3` + `>` + optional space); inside an open fence, `matched < f_depth` exits the fence (`_trim_containers(matched)`, `_flush(); open_fence = None; in_indented_code = False; all_matched = True`) and falls through to reprocess the exited line normally (`- > \`\`\``, `- item\n  > \`\`\``, `1. > \`\`\``, `> - > \`\`\``), while at `matched == f_depth` blank interior lines call `_flush()` while keeping `open_fence` active, closing fences (`ws_cols <= 3` at `f_depth` with matching char run `>= f_len`) call `_flush()` and set `open_fence = None`, and body lines (including literal `> \`\`\`` beyond `f_depth`) append `_slice_from_cursor(raw_line, idx, virt_sp)` into `current` without stripping extra containers. Inside an active CommonMark §4.6 HTML block (`open_html`), `matched < block_depth` closes the exited container & HTML block (`_trim_containers(matched); _flush(); open_html = None; in_indented_code = False; all_matched = True`) and falls through normally, while at `matched == block_depth`, Type 6 HTML blocks (`close_re is None`, covering all `62` CommonMark §4.6 Type 6 tags case-insensitively with `re.IGNORECASE | re.ASCII` and `[ \t]|/?>|$` boundary) terminate on blank lines (`_flush(); open_html = None; continue`), and Type 1–5 HTML blocks (`<script|pre|style|textarea>` with `re.IGNORECASE | re.ASCII`, `<!--`, `<?`, `<![A-Z]`, `<![CDATA[`) preserve blank interior lines (`current.append(...)`) and close upon matching `close_re.search(line_tail)` (`_flush(); open_html = None`), keeping Type 2 multiline comments such as `<!--\n> **Read\n/builds/cache/**\n-->` intact for recursive `_strip_tags_and_scan_attrs` inspection and preventing non-ASCII case-folded `<ſcript>`, `</ſcript>`, or `<ſection>` from matching HTML block rules, while Type 7 lines (`<span>`, `<br>`, `<hgroup>`, `</script>`, `<!doctype html>`) stay inside the active paragraph per CommonMark §4.6. Outside `open_fence` and `open_html`, blank lines shrink `_trim_containers(matched)` (dropping any trailing empty list item whose `not c_has_content`) and call `_flush(); in_indented_code = False`; non-blank lines mark surviving unflagged `containers[:matched]` frames downward in `O(1)` amortized work with `c_has_content = True`; non-structural lazy continuations (`not all_matched` while `current` is non-empty outside indented code) preserve `containers` across both blockquotes and list items while dropping closed containers when `not current`; `ws_cols >= 4` outside an active paragraph enters/extends `in_indented_code = True` (preventing tab-expanded `\t\`\`\` ` / post-blank `- item\n\n  \t\t\`\`\` ` / post-empty-list `-\n\n    \`\`\` ` indented code blocks from mimicking fences, whereas active-paragraph `- item\n  \t\t\`\`\` ` with `in_paragraph=True` stays in the open list paragraph rather than entering `in_indented_code`); and new containers push onto `containers` with `has_content = not (is_last and nk == "list" and trailing_blank)` (keeping enclosing parents `True` across `- -` / `> -` while flagging only an empty trailing list item), while fenced openers (`_FENCE_BODY_RE`, `ws_cols <= 3`, scanning non-empty `info.strip(" \t")` while honoring CommonMark backtick-info inline exclusion, closing `open_fence = None` on exit or EOF), CommonMark §4.6 Type 1–6 HTML block openers (`_match_html_block_open(raw_line, nonws_idx)` at `ws_cols <= 3` starting with `<`), ATX headings (`_ATX_BODY_RE`, `ws_cols <= 3`), and slice-free linear `O(N)` Setext underlines / thematic breaks (`_is_setext_or_hr(..., allow_setext=all_matched and in_paragraph and not new_containers)` with tab-aware `ws_cols <= 3`, disallowing lazy Setext `=`, `===`, `-`, `--` when `not all_matched` while still letting thematic breaks `---`, `***`, `___` interrupt cleanly) run directly at the post-container cursor. `_has_candidate_abs_slash(text)` accelerates `_has_raw_abs_posix(text)` via C `text.find("/")` scanning checking `pos == 0 or (prev := text[pos - 1]) in _POSIX_LEFT_CHARS or prev.isspace()` and `text[pos + 1] != "/"` across all Unicode codepoints before running `_ABS_POSIX_MULTI_RE` / `_ABS_POSIX_ROOT_RE`, `_mask_balanced_inline_pairs` short-circuits cleanly (`if adj_char not in cur: return False`), and `_peel_markdown_and_boundaries` (`if not md_changed:` `<` index scan) avoids redundant passes without changing match semantics. `_HTML_CLOSE_TAG_END_RE = re.compile(r"[ \t\n\f\r]*>", re.ASCII)` replaces unbounded `block.find(">", ...)` on closing HTML tags (`if hdr.group(1):`), failing immediately at the first `<` or non-ASCII-whitespace character without `raw_rest` slicing or quote scanning (preventing `O(N^2)` scanning on 20,000 unclosed `</a ...>` or whitespace-padded `</span ...>` tags before a trailing `>`), while opening tags (`else:`) call `_find_html_tag_end(block, hdr.end(), last_gt, unclosed_quotes)` linearly in `O(N)` using `_HTML_TAG_DELIM_RE` (`re.compile(r"""[<>"']""")`) and C `str.find(quote)` quote balancing (`quote = None` matching `'...'`/`"..."` attribute delimiters linearly without Python per-char overhead so `3.6 MB` `<a ...>` payloads stay `< 0.08s` and valid `<a title="example <b attr=">docs</a>` attributes pass without false-aborting, while `<>` in `_ABS_POSIX_*_RE` and `_html_attrs_have_abs_posix` fail closed on unclosed-quote attribute smuggling). `_HTML_VOID_TAGS` covers all `14` HTML5 void elements (`area`, `base`, `br`, `col`, `embed`, `hr`, `img`, `input`, `link`, `meta`, `param`, `source`, `track`, `wbr`), `_HTML_BLOCK_OR_VOID_TAGS` expands that set with `61` explicit HTML block tags (`75` tags total across block + void), and `_HTML_SAFE_UNMATCHED_CLOSE_TAGS = _HTML_BLOCK_OR_VOID_TAGS | _HTML_INLINE_CLOSE_TAGS` (`109` tags total) allows syntactically valid standalone CommonMark §6.6 HTML close tags (`</tagname` + optional ASCII whitespace `_ASCII_HTML_WS = frozenset(" \t\n\f\r")` + `>`, enforced strictly by both `_HTML_TAG_START_RE = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9-]*)(?=[ \t\n\f\r/>])", re.ASCII)` and `_HTML_CLOSE_TAG_END_RE` across matched and unmatched closing tags — excluding ambiguous POSIX names like `</var>`, `</data>`, `</etc>`, `</build-cache>`, `</builds/cache/>`, as well as slash-bearing or malformed forms like `</span/>`, `</DIV/>`, `</script />`, `</span x=1>`, and `</span\u00a0>`) to emit `" "` after `_starts_with_abs_posix` checks instead of synthesizing fake `/div` or `/span` paths; `_peel_markdown_and_boundaries` + `_strip_tags_and_scan_attrs(block, sep_before, sep_after, *, _depth=0)` peel Markdown emphasis/strikethrough (`_PAIRED_INLINE_SPECS`, including `<` and `>` abutting HTML tags) and HTML tags/comments (`<!--...-->`) symmetrically while tracking immediate left/right separator context (`prev_open_end`, `prev_open_sep`, `prev_close_end`) and checking `_starts_with_abs_posix` at every separator boundary: nested inline non-block non-void non-self-closing opening tags propagate `prev_open_sep` cleanly (`docs<em><strong>/runbook.md</strong></em>` allowed, `Check **a**<em><b>/builds/cache/</b></em>` rejected), whereas `tag in _HTML_BLOCK_OR_VOID_TAGS or self_close` forces `effective_sep_before = True` unconditionally ahead of `prev_open_end` (blocking `docs<em><br/>/2026</em>(note)`, `docs<em><div/>/2026</em>(note)`, `docs<em><div>/2026</em>(note)`, `docs<em><span/>/2026</em>(note)`, `See docs<em><menu>/2026</menu></em> here.`, `See docs<em><summary>clean</summary>/2026</em> here.`, etc.), matched closing block/void tags (`tag in _HTML_BLOCK_OR_VOID_TAGS or (gt + 1) in sep_after` — blocking `docs<em><div>clean</div>/2026</em>(note)`, `See docs<em><menu>clean</menu>/2026</em> here.`), unmatched closing tags (`_starts_with_abs_posix(block, gt + 1)`), and HTML comments (`_has_abs_posix_path(block[lt + 4 : end_c], _depth=_depth + 1) or _starts_with_abs_posix(block, end_c + 3)` using `last_comment_end = block.rfind("-->")`, plus `prev_open_end = -1; prev_close_end = end_c + 3`, blocking `docs<em><!--note-->/2026</em>(note)`) all fail closed directly; tag attributes extract quoted/unquoted values cleanly via `_extract_html_attr_values` (using `_ASCII_HTML_WS` for CommonMark ASCII attribute lexing) and recurse through `_html_attrs_have_abs_posix(attrs, _depth=_depth + 1)` while keeping void-tag unquoted trailing slashes (`<input value=/etc/>docs`) unstripped from `self_close`; unmatched `<...` angle fallbacks compute `next_lt = block.find("<", lt + 1, search_end)` before bounded `block.find(">", lt + 1, gt_end)`; `_HTML_BLOCK_OR_VOID_TAGS` pads `" "` (`<br/>docs/runbook.md`), inline tags collapse without phantom spaces (`<em>docs</em>/runbook.md`), and `_depth > _MAX_WRAPPER_PASSES` / `open_depth > _MAX_WRAPPER_PASSES` (`_MAX_WRAPPER_PASSES = 6`) fail closed (`<a><b><c><d><e><f><g>text</g></f></e></d></c></b></a>`). `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources` (`229` rejected cases), `test_project_content_gate_allows_markdown_and_html_clean_blocks` (`17` structural/HTML cases x `3` gates = `51` nodes), `test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs` (`24` `O(N)` matching/nonmatching scaling checks `< 0.25s`, including `D=2000`/`D=1000` nested list and `open_html` Type 1/2/nested-list stress), `test_project_content_gate_linear_scaling_ratio_on_large_html_inputs` (`8` scaling-ratio assertions including `nested_list_depth_continuation_scaling` comparing `n_small=300` vs `n_large=5000` plus `n_small=2000` vs `n_large=20000` HTML/closing-tag inputs `comment_unclosed_with_gt`, `comment_early_close_then_unclosed`, `angle_numeric_unclosed_with_gt`, `html_attr_unclosed_with_gt`, `close_tag_unclosed_with_gt`, `close_tag_nbsp_unclosed_with_gt`, & `close_tag_whitespace_unclosed_with_gt`, checking `is expected`, `dt_large < 0.70s` & ratio `<= max(dt_small, 0.03) * (scale * 1.8)`), and `test_approve_merge_and_default_switch_block_numeric_and_backtick_paths` (`53` cases x `2` gates = `106` nodes) verify enforcement across batch, merge, and default-switch gates while keeping `PrivacyFilter` checks (`<private>...</private>` -> `privacy_filter_redacted`). Because `_ABS_POSIX_ROOT_RE` scans root-prefixed tokens conservatively, slash-command prose such as `` `/plan` `` or `" /plan"` also fails closed inside fixture scope; narrowing non-filesystem slash prose and `@`-segment handling belongs to SP4-4/§19 confirmation.
- **Native production check already exercised:** `test_change_proposal_targeting_harness_skill_dir_rejected_pre_approval` exercises the real `superbrain.core.proposals.assert_not_skill_or_internal_target` and `superbrain.application.review_apply.ReviewApplyService.create_proposal` against real SQLite/policy storage (`trusted_tmp`), including a non-skill positive twin (`CLAUDE.md`).
- **Runtime successor (SP4-4 Phase 2 Track B):** See [2026-12-07-sp4-4-promotion-runtime.md](2026-12-07-sp4-4-promotion-runtime.md) for the live `SkillStore`/`PolicyStore` runtime implementation, upgraded `test_sp4_skill_promotion.py` (`SP4_PROMOTION_SCOPE = "runtime"`), dual-Python receipts, and 11-lens audit.

## 2. Repo X / Repo Y 2-Skill Batch Dataset

All identities below are synthetic fixture identities under `store_id = "store-sp4-4-fixture"`, `owner_id = "owner-dan"` (with `other_owner_id = "owner-mallory"` for cross-owner isolation), registered checkouts `chk-x-1` / `chk-y-1` / `chk-other-1`, and principals `p-x-claude` (`mac-x`), `p-y-codex` (`mac-y`), and `p-other-claude` (`mac-z`):

| Entity / ID | Owner | Repo / Scope | Group / Variant | Full `SkillRef` / Digest | Role in Dataset |
|---|---|---|---|---|---|
| `skill-alpha` v1 | `owner-dan` | `repo-x` / `project` | `grp-alpha` / `var-alpha-main` | `(skill-alpha, epoch=1, rev=1, <closure>)` | Pinned in `repo-x` via `SkillPin` (`alpha_v1`); patched to v2 without `adopt`. |
| `skill-alpha` v2 | `owner-dan` | `repo-x` / `project` | `grp-alpha` / `var-alpha-main` | `(skill-alpha, epoch=1, rev=2, <closure>)` | Batch item 1 (`reuse_read_ack_count=4`, ranked #1 in promotion queue). |
| `skill-beta` v1 | `owner-dan` | `repo-x` / `project` | `grp-beta` / `var-beta-main` | `(skill-beta, epoch=1, rev=1, <closure>)` | Batch item 2 (`reuse_read_ack_count=2`, 3-file closure: `SKILL.md`, `checklist.md`, `examples.md`). |
| `skill-gamma` v1 | `owner-dan` | `repo-x` / `project` | `grp-gamma` / `var-gamma-main` | `(skill-gamma, epoch=1, rev=1, <closure>)` | Control project skill (`reuse_read_ack_count=0`), excluded from batch; stays `project`. |
| `ev-alpha-1`, `ev-alpha-2`, `ev-beta-1`, `ev-gamma-1` | `owner-dan` | `repo-x` only | — | SHA-256 of synthetic evidence bytes | Private source evidence linked via `LineageRef`; never crosses repo ACL. |

## 3. Before / After State Tables (2-Skill Batch Positive Case)

Tested by `test_promotion_keeps_source_evidence_private_and_repo_pin_stable` and asserted via `assert_batch_promotion_transition`:

| State Dimension | Before Approval (`project`) | After Atomic Batch Promotion (`owner`) |
|---|---|---|
| `skill-alpha` v2 `scope` & `SkillRef` | `project`, `(skill-alpha, 1, 2, D_alpha2)`, `promoted=False` | `owner`, **exact same** `(skill-alpha, 1, 2, D_alpha2)`, `promoted=True` |
| `skill-beta` v1 `scope` & `SkillRef` | `project`, `(skill-beta, 1, 1, D_beta1)`, `promoted=False` | `owner`, **exact same** `(skill-beta, 1, 1, D_beta1)`, `promoted=True` |
| `skill-gamma` v1 `scope` (unpromoted) | `project`, `promoted=False` | `project`, `promoted=False` (unchanged) |
| Resource closure (`closure_resource_digests`) | Sorted canonical `ResourceDigest` tuple | Identical `closure_resource_digests` and exact returned `resources` bytes |
| `project_heads` for promoted heads | `(owner-dan, repo-x, grp-*, var-*-main)` present | Cleared on promotion so unpinned `repo-x` later follows `owner_defaults` & `owner_heads` updates |
| `owner_head[(owner-dan, grp-alpha, var-alpha-main)]` | Absent (`None`) | `(skill-alpha, 1, 2, D_alpha2)` |
| `owner_head[(owner-dan, grp-beta, var-beta-main)]` | Absent (`None`) | `(skill-beta, 1, 1, D_beta1)` |
| `repo-x` `SkillPin[(owner-dan, repo-x, grp-alpha)]` | `(skill-alpha, 1, 1, D_alpha1)` | **Unchanged** `(skill-alpha, 1, 1, D_alpha1)` (`prepare_task` for X keeps serving v1) |
| `repo-y` visibility (`prepare_task`, `search_knowledge`, `get_artifact`) | Denied (`[]` / `NOT_FOUND` on all X skills) | Reads exact `alpha_v2` & `beta_v1` closures with `scope="owner"`, `promoted=True`; `gamma_v1` still `NOT_FOUND` |
| `owner-mallory` (`repo-other`) visibility | Denied (`NOT_FOUND`) | Denied (`NOT_FOUND`) |
| Source evidence ACL (`ev-alpha-1/2`, `ev-beta-1`) | `repo-x`: `allowed`; `repo-y`: `not_found` | `repo-x`: `allowed`; `repo-y`: **`not_found`** (verified both via `capture_state` and direct post-commit `read_evidence` calls) |
| Challenge nonce state (`issued_nonces` / `consumed_nonces`) | Issued server challenge bound to subject/action/risk/trust/expiry, unspent | Server nonce spent atomically only after all batch item validations pass |

## 4. Canonical Batch Promotion Manifest: `spec_locked` vs `pending_§19`

Defined in `MANIFEST_FIELD_TAGS` in `tests/support/sp4_promotion_fixtures.py`:

| Field | Classification | Specification / Decision Basis |
|---|---|---|
| `store_id` | `spec_locked` | §11.3 `ApprovalMessage.store_id` (checked on both `manifest.store_id` and `approval.store_id`) |
| `owner_id` | `spec_locked` | §8.7 & §11.3 `ApprovalMessage.owner_id` |
| `target_scope` | `spec_locked` | §8.7 promotion target scope (`"owner"`) |
| `items[].skill_ref` | `spec_locked` | §8.7 & §8.8 full 4-tuple `(skill_id, revision_epoch, revision, digest)` |
| `items[].group_id`, `items[].variant_id` | `spec_locked` | §8.8 head scope key `(group, variant, scope, repo)` |
| `items[].closure_resource_digests` | `spec_locked` | §11.3 full digest closure of all accompanying resources |
| `envelope.action` | `spec_locked` | §11.3 `ApprovalAction.SKILL_PROMOTE` (also reused with distinct `canonical_digest` subjects for default switch / merge until dedicated sub-actions lock in §19) |
| `envelope.risk_level` | `spec_locked` | §11.3 server-classified risk (`RiskLevel.LOW` for plain-text `c6` component per `_kernel_approval.py`, matching §11.3:1150) |
| `envelope.risk_policy_version`, `envelope.subject_revision` | `spec_locked` | §11.3 `RISK_POLICY_VERSION` fence and `ApprovalMessage.subject_revision` equality (`sorted` by `ResourceDigest.name` across wire round-trips) |
| `envelope.trust_generation`, `nonce`, `expires_at` | `spec_locked` | §11.3 server-issued `IssuedNonce` binding, `issued_at <= now < expires_at`, single-use replay fence |
| `schema_version` (`1`) | **`pending_§19`** | SP4-0 note §3 #5 proposed canonical manifest version |
| `source_repo_id` | **`pending_§19`** | SP4-0 note §3 #5 proposed single-origin repo binding per batch |
| `items` canonical sort order | **`pending_§19`** | Deterministic sort by `SkillRef.sort_key()` (item tuple itself is `spec_locked`) |
| `items[].expected_owner_head_ref` | **`pending_§19`** | SP4-0 note §3 #5 proposed optimistic concurrency precondition on owner head |

## 5. Atomic Whole-Batch Refusal Matrix

Every case signs a server-issued approval for 2 skills (`skill-alpha` v2 + `skill-beta` v1), mutates **one** condition, invokes `commit_batch_promotion`, asserts BOTH the exact `ErrorCode` AND exact reason substring, and asserts `assert_promotion_state_unchanged(before, after)` (including `skills` with resource `executable`/`command_reference` flags, `parent_refs`/`evidence_ids`, `reuse_read_ack_count`, & `source_label`, `evidences`, `revoked_evidence_ids`, `project_heads`, `owner_heads`, `owner_defaults`, `repo_pins`, `variant_activity`, `issued_nonces`, `consumed_nonces`, `quarantined_digests`, `revoked_skill_refs`, `revoked_skill_digests`, `merge_proposals`, `usage_events`, `deliveries`, `issued_served_receipts`, `dormancy_refreshed_receipts`, `repo_policies`, `grants`, `registered_principals`, `checkout_ids`, `signers`, `trust_generation`, `restore_epoch`, `policy_locked`, `default_threshold_config`, `consumed_project_ack_receipts`, `consumed_project_ack_ids`, `authenticated_usage_indices`, `admitted_owner_delivery_indices`, `delivery_seq`, `receipt_seq`, and evidence ACLs):

| Case / Mutation | Test Function | Asserted `(ErrorCode, reason)` | Verified Outcome |
|---|---|---|---|
| `revision_epoch` changed on item 2 after restore (`epoch 1 -> 2`, same revision & digest; item 1 survives at `epoch=1`) | `test_batch_approval_rejects_changed_epoch_or_resource` | `(REVISION_CONFLICT, "skill_ref_missing_or_epoch_changed:skill-beta")` | Item 2 refused; both stay `project`; fresh approval with `(alpha@e1, beta@e2)` succeeds (positive twin) |
| Resource bytes/digest mutated on item 2 (`examples.md` tampered) | `test_batch_approval_rejects_changed_epoch_or_resource` | `(REVISION_CONFLICT, "resource_closure_changed:skill-beta")` | Both items stay `project`; no partial commit |
| Source head revision advanced (`beta_v1 -> beta_v2`) | `test_atomic_whole_batch_refusal_matrix[head_revision_source_advanced]` | `(REVISION_CONFLICT, "source_head_revision_changed:skill-beta")` | Refused; no state change |
| Target `owner_head` changed after signing (`expected_owner_head_ref` mismatch) | `test_atomic_whole_batch_refusal_matrix[owner_head_expected_conflict]` | `(REVISION_CONFLICT, "owner_head_mismatch:skill-beta")` | Refused; no state change |
| Signer revoked (without bumping `trust_generation`) | `test_atomic_whole_batch_refusal_matrix[signer_revoked]` | `(UNAUTHENTICATED, "signer_revoked")` | Refused; no state change |
| `trust_generation` bumped (signer still active) | `test_atomic_whole_batch_refusal_matrix[trust_generation_bumped]` | `(REVISION_CONFLICT, "trust_generation_mismatch")` | Refused; no state change |
| Signature tampered | `test_atomic_whole_batch_refusal_matrix[signature_tampered]` | `(UNAUTHENTICATED, "invalid_approval_signature")` | Refused; no state change |
| Exact expiry instant (`now == expires_at`) | `test_atomic_whole_batch_refusal_matrix[exact_expiry_instant]` | `(REVISION_CONFLICT, "approval_expired")` | Refused; no state change |
| Approval expired (`now > expires_at`) | `test_atomic_whole_batch_refusal_matrix[approval_expired]` | `(REVISION_CONFLICT, "approval_expired")` | Refused; no state change |
| Approval before `issued_at` (`now < issued_at`) | `test_atomic_whole_batch_refusal_matrix[before_issued_at]` | `(REVISION_CONFLICT, "approval_not_yet_valid")` | Refused; no state change |
| Caller-invented unissued nonce | `test_atomic_whole_batch_refusal_matrix[unissued_nonce]` | `(UNAUTHENTICATED, "unissued_nonce")` | Refused; no state change |
| Nonce replayed | `test_atomic_whole_batch_refusal_matrix[nonce_replayed]` | `(REVISION_CONFLICT, "nonce_already_consumed")` | Refused; no state change |
| Server nonce bound to different subject (`nonce_binding_mismatch`) | `test_atomic_whole_batch_refusal_matrix[nonce_binding_mismatch]` | `(REVISION_CONFLICT, "nonce_binding_mismatch")` | Refused; no state change |
| Risk policy version mismatch (`risk_policy_version=2`) | `test_atomic_whole_batch_refusal_matrix[risk_policy_version_mismatch]` | `(UNSUPPORTED_VERSION, "risk_policy_version_mismatch")` | Refused; no state change |
| Subject revision mismatch (`subject_revision=2`) | `test_atomic_whole_batch_refusal_matrix[subject_revision_mismatch]` | `(REVISION_CONFLICT, "subject_revision_mismatch")` | Refused; no state change |
| Manifest store ID mismatch (`store-foreign`) | `test_atomic_whole_batch_refusal_matrix[manifest_store_id_mismatch]` | `(INVALID_INPUT, "manifest_store_id_mismatch")` | Refused; no state change |
| Wrong approval action (`SKILL_ACTIVATE` instead of `SKILL_PROMOTE`) | `test_atomic_whole_batch_refusal_matrix[wrong_action]` | `(REVISION_CONFLICT, "approval_action_mismatch")` | Refused; no state change |
| Repo policy `manual_submission_enabled=False` | `test_atomic_whole_batch_refusal_matrix[policy_disabled]` | `(POLICY_UNAVAILABLE, "repo_policy_disabled")` | Refused; no state change (verified retryable with same signed approval in F8 test) |
| Policy store locked after restore (`policy_locked=True`) | `test_atomic_whole_batch_refusal_matrix[policy_locked]` | `(POLICY_UNAVAILABLE, "policy_locked")` | Refused; no state change |
| `project-content` fail: repo identifier in `SKILL.md` (`repo-x`) | `test_atomic_whole_batch_refusal_matrix[project_content_repo_name]` | `(INVALID_INPUT, "project_content_rejected:SKILL.md:forbidden_identifier:repo-x")` | Refused; no state change |
| `project-content` fail: machine ID in accompanying `examples.md` (`mac-x`) | `test_atomic_whole_batch_refusal_matrix[project_content_accompanying_machine_id]` | `(INVALID_INPUT, "project_content_rejected:examples.md:forbidden_identifier:mac-x")` | Refused; no state change |
| `project-content` fail: arbitrary POSIX path in `checklist.md` (`/root/.ssh/...`) | `test_atomic_whole_batch_refusal_matrix[project_content_accompanying_abs_posix]` | `(INVALID_INPUT, "project_content_rejected:checklist.md:absolute_path")` | Refused; no state change |
| `project-content` fail: absolute Windows path in `SKILL.md` (`D:\...`) | `test_atomic_whole_batch_refusal_matrix[project_content_abs_path]` | `(INVALID_INPUT, "project_content_rejected:SKILL.md:absolute_path")` | Refused; no state change |
| `project-content` fail: secret / `<private>` via `PrivacyFilter` | `test_atomic_whole_batch_refusal_matrix[project_content_secret]` | `(INVALID_INPUT, "project_content_rejected:privacy_filter_redacted")` | Refused; no state change |
| Resource digest quarantined in batch | `test_atomic_whole_batch_refusal_matrix[resource_quarantined]` | `(QUARANTINED, "resource_quarantined:skill-beta")` | Refused; no state change |
| Skill revision digest quarantined directly | `test_atomic_whole_batch_refusal_matrix[skill_digest_quarantined]` | `(QUARANTINED, "resource_quarantined:skill-beta")` | Refused; no state change (plus `test_quarantine_blocks_across_all_scopes_and_pins`) |
| Lineage evidence revoked (`ev-beta-1`) | `test_atomic_whole_batch_refusal_matrix[lineage_restricted]` | `(QUARANTINED, "lineage_restricted:skill-beta")` | Refused; no state change |
| Wrong `target_scope` (`PUBLIC` instead of `OWNER`) | `test_atomic_whole_batch_refusal_matrix[wrong_target_scope]` | `(INVALID_INPUT, "invalid_target_scope")` | Refused; no state change |
| Wrong `source_repo_id` (`repo-y` for `repo-x` skills) | `test_atomic_whole_batch_refusal_matrix[wrong_source_repo]` | `(INVALID_INPUT, "source_repo_mismatch:skill-alpha")` | Refused; no state change |
| Mixed-repo batch (`alpha` from `repo-x`, `y_rec` from `repo-y`) | `test_atomic_whole_batch_refusal_matrix[mixed_repo_batch]` | `(INVALID_INPUT, "source_repo_mismatch:skill-y-only")` | Refused; no state change |
| Cross-owner item (`owner-mallory` item claiming `source_repo_id=repo-x`) | `test_atomic_whole_batch_refusal_matrix[wrong_owner_item]` | `(NOT_FOUND, "wrong_owner:skill-alien")` | Refused; no state change |
| Non-active revision (`status=PENDING_APPROVAL`) | `test_atomic_whole_batch_refusal_matrix[pending_approval_scripted_item]` | `(REVISION_CONFLICT, "skill_not_active:skill-script")` | Refused; no state change |
| Unactivated scripted resource (`status=ACTIVE` with `executable=True`) | `test_atomic_whole_batch_refusal_matrix[scripted_resource_unactivated]` | `(INVALID_INPUT, "unactivated_scripted_resource:skill-exec")` | Refused; no state change |
| Unsupported manifest `schema_version=99` | `test_atomic_whole_batch_refusal_matrix[unsupported_schema_version]` | `(UNSUPPORTED_VERSION, "unsupported_manifest_schema_version")` | Refused; no state change |

## 6. Variant Merge, Delivery Binding, Project-Content Sweep, and Parameterized §19 Thresholds

- **Wire Canonical Round-Trip & Signer Key Pinning:**
  - `test_approval_wire_roundtrip_across_batch_merge_and_default_switch`: verifies `ApprovalMessage.from_dict(msg.to_dict())` (which sorts `resource_digests` by `d.name`) commits cleanly on batch promotion, variant merge, and default switch; verifies reordered canonical-equivalent `ApprovalMessage` (`reversed(resource_digests)` with identical `canonical_bytes()`) succeeds cleanly; and verifies exact `resource_digests` key-set equality with collision-free synthetic prefixes (`item:{idx}:res:{res.name}`, `merged:res:{res.name}`, `candidate:res:{res.name}`) across ALL reserved subject keys (`manifest`, `item:0:skill_ref`, `item:1:skill_ref`, `merge_proposal`, `source_a_ref`, `source_b_ref`, `merged_skill`, `proposal`, `candidate_ref`, `current_default_ref`).
  - `test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops`: verifies `verify_enrolled_signer_signature` and `_expected_signer_key_digest` parse `SignerRecord.public_key`, enforce strict SK-vs-non-SK `ApprovalChannel` pairing, verify `SignerRecord.key_digest`, and verify the Ed25519 signature against the enrolled public key (zero private keys stored in `self.signers`) across batch promotion, variant merge, and default switch.
- **Unpinned Source Repo, `promotion_queue` Reuse Updates & Deterministic Ranking (`test_unpinned_source_repo_receives_owner_default_switch_and_owner_head_updates`, `test_promotion_queue_orders_by_reuse_count_before_insertion_and_skill_id`, `test_promotion_queue_tracks_verified_project_read_acks_via_record_usage`):**
  - Verifies `commit_batch_promotion` clears stale `project_heads` so unpinned `repo-x` receives subsequent `owner_defaults` switches and `owner_heads` advances, while pinned `grp-alpha` stays exact on `alpha_v1`.
  - Proves `record_usage` increments `reuse_read_ack_count` 1-to-1 strictly on verified in-repo successful `SkillScope.PROJECT` head `ReadAck`s (blocking `has_read_ack=False` even when `read_ack_id="ack-noop-ignored"` is provided, `task_succeeded=False`, wrong principal, duplicate `served_receipt_id` / `read_ack_id`, cross-repo, explicit `read_mode`, and superseded non-head reads after verifying a pre-supersession `low_v1` ack increments `reuse_read_ack_count` to `1` prior to `low_v2`, while isolating `OWNER` scope from `PROJECT` queues) and `promotion_queue` orders highest `reuse_read_ack_count` ahead of insertion and lexical `skill_id` order (`skill-zeta-high` outranking `skill-alpha-low`) with deterministic tie-breakers (`skill_id`, `revision_epoch`, `revision`).
- **Variant Merge Authority, Pre-Checks & Target Collision Protection:**
  - `test_variant_merge_proposal_diffs_union_lineage_and_separation_from_batch_promotion`: requires operator CLI `principal`, diffs against **both** `var-a` and `var-b`, binds full source refs + `merged_ref_digest` + `closure_resource_digests`, and inherits `var_a.lineage | var_b.lineage` (including `provider_egress=False` taint from `repo-y`, §20 case 97).
  - `test_variant_merge_refuses_existing_variant_or_skill_id_and_racing_proposals`: `propose_variant_merge` refuses colliding `new_variant_id` across `var-a` (`owner_default`), `var-b`, `var-c`, `var-proj`, and `new_skill_id`; concurrent pending proposals targeting `var-race` commit the first and refuse the second (`merge_target_variant_already_exists`).
  - `test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined` (10 parameterized cases): enforces operator CLI authority and `OWNER`/`ACTIVE`/head/non-quarantined/non-restricted-lineage eligibility *as well as* merged-output quarantine checks (`merged_resources`, `merged_ref_digest`) via shared `_check_merged_output_quarantined` *before* computing diffs or storing `merge_proposals`.
  - `test_approve_variant_merge_refuses_stale_quarantined_or_unsigned` (16 parameterized cases): checks live `owner_heads`, closure/bytes integrity (`merged_closure_mismatch`), live `executable`/`command_reference` on `merged_resources`, quarantine on newly added merged resource digest and `merged_ref_digest`, source quarantine, post-proposal live `project-content` identifier failures in `examples.md`, single-use `pending_review`, signature/signer, server nonce/binding, `exact_expiry_instant`, `risk_policy_version`, and `subject_revision`.
- **Quarantine, Revocation (§8.7:805, §20 Case 86), Multi-Skill Delivery Binding (§20 Case 99) & Precedence (`test_quarantine_blocks_across_all_scopes_and_pins`, `test_skill_revocation_redacts_across_all_scopes_pins_and_flows`, `test_delivery_no_longer_eligible_after_pin_change_and_explicit_read`, `test_create_delivery_refuses_unnominated_cross_repo_superseded_or_dormant_refs`):**
  - Quarantining component digests or `SkillRef.digest`, restricting lineage evidence/digests (`_has_restricted_lineage` pinning evidence identity `(owner_id, repo_id, kind, digest)` + non-quarantined digest, tested including rebound `evidences[ev_id]` checks via `test_restricted_lineage_blocks_reads_deliveries_search_and_queue`), as well as calling `revoke_skill(skill_ref)` (which records both `revoked_skill_refs` and `revoked_skill_digests`), redact explicit and pre-existing `delivery_id` reads (`status="redacted"`, `resources={}`, `served_receipt_id=None`, taking precedence over `no_longer_eligible` when separate same-group `repo-z-pin` (`grp-beta` pinned to `alt_b`) shifts its pin away from `beta_v1`), remove revoked/quarantined/restricted-lineage skills from `prepare_task` (both pinned `alpha_v1` / pinned dormant `dorm_rec` and directly unpinned `OWNER` default `beta_v1` / `owner_rec` returning `[]` without fallback), `search_knowledge`, and `promotion_queue`, enforce revocation by digest across same-digest siblings with different `revision`, `revision_epoch`, or `skill_id`, and block batch promotion (`skill_revoked:{sid}` / `lineage_restricted:{sid}`), `propose_variant_merge`, `approve_variant_merge`, `evaluate_default_switch`, and `apply_default_switch` (`QUARANTINED`), while leaving unrevoked control skills untouched.
  - `create_delivery` enforces §8.8 `prepare_task` nomination: non-empty `skill_refs`, repo-visible (`NOT_FOUND` on cross-repo private `PROJECT` refs), and legitimately nominated (`skill_ref_not_nominated` for non-default `OWNER` variants, superseded revisions, overridden pinned groups, or unpinned `DORMANT` variants).
  - Delivery retries (`get_artifact(..., delivery_id=...)`) enforce omitted `skill_ref=None` -> `(INVALID_INPUT, "missing_skill_ref")`, multi-skill Delivery isolation (`(A, B)` and reversed `(B, A)` serving strictly the requested `B` or `A` resource bytes and binding each distinct `ServedReceiptRecord` (`multi_b`, `rev_b`, `rev_a`) strictly to `(delivery_id, requested skill_ref, read_mode="delivery")` while third unnominated ref `C` raises `NOT_FOUND`), quarantine/revocation precedence (`redacted`), and live `_candidate_for_group(..., include_dormant_pinned=True)` eligibility (`no_longer_eligible` when pin moved, superseded by newer head, or unpinned variant swept `DORMANT`), plus `(principal_id, repo_id, task_id, nominated SkillRef)` bindings (`NOT_FOUND` on mismatch).
- **Full §8.7 Project-Content Gate Sweep:**
  - `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources` (`229` parameterized snippets inside `checklist.md` & `examples.md`, asserting `assert_promotion_state_unchanged`) + `test_project_content_gate_allows_clean_relative_paths` (including clean ASCII close-tag whitespace boundaries `See </span\r> here.` and `See </span\x0c> here.` plus `_iter_inline_blocks` non-ASCII Type 1 close preservation) + parametrized `test_project_content_gate_allows_markdown_and_html_clean_blocks` (`17` structural/HTML clean cases across `3` gates (`batch`, `merge`, `default_switch`) = `51` nodes running `_run_clean_content_through_gate` before `check_project_content`: `blockquote_depth_change`, `blockquote_nested_list`, `fence_info_isolated`, `indented_list_siblings`, `setext_headings`, `inline_html_zero_space` including `docs<em>/runbook.md</em>`, `html_quoted_gt_and_void_tags` including `<a title="> <b>">` nesting & all 14 HTML5 void tags, `linear_scale_3000_tags`, `comment_and_attr_clean_wrappers`, `angle_gt_and_quote_clean` including `See docs/runbook.md>`, `alt="x="`, `<a title="example <b attr=">docs</a>`, `<a title='example <b attr='>docs</a>`, `<a title="example <b attr=" alt="x=">docs</a>`, `Click <a title="example <b attr=">see "docs"</a>`, & `<a title="x <img title=">" src=docs/rel/>...`, `nested_inline_html_and_list_fence_clean` covering `docs<em><strong>/runbook.md</strong></em>`, `docs<span><em><strong>/runbook.md</strong></em></span>`, `**docs<em><strong>/runbook.md</strong></em>**`, `docs<b></b>/runbook.md`, `docs/<br/>runbook.md`, `<em>docs</em><br/><em>sub/runbook.md</em>`, list/blockquote indented fences, & `# Check **/file.md`, `list_fence_dedent_continuation_and_nested_void_clean` covering indented list continuation fences (`- item\n    \`\`\`...\n    docs/**`), unclosed list fences dedenting onto headings/paragraphs (`- \`\`\`\n  code\n# **/file.md\ndocs/**`), blockquote-prefixed equivalents, and nested void/block/self-closing relative paths (`docs<em><br/>rel/path</em>`, `docs<em><div>rel/path</div></em>`, `docs<em><span/>rel/path</em>`), `container_exit_and_tab_stop_clean` covering CommonMark-compliant container exit on nested list+blockquote fences (`- > \`\`\`...`, `- item\n  > \`\`\`...`, `1. > \`\`\`...`, `> - > \`\`\`...`, `> - \`\`\`...`, `  - > ~~~\n  > code...`), genuine post-blank/outer `>= 4`-column tab-expanded indented code blocks (`- item\n\n  \t\t\`\`\`...`, `\t\`\`\`...`, ` \t\`\`\`...`, `  \t\`\`\`...`, `   \t\`\`\`...`, `> \t\t\`\`\`...`, `-\t\t\`\`\`...`, `1.\t\t\`\`\`...`), active-paragraph `>= 4`-column continuations (`- item\n  \t\t\`\`\`...`, `- item\n \t\t\`\`\`...`, `1. item\n\t\t\`\`\`...`, `- item\n    \t\`\`\`...`), and valid tab-aligned `<= 3`-column fences/Setexts (`> \t\`\`\`...`, `- item\n\t\`\`\`...`, `1. item\n \t\`\`\`...`, `- See ...\n  \t---`, `> See ...\n> \t---`), `lazy_hr_matched_setext_and_empty_list_clean` covering lazy thematic breaks (`---`, `***`, `___`), matched Setext underlines including post-lazy `> See **/file.md\nlazy line\n> ===`, empty list items opened immediately before fences (`-\n    \`\`\`...`, `1.\n     \`\`\`...`), non-empty & `# h1`-promoted list items staying open across blank lines, and nested `- -\n\n    \`\`\`...` closing only the inner empty item, `ordered_and_empty_list_sibling_exit_clean` covering `21` CommonMark §5.3 outer-container close splits for non-`1.` ordered & empty bullet/ordered markers across lists and blockquotes, `html_block_type1_type6_relative_clean` covering `12` relative Type 1/6 HTML block tags, and `html_block_interrupts_paragraph_clean` covering CommonMark §4.6 Type 1–6 paragraph interruptions, blank-line boundaries, multiline & `\u2028` Type 6 preservation, `\r\r`/`\r\n` ASCII line endings, container exits, and valid ASCII-whitespace closing tags `</span >`, `</span\t>`, `</span\n>`, `</span\x0c>`) + `test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs` (`24` `O(N)` scaling checks asserting `elapsed < 0.25s`: `hr_nonmatching`, `dash_nonmatching`, `html_unclosed_nonmatching`, `html_unclosed_with_later_tag`, `angle_repeated_unclosed`, `hr_matching`, `html_matching`, `inline_3000_tags`, `comment_unclosed_with_gt`, `comment_early_close_then_unclosed`, `comment_closed_at_end`, `angle_numeric_unclosed_with_gt`, `html_attr_unclosed_with_gt`, `html_unclosed_quote_cross_tag`, `html_2000_quoted_attrs`, `list_quote_prefix_stress`, `repeated_empty_inline_tags_stress`, `nested_list_depth2000_continuation_stress`, `nested_list_depth2000_blank_lines_stress`, `nested_list_depth2000_fence_stress`, `nested_list_depth1000_tab_quote_stress`, `html_block_type1_unclosed_stress`, `html_block_type2_repeated_stress`, `html_block_depth2000_nested_list_stress`) + `test_project_content_gate_linear_scaling_ratio_on_large_html_inputs` (`8` large scaling-ratio assertions with `expected: bool` comparing `n_small=2000` vs `n_large=20000` HTML/closing-tag inputs and `n_small=300` vs `n_large=5000` `nested_list_depth_continuation_scaling` via `_has_abs_posix_path`: `comment_unclosed_with_gt`, `comment_early_close_then_unclosed`, `angle_numeric_unclosed_with_gt`, `html_attr_unclosed_with_gt`, `nested_list_depth_continuation_scaling`, `close_tag_unclosed_with_gt` (`expected=True`), `close_tag_nbsp_unclosed_with_gt` (`expected=True`), `close_tag_whitespace_unclosed_with_gt` (`expected=False`)) + parametrized `test_approve_merge_and_default_switch_block_numeric_and_backtick_paths` (`53` independent cases across `approve_merge` and `apply_default_switch` = `106` isolated nodes covering `8` individual numeric/backtick/tilde/emphasis/Unicode cases `backtick_root`, `backtick_dotted_numeric`, `bold_multi_trailing`, `italic_dotted_numeric`, `strike_tilde`, `angle_multi_trailing`, `tilde_seg_path`, `backtick_unicode` plus Markdown emphasis/combined/nested/heading/blockquote/lazy-blockquote/fence/fence-literal-gt/list-fence/tab-setext-paragraph/tab-atx-paragraph/list-quote-4sp-fence/lazy-quote-setext/lazy-list-setext/empty-list-blank-fence/nested-empty-list-blank-fence/same-list-ord-interrupt/same-quote-empty-star-interrupt/Unicode ordered-list non-ASCII digit/Unicode line-separator `\u2028`/long-`s` `<ſcript>`/Type-7 non-interrupt `span`/malformed closing tags `</span/>` & `</span x=1>`/mixed-nested-inline, HTML Type 1/6 block/comment/attribute/angle/quoted-`>`/unclosed-quote-tag/unquoted-`>`/boundary/nested-void/close-block tags `menu`/`summary`/`script`, and `200`-deep bold `/builds/cache/`) + `test_project_content_gate_rejects_forbidden_resource_filenames` (`repo-x.md`, `mac-x.md`, `chk-late-fn.md` across batch, merge, default switch) + `test_default_switch_rejects_accompanying_resource_forbidden_identifier` cover `mac-x`, `p-x-claude`, `store-sp4-4-fixture`, `chk-x-1`, single-component `/build-cache`, numeric `/2026`, dotted numeric `/2026.1`, backticked `` `/build-cache` `` / `` `/2026` `` / `` `/2026.1` `` / `` `/données` `` / `` `/team/données/` `` / `` `/builds/cache/` ``, Markdown emphasis, combined, nested, & block delimiters `**/build-cache**` / `**/builds/cache/**` / `***/builds/cache/***` / `___/builds/cache/___` / `_**/builds/cache/**_` / `**_/builds/cache/_**` / `__/builds/cache/__` / `**/builds/cache/ (see **the runbook**) first**` / `*/builds/cache/ (see *the runbook*) first*` / `_**/builds/cache/ (see **the runbook**) first**_` / `# **/builds/cache/**` / `- **/builds/cache/**` / `- a\n    - **/builds/cache/**` / continuation list `- item\n  **/builds/cache/**` / soft-wrap `**see\n/builds/cache/**` / same-depth & lazy blockquotes `> **Read\n> /builds/cache/**`, `> > **Read\n> > /builds/cache/**`, `> **Read\n/builds/cache/**`, `> > **Read\n> /builds/cache/**`, `> > **Read\n/builds/cache/**` / lazy Setext underlines `\n> **Read\n===`, `\n> **Read\n=`, `\n> **Read\n--`, `\n> **Read\n   ===`, `\n> **Read\n --`, `\n> **Read\n--   `, `- **Read\n===`, `- **Read\n--`, `\n> - **Read\n> ===`, `\n> > **Read\n> --` / empty list items closed on subsequent blank line (`\n-\n\n    \`\`\`...`, `\n-\n\n    **Read\n    ===...`, `\n-\n\n    **Read\n    # clean...`, `\n1.\n\n    \`\`\`...`, `\n> -\n> \n>     \`\`\`...`, `\n-\n    \n    \`\`\`...`, `\n- -\n\n      \`\`\`...`, `\n- item\n\n  -\n\n      \`\`\`...`, `\n- \n  -\n\n      \`\`\`...`) / tab-expanded Setext/ATX/fence/container & non-1./empty list/Unicode-digit/Unicode line-sep/long-`s`/Type-7 non-interrupt paragraphs (`\n**Read\n\t---\n/builds/cache/**`, `\n**Read\n\t===\n/builds/cache/**`, `\n**Read\n \t---\n/builds/cache/**`, `\n**Read\n  \t---\n/builds/cache/**`, `\n**Read\n   \t***\n/builds/cache/**`, `\n**Read\n \t# clean\n/builds/cache/**`, `\n**Read\n  \t# clean\n/builds/cache/**`, `\n**Read\n\t\`\`\`\n/builds/cache/**`, `\n\t**Read\n\t/builds/cache/**`, `> **Read\n> \t\t---\n> /builds/cache/**`, `- **Read\n  \t\t---\n  /builds/cache/**`, `- > **Read\n  > \t\t---\n  > /builds/cache/**`, `- item\n  \t**Read\n  \t/builds/cache/**`, `\n**Read\n2. /builds/cache/**`, `\n**Read\n*   \n/builds/cache/**`, `\n> **Read\n> 2. /builds/cache/**`, `\n- **Read\n  2. /builds/cache/**`, `\n1. **Read\n   2. /builds/cache/**`, `\n**Read\n*\n/builds/cache/**`, `\n- **Read\n  *\n  /builds/cache/**`, `- **Read\n٢. /builds/cache/**`, `- **Read\n٢) /builds/cache/**`, `- **Read\n２. /builds/cache/**`, `- **Read\n1٢. /builds/cache/**`, `> **Read\n٢. /builds/cache/**`, `\n**Read\n٢. /builds/cache/**`, `\n٢. item\n\n    \`\`\`...`, `\nSee **Read\n\u2028\n/builds/cache/**`, `\nSee **Read\n\u2029\n/builds/cache/**`, `\nSee **Read\n\x0b\n/builds/cache/**`, `\nSee **Read\n\x0c\n/builds/cache/**`, `\nSee **Read\n\x85\n/builds/cache/**`, `\n<div>\n\u2028\nSee **Read\n\u2028\n/builds/cache/**\n</div>`, `\nSee **Read\n<ſcript>\n/builds/cache/**`, `\nSee **Read\n<ſection>\n/builds/cache/**`, `\nSee **Read\n<span>\n/builds/cache/**\n</span>`, `\nSee **Read\n</script>\n/builds/cache/**`, `\nSee **Read\n<br>\n/builds/cache/**`, `\nSee **Read\n<hgroup>\n/builds/cache/**`, `\nSee **Read\n<!doctype html>\n/builds/cache/**`, `\nSee **Read\n\t<div>\n/builds/cache/**`) / multi-line, literal-`>`, & list/blockquote fenced code blocks ```` ```\n**Read\n/builds/cache/**\n``` ````, `~~~\n**Read\n/builds/cache/**\n~~~`, ```` ```\n**Read\n# h1\n---\n- item\n/builds/cache/**\n``` ````, ```` ```\n**Read\n> ```\n/builds/cache/**\n``` ````, `~~~\n**Read\n> ~~~\n/builds/cache/**\n~~~`, ```` > ```\n> **Read\n> > ```\n> /builds/cache/**\n> ``` ````, `- ```text /builds/cache/\n  rel\n  ``` `, `1. ~~~bash /builds/cache/\n   rel\n   ~~~`, `- ```\n  **Read\n  - bullet\n  /builds/cache/**\n  ``` `, `1. ~~~\n   **Read\n   ---\n   /builds/cache/**\n   ~~~`, `> - ```\n>   **Read\n>   # heading\n>   /builds/cache/**\n>   ``` `, `  - > ~~~\n    > **Read\n    > - item\n    > /builds/cache/**\n    > ~~~` / top-level fence info strings ```` ```text /builds/cache/\nx\n``` ````, `~~~bash /builds/cache/\nx\n~~~`, ```` ```text **/builds/cache/**\nx\n``` ```` / Setext headings `See **/builds/cache/**\n===\nnext` & `See **/builds/cache/**\n---\nnext` / `**label: /build-cache**` / `*/2026.1*` / `*/builds/cache/*` / `~~/données~~` / `~~/builds/cache/~~` / `~~/~~cache/file.md~~` / `300`-deep bold `/builds/cache/`, tilde segments `/~~cache/file.md`, CommonMark Type 1 & Type 6 HTML block tags (`28` cases across `<menu>`, `<summary>`, `<caption>`, `<script>`, `<style>`, `<textarea>`, `<iframe>`, `<title>`, `<option>`, `<optgroup>`, `<legend>`, `<head>`, `<body>`, `<html>`, `<colgroup>`, `<search>`, `<dir>`, `<center>`, `<frameset>`, `<noframes>`, `<menuitem>`, `<basefont>`, `<frame>`, `<menu/>`, nested `<em><menu>...</em>`, `<em><summary>clean</summary>/2026</em>`, plus `\n<script>\n**Read\n\n/2026**\n</script>`, `\nSee **/file.md\n<script>\n> **Read\n/builds/cache/**\n</script>`, `\nSee **/file.md\n<div>\n**/builds/cache/**\n</div>`, `\n> <!--\n> > **Read\n> /builds/cache/**\n> -->`), malformed closing tags (`See </span/> here.`, `See </DIV/> here.`, `See </script /> here.`, `See </span x=1> here.`, `See </span\u00a0> here.`, `See <span>a</span/> here.`, `See <span>a</span x=1> here.`, `See </span>/builds/cache/ here.`, `See </span >/2026 here.`), HTML/comment/attribute/unclosed-quote/unquoted-`>` markup & nested/void/block/self-closing `(note)` boundary combinations `</build-cache>` / `</builds/cache/>` / `<em>/builds/cache/</em>` / `<div><em>/builds/cache/</em></div>` / `<div><span><em>**/builds/cache/**</em></span></div>` / `<div><span><em><b>/builds/cache/</b></em></span></div>` / `<a href=/builds/cache/>docs</a>` / `<a href="/builds/cache/">docs</a>` / `<a href='/build-cache'>docs</a>` / `<a title=">" href=/builds/cache/>docs</a>` / `<a title='>' href='/build-cache'>docs</a>` / `<a title="<" href=/builds/cache/>docs</a>` / `<a title="</builds/cache/>">docs</a>` / `<a title="</etc>">docs</a>` / `<a title="**/builds/cache/**">docs</a>` / `<a title="<em>**/builds/cache/**</em>">docs</a>` / `<a title="x <b title=">" href=/builds/cache/>docs</a>` / `<a title="x> <b title=">" href=/builds/cache/>docs</a>` / `<a title='x <b title='>' href=/builds/cache/>docs</a>` / `<a title="x <b title = ">" href=/builds/cache/>docs</a>` / `<a title="x <b alt="clean" title=">" href=/builds/cache/>docs</a>` / `<a title="x <b title=">" href=/etc>docs</a>` / `<a title="x <b title=">" href="**/builds/cache/**">docs</a>` / `<a title="x <b title=">" href="</builds/cache/>">docs</a>` / `<a title="x <b title=">" href="<!--**/builds/cache/**-->">docs</a>` / `<input value=/etc/>docs` / `See href=/builds/cache/>docs` / `See href=/etc>docs` / `See =/etc> here.` / `Check **a**<b>/builds/cache/</b>` / `Check **a**<em><b>/builds/cache/</b></em>` / `<em>a</em><b>/builds/cache/</b>` / `<em>a</em><em><b>/builds/cache/</b></em>` / `docs<br><b>/builds/cache/</b>` / `docs<div><b>/builds/cache/</b></div>` / `docs<em><br>/builds/cache/</em>` / `docs<em> <b>/builds/cache/</b></em>` / `docs<span/><b>/builds/cache/</b>` / `docs<em><br/>/2026</em>(note)` / `docs<em><br/>/builds/cache/</em>(note)` / `docs<em><hr>/builds/cache/</em>(note)` / `docs<em><div/>/2026</em>(note)` / `docs<em><div>/2026</em>(note)` / `docs<em><span/>/2026</em>(note)` / `docs<em><div>clean</div>/2026</em>(note)` / `docs<em><!--note-->/2026</em>(note)` / `**/builds/cache/**<em>next</em>` / `<em>**/builds/cache/**</em>next` / `<em>docs</em>**/builds/cache/**` / `<em>/builds/cache/</em>(note)` / `<!--/builds/cache/-->` / `<!-- /builds/cache/ -->` / `<!--**/builds/cache/**-->` / `<!--<em>/builds/cache/</em>-->` / `<!--</builds/cache/>-->` / `<!--_/builds/cache/_-->` / `<!--~~/builds/cache/~~-->` / `<!--<em>**/builds/cache/**</em>-->` / `<!--**/etc/**-->` / `<!--\n> **Read\n/builds/cache/**\n-->` / depth-7 `<a><b><c><d><e><f><g>text</g></f></e></d></c></b></a>`, Unicode `/données`, `/team/données/file.md`, `/team/données/`, `/builds/cache/`, `/dự-án/notes`, and multi-segment paths (`/root/...`, `/data/...`, `/workspace/...`, `/app/...`).
- **Q25 Harness Skill Directory Pre-Approval Ban (`test_change_proposal_targeting_harness_skill_dir_rejected_pre_approval`):**
  - Positive twin (`checkout / "CLAUDE.md"`) succeeds (`1` pending proposal), while real `assert_not_skill_or_internal_target` and `ReviewApplyService.create_proposal` reject checkout-relative and home-relative harness skill paths with `ErrorCode.UNSAFE_PATH` and `0` files on disk.
- **Parameterized `default` Evidence Boundaries, Admission Freeze, Issuance Activity & Dormant Restore Guards (`pending_§19` defaults: `min_read_acks=5`, `min_distinct_repos=2` / `min_distinct_tasks_single_repo=3`, `require_non_inferior_success_rate=True`):**
  - `test_default_switch_threshold_boundary_read_ack_only` (`threshold_n in [5, 3]`, `offset in [-1, 0, 1]`): counts only deduplicated `mcp_delivery` events admitted at `record_usage` time from unique server-issued `ServedReceiptRecord` receipts (`read_mode="delivery"`, `status="ok"`, `issued_scope=OWNER`, `issued_status=ACTIVE`, `rec.status=ACTIVE`, non-quarantined/unrevoked) on exact head `SkillRef` with authenticated caller `principal`, globally unique `read_ack_id`, and non-empty `task_id` (candidate deliveries sent to pinned consumer repos `repo-cand-1` / `repo-cand-2` while `repo-x` stays pinned on `var-a` and `repo-y` remains genuinely unpinned until `apply_default_switch` switches it to `var-b`).
  - `test_pre_promotion_project_and_dormant_receipts_never_promote_or_requalify`, `test_dormant_time_usage_stays_unadmitted_and_revoked_ack_id_stays_blocked`, `test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project`, `test_record_usage_verifies_live_repo_ownership_and_prevents_stale_grant_replay_squat`, and `test_register_repo_failure_keeps_policies_grants_principals_and_checkouts_unchanged` prove `ServedReceiptRecord` preserves `issued_scope` & `issued_status`, `register_repo` validates `checkout_ids` atomically before updating store state (`repo_policies`, `grants`, `registered_principals`, `checkout_ids`) and prunes stale cross-owner grants on policy ownership updates, and `record_usage` / `_verify_receipt_binding` enforce live `repo_policies[repo_id].owner_id == principal.owner_id` alongside grants across all channels (`mcp_delivery`, `mcp_explicit`, `local_file`) while deduplicating authenticated recordings by `(owner_id, repo_id, principal_id, event_id)` and freezing `OWNER` delivery eligibility (`admitted_owner_delivery_indices`): unauthenticated calls (`principal=None`) and former-owner calls after policy transfer or `register_repo` transfer do not lock keys or squat retries across ownership reversion; cross-principal, cross-repo, and cross-owner same-ID submissions stay isolated without squatting; authenticated `DORMANT`-time, channel-switched (`mcp_explicit`/`local_file` <-> `mcp_delivery`), or superseded-`PROJECT` recordings lock their key cleanly (`test_usage_event_id_dedup_...` verifies behavioral dedup with zero private `recorded_usage_event_keys` inspection, while `test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` explicitly verifies both direct `recorded_usage_event_keys` snapshot mutation diff detection against `assert_promotion_state_unchanged` and behavioral `local_file` -> `mcp_delivery` replay lock immutability) so later retries never alter `admitted_owner_delivery_indices`, `dormancy_refreshed_receipts`, `consumed_project_ack_*`, `reuse_read_ack_count`, or `ignored_*_count` (with valid `PROJECT` altered-retry + positive fresh-`event_id` twin); pre-promotion `PROJECT` `ReadAck`s never qualify `OWNER` default switches; `DORMANT` pinned delivery receipts AND `OWNER/ACTIVE` receipts whose `record_usage` arrives while `DORMANT` never promote on `restore_dormant_variant`; and global `read_ack_id` deduplication prevents consumed ack IDs from transferring to another variant.
  - `test_delivery_served_receipt_refreshes_dormancy_on_issuance_and_explicit_receipt_isolation` proves every `status="ok"` `get_artifact` load records a `ServedReceiptRecord`, explicit loads record `read_mode="explicit"` (refused by `_verify_receipt_binding` for `record_usage` queue acks, default-switch counters, and dormancy whether `ACTIVE` or `DORMANT`), and active `OWNER` delivery `ServedReceipt` issuance immediately refreshes `variant_activity` to server `served_at` (preventing day-90 sweep from a day-89 keepalive with zero `record_usage` calls, then sweeping cleanly 90 days after day-89).
  - `test_delivery_read_issues_unique_receipt_one_to_one_and_blocks_retroactive_events` verifies distinct per-read server-issued `ServedReceiptRecord` minting even on the same `delivery_id`, unshadowed wrong-`task_id` rejection on a fresh unused receipt, non-regression when stale `rcpt_1` replays after newer `dlv_2` (`mid_t2`), and retroactive immunity prior to `get_artifact`.
  - `test_usage_authenticates_principal_and_uses_server_served_at_for_dormancy` verifies `record_usage` authenticates `SkillUsageEvent.principal_id` and caller `principal` (`wrong`, `None`, missing caller, or spoofed caller fail cleanly without consuming the receipt) and advances `variant_activity` strictly by server `rcpt.served_at` (rejecting backdated `observed_at < served_at` and ignoring forward-claimed `observed_at = t0 + 89d`).
  - `test_default_threshold_config_bounds_and_apply_enforces_live_store_policy` & `test_stricter_default_threshold_config_than_store_policy_succeeds_on_evaluate_and_apply` enforce strict positive integer bounds (`< 1` or `bool` -> `INVALID_INPUT`) on `DefaultThresholdConfig` / `DormantThresholdConfig`, unify `_is_threshold_config_compatible(proposed, live)` (`>= live`) across `evaluate_default_switch` & `apply_default_switch` so stricter valid configs (`6 >= 5`) evaluate and apply cleanly while weaker configs (`threshold_below_store_policy`) or tightened post-proposal store policies (`min_read_acks=7 > 6` -> `REVISION_CONFLICT`, `threshold_policy_changed`) fail cleanly.
  - `test_refused_and_synthetic_delivery_reads_never_count_or_refresh_dormancy` verifies refused Delivery reads (`no_longer_eligible`, `redacted`) return `served_receipt_id=None`, and refused/synthetic/unissued `delivery_id` usage events neither update `variant_activity`/`reuse_read_ack_count` in `record_usage` nor count during `evaluate_default_switch` (`ignored_served_only`).
  - `test_default_switch_proposal_derives_rates_from_signed_counts_and_handles_zero_samples` verifies `candidate_success_rate` and `default_success_rate` are derived `@property`s on `DefaultSwitchProposal` (impossible to store untrusted float rates out of sync with signed integer counts, returning `0.0` cleanly on `total_count == 0`).
  - `test_default_switch_rejects_low_diversity_duplicate_ack_cross_epoch_and_inferior_success` verifies reused `read_ack_id`, reused `served_receipt_id`, and whitespace/empty `task_id` (`u-empty-task`) deduplicate/reject cleanly.
  - `test_default_switch_isolates_acks_and_rates_to_exact_head_ref` verifies surviving `OWNER/ACTIVE` older revisions never donate `ReadAck`s or success-rate failures to `owner_head`, and `evaluate_default_switch` blocks scripted candidates.
  - `test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable` (20 parameterized cases): asserts exact `(ErrorCode, reason)`, `assert_promotion_state_unchanged`, and stable `repo-x` pin across stale state, resource/skill-digest quarantine, post-proposal `executable`/`command_reference` mutations, challenge-envelope failures, and live attested-count drift (`candidate_evidence_drifted_still_eligible`, `default_evidence_drifted_still_eligible`, `default_failure_only_drifted_still_eligible` -> `default_switch_evidence_drifted`) even while `live_eval.eligible` remains `True`.
- **Parameterized `dormant` Idle Boundaries, Multi-Revision Dormancy, Revocation/Quarantine Restore Guards & Refusal Nonce Preservation:**
  - `test_dormant_idle_threshold_and_restore_without_shifting_pins` (`idle_days_threshold in [90, 30]`, `offset in [-1, 0, 1]`), `test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant` (verifies `sweep_dormant_variants` and `restore_dormant_variant` transition **all** `SkillScope.OWNER` revisions `(v1..vN)` of `(o, g, v)`, stop serving pre-sweep Deliveries on unpinned `repo-y` for both head and older dormant revisions via `no_longer_eligible` while keeping pinned `repo-x` Deliveries working with `pinned_variant_dormant` warnings on `prepare_task`, allow historical explicit reads with `read_mode="explicit"` receipts, restore both revisions without shifting `repo-x` pin, and re-enable original pre-restore Delivery `dlv_y_rev2` on restored active head while keeping superseded `dlv_y_rev1` `no_longer_eligible`), `test_restore_dormant_variant_refuses_revoked_quarantined_or_restricted_lineage` (proves `restore_dormant_variant` validates `DORMANT` revisions only and raises `ErrorCode.QUARANTINED` without activating or returning bytes on revoked head, revoked older `DORMANT` revision, quarantined resource/skill digest, or revoked lineage evidence, while a clean `DORMANT` head restores cleanly alongside quarantined/revoked or restricted-lineage `REJECTED` historical siblings whose `status=REJECTED` remains untouched), `test_dormant_pin_isolated_from_active_default_and_unauthorized_restore_rejected`, `test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors`, and `test_refused_batch_merge_and_default_keep_nonce_unconsumed_for_retry`.

## 7. TDD RED, Gates & Self-Contained Behavioral Mutation Receipts

- **Historical Pre-Commit Baseline Note:** Commit `33f017f` contains 0 SP4-4 tests; initial TDD stub RED (`37 failed, 2 passed`) and pre-`bb1fa98` Round-5 interim overlay (`11 failed, 122 passed`) preceded helper signature stabilization (`_record_delivery_usage`, `PromotionStateSnapshot` fields) co-committed into `bb1fa98` and `0c8a330`. Every RED receipt below is deterministically reproducible directly from git history and temp copies (`python` scriptlet syntax works unchanged on Windows & POSIX):
- **Stage-2 Round-6 RED (reproducible `bb1fa98` fixture vs committed `0c8a330` tests):**
  - Reproducible command (`git show bb1fa98:tests/support/sp4_promotion_fixtures.py` + `git show 0c8a330:tests/integration/test_sp4_skill_promotion.py`):
    ```powershell
    @'
    from pathlib import Path
    import shutil, subprocess, tempfile
    ws = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        for d in ("src", "tests", "scripts"):
            shutil.copytree(ws / d, root / d)
        shutil.copy2(ws / "pyproject.toml", root / "pyproject.toml")
        for sha, rel in (("bb1fa98", "tests/support/sp4_promotion_fixtures.py"), ("0c8a330", "tests/integration/test_sp4_skill_promotion.py")):
            (root / rel).write_bytes(subprocess.check_output(["git", "show", f"{sha}:{rel}"], cwd=ws))
        raise SystemExit(subprocess.run([str(ws / ".venv/Scripts/pytest.exe"), "-q", "tests/integration/test_sp4_skill_promotion.py"], cwd=root).returncode)
    '@ | .venv\Scripts\python.exe -
    ```
  - Observed Result: **`55 failed, 86 passed in 9.34s`** (covering all Round-6 `F1`–`F6` & `M1`–`M4` regressions plus helper alignment checks; running `bb1fa98` fixture against Round-7 `HEAD` tests yielded `68 failed, 85 passed in 6.81s`).
- **Stage-2 Round-7 RED (reproducible `0c8a330` fixture vs committed `8631f5c` tests):**
  - Reproducible command (`git show 0c8a330:tests/support/sp4_promotion_fixtures.py` + `git show 8631f5c:tests/integration/test_sp4_skill_promotion.py`):
    ```powershell
    @'
    from pathlib import Path
    import shutil, subprocess, tempfile
    ws = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        for d in ("src", "tests", "scripts"):
            shutil.copytree(ws / d, root / d)
        shutil.copy2(ws / "pyproject.toml", root / "pyproject.toml")
        for sha, rel in (("0c8a330", "tests/support/sp4_promotion_fixtures.py"), ("8631f5c", "tests/integration/test_sp4_skill_promotion.py")):
            (root / rel).write_bytes(subprocess.check_output(["git", "show", f"{sha}:{rel}"], cwd=ws))
        raise SystemExit(subprocess.run([str(ws / ".venv/Scripts/pytest.exe"), "-q", "tests/integration/test_sp4_skill_promotion.py"], cwd=root).returncode)
    '@ | .venv\Scripts\python.exe -
    ```
  - Observed Result: **`16 failed, 137 passed in 3.75s`**, failing across `F1` (`test_pre_promotion_project_and_dormant_receipts_never_promote_or_requalify`), `F2` (`test_delivery_served_receipt_refreshes_dormancy_on_issuance_and_explicit_receipt_isolation` + `test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant` + `test_delivery_read_issues_unique_receipt_one_to_one_and_blocks_retroactive_events`), `F3` (`test_stricter_default_threshold_config_than_store_policy_succeeds_on_evaluate_and_apply`), `F4` (`test_skill_revocation_redacts_across_all_scopes_pins_and_flows` + `test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors`), `F5` (8 emphasis/angle-bracket POSIX cases in `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`), and `M2` (`test_delivery_no_longer_eligible_after_pin_change_and_explicit_read`).
- **Stage-2 Round-8 RED (100% reproducible temp-copy command against `8631f5c` fixture baseline & final tests):**
  - Reproducible command (`git show 8631f5c:tests/support/sp4_promotion_fixtures.py` into an isolated temp copy with current `src/`, `tests/`, `scripts/`, and `pyproject.toml`):
    ```powershell
    @'
    from pathlib import Path
    import shutil, subprocess, tempfile
    ws = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        for d in ("src", "tests", "scripts"):
            shutil.copytree(ws / d, root / d)
        shutil.copy2(ws / "pyproject.toml", root / "pyproject.toml")
        (root / "tests/support/sp4_promotion_fixtures.py").write_bytes(
            subprocess.check_output(["git", "show", "8631f5c:tests/support/sp4_promotion_fixtures.py"], cwd=ws)
        )
        raise SystemExit(subprocess.run([str(ws / ".venv/Scripts/pytest.exe"), "-q", "tests/integration/test_sp4_skill_promotion.py"], cwd=root).returncode)
    '@ | .venv\Scripts\python.exe -
    ```
  - Observed Result: **`8 failed, 151 passed in 1.75s`**, failing on exact pinned node IDs:
    1. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Cache /~~cache/file.md here.\n-absolute_path]` (`F4`: `Failed: DID NOT RAISE BrainError`)
    2. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Strike ~~/~~cache/file.md~~ here.\n-absolute_path]` (`F4`: `Failed: DID NOT RAISE BrainError`)
    3. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Tag <em>/builds/cache/</em> here.\n-absolute_path]` (`F4`: `Failed: DID NOT RAISE BrainError`)
    4. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_clean_relative_paths` (`F4`: `BrainError: invalid_input: project_content_rejected:examples.md:absolute_path` on `docs/**/file.md`)
    5. `tests/integration/test_sp4_skill_promotion.py::test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` (`F1`/`F2`: `AttributeError: 'FixturePromotionStore' object has no attribute 'revoked_skill_digests'`)
    6. `tests/integration/test_sp4_skill_promotion.py::test_skill_revocation_redacts_across_all_scopes_pins_and_flows` (`F2`: `AssertionError: assert 'ok' == 'redacted'` on same-digest sibling)
    7. `tests/integration/test_sp4_skill_promotion.py::test_dormant_time_usage_stays_unadmitted_and_revoked_ack_id_stays_blocked` (`F1`: `AssertionError: assert 1 == 0`)
    8. `tests/integration/test_sp4_skill_promotion.py::test_restore_dormant_variant_refuses_revoked_quarantined_or_restricted_lineage` (`F3`: `Failed: DID NOT RAISE BrainError`)
- **Stage-2 Round-9 RED (100% reproducible temp-copy command against `28feb7a` fixture baseline & final tests):**
  - Reproducible command (`git show 28feb7a:tests/support/sp4_promotion_fixtures.py` into an isolated temp copy with current `src/`, `tests/`, `scripts/`, and `pyproject.toml`):
    ```powershell
    @'
    from pathlib import Path
    import shutil, subprocess, tempfile
    ws = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        for d in ("src", "tests", "scripts"):
            shutil.copytree(ws / d, root / d)
        shutil.copy2(ws / "pyproject.toml", root / "pyproject.toml")
        (root / "tests/support/sp4_promotion_fixtures.py").write_bytes(
            subprocess.check_output(["git", "show", "28feb7a:tests/support/sp4_promotion_fixtures.py"], cwd=ws)
        )
        raise SystemExit(subprocess.run([str(ws / ".venv/Scripts/pytest.exe"), "-q", "tests/integration/test_sp4_skill_promotion.py"], cwd=root).returncode)
    '@ | .venv\Scripts\python.exe -
    ```
  - Observed Result: **`11 failed, 154 passed in 3.29s`**, failing on exact pinned node IDs:
    1. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger ***/builds/cache/*** here.\n-absolute_path]` (`F4`: `Failed: DID NOT RAISE BrainError`)
    2. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger _**/builds/cache/**_ here.\n-absolute_path]` (`F4`: `Failed: DID NOT RAISE BrainError`)
    3. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger **_/builds/cache/_** here.\n-absolute_path]` (`F4`: `Failed: DID NOT RAISE BrainError`)
    4. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger __/builds/cache/__ here.\n-absolute_path]` (`F4`: `Failed: DID NOT RAISE BrainError`)
    5. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_clean_relative_paths` (`F4`: `BrainError: invalid_input: project_content_rejected:examples.md:absolute_path` on `Check **/file.md and **the runbook** first`)
    6. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths` (`F4`: `Failed: DID NOT RAISE BrainError` on isolated `***/builds/cache/***`)
    7. `tests/integration/test_sp4_skill_promotion.py::test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` (`F1`: `AttributeError: 'FixturePromotionStore' object has no attribute 'recorded_usage_event_ids'`)
    8. `tests/integration/test_sp4_skill_promotion.py::test_dormant_time_usage_stays_unadmitted_and_revoked_ack_id_stays_blocked` (`F1`: `AssertionError: assert {2, 4} == frozenset()` on `DORMANT` event_id replay)
    9. `tests/integration/test_sp4_skill_promotion.py::test_restore_dormant_variant_refuses_revoked_quarantined_or_restricted_lineage` (`F3`: `BrainError: quarantined: skill_revoked_or_quarantined` on clean head with quarantined `REJECTED` sibling)
    10. `tests/integration/test_sp4_skill_promotion.py::test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project` (`F1`: `AttributeError: 'FixturePromotionStore' object has no attribute 'recorded_usage_event_ids'`)
    11. `tests/integration/test_sp4_skill_promotion.py::test_restricted_lineage_blocks_reads_deliveries_search_and_queue` (`F2`: `AssertionError: assert 'ok' == 'redacted'`)
- **Stage-2 Round-10 RED (100% reproducible behavioral RED — zero `AttributeError`s — `9ff7e24` fixture vs current `HEAD` tests):**
  - Reproducible command (`git show 9ff7e24:tests/support/sp4_promotion_fixtures.py` into an isolated temp copy with current `src/`, `tests/`, `scripts/`, and `pyproject.toml`):
    ```powershell
    @'
    from pathlib import Path
    import shutil, subprocess, tempfile
    ws = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        for d in ("src", "tests", "scripts"):
            shutil.copytree(ws / d, root / d)
        shutil.copy2(ws / "pyproject.toml", root / "pyproject.toml")
        (root / "tests/support/sp4_promotion_fixtures.py").write_bytes(
            subprocess.check_output(["git", "show", "9ff7e24:tests/support/sp4_promotion_fixtures.py"], cwd=ws)
        )
        raise SystemExit(subprocess.run([str(ws / ".venv/Scripts/pytest.exe"), "-q", "tests/integration/test_sp4_skill_promotion.py"], cwd=root).returncode)
    '@ | .venv\Scripts\python.exe -
    ```
  - Observed Result: against the `311`-test Round-14 suite, `58–59 failed, 252–253 passed` (`has_AttributeError: False`); against the current `546`-test `HEAD` suite, **`198 failed, 348 passed in 91.05s`** (`196` behavioral assertions + `2` historical `AttributeError`s on `recorded_usage_event_keys` from `#176` `Imp #4` and `_iter_inline_blocks` from `#257`; `has_ImportError: False`; previously `195 failed, 348 passed` at `6c6e58e`, `179 failed, 339 passed` at `595f984`, `156 failed, 331 passed` at `8e077c3`, `144 failed, 289 passed` at `39dcfc4`, `117 failed, 286 passed` at `c923322`, and `96 failed, 283 passed` at `dc52eea`; all `58` Round-14 pinned failure nodes below remain in the observed failures alongside the Round-15/`#176`, Round-16/`#184`, Round-17/`#201`, Round-18/`#212`, Round-19/`#238`, Round-20/`#245`, Round-21/`#257`, and Round-22/`#263` cases):
    1. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger ___/builds/cache/___ here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    2. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Nested **/builds/cache/ (see **the runbook**) first** here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    3. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Nested */builds/cache/ (see *the runbook*) first* here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    4. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Nested _**/builds/cache/ (see **the runbook**) first**_ here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    5. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[**see\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    6. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    7. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\n> > /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    8. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    9. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    10. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    11. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title=">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    12. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[**/builds/cache/**<em>next</em>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    13. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<em>docs</em>**/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    14. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--/builds/cache/-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    15. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a><b><c><d><e><f><g>text</g></f></e></d></c></b></a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    16. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/builds/cache/**-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    17. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--_/builds/cache/_-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    18. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--~~/builds/cache/~~-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    19. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/etc/**-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    20. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--\n> **Read\n/builds/cache/**\n-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    21. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    22. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x> <b title=">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    23. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title='x <b title='>' href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    24. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title = ">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    25. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b alt="clean" title=">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    26. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href=/etc>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    27. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See href=/builds/cache/>docs\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    28. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See href=/etc>docs\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    29. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See =/etc> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    30. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-batch]`
    31. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-merge]`
    32. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-default_switch]`
    33. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs[html_attr_unclosed_with_gt]` (`~0.46s >= 0.25s`)
    34. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs[html_unclosed_quote_cross_tag]` (`~0.42s >= 0.25s`)
    35. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[html_attr_unclosed_with_gt]` (`29.37s >= 0.70s`)
    36. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_triple_under-Danger ___/builds/cache/___ here.\n-approve_merge]`
    37. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_triple_under-Danger ___/builds/cache/___ here.\n-apply_default_switch]`
    38. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_nested_bold-Nested **/builds/cache/ (see **the runbook**) first** here.\n-approve_merge]`
    39. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_nested_bold-Nested **/builds/cache/ (see **the runbook**) first** here.\n-apply_default_switch]`
    40. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_blockquote_same_depth-> **Read\n> /builds/cache/**\n-approve_merge]`
    41. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_blockquote_same_depth-> **Read\n> /builds/cache/**\n-apply_default_switch]`
    42. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_blockquote_lazy-> **Read\n/builds/cache/**\n-approve_merge]`
    43. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_blockquote_lazy-> **Read\n/builds/cache/**\n-apply_default_switch]`
    44. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_attr_quoted_gt-<a title=">" href=/builds/cache/>docs</a>\n-approve_merge]`
    45. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_attr_quoted_gt-<a title=">" href=/builds/cache/>docs</a>\n-apply_default_switch]`
    46. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_bold_before_em-**/builds/cache/**<em>next</em>\n-approve_merge]`
    47. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_bold_before_em-**/builds/cache/**<em>next</em>\n-apply_default_switch]`
    48. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_comment_md-<!--**/builds/cache/**-->\n-approve_merge]`
    49. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_comment_md-<!--**/builds/cache/**-->\n-apply_default_switch]`
    50. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unclosed_quote_tag-<a title="x <b title=">" href=/builds/cache/>docs</a>\n-approve_merge]`
    51. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unclosed_quote_tag-<a title="x <b title=">" href=/builds/cache/>docs</a>\n-apply_default_switch]`
    52. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unquoted_gt-See href=/builds/cache/>docs\n-approve_merge]`
    53. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unquoted_gt-See href=/builds/cache/>docs\n-apply_default_switch]`
    54. `tests/integration/test_sp4_skill_promotion.py::test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` (`AssertionError: usage_events changed unexpectedly`)
    55. `tests/integration/test_sp4_skill_promotion.py::test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project` (`AssertionError` on `admitted_owner_delivery_indices` / cross-channel dedup)
    56. `tests/integration/test_sp4_skill_promotion.py::test_restricted_lineage_blocks_reads_deliveries_search_and_queue` (`AssertionError` on `+ ok` instead of `redacted` for mismatched lineage evidence digest/scope)
    57. `tests/integration/test_sp4_skill_promotion.py::test_record_usage_verifies_live_repo_ownership_and_prevents_stale_grant_replay_squat` (`AssertionError` on `valid_read_ack_count == 1`)
    58. `tests/integration/test_sp4_skill_promotion.py::test_register_repo_failure_keeps_policies_grants_principals_and_checkouts_unchanged` (`AssertionError: repo_policies changed unexpectedly`)
- **Stage-2 Round-11 RED (100% reproducible behavioral RED — zero `AttributeError`s — `be9cf5d` fixture vs current `HEAD` tests):**
  - Reproducible command (`git show be9cf5d:tests/support/sp4_promotion_fixtures.py` into an isolated temp copy with current `src/`, `tests/`, `scripts/`, and `pyproject.toml`):
    ```powershell
    @'
    from pathlib import Path
    import shutil, subprocess, tempfile
    ws = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        for d in ("src", "tests", "scripts"):
            shutil.copytree(ws / d, root / d)
        shutil.copy2(ws / "pyproject.toml", root / "pyproject.toml")
        (root / "tests/support/sp4_promotion_fixtures.py").write_bytes(
            subprocess.check_output(["git", "show", "be9cf5d:tests/support/sp4_promotion_fixtures.py"], cwd=ws)
        )
        raise SystemExit(subprocess.run([str(ws / ".venv/Scripts/pytest.exe"), "-q", "tests/integration/test_sp4_skill_promotion.py"], cwd=root).returncode)
    '@ | .venv\Scripts\python.exe -
    ```
  - Observed Result: **`95 failed, 451 passed in 106.32s`** against current `546`-test `HEAD` suite (`has_AttributeError: False`, `has_ImportError: False`; previously `89 failed, 454 passed` at `6c6e58e`, `89 failed, 429 passed` at `595f984`, `86 failed, 401 passed` at `8e077c3`, `80 failed, 353 passed` at `39dcfc4`, `78 failed, 325 passed` at `c923322`, `74 failed, 305 passed` at `dc52eea`, `57 failed, 300 passed` at Round-15, and `52 failed, 259 passed` at Round-14; all `50` Round-14 pinned non-scaling failure nodes below preceded the Round-15/`#176`, Round-16/`#184`, Round-17/`#201`, Round-18/`#212`, Round-19/`#238`, Round-20/`#245`, Round-21/`#257`, and Round-22/`#263` expansions):
    1. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title=">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    2. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[**/builds/cache/**<em>next</em>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    3. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<em>docs</em>**/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    4. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--/builds/cache/-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    5. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a><b><c><d><e><f><g>text</g></f></e></d></c></b></a>\n-absolute_path]` (`Imp #3` / Lens 7: `Failed: DID NOT RAISE BrainError` — old `_depth >= 3` failed open)
    6. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/builds/cache/**-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    7. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--_/builds/cache/_-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    8. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--~~/builds/cache/~~-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    9. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/etc/**-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    10. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    11. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x> <b title=">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    12. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title='x <b title='>' href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    13. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title = ">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    14. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b alt="clean" title=">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    15. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href=/etc>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    16. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See href=/builds/cache/>docs\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    17. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See href=/etc>docs\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    18. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See =/etc> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    19. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_clean_relative_paths` (`Imp #2`: `BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    20. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_depth_change-batch]`
    21. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_depth_change-merge]`
    22. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_depth_change-default_switch]`
    23. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_nested_list-batch]`
    24. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_nested_list-merge]`
    25. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_nested_list-default_switch]`
    26. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[fence_info_isolated-batch]`
    27. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[fence_info_isolated-merge]`
    28. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[fence_info_isolated-default_switch]`
    29. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[indented_list_siblings-batch]`
    30. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[indented_list_siblings-merge]`
    31. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[indented_list_siblings-default_switch]`
    32. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[setext_headings-batch]`
    33. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[setext_headings-merge]`
    34. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[setext_headings-default_switch]`
    35. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-batch]`
    36. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-merge]`
    37. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-default_switch]`
    38. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs[html_attr_unclosed_with_gt]` (`~0.54s >= 0.25s`)
    39. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs[html_unclosed_quote_cross_tag]` (`~0.42s >= 0.25s`)
    40. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[html_attr_unclosed_with_gt]` (`30.12s >= 0.70s`)
    41. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_attr_quoted_gt-<a title=">" href=/builds/cache/>docs</a>\n-approve_merge]`
    42. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_attr_quoted_gt-<a title=">" href=/builds/cache/>docs</a>\n-apply_default_switch]`
    43. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_bold_before_em-**/builds/cache/**<em>next</em>\n-approve_merge]`
    44. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_bold_before_em-**/builds/cache/**<em>next</em>\n-apply_default_switch]`
    45. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_comment_md-<!--**/builds/cache/**-->\n-approve_merge]`
    46. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_comment_md-<!--**/builds/cache/**-->\n-apply_default_switch]`
    47. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unclosed_quote_tag-<a title="x <b title=">" href=/builds/cache/>docs</a>\n-approve_merge]`
    48. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unclosed_quote_tag-<a title="x <b title=">" href=/builds/cache/>docs</a>\n-apply_default_switch]`
    49. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unquoted_gt-See href=/builds/cache/>docs\n-approve_merge]`
    50. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unquoted_gt-See href=/builds/cache/>docs\n-apply_default_switch]`
    51. `tests/integration/test_sp4_skill_promotion.py::test_record_usage_verifies_live_repo_ownership_and_prevents_stale_grant_replay_squat` (`Imp #1`: `AssertionError` on `valid_read_ack_count == 1`)
    52. `tests/integration/test_sp4_skill_promotion.py::test_register_repo_failure_keeps_policies_grants_principals_and_checkouts_unchanged` (`AssertionError: repo_policies changed unexpectedly`)
- **Stage-2 Round-12 RED (100% reproducible behavioral RED — zero `AttributeError`s — `8cef9b6` fixture vs current `HEAD` tests):**
  - Reproducible command (`git show 8cef9b6:tests/support/sp4_promotion_fixtures.py` into an isolated temp copy with current `src/`, `tests/`, `scripts/`, and `pyproject.toml`):
    ```powershell
    @'
    from pathlib import Path
    import shutil, subprocess, tempfile
    ws = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        for d in ("src", "tests", "scripts"):
            shutil.copytree(ws / d, root / d)
        shutil.copy2(ws / "pyproject.toml", root / "pyproject.toml")
        (root / "tests/support/sp4_promotion_fixtures.py").write_bytes(
            subprocess.check_output(["git", "show", "8cef9b6:tests/support/sp4_promotion_fixtures.py"], cwd=ws)
        )
        raise SystemExit(subprocess.run([str(ws / ".venv/Scripts/pytest.exe"), "-q", "tests/integration/test_sp4_skill_promotion.py"], cwd=root).returncode)
    '@ | .venv\Scripts\python.exe -
    ```
  - Observed Result: **`137 failed, 409 passed in 114.25s`** against current `546`-test `HEAD` suite (`has_AttributeError: False`, `has_ImportError: False`; previously `134 failed, 409 passed` at `6c6e58e`, `126 failed, 392 passed` at `595f984`, `112 failed, 375 passed` at `8e077c3`, `102 failed, 331 passed` at `39dcfc4`, `96 failed, 307 passed` at `c923322`, `83 failed, 296 passed` at `dc52eea`, `73 failed, 284 passed` at Round-15, and `61 failed, 250 passed` at Round-14; all `60` Round-14 pinned non-scaling failure nodes below preceded the Round-15/`#176`, Round-16/`#184`, Round-17/`#201`, Round-18/`#212`, Round-19/`#238`, Round-20/`#245`, Round-21/`#257`, and Round-22/`#263` expansions):
    1. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    2. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\n> > /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    3. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    4. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    5. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title=">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    6. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="<" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    7. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--/builds/cache/-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    8. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/builds/cache/**-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    9. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--_/builds/cache/_-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    10. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--~~/builds/cache/~~-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    11. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/etc/**-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    12. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="</builds/cache/>">docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    13. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="</etc>">docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    14. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="**/builds/cache/**">docs</a>\n-absolute_path]` (`AssertionError: privacy_filter_redacted`)
    15. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="<em>**/builds/cache/**</em>">docs</a>\n-absolute_path]` (`AssertionError: privacy_filter_redacted`)
    16. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    17. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x> <b title=">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    18. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title='x <b title='>' href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    19. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title = ">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    20. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b alt="clean" title=">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    21. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href=/etc>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    22. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<input value=/etc/>docs\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    23. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See href=/builds/cache/>docs\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    24. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See href=/etc>docs\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    25. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See =/etc> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    26. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[indented_list_siblings-batch]`
    27. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[indented_list_siblings-merge]`
    28. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[indented_list_siblings-default_switch]`
    29. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[setext_headings-batch]`
    30. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[setext_headings-merge]`
    31. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[setext_headings-default_switch]`
    32. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-batch]`
    33. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-merge]`
    34. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-default_switch]`
    35. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[comment_and_attr_clean_wrappers-batch]`
    36. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[comment_and_attr_clean_wrappers-merge]`
    37. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[comment_and_attr_clean_wrappers-default_switch]`
    38. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[angle_gt_and_quote_clean-batch]`
    39. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[angle_gt_and_quote_clean-merge]`
    40. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[angle_gt_and_quote_clean-default_switch]`
    41. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs[html_attr_unclosed_with_gt]` (`~0.44s >= 0.25s`)
    42. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs[html_unclosed_quote_cross_tag]` (`~0.65s >= 0.25s`)
    43. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[comment_unclosed_with_gt]` (`1.45s >= 0.70s`)
    44. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[comment_early_close_then_unclosed]` (`0.94s >= 0.70s`)
    45. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[angle_numeric_unclosed_with_gt]` (`1.14s >= 0.70s`)
    46. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[html_attr_unclosed_with_gt]` (`30.26s >= 0.70s`)
    47. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_blockquote_same_depth-> **Read\n> /builds/cache/**\n-approve_merge]`
    48. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_blockquote_same_depth-> **Read\n> /builds/cache/**\n-apply_default_switch]`
    49. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_href_unquoted-<a href=/builds/cache/>docs</a>\n-approve_merge]`
    50. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_href_unquoted-<a href=/builds/cache/>docs</a>\n-apply_default_switch]`
    51. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_attr_quoted_gt-<a title=">" href=/builds/cache/>docs</a>\n-approve_merge]`
    52. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_attr_quoted_gt-<a title=">" href=/builds/cache/>docs</a>\n-apply_default_switch]`
    53. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_comment_md-<!--**/builds/cache/**-->\n-approve_merge]`
    54. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_comment_md-<!--**/builds/cache/**-->\n-apply_default_switch]`
    55. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_attr_angle-<a title="</builds/cache/>">docs</a>\n-approve_merge]`
    56. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_attr_angle-<a title="</builds/cache/>">docs</a>\n-apply_default_switch]`
    57. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unclosed_quote_tag-<a title="x <b title=">" href=/builds/cache/>docs</a>\n-approve_merge]`
    58. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unclosed_quote_tag-<a title="x <b title=">" href=/builds/cache/>docs</a>\n-apply_default_switch]`
    59. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unquoted_gt-See href=/builds/cache/>docs\n-approve_merge]`
    60. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unquoted_gt-See href=/builds/cache/>docs\n-apply_default_switch]`
    61. `tests/integration/test_sp4_skill_promotion.py::test_register_repo_failure_keeps_policies_grants_principals_and_checkouts_unchanged` (`AssertionError: repo_policies changed unexpectedly`)
- **Stage-2 Round-13 RED (100% reproducible behavioral RED — zero `AttributeError`s — `f966437` fixture vs current `HEAD` tests):**
  - Reproducible command (`git show f966437:tests/support/sp4_promotion_fixtures.py` into an isolated temp copy with current `src/`, `tests/`, `scripts/`, and `pyproject.toml`):
    ```powershell
    @'
    from pathlib import Path
    import shutil, subprocess, tempfile
    ws = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        for d in ("src", "tests", "scripts"):
            shutil.copytree(ws / d, root / d)
        shutil.copy2(ws / "pyproject.toml", root / "pyproject.toml")
        (root / "tests/support/sp4_promotion_fixtures.py").write_bytes(
            subprocess.check_output(["git", "show", "f966437:tests/support/sp4_promotion_fixtures.py"], cwd=ws)
        )
        raise SystemExit(subprocess.run([str(ws / ".venv/Scripts/pytest.exe"), "-q", "tests/integration/test_sp4_skill_promotion.py"], cwd=root).returncode)
    '@ | .venv\Scripts\python.exe -
    ```
  - Observed Result: **`144 failed, 402 passed in 45.23s`** against current `546`-test `HEAD` suite (`has_AttributeError: False`, `has_ImportError: False`; previously `141 failed, 402 passed` at `6c6e58e`, `131 failed, 387 passed` at `595f984`, `117 failed, 370 passed` at `8e077c3`, `106 failed, 327 passed` at `39dcfc4`, `90 failed, 313 passed` at `c923322`, `73 failed, 306 passed` at `dc52eea`, `57 failed, 300 passed` at Round-15, and `47–48 failed, 263–264 passed` at Round-14; all `47` non-scaling failure nodes below preceded the Round-15/`#176`, Round-16/`#184`, Round-17/`#201`, Round-18/`#212`, Round-19/`#238`, Round-20/`#245`, Round-21/`#257`, and Round-22/`#263` expansions):
    1. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\n/builds/cache/**\n-absolute_path]` (`Imp #1`: `Failed: DID NOT RAISE BrainError` — lazy blockquote continuation flushed before unprefixed line)
    2. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\n> /builds/cache/**\n-absolute_path]` (`Imp #1`: `Failed: DID NOT RAISE BrainError`)
    3. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\n/builds/cache/**\n-absolute_path]` (`Imp #1`: `Failed: DID NOT RAISE BrainError`)
    4. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```text /builds/cache/\nx\n```\n-absolute_path]` (`Imp #1`: `Failed: DID NOT RAISE BrainError` — fence info string discarded)
    5. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[~~~bash /builds/cache/\nx\n~~~\n-absolute_path]` (`Imp #1`: `Failed: DID NOT RAISE BrainError`)
    6. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```text **/builds/cache/**\nx\n```\n-absolute_path]` (`Imp #1`: `Failed: DID NOT RAISE BrainError`)
    7. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title=">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Imp #2`: `Failed: DID NOT RAISE BrainError` — quoted `>` truncated HTML header regex)
    8. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[**/builds/cache/**<em>next</em>\n-absolute_path]` (`Imp #3`: `Failed: DID NOT RAISE BrainError` — `<em>` deletion stripped `<` boundary before Markdown peeling)
    9. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<em>**/builds/cache/**</em>next\n-absolute_path]` (`Imp #3`: `Failed: DID NOT RAISE BrainError`)
    10. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<em>docs</em>**/builds/cache/**\n-absolute_path]` (`Imp #3`: `Failed: DID NOT RAISE BrainError`)
    11. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--/builds/cache/-->\n-absolute_path]` (`Imp #3`: `Failed: DID NOT RAISE BrainError` — unspaced HTML comment not inspected)
    12. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/builds/cache/**-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    13. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--_/builds/cache/_-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    14. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--~~/builds/cache/~~-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    15. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--<em>**/builds/cache/**</em>-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    16. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/etc/**-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    17. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--\n> **Read\n/builds/cache/**\n-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    18. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="**/builds/cache/**">docs</a>\n-absolute_path]` (`AssertionError: privacy_filter_redacted`)
    19. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x> <b title=">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    20. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See href=/builds/cache/>docs\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    21. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See href=/etc>docs\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    22. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See =/etc> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    23. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-batch]` (`Imp #3`: `docs<em>/runbook.md</em>` falsely rejected)
    24. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-merge]` (`Imp #3`)
    25. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-default_switch]` (`Imp #3`)
    26. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[html_quoted_gt_and_void_tags-batch]` (`Imp #2`)
    27. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[html_quoted_gt_and_void_tags-merge]` (`Imp #2`)
    28. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[html_quoted_gt_and_void_tags-default_switch]` (`Imp #2`)
    29. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[angle_gt_and_quote_clean-batch]`
    30. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[angle_gt_and_quote_clean-merge]`
    31. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[angle_gt_and_quote_clean-default_switch]`
    32. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs[hr_nonmatching]` (`Imp #4`: quadratic ReDoS elapsed `>= 0.25s`)
    33. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs[dash_nonmatching]` (`Imp #4`)
    34. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs[html_unclosed_nonmatching]` (`Imp #4`)
    35. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs[html_unclosed_with_later_tag]` (`Imp #4`)
    36. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_blockquote_lazy-> **Read\n/builds/cache/**\n-approve_merge]` (`Imp #1` & `Imp #5`)
    37. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_blockquote_lazy-> **Read\n/builds/cache/**\n-apply_default_switch]` (`Imp #1` & `Imp #5`)
    38. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_fence_info-```text /builds/cache/\nx\n```\n-approve_merge]` (`Imp #1` & `Imp #5`)
    39. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_fence_info-```text /builds/cache/\nx\n```\n-apply_default_switch]` (`Imp #1` & `Imp #5`)
    40. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_attr_quoted_gt-<a title=">" href=/builds/cache/>docs</a>\n-approve_merge]` (`Imp #2` & `Imp #5`)
    41. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_attr_quoted_gt-<a title=">" href=/builds/cache/>docs</a>\n-apply_default_switch]` (`Imp #2` & `Imp #5`)
    42. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_bold_before_em-**/builds/cache/**<em>next</em>\n-approve_merge]` (`Imp #3` & `Imp #5`)
    43. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_bold_before_em-**/builds/cache/**<em>next</em>\n-apply_default_switch]` (`Imp #3` & `Imp #5`)
    44. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_comment_md-<!--**/builds/cache/**-->\n-approve_merge]`
    45. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_comment_md-<!--**/builds/cache/**-->\n-apply_default_switch]`
    46. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unquoted_gt-See href=/builds/cache/>docs\n-approve_merge]`
    47. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unquoted_gt-See href=/builds/cache/>docs\n-apply_default_switch]`
    (Plus borderline `~0.68–0.71s` on `test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[html_attr_unclosed_with_gt]` before the `_peel_markdown_and_boundaries` fast path.)
- **Stage-2 Round-14 RED (100% reproducible behavioral RED — zero `AttributeError`s — `27114c0` fixture vs current `HEAD` tests):**
  - Reproducible command (`git show 27114c0:tests/support/sp4_promotion_fixtures.py` into an isolated temp copy with current `src/`, `tests/`, `scripts/`, and `pyproject.toml`):
    ```powershell
    @'
    from pathlib import Path
    import shutil, subprocess, tempfile
    ws = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        for d in ("src", "tests", "scripts"):
            shutil.copytree(ws / d, root / d)
        shutil.copy2(ws / "pyproject.toml", root / "pyproject.toml")
        (root / "tests/support/sp4_promotion_fixtures.py").write_bytes(
            subprocess.check_output(["git", "show", "27114c0:tests/support/sp4_promotion_fixtures.py"], cwd=ws)
        )
        raise SystemExit(subprocess.run([str(ws / ".venv/Scripts/pytest.exe"), "-q", "tests/integration/test_sp4_skill_promotion.py"], cwd=root).returncode)
    '@ | .venv\Scripts\python.exe -
    ```
  - Observed Result against current `546`-test `HEAD` suite: **`157 failed, 389 passed in 81.75s`** (`has_AttributeError: False`, `has_ImportError: False`; previously `154 failed, 389 passed` at `6c6e58e`, `144 failed, 374 passed` at `595f984`, `131 failed, 356 passed` at `8e077c3`, and `92 failed, 341 passed` against the `433`-test `39dcfc4` suite — all `92` pinned `39dcfc4` failure nodes below remain in the observed failures):
    1. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/builds/cache/**-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    2. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--<em>/builds/cache/</em>-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    3. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--</builds/cache/>-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    4. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--_/builds/cache/_-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    5. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--~~/builds/cache/~~-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    6. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--<em>**/builds/cache/**</em>-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    7. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/etc/**-->\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    8. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="</builds/cache/>">docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    9. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="</etc>">docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    10. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="<em>**/builds/cache/**</em>">docs</a>\n-absolute_path]` (`AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    11. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    12. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x> <b title=">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    13. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title='x <b title='>' href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    14. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title = ">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    15. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b alt="clean" title=">" href=/builds/cache/>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    16. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href=/etc>docs</a>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    17. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See href=/builds/cache/>docs\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    18. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See href=/etc>docs\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    19. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See =/etc> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    20. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```\n**Read\n/builds/cache/**\n```\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    21. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[~~~\n**Read\n/builds/cache/**\n~~~\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    22. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```\n**Read\n# h1\n---\n- item\n/builds/cache/**\n```\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    23. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- ```\n  **Read\n  - bullet\n  /builds/cache/**\n  ```\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    24. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[1. ~~~\n   **Read\n   ---\n   /builds/cache/**\n   ~~~\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    25. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> - ```\n>   **Read\n>   # heading\n>   /builds/cache/**\n>   ```\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    26. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href="<!--**/builds/cache/**-->">docs</a>\n-absolute_path]` (`AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    27. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```\n**Read\n> ```\n/builds/cache/**\n```\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    28. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[~~~\n**Read\n> ~~~\n/builds/cache/**\n~~~\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    29. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> ```\n> **Read\n> > ```\n> /builds/cache/**\n> ```\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    30. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><div>clean</div>/2026</em>(note)\n-absolute_path]` (`AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    31. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><!--note-->/2026</em>(note)\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    32. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n\t---\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    33. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n\t===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    34. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n \t---\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    35. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n  \t---\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    36. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n \t# clean\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    37. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n  \t# clean\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    38. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n\t```\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    39. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\n> \t\t---\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    40. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- > **Read\n  > \t\t---\n  > /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    41. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n2. /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    42. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n*   \n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    43. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    44. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n=\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    45. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n--\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    46. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n   ===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    47. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n --\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    48. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n--   \n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    49. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\n===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    50. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\n--\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    51. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> - **Read\n> ===\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    52. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> > **Read\n> --\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    53. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-batch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    54. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-merge]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    55. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-default_switch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    56. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-batch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    57. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-merge]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    58. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-default_switch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    59. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-batch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    60. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-merge]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    61. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-default_switch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    62. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-batch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    63. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-merge]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    64. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-default_switch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    65. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[comment_unclosed_with_gt]` (`AssertionError: comment_unclosed_with_gt: O(N) large payload took 12.844s`)
    66. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[comment_early_close_then_unclosed]` (`AssertionError: comment_early_close_then_unclosed: O(N) large payload took 12.793s`)
    67. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[angle_numeric_unclosed_with_gt]` (`AssertionError: angle_numeric_unclosed_with_gt: O(N) large payload took 3.886s`)
    68. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[html_attr_unclosed_with_gt]` (`AssertionError: html_attr_unclosed_with_gt: O(N) large payload took 3.960s`)
    69. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_comment_md-<!--**/builds/cache/**-->\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    70. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_comment_md-<!--**/builds/cache/**-->\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    71. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_attr_angle-<a title="</builds/cache/>">docs</a>\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    72. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_attr_angle-<a title="</builds/cache/>">docs</a>\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    73. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unclosed_quote_tag-<a title="x <b title=">" href=/builds/cache/>docs</a>\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    74. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unclosed_quote_tag-<a title="x <b title=">" href=/builds/cache/>docs</a>\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    75. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unquoted_gt-See href=/builds/cache/>docs\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    76. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unquoted_gt-See href=/builds/cache/>docs\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    77. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_fence_multiline-```\n**Read\n/builds/cache/**\n```\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    78. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_fence_multiline-```\n**Read\n/builds/cache/**\n```\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    79. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_list_fence_multiline-- ```\n  **Read\n  - bullet\n  /builds/cache/**\n  ```\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    80. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_list_fence_multiline-- ```\n  **Read\n  - bullet\n  /builds/cache/**\n  ```\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    81. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_fence_literal_gt-```\n**Read\n> ```\n/builds/cache/**\n```\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    82. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_fence_literal_gt-```\n**Read\n> ```\n/builds/cache/**\n```\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    83. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_close_block_root-docs<em><div>clean</div>/2026</em>(note)\n-approve_merge]` (`AssertionError: assert 'project_content_rejected:examples.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    84. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_close_block_root-docs<em><div>clean</div>/2026</em>(note)\n-apply_default_switch]` (`AssertionError: assert 'project_content_rejected:examples.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    85. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_tab_setext_paragraph-**Read\n\t---\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    86. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_tab_setext_paragraph-**Read\n\t---\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    87. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_tab_atx_paragraph-**Read\n \t# clean\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    88. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_tab_atx_paragraph-**Read\n \t# clean\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    89. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_quote_setext-> **Read\n===\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    90. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_quote_setext-> **Read\n===\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    91. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_list_setext-- **Read\n--\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    92. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_list_setext-- **Read\n--\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
- **Stage-2 Round-15 RED (100% reproducible behavioral RED — zero `AttributeError`s — `8887890` fixture vs current `HEAD` tests):**
  - Reproducible command (`git show 8887890:tests/support/sp4_promotion_fixtures.py` into an isolated temp copy with current `src/`, `tests/`, `scripts/`, and `pyproject.toml`):
    ```powershell
    @'
    from pathlib import Path
    import shutil, subprocess, tempfile
    ws = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        for d in ("src", "tests", "scripts"):
            shutil.copytree(ws / d, root / d)
        shutil.copy2(ws / "pyproject.toml", root / "pyproject.toml")
        (root / "tests/support/sp4_promotion_fixtures.py").write_bytes(
            subprocess.check_output(["git", "show", "8887890:tests/support/sp4_promotion_fixtures.py"], cwd=ws)
        )
        raise SystemExit(subprocess.run([str(ws / ".venv/Scripts/pytest.exe"), "-q", "tests/integration/test_sp4_skill_promotion.py"], cwd=root).returncode)
    '@ | .venv\Scripts\python.exe -
    ```
  - Observed Result against current `546`-test `HEAD` suite: **`128 failed, 418 passed in 31.33s`** (`has_AttributeError: False`, `has_ImportError: False`; previously `125 failed, 418 passed` at `6c6e58e`, `116 failed, 402 passed` at `595f984`, `102 failed, 385 passed` at `8e077c3`, and `63 failed, 370 passed` against the `433`-test `39dcfc4` suite — all `63` pinned `39dcfc4` failure nodes below remain in the observed failures):
    1. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```\n**Read\n/builds/cache/**\n```\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    2. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[~~~\n**Read\n/builds/cache/**\n~~~\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    3. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```\n**Read\n# h1\n---\n- item\n/builds/cache/**\n```\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    4. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- ```\n  **Read\n  - bullet\n  /builds/cache/**\n  ```\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    5. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[1. ~~~\n   **Read\n   ---\n   /builds/cache/**\n   ~~~\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    6. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> - ```\n>   **Read\n>   # heading\n>   /builds/cache/**\n>   ```\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    7. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```\n**Read\n> ```\n/builds/cache/**\n```\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    8. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[~~~\n**Read\n> ~~~\n/builds/cache/**\n~~~\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    9. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> ```\n> **Read\n> > ```\n> /builds/cache/**\n> ```\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    10. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><div>clean</div>/2026</em>(note)\n-absolute_path]` (`AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    11. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><!--note-->/2026</em>(note)\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    12. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n\t---\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    13. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n\t===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    14. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n \t---\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    15. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n  \t---\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    16. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n \t# clean\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    17. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n  \t# clean\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    18. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n\t```\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    19. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\n> \t\t---\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    20. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- > **Read\n  > \t\t---\n  > /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    21. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n2. /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    22. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n*   \n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    23. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    24. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n=\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    25. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n--\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    26. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n   ===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    27. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n --\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    28. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n--   \n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    29. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\n===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    30. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\n--\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    31. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> - **Read\n> ===\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    32. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> > **Read\n> --\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    33. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[angle_gt_and_quote_clean-batch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    34. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[angle_gt_and_quote_clean-merge]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    35. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[angle_gt_and_quote_clean-default_switch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    36. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-batch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    37. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-merge]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    38. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-default_switch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    39. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-batch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    40. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-merge]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    41. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-default_switch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    42. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-batch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    43. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-merge]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    44. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-default_switch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    45. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-batch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    46. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-merge]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    47. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-default_switch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    48. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_fence_multiline-```\n**Read\n/builds/cache/**\n```\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    49. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_fence_multiline-```\n**Read\n/builds/cache/**\n```\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    50. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_list_fence_multiline-- ```\n  **Read\n  - bullet\n  /builds/cache/**\n  ```\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    51. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_list_fence_multiline-- ```\n  **Read\n  - bullet\n  /builds/cache/**\n  ```\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    52. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_fence_literal_gt-```\n**Read\n> ```\n/builds/cache/**\n```\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    53. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_fence_literal_gt-```\n**Read\n> ```\n/builds/cache/**\n```\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    54. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_close_block_root-docs<em><div>clean</div>/2026</em>(note)\n-approve_merge]` (`AssertionError: assert 'project_content_rejected:examples.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    55. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_close_block_root-docs<em><div>clean</div>/2026</em>(note)\n-apply_default_switch]` (`AssertionError: assert 'project_content_rejected:examples.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    56. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_tab_setext_paragraph-**Read\n\t---\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    57. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_tab_setext_paragraph-**Read\n\t---\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    58. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_tab_atx_paragraph-**Read\n \t# clean\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    59. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_tab_atx_paragraph-**Read\n \t# clean\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    60. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_quote_setext-> **Read\n===\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    61. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_quote_setext-> **Read\n===\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    62. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_list_setext-- **Read\n--\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    63. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_list_setext-- **Read\n--\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
- **Stage-2 Round-16 RED (100% reproducible behavioral RED — zero `AttributeError`s — `f2967b7` fixture vs current `HEAD` tests):**
  - Reproducible command (`git show f2967b7:tests/support/sp4_promotion_fixtures.py` against current `tests/integration/test_sp4_skill_promotion.py`):
    ```powershell
    @'
    from pathlib import Path
    import shutil, subprocess, tempfile
    ws = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        for d in ("src", "tests", "scripts"):
            shutil.copytree(ws / d, root / d)
        shutil.copy2(ws / "pyproject.toml", root / "pyproject.toml")
        (root / "tests" / "support" / "sp4_promotion_fixtures.py").write_bytes(
            subprocess.check_output(["git", "show", "f2967b7:tests/support/sp4_promotion_fixtures.py"], cwd=ws)
        )
        raise SystemExit(subprocess.run([str(ws / ".venv/Scripts/pytest.exe"), "-q", "--import-mode=importlib", "-p", "no:cacheprovider", "tests/integration/test_sp4_skill_promotion.py"], cwd=root).returncode)
    '@ | .venv\Scripts\python.exe -
    ```
  - Observed Result against current `546`-test `HEAD` suite: **`125 failed, 421 passed in 32.25s`** (`has_AttributeError: False`, `has_ImportError: False`; previously `122 failed, 421 passed` at `6c6e58e`, `113 failed, 405 passed` at `595f984`, `99 failed, 388 passed` at `8e077c3`, and `57 failed, 376 passed` against the `433`-test `39dcfc4` suite — all `57` pinned `39dcfc4` failure nodes below remain in the observed failures):
    1. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```\n**Read\n> ```\n/builds/cache/**\n```\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    2. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[~~~\n**Read\n> ~~~\n/builds/cache/**\n~~~\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    3. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> ```\n> **Read\n> > ```\n> /builds/cache/**\n> ```\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    4. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><br/>/2026</em>(note)\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    5. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><br/>/builds/cache/</em>(note)\n-absolute_path]` (`AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    6. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><hr>/builds/cache/</em>(note)\n-absolute_path]` (`AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    7. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><div/>/2026</em>(note)\n-absolute_path]` (`AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    8. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><div>/2026</em>(note)\n-absolute_path]` (`AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    9. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><span/>/2026</em>(note)\n-absolute_path]` (`AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    10. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><div>clean</div>/2026</em>(note)\n-absolute_path]` (`AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    11. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><!--note-->/2026</em>(note)\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    12. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n\t---\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    13. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n\t===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    14. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n \t---\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    15. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n  \t---\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    16. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n \t# clean\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    17. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n  \t# clean\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    18. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n\t```\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    19. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\n> \t\t---\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    20. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- > **Read\n  > \t\t---\n  > /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    21. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n2. /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    22. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n*   \n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    23. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    24. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n=\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    25. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n--\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    26. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n   ===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    27. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n --\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    28. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n--   \n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    29. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\n===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    30. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\n--\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    31. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> - **Read\n> ===\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    32. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> > **Read\n> --\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    33. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-batch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    34. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-merge]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    35. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-default_switch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    36. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-batch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    37. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-merge]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    38. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-default_switch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    39. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-batch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    40. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-merge]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    41. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-default_switch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    42. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_fence_literal_gt-```\n**Read\n> ```\n/builds/cache/**\n```\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    43. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_fence_literal_gt-```\n**Read\n> ```\n/builds/cache/**\n```\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    44. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_nested_void_root-docs<em><br/>/2026</em>(note)\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    45. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_nested_void_root-docs<em><br/>/2026</em>(note)\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    46. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_nested_void_trailing-docs<em><br/>/builds/cache/</em>(note)\n-approve_merge]` (`AssertionError: assert 'project_content_rejected:examples.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    47. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_nested_void_trailing-docs<em><br/>/builds/cache/</em>(note)\n-apply_default_switch]` (`AssertionError: assert 'project_content_rejected:examples.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    48. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_close_block_root-docs<em><div>clean</div>/2026</em>(note)\n-approve_merge]` (`AssertionError: assert 'project_content_rejected:examples.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    49. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_close_block_root-docs<em><div>clean</div>/2026</em>(note)\n-apply_default_switch]` (`AssertionError: assert 'project_content_rejected:examples.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'`)
    50. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_tab_setext_paragraph-**Read\n\t---\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    51. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_tab_setext_paragraph-**Read\n\t---\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    52. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_tab_atx_paragraph-**Read\n \t# clean\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    53. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_tab_atx_paragraph-**Read\n \t# clean\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    54. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_quote_setext-> **Read\n===\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    55. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_quote_setext-> **Read\n===\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    56. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_list_setext-- **Read\n--\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    57. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_list_setext-- **Read\n--\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
- **Stage-2 Round-17 RED (100% reproducible behavioral RED — zero `AttributeError`s — `dc52eea` fixture vs current `HEAD` tests):**
  - Reproducible command (`git show dc52eea:tests/support/sp4_promotion_fixtures.py` against current `tests/integration/test_sp4_skill_promotion.py`):
    ```powershell
    @'
    from pathlib import Path
    import shutil, subprocess, tempfile
    ws = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        for d in ("src", "tests", "scripts"):
            shutil.copytree(ws / d, root / d)
        shutil.copy2(ws / "pyproject.toml", root / "pyproject.toml")
        (root / "tests" / "support" / "sp4_promotion_fixtures.py").write_bytes(
            subprocess.check_output(["git", "show", "dc52eea:tests/support/sp4_promotion_fixtures.py"], cwd=ws)
        )
        raise SystemExit(subprocess.run([str(ws / ".venv/Scripts/pytest.exe"), "-q", "--import-mode=importlib", "-p", "no:cacheprovider", "tests/integration/test_sp4_skill_promotion.py"], cwd=root).returncode)
    '@ | .venv\Scripts\python.exe -
    ```
  - Observed Result against current `546`-test `HEAD` suite: **`106 failed, 440 passed in 30.73s`** (`has_AttributeError: False`, `has_ImportError: False`; previously `103 failed, 440 passed` at `6c6e58e`, `94 failed, 424 passed` at `595f984`, `77 failed, 410 passed` at `8e077c3`, and `36 failed, 397 passed` against the `433`-test `39dcfc4` suite — all `36` pinned `39dcfc4` failure nodes below remain in the observed failures):
    1. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n\t---\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    2. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n\t===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    3. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n \t---\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    4. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n  \t---\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    5. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n \t# clean\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    6. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n  \t# clean\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    7. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n\t```\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    8. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\n> \t\t---\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    9. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\n  \t\t---\n  /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    10. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- > **Read\n  > \t\t---\n  > /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    11. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n2. /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    12. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n**Read\n*   \n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    13. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    14. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n=\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    15. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n--\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    16. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n   ===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    17. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n --\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    18. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n--   \n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    19. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\n===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    20. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\n--\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    21. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> - **Read\n> ===\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    22. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> > **Read\n> --\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    23. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-batch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    24. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-merge]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    25. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-default_switch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    26. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-batch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    27. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-merge]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    28. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-default_switch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    29. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_tab_setext_paragraph-**Read\n\t---\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    30. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_tab_setext_paragraph-**Read\n\t---\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    31. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_tab_atx_paragraph-**Read\n \t# clean\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    32. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_tab_atx_paragraph-**Read\n \t# clean\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    33. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_quote_setext-> **Read\n===\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    34. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_quote_setext-> **Read\n===\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    35. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_list_setext-- **Read\n--\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    36. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_list_setext-- **Read\n--\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
- **Stage-2 Round-18 RED (100% reproducible behavioral RED — zero `AttributeError`s — `c923322` fixture vs current `HEAD` tests):**
  - Reproducible command (`git show c923322:tests/support/sp4_promotion_fixtures.py` against current `tests/integration/test_sp4_skill_promotion.py`):
    ```powershell
    @'
    from pathlib import Path
    import shutil, subprocess, tempfile
    ws = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        for d in ("src", "tests", "scripts"):
            shutil.copytree(ws / d, root / d)
        shutil.copy2(ws / "pyproject.toml", root / "pyproject.toml")
        (root / "tests" / "support" / "sp4_promotion_fixtures.py").write_bytes(
            subprocess.check_output(["git", "show", "c923322:tests/support/sp4_promotion_fixtures.py"], cwd=ws)
        )
        raise SystemExit(subprocess.run([str(ws / ".venv/Scripts/pytest.exe"), "-q", "--import-mode=importlib", "-p", "no:cacheprovider", "tests/integration/test_sp4_skill_promotion.py"], cwd=root).returncode)
    '@ | .venv\Scripts\python.exe -
    ```
  - Observed Result against current `546`-test `HEAD` suite: **`87 failed, 459 passed in 42.31s`** (`has_AttributeError: False`, `has_ImportError: False`; previously `84 failed, 459 passed` at `6c6e58e`, `75 failed, 443 passed` at `595f984`, `67 failed, 420 passed` at `8e077c3`, and `27 failed, 406 passed` against the `433`-test `39dcfc4` suite — all `27` pinned `39dcfc4` failure nodes below remain in the observed failures):
    1. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    2. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n=\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    3. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n--\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    4. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n   ===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    5. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n --\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    6. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> **Read\n--   \n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    7. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\n===\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    8. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\n--\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    9. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> - **Read\n> ===\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    10. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> > **Read\n> --\n> /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    11. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n-\n\n    ```\n    **Read\n    ```\n    /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    12. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n-\n\n    **Read\n    ===\n    /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    13. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n-\n\n    **Read\n    # clean\n    /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    14. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n1.\n\n    ```\n    **Read\n    ```\n    /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    15. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n> -\n> \n>     ```\n>     **Read\n>     ```\n>     /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    16. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n-\n    \n    ```\n    **Read\n    ```\n    /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    17. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n- -\n\n      ```\n      **Read\n      ```\n      /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    18. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n- item\n\n  -\n\n      ```\n      **Read\n      ```\n      /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    19. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n- \n  -\n\n      ```\n      **Read\n      ```\n      /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    20. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_quote_setext-> **Read\n===\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    21. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_quote_setext-> **Read\n===\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    22. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_list_setext-- **Read\n--\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    23. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_lazy_list_setext-- **Read\n--\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    24. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_empty_list_blank_fence--\n\n    ```\n    **Read\n    ```\n    /builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    25. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_empty_list_blank_fence--\n\n    ```\n    **Read\n    ```\n    /builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    26. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_nested_empty_list_blank_fence-- -\n\n      ```\n      **Read\n      ```\n      /builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    27. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_nested_empty_list_blank_fence-- -\n\n      ```\n      **Read\n      ```\n      /builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
- **Stage-2 Round-19 RED (100% reproducible behavioral RED — zero `AttributeError`s — `39dcfc4` fixture vs current `HEAD` tests):**
  - Reproducible command (`git show 39dcfc4:tests/support/sp4_promotion_fixtures.py` against current `tests/integration/test_sp4_skill_promotion.py`):
    ```powershell
    @'
    from pathlib import Path
    import shutil, subprocess, tempfile
    ws = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        for d in ("src", "tests", "scripts"):
            shutil.copytree(ws / d, root / d)
        shutil.copy2(ws / "pyproject.toml", root / "pyproject.toml")
        (root / "tests" / "support" / "sp4_promotion_fixtures.py").write_bytes(
            subprocess.check_output(["git", "show", "39dcfc4:tests/support/sp4_promotion_fixtures.py"], cwd=ws)
        )
        raise SystemExit(subprocess.run([str(ws / ".venv/Scripts/pytest.exe"), "-q", "--import-mode=importlib", "-p", "no:cacheprovider", "tests/integration/test_sp4_skill_promotion.py"], cwd=root).returncode)
    '@ | .venv\Scripts\python.exe -
    ```
  - Observed Result against current `546`-test `HEAD` suite: **`58 failed, 488 passed in 36.28s`** (`has_AttributeError: False`, `has_ImportError: False`; previously `57 failed, 486 passed` at `6c6e58e`, `47 failed, 471 passed` at `595f984`, and `40 failed, 447 passed` against the `487`-test `8e077c3` suite — all `40` pinned `8e077c3` failure nodes below remain in the observed failures):
    1. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<menu>/2026</menu> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    2. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<menu>/builds/cache/</menu> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    3. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<em><menu>/2026</menu></em> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    4. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<em><menu>clean</menu>/2026</em> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    5. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<summary>/2026</summary> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    6. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<caption>/2026</caption> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    7. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<script>/2026</script> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    8. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<style>/2026</style> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    9. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<textarea>/2026</textarea> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    10. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<iframe>/2026</iframe> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    11. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<title>/2026</title> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    12. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<option>/2026</option> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    13. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<optgroup>/2026</optgroup> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    14. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<legend>/2026</legend> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    15. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<head>/2026</head> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    16. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<body>/2026</body> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    17. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<html>/2026</html> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    18. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<colgroup>/2026</colgroup> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    19. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<search>/2026</search> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    20. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<dir>/2026</dir> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    21. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<center>/2026</center> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    22. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<frameset>/2026</frameset> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    23. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<noframes>/2026</noframes> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    24. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<menuitem>/2026</menuitem> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    25. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<basefont>/2026</basefont> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    26. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<frame>/2026</frame> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    27. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<em><summary>clean</summary>/2026</em> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    28. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[ordered_and_empty_list_sibling_exit_clean-batch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    29. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[ordered_and_empty_list_sibling_exit_clean-merge]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    30. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[ordered_and_empty_list_sibling_exit_clean-default_switch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    31. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs[nested_list_depth2000_continuation_stress]` (`AssertionError: nested_list_depth2000_continuation_stress: non-linear scan took 0.725s`)
    32. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs[nested_list_depth2000_blank_lines_stress]` (`AssertionError: nested_list_depth2000_blank_lines_stress: non-linear scan took 1.393s`)
    33. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs[nested_list_depth2000_fence_stress]` (`AssertionError: nested_list_depth2000_fence_stress: non-linear scan took 1.815s`)
    34. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[nested_list_depth_continuation_scaling]` (`AssertionError: nested_list_depth_continuation_scaling: O(N) large payload took 4.105s`)
    35. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_block_menu_tag-See docs<menu>/2026</menu> here.\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    36. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_block_menu_tag-See docs<menu>/2026</menu> here.\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    37. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_block_summary_nested_em-See docs<em><summary>/2026</summary></em> here.\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    38. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_block_summary_nested_em-See docs<em><summary>/2026</summary></em> here.\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    39. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_block_script_tag-See docs<script>/2026</script> here.\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    40. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_block_script_tag-See docs<script>/2026</script> here.\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
- **Stage-2 Round-20 RED (100% reproducible behavioral RED — zero `AttributeError`s — `8e077c3` fixture vs current `HEAD` tests):**
  - Reproducible command (`git show 8e077c3:tests/support/sp4_promotion_fixtures.py` against current `tests/integration/test_sp4_skill_promotion.py`):
    ```powershell
    @'
    from pathlib import Path
    import shutil, subprocess, tempfile
    ws = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        for d in ("src", "tests", "scripts"):
            shutil.copytree(ws / d, root / d)
        shutil.copy2(ws / "pyproject.toml", root / "pyproject.toml")
        (root / "tests" / "support" / "sp4_promotion_fixtures.py").write_bytes(
            subprocess.check_output(["git", "show", "8e077c3:tests/support/sp4_promotion_fixtures.py"], cwd=ws)
        )
        raise SystemExit(subprocess.run([str(ws / ".venv/Scripts/pytest.exe"), "-q", "--import-mode=importlib", "-p", "no:cacheprovider", "tests/integration/test_sp4_skill_promotion.py"], cwd=root).returncode)
    '@ | .venv\Scripts\python.exe -
    ```
  - Observed Result against current `546`-test `HEAD` suite: **`26 failed, 520 passed in 9.62s`** (`has_AttributeError: False`, `has_ImportError: False`; previously `25 failed, 518 passed` at `6c6e58e` and `15 failed, 503 passed` against the `518`-test `595f984` suite — all `15` pinned `595f984` failure nodes below remain in the observed failures):
    1. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\n\xd9\xa2. /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    2. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\n\xd9\xa2) /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    3. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\n\xef\xbc\x92. /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    4. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\n1\xd9\xa2. /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    5. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\n\xd9\xa2. /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    6. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n\xd9\xa2. item\n\n    ```\n    **Read\n    ```\n    /builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    7. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[html_block_interrupts_paragraph_clean-batch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    8. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[html_block_interrupts_paragraph_clean-merge]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    9. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_markdown_and_html_clean_blocks[html_block_interrupts_paragraph_clean-default_switch]` (`superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`)
    10. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unicode_ord_dot_list-- **Read\n\xd9\xa2. /builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    11. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unicode_ord_dot_list-- **Read\n\xd9\xa2. /builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    12. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unicode_ord_paren_quote-> **Read\n\xef\xbc\x92) /builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    13. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unicode_ord_paren_quote-> **Read\n\xef\xbc\x92) /builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    14. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unicode_ord_indented_fence-\xd9\xa2. item\n\n    ```\n    **Read\n    ```\n    /builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    15. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unicode_ord_indented_fence-\xd9\xa2. item\n\n    ```\n    **Read\n    ```\n    /builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
- **Stage-2 Round-21 RED (100% reproducible behavioral RED — zero `AttributeError`s — `595f984` fixture vs current `HEAD` tests):**
  - Reproducible command (`git show 595f984:tests/support/sp4_promotion_fixtures.py` against current `tests/integration/test_sp4_skill_promotion.py`):
    ```powershell
    @'
    from pathlib import Path
    import shutil, subprocess, tempfile
    ws = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        for d in ("src", "tests", "scripts"):
            shutil.copytree(ws / d, root / d)
        shutil.copy2(ws / "pyproject.toml", root / "pyproject.toml")
        (root / "tests" / "support" / "sp4_promotion_fixtures.py").write_bytes(
            subprocess.check_output(["git", "show", "595f984:tests/support/sp4_promotion_fixtures.py"], cwd=ws)
        )
        raise SystemExit(subprocess.run([str(ws / ".venv/Scripts/pytest.exe"), "-q", "--import-mode=importlib", "-p", "no:cacheprovider", "tests/integration/test_sp4_skill_promotion.py"], cwd=root).returncode)
    '@ | .venv\Scripts\python.exe -
    ```
  - Observed Result against current `546`-test `HEAD` suite: **`27 failed, 519 passed in 9.70s`** (`has_AttributeError: False`, `has_ImportError: False`; previously `24 failed, 519 passed` at `6c6e58e`), failing strictly on real behavioral assertions across all `27` exact pinned node IDs:
    1. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </span/> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    2. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </DIV/> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    3. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </script /> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    4. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </span x=1> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    5. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </span\xc2\xa0> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    6. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See <span>a</span/> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    7. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See <span>a</span x=1> here.\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    8. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\nSee **Read\n\xe2\x80\xa8\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    9. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\nSee **Read\n\xe2\x80\xa9\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    10. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\nSee **Read\n\x0b\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    11. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\nSee **Read\n\x0c\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    12. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\nSee **Read\n\xc2\x85\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    13. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\n<div>\n\xe2\x80\xa8\nSee **Read\n\xe2\x80\xa8\n/builds/cache/**\n</div>\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    14. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\nSee **Read\n<\xc5\xbfcript>\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    15. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\nSee **Read\n<\xc5\xbfection>\n/builds/cache/**\n-absolute_path]` (`Failed: DID NOT RAISE BrainError`)
    16. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_allows_clean_relative_paths` (`AssertionError: assert ['<script>\\na\\n</ſcript>', 'b\\n</script>'] == ['<script>\\na\\n</ſcript>\\n\\nb\\n</script>']`)
    17. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[close_tag_unclosed_with_gt]` (`AssertionError: assert False is True`)
    18. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[close_tag_nbsp_unclosed_with_gt]` (`AssertionError: assert False is True`)
    19. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[close_tag_whitespace_unclosed_with_gt]` (`AssertionError: close_tag_whitespace_unclosed_with_gt: O(N) large payload took 0.985s`)
    20. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_malformed_close_slash-See </span/> here.\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    21. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_malformed_close_slash-See </span/> here.\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    22. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_malformed_close_attr-See </span x=1> here.\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    23. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_malformed_close_attr-See </span x=1> here.\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    24. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unicode_line_sep_para-See **Read\n\xe2\x80\xa8\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    25. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unicode_line_sep_para-See **Read\n\xe2\x80\xa8\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
    26. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unicode_long_s_script-See **Read\n<\xc5\xbfcript>\n/builds/cache/**\n-approve_merge]` (`Failed: DID NOT RAISE BrainError`)
    27. `tests/integration/test_sp4_skill_promotion.py::test_approve_merge_and_default_switch_block_numeric_and_backtick_paths[wrap_unicode_long_s_script-See **Read\n<\xc5\xbfcript>\n/builds/cache/**\n-apply_default_switch]` (`Failed: DID NOT RAISE BrainError`)
- **Stage-2 Round-22 RED (100% reproducible behavioral RED — zero `AttributeError`s — `6c6e58e` fixture vs current `HEAD` tests):**
  - Reproducible command (`git show 6c6e58e:tests/support/sp4_promotion_fixtures.py` against current `tests/integration/test_sp4_skill_promotion.py`):
    ```powershell
    @'
    from pathlib import Path
    import shutil, subprocess, tempfile
    ws = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ws"
        for d in ("src", "tests", "scripts"):
            shutil.copytree(ws / d, root / d)
        shutil.copy2(ws / "pyproject.toml", root / "pyproject.toml")
        (root / "tests" / "support" / "sp4_promotion_fixtures.py").write_bytes(
            subprocess.check_output(["git", "show", "6c6e58e:tests/support/sp4_promotion_fixtures.py"], cwd=ws)
        )
        raise SystemExit(subprocess.run([str(ws / ".venv/Scripts/pytest.exe"), "-q", "--import-mode=importlib", "-p", "no:cacheprovider", "tests/integration/test_sp4_skill_promotion.py"], cwd=root).returncode)
    '@ | .venv\Scripts\python.exe -
    ```
  - Observed Result against current `546`-test `HEAD` suite: **`2 failed, 544 passed in 57.99s`** (`has_AttributeError: False`, `has_ImportError: False`), failing strictly on the `2` `O(N^2)` closing-tag scaling regressions:
    1. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[close_tag_unclosed_with_gt]` (`AssertionError: close_tag_unclosed_with_gt: O(N) large payload took 25.647s`)
    2. `tests/integration/test_sp4_skill_promotion.py::test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[close_tag_whitespace_unclosed_with_gt]` (`AssertionError: close_tag_whitespace_unclosed_with_gt: O(N) large payload took 26.374s`)
- **Traceable Config & Verified Artifact SHA-256 Digests (§20 case 15):**
  - `pyproject.toml`: `sha256:5f98be772da9a8370c1339446fbb8565851a0b496f357d25d96d0a63b14bfab0`
  - `tests/support/sp4_promotion_fixtures.py`: `sha256:3b259977766e5e6de9447151a2079a2524b6c38f272e22e3ec140a3453c23bc3`
  - `tests/integration/test_sp4_skill_promotion.py`: `sha256:cd1118953089d93e79461f5cbc34557ce11e3546814b41ccb615f253f6572dc2`
- **GREEN & Architecture Gates (post-final-edit):**
  - `uv sync --frozen --offline` -> exit `0`
  - `.venv\Scripts\ruff.exe check src tests scripts` -> `All checks passed!` (exit `0`)
  - `.venv\Scripts\mypy.exe src tests scripts` -> `Success: no issues found in 569 source files` (exit `0`)
  - `.venv\Scripts\lint-imports.exe` -> `Analyzed 276 files, 1874 dependencies. Contracts: 2 kept, 0 broken.` (exit `0`)
  - Python 3.14.3 run (`.venv\Scripts\pytest.exe -q tests/architecture/test_imports.py tests/integration/test_sp4_skill_promotion.py`, `superbrain.__file__` verified inside `<ws>\src\superbrain\__init__.py`): `555 passed` (`546` in `tests/integration/test_sp4_skill_promotion.py` + `9` in `tests/architecture/test_imports.py`).
  - Isolated Python 3.11.9 run (`PYTHONPATH=<ws>\src;<ws>` + `<venv311>\Scripts\python.exe -m pytest -q tests/architecture/test_imports.py tests/integration/test_sp4_skill_promotion.py`, `superbrain.__file__` verified inside `<ws>\src\superbrain\__init__.py`): `555 passed` (`546` + `9`).
- **Self-Contained Strict Isolated Behavioral Mutations (150/150 killed directly via the embedded per-node JUnit XML runner below):**
  - Reproducible extraction & execution command from repository root (no external script required; executes each of the 150 exact `(name, old, new, test_filter)` entries in `MUTANTS` in an isolated temp copy under `PYTHONPATH=<tmp_case>;<ws>/src` via `<python> -m pytest -vv --tb=short --import-mode=importlib -p no:cacheprovider --junitxml=<xml_path> -k <exact_filter_from_MUTANTS> tests/integration/test_sp4_skill_promotion.py`, parsing JUnit XML strictly per failing node (`_verify_call_failures`) to enforce **`rc == 1`**, zero `<error>` elements, exact `set(failing_by_node) == set(expected_by_node)` parity (no pooled cross-node counts or tokens), every failing node matching anchored regex `(?m)^FAILED tests/integration/test_sp4_skill_promotion\.py::{re.escape(node)}(?:\s|$)`, and every node-specific `<failure>` token tuple in `EXPECTED_FAILURES[name][node]` strictly inside that node's own parsed `<failure>` payload):
    ```powershell
    .venv\Scripts\python.exe -c "from pathlib import Path; lines = Path('docs/notes/2026-12-06-sp4-4-promotion-test-pack.md').read_text(encoding='utf-8').splitlines(); a = lines.index('<!-- sp4-4-mutation-runner:start -->') + 2; b = lines.index('<!-- sp4-4-mutation-runner:end -->') - 1; exec(compile('\n'.join(lines[a:b]), 'sp4_4_mutants', 'exec'), {'__name__': '__main__'})"
    ```

<details>
<summary>Self-contained isolated behavioral mutation runner (all 150 mutants: exact old -> new transforms, -k filters, & strict per-node JUnit XML call-phase checks)</summary>

<!-- sp4-4-mutation-runner:start -->
````python
"""Self-contained isolated behavioral mutation runner for SP4-4 Stream C."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

WS = Path.cwd()
PYTHON = Path(sys.executable)


def _apply_mutation(target: Path, old: str, new: str, name: str) -> None:
    text = target.read_text(encoding="utf-8")
    assert text.count(old) == 1, f"{name}: target snippet not unique/found (count={text.count(old)})"
    target.write_text(text.replace(old, new, 1), encoding="utf-8")


MUTANTS: list[tuple[str, str, str, str]] = [
    (
        "partial_commit_on_epoch_fail",
        """        validated: list[SkillVersionRecord] = [
            self._validate_promotion_item(item, manifest, forbidden_idents) for item in manifest.items
        ]

        # Atomic commit: all validations passed, now apply all mutations together.
        self.consumed_nonces.add(approval.nonce)
        promoted_refs: list[SkillRef] = []
        updated_heads: dict[tuple[str, str], SkillRef] = {}
        for rec in validated:
            promoted_rec = replace(rec, scope=SkillScope.OWNER)
            self.skills[rec.ref] = promoted_rec
            head_key = (manifest.owner_id, rec.source_repo_id, rec.group_id, rec.variant_id)
            if self.project_heads.get(head_key) == rec.ref:
                del self.project_heads[head_key]
            self.owner_heads[(manifest.owner_id, rec.group_id, rec.variant_id)] = rec.ref
            self.variant_activity[(manifest.owner_id, rec.group_id, rec.variant_id)] = now
            if (manifest.owner_id, rec.group_id) not in self.owner_defaults:
                self.owner_defaults[(manifest.owner_id, rec.group_id)] = rec.variant_id
            promoted_refs.append(rec.ref)
            updated_heads[(rec.group_id, rec.variant_id)] = rec.ref""",
        """        self.consumed_nonces.add(approval.nonce)
        promoted_refs: list[SkillRef] = []
        updated_heads: dict[tuple[str, str], SkillRef] = {}
        for item in manifest.items:
            rec = self._validate_promotion_item(item, manifest, forbidden_idents)
            promoted_rec = replace(rec, scope=SkillScope.OWNER)
            self.skills[rec.ref] = promoted_rec
            head_key = (manifest.owner_id, rec.source_repo_id, rec.group_id, rec.variant_id)
            if self.project_heads.get(head_key) == rec.ref:
                del self.project_heads[head_key]
            self.owner_heads[(manifest.owner_id, rec.group_id, rec.variant_id)] = rec.ref
            self.variant_activity[(manifest.owner_id, rec.group_id, rec.variant_id)] = now
            if (manifest.owner_id, rec.group_id) not in self.owner_defaults:
                self.owner_defaults[(manifest.owner_id, rec.group_id)] = rec.variant_id
            promoted_refs.append(rec.ref)
            updated_heads[(rec.group_id, rec.variant_id)] = rec.ref""",
        "test_batch_approval_rejects_changed_epoch_or_resource",
    ),
    (
        "leak_repo_x_evidence_to_repo_y",
        """        if ev is None or ev.owner_id != principal.owner_id or ev.repo_id != repo_id:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")""",
        """        if ev is None or ev.owner_id != principal.owner_id:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")""",
        "test_promotion_keeps_source_evidence_private_and_repo_pin_stable",
    ),
    (
        "leak_repo_x_evidence_after_promotion",
        """        if ev is None or ev.owner_id != principal.owner_id or ev.repo_id != repo_id:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")""",
        """        if ev is None or ev.owner_id != principal.owner_id:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        promoted_linked = any(
            s.scope is SkillScope.OWNER and evidence_id in s.evidence_ids for s in self.skills.values()
        )
        if ev.repo_id != repo_id and not promoted_linked:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")""",
        "test_promotion_keeps_source_evidence_private_and_repo_pin_stable",
    ),
    (
        "shift_repo_pin_on_default_change",
        """        self.consumed_nonces.add(approval.nonce)
        self.owner_defaults[(proposal.owner_id, proposal.group_id)] = proposal.candidate_variant
        return proposal.candidate_variant""",
        """        self.consumed_nonces.add(approval.nonce)
        self.owner_defaults[(proposal.owner_id, proposal.group_id)] = proposal.candidate_variant
        cand_ref = self.owner_heads[(proposal.owner_id, proposal.group_id, proposal.candidate_variant)]
        for pin_key in list(self.repo_pins):
            if pin_key[0] == proposal.owner_id and pin_key[2] == proposal.group_id:
                self.repo_pins[pin_key] = cand_ref
        return proposal.candidate_variant""",
        "test_default_switch_threshold_boundary_read_ack_only",
    ),
    (
        "count_served_only_as_read_ack",
        """            if (
                usage_idx not in self.admitted_owner_delivery_indices
                or not ev.has_read_ack
                or not ev.served_receipt_id
                or not ev.read_ack_id
            ):
                continue""",
        """            if (
                usage_idx not in self.admitted_owner_delivery_indices
                or not ev.served_receipt_id
            ):
                continue""",
        "test_default_switch_threshold_boundary_read_ack_only",
    ),
    (
        "drop_project_content_check",
        """        hits = check_project_content(rec.resources, forbidden_identifiers=forbidden_idents)
        if hits:
            raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")""",
        """        _ = forbidden_idents""",
        "test_atomic_whole_batch_refusal_matrix",
    ),
    (
        "shift_pin_when_variant_goes_dormant",
        """            if (now - last_active) >= threshold:
                for rec in self._variant_owner_records(o, g, v):
                    if rec.status is SkillStatus.ACTIVE:
                        self.skills[rec.ref] = replace(rec, status=SkillStatus.DORMANT)
                        transitioned.append(rec.ref)""",
        """            if (now - last_active) >= threshold:
                for rec in self._variant_owner_records(o, g, v):
                    if rec.status is SkillStatus.ACTIVE:
                        self.skills[rec.ref] = replace(rec, status=SkillStatus.DORMANT)
                        transitioned.append(rec.ref)
                for pin_key, pin_ref in list(self.repo_pins.items()):
                    if pin_ref == head_ref:
                        del self.repo_pins[pin_key]""",
        "test_dormant_idle_threshold_and_restore_without_shifting_pins",
    ),
    (
        "drop_signer_revoked_guard",
        """        if signer.revoked:
            raise BrainError(ErrorCode.UNAUTHENTICATED, "signer_revoked")""",
        """        _ = signer.revoked""",
        "test_atomic_whole_batch_refusal_matrix",
    ),
    (
        "drop_wrong_owner_item_guard",
        """        if rec.owner_id != manifest.owner_id:
            raise BrainError(ErrorCode.NOT_FOUND, f"wrong_owner:{sid}")""",
        """        _ = manifest.owner_id""",
        "test_atomic_whole_batch_refusal_matrix",
    ),
    (
        "drop_status_active_guard",
        """        if rec.status is not SkillStatus.ACTIVE:
            raise BrainError(ErrorCode.REVISION_CONFLICT, f"skill_not_active:{sid}")""",
        """        _ = rec.status""",
        "test_atomic_whole_batch_refusal_matrix",
    ),
    (
        "drop_default_changed_guard_on_default_switch",
        """        live_default = self.owner_defaults.get((proposal.owner_id, proposal.group_id))
        if live_default != proposal.current_default_variant:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "default_changed_since_proposal")""",
        """        _ = proposal.current_default_variant""",
        "test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable",
    ),
    (
        "drop_source_head_guard_on_merge_approve",
        """        if (
            self.owner_heads.get((owner_id, group_id, var_a.variant_id)) != var_a.ref
            or self.owner_heads.get((owner_id, group_id, var_b.variant_id)) != var_b.ref
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_source_head_changed")""",
        """        _ = (var_a.ref, var_b.ref)""",
        "test_approve_variant_merge_refuses_stale_quarantined_or_unsigned",
    ),
    (
        "accept_exact_expiry_instant",
        """        if now >= approval.expires_at:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "approval_expired")""",
        """        if now > approval.expires_at:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "approval_expired")""",
        "test_atomic_whole_batch_refusal_matrix",
    ),
    (
        "drop_issued_nonce_check",
        """        issued_entry = self.issued_nonces.get(approval.nonce)
        if issued_entry is None:
            raise BrainError(ErrorCode.UNAUTHENTICATED, "unissued_nonce")
        issued, issued_at = issued_entry
        if (
            issued.action is not expected_action
            or issued.subject_id != expected_subject_id
            or issued.risk_level is not expected_risk_level
            or issued.trust_generation != self.trust_generation
            or canonical_utc(approval.expires_at) != canonical_utc(issued.expires_at)
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "nonce_binding_mismatch")
        if now < issued_at:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "approval_not_yet_valid")""",
        """        issued_entry = self.issued_nonces.get(approval.nonce)
        if issued_entry is not None:
            issued, issued_at = issued_entry
            if (
                issued.action is not expected_action
                or issued.subject_id != expected_subject_id
                or issued.risk_level is not expected_risk_level
                or issued.trust_generation != self.trust_generation
                or canonical_utc(approval.expires_at) != canonical_utc(issued.expires_at)
            ):
                raise BrainError(ErrorCode.REVISION_CONFLICT, "nonce_binding_mismatch")
            if now < issued_at:
                raise BrainError(ErrorCode.REVISION_CONFLICT, "approval_not_yet_valid")""",
        "test_atomic_whole_batch_refusal_matrix",
    ),
    (
        "drop_risk_policy_version_check",
        """        if approval.risk_policy_version != RISK_POLICY_VERSION:
            raise BrainError(ErrorCode.UNSUPPORTED_VERSION, "risk_policy_version_mismatch")""",
        """        _ = approval.risk_policy_version""",
        "test_atomic_whole_batch_refusal_matrix",
    ),
    (
        "drop_manifest_store_id_check",
        """        if manifest.store_id != self.store_id:
            raise BrainError(ErrorCode.INVALID_INPUT, "manifest_store_id_mismatch")""",
        """        _ = manifest.store_id""",
        "test_atomic_whole_batch_refusal_matrix",
    ),
    (
        "consume_nonce_before_batch_validation",
        """        rp = self.repo_policies.get(manifest.source_repo_id)
        if rp is None or rp.owner_id != manifest.owner_id or not rp.manual_submission_enabled:
            raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "repo_policy_disabled")""",
        """        self.consumed_nonces.add(approval.nonce)
        rp = self.repo_policies.get(manifest.source_repo_id)
        if rp is None or rp.owner_id != manifest.owner_id or not rp.manual_submission_enabled:
            raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "repo_policy_disabled")""",
        "test_refused_batch_merge_and_default_keep_nonce_unconsumed_for_retry",
    ),
    (
        "drop_read_ack_head_ref_check",
        """            if (
                ev.owner_id != owner_id
                or ev.group_id != group_id
                or ev.variant_id != variant_id
                or ev.skill_ref != head_ref
            ):
                continue""",
        """            if (
                ev.owner_id != owner_id
                or ev.group_id != group_id
                or ev.variant_id != variant_id
            ):
                continue""",
        "test_default_switch_isolates_acks_and_rates_to_exact_head_ref",
    ),
    (
        "drop_merge_target_unused_check",
        """    def _ensure_merge_target_unused(self, owner_id: str, group_id: str, new_variant_id: str, new_skill_id: str) -> None:
        if self.owner_defaults.get((owner_id, group_id)) == new_variant_id:""",
        """    def _ensure_merge_target_unused(self, owner_id: str, group_id: str, new_variant_id: str, new_skill_id: str) -> None:
        return
        if self.owner_defaults.get((owner_id, group_id)) == new_variant_id:""",
        "test_variant_merge_refuses_existing_variant_or_skill_id_and_racing_proposals",
    ),
    (
        "drop_skill_digest_quarantine_check",
        """    def _is_quarantined(self, rec: SkillVersionRecord) -> bool:
        return rec.ref.digest in self.quarantined_digests or any(
            res.digest in self.quarantined_digests for res in rec.resources
        )""",
        """    def _is_quarantined(self, rec: SkillVersionRecord) -> bool:
        return any(res.digest in self.quarantined_digests for res in rec.resources)""",
        "test_quarantine_blocks_across_all_scopes_and_pins",
    ),
    (
        "drop_merge_output_exec_and_quarantine_check",
        """        if any(r.executable or r.command_reference for r in prop.merged_resources):
            raise BrainError(ErrorCode.INVALID_INPUT, "unactivated_scripted_resource")
        if compute_skill_closure_digests(prop.merged_resources) != prop.closure_resource_digests:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "merged_closure_mismatch")
        if compute_skill_version_digest(prop.new_skill_id, prop.merged_resources) != prop.merged_ref_digest:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "merged_resources_tampered")
        candidate_ref = SkillRef(
            skill_id=prop.new_skill_id,
            revision_epoch=self.restore_epoch,
            revision=1,
            digest=prop.merged_ref_digest,
        )
        self._check_merged_output_quarantined(
            prop.merged_ref_digest, prop.merged_resources, candidate_ref=candidate_ref
        )""",
        """        if compute_skill_version_digest(prop.new_skill_id, prop.merged_resources) != prop.merged_ref_digest:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "merged_resources_tampered")""",
        "test_approve_variant_merge_refuses_stale_quarantined_or_unsigned",
    ),
    (
        "drop_machine_id_from_forbidden_idents",
        """        for p in self.registered_principals.values():
            if p.owner_id == owner_id:
                idents.add(p.principal_id)
                idents.add(p.machine_id)""",
        """        for p in self.registered_principals.values():
            if p.owner_id == owner_id:
                idents.add(p.principal_id)""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_delivery_task_id_check",
        """            if (
                d_principal != principal.principal_id
                or d_repo != repo_id
                or task_id is None
                or d_task != task_id
                or skill_ref not in nominated
            ):""",
        """            if (
                d_principal != principal.principal_id
                or d_repo != repo_id
                or skill_ref not in nominated
            ):""",
        "test_delivery_no_longer_eligible_after_pin_change_and_explicit_read",
    ),
    (
        "reject_unsorted_wire_approval",
        """        if (
            sorted(approval.resource_digests, key=lambda d: d.name)
            != sorted(expected_resource_digests, key=lambda d: d.name)
            or approval.risk_level is not expected_risk_level
        ):""",
        """        if approval.resource_digests != expected_resource_digests or approval.risk_level is not expected_risk_level:""",
        "test_approval_wire_roundtrip_across_batch_merge_and_default_switch",
    ),
    (
        "keep_stale_project_head_after_promotion",
        """            head_key = (manifest.owner_id, rec.source_repo_id, rec.group_id, rec.variant_id)
            if self.project_heads.get(head_key) == rec.ref:
                del self.project_heads[head_key]""",
        """            _ = (manifest.owner_id, rec.source_repo_id)""",
        "test_unpinned_source_repo_receives_owner_default_switch_and_owner_head_updates",
    ),
    (
        "skip_merge_propose_precheck",
        """        self._require_operator(principal, owner_id)
        var_a, var_b = self._validate_merge_sources(
            owner_id, group_id, variant_a_ref, variant_b_ref, missing_as_not_found=True
        )""",
        """        var_a = self.skills.get(variant_a_ref)
        var_b = self.skills.get(variant_b_ref)
        if var_a is None or var_b is None:
            raise BrainError(ErrorCode.NOT_FOUND, "merge source variant not found")""",
        "test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined",
    ),
    (
        "stale_pin_beats_quarantine_on_delivery",
        """            if self._is_blocked(rec):
                return ReadSkillResult(
                    status="redacted",
                    skill_ref=skill_ref,
                    scope=rec.scope,
                    source_label=rec.source_label,
                    promoted=rec.promoted,
                    resources={},
                    read_mode=read_mode,
                )
            cand = self._candidate_for_group(principal.owner_id, repo_id, rec.group_id, include_dormant_pinned=True)
            if cand is None or cand.skill_ref != skill_ref:
                return ReadSkillResult(
                    status="no_longer_eligible",
                    skill_ref=skill_ref,
                    scope=rec.scope,
                    source_label=rec.source_label,
                    promoted=rec.promoted,
                    resources={},
                    read_mode=read_mode,
                )""",
        """            cand = self._candidate_for_group(principal.owner_id, repo_id, rec.group_id, include_dormant_pinned=True)
            if cand is None or cand.skill_ref != skill_ref:
                return ReadSkillResult(
                    status="no_longer_eligible",
                    skill_ref=skill_ref,
                    scope=rec.scope,
                    source_label=rec.source_label,
                    promoted=rec.promoted,
                    resources={},
                    read_mode=read_mode,
                )""",
        "test_delivery_no_longer_eligible_after_pin_change_and_explicit_read",
    ),
    (
        "drop_single_component_root_path_regex",
        r"""_ABS_POSIX_ROOT_RE = re.compile(
    rf"(?:^|(?<=[\s(\[\"'=,:`]))/(?!/)(?:{_POSIX_SEG_CHARS})(?:/?)(?=$|[\s)\]}}\"'.,;!?`:<>])"
)""",
        """_ABS_POSIX_ROOT_RE = re.compile(r"(?!x)x")""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_resource_filename_content_check",
        """    for res in resources:
        hits.extend(_scan_text_for_paths_and_idents(res.name, res.name, forbidden_identifiers))
        name_map[res.name] = res.name""",
        """    for res in resources:
        name_map[res.name] = res.name""",
        "test_project_content_gate_rejects_forbidden_resource_filenames",
    ),
    (
        "drop_read_ack_id_uniqueness_check",
        """            if ev.served_receipt_id in seen_receipts or ev.read_ack_id in seen_acks:
                continue""",
        """            if ev.served_receipt_id in seen_receipts:
                continue""",
        "test_default_switch_rejects_low_diversity_duplicate_ack_cross_epoch_and_inferior_success",
    ),
    (
        "drop_default_switch_script_metadata_check",
        """        cand_rec = self.skills.get(proposal.candidate_ref)
        if cand_rec is None or cand_rec.scope is not SkillScope.OWNER or cand_rec.status is not SkillStatus.ACTIVE:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "candidate_not_active_owner")
        if any(r.executable or r.command_reference for r in cand_rec.resources):
            raise BrainError(ErrorCode.INVALID_INPUT, "unactivated_scripted_resource")""",
        """        cand_rec = self.skills.get(proposal.candidate_ref)
        if cand_rec is None or cand_rec.scope is not SkillScope.OWNER or cand_rec.status is not SkillStatus.ACTIVE:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "candidate_not_active_owner")""",
        "test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable",
    ),
    (
        "drop_delivery_principal_check",
        """            if (
                d_principal != principal.principal_id
                or d_repo != repo_id
                or task_id is None
                or d_task != task_id
                or skill_ref not in nominated
            ):""",
        """            if (
                d_repo != repo_id
                or task_id is None
                or d_task != task_id
                or skill_ref not in nominated
            ):""",
        "test_delivery_no_longer_eligible_after_pin_change_and_explicit_read",
    ),
    (
        "drop_delivery_repo_check",
        """            if (
                d_principal != principal.principal_id
                or d_repo != repo_id
                or task_id is None
                or d_task != task_id
                or skill_ref not in nominated
            ):""",
        """            if (
                d_principal != principal.principal_id
                or task_id is None
                or d_task != task_id
                or skill_ref not in nominated
            ):""",
        "test_delivery_no_longer_eligible_after_pin_change_and_explicit_read",
    ),
    (
        "allow_refused_or_synthetic_delivery_usage",
        """    def _verify_receipt_binding(
        self, ev: SkillUsageEvent, usage_idx: int
    ) -> tuple[ServedReceiptRecord, SkillVersionRecord] | None:
        if usage_idx not in self.authenticated_usage_indices:
            return None
        if ev.channel != "mcp_delivery" or not ev.task_id.strip():
            return None
        if not ev.has_served_receipt or not ev.served_receipt_id or ev.delivery_id is None or not ev.principal_id:
            return None
        rcpt = self.issued_served_receipts.get(ev.served_receipt_id)
        if (
            rcpt is None
            or rcpt.read_mode != "delivery"
            or rcpt.delivery_id is None
            or rcpt.delivery_id != ev.delivery_id
            or rcpt.principal_id != ev.principal_id
            or rcpt.repo_id != ev.repo_id
            or rcpt.task_id != ev.task_id
            or rcpt.skill_ref != ev.skill_ref
            or usage_idx < rcpt.issued_after_usage_index
            or ev.observed_at < rcpt.served_at
        ):
            return None
        rp = self.repo_policies.get(ev.repo_id)
        if rp is None or rp.owner_id != ev.owner_id:
            return None
        rec = self.skills.get(ev.skill_ref)
        if (
            rec is None
            or rec.owner_id != ev.owner_id
            or rec.group_id != ev.group_id
            or rec.variant_id != ev.variant_id
            or rec.status is not SkillStatus.ACTIVE
            or self._is_blocked(rec)
        ):
            return None
        return rcpt, rec""",
        """    def _verify_receipt_binding(
        self, ev: SkillUsageEvent, usage_idx: int
    ) -> tuple[ServedReceiptRecord, SkillVersionRecord] | None:
        _ = usage_idx
        if ev.channel != "mcp_delivery" or not ev.task_id.strip():
            return None
        if not ev.has_served_receipt or not ev.served_receipt_id:
            return None
        rec = self.skills.get(ev.skill_ref)
        if rec is None:
            return None
        rcpt = self.issued_served_receipts.get(ev.served_receipt_id) or ServedReceiptRecord(
            ev.served_receipt_id,
            ev.delivery_id or "",
            ev.principal_id or "",
            ev.repo_id,
            ev.task_id,
            ev.skill_ref,
            0,
            ev.observed_at,
        )
        return rcpt, rec""",
        "test_refused_and_synthetic_delivery_reads_never_count_or_refresh_dormancy",
    ),
    (
        "drop_merge_propose_output_quarantine_check",
        """        merged_ref_digest = compute_skill_version_digest(req_skill_id, merged_tuple)
        self._check_merged_output_quarantined(merged_ref_digest, merged_tuple)""",
        """        merged_ref_digest = compute_skill_version_digest(req_skill_id, merged_tuple)""",
        "test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined",
    ),
    (
        "drop_default_switch_evidence_drift_check",
        """        if not live_eval.eligible or live_eval.proposal is None:
            raise BrainError(ErrorCode.REVISION_CONFLICT, f"threshold_no_longer_met:{live_eval.reason}")
        att = live_eval.proposal
        if (
            att.valid_read_ack_count != proposal.valid_read_ack_count
            or att.distinct_repos != proposal.distinct_repos
            or att.distinct_tasks != proposal.distinct_tasks
            or att.candidate_succeeded_count != proposal.candidate_succeeded_count
            or att.candidate_total_count != proposal.candidate_total_count
            or att.default_succeeded_count != proposal.default_succeeded_count
            or att.default_total_count != proposal.default_total_count
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "default_switch_evidence_drifted")""",
        """        if not live_eval.eligible or live_eval.proposal is None:
            raise BrainError(ErrorCode.REVISION_CONFLICT, f"threshold_no_longer_met:{live_eval.reason}")""",
        "test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable",
    ),
    (
        "drop_backtick_and_numeric_path_regex",
        r"""_ABS_POSIX_ROOT_RE = re.compile(
    rf"(?:^|(?<=[\s(\[\"'=,:`]))/(?!/)(?:{_POSIX_SEG_CHARS})(?:/?)(?=$|[\s)\]}}\"'.,;!?`:<>])"
)""",
        r"""_ABS_POSIX_ROOT_RE = re.compile(
    r"(?:^|(?<=[\s(\[\"'=,:]))/(?!/)[A-Za-z._-][A-Za-z0-9._-]*/?(?=$|[\s)\]}\"'.,;!?<>])"
)""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_unicode_and_dotted_numeric_path_regex",
        r"""_POSIX_SEG_CHARS = r"[\w\u0300-\u036f\u1dc0-\u1dff.%~+-]+"
_POSIX_LEFT_CHARS = frozenset("([\"'=,:`")
_ABS_POSIX_MULTI_RE = re.compile(
    rf"(?:^|(?<=[\s(\[\"'=,:`]))/(?!/)(?:{_POSIX_SEG_CHARS}/)+{_POSIX_SEG_CHARS}/?(?=$|[\s)\]}}\"'.,;!?`:<>])"
)
_ABS_POSIX_ROOT_RE = re.compile(
    rf"(?:^|(?<=[\s(\[\"'=,:`]))/(?!/)(?:{_POSIX_SEG_CHARS})(?:/?)(?=$|[\s)\]}}\"'.,;!?`:<>])"
)""",
        r"""_POSIX_SEG_CHARS = r"[A-Za-z0-9._-]+"
_POSIX_LEFT_CHARS = frozenset("([\"'=,:`")
_ABS_POSIX_MULTI_RE = re.compile(r"(?<![A-Za-z0-9_.:/<-])/(?:[A-Za-z0-9._-]+/)+[A-Za-z0-9._-]+")
_ABS_POSIX_ROOT_RE = re.compile(
    r"(?:^|(?<=[\s(\[\"'=,:`]))/(?!/)(?!\d+\.\d+)(?:[A-Za-z0-9._-]+)(?:/?)(?=$|[\s)\]}\"'.,;!?`<>])"
)""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "mark_only_head_dormant",
        """            if (now - last_active) >= threshold:
                for rec in self._variant_owner_records(o, g, v):
                    if rec.status is SkillStatus.ACTIVE:
                        self.skills[rec.ref] = replace(rec, status=SkillStatus.DORMANT)
                        transitioned.append(rec.ref)""",
        """            if (now - last_active) >= threshold:
                self.skills[head_ref] = replace(head_rec, status=SkillStatus.DORMANT)
                transitioned.append(head_ref)""",
        "test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant",
    ),
    (
        "swallow_unexpected_acl_errors",
        """                    if err.code is ErrorCode.QUARANTINED:
                        ev_acl[(ev_id, rid)] = "quarantined"
                    elif err.code is ErrorCode.NOT_FOUND:
                        ev_acl[(ev_id, rid)] = "not_found"
                    else:
                        raise""",
        """                    if err.code is ErrorCode.QUARANTINED:
                        ev_acl[(ev_id, rid)] = "quarantined"
                    else:
                        ev_acl[(ev_id, rid)] = "not_found\"""",
        "test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors",
    ),
    (
        "drop_ack_task_required",
        """        if ev.channel != "mcp_delivery" or not ev.task_id.strip():""",
        """        if ev.channel != "mcp_delivery":""",
        "test_default_switch_rejects_low_diversity_duplicate_ack_cross_epoch_and_inferior_success",
    ),
    (
        "collide_resource_digest_keys_with_skill_ref",
        """            flattened.append(ResourceDigest(f"item:{idx}:res:{res.name}", res.digest))""",
        """            flattened.append(ResourceDigest(f"item:{idx}:{res.name}", res.digest))""",
        "test_approval_wire_roundtrip_across_batch_merge_and_default_switch",
    ),
    (
        "collide_merge_and_default_resource_digest_keys",
        """    for res in proposal.closure_resource_digests:
        res_digests.append(ResourceDigest(f"merged:res:{res.name}", res.digest))""",
        """    for res in proposal.closure_resource_digests:
        res_digests.append(ResourceDigest(res.name, res.digest))""",
        "test_approval_wire_roundtrip_across_batch_merge_and_default_switch",
    ),
    (
        "collide_default_switch_resource_digest_keys",
        """    for res in proposal.candidate_closure_digests:
        res_digests.append(ResourceDigest(f"candidate:res:{res.name}", res.digest))""",
        """    for res in proposal.candidate_closure_digests:
        res_digests.append(ResourceDigest(res.name, res.digest))""",
        "test_approval_wire_roundtrip_across_batch_merge_and_default_switch",
    ),
    (
        "drop_receipt_binding_and_retroactive_check",
        """        rcpt = self.issued_served_receipts.get(ev.served_receipt_id)
        if (
            rcpt is None
            or rcpt.read_mode != "delivery"
            or rcpt.delivery_id is None
            or rcpt.delivery_id != ev.delivery_id
            or rcpt.principal_id != ev.principal_id
            or rcpt.repo_id != ev.repo_id
            or rcpt.task_id != ev.task_id
            or rcpt.skill_ref != ev.skill_ref
            or usage_idx < rcpt.issued_after_usage_index
            or ev.observed_at < rcpt.served_at
        ):
            return None""",
        """        rcpt = self.issued_served_receipts.get(ev.served_receipt_id)
        if rcpt is None:
            return None""",
        "test_delivery_read_issues_unique_receipt_one_to_one_and_blocks_retroactive_events",
    ),
    (
        "allow_receipt_dormancy_replay",
        """            if rcpt.served_receipt_id not in self.dormancy_refreshed_receipts:
                self.dormancy_refreshed_receipts.add(rcpt.served_receipt_id)
                key = (event.owner_id, event.group_id, event.variant_id)
                prev = self.variant_activity.get(key)
                if prev is None or rcpt.served_at > prev:
                    self.variant_activity[key] = rcpt.served_at""",
        """            if True:
                key = (event.owner_id, event.group_id, event.variant_id)
                self.variant_activity[key] = rcpt.served_at""",
        "test_delivery_read_issues_unique_receipt_one_to_one_and_blocks_retroactive_events",
    ),
    (
        "serve_dormant_preexisting_delivery_unpinned",
        """            cand = self._candidate_for_group(principal.owner_id, repo_id, rec.group_id, include_dormant_pinned=True)
            if cand is None or cand.skill_ref != skill_ref:""",
        """            cur_pin = self.repo_pins.get((principal.owner_id, repo_id, rec.group_id))
            if cur_pin is not None and cur_pin != skill_ref:""",
        "test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant",
    ),
    (
        "drop_signer_key_digest_check",
        """    if expected_digest is None or signer.key_digest != expected_digest:
        return False""",
        """    if expected_digest is None:
        return False""",
        "test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops",
    ),
    (
        "drop_signer_enrolled_pubkey_verify",
        """        pub_key = Ed25519PublicKey.from_public_bytes(wire[pos : pos + raw_len])
        pub_key.verify(signature, message.canonical_bytes())""",
        """        _ = wire[pos : pos + raw_len]""",
        "test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops",
    ),
    (
        "drop_deliveries_and_receipts_snapshot_check",
        """    assert after.deliveries == before.deliveries, "deliveries changed unexpectedly"
    assert after.issued_served_receipts == before.issued_served_receipts, "issued_served_receipts changed unexpectedly"
    assert after.dormancy_refreshed_receipts == before.dormancy_refreshed_receipts, (
        "dormancy_refreshed_receipts changed unexpectedly"
    )""",
        """    _ = (before.deliveries, after.deliveries)""",
        "test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors",
    ),
    (
        "drop_promotion_queue_reuse_sort",
        """        return sorted(
            eligible,
            key=lambda rec: (-rec.reuse_read_ack_count, rec.ref.skill_id, rec.ref.revision_epoch, rec.ref.revision),
        )""",
        """        return sorted(
            eligible,
            key=lambda rec: (rec.ref.skill_id, rec.ref.revision_epoch, rec.ref.revision),
        )""",
        "test_promotion_queue_orders_by_reuse_count_before_insertion_and_skill_id",
    ),
    (
        "drop_create_delivery_nomination_check",
        """            if ref not in nominated:
                raise BrainError(ErrorCode.INVALID_INPUT, f"skill_ref_not_nominated:{ref.skill_id}")""",
        """            _ = nominated""",
        "test_create_delivery_refuses_unnominated_cross_repo_superseded_or_dormant_refs",
    ),
    (
        "drop_usage_principal_check",
        """        rp = self.repo_policies.get(event.repo_id)
        auth_principal_id: str | None = (
            principal.principal_id
            if (
                principal is not None
                and bool(event.principal_id)
                and event.principal_id == principal.principal_id
                and self.registered_principals.get(principal.principal_id) == principal
                and principal.owner_id == event.owner_id
                and rp is not None
                and rp.owner_id == principal.owner_id
                and (principal.principal_id, event.repo_id) in self.grants
            )
            else None
        )""",
        """        auth_principal_id: str | None = event.principal_id""",
        "test_usage_authenticates_principal_and_uses_server_served_at_for_dormancy",
    ),
    (
        "use_caller_observed_at_for_dormancy",
        """            if rcpt.served_receipt_id not in self.dormancy_refreshed_receipts:
                self.dormancy_refreshed_receipts.add(rcpt.served_receipt_id)
                key = (event.owner_id, event.group_id, event.variant_id)
                prev = self.variant_activity.get(key)
                if prev is None or rcpt.served_at > prev:
                    self.variant_activity[key] = rcpt.served_at""",
        """            key = (event.owner_id, event.group_id, event.variant_id)
            prev = self.variant_activity.get(key)
            if prev is None or event.observed_at > prev:
                self.variant_activity[key] = event.observed_at""",
        "test_usage_authenticates_principal_and_uses_server_served_at_for_dormancy",
    ),
    (
        "drop_project_reuse_ack_increment",
        """                self.consumed_project_ack_receipts.add(rcpt.served_receipt_id)
                self.consumed_project_ack_ids.add(event.read_ack_id)
                self.skills[rec.ref] = replace(rec, reuse_read_ack_count=rec.reuse_read_ack_count + 1)""",
        """                _ = (rcpt, event)""",
        "test_promotion_queue_tracks_verified_project_read_acks_via_record_usage",
    ),
    (
        "drop_threshold_config_positive_bounds",
        """def _require_strict_positive_int(val: object, *, label: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < 1:
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid threshold {label}")
    return val""",
        """def _require_strict_positive_int(val: object, *, label: str) -> int:
    _ = label
    return int(val)  # type: ignore[arg-type]""",
        "test_default_threshold_config_bounds_and_apply_enforces_live_store_policy",
    ),
    (
        "drop_evaluate_and_apply_live_threshold_policy_check",
        """        if not self._is_threshold_config_compatible(eff_cfg, live_cfg):
            return _fail("threshold_below_store_policy")""",
        """        _ = live_cfg""",
        "test_default_threshold_config_bounds_and_apply_enforces_live_store_policy",
    ),
    (
        "drop_apply_live_threshold_policy_check",
        """        if not self._is_threshold_config_compatible(proposal.threshold_config, self.default_threshold_config):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "threshold_policy_changed")""",
        """        _ = proposal.threshold_config""",
        "test_default_threshold_config_bounds_and_apply_enforces_live_store_policy",
    ),
    (
        "drop_multi_segment_trailing_slash_regex",
        r"""_ABS_POSIX_MULTI_RE = re.compile(
    rf"(?:^|(?<=[\s(\[\"'=,:`]))/(?!/)(?:{_POSIX_SEG_CHARS}/)+{_POSIX_SEG_CHARS}/?(?=$|[\s)\]}}\"'.,;!?`:<>])"
)""",
        r"""_ABS_POSIX_MULTI_RE = re.compile(
    rf"(?:^|(?<=[\s(\[\"'=,:`]))/(?!/)(?:{_POSIX_SEG_CHARS}/)+{_POSIX_SEG_CHARS}(?=$|[\s)\]}}\"'.,;!?`:<>])"
)""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_authority_and_seq_snapshot_check",
        """    assert after.authenticated_usage_indices == before.authenticated_usage_indices, (
        "authenticated_usage_indices changed unexpectedly"
    )
    assert after.admitted_owner_delivery_indices == before.admitted_owner_delivery_indices, (
        "admitted_owner_delivery_indices changed unexpectedly"
    )
    assert after.recorded_usage_event_keys == before.recorded_usage_event_keys, (
        "recorded_usage_event_keys changed unexpectedly"
    )
    assert after.delivery_seq == before.delivery_seq, "delivery_seq changed unexpectedly"
    assert after.receipt_seq == before.receipt_seq, "receipt_seq changed unexpectedly\"""",
        """    assert after.authenticated_usage_indices == before.authenticated_usage_indices, (
        "authenticated_usage_indices changed unexpectedly"
    )""",
        "test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors",
    ),
    (
        "drop_signer_sk_channel_pair_check",
        """    is_sk = key_type.startswith("sk-")
    if is_sk != (signer.channel in (ApprovalChannel.SSH_SK, ApprovalChannel.SSH_SK_VERIFIED)):
        return None""",
        """    _ = key_type""",
        "test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops",
    ),
    (
        "allow_superseded_delivery_retry_post_restore",
        """            cand = self._candidate_for_group(principal.owner_id, repo_id, rec.group_id, include_dormant_pinned=True)
            if cand is None or cand.skill_ref != skill_ref:""",
        """            cur_pin = self.repo_pins.get((principal.owner_id, repo_id, rec.group_id))
            if (cur_pin is not None and cur_pin != skill_ref) or (
                cur_pin is None and rec.status is not SkillStatus.ACTIVE
            ):""",
        "test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant",
    ),
    (
        "allow_pre_promotion_project_read_ack",
        """        if (
            rcpt.issued_scope is SkillScope.OWNER
            and rcpt.issued_status is SkillStatus.ACTIVE
            and rec.scope is SkillScope.OWNER
        ):
            self.admitted_owner_delivery_indices.add(usage_idx)""",
        """        if rec.scope is SkillScope.OWNER:
            self.admitted_owner_delivery_indices.add(usage_idx)""",
        "test_pre_promotion_project_and_dormant_receipts_never_promote_or_requalify",
    ),
    (
        "allow_cross_variant_ack_id_reuse",
        """        for usage_idx, ev in enumerate(self.usage_events):
            if (
                usage_idx not in self.admitted_owner_delivery_indices
                or not ev.has_read_ack
                or not ev.served_receipt_id
                or not ev.read_ack_id
            ):
                continue
            if ev.served_receipt_id in seen_receipts or ev.read_ack_id in seen_acks:
                continue
            seen_receipts.add(ev.served_receipt_id)
            seen_acks.add(ev.read_ack_id)
            if (
                ev.owner_id != owner_id
                or ev.group_id != group_id
                or ev.variant_id != variant_id
                or ev.skill_ref != head_ref
            ):
                continue""",
        """        for usage_idx, ev in enumerate(self.usage_events):
            if (
                ev.owner_id != owner_id
                or ev.group_id != group_id
                or ev.variant_id != variant_id
                or ev.skill_ref != head_ref
            ):
                continue
            if (
                usage_idx not in self.admitted_owner_delivery_indices
                or not ev.has_read_ack
                or not ev.served_receipt_id
                or not ev.read_ack_id
            ):
                continue
            if ev.served_receipt_id in seen_receipts or ev.read_ack_id in seen_acks:
                continue
            seen_receipts.add(ev.served_receipt_id)
            seen_acks.add(ev.read_ack_id)""",
        "test_pre_promotion_project_and_dormant_receipts_never_promote_or_requalify",
    ),
    (
        "drop_issuance_dormancy_refresh",
        """        if (
            read_mode == "delivery"
            and rec.scope is SkillScope.OWNER
            and rec.status is SkillStatus.ACTIVE
        ):
            self.dormancy_refreshed_receipts.add(served_receipt_id)
            key = (rec.owner_id, rec.group_id, rec.variant_id)
            prev = self.variant_activity.get(key)
            if prev is None or served_at > prev:
                self.variant_activity[key] = served_at""",
        """        _ = served_at""",
        "test_delivery_served_receipt_refreshes_dormancy_on_issuance_and_explicit_receipt_isolation",
    ),
    (
        "allow_explicit_receipt_as_delivery",
        """        if (
            rcpt is None
            or rcpt.read_mode != "delivery"
            or rcpt.delivery_id is None
            or rcpt.delivery_id != ev.delivery_id
            or rcpt.principal_id != ev.principal_id
            or rcpt.repo_id != ev.repo_id
            or rcpt.task_id != ev.task_id
            or rcpt.skill_ref != ev.skill_ref
            or usage_idx < rcpt.issued_after_usage_index
            or ev.observed_at < rcpt.served_at
        ):""",
        """        if (
            rcpt is None
            or rcpt.principal_id != ev.principal_id
            or rcpt.repo_id != ev.repo_id
            or rcpt.skill_ref != ev.skill_ref
            or usage_idx < rcpt.issued_after_usage_index
            or ev.observed_at < rcpt.served_at
        ):""",
        "test_delivery_served_receipt_refreshes_dormancy_on_issuance_and_explicit_receipt_isolation",
    ),
    (
        "reject_stricter_caller_threshold_policy",
        """        if not self._is_threshold_config_compatible(proposal.threshold_config, self.default_threshold_config):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "threshold_policy_changed")""",
        """        if proposal.threshold_config != self.default_threshold_config:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "threshold_policy_changed")""",
        "test_stricter_default_threshold_config_than_store_policy_succeeds_on_evaluate_and_apply",
    ),
    (
        "drop_skill_revocation_check",
        """    def _is_revoked(self, rec: SkillVersionRecord) -> bool:
        return rec.ref in self.revoked_skill_refs or rec.ref.digest in self.revoked_skill_digests""",
        """    def _is_revoked(self, rec: SkillVersionRecord) -> bool:
        _ = rec
        return False""",
        "test_skill_revocation_redacts_across_all_scopes_pins_and_flows",
    ),
    (
        "drop_markdown_emphasis_angle_path_regex",
        """def _block_has_abs_posix_path(block: str, *, _depth: int = 0) -> bool:
    if _depth > _MAX_WRAPPER_PASSES:
        return True
    if _has_raw_abs_posix(block):
        return True
    cur = block""",
        """def _block_has_abs_posix_path(block: str, *, _depth: int = 0) -> bool:
    _ = _depth
    if _has_raw_abs_posix(block):
        return True
    return False
    cur = block""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_project_has_read_ack_check",
        """            if (
                event.repo_id == rec.source_repo_id
                and proj_head == rec.ref
                and event.has_read_ack
                and event.read_ack_id
                and event.task_succeeded""",
        """            if (
                event.repo_id == rec.source_repo_id
                and proj_head == rec.ref
                and event.read_ack_id
                and event.task_succeeded""",
        "test_promotion_queue_tracks_verified_project_read_acks_via_record_usage",
    ),
    (
        "drop_project_head_match_check",
        """            if (
                event.repo_id == rec.source_repo_id
                and proj_head == rec.ref
                and event.has_read_ack
                and event.read_ack_id
                and event.task_succeeded""",
        """            if (
                event.repo_id == rec.source_repo_id
                and event.has_read_ack
                and event.read_ack_id
                and event.task_succeeded""",
        "test_promotion_queue_tracks_verified_project_read_acks_via_record_usage",
    ),
    (
        "drop_missing_skill_ref_check",
        """        if skill_ref is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "missing_skill_ref")""",
        """        if skill_ref is None:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")""",
        "test_delivery_no_longer_eligible_after_pin_change_and_explicit_read",
    ),
    (
        "allow_dormant_time_usage_after_restore",
        """        for usage_idx, ev in enumerate(self.usage_events):
            if (
                usage_idx not in self.admitted_owner_delivery_indices
                or not ev.has_read_ack
                or not ev.served_receipt_id
                or not ev.read_ack_id
            ):""",
        """        for usage_idx, ev in enumerate(self.usage_events):
            if (
                self._verify_receipt_binding(ev, usage_idx) is None
                or not ev.has_read_ack
                or not ev.served_receipt_id
                or not ev.read_ack_id
            ):""",
        "test_dormant_time_usage_stays_unadmitted_and_revoked_ack_id_stays_blocked",
    ),
    (
        "drop_revoked_ack_id_retention",
        """            if ev.served_receipt_id in seen_receipts or ev.read_ack_id in seen_acks:
                continue
            seen_receipts.add(ev.served_receipt_id)
            seen_acks.add(ev.read_ack_id)""",
        """            ev_rec = self.skills.get(ev.skill_ref)
            if ev_rec is None or ev_rec.status is not SkillStatus.ACTIVE or self._is_blocked(ev_rec):
                continue
            if ev.served_receipt_id in seen_receipts or ev.read_ack_id in seen_acks:
                continue
            seen_receipts.add(ev.served_receipt_id)
            seen_acks.add(ev.read_ack_id)""",
        "test_dormant_time_usage_stays_unadmitted_and_revoked_ack_id_stays_blocked",
    ),
    (
        "drop_revoked_skill_digest_check",
        """    def _is_revoked(self, rec: SkillVersionRecord) -> bool:
        return rec.ref in self.revoked_skill_refs or rec.ref.digest in self.revoked_skill_digests""",
        """    def _is_revoked(self, rec: SkillVersionRecord) -> bool:
        return rec.ref in self.revoked_skill_refs""",
        "test_skill_revocation_redacts_across_all_scopes_pins_and_flows",
    ),
    (
        "drop_restore_dormant_quarantine_check",
        """        records = self._variant_owner_records(owner_id, group_id, variant_id)
        dormant_records = [rec for rec in records if rec.status is SkillStatus.DORMANT]
        for rec in dormant_records:
            if self._is_blocked(rec):
                raise BrainError(ErrorCode.QUARANTINED, "skill_revoked_or_quarantined")""",
        """        records = self._variant_owner_records(owner_id, group_id, variant_id)
        dormant_records = [rec for rec in records if rec.status is SkillStatus.DORMANT]""",
        "test_restore_dormant_variant_refuses_revoked_quarantined_or_restricted_lineage",
    ),
    (
        "drop_tilde_from_posix_seg_chars",
        r'_POSIX_SEG_CHARS = r"[\w\u0300-\u036f\u1dc0-\u1dff.%~+-]+"',
        r'_POSIX_SEG_CHARS = r"[\w\u0300-\u036f\u1dc0-\u1dff.%+-]+"',
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "reject_clean_relative_glob_via_star_lookbehind",
        r"""_POSIX_LEFT_CHARS = frozenset("([\"'=,:`")
_ABS_POSIX_MULTI_RE = re.compile(
    rf"(?:^|(?<=[\s(\[\"'=,:`]))/(?!/)(?:{_POSIX_SEG_CHARS}/)+{_POSIX_SEG_CHARS}/?(?=$|[\s)\]}}\"'.,;!?`:<>])"
)
_ABS_POSIX_ROOT_RE = re.compile(
    rf"(?:^|(?<=[\s(\[\"'=,:`]))/(?!/)(?:{_POSIX_SEG_CHARS})(?:/?)(?=$|[\s)\]}}\"'.,;!?`:<>])"
)""",
        r"""_POSIX_LEFT_CHARS = frozenset("([\"'=,:`*")
_ABS_POSIX_MULTI_RE = re.compile(
    rf"(?:^|(?<=[\s(\[\"'=,:`]))/(?!/)(?:{_POSIX_SEG_CHARS}/)+{_POSIX_SEG_CHARS}/?(?=$|[\s)\]}}\"'.,;!?`:<>])"
)
_ABS_POSIX_ROOT_RE = re.compile(
    rf"(?:^|(?<=[\s(\[\"'=,:`*]))/(?!/)(?:{_POSIX_SEG_CHARS})(?:/?)(?=$|[\s)\]}}\"'.,;!?`:<>*])"
)""",
        "test_project_content_gate_allows_clean_relative_paths",
    ),
    (
        "bind_multi_delivery_receipt_to_first_ref",
        """        self.issued_served_receipts[served_receipt_id] = ServedReceiptRecord(
            served_receipt_id=served_receipt_id,
            delivery_id=delivery_id,
            principal_id=principal.principal_id,
            repo_id=repo_id,
            task_id=task_id,
            skill_ref=skill_ref,""",
        """        bound_ref = self.deliveries[delivery_id][3][0] if delivery_id is not None else skill_ref
        self.issued_served_receipts[served_receipt_id] = ServedReceiptRecord(
            served_receipt_id=served_receipt_id,
            delivery_id=delivery_id,
            principal_id=principal.principal_id,
            repo_id=repo_id,
            task_id=task_id,
            skill_ref=bound_ref,""",
        "test_delivery_no_longer_eligible_after_pin_change_and_explicit_read",
    ),
    (
        "drop_event_id_dedup_on_usage",
        """            if dedup_key in self.recorded_usage_event_keys:
                return
            self.recorded_usage_event_keys.add(dedup_key)""",
        """            self.recorded_usage_event_keys.add(dedup_key)""",
        "test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project",
    ),
    (
        "drop_restricted_lineage_on_get_artifact",
        """            if self._is_blocked(rec):
                return ReadSkillResult(
                    status="redacted",
                    skill_ref=skill_ref,
                    scope=rec.scope,
                    source_label=rec.source_label,
                    promoted=rec.promoted,
                    resources={},
                    read_mode=read_mode,
                )
            cand = self._candidate_for_group(principal.owner_id, repo_id, rec.group_id, include_dormant_pinned=True)
            if cand is None or cand.skill_ref != skill_ref:
                return ReadSkillResult(
                    status="no_longer_eligible",
                    skill_ref=skill_ref,
                    scope=rec.scope,
                    source_label=rec.source_label,
                    promoted=rec.promoted,
                    resources={},
                    read_mode=read_mode,
                )
        if self._is_blocked(rec):""",
        """            if self._is_quarantined_or_revoked(rec):
                return ReadSkillResult(
                    status="redacted",
                    skill_ref=skill_ref,
                    scope=rec.scope,
                    source_label=rec.source_label,
                    promoted=rec.promoted,
                    resources={},
                    read_mode=read_mode,
                )
            cand = self._candidate_for_group(principal.owner_id, repo_id, rec.group_id, include_dormant_pinned=True)
            if cand is None or cand.skill_ref != skill_ref:
                return ReadSkillResult(
                    status="no_longer_eligible",
                    skill_ref=skill_ref,
                    scope=rec.scope,
                    source_label=rec.source_label,
                    promoted=rec.promoted,
                    resources={},
                    read_mode=read_mode,
                )
        if self._is_quarantined_or_revoked(rec):""",
        "test_restricted_lineage_blocks_reads_deliveries_search_and_queue",
    ),
    (
        "validate_rejected_revision_on_restore",
        """        for rec in dormant_records:
            if self._is_blocked(rec):
                raise BrainError(ErrorCode.QUARANTINED, "skill_revoked_or_quarantined")""",
        """        for rec in records:
            if self._is_blocked(rec):
                raise BrainError(ErrorCode.QUARANTINED, "skill_revoked_or_quarantined")""",
        "test_restore_dormant_variant_refuses_revoked_quarantined_or_restricted_lineage",
    ),
    (
        "drop_combined_bold_italic_underscore_regex",
        r"""_PAIRED_INLINE_SPECS: tuple[tuple[str, re.Pattern[str], re.Pattern[str], re.Pattern[str]], ...] = (
    _compile_inline_spec("***", "*", r"\s(\[\"'=,:<>~", r"\s)\]}}\"'.,;!?:<>~"),
    _compile_inline_spec("**", "*", r"\s(\[\"'=,:<>~", r"\s)\]}}\"'.,;!?:<>~"),
    _compile_inline_spec("*", "*", r"\s(\[\"'=,:<>~", r"\s)\]}}\"'.,;!?:<>~"),
    _compile_inline_spec("___", "_", r"\s(\[\"'=,:<>~*", r"\s)\]}}\"'.,;!?:<>~*"),
    _compile_inline_spec("__", "_", r"\s(\[\"'=,:<>~*", r"\s)\]}}\"'.,;!?:<>~*"),
    _compile_inline_spec("_", "_", r"\s(\[\"'=,:<>~*", r"\s)\]}}\"'.,;!?:<>~*"),
    _compile_inline_spec("~~", "~", r"\s(\[\"'=,:<>_*", r"\s)\]}}\"'.,;!?:<>_*"),
)""",
        r"""_PAIRED_INLINE_SPECS: tuple[tuple[str, re.Pattern[str], re.Pattern[str], re.Pattern[str]], ...] = (
    _compile_inline_spec("**", "*", r"\s(\[\"'=,:<>~", r"\s)\]}}\"'.,;!?:<>~"),
    _compile_inline_spec("*", "*", r"\s(\[\"'=,:<>~", r"\s)\]}}\"'.,;!?:<>~"),
    _compile_inline_spec("~~", "~", r"\s(\[\"'=,:<>_*", r"\s)\]}}\"'.,;!?:<>_*"),
)""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "allow_paired_star_cross_prose_glob",
        """        elif can_close and stack:
            o_start, o_end = stack.pop()""",
        """        elif can_close and stack:
            o_start, o_end = stack.pop(0)""",
        "test_project_content_gate_allows_clean_relative_paths",
    ),
    (
        "allow_channel_change_bypass_event_id_lock",
        """        if auth_principal_id is not None:
            dedup_key = (event.owner_id, event.repo_id, auth_principal_id, event.event_id)
            if dedup_key in self.recorded_usage_event_keys:
                return
            self.recorded_usage_event_keys.add(dedup_key)
        usage_idx = len(self.usage_events)
        self.usage_events.append(event)
        if event.channel != "mcp_delivery" or auth_principal_id is None:
            return""",
        """        if event.channel != "mcp_delivery" or auth_principal_id is None:
            self.usage_events.append(event)
            return
        dedup_key = (event.owner_id, event.repo_id, auth_principal_id, event.event_id)
        if dedup_key in self.recorded_usage_event_keys:
            return
        self.recorded_usage_event_keys.add(dedup_key)
        usage_idx = len(self.usage_events)
        self.usage_events.append(event)""",
        "test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project",
    ),
    (
        "lock_event_id_globally_without_identity_scope",
        """            dedup_key = (event.owner_id, event.repo_id, auth_principal_id, event.event_id)
            if dedup_key in self.recorded_usage_event_keys:
                return""",
        """            dedup_key = (event.owner_id, event.repo_id, auth_principal_id, event.event_id)
            if any(k[3] == event.event_id for k in self.recorded_usage_event_keys):
                return""",
        "test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project",
    ),
    (
        "drop_lineage_evidence_digest_and_scope_binding",
        """            if lin.source.kind == "evidence":
                ev = self.evidences.get(lin.source.id)
                if (
                    ev is None
                    or lin.source.id in self.revoked_evidence_ids
                    or ev.owner_id != lin.owner_id
                    or ev.repo_id != lin.repo_id
                    or ev.kind != lin.source.kind
                    or ev.digest != lin.source.digest
                    or ev.digest in self.quarantined_digests
                ):
                    return True""",
        """            if lin.source.kind == "evidence":
                if lin.source.id in self.revoked_evidence_ids or lin.source.id not in self.evidences:
                    return True""",
        "test_restricted_lineage_blocks_reads_deliveries_search_and_queue",
    ),
    (
        "drop_nested_balanced_bold_stack",
        """        if can_open and not can_close:
            stack.append((start, end))""",
        """        if can_open and not can_close:
            stack.clear()
            stack.append((start, end))""",
        "test_project_content_gate_allows_clean_relative_paths",
    ),
    (
        "drop_live_repo_owner_check_on_usage",
        """                and principal.owner_id == event.owner_id
                and rp is not None
                and rp.owner_id == principal.owner_id
                and (principal.principal_id, event.repo_id) in self.grants""",
        """                and principal.owner_id == event.owner_id
                and (principal.principal_id, event.repo_id) in self.grants""",
        "test_record_usage_verifies_live_repo_ownership_and_prevents_stale_grant_replay_squat",
    ),
    (
        "drop_register_repo_grant_pruning",
        """        validated_checkouts = [require_opaque_id(cid, label="checkout_id") for cid in checkout_ids]
        next_grants = {
            (pid, rid)
            for pid, rid in self.grants
            if rid != policy.repo_id
            or (
                (reg := self.registered_principals.get(pid)) is not None
                and reg.owner_id == policy.owner_id
            )
        }""",
        """        validated_checkouts = [require_opaque_id(cid, label="checkout_id") for cid in checkout_ids]
        next_grants = set(self.grants)""",
        "test_record_usage_verifies_live_repo_ownership_and_prevents_stale_grant_replay_squat",
    ),
    (
        "pair_inline_wrappers_across_blocks",
        """def _has_abs_posix_path(text: str, *, _depth: int = 0) -> bool:
    if _depth > _MAX_WRAPPER_PASSES:
        return True
    return any(_block_has_abs_posix_path(block, _depth=_depth) for block in _iter_inline_blocks(text))""",
        """def _has_abs_posix_path(text: str, *, _depth: int = 0) -> bool:
    return _block_has_abs_posix_path(text, _depth=_depth)""",
        "test_project_content_gate_allows_clean_relative_paths",
    ),
    (
        "fail_open_at_wrapper_nesting_limit",
        """                        if not self_close and tag not in _HTML_VOID_TAGS:
                            open_depth += 1
                            if open_depth > _MAX_WRAPPER_PASSES:
                                return "", True, True""",
        """                        if not self_close and tag not in _HTML_VOID_TAGS:
                            open_depth += 1
                            if open_depth > _MAX_WRAPPER_PASSES:
                                return "", False, True""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_quote_prefix_stripping",
        """    if ch == ">":
        n_idx, n_col, n_virt = nonws_idx + 1, nonws_col + 1, 0""",
        """    if False and ch == ">":
        n_idx, n_col, n_virt = nonws_idx + 1, nonws_col + 1, 0""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "flush_on_every_blockquote_line",
        """        current.append(_slice_from_cursor(raw_line, idx, virt_sp))
    _flush()""",
        """        if any(k == "quote" for k, _, _ in containers):
            _flush()
        current.append(_slice_from_cursor(raw_line, idx, virt_sp))
    _flush()""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_blockquote_depth_boundary_flush",
        """        if new_containers:
            if not all_matched:
                _trim_containers(matched)
            _flush()
            nonws_idx, ws_cols, _ = _measure_ws(raw_line, idx, col, virt_sp)""",
        """        if new_containers:
            if not all_matched:
                _trim_containers(matched)
            nonws_idx, ws_cols, _ = _measure_ws(raw_line, idx, col, virt_sp)""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "drop_indented_list_block_split",
        """    nonws_idx, ws_cols, nonws_col = _measure_ws(line, idx, col, virt_sp)
    n = len(line)
    if nonws_idx >= n or ws_cols > 3:
        return None""",
        """    nonws_idx, ws_cols, nonws_col = _measure_ws(line, idx, col, virt_sp)
    n = len(line)
    if nonws_idx >= n or ws_cols > 3 or (col > 0 and line[nonws_idx] != ">"):
        return None""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "drop_setext_heading_block_boundary",
        """        if _is_setext_or_hr(
            raw_line,
            start=idx,
            col=col,
            virt_sp=virt_sp,
            allow_setext=all_matched and in_paragraph and not new_containers,
        ):
            if not all_matched:
                _trim_containers(matched)
            _flush()
            continue""",
        """        if _is_setext_or_hr(
            raw_line,
            start=idx,
            col=col,
            virt_sp=virt_sp,
            allow_setext=all_matched and in_paragraph and not new_containers,
        ):
            pass""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "drop_html_attr_posix_scan",
        """                        attrs = raw_rest[:-1] if self_close else raw_rest
                        if attrs and _html_attrs_have_abs_posix(attrs, _depth=_depth + 1):
                            return "", True, True""",
        """                        attrs = raw_rest[:-1] if self_close else raw_rest
                        _ = attrs""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_inline_tag_open_start_posix_check",
        """                        if tag in _HTML_BLOCK_OR_VOID_TAGS or self_close:
                            effective_sep_before = True
                        elif lt == prev_open_end:
                            effective_sep_before = prev_open_sep
                        elif lt == prev_close_end:
                            effective_sep_before = True
                        else:
                            effective_sep_before = lt in sep_before
                        if (effective_sep_before or (gt_open + 1) in sep_after) and _starts_with_abs_posix(
                            block, gt_open + 1
                        ):
                            return "", True, True""",
        """                        if tag in _HTML_BLOCK_OR_VOID_TAGS or self_close:
                            effective_sep_before = True
                        elif lt == prev_open_end:
                            effective_sep_before = prev_open_sep
                        elif lt == prev_close_end:
                            effective_sep_before = True
                        else:
                            effective_sep_before = lt in sep_before""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "insert_phantom_space_on_inline_html_tags",
        """                        if tag in _HTML_BLOCK_OR_VOID_TAGS or effective_sep_before or (gt_open + 1) in sep_after:
                            chunks.append(" ")""",
        """                        chunks.append(" ")""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "mutate_register_repo_before_checkout_validation",
        """        validated_checkouts = [require_opaque_id(cid, label="checkout_id") for cid in checkout_ids]
        next_grants = {
            (pid, rid)
            for pid, rid in self.grants
            if rid != policy.repo_id
            or (
                (reg := self.registered_principals.get(pid)) is not None
                and reg.owner_id == policy.owner_id
            )
        }
        next_principals = dict(self.registered_principals)
        for p in principals:
            if p.owner_id == policy.owner_id:
                next_grants.add((p.principal_id, policy.repo_id))
                next_principals[p.principal_id] = p
        self.repo_policies[policy.repo_id] = policy
        self.grants = next_grants
        self.registered_principals = next_principals
        self.checkout_ids.update(validated_checkouts)""",
        """        next_grants = {
            (pid, rid)
            for pid, rid in self.grants
            if rid != policy.repo_id
            or (
                (reg := self.registered_principals.get(pid)) is not None
                and reg.owner_id == policy.owner_id
            )
        }
        next_principals = dict(self.registered_principals)
        for p in principals:
            if p.owner_id == policy.owner_id:
                next_grants.add((p.principal_id, policy.repo_id))
                next_principals[p.principal_id] = p
        self.repo_policies[policy.repo_id] = policy
        self.grants = next_grants
        self.registered_principals = next_principals
        validated_checkouts = [require_opaque_id(cid, label="checkout_id") for cid in checkout_ids]
        self.checkout_ids.update(validated_checkouts)""",
        "test_register_repo_failure_keeps_policies_grants_principals_and_checkouts_unchanged",
    ),
    (
        "drop_lazy_blockquote_continuation",
        """        if not all_matched and not current:
            _trim_containers(matched)""",
        """        if not all_matched:
            _trim_containers(matched)
            _flush()""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_fence_info_string_scan",
        """                if info.strip(" \\t"):
                    blocks.append(info)
                open_fence = (marker[0], len(marker), len(containers))""",
        """                _ = info
                open_fence = (marker[0], len(marker), len(containers))""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_quoted_gt_in_html_tag_scanner",
        """        if ch not in unclosed_quotes:
            quote = ch
        pos = m.end()""",
        """        pos = m.end()""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "shrink_html_void_tags_to_minimal_four",
        """_HTML_VOID_TAGS = frozenset({
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
})""",
        """_HTML_VOID_TAGS = frozenset({"br", "hr", "img", "wbr"})""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "drop_markdown_html_boundary_punctuation",
        r"""_PAIRED_INLINE_SPECS: tuple[tuple[str, re.Pattern[str], re.Pattern[str], re.Pattern[str]], ...] = (
    _compile_inline_spec("***", "*", r"\s(\[\"'=,:<>~", r"\s)\]}}\"'.,;!?:<>~"),
    _compile_inline_spec("**", "*", r"\s(\[\"'=,:<>~", r"\s)\]}}\"'.,;!?:<>~"),
    _compile_inline_spec("*", "*", r"\s(\[\"'=,:<>~", r"\s)\]}}\"'.,;!?:<>~"),
    _compile_inline_spec("___", "_", r"\s(\[\"'=,:<>~*", r"\s)\]}}\"'.,;!?:<>~*"),
    _compile_inline_spec("__", "_", r"\s(\[\"'=,:<>~*", r"\s)\]}}\"'.,;!?:<>~*"),
    _compile_inline_spec("_", "_", r"\s(\[\"'=,:<>~*", r"\s)\]}}\"'.,;!?:<>~*"),
    _compile_inline_spec("~~", "~", r"\s(\[\"'=,:<>_*", r"\s)\]}}\"'.,;!?:<>_*"),
)""",
        r"""_PAIRED_INLINE_SPECS: tuple[tuple[str, re.Pattern[str], re.Pattern[str], re.Pattern[str]], ...] = (
    _compile_inline_spec("***", "*", r"\s(\[\"'=,:<~", r"\s)\]}}\"'.,;!?:>~"),
    _compile_inline_spec("**", "*", r"\s(\[\"'=,:<~", r"\s)\]}}\"'.,;!?:>~"),
    _compile_inline_spec("*", "*", r"\s(\[\"'=,:<~", r"\s)\]}}\"'.,;!?:>~"),
    _compile_inline_spec("___", "_", r"\s(\[\"'=,:<~*", r"\s)\]}}\"'.,;!?:>~*"),
    _compile_inline_spec("__", "_", r"\s(\[\"'=,:<~*", r"\s)\]}}\"'.,;!?:>~*"),
    _compile_inline_spec("_", "_", r"\s(\[\"'=,:<~*", r"\s)\]}}\"'.,;!?:>~*"),
    _compile_inline_spec("~~", "~", r"\s(\[\"'=,:<*_", r"\s)\]}}\"'.,;!?:>*_"),
)""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "restore_unconditional_inline_tag_start_posix_check",
        """                        if (effective_sep_before or (gt_open + 1) in sep_after) and _starts_with_abs_posix(
                            block, gt_open + 1
                        ):
                            return "", True, True""",
        """                        if _starts_with_abs_posix(block, gt_open + 1):
                            return "", True, True""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "drop_html_comment_posix_scan",
        """        if block.startswith("<!--", lt):
            end_c = (
                block.find("-->", lt + 4, last_comment_end + 3)
                if last_comment_end != -1 and lt + 4 <= last_comment_end
                else -1
            )
            if end_c != -1:
                if _has_abs_posix_path(block[lt + 4 : end_c], _depth=_depth + 1) or _starts_with_abs_posix(
                    block, end_c + 3
                ):
                    return "", True, True
                prev_open_end = -1
                prev_close_end = end_c + 3
                chunks.append(" ")
                cursor = end_c + 3
                html_changed = True
                continue""",
        """        _ = block.startswith("<!--", lt)""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "use_backtracking_setext_hr_regex",
        """def _is_setext_or_hr(
    line: str,
    *,
    start: int = 0,
    col: int = 0,
    virt_sp: int = 0,
    allow_setext: bool = True,
) -> bool:
    \"\"\"Detect Setext underlines and thematic breaks in strict O(N) using visual tab-stop indentation.\"\"\"
    nonws_idx, ws_cols, _ = _measure_ws(line, start, col, virt_sp)
    n = len(line)
    if ws_cols > 3 or nonws_idx >= n:
        return False
    ch = line[nonws_idx]
    if ch not in ("=", "*", "-", "_"):
        return False
    count_ch = 0
    seen_ws = False
    pure_run = True
    i = nonws_idx
    while i < n:
        c = line[i]
        if c == ch:
            if seen_ws:
                pure_run = False
            count_ch += 1
        elif c in (" ", "\\t"):
            seen_ws = True
        else:
            return False
        i += 1
    if allow_setext and pure_run and ch in ("=", "-"):
        return True
    if ch in ("*", "-", "_"):
        return count_ch >= 3
    return False""",
        r"""def _is_setext_or_hr(
    line: str,
    *,
    start: int = 0,
    col: int = 0,
    virt_sp: int = 0,
    allow_setext: bool = True,
) -> bool:
    _ = (col, virt_sp, allow_setext)
    return bool(re.match(r"^[ \t]{0,3}(?:=+|-+|(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})[ \t]*$", line[start:]))""",
        "test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs",
    ),
    (
        "use_backtracking_html_tag_regex",
        """def _find_html_tag_end(
    text: str, start: int, last_gt: int, unclosed_quotes: set[str]
) -> int | None:
    \"\"\"Scan an HTML tag header linearly in O(N), skipping `>`/`<` inside quoted attribute values.\"\"\"
    quote: str | None = None
    pos = start
    limit = min(len(text), last_gt + 1)
    while pos < limit:
        if quote is not None:
            close_q = text.find(quote, pos, limit)
            if close_q == -1:
                unclosed_quotes.add(quote)
                return None
            quote = None
            pos = close_q + 1
            continue
        m = _HTML_TAG_DELIM_RE.search(text, pos, limit)
        if m is None:
            return None
        ch = m.group(0)
        if ch == ">":
            return m.start()
        if ch == "<":
            return None
        if ch not in unclosed_quotes:
            quote = ch
        pos = m.end()
    return None""",
        r"""def _find_html_tag_end(
    text: str, start: int, last_gt: int, unclosed_quotes: set[str]
) -> int | None:
    _ = (last_gt, unclosed_quotes)
    m = re.match(r"(?:\s+[^<>]*|/)?>", text[start:])
    return start + m.end() - 1 if m is not None else None""",
        "test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs",
    ),
    (
        "drop_html_comment_wrapper_peeling",
        """            if end_c != -1:
                if _has_abs_posix_path(block[lt + 4 : end_c], _depth=_depth + 1) or _starts_with_abs_posix(
                    block, end_c + 3
                ):
                    return "", True, True""",
        """            if end_c != -1:
                if _has_raw_abs_posix(block[lt + 4 : end_c]) or _starts_with_abs_posix(block, end_c + 3):
                    return "", True, True""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_html_attr_wrapper_peeling",
        """                        attrs = raw_rest[:-1] if self_close else raw_rest
                        if attrs and _html_attrs_have_abs_posix(attrs, _depth=_depth + 1):
                            return "", True, True""",
        """                        attrs = raw_rest[:-1] if self_close else raw_rest
                        if attrs and _has_raw_abs_posix(attrs):
                            return "", True, True""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "flush_on_every_fence_body_line",
        """                core = raw_line[ws_end:].rstrip(" \\t")
                if ws_cols <= 3 and len(core) >= f_len and all(c == f_char for c in core):
                    _flush()
                    open_fence = None
                    continue
                current.append(_slice_from_cursor(raw_line, idx, virt_sp))
                continue""",
        """                core = raw_line[ws_end:].rstrip(" \\t")
                if ws_cols <= 3 and len(core) >= f_len and all(c == f_char for c in core):
                    _flush()
                    open_fence = None
                    continue
                _flush()
                tail = _slice_from_cursor(raw_line, idx, virt_sp)
                if tail.strip():
                    blocks.append(tail)
                continue""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_trailing_gt_in_abs_posix_regex",
        r"""_ABS_POSIX_MULTI_RE = re.compile(
    rf"(?:^|(?<=[\s(\[\"'=,:`]))/(?!/)(?:{_POSIX_SEG_CHARS}/)+{_POSIX_SEG_CHARS}/?(?=$|[\s)\]}}\"'.,;!?`:<>])"
)
_ABS_POSIX_ROOT_RE = re.compile(
    rf"(?:^|(?<=[\s(\[\"'=,:`]))/(?!/)(?:{_POSIX_SEG_CHARS})(?:/?)(?=$|[\s)\]}}\"'.,;!?`:<>])"
)""",
        r"""_ABS_POSIX_MULTI_RE = re.compile(
    rf"(?:^|(?<=[\s(\[\"'=,:`]))/(?!/)(?:{_POSIX_SEG_CHARS}/)+{_POSIX_SEG_CHARS}/?(?=$|[\s)\]}}\"'.,;!?`:])"
)
_ABS_POSIX_ROOT_RE = re.compile(
    rf"(?:^|(?<=[\s(\[\"'=,:`]))/(?!/)(?:{_POSIX_SEG_CHARS})(?:/?)(?=$|[\s)\]}}\"'.,;!?`:])"
)""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_last_comment_end_bound",
        """        if block.startswith("<!--", lt):
            end_c = (
                block.find("-->", lt + 4, last_comment_end + 3)
                if last_comment_end != -1 and lt + 4 <= last_comment_end
                else -1
            )""",
        """        if block.startswith("<!--", lt):
            end_c = block.find("-->", lt + 4)""",
        "test_project_content_gate_linear_scaling_ratio_on_large_html_inputs",
    ),
    (
        "drop_next_lt_bound_in_angle_scan",
        """        if lt + 1 < text_len and not block[lt + 1].isspace():
            search_end = min(text_len, last_gt + 1)
            next_lt = block.find("<", lt + 1, search_end)
            gt_end = next_lt if next_lt != -1 else search_end
            gt = block.find(">", lt + 1, gt_end)
            if gt != -1 and gt > lt + 1:""",
        """        if lt + 1 < text_len and not block[lt + 1].isspace():
            gt = block.find(">", lt + 1)
            next_lt = block.find("<", lt + 1)
            if gt != -1 and (next_lt == -1 or gt < next_lt) and gt > lt + 1:""",
        "test_project_content_gate_linear_scaling_ratio_on_large_html_inputs",
    ),
    (
        "drop_list_prefix_stripping_before_fence",
        """    spaces_after = 1 if (after_idx == n or after_ws >= 5) else after_ws
    n_idx, n_col, n_virt = _consume_cols(line, m_end, m_col, 0, spaces_after) if after_ws >= 1 else (m_end, m_col, 0)
    return ("list", ws_cols + m_width + spaces_after, n_idx, n_col, n_virt)""",
        """    if "```" in line[after_idx:] or "~~~" in line[after_idx:]:
        return None
    spaces_after = 1 if (after_idx == n or after_ws >= 5) else after_ws
    n_idx, n_col, n_virt = _consume_cols(line, m_end, m_col, 0, spaces_after) if after_ws >= 1 else (m_end, m_col, 0)
    return ("list", ws_cols + m_width + spaces_after, n_idx, n_col, n_virt)""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "shrink_list_fence_closing_indent",
        """                if ws_cols <= 3 and len(core) >= f_len and all(c == f_char for c in core):
                    _flush()""",
        """                if _measure_ws(raw_line, 0, 0, 0)[1] <= 3 and len(core) >= f_len and all(c == f_char for c in core):
                    _flush()""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "drop_nested_inline_tag_sep_propagation",
        """                        if tag in _HTML_BLOCK_OR_VOID_TAGS or self_close:
                            effective_sep_before = True
                        elif lt == prev_open_end:
                            effective_sep_before = prev_open_sep
                        elif lt == prev_close_end:
                            effective_sep_before = True
                        else:
                            effective_sep_before = lt in sep_before""",
        """                        effective_sep_before = True if (tag in _HTML_BLOCK_OR_VOID_TAGS or self_close) else (lt in sep_before)""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "drop_recorded_usage_event_keys_snapshot_check",
        """    assert after.recorded_usage_event_keys == before.recorded_usage_event_keys, (
        "recorded_usage_event_keys changed unexpectedly"
    )""",
        """    _ = (before.recorded_usage_event_keys, after.recorded_usage_event_keys)""",
        "test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors",
    ),
    (
        "drop_list_continuation_fence_tracking",
        """            if c_kind == "list":
                run_consumed = 0
                while matched < limit and containers[matched][0] == "list":""",
        """            if c_kind == "list":
                run_consumed = 0
                while matched < limit and containers[matched][0] == "list" and open_fence is None:""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "drop_list_fence_dedent_close",
        """            if matched < f_depth:
                _trim_containers(matched)
                _flush()
                open_fence = None
                in_indented_code = False
                all_matched = True""",
        """            if False and matched < f_depth:
                _trim_containers(matched)
                _flush()
                open_fence = None
                in_indented_code = False
                all_matched = True
            elif matched < f_depth:
                _trim_containers(matched)""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "strip_excess_quotes_inside_fence",
        """            else:
                if ws_end >= n:
                    _flush()""",
        """            else:
                while (extra := _try_match_container(raw_line, idx, col, virt_sp, in_paragraph=False)) is not None:
                    if extra[0] != "quote":
                        break
                    _, _, idx, col, virt_sp = extra
                ws_end, ws_cols, _ = _measure_ws(raw_line, idx, col, virt_sp)
                if ws_end >= n:
                    _flush()""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "override_block_void_self_close_sep_with_prev_open",
        """                        if tag in _HTML_BLOCK_OR_VOID_TAGS or self_close:
                            effective_sep_before = True
                        elif lt == prev_open_end:
                            effective_sep_before = prev_open_sep""",
        """                        if lt == prev_open_end:
                            effective_sep_before = prev_open_sep
                        elif tag in _HTML_BLOCK_OR_VOID_TAGS or self_close:
                            effective_sep_before = True""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_comment_start_posix_check",
        """            if end_c != -1:
                if _has_abs_posix_path(block[lt + 4 : end_c], _depth=_depth + 1) or _starts_with_abs_posix(
                    block, end_c + 3
                ):
                    return "", True, True""",
        """            if end_c != -1:
                if _has_abs_posix_path(block[lt + 4 : end_c], _depth=_depth + 1):
                    return "", True, True""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_close_block_start_posix_check",
        """                        if tag in _HTML_BLOCK_OR_VOID_TAGS or (gt + 1) in sep_after:
                            if _starts_with_abs_posix(block, gt + 1):
                                return "", True, True
                            chunks.append(" ")""",
        """                        if tag in _HTML_BLOCK_OR_VOID_TAGS or (gt + 1) in sep_after:
                            chunks.append(" ")""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "tab_count_as_one_col_in_measure_ws",
        """        elif ch == "\\t":
            step = 4 - (c % 4)
            w += step
            c += step
            i += 1""",
        """        elif ch == "\\t":
            w += 1
            c += 1
            i += 1""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_partial_tab_virtual_spaces",
        """            if step > rem:
                return idx, col + rem, step - rem""",
        """            if step > rem:
                return idx, col + rem, 0""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "allow_non_one_ord_or_empty_list_interrupt",
        """    if in_paragraph and (is_ord_non_one or after_idx == n):
        return None""",
        """    if False and in_paragraph and (is_ord_non_one or after_idx == n):
        return None""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "allow_lazy_setext_underline",
        """        if _is_setext_or_hr(
            raw_line,
            start=idx,
            col=col,
            virt_sp=virt_sp,
            allow_setext=all_matched and in_paragraph and not new_containers,
        ):""",
        """        if _is_setext_or_hr(
            raw_line,
            start=idx,
            col=col,
            virt_sp=virt_sp,
            allow_setext=in_paragraph and not new_containers,
        ):""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "keep_empty_list_open_across_blank",
        """                if target == len(containers) and target > matched and not containers[target - 1][2]:
                    target -= 1
                matched = target""",
        """                if False and target == len(containers) and target > matched and not containers[target - 1][2]:
                    target -= 1
                matched = target""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_list_has_content_across_blank",
        """        for mi in range(matched - 1, -1, -1):
            mk, mneed, has_content = containers[mi]
            if has_content:
                break
            containers[mi] = (mk, mneed, True)""",
        """        for mi in range(matched - 1, -1, -1):
            break""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "close_nonempty_list_on_blank_line",
        """                target = min(next_q, limit)
                if target == len(containers) and target > matched and not containers[target - 1][2]:
                    target -= 1
                matched = target
                idx, col, virt_sp = ws_end, ws_end_col, 0""",
        """                target = matched
                matched = target
                idx, col, virt_sp = ws_end, ws_end_col, 0""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "drop_all_matched_on_list_interrupt",
        """                in_paragraph=all_matched and in_paragraph and not new_containers,""",
        """                in_paragraph=in_paragraph and not new_containers,""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "rescan_ws_per_list_frame_quadratic",
        """            if c_kind == "list":
                run_consumed = 0
                while matched < limit and containers[matched][0] == "list":
                    need = containers[matched][1]
                    if ws_cols - run_consumed < need:
                        break
                    run_consumed += need
                    matched += 1
                if run_consumed:
                    idx, col, virt_sp = _consume_cols(raw_line, idx, col, virt_sp, run_consumed)
                    ws_cols -= run_consumed
                if matched == limit or containers[matched][0] == "list":
                    break""",
        """            if c_kind == "list":
                while matched < limit and containers[matched][0] == "list":
                    need = containers[matched][1]
                    cur_nonws, cur_ws, _ = _measure_ws(raw_line, idx, col, virt_sp)
                    if cur_nonws >= n or cur_ws < need:
                        break
                    idx, col, virt_sp = _consume_cols(raw_line, idx, col, virt_sp, need)
                    matched += 1
                ws_end, ws_cols, ws_end_col = _measure_ws(raw_line, idx, col, virt_sp)
                if matched == limit or containers[matched][0] == "list":
                    break""",
        "test_project_content_gate_linear_scaling_ratio_on_large_html_inputs",
    ),
    (
        "rescan_hr_tail_per_nested_list_frame_quadratic",
        """        hr_min_start: dict[str, int] = {}
        while (
            cont := _try_match_container(
                raw_line,
                idx,
                col,
                virt_sp,
                in_paragraph=all_matched and in_paragraph and not new_containers,
                hr_min_start=hr_min_start,""",
        """        while (
            cont := _try_match_container(
                raw_line,
                idx,
                col,
                virt_sp,
                in_paragraph=all_matched and in_paragraph and not new_containers,
                hr_min_start=None,""",
        "test_project_content_gate_linear_scaling_ratio_on_large_html_inputs",
    ),
    (
        "shrink_html_block_tags_omit_commonmark_type1_type6",
        """_HTML_BLOCK_OR_VOID_TAGS = frozenset({
    "address",
    "article",
    "aside",
    "basefont",
    "blockquote",
    "body",
    "caption",
    "center",
    "colgroup",
    "dd",
    "details",
    "dialog",
    "dir",
    "div",
    "dl",
    "dt",
    "fieldset",
    "figcaption",
    "figure",
    "footer",
    "form",
    "frame",
    "frameset",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "head",
    "header",
    "hgroup",
    "html",
    "iframe",
    "legend",
    "li",
    "main",
    "menu",
    "menuitem",
    "nav",
    "noframes",
    "ol",
    "optgroup",
    "option",
    "p",
    "pre",
    "script",
    "search",
    "section",
    "style",
    "summary",
    "table",
    "tbody",
    "td",
    "textarea",
    "tfoot",
    "th",
    "thead",
    "title",
    "tr",
    "ul",
}) | _HTML_VOID_TAGS""",
        """_HTML_BLOCK_OR_VOID_TAGS = frozenset({
    "address", "article", "aside", "blockquote", "dd", "details", "dialog",
    "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form",
    "h1", "h2", "h3", "h4", "h5", "h6", "header", "hgroup", "li", "main",
    "nav", "ol", "p", "pre", "section", "table", "tbody", "td", "tfoot",
    "th", "thead", "tr", "ul",
}) | _HTML_VOID_TAGS""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "allow_unicode_digit_after_ascii_in_ord_marker",
        """_ORD_MARKER_RE = re.compile(r"[0-9]{1,9}[.)]")""",
        """_ORD_MARKER_RE = re.compile(r"\\d{1,9}[.)]")""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "allow_unicode_ord_list_first_char",
        """    elif "0" <= ch <= "9" and (om := _ORD_MARKER_RE.match(line, nonws_idx)) is not None:""",
        """    elif ch.isdigit() and (om := re.compile(r"\\d{1,9}[.)]").match(line, nonws_idx)) is not None:""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_html_block_paragraph_interrupt",
        """        if ws_cols <= 3 and nonws_idx < n and raw_line[nonws_idx] == "<":
            html_rule = _match_html_block_open(raw_line, nonws_idx)""",
        """        if ws_cols <= 3 and nonws_idx < n and raw_line[nonws_idx] == "<":
            html_rule = None""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "drop_type6_html_block_blank_end",
        """                if ws_end >= n:
                    if close_re is None:
                        _flush()
                        open_html = None
                        continue
                    current.append(_slice_from_cursor(raw_line, idx, virt_sp))
                    continue""",
        """                if ws_end >= n:
                    current.append(_slice_from_cursor(raw_line, idx, virt_sp))
                    continue""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "drop_type1_html_block_blank_preservation",
        """                if ws_end >= n:
                    if close_re is None:
                        _flush()
                        open_html = None
                        continue
                    current.append(_slice_from_cursor(raw_line, idx, virt_sp))
                    continue""",
        """                if ws_end >= n:
                    _flush()
                    open_html = None
                    continue""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "treat_unmatched_inline_close_tag_as_root_path",
        """                        chunks.append(" " if tag in _HTML_SAFE_UNMATCHED_CLOSE_TAGS else f" /{raw_name} ")""",
        """                        chunks.append(f" /{raw_name} ")""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
    (
        "allow_malformed_slash_or_attr_close_tag",
        """_HTML_CLOSE_TAG_END_RE = re.compile(r"[ \\t\\n\\f\\r]*>", re.ASCII)""",
        """_HTML_CLOSE_TAG_END_RE = re.compile(r"(?:/|[ \\t\\n\\f\\r][^<]*)?>", re.ASCII)""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "split_unicode_line_separators",
        """    for raw_line in _split_commonmark_lines(text):""",
        """    for raw_line in text.splitlines():""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_re_ascii_on_html_block_type1_open",
        """_HTML_BLOCK_TYPE1_OPEN_RE = re.compile(
    r"<(?:script|pre|style|textarea)(?:[ \\t]|>|(?=$))", re.IGNORECASE | re.ASCII
)""",
        """_HTML_BLOCK_TYPE1_OPEN_RE = re.compile(
    r"<(?:script|pre|style|textarea)(?:[ \\t]|>|(?=$))", re.IGNORECASE
)""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "drop_re_ascii_on_html_block_type1_close",
        """_HTML_BLOCK_TYPE1_CLOSE_RE = re.compile(r"</(?:script|pre|style|textarea)>", re.IGNORECASE | re.ASCII)""",
        """_HTML_BLOCK_TYPE1_CLOSE_RE = re.compile(r"</(?:script|pre|style|textarea)>", re.IGNORECASE)""",
        "test_project_content_gate_allows_clean_relative_paths",
    ),
    (
        "drop_re_ascii_on_html_block_type6",
        """_HTML_BLOCK_TYPE6_OPEN_RE = re.compile(
    r"</?(?:address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|"
    r"dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|"
    r"h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|menuitem|nav|noframes|ol|"
    r"optgroup|option|p|param|search|section|summary|table|tbody|td|tfoot|th|thead|title|tr|"
    r"track|ul)(?:[ \\t]|/?>|$)",
    re.IGNORECASE | re.ASCII,
)""",
        """_HTML_BLOCK_TYPE6_OPEN_RE = re.compile(
    r"</?(?:address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|"
    r"dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|"
    r"h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|menuitem|nav|noframes|ol|"
    r"optgroup|option|p|param|search|section|summary|table|tbody|td|tfoot|th|thead|title|tr|"
    r"track|ul)(?:[ \\t]|/?>|$)",
    re.IGNORECASE,
)""",
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources",
    ),
    (
        "scan_unbounded_gt_on_close_tag",
        """            if hdr.group(1):
                close_end = _HTML_CLOSE_TAG_END_RE.match(block, hdr.end())
                if close_end is not None:
                    gt = close_end.end() - 1""",
        """            if hdr.group(1):
                gt_idx = block.find(">", hdr.end(), min(text_len, last_gt + 1))
                close_end_idx = (
                    gt_idx + 1
                    if gt_idx != -1 and block[hdr.end() : gt_idx].strip(" \\t\\n\\f\\r") == ""
                    else None
                )
                if close_end_idx is not None:
                    gt = close_end_idx - 1""",
        "test_project_content_gate_linear_scaling_ratio_on_large_html_inputs",
    ),
    (
        "insert_phantom_space_on_closing_inline_html_tags",
        """                        if tag in _HTML_BLOCK_OR_VOID_TAGS or (gt + 1) in sep_after:
                            if _starts_with_abs_posix(block, gt + 1):
                                return "", True, True
                            chunks.append(" ")""",
        """                        chunks.append(" ")""",
        "test_project_content_gate_allows_markdown_and_html_clean_blocks",
    ),
]


EXPECTED_FAILURES: dict[str, dict[str, tuple[str, ...]]] = {
    'partial_commit_on_epoch_fail': {
        'test_batch_approval_rejects_changed_epoch_or_resource': ('assert after.skills == before.skills, "skills table changed unexpectedly"', 'AssertionError: skills table changed unexpectedly'),
    },
    'leak_repo_x_evidence_to_repo_y': {
        'test_promotion_keeps_source_evidence_private_and_repo_pin_stable': ('with pytest.raises(BrainError) as ev_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'leak_repo_x_evidence_after_promotion': {
        'test_promotion_keeps_source_evidence_private_and_repo_pin_stable': ('assert after.evidence_acl[(ev_id, reader_repo_id)] == "not_found"', 'assert_batch_promotion_transition'),
    },
    'shift_repo_pin_on_default_change': {
        'test_default_switch_threshold_boundary_read_ack_only[0-3]': ('assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-def")] == var_a.ref', "AssertionError: assert SkillRef(skill_id='skill-def-b', revision_epoch=1, revision=1, digest='sha256:51654f641ba59d7134f"),
        'test_default_switch_threshold_boundary_read_ack_only[0-5]': ('assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-def")] == var_a.ref', "AssertionError: assert SkillRef(skill_id='skill-def-b', revision_epoch=1, revision=1, digest='sha256:51654f641ba59d7134f"),
        'test_default_switch_threshold_boundary_read_ack_only[1-3]': ('assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-def")] == var_a.ref', "AssertionError: assert SkillRef(skill_id='skill-def-b', revision_epoch=1, revision=1, digest='sha256:51654f641ba59d7134f"),
        'test_default_switch_threshold_boundary_read_ack_only[1-5]': ('assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-def")] == var_a.ref', "AssertionError: assert SkillRef(skill_id='skill-def-b', revision_epoch=1, revision=1, digest='sha256:51654f641ba59d7134f"),
    },
    'count_served_only_as_read_ack': {
        'test_default_switch_threshold_boundary_read_ack_only[-1-3]': ('assert ev.valid_read_ack_count == ack_count', 'AssertionError: assert 3 == 2', "+  where 3 = DefaultSwitchEvaluation(eligible=True, reason='eligible', valid_read_ack_count=3, distinct_repos=2, distinc"),
        'test_default_switch_threshold_boundary_read_ack_only[-1-5]': ('assert ev.valid_read_ack_count == ack_count', 'AssertionError: assert 5 == 4', "+  where 5 = DefaultSwitchEvaluation(eligible=True, reason='eligible', valid_read_ack_count=5, distinct_repos=2, distinc"),
        'test_default_switch_threshold_boundary_read_ack_only[0-3]': ('assert ev.valid_read_ack_count == ack_count', 'AssertionError: assert 4 == 3', "+  where 4 = DefaultSwitchEvaluation(eligible=True, reason='eligible', valid_read_ack_count=4, distinct_repos=2, distinc"),
        'test_default_switch_threshold_boundary_read_ack_only[0-5]': ('assert ev.valid_read_ack_count == ack_count', 'AssertionError: assert 6 == 5', "+  where 6 = DefaultSwitchEvaluation(eligible=True, reason='eligible', valid_read_ack_count=6, distinct_repos=2, distinc"),
        'test_default_switch_threshold_boundary_read_ack_only[1-3]': ('assert ev.valid_read_ack_count == ack_count', 'AssertionError: assert 5 == 4', "+  where 5 = DefaultSwitchEvaluation(eligible=True, reason='eligible', valid_read_ack_count=5, distinct_repos=2, distinc"),
        'test_default_switch_threshold_boundary_read_ack_only[1-5]': ('assert ev.valid_read_ack_count == ack_count', 'AssertionError: assert 7 == 6', "+  where 7 = DefaultSwitchEvaluation(eligible=True, reason='eligible', valid_read_ack_count=7, distinct_repos=2, distinc"),
    },
    'drop_project_content_check': {
        'test_atomic_whole_batch_refusal_matrix[project_content_abs_path-invalid_input-project_content_rejected:SKILL.md:absolute_path]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
        'test_atomic_whole_batch_refusal_matrix[project_content_accompanying_abs_posix-invalid_input-project_content_rejected:checklist.md:absolute_path]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
        'test_atomic_whole_batch_refusal_matrix[project_content_accompanying_machine_id-invalid_input-project_content_rejected:examples.md:forbidden_identifier:mac-x]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
        'test_atomic_whole_batch_refusal_matrix[project_content_repo_name-invalid_input-project_content_rejected:SKILL.md:forbidden_identifier:repo-x]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
        'test_atomic_whole_batch_refusal_matrix[project_content_secret-invalid_input-project_content_rejected:privacy_filter_redacted]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'shift_pin_when_variant_goes_dormant': {
        'test_dormant_idle_threshold_and_restore_without_shifting_pins[0-30]': ('assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-dorm")] == var_a.ref', "KeyError: ('owner-dan', 'repo-x', 'grp-dorm')"),
        'test_dormant_idle_threshold_and_restore_without_shifting_pins[0-90]': ('assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-dorm")] == var_a.ref', "KeyError: ('owner-dan', 'repo-x', 'grp-dorm')"),
        'test_dormant_idle_threshold_and_restore_without_shifting_pins[1-30]': ('assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-dorm")] == var_a.ref', "KeyError: ('owner-dan', 'repo-x', 'grp-dorm')"),
        'test_dormant_idle_threshold_and_restore_without_shifting_pins[1-90]': ('assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-dorm")] == var_a.ref', "KeyError: ('owner-dan', 'repo-x', 'grp-dorm')"),
    },
    'drop_signer_revoked_guard': {
        'test_atomic_whole_batch_refusal_matrix[signer_revoked-unauthenticated-signer_revoked]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_wrong_owner_item_guard': {
        'test_atomic_whole_batch_refusal_matrix[wrong_owner_item-not_found-wrong_owner:skill-alien]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_status_active_guard': {
        'test_atomic_whole_batch_refusal_matrix[pending_approval_scripted_item-revision_conflict-skill_not_active:skill-script]': ('assert expected_reason in err.value.message', "AssertionError: assert 'skill_not_active:skill-script' in 'source_head_revision_changed:skill-script'"),
    },
    'drop_default_changed_guard_on_default_switch': {
        'test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable[default_changed-revision_conflict-default_changed_since_proposal]': ('assert expected_reason in err.value.message', "AssertionError: assert 'default_changed_since_proposal' in 'default_switch_evidence_drifted'"),
    },
    'drop_source_head_guard_on_merge_approve': {
        'test_approve_variant_merge_refuses_stale_quarantined_or_unsigned[source_variant_advanced-revision_conflict-merge_source_head_changed]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'accept_exact_expiry_instant': {
        'test_atomic_whole_batch_refusal_matrix[exact_expiry_instant-revision_conflict-approval_expired]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_issued_nonce_check': {
        'test_atomic_whole_batch_refusal_matrix[unissued_nonce-unauthenticated-unissued_nonce]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_risk_policy_version_check': {
        'test_atomic_whole_batch_refusal_matrix[risk_policy_version_mismatch-unsupported_version-risk_policy_version_mismatch]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_manifest_store_id_check': {
        'test_atomic_whole_batch_refusal_matrix[manifest_store_id_mismatch-invalid_input-manifest_store_id_mismatch]': ('assert err.value.code is expected_code', "AssertionError: assert <ErrorCode.REVISION_CONFLICT: 'revision_conflict'> is <ErrorCode.INVALID_INPUT: 'invalid_input'>"),
    },
    'consume_nonce_before_batch_validation': {
        'test_refused_batch_merge_and_default_keep_nonce_unconsumed_for_retry': ('assert b_msg.nonce not in b_store.consumed_nonces', 'AssertionError: assert ', 'not in {'),
    },
    'drop_read_ack_head_ref_check': {
        'test_default_switch_isolates_acks_and_rates_to_exact_head_ref': ('assert ev_same_epoch.valid_read_ack_count == 0', 'AssertionError: assert 5 == 0', "+  where 5 = DefaultSwitchEvaluation(eligible=True, reason='eligible', valid_read_ack_count=5, distinct_repos=2, distinc"),
    },
    'drop_merge_target_unused_check': {
        'test_variant_merge_refuses_existing_variant_or_skill_id_and_racing_proposals': ('with pytest.raises(BrainError) as var_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_skill_digest_quarantine_check': {
        'test_quarantine_blocks_across_all_scopes_and_pins': ('assert read_res.status == "redacted"', "AssertionError: assert 'ok' == 'redacted'", '- redacted'),
    },
    'drop_merge_output_exec_and_quarantine_check': {
        'test_approve_variant_merge_refuses_stale_quarantined_or_unsigned[merged_output_command_ref_mutated-invalid_input-unactivated_scripted_resource]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
        'test_approve_variant_merge_refuses_stale_quarantined_or_unsigned[merged_output_executable_mutated-invalid_input-unactivated_scripted_resource]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
        'test_approve_variant_merge_refuses_stale_quarantined_or_unsigned[merged_output_resource_quarantined-quarantined-merged_output_quarantined]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
        'test_approve_variant_merge_refuses_stale_quarantined_or_unsigned[merged_output_skill_digest_quarantined-quarantined-merged_output_quarantined]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
        'test_approve_variant_merge_refuses_stale_quarantined_or_unsigned[merged_resources_tampered-integrity_failure-merged_closure_mismatch]': ('assert expected_reason in err.value.message', "AssertionError: assert 'merged_closure_mismatch' in 'merged_resources_tampered'", "+    where BrainError('integrity_failure: merged_resources_tampered') = <ExceptionInfo BrainError('integrity_failure: me"),
    },
    'drop_machine_id_from_forbidden_idents': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Do not run on mac-x.\\n-forbidden_identifier:mac-x]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_delivery_task_id_check': {
        'test_delivery_no_longer_eligible_after_pin_change_and_explicit_read': ('with pytest.raises(BrainError) as bind_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'reject_unsorted_wire_approval': {
        'test_approval_wire_roundtrip_across_batch_merge_and_default_switch': ('raise BrainError(ErrorCode.REVISION_CONFLICT, "approval_resource_closure_or_risk_mismatch")', 'superbrain.core.errors.BrainError: revision_conflict: approval_resource_closure_or_risk_mismatch'),
    },
    'keep_stale_project_head_after_promotion': {
        'test_unpinned_source_repo_receives_owner_default_switch_and_owner_head_updates': ('assert (refs.owner_id, refs.repo_x, "grp-beta", "var-beta-main") not in store.project_heads', "AssertionError: assert ('owner-dan', 'repo-x', 'grp-beta', 'var-beta-main') not in {('owner-dan', 'repo-x', 'grp-alpha',"),
    },
    'skip_merge_propose_precheck': {
        'test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined[cross_owner_operator-not_found-not found]': ('with pytest.raises(BrainError) as prop_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined[pending_source-revision_conflict-merge_source_not_active_owner]': ('with pytest.raises(BrainError) as prop_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined[project_scoped_source-revision_conflict-merge_source_not_active_owner]': ('with pytest.raises(BrainError) as prop_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined[quarantined_source_digest-quarantined-merge_source_quarantined_or_restricted]': ('with pytest.raises(BrainError) as prop_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined[quarantined_source_resource-quarantined-merge_source_quarantined_or_restricted]': ('with pytest.raises(BrainError) as prop_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined[restricted_source_lineage-quarantined-merge_source_quarantined_or_restricted]': ('with pytest.raises(BrainError) as prop_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined[stale_non_head_source-revision_conflict-merge_source_head_changed]': ('with pytest.raises(BrainError) as prop_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined[unauthorized_principal-identity_mismatch-identity mismatch]': ('with pytest.raises(BrainError) as prop_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'stale_pin_beats_quarantine_on_delivery': {
        'test_delivery_no_longer_eligible_after_pin_change_and_explicit_read': ('assert redacted_stale.status == "redacted"', "AssertionError: assert 'no_longer_eligible' == 'redacted'", '- redacted'),
    },
    'drop_single_component_root_path_regex': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/etc/**-->\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a href='/build-cache'>docs</a>\\n-absolute_path]": ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="</etc>">docs</a>\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href=/etc>docs</a>\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title='>' href='/build-cache'>docs</a>\\n-absolute_path]": ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<input value=/etc/>docs\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Archive /2026 logs.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Archive `/2026` logs.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Cache `/build-cache` dir.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Cache dir /build-cache first.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger **/build-cache** here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger */2026.1* here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger </build-cache> here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger ~~/donn\\xc3\\xa9es~~ here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Release /2026.1 tag.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Release `/2026.1` tag.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See =/etc> here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See href=/etc>docs\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Strong **label: /build-cache** here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Sync /donn\\xc3\\xa9es cache.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Sync `/donn\\xc3\\xa9es` cache.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n<script>\\n**Read\\n\\n/2026**\\n</script>\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </span/> here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </DIV/> here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </script /> here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </span x=1> here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </span\\xc2\\xa0> here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See <span>a</span/> here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See <span>a</span x=1> here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_resource_filename_content_check': {
        'test_project_content_gate_rejects_forbidden_resource_filenames': ('with pytest.raises(BrainError) as b_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_read_ack_id_uniqueness_check': {
        'test_default_switch_rejects_low_diversity_duplicate_ack_cross_epoch_and_inferior_success': ('assert ev_reuse.valid_read_ack_count == 1', 'AssertionError: assert 2 == 1', "+  where 2 = DefaultSwitchEvaluation(eligible=False, reason='read_ack_count_below_threshold', valid_read_ack_count=2, di"),
    },
    'drop_default_switch_script_metadata_check': {
        'test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable[candidate_command_ref_mutated-invalid_input-unactivated_scripted_resource]': ('assert err.value.code is expected_code', "AssertionError: assert <ErrorCode.REVISION_CONFLICT: 'revision_conflict'> is <ErrorCode.INVALID_INPUT: 'invalid_input'>", "+    where BrainError('revision_conflict: threshold_no_longer_met:unactivated_scripted_resource') = <ExceptionInfo Brain"),
        'test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable[candidate_executable_mutated-invalid_input-unactivated_scripted_resource]': ('assert err.value.code is expected_code', "AssertionError: assert <ErrorCode.REVISION_CONFLICT: 'revision_conflict'> is <ErrorCode.INVALID_INPUT: 'invalid_input'>", "+    where BrainError('revision_conflict: threshold_no_longer_met:unactivated_scripted_resource') = <ExceptionInfo Brain"),
    },
    'drop_delivery_principal_check': {
        'test_delivery_no_longer_eligible_after_pin_change_and_explicit_read': ('with pytest.raises(BrainError) as bind_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_delivery_repo_check': {
        'test_delivery_no_longer_eligible_after_pin_change_and_explicit_read': ('with pytest.raises(BrainError) as bind_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'allow_refused_or_synthetic_delivery_usage': {
        'test_refused_and_synthetic_delivery_reads_never_count_or_refresh_dormancy': ('assert ev.valid_read_ack_count == 0', 'AssertionError: assert 6 == 0', "+  where 6 = DefaultSwitchEvaluation(eligible=True, reason='eligible', valid_read_ack_count=6, distinct_repos=2, distinc"),
    },
    'drop_merge_propose_output_quarantine_check': {
        'test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined[quarantined_merged_ref_digest-quarantined-merged_output_quarantined]': ('with pytest.raises(BrainError) as prop_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined[quarantined_merged_resource-quarantined-merged_output_quarantined]': ('with pytest.raises(BrainError) as prop_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_default_switch_evidence_drift_check': {
        'test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable[candidate_evidence_drifted_still_eligible-revision_conflict-default_switch_evidence_drifted]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
        'test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable[default_evidence_drifted_still_eligible-revision_conflict-default_switch_evidence_drifted]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
        'test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable[default_failure_only_drifted_still_eligible-revision_conflict-default_switch_evidence_drifted]': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_backtick_and_numeric_path_regex': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Archive /2026 logs.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Archive `/2026` logs.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Cache `/build-cache` dir.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger */2026.1* here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger ~~/donn\\xc3\\xa9es~~ here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Release /2026.1 tag.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Release `/2026.1` tag.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Sync /donn\\xc3\\xa9es cache.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Sync `/donn\\xc3\\xa9es` cache.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n<script>\\n**Read\\n\\n/2026**\\n</script>\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_unicode_and_dotted_numeric_path_regex': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Cache /~~cache/file.md here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger */2026.1* here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger ~~/donn\\xc3\\xa9es~~ here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Open /d\\xe1\\xbb\\xb1-\\xc3\\xa1n/notes.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Release /2026.1 tag.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Release `/2026.1` tag.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Strike ~~/~~cache/file.md~~ here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Sync /donn\\xc3\\xa9es cache.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Sync `/donn\\xc3\\xa9es` cache.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'mark_only_head_dormant': {
        'test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant': ('assert set(transitioned) == {rev1.ref, rev2.ref}', "AssertionError: assert {SkillRef(skill_id='skill-multi-d', revision_epoch=1, revision=2, digest='sha256:0660970fe05447b5", 'Extra items in the right set:'),
    },
    'swallow_unexpected_acl_errors': {
        'test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors': ('with pytest.raises(BrainError) as acl_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_ack_task_required': {
        'test_default_switch_rejects_low_diversity_duplicate_ack_cross_epoch_and_inferior_success': ('assert ev_reuse.valid_read_ack_count == 1', 'AssertionError: assert 2 == 1', "+  where 2 = DefaultSwitchEvaluation(eligible=False, reason='read_ack_count_below_threshold', valid_read_ack_count=2, di"),
    },
    'collide_resource_digest_keys_with_skill_ref': {
        'test_approval_wire_roundtrip_across_batch_merge_and_default_switch': ('raise _invalid("duplicate resource digest name")', 'superbrain.core.errors.BrainError: invalid_input: duplicate resource digest name'),
    },
    'collide_merge_and_default_resource_digest_keys': {
        'test_approval_wire_roundtrip_across_batch_merge_and_default_switch': ('raise _invalid("duplicate resource digest name")', 'superbrain.core.errors.BrainError: invalid_input: duplicate resource digest name'),
    },
    'collide_default_switch_resource_digest_keys': {
        'test_approval_wire_roundtrip_across_batch_merge_and_default_switch': ('raise _invalid("duplicate resource digest name")', 'superbrain.core.errors.BrainError: invalid_input: duplicate resource digest name'),
    },
    'drop_receipt_binding_and_retroactive_check': {
        'test_delivery_read_issues_unique_receipt_one_to_one_and_blocks_retroactive_events': ('assert ev_wrong_task.valid_read_ack_count == 0', 'AssertionError: assert 1 == 0', "+  where 1 = DefaultSwitchEvaluation(eligible=False, reason='read_ack_count_below_threshold', valid_read_ack_count=1, di"),
    },
    'allow_receipt_dormancy_replay': {
        'test_delivery_read_issues_unique_receipt_one_to_one_and_blocks_retroactive_events': ('assert store.variant_activity[(refs.owner_id, "grp-r5-dlv", "var-b")] == mid_t2', 'assert datetime.datetime(2026, 12, 11, 10, 0, tzinfo=datetime.timezone.utc) == datetime.datetime(2026, 12, 13, 10, 0, tz'),
    },
    'serve_dormant_preexisting_delivery_unpinned': {
        'test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant': ('assert d_res.status == "no_longer_eligible"', "AssertionError: assert 'ok' == 'no_longer_eligible'", '+ ok'),
    },
    'drop_signer_key_digest_check': {
        'test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_signer_enrolled_pubkey_verify': {
        'test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_deliveries_and_receipts_snapshot_check': {
        'test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors': ('with pytest.raises(AssertionError, match="deliveries changed unexpectedly"):', 'AssertionError: Regex pattern did not match.'),
    },
    'drop_promotion_queue_reuse_sort': {
        'test_promotion_queue_orders_by_reuse_count_before_insertion_and_skill_id': ('assert [(r.ref.skill_id, r.ref.revision_epoch, r.ref.revision, r.reuse_read_ack_count) for r in ranked] == [', "AssertionError: assert [('skill-alpha-low', 1, 1, 1), ('skill-beta-mid', 1, 1, 3), ('skill-same', 1, 2, 5), ('skill-same"),
    },
    'drop_create_delivery_nomination_check': {
        'test_create_delivery_refuses_unnominated_cross_repo_superseded_or_dormant_refs': ('with pytest.raises(BrainError) as nom_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_usage_principal_check': {
        'test_usage_authenticates_principal_and_uses_server_served_at_for_dormancy': ('assert ev_bad_p.valid_read_ack_count == 0', 'AssertionError: assert 1 == 0'),
    },
    'use_caller_observed_at_for_dormancy': {
        'test_usage_authenticates_principal_and_uses_server_served_at_for_dormancy': ('assert store.variant_activity[(refs.owner_id, "grp-srv", "var-b")] == store.now', 'assert datetime.datetime(2027, 3, 5, 10, 0, tzinfo=datetime.timezone.utc) == datetime.datetime(2026, 12, 6, 10, 0, tzinf'),
    },
    'drop_project_reuse_ack_increment': {
        'test_promotion_queue_tracks_verified_project_read_acks_via_record_usage': ('assert q_store.skills[low_v1.ref].reuse_read_ack_count == 1', 'AssertionError: assert 0 == 1'),
    },
    'drop_threshold_config_positive_bounds': {
        'test_default_threshold_config_bounds_and_apply_enforces_live_store_policy': ('with pytest.raises(BrainError) as cfg_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_evaluate_and_apply_live_threshold_policy_check': {
        'test_default_threshold_config_bounds_and_apply_enforces_live_store_policy': ('assert ev_below.eligible is False', 'AssertionError: assert True is False', "+  where True = DefaultSwitchEvaluation(eligible=True, reason='eligible', valid_read_ack_count=3, distinct_repos=2, dist"),
    },
    'drop_apply_live_threshold_policy_check': {
        'test_default_threshold_config_bounds_and_apply_enforces_live_store_policy': ('assert "threshold_policy_changed" in pol_err.value.message', "AssertionError: assert 'threshold_policy_changed' in 'threshold_no_longer_met:threshold_below_store_policy'", "+    where BrainError('revision_conflict: threshold_no_longer_met:threshold_below_store_policy') = <ExceptionInfo BrainE"),
    },
    'drop_multi_segment_trailing_slash_regex': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[  - > ~~~\\n    > **Read\\n    > - item\\n    > /builds/cache/**\\n    > ~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[# **/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[**/builds/cache/**<em>next</em>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[**see\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n  \\t\\t---\\n  /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n--\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n===\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- > **Read\\n  > \\t\\t---\\n  > /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- ```\\n  **Read\\n  - bullet\\n  /builds/cache/**\\n  ```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- ```text /builds/cache/\\n  rel\\n  ```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- a\\n    - **/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- item\\n  **/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- item\\n  \\t**Read\\n  \\t/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[1. ~~~\\n   **Read\\n   ---\\n   /builds/cache/**\\n   ~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[1. ~~~bash /builds/cache/\\n   rel\\n   ~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!-- /builds/cache/ -->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/builds/cache/**-->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--/builds/cache/-->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--</builds/cache/>-->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--\\n> **Read\\n/builds/cache/**\\n-->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--_/builds/cache/_-->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--~~/builds/cache/~~-->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a href="/builds/cache/">docs</a>\\n-absolute_path]': ('AssertionError:',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a href=/builds/cache/>docs</a>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="**/builds/cache/**">docs</a>\\n-absolute_path]': ('AssertionError:',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="<" href=/builds/cache/>docs</a>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="</builds/cache/>">docs</a>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title=">" href=/builds/cache/>docs</a>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b alt="clean" title=">" href=/builds/cache/>docs</a>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title = ">" href=/builds/cache/>docs</a>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href="**/builds/cache/**">docs</a>\\n-absolute_path]': ('AssertionError:',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href="<!--**/builds/cache/**-->">docs</a>\\n-absolute_path]': ('AssertionError:',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href="</builds/cache/>">docs</a>\\n-absolute_path]': ('AssertionError:',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href=/builds/cache/>docs</a>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x> <b title=">" href=/builds/cache/>docs</a>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title='x <b title='>' href=/builds/cache/>docs</a>\\n-absolute_path]": ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\\n> \\t\\t---\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> - ```\\n>   **Read\\n>   # heading\\n>   /builds/cache/**\\n>   ```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\\n> > /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> ```\\n> **Read\\n> > ```\\n> /builds/cache/**\\n> ```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Cache /builds/cache/ tmp.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Cache `/builds/cache/` tmp.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger ***/builds/cache/*** here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger **/builds/cache/** here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger **_/builds/cache/_** here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger */builds/cache/* here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger </builds/cache/> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger _**/builds/cache/**_ here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger __/builds/cache/__ here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger ___/builds/cache/___ here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger ~~/builds/cache/~~ here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Nested **/builds/cache/ (see **the runbook**) first** here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Nested */builds/cache/ (see *the runbook*) first* here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Nested _**/builds/cache/ (see **the runbook**) first**_ here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See **/builds/cache/**\\n---\\nnext\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See **/builds/cache/**\\n===\\nnext\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See href=/builds/cache/>docs\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Sync /team/donn\\xc3\\xa9es/ dir.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Sync `/team/donn\\xc3\\xa9es/` dir.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n   \\t***\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n  \\t# clean\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n  \\t---\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n \\t# clean\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n \\t---\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n*   \\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n\\t---\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n\\t===\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n\\t```\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n- -\\n\\n      ```\\n      **Read\\n      ```\\n      /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n- \\n  -\\n\\n      ```\\n      **Read\\n      ```\\n      /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n- item\\n\\n  -\\n\\n      ```\\n      **Read\\n      ```\\n      /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n-\\n    \\n    ```\\n    **Read\\n    ```\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n-\\n\\n    **Read\\n    # clean\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n-\\n\\n    **Read\\n    ===\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n-\\n\\n    ```\\n    **Read\\n    ```\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n1.\\n\\n    ```\\n    **Read\\n    ```\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n   ===\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n --\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n--   \\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n--\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n===\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n=\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> - **Read\\n> ===\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> -\\n> \\n>     ```\\n>     **Read\\n>     ```\\n>     /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> > **Read\\n> --\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n\\t**Read\\n\\t/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```\\n**Read\\n# h1\\n---\\n- item\\n/builds/cache/**\\n```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```\\n**Read\\n/builds/cache/**\\n```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```\\n**Read\\n> ```\\n/builds/cache/**\\n```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```text **/builds/cache/**\\nx\\n```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```text /builds/cache/\\nx\\n```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[snippet75-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[~~~\\n**Read\\n/builds/cache/**\\n~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[~~~\\n**Read\\n> ~~~\\n/builds/cache/**\\n~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[~~~bash /builds/cache/\\nx\\n~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n*\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n- **Read\\n  *\\n  /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n- **Read\\n  2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n1. **Read\\n   2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n> 2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n1\\xd9\\xa2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n\\xd9\\xa2) /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n\\xd9\\xa2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n\\xef\\xbc\\x92. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\\n\\xd9\\xa2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n\\xd9\\xa2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> <!--\\n> > **Read\\n> /builds/cache/**\\n> -->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **/file.md\\n<div>\\n**/builds/cache/**\\n</div>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **/file.md\\n<script>\\n> **Read\\n/builds/cache/**\\n</script>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n<!doctype html>\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n</script>\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n<br>\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n<hgroup>\\n/builds/cache/**\\n</hgroup>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n<span>\\n/builds/cache/**\\n</span>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\t<div>\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n\\xd9\\xa2. item\\n\\n    ```\\n    **Read\\n    ```\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\xe2\\x80\\xa8\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\xe2\\x80\\xa9\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\x0b\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\x0c\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\xc2\\x85\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n<div>\\n\\xe2\\x80\\xa8\\nSee **Read\\n\\xe2\\x80\\xa8\\n/builds/cache/**\\n</div>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n<\\xc5\\xbfcript>\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n<\\xc5\\xbfection>\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'drop_authority_and_seq_snapshot_check': {
        'test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors': ('with pytest.raises(AssertionError, match="admitted_owner_delivery_indices changed unexpectedly"):', 'Failed: DID NOT RAISE AssertionError'),
    },
    'drop_signer_sk_channel_pair_check': {
        'test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops': ('with pytest.raises(BrainError) as err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'allow_superseded_delivery_retry_post_restore': {
        'test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant': ('assert retry_rev1.status == "no_longer_eligible" and retry_rev1.resources == {}', "AssertionError: assert ('ok' == 'no_longer_eligible'", '+ ok)'),
    },
    'allow_pre_promotion_project_read_ack': {
        'test_pre_promotion_project_and_dormant_receipts_never_promote_or_requalify': ('assert ev_pre.valid_read_ack_count == 0', 'AssertionError: assert 1 == 0', "+  where 1 = DefaultSwitchEvaluation(eligible=False, reason='threshold_below_store_policy', valid_read_ack_count=1, dist"),
    },
    'allow_cross_variant_ack_id_reuse': {
        'test_pre_promotion_project_and_dormant_receipts_never_promote_or_requalify': ('assert ev_shared.valid_read_ack_count == 4', 'AssertionError: assert 5 == 4', "+  where 5 = DefaultSwitchEvaluation(eligible=True, reason='eligible', valid_read_ack_count=5, distinct_repos=2, distinc"),
    },
    'drop_issuance_dormancy_refresh': {
        'test_delivery_served_receipt_refreshes_dormancy_on_issuance_and_explicit_receipt_isolation': ('assert store.variant_activity[(refs.owner_id, "grp-f2", "var-o")] == t_89', 'assert datetime.datetime(2026, 12, 6, 10, 0, tzinfo=datetime.timezone.utc) == datetime.datetime(2027, 3, 5, 10, 0, tzinf'),
    },
    'allow_explicit_receipt_as_delivery': {
        'test_delivery_served_receipt_refreshes_dormancy_on_issuance_and_explicit_receipt_isolation': ('assert (', 'AssertionError: assert 1 == 0', "+  where 1 = DefaultSwitchEvaluation(eligible=False, reason='threshold_below_store_policy', valid_read_ack_count=1, dist"),
    },
    'reject_stricter_caller_threshold_policy': {
        'test_stricter_default_threshold_config_than_store_policy_succeeds_on_evaluate_and_apply': ('raise BrainError(ErrorCode.REVISION_CONFLICT, "threshold_policy_changed")', 'superbrain.core.errors.BrainError: revision_conflict: threshold_policy_changed'),
    },
    'drop_skill_revocation_check': {
        'test_skill_revocation_redacts_across_all_scopes_pins_and_flows': ('assert read_res.status == "redacted"', "AssertionError: assert 'ok' == 'redacted'", '- redacted'),
    },
    'drop_markdown_emphasis_angle_path_regex': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[  - > ~~~\\n    > **Read\\n    > - item\\n    > /builds/cache/**\\n    > ~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[# **/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[**/builds/cache/**<em>next</em>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[**see\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n  \\t\\t---\\n  /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n--\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n===\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- > **Read\\n  > \\t\\t---\\n  > /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- ```\\n  **Read\\n  - bullet\\n  /builds/cache/**\\n  ```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- a\\n    - **/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- item\\n  **/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- item\\n  \\t**Read\\n  \\t/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[1. ~~~\\n   **Read\\n   ---\\n   /builds/cache/**\\n   ~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/builds/cache/**-->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/etc/**-->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--/builds/cache/-->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--</builds/cache/>-->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--<em>**/builds/cache/**</em>-->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--<em>/builds/cache/</em>-->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--\\n> **Read\\n/builds/cache/**\\n-->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--_/builds/cache/_-->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--~~/builds/cache/~~-->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="**/builds/cache/**">docs</a>\\n-absolute_path]': ('AssertionError:',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="</builds/cache/>">docs</a>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="</etc>">docs</a>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="<em>**/builds/cache/**</em>">docs</a>\\n-absolute_path]': ('AssertionError:',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href="**/builds/cache/**">docs</a>\\n-absolute_path]': ('AssertionError:',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href="<!--**/builds/cache/**-->">docs</a>\\n-absolute_path]': ('AssertionError:',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href="</builds/cache/>">docs</a>\\n-absolute_path]': ('AssertionError:',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a><b><c><d><e><f><g>text</g></f></e></d></c></b></a>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<div><em>/builds/cache/</em></div>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<div><span><em>**/builds/cache/**</em></span></div>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<div><span><em><b>/builds/cache/</b></em></span></div>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<em>**/builds/cache/**</em>next\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<em>/builds/cache/</em>(note)\\n-absolute_path]': ('AssertionError:',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<em>a</em><b>/builds/cache/</b>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<em>a</em><em><b>/builds/cache/</b></em>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<em>docs</em>**/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\\n> \\t\\t---\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> - ```\\n>   **Read\\n>   # heading\\n>   /builds/cache/**\\n>   ```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\\n> > /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> ```\\n> **Read\\n> > ```\\n> /builds/cache/**\\n> ```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Check **a**<b>/builds/cache/</b>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Check **a**<em><b>/builds/cache/</b></em>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger ***/builds/cache/*** here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger **/build-cache** here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger **/builds/cache/** here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger **_/builds/cache/_** here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger */2026.1* here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger */builds/cache/* here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger </build-cache> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger </builds/cache/> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger _**/builds/cache/**_ here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger __/builds/cache/__ here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger ___/builds/cache/___ here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger ~~/builds/cache/~~ here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger ~~/donn\\xc3\\xa9es~~ here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Nested **/builds/cache/ (see **the runbook**) first** here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Nested */builds/cache/ (see *the runbook*) first* here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Nested _**/builds/cache/ (see **the runbook**) first**_ here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See **/builds/cache/**\\n---\\nnext\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See **/builds/cache/**\\n===\\nnext\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Strike ~~/~~cache/file.md~~ here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Strong **label: /build-cache** here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Tag <em>/builds/cache/</em> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n   \\t***\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n  \\t# clean\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n  \\t---\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n \\t# clean\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n \\t---\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n*   \\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n\\t---\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n\\t===\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n\\t```\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n- -\\n\\n      ```\\n      **Read\\n      ```\\n      /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n- \\n  -\\n\\n      ```\\n      **Read\\n      ```\\n      /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n- item\\n\\n  -\\n\\n      ```\\n      **Read\\n      ```\\n      /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n-\\n    \\n    ```\\n    **Read\\n    ```\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n-\\n\\n    **Read\\n    # clean\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n-\\n\\n    **Read\\n    ===\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n-\\n\\n    ```\\n    **Read\\n    ```\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n1.\\n\\n    ```\\n    **Read\\n    ```\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n   ===\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n --\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n--   \\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n--\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n===\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n=\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> - **Read\\n> ===\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> -\\n> \\n>     ```\\n>     **Read\\n>     ```\\n>     /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> > **Read\\n> --\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n\\t**Read\\n\\t/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```\\n**Read\\n# h1\\n---\\n- item\\n/builds/cache/**\\n```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```\\n**Read\\n/builds/cache/**\\n```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```\\n**Read\\n> ```\\n/builds/cache/**\\n```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```text **/builds/cache/**\\nx\\n```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<br><b>/builds/cache/</b>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<div><b>/builds/cache/</b></div>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em> <b>/builds/cache/</b></em>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><!--note-->/2026</em>(note)\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><br/>/2026</em>(note)\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><br/>/builds/cache/</em>(note)\\n-absolute_path]': ('AssertionError:',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><br>/builds/cache/</em>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><div/>/2026</em>(note)\\n-absolute_path]': ('AssertionError:',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><div>/2026</em>(note)\\n-absolute_path]': ('AssertionError:',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><div>clean</div>/2026</em>(note)\\n-absolute_path]': ('AssertionError:',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><hr>/builds/cache/</em>(note)\\n-absolute_path]': ('AssertionError:',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><span/>/2026</em>(note)\\n-absolute_path]': ('AssertionError:',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<span/><b>/builds/cache/</b>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[~~~\\n**Read\\n/builds/cache/**\\n~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[~~~\\n**Read\\n> ~~~\\n/builds/cache/**\\n~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<basefont>/2026</basefont> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<body>/2026</body> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<caption>/2026</caption> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<center>/2026</center> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<colgroup>/2026</colgroup> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<dir>/2026</dir> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<em><menu>/2026</menu></em> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<em><menu>clean</menu>/2026</em> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<em><summary>clean</summary>/2026</em> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<frame>/2026</frame> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<frameset>/2026</frameset> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<head>/2026</head> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<html>/2026</html> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<iframe>/2026</iframe> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<legend>/2026</legend> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<menu/>/2026 here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<menu>/2026</menu> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<menu>/builds/cache/</menu> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<menuitem>/2026</menuitem> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<noframes>/2026</noframes> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<optgroup>/2026</optgroup> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<option>/2026</option> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<script>/2026</script> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<search>/2026</search> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<style>/2026</style> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<summary>/2026</summary> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<textarea>/2026</textarea> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<title>/2026</title> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n*\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n- **Read\\n  *\\n  /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n- **Read\\n  2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n1. **Read\\n   2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n> 2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n1\\xd9\\xa2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n\\xd9\\xa2) /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n\\xd9\\xa2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n\\xef\\xbc\\x92. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\\n\\xd9\\xa2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n\\xd9\\xa2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n<script>\\n**Read\\n\\n/2026**\\n</script>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> <!--\\n> > **Read\\n> /builds/cache/**\\n> -->\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **/file.md\\n<div>\\n**/builds/cache/**\\n</div>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **/file.md\\n<script>\\n> **Read\\n/builds/cache/**\\n</script>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n<!doctype html>\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n</script>\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n<br>\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n<hgroup>\\n/builds/cache/**\\n</hgroup>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n<span>\\n/builds/cache/**\\n</span>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\t<div>\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n\\xd9\\xa2. item\\n\\n    ```\\n    **Read\\n    ```\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </span/> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </DIV/> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </script /> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </span x=1> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </span\\xc2\\xa0> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See <span>a</span/> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See <span>a</span x=1> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </span>/builds/cache/ here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </span >/2026 here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\xe2\\x80\\xa8\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\xe2\\x80\\xa9\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\x0b\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\x0c\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\xc2\\x85\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n<div>\\n\\xe2\\x80\\xa8\\nSee **Read\\n\\xe2\\x80\\xa8\\n/builds/cache/**\\n</div>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n<\\xc5\\xbfcript>\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n<\\xc5\\xbfection>\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'drop_project_has_read_ack_check': {
        'test_promotion_queue_tracks_verified_project_read_acks_via_record_usage': ('assert q_store.skills[low_v2.ref].reuse_read_ack_count == 0', 'AssertionError: assert 1 == 0'),
    },
    'drop_project_head_match_check': {
        'test_promotion_queue_tracks_verified_project_read_acks_via_record_usage': ('assert q_store.skills[low_v1.ref].reuse_read_ack_count == 1', 'AssertionError: assert 2 == 1'),
    },
    'drop_missing_skill_ref_check': {
        'test_delivery_no_longer_eligible_after_pin_change_and_explicit_read': ('assert omit_err.value.code is ErrorCode.INVALID_INPUT', "AssertionError: assert <ErrorCode.NOT_FOUND: 'not_found'> is <ErrorCode.INVALID_INPUT: 'invalid_input'>"),
    },
    'allow_dormant_time_usage_after_restore': {
        'test_dormant_time_usage_stays_unadmitted_and_revoked_ack_id_stays_blocked': ('assert ev_dorm.valid_read_ack_count == 0', 'AssertionError: assert 1 == 0', "+  where 1 = DefaultSwitchEvaluation(eligible=False, reason='threshold_below_store_policy', valid_read_ack_count=1, dist"),
    },
    'drop_revoked_ack_id_retention': {
        'test_dormant_time_usage_stays_unadmitted_and_revoked_ack_id_stays_blocked': ('assert ev_cand.valid_read_ack_count == 4', 'AssertionError: assert 7 == 4', "+  where 7 = DefaultSwitchEvaluation(eligible=True, reason='eligible', valid_read_ack_count=7, distinct_repos=2, distinc"),
    },
    'drop_revoked_skill_digest_check': {
        'test_skill_revocation_redacts_across_all_scopes_pins_and_flows': ('assert read_res.status == "redacted"', "AssertionError: assert 'ok' == 'redacted'", '- redacted'),
    },
    'drop_restore_dormant_quarantine_check': {
        'test_restore_dormant_variant_refuses_revoked_quarantined_or_restricted_lineage': ('with pytest.raises(BrainError) as rest_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_tilde_from_posix_seg_chars': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Cache /~~cache/file.md here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Strike ~~/~~cache/file.md~~ here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'reject_clean_relative_glob_via_star_lookbehind': {
        'test_project_content_gate_allows_clean_relative_paths': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
    },
    'bind_multi_delivery_receipt_to_first_ref': {
        'test_delivery_no_longer_eligible_after_pin_change_and_explicit_read': ('assert multi_b_rcpt.delivery_id == dlv_multi and multi_b_rcpt.skill_ref == refs.beta_v1.ref', "AssertionError: assert ('dlv-3' == 'dlv-3'"),
    },
    'drop_event_id_dedup_on_usage': {
        'test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project': ('assert store.admitted_owner_delivery_indices == admitted_snapshot', 'assert {1, 2} == frozenset({1})', 'Extra items in the left set:'),
    },
    'drop_restricted_lineage_on_get_artifact': {
        'test_restricted_lineage_blocks_reads_deliveries_search_and_queue': ('assert read_res.status == "redacted"', "AssertionError: assert 'ok' == 'redacted'", '- redacted'),
    },
    'validate_rejected_revision_on_restore': {
        'test_restore_dormant_variant_refuses_revoked_quarantined_or_restricted_lineage': ('raise BrainError(ErrorCode.QUARANTINED, "skill_revoked_or_quarantined")', 'superbrain.core.errors.BrainError: quarantined: skill_revoked_or_quarantined'),
    },
    'drop_combined_bold_italic_underscore_regex': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--_/builds/cache/_-->\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger ***/builds/cache/*** here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger **_/builds/cache/_** here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger _**/builds/cache/**_ here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger __/builds/cache/__ here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Danger ___/builds/cache/___ here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[Nested _**/builds/cache/ (see **the runbook**) first**_ here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'allow_paired_star_cross_prose_glob': {
        'test_project_content_gate_allows_clean_relative_paths': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
    },
    'allow_channel_change_bypass_event_id_lock': {
        'test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project': ('assert store.admitted_owner_delivery_indices == admitted_snapshot', 'assert {1, 6, 7} == frozenset({1})', 'Extra items in the left set:'),
    },
    'lock_event_id_globally_without_identity_scope': {
        'test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project': ('assert ev_sq.valid_read_ack_count == 2', 'AssertionError: assert 0 == 2', 'valid_read_ack_count=0'),
    },
    'drop_lineage_evidence_digest_and_scope_binding': {
        'test_restricted_lineage_blocks_reads_deliveries_search_and_queue': ('assert read_mut.status == "redacted"', "AssertionError: assert 'ok' == 'redacted'", '- redacted'),
    },
    'drop_nested_balanced_bold_stack': {
        'test_project_content_gate_allows_clean_relative_paths': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
    },
    'drop_live_repo_owner_check_on_usage': {
        'test_record_usage_verifies_live_repo_ownership_and_prevents_stale_grant_replay_squat': ('assert ev_restored.valid_read_ack_count == 3', 'AssertionError: assert 0 == 3', 'valid_read_ack_count=0'),
    },
    'drop_register_repo_grant_pruning': {
        'test_record_usage_verifies_live_repo_ownership_and_prevents_stale_grant_replay_squat': ('assert (p_a2.principal_id, "repo-r11-t2") not in store.grants', "AssertionError: assert ('p-r11-a2', 'repo-r11-t2') not in"),
    },
    'pair_inline_wrappers_across_blocks': {
        'test_project_content_gate_allows_clean_relative_paths': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
    },
    'fail_open_at_wrapper_nesting_limit': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a><b><c><d><e><f><g>text</g></f></e></d></c></b></a>\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_quote_prefix_stripping': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_depth_change-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_depth_change-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_depth_change-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_nested_list-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_nested_list-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_nested_list-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[ordered_and_empty_list_sibling_exit_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[ordered_and_empty_list_sibling_exit_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[ordered_and_empty_list_sibling_exit_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_block_interrupts_paragraph_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_block_interrupts_paragraph_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_block_interrupts_paragraph_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
    },
    'flush_on_every_blockquote_line': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- > **Read\\n  > \\t\\t---\\n  > /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\\n\\xd9\\xa2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\\n> \\t\\t---\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\\n> > /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n   ===\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n --\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n--   \\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n--\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n===\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n=\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n> 2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> - **Read\\n> ===\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> > **Read\\n> --\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'drop_blockquote_depth_boundary_flush': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_depth_change-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_depth_change-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_depth_change-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_nested_list-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_nested_list-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_nested_list-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[indented_list_siblings-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[indented_list_siblings-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[indented_list_siblings-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[ordered_and_empty_list_sibling_exit_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[ordered_and_empty_list_sibling_exit_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[ordered_and_empty_list_sibling_exit_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
    },
    'drop_indented_list_block_split': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_nested_list-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_nested_list-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[blockquote_nested_list-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[indented_list_siblings-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[indented_list_siblings-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[indented_list_siblings-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[ordered_and_empty_list_sibling_exit_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[ordered_and_empty_list_sibling_exit_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[ordered_and_empty_list_sibling_exit_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
    },
    'drop_setext_heading_block_boundary': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[setext_headings-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[setext_headings-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[setext_headings-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
    },
    'drop_html_attr_posix_scan': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="</builds/cache/>">docs</a>\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="</etc>">docs</a>\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="<em>**/builds/cache/**</em>">docs</a>\\n-absolute_path]': ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
    },
    'drop_inline_tag_open_start_posix_check': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<em>/builds/cache/</em>(note)\\n-absolute_path]': ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><br/>/2026</em>(note)\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><br/>/builds/cache/</em>(note)\\n-absolute_path]': ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><div/>/2026</em>(note)\\n-absolute_path]': ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><div>/2026</em>(note)\\n-absolute_path]': ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><hr>/builds/cache/</em>(note)\\n-absolute_path]': ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><span/>/2026</em>(note)\\n-absolute_path]': ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
    },
    'insert_phantom_space_on_inline_html_tags': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-batch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-default_switch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-merge]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-batch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-default_switch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-merge]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
    },
    'mutate_register_repo_before_checkout_validation': {
        'test_register_repo_failure_keeps_policies_grants_principals_and_checkouts_unchanged': ('assert after.repo_policies == before.repo_policies, "repo_policies changed unexpectedly"', 'AssertionError: repo_policies changed unexpectedly'),
    },
    'drop_lazy_blockquote_continuation': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n--\\n/builds/cache/**\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n===\\n/builds/cache/**\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n1\\xd9\\xa2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n\\xd9\\xa2) /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n\\xd9\\xa2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n\\xef\\xbc\\x92. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\\n\\xd9\\xa2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\\n/builds/cache/**\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\\n/builds/cache/**\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> > **Read\\n> /builds/cache/**\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n   ===\\n/builds/cache/**\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n --\\n/builds/cache/**\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n--   \\n/builds/cache/**\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n--\\n/builds/cache/**\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n===\\n/builds/cache/**\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n=\\n/builds/cache/**\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> - **Read\\n> ===\\n> /builds/cache/**\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> > **Read\\n> --\\n> /builds/cache/**\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_fence_info_string_scan': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- ```text /builds/cache/\\n  rel\\n  ```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[1. ~~~bash /builds/cache/\\n   rel\\n   ~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```text **/builds/cache/**\\nx\\n```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```text /builds/cache/\\nx\\n```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[~~~bash /builds/cache/\\nx\\n~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'drop_quoted_gt_in_html_tag_scanner': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[angle_gt_and_quote_clean-batch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[angle_gt_and_quote_clean-default_switch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[angle_gt_and_quote_clean-merge]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_quoted_gt_and_void_tags-batch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_quoted_gt_and_void_tags-default_switch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_quoted_gt_and_void_tags-merge]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
    },
    'shrink_html_void_tags_to_minimal_four': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_quoted_gt_and_void_tags-batch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_quoted_gt_and_void_tags-default_switch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_quoted_gt_and_void_tags-merge]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
    },
    'drop_markdown_html_boundary_punctuation': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<em>**/builds/cache/**</em>next\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<em>docs</em>**/builds/cache/**\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'restore_unconditional_inline_tag_start_posix_check': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-batch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-default_switch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-merge]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-batch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-default_switch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-merge]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
    },
    'drop_html_comment_posix_scan': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/builds/cache/**-->\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/etc/**-->\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--/builds/cache/-->\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--<em>/builds/cache/</em>-->\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--_/builds/cache/_-->\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--~~/builds/cache/~~-->\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href="<!--**/builds/cache/**-->">docs</a>\\n-absolute_path]': ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><!--note-->/2026</em>(note)\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'use_backtracking_setext_hr_regex': {
        'test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs[dash_nonmatching]': ('AssertionError:',),
        'test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs[hr_nonmatching]': ('AssertionError:',),
    },
    'use_backtracking_html_tag_regex': {
        'test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs[html_unclosed_with_later_tag]': ('assert elapsed < 0.25', 'non-linear scan took'),
    },
    'drop_html_comment_wrapper_peeling': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/builds/cache/**-->\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--**/etc/**-->\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--</builds/cache/>-->\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--<em>**/builds/cache/**</em>-->\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--<em>/builds/cache/</em>-->\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--_/builds/cache/_-->\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<!--~~/builds/cache/~~-->\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href="<!--**/builds/cache/**-->">docs</a>\\n-absolute_path]': ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
    },
    'drop_html_attr_wrapper_peeling': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="</builds/cache/>">docs</a>\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="</etc>">docs</a>\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="<em>**/builds/cache/**</em>">docs</a>\\n-absolute_path]': ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
    },
    'flush_on_every_fence_body_line': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[  - > ~~~\\n    > **Read\\n    > - item\\n    > /builds/cache/**\\n    > ~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- ```\\n  **Read\\n  - bullet\\n  /builds/cache/**\\n  ```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[1. ~~~\\n   **Read\\n   ---\\n   /builds/cache/**\\n   ~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> - ```\\n>   **Read\\n>   # heading\\n>   /builds/cache/**\\n>   ```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> ```\\n> **Read\\n> > ```\\n> /builds/cache/**\\n> ```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```\\n**Read\\n# h1\\n---\\n- item\\n/builds/cache/**\\n```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```\\n**Read\\n/builds/cache/**\\n```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```\\n**Read\\n> ```\\n/builds/cache/**\\n```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[~~~\\n**Read\\n/builds/cache/**\\n~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[~~~\\n**Read\\n> ~~~\\n/builds/cache/**\\n~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'drop_trailing_gt_in_abs_posix_regex': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b alt="clean" title=">" href=/builds/cache/>docs</a>\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title = ">" href=/builds/cache/>docs</a>\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href=/builds/cache/>docs</a>\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x <b title=">" href=/etc>docs</a>\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title="x> <b title=">" href=/builds/cache/>docs</a>\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        "test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[<a title='x <b title='>' href=/builds/cache/>docs</a>\\n-absolute_path]": ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See =/etc> here.\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See href=/builds/cache/>docs\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See href=/etc>docs\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_last_comment_end_bound': {
        'test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[comment_early_close_then_unclosed]': ('assert dt_large < 0.70', 'O(N) large payload took'),
        'test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[comment_unclosed_with_gt]': ('assert dt_large < 0.70', 'O(N) large payload took'),
    },
    'drop_next_lt_bound_in_angle_scan': {
        'test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[angle_numeric_unclosed_with_gt]': ('assert dt_large < 0.70', 'O(N) large payload took'),
        'test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[close_tag_nbsp_unclosed_with_gt]': ('assert dt_large < 0.70', 'O(N) large payload took'),
        'test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[close_tag_unclosed_with_gt]': ('assert dt_large < 0.70', 'O(N) large payload took'),
        'test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[close_tag_whitespace_unclosed_with_gt]': ('assert dt_large < 0.70', 'O(N) large payload took'),
        'test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[comment_early_close_then_unclosed]': ('assert dt_large < 0.70', 'O(N) large payload took'),
        'test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[comment_unclosed_with_gt]': ('assert dt_large < 0.70', 'O(N) large payload took'),
        'test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[html_attr_unclosed_with_gt]': ('assert dt_large < 0.70', 'O(N) large payload took'),
    },
    'drop_list_prefix_stripping_before_fence': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[  - > ~~~\\n    > **Read\\n    > - item\\n    > /builds/cache/**\\n    > ~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- ```\\n  **Read\\n  - bullet\\n  /builds/cache/**\\n  ```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[1. ~~~\\n   **Read\\n   ---\\n   /builds/cache/**\\n   ~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> - ```\\n>   **Read\\n>   # heading\\n>   /builds/cache/**\\n>   ```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'shrink_list_fence_closing_indent': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
    },
    'drop_nested_inline_tag_sep_propagation': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-batch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-default_switch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-merge]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
    },
    'drop_recorded_usage_event_keys_snapshot_check': {
        'test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors': ('with pytest.raises(AssertionError, match="recorded_usage_event_keys changed unexpectedly"):', 'Failed: DID NOT RAISE AssertionError'),
    },
    'drop_list_continuation_fence_tracking': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
    },
    'drop_list_fence_dedent_close': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[list_fence_dedent_continuation_and_nested_void_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
    },
    'strip_excess_quotes_inside_fence': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> ```\\n> **Read\\n> > ```\\n> /builds/cache/**\\n> ```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[```\\n**Read\\n> ```\\n/builds/cache/**\\n```\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[~~~\\n**Read\\n> ~~~\\n/builds/cache/**\\n~~~\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'override_block_void_self_close_sep_with_prev_open': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><br/>/2026</em>(note)\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><br/>/builds/cache/</em>(note)\\n-absolute_path]': ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><div/>/2026</em>(note)\\n-absolute_path]': ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><div>/2026</em>(note)\\n-absolute_path]': ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><hr>/builds/cache/</em>(note)\\n-absolute_path]': ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><span/>/2026</em>(note)\\n-absolute_path]': ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
    },
    'drop_comment_start_posix_check': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><!--note-->/2026</em>(note)\\n-absolute_path]': ('with pytest.raises(BrainError) as batch_err:', 'Failed: DID NOT RAISE BrainError'),
    },
    'drop_close_block_start_posix_check': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[docs<em><div>clean</div>/2026</em>(note)\\n-absolute_path]': ('assert f"project_content_rejected:checklist.md:{expected_marker}" in batch_err.value.message', "AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'"),
    },
    'tab_count_as_one_col_in_measure_ws': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n  \\t\\t---\\n  /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- > **Read\\n  > \\t\\t---\\n  > /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\\n> \\t\\t---\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n  \\t# clean\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n  \\t---\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n \\t# clean\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n \\t---\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n\\t---\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n\\t===\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n\\t```\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\t<div>\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'drop_partial_tab_virtual_spaces': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[container_exit_and_tab_stop_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
    },
    'allow_non_one_ord_or_empty_list_interrupt': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n*   \\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n*\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n**Read\\n2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n- **Read\\n  *\\n  /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n- **Read\\n  2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n1. **Read\\n   2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n> 2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'allow_lazy_setext_underline': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n--\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n===\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n   ===\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n --\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n--   \\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n--\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n===\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> **Read\\n=\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> - **Read\\n> ===\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> > **Read\\n> --\\n> /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'keep_empty_list_open_across_blank': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n- -\\n\\n      ```\\n      **Read\\n      ```\\n      /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n- \\n  -\\n\\n      ```\\n      **Read\\n      ```\\n      /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n- item\\n\\n  -\\n\\n      ```\\n      **Read\\n      ```\\n      /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n-\\n    \\n    ```\\n    **Read\\n    ```\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n-\\n\\n    **Read\\n    # clean\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n-\\n\\n    **Read\\n    ===\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n-\\n\\n    ```\\n    **Read\\n    ```\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n1.\\n\\n    ```\\n    **Read\\n    ```\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n> -\\n> \\n>     ```\\n>     **Read\\n>     ```\\n>     /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'drop_list_has_content_across_blank': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
    },
    'close_nonempty_list_on_blank_line': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[lazy_hr_matched_setext_and_empty_list_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
    },
    'drop_all_matched_on_list_interrupt': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[ordered_and_empty_list_sibling_exit_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[ordered_and_empty_list_sibling_exit_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[ordered_and_empty_list_sibling_exit_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
    },
    'rescan_ws_per_list_frame_quadratic': {
        'test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[nested_list_depth_continuation_scaling]': ('AssertionError:', 'nested_list_depth_continuation_scaling:', 'assert dt_large'),
    },
    'rescan_hr_tail_per_nested_list_frame_quadratic': {
        'test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[nested_list_depth_continuation_scaling]': ('AssertionError:', 'nested_list_depth_continuation_scaling:', 'assert dt_large'),
    },
    'shrink_html_block_tags_omit_commonmark_type1_type6': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<basefont>/2026</basefont> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<body>/2026</body> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<caption>/2026</caption> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<center>/2026</center> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<colgroup>/2026</colgroup> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<dir>/2026</dir> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<em><menu>/2026</menu></em> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<em><menu>clean</menu>/2026</em> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<em><summary>clean</summary>/2026</em> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<frame>/2026</frame> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<frameset>/2026</frameset> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<head>/2026</head> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<html>/2026</html> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<iframe>/2026</iframe> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<legend>/2026</legend> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<menu>/2026</menu> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<menu>/builds/cache/</menu> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<menuitem>/2026</menuitem> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<noframes>/2026</noframes> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<optgroup>/2026</optgroup> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<option>/2026</option> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<script>/2026</script> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<search>/2026</search> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<style>/2026</style> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<summary>/2026</summary> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<textarea>/2026</textarea> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See docs<title>/2026</title> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'allow_unicode_digit_after_ascii_in_ord_marker': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n1\\xd9\\xa2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'allow_unicode_ord_list_first_char': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n1\\xd9\\xa2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n\\xd9\\xa2) /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n\\xd9\\xa2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[- **Read\\n\\xef\\xbc\\x92. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[> **Read\\n\\xd9\\xa2. /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n\\xd9\\xa2. item\\n\\n    ```\\n    **Read\\n    ```\\n    /builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'drop_html_block_paragraph_interrupt': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_block_interrupts_paragraph_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_block_interrupts_paragraph_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_block_interrupts_paragraph_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
    },
    'drop_type6_html_block_blank_end': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_block_interrupts_paragraph_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_block_interrupts_paragraph_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_block_interrupts_paragraph_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
    },
    'drop_type1_html_block_blank_preservation': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n<script>\\n**Read\\n\\n/2026**\\n</script>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'treat_unmatched_inline_close_tag_as_root_path': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_block_interrupts_paragraph_clean-batch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_block_interrupts_paragraph_clean-default_switch]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[html_block_interrupts_paragraph_clean-merge]': ('BrainError: invalid_input: project_content_rejected:examples.md:absolute_path',),
    },
    'allow_malformed_slash_or_attr_close_tag': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </span/> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </DIV/> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </script /> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See </span x=1> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See <span>a</span/> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[See <span>a</span x=1> here.\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'split_unicode_line_separators': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\xe2\\x80\\xa8\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\xe2\\x80\\xa9\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\x0b\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\x0c\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n\\xc2\\x85\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\n<div>\\n\\xe2\\x80\\xa8\\nSee **Read\\n\\xe2\\x80\\xa8\\n/builds/cache/**\\n</div>\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'drop_re_ascii_on_html_block_type1_open': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n<\\xc5\\xbfcript>\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'drop_re_ascii_on_html_block_type1_close': {
        'test_project_content_gate_allows_clean_relative_paths': ('AssertionError:',),
    },
    'drop_re_ascii_on_html_block_type6': {
        'test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources[\\nSee **Read\\n<\\xc5\\xbfection>\\n/builds/cache/**\\n-absolute_path]': ('Failed: DID NOT RAISE BrainError',),
    },
    'scan_unbounded_gt_on_close_tag': {
        'test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[close_tag_unclosed_with_gt]': ('AssertionError:', 'close_tag_unclosed_with_gt:', 'assert dt_large'),
        'test_project_content_gate_linear_scaling_ratio_on_large_html_inputs[close_tag_whitespace_unclosed_with_gt]': ('AssertionError:', 'close_tag_whitespace_unclosed_with_gt:', 'assert dt_large'),
    },
    'insert_phantom_space_on_closing_inline_html_tags': {
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[angle_gt_and_quote_clean-batch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[angle_gt_and_quote_clean-default_switch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[angle_gt_and_quote_clean-merge]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[comment_and_attr_clean_wrappers-batch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[comment_and_attr_clean_wrappers-default_switch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[comment_and_attr_clean_wrappers-merge]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-batch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-default_switch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[inline_html_zero_space-merge]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-batch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-default_switch]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
        'test_project_content_gate_allows_markdown_and_html_clean_blocks[nested_inline_html_and_list_fence_clean-merge]': ('raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")', 'superbrain.core.errors.BrainError: invalid_input: project_content_rejected:examples.md:absolute_path'),
    },
}


def _verify_call_failures(
    xml_path: Path,
    stdout: str,
    test_filter: str,
    expected_by_node: dict[str, tuple[str, ...]],
) -> tuple[bool, list[str], str]:
    if not xml_path.is_file():
        return False, [], "missing_junitxml"
    root = ET.parse(xml_path).getroot()
    if root.findall(".//error"):
        return False, [], f"unexpected_xml_errors={len(root.findall('.//error'))}"
    failing_by_node: dict[str, str] = {}
    for tc in root.findall(".//testcase"):
        failure = tc.find("failure")
        if failure is None:
            continue
        node = tc.attrib.get("name", "")
        if not node or node in failing_by_node:
            return False, sorted(failing_by_node), f"invalid_or_duplicate_node={node}"
        msg = failure.attrib.get("message", "")
        ftype = failure.attrib.get("type", "")
        body = failure.text or ""
        failing_by_node[node] = f"{ftype}\n{msg}\n{body}"
    if set(failing_by_node) != set(expected_by_node):
        return False, sorted(failing_by_node), (
            f"node_set_mismatch got={sorted(failing_by_node)} expected={sorted(expected_by_node)}"
        )
    for node, expected_tokens in expected_by_node.items():
        if not (node == test_filter or node.startswith(f"{test_filter}[")):
            return False, sorted(failing_by_node), f"unexpected_failing_node={node}"
        if not re.search(rf"(?m)^FAILED tests/integration/test_sp4_skill_promotion\.py::{re.escape(node)}(?:\s|$)", stdout):
            return False, sorted(failing_by_node), f"missing_stdout_failed_line={node}"
        assert expected_tokens, f"empty expected tokens for {node}"
        node_text = failing_by_node[node]
        missing = [tok for tok in expected_tokens if tok not in node_text]
        if missing:
            return False, sorted(failing_by_node), f"node={node} missing_call_tokens={missing}"
    return True, sorted(failing_by_node), ""


def main() -> int:
    assert set(EXPECTED_FAILURES) == {name for name, *_ in MUTANTS}, "EXPECTED_FAILURES key mismatch"
    src_text = (WS / "tests" / "support" / "sp4_promotion_fixtures.py").read_text(encoding="utf-8")
    for name, old, _new, _filter in MUTANTS:
        assert src_text.count(old) == 1, f"{name}: target snippet not unique/found (count={src_text.count(old)})"
    failed_mutants: list[str] = []
    with tempfile.TemporaryDirectory(prefix="sp4_mut_") as tmp:
        tmp_root = Path(tmp)
        for name, old, new, test_filter in MUTANTS:
            case_dir = tmp_root / name
            (case_dir / "tests" / "support").mkdir(parents=True)
            (case_dir / "tests" / "integration").mkdir(parents=True)
            for pkg in (case_dir / "tests", case_dir / "tests" / "support", case_dir / "tests" / "integration"):
                (pkg / "__init__.py").write_text("", encoding="utf-8")
            shutil.copy2(WS / "tests" / "conftest.py", case_dir / "tests" / "conftest.py")
            shutil.copy2(WS / "tests" / "support" / "clock.py", case_dir / "tests" / "support" / "clock.py")
            shutil.copy2(
                WS / "tests" / "support" / "inc2_fixture.py", case_dir / "tests" / "support" / "inc2_fixture.py"
            )
            fix_dst = case_dir / "tests" / "support" / "sp4_promotion_fixtures.py"
            test_dst = case_dir / "tests" / "integration" / "test_sp4_skill_promotion.py"
            shutil.copy2(WS / "tests" / "support" / "sp4_promotion_fixtures.py", fix_dst)
            shutil.copy2(WS / "tests" / "integration" / "test_sp4_skill_promotion.py", test_dst)
            _apply_mutation(fix_dst, old, new, name)

            xml_path = case_dir / "pytest-report.xml"
            env = {
                **os.environ,
                "PYTHONPATH": f"{case_dir}{os.pathsep}{WS / 'src'}",
            }
            proc = subprocess.run(
                [
                    str(PYTHON),
                    "-m",
                    "pytest",
                    "-vv",
                    "--tb=short",
                    "--import-mode=importlib",
                    "-p",
                    "no:cacheprovider",
                    f"--junitxml={xml_path}",
                    "-k",
                    test_filter,
                    "tests/integration/test_sp4_skill_promotion.py",
                ],
                cwd=str(case_dir),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            expected_by_node = EXPECTED_FAILURES[name]
            ok, nodes, detail = _verify_call_failures(xml_path, proc.stdout, test_filter, expected_by_node)
            has_expected = proc.returncode == 1 and ok
            status = "KILLED" if has_expected else f"INVALID_KILL(rc={proc.returncode})"
            print(f"[{status}] mutant={name} rc={proc.returncode} failures={len(nodes)} nodes={nodes}")
            if not has_expected:
                print("  DETAIL:", detail[:600])
                print("  CALL_HEAD:", "\n".join(line for line in (ET.parse(xml_path).getroot().find(".//failure").text or "").splitlines()[-6:]) if xml_path.is_file() and ET.parse(xml_path).getroot().find(".//failure") is not None else "")
                failed_mutants.append(name)
    total_assertions = sum(len(v) for v in EXPECTED_FAILURES.values())
    killed = len(MUTANTS) - len(failed_mutants)
    print(f"SUMMARY: killed={killed}/{len(MUTANTS)} assertions={total_assertions} failed={failed_mutants}")
    return 1 if failed_mutants else 0


if __name__ == "__main__":
    raise SystemExit(main())
````
<!-- sp4-4-mutation-runner:end -->

</details>

  - Observed KILLED results across all 150 entries (`840` individual failing node assertions) in `MUTANTS` above (`old -> new` verbatim in `MUTANTS`, non-placeholder `-k` filter on each line, verified strictly via per-node `--junitxml` parsing with `rc == 1`, `0` XML `<error>`s, exact `set(failing_by_node) == set(expected_by_node)`, anchored `(?m)^FAILED tests/integration/test_sp4_skill_promotion\.py::{re.escape(node)}(?:\s|$)` stdout line, and `EXPECTED_FAILURES[name][node]` call-phase tokens inside that node's `<failure>` element):
  1. `partial_commit_on_epoch_fail` (`-k test_batch_approval_rejects_changed_epoch_or_resource`, `MUTANTS[0]`: validate+apply inside loop instead of validating whole batch first) -> KILLED (`AssertionError: skills table changed unexpectedly`).
  2. `leak_repo_x_evidence_to_repo_y` (`-k test_promotion_keeps_source_evidence_private_and_repo_pin_stable`, `MUTANTS[1]`: drop `ev.repo_id != repo_id` ACL check) -> KILLED (`Failed: DID NOT RAISE BrainError`).
  3. `leak_repo_x_evidence_after_promotion` (`-k test_promotion_keeps_source_evidence_private_and_repo_pin_stable`, `MUTANTS[2]`: allow evidence read when linked to `OWNER` skill) -> KILLED (`assert_batch_promotion_transition`: `assert after.evidence_acl[(ev_id, reader_repo_id)] == "not_found"`).
  4. `shift_repo_pin_on_default_change` (`-k test_default_switch_threshold_boundary_read_ack_only`, `MUTANTS[3]`: rewrite `repo_pins` to `cand_ref` on default switch) -> KILLED (`4` exact call failures `[0-3]`, `[0-5]`, `[1-3]`, `[1-5]` on `assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-def")] == var_a.ref`).
  5. `count_served_only_as_read_ack` (`-k test_default_switch_threshold_boundary_read_ack_only`, `MUTANTS[4]`: drop `not ev.has_read_ack` guard) -> KILLED (`6` exact call failures `[-1-3]`, `[-1-5]`, `[0-3]`, `[0-5]`, `[1-3]`, `[1-5]` on `assert ev.valid_read_ack_count == ack_count`).
  6. `drop_project_content_check` (`-k test_atomic_whole_batch_refusal_matrix`, `MUTANTS[5]`: bypass `check_project_content` in `_validate_promotion_item`) -> KILLED (`5` exact call failures across all 5 `project_content_*` parameter cases).
  7. `shift_pin_when_variant_goes_dormant` (`-k test_dormant_idle_threshold_and_restore_without_shifting_pins`, `MUTANTS[6]`: delete `repo_pins` when variant sweeps dormant) -> KILLED (`4` exact call failures `[0-30]`, `[0-90]`, `[1-30]`, `[1-90]` on `KeyError: ('owner-dan', 'repo-x', 'grp-dorm')`).
  8. `drop_signer_revoked_guard` (`-k test_atomic_whole_batch_refusal_matrix`, `MUTANTS[7]`: skip `signer.revoked` check) -> KILLED (`[signer_revoked-unauthenticated-signer_revoked]` `Failed: DID NOT RAISE BrainError`).
  9. `drop_wrong_owner_item_guard` (`-k test_atomic_whole_batch_refusal_matrix`, `MUTANTS[8]`: skip `rec.owner_id != manifest.owner_id` check) -> KILLED (`[wrong_owner_item-not_found-wrong_owner:skill-alien]` `Failed: DID NOT RAISE BrainError`).
  10. `drop_status_active_guard` (`-k test_atomic_whole_batch_refusal_matrix`, `MUTANTS[9]`: skip `rec.status is not SkillStatus.ACTIVE` check) -> KILLED (`AssertionError` expecting `skill_not_active:skill-script`).
  11. `drop_default_changed_guard_on_default_switch` (`-k test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable`, `MUTANTS[10]`: skip `current_default_variant != proposal.current_default_variant` check) -> KILLED (`AssertionError` expecting `default_changed_since_proposal`).
  12. `drop_source_head_guard_on_merge_approve` (`-k test_approve_variant_merge_refuses_stale_quarantined_or_unsigned`, `MUTANTS[11]`: allow stale source head in `_validate_merge_sources(..., missing_as_not_found=False)`) -> KILLED (`[source_variant_advanced]` `Failed: DID NOT RAISE BrainError`).
  13. `accept_exact_expiry_instant` (`-k test_atomic_whole_batch_refusal_matrix`, `MUTANTS[12]`: use `now > approval.expires_at` instead of `>=`) -> KILLED (`[exact_expiry_instant-revision_conflict-approval_expired]` `Failed: DID NOT RAISE BrainError`).
  14. `drop_issued_nonce_check` (`-k test_atomic_whole_batch_refusal_matrix`, `MUTANTS[13]`: skip `issued_nonce is None` check) -> KILLED (`[unissued_nonce-unauthenticated-unissued_nonce]` `Failed: DID NOT RAISE BrainError`).
  15. `drop_risk_policy_version_check` (`-k test_atomic_whole_batch_refusal_matrix`, `MUTANTS[14]`: skip `RISK_POLICY_VERSION` fence) -> KILLED (`[risk_policy_version_mismatch]` `Failed: DID NOT RAISE BrainError`).
  16. `drop_manifest_store_id_check` (`-k test_atomic_whole_batch_refusal_matrix`, `MUTANTS[15]`: skip `manifest.store_id != self.store_id` check) -> KILLED (`AssertionError` expecting `manifest_store_id_mismatch`).
  17. `consume_nonce_before_batch_validation` (`-k test_refused_batch_merge_and_default_keep_nonce_unconsumed_for_retry`, `MUTANTS[16]`: add `approval.nonce` to `consumed_nonces` before `_validate_promotion_item`) -> KILLED (`AssertionError` on retry nonce).
  18. `drop_read_ack_head_ref_check` (`-k test_default_switch_isolates_acks_and_rates_to_exact_head_ref`, `MUTANTS[17]`: drop `ev.skill_ref != head_ref` check) -> KILLED (`AssertionError: assert 5 == 0`).
  19. `drop_merge_target_unused_check` (`-k test_variant_merge_refuses_existing_variant_or_skill_id_and_racing_proposals`, `MUTANTS[18]`: noop `_ensure_merge_target_unused`) -> KILLED (`Failed: DID NOT RAISE BrainError`).
  20. `drop_skill_digest_quarantine_check` (`-k test_quarantine_blocks_across_all_scopes_and_pins`, `MUTANTS[19]`: drop `rec.ref.digest in self.quarantined_digests`) -> KILLED (`AssertionError` expecting `redacted`).
  21. `drop_merge_output_exec_and_quarantine_check` (`-k test_approve_variant_merge_refuses_stale_quarantined_or_unsigned`, `MUTANTS[20]`: skip live scripted-resource check in `approve_variant_merge`) -> KILLED (`5` exact call failures: `AssertionError: assert 'merged_closure_mismatch' in 'merged_resources_tampered'` on `[merged_resources_tampered]` plus `4` `Failed: DID NOT RAISE BrainError` across `merged_output_executable_mutated`, `merged_output_command_ref_mutated`, `merged_output_resource_quarantined`, and `merged_output_skill_digest_quarantined`).
  22. `drop_machine_id_from_forbidden_idents` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[21]`: omit `p.machine_id` from `_forbidden_identifiers`) -> KILLED (`Failed: DID NOT RAISE BrainError`).
  23. `drop_delivery_task_id_check` (`-k test_delivery_no_longer_eligible_after_pin_change_and_explicit_read`, `MUTANTS[22]`: drop `task_id is None or d_task != task_id` check) -> KILLED (`Failed: DID NOT RAISE BrainError`).
  24. `reject_unsorted_wire_approval` (`-k test_approval_wire_roundtrip_across_batch_merge_and_default_switch`, `MUTANTS[23]`: compare raw `resource_digests` tuple instead of sorted) -> KILLED (`BrainError: revision_conflict: approval_resource_closure_or_risk_mismatch`).
  25. `keep_stale_project_head_after_promotion` (`-k test_unpinned_source_repo_receives_owner_default_switch_and_owner_head_updates`, `MUTANTS[24]`: keep `project_heads[head_key]` after promotion) -> KILLED (`AssertionError`).
  26. `skip_merge_propose_precheck` (`-k test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined`, `MUTANTS[25]`: noop `_validate_merge_sources` in `propose_variant_merge`) -> KILLED (`8` exact parameter call failures).
  27. `stale_pin_beats_quarantine_on_delivery` (`-k test_delivery_no_longer_eligible_after_pin_change_and_explicit_read`, `MUTANTS[26]`: run `_candidate_for_group` ahead of `_is_blocked`) -> KILLED (`AssertionError: 'no_longer_eligible' == 'redacted'`).
  28. `drop_single_component_root_path_regex` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[27]`: disable `_ABS_POSIX_ROOT_RE`) -> KILLED (`29` exact single-segment parameter call failures: `AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'` on `<a href='/build-cache'>docs</a>` and `<a title='>' href='/build-cache'>docs</a>` plus `27` `Failed: DID NOT RAISE BrainError` cases including `<!--**/etc/**-->`, `<a title="</etc>">docs</a>`, `<a title="x <b title=">" href=/etc>docs</a>`, `<input value=/etc/>docs`, `See =/etc> here.`, `See href=/etc>docs`, `\n<script>\n**Read\n\n/2026**\n</script>`, and all `7` malformed/Unicode closing-tag cases `</span/>`, `</DIV/>`, `</script />`, `</span x=1>`, `</span\u00a0>`, `<span>a</span/>`, & `<span>a</span x=1>`).
  29. `drop_resource_filename_content_check` (`-k test_project_content_gate_rejects_forbidden_resource_filenames`, `MUTANTS[28]`: omit `res.name` from `check_project_content`) -> KILLED (`Failed: DID NOT RAISE BrainError`).
  30. `drop_read_ack_id_uniqueness_check` (`-k test_default_switch_rejects_low_diversity_duplicate_ack_cross_epoch_and_inferior_success`, `MUTANTS[29]`: drop `ev.read_ack_id in seen_acks`) -> KILLED (`AssertionError: assert 2 == 1`).
  31. `drop_default_switch_script_metadata_check` (`-k test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable`, `MUTANTS[30]`: drop scripted resource check in `apply_default_switch`) -> KILLED (`2` exact call failures on `candidate_executable_mutated` & `candidate_command_ref_mutated`: `AssertionError: assert <ErrorCode.REVISION_CONFLICT: 'revision_conflict'> is <ErrorCode.INVALID_INPUT: 'invalid_input'>`).
  32. `drop_delivery_principal_check` (`-k test_delivery_no_longer_eligible_after_pin_change_and_explicit_read`, `MUTANTS[31]`: drop `d_principal != principal.principal_id`) -> KILLED (`Failed: DID NOT RAISE BrainError`).
  33. `drop_delivery_repo_check` (`-k test_delivery_no_longer_eligible_after_pin_change_and_explicit_read`, `MUTANTS[32]`: drop `d_repo != repo_id`) -> KILLED (`Failed: DID NOT RAISE BrainError`).
  34. `allow_refused_or_synthetic_delivery_usage` (`-k test_refused_and_synthetic_delivery_reads_never_count_or_refresh_dormancy`, `MUTANTS[33]`: skip `_verify_receipt_binding` in `_is_verified_delivery_event`) -> KILLED (`AssertionError: assert 6 == 0`).
  35. `drop_merge_propose_output_quarantine_check` (`-k test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined`, `MUTANTS[34]`: skip `_check_merged_output_quarantined` in `propose_variant_merge`) -> KILLED (`2` exact call failures: `Failed: DID NOT RAISE BrainError` across `quarantined_merged_resource` & `quarantined_merged_ref_digest`).
  36. `drop_default_switch_evidence_drift_check` (`-k test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable`, `MUTANTS[35]`: skip `att.* != proposal.*` equality checks in `apply_default_switch`) -> KILLED (`3` exact call failures: `Failed: DID NOT RAISE BrainError` across `candidate_evidence_drifted_still_eligible`, `default_evidence_drifted_still_eligible`, & `default_failure_only_drifted_still_eligible`).
  37. `drop_backtick_and_numeric_path_regex` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[36]`: omit backtick from boundary lookbehind/lookahead) -> KILLED (`10` exact backticked, numeric, & Type-1 `<script>` blank-preservation parameter call failures: `Failed: DID NOT RAISE BrainError`).
  38. `drop_unicode_and_dotted_numeric_path_regex` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[37]`: drop `\u0300-\u036f\u1dc0-\u1dff.%~+-` from `_POSIX_SEG_CHARS`) -> KILLED (`9` exact Unicode, dotted-numeric, & tilde parameter call failures: `Failed: DID NOT RAISE BrainError`).
  39. `mark_only_head_dormant` (`-k test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant`, `MUTANTS[38]`: flip status only on `head_ref` instead of all `OWNER` revisions) -> KILLED (`AssertionError`).
  40. `swallow_unexpected_acl_errors` (`-k test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors`, `MUTANTS[39]`: catch `BrainError` unconditionally in `capture_state`) -> KILLED (`Failed: DID NOT RAISE BrainError`).
  41. `drop_ack_task_required` (`-k test_default_switch_rejects_low_diversity_duplicate_ack_cross_epoch_and_inferior_success`, `MUTANTS[40]`: drop `ev.task_id.strip()` check in `_verify_receipt_binding`) -> KILLED (`AssertionError: assert 2 == 1`).
  42. `collide_resource_digest_keys_with_skill_ref` (`-k test_approval_wire_roundtrip_across_batch_merge_and_default_switch`, `MUTANTS[41]`: use unprefixed `res.name` in batch `build_promotion_approval_message`) -> KILLED (`BrainError: invalid_input: duplicate resource digest name`).
  43. `collide_merge_and_default_resource_digest_keys` (`-k test_approval_wire_roundtrip_across_batch_merge_and_default_switch`, `MUTANTS[42]`: use unprefixed `res.name` in merge `build_variant_merge_approval_message`) -> KILLED (`BrainError: invalid_input: duplicate resource digest name`).
  44. `collide_default_switch_resource_digest_keys` (`-k test_approval_wire_roundtrip_across_batch_merge_and_default_switch`, `MUTANTS[43]`: use unprefixed `res.name` in default switch `build_default_switch_approval_message`) -> KILLED (`BrainError: invalid_input: duplicate resource digest name`).
  45. `drop_receipt_binding_and_retroactive_check` (`-k test_delivery_read_issues_unique_receipt_one_to_one_and_blocks_retroactive_events`, `MUTANTS[44]`: allow retroactive/mismatched-task `rcpt` in `_verify_receipt_binding`) -> KILLED (`AssertionError: assert 1 == 0`).
  46. `allow_receipt_dormancy_replay` (`-k test_delivery_read_issues_unique_receipt_one_to_one_and_blocks_retroactive_events`, `MUTANTS[45]`: drop `dormancy_refreshed_receipts` idempotency guard) -> KILLED (`AssertionError: variant_activity == mid_t2` regressed to `mid_t`).
  47. `serve_dormant_preexisting_delivery_unpinned` (`-k test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant`, `MUTANTS[46]`: allow `DORMANT` Delivery retry without calling `_candidate_for_group`) -> KILLED (`AssertionError: 'ok' != 'no_longer_eligible'`).
  48. `drop_signer_key_digest_check` (`-k test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops`, `MUTANTS[47]`: omit `signer.key_digest != expected_digest`) -> KILLED (`Failed: DID NOT RAISE BrainError`).
  49. `drop_signer_enrolled_pubkey_verify` (`-k test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops`, `MUTANTS[48]`: trust caller signature unconditionally inside `verify_enrolled_signer_signature`) -> KILLED (`Failed: DID NOT RAISE BrainError`).
  50. `drop_deliveries_and_receipts_snapshot_check` (`-k test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors`, `MUTANTS[49]`: skip `deliveries` & `issued_served_receipts` assertions in `assert_promotion_state_unchanged`) -> KILLED (`AssertionError: Regex 'deliveries changed unexpectedly'`).
  51. `drop_promotion_queue_reuse_sort` (`-k test_promotion_queue_orders_by_reuse_count_before_insertion_and_skill_id`, `MUTANTS[50]`: omit `-rec.reuse_read_ack_count` sort key) -> KILLED (`AssertionError: ('skill-alpha-low', 1, 1, 1) != ('skill-zeta-high', 1, 1, 9)`).
  52. `drop_create_delivery_nomination_check` (`-k test_create_delivery_refuses_unnominated_cross_repo_superseded_or_dormant_refs`, `MUTANTS[51]`: omit `_candidate_for_group` check in `create_delivery`) -> KILLED (`Failed: DID NOT RAISE BrainError`).
  53. `drop_usage_principal_check` (`-k test_usage_authenticates_principal_and_uses_server_served_at_for_dormancy`, `MUTANTS[52]`: bypass principal verification in `record_usage`) -> KILLED (`AssertionError: assert 1 == 0`).
  54. `use_caller_observed_at_for_dormancy` (`-k test_usage_authenticates_principal_and_uses_server_served_at_for_dormancy`, `MUTANTS[53]`: record `event.observed_at` instead of server `rcpt.served_at`) -> KILLED (`AssertionError: 2027-03-05 != store.now`).
  55. `drop_project_reuse_ack_increment` (`-k test_promotion_queue_tracks_verified_project_read_acks_via_record_usage`, `MUTANTS[54]`: remove `reuse_read_ack_count + 1` update in `record_usage`) -> KILLED (`AssertionError: assert 0 == 1` on `assert q_store.skills[low_v1.ref].reuse_read_ack_count == 1`).
  56. `drop_threshold_config_positive_bounds` (`-k test_default_threshold_config_bounds_and_apply_enforces_live_store_policy`, `MUTANTS[55]`: noop `_validate_positive_int`) -> KILLED (`Failed: DID NOT RAISE BrainError`).
  57. `drop_evaluate_and_apply_live_threshold_policy_check` (`-k test_default_threshold_config_bounds_and_apply_enforces_live_store_policy`, `MUTANTS[56]`: bypass `_is_threshold_config_compatible` in both `evaluate_default_switch` and `apply_default_switch`) -> KILLED (`AssertionError: assert True is False`).
  58. `drop_apply_live_threshold_policy_check` (`-k test_default_threshold_config_bounds_and_apply_enforces_live_store_policy`, `MUTANTS[57]`: bypass `_is_threshold_config_compatible` only in `apply_default_switch`) -> KILLED (`AssertionError: 'threshold_policy_changed'` vs `'threshold_no_longer_met:threshold_below_store_policy'`).
  59. `drop_multi_segment_trailing_slash_regex` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[58]`: drop trailing `/?` on `_ABS_POSIX_MULTI_RE`) -> KILLED (`130` exact multi-segment trailing-slash parameter call failures across inline/blockquote/fence/HTML/tab-expanded/lazy-Setext/empty-list/non-interrupting list/Unicode-digit-marker/Unicode-line-sep/long-`s`/HTML-block cases, comprising `125` `Failed: DID NOT RAISE BrainError` cases plus `5` `privacy_filter_redacted` assertion mismatches on `<a href="/builds/cache/">docs</a>`, `<a title="**/builds/cache/**">docs</a>`, `<a title="x <b title=">" href="**/builds/cache/**">docs</a>`, `<a title="x <b title=">" href="<!--**/builds/cache/**-->">docs</a>`, and `<a title="x <b title=">" href="</builds/cache/>">docs</a>`).
  60. `drop_authority_and_seq_snapshot_check` (`-k test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors`, `MUTANTS[59]`: skip `admitted_owner_delivery_indices`, `recorded_usage_event_keys`, `delivery_seq`, and `receipt_seq` snapshot assertions; `recorded_usage_event_keys` is independently tested by #120) -> KILLED (`Failed: DID NOT RAISE AssertionError`).
  61. `drop_signer_sk_channel_pair_check` (`-k test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops`, `MUTANTS[60]`: remove `is_sk == (signer.channel in ...)` pairing check) -> KILLED (`Failed: DID NOT RAISE BrainError`).
  62. `allow_superseded_delivery_retry_post_restore` (`-k test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant`, `MUTANTS[61]`: allow superseded ACTIVE non-head when no pin set) -> KILLED (`AssertionError: 'no_longer_eligible'` vs `'ok'`).
  63. `allow_pre_promotion_project_read_ack` (`-k test_pre_promotion_project_and_dormant_receipts_never_promote_or_requalify`, `MUTANTS[62]`: drop `rcpt.issued_scope`/`issued_status` checks in `record_usage`) -> KILLED (`AssertionError: assert 1 == 0` at `test_pre_promotion_project_and_dormant_receipts_never_promote_or_requalify`).
  64. `allow_cross_variant_ack_id_reuse` (`-k test_pre_promotion_project_and_dormant_receipts_never_promote_or_requalify`, `MUTANTS[63]`: filter by candidate `(owner_id, group_id, variant_id, head_ref)` before global `seen_acks` check in `_valid_read_ack_events`) -> KILLED (`AssertionError: assert 5 == 4`).
  65. `drop_issuance_dormancy_refresh` (`-k test_delivery_served_receipt_refreshes_dormancy_on_issuance_and_explicit_receipt_isolation`, `MUTANTS[64]`: skip immediate `variant_activity` update at `get_artifact` issuance) -> KILLED (`AssertionError: datetime(2026, 12, 6, 10, 0) == datetime(2027, 3, 5, 10, 0)`).
  66. `allow_explicit_receipt_as_delivery` (`-k test_delivery_served_receipt_refreshes_dormancy_on_issuance_and_explicit_receipt_isolation`, `MUTANTS[65]`: drop `rcpt.read_mode != "delivery"` / `delivery_id` check in `_verify_receipt_binding`) -> KILLED (`AssertionError: assert 1 == 0` with `valid_read_ack_count=1`).
  67. `reject_stricter_caller_threshold_policy` (`-k test_stricter_default_threshold_config_than_store_policy_succeeds_on_evaluate_and_apply`, `MUTANTS[66]`: revert `apply_default_switch` check to `proposal.threshold_config != self.default_threshold_config`) -> KILLED (`BrainError: revision_conflict: threshold_policy_changed`).
  68. `drop_skill_revocation_check` (`-k test_skill_revocation_redacts_across_all_scopes_pins_and_flows`, `MUTANTS[67]`: return `False` in `_is_revoked`) -> KILLED (`AssertionError: - redacted / + ok`).
  69. `drop_markdown_emphasis_angle_path_regex` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[68]`: short-circuit `_block_has_abs_posix_path` directly to `_has_raw_abs_posix(block)`) -> KILLED (`184` exact inline/blockquote/Setext/fence/tab/lazy-Setext/empty-list/non-interrupting list/Unicode-digit-marker/Unicode-line-sep/long-`s`/HTML-block/Type-7-or-close-tag/angle/comment/attr/boundary/nested wrapper & `(note)` call failures: `12` `AssertionError` `privacy_filter_redacted` cases plus `172` `Failed: DID NOT RAISE BrainError` cases including Type 1–6 block HTML tags, malformed closing tags, multi-line/literal-`>`/list/blockquote fences, tab-expanded & lazy Setext/ATX/empty-list-blank paragraphs, `Check **a**<em><b>/builds/cache/</b></em>`, `docs<span/><b>/builds/cache/</b>`, `docs<em><br/>/2026</em>(note)`, `docs<em><!--note-->/2026</em>(note)`, `<!--/builds/cache/-->`, and depth-7 `<a>...</a>`).
  70. `drop_project_has_read_ack_check` (`-k test_promotion_queue_tracks_verified_project_read_acks_via_record_usage`, `MUTANTS[69]`: omit `event.has_read_ack` guard in `record_usage` `PROJECT` branch) -> KILLED (`AssertionError: assert 1 == 0`).
  71. `drop_project_head_match_check` (`-k test_promotion_queue_tracks_verified_project_read_acks_via_record_usage`, `MUTANTS[70]`: omit `proj_head == rec.ref` guard in `record_usage` `PROJECT` branch) -> KILLED (`AssertionError: assert 2 == 1`).
  72. `drop_missing_skill_ref_check` (`-k test_delivery_no_longer_eligible_after_pin_change_and_explicit_read`, `MUTANTS[71]`: raise `NOT_FOUND` instead of `INVALID_INPUT: missing_skill_ref` when `skill_ref is None`) -> KILLED (`AssertionError: BrainError('not_found: not found') != INVALID_INPUT`).
  73. `allow_dormant_time_usage_after_restore` (`-k test_dormant_time_usage_stays_unadmitted_and_revoked_ack_id_stays_blocked`, `MUTANTS[72]`: replace `admitted_owner_delivery_indices` check with lazy `_verify_receipt_binding` in `_valid_read_ack_events`) -> KILLED (`AssertionError: assert 1 == 0`).
  74. `drop_revoked_ack_id_retention` (`-k test_dormant_time_usage_stays_unadmitted_and_revoked_ack_id_stays_blocked`, `MUTANTS[73]`: skip revoked/quarantined/dormant events before adding to `seen_acks` in `_valid_read_ack_events`) -> KILLED (`AssertionError: assert 7 == 4`).
  75. `drop_revoked_skill_digest_check` (`-k test_skill_revocation_redacts_across_all_scopes_pins_and_flows`, `MUTANTS[74]`: check `rec.ref in self.revoked_skill_refs` without `revoked_skill_digests` in `_is_revoked`) -> KILLED (`AssertionError: - redacted / + ok`).
  76. `drop_restore_dormant_quarantine_check` (`-k test_restore_dormant_variant_refuses_revoked_quarantined_or_restricted_lineage`, `MUTANTS[75]`: remove revocation/quarantine/lineage check in `restore_dormant_variant`) -> KILLED (`Failed: DID NOT RAISE BrainError`).
  77. `drop_tilde_from_posix_seg_chars` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[76]`: remove `~` from `_POSIX_SEG_CHARS`) -> KILLED (`2` exact call failures on `/~~cache/file.md`).
  78. `reject_clean_relative_glob_via_star_lookbehind` (`-k test_project_content_gate_allows_clean_relative_paths`, `MUTANTS[77]`: include `*` in `_POSIX_LEFT_CHARS` and `_ABS_POSIX_ROOT_RE` lookbehind/lookahead) -> KILLED (`BrainError: invalid_input: project_content_rejected:examples.md:absolute_path` on `docs/**/file.md`).
  79. `bind_multi_delivery_receipt_to_first_ref` (`-k test_delivery_no_longer_eligible_after_pin_change_and_explicit_read`, `MUTANTS[78]`: bind `ServedReceiptRecord.skill_ref` to `nominated[0]` instead of requested `skill_ref`) -> KILLED (`AssertionError: 'skill-alpha' != 'skill-beta'`).
  80. `drop_event_id_dedup_on_usage` (`-k test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project`, `MUTANTS[79]`: remove `dedup_key in self.recorded_usage_event_keys` early return in `record_usage`) -> KILLED (`AssertionError: assert {1, 2} == frozenset({1})`).
  81. `drop_restricted_lineage_on_get_artifact` (`-k test_restricted_lineage_blocks_reads_deliveries_search_and_queue`, `MUTANTS[80]`: use `_is_quarantined_or_revoked(rec)` instead of `_is_blocked(rec)` in `get_artifact`) -> KILLED (`AssertionError: assert 'ok' == 'redacted'`).
  82. `validate_rejected_revision_on_restore` (`-k test_restore_dormant_variant_refuses_revoked_quarantined_or_restricted_lineage`, `MUTANTS[81]`: validate all `_variant_owner_records` including `REJECTED` siblings instead of only `dormant_records`) -> KILLED (`BrainError: quarantined: skill_revoked_or_quarantined`).
  83. `drop_combined_bold_italic_underscore_regex` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[82]`: drop `***`, `___`, `__`, and `_` wrappers from `_PAIRED_INLINE_SPECS`) -> KILLED (`7` exact call failures: `<!--_/builds/cache/_-->`, `***/builds/cache/***`, `___/builds/cache/___`, `_**/builds/cache/**_`, `**_/builds/cache/_**`, `__/builds/cache/__`, `Nested _**/builds/cache/ (see **the runbook**) first**_`).
  84. `allow_paired_star_cross_prose_glob` (`-k test_project_content_gate_allows_clean_relative_paths`, `MUTANTS[83]`: switch `_mask_balanced_inline_pairs` from LIFO `pop()` to FIFO `pop(0)`) -> KILLED (`BrainError: invalid_input: project_content_rejected:examples.md:absolute_path` on `Check **/file.md and **the runbook** first`).
  85. `allow_channel_change_bypass_event_id_lock` (`-k test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project`, `MUTANTS[84]`: skip `recorded_usage_event_keys` check/lock on `mcp_explicit`/`local_file` channels) -> KILLED (`AssertionError: assert {1, 6, 7} == frozenset({1})`).
  86. `lock_event_id_globally_without_identity_scope` (`-k test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project`, `MUTANTS[85]`: deduplicate across store-wide `event_id` without `(owner_id, repo_id, principal_id)` scoping) -> KILLED (`AssertionError: assert 0 == 2` with `valid_read_ack_count=0`).
  87. `drop_lineage_evidence_digest_and_scope_binding` (`-k test_restricted_lineage_blocks_reads_deliveries_search_and_queue`, `MUTANTS[86]`: check `ev_id in evidences` without matching `(owner_id, repo_id, kind, digest)`) -> KILLED (`AssertionError: assert 'ok' == 'redacted'`).
  88. `drop_nested_balanced_bold_stack` (`-k test_project_content_gate_allows_clean_relative_paths`, `MUTANTS[87]`: clear outer stack frame when nested delimiter opens inside `_mask_balanced_inline_pairs`, forcing > `_MAX_WRAPPER_PASSES` passes on 300-deep bold prose) -> KILLED (`BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`).
  89. `drop_live_repo_owner_check_on_usage` (`-k test_record_usage_verifies_live_repo_ownership_and_prevents_stale_grant_replay_squat`, `MUTANTS[88]`: omit live `rp is not None and rp.owner_id == principal.owner_id` check inside `record_usage`) -> KILLED (`AssertionError: assert 0 == 3` with `valid_read_ack_count=0`).
  90. `drop_register_repo_grant_pruning` (`-k test_record_usage_verifies_live_repo_ownership_and_prevents_stale_grant_replay_squat`, `MUTANTS[89]`: omit `self.grants` owner-mismatch pruning inside `register_repo`) -> KILLED (`AssertionError: assert ('p-r11-a2', 'repo-r11-t2') not in ...`).
  91. `pair_inline_wrappers_across_blocks` (`-k test_project_content_gate_allows_clean_relative_paths`, `MUTANTS[90]`: bypass `_iter_inline_blocks` and run `_block_has_abs_posix_path(text)` directly across paragraph boundaries) -> KILLED (`BrainError: invalid_input: project_content_rejected:examples.md:absolute_path`).
  92. `fail_open_at_wrapper_nesting_limit` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[91]`: return `"", False, False` instead of `"", True, False` when `open_depth > _MAX_WRAPPER_PASSES` inside `_strip_tags_and_scan_attrs`) -> KILLED (`Failed: DID NOT RAISE BrainError` on `<a><b><c><d><e><f><g>text</g></f></e></d></c></b></a>`).
  93. `drop_quote_prefix_stripping` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[92]`: disable `ch == ">"` matching inside `_try_match_container` across `_iter_inline_blocks`) -> KILLED (`21` exact `INVALID_INPUT` call failures across `blockquote_depth_change`, `blockquote_nested_list`, `container_exit_and_tab_stop_clean`, `lazy_hr_matched_setext_and_empty_list_clean`, `list_fence_dedent_continuation_and_nested_void_clean`, `ordered_and_empty_list_sibling_exit_clean`, & `html_block_interrupts_paragraph_clean` on `batch`/`merge`/`default_switch` via `_run_clean_content_through_gate`).
  94. `flush_on_every_blockquote_line` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[93]`: flush before appending any line while `"quote"` sits in `containers` inside `_iter_inline_blocks`) -> KILLED (`17` exact call failures: `Failed: DID NOT RAISE BrainError` across lazy blockquote, `\n> **Read\n> 2. /builds/cache/**`, `> **Read\n\u0662. /builds/cache/**`, Setext, & tab-expanded blockquote cases).
  95. `drop_blockquote_depth_boundary_flush` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[94]`: omit `_trim_containers` + `_flush()` when `new_containers` opens inside `_iter_inline_blocks`) -> KILLED (`12` exact `INVALID_INPUT` call failures across `blockquote_depth_change`, `blockquote_nested_list`, `indented_list_siblings`, & `ordered_and_empty_list_sibling_exit_clean` on `batch`/`merge`/`default_switch`).
  96. `drop_indented_list_block_split` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[95]`: abort list matching when `col > 0 and line[nonws_idx] != ">"` inside `_try_match_container`) -> KILLED (`15` exact `INVALID_INPUT` call failures across `blockquote_nested_list`, `container_exit_and_tab_stop_clean`, `indented_list_siblings`, `list_fence_dedent_continuation_and_nested_void_clean`, & `ordered_and_empty_list_sibling_exit_clean` on `batch`/`merge`/`default_switch`).
  97. `drop_setext_heading_block_boundary` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[96]`: replace Setext/HR `_flush()` with `pass` inside `_iter_inline_blocks`) -> KILLED (`9` exact `INVALID_INPUT` call failures across `container_exit_and_tab_stop_clean`, `lazy_hr_matched_setext_and_empty_list_clean`, & `setext_headings` on `batch`/`merge`/`default_switch`).
  98. `drop_html_attr_posix_scan` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[97]`: omit `_html_attrs_have_abs_posix(attrs, _depth=_depth + 1)` inside `_strip_tags_and_scan_attrs`) -> KILLED (`3` exact call failures: `Failed: DID NOT RAISE BrainError` on `<a title="</builds/cache/>">docs</a>` & `<a title="</etc>">docs</a>`, plus `AssertionError` `privacy_filter_redacted` on `<a title="<em>**/builds/cache/**</em>">docs</a>`).
  99. `drop_inline_tag_open_start_posix_check` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[98]`: omit opening-tag `gt + 1` context-aware POSIX check inside `_strip_tags_and_scan_attrs`) -> KILLED (`7` exact call failures: `1` `Failed: DID NOT RAISE BrainError` on `docs<em><br/>/2026</em>(note)` plus `6` `AssertionError` `privacy_filter_redacted` cases across `<em>/builds/cache/</em>(note)`, `docs<em><br/>/builds/cache/</em>(note)`, `docs<em><div/>/2026</em>(note)`, `docs<em><div>/2026</em>(note)`, `docs<em><hr>/builds/cache/</em>(note)`, & `docs<em><span/>/2026</em>(note)`).
  100. `insert_phantom_space_on_inline_html_tags` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[99]`: append `" "` unconditionally on opening inline HTML tags instead of keeping opening inline tags spacer-free) -> KILLED (`6` exact `INVALID_INPUT` call failures across `inline_html_zero_space` & `nested_inline_html_and_list_fence_clean` on `batch`/`merge`/`default_switch`; matched closing inline tags are independently verified by #150).
  101. `mutate_register_repo_before_checkout_validation` (`-k test_register_repo_failure_keeps_policies_grants_principals_and_checkouts_unchanged`, `MUTANTS[100]`: validate `checkout_ids` after updating `repo_policies`, `grants`, and `registered_principals` inside `register_repo`) -> KILLED (`AssertionError: repo_policies changed unexpectedly`).
  102. `drop_lazy_blockquote_continuation` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[101]`: flush unconditionally on `not all_matched` without allowing lazy continuation inside `_iter_inline_blocks`) -> KILLED (`18` exact call failures: `Failed: DID NOT RAISE BrainError` across the `3` pure lazy blockquote cases `> **Read\n/builds/cache/**`, `> > **Read\n> /builds/cache/**`, & `> > **Read\n/builds/cache/**`, all `5` non-ASCII Unicode ordered-list continuation cases (`- **Read\n1\u0662. ...`, `- **Read\n\u0662) ...`, `- **Read\n\u0662. ...`, `- **Read\n\uff12. ...`, `> **Read\n\u0662. ...`), plus all `10` lazy Setext cases `> **Read\n===`, `- **Read\n===`, `- **Read\n--`, etc.).
  103. `drop_fence_info_string_scan` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[102]`: omit `blocks.append(info)` when opening a fenced code block inside `_iter_inline_blocks`) -> KILLED (`5` exact call failures: `Failed: DID NOT RAISE BrainError` across ```` ```text /builds/cache/\nx\n``` ````, `~~~bash /builds/cache/\nx\n~~~`, ```` ```text **/builds/cache/**\nx\n``` ````, `- ```text /builds/cache/\n  rel\n  ``` `, & `1. ~~~bash /builds/cache/\n   rel\n   ~~~`).
  104. `drop_quoted_gt_in_html_tag_scanner` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[103]`: match `>` unconditionally without quote tracking inside `_find_html_tag_end`) -> KILLED (`6` exact `INVALID_INPUT` call failures across `angle_gt_and_quote_clean` & `html_quoted_gt_and_void_tags` on `batch`/`merge`/`default_switch`).
  105. `shrink_html_void_tags_to_minimal_four` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[104]`: shrink `_HTML_VOID_TAGS` to `{"br", "hr", "img", "wbr"}`) -> KILLED (`3` exact `INVALID_INPUT` call failures across `html_quoted_gt_and_void_tags` on `batch`/`merge`/`default_switch` from unclosed `<input type=text>` tags).
  106. `drop_markdown_html_boundary_punctuation` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[105]`: drop `>` from `pre_chars` and `<` from `post_chars` inside `_PAIRED_INLINE_SPECS`) -> KILLED (`2` exact call failures: `Failed: DID NOT RAISE BrainError` on `**/builds/cache/**<em>next</em>` & `<em>docs</em>**/builds/cache/**`).
  107. `restore_unconditional_inline_tag_start_posix_check` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[106]`: unconditionally set `effective_sep_before = True` inside `_strip_tags_and_scan_attrs`) -> KILLED (`6` exact `INVALID_INPUT` call failures across `inline_html_zero_space` & `nested_inline_html_and_list_fence_clean` on `batch`/`merge`/`default_switch` for `docs<em>/runbook.md</em>` & nested inline tags).
  108. `drop_html_comment_posix_scan` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[107]`: skip `<!--...-->` HTML comment extraction and POSIX scan inside `_strip_tags_and_scan_attrs`) -> KILLED (`8` exact call failures: `Failed: DID NOT RAISE BrainError` across `7` direct HTML comments including `docs<em><!--note-->/2026</em>(note)` plus `AssertionError` `privacy_filter_redacted` on `<a title="x <b title=">" href="<!--**/builds/cache/**-->">docs</a>`).
  109. `use_backtracking_setext_hr_regex` (`-k test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs`, `MUTANTS[108]`: replace linear `_is_setext_or_hr(line, *, start, col, virt_sp, allow_setext)` scan with catastrophic-backtracking regex) -> KILLED (`2` exact call failures: `AssertionError` `non-linear scan took ...` on `hr_nonmatching` & `dash_nonmatching`).
  110. `use_backtracking_html_tag_regex` (`-k test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs`, `MUTANTS[109]`: replace linear `_find_html_tag_end` with backtracking `re.match` on `text[start:]`) -> KILLED (`1` exact call failure: `AssertionError` `non-linear scan took ...` on `html_unclosed_with_later_tag`).
  111. `drop_html_comment_wrapper_peeling` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[110]`: check `_has_raw_abs_posix` instead of `_has_abs_posix_path(..., _depth=_depth + 1)` inside HTML comments) -> KILLED (`8` exact call failures: `Failed: DID NOT RAISE BrainError` across `7` direct HTML comments plus `AssertionError` `privacy_filter_redacted` on `<a title="x <b title=">" href="<!--**/builds/cache/**-->">docs</a>`).
  112. `drop_html_attr_wrapper_peeling` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[111]`: check `_has_raw_abs_posix(attrs)` instead of `_html_attrs_have_abs_posix(attrs, _depth=_depth + 1)` inside HTML attributes) -> KILLED (`3` exact call failures on `<a title="</builds/cache/>">docs</a>`, `<a title="</etc>">docs</a>`, & `<a title="<em>**/builds/cache/**</em>">docs</a>`).
  113. `flush_on_every_fence_body_line` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[112]`: flush every non-blank line inside `open_fence` via `_flush()` + `blocks.append(tail)` instead of accumulating `_slice_from_cursor(raw_line, idx, virt_sp)` via `current`) -> KILLED (`10` exact `Failed: DID NOT RAISE BrainError` call failures across all multi-line & literal-`>` fenced code blocks ```` ```\n**Read\n/builds/cache/**\n``` ````, `~~~\n**Read\n/builds/cache/**\n~~~`, ```` ```\n**Read\n# h1\n---\n- item\n/builds/cache/**\n``` ````, ```` ```\n**Read\n> ```\n/builds/cache/**\n``` ````, `~~~\n**Read\n> ~~~\n/builds/cache/**\n~~~`, ```` > ```\n> **Read\n> > ```\n> /builds/cache/**\n> ``` ````, `- ```...`, `1. ~~~...`, `> - ```...`, & `  - > ~~~\n    > **Read...`).
  114. `drop_trailing_gt_in_abs_posix_regex` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[113]`: drop `<>` from trailing boundary lookaheads in `_ABS_POSIX_MULTI_RE` and `_ABS_POSIX_ROOT_RE`) -> KILLED (`9` exact `Failed: DID NOT RAISE BrainError` call failures across all `6` `<a title="x <b title=">" href=/...>` cross-tag cases plus `See =/etc> here.`, `See href=/builds/cache/>docs`, & `See href=/etc>docs`).
  115. `drop_last_comment_end_bound` (`-k test_project_content_gate_linear_scaling_ratio_on_large_html_inputs`, `MUTANTS[114]`: call unbounded `block.find("-->", lt + 4)` instead of bounding via `last_comment_end`) -> KILLED (`2` exact call failures: `AssertionError: ... O(N) large payload took ... < 0.7` on `comment_early_close_then_unclosed` & `comment_unclosed_with_gt`).
  116. `drop_next_lt_bound_in_angle_scan` (`-k test_project_content_gate_linear_scaling_ratio_on_large_html_inputs`, `MUTANTS[115]`: call unbounded `block.find(">", lt + 1)` before `block.find("<", lt + 1)` in fallback angle scan) -> KILLED (`7` exact call failures: `AssertionError: ... O(N) large payload took ... < 0.7` across `angle_numeric_unclosed_with_gt`, `close_tag_nbsp_unclosed_with_gt`, `close_tag_unclosed_with_gt`, `close_tag_whitespace_unclosed_with_gt`, `comment_early_close_then_unclosed`, `comment_unclosed_with_gt`, & `html_attr_unclosed_with_gt`).
  117. `drop_list_prefix_stripping_before_fence` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[116]`: skip matching list container markers before ```` ``` ````/`~~~` inside `_try_match_container`) -> KILLED (`4` exact `Failed: DID NOT RAISE BrainError` call failures across `- ```...`, `1. ~~~...`, `> - ```...`, & `  - > ~~~\n    > **Read...`).
  118. `shrink_list_fence_closing_indent` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[117]`: measure closing fence leading indent against column `0` (`_measure_ws(raw_line, 0, 0, 0)[1] <= 3`) instead of post-container `ws_cols <= 3` inside `_iter_inline_blocks`) -> KILLED (`9` exact `INVALID_INPUT` call failures across `container_exit_and_tab_stop_clean`, `lazy_hr_matched_setext_and_empty_list_clean`, & `list_fence_dedent_continuation_and_nested_void_clean` on `batch`/`merge`/`default_switch`).
  119. `drop_nested_inline_tag_sep_propagation` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[118]`: revert to `effective_sep_before = lt in sep_before` without `prev_open_end`/`prev_open_sep`/`prev_close_end` propagation) -> KILLED (`3` exact `INVALID_INPUT` call failures across `nested_inline_html_and_list_fence_clean` on `batch`/`merge`/`default_switch`).
  120. `drop_recorded_usage_event_keys_snapshot_check` (`-k test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors`, `MUTANTS[119]`: omit `recorded_usage_event_keys` from `capture_state` snapshot diffing) -> KILLED (`1` exact `Failed: DID NOT RAISE AssertionError` call failure on `test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors`).
  121. `drop_list_continuation_fence_tracking` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[120]`: skip matching enclosing `"list"` continuation indentation while `open_fence is not None` inside `_iter_inline_blocks`) -> KILLED (`12` exact `INVALID_INPUT` call failures across `container_exit_and_tab_stop_clean`, `lazy_hr_matched_setext_and_empty_list_clean`, `list_fence_dedent_continuation_and_nested_void_clean`, & `nested_inline_html_and_list_fence_clean` on `batch`/`merge`/`default_switch`).
  122. `drop_list_fence_dedent_close` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[121]`: call `_trim_containers(matched)` without `_flush(); open_fence = None` when `matched < f_depth` exits container inside `_iter_inline_blocks`) -> KILLED (`6` exact `INVALID_INPUT` call failures across `container_exit_and_tab_stop_clean` & `list_fence_dedent_continuation_and_nested_void_clean` on `batch`/`merge`/`default_switch`).
  123. `strip_excess_quotes_inside_fence` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[122]`: strip extra `"quote"` markers beyond `f_depth` on fence interior lines inside `_iter_inline_blocks`) -> KILLED (`3` exact `Failed: DID NOT RAISE BrainError` call failures across ```` ```\n**Read\n> ```\n/builds/cache/**\n``` ````, `~~~\n**Read\n> ~~~\n/builds/cache/**\n~~~`, & ```` > ```\n> **Read\n> > ```\n> /builds/cache/**\n> ``` ````).
  124. `override_block_void_self_close_sep_with_prev_open` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[123]`: evaluate `lt == prev_open_end` ahead of `tag in _HTML_BLOCK_OR_VOID_TAGS or self_close` inside `_strip_tags_and_scan_attrs`) -> KILLED (`6` exact call failures: `Failed: DID NOT RAISE BrainError` on `docs<em><br/>/2026</em>(note)` plus `5` `AssertionError` `privacy_filter_redacted` cases across `docs<em><br/>/builds/cache/</em>(note)`, `docs<em><div/>/2026</em>(note)`, `docs<em><div>/2026</em>(note)`, `docs<em><hr>/builds/cache/</em>(note)`, & `docs<em><span/>/2026</em>(note)`).
  125. `drop_comment_start_posix_check` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[124]`: omit `_starts_with_abs_posix(block, end_c + 3)` after `<!--...-->` HTML comments inside `_strip_tags_and_scan_attrs`) -> KILLED (`1` exact `Failed: DID NOT RAISE BrainError` call failure on `docs<em><!--note-->/2026</em>(note)`).
  126. `drop_close_block_start_posix_check` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[125]`: omit `_starts_with_abs_posix(block, gt + 1)` on matched closing block/void tags inside `_strip_tags_and_scan_attrs`) -> KILLED (`1` exact call failure: `AssertionError: assert 'project_content_rejected:checklist.md:absolute_path' in 'project_content_rejected:privacy_filter_redacted'` on `docs<em><div>clean</div>/2026</em>(note)`).
  127. `tab_count_as_one_col_in_measure_ws` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[126]`: advance width/column by `1` instead of `4 - (c % 4)` for `\t` in `_measure_ws`) -> KILLED (`11` exact `Failed: DID NOT RAISE BrainError` call failures across `- **Read\n  \t\t---`, `- > **Read\n  > \t\t---`, `> **Read\n> \t\t---`, `\n**Read\n  \t# clean`, `\n**Read\n  \t---`, `\n**Read\n \t# clean`, `\n**Read\n \t---`, `\n**Read\n\t---`, `\n**Read\n\t===`, `\n**Read\n\t``` `, & `\nSee **Read\n\t<div>\n/builds/cache/**`).
  128. `drop_partial_tab_virtual_spaces` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[127]`: drop remaining virtual spaces `virt_sp = 0` when splitting a tab across a container boundary inside `_consume_cols`) -> KILLED (`3` exact `INVALID_INPUT` call failures across `container_exit_and_tab_stop_clean` on `batch`/`merge`/`default_switch`).
  129. `allow_non_one_ord_or_empty_list_interrupt` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[128]`: disable the `in_paragraph and (is_ord_non_one or after_idx == n)` guard inside `_try_match_container`) -> KILLED (`7` exact `Failed: DID NOT RAISE BrainError` call failures across `\n**Read\n2. /builds/cache/**\n`, `\n**Read\n*   \n/builds/cache/**\n`, `\n> **Read\n> 2. /builds/cache/**\n`, `\n- **Read\n  2. /builds/cache/**\n`, `\n1. **Read\n   2. /builds/cache/**\n`, `\n**Read\n*\n/builds/cache/**\n`, & `\n- **Read\n  *\n  /builds/cache/**\n`).
  130. `allow_lazy_setext_underline` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[129]`: omit `all_matched` from `allow_setext=all_matched and in_paragraph and not new_containers` inside `_iter_inline_blocks`) -> KILLED (`10` exact `Failed: DID NOT RAISE BrainError` call failures across all `10` lazy Setext cases `\n> **Read\n===`, `\n> **Read\n=`, `\n> **Read\n--`, `\n> **Read\n   ===`, `\n> **Read\n --`, `\n> **Read\n--   `, `- **Read\n===`, `- **Read\n--`, `\n> - **Read\n> ===`, & `\n> > **Read\n> --`).
  131. `keep_empty_list_open_across_blank` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[130]`: remove `if not c_has_content: break` when matching `"list"` across blank lines inside `_iter_inline_blocks`) -> KILLED (`9` exact `Failed: DID NOT RAISE BrainError` call failures across all `9` empty-list-after-blank cases including `-`, `1.`, `> -`, `-\n    \n`, `- -`, `- item\n\n  -`, & `- \n  -`).
  132. `drop_list_has_content_across_blank` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[131]`: omit marking matched containers `has_content=True` on non-blank lines inside `_iter_inline_blocks`) -> KILLED (`3` exact `INVALID_INPUT` call failures across `lazy_hr_matched_setext_and_empty_list_clean` on `batch`/`merge`/`default_switch`).
  133. `close_nonempty_list_on_blank_line` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[132]`: `break` unconditionally for `"list"` on blank lines even when `c_has_content` is `True`) -> KILLED (`6` exact `INVALID_INPUT` call failures across `lazy_hr_matched_setext_and_empty_list_clean` & `list_fence_dedent_continuation_and_nested_void_clean` on `batch`/`merge`/`default_switch`).
  134. `drop_all_matched_on_list_interrupt` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[133]`: pass `in_paragraph=in_paragraph and not new_containers` instead of `all_matched and in_paragraph and not new_containers` to `_try_match_container`) -> KILLED (`3` exact `INVALID_INPUT` call failures across `ordered_and_empty_list_sibling_exit_clean` on `batch`/`merge`/`default_switch`).
  135. `rescan_ws_per_list_frame_quadratic` (`-k test_project_content_gate_linear_scaling_ratio_on_large_html_inputs`, `MUTANTS[134]`: revert batched `run_consumed` list matching & `quote_indices` blank jump to per-frame `_consume_cols` inside `_iter_inline_blocks`) -> KILLED (`1` exact `AssertionError` `('AssertionError:', 'nested_list_depth_continuation_scaling:', 'assert dt_large')` call failure on `nested_list_depth_continuation_scaling` with `n_large=5000`).
  136. `rescan_hr_tail_per_nested_list_frame_quadratic` (`-k test_project_content_gate_linear_scaling_ratio_on_large_html_inputs`, `MUTANTS[135]`: bypass `hr_min_start` caching and call `_is_setext_or_hr(..., allow_setext=False)` per list frame) -> KILLED (`1` exact `AssertionError` `('AssertionError:', 'nested_list_depth_continuation_scaling:', 'assert dt_large')` call failure on `nested_list_depth_continuation_scaling` with `n_large=5000`).
  137. `shrink_html_block_tags_omit_commonmark_type1_type6` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[136]`: revert `_HTML_BLOCK_OR_VOID_TAGS` from `75` tags to the pre-Round-19 `38`-tag explicit block set (`52` total including `14` `_HTML_VOID_TAGS`) omitting the `23` missing CommonMark Type 1 & Type 6 block tags) -> KILLED (`27` exact `Failed: DID NOT RAISE BrainError` call failures across all `27` non-self-closing CommonMark Type 1/6 block HTML tag cases in `covers`).
  138. `allow_unicode_digit_after_ascii_in_ord_marker` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[137]`: widen `_ORD_MARKER_RE` from `r"[0-9]{1,9}[.)]"` to `r"\d{1,9}[.)]"`) -> KILLED (`1` exact `Failed: DID NOT RAISE BrainError` call failure on `- **Read\n1\u0662. /builds/cache/**`).
  139. `allow_unicode_ord_list_first_char` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[138]`: widen `"0" <= ch <= "9"` + `_ORD_MARKER_RE` to `ch.isdigit()` + `re.compile(r"\d{1,9}[.)]")` inside `_try_match_container`) -> KILLED (`6` exact `Failed: DID NOT RAISE BrainError` call failures across `- **Read\n1\u0662. /builds/cache/**`, `- **Read\n\u0662) /builds/cache/**`, `- **Read\n\u0662. /builds/cache/**`, `- **Read\n\uff12. /builds/cache/**`, `> **Read\n\u0662. /builds/cache/**`, & `\n\u0662. item\n\n    \`\`\`\n    **Read\n    \`\`\`\n    /builds/cache/**`).
  140. `drop_html_block_paragraph_interrupt` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[139]`: bypass `_match_html_block_open(raw_line, nonws_idx)` in `_iter_inline_blocks`) -> KILLED (`3` exact `INVALID_INPUT` call failures across `html_block_interrupts_paragraph_clean` on `batch`/`merge`/`default_switch`).
  141. `drop_type6_html_block_blank_end` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[140]`: keep `open_html` open across blank lines even when `close_re is None` for Type 6 HTML blocks) -> KILLED (`3` exact `INVALID_INPUT` call failures across `html_block_interrupts_paragraph_clean` on `batch`/`merge`/`default_switch`).
  142. `drop_type1_html_block_blank_preservation` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[141]`: flush unconditionally on blank lines even when `close_re is not None` inside an open Type 1–5 HTML block) -> KILLED (`1` exact `Failed: DID NOT RAISE BrainError` call failure on `\n<script>\n**Read\n\n/2026**\n</script>`).
  143. `treat_unmatched_inline_close_tag_as_root_path` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[142]`: emit `f" /{raw_name} "` unconditionally instead of `_HTML_SAFE_UNMATCHED_CLOSE_TAGS` lookup in `_strip_tags_and_scan_attrs` so unmatched closing inline tags like `</span>` synthesize `/span`) -> KILLED (`3` exact `INVALID_INPUT` call failures across `html_block_interrupts_paragraph_clean` on `batch`/`merge`/`default_switch`).
  144. `allow_malformed_slash_or_attr_close_tag` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[143]`: widen `_HTML_CLOSE_TAG_END_RE` from `r"[ \t\n\f\r]*>"` to `r"(?:/|[ \t\n\f\r][^<]*)?>"` so slash/attribute-bearing closing tags pass CommonMark §6.6 validation) -> KILLED (`6` exact `Failed: DID NOT RAISE BrainError` call failures across `See </span/> here.`, `See </DIV/> here.`, `See </script /> here.`, `See </span x=1> here.`, `See <span>a</span/> here.`, & `See <span>a</span x=1> here.`).
  145. `split_unicode_line_separators` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[144]`: revert `_split_commonmark_lines(text)` back to `text.splitlines()` inside `_iter_inline_blocks`) -> KILLED (`6` exact `Failed: DID NOT RAISE BrainError` call failures across `\nSee **Read\n\u2028\n/builds/cache/**`, `\nSee **Read\n\u2029\n/builds/cache/**`, `\nSee **Read\n\x0b\n/builds/cache/**`, `\nSee **Read\n\x0c\n/builds/cache/**`, `\nSee **Read\n\x85\n/builds/cache/**`, & `\n<div>\n\u2028\nSee **Read\n\u2028\n/builds/cache/**\n</div>`).
  146. `drop_re_ascii_on_html_block_type1_open` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[145]`: drop `| re.ASCII` from `_HTML_BLOCK_TYPE1_OPEN_RE`) -> KILLED (`1` exact `Failed: DID NOT RAISE BrainError` call failure on `\nSee **Read\n<\u017fcript>\n/builds/cache/**`).
  147. `drop_re_ascii_on_html_block_type1_close` (`-k test_project_content_gate_allows_clean_relative_paths`, `MUTANTS[146]`: drop `| re.ASCII` from `_HTML_BLOCK_TYPE1_CLOSE_RE`) -> KILLED (`1` exact `AssertionError` call failure asserting `<script>\na\n</\u017fcript>\n\nb\n</script>\n` remains one Type 1 HTML block).
  148. `drop_re_ascii_on_html_block_type6` (`-k test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `MUTANTS[147]`: drop `| re.ASCII` from `_HTML_BLOCK_TYPE6_OPEN_RE`) -> KILLED (`1` exact `Failed: DID NOT RAISE BrainError` call failure on `\nSee **Read\n<\u017fection>\n/builds/cache/**`).
  149. `scan_unbounded_gt_on_close_tag` (`-k test_project_content_gate_linear_scaling_ratio_on_large_html_inputs`, `MUTANTS[148]`: replace `_HTML_CLOSE_TAG_END_RE.match(block, hdr.end())` inside `if hdr.group(1):` with `block.find(">", hdr.end(), min(text_len, last_gt + 1))` scanning forward past `<` and disallowed characters) -> KILLED (`2` exact `AssertionError` `('AssertionError:', ... 'assert dt_large')` call failures across `close_tag_unclosed_with_gt` & `close_tag_whitespace_unclosed_with_gt`).
  150. `insert_phantom_space_on_closing_inline_html_tags` (`-k test_project_content_gate_allows_markdown_and_html_clean_blocks`, `MUTANTS[149]`: append `" "` unconditionally on matched closing inline HTML tags inside `if hdr.group(1):` instead of keeping closing inline tags spacer-free) -> KILLED (`12` exact `INVALID_INPUT` call failures across `angle_gt_and_quote_clean`, `comment_and_attr_clean_wrappers`, `inline_html_zero_space`, & `nested_inline_html_and_list_fence_clean` on `batch`/`merge`/`default_switch`).

## 8. Review Remediation Fix Notes (3-Part Notes) & 11-Lens Check

### Stage-1 Fix Notes (Round-1 `@reviewer` F1–F4, M1–M4)

#### Stage-1 F1 (Lens 2 + Lens 10: Preserve commit-time `revision_epoch` on surviving items)
1. **Invariant:** A committed skill revision retains the `revision_epoch` in which it was committed; refusal must come from the target ref no longer existing or no longer matching the manifest/head, never from comparing every item's epoch against the store's current `restore_epoch`.
2. **Sibling sweep:** Checked `_validate_promotion_item` (fixed here), `prepare_task` / `search_knowledge` / `get_artifact` (look up by exact `SkillRef` without filtering against `restore_epoch` — holds), `_valid_read_ack_events` (matches exact `head_ref` — holds), `approve_variant_merge` (uses source `SkillRef`s across epochs — holds), and `apply_default_switch` (pins exact `candidate_ref` — holds).
3. **Lens table:**
   1. Crash between durable steps: `holds` (validation precedes writes).
   2. Restore, rollback, migration: `fixed here` (surviving epoch-1 item promotes with epoch-2 item on fresh approval).
   3. Old binaries/data, version fences: `holds` (`schema_version` fence enforced).
   4. Every path to same invariant: `holds` (promotion, delivery, read, search, default switch).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded in-memory fixture store).
   6. Authority, identity, scope: `holds` (fresh approval required post-restore).
   7. Fail closed at limits/unknown: `holds` (missing/replaced `SkillRef` raises `REVISION_CONFLICT`).
   8. What actually left and to whom: `holds` (evidence stays private to `repo-x`).
   9. World outside daemon: `not applicable` (in-memory store epoch).
   10. Evidence and oracles: `fixed here` (positive twin added; refusal asserts `skill-beta`).
   11. Document agrees with itself: `fixed here` (§5 and §7 updated).

#### Stage-1 F2 (Lens 10 + Lens 11: Unshadowed refusal guards & exact `(code, reason)` oracle assertions)
1. **Invariant:** Every negative case in a refusal matrix must fail solely at its own guard and assert the exact expected error code and reason so dropping any single guard kills its corresponding test row.
2. **Sibling sweep:** Checked `revoke_signer` (fixed here: detached from `trust_generation`), `wrong_owner_item` (fixed here: `source_repo_id=refs.repo_x`), `pending_approval_scripted_item` vs `scripted_resource_unactivated` (split), plus merge and default-switch matrices (exact `(ErrorCode, reason)` asserted).
3. **Lens table:**
   1. Crash between durable steps: `holds` (all matrix rows assert `assert_promotion_state_unchanged`).
   2. Restore, rollback, migration: `holds` (`trust_generation_bumped`, `policy_locked` distinct).
   3. Old binaries/data, version fences: `holds` (`unsupported_schema_version` asserts `UNSUPPORTED_VERSION`).
   4. Every path to same invariant: `holds` (shared `_verify_signed_approval` across all 3 approval operations).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded in-memory fixture).
   6. Authority, identity, scope: `fixed here` (unshadowed auth/owner/status/action assertions).
   7. Fail closed at limits/unknown: `holds` (every error path asserts exact code & reason).
   8. What actually left and to whom: `holds` (`project_content_*` and `lineage_restricted` distinct).
   9. World outside daemon: `not applicable` (in-memory fixture).
   10. Evidence and oracles: `fixed here` (per-guard mutants killed).
   11. Document agrees with itself: `fixed here` (§5 matches code).

#### Stage-1 F3 (Lens 6: Full-identifier approval & live precondition recheck for `apply_default_switch`)
1. **Invariant:** An owner-default change approval must bind the full immutable identifiers of both candidate and current default along with exact counts and closure digests, and all preconditions must be re-read live at apply time before mutating state.
2. **Sibling sweep:** Checked `DefaultSwitchProposal.proposal_digest()`, `build_default_switch_approval_message`, `apply_default_switch` (all fixed here), `commit_batch_promotion` (holds), and `approve_variant_merge` (fixed under Stage-1 F4).
3. **Lens table:**
   1. Crash between durable steps: `holds` (validations precede `consumed_nonces` and `owner_defaults` write).
   2. Restore, rollback, migration: `fixed here` (`candidate_epoch_changed_same_digest`, `policy_locked`).
   3. Old binaries/data, version fences: `holds` (`threshold_config` serialized canonically).
   4. Every path to same invariant: `holds` (`evaluate_default_switch` and `apply_default_switch` aligned).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded fixture; stale head checks tested).
   6. Authority, identity, scope: `fixed here` (signed `ApprovalMessage` binds refs and closure).
   7. Fail closed at limits/unknown: `holds` (`threshold_no_longer_met` fails closed).
   8. What actually left and to whom: `holds` (`check_project_content` rechecked at apply time).
   9. World outside daemon: `holds` (`repo-x` `SkillPin` untouched).
   10. Evidence and oracles: `fixed here` (refusal matrix + `drop_default_changed_guard_on_default_switch` killed).
   11. Document agrees with itself: `fixed here` (§4 and §6 updated).

#### Stage-1 F4 (Lens 6 + §8.7: Signed approval & live recheck for `approve_variant_merge`)
1. **Invariant:** No merged skill revision may enter `owner` scope without a valid signed approval binding its exact merged digest, resource closure, lineage union, and full source variant refs, rechecked against live store state at commit time.
2. **Sibling sweep:** Checked `propose_variant_merge`, `build_variant_merge_approval_message`, `approve_variant_merge` (fixed here), `commit_batch_promotion` (holds), and `apply_default_switch` (fixed under Stage-1 F3).
3. **Lens table:**
   1. Crash between durable steps: `holds` (validations precede proposal update and `add_skill`).
   2. Restore, rollback, migration: `holds` (`merged_ref` committed at `restore_epoch`; `trust_generation` and `policy_locked` checked).
   3. Old binaries/data, version fences: `holds` (canonical digest envelope).
   4. Every path to same invariant: `holds` (cannot promote owner variants via batch promotion).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded fixture; stale head & double-approve refused).
   6. Authority, identity, scope: `fixed here` (signed `ApprovalMessage` required; pins/defaults unchanged).
   7. Fail closed at limits/unknown: `holds` (non-pending/missing/tampered fail closed).
   8. What actually left and to whom: `holds` (union lineage preserves `provider_egress=False` taint; `check_project_content` checked).
   9. World outside daemon: `holds` (no harness writes; pins intact).
   10. Evidence and oracles: `fixed here` (refusal matrix + `drop_source_head_guard_on_merge_approve` killed).
   11. Document agrees with itself: `fixed here` (§6 and §8 updated).

#### Stage-1 M1 (Lens 10: Backend-driven `capture_state`)
1. **Invariant:** State snapshot helpers must observe ACL enforcement through the backend API rather than duplicating policy rules.
2. **Sibling sweep:** Checked `capture_state(repo_principals=...)` (fixed here to probe `read_evidence`), `skills`, `owner_heads`, `project_heads`, `owner_defaults`, and `repo_pins` (direct state projections — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read-only snapshot).
   2. Restore, rollback, migration: `holds` (reads live store state post-restore).
   3. Old binaries/data, version fences: `not applicable` (test oracle helper).
   4. Every path to same invariant: `holds` (used by `assert_batch_promotion_transition` and `assert_promotion_state_unchanged`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded helper).
   6. Authority, identity, scope: `fixed here` (observes ACL via caller principals).
   7. Fail closed at limits/unknown: `holds` (missing evidence yields `ACLOutcome` `"not_found"` only on `NOT_FOUND`).
   8. What actually left and to whom: `fixed here` (`leak_repo_x_evidence_after_promotion` mutant killed).
   9. World outside daemon: `not applicable` (in-memory store probe).
   10. Evidence and oracles: `fixed here` (oracle checks live ACLs).
   11. Document agrees with itself: `holds` (§1 & §7 describe backend probe).

#### Stage-1 M2 (Lens 10: Q25 positive twin)
1. **Invariant:** Every negative path-ban test needs a positive twin proving legitimate non-skill targets succeed.
2. **Sibling sweep:** Checked `test_change_proposal_targeting_harness_skill_dir_rejected_pre_approval` (fixed here: `checkout / "CLAUDE.md"` succeeds) and `test_batch_approval_rejects_changed_epoch_or_resource` (already has positive twin — holds).
3. **Lens table:**
   1. Crash between durable steps: `holds` (`ReviewApplyService.create_proposal` SQLite transaction).
   2. Restore, rollback, migration: `not applicable` (no schema/restore in test).
   3. Old binaries/data, version fences: `holds` (uses real `ManagedFormat.CLAUDE_MD`).
   4. Every path to same invariant: `holds` (`assert_not_skill_or_internal_target` and `ReviewApplyService.create_proposal`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (sequential setup).
   6. Authority, identity, scope: `holds` (repo-scoped instruction file vs banned harness skill dirs).
   7. Fail closed at limits/unknown: `holds` (all 7 banned harness skill dirs fail closed `UNSAFE_PATH`).
   8. What actually left and to whom: `holds` (0 files written on disk before approval).
   9. World outside daemon: `holds` (`trusted_tmp` real paths checked).
   10. Evidence and oracles: `fixed here` (positive twin verifies `1` pending proposal).
   11. Document agrees with itself: `fixed here` (§6 updated).

#### Stage-1 M3 (Lens 4: Quarantine across all read paths)
1. **Invariant:** Quarantine must block every read and nomination path, not only direct artifact reads.
2. **Sibling sweep:** Checked `get_artifact` (explicit & delivery), `prepare_task`, `search_knowledge`, `promotion_queue`, and `commit_batch_promotion` (updated and verified in `test_quarantine_blocks_across_all_scopes_and_pins`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read/query filters).
   2. Restore, rollback, migration: `holds` (quarantine set persists across epochs).
   3. Old binaries/data, version fences: `not applicable` (digest-indexed).
   4. Every path to same invariant: `fixed here` (explicit, delivery, `prepare_task`, `search_knowledge`, `promotion_queue` checked).
   5. Concurrency, shutdown, cutoffs: `not applicable` (synchronous store queries).
   6. Authority, identity, scope: `holds` (both `PROJECT` and `OWNER`, pinned and unpinned).
   7. Fail closed at limits/unknown: `holds` (pinned quarantined variant does not fall back).
   8. What actually left and to whom: `holds` (`resources == {}` on `redacted`).
   9. World outside daemon: `not applicable` (in-memory store).
   10. Evidence and oracles: `fixed here` (verified empty resources and excluded nominations).
   11. Document agrees with itself: `fixed here` (§6 updated).

#### Stage-1 M4 (Lens 11: Document alignment)
1. **Invariant:** Cited requirement documents in test docstrings and notes must distinguish in-repo paths from external plan documents.
2. **Sibling sweep:** Checked `test_sp4_skill_promotion.py` module docstring and §1 of this design note (both fixed here); checked `sp4_promotion_fixtures.py` module docstring (references spec/O9 note — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (documentation path metadata change only).
   2. Restore, rollback, migration: `not applicable` (documentation path metadata change only).
   3. Old binaries/data, version fences: `not applicable` (documentation path metadata change only).
   4. Every path to same invariant: `not applicable` (documentation path metadata change only).
   5. Concurrency, shutdown, cutoffs: `not applicable` (documentation path metadata change only).
   6. Authority, identity, scope: `not applicable` (documentation path metadata change only).
   7. Fail closed at limits/unknown: `not applicable` (documentation path metadata change only).
   8. What actually left and to whom: `not applicable` (documentation path metadata change only).
   9. World outside daemon: `not applicable` (documentation path metadata change only).
   10. Evidence and oracles: `not applicable` (documentation path metadata change only).
   11. Document agrees with itself: `fixed here` (explicit note that SP4 plan is external to `33f017f`).

---

### Stage-2 Round-2 Fix Notes (`@codex-reviewer` `#16`: F1–F8, M1–M2)

#### Stage-2 Round-2 F1 (Lens 3, 5, 6: Server-issued challenge binding, strict expiry, policy version & store fences)
1. **Invariant:** Every approval must match a live, unspent, server-issued challenge for the exact store, policy version, and subject before its expiry instant.
2. **Sibling sweep:** Checked `FixturePromotionStore.issue_nonce` (added here storing `(issued, issued_at)`), `_verify_signed_approval` (enforces `RISK_POLICY_VERSION`, `expected_subject_revision`, `issued_nonces` existence & metadata match, `issued_at <= now < expires_at`), `commit_batch_promotion` (`manifest.store_id == self.store_id`), `approve_variant_merge` & `apply_default_switch` (delegate to `_verify_signed_approval`), test helpers, and `MANIFEST_FIELD_TAGS`.
3. **Lens table:**
   1. Crash between durable steps: `holds` (challenge checks precede state writes and `consumed_nonces` mutations).
   2. Restore, rollback, migration: `holds` (`trust_generation` bound in `IssuedNonce` & `ApprovalMessage`).
   3. Old binaries/data, version fences: `fixed here` (`RISK_POLICY_VERSION` and `subject_revision` checked).
   4. Every path to same invariant: `fixed here` (batch, merge, and default switch enforce identical rules).
   5. Concurrency, shutdown, cutoffs: `fixed here` (`now >= expires_at` & `now < issued_at` fail closed).
   6. Authority, identity, scope: `fixed here` (`manifest.store_id`, `approval.store_id`, `nonce_binding_mismatch` fail closed).
   7. Fail closed at limits/unknown: `fixed here` (unissued nonce -> `UNAUTHENTICATED`).
   8. What actually left and to whom: `holds` (rejected approvals release no promoted/merged skills or nonces).
   9. World outside daemon: `not applicable` (in-memory challenge table aligned to `src/superbrain/storage/_policy_approvals.py`).
   10. Evidence and oracles: `fixed here` (F1 matrix rows across batch/merge/default + 4 mutants killed).
   11. Document agrees with itself: `fixed here` (§4, §5, §6, §7 updated).

#### Stage-2 Round-2 F2 (Lens 2, 6, 10: Exact `head_ref` attribution for default-switch `ReadAck`s & rates)
1. **Invariant:** Default-switch `ReadAck` evidence and success rates must be attributed strictly to the exact candidate and incumbent `SkillRef`s bound in the proposal/approval, never to older surviving revisions of the same variant.
2. **Sibling sweep:** Checked `_valid_read_ack_events` (`ev.skill_ref == head_ref`), `evaluate_default_switch` (`cand_head_ref` & `current_default_ref`, `distinct_tasks = len({(ev.repo_id, ev.task_id) ...})`), `apply_default_switch` (`cand_head_ref` & `live_default_ref` live check), and `sweep_dormant_variants` (already checks only `owner_heads` — holds).
3. **Lens table:**
   1. Crash between durable steps: `holds` (read-only evaluation; commit happens in `apply_default_switch`).
   2. Restore, rollback, migration: `fixed here` (surviving pre-restore & same-epoch `OWNER/ACTIVE` older revisions never donate ReadAcks or incumbent failures).
   3. Old binaries/data, version fences: `holds` (4-tuple `SkillRef` includes `revision_epoch` & `revision`).
   4. Every path to same invariant: `holds` (candidate and incumbent both flow through `_valid_read_ack_events`).
   5. Concurrency, shutdown, cutoffs: `holds` (`candidate_head_or_epoch_changed` & `current_default_head_changed` reject drift).
   6. Authority, identity, scope: `holds` (active `OWNER` head required).
   7. Fail closed at limits/unknown: `holds` (`0` ReadAcks fails closed).
   8. What actually left and to whom: `holds` (repo pins remain unchanged).
   9. World outside daemon: `not applicable` (in-memory usage ledger).
   10. Evidence and oracles: `fixed here` (`test_default_switch_isolates_acks_and_rates_to_exact_head_ref` + `drop_read_ack_head_ref_check` killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-2 F3 (Lens 4, 6: Merge target variant & skill ID uniqueness)
1. **Invariant:** A variant merge must create a distinct new variant and must never overwrite an existing variant head or silently change the effective owner default without a separate default-switch approval.
2. **Sibling sweep:** Checked `_ensure_merge_target_unused` (`owner_defaults`, `owner_heads`, `project_heads`, `skills` variant + `skill_id`), `propose_variant_merge`, `approve_variant_merge`, `commit_batch_promotion` (rejects `OWNER` items), and `apply_default_switch` (separate signed flow).
3. **Lens table:**
   1. Crash between durable steps: `holds` (checks precede state writes).
   2. Restore, rollback, migration: `holds` (scans persisted `skills` across epochs).
   3. Old binaries/data, version fences: `holds` (checks existing `new_skill_id` revisions).
   4. Every path to same invariant: `fixed here` (checked at both propose and approve).
   5. Concurrency, shutdown, cutoffs: `fixed here` (concurrent pending proposals serialize cleanly; second refuses).
   6. Authority, identity, scope: `fixed here` (`var-a`, `var-b`, `owner_default`, `var-c`, `var-proj` protected).
   7. Fail closed at limits/unknown: `holds` (`REVISION_CONFLICT`).
   8. What actually left and to whom: `holds` (`owner_defaults` & `repo_pins` unchanged).
   9. World outside daemon: `not applicable` (in-memory store).
   10. Evidence and oracles: `fixed here` (`test_variant_merge_refuses_existing_variant_or_skill_id_and_racing_proposals` + `drop_merge_target_unused_check` killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-2 F4 (Lens 4, 7, 10: Quarantine on `SkillRef.digest` & component resources)
1. **Invariant:** Quarantining either a skill revision's own `SkillRef.digest` or any component resource digest must block promotion, queue nomination, search, and serving across all scopes and pins.
2. **Sibling sweep:** Replaced `_has_quarantined_resource` with `_is_quarantined`; verified `promotion_queue`, `_candidate_for_group`, `search_knowledge`, `get_artifact`, `_validate_promotion_item`, `approve_variant_merge`, `_valid_read_ack_events`, `evaluate_default_switch`, and `apply_default_switch`.
3. **Lens table:**
   1. Crash between durable steps: `holds` (quarantine check precedes commit).
   2. Restore, rollback, migration: `holds` (`quarantined_digests` persists across epochs).
   3. Old binaries/data, version fences: `not applicable` (SHA-256 content hashes).
   4. Every path to same invariant: `fixed here` (all read/search/queue/commit/default paths).
   5. Concurrency, shutdown, cutoffs: `holds` (pre-quarantine `delivery_id` reads `redacted` post-quarantine).
   6. Authority, identity, scope: `holds` (`PROJECT` and `OWNER`, pinned and unpinned without fallback).
   7. Fail closed at limits/unknown: `fixed here` (component and `SkillRef` digests block completely).
   8. What actually left and to whom: `holds` (`resources == {}` on `redacted`).
   9. World outside daemon: `not applicable` (in-memory store).
   10. Evidence and oracles: `fixed here` (`gamma_v1.ref.digest` in queue, `alpha_v2.ref.digest` delivery/explicit, `beta_v1.ref.digest` batch, `var_b.ref.digest` default + `drop_skill_digest_quarantine_check` killed).
   11. Document agrees with itself: `fixed here` (§5, §6, §7 updated).

#### Stage-2 Round-2 F5 (Lens 4, 6, 7: Live re-validation of merged output closure in `approve_variant_merge`)
1. **Invariant:** Merge approval must re-validate the live merged output closure at commit time—including resource quarantine, skill-digest quarantine, closure integrity, and non-executable/non-command metadata—not only the source variants.
2. **Sibling sweep:** Checked `propose_variant_merge`, `approve_variant_merge` (rechecks `executable`/`command_reference`, `compute_skill_closure_digests`, `merged_ref_digest`, quarantine on output skill & resources, lineage union, live `check_project_content`), `_validate_promotion_item`, and `apply_default_switch`.
3. **Lens table:**
   1. Crash between durable steps: `holds` (validations precede writes).
   2. Restore, rollback, migration: `holds` (live `quarantined_digests` & registry checked at commit).
   3. Old binaries/data, version fences: `holds` (closure & ref digests bound in signed approval).
   4. Every path to same invariant: `fixed here` (source and output both checked live).
   5. Concurrency, shutdown, cutoffs: `holds` (post-proposal escalation & quarantine caught).
   6. Authority, identity, scope: `fixed here` (`executable`/`command_reference` blocked `INVALID_INPUT`).
   7. Fail closed at limits/unknown: `fixed here` (`INTEGRITY_FAILURE` / `QUARANTINED` / `INVALID_INPUT`).
   8. What actually left and to whom: `fixed here` (quarantined/forbidden outputs never ship).
   9. World outside daemon: `not applicable` (in-memory store).
   10. Evidence and oracles: `fixed here` (5 merge refusal cases + `drop_merge_output_exec_and_quarantine_check` killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-2 F6 (Lens 4, 8: §8.7 project-content identifiers, arbitrary root paths, & L2 files)
1. **Invariant:** The owner-scope project-content gate must reject all §8.7 forbidden classes—absolute paths, repo names, machine names, and internal IDs—across every resource in the skill closure.
2. **Sibling sweep:** Expanded `_forbidden_identifiers` (`repo_id`, `store_id`, `checkout_ids`, `evidence_id`, `principal_id`, `machine_id`); updated `check_project_content`, `register_repo`, `build_repo_xy_batch_dataset`; verified batch promotion, merge proposal/approval, and default switch.
3. **Lens table:**
   1. Crash between durable steps: `holds` (checks precede writes).
   2. Restore, rollback, migration: `holds` (scans live owner registry).
   3. Old binaries/data, version fences: `holds` (applies uniformly across closures).
   4. Every path to same invariant: `fixed here` (batch, merge propose/approve, default switch).
   5. Concurrency, shutdown, cutoffs: `not applicable` (synchronous scan).
   6. Authority, identity, scope: `holds` (`owner` scope leak fence).
   7. Fail closed at limits/unknown: `fixed here` (`/root/...`, `/data/...`, `/workspace/...`, `/app/...` fail closed).
   8. What actually left and to whom: `fixed here` (`mac-x`, `p-x-claude`, `store-sp4-4-fixture`, `chk-x-1` inside `checklist.md`/`examples.md` blocked).
   9. World outside daemon: `not applicable` (pattern + native `PrivacyFilter`).
   10. Evidence and oracles: `fixed here` (L2 sweep + default-switch F6 test + `drop_machine_id_from_forbidden_idents` killed).
   11. Document agrees with itself: `fixed here` (§2, §5, §6, §7 updated).

#### Stage-2 Round-2 F7 (Lens 4, 6, 10: Delivery `task_id` binding, §20 case 99)
1. **Invariant:** A delivery-mode read must verify the requesting `task_id` matches the delivery's bound `task_id` alongside `principal`, `repo_id`, and nominated `SkillRef`, returning `NOT_FOUND` on mismatch.
2. **Sibling sweep:** Added `task_id: str | None = None` to `PromotionBackendProtocol.get_artifact` and `FixturePromotionStore.get_artifact`, checked `create_delivery`, updated all `get_artifact(..., delivery_id=...)` calls in tests.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read-only lookup).
   2. Restore, rollback, migration: `holds` (exact `SkillRef` still required).
   3. Old binaries/data, version fences: `not applicable` (protocol & store updated together).
   4. Every path to same invariant: `fixed here` (`PromotionBackendProtocol` & `FixturePromotionStore`).
   5. Concurrency, shutdown, cutoffs: `holds` (concurrent deliveries isolated per `(delivery_id, task_id)`).
   6. Authority, identity, scope: `fixed here` (wrong/omitted `task_id` fails closed `NOT_FOUND`).
   7. Fail closed at limits/unknown: `fixed here` (`delivery_id` without `task_id` returns `NOT_FOUND`).
   8. What actually left and to whom: `holds` (`0` bytes on mismatch).
   9. World outside daemon: `not applicable` (in-memory delivery table).
   10. Evidence and oracles: `fixed here` (`drop_delivery_task_id_check` killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-2 F8 (Lens 1, 10: Complete refusal-state oracle & unconsumed nonce preservation)
1. **Invariant:** Every refused mutation must preserve all mutating state—including `consumed_nonces`, `project_heads`, `variant_activity`, and `quarantined_digests`—and the test oracle must assert complete state preservation.
2. **Sibling sweep:** Updated `PromotionStateSnapshot`, `capture_state`, `assert_promotion_state_unchanged`, `test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable`, and added `test_refused_batch_merge_and_default_keep_nonce_unconsumed_for_retry`.
3. **Lens table:**
   1. Crash between durable steps: `fixed here` (complete state tuple asserted unchanged on refusal).
   2. Restore, rollback, migration: `holds` (`quarantined_digests` & `project_heads` covered).
   3. Old binaries/data, version fences: `holds` (`schema_version` & `risk_policy_version` refusals preserve full snapshot).
   4. Every path to same invariant: `fixed here` (batch, merge, racing merge, default switch, F6 & retry refusals).
   5. Concurrency, shutdown, cutoffs: `holds` (expiry refusals leave nonce unconsumed).
   6. Authority, identity, scope: `holds` (failed auth preserves activity & nonces).
   7. Fail closed at limits/unknown: `holds` (0 partial mutations).
   8. What actually left and to whom: `holds` (ACLs probed alongside store dicts).
   9. World outside daemon: `not applicable` (in-memory oracle).
   10. Evidence and oracles: `fixed here` (`test_refused_batch_merge_and_default_keep_nonce_unconsumed_for_retry` + `consume_nonce_before_batch_validation` killed).
   11. Document agrees with itself: `fixed here` (§5, §6, §7 updated).

#### Stage-2 Round-2 M1 (Lens 10: Exact returned bytes check on positive `get_artifact`)
1. **Invariant:** Positive `get_artifact` assertions must verify the exact expected closure filename-to-bytes mapping rather than only `status == "ok"` and absence of secret substrings.
2. **Sibling sweep:** Checked `test_promotion_keeps_source_evidence_private_and_repo_pin_stable` and `test_delivery_no_longer_eligible_after_pin_change_and_explicit_read` (both assert exact `{r.name: r.content for r in rec.resources}`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read assertion).
   2. Restore, rollback, migration: `not applicable` (read assertion).
   3. Old binaries/data, version fences: `not applicable` (read assertion).
   4. Every path to same invariant: `fixed here` (explicit owner read and delivery read both assert full bytes).
   5. Concurrency, shutdown, cutoffs: `not applicable` (read assertion).
   6. Authority, identity, scope: `holds` (unauthorized/unpromoted still raise `NOT_FOUND`).
   7. Fail closed at limits/unknown: `holds` (redacted/ineligible still return `{}`).
   8. What actually left and to whom: `holds` (positive closure bytes verified free of private evidence).
   9. World outside daemon: `not applicable` (in-memory read result).
   10. Evidence and oracles: `fixed here` (empty `{}` or altered bytes fail exact dict equality).
   11. Document agrees with itself: `fixed here` (§3 updated).

#### Stage-2 Round-2 M2 (Lens 11 / `AGENTS.md`: Complete 3-part fix notes for every finding)
1. **Invariant:** Every review finding—Major, Important, or Minor—must be documented with a complete 3-part fix note (`Invariant`, `Sibling sweep`, and 11-row `Lens table` covering any newly introduced test or code surface).
2. **Sibling sweep:** Checked Stage-1 M1–M4 and Stage-2 Round-2 F1–F8, M1–M2 in §8.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (documentation remediation).
   2. Restore, rollback, migration: `not applicable` (documentation remediation).
   3. Old binaries/data, version fences: `not applicable` (documentation remediation).
   4. Every path to same invariant: `not applicable` (documentation remediation).
   5. Concurrency, shutdown, cutoffs: `not applicable` (documentation remediation).
   6. Authority, identity, scope: `not applicable` (documentation remediation).
   7. Fail closed at limits/unknown: `not applicable` (documentation remediation).
   8. What actually left and to whom: `not applicable` (documentation remediation).
   9. World outside daemon: `not applicable` (documentation remediation).
   10. Evidence and oracles: `not applicable` (documentation remediation).
   11. Document agrees with itself: `fixed here` (explicit 11-row tables & matching counts).

---

### Stage-2 Round-3 Fix Notes (`@codex-reviewer` `#26`: F1–F9, M1–M3)

#### Stage-2 Round-3 F1 (Lens 3, 6, 10: Wire round-trip approval canonical ordering)
1. **Invariant:** Approval verification must yield the identical result for any `ApprovalMessage` having identical canonical signed bytes, including after `to_dict()` / `from_dict()` serialization.
2. **Sibling sweep:** Checked `build_promotion_approval_message`, `build_variant_merge_approval_message`, `build_default_switch_approval_message` (fixed here: emit `resource_digests` sorted by `d.name` matching `ApprovalMessage.to_dict()`), `_verify_signed_approval` (fixed here: compares `sorted(approval.resource_digests, key=lambda d: d.name)` against `sorted(expected_resource_digests, key=lambda d: d.name)`), `sign_approval_message` / `verify_ed25519_signature` (already use `message.canonical_bytes()` — holds), and `ApprovalMessage` in `_kernel_approval.py` (unowned/already canonical — holds). Added `test_approval_wire_roundtrip_across_batch_merge_and_default_switch`.
3. **Lens table (builders, `_verify_signed_approval`, and round-trip tests):**
   1. Crash between durable steps: `holds` (no change to write ordering).
   2. Restore, rollback, migration: `holds` (persisted/serialized `ApprovalMessage` JSON round-trips across restarts).
   3. Old binaries/data, version fences: `fixed here` (sorted wire envelopes and insertion-ordered constructors agree on canonical bytes).
   4. Every path to same invariant: `fixed here` (batch promotion, variant merge, and default switch builders + verifier all canonicalize `resource_digests` by `d.name`).
   5. Concurrency, shutdown, cutoffs: `holds` (nonce and expiry semantics unchanged across wire round-trip).
   6. Authority, identity, scope: `holds` (Ed25519 signature verifies `canonical_bytes()`, still binding every `(name, digest)` pair).
   7. Fail closed at limits/unknown: `holds` (added/removed/modified `(name, digest)` entry still fails closed with `REVISION_CONFLICT`).
   8. What actually left and to whom: `holds` (same ACL & leak gates apply post-verification).
   9. World outside daemon: `not applicable` (wire-JSON serialization invariant in Python).
   10. Evidence and oracles: `fixed here` (round-trip positive tests on all 3 paths + reversed-tuple canonical-equivalent test + `reject_unsorted_wire_approval` mutant killed).
   11. Document agrees with itself: `fixed here` (§4 & §6 updated).

#### Stage-2 Round-3 F2 (Lens 4, 6: Clear stale `project_heads` upon promotion & check `rec.scope is SkillScope.PROJECT`)
1. **Invariant:** Once a skill revision is promoted to `owner` scope, its former `project` head must not outrank `owner_defaults` for unpinned source-repo lookups (§8.8).
2. **Sibling sweep:** Checked `commit_batch_promotion` (fixed here: deletes matching `(owner_id, source_repo_id, group_id, variant_id)` from `self.project_heads`), `_candidate_for_group` (fixed here: requires `rec.scope is SkillScope.PROJECT` on `project_heads` lookup before falling through to `owner_defaults`), `promotion_queue` (already checks `rec.scope is SkillScope.PROJECT` — holds), `prepare_task` (calls `_candidate_for_group` — holds), `search_knowledge` (lists all visible active skills independently of `project_heads` — holds), and `approve_variant_merge` (`set_project_head=False` — holds). Added `test_unpinned_source_repo_receives_owner_default_switch_and_owner_head_updates`.
3. **Lens table (`commit_batch_promotion`, `_candidate_for_group`, and unpinned source-repo tests):**
   1. Crash between durable steps: `holds` (`project_heads` cleanup executes inside the atomic commit block after all validations pass).
   2. Restore, rollback, migration: `holds` (`owner_heads` and `owner_defaults` become authoritative for unpinned lookups across epochs).
   3. Old binaries/data, version fences: `holds` (defensive `rec.scope is SkillScope.PROJECT` check in `_candidate_for_group` handles any pre-existing stale entries too).
   4. Every path to same invariant: `fixed here` (`commit_batch_promotion` cleanup + `_candidate_for_group` guard + `promotion_queue` already scoped).
   5. Concurrency, shutdown, cutoffs: `holds` (subsequent `owner_heads` advances from `repo-y` propagate to unpinned `repo-x`).
   6. Authority, identity, scope: `fixed here` (pinned `grp-alpha` stays on `alpha_v1` while unpinned `grp-beta` respects `owner_defaults` switches).
   7. Fail closed at limits/unknown: `holds` (if owner default is absent/quarantined, returns `None`).
   8. What actually left and to whom: `holds` (evidence stays private to `repo-x`).
   9. World outside daemon: `not applicable` (in-memory store candidate resolution).
   10. Evidence and oracles: `fixed here` (`test_unpinned_source_repo_receives_owner_default_switch_and_owner_head_updates` + `keep_stale_project_head_after_promotion` mutant killed).
   11. Document agrees with itself: `fixed here` (§3 & §6 updated).

#### Stage-2 Round-3 F3 (Lens 4, 6, 8: `propose_variant_merge` caller authority & source eligibility before diff/storage)
1. **Invariant:** `propose_variant_merge` must authorize the caller and validate source `OWNER`/`ACTIVE`/head/quarantine/lineage eligibility *before* computing diffs or storing a pending merge proposal containing source bytes (§8.7–§8.8, case 86).
2. **Sibling sweep:** Checked `propose_variant_merge` and `approve_variant_merge`: extracted shared `_validate_merge_sources` helper requiring `scope is OWNER`, `status is ACTIVE`, live `owner_heads`, non-quarantined sources, and non-restricted lineage; added required `principal: Principal` parameter enforced via `self._require_operator(principal, owner_id)` BEFORE reading/diffing source bytes; checked all 8 test callers plus new `test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined`. Checked `commit_batch_promotion` & `apply_default_switch` (both already call `_require_operator` upfront — holds).
3. **Lens table (`propose_variant_merge`, `_validate_merge_sources`, pre-check tests):**
   1. Crash between durable steps: `holds` (all validations run before `_render_resource_diff` and `self.merge_proposals[proposal_id] = ...`).
   2. Restore, rollback, migration: `holds` (checks live `owner_heads` across `restore_epoch`).
   3. Old binaries/data, version fences: `holds` (`VariantMergeProposal` format unchanged).
   4. Every path to same invariant: `fixed here` (`propose_variant_merge` and `approve_variant_merge` share `_validate_merge_sources`).
   5. Concurrency, shutdown, cutoffs: `holds` (stale non-head sources rejected at proposal time too).
   6. Authority, identity, scope: `fixed here` (`_require_operator` blocks non-CLI and cross-owner callers; `PROJECT` and `PENDING_APPROVAL` rejected).
   7. Fail closed at limits/unknown: `fixed here` (unauthorized, wrong scope/status, stale head, quarantined, and restricted lineage fail before diff creation).
   8. What actually left and to whom: `fixed here` (0 source bytes copied into `diff_vs_a`/`diff_vs_b` or `merge_proposals` on refusal).
   9. World outside daemon: `not applicable` (in-memory store).
   10. Evidence and oracles: `fixed here` (8 parameterized refusal cases + `skip_merge_propose_precheck` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 updated).

#### Stage-2 Round-3 F4 (Lens 4, 7, 10: Quarantine must beat `no_longer_eligible` on Delivery retry)
1. **Invariant:** After verifying Delivery authorization (`principal`, `repo_id`, `task_id`, `skill_ref`), a quarantined revision must always return `status="redacted"` with `{}` resources even if the repo's pin subsequently changed (§20 cases 86, 100).
2. **Sibling sweep:** Checked `FixturePromotionStore.get_artifact` (fixed here: moved `if self._is_quarantined(rec): return ReadSkillResult(status="redacted", ...)` right after delivery binding verification and BEFORE `cur_pin != skill_ref` `no_longer_eligible` check), `_candidate_for_group` (`_is_quarantined` already checked for pinned candidates — holds), `search_knowledge` (checks `_is_quarantined` — holds), and `promotion_queue` (checks `_is_quarantined` — holds).
3. **Lens table (`get_artifact` and Delivery stale+quarantined tests):**
   1. Crash between durable steps: `not applicable` (read-only lookup).
   2. Restore, rollback, migration: `holds` (quarantine set persists across pin shifts and epochs).
   3. Old binaries/data, version fences: `not applicable` (digest-based quarantine).
   4. Every path to same invariant: `fixed here` (explicit, live delivery, and stale-pin delivery all return `redacted` on quarantine).
   5. Concurrency, shutdown, cutoffs: `holds` (race where pin shifts and item is quarantined resolves to `redacted`).
   6. Authority, identity, scope: `holds` (delivery auth `principal`/`repo`/`task`/`skill_ref` still runs first, returning `NOT_FOUND` to unauthorized callers).
   7. Fail closed at limits/unknown: `fixed here` (`redacted` takes precedence over `no_longer_eligible` for both component and `SkillRef` digests).
   8. What actually left and to whom: `holds` (`resources == {}` on both `redacted` and `no_longer_eligible`).
   9. World outside daemon: `not applicable` (in-memory delivery read).
   10. Evidence and oracles: `fixed here` (verified stale+quarantined via both component digest and `SkillRef.digest` + `stale_pin_beats_quarantine_on_delivery` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 updated).

#### Stage-2 Round-3 F5 (Lens 4, 8, 10: §8.7 single-component POSIX paths & resource filenames)
1. **Invariant:** The owner-scope project-content gate must reject §8.7 absolute paths (including single-component paths like `/build-cache`) and project-specific identifiers in both resource *names* and *bodies* across all resources.
2. **Sibling sweep:** Updated `_ABS_POSIX_ROOT_RE` in `sp4_promotion_fixtures.py` to match single-component POSIX root paths (e.g. `/build-cache`, `/secrets`, `/tmp`) with boundary guards so inline ratios (`a/b`), URLs (`https://...`), and XML closing tags (`</private>`) remain unaffected; extracted `_scan_text_for_paths_and_idents` invoked on BOTH `res.name` and decoded `res.content`, and passed `resource_names` + `resources` to `PrivacyFilter().apply(...)` in `check_project_content`; checked all callers (`_validate_promotion_item`, `propose_variant_merge`, `approve_variant_merge`, `apply_default_switch` — all use `check_project_content` — holds). Added `/build-cache` case and `test_project_content_gate_rejects_forbidden_resource_filenames`.
3. **Lens table (`_ABS_POSIX_ROOT_RE`, `_scan_text_for_paths_and_idents`, `check_project_content`, F5 tests):**
   1. Crash between durable steps: `holds` (checks run before writes).
   2. Restore, rollback, migration: `holds` (scans live owner registry on commit).
   3. Old binaries/data, version fences: `holds` (applies uniformly to all resource tuples).
   4. Every path to same invariant: `fixed here` (batch, merge propose/approve, and default switch share `check_project_content`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (synchronous scan).
   6. Authority, identity, scope: `holds` (`owner` scope leak gate).
   7. Fail closed at limits/unknown: `fixed here` (arbitrary single-component `/<name>` POSIX paths fail closed).
   8. What actually left and to whom: `fixed here` (both filenames like `repo-x.md` / `mac-x.md` / `chk-late-fn.md` and bodies with `/build-cache` blocked before entering `owner` scope).
   9. World outside daemon: `not applicable` (string/bytes pattern + native `PrivacyFilter`).
   10. Evidence and oracles: `fixed here` (`drop_single_component_root_path_regex` with `r"(?!x)x"` and `drop_resource_filename_content_check` mutants killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-3 F6 (Lens 6, 10: Independent uniqueness of `served_receipt_id`, `read_ack_id`, & non-empty `task_id`)
1. **Invariant:** Each counted `ReadAck` for default-switch evaluation must bind to a distinct `(served_receipt_id, read_ack_id, task_id)` for the exact `SkillRef` rather than deduplicating only by `served_receipt_id`.
2. **Sibling sweep:** Checked `_valid_read_ack_events` in `sp4_promotion_fixtures.py` (fixed here: requires non-empty `ev.task_id` and tracks both `seen_receipts` and `seen_acks`, preventing double-counting when either `served_receipt_id` or `read_ack_id` is reused); checked `evaluate_default_switch` (`distinct_tasks = len({(ev.repo_id, ev.task_id)})` — holds) and `apply_default_switch` (calls live `evaluate_default_switch` — holds). Updated `test_default_switch_rejects_low_diversity_duplicate_ack_cross_epoch_and_inferior_success` to verify `read_ack_id` reuse with distinct `served_receipt_id`s and vice-versa.
3. **Lens table (`_valid_read_ack_events` and duplicate-ID tests):**
   1. Crash between durable steps: `holds` (read-only tally).
   2. Restore, rollback, migration: `holds` (exact `SkillRef` epoch check still enforced).
   3. Old binaries/data, version fences: `holds` (`SkillUsageEvent` compatibility kept).
   4. Every path to same invariant: `fixed here` (candidate and incumbent tallying share `_valid_read_ack_events`).
   5. Concurrency, shutdown, cutoffs: `holds` (duplicate receipts/acks from retries never inflate evidence counts).
   6. Authority, identity, scope: `fixed here` (requires `mcp_delivery`, non-empty `task_id`, unique `served_receipt_id`, unique `read_ack_id`).
   7. Fail closed at limits/unknown: `fixed here` (empty `task_id` or reused ack/receipt ID excluded).
   8. What actually left and to whom: `holds` (pins unchanged).
   9. World outside daemon: `not applicable` (in-memory event list).
   10. Evidence and oracles: `fixed here` (tested both `read_ack_id` reuse & `served_receipt_id` reuse + `drop_read_ack_id_uniqueness_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-3 F7 (Lens 4, 6, 7: Default-switch blocks `executable`/`command_reference` metadata)
1. **Invariant:** `evaluate_default_switch` and `apply_default_switch` must reject any candidate closure containing `executable=True` or `command_reference=True` resources under `SKILL_PROMOTE`, because resource digests do not cover those flags (§8.6, §11.3).
2. **Sibling sweep:** Checked `_validate_promotion_item` (`commit_batch_promotion` — already checks `r.executable or r.command_reference` — holds), `propose_variant_merge` & `approve_variant_merge` (already check — holds), `evaluate_default_switch` (fixed here: returns `_fail("unactivated_scripted_resource")` when `any(r.executable or r.command_reference for r in cand_rec.resources)`), and `apply_default_switch` (fixed here: raises `BrainError(ErrorCode.INVALID_INPUT, "unactivated_scripted_resource")` before closure/digest checks).
3. **Lens table (`evaluate_default_switch`, `apply_default_switch`, and F7 matrix rows):**
   1. Crash between durable steps: `holds` (check runs before `consumed_nonces` and `owner_defaults` mutation).
   2. Restore, rollback, migration: `holds` (live candidate record inspected post-proposal).
   3. Old binaries/data, version fences: `holds` (covers metadata fields unhashed by `digest_bytes`).
   4. Every path to same invariant: `fixed here` (batch, merge propose/approve, evaluate default switch, and apply default switch all block unactivated script metadata).
   5. Concurrency, shutdown, cutoffs: `holds` (post-proposal flag escalation rejected at apply time).
   6. Authority, identity, scope: `fixed here` (`SKILL_PROMOTE` default switch refuses unactivated executable/command flags with `INVALID_INPUT`).
   7. Fail closed at limits/unknown: `fixed here` (both flags fail closed).
   8. What actually left and to whom: `holds` (`owner_defaults` and `repo_pins` unchanged).
   9. World outside daemon: `not applicable` (no scripts written/executed).
   10. Evidence and oracles: `fixed here` (tested `evaluate_default_switch` + `candidate_executable_mutated` & `candidate_command_ref_mutated` in `apply_default_switch` + `drop_default_switch_script_metadata_check` killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-3 F8 (Lens 1, 10: Snapshot completeness, error propagation, & F6 state assertions)
1. **Invariant:** `capture_state` and refusal tests must capture all mutable skill/usage metadata (including resource `executable`/`command_reference` flags, `parent_refs`, `evidence_ids`, and `usage_events`), propagate unexpected `read_evidence` errors, and verify unchanged state on every refusal test.
2. **Sibling sweep:** Checked `SkillStateRow` (added `resources`, `parent_refs`, `evidence_ids`), `PromotionStateSnapshot` & `assert_promotion_state_unchanged` (added `usage_events`), `capture_state` (propagates non-`NOT_FOUND`/non-`QUARANTINED` `BrainError`s instead of masking as `"not_found"`), `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources` (fixed here: asserts `assert_promotion_state_unchanged` on both batch and merge), and all other refusal matrices (`test_batch_approval_rejects_changed_epoch_or_resource`, `test_atomic_whole_batch_refusal_matrix`, `test_variant_merge_refuses_...`, `test_propose_variant_merge_refuses_...`, `test_approve_variant_merge_refuses_...`, `test_apply_default_switch_refuses_...`, `test_project_content_gate_rejects_forbidden_resource_filenames`, `test_default_switch_rejects_accompanying_resource_forbidden_identifier`, `test_refused_batch_merge_and_default_keep_nonce_unconsumed_for_retry` — all verified calling `assert_promotion_state_unchanged`).
3. **Lens table (`SkillStateRow`, `PromotionStateSnapshot`, `capture_state`, refusal test suites):**
   1. Crash between durable steps: `fixed here` (`usage_events`, `resources` flags, `parent_refs`, `evidence_ids` now asserted unchanged on every refusal).
   2. Restore, rollback, migration: `holds` (snapshot compares full cross-epoch records).
   3. Old binaries/data, version fences: `holds` (captures complete state across schema-guarded store).
   4. Every path to same invariant: `fixed here` (every refusal suite now asserts `assert_promotion_state_unchanged`).
   5. Concurrency, shutdown, cutoffs: `holds` (partial/uncommitted usage or nonce records detected immediately).
   6. Authority, identity, scope: `fixed here` (unexpected ACL `BrainError`s like `IDENTITY_MISMATCH` now propagate instead of collapsing to `"not_found"`).
   7. Fail closed at limits/unknown: `fixed here` (unexpected errors fail fast).
   8. What actually left and to whom: `holds` (ACLs probed alongside complete store snapshot).
   9. World outside daemon: `not applicable` (in-memory snapshot).
   10. Evidence and oracles: `fixed here` (all refusal tests assert complete snapshot preservation).
   11. Document agrees with itself: `fixed here` (§5 & §6 updated).

#### Stage-2 Round-3 F9 (Lens 6, 10: Unshadowed `principal_id` & `repo_id` checks in Delivery test)
1. **Invariant:** Each Delivery binding check (`principal_id`, `repo_id`, `task_id`, `nominated SkillRef`) must fail independently at its own guard on an otherwise valid, visible, nominated ref (§20 case 99).
2. **Sibling sweep:** Checked `get_artifact` (verifies `d_principal`, `d_repo`, `task_id is not None and d_task == task_id`, `skill_ref in nominated`), `create_delivery`, and `test_delivery_no_longer_eligible_after_pin_change_and_explicit_read` (rewrote negative binding cases so `dlv_y` nominates `alpha_v2` on `(principal_y, repo_y, "task-deliv-y")`, registered `p_y_second` on `repo_y` and `repo-z` granted to `principal_y`, and mutated ONE binding field per call across `task_id`, `task_id=None`, `skill_ref`, `principal`, `repo_id`).
3. **Lens table (`test_delivery_no_longer_eligible_after_pin_change_and_explicit_read` and delivery mutants):**
   1. Crash between durable steps: `not applicable` (read-only lookup).
   2. Restore, rollback, migration: `holds` (nominated 4-tuple `SkillRef` binding).
   3. Old binaries/data, version fences: `not applicable` (fixture read protocol).
   4. Every path to same invariant: `fixed here` (each of `d_principal`, `d_repo`, `d_task`, `skill_ref in nominated` tested unshadowed).
   5. Concurrency, shutdown, cutoffs: `holds` (different tasks/principals/repos on same skill ref stay isolated).
   6. Authority, identity, scope: `fixed here` (wrong principal alone and wrong repo alone on visible nominated `OWNER` skill return `NOT_FOUND`).
   7. Fail closed at limits/unknown: `fixed here` (all 5 single-field mismatches fail closed `NOT_FOUND`).
   8. What actually left and to whom: `holds` (0 bytes returned).
   9. World outside daemon: `not applicable` (in-memory delivery table).
   10. Evidence and oracles: `fixed here` (`drop_delivery_task_id_check`, `drop_delivery_principal_check`, and `drop_delivery_repo_check` mutants all killed independently).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-3 M1 (Lens 11: `c6` `RiskLevel.LOW` & `envelope.subject_revision` alignment)
1. **Invariant:** Documented field classifications and expected risk levels must match the actual production constants, `_kernel_approval` classification rules, and `MANIFEST_FIELD_TAGS`.
2. **Sibling sweep:** Corrected §4 `envelope.risk_level` description to `RiskLevel.LOW` (matching `_kernel_approval.py:402,415` and §11.3:1150) and added `envelope.subject_revision` to `MANIFEST_FIELD_TAGS` in `sp4_promotion_fixtures.py` and `test_manifest_tags_spec_locked_and_pending_s19_fields`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (tag metadata & doc text).
   2. Restore, rollback, migration: `not applicable` (tag metadata & doc text).
   3. Old binaries/data, version fences: `fixed here` (`envelope.subject_revision` & `envelope.risk_policy_version` documented and tagged `spec_locked`).
   4. Every path to same invariant: `holds` (`build_*_approval_message` all use `classify_proposal_risk((RiskResource("c6"),))` -> `LOW`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (tag dictionary metadata and Markdown text only; no concurrent runtime path).
   6. Authority, identity, scope: `holds` (`ApprovalAction.SKILL_PROMOTE` still uses `SIGNER_CHANNELS` since `terminal_eligible=False`).
   7. Fail closed at limits/unknown: `holds` (`subject_revision != 1` fails closed).
   8. What actually left and to whom: `not applicable` (tag dictionary metadata and Markdown text only; no external disclosure payload).
   9. World outside daemon: `not applicable` (tag dictionary metadata and Markdown text only; no host filesystem/process state).
   10. Evidence and oracles: `fixed here` (`test_manifest_tags_spec_locked_and_pending_s19_fields` asserts `envelope.subject_revision`).
   11. Document agrees with itself: `fixed here` (§4 matches `MANIFEST_FIELD_TAGS` and `_kernel_approval.py`).

#### Stage-2 Round-3 M2 (Lens 10, 11: Accurate `PromotionBackendProtocol` reusability boundary)
1. **Invariant:** Documentation must state accurately which test assertions run through `PromotionBackendProtocol` versus concrete `FixturePromotionStore` methods and test-setup attributes.
2. **Sibling sweep:** Audited §1 of this note against `PromotionBackendProtocol` (`sp4_promotion_fixtures.py`) and test call sites (`test_sp4_skill_promotion.py`); updated §1 Reusability bullet cleanly without overclaiming protocol isolation for unlanded SP3+SP4 port surfaces.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (scope documentation).
   2. Restore, rollback, migration: `not applicable` (scope documentation).
   3. Old binaries/data, version fences: `not applicable` (scope documentation).
   4. Every path to same invariant: `holds` (protocol lists exact 6 implemented methods).
   5. Concurrency, shutdown, cutoffs: `not applicable` (documentation scope description only; no lifecycle/concurrency execution).
   6. Authority, identity, scope: `holds` (`fixture` vs future SP3+SP4 scope cleanly separated).
   7. Fail closed at limits/unknown: `not applicable` (documentation scope description only; no input boundary parsing).
   8. What actually left and to whom: `not applicable` (documentation scope description only; no payload or disclosure boundary).
   9. World outside daemon: `not applicable` (documentation scope description only; no external process/filesystem resource).
   10. Evidence and oracles: `holds` (`capture_state`, `issue_nonce`, `commit_batch_promotion`, `prepare_task`, `get_artifact`, `read_evidence` match protocol).
   11. Document agrees with itself: `fixed here` (§1 matches `sp4_promotion_fixtures.py`).

#### Stage-2 Round-3 M3 (Lens 11 / `AGENTS.md`: Explicit 11-row Lens tables for every fix note)
1. **Invariant:** Every fix note in the repository's remediation documentation must include all 11 lenses on separate explicit rows rather than grouping ranges.
2. **Sibling sweep:** Checked every single fix note across Stage-1 (`F1`–`F4`, `M1`–`M4`), Stage-2 Round-2 (`F1`–`F8`, `M1`–`M2`), and Stage-2 Round-3 (`F1`–`F9`, `M1`–`M3`) in §8 of this note; replaced all grouped rows (`1–10`, `1–3`, `5–7`) with explicit rows `1` through `11`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (remediation table format).
   2. Restore, rollback, migration: `not applicable` (remediation table format).
   3. Old binaries/data, version fences: `not applicable` (remediation table format).
   4. Every path to same invariant: `not applicable` (remediation table format).
   5. Concurrency, shutdown, cutoffs: `not applicable` (remediation table format).
   6. Authority, identity, scope: `not applicable` (remediation table format).
   7. Fail closed at limits/unknown: `not applicable` (remediation table format).
   8. What actually left and to whom: `not applicable` (remediation table format).
   9. World outside daemon: `not applicable` (remediation table format).
   10. Evidence and oracles: `not applicable` (remediation table format).
   11. Document agrees with itself: `fixed here` (all 30 fix notes contain explicit 1..11 rows and match code/outputs).

### Stage-2 Round-4 Fix Notes (`@codex-reviewer` `#37` F1–F6, M1–M2 & `@reviewer` `#34` deferred minors)

#### Stage-2 Round-4 F1 (Lens 4, 7, 10: Delivery-read verification required for usage attribution & dormancy refresh)
1. **Invariant:** Usage attribution for `ReadAck` counting and `variant_activity` dormancy refresh must require an explicit verified non-refused `ok` Delivery read issued by `get_artifact(..., read_mode="delivery")`, never accepting refused (`no_longer_eligible` / `redacted`) or synthetic/unissued events.
2. **Sibling sweep:** Audited `get_artifact` (originally tracked successful delivery reads and refined in Round-5 to issue `ServedReceiptRecord`), `_is_verified_delivery_event`, `record_usage` (skips updating `variant_activity` and `reuse_read_ack_count` for unverified `mcp_delivery` events), `_valid_read_ack_events` & `evaluate_default_switch` (`ignored_served_only` ignores unverified usage), `create_delivery` / `prepare_task` (bind delivery metadata without granting read-ack eligibility until explicit Delivery `get_artifact` succeeds — holds), and test helpers (`_setup_default_group_with_evidence` / `_record_delivery_usage` switched onto genuine `create_delivery` -> `get_artifact` -> `record_usage` over unpinned `repo-z` + `repo-y`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory usage log only; verified read state is populated after read-eligibility/quarantine checks succeed and before returning `ok`).
   2. Restore, rollback, migration: `holds` (post-restore pin changes or quarantines invalidate subsequent Delivery `get_artifact` reads before any new delivery receipt is issued).
   3. Old binaries/data, version fences: `holds` (`ev.skill_ref` on delivery read verification includes full `(skill_id, revision_epoch, revision, digest)`).
   4. Every path to same invariant: `fixed here` (shared `_is_verified_delivery_event` gates both `record_usage` and `evaluate_default_switch`/`_valid_read_ack_events`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded in-memory fixture store; order is explicitly `create_delivery` -> `get_artifact` -> `record_usage`).
   6. Authority, identity, scope: `holds` (`get_artifact` enforces `principal_id`, `repo_id`, `task_id`, active scope/pin, and quarantine before recording delivery verification).
   7. Fail closed at limits/unknown: `fixed here` (refused reads and fabricated `delivery_id`/`has_served_receipt=True` events never update `variant_activity`/`reuse_read_ack_count` and are ignored as `ignored_served_only` on evaluation).
   8. What actually left and to whom: `holds` (`redacted` / `no_longer_eligible` reads return empty `resources={}` and never leave an ack token).
   9. World outside daemon: `not applicable` (in-memory delivery receipts without external RPC persistence).
   10. Evidence and oracles: `fixed here` (`test_refused_and_synthetic_delivery_reads_never_count_or_refresh_dormancy` + `allow_refused_or_synthetic_delivery_usage` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated for verified Delivery flow and `repo-z`).

#### Stage-2 Round-4 F2 (Lens 4, 6, 7: Quarantine checks on merged output digests before persisting `propose_variant_merge`)
1. **Invariant:** Proposed merged artifacts whose component digests or resulting `merged_ref_digest` are quarantined must be refused at proposal creation time *before* computing diffs or persisting `merge_proposals`, using the exact same quarantine oracle as merge approval.
2. **Sibling sweep:** Extracted `_check_merged_output_quarantined` shared between `propose_variant_merge` (fixed here, called prior to diffing or writing `merge_proposals`) and `approve_variant_merge` (checks live quarantine at approval time — holds); audited `commit_batch_promotion` (calls `_validate_promotion_item` before mutating — holds) and `apply_default_switch` (checks live quarantine on candidate — holds).
3. **Lens table:**
   1. Crash between durable steps: `holds` (`_check_merged_output_quarantined` runs before writing to `self.merge_proposals`).
   2. Restore, rollback, migration: `holds` (`quarantined_digests` survives store state and blocks both pre-existing and newly quarantined output digests).
   3. Old binaries/data, version fences: `holds` (digest check operates directly on SHA-256 `ResourceDigest` and `SkillRef.digest`).
   4. Every path to same invariant: `fixed here` (`propose_variant_merge` and `approve_variant_merge` share `_check_merged_output_quarantined`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded in-memory fixture store).
   6. Authority, identity, scope: `holds` (operator authority and source checks precede output quarantine check, refusing non-mutating before storing proposals).
   7. Fail closed at limits/unknown: `fixed here` (both quarantined merged component digests and quarantined `merged_ref_digest` fail closed with `(QUARANTINED, "merged_output_quarantined")` at propose and approve time).
   8. What actually left and to whom: `holds` (no diff output or `MergeProposal` leaks when output digest is quarantined).
   9. World outside daemon: `not applicable` (in-memory `quarantined_digests` set).
   10. Evidence and oracles: `fixed here` (added `merged_resources_quarantined` & `merged_ref_digest_quarantined` to `test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined` + `drop_merge_propose_output_quarantine_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated to 10 cases and mutant #35).

#### Stage-2 Round-4 F3 (Lens 2, 4, 7, 10: Exact attested-count drift verification in `apply_default_switch`)
1. **Invariant:** An approved default-switch proposal must be refused if live attested counts or outcome statistics drift from the exact signed proposal values between approval signing and `apply_default_switch`, even when the candidate still satisfies threshold eligibility.
2. **Sibling sweep:** Audited `apply_default_switch` (fixed here: verifies all 7 attested count/diversity/outcome fields on `live_eval.proposal` against `proposal`), `commit_batch_promotion` (binds full `SkillRef`, `closure_resource_digests`, and `expected_owner_head_ref` — holds), and `approve_variant_merge` (binds full `owner_heads`, `merged_ref_digest`, `closure_resource_digests`, and live closure bytes — holds).
3. **Lens table:**
   1. Crash between durable steps: `holds` (drift verification runs before consuming nonce or updating `owner_defaults`).
   2. Restore, rollback, migration: `fixed here` (evidence added/removed/re-evaluated post-signing fails closed with `REVISION_CONFLICT` even if `live_eval.eligible` stays `True`).
   3. Old binaries/data, version fences: `holds` (`DefaultSwitchProposal.approval_digest` already covers attested counts; live recheck prevents TOCTOU drift without changing schema).
   4. Every path to same invariant: `holds` (`apply_default_switch` is the single mutation entrypoint for `owner_defaults` switches).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded fixture; explicit TOCTOU simulation via post-signing usage events).
   6. Authority, identity, scope: `holds` (existing approval envelope binding and operator check remain intact).
   7. Fail closed at limits/unknown: `fixed here` (any mismatch across `valid_read_ack_count`, `distinct_repos`, `distinct_tasks`, `candidate_succeeded_count`, `candidate_total_count`, `default_succeeded_count`, or `default_total_count` raises `(REVISION_CONFLICT, "default_switch_evidence_drifted")`).
   8. What actually left and to whom: `not applicable` (owner-scope pointer metadata only; no cross-repo disclosure).
   9. World outside daemon: `not applicable` (in-memory usage events).
   10. Evidence and oracles: `fixed here` (`candidate_evidence_drifted_still_eligible` & `default_evidence_drifted_still_eligible` in `test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable` + `drop_default_switch_evidence_drift_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated to 19 cases and mutant #36).

#### Stage-2 Round-4 F4 (Lens 4, 7, 8, 10: Numeric and backtick POSIX root paths in §8.7 project-content gate + `/plan` tradeoff)
1. **Invariant:** The §8.7 `project-content` gate must scan the same path patterns uniformly across raw prose, Markdown inline backticks, and single-component numeric root paths while permitting clean relative paths.
2. **Sibling sweep:** Audited `_ABS_POSIX_ROOT_RE` in `sp4_promotion_fixtures.py` (fixed here: handles `(?<=[\s(\[\"'=,:`])` and `(?=$|[\s)\]}\"'.,;!?`])` plus numeric single components `(?!\d+\.\d+)(?:[A-Za-z0-9._-]+)`), `_scan_text_for_paths_and_idents` (reused identically by `_validate_project_content_gate` across `commit_batch_promotion`, `approve_variant_merge`, and `apply_default_switch`, plus resource filenames — holds), and `PrivacyFilter` redaction (unchanged — holds). Documented the `/plan` slash-command conservative fail-closed tradeoff in §1.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure read/validation predicate).
   2. Restore, rollback, migration: `not applicable` (stateless regex predicate).
   3. Old binaries/data, version fences: `not applicable` (fixture-scope path scanner; final production §8.7 rules wait on SP4-4/§19).
   4. Every path to same invariant: `holds` (single `_ABS_POSIX_ROOT_RE` and `_validate_project_content_gate` used by batch promotion, merge approval, and default switch).
   5. Concurrency, shutdown, cutoffs: `not applicable` (pure function over resource strings).
   6. Authority, identity, scope: `holds` (blocks un-sanitized root-relative or project-specific content before owner-scope publication).
   7. Fail closed at limits/unknown: `fixed here` (numeric single-component `/2026` and backtick-wrapped `` `/build-cache` `` / `` `/2026` `` fail closed while clean relative paths `docs/runbook.md` and `notes/checklist.md` pass).
   8. What actually left and to whom: `fixed here` (prevents project-specific paths wrapped in Markdown code spans from leaving `repo-x`).
   9. World outside daemon: `not applicable` (scans string payloads in memory, not host paths).
   10. Evidence and oracles: `fixed here` (`test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources` 12 cases, `test_project_content_gate_allows_clean_relative_paths`, `test_approve_merge_and_default_switch_block_numeric_and_backtick_paths`, and `drop_backtick_and_numeric_path_regex` mutant killed).
   11. Document agrees with itself: `fixed here` (§1 tradeoff note, §6, and §7 updated).

#### Stage-2 Round-4 F5 (Lens 2, 4, 6, 10: Dormancy sweep & restore across all `OWNER` revisions of a variant)
1. **Invariant:** Marking a variant `DORMANT` or restoring it to `ACTIVE` must apply across **all** `SkillScope.OWNER` revisions of `(owner_id, group_id, variant_id)` so older revisions neither leak through unpinned search/delivery nor stay stranded `DORMANT` after restore.
2. **Sibling sweep:** Extracted `_variant_owner_records(owner_id, group_id, variant_id)`; updated both `sweep_dormant_variants` (transitions all `OWNER/ACTIVE` revisions of that variant) and `restore_dormant_variant` (transitions all `OWNER/DORMANT` revisions of that variant back to `ACTIVE` without modifying `SkillScope.PROJECT` revisions, `owner_defaults`, or `repo_pins`); checked `search_knowledge` & `prepare_task` (already check each record's `.status`, emitting `pinned_variant_dormant` on pinned revisions — holds) and `commit_batch_promotion` (only promotes `PROJECT` revisions — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory dict replacement after threshold check).
   2. Restore, rollback, migration: `fixed here` (`restore_dormant_variant` restores all `OWNER/DORMANT` revisions `(v1..vN)` together without touching `owner_defaults` or `repo_pins`).
   3. Old binaries/data, version fences: `holds` (each revision keeps its own `SkillRef` epoch, revision, and digest).
   4. Every path to same invariant: `fixed here` (`sweep_dormant_variants` and `restore_dormant_variant` share `_variant_owner_records`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded sweep at explicit `now` timestamp).
   6. Authority, identity, scope: `fixed here` (`PROJECT` revisions remain untouched; unpinned repos stop receiving stale older `OWNER` revisions via `search_knowledge` / `prepare_task`; operator authority required on restore).
   7. Fail closed at limits/unknown: `holds` (`search_knowledge` & `prepare_task` filter/warn on `DORMANT` status per revision).
   8. What actually left and to whom: `holds` (no dormant `OWNER` revision resources served to unpinned repos; pinned repo receives `pinned_variant_dormant` warning only for its pinned ref).
   9. World outside daemon: `not applicable` (in-memory fixture store).
   10. Evidence and oracles: `fixed here` (`test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant` + `mark_only_head_dormant` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-4 F6 (Lens 1, 7, 10: Complete `SkillEvidence` / `reuse_read_ack_count` / `source_label` snapshot & strict ACL error propagation)
1. **Invariant:** State-unchanged assertions must snapshot every persisted skill, evidence, and lineage field, and snapshot probes must propagate unexpected storage failures rather than silently mapping them to `not_found`.
2. **Sibling sweep:** Audited `SkillStateRow` (`added reuse_read_ack_count`, `source_label`), `PromotionStateSnapshot` (added `evidences` digest/lineage/scope snapshot and `revoked_evidence_ids`), `capture_state` (fixed here: snapshots `self.evidences`, `self.revoked_evidence_ids`, `rec.reuse_read_ack_count`, `rec.source_label`, and propagates unexpected `BrainError` codes outside `{QUARANTINED, NOT_FOUND}`), and `assert_promotion_state_unchanged` (added explicit checks on `evidences` and `revoked_evidence_ids`, plus second merge approval integration check in `test_variant_merge_refuses_existing_variant_or_skill_id_and_racing_proposals`).
3. **Lens table:**
   1. Crash between durable steps: `fixed here` (atomicity helper now detects silent tampering of `evidences`, `revoked_evidence_ids`, `reuse_read_ack_count`, or `source_label` across any refused operation).
   2. Restore, rollback, migration: `holds` (revoked evidence and ACL state remain verifiable across snapshot comparisons).
   3. Old binaries/data, version fences: `not applicable` (test-oracle dataclass in `sp4_promotion_fixtures.py`).
   4. Every path to same invariant: `holds` (all negative matrix and lifecycle tests use shared `capture_state` + `assert_promotion_state_unchanged`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (synchronous snapshot capture).
   6. Authority, identity, scope: `holds` (`capture_state` continues probing `read_evidence` per `(ev_id, repo_id)`).
   7. Fail closed at limits/unknown: `fixed here` (non-`{QUARANTINED, NOT_FOUND}` `BrainError`s such as `STORAGE_CORRUPT` propagate instead of masking as `not_found`).
   8. What actually left and to whom: `holds` (cross-repo `evidence_acl` invariant remains checked on every snapshot).
   9. World outside daemon: `not applicable` (in-memory store probe).
   10. Evidence and oracles: `fixed here` (`test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` + `swallow_unexpected_acl_errors` mutant killed).
   11. Document agrees with itself: `fixed here` (§1, §5, §6, and §7 updated).

#### Stage-2 Round-4 M1 (Lens 3, 4, 7: Collision-free synthetic resource digest key prefixes across all approval manifest builders)
1. **Invariant:** Synthetic resource digest names injected into `ApprovalMessage.resource_digests` must inhabit a disjoint namespace from reserved subject-binding keys (`skill_ref`, `merge_proposal`, `proposal`, `schema_version`, etc.).
2. **Sibling sweep:** Audited all 3 builders in `sp4_promotion_fixtures.py`: `build_promotion_approval_message` (`item:{idx}:res:{res.name}`), `build_variant_merge_approval_message` (`merged:res:{res.name}`), and `build_default_switch_approval_message` (`candidate:res:{res.name}`); checked `build_batch_promotion_manifest` (builds items before message — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure approval-message construction helper).
   2. Restore, rollback, migration: `not applicable` (pure approval-message construction helper).
   3. Old binaries/data, version fences: `fixed here` (disjoint `:res:` prefix prevents key shadowing even if a skill contains `skill_ref`, `merge_proposal`, or `proposal` as an accompanying resource filename).
   4. Every path to same invariant: `fixed here` (all 3 `build_*_approval_message` builders updated uniformly).
   5. Concurrency, shutdown, cutoffs: `not applicable` (pure deterministic builder).
   6. Authority, identity, scope: `holds` (wire round-trip preserves exact `canonical_bytes()` across sorted resource digests).
   7. Fail closed at limits/unknown: `holds` (distinct keys ensure subject digest binds without resource collision).
   8. What actually left and to whom: `not applicable` (digest name formatting only; digests still SHA-256 of bytes).
   9. World outside daemon: `not applicable` (in-memory construction).
   10. Evidence and oracles: `fixed here` (`test_approval_wire_roundtrip_across_batch_merge_and_default_switch` exercises filenames `skill_ref`, `merge_proposal`, and `proposal` + `collide_resource_digest_keys_with_skill_ref` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-4 M2 (Lens 11 & `@reviewer` `#34` deferred minors: Reasoned `not applicable` rows + empty `task_id` & ACL error mutants)
1. **Invariant:** Every `not applicable` entry in review-lens tables must state its explicit reason, and all deferred minor assertions (`task_id` whitespace/empty check, ACL unexpected-error propagation, `/plan` regex tradeoff) must have pinned tests and mutation gates.
2. **Sibling sweep:** Audited every `not applicable` line in `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md` via `rg -n "not applicable"` and added explicit parenthetical reasons to the 7 remaining bare rows (`Stage-2 Round-3 M1` lines 5/8/9 and `Stage-2 Round-3 M2` lines 5/7/8/9); verified `u-empty-task` direct delivery case and `swallow_unexpected_acl_errors` / `drop_ack_task_required` mutants; documented `/plan` conservative tradeoff in §1.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (documentation audit & test/mutant additions only).
   2. Restore, rollback, migration: `not applicable` (documentation audit & test/mutant additions only).
   3. Old binaries/data, version fences: `not applicable` (documentation audit & test/mutant additions only).
   4. Every path to same invariant: `holds` (`rg` confirms zero bare `not applicable` entries remain across all fix notes).
   5. Concurrency, shutdown, cutoffs: `not applicable` (documentation audit & test/mutant additions only).
   6. Authority, identity, scope: `holds` (empty `task_id` remains blocked even with a server-issued delivery receipt present).
   7. Fail closed at limits/unknown: `fixed here` (empty/whitespace `task_id` and non-ACL `BrainError`s fail closed).
   8. What actually left and to whom: `not applicable` (documentation audit & test/mutant additions only).
   9. World outside daemon: `not applicable` (documentation audit & test/mutant additions only).
   10. Evidence and oracles: `fixed here` (`drop_ack_task_required` & `swallow_unexpected_acl_errors` mutants killed; `u-empty-task` verified).
   11. Document agrees with itself: `fixed here` (all 38 Stage-1..Round-4 fix notes updated cleanly and aligned with Round-5 notes below).

### Stage-2 Round-5 Fix Notes (`@codex-reviewer` `#51` F1–F7, M1–M2 & `@reviewer` `#47` failure-only drift)

#### Stage-2 Round-5 F1 (Lens 4, 6, 10: Server-issued 1-to-1 `ServedReceiptRecord` & temporal read ordering)
1. **Invariant:** Each counted `ReadAck` and dormancy refresh must be backed by a unique server-issued `ServedReceiptRecord` minted during an `ok` Delivery `get_artifact` read, usable at most once for `ReadAck`/`variant_activity` refresh and never retroactively matching usage events logged prior to that read.
2. **Sibling sweep:** Added `ServedReceiptRecord` & `ReadSkillResult.served_receipt_id`, replaced `verified_delivery_reads` with `issued_served_receipts` (`_receipt_seq`) and `dormancy_refreshed_receipts` in `FixturePromotionStore`, updated `_is_verified_delivery_event(ev, usage_idx)` (checking receipt existence, `(delivery_id, repo_id, task_id, skill_ref)` binding, and `usage_idx >= issued_after_usage_index`), `record_usage` (first-use `dormancy_refreshed_receipts` gate), `_valid_read_ack_events` (`enumerate` index + 1-to-1 `seen_receipts`/`seen_acks`), `evaluate_default_switch` (`enumerate` index for `ignored_served_only`), `_record_delivery_usage` (returns real `(dlv_id, actual_receipt_id)`), and `u-empty-task` (uses synthetic `ServedReceiptRecord`); checked `prepare_task` / `create_delivery` / explicit `get_artifact` (`served_receipt_id=None` on explicit & refused reads — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory store; `issued_served_receipts` and `ReadSkillResult.served_receipt_id` mint after all ACL/pin/dormancy/quarantine checks succeed).
   2. Restore, rollback, migration: `holds` (existing `issued_served_receipts` remain bound to exact `SkillRef` epoch/revision/digest).
   3. Old binaries/data, version fences: `holds` (`ServedReceiptRecord.skill_ref` carries full `(skill_id, revision_epoch, revision, digest)`).
   4. Every path to same invariant: `fixed here` (single `_is_verified_delivery_event(ev, usage_idx)` enforces receipt + temporal check across `record_usage`, `_valid_read_ack_events`, and `evaluate_default_switch`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded in-memory fixture using monotonic `_receipt_seq` and `issued_after_usage_index`).
   6. Authority, identity, scope: `fixed here` (prevents one `delivery_id` from validating forged `served_receipt_id` strings, prevents receipt replay across tasks or dormancy timestamps, and blocks pre-read usage events).
   7. Fail closed at limits/unknown: `fixed here` (missing/unissued receipts, mismatched binding, pre-read `usage_idx < issued_after_usage_index`, and replayed receipts fail attribution cleanly).
   8. What actually left and to whom: `holds` (refused `redacted`/`no_longer_eligible` and explicit reads return `served_receipt_id=None`).
   9. World outside daemon: `not applicable` (in-memory delivery receipts with no external RPC transport).
   10. Evidence and oracles: `fixed here` (`test_delivery_read_issues_unique_receipt_one_to_one_and_blocks_retroactive_events` + `drop_receipt_binding_and_retroactive_check` & `allow_receipt_dormancy_replay` mutants killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated with `ServedReceiptRecord` flow).

#### Stage-2 Round-5 F2 (Lens 4, 6, 8, 10: Pre-existing unpinned Delivery stops serving `DORMANT` variants)
1. **Invariant:** An unpinned `mcp_delivery` read must stop serving a variant (`status="no_longer_eligible"`, empty `resources={}`, `served_receipt_id=None`) once that variant sweeps to `DORMANT`, while pinned deliveries continue serving their exact pinned ref and historical explicit reads remain available.
2. **Sibling sweep:** Updated `get_artifact` Delivery branch to refuse `cur_pin is None and rec.status is not SkillStatus.ACTIVE` with `status="no_longer_eligible"` after quarantine check (`redacted` still beats `no_longer_eligible`); audited `prepare_task` (already filters unpinned `DORMANT` and emits `pinned_variant_dormant` on pinned ref — holds), `search_knowledge` (already skips `rec.status is not SkillStatus.ACTIVE` — holds), `sweep_dormant_variants` / `restore_dormant_variant` (updates all `OWNER` revisions via `_variant_owner_records` — holds), and explicit `get_artifact(..., delivery_id=None)` (still returns historical `status="ok"` — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read-only guard inside `get_artifact` checking committed `rec.status`).
   2. Restore, rollback, migration: `fixed here` (`restore_dormant_variant` re-enables pre-restore Deliveries on the restored active head `rev2` while superseded `rev1` and non-restored `DORMANT` Deliveries remain `no_longer_eligible` — cross-checked under `Stage-2 Round-6 F1` & `M3`).
   3. Old binaries/data, version fences: `holds` (`rec.status` is inspected on exact resolved `SkillRef`).
   4. Every path to same invariant: `fixed here` (`search_knowledge`, `prepare_task`, and now Delivery `get_artifact` all block unpinned `DORMANT` delivery while allowing explicit historical lookup & pinned refs).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-threaded read against committed store status).
   6. Authority, identity, scope: `fixed here` (`cur_pin == skill_ref` remains eligible for pinned repo; unpinned repo `cur_pin is None` returns `no_longer_eligible`).
   7. Fail closed at limits/unknown: `fixed here` (any non-`ACTIVE` unpinned status in Delivery fails closed with `no_longer_eligible` and `served_receipt_id=None`).
   8. What actually left and to whom: `fixed here` (zero dormant bytes or `served_receipt_id` leave on unpinned Delivery reads).
   9. World outside daemon: `not applicable` (in-memory store bytes only).
   10. Evidence and oracles: `fixed here` (`test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant` extended with pre-sweep `rev2`/`rev1` unpinned Deliveries, pinned Delivery, and post-restore Delivery + `serve_dormant_preexisting_delivery_unpinned` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-5 F3 (Lens 4, 7, 8: Dotted numeric & Unicode UTF-8 POSIX paths across §8.7 project-content gate)
1. **Invariant:** The §8.7 `project-content` gate must detect both single- and multi-component absolute POSIX paths containing dotted numeric tokens and Unicode UTF-8 characters (raw and backticked) uniformly across all promotion/merge/default-switch gates while permitting clean relative paths, versions, and numeric ratios.
2. **Sibling sweep:** Unified `_POSIX_SEG_CHARS = r"[\w\u0300-\u036f\u1dc0-\u1dff.%~+-]+"` across both `_ABS_POSIX_MULTI_RE` and `_ABS_POSIX_ROOT_RE`, removed the `(?!\d+\.\d+)` carveout (clean ratios `1/2.5` stay excluded by delimiter lookbehind `(?<=[\s(\[\"'=,:`])`), and aligned both lookbehinds so Unicode relative paths such as `notes/données/résumé.md` pass cleanly; checked `_ABS_WIN_PATH_RE`, `_UNC_PATH_RE`, resource filenames (`check_project_content`), `propose_variant_merge`, `approve_variant_merge`, `apply_default_switch`, and `commit_batch_promotion` (all call `_scan_text_for_paths_and_idents` — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure regex validator function).
   2. Restore, rollback, migration: `not applicable` (stateless validation function).
   3. Old binaries/data, version fences: `not applicable` (fixture-scope regex; §19 locks production patterns).
   4. Every path to same invariant: `fixed here` (`_ABS_POSIX_MULTI_RE` and `_ABS_POSIX_ROOT_RE` use shared `_POSIX_SEG_CHARS` across resource names and bodies on batch, merge, and default switch).
   5. Concurrency, shutdown, cutoffs: `not applicable` (stateless deterministic scan).
   6. Authority, identity, scope: `holds` (blocks un-sanitized project paths across both prose and code spans before `OWNER` scope entry).
   7. Fail closed at limits/unknown: `fixed here` (`/2026.1`, `` `/2026.1` ``, `/données`, `` `/données` ``, `/team/données/file.md`, and `/dự-án/notes` fail closed; clean controls `docs/runbook.md`, `notes/données/résumé.md`, `v2.1`, `1/2.5` pass).
   8. What actually left and to whom: `fixed here` (prevents dotted numeric & non-ASCII root path disclosure).
   9. World outside daemon: `not applicable` (scans resource bytes in memory, not host paths).
   10. Evidence and oracles: `fixed here` (expanded `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources` to 18 cases, `test_project_content_gate_allows_clean_relative_paths`, `test_approve_merge_and_default_switch_block_numeric_and_backtick_paths` + `drop_unicode_and_dotted_numeric_path_regex` mutant killed).
   11. Document agrees with itself: `fixed here` (§1, §6, and §7 updated).

#### Stage-2 Round-5 F4 (Lens 4, 6, 10: Enforce enrolled `SignerRecord.public_key` & `key_digest` in `_verify_signed_approval`)
1. **Invariant:** Approval signature verification must validate and verify signatures directly against the enrolled `public_key` and `key_digest` on the active `SignerRecord`, never trusting an unchecked private key object stored alongside the record.
2. **Sibling sweep:** Added `_expected_signer_key_digest` and `verify_enrolled_signer_signature`, removed private-key storage from `FixturePromotionStore.signers: dict[str, SignerRecord]` (keeping `add_signer(enrollment, key=...)` API compatibility and `revoke_signer` cleanly), and updated `_verify_signed_approval` (shared by `commit_batch_promotion`, `approve_variant_merge`, and `apply_default_switch`); checked `self.signers` usages repository-wide via `rg` (zero external consumers unpack tuples — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read-only cryptographic verification before mutating store).
   2. Restore, rollback, migration: `holds` (`trust_generation` and `SignerRecord.revoked` / `key_digest` checks remain intact post-restore).
   3. Old binaries/data, version fences: `holds` (enforces exact OpenSSH `ssh-ed25519` wire framing and SHA-256 `key_digest` format matching `SignerEnrollment`).
   4. Every path to same invariant: `fixed here` (batch, merge, and default switch all flow through `_verify_signed_approval` -> `verify_enrolled_signer_signature`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (stateless cryptographic check).
   6. Authority, identity, scope: `fixed here` (validates `signer.key_digest == expected_digest` and verifies signature against decoded `Ed25519PublicKey` from `signer.public_key`).
   7. Fail closed at limits/unknown: `fixed here` (malformed SSH key line, length mismatch, non-`ssh-ed25519` key type, `key_digest` mismatch, or bad signature all return `False` -> `(UNAUTHENTICATED, "invalid_approval_signature")`).
   8. What actually left and to whom: `not applicable` (store no longer retains signer private keys in memory).
   9. World outside daemon: `not applicable` (in-memory signature check against enrolled `SignerRecord`).
   10. Evidence and oracles: `fixed here` (`test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops` + `drop_signer_key_digest_check` & `drop_signer_enrolled_pubkey_verify` mutants killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-5 F5 (Lens 6, 10: Derived rate properties on `DefaultSwitchProposal` + failure-only drift coverage)
1. **Invariant:** Decision statistics exposed on `DefaultSwitchProposal` must be derived from its digested, live-verified integer outcome counts rather than stored as independent unchecked floats.
2. **Sibling sweep:** Converted `candidate_success_rate` and `default_success_rate` on `DefaultSwitchProposal` to `@property`s computed from `(succeeded_count / total_count) if total_count > 0 else 0.0`, removed redundant float args in `evaluate_default_switch`, checked `proposal_digest()` & `apply_default_switch` (all 7 integer counts signed and re-verified live — holds), and added `@reviewer` `#47` failure-only drift (`default_failure_only_drifted_still_eligible`) alongside zero-sample control (`default_total_count == 0`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure `@property` calculation on frozen proposal dataclass).
   2. Restore, rollback, migration: `holds` (derived properties stay consistent across any retained proposal).
   3. Old binaries/data, version fences: `holds` (`proposal_digest()` already excludes raw floats and hashes exact canonical integers).
   4. Every path to same invariant: `holds` (every reader of `.candidate_success_rate` / `.default_success_rate` reads directly from signed integer counts).
   5. Concurrency, shutdown, cutoffs: `not applicable` (immutable frozen dataclass properties).
   6. Authority, identity, scope: `fixed here` (untrusted caller-injected float rates cannot even be constructed on `DefaultSwitchProposal`).
   7. Fail closed at limits/unknown: `fixed here` (zero-sample `total_count == 0` returns `0.0` cleanly without `ZeroDivisionError`; failure-only `default_total_count` drift fails closed in `apply_default_switch`).
   8. What actually left and to whom: `not applicable` (internal statistics computation only).
   9. World outside daemon: `not applicable` (in-memory arithmetic only).
   10. Evidence and oracles: `fixed here` (`test_default_switch_proposal_derives_rates_from_signed_counts_and_handles_zero_samples` + `default_failure_only_drifted_still_eligible` -> `drop_default_switch_evidence_drift_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-5 F6 (Lens 1, 4, 10: Include delivery/receipt state in `PromotionStateSnapshot` & fix second merge baseline)
1. **Invariant:** Refusal state snapshots must cover all mutable delivery and server-receipt maps, and negative-path tests must capture baseline state immediately before the refused operation and assert `assert_promotion_state_unchanged`.
2. **Sibling sweep:** Added `deliveries`, `issued_served_receipts`, and `dormancy_refreshed_receipts` to `PromotionStateSnapshot`, `capture_state`, and `assert_promotion_state_unchanged`; fixed `test_variant_merge_proposal_diffs_union_lineage_and_separation_from_batch_promotion` to capture `before_second` *after* `_signed_merge` and call `assert_promotion_state_unchanged`; audited every other `capture_state` call in `test_sp4_skill_promotion.py` via `rg` (all other refused cases already capture immediately before the refused call and call `assert_promotion_state_unchanged` — holds).
3. **Lens table:**
   1. Crash between durable steps: `fixed here` (any unintended mutation to `deliveries`, `issued_served_receipts`, or `dormancy_refreshed_receipts` is now caught across every refusal matrix).
   2. Restore, rollback, migration: `holds` (complete state invariant snapshot across operations).
   3. Old binaries/data, version fences: `not applicable` (test-oracle snapshot dataclass in `sp4_promotion_fixtures.py`).
   4. Every path to same invariant: `fixed here` (shared `capture_state` + `assert_promotion_state_unchanged` fixed across all tests, including second merge approval).
   5. Concurrency, shutdown, cutoffs: `not applicable` (synchronous snapshot check).
   6. Authority, identity, scope: `holds` (`deliveries` binds `(principal_id, repo_id, task_id, refs)`).
   7. Fail closed at limits/unknown: `holds` (exact map/set equality assertions fail closed on any diff).
   8. What actually left and to whom: `holds` (existing `evidence_acl` invariant retained).
   9. World outside daemon: `not applicable` (in-memory store dictionaries).
   10. Evidence and oracles: `fixed here` (`test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` + `drop_deliveries_and_receipts_snapshot_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§5, §6, and §7 updated).

#### Stage-2 Round-5 F7 (Lens 10: Non-coincident `promotion_queue` ranking & deterministic tie-break oracle + mutant)
1. **Invariant:** Queue priority tests must verify that `reuse_read_ack_count` outranks insertion order and lexical `skill_id` order, with deterministic tie-breaking on equal reuse counts.
2. **Sibling sweep:** Added `test_promotion_queue_orders_by_reuse_count_before_insertion_and_skill_id` inserting `skill-alpha-low` (1), `skill-beta-mid` (3), and `skill-zeta-high` (9) plus equal-count `skill_id`, `revision_epoch`, and `revision` tie-break records out of order; audited `promotion_queue` (`sp4_promotion_fixtures.py`) sort key `(-rec.reuse_read_ack_count, rec.ref.skill_id, rec.ref.revision_epoch, rec.ref.revision)` (already deterministic — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure read-only sort over `project_heads`).
   2. Restore, rollback, migration: `holds` (`revision_epoch` breaks ties deterministically across restore epochs).
   3. Old binaries/data, version fences: `holds` (uses full `SkillRef` tuple tie-breakers).
   4. Every path to same invariant: `holds` (`promotion_queue` is the single queue ranking API).
   5. Concurrency, shutdown, cutoffs: `not applicable` (synchronous read query).
   6. Authority, identity, scope: `holds` (filters to `owner_id`, `source_repo_id`, `PROJECT`, `ACTIVE`, non-quarantined).
   7. Fail closed at limits/unknown: `holds` (quarantined heads remain excluded).
   8. What actually left and to whom: `not applicable` (owner-local queue ordering).
   9. World outside daemon: `not applicable` (in-memory list sort).
   10. Evidence and oracles: `fixed here` (`test_promotion_queue_orders_by_reuse_count_before_insertion_and_skill_id` + `drop_promotion_queue_reuse_sort` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-5 M1 (Lens 3, 4, 10: Reserved collision keys tested across batch, merge, and default switch builders)
1. **Invariant:** Resource-digest namespace isolation tests must exercise every top-level reserved subject key as well as indexed keys across all approval message builders.
2. **Sibling sweep:** Extended `test_approval_wire_roundtrip_across_batch_merge_and_default_switch` so batch tests `"manifest"` + `"skill_ref"`, merge tests `"merge_proposal"` + `"source_a_ref"`, and default switch tests `"proposal"` + `"candidate_ref"` with exact wire key set assertions; verified all 3 `build_*_approval_message` builders share disjoint `:res:` prefixes (`item:{idx}:res:`, `merged:res:`, `candidate:res:`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure message builder test).
   2. Restore, rollback, migration: `not applicable` (pure message builder test).
   3. Old binaries/data, version fences: `fixed here` (tests both reserved top-level and indexed key names across all 3 builders).
   4. Every path to same invariant: `fixed here` (added dedicated mutants `collide_merge_and_default_resource_digest_keys` and `collide_default_switch_resource_digest_keys` alongside batch mutant).
   5. Concurrency, shutdown, cutoffs: `not applicable` (deterministic message builder).
   6. Authority, identity, scope: `holds` (wire round-trip `canonical_bytes()` verified intact).
   7. Fail closed at limits/unknown: `holds` (`_kernel_approval` rejects duplicate resource digest names cleanly when unprefixed).
   8. What actually left and to whom: `not applicable` (SHA-256 digest map keys only).
   9. World outside daemon: `not applicable` (in-memory builder).
   10. Evidence and oracles: `fixed here` (`test_approval_wire_roundtrip_across_batch_merge_and_default_switch` + 3 collision mutants killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-5 M2 (Lens 10, 11 / §20 case 15: Traceable commands, `superbrain.__file__`, & artifact digests in §7)
1. **Invariant:** Reported verification and mutation claims must link to exact runnable commands, interpreter resolution paths (`superbrain.__file__`), RED-before-fix outcomes, and immutable SHA-256 artifact/config digests without leaking host-private directories.
2. **Sibling sweep:** Updated §7 of `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md` with Initial RED + Stage-2 Round-5 RED counts, `pyproject.toml` and owned-file SHA-256 digests, Py 3.14.3 and Py 3.11.9 commands + `superbrain.__file__` resolution notes, and full `51`-entry mutant table matching `scratch/run_mutations.py`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (documentation traceability table only).
   2. Restore, rollback, migration: `not applicable` (documentation traceability table only).
   3. Old binaries/data, version fences: `not applicable` (documentation traceability table only).
   4. Every path to same invariant: `holds` (initial RED, Round-5 RED, Py 3.14, Py 3.11, static gates, and mutation runs all documented consistently).
   5. Concurrency, shutdown, cutoffs: `not applicable` (documentation traceability table only).
   6. Authority, identity, scope: `holds` (explicit `fixture` scope and zero host private-path leaks preserved).
   7. Fail closed at limits/unknown: `not applicable` (documentation traceability table only).
   8. What actually left and to whom: `not applicable` (documentation traceability table only).
   9. World outside daemon: `not applicable` (documentation traceability table only).
   10. Evidence and oracles: `fixed here` (historical Round-5 receipts updated alongside Stage-2 Round-6 `F7` receipts in §7).
   11. Document agrees with itself: `fixed here` (all 58 fix notes Stage-1..Round-6 contain explicit 1..11 reasoned rows and match §1–§8).

### Stage-2 Round-6 Fix Notes (`@codex-reviewer` `#73`: F1–F7, M1–M4)

#### Stage-2 Round-6 F1 (Lens 4, 6, 10: `create_delivery` enforces `prepare_task` nomination; Delivery retry tracks live eligibility)
1. **Invariant:** Delivery creation may only mint bundles for `SkillRef`s currently nominated by §8.8 resolution (`pin` > `project head` > `owner default`), separate from pre-existing Delivery retry checks against live quarantine and nomination.
2. **Sibling sweep:** Audited `create_delivery` (`tests/support/sp4_promotion_fixtures.py`: now checks non-empty `skill_refs`, repo visibility `NOT_FOUND`, and `ref in {c.skill_ref for c in self.prepare_task(principal, repo_id)}` raising `skill_ref_not_nominated`), Delivery `get_artifact` (checks `_is_quarantined` then `_candidate_for_group(..., include_dormant_pinned=True)` returning `no_longer_eligible` when pin shifts, head supersedes, or unpinned variant goes dormant), `_candidate_for_group`, and all test helpers (`_setup_default_group_with_evidence` pins `repo-cand-1`/`repo-cand-2` for `var_b` evidence while keeping `repo-y` unpinned; added `test_create_delivery_refuses_unnominated_cross_repo_superseded_or_dormant_refs` and updated existing pre-existing-delivery retry setup).
3. **Lens table:**
   1. Crash between durable steps: `holds` (validation runs before incrementing `_delivery_seq` or writing `self.deliveries`).
   2. Restore, rollback, migration: `holds` (`prepare_task` and `_candidate_for_group` resolve across live `restore_epoch`, `repo_pins`, `owner_heads`, and `owner_defaults`).
   3. Old binaries/data, version fences: `holds` (nomination matches full 4-tuple `SkillRef`).
   4. Every path to same invariant: `fixed here` (`create_delivery` delegates directly to `prepare_task` and visibility checks, while Delivery `get_artifact` checks `_candidate_for_group(..., include_dormant_pinned=True)`).
   5. Concurrency, shutdown, cutoffs: `fixed here` (deliveries created *before* supersession, pin change, or dormancy still fail safely at `get_artifact` retry time).
   6. Authority, identity, scope: `fixed here` (cross-repo private `PROJECT` refs fail `NOT_FOUND`; unnominated/superseded/dormant refs fail `INVALID_INPUT`).
   7. Fail closed at limits/unknown: `fixed here` (empty `skill_refs`, non-default candidate, older revision, and unpinned dormant ref fail closed).
   8. What actually left and to whom: `holds` (`redacted` still beats `no_longer_eligible`, returning `{}` resources and `served_receipt_id=None`).
   9. World outside daemon: `not applicable` (in-memory delivery table without host IPC).
   10. Evidence and oracles: `fixed here` (`test_create_delivery_refuses_unnominated_cross_repo_superseded_or_dormant_refs` + `drop_create_delivery_nomination_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated, eliminating `Stage-2 Round-5 F2` contradiction under `M3`).

#### Stage-2 Round-6 F2 (Lens 5, 6, 8, 10: `principal_id` authentication & server `served_at` dormancy attribution)
1. **Invariant:** Usage attribution and dormancy refresh must authenticate the reporting principal against the server-issued `ServedReceiptRecord` and compute idle timing solely from server-recorded `served_at`, never trusting unauthenticated `principal_id`s or caller-chosen `observed_at` timestamps.
2. **Sibling sweep:** Added `principal_id: str | None = None` to `SkillUsageEvent`, `served_at: datetime` to `ServedReceiptRecord`, `now: datetime | None = None` to `get_artifact`, `authenticated_usage_indices: set[int]` to `FixturePromotionStore`, shared `_verify_receipt_binding(ev, usage_idx)` helper used by both `record_usage(..., principal=...)` and `_is_verified_delivery_event`, rejected backdated `ev.observed_at < rcpt.served_at`, enforced `rcpt.served_at > prev` in `record_usage` using `rcpt.served_at`, updated all `mcp_delivery` callers (`_record_delivery_usage`, `u-empty-task`, etc.), and added `test_usage_authenticates_principal_and_uses_server_served_at_for_dormancy` plus `mid_t2` stale-receipt non-regression check.
3. **Lens table:**
   1. Crash between durable steps: `holds` (`issued_served_receipts` records server `served_at` atomically during `ok` Delivery reads).
   2. Restore, rollback, migration: `holds` (`restore_dormant_variant(..., now=...)` and server `rcpt.served_at` remain monotonic).
   3. Old binaries/data, version fences: `holds` (`principal_id` defaults `None` safely; unauthenticated `mcp_delivery` events do not count).
   4. Every path to same invariant: `fixed here` (`record_usage`, `evaluate_default_switch`, and `sweep_dormant_variants` all depend on `_verify_receipt_binding` + server `rcpt.served_at`).
   5. Concurrency, shutdown, cutoffs: `fixed here` (dormancy timing uses `rcpt.served_at`, immune to caller-backdated or forward-claimed `observed_at = t0 + 89d` or stale `rcpt_1` out-of-order replay).
   6. Authority, identity, scope: `fixed here` (`record_usage` authenticates `principal`, registered identity, `owner_id`, repo `grants`, and `rcpt.principal_id`).
   7. Fail closed at limits/unknown: `fixed here` (wrong `principal_id`, `None` `principal_id`, missing `principal` caller, or spoofed caller fail cleanly without consuming the receipt or advancing `variant_activity`).
   8. What actually left and to whom: `holds` (unauthorized principals cannot consume another principal's `ServedReceiptRecord` or refresh group dormancy).
   9. World outside daemon: `not applicable` (in-memory store with deterministic injected `now` clock).
   10. Evidence and oracles: `fixed here` (`test_usage_authenticates_principal_and_uses_server_served_at_for_dormancy` + `drop_usage_principal_check`, `use_caller_observed_at_for_dormancy`, & updated `allow_receipt_dormancy_replay` killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-6 F3 (Lens 4, 10: `record_usage` updates live `reuse_read_ack_count` on `SkillScope.PROJECT` heads)
1. **Invariant:** `promotion_queue` priority must reflect live successful verified in-repo `ReadAck`s accrued through `record_usage` on eligible `SkillScope.PROJECT` head revisions, isolated from `OWNER`-scope default-switch and dormancy ledgers.
2. **Sibling sweep:** Refactored `_verify_receipt_binding` (scope-agnostic receipt verification) vs `_is_verified_delivery_event` (`OWNER` scope only for `evaluate_default_switch` & `variant_activity`); extended `record_usage` `elif rec.scope is SkillScope.PROJECT:` branch to enforce `event.repo_id == rec.source_repo_id`, active `project_heads` match, `has_read_ack`, non-empty `read_ack_id`, `task_succeeded`, and 1-to-1 deduplication via `consumed_project_ack_receipts` / `consumed_project_ack_ids` before incrementing `reuse_read_ack_count`; checked `promotion_queue` (reads live `self.skills[ref].reuse_read_ack_count` — holds) and added `test_promotion_queue_tracks_verified_project_read_acks_via_record_usage`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory dict update; deduplication sets populate alongside `self.skills[rec.ref]`).
   2. Restore, rollback, migration: `holds` (`project_heads` & `SkillRef` match exact repo head revision).
   3. Old binaries/data, version fences: `holds` (existing seeded fixture counters and live incremented counters share `reuse_read_ack_count`).
   4. Every path to same invariant: `fixed here` (`record_usage` shares `_verify_receipt_binding` across `OWNER` and `PROJECT`, keeping `OWNER` default-switch/dormancy isolated from `PROJECT` queues).
   5. Concurrency, shutdown, cutoffs: `fixed here` (duplicate `served_receipt_id` & `read_ack_id` retries stay 1-to-1 idempotent).
   6. Authority, identity, scope: `fixed here` (cross-repo `create_delivery` denied `NOT_FOUND`; wrong caller principal ignored; non-head project revision excluded).
   7. Fail closed at limits/unknown: `fixed here` (`has_read_ack=False`, `task_succeeded=False`, reused receipt, and reused `read_ack_id` leave `reuse_read_ack_count == 0`).
   8. What actually left and to whom: `not applicable` (`PROJECT` counters remain owner/source-repo internal queue metadata).
   9. World outside daemon: `not applicable` (in-memory store ledger).
   10. Evidence and oracles: `fixed here` (`test_promotion_queue_tracks_verified_project_read_acks_via_record_usage` + `drop_project_reuse_ack_increment` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-6 F4 (Lens 4, 6, 7: Threshold config bounds `< 1`/`bool` & live store policy enforcement)
1. **Invariant:** Both `evaluate_default_switch` and `apply_default_switch` must reject malformed (`< 1` or boolean) threshold configurations and enforce the store's live configured policy thresholds rather than trusting weaker caller-supplied or previously signed proposal configurations.
2. **Sibling sweep:** Added `_require_strict_positive_int` + `__post_init__` validation to `DefaultThresholdConfig` (`min_read_acks`, `min_distinct_repos`, `min_distinct_tasks_single_repo`, `isinstance(..., bool)` guard on `require_non_inferior_success_rate`) and `DormantThresholdConfig` (`idle_days`), added `self.default_threshold_config` and `set_default_threshold_config` on `FixturePromotionStore`, enforced live store floor checks (`threshold_below_store_policy`) inside `evaluate_default_switch`, enforced `proposal.threshold_config != self.default_threshold_config` (`threshold_policy_changed`) + `config=self.default_threshold_config` inside `apply_default_switch`, updated `test_default_switch_threshold_boundary_read_ack_only(threshold_n=3)` to configure the store explicitly, and added `test_default_threshold_config_bounds_and_apply_enforces_live_store_policy`.
3. **Lens table:**
   1. Crash between durable steps: `holds` (policy checks precede `consumed_nonces` and `owner_defaults` mutations).
   2. Restore, rollback, migration: `fixed here` (tightening `default_threshold_config` after proposal signing invalidates stale weak proposals at `apply_default_switch`).
   3. Old binaries/data, version fences: `holds` (`threshold_config` serialized canonically inside `DefaultSwitchProposal.proposal_digest()`).
   4. Every path to same invariant: `fixed here` (`DefaultThresholdConfig`, `DormantThresholdConfig`, `evaluate_default_switch`, and `apply_default_switch` all enforce positive integer bounds and store policy).
   5. Concurrency, shutdown, cutoffs: `fixed here` (TOCTOU window where store policy tightens between evaluation and commit fails closed `REVISION_CONFLICT`).
   6. Authority, identity, scope: `fixed here` (caller/proposal config cannot undercut `store.default_threshold_config`).
   7. Fail closed at limits/unknown: `fixed here` (`0`, `-1`, and `bool` values raise `INVALID_INPUT`; weaker configs return `threshold_below_store_policy` / raise `threshold_policy_changed`).
   8. What actually left and to whom: `holds` (`owner_defaults` & `repo_pins` unchanged on refusal).
   9. World outside daemon: `not applicable` (in-memory store configuration).
   10. Evidence and oracles: `fixed here` (`test_default_threshold_config_bounds_and_apply_enforces_live_store_policy` + `drop_threshold_config_positive_bounds`, `drop_evaluate_and_apply_live_threshold_policy_check`, `drop_apply_live_threshold_policy_check` mutants killed).
   11. Document agrees with itself: `fixed here` (§1, §6, & §7 updated).

#### Stage-2 Round-6 F5 (Lens 4, 7, 8: Trailing `/` on multi-segment POSIX paths in §8.7 `project-content` gate)
1. **Invariant:** The §8.7 `project-content` gate must detect multi-segment absolute POSIX directory paths ending in `/` identically to paths without trailing slashes, in both raw prose and inline backticks, across all promotion/merge/default-switch gates while allowing clean relative directory paths.
2. **Sibling sweep:** Updated `_ABS_POSIX_MULTI_RE` in `sp4_promotion_fixtures.py` with optional trailing `/?` before the shared boundary lookahead; verified `_ABS_POSIX_ROOT_RE`, `_scan_text_for_paths_and_idents`, `check_project_content` (shared by `_validate_promotion_item`, `propose_variant_merge`, `approve_variant_merge`, and `apply_default_switch` — holds); added 4 failing trailing-slash cases (`/team/données/`, `` `/team/données/` ``, `/builds/cache/`, `` `/builds/cache/` ``) to `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources` and verified `builds/cache/` / `notes/données/` positive controls in `test_project_content_gate_allows_clean_relative_paths`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (stateless regex validation helper).
   2. Restore, rollback, migration: `not applicable` (stateless regex validation helper).
   3. Old binaries/data, version fences: `not applicable` (fixture-scope regex; production patterns finalize in §19).
   4. Every path to same invariant: `fixed here` (single `_ABS_POSIX_MULTI_RE` invoked across batch, merge propose/approve, and default switch on both resource names and bodies).
   5. Concurrency, shutdown, cutoffs: `not applicable` (pure synchronous string scan).
   6. Authority, identity, scope: `holds` (`owner` scope content boundary).
   7. Fail closed at limits/unknown: `fixed here` (arbitrary multi-segment POSIX directory paths with trailing `/` fail closed raw and backticked while `builds/cache/` and `notes/données/` pass).
   8. What actually left and to whom: `fixed here` (prevents project directory path leaks such as `/builds/cache/` and `/team/données/`).
   9. World outside daemon: `not applicable` (in-memory string scan, no host filesystem calls).
   10. Evidence and oracles: `fixed here` (22-case gate sweep + `drop_multi_segment_trailing_slash_regex` mutant killed).
   11. Document agrees with itself: `fixed here` (§1, §6, & §7 updated).

#### Stage-2 Round-6 F6 (Lens 1, 4, 6, 10, 11: Full authority/policy/seq/ledger snapshot coverage & complete refusal assertions)
1. **Invariant:** Refusal state snapshots must cover all mutable authority, policy, configuration, ledger, and monotonic sequence fields alongside skills/deliveries/ACLs, and every negative-path test must snapshot *after* test tampering setup and assert complete state preservation.
2. **Sibling sweep:** Added `repo_policies`, `grants`, `registered_principals`, `checkout_ids`, `signers`, `trust_generation`, `restore_epoch`, `policy_locked`, `default_threshold_config`, `consumed_project_ack_receipts`, `consumed_project_ack_ids`, `authenticated_usage_indices`, `delivery_seq`, and `receipt_seq` to `PromotionStateSnapshot`, `capture_state`, and `assert_promotion_state_unchanged`; verified `_run_tamper_cases` captures `before` *after* mutating `store.signers[signer_id]`; verified merge-target collisions (`test_variant_merge_refuses_existing_variant_or_skill_id_and_racing_proposals`), unauthorized `restore_dormant_variant`, and `test_default_threshold_config_bounds_and_apply_enforces_live_store_policy` capture before-state and call `assert_promotion_state_unchanged`; extended `test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` across all new snapshot fields.
3. **Lens table:**
   1. Crash between durable steps: `fixed here` (any silent mutation to signers, repo policies, trust generation, restore epoch, policy lock, threshold config, ack ledgers, or monotonic sequence counters is caught).
   2. Restore, rollback, migration: `holds` (`restore_epoch`, `trust_generation`, `policy_locked` verified unchanged on refusal).
   3. Old binaries/data, version fences: `not applicable` (test-oracle snapshot dataclass in `sp4_promotion_fixtures.py`).
   4. Every path to same invariant: `fixed here` (single shared `capture_state` + `assert_promotion_state_unchanged` across all negative suites).
   5. Concurrency, shutdown, cutoffs: `fixed here` (monotonic `_delivery_seq` & `_receipt_seq` mutations caught too).
   6. Authority, identity, scope: `fixed here` (`signers`, `repo_policies`, `grants`, `registered_principals`, `checkout_ids` all covered; `_run_tamper_cases` captures `before` with tampered signer already staged).
   7. Fail closed at limits/unknown: `holds` (exact equality checks fail closed on any diff).
   8. What actually left and to whom: `holds` (`evidence_acl` probes and ACL error propagation retained).
   9. World outside daemon: `not applicable` (in-memory store attributes).
   10. Evidence and oracles: `fixed here` (`test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` + `drop_authority_and_seq_snapshot_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§1, §5, & §7 match exact snapshot fields).

#### Stage-2 Round-6 F7 (Lens 10, 11: Reproducible RED, SHA-256 artifact digests, & per-mutant command/assertion receipts in §7)
1. **Invariant:** Verification and mutation receipts in §7 must record reproducible baseline/RED node IDs, immutable SHA-256 digests of the verified files and external mutation script, and exact per-mutant target filters and failure observations without leaking host paths or committing scratch scripts.
2. **Sibling sweep:** Audited §7 against `tests/support/sp4_promotion_fixtures.py`, `tests/integration/test_sp4_skill_promotion.py`, `pyproject.toml`, and external `<scratch>/run_mutations.py`; added Round-6 RED `11 failed, 130 passed in 2.70s` exact failing node IDs on `bb1fa98`, added SHA-256 digest of `run_mutations.py`, documented exact per-mutant isolation and `pytest` command template, and expanded §7 mutation receipts to all `62/62` killed mutants with observed assertion failure summaries.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (verification traceability documentation only).
   2. Restore, rollback, migration: `not applicable` (verification traceability documentation only).
   3. Old binaries/data, version fences: `not applicable` (verification traceability documentation only).
   4. Every path to same invariant: `fixed here` (Initial RED, Round-5 RED, Round-6 RED, Py 3.14 & Py 3.11 GREEN, static checks, and 62/62 mutant runs all aligned).
   5. Concurrency, shutdown, cutoffs: `not applicable` (verification traceability documentation only).
   6. Authority, identity, scope: `holds` (`0` `src/` edits; strictly 3 owned files tracked in git; `<scratch>` / `<ws>` placeholders preserve privacy).
   7. Fail closed at limits/unknown: `not applicable` (verification traceability documentation only).
   8. What actually left and to whom: `holds` (external scratch harness NOT committed to git).
   9. World outside daemon: `holds` (exact `PYTHONPATH` and interpreter targets documented cleanly).
   10. Evidence and oracles: `fixed here` (all SHA-256 digests, `150 passed`, `11 failed, 130 passed` node IDs, and `62/62` mutant receipts verified directly from tool output).
   11. Document agrees with itself: `fixed here` (§7 & §8 align 1-to-1).

#### Stage-2 Round-6 M1 (Lens 10: Distinct receipts per `delivery_id` read & unshadowed unused-receipt wrong-`task_id` assertion)
1. **Invariant:** Multiple `ok` reads on the same `delivery_id` must issue distinct `ServedReceiptRecord` IDs, and single-field negative tests (`rcpt.task_id != ev.task_id`) must test an unused receipt so replay deduplication cannot mask a binding failure.
2. **Sibling sweep:** Verified `get_artifact` (`_receipt_seq` issues fresh `rcpt-{seq}` per OK delivery read — holds), and `test_delivery_read_issues_unique_receipt_one_to_one_and_blocks_retroactive_events` (`r1` & `r1_again` assert `rcpt_1 != rcpt_pre and rcpt_1b != rcpt_1`; `u-wrong-task-unused` tests `rcpt_1b` BEFORE `rcpt_1` is consumed, then checks `u-real-1`, `u-replay-*`, and stale `rcpt_1` replay after `dlv_2`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (test oracle strengthening over existing `_receipt_seq`).
   2. Restore, rollback, migration: `holds` (receipt binding preserves `SkillRef` epoch/revision/digest).
   3. Old binaries/data, version fences: `not applicable` (fixture test coverage).
   4. Every path to same invariant: `fixed here` (fresh unused `rcpt_1b` proves wrong-`task_id` fails cleanly without `seen_receipts` masking).
   5. Concurrency, shutdown, cutoffs: `holds` (two concurrent reads on one `delivery_id` mint distinct receipts).
   6. Authority, identity, scope: `holds` (`task_id` mismatch never counts or moves `variant_activity`).
   7. Fail closed at limits/unknown: `holds` (`valid_read_ack_count == 0` when `rcpt_1b` tested with wrong `task_id`).
   8. What actually left and to whom: `not applicable` (ledger attribution test only).
   9. World outside daemon: `not applicable` (in-memory store test).
   10. Evidence and oracles: `fixed here` (`drop_receipt_binding_and_retroactive_check` killed cleanly).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-6 M2 (Lens 6, 7, 10: Enforce SK-vs-non-SK key/channel pairing on `SignerRecord`)
1. **Invariant:** Signer verification must reject mismatches between `SignerRecord.channel` (`SSH_SK`/`SSH_SK_VERIFIED` vs plain `SSH_KEY`) and the OpenSSH key algorithm prefix (`sk-*` vs `ssh-*`), aligning with `_kernel_approval.py`.
2. **Sibling sweep:** Updated `_expected_signer_key_digest` in `sp4_promotion_fixtures.py` to enforce `is_sk == (signer.channel in (ApprovalChannel.SSH_SK, ApprovalChannel.SSH_SK_VERIFIED))`, checked `verify_enrolled_signer_signature` (checks `expected_digest is None or signer.key_digest != expected_digest` — holds), and added `replace(base_rec, channel=ApprovalChannel.SSH_SK)` across all 3 operations in `test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure signature-verification helper).
   2. Restore, rollback, migration: `holds` (enrolled `SignerRecord`s enforce exact channel/key-type binding).
   3. Old binaries/data, version fences: `holds` (matches `src/superbrain/core/_kernel_approval.py:491-494`).
   4. Every path to same invariant: `fixed here` (batch, merge, and default switch all verify via `_verify_signed_approval` -> `verify_enrolled_signer_signature` -> `_expected_signer_key_digest`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (stateless cryptographic check).
   6. Authority, identity, scope: `fixed here` (plain `ssh-ed25519` signer cannot masquerade as `SSH_SK` or `SSH_SK_VERIFIED`).
   7. Fail closed at limits/unknown: `fixed here` (returns `None` -> `(UNAUTHENTICATED, "invalid_approval_signature")`).
   8. What actually left and to whom: `not applicable` (verification-only check).
   9. World outside daemon: `not applicable` (in-memory OpenSSH key check).
   10. Evidence and oracles: `fixed here` (`test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops` + `drop_signer_sk_channel_pair_check` mutant killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 updated).

#### Stage-2 Round-6 M3 (Lens 2, 4, 10, 11: Align `restore_dormant_variant` pre-restore Delivery retry lifecycle)
1. **Invariant:** When a dormant variant is restored to `ACTIVE`, pre-restore unpinned Deliveries targeting its live active head become eligible again (`ok`), whereas superseded non-head Deliveries stay `no_longer_eligible` and pinned Deliveries follow their pinned revision.
2. **Sibling sweep:** Checked Delivery `get_artifact` (enforces live `_candidate_for_group(..., include_dormant_pinned=True)`), `prepare_task`, `sweep_dormant_variants`, `restore_dormant_variant`, `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md:856` (`Stage-2 Round-5 F2` row 2 reconciled), and `test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant` (retried original `dlv_y_rev2` -> `ok` and original superseded `dlv_y_rev1` -> `no_longer_eligible` post-restore).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read-only Delivery check over committed store head & status).
   2. Restore, rollback, migration: `fixed here` (`restore_dormant_variant` re-enables pre-restore active-head `dlv_y_rev2` while superseded `dlv_y_rev1` stays refused).
   3. Old binaries/data, version fences: `holds` (checks exact `SkillRef` against live `_candidate_for_group`).
   4. Every path to same invariant: `fixed here` (`get_artifact` Delivery retry and `prepare_task` share live `_candidate_for_group(..., include_dormant_pinned=True)`).
   5. Concurrency, shutdown, cutoffs: `holds` (superseded pre-restore `dlv_y_rev1` cannot resurrect past `rev2` head).
   6. Authority, identity, scope: `holds` (pinned `repo-x` stays on `rev1`; unpinned `repo-y` tracks live active head `rev2`).
   7. Fail closed at limits/unknown: `fixed here` (superseded or still-dormant refs return `no_longer_eligible` with `served_receipt_id=None`).
   8. What actually left and to whom: `holds` (`dlv_y_rev1` returns `resources={}` and `served_receipt_id=None`).
   9. World outside daemon: `not applicable` (in-memory store delivery checks).
   10. Evidence and oracles: `fixed here` (`test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant` + `allow_superseded_delivery_retry_post_restore` & `serve_dormant_preexisting_delivery_unpinned` killed).
   11. Document agrees with itself: `fixed here` (§6, §7, `Stage-2 Round-5 F2`, and `M3` aligned cleanly).

#### Stage-2 Round-6 M4 (Lens 3, 4, 10, 11: Exact `resource_digests` key sets across all three approval builders)
1. **Invariant:** Wire approval tests must assert exact full `resource_digests` key sets—covering every top-level subject key and indexed closure key—across batch, variant merge, and default switch builders rather than only subset containment.
2. **Sibling sweep:** Replaced `.issubset(...)` with exact `==` key-set assertions in `test_approval_wire_roundtrip_across_batch_merge_and_default_switch` across batch (`manifest`, `item:0:skill_ref`, `item:0:res:*`, `item:1:skill_ref`, `item:1:res:*`), merge (`merge_proposal`, `source_a_ref`, `source_b_ref`, `merged_skill`, `merged:res:*`), and default switch (`proposal`, `candidate_ref`, `current_default_ref`, `candidate:res:*`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (wire key-set test assertion).
   2. Restore, rollback, migration: `not applicable` (wire key-set test assertion).
   3. Old binaries/data, version fences: `fixed here` (all canonical wire keys asserted explicitly across `to_dict()`/`from_dict()`).
   4. Every path to same invariant: `fixed here` (batch, merge, and default switch builders all tested with exact `==` sets).
   5. Concurrency, shutdown, cutoffs: `not applicable` (deterministic pure builder).
   6. Authority, identity, scope: `holds` (every top-level and item-prefixed resource digest binds unambiguously into `ApprovalMessage`).
   7. Fail closed at limits/unknown: `holds` (any missing or colliding digest key fails exact set equality).
   8. What actually left and to whom: `not applicable` (approval metadata key names only).
   9. World outside daemon: `not applicable` (in-memory JSON round-trip test).
   10. Evidence and oracles: `fixed here` (`collide_resource_digest_keys_with_skill_ref`, `collide_merge_and_default_resource_digest_keys`, `collide_default_switch_resource_digest_keys` killed).
   11. Document agrees with itself: `fixed here` (§6 & §7 aligned cleanly).

### Stage-2 Round-7 Fix Notes (`@codex-reviewer` `#82`: F1–F6, M1–M2)

#### Stage-2 Round-7 F1 (Lens 2, 4, 6, 10: Preserve `issued_scope`/`issued_status` on `ServedReceiptRecord` & deduplicate `read_ack_id` globally)
1. **Invariant:** Usage attribution must preserve the scope (`PROJECT` vs `OWNER`) and status/eligibility active when the read receipt was issued, never retroactively converting pre-promotion `PROJECT` or `DORMANT` pinned delivery usage into `OWNER`-default `ReadAck`s or allowing one `read_ack_id` to satisfy multiple variants.
2. **Sibling sweep:** Checked `ServedReceiptRecord` (added `issued_scope` and `issued_status` fields), `get_artifact` (records live `rec.scope` and `rec.status` on receipt minting — fixed here), `_is_verified_delivery_event` (enforces `rcpt.issued_scope is SkillScope.OWNER and rcpt.issued_status is SkillStatus.ACTIVE and rec.scope is SkillScope.OWNER` — fixed here), `record_usage` (gates `OWNER` dormancy fallback on `issued_scope is OWNER and issued_status is ACTIVE and rec.scope is OWNER` and gates `PROJECT` queue ack updates on `issued_scope is PROJECT and issued_status is ACTIVE and rec.scope is PROJECT` — fixed here), `_valid_read_ack_events` (deduplicates `served_receipt_id` and `read_ack_id` across all verified delivery events before filtering to `(owner_id, group_id, variant_id, head_ref)` — fixed here), `evaluate_default_switch` (`ignored_served_only_count` delegates to `_is_verified_delivery_event` so `PROJECT`/`DORMANT` receipts do not inflate candidate telemetry — holds), and `sweep_dormant_variants`/`restore_dormant_variant` (retain prior `variant_activity` across sweep and restore without crediting `DORMANT` pinned delivery reads — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory receipt attribution fields and pure read-ack aggregation).
   2. Restore, rollback, migration: `fixed here` (`DORMANT` pinned delivery receipts preserve `issued_status=DORMANT` across `restore_dormant_variant` and never promote or advance `variant_activity`).
   3. Old binaries/data, version fences: `holds` (every `ServedReceiptRecord` in the store is constructed by `get_artifact` with mandatory `issued_scope` and `issued_status`).
   4. Every path to same invariant: `fixed here` (`_is_verified_delivery_event`, `record_usage`, `evaluate_default_switch`, and `_valid_read_ack_events` all enforce `issued_scope`/`issued_status` and global `read_ack_id` uniqueness).
   5. Concurrency, shutdown, cutoffs: `fixed here` (delayed `record_usage` posted after `commit_batch_promotion` or `restore_dormant_variant` for an earlier `PROJECT`/`DORMANT` `ServedReceiptRecord` still stays excluded).
   6. Authority, identity, scope: `fixed here` (`SkillScope.PROJECT` receipts never cross into `SkillScope.OWNER` default evidence when the same `SkillRef` is promoted verbatim).
   7. Fail closed at limits/unknown: `holds` (non-matching scope/status or reused `read_ack_id` fails closed by returning `False`/skipping attribution).
   8. What actually left and to whom: `not applicable` (internal receipt attribution and default-switch counting only).
   9. World outside daemon: `not applicable` (in-memory fixture store and test dataset).
   10. Evidence and oracles: `fixed here` (`test_pre_promotion_project_and_dormant_receipts_never_promote_or_requalify` + `allow_pre_promotion_project_read_ack` and `allow_cross_variant_ack_id_reuse` killed).
   11. Document agrees with itself: `fixed here` (§1, §6, and §7 match the exact receipt fields and test receipts).

#### Stage-2 Round-7 F2 (Lens 4, 5, 10: Emit `ServedReceiptRecord` on every `ok` `get_artifact`, refresh dormancy at active `OWNER` delivery issuance, & isolate explicit receipts)
1. **Invariant:** Every `status="ok"` `get_artifact` load records a `ServedReceipt` tagged with `read_mode`, and qualifying `OWNER`/`ACTIVE` delivery `ServedReceipt` issuance advances `variant_activity` at server `served_at` immediately without waiting for `record_usage`, while explicit receipts never qualify delivery-only paths.
2. **Sibling sweep:** Checked `get_artifact` (mints `ServedReceiptRecord` with `read_mode="delivery"|"explicit"` and returns `served_receipt_id` on every `status="ok"` read including explicit reads of `PROJECT`, `OWNER`, and historical `DORMANT` skills; refreshes `variant_activity` and `dormancy_refreshed_receipts` on issuance strictly when `read_mode == "delivery" and rec.scope is SkillScope.OWNER and rec.status is SkillStatus.ACTIVE`; keeps refused `redacted` and `no_longer_eligible` reads at `served_receipt_id=None` — fixed here), `_verify_receipt_binding` (rejects `rcpt.read_mode != "delivery"` or `rcpt.delivery_id is None` — holds), `record_usage` (idempotency via `dormancy_refreshed_receipts` avoids duplicating or overriding issuance activity, and explicit receipts fail `_verify_receipt_binding` — holds), `_is_verified_delivery_event`/`_valid_read_ack_events`/`evaluate_default_switch` (all route through `_verify_receipt_binding` so explicit receipts cannot enter `valid_read_ack_count` or `ignored_served_only_count` — holds), and `sweep_dormant_variants` (uses `variant_activity` updated at issuance — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory receipt dict, `dormancy_refreshed_receipts` set, and `variant_activity` map).
   2. Restore, rollback, migration: `holds` (`DORMANT` historical explicit reads produce `read_mode="explicit"` receipts without refreshing `variant_activity`).
   3. Old binaries/data, version fences: `holds` (`ServedReceiptRecord.read_mode` explicitly discriminates `"delivery"` vs `"explicit"` across all receipts).
   4. Every path to same invariant: `fixed here` (`get_artifact` delivery & explicit paths, `record_usage` `PROJECT`/`OWNER` paths, `promotion_queue`, `evaluate_default_switch`, and `sweep_dormant_variants` all align on `read_mode`).
   5. Concurrency, shutdown, cutoffs: `fixed here` (day-89 active `OWNER` delivery `ServedReceipt` issuance moves `variant_activity` to day-89 immediately so day-90 sweep returns `()`, even with zero `record_usage` calls, then sweeps cleanly at day `89 + 90`).
   6. Authority, identity, scope: `holds` (explicit receipts bound with `delivery_id=None` remain blocked even if caller supplies a forged `delivery_id` inside `SkillUsageEvent`).
   7. Fail closed at limits/unknown: `fixed here` (`redacted` and `no_longer_eligible` loads never mint receipts or update dormancy; explicit receipts fail `_verify_receipt_binding`).
   8. What actually left and to whom: `holds` (`get_artifact` returns `served_receipt_id` only on `status="ok"` loads).
   9. World outside daemon: `not applicable` (in-memory store clock and receipt ledger).
   10. Evidence and oracles: `fixed here` (`test_delivery_served_receipt_refreshes_dormancy_on_issuance_and_explicit_receipt_isolation` + `drop_issuance_dormancy_refresh` and `allow_explicit_receipt_as_delivery` killed).
   11. Document agrees with itself: `fixed here` (§1, §6, and §7 aligned cleanly).

#### Stage-2 Round-7 F3 (Lens 4, 6, 11: Unify threshold-policy compatibility across `evaluate_default_switch` and `apply_default_switch`)
1. **Invariant:** Eligibility evaluation and default-switch application must share one monotonic compatibility rule so any signed proposal meeting or exceeding live store thresholds remains applicable unless live policy tightens beyond it.
2. **Sibling sweep:** Checked `_is_threshold_config_compatible(proposed, live)` (extracted static helper checking `min_read_acks >=`, `min_distinct_repos >=`, `min_distinct_tasks_single_repo >=`, and `require_non_inferior_success_rate` implication — fixed here), `evaluate_default_switch` (now calls `_is_threshold_config_compatible(eff_cfg, live_cfg)` — fixed here), `apply_default_switch` (replaced `proposal.threshold_config != self.default_threshold_config` with `not self._is_threshold_config_compatible(proposal.threshold_config, self.default_threshold_config)` — fixed here), `DefaultSwitchProposal.proposal_digest()` (canonical digest includes exact signed `threshold_config` — holds), and `sweep_dormant_variants` (accepts per-call `DormantThresholdConfig` directly with positive integer bounds — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure read-only predicate before `apply_default_switch` mutates `consumed_nonces` or `owner_defaults`).
   2. Restore, rollback, migration: `holds` (policy tightening post-signing still refuses cleanly with `REVISION_CONFLICT: threshold_policy_changed`).
   3. Old binaries/data, version fences: `holds` (`threshold_config` bounds remain enforced at construction and inside canonical approval digests).
   4. Every path to same invariant: `fixed here` (`evaluate_default_switch` and `apply_default_switch` call the exact same `_is_threshold_config_compatible` helper).
   5. Concurrency, shutdown, cutoffs: `holds` (if live policy tightens above the signed proposal before commit, `apply_default_switch` refuses without consuming state).
   6. Authority, identity, scope: `fixed here` (stricter owner-chosen threshold config `(6, 2, 4, True)` evaluates and applies against store policy `(5, 2, 3, True)` without false conflict, while weaker configs stay barred).
   7. Fail closed at limits/unknown: `holds` (`min_read_acks=7 > 6` or `require_non_inferior_success_rate=True` vs `False` fails closed with `threshold_policy_changed`).
   8. What actually left and to whom: `not applicable` (default-switch policy compatibility check only).
   9. World outside daemon: `not applicable` (in-memory store policy configuration).
   10. Evidence and oracles: `fixed here` (`test_stricter_default_threshold_config_than_store_policy_succeeds_on_evaluate_and_apply` + `reject_stricter_caller_threshold_policy` killed).
   11. Document agrees with itself: `fixed here` (§1, §6, and §7 updated).

#### Stage-2 Round-7 F4 (Lens 4, 8, 10: Explicit skill revocation across all scopes, pins, deliveries, and write paths per `§8.7:805` & `§20 case 86`)
1. **Invariant:** Explicit skill revocation—distinct from digest quarantine and lineage revocation—must redact skill bytes (`status="redacted"`, `resources={}`, `served_receipt_id=None`) and block discovery, delivery, pinning fallback, batch promotion, variant merge, and default switch for the revoked `SkillRef` across all scopes while leaving unrevoked revisions intact.
2. **Sibling sweep:** Checked `FixturePromotionStore.revoke_skill`, `revoked_skill_refs`, `_is_revoked`, `_is_quarantined_or_revoked`, `PromotionStateSnapshot`, `capture_state`, `assert_promotion_state_unchanged` (fixed here), `_candidate_for_group` (excludes revoked pinned/project/default refs; pinned revoked groups do not fall back to another revision — fixed here), `promotion_queue` / `search_knowledge` (exclude via `_is_quarantined_or_revoked` — fixed here), `get_artifact` (redacts explicit and pre-existing Delivery reads ahead of `no_longer_eligible` — fixed here), `_validate_promotion_item` (`ErrorCode.QUARANTINED`, `skill_revoked:{sid}` — fixed here), `_validate_merge_sources` / `_check_merged_output_quarantined` (block source and output refs — fixed here), `_verify_receipt_binding` / `_valid_read_ack_events` / `evaluate_default_switch` / `apply_default_switch` (exclude/refuse revoked refs — fixed here), and `read_evidence` (checks `revoked_evidence_ids` — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory revocation set and pure refusal/redaction checks ahead of writes).
   2. Restore, rollback, migration: `holds` (revocation ledger `revoked_skill_refs` is preserved in `PromotionStateSnapshot` across refusals and restores).
   3. Old binaries/data, version fences: `holds` (`revoke_skill` keys strictly on full immutable 4-tuple `SkillRef`).
   4. Every path to same invariant: `fixed here` (`get_artifact` explicit & delivery, `prepare_task`, `search_knowledge`, `promotion_queue`, `commit_batch_promotion`, `propose_variant_merge`, `approve_variant_merge`, `evaluate_default_switch`, `apply_default_switch`, and `_verify_receipt_binding` all enforce `_is_revoked`/`_is_quarantined_or_revoked`).
   5. Concurrency, shutdown, cutoffs: `holds` (pre-existing Delivery retries minted before revocation return `redacted`, beating `no_longer_eligible` when pin shifts away).
   6. Authority, identity, scope: `fixed here` (blocks `PROJECT`, `OWNER`, and pinned `SkillRef`s without leaking unaffected control skills `ctrl_owner` or falling back past a revoked pin).
   7. Fail closed at limits/unknown: `fixed here` (`status="redacted"`, `resources={}`, `served_receipt_id=None`, and `ErrorCode.QUARANTINED` on promotion/merge/default switch).
   8. What actually left and to whom: `fixed here` (zero resource bytes or served receipts leave `get_artifact` once revoked).
   9. World outside daemon: `not applicable` (in-memory fixture store and test dataset).
   10. Evidence and oracles: `fixed here` (`test_skill_revocation_redacts_across_all_scopes_pins_and_flows` + `test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` + `drop_skill_revocation_check` killed).
   11. Document agrees with itself: `fixed here` (§1, §5, §6, and §7 updated).

#### Stage-2 Round-7 F5 (Lens 4, 7, 8: Absolute POSIX paths inside Markdown emphasis `**...**`, `*...*`, `~~...~~` & angle brackets `<...>`)
1. **Invariant:** Absolute POSIX path detection in the `§8.7` `project-content` scanner must detect root-prefixed paths wrapped in supported Markdown inline formatting (`**...**`, `*...*`, `~~...~~`, `<...>`) identically across resource names, resource bodies, batch promotion, variant merge, and default switch without false-positives on clean relative paths or breaking `<private>...</private>` redaction.
2. **Sibling sweep:** Updated `_POSIX_SEG_CHARS`, `_ABS_POSIX_MULTI_RE`, and `_ABS_POSIX_ROOT_RE` in `tests/support/sp4_promotion_fixtures.py` (`*`, `<`, `>`, and `~~` boundary assertions plus `~(?!~)` inside `_POSIX_SEG_CHARS`); checked `check_project_content` (runs `PrivacyFilter` first so `<private>...</private>` continues emitting `privacy_filter_redacted` before path regexes; scans both `res.name` and UTF-8 body uniformly — holds); checked all three mutation paths (`_validate_promotion_item`, `propose_variant_merge`, `approve_variant_merge`, and `apply_default_switch` all invoke shared `check_project_content` — holds); and checked `_ABS_WIN_RE` (Windows drive-letter paths remain handled cleanly — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure stateless regex scanner invoked prior to store writes).
   2. Restore, rollback, migration: `not applicable` (stateless lexical scan of current resource closure).
   3. Old binaries/data, version fences: `holds` (existing clean relative paths `builds/cache/`, `my_dir_/file.md`, `**builds/cache/**`, `<em>fast</em>`, `v2.1`, and `1/2.5` stay accepted).
   4. Every path to same invariant: `fixed here` (resource names/bodies across batch, merge propose/approve, and default switch share one `check_project_content` implementation).
   5. Concurrency, shutdown, cutoffs: `not applicable` (deterministic pure function over input strings).
   6. Authority, identity, scope: `holds` (`project_content_rejected` blocks any promotion/merge/default exposure into shared `OWNER` scope).
   7. Fail closed at limits/unknown: `fixed here` (`**/build-cache**`, `**/builds/cache/**`, `*/2026.1*`, `*/builds/cache/*`, `~~/données~~`, `~~/builds/cache/~~`, `</build-cache>`, and `</builds/cache/>` all fail closed with `INVALID_INPUT`).
   8. What actually left and to whom: `fixed here` (`PrivacyFilter` runs before path checks so `<private>...</private>` secret redaction stays intact while formatted paths fail closed).
   9. World outside daemon: `not applicable` (in-memory string scan with zero host filesystem calls).
   10. Evidence and oracles: `fixed here` (30-case parameterized gate sweep + clean emphasis/tag controls + `drop_markdown_emphasis_angle_path_regex` killed).
   11. Document agrees with itself: `fixed here` (§1, §6, and §7 updated).

#### Stage-2 Round-7 F6 (Lens 10, 11: Self-contained RED, artifact SHA-256 digests, & complete portable mutation runner in §7)
1. **Invariant:** All TDD RED baselines, artifact SHA-256 digests, isolated behavioral mutant transforms/filters, and observed failure assertions recorded in §7 must be deterministically reproducible solely from committed repository state and the owned documentation without external scratch scripts or command placeholders.
2. **Sibling sweep:** Audited §1, §5, §6, §7, and §8 of `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md`; replaced external scratch-script references and generic filter placeholders in §7 with self-contained inline recipes; added the reproducible temp-copy `git show 0c8a330:tests/support/sp4_promotion_fixtures.py` Stage-2 Round-7 RED command (`16 failed, 137 passed in 3.75s` with all `16` exact failing node IDs), plus reproducible `git show bb1fa98:...` check (`68 failed, 85 passed in 6.81s`) alongside clearly marked historical pre-fix overlays; embedded the complete self-contained portable `sp4-4-mutation-runner` Python driver (`WS = Path.cwd()`, `Path(sys.executable)`, all `72` exact `old -> new` diff transforms and non-placeholder `-k` filters) inside §7 with its verified one-line extraction command and all `72` failure summaries; updated verified SHA-256 digests for `pyproject.toml`, `tests/support/sp4_promotion_fixtures.py`, and `tests/integration/test_sp4_skill_promotion.py`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (reproducible verification documentation only).
   2. Restore, rollback, migration: `not applicable` (reproducible verification documentation only).
   3. Old binaries/data, version fences: `not applicable` (reproducible verification documentation only).
   4. Every path to same invariant: `fixed here` (every RED baseline, GREEN Python 3.14 & 3.11 run, static check, SHA-256 digest, and `72/72` mutant recipe is documented inline cleanly).
   5. Concurrency, shutdown, cutoffs: `not applicable` (reproducible verification documentation only).
   6. Authority, identity, scope: `holds` (`0` `src/` edits; external scratch harness removed from §7; zero host paths leaked).
   7. Fail closed at limits/unknown: `not applicable` (reproducible verification documentation only).
   8. What actually left and to whom: `holds` (only the 3 owned files are tracked/committed; zero scratch scripts or host identifiers exposed).
   9. World outside daemon: `holds` (embedded runner constructs isolated `tempfile.TemporaryDirectory()` copies via `Path.cwd()` and `sys.executable`).
   10. Evidence and oracles: `fixed here` (extracted embedded runner executed against committed tests/fixtures verifying `72/72` KILLED after final edit, matching exact node counts & failure lines).
   11. Document agrees with itself: `fixed here` (§7 prose, embedded `MUTANTS` table, numbered 1–72 summaries, and §8 notes align 1-to-1).

#### Stage-2 Round-7 M1 (Lens 10: Unshadowed `has_read_ack` guard & live pre-supersession `PROJECT` head ack in queue test)
1. **Invariant:** Every boolean guard in `PROJECT` reuse-ack attribution must be tested with all preceding and subsequent predicates satisfied—including a live head ack before supersession and a non-empty `read_ack_id` when `has_read_ack=False`—so dropping any single predicate kills the test.
2. **Sibling sweep:** Strengthened `test_promotion_queue_tracks_verified_project_read_acks_via_record_usage` (`u-no-ack` now supplies `read_ack_id="ack-noop-ignored"` with `has_read_ack=False`, and `low_v1` receives a verified live-head Delivery `ReadAck` raising `reuse_read_ack_count` to `1` before `low_v2` supersedes `project_heads`, followed by verifying superseded `low_v1` post-supersession `record_usage` stays ignored at `1` — fixed here), checked `evaluate_default_switch`/`_valid_read_ack_events` (`OWNER` `has_read_ack` & `head_ref` guards already unshadowed and pinned by `count_served_only_as_read_ack` and `drop_read_ack_head_ref_check` — holds), and added dedicated mutants `drop_project_has_read_ack_check` & `drop_project_head_match_check` covering `record_usage` `PROJECT` guards independently (fixed here).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (test-assertion tightening over existing `record_usage` `PROJECT` branch).
   2. Restore, rollback, migration: `holds` (`low_v1` -> `low_v2` head transition preserves committed `low_v1` count at `1` while refusing further increments).
   3. Old binaries/data, version fences: `not applicable` (`test_sp4_skill_promotion.py` oracle tightening only).
   4. Every path to same invariant: `fixed here` (`event.has_read_ack` and `proj_head == rec.ref` guards are each unshadowed across `OWNER` and `PROJECT` flows).
   5. Concurrency, shutdown, cutoffs: `holds` (receipt minted while `low_v1` was head still fails queue increment if `record_usage` reports after `low_v2` becomes head).
   6. Authority, identity, scope: `holds` (`PROJECT` head ack updates `reuse_read_ack_count` without affecting `OWNER` default metrics).
   7. Fail closed at limits/unknown: `holds` (`has_read_ack=False` with `"ack-noop-ignored"` leaves count untouched at `0`).
   8. What actually left and to whom: `not applicable` (in-memory reuse counter oracle only).
   9. World outside daemon: `not applicable` (in-memory store test).
   10. Evidence and oracles: `fixed here` (`drop_project_has_read_ack_check` and `drop_project_head_match_check` mutants both killed cleanly).
   11. Document agrees with itself: `fixed here` (§6, §7, and §8 match cleanly).

#### Stage-2 Round-7 M2 (Lens 6, 8, 10: Multi-skill Delivery `(A, B)` single-ref retrieval, reversed order, omitted ref, & unnominated ref `C` per `§20 case 99`)
1. **Invariant:** Multi-skill Deliveries must bind `get_artifact` authorization, resource return, and `ServedReceiptRecord` minting strictly to the single requested `skill_ref` inside the Delivery's nominated tuple—independent of nomination order—while failing closed when `skill_ref` is omitted or outside the Delivery.
2. **Sibling sweep:** Checked `get_artifact` (`if skill_ref is None: raise BrainError(ErrorCode.INVALID_INPUT, "missing_skill_ref")` checked explicitly ahead of `self.skills.get(skill_ref)` while `skill_ref not in nominated -> NOT_FOUND` — fixed here), `create_delivery` (accepts multi-ref sequences `(A, B)` / `(B, A)` — holds), `prepare_task` (emits multiple group candidates consumed by `create_delivery` — holds), and extended `test_delivery_no_longer_eligible_after_pin_change_and_explicit_read` to verify multi-skill Delivery `(A, B)` requesting `B` explicitly, reversed `(B, A)` requesting `A`, omitted `skill_ref=None` -> `INVALID_INPUT: missing_skill_ref`, and unnominated third ref `C` -> `NOT_FOUND`, asserting exact `ServedReceiptRecord.skill_ref` binding and exact returned resources (fixed here).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read-only Delivery validation before minting a single `ServedReceiptRecord`).
   2. Restore, rollback, migration: `holds` (multi-skill binding keys on immutable 4-tuple `SkillRef`).
   3. Old binaries/data, version fences: `holds` (`skill_ref: SkillRef | None = None` rejects `None` explicitly with `INVALID_INPUT`).
   4. Every path to same invariant: `fixed here` (multi-skill forward `(A, B)`, reversed `(B, A)`, omitted `None`, and foreign `C` paths all exercised).
   5. Concurrency, shutdown, cutoffs: `holds` (two receipts minted cleanly per requested ref without cross-binding across `A` and `B`).
   6. Authority, identity, scope: `fixed here` (possession of a valid multi-skill `delivery_id` grants access strictly to its nominated refs and never third skill `C`).
   7. Fail closed at limits/unknown: `fixed here` (`skill_ref=None` fails closed with `(INVALID_INPUT, "missing_skill_ref")`; unnominated `C` fails closed with `NOT_FOUND`).
   8. What actually left and to whom: `fixed here` (`get_artifact` returns strictly `B`'s resources on `(A, B)` when requesting `B`, never `A`'s resources).
   9. World outside daemon: `not applicable` (in-memory store delivery read check).
   10. Evidence and oracles: `fixed here` (`test_delivery_no_longer_eligible_after_pin_change_and_explicit_read` + `drop_missing_skill_ref_check` mutant killed cleanly).
   11. Document agrees with itself: `fixed here` (§6, §7, and §8 updated).

### Stage-2 Round-8 Fix Notes (`@codex-reviewer` `#111`: F1–F5, M1)

#### Stage-2 Round-8 F1 (Lens 2, 4, 6: Freeze `OWNER` ReadAck admission at `record_usage` time & retain already-admitted `read_ack_id`s across revoke/quarantine/dormancy)
1. **Invariant:** Acknowledgment eligibility and attribution must be fixed when `record_usage` authenticates/records usage; later dormancy restore or revocation may exclude already-admitted evidence from that variant's live count, but must never retroactively admit a `DORMANT`-time usage event or transfer a duplicate `read_ack_id` to another variant.
2. **Sibling sweep:** Added `admitted_owner_delivery_indices` to `FixturePromotionStore`, `PromotionStateSnapshot`, `capture_state`, and `assert_promotion_state_unchanged` (fixed here); recorded admission inside `record_usage` strictly when `_verify_receipt_binding` passes AND `rcpt.issued_scope is SkillScope.OWNER and rcpt.issued_status is SkillStatus.ACTIVE and rec.scope is SkillScope.OWNER` (so `DORMANT`-time, `PROJECT`-time, or quarantined/revoked `record_usage` events never enter `admitted_owner_delivery_indices` — fixed here); updated `_valid_read_ack_events` and `evaluate_default_switch` (`ignored_served_only`) to consume `admitted_owner_delivery_indices` rather than re-checking live `rec.status` / `_is_quarantined_or_revoked` inside the `seen_receipts`/`seen_acks` deduplication pass, while keeping `_valid_read_ack_events`'s top live gate (`OWNER`/`ACTIVE`/not quarantined or revoked) intact (fixed here); checked `record_usage` `PROJECT` branch (already commits `consumed_project_ack_*` & `reuse_read_ack_count` synchronously on `record_usage` — holds); and added `test_dormant_time_usage_stays_unadmitted_and_revoked_ack_id_stays_blocked` + snapshot check in `test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory admission set alongside existing `usage_events` ledger).
   2. Restore, rollback, migration: `fixed here` (`OWNER`/`ACTIVE` receipt whose `record_usage` arrives while `DORMANT` never counts after `restore_dormant_variant` for `valid_read_ack_count` or `ignored_served_only_count`).
   3. Old binaries/data, version fences: `holds` (monotonic append-only `usage_events` indices map 1-to-1 to `admitted_owner_delivery_indices`).
   4. Every path to same invariant: `fixed here` (removed lazy `_is_verified_delivery_event`; both `_valid_read_ack_events` and `evaluate_default_switch` use `admitted_owner_delivery_indices`).
   5. Concurrency, shutdown, cutoffs: `holds` (late `record_usage` arriving after sweep or revocation cannot retroactively self-admit on restore).
   6. Authority, identity, scope: `fixed here` (revoking, quarantining, or sweeping variant A `DORMANT` cannot surrender its already-admitted `read_ack_id` to variant B).
   7. Fail closed at limits/unknown: `holds` (unadmitted indices fail closed by remaining absent from `admitted_owner_delivery_indices`).
   8. What actually left and to whom: `not applicable` (internal default-switch attribution and deduplication ledger only).
   9. World outside daemon: `not applicable` (in-memory store and fixture tests).
   10. Evidence and oracles: `fixed here` (`test_dormant_time_usage_stays_unadmitted_and_revoked_ack_id_stays_blocked` + `allow_dormant_time_usage_after_restore` & `drop_revoked_ack_id_retention` killed).
   11. Document agrees with itself: `fixed here` (§1, §5, §6, and §7 updated).

#### Stage-2 Round-8 F2 (Lens 2, 4, 8, 10: Enforce revocation by `rec.ref.digest` across revisions/epochs/`skill_id`s & test unpinned `OWNER` default directly)
1. **Invariant:** Explicit skill revocation must apply by digest (`rec.ref.digest`) across every scope, pinned revision, and same-digest revision/epoch (`§8.7:805`), and tests must prove unpinned `OWNER` default nomination refusal directly without first shifting the repo pin onto an alternative.
2. **Sibling sweep:** Added `revoked_skill_digests` alongside `revoked_skill_refs` to `FixturePromotionStore`, `revoke_skill`, `PromotionStateSnapshot`, `capture_state`, and `assert_promotion_state_unchanged` (fixed here); updated `_is_revoked` (`rec.ref in self.revoked_skill_refs or rec.ref.digest in self.revoked_skill_digests`) and `_check_merged_output_quarantined` (including `candidate_ref.digest` and `merged_ref_digest in self.revoked_skill_digests` — fixed here); checked all `_is_revoked` / `_is_quarantined_or_revoked` callers (`_candidate_for_group`, `promotion_queue`, `search_knowledge`, `get_artifact`, `_validate_promotion_item`, `_validate_merge_sources`, `_verify_receipt_binding`, `_valid_read_ack_events`, `evaluate_default_switch`, `apply_default_switch`, and `restore_dormant_variant` — holds); and updated `test_skill_revocation_redacts_across_all_scopes_pins_and_flows` to keep `repo-y` unpinned on `grp-beta` directly while testing stale-pin precedence on separate `repo-z-pin` and verifying same-digest siblings across `revision`, `revision_epoch`, and `skill_id`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory revocation ref and digest sets).
   2. Restore, rollback, migration: `fixed here` (`revoked_skill_digests` persists across same-digest epoch `1 -> 2` revisions and snapshots).
   3. Old binaries/data, version fences: `holds` (`require_sha256_digest` validates every revoked digest added to `revoked_skill_digests`).
   4. Every path to same invariant: `fixed here` (`_is_revoked` and `_check_merged_output_quarantined` block by `rec.ref.digest` across read, discovery, queue, batch, merge, default switch, and restore).
   5. Concurrency, shutdown, cutoffs: `holds` (pre-existing Deliveries on same-digest siblings return `redacted` on retry).
   6. Authority, identity, scope: `fixed here` (blocks `PROJECT`, pinned `OWNER`, unpinned `OWNER` default `repo-y` directly, and distinct `skill_id`/`revision`/`epoch` clones sharing the digest without affecting unrelated clean skills).
   7. Fail closed at limits/unknown: `fixed here` (returns `status="redacted"`, `resources={}`, `served_receipt_id=None`, `prepare_task == []`, and `ErrorCode.QUARANTINED` on all mutation flows).
   8. What actually left and to whom: `fixed here` (zero resource bytes or served receipts leave any same-digest sibling once revoked).
   9. World outside daemon: `not applicable` (in-memory fixture store and test dataset).
   10. Evidence and oracles: `fixed here` (`test_skill_revocation_redacts_across_all_scopes_pins_and_flows` + `drop_revoked_skill_digest_check` killed).
   11. Document agrees with itself: `fixed here` (§1, §5, §6, and §7 updated).

#### Stage-2 Round-8 F3 (Lens 4, 7, 8: Fail closed in `restore_dormant_variant` on revoked, quarantined, or restricted-lineage skills & sweep byte/lifecycle entry points)
1. **Invariant:** Every lifecycle or read path returning skill resources or restoring active availability must enforce current revocation and quarantine checks before mutating status or returning `SkillVersionRecord.resources`.
2. **Sibling sweep:** Updated `restore_dormant_variant` in `sp4_promotion_fixtures.py` to check `self._is_quarantined_or_revoked(rec) or self._has_restricted_lineage(rec)` across all `_variant_owner_records(owner_id, group_id, variant_id)` *before* flipping `status` or touching `variant_activity` (raising `ErrorCode.QUARANTINED`, `skill_revoked_or_quarantined` — fixed here); swept all sibling resource/candidate/lifecycle methods (`get_artifact`, `prepare_task`, `create_delivery`, `search_knowledge`, `promotion_queue`, `commit_batch_promotion`, `propose_variant_merge`, `approve_variant_merge`, `evaluate_default_switch`, `apply_default_switch`, and `_verify_receipt_binding` — all already gate on `_is_quarantined_or_revoked`, holds); and added `test_restore_dormant_variant_refuses_revoked_quarantined_or_restricted_lineage`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory validation loop precedes status and `variant_activity` mutations).
   2. Restore, rollback, migration: `fixed here` (`restore_dormant_variant` refuses cleanly on revoked head, revoked older revision `v1`, quarantined resource/skill digest, and revoked lineage evidence while preserving `status=DORMANT`).
   3. Old binaries/data, version fences: `holds` (checks every historical revision in `_variant_owner_records` too, not only `head_ref`).
   4. Every path to same invariant: `fixed here` (`restore_dormant_variant` closed the single lifecycle gap found across all store read/lifecycle entry points).
   5. Concurrency, shutdown, cutoffs: `holds` (pre-restore `DORMANT` state stays intact on refusal via `assert_promotion_state_unchanged`).
   6. Authority, identity, scope: `holds` (`_require_operator` and `QUARANTINED` gates enforce both operator identity and content safety).
   7. Fail closed at limits/unknown: `fixed here` (raises `ErrorCode.QUARANTINED` before modifying any revision or returning `SkillVersionRecord`).
   8. What actually left and to whom: `fixed here` (zero `SkillVersionRecord.resources` returned on revoked, quarantined, or restricted-lineage restore attempts).
   9. World outside daemon: `not applicable` (in-memory store and test fixtures).
   10. Evidence and oracles: `fixed here` (`test_restore_dormant_variant_refuses_revoked_quarantined_or_restricted_lineage` + `drop_restore_dormant_quarantine_check` killed).
   11. Document agrees with itself: `fixed here` (§1, §6, and §7 updated).

#### Stage-2 Round-8 F4 (Lens 4, 7, 8: Paired Markdown/HTML wrapper detection in POSIX path scanner while allowing relative globs & `/~~...` paths)
1. **Invariant:** The `§8.7` `project-content` scanner must recognize Markdown formatting delimiters in paired context while preserving valid POSIX tilde characters and allowing clean relative globs.
2. **Sibling sweep:** Updated `_POSIX_SEG_CHARS` (`[\w\u0300-\u036f\u1dc0-\u1dff.%~+-]+`, preserving tilde segments like `/~~cache/file.md`), removed `*`/`<`/`>` from bare `_ABS_POSIX_MULTI_RE`/`_ABS_POSIX_ROOT_RE` delimiters so clean relative globs (`docs/**/file.md`, `assets/*/logo.png`) pass cleanly, and updated `_has_abs_posix_path` with paired delimiter patterns `_PAIRED_INLINE_SPAN_RES` (`**...**`, `*...*`, `~~...~~` with adjacent-delimiter guards), `_ANGLE_SPAN_RE` (`<...>` with closing-tag exemption preserving `<private>...</private>`), and `_HTML_ELEMENT_TEXT_RE` (`<em>/builds/cache/</em>` — fixed here); checked all mutation paths (`commit_batch_promotion`, `propose_variant_merge`, `approve_variant_merge`, `apply_default_switch` all invoke shared `check_project_content` — holds); and extended negative and clean-relative tests across batch promotion, variant merge propose/approve, and `apply_default_switch`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure stateless lexical scanner invoked prior to store writes).
   2. Restore, rollback, migration: `not applicable` (stateless lexical inspection of current resource closure).
   3. Old binaries/data, version fences: `holds` (existing clean relative paths `builds/cache/`, `my_dir_/file.md`, `notes/données/`, `v2.1`, and `1/2.5` stay accepted).
   4. Every path to same invariant: `fixed here` (resource names/bodies across batch, merge propose/approve, and default switch run through `check_project_content` -> `_scan_text_for_paths_and_idents` -> `_has_abs_posix_path`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (deterministic pure string scan with bounded `_depth < 3`).
   6. Authority, identity, scope: `holds` (`project_content_rejected` prevents private path leakage into shared `OWNER` scope).
   7. Fail closed at limits/unknown: `fixed here` (`/~~cache/file.md`, `~~/~~cache/file.md~~`, `<em>/builds/cache/</em>`, `**label: /build-cache**`, `**/builds/cache/**`, `*/2026.1*`, `</builds/cache/>` fail closed with `INVALID_INPUT`, while `docs/**/file.md`, `assets/*/logo.png`, `*italic/rel/path*`, and `<rel/path>` pass across batch, merge, and default switch).
   8. What actually left and to whom: `fixed here` (`PrivacyFilter` continues emitting `privacy_filter_redacted` for `<private>...</private>` alongside formatted-path rejection).
   9. World outside daemon: `not applicable` (in-memory string scan with zero filesystem I/O).
   10. Evidence and oracles: `fixed here` (34-case parameterized gate + expanded `test_project_content_gate_allows_clean_relative_paths` & `test_approve_merge_and_default_switch_block_numeric_and_backtick_paths` + `drop_markdown_emphasis_angle_path_regex`, `drop_tilde_from_posix_seg_chars`, `reject_clean_relative_glob_via_star_lookbehind` killed).
   11. Document agrees with itself: `fixed here` (§1, §6, and §7 updated).

#### Stage-2 Round-8 F5 (Lens 10, 11: Strict `rc == 1` + per-mutant `EXPECTED_FAILURES` checks, Mutant #58 alignment, & reproducible Round-6 `git show` command)
1. **Invariant:** Verification receipts must reconstruct the stated revision/overlay and verify that the expected behavioral test failure/assertion occurred rather than a collection/setup error or mismatched failure reason.
2. **Sibling sweep:** Audited §7 against every mutant in `MUTANTS` and every historical RED entry; replaced un-reproducible 11-fail Round-6 claim with the exact reproducible `git show bb1fa98:...` + `git show 0c8a330:...` command (`55 failed, 86 passed in 9.34s`, explaining the helper alignment history cleanly alongside reproducible Round-7 `0c8a330+8631f5c` `16 failed, 137 passed` and Round-8 `8631f5c+HEAD` `8 failed, 151 passed`); fixed Mutant #58 (`drop_apply_live_threshold_policy_check`) documented output to exact observed `'threshold_no_longer_met:threshold_below_store_policy'` (and aligned #59/#60/#63/#64/#69 + added #73–#79); and upgraded `sp4-4-mutation-runner` to require `proc.returncode == 1`, `" failed" in proc.stdout`, AND every substring in `EXPECTED_FAILURES[name]` across all 79 mutants.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (verification harness and §7 documentation only).
   2. Restore, rollback, migration: `not applicable` (verification harness and §7 documentation only).
   3. Old binaries/data, version fences: `fixed here` (every historical RED entry cites an exact `git show <fix_sha>:<path>` + `<test_sha>:<path>` pair where fixture+test history diverges).
   4. Every path to same invariant: `fixed here` (all `79/79` mutants verify both `rc == 1` and exact expected assertion substrings).
   5. Concurrency, shutdown, cutoffs: `not applicable` (sequential temp-copy verification documentation).
   6. Authority, identity, scope: `holds` (`0` `src/` edits, strictly 3 owned files, zero host paths or placeholders).
   7. Fail closed at limits/unknown: `fixed here` (collection errors `rc=2`, 0-test selection `rc=5`, or wrong failure assertions fail the mutation runner with `INVALID_KILL`).
   8. What actually left and to whom: `holds` (self-contained runner embedded inline without committing scratch files).
   9. World outside daemon: `holds` (isolated `tempfile.TemporaryDirectory()` copies via `Path.cwd()` and `sys.executable`).
   10. Evidence and oracles: `fixed here` (re-ran §7 extracted 79-mutant runner end-to-end verifying `79/79` strict `KILLED` and `R8_RED` `8 failed, 151 passed in 1.75s`).
   11. Document agrees with itself: `fixed here` (§7 `MUTANTS`, `EXPECTED_FAILURES`, Mutant #58 summary, Round-6/7/8 RED commands, and §8 align 1-to-1).

#### Stage-2 Round-8 M1 (Lens 6, 8, 10: Reversed-order multi-skill Delivery receipt binding assertions)
1. **Invariant:** Each returned `ServedReceipt` on a multi-skill Delivery must bind to the exact requested `skill_ref` and `delivery_id` regardless of nomination order.
2. **Sibling sweep:** Extended `test_delivery_no_longer_eligible_after_pin_change_and_explicit_read` to assert `rev_b.served_receipt_id` -> `(dlv_multi_rev, refs.beta_v1.ref, "delivery")`, `rev_a.served_receipt_id` -> `(dlv_multi_rev, refs.alpha_v2.ref, "delivery")`, and 3 distinct receipt IDs across forward & reversed reads (`len({multi_b.served_receipt_id, rev_b.served_receipt_id, rev_a.served_receipt_id}) == 3` — fixed here); checked `get_artifact` (records `skill_ref=skill_ref` directly after checking `skill_ref in nominated` — holds); and added mutant `bind_multi_delivery_receipt_to_first_ref` (`MUTANTS[78]`) killed on `'skill-alpha' != 'skill-beta'`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (test assertion over read-only multi-skill receipt binding).
   2. Restore, rollback, migration: `holds` (binds immutable 4-tuple `skill_ref` on `ServedReceiptRecord`).
   3. Old binaries/data, version fences: `not applicable` (test oracle strengthening in `test_sp4_skill_promotion.py`).
   4. Every path to same invariant: `fixed here` (both forward `(A, B)` requesting `B` and reversed `(B, A)` requesting `B` & `A` now verify exact `ServedReceiptRecord` bindings).
   5. Concurrency, shutdown, cutoffs: `holds` (distinct receipts issued per load without crosstalk).
   6. Authority, identity, scope: `fixed here` (neither nomination slot 0 nor slot 1 can swap receipt attribution).
   7. Fail closed at limits/unknown: `holds` (omitted `skill_ref=None` -> `INVALID_INPUT`; unnominated ref `C` -> `NOT_FOUND`).
   8. What actually left and to whom: `fixed here` (returned `resources` AND `ServedReceiptRecord.skill_ref` match strictly the requested skill ref).
   9. World outside daemon: `not applicable` (in-memory store delivery assertions).
   10. Evidence and oracles: `fixed here` (`test_delivery_no_longer_eligible_after_pin_change_and_explicit_read` + `bind_multi_delivery_receipt_to_first_ref` killed).
   11. Document agrees with itself: `fixed here` (§6, §7, and §8 updated).

### Stage-2 Round-9 Fix Notes (`@codex-reviewer` `#119`: F1–F5, M1)

#### Stage-2 Round-9 F1 (Lens 2, 4, 6: Deduplicate `record_usage` by authenticated `event_id` across `OWNER` and `PROJECT` ledgers)
1. **Invariant:** The first authenticated recording fixes a usage event's eligibility and attribution across retries, so an exact replay after state transition or admission never alters `OWNER` admission or `PROJECT` reuse ledgers.
2. **Sibling sweep:** Added `recorded_usage_event_ids: set[str]` to `FixturePromotionStore`, `PromotionStateSnapshot`, `capture_state`, and `assert_promotion_state_unchanged` (fixed here); updated `record_usage` to leave non-MCP/unauthenticated events from locking `event_id` (`usage_events.append(event)` and return cleanly), and on authenticated calls (`principal` valid) short-circuit whenever `event.event_id in self.recorded_usage_event_ids` before appending, locking `event.event_id` before evaluating `_verify_receipt_binding`, `admitted_owner_delivery_indices`, `dormancy_refreshed_receipts`, `variant_activity`, `consumed_project_ack_*`, and `reuse_read_ack_count` (fixed here); checked `_valid_read_ack_events` and `evaluate_default_switch` (`admitted_owner_delivery_indices` consumes only indices admitted on first recording — holds); and extended `test_dormant_time_usage_stays_unadmitted_and_revoked_ack_id_stays_blocked`, `test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors`, plus added `test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project` covering both `OWNER` and `PROJECT` exact/altered retries.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory event-id deduplication set paired with `usage_events` ledger).
   2. Restore, rollback, migration: `fixed here` (replaying a previously rejected `DORMANT`-time `OWNER` or superseded `PROJECT` usage event after restore/head-change is a strict no-op).
   3. Old binaries/data, version fences: `holds` (`SkillUsageEvent.event_id` is required on every usage event dataclass instance).
   4. Every path to same invariant: `fixed here` (single `record_usage` gate protects both `OWNER` admission/dormancy and `PROJECT` ack/reuse ledgers).
   5. Concurrency, shutdown, cutoffs: `holds` (duplicate retries cannot race past the single `recorded_usage_event_ids` check).
   6. Authority, identity, scope: `fixed here` (unauthenticated/spoofed calls return before recording `event_id`, preventing unauthenticated callers from locking out legitimate retries).
   7. Fail closed at limits/unknown: `fixed here` (locked rejected `event_id` remains excluded across `admitted_owner_delivery_indices`, `dormancy_refreshed_receipts`, and `consumed_project_ack_*`).
   8. What actually left and to whom: `not applicable` (internal usage ingestion and deduplication state only; no artifact egress).
   9. World outside daemon: `not applicable` (in-memory fixture store with zero external daemon state).
   10. Evidence and oracles: `fixed here` (`test_dormant_time_usage_stays_unadmitted_and_revoked_ack_id_stays_blocked`, `test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project`, and `drop_event_id_dedup_on_usage` mutant killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7, and §8 updated).

#### Stage-2 Round-9 F2 (Lens 4, 7, 8: Enforce `_has_restricted_lineage` uniformly across reads, deliveries, discovery, queue, and defaults)
1. **Invariant:** Every byte-returning and skill-nomination path must enforce current lineage restriction (`_has_restricted_lineage`) on the revision uniformly alongside revocation and quarantine checks (`§14.2`).
2. **Sibling sweep:** Extracted shared `FixturePromotionStore._is_blocked(self, rec)` combining `self._is_quarantined_or_revoked(rec) or self._has_restricted_lineage(rec)` (fixed here); updated `promotion_queue`, `_candidate_for_group` (pinned, project, and owner default branches), `search_knowledge`, `get_artifact` (delivery and explicit read branches), `_verify_receipt_binding`, `_valid_read_ack_events`, `evaluate_default_switch` (`"candidate_quarantined_or_restricted"`), and `restore_dormant_variant` to gate via `_is_blocked` (fixed here); checked `_validate_promotion_item` (`_is_quarantined_or_revoked` + separate `_has_restricted_lineage` error `lineage_restricted:{sid}` — holds), `_validate_merge_sources` (already checks both — holds), and `apply_default_switch` (already checks both — holds); and added `test_restricted_lineage_blocks_reads_deliveries_search_and_queue` covering `PROJECT`, pinned `DORMANT` `OWNER`, unpinned `ACTIVE` `OWNER`, quarantined-digest lineage, pre-existing delivery retries, and late usage rejection.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read-time and nomination-time lineage gates do not persist partial writes).
   2. Restore, rollback, migration: `fixed here` (pinned `DORMANT` revisions with restricted lineage redact on explicit/delivery reads and drop from `prepare_task` without fallback).
   3. Old binaries/data, version fences: `holds` (`_has_restricted_lineage` inspects `LineageRef` source digest quarantine, `revoked_evidence_ids`, missing evidence records, and repo policy ownership).
   4. Every path to same invariant: `fixed here` (unified `_is_blocked` closes `get_artifact`, `prepare_task`, `search_knowledge`, `promotion_queue`, `_verify_receipt_binding`, `_valid_read_ack_events`, `evaluate_default_switch`, and `restore_dormant_variant`).
   5. Concurrency, shutdown, cutoffs: `holds` (pre-restriction `delivery_id` retries redact immediately once evidence is revoked or source digest is quarantined).
   6. Authority, identity, scope: `fixed here` (redacts across `PROJECT`, pinned `OWNER`, and default `OWNER` scopes consistently).
   7. Fail closed at limits/unknown: `fixed here` (`status="redacted"`, `resources={}`, `served_receipt_id=None`, `prepare_task == []`, excluded from search/queue, and `candidate_quarantined_or_restricted`).
   8. What actually left and to whom: `fixed here` (zero resource bytes or `ServedReceipt`s leave any restricted-lineage skill revision).
   9. World outside daemon: `not applicable` (in-memory store and fixture tests only).
   10. Evidence and oracles: `fixed here` (`test_restricted_lineage_blocks_reads_deliveries_search_and_queue` + `drop_restricted_lineage_on_get_artifact` mutant killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7, and §8 updated).

#### Stage-2 Round-9 F3 (Lens 2, 4: Validate only `DORMANT` rows in `restore_dormant_variant` and isolate `REJECTED` historical siblings)
1. **Invariant:** Dormancy restore must validate every revision it will reactivate (`DORMANT` rows) while leaving historical `REJECTED` revisions outside both validation and state transitions.
2. **Sibling sweep:** Updated `restore_dormant_variant` in `sp4_promotion_fixtures.py` to filter `dormant_records = [rec for rec in records if rec.status is SkillStatus.DORMANT]`, validating `_is_blocked(rec)` strictly across `dormant_records` before activating `dormant_records` (fixed here); checked `sweep_dormant_variants` (already sweeps only `rec.status is SkillStatus.ACTIVE` — holds) and `_candidate_for_group` / `search_knowledge` (`_is_visible_in_repo` already excludes `REJECTED` — holds); and extended `test_restore_dormant_variant_refuses_revoked_quarantined_or_restricted_lineage` to retain all older-`DORMANT` refusal checks while adding positive clean restore tests alongside quarantined/revoked AND restricted-lineage `REJECTED` historical siblings.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory validation precedes all `self.skills` and `variant_activity` mutations).
   2. Restore, rollback, migration: `fixed here` (clean `DORMANT` head restores cleanly even when an older `REJECTED` sibling has quarantined digest, revoked ref, or restricted lineage, and the `REJECTED` row stays `REJECTED`).
   3. Old binaries/data, version fences: `holds` (historical `REJECTED` revisions remain immutable audit history outside active/dormant lifecycle).
   4. Every path to same invariant: `fixed here` (`sweep_dormant_variants` transitions `ACTIVE -> DORMANT`; `restore_dormant_variant` validates and transitions `DORMANT -> ACTIVE` symmetrically).
   5. Concurrency, shutdown, cutoffs: `holds` (any blocked `DORMANT` revision refuses atomically before mutating `skills` or `variant_activity`).
   6. Authority, identity, scope: `holds` (`_require_operator` and `_is_blocked` continue blocking revoked/quarantined/restricted `DORMANT` heads or older `DORMANT` siblings).
   7. Fail closed at limits/unknown: `holds` (missing `head_ref` raises `NOT_FOUND`; non-`DORMANT` head raises `REVISION_CONFLICT`; any blocked `DORMANT` sibling raises `ErrorCode.QUARANTINED`).
   8. What actually left and to whom: `not applicable` (restore returns only the validated `DORMANT -> ACTIVE` head; `REJECTED` rows never become deliverable).
   9. World outside daemon: `not applicable` (in-memory fixture store).
   10. Evidence and oracles: `fixed here` (`test_restore_dormant_variant_refuses_revoked_quarantined_or_restricted_lineage` + `validate_rejected_revision_on_restore` mutant killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7, and §8 updated).

#### Stage-2 Round-9 F4 (Lens 4, 7, 8: Balanced non-crossing inline delimiter patterns & combined wrappers in POSIX path scanner)
1. **Invariant:** Inline Markdown delimiter matching must distinguish absolute paths from clean relative globs even adjacent to formatted prose and detect combined emphasis wrappers uniformly without bypassing `project-content` gates.
2. **Sibling sweep:** Added `_paired_inline_pattern(token, not_adj, pre_chars, post_chars)` in `sp4_promotion_fixtures.py` preventing any delimiter span from crossing another `inner_opener` of the same marker (`Check **/file.md and **the runbook** first`, `Check */file.md and *the runbook* first`, `Check ~~/file.md and ~~the runbook~~ first`, `Check _/file.md and _the runbook_ first`, `Check ***/file.md and ***the runbook*** first`), expanded `_PAIRED_INLINE_SPAN_RES` to cover `***...***`, `**...**`, `*...*`, `__...__`, `_..._`, and `~~...~~` while removing `_` from star `pre_chars`/`post_chars` so `_..._` wrappers handle `_**/...**_` and identifier underscores (`my_dir_/file.md`) stay untouched (fixed here); checked all entry points (`commit_batch_promotion`, `propose_variant_merge`, `approve_variant_merge`, and `apply_default_switch` all invoke shared `check_project_content` -> `_scan_text_for_paths_and_idents` -> `_has_abs_posix_path` — holds); and updated batch (`38` parameterized cases), `propose_variant_merge`, isolated `approve_variant_merge`, isolated `apply_default_switch`, and `test_project_content_gate_allows_clean_relative_paths` tests.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure stateless lexical scan run prior to store mutations).
   2. Restore, rollback, migration: `not applicable` (stateless string scanner over current resource closure).
   3. Old binaries/data, version fences: `holds` (existing clean relative paths, globs, `my_dir_/file.md`, `<rel/path>`, versions, and ratios remain allowed).
   4. Every path to same invariant: `fixed here` (all four promotion/merge/default-switch gates route through `_has_abs_posix_path` with balanced `_paired_inline_pattern` rules).
   5. Concurrency, shutdown, cutoffs: `not applicable` (bounded pure string match with `_depth < 3` recursion cap).
   6. Authority, identity, scope: `holds` (blocks wrapped POSIX paths across all resource names/bodies before promoting into `OWNER` scope).
   7. Fail closed at limits/unknown: `fixed here` (`***/builds/cache/***`, `_**/builds/cache/**_`, `**_/builds/cache/_**`, `__/builds/cache/__` all fail closed with `INVALID_INPUT: project_content_rejected:*:absolute_path`).
   8. What actually left and to whom: `fixed here` (`PrivacyFilter` continues redacting `<private>...</private>` first while combined-wrapper path leaks fail closed across batch, merge, and default switch).
   9. World outside daemon: `not applicable` (in-memory string scan with no filesystem I/O).
   10. Evidence and oracles: `fixed here` (`test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `test_project_content_gate_allows_clean_relative_paths`, `test_approve_merge_and_default_switch_block_numeric_and_backtick_paths` + `drop_combined_bold_italic_underscore_regex` & `allow_paired_star_cross_prose_glob` killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7, and §8 updated).

#### Stage-2 Round-9 F5 (Lens 7, 10, 11: Upgrade mutation runner to strict JUnit XML call-phase failure parsing)
1. **Invariant:** Every recorded mutation kill must verify from parsed structured failure output that the target test node failed in its `call` phase with the expected assertion or exception rather than an unrelated error or generic `stdout` substring.
2. **Sibling sweep:** Upgraded both external scratch verification harness and §7 embedded `sp4-4-mutation-runner` in `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md` to invoke pytest with `-vv --tb=short --junitxml=<xml_path>` and parse XML via `_verify_call_failures`: rejects missing XML, any `<error>` elements (setup/teardown/collection errors), any failing `<testcase>` count mismatch (`expected_count`), any failing node outside `test_filter` (`node == test_filter or node.startswith(f"{test_filter}[")`), missing `FAILED tests/integration/test_sp4_skill_promotion.py::{node}` stdout lines, and any missing `expected_tokens` within parsed `<failure>` (`node`/`type`/`message`/`text`) payloads; hardened all `84` `EXPECTED_FAILURES` tuples (`leak_repo_x_evidence_after_promotion`, `allow_explicit_receipt_as_delivery`, `shift_repo_pin_on_default_change`, and all `"1 failed"` / bare `"AssertionError"` entries replaced with exact call counts and call-phase assertion tokens — fixed here); and verified extracted `sp4-4-mutation-runner` achieves `84/84 KILLED`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (test verification harness and §7 documentation runner only).
   2. Restore, rollback, migration: `not applicable` (verification harness running isolated temp copies only).
   3. Old binaries/data, version fences: `fixed here` (documented historical Round-6/7/8/9 RED commands and exact `28feb7a` Round-9 baseline).
   4. Every path to same invariant: `fixed here` (all `84/84` mutants pass strictly through `_verify_call_failures` parsing JUnit XML `<failure>` sections).
   5. Concurrency, shutdown, cutoffs: `not applicable` (sequential isolated temp-copy pytest invocations per mutant).
   6. Authority, identity, scope: `holds` (zero `src/` edits, zero host-specific paths inside committed §7 runner using `Path.cwd()` and `sys.executable`).
   7. Fail closed at limits/unknown: `fixed here` (any XML `<error>`, wrong failure count, wrong failing node ID, or assertion outside `<failure>` fails with `INVALID_KILL` and exit code `1`).
   8. What actually left and to whom: `holds` (self-contained runner embedded directly in `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md`).
   9. World outside daemon: `holds` (`tempfile.TemporaryDirectory()` per mutant prevents mutating workspace files).
   10. Evidence and oracles: `fixed here` (executed the extracted §7 runner directly verifying `84/84 KILLED`, `rc == 1`, `0` XML errors).
   11. Document agrees with itself: `fixed here` (§7 prose, SHA-256 digests, Round-9 RED command, embedded `84`-mutant XML runner, list `1..84`, and §8 align cleanly).

#### Stage-2 Round-9 M1 (Lens 6, 10: Enforce same-group `grp-beta` variant fixture for `SkillPinRecord` in revocation test)
1. **Invariant:** A `SkillPinRecord` under `group_id` must pin a `SkillVersionRecord` belonging to that exact `group_id`.
2. **Sibling sweep:** Checked every `store.set_pin(SkillPinRecord(...))` call across `tests/support/sp4_promotion_fixtures.py` and `tests/integration/test_sp4_skill_promotion.py` (`alt_b` at `test_sp4_skill_promotion.py` had `group_id="grp-beta-stale"` while pinned under `"grp-beta"` — fixed here; checked `repo-x`, `repo-y`, `repo-cand-*`, `repo-r8-b*`, and `repo-r9-lin-pin` pins — all match their target `rec.group_id`, holds); and added explicit pre-revocation assertions in `test_skill_revocation_redacts_across_all_scopes_pins_and_flows` verifying unpinned `repo-y` nominates `[refs.beta_v1.ref]` while pinned `repo-z-pin` nominates `[alt_b.ref]` before revoking `beta_v1`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (test fixture setup and read assertions only).
   2. Restore, rollback, migration: `holds` (`SkillPinRecord` preserves exact `SkillRef` within `group_id`).
   3. Old binaries/data, version fences: `not applicable` (test oracle correction in `test_sp4_skill_promotion.py`).
   4. Every path to same invariant: `fixed here` (same-group default vs non-default pinned `prepare_task` outputs verified both pre-revocation and post-revocation).
   5. Concurrency, shutdown, cutoffs: `holds` (revoking default `beta_v1` leaves separate pinned `alt_b` deliverable for `repo-z-pin` while `repo-y` returns `[]`).
   6. Authority, identity, scope: `fixed here` (`alt_b` is a genuine same-group non-default `OWNER` variant inside `grp-beta`).
   7. Fail closed at limits/unknown: `holds` (`repo-y` receives `[]` once default `beta_v1` is revoked, with zero fallback to unpinned non-default `alt_b`).
   8. What actually left and to whom: `holds` (`repo-z-pin` reads only same-group `alt_b`; `repo-y` reads `[]` after revocation).
   9. World outside daemon: `not applicable` (in-memory fixture test).
   10. Evidence and oracles: `fixed here` (`test_skill_revocation_redacts_across_all_scopes_pins_and_flows` verifies `[refs.beta_v1.ref]` vs `[alt_b.ref]` before revoke and `[]` vs `[alt_b.ref]` after revoke).
   11. Document agrees with itself: `fixed here` (§6 and §8 updated).

### Stage-2 Round-10 Fix Notes (`@codex-reviewer` `#126`: F1, F1-adj, F2-adj, F4, F5, M1–M2)

#### Stage-2 Round-10 F1 (Lens 4, 6: Deduplicate authenticated `record_usage` calls across all channels `mcp_delivery`, `mcp_explicit`, `local_file`)
1. **Invariant:** The first authenticated `record_usage` call fixes the usage event's channel, eligibility, and counter attribution across retries so neither a later channel switch nor a replay can admit an ignored event or inflate ignored-read counters.
2. **Sibling sweep:** Moved authentication evaluation (`authenticated = ...`) ahead of the `event.channel != "mcp_delivery"` exit in `FixturePromotionStore.record_usage` (fixed here); checked and locked the identity-scoped key inside `recorded_usage_event_keys` whenever `authenticated` is true across all three channels (`mcp_delivery`, `mcp_explicit`, `local_file`) before appending to `self.usage_events`, while leaving unauthenticated noise (`principal=None`) unlocked and appended for ignored-read accounting (`test_sp4_skill_promotion.py` `local_file`/`mcp_explicit` noise controls — holds); verified `_valid_read_ack_events` and `evaluate_default_switch` read ignored counters directly from `self.usage_events` without duplicating authenticated retries (holds); and extended `test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project` across `mcp_explicit -> mcp_delivery`, `local_file -> mcp_delivery`, `mcp_delivery -> mcp_explicit/local_file`, and unauthenticated `principal=None` `local_file` cases.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory event ledger and deduplication key set).
   2. Restore, rollback, migration: `fixed here` (first authenticated recording across any channel locks retries after state transitions too).
   3. Old binaries/data, version fences: `holds` (existing unauthenticated `local_file` and `mcp_explicit` calls preserve legacy counter semantics).
   4. Every path to same invariant: `fixed here` (all three `SkillUsageEvent.channel` values traverse one authentication and dedup gate in `record_usage`).
   5. Concurrency, shutdown, cutoffs: `holds` (check-and-insert runs before appending to `self.usage_events`).
   6. Authority, identity, scope: `fixed here` (authenticated callers lock retries across channels; unauthenticated callers cannot hijack key reservation).
   7. Fail closed at limits/unknown: `fixed here` (`mcp_explicit` / `local_file` initial calls block later `mcp_delivery` admission; `mcp_delivery` initial calls block later `ignored_*_count` inflation).
   8. What actually left and to whom: `not applicable` (internal usage ingestion and telemetry accounting only).
   9. World outside daemon: `not applicable` (in-memory fixture store and test harness).
   10. Evidence and oracles: `fixed here` (`test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project` + `allow_channel_change_bypass_event_id_lock` mutant killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7, and §8 updated).

#### Stage-2 Round-10 F1-adj (Lens 6, 7: Scope replay reservation key to authenticated `(owner_id, repo_id, principal_id, event_id)`)
1. **Invariant:** Usage replay deduplication must be scoped strictly to the authenticated producer's `(owner_id, repo_id, principal_id, event_id)` identity tuple so one principal, repo, or owner cannot reserve or squat an `event_id` for another.
2. **Sibling sweep:** Replaced store-wide `recorded_usage_event_ids: set[str]` with `recorded_usage_event_keys: set[tuple[str, str, str, str]]` across `FixturePromotionStore`, `PromotionStateSnapshot`, `capture_state`, `assert_promotion_state_unchanged`, and `record_usage` (fixed here); checked `admitted_owner_delivery_indices` and `consumed_project_ack_receipts` / `consumed_project_ack_ids` (`read_ack_id` / `served_receipt_id` remain globally server-issued/unique per prior spec while `event_id` replay reservations isolate per caller identity — holds); and updated snapshot mutation tests + added cross-principal (`p_y2` vs `principal_y` on `repo_y`), cross-repo (`p_multi` on `repo-r10-a` vs `repo-r10-b`), and cross-owner (`owner-dan` vs `owner-mallory`) tests in `test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory identity-scoped deduplication set).
   2. Restore, rollback, migration: `holds` (`PromotionStateSnapshot` captures and verifies exact `frozenset` of 4-tuples).
   3. Old binaries/data, version fences: `fixed here` (all references migrated cleanly from `recorded_usage_event_ids` to `recorded_usage_event_keys`).
   4. Every path to same invariant: `fixed here` (single `dedup_key = (event.owner_id, event.repo_id, principal.principal_id, event.event_id)` in `record_usage`).
   5. Concurrency, shutdown, cutoffs: `holds` (independent principals/repos/owners never contend on event IDs).
   6. Authority, identity, scope: `fixed here` (cross-principal, cross-repo, and cross-owner invalid or valid first calls never block legitimate admissions under another key).
   7. Fail closed at limits/unknown: `holds` (same `(owner_id, repo_id, principal_id, event_id)` still fails closed on retry).
   8. What actually left and to whom: `not applicable` (internal usage ingestion deduplication ledger).
   9. World outside daemon: `not applicable` (in-memory store with no external state).
   10. Evidence and oracles: `fixed here` (`test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project`, snapshot tests, and `lock_event_id_globally_without_identity_scope` mutant killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7, and §8 updated).

#### Stage-2 Round-10 F2-adj (Lens 6, 7, 8: Verify evidence `(owner_id, repo_id, kind, digest)` identity pinning inside `_has_restricted_lineage`)
1. **Invariant:** Every evidence lineage link on a skill version must resolve to a live `EvidenceRecord` matching its pinned `(owner_id, repo_id, kind, digest)` with an unquarantined digest before bytes, nominations, promotion, or restore proceed (`§14.2`).
2. **Sibling sweep:** Updated `FixturePromotionStore._has_restricted_lineage` (`sp4_promotion_fixtures.py`) to compare `ev.owner_id != lin.owner_id`, `ev.repo_id != lin.repo_id`, `ev.kind != lin.source.kind`, `ev.digest != lin.source.digest`, and `ev.digest in self.quarantined_digests` alongside `ev is None` and `lin.source.id in self.revoked_evidence_ids` (fixed here); verified all `_has_restricted_lineage` / `_is_blocked` call sites (`get_artifact` delivery & explicit, `prepare_task`, `_candidate_for_group`, `search_knowledge`, `promotion_queue`, `commit_batch_promotion`, `_validate_merge_sources`, `_verify_receipt_binding`, `_valid_read_ack_events`, `evaluate_default_switch`, `apply_default_switch`, and `restore_dormant_variant` — all route through `_has_restricted_lineage`, holds); checked `read_evidence` (enforces `ev.owner_id`, `ev.repo_id`, `revoked_evidence_ids`, `quarantined_digests` directly — holds); and extended `test_restricted_lineage_blocks_reads_deliveries_search_and_queue` with mutated `evidences[ev_id]` checks across `digest`, `repo_id`, `owner_id`, and `kind`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (stateless lineage verification against current `evidences` table).
   2. Restore, rollback, migration: `fixed here` (`restore_dormant_variant` blocks restoring a `DORMANT` revision whose stored `EvidenceRecord` was rebound).
   3. Old binaries/data, version fences: `fixed here` (all stored lineage refs match `(owner_id, repo_id, kind, digest)` generated by `EvidenceRecord.to_lineage_ref()`).
   4. Every path to same invariant: `fixed here` (`_has_restricted_lineage` enforces full 4-field evidence pinning across every read, discovery, queue, batch, merge, default, and restore caller).
   5. Concurrency, shutdown, cutoffs: `holds` (pre-existing `delivery_id` retries redact immediately if evidence metadata or digest drifts).
   6. Authority, identity, scope: `fixed here` (rebound `owner_id`, `repo_id`, `kind`, or `digest` fails closed identically across `PROJECT` and `OWNER` scopes).
   7. Fail closed at limits/unknown: `fixed here` (returns `"redacted"`, `[]`, excludes from search/queue, and raises `ErrorCode.QUARANTINED` on restore).
   8. What actually left and to whom: `fixed here` (zero resource bytes or served receipts leave any skill whose evidence link no longer binds).
   9. World outside daemon: `not applicable` (in-memory store and fixture suite).
   10. Evidence and oracles: `fixed here` (`test_restricted_lineage_blocks_reads_deliveries_search_and_queue` + `drop_lineage_evidence_digest_and_scope_binding` mutant killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7, and §8 updated).

#### Stage-2 Round-10 F4 (Lens 4, 7, 8: LIFO balanced-stack inline wrapper scanner for nested bold & triple underscore `___`)
1. **Invariant:** Inline Markdown wrapper extraction must detect nested balanced emphasis containing absolute POSIX paths (`**/builds/cache/ (see **the runbook**) first**`) and triple-underscore wrappers (`___/builds/cache/___`) while leaving unclosed relative globs next to formatted prose (`Check **/file.md and **the runbook** first`) eligible.
2. **Sibling sweep:** Replaced `_PAIRED_INLINE_SPAN_RES` lookahead regexes with `_PAIRED_INLINE_SPECS` (adding `"___"` alongside `"***"`, `"**"`, `"*"`, `"__"`, `"_"`, `"~~"`) and `_iter_balanced_inline_spans`, using LIFO delimiter stacks per marker run so balanced inner pairs pop their own openers cleanly without shielding an enclosing outer bold/italic pair (`**/builds/cache/ (see **the runbook**) first**`) and without pairing unclosed globs across later balanced pairs (`Check **/file.md and **the runbook** first`, fixed here); verified all mutation gates (`commit_batch_promotion`, `propose_variant_merge`, `approve_variant_merge`, `apply_default_switch` all use shared `check_project_content` -> `_has_abs_posix_path` — holds); and extended batch (`42` parameterized cases), `propose_variant_merge`, isolated `approve_variant_merge`, isolated `apply_default_switch`, and `test_project_content_gate_allows_clean_relative_paths` (`___/file.md and ___the runbook___`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure stateless lexical scanner invoked before writes).
   2. Restore, rollback, migration: `not applicable` (stateless string scan on submitted resource closure).
   3. Old binaries/data, version fences: `holds` (existing relative globs, prose globs, identifiers with underscores `my_dir_/file.md`, versions, and ratios pass cleanly).
   4. Every path to same invariant: `fixed here` (unified `_iter_balanced_inline_spans` protects batch promotion, merge propose/approve, and default switch).
   5. Concurrency, shutdown, cutoffs: `not applicable` (linear single-pass stack scan per marker bounded by `_depth < 3`).
   6. Authority, identity, scope: `holds` (prevents nested or triple-underscore wrapped POSIX paths from leaking into `OWNER` scope).
   7. Fail closed at limits/unknown: `fixed here` (`___/builds/cache/___`, `**/builds/cache/ (see **the runbook**) first**`, `*/builds/cache/ (see *the runbook*) first*`, `_**/builds/cache/ (see **the runbook**) first**_` all fail closed with `INVALID_INPUT`).
   8. What actually left and to whom: `fixed here` (`PrivacyFilter` continues redacting `<private>...</private>` first while wrapped POSIX paths are rejected).
   9. World outside daemon: `not applicable` (in-memory string scan with zero filesystem I/O).
   10. Evidence and oracles: `fixed here` (`test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `test_project_content_gate_allows_clean_relative_paths`, `test_approve_merge_and_default_switch_block_numeric_and_backtick_paths` + `drop_combined_bold_italic_underscore_regex`, `allow_paired_star_cross_prose_glob`, & `drop_nested_balanced_bold_stack` killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7, and §8 updated).

#### Stage-2 Round-10 F5 (Lens 7, 10, 11: Enforce strict per-node JUnit XML failure parity with zero cross-node pooling)
1. **Invariant:** Every mutation verification must assert exact node-set equality between expected and failing parameterized JUnit XML `<testcase>` nodes and check every required call-phase failure assertion strictly inside that specific node's own `<failure>` element.
2. **Sibling sweep:** Changed `EXPECTED_FAILURES` from pooled `(count, tokens)` tuples to exact per-node mappings (`dict[str, dict[str, tuple[str, ...]]]`) across all `88` mutants (`188` individual failing node mappings) in both external verification script and §7 embedded `sp4-4-mutation-runner`, removing the shared `"consume_nonce_before_batch_validation"` literal nonce value in favor of deterministic `"not in {"` + `"assert b_msg.nonce not in b_store.consumed_nonces"` and updating `_verify_call_failures` to compare `set(failing_by_node) == set(expected_by_node)` and check `expected_tokens` per `failing_by_node[node]` without joining across nodes (fixed here); checked §7 runner portability (`WS = Path.cwd()`, `PYTHON = Path(sys.executable)`, zero host leaks — holds); and added negative assertions against random memory addresses or pooled matches.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (isolated verification harness and documentation script).
   2. Restore, rollback, migration: `not applicable` (temporary isolated copies deleted immediately after each mutant run).
   3. Old binaries/data, version fences: `fixed here` (Round-6/7/8/9/10 RED commands updated with `9ff7e24` Stage-2 Round-10 RED receipt).
   4. Every path to same invariant: `fixed here` (every mutant `MUTANTS[0..87]` executes strictly through per-node `_verify_call_failures`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (sequential per-mutant subprocess invocations with isolated JUnit XML files).
   6. Authority, identity, scope: `holds` (strictly 3 owned files modified; `0` `src/` edits).
   7. Fail closed at limits/unknown: `fixed here` (any extra/missing parameterized node, XML `<error>`, mismatched stdout `FAILED` line, or missing node-specific token fails with `INVALID_KILL` and exit code `1`).
   8. What actually left and to whom: `holds` (complete `88`-mutant per-node runner embedded directly in `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md`).
   9. World outside daemon: `holds` (isolated `tempfile.TemporaryDirectory()` copies via `Path.cwd()`).
   10. Evidence and oracles: `fixed here` (executed the extracted §7 per-node JUnit XML runner directly verifying `88/88 KILLED` across `188` individual node checks).
   11. Document agrees with itself: `fixed here` (§7 counts, SHA-256 digests, Round-10 RED command, embedded `88`-mutant XML runner, list `1..88`, and §8 notes align 1-to-1).

#### Stage-2 Round-10 M1 (Lens 10: Make `PROJECT` altered-retry test reach `event_id` dedup and add positive fresh-`event_id` control)
1. **Invariant:** An altered-retry deduplication test must keep non-deduplicated binding fields (`task_id`, `delivery_id`, `served_receipt_id`) consistent so the retry reaches and exercises the `event_id` deduplication guard rather than failing upstream receipt binding, paired with a fresh-`event_id` positive control.
2. **Sibling sweep:** Checked all replay assertions across `test_dormant_time_usage_stays_unadmitted_and_revoked_ack_id_stays_blocked` (exact DORMANT-time replays match receipt/delivery/task — holds) and `test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project` (updated `altered_retry_b` to set `task_id="task-r9-p1b"`, `delivery_id=dlv_p1_b`, `served_receipt_id=r_p1_b.served_receipt_id`, added positive twin `u-r10-proj-fresh` using those exact `dlv_p1_b`/`task-r9-p1b`/`r_p1_b`/`ack-r9-proj-unused` fields advancing `reuse_read_ack_count` to `2`, and issued third delivery `dlv_p1_c` for the superseded test — fixed here).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (test fixture sequence inside in-memory `FixturePromotionStore`).
   2. Restore, rollback, migration: `holds` (`PROJECT` `reuse_read_ack_count` increments deterministically on `u-r10-proj-fresh` and ignores `u-r9-proj-ok` replay).
   3. Old binaries/data, version fences: `not applicable` (test oracle alignment in `test_sp4_skill_promotion.py`).
   4. Every path to same invariant: `fixed here` (both same-receipt replay and valid-other-delivery retry with same `event_id` reach `recorded_usage_event_keys`).
   5. Concurrency, shutdown, cutoffs: `holds` (fresh `event_id` succeeds while `p1` remains `project_head`).
   6. Authority, identity, scope: `holds` (same authenticated `principal_x` on `repo_x` tests exact `recorded_usage_event_keys` boundary).
   7. Fail closed at limits/unknown: `holds` (altered retry is rejected solely by `recorded_usage_event_keys` without consuming `ack-r9-proj-unused` or `r_p1_b`).
   8. What actually left and to whom: `not applicable` (internal usage attribution test assertions).
   9. World outside daemon: `not applicable` (in-memory test fixture).
   10. Evidence and oracles: `fixed here` (`test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project` asserts both `reuse_read_ack_count == 1` refusal and `1 -> 2` positive twin).
   11. Document agrees with itself: `fixed here` (§6 and §8 updated).

#### Stage-2 Round-10 M2 (Lens 10, 11: Align mutation summary counts in §7 to current suite & remove stale `deselected` counts)
1. **Invariant:** Every numerical count and summary note in §7 must match the current repository test suite and observed per-node JUnit XML mutant results without carrying forward stale prior-round selection counts.
2. **Sibling sweep:** Audited §7 lines across all active mutation summaries for `"deselected"` and legacy counts (`147 deselected`, `121 deselected`, `9 failed`, `2 failed`, `15` XML failures); replaced stale deselected counts on active summaries with exact JUnit XML call-phase failure counts matching the current suite and kept historical dated git-repro entries (`bb1fa98`, `0c8a330`, `8631f5c`, `28feb7a`, `9ff7e24`) explicitly labeled by commit SHA (fixed here).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (documentation audit of §7 summaries only).
   2. Restore, rollback, migration: `not applicable` (markdown documentation alignment only).
   3. Old binaries/data, version fences: `fixed here` (historical counts isolated to dated `git show <sha>` repro notes; active summaries align strictly with current `HEAD`).
   4. Every path to same invariant: `fixed here` (all active items in §7 inspected via `rg` and reconciled against strict per-node JUnit XML results).
   5. Concurrency, shutdown, cutoffs: `not applicable` (static documentation text).
   6. Authority, identity, scope: `holds` (changes restricted strictly to `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md`).
   7. Fail closed at limits/unknown: `holds` (`rg -n "deselected"` confirms zero legacy deselected counts remain in §7 active mutation summaries).
   8. What actually left and to whom: `not applicable` (documentation artifact only).
   9. World outside daemon: `not applicable` (markdown file audit).
   10. Evidence and oracles: `fixed here` (strict per-node XML runner + `rg` audit confirm `100%` count alignment).
   11. Document agrees with itself: `fixed here` (§7 counts, SHA-256 hashes, embedded runner, summary list, and §8 match verbatim).

### Stage-2 Round-11 Fix Notes (`@codex-reviewer` `#146`: Imp #1–#4, M1)

#### Stage-2 Round-11 Imp #1 (Lens 2, 4, 6: Verify live `repo_policies` owner in `record_usage` / `_verify_receipt_binding` & prune grants in `register_repo`)
1. **Invariant:** Authenticated usage admission and replay-key reservation must verify live repository policy authority (`repo_policies[repo_id].owner_id`) in addition to grant membership, rather than trusting unpruned grants across ownership transfers or policy restores.
2. **Sibling sweep:** Checked `register_repo` (fixed here: prunes prior `(pid, policy.repo_id)` entries from `self.grants` whose registered principal has `owner_id != policy.owner_id`), `_authorize_repo` (already enforces `rp is not None and rp.owner_id == principal.owner_id and (principal_id, repo_id) in self.grants` — holds), `record_usage` (fixed here: evaluates `rp = self.repo_policies.get(event.repo_id)` and checks `rp is not None and rp.owner_id == principal.owner_id` inside `auth_principal_id` before deduplication across all channels `mcp_delivery`, `mcp_explicit`, `local_file`), `_verify_receipt_binding` (fixed here: re-checks `rp = self.repo_policies.get(ev.repo_id)` and `rp.owner_id == ev.owner_id`), `_valid_read_ack_events` (evaluates already-admitted `admitted_owner_delivery_indices` — holds), `test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project` (holds), and added `test_record_usage_verifies_live_repo_ownership_and_prevents_stale_grant_replay_squat` covering both direct `repo_policies` overrides (unpruned `grants`) and `register_repo` ownership transfers/reversions across `OWNER` and `PROJECT` scopes and all three channels.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory store grants and policy ledger).
   2. Restore, rollback, migration: `fixed here` (restoring `repo_policies` after a temporary ownership transfer does not leave a former owner's failed attempts locked in `recorded_usage_event_keys`).
   3. Old binaries/data, version fences: `holds` (existing `RepoPolicy` and `grants` contracts preserved).
   4. Every path to same invariant: `fixed here` (`_authorize_repo`, `register_repo`, `record_usage`, and `_verify_receipt_binding` all enforce live `repo_policies[repo_id].owner_id`).
   5. Concurrency, shutdown, cutoffs: `holds` (atomic check against current `repo_policies` prior to adding `dedup_key` or admitting `usage_idx`).
   6. Authority, identity, scope: `fixed here` (stale grants under overridden `repo_policies` fail authentication across `mcp_explicit`, `local_file`, and `mcp_delivery`).
   7. Fail closed at limits/unknown: `fixed here` (missing `repo_policies[repo_id]` sets `auth_principal_id = None` and returns `None` in `_verify_receipt_binding`).
   8. What actually left and to whom: `not applicable` (internal usage ingestion and grant maintenance only).
   9. World outside daemon: `not applicable` (in-memory test fixture store).
   10. Evidence and oracles: `fixed here` (`test_record_usage_verifies_live_repo_ownership_and_prevents_stale_grant_replay_squat`, `drop_live_repo_owner_check_on_usage`, and `drop_register_repo_grant_pruning` killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7, and §8 updated).

#### Stage-2 Round-11 Imp #2 (Lens 4, 10: Paragraph/block-bounded inline delimiter scanning in `_iter_inline_blocks`)
1. **Invariant:** Inline Markdown emphasis extraction must stay strictly confined within single paragraph/block contexts rather than pairing unrelated globs or markers across blank lines or block boundaries.
2. **Sibling sweep:** Audited all Markdown/HTML scanners in `sp4_promotion_fixtures.py` (`_ABS_WIN_PATH_RE`, `_UNC_PATH_RE`, `_ABS_POSIX_MULTI_RE`, `_ABS_POSIX_ROOT_RE`, `_scan_text_for_paths_and_idents`, `_has_abs_posix_path`, and `check_project_content` calling `_scan_text_for_paths_and_idents` on both `res.name` and decoded `res.content`); replaced recursive cross-document `_has_abs_posix_path` with block splitter `_iter_inline_blocks` isolating blank lines (`\n\n`, `\r\n\r\n`, whitespace lines), ATX headings, fenced code blocks/thematic breaks, list items, and blockquotes before invoking `_block_has_abs_posix_path` (fixed here); checked batch, merge propose/approve, and default switch (all invoke shared `check_project_content` — holds); and extended both `test_project_content_gate_allows_clean_relative_paths` (`Check **/file.md\n\nThen match docs/**`, CRLF, headings, ordered/unordered lists, blockquotes) and negative block-local checks in `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources` & `test_approve_merge_and_default_switch_block_numeric_and_backtick_paths`.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (stateless pre-write lexical scan).
   2. Restore, rollback, migration: `not applicable` (stateless scan on candidate text).
   3. Old binaries/data, version fences: `holds` (existing relative paths, soft-wrapped emphasis, and path-in-heading/list negatives remain unchanged).
   4. Every path to same invariant: `fixed here` (all batch, merge propose/approve, and default-switch gates share `_has_abs_posix_path` -> `_iter_inline_blocks`).
   5. Concurrency, shutdown, cutoffs: `holds` (single linear `splitlines()` pass before bounded block masking).
   6. Authority, identity, scope: `holds` (same-block wrapped POSIX paths `# **/builds/cache/**`, `- **/builds/cache/**`, `- item\n  **/builds/cache/**`, `**see\n/builds/cache/**` still fail `OWNER` promotion).
   7. Fail closed at limits/unknown: `holds` (soft-wrapped within one paragraph/list item continues scanning cleanly without false-open bypass).
   8. What actually left and to whom: `holds` (clean relative cross-block Markdown globs pass; blocked paths still raise `INVALID_INPUT`).
   9. World outside daemon: `not applicable` (in-memory string inspection only).
   10. Evidence and oracles: `fixed here` (`test_project_content_gate_allows_clean_relative_paths`, `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `test_approve_merge_and_default_switch_block_numeric_and_backtick_paths`, and `pair_inline_wrappers_across_blocks` mutant killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7, and §8 updated).

#### Stage-2 Round-11 Imp #3 (Lens 5, 7, 10: O(N) zero-slice in-place wrapper masking with fail-closed nesting cap `_MAX_WRAPPER_PASSES = 6`)
1. **Invariant:** Recursive inline emphasis and markup wrapper unwrapping must run in bounded linear time without quadratic substring copies and must fail closed if nested wrappers still require unwrapping past the nesting bound.
2. **Sibling sweep:** Audited all path/identifier scanners in `sp4_promotion_fixtures.py` (`_ABS_WIN_PATH_RE`, `_UNC_PATH_RE`, `_ABS_POSIX_MULTI_RE`, `_ABS_POSIX_ROOT_RE`, `_scan_text_for_paths_and_idents`, `PrivacyFilter.apply` — all disjoint linear scans, holds); replaced recursive substring slicing `_iter_balanced_inline_spans` (`spans.append(text[stack.pop() : start])`) with `_mask_balanced_inline_pairs` and `_mask_html_and_angle_wrappers` mutating a single `list[str]` buffer `buf` in place across up to `_MAX_WRAPPER_PASSES = 6` passes inside `_block_has_abs_posix_path`, returning `True` (fail closed) whenever `pass_idx >= _MAX_WRAPPER_PASSES` with remaining wrappers while peeling arbitrary same-delimiter nesting (`300`-deep `**a ...**`) in `1` linear stack pass (fixed here); checked `limit` (`6`-layer clean HTML `<a><b><c><d><e><f>docs/runbook.md</f></e></d></c></b></a>`) vs `limit + 1` (`7`-layer `<a><b><c><d><e><f><g>text</g></f></e></d></c></b></a>`) plus deep nested negative/positive inputs (`300`-deep bold, `400`x unbalanced tokens, `<div><span><em><b>/builds/cache/</b></em></span></div>`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure in-memory character buffer scanner).
   2. Restore, rollback, migration: `not applicable` (stateless validation gate).
   3. Old binaries/data, version fences: `holds` (existing `<= 6`-layer formatting and clean globs pass identically).
   4. Every path to same invariant: `fixed here` (all Markdown `_PAIRED_INLINE_SPECS`, `_HTML_ELEMENT_SPAN_RE`, and `_ANGLE_SPAN_RE` wrappers share one bounded in-place loop in `_block_has_abs_posix_path`).
   5. Concurrency, shutdown, cutoffs: `fixed here` (`O(N)` memory `list[str]` + at most `7` linear passes; `0` quadratic interior slice allocations).
   6. Authority, identity, scope: `holds` (deeply nested emphasis or markup hiding paths cannot slip past `OWNER` gates).
   7. Fail closed at limits/unknown: `fixed here` (`pass_idx >= _MAX_WRAPPER_PASSES` returns `True` rather than `_depth >= 3: return False` fail-open).
   8. What actually left and to whom: `fixed here` (over-limit nested wrappers trigger the exact same `INVALID_INPUT` refusal as matched paths).
   9. World outside daemon: `not applicable` (no filesystem/external I/O).
   10. Evidence and oracles: `fixed here` (`<a>...</a>` depth-6 vs depth-7 boundary tests, `300`-deep bold positive/negative controls, and `drop_nested_balanced_bold_stack` / `fail_open_at_wrapper_nesting_limit` mutants killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7, and §8 updated).

#### Stage-2 Round-11 Imp #4 (Lens 10, 11: Eliminate defensive `assert principal is not None` & private `recorded_usage_event_keys` RED reliance; audit all `92` mutants)
1. **Invariant:** Required RED and single-fault mutation checks must fail strictly on observable behavioral assertions against the API under test rather than private-attribute lookup or defensive type-narrowing assertions, and receipts must report exact observed tracebacks.
2. **Sibling sweep:** Replaced `authenticated: bool` + `assert principal is not None` inside `FixturePromotionStore.record_usage` with narrowed `auth_principal_id: str | None` (`sp4_promotion_fixtures.py`, fixed here) so `drop_usage_principal_check` exercises `test_usage_authenticates_principal_and_uses_server_served_at_for_dormancy` straight through to `assert ev_bad_p.valid_read_ack_count == 0` (`AssertionError: assert 1 == 0`) matching §7 `#53`; removed all private `recorded_usage_event_keys` assertions from `test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project` in favor of observable `evaluate_default_switch` / `admitted_owner_delivery_indices` / `reuse_read_ack_count` assertions while keeping `test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` checking `PromotionStateSnapshot` field diffing cleanly (`be9cf5d` Round-11 RED fails `3` purely behavioral assertions with `0` `AttributeError`s, fixed here); and audited all `92` `MUTANTS` / `EXPECTED_FAILURES` and §7 summary lines (`206` individual node checks) confirming exact 1-to-1 traceback parity.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (test harness, RED receipt, and fixture type-narrowing cleanup).
   2. Restore, rollback, migration: `holds` (`PromotionStateSnapshot` field coverage preserved in `test_capture_state_detects_...`).
   3. Old binaries/data, version fences: `fixed here` (historical Round-10 RED explicitly pinned to `be9cf5d` tests vs `9ff7e24` fixture; Round-11 RED pinned to `be9cf5d` vs current tests).
   4. Every path to same invariant: `fixed here` (all `92` mutants audited via automated failure-token scanner and full strict per-node XML run).
   5. Concurrency, shutdown, cutoffs: `not applicable` (sequential isolated temp-copy pytest harness).
   6. Authority, identity, scope: `holds` (`auth_principal_id: str | None` enforces identical authority preconditions without internal `assert`).
   7. Fail closed at limits/unknown: `holds` (any unauthenticated or missing-policy call yields `auth_principal_id = None` cleanly).
   8. What actually left and to whom: `not applicable` (internal fixture and test-oracle receipts).
   9. World outside daemon: `holds` (mutants execute cleanly inside `tempfile.TemporaryDirectory()`).
   10. Evidence and oracles: `fixed here` (`drop_usage_principal_check` hits real `AssertionError: assert 1 == 0`; Round-11 RED fails `3` pure behavioral checks with zero `AttributeError`s).
   11. Document agrees with itself: `fixed here` (§6, §7 RED/hash/count/mutant list, embedded runner, and §8 notes agree 1-to-1).

#### Stage-2 Round-11 M1 (Lens 7, 10: Anchor `FAILED ...::{node}` match in `_verify_call_failures`)
1. **Invariant:** Stdout verification of failing test nodes must anchor the node ID at line start and trailing whitespace or end-of-line so prefix-sharing node IDs or echoed stdout text cannot yield false matches.
2. **Sibling sweep:** Audited `_verify_call_failures` inside the embedded §7 `sp4-4-mutation-runner` (fixed here: replaced `if f"FAILED tests/integration/test_sp4_skill_promotion.py::{node}" not in stdout:` with `re.search(rf"(?m)^FAILED tests/integration/test_sp4_skill_promotion\.py::{re.escape(node)}(?:\s|$)", stdout)` and added `import re`), checked XML node lookup in `_verify_call_failures` (exact dictionary key lookup `failing_by_node[node]` and exact `set(failing_by_node) == set(expected_by_node)` — holds), and checked all other runner assertions (holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read-only verification script parsing pytest output).
   2. Restore, rollback, migration: `not applicable` (ephemeral temp-copy XML verifier).
   3. Old binaries/data, version fences: `holds` (compatible with pytest verbose `--junitxml` output on Py 3.11 & 3.14).
   4. Every path to same invariant: `fixed here` (every mutant `MUTANTS[0..91]` passes through anchored `_verify_call_failures`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (single-process subprocess output parser).
   6. Authority, identity, scope: `holds` (documentation runner strictly scoped to `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md`).
   7. Fail closed at limits/unknown: `fixed here` (prefix-only or inline text matches fail with `missing_stdout_failed_line={node}` and exit code `1`).
   8. What actually left and to whom: `not applicable` (internal test harness output check).
   9. World outside daemon: `not applicable` (in-memory string matching on subprocess `stdout`).
   10. Evidence and oracles: `fixed here` (full `92/92 [KILLED]` run across `206` individual node checks passed with anchored stdout check).
   11. Document agrees with itself: `fixed here` (§7 embedded runner prose and source code match verbatim).

### Stage-2 Round-12 Fix Notes (`@codex-reviewer` `#150`: Imp #1–#5, M1)

#### Stage-2 Round-12 Imp #1 (Lens 4, 7, 10: Block-accurate Markdown splitting for same-depth blockquotes, Setext headings, & indented list items)
1. **Invariant:** Inline emphasis delimiters must join across lines belonging to a single contiguous paragraph or same-depth container while splitting strictly at container transitions and structural Markdown block boundaries rather than arbitrary line prefixes.
2. **Sibling sweep:** Replaced regex-driven `_BLOCK_BOUNDARY_RE` splitting in `tests/support/sp4_promotion_fixtures.py` (`_iter_inline_blocks`) with linear structural rules `_QUOTE_PREFIX_RE`, `_ATX_HEADING_RE`, `_LIST_START_RE` (`^[ \t]*`), and `_SETEXT_OR_HR_RE` tracking `cur_quote_depth` so same-depth blockquotes remain contiguous, blockquote depth changes and blank lines flush blocks, Setext heading underlines flush blocks, and indented sibling list items split cleanly (fixed here); checked all `check_project_content` callers (`commit_batch_promotion`, `propose_variant_merge`, `approve_variant_merge`, `apply_default_switch` — all share `_iter_inline_blocks` via `_has_abs_posix_path`, holds); and added negative & positive cases (`> **Read\n> /builds/cache/**`, `> > **Read\n> > /builds/cache/**`, `See **/builds/cache/**\n===\nnext`, `See **/builds/cache/**\n---\nnext`, `- a\n    - **/builds/cache/**`, `> quote 1 **/file.md\n> > quote 2 docs/**`, `> - **/file.md\n> - docs/**`, `- a\n    - **/file.md\n    - docs/**`, `H1\n===\n**/file.md\nSub\n===\ndocs/**`, `H1\n---\n**/file.md\nSub\n---\ndocs/**`) across batch, merge, and default-switch tests.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure stateless lexical splitter executed before state mutation).
   2. Restore, rollback, migration: `not applicable` (stateless string segmentation on resource payloads).
   3. Old binaries/data, version fences: `holds` (existing relative globs, soft-wrapped emphasis, ATX headings, and unquoted cross-paragraph globs remain unchanged).
   4. Every path to same invariant: `fixed here` (all promotion, merge, and default-switch gates share `_iter_inline_blocks` via `_has_abs_posix_path`).
   5. Concurrency, shutdown, cutoffs: `holds` (single `O(N)` pass over `splitlines()`).
   6. Authority, identity, scope: `holds` (prevents `> **...\n> /abs/**` and `===`/`---`/indented-list bypasses from promoting to `OWNER`).
   7. Fail closed at limits/unknown: `fixed here` (multi-line blockquotes, Setext-underlined lines, and 4-space indented list items reject disguised POSIX roots deterministically).
   8. What actually left and to whom: `fixed here` (relative clean globs across Setext headings, depth-changing blockquotes, and nested lists promote cleanly while POSIX roots fail `INVALID_INPUT`).
   9. World outside daemon: `not applicable` (in-memory string parsing without I/O).
   10. Evidence and oracles: `fixed here` (`> - ...`, `> quote 1 ... > > quote 2 ...`, Setext, indented-list tests + `drop_quote_prefix_stripping`, `flush_on_every_blockquote_line`, `drop_blockquote_depth_boundary_flush`, `drop_indented_list_block_split`, & `drop_setext_heading_block_boundary` mutants killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7, and §8 updated).

#### Stage-2 Round-12 Imp #2 (Lens 4, 8, 10: Preserve inline HTML tag boundaries, inspect tag attributes, & prevent phantom space injection)
1. **Invariant:** Stripping inline markup wrappers during content scanning must inspect attribute payloads and opening-tag text boundaries without altering spacing between surviving inline fragments or erasing unquoted attribute boundaries.
2. **Sibling sweep:** Audited `_HTML_TAG_OR_ANGLE_RE`, `_strip_tags_and_scan_attrs`, `_mask_balanced_inline_pairs`, `_ABS_POSIX_AT_START_MULTI_RE`, and `_ABS_POSIX_AT_START_ROOT_RE` in `tests/support/sp4_promotion_fixtures.py`: replaced whitespace-padding HTML/bold masking with linear `keep: list[bool]` delimiter deletion (`""` for inline HTML tags and balanced Markdown delimiters; `" "` strictly for block/void HTML tags `_HTML_BLOCK_OR_VOID_TAGS`), scanned tag attributes via `_has_raw_abs_posix(attrs)`, checked raw POSIX paths immediately after opening tags (`match.end()`), preserved unquoted attribute trailing slashes (`<a href=docs/guide/>docs</a>` stays open rather than mis-parsing as self-closing while void/spaced `/>` self-closes), and kept `_ABS_POSIX_MULTI_RE` / `_ABS_POSIX_ROOT_RE` raw trailing lookaheads (`tests/support/sp4_promotion_fixtures.py:79-84`) limited to whitespace/punctuation since `href=...>` attribute values are extracted cleanly before attribute scanning (fixed here); verified `check_project_content` callers (`commit_batch_promotion`, `propose_variant_merge`, `approve_variant_merge`, `apply_default_switch` — holds); and added negative & positive cases (`<a href=/builds/cache/>docs</a>`, `<a href="/builds/cache/">docs</a>`, `<a href='/build-cache'>docs</a>`, `Check **a**<b>/builds/cache/</b>`, `<em>docs</em>/runbook.md`, `**docs**/runbook.md`, `<code>my</code>/rel/path`, `<a href=docs/guide/>docs</a>`, `<a title="builds/cache/">docs</a>`, `<br/>docs/runbook.md`) across batch, merge, and default-switch gates.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pre-commit read-only lexical scan).
   2. Restore, rollback, migration: `not applicable` (stateless character-stream sanitization check).
   3. Old binaries/data, version fences: `holds` (existing clean HTML/Markdown tags, void elements, and angle `<rel/path>` tokens behave cleanly).
   4. Every path to same invariant: `fixed here` (one unified `_strip_tags_and_scan_attrs` + `_block_has_abs_posix_path` path covers batch, merge propose/approve, and default switch).
   5. Concurrency, shutdown, cutoffs: `holds` (`O(N)` linear token pass without quadratic intermediate copies).
   6. Authority, identity, scope: `holds` (prevents attribute-borne or tag-adjacent root paths from crossing from `PROJECT` to `OWNER`).
   7. Fail closed at limits/unknown: `fixed here` (blocks POSIX root paths in attributes and immediately following glued opening tags).
   8. What actually left and to whom: `fixed here` (`<em>docs</em>/runbook.md` and `**docs**/runbook.md` never fabricate `" /runbook.md"` while `<a href=/builds/cache/>` fails with `INVALID_INPUT`).
   9. World outside daemon: `not applicable` (pure in-memory text inspection).
   10. Evidence and oracles: `fixed here` (new attribute/glued-tag negative and zero-phantom-space positive tests + `drop_html_attr_posix_scan`, `drop_inline_tag_open_start_posix_check`, & `insert_phantom_space_on_inline_html_tags` mutants killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7, and §8 updated).

#### Stage-2 Round-12 Imp #3 (Lens 5, 7: Replace quadratic closing-tag prefix scan with `O(1)` per-tag `open_counts` stack in `_strip_tags_and_scan_attrs`)
1. **Invariant:** Wrapper matching and nesting-depth enforcement over markup sequences must execute in strict linear `O(N)` time and memory without rescanning accumulated prefixes per closing tag.
2. **Sibling sweep:** Audited every loop inside `tests/support/sp4_promotion_fixtures.py` (`_strip_tags_and_scan_attrs`, `_mask_balanced_inline_pairs`, `_iter_inline_blocks`, `_block_has_abs_posix_path`): replaced repeated closing-tag `re.search(..., cur[:match.start()])` slicing with `O(1)` per-tag dictionary depth counters `open_counts: dict[str, int]` and total `open_depth` tracking inside `_strip_tags_and_scan_attrs`, failing closed (`return "", True`) immediately when `open_depth > _MAX_WRAPPER_PASSES`, and replaced slice-and-pad loops with linear `keep: list[bool]` indexing in `_mask_balanced_inline_pairs` (fixed here); checked `PrivacyFilter` (`src/` untouched, holds); and added a `3000`-tag repeated inline markup input (`("<em>fast</em> " * 3000)`) alongside depth-6 clean vs depth-7 fail-closed tests.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (stateless lexical pass prior to any persistence write).
   2. Restore, rollback, migration: `not applicable` (pure computational algorithm change).
   3. Old binaries/data, version fences: `holds` (preserves depth `<= 6` nesting allowance and orphan closing-tag handling).
   4. Every path to same invariant: `fixed here` (`_strip_tags_and_scan_attrs` & `_mask_balanced_inline_pairs` execute linear passes uniformly for all content gates).
   5. Concurrency, shutdown, cutoffs: `fixed here` (`O(1)` amortized work per tag via `open_counts`; zero `O(N^2)` prefix slices across `3000`-tag inputs).
   6. Authority, identity, scope: `holds` (`OWNER` promotion gate executes within strict linear complexity budget).
   7. Fail closed at limits/unknown: `fixed here` (`open_depth > _MAX_WRAPPER_PASSES` returns blocked immediately; `fail_open_at_wrapper_nesting_limit` mutant updated and killed).
   8. What actually left and to whom: `not applicable` (internal content-scanning performance and nesting check).
   9. World outside daemon: `not applicable` (pure CPU/memory regex token iteration).
   10. Evidence and oracles: `fixed here` (`3000`-tag clean test, depth-6 vs depth-7 nesting boundary, and `fail_open_at_wrapper_nesting_limit` mutant killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7, and §8 updated).

#### Stage-2 Round-12 Imp #4 (Lens 1, 5, 10: Make `FixturePromotionStore.register_repo` validate inputs atomically before mutating state)
1. **Invariant:** Repository registration must validate all caller-supplied identifiers before mutating any policy, grant, principal, or checkout state so invalid registration attempts never leave partial updates behind.
2. **Sibling sweep:** Audited every mutating method on `FixturePromotionStore` in `tests/support/sp4_promotion_fixtures.py`: fixed `register_repo` to compute `validated_checkouts = [require_opaque_id(cid, label="checkout_id") for cid in checkout_ids]` and pre-compute `next_grants` / `next_principals` before mutating `self.repo_policies`, `self.grants`, `self.registered_principals`, or `self.checkout_ids` (fixed here); checked `commit_batch_promotion`, `propose_variant_merge`, `approve_variant_merge`, `apply_default_switch`, `sweep_dormant_variants`, `restore_dormant_variant`, `record_usage`, `create_delivery`, and `get_artifact` (each performs all validation before committing state writes — holds); and added `test_register_repo_failure_keeps_policies_grants_principals_and_checkouts_unchanged`.
3. **Lens table:**
   1. Crash between durable steps: `fixed here` (`require_opaque_id` validation completes over all `checkout_ids` before any field assignment occurs).
   2. Restore, rollback, migration: `holds` (existing policies, grants, principals, and checkout IDs remain intact on invalid registration).
   3. Old binaries/data, version fences: `holds` (`register_repo` signature and grant-pruning semantics preserved on valid calls).
   4. Every path to same invariant: `holds` (`register_repo` is the sole repository policy/checkout mutator alongside validated transaction methods).
   5. Concurrency, shutdown, cutoffs: `fixed here` (all-or-nothing in-memory state replacement avoids partially committed policies without matching checkouts).
   6. Authority, identity, scope: `holds` (owner-matched grant pruning and cross-owner isolation remain intact).
   7. Fail closed at limits/unknown: `fixed here` (invalid empty/whitespace `checkout_id` raises `ErrorCode.INVALID_INPUT` before updating store mappings).
   8. What actually left and to whom: `not applicable` (store configuration registration helper).
   9. World outside daemon: `not applicable` (in-memory store dictionaries).
   10. Evidence and oracles: `fixed here` (`test_register_repo_failure_keeps_policies_grants_principals_and_checkouts_unchanged` + `mutate_register_repo_before_checkout_validation` mutant killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7, and §8 updated).

#### Stage-2 Round-12 Imp #5 (Lens 3, 10, 11: Upgrade Round-10 `9ff7e24`-vs-HEAD RED receipt to 100% pure behavioral failures)
1. **Invariant:** Every retained historical RED receipt documenting test-against-old-implementation failure must reproduce deterministically against current tests purely through behavioral assertion failures with zero missing-attribute scaffolding errors.
2. **Sibling sweep:** Updated `test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` (`tests/integration/test_sp4_skill_promotion.py`) to inspect `getattr(store, "recorded_usage_event_keys", None)` via `assert isinstance(..., set)` rather than triggering `AttributeError` against `9ff7e24` (fixed here); checked all other tests (`test_usage_event_id_dedup_...`, `test_restricted_lineage_...`, `test_record_usage_...`, `test_register_repo_failure_...` — zero `AttributeError`s, holds); re-ran reproducible `git show` temp-copy RED checks for BOTH Round-10 (`9ff7e24` vs current `HEAD`: `14 failed, 175 passed in 8.44s`, `has_AttributeError: False`) AND Round-11 (`be9cf5d` vs current `HEAD`: `4 failed, 185 passed in 5.25s`, `has_AttributeError: False`) alongside Round-12 (`8cef9b6` vs current `HEAD`: `6 failed, 183 passed in 5.07s`, `has_AttributeError: False`), and replaced §7's outdated historical `be9cf5d`-pair Round-10 note with the exact `9ff7e24`-vs-HEAD command and all 14 pinned behavioral nodes (fixed here).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (test assertion and §7 documentation receipt only).
   2. Restore, rollback, migration: `not applicable` (temp-copy git history check against unpatched commit baselines).
   3. Old binaries/data, version fences: `fixed here` (all three Round-10 `9ff7e24`, Round-11 `be9cf5d`, and Round-12 `8cef9b6` baselines pinned by SHA against current `HEAD` tests).
   4. Every path to same invariant: `fixed here` (`has_AttributeError: False` explicitly verified on every historical baseline check in `test_sp4_skill_promotion.py`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (sequential isolated temp-copy pytest invocations).
   6. Authority, identity, scope: `holds` (only `tests/integration/test_sp4_skill_promotion.py` and `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md` modified within Stream C scope).
   7. Fail closed at limits/unknown: `holds` (missing `recorded_usage_event_keys` raises an explicit behavioral `AssertionError` expecting an identity-scoped `set`).
   8. What actually left and to whom: `not applicable` (test suite and §7 evidence receipt).
   9. World outside daemon: `holds` (executes inside `tempfile.TemporaryDirectory()`).
   10. Evidence and oracles: `fixed here` (`14 failed` on `9ff7e24`, `4 failed` on `be9cf5d`, `6 failed` on `8cef9b6` — all pure behavioral assertions, zero `AttributeError`s).
   11. Document agrees with itself: `fixed here` (§7 RED prose, exact commands, and pinned node lists align 1-to-1).

#### Stage-2 Round-12 M1 (Lens 10, 11: Audit and reconcile all §7 summary rows against `EXPECTED_FAILURES` and JUnit XML payloads)
1. **Invariant:** Every summary row in §7 describing a mutation kill must match the exact node count, failing node IDs, and observed assertion or exception in `EXPECTED_FAILURES` without drifting from the verified XML harness.
2. **Sibling sweep:** Audited all `101` `MUTANTS` / `EXPECTED_FAILURES` entries and every corresponding summary bullet `1..101` in §7 of `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md`: corrected `#55` (`drop_project_reuse_ack_increment`) from the stale ranking-tuple description to `AssertionError: assert 0 == 1` on `assert q_store.skills[low_v1.ref].reuse_read_ack_count == 1`, fixed all other neighboring discrepancies caught during full audit (`#21`, `#28`, `#31`, `#35`, `#36`, `#37`, `#38`, `#59`, `#69`), updated `#92` (`fail_open_at_wrapper_nesting_limit`) to the linear HTML-nesting guard (`open_depth > _MAX_WRAPPER_PASSES`), added `#93..#101`, updated total counts (`101` mutants, `228` individual node checks), and synchronized SHA-256 digests and suite totals (`198` tests) across §1, §6, and §7 (fixed here).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (documentation summary reconciliation against verified JUnit XML harness).
   2. Restore, rollback, migration: `not applicable` (§7 summary bullet corrections and mutant additions).
   3. Old binaries/data, version fences: `holds` (historical dated `git show` receipts stay explicitly pinned by baseline SHA).
   4. Every path to same invariant: `fixed here` (all `101` summary lines audited programmatically against `EXPECTED_FAILURES` and extracted XML runner execution).
   5. Concurrency, shutdown, cutoffs: `not applicable` (static markdown documentation & sequential verification runner).
   6. Authority, identity, scope: `holds` (strictly scoped to `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md` + Stream C owned files).
   7. Fail closed at limits/unknown: `holds` (`EXPECTED_FAILURES` mismatch, wrong count, or unexpected token exits `1` in `_verify_call_failures`).
   8. What actually left and to whom: `not applicable` (internal review evidence note).
   9. World outside daemon: `not applicable` (no external side effects).
   10. Evidence and oracles: `fixed here` (`101/101 [KILLED]` directly from the extracted §7 `sp4-4-mutation-runner` across all `228` node checks).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 hashes/REDs/embedded runner/bullets `1..101`, and §8 notes agree 100%).

### Stage-2 Round-13 Fix Notes (`@codex-reviewer` `#156`: Imp #1–#5, M1)

#### Stage-2 Round-13 Imp #1 (Lens 4, 7, 10: Lazy blockquote continuations & fenced code info strings in `_iter_inline_blocks`)
1. **Invariant:** Structural Markdown line splitting must follow CommonMark container continuation rules and retain fence metadata lines so neither lazy cross-line paragraphs nor annotated code fence headers evade block extraction.
2. **Sibling sweep:** Audited `_iter_inline_blocks`, `_FENCE_RE`, `_is_setext_or_hr`, `_QUOTE_PREFIX_RE`, and `_LIST_START_RE` in `tests/support/sp4_promotion_fixtures.py`: tracked fenced code blocks (`open_fence = (marker[0], len(marker), q_depth)`) honoring CommonMark backtick-info inline exclusion while feeding non-empty fence `info` strings (` ```text ... `, `~~~bash ... `) into scanned `blocks` (fixed here); allowed lazy blockquote continuations (`q_depth < cur_quote_depth` when `current` is non-empty and not structural: not ATX, Setext/HR, or list start) while flushing on deeper quotes (`q_depth > cur_quote_depth`), structural lines, blank lines, and fence closures (fixed here); checked ATX headings, Setext underlines, thematic breaks, and indented lists across `checklist.md`, `examples.md`, and accompanying resources (`holds`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure in-memory block extraction prior to gate commit).
   2. Restore, rollback, migration: `not applicable` (stateless Markdown/HTML block scanner).
   3. Old binaries/data, version fences: `holds` (historical R10/R11/R12/R13 RED checks prove clean regression coverage against earlier fixture commits).
   4. Every path to same invariant: `fixed here` (all batch promotion, variant merge approval, and default switch gates share `check_project_content` -> `_iter_inline_blocks`).
   5. Concurrency, shutdown, cutoffs: `not applicable` (pure synchronous string scan).
   6. Authority, identity, scope: `holds` (strictly blocks project-specific / secret tokens across promotion, merge, and default gates).
   7. Fail closed at limits/unknown: `fixed here` (fence info strings and lazy blockquote continuations reject embedded POSIX paths instead of dropping or splitting them mid-wrapper).
   8. What actually left and to whom: `holds` (rejected content aborts before mutating shared owner scope).
   9. World outside daemon: `not applicable` (no filesystem or process I/O during content inspection).
   10. Evidence and oracles: `fixed here` (`drop_lazy_blockquote_continuation` `3` nodes and `drop_fence_info_string_scan` `3` nodes killed via JUnit XML runner; `blockquote_depth_change`, `blockquote_nested_list`, and `fence_info_isolated` pass across all `3` gates).
   11. Document agrees with itself: `holds` (§1, §6, and §7 match `_iter_inline_blocks` behavior).

#### Stage-2 Round-13 Imp #2 (Lens 4, 7: Linear quote-aware HTML tag header scanning & complete 14-element HTML5 void tag set)
1. **Invariant:** HTML tag header extraction must respect quoted attribute values deterministically and classify every standard void element uniformly so neither quoted angle brackets inside attributes nor normal form/media void elements break HTML balance or inflate wrapper depth.
2. **Sibling sweep:** Replaced `_HTML_TAG_OR_ANGLE_RE` with `_HTML_TAG_START_RE` + linear `O(N)` quote-aware `_find_html_tag_end(text, start, last_gt, unclosed_quotes)` ignoring `>` and `<` inside matched `'...'` / `"..."` attribute strings while guarding against repeated scans of unclosed quotes (fixed here); expanded `_HTML_VOID_TAGS` (and `_HTML_BLOCK_OR_VOID_TAGS`) to all `14` HTML5 void elements (`area`, `base`, `br`, `col`, `embed`, `hr`, `img`, `input`, `link`, `meta`, `param`, `source`, `track`, `wbr`, fixed here); checked `<!--...-->` comment extraction and `_has_raw_abs_posix(attrs)` across both quoted and unquoted attributes (`holds`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure HTML header lexing helper).
   2. Restore, rollback, migration: `not applicable` (stateless HTML header scanner).
   3. Old binaries/data, version fences: `holds` (backward compatible with all valid HTML4/HTML5 inline and void markup).
   4. Every path to same invariant: `fixed here` (all HTML snippets across batch, merge, default switch, and accompanying resources pass through `_find_html_tag_end`).
   5. Concurrency, shutdown, cutoffs: `fixed here` (`last_gt` and `unclosed_quotes` keep malformed header scanning bounded to `O(N)`).
   6. Authority, identity, scope: `holds` (`<a title=">" href=/builds/cache/>docs</a>`, `<a title='>' href='/build-cache'>docs</a>`, and `<a title="<" href=/builds/cache/>docs</a>` remain blocked before promotion).
   7. Fail closed at limits/unknown: `fixed here` (unquoted and quoted attribute values are both extracted and checked via `_has_raw_abs_posix`).
   8. What actually left and to whom: `holds` (quoted attributes cannot mask downstream attribute absolute paths).
   9. World outside daemon: `not applicable` (in-memory string scan only).
   10. Evidence and oracles: `fixed here` (`drop_quoted_gt_in_html_tag_scanner` `1` node, `drop_html_attr_posix_scan` `3` nodes, and `shrink_html_void_tags_to_minimal_four` `3` nodes killed cleanly).
   11. Document agrees with itself: `holds` (§1, §6, and §7 accurately enumerate all 14 void tags and quoted-angle cases).

#### Stage-2 Round-13 Imp #3 (Lens 4, 5, 10: Unified boundary-preserving HTML/Markdown wrapper parser in `_peel_markdown_and_boundaries` & `_strip_tags_and_scan_attrs`)
1. **Invariant:** Stripping nested inline markup wrappers must peel Markdown and HTML layers symmetrically while preserving each token's immediate left and right boundary context so outer delimiters neither create phantom boundary violations on clean prose nor erase boundaries adjacent to forbidden paths.
2. **Sibling sweep:** Simplified multi-pass delimiter/HTML stripping in `tests/support/sp4_promotion_fixtures.py` into `_peel_markdown_and_boundaries(cur)` and unified `_strip_tags_and_scan_attrs(block, sep_before, sep_after)` bounded inside `_block_has_abs_posix_path` up to `_MAX_WRAPPER_PASSES`: preserved per-character `sep_before`/`sep_after` boundary state across peeled HTML/Markdown deletions, switched inline opening-tag immediate-path check to context-aware `lt in sep_before` (allowing `docs<em>/runbook.md</em>` cleanly while failing closed on `<em>/builds/cache/</em>(note)`, `Check **a**<b>/builds/cache/</b>`, and `<em>a</em><b>/builds/cache/</b>`, fixed here), added `<!--...-->` comment extraction + `_has_raw_abs_posix(...)` + `" "` padding (fixed here), and added `>` to `pre_chars` and `<` to `post_chars` of `_PAIRED_INLINE_SPECS` so `**/builds/cache/**<em>next</em>`, `<em>**/builds/cache/**</em>next`, and `<em>docs</em>**/builds/cache/**` peel cleanly (`tests/integration/test_sp4_skill_promotion.py` expanded, fixed here).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure in-memory wrapper normalization).
   2. Restore, rollback, migration: `not applicable` (no persistent schema or state mutation).
   3. Old binaries/data, version fences: `holds` (legacy fixture snapshots `9ff7e24`, `be9cf5d`, `8cef9b6`, and `f966437` fail purely behaviorally against updated tests).
   4. Every path to same invariant: `fixed here` (batch promotion, variant merge, default switch, and accompanying resources invoke `_block_has_abs_posix_path`).
   5. Concurrency, shutdown, cutoffs: `fixed here` (iterative peeling capped at `_MAX_WRAPPER_PASSES = 6` failing closed above limit).
   6. Authority, identity, scope: `holds` (prevents bypasses combining Markdown emphasis, HTML inline tags, and HTML comments).
   7. Fail closed at limits/unknown: `fixed here` (`<em>/builds/cache/</em>(note)`, `Check **a**<b>/builds/cache/</b>`, `<em>a</em><b>/builds/cache/</b>`, `**/builds/cache/**<em>next</em>`, `<!--/builds/cache/-->`, and depth-7 nested HTML all fail closed).
   8. What actually left and to whom: `holds` (`docs<em>/runbook.md</em>` passes while path leaks behind adjacent HTML/Markdown fail closed).
   9. World outside daemon: `not applicable` (pure string transformation inside memory).
   10. Evidence and oracles: `fixed here` (`drop_markdown_html_boundary_punctuation` `2` nodes, `restore_unconditional_inline_tag_start_posix_check` `3` nodes, `drop_html_comment_posix_scan` `1` node, `drop_inline_tag_open_start_posix_check` `1` node, and `drop_markdown_emphasis_angle_path_regex` `46` nodes killed cleanly).
   11. Document agrees with itself: `holds` (§1, §6, and §7 bullets align verbatim).

#### Stage-2 Round-13 Imp #4 (Lens 5, 7, 10: Eliminate quadratic regex backtracking in line-structure and HTML-header scanners)
1. **Invariant:** Lexical scanners in validation gates must execute in deterministic linear `O(N)` worst-case time on both matching and nonmatching inputs so pathological inputs cannot stall CPU execution.
2. **Sibling sweep:** Audited every regex and loop in `tests/support/sp4_promotion_fixtures.py`: replaced backtracking `_SETEXT_OR_HR_RE` with deterministic `O(N)` character check `_is_setext_or_hr(line)` (fixed here); replaced backtracking `_HTML_TAG_OR_ANGLE_RE` with `_HTML_TAG_START_RE` + bounded linear scan `_find_html_tag_end(text, start, last_gt, unclosed_quotes)` sharing precomputed `last_gt` and `unclosed_quotes` so unclosed HTML headers and mismatched quotes never re-scan trailing text (`O(N)` worst case, fixed here); audited `_ABS_WIN_PATH_RE`, `_UNC_PATH_RE`, `_ABS_POSIX_MULTI_RE`, `_ABS_POSIX_ROOT_RE`, `_PAIRED_INLINE_SPECS`, `_FENCE_RE`, `_QUOTE_PREFIX_RE`, and `_LIST_START_RE` (single linear scan without nested quantifiers — holds); added `test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs` across `8` matching & nonmatching stress cases (`elapsed < 0.25s`, fixed here).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (deterministic algorithmic complexity fix).
   2. Restore, rollback, migration: `not applicable` (no storage format changes).
   3. Old binaries/data, version fences: `fixed here` (`f966437` baseline fails `4` nonmatching scaling assertions cleanly without `AttributeError`).
   4. Every path to same invariant: `fixed here` (all `check_project_content` paths share `_is_setext_or_hr` and `_find_html_tag_end`).
   5. Concurrency, shutdown, cutoffs: `fixed here` (`8` scaling stress cases pass `< 0.25s` under both matching and adversarial nonmatching inputs).
   6. Authority, identity, scope: `holds` (complexity fix preserves identical accept/reject semantics across all callers).
   7. Fail closed at limits/unknown: `holds` (nested HTML cap `_MAX_WRAPPER_PASSES = 6` continues to fail closed cleanly).
   8. What actually left and to whom: `not applicable` (CPU scaling property inside fixture gate).
   9. World outside daemon: `not applicable` (no external I/O or subprocesses in scanner).
   10. Evidence and oracles: `fixed here` (`use_backtracking_setext_hr_regex` `2` nodes and `use_backtracking_html_tag_regex` `1` node killed cleanly by timing oracle `< 0.25s`).
   11. Document agrees with itself: `holds` (§1, §6, and §7 summarize all `8` scaling tests and `2` scaling mutants).

#### Stage-2 Round-13 Imp #5 (Lens 4, 10: Pure behavioral lock checks in `test_capture_state_...` & per-gate parametrization)
1. **Invariant:** Automated verification tests must establish invariants strictly via observable store/protocol transitions and isolate multi-gate assertions into individual parameterized cases so internal attribute changes cannot break tests and failures identify exact broken cases.
2. **Sibling sweep:** Removed `isinstance(getattr(store, "recorded_usage_event_keys", None), set)` from `test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` (`tests/integration/test_sp4_skill_promotion.py`), replacing it with a purely behavioral `local_file` -> `mcp_delivery` replay check (`evaluate_default_switch` stays ineligible + `assert_promotion_state_unchanged`, fixed here); parametrized clean structural/HTML cases into `test_project_content_gate_allows_markdown_and_html_clean_blocks` across `gate in ("batch", "merge", "default_switch")` via shared `_run_clean_content_through_gate` (`24` nodes, fixed here); parametrized `test_approve_merge_and_default_switch_block_numeric_and_backtick_paths` across `gate in ("approve_merge", "apply_default_switch")` (`14 x 2 = 28` nodes, fixed here); audited all remaining tests in `tests/integration/test_sp4_skill_promotion.py` (`test_usage_event_id_dedup_...` and `PromotionStateSnapshot` field diffing already purely behavioral — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (test suite structure & observable assertion design).
   2. Restore, rollback, migration: `not applicable` (test harness cleanup only).
   3. Old binaries/data, version fences: `fixed here` (all `4` retained git history REDs `9ff7e24`, `be9cf5d`, `8cef9b6`, and `f966437` fail `100%` behaviorally with `has_AttributeError: False`).
   4. Every path to same invariant: `fixed here` (`batch`, `merge`, and `default_switch` gates fail in separate isolated nodes via parametrization).
   5. Concurrency, shutdown, cutoffs: `not applicable` (sequential test parameterization).
   6. Authority, identity, scope: `holds` (all changes remain strictly inside Stream C owned files).
   7. Fail closed at limits/unknown: `holds` (mutation runner `_verify_call_failures` enforces exact expected failing node ID sets across parametrized cases).
   8. What actually left and to whom: `not applicable` (test suite assertions only).
   9. World outside daemon: `not applicable` (in-memory store tests only).
   10. Evidence and oracles: `fixed here` (every clean-block and wrapper-path gate mutant hits isolated parametrized call failures cleanly).
   11. Document agrees with itself: `holds` (§6 and §7 node counts reflect exact parametrized test collection `264 + 9 = 273`).

#### Stage-2 Round-13 M1 (Lens 10, 11: Correct Round-12 Imp #2 trailing-lookahead statement & reconcile §1/§6/§7/§8 docs & `110`-mutant parity)
1. **Invariant:** Technical verification notes, lookahead boundary descriptions, and embedded mutation inventories must match the exact source regexes, test counts, and JUnit XML results without overclaiming or factual drift.
2. **Sibling sweep:** Corrected Round-12 Imp #2 sibling sweep in `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md` removing the inaccurate claim that `>` was added to `_ABS_POSIX_MULTI_RE`/`_ABS_POSIX_ROOT_RE` trailing lookaheads (`tests/support/sp4_promotion_fixtures.py:79-84`, fixed here); reconciled §1, §6, §7 SHA-256 digests (`pyproject.toml`, `tests/support/sp4_promotion_fixtures.py`, `tests/integration/test_sp4_skill_promotion.py`), reproducible R10/R11/R12/R13 behavioral RED node lists (`0` `AttributeError`s), Py `3.14.3` & `3.11.9` exact suite totals (`273 passed` = `264 + 9`), embedded `110`-mutant / `289`-assertion `sp4-4-mutation-runner`, and all §7 summary bullets `1..110` (`EXPECTED_FAILURES` 1-to-1 parity, fixed here); audited earlier Stage-1 and Stage-2 Round-1 through Round-12 Fix Notes for `_ABS_POSIX_*` lookahead accuracy (`holds`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (documentation and embedded runner synchronization).
   2. Restore, rollback, migration: `not applicable` (documentation parity reconciliation).
   3. Old binaries/data, version fences: `holds` (historical Round-10/11/12/13 RED snapshots stay pinned by commit SHA).
   4. Every path to same invariant: `fixed here` (automated doc audit verifies `102` Fix Notes, `0` bare `not applicable`, `0` host leaks, `110` summary bullets, and `110/110` runner parity).
   5. Concurrency, shutdown, cutoffs: `not applicable` (static documentation note).
   6. Authority, identity, scope: `holds` (only owned doc file modified alongside owned fixture and test files).
   7. Fail closed at limits/unknown: `holds` (`_verify_call_failures` exits `1` on any missing/extra failing node or token mismatch).
   8. What actually left and to whom: `not applicable` (internal review verification record).
   9. World outside daemon: `not applicable` (embedded runner executes strictly inside `tempfile.TemporaryDirectory()`).
   10. Evidence and oracles: `fixed here` (`110/110 [KILLED]` at Stage-2 Round-13 across all `289` node assertions; updated to `116/116 [KILLED]` / `353` node assertions at Round-14).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 hashes/REDs/embedded runner/bullets `1..116`, and §8 Fix Notes agree 100%).

### Stage-2 Round-14 Fix Notes (`@reviewer` `#161`: Findings #1–#3)

#### Stage-2 Round-14 Finding #1 (Lens 4, 7, 10: Recursive wrapper peeling inside HTML comments & parsed attribute values with void-tag unquoted-slash safety)
1. **Invariant:** Every embedded content region extracted during markup scanning (HTML comment bodies and parsed HTML attribute values) must undergo the same depth-bounded recursive delimiter peeling and POSIX path check as visible prose without truncating unquoted attribute values.
2. **Sibling sweep:** Audited every raw-only call site inside `_strip_tags_and_scan_attrs` (`tests/support/sp4_promotion_fixtures.py`): updated `<!--...-->` comment inspection to invoke `_has_abs_posix_path(block[lt + 4 : end_c], _depth=_depth + 1)` with shared `_MAX_WRAPPER_PASSES = 6` fail-closed depth cap, added linear `O(N)` `_extract_html_attr_values(attrs)` + `_html_attrs_have_abs_posix(attrs, *, _depth: int)` to peel Markdown/HTML wrappers inside both quoted and unquoted HTML attributes, threaded `_depth: int = 0` cleanly through `_has_abs_posix_path`, `_block_has_abs_posix_path`, and `_strip_tags_and_scan_attrs`, and omitted `tag in _HTML_VOID_TAGS` from `self_close` trailing-slash stripping (`<input value=/etc/>docs`) while preserving `<.../>` opening-tag depth balance for void tags (fixed here); audited fenced code blocks, blockquotes, list items, inline tag boundaries, and `check_project_content` (`res.name` + `PrivacyFilter` — all share `_has_abs_posix_path` or plain-text path checks, holds); and added negative & clean tests across `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `test_project_content_gate_allows_markdown_and_html_clean_blocks` (`comment_and_attr_clean_wrappers`), and `test_approve_merge_and_default_switch_block_numeric_and_backtick_paths` (`wrap_comment_md`, `wrap_attr_angle`) plus `drop_html_comment_wrapper_peeling` and `drop_html_attr_wrapper_peeling` mutants.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (stateless pre-commit lexical check before store mutation).
   2. Restore, rollback, migration: `not applicable` (in-memory string normalization without schema or migration changes).
   3. Old binaries/data, version fences: `holds` (existing valid relative comments/attributes like `<!-- docs/runbook.md -->` and `<a title="builds/cache/">docs</a>` pass across all gates).
   4. Every path to same invariant: `fixed here` (HTML comments, quoted/unquoted attributes, Markdown emphasis, and fenced info strings share `_has_abs_posix_path(..., _depth=...)` across batch, merge, and default-switch gates).
   5. Concurrency, shutdown, cutoffs: `holds` (`_depth > _MAX_WRAPPER_PASSES` enforces bounded nesting even through nested comments/attributes).
   6. Authority, identity, scope: `holds` (prevents `PROJECT -> OWNER` leaks hidden inside HTML comments or attributes from passing promotion).
   7. Fail closed at limits/unknown: `fixed here` (exceeding `_MAX_WRAPPER_PASSES` inside nested comment/attribute payloads fails closed with `INVALID_INPUT`).
   8. What actually left and to whom: `fixed here` (cleaned comments/attributes promote cleanly while POSIX roots reject `project_content_rejected:<file>:absolute_path` / `privacy_filter_redacted`).
   9. World outside daemon: `not applicable` (pure in-memory text inspection without file/network I/O).
   10. Evidence and oracles: `fixed here` (`27114c0` Round-14 RED fails all `9` new comment/attr cases + `wrap_comment_md`/`wrap_attr_angle`, and `drop_html_comment_wrapper_peeling` & `drop_html_attr_wrapper_peeling` mutants killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 RED/bullets, and §8 updated consistently).

#### Stage-2 Round-14 Finding #2 (Lens 4, 7, 8: Embedded-tag unclosed-quote guard in `_find_html_tag_end` & trailing `<>` boundary in `_ABS_POSIX_*` regexes — superseded by Stage-2 Round-15 Imp #2 & M1)
1. **Invariant:** An unclosed attribute quote inside a malformed HTML tag header must not hijack quotes inside a subsequent tag header to hide trailing attributes, and trailing angle delimiters (`<`/`>`) must terminate absolute-POSIX token boundaries consistently across unquoted markup and prose.
2. **Sibling sweep:** Audited `_find_html_tag_end`, `_ABS_POSIX_MULTI_RE`, `_ABS_POSIX_ROOT_RE`, `_ABS_WIN_PATH_RE`, `_UNC_PATH_RE`, and `_PAIRED_INLINE_SPECS` in `tests/support/sp4_promotion_fixtures.py`: added `<>` to the trailing boundary lookahead of `_ABS_POSIX_MULTI_RE` and `_ABS_POSIX_ROOT_RE` (`(?=$|[\s)\]}}\"'.,;!?`:<>])`) so unquoted `href=/builds/cache/>docs`, `href=/etc>docs`, and `See =/etc> here.` fail closed directly (`_ABS_POSIX_AT_START_MULTI_RE` and `_ABS_POSIX_AT_START_ROOT_RE` already enforce trailing boundary lookahead `(?=$|[\s)\]}}\"'.,;!?`:<])` for inline text immediately before a closing `<tag>` — holds; reconciled in Stage-2 Round-15 M1); updated `_find_html_tag_end` with a provisional embedded-tag heuristic later removed cleanly in Stage-2 Round-15 Imp #2 because trailing `<>` boundaries + `_html_attrs_have_abs_posix` already fail closed on malformed cross-tag quotes without breaking valid `<a title="example <b attr=">docs</a>` attributes; audited `_ABS_WIN_PATH_RE`/`_UNC_PATH_RE` (`[^\s\"'`]+` — waits for confirmation if Windows paths ever need `>` trimming, note recorded cleanly, holds for current POSIX invariant); and added `6` unclosed-quote cross-tag negative cases, `3` unquoted-`>` negative cases, `angle_gt_and_quote_clean` clean twin (`3` gate nodes), and `wrap_unclosed_quote_tag` / `wrap_unquoted_gt` (`4` gate nodes) plus `drop_trailing_gt_in_abs_posix_regex` mutant.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read-only regex and scanner boundary logic before transaction commit).
   2. Restore, rollback, migration: `not applicable` (no durable state or migration layout involved).
   3. Old binaries/data, version fences: `fixed here` (clean `<a title="> <b>">` and `<a title="x <img title=">" src=docs/rel/>` patterns preserve clean pass behavior alongside all prior HTML5 void-tag cases).
   4. Every path to same invariant: `fixed here` (`_find_html_tag_end`, `_ABS_POSIX_MULTI_RE`, and `_ABS_POSIX_ROOT_RE` protect plain prose, attributes, comments, and fallback angle unwrapping across all promotion/merge/default-switch gates).
   5. Concurrency, shutdown, cutoffs: `holds` (`O(1)` per-character flag transitions inside existing `O(N)` bounded loop).
   6. Authority, identity, scope: `holds` (blocks malformed `<a title="x <b title=">" href=/abs/>` and unquoted `href=/abs/>` smuggling into `OWNER` scope).
   7. Fail closed at limits/unknown: `fixed here` (ambiguous cross-tag unclosed quotes bail (`return None`), exposing real tags like `href=/builds/cache/>` and `href=/etc>` to strict POSIX detection).
   8. What actually left and to whom: `fixed here` (`angle_gt_and_quote_clean` passes with `()` across batch/merge/default switch while cross-tag quoted leaks fail `INVALID_INPUT`).
   9. World outside daemon: `not applicable` (in-memory parser scan).
   10. Evidence and oracles: `fixed here` (`27114c0` RED hits all `9` new negative cases + `3` clean nodes + `4` merge/default-switch nodes, and `drop_unclosed_quote_embedded_tag_guard`, `drop_quoted_gt_in_html_tag_scanner`, & `drop_trailing_gt_in_abs_posix_regex` mutants killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7, and §8 match exact source lookaheads `<>` and scanner flags verbatim).

#### Stage-2 Round-14 Finding #3 (Lens 5, 7, 10: Bounded `O(N)` HTML comment/angle-fallback scans, fast paths, & docs/mutation reconciliation)
1. **Invariant:** Every failure/fallback path inside HTML and Markdown content scanning must preserve strict linear `O(N)` worst-case runtime (never rescanning trailing text across repeated unclosed tokens), and documentation counts/runner parity must match clean verification runs identically.
2. **Sibling sweep:** Audited every `.find(...)` and character loop in `tests/support/sp4_promotion_fixtures.py`: precomputed `last_comment_end = block.rfind("-->")` inside `_strip_tags_and_scan_attrs` and bounded comment searches to `block.find("-->", lt + 4, last_comment_end + 3)` when `last_comment_end != -1 and lt + 4 <= last_comment_end`; bounded fallback angle-bracket scanning by computing `next_lt = block.find("<", lt + 1, search_end)` (`search_end = min(text_len, last_gt + 1)`) BEFORE `gt = block.find(">", lt + 1, next_lt if next_lt != -1 else search_end)` so repeated unclosed `<!--...>` / `<1...>` / `<a ...>` tokens scan each slice once in `O(N)`; added fast paths `if "/" not in text: return False` (`_has_raw_abs_posix`), `if adj_char not in cur: return False` (`_mask_balanced_inline_pairs`), and `if not md_changed:` `<` index scan (`_peel_markdown_and_boundaries`) eliminating unneeded `3.6 MB` per-char copies; verified `_find_html_tag_end` (`last_gt`, `unclosed_quotes`), `_extract_html_attr_values` (`close_q` skips cleanly per quote), `_iter_inline_blocks`, and `_is_setext_or_hr` (all strict `O(N)` — holds); added `7` `test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs` cases, `4` large-HTML scaling-ratio assertions in `test_project_content_gate_linear_scaling_ratio_on_large_html_inputs` (`n_small=2000` vs `n_large=20000`), `drop_last_comment_end_bound` & `drop_next_lt_bound_in_angle_scan` mutants; and reconciled §1/§6/§7/§8 (`320` tests, SHA-256 digests, `R10`–`R14` behavioral REDs, `116`-mutant / `353`-assertion runner & bullets `1..116`, `105` Fix Notes).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read-only scanner complexity and documentation reconciliation).
   2. Restore, rollback, migration: `not applicable` (stateless string scan + docs sync).
   3. Old binaries/data, version fences: `fixed here` (for the Round-14 `311`-test suite, all `5` pinned historical RED baselines `9ff7e24`, `be9cf5d`, `8cef9b6`, `f966437`, & `27114c0` ran cleanly with `has_AttributeError: False` — note Stage-2 Round-15 `#176` `Imp #4` subsequently added a direct `recorded_usage_event_keys` snapshot check that raises `1` historical `AttributeError` against `9ff7e24` while keeping `be9cf5d`, `8cef9b6`, `f966437`, `27114c0`, `8887890`, and `f2967b7` strictly behavioral; note `9ff7e24`/`f966437` linear `3.6 MB` borderline behavior documented explicitly).
   4. Every path to same invariant: `fixed here` (comment scans, tag-header scans, angle fallbacks, fast paths, and Markdown pairing all satisfy strict `O(N)` complexity bounds across every `check_project_content` caller).
   5. Concurrency, shutdown, cutoffs: `fixed here` (`2.78s–7.83s` quadratic pathologies on `27114c0` drop below `< 0.15s` in `HEAD`, passing `< 0.70s` and linear-ratio bounds cleanly).
   6. Authority, identity, scope: `holds` (only owned `tests/` & `docs/` files touched; zero `src/` edits).
   7. Fail closed at limits/unknown: `fixed here` (unbounded tail scans fail scaling ratio / `< 0.70s` assertions in `test_project_content_gate_linear_scaling_ratio_on_large_html_inputs`, killing `drop_last_comment_end_bound` & `drop_next_lt_bound_in_angle_scan`).
   8. What actually left and to whom: `not applicable` (bounded CPU complexity and internal documentation parity).
   9. World outside daemon: `not applicable` (temp-dir mutation harness & in-memory scanner only).
   10. Evidence and oracles: `fixed here` (`320 passed` on Py `3.14.3` & `3.11.9`, `116/116 [KILLED]` across `353` individual node assertions via extracted §7 `sp4-4-mutation-runner`, and automated doc audit passed cleanly).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 hashes/REDs/embedded `116`-mutant runner/bullets `1..116`, and §8 `105` Fix Notes match 1-to-1).

### Stage-2 Round-15 Fix Notes (`@codex-reviewer` `#176`: Imp #1–#4, M1)

#### Stage-2 Round-15 Imp #1 (Lens 4, 7, 10: Multi-line fenced code body accumulation and interleaved container prefix stripping in `_iter_inline_blocks`)
1. **Invariant:** Lexical block segmentation in project-content gates must strip container markers (`>`, list prefixes) consistently across opening, interior, blank, and closing lines of delimited blocks and buffer interior lines together so inline wrapper syntax spanning lines cannot evade detection.
2. **Sibling sweep:** Audited every line-prefix regex (`_QUOTE_PREFIX_RE`, `_ATX_HEADING_RE`, `_LIST_START_RE`, `_FENCE_RE`) and block loop in `tests/support/sp4_promotion_fixtures.py`: removed leading `^` anchors so patterns match at any scan offset (`re.Pattern.match` without `^`), extracted `_strip_container_prefixes(raw_line)` to peel arbitrarily interleaved `>` and list markers linearly while computing `prefix_indent = max(0, pos - quote_end)`, tracked `open_fence = (f_char, f_len, f_q, f_max_indent)` with `f_max_indent = prefix_indent + marker_indent + 3 if had_list else 3` (`_iter_inline_blocks`), buffered non-blank fence body lines with `current.append(fence_line)` instead of per-line flushing, flushed cleanly on matching closing fences within `f_max_indent`, blank lines, `q_depth < f_q`, and EOF (fixed here); audited Setext/HR underline scanning `_is_setext_or_hr(line)` (runs after `_strip_container_prefixes`, handling list/quote-nested headers & `# Check **/file.md` — holds); audited HTML comment multi-line accumulation & `_block_has_abs_posix_path` (`_strip_tags_and_scan_attrs` already operates on full `\n`-joined blocks — holds); and added `7` negative fence/list/blockquote cases (`test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`), list-nested clean fence coverage (`nested_inline_html_and_list_fence_clean`), `list_quote_prefix_stress` scaling case, `wrap_fence_multiline` / `wrap_list_fence_info` / `wrap_list_fence_multiline` merge/default-switch cases (`6` gate nodes), plus `flush_on_every_fence_body_line`, `drop_list_prefix_stripping_before_fence`, and `shrink_list_fence_closing_indent` mutants.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (stateless pre-commit lexical block splitter executing prior to store writes).
   2. Restore, rollback, migration: `not applicable` (in-memory string normalization without persisted storage layout changes).
   3. Old binaries/data, version fences: `fixed here` (all `8887890` legacy fence failures are caught purely behaviorally by the new multi-line and list-nested fence tests).
   4. Every path to same invariant: `fixed here` (`_iter_inline_blocks` and `_strip_container_prefixes` gate every batch promotion, variant merge, default switch, and accompanying resource check).
   5. Concurrency, shutdown, cutoffs: `fixed here` (`list_quote_prefix_stress` verifies `O(N)` container stripping `< 0.25s` under 4,000 interleaved prefixes).
   6. Authority, identity, scope: `holds` (blocks `PROJECT -> OWNER` path leaks split across lines inside top-level or list/blockquote fenced code blocks).
   7. Fail closed at limits/unknown: `fixed here` (over-indented fake closing fences `> f_max_indent` stay buffered as body lines, and unclosed fences flush cleanly at EOF).
   8. What actually left and to whom: `fixed here` (`nested_inline_html_and_list_fence_clean` passes cleanly across batch/merge/default switch while multi-line/list fence leaks reject `INVALID_INPUT`).
   9. World outside daemon: `not applicable` (pure in-memory text inspection without network or file I/O).
   10. Evidence and oracles: `fixed here` (`8887890` RED fails all `7` new negative fence cases + `4` merge/default-switch fence nodes + `3` clean nodes, and `flush_on_every_fence_body_line`, `drop_list_prefix_stripping_before_fence`, `shrink_list_fence_closing_indent` mutants killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 RED/bullets `#59, #69, #103, #113, #117, #118`, and §8 match identically).

#### Stage-2 Round-15 Imp #2 (Lens 4, 7, 8: Remove provisional cross-tag heuristic in `_find_html_tag_end` in favor of HTML5 quote matching & trailing `<>` boundaries)
1. **Invariant:** Quoted HTML attribute scanning must terminate attributes only at matching HTML delimiter quotes, leaving cross-tag delimiter anomalies to subsequent unquoted attribute and boundary path checks rather than guessing at embedded syntax mid-attribute.
2. **Sibling sweep:** Audited `_find_html_tag_end`, `_extract_html_attr_values`, `_html_attrs_have_abs_posix`, `_strip_tags_and_scan_attrs`, and `_ABS_POSIX_*_RE` in `tests/support/sp4_promotion_fixtures.py`: removed the provisional `seen_embedded_tag` and `saw_eq_ws` heuristic inside `_find_html_tag_end` so valid HTML5 closed attribute strings such as `<a title="example <b attr=">docs</a>`, `<a title='example <b attr='>docs</a>`, `<a title="example <b attr=" alt="x=">docs</a>`, and `Click <a title="example <b attr=">see "docs"</a>` close cleanly on their matching quote without leaving unmatched `</a>` tags to manufacture false-positive `" /a "` root paths (fixed here); audited cross-tag malformed smuggling such as `<a title="x <b title=">" href=/builds/cache/>docs</a>` and `<a title="x <b title=">" href="<!--**/builds/cache/**-->">docs</a>` (trailing `<>` in `_ABS_POSIX_MULTI_RE`/`_ABS_POSIX_ROOT_RE` plus `_html_attrs_have_abs_posix` catch every leaked/unquoted/commented path directly — holds, verified by all `9` negative nodes failing on `drop_trailing_gt_in_abs_posix_regex` and extra negative cases in `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`); audited `_extract_html_attr_values` (clean linear HTML5 quote pairing — holds); updated `angle_gt_and_quote_clean` and replaced the deleted `drop_unclosed_quote_embedded_tag_guard` mutant cleanly.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (read-only HTML tag header delimiter scanner before transaction writes).
   2. Restore, rollback, migration: `not applicable` (stateless lexical helper without persisted state).
   3. Old binaries/data, version fences: `fixed here` (`8887890` falsely rejected `angle_gt_and_quote_clean` across all `3` gates while current HEAD passes cleanly).
   4. Every path to same invariant: `fixed here` (`_find_html_tag_end` serves all HTML tag stripping across visible prose, comments, and attributes).
   5. Concurrency, shutdown, cutoffs: `holds` (simpler `O(N)` single-pass loop bounded by `last_gt` and `unclosed_quotes`, preserving `< 0.25s` & linear scaling ratios).
   6. Authority, identity, scope: `holds` (unclosed-quote cross-tag leaks like `href=/builds/cache/` and `href="<!--**/builds/cache/**-->"` remain blocked from `OWNER` promotion).
   7. Fail closed at limits/unknown: `holds` (genuinely unclosed quotes record into `unclosed_quotes` and return `None`, falling back safely to bounded `<...>` scanning).
   8. What actually left and to whom: `fixed here` (`angle_gt_and_quote_clean` promotes cleanly across batch/merge/default switch with `()`, while cross-tag leaks fail `INVALID_INPUT`).
   9. World outside daemon: `not applicable` (pure in-memory text inspection).
   10. Evidence and oracles: `fixed here` (`8887890` RED fails `angle_gt_and_quote_clean-{batch,merge,default_switch}`, `3` new nested-attr negative cases fail closed cleanly, and `drop_quoted_gt_in_html_tag_scanner` + `drop_trailing_gt_in_abs_posix_regex` (`9` nodes) + `drop_html_comment_posix_scan` (`7` nodes) + `drop_html_comment_wrapper_peeling` (`8` nodes) killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 RED/runner/bullets `#59, #69, #104, #108, #111, #113, #114`, and §8 updated cleanly).

#### Stage-2 Round-15 Imp #3 (Lens 4, 7, 8: Propagate left-boundary separator state across nested inline opening tags while resetting on closing, self-closing, block, and void tags)
1. **Invariant:** Consecutive HTML tags stripped during prose normalization must propagate left-boundary separator state strictly across non-self-closing inline opening tags while resetting to separator state after closing, self-closing, block, and void elements.
2. **Sibling sweep:** Audited all boundary checks in `_peel_markdown_and_boundaries` and `_strip_tags_and_scan_attrs` (`tests/support/sp4_promotion_fixtures.py`): replaced the ad-hoc `cur[lt - 1] == '>'` check in `_peel_markdown_and_boundaries` (`lt == 0 or not (cur[lt - 1].isalnum() or cur[lt - 1] in "._-")`) so stripped tags do not inspect raw adjacent `>` characters without tag semantics, and introduced `prev_open_end`, `prev_open_sep`, and `prev_close_end` state inside `_strip_tags_and_scan_attrs`: an immediately abutting non-self-closing inline opening tag copies `prev_open_sep` (`docs<em><strong>/runbook.md</strong></em>` stays non-separator `False` while `Check **a**<em><b>/builds/cache/</b></em>` propagates `True`), whereas closing tags, self-closing inline tags (`docs<span/><b>/builds/cache/</b>`), block elements (`docs<div><b>/builds/cache/</b></div>`), and void elements (`docs<br><b>/builds/cache/</b>`, `docs<em><br>/builds/cache/</em>`) reset `prev_open_end = -1` and set `prev_close_end = gt + 1` so an immediately following opening tag receives `effective_sep_before = True` (`<!--...-->` already emits `" "` — holds) (fixed here); added `7` mixed nested/void/block/self-closing negative cases, clean `nested_inline_html_and_list_fence_clean` cases (`docs<em><strong>/runbook.md</strong></em>`, `docs<span><em><strong>/runbook.md</strong></em></span>`, `**docs<em><strong>/runbook.md</strong></em>**`, `docs<b></b>/runbook.md`, `docs/<br/>runbook.md`, `<em>docs</em><br/><em>sub/runbook.md</em>`), `repeated_empty_inline_tags_stress` scaling check, `wrap_mixed_nested_inline` merge/default-switch cases (`2` nodes), and `drop_nested_inline_tag_sep_propagation` + `drop_inline_void_block_reset_in_tag_chain` mutants.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory HTML tag stripping prior to store commit).
   2. Restore, rollback, migration: `not applicable` (no storage schema or state migration involved).
   3. Old binaries/data, version fences: `fixed here` (`8887890` falsely rejected clean nested inline tags in `nested_inline_html_and_list_fence_clean`).
   4. Every path to same invariant: `fixed here` (`_peel_markdown_and_boundaries` and `_strip_tags_and_scan_attrs` handle all nested Markdown+HTML boundary chains across batch, merge, and default-switch gates).
   5. Concurrency, shutdown, cutoffs: `fixed here` (`O(1)` integer offset/flag updates per tag; `repeated_empty_inline_tags_stress` passes `4,000` `<b></b>` tags `< 0.25s`, and `open_depth > _MAX_WRAPPER_PASSES` remains capped at `6`).
   6. Authority, identity, scope: `holds` (blocks path leaks hidden behind closing/void/block/self-closing HTML tags or preceded by spaces/Markdown delimiters).
   7. Fail closed at limits/unknown: `fixed here` (closing, self-closing, block, and void tags reset boundary state fail-closed so `docs<span/><b>/builds/cache/</b>` & `docs<em><br>/builds/cache/</em>` reject `INVALID_INPUT`).
   8. What actually left and to whom: `fixed here` (clean relative paths inside nested `<em><strong>...</strong></em>` / `<span><em><strong>...</strong></em></span>` promote cleanly without fabrication).
   9. World outside daemon: `not applicable` (pure in-memory text transformation).
   10. Evidence and oracles: `fixed here` (`drop_nested_inline_tag_sep_propagation` `3` nodes, `drop_inline_void_block_reset_in_tag_chain` `1` node `docs<span/><b>/builds/cache/</b>` [subsequently subsumed in Round-16 Imp #2 by unconditional `effective_sep_before = True` for block/void/self-closing tags and replaced by `override_block_void_self_close_sep_with_prev_open`], `restore_unconditional_inline_tag_start_posix_check` `6` nodes at Round-15, `insert_phantom_space_on_inline_html_tags` `12` nodes, and `drop_markdown_emphasis_angle_path_regex` `72` nodes at Round-15 killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 bullets `#69, #100, #107, #119, #120`, and §8 aligned identically).

#### Stage-2 Round-15 Imp #4 (Lens 4, 10: Gate-first ordering in clean-block test, isolated `numeric_and_backtick` cases, & direct `recorded_usage_event_keys` snapshot diff check)
1. **Invariant:** Verification test cases must exercise the full production/fixture call gate before clean-helper shortcuts, isolate each distinct rejection spelling as an independent case, and verify every snapshot diff key directly against the invariance assertion.
2. **Sibling sweep:** Audited all project-content and snapshot tests in `tests/integration/test_sp4_skill_promotion.py`: moved `_run_clean_content_through_gate(gate, snippet, ...)` ahead of `assert check_project_content((SkillResource("SKILL.md", snippet),)) == ()` in `test_project_content_gate_allows_markdown_and_html_clean_blocks` (fixed here — `test_project_content_gate_allows_clean_relative_paths` already called `_run_clean_content_through_gate` before `check_project_content` — holds); split `numeric_and_backtick_bundle` inside `test_approve_merge_and_default_switch_block_numeric_and_backtick_paths` into `8` standalone parameterized cases (`backtick_root`, `backtick_dotted_numeric`, `bold_multi_trailing`, `italic_dotted_numeric`, `strike_tilde`, `angle_multi_trailing`, `tilde_seg_path`, `backtick_unicode`, total `29` x `2` = `58` isolated nodes, fixed here); added explicit `store.recorded_usage_event_keys.add(snap_key)` -> `with pytest.raises(AssertionError, match="recorded_usage_event_keys changed unexpectedly"): assert_promotion_state_unchanged(...)` assertion to `test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors` while keeping behavioral replay-lock verification cleanly (`local_file` -> `mcp_delivery`, fixed here — audited all remaining `PromotionStateSnapshot` fields in `test_capture_state_...`: every snapshot field now has a direct diff assertion — holds); added `drop_recorded_usage_event_keys_snapshot_check` mutant.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (test suite execution ordering, case isolation, and snapshot oracle verification).
   2. Restore, rollback, migration: `not applicable` (no storage schema or migration change).
   3. Old binaries/data, version fences: `fixed here` (`be9cf5d`, `8cef9b6`, `f966437`, `27114c0`, and `8887890` all fail purely behaviorally with zero `AttributeError`s; `9ff7e24` hits `AttributeError` solely at the newly requested `recorded_usage_event_keys` snapshot check predating `be9cf5d`).
   4. Every path to same invariant: `fixed here` (clean-block mutants `M093, M095, M096, M097, M100, M104, M105, M107, M118, M119` all fail directly through `_run_clean_content_through_gate` across `batch`, `merge`, and `default_switch`, and every `numeric_and_backtick` path variant fails in its own isolated node).
   5. Concurrency, shutdown, cutoffs: `not applicable` (sequential test cases without shared mutable fixtures across cases).
   6. Authority, identity, scope: `holds` (only owned test and note files edited; zero production `src/` changes).
   7. Fail closed at limits/unknown: `holds` (`_verify_call_failures` enforces exact node names and call-site tokens for every mutant).
   8. What actually left and to whom: `not applicable` (test oracle structure & error-message attribution).
   9. World outside daemon: `not applicable` (in-memory store test harness only).
   10. Evidence and oracles: `fixed here` (`drop_recorded_usage_event_keys_snapshot_check` killed cleanly by `test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors`, and clean-block mutants verify gate errors via `INVALID_INPUT`).
   11. Document agrees with itself: `fixed here` (§6, §7 counts & bullets, and §8 match updated tests).

#### Stage-2 Round-15 M1 (Lens 10, 11: Reconcile Round-14 Finding #2 `_ABS_POSIX_AT_START_*` description plus §1/§6/§7/§8 hash, test-count, `R10`–`R15` RED, & `121`-mutant parity)
1. **Invariant:** Documentation notes, lookahead specifications, counts, hashes, RED receipts, and embedded mutation inventories must match the exact regular expressions, test suites, and observed tool outputs without factual drift.
2. **Sibling sweep:** Corrected Round-14 Finding #2 (`M1`) in `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md` removing the inaccurate claim that `_ABS_POSIX_AT_START_*` matched prefix-only without requiring trailing delimiters (`_ABS_POSIX_AT_START_MULTI_RE` and `_ABS_POSIX_AT_START_ROOT_RE` enforce `(?=$|[\s)\]}}\"'.,;!?`:<])`, matching `<` right before a closing `<tag>`); audited all earlier `_ABS_POSIX_*` references across `§1`, `§6`, and `§8` (`holds`); reconciled §1, §6, §7 SHA-256 digests (`pyproject.toml`, `tests/support/sp4_promotion_fixtures.py`, `tests/integration/test_sp4_skill_promotion.py`), historical `R10`–`R14` observed counts plus exact `R14` (`46`-node) and Stage-2 Round-15 `R15` (`8887890`, `17`-node, `has_AttributeError: False`) REDs, Py `3.14.3` & `3.11.9` exact suite totals (`366 passed` = `357 + 9`), embedded `121`-mutant / `420`-assertion `sp4-4-mutation-runner`, and all §7 summary bullets `1..121` (`EXPECTED_FAILURES` 1-to-1 parity, fixed here).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (documentation and embedded test-harness synchronization).
   2. Restore, rollback, migration: `not applicable` (documentation parity reconciliation without state changes).
   3. Old binaries/data, version fences: `holds` (historical `R10`–`R15` RED snapshots pinned by exact commit SHA and verified honestly against `357`-test `HEAD`).
   4. Every path to same invariant: `fixed here` (automated doc parity audit verifies `110` Fix Notes, `0` bare `not applicable` rows, `0` host leaks, `121` summary bullets, and `121/121` runner parity).
   5. Concurrency, shutdown, cutoffs: `not applicable` (static verification document).
   6. Authority, identity, scope: `holds` (strictly limited to Stream C owned files).
   7. Fail closed at limits/unknown: `holds` (`_verify_call_failures` rejects any missing, extra, or token-mismatched failing node with exit code `1`).
   8. What actually left and to whom: `not applicable` (internal review verification documentation).
   9. World outside daemon: `not applicable` (embedded runner executes inside `tempfile.TemporaryDirectory()` only).
   10. Evidence and oracles: `fixed here` (`121/121 [KILLED]` across `420` node assertions executed post-final-edit via extracted §7 `sp4-4-mutation-runner`).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 hashes/REDs/embedded `121`-mutant runner/bullets `1..121`, and §8 `110` Fix Notes agreed 100% at `f2967b7`; Round-16 `#184` reconciles to `388` tests, `126` mutants, and `113` Fix Notes).

### Stage-2 Round-16 Fix Notes (`@codex-reviewer` `#184`: Imp #1–#2, M1)

#### Stage-2 Round-16 Imp #1 (Lens 4, 7, 8: List-continuation fence tracking, non-blank dedent fence closure, and bounded fence blockquote stripping in `_iter_inline_blocks`)
1. **Invariant:** Delimited fenced code blocks must only strip the blockquote container depth owned when the fence opened and must honor enclosing list-item indentation boundaries across continuations and dedents so interior quote characters remain intact and unclosed list fences never merge with dedented blocks.
2. **Sibling sweep:** Audited every indentation, blockquote, list-prefix, and fence transition across `_strip_container_prefixes` and `_iter_inline_blocks` in `tests/support/sp4_promotion_fixtures.py`: introduced tab-stop-aware `_leading_indent_width`, `_indent_cols_between`, and `_strip_leading_cols` so list content columns (`list_col`, `cur_list_col`, `cur_list_q`) peel cleanly on continuation lines (`- item\n    \`\`\`\n    **/file.md\n    \`\`\`\n    docs/**`, `> - item\n>     \`\`\`...`) without corrupting sibling or heading separations (`fixed here`); updated `open_fence = (f_char, f_len, f_q, f_list_col, f_max_indent)` (`f_max_indent = fence_base_col + 3`) to flush and close an unclosed list fence (`f_list_col > 0`) cleanly on any non-blank dedent `_leading_indent_width(fence_line) < f_list_col` before falling through to reprocess the dedented line as a normal structural line (`- \`\`\`\n  code\n# **/file.md\ndocs/**`, `fixed here`); replaced unbounded interior fence `_QUOTE_PREFIX_RE` loops with `_SINGLE_QUOTE_RE` executed `while q_depth < f_q` so literal blockquote lines (`> \`\`\`` / `> ~~~` inside top-level or quoted fences) stay part of the accumulated fence body rather than mimicking closing fences (`fixed here`); audited `_ATX_HEADING_RE`, `_is_setext_or_hr`, `_block_has_abs_posix_path`, and HTML comment multiline accumulation (`holds`); and added `3` negative literal-`>` fence cases (`test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`), `list_fence_dedent_continuation_and_nested_void_clean` across `("batch", "merge", "default_switch")` (`3` nodes), `wrap_fence_literal_gt` across merge & default switch (`2` nodes), and `drop_list_continuation_fence_tracking`, `drop_list_fence_dedent_close`, and `strip_excess_quotes_inside_fence` mutants.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (stateless pre-commit block tokenizer executing prior to any durable store mutation).
   2. Restore, rollback, migration: `not applicable` (in-memory string lexer with zero persisted storage or migration layout changes).
   3. Old binaries/data, version fences: `fixed here` (all new fence continuation, dedent closure, and literal-`>` tests fail cleanly against `f2967b7` with zero `AttributeError`s).
   4. Every path to same invariant: `fixed here` (`_iter_inline_blocks` gates `batch`, `merge`, `default_switch`, and accompanying resource scans uniformly through `check_project_content`).
   5. Concurrency, shutdown, cutoffs: `holds` (single linear pass over lines with bounded `4`-space tab-stop arithmetic preserving `O(N)` scaling `< 0.25s`).
   6. Authority, identity, scope: `holds` (prevents `PROJECT -> OWNER` smuggling using literal `> \`\`\`` inside fenced blocks while accepting clean CommonMark list-indented fences and dedents).
   7. Fail closed at limits/unknown: `fixed here` (indented fences past `cur_list_col + 3` remain literal content, insufficient fence blockquote depth `q_depth < f_q` closes fail-closed, and dedent closures reprocess the dedented line cleanly).
   8. What actually left and to whom: `fixed here` (`list_fence_dedent_continuation_and_nested_void_clean` passes cleanly with `()` while literal-`>` fence leaks fail `INVALID_INPUT`).
   9. World outside daemon: `not applicable` (pure in-memory text inspection without network or file I/O).
   10. Evidence and oracles: `fixed here` (`f2967b7` RED fails `3` negative cases + `3` clean nodes + `2` merge/default-switch nodes for `Imp #1`, and `drop_list_continuation_fence_tracking`, `drop_list_fence_dedent_close`, `strip_excess_quotes_inside_fence`, `shrink_list_fence_closing_indent`, `drop_quote_prefix_stripping`, `flush_on_every_fence_body_line`, `drop_multi_segment_trailing_slash_regex`, & `drop_markdown_emphasis_angle_path_regex` all killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 RED/bullets `#59, #69, #93, #113, #118, #121..#123`, and §8 aligned 100%).

#### Stage-2 Round-16 Imp #2 (Lens 4, 7, 8: Symmetric separator enforcement across nested block, void, self-closing, closing, and HTML comment boundaries in `_strip_tags_and_scan_attrs`)
1. **Invariant:** Stripped HTML tokens that act as word boundaries (block tags, void tags, self-closing tags, closing block/void/unmatched tags, and comments) must always enforce a leading separator against immediately following path tokens regardless of any enclosing inline opening tag's preceding boundary state.
2. **Sibling sweep:** Audited every tag-chain transition and separator check in `_strip_tags_and_scan_attrs`, `_peel_markdown_and_boundaries`, and `_html_attrs_have_abs_posix` (`tests/support/sp4_promotion_fixtures.py`): extracted `_starts_with_abs_posix(text, pos)` (`_ABS_POSIX_AT_START_MULTI_RE` / `_ABS_POSIX_AT_START_ROOT_RE`); on `!is_close`, checked `if tag in _HTML_BLOCK_OR_VOID_TAGS or self_close: effective_sep_before = True` BEFORE `elif lt == prev_open_end: effective_sep_before = prev_open_sep` so outer inline wrappers such as `<em>` never mask nested `<br/>`, `<hr>`, `<div/>`, `<div>`, or `<span/>` boundaries, and checked `_starts_with_abs_posix` whenever `effective_sep_before or (gt + 1) in sep_after` (`fixed here`); on matched closing tags (`is_close`), enforced `_starts_with_abs_posix(block, gt + 1)` whenever `tag in _HTML_BLOCK_OR_VOID_TAGS or (gt + 1) in sep_after` so `docs<em><div>clean</div>/2026</em>(note)` fails even when `(note)` triggers punctuation-wrapped redaction (`fixed here`); on unmatched closing tags, enforced `_starts_with_abs_posix(block, gt + 1)` cleanly (`fixed here`); on HTML comments (`<!--...-->`), added `_starts_with_abs_posix(block, end_c + 3)` plus `prev_open_end = -1; prev_close_end = end_c + 3` (`docs<em><!--note-->/2026</em>(note)`, `fixed here`); audited `_html_attrs_have_abs_posix` & `<private>` / `<br>` cases (verified clean & removed subsumed `drop_inline_void_block_reset_in_tag_chain` mutant in favor of stronger targeted mutants — holds); added `8` new negative cases in `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, relative nested void/block clean cases in `list_fence_dedent_continuation_and_nested_void_clean` (`docs<em><br/>rel/path</em>`, `docs<em><hr/>rel/path</em>`, `docs<em><div>rel/path</div></em>`, `docs<em><span/>rel/path</em>`), `wrap_nested_void_root`, `wrap_nested_void_trailing`, & `wrap_close_block_root` (`6` merge/default-switch nodes), plus `override_block_void_self_close_sep_with_prev_open`, `drop_comment_start_posix_check`, and `drop_close_block_start_posix_check` mutants.
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (stateless pre-commit HTML/Markdown scanner).
   2. Restore, rollback, migration: `not applicable` (in-memory string normalization without persisted storage changes).
   3. Old binaries/data, version fences: `fixed here` (`f2967b7` fails all `8` negative tag/comment boundary cases and `6` merge/default-switch nodes with zero `AttributeError`s).
   4. Every path to same invariant: `fixed here` (`_strip_tags_and_scan_attrs` recursively checks comments, tag attributes, and nested prose consistently across every promotion/merge/default-switch gate).
   5. Concurrency, shutdown, cutoffs: `holds` (`O(1)` separator branch & anchored lookahead per HTML token; linear `O(N)` scaling preserved).
   6. Authority, identity, scope: `holds` (blocks smuggling `/2026` or `/builds/cache/` behind nested `<em><br/>...</em>`, `<em><div>clean</div>...</em>`, or `<em><!--note-->...</em>` followed by `(note)` across `PROJECT -> OWNER`).
   7. Fail closed at limits/unknown: `fixed here` (any nested block/void/self-closing/close-block/comment token abutting an absolute POSIX root/multi-segment path with `(note)` fails `absolute_path` directly instead of collapsing into `privacy_filter_redacted` or passing).
   8. What actually left and to whom: `fixed here` (clean nested void/block relative paths promote cleanly with `()` while hidden `/2026` & `/builds/cache/` reject `INVALID_INPUT`).
   9. World outside daemon: `not applicable` (in-memory text scan only).
   10. Evidence and oracles: `fixed here` (`override_block_void_self_close_sep_with_prev_open` `6` nodes, `drop_comment_start_posix_check` `1` node, `drop_close_block_start_posix_check` `1` node, `drop_inline_tag_open_start_posix_check` `7` nodes, `drop_html_comment_posix_scan` `8` nodes, and `drop_markdown_emphasis_angle_path_regex` `83` nodes killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 RED/bullets `#69, #99, #108, #124..#126`, and §8 match exact source checks verbatim).

#### Stage-2 Round-16 M1 (Lens 10, 11: Qualify Round-14 Finding #3 `has_AttributeError: False` scope and reconcile §1/§6/§7/§8 hash, test-count, `R10`–`R16` RED, & `126`-mutant parity)
1. **Invariant:** Historical baseline compatibility notes, §1/§6/§7/§8 counts, file SHA-256 digests, RED baseline receipts, and embedded mutation inventories must state their exact test-suite scope and match verified post-edit runs with zero contradictions.
2. **Sibling sweep:** Audited all historical baseline claims across `§7` and `§8` of `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md`: qualified Round-14 Finding #3's `has_AttributeError: False` note explicitly as scoped to the Round-14 `311`-test suite (noting Stage-2 Round-15 `#176` `Imp #4` subsequently introduced direct `recorded_usage_event_keys` diff testing that raises `1` historical `AttributeError` against `9ff7e24` while `be9cf5d`, `8cef9b6`, `f966437`, `27114c0`, `8887890`, and `f2967b7` fail purely behaviorally with zero `AttributeError`s, consistent with §7 `R10` — fixed here); updated Round-15 `Imp #3` Evidence row cleanly to cross-reference Round-16 `Imp #2`'s subsumption of `drop_inline_void_block_reset_in_tag_chain` (`fixed here`); reconciled §1, §6, §7 SHA-256 digests (`pyproject.toml`, `tests/support/sp4_promotion_fixtures.py`, `tests/integration/test_sp4_skill_promotion.py`), updated `R10`–`R15` observed counts against current `379`-test `HEAD` plus exact `29`-node `R15` (`8887890`) and `22`-node Stage-2 Round-16 `R16` (`f2967b7`, `has_AttributeError: False`) REDs, Py `3.14.3` & `3.11.9` exact suite totals (`388 passed` = `379` SP4 + `9` arch), embedded `126`-mutant / `461`-assertion `sp4-4-mutation-runner`, and all §7 summary bullets `1..126` (`EXPECTED_FAILURES` 1-to-1 parity, fixed here).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (documentation qualification and test-harness synchronization only).
   2. Restore, rollback, migration: `not applicable` (documentation parity update with no persistent state or schema changes).
   3. Old binaries/data, version fences: `fixed here` (historical `R10`–`R16` RED scope distinctions between Round-14 `311`-test suite and Round-15/16 `357`–`379`-test suites are stated without contradiction).
   4. Every path to same invariant: `fixed here` (automated doc parity audit verifies `113` Fix Notes, `0` bare `not applicable` rows, `0` host leaks, `126` summary bullets, and `126/126` runner parity).
   5. Concurrency, shutdown, cutoffs: `not applicable` (static documentation and deterministic single-thread test harness).
   6. Authority, identity, scope: `holds` (strictly confined to Stream C owned files `tests/` and `docs/`).
   7. Fail closed at limits/unknown: `holds` (`_verify_call_failures` enforces exact per-node sets and call-phase tokens across all `126` mutants).
   8. What actually left and to whom: `not applicable` (internal documentation consistency & oracle verification).
   9. World outside daemon: `not applicable` (temp-copy isolated runner with zero host modifications).
   10. Evidence and oracles: `fixed here` (executed `uv`, `ruff`, `mypy`, `lint-imports`, Py `3.14.3` & `3.11.9` `388 passed`, `R10`–`R16` REDs, and extracted §7 `126/126 [KILLED]` across `461` node assertions post-final-edit).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 digests/REDs/embedded `126`-mutant runner/bullets `1..126`, and §8 `113` Fix Notes including `:4983` M1 qualification agree 100%; Round-17 `#201` reconciles to `412` tests, `129` mutants / `541` assertions, and `116` Fix Notes).

### Stage-2 Round-17 Fix Notes (`@codex-reviewer` `#201`: Findings #1–#3)

#### Stage-2 Round-17 Finding #1 (Lens 4, 7, 8: Explicit `(kind, col)` container stack across nested blockquotes, lists, and fenced code exits in `_iter_inline_blocks`)
1. **Invariant:** Block segmentation must model active blockquote and list containers as an ordered positional stack so matching stops when any outer container exits, preventing enclosed fenced blocks or list items from inheriting dropped outer indentation or surviving container closure.
2. **Sibling sweep:** Audited every container-stripping and fence-lifecycle path in `tests/support/sp4_promotion_fixtures.py` and test fixtures in `tests/integration/test_sp4_skill_promotion.py`: removed flat scalar prefix trackers (`_QUOTE_PREFIX_RE`, `_SINGLE_QUOTE_RE`, `_ATX_HEADING_RE`, `_LIST_START_RE`, `_FENCE_RE`, `_strip_container_prefixes`, `_leading_indent_width`, `_indent_cols_between`, `_strip_leading_cols`) and replaced them with `_try_match_container(line, idx, col, virt_sp, *, in_paragraph)` + an ordered `containers: list[tuple[str, int, bool]]` stack (initially `(kind, need)` at Round-17 and extended cleanly to `(kind, need, has_content)` in Round-18 `#212`) and `open_fence: tuple[str, int, int] | None` (`(f_char, f_len, f_depth)`) inside `_iter_inline_blocks` (`fixed here`); when `matched < f_depth` inside `open_fence`, `_iter_inline_blocks` flushes (`_flush()`), clears `open_fence = None` and `in_indented_code = False`, shrinks `containers = containers[:matched]`, and falls through so the exited line (`- > \`\`\``, `- item\n  > \`\`\``, `1. > \`\`\``, `> - > \`\`\``, `> - \`\`\``) is reprocessed at its actual container depth while keeping interior `> \`\`\`` lines verbatim (`fixed here`); enforced CommonMark's `in_paragraph` guard inside `_try_match_container` so neither empty list markers (`*   `) nor non-`1.` ordered markers (`2. ...`) falsely split active paragraphs (`fixed here`); updated `:2576` in `tests/integration/test_sp4_skill_promotion.py` from 2-space `  > ` to exact CommonMark 4-space continuation `    > ` for `"  - "`, added `2` non-`1.`/empty-list interrupt negatives plus `container_exit_and_tab_stop_clean` (`("batch", "merge", "default_switch")`) and `wrap_list_quote_4sp_fence` (`("approve_merge", "apply_default_switch")`) cross-checked 100% against `markdown_it` CommonMark (`fixed here`); audited lazy continuations (`if not all_matched and not current:` preserves `containers` whenever `current` is non-empty for both blockquotes and list items — corrected from the earlier quote-only continuation claim per Round-18 `#212` Finding #3 — holds), HTML comment multiline accumulation & `_strip_tags_and_scan_attrs` (`holds`), and `MUTANTS[92..96, 116, 117, 120..122, 128]` including `allow_non_one_ord_or_empty_list_interrupt` (`fixed here`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (stateless pre-commit lexical block segmentation executing prior to any durable transaction).
   2. Restore, rollback, migration: `not applicable` (pure in-memory text scanner with zero persisted storage or migration changes).
   3. Old binaries/data, version fences: `fixed here` (`dc52eea` fails both new list-interrupt paragraph cases (`2. ...`, `*   `) and all `container_exit_and_tab_stop_clean` gates with zero `AttributeError`s).
   4. Every path to same invariant: `fixed here` (`_iter_inline_blocks` and `_try_match_container` share one stack model across batch promotion, variant merge, default switch, and accompanying resources).
   5. Concurrency, shutdown, cutoffs: `holds` (single linear `O(N)` pass over lines with stack depth bounded by nested markers per line; all `17` scaling and `4` ratio checks pass well below thresholds).
   6. Authority, identity, scope: `holds` (prevents `PROJECT -> OWNER` absolute POSIX smuggling across paragraph interruptions and enforces genuine container exit boundaries).
   7. Fail closed at limits/unknown: `fixed here` (dropping any enclosing container in `[0..f_depth-1]` immediately terminates `open_fence` fail-closed and reprocesses the line outside the exited fence).
   8. What actually left and to whom: `fixed here` (`container_exit_and_tab_stop_clean` passes cleanly with `()` across all 3 gates while `- > **Read\n  > \t\t---\n  > /builds/cache/**`, `2. ...`, & `*   ` reject `INVALID_INPUT`).
   9. World outside daemon: `not applicable` (in-memory string normalization without external processes, files, or network I/O).
   10. Evidence and oracles: `fixed here` (all snippets verified 100% against `markdown_it` CommonMark; `drop_quote_prefix_stripping` `12` nodes, `drop_blockquote_depth_boundary_flush` `9` nodes, `drop_indented_list_block_split` `12` nodes, `drop_list_continuation_fence_tracking` `9` nodes, `drop_list_fence_dedent_close` `6` nodes, `strip_excess_quotes_inside_fence` `3` nodes, and `allow_non_one_ord_or_empty_list_interrupt` `2` nodes killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 RED/runner/bullets, and §8 match `_try_match_container` & `_iter_inline_blocks` verbatim).

#### Stage-2 Round-17 Finding #2 (Lens 4, 7, 8: Visual 4-space tab-stop column accounting across fences, ATX/Setext headings, thematic breaks, and partial-tab container boundaries)
1. **Invariant:** Block-level indentation limits and container consumption widths must be measured and sliced in visual columns expanded to 4-column tab stops with partial-tab virtual leading spaces preserved, rather than raw character counts or post-strip column resets.
2. **Sibling sweep:** Audited every whitespace, tab-stop, and column calculation across `tests/support/sp4_promotion_fixtures.py`: introduced `_measure_ws(text, idx, col, virt_sp)` (tracking cumulative `4 - (c % 4)` tab advances cleanly from any container column offset), `_consume_cols(text, idx, col, virt_sp, target_cols)` (advancing by visual columns and returning leftover `virt_sp = step - rem` when a tab splits across a container boundary), and `_slice_from_cursor(text, idx, virt_sp)` (`" " * virt_sp + text[idx:]`, replacing all raw `line[pos:]` / `_leading_indent_width` / `_strip_leading_cols` helpers, fixed here); updated `_try_match_container` (`_ORD_MARKER_RE`), `_is_setext_or_hr(line, *, start=0, col=0, virt_sp=0, allow_setext=True)` (enforcing tab-expanded `ws_cols <= 3`), and `_iter_inline_blocks` (`_ATX_BODY_RE`, `_FENCE_BODY_RE`, closing-fence `ws_cols <= 3` at `f_depth`, and `in_indented_code` `ws_cols >= 4` so `\t\`\`\` ` / post-blank `- item\n\n  \t\t\`\`\` ` / `> \t\t\`\`\` ` stay `>= 4`-col indented code blocks rather than fake fences — while active-paragraph `- item\n  \t\t\`\`\` ` with `in_paragraph=True` stays in the open list paragraph, corrected per Round-19 `#238` Finding #4 — and `\t---` / ` \t# clean` stay inside active paragraphs, fixed here); audited `_mask_balanced_inline_pairs`, `_peel_markdown_and_boundaries`, `_strip_tags_and_scan_attrs`, and `_ABS_POSIX_*_RE` (`\s` inline token boundaries already treat spaces/tabs uniformly — holds); and added `13` tab-stop negative cases across `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `>= 4`-col & `<= 3`-col tab-aligned clean cases in `container_exit_and_tab_stop_clean`, `wrap_tab_setext_paragraph` & `wrap_tab_atx_paragraph` (`4` gate nodes), plus `tab_count_as_one_col_in_measure_ws` and `drop_partial_tab_virtual_spaces` mutants (`fixed here`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (stateless pre-commit whitespace column computation prior to durable writes).
   2. Restore, rollback, migration: `not applicable` (pure in-memory lexer helper without persistent storage or schema changes).
   3. Old binaries/data, version fences: `fixed here` (`dc52eea` fails `10` new negative tab-expanded Setext/ATX/fence cases + `3` clean nodes + `4` merge/default-switch nodes cleanly without `AttributeError`).
   4. Every path to same invariant: `fixed here` (`_measure_ws`, `_consume_cols`, and `_slice_from_cursor` govern all fence, ATX, Setext, HR, blockquote, and list column boundaries across every gate).
   5. Concurrency, shutdown, cutoffs: `holds` (single-pass index & column arithmetic per line without extra allocations unless virtual spaces exist, maintaining `O(N)` scaling).
   6. Authority, identity, scope: `holds` (blocks smuggling `/builds/cache/**` split across tab-indented `\t---`, ` \t---`, ` \t# clean`, or `> \t\t---` paragraphs into `OWNER` scope).
   7. Fail closed at limits/unknown: `fixed here` (`ws_cols >= 4` via tab expansion refuses ATX/Setext/fence interruption on indented code lines and keeps active paragraphs contiguous for paired-delimiter scanning).
   8. What actually left and to whom: `fixed here` (all clean tab-indented `>= 4`-col code blocks and `<= 3`-col tab-aligned fences/Setexts pass cleanly with `()`, while `4+`-col fake Setext/ATX/fence breaks reject `INVALID_INPUT`).
   9. World outside daemon: `not applicable` (in-memory string lexer only).
   10. Evidence and oracles: `fixed here` (`tab_count_as_one_col_in_measure_ws` `10` nodes, `drop_partial_tab_virtual_spaces` `3` nodes, `shrink_list_fence_closing_indent` `6` nodes, and `drop_setext_heading_block_boundary` `6` nodes killed cleanly).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 RED/bullets `#59, #69, #93..#97, #113, #117, #118, #121..#123, #127..#129`, and §8 agree 100%).

#### Stage-2 Round-17 Finding #3 (Lens 10, 11: Reconcile §1 open-fence blank-line documentation and §6/§7/§8 digests, `R10`–`R17` REDs, & `129`-mutant parity)
1. **Invariant:** Narrative documentation of lexical state transitions, test counts, cryptographic digests, historical RED receipts, and embedded mutation inventories must match actual code behavior and observed verification outputs without ambiguities or drift.
2. **Sibling sweep:** Audited `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md` across `§1`, `§6`, `§7`, and `§8`: corrected `§1` (`:11`) so open-fence blank interior lines explicitly state they call `_flush()` while keeping `open_fence` active (distinct from closing fences, container exits `matched < f_depth`, and EOF clearing `open_fence = None`) and updated `:11` & `§6` helper names/counts (`143` rejected cases, `13 x 3 = 39` clean nodes, `36 x 2 = 72` merge/default-switch nodes, `:2576` 4-space list continuation); updated `§7` SHA-256 digests (`pyproject.toml`, `tests/support/sp4_promotion_fixtures.py`, `tests/integration/test_sp4_skill_promotion.py`), refreshed `R10`–`R16` counts against the `403`-test `HEAD` suite plus exact `19`-node Stage-2 Round-17 `R17` (`dc52eea`, `has_AttributeError: False`) RED, Py `3.14.3` & `3.11.9` exact suite totals (`412 passed` = `403` + `9`), embedded `129`-mutant / `541`-assertion `sp4-4-mutation-runner`, and all §7 summary bullets `1..129` (`EXPECTED_FAILURES` 1-to-1 parity, `fixed here`); audited all earlier Round-1 through Round-16 notes for stale claims about `open_fence` closing on blank lines (`§8` Stage-2 Round-15 `Imp #1` and Round-16 `Imp #1` already match current Round-17 semantics cleanly — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (documentation accuracy and test-harness parity synchronization).
   2. Restore, rollback, migration: `not applicable` (static technical notes and embedded test verification script).
   3. Old binaries/data, version fences: `fixed here` (historical `R10`–`R17` RED snapshots pinned by exact git commit SHA against the `403`-test `HEAD` suite).
   4. Every path to same invariant: `fixed here` (automated parity audit enforces `116` Fix Notes, `0` bare `not applicable` rows in Round-15..17, `0` host leaks, `129` summary bullets, and `129/129` embedded runner parity).
   5. Concurrency, shutdown, cutoffs: `not applicable` (static markdown documentation and deterministic sequential runner).
   6. Authority, identity, scope: `holds` (only owned `tests/` and `docs/` files modified; zero production `src/` changes).
   7. Fail closed at limits/unknown: `holds` (`_verify_call_failures` rejects any missing, extra, or token-mismatched failing node with exit code `1`).
   8. What actually left and to whom: `not applicable` (internal documentation verification record).
   9. World outside daemon: `not applicable` (embedded runner executes strictly inside `tempfile.TemporaryDirectory()`).
   10. Evidence and oracles: `fixed here` (`uv`, `ruff`, `mypy`, `lint-imports`, Py `3.14.3` & `3.11.9` `412 passed`, `R10`–`R17` REDs, and extracted §7 `129/129 [KILLED]` across `541` assertions executed cleanly after final doc edit).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 digests/REDs/embedded `129`-mutant runner/bullets `1..129`, and §8 `116` Fix Notes agreed at `c923322`; Round-18 `#212` reconciles `:11` & `:5560` lazy-continuation wording and updates to `442` tests, `133` mutants / `637` assertions, and `119` Fix Notes).

### Stage-2 Round-18 Fix Notes (`@reviewer` `#212`: Findings #1–#3)

#### Stage-2 Round-18 Finding #1 (Lens 4, 7, 8: Disallow lazy Setext heading underlines when enclosing containers fail to match in `_iter_inline_blocks`)
1. **Invariant:** Structural heading underlines that depend on a preceding paragraph may terminate and split that paragraph only when every active enclosing container matches on the underline line, never as a lazy continuation after container exit.
2. **Sibling sweep:** Audited every paragraph-interrupting block boundary inside `_iter_inline_blocks` (`tests/support/sp4_promotion_fixtures.py`): changed `allow_setext=in_paragraph and not new_containers` to `allow_setext=all_matched and in_paragraph and not new_containers` on `_is_setext_or_hr(...)` so Setext underlines `=`, `===`, `-`, `--` require all enclosing containers (`all_matched`) while non-Setext thematic breaks (`---`, `***`, `___`, `- - -`) still return `True` when `not all_matched` (`fixed here`); audited `_ATX_BODY_RE` headings (valid interrupts even on lazy exit — holds), `_FENCE_BODY_RE` fenced blocks (valid interrupts on lazy exit — holds), `in_indented_code` (`ws_cols >= 4` cannot interrupt an active paragraph — holds), and `_try_match_container(..., in_paragraph=...)` (ordered non-`1.` and empty-list interrupt guards — holds); added `10` lazy Setext negative snippets across `test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources`, `wrap_lazy_quote_setext` & `wrap_lazy_list_setext` (`4` isolated merge/default-switch gate nodes), positive `lazy_hr_matched_setext_and_empty_list_clean` (`---`/`***`/`___` lazy HR interrupts + matched `> ===` / `  ===` + post-lazy `> **Read\nlazy\n> ===`) cross-verified 100% against `markdown_it` CommonMark, plus targeted `allow_lazy_setext_underline` mutant (`fixed here`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (stateless pre-commit block tokenizer executing prior to any durable transaction).
   2. Restore, rollback, migration: `not applicable` (in-memory string scanner with zero persisted storage or migration layout changes).
   3. Old binaries/data, version fences: `fixed here` (`c923322` fails all `10` negative lazy Setext cases and all `4` lazy Setext merge/default-switch nodes cleanly with zero `AttributeError`s).
   4. Every path to same invariant: `fixed here` (`_iter_inline_blocks` and `_is_setext_or_hr` enforce `all_matched` uniformly across batch promotion, variant merge, default switch, and accompanying resources).
   5. Concurrency, shutdown, cutoffs: `holds` (`all_matched` boolean conjunction adds zero algorithmic complexity, keeping strict `O(N)` scaling `< 0.25s`).
   6. Authority, identity, scope: `holds` (blocks `PROJECT -> OWNER` absolute POSIX smuggling using lazy `===`/`=`/`--` underlines after unmatched blockquote or list markers).
   7. Fail closed at limits/unknown: `fixed here` (when `not all_matched`, `=`, `===`, `-`, `--` keep `current` paragraph contiguous so paired delimiters span across `/builds/cache/**` and fail `INVALID_INPUT`).
   8. What actually left and to whom: `fixed here` (`lazy_hr_matched_setext_and_empty_list_clean` promotes cleanly with `()` across batch/merge/default switch while lazy Setext smuggling fails `INVALID_INPUT`).
   9. World outside daemon: `not applicable` (pure in-memory text inspection without external files, subprocesses, or network I/O).
   10. Evidence and oracles: `fixed here` (all negative and clean cases match `markdown_it` CommonMark 100%; `allow_lazy_setext_underline` `10` nodes, `drop_setext_heading_block_boundary` `9` nodes, and `drop_markdown_emphasis_angle_path_regex` `117` nodes killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 RED/bullets, and §8 match `allow_setext=all_matched and in_paragraph and not new_containers` verbatim).

#### Stage-2 Round-18 Finding #2 (Lens 4, 7, 8: Track per-container content readiness so empty list items close on an immediate blank line without stripping outer columns)
1. **Invariant:** A list container that opens without content on its opening line may accept immediate content on the very next non-blank line but must terminate upon encountering a subsequent blank line, while any enclosing container with prior or child content remains open.
2. **Sibling sweep:** Audited every container lifecycle push, match, blank-line trim, and content consumption path in `_iter_inline_blocks` (`tests/support/sp4_promotion_fixtures.py`): extended `containers` frames from `(kind, need)` to `list[tuple[str, int, bool]]` (`(c_kind, c_need, c_has_content)`); when matching `"list"` against a blank remainder (`nonws_idx >= n`), broke cleanly if `not c_has_content` (`if not c_has_content: break`) so blank lines trim trailing empty list items (`containers = containers[:matched]`) without closing enclosing non-empty lists or `"quote"` containers; on every surviving non-blank line (`nonws_idx < n`), updated surviving `containers[:matched]` frames to `c_has_content = True`; when pushing `new_containers`, flagged only a trailing `"list"` whose opening line remainder is blank (`trailing_blank = nonws_idx >= n`) with `has_content = False` while marking outer parents (`- -`, `> -`) `True` (`fixed here`); audited `open_fence` exits (`containers[:f_depth]` always has `has_content = True` — holds) and lazy continuations (`current` is always empty after trailing blank list opening, so unmatched non-blank lines close empty lists via `if not all_matched and not current:` — holds); added `9` empty-list-blank negative snippets (`-\n\n`, `1.\n\n`, `> -\n> \n`, `-\n    \n`, `- -\n\n`, `- item\n\n  -\n\n`, `- \n  -\n\n`), `wrap_empty_list_blank_fence` & `wrap_nested_empty_list_blank_fence` (`4` merge/default-switch nodes), positive adjacent clean coverage inside `lazy_hr_matched_setext_and_empty_list_clean` (immediate-content empty list `-\n    \`\`\`...` / `1.\n     \`\`\`...`, non-empty `- item\n\n    \`\`\`...`, `- -\n\n    \`\`\`...`, and `# h1`-promoted `-\n  # h1\n\n    \`\`\`...`) cross-verified 100% against `markdown_it` CommonMark, plus `keep_empty_list_open_across_blank`, `drop_list_has_content_across_blank`, and `close_nonempty_list_on_blank_line` mutants (`fixed here`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (stateless pre-commit block segmentation executing prior to any durable transaction).
   2. Restore, rollback, migration: `not applicable` (in-memory block parser without persisted schema or state changes).
   3. Old binaries/data, version fences: `fixed here` (`c923322` fails all `9` new empty-list-after-blank negative cases and all `4` empty-list merge/default-switch nodes cleanly with zero `AttributeError`s).
   4. Every path to same invariant: `fixed here` (`(c_kind, c_need, c_has_content)` stack enforces CommonMark §5.2 empty-list closure across batch, merge, default switch, and accompanying resources).
   5. Concurrency, shutdown, cutoffs: `holds` (`O(1)` tuple flag check/update per active container depth per line preserves `O(N)` scaling `< 0.25s`).
   6. Authority, identity, scope: `holds` (blocks `PROJECT -> OWNER` absolute POSIX smuggling inside outer indented code blocks after empty list items close on blank lines).
   7. Fail closed at limits/unknown: `fixed here` (closing an empty trailing `"list"` on blank lines keeps subsequent `4`-space indented code inside `in_indented_code = True` rather than peeling phantom columns into fake fences/ATX/Setext breaks).
   8. What actually left and to whom: `fixed here` (non-empty and immediate-content list items promote cleanly across `batch`/`merge`/`default_switch` with `()`, while post-blank indented smuggling after `-` / `1.` / `> -` / `- -` fails `INVALID_INPUT`).
   9. World outside daemon: `not applicable` (pure in-memory text scanning with zero external I/O).
   10. Evidence and oracles: `fixed here` (all `9` negative and `11` clean cases verified 100% against `markdown_it` CommonMark; `keep_empty_list_open_across_blank` `9` nodes, `drop_list_has_content_across_blank` `3` nodes, `close_nonempty_list_on_blank_line` `6` nodes, `drop_quote_prefix_stripping` `15` nodes, `shrink_list_fence_closing_indent` `9` nodes, and `drop_list_continuation_fence_tracking` `12` nodes killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 RED/bullets, and §8 reflect `c_has_content` state transitions verbatim).

#### Stage-2 Round-18 Finding #3 (Lens 10, 11: Reconcile inaccurate `all(k == "quote" ...)` lazy-continuation claim and §1/§6/§7/§8 parity)
1. **Invariant:** Design summaries and remediation Fix Notes must state only conditions that exist verbatim in code, and embedded test/mutation manifests must match current code digests, test counts, RED receipts, and killed mutants identically.
2. **Sibling sweep:** Audited `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md` across `§1`, `§6`, `§7`, and `§8` against `tests/support/sp4_promotion_fixtures.py`: removed the inaccurate `remaining containers are "quote"` / `all(k == "quote" for k, _ in containers[:matched])` claim from `§1` (`:11`) and `§8` Stage-2 Round-17 Finding #1, replacing it cleanly with the true implemented behavior (any non-structural lazy continuation preserves `containers` across both blockquotes and list items when `current` is non-empty, `fixed here`); audited all remaining Round-1 through Round-17 Fix Notes for any mention of `all(k == "quote"` (`0` remaining matches — holds); accelerated `_find_html_tag_end` in C via `_HTML_TAG_DELIM_RE` + `str.find(quote)` (`100%` equivalent HTML5 semantics, cutting `3.6 MB` `<a ...>` scaling runtime from `0.747s` under load to `< 0.08s`, `fixed here`); reconciled `§1` & `§6` helper descriptions (`c_has_content`, `allow_setext=all_matched and ...`, `_HTML_TAG_DELIM_RE`) and counts (`162` rejected, `14 x 3 = 42` clean, `40 x 2 = 80` merge/default-switch), `§7` SHA-256 digests (`pyproject.toml`, `tests/support/sp4_promotion_fixtures.py`, `tests/integration/test_sp4_skill_promotion.py`), refreshed `R10`–`R17` counts against `433`-test `HEAD` plus exact `27`-node `R18` (`c923322`) RED, dual-Python `442 passed`, embedded `133`-mutant / `637`-assertion `sp4-4-mutation-runner`, and all `133` summary bullets (`1..133` 1-to-1 parity, `fixed here`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (documentation accuracy and embedded test-harness synchronization).
   2. Restore, rollback, migration: `not applicable` (static verification document without persistent storage changes).
   3. Old binaries/data, version fences: `fixed here` (historical `R10`–`R18` RED baselines pinned by exact git commit SHA against `433`-test `HEAD`).
   4. Every path to same invariant: `fixed here` (automated doc parity audit verifies `0` spurious quote-only lazy-guard claims before Finding #3, `119` Fix Notes, `0` bare `not applicable` rows in Round-15..18, `0` host leaks, `133` summary bullets, and `133/133` runner parity).
   5. Concurrency, shutdown, cutoffs: `not applicable` (static documentation and deterministic single-thread verification harness).
   6. Authority, identity, scope: `holds` (strictly confined to Stream C owned files `tests/` and `docs/`; zero production `src/` edits).
   7. Fail closed at limits/unknown: `holds` (`_verify_call_failures` enforces exact per-node XML failure sets and call-phase tokens across all `133` mutants).
   8. What actually left and to whom: `not applicable` (internal review verification record and test suite).
   9. World outside daemon: `not applicable` (embedded runner executes strictly inside `tempfile.TemporaryDirectory()`).
   10. Evidence and oracles: `fixed here` (post-edit `uv`, `ruff`, `mypy`, `lint-imports`, Py `3.14.3` & `3.11.9` `442 passed`, `R10`–`R18` REDs, and extracted §7 `133/133 [KILLED]` across `637` node assertions executed cleanly).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 digests/REDs/embedded `133`-mutant runner/bullets `1..133`, and §8 `119` Fix Notes agreed at `39dcfc4`; Round-19 `#238` reconciles `:11`, `:125`, & `:5850` tab-continuation attribution, adds explicit `@`-segment limitation note in `§1`, and updates to `496` tests, `137` mutants / `722` assertions, and `123` Fix Notes).

### Stage-2 Round-19 Fix Notes (`@codex-reviewer` `#238`: Findings #1–#4)

#### Stage-2 Round-19 Finding #1 (Lens 4, 8: Allow non-`1.` ordered and empty list items to split when closing an active outer container on `not all_matched`)
1. **Invariant:** List-item paragraph-interruption restrictions apply only to candidate list items that directly continue inside the same unmatched-free active paragraph, whereas any list marker preceded by closure of an active outer container (`not all_matched`) starts a new sibling or outer item rather than merging into the prior item's paragraph.
2. **Sibling sweep:** Audited `_iter_inline_blocks` and `_try_match_container` in `tests/support/sp4_promotion_fixtures.py`: changed the `in_paragraph` argument passed into the container-peeling loop from `in_paragraph` to `all_matched and in_paragraph and not new_containers` so closing an outer `"list"` or `"quote"` (`not all_matched`) allows sibling `2.`/`2)` ordered items and empty `-`/`*`/`+`/`1.` list markers to interrupt cleanly per CommonMark §5.3 while preserving paragraph-continuation semantics inside nested `>` / `1.` items when `all_matched` is `True` (`fixed here`); audited `_is_setext_or_hr(..., allow_setext=all_matched and in_paragraph and not new_containers)` (`holds`), `_FENCE_BODY_RE` / `_ATX_BODY_RE` (`holds`), and `in_indented_code` (`holds`); added `5` non-interrupting same-container cases (`\n> **Read\n> 2. /builds/cache/**`, `\n- **Read\n  2. /builds/cache/**`, `\n1. **Read\n   2. /builds/cache/**`, `\n**Read\n*\n/builds/cache/**`, `\n- **Read\n  *\n  /builds/cache/**`), `ordered_and_empty_list_sibling_exit_clean` (`21` CommonMark §5.3 outer-container split cases across batch/merge/default switch verified 100% against `markdown_it`), `wrap_same_list_ord_interrupt` & `wrap_same_quote_empty_star_interrupt` (`4` merge/default-switch nodes), plus `drop_all_matched_on_list_interrupt` and expanded `allow_non_one_ord_or_empty_list_interrupt` mutants (`fixed here`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (stateless pre-commit block splitter executing before any durable write).
   2. Restore, rollback, migration: `not applicable` (in-memory string scanner with zero persisted layout or migration impact).
   3. Old binaries/data, version fences: `fixed here` (`39dcfc4` fails all `3` `ordered_and_empty_list_sibling_exit_clean` nodes cleanly with zero `AttributeError`s).
   4. Every path to same invariant: `fixed here` (`in_paragraph=all_matched and in_paragraph and not new_containers` governs list interruption uniformly across batch, merge, default switch, and accompanying resources).
   5. Concurrency, shutdown, cutoffs: `holds` (constant boolean conjunction in loop setup keeps strict `O(N)` scaling).
   6. Authority, identity, scope: `holds` (keeps same-container non-`1.` ordered and empty markers contiguous inside open paragraphs so split bold/italic `/builds/cache/**` payloads still fail closed before `OWNER` promotion).
   7. Fail closed at limits/unknown: `fixed here` (`all_matched=True` keeps `\n> **Read\n> 2. ...` and `\n- **Read\n  *\n  ...` intact and rejecting `INVALID_INPUT`).
   8. What actually left and to whom: `fixed here` (`ordered_and_empty_list_sibling_exit_clean` passes cleanly with `()` across batch/merge/default switch without false-positive rejections).
   9. World outside daemon: `not applicable` (pure in-memory text inspection without external I/O).
   10. Evidence and oracles: `fixed here` (all `21` split cases match `markdown_it` CommonMark 100%; `drop_all_matched_on_list_interrupt` `3` nodes, `allow_non_one_ord_or_empty_list_interrupt` `7` nodes, `drop_blockquote_depth_boundary_flush` `12` nodes, and `drop_indented_list_block_split` `15` nodes killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 RED/bullets, and §8 describe `in_paragraph=all_matched and in_paragraph and not new_containers` accurately).

#### Stage-2 Round-19 Finding #2 (Lens 5: Eliminate quadratic $\Theta(D^2)$ whitespace & HR tail rescanning across nested list frames)
1. **Invariant:** Per-line container matching, thematic-break tail inspection, and content-readiness updates inside `_iter_inline_blocks` must do $O(1)$ amortized work per line/container transition rather than rescanning whitespace runs or line tails per nested list depth.
2. **Sibling sweep:** Audited every depth-proportional loop in `_iter_inline_blocks`, `_try_match_container`, and `_is_setext_or_hr` (`tests/support/sp4_promotion_fixtures.py`): added `_tail_min_start_for_hr(line, ch)` + `_has_at_least_n_char(line, nonws_idx, ch, 3)` cached per line in `hr_min_start: dict[str, int] = {}` inside `_try_match_container` (eliminating quadratic $\Theta(D^2)$ `_is_setext_or_hr` tail scans when opening deeply nested `- ` / `* ` lists), made `_is_setext_or_hr` slice-free by scanning from `nonws_idx`, maintained `quote_indices: list[int]` + `_trim_containers(depth)` so blank lines jump nested list stacks in $O(1)$ (`target = min(next_q, limit)` while trimming trailing empty `"list"` frames), batched consecutive `"list"` frames via `run_consumed` and a single `_consume_cols(raw_line, idx, col, virt_sp, run_consumed)` per contiguous `"list"` run, bounded open-fence scanning with `limit = min(open_fence[2], len(containers))`, and propagated `c_has_content = True` downward (`for mi in range(matched - 1, -1, -1): if has_content: break`) in $O(1)$ amortized work (`fixed here`); audited `_measure_ws`, `_slice_from_cursor`, and `_peel_markdown_and_boundaries` (`5,000`-seed fuzz verified 100% parity against the pre-optimization reference semantics, holds); added `nested_list_depth2000_continuation_stress`, `nested_list_depth2000_blank_lines_stress`, `nested_list_depth2000_fence_stress`, `nested_list_depth1000_tab_quote_stress` (`< 0.25s`), `nested_list_depth_continuation_scaling` (`n_small=300` vs `n_large=3000`, `dt_large < 0.70s`), plus `rescan_ws_per_list_frame_quadratic` and `rescan_hr_tail_per_nested_list_frame_quadratic` mutants (`fixed here`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (stateless pre-commit parser optimization prior to durable writes).
   2. Restore, rollback, migration: `not applicable` (zero storage format or persistence changes).
   3. Old binaries/data, version fences: `fixed here` (`39dcfc4` fails all `3` `D=2000` depth stress checks (`0.725s`, `1.393s`, `1.815s`) and `nested_list_depth_continuation_scaling` (`4.105s`) cleanly).
   4. Every path to same invariant: `fixed here` (batch, merge, default switch, and accompanying resources all invoke `_iter_inline_blocks`).
   5. Concurrency, shutdown, cutoffs: `fixed here` (cuts `D=2000` / `D=3000` runtime from `0.725s–4.105s` down to `< 0.02s`, preventing CPU DoS in pre-promotion gates).
   6. Authority, identity, scope: `holds` (preserves exact container/indent semantics verified across `5,000` randomized seeds against reference matching).
   7. Fail closed at limits/unknown: `holds` (`limit = min(open_fence[2], len(containers))` keeps open-fence dedents safe and non-panicking).
   8. What actually left and to whom: `holds` (zero clean inputs misclassified as rejected; only CPU latency bounded to `O(N)`).
   9. World outside daemon: `not applicable` (pure in-memory text processing with zero external dependencies).
   10. Evidence and oracles: `fixed here` (`5,000`-seed differential check passed `100%`; `nested_list_depth*` stress & ratio tests pass cleanly; `rescan_ws_per_list_frame_quadratic` and `rescan_hr_tail_per_nested_list_frame_quadratic` mutants killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 RED/bullets `#135..#136`, and §8 document exact optimization names).

#### Stage-2 Round-19 Finding #3 (Lens 4, 11: Complete CommonMark §4.6 Type 1 & Type 6 `_HTML_BLOCK_OR_VOID_TAGS` and document `@`-segment limitation in `§1`)
1. **Invariant:** Every HTML block boundary element capable of splitting an inline span under CommonMark §4.6 Type 1 or Type 6 rules must force an immediate boundary separator (`effective_sep_before = True` / closing-tag boundary check), and documented regex character-set limits must state excluded tokens explicitly.
2. **Sibling sweep:** Audited `_HTML_BLOCK_OR_VOID_TAGS`, `_HTML_VOID_TAGS`, `_POSIX_SEG_CHARS`, and `_strip_tags_and_scan_attrs` in `tests/support/sp4_promotion_fixtures.py`: expanded `_HTML_BLOCK_OR_VOID_TAGS` from `52` to `75` distinct elements by adding all `23` missing CommonMark §4.6 Type 1 (`script`, `style`, `textarea`; `pre` already present) and Type 6 (`basefont`, `body`, `caption`, `center`, `colgroup`, `dir`, `frame`, `frameset`, `head`, `html`, `iframe`, `legend`, `menu`, `menuitem`, `noframes`, `optgroup`, `option`, `search`, `summary`, `title`) HTML block tags alongside the `14` HTML5 `_HTML_VOID_TAGS` (`fixed here`); audited `_strip_tags_and_scan_attrs` opening/closing/comment tag branches (uniformly consults `_HTML_BLOCK_OR_VOID_TAGS` across opening pad `" "` & `effective_sep_before = True`, matched closing `tag in _HTML_BLOCK_OR_VOID_TAGS`, and nesting boundaries — holds); explicitly recorded `_POSIX_SEG_CHARS` excluding `@` (e.g., `/@scope/pkg`) under `pending_§19` in `§1` (`:11`, `fixed here`); added `28` Type 1/6 negative snippets in `covers`, `html_block_type1_type6_relative_clean` (`12` Type 1/6 relative paths across `3` gates), `wrap_block_menu_tag`, `wrap_block_summary_nested_em`, & `wrap_block_script_tag` (`6` merge/default-switch nodes), plus `shrink_html_block_tags_omit_commonmark_type1_type6` mutant (`fixed here`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure in-memory tag-table expansion inside pre-commit content validation).
   2. Restore, rollback, migration: `not applicable` (static `frozenset` constant without persisted schema or data migration).
   3. Old binaries/data, version fences: `fixed here` (`39dcfc4` fails all `27` non-self-closing Type 1/6 negative cases in `covers` plus all `6` merge/default-switch Type 1/6 nodes cleanly with `0` `AttributeError`s).
   4. Every path to same invariant: `fixed here` (`_HTML_BLOCK_OR_VOID_TAGS` drives opening, closing, nested, and padded-space boundaries uniformly across batch, merge, default switch, and accompanying resources).
   5. Concurrency, shutdown, cutoffs: `holds` (`frozenset` lookup stays `O(1)` regardless of tag-set expansion from `52` to `75`).
   6. Authority, identity, scope: `holds` (blocks smuggling `/2026` or `/builds/cache/` inside nested `<menu>`, `<summary>`, `<caption>`, `<script>`, `<style>`, `<iframe>`, etc. across `<em>...</em>` spans into `OWNER` scope).
   7. Fail closed at limits/unknown: `fixed here` (unmatched `<menu/>/2026` also fails closed via `self_close = True`, and all `27` Type 1/6 tags set `effective_sep_before = True` unconditionally).
   8. What actually left and to whom: `fixed here` (`html_block_type1_type6_relative_clean` promotes all `12` Type 1/6 relative paths cleanly with `()` while all `28` root/absolute Type 1/6 cases fail `INVALID_INPUT`).
   9. World outside daemon: `not applicable` (zero external network, file, or HTML engine dependencies).
   10. Evidence and oracles: `fixed here` (`shrink_html_block_tags_omit_commonmark_type1_type6` kills `27` nodes and `drop_markdown_emphasis_angle_path_regex` kills `150` nodes).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 RED/bullets `#69, #137`, and §8 document exact `75`-tag `_HTML_BLOCK_OR_VOID_TAGS` expansion and `@`-segment note).

#### Stage-2 Round-19 Finding #4 (Lens 10, 11: Separate active-paragraph continuation vs genuine indented code in test/docs and synchronize §1/§6/§7/§8)
1. **Invariant:** Test comments, architectural summaries, and Fix Notes must distinguish active-paragraph continuation (`in_paragraph=True`) from genuine `>= 4`-column indented code blocks (`in_paragraph=False`), and embedded test/mutation manifests must match current code digests, test counts, RED receipts, and killed mutants 1-to-1.
2. **Sibling sweep:** Audited `tests/integration/test_sp4_skill_promotion.py` (`container_exit_and_tab_stop_clean`) and `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md` across `§1`, `§6`, `§7`, and `§8`: separated genuine post-blank indented code `- item\n\n  \t\t\`\`\`` (`in_paragraph=False`) from active-paragraph continuation `- item\n  \t\t\`\`\`` (`in_paragraph=True`) with explicit comments (`tests/integration/test_sp4_skill_promotion.py:2975-2978`, `fixed here`), and corrected the corresponding attribution in `§1` (`:11`), `§6` (`:125`), and `§8` Stage-2 Round-17 Finding #2 (`:5850`, `fixed here`); audited all earlier Round-1 through Round-18 notes for `- item\n  \t\t` (`0` remaining misattributions — holds); refreshed `§7` SHA-256 digests (`pyproject.toml`, `tests/support/sp4_promotion_fixtures.py`, `tests/integration/test_sp4_skill_promotion.py`), refreshed `R10`–`R18` counts against the `487`-test `HEAD` suite plus exact `40`-node Stage-2 Round-19 `R19` (`39dcfc4`, `has_AttributeError: False`) RED, dual-Python `496 passed` (`487` SP4 + `9` arch), embedded `137`-mutant / `722`-assertion portable `sp4-4-mutation-runner`, and all `137` summary bullets (`1..137` 1-to-1 parity, `fixed here`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (test comment clarity, documentation parity, and self-contained runner synchronization).
   2. Restore, rollback, migration: `not applicable` (static test/doc artifacts without persisted schema changes).
   3. Old binaries/data, version fences: `fixed here` (historical `R10`–`R19` RED snapshots pinned by exact commit SHA against `487`-test `HEAD` suite).
   4. Every path to same invariant: `fixed here` (automated doc parity audit verifies `0` `- item\n  \t\t` misattributions outside continuation descriptions, `123` Fix Notes, `0` bare `not applicable` rows in Round-15..19, `0` host leaks, `137` summary bullets, and `137/137` runner parity).
   5. Concurrency, shutdown, cutoffs: `not applicable` (static documentation and sequential temp-copy test runner).
   6. Authority, identity, scope: `holds` (strictly confined to Stream C owned files `tests/` and `docs/`; zero `src/` edits).
   7. Fail closed at limits/unknown: `holds` (`_verify_call_failures` enforces exact per-node XML failure sets and call-phase tokens across all `137` mutants).
   8. What actually left and to whom: `not applicable` (internal review verification record and test suite).
   9. World outside daemon: `not applicable` (embedded runner executes strictly inside `tempfile.TemporaryDirectory()`).
   10. Evidence and oracles: `fixed here` (post-edit `uv`, `ruff`, `mypy`, `lint-imports`, Py `3.14.3` & `3.11.9` `496 passed`, `R10`–`R19` REDs, and extracted §7 `137/137 [KILLED]` across `722` node assertions executed cleanly).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 digests/REDs/embedded `137`-mutant runner/bullets `1..137`, and §8 `123` Fix Notes agreed at `8e077c3`; Round-20 `#245` repairs bullet `137`'s pre-Round-19 tag-set wording and updates to `527` tests, `143` mutants / `782` assertions, and `127` Fix Notes).

### Stage-2 Round-20 Fix Notes (`@codex-reviewer` `#245`: Findings #1–#4)

#### Stage-2 Round-20 Finding #1 (Lens 7, 4: Enforce strict ASCII `[0-9]` digits and `[ \t]` whitespace in Markdown ordered-list markers & fence info strings)
1. **Invariant:** Syntax-level Markdown parser constructs (ordered-list marker digits and fenced-code info-string trimming) must follow CommonMark ASCII character classes (`[0-9]`, `" \t"`) strictly rather than locale/Unicode `str.isdigit()`, `\d`, or `str.strip()` whitespace semantics.
2. **Sibling sweep:** Audited every regex, character class, and string trimmer in `tests/support/sp4_promotion_fixtures.py`: replaced `_ORD_MARKER_RE` `r"\d{1,9}[.)]"` with `r"[0-9]{1,9}[.)]"` (`:110`), tightened `_try_match_container`'s first-character guard from `ch.isdigit()` to `"0" <= ch <= "9"` (`:401`), and tightened fence info-string whitespace checking in `_iter_inline_blocks` from `info.strip()` to `info.strip(" \t")` (`:606`, `fixed here`); audited `_HTML_TAG_START_RE` (`[A-Za-z][A-Za-z0-9-]*`, already ASCII — holds), `_ATX_BODY_RE` (`(?:[ \t]|$)`, already ASCII — holds), `_measure_ws` (`ch in (" ", "\t")` — holds), `_consume_cols` (`" "` / `"\t"` — holds), `_is_setext_or_hr` (`" "` / `"\t"` — holds), `_ABS_POSIX_*_RE` & `_POSIX_SEG_CHARS` (`[^\s...]` applies to URL/path boundaries — holds), and `ev.task_id.strip()` in non-Markdown event validation (`:2906` — holds); added `6` Unicode digit ordered-list negative tests (`- **Read\n\u0662. ...`, `- **Read\n\u0662) ...`, `- **Read\n\uff12. ...`, `- **Read\n1\u0662. ...`, `> **Read\n\u0662. ...`, `\n\u0662. item\n\n    \`\`\`\n    **Read\n    \`\`\`\n    /builds/cache/**`) plus `3` `approve_merge`/`apply_default_switch` nodes (`wrap_unicode_ord_dot_list`, `wrap_unicode_ord_paren_quote`, `wrap_unicode_ord_indented_fence`), along with `allow_unicode_digit_after_ascii_in_ord_marker` and `allow_unicode_ord_list_first_char` mutants (`fixed here`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure in-memory pre-commit Markdown block scanner executing prior to any durable state mutation).
   2. Restore, rollback, migration: `not applicable` (static ASCII predicate fix with zero persisted store format or migration changes).
   3. Old binaries/data, version fences: `fixed here` (`8e077c3` fails all `12` Unicode ordered-list test nodes in `R20` with zero `AttributeError`s).
   4. Every path to same invariant: `fixed here` (`_ORD_MARKER_RE`, `_try_match_container`, and `_iter_inline_blocks` enforce ASCII `[0-9]` / `" \t"` across batch, merge, default switch, and accompanying resources).
   5. Concurrency, shutdown, cutoffs: `holds` (constant-time character comparisons keep `O(N)` block splitting unaffected).
   6. Authority, identity, scope: `holds` (blocks smuggling `/builds/cache/**` across fake Arabic-Indic `\u0662.` or fullwidth `\uff12.` "list" boundaries into `OWNER` scope).
   7. Fail closed at limits/unknown: `fixed here` (non-ASCII digits and non-ASCII fence whitespace no longer open or mask CommonMark list/fence contexts, leaving suspicious emphasis pairs intact).
   8. What actually left and to whom: `holds` (legitimate ASCII `1.`..`999999999.` lists and ASCII fence info strings remain unaffected).
   9. World outside daemon: `not applicable` (in-memory gate without filesystem, network, or OS locale calls).
   10. Evidence and oracles: `fixed here` (3,000-seed differential/soundness fuzzing against `markdown_it("commonmark")`, `R20` `8e077c3` baseline, plus `allow_unicode_digit_after_ascii_in_ord_marker` `1` node and `allow_unicode_ord_list_first_char` `6` nodes killed).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 digests/`R20`/bullets `#59, #69, #94, #102, #138..#139`, and §8 describe ASCII `[0-9]` / `" \t"` consistently).

#### Stage-2 Round-20 Finding #2 (Lens 4: Implement CommonMark §4.6 Type 1–6 HTML block paragraph interruption & safe unmatched closing inline tags)
1. **Invariant:** Line-start CommonMark §4.6 Type 1–6 HTML blocks (at 0–3 visual columns indent, including when preceded by container exit) must interrupt open paragraphs and stay open until their §4.6 end condition, whereas Type 7 constructs remain inline in active paragraphs and unmatched known HTML closing tags cannot synthesize spurious root POSIX paths.
2. **Sibling sweep:** Audited `_iter_inline_blocks`, `_match_html_block_open`, `_strip_tags_and_scan_attrs`, and `_HTML_BLOCK_OR_VOID_TAGS` in `tests/support/sp4_promotion_fixtures.py`: added `_HTML_BLOCK_TYPE1_OPEN_RE`, `_HTML_BLOCK_TYPE1_CLOSE_RE`, `_HTML_BLOCK_TYPE2_CLOSE_RE`, `_HTML_BLOCK_TYPE3_CLOSE_RE`, `_HTML_BLOCK_TYPE4_OPEN_RE`, `_HTML_BLOCK_TYPE4_CLOSE_RE`, `_HTML_BLOCK_TYPE5_CLOSE_RE`, `_HTML_BLOCK_TYPE6_OPEN_RE` (`62` Type 6 tags with ASCII `[ \t]|/?>|$`), and `_match_html_block_open` (`:112-126`, `:418-432`); tracked `open_html: tuple[re.Pattern[str] | None, int] | None` inside `_iter_inline_blocks` (`:442`, `:525-546`, `:611-623`) so Types 1–6 interrupt active paragraphs (`ws_cols <= 3`), close outer unmatched containers on `not all_matched`, preserve Type 1–5 blocks (including `<!--\n> **Read\n/builds/cache/**\n-->` and `<script>\n**Read\n\n/2026**\n</script>`) across blank lines until `close_re`, terminate Type 6 blocks on blank lines (`close_re is None`), exit cleanly when enclosing containers close (`matched < block_depth`), and leave Type 7 (`<span>`, `</script>`, `<br>`, `<hgroup>`, `<!doctype html>`) inline (`fixed here`); added `_HTML_INLINE_CLOSE_TAGS` (`34` inline tags) and `_HTML_SAFE_UNMATCHED_CLOSE_TAGS = _HTML_BLOCK_OR_VOID_TAGS | _HTML_INLINE_CLOSE_TAGS` (`109` tags total, `:206-242`) so unmatched known closing tags (`</div>`, `</span>`, `</script>`) emit `" "` after `_starts_with_abs_posix` (`:933-938`) while unknown close tags (`</builds/cache/>`, `</etc>`) still fail closed via `/{raw_name}{attrs}` (`fixed here`); audited `_HTML_TAG_START_RE` & `_html_attrs_have_abs_posix` (attribute checks still run before close-tag replacement — holds); added `10` negative cases (`covers`, lines `2672-2681`), `html_block_interrupts_paragraph_clean` (`21` Type 1–7 cases x 3 gates), and mutants `#140..#143` (`fixed here`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (stateless pre-commit parser state tracked strictly on the call stack inside `_iter_inline_blocks`).
   2. Restore, rollback, migration: `not applicable` (zero persisted records or schema changes).
   3. Old binaries/data, version fences: `fixed here` (`8e077c3` fails all `3` `html_block_interrupts_paragraph_clean` nodes cleanly in `R20` with `0` `AttributeError`s).
   4. Every path to same invariant: `fixed here` (`_iter_inline_blocks` and `_strip_tags_and_scan_attrs` enforce CommonMark §4.6 Type 1–6 interruption and `_HTML_SAFE_UNMATCHED_CLOSE_TAGS` uniformly across batch, merge, default switch, and accompanying resources).
   5. Concurrency, shutdown, cutoffs: `holds` (HTML open state uses single compiled regex / `frozenset` lookups in `O(1)` per line; `html_block_depth2000_nested_list_stress` and `3,000`-seed fuzzing stay linear).
   6. Authority, identity, scope: `holds` (Type 7 tags like `<span>`/`</script>`/`<br>`/`<hgroup>`/`<!doctype html>`, indented `\t<div>`, and multi-line Type 1–2 blocks still hold open spans across `/builds/cache/**` / `/2026**` and fail closed).
   7. Fail closed at limits/unknown: `fixed here` (`_starts_with_abs_posix` & `_html_attrs_have_abs_posix` still reject `</builds/cache/>` and `<div title="/etc">` even on safe close tags; unknown close tags emit `/{raw_name}{attrs}`).
   8. What actually left and to whom: `fixed here` (`html_block_interrupts_paragraph_clean` promotes cleanly across `batch`/`merge`/`default_switch` with `()` instead of false-positively rejecting multi-block `See **/file.md\n<menu>\ndocs/**\n</menu>` or `</div>`).
   9. World outside daemon: `not applicable` (pure in-memory text inspection with zero network, file, or subprocess calls).
   10. Evidence and oracles: `fixed here` (`3,000`-seed clean & adversarial differential fuzzing against `markdown_it("commonmark")` passed `100%`, plus mutants `#140..#143` killed cleanly).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 bullets `#59, #69, #93, #102, #140..#143`, and §8 match exact symbols and node counts).

#### Stage-2 Round-20 Finding #3 (Lens 10: Stabilize `nested_list_depth_continuation_scaling` against `(0.54s, 0.70s)` runtime flake)
1. **Invariant:** Linear-scaling ratio assertions and their corresponding mutation expected-failure tokens must provide enough problem-size separation between $O(N)$ and $\Theta(D^2)$ execution that normal host scheduler variance cannot mask or invert the oracle.
2. **Sibling sweep:** Audited `tests/integration/test_sp4_skill_promotion.py` (`test_project_content_gate_linear_scaling_ratio_on_large_html_inputs`, lines `3291-3352`) and all `143` `EXPECTED_FAILURES` entries in `§7` `sp4-4-mutation-runner`: raised `nested_list_depth_continuation_scaling` `n_large` from `3000` to `5000` (`:3325`, keeping `n_small=300`) so `O(N)` runtime stays well under `0.10s` while quadratic mutants (`#135` & `#136`) exceed `0.70s` cleanly even under host load, and updated `#135`/`#136` `EXPECTED_FAILURES` call tokens to `('AssertionError:', 'nested_list_depth_continuation_scaling:', 'assert dt_large')` so either sub-limit failure (`dt_large < 0.70` or ratio assertion) matches strictly (`fixed here`); audited all `4` sibling ratio cases (`comment_unclosed_with_gt`, `comment_early_close_then_unclosed`, `angle_numeric_unclosed_with_gt`, `html_attr_unclosed_with_gt`, all using `n_small=2000`/`n_large=20000` separation — holds) and all `24` stress tests (`nested_list_depth2000_*`, `html_block_depth2000_nested_list_stress`, lines `3145-3289` — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (in-memory timing benchmark inside integration test suite).
   2. Restore, rollback, migration: `not applicable` (test parameter update with zero stored state).
   3. Old binaries/data, version fences: `fixed here` (`39dcfc4` still fails `nested_list_depth_continuation_scaling` deterministically at `n_large=5000` with `24.020s` in refreshed `R19`).
   4. Every path to same invariant: `fixed here` (all `5` ratio checks and `#135`/`#136` runner tokens enforce decisive `O(N)` vs `O(N^2)` margins).
   5. Concurrency, shutdown, cutoffs: `fixed here` (raising `n_large=5000` eliminates the narrow `(0.54s, 0.70s)` timing flake under concurrent load).
   6. Authority, identity, scope: `holds` (test-only oracle hardening; zero weakening of thresholds or acceptance criteria).
   7. Fail closed at limits/unknown: `fixed here` (`assert dt_large < 0.70` and ratio guard stay intact and non-relaxed; expected-failure token still requires `AssertionError:` on the exact node).
   8. What actually left and to whom: `not applicable` (timing test oracle internal to pytest and mutation runner).
   9. World outside daemon: `holds` (accounts cleanly for shared CPU scheduler jitter without external timers/daemons).
   10. Evidence and oracles: `fixed here` (`527 passed` cleanly on both Python `3.14.3` and `3.11.9`, and mutants `#135`/`#136` both killed cleanly with exit `1`).
   11. Document agrees with itself: `fixed here` (§7 bullets `#135`–`#136`, embedded runner `EXPECTED_FAILURES`, and §8 report `n_large=5000` and exact tokens).

#### Stage-2 Round-20 Finding #4 (Lens 11: Repair bullet `137` tag-set wording mismatch and synchronize §1/§6/§7/§8)
1. **Invariant:** Every section of the test-pack document (`§1` limitations, `§6` summary, `§7` SHA-256 digests, `R10`–`R20` RED logs, embedded runner, bullet ledger, and `§8` Fix Notes) must reflect the exact committed constants, test counts, and mutant sets with zero stale figures.
2. **Sibling sweep:** Audited `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md` across `§1` (`:11`), `§6` (`:125`), `§7` (`R10`–`R20`, SHA-256 digests, `527`-test summary, `143`-mutant/`782`-assertion portable runner, bullets `1..143`), and `§8` (`127` Fix Notes): corrected bullet `137`'s pre-Round-19 baseline description from `19` to the actual `38`-tag explicit block set (`52` total including `14` `_HTML_VOID_TAGS`), documented CommonMark §4.6 Type 1–6 paragraph interruption + ASCII `[0-9]` / `" \t"` enforcement + Type 7 `<span>` / unmatched closing inline tags in `§1` and `§6`, updated `§7` SHA-256 digests, refreshed `R10`–`R19` against the `518`-test `HEAD` suite + exact `15`-node `R20` (`8e077c3`), spliced the `143`-mutant / `782`-assertion portable runner, updated impacted bullets `28, 37, 59, 69, 93, 94, 102, 127, 135..137`, added bullets `138..143`, and appended `Stage-2 Round-20 Fix Notes` (`fixed here`); audited all earlier Round-1 through Round-19 bullets and Fix Notes (`0` stale tag-set counts — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (documentation and embedded runner synchronization without persistent state transitions).
   2. Restore, rollback, migration: `not applicable` (markdown specification note with zero storage schema impact).
   3. Old binaries/data, version fences: `fixed here` (all historical `R10`–`R20` RED baselines pinned by exact baseline SHA against `518`-test `HEAD`).
   4. Every path to same invariant: `fixed here` (automated parity script checks `§1`/`§6`/`§7`/`§8` counts, `143/143` runner vs bullet bijection, `782` assertions, `127` Fix Notes, `0` bare `not applicable` rows in Round-15..20, `0` host-path leaks, and live SHA-256 digests).
   5. Concurrency, shutdown, cutoffs: `not applicable` (static documentation and sequential temp-copy runner).
   6. Authority, identity, scope: `holds` (strictly confined to Stream C owned files `tests/` and `docs/`; zero `src/` edits).
   7. Fail closed at limits/unknown: `holds` (`_verify_call_failures` enforces exact per-node JUnit XML failure sets and call-phase tokens across all `143` mutants).
   8. What actually left and to whom: `not applicable` (internal review verification record and test suite).
   9. World outside daemon: `not applicable` (embedded runner executes strictly inside `tempfile.TemporaryDirectory()`).
   10. Evidence and oracles: `fixed here` (post-final-edit `uv`, `ruff`, `mypy`, `lint-imports`, Py `3.14.3` & `3.11.9` `527 passed`, parity audit, and extracted §7 `143/143 [KILLED]` across `782` node assertions verified cleanly).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 digests/REDs/embedded `143`-mutant runner/bullets `1..143`, and §8 `127` Fix Notes agreed at `595f984`; Round-21 `#257` reconciles the `4` sibling ratio test names & `2000`/`20000` bounds in Round-20 Finding #3 and updates to `552` tests, `148` mutants / `829` assertions, and `130` Fix Notes).

### Stage-2 Round-21 Fix Notes (`@codex-reviewer` `#257`: Findings #1–#3)

#### Stage-2 Round-21 Finding #1 (Lens 7: Enforce CommonMark §6.6 ASCII closing-tag grammar before suppressing or matching closing HTML tags)
1. **Invariant:** Suppressing or matching an HTML closing tag must require syntactically valid CommonMark §6.6 closing-tag grammar (`</tagname` followed solely by optional ASCII whitespace ` \t\n\f\r` and `>`), so slash-bearing, attribute-bearing, or non-ASCII-whitespace closing tags still reach POSIX path detection.
2. **Sibling sweep:** Audited `_HTML_TAG_START_RE`, `_ASCII_HTML_WS`, `_extract_html_attr_values`, and `_strip_tags_and_scan_attrs` in `tests/support/sp4_promotion_fixtures.py`: introduced `_ASCII_HTML_WS = frozenset(" \t\n\f\r")`, tightened `_HTML_TAG_START_RE` to `re.compile(r"<(/?)([A-Za-z][A-Za-z0-9-]*)(?=[ \t\n\f\r/>])", re.ASCII)`, enforced `raw_rest.strip(" \t\n\f\r") == ""` for **every** `is_close` tag (covering both matched `open_counts` closing tags like `<span>a</span/>` / `<span>a</span x=1>` and unmatched closing tags in `_HTML_SAFE_UNMATCHED_CLOSE_TAGS`, while reading `gt` directly via `block.find(">", hdr.end(), min(text_len, last_gt + 1))` without attribute-quote scanning for `is_close` and keeping open tags restricted to `raw_rest == "" or raw_rest == "/" or raw_rest[0] in _ASCII_HTML_WS` and `raw_rest[-2] in _ASCII_HTML_WS`), and replaced `.isspace()` in `_extract_html_attr_values` with `_ASCII_HTML_WS` (`fixed here`); audited `_has_balanced_outer_inline_pair` (`\s`/`.isspace()` matches CommonMark §6.2 Unicode whitespace flanking — holds) and `_ABS_POSIX_*_RE` (`\s` path boundaries — holds); added `9` closing-tag negative cases in `covers` (`See </span/> here.`, `See </DIV/> here.`, `See </script /> here.`, `See </span x=1> here.`, `See </span\u00a0> here.`, `See <span>a</span/> here.`, `See <span>a</span x=1> here.`, `See </span>/builds/cache/ here.`, `See </span >/2026 here.`), clean valid ASCII-whitespace closing tags `</span >`, `</span\t>`, `</span\n>`, `</span\x0c>` inside `html_block_interrupts_paragraph_clean`, `wrap_malformed_close_slash` & `wrap_malformed_close_attr` (`4` merge/default-switch nodes), plus `allow_malformed_slash_or_attr_close_tag` mutant (`fixed here`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure in-memory HTML tag scanner executing before any store write).
   2. Restore, rollback, migration: `not applicable` (zero persisted schema or migration state touched).
   3. Old binaries/data, version fences: `fixed here` (`595f984` fails all `7` malformed/Unicode closing-tag `covers` cases plus all `4` `approve_merge`/`apply_default_switch` nodes cleanly with `0` `AttributeError`s).
   4. Every path to same invariant: `fixed here` (`is_close` grammar enforces `raw_rest.strip(" \t\n\f\r") == ""` and `_HTML_TAG_START_RE` (`re.ASCII`) uniformly across matched and unmatched closing tags in batch, merge, default switch, and accompanying resources).
   5. Concurrency, shutdown, cutoffs: `holds` (constant-time `strip(" \t\n\f\r")` / `_ASCII_HTML_WS` checks preserve strict `O(N)` scanning).
   6. Authority, identity, scope: `holds` (prevents hiding `/span/`, `/DIV/`, `/script`, or `/builds/cache/` inside bogus closing tags across `OWNER` promotion).
   7. Fail closed at limits/unknown: `fixed here` (`</span/>`, `</DIV/>`, `</script />`, `</span x=1>`, `</span\u00a0>`, `<span>a</span/>`, and `<span>a</span x=1>` fall through to angle/fallback scanning and reject `INVALID_INPUT`).
   8. What actually left and to whom: `fixed here` (syntactically valid `</span >`, `</span\t>`, `</span\n>`, `</span\x0c>`, `</div>` continue promoting cleanly with `()` when safe).
   9. World outside daemon: `not applicable` (pure in-memory string inspection without external I/O or HTML engines).
   10. Evidence and oracles: `fixed here` (3,000-seed soundness & clean fuzzing against `markdown_it("commonmark")` passed `100%`, `drop_single_component_root_path_regex` kills `29` nodes, and `allow_malformed_slash_or_attr_close_tag` kills `6` nodes).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 `R21`/bullets `#28, #69, #143, #144`, and §8 document exact §6.6 closing-tag rules).

#### Stage-2 Round-21 Finding #2 (Lens 4: Use strict CommonMark §2.1 ASCII line endings & `re.ASCII` across block/HTML regexes)
1. **Invariant:** Block line splitting and CommonMark §4.6 HTML block/tag regex matching must honor CommonMark §2.1 ASCII line endings (`\r\n`, `\n`, `\r`) and ASCII tag spellings/whitespace (`re.ASCII`) strictly rather than Python Unicode line-break (`str.splitlines()`) or Unicode case-folding rules.
2. **Sibling sweep:** Audited every `.splitlines()` call and every regex in `tests/support/sp4_promotion_fixtures.py`: introduced `_COMMONMARK_LINE_SPLIT_RE = re.compile(r"\r\n|\n|\r")` and `_split_commonmark_lines(text)` replacing `text.splitlines()` inside `_iter_inline_blocks` (`fixed here`); added `| re.ASCII` to `_HTML_BLOCK_TYPE1_OPEN_RE`, `_HTML_BLOCK_TYPE1_CLOSE_RE`, `_HTML_BLOCK_TYPE6_OPEN_RE`, and `_HTML_TAG_START_RE` (`fixed here`); audited `_HTML_BLOCK_TYPE4_OPEN_RE` (`<![A-Z]`, already ASCII range — holds), `_ORD_MARKER_RE` (`[0-9]{1,9}[.)]`, already ASCII range — holds), `_ATX_BODY_RE` (`#{1,6}(?:[ \t]|$)`, already ASCII — holds), `_FENCE_BODY_RE` (matches single line pre-split by `_split_commonmark_lines` — holds), and `propose_variant_merge` diffing at `:1924-1925` (unified file diff outside CommonMark block parsing — holds); added `8` Unicode line-separator & long-`s` negative cases in `covers` (`\u2028`, `\u2029`, `\x0b`, `\x0c`, `\x85`, `\n<div>\n\u2028\nSee **Read\n\u2028\n/builds/cache/**\n</div>`, `\nSee **Read\n<\u017fcript>\n/builds/cache/**`, `\nSee **Read\n<\u017fection>\n/builds/cache/**`), direct `_sp4_fixtures._iter_inline_blocks` Type 1 non-ASCII close regression check in `test_project_content_gate_allows_clean_relative_paths`, clean `\r\r` / `\r\n` & `\u2028` Type 6 preservation in `html_block_interrupts_paragraph_clean`, `wrap_unicode_line_sep_para` & `wrap_unicode_long_s_script` (`4` merge/default-switch nodes), plus mutants `#145..#148` (`split_unicode_line_separators`, `drop_re_ascii_on_html_block_type1_open`, `drop_re_ascii_on_html_block_type1_close`, `drop_re_ascii_on_html_block_type6`, `fixed here`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (stateless pre-commit parser splitter with zero persisted write state).
   2. Restore, rollback, migration: `not applicable` (zero storage format or migration schema changes).
   3. Old binaries/data, version fences: `fixed here` (`595f984` fails all `8` line-separator/long-`s` `covers` cases, `test_project_content_gate_allows_clean_relative_paths`, and `4` merge/default-switch nodes cleanly in `R21` with `0` `AttributeError`s and `0` `ImportError`s across `R10`–`R21`).
   4. Every path to same invariant: `fixed here` (`_split_commonmark_lines` and `re.ASCII` regexes apply uniformly across batch, merge, default switch, and accompanying resources).
   5. Concurrency, shutdown, cutoffs: `holds` (compiled regex split keeps strict `O(N)` time with zero per-line Unicode separator surprises).
   6. Authority, identity, scope: `holds` (blocks smuggling `/builds/cache/**` past paragraph breaks via `\u2028`/`\u2029`/`\x0b`/`\x0c`/`\x85` or Unicode case-folded `<ſcript>`/`<ſection>`/`</ſcript>` HTML tags).
   7. Fail closed at limits/unknown: `fixed here` (non-ASCII line separators and non-ASCII tag spellings never interrupt paragraphs or close Type 1/6 blocks).
   8. What actually left and to whom: `fixed here` (`\r\r`, `\r\n`, and `<div>\n\u2028\nSee **/file.md\n\ndocs/**\n</div>` split solely on CommonMark ASCII blank lines and promote cleanly with `()`).
   9. World outside daemon: `not applicable` (pure in-memory text inspection without locale/OS I/O).
   10. Evidence and oracles: `fixed here` (`FUZZ_3000_OK` `1,500` soundness + `1,500` clean seeds against `markdown_it("commonmark")` passed `100%`, and mutants `#145..#148` killed cleanly).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 `R21`/bullets `#59, #69, #145..#148`, and §8 document exact helper and regex names).

#### Stage-2 Round-21 Finding #3 (Lens 11: Reconcile Round-20 Finding #3 ratio test names & synchronize §1/§6/§7/§8)
1. **Invariant:** Fix Notes and doc summaries must name the exact parametrized test IDs, line ranges, bounds, digests, RED counts, and killed mutant ledgers present in the tested code.
2. **Sibling sweep:** Audited `docs/notes/2026-12-06-sp4-4-promotion-test-pack.md` across `§1` (`:11`), `§6` (`:125`), `§7` (`R10`–`R21`, SHA-256 digests, `552`-test summary, `148`-mutant / `829`-assertion portable runner, bullets `1..148`), and `§8` (`130` Fix Notes): corrected Round-20 Finding #3's sibling sweep to cite the exact `4` `test_project_content_gate_linear_scaling_ratio_on_large_html_inputs` cases (`comment_unclosed_with_gt`, `comment_early_close_then_unclosed`, `angle_numeric_unclosed_with_gt`, `html_attr_unclosed_with_gt`, `n_small=2000`/`n_large=20000`, `tests/integration/test_sp4_skill_promotion.py:3291-3352`), updated `§1`/`§6`/`§7` test counts (`552` total = `543` SP4 + `9` arch; `229` `covers`; `53 x 2 = 106` `approve_merge`/`default_switch`), refreshed `R10`–`R20` + added `24`-node `R21` (`595f984`), refreshed SHA-256 digests, spliced the `148`-mutant / `829`-assertion portable runner, updated impacted bullets `28, 59, 69, 143` + added `144..148`, and appended `Stage-2 Round-21 Fix Notes` (`fixed here`); audited all earlier Round-1 through Round-20 notes (`0` remaining scaling-case name mismatches — holds).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (documentation and embedded runner synchronization with zero durable state transitions).
   2. Restore, rollback, migration: `not applicable` (markdown note without schema or persistence impact).
   3. Old binaries/data, version fences: `fixed here` (all `12` historical `R10`–`R21` RED snapshots pinned cleanly against `543`-test `HEAD` with `0` `ImportError`s).
   4. Every path to same invariant: `fixed here` (automated parity check enforces `148/148` runner vs bullet bijection, `829` assertions, `130` Fix Notes, `0` bare `not applicable` rows in Round-15..21, `0` host leaks, and live SHA-256 digests).
   5. Concurrency, shutdown, cutoffs: `not applicable` (static markdown documentation and sequential temp-copy runner).
   6. Authority, identity, scope: `holds` (strictly confined to Stream C owned files `tests/` and `docs/`; zero `src/` edits).
   7. Fail closed at limits/unknown: `holds` (`_verify_call_failures` enforces exact per-node JUnit XML failure sets and call-phase tokens across all `148` mutants).
   8. What actually left and to whom: `not applicable` (internal review verification record and test suite).
   9. World outside daemon: `not applicable` (embedded runner executes strictly inside `tempfile.TemporaryDirectory()`).
   10. Evidence and oracles: `fixed here` (post-final-edit `uv`, `ruff`, `mypy`, `lint-imports`, Py `3.14.3` & `3.11.9` `552 passed`, parity audit, and extracted §7 `148/148 [KILLED]` across `829` node assertions verified cleanly).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 digests/REDs/embedded `148`-mutant runner/bullets `1..148`, and §8 `130` Fix Notes agree at `6c6e58e`; Round-22 `#263` subsequently added the `3` `close_tag_*` scaling-ratio tests, updating to `555` tests, `150` mutants / `840` assertions, and `131` Fix Notes).

### Stage-2 Round-22 Fix Notes (`@reviewer` `#263`: Finding #1)

#### Stage-2 Round-22 Finding #1 (Lens 5: Anchor closing HTML tag scanning in $O(N)$ via `_HTML_CLOSE_TAG_END_RE` & C slash prefilter)
1. **Invariant:** Closing HTML tag grammar validation must fail at the very first disallowed character directly at the tag boundary rather than searching forward for an arbitrary closing delimiter, so unclosed or malformed closing-tag prefixes never trigger quadratic rescanning across long payloads with a trailing `>`.
2. **Sibling sweep:** Audited `_strip_tags_and_scan_attrs`, `_find_html_tag_end`, `_has_raw_abs_posix`, `_peel_markdown_and_boundaries`, HTML comment scanning, and fallback `<...` angle scanning in `tests/support/sp4_promotion_fixtures.py`: replaced `block.find(">", hdr.end(), min(text_len, last_gt + 1))` + `raw_rest` slicing/quote-skipping branching inside `_strip_tags_and_scan_attrs` with `_HTML_CLOSE_TAG_END_RE = re.compile(r"[ \t\n\f\r]*>", re.ASCII)` matched strictly at `hdr.end()` when `hdr.group(1)` is `"/"` (`:249`, `:907-926`), so every rejected closing tag fails at the very first `<` or non-ASCII-whitespace char in disjoint intervals (`O(N)` worst-case time and zero intermediate slice allocations), while splitting out the opening-tag `else:` branch (`gt_open = _find_html_tag_end(...)` at `:927-971`) (`fixed here`); added `_POSIX_LEFT_CHARS = frozenset("([\"'=,:`")` and `_has_candidate_abs_slash(text)` C `text.find("/")` prefilter (`pos == 0 or (prev := text[pos - 1]) in _POSIX_LEFT_CHARS or prev.isspace()` and `text[pos + 1] != "/"`) inside `_has_raw_abs_posix` (`:79`, `:672-692`, verified `100%` equivalent to `_ABS_POSIX_MULTI_RE`/`_ABS_POSIX_ROOT_RE` lookbehinds across all `1,114,112` Unicode codepoints) so 20,000-tag close-tag inputs drop from `0.85s` to `0.098s–0.276s` (`fixed here`); audited all sibling forward scans inside `_strip_tags_and_scan_attrs` (`<!--` bounded by `last_comment_end + 3`, fallback `<` bounded by `next_lt = block.find("<", lt + 1, search_end)` before `block.find(">", ...)`, opening tags via linear `_find_html_tag_end` — holds); added clean `\r`/`\x0c` closing-tag assertions in `test_project_content_gate_allows_clean_relative_paths` (`:2891-2892`) plus `expected: bool` parameterization and `3` `O(N)` ratio tests (`close_tag_unclosed_with_gt` `expected=True`, `close_tag_nbsp_unclosed_with_gt` `expected=True`, `close_tag_whitespace_unclosed_with_gt` `expected=False`) in `test_project_content_gate_linear_scaling_ratio_on_large_html_inputs` (`tests/integration/test_sp4_skill_promotion.py:3336-3384`) (`fixed here`); updated `#38, #78, #98..#100, #107, #112, #116, #143..#144`, split closing-tag inline space guard into `#150 insert_phantom_space_on_closing_inline_html_tags` (`12` nodes) + kept opening-tag guard `#100` (`6` nodes), added `#149 scan_unbounded_gt_on_close_tag` (`2` nodes), and synchronized `§1`/`§6`/`§7`/`§8` (`555` tests, `150` mutants / `840` assertions, `R10`–`R22`, `131` Fix Notes) (`fixed here`).
3. **Lens table:**
   1. Crash between durable steps: `not applicable` (pure in-memory tag and POSIX regex pre-commit check executing before any durable store write).
   2. Restore, rollback, migration: `not applicable` (zero schema, storage format, or persistence state changes).
   3. Old binaries/data, version fences: `fixed here` (`6c6e58e` fails both `close_tag_unclosed_with_gt` (`25.647s`) and `close_tag_whitespace_unclosed_with_gt` (`26.374s`) cleanly in `R22` with `0` `AttributeError`s across `R11`–`R22` and `0` `ImportError`s across all `13` snapshots `R10`–`R22`).
   4. Every path to same invariant: `fixed here` (`_HTML_CLOSE_TAG_END_RE.match(block, hdr.end())` and `_has_candidate_abs_slash` enforce strict `O(N)` scanning across batch promotion, variant merge, default switch, and accompanying resources via `_has_abs_posix_path`).
   5. Concurrency, shutdown, cutoffs: `fixed here` (closing-tag scanning runs strictly `O(N)` in disjoint `[hdr.end(), first_non_ws]` intervals with `2000`/`20000` payloads staying under `0.28s` and clean `< 0.70s` / `1.8x` ratio bounds).
   6. Authority, identity, scope: `holds` (strictly confined to Stream C owned files `tests/` and `docs/` with `0` `src/` changes; security acceptance/rejection decisions are preserved identically across valid/invalid closing tags).
   7. Fail closed at limits/unknown: `fixed here` (`</a xxx...>`, `</span\u00a0...>`, `</span/>`, `</span x=1>` fail `_HTML_CLOSE_TAG_END_RE.match` immediately and fall through to angle/POSIX detection (`expected=True`), while `</span   ...>` with trailing `>` stays suppressed safely when trailing text is clean (`expected=False`)).
   8. What actually left and to whom: `holds` (benign `</span\r>`, `</span\x0c>`, `</span   ...>` inputs continue promoting cleanly with `()` and zero false rejections).
   9. World outside daemon: `not applicable` (pure in-memory Python string matching with zero file, network, or subprocess calls).
   10. Evidence and oracles: `fixed here` (`3,000`-seed differential/soundness fuzzing against `markdown_it("commonmark")` passed `100%`, `R22` TDD RED observed BEFORE edit and re-verified across `R10`–`R22`, `150/150` single-fault mutants killed across `840` assertions including `#149` & `#150`, and post-final-edit static/dual-Python `555 passed`).
   11. Document agrees with itself: `fixed here` (§1, §6, §7 SHA-256 digests/`R10`–`R22`/embedded `150`-mutant runner/bullets `1..150`, and §8 `131` Fix Notes match verbatim).
