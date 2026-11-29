"""Owner decision 2026-11-29: an apply keeps the data root owner-only and a rollback gives the user's file back
with the mode it had.

The original of a target file is moved into ``apply_staging`` as its backup; a move keeps the user's mode (often
0644), which made ``permissions.tree`` fail after every bootstrap on POSIX. The backup is now 0600 inside the data
root, its original mode is recorded in the journal, and both rollback paths restore it.
"""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path
from typing import cast

import pytest

from superbrain.adapters.harness_config.json_keys import merge_json_keys
from superbrain.adapters.harness_config.merger import SharedConfigMergerAdapter
from superbrain.application._privacy_canary import KernelPrivacyScanner
from superbrain.application.journal_recovery import reconcile_and_classify_journals
from superbrain.application.review_apply import ReviewApplyService, TargetWriteInput
from superbrain.core._kernel_approval import ApprovalAction, ApprovalChannel, RecoveryScope, RiskResource
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import (
    ApplyJournal,
    FileJournalEntry,
    FileJournalPhase,
    FileOriginalState,
    JournalDirection,
    ManagedFormat,
    ProposalStatus,
)
from superbrain.ports.os import NoReplacePublisher
from superbrain.storage._proposal_codec import decode_journal, encode_journal
from superbrain.storage.proposals import PolicyApplyAuthority, StoreProposalAdapter
from tests.integration.test_apply_journal_e2e import OWNER, E2ECtx, _sign, e2e  # noqa: F401
from tests.support.inc2_fixture import reopen_kernel_job_runtime
from tests.support.winacl import grant, security_sddl

_POSIX_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes; Windows keeps its ACL behaviour")
_WINDOWS_ONLY = pytest.mark.skipif(sys.platform != "win32", reason="Windows ACLs; POSIX keeps its mode behaviour")

_USER_MODE = 0o640  # not what any umask default would produce, so a restored mode is really the recorded one
_USERS_SID = "S-1-5-32-545"  # BUILTIN\Users
_AUTH_USERS_SID = "S-1-5-11"  # NT AUTHORITY\Authenticated Users
_FILE_GENERIC_READ = 0x120089
_INHERITABLE_ACE_FLAGS = 0x3  # OBJECT_INHERIT_ACE | CONTAINER_INHERIT_ACE
_INHERITED_ACE_FLAG = 0x10  # INHERITED_ACE


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def _data_root_problems(c: E2ECtx) -> list[str]:
    return [f"{p.path.relative_to(c.root)}: {p.reason}" for p in c.os_.permissions.problems(c.root)]


def _apply(c: E2ECtx, name: str, new: bytes) -> str:
    prop = c.svc.create_proposal(
        owner_id=OWNER, kind="bootstrap", reason="backup mode", resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(c.checkout, name, new, ManagedFormat.RAW, "r1"),),
    )
    msg = _sign(c, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    journal = c.svc.apply_proposal(
        prop.proposal_id, approval=msg, signer_id=c.signer.signer_id, channel=ApprovalChannel.SSH_KEY
    )
    assert journal.status is ProposalStatus.APPLIED
    return prop.proposal_id


@_POSIX_ONLY
def test_apply_backup_is_owner_only_and_post_applied_rollback_restores_the_user_mode(e2e: E2ECtx) -> None:  # noqa: F811
    target = e2e.checkout / "CLAUDE.md"
    target.write_bytes(b"# user\n")
    target.chmod(_USER_MODE)
    proposal_id = _apply(e2e, "CLAUDE.md", b"# user\n<!-- managed -->\n")
    assert _mode(target) == _USER_MODE  # the changed file keeps the mode the user gave it

    backups = [p for p in (e2e.root / "apply_staging").rglob("*") if p.is_file()]
    assert backups and all(_mode(p) & 0o077 == 0 for p in backups), [(p.name, oct(_mode(p))) for p in backups]
    assert _data_root_problems(e2e) == []

    plan = e2e.svc.plan_rollback_targets(proposal_id)
    rb_msg = _sign(
        e2e, e2e.svc.get_proposal(proposal_id), action=ApprovalAction.ROLLBACK, recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan.target_files, resource_digests=plan.resource_digests,
    )
    rb = e2e.svc.rollback_applied_proposal(
        proposal_id, approval=rb_msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan
    )
    assert rb.status is ProposalStatus.ROLLED_BACK
    assert target.read_bytes() == b"# user\n"
    assert _mode(target) == _USER_MODE
    assert _data_root_problems(e2e) == []


@_POSIX_ONLY
def test_interrupted_apply_rollback_restores_the_user_mode(e2e: E2ECtx, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    first = e2e.checkout / "FILE1.md"
    first.write_bytes(b"U0 file1\n")
    first.chmod(_USER_MODE)
    prop = e2e.svc.create_proposal(
        owner_id=OWNER, kind="bootstrap", reason="interrupted apply", resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "FILE1.md", b"U1 file1\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "FILE2.md", b"U1 file2\n", ManagedFormat.RAW, "r2"),
        ),
    )
    publisher = cast(NoReplacePublisher, e2e.os_.publisher)
    real_publish = publisher.publish_no_replace
    calls = [0]

    def _interrupt_on_second(staging: Path, final: Path) -> None:
        calls[0] += 1
        if calls[0] == 2:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated turn timeout")
        real_publish(staging, final)

    monkeypatch.setattr(publisher, "publish_no_replace", _interrupt_on_second)
    msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
    monkeypatch.undo()
    assert first.read_bytes() == b"U1 file1\n"
    assert _data_root_problems(e2e) == []  # the backup of FILE1 sits in the data root, owner-only

    journal_id = e2e.svc.get_proposal(prop.proposal_id).active_journal_id
    assert journal_id is not None
    assert e2e.svc.get_journal(journal_id).files[0].original_mode == _USER_MODE  # recorded durably
    e2e.svc.rollback_interrupted_journal(journal_id)
    assert first.read_bytes() == b"U0 file1\n"
    assert _mode(first) == _USER_MODE
    assert _data_root_problems(e2e) == []


def test_doctor_snapshot_leaves_the_data_root_owner_only_under_a_permissive_umask(trusted_tmp: Path) -> None:
    """A doctor process keeps the user's umask (often 022): every directory and copy it creates in the data root is
    owner-only by itself (POSIX mode, Windows DACL), including the parents a snapshot needs."""
    import os

    from superbrain.adapters.os import os_adapters
    from superbrain.composition._daemon_doctor_commit import build_worker_db_snapshot
    from tests.support.inc2_fixture import open_kernel_job_runtime

    os_ = os_adapters()
    rt = open_kernel_job_runtime(trusted_tmp / "data", os_)
    previous = os.umask(0o022)
    try:
        snap = build_worker_db_snapshot(rt.root, "umask-022", os_)
    finally:
        os.umask(previous)
        rt.close()
    assert snap.is_relative_to(trusted_tmp / "data")
    found = os_.permissions.problems(trusted_tmp / "data")
    problems = [f"{p.path.relative_to(trusted_tmp)}: {p.reason}" for p in found]
    assert problems == []


def _dacl_snapshot(path: Path) -> tuple[str, bool, list[tuple[int, int, int, str]]]:
    """Return ``(owner_sid, dacl_protected, sorted_aces)`` where each ACE is ``(type, flags, mask, sid)``."""
    import win32security

    info = win32security.OWNER_SECURITY_INFORMATION | win32security.DACL_SECURITY_INFORMATION
    sd = win32security.GetNamedSecurityInfo(str(path), win32security.SE_FILE_OBJECT, info)
    owner_sid = str(win32security.ConvertSidToStringSid(sd.GetSecurityDescriptorOwner()))
    control, _ = sd.GetSecurityDescriptorControl()
    dacl_protected = bool(control & win32security.SE_DACL_PROTECTED)
    dacl = sd.GetSecurityDescriptorDacl()
    assert dacl is not None
    aces: list[tuple[int, int, int, str]] = []
    for idx in range(dacl.GetAceCount()):
        (ace_type, ace_flags), mask, sid = dacl.GetAce(idx)[:3]
        aces.append((int(ace_type), int(ace_flags), int(mask), str(win32security.ConvertSidToStringSid(sid))))
    return owner_sid, dacl_protected, sorted(aces)


def _setup_non_owner_targets(c: E2ECtx) -> tuple[Path, Path]:
    """Create one file with an unprotected inherited ``S-1-5-32-545`` ACE and one with protected ``D:P``."""
    shared_dir = c.checkout / "shared"
    shared_dir.mkdir()
    grant(shared_dir, _USERS_SID, _FILE_GENERIC_READ, _INHERITABLE_ACE_FLAGS)

    inh = shared_dir / "INHERITED.md"
    inh.write_bytes(b"U0 inherited\n")
    inh_dacl = _dacl_snapshot(inh)
    assert inh_dacl[1] is False
    assert any(
        sid == _USERS_SID and (flags & _INHERITED_ACE_FLAG) and mask == _FILE_GENERIC_READ
        for _, flags, mask, sid in inh_dacl[2]
    )
    assert c.os_.permissions.object_problems(inh)

    exp = c.checkout / "EXPLICIT.md"
    exp.write_bytes(b"U0 explicit\n")
    c.os_.permissions.secure_file(exp)
    grant(exp, _USERS_SID, _FILE_GENERIC_READ)
    exp_dacl = _dacl_snapshot(exp)
    assert exp_dacl[1] is True
    assert "D:P" in security_sddl(exp)
    assert any(
        sid == _USERS_SID and (flags & _INHERITED_ACE_FLAG) == 0 and mask == _FILE_GENERIC_READ
        for _, flags, mask, sid in exp_dacl[2]
    )
    assert c.os_.permissions.object_problems(exp)
    return inh, exp


def _staging_files(c: E2ECtx, prefix: str = "") -> list[Path]:
    return sorted(
        p for p in (c.root / "apply_staging").rglob("*") if p.is_file() and p.name.startswith(prefix)
    )


@_WINDOWS_ONLY
def test_windows_clean_apply_and_applied_rollback_restore_pre_apply_acl(e2e: E2ECtx) -> None:  # noqa: F811
    inh, exp = _setup_non_owner_targets(e2e)
    inh_dacl = _dacl_snapshot(inh)
    exp_dacl = _dacl_snapshot(exp)
    new_file = e2e.checkout / "NEW.md"
    assert not new_file.exists()

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="windows clean apply and rollback",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "shared/INHERITED.md", b"U1 inherited\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "EXPLICIT.md", b"U1 explicit\n", ManagedFormat.RAW, "r2"),
            TargetWriteInput(e2e.checkout, "NEW.md", b"U1 new\n", ManagedFormat.RAW, "r3"),
        ),
    )
    apply_msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    applied = e2e.svc.apply_proposal(
        prop.proposal_id, approval=apply_msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
    )
    assert applied.status is ProposalStatus.APPLIED

    backups = _staging_files(e2e, "bak-")
    assert len(backups) == 2
    assert all(e2e.os_.permissions.object_problems(b) == [] for b in backups)
    assert _data_root_problems(e2e) == []
    assert e2e.os_.permissions.object_problems(inh) == []
    assert e2e.os_.permissions.object_problems(exp) == []
    assert e2e.os_.permissions.object_problems(new_file) == []

    plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
    rb_msg = _sign(
        e2e,
        e2e.svc.get_proposal(prop.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan.target_files,
        resource_digests=plan.resource_digests,
    )
    rb = e2e.svc.rollback_applied_proposal(
        prop.proposal_id, approval=rb_msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan
    )
    assert rb.status is ProposalStatus.ROLLED_BACK
    assert not new_file.exists()
    assert inh.read_bytes() == b"U0 inherited\n"
    assert exp.read_bytes() == b"U0 explicit\n"
    rb_backups = _staging_files(e2e, "rb-bak-")
    assert len(rb_backups) == 3
    assert all(e2e.os_.permissions.object_problems(b) == [] for b in rb_backups)
    assert _data_root_problems(e2e) == []
    assert _dacl_snapshot(inh) == inh_dacl
    assert _dacl_snapshot(exp) == exp_dacl


@_WINDOWS_ONLY
def test_windows_interrupted_apply_rollback_restores_inherited_and_explicit_dacl(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inh, exp = _setup_non_owner_targets(e2e)
    phys = e2e.os_.physical
    assert phys is not None
    inh_id_obj = phys.stat_physical_identity(inh)
    exp_id_obj = phys.stat_physical_identity(exp)
    assert inh_id_obj is not None and exp_id_obj is not None
    inh_id, exp_id = inh_id_obj.token(), exp_id_obj.token()
    inh_dacl = _dacl_snapshot(inh)
    exp_dacl = _dacl_snapshot(exp)

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="windows interrupted apply rollback",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "shared/INHERITED.md", b"U1 inherited\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "EXPLICIT.md", b"U1 explicit\n", ManagedFormat.RAW, "r2"),
            TargetWriteInput(e2e.checkout, "FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r3"),
        ),
    )
    publisher = cast(NoReplacePublisher, e2e.os_.publisher)
    real_publish = publisher.publish_no_replace
    calls = [0]

    def _interrupt_on_third(staging: Path, final: Path) -> None:
        calls[0] += 1
        if calls[0] == 3:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated turn timeout")
        real_publish(staging, final)

    monkeypatch.setattr(publisher, "publish_no_replace", _interrupt_on_third)
    msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
    monkeypatch.undo()

    assert inh.read_bytes() == b"U1 inherited\n"
    assert exp.read_bytes() == b"U1 explicit\n"
    assert e2e.os_.permissions.object_problems(inh) == []
    assert e2e.os_.permissions.object_problems(exp) == []
    backups = _staging_files(e2e, "bak-")
    assert len(backups) == 2
    assert all(e2e.os_.permissions.object_problems(b) == [] for b in backups)
    assert _data_root_problems(e2e) == []

    journal_id = e2e.svc.get_proposal(prop.proposal_id).active_journal_id
    assert journal_id is not None
    rolled = e2e.svc.rollback_interrupted_journal(journal_id)
    assert rolled.status is ProposalStatus.ROLLED_BACK
    assert not (e2e.checkout / "FAIL.md").exists()

    assert inh.read_bytes() == b"U0 inherited\n"
    assert exp.read_bytes() == b"U0 explicit\n"
    inh_after_id = phys.stat_physical_identity(inh)
    exp_after_id = phys.stat_physical_identity(exp)
    assert inh_after_id is not None and inh_after_id.token() == inh_id
    assert exp_after_id is not None and exp_after_id.token() == exp_id
    assert _dacl_snapshot(inh) == inh_dacl
    assert _dacl_snapshot(exp) == exp_dacl
    assert _data_root_problems(e2e) == []


@_WINDOWS_ONLY
def test_windows_original_moved_continue_failure_and_noop_restored_recovery_preserve_dacl(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inh, exp = _setup_non_owner_targets(e2e)
    phys = e2e.os_.physical
    assert phys is not None
    inh_id_obj = phys.stat_physical_identity(inh)
    exp_id_obj = phys.stat_physical_identity(exp)
    assert inh_id_obj is not None and exp_id_obj is not None
    inh_id, exp_id = inh_id_obj.token(), exp_id_obj.token()
    inh_dacl = _dacl_snapshot(inh)
    exp_dacl = _dacl_snapshot(exp)
    store_id = e2e.rt.store.store_id

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="windows recovery durability",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "shared/INHERITED.md", b"U1 inherited\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "EXPLICIT.md", b"U1 explicit\n", ManagedFormat.RAW, "r2"),
        ),
    )
    publisher = cast(NoReplacePublisher, e2e.os_.publisher)
    real_publish = publisher.publish_no_replace
    calls = [0]

    def _interrupt_on_second(staging: Path, final: Path) -> None:
        calls[0] += 1
        if calls[0] == 2:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash before second replacement")
        real_publish(staging, final)

    monkeypatch.setattr(publisher, "publish_no_replace", _interrupt_on_second)
    msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
    monkeypatch.undo()

    journal_id = e2e.svc.get_proposal(prop.proposal_id).active_journal_id
    assert journal_id is not None
    assert not exp.exists()
    assert _data_root_problems(e2e) == []

    # Reopen across restart: entry 1 is ORIGINAL_MOVED; resumed continue fails -> rollback must restore ACL.
    e2e.rt.close()
    rt2 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals2 = StoreProposalAdapter(rt2.store, e2e.os_)
        authority2 = PolicyApplyAuthority(rt2.policy)
        svc2 = ReviewApplyService(
            proposals2,
            authority2,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        j2 = svc2.get_journal(journal_id)
        assert j2.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
        assert j2.files[1].phase is FileJournalPhase.ORIGINAL_MOVED

        def _fail_resumed_publish(staging: Path, final: Path) -> None:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash on resumed continue")

        monkeypatch.setattr(publisher, "publish_no_replace", _fail_resumed_publish)
        with pytest.raises(BrainError):
            svc2.continue_interrupted_journal(journal_id)
        monkeypatch.undo()
        assert not exp.exists()
        assert svc2.get_journal(journal_id).files[1].phase is FileJournalPhase.ORIGINAL_MOVED
        assert _data_root_problems(e2e) == []

        # Simulate crash during rollback right after bak-1 -> exp is moved back, before ACL restore or phase save.
        def _crash_before_restore_acl(path: Path, mode: int | None) -> None:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash after move-back before acl restore")

        monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _crash_before_restore_acl)
        with pytest.raises(BrainError):
            svc2.rollback_interrupted_journal(journal_id)
        monkeypatch.undo()

        assert exp.exists() and exp.read_bytes() == b"U0 explicit\n"
        assert e2e.os_.permissions.object_problems(exp) == []
        assert svc2.get_journal(journal_id).files[1].phase is FileJournalPhase.ORIGINAL_MOVED
        turn = authority2.turn_intent_for_journal(journal_id)
        assert turn is not None and turn.direction is JournalDirection.ROLLBACK
    finally:
        rt2.close()

    # Reopen and run reconcile_and_classify_journals (noop_restored on EXPLICIT.md; hold_then_restore on INHERITED.md).
    rt3 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals3 = StoreProposalAdapter(rt3.store, e2e.os_)
        authority3 = PolicyApplyAuthority(rt3.policy)
        report = reconcile_and_classify_journals(
            proposals3,
            authority3,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert report.rolled_back_journals == 1
        assert report.recovery_required_journals == 0
        settled = proposals3.get_journal(journal_id)
        assert settled.status is ProposalStatus.ROLLED_BACK
        assert all(f.phase is FileJournalPhase.RESTORED for f in settled.files)
    finally:
        rt3.close()

    assert inh.read_bytes() == b"U0 inherited\n"
    assert exp.read_bytes() == b"U0 explicit\n"
    inh_after_id = phys.stat_physical_identity(inh)
    exp_after_id = phys.stat_physical_identity(exp)
    assert inh_after_id is not None and inh_after_id.token() == inh_id
    assert exp_after_id is not None and exp_after_id.token() == exp_id
    assert _dacl_snapshot(inh) == inh_dacl
    assert _dacl_snapshot(exp) == exp_dacl
    assert _data_root_problems(e2e) == []


@_WINDOWS_ONLY
def test_windows_inherited_dacl_noop_restored_recovery_restores_dacl(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inh, _ = _setup_non_owner_targets(e2e)
    phys = e2e.os_.physical
    assert phys is not None
    inh_id_obj = phys.stat_physical_identity(inh)
    assert inh_id_obj is not None
    inh_id = inh_id_obj.token()
    inh_dacl = _dacl_snapshot(inh)
    store_id = e2e.rt.store.store_id

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="windows inherited noop_restored recovery",
        resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, "shared/INHERITED.md", b"U1 inherited\n", ManagedFormat.RAW, "r1"),),
    )
    publisher = cast(NoReplacePublisher, e2e.os_.publisher)

    def _fail_first_publish(staging: Path, final: Path) -> None:
        raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash before replacement")

    monkeypatch.setattr(publisher, "publish_no_replace", _fail_first_publish)
    msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
    monkeypatch.undo()

    journal_id = e2e.svc.get_proposal(prop.proposal_id).active_journal_id
    assert journal_id is not None
    assert not inh.exists()
    assert _data_root_problems(e2e) == []

    def _crash_before_restore_acl(path: Path, mode: int | None) -> None:
        raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash after move-back before acl restore")

    monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _crash_before_restore_acl)
    with pytest.raises(BrainError):
        e2e.svc.rollback_interrupted_journal(journal_id)
    monkeypatch.undo()

    assert inh.exists() and inh.read_bytes() == b"U0 inherited\n"
    assert e2e.os_.permissions.object_problems(inh) == []
    assert e2e.svc.get_journal(journal_id).files[0].phase is FileJournalPhase.ORIGINAL_MOVED

    e2e.rt.close()
    rt2 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals2 = StoreProposalAdapter(rt2.store, e2e.os_)
        authority2 = PolicyApplyAuthority(rt2.policy)
        report = reconcile_and_classify_journals(
            proposals2,
            authority2,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert report.rolled_back_journals == 1
        assert report.recovery_required_journals == 0
        settled = proposals2.get_journal(journal_id)
        assert settled.status is ProposalStatus.ROLLED_BACK
        assert settled.files[0].phase is FileJournalPhase.RESTORED
    finally:
        rt2.close()

    inh_after_id = phys.stat_physical_identity(inh)
    assert inh_after_id is not None and inh_after_id.token() == inh_id
    assert _dacl_snapshot(inh) == inh_dacl
    assert _data_root_problems(e2e) == []


def _dacl_sddl(path: Path) -> str:
    import win32security

    sd = win32security.GetNamedSecurityInfo(
        str(path), win32security.SE_FILE_OBJECT, win32security.DACL_SECURITY_INFORMATION
    )
    return str(
        win32security.ConvertSecurityDescriptorToStringSecurityDescriptor(
            sd, win32security.SDDL_REVISION_1, win32security.DACL_SECURITY_INFORMATION
        )
    )


def _set_conditional_dacl(path: Path) -> str:
    import win32security

    sd0 = win32security.GetNamedSecurityInfo(
        str(path), win32security.SE_FILE_OBJECT, win32security.OWNER_SECURITY_INFORMATION
    )
    owner_sid = win32security.ConvertSidToStringSid(sd0.GetSecurityDescriptorOwner())
    sddl = f'D:P(A;;FA;;;{owner_sid})(XA;;FR;;;WD;(@User.department == "fixture"))'
    sd = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(sddl, win32security.SDDL_REVISION_1)
    win32security.SetNamedSecurityInfo(
        str(path),
        win32security.SE_FILE_OBJECT,
        win32security.DACL_SECURITY_INFORMATION | win32security.PROTECTED_DACL_SECURITY_INFORMATION,
        None,
        None,
        sd.GetSecurityDescriptorDacl(),
        None,
    )
    return _dacl_sddl(path)


@_WINDOWS_ONLY
def test_windows_interrupted_apply_rollback_preserves_conditional_ace(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cond = e2e.checkout / "CONDITIONAL.md"
    cond.write_bytes(b"U0 conditional\n")
    orig_dacl_sddl = _set_conditional_dacl(cond)
    orig_full_sddl = security_sddl(cond)
    assert '(XA;;FR;;;WD;(@USER.department == "fixture"))' in orig_full_sddl

    phys = e2e.os_.physical
    assert phys is not None
    cond_id_obj = phys.stat_physical_identity(cond)
    assert cond_id_obj is not None
    cond_id = cond_id_obj.token()

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="windows conditional ace interrupted rollback",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "CONDITIONAL.md", b"U1 conditional\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r2"),
        ),
    )
    publisher = cast(NoReplacePublisher, e2e.os_.publisher)
    real_publish = publisher.publish_no_replace
    calls = [0]

    def _interrupt_on_second(staging: Path, final: Path) -> None:
        calls[0] += 1
        if calls[0] == 2:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated turn timeout")
        real_publish(staging, final)

    monkeypatch.setattr(publisher, "publish_no_replace", _interrupt_on_second)
    msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
    monkeypatch.undo()

    assert cond.read_bytes() == b"U1 conditional\n"
    assert e2e.os_.permissions.object_problems(cond) == []
    backups = _staging_files(e2e, "bak-")
    assert len(backups) == 1
    assert _data_root_problems(e2e) == []

    journal_id = e2e.svc.get_proposal(prop.proposal_id).active_journal_id
    assert journal_id is not None
    rolled = e2e.svc.rollback_interrupted_journal(journal_id)
    assert rolled.status is ProposalStatus.ROLLED_BACK
    assert not (e2e.checkout / "FAIL.md").exists()

    assert cond.read_bytes() == b"U0 conditional\n"
    cond_after_id = phys.stat_physical_identity(cond)
    assert cond_after_id is not None and cond_after_id.token() == cond_id
    assert _dacl_sddl(cond) == orig_dacl_sddl
    assert security_sddl(cond) == orig_full_sddl
    assert '(XA;;FR;;;WD;(@USER.department == "fixture"))' in security_sddl(cond)
    assert _data_root_problems(e2e) == []


@_WINDOWS_ONLY
def test_windows_interrupted_apply_rollback_keeps_untouched_planned_entry_newer_acl(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    file1 = e2e.checkout / "FILE1.md"
    file2 = e2e.checkout / "FILE2.md"
    file1.write_bytes(b"U0 file1\n")
    file2.write_bytes(b"U0 file2\n")
    e2e.os_.permissions.secure_file(file2)

    phys = e2e.os_.physical
    assert phys is not None
    file2_id_obj = phys.stat_physical_identity(file2)
    assert file2_id_obj is not None
    file2_id = file2_id_obj.token()

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="windows untouched planned entry newer acl",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "FILE1.md", b"U1 file1\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "FILE2.md", b"U1 file2\n", ManagedFormat.RAW, "r2"),
        ),
    )
    publisher = cast(NoReplacePublisher, e2e.os_.publisher)

    def _interrupt_on_first(staging: Path, final: Path) -> None:
        raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash before first replacement")

    monkeypatch.setattr(publisher, "publish_no_replace", _interrupt_on_first)
    msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
    monkeypatch.undo()

    journal_id = e2e.svc.get_proposal(prop.proposal_id).active_journal_id
    assert journal_id is not None
    journal = e2e.svc.get_journal(journal_id)
    assert journal.files[0].phase is FileJournalPhase.ORIGINAL_MOVED
    assert journal.files[1].phase is FileJournalPhase.PLANNED
    assert file2.read_bytes() == b"U0 file2\n"

    grant(file2, _USERS_SID, _FILE_GENERIC_READ)
    newer_dacl = _dacl_snapshot(file2)
    assert any(sid == _USERS_SID and mask == _FILE_GENERIC_READ for _, _, mask, sid in newer_dacl[2])

    rolled = e2e.svc.rollback_interrupted_journal(journal_id)
    assert rolled.status is ProposalStatus.ROLLED_BACK
    assert file1.read_bytes() == b"U0 file1\n"
    assert file2.read_bytes() == b"U0 file2\n"
    file2_after_id = phys.stat_physical_identity(file2)
    assert file2_after_id is not None and file2_after_id.token() == file2_id
    assert _dacl_snapshot(file2) == newer_dacl
    assert _data_root_problems(e2e) == []


@_WINDOWS_ONLY
def test_windows_planned_with_bak_crash_before_acl_restore_recovers_dacl(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, exp = _setup_non_owner_targets(e2e)
    phys = e2e.os_.physical
    assert phys is not None
    exp_id_obj = phys.stat_physical_identity(exp)
    assert exp_id_obj is not None
    exp_id = exp_id_obj.token()
    exp_dacl = _dacl_snapshot(exp)
    store_id = e2e.rt.store.store_id

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="windows planned with bak crash before acl restore",
        resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, "EXPLICIT.md", b"U1 explicit\n", ManagedFormat.RAW, "r1"),),
    )

    orig_update_journal = e2e.proposals.update_journal

    def _crash_after_move_before_phase(journal: ApplyJournal) -> ApplyJournal:
        if journal.status is ProposalStatus.PARTIALLY_APPLIED:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash at apply.after_move_before_phase")
        return orig_update_journal(journal)

    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_after_move_before_phase)
    msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
    monkeypatch.undo()

    journal_id = e2e.svc.get_proposal(prop.proposal_id).active_journal_id
    assert journal_id is not None
    interrupted = e2e.svc.get_journal(journal_id)
    assert interrupted.files[0].phase is FileJournalPhase.PLANNED
    assert interrupted.files[0].backup_path is None
    assert not exp.exists()
    assert len(_staging_files(e2e, "bak-")) == 1
    assert _data_root_problems(e2e) == []

    def _crash_before_restore_acl(path: Path, mode: int | None) -> None:
        raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash after move-back before acl restore")

    monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _crash_before_restore_acl)
    with pytest.raises(BrainError):
        e2e.svc.rollback_interrupted_journal(journal_id)
    monkeypatch.undo()

    assert exp.exists() and exp.read_bytes() == b"U0 explicit\n"
    assert e2e.os_.permissions.object_problems(exp) == []
    assert e2e.svc.get_journal(journal_id).files[0].phase in {
        FileJournalPhase.PLANNED,
        FileJournalPhase.ORIGINAL_MOVED,
    }
    turn = e2e.authority.turn_intent_for_journal(journal_id)
    assert turn is not None and turn.direction is JournalDirection.ROLLBACK

    e2e.rt.close()
    rt2 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals2 = StoreProposalAdapter(rt2.store, e2e.os_)
        authority2 = PolicyApplyAuthority(rt2.policy)
        report = reconcile_and_classify_journals(
            proposals2,
            authority2,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert report.rolled_back_journals == 1
        assert report.recovery_required_journals == 0
        settled = proposals2.get_journal(journal_id)
        assert settled.status is ProposalStatus.ROLLED_BACK
        assert settled.files[0].phase is FileJournalPhase.RESTORED
    finally:
        rt2.close()

    exp_after_id = phys.stat_physical_identity(exp)
    assert exp_after_id is not None and exp_after_id.token() == exp_id
    assert _dacl_snapshot(exp) == exp_dacl
    assert _data_root_problems(e2e) == []


@_WINDOWS_ONLY
def test_windows_planned_continue_secures_unsecured_backup_before_apply_and_rollback(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, exp = _setup_non_owner_targets(e2e)
    exp_dacl = _dacl_snapshot(exp)
    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="windows planned continue secures backup",
        resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, "EXPLICIT.md", b"U1 explicit\n", ManagedFormat.RAW, "r1"),),
    )

    orig_secure_file = e2e.os_.permissions.secure_file

    def _crash_on_backup_secure(path: Path) -> None:
        if path.name.startswith("bak-"):
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash before secure_file(bak)")
        orig_secure_file(path)

    monkeypatch.setattr(e2e.os_.permissions, "secure_file", _crash_on_backup_secure)
    msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
    monkeypatch.undo()

    journal_id = e2e.svc.get_proposal(prop.proposal_id).active_journal_id
    assert journal_id is not None
    assert e2e.svc.get_journal(journal_id).files[0].phase is FileJournalPhase.PLANNED
    assert not exp.exists()
    assert _data_root_problems(e2e) != []

    applied = e2e.svc.continue_interrupted_journal(journal_id)
    assert applied.status is ProposalStatus.APPLIED
    assert exp.read_bytes() == b"U1 explicit\n"
    assert e2e.os_.permissions.object_problems(exp) == []
    assert _data_root_problems(e2e) == []

    plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
    rb_msg = _sign(
        e2e,
        e2e.svc.get_proposal(prop.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan.target_files,
        resource_digests=plan.resource_digests,
    )
    rb = e2e.svc.rollback_applied_proposal(
        prop.proposal_id, approval=rb_msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan
    )
    assert rb.status is ProposalStatus.ROLLED_BACK
    assert exp.read_bytes() == b"U0 explicit\n"
    assert _dacl_snapshot(exp) == exp_dacl
    rb_backups = _staging_files(e2e, "rb-bak-")
    assert len(rb_backups) == 1
    assert all(e2e.os_.permissions.object_problems(b) == [] for b in rb_backups)
    assert _data_root_problems(e2e) == []


@_WINDOWS_ONLY
def test_windows_restore_file_acl_missing_target_raises_brain_error(e2e: E2ECtx) -> None:  # noqa: F811
    with pytest.raises(BrainError) as exc_info:
        e2e.os_.permissions.restore_file_acl(e2e.checkout / "missing.md", "D:P(A;;FA;;;OW)")
    assert exc_info.value.code is ErrorCode.INSECURE_PERMISSIONS


def test_journal_codec_and_privacy_scanner_handle_long_sddl_acl() -> None:
    long_sddl = "D:P" + "(A;;FR;;;S-1-5-21-1000-2000-3000-1001)" * 200
    assert len(long_sddl) > 7168
    entry = FileJournalEntry(
        normalized_rel_path="CLAUDE.md",
        target_root="C:/checkout",
        managed_format=ManagedFormat.RAW,
        slice_id="r1",
        original=FileOriginalState.PRESENT,
        phase=FileJournalPhase.ORIGINAL_MOVED,
        original_digest="sha256:" + "a" * 64,
        original_physical_id="1:2:3",
        replacement_digest="sha256:" + "b" * 64,
        replacement_staging_path="C:/data/apply_staging/j1/rep-0",
        backup_path="C:/data/apply_staging/j1/bak-0",
        original_acl=long_sddl,
    )
    journal = ApplyJournal(
        journal_id="j1",
        proposal_id="p1",
        direction=JournalDirection.APPLY,
        status=ProposalStatus.PARTIALLY_APPLIED,
        grant_id="g1",
        staging_dir="C:/data/apply_staging/j1",
        files=(entry,),
        created_at="2026-11-29T00:00:00Z",
        updated_at="2026-11-29T00:00:00Z",
    )
    encoded = encode_journal(journal)
    assert KernelPrivacyScanner().scan_bytes(encoded) == ()
    decoded = decode_journal(encoded)
    assert decoded == journal
    assert decoded.files[0].original_acl == long_sddl


def _setup_slice_json_target(c: E2ECtx) -> tuple[Path, str, tuple[str, bool, list[tuple[int, int, int, str]]]]:
    mcp = c.checkout / ".mcp.json"
    mcp_u0 = json.dumps({"theme": "dark", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
    mcp.write_text(mcp_u0, encoding="utf-8", newline="\n")
    c.os_.permissions.secure_file(mcp)
    grant(mcp, _USERS_SID, _FILE_GENERIC_READ)
    pre_dacl = _dacl_snapshot(mcp)
    assert c.os_.permissions.object_problems(mcp)
    return mcp, mcp_u0, pre_dacl


def _apply_json_slice_and_customize_live(
    c: E2ECtx, mcp: Path, mcp_u0: str, pre_dacl: tuple[str, bool, list[tuple[int, int, int, str]]]
) -> tuple[str, tuple[str, bool, list[tuple[int, int, int, str]]]]:
    js_m = merge_json_keys(
        mcp_u0,
        key_path=("mcpServers", "super-brain"),
        value={"command": "brain-mcp", "args": ["--profile", "/abs/p.json"]},
        expected_slice_digest=None,
    )
    prop = c.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="windows json slice rollback",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(
                c.checkout,
                ".mcp.json",
                js_m.updated_text.encode("utf-8"),
                ManagedFormat.JSON,
                "mcpServers.super-brain",
                js_m.slice_digest,
            ),
        ),
    )
    apply_msg = _sign(c, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    applied = c.svc.apply_proposal(
        prop.proposal_id, approval=apply_msg, signer_id=c.signer.signer_id, channel=ApprovalChannel.SSH_KEY
    )
    assert applied.status is ProposalStatus.APPLIED
    assert c.os_.permissions.object_problems(mcp) == []

    mcp_obj = json.loads(mcp.read_text(encoding="utf-8"))
    mcp_obj["u1Setting"] = {"preserve": True}
    mcp_obj["mcpServers"]["u1Sibling"] = {"command": "uvx"}
    mcp.write_text(json.dumps(mcp_obj, indent=2) + "\n", encoding="utf-8", newline="\n")
    grant(mcp, _AUTH_USERS_SID, _FILE_GENERIC_READ)
    live_dacl = _dacl_snapshot(mcp)
    assert live_dacl != pre_dacl
    assert c.os_.permissions.object_problems(mcp)
    return prop.proposal_id, live_dacl


@_WINDOWS_ONLY
def test_windows_applied_slice_rollback_preserves_user_edits_and_live_dacl(e2e: E2ECtx) -> None:  # noqa: F811
    mcp, mcp_u0, pre_dacl = _setup_slice_json_target(e2e)
    proposal_id, live_dacl = _apply_json_slice_and_customize_live(e2e, mcp, mcp_u0, pre_dacl)

    plan = e2e.svc.plan_rollback_targets(proposal_id)
    rb_msg = _sign(
        e2e,
        e2e.svc.get_proposal(proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan.target_files,
        resource_digests=plan.resource_digests,
    )
    rb = e2e.svc.rollback_applied_proposal(
        proposal_id, approval=rb_msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan
    )
    assert rb.status is ProposalStatus.ROLLED_BACK

    mcp_final = json.loads(mcp.read_text(encoding="utf-8"))
    assert "super-brain" not in mcp_final["mcpServers"]
    assert mcp_final["theme"] == "dark"
    assert mcp_final["mcpServers"]["userMcp"] == {"command": "npx"}
    assert mcp_final["mcpServers"]["u1Sibling"] == {"command": "uvx"}
    assert mcp_final["u1Setting"] == {"preserve": True}

    rb_backups = _staging_files(e2e, "rb-bak-")
    assert len(rb_backups) == 1
    assert all(e2e.os_.permissions.object_problems(b) == [] for b in rb_backups)
    assert _data_root_problems(e2e) == []
    assert _dacl_snapshot(mcp) == live_dacl


@_WINDOWS_ONLY
def test_windows_applied_full_rollback_crash_after_publish_recovers_pre_apply_dacl(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inh, exp = _setup_non_owner_targets(e2e)
    inh_dacl = _dacl_snapshot(inh)
    exp_dacl = _dacl_snapshot(exp)
    store_id = e2e.rt.store.store_id

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="windows applied full rollback crash after publish",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "shared/INHERITED.md", b"U1 inherited\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "EXPLICIT.md", b"U1 explicit\n", ManagedFormat.RAW, "r2"),
        ),
    )
    apply_msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    applied = e2e.svc.apply_proposal(
        prop.proposal_id, approval=apply_msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
    )
    assert applied.status is ProposalStatus.APPLIED

    plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
    rb_msg = _sign(
        e2e,
        e2e.svc.get_proposal(prop.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan.target_files,
        resource_digests=plan.resource_digests,
    )

    def _crash_after_publish_before_acl(path: Path, mode: int | None) -> None:
        raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash after publish_no_replace before acl restore")

    monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _crash_after_publish_before_acl)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            prop.proposal_id,
            approval=rb_msg,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan,
        )
    monkeypatch.undo()

    assert inh.read_bytes() == b"U0 inherited\n"
    assert e2e.os_.permissions.object_problems(inh) == []
    assert _data_root_problems(e2e) == []

    e2e.rt.close()
    rt2 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals2 = StoreProposalAdapter(rt2.store, e2e.os_)
        authority2 = PolicyApplyAuthority(rt2.policy)
        report = reconcile_and_classify_journals(
            proposals2,
            authority2,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert report.rolled_back_journals == 1
        assert report.recovery_required_journals == 0
        assert proposals2.get_proposal(prop.proposal_id).status is ProposalStatus.ROLLED_BACK
    finally:
        rt2.close()

    assert inh.read_bytes() == b"U0 inherited\n"
    assert exp.read_bytes() == b"U0 explicit\n"
    assert _dacl_snapshot(inh) == inh_dacl
    assert _dacl_snapshot(exp) == exp_dacl
    rb_backups = _staging_files(e2e, "rb-bak-")
    assert len(rb_backups) == 2
    assert all(e2e.os_.permissions.object_problems(b) == [] for b in rb_backups)
    assert _data_root_problems(e2e) == []


@_WINDOWS_ONLY
def test_windows_applied_full_rollback_crash_before_publish_recovers_pre_apply_dacl(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, exp = _setup_non_owner_targets(e2e)
    exp_dacl = _dacl_snapshot(exp)
    store_id = e2e.rt.store.store_id

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="windows applied full rollback crash before publish",
        resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, "EXPLICIT.md", b"U1 explicit\n", ManagedFormat.RAW, "r1"),),
    )
    apply_msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    applied = e2e.svc.apply_proposal(
        prop.proposal_id, approval=apply_msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
    )
    assert applied.status is ProposalStatus.APPLIED

    plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
    rb_msg = _sign(
        e2e,
        e2e.svc.get_proposal(prop.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan.target_files,
        resource_digests=plan.resource_digests,
    )
    publisher = cast(NoReplacePublisher, e2e.os_.publisher)

    def _crash_before_publish(staging: Path, final: Path) -> None:
        raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash before publish_no_replace")

    monkeypatch.setattr(publisher, "publish_no_replace", _crash_before_publish)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            prop.proposal_id,
            approval=rb_msg,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan,
        )
    monkeypatch.undo()

    assert not exp.exists()
    assert len(_staging_files(e2e, "rb-bak-")) == 1
    assert _data_root_problems(e2e) == []

    e2e.rt.close()
    rt2 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals2 = StoreProposalAdapter(rt2.store, e2e.os_)
        authority2 = PolicyApplyAuthority(rt2.policy)
        report = reconcile_and_classify_journals(
            proposals2,
            authority2,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert report.rolled_back_journals == 1
        assert report.recovery_required_journals == 0
        assert proposals2.get_proposal(prop.proposal_id).status is ProposalStatus.ROLLED_BACK
    finally:
        rt2.close()

    assert exp.read_bytes() == b"U0 explicit\n"
    assert _dacl_snapshot(exp) == exp_dacl
    assert _data_root_problems(e2e) == []


@_WINDOWS_ONLY
def test_windows_applied_slice_rollback_crash_after_publish_recovers_live_dacl(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mcp, mcp_u0, pre_dacl = _setup_slice_json_target(e2e)
    proposal_id, live_dacl = _apply_json_slice_and_customize_live(e2e, mcp, mcp_u0, pre_dacl)
    store_id = e2e.rt.store.store_id

    plan = e2e.svc.plan_rollback_targets(proposal_id)
    rb_msg = _sign(
        e2e,
        e2e.svc.get_proposal(proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan.target_files,
        resource_digests=plan.resource_digests,
    )

    def _crash_after_publish_before_acl(path: Path, mode: int | None) -> None:
        raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash after publish_no_replace before acl restore")

    monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _crash_after_publish_before_acl)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            proposal_id, approval=rb_msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan
        )
    monkeypatch.undo()

    assert e2e.os_.permissions.object_problems(mcp) == []
    assert _data_root_problems(e2e) == []

    e2e.rt.close()
    rt2 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals2 = StoreProposalAdapter(rt2.store, e2e.os_)
        authority2 = PolicyApplyAuthority(rt2.policy)
        report = reconcile_and_classify_journals(
            proposals2,
            authority2,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert report.rolled_back_journals == 1
        assert report.recovery_required_journals == 0
        assert proposals2.get_proposal(proposal_id).status is ProposalStatus.ROLLED_BACK
    finally:
        rt2.close()

    mcp_final = json.loads(mcp.read_text(encoding="utf-8"))
    assert "super-brain" not in mcp_final["mcpServers"]
    assert mcp_final["u1Setting"] == {"preserve": True}
    assert mcp_final["mcpServers"]["u1Sibling"] == {"command": "uvx"}
    assert _dacl_snapshot(mcp) == live_dacl
    assert _data_root_problems(e2e) == []
