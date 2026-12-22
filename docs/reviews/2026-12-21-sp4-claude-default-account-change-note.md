# SP4 O9/M2: the owner's Claude Code account replaces OpenRouter

**Reason:** owner decision of 2026-12-21: use Claude Code with its default account and model, not OpenRouter.
**Kind:** owner-requested change, not a review finding. It replaces "Anthropic direct: not probed, not authorised" in
`docs/notes/2026-12-05-sp4-0-o9-and-decisions.md`. It does not authorise a run: a native run still needs the owner's yes.

**Superseded in part:** Codex found R3-05 to R3-08 in this version: M2 tasks were not bound to the receipt, and the probe and
M2 loaders did not refuse a second token or a linked file. Current behaviour is in `2026-12-21-sp4-launch-and-account-simplification-fix-note.md`.

**Adversary:** none new. Mistakes to prevent: the account token going to another host, a review running on another
account than the one approved, and the token reaching a receipt or a log.

## What changed

- `_claude_account.py` (new, 40 lines) holds the three rules: the account digest, the settings file, the token's only host.
- The review host reads `~/.claude/superbrain-review.json` for this account. The interactive `settings.json` is not read
  or changed. The file has the same shape: `env` with `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_BASE_URL` and
  `ANTHROPIC_MODEL`.
- `probe_o9_hosts.py` has the target `claude` (in the default set) and writes `claude-code-o9-receipt.json`.
  `claude-openrouter` stays available and unchanged, but is no longer a default target.
- M2 native mode reads that receipt and that settings file only.

## Decisions

- **Separate token.** The review runs in an isolated home, so the interactive login is not visible to it. Copying the login
  file was rejected: a refresh inside the copy can sign the owner out. The owner creates the token with
  `claude setup-token`; no tool or agent handles it.
- **Exact model.** "Default" is pinned as one full name. On this machine `opus`, the configured default, resolves to
  `claude-opus-5-5` (observed 2026-12-21, Claude Code 2.1.353). An alias would let the model change under an old receipt.
- **OpenRouter code kept.** Existing receipts and about 40 host tests use it; removing it is not needed for this change.

## Observed on the installed host

In an empty home with the review flags: a made-up token gave `401 OAuth access token is invalid`, and no token gave
`Not logged in`. So the token in `--settings` is used, and the interactive login does not leak in. A run with a real
token has not been done.

## Invariants and sibling sweep

1. **The token goes only to `https://api.anthropic.com`.** Checked in the settings check used before every launch
   (`check_env_mapping_against_recipient`), in the probe loader and in the M2 loader. The base URL must be present.
2. **A review runs on the approved account only.** The account digest has its own prefix, so the same text used as an
   OpenRouter key is another account. Every token present must match. Authorised environment, settings file and staged
   settings all go through the same function. The Codex branch still refuses any Claude token.
3. **The token is never published.** It is excluded from the configuration digest and is on the M2 redaction list. The
   existing pattern also covers `sk-ant-`. Error messages name the key, not the value.

## Lens table

| Lens | Status | Reason |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Nothing new is written durably. |
| 2. Restore, rollback, migration | holds | Receipts keep their format; an OpenRouter receipt still verifies against `settings.json`. |
| 3. Version fences | holds | No schema change. `account_digest` is an opaque digest. |
| 4. Every path to the invariant | fixed here | One function decides for all callers; see the sweep. |
| 5. Concurrency and shutdown | not applicable | No thread or lock is involved. |
| 6. Authority, identity, scope | fixed here | A distinct account identity; approval stays per recipient. |
| 7. Fail closed | fixed here | Missing file, token, URL or model, or a second token, refuses before a launch (true for all three readers since R3-07). |
| 8. What left, and to whom | fixed here | The endpoint digest names Anthropic; the old approval for OpenRouter does not cover it. |
| 9. World outside the daemon | holds | The settings file is read by the existing pinned reader; links are refused (in all three readers since R3-08). |
| 10. Evidence and oracles | fixed here | Three tests, one with a real compiled host; seven broken variants are caught. |
| 11. Documents agree | fixed here | The decision note and the redesign proposal are updated. |

## Verification

3.14: Stream A 17; Stream D, M2 rehearsal and G2 42; host profile and native probe 150; architecture, config store and
review input 459 passed, 4 skipped. `ruff`, `mypy --strict`, `lint-imports` clean.
Pending: independent review, reseal, local 3B, hosted run, native run with a real token.
