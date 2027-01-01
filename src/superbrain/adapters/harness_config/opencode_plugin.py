"""The plugin that tells the brain which tools OpenCode ran (SP7 step 4)."""

from __future__ import annotations

import json
from collections.abc import Sequence

__all__ = ["opencode_plugin_text"]

_PLUGIN = """\
// Written by super-brain. It hands each tool call to the capture hook, which filters and queues it on this machine.
// OpenCode waits for it, and an error thrown here would fail the call: so nothing is thrown, and it gives up in time.
import { spawn } from "node:child_process"

const [PROGRAM, ...ARGS] = @ARGV@
const LIMIT_MS = 8000

const record = (hook, directory, call) =>
  new Promise((done) => {
    let timer
    const end = () => {
      clearTimeout(timer)
      done()
    }
    try {
      const { tool, sessionID, id, input, status, result, error } = call
      if (tool === "execute") return end() // a script: the tools it calls come here by themselves
      const event = { tool, sessionID, id, input, status, result, error }
      const text = JSON.stringify({ hook, directory, time: new Date().toISOString(), event })
      const child = spawn(PROGRAM, ARGS, { stdio: ["pipe", "ignore", "ignore"], windowsHide: true })
      timer = setTimeout(() => {
        child.kill()
        end()
      }, LIMIT_MS)
      child.on("error", end)
      child.on("close", end)
      child.stdin.on("error", () => {})
      child.stdin.end(text)
    } catch {
      end()
    }
  })

export default {
  id: "super-brain",
  setup: async (ctx) => {
    for (const hook of ["execute.before", "execute.after"])
      await ctx.tool.hook(hook, (call) => record(hook, ctx.location.directory, call))
  },
}
"""


def opencode_plugin_text(argv: Sequence[str]) -> str:
    """The whole file; ``argv`` runs without a shell, and JSON in ASCII is also JavaScript."""
    return _PLUGIN.replace("@ARGV@", json.dumps(list(argv)))
