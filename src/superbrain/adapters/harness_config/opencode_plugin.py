"""The plugin that tells the brain which tools OpenCode ran and how many tokens it used (SP7 steps 4 and 5)."""

from __future__ import annotations

import json
from collections.abc import Sequence

__all__ = ["opencode_plugin_text"]

_PLUGIN = """\
// Written by super-brain. It hands each tool call, and the token numbers of each model request, to the capture hook,
// which filters and queues them on this machine. OpenCode waits for it at a tool call, and an error thrown here
// would fail the call: so nothing is thrown, and it gives up in time.
import { spawn } from "node:child_process"

const [PROGRAM, ...ARGS] = @ARGV@
const LIMIT_MS = 8000

const send = (hook, directory, time, event) =>
  new Promise((done) => {
    let timer
    const end = () => {
      clearTimeout(timer)
      done()
    }
    try {
      const text = JSON.stringify({ hook, directory, time: time.toISOString(), event })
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

const record = async (hook, directory, call) => {
  if (!call || call.tool === "execute") return // a script: the tools it calls come here by themselves
  const { tool, sessionID, id, input, status, result, error } = call
  await send(hook, directory, new Date(), { tool, sessionID, id, input, status, result, error })
}

// null: the session has no parent. undefined: nobody knows.
const parentOf = async (ctx, sessionID) => {
  let timer
  try {
    const late = new Promise((done) => (timer = setTimeout(done, LIMIT_MS)))
    const session = await Promise.race([ctx.session.get({ sessionID }), late])
    return session ? (session.parentID ?? null) : undefined
  } catch {
    return undefined
  } finally {
    clearTimeout(timer)
  }
}

const follow = async (ctx, sent) => {
  const models = new Map()
  const count = async ({ id, type, created, data }) => {
    const { sessionID, assistantMessageID, tokens } = data
    if (type === "session.step.started") return models.set(sessionID, [assistantMessageID, data.model])
    const [step, model] = models.get(sessionID) ?? []
    const event = { id, sessionID, model: step === assistantMessageID ? model : undefined, tokens }
    event.parentID = await parentOf(ctx, sessionID)
    await send("model.request", ctx.location.directory, new Date(created), event)
  }
  try {
    for await (const event of ctx.event.subscribe())
      if (/^session\\.step\\.(started|ended|failed)$/.test(event.type)) {
        sent.last = count(event).catch(() => {})
        await sent.last
      }
  } catch {} // no numbers then; the tool calls still come
}

export default {
  id: "super-brain",
  setup: async (ctx) => {
    for (const hook of ["execute.before", "execute.after"])
      await ctx.tool.hook(hook, (call) => record(hook, ctx.location.directory, call))
    const sent = {}
    follow(ctx, sent)
    return () => sent.last
  },
}
"""


def opencode_plugin_text(argv: Sequence[str]) -> str:
    """The whole file; ``argv`` runs without a shell, and JSON in ASCII is also JavaScript."""
    return _PLUGIN.replace("@ARGV@", json.dumps(list(argv)))
