"""The commands only the user may run, and the Codex rules text that asks about them.

A capture hook reads this in every process it starts, so it stays apart from the bootstrap planner.
"""

from __future__ import annotations

import json

AUTHORITY_ASK_COMMANDS: tuple[str, ...] = (
    "brain init",
    "brain review approve",
    "brain review reject",
    "brain apply",
    "brain rollback",
    "brain lesson confirm",
    "brain signer",
    "brain policy",
    "brain credential",
    "brain restore",
    "brain workspace link",
)

CODEX_LAYER2_RULES_FILENAME = "super-brain-layer2.rules"


def codex_layer2_rules_text() -> str:
    """Render checkout-local authority prompts for both CLI command spellings."""
    lines = ["# Managed by Super-brain. Use an approved bootstrap proposal to update."]
    for command in AUTHORITY_ASK_COMMANDS:
        pattern = json.dumps([["brain", "brain.exe"], *command.split()[1:]])
        lines.append(f'prefix_rule(pattern = {pattern}, decision="prompt")')
    return "\n".join(lines) + "\n"
