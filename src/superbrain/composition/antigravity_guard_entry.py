"""``PreToolUse`` hook of Antigravity: refuse the commands that only the owner may run (spec 11.3, layer 2).

It reads one call on stdin and answers ``deny`` for an authority command, else nothing, which leaves the decision to
Antigravity. It is a reminder for an agent that forgot the rule, not a lock: an unusual spelling passes, and
Antigravity goes on when a hook fails. What stops the command is that the daemon wants the owner's signature.
"""

from __future__ import annotations

import json
import re
import sys

from superbrain.adapters.harness_config.bootstrap_templates import AUTHORITY_ASK_COMMANDS

__all__ = ["authority_command", "main"]

_MAX_INPUT = 1_048_576
# Quotes are not looked at: every shell reads them another way, and a wrong guess hides a command. So a text with a
# separator and then an authority command in it is refused too, and the agent goes on without that text.
_SEPARATORS = re.compile(r"[;&|\r\n]+")
_WORDS = re.compile(r"""(?:"[^"]*"|'[^']*'|[^\s"'])+""")
_PROGRAMS = frozenset({"brain", "brain.exe"})
_AUTHORITY = tuple(tuple(command.split()[1:]) for command in AUTHORITY_ASK_COMMANDS)


def authority_command(line: str) -> str | None:
    """The authority command that one of the commands in ``line`` starts with."""
    for part in _SEPARATORS.split(line):
        words = [word.strip("\"'") for word in _WORDS.findall(part)]
        if not words or words[0].replace("\\", "/").rsplit("/", 1)[-1].lower() not in _PROGRAMS:
            continue
        given = tuple(word for word in words[1:] if not word.startswith("-"))
        for command in _AUTHORITY:
            if given[: len(command)] == command:
                return " ".join(("brain", *command))
    return None


def main() -> int:
    try:
        call = json.loads(sys.stdin.buffer.read(_MAX_INPUT))["toolCall"]
        found = authority_command(call["args"]["CommandLine"]) if call["name"] == "run_command" else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return 0
    if found is not None:
        reason = f"Only the owner may run `{found}`, in their own terminal. Tell them what to run, then go on."
        sys.stdout.write(json.dumps({"decision": "deny", "reason": reason}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
