"""F171: a tool approval that Codex keeps in the brain's own table does not block or get lost in a bootstrap.

Codex 0.180.0 writes ``mcp_servers.<server>.tools.<tool>.approval_mode = "approve"`` into the project's config when its
user picks "always allow" (``persist_custom_mcp_tool_approval_with`` in codex-rs/core/src/mcp_tool_call.rs).
"""

from __future__ import annotations

import tomllib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import tomlkit

from superbrain.adapters.harness_config.toml_tables import merge_toml_table, remove_toml_table, restore_toml_table
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.proposals import MergeOutput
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


def _desk(ctx: _Ctx, checkout: Path) -> Desk:
    ctx.mk(checkout, checkout / ".codex", checkout / ".codex" / "rules")
    name = checkout.name
    _, workspace, credential, old = ctx.setup("codex", checkout, name, f"{name}-old")
    return Desk(ctx, checkout, old, ctx.profile(f"{name}-new.profile.json", credential, _ws_dict(workspace)))


@pytest.fixture
def desk(trusted_tmp: Path) -> Iterator[Desk]:
    with _open_ctx(trusted_tmp / "kept", "kept") as ctx:
        yield _desk(ctx, trusted_tmp / "app")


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


OTHER_CHANGES = [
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
]


def test_any_other_change_of_the_table_is_still_refused(desk: Desk) -> None:
    done = desk.apply(desk.old)
    installed = desk.text()
    for change in OTHER_CHANGES:
        desk.config.write_bytes((installed + change).encode("utf-8"))
        for refused in (lambda: desk.ctx.propose("codex", desk.checkout, desk.new), lambda: desk.ctx.rollback(done)):
            with pytest.raises(BrainError) as err:
                refused()
            assert err.value.code is ErrorCode.REVISION_CONFLICT and "secret-word" not in str(err.value), change
        assert desk.text() == installed + change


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


@pytest.mark.parametrize(("harness", "paths"), [
    ("codex", (".codex/config.toml", ".codex/hooks.json", "AGENTS.md", ".codex/rules/super-brain-layer2.rules")),
    ("claude-code", (".mcp.json", "CLAUDE.md", ".claude/settings.local.json")),
])
def test_a_file_that_changes_while_the_proposal_is_made_refuses_it(
    trusted_tmp: Path, harness: Any, paths: tuple[str, ...]
) -> None:
    """The planner reads each file once, and the proposal must be about what it read."""
    with _open_ctx(trusted_tmp / "race", "race") as ctx:
        checkout = trusted_tmp / "app"
        ctx.mk(checkout, checkout / ".codex", checkout / ".codex" / "rules", checkout / ".claude")
        _, _, _, profile = ctx.setup(harness, checkout, "app", "x")
        plan, edited = ctx.planner.plan_bootstrap, list[Path]()

        def edited_meanwhile(**given: Any) -> Any:
            done = plan(**given)
            for path in edited:
                path.write_bytes((path.read_bytes() if path.exists() else b"") + b"\n")
            return done

        ctx.planner.plan_bootstrap = edited_meanwhile  # type: ignore[method-assign]
        for installed in (False, True):
            for path in (checkout / name for name in paths):
                before, edited[:] = path.read_bytes() if installed else None, [path]
                with pytest.raises(BrainError) as err:
                    ctx.propose(harness, checkout, profile)
                assert err.value.code is ErrorCode.REVISION_CONFLICT, (path, installed)
                path.unlink() if before is None else path.write_bytes(before)
            edited.clear()
            ctx.apply(ctx.propose(harness, checkout, profile).proposal_id)  # nothing changed, so it is made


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


TOOLS = "[mcp_servers.super-brain.tools]\n"
SPELLINGS = [
    TABLE.format("record_outcome") + 'approval_mode = "approve"\n',
    'tools.record_outcome.approval_mode = "approve"\n',
    TOOLS + 'record_outcome.approval_mode = "approve"\n',
    TOOLS + 'record_outcome = { approval_mode = "approve" }\n',
    TOOLS + 'record_outcome = { approval_mode = "approve" } # my choice\n',
    'tools = { record_outcome = { approval_mode = "approve" } }\n',
    TOOLS + 'record_outcome = {\n approval_mode = "approve",\n}\n',
    TOOLS + 'record_outcome = {\n approval_mode = "approve",\n # inside\n}\n',
]
NEXT = ["", "[other]\nx = 1\n", '[mcp_servers.other]\ncommand = "x"\n',
        "[odd]\na = nan\nb = 1979-05-27T07:32:00Z\nc = [1, 1.0, true]\n"]


def test_an_update_and_its_rollback_keep_an_approval_however_it_is_written(trusted_tmp: Path) -> None:
    """Read with the brain's parser: Python's own does not know braces over many lines."""
    next_table = "".join(NEXT)
    with _open_ctx(trusted_tmp / "kept", "kept") as ctx:
        for number, choice in enumerate(SPELLINGS):
            desk = _desk(ctx, trusted_tmp / f"app-{number}")
            desk.apply(desk.old)
            after = choice + "# mine\n" + next_table
            desk.add(after)
            update = desk.ctx.propose("codex", desk.checkout, desk.new)
            assert update.reason.endswith("; keeps your Codex approvals: record_outcome")
            desk.ctx.apply(update.proposal_id)
            assert desk.text().endswith(after)
            assert tomlkit.parse(desk.text())["mcp_servers"]["super-brain"]["args"][-1] == str(desk.new)
            desk.add("# later\n")
            desk.ctx.rollback(update.proposal_id)
            assert desk.text().endswith(after + "# later\n")
            assert tomlkit.parse(desk.text())["mcp_servers"]["super-brain"]["args"][-1] == str(desk.old)


def _only_mine_is_left(text: str, next_table: str) -> bool:
    left = text.replace("[mcp_servers]\n", "")
    return left.strip() == ("# mine\n" + next_table).strip() and "super-brain" not in str(tomlkit.parse(left))


def test_rolling_the_first_bootstrap_back_keeps_a_comment_after_the_approvals(desk: Desk) -> None:
    for choice in SPELLINGS:
        first = desk.apply(desk.old)
        desk.add(choice + "# mine\n" + "".join(NEXT))
        desk.ctx.rollback(first)
        assert _only_mine_is_left(desk.text(), "".join(NEXT)), choice
        desk.config.write_bytes(b"")


@pytest.mark.parametrize("choice", SPELLINGS)
@pytest.mark.parametrize("next_table", NEXT)
def test_whatever_follows_an_approval_stays_when_the_table_changes_or_goes(choice: str, next_table: str) -> None:
    path = ("mcp_servers", "super-brain")
    done = merge_toml_table(None, table_path=path, values={"command": "a"}, expected_slice_digest=None)
    held = done.updated_text + choice + "# mine\n" + next_table
    newer = merge_toml_table(held, table_path=path, values={"command": "b"}, expected_slice_digest=done.slice_digest)
    assert newer.updated_text == held.replace('command = "a"', 'command = "b"')
    back = restore_toml_table(
        newer.updated_text, table_path=path, earlier_text=held, expected_slice_digest=newer.slice_digest)
    assert back.updated_text == held
    gone = remove_toml_table(held, table_path=path, expected_slice_digest=done.slice_digest)
    assert _only_mine_is_left(gone.updated_text, next_table)


@pytest.mark.parametrize("damage", [
    lambda text: text + "\n,\n", lambda text: text.replace("x = 1", "x = 2"), lambda text: text + "\n[new]\n",
    lambda text: text.replace("x = 1", "x = 1.0"), lambda text: text + '\n[mcp_servers.super-brain.env]\na = "b"\n',
])
def test_no_text_is_given_out_that_is_broken_or_changes_anything_else(
    monkeypatch: pytest.MonkeyPatch, damage: Callable[[str], str]
) -> None:
    path, old, new = ("mcp_servers", "super-brain"), {"command": "a"}, {"command": "b"}
    bare = "[other]\nx = 1\n"
    earlier = bare + "[mcp_servers.super-brain]\ncommand = 'c'\n"
    done = merge_toml_table(bare, table_path=path, values=old, expected_slice_digest=None)
    held, digest = done.updated_text + KEPT, done.slice_digest
    changes: list[Callable[[], MergeOutput]] = [
        lambda: merge_toml_table(bare, table_path=path, values=old, expected_slice_digest=None),
        lambda: merge_toml_table(held, table_path=path, values=new, expected_slice_digest=digest),
        lambda: remove_toml_table(held, table_path=path, expected_slice_digest=digest),
        lambda: restore_toml_table(held, table_path=path, earlier_text=bare, expected_slice_digest=digest),
        lambda: restore_toml_table(held, table_path=path, earlier_text=earlier, expected_slice_digest=digest),
    ]
    for change in changes:
        assert change().changed
    dumps = tomlkit.dumps
    monkeypatch.setattr(tomlkit, "dumps", lambda doc: damage(dumps(doc)))
    for change in changes:
        with pytest.raises(BrainError) as err:
            change()
        assert err.value.code is ErrorCode.REVISION_CONFLICT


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
