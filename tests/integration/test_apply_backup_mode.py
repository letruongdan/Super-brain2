"""Owner decision 2026-11-29: an apply keeps the data root owner-only and a rollback gives the user's file back
with the mode it had.

The original of a target file is moved into ``apply_staging`` as its backup; a move keeps the user's mode (often
0644), which made ``permissions.tree`` fail after every bootstrap on POSIX. The backup is now 0600 inside the data
root, its original mode is recorded in the journal, and both rollback paths restore it.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal, cast

import pytest

import superbrain.composition._daemon_restore as _daemon_restore
import superbrain.storage._maintenance_adapter as _maintenance_adapter
from superbrain.adapters.harness_config.json_keys import merge_json_keys
from superbrain.adapters.harness_config.merger import SharedConfigMergerAdapter
from superbrain.adapters.os import os_adapters
from superbrain.application._privacy_canary import KernelPrivacyScanner
from superbrain.application._review_apply_rollback import run_applied_rollback_entries
from superbrain.application._review_apply_rollback_int import execute_interrupted_rollback
from superbrain.application.journal_recovery import reconcile_and_classify_journals
from superbrain.application.maintenance import restore_offline
from superbrain.application.review_apply import ReviewApplyService, TargetWriteInput
from superbrain.composition._daemon_restore import DaemonRestoreHandler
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
from superbrain.core.canonical import digest_bytes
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
from superbrain.ports.proposals import RollbackPlan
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
from superbrain.storage.restore import preview_policy_restore, read_restore_epoch, restore_policy, restore_store
from superbrain.storage.runtime import open_runtime
from superbrain.storage.schema import Migration, SchemaInfo, code_version, read_schema_info
from superbrain.storage.writer import acquire_writer_unbumped
from tests.integration.test_apply_journal_e2e import OWNER, E2ECtx, _sign, _ssh_enrollment, e2e  # noqa: F401
from tests.integration.test_doctor_jobs import _ssh_sig_b64, _ssh_signer_key
from tests.storage.test_outbox_r10_ack_durability import _repo_root_with_36bf08d9
from tests.support.clock import FakeClock
from tests.support.fs import digest_tree
from tests.support.inc2_fixture import open_kernel_job_runtime, reopen_kernel_job_runtime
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
    """A Doctor copy stays private under umask 022 and leaves the separately audited data root owner-only."""
    import os

    from superbrain.adapters.os import os_adapters
    from superbrain.composition._daemon_doctor_commit import build_worker_db_snapshot
    from tests.support.inc2_fixture import open_kernel_job_runtime

    os_ = os_adapters()
    rt = open_kernel_job_runtime(trusted_tmp / "data", os_)
    previous = os.umask(0o022)
    try:
        with build_worker_db_snapshot(rt.root, "umask-022", os_) as snap:
            assert not snap.is_relative_to(rt.root.root)
            assert (snap / "store" / "brain.db").is_file()
            assert (snap / "policy" / "policy.db").is_file()
            assert not os_.permissions.problems(snap)
            assert not os_.permissions.check_ancestors(snap)
            assert not os_.permissions.problems(rt.root.root)
        assert not snap.exists(), "the snapshot context left a copy behind"
    finally:
        os.umask(previous)
        rt.close()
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

    # (a.3) Root still exists & accessible, RESTORED entry 0 deleted (direct) or tampered bytes (reconcile)
    # while sibling entry 1 is still ORIGINAL_MOVED -> fail closed RECOVERY_REQUIRED without touching sibling.
    root_a3d, _, a3d, b3d, jid_a3d = _make_interrupted_two_root_apply(e2e.svc, "a3_del", crash_on_apply_publish_idx=2)
    j_a3d = e2e.svc.get_journal(jid_a3d)
    assert j_a3d.files[0].backup_path is not None
    a3d.unlink()
    real_publish(Path(j_a3d.files[0].backup_path), a3d)
    payload_a3d = json.loads(encode_journal(j_a3d).decode("utf-8"))
    payload_a3d["status"] = ProposalStatus.ROLLING_BACK.value
    payload_a3d["files"][0]["phase"] = FileJournalPhase.RESTORED.value
    e2e.proposals.update_journal(decode_journal(json.dumps(payload_a3d).encode("utf-8")))
    a3d.unlink()  # Delete RESTORED target while root_a3d stays accessible and original_acl stays present.
    assert root_a3d.is_dir()

    with pytest.raises(BrainError) as a3d_exc:
        e2e.svc.rollback_interrupted_journal(jid_a3d)
    assert a3d_exc.value.code is ErrorCode.REVISION_CONFLICT
    j_a3d_after = e2e.svc.get_journal(jid_a3d)
    assert j_a3d_after.status is ProposalStatus.RECOVERY_REQUIRED
    assert j_a3d_after.files[0].phase is FileJournalPhase.CONFLICT
    assert not b3d.exists()
    assert j_a3d.files[1].backup_path is not None and Path(j_a3d.files[1].backup_path).exists()

    root_a3t, _, a3t, b3t, jid_a3t = _make_interrupted_two_root_apply(
        e2e.svc, "a3_tamper", crash_on_apply_publish_idx=2
    )
    j_a3t = e2e.svc.get_journal(jid_a3t)
    assert j_a3t.files[0].backup_path is not None
    a3t.unlink()
    real_publish(Path(j_a3t.files[0].backup_path), a3t)
    payload_a3t = json.loads(encode_journal(j_a3t).decode("utf-8"))
    payload_a3t["status"] = ProposalStatus.ROLLING_BACK.value
    payload_a3t["files"][0]["phase"] = FileJournalPhase.RESTORED.value
    e2e.proposals.update_journal(decode_journal(json.dumps(payload_a3t).encode("utf-8")))
    grant_a3t = e2e.rt.policy.recovery_grant(j_a3t.grant_id)
    e2e.authority.open_turn_intent(
        journal_id=jid_a3t, approval_id=grant_a3t.approval_id, direction=JournalDirection.ROLLBACK
    )
    a3t.write_bytes(b"TAMPERED RESTORED BYTES\n")  # Tamper RESTORED target bytes while root & ACL stay intact.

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
    # covers jid_a2, jid_a3t (tampered RESTORED), jid_act (active), jid_end (applied ended), jid_int_end.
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
        assert rep_probe.recovery_required_journals >= 5
        assert not b3t.exists()
        for jid_bad, pid_bad in (
            (jid_a2, prop_a2.proposal_id),
            (jid_a3t, a3t_prop_id := proposals_p.get_journal(jid_a3t).proposal_id),
            (jid_act, prop_act.proposal_id),
            (jid_end, prop_end.proposal_id),
            (jid_int_end, prop_int_end.proposal_id),
        ):
            assert proposals_p.get_journal(jid_bad).status is ProposalStatus.RECOVERY_REQUIRED
            assert proposals_p.get_proposal(pid_bad).status is ProposalStatus.RECOVERY_REQUIRED
        _ = a3t_prop_id

        # (b.3) Root file_acl(root) SUCCEEDS while ONLY target file_acl(tgt) raises BrainError(IO_ERROR):
        # covers active-grant RESTORED+sibling, active-grant run_applied_rollback_entries resume on
        # REPLACEMENT_PUBLISHED, AND both ended-grant branches (applied_rb=True and applied_rb=False).
        svc_b3 = ReviewApplyService(
            proposals_p,
            authority_p,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        real_file_acl = e2e.os_.permissions.file_acl

        def _issue_apply_msg(p: Any) -> ApprovalMessage:
            issued_m = rt_probe.policy.issue_nonce(
                action=ApprovalAction.APPLY, subject_id=p.proposal_id, risk_level=p.risk_level
            )
            return ApprovalMessage(
                store_id=store_id,
                owner_id=OWNER,
                trust_generation=issued_m.trust_generation,
                action=ApprovalAction.APPLY,
                subject_id=p.proposal_id,
                subject_revision=p.subject_revision,
                resource_digests=p.resource_digests,
                target_files=p.to_target_files(),
                risk_level=issued_m.risk_level,
                risk_policy_version=RISK_POLICY_VERSION,
                recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                nonce=issued_m.nonce,
                expires_at=issued_m.expires_at,
            )

        # b.3.1) Active-grant direct rollback_interrupted_journal on RESTORED + sibling
        int_b3_sib = e2e.checkout / "B3_INT_SIB.md"
        int_b3_tgt = e2e.checkout / "B3_INT_TGT.md"
        for f_b3 in (int_b3_sib, int_b3_tgt):
            f_b3.write_bytes(b"U0 b3 int\n")
            e2e.os_.permissions.secure_file(f_b3)
            grant(f_b3, _USERS_SID, _FILE_GENERIC_READ)
        prop_b3_int = svc_b3.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason="b3 target-only probe error interrupted",
            resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(e2e.checkout, "B3_INT_SIB.md", b"U1 b3 sib\n", ManagedFormat.RAW, "r1"),
                TargetWriteInput(e2e.checkout, "B3_INT_TGT.md", b"U1 b3 tgt\n", ManagedFormat.RAW, "r2"),
                TargetWriteInput(e2e.checkout, "B3_INT_FAIL.md", b"U1 b3 fail\n", ManagedFormat.RAW, "r3"),
            ),
        )
        pub_calls[0] = 0
        monkeypatch.setattr(publisher, "publish_no_replace", _interrupt_third)
        with pytest.raises(BrainError):
            svc_b3.apply_proposal(
                prop_b3_int.proposal_id,
                approval=_issue_apply_msg(prop_b3_int),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        jid_b3_int = svc_b3.get_proposal(prop_b3_int.proposal_id).active_journal_id
        assert jid_b3_int is not None
        orig_update_b3 = proposals_p.update_journal

        def _crash_after_tgt_restored(journal: ApplyJournal) -> ApplyJournal:
            saved = orig_update_b3(journal)
            if saved.files[1].phase is FileJournalPhase.RESTORED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash right after entry 1 RESTORED")
            return saved

        monkeypatch.setattr(proposals_p, "update_journal", _crash_after_tgt_restored)
        with pytest.raises(BrainError):
            svc_b3.rollback_interrupted_journal(jid_b3_int)
        monkeypatch.undo()
        assert svc_b3.get_journal(jid_b3_int).files[1].phase is FileJournalPhase.RESTORED
        assert int_b3_sib.read_bytes() == b"U1 b3 sib\n"

        def _only_target_acl_error(fail_paths: set[Path]) -> Any:
            def _probe(path: Path) -> str | None:
                if path in fail_paths:
                    raise BrainError(ErrorCode.IO_ERROR, "target acl probe failed")
                return real_file_acl(path)

            return _probe

        assert real_file_acl(e2e.checkout) is not None
        monkeypatch.setattr(e2e.os_.permissions, "file_acl", _only_target_acl_error({int_b3_tgt}))
        with pytest.raises(BrainError) as b3_int_exc:
            svc_b3.rollback_interrupted_journal(jid_b3_int)
        monkeypatch.undo()
        assert b3_int_exc.value.code is ErrorCode.IO_ERROR
        assert svc_b3.get_journal(jid_b3_int).status is ProposalStatus.RECOVERY_REQUIRED
        assert svc_b3.get_journal(jid_b3_int).files[1].phase is FileJournalPhase.CONFLICT
        assert int_b3_sib.read_bytes() == b"U1 b3 sib\n"

        # b.3.2) Active-grant run_applied_rollback_entries resume on REPLACEMENT_PUBLISHED
        ap_b3_tgt = e2e.checkout / "B3_AP_TGT.md"
        ap_b3_sib = e2e.checkout / "B3_AP_SIB.md"
        for f_ap in (ap_b3_tgt, ap_b3_sib):
            f_ap.write_bytes(b"U0 b3 ap\n")
            e2e.os_.permissions.secure_file(f_ap)
            grant(f_ap, _USERS_SID, _FILE_GENERIC_READ)
        prop_b3_ap = svc_b3.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason="b3 target-only probe error applied resume",
            resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(e2e.checkout, "B3_AP_TGT.md", b"U1 b3 ap tgt\n", ManagedFormat.RAW, "r1"),
                TargetWriteInput(e2e.checkout, "B3_AP_SIB.md", b"U1 b3 ap sib\n", ManagedFormat.RAW, "r2"),
            ),
        )
        svc_b3.apply_proposal(
            prop_b3_ap.proposal_id,
            approval=_issue_apply_msg(prop_b3_ap),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        plan_b3_ap = svc_b3.plan_rollback_targets(prop_b3_ap.proposal_id)
        issued_rb_ap = rt_probe.policy.issue_nonce(
            action=ApprovalAction.ROLLBACK,
            subject_id=prop_b3_ap.proposal_id,
            risk_level=prop_b3_ap.risk_level,
        )
        rb_msg_b3_ap = ApprovalMessage(
            store_id=store_id,
            owner_id=OWNER,
            trust_generation=issued_rb_ap.trust_generation,
            action=ApprovalAction.ROLLBACK,
            subject_id=prop_b3_ap.proposal_id,
            subject_revision=prop_b3_ap.subject_revision,
            resource_digests=plan_b3_ap.resource_digests,
            target_files=plan_b3_ap.target_files,
            risk_level=issued_rb_ap.risk_level,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.ROLLBACK,
            nonce=issued_rb_ap.nonce,
            expires_at=issued_rb_ap.expires_at,
        )
        rb_calls[0] = 0
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _crash_on_second_mode)
        with pytest.raises(BrainError):
            svc_b3.rollback_applied_proposal(
                prop_b3_ap.proposal_id,
                approval=rb_msg_b3_ap,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                plan=plan_b3_ap,
            )
        monkeypatch.undo()
        jid_b3_ap = svc_b3.get_proposal(prop_b3_ap.proposal_id).active_journal_id
        assert jid_b3_ap is not None
        assert svc_b3.get_journal(jid_b3_ap).files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
        assert rt_probe.policy.recovery_grant(svc_b3.get_journal(jid_b3_ap).grant_id).state == "active"

        # b.3.3) Ended-grant applied_rb=True and applied_rb=False with target-only file_acl probe failure
        end_b3_ap = e2e.checkout / "B3_END_AP.md"
        end_b3_ap.write_bytes(b"U0 b3 end ap\n")
        e2e.os_.permissions.secure_file(end_b3_ap)
        grant(end_b3_ap, _USERS_SID, _FILE_GENERIC_READ)
        prop_b3_end_ap = svc_b3.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason="b3 ended applied target probe",
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, "B3_END_AP.md", b"U1 b3 end ap\n", ManagedFormat.RAW, "r1"),),
        )
        svc_b3.apply_proposal(
            prop_b3_end_ap.proposal_id,
            approval=_issue_apply_msg(prop_b3_end_ap),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        plan_b3_end_ap = svc_b3.plan_rollback_targets(prop_b3_end_ap.proposal_id)
        issued_rb_ea = rt_probe.policy.issue_nonce(
            action=ApprovalAction.ROLLBACK,
            subject_id=prop_b3_end_ap.proposal_id,
            risk_level=prop_b3_end_ap.risk_level,
        )
        rb_msg_b3_ea = ApprovalMessage(
            store_id=store_id,
            owner_id=OWNER,
            trust_generation=issued_rb_ea.trust_generation,
            action=ApprovalAction.ROLLBACK,
            subject_id=prop_b3_end_ap.proposal_id,
            subject_revision=prop_b3_end_ap.subject_revision,
            resource_digests=plan_b3_end_ap.resource_digests,
            target_files=plan_b3_end_ap.target_files,
            risk_level=issued_rb_ea.risk_level,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.ROLLBACK,
            nonce=issued_rb_ea.nonce,
            expires_at=issued_rb_ea.expires_at,
        )
        orig_update_p = proposals_p.update_journal

        def _crash_on_rb_p(journal: ApplyJournal) -> ApplyJournal:
            if journal.status is ProposalStatus.ROLLED_BACK:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash after end_recovery_grant")
            return orig_update_p(journal)

        monkeypatch.setattr(proposals_p, "update_journal", _crash_on_rb_p)
        with pytest.raises(BrainError):
            svc_b3.rollback_applied_proposal(
                prop_b3_end_ap.proposal_id,
                approval=rb_msg_b3_ea,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                plan=plan_b3_end_ap,
            )
        monkeypatch.undo()
        jid_b3_end_ap = svc_b3.get_proposal(prop_b3_end_ap.proposal_id).active_journal_id
        assert jid_b3_end_ap is not None

        end_b3_int = e2e.checkout / "B3_END_INT.md"
        end_b3_int.write_bytes(b"U0 b3 end int\n")
        e2e.os_.permissions.secure_file(end_b3_int)
        grant(end_b3_int, _USERS_SID, _FILE_GENERIC_READ)
        prop_b3_end_int = svc_b3.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason="b3 ended interrupted target probe",
            resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(e2e.checkout, "B3_END_INT.md", b"U1 b3 end int\n", ManagedFormat.RAW, "r1"),
                TargetWriteInput(e2e.checkout, "B3_END_FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r2"),
            ),
        )
        pub_calls[0] = 0
        monkeypatch.setattr(publisher, "publish_no_replace", _interrupt_second)
        with pytest.raises(BrainError):
            svc_b3.apply_proposal(
                prop_b3_end_int.proposal_id,
                approval=_issue_apply_msg(prop_b3_end_int),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        jid_b3_end_int = svc_b3.get_proposal(prop_b3_end_int.proposal_id).active_journal_id
        assert jid_b3_end_int is not None
        monkeypatch.setattr(proposals_p, "update_journal", _crash_on_rb_p)
        with pytest.raises(BrainError):
            svc_b3.rollback_interrupted_journal(jid_b3_end_int)
        monkeypatch.undo()

        monkeypatch.setattr(
            e2e.os_.permissions,
            "file_acl",
            _only_target_acl_error({ap_b3_tgt, end_b3_ap, end_b3_int}),
        )
        rep_b3 = reconcile_and_classify_journals(
            proposals_p,
            authority_p,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        monkeypatch.undo()
        assert rep_b3.rolled_back_journals == 0
        assert rep_b3.recovery_required_journals == 3
        for jid_b3, pid_b3 in (
            (jid_b3_ap, prop_b3_ap.proposal_id),
            (jid_b3_end_ap, prop_b3_end_ap.proposal_id),
            (jid_b3_end_int, prop_b3_end_int.proposal_id),
        ):
            assert proposals_p.get_journal(jid_b3).status is ProposalStatus.RECOVERY_REQUIRED
            assert proposals_p.get_proposal(pid_b3).status is ProposalStatus.RECOVERY_REQUIRED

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


def _sign_restore_payloads(
    root_path: Path,
    store_id: str,
    signer_id: str,
    priv: Any,
    clock: FakeClock,
    os_: Any,
    targets: tuple[tuple[Literal["store", "policy"], Path], ...],
    s_migs: tuple[Migration, ...],
    p_migs: tuple[Migration, ...],
) -> list[tuple[ApprovalMessage, dict[str, Any]]]:
    manifests = [
        (
            tgt_kind,
            bak_path,
            verify_backup(
                bak_path,
                expected_kind=cast(Any, frozenset({"store", "store_full"}) if tgt_kind == "store" else "policy"),
                expected_store_id=store_id,
                migrations=s_migs if tgt_kind == "store" else p_migs,
                os_=os_,
            ),
        )
        for tgt_kind, bak_path in targets
    ]
    dr_sign = DataRoot.at(root_path)
    results: list[tuple[ApprovalMessage, dict[str, Any]]] = []
    with acquire_writer_unbumped(dr_sign, os_) as lease:
        hwm = lease.state().trust_generation_hwm
        writer_epoch = lease.state().writer_epoch
        pol = PolicyStore.open(dr_sign, lease, os_, migrations=p_migs)
        try:
            for tgt_kind, bak_path, manifest in manifests:
                if tgt_kind == "policy":
                    diff = preview_policy_restore(
                        dr_sign,
                        bak_path,
                        store_id=store_id,
                        os_=os_,
                        now=clock.now(),
                        migrations=p_migs,
                        hwm=hwm,
                    )
                    target_epoch_or_gen = diff.next_trust_generation
                else:
                    target_epoch_or_gen = writer_epoch + 1
                subj = restore_subject_id(
                    target_kind=tgt_kind,
                    backup_id=bak_path.name,
                    backup_db_digest=manifest.db_digest,
                    target_epoch_or_gen=target_epoch_or_gen,
                )
                issued = pol.issue_nonce(action=ApprovalAction.RESTORE, subject_id=subj, risk_level=RiskLevel.HIGH)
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
                    "signer_id": signer_id,
                    "signature": _ssh_sig_b64(priv, msg.canonical_bytes()),
                }
                results.append((msg, payload))
        finally:
            pol.close()
    return results


def _sign_restore_payload(
    root_path: Path,
    store_id: str,
    signer_id: str,
    priv: Any,
    clock: FakeClock,
    os_: Any,
    target_kind: Literal["store", "policy"],
    backup_path: Path,
    s_migs: tuple[Migration, ...],
    p_migs: tuple[Migration, ...],
) -> tuple[ApprovalMessage, dict[str, Any]]:
    return _sign_restore_payloads(
        root_path, store_id, signer_id, priv, clock, os_, ((target_kind, backup_path),), s_migs, p_migs
    )[0]


@_WINDOWS_ONLY
def test_windows_real_93fe5ee_subprocess_rejects_migrated_v9_v6_pair_without_side_effects(
    trusted_tmp: Path,
) -> None:
    repo_root = _repo_root_with_36bf08d9()
    if repo_root is None:
        pytest.skip("git repo with commit history unavailable")
    rev_check = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--verify", "93fe5ee"],
        capture_output=True,
        text=True,
        check=False,
    )
    if rev_check.returncode != 0:
        pytest.skip("historical commit 93fe5ee not reachable in git history")

    clock = FakeClock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC))
    os_ = os_adapters(clock=clock)
    priv, signer_enr = _ssh_signer_key(OWNER)

    checkout = trusted_tmp / "checkout_93"
    home = trusted_tmp / "home_93"
    checkout.mkdir()
    home.mkdir()
    os_.permissions.secure_directory(checkout)
    os_.permissions.secure_directory(home)

    exp = checkout / "V96_TARGET.md"
    exp.write_bytes(b"U0 96\n")
    os_.permissions.secure_file(exp)
    grant(exp, _USERS_SID, _FILE_GENERIC_READ)

    root_dir = trusted_tmp / "root_96"
    rt_96 = open_kernel_job_runtime(root_dir, os_, role="real-93fe5ee-v96")
    try:
        signer = rt_96.policy.enroll_first_signer(signer_enr)
        store_id = rt_96.store.store_id
        svc_96 = ReviewApplyService(
            StoreProposalAdapter(rt_96.store, os_),
            PolicyApplyAuthority(rt_96.policy),
            os_,
            data_root=root_dir,
            home_dir=home,
            config_merger=SharedConfigMergerAdapter(),
        )
        prop_96 = svc_96.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason="v9/v6 93fe5ee subprocess check",
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(checkout, "V96_TARGET.md", b"U1 96\n", ManagedFormat.RAW, "r1"),),
        )
        issued_app = rt_96.policy.issue_nonce(
            action=ApprovalAction.APPLY, subject_id=prop_96.proposal_id, risk_level=prop_96.risk_level
        )
        app_msg = ApprovalMessage(
            store_id=store_id,
            owner_id=OWNER,
            trust_generation=issued_app.trust_generation,
            action=ApprovalAction.APPLY,
            subject_id=prop_96.proposal_id,
            subject_revision=prop_96.subject_revision,
            resource_digests=prop_96.resource_digests,
            target_files=prop_96.to_target_files(),
            risk_level=issued_app.risk_level,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            nonce=issued_app.nonce,
            expires_at=issued_app.expires_at,
        )
        svc_96.apply_proposal(
            prop_96.proposal_id, approval=app_msg, signer_id=signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
        v9_bak = create_store_backup(rt_96.store, os_, clock.now())
        v6_bak = create_policy_backup(rt_96.policy, os_, clock.now())
    finally:
        rt_96.close()

    dr = DataRoot.at(root_dir)
    archive_tar = trusted_tmp / "93fe5ee_src.tar"
    hist_extract = trusted_tmp / "93fe5ee_extract"
    hist_extract.mkdir()
    subprocess.run(
        ["git", "-C", str(repo_root), "archive", "--format=tar", "-o", str(archive_tar), "93fe5ee", "src"],
        capture_output=True,
        text=True,
        check=True,
    )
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
            "cfgs = json.loads(pathlib.Path(sys.argv[2]).read_text(encoding='utf-8'))",
            "os_ = os_adapters()",
            "backend = ensure_maintenance_backend()",
            "out = []",
            "for cfg in cfgs:",
            "    try:",
            "        restore_offline(",
            "            pathlib.Path(cfg['root']),",
            "            cfg['store_id'],",
            "            os_,",
            "            target=cfg['target'],",
            "            backup=pathlib.Path(cfg['backup']),",
            "            approval_payload=cfg['approval'],",
            "            ssh_verifier=make_lazy_ssh_verifier(os_),",
            "            now=datetime.datetime.fromisoformat(cfg['now']),",
            "            backend=backend,",
            "        )",
            "        out.append({'ok': True})",
            "    except BrainError as err:",
            "        out.append({'ok': False, 'code': err.code.value})",
            "print(json.dumps(out))",
        ]
    )
    signed_both = _sign_restore_payloads(
        root_dir,
        store_id,
        signer.signer_id,
        priv,
        clock,
        os_,
        (("store", v9_bak), ("policy", v6_bak)),
        KERNEL_STORE_MIGRATIONS,
        KERNEL_POLICY_MIGRATIONS,
    )
    gen_b_before = _policy_trust_generation(dr.policy_db)
    store_b_before = digest_tree(dr.store_dir)
    policy_b_before = digest_tree(dr.policy_dir)
    cfg_file = trusted_tmp / "cfg_93fe5ee_both.json"
    cfg_file.write_text(
        json.dumps(
            [
                {
                    "root": str(root_dir),
                    "store_id": store_id,
                    "target": tgt_kind_b,
                    "backup": str(bak_b),
                    "approval": payload_b,
                    "now": clock.now().isoformat(),
                }
                for (tgt_kind_b, bak_b), (_, payload_b) in zip(
                    (("store", v9_bak), ("policy", v6_bak)), signed_both, strict=True
                )
            ]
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
    results = json.loads(proc.stdout.strip().splitlines()[-1])
    assert results == [
        {"ok": False, "code": ErrorCode.UNSUPPORTED_VERSION.value},
        {"ok": False, "code": ErrorCode.UNSUPPORTED_VERSION.value},
    ]
    for msg_b, _ in signed_both:
        assert _pending_nonce_count(dr.policy_db, msg_b.nonce) == 1
    assert _policy_trust_generation(dr.policy_db) == gen_b_before
    assert digest_tree(dr.store_dir) == store_b_before
    assert digest_tree(dr.policy_dir) == policy_b_before


@_WINDOWS_ONLY
def test_windows_real_93fe5ee_and_v8_v5_journal_v2_pre_approval_fences_offline_and_online(
    trusted_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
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

    # 1. Seed a genuine (8, 5) pair with a REAL journal.recorded (handler_version=1) row for control & race bases.
    root_85_v1 = trusted_tmp / "root_85_v1"
    rt_85_init = open_runtime(
        root_85_v1,
        os_,
        handlers=handlers,
        kinds=kinds,
        store_migrations=old_store_migs,
        policy_migrations=old_policy_migs,
    )
    try:
        signer = rt_85_init.policy.enroll_first_signer(signer_enr)
        store_id = rt_85_init.store.store_id
    finally:
        rt_85_init.close()

    v1_target = checkout / "V85_V1_CTRL.md"
    v1_target.write_bytes(b"U0 v1\n")
    os_.permissions.secure_file(v1_target)
    grant(v1_target, _USERS_SID, _FILE_GENERIC_READ)

    v1_kinds = tuple(
        EntryKind(k.kind, 1, k.fields, k.enums, nullable=k.nullable, reserved=k.reserved)
        for k in _proposal_schema.KERNEL_PROPOSAL_KINDS
    )
    monkeypatch.setattr(_proposal_schema, "KERNEL_PROPOSAL_KINDS", v1_kinds)
    monkeypatch.setattr(_proposal_schema.ProposalProjectionHandler, "handler_version", 1)
    v1_handlers, v1_all_kinds = kernel_store_extensions()
    rt_v1 = open_runtime(
        root_85_v1,
        os_,
        handlers=v1_handlers,
        kinds=v1_all_kinds,
        store_migrations=old_store_migs,
        policy_migrations=old_policy_migs,
    )
    try:
        svc_v1 = ReviewApplyService(
            StoreProposalAdapter(rt_v1.store, os_),
            PolicyApplyAuthority(rt_v1.policy),
            os_,
            data_root=root_85_v1,
            home_dir=home,
            config_merger=SharedConfigMergerAdapter(),
        )
        prop_v1 = svc_v1.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason="v8/v5 journal v1 control",
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(checkout, "V85_V1_CTRL.md", b"U1 v1\n", ManagedFormat.RAW, "r1"),),
        )
        issued_v1 = rt_v1.policy.issue_nonce(
            action=ApprovalAction.APPLY, subject_id=prop_v1.proposal_id, risk_level=prop_v1.risk_level
        )
        app_msg_v1 = ApprovalMessage(
            store_id=store_id,
            owner_id=OWNER,
            trust_generation=issued_v1.trust_generation,
            action=ApprovalAction.APPLY,
            subject_id=prop_v1.proposal_id,
            subject_revision=prop_v1.subject_revision,
            resource_digests=prop_v1.resource_digests,
            target_files=prop_v1.to_target_files(),
            risk_level=issued_v1.risk_level,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            nonce=issued_v1.nonce,
            expires_at=issued_v1.expires_at,
        )
        svc_v1.apply_proposal(
            prop_v1.proposal_id, approval=app_msg_v1, signer_id=signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
        v8_v1_store_bak = create_store_backup(rt_v1.store, os_, clock.now())
        v5_v1_policy_bak = create_policy_backup(rt_v1.policy, os_, clock.now())
    finally:
        rt_v1.close()
    monkeypatch.undo()

    dr_85_v1 = DataRoot.at(root_85_v1)
    assert read_schema_info(dr_85_v1.store_db) == SchemaInfo(8, 8, store_id)
    assert read_schema_info(dr_85_v1.policy_db) == SchemaInfo(5, 5, store_id)
    con_v1 = sqlite3.connect(dr_85_v1.store_db)
    try:
        v1_vers = [
            int(r[0])
            for r in con_v1.execute("SELECT handler_version FROM ledger WHERE kind = 'journal.recorded'").fetchall()
        ]
    finally:
        con_v1.close()
    assert v1_vers == [1]

    # Clone (8, 5) + journal v1 pair for: (a) snapshot-only v2 target, (b) live+bak v2, and (c) WAL races.
    root_85_clean = trusted_tmp / "root_85_clean"
    root_85_j2 = trusted_tmp / "root_85_j2"
    for clone_dst in (root_85_clean, root_85_j2):
        shutil.copytree(root_85_v1, clone_dst)
        os_.permissions.secure_directory(clone_dst)

    # 2. Record real journal.recorded (handler_version=2) on root_85_j2 (exact 64fd7be state) and back up.
    exp = checkout / "V85_TARGET.md"
    exp.write_bytes(b"U0 85\n")
    os_.permissions.secure_file(exp)
    grant(exp, _USERS_SID, _FILE_GENERIC_READ)

    rt_85 = open_runtime(
        root_85_j2,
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
            data_root=root_85_j2,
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
        v8_j2_store_bak = create_store_backup(rt_85.store, os_, clock.now())
        v5_j2_policy_bak = create_policy_backup(rt_85.policy, os_, clock.now())
    finally:
        rt_85.close()

    dr_85_j2 = DataRoot.at(root_85_j2)
    con_j2 = sqlite3.connect(dr_85_j2.store_db)
    try:
        j_vers = [
            int(r[0])
            for r in con_j2.execute("SELECT handler_version FROM ledger WHERE kind = 'journal.recorded'").fetchall()
        ]
    finally:
        con_j2.close()
    assert 4 in j_vers

    # (a) Genuine (8, 5) with journal.* v3 under old_store_migs/old_policy_migs:
    # covers snapshot-only v3, live-only v3 + clean v1 backup, and both-v3 across offline, adapter,
    # AND real DaemonRestoreHandler.execute for BOTH store and policy!
    cases_85: list[tuple[str, Path, Literal["store", "policy"], Path]] = [
        ("store_snapshot_only_v2", root_85_clean, "store", v8_j2_store_bak),
        ("store_live_only_v2_clean_bak", root_85_j2, "store", v8_v1_store_bak),
        ("store_both_v2", root_85_j2, "store", v8_j2_store_bak),
        ("policy_live_only_v2_clean_bak", root_85_j2, "policy", v5_v1_policy_bak),
        ("policy_both_v2", root_85_j2, "policy", v5_j2_policy_bak),
    ]
    # Sign once per distinct target_root (saving 3 duplicate acquire/open cycles on root_85_j2).
    signed_by_case: dict[str, tuple[ApprovalMessage, dict[str, Any]]] = {}
    clean_signed = _sign_restore_payloads(
        root_85_clean,
        store_id,
        signer.signer_id,
        priv,
        clock,
        os_,
        (("store", v8_j2_store_bak),),
        old_store_migs,
        old_policy_migs,
    )
    signed_by_case["store_snapshot_only_v2"] = clean_signed[0]
    j2_cases = cases_85[1:]
    j2_signed = _sign_restore_payloads(
        root_85_j2,
        store_id,
        signer.signer_id,
        priv,
        clock,
        os_,
        tuple((tgt_kind, bak_path) for _, _, tgt_kind, bak_path in j2_cases),
        old_store_migs,
        old_policy_migs,
    )
    for (label, _, _, _), pair in zip(j2_cases, j2_signed, strict=True):
        signed_by_case[label] = pair

    # a.1 + a.2) offline restore_offline + direct StorageMaintenanceAdapter.execute_offline_restore
    for label, target_root, tgt_kind, bak_path in cases_85:
        dr_tgt = DataRoot.at(target_root)
        msg, payload = signed_by_case[label]
        assert _pending_nonce_count(dr_tgt.policy_db, msg.nonce) == 1
        gen_before = _policy_trust_generation(dr_tgt.policy_db)
        store_before = digest_tree(dr_tgt.store_dir)
        policy_before = digest_tree(dr_tgt.policy_dir)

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

    # a.3) real online DaemonRestoreHandler.execute (opened once per distinct target_root)
    for target_root, root_cases in ((root_85_clean, cases_85[:1]), (root_85_j2, cases_85[1:])):
        dr_tgt = DataRoot.at(target_root)
        gen_before = _policy_trust_generation(dr_tgt.policy_db)
        rt_onl = open_runtime(
            target_root,
            os_,
            handlers=handlers,
            kinds=kinds,
            store_migrations=old_store_migs,
            policy_migrations=old_policy_migs,
        )
        try:
            daemon_handler = DaemonRestoreHandler(
                session=cast(Any, SimpleNamespace(rt=rt_onl)),
                adapters=os_,
                clock=clock,
                executor=None,
                composite_domain=cast(Any, None),
                instance_id="test-daemon-restore",
                operator=cast(Any, None),
            )
            monkeypatch.setattr(_daemon_restore, "KERNEL_STORE_MIGRATIONS", old_store_migs)
            monkeypatch.setattr(_daemon_restore, "KERNEL_POLICY_MIGRATIONS", old_policy_migs)
            for label, _, tgt_kind, bak_path in root_cases:
                msg, _ = signed_by_case[label]
                onl_store_before = {
                    k: v for k, v in digest_tree(dr_tgt.store_dir).items() if not k.endswith("-shm")
                }
                onl_policy_before = {
                    k: v for k, v in digest_tree(dr_tgt.policy_dir).items() if not k.endswith("-shm")
                }
                with pytest.raises(BrainError) as onl_exc:
                    daemon_handler.execute(
                        tgt_kind,
                        bak_path,
                        msg,
                        signer_id=signer.signer_id,
                        channel=ApprovalChannel.SSH_KEY,
                        new_sign_count=None,
                    )
                assert onl_exc.value.code is ErrorCode.UNSUPPORTED_VERSION, label
                assert {
                    k: v for k, v in digest_tree(dr_tgt.store_dir).items() if not k.endswith("-shm")
                } == onl_store_before
                assert {
                    k: v for k, v in digest_tree(dr_tgt.policy_dir).items() if not k.endswith("-shm")
                } == onl_policy_before
            monkeypatch.undo()
        finally:
            rt_onl.close()
        for label, _, _, _ in root_cases:
            msg, _ = signed_by_case[label]
            assert _pending_nonce_count(dr_tgt.policy_db, msg.nonce) == 1
        assert _policy_trust_generation(dr_tgt.policy_db) == gen_before

    # (c) Control case: genuine journal.recorded v1 in both (8, 5) DB and backups restores cleanly.
    ctrl_cases: tuple[tuple[Literal["store", "policy"], Path], ...] = (
        ("store", v8_v1_store_bak),
        ("policy", v5_v1_policy_bak),
    )
    for ctrl_kind, ctrl_bak in ctrl_cases:
        clock.advance(timedelta(seconds=5))
        _, ctrl_payload = _sign_restore_payload(
            root_85_v1,
            store_id,
            signer.signer_id,
            priv,
            clock,
            os_,
            ctrl_kind,
            ctrl_bak,
            old_store_migs,
            old_policy_migs,
        )
        outcome = restore_offline(
            root_85_v1,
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

    # (e) Post-save_journal PLANNED base_acl preservation across continuous execution AND startup resume:
    # multi-target rollback plan (slice JSON target + sibling RAW target); mutate ONLY slice target's live DACL
    # right after save_journal persists PLANNED before move 0.
    rt_e1 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals_e1 = StoreProposalAdapter(rt_e1.store, e2e.os_)
        authority_e1 = PolicyApplyAuthority(rt_e1.policy)
        svc_e1 = ReviewApplyService(
            proposals_e1,
            authority_e1,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )

        def _setup_multi_slice_and_sibling(
            svc_x: ReviewApplyService, rt_x: Any, tag: str
        ) -> tuple[
            str,
            Path,
            Path,
            bytes,
            tuple[str, bool, list[tuple[int, int, int, str]]],
            tuple[str, bool, list[tuple[int, int, int, str]]],
        ]:
            sl = e2e.checkout / f"SLICE_{tag}.json"
            sb = e2e.checkout / f"SIBLING_{tag}.md"
            sl_u0 = json.dumps({"theme": "dark", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
            sl.write_text(sl_u0, encoding="utf-8", newline="\n")
            sb.write_bytes(f"U0 sib {tag}\n".encode())
            e2e.os_.permissions.secure_file(sl)
            e2e.os_.permissions.secure_file(sb)
            grant(sl, _USERS_SID, _FILE_GENERIC_READ)
            grant(sb, _USERS_SID, _FILE_GENERIC_READ)
            sib_pre_dacl = _dacl_snapshot(sb)
            js_x = merge_json_keys(
                sl_u0,
                key_path=("mcpServers", "super-brain"),
                value={"command": "brain-mcp"},
                expected_slice_digest=None,
            )
            p_x = svc_x.create_proposal(
                owner_id=OWNER,
                kind="bootstrap",
                reason=f"post save_journal base_acl {tag}",
                resources=(RiskResource("c2"),),
                targets=(
                    TargetWriteInput(
                        e2e.checkout, f"SIBLING_{tag}.md", f"U1 sib {tag}\n".encode(), ManagedFormat.RAW, "r1"
                    ),
                    TargetWriteInput(
                        e2e.checkout,
                        f"SLICE_{tag}.json",
                        js_x.updated_text.encode("utf-8"),
                        ManagedFormat.JSON,
                        "mcpServers.super-brain",
                        js_x.slice_digest,
                    ),
                ),
            )
            iss_app = rt_x.policy.issue_nonce(
                action=ApprovalAction.APPLY, subject_id=p_x.proposal_id, risk_level=p_x.risk_level
            )
            msg_app = ApprovalMessage(
                store_id=store_id,
                owner_id=OWNER,
                trust_generation=iss_app.trust_generation,
                action=ApprovalAction.APPLY,
                subject_id=p_x.proposal_id,
                subject_revision=p_x.subject_revision,
                resource_digests=p_x.resource_digests,
                target_files=p_x.to_target_files(),
                risk_level=iss_app.risk_level,
                risk_policy_version=RISK_POLICY_VERSION,
                recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                nonce=iss_app.nonce,
                expires_at=iss_app.expires_at,
            )
            svc_x.apply_proposal(
                p_x.proposal_id, approval=msg_app, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
            )
            obj_x = json.loads(sl.read_text(encoding="utf-8"))
            obj_x["u1Setting"] = {"preserve": True}
            sl.write_text(json.dumps(obj_x, indent=2) + "\n", encoding="utf-8", newline="\n")
            grant(sl, _AUTH_USERS_SID, _FILE_GENERIC_READ)
            sib_post_dacl = _dacl_snapshot(sb)
            return p_x.proposal_id, sl, sb, sl.read_bytes(), sib_pre_dacl, sib_post_dacl

        def _sign_rb_msg(svc_x: ReviewApplyService, rt_x: Any, pid_x: str, plan_x: Any) -> ApprovalMessage:
            p_x = svc_x.get_proposal(pid_x)
            iss = rt_x.policy.issue_nonce(
                action=ApprovalAction.ROLLBACK, subject_id=pid_x, risk_level=p_x.risk_level
            )
            return ApprovalMessage(
                store_id=store_id,
                owner_id=OWNER,
                trust_generation=iss.trust_generation,
                action=ApprovalAction.ROLLBACK,
                subject_id=pid_x,
                subject_revision=p_x.subject_revision,
                resource_digests=plan_x.resource_digests,
                target_files=plan_x.target_files,
                risk_level=iss.risk_level,
                risk_policy_version=RISK_POLICY_VERSION,
                recovery_scope=RecoveryScope.ROLLBACK,
                nonce=iss.nonce,
                expires_at=iss.expires_at,
            )

        # (e.1) Continuous execution: mutate ONLY slice target's live DACL right after save_journal persists PLANNED.
        pid_e1, sl_e1, sb_e1, sl_e1_bytes, _, sb_e1_dacl = _setup_multi_slice_and_sibling(svc_e1, rt_e1, "E1")
        plan_e1 = svc_e1.plan_rollback_targets(pid_e1)
        assert plan_e1.targets[0].base_acl is None and plan_e1.targets[1].base_acl is not None
        rb_msg_e1 = _sign_rb_msg(svc_e1, rt_e1, pid_e1, plan_e1)

        orig_save_e1 = proposals_e1.save_journal
        mutated_e1_dacl: list[tuple[str, bool, list[tuple[int, int, int, str]]]] = []

        def _save_then_mutate_acl_e1(journal: ApplyJournal) -> ApplyJournal:
            saved = orig_save_e1(journal)
            e2e.os_.permissions.secure_file(sl_e1)
            grant(sl_e1, _USERS_SID, _FILE_GENERIC_READ)
            mutated_e1_dacl.append(_dacl_snapshot(sl_e1))
            return saved

        monkeypatch.setattr(proposals_e1, "save_journal", _save_then_mutate_acl_e1)
        with pytest.raises(BrainError) as e1_exc:
            svc_e1.rollback_applied_proposal(
                pid_e1,
                approval=rb_msg_e1,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                plan=plan_e1,
            )
        monkeypatch.undo()
        assert e1_exc.value.code is ErrorCode.REVISION_CONFLICT
        jid_e1 = svc_e1.get_proposal(pid_e1).active_journal_id
        assert jid_e1 is not None
        assert svc_e1.get_journal(jid_e1).status is ProposalStatus.RECOVERY_REQUIRED
        assert svc_e1.get_journal(jid_e1).files[1].phase is FileJournalPhase.CONFLICT
        assert sl_e1.read_bytes() == sl_e1_bytes
        assert _dacl_snapshot(sl_e1) == mutated_e1_dacl[0]
        assert sb_e1.read_bytes() == b"U1 sib E1\n"
        assert _dacl_snapshot(sb_e1) == sb_e1_dacl

        # (e.2) Startup resume: crash right after save_journal persists ROLLING_BACK/PLANNED, mutate slice DACL,
        # then reconcile_and_classify_journals must fail closed into RECOVERY_REQUIRED without moving sibling.
        pid_e2, sl_e2, sb_e2, sl_e2_bytes, _, sb_e2_dacl = _setup_multi_slice_and_sibling(svc_e1, rt_e1, "E2")
        plan_e2 = svc_e1.plan_rollback_targets(pid_e2)
        rb_msg_e2 = _sign_rb_msg(svc_e1, rt_e1, pid_e2, plan_e2)
        orig_update_status_e2 = proposals_e1.update_proposal_status

        def _stage_then_crash_e2(
            proposal_id: str,
            status: ProposalStatus,
            *,
            active_journal_id: str | None = None,
            updated_at: str,
        ) -> Any:
            orig_update_status_e2(
                proposal_id, status, active_journal_id=active_journal_id, updated_at=updated_at
            )
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash after save_journal PLANNED")

        monkeypatch.setattr(proposals_e1, "update_proposal_status", _stage_then_crash_e2)
        with pytest.raises(BrainError):
            svc_e1.rollback_applied_proposal(
                pid_e2,
                approval=rb_msg_e2,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                plan=plan_e2,
            )
        monkeypatch.undo()
        jid_e2 = svc_e1.get_proposal(pid_e2).active_journal_id
        assert jid_e2 is not None
        j_e2_persisted = svc_e1.get_journal(jid_e2)
        assert j_e2_persisted.status is ProposalStatus.ROLLING_BACK
        assert j_e2_persisted.files[1].phase is FileJournalPhase.PLANNED
        assert j_e2_persisted.files[1].base_acl is not None

        e2e.os_.permissions.secure_file(sl_e2)
        grant(sl_e2, _USERS_SID, _FILE_GENERIC_READ)
        mutated_e2_dacl = _dacl_snapshot(sl_e2)

        # Post-publish resume control (REPLACEMENT_PUBLISHED + crash after end_recovery_grant -> ROLLED_BACK).
        pid_ce, sl_ce, sb_ce, _, sb_ce_pre_dacl, _ = _setup_multi_slice_and_sibling(svc_e1, rt_e1, "CTRL")
        sl_ce_live_dacl = _dacl_snapshot(sl_ce)
        plan_ce = svc_e1.plan_rollback_targets(pid_ce)
        rb_msg_ce = _sign_rb_msg(svc_e1, rt_e1, pid_ce, plan_ce)
        orig_update_ce = proposals_e1.update_journal

        def _crash_after_publish_ce(journal: ApplyJournal) -> ApplyJournal:
            if journal.status is ProposalStatus.ROLLED_BACK:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated crash after publish before final save")
            return orig_update_ce(journal)

        monkeypatch.setattr(proposals_e1, "update_journal", _crash_after_publish_ce)
        with pytest.raises(BrainError):
            svc_e1.rollback_applied_proposal(
                pid_ce,
                approval=rb_msg_ce,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                plan=plan_ce,
            )
        monkeypatch.undo()
    finally:
        rt_e1.close()

    rt_e2_rec = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        proposals_e2 = StoreProposalAdapter(rt_e2_rec.store, e2e.os_)
        authority_e2 = PolicyApplyAuthority(rt_e2_rec.policy)
        rep_e2 = reconcile_and_classify_journals(
            proposals_e2,
            authority_e2,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep_e2.rolled_back_journals == 1
        assert rep_e2.recovery_required_journals == 1
        assert proposals_e2.get_journal(jid_e2).status is ProposalStatus.RECOVERY_REQUIRED
        assert proposals_e2.get_proposal(pid_e2).status is ProposalStatus.RECOVERY_REQUIRED
        assert sl_e2.read_bytes() == sl_e2_bytes
        assert _dacl_snapshot(sl_e2) == mutated_e2_dacl
        assert sb_e2.read_bytes() == b"U1 sib E2\n"
        assert _dacl_snapshot(sb_e2) == sb_e2_dacl

        assert proposals_e2.get_proposal(pid_ce).status is ProposalStatus.ROLLED_BACK
        assert "super-brain" not in json.loads(sl_ce.read_text(encoding="utf-8"))["mcpServers"]
        assert _dacl_snapshot(sl_ce) == sl_ce_live_dacl
        assert sb_ce.read_bytes() == b"U0 sib CTRL\n"
        assert _dacl_snapshot(sb_ce) == sb_ce_pre_dacl
    finally:
        rt_e2_rec.close()


def _sign_proposal_msg(
    rt: Any,
    store_id: str,
    prop: Any,
    *,
    action: ApprovalAction,
    recovery_scope: RecoveryScope,
    target_files: tuple[Any, ...] | None = None,
    resource_digests: tuple[Any, ...] | None = None,
) -> ApprovalMessage:
    issued = rt.policy.issue_nonce(action=action, subject_id=prop.proposal_id, risk_level=prop.risk_level)
    return ApprovalMessage(
        store_id=store_id,
        owner_id=OWNER,
        trust_generation=issued.trust_generation,
        action=action,
        subject_id=prop.proposal_id,
        subject_revision=prop.subject_revision,
        resource_digests=prop.resource_digests if resource_digests is None else resource_digests,
        target_files=prop.to_target_files() if target_files is None else target_files,
        risk_level=issued.risk_level,
        risk_policy_version=RISK_POLICY_VERSION,
        recovery_scope=recovery_scope,
        nonce=issued.nonce,
        expires_at=issued.expires_at,
    )


@_WINDOWS_ONLY
def test_windows_recovery_rejects_wrong_readable_dacl_on_settled_and_ended_grants(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store_id = e2e.rt.store.store_id
    publisher = cast(NoReplacePublisher, e2e.os_.publisher)
    real_publish = publisher.publish_no_replace

    def _setup_raw(name: str, body: bytes = b"U0 raw\n") -> Path:
        p = e2e.checkout / name
        p.parent.mkdir(parents=True, exist_ok=True)
        e2e.os_.permissions.secure_directory(p.parent)
        p.write_bytes(body)
        e2e.os_.permissions.secure_file(p)
        grant(p, _USERS_SID, _FILE_GENERIC_READ)
        return p

    def _setup_slice(name: str) -> tuple[Path, str, str]:
        p = e2e.checkout / name
        u0 = json.dumps({"theme": "dark", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
        p.write_text(u0, encoding="utf-8", newline="\n")
        e2e.os_.permissions.secure_file(p)
        grant(p, _USERS_SID, _FILE_GENERIC_READ)
        js = merge_json_keys(
            u0,
            key_path=("mcpServers", "super-brain"),
            value={"command": "brain-mcp"},
            expected_slice_digest=None,
        )
        return p, js.updated_text, js.slice_digest

    def _apply_interrupt_on(
        svc: ReviewApplyService, rt: Any, targets: tuple[TargetWriteInput, ...], fail_at: int
    ) -> str:
        prop = svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=f"interrupt@{fail_at}",
            resources=(RiskResource("c2"),),
            targets=targets,
        )
        calls = [0]

        def _fail_publish(staging: Path, final: Path) -> None:
            calls[0] += 1
            if calls[0] == fail_at:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated apply timeout")
            real_publish(staging, final)

        monkeypatch.setattr(publisher, "publish_no_replace", _fail_publish)
        msg = _sign_proposal_msg(
            rt, store_id, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
        )
        with pytest.raises(BrainError):
            svc.apply_proposal(
                prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
            )
        monkeypatch.undo()
        jid = svc.get_proposal(prop.proposal_id).active_journal_id
        assert jid is not None
        return prop.proposal_id

    # --- Failure Batch (1.a active grant & 1.b ended grant) ---
    # 1.a.1: Active-grant settled RESTORED (interrupted rollback) with wrong readable DACL + pending sibling.
    a_int_sib = _setup_raw("F1_A_INT_SIB.md", b"U0 int sib\n")
    a_int_tgt = _setup_raw("F1_A_INT_TGT.md", b"U0 int tgt\n")
    a_int_pid = _apply_interrupt_on(
        e2e.svc,
        e2e.rt,
        (
            TargetWriteInput(e2e.checkout, "F1_A_INT_SIB.md", b"U1 int sib\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "F1_A_INT_TGT.md", b"U1 int tgt\n", ManagedFormat.RAW, "r2"),
            TargetWriteInput(e2e.checkout, "F1_A_INT_FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r3"),
        ),
        3,
    )
    a_int_jid = e2e.svc.get_proposal(a_int_pid).active_journal_id
    assert a_int_jid is not None
    orig_upd = e2e.proposals.update_journal

    def _crash_when_idx1_restored(j: ApplyJournal) -> ApplyJournal:
        saved = orig_upd(j)
        if saved.files[1].phase is FileJournalPhase.RESTORED:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash after idx 1 RESTORED")
        return saved

    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_when_idx1_restored)
    with pytest.raises(BrainError):
        e2e.svc.rollback_interrupted_journal(a_int_jid)
    monkeypatch.undo()
    assert e2e.svc.get_journal(a_int_jid).files[1].phase is FileJournalPhase.RESTORED
    assert e2e.svc.get_journal(a_int_jid).files[1].backup_path is not None and not getattr(
        e2e.svc.get_journal(a_int_jid).files[1], "untouched", False
    )
    grant(a_int_tgt, _AUTH_USERS_SID, _FILE_GENERIC_READ)  # wrong readable DACL, same bytes & PhysicalObjectId

    # 1.a.2: Active-grant settled REPLACEMENT_PUBLISHED full revert with wrong readable DACL + pending sibling.
    a_full_tgt = _setup_raw("F1_A_FULL_TGT.md", b"U0 full tgt\n")
    a_full_sib = _setup_raw("F1_A_FULL_SIB.md", b"U0 full sib\n")
    a_full_prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="f1 active full revert",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "F1_A_FULL_TGT.md", b"U1 full tgt\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "F1_A_FULL_SIB.md", b"U1 full sib\n", ManagedFormat.RAW, "r2"),
        ),
    )
    e2e.svc.apply_proposal(
        a_full_prop.proposal_id,
        approval=_sign_proposal_msg(
            e2e.rt,
            store_id,
            a_full_prop,
            action=ApprovalAction.APPLY,
            recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
        ),
        signer_id=e2e.signer.signer_id,
        channel=ApprovalChannel.SSH_KEY,
    )
    plan_a_full = e2e.svc.plan_rollback_targets(a_full_prop.proposal_id)
    rb_a_full = _sign_proposal_msg(
        e2e.rt,
        store_id,
        e2e.svc.get_proposal(a_full_prop.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan_a_full.target_files,
        resource_digests=plan_a_full.resource_digests,
    )

    def _crash_when_idx0_rep_pub(j: ApplyJournal) -> ApplyJournal:
        saved = orig_upd(j)
        if saved.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash after idx 0 REPLACEMENT_PUBLISHED")
        return saved

    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_when_idx0_rep_pub)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            a_full_prop.proposal_id,
            approval=rb_a_full,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan_a_full,
        )
    monkeypatch.undo()
    a_full_jid = e2e.svc.get_proposal(a_full_prop.proposal_id).active_journal_id
    assert a_full_jid is not None
    grant(a_full_tgt, _AUTH_USERS_SID, _FILE_GENERIC_READ)

    # 1.a.3: Active-grant settled REPLACEMENT_PUBLISHED slice revert with wrong readable DACL + pending sibling.
    a_sl_tgt, a_sl_txt, a_sl_dig = _setup_slice("F1_A_SLICE_TGT.json")
    a_sl_sib = _setup_raw("F1_A_SLICE_SIB.md", b"U0 sl sib\n")
    a_sl_prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="f1 active slice revert",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(
                e2e.checkout,
                "F1_A_SLICE_TGT.json",
                a_sl_txt.encode("utf-8"),
                ManagedFormat.JSON,
                "mcpServers.super-brain",
                a_sl_dig,
            ),
            TargetWriteInput(e2e.checkout, "F1_A_SLICE_SIB.md", b"U1 sl sib\n", ManagedFormat.RAW, "r2"),
        ),
    )
    e2e.svc.apply_proposal(
        a_sl_prop.proposal_id,
        approval=_sign_proposal_msg(
            e2e.rt, store_id, a_sl_prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
        ),
        signer_id=e2e.signer.signer_id,
        channel=ApprovalChannel.SSH_KEY,
    )
    sl_obj = json.loads(a_sl_tgt.read_text(encoding="utf-8"))
    sl_obj["u1Extra"] = 1
    a_sl_tgt.write_text(json.dumps(sl_obj, indent=2) + "\n", encoding="utf-8", newline="\n")
    grant(a_sl_tgt, _AUTH_USERS_SID, _FILE_GENERIC_READ)
    plan_a_sl = e2e.svc.plan_rollback_targets(a_sl_prop.proposal_id)
    rb_a_sl = _sign_proposal_msg(
        e2e.rt,
        store_id,
        e2e.svc.get_proposal(a_sl_prop.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan_a_sl.target_files,
        resource_digests=plan_a_sl.resource_digests,
    )
    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_when_idx0_rep_pub)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            a_sl_prop.proposal_id,
            approval=rb_a_sl,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan_a_sl,
        )
    monkeypatch.undo()
    a_sl_jid = e2e.svc.get_proposal(a_sl_prop.proposal_id).active_journal_id
    assert a_sl_jid is not None
    e2e.os_.permissions.secure_file(a_sl_tgt)
    grant(a_sl_tgt, _USERS_SID, _FILE_GENERIC_READ)

    # 1.b: Ended-grant (journal_closed, turn=rolled_back) wrong readable DACL across interrupted, full, slice.
    def _crash_on_rolled_back(j: ApplyJournal) -> ApplyJournal:
        if j.status is ProposalStatus.ROLLED_BACK:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash after end_recovery_grant")
        return orig_upd(j)

    e_int_tgt = _setup_raw("F1_E_INT_TGT.md", b"U0 e int\n")
    e_int_pid = _apply_interrupt_on(
        e2e.svc,
        e2e.rt,
        (
            TargetWriteInput(e2e.checkout, "F1_E_INT_TGT.md", b"U1 e int\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "F1_E_INT_FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r2"),
        ),
        2,
    )
    e_int_jid = e2e.svc.get_proposal(e_int_pid).active_journal_id
    assert e_int_jid is not None
    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_on_rolled_back)
    with pytest.raises(BrainError):
        e2e.svc.rollback_interrupted_journal(e_int_jid)
    monkeypatch.undo()
    grant(e_int_tgt, _AUTH_USERS_SID, _FILE_GENERIC_READ)

    e_full_tgt = _setup_raw("F1_E_FULL_TGT.md", b"U0 e full\n")
    e_full_prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="f1 ended full",
        resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, "F1_E_FULL_TGT.md", b"U1 e full\n", ManagedFormat.RAW, "r1"),),
    )
    e2e.svc.apply_proposal(
        e_full_prop.proposal_id,
        approval=_sign_proposal_msg(
            e2e.rt,
            store_id,
            e_full_prop,
            action=ApprovalAction.APPLY,
            recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
        ),
        signer_id=e2e.signer.signer_id,
        channel=ApprovalChannel.SSH_KEY,
    )
    plan_e_full = e2e.svc.plan_rollback_targets(e_full_prop.proposal_id)
    rb_e_full = _sign_proposal_msg(
        e2e.rt,
        store_id,
        e2e.svc.get_proposal(e_full_prop.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan_e_full.target_files,
        resource_digests=plan_e_full.resource_digests,
    )
    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_on_rolled_back)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            e_full_prop.proposal_id,
            approval=rb_e_full,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan_e_full,
        )
    monkeypatch.undo()
    e_full_jid = e2e.svc.get_proposal(e_full_prop.proposal_id).active_journal_id
    assert e_full_jid is not None
    grant(e_full_tgt, _AUTH_USERS_SID, _FILE_GENERIC_READ)

    e_sl_tgt, e_sl_txt, e_sl_dig = _setup_slice("F1_E_SLICE_TGT.json")
    e_sl_prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="f1 ended slice",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(
                e2e.checkout,
                "F1_E_SLICE_TGT.json",
                e_sl_txt.encode("utf-8"),
                ManagedFormat.JSON,
                "mcpServers.super-brain",
                e_sl_dig,
            ),
        ),
    )
    e2e.svc.apply_proposal(
        e_sl_prop.proposal_id,
        approval=_sign_proposal_msg(
            e2e.rt, store_id, e_sl_prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
        ),
        signer_id=e2e.signer.signer_id,
        channel=ApprovalChannel.SSH_KEY,
    )
    e_sl_obj = json.loads(e_sl_tgt.read_text(encoding="utf-8"))
    e_sl_obj["u1Extra"] = 2
    e_sl_tgt.write_text(json.dumps(e_sl_obj, indent=2) + "\n", encoding="utf-8", newline="\n")
    grant(e_sl_tgt, _AUTH_USERS_SID, _FILE_GENERIC_READ)
    plan_e_sl = e2e.svc.plan_rollback_targets(e_sl_prop.proposal_id)
    rb_e_sl = _sign_proposal_msg(
        e2e.rt,
        store_id,
        e2e.svc.get_proposal(e_sl_prop.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan_e_sl.target_files,
        resource_digests=plan_e_sl.resource_digests,
    )
    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_on_rolled_back)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            e_sl_prop.proposal_id,
            approval=rb_e_sl,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan_e_sl,
        )
    monkeypatch.undo()
    e_sl_jid = e2e.svc.get_proposal(e_sl_prop.proposal_id).active_journal_id
    assert e_sl_jid is not None
    e2e.os_.permissions.secure_file(e_sl_tgt)
    grant(e_sl_tgt, _USERS_SID, _FILE_GENERIC_READ)

    # Pinned parent_physical_id disappearing after DELETED (active grant AND ended grant).
    pinned_a = e2e.checkout / "pinned_a"
    pinned_e = e2e.checkout / "pinned_e"
    for pdir in (pinned_a, pinned_e):
        pdir.mkdir()
        e2e.os_.permissions.secure_directory(pdir)
    pin_act_sib = _setup_raw("F1_PIN_ACT_SIB.md", b"U0 pin sib\n")
    pin_act_pid = _apply_interrupt_on(
        e2e.svc,
        e2e.rt,
        (
            TargetWriteInput(e2e.checkout, "F1_PIN_ACT_SIB.md", b"U1 pin sib\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "pinned_a/DEL.md", b"U1 pin del\n", ManagedFormat.RAW, "r2"),
            TargetWriteInput(e2e.checkout, "F1_PIN_ACT_FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r3"),
        ),
        3,
    )
    pin_act_jid = e2e.svc.get_proposal(pin_act_pid).active_journal_id
    assert pin_act_jid is not None

    def _crash_when_idx1_deleted(j: ApplyJournal) -> ApplyJournal:
        saved = orig_upd(j)
        if saved.files[1].phase is FileJournalPhase.DELETED:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash after pinned_a DELETED")
        return saved

    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_when_idx1_deleted)
    with pytest.raises(BrainError):
        e2e.svc.rollback_interrupted_journal(pin_act_jid)
    monkeypatch.undo()
    shutil.rmtree(pinned_a)

    pin_end_pid = _apply_interrupt_on(
        e2e.svc,
        e2e.rt,
        (
            TargetWriteInput(e2e.checkout, "pinned_e/DEL.md", b"U1 pin end del\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "F1_PIN_END_FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r2"),
        ),
        2,
    )
    pin_end_jid = e2e.svc.get_proposal(pin_end_pid).active_journal_id
    assert pin_end_jid is not None
    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_on_rolled_back)
    with pytest.raises(BrainError):
        e2e.svc.rollback_interrupted_journal(pin_end_jid)
    monkeypatch.undo()
    shutil.rmtree(pinned_e)

    e2e.rt.close()
    rt_fail = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        props_f = StoreProposalAdapter(rt_fail.store, e2e.os_)
        auth_f = PolicyApplyAuthority(rt_fail.policy)
        rep_fail = reconcile_and_classify_journals(
            props_f,
            auth_f,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep_fail.rolled_back_journals == 0
        assert rep_fail.recovery_required_journals == 8
        for jid_bad, pid_bad in (
            (a_int_jid, a_int_pid),
            (a_full_jid, a_full_prop.proposal_id),
            (a_sl_jid, a_sl_prop.proposal_id),
            (e_int_jid, e_int_pid),
            (e_full_jid, e_full_prop.proposal_id),
            (e_sl_jid, e_sl_prop.proposal_id),
            (pin_act_jid, pin_act_pid),
            (pin_end_jid, pin_end_pid),
        ):
            assert props_f.get_journal(jid_bad).status is ProposalStatus.RECOVERY_REQUIRED
            assert props_f.get_proposal(pid_bad).status is ProposalStatus.RECOVERY_REQUIRED
        assert a_int_sib.read_bytes() == b"U1 int sib\n"
        assert a_full_sib.read_bytes() == b"U1 full sib\n"
        assert a_sl_sib.read_bytes() == b"U1 sl sib\n"
        assert pin_act_sib.read_bytes() == b"U1 pin sib\n"
    finally:
        rt_fail.close()

    # --- Controls Batch: noop_untouched (active & ended), ABSENT/DELETED (active & ended), unpinned parent ---
    rt_c1 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        props_c1 = StoreProposalAdapter(rt_c1.store, e2e.os_)
        auth_c1 = PolicyApplyAuthority(rt_c1.policy)
        svc_c1 = ReviewApplyService(
            props_c1, auth_c1, e2e.os_, data_root=e2e.root, home_dir=e2e.home, config_merger=SharedConfigMergerAdapter()
        )
        orig_upd_c1 = props_c1.update_journal

        def _crash_idx2_restored_c1(j: ApplyJournal) -> ApplyJournal:
            saved = orig_upd_c1(j)
            if saved.files[2].phase is FileJournalPhase.RESTORED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash after idx 2 RESTORED")
            return saved

        def _crash_idx1_deleted_c1(j: ApplyJournal) -> ApplyJournal:
            saved = orig_upd_c1(j)
            if saved.files[1].phase is FileJournalPhase.DELETED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash after idx 1 DELETED")
            return saved

        def _crash_rolled_back_c1(j: ApplyJournal) -> ApplyJournal:
            if j.status is ProposalStatus.ROLLED_BACK:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash after end_recovery_grant")
            return orig_upd_c1(j)

        _setup_raw("C_UNT_ACT_APP.md", b"U0 unt app\n")
        unt_act_tgt = _setup_raw("C_UNT_ACT_TGT.md", b"U0 unt act\n")
        unt_act_pid = _apply_interrupt_on(
            svc_c1,
            rt_c1,
            (
                TargetWriteInput(e2e.checkout, "C_UNT_ACT_APP.md", b"U1 unt app\n", ManagedFormat.RAW, "r1"),
                TargetWriteInput(e2e.checkout, "C_UNT_ACT_FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r2"),
                TargetWriteInput(e2e.checkout, "C_UNT_ACT_TGT.md", b"U1 unt act\n", ManagedFormat.RAW, "r3"),
            ),
            2,
        )
        unt_act_jid = svc_c1.get_proposal(unt_act_pid).active_journal_id
        assert unt_act_jid is not None
        monkeypatch.setattr(props_c1, "update_journal", _crash_idx2_restored_c1)
        with pytest.raises(BrainError):
            svc_c1.rollback_interrupted_journal(unt_act_jid)
        monkeypatch.undo()
        assert svc_c1.get_journal(unt_act_jid).files[2].untouched is True
        grant(unt_act_tgt, _AUTH_USERS_SID, _FILE_GENERIC_READ)
        newer_unt_act_dacl = _dacl_snapshot(unt_act_tgt)

        _setup_raw("C_UNT_END_APP.md", b"U0 unt end app\n")
        unt_end_tgt = _setup_raw("C_UNT_END_TGT.md", b"U0 unt end\n")
        unt_end_pid = _apply_interrupt_on(
            svc_c1,
            rt_c1,
            (
                TargetWriteInput(e2e.checkout, "C_UNT_END_APP.md", b"U1 unt end app\n", ManagedFormat.RAW, "r1"),
                TargetWriteInput(e2e.checkout, "C_UNT_END_FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r2"),
                TargetWriteInput(e2e.checkout, "C_UNT_END_TGT.md", b"U1 unt end\n", ManagedFormat.RAW, "r3"),
            ),
            2,
        )
        unt_end_jid = svc_c1.get_proposal(unt_end_pid).active_journal_id
        assert unt_end_jid is not None
        monkeypatch.setattr(props_c1, "update_journal", _crash_rolled_back_c1)
        with pytest.raises(BrainError):
            svc_c1.rollback_interrupted_journal(unt_end_jid)
        monkeypatch.undo()
        assert svc_c1.get_journal(unt_end_jid).files[2].untouched is True
        grant(unt_end_tgt, _AUTH_USERS_SID, _FILE_GENERIC_READ)
        newer_unt_end_dacl = _dacl_snapshot(unt_end_tgt)

        _setup_raw("C_ABS_ACT_SIB.md", b"U0 abs sib\n")
        abs_act_pid = _apply_interrupt_on(
            svc_c1,
            rt_c1,
            (
                TargetWriteInput(e2e.checkout, "C_ABS_ACT_SIB.md", b"U1 abs sib\n", ManagedFormat.RAW, "r1"),
                TargetWriteInput(e2e.checkout, "C_ABS_ACT_DEL.md", b"U1 abs del\n", ManagedFormat.RAW, "r2"),
                TargetWriteInput(e2e.checkout, "C_ABS_ACT_FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r3"),
            ),
            3,
        )
        abs_act_jid = svc_c1.get_proposal(abs_act_pid).active_journal_id
        assert abs_act_jid is not None
        monkeypatch.setattr(props_c1, "update_journal", _crash_idx1_deleted_c1)
        with pytest.raises(BrainError):
            svc_c1.rollback_interrupted_journal(abs_act_jid)
        monkeypatch.undo()

        abs_end_pid = _apply_interrupt_on(
            svc_c1,
            rt_c1,
            (
                TargetWriteInput(e2e.checkout, "C_ABS_END_DEL.md", b"U1 abs end\n", ManagedFormat.RAW, "r1"),
                TargetWriteInput(e2e.checkout, "C_ABS_END_FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r2"),
            ),
            2,
        )
        abs_end_jid = svc_c1.get_proposal(abs_end_pid).active_journal_id
        assert abs_end_jid is not None
        monkeypatch.setattr(props_c1, "update_journal", _crash_rolled_back_c1)
        with pytest.raises(BrainError):
            svc_c1.rollback_interrupted_journal(abs_end_jid)
        monkeypatch.undo()

        # Unpinned parent_physical_id=None ABSENT subdir controls (active & ended) succeed when subdir is absent.
        _setup_raw("C_UNPIN_ACT_SIB.md", b"U0 unpin sib\n")
        unpin_act_pid = _apply_interrupt_on(
            svc_c1,
            rt_c1,
            (
                TargetWriteInput(e2e.checkout, "C_UNPIN_ACT_SIB.md", b"U1 unpin sib\n", ManagedFormat.RAW, "r1"),
                TargetWriteInput(e2e.checkout, "C_UNPIN_ACT_FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r2"),
                TargetWriteInput(e2e.checkout, "unpin_a/DEL.md", b"U1 unpin del\n", ManagedFormat.RAW, "r3"),
            ),
            2,
        )
        unpin_act_jid = svc_c1.get_proposal(unpin_act_pid).active_journal_id
        assert unpin_act_jid is not None
        assert svc_c1.get_journal(unpin_act_jid).files[2].parent_physical_id is None

        def _crash_idx2_deleted_c1(j: ApplyJournal) -> ApplyJournal:
            saved = orig_upd_c1(j)
            if saved.files[2].phase is FileJournalPhase.DELETED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash after idx 2 DELETED")
            return saved

        monkeypatch.setattr(props_c1, "update_journal", _crash_idx2_deleted_c1)
        with pytest.raises(BrainError):
            svc_c1.rollback_interrupted_journal(unpin_act_jid)
        monkeypatch.undo()

        unpin_end_pid = _apply_interrupt_on(
            svc_c1,
            rt_c1,
            (
                TargetWriteInput(e2e.checkout, "C_UNPIN_END_FAIL.md", b"U1 fail\n", ManagedFormat.RAW, "r1"),
                TargetWriteInput(e2e.checkout, "unpin_e/DEL.md", b"U1 unpin end\n", ManagedFormat.RAW, "r2"),
            ),
            1,
        )
        unpin_end_jid = svc_c1.get_proposal(unpin_end_pid).active_journal_id
        assert unpin_end_jid is not None
        assert svc_c1.get_journal(unpin_end_jid).files[1].parent_physical_id is None
        monkeypatch.setattr(props_c1, "update_journal", _crash_rolled_back_c1)
        with pytest.raises(BrainError):
            svc_c1.rollback_interrupted_journal(unpin_end_jid)
        monkeypatch.undo()
    finally:
        rt_c1.close()

    rt_c2 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        props_c2 = StoreProposalAdapter(rt_c2.store, e2e.os_)
        auth_c2 = PolicyApplyAuthority(rt_c2.policy)
        rep_ctrl = reconcile_and_classify_journals(
            props_c2,
            auth_c2,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep_ctrl.rolled_back_journals == 6
        assert rep_ctrl.recovery_required_journals == 0
        for pid_ok in (unt_act_pid, unt_end_pid, abs_act_pid, abs_end_pid, unpin_act_pid, unpin_end_pid):
            assert props_c2.get_proposal(pid_ok).status is ProposalStatus.ROLLED_BACK
        assert props_c2.get_journal(unt_act_jid).files[2].untouched is True
        assert props_c2.get_journal(unt_end_jid).files[2].untouched is True
        assert _dacl_snapshot(unt_act_tgt) == newer_unt_act_dacl
        assert _dacl_snapshot(unt_end_tgt) == newer_unt_end_dacl
        assert not (e2e.checkout / "C_ABS_ACT_DEL.md").exists()
        assert not (e2e.checkout / "C_ABS_END_DEL.md").exists()
        assert not (e2e.checkout / "unpin_a").exists()
        assert not (e2e.checkout / "unpin_e").exists()
    finally:
        rt_c2.close()


@_WINDOWS_ONLY
def test_windows_real_fa5571d_upgrade_and_downgrade_base_acl_and_journal_v3(
    trusted_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_root = _repo_root_with_36bf08d9()
    if repo_root is None:
        pytest.skip("git repo with commit history unavailable")
    rev_check = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--verify", "fa5571d"],
        capture_output=True,
        text=True,
        check=False,
    )
    if rev_check.returncode != 0:
        pytest.skip("historical commit fa5571d not reachable in git history")

    archive_tar = trusted_tmp / "fa5571d_src.tar"
    hist_extract = trusted_tmp / "fa5571d_extract"
    hist_extract.mkdir()
    subprocess.run(
        ["git", "-C", str(repo_root), "archive", "--format=tar", "-o", str(archive_tar), "fa5571d", "src"],
        capture_output=True,
        text=True,
        check=True,
    )
    with tarfile.open(archive_tar, "r:") as tf:
        tf.extractall(hist_extract, filter="data")
    hist_src = hist_extract / "src"
    assert (hist_src / "superbrain" / "storage" / "_proposal_codec.py").is_file()

    clock = FakeClock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC))
    os_ = os_adapters(clock=clock)
    priv, signer_enr = _ssh_signer_key(OWNER)
    checkout = trusted_tmp / "checkout_f14"
    home = trusted_tmp / "home_f14"
    checkout.mkdir()
    home.mkdir()
    os_.permissions.secure_directory(checkout)
    os_.permissions.secure_directory(home)

    # Seed genuine (9, 6) base + 6 upgrade roots inside ONE fa5571d -I subprocess.
    up_seed_root = trusted_tmp / "up_96_seed"
    up_roots = {
        "slice_drift": trusted_tmp / "up_slice_drift",
        "slice_untampered": trusted_tmp / "up_slice_untampered",
        "full_raw": trusted_tmp / "up_full_raw",
        "full_json": trusted_tmp / "up_full_json",
        "orig_moved_full": trusted_tmp / "up_orig_moved_full",
        "delete": trusted_tmp / "up_delete",
        "posix": trusted_tmp / "up_posix",
        "orig_moved": trusted_tmp / "up_orig_moved",
        "mark_pub_slice": trusted_tmp / "up_mark_pub_slice",
        "after_move_planned": trusted_tmp / "up_after_move_planned",
    }
    enr_dict = {
        "owner_id": signer_enr.owner_id,
        "channel": signer_enr.channel.value,
        "public_key": signer_enr.public_key,
        "credential_id": signer_enr.credential_id,
    }
    up_cfg = trusted_tmp / "up_seed_cfg.json"
    up_cfg.write_text(
        json.dumps(
            {
                "seed_root": str(up_seed_root),
                "roots": {k: str(v) for k, v in up_roots.items()},
                "checkout": str(checkout),
                "home": str(home),
                "enr": enr_dict,
                "owner": OWNER,
            }
        ),
        encoding="utf-8",
    )

    up_script = "\n".join(
        [
            "import datetime, json, pathlib, shutil, sqlite3, subprocess, sys",
            "hist_src = pathlib.Path(sys.argv[1]).resolve()",
            "sys.path.insert(0, str(hist_src))",
            "import superbrain",
            "assert pathlib.Path(superbrain.__file__).resolve().is_relative_to(hist_src)",
            "from superbrain.adapters.harness_config.json_keys import merge_json_keys",
            "from superbrain.adapters.harness_config.merger import SharedConfigMergerAdapter",
            "from superbrain.adapters.os import os_adapters",
            "from superbrain.application.review_apply import ReviewApplyService, TargetWriteInput",
            "from superbrain.composition.kernel_projections import kernel_store_extensions",
            "from superbrain.core._kernel_approval import (",
            "    RISK_POLICY_VERSION, ApprovalAction, ApprovalChannel,",
            "    ApprovalMessage, RecoveryScope, RiskResource, SignerEnrollment,",
            ")",
            "from superbrain.core.errors import BrainError, ErrorCode",
            "from superbrain.core.proposals import FileJournalPhase, ManagedFormat",
            "from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS",
            "from superbrain.storage.layout import DataRoot",
            "from superbrain.storage.proposals import PolicyApplyAuthority, StoreProposalAdapter",
            "from superbrain.storage.runtime import open_runtime",
            "cfg = json.loads(pathlib.Path(sys.argv[2]).read_text(encoding='utf-8'))",
            "checkout = pathlib.Path(cfg['checkout'])",
            "home = pathlib.Path(cfg['home'])",
            "owner = cfg['owner']",
            "def grant_sid(p, sid):",
            "    subprocess.run(['icacls', str(p), '/grant', f'*{sid}:(R)'], check=True, capture_output=True)",
            "class FixedClock:",
            "    def __init__(self):",
            "        self._dt = datetime.datetime(2026, 11, 29, 12, 0, tzinfo=datetime.timezone.utc)",
            "    def now(self):",
            "        self._dt += datetime.timedelta(seconds=1)",
            "        return self._dt",
            "os_ = os_adapters(clock=FixedClock())",
            "handlers, kinds = kernel_store_extensions()",
            "seed_root = pathlib.Path(cfg['seed_root'])",
            "rt0 = open_runtime(",
            "    seed_root, os_, handlers=handlers, kinds=kinds,",
            "    store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS,",
            ")",
            "try:",
            "    ed = cfg['enr']",
            "    signer = rt0.policy.enroll_first_signer(",
            "        SignerEnrollment(owner_id=ed['owner_id'], channel=ApprovalChannel(ed['channel']),",
            "                         public_key=ed['public_key'], credential_id=ed['credential_id'])",
            "    )",
            "    store_id = rt0.store.store_id",
            "finally:",
            "    rt0.close()",
            "for r in cfg['roots'].values():",
            "    shutil.copytree(seed_root, r)",
            "    os_.permissions.secure_directory(pathlib.Path(r))",
            "def sign(rt, prop, action, scope, tf=None, rd=None):",
            "    iss = rt.policy.issue_nonce(action=action, subject_id=prop.proposal_id, risk_level=prop.risk_level)",
            "    return ApprovalMessage(",
            "        store_id=store_id, owner_id=owner, trust_generation=iss.trust_generation,",
            "        action=action, subject_id=prop.proposal_id, subject_revision=prop.subject_revision,",
            "        resource_digests=prop.resource_digests if rd is None else rd,",
            "        target_files=prop.to_target_files() if tf is None else tf,",
            "        risk_level=iss.risk_level, risk_policy_version=RISK_POLICY_VERSION,",
            "        recovery_scope=scope, nonce=iss.nonce, expires_at=iss.expires_at,",
            "    )",
            "out = {'store_id': store_id, 'signer_id': signer.signer_id, 'cases': {}}",
            "def prep_slice(tag):",
            "    sib = checkout / f'{tag}_SIB.md'",
            "    sl = checkout / f'{tag}_SLICE.json'",
            "    sib.write_bytes(b'U0 sib\\n')",
            "    os_.permissions.secure_file(sib)",
            "    grant_sid(sib, 'S-1-5-32-545')",
            "    u0 = json.dumps({'theme': 'dark', 'mcpServers': {'userMcp': {'command': 'npx'}}}, indent=2) + '\\n'",
            "    sl.write_text(u0, encoding='utf-8', newline='\\n')",
            "    os_.permissions.secure_file(sl)",
            "    grant_sid(sl, 'S-1-5-32-545')",
            "    js = merge_json_keys(",
            "        u0, key_path=('mcpServers', 'super-brain'),",
            "        value={'command': 'brain-mcp'}, expected_slice_digest=None,",
            "    )",
            "    return sib, sl, js",
            "def open_96(r):",
            "    return open_runtime(",
            "        r, os_, handlers=handlers, kinds=kinds,",
            "        store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS,",
            "    )",
            "def make_svc(r, rt):",
            "    props = StoreProposalAdapter(rt.store, os_)",
            "    auth = PolicyApplyAuthority(rt.policy)",
            "    return props, ReviewApplyService(props, auth, os_, data_root=r, home_dir=home,",
            "                                     config_merger=SharedConfigMergerAdapter())",
            "def read_journal_json(rt, jid):",
            "    props = StoreProposalAdapter(rt.store, os_)",
            "    sql = 'SELECT journal_digest FROM p_proposals_journals WHERE journal_id = ?'",
            "    dig = str(props._query(sql, (jid,))[0][0])",
            "    return json.loads(rt.store.cas.read(dig).decode('utf-8'))",
            "def seed_slice_planned(key, tag):",
            "    r = pathlib.Path(cfg['roots'][key])",
            "    sib, sl, js = prep_slice(tag)",
            "    rt = open_96(r)",
            "    try:",
            "        props, svc = make_svc(r, rt)",
            "        t_sib = TargetWriteInput(checkout, f'{tag}_SIB.md', b'U1 sib\\n', ManagedFormat.RAW, 'r1')",
            "        t_sl = TargetWriteInput(checkout, f'{tag}_SLICE.json', js.updated_text.encode('utf-8'),",
            "                                ManagedFormat.JSON, 'mcpServers.super-brain', js.slice_digest)",
            "        prop = svc.create_proposal(owner_id=owner, kind='bootstrap', reason=tag,",
            "                                   resources=(RiskResource('c2'),), targets=(t_sib, t_sl))",
            "        app = sign(rt, prop, ApprovalAction.APPLY, RecoveryScope.CONTINUE_OR_ROLLBACK)",
            "        svc.apply_proposal(prop.proposal_id, approval=app, signer_id=signer.signer_id,",
            "                           channel=ApprovalChannel.SSH_KEY)",
            "        obj = json.loads(sl.read_text(encoding='utf-8'))",
            "        obj['u1Setting'] = 1",
            "        sl.write_text(json.dumps(obj, indent=2) + '\\n', encoding='utf-8', newline='\\n')",
            "        grant_sid(sl, 'S-1-5-11')",
            "        plan = svc.plan_rollback_targets(prop.proposal_id)",
            "        rb = sign(rt, svc.get_proposal(prop.proposal_id), ApprovalAction.ROLLBACK,",
            "                  RecoveryScope.ROLLBACK, plan.target_files, plan.resource_digests)",
            "        orig_u = props.update_proposal_status",
            "        def crash_u(pid, st, *, active_journal_id=None, updated_at):",
            "            orig_u(pid, st, active_journal_id=active_journal_id, updated_at=updated_at)",
            "            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, 'crash planned')",
            "        props.update_proposal_status = crash_u",
            "        try:",
            "            svc.rollback_applied_proposal(prop.proposal_id, approval=rb, signer_id=signer.signer_id,",
            "                                        channel=ApprovalChannel.SSH_KEY, plan=plan)",
            "        except BrainError:",
            "            pass",
            "        props.update_proposal_status = orig_u",
            "        jid = svc.get_proposal(prop.proposal_id).active_journal_id",
            "        blob = read_journal_json(rt, jid)",
            "        assert 'base_acl' not in blob['files'][1]",
            "        out['cases'][key] = {'pid': prop.proposal_id, 'jid': jid, 'sib': str(sib), 'sl': str(sl)}",
            "    finally:",
            "        rt.close()",
            "seed_slice_planned('slice_drift', 'FA_DRIFT')",
            "seed_slice_planned('slice_untampered', 'FA_UNT')",
            "seed_slice_planned('posix', 'FA_POSIX')",
            "r_del = pathlib.Path(cfg['roots']['delete'])",
            "rt = open_96(r_del)",
            "try:",
            "    props, svc = make_svc(r_del, rt)",
            "    t_d = TargetWriteInput(checkout, 'FA_DEL.md', b'U1 del\\n', ManagedFormat.RAW, 'r1')",
            "    prop = svc.create_proposal(owner_id=owner, kind='bootstrap', reason='del',",
            "                               resources=(RiskResource('c2'),), targets=(t_d,))",
            "    app = sign(rt, prop, ApprovalAction.APPLY, RecoveryScope.CONTINUE_OR_ROLLBACK)",
            "    svc.apply_proposal(prop.proposal_id, approval=app, signer_id=signer.signer_id,",
            "                       channel=ApprovalChannel.SSH_KEY)",
            "    plan = svc.plan_rollback_targets(prop.proposal_id)",
            "    rb = sign(rt, svc.get_proposal(prop.proposal_id), ApprovalAction.ROLLBACK,",
            "              RecoveryScope.ROLLBACK, plan.target_files, plan.resource_digests)",
            "    orig_u = props.update_proposal_status",
            "    def crash_u(pid, st, *, active_journal_id=None, updated_at):",
            "        orig_u(pid, st, active_journal_id=active_journal_id, updated_at=updated_at)",
            "        raise BrainError(ErrorCode.DEADLINE_EXCEEDED, 'crash del planned')",
            "    props.update_proposal_status = crash_u",
            "    try:",
            "        svc.rollback_applied_proposal(prop.proposal_id, approval=rb, signer_id=signer.signer_id,",
            "                                    channel=ApprovalChannel.SSH_KEY, plan=plan)",
            "    except BrainError:",
            "        pass",
            "    props.update_proposal_status = orig_u",
            "    jid = svc.get_proposal(prop.proposal_id).active_journal_id",
            "    blob = read_journal_json(rt, jid)",
            "    assert 'base_acl' not in blob['files'][0]",
            "    out['cases']['delete'] = {'pid': prop.proposal_id, 'jid': jid, 'tgt': str(checkout / 'FA_DEL.md')}",
            "finally:",
            "    rt.close()",
            "r_om = pathlib.Path(cfg['roots']['orig_moved'])",
            "_, sl_om, js_om = prep_slice('FA_OM')",
            "rt = open_96(r_om)",
            "try:",
            "    props, svc = make_svc(r_om, rt)",
            "    t_om = TargetWriteInput(checkout, 'FA_OM_SLICE.json', js_om.updated_text.encode('utf-8'),",
            "                            ManagedFormat.JSON, 'mcpServers.super-brain', js_om.slice_digest)",
            "    prop = svc.create_proposal(owner_id=owner, kind='bootstrap', reason='om',",
            "                               resources=(RiskResource('c2'),), targets=(t_om,))",
            "    app = sign(rt, prop, ApprovalAction.APPLY, RecoveryScope.CONTINUE_OR_ROLLBACK)",
            "    svc.apply_proposal(prop.proposal_id, approval=app, signer_id=signer.signer_id,",
            "                       channel=ApprovalChannel.SSH_KEY)",
            "    obj = json.loads(sl_om.read_text(encoding='utf-8'))",
            "    obj['u1Setting'] = 1",
            "    sl_om.write_text(json.dumps(obj, indent=2) + '\\n', encoding='utf-8', newline='\\n')",
            "    grant_sid(sl_om, 'S-1-5-11')",
            "    plan = svc.plan_rollback_targets(prop.proposal_id)",
            "    rb = sign(rt, svc.get_proposal(prop.proposal_id), ApprovalAction.ROLLBACK,",
            "              RecoveryScope.ROLLBACK, plan.target_files, plan.resource_digests)",
            "    real_pub_nr = os_.publisher.publish_no_replace",
            "    def crash_pub(st, fin):",
            "        raise BrainError(ErrorCode.DEADLINE_EXCEEDED, 'crash after ORIGINAL_MOVED')",
            "    os_.publisher.publish_no_replace = crash_pub",
            "    try:",
            "        svc.rollback_applied_proposal(prop.proposal_id, approval=rb, signer_id=signer.signer_id,",
            "                                    channel=ApprovalChannel.SSH_KEY, plan=plan)",
            "    except BrainError:",
            "        pass",
            "    os_.publisher.publish_no_replace = real_pub_nr",
            "    jid = svc.get_proposal(prop.proposal_id).active_journal_id",
            "    j_om = svc.get_journal(jid)",
            "    assert j_om.files[0].phase is FileJournalPhase.ORIGINAL_MOVED",
            "    blob = read_journal_json(rt, jid)",
            "    assert 'base_acl' not in blob['files'][0]",
            "    out['cases']['orig_moved'] = {'pid': prop.proposal_id, 'jid': jid, 'sl': str(sl_om),",
            "                                  'expected_acl': plan.targets[0].replacement_acl}",
            "finally:",
            "    rt.close()",
            "r_am = pathlib.Path(cfg['roots']['after_move_planned'])",
            "_, sl_am, js_am = prep_slice('FA_AM')",
            "rt = open_96(r_am)",
            "try:",
            "    props, svc = make_svc(r_am, rt)",
            "    t_am = TargetWriteInput(checkout, 'FA_AM_SLICE.json', js_am.updated_text.encode('utf-8'),",
            "                            ManagedFormat.JSON, 'mcpServers.super-brain', js_am.slice_digest)",
            "    prop = svc.create_proposal(owner_id=owner, kind='bootstrap', reason='am',",
            "                               resources=(RiskResource('c2'),), targets=(t_am,))",
            "    app = sign(rt, prop, ApprovalAction.APPLY, RecoveryScope.CONTINUE_OR_ROLLBACK)",
            "    svc.apply_proposal(prop.proposal_id, approval=app, signer_id=signer.signer_id,",
            "                       channel=ApprovalChannel.SSH_KEY)",
            "    obj = json.loads(sl_am.read_text(encoding='utf-8'))",
            "    obj['u1Setting'] = 1",
            "    sl_am.write_text(json.dumps(obj, indent=2) + '\\n', encoding='utf-8', newline='\\n')",
            "    grant_sid(sl_am, 'S-1-5-11')",
            "    plan = svc.plan_rollback_targets(prop.proposal_id)",
            "    rb = sign(rt, svc.get_proposal(prop.proposal_id), ApprovalAction.ROLLBACK,",
            "              RecoveryScope.ROLLBACK, plan.target_files, plan.resource_digests)",
            "    import superbrain.application._review_apply_rollback as rb_mod",
            "    orig_cp = rb_mod.crashpoint",
            "    def hit_after_move(name):",
            "        if name == 'rollback.after_move_replacement':",
            "            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, 'crash after_move_replacement')",
            "        orig_cp(name)",
            "    rb_mod.crashpoint = hit_after_move",
            "    try:",
            "        svc.rollback_applied_proposal(",
            "            prop.proposal_id, approval=rb, signer_id=signer.signer_id,",
            "            channel=ApprovalChannel.SSH_KEY, plan=plan,",
            "        )",
            "    except BrainError:",
            "        pass",
            "    finally:",
            "        rb_mod.crashpoint = orig_cp",
            "    jid = svc.get_proposal(prop.proposal_id).active_journal_id",
            "    assert svc.get_journal(jid).files[0].phase is FileJournalPhase.PLANNED",
            "    am_acl = plan.targets[0].base_acl",
            "    out['cases']['after_move_planned'] = {",
            "        'pid': prop.proposal_id, 'jid': jid, 'sl': str(sl_am), 'expected_acl': am_acl,",
            "    }",
            "finally:",
            "    rt.close()",
            "r_mp = pathlib.Path(cfg['roots']['mark_pub_slice'])",
            "_, sl_mp, js_mp = prep_slice('FA_MP')",
            "rt = open_96(r_mp)",
            "try:",
            "    props, svc = make_svc(r_mp, rt)",
            "    t_mp = TargetWriteInput(checkout, 'FA_MP_SLICE.json', js_mp.updated_text.encode('utf-8'),",
            "                            ManagedFormat.JSON, 'mcpServers.super-brain', js_mp.slice_digest)",
            "    prop = svc.create_proposal(owner_id=owner, kind='bootstrap', reason='mp',",
            "                               resources=(RiskResource('c2'),), targets=(t_mp,))",
            "    app = sign(rt, prop, ApprovalAction.APPLY, RecoveryScope.CONTINUE_OR_ROLLBACK)",
            "    svc.apply_proposal(prop.proposal_id, approval=app, signer_id=signer.signer_id,",
            "                       channel=ApprovalChannel.SSH_KEY)",
            "    obj = json.loads(sl_mp.read_text(encoding='utf-8'))",
            "    obj['u1Setting'] = 1",
            "    sl_mp.write_text(json.dumps(obj, indent=2) + '\\n', encoding='utf-8', newline='\\n')",
            "    grant_sid(sl_mp, 'S-1-5-11')",
            "    plan = svc.plan_rollback_targets(prop.proposal_id)",
            "    rb = sign(rt, svc.get_proposal(prop.proposal_id), ApprovalAction.ROLLBACK,",
            "              RecoveryScope.ROLLBACK, plan.target_files, plan.resource_digests)",
            "    orig_u_mp = props.update_journal",
            "    def crash_mp(j, fn=orig_u_mp):",
            "        if j.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED:",
            "            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, 'crash before REPLACEMENT_PUBLISHED')",
            "        return fn(j)",
            "    props.update_journal = crash_mp",
            "    try:",
            "        svc.rollback_applied_proposal(prop.proposal_id, approval=rb, signer_id=signer.signer_id,",
            "                                    channel=ApprovalChannel.SSH_KEY, plan=plan)",
            "    except BrainError:",
            "        pass",
            "    props.update_journal = orig_u_mp",
            "    jid = svc.get_proposal(prop.proposal_id).active_journal_id",
            "    assert svc.get_journal(jid).files[0].phase is FileJournalPhase.ORIGINAL_MOVED",
            "    out['cases']['mark_pub_slice'] = {'pid': prop.proposal_id, 'jid': jid, 'sl': str(sl_mp)}",
            "finally:",
            "    rt.close()",
            "r_omf = pathlib.Path(cfg['roots']['orig_moved_full'])",
            "rt = open_96(r_omf)",
            "try:",
            "    props, svc = make_svc(r_omf, rt)",
            "    fp_omf = checkout / 'FA_OMF.md'",
            "    fp_omf.write_bytes(b'U0 omf\\n')",
            "    os_.permissions.secure_file(fp_omf)",
            "    grant_sid(fp_omf, 'S-1-5-32-545')",
            "    exp_omf_acl = os_.permissions.file_acl(fp_omf)",
            "    t_omf = TargetWriteInput(checkout, 'FA_OMF.md', b'U1 omf\\n', ManagedFormat.RAW, 'r1')",
            "    prop = svc.create_proposal(owner_id=owner, kind='bootstrap', reason='omf',",
            "                               resources=(RiskResource('c2'),), targets=(t_omf,))",
            "    app = sign(rt, prop, ApprovalAction.APPLY, RecoveryScope.CONTINUE_OR_ROLLBACK)",
            "    svc.apply_proposal(prop.proposal_id, approval=app, signer_id=signer.signer_id,",
            "                       channel=ApprovalChannel.SSH_KEY)",
            "    plan = svc.plan_rollback_targets(prop.proposal_id)",
            "    rb = sign(rt, svc.get_proposal(prop.proposal_id), ApprovalAction.ROLLBACK,",
            "              RecoveryScope.ROLLBACK, plan.target_files, plan.resource_digests)",
            "    real_nr = os_.publisher.publish_no_replace",
            "    def crash_nr(st, fin, fn=real_nr):",
            "        raise BrainError(ErrorCode.DEADLINE_EXCEEDED, 'crash omf after ORIGINAL_MOVED')",
            "    os_.publisher.publish_no_replace = crash_nr",
            "    try:",
            "        svc.rollback_applied_proposal(prop.proposal_id, approval=rb, signer_id=signer.signer_id,",
            "                                    channel=ApprovalChannel.SSH_KEY, plan=plan)",
            "    except BrainError:",
            "        pass",
            "    os_.publisher.publish_no_replace = real_nr",
            "    jid = svc.get_proposal(prop.proposal_id).active_journal_id",
            "    assert svc.get_journal(jid).files[0].phase is FileJournalPhase.ORIGINAL_MOVED",
            "    out['cases']['orig_moved_full'] = {",
            "        'pid': prop.proposal_id, 'jid': jid, 'tgt': str(fp_omf), 'expected_acl': exp_omf_acl,",
            "    }",
            "finally:",
            "    rt.close()",
            "def seed_full_planned(key, tag, as_json):",
            "    r = pathlib.Path(cfg['roots'][key])",
            "    rt = open_96(r)",
            "    try:",
            "        props, svc = make_svc(r, rt)",
            "        if as_json:",
            "            fp = checkout / f'{tag}_FULL.json'",
            "            u0_obj = {'theme': 'dark', 'mcpServers': {'userMcp': {'command': 'npx'}}}",
            "            u0 = json.dumps(u0_obj, indent=2) + '\\n'",
            "            fp.write_text(u0, encoding='utf-8', newline='\\n')",
            "            os_.permissions.secure_file(fp)",
            "            grant_sid(fp, 'S-1-5-32-545')",
            "            js_f = merge_json_keys(u0, key_path=('mcpServers', 'super-brain'),",
            "                                   value={'command': 'brain-mcp'}, expected_slice_digest=None)",
            "            t_f = TargetWriteInput(checkout, f'{tag}_FULL.json', js_f.updated_text.encode('utf-8'),",
            "                                   ManagedFormat.JSON, 'mcpServers.super-brain', js_f.slice_digest)",
            "        else:",
            "            fp = checkout / f'{tag}_FULL.md'",
            "            fp.write_bytes(b'U0 full raw\\n')",
            "            os_.permissions.secure_file(fp)",
            "            grant_sid(fp, 'S-1-5-32-545')",
            "            t_f = TargetWriteInput(",
            "                checkout, f'{tag}_FULL.md', b'U1 full raw\\n', ManagedFormat.RAW, 'r1'",
            "            )",
            "        prop = svc.create_proposal(owner_id=owner, kind='bootstrap', reason=tag,",
            "                                   resources=(RiskResource('c2'),), targets=(t_f,))",
            "        app = sign(rt, prop, ApprovalAction.APPLY, RecoveryScope.CONTINUE_OR_ROLLBACK)",
            "        svc.apply_proposal(prop.proposal_id, approval=app, signer_id=signer.signer_id,",
            "                           channel=ApprovalChannel.SSH_KEY)",
            "        grant_sid(fp, 'S-1-5-11') if as_json else None",
            "        plan = svc.plan_rollback_targets(prop.proposal_id)",
            "        rb = sign(rt, svc.get_proposal(prop.proposal_id), ApprovalAction.ROLLBACK,",
            "                  RecoveryScope.ROLLBACK, plan.target_files, plan.resource_digests)",
            "        orig_u = props.update_proposal_status",
            "        def crash_u(pid, st, *, active_journal_id=None, updated_at):",
            "            orig_u(pid, st, active_journal_id=active_journal_id, updated_at=updated_at)",
            "            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, 'crash full planned')",
            "        props.update_proposal_status = crash_u",
            "        try:",
            "            svc.rollback_applied_proposal(prop.proposal_id, approval=rb, signer_id=signer.signer_id,",
            "                                        channel=ApprovalChannel.SSH_KEY, plan=plan)",
            "        except BrainError:",
            "            pass",
            "        props.update_proposal_status = orig_u",
            "        jid = svc.get_proposal(prop.proposal_id).active_journal_id",
            "        blob = read_journal_json(rt, jid)",
            "        assert 'base_acl' not in blob['files'][0]",
            "        out['cases'][key] = {'pid': prop.proposal_id, 'jid': jid, 'tgt': str(fp)}",
            "    finally:",
            "        rt.close()",
            "seed_full_planned('full_raw', 'FA_FRAW', False)",
            "seed_full_planned('full_json', 'FA_FJS', True)",
            "print(json.dumps(out))",
        ]
    )
    proc_up = subprocess.run(
        [sys.executable, "-I", "-c", up_script, str(hist_src), str(up_cfg)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_up.returncode == 0, f"stderr={proc_up.stderr!r} stdout={proc_up.stdout!r}"
    up_info = json.loads(proc_up.stdout.strip().splitlines()[-1])
    store_id = str(up_info["store_id"])
    signer_id = str(up_info["signer_id"])

    # Mutate live DACL ONLY on slice_drift; leave slice_untampered untouched.
    sl_drift_path = Path(up_info["cases"]["slice_drift"]["sl"])
    os_.permissions.secure_file(sl_drift_path)
    grant(sl_drift_path, _USERS_SID, _FILE_GENERIC_READ)
    drifted_dacl = _dacl_snapshot(sl_drift_path)
    sl_drift_bytes = sl_drift_path.read_bytes()

    sl_unt_path = Path(up_info["cases"]["slice_untampered"]["sl"])
    unt_dacl_before = _dacl_snapshot(sl_unt_path)
    sl_unt_bytes = sl_unt_path.read_bytes()

    # Upgrade all (9, 6) roots to latest (HEAD (10, 7); on 0a7e2f9 stays (9, 6) to trigger RED on behavior oracle).
    for key, rpath in up_roots.items():
        dr_k = DataRoot.at(rpath)
        assert read_schema_info(dr_k.store_db) == SchemaInfo(9, 9, store_id)
        assert read_schema_info(dr_k.policy_db) == SchemaInfo(6, 6, store_id)
        with acquire_writer_unbumped(dr_k, os_) as lease:
            if KERNEL_POLICY_MIGRATIONS[-1].to_version > 6:
                migrate_database(
                    dr_k, lease, os_, target="policy", migrations=KERNEL_POLICY_MIGRATIONS, now=clock.now()
                )
            if KERNEL_STORE_MIGRATIONS[-1].to_version > 9:
                migrate_database(
                    dr_k, lease, os_, target="store", migrations=KERNEL_STORE_MIGRATIONS, now=clock.now()
                )

        rt_k = reopen_kernel_job_runtime(rpath, store_id, os_)
        try:
            props_k = StoreProposalAdapter(rt_k.store, os_)
            auth_k = PolicyApplyAuthority(rt_k.policy)
            if key == "posix":
                monkeypatch.setattr(os_.permissions, "file_acl", lambda _p: None)
                monkeypatch.setattr(os_.permissions, "restore_file_acl", lambda _p, _a: None)
            rep_k = reconcile_and_classify_journals(
                props_k, auth_k, os_, data_root=rpath, home_dir=home, config_merger=SharedConfigMergerAdapter()
            )
            monkeypatch.undo()
            pid_k = up_info["cases"][key]["pid"]
            if key in (
                "slice_drift",
                "slice_untampered",
                "after_move_planned",
                "orig_moved",
                "mark_pub_slice",
            ):
                assert rep_k.rolled_back_journals == 0, key
                assert rep_k.recovery_required_journals == 1, key
                assert props_k.get_proposal(pid_k).status is ProposalStatus.RECOVERY_REQUIRED
            else:
                assert rep_k.rolled_back_journals == 1, key
                assert rep_k.recovery_required_journals == 0, key
                assert props_k.get_proposal(pid_k).status is ProposalStatus.ROLLED_BACK
        finally:
            rt_k.close()
        assert read_schema_info(dr_k.store_db) == SchemaInfo(13, 13, store_id)
        assert read_schema_info(dr_k.policy_db) == SchemaInfo(10, 10, store_id)

    assert sl_drift_path.read_bytes() == sl_drift_bytes
    assert _dacl_snapshot(sl_drift_path) == drifted_dacl
    assert Path(up_info["cases"]["slice_drift"]["sib"]).read_bytes() == b"U1 sib\n"
    assert sl_unt_path.read_bytes() == sl_unt_bytes
    assert _dacl_snapshot(sl_unt_path) == unt_dacl_before
    assert Path(up_info["cases"]["slice_untampered"]["sib"]).read_bytes() == b"U1 sib\n"
    assert not Path(up_info["cases"]["delete"]["tgt"]).exists()
    om_sl = Path(up_info["cases"]["orig_moved"]["sl"])
    assert not om_sl.exists()
    omf_p = Path(up_info["cases"]["orig_moved_full"]["tgt"])
    assert omf_p.read_bytes() == b"U0 omf\n"
    assert os_.permissions.file_acl(omf_p) == up_info["cases"]["orig_moved_full"]["expected_acl"]
    am_sl = Path(up_info["cases"]["after_move_planned"]["sl"])
    assert am_sl.exists()
    assert os_.permissions.file_acl(am_sl) == up_info["cases"]["after_move_planned"]["expected_acl"]
    fraw_p = Path(up_info["cases"]["full_raw"]["tgt"])
    assert fraw_p.read_bytes() == b"U0 full raw\n"
    fjs_p = Path(up_info["cases"]["full_json"]["tgt"])
    assert "super-brain" not in json.loads(fjs_p.read_text(encoding="utf-8"))["mcpServers"]

    # Upgrade real v2 interrupted RESTORED journals from 0a7e2f9 (noop_untouched & restore_bak, active & ended).
    rev_0a7 = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--verify", "0a7e2f9"],
        capture_output=True,
        text=True,
        check=False,
    )
    if rev_0a7.returncode == 0:
        tar_0a7 = trusted_tmp / "0a7_src.tar"
        ext_0a7 = trusted_tmp / "0a7_ext"
        ext_0a7.mkdir()
        subprocess.run(
            ["git", "-C", str(repo_root), "archive", "--format=tar", "-o", str(tar_0a7), "0a7e2f9", "src"],
            capture_output=True,
            text=True,
            check=True,
        )
        with tarfile.open(tar_0a7, "r:") as tf0:
            tf0.extractall(ext_0a7, filter="data")
        src_0a7 = ext_0a7 / "src"
        roots_0a7 = {
            "noop_active": trusted_tmp / "v2_noop_act",
            "noop_ended": trusted_tmp / "v2_noop_end",
            "bak_active": trusted_tmp / "v2_bak_act",
            "bak_ended": trusted_tmp / "v2_bak_end",
        }
        for r0 in roots_0a7.values():
            shutil.copytree(up_seed_root, r0)
            os_.permissions.secure_directory(r0)
        cfg_0a7 = trusted_tmp / "v2_0a7_cfg.json"
        cfg_0a7.write_text(
            json.dumps(
                {
                    "roots": {k: str(v) for k, v in roots_0a7.items()},
                    "checkout": str(checkout),
                    "home": str(home),
                    "owner": OWNER,
                    "store_id": store_id,
                    "signer_id": signer_id,
                }
            ),
            encoding="utf-8",
        )
        script_0a7 = "\n".join(
            [
                "import datetime, json, pathlib, subprocess, sys",
                "sys.path.insert(0, str(pathlib.Path(sys.argv[1]).resolve()))",
                "from superbrain.adapters.harness_config.merger import SharedConfigMergerAdapter",
                "from superbrain.adapters.os import os_adapters",
                "from superbrain.application.review_apply import ReviewApplyService, TargetWriteInput",
                "from superbrain.composition.kernel_projections import kernel_store_extensions",
                "from superbrain.core._kernel_approval import (",
                "    RISK_POLICY_VERSION, ApprovalAction, ApprovalChannel, ApprovalMessage,",
                "    RecoveryScope, RiskResource,",
                ")",
                "from superbrain.core.errors import BrainError, ErrorCode",
                "from superbrain.core.proposals import FileJournalPhase, ManagedFormat",
                "from superbrain.storage.proposals import PolicyApplyAuthority, StoreProposalAdapter",
                "from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS",
                "from superbrain.storage.runtime import open_runtime",
                "cfg = json.loads(pathlib.Path(sys.argv[2]).read_text(encoding='utf-8'))",
                "checkout = pathlib.Path(cfg['checkout'])",
                "home = pathlib.Path(cfg['home'])",
                "owner = cfg['owner']",
                "store_id = cfg['store_id']",
                "signer_id = cfg['signer_id']",
                "def grant_sid(p, sid):",
                "    subprocess.run(['icacls', str(p), '/grant', f'*{sid}:(R)'], check=True, capture_output=True)",
                "class FixedClock:",
                "    def __init__(self):",
                "        self._dt = datetime.datetime(2026, 11, 29, 13, 0, tzinfo=datetime.timezone.utc)",
                "    def now(self):",
                "        self._dt += datetime.timedelta(seconds=1)",
                "        return self._dt",
                "os_ = os_adapters(clock=FixedClock())",
                "handlers, kinds = kernel_store_extensions()",
                "out = {}",
                "def sign(rt, prop, action, scope):",
                "    iss = rt.policy.issue_nonce(",
                "        action=action, subject_id=prop.proposal_id, risk_level=prop.risk_level",
                "    )",
                "    return ApprovalMessage(",
                "        store_id=store_id, owner_id=owner, trust_generation=iss.trust_generation,",
                "        action=action, subject_id=prop.proposal_id, subject_revision=prop.subject_revision,",
                "        resource_digests=prop.resource_digests, target_files=prop.to_target_files(),",
                "        risk_level=iss.risk_level, risk_policy_version=RISK_POLICY_VERSION,",
                "        recovery_scope=scope, nonce=iss.nonce, expires_at=iss.expires_at,",
                "    )",
                "for key, root_str in cfg['roots'].items():",
                "    r = pathlib.Path(root_str)",
                "    rt = open_runtime(",
                "        r, os_, handlers=handlers, kinds=kinds,",
                "        store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS,",
                "    )",
                "    try:",
                "        props = StoreProposalAdapter(rt.store, os_)",
                "        auth = PolicyApplyAuthority(rt.policy)",
                "        svc = ReviewApplyService(props, auth, os_, data_root=r, home_dir=home,",
                "                                 config_merger=SharedConfigMergerAdapter())",
                "        t0 = checkout / f'V2_{key}_0.md'",
                "        t0.write_bytes(b'U0 v2 file\\n')",
                "        os_.permissions.secure_file(t0)",
                "        grant_sid(t0, 'S-1-5-32-545')",
                "        t1 = checkout / f'V2_{key}_1.md'",
                "        t1.write_bytes(b'U0 v2 sib\\n')",
                "        os_.permissions.secure_file(t1)",
                "        grant_sid(t1, 'S-1-5-32-545')",
                "        targets = (",
                "            TargetWriteInput(checkout, f'V2_{key}_0.md', b'U1 v2 0\\n', ManagedFormat.RAW, 'r1'),",
                "            TargetWriteInput(checkout, f'V2_{key}_1.md', b'U1 v2 1\\n', ManagedFormat.RAW, 'r2'),",
                "        )",
                "        prop = svc.create_proposal(owner_id=owner, kind='bootstrap', reason=key,",
                "                                   resources=(RiskResource('c2'),), targets=targets)",
                "        real_pub = os_.publisher.publish_no_replace",
                "        calls = [0]",
                "        fail_idx = 1 if 'noop' in key else 2",
                "        def fail_pub(st, fin, fn=real_pub, fi=fail_idx):",
                "            calls[0] += 1",
                "            if calls[0] == fi:",
                "                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, 'interrupt')",
                "            fn(st, fin)",
                "        os_.publisher.publish_no_replace = fail_pub",
                "        try:",
                "            svc.apply_proposal(prop.proposal_id, approval=sign(rt, prop, ApprovalAction.APPLY,",
                "                               RecoveryScope.CONTINUE_OR_ROLLBACK),",
                "                               signer_id=signer_id, channel=ApprovalChannel.SSH_KEY)",
                "        except BrainError:",
                "            pass",
                "        os_.publisher.publish_no_replace = real_pub",
                "        jid = svc.get_proposal(prop.proposal_id).active_journal_id",
                "        if 'active' in key:",
                "            orig_u = props.update_journal",
                "            def crash_after_1(j, fn=orig_u):",
                "                saved = fn(j)",
                "                if saved.files[1].phase is FileJournalPhase.RESTORED:",
                "                    raise BrainError(ErrorCode.DEADLINE_EXCEEDED, 'crash idx1 restored')",
                "                return saved",
                "            props.update_journal = crash_after_1",
                "            try:",
                "                svc.rollback_interrupted_journal(jid)",
                "            except BrainError:",
                "                pass",
                "            props.update_journal = orig_u",
                "        else:",
                "            import superbrain.application._review_apply_rollback_int as rbi_mod",
                "            orig_cp = rbi_mod.crashpoint",
                "            def crash_last(name, fn=orig_cp):",
                "                if name == 'rollback.after_restore_last_original':",
                "                    raise BrainError(ErrorCode.DEADLINE_EXCEEDED, 'crash ended')",
                "                fn(name)",
                "            rbi_mod.crashpoint = crash_last",
                "            try:",
                "                svc.rollback_interrupted_journal(jid)",
                "            except BrainError:",
                "                pass",
                "            rbi_mod.crashpoint = orig_cp",
                "        grant_sid(t1, 'S-1-5-11')",
                "        q = 'SELECT journal_digest FROM p_proposals_journals WHERE journal_id = ?'",
                "        d_dig = str(props._query(q, (jid,))[0][0])",
                "        blob = json.loads(rt.store.cas.read(d_dig).decode('utf-8'))",
                "        assert 'base_acl' not in blob['files'][1] and 'untouched' not in blob['files'][1]",
                "        out[key] = {'pid': prop.proposal_id, 't1': str(t1), 'exp_bak_none': ('noop' in key)}",
                "    finally:",
                "        rt.close()",
                "print(json.dumps(out))",
            ]
        )
        proc_0a7 = subprocess.run(
            [sys.executable, "-I", "-c", script_0a7, str(src_0a7), str(cfg_0a7)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_0a7.returncode == 0, f"stderr={proc_0a7.stderr!r} stdout={proc_0a7.stdout!r}"
        info_0a7 = json.loads(proc_0a7.stdout.strip().splitlines()[-1])
        for k0, r0 in roots_0a7.items():
            dr_0 = DataRoot.at(r0)
            with acquire_writer_unbumped(dr_0, os_) as l0:
                if KERNEL_POLICY_MIGRATIONS[-1].to_version > 6:
                    migrate_database(
                        dr_0, l0, os_, target="policy", migrations=KERNEL_POLICY_MIGRATIONS, now=clock.now()
                    )
                if KERNEL_STORE_MIGRATIONS[-1].to_version > 9:
                    migrate_database(
                        dr_0, l0, os_, target="store", migrations=KERNEL_STORE_MIGRATIONS, now=clock.now()
                    )
            rt_0 = reopen_kernel_job_runtime(r0, store_id, os_)
            try:
                props_0 = StoreProposalAdapter(rt_0.store, os_)
                auth_0 = PolicyApplyAuthority(rt_0.policy)
                rep_0 = reconcile_and_classify_journals(
                    props_0, auth_0, os_, data_root=r0, home_dir=home, config_merger=SharedConfigMergerAdapter()
                )
                pid_0 = info_0a7[k0]["pid"]
                # R22-02: noop_ended settled entry 0 without hold_required or rb-hold-0 (indistinguishable from
                # published-then-moved), so conservative v11/v8 recovery marks it RECOVERY_REQUIRED; noop_active left
                # entry 0 in ORIGINAL_MOVED while entry 1 was untouched and still settles ROLLED_BACK.
                if k0 == "noop_active":
                    assert rep_0.rolled_back_journals == 1, k0
                    assert props_0.get_proposal(pid_0).status is ProposalStatus.ROLLED_BACK, k0
                else:
                    assert rep_0.recovery_required_journals == 1, k0
                    assert props_0.get_proposal(pid_0).status is ProposalStatus.RECOVERY_REQUIRED, k0
            finally:
                rt_0.close()

    # Compare explicit "base_acl": null vs missing "base_acl" on HEAD (10, 7) (full revert, slice, delete, POSIX).
    for head_tag, pop_base_acl, use_posix, exp_ok, tgt_kind in (
        ("head_full_null", False, False, True, "full"),
        ("head_full_missing", True, False, True, "full"),
        ("head_slice_missing", True, False, False, "slice"),
        ("head_del_null", False, False, True, "delete"),
        ("head_posix_null", False, True, True, "full"),
        ("head_slice_posix_null", False, True, True, "slice"),
    ):
        h_root = trusted_tmp / head_tag
        rt_h = open_kernel_job_runtime(h_root, os_, role=f"f14-{head_tag}")
        h_tgt = checkout / (f"{head_tag}.json" if tgt_kind == "slice" else f"{head_tag}.md")
        orig_dacl_h: tuple[str, bool, list[tuple[int, int, int, str]]] | None = None
        try:
            signer_h = rt_h.policy.enroll_first_signer(signer_enr)
            props_h = StoreProposalAdapter(rt_h.store, os_)
            auth_h = PolicyApplyAuthority(rt_h.policy)
            svc_h = ReviewApplyService(
                props_h, auth_h, os_, data_root=h_root, home_dir=home, config_merger=SharedConfigMergerAdapter()
            )
            if tgt_kind == "full":
                h_tgt.write_bytes(b"U0 head\n")
                os_.permissions.secure_file(h_tgt)
                grant(h_tgt, _USERS_SID, _FILE_GENERIC_READ)
                orig_dacl_h = _dacl_snapshot(h_tgt)
                target_h = TargetWriteInput(checkout, h_tgt.name, b"U1 head\n", ManagedFormat.RAW, "r1")
            elif tgt_kind == "slice":
                u0_h = json.dumps({"theme": "dark", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
                h_tgt.write_text(u0_h, encoding="utf-8", newline="\n")
                os_.permissions.secure_file(h_tgt)
                grant(h_tgt, _USERS_SID, _FILE_GENERIC_READ)
                js_h = merge_json_keys(
                    u0_h,
                    key_path=("mcpServers", "super-brain"),
                    value={"command": "brain-mcp"},
                    expected_slice_digest=None,
                )
                target_h = TargetWriteInput(
                    checkout,
                    h_tgt.name,
                    js_h.updated_text.encode("utf-8"),
                    ManagedFormat.JSON,
                    "mcpServers.super-brain",
                    js_h.slice_digest,
                )
            else:
                target_h = TargetWriteInput(checkout, h_tgt.name, b"U1 head\n", ManagedFormat.RAW, "r1")
            prop_h = svc_h.create_proposal(
                owner_id=OWNER,
                kind="bootstrap",
                reason=head_tag,
                resources=(RiskResource("c2"),),
                targets=(target_h,),
            )
            svc_h.apply_proposal(
                prop_h.proposal_id,
                approval=_sign_proposal_msg(
                    rt_h,
                    rt_h.store.store_id,
                    prop_h,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=signer_h.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
            if tgt_kind == "slice":
                obj_h = json.loads(h_tgt.read_text(encoding="utf-8"))
                obj_h["u1Keep"] = True
                h_tgt.write_text(json.dumps(obj_h, indent=2) + "\n", encoding="utf-8", newline="\n")
            if use_posix:
                monkeypatch.setattr(os_.permissions, "file_acl", lambda _p: None)
                monkeypatch.setattr(os_.permissions, "restore_file_acl", lambda _p, _a: None)
            plan_h = svc_h.plan_rollback_targets(prop_h.proposal_id)
            rb_h = _sign_proposal_msg(
                rt_h,
                rt_h.store.store_id,
                svc_h.get_proposal(prop_h.proposal_id),
                action=ApprovalAction.ROLLBACK,
                recovery_scope=RecoveryScope.ROLLBACK,
                target_files=plan_h.target_files,
                resource_digests=plan_h.resource_digests,
            )
            orig_st_h = props_h.update_proposal_status

            def _crash_h(
                proposal_id: str,
                status: ProposalStatus,
                *,
                active_journal_id: str | None = None,
                updated_at: str,
                orig_fn: Any = orig_st_h,
            ) -> Any:
                orig_fn(proposal_id, status, active_journal_id=active_journal_id, updated_at=updated_at)
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash head planned")

            monkeypatch.setattr(props_h, "update_proposal_status", _crash_h)
            with pytest.raises(BrainError):
                svc_h.rollback_applied_proposal(
                    prop_h.proposal_id,
                    approval=rb_h,
                    signer_id=signer_h.signer_id,
                    channel=ApprovalChannel.SSH_KEY,
                    plan=plan_h,
                )
            monkeypatch.undo()
            jid_h = svc_h.get_proposal(prop_h.proposal_id).active_journal_id
            assert jid_h is not None
            raw_j_h = json.loads(encode_journal(svc_h.get_journal(jid_h)).decode("utf-8"))
            assert "base_acl" in raw_j_h["files"][0]
            if tgt_kind != "slice" or use_posix:
                assert raw_j_h["files"][0]["base_acl"] is None
            if pop_base_acl:
                raw_j_h["files"][0].pop("base_acl")
                dec = decode_journal(json.dumps(raw_j_h).encode("utf-8"))
                assert dec.files[0].legacy_missing_base_acl is True
                props_h.update_journal(dec)
            else:
                assert svc_h.get_journal(jid_h).files[0].legacy_missing_base_acl is False
        finally:
            sid_h = rt_h.store.store_id
            rt_h.close()

        rt_h2 = reopen_kernel_job_runtime(h_root, sid_h, os_)
        try:
            props_h2 = StoreProposalAdapter(rt_h2.store, os_)
            auth_h2 = PolicyApplyAuthority(rt_h2.policy)
            if use_posix:
                monkeypatch.setattr(os_.permissions, "file_acl", lambda _p: None)
                monkeypatch.setattr(os_.permissions, "restore_file_acl", lambda _p, _a: None)
            rep_h2 = reconcile_and_classify_journals(
                props_h2, auth_h2, os_, data_root=h_root, home_dir=home, config_merger=SharedConfigMergerAdapter()
            )
            monkeypatch.undo()
            if exp_ok:
                assert rep_h2.rolled_back_journals == 1, head_tag
                assert props_h2.get_proposal(prop_h.proposal_id).status is ProposalStatus.ROLLED_BACK
                if tgt_kind == "full" and not use_posix:
                    assert _dacl_snapshot(h_tgt) == orig_dacl_h
                elif tgt_kind == "delete":
                    assert not h_tgt.exists()
            else:
                assert rep_h2.recovery_required_journals == 1, head_tag
                assert props_h2.get_proposal(prop_h.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
        finally:
            rt_h2.close()

    # --- Downgrade (HEAD (10, 7) -> fa5571d (9, 6)) including mixed (9, 7), (10, 6), and (9, 6) w/ journal v3 ---
    dg_10_7 = trusted_tmp / "dg_10_7"
    dg_9_7 = trusted_tmp / "dg_9_7"
    dg_10_6 = trusted_tmp / "dg_10_6"
    dg_96_jv3 = trusted_tmp / "dg_96_jv3"
    dg_96_clean = trusted_tmp / "dg_96_clean"
    for dst_dg in (dg_10_7, dg_9_7, dg_10_6, dg_96_jv3, dg_96_clean):
        shutil.copytree(up_seed_root, dst_dg)
        os_.permissions.secure_directory(dst_dg)
    with acquire_writer_unbumped(DataRoot.at(dg_10_7), os_) as lease_107:
        migrate_database(
            DataRoot.at(dg_10_7), lease_107, os_, target="policy", migrations=KERNEL_POLICY_MIGRATIONS, now=clock.now()
        )
        migrate_database(
            DataRoot.at(dg_10_7), lease_107, os_, target="store", migrations=KERNEL_STORE_MIGRATIONS, now=clock.now()
        )
    with acquire_writer_unbumped(DataRoot.at(dg_9_7), os_) as lease_97:
        migrate_database(
            DataRoot.at(dg_9_7), lease_97, os_, target="policy", migrations=KERNEL_POLICY_MIGRATIONS, now=clock.now()
        )
    with acquire_writer_unbumped(DataRoot.at(dg_10_6), os_) as lease_106:
        migrate_database(
            DataRoot.at(dg_10_6), lease_106, os_, target="store", migrations=KERNEL_STORE_MIGRATIONS, now=clock.now()
        )

    rt_dg = reopen_kernel_job_runtime(dg_10_7, store_id, os_)
    try:
        svc_dg = ReviewApplyService(
            StoreProposalAdapter(rt_dg.store, os_),
            PolicyApplyAuthority(rt_dg.policy),
            os_,
            data_root=dg_10_7,
            home_dir=home,
            config_merger=SharedConfigMergerAdapter(),
        )
        dg_file = checkout / "DG_10_7.md"
        dg_file.write_bytes(b"U0 dg\n")
        os_.permissions.secure_file(dg_file)
        grant(dg_file, _USERS_SID, _FILE_GENERIC_READ)
        p_dg = svc_dg.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason="dg v10/v7 jv3",
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(checkout, "DG_10_7.md", b"U1 dg\n", ManagedFormat.RAW, "r1"),),
        )
        svc_dg.apply_proposal(
            p_dg.proposal_id,
            approval=_sign_proposal_msg(
                rt_dg, store_id, p_dg, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
            ),
            signer_id=signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        v10_bak = create_store_backup(rt_dg.store, os_, clock.now())
        v7_bak = create_policy_backup(rt_dg.policy, os_, clock.now())
    finally:
        rt_dg.close()

    migs_s9 = KERNEL_STORE_MIGRATIONS[:9]
    migs_p6 = KERNEL_POLICY_MIGRATIONS[:6]
    h_all, k_all = kernel_store_extensions()
    # Apply one proposal on (9, 6) using current KERNEL_PROPOSAL_KINDS (journal.* v3) and take backups.
    dg_96_file = checkout / "DG_96_JV3.md"
    dg_96_file.write_bytes(b"U0 96\n")
    os_.permissions.secure_file(dg_96_file)
    grant(dg_96_file, _USERS_SID, _FILE_GENERIC_READ)
    rt_96_jv3 = open_runtime(
        dg_96_jv3, os_, handlers=h_all, kinds=k_all, store_migrations=migs_s9, policy_migrations=migs_p6
    )
    try:
        svc_96_j3 = ReviewApplyService(
            StoreProposalAdapter(rt_96_jv3.store, os_),
            PolicyApplyAuthority(rt_96_jv3.policy),
            os_,
            data_root=dg_96_jv3,
            home_dir=home,
            config_merger=SharedConfigMergerAdapter(),
        )
        p_96_j3 = svc_96_j3.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason="96 journal v3",
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(checkout, "DG_96_JV3.md", b"U1 96\n", ManagedFormat.RAW, "r1"),),
        )
        svc_96_j3.apply_proposal(
            p_96_j3.proposal_id,
            approval=_sign_proposal_msg(
                rt_96_jv3,
                store_id,
                p_96_j3,
                action=ApprovalAction.APPLY,
                recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            ),
            signer_id=signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        v9_jv3_bak = create_store_backup(rt_96_jv3.store, os_, clock.now())
        v6_clean_bak = create_policy_backup(rt_96_jv3.policy, os_, clock.now())
    finally:
        rt_96_jv3.close()
    rt_96_clean = open_runtime(
        dg_96_clean, os_, handlers=h_all, kinds=k_all, store_migrations=migs_s9, policy_migrations=migs_p6
    )
    try:
        v9_clean_bak = create_store_backup(rt_96_clean.store, os_, clock.now())
    finally:
        rt_96_clean.close()

    # Sign restore approvals cleanly upfront before calling fa5571d downgrade subprocess.
    fa_specs: tuple[
        tuple[str, Path, str, str, Literal["store", "policy"], Path, tuple[Migration, ...], tuple[Migration, ...]], ...
    ] = (
        (
            "dg_10_7_store", dg_10_7, store_id, signer_id, "store",
            v10_bak, KERNEL_STORE_MIGRATIONS, KERNEL_POLICY_MIGRATIONS,
        ),
        (
            "dg_10_7_policy", dg_10_7, store_id, signer_id, "policy",
            v7_bak, KERNEL_STORE_MIGRATIONS, KERNEL_POLICY_MIGRATIONS,
        ),
        ("dg_9_7_store", dg_9_7, store_id, signer_id, "store", v9_clean_bak, migs_s9, KERNEL_POLICY_MIGRATIONS),
        ("dg_9_7_policy", dg_9_7, store_id, signer_id, "policy", v7_bak, migs_s9, KERNEL_POLICY_MIGRATIONS),
        ("dg_10_6_store", dg_10_6, store_id, signer_id, "store", v10_bak, KERNEL_STORE_MIGRATIONS, migs_p6),
        ("dg_10_6_policy", dg_10_6, store_id, signer_id, "policy", v6_clean_bak, KERNEL_STORE_MIGRATIONS, migs_p6),
    )
    jv3_specs: tuple[
        tuple[str, Path, str, str, Literal["store", "policy"], Path, tuple[Migration, ...], tuple[Migration, ...]], ...
    ] = (
        ("dg_96_jv3_live_store", dg_96_jv3, store_id, signer_id, "store", v9_clean_bak, migs_s9, migs_p6),
        ("dg_96_jv3_live_policy", dg_96_jv3, store_id, signer_id, "policy", v6_clean_bak, migs_s9, migs_p6),
        ("dg_96_clean_jv3_bak", dg_96_clean, store_id, signer_id, "store", v9_jv3_bak, migs_s9, migs_p6),
    )
    fa_signed: list[tuple[str, Path, Literal["store", "policy"], ApprovalMessage, dict[str, Any], Path]] = []
    for label_d, root_d, sid_d, sig_id_d, tgt_d, bak_d, sm_d, pm_d in fa_specs:
        msg_d, pay_d = _sign_restore_payload(root_d, sid_d, sig_id_d, priv, clock, os_, tgt_d, bak_d, sm_d, pm_d)
        fa_signed.append((label_d, root_d, tgt_d, msg_d, pay_d, bak_d))
    jv3_signed: list[tuple[str, Path, Literal["store", "policy"], ApprovalMessage, dict[str, Any], Path]] = []
    for label_d, root_d, sid_d, sig_id_d, tgt_d, bak_d, sm_d, pm_d in jv3_specs:
        msg_d, pay_d = _sign_restore_payload(root_d, sid_d, sig_id_d, priv, clock, os_, tgt_d, bak_d, sm_d, pm_d)
        jv3_signed.append((label_d, root_d, tgt_d, msg_d, pay_d, bak_d))

    # Clone separate directories for open_runtime checks since open_runtime bumps writer.lock before replay.
    open_clones: list[tuple[str, Path]] = []
    for o_lbl, o_src in (
        ("open_10_7", dg_10_7),
        ("open_9_7", dg_9_7),
        ("open_10_6", dg_10_6),
        ("open_96_jv3", dg_96_jv3),
    ):
        o_dst = trusted_tmp / o_lbl
        shutil.copytree(o_src, o_dst)
        os_.permissions.secure_directory(o_dst)
        open_clones.append((o_lbl, o_dst))

    snaps_before = {
        str(r_d): (
            digest_tree(DataRoot.at(r_d).store_dir),
            digest_tree(DataRoot.at(r_d).policy_dir),
        )
        for r_d in (dg_10_7, dg_9_7, dg_10_6, dg_96_jv3, dg_96_clean)
    }
    dg_cfg = trusted_tmp / "dg_cfg.json"
    dg_cfg.write_text(
        json.dumps(
            {
                "open_roots": [{"label": lbl, "root": str(p_o)} for lbl, p_o in open_clones],
                "restores": [
                    {
                        "label": lbl,
                        "root": str(r_d),
                        "store_id": store_id,
                        "target": t_d,
                        "backup": str(b_d),
                        "approval": p_d,
                        "now": clock.now().isoformat(),
                    }
                    for lbl, r_d, t_d, _, p_d, b_d in fa_signed
                ],
            }
        ),
        encoding="utf-8",
    )
    dg_script = "\n".join(
        [
            "import datetime, json, pathlib, sys",
            "hist_src = pathlib.Path(sys.argv[1]).resolve()",
            "sys.path.insert(0, str(hist_src))",
            "from superbrain.adapters.os import os_adapters",
            "from superbrain.application.maintenance import restore_offline",
            "from superbrain.composition._maintenance_wiring import ensure_maintenance_backend",
            "from superbrain.composition.kernel_projections import kernel_store_extensions",
            "from superbrain.composition.operator_entry import make_lazy_ssh_verifier",
            "from superbrain.core.errors import BrainError",
            "from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS",
            "from superbrain.storage.runtime import open_runtime",
            "cfg = json.loads(pathlib.Path(sys.argv[2]).read_text(encoding='utf-8'))",
            "os_ = os_adapters()",
            "h, k = kernel_store_extensions()",
            "backend = ensure_maintenance_backend()",
            "open_out = {}",
            "for item in cfg['open_roots']:",
            "    try:",
            "        rt = open_runtime(",
            "            pathlib.Path(item['root']), os_, handlers=h, kinds=k,",
            "            store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS,",
            "        )",
            "        rt.close()",
            "        open_out[item['label']] = 'ok'",
            "    except BrainError as err:",
            "        open_out[item['label']] = err.code.value",
            "res_out = {}",
            "for item in cfg['restores']:",
            "    try:",
            "        restore_offline(",
            "            pathlib.Path(item['root']), item['store_id'], os_, target=item['target'],",
            "            backup=pathlib.Path(item['backup']), approval_payload=item['approval'],",
            "            ssh_verifier=make_lazy_ssh_verifier(os_),",
            "            now=datetime.datetime.fromisoformat(item['now']), backend=backend,",
            "        )",
            "        res_out[item['label']] = 'ok'",
            "    except BrainError as err:",
            "        res_out[item['label']] = err.code.value",
            "print(json.dumps({'open': open_out, 'restore': res_out}))",
        ]
    )
    proc_dg = subprocess.run(
        [sys.executable, "-I", "-c", dg_script, str(hist_src), str(dg_cfg)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_dg.returncode == 0, f"stderr={proc_dg.stderr!r} stdout={proc_dg.stdout!r}"
    dg_res = json.loads(proc_dg.stdout.strip().splitlines()[-1])
    for lbl, code in dg_res["open"].items():
        assert code == ErrorCode.UNSUPPORTED_VERSION.value, lbl
    for lbl, code in dg_res["restore"].items():
        assert code == ErrorCode.UNSUPPORTED_VERSION.value, lbl

    backend = ensure_maintenance_backend()
    for lbl, r_d, t_d, _, p_d, b_d in jv3_signed:
        with pytest.raises(BrainError) as jv3_exc:
            restore_offline(
                r_d,
                store_id,
                os_,
                target=t_d,
                backup=b_d,
                approval_payload=cast(Any, p_d),
                ssh_verifier=make_lazy_ssh_verifier(os_),
                now=clock.now(),
                store_migrations=migs_s9,
                policy_migrations=migs_p6,
                backend=backend,
            )
        assert jv3_exc.value.code is ErrorCode.UNSUPPORTED_VERSION, lbl

    for _, r_d, _, msg_d, _, _ in (*fa_signed, *jv3_signed):
        assert _pending_nonce_count(DataRoot.at(r_d).policy_db, msg_d.nonce) == 1
    for r_d in (dg_10_7, dg_9_7, dg_10_6, dg_96_jv3, dg_96_clean):
        dr_chk = DataRoot.at(r_d)
        assert (digest_tree(dr_chk.store_dir), digest_tree(dr_chk.policy_dir)) == snaps_before[str(r_d)]


@_WINDOWS_ONLY
def test_windows_move_time_base_acl_pinning_crash_before_secure_and_probe_io_error(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store_id = e2e.rt.store.store_id
    real_publish = e2e.os_.publisher.publish
    real_secure = e2e.os_.permissions.secure_file
    real_file_acl = e2e.os_.permissions.file_acl

    def _setup_slice_and_optional_sib(
        svc: ReviewApplyService, rt: Any, tag: str, *, order: Literal["slice_first", "sib_first", "slice_only"]
    ) -> tuple[str, Path, Path | None, bytes]:
        sl = e2e.checkout / f"F34_{tag}_SLICE.json"
        u0 = json.dumps({"theme": "dark", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
        sl.write_text(u0, encoding="utf-8", newline="\n")
        e2e.os_.permissions.secure_file(sl)
        grant(sl, _USERS_SID, _FILE_GENERIC_READ)
        js = merge_json_keys(
            u0, key_path=("mcpServers", "super-brain"), value={"command": "brain-mcp"}, expected_slice_digest=None
        )
        t_slice = TargetWriteInput(
            e2e.checkout,
            f"F34_{tag}_SLICE.json",
            js.updated_text.encode("utf-8"),
            ManagedFormat.JSON,
            "mcpServers.super-brain",
            js.slice_digest,
        )
        sib: Path | None = None
        if order == "slice_only":
            targets: tuple[TargetWriteInput, ...] = (t_slice,)
        else:
            sib = e2e.checkout / f"F34_{tag}_SIB.md"
            sib.write_bytes(b"U0 sib\n")
            e2e.os_.permissions.secure_file(sib)
            grant(sib, _USERS_SID, _FILE_GENERIC_READ)
            t_sib = TargetWriteInput(e2e.checkout, f"F34_{tag}_SIB.md", b"U1 sib\n", ManagedFormat.RAW, "r1")
            targets = (t_slice, t_sib) if order == "slice_first" else (t_sib, t_slice)
        prop = svc.create_proposal(
            owner_id=OWNER, kind="bootstrap", reason=f"f34 {tag}", resources=(RiskResource("c2"),), targets=targets
        )
        svc.apply_proposal(
            prop.proposal_id,
            approval=_sign_proposal_msg(
                rt, store_id, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        obj = json.loads(sl.read_text(encoding="utf-8"))
        obj["u1Setting"] = {"preserve": True}
        sl.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8", newline="\n")
        grant(sl, _AUTH_USERS_SID, _FILE_GENERIC_READ)
        return prop.proposal_id, sl, sib, sl.read_bytes()

    def _plan_and_rb_msg(svc: ReviewApplyService, rt: Any, pid: str) -> tuple[Any, ApprovalMessage]:
        plan = svc.plan_rollback_targets(pid)
        msg = _sign_proposal_msg(
            rt,
            store_id,
            svc.get_proposal(pid),
            action=ApprovalAction.ROLLBACK,
            recovery_scope=RecoveryScope.ROLLBACK,
            target_files=plan.target_files,
            resource_digests=plan.resource_digests,
        )
        return plan, msg

    # --- Finding 3a: Fresh rollback DACL drift right before os_.publisher.publish(tgt, bak) ---
    pid_3a, sl_3a, _, sl_3a_bytes = _setup_slice_and_optional_sib(e2e.svc, e2e.rt, "3A", order="slice_only")
    plan_3a, rb_3a = _plan_and_rb_msg(e2e.svc, e2e.rt, pid_3a)
    secured_3a: list[Path] = []
    drifted_3a_dacl: list[tuple[str, bool, list[tuple[int, int, int, str]]]] = []
    moved_bak_3a: list[Path] = []

    def _spy_secure_3a(p: Path) -> None:
        secured_3a.append(p)
        real_secure(p)

    def _drift_before_pub_3a(src: Path, dst: Path) -> None:
        if src == sl_3a and dst.name.startswith("rb-bak-"):
            moved_bak_3a.append(dst)
            real_secure(src)
            grant(src, _USERS_SID, _FILE_GENERIC_READ)
            drifted_3a_dacl.append(_dacl_snapshot(src))
        real_publish(src, dst)

    monkeypatch.setattr(e2e.os_.permissions, "secure_file", _spy_secure_3a)
    monkeypatch.setattr(e2e.os_.publisher, "publish", _drift_before_pub_3a)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            pid_3a, approval=rb_3a, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan_3a
        )
    monkeypatch.undo()
    jid_3a = e2e.svc.get_proposal(pid_3a).active_journal_id
    assert jid_3a is not None and moved_bak_3a
    assert moved_bak_3a[0] not in secured_3a and not moved_bak_3a[0].exists()
    assert e2e.svc.get_journal(jid_3a).status is ProposalStatus.RECOVERY_REQUIRED
    assert e2e.svc.get_journal(jid_3a).files[0].phase is FileJournalPhase.CONFLICT
    assert sl_3a.read_bytes() == sl_3a_bytes and _dacl_snapshot(sl_3a) == drifted_3a_dacl[0]

    # --- Finding 3c (clean crash before secure_file(bak)) ---
    pid_3c, sl_3c, _, _ = _setup_slice_and_optional_sib(e2e.svc, e2e.rt, "3C", order="slice_only")
    live_3c_dacl = _dacl_snapshot(sl_3c)
    plan_3c, rb_3c = _plan_and_rb_msg(e2e.svc, e2e.rt, pid_3c)

    def _crash_on_bak_secure(p: Path) -> None:
        if p.name.startswith("rb-bak-"):
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash before secure_file(bak)")
        real_secure(p)

    monkeypatch.setattr(e2e.os_.permissions, "secure_file", _crash_on_bak_secure)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            pid_3c, approval=rb_3c, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan_3c
        )
    monkeypatch.undo()

    # --- Finding 3d (drifted bak DACL crashed right after publish(tgt, bak) before secure_file(bak)) ---
    pid_3d, sl_3d, _, sl_3d_bytes = _setup_slice_and_optional_sib(e2e.svc, e2e.rt, "3D", order="slice_only")
    plan_3d, rb_3d = _plan_and_rb_msg(e2e.svc, e2e.rt, pid_3d)
    drifted_3d_dacl: list[tuple[str, bool, list[tuple[int, int, int, str]]]] = []
    bak_3d_path: list[Path] = []

    def _drift_and_crash_after_pub_3d(src: Path, dst: Path) -> None:
        if src == sl_3d and dst.name.startswith("rb-bak-"):
            bak_3d_path.append(dst)
            real_secure(src)
            grant(src, _USERS_SID, _FILE_GENERIC_READ)
            drifted_3d_dacl.append(_dacl_snapshot(src))
            real_publish(src, dst)
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash right after drifted publish before secure_file(bak)")
        real_publish(src, dst)

    monkeypatch.setattr(e2e.os_.publisher, "publish", _drift_and_crash_after_pub_3d)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            pid_3d, approval=rb_3d, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan_3d
        )
    monkeypatch.undo()
    assert bak_3d_path and bak_3d_path[0].exists() and not sl_3d.exists()

    # --- Finding 3b setup (PLANNED crash -> on resume mutate DACL right before publish(tgt, bak)) ---
    pid_3b, sl_3b, _, sl_3b_bytes = _setup_slice_and_optional_sib(e2e.svc, e2e.rt, "3B", order="slice_only")
    plan_3b, rb_3b = _plan_and_rb_msg(e2e.svc, e2e.rt, pid_3b)
    orig_st = e2e.proposals.update_proposal_status

    def _crash_after_planned(
        pid: str, st: ProposalStatus, *, active_journal_id: str | None = None, updated_at: str
    ) -> Any:
        orig_st(pid, st, active_journal_id=active_journal_id, updated_at=updated_at)
        raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash at PLANNED")

    monkeypatch.setattr(e2e.proposals, "update_proposal_status", _crash_after_planned)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            pid_3b, approval=rb_3b, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan_3b
        )
    monkeypatch.undo()

    # --- Finding 4 (Fresh: slice_first & sib_first; Startup setup: slice_first & sib_first) ---
    def _arm_premove_io_error(props_obj: StoreProposalAdapter, pid: str, target_slice: Path) -> None:
        rolling_seen = [0]

        def _probe_fail_premove(p: Path) -> str | None:
            if p == target_slice and props_obj.get_proposal(pid).status is ProposalStatus.ROLLING_BACK:
                rolling_seen[0] += 1
                if rolling_seen[0] == 2:
                    raise BrainError(ErrorCode.IO_ERROR, "simulated IO_ERROR on final pre-move file_acl")
            return real_file_acl(p)

        monkeypatch.setattr(e2e.os_.permissions, "file_acl", _probe_fail_premove)

    pid_4f1, sl_4f1, sib_4f1, sl_4f1_b = _setup_slice_and_optional_sib(e2e.svc, e2e.rt, "4F1", order="slice_first")
    assert sib_4f1 is not None
    plan_4f1, rb_4f1 = _plan_and_rb_msg(e2e.svc, e2e.rt, pid_4f1)
    _arm_premove_io_error(e2e.proposals, pid_4f1, sl_4f1)
    with pytest.raises(BrainError) as exc_4f1:
        e2e.svc.rollback_applied_proposal(
            pid_4f1, approval=rb_4f1, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan_4f1
        )
    monkeypatch.undo()
    assert exc_4f1.value.code is ErrorCode.IO_ERROR
    jid_4f1 = e2e.svc.get_proposal(pid_4f1).active_journal_id
    assert jid_4f1 is not None
    assert e2e.svc.get_journal(jid_4f1).status is ProposalStatus.RECOVERY_REQUIRED
    assert e2e.svc.get_proposal(pid_4f1).status is ProposalStatus.RECOVERY_REQUIRED
    assert e2e.svc.get_journal(jid_4f1).files[0].phase is FileJournalPhase.CONFLICT
    assert e2e.svc.get_journal(jid_4f1).files[1].phase is FileJournalPhase.PLANNED
    assert e2e.rt.policy.recovery_grant(e2e.svc.get_journal(jid_4f1).grant_id).end_reason == "journal_closed"
    assert sl_4f1.read_bytes() == sl_4f1_b and sib_4f1.read_bytes() == b"U1 sib\n"

    pid_4f2, sl_4f2, sib_4f2, sl_4f2_b = _setup_slice_and_optional_sib(e2e.svc, e2e.rt, "4F2", order="sib_first")
    assert sib_4f2 is not None
    plan_4f2, rb_4f2 = _plan_and_rb_msg(e2e.svc, e2e.rt, pid_4f2)
    _arm_premove_io_error(e2e.proposals, pid_4f2, sl_4f2)
    with pytest.raises(BrainError) as exc_4f2:
        e2e.svc.rollback_applied_proposal(
            pid_4f2, approval=rb_4f2, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan_4f2
        )
    monkeypatch.undo()
    assert exc_4f2.value.code is ErrorCode.IO_ERROR
    jid_4f2 = e2e.svc.get_proposal(pid_4f2).active_journal_id
    assert jid_4f2 is not None
    assert e2e.svc.get_journal(jid_4f2).status is ProposalStatus.RECOVERY_REQUIRED
    assert e2e.svc.get_proposal(pid_4f2).status is ProposalStatus.RECOVERY_REQUIRED
    assert e2e.svc.get_journal(jid_4f2).files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
    assert e2e.svc.get_journal(jid_4f2).files[1].phase is FileJournalPhase.CONFLICT
    assert e2e.rt.policy.recovery_grant(e2e.svc.get_journal(jid_4f2).grant_id).end_reason == "journal_closed"
    assert sl_4f2.read_bytes() == sl_4f2_b and sib_4f2.read_bytes() == b"U0 sib\n"

    pid_4s1, sl_4s1, sib_4s1, sl_4s1_b = _setup_slice_and_optional_sib(e2e.svc, e2e.rt, "4S1", order="slice_first")
    plan_4s1, rb_4s1 = _plan_and_rb_msg(e2e.svc, e2e.rt, pid_4s1)
    monkeypatch.setattr(e2e.proposals, "update_proposal_status", _crash_after_planned)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            pid_4s1, approval=rb_4s1, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan_4s1
        )
    monkeypatch.undo()

    pid_4s2, sl_4s2, sib_4s2, sl_4s2_b = _setup_slice_and_optional_sib(e2e.svc, e2e.rt, "4S2", order="sib_first")
    plan_4s2, rb_4s2 = _plan_and_rb_msg(e2e.svc, e2e.rt, pid_4s2)
    monkeypatch.setattr(e2e.proposals, "update_proposal_status", _crash_after_planned)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            pid_4s2, approval=rb_4s2, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan_4s2
        )
    monkeypatch.undo()

    e2e.rt.close()
    rt_rec = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        props_r = StoreProposalAdapter(rt_rec.store, e2e.os_)
        auth_r = PolicyApplyAuthority(rt_rec.policy)
        secured_r: list[Path] = []
        drifted_3b_dacl: list[tuple[str, bool, list[tuple[int, int, int, str]]]] = []
        moved_bak_3b: list[Path] = []
        probe_counts = {sl_4s1: 0, sl_4s2: 0}

        def _spy_secure_r(p: Path) -> None:
            secured_r.append(p)
            real_secure(p)

        def _pub_r(src: Path, dst: Path) -> None:
            if src == sl_3b and dst.name.startswith("rb-bak-"):
                moved_bak_3b.append(dst)
                real_secure(src)
                grant(src, _USERS_SID, _FILE_GENERIC_READ)
                drifted_3b_dacl.append(_dacl_snapshot(src))
            real_publish(src, dst)

        def _acl_r(p: Path) -> str | None:
            if p in probe_counts:
                probe_counts[p] += 1
                if probe_counts[p] == 2:
                    raise BrainError(ErrorCode.IO_ERROR, "simulated IO_ERROR on startup pre-move file_acl")
            return real_file_acl(p)

        monkeypatch.setattr(e2e.os_.permissions, "secure_file", _spy_secure_r)
        monkeypatch.setattr(e2e.os_.publisher, "publish", _pub_r)
        monkeypatch.setattr(e2e.os_.permissions, "file_acl", _acl_r)
        rep_r = reconcile_and_classify_journals(
            props_r, auth_r, e2e.os_, data_root=e2e.root, home_dir=e2e.home, config_merger=SharedConfigMergerAdapter()
        )
        monkeypatch.undo()

        # 3c completes ROLLED_BACK (1); 3b, 3d, 4s1, 4s2 fail closed RECOVERY_REQUIRED (4).
        assert rep_r.rolled_back_journals == 1
        assert rep_r.recovery_required_journals == 4
        assert props_r.get_proposal(pid_3c).status is ProposalStatus.ROLLED_BACK
        assert "super-brain" not in json.loads(sl_3c.read_text(encoding="utf-8"))["mcpServers"]
        assert _dacl_snapshot(sl_3c) == live_3c_dacl

        assert moved_bak_3b and moved_bak_3b[0] not in secured_r and not moved_bak_3b[0].exists()
        assert props_r.get_proposal(pid_3b).status is ProposalStatus.RECOVERY_REQUIRED
        assert sl_3b.read_bytes() == sl_3b_bytes and _dacl_snapshot(sl_3b) == drifted_3b_dacl[0]

        assert bak_3d_path[0] not in secured_r and not bak_3d_path[0].exists()
        assert props_r.get_proposal(pid_3d).status is ProposalStatus.RECOVERY_REQUIRED
        assert sl_3d.read_bytes() == sl_3d_bytes and _dacl_snapshot(sl_3d) == drifted_3d_dacl[0]

        for pid_s, j_idx, exp_sib_phase, sl_p, sl_b, sib_p, sib_b in (
            (pid_4s1, 0, FileJournalPhase.PLANNED, sl_4s1, sl_4s1_b, sib_4s1, b"U1 sib\n"),
            (pid_4s2, 1, FileJournalPhase.REPLACEMENT_PUBLISHED, sl_4s2, sl_4s2_b, sib_4s2, b"U0 sib\n"),
        ):
            assert sib_p is not None
            jid_s = props_r.get_proposal(pid_s).active_journal_id
            assert jid_s is not None
            js = props_r.get_journal(jid_s)
            assert js.status is ProposalStatus.RECOVERY_REQUIRED
            assert props_r.get_proposal(pid_s).status is ProposalStatus.RECOVERY_REQUIRED
            assert js.files[j_idx].phase is FileJournalPhase.CONFLICT
            assert js.files[1 - j_idx].phase is exp_sib_phase
            assert rt_rec.policy.recovery_grant(js.grant_id).end_reason == "journal_closed"
            assert sl_p.read_bytes() == sl_b and sib_p.read_bytes() == sib_b
    finally:
        rt_rec.close()


@_WINDOWS_ONLY
def test_windows_r15_hardening_order_and_resume_planner_guards(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R15 F1 & F3: hardening runs only after ORIGINAL_MOVED, and resume planner never writes checkout."""
    store_id = e2e.rt.store.store_id
    real_publish = e2e.os_.publisher.publish
    real_pub_nr = cast(NoReplacePublisher, e2e.os_.publisher).publish_no_replace
    real_secure = e2e.os_.permissions.secure_file

    def _setup_slice(
        rel: str, parent_inherit_users: bool = False
    ) -> tuple[str, Path, RollbackPlan, ApprovalMessage]:
        p = e2e.checkout / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        e2e.os_.permissions.secure_directory(p.parent)
        if parent_inherit_users:
            subprocess.run(
                ["icacls", str(p.parent), "/inheritance:e", "/grant", f"*{_USERS_SID}:(OI)(CI)(R)"],
                check=True,
                capture_output=True,
            )
        u0 = json.dumps({"theme": "dark", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
        p.write_text(u0, encoding="utf-8", newline="\n")
        if not parent_inherit_users:
            real_secure(p)
            grant(p, _USERS_SID, _FILE_GENERIC_READ)
        js = merge_json_keys(
            u0, key_path=("mcpServers", "super-brain"), value={"command": "brain-mcp"}, expected_slice_digest=None
        )
        prop = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=f"r15-{rel}",
            resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(
                    e2e.checkout,
                    rel,
                    js.updated_text.encode("utf-8"),
                    ManagedFormat.JSON,
                    "mcpServers.super-brain",
                    js.slice_digest,
                ),
            ),
        )
        e2e.svc.apply_proposal(
            prop.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt,
                store_id,
                prop,
                action=ApprovalAction.APPLY,
                recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        obj = json.loads(p.read_text(encoding="utf-8"))
        obj["u1Keep"] = True
        p.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8", newline="\n")
        if parent_inherit_users:
            subprocess.run(["icacls", str(p), "/inheritance:e"], check=True, capture_output=True)
        else:
            grant(p, _AUTH_USERS_SID, _FILE_GENERIC_READ)
        plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
        rb = _sign_proposal_msg(
            e2e.rt,
            store_id,
            e2e.svc.get_proposal(prop.proposal_id),
            action=ApprovalAction.ROLLBACK,
            recovery_scope=RecoveryScope.ROLLBACK,
            target_files=plan.target_files,
            resource_digests=plan.resource_digests,
        )
        return prop.proposal_id, p, plan, rb

    # 1. Fresh + crash AFTER secure_file(bak) (during replacement publish) -> resumes ROLLED_BACK cleanly.
    pid_as, sl_as, plan_as, rb_as = _setup_slice("R15_AFTER_SEC.json")
    expected_dacl_as = _dacl_snapshot(sl_as)
    secured_as: list[Path] = []

    def _spy_sec_as(p: Path) -> None:
        if p.name.startswith("rb-bak-"):
            secured_as.append(p)
        real_secure(p)

    def _crash_rep_as(src: Path, dst: Path) -> None:
        if dst == sl_as and src.name.startswith("rb-rep-"):
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash after secure_file(bak)")
        real_pub_nr(src, dst)

    monkeypatch.setattr(e2e.os_.permissions, "secure_file", _spy_sec_as)
    monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _crash_rep_as)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            pid_as, approval=rb_as, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan_as
        )
    monkeypatch.undo()
    assert secured_as and not sl_as.exists()
    jid_as = e2e.svc.get_proposal(pid_as).active_journal_id
    assert jid_as is not None
    assert e2e.svc.get_journal(jid_as).files[0].phase is FileJournalPhase.ORIGINAL_MOVED
    assert _dacl_snapshot(secured_as[0]) != expected_dacl_as  # bak is owner-only

    # 2. Resume PLANNED (rollback.after_move_replacement -> unhardened bak) -> crash AFTER secure_file -> second resume.
    pid_rs, sl_rs, plan_rs, rb_rs = _setup_slice("R15_RESUME_SEC.json")
    expected_dacl_rs = _dacl_snapshot(sl_rs)
    from superbrain.core.faults import crashpoint as orig_cp

    def _crash_after_mv(name: str) -> None:
        if name == "rollback.after_move_replacement":
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash before ORIGINAL_MOVED")
        orig_cp(name)

    monkeypatch.setattr("superbrain.application._review_apply_rollback.crashpoint", _crash_after_mv)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            pid_rs, approval=rb_rs, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan_rs
        )
    monkeypatch.undo()
    jid_rs = e2e.svc.get_proposal(pid_rs).active_journal_id
    assert jid_rs is not None
    j_rs = e2e.svc.get_journal(jid_rs)
    assert j_rs.files[0].phase is FileJournalPhase.PLANNED and j_rs.files[0].backup_path is None
    bak_rs = Path(j_rs.files[0].replacement_staging_path).parent / "rb-bak-0"
    assert bak_rs.exists() and not sl_rs.exists()

    # Second crash right AFTER secure_file(bak) during resume:
    def _crash_post_secure_resume(_s: Path, _d: Path) -> None:
        raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash post-secure on resume")

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _crash_post_secure_resume)
    with pytest.raises(BrainError) as exc_rs:
        run_applied_rollback_entries(
            e2e.proposals,
            e2e.authority,
            e2e.os_,
            prop=e2e.svc.get_proposal(pid_rs),
            journal=j_rs,
            grant=e2e.authority.recovery_grant(j_rs.grant_id),
            done_utc_fn=_done_utc,
            emit_crashpoints=False,
            resume=True,
        )
    monkeypatch.undo()
    assert exc_rs.value.code is ErrorCode.DEADLINE_EXCEEDED, repr(exc_rs.value)
    assert e2e.svc.get_journal(jid_rs).files[0].phase is FileJournalPhase.ORIGINAL_MOVED

    # 3. Inherited ;ID; DACL across move -> resume verifies materialization and converges ROLLED_BACK.
    pid_inh, sl_inh, plan_inh, rb_inh = _setup_slice("inh_dir/R15_INH.json", parent_inherit_users=True)
    inh_sddl = e2e.os_.permissions.file_acl(sl_inh)
    assert inh_sddl is not None and ";ID;" in inh_sddl and not inh_sddl.startswith(("D:P", "D:PAI"))
    inh_dacl = _dacl_snapshot(sl_inh)
    monkeypatch.setattr("superbrain.application._review_apply_rollback.crashpoint", _crash_after_mv)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            pid_inh, approval=rb_inh, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan_inh
        )
    monkeypatch.undo()
    jid_inh = e2e.svc.get_proposal(pid_inh).active_journal_id
    assert jid_inh is not None
    assert e2e.svc.get_journal(jid_inh).files[0].phase is FileJournalPhase.PLANNED

    # Helper to seed a drifted PLANNED post-move bak on disk (not yet hardened).
    def _seed_drifted_planned_bak(name: str) -> tuple[str, Path, Path, bytes]:
        pid_x, sl_x, plan_x, rb_x = _setup_slice(name)
        b_bytes = sl_x.read_bytes()
        bak_paths: list[Path] = []

        def _drift_crash(src: Path, dst: Path) -> None:
            if src == sl_x and dst.name.startswith("rb-bak-"):
                bak_paths.append(dst)
                real_secure(src)
                grant(src, _USERS_SID, _FILE_GENERIC_READ)
                real_publish(src, dst)
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash drifted PLANNED")
            real_publish(src, dst)

        monkeypatch.setattr(e2e.os_.publisher, "publish", _drift_crash)
        with pytest.raises(BrainError):
            e2e.svc.rollback_applied_proposal(
                pid_x, approval=rb_x, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan_x
            )
        monkeypatch.undo()
        assert bak_paths and bak_paths[0].exists() and not sl_x.exists()
        return pid_x, sl_x, bak_paths[0], b_bytes

    pid_q25, sl_q25, bak_q25, _ = _seed_drifted_planned_bak("R15_Q25.json")
    pid_occ, sl_occ, bak_occ, _ = _seed_drifted_planned_bak("R15_OCC.json")
    pid_io, sl_io, bak_io, _ = _seed_drifted_planned_bak("R15_IO.json")
    pid_rev, sl_rev, bak_rev, _ = _seed_drifted_planned_bak("R15_REV.json")
    grant_rev = e2e.svc.get_journal(e2e.svc.get_proposal(pid_rev).active_journal_id or "").grant_id

    # Run per-case resume/reconcile on separate reopened handles so planner never writes checkout prematurely:
    e2e.rt.close()

    # Exercise resume/reconcile on a fresh handle so the planner stays read-only before loop checks.
    rt_2 = reopen_kernel_job_runtime(e2e.root, store_id, e2e.os_)
    try:
        props_2 = StoreProposalAdapter(rt_2.store, e2e.os_)
        auth_2 = PolicyApplyAuthority(rt_2.policy)

        # (a) Q25 refusal stops BEFORE planner/executor moves bak_q25 -> sl_q25:
        with pytest.raises(BrainError) as exc_q25:
            j_q25 = props_2.get_journal(props_2.get_proposal(pid_q25).active_journal_id or "")
            g_q25 = auth_2.recovery_grant(j_q25.grant_id)
            run_applied_rollback_entries(
                props_2,
                auth_2,
                e2e.os_,
                prop=props_2.get_proposal(pid_q25),
                journal=j_q25,
                grant=g_q25,
                done_utc_fn=_done_utc,
                check_q25_fn=lambda _r, rel: (_ for _ in ()).throw(BrainError(ErrorCode.UNSAFE_PATH, "q25"))
                if rel == "R15_Q25.json"
                else "",
                emit_crashpoints=False,
                resume=True,
            )
        assert exc_q25.value.code is ErrorCode.UNSAFE_PATH
        assert bak_q25.exists() and not sl_q25.exists(), "planner must not revert bak before Q25 check"
        j_q25_after = props_2.get_journal(props_2.get_proposal(pid_q25).active_journal_id or "")
        assert j_q25_after.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_q25_after.files[0].phase is FileJournalPhase.CONFLICT
        assert j_q25_after.files[0].backup_path == str(bak_q25)

        # (b) Ended/revoked grant fails verify_active_grant BEFORE revert -> bak_rev stays on disk:
        auth_2.end_recovery_grant(grant_id=grant_rev, reason="trust_reset", final_status="recovery_required")
        j_rev = props_2.get_journal(props_2.get_proposal(pid_rev).active_journal_id or "")
        with pytest.raises(BrainError) as exc_rev:
            run_applied_rollback_entries(
                props_2,
                auth_2,
                e2e.os_,
                prop=props_2.get_proposal(pid_rev),
                journal=j_rev,
                grant=auth_2.recovery_grant(grant_rev),
                done_utc_fn=_done_utc,
                emit_crashpoints=False,
                resume=True,
            )
        assert exc_rev.value.code is ErrorCode.UNAUTHENTICATED
        assert bak_rev.exists() and not sl_rev.exists(), "ended grant must abort before touching checkout"
        assert props_2.get_journal(j_rev.journal_id).files[0].backup_path == str(bak_rev)

        # (c) Target re-occupied during drifted revert -> FileExistsError caught, bak kept & backup_path saved:
        sl_occ.write_bytes(b"occupied by user\n")
        j_occ = props_2.get_journal(props_2.get_proposal(pid_occ).active_journal_id or "")
        with pytest.raises(BrainError) as exc_occ:
            run_applied_rollback_entries(
                props_2,
                auth_2,
                e2e.os_,
                prop=props_2.get_proposal(pid_occ),
                journal=j_occ,
                grant=auth_2.recovery_grant(j_occ.grant_id),
                done_utc_fn=_done_utc,
                emit_crashpoints=False,
                resume=True,
            )
        assert exc_occ.value.code is ErrorCode.REVISION_CONFLICT
        assert bak_occ.exists() and sl_occ.read_bytes() == b"occupied by user\n"
        j_occ_after = props_2.get_journal(j_occ.journal_id)
        assert j_occ_after.files[0].phase is FileJournalPhase.CONFLICT
        assert j_occ_after.files[0].backup_path == str(bak_occ)

        # (d) I/O error returning bak -> tgt keeps bak on disk & saves backup_path=str(bak_io):
        def _io_on_revert(src: Path, dst: Path) -> None:
            if src == bak_io and dst == sl_io:
                raise BrainError(ErrorCode.IO_ERROR, "io error returning backup")
            real_pub_nr(src, dst)

        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _io_on_revert)
        j_io = props_2.get_journal(props_2.get_proposal(pid_io).active_journal_id or "")
        with pytest.raises(BrainError) as exc_io:
            run_applied_rollback_entries(
                props_2,
                auth_2,
                e2e.os_,
                prop=props_2.get_proposal(pid_io),
                journal=j_io,
                grant=auth_2.recovery_grant(j_io.grant_id),
                done_utc_fn=_done_utc,
                emit_crashpoints=False,
                resume=True,
            )
        monkeypatch.undo()
        assert exc_io.value.code is ErrorCode.REVISION_CONFLICT
        assert bak_io.exists() and not sl_io.exists()
        j_io_after = props_2.get_journal(j_io.journal_id)
        assert j_io_after.files[0].phase is FileJournalPhase.CONFLICT
        assert j_io_after.files[0].backup_path == str(bak_io)

        # (e) Reconcile remaining active journals (after_sec, resume_sec, inherited_id) -> all 3 ROLLED_BACK:
        rep_2 = reconcile_and_classify_journals(
            props_2, auth_2, e2e.os_, data_root=e2e.root, home_dir=e2e.home, config_merger=SharedConfigMergerAdapter()
        )
        assert rep_2.rolled_back_journals == 3
        for pid_ok, sl_ok, dacl_ok in (
            (pid_as, sl_as, expected_dacl_as),
            (pid_rs, sl_rs, expected_dacl_rs),
            (pid_inh, sl_inh, inh_dacl),
        ):
            assert props_2.get_proposal(pid_ok).status is ProposalStatus.ROLLED_BACK
            assert "super-brain" not in json.loads(sl_ok.read_text(encoding="utf-8"))["mcpServers"]
            assert _dacl_snapshot(sl_ok) == dacl_ok
        assert _dacl_snapshot(secured_as[0]) != expected_dacl_as
        assert _dacl_snapshot(bak_rs) != expected_dacl_rs
    finally:
        rt_2.close()


@_WINDOWS_ONLY
def test_windows_r16_hardened_v3_revert_startup_backup_paths_and_mark_published_pin(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R16 F1/F3/F4: hardened v3 bak revert keeps DACL; startup & multi-file record bak; mark_published pins."""
    store_id = e2e.rt.store.store_id
    real_publish = e2e.os_.publisher.publish
    real_pub_nr = cast(NoReplacePublisher, e2e.os_.publisher).publish_no_replace
    real_secure = e2e.os_.permissions.secure_file
    real_restore_acl = e2e.os_.permissions.restore_file_acl

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    def _seed_v3_hardened_planned(tag: str, inherit_dacl: bool) -> tuple[str, Path, str]:
        p = e2e.checkout / (f"inh16/{tag}.json" if inherit_dacl else f"{tag}.json")
        p.parent.mkdir(parents=True, exist_ok=True)
        e2e.os_.permissions.secure_directory(p.parent)
        if inherit_dacl:
            subprocess.run(
                ["icacls", str(p.parent), "/inheritance:e", "/grant", f"*{_USERS_SID}:(OI)(CI)(R)"],
                check=True,
                capture_output=True,
            )
        u0 = json.dumps({"theme": "dark", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
        p.write_text(u0, encoding="utf-8", newline="\n")
        if not inherit_dacl:
            real_secure(p)
            grant(p, _USERS_SID, _FILE_GENERIC_READ)
        js = merge_json_keys(
            u0, key_path=("mcpServers", "super-brain"), value={"command": "brain-mcp"}, expected_slice_digest=None
        )
        prop = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=tag,
            resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(
                    e2e.checkout,
                    p.relative_to(e2e.checkout).as_posix(),
                    js.updated_text.encode("utf-8"),
                    ManagedFormat.JSON,
                    "mcpServers.super-brain",
                    js.slice_digest,
                ),
            ),
        )
        e2e.svc.apply_proposal(
            prop.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt,
                store_id,
                prop,
                action=ApprovalAction.APPLY,
                recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        obj = json.loads(p.read_text(encoding="utf-8"))
        obj["u1Keep"] = True
        p.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8", newline="\n")
        if inherit_dacl:
            subprocess.run(["icacls", str(p), "/inheritance:e"], check=True, capture_output=True)
        else:
            grant(p, _AUTH_USERS_SID, _FILE_GENERIC_READ)
        pre_acl = e2e.os_.permissions.file_acl(p) or ""
        assert pre_acl
        if inherit_dacl:
            assert pre_acl.startswith("D:AI") and ";ID;" in pre_acl
        plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
        rb = _sign_proposal_msg(
            e2e.rt,
            store_id,
            e2e.svc.get_proposal(prop.proposal_id),
            action=ApprovalAction.ROLLBACK,
            recovery_scope=RecoveryScope.ROLLBACK,
            target_files=plan.target_files,
            resource_digests=plan.resource_digests,
        )
        # Simulate 8db79cc: harden bak while journal remains PLANNED.
        def _harden_then_crash(src: Path, dst: Path) -> None:
            real_publish(src, dst)
            if src == p and dst.name.startswith("rb-bak-"):
                real_secure(dst)
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "8db79cc crash after secure before ORIGINAL_MOVED")

        monkeypatch.setattr(e2e.os_.publisher, "publish", _harden_then_crash)
        with pytest.raises(BrainError):
            e2e.svc.rollback_applied_proposal(
                prop.proposal_id,
                approval=rb,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                plan=plan,
            )
        monkeypatch.undo()
        assert not p.exists()
        return prop.proposal_id, p, pre_acl

    # R16 F1: recovering hardened v3 PLANNED bak (explicit & inherited D:AI) restores checkout pre-staging DACL.
    pid_exp, p_exp, acl_exp = _seed_v3_hardened_planned("R16_EXP", False)
    pid_inh, p_inh, acl_inh = _seed_v3_hardened_planned("R16_INH", True)

    # R16 F4 (part A): mark_published detects swap / in-place edit / bak corruption after planner before restoring ACL.
    def _seed_mark_published(tag: str) -> tuple[str, Path, Path, str]:
        sl = e2e.checkout / f"{tag}.json"
        u0 = json.dumps({"theme": "dark", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
        sl.write_text(u0, encoding="utf-8", newline="\n")
        real_secure(sl)
        grant(sl, _USERS_SID, _FILE_GENERIC_READ)
        js = merge_json_keys(
            u0, key_path=("mcpServers", "super-brain"), value={"command": "brain-mcp"}, expected_slice_digest=None
        )
        prop = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=tag,
            resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(
                    e2e.checkout, tag + ".json", js.updated_text.encode("utf-8"),
                    ManagedFormat.JSON, "mcpServers.super-brain", js.slice_digest,
                ),
            ),
        )
        e2e.svc.apply_proposal(
            prop.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt, store_id, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        obj = json.loads(sl.read_text(encoding="utf-8"))
        obj["u1Keep"] = True
        sl.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8", newline="\n")
        plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
        rb = _sign_proposal_msg(
            e2e.rt, store_id, e2e.svc.get_proposal(prop.proposal_id),
            action=ApprovalAction.ROLLBACK, recovery_scope=RecoveryScope.ROLLBACK,
            target_files=plan.target_files, resource_digests=plan.resource_digests,
        )
        bak_seen: list[Path] = []
        orig_u = e2e.proposals.update_journal

        def _crash_after_rep_pub(j: ApplyJournal) -> ApplyJournal:
            if j.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash mark_published before journal update")
            return orig_u(j)

        def _track_sec(p: Path) -> None:
            if p.name.startswith("rb-bak-"):
                bak_seen.append(p)
            real_secure(p)

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_after_rep_pub)
        monkeypatch.setattr(e2e.os_.permissions, "secure_file", _track_sec)
        with pytest.raises(BrainError):
            e2e.svc.rollback_applied_proposal(
                prop.proposal_id,
                approval=rb,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                plan=plan,
            )
        monkeypatch.undo()
        assert bak_seen and sl.exists()
        return prop.proposal_id, sl, bak_seen[0], sl.read_bytes().decode("utf-8")

    pid_mp_id, sl_mp_id, bak_mp_id, text_mp_id = _seed_mark_published("R16_MP_ID")
    pid_mp_bytes, sl_mp_bytes, bak_mp_bytes, text_mp_bytes = _seed_mark_published("R16_MP_BYTES")
    pid_mp_bak, sl_mp_bak, bak_mp_bak, _ = _seed_mark_published("R16_MP_BAK")

    # R16 F4 (part B, sibling in _review_apply_rollback_int): noop_restored checks identity right before ACL restore.
    raw_nr = e2e.checkout / "R16_NOOP_RESTORED.md"
    raw_nr.write_bytes(b"U0 nr\n")
    real_secure(raw_nr)
    grant(raw_nr, _USERS_SID, _FILE_GENERIC_READ)
    prop_nr = e2e.svc.create_proposal(
        owner_id=OWNER, kind="bootstrap", reason="r16-nr", resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, "R16_NOOP_RESTORED.md", b"U1 nr\n", ManagedFormat.RAW, "r1"),),
    )

    def _crash_rep_pub_nr(src: Path, dst: Path) -> None:
        if dst == raw_nr:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "interrupt after moving original to bak")
        real_pub_nr(src, dst)

    monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _crash_rep_pub_nr)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop_nr.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt,
                store_id,
                prop_nr,
                action=ApprovalAction.APPLY,
                recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
    monkeypatch.undo()
    jid_nr = e2e.svc.get_proposal(prop_nr.proposal_id).active_journal_id or ""
    # Move journal into ORIGINAL_MOVED with restored original bytes+id, then swap raw_nr AFTER planner runs!
    orig_u_nr = e2e.proposals.update_journal

    def _crash_nr_cp(name: str) -> None:
        if name == "rollback.after_restore_last_original":
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash")

    monkeypatch.setattr("superbrain.application._review_apply_rollback_int.crashpoint", _crash_nr_cp)
    # Force crash after ORIGINAL_MOVED replacement restored in publish_no_replace? Restore happens before RESTORED:
    bak_nr = Path(e2e.svc.get_journal(jid_nr).files[0].backup_path or "")

    def _crash_after_restore_save(j: ApplyJournal) -> ApplyJournal:
        if j.files[0].phase is FileJournalPhase.RESTORED:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop right at noop_restored window")
        return orig_u_nr(j)

    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_after_restore_save)
    with pytest.raises(BrainError):
        e2e.svc.rollback_interrupted_journal(jid_nr)
    monkeypatch.undo()
    assert raw_nr.exists() and not bak_nr.exists()

    # R16 F3: multi-file ROLLING_BACK where entry 0 moved rb-bak-0 (PLANNED) and entry 1 triggers conflict/startup stop.
    def _seed_multifile_moved_0(tag: str) -> tuple[str, Path, Path]:
        f0 = e2e.checkout / f"{tag}_0.json"
        f1 = e2e.checkout / f"{tag}_1.md"
        u0 = json.dumps({"theme": "dark", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
        f0.write_text(u0, encoding="utf-8", newline="\n")
        real_secure(f0)
        grant(f0, _USERS_SID, _FILE_GENERIC_READ)
        f1.write_bytes(b"U0 f1\n")
        real_secure(f1)
        grant(f1, _USERS_SID, _FILE_GENERIC_READ)
        js = merge_json_keys(
            u0, key_path=("mcpServers", "super-brain"), value={"command": "brain-mcp"}, expected_slice_digest=None
        )
        prop = e2e.svc.create_proposal(
            owner_id=OWNER, kind="bootstrap", reason=tag, resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(
                    e2e.checkout, f"{tag}_0.json", js.updated_text.encode("utf-8"),
                    ManagedFormat.JSON, "mcpServers.super-brain", js.slice_digest,
                ),
                TargetWriteInput(e2e.checkout, f"{tag}_1.md", b"U1 f1\n", ManagedFormat.RAW, "r2"),
            ),
        )
        e2e.svc.apply_proposal(
            prop.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt, store_id, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        obj = json.loads(f0.read_text(encoding="utf-8"))
        obj["u1Keep"] = True
        f0.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8", newline="\n")
        plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
        rb = _sign_proposal_msg(
            e2e.rt, store_id, e2e.svc.get_proposal(prop.proposal_id),
            action=ApprovalAction.ROLLBACK, recovery_scope=RecoveryScope.ROLLBACK,
            target_files=plan.target_files, resource_digests=plan.resource_digests,
        )
        bak0: list[Path] = []

        def _crash_after_f0_move(src: Path, dst: Path) -> None:
            real_publish(src, dst)
            if src == f0 and dst.name == "rb-bak-0":
                bak0.append(dst)
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash after entry 0 moved, still PLANNED")

        monkeypatch.setattr(e2e.os_.publisher, "publish", _crash_after_f0_move)
        with pytest.raises(BrainError):
            e2e.svc.rollback_applied_proposal(
                prop.proposal_id,
                approval=rb,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                plan=plan,
            )
        monkeypatch.undo()
        assert bak0 and bak0[0].exists() and not f0.exists() and f1.exists()
        jid_m = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
        assert e2e.svc.get_journal(jid_m).files[0].backup_path is None
        return prop.proposal_id, bak0[0], f1

    pid_plan_err, bak_pe, f1_pe = _seed_multifile_moved_0("R16_PLANERR")
    f1_pe.write_bytes(b"externally edited sibling 1\n")  # forces planner conflict on entry 1!

    # Test F4 target swaps right after planner runs (spy verify_active_grant -> tamper after planning):
    restored_acl_paths: list[Path] = []

    def _spy_restore_acl(p: Path, acl: str | None) -> None:
        restored_acl_paths.append(p)
        real_restore_acl(p, acl)

    def _swap_same_bytes(p: Path, txt: str) -> None:
        tmp_s = p.with_suffix(".swap")
        tmp_s.write_text(txt, encoding="utf-8", newline="\n")
        os.replace(tmp_s, p)

    # F4 case 4a/4b/4c via run_applied_rollback_entries with tamper inside first check_q25_fn (after planner!):
    for pid_c, action_fn, sl_c in (
        (pid_mp_id, lambda: _swap_same_bytes(sl_mp_id, text_mp_id), sl_mp_id),
        (pid_mp_bytes, lambda: sl_mp_bytes.write_text('{"tampered":true}\n', encoding="utf-8"), sl_mp_bytes),
        (pid_mp_bak, lambda: real_secure(bak_mp_bak) or bak_mp_bak.write_bytes(b"corrupt bak"), sl_mp_bak),
    ):
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _spy_restore_acl)
        restored_acl_paths.clear()
        tampered = [False]

        def _tamper_after_plan(_r: Path, _rel: str, fn: Any = action_fn, flag: list[bool] = tampered) -> str:
            if not flag[0]:
                flag[0] = True
                fn()
            return ""

        j_c = e2e.proposals.get_journal(e2e.proposals.get_proposal(pid_c).active_journal_id or "")
        with pytest.raises(BrainError):
            run_applied_rollback_entries(
                e2e.proposals, e2e.authority, e2e.os_,
                prop=e2e.proposals.get_proposal(pid_c), journal=j_c,
                grant=e2e.authority.recovery_grant(j_c.grant_id),
                done_utc_fn=_done_utc, check_q25_fn=_tamper_after_plan, emit_crashpoints=False, resume=True,
            )
        monkeypatch.undo()
        assert sl_c not in restored_acl_paths, "executor must not restore ACL after post-planner swap"
        j_ca = e2e.proposals.get_journal(j_c.journal_id)
        assert j_ca.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_ca.files[0].phase is FileJournalPhase.CONFLICT
        if pid_c == pid_mp_bak:
            assert j_ca.files[0].backup_path is None
        else:
            expected_bak = bak_mp_id if pid_c == pid_mp_id else bak_mp_bytes
            assert j_ca.files[0].backup_path == str(expected_bak)

    # F4 case 4d (sibling noop_restored swap right after planner):
    monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _spy_restore_acl)
    restored_acl_paths.clear()
    swapped_nr = [False]

    def _swap_nr(_r: Path, _rel: str) -> str:
        # _plan_interrupted_entry calls check_q25_fn once (planning), then loop calls once (executor).
        if swapped_nr[0]:
            _swap_same_bytes(raw_nr, "U0 nr\n")
        swapped_nr[0] = True
        return ""

    with pytest.raises(BrainError):
        execute_interrupted_rollback(
            e2e.proposals, e2e.authority, e2e.os_,
            now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid_nr, check_q25_fn=_swap_nr,
        )
    monkeypatch.undo()
    assert raw_nr not in restored_acl_paths
    assert e2e.proposals.get_proposal(prop_nr.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED

    # Run full startup reconcile on e2e: recovers F1 explicit + D:AI checkout DACLs & closes R16_PLANERR with bak0!
    rep_main = reconcile_and_classify_journals(
        e2e.proposals, e2e.authority, e2e.os_,
        data_root=e2e.root, home_dir=e2e.home, config_merger=SharedConfigMergerAdapter(),
    )
    assert rep_main.recovery_required_journals == 3  # R16_EXP, R16_INH, R16_PLANERR
    for pid_h, p_h, exp_acl in ((pid_exp, p_exp, acl_exp), (pid_inh, p_inh, acl_inh)):
        assert e2e.proposals.get_proposal(pid_h).status is ProposalStatus.RECOVERY_REQUIRED
        assert p_h.exists() and e2e.os_.permissions.file_acl(p_h) == exp_acl
        jid_h = e2e.proposals.get_proposal(pid_h).active_journal_id or ""
        assert e2e.proposals.get_journal(jid_h).files[0].backup_path is None
    j_pe_after = e2e.proposals.get_journal(e2e.proposals.get_proposal(pid_plan_err).active_journal_id or "")
    assert j_pe_after.status is ProposalStatus.RECOVERY_REQUIRED
    assert j_pe_after.files[0].backup_path == str(bak_pe)

    # F3 startup paths (without reaching executor): ended grant (trust_reset), trust_generation mismatch, missing grant!
    e2e.rt.close()
    for mode_f3 in ("ended_grant", "trust_mismatch", "missing_grant"):
        sub_r = e2e.root.parent / f"r16_f3_{mode_f3}"
        rt_f3 = open_kernel_job_runtime(sub_r, e2e.os_, role=f"f3-{mode_f3}")
        try:
            props_f3 = StoreProposalAdapter(rt_f3.store, e2e.os_)
            auth_f3 = PolicyApplyAuthority(rt_f3.policy)
            svc_f3 = ReviewApplyService(
                props_f3,
                auth_f3,
                e2e.os_,
                data_root=sub_r,
                home_dir=e2e.home,
                config_merger=SharedConfigMergerAdapter(),
            )
            signer_f3 = rt_f3.policy.enroll_first_signer(_ssh_signer_key(OWNER)[1])
            fp_f3 = e2e.checkout / f"F3_{mode_f3}.json"
            u0 = json.dumps({"theme": "dark", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
            fp_f3.write_text(u0, encoding="utf-8", newline="\n")
            real_secure(fp_f3)
            grant(fp_f3, _USERS_SID, _FILE_GENERIC_READ)
            js_f3 = merge_json_keys(
                u0, key_path=("mcpServers", "super-brain"), value={"command": "brain-mcp"}, expected_slice_digest=None
            )
            p_f3 = svc_f3.create_proposal(
                owner_id=OWNER, kind="bootstrap", reason=mode_f3, resources=(RiskResource("c2"),),
                targets=(
                    TargetWriteInput(
                        e2e.checkout, fp_f3.name, js_f3.updated_text.encode("utf-8"),
                        ManagedFormat.JSON, "mcpServers.super-brain", js_f3.slice_digest,
                    ),
                ),
            )
            svc_f3.apply_proposal(
                p_f3.proposal_id,
                approval=_sign_proposal_msg(
                    rt_f3, rt_f3.store.store_id, p_f3,
                    action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=signer_f3.signer_id, channel=ApprovalChannel.SSH_KEY,
            )
            obj3 = json.loads(fp_f3.read_text(encoding="utf-8"))
            obj3["u1Keep"] = True
            fp_f3.write_text(json.dumps(obj3, indent=2) + "\n", encoding="utf-8", newline="\n")
            plan3 = svc_f3.plan_rollback_targets(p_f3.proposal_id)
            rb3 = _sign_proposal_msg(
                rt_f3, rt_f3.store.store_id, svc_f3.get_proposal(p_f3.proposal_id),
                action=ApprovalAction.ROLLBACK, recovery_scope=RecoveryScope.ROLLBACK,
                target_files=plan3.target_files, resource_digests=plan3.resource_digests,
            )
            bak3_paths: list[Path] = []

            def _move_crash3(
                src: Path,
                dst: Path,
                target_p: Path = fp_f3,
                baks: list[Path] = bak3_paths,
            ) -> None:
                real_publish(src, dst)
                if src == target_p and dst.name == "rb-bak-0":
                    baks.append(dst)
                    raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash PLANNED after move")

            monkeypatch.setattr(e2e.os_.publisher, "publish", _move_crash3)
            with pytest.raises(BrainError):
                svc_f3.rollback_applied_proposal(
                    p_f3.proposal_id,
                    approval=rb3,
                    signer_id=signer_f3.signer_id,
                    channel=ApprovalChannel.SSH_KEY,
                    plan=plan3,
                )
            monkeypatch.undo()
            assert bak3_paths and bak3_paths[0].exists() and not fp_f3.exists()
            jid3 = svc_f3.get_proposal(p_f3.proposal_id).active_journal_id or ""
            gid3 = svc_f3.get_journal(jid3).grant_id
            if mode_f3 == "ended_grant":
                auth_f3.end_recovery_grant(grant_id=gid3, reason="trust_reset", final_status="recovery_required")
            elif mode_f3 == "trust_mismatch":
                rt_f3.policy._db.execute("UPDATE trust SET generation = generation + 1 WHERE id = 1")
                rt_f3.policy._db.commit()
            else:
                rt_f3.policy._db.execute("DELETE FROM recovery_grant WHERE grant_id = ?", (gid3,))
                rt_f3.policy._db.commit()

            rep3 = reconcile_and_classify_journals(
                props_f3,
                auth_f3,
                e2e.os_,
                data_root=sub_r,
                home_dir=e2e.home,
                config_merger=SharedConfigMergerAdapter(),
            )
            assert rep3.recovery_required_journals == 1, mode_f3
            j3_after = props_f3.get_journal(jid3)
            assert j3_after.status is ProposalStatus.RECOVERY_REQUIRED, mode_f3
            assert j3_after.files[0].backup_path == str(bak3_paths[0]), mode_f3
        finally:
            rt_f3.close()


def _r18_seed_hardened_planned(
    ctx: E2ECtx,
    monkeypatch: pytest.MonkeyPatch,
    tag: str,
    *,
    svc: ReviewApplyService | None = None,
    rt: Any = None,
    signer: Any = None,
    rel_name: str | None = None,
) -> tuple[str, Path, Path, str]:
    svc_s = svc or ctx.svc
    rt_s = rt or ctx.rt
    signer_s = signer or ctx.signer
    real_publish = ctx.os_.publisher.publish
    real_secure = ctx.os_.permissions.secure_file
    rel = rel_name or f"{tag}.json"
    p = ctx.checkout / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    ctx.os_.permissions.secure_directory(p.parent)
    u0 = json.dumps({"theme": "dark", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
    p.write_text(u0, encoding="utf-8", newline="\n")
    real_secure(p)
    grant(p, _USERS_SID, _FILE_GENERIC_READ)
    js = merge_json_keys(
        u0, key_path=("mcpServers", "super-brain"), value={"command": "brain-mcp"}, expected_slice_digest=None
    )
    prop = svc_s.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason=tag,
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(
                ctx.checkout,
                rel,
                js.updated_text.encode("utf-8"),
                ManagedFormat.JSON,
                "mcpServers.super-brain",
                js.slice_digest,
            ),
        ),
    )
    svc_s.apply_proposal(
        prop.proposal_id,
        approval=_sign_proposal_msg(
            rt_s,
            rt_s.store.store_id,
            prop,
            action=ApprovalAction.APPLY,
            recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
        ),
        signer_id=signer_s.signer_id,
        channel=ApprovalChannel.SSH_KEY,
    )
    obj = json.loads(p.read_text(encoding="utf-8"))
    obj["u1Keep"] = True
    p.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8", newline="\n")
    grant(p, _AUTH_USERS_SID, _FILE_GENERIC_READ)
    pre_acl = ctx.os_.permissions.file_acl(p) or ""
    plan = svc_s.plan_rollback_targets(prop.proposal_id)
    rb = _sign_proposal_msg(
        rt_s,
        rt_s.store.store_id,
        svc_s.get_proposal(prop.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan.target_files,
        resource_digests=plan.resource_digests,
    )
    baks: list[Path] = []

    def _harden_crash(src: Path, dst: Path) -> None:
        real_publish(src, dst)
        if src == p and dst.name.startswith("rb-bak-"):
            real_secure(dst)
            baks.append(dst)
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash hardened PLANNED")

    monkeypatch.setattr(ctx.os_.publisher, "publish", _harden_crash)
    with pytest.raises(BrainError):
        svc_s.rollback_applied_proposal(
            prop.proposal_id,
            approval=rb,
            signer_id=signer_s.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan,
        )
    monkeypatch.undo()
    assert baks and baks[0].exists() and not p.exists()
    return prop.proposal_id, p, baks[0], pre_acl


def _r18_swap_same_bytes(path: Path, text: str) -> None:
    tmp_sw = path.with_name(f"{path.name}.sw")
    tmp_sw.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp_sw, path)


@_WINDOWS_ONLY
@pytest.mark.parametrize(
    "case",
    [
        "probe_err_refuses_rename",
        "acl_err_compensates_to_bak",
        "post_rename_sync_io_error",
        "posix_link_partial_leaves_both",
        "post_rename_stat_error",
        "double_failure_compensate_move",
        "compensate_refused_on_target_swap",
    ],
)
def test_windows_r18_f1_probe_acl_and_post_rename_revert_errors(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R18-02 / R17 F1: probe, post-rename publish, stat, and compensating revert errors preserve intent safely."""
    from superbrain.ports.os import PermissionProblem, PhysicalObjectId

    real_obj_problems = e2e.os_.permissions.object_problems
    real_restore_acl = e2e.os_.permissions.restore_file_acl
    real_pub_nr = cast(NoReplacePublisher, e2e.os_.publisher).publish_no_replace
    assert e2e.os_.physical is not None
    real_stat = e2e.os_.physical.stat_physical_identity

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    pid, p_tgt, bak, pre_acl = _r18_seed_hardened_planned(e2e, monkeypatch, f"R18_F1_{case}")
    jid = e2e.svc.get_proposal(pid).active_journal_id or ""
    j_in = e2e.proposals.get_journal(jid)
    swapped_marker = p_tgt.parent / f"attacker_{case}.json"

    if case == "probe_err_refuses_rename":
        def _probe_err(path: Path) -> list[PermissionProblem]:
            if path == bak:
                raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "probe io failure")
            return real_obj_problems(path)

        monkeypatch.setattr(e2e.os_.permissions, "object_problems", _probe_err)
    elif case == "acl_err_compensates_to_bak":
        def _acl_fail(path: Path, acl: str | None) -> None:
            if path == p_tgt:
                raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "acl write denied")
            real_restore_acl(path, acl)

        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _acl_fail)
    elif case == "post_rename_sync_io_error":
        def _sync_err_after_move(src: Path, dst: Path) -> None:
            real_pub_nr(src, dst)
            if src == bak and dst == p_tgt:
                raise BrainError(ErrorCode.IO_ERROR, "sync failed after rename")

        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _sync_err_after_move)
    elif case == "posix_link_partial_leaves_both":
        def _link_without_unlink(src: Path, dst: Path) -> None:
            if src == bak and dst == p_tgt:
                os.link(src, dst)
                raise OSError("unlink failed after hardlink")
            real_pub_nr(src, dst)

        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _link_without_unlink)
    elif case == "post_rename_stat_error":
        moved_flag = [False]

        def _move_then_err(src: Path, dst: Path) -> None:
            real_pub_nr(src, dst)
            if src == bak and dst == p_tgt:
                moved_flag[0] = True
                raise BrainError(ErrorCode.IO_ERROR, "sync failed after rename")

        def _stat_err(path: Path) -> PhysicalObjectId | None:
            if moved_flag[0] and path == p_tgt:
                raise OSError("transient stat error after rename")
            return real_stat(path)

        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _move_then_err)
        monkeypatch.setattr(e2e.os_.physical, "stat_physical_identity", _stat_err)
    elif case == "double_failure_compensate_move":
        def _acl_then_comp_err(path: Path, acl: str | None) -> None:
            if path == p_tgt:
                raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "acl write denied")
            real_restore_acl(path, acl)

        def _comp_fail(src: Path, dst: Path) -> None:
            if src == p_tgt and dst == bak:
                raise BrainError(ErrorCode.IO_ERROR, "compensating move denied")
            real_pub_nr(src, dst)

        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _acl_then_comp_err)
        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _comp_fail)
    else:  # compensate_refused_on_target_swap
        comp_calls: list[tuple[Path, Path]] = []

        def _acl_swap_tgt(path: Path, acl: str | None) -> None:
            if path == p_tgt:
                _r18_swap_same_bytes(p_tgt, p_tgt.read_text(encoding="utf-8"))
                swapped_marker.write_bytes(b"swapped")
                raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "acl write denied after swap")
            real_restore_acl(path, acl)

        def _spy_comp(src: Path, dst: Path) -> None:
            if src == p_tgt and dst == bak:
                comp_calls.append((src, dst))
            real_pub_nr(src, dst)

        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _acl_swap_tgt)
        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _spy_comp)

    with pytest.raises(BrainError) as exc:
        run_applied_rollback_entries(
            e2e.proposals,
            e2e.authority,
            e2e.os_,
            prop=e2e.proposals.get_proposal(pid),
            journal=j_in,
            grant=e2e.authority.recovery_grant(j_in.grant_id),
            done_utc_fn=_done_utc,
            check_q25_fn=None,
            emit_crashpoints=False,
            resume=True,
        )
    monkeypatch.undo()

    j_mid = e2e.svc.get_journal(jid)
    if case in ("probe_err_refuses_rename", "acl_err_compensates_to_bak"):
        assert exc.value.code is ErrorCode.INSECURE_PERMISSIONS
        assert bak.exists() and not p_tgt.exists()
        assert j_mid.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_mid.files[0].phase is FileJournalPhase.CONFLICT
        assert j_mid.files[0].backup_path == str(bak)
        return

    assert j_mid.status is ProposalStatus.ROLLING_BACK
    assert j_mid.files[0].phase is FileJournalPhase.PLANNED
    assert j_mid.files[0].backup_path == str(bak)
    assert e2e.authority.recovery_grant(j_mid.grant_id).state == "active"
    if case == "compensate_refused_on_target_swap":
        assert not bak.exists() and p_tgt.exists() and swapped_marker.exists()
        return

    rep = reconcile_and_classify_journals(
        e2e.proposals,
        e2e.authority,
        e2e.os_,
        data_root=e2e.root,
        home_dir=e2e.home,
        config_merger=SharedConfigMergerAdapter(),
    )
    assert rep.recovery_required_journals == 1
    assert p_tgt.exists() and not bak.exists()
    assert e2e.os_.permissions.file_acl(p_tgt) == pre_acl
    j_end = e2e.svc.get_journal(jid)
    assert j_end.status is ProposalStatus.RECOVERY_REQUIRED
    assert j_end.files[0].phase is FileJournalPhase.CONFLICT
    assert j_end.files[0].backup_path is None


@_WINDOWS_ONLY
@pytest.mark.parametrize(
    "case",
    [
        "startup_valid_grant",
        "retry_valid_grant",
        "startup_ended_grant",
        "startup_trust_mismatch",
        "startup_missing_grant",
        "startup_case93_main_store_restore",
        "retry_q25_denied",
        "retry_parent_dir_swapped",
        "retry_conflict_phase_ignored",
        "retry_acl_error_keeps_rolling_back",
    ],
)
def test_windows_r18_f1_interrupted_revert_authority_q25_and_parent_gates(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R18-01 / R17 F1: interrupted hardened revert enforces grant, Q25, parent pin, and phase before ACL write."""
    from superbrain.application._review_apply_ops import with_journal_entry

    real_restore_acl = e2e.os_.permissions.restore_file_acl

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    rel_name = "sub18/R18_PAR.json" if case == "retry_parent_dir_swapped" else f"R18_1C_{case}.json"
    pid, p_tgt, bak, pre_acl = _r18_seed_hardened_planned(e2e, monkeypatch, f"R18_1C_{case}", rel_name=rel_name)

    class _HardKill(BaseException):
        pass

    def _crash_in_restore_acl(path: Path, acl: str | None) -> None:
        if path == p_tgt:
            raise _HardKill("power loss after rename before acl restore")
        real_restore_acl(path, acl)

    monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _crash_in_restore_acl)
    jid = e2e.svc.get_proposal(pid).active_journal_id or ""
    j_in = e2e.proposals.get_journal(jid)
    with pytest.raises(_HardKill):
        run_applied_rollback_entries(
            e2e.proposals,
            e2e.authority,
            e2e.os_,
            prop=e2e.proposals.get_proposal(pid),
            journal=j_in,
            grant=e2e.authority.recovery_grant(j_in.grant_id),
            done_utc_fn=_done_utc,
            check_q25_fn=None,
            emit_crashpoints=False,
            resume=True,
        )
    monkeypatch.undo()
    assert p_tgt.exists() and not bak.exists() and not e2e.os_.permissions.object_problems(p_tgt)
    j_mid = e2e.svc.get_journal(jid)
    assert j_mid.status is ProposalStatus.ROLLING_BACK
    assert j_mid.files[0].phase is FileJournalPhase.PLANNED
    assert j_mid.files[0].backup_path == str(bak)

    if case == "startup_valid_grant":
        rep = reconcile_and_classify_journals(
            e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep.recovery_required_journals == 1
        assert e2e.os_.permissions.file_acl(p_tgt) == pre_acl
        j_a = e2e.svc.get_journal(jid)
        assert j_a.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_a.files[0].backup_path is None
        return

    if case == "retry_valid_grant":
        with pytest.raises(BrainError):
            run_applied_rollback_entries(
                e2e.proposals, e2e.authority, e2e.os_, prop=e2e.proposals.get_proposal(pid),
                journal=j_mid, grant=e2e.authority.recovery_grant(j_mid.grant_id),
                done_utc_fn=_done_utc, check_q25_fn=None, emit_crashpoints=False, resume=True,
            )
        assert e2e.os_.permissions.file_acl(p_tgt) == pre_acl
        j_a = e2e.svc.get_journal(jid)
        assert j_a.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_a.files[0].backup_path is None
        return

    acl_writes: list[Path] = []

    def _spy_restore(path: Path, acl: str | None) -> None:
        acl_writes.append(path)
        if case == "retry_acl_error_keeps_rolling_back" and path == p_tgt:
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "acl write denied during finish")
        real_restore_acl(path, acl)

    monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _spy_restore)
    if case == "startup_ended_grant":
        e2e.authority.end_recovery_grant(
            grant_id=j_mid.grant_id, reason="trust_reset", final_status="recovery_required"
        )
    elif case == "startup_trust_mismatch":
        e2e.rt.policy._db.execute("UPDATE trust SET generation = generation + 1 WHERE id = 1")
        e2e.rt.policy._db.commit()
    elif case == "startup_missing_grant":
        e2e.rt.policy._db.execute("DELETE FROM recovery_grant WHERE grant_id = ?", (j_mid.grant_id,))
        e2e.rt.policy._db.commit()
    elif case == "startup_case93_main_store_restore":
        store_id_saved = e2e.rt.store.store_id
        store_bak = create_store_backup(e2e.rt.store, e2e.os_, e2e.clock.now())
        e2e.authority.end_recovery_grant(
            grant_id=j_mid.grant_id, reason="journal_closed", final_status="recovery_required"
        )
        e2e.proposals.update_journal(
            ApplyJournal(
                journal_id=j_mid.journal_id,
                proposal_id=j_mid.proposal_id,
                direction=j_mid.direction,
                status=ProposalStatus.RECOVERY_REQUIRED,
                grant_id=j_mid.grant_id,
                staging_dir=j_mid.staging_dir,
                files=(with_journal_entry(j_mid.files[0], phase=FileJournalPhase.CONFLICT, backup_path=None),),
                created_at=j_mid.created_at,
                updated_at=_done_utc(),
            )
        )
        e2e.proposals.update_proposal_status(
            j_mid.proposal_id, ProposalStatus.RECOVERY_REQUIRED, active_journal_id=jid, updated_at=_done_utc()
        )
        dr = DataRoot.at(e2e.root)
        e2e.rt.close()
        with acquire_writer_unbumped(dr, e2e.os_) as lease:
            pol = PolicyStore.open(dr, lease, e2e.os_, migrations=KERNEL_POLICY_MIGRATIONS)
            try:
                restore_store(dr, lease, e2e.os_, store_bak, pol, e2e.clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
            finally:
                pol.close()
        rt2 = reopen_kernel_job_runtime(e2e.root, store_id_saved, e2e.os_)
        try:
            rep = reconcile_and_classify_journals(
                StoreProposalAdapter(rt2.store, e2e.os_),
                PolicyApplyAuthority(rt2.policy),
                e2e.os_,
                data_root=e2e.root,
                home_dir=e2e.home,
                config_merger=SharedConfigMergerAdapter(),
            )
            assert rep.recovery_required_journals == 1
        finally:
            rt2.close()
        monkeypatch.undo()
        assert p_tgt not in acl_writes
        assert not e2e.os_.permissions.object_problems(p_tgt)
        return

    if case.startswith("startup_"):
        import superbrain.application.journal_recovery as jr_mod

        rb_calls: list[str] = []
        orig_run_rb = run_applied_rollback_entries

        def _spy_run_rb(*args: Any, **kwargs: Any) -> ApplyJournal:
            rb_calls.append("called")
            return orig_run_rb(*args, **kwargs)

        monkeypatch.setattr(jr_mod, "run_applied_rollback_entries", _spy_run_rb)
        rep = reconcile_and_classify_journals(
            e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        monkeypatch.undo()
        assert rep.recovery_required_journals == 1
        assert not rb_calls
        assert p_tgt not in acl_writes
        assert not e2e.os_.permissions.object_problems(p_tgt)
        assert e2e.svc.get_journal(jid).status is ProposalStatus.RECOVERY_REQUIRED
        return

    q25_fn = None
    j_run = j_mid
    if case == "retry_q25_denied":
        def _q25_deny(_r: Path, _rel: str) -> str:
            raise BrainError(ErrorCode.UNSAFE_PATH, "q25 denied finish_hardened_revert")

        q25_fn = _q25_deny
    elif case == "retry_parent_dir_swapped":
        parent_dir = p_tgt.parent
        old_dir = parent_dir.with_name("sub18_old")
        parent_dir.rename(old_dir)
        parent_dir.mkdir()
        e2e.os_.permissions.secure_directory(parent_dir)
        os.link(old_dir / p_tgt.name, p_tgt)
    elif case == "retry_conflict_phase_ignored":
        j_run = e2e.proposals.update_journal(
            ApplyJournal(
                journal_id=j_mid.journal_id,
                proposal_id=j_mid.proposal_id,
                direction=j_mid.direction,
                status=ProposalStatus.ROLLING_BACK,
                grant_id=j_mid.grant_id,
                staging_dir=j_mid.staging_dir,
                files=(with_journal_entry(j_mid.files[0], phase=FileJournalPhase.CONFLICT),),
                created_at=j_mid.created_at,
                updated_at=_done_utc(),
            )
        )

    with pytest.raises(BrainError):
        run_applied_rollback_entries(
            e2e.proposals, e2e.authority, e2e.os_, prop=e2e.proposals.get_proposal(pid),
            journal=j_run, grant=e2e.authority.recovery_grant(j_run.grant_id),
            done_utc_fn=_done_utc, check_q25_fn=q25_fn, emit_crashpoints=False, resume=True,
        )
    monkeypatch.undo()
    j_after = e2e.svc.get_journal(jid)
    if case == "retry_acl_error_keeps_rolling_back":
        assert j_after.status is ProposalStatus.ROLLING_BACK
        assert j_after.files[0].phase is FileJournalPhase.PLANNED
        assert j_after.files[0].backup_path == str(bak)
        assert e2e.authority.recovery_grant(j_after.grant_id).state == "active"
    else:
        assert p_tgt not in acl_writes
        assert j_after.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_after.files[0].phase is FileJournalPhase.CONFLICT


@_WINDOWS_ONLY
@pytest.mark.parametrize(
    "case",
    [
        "self_conflict_records_verified_bak",
        "stat_oserror_isolated_with_sibling",
        "planner_rejects_same_bytes_wrong_id",
        "planner_rejects_link_at_bak",
        "planner_rejects_dir_at_bak",
        "executor_rejects_unverified_bak",
        "verified_move_revert_fail_rejects_unverified_bak",
    ],
)
def test_windows_r18_f3_backup_path_verification_and_stat_isolation(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R18-03 / R17 F3: only verified non-link, non-dir backups matching ID+digest are recorded in backup_path."""
    from superbrain.application._review_apply_acl import reconcile_unrecorded_backups
    from superbrain.application._review_apply_ops import verified_move_to_backup, with_journal_entry
    from superbrain.ports.os import PhysicalObjectId

    store_id = e2e.rt.store.store_id
    real_publish = e2e.os_.publisher.publish
    real_pub_nr = cast(NoReplacePublisher, e2e.os_.publisher).publish_no_replace
    assert e2e.os_.physical is not None
    real_stat = e2e.os_.physical.stat_physical_identity

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    def _seed_crashed_apply_planned(tag: str) -> tuple[str, Path, Path]:
        fp = e2e.checkout / f"{tag}.md"
        fp.write_bytes(b"U0 f3\n")
        prop = e2e.svc.create_proposal(
            owner_id=OWNER, kind="bootstrap", reason=tag, resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, fp.name, b"U1 f3\n", ManagedFormat.RAW, "r1"),),
        )
        baks: list[Path] = []

        def _crash(src: Path, dst: Path) -> None:
            real_publish(src, dst)
            if src == fp and dst.name == "bak-0":
                baks.append(dst)
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash PLANNED apply after move")

        monkeypatch.setattr(e2e.os_.publisher, "publish", _crash)
        with pytest.raises(BrainError):
            e2e.svc.apply_proposal(
                prop.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    prop,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        assert baks and baks[0].exists()
        return prop.proposal_id, fp, baks[0]

    def _q25_deny(_r: Path, _rel: str) -> str:
        raise BrainError(ErrorCode.UNSAFE_PATH, "Q25 denied")

    if case == "self_conflict_records_verified_bak":
        pid, _, bak = _seed_crashed_apply_planned("R18_F3_SELF")
        jid = e2e.svc.get_proposal(pid).active_journal_id or ""
        assert e2e.svc.get_journal(jid).files[0].backup_path is None
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc,
                journal_id=jid, check_q25_fn=_q25_deny,
            )
        j_after = e2e.svc.get_journal(jid)
        assert j_after.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_after.files[0].phase is FileJournalPhase.CONFLICT
        assert j_after.files[0].backup_path == str(bak)
        return

    if case == "stat_oserror_isolated_with_sibling":
        pid, _, bak0 = _seed_crashed_apply_planned("R18_F3_STAT")
        jid = e2e.svc.get_proposal(pid).active_journal_id or ""

        def _stat_err(path: Path) -> PhysicalObjectId | None:
            if path == bak0:
                raise OSError("transient stat error on bak-0")
            return real_stat(path)

        monkeypatch.setattr(e2e.os_.physical, "stat_physical_identity", _stat_err)
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc,
                journal_id=jid, check_q25_fn=_q25_deny,
            )
        monkeypatch.undo()
        j_after = e2e.svc.get_journal(jid)
        assert j_after.status is ProposalStatus.RECOVERY_REQUIRED
        assert e2e.authority.recovery_grant(j_after.grant_id).state == "ended"
        assert j_after.files[0].backup_path is None

        bak1 = bak0.parent / "bak-1"
        bak1.write_bytes(b"U0 f3\n")
        bak1_id = real_stat(bak1)
        assert bak1_id is not None
        e0 = with_journal_entry(j_after.files[0], phase=FileJournalPhase.PLANNED, backup_path=None)
        e1 = FileJournalEntry(
            normalized_rel_path="R18_F3_SIB.md", target_root=e0.target_root, managed_format=e0.managed_format,
            slice_id=e0.slice_id, original=FileOriginalState.PRESENT, phase=FileJournalPhase.CONFLICT,
            original_digest=e0.original_digest, original_physical_id=bak1_id.token(),
            replacement_digest=e0.replacement_digest, replacement_staging_path=str(bak0.parent / "rep-1"),
            backup_path=None, replacement_physical_id=None, parent_physical_id=None,
            original_mode=None, original_acl=None,
        )
        monkeypatch.setattr(e2e.os_.physical, "stat_physical_identity", _stat_err)
        rec = reconcile_unrecorded_backups(j_after, [e0, e1], e2e.os_)
        monkeypatch.undo()
        assert rec[0].backup_path is None
        assert rec[1].backup_path == str(bak1)
        return

    if case == "verified_move_revert_fail_rejects_unverified_bak":
        t_vm = e2e.checkout / "R18_VM.md"
        t_vm.write_bytes(b"U0 vm\n")
        t_id = real_stat(t_vm)
        assert t_id is not None
        e2e.os_.permissions.secure_file(t_vm)
        bak_vm = e2e.root / "vm_bak_0"

        def _swap_and_fail(src: Path, dst: Path) -> None:
            real_publish(src, dst)
            if dst == bak_vm:
                _r18_swap_same_bytes(bak_vm, "U0 vm\n")

        def _fail_rev(src: Path, dst: Path) -> None:
            if (src == bak_vm and dst == t_vm) or (src == bak_ok and dst == t_ok):
                raise BrainError(ErrorCode.IO_ERROR, "revert blocked")
            real_pub_nr(src, dst)

        t_ok = e2e.checkout / "R18_VM_OK.md"
        t_ok.write_bytes(b"U0 vm ok\n")
        ok_id = real_stat(t_ok)
        assert ok_id is not None
        bak_ok = e2e.root / "vm_bak_ok"

        monkeypatch.setattr(e2e.os_.publisher, "publish", _swap_and_fail)
        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _fail_rev)
        ok_bad, kept_bad = verified_move_to_backup(
            e2e.os_,
            tgt=t_vm,
            bak=bak_vm,
            expected_digest=digest_bytes(b"U0 vm\n"),
            expected_physical_id=t_id.token(),
        )
        monkeypatch.undo()
        assert not ok_bad and kept_bad is None

        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _fail_rev)
        # Positive twin: verified file kept after ACL mismatch -> returns str(bak_ok)
        ok_acl, kept_acl = verified_move_to_backup(
            e2e.os_, tgt=t_ok, bak=bak_ok, expected_digest=digest_bytes(b"U0 vm ok\n"),
            expected_physical_id=ok_id.token(), expected_acl="D:P(A;;FA;;;SY)",
        )
        monkeypatch.undo()
        assert not ok_acl and kept_acl == str(bak_ok)
        return

    # Applied-rollback PLANNED with backup_path=None & unverified candidate rb-bak-0
    f_rb = e2e.checkout / f"R18_F3_{case}.md"
    f_rb.write_bytes(b"U0 f3rb\n")
    prop_rb = e2e.svc.create_proposal(
        owner_id=OWNER, kind="bootstrap", reason=case, resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, f_rb.name, b"U1 f3rb\n", ManagedFormat.RAW, "r1"),),
    )
    e2e.svc.apply_proposal(
        prop_rb.proposal_id,
        approval=_sign_proposal_msg(
            e2e.rt, store_id, prop_rb, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
        ),
        signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY,
    )
    plan_rb = e2e.svc.plan_rollback_targets(prop_rb.proposal_id)
    rb_msg = _sign_proposal_msg(
        e2e.rt, store_id, e2e.svc.get_proposal(prop_rb.proposal_id),
        action=ApprovalAction.ROLLBACK, recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan_rb.target_files, resource_digests=plan_rb.resource_digests,
    )
    bak_cands: list[Path] = []

    def _crash_move(src: Path, dst: Path) -> None:
        real_publish(src, dst)
        if src == f_rb and dst.name == "rb-bak-0":
            bak_cands.append(dst)
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash PLANNED after move")

    monkeypatch.setattr(e2e.os_.publisher, "publish", _crash_move)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            prop_rb.proposal_id, approval=rb_msg, signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY, plan=plan_rb,
        )
    monkeypatch.undo()
    jid_rb = e2e.svc.get_proposal(prop_rb.proposal_id).active_journal_id or ""
    bak_rb = bak_cands[0]
    assert e2e.svc.get_journal(jid_rb).files[0].backup_path is None

    q25_exec = None
    if case == "planner_rejects_same_bytes_wrong_id":
        _r18_swap_same_bytes(bak_rb, "U1 f3rb\n")
    elif case == "planner_rejects_link_at_bak":
        bak_rb.unlink()
        link_src = e2e.root / f"link_src_{case}"
        link_src.mkdir()
        subprocess.run(["cmd", "/c", "mklink", "/J", str(bak_rb), str(link_src)], check=True, capture_output=True)
    elif case == "planner_rejects_dir_at_bak":
        bak_rb.unlink()
        bak_rb.mkdir()
    else:  # executor_rejects_unverified_bak
        def _swap_in_q25(_r: Path, _rel: str) -> str:
            _r18_swap_same_bytes(bak_rb, "U1 f3rb\n")
            return ""

        q25_exec = _swap_in_q25

    j_rb = e2e.proposals.get_journal(jid_rb)
    with pytest.raises(BrainError):
        run_applied_rollback_entries(
            e2e.proposals, e2e.authority, e2e.os_, prop=e2e.proposals.get_proposal(prop_rb.proposal_id),
            journal=j_rb, grant=e2e.authority.recovery_grant(j_rb.grant_id),
            done_utc_fn=_done_utc, check_q25_fn=q25_exec, emit_crashpoints=False, resume=True,
        )
    j_rb_after = e2e.svc.get_journal(jid_rb)
    assert j_rb_after.status is ProposalStatus.RECOVERY_REQUIRED
    assert j_rb_after.files[0].phase is FileJournalPhase.CONFLICT
    assert j_rb_after.files[0].backup_path is None


@_WINDOWS_ONLY
@pytest.mark.parametrize(
    "case",
    [
        "publish_only_orig_moved_tampered_bak",
        "mark_published_post_harden_target_swap",
        "mark_published_post_harden_parent_swap",
        "move_and_publish_post_harden_staging_swap",
        "publish_only_planned_post_harden_staging_swap",
        "publish_only_orig_moved_post_harden_staging_swap",
        "delete_only_post_harden_bak_swap",
        "int_rb_noop_untouched_bak_reappears",
        "int_rb_noop_deleted_hold_missing",
        "int_rb_hold_then_restore_post_move_bak_swap",
        "int_rb_hold_only_post_move_hold_swap",
        "int_rb_restore_bak_post_save_bak_swap",
        "continue_resume_published_post_harden_target_swap",
        "continue_post_harden_staging_swap",
    ],
)
def test_windows_r18_f4_executor_post_harden_and_post_move_rechecks(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R18-04 / R17 F4: executor re-verifies all dependent assets + parent dir after every intervening mutation."""
    from collections.abc import Callable

    from superbrain.application._review_apply_continue import continue_apply_journal_impl

    store_id = e2e.rt.store.store_id
    real_publish = e2e.os_.publisher.publish
    real_secure = e2e.os_.permissions.secure_file
    real_restore_acl = e2e.os_.permissions.restore_file_acl

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    def _seed_json_applied(tag: str, *, rel_name: str | None = None) -> tuple[str, Path, RollbackPlan, ApprovalMessage]:
        rel = rel_name or f"{tag}.json"
        fp = e2e.checkout / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        e2e.os_.permissions.secure_directory(fp.parent)
        u0 = json.dumps({"theme": "dark", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
        fp.write_text(u0, encoding="utf-8", newline="\n")
        real_secure(fp)
        grant(fp, _USERS_SID, _FILE_GENERIC_READ)
        js = merge_json_keys(
            u0, key_path=("mcpServers", "super-brain"), value={"command": "brain-mcp"}, expected_slice_digest=None
        )
        prop = e2e.svc.create_proposal(
            owner_id=OWNER, kind="bootstrap", reason=tag, resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(
                    e2e.checkout, rel, js.updated_text.encode("utf-8"), ManagedFormat.JSON,
                    "mcpServers.super-brain", js.slice_digest,
                ),
            ),
        )
        e2e.svc.apply_proposal(
            prop.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt, store_id, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
            ),
            signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY,
        )
        obj = json.loads(fp.read_text(encoding="utf-8"))
        obj["u1Keep"] = True
        fp.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8", newline="\n")
        plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
        rb = _sign_proposal_msg(
            e2e.rt, store_id, e2e.svc.get_proposal(prop.proposal_id),
            action=ApprovalAction.ROLLBACK, recovery_scope=RecoveryScope.ROLLBACK,
            target_files=plan.target_files, resource_digests=plan.resource_digests,
        )
        return prop.proposal_id, fp, plan, rb

    if case == "publish_only_orig_moved_tampered_bak":
        fp = e2e.checkout / "R18_4_OM.md"
        fp.write_bytes(b"U0 4om\n")
        prop = e2e.svc.create_proposal(
            owner_id=OWNER, kind="bootstrap", reason=case, resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, fp.name, b"U1 4om\n", ManagedFormat.RAW, "r1"),),
        )
        e2e.svc.apply_proposal(
            prop.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt, store_id, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
            ),
            signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY,
        )
        plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
        rb = _sign_proposal_msg(
            e2e.rt, store_id, e2e.svc.get_proposal(prop.proposal_id),
            action=ApprovalAction.ROLLBACK, recovery_scope=RecoveryScope.ROLLBACK,
            target_files=plan.target_files, resource_digests=plan.resource_digests,
        )
        orig_u: Callable[[ApplyJournal], ApplyJournal] = e2e.proposals.update_journal

        def _crash_om(j: ApplyJournal) -> ApplyJournal:
            saved = orig_u(j)
            if saved.direction is JournalDirection.ROLLBACK and saved.files[0].phase is FileJournalPhase.ORIGINAL_MOVED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop at ORIGINAL_MOVED")
            return saved

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_om)
        with pytest.raises(BrainError):
            e2e.svc.rollback_applied_proposal(
                prop.proposal_id, approval=rb, signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY, plan=plan,
            )
        monkeypatch.undo()
        jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
        bak = Path(e2e.svc.get_journal(jid).files[0].backup_path or "")

        secured_paths: list[Path] = []

        def _spy_sec(path: Path) -> None:
            secured_paths.append(path)
            real_secure(path)

        def _tamper_q25(_r: Path, _rel: str) -> str:
            bak.write_bytes(b"tampered after planner\n")
            return ""

        monkeypatch.setattr(e2e.os_.permissions, "secure_file", _spy_sec)
        with pytest.raises(BrainError):
            run_applied_rollback_entries(
                e2e.proposals, e2e.authority, e2e.os_, prop=e2e.proposals.get_proposal(prop.proposal_id),
                journal=e2e.proposals.get_journal(jid),
                grant=e2e.authority.recovery_grant(e2e.proposals.get_journal(jid).grant_id),
                done_utc_fn=_done_utc, check_q25_fn=_tamper_q25, emit_crashpoints=False, resume=True,
            )
        monkeypatch.undo()
        assert bak not in secured_paths
        assert not fp.exists()
        assert e2e.svc.get_proposal(prop.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
        return

    if case in ("mark_published_post_harden_target_swap", "mark_published_post_harden_parent_swap"):
        rel = "sub_mp/R18_MP.json" if case.endswith("parent_swap") else "R18_MP.json"
        pid, fp, plan, rb = _seed_json_applied(case, rel_name=rel)
        b_list: list[Path] = []
        orig_u = e2e.proposals.update_journal

        def _crash_mp(j: ApplyJournal) -> ApplyJournal:
            if j.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop right at mark_published")
            return orig_u(j)

        def _rec_bak(path: Path) -> None:
            if path.name.startswith("rb-bak-"):
                b_list.append(path)
            real_secure(path)

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_mp)
        monkeypatch.setattr(e2e.os_.permissions, "secure_file", _rec_bak)
        with pytest.raises(BrainError):
            e2e.svc.rollback_applied_proposal(
                pid, approval=rb, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan
            )
        monkeypatch.undo()
        jid = e2e.svc.get_proposal(pid).active_journal_id or ""
        text_mp = fp.read_text(encoding="utf-8")
        restored: list[Path] = []

        def _swap_during_sec(path: Path) -> None:
            real_secure(path)
            if b_list and path == b_list[0]:
                if case.endswith("target_swap"):
                    _r18_swap_same_bytes(fp, text_mp)
                else:
                    old_d = fp.parent.with_name("sub_mp_old")
                    fp.parent.rename(old_d)
                    fp.parent.mkdir()
                    e2e.os_.permissions.secure_directory(fp.parent)
                    os.link(old_d / fp.name, fp)

        def _spy_acl(path: Path, acl: str | None) -> None:
            restored.append(path)
            real_restore_acl(path, acl)

        monkeypatch.setattr(e2e.os_.permissions, "secure_file", _swap_during_sec)
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _spy_acl)
        with pytest.raises(BrainError):
            run_applied_rollback_entries(
                e2e.proposals, e2e.authority, e2e.os_, prop=e2e.proposals.get_proposal(pid),
                journal=e2e.proposals.get_journal(jid),
                grant=e2e.authority.recovery_grant(e2e.proposals.get_journal(jid).grant_id),
                done_utc_fn=_done_utc, check_q25_fn=None, emit_crashpoints=False, resume=True,
            )
        monkeypatch.undo()
        assert fp not in restored
        assert e2e.svc.get_proposal(pid).status is ProposalStatus.RECOVERY_REQUIRED
        return

    if case in (
        "move_and_publish_post_harden_staging_swap",
        "publish_only_planned_post_harden_staging_swap",
        "publish_only_orig_moved_post_harden_staging_swap",
    ):
        pid, fp, plan, rb = _seed_json_applied(case)
        if case == "publish_only_planned_post_harden_staging_swap":
            def _crash_planned(src: Path, dst: Path) -> None:
                real_publish(src, dst)
                if src == fp and dst.name == "rb-bak-0":
                    raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop PLANNED after move")

            monkeypatch.setattr(e2e.os_.publisher, "publish", _crash_planned)
            with pytest.raises(BrainError):
                e2e.svc.rollback_applied_proposal(
                    pid, approval=rb, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan
                )
            monkeypatch.undo()
        elif case == "publish_only_orig_moved_post_harden_staging_swap":
            orig_u = e2e.proposals.update_journal

            def _crash_om_s(j: ApplyJournal) -> ApplyJournal:
                saved = orig_u(j)
                if (
                    saved.direction is JournalDirection.ROLLBACK
                    and saved.files[0].phase is FileJournalPhase.ORIGINAL_MOVED
                ):
                    raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop ORIGINAL_MOVED")
                return saved

            monkeypatch.setattr(e2e.proposals, "update_journal", _crash_om_s)
            with pytest.raises(BrainError):
                e2e.svc.rollback_applied_proposal(
                    pid, approval=rb, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan
                )
            monkeypatch.undo()

        if case != "move_and_publish_post_harden_staging_swap":
            jid = e2e.svc.get_proposal(pid).active_journal_id or ""
            j_s = e2e.proposals.get_journal(jid)
            staged_p = Path(j_s.files[0].replacement_staging_path)
            staged_txt = staged_p.read_text(encoding="utf-8")

            def _swap_staged_on_sec(path: Path) -> None:
                real_secure(path)
                if path.name.startswith("rb-bak-"):
                    _r18_swap_same_bytes(staged_p, staged_txt)

            monkeypatch.setattr(e2e.os_.permissions, "secure_file", _swap_staged_on_sec)
            with pytest.raises(BrainError):
                run_applied_rollback_entries(
                    e2e.proposals, e2e.authority, e2e.os_, prop=e2e.proposals.get_proposal(pid),
                    journal=j_s, grant=e2e.authority.recovery_grant(j_s.grant_id),
                    done_utc_fn=_done_utc, check_q25_fn=None, emit_crashpoints=False, resume=True,
                )
            monkeypatch.undo()
            assert not fp.exists()
            assert e2e.svc.get_proposal(pid).status is ProposalStatus.RECOVERY_REQUIRED
            return

        def _swap_staged_fresh(path: Path) -> None:
            real_secure(path)
            if path.name.startswith("rb-bak-"):
                rep_p = path.with_name("rb-rep-0")
                _r18_swap_same_bytes(rep_p, rep_p.read_text(encoding="utf-8"))

        monkeypatch.setattr(e2e.os_.permissions, "secure_file", _swap_staged_fresh)
        with pytest.raises(BrainError):
            e2e.svc.rollback_applied_proposal(
                pid, approval=rb, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan
            )
        monkeypatch.undo()
        assert not fp.exists()
        assert e2e.svc.get_proposal(pid).status is ProposalStatus.RECOVERY_REQUIRED
        return

    if case == "delete_only_post_harden_bak_swap":
        fp_del = e2e.checkout / "R18_4_DEL.md"
        prop_del = e2e.svc.create_proposal(
            owner_id=OWNER, kind="bootstrap", reason=case, resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, fp_del.name, b"U1 4del\n", ManagedFormat.RAW, "r1"),),
        )
        e2e.svc.apply_proposal(
            prop_del.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt,
                store_id,
                prop_del,
                action=ApprovalAction.APPLY,
                recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            ),
            signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY,
        )
        plan_del = e2e.svc.plan_rollback_targets(prop_del.proposal_id)
        rb_del = _sign_proposal_msg(
            e2e.rt, store_id, e2e.svc.get_proposal(prop_del.proposal_id),
            action=ApprovalAction.ROLLBACK, recovery_scope=RecoveryScope.ROLLBACK,
            target_files=plan_del.target_files, resource_digests=plan_del.resource_digests,
        )

        def _tamper_bak_on_sec(path: Path) -> None:
            real_secure(path)
            if path.name.startswith("rb-bak-"):
                _r18_swap_same_bytes(path, "U1 4del\n")

        monkeypatch.setattr(e2e.os_.permissions, "secure_file", _tamper_bak_on_sec)
        with pytest.raises(BrainError):
            e2e.svc.rollback_applied_proposal(
                prop_del.proposal_id, approval=rb_del, signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY, plan=plan_del,
            )
        monkeypatch.undo()
        assert e2e.svc.get_proposal(prop_del.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
        return

    if case == "int_rb_noop_untouched_bak_reappears":
        fp = e2e.checkout / "R18_4_3C.md"
        fp.write_bytes(b"U0 43c\n")
        prop = e2e.svc.create_proposal(
            owner_id=OWNER, kind="bootstrap", reason=case, resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, fp.name, b"U1 43c\n", ManagedFormat.RAW, "r1"),),
        )

        def _fail_move(src: Path, dst: Path) -> None:
            if src == fp:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop at PLANNED untouched")
            real_publish(src, dst)

        monkeypatch.setattr(e2e.os_.publisher, "publish", _fail_move)
        with pytest.raises(BrainError):
            e2e.svc.apply_proposal(
                prop.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    prop,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
        j = e2e.svc.get_journal(jid)
        bak_re = Path(j.files[0].replacement_staging_path or j.staging_dir).parent / "bak-0"
        q_calls = [0]

        def _reappear(_r: Path, _rel: str) -> str:
            q_calls[0] += 1
            if q_calls[0] == 2:
                bak_re.write_bytes(b"reappeared bak-0")
            return ""

        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc,
                journal_id=jid, check_q25_fn=_reappear,
            )
        assert e2e.svc.get_proposal(prop.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
        return

    if case in ("int_rb_noop_deleted_hold_missing", "int_rb_hold_only_post_move_hold_swap"):
        fp = e2e.checkout / f"R18_4_{case}.md"
        prop = e2e.svc.create_proposal(
            owner_id=OWNER, kind="bootstrap", reason=case, resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, fp.name, b"U1 4new\n", ManagedFormat.RAW, "r1"),),
        )
        orig_u = e2e.proposals.update_journal

        def _crash_rep(j: ApplyJournal) -> ApplyJournal:
            saved = orig_u(j)
            if (
                saved.direction is JournalDirection.APPLY
                and saved.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
            ):
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop REPLACEMENT_PUBLISHED absent orig")
            return saved

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_rep)
        with pytest.raises(BrainError):
            e2e.svc.apply_proposal(
                prop.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    prop,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
        j = e2e.svc.get_journal(jid)
        hold_p = Path(j.files[0].replacement_staging_path or j.staging_dir).parent / "rb-hold-0"
        if case == "int_rb_hold_only_post_move_hold_swap":
            def _swap_hold_sec(path: Path) -> None:
                real_secure(path)
                if path == hold_p:
                    _r18_swap_same_bytes(hold_p, "U1 4new\n")

            monkeypatch.setattr(e2e.os_.permissions, "secure_file", _swap_hold_sec)
            with pytest.raises(BrainError):
                execute_interrupted_rollback(
                    e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
                )
            monkeypatch.undo()
            assert e2e.svc.get_proposal(prop.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
            return

        def _crash_del(j_rb: ApplyJournal) -> ApplyJournal:
            if j_rb.files[0].phase is FileJournalPhase.DELETED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop at noop_deleted")
            return orig_u(j_rb)

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_del)
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
            )
        monkeypatch.undo()
        assert hold_p.exists() and not fp.exists()
        q_d = [0]

        def _unlink_hold(_r: Path, _rel: str) -> str:
            q_d[0] += 1
            if q_d[0] == 2:
                hold_p.unlink()
            return ""

        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc,
                journal_id=jid, check_q25_fn=_unlink_hold,
            )
        assert e2e.svc.get_proposal(prop.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
        return

    if case == "int_rb_hold_then_restore_post_move_bak_swap":
        fp = e2e.checkout / "R18_4_HTR.md"
        fp.write_bytes(b"U0 htr\n")
        prop = e2e.svc.create_proposal(
            owner_id=OWNER, kind="bootstrap", reason=case, resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, fp.name, b"U1 htr\n", ManagedFormat.RAW, "r1"),),
        )
        orig_u = e2e.proposals.update_journal

        def _crash_pub(j: ApplyJournal) -> ApplyJournal:
            saved = orig_u(j)
            if (
                saved.direction is JournalDirection.APPLY
                and saved.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
            ):
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop at REPLACEMENT_PUBLISHED")
            return saved

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_pub)
        with pytest.raises(BrainError):
            e2e.svc.apply_proposal(
                prop.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    prop,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
        bak_p = Path(e2e.svc.get_journal(jid).files[0].backup_path or "")

        def _tamper_bak_on_hold_sec(path: Path) -> None:
            real_secure(path)
            if path.name.startswith("rb-hold-"):
                _r18_swap_same_bytes(bak_p, "U0 htr\n")

        monkeypatch.setattr(e2e.os_.permissions, "secure_file", _tamper_bak_on_hold_sec)
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
            )
        monkeypatch.undo()
        assert not fp.exists()
        assert e2e.svc.get_proposal(prop.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
        return

    if case == "int_rb_restore_bak_post_save_bak_swap":
        fp = e2e.checkout / "R18_4_RBAK.md"
        fp.write_bytes(b"U0 rbak\n")
        prop = e2e.svc.create_proposal(
            owner_id=OWNER, kind="bootstrap", reason=case, resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, fp.name, b"U1 rbak\n", ManagedFormat.RAW, "r1"),),
        )
        baks_rb: list[Path] = []

        def _crash_after_move(src: Path, dst: Path) -> None:
            real_publish(src, dst)
            if src == fp and dst.name == "bak-0":
                baks_rb.append(dst)
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop PLANNED after move")

        monkeypatch.setattr(e2e.os_.publisher, "publish", _crash_after_move)
        with pytest.raises(BrainError):
            e2e.svc.apply_proposal(
                prop.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    prop,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
        orig_u = e2e.proposals.update_journal

        def _swap_bak_on_save(j_rb: ApplyJournal) -> ApplyJournal:
            saved = orig_u(j_rb)
            if saved.files[0].phase is FileJournalPhase.ORIGINAL_MOVED:
                _r18_swap_same_bytes(baks_rb[0], "U0 rbak\n")
            return saved

        monkeypatch.setattr(e2e.proposals, "update_journal", _swap_bak_on_save)
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
            )
        monkeypatch.undo()
        assert not fp.exists()
        assert e2e.svc.get_proposal(prop.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
        return

    # Forward continue cases: continue_resume_published_post_harden_target_swap & continue_post_harden_staging_swap
    fp = e2e.checkout / f"R18_4_{case}.md"
    fp.write_bytes(b"U0 cont\n")
    prop = e2e.svc.create_proposal(
        owner_id=OWNER, kind="bootstrap", reason=case, resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, fp.name, b"U1 cont\n", ManagedFormat.RAW, "r1"),),
    )
    orig_u = e2e.proposals.update_journal

    def _crash_cont(j: ApplyJournal) -> ApplyJournal:
        saved = orig_u(j)
        if saved.files[0].phase is FileJournalPhase.ORIGINAL_MOVED:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop at ORIGINAL_MOVED for continue")
        return saved

    if case == "continue_resume_published_post_harden_target_swap":
        def _crash_after_pub(j: ApplyJournal) -> ApplyJournal:
            if j.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop before REPLACEMENT_PUBLISHED save")
            return orig_u(j)

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_after_pub)
    else:
        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_cont)

    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt, store_id, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
            ),
            signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY,
        )
    monkeypatch.undo()
    jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
    rep_p = Path(e2e.svc.get_journal(jid).files[0].replacement_staging_path)

    def _swap_on_bak_sec(path: Path) -> None:
        real_secure(path)
        if path.name.startswith("bak-"):
            if case == "continue_resume_published_post_harden_target_swap":
                _r18_swap_same_bytes(fp, "U1 cont\n")
            else:
                _r18_swap_same_bytes(rep_p, "U1 cont\n")

    monkeypatch.setattr(e2e.os_.permissions, "secure_file", _swap_on_bak_sec)
    with pytest.raises(BrainError):
        continue_apply_journal_impl(
            e2e.proposals, e2e.authority, e2e.os_, journal_id=jid,
            check_q25_fn=lambda _r, _rel: "", now_fn=_done_utc,
        )
    monkeypatch.undo()
    if case == "continue_post_harden_staging_swap":
        assert not fp.exists()
    assert e2e.svc.get_proposal(prop.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED


@_WINDOWS_ONLY
@pytest.mark.parametrize(
    "case",
    [
        "revert_post_intent_grant_ended",
        "revert_post_intent_parent_changed",
        "revert_post_intent_bak_swapped",
        "revert_post_publish_target_swapped",
        "revert_compensate_grant_ended",
        "hardlink_resume_after_checkout_acl_restored",
        "hardlink_crash_after_unlink_before_save",
        "hardlink_bak_replaced_before_unlink",
        "hardlink_unlink_oserror_keeps_rolling_back",
        "startup_ended_grant_clears_missing_planned_intent_backup_path",
    ],
)
def test_windows_r19_f1_post_intent_and_hardlink_cleanup_gates(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R19-01 / R19-02 / R19-03: post-intent re-checks, hardlink resume cleanup, and stale intent clearing."""
    from collections.abc import Callable

    real_pub_nr = cast(NoReplacePublisher, e2e.os_.publisher).publish_no_replace
    real_restore_acl = e2e.os_.permissions.restore_file_acl
    real_restore_mode = e2e.os_.permissions.restore_file_mode
    real_sync_dir = e2e.os_.publisher.sync_directory

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    rel_name = "sub19/R19_PAR.json" if case == "revert_post_intent_parent_changed" else f"R19_F1_{case}.json"
    pid, p_tgt, bak, pre_acl = _r18_seed_hardened_planned(e2e, monkeypatch, f"R19_F1_{case}", rel_name=rel_name)
    jid = e2e.svc.get_proposal(pid).active_journal_id or ""
    j_in = e2e.proposals.get_journal(jid)

    if case in (
        "revert_post_intent_grant_ended",
        "revert_post_intent_parent_changed",
        "revert_post_intent_bak_swapped",
    ):
        orig_u: Callable[[ApplyJournal], ApplyJournal] = e2e.proposals.update_journal
        pub_calls: list[tuple[Path, Path]] = []

        def _mutate_on_intent_save(j: ApplyJournal) -> ApplyJournal:
            saved = orig_u(j)
            if saved.files[0].phase is FileJournalPhase.PLANNED and saved.files[0].backup_path == str(bak):
                if case == "revert_post_intent_grant_ended":
                    e2e.authority.end_recovery_grant(
                        grant_id=saved.grant_id, reason="trust_reset", final_status="recovery_required"
                    )
                elif case == "revert_post_intent_parent_changed":
                    old_d = p_tgt.parent.with_name("sub19_old")
                    p_tgt.parent.rename(old_d)
                    p_tgt.parent.mkdir()
                    e2e.os_.permissions.secure_directory(p_tgt.parent)
                else:
                    _r18_swap_same_bytes(bak, bak.read_text(encoding="utf-8"))
            return saved

        def _spy_pub_nr(src: Path, dst: Path) -> None:
            if src == bak and dst == p_tgt:
                pub_calls.append((src, dst))
            real_pub_nr(src, dst)

        monkeypatch.setattr(e2e.proposals, "update_journal", _mutate_on_intent_save)
        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _spy_pub_nr)
        with pytest.raises(BrainError):
            run_applied_rollback_entries(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                prop=e2e.proposals.get_proposal(pid),
                journal=j_in,
                grant=e2e.authority.recovery_grant(j_in.grant_id),
                done_utc_fn=_done_utc,
                check_q25_fn=None,
                emit_crashpoints=False,
                resume=True,
            )
        monkeypatch.undo()
        assert not pub_calls
        assert not p_tgt.exists()
        j_after = e2e.svc.get_journal(jid)
        assert j_after.status is ProposalStatus.RECOVERY_REQUIRED
        if case == "revert_post_intent_bak_swapped":
            assert j_after.files[0].backup_path is None
        else:
            assert j_after.files[0].backup_path == str(bak)
        return

    if case == "revert_post_publish_target_swapped":
        perm_writes: list[Path] = []
        swapped_txt = bak.read_text(encoding="utf-8")

        def _swap_after_pub(src: Path, dst: Path) -> None:
            real_pub_nr(src, dst)
            if src == bak and dst == p_tgt:
                _r18_swap_same_bytes(p_tgt, swapped_txt)

        def _spy_mode(path: Path, mode: int | None) -> None:
            if path == p_tgt:
                perm_writes.append(path)
            real_restore_mode(path, mode)

        def _spy_acl(path: Path, acl: str | None) -> None:
            if path == p_tgt:
                perm_writes.append(path)
            real_restore_acl(path, acl)

        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _swap_after_pub)
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _spy_mode)
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _spy_acl)
        with pytest.raises(BrainError):
            run_applied_rollback_entries(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                prop=e2e.proposals.get_proposal(pid),
                journal=j_in,
                grant=e2e.authority.recovery_grant(j_in.grant_id),
                done_utc_fn=_done_utc,
                check_q25_fn=None,
                emit_crashpoints=False,
                resume=True,
            )
        monkeypatch.undo()
        assert p_tgt not in perm_writes
        return

    if case == "revert_compensate_grant_ended":
        comp_calls: list[tuple[Path, Path]] = []

        def _end_grant_and_fail_acl(path: Path, acl: str | None) -> None:
            if path == p_tgt:
                e2e.authority.end_recovery_grant(
                    grant_id=j_in.grant_id, reason="trust_reset", final_status="recovery_required"
                )
                raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "acl denied after grant ended")
            real_restore_acl(path, acl)

        def _spy_comp_nr(src: Path, dst: Path) -> None:
            if src == p_tgt and dst == bak:
                comp_calls.append((src, dst))
            real_pub_nr(src, dst)

        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _end_grant_and_fail_acl)
        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _spy_comp_nr)
        with pytest.raises(BrainError):
            run_applied_rollback_entries(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                prop=e2e.proposals.get_proposal(pid),
                journal=j_in,
                grant=e2e.authority.recovery_grant(j_in.grant_id),
                done_utc_fn=_done_utc,
                check_q25_fn=None,
                emit_crashpoints=False,
                resume=True,
            )
        monkeypatch.undo()
        assert not comp_calls
        assert p_tgt.exists() and not bak.exists()
        return

    if case in (
        "hardlink_resume_after_checkout_acl_restored",
        "hardlink_crash_after_unlink_before_save",
        "hardlink_bak_replaced_before_unlink",
        "hardlink_unlink_oserror_keeps_rolling_back",
    ):
        class _HardKill19(BaseException):
            pass

        if case in ("hardlink_resume_after_checkout_acl_restored", "hardlink_crash_after_unlink_before_save"):
            def _link_partial(src: Path, dst: Path) -> None:
                if src == bak and dst == p_tgt:
                    os.link(src, dst)
                    raise OSError("unlink failed after hardlink")
                real_pub_nr(src, dst)

            monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _link_partial)
            with pytest.raises(BrainError):
                run_applied_rollback_entries(
                    e2e.proposals,
                    e2e.authority,
                    e2e.os_,
                    prop=e2e.proposals.get_proposal(pid),
                    journal=j_in,
                    grant=e2e.authority.recovery_grant(j_in.grant_id),
                    done_utc_fn=_done_utc,
                    check_q25_fn=None,
                    emit_crashpoints=False,
                    resume=True,
                )
            monkeypatch.undo()
            assert p_tgt.exists() and bak.exists()

            if case == "hardlink_resume_after_checkout_acl_restored":
                real_restore_acl(p_tgt, pre_acl)
                assert e2e.os_.permissions.object_problems(p_tgt)
                acl_rewrites: list[Path] = []

                def _spy_rewrite(path: Path, acl: str | None) -> None:
                    acl_rewrites.append(path)
                    real_restore_acl(path, acl)

                monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _spy_rewrite)
                rep = reconcile_and_classify_journals(
                    e2e.proposals,
                    e2e.authority,
                    e2e.os_,
                    data_root=e2e.root,
                    home_dir=e2e.home,
                    config_merger=SharedConfigMergerAdapter(),
                )
                monkeypatch.undo()
                assert rep.recovery_required_journals == 1
                assert not bak.exists() and p_tgt.exists()
                assert p_tgt not in acl_rewrites
                assert e2e.os_.permissions.file_acl(p_tgt) == pre_acl
                j_end = e2e.svc.get_journal(jid)
                assert j_end.status is ProposalStatus.RECOVERY_REQUIRED
                assert j_end.files[0].backup_path is None
                return

            def _crash_in_sync(directory: Path) -> None:
                if directory == bak.parent and not bak.exists():
                    raise _HardKill19("crash right after unlink before save")
                real_sync_dir(directory)

            monkeypatch.setattr(e2e.os_.publisher, "sync_directory", _crash_in_sync)
            with pytest.raises(_HardKill19):
                run_applied_rollback_entries(
                    e2e.proposals,
                    e2e.authority,
                    e2e.os_,
                    prop=e2e.proposals.get_proposal(pid),
                    journal=e2e.proposals.get_journal(jid),
                    grant=e2e.authority.recovery_grant(j_in.grant_id),
                    done_utc_fn=_done_utc,
                    check_q25_fn=None,
                    emit_crashpoints=False,
                    resume=True,
                )
            monkeypatch.undo()
            assert not bak.exists() and e2e.os_.permissions.file_acl(p_tgt) == pre_acl
            rep_after = reconcile_and_classify_journals(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                data_root=e2e.root,
                home_dir=e2e.home,
                config_merger=SharedConfigMergerAdapter(),
            )
            assert rep_after.recovery_required_journals == 1
            j_end = e2e.svc.get_journal(jid)
            assert j_end.status is ProposalStatus.RECOVERY_REQUIRED
            assert j_end.files[0].backup_path is None
            assert e2e.os_.permissions.file_acl(p_tgt) == pre_acl
            return

        # hardlink_bak_replaced_before_unlink or hardlink_unlink_oserror_keeps_rolling_back
        def _link_partial_2(src: Path, dst: Path) -> None:
            if src == bak and dst == p_tgt:
                os.link(src, dst)
                raise OSError("unlink failed after hardlink")
            real_pub_nr(src, dst)

        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _link_partial_2)
        with pytest.raises(BrainError):
            run_applied_rollback_entries(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                prop=e2e.proposals.get_proposal(pid),
                journal=j_in,
                grant=e2e.authority.recovery_grant(j_in.grant_id),
                done_utc_fn=_done_utc,
                check_q25_fn=None,
                emit_crashpoints=False,
                resume=True,
            )
        monkeypatch.undo()

        if case == "hardlink_bak_replaced_before_unlink":
            def _swap_bak_during_acl(path: Path, acl: str | None) -> None:
                real_restore_acl(path, acl)
                if path == p_tgt:
                    _r18_swap_same_bytes(bak, bak.read_text(encoding="utf-8"))

            monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _swap_bak_during_acl)
            with pytest.raises(BrainError) as exc_rep:
                run_applied_rollback_entries(
                    e2e.proposals,
                    e2e.authority,
                    e2e.os_,
                    prop=e2e.proposals.get_proposal(pid),
                    journal=e2e.proposals.get_journal(jid),
                    grant=e2e.authority.recovery_grant(j_in.grant_id),
                    done_utc_fn=_done_utc,
                    check_q25_fn=None,
                    emit_crashpoints=False,
                    resume=True,
                )
            monkeypatch.undo()
            assert exc_rep.value.code is ErrorCode.REVISION_CONFLICT
            assert bak.exists(), "replaced foreign bak must NOT be unlinked"
            j_end = e2e.svc.get_journal(jid)
            assert j_end.status is ProposalStatus.RECOVERY_REQUIRED
            assert j_end.files[0].phase is FileJournalPhase.CONFLICT
            assert j_end.files[0].backup_path is None
            return

        orig_unlink = os.unlink

        def _unlink_err(path: Any, *args: Any, **kwargs: Any) -> None:
            if Path(path) == bak:
                raise OSError("transient unlink denial")
            orig_unlink(path, *args, **kwargs)

        monkeypatch.setattr(os, "unlink", _unlink_err)
        with pytest.raises(BrainError) as exc_un:
            run_applied_rollback_entries(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                prop=e2e.proposals.get_proposal(pid),
                journal=e2e.proposals.get_journal(jid),
                grant=e2e.authority.recovery_grant(j_in.grant_id),
                done_utc_fn=_done_utc,
                check_q25_fn=None,
                emit_crashpoints=False,
                resume=True,
            )
        monkeypatch.undo()
        assert exc_un.value.code is ErrorCode.IO_ERROR
        j_mid = e2e.svc.get_journal(jid)
        assert j_mid.status is ProposalStatus.ROLLING_BACK
        assert j_mid.files[0].phase is FileJournalPhase.PLANNED
        assert j_mid.files[0].backup_path == str(bak)
        assert e2e.authority.recovery_grant(j_mid.grant_id).state == "active"
        return

    # startup_ended_grant_clears_missing_planned_intent_backup_path
    class _HardKillR3(BaseException):
        pass

    def _crash_in_acl(path: Path, acl: str | None) -> None:
        if path == p_tgt:
            raise _HardKillR3("crash after publish before acl restore")
        real_restore_acl(path, acl)

    monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _crash_in_acl)
    with pytest.raises(_HardKillR3):
        run_applied_rollback_entries(
            e2e.proposals,
            e2e.authority,
            e2e.os_,
            prop=e2e.proposals.get_proposal(pid),
            journal=j_in,
            grant=e2e.authority.recovery_grant(j_in.grant_id),
            done_utc_fn=_done_utc,
            check_q25_fn=None,
            emit_crashpoints=False,
            resume=True,
        )
    monkeypatch.undo()
    assert not bak.exists() and e2e.svc.get_journal(jid).files[0].backup_path == str(bak)
    e2e.authority.end_recovery_grant(
        grant_id=j_in.grant_id, reason="trust_reset", final_status="recovery_required"
    )
    rep_r3 = reconcile_and_classify_journals(
        e2e.proposals,
        e2e.authority,
        e2e.os_,
        data_root=e2e.root,
        home_dir=e2e.home,
        config_merger=SharedConfigMergerAdapter(),
    )
    assert rep_r3.recovery_required_journals == 1
    j_r3 = e2e.svc.get_journal(jid)
    assert j_r3.status is ProposalStatus.RECOVERY_REQUIRED
    assert j_r3.files[0].backup_path is None


@_WINDOWS_ONLY
@pytest.mark.parametrize(
    "case",
    [
        "int_orig_moved_hold_then_restore_crash_after_hold_requires_valid_hold",
        "int_orig_moved_hold_then_restore_crash_after_hold_valid_control",
        "int_orig_moved_without_published_replacement_still_restores",
        "delete_only_cross_volume_order_a_then_b",
        "delete_only_cross_volume_order_b_then_a_and_resume",
        "post_harden_target_reappeared_before_publish",
        "post_harden_parent_swapped_before_publish",
        "int_rb_post_move_target_reappeared",
        "int_rb_post_move_parent_swapped",
    ],
)
def test_windows_r19_f4_int_rb_hold_and_f5_delete_only_cross_volume(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R19-04 / R19-05 / R19-06: interrupted hold durability, cross-volume delete-only, and single-guard oracles."""
    import errno
    from collections.abc import Callable

    store_id = e2e.rt.store.store_id
    real_publish = e2e.os_.publisher.publish
    real_pub_nr = cast(NoReplacePublisher, e2e.os_.publisher).publish_no_replace
    real_secure = e2e.os_.permissions.secure_file
    assert e2e.os_.physical is not None
    real_same_vol = e2e.os_.physical.same_volume

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    if case in (
        "int_orig_moved_hold_then_restore_crash_after_hold_requires_valid_hold",
        "int_orig_moved_hold_then_restore_crash_after_hold_valid_control",
        "int_orig_moved_without_published_replacement_still_restores",
    ):
        fp = e2e.checkout / f"R19_4_{case}.md"
        fp.write_bytes(b"U0 r19_4\n")
        real_secure(fp)
        grant(fp, _USERS_SID, _FILE_GENERIC_READ)
        pre_acl = e2e.os_.permissions.file_acl(fp) or ""
        prop = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=case,
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, fp.name, b"U1 r19_4\n", ManagedFormat.RAW, "r1"),),
        )
        orig_u: Callable[[ApplyJournal], ApplyJournal] = e2e.proposals.update_journal

        def _crash_apply(j: ApplyJournal) -> ApplyJournal:
            if case == "int_orig_moved_without_published_replacement_still_restores":
                saved = orig_u(j)
                if (
                    saved.direction is JournalDirection.APPLY
                    and saved.files[0].phase is FileJournalPhase.ORIGINAL_MOVED
                ):
                    raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop at ORIGINAL_MOVED before publish")
                return saved
            if j.direction is JournalDirection.APPLY and j.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after publish before save REPLACEMENT_PUBLISHED")
            return orig_u(j)

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_apply)
        with pytest.raises(BrainError):
            e2e.svc.apply_proposal(
                prop.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    prop,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
        j_mid = e2e.proposals.get_journal(jid)
        assert j_mid.files[0].phase is FileJournalPhase.ORIGINAL_MOVED

        if case == "int_orig_moved_without_published_replacement_still_restores":
            res = execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
            )
            assert res.status is ProposalStatus.ROLLED_BACK
            assert fp.read_bytes() == b"U0 r19_4\n"
            assert e2e.os_.permissions.file_acl(fp) == pre_acl
            return

        hold_p = Path(j_mid.files[0].replacement_staging_path or j_mid.staging_dir).parent / "rb-hold-0"

        def _crash_after_hold(src: Path, dst: Path) -> None:
            if dst == fp and src.name.startswith("bak-"):
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash after hold before restoring bak")
            real_pub_nr(src, dst)

        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _crash_after_hold)
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
            )
        monkeypatch.undo()
        assert hold_p.exists() and not fp.exists()

        if case == "int_orig_moved_hold_then_restore_crash_after_hold_valid_control":
            res_ok = execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
            )
            assert res_ok.status is ProposalStatus.ROLLED_BACK
            assert fp.read_bytes() == b"U0 r19_4\n"
            assert e2e.os_.permissions.file_acl(fp) == pre_acl
            return

        _r18_swap_same_bytes(hold_p, "U1 r19_4\n")
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
            )
        assert not fp.exists()
        assert e2e.svc.get_proposal(prop.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
        return

    if case in ("delete_only_cross_volume_order_a_then_b", "delete_only_cross_volume_order_b_then_a_and_resume"):
        vol_a = e2e.checkout
        vol_b_parent = e2e.root.parent / f"vol_b_{case}"
        vol_b = vol_b_parent / "checkout_b"
        vol_b.mkdir(parents=True)
        e2e.os_.permissions.secure_directory(vol_b_parent)
        e2e.os_.permissions.secure_directory(vol_b)

        def _is_vol_b(p: Path) -> bool:
            try:
                p.resolve().relative_to(vol_b_parent.resolve())
                return True
            except ValueError:
                return False

        def _fake_same_vol(first: Path, second: Path) -> bool:
            if _is_vol_b(first) != _is_vol_b(second):
                return False
            return real_same_vol(first, second)

        def _exdev_publish(src: Path, dst: Path) -> None:
            if _is_vol_b(src) != _is_vol_b(dst):
                raise OSError(errno.EXDEV, f"cross-volume publish blocked: {src} -> {dst}")
            real_publish(src, dst)

        def _exdev_pub_nr(src: Path, dst: Path) -> None:
            if _is_vol_b(src) != _is_vol_b(dst):
                raise OSError(errno.EXDEV, f"cross-volume publish_no_replace blocked: {src} -> {dst}")
            real_pub_nr(src, dst)

        monkeypatch.setattr(e2e.os_.physical, "same_volume", _fake_same_vol)
        monkeypatch.setattr(e2e.os_.publisher, "publish", _exdev_publish)
        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _exdev_pub_nr)

        if case == "delete_only_cross_volume_order_a_then_b":
            fa = vol_a / "XV_A.md"
            fa.write_bytes(b"U0 xva\n")
            fb = vol_b / "XV_B_DEL.md"
            prop_xv = e2e.svc.create_proposal(
                owner_id=OWNER,
                kind="bootstrap",
                reason=case,
                resources=(RiskResource("c2"),),
                targets=(
                    TargetWriteInput(vol_a, fa.name, b"U1 xva\n", ManagedFormat.RAW, "r1"),
                    TargetWriteInput(vol_b, fb.name, b"U1 xvb\n", ManagedFormat.RAW, "r2"),
                ),
            )
        else:
            fb = vol_b / "XV_B.md"
            fb.write_bytes(b"U0 xvb\n")
            fa = vol_a / "XV_A_DEL.md"
            prop_xv = e2e.svc.create_proposal(
                owner_id=OWNER,
                kind="bootstrap",
                reason=case,
                resources=(RiskResource("c2"),),
                targets=(
                    TargetWriteInput(vol_b, fb.name, b"U1 xvb\n", ManagedFormat.RAW, "r1"),
                    TargetWriteInput(vol_a, fa.name, b"U1 xva\n", ManagedFormat.RAW, "r2"),
                ),
            )

        e2e.svc.apply_proposal(
            prop_xv.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt,
                store_id,
                prop_xv,
                action=ApprovalAction.APPLY,
                recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        plan_xv = e2e.svc.plan_rollback_targets(prop_xv.proposal_id)
        rb_xv = _sign_proposal_msg(
            e2e.rt,
            store_id,
            e2e.svc.get_proposal(prop_xv.proposal_id),
            action=ApprovalAction.ROLLBACK,
            recovery_scope=RecoveryScope.ROLLBACK,
            target_files=plan_xv.target_files,
            resource_digests=plan_xv.resource_digests,
        )

        if case == "delete_only_cross_volume_order_a_then_b":
            rb_j = e2e.svc.rollback_applied_proposal(
                prop_xv.proposal_id,
                approval=rb_xv,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                plan=plan_xv,
            )
            monkeypatch.undo()
            assert rb_j.status is ProposalStatus.ROLLED_BACK
            assert fa.read_bytes() == b"U0 xva\n"
            assert not fb.exists()
            return

        orig_u_xv: Callable[[ApplyJournal], ApplyJournal] = e2e.proposals.update_journal

        def _crash_after_entry0_done(j_rb: ApplyJournal) -> ApplyJournal:
            saved = orig_u_xv(j_rb)
            if (
                saved.direction is JournalDirection.ROLLBACK
                and saved.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
                and saved.files[1].phase is FileJournalPhase.PLANNED
            ):
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after root 0 done before root 1 delete-only")
            return saved

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_after_entry0_done)
        with pytest.raises(BrainError):
            e2e.svc.rollback_applied_proposal(
                prop_xv.proposal_id,
                approval=rb_xv,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                plan=plan_xv,
            )
        monkeypatch.setattr(e2e.proposals, "update_journal", orig_u_xv)
        rep_xv = reconcile_and_classify_journals(
            e2e.proposals,
            e2e.authority,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        monkeypatch.undo()
        assert rep_xv.rolled_back_journals == 1
        assert fb.read_bytes() == b"U0 xvb\n"
        assert not fa.exists()
        return

    # R19-06 dedicated single-condition post-harden/post-move node oracles
    if case in ("post_harden_target_reappeared_before_publish", "post_harden_parent_swapped_before_publish"):
        rel_p = "sub19_p/R19_6.md" if case == "post_harden_parent_swapped_before_publish" else "R19_6_T.md"
        fp_6 = e2e.checkout / rel_p
        fp_6.parent.mkdir(parents=True, exist_ok=True)
        e2e.os_.permissions.secure_directory(fp_6.parent)
        fp_6.write_bytes(b"U0 r19_6\n")
        prop_6 = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=case,
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, rel_p, b"U1 r19_6\n", ManagedFormat.RAW, "r1"),),
        )
        e2e.svc.apply_proposal(
            prop_6.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt,
                store_id,
                prop_6,
                action=ApprovalAction.APPLY,
                recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        plan_6 = e2e.svc.plan_rollback_targets(prop_6.proposal_id)
        rb_6 = _sign_proposal_msg(
            e2e.rt,
            store_id,
            e2e.svc.get_proposal(prop_6.proposal_id),
            action=ApprovalAction.ROLLBACK,
            recovery_scope=RecoveryScope.ROLLBACK,
            target_files=plan_6.target_files,
            resource_digests=plan_6.resource_digests,
        )
        pub_nr_6: list[tuple[Path, Path]] = []

        def _mutate_on_bak_sec(path: Path) -> None:
            real_secure(path)
            if path.name.startswith("rb-bak-"):
                if case == "post_harden_target_reappeared_before_publish":
                    fp_6.write_bytes(b"reappeared target\n")
                else:
                    old_d = fp_6.parent.with_name("sub19_p_old")
                    fp_6.parent.rename(old_d)
                    fp_6.parent.mkdir()
                    e2e.os_.permissions.secure_directory(fp_6.parent)

        def _spy_pub6(src: Path, dst: Path) -> None:
            if dst == fp_6:
                pub_nr_6.append((src, dst))
            real_pub_nr(src, dst)

        monkeypatch.setattr(e2e.os_.permissions, "secure_file", _mutate_on_bak_sec)
        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _spy_pub6)
        with pytest.raises(BrainError):
            e2e.svc.rollback_applied_proposal(
                prop_6.proposal_id,
                approval=rb_6,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                plan=plan_6,
            )
        monkeypatch.undo()
        assert not pub_nr_6
        assert e2e.svc.get_proposal(prop_6.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
        return

    # int_rb_post_move_target_reappeared or int_rb_post_move_parent_swapped
    rel_i = "sub19_i/R19_6I.md" if case == "int_rb_post_move_parent_swapped" else "R19_6_IT.md"
    fp_i = e2e.checkout / rel_i
    fp_i.parent.mkdir(parents=True, exist_ok=True)
    e2e.os_.permissions.secure_directory(fp_i.parent)
    fp_i.write_bytes(b"U0 r19_6i\n")
    prop_i = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason=case,
        resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, rel_i, b"U1 r19_6i\n", ManagedFormat.RAW, "r1"),),
    )
    orig_u_i: Callable[[ApplyJournal], ApplyJournal] = e2e.proposals.update_journal

    def _crash_pub_i(j: ApplyJournal) -> ApplyJournal:
        saved = orig_u_i(j)
        if saved.direction is JournalDirection.APPLY and saved.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop at REPLACEMENT_PUBLISHED")
        return saved

    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_pub_i)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop_i.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt,
                store_id,
                prop_i,
                action=ApprovalAction.APPLY,
                recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
    monkeypatch.undo()
    jid_i = e2e.svc.get_proposal(prop_i.proposal_id).active_journal_id or ""
    pub_nr_i: list[tuple[Path, Path]] = []

    def _mutate_on_hold_sec(path: Path) -> None:
        real_secure(path)
        if path.name.startswith("rb-hold-"):
            if case == "int_rb_post_move_target_reappeared":
                fp_i.write_bytes(b"reappeared target\n")
            else:
                old_d = fp_i.parent.with_name("sub19_i_old")
                fp_i.parent.rename(old_d)
                fp_i.parent.mkdir()
                e2e.os_.permissions.secure_directory(fp_i.parent)

    def _spy_pub_i(src: Path, dst: Path) -> None:
        if dst == fp_i:
            pub_nr_i.append((src, dst))
        real_pub_nr(src, dst)

    monkeypatch.setattr(e2e.os_.permissions, "secure_file", _mutate_on_hold_sec)
    monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _spy_pub_i)
    with pytest.raises(BrainError):
        execute_interrupted_rollback(
            e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid_i
        )
    monkeypatch.undo()
    assert not pub_nr_i
    assert e2e.svc.get_proposal(prop_i.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED


@_WINDOWS_ONLY
@pytest.mark.parametrize(
    "case",
    [
        "revert_grant_ended_before_perm",
        "revert_q25_changed_before_perm",
        "mark_published_grant_ended_after_harden",
        "finish_revert_grant_ended_before_unlink",
        "int_rb_grant_ended_after_save_rep_pub",
        "int_rb_q25_changed_after_save_orig_moved",
        "int_rb_postpublish_grant_revoked",
        "int_rb_postpublish_q25_refused",
        "int_rb_postpublish_active_control_ok",
        "finish_revert_sync_dir_error_after_unlink",
        "finish_revert_resume_post_unlink_calls_sync_dir",
    ],
)
def test_windows_r20_f1_f2_authority_and_sync_durability(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R20-01 / R20-02: fresh authority/Q25 before every write and durable directory sync on unlink/resume."""
    from collections.abc import Callable

    store_id = e2e.rt.store.store_id
    real_pub_nr = cast(NoReplacePublisher, e2e.os_.publisher).publish_no_replace
    real_secure = e2e.os_.permissions.secure_file
    real_restore_acl = e2e.os_.permissions.restore_file_acl
    real_restore_mode = e2e.os_.permissions.restore_file_mode
    real_sync_dir = e2e.os_.publisher.sync_directory

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    if case in ("revert_grant_ended_before_perm", "revert_q25_changed_before_perm"):
        pid, p_tgt, bak, _ = _r18_seed_hardened_planned(e2e, monkeypatch, f"R20_F1_{case}")
        jid = e2e.svc.get_proposal(pid).active_journal_id or ""
        j_in = e2e.proposals.get_journal(jid)
        pub_done = [False]
        perm_writes: list[Path] = []

        def _mutate_after_pub(src: Path, dst: Path) -> None:
            real_pub_nr(src, dst)
            if src == bak and dst == p_tgt:
                pub_done[0] = True
                if case == "revert_grant_ended_before_perm":
                    e2e.authority.end_recovery_grant(
                        grant_id=j_in.grant_id, reason="trust_reset", final_status="recovery_required"
                    )

        def _q25_after_pub(_r: Path, _rel: str) -> str:
            if pub_done[0] and case == "revert_q25_changed_before_perm":
                raise BrainError(ErrorCode.UNSAFE_PATH, "q25 changed before perm write")
            return ""

        def _spy_mode(path: Path, mode: int | None) -> None:
            if path == p_tgt:
                perm_writes.append(path)
            real_restore_mode(path, mode)

        def _spy_acl(path: Path, acl: str | None) -> None:
            if path == p_tgt:
                perm_writes.append(path)
            real_restore_acl(path, acl)

        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _mutate_after_pub)
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _spy_mode)
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _spy_acl)
        with pytest.raises(BrainError):
            run_applied_rollback_entries(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                prop=e2e.proposals.get_proposal(pid),
                journal=j_in,
                grant=e2e.authority.recovery_grant(j_in.grant_id),
                done_utc_fn=_done_utc,
                check_q25_fn=_q25_after_pub if case == "revert_q25_changed_before_perm" else None,
                emit_crashpoints=False,
                resume=True,
                data_root=e2e.root,
            )
        monkeypatch.undo()
        assert pub_done[0] is True
        assert p_tgt not in perm_writes
        assert e2e.svc.get_journal(jid).status is ProposalStatus.ROLLING_BACK
        return

    if case == "mark_published_grant_ended_after_harden":
        fp_m = e2e.checkout / "R20_MP.md"
        fp_m.write_bytes(b"U0 r20 mp\n")
        real_secure(fp_m)
        grant(fp_m, _USERS_SID, _FILE_GENERIC_READ)
        prop_m = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=case,
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, fp_m.name, b"U1 r20 mp\n", ManagedFormat.RAW, "r1"),),
        )
        e2e.svc.apply_proposal(
            prop_m.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt,
                store_id,
                prop_m,
                action=ApprovalAction.APPLY,
                recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        plan_m = e2e.svc.plan_rollback_targets(prop_m.proposal_id)
        rb_m = _sign_proposal_msg(
            e2e.rt,
            store_id,
            e2e.svc.get_proposal(prop_m.proposal_id),
            action=ApprovalAction.ROLLBACK,
            recovery_scope=RecoveryScope.ROLLBACK,
            target_files=plan_m.target_files,
            resource_digests=plan_m.resource_digests,
        )
        grant(fp_m, _AUTH_USERS_SID, _FILE_GENERIC_READ)
        orig_u_m: Callable[[ApplyJournal], ApplyJournal] = e2e.proposals.update_journal

        def _crash_on_rep_pub(j: ApplyJournal) -> ApplyJournal:
            if j.direction is JournalDirection.ROLLBACK and j.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop before saving mark_published")
            return orig_u_m(j)

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_on_rep_pub)
        with pytest.raises(BrainError):
            e2e.svc.rollback_applied_proposal(
                prop_m.proposal_id,
                approval=rb_m,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                plan=plan_m,
            )
        monkeypatch.undo()
        jid_m = e2e.svc.get_proposal(prop_m.proposal_id).active_journal_id or ""
        j_m = e2e.proposals.get_journal(jid_m)
        assert j_m.files[0].phase is FileJournalPhase.ORIGINAL_MOVED and j_m.files[0].backup_path is not None
        bak_m = Path(j_m.files[0].backup_path)
        perm_writes_m: list[Path] = []

        def _end_on_harden(path: Path) -> None:
            real_secure(path)
            if path == bak_m:
                e2e.authority.end_recovery_grant(
                    grant_id=j_m.grant_id, reason="trust_reset", final_status="recovery_required"
                )

        def _spy_mode_m(path: Path, mode: int | None) -> None:
            if path == fp_m:
                perm_writes_m.append(path)
            real_restore_mode(path, mode)

        def _spy_acl_m(path: Path, acl: str | None) -> None:
            if path == fp_m:
                perm_writes_m.append(path)
            real_restore_acl(path, acl)

        monkeypatch.setattr(e2e.os_.permissions, "secure_file", _end_on_harden)
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _spy_mode_m)
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _spy_acl_m)
        with pytest.raises(BrainError):
            run_applied_rollback_entries(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                prop=e2e.proposals.get_proposal(prop_m.proposal_id),
                journal=j_m,
                grant=e2e.authority.recovery_grant(j_m.grant_id),
                done_utc_fn=_done_utc,
                check_q25_fn=None,
                emit_crashpoints=False,
                resume=True,
                data_root=e2e.root,
            )
        monkeypatch.undo()
        assert fp_m not in perm_writes_m
        assert e2e.svc.get_journal(jid_m).status is ProposalStatus.RECOVERY_REQUIRED
        return

    if case in (
        "finish_revert_grant_ended_before_unlink",
        "finish_revert_sync_dir_error_after_unlink",
        "finish_revert_resume_post_unlink_calls_sync_dir",
    ):
        pid, p_tgt, bak, pre_acl = _r18_seed_hardened_planned(e2e, monkeypatch, f"R20_FIN_{case}")
        jid = e2e.svc.get_proposal(pid).active_journal_id or ""
        j_in = e2e.proposals.get_journal(jid)

        def _link_partial(src: Path, dst: Path) -> None:
            if src == bak and dst == p_tgt:
                os.link(src, dst)
                raise OSError("unlink failed after hardlink")
            real_pub_nr(src, dst)

        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _link_partial)
        with pytest.raises(BrainError):
            run_applied_rollback_entries(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                prop=e2e.proposals.get_proposal(pid),
                journal=j_in,
                grant=e2e.authority.recovery_grant(j_in.grant_id),
                done_utc_fn=_done_utc,
                check_q25_fn=None,
                emit_crashpoints=False,
                resume=True,
                data_root=e2e.root,
            )
        monkeypatch.undo()
        assert p_tgt.exists() and bak.exists()

        if case == "finish_revert_grant_ended_before_unlink":
            def _end_during_acl(path: Path, acl: str | None) -> None:
                real_restore_acl(path, acl)
                if path == p_tgt:
                    e2e.authority.end_recovery_grant(
                        grant_id=j_in.grant_id, reason="trust_reset", final_status="recovery_required"
                    )

            monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _end_during_acl)
            with pytest.raises(BrainError):
                run_applied_rollback_entries(
                    e2e.proposals,
                    e2e.authority,
                    e2e.os_,
                    prop=e2e.proposals.get_proposal(pid),
                    journal=e2e.proposals.get_journal(jid),
                    grant=e2e.authority.recovery_grant(j_in.grant_id),
                    done_utc_fn=_done_utc,
                    check_q25_fn=None,
                    emit_crashpoints=False,
                    resume=True,
                    data_root=e2e.root,
                )
            monkeypatch.undo()
            assert bak.exists()
            assert e2e.svc.get_journal(jid).status is ProposalStatus.ROLLING_BACK
            return

        if case == "finish_revert_sync_dir_error_after_unlink":
            def _fail_sync_after_unlink(directory: Path) -> None:
                if directory == bak.parent and not bak.exists():
                    raise BrainError(ErrorCode.IO_ERROR, "sync_directory failed after unlink")
                real_sync_dir(directory)

            monkeypatch.setattr(e2e.os_.publisher, "sync_directory", _fail_sync_after_unlink)
            with pytest.raises(BrainError) as sync_exc:
                run_applied_rollback_entries(
                    e2e.proposals,
                    e2e.authority,
                    e2e.os_,
                    prop=e2e.proposals.get_proposal(pid),
                    journal=e2e.proposals.get_journal(jid),
                    grant=e2e.authority.recovery_grant(j_in.grant_id),
                    done_utc_fn=_done_utc,
                    check_q25_fn=None,
                    emit_crashpoints=False,
                    resume=True,
                    data_root=e2e.root,
                )
            monkeypatch.undo()
            assert sync_exc.value.code is ErrorCode.IO_ERROR
            assert not bak.exists()
            j_open = e2e.svc.get_journal(jid)
            assert j_open.status is ProposalStatus.ROLLING_BACK
            assert j_open.files[0].backup_path == str(bak)
            assert e2e.authority.recovery_grant(j_in.grant_id).state == "active"

            rep_ok = reconcile_and_classify_journals(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                data_root=e2e.root,
                home_dir=e2e.home,
                config_merger=SharedConfigMergerAdapter(),
            )
            assert rep_ok.recovery_required_journals == 1
            j_done = e2e.svc.get_journal(jid)
            assert j_done.status is ProposalStatus.RECOVERY_REQUIRED
            assert j_done.files[0].backup_path is None
            assert e2e.os_.permissions.file_acl(p_tgt) == pre_acl
            return

        # finish_revert_resume_post_unlink_calls_sync_dir
        class _KillPostUnlink20(BaseException):
            pass

        def _crash_post_unlink(directory: Path) -> None:
            if directory == bak.parent and not bak.exists():
                raise _KillPostUnlink20("crash right after unlink before sync")
            real_sync_dir(directory)

        monkeypatch.setattr(e2e.os_.publisher, "sync_directory", _crash_post_unlink)
        with pytest.raises(_KillPostUnlink20):
            run_applied_rollback_entries(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                prop=e2e.proposals.get_proposal(pid),
                journal=e2e.proposals.get_journal(jid),
                grant=e2e.authority.recovery_grant(j_in.grant_id),
                done_utc_fn=_done_utc,
                check_q25_fn=None,
                emit_crashpoints=False,
                resume=True,
                data_root=e2e.root,
            )
        monkeypatch.undo()
        assert not bak.exists()

        sync_calls_resume: list[Path] = []

        def _spy_fail_resume_sync(directory: Path) -> None:
            sync_calls_resume.append(directory)
            if directory == bak.parent:
                raise BrainError(ErrorCode.IO_ERROR, "resume post-unlink sync failed")
            real_sync_dir(directory)

        monkeypatch.setattr(e2e.os_.publisher, "sync_directory", _spy_fail_resume_sync)
        reconcile_and_classify_journals(
            e2e.proposals,
            e2e.authority,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        monkeypatch.undo()
        assert bak.parent in sync_calls_resume
        j_still_open = e2e.svc.get_journal(jid)
        assert j_still_open.status is ProposalStatus.ROLLING_BACK
        assert j_still_open.files[0].backup_path == str(bak)

        rep_fin = reconcile_and_classify_journals(
            e2e.proposals,
            e2e.authority,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep_fin.recovery_required_journals == 1
        assert e2e.svc.get_journal(jid).status is ProposalStatus.RECOVERY_REQUIRED
        assert e2e.svc.get_journal(jid).files[0].backup_path is None
        return

    # int_rb_grant_ended_after_save_rep_pub or int_rb_q25_changed_after_save_orig_moved
    fp_ir = e2e.checkout / f"R20_IR_{case}.md"
    fp_ir.write_bytes(b"U0 r20 ir\n")
    real_secure(fp_ir)
    grant(fp_ir, _USERS_SID, _FILE_GENERIC_READ)
    prop_ir = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason=case,
        resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, fp_ir.name, b"U1 r20 ir\n", ManagedFormat.RAW, "r1"),),
    )
    orig_u_ir: Callable[[ApplyJournal], ApplyJournal] = e2e.proposals.update_journal

    def _crash_apply_ir(j: ApplyJournal) -> ApplyJournal:
        if case == "int_rb_grant_ended_after_save_rep_pub" or case.startswith("int_rb_postpublish_"):
            if (
                j.direction is JournalDirection.APPLY
                and j.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
            ):
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after publish before save REPLACEMENT_PUBLISHED")
            return orig_u_ir(j)
        if j.direction is JournalDirection.APPLY and j.files[0].phase is FileJournalPhase.ORIGINAL_MOVED:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after move before save ORIGINAL_MOVED")
        return orig_u_ir(j)

    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_apply_ir)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop_ir.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt,
                store_id,
                prop_ir,
                action=ApprovalAction.APPLY,
                recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
    monkeypatch.undo()
    jid_ir = e2e.svc.get_proposal(prop_ir.proposal_id).active_journal_id or ""
    j_ir_mid = e2e.proposals.get_journal(jid_ir)
    hold_ir = Path(j_ir_mid.files[0].replacement_staging_path or j_ir_mid.staging_dir).parent / "rb-hold-0"

    if case == "int_rb_grant_ended_after_save_rep_pub":
        def _end_after_save_rp(j: ApplyJournal) -> ApplyJournal:
            saved = orig_u_ir(j)
            if (
                saved.status is ProposalStatus.ROLLING_BACK
                and saved.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
            ):
                e2e.authority.end_recovery_grant(
                    grant_id=saved.grant_id, reason="trust_reset", final_status="recovery_required"
                )
            return saved

        monkeypatch.setattr(e2e.proposals, "update_journal", _end_after_save_rp)
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid_ir
            )
        monkeypatch.undo()
        assert not hold_ir.exists()
        assert fp_ir.read_bytes() == b"U1 r20 ir\n"
        return

    if case.startswith("int_rb_postpublish_"):
        bak_ir = Path(j_ir_mid.files[0].backup_path or "")
        assert bak_ir.is_file() and bak_ir.read_bytes() == b"U0 r20 ir\n"
        assert fp_ir.read_bytes() == b"U1 r20 ir\n"
        assert e2e.os_.physical is not None
        original_id = e2e.os_.physical.stat_physical_identity(bak_ir)
        assert original_id is not None
        original_acl = j_ir_mid.files[0].original_acl
        restored_acls: list[str | None] = []
        target_attribute_writes: list[str] = []

        def _publish_then_drift(src: Path, dst: Path) -> None:
            real_pub_nr(src, dst)
            if src == bak_ir and dst == fp_ir:
                restored_acls.append(e2e.os_.permissions.file_acl(dst))
                if case == "int_rb_postpublish_grant_revoked":
                    e2e.authority.end_recovery_grant(
                        grant_id=j_ir_mid.grant_id, reason="trust_reset", final_status="recovery_required"
                    )

        def _check_q25_after_pub(_root: Path, _rel: str) -> str:
            if restored_acls and case == "int_rb_postpublish_q25_refused":
                raise BrainError(ErrorCode.UNSAFE_PATH, "Q25 refused after restoring original")
            return ""

        def _track_target_mode(path: Path, mode: int | None) -> None:
            if path == fp_ir:
                target_attribute_writes.append("mode")
            real_restore_mode(path, mode)

        def _track_target_acl(path: Path, acl: str | None) -> None:
            if path == fp_ir:
                target_attribute_writes.append("ACL")
            real_restore_acl(path, acl)

        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _publish_then_drift)
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _track_target_mode)
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _track_target_acl)
        refusal: BrainError | None = None
        try:
            execute_interrupted_rollback(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                now_utc=_done_utc(),
                done_utc_fn=_done_utc,
                journal_id=jid_ir,
                check_q25_fn=_check_q25_after_pub,
            )
        except BrainError as err:
            refusal = err
        monkeypatch.undo()

        assert len(restored_acls) == 1, "atomic restore must finish before the injected drift"
        assert restored_acls[0] is not None and restored_acls[0] != original_acl
        assert fp_ir.read_bytes() == b"U0 r20 ir\n"
        assert e2e.os_.physical.stat_physical_identity(fp_ir) == original_id
        assert not bak_ir.exists()
        assert hold_ir.read_bytes() == b"U1 r20 ir\n"
        actual = e2e.svc.get_journal(jid_ir)
        if case == "int_rb_postpublish_active_control_ok":
            assert refusal is None
            assert target_attribute_writes == ["mode", "ACL"]
            assert e2e.os_.permissions.file_acl(fp_ir) == original_acl
            assert actual.status is ProposalStatus.ROLLED_BACK
            return

        assert not target_attribute_writes, "target attributes written after rollback authority changed"
        assert refusal is not None
        expected_code = (
            ErrorCode.UNAUTHENTICATED if case == "int_rb_postpublish_grant_revoked" else ErrorCode.UNSAFE_PATH
        )
        assert refusal.code is expected_code
        assert e2e.os_.permissions.file_acl(fp_ir) == restored_acls[0]
        assert actual.status is ProposalStatus.RECOVERY_REQUIRED
        assert e2e.svc.get_proposal(prop_ir.proposal_id).status is ProposalStatus.RECOVERY_REQUIRED
        return

    # int_rb_q25_changed_after_save_orig_moved
    saved_om = [False]
    pub_calls_ir: list[tuple[Path, Path]] = []

    def _flag_after_save_om(j: ApplyJournal) -> ApplyJournal:
        saved = orig_u_ir(j)
        if saved.status is ProposalStatus.ROLLING_BACK and saved.files[0].phase is FileJournalPhase.ORIGINAL_MOVED:
            saved_om[0] = True
        return saved

    def _q25_after_om(_r: Path, _rel: str) -> str:
        if saved_om[0]:
            raise BrainError(ErrorCode.UNSAFE_PATH, "q25 changed after saving ORIGINAL_MOVED")
        return ""

    def _spy_pub_ir(src: Path, dst: Path) -> None:
        if dst == fp_ir:
            pub_calls_ir.append((src, dst))
        real_pub_nr(src, dst)

    monkeypatch.setattr(e2e.proposals, "update_journal", _flag_after_save_om)
    monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _spy_pub_ir)
    with pytest.raises(BrainError):
        execute_interrupted_rollback(
            e2e.proposals,
            e2e.authority,
            e2e.os_,
            now_utc=_done_utc(),
            done_utc_fn=_done_utc,
            journal_id=jid_ir,
            check_q25_fn=_q25_after_om,
        )
    monkeypatch.undo()
    assert saved_om[0] is True
    assert not pub_calls_ir
    assert not fp_ir.exists()


@_WINDOWS_ONLY
@pytest.mark.parametrize(
    "case",
    [
        "f3_orig_moved_missing_bak_cleared",
        "f3_orig_moved_swapped_same_bytes_cleared",
        "f3_planner_conflict_swapped_bak_cleared",
        "f3_restored_stale_bak_cleared",
        "f3_i3_2_r01_1_concurrent_edit_bak_preserved",
        "f4_settled_restored_missing_hold_rejected",
        "f4_settled_restored_swapped_hold_rejected",
        "f4_settled_deleted_missing_hold_rejected",
        "f4_settled_deleted_unpublished_control_ok",
        "f5_mountpoint_root_parent_diff_volume_fails_closed",
        "f5_nested_mount_under_root_fails_closed",
        "f5_two_roots_same_vol_diff_parents_consistent",
        "f5_same_volume_error_fails_closed",
    ],
)
def test_windows_r20_f3_f4_f5_backup_reconcile_hold_and_staging(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R20-03 / R20-04 / R20-05: backup_path cleanup, settled hold pinning, and physical volume resolution."""
    from collections.abc import Callable

    from superbrain.application._review_apply_acl import reconcile_unrecorded_backups
    from superbrain.application._review_apply_exec_checks import resolve_entry_staging_dir
    from superbrain.application._review_apply_ops import select_staging_dir

    store_id = e2e.rt.store.store_id
    real_secure = e2e.os_.permissions.secure_file
    assert e2e.os_.physical is not None
    real_same_vol = e2e.os_.physical.same_volume

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    if case in (
        "f3_orig_moved_missing_bak_cleared",
        "f3_orig_moved_swapped_same_bytes_cleared",
        "f3_i3_2_r01_1_concurrent_edit_bak_preserved",
    ):
        fp = e2e.checkout / f"R20_F3_{case}.md"
        fp.write_bytes(b"U0 r20 f3\n")
        real_secure(fp)
        grant(fp, _USERS_SID, _FILE_GENERIC_READ)
        prop = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=case,
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, fp.name, b"U1 r20 f3\n", ManagedFormat.RAW, "r1"),),
        )
        orig_u: Callable[[ApplyJournal], ApplyJournal] = e2e.proposals.update_journal

        def _crash_om(j: ApplyJournal) -> ApplyJournal:
            saved = orig_u(j)
            if saved.direction is JournalDirection.APPLY and saved.files[0].phase is FileJournalPhase.ORIGINAL_MOVED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop at ORIGINAL_MOVED")
            return saved

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_om)
        with pytest.raises(BrainError):
            e2e.svc.apply_proposal(
                prop.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    prop,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
        j_om = e2e.proposals.get_journal(jid)
        assert j_om.files[0].phase is FileJournalPhase.ORIGINAL_MOVED
        assert j_om.files[0].backup_path is not None
        bak = Path(j_om.files[0].backup_path)

        if case == "f3_i3_2_r01_1_concurrent_edit_bak_preserved":
            bak.write_bytes(b"CONCURRENT EDIT IN BAK\n")  # same PhysicalObjectId, modified bytes
            fp.write_bytes(b"NEW OCCUPIER IN CHECKOUT\n")
            conflict_entry = dataclasses.replace(
                j_om.files[0], phase=FileJournalPhase.CONFLICT
            )
            reconciled = reconcile_unrecorded_backups(
                j_om, [conflict_entry], e2e.os_, owner_id=OWNER, data_root=e2e.root
            )
            assert reconciled[0].backup_path == str(bak)
            return

        if case == "f3_orig_moved_missing_bak_cleared":
            bak.unlink()
        else:
            _r18_swap_same_bytes(bak, "U0 r20 f3\n")
        e2e.authority.end_recovery_grant(
            grant_id=j_om.grant_id, reason="trust_reset", final_status="recovery_required"
        )
        rep = reconcile_and_classify_journals(
            e2e.proposals,
            e2e.authority,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep.recovery_required_journals == 1
        j_done = e2e.svc.get_journal(jid)
        assert j_done.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_done.files[0].backup_path is None
        return

    if case == "f3_planner_conflict_swapped_bak_cleared":
        fp = e2e.checkout / "R20_F3_PLANNER_OM.md"
        fp.write_bytes(b"U0 r20 om\n")
        real_secure(fp)
        grant(fp, _USERS_SID, _FILE_GENERIC_READ)
        prop = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=case,
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, fp.name, b"U1 r20 om\n", ManagedFormat.RAW, "r1"),),
        )
        e2e.svc.apply_proposal(
            prop.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt,
                store_id,
                prop,
                action=ApprovalAction.APPLY,
                recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
        rb = _sign_proposal_msg(
            e2e.rt,
            store_id,
            e2e.svc.get_proposal(prop.proposal_id),
            action=ApprovalAction.ROLLBACK,
            recovery_scope=RecoveryScope.ROLLBACK,
            target_files=plan.target_files,
            resource_digests=plan.resource_digests,
        )
        grant(fp, _AUTH_USERS_SID, _FILE_GENERIC_READ)
        orig_u_rb: Callable[[ApplyJournal], ApplyJournal] = e2e.proposals.update_journal

        def _crash_after_om(j: ApplyJournal) -> ApplyJournal:
            saved = orig_u_rb(j)
            if saved.direction is JournalDirection.ROLLBACK and saved.files[0].phase is FileJournalPhase.ORIGINAL_MOVED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop at ORIGINAL_MOVED")
            return saved

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_after_om)
        with pytest.raises(BrainError):
            e2e.svc.rollback_applied_proposal(
                prop.proposal_id,
                approval=rb,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                plan=plan,
            )
        monkeypatch.undo()
        jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
        j_om = e2e.proposals.get_journal(jid)
        assert j_om.files[0].phase is FileJournalPhase.ORIGINAL_MOVED and j_om.files[0].backup_path is not None
        bak = Path(j_om.files[0].backup_path)
        _r18_swap_same_bytes(bak, bak.read_text(encoding="utf-8"))
        with pytest.raises(BrainError):
            run_applied_rollback_entries(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                prop=e2e.proposals.get_proposal(prop.proposal_id),
                journal=j_om,
                grant=e2e.authority.recovery_grant(j_om.grant_id),
                done_utc_fn=_done_utc,
                check_q25_fn=None,
                emit_crashpoints=False,
                resume=True,
                data_root=e2e.root,
            )
        j_done = e2e.svc.get_journal(jid)
        assert j_done.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_done.files[0].phase is FileJournalPhase.CONFLICT
        assert j_done.files[0].backup_path is None
        return

    if case in (
        "f3_restored_stale_bak_cleared",
        "f4_settled_restored_missing_hold_rejected",
        "f4_settled_restored_swapped_hold_rejected",
    ):
        f0 = e2e.checkout / f"R20_{case}_0.md"
        f1 = e2e.checkout / f"R20_{case}_1.md"
        for fp_x, raw_b in ((f0, b"U0 zero\n"), (f1, b"U0 one\n")):
            fp_x.write_bytes(raw_b)
            real_secure(fp_x)
            grant(fp_x, _USERS_SID, _FILE_GENERIC_READ)
        prop = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=case,
            resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(e2e.checkout, f0.name, b"U1 zero\n", ManagedFormat.RAW, "r1"),
                TargetWriteInput(e2e.checkout, f1.name, b"U1 one\n", ManagedFormat.RAW, "r2"),
            ),
        )
        orig_u2: Callable[[ApplyJournal], ApplyJournal] = e2e.proposals.update_journal

        def _crash_after_both_pub(j: ApplyJournal) -> ApplyJournal:
            saved = orig_u2(j)
            if (
                saved.direction is JournalDirection.APPLY
                and saved.files[1].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
            ):
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after both published")
            return saved

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_after_both_pub)
        with pytest.raises(BrainError):
            e2e.svc.apply_proposal(
                prop.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    prop,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""

        def _crash_after_f1_restored(j: ApplyJournal) -> ApplyJournal:
            saved = orig_u2(j)
            if saved.status is ProposalStatus.ROLLING_BACK and saved.files[1].phase is FileJournalPhase.RESTORED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop right after entry 1 RESTORED")
            return saved

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_after_f1_restored)
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
            )
        monkeypatch.undo()
        j_mid = e2e.svc.get_journal(jid)
        assert j_mid.files[1].phase is FileJournalPhase.RESTORED
        assert j_mid.files[1].backup_path is not None and not j_mid.files[1].untouched
        hold_1 = Path(j_mid.files[1].replacement_staging_path or j_mid.staging_dir).parent / "rb-hold-1"
        assert hold_1.exists()

        if case == "f3_restored_stale_bak_cleared":
            assert j_mid.files[0].backup_path is not None
            _r18_swap_same_bytes(Path(j_mid.files[0].backup_path), "U0 zero\n")
            with pytest.raises(BrainError):
                execute_interrupted_rollback(
                    e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
                )
            j_end = e2e.svc.get_journal(jid)
            assert j_end.status is ProposalStatus.RECOVERY_REQUIRED
            assert j_end.files[1].phase is FileJournalPhase.RESTORED
            assert j_end.files[1].backup_path is None
            return

        if case == "f4_settled_restored_missing_hold_rejected":
            hold_1.unlink()
        else:
            _r18_swap_same_bytes(hold_1, "U1 one\n")
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
            )
        j_end = e2e.svc.get_journal(jid)
        assert j_end.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_end.files[1].phase is FileJournalPhase.CONFLICT
        return

    if case in ("f4_settled_deleted_missing_hold_rejected", "f4_settled_deleted_unpublished_control_ok"):
        f0 = e2e.checkout / f"R20_{case}_0.md"
        f0.write_bytes(b"U0 z\n")
        real_secure(f0)
        grant(f0, _USERS_SID, _FILE_GENERIC_READ)
        f1 = e2e.checkout / f"R20_{case}_1_ABSENT.md"
        prop = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=case,
            resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(e2e.checkout, f0.name, b"U1 z\n", ManagedFormat.RAW, "r1"),
                TargetWriteInput(e2e.checkout, f1.name, b"U1 abs\n", ManagedFormat.RAW, "r2"),
            ),
        )
        orig_u3: Callable[[ApplyJournal], ApplyJournal] = e2e.proposals.update_journal

        def _crash_apply_abs(j: ApplyJournal) -> ApplyJournal:
            saved = orig_u3(j)
            if case == "f4_settled_deleted_missing_hold_rejected":
                if (
                    saved.direction is JournalDirection.APPLY
                    and saved.files[1].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
                ):
                    raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after absent entry 1 published")
            else:
                if (
                    saved.direction is JournalDirection.APPLY
                    and saved.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
                ):
                    raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop before absent entry 1 published")
            return saved

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_apply_abs)
        with pytest.raises(BrainError):
            e2e.svc.apply_proposal(
                prop.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    prop,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""

        def _crash_after_f1_deleted(j: ApplyJournal) -> ApplyJournal:
            saved = orig_u3(j)
            if saved.status is ProposalStatus.ROLLING_BACK and saved.files[1].phase is FileJournalPhase.DELETED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop right after entry 1 DELETED")
            return saved

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_after_f1_deleted)
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
            )
        monkeypatch.undo()
        j_mid = e2e.svc.get_journal(jid)
        assert j_mid.files[1].phase is FileJournalPhase.DELETED
        hold_1 = Path(j_mid.files[1].replacement_staging_path or j_mid.staging_dir).parent / "rb-hold-1"

        if case == "f4_settled_deleted_unpublished_control_ok":
            assert not hold_1.exists()
            res = execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
            )
            assert res.status is ProposalStatus.ROLLED_BACK
            assert f0.read_bytes() == b"U0 z\n" and not f1.exists()
            return

        assert hold_1.exists()
        hold_1.unlink()
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
            )
        j_end = e2e.svc.get_journal(jid)
        assert j_end.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_end.files[1].phase is FileJournalPhase.CONFLICT
        return

    if case in ("f5_mountpoint_root_parent_diff_volume_fails_closed", "f5_nested_mount_under_root_fails_closed"):
        if case == "f5_mountpoint_root_parent_diff_volume_fails_closed":
            parent_dir = e2e.checkout.parent / "r20_parent_vol_a"
            parent_dir.mkdir()
            e2e.os_.permissions.secure_directory(parent_dir)
            mnt_root = parent_dir / "mount_vol_b"
            mnt_root.mkdir()
            e2e.os_.permissions.secure_directory(mnt_root)
            tgt_f = mnt_root / "M.md"
            tgt_f.write_bytes(b"U0 mnt\n")
            rel_path = "M.md"
            root_arg = mnt_root
            vol_marker = mnt_root
        else:
            nested_dir = e2e.checkout / "nested_mount_b"
            nested_dir.mkdir()
            e2e.os_.permissions.secure_directory(nested_dir)
            tgt_f = nested_dir / "N.md"
            tgt_f.write_bytes(b"U0 nested\n")
            rel_path = "nested_mount_b/N.md"
            root_arg = e2e.checkout
            vol_marker = nested_dir

        def _is_marker(p: Path) -> bool:
            try:
                p.resolve().relative_to(vol_marker.resolve())
                return True
            except ValueError:
                return False

        monkeypatch.setattr(
            e2e.os_.physical,
            "same_volume",
            lambda a, b: real_same_vol(a, b) if (_is_marker(a) == _is_marker(b)) else False,
        )
        prop = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=case,
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(root_arg, rel_path, b"U1 mnt\n", ManagedFormat.RAW, "r1"),),
        )
        with pytest.raises(BrainError) as stg_exc:
            e2e.svc.apply_proposal(
                prop.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    prop,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        assert stg_exc.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        assert not list(e2e.checkout.parent.rglob(".ensemble-brain-apply-*"))
        return

    if case == "f5_two_roots_same_vol_diff_parents_consistent":
        import hashlib

        p1 = e2e.root.parent / "r20_p1"
        r1 = p1 / "chk1"
        p2 = e2e.root.parent / "r20_p2"
        r2 = p2 / "chk2"
        for d in (p1, r1, p2, r2):
            d.mkdir(parents=True)
            e2e.os_.permissions.secure_directory(d)

        def _vol_id(p: Path) -> str:
            res = p.resolve()
            for marker_p in (p1, p2):
                try:
                    res.relative_to(marker_p.resolve())
                    return "vol_b"
                except ValueError:
                    pass
            return "vol_a"

        monkeypatch.setattr(
            e2e.os_.physical,
            "same_volume",
            lambda a, b: (_vol_id(a) == _vol_id(b)),
        )
        f1 = r1 / "R1.md"
        f1.write_bytes(b"U0 r1\n")
        f2 = r2 / "R2_NEW.md"
        prop_2 = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=case,
            resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(r1, "R1.md", b"U1 r1\n", ManagedFormat.RAW, "r1"),
                TargetWriteInput(r2, "R2_NEW.md", b"U1 r2\n", ManagedFormat.RAW, "r2"),
            ),
        )
        e2e.svc.apply_proposal(
            prop_2.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt,
                store_id,
                prop_2,
                action=ApprovalAction.APPLY,
                recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        plan_2 = e2e.svc.plan_rollback_targets(prop_2.proposal_id)
        rb_2 = _sign_proposal_msg(
            e2e.rt,
            store_id,
            e2e.svc.get_proposal(prop_2.proposal_id),
            action=ApprovalAction.ROLLBACK,
            recovery_scope=RecoveryScope.ROLLBACK,
            target_files=plan_2.target_files,
            resource_digests=plan_2.resource_digests,
        )
        orig_u_2: Callable[[ApplyJournal], ApplyJournal] = e2e.proposals.update_journal

        def _crash_after_r1(j: ApplyJournal) -> ApplyJournal:
            saved = orig_u_2(j)
            if (
                saved.direction is JournalDirection.ROLLBACK
                and saved.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
                and saved.files[1].phase is FileJournalPhase.PLANNED
            ):
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after r1 before delete-only r2")
            return saved

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_after_r1)
        with pytest.raises(BrainError):
            e2e.svc.rollback_applied_proposal(
                prop_2.proposal_id,
                approval=rb_2,
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                plan=plan_2,
            )
        jid_2 = e2e.svc.get_proposal(prop_2.proposal_id).active_journal_id or ""
        j_2 = e2e.proposals.get_journal(jid_2)
        tag = hashlib.sha256(OWNER.encode("utf-8")).hexdigest()[:12]
        expected_p2_stg = p2 / f".ensemble-brain-apply-{tag}" / jid_2
        resolved_del = resolve_entry_staging_dir(
            j_2.files[1],
            entries=j_2.files,
            journal_staging_dir=j_2.staging_dir,
            journal_id=jid_2,
            os_=e2e.os_,
            owner_id=OWNER,
            data_root=e2e.root,
        )
        assert resolved_del == expected_p2_stg
        # Also verify resolve_entry_staging_dir with cross-volume mismatch without owner_id fails closed
        cross_p1_entry = dataclasses.replace(j_2.files[1], target_root=str(e2e.checkout))
        with pytest.raises(BrainError) as xv_exc:
            resolve_entry_staging_dir(
                cross_p1_entry,
                entries=(cross_p1_entry,),
                journal_staging_dir=j_2.staging_dir,
                journal_id=jid_2,
                os_=e2e.os_,
                owner_id=None,
                data_root=None,
            )
        assert xv_exc.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        monkeypatch.setattr(e2e.proposals, "update_journal", orig_u_2)
        rep_2 = reconcile_and_classify_journals(
            e2e.proposals,
            e2e.authority,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        monkeypatch.undo()
        assert rep_2.rolled_back_journals == 1
        assert f1.read_bytes() == b"U0 r1\n" and not f2.exists()
        assert list(expected_p2_stg.parent.parent.glob(".ensemble-brain-apply-*"))
        return

    # f5_same_volume_error_fails_closed
    def _err_same_vol(_a: Path, _b: Path) -> bool:
        raise OSError("same_volume probe failed")

    monkeypatch.setattr(e2e.os_.physical, "same_volume", _err_same_vol)
    with pytest.raises(BrainError) as sv_exc:
        select_staging_dir(e2e.checkout, e2e.root, "j-r20-err", OWNER, e2e.os_)
    assert sv_exc.value.code is ErrorCode.CAPABILITY_UNAVAILABLE

    sample_entry = FileJournalEntry(
        normalized_rel_path="R20_SV.md",
        target_root=str(e2e.checkout),
        managed_format=ManagedFormat.RAW,
        slice_id="r1",
        original=FileOriginalState.PRESENT,
        phase=FileJournalPhase.PLANNED,
        original_digest=digest_bytes(b"x"),
        original_physical_id=None,
        replacement_digest=digest_bytes(b"y"),
        replacement_staging_path="",
        backup_path=None,
    )
    with pytest.raises(BrainError) as res_exc:
        resolve_entry_staging_dir(
            sample_entry,
            entries=(sample_entry,),
            journal_staging_dir=str(e2e.root / "apply_staging" / "j-r20-err"),
            journal_id="j-r20-err",
            os_=e2e.os_,
            owner_id=OWNER,
            data_root=e2e.root,
        )
    monkeypatch.undo()
    assert res_exc.value.code is ErrorCode.CAPABILITY_UNAVAILABLE


@pytest.fixture(scope="module")
def _wal_race_template() -> Iterator[dict[str, Any] | None]:
    if sys.platform != "win32":
        yield None
        return

    clock = FakeClock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC))
    os_ = os_adapters(clock=clock)
    root_tmp = Path(os.environ["LOCALAPPDATA"]) / "superbrain-tests" / f"wal-tpl-{uuid.uuid4()}"
    root_tmp.mkdir(parents=True)
    os_.permissions.secure_directory(root_tmp)
    try:
        old_store_migs = KERNEL_STORE_MIGRATIONS[:8]
        old_policy_migs = KERNEL_POLICY_MIGRATIONS[:5]
        handlers, kinds = kernel_store_extensions()
        priv, signer_enr = _ssh_signer_key(OWNER)

        checkout = root_tmp / "checkout"
        home = root_tmp / "home"
        checkout.mkdir()
        home.mkdir()
        os_.permissions.secure_directory(checkout)
        os_.permissions.secure_directory(home)

        seed_root = root_tmp / "root_85_v1"
        v1_kinds = tuple(
            EntryKind(k.kind, 1, k.fields, k.enums, nullable=k.nullable, reserved=k.reserved)
            for k in _proposal_schema.KERNEL_PROPOSAL_KINDS
        )
        orig_kinds = _proposal_schema.KERNEL_PROPOSAL_KINDS
        orig_hv = _proposal_schema.ProposalProjectionHandler.handler_version
        _proposal_schema.KERNEL_PROPOSAL_KINDS = v1_kinds
        _proposal_schema.ProposalProjectionHandler.handler_version = 1
        try:
            v1_handlers, v1_all_kinds = kernel_store_extensions()
            rt_v1 = open_runtime(
                seed_root,
                os_,
                handlers=v1_handlers,
                kinds=v1_all_kinds,
                store_migrations=old_store_migs,
                policy_migrations=old_policy_migs,
            )
            try:
                signer = rt_v1.policy.enroll_first_signer(signer_enr)
                store_id = rt_v1.store.store_id
                t1 = checkout / "WAL_BASE.md"
                t1.write_bytes(b"U0 wal base\n")
                os_.permissions.secure_file(t1)
                grant(t1, _USERS_SID, _FILE_GENERIC_READ)
                svc_v1 = ReviewApplyService(
                    StoreProposalAdapter(rt_v1.store, os_),
                    PolicyApplyAuthority(rt_v1.policy),
                    os_,
                    data_root=seed_root,
                    home_dir=home,
                    config_merger=SharedConfigMergerAdapter(),
                )
                p1 = svc_v1.create_proposal(
                    owner_id=OWNER,
                    kind="bootstrap",
                    reason="wal v1 base",
                    resources=(RiskResource("c2"),),
                    targets=(TargetWriteInput(checkout, "WAL_BASE.md", b"U1 wal base\n", ManagedFormat.RAW, "r1"),),
                )
                svc_v1.apply_proposal(
                    p1.proposal_id,
                    approval=_sign_proposal_msg(
                        rt_v1,
                        store_id,
                        p1,
                        action=ApprovalAction.APPLY,
                        recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                    ),
                    signer_id=signer.signer_id,
                    channel=ApprovalChannel.SSH_KEY,
                )
                v8_bak = create_store_backup(rt_v1.store, os_, clock.now())
                v5_bak = create_policy_backup(rt_v1.policy, os_, clock.now())
            finally:
                rt_v1.close()
        finally:
            _proposal_schema.KERNEL_PROPOSAL_KINDS = orig_kinds
            _proposal_schema.ProposalProjectionHandler.handler_version = orig_hv

        yield {
            "seed_root": seed_root,
            "v8_bak": v8_bak,
            "v5_bak": v5_bak,
            "store_id": store_id,
            "signer_id": signer.signer_id,
            "priv": priv,
            "home": home,
            "checkout": checkout,
        }
    finally:
        shutil.rmtree(root_tmp, ignore_errors=True)


@_WINDOWS_ONLY
@pytest.mark.parametrize(
    ("wal_mode", "race_kind"),
    [
        ("wal_with_shm", "store"),
        ("wal_with_shm", "policy"),
        ("wal_without_shm", "store"),
        ("wal_without_shm", "policy"),
    ],
)
def test_windows_real_wal_holder_race_fence_blocks_before_nonce_consume(
    trusted_tmp: Path,
    _wal_race_template: dict[str, Any] | None,
    monkeypatch: pytest.MonkeyPatch,
    wal_mode: Literal["wal_with_shm", "wal_without_shm"],
    race_kind: Literal["store", "policy"],
) -> None:
    assert _wal_race_template is not None
    clock = FakeClock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC))
    os_ = os_adapters(clock=clock)
    old_store_migs = KERNEL_STORE_MIGRATIONS[:8]
    old_policy_migs = KERNEL_POLICY_MIGRATIONS[:5]
    backend = ensure_maintenance_backend()

    store_id = str(_wal_race_template["store_id"])
    signer_id = str(_wal_race_template["signer_id"])
    priv = _wal_race_template["priv"]
    home: Path = _wal_race_template["home"]
    checkout: Path = _wal_race_template["checkout"]
    race_bak: Path = _wal_race_template["v8_bak"] if race_kind == "store" else _wal_race_template["v5_bak"]

    race_root = trusted_tmp / f"wal_{wal_mode}_{race_kind}"
    shutil.copytree(_wal_race_template["seed_root"], race_root)
    os_.permissions.secure_directory(race_root)
    dr_race = DataRoot.at(race_root)

    # Confirm preflight passes on (8, 5) + journal v1 and record baseline epoch/generation/subject.
    backend.verify_offline_backup_and_ceilings(
        race_root,
        os_,
        target=race_kind,
        backup=race_bak,
        store_id=store_id,
        store_migrations=old_store_migs,
        policy_migrations=old_policy_migs,
    )
    msg_r, payload_r = _sign_restore_payload(
        race_root, store_id, signer_id, priv, clock, os_, race_kind, race_bak, old_store_migs, old_policy_migs
    )
    gen_r_before = _policy_trust_generation(dr_race.policy_db)
    re_epoch_before = read_restore_epoch(dr_race, schema_version=8, os_=os_)
    probe_lease = acquire_writer_unbumped(dr_race, os_)
    try:
        epoch_before = probe_lease.state().writer_epoch
    finally:
        probe_lease.release()

    race_target_name = f"WAL_RACE_{wal_mode}_{race_kind}.md"
    race_target = checkout / race_target_name
    race_target.write_bytes(b"U0 real wal race\n")
    os_.permissions.secure_file(race_target)
    grant(race_target, _USERS_SID, _FILE_GENERIC_READ)

    holder_script = "\n".join(
        [
            "import datetime, json, pathlib, sqlite3, sys",
            "src_dir = pathlib.Path(sys.argv[1]).resolve()",
            "sys.path.insert(0, str(src_dir))",
            "from superbrain.adapters.harness_config.merger import SharedConfigMergerAdapter",
            "from superbrain.adapters.os import os_adapters",
            "from superbrain.application.review_apply import ReviewApplyService, TargetWriteInput",
            "from superbrain.composition.kernel_projections import kernel_store_extensions",
            "from superbrain.core._kernel_approval import (",
            "    RISK_POLICY_VERSION, ApprovalAction, ApprovalChannel, ApprovalMessage, RecoveryScope, RiskResource,",
            ")",
            "from superbrain.core.proposals import ManagedFormat",
            "from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS",
            "from superbrain.storage.layout import DataRoot",
            "from superbrain.storage.policy_store import PolicyStore",
            "from superbrain.storage.proposals import PolicyApplyAuthority, StoreProposalAdapter",
            "from superbrain.storage.store import Store",
            "from superbrain.storage.writer import acquire_writer_unbumped",
            "cfg = json.loads(pathlib.Path(sys.argv[2]).read_text(encoding='utf-8'))",
            "class FixedClock:",
            "    def __init__(self):",
            "        self._dt = datetime.datetime(2026, 11, 29, 12, 0, tzinfo=datetime.timezone.utc)",
            "    def now(self):",
            "        self._dt += datetime.timedelta(seconds=1)",
            "        return self._dt",
            "os_ = os_adapters(clock=FixedClock())",
            "dr = DataRoot.at(pathlib.Path(cfg['root']))",
            "lease = acquire_writer_unbumped(dr, os_)",
            "print('LOCKED', flush=True)",
            "cmd = sys.stdin.readline().strip()",
            "assert cmd == 'COMMIT', cmd",
            "con_hold = sqlite3.connect(f'{dr.store_db.absolute().as_uri()}?mode=ro', uri=True)",
            "con_hold.execute('BEGIN DEFERRED')",
            "con_hold.execute('SELECT COUNT(*) FROM ledger').fetchone()",
            "handlers, kinds = kernel_store_extensions()",
            "pol = PolicyStore.open(dr, lease, os_, migrations=KERNEL_POLICY_MIGRATIONS[:5])",
            "st = Store.open(",
            "    dr, lease, os_, pol, handlers=handlers, kinds=kinds, migrations=KERNEL_STORE_MIGRATIONS[:8],",
            ")",
            "try:",
            "    svc = ReviewApplyService(",
            "        StoreProposalAdapter(st, os_), PolicyApplyAuthority(pol), os_,",
            "        data_root=dr.root, home_dir=pathlib.Path(cfg['home']),",
            "        config_merger=SharedConfigMergerAdapter(),",
            "    )",
            "    t_w = TargetWriteInput(",
            "        pathlib.Path(cfg['checkout']), cfg['target_name'],",
            "        b'U1 real wal race\\n', ManagedFormat.RAW, 'r1',",
            "    )",
            "    prop = svc.create_proposal(",
            "        owner_id=cfg['owner'], kind='bootstrap', reason='real wal race',",
            "        resources=(RiskResource('c2'),), targets=(t_w,),",
            "    )",
            "    iss = pol.issue_nonce(",
            "        action=ApprovalAction.APPLY, subject_id=prop.proposal_id, risk_level=prop.risk_level,",
            "    )",
            "    msg = ApprovalMessage(",
            "        store_id=cfg['store_id'], owner_id=cfg['owner'], trust_generation=iss.trust_generation,",
            "        action=ApprovalAction.APPLY, subject_id=prop.proposal_id,",
            "        subject_revision=prop.subject_revision, resource_digests=prop.resource_digests,",
            "        target_files=prop.to_target_files(), risk_level=iss.risk_level,",
            "        risk_policy_version=RISK_POLICY_VERSION,",
            "        recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK, nonce=iss.nonce, expires_at=iss.expires_at,",
            "    )",
            "    svc.apply_proposal(",
            "        prop.proposal_id, approval=msg, signer_id=cfg['signer_id'], channel=ApprovalChannel.SSH_KEY,",
            "    )",
            "finally:",
            "    st.close()",
            "    pol.close()",
            "if cfg['wal_mode'] == 'wal_without_shm':",
            "    con_hold.close()",
            "    shm = dr.store_db.with_name('brain.db-shm')",
            "    if shm.exists():",
            "        shm.unlink()",
            "    lease.release()",
            "    print('COMMITTED', flush=True)",
            "else:",
            "    lease.release()",
            "    print('COMMITTED', flush=True)",
            "    sys.stdin.readline()",
            "    con_hold.close()",
        ]
    )
    holder_cfg = trusted_tmp / f"wal_holder_{wal_mode}_{race_kind}.json"
    holder_cfg.write_text(
        json.dumps(
            {
                "root": str(race_root),
                "store_id": store_id,
                "owner": OWNER,
                "signer_id": signer_id,
                "home": str(home),
                "checkout": str(checkout),
                "target_name": race_target_name,
                "wal_mode": wal_mode,
            }
        ),
        encoding="utf-8",
    )
    src_under_test = Path(_maintenance_adapter.__file__).resolve().parents[2]
    proc = subprocess.Popen(
        [sys.executable, "-I", "-c", holder_script, str(src_under_test), str(holder_cfg)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None and proc.stdin is not None
        line1 = proc.stdout.readline().strip()
        assert line1 == "LOCKED", (
            f"holder failed to lock: {line1!r} stderr={proc.stderr.read() if proc.stderr else ''!r}"
        )

        orig_acquire = cast(Any, _maintenance_adapter).acquire_writer_unbumped
        race_fired = [False]
        post_race_snaps: dict[str, dict[str, str]] = {}

        def _handoff_at_acquire(root_obj: DataRoot, adapters_obj: Any, **kw: Any) -> Any:
            if not race_fired[0] and root_obj.root == race_root:
                race_fired[0] = True
                assert proc.stdin is not None and proc.stdout is not None
                proc.stdin.write("COMMIT\n")
                proc.stdin.flush()
                ack = proc.stdout.readline().strip()
                assert ack == "COMMITTED", (
                    f"holder failed commit: {ack!r} stderr={proc.stderr.read() if proc.stderr else ''!r}"
                )
                if wal_mode == "wal_without_shm":
                    assert proc.wait(timeout=10) == 0

                wal_file = dr_race.store_db.with_name("brain.db-wal")
                shm_file = dr_race.store_db.with_name("brain.db-shm")
                assert wal_file.exists() and wal_file.stat().st_size > 32
                if wal_mode == "wal_with_shm":
                    assert shm_file.exists()
                else:
                    assert not shm_file.exists()

                lease_now = orig_acquire(root_obj, adapters_obj, **kw)
                assert lease_now.state().writer_epoch == epoch_before
                assert _policy_trust_generation(dr_race.policy_db) == gen_r_before
                post_race_snaps["store"] = {
                    k: v for k, v in digest_tree(dr_race.store_dir).items() if not k.endswith("-shm")
                }
                post_race_snaps["policy"] = {
                    k: v for k, v in digest_tree(dr_race.policy_dir).items() if not k.endswith("-shm")
                }
                return lease_now
            return orig_acquire(root_obj, adapters_obj, **kw)

        monkeypatch.setattr(_maintenance_adapter, "acquire_writer_unbumped", _handoff_at_acquire)
        with pytest.raises(BrainError) as race_exc:
            restore_offline(
                race_root,
                store_id,
                os_,
                target=race_kind,
                backup=race_bak,
                approval_payload=cast(Any, payload_r),
                ssh_verifier=make_lazy_ssh_verifier(os_),
                now=clock.now(),
                store_migrations=old_store_migs,
                policy_migrations=old_policy_migs,
                backend=backend,
            )
        monkeypatch.undo()

        assert race_fired[0] is True
        assert race_exc.value.code is ErrorCode.UNSUPPORTED_VERSION, (wal_mode, race_kind)
        if wal_mode == "wal_without_shm":
            assert not dr_race.store_db.with_name("brain.db-shm").exists()
        assert _pending_nonce_count(dr_race.policy_db, msg_r.nonce) == 1
        assert _policy_trust_generation(dr_race.policy_db) == gen_r_before
        lease_after = acquire_writer_unbumped(dr_race, os_)
        try:
            assert lease_after.state().writer_epoch == epoch_before
        finally:
            lease_after.release()
        assert read_restore_epoch(dr_race, schema_version=8, os_=os_) == re_epoch_before
        assert {
            k: v for k, v in digest_tree(dr_race.store_dir).items() if not k.endswith("-shm")
        } == post_race_snaps["store"]
        assert {
            k: v for k, v in digest_tree(dr_race.policy_dir).items() if not k.endswith("-shm")
        } == post_race_snaps["policy"]
    finally:
        if proc.poll() is None:
            try:
                if proc.stdin is not None:
                    proc.stdin.write("EXIT\n")
                    proc.stdin.flush()
                proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                proc.kill()
                proc.wait(timeout=5)


@pytest.mark.parametrize(
    ("caller", "mode"),
    [
        ("forward_apply", "grant_ended_blocks_revert"),
        ("forward_apply", "q25_denied_blocks_revert"),
        ("forward_apply", "parent_swapped_blocks_revert"),
        ("forward_apply", "valid_grant_and_q25_reverts_control"),
        ("applied_rollback", "grant_ended_blocks_revert"),
        ("applied_rollback", "q25_denied_blocks_revert"),
        ("applied_rollback", "parent_swapped_blocks_revert"),
        ("applied_rollback", "valid_grant_and_q25_reverts_control"),
        ("interrupted_rollback", "grant_ended_blocks_revert"),
        ("interrupted_rollback", "q25_denied_blocks_revert"),
        ("interrupted_rollback", "parent_swapped_blocks_revert"),
        ("interrupted_rollback", "valid_grant_and_q25_reverts_control"),
    ],
)
def test_r21_01_verified_move_to_backup_compensating_revert_gates(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    caller: str,
    mode: str,
) -> None:
    """R21-01: ``verified_move_to_backup`` must re-check active grant, Q25, and parent before revert."""
    from collections.abc import Callable

    import superbrain.application._review_apply_ops as ops_mod
    from superbrain.application._review_apply_continue import continue_apply_journal_impl

    store_id = e2e.rt.store.store_id
    real_publish = e2e.os_.publisher.publish
    real_pub_nr = cast(NoReplacePublisher, e2e.os_.publisher).publish_no_replace
    real_secure = e2e.os_.permissions.secure_file
    real_verify_bak = ops_mod.verify_backup_file

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    sub = e2e.checkout / f"sub_r21_1_{caller}_{mode}"
    sub.mkdir()
    e2e.os_.permissions.secure_directory(sub)
    rel = f"{sub.name}/T.md"
    fp = sub / "T.md"
    fp.write_bytes(b"U0 r21_1\n")
    if sys.platform == "win32":
        real_secure(fp)
        grant(fp, _USERS_SID, _FILE_GENERIC_READ)

    class _PreMoveStop(BaseException):
        pass

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason=f"r21_01_{caller}_{mode}",
        resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, rel, b"U1 r21_1\n", ManagedFormat.RAW, "r1"),),
    )

    if caller == "forward_apply":
        def _stop_before_bak_move(src: Path, dst: Path) -> None:
            if src == fp and dst.name.startswith("bak-"):
                raise _PreMoveStop("stop before bak move")
            real_publish(src, dst)

        monkeypatch.setattr(e2e.os_.publisher, "publish", _stop_before_bak_move)
        with pytest.raises(_PreMoveStop):
            e2e.svc.apply_proposal(
                prop.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    prop,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
        target_bak_prefix = "bak-"
        expected_revert_bytes = b"U0 r21_1\n"
    else:
        if caller == "applied_rollback":
            e2e.svc.apply_proposal(
                prop.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    prop,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
            plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
            rb_msg = _sign_proposal_msg(
                e2e.rt,
                store_id,
                e2e.svc.get_proposal(prop.proposal_id),
                action=ApprovalAction.ROLLBACK,
                recovery_scope=RecoveryScope.ROLLBACK,
                target_files=plan.target_files,
                resource_digests=plan.resource_digests,
            )

            def _stop_before_rb_bak(src: Path, dst: Path) -> None:
                if src == fp and dst.name.startswith("rb-bak-"):
                    raise _PreMoveStop("stop before rb-bak move")
                real_publish(src, dst)

            monkeypatch.setattr(e2e.os_.publisher, "publish", _stop_before_rb_bak)
            with pytest.raises(_PreMoveStop):
                e2e.svc.rollback_applied_proposal(
                    prop.proposal_id,
                    approval=rb_msg,
                    signer_id=e2e.signer.signer_id,
                    channel=ApprovalChannel.SSH_KEY,
                    plan=plan,
                )
            monkeypatch.undo()
            jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
            target_bak_prefix = "rb-bak-"
            expected_revert_bytes = b"U1 r21_1\n"
        else:
            orig_u: Callable[[ApplyJournal], ApplyJournal] = e2e.proposals.update_journal

            def _stop_after_rep_pub(j: ApplyJournal) -> ApplyJournal:
                saved = orig_u(j)
                if (
                    saved.direction is JournalDirection.APPLY
                    and saved.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
                ):
                    raise _PreMoveStop("stop after REPLACEMENT_PUBLISHED saved")
                return saved

            monkeypatch.setattr(e2e.proposals, "update_journal", _stop_after_rep_pub)
            with pytest.raises(_PreMoveStop):
                e2e.svc.apply_proposal(
                    prop.proposal_id,
                    approval=_sign_proposal_msg(
                        e2e.rt,
                        store_id,
                        prop,
                        action=ApprovalAction.APPLY,
                        recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                    ),
                    signer_id=e2e.signer.signer_id,
                    channel=ApprovalChannel.SSH_KEY,
                )
            monkeypatch.undo()
            jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
            target_bak_prefix = "rb-hold-"
            expected_revert_bytes = b"U1 r21_1\n"

    j_in = e2e.proposals.get_journal(jid)
    moved_bak: list[Path] = []
    fail_verify_once = [False]
    q25_deny = [False]
    pub_nr_reverts: list[tuple[Path, Path]] = []

    def _mut_on_bak_move(src: Path, dst: Path) -> None:
        real_publish(src, dst)
        if src == fp and dst.name.startswith(target_bak_prefix):
            moved_bak.append(dst)
            if mode == "grant_ended_blocks_revert":
                e2e.authority.end_recovery_grant(
                    grant_id=j_in.grant_id, reason="trust_reset", final_status="recovery_required"
                )
            elif mode == "q25_denied_blocks_revert":
                q25_deny[0] = True
            elif mode == "parent_swapped_blocks_revert":
                old_sub = sub.with_name(f"{sub.name}_old")
                sub.rename(old_sub)
                sub.mkdir()
                e2e.os_.permissions.secure_directory(sub)

    def _force_verify_fail_once(bak_path: Path, os_arg: Any, **kw: Any) -> bool:
        if moved_bak and bak_path == moved_bak[0] and not fail_verify_once[0]:
            fail_verify_once[0] = True
            return False
        return bool(real_verify_bak(bak_path, os_arg, **kw))

    def _spy_pub_nr(src: Path, dst: Path) -> None:
        if moved_bak and src == moved_bak[0] and dst == fp:
            pub_nr_reverts.append((src, dst))
        real_pub_nr(src, dst)

    def _q25(root_p: Path, rel_p: str) -> str:
        if q25_deny[0]:
            raise BrainError(ErrorCode.UNSAFE_PATH, "q25 denied before compensating revert")
        return ""

    monkeypatch.setattr(e2e.os_.publisher, "publish", _mut_on_bak_move)
    monkeypatch.setattr(ops_mod, "verify_backup_file", _force_verify_fail_once)
    monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _spy_pub_nr)

    with pytest.raises(BrainError):
        if caller == "forward_apply":
            continue_apply_journal_impl(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                journal_id=jid,
                check_q25_fn=_q25,
                now_fn=_done_utc,
                emit_crashpoints=False,
            )
        elif caller == "applied_rollback":
            run_applied_rollback_entries(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                prop=e2e.proposals.get_proposal(prop.proposal_id),
                journal=j_in,
                grant=e2e.authority.recovery_grant(j_in.grant_id),
                done_utc_fn=_done_utc,
                check_q25_fn=_q25,
                emit_crashpoints=False,
                resume=True,
                data_root=e2e.root,
            )
        else:
            execute_interrupted_rollback(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                now_utc=_done_utc(),
                done_utc_fn=_done_utc,
                journal_id=jid,
                check_q25_fn=_q25,
            )
    monkeypatch.undo()

    assert len(moved_bak) == 1
    assert fail_verify_once[0] is True
    j_end = e2e.svc.get_journal(jid)
    assert j_end.status is ProposalStatus.RECOVERY_REQUIRED
    assert j_end.files[0].phase is FileJournalPhase.CONFLICT

    if mode == "valid_grant_and_q25_reverts_control":
        assert pub_nr_reverts == [(moved_bak[0], fp)]
        assert fp.read_bytes() == expected_revert_bytes
        assert not moved_bak[0].exists()
        if caller != "interrupted_rollback":
            assert j_end.files[0].backup_path is None
    else:
        assert not pub_nr_reverts, f"compensating publish_no_replace ran despite {mode} on {caller}"
        assert not fp.exists()
        assert moved_bak[0].exists()
        if caller != "interrupted_rollback":
            assert j_end.files[0].backup_path == str(moved_bak[0])


@pytest.mark.parametrize(
    ("position", "original_state"),
    [
        ("final_entry", "present"),
        ("middle_entry", "present"),
        ("final_entry", "absent"),
        ("absent_grant_ended_blocks_mode", "absent"),
        ("absent_q25_denied_blocks_mode", "absent"),
    ],
)
def test_r21_02_forward_continue_resume_restores_file_mode(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    position: str,
    original_state: str,
) -> None:
    """R21-02: forward continue resume must restore ``original_mode`` after publish crash before closing ``APPLIED``."""
    from superbrain.application._review_apply_continue import continue_apply_journal_impl

    store_id = e2e.rt.store.store_id
    real_file_mode = e2e.os_.permissions.file_mode
    real_restore_mode = e2e.os_.permissions.restore_file_mode

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    targets: list[TargetWriteInput] = []
    if position == "middle_entry":
        f0 = e2e.checkout / f"R21_2_{position}_0.md"
        f0.write_bytes(b"U0 mid\n")
        if sys.platform != "win32":
            os.chmod(f0, _USER_MODE)
        f1 = e2e.checkout / f"R21_2_{position}_1.md"
        f1.write_bytes(b"U0 tail\n")
        if sys.platform != "win32":
            os.chmod(f1, _USER_MODE)
        targets.append(TargetWriteInput(e2e.checkout, f0.name, b"U1 mid\n", ManagedFormat.RAW, "r1"))
        targets.append(TargetWriteInput(e2e.checkout, f1.name, b"U1 tail\n", ManagedFormat.RAW, "r2"))
        crashed_tgt = f0
        crashed_idx = 0
    else:
        crashed_tgt = e2e.checkout / f"R21_2_{position}_{original_state}.md"
        if original_state == "present":
            crashed_tgt.write_bytes(b"U0 final\n")
            if sys.platform != "win32":
                os.chmod(crashed_tgt, _USER_MODE)
        targets.append(TargetWriteInput(e2e.checkout, crashed_tgt.name, b"U1 final\n", ManagedFormat.RAW, "r1"))
        crashed_idx = 0

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason=f"r21_02_{position}_{original_state}",
        resources=(RiskResource("c2"),),
        targets=tuple(targets),
    )

    class _CrashBeforeMode(BaseException):
        pass

    import superbrain.application._review_apply_continue as _rac_mod

    real_crashpoint = cast(Any, _rac_mod).crashpoint

    def _mode_override(path: Path) -> int | None:
        m = real_file_mode(path)
        return _USER_MODE if (m is None and path == crashed_tgt) else m

    def _crash_in_restore_mode(path: Path, mode: int | None) -> None:
        if path == crashed_tgt:
            raise _CrashBeforeMode("crash right after publish_no_replace before restore_file_mode")
        real_restore_mode(path, mode)

    def _crash_after_publish(name: str) -> None:
        if name == "apply.after_publish_before_phase":
            raise _CrashBeforeMode("crash right after publish_no_replace before phase save")
        real_crashpoint(name)

    monkeypatch.setattr(e2e.os_.permissions, "file_mode", _mode_override)
    if original_state == "absent":
        monkeypatch.setattr(_rac_mod, "crashpoint", _crash_after_publish)
    else:
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _crash_in_restore_mode)
    with pytest.raises(_CrashBeforeMode):
        e2e.svc.apply_proposal(
            prop.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt, store_id, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
    monkeypatch.undo()

    jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
    j_mid = e2e.proposals.get_journal(jid)
    assert j_mid.files[crashed_idx].phase is not FileJournalPhase.REPLACEMENT_PUBLISHED
    if original_state == "present":
        assert j_mid.files[crashed_idx].original_mode == _USER_MODE
    assert crashed_tgt.exists()

    if position in ("absent_grant_ended_blocks_mode", "absent_q25_denied_blocks_mode"):
        if original_state == "absent":
            e2e.proposals.update_journal(
                ApplyJournal(
                    journal_id=j_mid.journal_id,
                    proposal_id=j_mid.proposal_id,
                    direction=j_mid.direction,
                    status=j_mid.status,
                    grant_id=j_mid.grant_id,
                    staging_dir=j_mid.staging_dir,
                    files=(dataclasses.replace(j_mid.files[0], original_mode=_USER_MODE),),
                    created_at=j_mid.created_at,
                    updated_at=_done_utc(),
                )
            )
        mode_calls_blocked: list[tuple[Path, int | None]] = []
        q25_calls = [0]
        deny_q25 = [False]
        digest_hook_hit = [False]
        orig_file_digest = cast(Any, _rac_mod).file_digest

        def _spy_mode_blocked(path: Path, mode: int | None) -> None:
            mode_calls_blocked.append((path, mode))
            real_restore_mode(path, mode)

        def _spy_file_digest(path: Path) -> str:
            res = str(orig_file_digest(path))
            if path == crashed_tgt and not digest_hook_hit[0]:
                digest_hook_hit[0] = True
                # Top-of-loop active-grant and Q25 checks already passed before this digest check.
                if position == "absent_grant_ended_blocks_mode":
                    e2e.authority.end_recovery_grant(
                        grant_id=j_mid.grant_id, reason="trust_reset", final_status="recovery_required"
                    )
                else:
                    deny_q25[0] = True
            return res

        def _check_q25_per_phase(_r: Path, _rel: str) -> str:
            q25_calls[0] += 1
            if deny_q25[0]:
                raise BrainError(ErrorCode.UNSAFE_PATH, "q25 revoked after top-of-loop before mode restore")
            return ""

        monkeypatch.setattr(_rac_mod, "file_digest", _spy_file_digest)
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _spy_mode_blocked)
        with pytest.raises(BrainError):
            continue_apply_journal_impl(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                journal_id=jid,
                check_q25_fn=_check_q25_per_phase,
                now_fn=_done_utc,
                emit_crashpoints=False,
            )
        monkeypatch.undo()
        assert digest_hook_hit[0] is True
        expected_q25 = 1 if position == "absent_grant_ended_blocks_mode" else 2
        assert q25_calls[0] == expected_q25
        assert not mode_calls_blocked
        return

    if original_state == "absent":
        e2e.proposals.update_journal(
            ApplyJournal(
                journal_id=j_mid.journal_id,
                proposal_id=j_mid.proposal_id,
                direction=j_mid.direction,
                status=j_mid.status,
                grant_id=j_mid.grant_id,
                staging_dir=j_mid.staging_dir,
                files=(dataclasses.replace(j_mid.files[0], original_mode=_USER_MODE),),
                created_at=j_mid.created_at,
                updated_at=_done_utc(),
            )
        )

    mode_restores: list[tuple[Path, int | None]] = []

    def _spy_restore_mode(path: Path, mode: int | None) -> None:
        mode_restores.append((path, mode))
        real_restore_mode(path, mode)

    monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _spy_restore_mode)
    res = continue_apply_journal_impl(
        e2e.proposals,
        e2e.authority,
        e2e.os_,
        journal_id=jid,
        check_q25_fn=lambda _r, _rel: "",
        now_fn=_done_utc,
        emit_crashpoints=False,
    )
    monkeypatch.undo()
    assert res.status is ProposalStatus.APPLIED
    assert (crashed_tgt, _USER_MODE) in mode_restores
    if sys.platform != "win32" and original_state == "present":
        assert stat.S_IMODE(crashed_tgt.stat().st_mode) == _USER_MODE


@_WINDOWS_ONLY
@pytest.mark.parametrize(
    "case",
    [
        "trust_generation_changed",
        "grant_missing",
        "grant_ended",
        "scope_mismatch",
        "active_grant_resume",
        "posix_weak_sync_false_does_not_wedge",
    ],
)
def test_r21_03_unlink_sync_durability_across_startup_grant_changes(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R21-03: post-unlink resume MUST run ``sync_directory(bak.parent)`` even if grant ended/changed before startup."""
    real_pub_nr = cast(NoReplacePublisher, e2e.os_.publisher).publish_no_replace
    real_sync_dir = e2e.os_.publisher.sync_directory

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    pid, p_tgt, bak, pre_acl = _r18_seed_hardened_planned(e2e, monkeypatch, f"R21_3_{case}")
    jid = e2e.svc.get_proposal(pid).active_journal_id or ""
    j_in = e2e.proposals.get_journal(jid)

    def _link_partial(src: Path, dst: Path) -> None:
        if src == bak and dst == p_tgt:
            os.link(src, dst)
            raise OSError("unlink failed after hardlink")
        real_pub_nr(src, dst)

    monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _link_partial)
    with pytest.raises(BrainError):
        run_applied_rollback_entries(
            e2e.proposals,
            e2e.authority,
            e2e.os_,
            prop=e2e.proposals.get_proposal(pid),
            journal=j_in,
            grant=e2e.authority.recovery_grant(j_in.grant_id),
            done_utc_fn=_done_utc,
            check_q25_fn=None,
            emit_crashpoints=False,
            resume=True,
            data_root=e2e.root,
        )
    monkeypatch.undo()
    assert p_tgt.exists() and bak.exists()

    class _KillAfterUnlink(BaseException):
        pass

    def _crash_post_unlink(directory: Path) -> None:
        if directory == bak.parent and not bak.exists():
            raise _KillAfterUnlink("crash right after unlink before sync_directory")
        real_sync_dir(directory)

    monkeypatch.setattr(e2e.os_.publisher, "sync_directory", _crash_post_unlink)
    with pytest.raises(_KillAfterUnlink):
        run_applied_rollback_entries(
            e2e.proposals,
            e2e.authority,
            e2e.os_,
            prop=e2e.proposals.get_proposal(pid),
            journal=e2e.proposals.get_journal(jid),
            grant=e2e.authority.recovery_grant(j_in.grant_id),
            done_utc_fn=_done_utc,
            check_q25_fn=None,
            emit_crashpoints=False,
            resume=True,
            data_root=e2e.root,
        )
    monkeypatch.undo()
    assert not bak.exists() and p_tgt.exists()

    if case == "trust_generation_changed":
        e2e.rt.policy._db.execute("UPDATE trust SET generation = generation + 1 WHERE id = 1")
        e2e.rt.policy._db.commit()
    elif case == "grant_missing":
        e2e.rt.policy._db.execute("DELETE FROM recovery_grant WHERE grant_id = ?", (j_in.grant_id,))
        e2e.rt.policy._db.commit()
    elif case == "grant_ended":
        e2e.authority.end_recovery_grant(
            grant_id=j_in.grant_id, reason="trust_reset", final_status="recovery_required"
        )
    elif case == "scope_mismatch":
        e2e.rt.policy._db.execute(
            "UPDATE recovery_grant SET recovery_scope = 'continue' WHERE grant_id = ?", (j_in.grant_id,)
        )
        e2e.rt.policy._db.commit()

    sync_calls: list[Path] = []

    if case == "posix_weak_sync_false_does_not_wedge":
        def _weak_sync_false(directory: Path) -> bool:
            sync_calls.append(directory)
            return False

        monkeypatch.setattr(e2e.os_.publisher, "_sync_dir", _weak_sync_false)
        rep_w = reconcile_and_classify_journals(
            e2e.proposals,
            e2e.authority,
            e2e.os_,
            data_root=e2e.root,
            home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        monkeypatch.undo()
        assert bak.parent in sync_calls
        assert rep_w.recovery_required_journals == 1
        j_w = e2e.svc.get_journal(jid)
        assert j_w.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_w.files[0].backup_path is None
        return

    def _fail_sync(directory: Path) -> None:
        sync_calls.append(directory)
        if directory == bak.parent:
            raise BrainError(ErrorCode.IO_ERROR, "simulated sync failure during startup recovery")
        real_sync_dir(directory)

    monkeypatch.setattr(e2e.os_.publisher, "sync_directory", _fail_sync)
    reconcile_and_classify_journals(
        e2e.proposals,
        e2e.authority,
        e2e.os_,
        data_root=e2e.root,
        home_dir=e2e.home,
        config_merger=SharedConfigMergerAdapter(),
    )
    monkeypatch.undo()
    assert bak.parent in sync_calls
    j_still_open = e2e.svc.get_journal(jid)
    assert j_still_open.status is ProposalStatus.ROLLING_BACK
    assert j_still_open.files[0].phase is FileJournalPhase.PLANNED
    assert j_still_open.files[0].backup_path == str(bak)
    if case in ("active_grant_resume", "scope_mismatch"):
        assert e2e.authority.recovery_grant(j_in.grant_id).state == "active"

    sync_calls_2: list[Path] = []

    def _spy_ok_sync(directory: Path) -> None:
        sync_calls_2.append(directory)
        real_sync_dir(directory)

    monkeypatch.setattr(e2e.os_.publisher, "sync_directory", _spy_ok_sync)
    rep_2 = reconcile_and_classify_journals(
        e2e.proposals,
        e2e.authority,
        e2e.os_,
        data_root=e2e.root,
        home_dir=e2e.home,
        config_merger=SharedConfigMergerAdapter(),
    )
    monkeypatch.undo()
    assert bak.parent in sync_calls_2
    assert rep_2.recovery_required_journals == 1
    j_end = e2e.svc.get_journal(jid)
    assert j_end.status is ProposalStatus.RECOVERY_REQUIRED
    assert j_end.files[0].backup_path is None
    assert e2e.os_.permissions.file_acl(p_tgt) == pre_acl


@pytest.mark.parametrize(
    "case",
    [
        "deleted_published_moved_back_to_rep_rejected",
        "restored_published_moved_back_to_rep_rejected",
        "multifile_final_verify_rejects_hold_moved_to_rep",
        "deleted_truly_unpublished_rep_control_passes",
        "restored_truly_unpublished_control_passes",
    ],
)
def test_r21_04_interrupted_rollback_settled_hold_rejects_rep_fallback(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R21-04: settled interrupted-rollback entries that moved ``rb-hold-*`` must reject ``rep-*`` fallback."""
    from collections.abc import Callable

    store_id = e2e.rt.store.store_id
    real_publish = e2e.os_.publisher.publish
    real_pub_nr = cast(NoReplacePublisher, e2e.os_.publisher).publish_no_replace
    real_secure = e2e.os_.permissions.secure_file

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    f0 = e2e.checkout / f"R21_4_{case}_0.md"
    f0.write_bytes(b"U0 z\n")
    if sys.platform == "win32":
        real_secure(f0)
        grant(f0, _USERS_SID, _FILE_GENERIC_READ)

    f1 = e2e.checkout / f"R21_4_{case}_1.md"
    is_restored_case = case in (
        "restored_published_moved_back_to_rep_rejected",
        "restored_truly_unpublished_control_passes",
    )
    if is_restored_case:
        f1.write_bytes(b"U0 one\n")
        if sys.platform == "win32":
            real_secure(f1)
            grant(f1, _USERS_SID, _FILE_GENERIC_READ)

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason=case,
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, f0.name, b"U1 z\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, f1.name, b"U1 one\n", ManagedFormat.RAW, "r2"),
        ),
    )
    orig_u: Callable[[ApplyJournal], ApplyJournal] = e2e.proposals.update_journal

    def _crash_apply(j: ApplyJournal) -> ApplyJournal:
        saved = orig_u(j)
        if saved.direction is not JournalDirection.APPLY:
            return saved
        if case in (
            "deleted_published_moved_back_to_rep_rejected",
            "restored_published_moved_back_to_rep_rejected",
            "multifile_final_verify_rejects_hold_moved_to_rep",
        ):
            if saved.files[1].phase is FileJournalPhase.REPLACEMENT_PUBLISHED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after both published")
        elif case == "deleted_truly_unpublished_rep_control_passes":
            if saved.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop before absent entry 1 published")
        else:  # restored_truly_unpublished_control_passes
            if saved.files[1].phase is FileJournalPhase.ORIGINAL_MOVED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop at ORIGINAL_MOVED before publish entry 1")
        return saved

    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_apply)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt, store_id, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
    monkeypatch.undo()
    jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
    j_apply = e2e.proposals.get_journal(jid)
    rep_1 = Path(j_apply.files[1].replacement_staging_path)
    hold_1 = rep_1.parent / "rb-hold-1"

    if case == "multifile_final_verify_rejects_hold_moved_to_rep":
        swapped_to_rep = [False]

        def _tamper_hold_before_final(src: Path, dst: Path) -> None:
            real_pub_nr(src, dst)
            if dst == f0 and src.name.startswith("bak-") and not swapped_to_rep[0]:
                swapped_to_rep[0] = True
                assert hold_1.exists() and not rep_1.exists()
                real_publish(hold_1, rep_1)

        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _tamper_hold_before_final)
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
            )
        monkeypatch.undo()
        assert swapped_to_rep[0] is True
        j_end = e2e.svc.get_journal(jid)
        assert j_end.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_end.files[1].phase is FileJournalPhase.CONFLICT
        return

    settled_target = FileJournalPhase.RESTORED if is_restored_case else FileJournalPhase.DELETED

    def _crash_after_entry1_settled(j: ApplyJournal) -> ApplyJournal:
        saved = orig_u(j)
        if saved.status is ProposalStatus.ROLLING_BACK and saved.files[1].phase is settled_target:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after entry 1 settled")
        return saved

    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_after_entry1_settled)
    with pytest.raises(BrainError):
        execute_interrupted_rollback(
            e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
        )
    monkeypatch.undo()
    j_mid = e2e.svc.get_journal(jid)
    assert j_mid.files[1].phase is settled_target

    if case in ("deleted_truly_unpublished_rep_control_passes", "restored_truly_unpublished_control_passes"):
        assert not hold_1.exists() and rep_1.exists()
        res_ok = execute_interrupted_rollback(
            e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
        )
        assert res_ok.status is ProposalStatus.ROLLED_BACK
        assert f0.read_bytes() == b"U0 z\n"
        if is_restored_case:
            assert f1.read_bytes() == b"U0 one\n"
        else:
            assert not f1.exists()
        return

    assert hold_1.exists() and not rep_1.exists()
    real_publish(hold_1, rep_1)
    assert not hold_1.exists() and rep_1.exists()

    with pytest.raises(BrainError):
        execute_interrupted_rollback(
            e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
        )
    j_end = e2e.svc.get_journal(jid)
    assert j_end.status is ProposalStatus.RECOVERY_REQUIRED
    assert j_end.files[1].phase is FileJournalPhase.CONFLICT


@pytest.mark.parametrize(
    ("mount_at", "mode"),
    [
        ("apply_staging", "resume_delete_only_rollback"),
        ("journal_dir", "resume_delete_only_rollback"),
        ("apply_staging", "reconcile_unrecorded_backups"),
        ("journal_dir", "reconcile_unrecorded_backups"),
        ("apply_staging", "fresh_select_staging_dir"),
        ("journal_dir", "fresh_select_staging_dir"),
    ],
)
def test_r21_05_resolve_entry_staging_dir_checks_final_staging_volume(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    mount_at: str,
    mode: str,
) -> None:
    """R21-05: fresh, resume, and reconcile must verify ``same_volume`` on ``apply_staging`` and journal subdir."""
    from superbrain.application._review_apply_acl import reconcile_unrecorded_backups
    from superbrain.application._review_apply_exec_checks import resolve_entry_staging_dir
    from superbrain.application._review_apply_ops import select_staging_dir

    assert e2e.os_.physical is not None
    real_same_vol = e2e.os_.physical.same_volume
    jid = "jr21-5"
    mount_marker = (e2e.root / "apply_staging") if mount_at == "apply_staging" else (e2e.root / "apply_staging" / jid)

    def _is_mount(p: Path) -> bool:
        try:
            p.resolve().relative_to(mount_marker.resolve())
            return True
        except ValueError:
            return False

    monkeypatch.setattr(
        e2e.os_.physical,
        "same_volume",
        lambda a, b: real_same_vol(a, b) if (_is_mount(a) == _is_mount(b)) else False,
    )

    if mode == "fresh_select_staging_dir":
        if mount_at == "apply_staging":
            mount_marker.mkdir(parents=True, exist_ok=True)
            e2e.os_.permissions.secure_directory(mount_marker)
        with pytest.raises(BrainError) as exc_fresh:
            select_staging_dir(e2e.checkout, e2e.root, jid, OWNER, e2e.os_)
        monkeypatch.undo()
        assert exc_fresh.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        if mount_at == "apply_staging":
            assert not (mount_marker / jid).exists()
        return

    fp = e2e.checkout / f"R21_5_{mount_at}_{mode}.md"
    fp.write_bytes(b"U0 r21_5\n")
    fp_id = e2e.os_.physical.stat_physical_identity(fp)
    assert fp_id is not None

    entry = FileJournalEntry(
        normalized_rel_path=fp.name,
        target_root=str(e2e.checkout),
        managed_format=ManagedFormat.RAW,
        slice_id="r1",
        original=FileOriginalState.PRESENT,
        phase=FileJournalPhase.PLANNED,
        original_digest=digest_bytes(b"U0 r21_5\n"),
        original_physical_id=fp_id.token(),
        replacement_digest=None,
        replacement_staging_path="",
        backup_path=None,
    )

    if mode == "resume_delete_only_rollback":
        with pytest.raises(BrainError) as exc_res:
            resolve_entry_staging_dir(
                entry,
                entries=(entry,),
                journal_staging_dir=str(e2e.root / "apply_staging" / jid),
                journal_id=jid,
                os_=e2e.os_,
                owner_id=OWNER,
                data_root=e2e.root,
            )
        monkeypatch.undo()
        assert exc_res.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        return

    # reconcile_unrecorded_backups
    stg_sub = e2e.root / "apply_staging" / jid
    stg_sub.mkdir(parents=True, exist_ok=True)
    cand_bak = stg_sub / "rb-bak-0"
    real_publish = e2e.os_.publisher.publish
    real_publish(fp, cand_bak)
    journal_rec = ApplyJournal(
        journal_id=jid,
        proposal_id="prop-r21-5",
        direction=JournalDirection.ROLLBACK,
        status=ProposalStatus.ROLLING_BACK,
        grant_id="grant-r21-5",
        staging_dir=str(stg_sub),
        files=(entry,),
        created_at="2026-12-01T00:00:00Z",
        updated_at="2026-12-01T00:00:00Z",
    )
    reconciled = reconcile_unrecorded_backups(
        journal_rec,
        [entry],
        e2e.os_,
        owner_id=OWNER,
        data_root=e2e.root,
    )
    monkeypatch.undo()
    assert reconciled[0].backup_path is None


@pytest.mark.parametrize(
    "case",
    [
        "deleted_missing_hold_blocked",
        "restored_missing_hold_blocked",
        "restored_tampered_hold_blocked",
        "multi_file_second_entry_missing_hold_blocked",
        "intact_hold_settles_rolled_back",
        "truly_unpublished_control_settles_rolled_back",
    ],
)
def test_r22_01_case93_startup_settlement_verifies_hold_custody(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R22-01: Case 93 startup settlement must enforce ``hold_required`` and ``rb-hold-*`` custody."""
    from collections.abc import Callable

    store_id = e2e.rt.store.store_id
    real_publish = e2e.os_.publisher.publish
    is_restored = case in (
        "restored_missing_hold_blocked",
        "restored_tampered_hold_blocked",
        "intact_hold_settles_rolled_back",
    )

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    f0 = e2e.checkout / f"R22_1_{case}_0.md"
    f0.write_bytes(b"U0 zero\n")
    f1 = e2e.checkout / f"R22_1_{case}_1.md"
    if is_restored:
        f1.write_bytes(b"U0 one\n")

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason=f"r22_01_{case}",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, f0.name, b"U1 zero\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, f1.name, b"U1 one\n", ManagedFormat.RAW, "r2"),
        ),
    )
    orig_u: Callable[[ApplyJournal], ApplyJournal] = e2e.proposals.update_journal

    def _crash_apply(j: ApplyJournal) -> ApplyJournal:
        saved = orig_u(j)
        if saved.direction is JournalDirection.APPLY:
            if case == "truly_unpublished_control_settles_rolled_back":
                if saved.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED:
                    raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop before entry 1 publish")
            elif saved.files[1].phase is FileJournalPhase.REPLACEMENT_PUBLISHED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after both published")
        return saved

    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_apply)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt, store_id, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
    monkeypatch.undo()

    jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
    j_apply = e2e.proposals.get_journal(jid)
    rep_1 = Path(j_apply.files[1].replacement_staging_path)
    hold_1 = rep_1.parent / "rb-hold-1"

    def _crash_case93_before_journal_close(j: ApplyJournal) -> ApplyJournal:
        if j.status is ProposalStatus.ROLLED_BACK:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash right after end_recovery_grant in Case 93")
        return orig_u(j)

    monkeypatch.setattr(e2e.proposals, "update_journal", _crash_case93_before_journal_close)
    with pytest.raises(BrainError):
        execute_interrupted_rollback(
            e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
        )
    monkeypatch.undo()

    # Grant is now ended(journal_closed, rolled_back) while journal row in brain.db is still ROLLING_BACK.
    assert e2e.svc.get_journal(jid).status is ProposalStatus.ROLLING_BACK
    assert e2e.authority.recovery_grant(j_apply.grant_id).end_reason == "journal_closed"

    if case in (
        "deleted_missing_hold_blocked",
        "restored_missing_hold_blocked",
        "multi_file_second_entry_missing_hold_blocked",
    ):
        assert hold_1.exists() and not rep_1.exists()
        real_publish(hold_1, rep_1)
        assert not hold_1.exists() and rep_1.exists()
    elif case == "restored_tampered_hold_blocked":
        assert hold_1.exists()
        hold_1.write_bytes(b"TAMPERED HOLD\n")

    rep = reconcile_and_classify_journals(
        e2e.proposals,
        e2e.authority,
        e2e.os_,
        data_root=e2e.root,
        home_dir=e2e.home,
        config_merger=SharedConfigMergerAdapter(),
    )
    j_end = e2e.svc.get_journal(jid)
    p_end = e2e.svc.get_proposal(prop.proposal_id)
    if case in ("intact_hold_settles_rolled_back", "truly_unpublished_control_settles_rolled_back"):
        assert rep.rolled_back_journals == 1 and rep.recovery_required_journals == 0
        assert j_end.status is ProposalStatus.ROLLED_BACK
        assert p_end.status is ProposalStatus.ROLLED_BACK
        assert f0.read_bytes() == b"U0 zero\n"
    else:
        assert rep.recovery_required_journals == 1 and rep.rolled_back_journals == 0
        assert j_end.status is ProposalStatus.RECOVERY_REQUIRED
        assert p_end.status is ProposalStatus.RECOVERY_REQUIRED


def test_r22_02_hold_required_codec_legacy_and_v11_v8_v4_fence(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R22-02: strict codec validation, legacy open-journal custody fence, and store v11/policy v8/journal v4 fence."""
    from superbrain.storage.restore import check_policy_restore_fences, check_store_restore_fences

    store_id = e2e.rt.store.store_id

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    # 1. Explicit hold_required emission + strict bool validation for hold_required and untouched in decode_journal.
    f_pub = e2e.checkout / "R22_2_codec.md"
    f_pub.write_bytes(b"U0 codec\n")
    f_unp = e2e.checkout / "R22_2_unpub.md"
    f_unp.write_bytes(b"U0 unpub\n")
    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="r22_02_codec",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, f_pub.name, b"U1 codec\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, f_unp.name, b"U1 unpub\n", ManagedFormat.RAW, "r2"),
        ),
    )
    orig_u = e2e.proposals.update_journal

    def _stop_mid_apply(j: ApplyJournal) -> ApplyJournal:
        saved = orig_u(j)
        if saved.direction is JournalDirection.APPLY and saved.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after entry 0 published")
        return saved

    monkeypatch.setattr(e2e.proposals, "update_journal", _stop_mid_apply)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt, store_id, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
    monkeypatch.undo()
    jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""

    def _stop_after_entry0_settled(j: ApplyJournal) -> ApplyJournal:
        saved = orig_u(j)
        if saved.status is ProposalStatus.ROLLING_BACK and saved.files[0].phase is FileJournalPhase.RESTORED:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after entry 0 settled")
        return saved

    monkeypatch.setattr(e2e.proposals, "update_journal", _stop_after_entry0_settled)
    with pytest.raises(BrainError):
        execute_interrupted_rollback(
            e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
        )
    monkeypatch.undo()
    j_cur = e2e.svc.get_journal(jid)
    raw_obj = json.loads(encode_journal(j_cur).decode("utf-8"))
    assert raw_obj["files"][0].get("hold_required") is True
    assert "hold_required" in raw_obj["files"][1] and raw_obj["files"][1]["hold_required"] is False

    bad_vals: tuple[Any, ...] = (None, 0, 1, [], "false")
    for bad_val in bad_vals:
        for field_name in ("hold_required", "untouched"):
            bad_obj = json.loads(encode_journal(j_cur).decode("utf-8"))
            bad_obj["files"][0][field_name] = bad_val
            with pytest.raises(BrainError) as bad_exc:
                decode_journal(json.dumps(bad_obj).encode("utf-8"))
            assert bad_exc.value.code is ErrorCode.INVALID_INPUT

    # 2. Legacy pre-v4 open journal (omitting hold_required) with hold moved back to rep-* fails closed on BOTH paths.
    import superbrain.storage._proposal_codec as _pc_mod

    def _persist_legacy_no_hold(journal_obj: ApplyJournal) -> ApplyJournal:
        orig_enc = cast(Any, _pc_mod)._encode_journal_file

        def _enc_no_hold(entry: FileJournalEntry) -> dict[str, Any]:
            out = dict(orig_enc(entry))
            out.pop("hold_required", None)
            return out

        monkeypatch.setattr(_pc_mod, "_encode_journal_file", _enc_no_hold)
        try:
            saved = orig_u(journal_obj)
        finally:
            monkeypatch.undo()
        assert saved.files[0].legacy_missing_hold_required is True
        return saved

    rep_0 = Path(j_cur.files[0].replacement_staging_path)
    hold_0 = rep_0.parent / "rb-hold-0"
    assert hold_0.exists() and not rep_0.exists()

    leg_obj = json.loads(encode_journal(j_cur).decode("utf-8"))
    leg_obj["files"][0].pop("hold_required")
    dec_leg = decode_journal(json.dumps(leg_obj).encode("utf-8"))
    assert dec_leg.files[0].hold_required is False
    assert dec_leg.files[0].legacy_missing_hold_required is True
    _persist_legacy_no_hold(dec_leg)

    # First verify missing hold in a legacy open journal fails closed without rep-* fallback:
    e2e.os_.publisher.publish(hold_0, rep_0)
    assert not hold_0.exists() and rep_0.exists()
    with pytest.raises(BrainError):
        execute_interrupted_rollback(
            e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
        )
    assert e2e.svc.get_journal(jid).status is ProposalStatus.RECOVERY_REQUIRED

    # 3. Same legacy check on Case 93 startup settlement, plus intact-hold and untouched legacy controls.
    for leg_subcase in ("legacy_missing_hold_case93_blocks", "legacy_intact_hold_passes", "legacy_untouched_passes"):
        sub_file = e2e.checkout / f"R22_2_{leg_subcase}.md"
        sub_file.write_bytes(b"U0 sub\n")
        p_sub = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=leg_subcase,
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, sub_file.name, b"U1 sub\n", ManagedFormat.RAW, "r1"),),
        )
        if leg_subcase == "legacy_untouched_passes":
            orig_st_u = e2e.proposals.update_proposal_status

            def _stop_planned(
                proposal_id: str,
                status: ProposalStatus,
                *,
                subject_revision: int | None = None,
                active_journal_id: str | None = None,
                updated_at: str,
                _orig_st: Any = orig_st_u,
            ) -> Any:
                res = _orig_st(
                    proposal_id,
                    status,
                    subject_revision=subject_revision,
                    active_journal_id=active_journal_id,
                    updated_at=updated_at,
                )
                if status is ProposalStatus.APPLYING:
                    raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop while PLANNED")
                return res

            monkeypatch.setattr(e2e.proposals, "update_proposal_status", _stop_planned)
        else:
            def _stop_pub(j: ApplyJournal) -> ApplyJournal:
                saved = orig_u(j)
                if (
                    saved.direction is JournalDirection.APPLY
                    and saved.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
                ):
                    raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop published")
                return saved

            monkeypatch.setattr(e2e.proposals, "update_journal", _stop_pub)
        with pytest.raises(BrainError):
            e2e.svc.apply_proposal(
                p_sub.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    p_sub,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()

        jid_s = e2e.svc.get_proposal(p_sub.proposal_id).active_journal_id or ""

        def _crash_sub_case93(j: ApplyJournal) -> ApplyJournal:
            if j.status is ProposalStatus.ROLLED_BACK:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash before ROLLED_BACK")
            return orig_u(j)

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_sub_case93)
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid_s
            )
        monkeypatch.undo()

        j_s = e2e.svc.get_journal(jid_s)
        raw_s = json.loads(encode_journal(j_s).decode("utf-8"))
        raw_s["files"][0].pop("hold_required")
        dec_s = decode_journal(json.dumps(raw_s).encode("utf-8"))
        _persist_legacy_no_hold(dec_s)

        if leg_subcase == "legacy_missing_hold_case93_blocks":
            rep_s = Path(j_s.files[0].replacement_staging_path)
            hold_s = rep_s.parent / "rb-hold-0"
            e2e.os_.publisher.publish(hold_s, rep_s)
            rep_res = reconcile_and_classify_journals(
                e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
                config_merger=SharedConfigMergerAdapter(),
            )
            assert rep_res.recovery_required_journals == 1 and rep_res.rolled_back_journals == 0
            assert e2e.svc.get_journal(jid_s).status is ProposalStatus.RECOVERY_REQUIRED
        else:
            rep_res = reconcile_and_classify_journals(
                e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
                config_merger=SharedConfigMergerAdapter(),
            )
            assert rep_res.rolled_back_journals == 1 and rep_res.recovery_required_journals == 0
            assert e2e.svc.get_journal(jid_s).status is ProposalStatus.ROLLED_BACK

    # 4. v11 / v8 / journal v4 version fences block older v10 / v7 / v3 readers and restore paths.
    assert _proposal_schema.ProposalProjectionHandler.handler_version == 4
    j_kinds = {
        k.kind: k.handler_version
        for k in _proposal_schema.KERNEL_PROPOSAL_KINDS
        if k.kind in ("journal.recorded", "journal.updated")
    }
    assert j_kinds == {"journal.recorded": 4, "journal.updated": 4}
    assert code_version(KERNEL_STORE_MIGRATIONS) == 13
    assert code_version(KERNEL_POLICY_MIGRATIONS) == 10

    bak_s11 = create_store_backup(e2e.rt.store, e2e.os_, e2e.clock.now())
    migs_s10 = KERNEL_STORE_MIGRATIONS[:10]
    migs_p7 = KERNEL_POLICY_MIGRATIONS[:7]
    with pytest.raises(BrainError) as fence_store_exc:
        check_store_restore_fences(
            DataRoot.at(e2e.root), bak_s11, store_id=store_id, policy_schema=8, target=code_version(migs_s10)
        )
    assert fence_store_exc.value.code is ErrorCode.UNSUPPORTED_VERSION
    with pytest.raises(BrainError) as fence_pol_exc:
        check_policy_restore_fences(DataRoot.at(e2e.root), store_id=store_id, target=code_version(migs_p7))
    assert fence_pol_exc.value.code is ErrorCode.UNSUPPORTED_VERSION
    h_all, k_all = kernel_store_extensions()
    open_copy = e2e.root.parent / "r22_2_old_open_copy"
    shutil.copytree(e2e.root, open_copy, ignore=shutil.ignore_patterns("writer.lock"))
    e2e.os_.permissions.secure_directory(open_copy)
    with pytest.raises(BrainError) as old_open_exc:
        open_runtime(
            open_copy, e2e.os_, handlers=h_all, kinds=k_all, store_migrations=migs_s10, policy_migrations=migs_p7
        )
    assert old_open_exc.value.code is ErrorCode.UNSUPPORTED_VERSION

    # 5. Real dc6e33f2 binary: open legacy journal upgrade + v11/v8/v4 downgrade open & restore fence.
    repo_root = _repo_root_with_36bf08d9()
    if repo_root is None:
        return
    dc6_rev = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--verify", "dc6e33f2"],
        capture_output=True,
        text=True,
        check=False,
    )
    if dc6_rev.returncode != 0:
        return
    dc6_tar = e2e.root.parent / "dc6_src.tar"
    dc6_ext = e2e.root.parent / "dc6_ext"
    dc6_ext.mkdir(exist_ok=True)
    subprocess.run(
        ["git", "-C", str(repo_root), "archive", "--format=tar", "-o", str(dc6_tar), "dc6e33f2", "src"],
        capture_output=True,
        text=True,
        check=True,
    )
    with tarfile.open(dc6_tar, "r:") as tf_dc6:
        tf_dc6.extractall(dc6_ext, filter="data")
    dc6_src = dc6_ext / "src"

    dc6_priv, dc6_enr = _ssh_signer_key(OWNER)
    dc6_head_root = e2e.root.parent / "dc6_head_v11"
    rt_dc6_head = open_kernel_job_runtime(dc6_head_root, e2e.os_, role="r22-dc6-head")
    try:
        dc6_signer = rt_dc6_head.policy.enroll_first_signer(dc6_enr)
        dc6_head_sid = rt_dc6_head.store.store_id
        bak_dc6_s11 = create_store_backup(rt_dc6_head.store, e2e.os_, e2e.clock.now())
        bak_dc6_p8 = create_policy_backup(rt_dc6_head.policy, e2e.os_, e2e.clock.now())
    finally:
        rt_dc6_head.close()
    _, store_pay_dc6 = _sign_restore_payload(
        dc6_head_root, dc6_head_sid, dc6_signer.signer_id, dc6_priv, e2e.clock, e2e.os_,
        "store", bak_dc6_s11, KERNEL_STORE_MIGRATIONS, KERNEL_POLICY_MIGRATIONS,
    )
    _, pol_pay_dc6 = _sign_restore_payload(
        dc6_head_root, dc6_head_sid, dc6_signer.signer_id, dc6_priv, e2e.clock, e2e.os_,
        "policy", bak_dc6_p8, KERNEL_STORE_MIGRATIONS, KERNEL_POLICY_MIGRATIONS,
    )
    dc6_head_open_copy = e2e.root.parent / "dc6_head_open_copy"
    shutil.copytree(dc6_head_root, dc6_head_open_copy, ignore=shutil.ignore_patterns("writer.lock"))
    e2e.os_.permissions.secure_directory(dc6_head_open_copy)
    snap_head_before = (
        digest_tree(DataRoot.at(dc6_head_root).store_dir),
        digest_tree(DataRoot.at(dc6_head_root).policy_dir),
    )

    dc6_open_moved = e2e.root.parent / "dc6_open_moved"
    dc6_open_intact = e2e.root.parent / "dc6_open_intact"
    dc6_co = e2e.checkout / "dc6_real"
    dc6_co.mkdir(parents=True, exist_ok=True)
    e2e.os_.permissions.secure_directory(dc6_co)
    dc6_cfg = e2e.root.parent / "dc6_cfg.json"
    dc6_cfg.write_text(
        json.dumps(
            {
                "head_open_copy": str(dc6_head_open_copy),
                "head_restore_root": str(dc6_head_root),
                "head_sid": dc6_head_sid,
                "store_bak": str(bak_dc6_s11),
                "pol_bak": str(bak_dc6_p8),
                "store_pay": store_pay_dc6,
                "pol_pay": pol_pay_dc6,
                "now": e2e.clock.now().isoformat(),
                "dc6_open_moved": str(dc6_open_moved),
                "dc6_open_intact": str(dc6_open_intact),
                "checkout": str(dc6_co),
                "home": str(e2e.home),
                "owner": OWNER,
                "enr": {
                    "owner_id": dc6_enr.owner_id,
                    "channel": dc6_enr.channel.value,
                    "public_key": dc6_enr.public_key,
                    "credential_id": dc6_enr.credential_id,
                },
            }
        ),
        encoding="utf-8",
    )
    dc6_script = "\n".join(
        [
            "import datetime, json, pathlib, sys",
            "src_dir = pathlib.Path(sys.argv[1]).resolve()",
            "sys.path.insert(0, str(src_dir))",
            "import superbrain",
            "assert pathlib.Path(superbrain.__file__).resolve().is_relative_to(src_dir)",
            "from superbrain.adapters.harness_config.merger import SharedConfigMergerAdapter",
            "from superbrain.adapters.os import os_adapters",
            "from superbrain.application.maintenance import restore_offline",
            "from superbrain.application.review_apply import ReviewApplyService, TargetWriteInput",
            "from superbrain.composition._maintenance_wiring import ensure_maintenance_backend",
            "from superbrain.composition.kernel_projections import kernel_store_extensions",
            "from superbrain.composition.operator_entry import make_lazy_ssh_verifier",
            "from superbrain.core._kernel_approval import (",
            "    RISK_POLICY_VERSION, ApprovalAction, ApprovalChannel, ApprovalMessage,",
            "    RecoveryScope, RiskResource, SignerEnrollment,",
            ")",
            "from superbrain.core.errors import BrainError, ErrorCode",
            "from superbrain.core.proposals import FileJournalPhase, JournalDirection, ManagedFormat, ProposalStatus",
            "from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS",
            "from superbrain.storage.proposals import PolicyApplyAuthority, StoreProposalAdapter",
            "from superbrain.storage.runtime import open_runtime",
            "cfg = json.loads(pathlib.Path(sys.argv[2]).read_text(encoding='utf-8'))",
            "class FixedClock:",
            "    def __init__(self):",
            "        self._dt = datetime.datetime.fromisoformat(cfg['now'])",
            "    def now(self):",
            "        self._dt += datetime.timedelta(seconds=1)",
            "        return self._dt",
            "os_ = os_adapters(clock=FixedClock())",
            "h, k = kernel_store_extensions()",
            "backend = ensure_maintenance_backend()",
            "res = {}",
            "try:",
            "    rt_o = open_runtime(",
            "        pathlib.Path(cfg['head_open_copy']), os_, handlers=h, kinds=k,",
            "        store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS,",
            "    )",
            "    rt_o.close()",
            "    res['open'] = 'ok'",
            "except BrainError as err:",
            "    res['open'] = err.code.value",
            "for lbl, tgt, bak, pay in (",
            "    ('restore_store', 'store', cfg['store_bak'], cfg['store_pay']),",
            "    ('restore_policy', 'policy', cfg['pol_bak'], cfg['pol_pay']),",
            "):",
            "    try:",
            "        restore_offline(",
            "            pathlib.Path(cfg['head_restore_root']), cfg['head_sid'], os_, target=tgt,",
            "            backup=pathlib.Path(bak), approval_payload=pay,",
            "            ssh_verifier=make_lazy_ssh_verifier(os_), now=os_.clock.now(), backend=backend,",
            "        )",
            "        res[lbl] = 'ok'",
            "    except BrainError as err:",
            "        res[lbl] = err.code.value",
            "enr = cfg['enr']",
            "def seed_open(root_path, tag):",
            "    rt = open_runtime(",
            "        pathlib.Path(root_path), os_, handlers=h, kinds=k,",
            "        store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS,",
            "    )",
            "    try:",
            "        signer = rt.policy.enroll_first_signer(SignerEnrollment(",
            "            owner_id=enr['owner_id'], channel=ApprovalChannel(enr['channel']),",
            "            public_key=enr['public_key'], credential_id=enr['credential_id'],",
            "        ))",
            "        props = StoreProposalAdapter(rt.store, os_)",
            "        auth = PolicyApplyAuthority(rt.policy)",
            "        svc = ReviewApplyService(props, auth, os_, data_root=pathlib.Path(root_path),",
            "                                 home_dir=pathlib.Path(cfg['home']),",
            "                                 config_merger=SharedConfigMergerAdapter())",
            "        co = pathlib.Path(cfg['checkout']) / tag",
            "        co.mkdir(parents=True, exist_ok=True)",
            "        os_.permissions.secure_directory(co)",
            "        (co / 'd0.md').write_bytes(b'U0 d0\\n')",
            "        (co / 'd1.md').write_bytes(b'U0 d1\\n')",
            "        prop = svc.create_proposal(",
            "            owner_id=cfg['owner'], kind='bootstrap', reason=tag, resources=(RiskResource('c2'),),",
            "            targets=(",
            "                TargetWriteInput(co, 'd0.md', b'U1 d0\\n', ManagedFormat.RAW, 'r1'),",
            "                TargetWriteInput(co, 'd1.md', b'U1 d1\\n', ManagedFormat.RAW, 'r2'),",
            "            ),",
            "        )",
            "        iss = rt.policy.issue_nonce(action=ApprovalAction.APPLY, subject_id=prop.proposal_id,",
            "                                  risk_level=prop.risk_level)",
            "        msg = ApprovalMessage(",
            "            store_id=rt.store.store_id, owner_id=cfg['owner'], trust_generation=iss.trust_generation,",
            "            action=ApprovalAction.APPLY, subject_id=prop.proposal_id,",
            "            subject_revision=prop.subject_revision, resource_digests=prop.resource_digests,",
            "            target_files=prop.to_target_files(), risk_level=iss.risk_level,",
            "            risk_policy_version=RISK_POLICY_VERSION,",
            "            recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK, nonce=iss.nonce,",
            "            expires_at=iss.expires_at,",
            "        )",
            "        orig_u = props.update_journal",
            "        def stop_apply(j):",
            "            s = orig_u(j)",
            "            if (",
            "                s.direction is JournalDirection.APPLY",
            "                and s.files[1].phase is FileJournalPhase.REPLACEMENT_PUBLISHED",
            "            ):",
            "                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, 'stop apply')",
            "            return s",
            "        props.update_journal = stop_apply",
            "        try:",
            "            svc.apply_proposal(prop.proposal_id, approval=msg, signer_id=signer.signer_id,",
            "                               channel=ApprovalChannel.SSH_KEY)",
            "        except BrainError:",
            "            pass",
            "        jid = svc.get_proposal(prop.proposal_id).active_journal_id",
            "        def stop_rb(j):",
            "            s = orig_u(j)",
            "            if s.status is ProposalStatus.ROLLING_BACK and s.files[0].phase is FileJournalPhase.RESTORED:",
            "                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, 'stop rb')",
            "            return s",
            "        props.update_journal = stop_rb",
            "        try:",
            "            svc.rollback_interrupted_journal(jid)",
            "        except BrainError:",
            "            pass",
            "        props.update_journal = orig_u",
            "        j_dc6 = svc.get_journal(jid)",
            "        return {'sid': rt.store.store_id, 'jid': jid, 'rep0': j_dc6.files[0].replacement_staging_path}",
            "    finally:",
            "        rt.close()",
            "res['moved'] = seed_open(cfg['dc6_open_moved'], 'moved')",
            "res['intact'] = seed_open(cfg['dc6_open_intact'], 'intact')",
            "print(json.dumps(res))",
        ]
    )
    proc_dc6 = subprocess.run(
        [sys.executable, "-I", "-c", dc6_script, str(dc6_src), str(dc6_cfg)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_dc6.returncode == 0, f"stderr={proc_dc6.stderr!r} stdout={proc_dc6.stdout!r}"
    dc6_out = json.loads(proc_dc6.stdout.strip().splitlines()[-1])
    assert dc6_out["open"] == ErrorCode.UNSUPPORTED_VERSION.value
    assert dc6_out["restore_store"] == ErrorCode.UNSUPPORTED_VERSION.value
    assert dc6_out["restore_policy"] == ErrorCode.UNSUPPORTED_VERSION.value
    assert (
        digest_tree(DataRoot.at(dc6_head_root).store_dir),
        digest_tree(DataRoot.at(dc6_head_root).policy_dir),
    ) == snap_head_before

    # Upgrade real dc6e33f2 open journals to HEAD (11, 8): moved hold -> RECOVERY_REQUIRED, intact -> ROLLED_BACK.
    for key_u, root_u, exp_rb in (("moved", dc6_open_moved, False), ("intact", dc6_open_intact, True)):
        info_u = dc6_out[key_u]
        dr_u = DataRoot.at(root_u)
        with acquire_writer_unbumped(dr_u, e2e.os_) as l_u:
            migrate_database(
                dr_u, l_u, e2e.os_, target="policy", migrations=KERNEL_POLICY_MIGRATIONS, now=e2e.clock.now()
            )
            migrate_database(
                dr_u, l_u, e2e.os_, target="store", migrations=KERNEL_STORE_MIGRATIONS, now=e2e.clock.now()
            )
        if not exp_rb:
            rep0_u = Path(info_u["rep0"])
            hold0_u = rep0_u.parent / "rb-hold-0"
            assert hold0_u.exists() and not rep0_u.exists()
            e2e.os_.publisher.publish(hold0_u, rep0_u)
        rt_u = reopen_kernel_job_runtime(root_u, str(info_u["sid"]), e2e.os_)
        try:
            props_u = StoreProposalAdapter(rt_u.store, e2e.os_)
            rep_u = reconcile_and_classify_journals(
                props_u,
                PolicyApplyAuthority(rt_u.policy),
                e2e.os_,
                data_root=root_u,
                home_dir=e2e.home,
                config_merger=SharedConfigMergerAdapter(),
            )
            if exp_rb:
                assert rep_u.rolled_back_journals == 1 and rep_u.recovery_required_journals == 0
                assert props_u.get_journal(str(info_u["jid"])).status is ProposalStatus.ROLLED_BACK
            else:
                assert rep_u.recovery_required_journals == 1 and rep_u.rolled_back_journals == 0
                assert props_u.get_journal(str(info_u["jid"])).status is ProposalStatus.RECOVERY_REQUIRED
        finally:
            rt_u.close()



@pytest.mark.parametrize(
    ("path_kind", "mount_at"),
    [
        ("data_root", "base"),
        ("data_root", "journal_dir"),
        ("fallback", "base"),
        ("fallback", "journal_dir"),
    ],
)
def test_r22_03_select_staging_dir_zero_side_effects_on_wrong_volume(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    path_kind: str,
    mount_at: str,
) -> None:
    """R22-03: ``select_staging_dir`` must verify ``same_volume`` before creating or hardening wrong-volume dirs."""
    import hashlib

    from superbrain.application._review_apply_ops import select_staging_dir

    assert e2e.os_.physical is not None
    real_same_vol = e2e.os_.physical.same_volume
    real_secure_dir = e2e.os_.permissions.secure_directory
    orig_mkdir = Path.mkdir

    target_root = e2e.checkout.parent / f"r22_3_{path_kind}_{mount_at}"
    target_root.mkdir(parents=True, exist_ok=True)
    e2e.os_.permissions.secure_directory(target_root)
    jid = f"jr22-3-{path_kind}-{mount_at}"

    if path_kind == "data_root":
        base = e2e.root / "apply_staging"
    else:
        tag = hashlib.sha256(OWNER.encode("utf-8")).hexdigest()[:12]
        fb_parent = e2e.checkout.parent / f"r22_3_parent_{mount_at}"
        fb_parent.mkdir(parents=True, exist_ok=True)
        e2e.os_.permissions.secure_directory(fb_parent)
        target_root = fb_parent / "checkout"
        target_root.mkdir(parents=True, exist_ok=True)
        e2e.os_.permissions.secure_directory(target_root)
        base = fb_parent / f".ensemble-brain-apply-{tag}"

    mount_marker = base if mount_at == "base" else (base / jid)
    if mount_at == "journal_dir":
        base.mkdir(parents=True, exist_ok=True)
        e2e.os_.permissions.secure_directory(base)
        mount_marker.mkdir(parents=True, exist_ok=True)
    else:
        assert not base.exists()

    def _same_vol_stub(a: Path, b: Path) -> bool:
        if path_kind == "fallback" and (b == e2e.root or a == e2e.root):
            return False
        if b == mount_marker or a == mount_marker:
            return False
        return bool(real_same_vol(a, b))

    secure_calls: list[Path] = []
    mkdir_calls: list[Path] = []

    def _spy_secure(path: Path) -> None:
        secure_calls.append(path)
        real_secure_dir(path)

    def _spy_mkdir(self_p: Path, mode: int = 0o777, parents: bool = False, exist_ok: bool = False) -> None:
        if self_p in (base, base / jid):
            mkdir_calls.append(self_p)
        orig_mkdir(self_p, mode=mode, parents=parents, exist_ok=exist_ok)

    monkeypatch.setattr(e2e.os_.physical, "same_volume", _same_vol_stub)
    monkeypatch.setattr(e2e.os_.permissions, "secure_directory", _spy_secure)
    monkeypatch.setattr(Path, "mkdir", _spy_mkdir)

    with pytest.raises(BrainError) as exc_sel:
        select_staging_dir(target_root, e2e.root, jid, OWNER, e2e.os_)
    monkeypatch.undo()

    assert exc_sel.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
    assert mount_marker not in secure_calls
    assert base / jid not in secure_calls
    if mount_at == "base":
        assert base not in mkdir_calls
        assert not base.exists()
    else:
        assert (base / jid) not in mkdir_calls


@pytest.mark.parametrize(
    "case",
    [
        "stat_error",
        "ended_grant_stat_error",
        "missing_parent",
        "ended_grant_missing_parent",
        "persistent_sync_error_then_retry",
    ],
)
def test_r22_04_keep_existing_backup_stat_parent_and_recovery_report(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R22-04: stat error, missing parent, and sync error must keep ``ROLLING_BACK`` and zero ``recovery_required``."""
    assert e2e.os_.physical is not None
    real_pub_nr = cast(NoReplacePublisher, e2e.os_.publisher).publish_no_replace
    real_sync_dir = e2e.os_.publisher.sync_directory
    real_stat = e2e.os_.physical.stat_physical_identity

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    tgt = e2e.checkout / f"R22_4_{case}.json"
    u0_t = json.dumps({"theme": "dark", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
    tgt.write_text(u0_t, encoding="utf-8", newline="\n")
    real_publish = e2e.os_.publisher.publish
    real_secure = e2e.os_.permissions.secure_file
    if sys.platform == "win32":
        real_secure(tgt)
        grant(tgt, _USERS_SID, _FILE_GENERIC_READ)
    else:
        monkeypatch.setattr(
            e2e.os_.permissions,
            "file_acl",
            lambda p: "secured-acl" if "rb-bak-" in Path(p).name else "user-acl",
        )
    js_t = merge_json_keys(
        u0_t, key_path=("mcpServers", "super-brain"), value={"command": "brain-mcp"}, expected_slice_digest=None
    )
    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason=f"r22_04_{case}",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(
                e2e.checkout,
                tgt.name,
                js_t.updated_text.encode("utf-8"),
                ManagedFormat.JSON,
                "mcpServers.super-brain",
                js_t.slice_digest,
            ),
        ),
    )
    e2e.svc.apply_proposal(
        prop.proposal_id,
        approval=_sign_proposal_msg(
            e2e.rt,
            e2e.rt.store.store_id,
            prop,
            action=ApprovalAction.APPLY,
            recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
        ),
        signer_id=e2e.signer.signer_id,
        channel=ApprovalChannel.SSH_KEY,
    )
    obj_t = json.loads(tgt.read_text(encoding="utf-8"))
    obj_t["u1Keep"] = True
    tgt.write_text(json.dumps(obj_t, indent=2) + "\n", encoding="utf-8", newline="\n")
    if sys.platform == "win32":
        grant(tgt, _AUTH_USERS_SID, _FILE_GENERIC_READ)
    plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
    rb_msg = _sign_proposal_msg(
        e2e.rt,
        e2e.rt.store.store_id,
        e2e.svc.get_proposal(prop.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan.target_files,
        resource_digests=plan.resource_digests,
    )
    baks: list[Path] = []

    def _harden_crash_r22(src: Path, dst: Path) -> None:
        real_publish(src, dst)
        if src == tgt and dst.name.startswith("rb-bak-"):
            real_secure(dst)
            baks.append(dst)
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash hardened PLANNED")

    monkeypatch.setattr(e2e.os_.publisher, "publish", _harden_crash_r22)
    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            prop.proposal_id,
            approval=rb_msg,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan,
        )
    if sys.platform == "win32":
        monkeypatch.undo()
    else:
        monkeypatch.setattr(e2e.os_.publisher, "publish", real_publish)
    assert baks and baks[0].exists() and not tgt.exists()
    jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
    j0 = e2e.proposals.get_journal(jid)
    bak = baks[0]

    def _link_partial(src: Path, dst: Path) -> None:
        if src == bak and dst == tgt:
            os.link(src, dst)
            raise OSError("unlink failed after hardlink")
        real_pub_nr(src, dst)

    monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _link_partial)
    with pytest.raises(BrainError):
        run_applied_rollback_entries(
            e2e.proposals, e2e.authority, e2e.os_, prop=e2e.proposals.get_proposal(pid := prop.proposal_id),
            journal=j0, grant=e2e.authority.recovery_grant(j0.grant_id), done_utc_fn=_done_utc,
            check_q25_fn=None, emit_crashpoints=False, resume=True, data_root=e2e.root,
        )
    monkeypatch.undo()

    class _KillPostUnlink(BaseException):
        pass

    def _crash_post_unlink(directory: Path) -> None:
        if directory == bak.parent and not bak.exists():
            raise _KillPostUnlink("crash post-unlink before sync")
        real_sync_dir(directory)

    monkeypatch.setattr(e2e.os_.publisher, "sync_directory", _crash_post_unlink)
    with pytest.raises(_KillPostUnlink):
        run_applied_rollback_entries(
            e2e.proposals, e2e.authority, e2e.os_, prop=e2e.proposals.get_proposal(pid),
            journal=e2e.proposals.get_journal(jid), grant=e2e.authority.recovery_grant(j0.grant_id),
            done_utc_fn=_done_utc, check_q25_fn=None, emit_crashpoints=False, resume=True, data_root=e2e.root,
        )
    monkeypatch.undo()
    assert not bak.exists() and tgt.exists()

    if case in ("stat_error", "ended_grant_stat_error"):
        if case == "ended_grant_stat_error":
            e2e.authority.end_recovery_grant(
                grant_id=j0.grant_id, reason="trust_reset", final_status="recovery_required"
            )
        monkeypatch.setattr(
            e2e.os_.physical,
            "stat_physical_identity",
            lambda p: (_ for _ in ()).throw(OSError("stat io error")) if p == bak else real_stat(p),
        )
        rep_err = reconcile_and_classify_journals(
            e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        monkeypatch.undo()
        assert rep_err.recovery_required_journals == 0 and rep_err.touched_journal_ids == ()
        j_open = e2e.svc.get_journal(jid)
        assert j_open.status is ProposalStatus.ROLLING_BACK
        assert j_open.files[0].backup_path == str(bak)
    elif case in ("missing_parent", "ended_grant_missing_parent"):
        if case == "ended_grant_missing_parent":
            e2e.authority.end_recovery_grant(
                grant_id=j0.grant_id, reason="trust_reset", final_status="recovery_required"
            )
        shutil.rmtree(bak.parent)
        assert not bak.parent.exists()
        rep_mp = reconcile_and_classify_journals(
            e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep_mp.recovery_required_journals == 0 and rep_mp.touched_journal_ids == ()
        j_open = e2e.svc.get_journal(jid)
        assert j_open.status is ProposalStatus.ROLLING_BACK
        assert j_open.files[0].backup_path == str(bak)
        bak.parent.mkdir(parents=True, exist_ok=True)
        e2e.os_.permissions.secure_directory(bak.parent)
    else:  # persistent_sync_error_then_retry
        def _fail_sync_dir(directory: Path) -> None:
            if directory == bak.parent:
                raise BrainError(ErrorCode.IO_ERROR, "persistent sync io error")
            real_sync_dir(directory)

        monkeypatch.setattr(e2e.os_.publisher, "sync_directory", _fail_sync_dir)
        for _ in range(2):
            rep_fail = reconcile_and_classify_journals(
                e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
                config_merger=SharedConfigMergerAdapter(),
            )
            assert rep_fail.recovery_required_journals == 0 and rep_fail.touched_journal_ids == ()
            assert e2e.svc.get_journal(jid).status is ProposalStatus.ROLLING_BACK
            assert e2e.svc.get_journal(jid).files[0].backup_path == str(bak)
        monkeypatch.undo()

    # Final retry with no fault settles cleanly to RECOVERY_REQUIRED with backup_path cleared.
    rep_ok = reconcile_and_classify_journals(
        e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
        config_merger=SharedConfigMergerAdapter(),
    )
    assert rep_ok.recovery_required_journals == 1 and rep_ok.touched_journal_ids == (jid,)
    j_done = e2e.svc.get_journal(jid)
    assert j_done.status is ProposalStatus.RECOVERY_REQUIRED
    assert j_done.files[0].backup_path is None


def test_r23_01_legacy_missing_hold_survives_multi_entry_rewrite_and_case93(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R22-02 (R23): Multi-entry legacy rewrite must preserve ``legacy_missing_hold_required`` across restarts."""
    from dataclasses import replace

    import superbrain.storage._proposal_codec as _pc_mod
    from superbrain.application._review_apply_ops import with_journal_entry

    store_id = e2e.rt.store.store_id
    real_publish = e2e.os_.publisher.publish
    orig_u = e2e.proposals.update_journal

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    def _persist_legacy_no_hold(journal_obj: ApplyJournal) -> ApplyJournal:
        orig_enc = cast(Any, _pc_mod)._encode_journal_file

        def _enc_no_hold(entry: FileJournalEntry) -> dict[str, Any]:
            d = cast(dict[str, Any], orig_enc(entry))
            d.pop("hold_required", None)
            d.pop("legacy_missing_hold_required", None)
            return d

        cast(Any, _pc_mod)._encode_journal_file = _enc_no_hold
        try:
            return e2e.proposals.update_journal(journal_obj)
        finally:
            cast(Any, _pc_mod)._encode_journal_file = orig_enc

    def _stop_after_both_pub(j: ApplyJournal) -> ApplyJournal:
        saved = orig_u(j)
        if saved.direction is JournalDirection.APPLY and all(
            e.phase is FileJournalPhase.REPLACEMENT_PUBLISHED for e in saved.files
        ):
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after both published")
        return saved

    def _stop_before_closed(j: ApplyJournal) -> ApplyJournal:
        if j.status is ProposalStatus.ROLLED_BACK:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop before ROLLED_BACK")
        return orig_u(j)

    # 1. Executor multi-entry legacy rewrite (covering both DELETED and RESTORED settled siblings).
    for sib_label, f1_present in (("deleted", False), ("restored", True)):
        fa = e2e.checkout / f"R23_1_{sib_label}_f0.md"
        fb = e2e.checkout / f"R23_1_{sib_label}_f1.md"
        fa.write_bytes(b"U0 f0\n")
        if f1_present:
            fb.write_bytes(b"U0 f1\n")
        prop1 = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=f"r23_01_exec_{sib_label}",
            resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(e2e.checkout, fa.name, b"U1 f0\n", ManagedFormat.RAW, "r0"),
                TargetWriteInput(e2e.checkout, fb.name, b"U1 f1\n", ManagedFormat.RAW, "r1"),
            ),
        )
        monkeypatch.setattr(e2e.proposals, "update_journal", _stop_after_both_pub)
        with pytest.raises(BrainError):
            e2e.svc.apply_proposal(
                prop1.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    prop1,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        jid1 = e2e.svc.get_proposal(prop1.proposal_id).active_journal_id or ""
        sib_phase = FileJournalPhase.RESTORED if f1_present else FileJournalPhase.DELETED

        # execute_interrupted_rollback processes in reverse order: entry 1 settles first, entry 0 still open.
        def _stop_after_entry1(j: ApplyJournal, *, _target_phase: FileJournalPhase = sib_phase) -> ApplyJournal:
            saved = orig_u(j)
            if (
                saved.status is ProposalStatus.ROLLING_BACK
                and saved.files[1].phase is _target_phase
                and saved.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
            ):
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after entry 1 settled")
            return saved

        monkeypatch.setattr(e2e.proposals, "update_journal", _stop_after_entry1)
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid1
            )
        monkeypatch.undo()

        # Persist pre-v4 CAS blob omitting hold_required on BOTH entries, while entry 1 hold still exists.
        j1_mid = e2e.svc.get_journal(jid1)
        _persist_legacy_no_hold(j1_mid)

        # Normal incremental progress on entry 0 rewrites the journal (leaving entry 1 untouched).
        monkeypatch.setattr(e2e.proposals, "update_journal", _stop_before_closed)
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid1
            )
        monkeypatch.undo()

        # Reload via fresh codec: entry 0 gained hold_required=True, untouched entry 1 KEPT legacy flag.
        j1_reloaded = e2e.svc.get_journal(jid1)
        raw1 = json.loads(encode_journal(j1_reloaded).decode("utf-8"))
        assert raw1["files"][0].get("hold_required") is True
        assert "legacy_missing_hold_required" not in raw1["files"][0]
        assert "hold_required" not in raw1["files"][1]
        assert raw1["files"][1].get("legacy_missing_hold_required") is True
        assert j1_reloaded.files[1].legacy_missing_hold_required is True

        # Move entry 1's rb-hold-1 back to rep-1 after the rewrite; restart must STILL fail closed!
        rep1_1 = Path(j1_reloaded.files[1].replacement_staging_path)
        hold1_1 = rep1_1.parent / "rb-hold-1"
        assert hold1_1.exists() and not rep1_1.exists()
        real_publish(hold1_1, rep1_1)
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid1
            )
        assert e2e.svc.get_journal(jid1).status is ProposalStatus.RECOVERY_REQUIRED

    # 2. Multi-entry Case 93 legacy rewrite (both RESTORED and DELETED legacy siblings) -> fails closed!
    j2_reloaded: ApplyJournal | None = None
    for missing_idx in (0, 1):
        f2 = e2e.checkout / f"R23_1_c93_{missing_idx}_f0.md"
        f3 = e2e.checkout / f"R23_1_c93_{missing_idx}_f1.md"
        f2.write_bytes(b"U0 f2\n")
        prop2 = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=f"r23_01_case93_{missing_idx}",
            resources=(RiskResource("c2"),),
            targets=(
                TargetWriteInput(e2e.checkout, f2.name, b"U1 f2\n", ManagedFormat.RAW, "r0"),
                TargetWriteInput(e2e.checkout, f3.name, b"U1 f3\n", ManagedFormat.RAW, "r1"),
            ),
        )
        monkeypatch.setattr(e2e.proposals, "update_journal", _stop_after_both_pub)
        with pytest.raises(BrainError):
            e2e.svc.apply_proposal(
                prop2.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    prop2,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        jid2 = e2e.svc.get_proposal(prop2.proposal_id).active_journal_id or ""

        monkeypatch.setattr(e2e.proposals, "update_journal", _stop_before_closed)
        with pytest.raises(BrainError):
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid2
            )
        monkeypatch.undo()

        j2_settled = e2e.svc.get_journal(jid2)
        rep_m = Path(j2_settled.files[missing_idx].replacement_staging_path)
        hold_m = rep_m.parent / f"rb-hold-{missing_idx}"
        assert hold_m.exists() and not rep_m.exists()
        real_publish(hold_m, rep_m)

        j2_leg = _persist_legacy_no_hold(j2_settled)
        keep_idx = 1 - missing_idx
        new_files = (
            (j2_leg.files[0], with_journal_entry(j2_leg.files[1], hold_required=True))
            if missing_idx == 0
            else (with_journal_entry(j2_leg.files[0], hold_required=True), j2_leg.files[1])
        )
        e2e.proposals.update_journal(replace(j2_leg, files=new_files, updated_at=_done_utc()))
        j2_reloaded = e2e.svc.get_journal(jid2)
        raw2 = json.loads(encode_journal(j2_reloaded).decode("utf-8"))
        assert (
            "hold_required" not in raw2["files"][missing_idx]
            and raw2["files"][missing_idx].get("legacy_missing_hold_required") is True
        )
        assert (
            raw2["files"][keep_idx].get("hold_required") is True
            and "legacy_missing_hold_required" not in raw2["files"][keep_idx]
        )

        rep_c93 = reconcile_and_classify_journals(
            e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep_c93.recovery_required_journals == 1 and rep_c93.rolled_back_journals == 0
        assert e2e.svc.get_journal(jid2).status is ProposalStatus.RECOVERY_REQUIRED

    # 3. Explicit hold_required=False clears legacy flag & codec rejects non-bool / contradictory fields.
    assert j2_reloaded is not None
    cleared = with_journal_entry(j2_reloaded.files[0], hold_required=False)
    assert cleared.hold_required is False and cleared.legacy_missing_hold_required is False
    raw_cleared = json.loads(
        encode_journal(replace(j2_reloaded, files=(cleared, j2_reloaded.files[1]))).decode("utf-8")
    )
    assert raw_cleared["files"][0].get("hold_required") is False
    assert "legacy_missing_hold_required" not in raw_cleared["files"][0]

    bad_vals_r23: tuple[Any, ...] = (None, 0, 1, [], "true")
    for bad_val in bad_vals_r23:
        bad_obj = json.loads(encode_journal(j2_reloaded).decode("utf-8"))
        bad_obj["files"][0]["legacy_missing_hold_required"] = bad_val
        with pytest.raises(BrainError) as bad_exc:
            decode_journal(json.dumps(bad_obj).encode("utf-8"))
        assert bad_exc.value.code is ErrorCode.INVALID_INPUT

    contradict_obj = json.loads(encode_journal(j2_reloaded).decode("utf-8"))
    contradict_obj["files"][0]["legacy_missing_hold_required"] = True
    contradict_obj["files"][0]["hold_required"] = False
    with pytest.raises(BrainError) as contra_exc:
        decode_journal(json.dumps(contradict_obj).encode("utf-8"))
    assert contra_exc.value.code is ErrorCode.INVALID_INPUT


def _stage_interrupted_finish_revert_hardlink(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    *,
    prop_id: str,
    jid: str,
    j0: ApplyJournal,
    bak: Path,
    tgt: Path,
    real_pub_nr: Any,
    done_utc_fn: Any,
) -> ApplyJournal:
    """Create the interrupted half-hardlink finish-revert state on Windows DACL drift or POSIX directly."""
    if sys.platform == "win32":
        def _link_partial(src: Path, dst: Path) -> None:
            if src == bak and dst == tgt:
                os.link(src, dst)
                raise OSError("unlink failed after hardlink")
            real_pub_nr(src, dst)

        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _link_partial)
        with pytest.raises(BrainError):
            run_applied_rollback_entries(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                prop=e2e.proposals.get_proposal(prop_id),
                journal=j0,
                grant=e2e.authority.recovery_grant(j0.grant_id),
                done_utc_fn=done_utc_fn,
                check_q25_fn=None,
                emit_crashpoints=False,
                resume=True,
                data_root=e2e.root,
            )
        monkeypatch.undo()
    else:
        from superbrain.application._review_apply_ops import save_rolling_back_journal, with_journal_entry

        save_rolling_back_journal(
            e2e.proposals, j0, [with_journal_entry(j0.files[0], backup_path=str(bak))], done_utc_fn()
        )
        os.link(bak, tgt)
    j_after = e2e.proposals.get_journal(jid)
    assert j_after.files[0].phase is FileJournalPhase.PLANNED and j_after.files[0].backup_path == str(bak)
    assert tgt.exists() and bak.exists()
    return j_after


@pytest.mark.parametrize(
    "case",
    [
        "active_transient_read_io",
        "active_persistent_read_io",
        "ended_grant_read_io",
        "unrecorded_planned_read_io",
        "finish_revert_read_io",
        "genuine_wrong_digest_control",
    ],
)
def test_r23_02_backup_content_read_io_error_preserves_backup_path(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R22-04 (R23): Read IOError during ``file_digest(bak)`` while ``stat`` succeeds must preserve ``backup_path``."""
    assert e2e.os_.physical is not None
    real_publish = e2e.os_.publisher.publish
    real_pub_nr = cast(NoReplacePublisher, e2e.os_.publisher).publish_no_replace
    real_secure = e2e.os_.permissions.secure_file
    orig_u = e2e.proposals.update_journal

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    tgt = e2e.checkout / f"R23_2_{case}.json"
    u0_t = json.dumps({"theme": "dark", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
    tgt.write_text(u0_t, encoding="utf-8", newline="\n")
    if sys.platform == "win32":
        real_secure(tgt)
        grant(tgt, _USERS_SID, _FILE_GENERIC_READ)
    else:
        tgt.chmod(0o644)
    js_t = merge_json_keys(
        u0_t, key_path=("mcpServers", "super-brain"), value={"command": "brain-mcp"}, expected_slice_digest=None
    )
    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason=f"r23_02_{case}",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(
                e2e.checkout,
                tgt.name,
                js_t.updated_text.encode("utf-8"),
                ManagedFormat.JSON,
                "mcpServers.super-brain",
                js_t.slice_digest,
            ),
        ),
    )
    e2e.svc.apply_proposal(
        prop.proposal_id,
        approval=_sign_proposal_msg(
            e2e.rt,
            e2e.rt.store.store_id,
            prop,
            action=ApprovalAction.APPLY,
            recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
        ),
        signer_id=e2e.signer.signer_id,
        channel=ApprovalChannel.SSH_KEY,
    )
    obj_t = json.loads(tgt.read_text(encoding="utf-8"))
    obj_t["u1Keep"] = True
    tgt.write_text(json.dumps(obj_t, indent=2) + "\n", encoding="utf-8", newline="\n")
    if sys.platform == "win32":
        grant(tgt, _AUTH_USERS_SID, _FILE_GENERIC_READ)
    else:
        tgt.chmod(0o644)
    plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
    rb_msg = _sign_proposal_msg(
        e2e.rt,
        e2e.rt.store.store_id,
        e2e.svc.get_proposal(prop.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan.target_files,
        resource_digests=plan.resource_digests,
    )
    baks: list[Path] = []

    if case in ("unrecorded_planned_read_io", "finish_revert_read_io"):
        def _crash_after_move_to_rb_bak(src: Path, dst: Path) -> None:
            real_publish(src, dst)
            if src == tgt and dst.name.startswith("rb-bak-"):
                if case == "finish_revert_read_io":
                    real_secure(dst)
                baks.append(dst)
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash right after publish(tgt, rb-bak-0)")

        monkeypatch.setattr(e2e.os_.publisher, "publish", _crash_after_move_to_rb_bak)
    else:
        def _record_bak_and_stop(src: Path, dst: Path) -> None:
            real_publish(src, dst)
            if src == tgt and dst.name.startswith("rb-bak-"):
                baks.append(dst)

        def _stop_after_orig_moved(j: ApplyJournal) -> ApplyJournal:
            saved = orig_u(j)
            if (
                saved.status is ProposalStatus.ROLLING_BACK
                and saved.files[0].phase is FileJournalPhase.ORIGINAL_MOVED
            ):
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after ORIGINAL_MOVED recorded")
            return saved

        monkeypatch.setattr(e2e.os_.publisher, "publish", _record_bak_and_stop)
        monkeypatch.setattr(e2e.proposals, "update_journal", _stop_after_orig_moved)

    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            prop.proposal_id,
            approval=rb_msg,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan,
        )
    monkeypatch.undo()
    assert baks and baks[0].exists() and not tgt.exists()
    jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
    j0 = e2e.proposals.get_journal(jid)
    bak = baks[0]

    if case == "genuine_wrong_digest_control":
        assert j0.files[0].backup_path == str(bak)
        bak.chmod(0o600)
        bak.write_bytes(b"tampered backup bytes\n")
        if sys.platform == "win32":
            real_secure(bak)
        rep_bad = reconcile_and_classify_journals(
            e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep_bad.recovery_required_journals == 1 and rep_bad.touched_journal_ids == (jid,)
        j_bad = e2e.svc.get_journal(jid)
        assert j_bad.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_bad.files[0].backup_path is None
        return

    if case == "finish_revert_read_io":
        j0 = _stage_interrupted_finish_revert_hardlink(
            e2e, monkeypatch, prop_id=prop.proposal_id, jid=jid, j0=j0, bak=bak, tgt=tgt,
            real_pub_nr=real_pub_nr, done_utc_fn=_done_utc,
        )

    if case == "ended_grant_read_io":
        e2e.authority.end_recovery_grant(
            grant_id=j0.grant_id, reason="trust_reset", final_status="recovery_required"
        )

    import superbrain.application._review_apply_ops as _ops_mod
    import superbrain.application._review_apply_revert as _rev_mod

    orig_digest = _ops_mod.file_digest
    bak_digest_calls = [0]

    def _fault_digest(p: Path) -> str:
        if p == bak:
            bak_digest_calls[0] += 1
            if case == "finish_revert_read_io" and bak_digest_calls[0] < 3:
                return orig_digest(p)
            raise BrainError(ErrorCode.IO_ERROR, f"transient bak content read io error: {p}")
        return orig_digest(p)

    monkeypatch.setattr(_ops_mod, "file_digest", _fault_digest)
    monkeypatch.setattr(_rev_mod, "file_digest", _fault_digest)

    rep_err = reconcile_and_classify_journals(
        e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
        config_merger=SharedConfigMergerAdapter(),
    )
    assert rep_err.recovery_required_journals == 0 and rep_err.touched_journal_ids == ()
    j_mid = e2e.svc.get_journal(jid)
    assert j_mid.status is ProposalStatus.ROLLING_BACK
    expected_phase = (
        FileJournalPhase.PLANNED
        if case in ("unrecorded_planned_read_io", "finish_revert_read_io")
        else FileJournalPhase.ORIGINAL_MOVED
    )
    assert j_mid.files[0].phase is expected_phase
    expected_bak = None if case == "unrecorded_planned_read_io" else str(bak)
    assert j_mid.files[0].backup_path == expected_bak
    if case != "ended_grant_read_io":
        assert e2e.authority.recovery_grant(j0.grant_id).state == "active"

    if case == "finish_revert_read_io":
        assert bak_digest_calls[0] >= 3
        assert bak.exists() and tgt.exists()

    if case == "active_persistent_read_io":
        # A second persistent read failure also keeps ORIGINAL_MOVED + backup_path and grant active before recovery.
        rep_err2 = reconcile_and_classify_journals(
            e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep_err2.recovery_required_journals == 0 and rep_err2.touched_journal_ids == ()
        assert e2e.svc.get_journal(jid).files[0].backup_path == str(bak)

    monkeypatch.undo()
    rep_clear = reconcile_and_classify_journals(
        e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
        config_merger=SharedConfigMergerAdapter(),
    )
    if case == "ended_grant_read_io":
        # Ended grant settles RECOVERY_REQUIRED with verified existing backup_path STILL preserved.
        assert rep_clear.recovery_required_journals == 1 and rep_clear.touched_journal_ids == (jid,)
        j_end = e2e.svc.get_journal(jid)
        assert j_end.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_end.files[0].backup_path == str(bak)
    elif case == "finish_revert_read_io":
        # Hardlink finish-revert retry unlinks leftover bak, settles RECOVERY_REQUIRED, and clears backup_path.
        assert rep_clear.recovery_required_journals == 1 and rep_clear.touched_journal_ids == (jid,)
        j_fin = e2e.svc.get_journal(jid)
        assert j_fin.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_fin.files[0].backup_path is None
        assert tgt.exists() and not bak.exists()
    else:
        assert rep_clear.rolled_back_journals == 1 and rep_clear.recovery_required_journals == 0
        assert e2e.svc.get_journal(jid).status is ProposalStatus.ROLLED_BACK


@pytest.mark.parametrize(
    ("path_kind", "mount_at", "swap_mode"),
    [
        ("data_root", "base", "swap_before_harden"),
        ("data_root", "journal_dir", "swap_before_harden"),
        ("fallback", "base", "swap_before_harden"),
        ("fallback", "journal_dir", "swap_before_harden"),
        ("data_root", "base", "swap_during_harden"),
        ("data_root", "journal_dir", "swap_during_harden"),
        ("fallback", "base", "swap_during_harden"),
        ("fallback", "journal_dir", "swap_during_harden"),
    ],
)
def test_r23_03_ensure_trusted_dir_rejects_mount_swap_before_and_during_hardening(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    path_kind: str,
    mount_at: str,
    swap_mode: str,
) -> None:
    """R22-03 (R23): ``_ensure_trusted_dir`` must re-verify volume/identity before & after ``secure_directory``."""
    import hashlib

    from superbrain.application._review_apply_ops import select_staging_dir
    from superbrain.ports.os import PhysicalObjectId

    assert e2e.os_.physical is not None
    real_same_vol = e2e.os_.physical.same_volume
    real_stat = e2e.os_.physical.stat_physical_identity
    real_secure_dir = e2e.os_.permissions.secure_directory
    orig_mkdir = Path.mkdir

    jid = f"jr23-3-{path_kind}-{mount_at}-{swap_mode}"
    if path_kind == "data_root":
        target_root = e2e.checkout.parent / f"r23_3_{path_kind}_{mount_at}_{swap_mode}"
        target_root.mkdir(parents=True, exist_ok=True)
        e2e.os_.permissions.secure_directory(target_root)
        base = e2e.root / "apply_staging"
    else:
        tag = hashlib.sha256(OWNER.encode("utf-8")).hexdigest()[:12]
        fb_parent = e2e.checkout.parent / f"r23_3_parent_{mount_at}_{swap_mode}"
        fb_parent.mkdir(parents=True, exist_ok=True)
        e2e.os_.permissions.secure_directory(fb_parent)
        target_root = fb_parent / "checkout"
        target_root.mkdir(parents=True, exist_ok=True)
        e2e.os_.permissions.secure_directory(target_root)
        base = fb_parent / f".ensemble-brain-apply-{tag}"

    swap_target = base if mount_at == "base" else (base / jid)
    if mount_at == "journal_dir" and path_kind == "fallback":
        base.mkdir(parents=True, exist_ok=True)
        real_secure_dir(base)

    swapped = [False]
    hardened_swapped = [False]
    secure_calls: list[Path] = []

    def _same_vol_spy(a: Path, b: Path) -> bool:
        if path_kind == "fallback" and (a == e2e.root or b == e2e.root):
            return False
        if swap_mode == "swap_before_harden" and swapped[0] and (a == swap_target or b == swap_target):
            return False
        return bool(real_same_vol(a, b))

    def _mkdir_spy(self_p: Path, mode: int = 0o777, parents: bool = False, exist_ok: bool = False) -> None:
        orig_mkdir(self_p, mode=mode, parents=parents, exist_ok=exist_ok)
        if self_p == swap_target and swap_mode == "swap_before_harden":
            swapped[0] = True

    orig_ensure_dir = getattr(e2e.os_.physical, "ensure_dir_on_volume", None)
    if orig_ensure_dir is not None:

        def _ensure_dir_spy(path: Path, **kwargs: Any) -> Any:
            out = orig_ensure_dir(path, **kwargs)
            if path == swap_target and swap_mode == "swap_before_harden":
                swapped[0] = True
            return out

        monkeypatch.setattr(e2e.os_.physical, "ensure_dir_on_volume", _ensure_dir_spy)

    def _secure_spy(path: Path) -> None:
        secure_calls.append(path)
        real_secure_dir(path)
        if path == swap_target and swap_mode == "swap_during_harden":
            hardened_swapped[0] = True

    def _stat_spy(path: Path) -> PhysicalObjectId | None:
        res = real_stat(path)
        if path == swap_target and swap_mode == "swap_during_harden" and hardened_swapped[0] and res is not None:
            return PhysicalObjectId(
                volume_id=res.volume_id, object_id=res.object_id + ":swapped", is_link=res.is_link, is_dir=res.is_dir
            )
        return res

    monkeypatch.setattr(e2e.os_.physical, "same_volume", _same_vol_spy)
    monkeypatch.setattr(e2e.os_.physical, "stat_physical_identity", _stat_spy)
    monkeypatch.setattr(e2e.os_.permissions, "secure_directory", _secure_spy)
    monkeypatch.setattr(Path, "mkdir", _mkdir_spy)

    with pytest.raises(BrainError) as exc:
        select_staging_dir(target_root, e2e.root, jid, OWNER, e2e.os_)
    monkeypatch.undo()

    if swap_mode == "swap_before_harden":
        assert exc.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        assert swap_target not in secure_calls
    else:
        assert exc.value.code is ErrorCode.UNSAFE_PATH
        assert swap_target in secure_calls


@pytest.mark.parametrize(
    "case",
    [
        "original_moved_single_stat_brain_io",
        "finish_revert_planner_single_stat_brain_io",
        "finish_revert_executor_precheck_stat_brain_io",
        "finish_revert_executor_verify_bak_single_stat_brain_io",
        "ended_grant_single_stat_brain_io",
        "control_target_file_acl_brain_io_still_fails_closed",
    ],
)
def test_r24_01_backup_stat_brain_io_error_preserves_rolling_back_for_retry(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R22-04 (R24): Transient ``BrainError(IO_ERROR)`` from ``stat_physical_identity(bak)``
    must preserve ``ROLLING_BACK``."""
    import superbrain.application._review_apply_rollback as _rb_mod

    assert e2e.os_.physical is not None
    real_publish = e2e.os_.publisher.publish
    real_pub_nr = cast(NoReplacePublisher, e2e.os_.publisher).publish_no_replace
    real_secure = e2e.os_.permissions.secure_file
    real_stat = e2e.os_.physical.stat_physical_identity
    real_file_acl = e2e.os_.permissions.file_acl
    orig_u = e2e.proposals.update_journal

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    tgt = e2e.checkout / f"R24_1_{case}.json"
    u0_t = json.dumps({"theme": "dark", "mcpServers": {"userMcp": {"command": "npx"}}}, indent=2) + "\n"
    tgt.write_text(u0_t, encoding="utf-8", newline="\n")
    if sys.platform == "win32":
        real_secure(tgt)
        grant(tgt, _USERS_SID, _FILE_GENERIC_READ)
    else:
        tgt.chmod(0o644)
    js_t = merge_json_keys(
        u0_t, key_path=("mcpServers", "super-brain"), value={"command": "brain-mcp"}, expected_slice_digest=None
    )
    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason=f"r24_01_{case}",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(
                e2e.checkout,
                tgt.name,
                js_t.updated_text.encode("utf-8"),
                ManagedFormat.JSON,
                "mcpServers.super-brain",
                js_t.slice_digest,
            ),
        ),
    )
    e2e.svc.apply_proposal(
        prop.proposal_id,
        approval=_sign_proposal_msg(
            e2e.rt,
            e2e.rt.store.store_id,
            prop,
            action=ApprovalAction.APPLY,
            recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
        ),
        signer_id=e2e.signer.signer_id,
        channel=ApprovalChannel.SSH_KEY,
    )
    obj_t = json.loads(tgt.read_text(encoding="utf-8"))
    obj_t["u1Keep"] = True
    tgt.write_text(json.dumps(obj_t, indent=2) + "\n", encoding="utf-8", newline="\n")
    if sys.platform == "win32":
        grant(tgt, _AUTH_USERS_SID, _FILE_GENERIC_READ)
    else:
        tgt.chmod(0o644)
    plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
    rb_msg = _sign_proposal_msg(
        e2e.rt,
        e2e.rt.store.store_id,
        e2e.svc.get_proposal(prop.proposal_id),
        action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK,
        target_files=plan.target_files,
        resource_digests=plan.resource_digests,
    )
    baks: list[Path] = []
    finish_cases = (
        "finish_revert_planner_single_stat_brain_io",
        "finish_revert_executor_precheck_stat_brain_io",
        "finish_revert_executor_verify_bak_single_stat_brain_io",
        "ended_grant_single_stat_brain_io",
    )

    if case == "control_target_file_acl_brain_io_still_fails_closed":
        def _crash_before_move_to_rb_bak(src: Path, dst: Path) -> None:
            if src == tgt and dst.name.startswith("rb-bak-"):
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash right before publish(tgt, rb-bak-0)")
            real_publish(src, dst)

        monkeypatch.setattr(e2e.os_.publisher, "publish", _crash_before_move_to_rb_bak)
    elif case in finish_cases:
        def _crash_after_move_to_rb_bak(src: Path, dst: Path) -> None:
            real_publish(src, dst)
            if src == tgt and dst.name.startswith("rb-bak-"):
                real_secure(dst)
                baks.append(dst)
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "crash right after publish(tgt, rb-bak-0)")

        monkeypatch.setattr(e2e.os_.publisher, "publish", _crash_after_move_to_rb_bak)
    else:
        def _record_bak_and_stop(src: Path, dst: Path) -> None:
            real_publish(src, dst)
            if src == tgt and dst.name.startswith("rb-bak-"):
                baks.append(dst)

        def _stop_after_orig_moved(j: ApplyJournal) -> ApplyJournal:
            saved = orig_u(j)
            if (
                saved.status is ProposalStatus.ROLLING_BACK
                and saved.files[0].phase is FileJournalPhase.ORIGINAL_MOVED
            ):
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after ORIGINAL_MOVED recorded")
            return saved

        monkeypatch.setattr(e2e.os_.publisher, "publish", _record_bak_and_stop)
        monkeypatch.setattr(e2e.proposals, "update_journal", _stop_after_orig_moved)

    with pytest.raises(BrainError):
        e2e.svc.rollback_applied_proposal(
            prop.proposal_id,
            approval=rb_msg,
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            plan=plan,
        )
    monkeypatch.undo()
    jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
    assert jid

    if case == "control_target_file_acl_brain_io_still_fails_closed":
        assert tgt.exists()
        acl_calls = [0]
        real_check_ancestors = e2e.os_.permissions.check_ancestors

        def _fault_tgt_acl(p: Path) -> Any:
            if Path(p) == tgt:
                acl_calls[0] += 1
                if acl_calls[0] >= 2:
                    raise BrainError(ErrorCode.IO_ERROR, f"acl probe io error on {p}")
            return real_file_acl(p)

        def _fault_posix_ancestors(p: Path) -> Any:
            if Path(p) == tgt:
                acl_calls[0] += 1
                if acl_calls[0] >= 2:
                    raise BrainError(ErrorCode.IO_ERROR, f"perm probe io error on {p}")
            return real_check_ancestors(p)

        if sys.platform == "win32":
            monkeypatch.setattr(e2e.os_.permissions, "file_acl", _fault_tgt_acl)
        else:
            monkeypatch.setattr(e2e.os_.permissions, "check_ancestors", _fault_posix_ancestors)

        rep_ctrl = reconcile_and_classify_journals(
            e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        assert rep_ctrl.recovery_required_journals == 1 and rep_ctrl.touched_journal_ids == (jid,)
        assert acl_calls[0] >= 2
        assert e2e.svc.get_journal(jid).status is ProposalStatus.RECOVERY_REQUIRED
        return

    assert baks and baks[0].exists() and not tgt.exists()
    j0 = e2e.proposals.get_journal(jid)
    bak = baks[0]

    if case in finish_cases:
        j0 = _stage_interrupted_finish_revert_hardlink(
            e2e, monkeypatch, prop_id=prop.proposal_id, jid=jid, j0=j0, bak=bak, tgt=tgt,
            real_pub_nr=real_pub_nr, done_utc_fn=_done_utc,
        )

    if case == "ended_grant_single_stat_brain_io":
        e2e.authority.end_recovery_grant(
            grant_id=j0.grant_id, reason="trust_reset", final_status="recovery_required"
        )

    in_exec_precheck = [False]
    orig_exec_precheck = cast(Any, _rb_mod).verify_applied_rb_executor_entry

    def _spy_exec_precheck(*args: Any, **kwargs: Any) -> Any:
        in_exec_precheck[0] = True
        try:
            return orig_exec_precheck(*args, **kwargs)
        finally:
            in_exec_precheck[0] = False

    if case == "finish_revert_executor_precheck_stat_brain_io":
        monkeypatch.setattr(_rb_mod, "verify_applied_rb_executor_entry", _spy_exec_precheck)

    in_finish = [False]
    orig_finish = cast(Any, _rb_mod).execute_finish_hardened_revert

    def _spy_finish(*args: Any, **kwargs: Any) -> Any:
        in_finish[0] = True
        try:
            return orig_finish(*args, **kwargs)
        finally:
            in_finish[0] = False

    if case == "finish_revert_executor_verify_bak_single_stat_brain_io":
        monkeypatch.setattr(_rb_mod, "execute_finish_hardened_revert", _spy_finish)

    stat_calls = [0]
    exec_precheck_stat_calls = [0]
    finish_stat_calls = [0]

    def _fault_stat(p: Path) -> Any:
        if Path(p) == bak:
            if case == "finish_revert_executor_precheck_stat_brain_io":
                if in_exec_precheck[0]:
                    exec_precheck_stat_calls[0] += 1
                    if exec_precheck_stat_calls[0] == 1:
                        raise BrainError(ErrorCode.IO_ERROR, f"cannot open handle for {p}: winerror 32")
            elif case == "finish_revert_executor_verify_bak_single_stat_brain_io":
                if in_finish[0]:
                    finish_stat_calls[0] += 1
                    if finish_stat_calls[0] == 2:
                        raise BrainError(ErrorCode.IO_ERROR, f"cannot open handle for {p}: winerror 32")
            else:
                stat_calls[0] += 1
                if stat_calls[0] == 1:
                    raise BrainError(ErrorCode.IO_ERROR, f"cannot open handle for {p}: winerror 32")
        return real_stat(p)

    monkeypatch.setattr(e2e.os_.physical, "stat_physical_identity", _fault_stat)

    rep_err = reconcile_and_classify_journals(
        e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
        config_merger=SharedConfigMergerAdapter(),
    )
    assert rep_err.recovery_required_journals == 0 and rep_err.touched_journal_ids == ()
    j_mid = e2e.svc.get_journal(jid)
    assert j_mid.status is ProposalStatus.ROLLING_BACK
    expected_phase = FileJournalPhase.PLANNED if case in finish_cases else FileJournalPhase.ORIGINAL_MOVED
    assert j_mid.files[0].phase is expected_phase
    assert j_mid.files[0].backup_path == str(bak)
    if case == "finish_revert_executor_precheck_stat_brain_io":
        assert exec_precheck_stat_calls[0] >= 1
        assert bak.exists() and tgt.exists()
    elif case == "finish_revert_executor_verify_bak_single_stat_brain_io":
        assert finish_stat_calls[0] >= 2
        assert bak.exists() and tgt.exists()
    else:
        assert stat_calls[0] >= 1
    if case != "ended_grant_single_stat_brain_io":
        assert e2e.authority.recovery_grant(j0.grant_id).state == "active"

    monkeypatch.undo()
    rep_clear = reconcile_and_classify_journals(
        e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
        config_merger=SharedConfigMergerAdapter(),
    )
    if case == "ended_grant_single_stat_brain_io":
        assert rep_clear.recovery_required_journals == 1 and rep_clear.touched_journal_ids == (jid,)
        j_end = e2e.svc.get_journal(jid)
        assert j_end.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_end.files[0].backup_path == str(bak)
    elif case in (
        "finish_revert_planner_single_stat_brain_io",
        "finish_revert_executor_precheck_stat_brain_io",
        "finish_revert_executor_verify_bak_single_stat_brain_io",
    ):
        assert rep_clear.recovery_required_journals == 1 and rep_clear.touched_journal_ids == (jid,)
        j_fin = e2e.svc.get_journal(jid)
        assert j_fin.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_fin.files[0].backup_path is None
        assert tgt.exists() and not bak.exists()
    else:
        assert rep_clear.rolled_back_journals == 1 and rep_clear.recovery_required_journals == 0
        assert e2e.svc.get_journal(jid).status is ProposalStatus.ROLLED_BACK


@pytest.mark.parametrize(
    "case",
    [
        "swap_data_root_base_before_acl_write",
        "swap_fallback_journal_dir_before_acl_write",
        "positive_pinned_handle_acl_write",
    ],
)
def test_r24_02_secure_directory_pins_handle_identity_before_acl_write(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R22-03 (R24): Directory ACL hardening must verify handle identity and write via the verified open handle."""
    import hashlib
    import stat as stat_mod

    from superbrain.application._review_apply_ops import select_staging_dir

    assert e2e.os_.physical is not None
    real_same_vol = e2e.os_.physical.same_volume
    real_stat = e2e.os_.physical.stat_physical_identity
    real_secure_dir = e2e.os_.permissions.secure_directory

    jid = f"jr24-2-{case}"
    if case == "swap_fallback_journal_dir_before_acl_write":
        tag = hashlib.sha256(OWNER.encode("utf-8")).hexdigest()[:12]
        fb_parent = e2e.checkout.parent / f"r24_2_parent_{case}"
        fb_parent.mkdir(parents=True, exist_ok=True)
        real_secure_dir(fb_parent)
        target_root = fb_parent / "checkout"
        target_root.mkdir(parents=True, exist_ok=True)
        real_secure_dir(target_root)
        base = fb_parent / f".ensemble-brain-apply-{tag}"
        base.mkdir(parents=True, exist_ok=True)
        real_secure_dir(base)
        swap_target = base / jid
    else:
        target_root = e2e.checkout.parent / f"r24_2_root_{case}"
        target_root.mkdir(parents=True, exist_ok=True)
        real_secure_dir(target_root)
        base = e2e.root / "apply_staging"
        swap_target = base

    victim_dir = e2e.checkout.parent / f"r24_2_victim_{case}"
    victim_dir.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        grant(victim_dir, _USERS_SID, _FILE_GENERIC_READ)
    else:
        victim_dir.chmod(0o755)
    orig_moved_aside = e2e.checkout.parent / f"r24_2_aside_{case}"

    def _dir_perm_state(p: Path) -> Any:
        if sys.platform == "win32":
            return e2e.os_.permissions.file_acl(p)
        return stat_mod.S_IMODE(p.stat().st_mode)

    victim_state_before = _dir_perm_state(victim_dir)
    target_id_before: list[str] = []
    victim_id = real_stat(victim_dir)
    assert victim_id is not None

    acl_write_by_path: list[Any] = []
    acl_write_by_handle: list[Any] = []
    swapped = [False]

    if sys.platform == "win32":
        import win32security

        orig_set_named = win32security.SetNamedSecurityInfo
        orig_set_by_handle = win32security.SetSecurityInfo

        def _spy_set_named(*args: Any, **kwargs: Any) -> Any:
            acl_write_by_path.append(args[0])
            return orig_set_named(*args, **kwargs)

        def _spy_set_handle(*args: Any, **kwargs: Any) -> Any:
            acl_write_by_handle.append(args[0])
            return orig_set_by_handle(*args, **kwargs)

        monkeypatch.setattr(win32security, "SetNamedSecurityInfo", _spy_set_named)
        monkeypatch.setattr(win32security, "SetSecurityInfo", _spy_set_handle)
    else:
        orig_chmod = os.chmod
        orig_fchmod = os.fchmod

        def _spy_chmod(p: Any, mode: int, *args: Any, **kwargs: Any) -> Any:
            acl_write_by_path.append(os.fspath(p))
            return orig_chmod(p, mode, *args, **kwargs)

        def _spy_fchmod(fd: int, mode: int) -> Any:
            acl_write_by_handle.append(fd)
            return orig_fchmod(fd, mode)

        monkeypatch.setattr(os, "chmod", _spy_chmod)
        monkeypatch.setattr(os, "fchmod", _spy_fchmod)

    def _same_vol_fb(a: Path, b: Path) -> bool:
        if case == "swap_fallback_journal_dir_before_acl_write" and (a == e2e.root or b == e2e.root):
            return False
        return bool(real_same_vol(a, b))

    def _swap_before_secure(path: Path) -> None:
        if path == swap_target and case != "positive_pinned_handle_acl_write" and not swapped[0]:
            pre = real_stat(swap_target)
            assert pre is not None
            target_id_before.append(pre.token())
            swapped[0] = True
            acl_write_by_path.clear()
            acl_write_by_handle.clear()
            swap_target.rename(orig_moved_aside)
            victim_dir.rename(swap_target)
        elif path == swap_target and case == "positive_pinned_handle_acl_write":
            acl_write_by_path.clear()
            acl_write_by_handle.clear()
        real_secure_dir(path)

    monkeypatch.setattr(e2e.os_.physical, "same_volume", _same_vol_fb)
    monkeypatch.setattr(e2e.os_.permissions, "secure_directory", _swap_before_secure)

    if case == "positive_pinned_handle_acl_write":
        out_dir = select_staging_dir(target_root, e2e.root, jid, OWNER, e2e.os_)
        monkeypatch.undo()
        assert out_dir == (e2e.root / "apply_staging" / jid)
        assert not acl_write_by_path, f"pinned directory hardening must not write ACL by path: {acl_write_by_path}"
        assert len(acl_write_by_handle) >= 2
        return

    with pytest.raises(BrainError) as exc:
        select_staging_dir(target_root, e2e.root, jid, OWNER, e2e.os_)
    monkeypatch.undo()

    assert exc.value.code is ErrorCode.UNSAFE_PATH
    assert swapped[0]
    assert not acl_write_by_path, f"victim dir must never get ACL written by path: {acl_write_by_path}"
    assert not acl_write_by_handle, f"victim dir must never get ACL written by handle: {acl_write_by_handle}"
    assert _dir_perm_state(swap_target) == victim_state_before
    cur_swap_id = real_stat(swap_target)
    assert cur_swap_id is not None and cur_swap_id.token() == victim_id.token()


@pytest.mark.parametrize(
    "case",
    [
        "applied_rollback_first_stat_io",
        "forward_apply_first_stat_io",
        "interrupted_rollback_first_stat_io",
        "control_genuine_digest_mismatch_still_reverts_and_fails_closed",
    ],
)
def test_r25_01_verified_move_to_backup_io_error_preserves_retry_across_all_callers(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R22-04 (R25): First-stat ``BrainError(IO_ERROR)`` inside ``verified_move_to_backup`` must
    preserve active recovery retry across all callers while genuine tampering still reverts & fails closed."""
    assert e2e.os_.physical is not None
    store_id = e2e.rt.store.store_id
    real_publish = e2e.os_.publisher.publish
    real_secure = e2e.os_.permissions.secure_file
    real_stat = e2e.os_.physical.stat_physical_identity
    orig_u = e2e.proposals.update_journal

    class _PreMoveStop(BaseException):
        pass

    sub = e2e.checkout / f"sub_r25_1_{case}"
    sub.mkdir()
    e2e.os_.permissions.secure_directory(sub)
    fp = sub / "T.md"
    fp.write_bytes(b"U0 r25_1\n")
    if sys.platform == "win32":
        real_secure(fp)
        grant(fp, _USERS_SID, _FILE_GENERIC_READ)

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason=f"r25_01_{case}",
        resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, f"{sub.name}/T.md", b"U1 r25_1\n", ManagedFormat.RAW, "r1"),),
    )

    if case == "forward_apply_first_stat_io":
        def _stop_before_bak(src: Path, dst: Path) -> None:
            if src == fp and dst.name.startswith("bak-"):
                raise _PreMoveStop("stop before bak- move")
            real_publish(src, dst)

        monkeypatch.setattr(e2e.os_.publisher, "publish", _stop_before_bak)
        with pytest.raises(_PreMoveStop):
            e2e.svc.apply_proposal(
                prop.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt, store_id, prop, action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        target_bak_prefix = "bak-"
        expected_mid_status = ProposalStatus.APPLYING
    elif case == "interrupted_rollback_first_stat_io":
        def _stop_after_rep_pub(j: ApplyJournal) -> ApplyJournal:
            saved = orig_u(j)
            if (
                saved.direction is JournalDirection.APPLY
                and saved.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
            ):
                raise _PreMoveStop("stop after REPLACEMENT_PUBLISHED")
            return saved

        monkeypatch.setattr(e2e.proposals, "update_journal", _stop_after_rep_pub)
        with pytest.raises(_PreMoveStop):
            e2e.svc.apply_proposal(
                prop.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt, store_id, prop, action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        target_bak_prefix = "rb-hold-"
        expected_mid_status = ProposalStatus.ROLLING_BACK
    else:
        e2e.svc.apply_proposal(
            prop.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt, store_id, prop, action=ApprovalAction.APPLY,
                recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
        rb_msg = _sign_proposal_msg(
            e2e.rt, store_id, e2e.svc.get_proposal(prop.proposal_id),
            action=ApprovalAction.ROLLBACK, recovery_scope=RecoveryScope.ROLLBACK,
            target_files=plan.target_files, resource_digests=plan.resource_digests,
        )

        def _stop_before_rb_bak(src: Path, dst: Path) -> None:
            if src == fp and dst.name.startswith("rb-bak-"):
                raise _PreMoveStop("stop before rb-bak- move")
            real_publish(src, dst)

        monkeypatch.setattr(e2e.os_.publisher, "publish", _stop_before_rb_bak)
        with pytest.raises(_PreMoveStop):
            e2e.svc.rollback_applied_proposal(
                prop.proposal_id, approval=rb_msg, signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY, plan=plan,
            )
        monkeypatch.undo()
        target_bak_prefix = "rb-bak-"
        expected_mid_status = ProposalStatus.ROLLING_BACK

    jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
    assert jid
    j_before = e2e.proposals.get_journal(jid)
    moved_bak: list[Path] = []
    fault_next_stat = [False]
    stat_fault_fired = [0]

    def _publish_and_arm(src: Path, dst: Path) -> None:
        real_publish(src, dst)
        if src == fp and dst.name.startswith(target_bak_prefix):
            moved_bak.append(dst)
            if case == "control_genuine_digest_mismatch_still_reverts_and_fails_closed":
                dst.chmod(0o600)
                dst.write_bytes(b"tampered moved backup\n")
                if sys.platform == "win32":
                    real_secure(dst)
            else:
                fault_next_stat[0] = True

    def _stat_first_bak_fault(p: Path) -> Any:
        if fault_next_stat[0] and moved_bak and Path(p) == moved_bak[0]:
            fault_next_stat[0] = False
            stat_fault_fired[0] += 1
            raise BrainError(ErrorCode.IO_ERROR, f"cannot open handle for {p}: winerror 32")
        return real_stat(p)

    monkeypatch.setattr(e2e.os_.publisher, "publish", _publish_and_arm)
    monkeypatch.setattr(e2e.os_.physical, "stat_physical_identity", _stat_first_bak_fault)

    if case == "interrupted_rollback_first_stat_io":
        with pytest.raises(BrainError) as rb_io_exc:
            e2e.svc.rollback_interrupted_journal(jid)
        monkeypatch.undo()
        assert rb_io_exc.value.code is ErrorCode.IO_ERROR
        assert stat_fault_fired[0] == 1
        assert e2e.svc.get_journal(jid).status is expected_mid_status
        assert e2e.authority.recovery_grant(j_before.grant_id).state == "active"
        assert moved_bak and moved_bak[0].exists() and not fp.exists()

        e2e.svc.rollback_interrupted_journal(jid)
        assert e2e.svc.get_journal(jid).status is ProposalStatus.ROLLED_BACK
        assert fp.read_bytes() == b"U0 r25_1\n"
        return

    rep1 = reconcile_and_classify_journals(
        e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
        config_merger=SharedConfigMergerAdapter(),
    )
    monkeypatch.undo()

    if case == "control_genuine_digest_mismatch_still_reverts_and_fails_closed":
        assert rep1.recovery_required_journals == 1 and rep1.touched_journal_ids == (jid,)
        j_fail = e2e.svc.get_journal(jid)
        assert j_fail.status is ProposalStatus.RECOVERY_REQUIRED
        assert fp.exists() and fp.read_bytes() == b"tampered moved backup\n"
        return

    assert stat_fault_fired[0] == 1
    assert rep1.recovery_required_journals == 0 and rep1.touched_journal_ids == ()
    j_mid = e2e.svc.get_journal(jid)
    assert j_mid.status is expected_mid_status
    assert e2e.authority.recovery_grant(j_before.grant_id).state == "active"
    assert moved_bak and moved_bak[0].exists() and not fp.exists()

    rep2 = reconcile_and_classify_journals(
        e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
        config_merger=SharedConfigMergerAdapter(),
    )
    if case == "forward_apply_first_stat_io":
        assert rep2.continued_journals == 1 and rep2.recovery_required_journals == 0
        assert e2e.svc.get_journal(jid).status is ProposalStatus.APPLIED
        assert fp.read_bytes() == b"U1 r25_1\n"
    else:
        assert rep2.rolled_back_journals == 1 and rep2.recovery_required_journals == 0
        assert e2e.svc.get_journal(jid).status is ProposalStatus.ROLLED_BACK
        assert fp.read_bytes() == b"U0 r25_1\n"


@pytest.mark.parametrize(
    "case",
    [
        "continue_apply_missing_nested_parents_swap_before_acl_write",
        "continue_apply_missing_nested_parents_positive_handle_write",
        "unpinned_permission_guard_fails_closed_capability_unavailable",
    ],
)
def test_r25_02_ensure_parent_dirs_and_unpinned_guard_require_handle_pinning(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R22-03 (R25): ``ensure_parent_dirs`` must pin handle identity, and unpinned guards must fail closed."""
    import stat as stat_mod

    from superbrain.application._review_apply_ops import ensure_parent_dirs, select_staging_dir
    from superbrain.ports.os import OsAdapters

    assert e2e.os_.physical is not None
    real_stat = e2e.os_.physical.stat_physical_identity
    real_secure_dir = e2e.os_.permissions.secure_directory

    if case == "unpinned_permission_guard_fails_closed_capability_unavailable":
        sec_calls: list[Path] = []
        inner_perm = e2e.os_.permissions

        class _UnpinnedGuard:
            def secure_directory(self, path: Path) -> None:
                sec_calls.append(path)
                inner_perm.secure_directory(path)

            def secure_file(self, path: Path) -> None:
                inner_perm.secure_file(path)

            def problems(self, root: Path) -> Any:
                return inner_perm.problems(root)

            def object_problems(self, path: Path) -> Any:
                return inner_perm.object_problems(path)

            def check_ancestors(self, path: Path) -> Any:
                return inner_perm.check_ancestors(path)

            def file_mode(self, path: Path) -> int | None:
                return inner_perm.file_mode(path)

            def restore_file_mode(self, path: Path, mode: int | None) -> None:
                inner_perm.restore_file_mode(path, mode)

            def file_acl(self, path: Path) -> str | None:
                return inner_perm.file_acl(path)

            def restore_file_acl(self, path: Path, acl: str | None) -> None:
                inner_perm.restore_file_acl(path, acl)

        unpinned_os = OsAdapters(
            paths=e2e.os_.paths,
            permissions=cast(Any, _UnpinnedGuard()),
            publisher=e2e.os_.publisher,
            locks=e2e.os_.locks,
            clock=e2e.os_.clock,
            traits=e2e.os_.traits,
            monotonic=e2e.os_.monotonic,
            physical=e2e.os_.physical,
        )
        troot = e2e.checkout.parent / "r25_2_unpinned_root"
        troot.mkdir(parents=True, exist_ok=True)
        real_secure_dir(troot)
        with pytest.raises(BrainError) as exc1:
            select_staging_dir(troot, e2e.root, "jr25-2-unpinned", OWNER, unpinned_os)
        assert exc1.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        with pytest.raises(BrainError) as exc2:
            ensure_parent_dirs(troot / "a" / "b", troot, unpinned_os)
        assert exc2.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        assert not sec_calls
        return

    nested_rel = f"r25_2_{case}/sub/leaf.json"
    nested_parent = e2e.checkout / f"r25_2_{case}"
    swap_target = nested_parent / "sub"
    victim_dir = e2e.checkout.parent / f"r25_2_victim_{case}"
    victim_dir.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        grant(victim_dir, _USERS_SID, _FILE_GENERIC_READ)
    else:
        victim_dir.chmod(0o755)
    aside_dir = e2e.checkout.parent / f"r25_2_aside_{case}"

    def _dir_perm_state(p: Path) -> Any:
        if sys.platform == "win32":
            return e2e.os_.permissions.file_acl(p)
        return stat_mod.S_IMODE(p.stat().st_mode)

    victim_state_before = _dir_perm_state(victim_dir)
    victim_id = real_stat(victim_dir)
    assert victim_id is not None

    acl_write_by_path: list[Any] = []
    acl_write_by_handle: list[Any] = []
    acl_write_handle_tokens: list[str] = []
    swapped = [False]

    if sys.platform == "win32":
        import win32security

        from superbrain.adapters.os.physical_fs import win_physical_id_from_handle

        orig_set_named = win32security.SetNamedSecurityInfo
        orig_set_by_handle = win32security.SetSecurityInfo

        def _spy_set_named(*args: Any, **kwargs: Any) -> Any:
            acl_write_by_path.append(args[0])
            return orig_set_named(*args, **kwargs)

        def _spy_set_handle(*args: Any, **kwargs: Any) -> Any:
            h = int(args[0])
            acl_write_by_handle.append(args[0])
            acl_write_handle_tokens.append(win_physical_id_from_handle(h, Path("<handle>")).token())
            return orig_set_by_handle(*args, **kwargs)

        monkeypatch.setattr(win32security, "SetNamedSecurityInfo", _spy_set_named)
        monkeypatch.setattr(win32security, "SetSecurityInfo", _spy_set_handle)
    else:
        orig_chmod = os.chmod
        orig_fchmod = os.fchmod

        def _spy_chmod(p: Any, mode: int, *args: Any, **kwargs: Any) -> Any:
            acl_write_by_path.append(os.fspath(p))
            return orig_chmod(p, mode, *args, **kwargs)

        def _spy_fchmod(fd: int, mode: int) -> Any:
            st = os.fstat(fd)
            acl_write_by_handle.append(fd)
            acl_write_handle_tokens.append(f"dev:{st.st_dev}:ino:{st.st_ino}")
            return orig_fchmod(fd, mode)

        monkeypatch.setattr(os, "chmod", _spy_chmod)
        monkeypatch.setattr(os, "fchmod", _spy_fchmod)

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason=f"r25_02_{case}",
        resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, nested_rel, b'{"ok": true}\n', ManagedFormat.RAW, "r1"),),
    )
    msg = _sign_proposal_msg(
        e2e.rt, e2e.rt.store.store_id, prop, action=ApprovalAction.APPLY,
        recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
    )

    def _spy_secure_dir(path: Path) -> None:
        if (
            path == swap_target
            and case == "continue_apply_missing_nested_parents_swap_before_acl_write"
            and not swapped[0]
        ):
            swapped[0] = True
            acl_write_by_path.clear()
            acl_write_by_handle.clear()
            swap_target.rename(aside_dir)
            victim_dir.rename(swap_target)
        elif path == nested_parent and case == "continue_apply_missing_nested_parents_positive_handle_write":
            acl_write_by_path.clear()
        real_secure_dir(path)

    monkeypatch.setattr(e2e.os_.permissions, "secure_directory", _spy_secure_dir)

    if case == "continue_apply_missing_nested_parents_positive_handle_write":
        e2e.svc.apply_proposal(
            prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
        monkeypatch.undo()
        assert (e2e.checkout / nested_rel).read_bytes() == b'{"ok": true}\n'
        parent_path_writes = [
            p for p in acl_write_by_path if Path(p).resolve().is_relative_to(nested_parent.resolve())
        ]
        assert not parent_path_writes, f"ensure_parent_dirs must not write ACL by path: {parent_path_writes}"
        nested_parent_id = real_stat(nested_parent)
        swap_target_id = real_stat(swap_target)
        assert nested_parent_id is not None and swap_target_id is not None
        assert nested_parent_id.token() in acl_write_handle_tokens
        assert swap_target_id.token() in acl_write_handle_tokens
        return

    with pytest.raises(BrainError) as exc:
        e2e.svc.apply_proposal(
            prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
    monkeypatch.undo()

    assert exc.value.code is ErrorCode.UNSAFE_PATH
    assert swapped[0]
    assert not acl_write_by_path, f"victim dir must never get ACL written by path: {acl_write_by_path}"
    assert not acl_write_by_handle, f"victim dir must never get ACL written by handle: {acl_write_by_handle}"
    assert _dir_perm_state(swap_target) == victim_state_before
    cur_swap_id = real_stat(swap_target)
    assert cur_swap_id is not None and cur_swap_id.token() == victim_id.token()


@pytest.mark.parametrize(
    "case",
    [
        "app_select_staging_same_vol_base_volume_swap_before_pin",
        "app_select_staging_cross_vol_journal_volume_swap_before_pin",
        "app_ensure_parent_dirs_nested_volume_swap_before_pin",
        "adapter_select_apply_staging_same_vol_base_volume_mismatch",
        "adapter_select_apply_staging_cross_vol_journal_volume_mismatch",
        "adapter_select_apply_staging_unpinned_guard_fails_closed",
    ],
)
def test_r26_01_volume_mismatch_before_pinning_writes_zero_acls(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R22-03 (R26): Pre-hardening handle identity must match the approved volume BEFORE writing any ACL/mode."""
    import hashlib

    from superbrain.adapters.os.physical_fs import select_apply_staging_dir
    from superbrain.application._review_apply_ops import ensure_parent_dirs, select_staging_dir
    from superbrain.ports.os import OsAdapters, PermissionProblem, PhysicalObjectId

    assert e2e.os_.physical is not None
    real_stat = e2e.os_.physical.stat_physical_identity
    real_same_vol = e2e.os_.physical.same_volume
    real_secure_dir = e2e.os_.permissions.secure_directory

    if case == "adapter_select_apply_staging_unpinned_guard_fails_closed":
        inner_perm = e2e.os_.permissions
        sec_calls: list[Path] = []

        class _UnpinnedAdapterGuard:
            def secure_directory(self, path: Path) -> None:
                sec_calls.append(path)
                inner_perm.secure_directory(path)

            def secure_file(self, path: Path) -> None:
                inner_perm.secure_file(path)

            def problems(self, root: Path) -> list[PermissionProblem]:
                return inner_perm.problems(root)

            def object_problems(self, path: Path) -> list[PermissionProblem]:
                return inner_perm.object_problems(path)

            def check_ancestors(self, path: Path) -> list[PermissionProblem]:
                return inner_perm.check_ancestors(path)

            def file_mode(self, path: Path) -> int | None:
                return inner_perm.file_mode(path)

            def restore_file_mode(self, path: Path, mode: int | None) -> None:
                inner_perm.restore_file_mode(path, mode)

            def file_acl(self, path: Path) -> str | None:
                return inner_perm.file_acl(path)

            def restore_file_acl(self, path: Path, acl: str | None) -> None:
                inner_perm.restore_file_acl(path, acl)

        unpinned_os = OsAdapters(
            paths=e2e.os_.paths,
            permissions=cast(Any, _UnpinnedAdapterGuard()),
            publisher=e2e.os_.publisher,
            locks=e2e.os_.locks,
            clock=e2e.os_.clock,
            traits=e2e.os_.traits,
            monotonic=e2e.os_.monotonic,
            physical=e2e.os_.physical,
        )
        troot = e2e.checkout.parent / "r26_1_unpinned_root"
        troot.mkdir(parents=True, exist_ok=True)
        real_secure_dir(troot)
        with pytest.raises(BrainError) as exc_unpinned:
            select_apply_staging_dir(troot, e2e.root, "jr26-1-unpinned", OWNER, unpinned_os)
        assert exc_unpinned.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        assert not sec_calls
        return

    acl_write_by_path: list[Any] = []
    acl_write_by_handle: list[Any] = []

    if sys.platform == "win32":
        import win32security

        orig_set_named = win32security.SetNamedSecurityInfo
        orig_set_by_handle = win32security.SetSecurityInfo

        def _spy_named(*args: Any, **kwargs: Any) -> Any:
            acl_write_by_path.append(args[0])
            return orig_set_named(*args, **kwargs)

        def _spy_handle(*args: Any, **kwargs: Any) -> Any:
            acl_write_by_handle.append(args[0])
            return orig_set_by_handle(*args, **kwargs)

        monkeypatch.setattr(win32security, "SetNamedSecurityInfo", _spy_named)
        monkeypatch.setattr(win32security, "SetSecurityInfo", _spy_handle)
    else:
        orig_chmod = os.chmod
        orig_fchmod = os.fchmod

        def _spy_chmod(p: Any, mode: int, *args: Any, **kwargs: Any) -> Any:
            acl_write_by_path.append(os.fspath(p))
            return orig_chmod(p, mode, *args, **kwargs)

        def _spy_fchmod(fd: int, mode: int) -> Any:
            acl_write_by_handle.append(fd)
            return orig_fchmod(fd, mode)

        monkeypatch.setattr(os, "chmod", _spy_chmod)
        monkeypatch.setattr(os, "fchmod", _spy_fchmod)

    jid = f"jr26-1-{case}"
    troot = e2e.checkout.parent / f"r26_1_root_{case}"
    troot.mkdir(parents=True, exist_ok=True)
    real_secure_dir(troot)
    tag = hashlib.sha256(OWNER.encode("utf-8")).hexdigest()[:12]
    cross_parent = troot.parent
    cross_base = cross_parent / f".ensemble-brain-apply-{tag}"
    same_base = e2e.root / "apply_staging"

    if case in (
        "app_select_staging_same_vol_base_volume_swap_before_pin",
        "adapter_select_apply_staging_same_vol_base_volume_mismatch",
    ):
        target_dir = same_base
        shutil.rmtree(same_base, ignore_errors=True)
        cross_vol = False
    elif case in (
        "app_select_staging_cross_vol_journal_volume_swap_before_pin",
        "adapter_select_apply_staging_cross_vol_journal_volume_mismatch",
    ):
        target_dir = cross_base / jid
        shutil.rmtree(cross_base, ignore_errors=True)
        cross_vol = True
    else:
        nested_parent = troot / "r26_p1"
        target_dir = nested_parent / "r26_p2"
        cross_vol = False

    def _same_volume_stub(first: Path, second: Path) -> bool:
        if cross_vol and (
            (first.resolve() == troot.resolve() and second.resolve() == e2e.root.resolve())
            or (first.resolve() == e2e.root.resolve() and second.resolve() == troot.resolve())
        ):
            return False
        if second.resolve() == target_dir.resolve() or first.resolve() == target_dir.resolve():
            return True
        return real_same_vol(first, second)

    def _stat_with_swap(p: Path) -> PhysicalObjectId | None:
        ident = real_stat(p)
        if ident is not None and p.resolve() == target_dir.resolve():
            return PhysicalObjectId(
                volume_id="foreign-vol-after-check",
                object_id=ident.object_id,
                is_link=ident.is_link,
                is_dir=ident.is_dir,
            )
        return ident

    monkeypatch.setattr(e2e.os_.physical, "same_volume", _same_volume_stub)
    monkeypatch.setattr(e2e.os_.physical, "stat_physical_identity", _stat_with_swap)

    real_mkdir = Path.mkdir

    def _clear_on_target_mkdir(self_p: Path, *args: Any, **kwargs: Any) -> Any:
        if self_p.resolve() == target_dir.resolve():
            acl_write_by_path.clear()
            acl_write_by_handle.clear()
        return real_mkdir(self_p, *args, **kwargs)

    orig_ensure_dir = getattr(e2e.os_.physical, "ensure_dir_on_volume", None)
    if orig_ensure_dir is not None:

        def _clear_on_ensure_dir(path: Path, **kwargs: Any) -> Any:
            if path.resolve() == target_dir.resolve():
                acl_write_by_path.clear()
                acl_write_by_handle.clear()
            return orig_ensure_dir(path, **kwargs)

        monkeypatch.setattr(e2e.os_.physical, "ensure_dir_on_volume", _clear_on_ensure_dir)

    monkeypatch.setattr(Path, "mkdir", _clear_on_target_mkdir)
    acl_write_by_path.clear()
    acl_write_by_handle.clear()

    with pytest.raises(BrainError) as exc_vol:
        if case.startswith("app_ensure_parent_dirs"):
            ensure_parent_dirs(target_dir, troot, e2e.os_)
        elif case.startswith("app_"):
            select_staging_dir(troot, e2e.root, jid, OWNER, e2e.os_)
        else:
            select_apply_staging_dir(troot, e2e.root, jid, OWNER, e2e.os_)

    monkeypatch.undo()
    assert exc_vol.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
    assert not acl_write_by_path, f"mismatched volume dir must receive 0 path ACL writes: {acl_write_by_path}"
    assert not acl_write_by_handle, f"mismatched volume dir must receive 0 handle ACL writes: {acl_write_by_handle}"


@pytest.mark.parametrize(
    "case",
    [
        "forward_apply_occupied_target_stat_io_then_retry_keeps_backup_path",
        "forward_apply_gate_blocked_stat_io_then_retry_keeps_backup_path",
        "applied_rollback_occupied_target_stat_io_then_retry_keeps_backup_path",
        "applied_rollback_gate_blocked_stat_io_then_retry_keeps_backup_path",
        "interrupted_rollback_occupied_target_stat_io_then_retry_keeps_backup",
        "interrupted_rollback_gate_blocked_stat_io_then_retry_keeps_backup",
        "control_successful_revert_clears_backup_path_and_blocks_publish",
    ],
)
def test_r26_02_verified_move_to_backup_compensating_revert_stat_io_preserves_backup_path(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R22-04 (R26): Stat IO_ERROR after blocked/occupied revert must keep backup_path & retryable grant."""
    assert e2e.os_.physical is not None
    real_publish = e2e.os_.publisher.publish
    real_stat = e2e.os_.physical.stat_physical_identity
    real_secure = e2e.os_.permissions.secure_file

    sub_dir = e2e.checkout / f"r26_2_sub_{case}"
    sub_dir.mkdir(parents=True, exist_ok=True)
    e2e.os_.permissions.secure_directory(sub_dir)
    rel = f"r26_2_sub_{case}/target.txt"
    fp = e2e.checkout / rel
    fp.write_bytes(b"U0 r26_2\n")
    store_id = e2e.rt.store.store_id

    class _PreMoveStop(BaseException):
        pass

    prop = e2e.svc.create_proposal(
        owner_id=OWNER, kind="bootstrap", reason=f"r26_02_{case}",
        resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, rel, b"U1 r26_2\n", ManagedFormat.RAW, "r1"),),
    )
    msg = _sign_proposal_msg(
        e2e.rt, store_id, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
    )

    orig_bak_path: str | None = None
    if case.startswith(("forward_apply_", "control_")):
        def _stop_fwd(src: Path, dst: Path) -> None:
            if src == fp and dst.name.startswith("bak-"):
                raise _PreMoveStop("stop before bak- move")
            real_publish(src, dst)

        monkeypatch.setattr(e2e.os_.publisher, "publish", _stop_fwd)
        with pytest.raises(_PreMoveStop):
            e2e.svc.apply_proposal(
                prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
            )
        monkeypatch.undo()
        target_bak_prefix = "bak-"
        expected_mid_status = ProposalStatus.APPLYING
    elif case.startswith("interrupted_rollback_"):
        orig_update_j = e2e.proposals.update_journal

        def _stop_after_rep_pub(j: ApplyJournal) -> ApplyJournal:
            saved = orig_update_j(j)
            if (
                saved.direction is JournalDirection.APPLY
                and saved.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
            ):
                raise _PreMoveStop("stop after REPLACEMENT_PUBLISHED")
            return saved

        monkeypatch.setattr(e2e.proposals, "update_journal", _stop_after_rep_pub)
        with pytest.raises(_PreMoveStop):
            e2e.svc.apply_proposal(
                prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
            )
        monkeypatch.undo()
        jid_pre = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
        orig_bak_path = e2e.svc.get_journal(jid_pre).files[0].backup_path
        assert orig_bak_path is not None

        def _stop_before_rb_hold(src: Path, dst: Path) -> None:
            if src == fp and dst.name.startswith("rb-hold-"):
                raise _PreMoveStop("stop before rb-hold- move")
            real_publish(src, dst)

        monkeypatch.setattr(e2e.os_.publisher, "publish", _stop_before_rb_hold)
        with pytest.raises(_PreMoveStop):
            e2e.svc.rollback_interrupted_journal(jid_pre)
        monkeypatch.undo()
        target_bak_prefix = "rb-hold-"
        expected_mid_status = ProposalStatus.ROLLING_BACK
    else:
        e2e.svc.apply_proposal(
            prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
        plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
        rb_msg = _sign_proposal_msg(
            e2e.rt, store_id, e2e.svc.get_proposal(prop.proposal_id),
            action=ApprovalAction.ROLLBACK, recovery_scope=RecoveryScope.ROLLBACK,
            target_files=plan.target_files, resource_digests=plan.resource_digests,
        )

        def _stop_rb(src: Path, dst: Path) -> None:
            if src == fp and dst.name.startswith("rb-bak-"):
                raise _PreMoveStop("stop before rb-bak- move")
            real_publish(src, dst)

        monkeypatch.setattr(e2e.os_.publisher, "publish", _stop_rb)
        with pytest.raises(_PreMoveStop):
            e2e.svc.rollback_applied_proposal(
                prop.proposal_id, approval=rb_msg, signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY, plan=plan,
            )
        monkeypatch.undo()
        target_bak_prefix = "rb-bak-"
        expected_mid_status = ProposalStatus.ROLLING_BACK

    jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
    assert jid
    j_before = e2e.proposals.get_journal(jid)
    moved_bak: list[Path] = []
    aside_parent = e2e.checkout / f"r26_2_aside_{case}"
    fault_revert_stat = [False]
    revert_stat_fired = [0]
    first_digest_check_seen = [False]
    is_occupied = "_occupied_target_" in case
    is_gate_blocked = "_gate_blocked_" in case

    def _publish_tamper_and_block(src: Path, dst: Path) -> None:
        real_publish(src, dst)
        if src == fp and dst.name.startswith(target_bak_prefix):
            moved_bak.append(dst)
            dst.chmod(0o600)
            dst.write_bytes(b"tampered moved backup r26\n")
            if sys.platform == "win32":
                real_secure(dst)
            if is_occupied:
                fp.write_bytes(b"occupant\n")
            elif is_gate_blocked:
                sub_dir.rename(aside_parent)
                sub_dir.mkdir(parents=True, exist_ok=True)
                e2e.os_.permissions.secure_directory(sub_dir)
            if is_occupied or is_gate_blocked:
                fault_revert_stat[0] = True

    def _stat_revert_io_fault(p: Path) -> Any:
        if fault_revert_stat[0] and moved_bak and Path(p) == moved_bak[0]:
            if not first_digest_check_seen[0]:
                first_digest_check_seen[0] = True
                return real_stat(p)
            fault_revert_stat[0] = False
            revert_stat_fired[0] += 1
            raise BrainError(ErrorCode.IO_ERROR, f"transient revert stat io_error on {p}")
        return real_stat(p)

    monkeypatch.setattr(e2e.os_.publisher, "publish", _publish_tamper_and_block)
    monkeypatch.setattr(e2e.os_.physical, "stat_physical_identity", _stat_revert_io_fault)

    if case == "control_successful_revert_clears_backup_path_and_blocks_publish":
        rep_ctrl = reconcile_and_classify_journals(
            e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        monkeypatch.undo()
        assert rep_ctrl.recovery_required_journals == 1 and rep_ctrl.touched_journal_ids == (jid,)
        j_ctrl = e2e.svc.get_journal(jid)
        assert j_ctrl.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_ctrl.files[0].phase is FileJournalPhase.CONFLICT
        assert j_ctrl.files[0].backup_path is None
        assert fp.exists() and fp.read_bytes() == b"tampered moved backup r26\n"
        assert moved_bak and not moved_bak[0].exists()
        return

    if case.startswith("interrupted_rollback_"):
        with pytest.raises(BrainError) as io_exc1:
            e2e.svc.rollback_interrupted_journal(jid)
        monkeypatch.undo()
        assert io_exc1.value.code is ErrorCode.IO_ERROR
        assert revert_stat_fired[0] == 1
        j_mid = e2e.svc.get_journal(jid)
        assert j_mid.status is expected_mid_status
        assert e2e.authority.recovery_grant(j_before.grant_id).state == "active"
        assert j_mid.files[0].backup_path == orig_bak_path
        assert moved_bak and moved_bak[0].exists()

        with pytest.raises(BrainError):
            e2e.svc.rollback_interrupted_journal(jid)
        j_fin = e2e.svc.get_journal(jid)
        assert j_fin.status is ProposalStatus.RECOVERY_REQUIRED
        assert j_fin.files[0].phase is FileJournalPhase.CONFLICT
        assert j_fin.files[0].backup_path == orig_bak_path
        assert e2e.authority.recovery_grant(j_before.grant_id).state != "active"
        if is_occupied:
            assert fp.read_bytes() == b"occupant\n"
        else:
            assert not fp.exists()
        return

    rep1 = reconcile_and_classify_journals(
        e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
        config_merger=SharedConfigMergerAdapter(),
    )
    monkeypatch.undo()

    assert revert_stat_fired[0] == 1
    assert rep1.recovery_required_journals == 0 and rep1.touched_journal_ids == ()
    j_mid = e2e.svc.get_journal(jid)
    assert j_mid.status is expected_mid_status
    assert e2e.authority.recovery_grant(j_before.grant_id).state == "active"
    assert moved_bak and moved_bak[0].exists()

    rep2 = reconcile_and_classify_journals(
        e2e.proposals, e2e.authority, e2e.os_, data_root=e2e.root, home_dir=e2e.home,
        config_merger=SharedConfigMergerAdapter(),
    )
    assert rep2.recovery_required_journals == 1 and rep2.touched_journal_ids == (jid,)
    j_fin = e2e.svc.get_journal(jid)
    assert j_fin.status is ProposalStatus.RECOVERY_REQUIRED
    assert j_fin.files[0].phase is FileJournalPhase.CONFLICT
    assert j_fin.files[0].backup_path == str(moved_bak[0])
    assert moved_bak[0].exists()
    assert e2e.authority.recovery_grant(j_before.grant_id).state != "active"
    if is_occupied:
        assert fp.read_bytes() == b"occupant\n"
    else:
        assert not fp.exists()


@pytest.mark.parametrize(
    "case",
    [
        "app_select_staging_both_shift_before_base_missing",
        "adapter_select_apply_staging_both_shift_before_base_missing",
        "app_select_staging_both_shift_across_mkdir",
        "adapter_select_apply_staging_both_shift_across_mkdir",
        "app_select_staging_both_shift_between_base_and_journal",
        "adapter_select_apply_staging_both_shift_between_base_and_journal",
        "app_select_staging_both_shift_before_existing_journal",
        "adapter_select_apply_staging_both_shift_before_existing_journal",
        "app_ensure_parent_dirs_both_shift_between_parent_levels",
    ],
)
def test_r27_01_simultaneous_anchor_and_candidate_volume_shift_writes_zero_acls(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R26-01 (R28): Simultaneous volume shift of anchor and candidate must abort before mkdir and before ACL writes."""
    import hashlib

    from superbrain.adapters.os.physical_fs import select_apply_staging_dir
    from superbrain.application._review_apply_ops import ensure_parent_dirs, select_staging_dir
    from superbrain.ports.os import PhysicalObjectId

    assert e2e.os_.physical is not None
    real_stat = e2e.os_.physical.stat_physical_identity
    real_same_vol = e2e.os_.physical.same_volume
    real_secure_dir = e2e.os_.permissions.secure_directory
    real_obj_problems = e2e.os_.permissions.object_problems

    acl_write_by_path: list[Any] = []
    acl_write_by_handle: list[Any] = []
    mkdir_after_shift: list[Path] = []

    if sys.platform == "win32":
        import win32security

        orig_set_named = win32security.SetNamedSecurityInfo
        orig_set_by_handle = win32security.SetSecurityInfo

        def _spy_named(*args: Any, **kwargs: Any) -> Any:
            acl_write_by_path.append(args[0])
            return orig_set_named(*args, **kwargs)

        def _spy_handle(*args: Any, **kwargs: Any) -> Any:
            acl_write_by_handle.append(args[0])
            return orig_set_by_handle(*args, **kwargs)

        monkeypatch.setattr(win32security, "SetNamedSecurityInfo", _spy_named)
        monkeypatch.setattr(win32security, "SetSecurityInfo", _spy_handle)
    else:
        orig_chmod = os.chmod
        orig_fchmod = os.fchmod

        def _spy_chmod(p: Any, mode: int, *args: Any, **kwargs: Any) -> Any:
            acl_write_by_path.append(os.fspath(p))
            return orig_chmod(p, mode, *args, **kwargs)

        def _spy_fchmod(fd: int, mode: int) -> Any:
            acl_write_by_handle.append(fd)
            return orig_fchmod(fd, mode)

        monkeypatch.setattr(os, "chmod", _spy_chmod)
        monkeypatch.setattr(os, "fchmod", _spy_fchmod)

    jid = f"jr27-1-{case}"
    troot = e2e.checkout.parent / f"r27_1_root_{case}"
    troot.mkdir(parents=True, exist_ok=True)
    real_secure_dir(troot)
    tag = hashlib.sha256(OWNER.encode("utf-8")).hexdigest()[:12]
    cross_base = troot.parent / f".ensemble-brain-apply-{tag}"
    same_base = e2e.root / "apply_staging"

    shift_on_mkdir_dir: Path | None = None
    shift_after_obj_problems_dir: Path | None = None
    shift_after_initial_same_vol = False
    expect_missing_target = True
    is_across_mkdir = case.endswith("_across_mkdir")

    if case in (
        "app_select_staging_both_shift_before_base_missing",
        "adapter_select_apply_staging_both_shift_before_base_missing",
    ):
        target_dir = same_base
        shutil.rmtree(same_base, ignore_errors=True)
        cross_vol = False
        shift_after_initial_same_vol = True
    elif is_across_mkdir:
        target_dir = same_base
        shutil.rmtree(same_base, ignore_errors=True)
        cross_vol = False
        shift_on_mkdir_dir = same_base
        expect_missing_target = False
    elif case in (
        "app_select_staging_both_shift_between_base_and_journal",
        "adapter_select_apply_staging_both_shift_between_base_and_journal",
    ):
        target_dir = cross_base / jid
        shutil.rmtree(cross_base, ignore_errors=True)
        cross_vol = True
        shift_after_obj_problems_dir = cross_base
    elif case in (
        "app_select_staging_both_shift_before_existing_journal",
        "adapter_select_apply_staging_both_shift_before_existing_journal",
    ):
        target_dir = cross_base / jid
        shutil.rmtree(cross_base, ignore_errors=True)
        cross_base.mkdir(mode=0o700, exist_ok=True)
        real_secure_dir(cross_base)
        target_dir.mkdir(mode=0o700, exist_ok=True)
        real_secure_dir(target_dir)
        cross_vol = True
        shift_after_obj_problems_dir = cross_base
        expect_missing_target = False
    else:
        target_dir = troot / "r27_p1" / "r27_p2"
        shutil.rmtree(troot / "r27_p1", ignore_errors=True)
        cross_vol = False
        shift_after_obj_problems_dir = troot / "r27_p1"

    shifted = [False]
    real_mkdir = Path.mkdir
    orig_ensure_dir = getattr(e2e.os_.physical, "ensure_dir_on_volume", None)

    def _shift_on_target_mkdir(self_p: Path, *args: Any, **kwargs: Any) -> Any:
        if shifted[0]:
            mkdir_after_shift.append(self_p)
        out = real_mkdir(self_p, *args, **kwargs)
        if shift_on_mkdir_dir is not None and not shifted[0] and self_p.resolve() == shift_on_mkdir_dir.resolve():
            shifted[0] = True
            acl_write_by_path.clear()
            acl_write_by_handle.clear()
        return out

    def _shift_on_ensure_dir(path: Path, **kwargs: Any) -> Any:
        assert orig_ensure_dir is not None
        if shifted[0]:
            mkdir_after_shift.append(path)
        out = orig_ensure_dir(path, **kwargs)
        if shift_on_mkdir_dir is not None and not shifted[0] and path.resolve() == shift_on_mkdir_dir.resolve():
            shifted[0] = True
            acl_write_by_path.clear()
            acl_write_by_handle.clear()
        return out

    if orig_ensure_dir is not None:
        monkeypatch.setattr(e2e.os_.physical, "ensure_dir_on_volume", _shift_on_ensure_dir)

    def _shift_after_first_dir(p: Path) -> Any:
        out = real_obj_problems(p)
        if (
            shift_after_obj_problems_dir is not None
            and not shifted[0]
            and p.resolve() == shift_after_obj_problems_dir.resolve()
        ):
            shifted[0] = True
            acl_write_by_path.clear()
            acl_write_by_handle.clear()
        return out

    def _same_vol_shifted(first: Path, second: Path) -> bool:
        if (
            not shifted[0]
            and cross_vol
            and (
                (first.resolve() == troot.resolve() and second.resolve() == e2e.root.resolve())
                or (first.resolve() == e2e.root.resolve() and second.resolve() == troot.resolve())
            )
        ):
            return False
        if shifted[0]:
            return True
        res = real_same_vol(first, second)
        if (
            shift_after_initial_same_vol
            and not shifted[0]
            and (
                (first.resolve() == troot.resolve() and second.resolve() == e2e.root.resolve())
                or (first.resolve() == e2e.root.resolve() and second.resolve() == troot.resolve())
            )
        ):
            shifted[0] = True
            acl_write_by_path.clear()
            acl_write_by_handle.clear()
        return res

    def _stat_shifted(p: Path) -> PhysicalObjectId | None:
        ident = real_stat(p)
        if ident is not None and shifted[0]:
            return PhysicalObjectId(
                volume_id="vol-B-shifted",
                object_id=ident.object_id,
                is_link=ident.is_link,
                is_dir=ident.is_dir,
            )
        return ident

    monkeypatch.setattr(Path, "mkdir", _shift_on_target_mkdir)
    monkeypatch.setattr(e2e.os_.permissions, "object_problems", _shift_after_first_dir)
    monkeypatch.setattr(e2e.os_.physical, "same_volume", _same_vol_shifted)
    monkeypatch.setattr(e2e.os_.physical, "stat_physical_identity", _stat_shifted)
    acl_write_by_path.clear()
    acl_write_by_handle.clear()

    with pytest.raises(BrainError) as exc_shift:
        if case == "app_ensure_parent_dirs_both_shift_between_parent_levels":
            ensure_parent_dirs(target_dir, troot, e2e.os_)
        elif case.startswith("app_"):
            select_staging_dir(troot, e2e.root, jid, OWNER, e2e.os_)
        else:
            select_apply_staging_dir(troot, e2e.root, jid, OWNER, e2e.os_)

    monkeypatch.undo()
    assert shifted[0]
    if not is_across_mkdir:
        assert not mkdir_after_shift, f"shifted volume dir must not invoke mkdir: {mkdir_after_shift}"
    if expect_missing_target:
        assert not target_dir.exists(), f"missing candidate dir must not be created on shifted volume: {target_dir}"
    assert exc_shift.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
    assert not acl_write_by_path, f"shifted volume dir must receive 0 path ACL writes: {acl_write_by_path}"
    assert not acl_write_by_handle, f"shifted volume dir must receive 0 handle ACL writes: {acl_write_by_handle}"


def test_r27_02_posix_handle_token_format_matches_physical_id_token(tmp_path: Path) -> None:
    """R26-03 (R27): POSIX fchmod handle token formatting must match PhysicalObjectId.token()."""
    from superbrain.ports.os import PhysicalObjectId

    probe_dir = tmp_path / "posix_token_probe"
    probe_dir.mkdir()
    st = probe_dir.stat()
    formatted = f"dev:{st.st_dev}:ino:{st.st_ino}"
    expected = PhysicalObjectId(
        volume_id=f"dev:{st.st_dev}",
        object_id=f"ino:{st.st_ino}",
        is_link=False,
        is_dir=True,
    ).token()
    assert formatted == expected


@pytest.mark.parametrize(
    "case",
    [
        "app_select_staging_parent_swap_after_handle_open_creates_only_in_pinned_parent",
        "adapter_select_apply_staging_parent_swap_after_handle_open_creates_only_in_pinned_parent",
        "app_ensure_parent_dirs_parent_swap_after_handle_open_creates_only_in_pinned_parent",
        "unpinned_physical_creator_fails_closed_capability_unavailable",
    ],
)
def test_r29_01_pinned_mkdir_binds_to_verified_parent_handle_and_rejects_unpinned_creator(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R29-01: Directory creation binds to verified parent handle (no decoy write) and rejects unpinned creators."""
    import hashlib

    from superbrain.adapters.os import physical_fs
    from superbrain.adapters.os.physical_fs import select_apply_staging_dir
    from superbrain.application._review_apply_ops import ensure_parent_dirs, select_staging_dir
    from superbrain.ports.os import OsAdapters, PhysicalObjectId

    assert e2e.os_.physical is not None
    real_phys = e2e.os_.physical
    real_secure_dir = e2e.os_.permissions.secure_directory

    if case == "unpinned_physical_creator_fails_closed_capability_unavailable":

        class _UnpinnedPhys:
            def stat_physical_identity(self, path: Path) -> PhysicalObjectId | None:
                return real_phys.stat_physical_identity(path)

            def same_volume(self, first: Path, second: Path) -> bool:
                return real_phys.same_volume(first, second)

        unpinned_os = OsAdapters(
            paths=e2e.os_.paths,
            permissions=e2e.os_.permissions,
            publisher=e2e.os_.publisher,
            locks=e2e.os_.locks,
            clock=e2e.os_.clock,
            traits=e2e.os_.traits,
            monotonic=e2e.os_.monotonic,
            physical=_UnpinnedPhys(),
        )
        troot = e2e.checkout.parent / "r29_unpinned_root"
        troot.mkdir(parents=True, exist_ok=True)
        real_secure_dir(troot)
        app_base = e2e.root / "apply_staging"
        shutil.rmtree(app_base, ignore_errors=True)
        mkdir_calls: list[Path] = []
        orig_mkdir = Path.mkdir

        def _spy_mkdir(self_p: Path, *args: Any, **kwargs: Any) -> Any:
            mkdir_calls.append(self_p)
            return orig_mkdir(self_p, *args, **kwargs)

        monkeypatch.setattr(Path, "mkdir", _spy_mkdir)
        with pytest.raises(BrainError) as exc1:
            select_staging_dir(troot, e2e.root, "jr29-unpinned-app", OWNER, unpinned_os)
        assert exc1.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        assert not app_base.exists()

        nested = troot / "r29_u_p1" / "r29_u_p2"
        shutil.rmtree(troot / "r29_u_p1", ignore_errors=True)
        with pytest.raises(BrainError) as exc2:
            ensure_parent_dirs(nested, troot, unpinned_os)
        assert exc2.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        assert not (troot / "r29_u_p1").exists()

        with pytest.raises(BrainError) as exc3:
            select_apply_staging_dir(troot, e2e.root, "jr29-unpinned-adapter", OWNER, unpinned_os)
        assert exc3.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        assert not app_base.exists()
        assert not mkdir_calls
        return

    acl_write_by_path: list[Any] = []
    acl_write_by_handle: list[Any] = []
    if sys.platform == "win32":
        import win32security

        orig_set_named = win32security.SetNamedSecurityInfo
        orig_set_by_handle = win32security.SetSecurityInfo

        def _spy_named_r29(*a: Any, **kw: Any) -> Any:
            acl_write_by_path.append(a[0])
            return orig_set_named(*a, **kw)

        def _spy_handle_r29(*a: Any, **kw: Any) -> Any:
            acl_write_by_handle.append(a[0])
            return orig_set_by_handle(*a, **kw)

        monkeypatch.setattr(win32security, "SetNamedSecurityInfo", _spy_named_r29)
        monkeypatch.setattr(win32security, "SetSecurityInfo", _spy_handle_r29)
    else:
        orig_chmod = os.chmod
        orig_fchmod = os.fchmod

        def _spy_chmod_r29(p: Any, m: int, *a: Any, **kw: Any) -> Any:
            acl_write_by_path.append(os.fspath(p))
            return orig_chmod(p, m, *a, **kw)

        def _spy_fchmod_r29(fd: int, m: int) -> Any:
            acl_write_by_handle.append(fd)
            return orig_fchmod(fd, m)

        monkeypatch.setattr(os, "chmod", _spy_chmod_r29)
        monkeypatch.setattr(os, "fchmod", _spy_fchmod_r29)

    jid = f"jr29-1-{case}"
    tag = hashlib.sha256(OWNER.encode("utf-8")).hexdigest()[:12]
    base_dir_name = f".ensemble-brain-apply-{tag}"
    pa = e2e.checkout.parent / f"r29_pa_{case}"
    pb = e2e.checkout.parent / f"r29_pb_{case}"
    pa_moved = e2e.checkout.parent / f"r29_pa_moved_{case}"
    for d in (pa, pb, pa_moved):
        shutil.rmtree(d, ignore_errors=True)

    if case == "app_ensure_parent_dirs_parent_swap_after_handle_open_creates_only_in_pinned_parent":
        troot = e2e.checkout.parent / f"r29_troot_{case}"
        shutil.rmtree(troot, ignore_errors=True)
        troot.mkdir(parents=True, exist_ok=True)
        real_secure_dir(troot)
        pb.mkdir(parents=True, exist_ok=True)
        real_secure_dir(pb)
        target_parent = troot / "r29_p1"
        target_child = target_parent / "r29_p2"
        child_name = "r29_p2"
        decoy_parent = pb
        moved_parent = pa_moved
    else:
        pa.mkdir(parents=True, exist_ok=True)
        pb.mkdir(parents=True, exist_ok=True)
        real_secure_dir(pa)
        real_secure_dir(pb)
        troot = pa / "checkout"
        troot.mkdir(parents=True, exist_ok=True)
        real_secure_dir(troot)
        target_parent = pa
        target_child = pa / base_dir_name
        child_name = base_dir_name
        decoy_parent = pb
        moved_parent = pa_moved

    inside_ensure = [False]
    swapped = [False]
    orig_ensure_dir = getattr(real_phys, "ensure_dir_on_volume", None)

    def _trigger_swap() -> None:
        if swapped[0]:
            return
        swapped[0] = True
        acl_write_by_path.clear()
        acl_write_by_handle.clear()
        target_parent.rename(moved_parent)
        decoy_parent.rename(target_parent)

    if orig_ensure_dir is not None:

        def _wrap_ensure(path: Path, **kwargs: Any) -> PhysicalObjectId:
            if path == target_child:
                inside_ensure[0] = True
            try:
                return cast(PhysicalObjectId, orig_ensure_dir(path, **kwargs))
            finally:
                inside_ensure[0] = False

        monkeypatch.setattr(real_phys, "ensure_dir_on_volume", _wrap_ensure)

    if sys.platform == "win32":
        orig_win_id = physical_fs.win_physical_id_from_handle

        def _spy_win_id(handle: int, p: Path) -> PhysicalObjectId:
            ident = orig_win_id(handle, p)
            if inside_ensure[0] and not swapped[0] and p == target_parent:
                _trigger_swap()
            return ident

        monkeypatch.setattr(physical_fs, "win_physical_id_from_handle", _spy_win_id)
    else:
        orig_fstat = os.fstat

        def _spy_fstat(fd: int) -> os.stat_result:
            st = orig_fstat(fd)
            if inside_ensure[0] and not swapped[0] and target_parent.exists():
                pst = target_parent.stat()
                if (st.st_dev, st.st_ino) == (pst.st_dev, pst.st_ino):
                    _trigger_swap()
            return st

        monkeypatch.setattr(os, "fstat", _spy_fstat)

    real_same_vol = real_phys.same_volume

    def _cross_same_vol(a: Path, b: Path) -> bool:
        if (a == troot and b == e2e.root) or (a == e2e.root and b == troot):
            return False
        return real_same_vol(a, b)

    monkeypatch.setattr(real_phys, "same_volume", _cross_same_vol)

    with pytest.raises(BrainError) as exc_swap:
        if case == "app_ensure_parent_dirs_parent_swap_after_handle_open_creates_only_in_pinned_parent":
            ensure_parent_dirs(target_child, troot, e2e.os_)
        elif case.startswith("app_"):
            select_staging_dir(troot, e2e.root, jid, OWNER, e2e.os_)
        else:
            select_apply_staging_dir(troot, e2e.root, jid, OWNER, e2e.os_)

    monkeypatch.undo()
    assert swapped[0], "parent swap hook inside ensure_dir_on_volume must trigger"
    assert exc_swap.value.code is ErrorCode.UNSAFE_PATH
    assert not (target_parent / child_name).exists(), "decoy parent at path must not receive newly created dir"
    assert (moved_parent / child_name).is_dir(), (
        "new dir must be created strictly inside original verified parent handle"
    )
    assert not acl_write_by_path, f"decoy/post-swap dir must receive 0 path ACL writes: {acl_write_by_path}"
    assert not acl_write_by_handle, f"decoy/post-swap dir must receive 0 handle ACL writes: {acl_write_by_handle}"


def _install_acl_write_spies_r30(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[Any], list[Any]]:
    acl_write_by_path: list[Any] = []
    acl_write_by_handle: list[Any] = []
    if sys.platform == "win32":
        import win32security

        orig_set_named = win32security.SetNamedSecurityInfo
        orig_set_by_handle = win32security.SetSecurityInfo

        def _spy_named(*a: Any, **kw: Any) -> Any:
            acl_write_by_path.append(a[0])
            return orig_set_named(*a, **kw)

        def _spy_handle(*a: Any, **kw: Any) -> Any:
            acl_write_by_handle.append(a[0])
            return orig_set_by_handle(*a, **kw)

        monkeypatch.setattr(win32security, "SetNamedSecurityInfo", _spy_named)
        monkeypatch.setattr(win32security, "SetSecurityInfo", _spy_handle)
    else:
        orig_chmod = os.chmod
        orig_fchmod = os.fchmod

        def _spy_chmod(p: Any, m: int, *a: Any, **kw: Any) -> Any:
            acl_write_by_path.append(os.fspath(p))
            return orig_chmod(p, m, *a, **kw)

        def _spy_fchmod(fd: int, m: int) -> Any:
            acl_write_by_handle.append(fd)
            return orig_fchmod(fd, m)

        monkeypatch.setattr(os, "chmod", _spy_chmod)
        monkeypatch.setattr(os, "fchmod", _spy_fchmod)
    return acl_write_by_path, acl_write_by_handle


@pytest.mark.parametrize(
    "case",
    [
        "same_vol_base_parent_vanished_at_pin_reappears_before_open",
        "cross_vol_base_parent_vanished_at_pin_reappears_before_open",
        "ensure_parent_dirs_first_ancestor_vanished_at_pin_reappears_before_open",
        "direct_ensure_dir_on_volume_rejects_none_parent_pin_and_pre_open_swap",
        "positive_valid_non_none_parent_pin_creates_and_hardens",
    ],
)
def test_r30_01_parent_pin_required_before_open_blocks_vanished_reappeared_and_none_pin(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R30 (R29-01): Every caller must capture a non-None parent pin and reject None/swapped parents before open."""
    import hashlib

    from superbrain.adapters.os.physical_fs import OsPhysicalFs, select_apply_staging_dir
    from superbrain.application._review_apply_ops import ensure_parent_dirs, select_staging_dir
    from superbrain.ports.os import PhysicalObjectId, PinnedDirectoryCreator

    real_phys = e2e.os_.physical
    assert real_phys is not None
    assert isinstance(real_phys, PinnedDirectoryCreator)
    real_stat = real_phys.stat_physical_identity
    real_same_vol = real_phys.same_volume
    real_secure_dir = e2e.os_.permissions.secure_directory
    tag = hashlib.sha256(OWNER.encode("utf-8")).hexdigest()[:12]
    base_dir_name = f".ensemble-brain-apply-{tag}"

    def _run_same_vol(use_adapter: bool) -> None:
        same_base = e2e.root / "apply_staging"
        shutil.rmtree(same_base, ignore_errors=True)
        acl_by_path, acl_by_handle = _install_acl_write_spies_r30(monkeypatch)
        armed = [False]
        fired = [False]
        orig_obj_problems = e2e.os_.permissions.object_problems

        def _arm_after_data_root_check(p: Path) -> Any:
            res = orig_obj_problems(p)
            if p == e2e.root and not fired[0]:
                armed[0] = True
            return res

        def _vanish_pin_stat(p: Path) -> PhysicalObjectId | None:
            if armed[0] and not fired[0] and p == e2e.root:
                armed[0] = False
                fired[0] = True
                return None
            return real_stat(p)

        monkeypatch.setattr(e2e.os_.permissions, "object_problems", _arm_after_data_root_check)
        monkeypatch.setattr(real_phys, "stat_physical_identity", _vanish_pin_stat)
        with pytest.raises(BrainError) as exc_same:
            if use_adapter:
                select_apply_staging_dir(e2e.checkout, e2e.root, "jr30-same-adp", OWNER, e2e.os_)
            else:
                select_staging_dir(e2e.checkout, e2e.root, "jr30-same-app", OWNER, e2e.os_)
        monkeypatch.undo()
        assert fired[0], f"vanished pin probe must fire (adapter={use_adapter})"
        assert exc_same.value.code is ErrorCode.UNSAFE_PATH
        assert not same_base.exists(), "base dir must not be created when parent pin was None"
        assert not acl_by_path and not acl_by_handle

    def _run_cross_vol(use_adapter: bool) -> None:
        pa = e2e.checkout.parent / f"r30_cross_pa_{int(use_adapter)}"
        shutil.rmtree(pa, ignore_errors=True)
        pa.mkdir(parents=True, exist_ok=True)
        real_secure_dir(pa)
        troot = pa / "checkout"
        troot.mkdir(parents=True, exist_ok=True)
        real_secure_dir(troot)
        cross_base = pa / base_dir_name
        acl_by_path, acl_by_handle = _install_acl_write_spies_r30(monkeypatch)
        armed = [False]
        fired = [False]

        def _cross_same_vol(a: Path, b: Path) -> bool:
            is_target = (a == troot and b == e2e.root) or (a == e2e.root and b == troot)
            res = False if is_target else real_same_vol(a, b)
            if not res and not fired[0]:
                armed[0] = True
            return res

        def _vanish_cross_pin(p: Path) -> PhysicalObjectId | None:
            if armed[0] and not fired[0] and p == pa:
                armed[0] = False
                fired[0] = True
                return None
            return real_stat(p)

        monkeypatch.setattr(real_phys, "same_volume", _cross_same_vol)
        monkeypatch.setattr(real_phys, "stat_physical_identity", _vanish_cross_pin)
        with pytest.raises(BrainError) as exc_cross:
            if use_adapter:
                select_apply_staging_dir(troot, e2e.root, f"jr30-x-{int(use_adapter)}", OWNER, e2e.os_)
            else:
                select_staging_dir(troot, e2e.root, f"jr30-x-{int(use_adapter)}", OWNER, e2e.os_)
        monkeypatch.undo()
        assert fired[0], f"cross-vol vanished pin probe must fire (adapter={use_adapter})"
        assert exc_cross.value.code is ErrorCode.UNSAFE_PATH
        assert not cross_base.exists(), "cross-volume base must not be created when parent pin was None"
        assert not acl_by_path and not acl_by_handle

    if case == "same_vol_base_parent_vanished_at_pin_reappears_before_open":
        _run_same_vol(False)
        _run_same_vol(True)
        return

    if case == "cross_vol_base_parent_vanished_at_pin_reappears_before_open":
        _run_cross_vol(False)
        _run_cross_vol(True)
        return

    if case == "ensure_parent_dirs_first_ancestor_vanished_at_pin_reappears_before_open":
        troot = e2e.checkout.parent / "r30_anc_vanished"
        shutil.rmtree(troot, ignore_errors=True)
        troot.mkdir(parents=True, exist_ok=True)
        real_secure_dir(troot)
        nested = troot / "r30_p1" / "r30_p2"
        seen_p1 = [False]
        fired_van = [False]
        acl_by_path, acl_by_handle = _install_acl_write_spies_r30(monkeypatch)

        def _vanish_on_pin_capture(p: Path) -> PhysicalObjectId | None:
            if p == troot / "r30_p1":
                seen_p1[0] = True
            elif p == troot and seen_p1[0] and not fired_van[0]:
                fired_van[0] = True
                return None
            return real_stat(p)

        monkeypatch.setattr(real_phys, "stat_physical_identity", _vanish_on_pin_capture)
        with pytest.raises(BrainError) as exc_van:
            ensure_parent_dirs(nested, troot, e2e.os_)
        monkeypatch.undo()
        assert fired_van[0]
        assert exc_van.value.code is ErrorCode.UNSAFE_PATH
        assert not (troot / "r30_p1").exists()
        assert not acl_by_path and not acl_by_handle

        troot2 = e2e.checkout.parent / "r30_anc_preopen"
        moved_anc = e2e.checkout.parent / "r30_anc_moved"
        decoy_anc = e2e.checkout.parent / "r30_anc_decoy"
        for d in (troot2, moved_anc, decoy_anc):
            shutil.rmtree(d, ignore_errors=True)
        troot2.mkdir(parents=True, exist_ok=True)
        decoy_anc.mkdir(parents=True, exist_ok=True)
        real_secure_dir(troot2)
        real_secure_dir(decoy_anc)
        nested2 = troot2 / "r30_p1" / "r30_p2"
        swapped = [False]
        orig_ensure = real_phys.ensure_dir_on_volume
        acl_by_path, acl_by_handle = _install_acl_write_spies_r30(monkeypatch)

        def _swap_before_open(p: Path, **kwargs: Any) -> PhysicalObjectId:
            if p == troot2 / "r30_p1" and not swapped[0]:
                swapped[0] = True
                troot2.rename(moved_anc)
                decoy_anc.rename(troot2)
            return orig_ensure(p, **kwargs)

        monkeypatch.setattr(real_phys, "ensure_dir_on_volume", _swap_before_open)
        with pytest.raises(BrainError) as exc_pre:
            ensure_parent_dirs(nested2, troot2, e2e.os_)
        monkeypatch.undo()
        assert swapped[0]
        assert exc_pre.value.code is ErrorCode.UNSAFE_PATH
        assert not (troot2 / "r30_p1").exists()
        assert not (moved_anc / "r30_p1").exists()
        assert not acl_by_path and not acl_by_handle
        return

    if case == "direct_ensure_dir_on_volume_rejects_none_parent_pin_and_pre_open_swap":
        phys_direct = OsPhysicalFs()
        parent_a = e2e.checkout.parent / "r30_direct_pa"
        parent_decoy = e2e.checkout.parent / "r30_direct_pb"
        parent_moved = e2e.checkout.parent / "r30_direct_moved"
        for d in (parent_a, parent_decoy, parent_moved):
            shutil.rmtree(d, ignore_errors=True)
        parent_a.mkdir(parents=True, exist_ok=True)
        parent_decoy.mkdir(parents=True, exist_ok=True)
        real_secure_dir(parent_a)
        real_secure_dir(parent_decoy)
        pa_id = phys_direct.stat_physical_identity(parent_a)
        assert pa_id is not None

        none_child = parent_a / "r30_none_pin_child"
        with pytest.raises(BrainError) as exc_none:
            phys_direct.ensure_dir_on_volume(
                none_child, expected_vol=pa_id.volume_id, expected_parent_id=cast(Any, None)
            )
        assert exc_none.value.code is ErrorCode.UNSAFE_PATH
        assert not none_child.exists()

        parent_a.rename(parent_moved)
        parent_decoy.rename(parent_a)
        swap_child = parent_a / "r30_preopen_swap_child"
        with pytest.raises(BrainError) as exc_pre_swap:
            phys_direct.ensure_dir_on_volume(swap_child, expected_vol=pa_id.volume_id, expected_parent_id=pa_id)
        assert exc_pre_swap.value.code is ErrorCode.UNSAFE_PATH
        assert not swap_child.exists()
        assert not (parent_moved / "r30_preopen_swap_child").exists()
        return

    # Positive twin: valid non-None parent pins succeed and harden across all 4 entry points.
    pos_root = e2e.checkout.parent / "r30_pos_root"
    shutil.rmtree(pos_root, ignore_errors=True)
    pos_root.mkdir(parents=True, exist_ok=True)
    real_secure_dir(pos_root)
    pos_nested = pos_root / "lvl1" / "lvl2"
    ensure_parent_dirs(pos_nested, pos_root, e2e.os_)
    assert pos_nested.is_dir()
    assert not e2e.os_.permissions.object_problems(pos_nested)

    st_app = select_staging_dir(e2e.checkout, e2e.root, "jr30-pos-app", OWNER, e2e.os_)
    st_adp = select_apply_staging_dir(e2e.checkout, e2e.root, "jr30-pos-adp", OWNER, e2e.os_)
    assert st_app.is_dir() and st_adp.is_dir()
    assert not e2e.os_.permissions.object_problems(st_app)
    assert not e2e.os_.permissions.object_problems(st_adp)


@pytest.mark.parametrize(
    ("case", "child_name", "truncated_prefix"),
    [
        ("start_non_bmp", "\U0001f680start", "\U0001f680star"),
        ("middle_non_bmp", "A\U0001f680B", "A\U0001f680"),
        ("end_non_bmp", "end\U0001f680", "end"),
    ],
)
def test_r30_02_pinned_mkdir_preserves_non_bmp_unicode_names_without_truncation(
    e2e: E2ECtx,  # noqa: F811
    case: str,
    child_name: str,
    truncated_prefix: str,
) -> None:
    """R30 (Win32 UTF-16LE): Non-BMP names must never be truncated by len(name) * 2."""
    from superbrain.adapters.os.physical_fs import OsPhysicalFs
    from superbrain.application._review_apply_ops import ensure_parent_dirs

    phys_direct = OsPhysicalFs()
    root_dir = e2e.checkout.parent / f"r30_unicode_{case}"
    shutil.rmtree(root_dir, ignore_errors=True)
    root_dir.mkdir(parents=True, exist_ok=True)
    e2e.os_.permissions.secure_directory(root_dir)
    root_id = phys_direct.stat_physical_identity(root_dir)
    assert root_id is not None

    # Pre-create regular sentinel file at the exact prefix produced by len(name)*2 truncation.
    sentinel = root_dir / truncated_prefix
    sentinel.write_bytes(b"keep-sentinel")

    direct_target = root_dir / child_name
    created_id = phys_direct.ensure_dir_on_volume(
        direct_target, expected_vol=root_id.volume_id, expected_parent_id=root_id
    )
    entries = sorted(os.listdir(root_dir))
    expected_direct = sorted([child_name, truncated_prefix])
    assert entries == expected_direct, (
        f"parent listing mismatch for {child_name!r}: got={entries!r} expected={expected_direct!r}"
    )
    assert created_id.is_dir and not created_id.is_link
    assert sentinel.read_bytes() == b"keep-sentinel"
    assert direct_target.is_dir()

    app_nested = root_dir / f"nested_{child_name}" / child_name
    ensure_parent_dirs(app_nested, root_dir, e2e.os_)
    assert app_nested.is_dir()
    assert sorted(os.listdir(app_nested.parent)) == [child_name]
    assert sorted(os.listdir(root_dir)) == sorted([child_name, truncated_prefix, f"nested_{child_name}"])
    assert not e2e.os_.permissions.object_problems(app_nested)


@pytest.mark.parametrize(
    "case",
    [
        "same_vol_swap_between_acl_check_and_pin_app",
        "same_vol_swap_between_acl_check_and_pin_adapter",
        "cross_vol_swap_between_ancestor_check_and_pin_both",
        "ensure_parent_dirs_existing_ancestor_swap_between_discovery_and_pin",
        "ensure_parent_dirs_missing_root_never_queries_or_pins_above_root",
        "positive_unswapped_parents_create_and_harden_across_all_paths",
    ],
)
def test_r31_01_parent_pin_bound_across_trust_checks_and_root_bound(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R31 (R30-1): Parent pin must bind the same physical object validated by ACL/ancestor checks and stop at root."""
    import hashlib

    from superbrain.adapters.os.physical_fs import select_apply_staging_dir
    from superbrain.application._review_apply_ops import ensure_parent_dirs, select_staging_dir
    from superbrain.ports.os import PhysicalObjectId, PinnedDirectoryCreator

    real_phys = e2e.os_.physical
    assert real_phys is not None
    assert isinstance(real_phys, PinnedDirectoryCreator)
    real_stat = real_phys.stat_physical_identity
    real_same_vol = real_phys.same_volume
    real_ensure = real_phys.ensure_dir_on_volume
    real_secure_dir = e2e.os_.permissions.secure_directory
    real_obj_problems = e2e.os_.permissions.object_problems
    real_check_ancestors = e2e.os_.permissions.check_ancestors
    tag = hashlib.sha256(OWNER.encode("utf-8")).hexdigest()[:12]
    base_dir_name = f".ensemble-brain-apply-{tag}"

    def _run_same_vol_acl_swap(use_adapter: bool) -> None:
        base_parent = e2e.checkout.parent / f"r31_sv_root_{int(use_adapter)}"
        data_d = base_parent / "data"
        moved_d = base_parent / "data_moved"
        decoy_d = base_parent / "data_decoy"
        for d in (base_parent, data_d, moved_d, decoy_d):
            shutil.rmtree(d, ignore_errors=True)
        base_parent.mkdir(parents=True, exist_ok=True)
        data_d.mkdir(parents=True, exist_ok=True)
        decoy_d.mkdir(parents=True, exist_ok=True)
        real_secure_dir(base_parent)
        real_secure_dir(data_d)
        real_secure_dir(decoy_d)
        acl_by_path, acl_by_handle = _install_acl_write_spies_r30(monkeypatch)
        swapped = [False]

        def _swap_after_obj_problems(p: Path) -> Any:
            res = real_obj_problems(p)
            if p == data_d and not swapped[0]:
                swapped[0] = True
                data_d.rename(moved_d)
                decoy_d.rename(data_d)
            return res

        monkeypatch.setattr(e2e.os_.permissions, "object_problems", _swap_after_obj_problems)
        with pytest.raises(BrainError) as exc_sv:
            if use_adapter:
                select_apply_staging_dir(e2e.checkout, data_d, f"jr31-sv-adp-{int(use_adapter)}", OWNER, e2e.os_)
            else:
                select_staging_dir(e2e.checkout, data_d, f"jr31-sv-app-{int(use_adapter)}", OWNER, e2e.os_)
        monkeypatch.undo()
        assert swapped[0]
        assert exc_sv.value.code is ErrorCode.UNSAFE_PATH
        assert not (data_d / "apply_staging").exists()
        assert not (moved_d / "apply_staging").exists()
        assert not acl_by_path and not acl_by_handle

    if case == "same_vol_swap_between_acl_check_and_pin_app":
        _run_same_vol_acl_swap(False)
        return

    if case == "same_vol_swap_between_acl_check_and_pin_adapter":
        _run_same_vol_acl_swap(True)
        return

    if case == "cross_vol_swap_between_ancestor_check_and_pin_both":
        for use_adapter in (False, True):
            box = e2e.checkout.parent / f"r31_xv_box_{int(use_adapter)}"
            pa = box / "pa"
            pa_moved = box / "pa_moved"
            pa_decoy = box / "pa_decoy"
            for d in (box, pa, pa_moved, pa_decoy):
                shutil.rmtree(d, ignore_errors=True)
            box.mkdir(parents=True, exist_ok=True)
            pa.mkdir(parents=True, exist_ok=True)
            pa_decoy.mkdir(parents=True, exist_ok=True)
            real_secure_dir(box)
            real_secure_dir(pa)
            real_secure_dir(pa_decoy)
            troot = pa / "checkout"
            troot.mkdir(parents=True, exist_ok=True)
            real_secure_dir(troot)
            decoy_troot = pa_decoy / "checkout"
            decoy_troot.mkdir(parents=True, exist_ok=True)
            real_secure_dir(decoy_troot)

            acl_by_path, acl_by_handle = _install_acl_write_spies_r30(monkeypatch)
            swapped = [False]

            def _cross_same_vol(a: Path, b: Path, *, tr: Path = troot) -> bool:
                if (a == tr and b == e2e.root) or (a == e2e.root and b == tr):
                    return False
                return real_same_vol(a, b)

            def _swap_after_ancestors(
                p: Path,
                *,
                tr: Path = troot,
                src: Path = pa,
                dst_mv: Path = pa_moved,
                dst_dc: Path = pa_decoy,
                sw_flag: list[bool] = swapped,
            ) -> Any:
                res = real_check_ancestors(p)
                if p == tr and not sw_flag[0]:
                    sw_flag[0] = True
                    src.rename(dst_mv)
                    dst_dc.rename(src)
                return res

            monkeypatch.setattr(real_phys, "same_volume", _cross_same_vol)
            monkeypatch.setattr(e2e.os_.permissions, "check_ancestors", _swap_after_ancestors)
            with pytest.raises(BrainError) as exc_xv:
                if use_adapter:
                    select_apply_staging_dir(troot, e2e.root, f"jr31-xv-adp-{int(use_adapter)}", OWNER, e2e.os_)
                else:
                    select_staging_dir(troot, e2e.root, f"jr31-xv-app-{int(use_adapter)}", OWNER, e2e.os_)
            monkeypatch.undo()
            assert swapped[0]
            assert exc_xv.value.code is ErrorCode.UNSAFE_PATH
            assert not (pa / base_dir_name).exists()
            assert not (pa_moved / base_dir_name).exists()
            assert not acl_by_path and not acl_by_handle
        return

    if case == "ensure_parent_dirs_existing_ancestor_swap_between_discovery_and_pin":
        troot = e2e.checkout.parent / "r31_ep_swap_root"
        p1 = troot / "r31_p1"
        p1_moved = troot / "r31_p1_moved"
        p1_decoy = troot / "r31_p1_decoy"
        for d in (troot, p1_moved, p1_decoy):
            shutil.rmtree(d, ignore_errors=True)
        troot.mkdir(parents=True, exist_ok=True)
        p1.mkdir(parents=True, exist_ok=True)
        p1_decoy.mkdir(parents=True, exist_ok=True)
        real_secure_dir(troot)
        real_secure_dir(p1)
        real_secure_dir(p1_decoy)
        nested = p1 / "r31_p2"
        acl_by_path, acl_by_handle = _install_acl_write_spies_r30(monkeypatch)
        swapped = [False]

        def _swap_after_discovery(p: Path) -> PhysicalObjectId | None:
            res = real_stat(p)
            if p == p1 and res is not None and not swapped[0]:
                swapped[0] = True
                p1.rename(p1_moved)
                p1_decoy.rename(p1)
            return res

        monkeypatch.setattr(real_phys, "stat_physical_identity", _swap_after_discovery)
        with pytest.raises(BrainError) as exc_ep:
            ensure_parent_dirs(nested, troot, e2e.os_)
        monkeypatch.undo()
        assert swapped[0]
        assert exc_ep.value.code is ErrorCode.UNSAFE_PATH
        assert not nested.exists()
        assert not (p1_moved / "r31_p2").exists()
        assert not acl_by_path and not acl_by_handle
        return

    if case == "ensure_parent_dirs_missing_root_never_queries_or_pins_above_root":
        box = e2e.checkout.parent / "r31_missing_root_box"
        shutil.rmtree(box, ignore_errors=True)
        box.mkdir(parents=True, exist_ok=True)
        real_secure_dir(box)
        missing_root = box / "r31_missing_root"
        nested = missing_root / "r31_a" / "r31_b"
        queried_paths: list[Path] = []
        ensure_paths: list[Path] = []
        acl_by_path, acl_by_handle = _install_acl_write_spies_r30(monkeypatch)

        def _record_stat(p: Path) -> PhysicalObjectId | None:
            queried_paths.append(p)
            return real_stat(p)

        def _record_ensure(p: Path, **kwargs: Any) -> PhysicalObjectId:
            ensure_paths.append(p)
            return real_ensure(p, **kwargs)

        monkeypatch.setattr(real_phys, "stat_physical_identity", _record_stat)
        monkeypatch.setattr(real_phys, "ensure_dir_on_volume", _record_ensure)
        with pytest.raises(BrainError) as exc_mr:
            ensure_parent_dirs(nested, missing_root, e2e.os_)
        monkeypatch.undo()
        assert exc_mr.value.code is ErrorCode.UNSAFE_PATH
        above_root = [p for p in queried_paths if p != missing_root and missing_root not in p.parents]
        assert not above_root, f"queried paths walked above root {missing_root}: {above_root}"
        assert not ensure_paths, f"ensure_dir_on_volume must not run when root is missing: {ensure_paths}"
        assert not missing_root.exists()
        assert not acl_by_path and not acl_by_handle

        # Outside root & dotdot traversal: fail closed before stat, link inspection, mkdir, or ACL writes.
        present_root = box / "r31_present_root"
        outside_dir = box / "r31_outside" / "child"
        (present_root / "sub").mkdir(parents=True, exist_ok=True)
        real_secure_dir(present_root)
        real_secure_dir(present_root / "sub")
        dotdot_escape = present_root / "sub" / ".." / ".." / "r31_dotdot_escape"
        real_reject_links = e2e.os_.paths.reject_links
        link_paths: list[Path] = []

        def _record_reject_links(p: Path, *args: Any, **kwargs: Any) -> Any:
            link_paths.append(p)
            return real_reject_links(p, *args, **kwargs)

        for escaped in (outside_dir, dotdot_escape):
            queried_paths.clear()
            ensure_paths.clear()
            link_paths.clear()
            acl_out_path, acl_out_handle = _install_acl_write_spies_r30(monkeypatch)
            monkeypatch.setattr(real_phys, "stat_physical_identity", _record_stat)
            monkeypatch.setattr(real_phys, "ensure_dir_on_volume", _record_ensure)
            monkeypatch.setattr(e2e.os_.paths, "reject_links", _record_reject_links)
            with pytest.raises(BrainError) as exc_out:
                ensure_parent_dirs(escaped, present_root, e2e.os_)
            monkeypatch.undo()
            assert exc_out.value.code is ErrorCode.UNSAFE_PATH
            assert not queried_paths, f"outside/traversal path must not stat: {queried_paths}"
            assert not link_paths, f"outside/traversal path must not inspect links: {link_paths}"
            assert not ensure_paths
            assert not escaped.exists()
            assert not acl_out_path and not acl_out_handle
        return

    # Positive twin: unswapped parents across all same-vol, cross-vol, and nested ancestor paths succeed & harden.
    pos_box = e2e.checkout.parent / "r31_pos_box"
    shutil.rmtree(pos_box, ignore_errors=True)
    pos_data = pos_box / "data"
    pos_troot = pos_box / "troot"
    pos_nest_root = pos_box / "nest_root"
    for d in (pos_data, pos_troot, pos_nest_root):
        d.mkdir(parents=True, exist_ok=True)
        real_secure_dir(d)
    app_sv = select_staging_dir(pos_troot, pos_data, "jr31-pos-app-sv", OWNER, e2e.os_)
    adp_sv = select_apply_staging_dir(pos_troot, pos_data, "jr31-pos-adp-sv", OWNER, e2e.os_)
    assert app_sv.is_dir() and adp_sv.is_dir()

    def _pos_cross_same_vol(a: Path, b: Path) -> bool:
        if (a == pos_troot and b == pos_data) or (a == pos_data and b == pos_troot):
            return False
        return real_same_vol(a, b)

    monkeypatch.setattr(real_phys, "same_volume", _pos_cross_same_vol)
    app_xv = select_staging_dir(pos_troot, pos_data, "jr31-pos-app-xv", OWNER, e2e.os_)
    adp_xv = select_apply_staging_dir(pos_troot, pos_data, "jr31-pos-adp-xv", OWNER, e2e.os_)
    monkeypatch.undo()
    assert app_xv.is_dir() and adp_xv.is_dir()

    p_from_root = pos_nest_root / "a" / "b"
    ensure_parent_dirs(p_from_root, pos_nest_root, e2e.os_)
    assert p_from_root.is_dir()
    p_from_existing = pos_nest_root / "a" / "b" / "c"
    ensure_parent_dirs(p_from_existing, pos_nest_root, e2e.os_)
    assert p_from_existing.is_dir()
    for d in (app_sv, adp_sv, app_xv, adp_xv, p_from_root, p_from_existing):
        assert not e2e.os_.permissions.object_problems(d)


@pytest.mark.parametrize(
    "case",
    [
        "same_vol_aba_insecure_parent_app",
        "same_vol_aba_insecure_parent_adapter",
        "cross_vol_aba_insecure_parent_app",
        "cross_vol_aba_insecure_parent_adapter",
        "ensure_parent_dirs_aba_insecure_ancestor",
        "parent_initially_absent_app_and_unpinned_zero_mkdir",
        "parent_initially_absent_adapter_and_unpinned_zero_mkdir",
        "positive_handle_pinned_parent_checks_succeed_and_direct_ensure_trusted_unpinned_rejects",
    ],
)
def test_r32_01_parent_acl_check_handle_pinned_blocks_aba_and_initial_absent_and_unpinned(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R32/R33 (R31-1): Parent permission checks read from pinned handle and block absent initial_id."""
    from superbrain.adapters.os.physical_fs import _ensure_trusted_dir as adapter_ensure_trusted_dir
    from superbrain.adapters.os.physical_fs import select_apply_staging_dir
    from superbrain.application._review_apply_ops import _ensure_trusted_dir as app_ensure_trusted_dir
    from superbrain.application._review_apply_ops import ensure_parent_dirs, select_staging_dir
    from superbrain.ports.os import OsAdapters, PhysicalObjectId, PinnedDirectoryCreator

    real_phys = e2e.os_.physical
    assert real_phys is not None
    assert isinstance(real_phys, PinnedDirectoryCreator)
    real_stat = real_phys.stat_physical_identity
    real_same_vol = real_phys.same_volume
    real_secure_dir = e2e.os_.permissions.secure_directory
    real_obj_problems = e2e.os_.permissions.object_problems
    real_check_ancestors = e2e.os_.permissions.check_ancestors

    def _make_unpinned_os() -> Any:
        inner_perm = e2e.os_.permissions

        class _UnpinnedPermGuard:
            def secure_directory(self, path: Path) -> None:
                inner_perm.secure_directory(path)

            def secure_file(self, path: Path) -> None:
                inner_perm.secure_file(path)

            def problems(self, root: Path) -> Any:
                return inner_perm.problems(root)

            def object_problems(self, path: Path) -> Any:
                return inner_perm.object_problems(path)

            def check_ancestors(self, path: Path) -> Any:
                return inner_perm.check_ancestors(path)

            def file_mode(self, path: Path) -> int | None:
                return inner_perm.file_mode(path)

            def restore_file_mode(self, path: Path, mode: int | None) -> None:
                inner_perm.restore_file_mode(path, mode)

            def file_acl(self, path: Path) -> str | None:
                return inner_perm.file_acl(path)

            def restore_file_acl(self, path: Path, acl: str | None) -> None:
                inner_perm.restore_file_acl(path, acl)

        return OsAdapters(
            paths=e2e.os_.paths,
            permissions=cast(Any, _UnpinnedPermGuard()),
            publisher=e2e.os_.publisher,
            locks=e2e.os_.locks,
            clock=e2e.os_.clock,
            traits=e2e.os_.traits,
            monotonic=e2e.os_.monotonic,
            physical=real_phys,
        )

    def _make_takeover_insecure(d: Path) -> None:
        if sys.platform == "win32":
            import ntsecuritycon

            grant(d, _USERS_SID, ntsecuritycon.DELETE | ntsecuritycon.WRITE_DAC)
        else:
            d.chmod(0o777)

    def _make_obj_insecure(d: Path) -> None:
        if sys.platform == "win32":
            grant(d, _USERS_SID, _FILE_GENERIC_READ)
        else:
            d.chmod(0o755)

    if case in ("same_vol_aba_insecure_parent_app", "same_vol_aba_insecure_parent_adapter"):
        use_adapter = case.endswith("_adapter")
        box = e2e.checkout.parent / f"r32_sv_aba_{int(use_adapter)}"
        data_a = box / "data"
        data_b = box / "data_b"
        data_tmp = box / "data_tmp"
        for d in (box, data_a, data_b, data_tmp):
            shutil.rmtree(d, ignore_errors=True)
        box.mkdir(parents=True, exist_ok=True)
        data_a.mkdir(parents=True, exist_ok=True)
        data_b.mkdir(parents=True, exist_ok=True)
        real_secure_dir(box)
        real_secure_dir(data_a)
        real_secure_dir(data_b)
        _make_obj_insecure(data_a)

        acl_by_path, acl_by_handle = _install_acl_write_spies_r30(monkeypatch)
        aba_ran = [False]

        def _aba_obj_problems(p: Path) -> Any:
            if p == data_a:
                aba_ran[0] = True
                data_a.rename(data_tmp)
                data_b.rename(data_a)
                try:
                    return real_obj_problems(p)
                finally:
                    data_a.rename(data_b)
                    data_tmp.rename(data_a)
            return real_obj_problems(p)

        monkeypatch.setattr(e2e.os_.permissions, "object_problems", _aba_obj_problems)
        with pytest.raises(BrainError) as exc_sv_aba:
            if use_adapter:
                select_apply_staging_dir(e2e.checkout, data_a, f"jr32-sv-adp-{int(use_adapter)}", OWNER, e2e.os_)
            else:
                select_staging_dir(e2e.checkout, data_a, f"jr32-sv-app-{int(use_adapter)}", OWNER, e2e.os_)
        monkeypatch.undo()
        assert aba_ran[0]
        assert exc_sv_aba.value.code is ErrorCode.UNSAFE_PATH
        assert not (data_a / "apply_staging").exists()
        assert not (data_b / "apply_staging").exists()
        assert not acl_by_path and not acl_by_handle
        return

    if case in ("cross_vol_aba_insecure_parent_app", "cross_vol_aba_insecure_parent_adapter"):
        use_adapter = case.endswith("_adapter")
        box = e2e.checkout.parent / f"r32_xv_aba_{int(use_adapter)}"
        pa_a = box / "pa"
        pa_b = box / "pa_b"
        pa_tmp = box / "pa_tmp"
        for d in (box, pa_a, pa_b, pa_tmp):
            shutil.rmtree(d, ignore_errors=True)
        box.mkdir(parents=True, exist_ok=True)
        pa_a.mkdir(parents=True, exist_ok=True)
        pa_b.mkdir(parents=True, exist_ok=True)
        real_secure_dir(box)
        real_secure_dir(pa_a)
        real_secure_dir(pa_b)
        troot_a = pa_a / "checkout"
        troot_b = pa_b / "checkout"
        troot_a.mkdir(parents=True, exist_ok=True)
        troot_b.mkdir(parents=True, exist_ok=True)
        real_secure_dir(troot_a)
        real_secure_dir(troot_b)
        _make_takeover_insecure(pa_a)

        acl_by_path, acl_by_handle = _install_acl_write_spies_r30(monkeypatch)
        aba_calls = [0]

        def _cross_vol(a: Path, b: Path) -> bool:
            if (a == troot_a and b == e2e.root) or (a == e2e.root and b == troot_a):
                return False
            return real_same_vol(a, b)

        def _aba_check_ancestors(p: Path) -> Any:
            if p == troot_a:
                aba_calls[0] += 1
                pa_a.rename(pa_tmp)
                pa_b.rename(pa_a)
                try:
                    return real_check_ancestors(p)
                finally:
                    pa_a.rename(pa_b)
                    pa_tmp.rename(pa_a)
            return real_check_ancestors(p)

        monkeypatch.setattr(real_phys, "same_volume", _cross_vol)
        monkeypatch.setattr(e2e.os_.permissions, "check_ancestors", _aba_check_ancestors)
        with pytest.raises(BrainError) as exc_xv_aba:
            if use_adapter:
                select_apply_staging_dir(troot_a, e2e.root, f"jr32-xv-adp-{int(use_adapter)}", OWNER, e2e.os_)
            else:
                select_staging_dir(troot_a, e2e.root, f"jr32-xv-app-{int(use_adapter)}", OWNER, e2e.os_)
        monkeypatch.undo()
        assert aba_calls[0] >= 2
        assert exc_xv_aba.value.code is ErrorCode.UNSAFE_PATH
        assert not any(p.name.startswith(".ensemble-brain-apply-") for p in pa_a.iterdir())
        assert not any(p.name.startswith(".ensemble-brain-apply-") for p in pa_b.iterdir())
        assert not acl_by_path and not acl_by_handle
        return

    if case == "ensure_parent_dirs_aba_insecure_ancestor":
        box = e2e.checkout.parent / "r32_ep_aba_box"
        shutil.rmtree(box, ignore_errors=True)
        troot = box / "troot"
        p1 = troot / "r32_p1"
        p1_b = box / "p1_b"
        p1_tmp = box / "p1_tmp"
        box.mkdir(parents=True, exist_ok=True)
        troot.mkdir(parents=True, exist_ok=True)
        p1.mkdir(parents=True, exist_ok=True)
        p1_b.mkdir(parents=True, exist_ok=True)
        real_secure_dir(box)
        real_secure_dir(troot)
        real_secure_dir(p1)
        real_secure_dir(p1_b)
        _make_takeover_insecure(p1)

        nested = p1 / "r32_p2"
        acl_by_path, acl_by_handle = _install_acl_write_spies_r30(monkeypatch)
        aba_ran = [False]

        def _aba_ancestors_ep(p: Path) -> Any:
            if p == p1 or p == nested:
                aba_ran[0] = True
                p1.rename(p1_tmp)
                p1_b.rename(p1)
                try:
                    return real_check_ancestors(p)
                finally:
                    p1.rename(p1_b)
                    p1_tmp.rename(p1)
            return real_check_ancestors(p)

        monkeypatch.setattr(e2e.os_.permissions, "check_ancestors", _aba_ancestors_ep)
        with pytest.raises(BrainError) as exc_ep_aba:
            ensure_parent_dirs(nested, troot, e2e.os_)
        monkeypatch.undo()
        assert aba_ran[0]
        assert exc_ep_aba.value.code is ErrorCode.UNSAFE_PATH
        assert not nested.exists()
        assert not (p1_b / "r32_p2").exists()
        assert not acl_by_path and not acl_by_handle
        return

    if case in (
        "parent_initially_absent_app_and_unpinned_zero_mkdir",
        "parent_initially_absent_adapter_and_unpinned_zero_mkdir",
    ):
        use_adapter = "_adapter_" in case
        box = e2e.checkout.parent / f"r32_abs_box_{int(use_adapter)}"
        shutil.rmtree(box, ignore_errors=True)
        data_a = box / "data"
        box.mkdir(parents=True, exist_ok=True)
        data_a.mkdir(parents=True, exist_ok=True)
        real_secure_dir(box)
        real_secure_dir(data_a)

        acl_by_path, acl_by_handle = _install_acl_write_spies_r30(monkeypatch)
        first_none_fired = [False]

        def _absent_first_stat(p: Path) -> PhysicalObjectId | None:
            if p == data_a and not first_none_fired[0]:
                first_none_fired[0] = True
                return None
            return real_stat(p)

        monkeypatch.setattr(real_phys, "stat_physical_identity", _absent_first_stat)
        with pytest.raises(BrainError) as exc_abs:
            if use_adapter:
                select_apply_staging_dir(e2e.checkout, data_a, "jr32-abs-adp", OWNER, e2e.os_)
            else:
                select_staging_dir(e2e.checkout, data_a, "jr32-abs-app", OWNER, e2e.os_)
        monkeypatch.undo()
        assert first_none_fired[0]
        assert exc_abs.value.code is ErrorCode.UNSAFE_PATH
        assert not (data_a / "apply_staging").exists()
        assert not acl_by_path and not acl_by_handle

        unp_os = _make_unpinned_os()
        with pytest.raises(BrainError) as exc_unp:
            if use_adapter:
                select_apply_staging_dir(e2e.checkout, data_a, "jr32-unp-adp", OWNER, unp_os)
            else:
                select_staging_dir(e2e.checkout, data_a, "jr32-unp-app", OWNER, unp_os)
        assert exc_unp.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        assert not (data_a / "apply_staging").exists()
        return

    # Positive twin + direct _ensure_trusted_dir unpinned defense-in-depth coverage.
    pos_box = e2e.checkout.parent / "r32_pos_box"
    shutil.rmtree(pos_box, ignore_errors=True)
    pos_data = pos_box / "data"
    pos_troot = pos_box / "troot"
    pos_nest_root = pos_box / "nest_root"
    for d in (pos_data, pos_troot, pos_nest_root):
        d.mkdir(parents=True, exist_ok=True)
        real_secure_dir(d)
    app_sv = select_staging_dir(pos_troot, pos_data, "jr32-pos-app-sv", OWNER, e2e.os_)
    adp_sv = select_apply_staging_dir(pos_troot, pos_data, "jr32-pos-adp-sv", OWNER, e2e.os_)
    assert app_sv.is_dir() and adp_sv.is_dir()

    def _pos_xv_vol(a: Path, b: Path) -> bool:
        if (a == pos_troot and b == pos_data) or (a == pos_data and b == pos_troot):
            return False
        return real_same_vol(a, b)

    monkeypatch.setattr(real_phys, "same_volume", _pos_xv_vol)
    app_xv = select_staging_dir(pos_troot, pos_data, "jr32-pos-app-xv", OWNER, e2e.os_)
    adp_xv = select_apply_staging_dir(pos_troot, pos_data, "jr32-pos-adp-xv", OWNER, e2e.os_)
    monkeypatch.undo()
    assert app_xv.is_dir() and adp_xv.is_dir()

    pos_nested = pos_nest_root / "p1" / "p2"
    ensure_parent_dirs(pos_nested, pos_nest_root, e2e.os_)
    assert pos_nested.is_dir()
    for d in (app_sv, adp_sv, app_xv, adp_xv, pos_nested):
        assert not e2e.os_.permissions.object_problems(d)

    pos_root_id = real_stat(pos_nest_root)
    assert pos_root_id is not None
    unp_os_direct = _make_unpinned_os()
    acl_by_path, acl_by_handle = _install_acl_write_spies_r30(monkeypatch)
    with pytest.raises(BrainError) as exc1:
        app_ensure_trusted_dir(
            pos_nest_root / "unp_app", unp_os_direct, volume_anchor=pos_nest_root, expected_parent_id=pos_root_id
        )
    assert exc1.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
    with pytest.raises(BrainError) as exc2:
        adapter_ensure_trusted_dir(
            pos_nest_root / "unp_adp", unp_os_direct, volume_anchor=pos_nest_root, expected_parent_id=pos_root_id
        )
    assert exc2.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
    assert not acl_by_path and not acl_by_handle


@pytest.mark.parametrize(
    "case",
    [
        "same_vol_lstat_symlink_early_return_blocked_app",
        "same_vol_lstat_symlink_early_return_blocked_adapter",
        "same_vol_junction_aba_swap_during_object_problems_app_and_adapter",
        "positive_pinned_object_problems_reads_verified_handle_sd",
    ],
)
def test_r33_01_pinned_object_problems_never_skips_symlink_and_reads_handle_sd(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R33 (Finding #1): Pinned _object_problems never skips lstat symlinks before handle SD inspection."""
    import stat as stat_mod

    from superbrain.adapters.os import _pinned_perm_check as ppc
    from superbrain.adapters.os import permissions as perm_mod
    from superbrain.adapters.os.physical_fs import select_apply_staging_dir
    from superbrain.application._review_apply_ops import select_staging_dir

    real_phys = e2e.os_.physical
    assert real_phys is not None
    real_stat = real_phys.stat_physical_identity
    real_secure_dir = e2e.os_.permissions.secure_directory
    real_obj_problems = e2e.os_.permissions.object_problems

    def _make_obj_insecure(d: Path) -> None:
        if sys.platform == "win32":
            grant(d, _USERS_SID, _FILE_GENERIC_READ)
        else:
            d.chmod(0o755)

    if case in (
        "same_vol_lstat_symlink_early_return_blocked_app",
        "same_vol_lstat_symlink_early_return_blocked_adapter",
    ):
        use_adapter = case.endswith("_adapter")
        box = e2e.checkout.parent / f"r33_lstat_{int(use_adapter)}"
        shutil.rmtree(box, ignore_errors=True)
        data_a = box / "data"
        data_a.mkdir(parents=True, exist_ok=True)
        real_secure_dir(box)
        real_secure_dir(data_a)
        _make_obj_insecure(data_a)

        acl_by_path, acl_by_handle = _install_acl_write_spies_r30(monkeypatch)
        real_lstat = os.lstat
        lstat_faked = [False]

        def _fake_symlink_lstat(target: Any, *args: Any, **kwargs: Any) -> Any:
            if Path(target) == data_a:
                lstat_faked[0] = True
                return os.stat_result((stat_mod.S_IFLNK | 0o777, 0, 0, 1, 0, 0, 0, 0, 0, 0))
            return real_lstat(target, *args, **kwargs)

        def _wrap_obj_with_lstat(p: Path) -> Any:
            if p == data_a:
                monkeypatch.setattr(os, "lstat", _fake_symlink_lstat)
                try:
                    return real_obj_problems(p)
                finally:
                    monkeypatch.setattr(os, "lstat", real_lstat)
            return real_obj_problems(p)

        monkeypatch.setattr(e2e.os_.permissions, "object_problems", _wrap_obj_with_lstat)
        with pytest.raises(BrainError) as exc_lstat:
            if use_adapter:
                select_apply_staging_dir(e2e.checkout, data_a, "jr33-lstat-adp", OWNER, e2e.os_)
            else:
                select_staging_dir(e2e.checkout, data_a, "jr33-lstat-app", OWNER, e2e.os_)
        monkeypatch.undo()
        assert exc_lstat.value.code is ErrorCode.INSECURE_PERMISSIONS
        assert not (data_a / "apply_staging").exists()
        assert not acl_by_path and not acl_by_handle
        return

    if case == "same_vol_junction_aba_swap_during_object_problems_app_and_adapter":
        for use_adapter in (False, True):
            box = e2e.checkout.parent / f"r33_junc_{int(use_adapter)}"
            shutil.rmtree(box, ignore_errors=True)
            data_a = box / "data"
            data_b = box / "data_b"
            data_tmp = box / "data_tmp"
            data_a.mkdir(parents=True, exist_ok=True)
            data_b.mkdir(parents=True, exist_ok=True)
            real_secure_dir(box)
            real_secure_dir(data_a)
            real_secure_dir(data_b)
            _make_obj_insecure(data_a)

            acl_by_path, acl_by_handle = _install_acl_write_spies_r30(monkeypatch)
            swapped = [False]

            def _swap_with_junction_or_link(
                p: Path,
                *,
                da: Path = data_a,
                db: Path = data_b,
                dt: Path = data_tmp,
                sw: list[bool] = swapped,
            ) -> Any:
                if p == da:
                    sw[0] = True
                    da.rename(dt)
                    if sys.platform == "win32":
                        subprocess.run(
                            ["cmd", "/c", "mklink", "/J", str(da), str(db)],
                            check=True,
                            capture_output=True,
                        )
                    else:
                        da.symlink_to(db, target_is_directory=True)
                    try:
                        return real_obj_problems(p)
                    finally:
                        if sys.platform == "win32":
                            os.rmdir(da)
                        else:
                            da.unlink()
                        dt.rename(da)
                return real_obj_problems(p)

            monkeypatch.setattr(e2e.os_.permissions, "object_problems", _swap_with_junction_or_link)
            with pytest.raises(BrainError) as exc_junc:
                if use_adapter:
                    select_apply_staging_dir(e2e.checkout, data_a, f"jr33-junc-adp-{int(use_adapter)}", OWNER, e2e.os_)
                else:
                    select_staging_dir(e2e.checkout, data_a, f"jr33-junc-app-{int(use_adapter)}", OWNER, e2e.os_)
            monkeypatch.undo()
            assert swapped[0]
            assert exc_junc.value.code is ErrorCode.UNSAFE_PATH
            assert not (data_a / "apply_staging").exists()
            assert not (data_b / "apply_staging").exists()
            assert not acl_by_path and not acl_by_handle
        return

    # Positive twin: pinned object_problems invokes handle-verified inspection with exact PhysicalObjectId.
    pos_box = e2e.checkout.parent / "r33_obj_pos"
    shutil.rmtree(pos_box, ignore_errors=True)
    pos_data = pos_box / "data"
    pos_troot = pos_box / "troot"
    for d in (pos_data, pos_troot):
        d.mkdir(parents=True, exist_ok=True)
        real_secure_dir(d)
    data_id = real_stat(pos_data)
    assert data_id is not None

    inspected: list[tuple[Path, str]] = []
    if sys.platform == "win32":
        orig_win_sd = ppc.win_pinned_security_descriptor

        def _spy_win_sd(path: Path, expected: Any) -> Any:
            inspected.append((path, expected.token()))
            return orig_win_sd(path, expected)

        monkeypatch.setattr(ppc, "win_pinned_security_descriptor", _spy_win_sd)
        monkeypatch.setattr(perm_mod, "win_pinned_security_descriptor", _spy_win_sd)
    else:
        orig_posix_stat = ppc.posix_pinned_stat

        def _spy_posix_stat(path: Path, expected: Any) -> Any:
            inspected.append((path, expected.token()))
            return orig_posix_stat(path, expected)

        monkeypatch.setattr(ppc, "posix_pinned_stat", _spy_posix_stat)
        monkeypatch.setattr(perm_mod, "posix_pinned_stat", _spy_posix_stat)

    st_app = select_staging_dir(pos_troot, pos_data, "jr33-pos-app", OWNER, e2e.os_)
    st_adp = select_apply_staging_dir(pos_troot, pos_data, "jr33-pos-adp", OWNER, e2e.os_)
    monkeypatch.undo()
    assert st_app.is_dir() and st_adp.is_dir()
    data_reads = [tok for p, tok in inspected if p == pos_data]
    assert len(data_reads) >= 2 and all(tok == data_id.token() for tok in data_reads)


@pytest.mark.parametrize(
    "case",
    [
        "app_select_staging_aba_swap_during_post_harden_object_problems",
        "adapter_select_apply_staging_aba_swap_during_post_harden_object_problems",
        "app_ensure_parent_dirs_aba_swap_during_post_harden_check_ancestors",
        "post_harden_checks_keep_parent_and_child_pins_active",
        "positive_unswapped_post_harden_hand_off",
    ],
)
def test_r33_02_ensure_trusted_dir_post_harden_checks_stay_handle_pinned(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R33 (Finding #2): _ensure_trusted_dir post-hardening checks stay inside parent+child pins before handoff."""
    from superbrain.adapters.os import _pinned_perm_check as ppc
    from superbrain.adapters.os.physical_fs import select_apply_staging_dir
    from superbrain.application._review_apply_ops import ensure_parent_dirs, select_staging_dir

    real_phys = e2e.os_.physical
    assert real_phys is not None
    real_secure_dir = e2e.os_.permissions.secure_directory
    real_obj_problems = e2e.os_.permissions.object_problems
    real_check_ancestors = e2e.os_.permissions.check_ancestors

    if case in (
        "app_select_staging_aba_swap_during_post_harden_object_problems",
        "adapter_select_apply_staging_aba_swap_during_post_harden_object_problems",
    ):
        use_adapter = case.startswith("adapter_")
        box = e2e.checkout.parent / f"r33_post_base_{int(use_adapter)}"
        shutil.rmtree(box, ignore_errors=True)
        data = box / "data"
        decoy_b = box / "decoy_b"
        swap_tmp = box / "swap_tmp"
        data.mkdir(parents=True, exist_ok=True)
        decoy_b.mkdir(parents=True, exist_ok=True)
        real_secure_dir(box)
        real_secure_dir(data)
        real_secure_dir(decoy_b)

        base = data / "apply_staging"
        jid = f"jr33-post-{int(use_adapter)}"
        swapped = [False]

        def _swap_base_post_harden(p: Path) -> Any:
            if p == base:
                swapped[0] = True
                base.rename(swap_tmp)
                decoy_b.rename(base)
                try:
                    return real_obj_problems(p)
                finally:
                    base.rename(decoy_b)
                    swap_tmp.rename(base)
            return real_obj_problems(p)

        monkeypatch.setattr(e2e.os_.permissions, "object_problems", _swap_base_post_harden)
        with pytest.raises(BrainError) as exc_post_base:
            if use_adapter:
                select_apply_staging_dir(e2e.checkout, data, jid, OWNER, e2e.os_)
            else:
                select_staging_dir(e2e.checkout, data, jid, OWNER, e2e.os_)
        monkeypatch.undo()
        assert swapped[0]
        assert exc_post_base.value.code is ErrorCode.UNSAFE_PATH
        assert not (base / jid).exists()
        assert not (decoy_b / jid).exists()
        return

    if case == "app_ensure_parent_dirs_aba_swap_during_post_harden_check_ancestors":
        box = e2e.checkout.parent / "r33_post_ep_box"
        shutil.rmtree(box, ignore_errors=True)
        troot = box / "troot"
        decoy_troot = box / "decoy_troot"
        swap_tmp = box / "swap_tmp"
        box.mkdir(parents=True, exist_ok=True)
        troot.mkdir(parents=True, exist_ok=True)
        decoy_troot.mkdir(parents=True, exist_ok=True)
        real_secure_dir(box)
        real_secure_dir(troot)
        real_secure_dir(decoy_troot)

        p1 = troot / "r33_p1"
        p2 = p1 / "r33_p2"
        swapped = [False]

        def _swap_troot_post_harden(p: Path) -> Any:
            # Trigger only on post-hardening _ensure_trusted_dir check after p1 exists.
            if p == p1 and p1.exists():
                swapped[0] = True
                troot.rename(swap_tmp)
                decoy_troot.rename(troot)
                try:
                    return real_check_ancestors(p)
                finally:
                    troot.rename(decoy_troot)
                    swap_tmp.rename(troot)
            return real_check_ancestors(p)

        monkeypatch.setattr(e2e.os_.permissions, "check_ancestors", _swap_troot_post_harden)
        with pytest.raises(BrainError) as exc_post_ep:
            ensure_parent_dirs(p2, troot, e2e.os_)
        monkeypatch.undo()
        assert swapped[0]
        assert exc_post_ep.value.code is ErrorCode.UNSAFE_PATH
        assert not p2.exists()
        assert not (decoy_troot / "r33_p1" / "r33_p2").exists()
        return

    if case == "post_harden_checks_keep_parent_and_child_pins_active":
        from superbrain.adapters.os import permissions as perm_mod

        box = e2e.checkout.parent / "r33_pins_active"
        shutil.rmtree(box, ignore_errors=True)
        data = box / "data"
        troot = box / "troot"
        for d in (data, troot):
            d.mkdir(parents=True, exist_ok=True)
            real_secure_dir(d)
        real_stat = real_phys.stat_physical_identity
        data_id = real_stat(data)
        troot_id = real_stat(troot)
        assert data_id is not None and troot_id is not None

        observed_pins: list[tuple[str, Path, bool, bool, bool]] = []
        phase_stack: list[tuple[str, Path, bool]] = []
        current_flow = ["app"]
        hardened_in_flow: dict[str, set[Path]] = {"app": set(), "adapter": set(), "ep": set()}
        events_by_flow: dict[str, list[tuple[Any, ...]]] = {
            "app": [],
            "adapter": [],
            "ep": [],
        }

        def _spy_secure_dir(p: Path) -> None:
            real_secure_dir(p)
            flow = current_flow[0]
            hardened_in_flow[flow].add(p)
            events_by_flow[flow].append(("secure_done", p))

        def _spy_check_ancestors(p: Path) -> Any:
            ex = p.exists()
            after_harden = p in hardened_in_flow[current_flow[0]]
            observed_pins.append(
                (
                    "check_ancestors",
                    p,
                    ex,
                    ppc._pinned_dir_identity(p) is not None,
                    ppc._pinned_dir_identity(p.parent) is not None,
                )
            )
            phase_stack.append(("check_ancestors", p, after_harden))
            try:
                return real_check_ancestors(p)
            finally:
                phase_stack.pop()

        def _spy_object_problems(p: Path) -> Any:
            ex = p.exists()
            after_harden = p in hardened_in_flow[current_flow[0]]
            observed_pins.append(
                (
                    "object_problems",
                    p,
                    ex,
                    ppc._pinned_dir_identity(p) is not None,
                    ppc._pinned_dir_identity(p.parent) is not None,
                )
            )
            phase_stack.append(("object_problems", p, after_harden))
            try:
                return real_obj_problems(p)
            finally:
                phase_stack.pop()

        if sys.platform == "win32":
            orig_pin_read = ppc.win_pinned_security_descriptor

            def _spy_pin_read(path: Path, expected: Any) -> Any:
                if phase_stack:
                    op_name, arg_p, after_harden = phase_stack[-1]
                    events_by_flow[current_flow[0]].append(
                        ("pin_read", op_name, arg_p, after_harden, path, expected.token())
                    )
                return orig_pin_read(path, expected)

            monkeypatch.setattr(ppc, "win_pinned_security_descriptor", _spy_pin_read)
            monkeypatch.setattr(perm_mod, "win_pinned_security_descriptor", _spy_pin_read)
        else:
            orig_posix_read = ppc.posix_pinned_stat

            def _spy_posix_read(path: Path, expected: Any) -> Any:
                if phase_stack:
                    op_name, arg_p, after_harden = phase_stack[-1]
                    events_by_flow[current_flow[0]].append(
                        ("pin_read", op_name, arg_p, after_harden, path, expected.token())
                    )
                return orig_posix_read(path, expected)

            monkeypatch.setattr(ppc, "posix_pinned_stat", _spy_posix_read)
            monkeypatch.setattr(perm_mod, "posix_pinned_stat", _spy_posix_read)

        monkeypatch.setattr(e2e.os_.permissions, "secure_directory", _spy_secure_dir)
        monkeypatch.setattr(e2e.os_.permissions, "check_ancestors", _spy_check_ancestors)
        monkeypatch.setattr(e2e.os_.permissions, "object_problems", _spy_object_problems)
        base = data / "apply_staging"
        assert not base.exists()
        current_flow[0] = "app"
        st_app = select_staging_dir(troot, data, "jr33-pin-app", OWNER, e2e.os_)
        assert base.is_dir()
        current_flow[0] = "adapter"
        st_adp = select_apply_staging_dir(troot, data, "jr33-pin-adp", OWNER, e2e.os_)
        p1 = troot / "r33_a"
        p2 = p1 / "r33_b"
        current_flow[0] = "ep"
        ensure_parent_dirs(p2, troot, e2e.os_)
        monkeypatch.undo()

        base_id = real_stat(base)
        st_app_id = real_stat(st_app)
        st_adp_id = real_stat(st_adp)
        p1_id = real_stat(p1)
        p2_id = real_stat(p2)
        assert all(x is not None for x in (base_id, st_app_id, st_adp_id, p1_id, p2_id))
        assert base_id is not None and st_app_id is not None and st_adp_id is not None
        assert p1_id is not None and p2_id is not None

        for target in (base, st_app, st_adp, p1, p2):
            ca_post = [
                (c, par) for k, path, ex, c, par in observed_pins if k == "check_ancestors" and path == target and ex
            ]
            op_post = [
                (c, par) for k, path, ex, c, par in observed_pins if k == "object_problems" and path == target and ex
            ]
            assert ca_post and all(c and p for c, p in ca_post), f"check_ancestors pin missing: {ca_post}"
            assert op_post and all(c and p for c, p in op_post), f"object_problems pin missing: {op_post}"

        for flow_name, target, parent_path, par_id, tgt_id in (
            ("app", base, data, data_id, base_id),
            ("app", st_app, base, base_id, st_app_id),
            ("adapter", base, data, data_id, base_id),
            ("adapter", st_adp, base, base_id, st_adp_id),
            ("ep", p1, troot, troot_id, p1_id),
            ("ep", p2, p1, p1_id, p2_id),
        ):
            ev_list = events_by_flow[flow_name]
            sec_indices = [i for i, ev in enumerate(ev_list) if ev == ("secure_done", target)]
            assert sec_indices, f"missing secure_done for {flow_name}:{target}"
            sec_idx = sec_indices[-1]
            ca_ev = ("pin_read", "check_ancestors", target, True, parent_path, par_id.token())
            op_ev = ("pin_read", "object_problems", target, True, target, tgt_id.token())
            assert any(i > sec_idx and ev == ca_ev for i, ev in enumerate(ev_list)), (
                f"missing post-harden parent pin read for {flow_name}:{target}: {ev_list}"
            )
            assert any(i > sec_idx and ev == op_ev for i, ev in enumerate(ev_list)), (
                f"missing post-harden child pin read for {flow_name}:{target}: {ev_list}"
            )
        return

    # Positive twin: unswapped app/adapter staging & multi-level ensure_parent_dirs hand off cleanly.
    pos_box = e2e.checkout.parent / "r33_post_pos"
    shutil.rmtree(pos_box, ignore_errors=True)
    pos_data = pos_box / "data"
    pos_troot = pos_box / "troot"
    for d in (pos_data, pos_troot):
        d.mkdir(parents=True, exist_ok=True)
        real_secure_dir(d)
    st_app = select_staging_dir(pos_troot, pos_data, "jr33-ok-app", OWNER, e2e.os_)
    st_adp = select_apply_staging_dir(pos_troot, pos_data, "jr33-ok-adp", OWNER, e2e.os_)
    pos_p2 = pos_troot / "p1" / "p2"
    ensure_parent_dirs(pos_p2, pos_troot, e2e.os_)
    for d in (st_app, st_adp, pos_troot / "p1", pos_p2):
        assert d.is_dir()
        assert not e2e.os_.permissions.object_problems(d)


@pytest.mark.parametrize(
    "case",
    [
        "parent_fstat_oserror",
        "child_fstat_oserror_newly_created",
        "child_fstat_oserror_preexisting",
    ],
)
def test_r34_04_posix_ensure_dir_on_volume_fstat_oserror_maps_to_brain_error_and_closes_fds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R34 (R34-04): POSIX ensure_dir_on_volume_impl maps parent/child fstat OSError to BrainError and closes FDs."""
    import errno

    from superbrain.adapters.os import _pinned_mkdir as pm
    from superbrain.ports.os import PhysicalObjectId

    parent = tmp_path / "parent"
    parent.mkdir(parents=True, exist_ok=True)
    child = parent / "child_dir"
    if case == "child_fstat_oserror_preexisting":
        child.mkdir(parents=True, exist_ok=True)

    parent_fd_num = 101
    child_fd_num = 202
    opened: list[int] = []
    closed: list[int] = []
    mkdir_calls: list[Path] = []
    parent_st = os.stat_result((stat.S_IFDIR | 0o700, 111, 17, 2, 1000, 1000, 0, 0, 0, 0))
    child_st = os.stat_result((stat.S_IFDIR | 0o700, 222, 17, 2, 1000, 1000, 0, 0, 0, 0))
    real_mkdir = os.mkdir

    def _fake_open(target: Any, flags: int, dir_fd: int | None = None) -> int:
        del flags
        if dir_fd is None and Path(target) == parent:
            opened.append(parent_fd_num)
            return parent_fd_num
        if dir_fd == parent_fd_num and str(target) == "child_dir":
            assert child.is_dir()
            opened.append(child_fd_num)
            return child_fd_num
        raise FileNotFoundError(target)

    def _fake_mkdir(name: Any, mode: int = 0o700, dir_fd: int | None = None) -> None:
        del mode
        assert dir_fd == parent_fd_num and str(name) == "child_dir"
        mkdir_calls.append(child)
        if child.exists():
            raise FileExistsError(child)
        real_mkdir(child, 0o700)

    def _fake_fstat(fd: int) -> os.stat_result:
        if fd == parent_fd_num:
            if case == "parent_fstat_oserror":
                raise OSError(errno.EIO, "parent fstat io error")
            return parent_st
        if fd == child_fd_num:
            raise OSError(errno.EIO, "child fstat io error")
        return child_st

    def _fake_close(fd: int) -> None:
        closed.append(fd)

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "open", _fake_open)
    monkeypatch.setattr(os, "mkdir", _fake_mkdir)
    monkeypatch.setattr(os, "fstat", _fake_fstat)
    monkeypatch.setattr(os, "close", _fake_close)
    monkeypatch.setattr(os, "O_DIRECTORY", 0, raising=False)
    monkeypatch.setattr(os, "O_NOFOLLOW", 0, raising=False)

    expected_parent_id = PhysicalObjectId(volume_id="dev:17", object_id="ino:111", is_link=False, is_dir=True)
    with pytest.raises(BrainError) as exc_fstat:
        pm.ensure_dir_on_volume_impl(
            child,
            expected_vol="dev:17",
            expected_parent_id=expected_parent_id,
            mode=0o700,
            win_id_from_handle=lambda _h, _p: expected_parent_id,
        )
    monkeypatch.undo()

    assert exc_fstat.value.code is ErrorCode.IO_ERROR
    if case == "parent_fstat_oserror":
        assert opened == [parent_fd_num]
        assert closed == [parent_fd_num]
        assert not mkdir_calls
        assert not child.exists()
    else:
        assert opened == [parent_fd_num, child_fd_num]
        assert closed == [child_fd_num, parent_fd_num]
        assert mkdir_calls == [child]
        assert child.exists()


@_WINDOWS_ONLY
@pytest.mark.parametrize(
    "case",
    [
        "applied_post_rename_parent_swap_blocks_acl",
        "applied_post_rename_perm_interruption_resumable",
        "interrupted_post_rename_parent_swap_blocks_acl",
        "interrupted_post_rename_perm_interruption_resumable",
        "positive_active_controls",
    ],
)
def test_r54_rollback_post_rename_blocks_acl_and_perm_error_stays_resumable(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R54 convergence: post-rename parent/identity drift blocks ACL writes; permission interruption stays resumable."""
    from superbrain.ports.os import PhysicalObjectId

    assert e2e.os_.physical is not None
    store_id = e2e.rt.store.store_id
    real_pub_nr = cast(NoReplacePublisher, e2e.os_.publisher).publish_no_replace
    real_stat = e2e.os_.physical.stat_physical_identity
    real_secure = e2e.os_.permissions.secure_file
    real_restore_mode = e2e.os_.permissions.restore_file_mode
    real_restore_acl = e2e.os_.permissions.restore_file_acl

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    def _seed_applied(tag: str) -> tuple[str, Path, RollbackPlan, ApprovalMessage]:
        fp = e2e.checkout / f"R54_APP_{tag}.md"
        fp.write_bytes(b"U0 r54 app\n")
        real_secure(fp)
        grant(fp, _USERS_SID, _FILE_GENERIC_READ)
        prop = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=tag,
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, fp.name, b"U1 r54 app\n", ManagedFormat.RAW, "r1"),),
        )
        e2e.svc.apply_proposal(
            prop.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt, store_id, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        grant(fp, _AUTH_USERS_SID, _FILE_GENERIC_READ)
        plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
        rb_msg = _sign_proposal_msg(
            e2e.rt,
            store_id,
            e2e.svc.get_proposal(prop.proposal_id),
            action=ApprovalAction.ROLLBACK,
            recovery_scope=RecoveryScope.ROLLBACK,
            target_files=plan.target_files,
            resource_digests=plan.resource_digests,
        )
        return prop.proposal_id, fp, plan, rb_msg

    def _seed_interrupted(tag: str) -> tuple[str, str, Path, str | None]:
        fp = e2e.checkout / f"R54_INT_{tag}.md"
        fp.write_bytes(b"U0 r54 int\n")
        real_secure(fp)
        grant(fp, _USERS_SID, _FILE_GENERIC_READ)
        expected_orig_acl = e2e.os_.permissions.file_acl(fp)
        prop = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=tag,
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, fp.name, b"U1 r54 int\n", ManagedFormat.RAW, "r1"),),
        )
        orig_u = e2e.proposals.update_journal

        def _crash_apply(j: ApplyJournal) -> ApplyJournal:
            if j.direction is JournalDirection.APPLY and j.files[0].phase is FileJournalPhase.ORIGINAL_MOVED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after move before save ORIGINAL_MOVED")
            return orig_u(j)

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_apply)
        with pytest.raises(BrainError):
            e2e.svc.apply_proposal(
                prop.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    prop,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
        return prop.proposal_id, jid, fp, expected_orig_acl

    if case == "applied_post_rename_parent_swap_blocks_acl":
        pid, fp, plan, rb_msg = _seed_applied(case)
        published = [False]
        perm_writes: list[str] = []

        def _pub_spy(src: Path, dst: Path) -> None:
            real_pub_nr(src, dst)
            if dst == fp:
                published[0] = True

        def _fake_stat(path: Path) -> PhysicalObjectId | None:
            if published[0] and path == fp.parent:
                return PhysicalObjectId(volume_id="vol-swapped", object_id="parent-swapped", is_link=False, is_dir=True)
            return real_stat(path)

        def _spy_mode(path: Path, mode: int | None) -> None:
            if path == fp:
                perm_writes.append("mode")
            real_restore_mode(path, mode)

        def _spy_acl(path: Path, acl: str | None) -> None:
            if path == fp:
                perm_writes.append("acl")
            real_restore_acl(path, acl)

        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _pub_spy)
        monkeypatch.setattr(e2e.os_.physical, "stat_physical_identity", _fake_stat)
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _spy_mode)
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _spy_acl)
        with pytest.raises(BrainError) as exc_info:
            e2e.svc.rollback_applied_proposal(
                pid, approval=rb_msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan
            )
        monkeypatch.undo()
        assert published[0] is True
        assert exc_info.value.code is ErrorCode.REVISION_CONFLICT
        assert perm_writes == []
        assert e2e.svc.get_proposal(pid).status is ProposalStatus.RECOVERY_REQUIRED
        jid = e2e.svc.get_proposal(pid).active_journal_id or ""
        assert e2e.svc.get_journal(jid).files[0].phase is FileJournalPhase.CONFLICT
        return

    if case == "applied_post_rename_perm_interruption_resumable":
        pid, fp, plan, rb_msg = _seed_applied(case)
        fail_once = [True]

        def _flaky_acl(path: Path, acl: str | None) -> None:
            if path == fp and fail_once[0]:
                fail_once[0] = False
                raise BrainError(ErrorCode.IO_ERROR, "transient ACL write failure")
            real_restore_acl(path, acl)

        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _flaky_acl)
        with pytest.raises(BrainError) as exc_io:
            e2e.svc.rollback_applied_proposal(
                pid, approval=rb_msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan
            )
        monkeypatch.undo()
        assert exc_io.value.code is ErrorCode.IO_ERROR
        assert fp.read_bytes() == b"U0 r54 app\n"
        jid = e2e.svc.get_proposal(pid).active_journal_id or ""
        j_mid = e2e.svc.get_journal(jid)
        assert j_mid.status is ProposalStatus.ROLLING_BACK
        assert j_mid.files[0].phase is FileJournalPhase.ORIGINAL_MOVED
        resumed = run_applied_rollback_entries(
            e2e.proposals,
            e2e.authority,
            e2e.os_,
            prop=e2e.proposals.get_proposal(pid),
            journal=j_mid,
            grant=e2e.authority.recovery_grant(j_mid.grant_id),
            done_utc_fn=_done_utc,
            emit_crashpoints=False,
            resume=True,
            data_root=e2e.root,
        )
        assert resumed.status is ProposalStatus.ROLLED_BACK
        assert resumed.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
        assert e2e.svc.get_proposal(pid).status is ProposalStatus.ROLLED_BACK
        assert e2e.os_.permissions.file_acl(fp) == j_mid.files[0].replacement_acl
        return

    if case == "interrupted_post_rename_parent_swap_blocks_acl":
        pid, jid, fp, _ = _seed_interrupted(case)
        restored = [False]
        perm_writes_int: list[str] = []

        def _pub_spy(src: Path, dst: Path) -> None:
            real_pub_nr(src, dst)
            if dst == fp:
                restored[0] = True

        def _fake_stat(path: Path) -> PhysicalObjectId | None:
            if restored[0] and path == fp.parent:
                return PhysicalObjectId(volume_id="vol-swapped", object_id="parent-swapped", is_link=False, is_dir=True)
            return real_stat(path)

        def _spy_mode(path: Path, mode: int | None) -> None:
            if path == fp:
                perm_writes_int.append("mode")
            real_restore_mode(path, mode)

        def _spy_acl(path: Path, acl: str | None) -> None:
            if path == fp:
                perm_writes_int.append("acl")
            real_restore_acl(path, acl)

        monkeypatch.setattr(e2e.os_.publisher, "publish_no_replace", _pub_spy)
        monkeypatch.setattr(e2e.os_.physical, "stat_physical_identity", _fake_stat)
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _spy_mode)
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _spy_acl)
        with pytest.raises(BrainError) as exc_int:
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
            )
        monkeypatch.undo()
        assert restored[0] is True
        assert exc_int.value.code is ErrorCode.REVISION_CONFLICT
        assert perm_writes_int == []
        assert e2e.svc.get_journal(jid).status is ProposalStatus.RECOVERY_REQUIRED
        assert e2e.svc.get_journal(jid).files[0].phase is FileJournalPhase.CONFLICT
        return

    if case == "interrupted_post_rename_perm_interruption_resumable":
        pid, jid, fp, expected_orig_acl = _seed_interrupted(case)
        fail_once = [True]

        def _flaky_acl(path: Path, acl: str | None) -> None:
            if path == fp and fail_once[0]:
                fail_once[0] = False
                raise BrainError(ErrorCode.IO_ERROR, "transient ACL write failure")
            real_restore_acl(path, acl)

        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _flaky_acl)
        with pytest.raises(BrainError) as exc_io:
            execute_interrupted_rollback(
                e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
            )
        monkeypatch.undo()
        assert exc_io.value.code is ErrorCode.IO_ERROR
        assert fp.read_bytes() == b"U0 r54 int\n"
        j_mid = e2e.svc.get_journal(jid)
        assert j_mid.status is ProposalStatus.ROLLING_BACK
        assert j_mid.files[0].phase is FileJournalPhase.ORIGINAL_MOVED
        resumed = execute_interrupted_rollback(
            e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid
        )
        assert resumed.status is ProposalStatus.ROLLED_BACK
        assert resumed.files[0].phase is FileJournalPhase.RESTORED
        assert e2e.svc.get_proposal(pid).status is ProposalStatus.ROLLED_BACK
        assert e2e.os_.permissions.file_acl(fp) == expected_orig_acl
        return

    # positive_active_controls
    pid_a, fp_a, plan_a, rb_a = _seed_applied(f"{case}_app")
    j_a = e2e.svc.rollback_applied_proposal(
        pid_a, approval=rb_a, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan_a
    )
    assert j_a.status is ProposalStatus.ROLLED_BACK
    assert fp_a.read_bytes() == b"U0 r54 app\n"
    assert e2e.os_.permissions.file_acl(fp_a) == j_a.files[0].replacement_acl

    pid_i, jid_i, fp_i, orig_acl_i = _seed_interrupted(f"{case}_int")
    j_i = execute_interrupted_rollback(
        e2e.proposals, e2e.authority, e2e.os_, now_utc=_done_utc(), done_utc_fn=_done_utc, journal_id=jid_i
    )
    assert j_i.status is ProposalStatus.ROLLED_BACK
    assert fp_i.read_bytes() == b"U0 r54 int\n"
    assert e2e.svc.get_proposal(pid_i).status is ProposalStatus.ROLLED_BACK
    assert e2e.os_.permissions.file_acl(fp_i) == orig_acl_i


@_WINDOWS_ONLY
@pytest.mark.parametrize(
    "case",
    [
        "hold_then_restore_from_applying_perm_error_acl",
        "hold_then_restore_from_partially_applied_perm_error_mode",
        "hold_verify_io_error_post_plan_propagates_resumable",
        "hold_verify_io_error_settled_propagates_resumable",
        "applied_toctou_file_swap_before_pinned_acl_blocks_set_security_info",
        "interrupted_toctou_file_swap_before_pinned_acl_blocks_set_security_info",
        "positive_pinned_handle_acl_restore_control",
    ],
)
def test_r55_codex_r48_rollback_remediations(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R55 remediation for Codex r48 findings 1-3: ROLLING_BACK persistence, hold I/O propagation, handle-pinned ACL."""
    import win32security

    import superbrain.application._review_apply_ops as apply_ops
    import superbrain.application._review_apply_rollback_int as rb_int
    from superbrain.application._review_apply_ops import BackupInspectionIoError
    from superbrain.ports.os import PhysicalObjectId

    assert e2e.os_.physical is not None
    store_id = e2e.rt.store.store_id
    real_stat = e2e.os_.physical.stat_physical_identity
    real_secure = e2e.os_.permissions.secure_file
    real_restore_mode = e2e.os_.permissions.restore_file_mode
    real_restore_acl = e2e.os_.permissions.restore_file_acl
    real_set_named = win32security.SetNamedSecurityInfo
    real_set_handle = win32security.SetSecurityInfo

    def _done_utc() -> str:
        return e2e.clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    def _seed_rep_published_interrupted(
        tag: str, *, force_status: ProposalStatus
    ) -> tuple[str, str, Path, str | None]:
        fp = e2e.checkout / f"R55_INT_{tag}.md"
        fp.write_bytes(b"U0 r55 init\n")
        real_secure(fp)
        grant(fp, _USERS_SID, _FILE_GENERIC_READ)
        expected_orig_acl = e2e.os_.permissions.file_acl(fp)
        prop = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=tag,
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, fp.name, b"U1 r55 next\n", ManagedFormat.RAW, "r1"),),
        )
        orig_u = e2e.proposals.update_journal
        orig_end = e2e.authority.end_recovery_grant

        def _force_rep_pub_save(j: ApplyJournal) -> ApplyJournal:
            if j.direction is JournalDirection.APPLY and j.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED:
                patched = ApplyJournal(
                    journal_id=j.journal_id,
                    proposal_id=j.proposal_id,
                    direction=j.direction,
                    status=force_status,
                    grant_id=j.grant_id,
                    staging_dir=j.staging_dir,
                    files=j.files,
                    created_at=j.created_at,
                    updated_at=j.updated_at,
                )
                return orig_u(patched)
            return orig_u(j)

        def _crash_end_grant(*, grant_id: str, reason: str, final_status: str) -> Any:
            if reason == "journal_closed":
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop before closing apply grant")
            return orig_end(grant_id=grant_id, reason=reason, final_status=final_status)

        monkeypatch.setattr(e2e.proposals, "update_journal", _force_rep_pub_save)
        monkeypatch.setattr(e2e.authority, "end_recovery_grant", _crash_end_grant)
        with pytest.raises(BrainError) as exc_seed:
            e2e.svc.apply_proposal(
                prop.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    prop,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        assert exc_seed.value.code is ErrorCode.DEADLINE_EXCEEDED
        monkeypatch.undo()
        jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
        seeded = e2e.svc.get_journal(jid)
        assert seeded.status is force_status
        assert seeded.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
        return prop.proposal_id, jid, fp, expected_orig_acl

    def _seed_applied(tag: str) -> tuple[str, Path, RollbackPlan, ApprovalMessage]:
        fp = e2e.checkout / f"R55_APP_{tag}.md"
        fp.write_bytes(b"U0 r55 app\n")
        real_secure(fp)
        grant(fp, _USERS_SID, _FILE_GENERIC_READ)
        prop = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=tag,
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, fp.name, b"U1 r55 app\n", ManagedFormat.RAW, "r1"),),
        )
        e2e.svc.apply_proposal(
            prop.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt, store_id, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        grant(fp, _AUTH_USERS_SID, _FILE_GENERIC_READ)
        plan = e2e.svc.plan_rollback_targets(prop.proposal_id)
        rb_msg = _sign_proposal_msg(
            e2e.rt,
            store_id,
            e2e.svc.get_proposal(prop.proposal_id),
            action=ApprovalAction.ROLLBACK,
            recovery_scope=RecoveryScope.ROLLBACK,
            target_files=plan.target_files,
            resource_digests=plan.resource_digests,
        )
        return prop.proposal_id, fp, plan, rb_msg

    def _seed_original_moved(tag: str) -> tuple[str, str, Path, str | None]:
        fp = e2e.checkout / f"R55_OM_{tag}.md"
        fp.write_bytes(b"U0 r55 om\n")
        real_secure(fp)
        grant(fp, _USERS_SID, _FILE_GENERIC_READ)
        expected_orig_acl = e2e.os_.permissions.file_acl(fp)
        prop = e2e.svc.create_proposal(
            owner_id=OWNER,
            kind="bootstrap",
            reason=tag,
            resources=(RiskResource("c2"),),
            targets=(TargetWriteInput(e2e.checkout, fp.name, b"U1 r55 om\n", ManagedFormat.RAW, "r1"),),
        )
        orig_u = e2e.proposals.update_journal

        def _crash_apply(j: ApplyJournal) -> ApplyJournal:
            if j.direction is JournalDirection.APPLY and j.files[0].phase is FileJournalPhase.ORIGINAL_MOVED:
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop after move")
            return orig_u(j)

        monkeypatch.setattr(e2e.proposals, "update_journal", _crash_apply)
        with pytest.raises(BrainError):
            e2e.svc.apply_proposal(
                prop.proposal_id,
                approval=_sign_proposal_msg(
                    e2e.rt,
                    store_id,
                    prop,
                    action=ApprovalAction.APPLY,
                    recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK,
                ),
                signer_id=e2e.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        monkeypatch.undo()
        jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
        return prop.proposal_id, jid, fp, expected_orig_acl

    if case in (
        "hold_then_restore_from_applying_perm_error_acl",
        "hold_then_restore_from_partially_applied_perm_error_mode",
    ):
        init_status = (
            ProposalStatus.APPLYING
            if case == "hold_then_restore_from_applying_perm_error_acl"
            else ProposalStatus.PARTIALLY_APPLIED
        )
        pid, jid, fp, expected_orig_acl = _seed_rep_published_interrupted(case, force_status=init_status)
        fail_once = [True]

        def _flaky_acl(path: Path, acl: str | None) -> None:
            if path == fp and fail_once[0]:
                fail_once[0] = False
                raise BrainError(ErrorCode.IO_ERROR, "transient ACL restore failure")
            real_restore_acl(path, acl)

        def _flaky_mode(path: Path, mode: int | None) -> None:
            if path == fp and fail_once[0]:
                fail_once[0] = False
                raise BrainError(ErrorCode.IO_ERROR, "transient mode restore failure")
            real_restore_mode(path, mode)

        if case == "hold_then_restore_from_applying_perm_error_acl":
            monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _flaky_acl)
        else:
            monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _flaky_mode)

        with pytest.raises(BrainError) as exc_perm:
            e2e.svc.rollback_interrupted_journal(jid)
        monkeypatch.undo()
        assert exc_perm.value.code is ErrorCode.IO_ERROR
        assert fp.read_bytes() == b"U0 r55 init\n"
        j_mid = e2e.svc.get_journal(jid)
        assert j_mid.status is ProposalStatus.ROLLING_BACK
        if case == "hold_then_restore_from_partially_applied_perm_error_mode":
            rep_rec = reconcile_and_classify_journals(
                e2e.proposals,
                e2e.authority,
                e2e.os_,
                data_root=e2e.root,
                home_dir=e2e.home,
                config_merger=SharedConfigMergerAdapter(),
            )
            assert rep_rec.rolled_back_journals == 1 and rep_rec.recovery_required_journals == 0
            resumed = e2e.svc.get_journal(jid)
        else:
            resumed = e2e.svc.rollback_interrupted_journal(jid)
        assert resumed.status is ProposalStatus.ROLLED_BACK
        assert resumed.files[0].phase is FileJournalPhase.RESTORED
        assert e2e.svc.get_proposal(pid).status is ProposalStatus.ROLLED_BACK
        assert e2e.os_.permissions.file_acl(fp) == expected_orig_acl
        return

    if case in (
        "hold_verify_io_error_post_plan_propagates_resumable",
        "hold_verify_io_error_settled_propagates_resumable",
    ):
        pid, jid, fp, expected_orig_acl = _seed_rep_published_interrupted(case, force_status=ProposalStatus.APPLYING)
        orig_acl_calls = [True]

        def _stop_before_close_acl(path: Path, acl: str | None) -> None:
            if path == fp and orig_acl_calls[0]:
                orig_acl_calls[0] = False
                raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "pause right after hold moved & original restored")
            real_restore_acl(path, acl)

        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _stop_before_close_acl)
        with pytest.raises(BrainError):
            e2e.svc.rollback_interrupted_journal(jid)
        monkeypatch.undo()

        # Drive the next rollback attempt cleanly into post-plan vs settled hold checks.
        if case == "hold_verify_io_error_post_plan_propagates_resumable":
            hold_stats = [0]

            def _io_hold_post_plan(path: Path) -> PhysicalObjectId | None:
                if path.name == "rb-hold-0":
                    hold_stats[0] += 1
                    if hold_stats[0] == 2:
                        raise BrainError(ErrorCode.IO_ERROR, "transient stat error on rb-hold-0 after planning")
                return real_stat(path)

            monkeypatch.setattr(e2e.os_.physical, "stat_physical_identity", _io_hold_post_plan)
            with pytest.raises(BackupInspectionIoError):
                e2e.svc.rollback_interrupted_journal(jid)
            monkeypatch.undo()
            assert hold_stats[0] == 2
            j_post = e2e.svc.get_journal(jid)
            assert j_post.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED
        else:
            real_settled = rb_int.verify_settled_interrupted_hold
            orig_digest_fn = apply_ops.file_digest

            in_settled = [False]
            digest_failed = [False]

            def _settled_wrapper(*args: Any, **kwargs: Any) -> None:
                in_settled[0] = True
                try:
                    real_settled(*args, **kwargs)
                finally:
                    in_settled[0] = False

            def _io_digest_settled(path: Path) -> str:
                if in_settled[0] and path.name == "rb-hold-0" and not digest_failed[0]:
                    digest_failed[0] = True
                    raise BrainError(ErrorCode.IO_ERROR, "transient digest read error on settled rb-hold-0")
                return str(orig_digest_fn(path))

            monkeypatch.setattr(rb_int, "verify_settled_interrupted_hold", _settled_wrapper)
            monkeypatch.setattr(apply_ops, "file_digest", _io_digest_settled)
            with pytest.raises(BackupInspectionIoError):
                e2e.svc.rollback_interrupted_journal(jid)
            monkeypatch.undo()
            assert digest_failed[0] is True

        j_still = e2e.svc.get_journal(jid)
        assert j_still.status is not ProposalStatus.RECOVERY_REQUIRED
        assert j_still.files[0].phase is not FileJournalPhase.CONFLICT
        done = e2e.svc.rollback_interrupted_journal(jid)
        assert done.status is ProposalStatus.ROLLED_BACK
        assert done.files[0].phase is FileJournalPhase.RESTORED
        assert fp.read_bytes() == b"U0 r55 init\n"
        assert e2e.os_.permissions.file_acl(fp) == expected_orig_acl
        return

    if case in (
        "applied_toctou_file_swap_before_pinned_acl_blocks_set_security_info",
        "interrupted_toctou_file_swap_before_pinned_acl_blocks_set_security_info",
    ):
        is_applied = case.startswith("applied_")
        plan: RollbackPlan | None = None
        rb_msg: ApprovalMessage | None = None
        if is_applied:
            pid, fp, plan, rb_msg = _seed_applied(case)
            jid = ""
        else:
            pid, jid, fp, _ = _seed_original_moved(case)

        swapped = [False]
        in_restore_acl = [False]
        set_named_in_restore: list[str] = []
        set_handle_in_restore = [0]
        attacker_marker_acl: list[str] = []

        def _spy_named(*args: Any, **kwargs: Any) -> Any:
            if in_restore_acl[0]:
                set_named_in_restore.append(str(args[0]))
            return real_set_named(*args, **kwargs)

        def _spy_handle(*args: Any, **kwargs: Any) -> Any:
            if in_restore_acl[0]:
                set_handle_in_restore[0] += 1
            return real_set_handle(*args, **kwargs)

        def _swap_right_before_acl(path: Path, acl: str | None) -> None:
            if path == fp and not swapped[0]:
                swapped[0] = True
                tmp_decoy = e2e.checkout / f"DECOY_{case}.md"
                tmp_decoy.write_bytes(b"ATTACKER FILE\n")
                real_secure(tmp_decoy)
                grant(tmp_decoy, _USERS_SID, _FILE_GENERIC_READ)
                grant(tmp_decoy, _AUTH_USERS_SID, _FILE_GENERIC_READ)
                attacker_acl = e2e.os_.permissions.file_acl(tmp_decoy)
                assert attacker_acl is not None
                attacker_marker_acl.append(attacker_acl)
                os.replace(tmp_decoy, fp)
            in_restore_acl[0] = path == fp
            try:
                real_restore_acl(path, acl)
            finally:
                in_restore_acl[0] = False

        monkeypatch.setattr(win32security, "SetNamedSecurityInfo", _spy_named)
        monkeypatch.setattr(win32security, "SetSecurityInfo", _spy_handle)
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _swap_right_before_acl)
        with pytest.raises(BrainError) as exc_swap:
            if is_applied:
                assert plan is not None and rb_msg is not None
                e2e.svc.rollback_applied_proposal(
                    pid, approval=rb_msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan
                )
            else:
                e2e.svc.rollback_interrupted_journal(jid)
        monkeypatch.undo()
        assert swapped[0] is True
        assert exc_swap.value.code is ErrorCode.REVISION_CONFLICT
        assert set_named_in_restore == []
        assert set_handle_in_restore[0] == 0
        assert fp.read_bytes() == b"ATTACKER FILE\n"
        assert e2e.os_.permissions.file_acl(fp) == attacker_marker_acl[0]
        assert e2e.svc.get_proposal(pid).status is ProposalStatus.RECOVERY_REQUIRED
        check_jid = e2e.svc.get_proposal(pid).active_journal_id or ""
        assert e2e.svc.get_journal(check_jid).files[0].phase is FileJournalPhase.CONFLICT
        return

    # positive_pinned_handle_acl_restore_control
    pid_a, fp_a, plan_a, rb_a = _seed_applied(f"{case}_app")
    pid_i, jid_i, fp_i, orig_acl_i = _seed_original_moved(f"{case}_int")
    in_pos_restore = [False]
    named_targets: list[str] = []
    handle_writes = [0]

    def _spy_named_pos(*args: Any, **kwargs: Any) -> Any:
        if in_pos_restore[0]:
            named_targets.append(str(args[0]))
        return real_set_named(*args, **kwargs)

    def _spy_handle_pos(*args: Any, **kwargs: Any) -> Any:
        if in_pos_restore[0]:
            handle_writes[0] += 1
        return real_set_handle(*args, **kwargs)

    def _wrap_pos_acl(path: Path, acl: str | None) -> None:
        in_pos_restore[0] = path in (fp_a, fp_i)
        try:
            real_restore_acl(path, acl)
        finally:
            in_pos_restore[0] = False

    monkeypatch.setattr(win32security, "SetNamedSecurityInfo", _spy_named_pos)
    monkeypatch.setattr(win32security, "SetSecurityInfo", _spy_handle_pos)
    monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _wrap_pos_acl)
    j_a = e2e.svc.rollback_applied_proposal(
        pid_a, approval=rb_a, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan_a
    )
    assert j_a.status is ProposalStatus.ROLLED_BACK
    assert handle_writes[0] == 1
    assert named_targets == []
    assert e2e.os_.permissions.file_acl(fp_a) == j_a.files[0].replacement_acl

    handle_writes[0] = 0
    named_targets.clear()
    j_i = e2e.svc.rollback_interrupted_journal(jid_i)
    monkeypatch.undo()
    assert j_i.status is ProposalStatus.ROLLED_BACK
    assert handle_writes[0] == 1
    assert named_targets == []
    assert fp_i.read_bytes() == b"U0 r55 om\n"
    assert e2e.os_.permissions.file_acl(fp_i) == orig_acl_i


@pytest.mark.parametrize(
    "case",
    [
        "posix_target_mismatch",
        "posix_parent_mismatch",
        "posix_match_calls_fchmod",
        "posix_fifo_rejected_nonblocking",
        "posix_symlink_eloop_rejected",
        "win_parent_mismatch_blocks_set_security_info",
        "win_handle_blocks_file_and_parent_move_before_set_security_info",
    ],
)
def test_r55_pinned_file_permission_helpers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R55/R56 handle/fd file-pinning helpers enforce parent, non-blocking type, and non-move locks before chmod/ACL."""
    import errno
    from types import SimpleNamespace

    from superbrain.adapters.os._pinned_perm_check import (
        posix_pinned_restore_file_mode,
        win_pinned_restore_file_acl,
    )

    if case in (
        "win_parent_mismatch_blocks_set_security_info",
        "win_handle_blocks_file_and_parent_move_before_set_security_info",
    ):
        if sys.platform != "win32":
            pytest.skip("Win32 ACL helper check requires Windows")
        else:
            import win32security

            from superbrain.adapters.os.permissions import WindowsPermissionGuard

            sub = tmp_path / "approved_parent"
            other_dir = tmp_path / "other_parent"
            sub.mkdir()
            other_dir.mkdir()
            fp = sub / "parent_pin.md"
            fp.write_bytes(b"pinned parent check\n")
            guard = WindowsPermissionGuard()
            guard.secure_file(fp)
            grant(fp, _USERS_SID, _FILE_GENERIC_READ)
            before_acl = guard.file_acl(fp)
            assert before_acl is not None
            grant(fp, _AUTH_USERS_SID, _FILE_GENERIC_READ)
            target_acl = guard.file_acl(fp)
            assert target_acl is not None and target_acl != before_acl
            grant(fp, _USERS_SID, _FILE_GENERIC_READ)
            guard.secure_file(fp)
            orig_acl = guard.file_acl(fp)
            assert orig_acl is not None

            ident = os_adapters().physical
            assert ident is not None
            fid = ident.stat_physical_identity(fp)
            pid = ident.stat_physical_identity(sub)
            assert fid is not None and pid is not None

            if case == "win_parent_mismatch_blocks_set_security_info":
                calls = [0]
                real_set = win32security.SetSecurityInfo

                def _spy_set(*args: Any, **kwargs: Any) -> Any:
                    calls[0] += 1
                    return real_set(*args, **kwargs)

                monkeypatch.setattr(win32security, "SetSecurityInfo", _spy_set)
                with pytest.raises(BrainError) as exc:
                    win_pinned_restore_file_acl(fp, target_acl, fid.token(), "winvol:wrong:winid:parent")
                monkeypatch.undo()
                assert exc.value.code is ErrorCode.REVISION_CONFLICT
                assert calls[0] == 0
                assert guard.file_acl(fp) == orig_acl
                return

            move_blocked = [False]
            dir_rename_blocked = [False]
            real_set2 = win32security.SetSecurityInfo

            def _probe_move_before_set(*args: Any, **kwargs: Any) -> Any:
                try:
                    os.replace(fp, other_dir / fp.name)
                except PermissionError:
                    move_blocked[0] = True
                try:
                    os.rename(sub, tmp_path / "renamed_parent")
                except PermissionError:
                    dir_rename_blocked[0] = True
                return real_set2(*args, **kwargs)

            monkeypatch.setattr(win32security, "SetSecurityInfo", _probe_move_before_set)
            win_pinned_restore_file_acl(fp, target_acl, fid.token(), pid.token())
            monkeypatch.undo()
            assert move_blocked[0] is True
            assert dir_rename_blocked[0] is True
            assert guard.file_acl(fp) == target_acl
            return

    fp_posix = tmp_path / "sub" / "f.md"
    o_dir = 0x10000
    o_nofollow = 0x20000
    o_nonblock = 0x00800
    opened_fds: list[int] = []
    open_records: list[tuple[str, int, int | None]] = []
    closed_fds: list[int] = []
    fchmod_calls: list[tuple[int, int]] = []

    def _fake_open(path_arg: Any, flags: int, dir_fd: int | None = None) -> int:
        open_records.append((os.fspath(path_arg), flags, dir_fd))
        if case == "posix_symlink_eloop_rejected" and dir_fd is not None:
            raise OSError(errno.ELOOP, "too many levels of symbolic links")
        fd = 200 if dir_fd is not None or path_arg == os.fspath(fp_posix) else 100
        opened_fds.append(fd)
        return fd

    def _fake_fstat(fd: int) -> Any:
        if fd == 100:
            ino = 999 if case == "posix_parent_mismatch" else 111
            return SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_dev=7, st_ino=ino)
        if case == "posix_fifo_rejected_nonblocking":
            return SimpleNamespace(st_mode=stat.S_IFIFO | 0o600, st_dev=7, st_ino=222)
        ino = 888 if case == "posix_target_mismatch" else 222
        return SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_dev=7, st_ino=ino)

    def _fake_fchmod(fd: int, mode: int) -> None:
        fchmod_calls.append((fd, mode))

    def _fake_close(fd: int) -> None:
        closed_fds.append(fd)

    monkeypatch.setattr(os, "open", _fake_open)
    monkeypatch.setattr(os, "fstat", _fake_fstat)
    monkeypatch.setattr(os, "fchmod", _fake_fchmod, raising=False)
    monkeypatch.setattr(os, "close", _fake_close)
    monkeypatch.setattr(os, "O_DIRECTORY", o_dir, raising=False)
    monkeypatch.setattr(os, "O_NOFOLLOW", o_nofollow, raising=False)
    monkeypatch.setattr(os, "O_NONBLOCK", o_nonblock, raising=False)

    if case == "posix_match_calls_fchmod":
        posix_pinned_restore_file_mode(fp_posix, 0o640, "dev:7:ino:222", "dev:7:ino:111")
        monkeypatch.undo()
        assert opened_fds == [100, 200]
        assert open_records == [
            (os.fspath(fp_posix.parent), os.O_RDONLY | o_dir | o_nofollow, None),
            ("f.md", os.O_RDONLY | o_nofollow | o_nonblock, 100),
        ]
        assert fchmod_calls == [(200, 0o640)]
        assert set(closed_fds) == {100, 200}
    elif case == "posix_fifo_rejected_nonblocking":
        with pytest.raises(BrainError) as exc_fifo_p:
            posix_pinned_restore_file_mode(fp_posix, 0o640, "dev:7:ino:222", "dev:7:ino:111")
        assert exc_fifo_p.value.code is ErrorCode.REVISION_CONFLICT
        with pytest.raises(BrainError) as exc_fifo_u:
            posix_pinned_restore_file_mode(fp_posix, 0o640, "dev:7:ino:222", None)
        assert exc_fifo_u.value.code is ErrorCode.REVISION_CONFLICT
        monkeypatch.undo()
        assert any(rec[1] & o_nonblock and rec[2] == 100 and rec[0] == "f.md" for rec in open_records)
        assert any(rec[1] & o_nonblock and rec[2] is None and rec[0] == os.fspath(fp_posix) for rec in open_records)
        assert fchmod_calls == []
        assert set(closed_fds) == set(opened_fds)
    else:
        with pytest.raises(BrainError) as exc_p:
            posix_pinned_restore_file_mode(fp_posix, 0o640, "dev:7:ino:222", "dev:7:ino:111")
        monkeypatch.undo()
        assert exc_p.value.code is ErrorCode.REVISION_CONFLICT
        assert fchmod_calls == []
        assert set(closed_fds) == set(opened_fds)


@pytest.mark.parametrize(
    "case",
    [
        "lstat_eio_on_hold_executor_and_parent_propagates_resumable",
        "lstat_eio_in_verify_rolled_back_on_disk_bubbles_out",
        "restore_pinned_requires_guard_and_verified_id_zero_writes",
    ],
)
def test_r56_codex_r48b_lstat_eio_and_pin_requirement_remediations(
    e2e: E2ECtx,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R56 remediation for codex-r48b F2/F3: lstat EIO -> BackupInspectionIoError; unpinned guard refuses writes."""
    import errno

    from superbrain.application._review_apply_acl import restore_pinned_target_permissions
    from superbrain.application._review_apply_ops import BackupInspectionIoError
    from superbrain.application.journal_recovery import _verify_rolled_back_on_disk
    from superbrain.ports.os import OsAdapters, PermissionProblem

    if case == "restore_pinned_requires_guard_and_verified_id_zero_writes":
        writes: list[str] = []

        class _UnpinnedOnlyGuard:
            def secure_directory(self, path: Path) -> None: ...
            def secure_file(self, path: Path) -> None: ...
            def problems(self, root: Path) -> list[PermissionProblem]: return []
            def object_problems(self, path: Path) -> list[PermissionProblem]: return []
            def check_ancestors(self, path: Path) -> list[PermissionProblem]: return []
            def file_mode(self, path: Path) -> int | None: return None
            def restore_file_mode(self, path: Path, mode: int | None) -> None:
                writes.append(f"mode:{path}:{mode}")
            def file_acl(self, path: Path) -> str | None: return None
            def restore_file_acl(self, path: Path, acl: str | None) -> None:
                writes.append(f"acl:{path}:{acl}")

        unpinned_os = OsAdapters(
            paths=e2e.os_.paths,
            permissions=cast(Any, _UnpinnedOnlyGuard()),
            publisher=e2e.os_.publisher,
            locks=e2e.os_.locks,
            clock=e2e.os_.clock,
            traits=e2e.os_.traits,
            monotonic=e2e.os_.monotonic,
            physical=e2e.os_.physical,
        )
        tgt = e2e.checkout / "r56_pin_req.md"
        with pytest.raises(BrainError) as exc_cap_m:
            restore_pinned_target_permissions(
                unpinned_os,
                tgt,
                mode=0o640,
                acl=None,
                expected_physical_id="dev:1:ino:2",
                expected_parent_id="dev:1:ino:1",
            )
        assert exc_cap_m.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        with pytest.raises(BrainError) as exc_cap_a:
            restore_pinned_target_permissions(
                unpinned_os,
                tgt,
                mode=None,
                acl="D:P(A;;FA;;;WD)",
                expected_physical_id="winvol:1:winid:2",
                expected_parent_id="winvol:1:winid:1",
            )
        assert exc_cap_a.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        real_pinned_mode = e2e.os_.permissions.restore_file_mode
        real_pinned_acl = e2e.os_.permissions.restore_file_acl
        pinned_writes: list[str] = []

        def _spy_pinned_mode(path: Path, mode: int | None) -> None:
            pinned_writes.append(f"mode:{path}:{mode}")
            real_pinned_mode(path, mode)

        def _spy_pinned_acl(path: Path, acl: str | None) -> None:
            pinned_writes.append(f"acl:{path}:{acl}")
            real_pinned_acl(path, acl)

        monkeypatch.setattr(e2e.os_.permissions, "restore_file_mode", _spy_pinned_mode)
        monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _spy_pinned_acl)
        with pytest.raises(BrainError) as exc_missing_mode_id:
            restore_pinned_target_permissions(
                e2e.os_, tgt, mode=0o640, acl=None, expected_physical_id=None, expected_parent_id="winvol:1:winid:1"
            )
        assert exc_missing_mode_id.value.code is ErrorCode.REVISION_CONFLICT
        with pytest.raises(BrainError) as exc_missing_acl_id:
            restore_pinned_target_permissions(
                e2e.os_,
                tgt,
                mode=None,
                acl="D:P(A;;FA;;;WD)",
                expected_physical_id=None,
                expected_parent_id="winvol:1:winid:1",
            )
        assert exc_missing_acl_id.value.code is ErrorCode.REVISION_CONFLICT
        restore_pinned_target_permissions(
            e2e.os_, tgt, mode=None, acl=None, expected_physical_id=None, expected_parent_id=None
        )
        monkeypatch.undo()
        restore_pinned_target_permissions(
            unpinned_os, tgt, mode=None, acl=None, expected_physical_id=None, expected_parent_id=None
        )
        assert writes == []
        assert pinned_writes == []
        return

    store_id = e2e.rt.store.store_id
    fp = e2e.checkout / f"R56_{case}.md"
    fp.write_bytes(b"U0 r56\n")
    if sys.platform == "win32":
        e2e.os_.permissions.secure_file(fp)
        grant(fp, _USERS_SID, _FILE_GENERIC_READ)
    expected_orig_acl = e2e.os_.permissions.file_acl(fp)
    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason=case,
        resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(e2e.checkout, fp.name, b"U1 r56\n", ManagedFormat.RAW, "r1"),),
    )
    orig_u = e2e.proposals.update_journal
    orig_end = e2e.authority.end_recovery_grant

    def _keep_applying(j: ApplyJournal) -> ApplyJournal:
        if j.direction is JournalDirection.APPLY and j.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED:
            return orig_u(
                ApplyJournal(
                    journal_id=j.journal_id,
                    proposal_id=j.proposal_id,
                    direction=j.direction,
                    status=ProposalStatus.APPLYING,
                    grant_id=j.grant_id,
                    staging_dir=j.staging_dir,
                    files=j.files,
                    created_at=j.created_at,
                    updated_at=j.updated_at,
                )
            )
        return orig_u(j)

    def _crash_end(*, grant_id: str, reason: str, final_status: str) -> Any:
        if reason == "journal_closed":
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "stop before ending apply grant")
        return orig_end(grant_id=grant_id, reason=reason, final_status=final_status)

    monkeypatch.setattr(e2e.proposals, "update_journal", _keep_applying)
    monkeypatch.setattr(e2e.authority, "end_recovery_grant", _crash_end)
    with pytest.raises(BrainError):
        e2e.svc.apply_proposal(
            prop.proposal_id,
            approval=_sign_proposal_msg(
                e2e.rt, store_id, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK
            ),
            signer_id=e2e.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
    monkeypatch.undo()
    jid = e2e.svc.get_proposal(prop.proposal_id).active_journal_id or ""
    assert jid
    real_restore_acl = e2e.os_.permissions.restore_file_acl
    paused = [True]

    def _pause_once(path: Path, acl: str | None) -> None:
        if path == fp and paused[0]:
            paused[0] = False
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "pause with rb-hold-0 on disk")
        real_restore_acl(path, acl)

    monkeypatch.setattr(e2e.os_.permissions, "restore_file_acl", _pause_once)
    with pytest.raises(BrainError):
        e2e.svc.rollback_interrupted_journal(jid)
    monkeypatch.undo()

    orig_lstat = os.lstat
    j_cur = e2e.svc.get_journal(jid)
    hold_file = Path(j_cur.files[0].replacement_staging_path or "").parent / "rb-hold-0"
    assert hold_file.exists()

    if case == "lstat_eio_in_verify_rolled_back_on_disk_bubbles_out":
        settled_j = e2e.svc.rollback_interrupted_journal(jid)
        assert settled_j.status is ProposalStatus.ROLLED_BACK

        def _lstat_eio_settled(raw: Any, *args: Any, **kwargs: Any) -> Any:
            if os.path.normcase(os.fspath(raw)) == os.path.normcase(os.fspath(hold_file)):
                raise OSError(errno.EIO, "eio on hold lstat")
            return orig_lstat(raw, *args, **kwargs)

        def _lstat_eloop_settled(raw: Any, *args: Any, **kwargs: Any) -> Any:
            if os.path.normcase(os.fspath(raw)) == os.path.normcase(os.fspath(hold_file)):
                raise OSError(errno.ELOOP, "too many levels of symbolic links")
            return orig_lstat(raw, *args, **kwargs)

        monkeypatch.setattr(os, "lstat", _lstat_eio_settled)
        with pytest.raises(BackupInspectionIoError):
            _verify_rolled_back_on_disk(settled_j, e2e.os_)
        monkeypatch.undo()

        monkeypatch.setattr(os, "lstat", _lstat_eloop_settled)
        assert _verify_rolled_back_on_disk(settled_j, e2e.os_) is False
        monkeypatch.undo()

        assert _verify_rolled_back_on_disk(settled_j, e2e.os_) is True
        return

    # lstat_eio_on_hold_executor_and_parent_propagates_resumable
    real_open_intent = e2e.authority.open_turn_intent
    real_reject_links = e2e.os_.paths.reject_links

    def _run_with_exec_reject_lstat(target_path: Path) -> None:
        in_executor = [False]
        in_reject_links = [False]
        fired = [False]

        def _wrap_open_intent(*args: Any, **kwargs: Any) -> Any:
            res = real_open_intent(*args, **kwargs)
            in_executor[0] = True
            return res

        def _wrap_reject_links(p: Path, *args: Any, **kwargs: Any) -> None:
            in_reject_links[0] = True
            try:
                real_reject_links(p, *args, **kwargs)
            finally:
                in_reject_links[0] = False

        def _lstat_exec_reject_eio(raw: Any, *args: Any, **kwargs: Any) -> Any:
            if (
                in_executor[0]
                and in_reject_links[0]
                and not fired[0]
                and os.path.normcase(os.fspath(raw)) == os.path.normcase(os.fspath(target_path))
            ):
                fired[0] = True
                raise OSError(errno.EIO, f"executor reject_links eio on {target_path}")
            return orig_lstat(raw, *args, **kwargs)

        monkeypatch.setattr(e2e.authority, "open_turn_intent", _wrap_open_intent)
        monkeypatch.setattr(e2e.os_.paths, "reject_links", _wrap_reject_links)
        monkeypatch.setattr(os, "lstat", _lstat_exec_reject_eio)
        with pytest.raises(BackupInspectionIoError):
            e2e.svc.rollback_interrupted_journal(jid)
        monkeypatch.undo()
        assert fired[0] is True
        j_mid_eio = e2e.svc.get_journal(jid)
        assert j_mid_eio.status is ProposalStatus.ROLLING_BACK
        assert j_mid_eio.files[0].phase is FileJournalPhase.REPLACEMENT_PUBLISHED

    _run_with_exec_reject_lstat(hold_file)
    _run_with_exec_reject_lstat(hold_file.parent)

    done = e2e.svc.rollback_interrupted_journal(jid)
    assert done.status is ProposalStatus.ROLLED_BACK
    assert done.files[0].phase is FileJournalPhase.RESTORED
    assert fp.read_bytes() == b"U0 r56\n"
    assert e2e.os_.permissions.file_acl(fp) == expected_orig_acl

    # ELOOP (ancestor/file symlink loop) fails closed as UNSAFE_PATH / False, NOT BackupInspectionIoError.
    from superbrain.application._review_apply_ops import stat_backup_identity, verify_backup_file

    for eloop_target in (hold_file, hold_file.parent):
        def _lstat_eloop(raw: Any, *args: Any, _tgt: Path = eloop_target, **kwargs: Any) -> Any:
            if os.path.normcase(os.fspath(raw)) == os.path.normcase(os.fspath(_tgt)):
                raise OSError(errno.ELOOP, "too many levels of symbolic links")
            return orig_lstat(raw, *args, **kwargs)

        monkeypatch.setattr(os, "lstat", _lstat_eloop)
        with pytest.raises(BrainError) as exc_eloop:
            stat_backup_identity(hold_file, e2e.os_, propagate_io_error=True)
        assert exc_eloop.value.code is ErrorCode.UNSAFE_PATH
        assert not isinstance(exc_eloop.value, BackupInspectionIoError)
        assert (
            verify_backup_file(
                hold_file,
                e2e.os_,
                expected_digest=done.files[0].replacement_digest,
                expected_physical_id=done.files[0].replacement_physical_id,
                propagate_io_error=True,
            )
            is False
        )
        assert _verify_rolled_back_on_disk(done, e2e.os_) is False
        monkeypatch.undo()

    # Real link control: replacing rb-hold-0 with an actual junction/symlink still fails closed.
    link_target = e2e.checkout / f"link_tgt_{case}"
    link_target.mkdir()
    hold_file.unlink()
    if sys.platform == "win32":
        res = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(hold_file), str(link_target)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0
    else:
        hold_file.symlink_to(link_target)
    with pytest.raises(BrainError) as exc_link:
        stat_backup_identity(hold_file, e2e.os_, propagate_io_error=True)
    assert exc_link.value.code is ErrorCode.UNSAFE_PATH
    assert exc_link.value.__cause__ is None
    assert _verify_rolled_back_on_disk(done, e2e.os_) is False
