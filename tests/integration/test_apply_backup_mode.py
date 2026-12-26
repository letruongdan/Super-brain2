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
from tests.support.winacl import before_handle_acl_write, grant, security_sddl, set_only

_POSIX_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes; Windows keeps its ACL behaviour")
_WINDOWS_ONLY = pytest.mark.skipif(sys.platform != "win32", reason="Windows ACLs; POSIX keeps its mode behaviour")

_USER_MODE = 0o640  # not what any umask default would produce, so a restored mode is really the recorded one
_USERS_SID = "S-1-5-32-545"  # BUILTIN\Users
_AUTH_USERS_SID = "S-1-5-11"  # NT AUTHORITY\Authenticated Users
_EVERYONE_SID = "S-1-1-0"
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


def test_a_file_that_cannot_be_secured_is_refused_before_anything_moves(
    e2e: E2ECtx, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Another account's file (Codex's sandbox wrote it, or root): failing later would leave the repo without it."""
    first, theirs = e2e.checkout / "FIRST.md", e2e.checkout / "THEIRS.md"
    first.write_bytes(b"first\n")
    theirs.write_bytes(b"theirs\n")
    targets = tuple(TargetWriteInput(e2e.checkout, p.name, b"new\n", ManagedFormat.RAW, "r") for p in (first, theirs))
    ask = {"owner_id": OWNER, "kind": "bootstrap", "reason": "r", "resources": (RiskResource("c2"),)}
    before = digest_tree(e2e.checkout)

    def _refused(call: Any, *args: Any, **kwargs: Any) -> None:
        with monkeypatch.context() as patch, pytest.raises(BrainError) as err:
            patch.setattr(e2e.os_.permissions, "can_secure", lambda path: path != theirs)
            call(*args, **kwargs)
        assert err.value.code is ErrorCode.INSECURE_PERMISSIONS

    _refused(e2e.svc.create_proposal, **ask, targets=targets)
    prop = e2e.svc.create_proposal(**cast(Any, ask), targets=targets)
    msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    sign: dict[str, Any] = {"approval": msg, "signer_id": e2e.signer.signer_id, "channel": ApprovalChannel.SSH_KEY}
    _refused(e2e.svc.apply_proposal, prop.proposal_id, **sign)
    assert digest_tree(e2e.checkout) == before
    # the approval was not used up: the owner puts the file right and applies the same proposal
    assert e2e.svc.apply_proposal(prop.proposal_id, **sign).status is ProposalStatus.APPLIED
    applied = digest_tree(e2e.checkout)
    _refused(e2e.svc.plan_rollback_targets, prop.proposal_id)
    assert digest_tree(e2e.checkout) == applied != before


@pytest.mark.parametrize("probe", ["can_secure", "can_add_to"])
@pytest.mark.parametrize("ending", ["continue_interrupted_journal", "rollback_interrupted_journal"])
def test_a_stopped_apply_is_not_taken_up_while_a_file_could_not_come_back(
    e2e: E2ECtx, monkeypatch: pytest.MonkeyPatch, probe: str, ending: str  # noqa: F811
) -> None:
    """The rights are asked for at each move, not only when the owner signs: they can change while an apply waits."""
    first, second = e2e.checkout / "FIRST.md", e2e.checkout / "SECOND.md"
    first.write_bytes(b"first\n")
    second.write_bytes(b"second\n")
    targets = tuple(TargetWriteInput(e2e.checkout, p.name, b"new\n", ManagedFormat.RAW, "r") for p in (first, second))
    prop = e2e.svc.create_proposal(
        owner_id=OWNER, kind="bootstrap", reason="r", resources=(RiskResource("c2"),), targets=targets
    )
    msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    publish = e2e.os_.publisher.publish

    def _second_is_open_elsewhere(staging: Path, final: Path) -> None:
        if staging == second:
            raise BrainError(ErrorCode.FILESYSTEM_BUSY, "busy")
        publish(staging, final)

    with monkeypatch.context() as patch, pytest.raises(BrainError):
        patch.setattr(e2e.os_.publisher, "publish", _second_is_open_elsewhere)
        e2e.svc.apply_proposal(
            prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
    stopped = digest_tree(e2e.checkout)
    (journal,) = e2e.proposals.list_incomplete_journals()
    with monkeypatch.context() as patch, pytest.raises(BrainError) as err:
        patch.setattr(e2e.os_.permissions, probe, lambda path, **kwargs: False)
        getattr(e2e.svc, ending)(journal.journal_id)
    assert err.value.code is ErrorCode.INSECURE_PERMISSIONS
    assert digest_tree(e2e.checkout) == stopped
    getattr(e2e.svc, ending)(journal.journal_id)
    done = (b"new\n", b"new\n") if ending.startswith("continue") else (b"first\n", b"second\n")
    assert (first.read_bytes(), second.read_bytes()) == done


@pytest.mark.parametrize("name", ["CLAUDE.md", ".claude/settings.json"])
def test_a_folder_that_takes_no_new_file_is_refused_before_the_approval_is_used(
    e2e: E2ECtx, monkeypatch: pytest.MonkeyPatch, name: str  # noqa: F811
) -> None:
    targets = (TargetWriteInput(e2e.checkout, name, b"{}\n", ManagedFormat.RAW, "r"),)
    prop = e2e.svc.create_proposal(
        owner_id=OWNER, kind="bootstrap", reason="r", resources=(RiskResource("c2"),), targets=targets
    )
    msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    sign: dict[str, Any] = {"approval": msg, "signer_id": e2e.signer.signer_id, "channel": ApprovalChannel.SSH_KEY}
    with monkeypatch.context() as patch, pytest.raises(BrainError) as err:
        needs_a_folder = "/" in name  # and only then: the two rights are given apart
        patch.setattr(
            e2e.os_.permissions, "can_add_to",
            lambda folder, a_folder: (folder, a_folder) != (e2e.checkout, needs_a_folder),
        )
        e2e.svc.apply_proposal(prop.proposal_id, **sign)
    assert err.value.code is ErrorCode.INSECURE_PERMISSIONS
    assert e2e.svc.apply_proposal(prop.proposal_id, **sign).status is ProposalStatus.APPLIED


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


def _is_as_any_new_folder(c: E2ECtx, folder: Path) -> bool:
    """A folder made in a checkout: on Windows it takes its permissions from above, on POSIX it is the owner's."""
    if sys.platform == "win32":
        return not _dacl_snapshot(folder)[1]
    return not c.os_.permissions.object_problems(folder)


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
    new_file = e2e.checkout / "shared" / "new" / "rules" / "NEW.md"

    prop = e2e.svc.create_proposal(
        owner_id=OWNER,
        kind="bootstrap",
        reason="windows clean apply and rollback",
        resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "shared/INHERITED.md", b"U1 inherited\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, "EXPLICIT.md", b"U1 explicit\n", ManagedFormat.RAW, "r2"),
            TargetWriteInput(e2e.checkout, "shared/new/rules/NEW.md", b"U1 new\n", ManagedFormat.RAW, "r3"),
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
    assert _dacl_snapshot(inh) == inh_dacl
    assert _dacl_snapshot(exp) == exp_dacl
    for made in (new_file, new_file.parent, new_file.parent.parent):  # as any file or folder made there
        _, protected, aces = _dacl_snapshot(made)
        assert not protected
        assert any(sid == _USERS_SID and flags & _INHERITED_ACE_FLAG for _, flags, _, sid in aces)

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
def test_windows_apply_leaves_a_file_only_its_owner_can_read_that_way(e2e: E2ECtx) -> None:  # noqa: F811
    own = e2e.checkout / "OWN.md"
    own.write_bytes(b"U0 own\n")
    e2e.os_.permissions.secure_file(own)
    own_dacl = _dacl_snapshot(own)
    grant(e2e.checkout, _USERS_SID, _FILE_GENERIC_READ, _INHERITABLE_ACE_FLAGS)

    _apply(e2e, "OWN.md", b"U1 own\n")

    assert own.read_bytes() == b"U1 own\n"
    assert _dacl_snapshot(own) == own_dacl
    assert e2e.os_.permissions.object_problems(own) == []


def _interrupted_apply(
    c: E2ECtx, name: str, *, stop_before: FileJournalPhase | None, narrow_first: bool = False
) -> str:
    """Apply to ``name`` and die before ``stop_before`` is recorded.

    ``None`` dies when the original is moved: before it, or right after it once the user has locked the file.
    """
    prop = c.svc.create_proposal(
        owner_id=OWNER, kind="bootstrap", reason="interrupted", resources=(RiskResource("c2"),),
        targets=(TargetWriteInput(c.checkout, name, b"U1\n", ManagedFormat.RAW, "r1"),),
    )
    msg = _sign(c, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    real_update, real_move = c.proposals.update_journal, c.os_.publisher.publish

    def _update(journal: ApplyJournal) -> ApplyJournal:
        if stop_before is not None and journal.files[0].phase is stop_before:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated stop")
        return real_update(journal)

    def _move(source: Path, final: Path) -> None:
        if stop_before is None and final.name.startswith("bak-"):
            if narrow_first:
                c.os_.permissions.secure_file(source)
                real_move(source, final)
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated stop")
        real_move(source, final)

    with pytest.MonkeyPatch.context() as patch, pytest.raises(BrainError) as err:
        patch.setattr(c.proposals, "update_journal", _update)
        patch.setattr(c.os_.publisher, "publish", _move)
        c.svc.apply_proposal(
            prop.proposal_id, approval=msg, signer_id=c.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
    assert err.value.code is ErrorCode.DEADLINE_EXCEEDED
    journal_id = c.svc.get_proposal(prop.proposal_id).active_journal_id
    assert journal_id is not None
    return journal_id


def _tokens_of_acl_writes(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    import win32security

    from superbrain.adapters.os.physical_fs import win_physical_id_from_handle

    written: list[str] = []

    def _seen(handle: int, *_args: Any) -> None:
        written.append(win_physical_id_from_handle(int(handle), Path("<handle>")).token())

    real_by_path = win32security.SetNamedSecurityInfo

    def _by_path(path: str, *args: Any) -> None:
        identity = os_adapters().physical.stat_physical_identity(Path(path))  # type: ignore[union-attr]
        written.append(identity.token() if identity is not None else path)
        real_by_path(path, *args)

    before_handle_acl_write(monkeypatch, _seen)
    monkeypatch.setattr(win32security, "SetNamedSecurityInfo", _by_path)
    return written


@_WINDOWS_ONLY
@pytest.mark.parametrize("name", ["EXPLICIT.md", "NEW.md"])
def test_windows_continue_leaves_the_permissions_a_user_set_after_the_stop(
    e2e: E2ECtx, monkeypatch: pytest.MonkeyPatch, name: str  # noqa: F811
) -> None:
    _setup_non_owner_targets(e2e)
    target = e2e.checkout / name
    journal_id = _interrupted_apply(e2e, name, stop_before=FileJournalPhase.REPLACEMENT_PUBLISHED)
    assert target.read_bytes() == b"U1\n"
    given = _dacl_snapshot(target)
    e2e.os_.permissions.secure_file(target)
    narrowed = _dacl_snapshot(target)
    assert narrowed != given
    written = _tokens_of_acl_writes(monkeypatch)

    assert e2e.svc.continue_interrupted_journal(journal_id).status is ProposalStatus.APPLIED

    assert _dacl_snapshot(target) == narrowed
    identity = cast(Any, e2e.os_.physical).stat_physical_identity(target)
    assert identity.token() not in written


@_WINDOWS_ONLY
@pytest.mark.parametrize("stop", ["before the move", "right after the move"])
def test_windows_continue_never_gives_an_original_older_permissions(
    e2e: E2ECtx, monkeypatch: pytest.MonkeyPatch, stop: str  # noqa: F811
) -> None:
    """The user locks the file after the journal recorded its permissions; a run that goes on leaves it locked."""
    _, exp = _setup_non_owner_targets(e2e)
    journal_id = _interrupted_apply(e2e, exp.name, stop_before=None, narrow_first=stop == "right after the move")
    if stop == "before the move":
        e2e.os_.permissions.secure_file(exp)
    written = _tokens_of_acl_writes(monkeypatch)

    assert e2e.svc.continue_interrupted_journal(journal_id).status is ProposalStatus.APPLIED

    assert exp.read_bytes() == b"U1\n"
    assert e2e.os_.permissions.object_problems(exp) == []
    identity = cast(Any, e2e.os_.physical).stat_physical_identity(exp)
    assert identity.token() not in written


@_WINDOWS_ONLY
def test_windows_apply_leaves_a_file_locked_that_the_user_locks_while_it_runs(
    e2e: E2ECtx, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    inh, exp = _setup_non_owner_targets(e2e)
    inh_dacl = _dacl_snapshot(inh)
    real_move = e2e.os_.publisher.publish

    def _lock_the_next_one(source: Path, final: Path) -> None:
        if final.name == "bak-0":
            e2e.os_.permissions.secure_file(exp)
        real_move(source, final)

    monkeypatch.setattr(e2e.os_.publisher, "publish", _lock_the_next_one)
    prop = e2e.svc.create_proposal(
        owner_id=OWNER, kind="bootstrap", reason="locked meanwhile", resources=(RiskResource("c2"),),
        targets=(
            TargetWriteInput(e2e.checkout, "shared/INHERITED.md", b"U1\n", ManagedFormat.RAW, "r1"),
            TargetWriteInput(e2e.checkout, exp.name, b"U1\n", ManagedFormat.RAW, "r2"),
        ),
    )
    msg = _sign(e2e, prop, action=ApprovalAction.APPLY, recovery_scope=RecoveryScope.CONTINUE_OR_ROLLBACK)
    e2e.svc.apply_proposal(
        prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
    )

    assert inh.read_bytes() == exp.read_bytes() == b"U1\n"
    assert _dacl_snapshot(inh) == inh_dacl
    assert e2e.os_.permissions.object_problems(exp) == []


@_WINDOWS_ONLY
def test_windows_new_file_takes_its_own_entries_from_the_staged_file(
    e2e: E2ECtx, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """What stands at the target path is never asked: somebody else's file could be there for a moment."""
    read: list[Path] = []
    real_acl = e2e.os_.permissions.file_acl

    def _acl(path: Path) -> str | None:
        read.append(path)
        return real_acl(path)

    monkeypatch.setattr(e2e.os_.permissions, "file_acl", _acl)
    _apply(e2e, "NEW.md", b"U1\n")
    assert e2e.checkout / "NEW.md" not in read
    assert any(path.name == "rep-0" for path in read)


def test_a_failure_to_lock_the_set_aside_file_does_not_cost_the_user_theirs(
    e2e: E2ECtx, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    target = e2e.checkout / "OPEN.md"
    target.write_bytes(b"U0\n")
    journal_id = _interrupted_apply(e2e, target.name, stop_before=FileJournalPhase.REPLACEMENT_PUBLISHED)
    real_secure = e2e.os_.permissions.secure_file

    def _refuse_the_hold(path: Path) -> None:
        if path.name.startswith("rb-hold-"):
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "refused")
        real_secure(path)

    monkeypatch.setattr(e2e.os_.permissions, "secure_file", _refuse_the_hold)
    with pytest.raises(BrainError):
        e2e.svc.rollback_interrupted_journal(journal_id)
    assert not target.exists()

    assert e2e.svc.rollback_interrupted_journal(journal_id).status is ProposalStatus.ROLLED_BACK

    assert target.read_bytes() == b"U0\n"


def test_a_second_rollback_locks_the_replacement_the_first_one_set_aside(
    e2e: E2ECtx, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    target = e2e.checkout / "OPEN.md"
    target.write_bytes(b"U0\n")
    if sys.platform == "win32":
        grant(target, _USERS_SID, _FILE_GENERIC_READ)
    else:
        target.chmod(0o644)
    journal_id = _interrupted_apply(e2e, target.name, stop_before=FileJournalPhase.REPLACEMENT_PUBLISHED)
    real_secure = e2e.os_.permissions.secure_file

    def _stop_at_hold(path: Path) -> None:
        if path.name.startswith("rb-hold-"):
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "simulated stop")
        real_secure(path)

    monkeypatch.setattr(e2e.os_.permissions, "secure_file", _stop_at_hold)
    with pytest.raises(BrainError):
        e2e.svc.rollback_interrupted_journal(journal_id)
    monkeypatch.undo()
    [hold] = _staging_files(e2e, "rb-hold-")
    assert e2e.os_.permissions.object_problems(hold)

    assert e2e.svc.rollback_interrupted_journal(journal_id).status is ProposalStatus.ROLLED_BACK

    assert target.read_bytes() == b"U0\n"
    assert e2e.os_.permissions.object_problems(hold) == []
    assert _data_root_problems(e2e) == []


@_WINDOWS_ONLY
@pytest.mark.parametrize("old_folder_passes_on", [True, False])
def test_windows_a_file_moved_in_from_a_private_folder_stays_private(
    e2e: E2ECtx, old_folder_passes_on: bool  # noqa: F811
) -> None:
    """A moved file keeps its entries, inherited or not; writing them back must not add the new folder's."""
    private = e2e.checkout / "private"
    private.mkdir()
    if old_folder_passes_on:
        e2e.os_.permissions.secure_directory(private)
    else:
        set_only(private, 0x1F01FF)  # nothing to pass on: the file gets its maker's default entries
    born = private / "MOVED.md"
    born.write_bytes(b"U0\n")
    shared = e2e.checkout / "shared"
    shared.mkdir()
    grant(shared, _USERS_SID, _FILE_GENERIC_READ, _INHERITABLE_ACE_FLAGS)
    moved = shared / "MOVED.md"
    born.rename(moved)
    sddl, dacl = security_sddl(moved), _dacl_snapshot(moved)
    assert not dacl[1] and all(bool(flags & _INHERITED_ACE_FLAG) is old_folder_passes_on for _, flags, _, _ in dacl[2])
    assert not any(sid == _USERS_SID for _, _, _, sid in dacl[2])

    proposal_id = _apply(e2e, "shared/MOVED.md", b"U1\n")
    assert moved.read_bytes() == b"U1\n"
    assert (security_sddl(moved), _dacl_snapshot(moved)) == (sddl, dacl)

    plan = e2e.svc.plan_rollback_targets(proposal_id)
    msg = _sign(
        e2e, e2e.svc.get_proposal(proposal_id), action=ApprovalAction.ROLLBACK,
        recovery_scope=RecoveryScope.ROLLBACK, target_files=plan.target_files, resource_digests=plan.resource_digests,
    )
    e2e.svc.rollback_applied_proposal(
        proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY, plan=plan
    )
    assert moved.read_bytes() == b"U0\n"
    assert (security_sddl(moved), _dacl_snapshot(moved)) == (sddl, dacl)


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
    assert _dacl_snapshot(inh) == inh_dacl
    assert _dacl_snapshot(exp) == exp_dacl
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
    assert _dacl_sddl(cond) == orig_dacl_sddl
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
    assert _dacl_snapshot(mcp) == pre_dacl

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

    grant(mcp, _EVERYONE_SID, _FILE_GENERIC_READ)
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

    grant(mcp, _EVERYONE_SID, _FILE_GENERIC_READ)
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
        assert read_schema_info(dr_k.store_db) == SchemaInfo(17, 17, store_id)
        assert read_schema_info(dr_k.policy_db) == SchemaInfo(14, 14, store_id)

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
        real_stat = cast(Any, e2e.os_.physical).stat_physical_identity

        def _fault_tgt_acl(p: Path) -> Any:
            if Path(p) == tgt:
                acl_calls[0] += 1
                if acl_calls[0] >= 2:
                    raise BrainError(ErrorCode.IO_ERROR, f"acl probe io error on {p}")
            return real_file_acl(p)

        def _fault_posix_stat(p: Path) -> Any:
            if Path(p) == tgt:
                acl_calls[0] += 1
                if acl_calls[0] >= 2:
                    raise BrainError(ErrorCode.IO_ERROR, f"stat probe io error on {p}")
            return real_stat(p)

        if sys.platform == "win32":
            monkeypatch.setattr(e2e.os_.permissions, "file_acl", _fault_tgt_acl)
        else:
            monkeypatch.setattr(e2e.os_.physical, "stat_physical_identity", _fault_posix_stat)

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

        def _spy_set_named(*args: Any, **kwargs: Any) -> Any:
            acl_write_by_path.append(args[0])
            return orig_set_named(*args, **kwargs)

        def _spy_set_handle(*args: Any, **kwargs: Any) -> None:
            acl_write_by_handle.append(args[0])

        monkeypatch.setattr(win32security, "SetNamedSecurityInfo", _spy_set_named)
        before_handle_acl_write(monkeypatch, _spy_set_handle)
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
        "continue_apply_missing_nested_parents_swap_once_made",
        "continue_apply_missing_nested_parents_leaves_their_permissions",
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

        def _spy_set_named(*args: Any, **kwargs: Any) -> Any:
            acl_write_by_path.append(args[0])
            return orig_set_named(*args, **kwargs)

        def _spy_set_handle(*args: Any, **kwargs: Any) -> None:
            h = int(args[0])
            acl_write_by_handle.append(args[0])
            acl_write_handle_tokens.append(win_physical_id_from_handle(h, Path("<handle>")).token())

        monkeypatch.setattr(win32security, "SetNamedSecurityInfo", _spy_set_named)
        before_handle_acl_write(monkeypatch, _spy_set_handle)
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

    real_ensure_dir = cast(Any, e2e.os_.physical).ensure_dir_on_volume

    def _swap_once_made(path: Path, **kwargs: Any) -> Any:
        made = real_ensure_dir(path, **kwargs)
        if path == swap_target and case == "continue_apply_missing_nested_parents_swap_once_made":
            swapped[0] = True
            acl_write_by_path.clear()
            acl_write_by_handle.clear()
            swap_target.rename(aside_dir)
            victim_dir.rename(swap_target)
        return made

    monkeypatch.setattr(e2e.os_.physical, "ensure_dir_on_volume", _swap_once_made)

    if case == "continue_apply_missing_nested_parents_leaves_their_permissions":
        e2e.svc.apply_proposal(
            prop.proposal_id, approval=msg, signer_id=e2e.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
        monkeypatch.undo()
        assert (e2e.checkout / nested_rel).read_bytes() == b'{"ok": true}\n'
        parent_path_writes = [
            p for p in acl_write_by_path if Path(p).resolve() in (nested_parent.resolve(), swap_target.resolve())
        ]
        assert not parent_path_writes, f"ensure_parent_dirs must not write ACL by path: {parent_path_writes}"
        nested_parent_id = real_stat(nested_parent)
        swap_target_id = real_stat(swap_target)
        assert nested_parent_id is not None and swap_target_id is not None
        made = {nested_parent_id.token(), swap_target_id.token()}
        assert made & set(acl_write_handle_tokens) == (set() if sys.platform == "win32" else made)
        assert _is_as_any_new_folder(e2e, nested_parent) and _is_as_any_new_folder(e2e, swap_target)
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

        def _spy_named(*args: Any, **kwargs: Any) -> Any:
            acl_write_by_path.append(args[0])
            return orig_set_named(*args, **kwargs)

        def _spy_handle(*args: Any, **kwargs: Any) -> None:
            acl_write_by_handle.append(args[0])

        monkeypatch.setattr(win32security, "SetNamedSecurityInfo", _spy_named)
        before_handle_acl_write(monkeypatch, _spy_handle)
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

        def _spy_named_r29(*a: Any, **kw: Any) -> Any:
            acl_write_by_path.append(a[0])
            return orig_set_named(*a, **kw)

        def _spy_handle_r29(*a: Any, **kw: Any) -> None:
            acl_write_by_handle.append(a[0])

        monkeypatch.setattr(win32security, "SetNamedSecurityInfo", _spy_named_r29)
        before_handle_acl_write(monkeypatch, _spy_handle_r29)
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

        def _spy_named(*a: Any, **kw: Any) -> Any:
            acl_write_by_path.append(a[0])
            return orig_set_named(*a, **kw)

        def _spy_handle(*a: Any, **kw: Any) -> None:
            acl_write_by_handle.append(a[0])

        monkeypatch.setattr(win32security, "SetNamedSecurityInfo", _spy_named)
        before_handle_acl_write(monkeypatch, _spy_handle)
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
        "same_vol_aba_insecure_parent_app",
        "same_vol_aba_insecure_parent_adapter",
        "cross_vol_aba_insecure_parent_adapter",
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

    if case == "cross_vol_aba_insecure_parent_adapter":
        box = e2e.checkout.parent / "r32_xv_aba"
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
            select_apply_staging_dir(troot_a, e2e.root, "jr32-xv-adp", OWNER, e2e.os_)
        monkeypatch.undo()
        assert aba_calls[0] >= 2
        assert exc_xv_aba.value.code is ErrorCode.UNSAFE_PATH
        assert not any(p.name.startswith(".ensemble-brain-apply-") for p in pa_a.iterdir())
        assert not any(p.name.startswith(".ensemble-brain-apply-") for p in pa_b.iterdir())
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
    for d in (app_sv, adp_sv, app_xv, adp_xv):
        assert not e2e.os_.permissions.object_problems(d)
    assert _is_as_any_new_folder(e2e, pos_nested)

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

        def _spy_handle(*args: Any, **kwargs: Any) -> None:
            if in_restore_acl[0]:
                set_handle_in_restore[0] += 1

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
        before_handle_acl_write(monkeypatch, _spy_handle)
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

    def _spy_handle_pos(*args: Any, **kwargs: Any) -> None:
        if in_pos_restore[0]:
            handle_writes[0] += 1

    def _wrap_pos_acl(path: Path, acl: str | None) -> None:
        in_pos_restore[0] = path in (fp_a, fp_i)
        try:
            real_restore_acl(path, acl)
        finally:
            in_pos_restore[0] = False

    monkeypatch.setattr(win32security, "SetNamedSecurityInfo", _spy_named_pos)
    before_handle_acl_write(monkeypatch, _spy_handle_pos)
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

                def _spy_set(*args: Any, **kwargs: Any) -> None:
                    calls[0] += 1

                before_handle_acl_write(monkeypatch, _spy_set)
                with pytest.raises(BrainError) as exc:
                    win_pinned_restore_file_acl(fp, target_acl, fid.token(), "winvol:wrong:winid:parent")
                monkeypatch.undo()
                assert exc.value.code is ErrorCode.REVISION_CONFLICT
                assert calls[0] == 0
                assert guard.file_acl(fp) == orig_acl
                return

            move_blocked = [False]
            dir_rename_blocked = [False]

            def _probe_move_before_set(*args: Any, **kwargs: Any) -> None:
                try:
                    os.replace(fp, other_dir / fp.name)
                except PermissionError:
                    move_blocked[0] = True
                try:
                    os.rename(sub, tmp_path / "renamed_parent")
                except PermissionError:
                    dir_rename_blocked[0] = True

            before_handle_acl_write(monkeypatch, _probe_move_before_set)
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
