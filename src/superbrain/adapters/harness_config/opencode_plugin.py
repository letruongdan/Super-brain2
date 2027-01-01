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

// Whatever OpenCode waits for, it waits LIMIT_MS at most.
const within = (work) => {
  let timer
  const late = new Promise((done) => (timer = setTimeout(done, LIMIT_MS)))
  return Promise.race([work, late]).catch(() => {}).finally(() => clearTimeout(timer))
}

// null: the session has no parent. undefined: nobody knows.
const parentOf = async (ctx, sessionID) => {
  const session = await within((async () => ctx.session.get({ sessionID }))())
  return session ? (session.parentID ?? null) : undefined
}

const follow = async (ctx, steps) => {
  const open = (id, sessionID, model) => {
    const step = { sessionID, model }
    step.sent = new Promise((done) => (step.done = done))
    steps.set(id, step)
    return step
  }
  const count = async ({ id, type, created, data }) => {
    const { sessionID, assistantMessageID, tokens } = data
    if (type === "session.step.started") {
      // a session takes one step at a time, so an earlier one that was not reported never will be
      for (const [old, step] of steps)
        if (step.sessionID === sessionID && !step.sending) {
          steps.delete(old)
          step.done()
        }
      open(assistantMessageID, sessionID, data.model)
      return
    }
    const step = steps.get(assistantMessageID) ?? open(assistantMessageID, sessionID)
    step.sending = true
    try {
      const event = { id, sessionID, model: step.model, tokens }
      event.parentID = await parentOf(ctx, sessionID)
      await send("model.request", ctx.location.directory, new Date(created), event)
    } finally {
      steps.delete(assistantMessageID)
      step.done()
    }
  }
  try {
    for await (const event of await ctx.event.subscribe())
      if (/^session\\.step\\.(started|ended|failed)$/.test(event.type)) count(event).catch(() => {})
  } catch {} // no numbers then; the tool calls still come
}

export default {
  id: "super-brain",
  setup: async (ctx) => {
    const steps = new Map() // those whose numbers are not handed over yet
    const settle = async (rested) => {
      const mine = ([, step]) => !rested?.sessionID || step.sessionID === rested.sessionID
      const wanted = [...steps].filter(mine)
      await within(Promise.all(wanted.map(([, step]) => step.sent)))
      for (const [id] of wanted) steps.delete(id) // one that never ends is waited for once
    }
    const on = async (domain, hook, run) => {
      try {
        await ctx[domain].hook(hook, run)
      } catch {} // this version does not have it
    }
    const tool = (hook) => on("tool", hook, (call) => record(hook, ctx.location.directory, call))
    await within(
      Promise.all([
        tool("execute.before"),
        tool("execute.after"),
        // "opencode run" ends right after this one, often before the last step is reported
        on("session", "experimental.idle", settle),
      ]),
    )
    follow(ctx, steps)
    return () => settle()
  },
}
"""


def opencode_plugin_text(argv: Sequence[str]) -> str:
    """The whole file; ``argv`` runs without a shell, and JSON in ASCII is also JavaScript."""
    return _PLUGIN.replace("@ARGV@", json.dumps(list(argv)))
