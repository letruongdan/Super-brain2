"""The coding tools the brain can be connected to: one list for every command, check and plan that names them."""

from __future__ import annotations

from typing import Literal, get_args

HarnessId = Literal["claude-code", "codex", "opencode", "antigravity"]
CONNECTABLE_HARNESSES: tuple[HarnessId, ...] = get_args(HarnessId)

__all__ = ["CONNECTABLE_HARNESSES", "HarnessId"]
