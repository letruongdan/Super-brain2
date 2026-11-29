"""Owner decision 2026-11-29: an apply keeps the data root owner-only and a rollback gives the user's file back
with the mode it had.

The original of a target file is moved into ``apply_staging`` as its backup; a move keeps the user's mode (often
0644), which made ``permissions.tree`` fail after every bootstrap on POSIX. The backup is now 0600 inside the data
root, its original mode is recorded in the journal, and both rollback paths restore it.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

import pytest

from superbrain.adapters.harness_config.json_keys import merge_json_keys
from superbrain.adapters.harness_config.merger import SharedConfigMergerAdapter
from superbrain.adapters.os import os_adapters
from superbrain.application._privacy_canary import KernelPrivacyScanner
from superbrain.application.journal_recovery import reconcile_and_classify_journals
from superbrain.application.maintenance import (
    restore_offline,
    validate_restore_approval_target,
)
from superbrain.application.review_apply import ReviewApplyService, TargetWriteInput
from superbrain.composition._maintenance_wiring import ensure_maintenance_backend
from superbrain.composition.kernel_projections import kernel_store_extensions
from superbrain.composition.operator_entry import make_lazy_ssh_verifier
from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RecoveryScope,
    RiskLevel,
    RiskResource,
    restore_subject_id,
)
from superbrain.core._kernel_base import ResourceDigest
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
from superbrain.ports.maintenance import VerifiedBackupInfo
from superbrain.ports.os import NoReplacePublisher
from superbrain.storage import _proposal_schema
from superbrain.storage._maintenance_adapter import StorageMaintenanceAdapter
from superbrain.storage._proposal_codec import decode_journal, encode_journal
from superbrain.storage.backup import create_policy_backup, create_store_backup, verify_backup
from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS
from superbrain.storage.kinds import EntryKind
from superbrain.storage.layout import DataRoot
from superbrain.storage.migrate import migrate_database
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.proposals import PolicyApplyAuthority, StoreProposalAdapter
from superbrain.storage.restore import preview_policy_restore, restore_policy, restore_store
from superbrain.storage.runtime import open_runtime
from superbrain.storage.schema import Migration, SchemaInfo, code_version, read_schema_info
from superbrain.storage.writer import acquire_writer_unbumped
from tests.integration.test_apply_journal_e2e import OWNER, E2ECtx, _sign, _ssh_enrollment, e2e  # noqa: F401
from tests.integration.test_doctor_jobs import _ssh_sig_b64, _ssh_signer_key
from tests.support.clock import FakeClock
from tests.support.fs import digest_tree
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


@_WINDOWS_ONLY
def test_windows_slice_rollback_rejects_live_dacl_change_between_plan_and_execute(
    e2e: E2ECtx,  # noqa: F811
) -> None:
    mcp, mcp_u0, pre_dacl = _setup_slice_json_target(e2e)
    proposal_id, live_dacl = _apply_json_slice_and_customize_live(e2e, mcp, mcp_u0, pre_dacl)

    plan1 = e2e.svc.plan_rollback_targets(proposal_id)
    rb_msg = _sign(
        e2e,
        e2e.svc.get_proposal(proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan1.target_files,
        resource_digests=plan1.resource_digests,
    )

    grant(mcp, _USERS_SID, _FILE_GENERIC_READ)
    tampered_dacl = _dacl_snapshot(mcp)
    assert tampered_dacl != live_dacl

    # Both direct stale-plan execution and re-planned operator execution must reject unapproved DACL changes.
    with pytest.raises(BrainError) as stale_exc:
        e2e.svc.rollback_applied_proposal(
            proposal_id,
            approval=rb_msg,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan1,
        )
    assert stale_exc.value.code is ErrorCode.REVISION_CONFLICT

    plan2 = e2e.svc.plan_rollback_targets(proposal_id)
    with pytest.raises(BrainError) as replan_exc:
        e2e.svc.rollback_applied_proposal(
            proposal_id,
            approval=rb_msg,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan2,
        )
    assert replan_exc.value.code is ErrorCode.REVISION_CONFLICT

    assert e2e.svc.get_proposal(proposal_id).status is ProposalStatus.APPLIED
    assert "super-brain" in json.loads(mcp.read_text(encoding="utf-8"))["mcpServers"]
    assert _dacl_snapshot(mcp) == tampered_dacl
    assert _data_root_problems(e2e) == []


@_WINDOWS_ONLY
def test_windows_slice_rollback_after_policy_turn_intent_crash_checks_live_dacl(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mcp, mcp_u0, pre_dacl = _setup_slice_json_target(e2e)
    proposal_id, live_dacl = _apply_json_slice_and_customize_live(e2e, mcp, mcp_u0, pre_dacl)
    store_id = e2e.rt.store.store_id

    # Case A: crash after policy turn intent + live DACL change before recovery -> fail closed (RECOVERY_REQUIRED).
    plan_a = e2e.svc.plan_rollback_targets(proposal_id)
    rb_msg_a = _sign(
        e2e,
        e2e.svc.get_proposal(proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan_a.target_files,
        resource_digests=plan_a.resource_digests,
    )

    def _crash_at_save_journal(journal: ApplyJournal) -> ApplyJournal:
        raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash at rollback.after_policy_turn_intent")

    monkeypatch.setattr(e2e.proposals, "save_journal", _crash_at_save_journal)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            proposal_id,
            approval=rb_msg_a,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan_a,
        )
    monkeypatch.undo()

    grant(mcp, _USERS_SID, _FILE_GENERIC_READ)
    e2e.rt.close()
    rt_a = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals_a = StoreProposalAdapter(rt_a.store, e2e.os_)
        authority_a = PolicyApplyAuthority(rt_a.policy)
        rep_a = reconcile_and_classify_journals(
            proposals_a,
            authority_a,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep_a.rolled_back_journals == 0
        assert rep_a.recovery_required_journals == 1
        assert proposals_a.get_proposal(proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
        assert "super-brain" in json.loads(mcp.read_text(encoding="utf-8"))["mcpServers"]
    finally:
        rt_a.close()

    # Case B: fresh runtime, same after_policy_turn_intent crash WITHOUT live DACL change -> recovers ROLLED_BACK.
    rt_b1 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals_b1 = StoreProposalAdapter(rt_b1.store, e2e.os_)
        authority_b1 = PolicyApplyAuthority(rt_b1.policy)
        svc_b1 = ReviewApplyService(
            proposals_b1,
            authority_b1,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        mcp2 = e2e.checkout / "MCP2.json"
        mcp2_u0 = json.dumps({"theme": "light", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
        mcp2.write_text(mcp2_u0, encoding="utf-8", newline="\n")
        e2e.os_.permissions.secure_file(mcp2)
        grant(mcp2, _USERS_SID, _FILE_GENERIC_READ)
        pre_dacl2 = _dacl_snapshot(mcp2)

        js_m2 = merge_json_keys(
            mcp2_u0,
            key_path=("mcpServers", "super-brain"),
            value={"command": "brain-mcp"},
            expected_slice_digest=None,
        )
        prop2 = svc_b1.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason="windows clean after_policy_turn_intent recovery",
            resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(
                    e2e.checkout,
                    "MCP2.json",
                    js_m2.updated_text.encode("utf-8"),
                    ManagedFormat.JSON,
                    "mcpServers.super-brain",
                    js_m2.slice_digest,
                ),
            ),
        )
        issued_app = rt_b1.policy.issue_nonce(
            action=ApprovalAction.APPLY, subject_id=prop2.proposal_id, risk_level=prop2.risk_level
        )
        app_msg2 = ApprovalMessage(
            store_id=rt_b1.store.store_id,
            owner_id=OWNER,
            trust_generation=issued_app.trust_generation,
            action=ApprovalAction.APPLY,
            subject_id=prop2.proposal_id,
            subject_revision=prop2.subject_revision,
            resource_digests=prop2.resource_digests,
            target_files=prop2.to_target_files(),
            risk_level=issued_app.risk_level,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            nonce=issued_app.nonce,
            expires_at=issued_app.expires_at,
        )
        assert (
            svc_b1.apply_proposal(
                prop2.proposal_id,
                approval=app_msg2,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            ).status
            is ProposalStatus.APPLIED
        )

        mcp2_obj = json.loads(mcp2.read_text(encoding="utf-8"))
        mcp2_obj["u1Note"] = "keep"
        mcp2.write_text(json.dumps(mcp2_obj, indent=2) + "\n", encoding="utf-8", newline="\n")
        grant(mcp2, _AUTH_USERS_SID, _FILE_GENERIC_READ)
        live_dacl2 = _dacl_snapshot(mcp2)
        assert live_dacl2 != pre_dacl2

        plan_b = svc_b1.plan_rollback_targets(prop2.proposal_id)
        issued_rb = rt_b1.policy.issue_nonce(
            action=ApprovalAction.ROLLBACK, subject_id=prop2.proposal_id, risk_level=prop2.risk_level
        )
        prop2_applied = svc_b1.get_proposal(prop2.proposal_id)
        rb_msg_b = ApprovalMessage(
            store_id=rt_b1.store.store_id,
            owner_id=OWNER,
            trust_generation=issued_rb.trust_generation,
            action=ApprovalAction.ROLLBACK,
            subject_id=prop2_applied.proposal_id,
            subject_revision=prop2_applied.subject_revision,
            resource_digests=plan_b.resource_digests,
            target_files=plan_b.target_files,
            risk_level=issued_rb.risk_level,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.ROLLBACK,
            nonce=issued_rb.nonce,
            expires_at=issued_rb.expires_at,
        )
        monkeypatch.setattr(proposals_b1, "save_journal", _crash_at_save_journal)
        with pytest.raises(BrainError):
            svc_b1.rollback_applied_proposal(
                prop2.proposal_id,
                approval=rb_msg_b,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                plan=plan_b,
            )
        monkeypatch.undo()
    finally:
        rt_b1.close()

    rt_b2 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals_b2 = StoreProposalAdapter(rt_b2.store, e2e.os_)
        authority_b2 = PolicyApplyAuthority(rt_b2.policy)
        rep_b = reconcile_and_classify_journals(
            proposals_b2,
            authority_b2,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep_b.rolled_back_journals == 1
        assert rep_b.recovery_required_journals == 0
        assert proposals_b2.get_proposal(prop2.proposal_id).status is ProposalStatus.ROLLED_BACK
    finally:
        rt_b2.close()

    mcp2_final = json.loads(mcp2.read_text(encoding="utf-8"))
    assert "super-brain" not in mcp2_final["mcpServers"]
    assert mcp2_final["u1Note"] == "keep"
    assert _dacl_snapshot(mcp2) == live_dacl2
    assert _data_root_problems(e2e) == []


@_WINDOWS_ONLY
@pytest.mark.parametrize("case", ["full_present", "slice_json", "absent_delete"])
def test_windows_applied_rollback_publish_only_secures_rb_bak_across_all_modes(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    store_id = e2e.rt.store.store_id
    live_dacl = None
    exp_dacl = None
    if case == "full_present":
        _, target = _setup_non_owner_targets(e2e)
        exp_dacl = _dacl_snapshot(target)
        prop = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason="publish_only secures rb-bak full_present",
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, "EXPLICIT.md", b"U1 explicit\n", ManagedFormat.RAW, "r1"),),
        )
    elif case == "slice_json":
        target, mcp_u0, pre_dacl = _setup_slice_json_target(e2e)
        pid, live_dacl = _apply_json_slice_and_customize_live(e2e, target, mcp_u0, pre_dacl)
        prop = e2e.svc.get_proposal(pid)
    else:
        target = e2e.checkout / "NEW.md"
        assert not target.exists()
        prop = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason="publish_only secures rb-bak absent_delete",
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, "NEW.md", b"U1 new\n", ManagedFormat.RAW, "r1"),),
        )

    if case != "slice_json":
        apply_msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
        applied = e2e.svc.apply_proposal(
            prop.proposal_id, approval=apply_msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
        assert applied.status is ProposalStatus.APPLIED
        # Give live target a non-owner ACE before rollback planning so moving tgt -> rb-bak-0 leaks it if unsecured.
        grant(target, _AUTH_USERS_SID, _FILE_GENERIC_READ)

    plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
    rb_msg = _sign(
        e2e,
        e2e.svc.get_proposal(prop.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan.target_files,
        resource_digests=plan.resource_digests,
    )

    orig_secure_file = e2e.os_.permissions.secure_file

    def _crash_on_rb_bak_secure(path: Path) -> None:
        if path.name.startswith("rb-bak-"):
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash before secure_file(rb-bak)")
        orig_secure_file(path)

    monkeypatch.setattr(e2e.os_.permissions, "secure_file", _crash_on_rb_bak_secure)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            prop.proposal_id,
            approval=rb_msg,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan,
        )
    monkeypatch.undo()

    assert not target.exists()
    assert len(_staging_files(e2e, "rb-bak-")) == 1
    assert _data_root_problems(e2e) != []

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

    assert len(_staging_files(e2e, "rb-bak-")) == 1
    assert _data_root_problems(e2e) == []
    if case == "full_present":
        assert target.read_bytes() == b"U0 explicit\n"
        assert _dacl_snapshot(target) == exp_dacl
    elif case == "slice_json":
        mcp_final = json.loads(target.read_text(encoding="utf-8"))
        assert "super-brain" not in mcp_final["mcpServers"]
        assert mcp_final["u1Setting"] == {"preserve": True}
        assert mcp_final["mcpServers"]["u1Sibling"] == {"command": "uvx"}
        assert _dacl_snapshot(target) == live_dacl
    else:
        assert not target.exists()


@_WINDOWS_ONLY
def test_windows_journal_handler_version_fence_blocks_v1_reopen(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, exp = _setup_non_owner_targets(e2e)
    store_id = e2e.rt.store.store_id
    assert _proposal_schema.ProposalProjectionHandler.handler_version >= 2

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="handler version fence",
        resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, "EXPLICIT.md", b"U1 explicit\n", ManagedFormat.RAW, "r1"),),
    )
    apply_msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    applied = e2e.svc.apply_proposal(
        prop.proposal_id, approval=apply_msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
    )
    assert applied.status is ProposalStatus.APPLIED
    e2e.rt.close()

    con = sqlite3.connect(e2e.rt.root.store_db)
    try:
        ledger_before = con.execute("SELECT * FROM ledger ORDER BY sequence").fetchall()
        proj_before = con.execute("SELECT * FROM p_proposals_journals ORDER BY journal_id").fetchall()
    finally:
        con.close()
    journal_versions = [
        row[4] for row in ledger_before if row[2] in ("journal.recorded", "journal.updated")
    ]
    assert journal_versions and all(ver >= 2 for ver in journal_versions)

    v1_kinds = tuple(
        EntryKind(k.kind, 1, k.fields, k.enums, nullable=k.nullable, reserved=k.reserved)
        for k in _proposal_schema.KERNEL_PROPOSAL_KINDS
    )
    monkeypatch.setattr(_proposal_schema, "KERNEL_PROPOSAL_KINDS", v1_kinds)
    monkeypatch.setattr(_proposal_schema.ProposalProjectionHandler, "handler_version", 1)
    with pytest.raises(BrainError) as exc_info:
        reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    assert exc_info.value.code is ErrorCode.UNSUPPORTED_VERSION
    monkeypatch.undo()

    con = sqlite3.connect(e2e.rt.root.store_db)
    try:
        ledger_after = con.execute("SELECT * FROM ledger ORDER BY sequence").fetchall()
        proj_after = con.execute("SELECT * FROM p_proposals_journals ORDER BY journal_id").fetchall()
    finally:
        con.close()
    assert (ledger_after, proj_after) == (ledger_before, proj_before)


def _strip_legacy_acl_fields(journal: ApplyJournal, *fields: str) -> ApplyJournal:
    """Decode a legacy CAS journal blob that omits ``original_acl`` (a646ce1) and/or ``replacement_acl`` (93fe5ee)."""
    payload = json.loads(encode_journal(journal).decode("utf-8"))
    for item in payload["files"]:
        for field in fields:
            item.pop(field, None)
    return decode_journal(json.dumps(payload).encode("utf-8"))


@_WINDOWS_ONLY
def test_windows_legacy_apply_journal_missing_original_acl_fails_closed(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, exp = _setup_non_owner_targets(e2e)
    store_id = e2e.rt.store.store_id

    # Part 1: Applied proposal whose APPLY journal lacks original_acl for PRESENT target -> INSECURE_PERMISSIONS.
    prop_applied = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="legacy applied missing original_acl",
        resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, "EXPLICIT.md", b"U1 explicit\n", ManagedFormat.RAW, "r1"),),
    )
    msg1 = _sign(e2e, prop_applied, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    applied_j = e2e.svc.apply_proposal(
        prop_applied.proposal_id, approval=msg1, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
    )
    e2e.proposals.update_journal(_strip_legacy_acl_fields(applied_j, "original_acl", "replacement_acl"))
    with pytest.raises(BrainError) as plan_exc:
        e2e.svc.plan_rollback_targets(prop_applied.proposal_id)
    assert plan_exc.value.code is ErrorCode.INSECURE_PERMISSIONS

    # Part 2: Interrupted APPLY journal missing original_acl (a646ce1) -> fails closed directly and on reconcile.
    exp2 = e2e.checkout / "LEGACY_INT.md"
    exp2.write_bytes(b"U0 legacy\n")
    e2e.os_.permissions.secure_file(exp2)
    grant(exp2, _USERS_SID, _FILE_GENERIC_READ)

    prop_int = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="legacy interrupted missing original_acl",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "LEGACY_INT.md", b"U1 legacy\n", ManagedFormat.RAW, "r1"),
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
    msg2 = _sign(e2e, prop_int, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop_int.proposal_id, approval=msg2, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
    monkeypatch.undo()

    int_jid = e2e.svc.get_proposal(prop_int.proposal_id).active_journal_id
    assert int_jid is not None
    int_j = e2e.svc.get_journal(int_jid)
    e2e.proposals.update_journal(_strip_legacy_acl_fields(int_j, "original_acl", "replacement_acl"))

    with pytest.raises(BrainError) as rb_exc:
        e2e.svc.rollback_interrupted_journal(int_jid)
    assert rb_exc.value.code is ErrorCode.INSECURE_PERMISSIONS
    assert e2e.svc.get_journal(int_jid).status is ProposalStatus.RECOVERY_REQUIRED
    assert exp2.read_bytes() == b"U1 legacy\n"

    # Re-open a fresh legacy APPLY journal with ROLLBACK turn intent -> reconcile_and_classify_journals fails closed.
    exp3 = e2e.checkout / "LEGACY_REC.md"
    exp3.write_bytes(b"U0 legacy rec\n")
    e2e.os_.permissions.secure_file(exp3)
    grant(exp3, _USERS_SID, _FILE_GENERIC_READ)
    prop_rec = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="legacy reconcile missing original_acl",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "LEGACY_REC.md", b"U1 legacy rec\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "FAIL2.md", b"U1 fail2\n", ManagedFormat.RAW, "r2"),
        ),
    )
    calls[0] = 0
    monkeypatch.setattr(publisher, "publish_no_replace", _interrupt_on_second)
    msg3 = _sign(e2e, prop_rec, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop_rec.proposal_id, approval=msg3, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
    monkeypatch.undo()

    rec_jid = e2e.svc.get_proposal(prop_rec.proposal_id).active_journal_id
    assert rec_jid is not None
    rec_j = e2e.svc.get_journal(rec_jid)
    e2e.proposals.update_journal(_strip_legacy_acl_fields(rec_j, "original_acl", "replacement_acl"))
    grant_rec = e2e.rt.policy.recovery_grant(rec_j.grant_id)
    e2e.authority.open_turn_intent(
        journal_id=rec_jid, approval_id=grant_rec.approval_id, direction=JournalDirection.ROLLBACK
    )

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
        assert report.rolled_back_journals == 0
        assert report.recovery_required_journals == 1
        assert proposals2.get_journal(rec_jid).status is ProposalStatus.RECOVERY_REQUIRED
        assert proposals2.get_proposal(prop_rec.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
        assert exp3.read_bytes() == b"U1 legacy rec\n"
    finally:
        rt2.close()


@_WINDOWS_ONLY
def test_windows_legacy_rolling_back_journal_missing_replacement_acl_fails_closed(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mcp, mcp_u0, pre_dacl = _setup_slice_json_target(e2e)
    proposal_id, _ = _apply_json_slice_and_customize_live(e2e, mcp, mcp_u0, pre_dacl)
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
            proposal_id,
            approval=rb_msg,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan,
        )
    monkeypatch.undo()

    rb_jid = e2e.svc.get_proposal(proposal_id).active_journal_id
    assert rb_jid is not None
    rb_j = e2e.svc.get_journal(rb_jid)
    e2e.proposals.update_journal(_strip_legacy_acl_fields(rb_j, "replacement_acl"))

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
        assert report.rolled_back_journals == 0
        assert report.recovery_required_journals == 1
        assert proposals2.get_journal(rb_jid).status is ProposalStatus.RECOVERY_REQUIRED
        assert proposals2.get_proposal(proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
    finally:
        rt2.close()


@_WINDOWS_ONLY
def test_windows_legacy_rolling_back_replacement_published_and_mixed_phases_fail_closed(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store_id = e2e.rt.store.store_id

    # Part 1: Single-file 93fe5ee ROLLING_BACK journal already at REPLACEMENT_PUBLISHED before end_recovery_grant.
    mcp1, mcp1_u0, pre_dacl1 = _setup_slice_json_target(e2e)
    pid1, _ = _apply_json_slice_and_customize_live(e2e, mcp1, mcp1_u0, pre_dacl1)

    plan1 = e2e.svc.plan_rollback_targets(pid1)
    rb_msg1 = _sign(
        e2e,
        e2e.svc.get_proposal(pid1),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan1.target_files,
        resource_digests=plan1.resource_digests,
    )

    # Crash right after REPLACEMENT_PUBLISHED is saved, before end_recovery_grant/ROLLED_BACK!
    orig_update_journal1 = e2e.proposals.update_journal

    def _crash_after_rep_published_save(journal: ApplyJournal) -> ApplyJournal:
        if (
            journal.status is ProposalStatus.ROLLING_BACK
            and journal.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
        ):
            orig_update_journal1(journal)
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash after REPLACEMENT_PUBLISHED save")
        return orig_update_journal1(journal)

    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_after_rep_published_save)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            pid1,
            approval=rb_msg1,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan1,
        )
    monkeypatch.undo()

    rb_jid1 = e2e.svc.get_proposal(pid1).active_journal_id
    assert rb_jid1 is not None
    rb_j1 = e2e.svc.get_journal(rb_jid1)
    assert rb_j1.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
    e2e.proposals.update_journal(_strip_legacy_acl_fields(rb_j1, "replacement_acl"))

    e2e.rt.close()
    rt2 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals2 = StoreProposalAdapter(rt2.store, e2e.os_)
        authority2 = PolicyApplyAuthority(rt2.policy)
        rep1 = reconcile_and_classify_journals(
            proposals2,
            authority2,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep1.rolled_back_journals == 0
        assert rep1.recovery_required_journals == 1
        assert proposals2.get_journal(rb_jid1).status is ProposalStatus.RECOVERY_REQUIRED
        assert proposals2.get_proposal(pid1).status is ProposalStatus.RECOVERY_REQUIRED
    finally:
        rt2.close()

    # Part 2: Multi-file [REPLACEMENT_PUBLISHED, ORIGINAL_MOVED] where entry 0 lacks replacement_acl.
    rt3 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals3 = StoreProposalAdapter(rt3.store, e2e.os_)
        authority3 = PolicyApplyAuthority(rt3.policy)
        svc3 = ReviewApplyService(
            proposals3,
            authority3,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        m_a = e2e.checkout / "MIX_A.json"
        m_b = e2e.checkout / "MIX_B.json"
        u0_a = json.dumps({"mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
        u0_b = json.dumps({"mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
        m_a.write_text(u0_a, encoding="utf-8", newline="\n")
        m_b.write_text(u0_b, encoding="utf-8", newline="\n")
        js_a = merge_json_keys(
            u0_a,
            key_path=("mcpServers", "super-brain"),
            value={"command": "brain"},
            expected_slice_digest=None,
        )
        js_b = merge_json_keys(
            u0_b,
            key_path=("mcpServers", "super-brain"),
            value={"command": "brain"},
            expected_slice_digest=None,
        )
        prop2 = svc3.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason="mixed phase legacy rb",
            resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(
                    e2e.checkout,
                    "MIX_A.json",
                    js_a.updated_text.encode("utf-8"),
                    ManagedFormat.JSON,
                    "mcpServers.super-brain",
                    js_a.slice_digest,
                ),
                TargetWriteInput(
                    e2e.checkout,
                    "MIX_B.json",
                    js_b.updated_text.encode("utf-8"),
                    ManagedFormat.JSON,
                    "mcpServers.super-brain",
                    js_b.slice_digest,
                ),
            ),
        )
        issued_app = rt3.policy.issue_nonce(
            action=ApprovalAction.APPLY, subject_id=prop2.proposal_id, risk_level=prop2.risk_level
        )
        app_msg = ApprovalMessage(
            store_id=rt3.store.store_id,
            owner_id=OWNER,
            trust_generation=issued_app.trust_generation,
            action=ApprovalAction.APPLY,
            subject_id=prop2.proposal_id,
            subject_revision=prop2.subject_revision,
            resource_digests=prop2.resource_digests,
            target_files=prop2.to_target_files(),
            risk_level=issued_app.risk_level,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            nonce=issued_app.nonce,
            expires_at=issued_app.expires_at,
        )
        svc3.apply_proposal(
            prop2.proposal_id, approval=app_msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
        grant(m_a, _AUTH_USERS_SID, _FILE_GENERIC_READ)
        grant(m_b, _AUTH_USERS_SID, _FILE_GENERIC_READ)

        plan2 = svc3.plan_rollback_targets(prop2.proposal_id)
        issued_rb = rt3.policy.issue_nonce(
            action=ApprovalAction.ROLLBACK, subject_id=prop2.proposal_id, risk_level=prop2.risk_level
        )
        prop2_app = svc3.get_proposal(prop2.proposal_id)
        rb_msg2 = ApprovalMessage(
            store_id=rt3.store.store_id,
            owner_id=OWNER,
            trust_generation=issued_rb.trust_generation,
            action=ApprovalAction.ROLLBACK,
            subject_id=prop2_app.proposal_id,
            subject_revision=prop2_app.subject_revision,
            resource_digests=plan2.resource_digests,
            target_files=plan2.target_files,
            risk_level=issued_rb.risk_level,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.ROLLBACK,
            nonce=issued_rb.nonce,
            expires_at=issued_rb.expires_at,
        )
        restore_calls = [0]

        def _crash_on_second_restore(path: Path, mode: int | None) -> None:
            restore_calls[0] += 1
            if restore_calls[0] == 2:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash on second entry")

        monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _crash_on_second_restore)
        with pytest.raises(BrainError):
            svc3.rollback_applied_proposal(
                prop2.proposal_id,
                approval=rb_msg2,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                plan=plan2,
            )
        monkeypatch.undo()

        rb_jid2 = svc3.get_proposal(prop2.proposal_id).active_journal_id
        assert rb_jid2 is not None
        rb_j2 = svc3.get_journal(rb_jid2)
        assert rb_j2.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
        assert rb_j2.files[1].phase is FileJournalPhase.ORIGINAL_MOVED
        payload2 = json.loads(encode_journal(rb_j2).decode("utf-8"))
        payload2["files"][0].pop("replacement_acl", None)
        proposals3.update_journal(decode_journal(json.dumps(payload2).encode("utf-8")))
    finally:
        rt3.close()

    rt4 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals4 = StoreProposalAdapter(rt4.store, e2e.os_)
        authority4 = PolicyApplyAuthority(rt4.policy)
        rep2 = reconcile_and_classify_journals(
            proposals4,
            authority4,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep2.rolled_back_journals == 0
        assert rep2.recovery_required_journals == 1
        assert proposals4.get_journal(rb_jid2).status is ProposalStatus.RECOVERY_REQUIRED
        assert proposals4.get_proposal(prop2.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
    finally:
        rt4.close()


@_WINDOWS_ONLY
def test_windows_legacy_interrupted_apply_with_restored_entry_fails_closed(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store_id = e2e.rt.store.store_id
    f1 = e2e.checkout / "INT_A.md"
    f2 = e2e.checkout / "INT_B.md"
    for f in (f1, f2):
        f.write_bytes(b"U0\n")
        e2e.os_.permissions.secure_file(f)
        grant(f, _USERS_SID, _FILE_GENERIC_READ)

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="legacy interrupted with RESTORED entry",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "INT_A.md", b"U1 a\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "INT_B.md", b"U1 b\n", ManagedFormat.RAW, "r2"),
            TargetWriteInput(e2e.checkout, "INT_FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r3"),
        ),
    )
    publisher = cast(NoReplacePublisher, e2e.os_.publisher)
    real_publish = publisher.publish_no_replace
    pub_calls = [0]

    def _interrupt_third(staging: Path, final: Path) -> None:
        pub_calls[0] += 1
        if pub_calls[0] == 3:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated turn timeout")
        real_publish(staging, final)

    monkeypatch.setattr(publisher, "publish_no_replace", _interrupt_third)
    msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
    monkeypatch.undo()

    jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id
    assert jid is not None

    # Roll back entry 1 (INT_B.md -> RESTORED) and crash before restoring entry 0 (INT_A.md).
    rb_calls = [0]

    def _crash_on_second_restore(path: Path, mode: int | None) -> None:
        rb_calls[0] += 1
        if rb_calls[0] == 2:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash on entry 0")

    monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _crash_on_second_restore)
    with pytest.raises(BrainError):
        e2e.svc.rollback_interrupted_journal(jid)
    monkeypatch.undo()

    j_mid = e2e.svc.get_journal(jid)
    assert j_mid.files[1].phase is FileJournalPhase.RESTORED
    payload = json.loads(encode_journal(j_mid).decode("utf-8"))
    payload["files"][1].pop("original_acl", None)
    payload["files"][1].pop("replacement_acl", None)
    e2e.proposals.update_journal(decode_journal(json.dumps(payload).encode("utf-8")))

    with pytest.raises(BrainError) as direct_exc:
        e2e.svc.rollback_interrupted_journal(jid)
    assert direct_exc.value.code is ErrorCode.INSECURE_PERMISSIONS
    assert e2e.svc.get_journal(jid).status is ProposalStatus.RECOVERY_REQUIRED

    # Also test reconcile_and_classify_journals when journal starts at [ORIGINAL_MOVED, RESTORED] in ROLLING_BACK.
    f3 = e2e.checkout / "INT_C.md"
    f4 = e2e.checkout / "INT_D.md"
    for f in (f3, f4):
        f.write_bytes(b"U0 cd\n")
        e2e.os_.permissions.secure_file(f)
        grant(f, _USERS_SID, _FILE_GENERIC_READ)
    prop2 = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="legacy reconcile with RESTORED entry",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "INT_C.md", b"U1 c\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "INT_D.md", b"U1 d\n", ManagedFormat.RAW, "r2"),
            TargetWriteInput(e2e.checkout, "INT_FAIL2.md", b"U1 fail2\n", ManagedFormat.RAW, "r3"),
        ),
    )
    pub_calls[0] = 0
    monkeypatch.setattr(publisher, "publish_no_replace", _interrupt_third)
    msg2 = _sign(e2e, prop2, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop2.proposal_id, approval=msg2, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
    monkeypatch.undo()
    jid2 = e2e.svc.get_proposal(prop2.proposal_id).active_journal_id
    assert jid2 is not None
    rb_calls[0] = 0
    monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _crash_on_second_restore)
    with pytest.raises(BrainError):
        e2e.svc.rollback_interrupted_journal(jid2)
    monkeypatch.undo()

    j_mid2 = e2e.svc.get_journal(jid2)
    payload2 = json.loads(encode_journal(j_mid2).decode("utf-8"))
    payload2["files"][1].pop("original_acl", None)
    payload2["files"][1].pop("replacement_acl", None)
    e2e.proposals.update_journal(decode_journal(json.dumps(payload2).encode("utf-8")))

    e2e.rt.close()
    rt2 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals2 = StoreProposalAdapter(rt2.store, e2e.os_)
        authority2 = PolicyApplyAuthority(rt2.policy)
        rep = reconcile_and_classify_journals(
            proposals2,
            authority2,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep.rolled_back_journals == 0
        assert rep.recovery_required_journals == 1
        assert proposals2.get_journal(jid2).status is ProposalStatus.RECOVERY_REQUIRED
        assert proposals2.get_proposal(prop2.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
    finally:
        rt2.close()


@_WINDOWS_ONLY
def test_windows_legacy_ended_grant_rolled_back_missing_acl_fails_closed(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store_id = e2e.rt.store.store_id

    # Case 1: 93fe5ee ROLLING_BACK missing replacement_acl with ended grant (journal_closed / rolled_back).
    mcp, mcp_u0, pre_dacl = _setup_slice_json_target(e2e)
    pid1, _ = _apply_json_slice_and_customize_live(e2e, mcp, mcp_u0, pre_dacl)
    plan1 = e2e.svc.plan_rollback_targets(pid1)
    rb_msg1 = _sign(
        e2e,
        e2e.svc.get_proposal(pid1),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan1.target_files,
        resource_digests=plan1.resource_digests,
    )
    orig_update1 = e2e.proposals.update_journal

    def _crash_on_rolled_back_save(journal: ApplyJournal) -> ApplyJournal:
        if journal.status is ProposalStatus.ROLLED_BACK:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash after end_recovery_grant")
        return orig_update1(journal)

    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_on_rolled_back_save)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            pid1,
            approval=rb_msg1,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan1,
        )
    monkeypatch.undo()

    rb_jid1 = e2e.svc.get_proposal(pid1).active_journal_id
    assert rb_jid1 is not None
    rb_j1 = e2e.svc.get_journal(rb_jid1)
    assert e2e.rt.policy.recovery_grant(rb_j1.grant_id).end_reason == "journal_closed"
    e2e.proposals.update_journal(_strip_legacy_acl_fields(rb_j1, "replacement_acl"))

    e2e.rt.close()
    rt2 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals2 = StoreProposalAdapter(rt2.store, e2e.os_)
        authority2 = PolicyApplyAuthority(rt2.policy)
        rep1 = reconcile_and_classify_journals(
            proposals2,
            authority2,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep1.rolled_back_journals == 0
        assert rep1.recovery_required_journals == 1
        assert proposals2.get_journal(rb_jid1).status is ProposalStatus.RECOVERY_REQUIRED
        assert proposals2.get_proposal(pid1).status is ProposalStatus.RECOVERY_REQUIRED
    finally:
        rt2.close()

    # Case 2: a646ce1 interrupted APPLY missing original_acl with ended grant (journal_closed / rolled_back).
    rt3 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals3 = StoreProposalAdapter(rt3.store, e2e.os_)
        authority3 = PolicyApplyAuthority(rt3.policy)
        svc3 = ReviewApplyService(
            proposals3,
            authority3,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        exp2 = e2e.checkout / "ENDED_INT.md"
        exp2.write_bytes(b"U0 ended\n")
        e2e.os_.permissions.secure_file(exp2)
        grant(exp2, _USERS_SID, _FILE_GENERIC_READ)
        prop2 = svc3.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason="legacy ended grant interrupted apply",
            resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(e2e.checkout, "ENDED_INT.md", b"U1 ended\n", ManagedFormat.RAW, "r1"),
                TargetWriteInput(e2e.checkout, "ENDED_FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r2"),
            ),
        )
        publisher = cast(NoReplacePublisher, e2e.os_.publisher)
        real_publish = publisher.publish_no_replace
        calls = [0]

        def _interrupt_second(staging: Path, final: Path) -> None:
            calls[0] += 1
            if calls[0] == 2:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated turn timeout")
            real_publish(staging, final)

        issued_app = rt3.policy.issue_nonce(
            action=ApprovalAction.APPLY, subject_id=prop2.proposal_id, risk_level=prop2.risk_level
        )
        app_msg = ApprovalMessage(
            store_id=rt3.store.store_id,
            owner_id=OWNER,
            trust_generation=issued_app.trust_generation,
            action=ApprovalAction.APPLY,
            subject_id=prop2.proposal_id,
            subject_revision=prop2.subject_revision,
            resource_digests=prop2.resource_digests,
            target_files=prop2.to_target_files(),
            risk_level=issued_app.risk_level,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            nonce=issued_app.nonce,
            expires_at=issued_app.expires_at,
        )
        monkeypatch.setattr(publisher, "publish_no_replace", _interrupt_second)
        with pytest.raises(BrainError):
            svc3.apply_proposal(
                prop2.proposal_id, approval=app_msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
            )
        monkeypatch.undo()

        int_jid = svc3.get_proposal(prop2.proposal_id).active_journal_id
        assert int_jid is not None
        orig_update3 = proposals3.update_journal

        def _crash_on_rolled_back3(journal: ApplyJournal) -> ApplyJournal:
            if journal.status is ProposalStatus.ROLLED_BACK:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash after end_recovery_grant")
            return orig_update3(journal)

        monkeypatch.setattr(proposals3, "update_journal", _crash_on_rolled_back3)
        with pytest.raises(BrainError):
            svc3.rollback_interrupted_journal(int_jid)
        monkeypatch.undo()

        int_j = svc3.get_journal(int_jid)
        assert rt3.policy.recovery_grant(int_j.grant_id).end_reason == "journal_closed"
        proposals3.update_journal(_strip_legacy_acl_fields(int_j, "original_acl", "replacement_acl"))
    finally:
        rt3.close()

    rt4 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals4 = StoreProposalAdapter(rt4.store, e2e.os_)
        authority4 = PolicyApplyAuthority(rt4.policy)
        rep2 = reconcile_and_classify_journals(
            proposals4,
            authority4,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep2.rolled_back_journals == 0
        assert rep2.recovery_required_journals == 1
        assert proposals4.get_journal(int_jid).status is ProposalStatus.RECOVERY_REQUIRED
        assert proposals4.get_proposal(prop2.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
    finally:
        rt4.close()


@_WINDOWS_ONLY
def test_windows_store_v9_policy_v6_and_restore_fences_block_old_restore(trusted_tmp: Path) -> None:
    assert code_version(KERNEL_STORE_MIGRATIONS) >= 9
    assert code_version(KERNEL_POLICY_MIGRATIONS) >= 6

    clock = FakeClock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC))
    os_ = os_adapters(clock=clock)
    old_store_migs = KERNEL_STORE_MIGRATIONS[:8]
    old_policy_migs = KERNEL_POLICY_MIGRATIONS[:5]
    handlers, kinds = kernel_store_extensions()
    checkout = trusted_tmp / "checkout"
    home = trusted_tmp / "home"
    checkout.mkdir()
    home.mkdir()
    os_.permissions.secure_directory(checkout)
    os_.permissions.secure_directory(home)

    # 1. Seed a (v8, v5) data root (simulating 93fe5ee) and take v8 store + v5 policy backups.
    root_dir = trusted_tmp / "v9_root"
    rt_v8 = open_runtime(
        root_dir,
        os_,
        handlers=handlers,
        kinds=kinds,
        store_migrations=old_store_migs,
        policy_migrations=old_policy_migs,
    )
    try:
        signer = rt_v8.policy.enroll_first_signer(_ssh_enrollment())
        store_id = rt_v8.store.store_id
        v8_store_bak = create_store_backup(rt_v8.store, os_, clock.now())
        v5_policy_bak = create_policy_backup(rt_v8.policy, os_, clock.now())
    finally:
        rt_v8.close()

    # Copy (v8, v5) trees before upgrading for snapshot-v9 and mixed cross-store fence checks.
    root_v8_snap = trusted_tmp / "v8_snap"
    root_mixed_store_v9 = trusted_tmp / "mixed_store_v9"
    root_mixed_policy_v6 = trusted_tmp / "mixed_policy_v6"
    for dst in (root_v8_snap, root_mixed_store_v9, root_mixed_policy_v6):
        shutil.copytree(root_dir, dst)
        os_.permissions.secure_directory(dst)

    # 2. Upgrade root_dir to (v9, v6), apply a proposal (writing journal.* v2), and take v9/v6 backups.
    dr_v9 = DataRoot.at(root_dir)
    with acquire_writer_unbumped(dr_v9, os_) as lease:
        migrate_database(dr_v9, lease, os_, target="policy", migrations=KERNEL_POLICY_MIGRATIONS, now=clock.now())
        migrate_database(dr_v9, lease, os_, target="store", migrations=KERNEL_STORE_MIGRATIONS, now=clock.now())

    exp = checkout / "EXPLICIT.md"
    exp.write_bytes(b"U0 explicit\n")
    os_.permissions.secure_file(exp)
    grant(exp, _USERS_SID, _FILE_GENERIC_READ)

    rt_v9 = reopen_kernel_job_runtime(root_dir, store_id, os_)
    try:
        proposals = StoreProposalAdapter(rt_v9.store, os_)
        authority = PolicyApplyAuthority(rt_v9.policy)
        svc = ReviewApplyService(
            proposals, authority, os_, data_root=root_dir, home_dir=home, config_merger=SharedConfigMergerAdapter()
        )
        prop = svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason="v9 journal v2",
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(checkout, "EXPLICIT.md", b"U1 explicit\n", ManagedFormat.RAW, "r1"),),
        )
        issued_app = rt_v9.policy.issue_nonce(
            action=ApprovalAction.APPLY, subject_id=prop.proposal_id, risk_level=prop.risk_level
        )
        app_msg = ApprovalMessage(
            store_id=store_id,
            owner_id=OWNER,
            trust_generation=issued_app.trust_generation,
            action=ApprovalAction.APPLY,
            subject_id=prop.proposal_id,
            subject_revision=prop.subject_revision,
            resource_digests=prop.resource_digests,
            target_files=prop.to_target_files(),
            risk_level=issued_app.risk_level,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            nonce=issued_app.nonce,
            expires_at=issued_app.expires_at,
        )
        svc.apply_proposal(
            prop.proposal_id, approval=app_msg, signer_id=signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
        v9_store_bak = create_store_backup(rt_v9.store, os_, clock.now())
        v6_policy_bak = create_policy_backup(rt_v9.policy, os_, clock.now())
    finally:
        rt_v9.close()

    adapter = StorageMaintenanceAdapter()

    def _issue_restore_msg(
        root_path: Path,
        target_kind: Literal["store", "policy"],
        backup_path: Path,
        s_migs: tuple[Migration, ...],
        p_migs: tuple[Migration, ...],
    ) -> tuple[object, ApprovalMessage]:
        prev = adapter.preview_restore(
            root_path,
            os_,
            target=target_kind,
            backup=backup_path,
            store_id=store_id,
            now=clock.now(),
            store_migrations=s_migs,
            policy_migrations=p_migs,
        )
        dr = DataRoot.at(root_path)
        with acquire_writer_unbumped(dr, os_) as lease:
            pol = PolicyStore.open(dr, lease, os_, migrations=p_migs)
            try:
                issued = pol.issue_nonce(
                    action=ApprovalAction.RESTORE, subject_id=prev.subject_id, risk_level=RiskLevel.HIGH
                )
            finally:
                pol.close()
        msg = ApprovalMessage(
            store_id=store_id,
            owner_id=OWNER,
            trust_generation=issued.trust_generation,
            action=ApprovalAction.RESTORE,
            subject_id=prev.subject_id,
            subject_revision=1,
            resource_digests=(),
            target_files=(),
            risk_level=RiskLevel.HIGH,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.NONE,
            nonce=issued.nonce,
            expires_at=issued.expires_at,
        )
        info = verify_backup(
            backup_path,
            expected_kind=frozenset({"store", "store_full"}) if target_kind == "store" else "policy",
            expected_store_id=store_id,
            migrations=s_migs if target_kind == "store" else p_migs,
            os_=os_,
        )
        return info, msg

    def _unused_nonces_count(policy_db: Path, nonce: str) -> int:
        con = sqlite3.connect(policy_db)
        try:
            row = con.execute(
                "SELECT COUNT(*) FROM approval_nonce WHERE nonce = ? AND state = 'pending'", (nonce,)
            ).fetchone()
            return int(row[0]) if row is not None else 0
        finally:
            con.close()

    # Variant A & C: live (v9, v6) pair refuses old store-first and policy-first without consuming nonce.
    s_info_old, s_msg_live = _issue_restore_msg(
        root_dir, "store", v8_store_bak, KERNEL_STORE_MIGRATIONS, KERNEL_POLICY_MIGRATIONS
    )
    p_info_old, p_msg_live = _issue_restore_msg(
        root_dir, "policy", v5_policy_bak, KERNEL_STORE_MIGRATIONS, KERNEL_POLICY_MIGRATIONS
    )
    store_before = digest_tree(dr_v9.store_dir)
    policy_before = digest_tree(dr_v9.policy_dir)

    for target_kind, bak, info, msg in (
        ("store", v8_store_bak, s_info_old, s_msg_live),
        ("policy", v5_policy_bak, p_info_old, p_msg_live),
    ):
        with pytest.raises(BrainError) as exc_info:
            adapter.execute_offline_restore(
                root_dir,
                store_id,
                os_,
                target=cast(Literal["store", "policy"], target_kind),
                backup=bak,
                manifest=info,  # type: ignore[arg-type]
                now=clock.now(),
                message=msg,
                channel=ApprovalChannel.SSH_KEY,
                signer_id=signer.signer_id,
                verify_live=lambda _: None,
                verify_dr=lambda _hwm, _sig: None,
                store_migrations=old_store_migs,
                policy_migrations=old_policy_migs,
                store_hooks=(),
                policy_hooks=(),
            )
        assert exc_info.value.code is ErrorCode.UNSUPPORTED_VERSION
        assert _unused_nonces_count(dr_v9.policy_db, msg.nonce) == 1
        assert digest_tree(dr_v9.store_dir) == store_before
        assert digest_tree(dr_v9.policy_dir) == policy_before

    # Variant B: restoring from a v9 snapshot (v2 journal.*) onto (v8, v5) refuses UNSUPPORTED_VERSION pre-mutate.
    dr_v8_snap = DataRoot.at(root_v8_snap)
    _, s_msg_v9 = _issue_restore_msg(root_v8_snap, "store", v9_store_bak, KERNEL_STORE_MIGRATIONS, old_policy_migs)
    v8_store_before = digest_tree(dr_v8_snap.store_dir)
    v8_policy_before = digest_tree(dr_v8_snap.policy_dir)
    with pytest.raises(BrainError) as snap_verify_exc:
        adapter.verify_offline_backup_and_ceilings(
            root_v8_snap,
            os_,
            target="store",
            backup=v9_store_bak,
            store_id=store_id,
            store_migrations=old_store_migs,
            policy_migrations=old_policy_migs,
        )
    assert snap_verify_exc.value.code is ErrorCode.UNSUPPORTED_VERSION
    assert _unused_nonces_count(dr_v8_snap.policy_db, s_msg_v9.nonce) == 1
    assert digest_tree(dr_v8_snap.store_dir) == v8_store_before
    assert digest_tree(dr_v8_snap.policy_dir) == v8_policy_before

    with acquire_writer_unbumped(dr_v8_snap, os_) as lease:
        pol5 = PolicyStore.open(dr_v8_snap, lease, os_, migrations=old_policy_migs)
        try:
            with pytest.raises(BrainError) as snap_exc:
                restore_store(
                    dr_v8_snap,
                    lease,
                    os_,
                    v9_store_bak,
                    pol5,
                    clock.now(),
                    migrations=old_store_migs,
                )
            assert snap_exc.value.code is ErrorCode.UNSUPPORTED_VERSION
        finally:
            pol5.close()
    assert _unused_nonces_count(dr_v8_snap.policy_db, s_msg_v9.nonce) == 1
    assert digest_tree(dr_v8_snap.store_dir) == v8_store_before
    assert digest_tree(dr_v8_snap.policy_dir) == v8_policy_before

    # Variant D1: cross-store fence refuses restore_policy (target < 6) when live brain.db holds v9 / journal.* v2.
    dr_mixed_s9 = DataRoot.at(root_mixed_store_v9)
    with acquire_writer_unbumped(dr_mixed_s9, os_) as lease:
        migrate_database(dr_mixed_s9, lease, os_, target="store", migrations=KERNEL_STORE_MIGRATIONS, now=clock.now())
    shutil.copy2(v9_store_bak / "brain.db", dr_mixed_s9.store_db)
    os_.permissions.secure_file(dr_mixed_s9.store_db)
    with acquire_writer_unbumped(dr_mixed_s9, os_) as lease:
        mixed_pol_before = digest_tree(dr_mixed_s9.policy_dir)
        with pytest.raises(BrainError) as pol_fence_exc:
            restore_policy(
                dr_mixed_s9,
                lease,
                os_,
                v5_policy_bak,
                store_id=store_id,
                now=clock.now(),
                migrations=old_policy_migs,
            )
        assert pol_fence_exc.value.code is ErrorCode.UNSUPPORTED_VERSION
        assert digest_tree(dr_mixed_s9.policy_dir) == mixed_pol_before

    # Variant D2: cross-store fence -> restore_store (target < 9) refused when live policy is v6 (even with store v8).
    dr_mixed_p6 = DataRoot.at(root_mixed_policy_v6)
    with acquire_writer_unbumped(dr_mixed_p6, os_) as lease:
        migrate_database(dr_mixed_p6, lease, os_, target="policy", migrations=KERNEL_POLICY_MIGRATIONS, now=clock.now())
        pol6 = PolicyStore.open(dr_mixed_p6, lease, os_, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            mixed_store_before = digest_tree(dr_mixed_p6.store_dir)
            with pytest.raises(BrainError) as store_fence_exc:
                restore_store(
                    dr_mixed_p6,
                    lease,
                    os_,
                    v8_store_bak,
                    pol6,
                    clock.now(),
                    migrations=old_store_migs,
                )
            assert store_fence_exc.value.code is ErrorCode.UNSUPPORTED_VERSION
            assert digest_tree(dr_mixed_p6.store_dir) == mixed_store_before
        finally:
            pol6.close()

    # Also verify restoring v6_policy_bak on live (v9, v6) with old_policy_migs refuses UNSUPPORTED_VERSION.
    with acquire_writer_unbumped(dr_v9, os_) as lease:
        with pytest.raises(BrainError) as pol6_exc:
            restore_policy(
                dr_v9, lease, os_, v6_policy_bak, store_id=store_id, now=clock.now(), migrations=old_policy_migs
            )
        assert pol6_exc.value.code is ErrorCode.UNSUPPORTED_VERSION


@_WINDOWS_ONLY
def test_windows_rollback_applied_rejects_tampered_plan_replacement_acl_without_consuming_approval(
    e2e: E2ECtx,  # noqa: F811
) -> None:
    # 1. Full revert: tamper replacement_acl -> REVISION_CONFLICT without consuming approval.
    _, exp = _setup_non_owner_targets(e2e)
    exp_dacl = _dacl_snapshot(exp)
    p_full = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="tampered plan full",
        resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, "EXPLICIT.md", b"U1 explicit\n", ManagedFormat.RAW, "r1"),),
    )
    app_full = _sign(e2e, p_full, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    e2e.svc.apply_proposal(
        p_full.proposal_id, approval=app_full, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
    )
    plan_full = e2e.svc.plan_rollback_targets(p_full.proposal_id)
    rb_msg_full = _sign(
        e2e,
        e2e.svc.get_proposal(p_full.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan_full.target_files,
        resource_digests=plan_full.resource_digests,
    )
    tampered_full = dataclasses.replace(
        plan_full,
        targets=(dataclasses.replace(plan_full.targets[0], replacement_acl=None),),
    )
    with pytest.raises(BrainError) as exc_full:
        e2e.svc.rollback_applied_proposal(
            p_full.proposal_id,
            approval=rb_msg_full,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=tampered_full,
        )
    assert exc_full.value.code is ErrorCode.REVISION_CONFLICT

    # Same signed approval must still be unconsumed and succeed with the untampered plan.
    assert (
        e2e.svc.rollback_applied_proposal(
            p_full.proposal_id,
            approval=rb_msg_full,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan_full,
        ).status
        is ProposalStatus.ROLLED_BACK
    )
    assert _dacl_snapshot(exp) == exp_dacl

    # 2. Slice revert: tamper replacement_acl -> REVISION_CONFLICT without consuming approval.
    mcp, mcp_u0, pre_dacl = _setup_slice_json_target(e2e)
    pid_slice, live_dacl = _apply_json_slice_and_customize_live(e2e, mcp, mcp_u0, pre_dacl)
    plan_slice = e2e.svc.plan_rollback_targets(pid_slice)
    rb_msg_slice = _sign(
        e2e,
        e2e.svc.get_proposal(pid_slice),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan_slice.target_files,
        resource_digests=plan_slice.resource_digests,
    )
    tampered_slice = dataclasses.replace(
        plan_slice,
        targets=(dataclasses.replace(plan_slice.targets[0], replacement_acl="D:P(A;;FA;;;SY)"),),
    )
    with pytest.raises(BrainError) as exc_slice:
        e2e.svc.rollback_applied_proposal(
            pid_slice,
            approval=rb_msg_slice,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=tampered_slice,
        )
    assert exc_slice.value.code is ErrorCode.REVISION_CONFLICT
    assert (
        e2e.svc.rollback_applied_proposal(
            pid_slice,
            approval=rb_msg_slice,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan_slice,
        ).status
        is ProposalStatus.ROLLED_BACK
    )
    assert _dacl_snapshot(mcp) == live_dacl

    # 3. Multi-target partial tampering: tamper only plan.targets[1].replacement_acl -> REVISION_CONFLICT.
    exp2 = e2e.checkout / "MULTI_EXP.md"
    exp2.write_bytes(b"U0 multi exp\n")
    e2e.os_.permissions.secure_file(exp2)
    grant(exp2, _USERS_SID, _FILE_GENERIC_READ)
    exp2_dacl = _dacl_snapshot(exp2)

    mcp2 = e2e.checkout / "MULTI_MCP.json"
    mcp2_u0 = json.dumps({"theme": "dark", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
    mcp2.write_text(mcp2_u0, encoding="utf-8", newline="\n")
    e2e.os_.permissions.secure_file(mcp2)
    grant(mcp2, _USERS_SID, _FILE_GENERIC_READ)
    js_m2 = merge_json_keys(
        mcp2_u0,
        key_path=("mcpServers", "super-brain"),
        value={"command": "brain-mcp"},
        expected_slice_digest=None,
    )
    p_multi = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="tampered plan multi-target",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "MULTI_EXP.md", b"U1 multi exp\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(
                e2e.checkout,
                "MULTI_MCP.json",
                js_m2.updated_text.encode("utf-8"),
                ManagedFormat.JSON,
                "mcpServers.super-brain",
                js_m2.slice_digest,
            ),
        ),
    )
    app_multi = _sign(e2e, p_multi, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    e2e.svc.apply_proposal(
        p_multi.proposal_id, approval=app_multi, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
    )
    mcp2_obj = json.loads(mcp2.read_text(encoding="utf-8"))
    mcp2_obj["u1Setting"] = "user"
    mcp2.write_text(json.dumps(mcp2_obj, indent=2) + "\n", encoding="utf-8", newline="\n")
    grant(mcp2, _AUTH_USERS_SID, _FILE_GENERIC_READ)
    live_dacl2 = _dacl_snapshot(mcp2)

    plan_multi = e2e.svc.plan_rollback_targets(p_multi.proposal_id)
    rb_msg_multi = _sign(
        e2e,
        e2e.svc.get_proposal(p_multi.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan_multi.target_files,
        resource_digests=plan_multi.resource_digests,
    )
    tampered_multi = dataclasses.replace(
        plan_multi,
        targets=(
            plan_multi.targets[0],
            dataclasses.replace(plan_multi.targets[1], replacement_acl=None),
        ),
    )
    with pytest.raises(BrainError) as exc_multi:
        e2e.svc.rollback_applied_proposal(
            p_multi.proposal_id,
            approval=rb_msg_multi,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=tampered_multi,
        )
    assert exc_multi.value.code is ErrorCode.REVISION_CONFLICT
    assert (
        e2e.svc.rollback_applied_proposal(
            p_multi.proposal_id,
            approval=rb_msg_multi,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan_multi,
        ).status
        is ProposalStatus.ROLLED_BACK
    )
    assert _dacl_snapshot(exp2) == exp2_dacl
    assert _dacl_snapshot(mcp2) == live_dacl2


def _pending_nonce_count(policy_db: Path, nonce: str) -> int:
    con = sqlite3.connect(policy_db)
    try:
        row = con.execute(
            "SELECT COUNT(*) FROM approval_nonce WHERE nonce = ? AND state = 'pending'", (nonce,)
        ).fetchone()
        return int(row[0]) if row is not None else 0
    finally:
        con.close()


def _policy_trust_generation(policy_db: Path) -> int:
    con = sqlite3.connect(policy_db)
    try:
        row = con.execute("SELECT generation FROM trust WHERE id = 1").fetchone()
        assert row is not None
        return int(row[0])
    finally:
        con.close()


@_WINDOWS_ONLY
def test_windows_missing_root_and_acl_probe_error_fail_closed_across_direct_and_ended_grant_recovery(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store_id = e2e.rt.store.store_id
    publisher = cast(NoReplacePublisher, e2e.os_.publisher)
    real_publish = publisher.publish_no_replace

    def _make_interrupted_two_root_apply(
        svc: ReviewApplyService, suffix: str, *, crash_on_apply_publish_idx: int
    ) -> tuple[Path, Path, Path, Path, str]:
        root_a = e2e.checkout.parent / f"root_a_{suffix}"
        root_b = e2e.checkout.parent / f"root_b_{suffix}"
        for r in (root_a, root_b):
            r.mkdir()
            e2e.os_.permissions.secure_directory(r)
        a_file = root_a / "A.md"
        b_file = root_b / "B.md"
        a_file.write_bytes(b"U0 A\n")
        b_file.write_bytes(b"U0 B\n")
        e2e.os_.permissions.secure_file(a_file)
        e2e.os_.permissions.secure_file(b_file)
        grant(a_file, _USERS_SID, _FILE_GENERIC_READ)
        grant(b_file, _USERS_SID, _FILE_GENERIC_READ)

        prop = svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=f"two root interrupted apply {suffix}",
            resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(root_a, "A.md", b"U1 A\n", ManagedFormat.RAW, "r1"),
                TargetWriteInput(root_b, "B.md", b"U1 B\n", ManagedFormat.RAW, "r2"),
                TargetWriteInput(root_b, "FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r3"),
            ),
        )
        calls = [0]

        def _interrupt_apply(staging: Path, final: Path) -> None:
            calls[0] += 1
            if calls[0] == crash_on_apply_publish_idx:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated apply interruption")
            real_publish(staging, final)

        monkeypatch.setattr(publisher, "publish_no_replace", _interrupt_apply)
        msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
        with pytest.raises(BrainError):
            svc.apply_proposal(
                prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
            )
        monkeypatch.undo()
        jid = svc.get_proposal(prop.proposal_id).active_journal_id
        assert jid is not None
        return root_a, root_b, a_file, b_file, jid

    # (a.1) Direct rollback_interrupted_journal: entry 0 (root_a/A.md) is RESTORED lacking original_acl + root_a gone,
    # while entry 1 (root_b/B.md) is ORIGINAL_MOVED -> must fail closed RECOVERY_REQUIRED, NEVER ROLLED_BACK.
    root_a1, _, a1, b1, jid1 = _make_interrupted_two_root_apply(e2e.svc, "direct", crash_on_apply_publish_idx=2)
    j1 = e2e.svc.get_journal(jid1)
    assert j1.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
    assert j1.files[1].phase is FileJournalPhase.ORIGINAL_MOVED
    # Simulate entry 0 already restored (missing original_acl) and root_a deleted while entry 1 remains ORIGINAL_MOVED.
    assert j1.files[0].backup_path is not None
    a1.unlink()
    real_publish(Path(j1.files[0].backup_path), a1)
    payload1 = json.loads(encode_journal(j1).decode("utf-8"))
    payload1["status"] = ProposalStatus.ROLLING_BACK.value
    payload1["files"][0]["phase"] = FileJournalPhase.RESTORED.value
    payload1["files"][0].pop("original_acl", None)
    payload1["files"][0].pop("replacement_acl", None)
    e2e.proposals.update_journal(decode_journal(json.dumps(payload1).encode("utf-8")))
    shutil.rmtree(root_a1)
    assert not b1.exists()

    with pytest.raises(BrainError):
        e2e.svc.rollback_interrupted_journal(jid1)
    j1_after = e2e.svc.get_journal(jid1)
    assert j1_after.status is ProposalStatus.RECOVERY_REQUIRED
    assert j1_after.files[0].phase is FileJournalPhase.CONFLICT
    assert not b1.exists()

    # (a.2) Startup reconcile_and_classify_journals: real rollback crash where root_a target reached RESTORED,
    # strip original_acl on that RESTORED entry + remove root_a while other entry remains pending -> RECOVERY_REQUIRED.
    root_a2 = e2e.checkout.parent / "root_a_reconcile"
    root_b2 = e2e.checkout.parent / "root_b_reconcile"
    for r in (root_a2, root_b2):
        r.mkdir()
        e2e.os_.permissions.secure_directory(r)
    a2 = root_a2 / "A.md"
    b2 = root_b2 / "B.md"
    a2.write_bytes(b"U0 A2\n")
    b2.write_bytes(b"U0 B2\n")
    e2e.os_.permissions.secure_file(a2)
    e2e.os_.permissions.secure_file(b2)
    grant(a2, _USERS_SID, _FILE_GENERIC_READ)
    grant(b2, _USERS_SID, _FILE_GENERIC_READ)

    prop_a2 = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="reconcile missing root RESTORED",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(root_b2, "B.md", b"U1 B2\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(root_a2, "A.md", b"U1 A2\n", ManagedFormat.RAW, "r2"),
            TargetWriteInput(root_b2, "FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r3"),
        ),
    )
    pub_calls = [0]

    def _interrupt_third(staging: Path, final: Path) -> None:
        pub_calls[0] += 1
        if pub_calls[0] == 3:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated apply timeout")
        real_publish(staging, final)

    monkeypatch.setattr(publisher, "publish_no_replace", _interrupt_third)
    msg_a2 = _sign(e2e, prop_a2, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop_a2.proposal_id, approval=msg_a2, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
    monkeypatch.undo()
    jid_a2 = e2e.svc.get_proposal(prop_a2.proposal_id).active_journal_id
    assert jid_a2 is not None

    rb_calls = [0]

    def _crash_on_second_mode(path: Path, mode: int | None) -> None:
        rb_calls[0] += 1
        if rb_calls[0] == 2:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash after root_a RESTORED")

    monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _crash_on_second_mode)
    with pytest.raises(BrainError):
        e2e.svc.rollback_interrupted_journal(jid_a2)
    monkeypatch.undo()

    j_a2_mid = e2e.svc.get_journal(jid_a2)
    assert j_a2_mid.files[1].phase is FileJournalPhase.RESTORED
    payload_a2 = json.loads(encode_journal(j_a2_mid).decode("utf-8"))
    payload_a2["files"][1].pop("original_acl", None)
    payload_a2["files"][1].pop("replacement_acl", None)
    e2e.proposals.update_journal(decode_journal(json.dumps(payload_a2).encode("utf-8")))
    shutil.rmtree(root_a2)

    # (b.1) Active grant path when file_acl raises BrainError(IO_ERROR) -> marks RECOVERY_REQUIRED.
    exp_act = e2e.checkout / "PROBE_ACTIVE.md"
    exp_act.write_bytes(b"U0 probe active\n")
    e2e.os_.permissions.secure_file(exp_act)
    grant(exp_act, _USERS_SID, _FILE_GENERIC_READ)
    prop_act = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="acl probe error active grant",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "PROBE_ACTIVE.md", b"U1 probe\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "PROBE_FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r2"),
        ),
    )
    pub_calls[0] = 0

    def _interrupt_second(staging: Path, final: Path) -> None:
        pub_calls[0] += 1
        if pub_calls[0] == 2:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated apply timeout")
        real_publish(staging, final)

    monkeypatch.setattr(publisher, "publish_no_replace", _interrupt_second)
    msg_act = _sign(e2e, prop_act, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop_act.proposal_id, approval=msg_act, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
    monkeypatch.undo()
    jid_act = e2e.svc.get_proposal(prop_act.proposal_id).active_journal_id
    assert jid_act is not None
    grant_act = e2e.rt.policy.recovery_grant(e2e.svc.get_journal(jid_act).grant_id)
    e2e.authority.open_turn_intent(
        journal_id=jid_act, approval_id=grant_act.approval_id, direction=JournalDirection.ROLLBACK
    )

    # (b.2) Ended-grant path (grant.state == "ended", end_reason == "journal_closed", turn.state == "rolled_back"):
    # crash after end_recovery_grant before final ROLLED_BACK journal save, then fail file_acl probe on startup.
    exp_end = e2e.checkout / "PROBE_ENDED.md"
    exp_end.write_bytes(b"U0 probe ended\n")
    e2e.os_.permissions.secure_file(exp_end)
    grant(exp_end, _USERS_SID, _FILE_GENERIC_READ)
    prop_end = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="acl probe error ended grant",
        resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, "PROBE_ENDED.md", b"U1 ended\n", ManagedFormat.RAW, "r1"),),
    )
    msg_end = _sign(e2e, prop_end, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    e2e.svc.apply_proposal(
        prop_end.proposal_id, approval=msg_end, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
    )
    plan_end = e2e.svc.plan_rollback_targets(prop_end.proposal_id)
    rb_msg_end = _sign(
        e2e,
        e2e.svc.get_proposal(prop_end.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan_end.target_files,
        resource_digests=plan_end.resource_digests,
    )
    orig_update = e2e.proposals.update_journal

    def _crash_on_rolled_back(journal: ApplyJournal) -> ApplyJournal:
        if journal.status is ProposalStatus.ROLLED_BACK:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash after end_recovery_grant")
        return orig_update(journal)

    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_on_rolled_back)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            prop_end.proposal_id,
            approval=rb_msg_end,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan_end,
        )
    monkeypatch.undo()
    jid_end = e2e.svc.get_proposal(prop_end.proposal_id).active_journal_id
    assert jid_end is not None
    assert e2e.rt.policy.recovery_grant(e2e.svc.get_journal(jid_end).grant_id).end_reason == "journal_closed"

    # (b.2b) Interrupted-apply rollback ended-grant (applied_rb == False, hits FileOriginalState.PRESENT branch):
    # interrupt apply on 2nd target, then crash rollback_interrupted_journal after end_recovery_grant.
    exp_int_end = e2e.checkout / "PROBE_INT_ENDED.md"
    exp_int_end.write_bytes(b"U0 probe int ended\n")
    e2e.os_.permissions.secure_file(exp_int_end)
    grant(exp_int_end, _USERS_SID, _FILE_GENERIC_READ)
    prop_int_end = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="acl probe error interrupted ended grant",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "PROBE_INT_ENDED.md", b"U1 int ended\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "PROBE_INT_FAIL.md", b"U1 int fail\n", ManagedFormat.RAW, "r2"),
        ),
    )
    pub_calls[0] = 0
    monkeypatch.setattr(publisher, "publish_no_replace", _interrupt_second)
    msg_int_end = _sign(
        e2e, prop_int_end, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
    )
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop_int_end.proposal_id,
            approval=msg_int_end,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
    monkeypatch.undo()
    jid_int_end = e2e.svc.get_proposal(prop_int_end.proposal_id).active_journal_id
    assert jid_int_end is not None
    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_on_rolled_back)
    with pytest.raises(BrainError):
        e2e.svc.rollback_interrupted_journal(jid_int_end)
    monkeypatch.undo()
    grant_int_end = e2e.rt.policy.recovery_grant(e2e.svc.get_journal(jid_int_end).grant_id)
    assert grant_int_end.state == "ended"
    assert grant_int_end.end_reason == "journal_closed"
    turn_int_end = e2e.authority.turn_intent_for_journal(jid_int_end)
    assert turn_int_end is not None and turn_int_end.state == "rolled_back"

    # Reopen and run reconcile_and_classify_journals while file_acl raises IO_ERROR:
    # covers jid_a2 (missing root RESTORED), jid_act (active), jid_end (applied ended), jid_int_end (interrupted ended).
    e2e.rt.close()
    rt_probe = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals_p = StoreProposalAdapter(rt_probe.store, e2e.os_)
        authority_p = PolicyApplyAuthority(rt_probe.policy)

        def _raise_acl_probe(_path: Path) -> str | None:
            raise BrainError(ErrorCode.IO_ERROR, "simulated acl probe error")

        monkeypatch.setattr(e2e.os_.permissions, "file_acl", _raise_acl_probe)
        rep_probe = reconcile_and_classify_journals(
            proposals_p,
            authority_p,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        monkeypatch.undo()

        assert rep_probe.rolled_back_journals == 0
        assert rep_probe.recovery_required_journals >= 4
        for jid_bad, pid_bad in (
            (jid_a2, prop_a2.proposal_id),
            (jid_act, prop_act.proposal_id),
            (jid_end, prop_end.proposal_id),
            (jid_int_end, prop_int_end.proposal_id),
        ):
            assert proposals_p.get_journal(jid_bad).status is ProposalStatus.RECOVERY_REQUIRED
            assert proposals_p.get_proposal(pid_bad).status is ProposalStatus.RECOVERY_REQUIRED

        # (c) Control cases: ABSENT-original (DELETED / noop_deleted) + noop_untouched + POSIX file_acl -> None.
        svc_ctrl = ReviewApplyService(
            proposals_p,
            authority_p,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        untouched = e2e.checkout / "CTRL_UNTOUCHED.md"
        untouched.write_bytes(b"U0 untouched\n")
        e2e.os_.permissions.secure_file(untouched)
        grant(untouched, _USERS_SID, _FILE_GENERIC_READ)
        untouched_dacl = _dacl_snapshot(untouched)

        prop_ctrl = svc_ctrl.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason="control absent deleted and untouched",
            resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(e2e.checkout, "CTRL_CREATED.md", b"U1 created\n", ManagedFormat.RAW, "r1"),
                TargetWriteInput(e2e.checkout, "CTRL_FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r2"),
                TargetWriteInput(e2e.checkout, "CTRL_UNTOUCHED.md", b"U1 untouched\n", ManagedFormat.RAW, "r3"),
            ),
        )
        pub_calls[0] = 0
        monkeypatch.setattr(publisher, "publish_no_replace", _interrupt_second)
        issued_ctrl = rt_probe.policy.issue_nonce(
            action=ApprovalAction.APPLY, subject_id=prop_ctrl.proposal_id, risk_level=prop_ctrl.risk_level
        )
        msg_ctrl = ApprovalMessage(
            store_id=store_id,
            owner_id=OWNER,
            trust_generation=issued_ctrl.trust_generation,
            action=ApprovalAction.APPLY,
            subject_id=prop_ctrl.proposal_id,
            subject_revision=prop_ctrl.subject_revision,
            resource_digests=prop_ctrl.resource_digests,
            target_files=prop_ctrl.to_target_files(),
            risk_level=issued_ctrl.risk_level,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            nonce=issued_ctrl.nonce,
            expires_at=issued_ctrl.expires_at,
        )
        with pytest.raises(BrainError):
            svc_ctrl.apply_proposal(
                prop_ctrl.proposal_id,
                approval=msg_ctrl,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        jid_ctrl = svc_ctrl.get_proposal(prop_ctrl.proposal_id).active_journal_id
        assert jid_ctrl is not None
        rb_ctrl = svc_ctrl.rollback_interrupted_journal(jid_ctrl)
        assert rb_ctrl.status is ProposalStatus.ROLLED_BACK
        assert [f.phase for f in rb_ctrl.files] == [
            FileJournalPhase.DELETED,
            FileJournalPhase.DELETED,
            FileJournalPhase.RESTORED,
        ]
        assert not (e2e.checkout / "CTRL_CREATED.md").exists()
        assert untouched.read_bytes() == b"U0 untouched\n"
        assert _dacl_snapshot(untouched) == untouched_dacl

        # POSIX _PosixPermissions control: when file_acl returns None, legacy journal missing original_acl succeeds.
        posix_tgt = e2e.checkout / "CTRL_POSIX.md"
        posix_tgt.write_bytes(b"U0 posix\n")
        e2e.os_.permissions.secure_file(posix_tgt)
        prop_posix = svc_ctrl.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason="control posix file_acl None",
            resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(e2e.checkout, "CTRL_POSIX.md", b"U1 posix\n", ManagedFormat.RAW, "r1"),
                TargetWriteInput(e2e.checkout, "CTRL_POSIX_FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r2"),
            ),
        )
        pub_calls[0] = 0
        monkeypatch.setattr(publisher, "publish_no_replace", _interrupt_second)
        issued_px = rt_probe.policy.issue_nonce(
            action=ApprovalAction.APPLY, subject_id=prop_posix.proposal_id, risk_level=prop_posix.risk_level
        )
        msg_px = ApprovalMessage(
            store_id=store_id,
            owner_id=OWNER,
            trust_generation=issued_px.trust_generation,
            action=ApprovalAction.APPLY,
            subject_id=prop_posix.proposal_id,
            subject_revision=prop_posix.subject_revision,
            resource_digests=prop_posix.resource_digests,
            target_files=prop_posix.to_target_files(),
            risk_level=issued_px.risk_level,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            nonce=issued_px.nonce,
            expires_at=issued_px.expires_at,
        )
        with pytest.raises(BrainError):
            svc_ctrl.apply_proposal(
                prop_posix.proposal_id,
                approval=msg_px,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        jid_px = svc_ctrl.get_proposal(prop_posix.proposal_id).active_journal_id
        assert jid_px is not None
        proposals_p.update_journal(_strip_legacy_acl_fields(svc_ctrl.get_journal(jid_px), "original_acl"))

        monkeypatch.setattr(e2e.os_.permissions, "file_acl", lambda _p: None)
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", lambda _p, _a: None)
        rb_px = svc_ctrl.rollback_interrupted_journal(jid_px)
        monkeypatch.undo()
        assert rb_px.status is ProposalStatus.ROLLED_BACK
        assert posix_tgt.read_bytes() == b"U0 posix\n"
    finally:
        rt_probe.close()


@_WINDOWS_ONLY
def test_windows_real_93fe5ee_and_v8_v5_journal_v2_pre_approval_fences_offline_and_online(
    trusted_tmp: Path,
) -> None:
    clock = FakeClock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC))
    os_ = os_adapters(clock=clock)
    old_store_migs = KERNEL_STORE_MIGRATIONS[:8]
    old_policy_migs = KERNEL_POLICY_MIGRATIONS[:5]
    handlers, kinds = kernel_store_extensions()
    backend = ensure_maintenance_backend()
    priv, signer_enr = _ssh_signer_key(OWNER)

    checkout = trusted_tmp / "checkout"
    home = trusted_tmp / "home"
    checkout.mkdir()
    home.mkdir()
    os_.permissions.secure_directory(checkout)
    os_.permissions.secure_directory(home)

    # 1. Seed a genuine (8, 5) pair and take clean v8/v5 backups (journal.* v1-only control).
    root_85 = trusted_tmp / "root_85"
    rt_85_init = open_runtime(
        root_85,
        os_,
        handlers=handlers,
        kinds=kinds,
        store_migrations=old_store_migs,
        policy_migrations=old_policy_migs,
    )
    try:
        signer = rt_85_init.policy.enroll_first_signer(signer_enr)
        store_id = rt_85_init.store.store_id
        v8_clean_bak = create_store_backup(rt_85_init.store, os_, clock.now())
        v5_clean_bak = create_policy_backup(rt_85_init.policy, os_, clock.now())
    finally:
        rt_85_init.close()

    dr_85 = DataRoot.at(root_85)
    assert read_schema_info(dr_85.store_db) == SchemaInfo(8, 8, store_id)
    assert read_schema_info(dr_85.policy_db) == SchemaInfo(5, 5, store_id)

    root_85_clean = trusted_tmp / "root_85_clean"
    shutil.copytree(root_85, root_85_clean)
    os_.permissions.secure_directory(root_85_clean)

    # 2. Record real journal.recorded (handler_version=2) on the (8, 5) pair (exact 64fd7be state) and back up.
    exp = checkout / "V85_TARGET.md"
    exp.write_bytes(b"U0 85\n")
    os_.permissions.secure_file(exp)
    grant(exp, _USERS_SID, _FILE_GENERIC_READ)

    rt_85 = open_runtime(
        root_85,
        os_,
        handlers=handlers,
        kinds=kinds,
        store_migrations=old_store_migs,
        policy_migrations=old_policy_migs,
    )
    try:
        svc_85 = ReviewApplyService(
            StoreProposalAdapter(rt_85.store, os_),
            PolicyApplyAuthority(rt_85.policy),
            os_,
            data_root=root_85,
            home_dir=home,
            config_merger=SharedConfigMergerAdapter(),
        )
        prop_85 = svc_85.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason="v8/v5 journal v2",
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(checkout, "V85_TARGET.md", b"U1 85\n", ManagedFormat.RAW, "r1"),),
        )
        issued_app = rt_85.policy.issue_nonce(
            action=ApprovalAction.APPLY, subject_id=prop_85.proposal_id, risk_level=prop_85.risk_level
        )
        app_msg = ApprovalMessage(
            store_id=store_id,
            owner_id=OWNER,
            trust_generation=issued_app.trust_generation,
            action=ApprovalAction.APPLY,
            subject_id=prop_85.proposal_id,
            subject_revision=prop_85.subject_revision,
            resource_digests=prop_85.resource_digests,
            target_files=prop_85.to_target_files(),
            risk_level=issued_app.risk_level,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            nonce=issued_app.nonce,
            expires_at=issued_app.expires_at,
        )
        svc_85.apply_proposal(
            prop_85.proposal_id, approval=app_msg, signer_id=signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
        con_j2 = sqlite3.connect(dr_85.store_db)
        try:
            j_vers = [
                int(r[0])
                for r in con_j2.execute("SELECT handler_version FROM ledger WHERE kind = 'journal.recorded'").fetchall()
            ]
        finally:
            con_j2.close()
        assert j_vers and all(v >= 2 for v in j_vers)
        v8_j2_store_bak = create_store_backup(rt_85.store, os_, clock.now())
        v5_j2_policy_bak = create_policy_backup(rt_85.policy, os_, clock.now())
    finally:
        rt_85.close()

    def _sign_restore_payload(
        root_path: Path,
        target_kind: Literal["store", "policy"],
        backup_path: Path,
        s_migs: tuple[Migration, ...],
        p_migs: tuple[Migration, ...],
    ) -> tuple[ApprovalMessage, dict[str, Any]]:
        migs = s_migs if target_kind == "store" else p_migs
        expected_kind: Any = frozenset({"store", "store_full"}) if target_kind == "store" else "policy"
        manifest = verify_backup(
            backup_path, expected_kind=expected_kind, expected_store_id=store_id, migrations=migs, os_=os_
        )
        dr_sign = DataRoot.at(root_path)
        with acquire_writer_unbumped(dr_sign, os_) as lease:
            hwm = lease.state().trust_generation_hwm
            if target_kind == "policy":
                diff = preview_policy_restore(
                    dr_sign,
                    backup_path,
                    store_id=store_id,
                    os_=os_,
                    now=clock.now(),
                    migrations=p_migs,
                    hwm=hwm,
                )
                target_epoch_or_gen = diff.next_trust_generation
            else:
                target_epoch_or_gen = lease.state().writer_epoch + 1
            subj = restore_subject_id(
                target_kind=target_kind,
                backup_id=backup_path.name,
                backup_db_digest=manifest.db_digest,
                target_epoch_or_gen=target_epoch_or_gen,
            )
            pol = PolicyStore.open(dr_sign, lease, os_, migrations=p_migs)
            try:
                issued = pol.issue_nonce(action=ApprovalAction.RESTORE, subject_id=subj, risk_level=RiskLevel.HIGH)
            finally:
                pol.close()
        msg = ApprovalMessage(
            store_id=store_id,
            owner_id=OWNER,
            trust_generation=issued.trust_generation,
            action=ApprovalAction.RESTORE,
            subject_id=subj,
            subject_revision=1,
            resource_digests=(ResourceDigest("backup", manifest.db_digest),),
            target_files=(),
            risk_level=RiskLevel.HIGH,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.NONE,
            nonce=issued.nonce,
            expires_at=issued.expires_at,
        )
        payload: dict[str, Any] = {
            "message": msg.to_dict(),
            "channel": ApprovalChannel.SSH_KEY.value,
            "signer_id": signer.signer_id,
            "signature": _ssh_sig_b64(priv, msg.canonical_bytes()),
        }
        return msg, payload

    # (a) Genuine (8, 5) with journal.* v2 under old_store_migs/old_policy_migs:
    # BOTH store & policy fail UNSUPPORTED_VERSION BEFORE consume_approval on offline, direct adapter, AND online.
    cases_85: list[tuple[str, Path, Literal["store", "policy"], Path]] = [
        ("store_onto_clean_85", root_85_clean, "store", v8_j2_store_bak),
        ("store_onto_j2_85", root_85, "store", v8_j2_store_bak),
        ("policy_onto_j2_85", root_85, "policy", v5_j2_policy_bak),
    ]
    for label, target_root, tgt_kind, bak_path in cases_85:
        dr_tgt = DataRoot.at(target_root)
        msg, payload = _sign_restore_payload(target_root, tgt_kind, bak_path, old_store_migs, old_policy_migs)
        assert _pending_nonce_count(dr_tgt.policy_db, msg.nonce) == 1
        gen_before = _policy_trust_generation(dr_tgt.policy_db)
        store_before = digest_tree(dr_tgt.store_dir)
        policy_before = digest_tree(dr_tgt.policy_dir)

        # a.1) offline restore_offline
        with pytest.raises(BrainError, match=".") as off_exc:
            restore_offline(
                target_root,
                store_id,
                os_,
                target=tgt_kind,
                backup=bak_path,
                approval_payload=cast(Any, payload),
                ssh_verifier=make_lazy_ssh_verifier(os_),
                now=clock.now(),
                store_migrations=old_store_migs,
                policy_migrations=old_policy_migs,
                backend=backend,
            )
        assert off_exc.value.code is ErrorCode.UNSUPPORTED_VERSION, label
        assert _pending_nonce_count(dr_tgt.policy_db, msg.nonce) == 1
        assert _policy_trust_generation(dr_tgt.policy_db) == gen_before
        assert digest_tree(dr_tgt.store_dir) == store_before
        assert digest_tree(dr_tgt.policy_dir) == policy_before

        # a.2) direct StorageMaintenanceAdapter.execute_offline_restore
        ver_info = verify_backup(
            bak_path,
            expected_kind=cast(Any, frozenset({"store", "store_full"}) if tgt_kind == "store" else "policy"),
            expected_store_id=store_id,
            migrations=old_store_migs if tgt_kind == "store" else old_policy_migs,
            os_=os_,
        )
        ver_vbi = VerifiedBackupInfo(
            kind=ver_info.kind,
            schema_version=ver_info.schema_version,
            db_digest=ver_info.db_digest,
            trust_generation=ver_info.trust_generation,
            logical_verified=ver_info.logical_verified,
        )
        with pytest.raises(BrainError) as dir_exc:
            backend.execute_offline_restore(
                target_root,
                store_id,
                os_,
                target=tgt_kind,
                backup=bak_path,
                manifest=ver_vbi,
                now=clock.now(),
                message=msg,
                channel=ApprovalChannel.SSH_KEY,
                signer_id=signer.signer_id,
                verify_live=lambda _: None,
                verify_dr=lambda _hwm, _sig: None,
                store_migrations=old_store_migs,
                policy_migrations=old_policy_migs,
                store_hooks=(),
                policy_hooks=(),
            )
        assert dir_exc.value.code is ErrorCode.UNSUPPORTED_VERSION, label
        assert _pending_nonce_count(dr_tgt.policy_db, msg.nonce) == 1
        assert _policy_trust_generation(dr_tgt.policy_db) == gen_before
        assert digest_tree(dr_tgt.store_dir) == store_before
        assert digest_tree(dr_tgt.policy_dir) == policy_before

        # a.3) online validate_restore_approval_target (DaemonRestoreService.execute pre-consume gate)
        rt_onl = open_runtime(
            target_root,
            os_,
            handlers=handlers,
            kinds=kinds,
            store_migrations=old_store_migs,
            policy_migrations=old_policy_migs,
        )
        try:
            onl_store_before = {
                k: v for k, v in digest_tree(dr_tgt.store_dir).items() if not k.endswith("-shm")
            }
            onl_policy_before = {
                k: v for k, v in digest_tree(dr_tgt.policy_dir).items() if not k.endswith("-shm")
            }
            with pytest.raises(BrainError) as onl_exc:
                validate_restore_approval_target(
                    rt_onl.root,
                    rt_onl.lease,
                    os_,
                    target=tgt_kind,
                    backup=bak_path,
                    store_id=store_id,
                    message=msg,
                    now=clock.now(),
                    store_migrations=old_store_migs,
                    policy_migrations=old_policy_migs,
                    backend=backend,
                )
            assert onl_exc.value.code is ErrorCode.UNSUPPORTED_VERSION, label
            assert {
                k: v for k, v in digest_tree(dr_tgt.store_dir).items() if not k.endswith("-shm")
            } == onl_store_before
            assert {
                k: v for k, v in digest_tree(dr_tgt.policy_dir).items() if not k.endswith("-shm")
            } == onl_policy_before
        finally:
            rt_onl.close()
        assert _pending_nonce_count(dr_tgt.policy_db, msg.nonce) == 1
        assert _policy_trust_generation(dr_tgt.policy_db) == gen_before

    # (b) Real 93fe5ee source via git archive against migrated (9, 6) root & (9, 6) backups (both store and policy).
    repo_root = Path(__file__).resolve().parents[2]
    rev_check = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--verify", "93fe5ee"],
        capture_output=True,
        text=True,
        check=False,
    )
    if rev_check.returncode == 0:
        with acquire_writer_unbumped(dr_85, os_) as lease:
            migrate_database(dr_85, lease, os_, target="policy", migrations=KERNEL_POLICY_MIGRATIONS, now=clock.now())
            migrate_database(dr_85, lease, os_, target="store", migrations=KERNEL_STORE_MIGRATIONS, now=clock.now())
        rt_96 = reopen_kernel_job_runtime(root_85, store_id, os_)
        try:
            v9_bak = create_store_backup(rt_96.store, os_, clock.now())
            v6_bak = create_policy_backup(rt_96.policy, os_, clock.now())
        finally:
            rt_96.close()

        archive_tar = trusted_tmp / "93fe5ee_src.tar"
        hist_extract = trusted_tmp / "93fe5ee_extract"
        hist_extract.mkdir()
        arc = subprocess.run(
            ["git", "-C", str(repo_root), "archive", "--format=tar", "-o", str(archive_tar), "93fe5ee", "src"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert arc.returncode == 0
        with tarfile.open(archive_tar, "r:") as tf:
            tf.extractall(hist_extract, filter="data")
        hist_src = hist_extract / "src"
        assert (hist_src / "superbrain" / "application" / "maintenance.py").is_file()

        sub_script = "\n".join(
            [
                "import datetime, json, pathlib, sys",
                "hist_src = pathlib.Path(sys.argv[1]).resolve()",
                "sys.path.insert(0, str(hist_src))",
                "import superbrain",
                "assert pathlib.Path(superbrain.__file__).resolve().is_relative_to(hist_src), superbrain.__file__",
                "from superbrain.adapters.os import os_adapters",
                "from superbrain.application.maintenance import restore_offline",
                "from superbrain.composition._maintenance_wiring import ensure_maintenance_backend",
                "from superbrain.composition.operator_entry import make_lazy_ssh_verifier",
                "from superbrain.core.errors import BrainError",
                "cfg = json.loads(pathlib.Path(sys.argv[2]).read_text(encoding='utf-8'))",
                "os_ = os_adapters()",
                "backend = ensure_maintenance_backend()",
                "try:",
                "    restore_offline(",
                "        pathlib.Path(cfg['root']),",
                "        cfg['store_id'],",
                "        os_,",
                "        target=cfg['target'],",
                "        backup=pathlib.Path(cfg['backup']),",
                "        approval_payload=cfg['approval'],",
                "        ssh_verifier=make_lazy_ssh_verifier(os_),",
                "        now=datetime.datetime.fromisoformat(cfg['now']),",
                "        backend=backend,",
                "    )",
                "    print(json.dumps({'ok': True}))",
                "except BrainError as err:",
                "    print(json.dumps({'ok': False, 'code': err.code.value}))",
            ]
        )
        b_cases: tuple[tuple[Literal["store", "policy"], Path], ...] = (("store", v9_bak), ("policy", v6_bak))
        for tgt_kind_b, bak_b in b_cases:
            msg_b, payload_b = _sign_restore_payload(
                root_85, tgt_kind_b, bak_b, KERNEL_STORE_MIGRATIONS, KERNEL_POLICY_MIGRATIONS
            )
            gen_b_before = _policy_trust_generation(dr_85.policy_db)
            store_b_before = digest_tree(dr_85.store_dir)
            policy_b_before = digest_tree(dr_85.policy_dir)
            cfg_file = trusted_tmp / f"cfg_93fe5ee_{tgt_kind_b}.json"
            cfg_file.write_text(
                json.dumps(
                    {
                        "root": str(root_85),
                        "store_id": store_id,
                        "target": tgt_kind_b,
                        "backup": str(bak_b),
                        "approval": payload_b,
                        "now": clock.now().isoformat(),
                    }
                ),
                encoding="utf-8",
            )
            proc = subprocess.run(
                [sys.executable, "-I", "-c", sub_script, str(hist_src), str(cfg_file)],
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, f"stderr={proc.stderr!r} stdout={proc.stdout!r}"
            res = json.loads(proc.stdout.strip().splitlines()[-1])
            assert res == {"ok": False, "code": ErrorCode.UNSUPPORTED_VERSION.value}
            assert _pending_nonce_count(dr_85.policy_db, msg_b.nonce) == 1
            assert _policy_trust_generation(dr_85.policy_db) == gen_b_before
            assert digest_tree(dr_85.store_dir) == store_b_before
            assert digest_tree(dr_85.policy_dir) == policy_b_before

    # (c) Control case: clean (8, 5) with journal v1 only restores cleanly under (old_store_migs, old_policy_migs).
    ctrl_cases: tuple[tuple[Literal["store", "policy"], Path], ...] = (
        ("store", v8_clean_bak),
        ("policy", v5_clean_bak),
    )
    for ctrl_kind, ctrl_bak in ctrl_cases:
        clock.advance(timedelta(seconds=5))
        _, ctrl_payload = _sign_restore_payload(
            root_85_clean, ctrl_kind, ctrl_bak, old_store_migs, old_policy_migs
        )
        outcome = restore_offline(
            root_85_clean,
            store_id,
            os_,
            target=ctrl_kind,
            backup=ctrl_bak,
            approval_payload=cast(Any, ctrl_payload),
            ssh_verifier=make_lazy_ssh_verifier(os_),
            now=clock.now(),
            store_migrations=old_store_migs,
            policy_migrations=old_policy_migs,
            backend=backend,
        )
        assert outcome.target_kind == ctrl_kind


@_WINDOWS_ONLY
def test_windows_rollback_plan_rejects_delete_replace_collision_target_swap_base_acl_drop_and_crash_replay(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store_id = e2e.rt.store.store_id

    # (a) Delete (ABSENT) vs same-digest replace: setting replacement_bytes/replacement_digest == base_digest
    # and replacement_acl=None must fail REVISION_CONFLICT BEFORE consume_approval.
    del_path = e2e.checkout / "DEL_OR_SAME.md"
    del_bytes = b"created by apply\n"
    prop_del = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="delete vs same digest",
        resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, "DEL_OR_SAME.md", del_bytes, ManagedFormat.RAW, "r1"),),
    )
    app_del = _sign(e2e, prop_del, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    e2e.svc.apply_proposal(
        prop_del.proposal_id, approval=app_del, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
    )
    assert del_path.read_bytes() == del_bytes

    plan_del = e2e.svc.plan_rollback_targets(prop_del.proposal_id)
    assert plan_del.targets[0].replacement_bytes is None
    rb_msg_del = _sign(
        e2e,
        e2e.svc.get_proposal(prop_del.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan_del.target_files,
        resource_digests=plan_del.resource_digests,
    )
    tampered_same_digest = dataclasses.replace(
        plan_del,
        targets=(
            dataclasses.replace(
                plan_del.targets[0],
                replacement_bytes=del_bytes,
                replacement_digest=plan_del.targets[0].base_digest,
                replacement_acl=None,
            ),
        ),
    )
    with pytest.raises(BrainError) as del_exc:
        e2e.svc.rollback_applied_proposal(
            prop_del.proposal_id,
            approval=rb_msg_del,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=tampered_same_digest,
        )
    assert del_exc.value.code is ErrorCode.REVISION_CONFLICT
    assert _pending_nonce_count(e2e.rt.root.policy_db, rb_msg_del.nonce) == 1
    assert del_path.read_bytes() == del_bytes

    assert (
        e2e.svc.rollback_applied_proposal(
            prop_del.proposal_id,
            approval=rb_msg_del,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan_del,
        ).status
        is ProposalStatus.ROLLED_BACK
    )
    assert not del_path.exists()

    # (b) Multi-target cross-swap: pairing target 0's path/TargetFile with target 1's replacement payload/DACL
    # AND reordering plan.targets vs target_files/resource_digests must fail REVISION_CONFLICT BEFORE consume_approval.
    swap_a = e2e.checkout / "SWAP_A.md"
    swap_b = e2e.checkout / "SWAP_B.md"
    swap_a.write_bytes(b"U0 swap A\n")
    swap_b.write_bytes(b"U0 swap B\n")
    e2e.os_.permissions.secure_file(swap_a)
    e2e.os_.permissions.secure_file(swap_b)
    grant(swap_a, _USERS_SID, _FILE_GENERIC_READ)
    grant(swap_b, _AUTH_USERS_SID, _FILE_GENERIC_READ)
    dacl_a = _dacl_snapshot(swap_a)
    dacl_b = _dacl_snapshot(swap_b)
    assert dacl_a != dacl_b

    prop_swap = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="multi-target swap test",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "SWAP_A.md", b"U1 swap A\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "SWAP_B.md", b"U1 swap B\n", ManagedFormat.RAW, "r2"),
        ),
    )
    app_swap = _sign(e2e, prop_swap, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    e2e.svc.apply_proposal(
        prop_swap.proposal_id, approval=app_swap, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
    )

    plan_swap = e2e.svc.plan_rollback_targets(prop_swap.proposal_id)
    rb_msg_swap = _sign(
        e2e,
        e2e.svc.get_proposal(prop_swap.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan_swap.target_files,
        resource_digests=plan_swap.resource_digests,
    )
    t0, t1 = plan_swap.targets
    tampered_cross_payload = dataclasses.replace(
        plan_swap,
        targets=(
            dataclasses.replace(
                t0,
                replacement_bytes=t1.replacement_bytes,
                replacement_digest=t1.replacement_digest,
                replacement_acl=t1.replacement_acl,
            ),
            dataclasses.replace(
                t1,
                replacement_bytes=t0.replacement_bytes,
                replacement_digest=t0.replacement_digest,
                replacement_acl=t0.replacement_acl,
            ),
        ),
    )
    tampered_reorder = dataclasses.replace(plan_swap, targets=(t1, t0))
    tf0, tf1 = plan_swap.target_files
    tampered_signed_cross_bind = dataclasses.replace(
        plan_swap,
        target_files=(tf1, tf0),
        targets=(
            dataclasses.replace(
                t1,
                replacement_bytes=t0.replacement_bytes,
                replacement_digest=t0.replacement_digest,
                replacement_acl=t0.replacement_acl,
            ),
            dataclasses.replace(
                t0,
                replacement_bytes=t1.replacement_bytes,
                replacement_digest=t1.replacement_digest,
                replacement_acl=t1.replacement_acl,
            ),
        ),
    )
    for bad_plan in (tampered_cross_payload, tampered_reorder, tampered_signed_cross_bind):
        with pytest.raises(BrainError) as swap_exc:
            e2e.svc.rollback_applied_proposal(
                prop_swap.proposal_id,
                approval=rb_msg_swap,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                plan=bad_plan,
            )
        assert swap_exc.value.code is ErrorCode.REVISION_CONFLICT
        assert _pending_nonce_count(e2e.rt.root.policy_db, rb_msg_swap.nonce) == 1
        assert swap_a.read_bytes() == b"U1 swap A\n"
        assert swap_b.read_bytes() == b"U1 swap B\n"

    assert (
        e2e.svc.rollback_applied_proposal(
            prop_swap.proposal_id,
            approval=rb_msg_swap,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan_swap,
        ).status
        is ProposalStatus.ROLLED_BACK
    )
    assert swap_a.read_bytes() == b"U0 swap A\n"
    assert swap_b.read_bytes() == b"U0 swap B\n"
    assert _dacl_snapshot(swap_a) == dacl_a
    assert _dacl_snapshot(swap_b) == dacl_b

    # (c) Dropped base_acl=None after live DACL mutation on slice revert -> REVISION_CONFLICT BEFORE consume_approval.
    mcp, mcp_u0, pre_dacl = _setup_slice_json_target(e2e)
    pid_drop, _ = _apply_json_slice_and_customize_live(e2e, mcp, mcp_u0, pre_dacl)
    plan_drop = e2e.svc.plan_rollback_targets(pid_drop)
    assert plan_drop.targets[0].base_acl is not None
    rb_msg_drop = _sign(
        e2e,
        e2e.svc.get_proposal(pid_drop),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan_drop.target_files,
        resource_digests=plan_drop.resource_digests,
    )
    # Mutate live DACL out-of-band (strip _AUTH_USERS_SID) and drop base_acl=None in tampered plan.
    e2e.os_.permissions.secure_file(mcp)
    grant(mcp, _USERS_SID, _FILE_GENERIC_READ)
    mutated_dacl = _dacl_snapshot(mcp)
    mcp_before_drop = mcp.read_bytes()

    tampered_drop = dataclasses.replace(
        plan_drop,
        targets=(dataclasses.replace(plan_drop.targets[0], base_acl=None),),
    )
    with pytest.raises(BrainError) as drop_exc:
        e2e.svc.rollback_applied_proposal(
            pid_drop,
            approval=rb_msg_drop,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=tampered_drop,
        )
    assert drop_exc.value.code is ErrorCode.REVISION_CONFLICT
    assert _pending_nonce_count(e2e.rt.root.policy_db, rb_msg_drop.nonce) == 1
    assert mcp.read_bytes() == mcp_before_drop
    assert _dacl_snapshot(mcp) == mutated_dacl

    # (d) Crash replay before saving journal (after consume_approval + begin_journal_turn), then live slice DACL
    # mutates out-of-band -> reconcile_and_classify_journals marks RECOVERY_REQUIRED without mutating disk.
    mcp_cr = e2e.checkout / "CRASH_SLICE.json"
    mcp_cr_u0 = json.dumps({"theme": "dark", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
    mcp_cr.write_text(mcp_cr_u0, encoding="utf-8", newline="\n")
    e2e.os_.permissions.secure_file(mcp_cr)
    grant(mcp_cr, _USERS_SID, _FILE_GENERIC_READ)
    js_cr = merge_json_keys(
        mcp_cr_u0,
        key_path=("mcpServers", "super-brain"),
        value={"command": "brain-mcp"},
        expected_slice_digest=None,
    )
    prop_cr = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="crash replay slice dacl mutation",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(
                e2e.checkout,
                "CRASH_SLICE.json",
                js_cr.updated_text.encode("utf-8"),
                ManagedFormat.JSON,
                "mcpServers.super-brain",
                js_cr.slice_digest,
            ),
        ),
    )
    app_cr = _sign(e2e, prop_cr, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    e2e.svc.apply_proposal(
        prop_cr.proposal_id, approval=app_cr, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
    )
    cr_obj = json.loads(mcp_cr.read_text(encoding="utf-8"))
    cr_obj["u1Setting"] = {"preserve": True}
    mcp_cr.write_text(json.dumps(cr_obj, indent=2) + "\n", encoding="utf-8", newline="\n")
    grant(mcp_cr, _AUTH_USERS_SID, _FILE_GENERIC_READ)
    plan_cr = e2e.svc.plan_rollback_targets(prop_cr.proposal_id)
    rb_msg_cr = _sign(
        e2e,
        e2e.svc.get_proposal(prop_cr.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan_cr.target_files,
        resource_digests=plan_cr.resource_digests,
    )

    def _crash_before_save_journal(journal: ApplyJournal) -> ApplyJournal:
        raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash after policy turn intent")

    monkeypatch.setattr(e2e.proposals, "save_journal", _crash_before_save_journal)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            prop_cr.proposal_id,
            approval=rb_msg_cr,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan_cr,
        )
    monkeypatch.undo()

    # Out-of-band DACL mutation after consume_approval + begin_journal_turn before journal projection.
    e2e.os_.permissions.secure_file(mcp_cr)
    mutated_cr_dacl = _dacl_snapshot(mcp_cr)
    cr_bytes_before = mcp_cr.read_bytes()

    e2e.rt.close()
    rt_rec = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals_r = StoreProposalAdapter(rt_rec.store, e2e.os_)
        authority_r = PolicyApplyAuthority(rt_rec.policy)
        rep_r = reconcile_and_classify_journals(
            proposals_r,
            authority_r,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep_r.rolled_back_journals == 0
        assert rep_r.recovery_required_journals == 1
        assert proposals_r.get_proposal(prop_cr.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
        assert mcp_cr.read_bytes() == cr_bytes_before
        assert _dacl_snapshot(mcp_cr) == mutated_cr_dacl
    finally:
        rt_rec.close()
