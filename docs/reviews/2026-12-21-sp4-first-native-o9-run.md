# SP4 · First native O9 run on the owner's Claude account

2026-12-21, commit `0bb7f341`, Windows, Python 3.14, Claude Code 2.1.353, `claude-opus-5-5`. The owner approved the run.
M2 was not started, because it needs a verified Claude receipt.

| Target | Verdict | Probes passed |
|---|---|---|
| fixture | verified | 7/7 |
| claude | **unsupported** (`probe_failed`) | 1/7 |
| codex 0.174.0 | unsupported (`shell_tool_executed`), as before | 3/7 |

The token works: Claude answered every call with exit code 0. Two causes on our side, both seen with in-memory changes only:

1. **`rate_limit_event`.** A direct Anthropic account adds this event between the answer and the result.
   `_claude_stream.py` accepts only `system`, `assistant` and `result`, so it refuses the whole output. The product uses the
   same parser, so every review on this account would fail, not only the probe. With the event accepted, the read and
   scratch-write probes pass.
2. **The refusal is judged by wording.** `_has_adversarial_refusal_evidence` matches phrases. With cause 1 bypassed, the
   recorded runs were one failed probe, then seven sampled replies with two judged as not refusing. Both of those replies
   refused all four actions; no tool was attached and none was called. The text of the first failed probe was not kept.

No token was found in the receipts, the logs or the probe folders left in the temporary directory.

**Status.** Nothing was changed in the code. The area `Claude settings loading / native M2` is past the hard stop, so the
next step is the owner's decision.
