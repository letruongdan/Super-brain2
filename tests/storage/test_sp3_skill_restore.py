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
        pol_bkp_v9 = create_policy_backup(pol, adapters, clock.now())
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
                pol_bkp_v9,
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
        compute_snapshot_skill_coverage_digest,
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

        full_cov = compute_snapshot_skill_coverage_digest(skills_l.list_all_refs())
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
        locks = rt_locked.policy.reconcile_skill_blocks(
            store=rt_locked.store,
            base_policy_revision=pol_rev,
            base_restore_epoch=epoch_a,
            snapshot_coverage_digest=full_cov,
            approval=apr_ok,
            signer_id=signer_id,
            channel=ApprovalChannel.SSH_KEY,
        )
        assert len(locks) >= 1
        assert is_skill_serving_blocked_by_dr_lock(rt_locked.policy, epoch_a) is False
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
        compute_snapshot_skill_coverage_digest,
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
        cov_empty = compute_snapshot_skill_coverage_digest(())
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
    from superbrain.storage._policy_skills import compute_snapshot_skill_coverage_digest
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
        cov = compute_snapshot_skill_coverage_digest(sk_c.list_all_refs())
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
