"""SP3-2 storage & restore tests: store v12, policy v9, skill pins, DR locks, revocations & fences.

Requirement sources:
- docs/design/sp3-restore-and-crash-matrix.md (R1-R7, restoring.store.after_pin_loss_stage)
- docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (§8.6-8.11, §20 cases 83, 84, 96)
"""

from __future__ import annotations

import base64
import datetime as dt
import errno
import hashlib
import os
import shutil
import stat
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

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
from superbrain.core.jsonvalue import JsonValue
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


@dataclass(frozen=True, eq=False)
class _UnreadableTarget:
    """Sentinel for link or reparse entries whose targets could not be read; never compares equal."""

    kind: str
    detail: str = ""

    def __eq__(self, other: object) -> bool:
        return False

    def __lt__(self, other: object) -> bool:
        if isinstance(other, _UnreadableTarget):
            return (self.kind, self.detail) < (other.kind, other.detail)
        return str(self) < str(other)


def _read_link_or_unreadable(
    p: Path, kind: str, *, detail: str = "", err_detail: str = ""
) -> str | _UnreadableTarget:
    try:
        target = os.readlink(p)
    except (OSError, NotImplementedError, TypeError):
        try:
            target = str(p.readlink())
        except (OSError, NotImplementedError, TypeError):
            return _UnreadableTarget(kind, err_detail or detail)
    return f"{kind}:{detail}:{target}" if detail else f"{kind}:{target}"


def _classify_fs_entry(p: Path) -> str | _UnreadableTarget:
    """Classify any path (root or child) into symlink, junction, reparse, dir, file, or mode without OS branching."""
    if p.is_symlink():
        return _read_link_or_unreadable(p, "symlink")
    is_j = getattr(p, "is_junction", None)
    has_j = callable(is_j) and bool(is_j())
    st = os.lstat(p)
    tag = int(getattr(st, "st_reparse_tag", 0))
    attrs = int(getattr(st, "st_file_attributes", 0))
    mount_tag = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
    reparse_attr = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    if has_j or tag == mount_tag:
        return _read_link_or_unreadable(p, "junction")
    if (attrs & reparse_attr) or tag != 0:
        return _read_link_or_unreadable(p, "reparse", detail=f"{tag:#x}", err_detail=f"tag={tag:#x}")
    st_mode = getattr(st, "st_mode", None)
    if isinstance(st_mode, int):
        if stat.S_ISDIR(st_mode):
            return "dir"
        if stat.S_ISREG(st_mode):
            return f"file:{hashlib.sha256(p.read_bytes()).hexdigest()}"
        return f"mode:{stat.S_IFMT(st_mode):#o}"
    if p.is_dir():
        return "dir"
    if p.is_file():
        return f"file:{hashlib.sha256(p.read_bytes()).hexdigest()}"
    return _UnreadableTarget("other", str(p))


def _snapshot_root_tree(
    root_d: Path,
    *,
    exclude_root_lock: bool = True,
    exclude_top_prefixes: tuple[str, ...] = (),
    exclude_top_exact: tuple[str, ...] = (),
) -> list[tuple[str, str | _UnreadableTarget]]:
    """Capture root entry type and full child tree paths, entry types, and file SHA-256 digests."""
    root_kind = _classify_fs_entry(root_d)
    entries: list[tuple[str, str | _UnreadableTarget]] = [(".", root_kind)]
    if root_kind != "dir":
        return entries
    stack: list[tuple[Path, tuple[str, ...]]] = [(root_d, ())]
    while stack:
        cur_dir, rel_parts = stack.pop()
        with os.scandir(cur_dir) as it:
            for child in it:
                child_parts = (*rel_parts, child.name)
                if exclude_root_lock and child_parts == ("writer.lock",):
                    continue
                top = child_parts[0]
                if top in exclude_top_exact or any(top.startswith(pref) for pref in exclude_top_prefixes):
                    continue
                child_p = Path(child.path)
                kind = _classify_fs_entry(child_p)
                entries.append(("/".join(child_parts), kind))
                if kind == "dir":
                    stack.append((child_p, child_parts))
    return sorted(entries)


def _matches_symlink_dst(
    snap: list[tuple[str, str | _UnreadableTarget]],
    name: str,
    dst: Path,
    *,
    is_win: bool | None = None,
) -> bool:
    vals = [v for k, v in snap if k == name]
    if len(vals) != 1 or not isinstance(vals[0], str):
        return False
    win = (sys.platform == "win32") if is_win is None else is_win
    expected = {f"symlink:{dst}"}
    if win:
        expected.add(f"symlink:\\\\?\\{dst}")
    return vals[0] in expected


def _get_attr(obj: object, name: str) -> Any:
    return getattr(obj, name)


def _swap_attr(obj: object, name: str, value: Any) -> Any:
    orig = getattr(obj, name)
    setattr(obj, name, value)
    return orig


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
    assert code_version(KERNEL_STORE_MIGRATIONS) == 18
    assert code_version(KERNEL_POLICY_MIGRATIONS) == 15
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
        assert rep_pol.from_version == 8 and rep_pol.to_version == 15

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
        assert rep_store.from_version == 11 and rep_store.to_version == 18

    # Pre-v13 / pre-v10 binaries (both (11, 8) and (12, 9)) cannot admit the upgraded pair.
    for old_s, old_p in ((11, 10), (12, 10)):
        with pytest.raises(BrainError) as exc_old_store:
            adm = admit_existing_pair(
                root_path,
                store_id,
                adapters,
                purpose="serve",
                store_migrations=KERNEL_STORE_MIGRATIONS[:old_s],
                policy_migrations=KERNEL_POLICY_MIGRATIONS[:old_p],
            )
            adm.release()
        assert exc_old_store.value.code is ErrorCode.UNSUPPORTED_VERSION

    for old_p in (8, 9):
        with pytest.raises(BrainError) as exc_old_pol:
            adm = admit_existing_pair(
                root_path,
                store_id,
                adapters,
                purpose="serve",
                store_migrations=KERNEL_STORE_MIGRATIONS,
                policy_migrations=KERNEL_POLICY_MIGRATIONS[:old_p],
            )
            adm.release()
        assert exc_old_pol.value.code is ErrorCode.UNSUPPORTED_VERSION

    # Cross-store restore fences reject older binaries before mutating stage/live.
    with maintenance_lease(root_path, adapters) as (root, lease):
        pol = PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            for old_s_lim in (11, 12):
                with pytest.raises(BrainError) as exc_rf_store:
                    restore_store(
                        root,
                        lease,
                        adapters,
                        store_bkp,
                        pol,
                        now=clock.now(),
                        migrations=KERNEL_STORE_MIGRATIONS[:old_s_lim],
                    )
                assert exc_rf_store.value.code is ErrorCode.UNSUPPORTED_VERSION
        finally:
            pol.close()

        for old_p_lim in (8, 9):
            with pytest.raises(BrainError) as exc_rf_pol:
                restore_policy(
                    root,
                    lease,
                    adapters,
                    pol_bkp_v8,
                    store_id=store_id,
                    now=clock.now(),
                    migrations=KERNEL_POLICY_MIGRATIONS[:old_p_lim],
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
                snapshot_coverage_digest=wrong_cov, published=(),
                approval=apr_bad,
                signer_id=signer_id,
                channel=ApprovalChannel.SSH_KEY,
            )
        assert exc_cov.value.code is ErrorCode.REVISION_CONFLICT
        assert is_skill_serving_blocked_by_dr_lock(rt_locked.policy, epoch_a) is True

        all_refs_l = skills_l.list_all_refs()
        assert all_refs_l == (ref_s,)
        full_cov = compute_skill_reconcile_manifest_digest(
            store_refs=all_refs_l, published=(),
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
                snapshot_coverage_digest=full_cov, published=(),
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
            snapshot_coverage_digest=full_cov, published=(),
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
        cov_empty = compute_skill_reconcile_manifest_digest(store_refs=(), published=())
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
            snapshot_coverage_digest=cov_empty, published=(),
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
    import json
    import os
    import shutil
    import sqlite3
    import subprocess
    import sys
    import tarfile
    from contextlib import closing

    from superbrain.core.canonical import digest_bytes
    from superbrain.core.kernel import DaemonConfig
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
            store_refs=all_dr, published=(),
            confirmed_active_refs=(ref_ow, ref_pj),
        )
        # Path & sqlite3.Connection strictly validate epoch (+1 fails REVISION_CONFLICT; :memory: fails closed)
        subj_ok = compute_skill_reconcile_manifest_digest(
            store_refs=all_dr, published=(),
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
                snapshot_coverage_digest=subj_partial, published=(), approval=apr_mem,
                signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                confirmed_active_refs=(ref_ow, ref_pj),
            )
        assert exc_part.value.code is ErrorCode.REVISION_CONFLICT
        with sqlite3.connect(":memory:") as mem_db:
            with pytest.raises(BrainError):
                rt_dr.policy.reconcile_skill_blocks(
                    store=mem_db, base_policy_revision=pol_rev, base_restore_epoch=ep_dr,
                    snapshot_coverage_digest=subj_ok, published=(), approval=apr_mem,
                    signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                    reapplied_quarantines=(ref_res,), reapplied_quarantined_digests=(res_dig,),
                    confirmed_active_refs=(ref_ow, ref_pj, ref_lp),
                )
        with pytest.raises(BrainError) as exc_path_ep:
            rt_dr.policy.reconcile_skill_blocks(
                store=rt_dr.root.store_db, base_policy_revision=pol_rev, base_restore_epoch=ep_dr + 1,
                snapshot_coverage_digest=subj_ok, published=(), approval=apr_mem,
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
                snapshot_coverage_digest=subj_ok, published=(), approval=apr_mem,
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
                    snapshot_coverage_digest=subj_ok, published=(), approval=apr_mem,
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
                    snapshot_coverage_digest=subj_ok, published=(), approval=apr_mem,
                    signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                    reapplied_quarantines=(ref_res,), reapplied_quarantined_digests=(res_dig,),
                    confirmed_active_refs=(ref_ow, ref_pj, ref_lp),
                )
            assert exc_intx.value.code is ErrorCode.REVISION_CONFLICT
        finally:
            if live_conn.in_transaction:
                live_conn.execute("ROLLBACK")
            live_conn.close()

        # C1: Temp-table shadowing on caller Connection -> MUST query main.*, ignore TEMP tables
        temp_conn = sqlite3.connect(str(root_path / "store" / "brain.db"), isolation_level=None)
        try:
            temp_conn.execute("CREATE TEMP TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
            temp_conn.execute("INSERT INTO temp.meta(key, value) VALUES ('store_id', ?)", (store_id,))
            temp_conn.execute("INSERT INTO temp.meta(key, value) VALUES ('schema_version', '13')")
            temp_conn.execute(
                "CREATE TEMP TABLE skill_revisions (skill_id TEXT, revision_epoch INTEGER, "
                "revision INTEGER, digest TEXT, l1_ref TEXT, resources_json TEXT)"
            )
            fake_dig = digest_bytes(b"forged temp table skill")
            temp_conn.execute(
                "INSERT INTO temp.skill_revisions VALUES ('sk-temp', ?, 1, ?, ?, '[]')",
                (ep_dr, fake_dig, fake_dig),
            )
            subj_forged = compute_skill_reconcile_manifest_digest(
                store_refs=(SkillRef("sk-temp", ep_dr, 1, fake_dig),), published=(),
                confirmed_active_refs=(SkillRef("sk-temp", ep_dr, 1, fake_dig),),
            )
            s_id_fg = policy_change_subject_id(
                repo_id_or_global="global", base_policy_revision=pol_rev, base_trust_generation=t_gen,
                base_restore_epoch=ep_dr, policy_diff_digest=subj_forged,
            )
            n_fg = rt_dr.policy.issue_nonce(action=ApprovalAction.POLICY_CHANGE, subject_id=s_id_fg, risk_level=risk)
            apr_fg = ApprovalMessage(
                store_id=store_id, owner_id="dan", trust_generation=t_gen, action=ApprovalAction.POLICY_CHANGE,
                subject_id=s_id_fg, subject_revision=1, resource_digests=(ResourceDigest("policy_diff", subj_forged),),
                target_files=(), risk_level=risk, risk_policy_version=RISK_POLICY_VERSION,
                recovery_scope=RecoveryScope.NONE, nonce=n_fg.nonce, expires_at=n_fg.expires_at,
            )
            with pytest.raises(BrainError) as exc_temp:
                rt_dr.policy.reconcile_skill_blocks(
                    store=temp_conn, base_policy_revision=pol_rev, base_restore_epoch=ep_dr,
                    snapshot_coverage_digest=subj_forged, published=(), approval=apr_fg,
                    signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                    confirmed_active_refs=(SkillRef("sk-temp", ep_dr, 1, fake_dig),),
                )
            assert exc_temp.value.code is ErrorCode.REVISION_CONFLICT
            assert rt_dr.policy.is_skill_serving_blocked_by_dr_lock(ep_dr) is True
        finally:
            temp_conn.close()

        # C1: Hardlink / symlink alias brain.db in another directory with forged restore_epoch.json -> IDENTITY_MISMATCH
        alias_store_dir = trusted_tmp / "alias-dir" / "store"
        alias_store_dir.mkdir(parents=True)
        forged_epoch_val = ep_dr + 7
        (alias_store_dir / "restore_epoch.json").write_text(
            json.dumps({"restore_epoch": forged_epoch_val}), encoding="utf-8"
        )
        alias_hardlink = alias_store_dir / "brain.db"
        os.link(root_path / "store" / "brain.db", alias_hardlink)
        alias_targets: list[Path] = [alias_hardlink]
        alias_symlink = trusted_tmp / "alias-sym-dir" / "store" / "brain.db"
        alias_symlink.parent.mkdir(parents=True)
        try:
            os.symlink(root_path / "store" / "brain.db", alias_symlink)
            alias_targets.append(alias_symlink)
        except OSError:
            pass
        for bad_alias in alias_targets:
            with pytest.raises(BrainError) as exc_alias:
                rt_dr.policy.reconcile_skill_blocks(
                    store=bad_alias, base_policy_revision=pol_rev, base_restore_epoch=forged_epoch_val,
                    snapshot_coverage_digest=subj_ok, published=(), approval=apr_mem,
                    signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                    reapplied_quarantines=(ref_res,), reapplied_quarantined_digests=(res_dig,),
                    confirmed_active_refs=(ref_ow, ref_pj, ref_lp),
                )
            assert exc_alias.value.code is ErrorCode.IDENTITY_MISMATCH

        # C1: Spoofed Store-like object with schema_version=4 targeting v13 DataRoot lacking restore_epoch.json
        # MUST read main.meta schema_version=13 (never trust caller store.schema_version) -> INTEGRITY_FAILURE!
        spoof_ep_path = rt_dr.root.restore_epoch_path
        spoof_ep_bak = spoof_ep_path.read_bytes()
        spoof_ep_path.unlink()
        try:
            class _SpoofStore:
                root = rt_dr.root
                schema_version = 4

            with pytest.raises(BrainError) as exc_spoof:
                rt_dr.policy.reconcile_skill_blocks(
                    store=_SpoofStore(), base_policy_revision=pol_rev, base_restore_epoch=ep_dr,
                    snapshot_coverage_digest=subj_ok, published=(), approval=apr_mem,
                    signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                    reapplied_quarantines=(ref_res,), reapplied_quarantined_digests=(res_dig,),
                    confirmed_active_refs=(ref_ow, ref_pj, ref_lp),
                )
            assert exc_spoof.value.code is ErrorCode.INTEGRITY_FAILURE
        finally:
            spoof_ep_path.write_bytes(spoof_ep_bak)

        # C1: Junction / directory symlink replacing store/ with same path spelling -> IDENTITY_MISMATCH!
        junc_root = trusted_tmp / "c1-junc-root"
        junc_root.mkdir()
        junc_store = junc_root / "store"
        junc_created = False
        try:
            os.symlink(root_path / "store", junc_store, target_is_directory=True)
            junc_created = True
        except OSError:
            if sys.platform == "win32":
                mk = subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(junc_store), str(root_path / "store")],
                    capture_output=True, text=True, check=False,
                )
                junc_created = mk.returncode == 0
        assert junc_created, "failed to create test junction/symlink"
        from superbrain.storage._policy_skills_snapshot import read_live_store_snapshot_details as _read_snap_det

        junc_db = junc_store / "brain.db"
        with pytest.raises(BrainError) as exc_junc:
            _read_snap_det(
                junc_db,
                expected_store_id=store_id,
                expected_store_db=junc_db,
                expected_root=junc_root,
            )
        assert exc_junc.value.code is ErrorCode.IDENTITY_MISMATCH

        # C1: schema_version bounds (18-digit valid vs 19-digit, >4300-digit, Unicode digits, long ASCII non-digits)
        from superbrain.storage._policy_skills_snapshot import extract_live_store_snapshot_from_conn as _ex_snap

        overlong_conn = sqlite3.connect(str(root_path / "store" / "brain.db"), isolation_level=None)
        try:
            overlong_conn.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", ("9" * 18,))
            snap_18 = _ex_snap(overlong_conn, expected_store_id=store_id, epoch_root=rt_dr.root)
            assert snap_18[0] == ep_dr
            for bad_sv in ("1" + ("0" * 18), "9" * 4301, "\u0661\u0662", "a" * 10000):
                overlong_conn.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", (bad_sv,))
                with pytest.raises(BrainError) as exc_over_sv:
                    _ex_snap(overlong_conn, expected_store_id=store_id, epoch_root=rt_dr.root)
                assert exc_over_sv.value.code is ErrorCode.IDENTITY_MISMATCH, repr(bad_sv[:32])
        finally:
            overlong_conn.execute("UPDATE meta SET value = '18' WHERE key = 'schema_version'")
            overlong_conn.close()

        # C1: Concurrent uncommitted writer holding write lock on brain.db -> immediate REVISION_CONFLICT
        busy_conn = sqlite3.connect(str(root_path / "store" / "brain.db"), isolation_level=None)
        try:
            busy_conn.execute("BEGIN IMMEDIATE")
            with pytest.raises(BrainError) as exc_busy:
                rt_dr.policy.reconcile_skill_blocks(
                    store=rt_dr.root.store_db, base_policy_revision=pol_rev, base_restore_epoch=ep_dr,
                    snapshot_coverage_digest=subj_ok, published=(), approval=apr_mem,
                    signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                    reapplied_quarantines=(ref_res,), reapplied_quarantined_digests=(res_dig,),
                    confirmed_active_refs=(ref_ow, ref_pj, ref_lp),
                )
            assert exc_busy.value.code is ErrorCode.REVISION_CONFLICT
            assert rt_dr.policy.is_skill_serving_blocked_by_dr_lock(ep_dr) is True
        finally:
            if busy_conn.in_transaction:
                busy_conn.execute("ROLLBACK")
            busy_conn.close()

        # C1: Live Phase 1 -> Phase 2 mutation check -> if store snapshot mutates before lock acquires,
        # Phase 2 re-read under hold_live_store_snapshot_lock aborts REVISION_CONFLICT & keeps DR lock active.
        from contextlib import contextmanager as _cm

        import superbrain.storage._policy_skills as _ps_mod

        mid_b, mid_d = _skill_payload("# Mid Tx Skill\n\n## When to Use\nMid tx\n")
        ref_mid = SkillRef("sk-mid-tx", ep_dr, 1, mid_d)
        mutated_once = False
        orig_hold_lock: Any = None

        @_cm
        def _mutating_hold_lock(canon_db: Path):  # type: ignore[no-untyped-def]
            nonlocal mutated_once
            if not mutated_once:
                mutated_once = True
                sk_dr.create_and_activate_revision(
                    ref=ref_mid, family_id="fam-mid-tx", variant_key="default", owner_id="dan",
                    scope=SkillScope.PROJECT, repo_key=ws.repo_id, source=SkillSource.AGENT_REPORTED,
                    title="Mid Tx Skill", l0_summary="Mid", skill_md_bytes=mid_b, resources=(),
                    tags=(), capabilities=(), principal_id=prin.principal_id, approval_id="a-mid",
                    now=clock.now(),
                )
            with orig_hold_lock(canon_db) as snap_conn:
                yield snap_conn

        orig_hold_lock = _swap_attr(_ps_mod, "hold_live_store_snapshot_lock", _mutating_hold_lock)
        try:
            with pytest.raises(BrainError) as exc_mid:
                rt_dr.policy.reconcile_skill_blocks(
                    store=rt_dr.root.store_db, base_policy_revision=pol_rev, base_restore_epoch=ep_dr,
                    snapshot_coverage_digest=subj_ok, published=(), approval=apr_mem,
                    signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                    reapplied_quarantines=(ref_res,), reapplied_quarantined_digests=(res_dig,),
                    confirmed_active_refs=(ref_ow, ref_pj, ref_lp),
                )
            assert exc_mid.value.code is ErrorCode.REVISION_CONFLICT
            assert mutated_once is True
            assert rt_dr.policy.is_skill_serving_blocked_by_dr_lock(ep_dr) is True
        finally:
            _swap_attr(_ps_mod, "hold_live_store_snapshot_lock", orig_hold_lock)

        # Recompute manifest & approval over current live snapshot (including ref_mid), then unlock!
        all_dr_now = sk_dr.list_all_refs()
        assert set(all_dr_now) == {ref_ow, ref_pj, ref_res, ref_lp, ref_mid}
        subj_unlock = compute_skill_reconcile_manifest_digest(
            store_refs=all_dr_now, published=(),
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
        # Also inject mid-transaction concurrent writer race hook between Phase 2 read & policy.db commit:
        # a second connection attempting BEGIN IMMEDIATE fails OperationalError ("locked") while reconcile succeeds!
        orig_apply_reconcile: Any = None
        race_checked = False

        def _racing_apply_reconcile(*args: Any, **kwargs: Any) -> Any:
            nonlocal race_checked
            race_conn = sqlite3.connect(str(root_path / "store" / "brain.db"), isolation_level=None)
            try:
                race_conn.execute("PRAGMA busy_timeout=50")
                with pytest.raises(sqlite3.OperationalError) as exc_race:
                    race_conn.execute("BEGIN IMMEDIATE")
                assert "locked" in str(exc_race.value).lower() or "busy" in str(exc_race.value).lower()
                race_checked = True
            finally:
                if race_conn.in_transaction:
                    race_conn.execute("ROLLBACK")
                race_conn.close()
            return orig_apply_reconcile(*args, **kwargs)

        orig_apply_reconcile = _swap_attr(_ps_mod, "apply_reconcile_skill_blocks_in_tx", _racing_apply_reconcile)
        try:
            rt_dr.policy.reconcile_skill_blocks(
                store=rt_dr.root.store_db, base_policy_revision=pol_rev, base_restore_epoch=ep_dr,
                snapshot_coverage_digest=subj_unlock, published=(), approval=apr_unlock,
                signer_id=signer_id, channel=ApprovalChannel.SSH_KEY,
                reapplied_quarantines=(ref_res,), reapplied_quarantined_digests=(res_dig,),
                confirmed_active_refs=(ref_ow, ref_pj, ref_lp, ref_mid),
            )
        finally:
            _swap_attr(_ps_mod, "apply_reconcile_skill_blocks_in_tx", orig_apply_reconcile)
        assert race_checked is True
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

        # I6: Real _compute_target_stage_rows oracle on live_db_path + stage_db (zero mocking!):
        # 1) Reordered equivalent pins + unresolved losses -> 0 DB writes
        # 2) Resolved (resolved_at IS NOT NULL) live loss removes unresolved stage loss
        # 3) Single changed pin updates stage cleanly
        import sqlite3 as _sq

        from superbrain.storage._skill_restore import PIN_COLS, PIN_LOSS_COLS, SkillRestoreStageHook

        _, alt_d = _skill_payload("# Alt Pin\n\n## When to Use\nAlt\n")
        i6_stage_dir = trusted_tmp / "i6-stage-dir"
        i6_cas = i6_stage_dir / "cas"
        for dig_s in (ref_pj.digest, ref_lp.digest, alt_d):
            hex_s = dig_s.split(":", 1)[1]
            p_blob = i6_cas / hex_s[:2] / hex_s
            p_blob.parent.mkdir(parents=True, exist_ok=True)
            p_blob.write_bytes(b"blob-data")
        i6_live_path = trusted_tmp / "i6-live.db"
        i6_stage_path = trusted_tmp / "i6-stage.db"
        for dbp in (i6_live_path, i6_stage_path):
            c_init = _sq.connect(str(dbp))
            try:
                c_init.execute("PRAGMA journal_mode=WAL")
                c_init.execute(
                    "CREATE TABLE skill_pins (repo_id TEXT, family_id TEXT, owner_id TEXT, scope TEXT, "
                    "repo_key TEXT, variant_key TEXT, skill_id TEXT, revision_epoch INTEGER, revision INTEGER, "
                    "digest TEXT, pinned_at TEXT, pinned_by_principal TEXT, PRIMARY KEY (repo_id, family_id))"
                )
                c_init.execute(
                    "CREATE TABLE skill_pin_losses (repo_id TEXT, family_id TEXT, lost_skill_id TEXT, "
                    "lost_revision_epoch INTEGER, lost_revision INTEGER, lost_digest TEXT, "
                    "reason TEXT, detected_at TEXT, detected_restore_epoch INTEGER, "
                    "resolved_at TEXT, resolved_by_principal TEXT)"
                )
                c_init.execute(
                    "CREATE TABLE skill_revisions (skill_id TEXT, revision_epoch INTEGER, "
                    "revision INTEGER, digest TEXT, status TEXT, l1_ref TEXT, resources_json TEXT)"
                )
                for sr in (ref_pj, ref_lp, SkillRef("sk-alt", 0, 1, alt_d)):
                    c_init.execute(
                        "INSERT INTO skill_revisions VALUES (?, ?, ?, ?, 'active', ?, '[]')",
                        (sr.skill_id, sr.revision_epoch, sr.revision, sr.digest, sr.digest),
                    )
                c_init.commit()
            finally:
                c_init.close()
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
        l_1 = (
            ws.repo_id, "fam-l1", "sk-lost-1", 0, 1, alt_d,
            "lost_in_restore", "2026-12-01T00:00:00Z", 1, None, None,
        )
        l_2 = (
            ws.repo_id, "fam-l2", "sk-lost-2", 0, 1, res_dig,
            "lost_in_restore", "2026-12-01T00:00:00Z", 1, None, None,
        )

        live_conn_i6 = _sq.connect(str(i6_live_path))
        stage_db = _sq.connect(str(i6_stage_path))
        try:
            for p_row in (p_b, p_a):
                live_conn_i6.execute(f"INSERT INTO skill_pins ({PIN_COLS}) VALUES ({','.join('?' * 12)})", p_row)
            for l_row in (l_1, l_2):
                live_conn_i6.execute(
                    f"INSERT INTO skill_pin_losses ({PIN_LOSS_COLS}) VALUES ({','.join('?' * 11)})", l_row
                )
            live_conn_i6.commit()
            # Reversed insertion order in stage_db
            for p_row in (p_a, p_b):
                stage_db.execute(f"INSERT INTO skill_pins ({PIN_COLS}) VALUES ({','.join('?' * 12)})", p_row)
            for l_row in (l_2, l_1):
                stage_db.execute(f"INSERT INTO skill_pin_losses ({PIN_LOSS_COLS}) VALUES ({','.join('?' * 11)})", l_row)
            stage_db.commit()

            hook = SkillRestoreStageHook(rt_l1_chk.policy)
            before_chg = stage_db.total_changes
            hook.on_stage_store(
                i6_stage_dir, stage_db, now=clock.now(), restore_epoch=1, expired_holders=(),
                live_db_path=i6_live_path,
            )
            assert stage_db.total_changes == before_chg

            # Resolve l_2 in live_db -> unresolved l_2 in stage_db is removed cleanly
            live_conn_i6.execute(
                "UPDATE skill_pin_losses SET resolved_at = '2026-12-02T00:00:00Z', "
                "resolved_by_principal = ? WHERE family_id = 'fam-l2'",
                (prin.principal_id,),
            )
            live_conn_i6.commit()
            before_res = stage_db.total_changes
            hook.on_stage_store(
                i6_stage_dir, stage_db, now=clock.now(), restore_epoch=1, expired_holders=(),
                live_db_path=i6_live_path,
            )
            assert stage_db.total_changes > before_res
            rem_losses = stage_db.execute("SELECT family_id FROM skill_pin_losses").fetchall()
            assert [str(r[0]) for r in rem_losses] == ["fam-l1"]

            # Single changed pin in live_db -> updates stage_db
            live_conn_i6.execute(
                "UPDATE skill_pins SET skill_id = 'sk-alt', revision_epoch = 0, revision = 1, digest = ? "
                "WHERE family_id = 'fam-a'",
                (alt_d,),
            )
            live_conn_i6.commit()
            before_upd = stage_db.total_changes
            hook.on_stage_store(
                i6_stage_dir, stage_db, now=clock.now(), restore_epoch=1, expired_holders=(),
                live_db_path=i6_live_path,
            )
            assert stage_db.total_changes > before_upd
            pin_a_row = stage_db.execute("SELECT skill_id FROM skill_pins WHERE family_id = 'fam-a'").fetchone()
            assert pin_a_row == ("sk-alt",)
        finally:
            live_conn_i6.close()
            stage_db.close()
    finally:
        rt_l1_chk.close()

    # I9: Frozen bd4ef4b binary rejects (13, 10) & mixed pairs across low-level APIs, open_runtime & CLI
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

    def _read_lock_info(root_dir: Path) -> tuple[bytes, int, int, int]:
        import zlib as _zl

        raw = (root_dir / "writer.lock").read_bytes()
        assert len(raw) >= 513
        best_seq = -1
        best_epoch = 0
        best_hwm = 0
        valid_slots = 0
        for off in (1, 257):
            slot = raw[off : off + 256]
            if len(slot) < 256 or not any(slot):
                continue
            body, crc = slot[:252], slot[252:]
            if _zl.crc32(body).to_bytes(4, "big") != crc:
                continue
            data = json.loads(body.decode("ascii"))
            assert isinstance(data, dict)
            assert set(data.keys()) == {"seq", "writer_epoch", "trust_generation_hwm"}
            assert all(type(data[k]) is int and data[k] >= 0 for k in data)
            valid_slots += 1
            if int(data["seq"]) > best_seq:
                best_seq = int(data["seq"])
                best_epoch = int(data["writer_epoch"])
                best_hwm = int(data["trust_generation_hwm"])
        assert valid_slots >= 1
        return raw, best_seq, best_epoch, best_hwm

    def _assert_lock_monotonic(
        before: tuple[int, int, int], after: tuple[int, int, int], ctx: str = ""
    ) -> None:
        assert after[0] >= before[0], (ctx, "seq", before, after)
        assert after[1] >= before[1], (ctx, "writer_epoch", before, after)
        assert after[2] >= before[2], (ctx, "trust_generation_hwm", before, after)

    for bad_after in ((9, 8, 7), (11, 7, 7), (11, 9, 6), (11, 7, 6)):
        with pytest.raises(AssertionError):
            _assert_lock_monotonic((10, 8, 7), bad_after, "negative-twin")

    # Verify _read_lock_info rejects all corrupted CRC slots and falls back when only newer slot is corrupted
    bad_crc_dir = trusted_tmp / "bd-bad-crc-lock"
    bad_crc_dir.mkdir()
    orig_lock = bytearray((bd4ef4b_seed / "writer.lock").read_bytes())
    orig_lock[252] ^= 0xFF
    if len(orig_lock) >= 513:
        orig_lock[512] ^= 0xFF
    (bad_crc_dir / "writer.lock").write_bytes(bytes(orig_lock))
    with pytest.raises(AssertionError):
        _read_lock_info(bad_crc_dir)

    import zlib as _zl_fb

    fb_lock_dir = trusted_tmp / "bd-fallback-crc-lock"
    fb_lock_dir.mkdir()
    s0 = json.dumps({"seq": 5, "writer_epoch": 3, "trust_generation_hwm": 2}).encode("ascii").ljust(252, b" ")
    s1 = json.dumps({"seq": 6, "writer_epoch": 4, "trust_generation_hwm": 2}).encode("ascii").ljust(252, b" ")
    fb_buf = bytearray(b"\x00" + s0 + _zl_fb.crc32(s0).to_bytes(4, "big") + s1 + _zl_fb.crc32(s1).to_bytes(4, "big"))
    fb_buf[512] ^= 0xFF
    (fb_lock_dir / "writer.lock").write_bytes(bytes(fb_buf))
    assert _read_lock_info(fb_lock_dir)[1:] == (5, 3, 2)

    def _snap_hashes() -> dict[str, object]:
        return {
            "b_tree": _snapshot_root_tree(root_path),
            "s_tree": _snapshot_root_tree(bd4ef4b_seed),
        }

    # Mixed pairs (13, 8) and (11, 10) for low-level bd4ef4b probing
    mixed_13_8 = trusted_tmp / "bd4ef4b-mixed-13-8"
    mixed_11_10 = trusted_tmp / "bd4ef4b-mixed-11-10"
    shutil.copytree(bd4ef4b_seed, mixed_13_8)
    shutil.copytree(bd4ef4b_seed, mixed_11_10)
    with closing(sqlite3.connect(mixed_13_8 / "policy" / "policy.db")) as _mp:
        _mp.execute("UPDATE meta SET value='8' WHERE key IN ('schema_version','min_reader_version')")
        _mp.commit()
    with closing(sqlite3.connect(mixed_11_10 / "store" / "brain.db")) as _ms:
        _ms.execute("UPDATE meta SET value='11' WHERE key IN ('schema_version','min_reader_version')")
        _ms.commit()
    mixed_hashes_13_8 = _snapshot_root_tree(mixed_13_8)
    mixed_hashes_11_10 = _snapshot_root_tree(mixed_11_10)

    # Daemon config + CLI cert/key on bd4ef4b_seed for real CLI probes
    from superbrain.adapters.os.tls_material import create_store_tls
    from tests.support.kernel_auth import make_bootstrap_auth

    bd_tls_dir = trusted_tmp / "bd4ef4b-cli-tls"
    bd_auth = make_bootstrap_auth(
        store_id=seed_store_id,
        owner_id="dan",
        action="provision_tls",
        subject_id=seed_store_id,
        trust_generation=1,
        expires_at=clock.now() + dt.timedelta(hours=4),
        destination=bd_tls_dir,
    )
    bd_tls = create_store_tls(seed_store_id, bd_tls_dir, bd_auth, clock, adapters)
    bd_cert = bd_tls.cert_path
    bd_key = bd_tls.key_path
    bd_cfg_path = trusted_tmp / "bd4ef4b-cli-daemon.json"
    bd_cfg_path.write_text(
        json.dumps(
            {
                "version": 1,
                "data_root": str(bd4ef4b_seed),
                "expected_store_id": seed_store_id,
                "cert_path": str(bd_cert),
                "key_path": str(bd_key),
            }
        ),
        encoding="utf-8",
    )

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
        "from superbrain.storage.runtime import admit_existing_pair, open_runtime\n"
        "from superbrain.storage.store import Store\n"
        "from superbrain.storage.writer import acquire_writer\n"
        "from superbrain.composition.kernel_projections import kernel_store_extensions\n"
        f"root_path = Path({str(root_path)!r})\n"
        f"seed_root = Path({str(bd4ef4b_seed)!r})\n"
        f"m_13_8 = Path({str(mixed_13_8)!r})\n"
        f"m_11_10 = Path({str(mixed_11_10)!r})\n"
        f"seed_store_id = {seed_store_id!r}\n"
        f"s_bkp_v11 = Path({s_bkp_v11_str!r})\n"
        f"p_bkp_v8 = Path({p_bkp_v8_str!r})\n"
        "adapters = os_adapters()\n"
        "h, k = kernel_store_extensions()\n"
        "now = dt.datetime.now(dt.UTC)\n"
        "def _lock_payload(lock_p: Path) -> bytes:\n"
        "    with open(lock_p, 'rb') as _lf:\n"
        "        _lf.seek(1)\n"
        "        return _lf.read(512)\n"
        "class _PolId:\n"
        "    store_id = seed_store_id\n"
        "    schema_version = 10\n"
    )
    # 1) Low-level API probes (byte-identical writer.lock inside held lease & 0 writes across (13,10) & mixed pairs)
    low_level_probes: tuple[tuple[str, str], ...] = (
        (
            "low_level_open_migrate_restore",
            "root = DataRoot.at(seed_root)\n"
            "with acquire_writer(root, adapters) as lease:\n"
            "    lock_before = _lock_payload(root.lock_path)\n"
            "    for fn in (\n"
            "        lambda: Store.open(root, lease, adapters, policy=_PolId(), handlers=h, kinds=k,\n"
            "            migrations=KERNEL_STORE_MIGRATIONS),\n"
            "        lambda: PolicyStore.open(root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS),\n"
            "        lambda: migrate_database(root, lease, adapters, target='store',\n"
            "            migrations=KERNEL_STORE_MIGRATIONS, now=now),\n"
            "        lambda: migrate_database(root, lease, adapters, target='policy',\n"
            "            migrations=KERNEL_POLICY_MIGRATIONS, now=now),\n"
            "        lambda: restore_store(root, lease, adapters, s_bkp_v11, _PolId(), now=now,\n"
            "            migrations=KERNEL_STORE_MIGRATIONS),\n"
            "        lambda: restore_policy(root, lease, adapters, p_bkp_v8, store_id=seed_store_id,\n"
            "            now=now, migrations=KERNEL_POLICY_MIGRATIONS),\n"
            "    ):\n"
            "        try:\n"
            "            fn()\n"
            "            raise AssertionError('expected UNSUPPORTED_VERSION on seed_root')\n"
            "        except BrainError as exc:\n"
            "            assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
            "        assert _lock_payload(root.lock_path) == lock_before, 'writer.lock changed'\n"
            "r13_8 = DataRoot.at(m_13_8)\n"
            "lock_13_8 = r13_8.lock_path.read_bytes()\n"
            "try:\n"
            "    admit_existing_pair(m_13_8, seed_store_id, adapters, purpose='serve',\n"
            "        store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS)\n"
            "    raise AssertionError('expected UNSUPPORTED_VERSION admit on m_13_8')\n"
            "except BrainError as exc:\n"
            "    assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
            "assert r13_8.lock_path.read_bytes() == lock_13_8\n"
            "with acquire_writer(r13_8, adapters) as lease:\n"
            "    lb = _lock_payload(r13_8.lock_path)\n"
            "    for fn in (\n"
            "        lambda: Store.open(r13_8, lease, adapters, policy=_PolId(), handlers=h, kinds=k,\n"
            "            migrations=KERNEL_STORE_MIGRATIONS),\n"
            "        lambda: migrate_database(r13_8, lease, adapters, target='store',\n"
            "            migrations=KERNEL_STORE_MIGRATIONS, now=now),\n"
            "        lambda: restore_store(r13_8, lease, adapters, s_bkp_v11, _PolId(), now=now,\n"
            "            migrations=KERNEL_STORE_MIGRATIONS),\n"
            "    ):\n"
            "        try:\n"
            "            fn()\n"
            "            raise AssertionError('expected UNSUPPORTED_VERSION on m_13_8')\n"
            "        except BrainError as exc:\n"
            "            assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
            "        assert _lock_payload(r13_8.lock_path) == lb, 'writer.lock changed on m_13_8'\n"
            "r11_10 = DataRoot.at(m_11_10)\n"
            "lock_11_10 = r11_10.lock_path.read_bytes()\n"
            "try:\n"
            "    admit_existing_pair(m_11_10, seed_store_id, adapters, purpose='serve',\n"
            "        store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS)\n"
            "    raise AssertionError('expected UNSUPPORTED_VERSION admit on m_11_10')\n"
            "except BrainError as exc:\n"
            "    assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
            "assert r11_10.lock_path.read_bytes() == lock_11_10\n"
            "with acquire_writer(r11_10, adapters) as lease:\n"
            "    lb = _lock_payload(r11_10.lock_path)\n"
            "    for fn in (\n"
            "        lambda: PolicyStore.open(r11_10, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS),\n"
            "        lambda: migrate_database(r11_10, lease, adapters, target='policy',\n"
            "            migrations=KERNEL_POLICY_MIGRATIONS, now=now),\n"
            "        lambda: restore_policy(r11_10, lease, adapters, p_bkp_v8, store_id=seed_store_id,\n"
            "            now=now, migrations=KERNEL_POLICY_MIGRATIONS),\n"
            "    ):\n"
            "        try:\n"
            "            fn()\n"
            "            raise AssertionError('expected UNSUPPORTED_VERSION on m_11_10')\n"
            "        except BrainError as exc:\n"
            "            assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
            "        assert _lock_payload(r11_10.lock_path) == lb, 'writer.lock changed on m_11_10'\n",
        ),
        (
            "backup_gc_low_level",
            "s_root = DataRoot.at(seed_root)\n"
            "with acquire_writer(s_root, adapters) as lease:\n"
            "    lock_before = _lock_payload(s_root.lock_path)\n"
            "    try:\n"
            "        pol = PolicyStore.open(s_root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)\n"
            "        create_policy_backup(pol, adapters, now)\n"
            "        raise AssertionError('bd4ef4b policy backup should reject')\n"
            "    except BrainError as exc:\n"
            "        assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
            "    try:\n"
            "        st = Store.open(s_root, lease, adapters, policy=_PolId(), handlers=h, kinds=k,\n"
            "            migrations=KERNEL_STORE_MIGRATIONS)\n"
            "        st.cas.collect_garbage(now=now)\n"
            "        raise AssertionError('bd4ef4b gc should reject')\n"
            "    except BrainError as exc:\n"
            "        assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
            "    assert _lock_payload(s_root.lock_path) == lock_before\n",
        ),
    )
    for label, snippet in low_level_probes:
        proc = subprocess.run(
            [sys.executable, "-c", probe_header + snippet + f"print('OK:{label}')\n"],
            env=env_bd, capture_output=True, text=True, check=False,
        )
        assert proc.returncode == 0 and f"OK:{label}" in proc.stdout, (label, proc.stderr + proc.stdout)
        assert _snap_hashes() == baseline_hashes, f"bd4ef4b mutated DB/CAS during {label}"
        assert _snapshot_root_tree(mixed_13_8) == mixed_hashes_13_8
        assert _snapshot_root_tree(mixed_11_10) == mixed_hashes_11_10

    # 2) open_runtime + interrupted staging + real bd4ef4b CLI probes (monotonic writer.lock, 0 DB/CAS writes)
    _, seq_b_before, ep_b_before, hwm_b_before = _read_lock_info(root_path)
    _, seq_s_before, ep_s_before, hwm_s_before = _read_lock_info(bd4ef4b_seed)
    open_rt_snippet = (
        "for tgt_root in (root_path, seed_root):\n"
        "    try:\n"
        "        open_runtime(tgt_root, adapters, handlers=h, kinds=k, "
        "store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS)\n"
        "        raise AssertionError('bd4ef4b open_runtime should reject')\n"
        "    except BrainError as exc:\n"
        "        assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
    )
    proc_rt = subprocess.run(
        [sys.executable, "-c", probe_header + open_rt_snippet + "print('OK:open_runtime')\n"],
        env=env_bd, capture_output=True, text=True, check=False,
    )
    assert proc_rt.returncode == 0 and "OK:open_runtime" in proc_rt.stdout, proc_rt.stderr + proc_rt.stdout
    assert _snap_hashes() == baseline_hashes
    _, seq_b_after, ep_b_after, hwm_b_after = _read_lock_info(root_path)
    _, seq_s_after, ep_s_after, hwm_s_after = _read_lock_info(bd4ef4b_seed)
    _assert_lock_monotonic((seq_b_before, ep_b_before, hwm_b_before), (seq_b_after, ep_b_after, hwm_b_after), "bd-rt-b")
    _assert_lock_monotonic((seq_s_before, ep_s_before, hwm_s_before), (seq_s_after, ep_s_after, hwm_s_after), "bd-rt-s")
    seq_s_before, ep_s_before, hwm_s_before = seq_s_after, ep_s_after, hwm_s_after

    apr_dummy_path = trusted_tmp / "bd4ef4b-dummy-apr.json"
    apr_dummy_path.write_text(json.dumps({"approval": {}}), encoding="utf-8")
    raw_lock_before_cli = (bd4ef4b_seed / "writer.lock").read_bytes()
    for cli_label, cli_args in (
        ("cli_serve", ["serve", "--config", str(bd_cfg_path)]),
        ("cli_migrate", ["migrate", "--offline", "--config", str(bd_cfg_path)]),
        (
            "cli_restore_store_preview",
            [
                "restore", "--offline", "--preview", "--kind", "store",
                "--backup", str(s_bkp_v11_str), "--config", str(bd_cfg_path),
            ],
        ),
        (
            "cli_restore_policy_preview",
            [
                "restore", "--offline", "--preview", "--kind", "policy",
                "--backup", str(p_bkp_v8_str), "--config", str(bd_cfg_path),
            ],
        ),
        (
            "cli_restore_store_apply",
            [
                "restore", "--offline", "--kind", "store", "--backup", str(s_bkp_v11_str),
                "--approval-file", str(apr_dummy_path), "--config", str(bd_cfg_path),
            ],
        ),
    ):
        cli_runner = (
            "import superbrain.cli.main as cm, superbrain.composition.owner_entry as oe\n"
            f"assert oe.__file__.startswith({str(bd4ef4b_src)!r}), oe.__file__\n"
            f"mod, args = cm._parse_cli_args({cli_args!r})\n"
            "assert mod == 'superbrain.composition.owner_entry'\n"
            "raise SystemExit(oe.main(args))\n"
        )
        cli_proc = subprocess.run(
            [sys.executable, "-c", cli_runner],
            env=env_bd, capture_output=True, text=True, check=False,
        )
        assert cli_proc.returncode == 1 and ErrorCode.UNSUPPORTED_VERSION.value in cli_proc.stderr, (
            cli_label, cli_proc.returncode, cli_proc.stderr + cli_proc.stdout
        )
        assert _snap_hashes() == baseline_hashes, f"bd4ef4b CLI mutated files on {cli_label}"
        _, seq_s_now, ep_s_now, hwm_s_now = _read_lock_info(bd4ef4b_seed)
        _assert_lock_monotonic((seq_s_before, ep_s_before, hwm_s_before), (seq_s_now, ep_s_now, hwm_s_now), cli_label)
        assert (bd4ef4b_seed / "writer.lock").read_bytes() == raw_lock_before_cli, (
            cli_label, "expected byte-identical writer.lock on bd4ef4b CLI preflight rejection"
        )
        seq_s_before, ep_s_before, hwm_s_before = seq_s_now, ep_s_now, hwm_s_now

    # Interrupted staging Case A (live present + store.restoring/partial.txt):
    # bd4ef4b moves store.restoring -> store.restoring.abandoned-* without touching DB/CAS/epoch/backups, then refuses!
    staged_root = trusted_tmp / "bd4ef4b-interrupted-stage"
    shutil.copytree(bd4ef4b_seed, staged_root)
    (staged_root / "store.restoring").mkdir()
    (staged_root / "store.restoring" / "partial.txt").write_bytes(b"leftover")
    (staged_root / "store.restoring" / "nested-empty").mkdir()
    staged_stage_a = _snapshot_root_tree(staged_root / "store.restoring", exclude_root_lock=False)
    assert ("nested-empty", "dir") in staged_stage_a
    live_snap_a = _snapshot_root_tree(staged_root, exclude_top_exact=("store.restoring",))
    _, seq_st_before, ep_st_before, hwm_st_before = _read_lock_info(staged_root)
    st_proc = subprocess.run(
        [
            sys.executable, "-c",
            probe_header
            + f"st_r = Path({str(staged_root)!r})\n"
            + "try:\n"
            + "    open_runtime(st_r, adapters, handlers=h, kinds=k, "
            + "store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS)\n"
            + "    raise AssertionError('expected UNSUPPORTED_VERSION')\n"
            + "except BrainError as exc:\n"
            + "    assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
            + "print('OK:stage-a')\n",
        ],
        env=env_bd, capture_output=True, text=True, check=False,
    )
    assert st_proc.returncode == 0 and "OK:stage-a" in st_proc.stdout, st_proc.stderr + st_proc.stdout
    assert not (staged_root / "store.restoring").exists()
    abandoned_dirs = [p for p in staged_root.iterdir() if p.name.startswith("store.restoring.abandoned-")]
    assert len(abandoned_dirs) == 1
    assert (abandoned_dirs[0] / "partial.txt").read_bytes() == b"leftover"
    assert _snapshot_root_tree(abandoned_dirs[0], exclude_root_lock=False) == staged_stage_a
    # Negative oracle check on the quarantined Case A subtree: extra empty dir inside abandoned-* is detected.
    _q_extra = abandoned_dirs[0] / "extra-empty-q"
    _q_extra.mkdir()
    assert _snapshot_root_tree(abandoned_dirs[0], exclude_root_lock=False) != staged_stage_a
    _q_extra.rmdir()
    assert _snapshot_root_tree(abandoned_dirs[0], exclude_root_lock=False) == staged_stage_a
    after_snap_a = _snapshot_root_tree(staged_root, exclude_top_prefixes=("store.restoring.abandoned-",))
    assert after_snap_a == live_snap_a
    # Codex R13-03: Capture full root tree including all quarantined store.restoring.abandoned-* directories.
    post_stage_a_full = _snapshot_root_tree(staged_root)
    _ab_extra_dir = staged_root / "store.restoring.abandoned-extra"
    _ab_extra_dir.mkdir()
    assert _snapshot_root_tree(staged_root) != post_stage_a_full
    _ab_extra_dir.rmdir()
    _ab_renamed = staged_root / "store.restoring.abandoned-renamed"
    abandoned_dirs[0].rename(_ab_renamed)
    assert _snapshot_root_tree(staged_root) != post_stage_a_full
    _ab_renamed.rename(abandoned_dirs[0])
    assert _snapshot_root_tree(staged_root) == post_stage_a_full
    # Reopen Case A root a second time and verify identical full/quarantined/live trees and monotonic writer.lock.
    _, seq_st_after, ep_st_after, hwm_st_after = _read_lock_info(staged_root)
    _assert_lock_monotonic(
        (seq_st_before, ep_st_before, hwm_st_before), (seq_st_after, ep_st_after, hwm_st_after), "stage-a"
    )
    st_rep = subprocess.run(
        [
            sys.executable, "-c",
            probe_header
            + f"st_r = Path({str(staged_root)!r})\n"
            + "try:\n"
            + "    open_runtime(st_r, adapters, handlers=h, kinds=k, "
            + "store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS)\n"
            + "    raise AssertionError('expected UNSUPPORTED_VERSION on Case A reopen')\n"
            + "except BrainError as exc:\n"
            + "    assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
            + "print('OK:stage-a-rep')\n",
        ],
        env=env_bd, capture_output=True, text=True, check=False,
    )
    assert st_rep.returncode == 0 and "OK:stage-a-rep" in st_rep.stdout, st_rep.stderr + st_rep.stdout
    assert _snapshot_root_tree(abandoned_dirs[0], exclude_root_lock=False) == staged_stage_a
    assert _snapshot_root_tree(staged_root, exclude_top_prefixes=("store.restoring.abandoned-",)) == live_snap_a
    assert _snapshot_root_tree(staged_root) == post_stage_a_full
    assert [p.name for p in staged_root.iterdir() if p.name.startswith("store.restoring.abandoned-")] == [
        abandoned_dirs[0].name
    ]
    _, seq_st_rep, ep_st_rep, hwm_st_rep = _read_lock_info(staged_root)
    _assert_lock_monotonic(
        (seq_st_after, ep_st_after, hwm_st_after), (seq_st_rep, ep_st_rep, hwm_st_rep), "stage-a-rep"
    )

    # Interrupted staging Case B (live store/ moved aside + store.restoring with READY marker & distinct DB marker):
    # bd4ef4b recover_interrupted_swaps publishes store.restoring -> store/ (preserving READY, distinct from replaced)
    staged_b = trusted_tmp / "bd4ef4b-interrupted-ready"
    shutil.copytree(bd4ef4b_seed, staged_b)
    shutil.move(str(staged_b / "store"), str(staged_b / "store.replaced-1"))
    shutil.copytree(bd4ef4b_seed / "store", staged_b / "store.restoring")
    from contextlib import closing as _closing_sb

    with _closing_sb(sqlite3.connect(str(staged_b / "store.restoring" / "brain.db"))) as _stb_conn:
        _stb_conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('probe_stage_marker', 'staged_ready_v1')"
        )
        _stb_conn.commit()
    (staged_b / "store.restoring" / "READY").write_text("ready\n", encoding="utf-8")
    # Also verify CLI serve, migrate, and restore on interrupted READY stages (store & policy, live present & moved)
    # reject UNSUPPORTED_VERSION BEFORE swap recovery with full recursive tree + writer.lock preservation.
    def _ready_tree_hashes(root_d: Path) -> list[tuple[str, str | _UnreadableTarget]]:
        return _snapshot_root_tree(root_d)

    for rdy_kind, rdy_live_moved in (
        ("store", False),
        ("store", True),
        ("policy", False),
        ("policy", True),
    ):
        staged_b_cli = trusted_tmp / f"bd4ef4b-rdy-{rdy_kind}-{'mv' if rdy_live_moved else 'live'}"
        shutil.copytree(bd4ef4b_seed, staged_b_cli)
        if rdy_live_moved:
            shutil.move(str(staged_b_cli / rdy_kind), str(staged_b_cli / f"{rdy_kind}.replaced-1"))
        shutil.copytree(bd4ef4b_seed / rdy_kind, staged_b_cli / f"{rdy_kind}.restoring")
        (staged_b_cli / f"{rdy_kind}.restoring" / "READY").write_text("ready\n", encoding="utf-8")
        stb_cli_lock = (staged_b_cli / "writer.lock").read_bytes()
        stb_cli_tree = _ready_tree_hashes(staged_b_cli)
        stb_cli_cfg = trusted_tmp / f"bd4ef4b-rdy-{rdy_kind}-{'mv' if rdy_live_moved else 'live'}.json"
        stb_cli_cfg.write_text(
            json.dumps({
                "version": 1, "data_root": str(staged_b_cli), "expected_store_id": seed_store_id,
                "cert_path": str(bd_cert), "key_path": str(bd_key),
            }),
            encoding="utf-8",
        )
        for st_c_args in (
            ["serve", "--config", str(stb_cli_cfg)],
            ["migrate", "--offline", "--config", str(stb_cli_cfg)],
            ["restore", "--offline", "--preview", "--kind", "store",
             "--backup", str(s_bkp_v11_str), "--config", str(stb_cli_cfg)],
            ["restore", "--offline", "--kind", "store", "--backup", str(s_bkp_v11_str),
             "--approval-file", str(apr_dummy_path), "--config", str(stb_cli_cfg)],
            ["restore", "--offline", "--preview", "--kind", "policy",
             "--backup", str(p_bkp_v8_str), "--config", str(stb_cli_cfg)],
            ["restore", "--offline", "--kind", "policy", "--backup", str(p_bkp_v8_str),
             "--approval-file", str(apr_dummy_path), "--config", str(stb_cli_cfg)],
        ):
            st_c = subprocess.run(
                [
                    sys.executable, "-c",
                    "import superbrain.cli.main as cm, superbrain.composition.owner_entry as oe\n"
                    f"assert oe.__file__.startswith({str(bd4ef4b_src)!r})\n"
                    f"mod, args = cm._parse_cli_args({st_c_args!r})\n"
                    "raise SystemExit(oe.main(args))\n",
                ],
                env=env_bd, capture_output=True, text=True, check=False,
            )
            assert st_c.returncode == 1 and ErrorCode.UNSUPPORTED_VERSION.value in st_c.stderr, (
                rdy_kind, rdy_live_moved, st_c_args, st_c.stderr
            )
            assert (staged_b_cli / f"{rdy_kind}.restoring" / "READY").is_file()
            assert _ready_tree_hashes(staged_b_cli) == stb_cli_tree
            assert (staged_b_cli / "writer.lock").read_bytes() == stb_cli_lock
    retired_store_b = _snapshot_root_tree(staged_b / "store.replaced-1", exclude_root_lock=False)
    expected_store_b = _snapshot_root_tree(staged_b / "store.restoring", exclude_root_lock=False)
    assert expected_store_b != retired_store_b
    expected_other_b = _snapshot_root_tree(staged_b, exclude_top_exact=("store.restoring",))
    _, seq_b2_before, ep_b2_before, hwm_b2_before = _read_lock_info(staged_b)
    stb_script = (
        probe_header
        + f"st_b = Path({str(staged_b)!r})\n"
        + "try:\n"
        + "    open_runtime(st_b, adapters, handlers=h, kinds=k, "
        + "store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS)\n"
        + "    raise AssertionError('expected UNSUPPORTED_VERSION')\n"
        + "except BrainError as exc:\n"
        + "    assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
        + "print('OK:stage-b')\n"
    )
    stb_proc = subprocess.run(
        [sys.executable, "-c", stb_script],
        env=env_bd, capture_output=True, text=True, check=False,
    )
    assert stb_proc.returncode == 0 and "OK:stage-b" in stb_proc.stdout, stb_proc.stderr + stb_proc.stdout
    assert not (staged_b / "store.restoring").exists() and (staged_b / "store").is_dir()
    assert (staged_b / "store" / "READY").is_file()
    actual_store_b = _snapshot_root_tree(staged_b / "store", exclude_root_lock=False)
    actual_other_b = _snapshot_root_tree(staged_b, exclude_top_exact=("store",))
    assert actual_store_b == expected_store_b
    assert actual_store_b != retired_store_b
    assert actual_other_b == expected_other_b
    _, seq_b2_after, ep_b2_after, hwm_b2_after = _read_lock_info(staged_b)
    _assert_lock_monotonic(
        (seq_b2_before, ep_b2_before, hwm_b2_before), (seq_b2_after, ep_b2_after, hwm_b2_after), "stage-b"
    )
    # Repeated open_runtime on staged_b preserves published tree and advances/maintains all 3 lock fields
    stb_rep = subprocess.run(
        [sys.executable, "-c", stb_script],
        env=env_bd, capture_output=True, text=True, check=False,
    )
    assert stb_rep.returncode == 0 and "OK:stage-b" in stb_rep.stdout, stb_rep.stderr + stb_rep.stdout
    assert _snapshot_root_tree(staged_b / "store", exclude_root_lock=False) == expected_store_b
    assert _snapshot_root_tree(staged_b, exclude_top_exact=("store",)) == expected_other_b
    _, seq_b2_rep, ep_b2_rep, hwm_b2_rep = _read_lock_info(staged_b)
    _assert_lock_monotonic(
        (seq_b2_after, ep_b2_after, hwm_b2_after), (seq_b2_rep, ep_b2_rep, hwm_b2_rep), "stage-b-rep"
    )

    # Seed real bd4ef4b (11, 8) store WITH real bd4ef4b lineage rows -> migrate offline to (13, 10) -> query & rebuild!
    bd_lin_root = trusted_tmp / "bd4ef4b-lineage-seed"
    lin_seed_script = (
        "import datetime as dt\n"
        "from pathlib import Path\n"
        "from superbrain.adapters.os import os_adapters\n"
        "from superbrain.composition.kernel_projections import kernel_store_extensions\n"
        "from superbrain.core.canonical import digest_bytes\n"
        "from superbrain.core.kernel import KernelRecord\n"
        "from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS\n"
        "from superbrain.storage.runtime import open_runtime\n"
        "from superbrain.storage.workspaces import KernelWorkspaceStore\n"
        f"root_dir = Path({str(bd_lin_root)!r})\n"
        "adapters = os_adapters()\n"
        "h, k = kernel_store_extensions()\n"
        "rt = open_runtime(root_dir, adapters, handlers=h, kinds=k, "
        "store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS)\n"
        "try:\n"
        "    ws = KernelWorkspaceStore(rt.store, rt.policy)\n"
        "    ws.transact(lambda tx: tx.append_record(KernelRecord('lineage.task_source_added', {\n"
        "        'task_id': 't-lin-bd', 'owner_id': 'dan', 'repo_id': 'r-lin',\n"
        "        'source_kind': 'lesson', 'source_id': 'les-1', 'source_revision': 1,\n"
        "        'source_digest': digest_bytes(b'l1'),\n"
        "    })))\n"
        "    print(rt.store.store_id)\n"
        "finally:\n"
        "    rt.close()\n"
    )
    lin_proc = subprocess.run(
        [sys.executable, "-c", lin_seed_script], env=env_bd, capture_output=True, text=True, check=False
    )
    assert lin_proc.returncode == 0, lin_proc.stderr + lin_proc.stdout
    lin_sid = lin_proc.stdout.strip().splitlines()[-1]
    from superbrain.composition.migrate_entry import migrate_offline as _mig_off

    _mig_off(
        DaemonConfig(1, bd_lin_root, lin_sid, bd_cert, bd_key),
        adapters,
    )
    rt_lin = open_kernel_job_runtime(bd_lin_root, adapters, role="bd-lin-up")
    try:
        from superbrain.storage.workspaces import KernelWorkspaceStore as _KWS

        kws_lin = _KWS(rt_lin.store, rt_lin.policy)
        assert rt_lin.store.schema_version == 18 and rt_lin.policy.schema_version == 15
        lin_set, _ = kws_lin.transact(lambda tx: tx.read_task_lineage("t-lin-bd"))
        assert len(lin_set) == 1
        assert rt_lin.store.rebuild_projections() is not None
        lin_set_post, _ = kws_lin.transact(lambda tx: tx.read_task_lineage("t-lin-bd"))
        assert len(lin_set_post) == 1
        projs = rt_lin.store._db.execute(
            "SELECT source_kind, source_id, source_revision, source_revision_epoch FROM p_task_lineage_sources"
        ).fetchall()
        assert len(projs) == 1 and projs[0] == ("lesson", "les-1", 1, -1)
        _ = dt
    finally:
        rt_lin.close()

    # Current-HEAD both-store live version fences (I9):
    # - restore_policy with genuine v10 policy backup rejects live (14, 10) store
    # - PolicyStore.open AND direct restore_store with genuine v13 store backup reject live (13, 11) policy
    #   with 0 writes and byte-identical writer.lock
    from superbrain.storage.layout import DataRoot as _HeadDR
    from superbrain.storage.policy_store import PolicyStore as _HeadPS
    from superbrain.storage.restore import restore_policy as _head_rp
    from superbrain.storage.restore import restore_store as _head_rs
    from superbrain.storage.writer import acquire_writer as _head_aw

    cur_fence_14_10 = trusted_tmp / "head-fence-14-10"
    cur_fence_13_11 = trusted_tmp / "head-fence-13-11"
    shutil.copytree(bd_lin_root, cur_fence_14_10)
    shutil.copytree(bd_lin_root, cur_fence_13_11)
    rt_cf_14 = open_kernel_job_runtime(cur_fence_14_10, adapters, role="cf-14-bkp")
    try:
        pb_v10 = create_policy_backup(rt_cf_14.policy, adapters, clock.now())
    finally:
        rt_cf_14.close()
    rt_cf_13 = open_kernel_job_runtime(cur_fence_13_11, adapters, role="cf-13-bkp")
    try:
        sb_v13 = create_store_backup(rt_cf_13.store, adapters, clock.now())
    finally:
        rt_cf_13.close()
    with _closing_sb(sqlite3.connect(str(cur_fence_14_10 / "store" / "brain.db"))) as _c14:
        _c14.execute("UPDATE meta SET value='19' WHERE key IN ('schema_version','min_reader_version')")
        _c14.commit()
    with _closing_sb(sqlite3.connect(str(cur_fence_13_11 / "policy" / "policy.db"))) as _c11:
        _c11.execute("UPDATE meta SET value='16' WHERE key IN ('schema_version','min_reader_version')")
        _c11.commit()

    def _full_dir_snap(d: Path) -> list[tuple[str, str | _UnreadableTarget]]:
        return _snapshot_root_tree(d)

    def _lock_slots(lp: Path) -> bytes:
        with open(lp, "rb") as _lf:
            _lf.seek(1)
            return _lf.read(512)

    snap_14_before = _full_dir_snap(cur_fence_14_10)
    snap_11_before = _full_dir_snap(cur_fence_13_11)
    dr14 = _HeadDR.at(cur_fence_14_10)
    with _head_aw(dr14, adapters) as l14:
        lk14_before = _lock_slots(dr14.lock_path)
        with pytest.raises(BrainError) as exc_rp14:
            _head_rp(
                dr14, l14, adapters, pb_v10, store_id=lin_sid, now=clock.now(),
                migrations=KERNEL_POLICY_MIGRATIONS,
            )
        assert exc_rp14.value.code is ErrorCode.UNSUPPORTED_VERSION
        assert _lock_slots(dr14.lock_path) == lk14_before
    assert _full_dir_snap(cur_fence_14_10) == snap_14_before

    class _FakePol10:
        store_id = lin_sid
        schema_version = 15

    dr11 = _HeadDR.at(cur_fence_13_11)
    with _head_aw(dr11, adapters) as l11:
        lk11_before = _lock_slots(dr11.lock_path)
        with pytest.raises(BrainError) as exc_ps11:
            _HeadPS.open(dr11, l11, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
        assert exc_ps11.value.code is ErrorCode.UNSUPPORTED_VERSION
        with pytest.raises(BrainError) as exc_rs11:
            _head_rs(
                dr11, l11, adapters, sb_v13, _FakePol10(),  # type: ignore[arg-type]
                now=clock.now(), migrations=KERNEL_STORE_MIGRATIONS,
            )
        assert exc_rs11.value.code is ErrorCode.UNSUPPORTED_VERSION
        assert _lock_slots(dr11.lock_path) == lk11_before
    assert _full_dir_snap(cur_fence_13_11) == snap_11_before

    # Codex R7 DR allow_corrupt_live=True live-store fence tests (API + CLI --preview / --approval-file):
    # Negatives: (1) readable wrong-store_id v13 -> INTEGRITY_FAILURE,
    #            (2) readable wrong-store_id v14 -> UNSUPPORTED_VERSION,
    #            (3) matching-store_id min_reader_version=14 -> UNSUPPORTED_VERSION.
    # Positives: (4) missing store.db, (5) corrupt non-SQLite store.db, (6) valid v13 store.db w/ missing policy.db.
    from superbrain.storage.restore import check_policy_restore_fences as _check_pol_dr
    from superbrain.storage.restore import check_store_restore_fences as _check_st_f

    dr_other_id = "01999999-8888-7777-8666-555555555555"
    dr_w13 = trusted_tmp / "dr-wrong-id-13"
    dr_w14 = trusted_tmp / "dr-wrong-id-14"
    dr_s14_r13_same = trusted_tmp / "dr-s14-r13-same"
    dr_s14_r13_other = trusted_tmp / "dr-s14-r13-other"
    dr_s14_r14_same = trusted_tmp / "dr-s14-r14-same"
    dr_s13_r14_inc = trusted_tmp / "dr-s13-r14-inconsistent"
    dr_miss_st = trusted_tmp / "dr-missing-store"
    dr_corr_st = trusted_tmp / "dr-corrupt-store"
    dr_ok_miss_pol = trusted_tmp / "dr-valid-v13-miss-pol"
    for d_dr in (
        dr_w13, dr_w14, dr_s14_r13_same, dr_s14_r13_other, dr_s14_r14_same,
        dr_s13_r14_inc, dr_miss_st, dr_corr_st, dr_ok_miss_pol,
    ):
        shutil.copytree(bd_lin_root, d_dr)
    with closing(sqlite3.connect(str(dr_w13 / "store" / "brain.db"))) as _cw13:
        _cw13.execute("UPDATE meta SET value = ? WHERE key = 'store_id'", (dr_other_id,))
        _cw13.commit()
    with closing(sqlite3.connect(str(dr_w14 / "store" / "brain.db"))) as _cw14:
        _cw14.execute("UPDATE meta SET value = ? WHERE key = 'store_id'", (dr_other_id,))
        _cw14.execute("UPDATE meta SET value = '19' WHERE key IN ('schema_version', 'min_reader_version')")
        _cw14.commit()
    with closing(sqlite3.connect(str(dr_s14_r13_same / "store" / "brain.db"))) as _cs14r13:
        _cs14r13.execute("UPDATE meta SET value = '19' WHERE key = 'schema_version'")
        _cs14r13.execute("UPDATE meta SET value = '18' WHERE key = 'min_reader_version'")
        _cs14r13.commit()
    with closing(sqlite3.connect(str(dr_s14_r13_other / "store" / "brain.db"))) as _cs14r13o:
        _cs14r13o.execute("UPDATE meta SET value = ? WHERE key = 'store_id'", (dr_other_id,))
        _cs14r13o.execute("UPDATE meta SET value = '19' WHERE key = 'schema_version'")
        _cs14r13o.execute("UPDATE meta SET value = '18' WHERE key = 'min_reader_version'")
        _cs14r13o.commit()
    with closing(sqlite3.connect(str(dr_s14_r14_same / "store" / "brain.db"))) as _cs14r14:
        _cs14r14.execute("UPDATE meta SET value = '19' WHERE key IN ('schema_version', 'min_reader_version')")
        _cs14r14.commit()
    with closing(sqlite3.connect(str(dr_s13_r14_inc / "store" / "brain.db"))) as _cs13r14:
        _cs13r14.execute("UPDATE meta SET value = '18' WHERE key = 'schema_version'")
        _cs13r14.execute("UPDATE meta SET value = '19' WHERE key = 'min_reader_version'")
        _cs13r14.commit()
    # Verify symmetric UNSUPPORTED_VERSION before store_id across BOTH check_store_restore_fences and
    # check_policy_restore_fences (including separated schema=19/reader=18 vs schema=19/reader=19),
    # plus inconsistent min_reader > schema_version -> INTEGRITY_FAILURE and target=13/10 reader fences.
    for _sym_dir in (dr_s14_r13_same, dr_s14_r13_other, dr_s14_r14_same, dr_w14):
        _sym_dr = _HeadDR.at(_sym_dir)
        with pytest.raises(BrainError) as _ex_sf:
            _check_st_f(_sym_dr, sb_v13, store_id=lin_sid, policy_schema=15, target=18)
        assert _ex_sf.value.code is ErrorCode.UNSUPPORTED_VERSION, (_sym_dir.name, _ex_sf.value.code)
        with pytest.raises(BrainError) as _ex_pf:
            _check_pol_dr(_sym_dr, store_id=lin_sid, target=15, allow_corrupt_live=False)
        assert _ex_pf.value.code is ErrorCode.UNSUPPORTED_VERSION, (_sym_dir.name, _ex_pf.value.code)
    # Inconsistent meta (schema=18 < min_reader=19): _meta raises INTEGRITY_FAILURE;
    # check_store_restore_fences(target>=3) tolerates corrupt target brain.db while
    # check_policy_restore_fences(allow_corrupt_live=False) rejects with INTEGRITY_FAILURE.
    _check_st_f(_HeadDR.at(dr_s13_r14_inc), sb_v13, store_id=lin_sid, policy_schema=15, target=18)
    with pytest.raises(BrainError) as _ex_inc_pol:
        _check_pol_dr(_HeadDR.at(dr_s13_r14_inc), store_id=lin_sid, target=15, allow_corrupt_live=False)
    assert _ex_inc_pol.value.code is ErrorCode.INTEGRITY_FAILURE
    with pytest.raises(BrainError) as _ex_t12:
        _check_st_f(_HeadDR.at(dr_ok_miss_pol), sb_v13, store_id=lin_sid, policy_schema=10, target=13)
    assert _ex_t12.value.code is ErrorCode.UNSUPPORTED_VERSION
    with pytest.raises(BrainError) as _ex_t9:
        _check_pol_dr(_HeadDR.at(dr_ok_miss_pol), store_id=lin_sid, target=10, allow_corrupt_live=False)
    assert _ex_t9.value.code is ErrorCode.UNSUPPORTED_VERSION
    for p_rm in (dr_miss_st / "store").glob("brain.db*"):
        p_rm.unlink()
    for p_rm in (dr_corr_st / "store").glob("brain.db*-*"):
        p_rm.unlink()
    (dr_corr_st / "store" / "brain.db").write_bytes(b"NOT_A_VALID_SQLITE_FILE")
    for dr_bad_dir in (
        dr_w13, dr_w14, dr_s14_r13_same, dr_s14_r13_other, dr_s14_r14_same, dr_ok_miss_pol,
    ):
        for p_rm in (dr_bad_dir / "policy").glob("policy.db*"):
            p_rm.unlink()

    for dr_neg_dir, exp_err in (
        (dr_w13, ErrorCode.INTEGRITY_FAILURE),
        (dr_w14, ErrorCode.UNSUPPORTED_VERSION),
        (dr_s14_r13_same, ErrorCode.UNSUPPORTED_VERSION),
        (dr_s14_r13_other, ErrorCode.UNSUPPORTED_VERSION),
        (dr_s14_r14_same, ErrorCode.UNSUPPORTED_VERSION),
    ):
        dr_neg = _HeadDR.at(dr_neg_dir)
        with pytest.raises(BrainError) as exc_dr_n:
            _check_pol_dr(dr_neg, store_id=lin_sid, target=15, allow_corrupt_live=True)
        assert exc_dr_n.value.code is exp_err, (dr_neg_dir.name, exc_dr_n.value.code)
        with _head_aw(dr_neg, adapters) as l_dr_n:
            with pytest.raises(BrainError) as exc_dr_rp:
                _head_rp(
                    dr_neg, l_dr_n, adapters, pb_v10, store_id=lin_sid, now=clock.now(),
                    migrations=KERNEL_POLICY_MIGRATIONS, allow_corrupt_live=True,
                )
            assert exc_dr_rp.value.code is exp_err, (dr_neg_dir.name, exc_dr_rp.value.code)
        # CLI preview + non-preview DR (missing policy.db) also reject with exp_err
        dr_cfg = trusted_tmp / f"dr-cli-{dr_neg_dir.name}.json"
        dr_cfg.write_text(
            json.dumps({
                "version": 1, "data_root": str(dr_neg_dir), "expected_store_id": lin_sid,
                "cert_path": str(bd_cert), "key_path": str(bd_key),
            }),
            encoding="utf-8",
        )
        dr_apr = trusted_tmp / f"dr-apr-{dr_neg_dir.name}.json"
        dr_apr.write_text(json.dumps({"approval": {}}), encoding="utf-8")
        for dr_cli_args in (
            ["restore", "--offline", "--preview", "--kind", "policy", "--backup", str(pb_v10), "--config", str(dr_cfg)],
            [
                "restore", "--offline", "--kind", "policy", "--backup", str(pb_v10),
                "--approval-file", str(dr_apr), "--config", str(dr_cfg),
            ],
        ):
            dr_cp = subprocess.run(
                [sys.executable, "-m", "superbrain.cli.main", *dr_cli_args],
                capture_output=True, text=True, check=False,
            )
            assert dr_cp.returncode == 1 and exp_err.value in dr_cp.stderr, (dr_neg_dir.name, dr_cli_args, dr_cp.stderr)

    # Positive DR controls: missing store.db, corrupt non-SQLite store.db,
    # valid v13 store.db w/ missing policy.db, and valid v13 store.db w/ corrupt policy.db
    dr_ok_corr_pol = trusted_tmp / "dr-valid-v13-corrupt-pol"
    shutil.copytree(dr_ok_miss_pol, dr_ok_corr_pol)
    (dr_ok_corr_pol / "policy" / "policy.db").write_bytes(b"NOT_SQLITE_POLICY")
    for dr_pos_dir, exp_pub in (
        (dr_miss_st, False),
        (dr_corr_st, False),
        (dr_ok_miss_pol, False),
        (dr_ok_corr_pol, True),
    ):
        if dr_pos_dir in (dr_miss_st, dr_corr_st):
            for p_rm in (dr_pos_dir / "policy").glob("policy.db*"):
                p_rm.unlink()
        dr_pos = _HeadDR.at(dr_pos_dir)
        gen_p, pub_p = _check_pol_dr(dr_pos, store_id=lin_sid, target=15, allow_corrupt_live=True)
        assert gen_p == 0 and pub_p is exp_pub, (dr_pos_dir.name, gen_p, pub_p, exp_pub)
        with _head_aw(dr_pos, adapters) as l_dr_p:
            rep_p = _head_rp(
                dr_pos, l_dr_p, adapters, pb_v10, store_id=lin_sid, now=clock.now(),
                migrations=KERNEL_POLICY_MIGRATIONS, allow_corrupt_live=True,
            )
            assert rep_p.trust_generation is not None and rep_p.trust_generation >= 1

    # Codex R8: online_preview_with_challenge must enforce _preflight_restore_fences BEFORE pol.issue_nonce
    # (0 approval_nonce rows written on failure across store v14, wrong store_id v13, and policy v11; +1 on valid).
    from superbrain.storage._maintenance_adapter import StorageMaintenanceAdapter as _HeadSMA

    _sma = _HeadSMA()

    def _nonce_cnt(p_dir: Path) -> int:
        with closing(sqlite3.connect(str(p_dir / "policy" / "policy.db"))) as _nc:
            return int(_nc.execute("SELECT COUNT(*) FROM approval_nonce").fetchone()[0])

    op_base_dir = trusted_tmp / "op-preview-base"
    shutil.copytree(bd_lin_root, op_base_dir)
    with closing(sqlite3.connect(str(op_base_dir / "policy" / "policy.db"))) as _obm:
        _obm.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('owner_id', 'dan')")
        _obm.commit()
    op_ok_dir = trusted_tmp / "op-preview-ok"
    shutil.copytree(op_base_dir, op_ok_dir)
    op_ok_dr = _HeadDR.at(op_ok_dir)
    op_pairs: tuple[tuple[Literal["store", "policy"], Path], ...] = (("store", sb_v13), ("policy", pb_v10))
    for op_tgt, op_bkp in op_pairs:
        before_nc = _nonce_cnt(op_ok_dir)
        with _head_aw(op_ok_dr, adapters) as l_op_ok:
            pol_op_ok = _HeadPS.open(op_ok_dr, l_op_ok, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
            try:
                prev_ok, issued_ok = _sma.online_preview_with_challenge(
                    op_ok_dr, l_op_ok, pol_op_ok, adapters,
                    target=op_tgt, backup=op_bkp, now=clock.now(),
                    store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS,
                )
                assert prev_ok.store_id == lin_sid and issued_ok.nonce
            finally:
                pol_op_ok.close()
        assert _nonce_cnt(op_ok_dir) == before_nc + 1, op_tgt

    for op_lbl, op_sql_target, op_sql, op_params, op_err in (
        (
            "store-v18", "store",
            "UPDATE meta SET value = '19' WHERE key IN ('schema_version', 'min_reader_version')", (),
            ErrorCode.UNSUPPORTED_VERSION,
        ),
        (
            "wrong-store-id", "store",
            "UPDATE meta SET value = ? WHERE key = 'store_id'", (dr_other_id,),
            ErrorCode.INTEGRITY_FAILURE,
        ),
        (
            "policy-v15", "policy",
            "UPDATE meta SET value = '16' WHERE key IN ('schema_version', 'min_reader_version')", (),
            ErrorCode.UNSUPPORTED_VERSION,
        ),
    ):
        op_bad_dir = trusted_tmp / f"op-preview-{op_lbl}"
        shutil.copytree(op_base_dir, op_bad_dir)
        op_bad_dr = _HeadDR.at(op_bad_dir)
        if op_sql_target == "store":
            with closing(sqlite3.connect(str(op_bad_dir / "store" / "brain.db"))) as _ob:
                _ob.execute(op_sql, op_params)
                _ob.commit()
        with _head_aw(op_bad_dr, adapters) as l_op_b:
            pol_op_b = _HeadPS.open(op_bad_dr, l_op_b, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
            try:
                if op_sql_target == "policy":
                    pol_op_b._db.execute(op_sql, op_params)
                    pol_op_b._db.commit()
                for op_tgt, op_bkp in op_pairs:
                    nc_before = int(pol_op_b._db.execute("SELECT COUNT(*) FROM approval_nonce").fetchone()[0])
                    with pytest.raises(BrainError) as exc_op_b:
                        _sma.online_preview_with_challenge(
                            op_bad_dr, l_op_b, pol_op_b, adapters,
                            target=op_tgt, backup=op_bkp, now=clock.now(),
                            store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS,
                        )
                    assert exc_op_b.value.code is op_err, (op_lbl, op_tgt, exc_op_b.value.code)
                    nc_after = int(pol_op_b._db.execute("SELECT COUNT(*) FROM approval_nonce").fetchone()[0])
                    assert nc_after == nc_before, (op_lbl, op_tgt, nc_before, nc_after)
            finally:
                pol_op_b.close()

    # Codex R9-02: preview_restore and offline_preview_with_challenge MUST run preflight under held writer lease
    # (mutations between entry and acquire_writer_unbumped must fail with +0 approval_nonce rows).
    import superbrain.storage._maintenance_adapter as _ma_mod

    _orig_acq_unbumped: Any = _get_attr(_ma_mod, "acquire_writer_unbumped")
    for off_tgt, off_bkp in op_pairs:
        off_ok_dir = trusted_tmp / f"r9-off-ok-{off_tgt}"
        shutil.copytree(op_base_dir, off_ok_dir)
        nc_ok0 = _nonce_cnt(off_ok_dir)
        prev_off = _sma.preview_restore(
            off_ok_dir, adapters, target=off_tgt, backup=off_bkp, store_id=lin_sid, now=clock.now(),
            store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS,
        )
        assert prev_off.store_id == lin_sid and _nonce_cnt(off_ok_dir) == nc_ok0
        prev_oc, iss_oc = _sma.offline_preview_with_challenge(
            off_ok_dir, adapters, target=off_tgt, backup=off_bkp, store_id=lin_sid, now=clock.now(),
            store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS,
        )
        assert prev_oc.store_id == lin_sid and iss_oc is not None and iss_oc.nonce
        assert _nonce_cnt(off_ok_dir) == nc_ok0 + 1

        for mut_lbl, mut_rel, mut_sql, mut_args, mut_err in (
            (
                "store-v18", Path("store") / "brain.db",
                "UPDATE meta SET value = '19' WHERE key IN ('schema_version', 'min_reader_version')", (),
                ErrorCode.UNSUPPORTED_VERSION,
            ),
            (
                "wrong-store-id", Path("store") / "brain.db",
                "UPDATE meta SET value = ? WHERE key = 'store_id'", (dr_other_id,),
                ErrorCode.INTEGRITY_FAILURE,
            ),
            (
                "policy-v15", Path("policy") / "policy.db",
                "UPDATE meta SET value = '16' WHERE key IN ('schema_version', 'min_reader_version')", (),
                ErrorCode.UNSUPPORTED_VERSION,
            ),
        ):
            for method_name in ("preview_restore", "offline_preview_with_challenge"):
                m_dir = trusted_tmp / f"r9-off-{off_tgt}-{mut_lbl}-{method_name[:4]}"
                shutil.copytree(op_base_dir, m_dir)
                nc_before = _nonce_cnt(m_dir)

                def _r9_race_acq(
                    rt_arg: object, os_arg: object,
                    *, _target_db: Path = m_dir / mut_rel, _sql: str = mut_sql, _args: tuple[object, ...] = mut_args,
                ) -> object:
                    with closing(sqlite3.connect(str(_target_db))) as _mc:
                        _mc.execute(_sql, _args)
                        _mc.commit()
                    return _orig_acq_unbumped(rt_arg, os_arg)

                _swap_attr(_ma_mod, "acquire_writer_unbumped", _r9_race_acq)
                try:
                    with pytest.raises(BrainError) as exc_off_m:
                        if method_name == "preview_restore":
                            _sma.preview_restore(
                                m_dir, adapters, target=off_tgt, backup=off_bkp, store_id=lin_sid, now=clock.now(),
                                store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS,
                            )
                        else:
                            _sma.offline_preview_with_challenge(
                                m_dir, adapters, target=off_tgt, backup=off_bkp, store_id=lin_sid, now=clock.now(),
                                store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS,
                            )
                    assert exc_off_m.value.code is mut_err, (off_tgt, mut_lbl, method_name, exc_off_m.value.code)
                    assert _nonce_cnt(m_dir) == nc_before, (off_tgt, mut_lbl, method_name)
                finally:
                    _swap_attr(_ma_mod, "acquire_writer_unbumped", _orig_acq_unbumped)

    # Codex R9-03 / R10-02: Tree snapshot oracle MUST detect empty directories across live,
    # *.restoring, and *.replaced-* (nested writer.lock & junctions are isolated in standalone tests below).
    r9_tree_probe = trusted_tmp / "r9-tree-oracle-probe"
    (r9_tree_probe / "store.restoring").mkdir(parents=True)
    (r9_tree_probe / "store.replaced-1").mkdir()
    r9_base_snap = _snapshot_root_tree(r9_tree_probe)
    for empty_p in (
        r9_tree_probe / "store.restoring.abandoned-empty",
        r9_tree_probe / "store.restoring" / "empty-sub",
        r9_tree_probe / "store.replaced-1" / "empty-replaced",
    ):
        empty_p.mkdir()
        assert _snapshot_root_tree(r9_tree_probe) != r9_base_snap, f"oracle missed empty dir {empty_p}"
        renamed_p = empty_p.with_name(empty_p.name + "-ren")
        empty_p.rename(renamed_p)
        assert _snapshot_root_tree(r9_tree_probe) != r9_base_snap
        renamed_p.rmdir()
        assert _snapshot_root_tree(r9_tree_probe) == r9_base_snap
    _ = shutil


def test_snapshot_root_tree_nested_writer_lock_isolated(trusted_tmp: Path) -> None:
    """Standalone R10-02 oracle check: ignore ONLY root writer.lock while hashing nested writer.lock."""
    probe = trusted_tmp / "r10-nested-lock"
    (probe / "store.restoring").mkdir(parents=True)
    (probe / "store.restoring" / "marker.txt").write_bytes(b"ok")
    (probe / "writer.lock").write_bytes(b"root-a")
    base = _snapshot_root_tree(probe)
    (probe / "writer.lock").write_bytes(b"root-b")
    assert _snapshot_root_tree(probe) == base
    assert _snapshot_root_tree(probe, exclude_root_lock=False) != _snapshot_root_tree(probe, exclude_root_lock=True)
    (probe / "store.restoring" / "writer.lock").write_bytes(b"nested-lock")
    after = _snapshot_root_tree(probe)
    assert after != base, "oracle missed nested store.restoring/writer.lock"
    assert ("store.restoring/writer.lock", f"file:{hashlib.sha256(b'nested-lock').hexdigest()}") in after


def test_snapshot_root_tree_junction_and_broken_symlink(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Standalone R10-02 oracle check: distinguish Windows junctions & broken symlinks from plain dirs/files."""
    import stat

    j_root = trusted_tmp / "r10-junction-probe"
    j_dir = j_root / "junc_dir"
    j_dir.mkdir(parents=True)
    assert _snapshot_root_tree(j_root) == [(".", "dir"), ("junc_dir", "dir")]

    orig_readlink = os.readlink
    orig_lstat = os.lstat
    cur_target = r"C:\target-a"
    monkeypatch.setattr(Path, "is_junction", lambda self: self.name == "junc_dir", raising=False)
    monkeypatch.setattr(os, "readlink", lambda p: cur_target if Path(p).name == "junc_dir" else orig_readlink(p))
    snap_ja = _snapshot_root_tree(j_root)
    assert snap_ja == [(".", "dir"), ("junc_dir", f"junction:{cur_target}")], snap_ja
    assert snap_ja != [(".", "dir"), ("junc_dir", "dir")]

    cur_target = r"C:\target-b"
    snap_jb = _snapshot_root_tree(j_root)
    assert snap_jb == [(".", "dir"), ("junc_dir", f"junction:{cur_target}")], snap_jb
    assert snap_jb != snap_ja

    # Verify lstat reparse fallback path when Path.is_junction is unavailable
    class _FakeReparseStat:
        st_mode = stat.S_IFDIR
        st_reparse_tag = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
        st_file_attributes = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

    monkeypatch.setattr(Path, "is_junction", None, raising=False)
    monkeypatch.setattr(
        os, "lstat",
        lambda p, *a, **kw: _FakeReparseStat() if Path(p).name == "junc_dir" else orig_lstat(p, *a, **kw),
    )
    assert _snapshot_root_tree(j_root) == [(".", "dir"), ("junc_dir", f"junction:{cur_target}")]

    # Verify broken symlink classification (deterministic probe + real OS symlink when permitted)
    sym_root = trusted_tmp / "r10-broken-symlink"
    sym_root.mkdir()
    dangling = sym_root / "dangling_det"
    dangling.write_bytes(b"placeholder")
    orig_is_symlink = Path.is_symlink
    orig_is_dir = Path.is_dir
    orig_is_file = Path.is_file
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "dangling_det" or orig_is_symlink(self))
    monkeypatch.setattr(Path, "is_dir", lambda self: False if self.name == "dangling_det" else orig_is_dir(self))
    monkeypatch.setattr(Path, "is_file", lambda self: False if self.name == "dangling_det" else orig_is_file(self))
    monkeypatch.setattr(
        os, "readlink",
        lambda p: "missing/target" if Path(p).name == "dangling_det" else orig_readlink(p),
    )
    snap_sym = _snapshot_root_tree(sym_root)
    assert snap_sym == [(".", "dir"), ("dangling_det", "symlink:missing/target")], snap_sym

    missing_dst = sym_root / "does_not_exist"
    monkeypatch.setattr(
        os,
        "readlink",
        lambda p: f"\\\\?\\{missing_dst}" if Path(p).name == "dangling_det" else orig_readlink(p),
    )
    snap_prefixed = _snapshot_root_tree(sym_root)
    assert ("dangling_det", f"symlink:\\\\?\\{missing_dst}") in snap_prefixed, snap_prefixed
    assert _matches_symlink_dst(snap_prefixed, "dangling_det", missing_dst, is_win=True) is True
    assert _matches_symlink_dst(snap_prefixed, "dangling_det", missing_dst, is_win=False) is False
    assert _matches_symlink_dst(snap_prefixed, "dangling_det", missing_dst) is (sys.platform == "win32"), snap_prefixed
    assert _matches_symlink_dst(snap_prefixed, "dangling_det", sym_root / "other_does_not_exist", is_win=True) is False
    assert (
        _matches_symlink_dst(
            [(".", "dir"), ("dangling_det", _UnreadableTarget("symlink"))],
            "dangling_det",
            missing_dst,
        )
        is False
    )
    assert _matches_symlink_dst([(".", "dir")], "dangling_det", missing_dst) is False
    assert (
        _matches_symlink_dst(
            [(".", "dir"), *([("dangling_det", f"symlink:{missing_dst}")] * 2)],
            "dangling_det",
            missing_dst,
        )
        is False
    )
    assert (
        _matches_symlink_dst(
            [
                (".", "dir"),
                ("dangling_det", f"symlink:{missing_dst}"),
                ("dangling_det", f"symlink:{sym_root / 'other'}"),
            ],
            "dangling_det",
            missing_dst,
        )
        is False
    )
    assert (
        _matches_symlink_dst(
            [(".", "dir"), ("dangling_det", f"symlink:{missing_dst}"), ("dangling_det", _UnreadableTarget("symlink"))],
            "dangling_det",
            missing_dst,
        )
        is False
    )


def test_snapshot_root_tree_real_broken_symlink(trusted_tmp: Path) -> None:
    """R10-02 native OS broken-symlink oracle check; never skipped in CI or on unexpected errors."""
    sym_root = trusted_tmp / "r10-real-broken-symlink"
    sym_root.mkdir()
    real_sym = sym_root / "real_dangling"
    missing_dst = sym_root / "does_not_exist"
    try:
        os.symlink(str(missing_dst), str(real_sym))
    except (OSError, NotImplementedError) as err:
        privilege_or_unsupported = (
            isinstance(err, NotImplementedError)
            or getattr(err, "winerror", None) == 1314
            or getattr(err, "errno", None)
            in (errno.EPERM, errno.EACCES, errno.ENOTSUP, getattr(errno, "EOPNOTSUPP", errno.ENOTSUP))
        )
        if os.environ.get("GITHUB_ACTIONS") != "true" and privilege_or_unsupported:
            pytest.skip(f"OS symlink creation unavailable in non-CI host: {type(err).__name__}")
        raise
    snap_real = _snapshot_root_tree(sym_root)
    assert _matches_symlink_dst(snap_real, "real_dangling", missing_dst), snap_real
    assert _matches_symlink_dst(snap_real, "real_dangling", sym_root / "other_does_not_exist") is False


def test_snapshot_root_tree_root_entry_type_and_unreadable_reparse(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Standalone R11-02 oracle check: detect root symlink/junction, unreadable targets, and non-mount reparse tags."""
    import stat

    # 1) Root directory itself vs symlink/junction with identical child tree
    rt_a = trusted_tmp / "r11-root-a"
    rt_b = trusted_tmp / "r11-root-b"
    for r_d in (rt_a, rt_b):
        r_d.mkdir()
        (r_d / "marker.txt").write_bytes(b"identical")
    snap_dir = _snapshot_root_tree(rt_a, exclude_root_lock=False)
    assert (".", "dir") in snap_dir

    orig_is_symlink = Path.is_symlink
    orig_is_junction = getattr(Path, "is_junction", None)
    orig_readlink = os.readlink
    orig_lstat = os.lstat

    monkeypatch.setattr(Path, "is_symlink", lambda self: self == rt_b or orig_is_symlink(self))
    monkeypatch.setattr(
        os, "readlink", lambda p: str(rt_a) if Path(p) == rt_b else orig_readlink(p)
    )
    snap_sym_root = _snapshot_root_tree(rt_b, exclude_root_lock=False)
    assert (".", f"symlink:{rt_a}") in snap_sym_root
    assert snap_sym_root != snap_dir

    monkeypatch.setattr(Path, "is_symlink", orig_is_symlink)
    monkeypatch.setattr(Path, "is_junction", lambda self: self == rt_b, raising=False)
    snap_junc_root = _snapshot_root_tree(rt_b, exclude_root_lock=False)
    assert (".", f"junction:{rt_a}") in snap_junc_root
    assert snap_junc_root != snap_dir

    # 2) Two unreadable junctions MUST NOT compare equal
    u_a = trusted_tmp / "r11-unreadable-a"
    u_b = trusted_tmp / "r11-unreadable-b"
    (u_a / "j").mkdir(parents=True)
    (u_b / "j").mkdir(parents=True)
    monkeypatch.setattr(Path, "is_junction", lambda self: self.name == "j", raising=False)

    def _raise_oserr(p: Any) -> str:
        if Path(str(p)).name == "j":
            raise OSError("cannot read target")
        return str(orig_readlink(p))

    orig_path_readlink = Path.readlink

    def _raise_path_readlink(self: Path) -> Path:
        if self.name == "j":
            raise OSError("cannot read target")
        return orig_path_readlink(self)

    monkeypatch.setattr(os, "readlink", _raise_oserr)
    monkeypatch.setattr(Path, "readlink", _raise_path_readlink)
    snap_ua = _snapshot_root_tree(u_a)
    snap_ub = _snapshot_root_tree(u_b)
    assert snap_ua != snap_ub and not (snap_ua == snap_ub)

    # 3) Non-mount reparse point (neither plain "dir" nor "junction:...") + unreadable comparison
    class _NonMountReparseStat:
        st_mode = stat.S_IFDIR
        st_reparse_tag = 0x80000018
        st_file_attributes = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

    if orig_is_junction is not None:
        monkeypatch.setattr(Path, "is_junction", orig_is_junction, raising=False)
    else:
        monkeypatch.delattr(Path, "is_junction", raising=False)
    monkeypatch.setattr(
        os, "lstat",
        lambda p, *a, **kw: _NonMountReparseStat() if Path(p).name == "j" else orig_lstat(p, *a, **kw),
    )
    snap_nm_unr_a = _snapshot_root_tree(u_a)
    snap_nm_unr_b = _snapshot_root_tree(u_b)
    assert snap_nm_unr_a != snap_nm_unr_b and not (snap_nm_unr_a == snap_nm_unr_b)
    assert all(not (name == "j" and val == "dir") for name, val in snap_nm_unr_a)
    assert all(
        not (name == "j" and isinstance(val, str) and val.startswith("junction:"))
        for name, val in snap_nm_unr_a
    )

    monkeypatch.setattr(os, "readlink", lambda p: "reparse/dst" if Path(p).name == "j" else orig_readlink(p))
    snap_nm_read = _snapshot_root_tree(u_a)
    assert ("j", "reparse:0x80000018:reparse/dst") in snap_nm_read


def test_snapshot_root_tree_enumeration_errors_fail_closed(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Standalone R12-02 oracle check: directory enumeration errors MUST fail closed instead of dropping children."""
    orig_scandir = os.scandir

    r_ok = trusted_tmp / "r12-enum-empty"
    r_pop = trusted_tmp / "r12-enum-pop"
    r_ok.mkdir()
    (r_pop / "sub" / "deep").mkdir(parents=True)
    (r_pop / "sub" / "deep" / "item.bin").write_bytes(b"payload")
    assert _snapshot_root_tree(r_ok) == [(".", "dir")]
    assert _snapshot_root_tree(r_ok) != _snapshot_root_tree(r_pop)

    # 1) PermissionError at root (both single call and comparison pair)
    def _deny_root(path: Any = ".") -> Any:
        if Path(str(path)) in (r_ok, r_pop):
            raise PermissionError("root scandir denied")
        return orig_scandir(path)

    monkeypatch.setattr(os, "scandir", _deny_root)
    with pytest.raises(PermissionError):
        _snapshot_root_tree(r_ok)
    with pytest.raises(PermissionError):
        assert _snapshot_root_tree(r_ok) == _snapshot_root_tree(r_pop)
    monkeypatch.undo()

    # 2) PermissionError at subdirectory (one snapshot vs both snapshots)
    def _deny_sub(path: Any = ".") -> Any:
        if Path(str(path)).name == "sub":
            raise PermissionError("sub scandir denied")
        return orig_scandir(path)

    monkeypatch.setattr(os, "scandir", _deny_sub)
    with pytest.raises(PermissionError):
        _snapshot_root_tree(r_pop)
    r_sub_other = trusted_tmp / "r12-enum-sub-other"
    (r_sub_other / "sub").mkdir(parents=True)
    with pytest.raises(PermissionError):
        assert _snapshot_root_tree(r_pop) == _snapshot_root_tree(r_sub_other)
    monkeypatch.undo()

    # 3) Simulated Case A quarantined subtree & Case B published subtree fail closed on scandir denial
    case_a_ab = trusted_tmp / "store.restoring.abandoned-1"
    case_b_pub = trusted_tmp / "store"
    (case_a_ab / "nested").mkdir(parents=True)
    (case_b_pub / "nested").mkdir(parents=True)
    for sub_root in (case_a_ab, case_b_pub):
        monkeypatch.setattr(
            os, "scandir",
            lambda p=".", _sr=sub_root: (_ for _ in ()).throw(PermissionError("denied"))
            if Path(str(p)) in (_sr, _sr / "nested")
            else orig_scandir(p),
        )
        with pytest.raises(PermissionError):
            _snapshot_root_tree(sub_root, exclude_root_lock=False)
        monkeypatch.undo()


def test_snapshot_root_tree_lstat_and_vanished_entry_errors_fail_closed(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Standalone R13-02 oracle check: lstat/vanished/mid-scandir errors MUST fail closed instead of returning other."""
    orig_lstat = os.lstat
    orig_scandir = os.scandir

    r_ok = trusted_tmp / "r13-lstat-empty"
    r_sub = trusted_tmp / "r13-lstat-sub"
    r_ok.mkdir()
    (r_sub / "sub" / "nested").mkdir(parents=True)
    (r_sub / "sub" / "nested" / "keep.bin").write_bytes(b"keep")
    assert _snapshot_root_tree(r_ok) == [(".", "dir")]

    # 1) os.lstat PermissionError at root AND at subdirectory MUST propagate immediately
    def _deny_lstat_root(path: object, *args: object, **kwargs: object) -> os.stat_result:
        if Path(str(path)) in (r_ok, r_sub):
            raise PermissionError("root lstat denied")
        return orig_lstat(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "lstat", _deny_lstat_root)
    with pytest.raises(PermissionError):
        _snapshot_root_tree(r_ok)
    with pytest.raises(PermissionError):
        assert _snapshot_root_tree(r_ok) == _snapshot_root_tree(r_sub)
    monkeypatch.undo()

    def _deny_lstat_sub(path: object, *args: object, **kwargs: object) -> os.stat_result:
        if Path(str(path)).name == "sub":
            raise PermissionError("sub lstat denied")
        return orig_lstat(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "lstat", _deny_lstat_sub)
    with pytest.raises(PermissionError):
        _snapshot_root_tree(r_sub)
    monkeypatch.undo()

    # 2) Entry vanishing (FileNotFoundError) after os.scandir yields it MUST propagate immediately
    def _vanish_lstat(path: object, *args: object, **kwargs: object) -> os.stat_result:
        if Path(str(path)).name == "keep.bin":
            raise FileNotFoundError("vanished after scandir")
        return orig_lstat(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "lstat", _vanish_lstat)
    with pytest.raises(FileNotFoundError):
        _snapshot_root_tree(r_sub)
    monkeypatch.undo()

    # 3) Mid-os.scandir OSError raised after yielding an initial entry MUST propagate immediately
    class _MidFailScan:
        def __init__(self, real_ctx: object) -> None:
            self._real_ctx = real_ctx

        def __enter__(self) -> object:
            inner = self._real_ctx.__enter__()  # type: ignore[attr-defined]
            entries = list(inner)

            def _gen() -> object:
                if entries:
                    yield entries[0]
                raise OSError("mid-scandir io error")

            return _gen()

        def __exit__(self, *exc: object) -> object:
            return self._real_ctx.__exit__(*exc)  # type: ignore[attr-defined]

    def _mid_fail_scandir(path: Any = ".") -> Any:
        ctx = orig_scandir(path)
        if Path(str(path)) == r_sub:
            return _MidFailScan(ctx)
        return ctx

    monkeypatch.setattr(os, "scandir", _mid_fail_scandir)
    with pytest.raises(OSError, match="mid-scandir io error"):
        _snapshot_root_tree(r_sub)
    monkeypatch.undo()

    # 4) Excluded top-level subtrees skip child classification cleanly; readable empty dir still works
    (r_sub / "excluded_top").mkdir()
    monkeypatch.setattr(
        os, "lstat",
        lambda p, *a, **kw: (_ for _ in ()).throw(PermissionError("denied"))
        if Path(str(p)).name == "excluded_top"
        else orig_lstat(p, *a, **kw),
    )
    snap_ex = _snapshot_root_tree(r_sub, exclude_top_exact=("excluded_top",))
    assert ("sub", "dir") in snap_ex
    monkeypatch.undo()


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
        "migrated", 11, 18
    )
    assert (report.policy_report.status, report.policy_report.from_version, report.policy_report.to_version) == (
        "migrated", 8, 15
    )
    assert read_schema_info(root.store_db) == SchemaInfo(18, 18, cfg.expected_store_id)
    assert read_schema_info(root.policy_db) == SchemaInfo(15, 15, cfg.expected_store_id)
    assert read_restore_epoch(root, schema_version=18, os_=adapters) == restore_epoch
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
    assert (no_op.store_report.from_version, no_op.policy_report.from_version) == (18, 15)
    assert set(root.backups_dir.iterdir()) == backups
    assert read_restore_epoch(root, schema_version=18, os_=adapters) == restore_epoch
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
            assert rep.to_version == (18 if new_target == "store" else 15)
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


def test_r4_v12_r1_upgrade_to_v13_and_04e51fc_rejection_and_null_budget(trusted_tmp: Path) -> None:
    """I4/I11 + R1(04e51fc) v12->v13 upgrade, NULL budget replay & 04e51fc version/rejection fences."""
    import json
    import os
    import subprocess
    import sys
    import tarfile

    from superbrain.application.handoff_service import HandoffKernelDomain
    from superbrain.composition.migrate_entry import migrate_offline
    from superbrain.core.canonical import canonical_json, digest_bytes
    from superbrain.core.ids import new_id as _nid
    from superbrain.core.kernel import DaemonConfig, LineageRef, ObjectRef, Scope
    from superbrain.storage.handoffs import HandoffStore
    from superbrain.storage.schema import SchemaInfo, read_schema_info
    from superbrain.storage.send_attempts import KernelSendAttemptStore
    from superbrain.storage.sessions import SessionStore
    from superbrain.storage.skills import SkillStore
    from superbrain.storage.workspaces import KernelWorkspaceStore

    clock = FakeClock(dt.datetime(2026, 12, 5, 14, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    repo_root = Path(__file__).resolve().parents[2]
    arch_04e = trusted_tmp / "04e51fc.tar"
    src_04e = trusted_tmp / "04e51fc-src"
    arch_res = subprocess.run(
        ["git", "-C", str(repo_root), "archive", "--format=tar", "-o", str(arch_04e), "04e51fc", "src"],
        capture_output=True, text=True, check=False,
    )
    assert arch_res.returncode == 0 and arch_04e.exists(), arch_res.stderr + arch_res.stdout
    src_04e.mkdir(parents=True, exist_ok=True)
    with tarfile.open(arch_04e, "r:") as tf:
        tf.extractall(src_04e)
    env_04e = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env_04e["PYTHONPATH"] = str(src_04e / "src")

    # 1) Create a current (13, 10) root and verify frozen 04e51fc rejects it cleanly across
    #    open_runtime, low-level Store/PolicyStore/migrate/restore/backup/gc, mixed pairs (13,9)/(12,10), and CLI!
    import sqlite3 as _sq_r1
    from contextlib import closing as _closing_04

    from superbrain.adapters.os.tls_material import create_store_tls as _mk_tls04
    from tests.support.kernel_auth import make_bootstrap_auth as _mk_ba04

    cur_root = trusted_tmp / "cur-13-10"
    rt_cur = open_kernel_job_runtime(cur_root, adapters, role="cur-13-10")
    cur_sid = rt_cur.store.store_id
    s_bkp_13 = create_store_backup(rt_cur.store, adapters, clock.now())
    p_bkp_10 = create_policy_backup(rt_cur.policy, adapters, clock.now())
    rt_cur.close()

    cur_tls_dir = trusted_tmp / "cur-04e-tls"
    cur_tls = _mk_tls04(
        cur_sid, cur_tls_dir,
        _mk_ba04(
            store_id=cur_sid, owner_id="dan", action="provision_tls", subject_id=cur_sid,
            trust_generation=1, expires_at=clock.now() + dt.timedelta(hours=4), destination=cur_tls_dir,
        ),
        clock, adapters,
    )
    cur_cfg = trusted_tmp / "cur-04e-daemon.json"
    cur_cfg.write_text(
        json.dumps({
            "version": 1, "data_root": str(cur_root), "expected_store_id": cur_sid,
            "cert_path": str(cur_tls.cert_path), "key_path": str(cur_tls.key_path),
        }),
        encoding="utf-8",
    )
    cur_apr = trusted_tmp / "cur-04e-apr.json"
    cur_apr.write_text(json.dumps({"approval": {}}), encoding="utf-8")

    cur_m13_9 = trusted_tmp / "cur-m-13-9"
    cur_m12_10 = trusted_tmp / "cur-m-12-10"
    shutil.copytree(cur_root, cur_m13_9)
    shutil.copytree(cur_root, cur_m12_10)
    with _closing_04(_sq_r1.connect(cur_m13_9 / "policy" / "policy.db")) as _cp:
        _cp.execute("UPDATE meta SET value='9' WHERE key IN ('schema_version','min_reader_version')")
        _cp.commit()
    with _closing_04(_sq_r1.connect(cur_m12_10 / "store" / "brain.db")) as _cs:
        _cs.execute("UPDATE meta SET value='12' WHERE key IN ('schema_version','min_reader_version')")
        _cs.commit()

    def _cur_tree(d: Path) -> list[tuple[str, str | _UnreadableTarget]]:
        return _snapshot_root_tree(d)

    cur_hashes_before = _cur_tree(cur_root)
    m13_9_before = _cur_tree(cur_m13_9)
    m12_10_before = _cur_tree(cur_m12_10)

    probe_04e = (
        "import datetime as dt\n"
        "from pathlib import Path\n"
        "from superbrain.adapters.os import os_adapters\n"
        "from superbrain.composition.kernel_projections import kernel_store_extensions\n"
        "from superbrain.core.errors import BrainError, ErrorCode\n"
        "from superbrain.storage.backup import create_policy_backup, create_store_backup\n"
        "from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS\n"
        "from superbrain.storage.layout import DataRoot\n"
        "from superbrain.storage.migrate import migrate_database\n"
        "from superbrain.storage.policy_store import PolicyStore\n"
        "from superbrain.storage.restore import restore_policy, restore_store\n"
        "from superbrain.storage.runtime import admit_existing_pair, open_runtime\n"
        "from superbrain.storage.store import Store\n"
        "from superbrain.storage.writer import acquire_writer\n"
        f"root = Path({str(cur_root)!r})\n"
        f"m139 = Path({str(cur_m13_9)!r})\n"
        f"m1210 = Path({str(cur_m12_10)!r})\n"
        f"sid = {cur_sid!r}\n"
        f"sb = Path({str(s_bkp_13)!r})\n"
        f"pb = Path({str(p_bkp_10)!r})\n"
        "adapters = os_adapters()\n"
        "h, k = kernel_store_extensions()\n"
        "now = dt.datetime.now(dt.UTC)\n"
        "class _P:\n"
        "    store_id = sid\n"
        "    schema_version = 10\n"
        "dr = DataRoot.at(root)\n"
        "with acquire_writer(dr, adapters) as lease:\n"
        "    with open(dr.lock_path, 'rb') as lf:\n"
        "        lf.seek(1)\n"
        "        lb = lf.read(512)\n"
        "    for fn in (\n"
        "        lambda: Store.open(dr, lease, adapters, policy=_P(), handlers=h, kinds=k, "
        "migrations=KERNEL_STORE_MIGRATIONS),\n"
        "        lambda: PolicyStore.open(dr, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS),\n"
        "        lambda: migrate_database(dr, lease, adapters, target='store', "
        "migrations=KERNEL_STORE_MIGRATIONS, now=now),\n"
        "        lambda: migrate_database(dr, lease, adapters, target='policy', "
        "migrations=KERNEL_POLICY_MIGRATIONS, now=now),\n"
        "        lambda: restore_store(dr, lease, adapters, sb, _P(), now=now, "
        "migrations=KERNEL_STORE_MIGRATIONS),\n"
        "        lambda: restore_policy(dr, lease, adapters, pb, store_id=sid, now=now, "
        "migrations=KERNEL_POLICY_MIGRATIONS),\n"
        "    ):\n"
        "        try:\n"
        "            fn()\n"
        "            raise AssertionError('expected UNSUPPORTED_VERSION')\n"
        "        except BrainError as exc:\n"
        "            assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
        "        with open(dr.lock_path, 'rb') as lf:\n"
        "            lf.seek(1)\n"
        "            assert lf.read(512) == lb\n"
        "for mix_tag, tgt_mix in (('13_9', m139), ('12_10', m1210)):\n"
        "    try:\n"
        "        admit_existing_pair(tgt_mix, sid, adapters, purpose='serve', "
        "store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS)\n"
        "        raise AssertionError('expected UNSUPPORTED_VERSION on mixed pair')\n"
        "    except BrainError as exc:\n"
        "        assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
        "    try:\n"
        "        open_runtime(tgt_mix, adapters, handlers=h, kinds=k, "
        "store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS)\n"
        "        raise AssertionError('expected UNSUPPORTED_VERSION on mixed open_runtime')\n"
        "    except BrainError as exc:\n"
        "        assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
        "    dr_mix = DataRoot.at(tgt_mix)\n"
        "    with acquire_writer(dr_mix, adapters) as mix_lease:\n"
        "        mix_fns = (\n"
        "            (\n"
        "                lambda: Store.open(dr_mix, mix_lease, adapters, policy=_P(), handlers=h, kinds=k, "
        "migrations=KERNEL_STORE_MIGRATIONS),\n"
        "                lambda: migrate_database(dr_mix, mix_lease, adapters, target='store', "
        "migrations=KERNEL_STORE_MIGRATIONS, now=now),\n"
        "                lambda: restore_store(dr_mix, mix_lease, adapters, sb, _P(), now=now, "
        "migrations=KERNEL_STORE_MIGRATIONS),\n"
        "            )\n"
        "            if mix_tag == '13_9'\n"
        "            else (\n"
        "                lambda: PolicyStore.open(dr_mix, mix_lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS),\n"
        "                lambda: migrate_database(dr_mix, mix_lease, adapters, target='policy', "
        "migrations=KERNEL_POLICY_MIGRATIONS, now=now),\n"
        "                lambda: restore_policy(dr_mix, mix_lease, adapters, pb, store_id=sid, now=now, "
        "migrations=KERNEL_POLICY_MIGRATIONS),\n"
        "            )\n"
        "        )\n"
        "        for fn_mix in mix_fns:\n"
        "            try:\n"
        "                fn_mix()\n"
        "                raise AssertionError(f'expected UNSUPPORTED_VERSION on mixed {mix_tag}')\n"
        "            except BrainError as exc:\n"
        "                assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
        "try:\n"
        "    open_runtime(root, adapters, handlers=h, kinds=k, "
        "store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS)\n"
        "    raise AssertionError('04e51fc should reject (13, 10)')\n"
        "except BrainError as exc:\n"
        "    assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
        "with acquire_writer(dr, adapters) as lease:\n"
        "    try:\n"
        "        pol = PolicyStore.open(dr, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)\n"
        "        create_policy_backup(pol, adapters, now)\n"
        "        raise AssertionError('04e51fc policy backup should reject')\n"
        "    except BrainError as exc:\n"
        "        assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
        "    try:\n"
        "        st = Store.open(dr, lease, adapters, policy=_P(), handlers=h, kinds=k, "
        "migrations=KERNEL_STORE_MIGRATIONS)\n"
        "        st.cas.collect_garbage(now=now)\n"
        "        raise AssertionError('04e51fc gc should reject')\n"
        "    except BrainError as exc:\n"
        "        assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
        "print('OK:04e51fc-rejected-13-10')\n"
    )
    res_04e = subprocess.run(
        [sys.executable, "-c", probe_04e], env=env_04e, capture_output=True, text=True, check=False
    )
    assert res_04e.returncode == 0 and "OK:04e51fc-rejected-13-10" in res_04e.stdout, res_04e.stderr + res_04e.stdout
    for c_args in (
        ["serve", "--config", str(cur_cfg)],
        ["migrate", "--offline", "--config", str(cur_cfg)],
        ["restore", "--offline", "--preview", "--kind", "store", "--backup", str(s_bkp_13), "--config", str(cur_cfg)],
        ["restore", "--offline", "--kind", "store", "--backup", str(s_bkp_13),
         "--approval-file", str(cur_apr), "--config", str(cur_cfg)],
    ):
        c04 = subprocess.run(
            [
                sys.executable, "-c",
                "import superbrain.cli.main as cm, superbrain.composition.owner_entry as oe\n"
                f"assert oe.__file__.startswith({str(src_04e)!r})\n"
                f"mod, args = cm._parse_cli_args({c_args!r})\n"
                "raise SystemExit(oe.main(args))\n",
            ],
            env=env_04e, capture_output=True, text=True, check=False,
        )
        assert c04.returncode == 1 and ErrorCode.UNSUPPORTED_VERSION.value in c04.stderr, (c_args, c04.stderr)
    assert _cur_tree(cur_root) == cur_hashes_before
    for mix_tag, mix_dir in (("m13_9", cur_m13_9), ("m12_10", cur_m12_10)):
        mix_cfg = trusted_tmp / f"cur-04e-{mix_tag}.json"
        mix_cfg.write_text(
            json.dumps({
                "version": 1, "data_root": str(mix_dir), "expected_store_id": cur_sid,
                "cert_path": str(cur_tls.cert_path), "key_path": str(cur_tls.key_path),
            }),
            encoding="utf-8",
        )
        for mc_args in (
            ["serve", "--config", str(mix_cfg)],
            ["migrate", "--offline", "--config", str(mix_cfg)],
            [
                "restore", "--offline", "--preview", "--kind", "store",
                "--backup", str(s_bkp_13), "--config", str(mix_cfg),
            ],
            [
                "restore", "--offline", "--kind", "store", "--backup", str(s_bkp_13),
                "--approval-file", str(cur_apr), "--config", str(mix_cfg),
            ],
            [
                "restore", "--offline", "--preview", "--kind", "policy",
                "--backup", str(p_bkp_10), "--config", str(mix_cfg),
            ],
            [
                "restore", "--offline", "--kind", "policy", "--backup", str(p_bkp_10),
                "--approval-file", str(cur_apr), "--config", str(mix_cfg),
            ],
        ):
            cmix = subprocess.run(
                [
                    sys.executable, "-c",
                    "import superbrain.cli.main as cm, superbrain.composition.owner_entry as oe\n"
                    f"assert oe.__file__.startswith({str(src_04e)!r})\n"
                    f"mod, args = cm._parse_cli_args({mc_args!r})\n"
                    "raise SystemExit(oe.main(args))\n",
                ],
                env=env_04e, capture_output=True, text=True, check=False,
            )
            assert cmix.returncode == 1 and ErrorCode.UNSUPPORTED_VERSION.value in cmix.stderr, (
                mix_tag, mc_args, cmix.stderr
            )
    assert _cur_tree(cur_m13_9) == m13_9_before
    assert _cur_tree(cur_m12_10) == m12_10_before
    assert read_schema_info(cur_root / "store" / "brain.db") == SchemaInfo(18, 18, cur_sid)

    # 2) Build exact Round-1 (12, 9) DB pair lacking source_revision_epoch, context_budget_tokens & grant_action
    r1_root = trusted_tmp / "r1-v12-root"
    rt_r1 = open_kernel_job_runtime(r1_root, adapters, role="r1-v12-seed")
    try:
        from superbrain.application.skills import SkillService
        from superbrain.core.kernel import Call, CallContext, Identity

        r1_sid = rt_r1.store.store_id
        prin = seed_principal_and_credential(
            rt_r1.policy, owner_id="dan", harness_id="claude-code", machine_id="m-r1"
        ).principal
        ws = register_workspace_direct(rt_r1, clock, prin, alias="ws-r1", checkout_dir=trusted_tmp / "chk-r1")
        rt_r1.store.reconcile_policy()
        SessionStore(rt_r1.store, rt_r1.policy).bind_session(
            principal_id=prin.principal_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            harness_id="claude-code", raw_session_id="RAW_R1_SID", now=clock.now(),
        )
        sk_r1 = SkillStore(rt_r1.store, rt_r1.policy)
        extra_refs: list[SkillRef] = []
        for idx_s in range(30):
            s_md, s_dig = _skill_payload(f"# Budget Skill {idx_s}\n\n## When to Use\nBudget {idx_s}\n")
            s_ref = SkillRef(f"sk-r1-b-{idx_s:02d}", 0, 1, s_dig)
            sk_r1.create_and_activate_revision(
                ref=s_ref, family_id=f"fam-r1-b-{idx_s:02d}", variant_key="default", owner_id="dan",
                scope=SkillScope.PROJECT, repo_key=ws.repo_id, source=SkillSource.AGENT_REPORTED,
                title=f"Budget Skill {idx_s}", l0_summary="B" * 520, skill_md_bytes=s_md, resources=(),
                tags=(), capabilities=(), principal_id=prin.principal_id, approval_id=f"a-r1-{idx_s}",
                now=clock.now(),
            )
            extra_refs.append(s_ref)

        ho_store = HandoffStore(rt_r1.store, rt_r1.policy)
        domain_r1 = HandoffKernelDomain(
            handoffs=ho_store,
            policy=rt_r1.policy,
            clock=clock,
            send_attempts=KernelSendAttemptStore(rt_r1.store, rt_r1.policy, writer_epoch=rt_r1.lease.epoch),
            skills=SkillService(skills=sk_r1, policy=rt_r1.policy, clock=clock),
        )
        kws_r1 = KernelWorkspaceStore(rt_r1.store, rt_r1.policy)
        ctx_r1 = CallContext(
            principal=prin,
            identity=Identity(store_id=r1_sid, writer_epoch=rt_r1.lease.epoch, instance_id="inst-r1"),
            deadline_ns=9_999_999_999_999,
            selected_scope=Scope(ws.repo_id, ws.checkout_id),
        )

        def _exec_r1(tool: str, args: dict[str, JsonValue]) -> dict[str, JsonValue]:
            eff = domain_r1.prepare_mutation(
                Call(tool=tool, arguments=args, correlation_id=None, selected_scope=ctx_r1.selected_scope),
                ctx_r1,
                now=clock.now(),
            )
            for blob in eff.blobs:
                rt_r1.store.cas.put(blob)
            res = kws_r1.transact(lambda tx: eff.apply(tx))
            return domain_r1.render_stored(res, prin, selected_scope=ctx_r1.selected_scope)

        prep_init = _exec_r1(
            "prepare_task",
            {
                "mode": "work", "workspace_id": ws.repo_id, "checkout_id": ws.checkout_id,
                "description": "R1 NULL budget seed", "idempotency_key": "r1-null-seed-init-0001",
            },
        )
        hl_init = prep_init["handoff_live"]
        assert isinstance(hl_init, dict)
        _exec_r1(
            "submit_episode",
            {
                "task_id": prep_init["task_id"], "session_id": "RAW_R1_SID",
                "workspace_id": ws.repo_id, "checkout_id": ws.checkout_id,
                "evidence": [], "base_revision": 0, "fence": hl_init["fence"],
                "handoff": {"working_goal": "Historical goal preserved before NULL budget replay"},
                "idempotency_key": "r1-null-seed-ep-0002",
            },
        )
        prep_null = _exec_r1(
            "prepare_task",
            {
                "mode": "work", "workspace_id": ws.repo_id, "checkout_id": ws.checkout_id,
                "task_id": prep_init["task_id"], "description": "R1 NULL budget delivery",
                "context_budget_tokens": 4000, "idempotency_key": "r1-null-budget-deliv-0003",
            },
        )
        d_null_id = str(prep_null["delivery_id"])
        # Ensure all 30 large-L0 active skills belong to d_null_id so cont+skills > _DEFAULT_BUDGET_TOKENS (4000 tok)
        with rt_r1.store.transaction() as txn:
            existing_skill_ids = {
                str(r[0])
                for r in txn.db.execute(
                    "SELECT skill_id FROM skill_delivery_items WHERE delivery_id = ?", (d_null_id,)
                ).fetchall()
            }
            next_ord = len(existing_skill_ids)
            for s_ref in extra_refs:
                if s_ref.skill_id in existing_skill_ids:
                    continue
                txn.db.execute(
                    "INSERT INTO skill_delivery_items "
                    "(delivery_id, item_order, skill_id, revision_epoch, revision, digest, "
                    "family_id, scope, status_at_delivery, read_mode) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, 'project', 'active', 'delivery')",
                    (
                        d_null_id, next_ord, s_ref.skill_id, s_ref.revision_epoch, s_ref.revision,
                        s_ref.digest, f"fam-r1-b-{next_ord:02d}",
                    ),
                )
                next_ord += 1
        _ = _nid
    finally:
        rt_r1.close()

    # Downgrade tables on r1_root to exact Round-1 (12, 9) shape (no source_revision_epoch/budget/grant_action)
    _st_c = _sq_r1.connect(r1_root / "store" / "brain.db")
    try:
        _st_c.execute("DROP TABLE p_task_lineage_sources")
        _st_c.execute(
            "CREATE TABLE p_task_lineage_sources ("
            "task_id TEXT NOT NULL, owner_id TEXT NOT NULL, repo_id TEXT NOT NULL, "
            "source_kind TEXT NOT NULL, source_id TEXT NOT NULL, source_revision INTEGER NOT NULL, "
            "source_digest TEXT NOT NULL, sequence INTEGER NOT NULL, "
            "PRIMARY KEY (task_id, owner_id, repo_id, source_kind, source_id, "
            "source_revision, source_digest))"
        )
        _st_c.execute("DROP TABLE p_field_lineage_sources")
        _st_c.execute(
            "CREATE TABLE p_field_lineage_sources ("
            "task_id TEXT NOT NULL, field_path_digest TEXT NOT NULL, owner_id TEXT NOT NULL, "
            "repo_id TEXT NOT NULL, source_kind TEXT NOT NULL, source_id TEXT NOT NULL, "
            "source_revision INTEGER NOT NULL, source_digest TEXT NOT NULL, sequence INTEGER NOT NULL, "
            "PRIMARY KEY (task_id, field_path_digest, owner_id, repo_id, source_kind, "
            "source_id, source_revision, source_digest))"
        )
        r1_d = digest_bytes(b"r1-lineage")
        _st_c.execute(
            "INSERT INTO p_task_lineage_sources VALUES ('t-r1-lin', 'dan', ?, 'skill', 'sk-r1', 1, ?, 1)",
            (ws.repo_id, r1_d),
        )
        _st_c.execute(
            "INSERT INTO p_field_lineage_sources VALUES ('t-r1-lin', 'fpd-1', 'dan', ?, 'skill', 'sk-r1', 1, ?, 1)",
            (ws.repo_id, r1_d),
        )
        _st_c.execute("ALTER TABLE deliveries DROP COLUMN context_budget_tokens")
        _st_c.execute("ALTER TABLE skill_revisions DROP COLUMN sections_json")
        _st_c.execute("ALTER TABLE skill_submission_outcomes DROP COLUMN checkout_id")
        _st_c.execute("UPDATE meta SET value='12' WHERE key IN ('schema_version','min_reader_version')")
        _st_c.commit()
    finally:
        _st_c.close()

    _pol_c = _sq_r1.connect(r1_root / "policy" / "policy.db")
    try:
        _pol_c.execute("DROP TABLE skill_activation_grants")
        _pol_c.execute(
            "CREATE TABLE skill_activation_grants ("
            "grant_id TEXT PRIMARY KEY, "
            "approval_id TEXT NOT NULL UNIQUE, "
            "skill_id TEXT NOT NULL, "
            "revision_epoch INTEGER NOT NULL CHECK (revision_epoch >= 0), "
            "revision INTEGER NOT NULL CHECK (revision >= 1), "
            "digest TEXT NOT NULL, "
            "family_id TEXT NOT NULL, "
            "variant_key TEXT NOT NULL, "
            "scope TEXT NOT NULL, "
            "repo_key TEXT NOT NULL, "
            "trust_generation INTEGER NOT NULL CHECK (trust_generation >= 1), "
            "expected_restore_epoch INTEGER NOT NULL DEFAULT 0 CHECK (expected_restore_epoch >= 0), "
            "signer_id TEXT, "
            "base_ref_json TEXT, "
            "intent_id TEXT NOT NULL DEFAULT '', "
            "state TEXT NOT NULL CHECK (state IN ('active', 'ended')), "
            "end_reason TEXT, "
            "opened_at TEXT NOT NULL, "
            "ended_at TEXT)"
        )
        _pol_c.execute(
            "INSERT INTO skill_activation_grants "
            "(grant_id, approval_id, skill_id, revision_epoch, revision, digest, family_id, variant_key, "
            "scope, repo_key, trust_generation, expected_restore_epoch, signer_id, base_ref_json, intent_id, "
            "state, end_reason, opened_at, ended_at) "
            "VALUES ('g-r1-rej', 'apr-r1-rej', 'sk-r1-pend', 0, 1, ?, 'fam-r1', 'default', 'project', ?, 1, 0, "
            "NULL, NULL, 'reject:r1-intent-1', 'active', NULL, '2026-12-05T14:00:00Z', NULL)",
            (digest_bytes(b"r1-pend"), ws.repo_id),
        )
        _pol_c.execute("UPDATE meta SET value='9' WHERE key IN ('schema_version','min_reader_version')")
        _pol_c.commit()
    finally:
        _pol_c.close()

    # Capture genuine 04e51fc-compatible (12, 9) store & policy backups from r1_root before upgrading to (13, 10)
    r1_bkp_proc = subprocess.run(
        [
            sys.executable, "-c",
            "import datetime as dt\n"
            "from pathlib import Path\n"
            "from superbrain.adapters.os import os_adapters\n"
            "from superbrain.composition.kernel_projections import kernel_store_extensions\n"
            "from superbrain.storage.backup import create_policy_backup, create_store_backup\n"
            "from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS\n"
            "from superbrain.storage.runtime import open_runtime\n"
            "adapters = os_adapters()\n"
            "h, k = kernel_store_extensions()\n"
            f"rt = open_runtime(Path({str(r1_root)!r}), adapters, handlers=h, kinds=k, "
            "store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS)\n"
            "try:\n"
            "    now = dt.datetime.now(dt.UTC)\n"
            "    sb12 = create_store_backup(rt.store, adapters, now)\n"
            "    pb9 = create_policy_backup(rt.policy, adapters, now)\n"
            "    print(f'BKP12={sb12}')\n"
            "    print(f'BKP9={pb9}')\n"
            "finally:\n"
            "    rt.close()\n",
        ],
        env=env_04e, capture_output=True, text=True, check=False,
    )
    assert r1_bkp_proc.returncode == 0, r1_bkp_proc.stderr + r1_bkp_proc.stdout
    bkp_kv = dict(ln.split("=", 1) for ln in r1_bkp_proc.stdout.splitlines() if "=" in ln)
    s_bkp_12 = Path(bkp_kv["BKP12"])
    p_bkp_9 = Path(bkp_kv["BKP9"])

    # Migrate Round-1 (12, 9) pair -> (13, 10)
    r1_cert = trusted_tmp / "r1.pem"
    r1_key = trusted_tmp / "r1.key"
    r1_cert.write_bytes(b"c")
    r1_key.write_bytes(b"k")
    mig_r1 = migrate_offline(DaemonConfig(1, r1_root, r1_sid, r1_cert, r1_key), adapters)
    assert (mig_r1.store_report.from_version, mig_r1.store_report.to_version) == (12, 18)
    assert (mig_r1.policy_report.from_version, mig_r1.policy_report.to_version) == (9, 15)
    assert read_schema_info(r1_root / "store" / "brain.db") == SchemaInfo(18, 18, r1_sid)
    assert read_schema_info(r1_root / "policy" / "policy.db") == SchemaInfo(15, 15, r1_sid)
    r1_up_probe = trusted_tmp / "r1-up-04e-probe"
    shutil.copytree(r1_root, r1_up_probe)

    rt_up = open_kernel_job_runtime(r1_root, adapters, role="r1-up-13-10")
    try:
        # Backfilled grant_action == 'reject'
        r1_grants = {g.grant_id: g for g in rt_up.policy.list_skill_activation_grants()}
        assert r1_grants["g-r1-rej"].grant_action == "reject"

        # Lineage projection upgraded & same-ref-different-epoch distinction works cleanly
        from superbrain.application._lineage_delivery import source_meta
        from superbrain.core.kernel import KernelRecord

        kws_up = KernelWorkspaceStore(rt_up.store, rt_up.policy)
        d_same = digest_bytes(b"same-digest-diff-epoch")
        ref_e0 = LineageRef(
            owner_id="dan", repo_id=ws.repo_id,
            source=ObjectRef(kind="skill", id="sk-r1-ep", revision_epoch=0, revision=2, digest=d_same),
        )
        ref_e1 = LineageRef(
            owner_id="dan", repo_id=ws.repo_id,
            source=ObjectRef(kind="skill", id="sk-r1-ep", revision_epoch=1, revision=2, digest=d_same),
        )

        def _rec_both(tx: object) -> None:
            for _r in (ref_e0, ref_e1):
                tx.append_record(KernelRecord("lineage.task_source_added", {"task_id": "t-r1-ep", **source_meta(_r)}))  # type: ignore[attr-defined]

        kws_up.transact(_rec_both)
        lin_before, _ = kws_up.transact(lambda tx: tx.read_task_lineage("t-r1-ep"))
        assert {r.source.revision_epoch for r in lin_before} == {0, 1}
        rt_up.store.rebuild_projections()
        lin_after, _ = kws_up.transact(lambda tx: tx.read_task_lineage("t-r1-ep"))
        assert {r.source.revision_epoch for r in lin_after} == {0, 1}

        # NULL-budget historical delivery replay enforces _DEFAULT_BUDGET_TOKENS -> drops oversized continuity
        domain_up = HandoffKernelDomain(
            handoffs=HandoffStore(rt_up.store, rt_up.policy),
            policy=rt_up.policy,
            clock=clock,
            send_attempts=KernelSendAttemptStore(rt_up.store, rt_up.policy, writer_epoch=rt_up.lease.epoch),
            skills=SkillService(skills=SkillStore(rt_up.store, rt_up.policy), policy=rt_up.policy, clock=clock),
        )
        from superbrain.core.kernel import StoredResult

        deliv_ref = ObjectRef(
            kind="delivery_result", id=d_null_id, revision=1, digest=digest_bytes(b"d")
        )
        rendered = domain_up.render_stored(
            StoredResult(
                result_id=d_null_id,
                assignment_id=None,
                refs=(deliv_ref,),
            ),
            prin,
            selected_scope=Scope(ws.repo_id, ws.checkout_id),
        )
        assert rendered["continuity"] == [] and len(rendered["skills"]) == 30  # type: ignore[arg-type]

        # Tampered v13 store missing deliveries.context_budget_tokens fails closed with INTEGRITY_FAILURE
        with rt_up.store.transaction() as txn:
            txn.db.execute("ALTER TABLE deliveries DROP COLUMN context_budget_tokens")
        with pytest.raises(BrainError) as exc_missing_col:
            HandoffStore(rt_up.store, rt_up.policy).read_delivery_outcome(
                d_null_id, owner_id="dan", principal_id=prin.principal_id,
                selected_scope=Scope(ws.repo_id, ws.checkout_id),
            )
        assert exc_missing_col.value.code is ErrorCode.INTEGRITY_FAILURE
    finally:
        rt_up.close()

    # Verify frozen 04e51fc rejects live upgraded (13, 10) & mixed pairs even when supplied genuine (12, 9) backups!
    r1_m13_9 = trusted_tmp / "r1-m-13-9"
    r1_m12_10 = trusted_tmp / "r1-m-12-10"
    shutil.copytree(r1_up_probe, r1_m13_9)
    shutil.copytree(r1_up_probe, r1_m12_10)
    with _closing_04(_sq_r1.connect(r1_m13_9 / "policy" / "policy.db")) as _rcp:
        _rcp.execute("UPDATE meta SET value='9' WHERE key IN ('schema_version','min_reader_version')")
        _rcp.commit()
    with _closing_04(_sq_r1.connect(r1_m12_10 / "store" / "brain.db")) as _rcs:
        _rcs.execute("UPDATE meta SET value='12' WHERE key IN ('schema_version','min_reader_version')")
        _rcs.commit()
    r1_probe_hashes = {
        lbl: _cur_tree(d) for lbl, d in (("13_10", r1_up_probe), ("13_9", r1_m13_9), ("12_10", r1_m12_10))
    }
    r1_probe_res = subprocess.run(
        [
            sys.executable, "-c",
            "import datetime as dt\n"
            "from pathlib import Path\n"
            "from superbrain.adapters.os import os_adapters\n"
            "from superbrain.composition.kernel_projections import kernel_store_extensions\n"
            "from superbrain.core.errors import BrainError, ErrorCode\n"
            "from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS\n"
            "from superbrain.storage.layout import DataRoot\n"
            "from superbrain.storage.restore import restore_policy, restore_store\n"
            "from superbrain.storage.runtime import open_runtime\n"
            "from superbrain.storage.writer import acquire_writer\n"
            f"sid = {r1_sid!r}\n"
            f"sb12 = Path({str(s_bkp_12)!r})\n"
            f"pb9 = Path({str(p_bkp_9)!r})\n"
            "adapters = os_adapters()\n"
            "h, k = kernel_store_extensions()\n"
            "now = dt.datetime.now(dt.UTC)\n"
            "class _P12:\n"
            "    store_id = sid\n"
            "    schema_version = 10\n"
            f"for rlbl, rp in (('13_10', Path({str(r1_up_probe)!r})), ('13_9', Path({str(r1_m13_9)!r})), "
            f"('12_10', Path({str(r1_m12_10)!r}))):\n"
            "    dr = DataRoot.at(rp)\n"
            "    with acquire_writer(dr, adapters) as lease:\n"
            "        fns = []\n"
            "        if rlbl in ('13_10', '13_9'):\n"
            "            fns.append(lambda: restore_store(dr, lease, adapters, sb12, _P12(), now=now, "
            "migrations=KERNEL_STORE_MIGRATIONS))\n"
            "        if rlbl in ('13_10', '12_10'):\n"
            "            fns.append(lambda: restore_policy(dr, lease, adapters, pb9, store_id=sid, now=now, "
            "migrations=KERNEL_POLICY_MIGRATIONS))\n"
            "        for fn in fns:\n"
            "            try:\n"
            "                fn()\n"
            "                raise AssertionError('expected UNSUPPORTED_VERSION with 12/9 backup on live target')\n"
            "            except BrainError as exc:\n"
            "                assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
            "    if rlbl != '13_9':\n"
            "        try:\n"
            "            open_runtime(rp, adapters, handlers=h, kinds=k, "
            "store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS)\n"
            "            raise AssertionError('expected UNSUPPORTED_VERSION on open_runtime')\n"
            "        except BrainError as exc:\n"
            "            assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
            "print('OK:04e-12-9-backups-rejected')\n",
        ],
        env=env_04e, capture_output=True, text=True, check=False,
    )
    assert r1_probe_res.returncode == 0 and "OK:04e-12-9-backups-rejected" in r1_probe_res.stdout, (
        r1_probe_res.stderr + r1_probe_res.stdout
    )
    for lbl_chk, rdir_chk in (("13_10", r1_up_probe), ("13_9", r1_m13_9), ("12_10", r1_m12_10)):
        assert _cur_tree(rdir_chk) == r1_probe_hashes[lbl_chk], ("after_r1_probe_res", lbl_chk)
    def _r1_lock_triple(root_dir: Path) -> tuple[int, int, int]:
        import zlib as _zl04

        raw = (root_dir / "writer.lock").read_bytes()
        assert len(raw) >= 513
        best: tuple[int, int, int] = (-1, 0, 0)
        for off in (1, 257):
            slot = raw[off : off + 256]
            if len(slot) < 256 or not any(slot):
                continue
            body, crc = slot[:252], slot[252:]
            if _zl04.crc32(body).to_bytes(4, "big") != crc:
                continue
            d = json.loads(body.decode("ascii"))
            triple = (int(d["seq"]), int(d["writer_epoch"]), int(d["trust_generation_hwm"]))
            if triple[0] > best[0]:
                best = triple
        assert best[0] >= 0
        return best

    r1_tls_dir = trusted_tmp / "r1-04e-tls"
    r1_tls = _mk_tls04(
        r1_sid, r1_tls_dir,
        _mk_ba04(
            store_id=r1_sid, owner_id="dan", action="provision_tls", subject_id=r1_sid,
            trust_generation=1, expires_at=clock.now() + dt.timedelta(hours=4), destination=r1_tls_dir,
        ),
        clock, adapters,
    )
    r1_lock_before = {
        lbl: _r1_lock_triple(d) for lbl, d in (("13_10", r1_up_probe), ("13_9", r1_m13_9), ("12_10", r1_m12_10))
    }
    r1_raw_lock_before = {
        lbl: (d / "writer.lock").read_bytes()
        for lbl, d in (("13_10", r1_up_probe), ("13_9", r1_m13_9), ("12_10", r1_m12_10))
    }
    for lbl, rdir in (("13_10", r1_up_probe), ("13_9", r1_m13_9), ("12_10", r1_m12_10)):
        rcfg = trusted_tmp / f"r1-04e-{lbl}.json"
        rcfg.write_text(
            json.dumps({
                "version": 1, "data_root": str(rdir), "expected_store_id": r1_sid,
                "cert_path": str(r1_tls.cert_path), "key_path": str(r1_tls.key_path),
            }),
            encoding="utf-8",
        )
        for rc_args in (
            ["serve", "--config", str(rcfg)],
            ["migrate", "--offline", "--config", str(rcfg)],
            ["restore", "--offline", "--preview", "--kind", "store", "--backup", str(s_bkp_12), "--config", str(rcfg)],
            ["restore", "--offline", "--kind", "store", "--backup", str(s_bkp_12),
             "--approval-file", str(cur_apr), "--config", str(rcfg)],
            ["restore", "--offline", "--preview", "--kind", "policy", "--backup", str(p_bkp_9), "--config", str(rcfg)],
            ["restore", "--offline", "--kind", "policy", "--backup", str(p_bkp_9),
             "--approval-file", str(cur_apr), "--config", str(rcfg)],
        ):
            rcli = subprocess.run(
                [
                    sys.executable, "-c",
                    "import superbrain.cli.main as cm, superbrain.composition.owner_entry as oe\n"
                    f"assert oe.__file__.startswith({str(src_04e)!r})\n"
                    f"mod, args = cm._parse_cli_args({rc_args!r})\n"
                    "raise SystemExit(oe.main(args))\n",
                ],
                env=env_04e, capture_output=True, text=True, check=False,
            )
            assert rcli.returncode == 1 and ErrorCode.UNSUPPORTED_VERSION.value in rcli.stderr, (
                lbl, rc_args, rcli.stderr
            )
            assert _cur_tree(rdir) == r1_probe_hashes[lbl], ("after_rcli", lbl, rc_args)
            assert (rdir / "writer.lock").read_bytes() == r1_raw_lock_before[lbl], (
                lbl, rc_args, "expected byte-identical writer.lock on 04e51fc CLI preflight rejection"
            )
            r1_lock_now = _r1_lock_triple(rdir)
            assert r1_lock_now[0] >= r1_lock_before[lbl][0], (lbl, rc_args, r1_lock_before[lbl], r1_lock_now)
            assert r1_lock_now[1] >= r1_lock_before[lbl][1], (lbl, rc_args, r1_lock_before[lbl], r1_lock_now)
            assert r1_lock_now[2] >= r1_lock_before[lbl][2], (lbl, rc_args, r1_lock_before[lbl], r1_lock_now)
            r1_lock_before[lbl] = r1_lock_now
    # Verify frozen 04e51fc CLI serve, migrate, and restore on interrupted READY stages (store & policy,
    # live present & moved) reject UNSUPPORTED_VERSION BEFORE swap recovery with full tree + lock preservation.
    for r_rdy_kind, r_rdy_moved in (
        ("store", False),
        ("store", True),
        ("policy", False),
        ("policy", True),
    ):
        r1_ready_cli = trusted_tmp / f"r1-04e-rdy-{r_rdy_kind}-{'mv' if r_rdy_moved else 'live'}"
        shutil.copytree(r1_up_probe, r1_ready_cli)
        if r_rdy_moved:
            shutil.move(str(r1_ready_cli / r_rdy_kind), str(r1_ready_cli / f"{r_rdy_kind}.replaced-1"))
        shutil.copytree(r1_up_probe / r_rdy_kind, r1_ready_cli / f"{r_rdy_kind}.restoring")
        (r1_ready_cli / f"{r_rdy_kind}.restoring" / "READY").write_text("ready\n", encoding="utf-8")
        r1_ready_lock = (r1_ready_cli / "writer.lock").read_bytes()
        r1_ready_tree = _cur_tree(r1_ready_cli)
        r1_ready_cfg = trusted_tmp / f"r1-04e-rdy-{r_rdy_kind}-{'mv' if r_rdy_moved else 'live'}.json"
        r1_ready_cfg.write_text(
            json.dumps({
                "version": 1, "data_root": str(r1_ready_cli), "expected_store_id": r1_sid,
                "cert_path": str(r1_tls.cert_path), "key_path": str(r1_tls.key_path),
            }),
            encoding="utf-8",
        )
        for r_rc_args in (
            ["serve", "--config", str(r1_ready_cfg)],
            ["migrate", "--offline", "--config", str(r1_ready_cfg)],
            ["restore", "--offline", "--preview", "--kind", "store",
             "--backup", str(s_bkp_12), "--config", str(r1_ready_cfg)],
            ["restore", "--offline", "--kind", "store", "--backup", str(s_bkp_12),
             "--approval-file", str(cur_apr), "--config", str(r1_ready_cfg)],
            ["restore", "--offline", "--preview", "--kind", "policy",
             "--backup", str(p_bkp_9), "--config", str(r1_ready_cfg)],
            ["restore", "--offline", "--kind", "policy", "--backup", str(p_bkp_9),
             "--approval-file", str(cur_apr), "--config", str(r1_ready_cfg)],
        ):
            r_rc = subprocess.run(
                [
                    sys.executable, "-c",
                    "import superbrain.cli.main as cm, superbrain.composition.owner_entry as oe\n"
                    f"assert oe.__file__.startswith({str(src_04e)!r})\n"
                    f"mod, args = cm._parse_cli_args({r_rc_args!r})\n"
                    "raise SystemExit(oe.main(args))\n",
                ],
                env=env_04e, capture_output=True, text=True, check=False,
            )
            assert r_rc.returncode == 1 and ErrorCode.UNSUPPORTED_VERSION.value in r_rc.stderr, (
                r_rdy_kind, r_rdy_moved, r_rc_args, r_rc.stderr
            )
            assert (r1_ready_cli / f"{r_rdy_kind}.restoring" / "READY").is_file()
            assert _cur_tree(r1_ready_cli) == r1_ready_tree
            assert (r1_ready_cli / "writer.lock").read_bytes() == r1_ready_lock
    # Also verify open_runtime rejects mixed r1_m13_9 without altering store/schema
    rt_13_9_res = subprocess.run(
        [
            sys.executable, "-c",
            "from pathlib import Path\n"
            "from superbrain.adapters.os import os_adapters\n"
            "from superbrain.composition.kernel_projections import kernel_store_extensions\n"
            "from superbrain.core.errors import BrainError, ErrorCode\n"
            "from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS\n"
            "from superbrain.storage.runtime import open_runtime\n"
            "h, k = kernel_store_extensions()\n"
            "try:\n"
            f"    open_runtime(Path({str(r1_m13_9)!r}), os_adapters(), handlers=h, kinds=k, "
            "store_migrations=KERNEL_STORE_MIGRATIONS, policy_migrations=KERNEL_POLICY_MIGRATIONS)\n"
            "    raise AssertionError('expected UNSUPPORTED_VERSION on r1_m13_9 open_runtime')\n"
            "except BrainError as exc:\n"
            "    assert exc.code is ErrorCode.UNSUPPORTED_VERSION, exc.code\n"
            "print('OK:04e-r1-m13-9-rt')\n",
        ],
        env=env_04e, capture_output=True, text=True, check=False,
    )
    assert rt_13_9_res.returncode == 0 and "OK:04e-r1-m13-9-rt" in rt_13_9_res.stdout, (
        rt_13_9_res.stderr + rt_13_9_res.stdout
    )
    assert read_schema_info(r1_m13_9 / "store" / "brain.db") == SchemaInfo(18, 18, r1_sid)
    assert read_schema_info(r1_m13_9 / "policy" / "policy.db") == SchemaInfo(9, 9, r1_sid)
    _ = json, canonical_json
