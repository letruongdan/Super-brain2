"""F172: rolling back undoes the newest change, in the files and in the brain's record of what it manages in them."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import pytest

from superbrain.adapters.harness_config.merger import SharedConfigMergerAdapter
from superbrain.application.journal_recovery import reconcile_and_classify_journals
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import ApplyJournal, ProposalStatus
from superbrain.ports.os import NoReplacePublisher
from superbrain.storage.backup import create_store_backup
from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.proposals import PolicyApplyAuthority, StoreProposalAdapter
from superbrain.storage.restore import restore_store
from tests.integration.test_i3_rereview_bootstrap_and_handoff import OWNER, _Ctx, _open_ctx, _ws_dict
from tests.storage.conftest import maintenance_lease
from tests.support.inc2_fixture import reopen_kernel_job_runtime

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


def _interrupt(desk: Desk, monkeypatch: pytest.MonkeyPatch, after: int, call: Callable[[], object]) -> None:
    """Stop ``call`` as if the process died, once ``after`` files have been published."""
    publisher = cast(NoReplacePublisher, desk.ctx.os_.publisher)
    publish, left = publisher.publish_no_replace, [after]

    def stop(staged: Path, target: Path) -> None:
        if not left[0]:
            raise RuntimeError("stopped")
        left[0] -= 1
        publish(staged, target)

    with monkeypatch.context() as patch:
        patch.setattr(publisher, "publish_no_replace", stop)
        with pytest.raises(RuntimeError, match="stopped"):
            call()


def _start_again(ctx: _Ctx) -> None:
    reconcile_and_classify_journals(
        StoreProposalAdapter(ctx.rt.store, ctx.os_), PolicyApplyAuthority(ctx.rt.policy), ctx.os_,
        data_root=ctx.data_root, home_dir=ctx.home, config_merger=SharedConfigMergerAdapter(),
    )


def test_a_file_made_again_by_somebody_else_is_not_taken_for_the_one_of_the_brain(trusted_tmp: Path) -> None:
    """The rules file belongs to the brain as a file, so the same bytes in another file prove nothing."""
    with _open_ctx(trusted_tmp / "undo", "undo") as ctx:
        checkout = trusted_tmp / "app"
        ctx.mk(checkout, checkout / ".codex", checkout / ".codex" / "rules")
        _, workspace, credential, old = ctx.setup("codex", checkout, "app", "app-old")
        desk = Desk(ctx, "codex", checkout, old, ctx.profile("n.profile.json", credential, _ws_dict(workspace)))
        first = desk.apply(desk.old)
        desk.ctx.rollback(desk.apply(desk.new))
        rules = checkout / RULES
        copy = rules.with_name("copy")
        copy.write_bytes(rules.read_bytes())
        copy.replace(rules)
        before = desk.files()
        _refused(lambda: ctx.rollback(first))
        assert desk.files() == before


@pytest.mark.parametrize("saved", [False, True])
def test_a_stop_at_the_very_end_of_a_rollback_leaves_nothing_hidden(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, saved: bool
) -> None:
    first = desk.apply(desk.old)
    before = desk.files(), desk.managed()
    update = desk.apply(desk.new)
    save = desk.ctx.adapter.update_journal

    def stop(journal: ApplyJournal) -> ApplyJournal:
        if journal.status is not ProposalStatus.ROLLED_BACK:
            return save(journal)
        if saved:
            save(journal)
        raise RuntimeError("stopped")

    with monkeypatch.context() as patch:
        patch.setattr(desk.ctx.adapter, "update_journal", stop)
        with pytest.raises(RuntimeError, match="stopped"):
            desk.ctx.rollback(update)
    _start_again(desk.ctx)
    assert desk.ctx.adapter.get_proposal(update).status is ProposalStatus.ROLLED_BACK
    assert (desk.files(), desk.managed()) == before
    desk.ctx.rollback(desk.apply(desk.new))
    desk.ctx.rollback(first)
    assert desk.files() == {}


def test_an_unfinished_update_holds_the_files_it_touches(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    first = desk.apply(desk.old)
    before = desk.files(), desk.managed()
    for published in range(len(before[0])):
        _interrupt(desk, monkeypatch, published, lambda: desk.apply(desk.new))
        during = desk.files()
        assert "roll that one back first" in str(_refused(lambda: desk.ctx.rollback(first)))
        assert desk.files() == during
        journal, = desk.ctx.adapter.list_incomplete_journals()
        desk.ctx.svc.rollback_interrupted_journal(journal.journal_id)
        assert (desk.files(), desk.managed()) == before
    desk.ctx.rollback(first)
    assert desk.files() == {}


def test_an_update_that_cannot_be_recovered_leaves_a_way_out(desk: Desk) -> None:
    """Its files are for the owner to put right by hand; the brain then neither blocks nor guesses."""
    desk.apply(desk.old)
    update = desk.apply(desk.new)
    desk.ctx.adapter.update_proposal_status(
        update, ProposalStatus.RECOVERY_REQUIRED, updated_at="2026-11-20T12:02:00Z"
    )
    _refused(lambda: desk.apply(desk.new))
    for name in desk.files():
        (desk.checkout / name).unlink()
    desk.ctx.rollback(desk.apply(desk.new))
    assert desk.files() == {}


def test_a_store_from_before_a_change_opens_again_and_leaves_the_files(desk: Desk) -> None:
    ctx = desk.ctx
    backup = create_store_backup(ctx.rt.store, ctx.os_, ctx.clock.now())
    first = desk.apply(desk.old)
    files = desk.files()
    ctx.rt.close()
    with maintenance_lease(ctx.data_root) as (root, lease):
        policy = PolicyStore.open(root, lease, ctx.os_, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(root, lease, ctx.os_, backup, policy, ctx.clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
        finally:
            policy.close()
    ctx.rt = reopen_kernel_job_runtime(ctx.data_root, ctx.rep.store_id, ctx.os_)
    _start_again(ctx)
    with pytest.raises(BrainError) as err:
        StoreProposalAdapter(ctx.rt.store, ctx.os_).get_proposal(first)
    assert err.value.code is ErrorCode.NOT_FOUND and desk.files() == files


def test_the_hooks_of_the_user_keep_their_order_and_their_empty_events(desk: Desk) -> None:
    def group(command: str) -> dict[str, object]:
        return {"matcher": "*", "hooks": [{"type": "command", "command": command}]}

    name = ".codex/hooks.json" if desk.harness == "codex" else ".claude/settings.local.json"
    path = desk.checkout / name
    path.write_text(json.dumps({"hooks": {"PreToolUse": [group("mine-1")], "Notification": []}}), "utf-8")
    desk.apply(desk.old)
    doc = json.loads(path.read_bytes())
    doc["hooks"]["PreToolUse"].append(group("mine-2"))
    path.write_text(json.dumps(doc), "utf-8")
    update = desk.apply(desk.new)
    updated = json.loads(path.read_bytes())
    groups = updated["hooks"]["PreToolUse"]
    assert [groups[0], groups[-1]] == [group("mine-1"), group("mine-2")] and len(groups) > 2
    assert updated["hooks"]["Notification"] == []
    updated["added"] = 1
    path.write_text(json.dumps(updated), "utf-8")
    desk.ctx.rollback(update)
    assert json.loads(path.read_bytes()) == {**doc, "added": 1}
