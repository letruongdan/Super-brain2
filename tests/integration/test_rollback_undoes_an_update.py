"""F172: rolling back undoes the newest change, in the files and in the brain's record of what it manages in them."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.support.rollback_desk import RULES, USER_FILES, Desk, edit, open_desk, refused, write_user_files


@pytest.fixture(params=["claude-code", "codex"])
def desk(request: pytest.FixtureRequest, trusted_tmp: Path) -> Iterator[Desk]:
    with open_desk(request.param, trusted_tmp) as opened:
        yield opened


@pytest.mark.parametrize("had_files", [True, False])
def test_each_rollback_gives_the_state_before_the_change_it_undoes(desk: Desk, had_files: bool) -> None:
    if had_files:
        write_user_files(desk)
    def state() -> tuple[object, ...]:
        return desk.files(), desk.managed(), desk.access()

    states, applied = [state()], []
    for profile in (desk.old, desk.new, desk.old):
        applied.append(desk.apply(profile))
        states.append(state())
    assert states[0][1] == {} and states[1][:2] == states[3][:2] and states[1][0] != states[2][0]
    while applied:
        desk.ctx.rollback(applied.pop())
        states.pop()
        assert state() == states[-1]
    desk.apply(desk.new)  # and the brain can be installed again


def test_an_update_can_be_made_again_after_its_rollback(desk: Desk) -> None:
    write_user_files(desk)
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
    write_user_files(desk)
    for path in desk.shared():
        edit(path)
    without_brain = desk.content()
    for name, text in USER_FILES[desk.harness].items():
        (desk.checkout / name).write_text(text, "utf-8", newline="")
    first = desk.apply(desk.old)
    managed, plain = desk.managed(), desk.files()
    for path in desk.shared():
        edit(path)
    with_brain = desk.content()
    for name, data in plain.items():
        (desk.checkout / name).write_bytes(data)

    update = desk.apply(desk.new)
    for path in desk.shared():
        edit(path)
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
    assert "roll that one back first" in str(refused(lambda: desk.ctx.rollback(first)))
    assert (desk.files(), desk.managed()) == before
    desk.ctx.rollback(update)
    refused(lambda: desk.ctx.rollback(update))
    desk.ctx.rollback(first)
    assert desk.files() == {}


def test_a_change_inside_the_part_of_the_brain_is_stillrefused(desk: Desk) -> None:
    desk.apply(desk.old)
    update = desk.apply(desk.new)
    for name in desk.files():
        path = desk.checkout / name
        kept = path.read_bytes()
        inside = kept.replace(b'"timeout": 10', b'"timeout": 11').replace(b"super-brain", b"super-brain-x")
        path.write_bytes(inside + (b"\n" if name == RULES else b""))
        before = desk.files()
        assert before[name] != kept
        refused(lambda: desk.ctx.rollback(update))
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
