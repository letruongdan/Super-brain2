"""Second half of test_apply_backup_mode.py, split out for shard balance (whole files are the gate's unit)."""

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
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, cast

import pytest

from superbrain.adapters.harness_config.json_keys import merge_json_keys
from superbrain.adapters.harness_config.merger import SharedConfigMergerAdapter
from superbrain.adapters.os import os_adapters
from superbrain.application._privacy_canary import KernelPrivacyScanner
from superbrain.application._review_apply_rollback import run_applied_rollback_entries
from superbrain.application._review_apply_rollback_int import execute_interrupted_rollback
from superbrain.application.journal_recovery import reconcile_and_classify_journals
from superbrain.application.review_apply import ReviewApplyService, TargetWriteInput
from superbrain.composition.kernel_projections import kernel_store_extensions
from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RecoveryScope,
    RiskResource,
)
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
from superbrain.ports.os import NoReplacePublisher
from superbrain.ports.proposals import RollbackPlan
from superbrain.storage import _proposal_schema
from superbrain.storage._proposal_codec import decode_journal, encode_journal
from superbrain.storage.backup import create_policy_backup, create_store_backup
from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS
from superbrain.storage.kinds import EntryKind
from superbrain.storage.layout import DataRoot
from superbrain.storage.migrate import migrate_database
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.proposals import PolicyApplyAuthority, StoreProposalAdapter
from superbrain.storage.restore import restore_store
from superbrain.storage.runtime import open_runtime
from superbrain.storage.schema import code_version
from superbrain.storage.writer import acquire_writer_unbumped
from tests.integration.test_apply_backup_mode import (
    _AUTH_USERS_SID,
    _FILE_GENERIC_READ,
    _POSIX_ONLY,
    _USER_MODE,
    _USERS_SID,
    _WINDOWS_ONLY,
    _apply,
    _apply_json_slice_and_customize_live,
    _dacl_snapshot,
    _data_root_problems,
    _install_acl_write_spies_r30,
    _is_as_any_new_folder,
    _mode,
    _pending_nonce_count,
    _policy_trust_generation,
    _r18_seed_hardened_planned,
    _r18_swap_same_bytes,
    _setup_non_owner_targets,
    _setup_slice_json_target,
    _sign_proposal_msg,
    _sign_restore_payload,
    _sign_restore_payloads,
    _stage_interrupted_finish_revert_hardlink,
    _staging_files,
    _strip_legacy_acl_fields,
)
from tests.integration.test_apply_journal_e2e import OWNER, E2ECtx, _sign, _ssh_enrollment, e2e  # noqa: F401
from tests.integration.test_doctor_jobs import _ssh_signer_key
from tests.storage.test_outbox_r10_ack_durability import _repo_root_with_36bf08d9
from tests.support.clock import FakeClock
from tests.support.fs import digest_tree
from tests.support.inc2_fixture import open_kernel_job_runtime, reopen_kernel_job_runtime
from tests.support.winacl import before_handle_acl_write, grant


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
    assert code_version(KERNEL_STORE_MIGRATIONS) == 17
    assert code_version(KERNEL_POLICY_MIGRATIONS) == 14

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
        shift_on_mkdir_dir = troot / "r27_p1"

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
    assert _is_as_any_new_folder(e2e, pos_nested)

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
    assert _is_as_any_new_folder(e2e, app_nested)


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

            def _swap_after_check(
                p: Path,
                *,
                checked: Any,
                tr: Path = troot,
                src: Path = pa,
                dst_mv: Path = pa_moved,
                dst_dc: Path = pa_decoy,
                sw_flag: list[bool] = swapped,
                use_adapter: bool = use_adapter,
                calls: list[int] = [0],  # noqa: B006
                **kwargs: Any,
            ) -> Any:
                res = checked(p, **kwargs)
                calls[0] += p == tr
                if p == tr and not sw_flag[0] and calls[0] >= (1 if use_adapter else 2):
                    sw_flag[0] = True
                    src.rename(dst_mv)
                    dst_dc.rename(src)
                return res

            monkeypatch.setattr(real_phys, "same_volume", _cross_same_vol)
            # The app does not check who else may change the folders of a checkout, so there the swap follows the
            # link check instead: the second one, made after the identities were read.
            guard, name = (e2e.os_.permissions, "check_ancestors") if use_adapter else (e2e.os_.paths, "reject_links")
            monkeypatch.setattr(guard, name, partial(_swap_after_check, checked=getattr(guard, name)))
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
    for d in (app_sv, adp_sv, app_xv, adp_xv):
        assert not e2e.os_.permissions.object_problems(d)
    assert _is_as_any_new_folder(e2e, p_from_root) and _is_as_any_new_folder(e2e, p_from_existing)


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
        "app_ensure_parent_dirs_aba_swap_during_post_harden_object_problems",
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

    if case == "app_ensure_parent_dirs_aba_swap_during_post_harden_object_problems":
        if sys.platform == "win32":
            pytest.skip("on Windows a folder made in a checkout inherits, so there is no hardening to follow")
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
                    return real_obj_problems(p)
                finally:
                    troot.rename(decoy_troot)
                    swap_tmp.rename(troot)
            return real_obj_problems(p)

        monkeypatch.setattr(e2e.os_.permissions, "object_problems", _swap_troot_post_harden)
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

        in_repo = () if sys.platform == "win32" else (p1, p2)  # there they inherit and are not hardened
        for target in (base, st_app, st_adp, *in_repo):
            ca_post = [
                (c, par) for k, path, ex, c, par in observed_pins if k == "check_ancestors" and path == target and ex
            ]
            op_post = [
                (c, par) for k, path, ex, c, par in observed_pins if k == "object_problems" and path == target and ex
            ]
            in_checkout = target in (p1, p2)  # there nobody asks who else may change the folders above
            assert (bool(ca_post) is not in_checkout) and all(c and p for c, p in ca_post), f"{target}: {ca_post}"
            assert op_post and all(c and p for c, p in op_post), f"object_problems pin missing: {op_post}"

        for flow_name, target, parent_path, par_id, tgt_id in (
            ("app", base, data, data_id, base_id),
            ("app", st_app, base, base_id, st_app_id),
            ("adapter", base, data, data_id, base_id),
            ("adapter", st_adp, base, base_id, st_adp_id),
            ("ep", p1, troot, troot_id, p1_id),
            ("ep", p2, p1, p1_id, p2_id),
        ):
            if flow_name == "ep" and not in_repo:
                continue
            ev_list = events_by_flow[flow_name]
            sec_indices = [i for i, ev in enumerate(ev_list) if ev == ("secure_done", target)]
            assert sec_indices, f"missing secure_done for {flow_name}:{target}"
            sec_idx = sec_indices[-1]
            ca_ev = ("pin_read", "check_ancestors", target, True, parent_path, par_id.token())
            op_ev = ("pin_read", "object_problems", target, True, target, tgt_id.token())
            assert flow_name == "ep" or any(i > sec_idx and ev == ca_ev for i, ev in enumerate(ev_list)), (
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
    for d in (st_app, st_adp):
        assert d.is_dir()
        assert not e2e.os_.permissions.object_problems(d)
    assert _is_as_any_new_folder(e2e, pos_troot / "p1") and _is_as_any_new_folder(e2e, pos_p2)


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
