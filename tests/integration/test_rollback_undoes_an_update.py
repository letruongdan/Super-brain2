"""F172: rolling back undoes the newest change, in the files and in the brain's record of what it manages in them."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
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


def _edit(path: Path) -> None:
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

    def managed(self) -> dict[tuple[str, str], str]:
        return self.ctx.svc.active_slice_digests(self.checkout, owner_id=OWNER)

    def apply(self, profile: Path) -> str:
        proposal = self.ctx.propose(self.harness, self.checkout, profile)
        self.ctx.apply(proposal.proposal_id)
        return proposal.proposal_id

    def shared(self) -> list[Path]:
        return [self.checkout / name for name in USER_FILES[self.harness]]


def _refused(call: Callable[[], object]) -> BrainError:
    with pytest.raises(BrainError) as err:
        call()
    assert err.value.code is ErrorCode.REVISION_CONFLICT
    return err.value


@pytest.fixture(params=["claude-code", "codex"])
def desk(request: pytest.FixtureRequest, trusted_tmp: Path) -> Iterator[Desk]:
    harness, checkout = request.param, trusted_tmp / "app"
    with _open_ctx(trusted_tmp / "undo", "undo") as ctx:
        ctx.mk(checkout, checkout / ".claude", checkout / ".codex", checkout / ".codex" / "rules")
        _, workspace, credential, old = ctx.setup(harness, checkout, "app", "app-old")
        yield Desk(ctx, harness, checkout, old, ctx.profile("app-new.profile.json", credential, _ws_dict(workspace)))


def _write_user_files(desk: Desk) -> None:
    for name, text in USER_FILES[desk.harness].items():
        (desk.checkout / name).write_text(text, "utf-8", newline="")


@pytest.mark.parametrize("had_files", [True, False])
def test_each_rollback_gives_the_state_before_the_change_it_undoes(desk: Desk, had_files: bool) -> None:
    if had_files:
        _write_user_files(desk)
    states, applied = [(desk.files(), desk.managed())], []
    for profile in (desk.old, desk.new, desk.old):
        applied.append(desk.apply(profile))
        states.append((desk.files(), desk.managed()))
    assert states[0][1] == {} and states[1] == states[3] and states[1][0] != states[2][0]
    while applied:
        desk.ctx.rollback(applied.pop())
        states.pop()
        assert (desk.files(), desk.managed()) == states[-1]
    desk.apply(desk.new)  # and the brain can be installed again


def test_an_update_can_be_made_again_after_its_rollback(desk: Desk) -> None:
    _write_user_files(desk)
    desk.apply(desk.old)
    before = desk.files()
    updated = None
    for _ in range(3):
        update = desk.apply(desk.new)
        assert updated in (None, desk.files())
        updated = desk.files()
        desk.ctx.rollback(update)
        assert desk.files() == before


def test_the_parts_of_the_brain_go_back_and_what_the_user_added_since_stays(desk: Desk) -> None:
    _write_user_files(desk)
    for path in desk.shared():
        _edit(path)
    without_brain = desk.content()
    for name, text in USER_FILES[desk.harness].items():
        (desk.checkout / name).write_text(text, "utf-8", newline="")
    first = desk.apply(desk.old)
    managed, plain = desk.managed(), desk.files()
    for path in desk.shared():
        _edit(path)
    with_brain = desk.content()
    for name, data in plain.items():
        (desk.checkout / name).write_bytes(data)

    update = desk.apply(desk.new)
    for path in desk.shared():
        _edit(path)
    desk.ctx.rollback(update)
    assert desk.content() == with_brain and desk.managed() == managed
    desk.ctx.rollback(desk.apply(desk.new))
    assert desk.content() == with_brain and desk.managed() == managed
    desk.ctx.rollback(first)
    assert desk.content() == without_brain and desk.managed() == {}


def test_only_the_newest_change_can_be_rolled_back(desk: Desk) -> None:
    first = desk.apply(desk.old)
    update = desk.apply(desk.new)
    before = desk.files(), desk.managed()
    assert "roll that one back first" in str(_refused(lambda: desk.ctx.rollback(first)))
    assert (desk.files(), desk.managed()) == before
    desk.ctx.rollback(update)
    _refused(lambda: desk.ctx.rollback(update))
    desk.ctx.rollback(first)
    assert desk.files() == {}


def test_a_change_inside_the_part_of_the_brain_is_still_refused(desk: Desk) -> None:
    desk.apply(desk.old)
    update = desk.apply(desk.new)
    for name in desk.files():
        path = desk.checkout / name
        kept = path.read_bytes()
        inside = kept.replace(b'"timeout": 10', b'"timeout": 11').replace(b"super-brain", b"super-brain-x")
        path.write_bytes(inside + (b"\n" if name == RULES else b""))
        before = desk.files()
        assert before[name] != kept
        _refused(lambda: desk.ctx.rollback(update))
        assert desk.files() == before, name
        path.write_bytes(kept)
    desk.ctx.rollback(update)


def test_another_checkout_does_not_count_as_a_later_change(desk: Desk, trusted_tmp: Path) -> None:
    first = desk.apply(desk.old)
    other = trusted_tmp / "other"
    desk.ctx.mk(other, other / ".claude", other / ".codex", other / ".codex" / "rules")
    _, _, _, profile = desk.ctx.setup(desk.harness, other, "other", "other")
    elsewhere = Desk(desk.ctx, desk.harness, other, profile, profile)
    elsewhere.apply(profile)
    kept = elsewhere.files(), elsewhere.managed()
    desk.ctx.rollback(first)
    assert desk.files() == {} and (elsewhere.files(), elsewhere.managed()) == kept
