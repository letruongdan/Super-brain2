"""F172: a rollback after a stop, a replaced file, a restored store, or beside the user's own hooks."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import cast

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
from tests.integration.test_i3_rereview_bootstrap_and_handoff import _Ctx
from tests.storage.conftest import maintenance_lease
from tests.support.inc2_fixture import reopen_kernel_job_runtime
from tests.support.rollback_desk import RULES, Desk, open_desk, refused


@pytest.fixture(params=["claude-code", "codex"])
def desk(request: pytest.FixtureRequest, trusted_tmp: Path) -> Iterator[Desk]:
    with open_desk(request.param, trusted_tmp) as opened:
        yield opened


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
    with open_desk("codex", trusted_tmp) as desk:
        checkout = desk.checkout
        first = desk.apply(desk.old)
        desk.ctx.rollback(desk.apply(desk.new))
        rules = checkout / RULES
        copy = rules.with_name("copy")
        copy.write_bytes(rules.read_bytes())
        copy.replace(rules)
        before = desk.files()
        refused(lambda: desk.ctx.rollback(first))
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
        assert "roll that one back first" in str(refused(lambda: desk.ctx.rollback(first)))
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
    refused(lambda: desk.apply(desk.new))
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
