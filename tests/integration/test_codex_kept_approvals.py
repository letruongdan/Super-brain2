"""F171: a tool approval that Codex keeps in the brain's own table does not block or get lost in a bootstrap.

Codex 0.180.0 writes ``mcp_servers.<server>.tools.<tool>.approval_mode = "approve"`` into the project's config when its
user picks "always allow" (``persist_custom_mcp_tool_approval_with`` in codex-rs/core/src/mcp_tool_call.rs).
"""

from __future__ import annotations

import tomllib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from superbrain.core.errors import BrainError, ErrorCode
from tests.integration.test_i3_rereview_bootstrap_and_handoff import _Ctx, _open_ctx, _ws_dict

TABLE = "[mcp_servers.super-brain.tools.{}]\n"
KEPT = "\n" + TABLE.format("record_outcome") + 'approval_mode = "approve"   # my choice\n'
SECOND = "\n" + TABLE.format("submit_episode") + 'approval_mode = "approve"\n'
OTHER = '\n# mine\n[mcp_servers.other]\ncommand = "x"\n'


@dataclass
class Desk:
    ctx: _Ctx
    checkout: Path
    old: Path
    new: Path

    @property
    def config(self) -> Path:
        return self.checkout / ".codex" / "config.toml"

    def text(self) -> str:
        return self.config.read_bytes().decode("utf-8")

    def add(self, text: str) -> None:
        self.config.write_bytes(self.config.read_bytes() + text.encode("utf-8"))

    def apply(self, profile: Path) -> str:
        proposal = self.ctx.propose("codex", self.checkout, profile)
        self.ctx.apply(proposal.proposal_id)
        return proposal.proposal_id


@pytest.fixture
def desk(trusted_tmp: Path) -> Iterator[Desk]:
    with _open_ctx(trusted_tmp / "kept", "kept") as ctx:
        checkout = trusted_tmp / "app"
        ctx.mk(checkout, checkout / ".codex", checkout / ".codex" / "rules")
        _, workspace, credential, old = ctx.setup("codex", checkout, "app", "old")
        yield Desk(ctx, checkout, old, ctx.profile("new.profile.json", credential, _ws_dict(workspace)))


def test_an_update_keeps_the_approvals_byte_for_byte_and_names_them_before_signing(desk: Desk) -> None:
    desk.apply(desk.old)
    installed = desk.text()
    desk.add(KEPT + SECOND + OTHER)
    proposal = desk.ctx.propose("codex", desk.checkout, desk.new)
    assert proposal.reason == "bootstrap codex; keeps your Codex approvals: record_outcome, submit_episode"
    desk.ctx.apply(proposal.proposal_id)
    updated = desk.text()
    assert updated.endswith(KEPT + SECOND + OTHER)
    table = tomllib.loads(updated)["mcp_servers"]["super-brain"]
    assert table["args"][-1] == str(desk.new) != str(desk.old) == tomllib.loads(installed)["mcp_servers"][
        "super-brain"]["args"][-1]
    assert set(table["tools"]) == {"record_outcome", "submit_episode"}
    desk.apply(desk.new)
    assert desk.text() == updated


def test_a_plain_bootstrap_says_nothing_of_approvals(desk: Desk) -> None:
    assert desk.ctx.propose("codex", desk.checkout, desk.old).reason == "bootstrap codex"


@pytest.mark.parametrize("change", [
    "\n" + TABLE.format("record_outcome") + 'approval_mode = "prompt"\n',
    "\n" + TABLE.format("record_outcome") + 'approval_mode = "approve"\nenabled = true\n',
    "\n" + TABLE.format("record_outcome") + "approval_mode = true\n",
    "\n" + TABLE.format("record_outcome"),
    KEPT + "\n" + TABLE.format("a_tool_secret-word") + 'approval_mode = "approve"\n',
    'env = { PATH = "secret-word" }\n',
    'default_tools_approval_mode = "approve"\n',
    'cwd = "secret-word"\n' + KEPT,
    'tools = "approve"\n',
    "\n[mcp_servers.super-brain.tools]\n",
])
def test_any_other_change_of_the_table_is_still_refused(desk: Desk, change: str) -> None:
    done = desk.apply(desk.old)
    desk.add(change)
    before = desk.text()
    for refused in (lambda: desk.ctx.propose("codex", desk.checkout, desk.new), lambda: desk.ctx.rollback(done)):
        with pytest.raises(BrainError) as err:
            refused()
        assert err.value.code is ErrorCode.REVISION_CONFLICT and "secret-word" not in str(err.value)
    assert desk.text() == before


@pytest.mark.parametrize("held", ["", KEPT])
def test_a_choice_made_after_the_proposal_needs_a_new_proposal(desk: Desk, held: str) -> None:
    """What the reason names is what the signed file holds, so nothing may come or go in between."""
    desk.apply(desk.old)
    installed = desk.text()
    desk.add(held)
    proposal = desk.ctx.propose("codex", desk.checkout, desk.new)
    desk.config.write_bytes((installed + SECOND).encode("utf-8"))
    with pytest.raises(BrainError) as err:
        desk.ctx.apply(proposal.proposal_id)
    assert err.value.code is ErrorCode.REVISION_CONFLICT and desk.text() == installed + SECOND
    again = desk.ctx.propose("codex", desk.checkout, desk.new)
    assert again.reason == "bootstrap codex; keeps your Codex approvals: submit_episode"
    desk.ctx.apply(again.proposal_id)
    assert desk.text().endswith(SECOND)


@pytest.mark.parametrize(("harness", "path"), [
    ("codex", ".codex/config.toml"), ("codex", ".codex/hooks.json"), ("codex", "AGENTS.md"),
    ("codex", ".codex/rules/super-brain-layer2.rules"),
    ("claude-code", ".mcp.json"), ("claude-code", "CLAUDE.md"), ("claude-code", ".claude/settings.local.json"),
])
@pytest.mark.parametrize("installed", [True, False])
def test_a_file_that_changes_while_the_proposal_is_made_refuses_it(
    trusted_tmp: Path, harness: Any, path: str, installed: bool
) -> None:
    """The planner reads each file once, and the proposal must be about what it read."""
    with _open_ctx(trusted_tmp / "race", "race") as ctx:
        checkout = trusted_tmp / "app"
        ctx.mk(checkout, checkout / ".codex", checkout / ".codex" / "rules", checkout / ".claude")
        _, _, _, profile = ctx.setup(harness, checkout, "app", "x")
        if installed:
            ctx.apply(ctx.propose(harness, checkout, profile).proposal_id)
        plan = ctx.planner.plan_bootstrap

        def edited_meanwhile(**given: Any) -> Any:
            done = plan(**given)
            with (checkout / path).open("ab") as file:
                file.write(b"\n")
            return done

        ctx.planner.plan_bootstrap = edited_meanwhile  # type: ignore[method-assign]
        with pytest.raises(BrainError) as err:
            ctx.propose(harness, checkout, profile)
        assert err.value.code is ErrorCode.REVISION_CONFLICT


@pytest.mark.parametrize(("before", "after"), [(KEPT, ""), ("", KEPT), (KEPT, SECOND), (KEPT, SECOND + OTHER)])
def test_rolling_an_update_back_gives_the_earlier_file_with_the_approvals_of_now(
    desk: Desk, before: str, after: str
) -> None:
    desk.apply(desk.old)
    desk.add(before)
    earlier = desk.text()
    update = desk.apply(desk.new)
    desk.add(after)
    desk.ctx.rollback(update)
    assert desk.text() == earlier + after


def test_rolling_back_never_brings_back_an_approval_that_was_taken_away(desk: Desk) -> None:
    desk.apply(desk.old)
    installed = desk.text()
    desk.add(KEPT)
    update = desk.apply(desk.new)
    desk.config.write_bytes(desk.config.read_bytes().removesuffix(KEPT.encode("utf-8")) + OTHER.encode("utf-8"))
    desk.ctx.rollback(update)
    assert desk.text() == installed + OTHER


def test_rolling_the_first_bootstrap_back_takes_the_approvals_along(desk: Desk) -> None:
    """Codex cannot read a config where the table of a server holds ``tools`` and no command."""
    desk.config.write_text('model = "gpt-6"\n', encoding="utf-8")
    first = desk.apply(desk.old)
    desk.add(KEPT + OTHER)
    desk.ctx.rollback(first)
    assert tomllib.loads(desk.text()) == {"model": "gpt-6", "mcp_servers": {"other": {"command": "x"}}}
    assert "# mine" in desk.text()


@pytest.mark.parametrize("choice", [
    'tools.record_outcome.approval_mode = "approve"\n',
    '[mcp_servers.super-brain.tools]\nrecord_outcome.approval_mode = "approve"\n',
    '[mcp_servers.super-brain.tools]\nrecord_outcome = { approval_mode = "approve" }\n',
])
@pytest.mark.parametrize("next_table", ["", '[other]\nx = 1\n', '[mcp_servers.other]\ncommand = "x"\n'])
def test_a_comment_after_the_approvals_stays_however_they_are_written(
    desk: Desk, choice: str, next_table: str
) -> None:
    first = desk.apply(desk.old)
    desk.add(choice + "# mine\n" + next_table)
    desk.ctx.rollback(first)
    assert "# mine\n" in desk.text() and tomllib.loads(desk.text()) == tomllib.loads(next_table)


def test_the_brain_going_back_to_an_older_table_drops_what_only_the_newer_one_had(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    from superbrain.adapters.harness_config import bootstrap_templates

    desk.apply(desk.old)
    desk.add(KEPT)
    earlier, entry = desk.text(), bootstrap_templates._mcp_server_entry
    newer = {"startup_timeout_sec": 9}
    monkeypatch.setattr(bootstrap_templates, "_mcp_server_entry", lambda path: {**entry(path), **newer})
    update = desk.apply(desk.new)
    assert tomllib.loads(desk.text())["mcp_servers"]["super-brain"]["startup_timeout_sec"] == 9
    assert "# my choice" in desk.text()
    desk.add(SECOND)
    desk.ctx.rollback(update)
    assert desk.text() == earlier + SECOND
