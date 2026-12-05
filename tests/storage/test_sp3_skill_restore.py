"""SP3-2 storage & restore tests: store v12, policy v9, skill pins, DR locks, revocations & fences.

Requirement sources:
- docs/design/sp3-restore-and-crash-matrix.md (R1-R7, restoring.store.after_pin_loss_stage)
- docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (§8.6-8.11, §20 cases 83, 84, 96)
"""

from __future__ import annotations

import base64
import datetime as dt
import shutil
import struct
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from superbrain.adapters.os import os_adapters
from superbrain.composition.kernel_projections import kernel_store_extensions
from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RecoveryScope,
    SignerEnrollment,
    classify_policy_change_risk,
    policy_change_subject_id,
)
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.faults import KNOWN_CRASHPOINTS
from superbrain.core.kernel import (
    ArtifactSendSpec,
    ResourceDigest,
    SkillRef,
    SkillScope,
    SkillSource,
    SkillStatus,
    compute_skill_closure_digest,
)
from superbrain.storage.backup import create_policy_backup, create_store_backup
from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS
from superbrain.storage.migrate import migrate_database
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.restore import restore_policy, restore_store
from superbrain.storage.runtime import admit_existing_pair, open_runtime
from superbrain.storage.schema import code_version
from superbrain.storage.send_attempts import KernelSendAttemptStore
from tests.storage.conftest import maintenance_lease
from tests.support.clock import FakeClock
from tests.support.inc2_fixture import open_kernel_job_runtime
from tests.support.inc2_transport import register_workspace_direct
from tests.support.kernel_auth import seed_principal_and_credential


def _skill_payload(body: str) -> tuple[bytes, str]:
    raw = body.encode("utf-8")
    digest, _ = compute_skill_closure_digest(skill_md_bytes=raw, resources=())
    return raw, digest


def _enroll_ssh_signer(policy: PolicyStore, *, owner_id: str) -> str:
    raw = Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", len(raw)) + raw
    enr = SignerEnrollment(
        owner_id=owner_id,
        channel=ApprovalChannel.SSH_KEY,
        public_key="ssh-ed25519 " + base64.b64encode(blob).decode("ascii") + " sp32@devbox",
    )
    signer = policy.enroll_first_signer(enr)
    return signer.signer_id


def test_store_v12_and_policy_v9_migration_and_version_fences(trusted_tmp: Path) -> None:
    assert code_version(KERNEL_STORE_MIGRATIONS) == 12
    assert code_version(KERNEL_POLICY_MIGRATIONS) == 9
    assert "restoring.store.after_pin_loss_stage" in KNOWN_CRASHPOINTS

    clock = FakeClock(dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    root_path = trusted_tmp / "migrate-11-8"
    handlers, kinds = kernel_store_extensions()
    rt_old = open_runtime(
        root_path,
        adapters,
        handlers=handlers,
        kinds=kinds,
        store_migrations=KERNEL_STORE_MIGRATIONS[:11],
        policy_migrations=KERNEL_POLICY_MIGRATIONS[:8],
    )
    store_id = rt_old.store.store_id
    store_bkp = create_store_backup(rt_old.store, adapters, clock.now())
    pol_bkp_v8 = create_policy_backup(rt_old.policy, adapters, clock.now())
    _ = pol_bkp_v8
    rt_old.close()

    with maintenance_lease(root_path, adapters) as (root, lease):
        rep_pol = migrate_database(
            root,
            lease,
            adapters,
            target="policy",
            migrations=KERNEL_POLICY_MIGRATIONS,
            now=clock.now(),
        )
        assert rep_pol.from_version == 8 and rep_pol.to_version == 9

        pol = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        create_policy_backup(pol, adapters, clock.now())
        pol.close()

        rep_store = migrate_database(
            root,
            lease,
            adapters,
            target="store",
            migrations=KERNEL_STORE_MIGRATIONS,
            now=clock.now(),
        )
        assert rep_store.from_version == 11 and rep_store.to_version == 12

    # Pre-v12 / pre-v9 binaries cannot admit the upgraded pair.
    with pytest.raises(BrainError) as exc_old_store:
        adm = admit_existing_pair(
            root_path,
            store_id,
            adapters,
            purpose="serve",
            store_migrations=KERNEL_STORE_MIGRATIONS[:11],
            policy_migrations=KERNEL_POLICY_MIGRATIONS,
        )
        adm.release()
    assert exc_old_store.value.code is ErrorCode.UNSUPPORTED_VERSION

    with pytest.raises(BrainError) as exc_old_pol:
        adm = admit_existing_pair(
            root_path,
            store_id,
            adapters,
            purpose="serve",
            store_migrations=KERNEL_STORE_MIGRATIONS,
            policy_migrations=KERNEL_POLICY_MIGRATIONS[:8],
        )
        adm.release()
    assert exc_old_pol.value.code is ErrorCode.UNSUPPORTED_VERSION

    # Cross-store restore fences reject older binaries before mutating stage/live.
    with maintenance_lease(root_path, adapters) as (root, lease):
        pol = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            with pytest.raises(BrainError) as exc_rf_store:
                restore_store(
                    root,
                    lease,
                    adapters,
                    store_bkp,
                    pol,
                    now=clock.now(),
                    migrations=KERNEL_STORE_MIGRATIONS[:11],
                )
            assert exc_rf_store.value.code is ErrorCode.UNSUPPORTED_VERSION
        finally:
            pol.close()

        with pytest.raises(BrainError) as exc_rf_pol:
            restore_policy(
                root,
                lease,
                adapters,
                pol_bkp_v8,
                store_id=store_id,
                now=clock.now(),
                migrations=KERNEL_POLICY_MIGRATIONS[:8],
            )
        assert exc_rf_pol.value.code is ErrorCode.UNSUPPORTED_VERSION


def test_skill_pins_restore_without_live_db_and_loss_lifecycle_and_epoch_aliasing(trusted_tmp: Path) -> None:
    from superbrain.storage.skills import SkillStore

    clock = FakeClock(dt.datetime(2026, 12, 1, 10, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    root_path = trusted_tmp / "skill-pin-restore"
    rt = open_kernel_job_runtime(root_path, adapters, role="sp32-pin")
    try:
        prin = seed_principal_and_credential(
            rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m1"
        ).principal
        ws = register_workspace_direct(rt, clock, prin, alias="ws-pin", checkout_dir=trusted_tmp / "chk-pin")
        rt.store.reconcile_policy()

        skills = SkillStore(rt.store, rt.policy)
        s1_bytes, s1_dig = _skill_payload("---\nname: git-hygiene\n---\n# r1")
        ref1 = SkillRef(skill_id="skill-1", revision_epoch=0, revision=1, digest=s1_dig)
        skills.create_and_activate_revision(
            ref=ref1,
            family_id="fam-git",
            variant_key="default",
            owner_id="dan",
            scope=SkillScope.PROJECT,
            repo_key=ws.repo_id,
            source=SkillSource.AGENT_REPORTED,
            title="Git Hygiene",
            l0_summary="Keep commits clean",
            skill_md_bytes=s1_bytes,
            resources=(),
            tags=("git",),
            capabilities=("vcs",),
            principal_id=prin.principal_id,
            approval_id="apr-r1",
            now=clock.now(),
        )
        skills.pin_family(
            repo_id=ws.repo_id,
            family_id="fam-git",
            ref=ref1,
            owner_id="dan",
            scope=SkillScope.PROJECT,
            repo_key=ws.repo_id,
            variant_key="default",
            principal_id=prin.principal_id,
            now=clock.now(),
        )
        clock.advance(dt.timedelta(seconds=5))
        bkp_a = create_store_backup(rt.store, adapters, clock.now())
    finally:
        rt.close()

    # Advance live store to r5 on another family + pin it, then lose it when restoring A.
    rt2 = open_kernel_job_runtime(root_path, adapters, role="sp32-pin")
    try:
        skills2 = SkillStore(rt2.store, rt2.policy)
        x_bytes, x_dig = _skill_payload("---\nname: new-skill\n---\n# r5")
        ref_x = SkillRef(skill_id="skill-x", revision_epoch=0, revision=5, digest=x_dig)
        skills2.create_and_activate_revision(
            ref=ref_x,
            family_id="fam-x",
            variant_key="default",
            owner_id="dan",
            scope=SkillScope.PROJECT,
            repo_key=ws.repo_id,
            source=SkillSource.AGENT_REPORTED,
            title="New Skill X",
            l0_summary="Added after backup A",
            skill_md_bytes=x_bytes,
            resources=(),
            tags=("new",),
            capabilities=("test",),
            principal_id=prin.principal_id,
            approval_id="apr-rx",
            now=clock.now(),
        )
        skills2.pin_family(
            repo_id=ws.repo_id,
            family_id="fam-x",
            ref=ref_x,
            owner_id="dan",
            scope=SkillScope.PROJECT,
            repo_key=ws.repo_id,
            variant_key="default",
            principal_id=prin.principal_id,
            now=clock.now(),
        )
    finally:
        rt2.close()

    # R1: Restoring when live store/ directory is gone wipes staged pins & pin_losses (clean unpinned).
    no_live_root = trusted_tmp / "no-live-restore"
    shutil.copytree(root_path, no_live_root)
    shutil.rmtree(no_live_root / "store")
    with maintenance_lease(no_live_root, adapters) as (root_nl, lease_nl):
        pol_nl = PolicyStore.open(root_nl, lease_nl, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(
                root_nl, lease_nl, adapters, bkp_a, pol_nl, now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS
            )
        finally:
            pol_nl.close()
    rt_nl = open_kernel_job_runtime(no_live_root, adapters, role="sp32-nl")
    try:
        skills_nl = SkillStore(rt_nl.store, rt_nl.policy)
        assert skills_nl.list_pins(repo_id=ws.repo_id) == ()
        assert skills_nl.list_pin_losses(repo_id=ws.repo_id, include_resolved=True) == ()
    finally:
        rt_nl.close()

    # R2: Restoring A with live DB intact keeps r1 pinned & flags ref_x as skill_pin_lost.
    with maintenance_lease(root_path, adapters) as (root, lease):
        pol = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(root, lease, adapters, bkp_a, pol, now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
        finally:
            pol.close()

    # Repeated restore deduplicates by composite key without duplicate rows.
    with maintenance_lease(root_path, adapters) as (root, lease):
        pol = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(root, lease, adapters, bkp_a, pol, now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
        finally:
            pol.close()

    rt3 = open_kernel_job_runtime(root_path, adapters, role="sp32-after-r")
    try:
        skills3 = SkillStore(rt3.store, rt3.policy)
        pins3 = skills3.list_pins(repo_id=ws.repo_id)
        assert len(pins3) == 1
        assert pins3[0].ref == ref1
        losses3 = skills3.list_pin_losses(repo_id=ws.repo_id)
        assert len(losses3) == 1
        assert losses3[0].family_id == "fam-x"
        assert losses3[0].lost_ref == ref_x
        assert skills3.get_status_by_ref(ref1) is SkillStatus.ACTIVE
        assert skills3.get_status_by_ref(ref_x) is None

        # Commit Y@(new_epoch, revision=5, digest=x_dig): lost X@(0, 5, x_dig) MUST STILL be not_found!
        restore_ep = skills3.current_restore_epoch()
        assert restore_ep >= 1
        ref_y = SkillRef(skill_id="skill-y", revision_epoch=restore_ep, revision=5, digest=x_dig)
        skills3.create_and_activate_revision(
            ref=ref_y,
            family_id="fam-y",
            variant_key="default",
            owner_id="dan",
            scope=SkillScope.PROJECT,
            repo_key=ws.repo_id,
            source=SkillSource.AGENT_REPORTED,
            title="New Skill Y",
            l0_summary="Same bytes different skill/epoch",
            skill_md_bytes=x_bytes,
            resources=(),
            tags=("y",),
            capabilities=("test",),
            principal_id=prin.principal_id,
            approval_id="apr-ry",
            now=clock.now(),
        )
        assert skills3.get_status_by_ref(ref_y) is SkillStatus.ACTIVE
        assert skills3.get_status_by_ref(ref_x) is None

        # R3: Resolve pin loss & verify subsequent restore does not resurrect it.
        skills3.resolve_pin_loss(
            repo_id=ws.repo_id,
            family_id="fam-x",
            lost_ref=ref_x,
            principal_id=prin.principal_id,
            now=clock.now(),
        )
        assert skills3.list_pin_losses(repo_id=ws.repo_id) == ()
    finally:
        rt3.close()

    with maintenance_lease(root_path, adapters) as (root, lease):
        pol = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(root, lease, adapters, bkp_a, pol, now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
        finally:
            pol.close()

    rt4 = open_kernel_job_runtime(root_path, adapters, role="sp32-no-resurrect")
    try:
        skills4 = SkillStore(rt4.store, rt4.policy)
        assert skills4.list_pin_losses(repo_id=ws.repo_id) == ()
    finally:
        rt4.close()


def test_skill_revocations_and_dr_lock_reconcile_across_restore_orders(trusted_tmp: Path) -> None:
    from superbrain.storage.skills import (
        SkillStore,
        compute_skill_reconcile_manifest_digest,
        is_skill_serving_blocked_by_dr_lock,
    )

    clock = FakeClock(dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    root_path = trusted_tmp / "dr-lock-rev"
    rt = open_kernel_job_runtime(root_path, adapters, role="sp32-dr")
    try:
        cred = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m1")
        prin = cred.principal
        ws = register_workspace_direct(rt, clock, prin, alias="ws-dr", checkout_dir=trusted_tmp / "chk-dr")
        rt.store.reconcile_policy()

        signer_id = _enroll_ssh_signer(rt.policy, owner_id="dan")
        skills = SkillStore(rt.store, rt.policy)
        s_bytes, s_dig = _skill_payload("---\nname: revoked-skill\n---\n# body")
        ref_s = SkillRef(skill_id="skill-rev", revision_epoch=0, revision=1, digest=s_dig)
        skills.create_and_activate_revision(
            ref=ref_s,
            family_id="fam-rev",
            variant_key="default",
            owner_id="dan",
            scope=SkillScope.PROJECT,
            repo_key=ws.repo_id,
            source=SkillSource.AGENT_REPORTED,
            title="Revocable Skill",
            l0_summary="Will be revoked",
            skill_md_bytes=s_bytes,
            resources=(),
            tags=("sec",),
            capabilities=("sec",),
            principal_id=prin.principal_id,
            approval_id="apr-rev-act",
            now=clock.now(),
        )
        clock.advance(dt.timedelta(seconds=5))
        pol_early = create_policy_backup(rt.policy, adapters, clock.now())
        clock.advance(dt.timedelta(seconds=5))
        store_early = create_store_backup(rt.store, adapters, clock.now())

        rt.policy.revoke_skill(
            skill_id=ref_s.skill_id,
            revision_epoch=ref_s.revision_epoch,
            revision=ref_s.revision,
            digest=ref_s.digest,
            reason="revoked",
            approval_id="apr-do-revoke",
        )
        assert rt.policy.is_skill_revoked(
            skill_id=ref_s.skill_id,
            revision_epoch=ref_s.revision_epoch,
            revision=ref_s.revision,
            digest=ref_s.digest,
        )
        store_id = rt.store.store_id
    finally:
        rt.close()

    # All restore orders preserve revocation!
    with maintenance_lease(root_path, adapters) as (root, lease):
        pol = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(root, lease, adapters, store_early, pol, now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
            assert pol.is_skill_revoked(
                skill_id=ref_s.skill_id,
                revision_epoch=ref_s.revision_epoch,
                revision=ref_s.revision,
                digest=ref_s.digest,
            )
        finally:
            pol.close()

        restore_policy(
            root, lease, adapters, pol_early, store_id=store_id, now=clock.now(), migrations=KERNEL_POLICY_MIGRATIONS
        )
        pol2 = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            assert pol2.is_skill_revoked(
                skill_id=ref_s.skill_id,
                revision_epoch=ref_s.revision_epoch,
                revision=ref_s.revision,
                digest=ref_s.digest,
            )
            restore_store(root, lease, adapters, store_early, pol2, now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
        finally:
            pol2.close()

    # R5/R6/R7: Corrupt live policy restore locks serving via skill_block_reconcile_locks!
    with maintenance_lease(root_path, adapters) as (root, lease):
        root.policy_db.write_bytes(b"corrupt")
        restore_policy(
            root,
            lease,
            adapters,
            pol_early,
            store_id=store_id,
            now=clock.now(),
            allow_corrupt_live=True,
            migrations=KERNEL_POLICY_MIGRATIONS,
        )

    rt_locked = open_kernel_job_runtime(root_path, adapters, role="sp32-locked")
    try:
        skills_l = SkillStore(rt_locked.store, rt_locked.policy)
        epoch_a = skills_l.current_restore_epoch()
        assert is_skill_serving_blocked_by_dr_lock(rt_locked.policy, epoch_a) is True

        wrong_cov = "sha256:" + ("0" * 64)
        pol_rev = rt_locked.policy.policy_revision()
        trust_gen = rt_locked.policy.trust_generation()
        bad_subj = policy_change_subject_id(
            repo_id_or_global="global",
            base_policy_revision=pol_rev,
            base_trust_generation=trust_gen,
            base_restore_epoch=epoch_a,
            policy_diff_digest=wrong_cov,
        )
        risk = classify_policy_change_risk(
            widens_capture_or_egress=False,
            sets_review_harness_or_command=False,
            reconcile_accounting=False,
            reconcile_skill_blocks=True,
        )
        nonce_bad = rt_locked.policy.issue_nonce(
            action=ApprovalAction.POLICY_CHANGE, subject_id=bad_subj, risk_level=risk
        )
        apr_bad = ApprovalMessage(
            store_id=store_id,
            owner_id="dan",
            trust_generation=trust_gen,
            action=ApprovalAction.POLICY_CHANGE,
            subject_id=bad_subj,
            subject_revision=1,
            resource_digests=(ResourceDigest("policy_diff", wrong_cov),),
            target_files=(),
            risk_level=risk,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.NONE,
            nonce=nonce_bad.nonce,
            expires_at=nonce_bad.expires_at,
        )
        with pytest.raises(BrainError) as exc_cov:
            rt_locked.policy.reconcile_skill_blocks(
                store=rt_locked.store,
                base_policy_revision=pol_rev,
                base_restore_epoch=epoch_a,
                snapshot_coverage_digest=wrong_cov,
                approval=apr_bad,
                signer_id=signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        assert exc_cov.value.code is ErrorCode.REVISION_CONFLICT
        assert is_skill_serving_blocked_by_dr_lock(rt_locked.policy, epoch_a) is True

        all_refs_l = skills_l.list_all_refs()
        assert all_refs_l == (ref_s,)
        full_cov = compute_skill_reconcile_manifest_digest(
            store_refs=all_refs_l,
            reapplied_revocations=(ref_s,),
        )
        good_subj = policy_change_subject_id(
            repo_id_or_global="global",
            base_policy_revision=pol_rev,
            base_trust_generation=trust_gen,
            base_restore_epoch=epoch_a,
            policy_diff_digest=full_cov,
        )
        nonce_ok = rt_locked.policy.issue_nonce(
            action=ApprovalAction.POLICY_CHANGE, subject_id=good_subj, risk_level=risk
        )
        apr_ok = ApprovalMessage(
            store_id=store_id,
            owner_id="dan",
            trust_generation=trust_gen,
            action=ApprovalAction.POLICY_CHANGE,
            subject_id=good_subj,
            subject_revision=1,
            resource_digests=(ResourceDigest("policy_diff", full_cov),),
            target_files=(),
            risk_level=risk,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.NONE,
            nonce=nonce_ok.nonce,
            expires_at=nonce_ok.expires_at,
        )
        # Dispositions missing all refs fail closed with REVISION_CONFLICT
        with pytest.raises(BrainError) as exc_missing_disp:
            rt_locked.policy.reconcile_skill_blocks(
                store=rt_locked.store,
                base_policy_revision=pol_rev,
                base_restore_epoch=epoch_a,
                snapshot_coverage_digest=full_cov,
                approval=apr_ok,
                signer_id=signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        assert exc_missing_disp.value.code is ErrorCode.REVISION_CONFLICT
        assert is_skill_serving_blocked_by_dr_lock(rt_locked.policy, epoch_a) is True

        locks = rt_locked.policy.reconcile_skill_blocks(
            store=rt_locked.store,
            base_policy_revision=pol_rev,
            base_restore_epoch=epoch_a,
            snapshot_coverage_digest=full_cov,
            approval=apr_ok,
            signer_id=signer_id,
            channel=ApprovalChannel.SSH_KEY,
            reapplied_revocations=(ref_s,),
        )
        assert len(locks) >= 1
        assert is_skill_serving_blocked_by_dr_lock(rt_locked.policy, epoch_a) is False
        assert skills_l.get_status_by_ref(ref_s) is SkillStatus.REVOKED
    finally:
        rt_locked.close()

    # Subsequent restore_store moves to snapshot B (new restore_epoch != A_epoch) -> automatically re-locks!
    clock.advance(dt.timedelta(seconds=5))
    with maintenance_lease(root_path, adapters) as (root, lease):
        pol = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(root, lease, adapters, store_early, pol, now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
        finally:
            pol.close()

    rt_b = open_kernel_job_runtime(root_path, adapters, role="sp32-snap-b")
    try:
        skills_b = SkillStore(rt_b.store, rt_b.policy)
        epoch_b = skills_b.current_restore_epoch()
        assert epoch_b > epoch_a
        assert is_skill_serving_blocked_by_dr_lock(rt_b.policy, epoch_b) is True
    finally:
        rt_b.close()


def test_send_attempt_persists_v12_skill_metadata(trusted_tmp: Path) -> None:
    clock = FakeClock(dt.datetime(2026, 12, 1, 14, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    root_path = trusted_tmp / "send-v12"
    rt = open_kernel_job_runtime(root_path, adapters, role="sp32-send")
    try:
        prin = seed_principal_and_credential(
            rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m1"
        ).principal
        register_workspace_direct(rt, clock, prin, alias="ws-send", checkout_dir=trusted_tmp / "chk-send")
        rt.store.reconcile_policy()

        sa_store = KernelSendAttemptStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
        _, sk_dig = _skill_payload("---\nname: send-test\n---\n# body")
        spec = ArtifactSendSpec(
            logical_result_id="res-skill-1",
            principal_id=prin.principal_id,
            task_id="task-skill-1",
            artifact_id="skill-1",
            revision=1,
            resource_digests=(ResourceDigest("skill_md", sk_dig),),
            level="L1",
            revision_epoch=0,
            artifact_kind="skill",
            read_mode="delivery",
            delivery_id="deliv-1",
            artifact_digest=sk_dig,
        )
        pending = sa_store.record_pending_attempt(spec)
        assert pending.artifact_kind == "skill"
        assert pending.read_mode == "delivery"
        assert pending.delivery_id == "deliv-1"
        assert pending.artifact_digest == sk_dig
    finally:
        rt.close()


def test_empty_snapshot_dr_lock_reconcile_and_pin_loss_crashpoint(trusted_tmp: Path) -> None:
    import os
    import subprocess
    import sys

    from superbrain.storage.skills import (
        SkillStore,
        compute_skill_reconcile_manifest_digest,
        is_skill_serving_blocked_by_dr_lock,
    )

    clock = FakeClock(dt.datetime(2026, 12, 1, 15, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    root_path = trusted_tmp / "empty-snap-crash"
    rt = open_kernel_job_runtime(root_path, adapters, role="sp32-empty")
    try:
        cred = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m1")
        prin = cred.principal
        ws = register_workspace_direct(rt, clock, prin, alias="ws-ec", checkout_dir=trusted_tmp / "chk-ec")
        rt.store.reconcile_policy()
        signer_id = _enroll_ssh_signer(rt.policy, owner_id="dan")

        # Backup A while snapshot has ZERO skills.
        pol_bkp = create_policy_backup(rt.policy, adapters, clock.now())
        clock.advance(dt.timedelta(seconds=5))
        empty_bkp = create_store_backup(rt.store, adapters, clock.now())

        # Live now adds + pins a skill that empty_bkp lacks.
        skills = SkillStore(rt.store, rt.policy)
        sk_bytes, sk_dig = _skill_payload("---\nname: lost-before-crash\n---\n# body")
        ref_x = SkillRef(skill_id="skill-crash", revision_epoch=0, revision=1, digest=sk_dig)
        skills.create_and_activate_revision(
            ref=ref_x,
            family_id="fam-crash",
            variant_key="default",
            owner_id="dan",
            scope=SkillScope.PROJECT,
            repo_key=ws.repo_id,
            source=SkillSource.AGENT_REPORTED,
            title="Crash Pin",
            l0_summary="Will crash during restore stage",
            skill_md_bytes=sk_bytes,
            resources=(),
            tags=("c",),
            capabilities=("c",),
            principal_id=prin.principal_id,
            approval_id="apr-crash",
            now=clock.now(),
        )
        skills.pin_family(
            repo_id=ws.repo_id,
            family_id="fam-crash",
            ref=ref_x,
            owner_id="dan",
            scope=SkillScope.PROJECT,
            repo_key=ws.repo_id,
            variant_key="default",
            principal_id=prin.principal_id,
            now=clock.now(),
        )
        store_id = rt.store.store_id
    finally:
        rt.close()

    # Subprocess crashes right at restoring.store.after_pin_loss_stage BEFORE READY / swap.
    script = (
        "import datetime as dt\n"
        "from pathlib import Path\n"
        "from superbrain.adapters.os import os_adapters\n"
        "from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS\n"
        "from superbrain.storage.layout import DataRoot\n"
        "from superbrain.storage.policy_store import PolicyStore\n"
        "from superbrain.storage.restore import restore_store\n"
        "from superbrain.storage.writer import acquire_writer\n"
        f"root_path = Path({str(root_path)!r})\n"
        f"bkp_path = Path({str(empty_bkp)!r})\n"
        "now = dt.datetime(2026, 12, 1, 15, 1, tzinfo=dt.UTC)\n"
        "adapters = os_adapters()\n"
        "root = DataRoot.at(root_path)\n"
        "with acquire_writer(root, adapters) as lease:\n"
        "    pol = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)\n"
        "    restore_store(root, lease, adapters, bkp_path, pol, now=now, migrations=KERNEL_STORE_MIGRATIONS)\n"
    )
    env = dict(os.environ)
    env["SUPERBRAIN_CRASHPOINT"] = "restoring.store.after_pin_loss_stage"
    proc = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True, check=False)
    assert proc.returncode == 86
    assert "CRASHPOINT_HIT restoring.store.after_pin_loss_stage" in proc.stderr

    # Live store MUST remain intact with original active pin until retry completes!
    rt_live = open_kernel_job_runtime(root_path, adapters, role="sp32-check-live")
    try:
        skills_live = SkillStore(rt_live.store, rt_live.policy)
        assert len(skills_live.list_pins(repo_id=ws.repo_id)) == 1
        assert skills_live.list_pin_losses(repo_id=ws.repo_id) == ()
    finally:
        rt_live.close()

    # Retrying without crashpoint + missing live policy triggers empty-snapshot DR lock, then unlocks cleanly!
    with maintenance_lease(root_path, adapters) as (root, lease):
        pol = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(root, lease, adapters, empty_bkp, pol, now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
        finally:
            pol.close()
        root.policy_db.unlink()
        restore_policy(
            root,
            lease,
            adapters,
            pol_bkp,
            store_id=store_id,
            now=clock.now(),
            allow_corrupt_live=True,
            migrations=KERNEL_POLICY_MIGRATIONS,
        )

    rt_empty = open_kernel_job_runtime(root_path, adapters, role="sp32-empty-open")
    try:
        skills_e = SkillStore(rt_empty.store, rt_empty.policy)
        assert skills_e.list_all_refs() == ()
        assert len(skills_e.list_pin_losses(repo_id=ws.repo_id)) == 1
        ep_e = skills_e.current_restore_epoch()
        assert is_skill_serving_blocked_by_dr_lock(rt_empty.policy, ep_e) is True
        cov_empty = compute_skill_reconcile_manifest_digest(store_refs=())
        pol_rev = rt_empty.policy.policy_revision()
        t_gen = rt_empty.policy.trust_generation()
        subj = policy_change_subject_id(
            repo_id_or_global="global",
            base_policy_revision=pol_rev,
            base_trust_generation=t_gen,
            base_restore_epoch=ep_e,
            policy_diff_digest=cov_empty,
        )
        risk = classify_policy_change_risk(
            widens_capture_or_egress=False,
            sets_review_harness_or_command=False,
            reconcile_accounting=False,
            reconcile_skill_blocks=True,
        )
        nonce = rt_empty.policy.issue_nonce(action=ApprovalAction.POLICY_CHANGE, subject_id=subj, risk_level=risk)
        apr = ApprovalMessage(
            store_id=store_id,
            owner_id="dan",
            trust_generation=t_gen,
            action=ApprovalAction.POLICY_CHANGE,
            subject_id=subj,
            subject_revision=1,
            resource_digests=(ResourceDigest("policy_diff", cov_empty),),
            target_files=(),
            risk_level=risk,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.NONE,
            nonce=nonce.nonce,
            expires_at=nonce.expires_at,
        )
        rt_empty.policy.reconcile_skill_blocks(
            store=rt_empty.store,
            base_policy_revision=pol_rev,
            base_restore_epoch=ep_e,
            snapshot_coverage_digest=cov_empty,
            approval=apr,
            signer_id=signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        assert is_skill_serving_blocked_by_dr_lock(rt_empty.policy, ep_e) is False
    finally:
        rt_empty.close()


def test_sp36_restore_corrupt_live_db_cas_missing_grant_retire_and_reconcile_fences(
    trusted_tmp: Path,
) -> None:
    from superbrain.ports.policy import IntentKind
    from superbrain.storage._policy_skills import compute_skill_reconcile_manifest_digest
    from superbrain.storage.skills import SkillStore

    clock = FakeClock(dt.datetime(2026, 12, 4, 13, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp36-restore-fixes"
    rt = open_kernel_job_runtime(root_path, adapters, role="sp36-rest-seed")
    try:
        prin = seed_principal_and_credential(
            rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m1"
        ).principal
        ws = register_workspace_direct(rt, clock, prin, alias="ws-r36", checkout_dir=trusted_tmp / "chk-r36")
        signer_id = _enroll_ssh_signer(rt.policy, owner_id="dan")
        rt.store.reconcile_policy()

        md, dig = _skill_payload("---\nname: res-pin\n---\n# body\n")
        res_b = b"echo helper\n"
        from superbrain.core.canonical import digest_bytes

        res_dig = digest_bytes(res_b)
        full_dig, _ = compute_skill_closure_digest(
            skill_md_bytes=md, resources=(("scripts/helper.txt", res_b),)
        )
        ref = SkillRef("sk-r36", 0, 1, full_dig)
        skills = SkillStore(rt.store, rt.policy)
        skills.create_and_activate_revision(
            ref=ref,
            family_id="fam-r36",
            variant_key="default",
            owner_id="dan",
            scope=SkillScope.PROJECT,
            repo_key=ws.repo_id,
            source=SkillSource.AGENT_REPORTED,
            title="Resource Pin",
            l0_summary="L0 summary",
            skill_md_bytes=md,
            resources=(("scripts/helper.txt", res_b, "text/plain"),),
            tags=(),
            capabilities=(),
            base_ref=None,
            principal_id=prin.principal_id,
            approval_id="apr-r36",
            now=clock.now(),
        )
        skills.pin_family(
            repo_id=ws.repo_id,
            family_id="fam-r36",
            ref=ref,
            owner_id="dan",
            scope=SkillScope.PROJECT,
            repo_key=ws.repo_id,
            variant_key="default",
            principal_id=prin.principal_id,
            now=clock.now(),
        )
        store_bkp = create_store_backup(rt.store, adapters, clock.now())
        pol_bkp = create_policy_backup(rt.policy, adapters, clock.now())

        # Open an active skill_activation_grant BEFORE policy restore to verify restore_policy retires it (C5)
        rt.policy.open_skill_activation_grant(
            approval_id="apr-open-36",
            ref=ref,
            family_id="fam-r36",
            variant_key="default",
            scope="project",
            repo_key=ws.repo_id,
            expected_restore_epoch=skills.current_restore_epoch(),
            signer_id=signer_id,
            base_ref=None,
            intent_id="intent-open-36",
        )
        assert any(g.state == "active" for g in rt.policy.list_skill_activation_grants())

        # Quarantine the resource digest BEFORE store restore -> pin stripped! (I4)
        rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": res_dig})
        pol_quar_bkp = create_policy_backup(rt.policy, adapters, clock.now())
        store_id = rt.store.store_id
    finally:
        rt.close()

    with maintenance_lease(root_path, adapters) as (root, lease):
        # 1. C5: restore_policy retires active skill_activation_grants from backup;
        #    I4: restore_store with quarantined resource strips live pin and emits skill_pin_losses!
        restore_policy(
            root, lease, adapters, pol_quar_bkp, store_id=store_id,
            now=clock.now(), allow_corrupt_live=True, migrations=KERNEL_POLICY_MIGRATIONS,
        )
        pol_q = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            assert all(g.state == "ended" for g in pol_q.list_skill_activation_grants())
            restore_store(
                root, lease, adapters, store_bkp, pol_q,
                now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS,
            )
        finally:
            pol_q.close()

    rt_chk = open_kernel_job_runtime(root_path, adapters, role="sp36-rest-chk")
    try:
        sk_c = SkillStore(rt_chk.store, rt_chk.policy)
        assert sk_c.list_pins(repo_id=ws.repo_id) == ()
        assert len(sk_c.list_pin_losses(repo_id=ws.repo_id)) == 1
        ep = sk_c.current_restore_epoch()

        # I4: reconcile_skill_blocks enforces store_id + restore_epoch strictly
        all_c = sk_c.list_all_refs()
        cov = compute_skill_reconcile_manifest_digest(store_refs=all_c, confirmed_active_refs=all_c)
        pol_rev = rt_chk.policy.policy_revision()
        tgen = rt_chk.policy.trust_generation()
        subj = policy_change_subject_id(
            repo_id_or_global="global", base_policy_revision=pol_rev, base_trust_generation=tgen,
            base_restore_epoch=ep, policy_diff_digest=cov,
        )
        risk = classify_policy_change_risk(
            widens_capture_or_egress=False, sets_review_harness_or_command=False,
            reconcile_accounting=False, reconcile_skill_blocks=True,
        )
        n1 = rt_chk.policy.issue_nonce(action=ApprovalAction.POLICY_CHANGE, subject_id=subj, risk_level=risk)
        bad_store_apr = ApprovalMessage(
            store_id="wrong-store-id", owner_id="dan", trust_generation=tgen,
            action=ApprovalAction.POLICY_CHANGE, subject_id=subj, subject_revision=1,
            resource_digests=(ResourceDigest("policy_diff", cov),),
            target_files=(), risk_level=risk, risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.NONE, nonce=n1.nonce, expires_at=n1.expires_at,
        )
        with pytest.raises(BrainError) as exc_st:
            rt_chk.policy.reconcile_skill_blocks(
                store=rt_chk.store, base_policy_revision=pol_rev, base_restore_epoch=ep,
                snapshot_coverage_digest=cov, approval=bad_store_apr,
                signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                confirmed_active_refs=all_c,
            )
        assert exc_st.value.code is ErrorCode.IDENTITY_MISMATCH

        n2 = rt_chk.policy.issue_nonce(action=ApprovalAction.POLICY_CHANGE, subject_id=subj, risk_level=risk)
        good_store_apr = ApprovalMessage(
            store_id=store_id, owner_id="dan", trust_generation=tgen,
            action=ApprovalAction.POLICY_CHANGE, subject_id=subj, subject_revision=1,
            resource_digests=(ResourceDigest("policy_diff", cov),),
            target_files=(), risk_level=risk, risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.NONE, nonce=n2.nonce, expires_at=n2.expires_at,
        )
        with pytest.raises(BrainError) as exc_ep:
            rt_chk.policy.reconcile_skill_blocks(
                store=rt_chk.store, base_policy_revision=pol_rev, base_restore_epoch=ep + 99,
                snapshot_coverage_digest=cov, approval=good_store_apr,
                signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                confirmed_active_refs=all_c,
            )
        assert exc_ep.value.code is ErrorCode.REVISION_CONFLICT
        _ = (shutil, struct, migrate_database, open_runtime, code_version, admit_existing_pair)
    finally:
        rt_chk.close()

    # 2. Corrupt live brain.db -> restore_store recovers cleanly over corrupt live DB (I4)
    with maintenance_lease(root_path, adapters) as (root, lease):
        restore_policy(
            root, lease, adapters, pol_bkp, store_id=store_id,
            now=clock.now(), allow_corrupt_live=True, migrations=KERNEL_POLICY_MIGRATIONS,
        )
        pol_clean = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            root.store_db.write_bytes(b"corrupt-sqlite-header")
            restore_store(
                root, lease, adapters, store_bkp, pol_clean,
                now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS,
            )
        finally:
            pol_clean.close()

    rt_corrupt_ok = open_kernel_job_runtime(root_path, adapters, role="sp36-rest-corrupt-ok")
    try:
        assert SkillStore(rt_corrupt_ok.store, rt_corrupt_ok.policy).list_pins(repo_id=ws.repo_id) == ()
    finally:
        rt_corrupt_ok.close()


def test_codex_remediation_c1_c3_i6_i9_m2(trusted_tmp: Path) -> None:
    import hashlib
    import os
    import shutil
    import sqlite3
    import subprocess
    import sys
    import tarfile

    from superbrain.core.canonical import digest_bytes
    from superbrain.ports.policy import IntentKind
    from superbrain.storage._policy_skills import compute_skill_reconcile_manifest_digest
    from superbrain.storage.skills import SkillStore

    clock = FakeClock(dt.datetime(2026, 12, 5, 9, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp36-codex-rest"
    rt = open_kernel_job_runtime(root_path, adapters, role="sp36-codex-seed")
    try:
        cred = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m1")
        prin = cred.principal
        ws = register_workspace_direct(rt, clock, prin, alias="ws-cr", checkout_dir=trusted_tmp / "chk-cr")
        rt.store.reconcile_policy()
        signer_id = _enroll_ssh_signer(rt.policy, owner_id="dan")
        skills = SkillStore(rt.store, rt.policy)

        # Seed owner skill, project skill, clean skill, and attachment skill
        ow_b, ow_d = _skill_payload("# Owner Pin\n\n## When to Use\nGlobal\n")
        ref_ow = SkillRef("sk-ow-pin", 0, 1, ow_d)
        skills.create_and_activate_revision(
            ref=ref_ow, family_id="fam-m2", variant_key="default", owner_id="dan",
            scope=SkillScope.OWNER, repo_key="owner", source=SkillSource.AGENT_REPORTED,
            title="Owner Pin", l0_summary="Owner", skill_md_bytes=ow_b, resources=(),
            tags=(), capabilities=(), principal_id=prin.principal_id, approval_id="a1", now=clock.now(),
        )
        pj_b, pj_d = _skill_payload("# Proj Pin\n\n## When to Use\nLocal\n")
        ref_pj = SkillRef("sk-pj-pin", 0, 2, pj_d)
        skills.create_and_activate_revision(
            ref=ref_pj, family_id="fam-m2", variant_key="proj_var", owner_id="dan",
            scope=SkillScope.PROJECT, repo_key=ws.repo_id, source=SkillSource.AGENT_REPORTED,
            title="Proj Pin", l0_summary="Proj", skill_md_bytes=pj_b, resources=(),
            tags=(), capabilities=(), principal_id=prin.principal_id, approval_id="a2", now=clock.now(),
        )
        # M2: pin OWNER -> PROJECT -> OWNER updates scope & repo_key in skill_pins
        skills.pin_family(
            repo_id=ws.repo_id, family_id="fam-m2", ref=ref_ow, owner_id="dan",
            scope=SkillScope.OWNER, repo_key="owner", variant_key="default",
            principal_id=prin.principal_id, now=clock.now(),
        )
        skills.pin_family(
            repo_id=ws.repo_id, family_id="fam-m2", ref=ref_pj, owner_id="dan",
            scope=SkillScope.PROJECT, repo_key=ws.repo_id, variant_key="proj_var",
            principal_id=prin.principal_id, now=clock.now(),
        )
        p_mid = skills.get_pin(repo_id=ws.repo_id, family_id="fam-m2")
        assert p_mid is not None and p_mid.scope is SkillScope.PROJECT and p_mid.repo_key == ws.repo_id
        skills.pin_family(
            repo_id=ws.repo_id, family_id="fam-m2", ref=ref_ow, owner_id="dan",
            scope=SkillScope.OWNER, repo_key="owner", variant_key="default",
            principal_id=prin.principal_id, now=clock.now(),
        )
        p_back = skills.get_pin(repo_id=ws.repo_id, family_id="fam-m2")
        assert p_back is not None and p_back.scope is SkillScope.OWNER and p_back.repo_key == "owner"

        # Early backup BEFORE lost pin + resource quarantine
        clock.advance(dt.timedelta(seconds=5))
        pol_early = create_policy_backup(rt.policy, adapters, clock.now())
        clock.advance(dt.timedelta(seconds=5))
        store_early = create_store_backup(rt.store, adapters, clock.now())

        # Create resource-bearing skill + lost-pin skill AFTER backup
        res_raw = b"echo helper\n"
        res_dig = digest_bytes(res_raw)
        c_b, c_d = _skill_payload(
            "# Resource Skill\n\n## When to Use\nNow\n\n## Procedure\nRun\n\n## Pitfalls\nNone\n\n## Verification\nOk\n"
        )
        from superbrain.core.kernel import compute_skill_closure_digest

        clos_dig, _ = compute_skill_closure_digest(c_b, (("scripts/helper.sh", res_raw),))
        ref_res = SkillRef("sk-res-q", 0, 1, clos_dig)
        skills.create_and_activate_revision(
            ref=ref_res, family_id="fam-rq", variant_key="default", owner_id="dan",
            scope=SkillScope.PROJECT, repo_key=ws.repo_id, source=SkillSource.AGENT_REPORTED,
            title="Resource Skill", l0_summary="Res", skill_md_bytes=c_b,
            resources=(("scripts/helper.sh", res_raw, "text/x-sh"),),
            tags=(), capabilities=(), principal_id=prin.principal_id, approval_id="a3", now=clock.now(),
        )
        # Create another skill that will become a lost pin when restoring to store_early
        lp_b, lp_d = _skill_payload("# Lost Pin Skill\n\n## When to Use\nGone\n")
        ref_lp = SkillRef("sk-lp", 0, 1, lp_d)
        skills.create_and_activate_revision(
            ref=ref_lp, family_id="fam-lp", variant_key="default", owner_id="dan",
            scope=SkillScope.PROJECT, repo_key=ws.repo_id, source=SkillSource.AGENT_REPORTED,
            title="Lost Pin", l0_summary="Gone", skill_md_bytes=lp_b, resources=(),
            tags=(), capabilities=(), principal_id=prin.principal_id, approval_id="a4", now=clock.now(),
        )
        skills.pin_family(
            repo_id=ws.repo_id, family_id="fam-lp", ref=ref_lp, owner_id="dan",
            scope=SkillScope.PROJECT, repo_key=ws.repo_id, variant_key="default",
            principal_id=prin.principal_id, now=clock.now(),
        )

        clock.advance(dt.timedelta(seconds=5))
        store_with_res = create_store_backup(rt.store, adapters, clock.now())
        # Quarantine l1_ref of ref_pj -> C3 pin loss test on restore
        rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": pj_d})
        rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": res_dig})
        assert skills.get_status_by_ref(ref_pj) is SkillStatus.QUARANTINED
        assert skills.get_status_by_ref(ref_res) is SkillStatus.QUARANTINED
        store_id = rt.store.store_id
    finally:
        rt.close()

    # I6: Restore to store_early creates pin_loss for ref_lp & keeps ref_ow pinned; 2nd restore is BYTE-IDENTICAL
    with maintenance_lease(root_path, adapters) as (root, lease):
        pol = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(
                root, lease, adapters, store_early, pol, now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS
            )
            sha_after_1 = hashlib.sha256(root.store_db.read_bytes()).hexdigest()
            restore_store(
                root, lease, adapters, store_early, pol, now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS
            )
            sha_after_2 = hashlib.sha256(root.store_db.read_bytes()).hexdigest()
            assert sha_after_1 == sha_after_2
        finally:
            pol.close()

    # C1: DR restore on pol_early + store_with_res; reconcile re-applies resource quarantine & blocks epoch bypass
    with maintenance_lease(root_path, adapters) as (root, lease):
        pol = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(
                root, lease, adapters, store_with_res, pol, now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS
            )
        finally:
            pol.close()
        root.policy_db.write_bytes(b"corrupt")
        restore_policy(
            root, lease, adapters, pol_early, store_id=store_id, now=clock.now(),
            allow_corrupt_live=True, migrations=KERNEL_POLICY_MIGRATIONS,
        )

    rt_dr = open_kernel_job_runtime(root_path, adapters, role="sp36-codex-dr")
    try:
        sk_dr = SkillStore(rt_dr.store, rt_dr.policy)
        all_dr = sk_dr.list_all_refs()
        assert set(all_dr) == {ref_ow, ref_pj, ref_res, ref_lp}
        ep_dr = sk_dr.current_restore_epoch()
        assert rt_dr.policy.is_skill_serving_blocked_by_dr_lock(ep_dr) is True

        pol_rev = rt_dr.policy.policy_revision()
        t_gen = rt_dr.policy.trust_generation()
        risk = classify_policy_change_risk(
            widens_capture_or_egress=False, sets_review_harness_or_command=False,
            reconcile_accounting=False, reconcile_skill_blocks=True,
        )
        # Partial disposition coverage fails REVISION_CONFLICT (C1)
        subj_partial = compute_skill_reconcile_manifest_digest(
            store_refs=all_dr,
            confirmed_active_refs=(ref_ow, ref_pj),
        )
        # Path & sqlite3.Connection strictly validate epoch (+1 fails REVISION_CONFLICT; :memory: fails closed)
        subj_ok = compute_skill_reconcile_manifest_digest(
            store_refs=all_dr,
            reapplied_quarantines=(ref_res,),
            reapplied_quarantined_digests=(res_dig,),
            confirmed_active_refs=(ref_ow, ref_pj, ref_lp),
        )
        s_id_ok = policy_change_subject_id(
            repo_id_or_global="global", base_policy_revision=pol_rev, base_trust_generation=t_gen,
            base_restore_epoch=ep_dr, policy_diff_digest=subj_ok,
        )
        n_mem = rt_dr.policy.issue_nonce(action=ApprovalAction.POLICY_CHANGE, subject_id=s_id_ok, risk_level=risk)
        apr_mem = ApprovalMessage(
            store_id=store_id, owner_id="dan", trust_generation=t_gen, action=ApprovalAction.POLICY_CHANGE,
            subject_id=s_id_ok, subject_revision=1, resource_digests=(ResourceDigest("policy_diff", subj_ok),),
            target_files=(), risk_level=risk, risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.NONE, nonce=n_mem.nonce, expires_at=n_mem.expires_at,
        )
        with pytest.raises(BrainError) as exc_part:
            rt_dr.policy.reconcile_skill_blocks(
                store=rt_dr.root.store_db, base_policy_revision=pol_rev, base_restore_epoch=ep_dr,
                snapshot_coverage_digest=subj_partial, approval=apr_mem,
                signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                confirmed_active_refs=(ref_ow, ref_pj),
            )
        assert exc_part.value.code is ErrorCode.REVISION_CONFLICT
        with sqlite3.connect(":memory:") as mem_db:
            with pytest.raises(BrainError):
                rt_dr.policy.reconcile_skill_blocks(
                    store=mem_db, base_policy_revision=pol_rev, base_restore_epoch=ep_dr,
                    snapshot_coverage_digest=subj_ok, approval=apr_mem,
                    signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                    reapplied_quarantines=(ref_res,), reapplied_quarantined_digests=(res_dig,),
                    confirmed_active_refs=(ref_ow, ref_pj, ref_lp),
                )
        with pytest.raises(BrainError) as exc_path_ep:
            rt_dr.policy.reconcile_skill_blocks(
                store=rt_dr.root.store_db, base_policy_revision=pol_rev, base_restore_epoch=ep_dr + 1,
                snapshot_coverage_digest=subj_ok, approval=apr_mem,
                signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                reapplied_quarantines=(ref_res,), reapplied_quarantined_digests=(res_dig,),
                confirmed_active_refs=(ref_ow, ref_pj, ref_lp),
            )
        assert exc_path_ep.value.code is ErrorCode.REVISION_CONFLICT

        # C1: Live DB pinning checks -> reject backup copy Path, backup Connection, open in_transaction Connection
        # MUST run BEFORE unlocking reconcile_skill_blocks(...) while pol_rev is fresh and DR lock is locked!
        bkp_copy = trusted_tmp / "same-store-id-backup.db"
        shutil.copy2(root_path / "store" / "brain.db", bkp_copy)
        with pytest.raises(BrainError) as exc_bkp_p:
            rt_dr.policy.reconcile_skill_blocks(
                store=bkp_copy, base_policy_revision=pol_rev, base_restore_epoch=ep_dr,
                snapshot_coverage_digest=subj_ok, approval=apr_mem,
                signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                reapplied_quarantines=(ref_res,), reapplied_quarantined_digests=(res_dig,),
                confirmed_active_refs=(ref_ow, ref_pj, ref_lp),
            )
        assert exc_bkp_p.value.code is ErrorCode.IDENTITY_MISMATCH
        bkp_conn = sqlite3.connect(str(bkp_copy))
        try:
            with pytest.raises(BrainError) as exc_bkp_c:
                rt_dr.policy.reconcile_skill_blocks(
                    store=bkp_conn, base_policy_revision=pol_rev, base_restore_epoch=ep_dr,
                    snapshot_coverage_digest=subj_ok, approval=apr_mem,
                    signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                    reapplied_quarantines=(ref_res,), reapplied_quarantined_digests=(res_dig,),
                    confirmed_active_refs=(ref_ow, ref_pj, ref_lp),
                )
            assert exc_bkp_c.value.code is ErrorCode.IDENTITY_MISMATCH
        finally:
            bkp_conn.close()
        live_conn = sqlite3.connect(str(root_path / "store" / "brain.db"), isolation_level=None)
        try:
            live_conn.execute("BEGIN")
            with pytest.raises(BrainError) as exc_intx:
                rt_dr.policy.reconcile_skill_blocks(
                    store=live_conn, base_policy_revision=pol_rev, base_restore_epoch=ep_dr,
                    snapshot_coverage_digest=subj_ok, approval=apr_mem,
                    signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                    reapplied_quarantines=(ref_res,), reapplied_quarantined_digests=(res_dig,),
                    confirmed_active_refs=(ref_ow, ref_pj, ref_lp),
                )
            assert exc_intx.value.code is ErrorCode.REVISION_CONFLICT
        finally:
            if live_conn.in_transaction:
                live_conn.execute("ROLLBACK")
            live_conn.close()

        # C1: Live mid-tx mutation check -> if store snapshot changes before _authority_tx() commits,
        # reconcile_skill_blocks must abort with REVISION_CONFLICT and keep the DR lock locked.
        from contextlib import contextmanager as _cm

        mid_b, mid_d = _skill_payload("# Mid Tx Skill\n\n## When to Use\nMid tx\n")
        ref_mid = SkillRef("sk-mid-tx", ep_dr, 1, mid_d)
        orig_auth_tx = rt_dr.policy._authority_tx
        mutated_once = False

        @_cm
        def _mutating_auth_tx():  # type: ignore[no-untyped-def]
            nonlocal mutated_once
            with orig_auth_tx() as db:
                if not mutated_once:
                    mutated_once = True
                    sk_dr.create_and_activate_revision(
                        ref=ref_mid, family_id="fam-mid-tx", variant_key="default", owner_id="dan",
                        scope=SkillScope.PROJECT, repo_key=ws.repo_id, source=SkillSource.AGENT_REPORTED,
                        title="Mid Tx Skill", l0_summary="Mid", skill_md_bytes=mid_b, resources=(),
                        tags=(), capabilities=(), principal_id=prin.principal_id, approval_id="a-mid",
                        now=clock.now(),
                    )
                yield db

        rt_dr.policy._authority_tx = _mutating_auth_tx  # type: ignore[method-assign]
        try:
            with pytest.raises(BrainError) as exc_mid:
                rt_dr.policy.reconcile_skill_blocks(
                    store=rt_dr.root.store_db, base_policy_revision=pol_rev, base_restore_epoch=ep_dr,
                    snapshot_coverage_digest=subj_ok, approval=apr_mem,
                    signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                    reapplied_quarantines=(ref_res,), reapplied_quarantined_digests=(res_dig,),
                    confirmed_active_refs=(ref_ow, ref_pj, ref_lp),
                )
            assert exc_mid.value.code is ErrorCode.REVISION_CONFLICT
            assert mutated_once is True
            assert rt_dr.policy.is_skill_serving_blocked_by_dr_lock(ep_dr) is True
        finally:
            rt_dr.policy._authority_tx = orig_auth_tx  # type: ignore[method-assign]

        # Recompute manifest & approval over current live snapshot (including ref_mid), then unlock!
        all_dr_now = sk_dr.list_all_refs()
        assert set(all_dr_now) == {ref_ow, ref_pj, ref_res, ref_lp, ref_mid}
        subj_unlock = compute_skill_reconcile_manifest_digest(
            store_refs=all_dr_now,
            reapplied_quarantines=(ref_res,),
            reapplied_quarantined_digests=(res_dig,),
            confirmed_active_refs=(ref_ow, ref_pj, ref_lp, ref_mid),
        )
        s_id_unlock = policy_change_subject_id(
            repo_id_or_global="global", base_policy_revision=pol_rev, base_trust_generation=t_gen,
            base_restore_epoch=ep_dr, policy_diff_digest=subj_unlock,
        )
        n_unlock = rt_dr.policy.issue_nonce(
            action=ApprovalAction.POLICY_CHANGE, subject_id=s_id_unlock, risk_level=risk
        )
        apr_unlock = ApprovalMessage(
            store_id=store_id, owner_id="dan", trust_generation=t_gen, action=ApprovalAction.POLICY_CHANGE,
            subject_id=s_id_unlock, subject_revision=1, resource_digests=(ResourceDigest("policy_diff", subj_unlock),),
            target_files=(), risk_level=risk, risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.NONE, nonce=n_unlock.nonce, expires_at=n_unlock.expires_at,
        )
        # Passing Path with exact live epoch & dispositions unlocks AND persists resource quarantine res_dig!
        rt_dr.policy.reconcile_skill_blocks(
            store=rt_dr.root.store_db, base_policy_revision=pol_rev, base_restore_epoch=ep_dr,
            snapshot_coverage_digest=subj_unlock, approval=apr_unlock,
            signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
            reapplied_quarantines=(ref_res,), reapplied_quarantined_digests=(res_dig,),
            confirmed_active_refs=(ref_ow, ref_pj, ref_lp, ref_mid),
        )
        assert rt_dr.policy.is_skill_serving_blocked_by_dr_lock(ep_dr) is False
        assert rt_dr.policy.is_quarantined(res_dig) is True
        assert sk_dr.get_status_by_ref(ref_res) is SkillStatus.QUARANTINED
        assert sk_dr.get_status_by_ref(ref_ow) is SkillStatus.ACTIVE

        # I4 (unlocked DR): Positive twin (exact epoch) resolves; epochless & wrong_ep fail closed
        from superbrain.core.kernel import LineageRef, ObjectRef
        from superbrain.storage.workspaces import StoreSourceRestrictions

        restrictions_dr = StoreSourceRestrictions(rt_dr.store, rt_dr.policy)
        exact_ep_dr = LineageRef(
            owner_id="dan", repo_id=ws.repo_id,
            source=ObjectRef(
                kind="skill", id=ref_lp.skill_id,
                revision_epoch=ref_lp.revision_epoch, revision=ref_lp.revision, digest=ref_lp.digest,
            ),
        )
        epochless_dr = LineageRef(
            owner_id="dan", repo_id=ws.repo_id,
            source=ObjectRef(kind="skill", id=ref_lp.skill_id, revision=ref_lp.revision, digest=ref_lp.digest),
        )
        wrong_ep_dr = LineageRef(
            owner_id="dan", repo_id=ws.repo_id,
            source=ObjectRef(
                kind="skill", id=ref_lp.skill_id,
                revision_epoch=ref_lp.revision_epoch + 99, revision=ref_lp.revision, digest=ref_lp.digest,
            ),
        )
        assert restrictions_dr.is_restricted(exact_ep_dr) is False
        assert sk_dr.resolve_skill_source_for_egress(exact_ep_dr) is True
        assert restrictions_dr.is_restricted(epochless_dr) is True
        assert sk_dr.resolve_skill_source_for_egress(epochless_dr) is False
        assert restrictions_dr.is_restricted(wrong_ep_dr) is True
        assert sk_dr.resolve_skill_source_for_egress(wrong_ep_dr) is False
    finally:
        rt_dr.close()

    # C3 pin-loss check: pin ref_res, quarantine its SKILL.md (c_d), restore -> pin dropped & loss recorded
    rt_l1 = open_kernel_job_runtime(root_path, adapters, role="sp36-codex-l1")
    try:
        sk_l1 = SkillStore(rt_l1.store, rt_l1.policy)
        sk_l1.pin_family(
            repo_id=ws.repo_id, family_id="fam-m2", ref=ref_ow, owner_id="dan",
            scope=SkillScope.OWNER, repo_key="owner", variant_key="default",
            principal_id=prin.principal_id, now=clock.now(),
        )
        rt_l1.policy.record_intent(IntentKind.QUARANTINE, {"digest": ow_d})
    finally:
        rt_l1.close()
    with maintenance_lease(root_path, adapters) as (root, lease):
        pol = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(
                root, lease, adapters, store_with_res, pol, now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS
            )
        finally:
            pol.close()
    rt_l1_chk = open_kernel_job_runtime(root_path, adapters, role="sp36-codex-l1-chk")
    try:
        sk_chk = SkillStore(rt_l1_chk.store, rt_l1_chk.policy)
        assert all(p.family_id != "fam-m2" for p in sk_chk.list_pins(repo_id=ws.repo_id))
        losses = sk_chk.list_pin_losses(repo_id=ws.repo_id)
        assert any(loss.family_id == "fam-m2" and loss.lost_ref == ref_ow for loss in losses)

        # I4: Post-restore cross-epoch collision -> StoreSourceRestrictions & SkillStore.resolve_skill_source_for_egress
        # both reject epoch-less refs AND keep epoch 0 vs epoch 1 distinct in lineage & resolution!
        from superbrain.core.kernel import LineageRef, ObjectRef
        from superbrain.storage.workspaces import StoreSourceRestrictions

        restrictions = StoreSourceRestrictions(rt_l1_chk.store, rt_l1_chk.policy)
        epochless = LineageRef(
            owner_id="dan", repo_id=ws.repo_id,
            source=ObjectRef(kind="skill", id=ref_lp.skill_id, revision=ref_lp.revision, digest=ref_lp.digest),
        )
        assert restrictions.is_restricted(epochless) is True
        assert sk_chk.resolve_skill_source_for_egress(epochless) is False
        # Verify exact epoch succeeds on non-quarantined/present ref, while missing epoch=ref_lp+99 fails
        wrong_ep = LineageRef(
            owner_id="dan", repo_id=ws.repo_id,
            source=ObjectRef(
                kind="skill", id=ref_lp.skill_id,
                revision_epoch=ref_lp.revision_epoch + 99, revision=ref_lp.revision, digest=ref_lp.digest,
            ),
        )
        assert restrictions.is_restricted(wrong_ep) is True
        assert sk_chk.resolve_skill_source_for_egress(wrong_ep) is False

        # I6: Reordered skill_pins rows in SQLite do NOT trigger spurious DELETE/INSERT on equivalent restore stage
        import sqlite3 as _sq

        from superbrain.storage._skill_restore import PIN_COLS, SkillRestoreStageHook

        stage_db = _sq.connect(str(trusted_tmp / "stage-order-check.db"))
        try:
            stage_db.execute(
                "CREATE TABLE skill_pins (repo_id TEXT, family_id TEXT, owner_id TEXT, scope TEXT, "
                "repo_key TEXT, variant_key TEXT, skill_id TEXT, revision_epoch INTEGER, revision INTEGER, "
                "digest TEXT, pinned_at TEXT, pinned_by_principal TEXT)"
            )
            stage_db.execute(
                "CREATE TABLE skill_pin_losses (repo_id TEXT, family_id TEXT, lost_skill_id TEXT, "
                "lost_revision_epoch INTEGER, lost_revision INTEGER, lost_digest TEXT, "
                "reason TEXT, detected_at TEXT, detected_restore_epoch INTEGER, "
                "resolved_at TEXT, resolved_by_principal TEXT)"
            )
            stage_db.execute(
                "CREATE TABLE skill_revisions (skill_id TEXT, revision_epoch INTEGER, "
                "revision INTEGER, digest TEXT, status TEXT, l1_ref TEXT, resources_json TEXT)"
            )
            p_a = (
                ws.repo_id, "fam-b", "dan", "owner", "owner", "default",
                ref_pj.skill_id, ref_pj.revision_epoch, ref_pj.revision, ref_pj.digest,
                "2026-12-01T00:00:00Z", prin.principal_id,
            )
            p_b = (
                ws.repo_id, "fam-a", "dan", "owner", "owner", "default",
                ref_lp.skill_id, ref_lp.revision_epoch, ref_lp.revision, ref_lp.digest,
                "2026-12-01T00:00:00Z", prin.principal_id,
            )
            # Insert fam-b before fam-a (reverse of sorted repo_id, family_id order)
            stage_db.execute(f"INSERT INTO skill_pins ({PIN_COLS}) VALUES ({','.join('?' * 12)})", p_a)
            stage_db.execute(f"INSERT INTO skill_pins ({PIN_COLS}) VALUES ({','.join('?' * 12)})", p_b)
            stage_db.commit()
            hook = SkillRestoreStageHook(rt_l1_chk.policy)
            # When live matches staged (even in reversed insertion order), on_stage_store skips write cleanly
            orig_compute = hook._compute_target_stage_rows
            hook._compute_target_stage_rows = lambda **kw: ([p_b, p_a], [])  # type: ignore[method-assign]
            before_chg = stage_db.total_changes
            hook.on_stage_store(
                trusted_tmp, stage_db, now=clock.now(), restore_epoch=1, expired_holders=(), live_db_path=None
            )
            assert stage_db.total_changes == before_chg
            _ = orig_compute
        finally:
            stage_db.close()
    finally:
        rt_l1_chk.close()

    # I9: Frozen bd4ef4b binary rejects (12, 9) across open, migrate, restore, backup & gc
    repo_root = Path(__file__).resolve().parents[2]
    bd4ef4b_src = trusted_tmp / "bd4ef4b-src"
    bd4ef4b_seed = trusted_tmp / "bd4ef4b-seed"
    tar_file = trusted_tmp / "bd4ef4b.tar"
    arch = subprocess.run(
        ["git", "-C", str(repo_root), "archive", "--format=tar", "-o", str(tar_file), "bd4ef4b", "src"],
        capture_output=True, text=True, check=False,
    )
    assert arch.returncode == 0 and tar_file.exists(), arch.stderr + arch.stdout
    bd4ef4b_src.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tar_file, "r:") as tf:
        tf.extractall(bd4ef4b_src)
    env_bd = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env_bd["PYTHONPATH"] = str(bd4ef4b_src / "src")
    seed_script = (
        "import datetime as dt\n"
        "from pathlib import Path\n"
        "from superbrain.adapters.os import os_adapters\n"
        "from superbrain.storage.backup import create_policy_backup, create_store_backup\n"
        "from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS\n"
        "from superbrain.storage.runtime import open_runtime\n"
        "from superbrain.composition.kernel_projections import kernel_store_extensions\n"
        f"seed_root = Path({str(bd4ef4b_seed)!r})\n"
        "adapters = os_adapters()\n"
        "h, k = kernel_store_extensions()\n"
        "now = dt.datetime.now(dt.UTC)\n"
        "rt_s = open_runtime(seed_root, adapters, handlers=h, kinds=k, "
        "store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS)\n"
        "try:\n"
        "    s_bkp = create_store_backup(rt_s.store, adapters, now)\n"
        "    p_bkp = create_policy_backup(rt_s.policy, adapters, now)\n"
        "    print(f'{rt_s.store.store_id}|{s_bkp}|{p_bkp}')\n"
        "finally:\n"
        "    rt_s.close()\n"
    )
    seed_proc = subprocess.run(
        [sys.executable, "-c", seed_script], env=env_bd, capture_output=True, text=True, check=False
    )
    assert seed_proc.returncode == 0, seed_proc.stderr + seed_proc.stdout
    seed_store_id, s_bkp_v11_str, p_bkp_v8_str = seed_proc.stdout.strip().splitlines()[-1].split("|")
    with maintenance_lease(bd4ef4b_seed, adapters) as (s_root, s_lease):
        migrate_database(
            s_root, s_lease, adapters, target="policy",
            migrations=KERNEL_POLICY_MIGRATIONS, now=clock.now(),
        )
        migrate_database(
            s_root, s_lease, adapters, target="store",
            migrations=KERNEL_STORE_MIGRATIONS, now=clock.now(),
        )

    def _snap_hashes() -> dict[str, object]:
        def _dir_state(base: Path) -> list[tuple[str, str]]:
            items: list[tuple[str, str]] = []
            for p in sorted(base.iterdir()):
                if p.name == "writer.lock":
                    continue
                if p.is_file():
                    items.append((p.name, hashlib.sha256(p.read_bytes()).hexdigest()))
                elif p.is_dir():
                    sub = sorted(str(c.relative_to(base)) for c in p.rglob("*"))
                    items.append((p.name, ",".join(sub)))
            return items

        return {
            "b_store": hashlib.sha256((root_path / "store" / "brain.db").read_bytes()).hexdigest(),
            "b_pol": hashlib.sha256((root_path / "policy" / "policy.db").read_bytes()).hexdigest(),
            "b_root": _dir_state(root_path),
            "b_st_dir": _dir_state(root_path / "store"),
            "b_pol_dir": _dir_state(root_path / "policy"),
            "s_store": hashlib.sha256((bd4ef4b_seed / "store" / "brain.db").read_bytes()).hexdigest(),
            "s_pol": hashlib.sha256((bd4ef4b_seed / "policy" / "policy.db").read_bytes()).hexdigest(),
            "s_root": _dir_state(bd4ef4b_seed),
            "s_st_dir": _dir_state(bd4ef4b_seed / "store"),
            "s_pol_dir": _dir_state(bd4ef4b_seed / "policy"),
        }

    baseline_hashes = _snap_hashes()
    probe_header = (
        "import datetime as dt\n"
        "from pathlib import Path\n"
        "from superbrain.adapters.os import os_adapters\n"
        "from superbrain.core.errors import BrainError, ErrorCode\n"
        "from superbrain.storage.backup import create_policy_backup, create_store_backup\n"
        "from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS\n"
        "from superbrain.storage.layout import DataRoot\n"
        "from superbrain.storage.migrate import migrate_database\n"
        "from superbrain.storage.policy_store import PolicyStore\n"
        "from superbrain.storage.restore import restore_policy, restore_store\n"
        "from superbrain.storage.runtime import open_runtime\n"
        "from superbrain.storage.store import Store\n"
        "from superbrain.storage.writer import acquire_writer\n"
        "from superbrain.composition.kernel_projections import kernel_store_extensions\n"
        f"root_path = Path({str(root_path)!r})\n"
        f"seed_root = Path({str(bd4ef4b_seed)!r})\n"
        f"seed_store_id = {seed_store_id!r}\n"
        f"s_bkp_v11 = Path({s_bkp_v11_str!r})\n"
        f"p_bkp_v8 = Path({p_bkp_v8_str!r})\n"
        "adapters = os_adapters()\n"
        "h, k = kernel_store_extensions()\n"
        "now = dt.datetime.now(dt.UTC)\n"
        "class _PolId:\n"
        "    store_id = seed_store_id\n"
        "    schema_version = 9\n"
    )
    probes: tuple[tuple[str, str], ...] = (
        (
            "open_runtime",
            "for tgt_root in (root_path, seed_root):\n"
            "    try:\n"
            "        open_runtime(tgt_root, adapters, handlers=h, kinds=k, "
            "store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS)\n"
            "        raise AssertionError('bd4ef4b open_runtime should reject')\n"
            "    except BrainError as exc:\n"
            "        assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n",
        ),
        (
            "migrate",
            "for tgt_path in (root_path, seed_root):\n"
            "    root = DataRoot.at(tgt_path)\n"
            "    with acquire_writer(root, adapters) as lease:\n"
            "        for tgt, migs in (('store', KERNEL_STORE_MIGRATIONS), ('policy', KERNEL_POLICY_MIGRATIONS)):\n"
            "            try:\n"
            "                migrate_database(root, lease, adapters, target=tgt, migrations=migs, now=now)\n"
            "                raise AssertionError('bd4ef4b migrate should reject')\n"
            "            except BrainError as exc:\n"
            "                assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n",
        ),
        (
            "restore",
            "s_root = DataRoot.at(seed_root)\n"
            "with acquire_writer(s_root, adapters) as lease:\n"
            "    try:\n"
            "        restore_policy(s_root, lease, adapters, p_bkp_v8, store_id=seed_store_id, "
            "now=now, migrations=KERNEL_POLICY_MIGRATIONS)\n"
            "        raise AssertionError('bd4ef4b restore_policy should reject')\n"
            "    except BrainError as exc:\n"
            "        assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
            "    try:\n"
            "        restore_store(s_root, lease, adapters, s_bkp_v11, _PolId(), now=now, "
            "migrations=KERNEL_STORE_MIGRATIONS)\n"
            "        raise AssertionError('bd4ef4b restore_store should reject')\n"
            "    except BrainError as exc:\n"
            "        assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n",
        ),
        (
            "backup",
            "s_root = DataRoot.at(seed_root)\n"
            "with acquire_writer(s_root, adapters) as lease:\n"
            "    try:\n"
            "        pol = PolicyStore.open(s_root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)\n"
            "        create_policy_backup(pol, adapters, now)\n"
            "        raise AssertionError('bd4ef4b policy backup should reject')\n"
            "    except BrainError as exc:\n"
            "        assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
            "    try:\n"
            "        st = Store.open(s_root, lease, adapters, policy=_PolId(), handlers=h, kinds=k,\n"
            "                      migrations=KERNEL_STORE_MIGRATIONS)\n"
            "        create_store_backup(st, adapters, now)\n"
            "        raise AssertionError('bd4ef4b store backup should reject')\n"
            "    except BrainError as exc:\n"
            "        assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n",
        ),
        (
            "gc",
            "s_root = DataRoot.at(seed_root)\n"
            "with acquire_writer(s_root, adapters) as lease:\n"
            "    try:\n"
            "        st = Store.open(s_root, lease, adapters, policy=_PolId(), handlers=h, kinds=k,\n"
            "                      migrations=KERNEL_STORE_MIGRATIONS)\n"
            "        st.cas.collect_garbage(now=now)\n"
            "        raise AssertionError('bd4ef4b gc should reject')\n"
            "    except BrainError as exc:\n"
            "        assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n",
        ),
    )
    for label, snippet in probes:
        proc = subprocess.run(
            [sys.executable, "-c", probe_header + snippet + f"print('OK:{label}')\n"],
            env=env_bd, capture_output=True, text=True, check=False,
        )
        assert proc.returncode == 0 and f"OK:{label}" in proc.stdout, (label, proc.stderr + proc.stdout)
        assert _snap_hashes() == baseline_hashes, f"bd4ef4b mutated DB or lock during {label}"
    _ = shutil


def test_sp3_2_offline_migration_preserves_legacy_rows_epoch_and_refuses_mixed_pairs(
    trusted_tmp: Path,
) -> None:
    import sqlite3
    from contextlib import closing

    from superbrain.composition.migrate_entry import migrate_offline
    from superbrain.core.canonical import canonical_json, digest_bytes
    from superbrain.core.kernel import DaemonConfig
    from superbrain.ports.policy import IntentKind
    from superbrain.storage._policy_skills_schema import POLICY_V9_TABLES
    from superbrain.storage._restore_epoch import read_restore_epoch, write_restore_epoch
    from superbrain.storage._skill_schema import STORE_V12_TABLES
    from superbrain.storage.layout import DataRoot
    from superbrain.storage.schema import SchemaInfo, read_schema_info
    from superbrain.storage.sqlite import open_readonly
    from tests.support.fs import digest_tree
    from tests.support.inc2_fixture import open_cloned_runtime

    sp2_store = tuple(m for m in KERNEL_STORE_MIGRATIONS if m.to_version <= 11)
    sp2_policy = tuple(m for m in KERNEL_POLICY_MIGRATIONS if m.to_version <= 8)
    restore_epoch = 7
    artifact_epoch = 3

    def _build_old_pair(root_dir: Path) -> tuple[DaemonConfig, str, object, int]:
        rt = open_cloned_runtime(
            root_dir, os_adapters(), role="sp3-migrate-1118",
            store_migrations=sp2_store, policy_migrations=sp2_policy,
        )
        try:
            gen = rt.policy.reset_signers_offline()
            assert gen > 1
            seeded = seed_principal_and_credential(rt.policy)
            rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": digest_bytes(b"old blocked content")})
            assert rt.store.reconcile_policy() >= 1
            sid = rt.store.store_id
            pid = seeded.principal.principal_id
            digs = canonical_json([{"name": "L1", "digest": digest_bytes(b"old handoff")}]).decode("ascii")
            with rt.store.transaction() as txn:
                txn.db.execute(
                    "INSERT INTO tasks(task_id, owner_id, repo_id, checkout_id, task_state, task_state_source, "
                    "created_at, updated_at) VALUES ('migration-task', 'dan', 'migration-repo', "
                    "'migration-checkout', 'in_progress', 'inferred', "
                    "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                )
                txn.db.execute(
                    "INSERT INTO task_handoffs(task_id, artifact_id, repo_id, checkout_id, current_revision, "
                    "current_revision_epoch) VALUES ('migration-task', 'migration-artifact', 'migration-repo', "
                    "'migration-checkout', 2, ?)",
                    (artifact_epoch,),
                )
                txn.db.execute(
                    "INSERT INTO artifact_send_attempt(id, logical_result_id, principal_id, task_id, artifact_id, "
                    "revision, digests_json, state, level, revision_epoch) "
                    "VALUES ('migration-receipt', 'migration-result', ?, "
                    "'migration-task', 'migration-artifact', 2, ?, 'served_only', 'L1', ?)",
                    (pid, digs, artifact_epoch),
                )
                txn.db.execute(
                    "INSERT INTO artifact_read_ack(id, served_receipt_id, principal_id, task_id, revision, "
                    "digests_json, artifact_id, revision_epoch) VALUES ('migration-ack', 'migration-receipt', ?, "
                    "'migration-task', 2, ?, 'migration-artifact', ?)",
                    (pid, digs, artifact_epoch),
                )
            write_restore_epoch(rt.root.store_dir, restore_epoch, os_adapters())
        finally:
            rt.close()
        return DaemonConfig(1, root_dir, sid, trusted_tmp / "unused.cert", trusted_tmp / "unused.key"), (
            seeded.token
        ), seeded.principal, gen

    def _legacy_snap(root: DataRoot) -> dict[str, list[tuple[object, ...]]]:
        with closing(open_readonly(root.store_db)) as db:
            rows = {
                "intents": db.execute(
                    "SELECT intent_id, applied_sequence FROM applied_intents ORDER BY intent_id"
                ).fetchall(),
                "handoff": db.execute(
                    "SELECT task_id, artifact_id, repo_id, checkout_id, current_revision, current_revision_epoch "
                    "FROM task_handoffs WHERE task_id = 'migration-task'"
                ).fetchall(),
                "attempt": db.execute(
                    "SELECT id, logical_result_id, principal_id, task_id, artifact_id, revision_epoch, revision, "
                    "digests_json, state, level FROM artifact_send_attempt WHERE id = 'migration-receipt'"
                ).fetchall(),
                "ack": db.execute(
                    "SELECT id, served_receipt_id, principal_id, task_id, artifact_id, revision_epoch, revision, "
                    "digests_json FROM artifact_read_ack WHERE id = 'migration-ack'"
                ).fetchall(),
            }
        with closing(open_readonly(root.policy_db)) as db:
            rows["trust"] = db.execute("SELECT id, generation FROM trust").fetchall()
            rows["quarantine"] = db.execute("SELECT digest, intent_id FROM quarantine ORDER BY digest").fetchall()
        assert all(rows.values())
        return {k: [tuple(r) for r in v] for k, v in rows.items()}

    def _refuse_old(cfg: DaemonConfig, adapters: object) -> None:
        before = digest_tree(cfg.data_root)
        with pytest.raises(BrainError) as exc_adm:
            admit_existing_pair(
                cfg.data_root, cfg.expected_store_id, os_adapters(), purpose="serve",
                store_migrations=sp2_store, policy_migrations=sp2_policy,
            ).release()
        assert exc_adm.value.code is ErrorCode.UNSUPPORTED_VERSION
        assert digest_tree(cfg.data_root) == before
        with pytest.raises(BrainError) as exc_mig:
            migrate_offline(cfg, os_adapters(), store_migrations=sp2_store, policy_migrations=sp2_policy)
        assert exc_mig.value.code is ErrorCode.UNSUPPORTED_VERSION
        assert digest_tree(cfg.data_root) == before
        _ = adapters

    adapters = os_adapters()
    cfg, token, principal, generation = _build_old_pair(trusted_tmp / "forward-pair")
    root = DataRoot.at(cfg.data_root)
    assert read_schema_info(root.store_db) == SchemaInfo(11, 11, cfg.expected_store_id)
    assert read_schema_info(root.policy_db) == SchemaInfo(8, 8, cfg.expected_store_id)
    before_rows = _legacy_snap(root)
    assert read_restore_epoch(root, schema_version=11, os_=adapters) == restore_epoch

    report = migrate_offline(cfg, adapters)
    assert (report.store_report.status, report.store_report.from_version, report.store_report.to_version) == (
        "migrated", 11, 12
    )
    assert (report.policy_report.status, report.policy_report.from_version, report.policy_report.to_version) == (
        "migrated", 8, 9
    )
    assert read_schema_info(root.store_db) == SchemaInfo(12, 12, cfg.expected_store_id)
    assert read_schema_info(root.policy_db) == SchemaInfo(9, 9, cfg.expected_store_id)
    assert read_restore_epoch(root, schema_version=12, os_=adapters) == restore_epoch
    assert _legacy_snap(root) == before_rows

    with closing(sqlite3.connect(root.store_db)) as sdb:
        s_tables = {r[0] for r in sdb.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert STORE_V12_TABLES <= s_tables
        assert sdb.execute(
            "SELECT artifact_kind, read_mode, delivery_id, artifact_digest "
            "FROM artifact_send_attempt WHERE id='migration-receipt'"
        ).fetchone() == ("handoff", None, None, None)
        shared_dig = digest_bytes(b"skill bytes shared across epochs")
        for ep in (1, 3):
            sdb.execute(
                "INSERT INTO skill_revisions(skill_id, revision_epoch, revision, digest, family_id, variant_key, "
                "owner_id, scope, repo_key, source, status, title, l0_summary, l1_ref, l1_holder_id, "
                "resources_json, tags_json, capabilities_json, created_at, created_by_principal) "
                "VALUES ('sk-multi-ep', ?, 5, ?, 'fam', 'default', 'dan', 'project', 'repo', "
                "'agent_reported', 'active', 'T', 'L0', ?, 'hid', '[]', '[]', '[]', "
                "'2026-12-05T08:00:00Z', 'prin')",
                (ep, shared_dig, shared_dig),
            )
        assert sdb.execute(
            "SELECT revision_epoch FROM skill_revisions WHERE skill_id='sk-multi-ep' AND revision=5 AND digest=? "
            "ORDER BY revision_epoch",
            (shared_dig,),
        ).fetchall() == [(1,), (3,)]
        sdb.execute("DELETE FROM skill_revisions WHERE skill_id='sk-multi-ep'")
        sdb.commit()

    with closing(sqlite3.connect(root.policy_db)) as pdb:
        p_tables = {r[0] for r in pdb.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert POLICY_V9_TABLES <= p_tables

    backups = set(root.backups_dir.iterdir())
    assert report.store_report.backup in backups and report.policy_report.backup in backups
    _refuse_old(cfg, adapters)

    no_op = migrate_offline(cfg, adapters)
    assert no_op.noop
    assert (no_op.store_report.from_version, no_op.policy_report.from_version) == (12, 9)
    assert set(root.backups_dir.iterdir()) == backups
    assert read_restore_epoch(root, schema_version=12, os_=adapters) == restore_epoch
    assert _legacy_snap(root) == before_rows

    admitted = admit_existing_pair(cfg.data_root, cfg.expected_store_id, adapters, purpose="serve")
    from superbrain.storage.runtime import open_runtime_under_lease

    reopened_rt = open_runtime_under_lease(admitted)
    try:
        assert reopened_rt.policy.resolve_credential(token) == principal
        assert reopened_rt.policy.trust_generation() == generation
    finally:
        reopened_rt.close()

    for new_target in ("store", "policy"):
        m_cfg, _, _, _ = _build_old_pair(trusted_tmp / f"mixed-{new_target}")
        m_adm = admit_existing_pair(m_cfg.data_root, m_cfg.expected_store_id, adapters, purpose="migrate")
        try:
            migs = KERNEL_STORE_MIGRATIONS if new_target == "store" else KERNEL_POLICY_MIGRATIONS
            tgt_db = m_adm.root.store_db if new_target == "store" else m_adm.root.policy_db
            rep = migrate_database(
                m_adm.root, m_adm.lease, adapters, target=new_target, migrations=migs, now=adapters.clock.now()
            )
            assert rep.to_version == (12 if new_target == "store" else 9)
            assert read_schema_info(tgt_db) == SchemaInfo(rep.to_version, rep.to_version, m_cfg.expected_store_id)
        finally:
            m_adm.release()
        _refuse_old(m_cfg, adapters)


def test_sp3_2_explicit_unpin_before_restore_does_not_resurrect_snapshot_pin(trusted_tmp: Path) -> None:
    from superbrain.storage.skills import SkillStore
    from superbrain.storage.workspaces import KernelWorkspaceStore

    clock = FakeClock(dt.datetime(2026, 12, 5, 11, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    root_path = trusted_tmp / "explicit-unpin-restore"
    rt = open_kernel_job_runtime(root_path, adapters, role="sp32-unpin")
    try:
        prin = seed_principal_and_credential(
            rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m1"
        ).principal
        ws = register_workspace_direct(rt, clock, prin, alias="ws-unpin", checkout_dir=trusted_tmp / "chk-unpin")
        rt.store.reconcile_policy()
        skills = SkillStore(rt.store, rt.policy)

        b1, d1 = _skill_payload("# Snap Pin\n\n## When to Use\nFirst\n")
        ref_snap = SkillRef("sk-unpin-1", 0, 1, d1)
        skills.create_and_activate_revision(
            ref=ref_snap, family_id="fam-unpin", variant_key="default", owner_id="dan",
            scope=SkillScope.PROJECT, repo_key=ws.repo_id, source=SkillSource.AGENT_REPORTED,
            title="Snap Pin", l0_summary="First", skill_md_bytes=b1, resources=(),
            tags=(), capabilities=(), principal_id=prin.principal_id, approval_id="apr-u1", now=clock.now(),
        )
        b2, d2 = _skill_payload("# Live Pin\n\n## When to Use\nSecond\n")
        ref_live = SkillRef("sk-unpin-2", 0, 2, d2)
        skills.create_and_activate_revision(
            ref=ref_live, family_id="fam-unpin", variant_key="default", owner_id="dan",
            scope=SkillScope.PROJECT, repo_key=ws.repo_id, source=SkillSource.AGENT_REPORTED,
            title="Live Pin", l0_summary="Second", skill_md_bytes=b2, resources=(),
            tags=(), capabilities=(), principal_id=prin.principal_id, approval_id="apr-u2", now=clock.now(),
        )
        skills.pin_family(
            repo_id=ws.repo_id, family_id="fam-unpin", ref=ref_snap, owner_id="dan",
            scope=SkillScope.PROJECT, repo_key=ws.repo_id, variant_key="default",
            principal_id=prin.principal_id, now=clock.now(),
        )
        clock.advance(dt.timedelta(seconds=5))
        snapshot = create_store_backup(rt.store, adapters, clock.now())

        # Present live pin ref_live overrides snapshot pin ref_snap cleanly across restore.
        skills.pin_family(
            repo_id=ws.repo_id, family_id="fam-unpin", ref=ref_live, owner_id="dan",
            scope=SkillScope.PROJECT, repo_key=ws.repo_id, variant_key="default",
            principal_id=prin.principal_id, now=clock.now(),
        )
    finally:
        rt.close()

    with maintenance_lease(root_path, adapters) as (root, lease):
        pol = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(root, lease, adapters, snapshot, pol, now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
        finally:
            pol.close()

    rt_mid = open_kernel_job_runtime(root_path, adapters, role="sp32-unpin-mid")
    try:
        sk_mid = SkillStore(rt_mid.store, rt_mid.policy)
        pins_mid = sk_mid.list_pins(repo_id=ws.repo_id)
        assert len(pins_mid) == 1 and pins_mid[0].ref == ref_live
        assert sk_mid.list_pin_losses(repo_id=ws.repo_id) == ()

        # Explicit live unpin -> subsequent restore of snapshot MUST NOT resurrect ref_snap!
        kstore = KernelWorkspaceStore(rt_mid.store, rt_mid.policy)
        unpinned = kstore.transact(
            lambda tx: sk_mid.tx_unpin_family_for_repo(
                tx, repo_id=ws.repo_id, family_id="fam-unpin",
                principal_id=prin.principal_id, now=clock.now(),
            )
        )
        assert unpinned == ref_live
    finally:
        rt_mid.close()

    with maintenance_lease(root_path, adapters) as (root, lease):
        pol = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            restore_store(root, lease, adapters, snapshot, pol, now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS)
        finally:
            pol.close()

    rt_end = open_kernel_job_runtime(root_path, adapters, role="sp32-unpin-end")
    try:
        sk_end = SkillStore(rt_end.store, rt_end.policy)
        assert sk_end.list_pins(repo_id=ws.repo_id) == ()
        assert sk_end.list_pin_losses(repo_id=ws.repo_id, include_resolved=True) == ()
    finally:
        rt_end.close()
