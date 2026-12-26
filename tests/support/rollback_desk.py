"""A checkout with a bootstrapped harness, for the tests of what a rollback gives back (F172)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from superbrain.core.errors import BrainError, ErrorCode
from tests.integration.test_i3_rereview_bootstrap_and_handoff import OWNER, _Ctx, _open_ctx, _ws_dict

RULES = ".codex/rules/super-brain-layer2.rules"
USER_FILES = {
    "claude-code": {
        "CLAUDE.md": "# Mine\n",
        ".mcp.json": '{\n  "mcpServers": {\n    "other": {\n      "command": "x"\n    }\n  }\n}\n',
        ".claude/settings.local.json": '{\n  "model": "m"\n}\n',
    },
    "codex": {
        "AGENTS.md": "# Mine\n",
        ".codex/config.toml": 'model = "m"\n',
        ".codex/hooks.json": '{\n  "note": "mine"\n}\n',
    },
}
"""What the user has in the shared files before the first bootstrap."""


def edit(path: Path) -> None:
    """A change of the user's own, outside the part the brain manages."""
    text = path.read_text("utf-8")
    if path.suffix == ".json":
        text = text.replace("{\n", '{\n  "added": 1,\n', 1)
    else:
        text += '\n# added\n' if path.suffix == ".md" else '\n[added]\nx = 1\n'
    path.write_text(text, "utf-8", newline="")


@dataclass
class Desk:
    ctx: _Ctx
    harness: Any
    checkout: Path
    old: Path
    new: Path

    def files(self) -> dict[str, bytes]:
        return {
            path.relative_to(self.checkout).as_posix(): path.read_bytes()
            for path in sorted(self.checkout.rglob("*")) if path.is_file()
        }

    def content(self) -> dict[str, object]:
        """The files as their readers see them: the order of keys in JSON says nothing."""
        return {name: json.loads(data) if name.endswith(".json") else data for name, data in self.files().items()}

    def access(self) -> dict[str, object]:
        """Who can reach the files that were there before the brain: mode on POSIX, access list on Windows."""
        paths = [path for path in self.shared() if path.exists()]
        return {path.name: (path.stat().st_mode, self.ctx.os_.permissions.file_acl(path)) for path in paths}

    def managed(self) -> dict[tuple[str, str], str]:
        return self.ctx.svc.active_slice_digests(self.checkout, owner_id=OWNER)

    def apply(self, profile: Path) -> str:
        proposal = self.ctx.propose(self.harness, self.checkout, profile)
        self.ctx.apply(proposal.proposal_id)
        return proposal.proposal_id

    def shared(self) -> list[Path]:
        return [self.checkout / name for name in USER_FILES[self.harness]]


def refused(call: Callable[[], object]) -> BrainError:
    with pytest.raises(BrainError) as err:
        call()
    assert err.value.code is ErrorCode.REVISION_CONFLICT
    return err.value


@contextmanager
def open_desk(harness: Any, base: Path) -> Iterator[Desk]:
    checkout = base / "app"
    with _open_ctx(base / "undo", "undo") as ctx:
        ctx.mk(checkout, checkout / ".claude", checkout / ".codex", checkout / ".codex" / "rules")
        _, workspace, credential, old = ctx.setup(harness, checkout, "app", "app-old")
        yield Desk(ctx, harness, checkout, old, ctx.profile("app-new.profile.json", credential, _ws_dict(workspace)))


def write_user_files(desk: Desk) -> None:
    for name, text in USER_FILES[desk.harness].items():
        (desk.checkout / name).write_text(text, "utf-8", newline="")
