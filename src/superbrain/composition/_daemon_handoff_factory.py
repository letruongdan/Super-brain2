"""Default handoff & SP4 review domain wiring for daemon startup, restore, and ticks."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from superbrain.application.dispatch import KernelToolDomain
from superbrain.application.jobs import JobService
from superbrain.ports.clock import Clock
from superbrain.storage.idempotency import StagedKernelStore
from superbrain.storage.runtime import Runtime
from superbrain.storage.skill_review import SkillReviewStoreAdapter

if TYPE_CHECKING:
    from superbrain.application.skill_review import SkillReviewService
    from superbrain.application.skills import SkillService
    from superbrain.ports.skill_review import ReviewHostReceipt, ReviewProfileFingerprint

ProfileResolver = Callable[[Runtime], "tuple[ReviewHostReceipt, ReviewProfileFingerprint] | None"]


def build_default_skill_review_service(
    *,
    rt: Runtime,
    clock: Clock,
    writer_epoch: int,
    host_receipt: ReviewHostReceipt | None = None,
    current_fingerprint: ReviewProfileFingerprint | None = None,
    profile_resolver: ProfileResolver | None = None,
) -> SkillReviewService | None:
    """Build the production SP4-1 ``SkillReviewService`` when store v14 and policy v11 are admitted."""
    if rt.store.schema_version < 14 or rt.policy.schema_version < 11:
        return None
    from superbrain.application.skill_review import SkillReviewService

    resolved_rcpt, resolved_fp = host_receipt, current_fingerprint
    if (resolved_rcpt is None or resolved_fp is None) and profile_resolver is not None:
        resolved = profile_resolver(rt)
        if resolved is not None:
            resolved_rcpt, resolved_fp = resolved

    ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=writer_epoch)
    job_svc = JobService(
        ks,
        ks,
        rt.policy,
        clock,
        writer_epoch=writer_epoch,
        accounting=rt.policy if rt.policy.schema_version >= 4 else None,
    )
    return SkillReviewService(
        review_store=SkillReviewStoreAdapter(rt.store, rt.policy),
        policy=rt.policy,
        kernel_store=ks,
        blob_stager=ks,
        job_service=job_svc,
        clock=clock,
        writer_epoch=writer_epoch,
        host_receipt=resolved_rcpt,
        current_fingerprint=resolved_fp,
    )


def build_default_handoff_domain(
    *,
    rt: Runtime,
    clock: Clock,
    writer_epoch: int,
    host_receipt: ReviewHostReceipt | None = None,
    current_fingerprint: ReviewProfileFingerprint | None = None,
    review_profile_resolver: ProfileResolver | None = None,
) -> KernelToolDomain | None:
    """Build the production SP2-4/5/SP4 ``HandoffKernelDomain`` when store v8 and policy v5 are admitted."""
    if rt.store.schema_version < 8 or rt.policy.schema_version < 5:
        return None
    from superbrain.application.handoff_service import HandoffKernelDomain
    from superbrain.application.skills import SkillService
    from superbrain.storage.handoffs import HandoffStore
    from superbrain.storage.send_attempts import KernelSendAttemptStore
    from superbrain.storage.skills import SkillStore

    skills_svc: SkillService | None = None
    if rt.store.schema_version >= 13 and rt.policy.schema_version >= 10:
        skills_svc = SkillService(
            skills=SkillStore(rt.store, rt.policy),
            policy=rt.policy,
            clock=clock,
        )

    review_svc = build_default_skill_review_service(
        rt=rt,
        clock=clock,
        writer_epoch=writer_epoch,
        host_receipt=host_receipt,
        current_fingerprint=current_fingerprint,
        profile_resolver=review_profile_resolver,
    )

    return HandoffKernelDomain(
        handoffs=HandoffStore(rt.store, rt.policy),
        policy=rt.policy,
        clock=clock,
        send_attempts=KernelSendAttemptStore(rt.store, rt.policy, writer_epoch=writer_epoch),
        skills=skills_svc,
        skill_review=review_svc,
    )


def build_default_skill_service(*, rt: Runtime, clock: Clock) -> SkillService | None:
    """Build the production SP3 ``SkillService`` when store v13 and policy v10 are admitted."""
    if rt.store.schema_version < 13 or rt.policy.schema_version < 10:
        return None
    from superbrain.application.skills import SkillService
    from superbrain.storage.skills import SkillStore

    return SkillService(
        skills=SkillStore(rt.store, rt.policy),
        policy=rt.policy,
        clock=clock,
    )


def reconcile_skill_activations_for_runtime(*, rt: Runtime, clock: Clock) -> int:
    """Reconcile any stranded SP3 ``skill_activation_grants`` at daemon startup or post-restore."""
    svc = build_default_skill_service(rt=rt, clock=clock)
    if svc is None:
        return 0
    return int(svc.reconcile_pending_activations())


def reconcile_skill_review_for_runtime(*, rt: Runtime, clock: Clock) -> int:
    """Finish stranded terminal settlements, recover stale reservations, and sync dead windows."""
    if rt.store.schema_version < 14 or rt.policy.schema_version < 11:
        return 0
    from superbrain.application._skill_review_lifecycle import reconcile_pending_review_settlements
    from superbrain.storage._skill_review_tx import reconcile_dead_review_windows

    ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
    job_svc = JobService(
        ks,
        ks,
        rt.policy,
        clock,
        writer_epoch=rt.lease.epoch,
        accounting=rt.policy if rt.policy.schema_version >= 4 else None,
    )
    settled = reconcile_pending_review_settlements(
        review_store=SkillReviewStoreAdapter(rt.store, rt.policy),
        policy=rt.policy,
        job_svc=job_svc,
        now=clock.now(),
    )
    recovered = rt.policy.recover_stale_skill_review_invocations(rt.lease.epoch, clock.now())
    return int(settled) + int(recovered) + reconcile_dead_review_windows(rt.store, now=clock.now())


def run_daemon_review_scan(
    *,
    rt: Runtime,
    clock: Clock,
    profile_resolver: ProfileResolver | None = None,
    max_scan: int = 256,
    scan_cursor: list[tuple[str, str] | None] | None = None,
) -> int:
    """Run one automatic SP4-1 post-session review admission pass inside the daemon continuity scan."""
    svc = build_default_skill_review_service(
        rt=rt,
        clock=clock,
        writer_epoch=rt.lease.epoch,
        profile_resolver=profile_resolver,
    )
    if svc is None:
        return 0
    from superbrain.application.skill_review import run_automatic_review_scan

    return run_automatic_review_scan(
        review_store=SkillReviewStoreAdapter(rt.store, rt.policy),
        policy=rt.policy,
        clock=clock,
        writer_epoch=rt.lease.epoch,
        review_service=svc,
        max_scan=max_scan,
        scan_cursor=scan_cursor,
    )


def make_default_handoff_domain_factory(
    *,
    rt: Runtime,
    clock: Clock,
    writer_epoch: int,
    host_receipt: ReviewHostReceipt | None = None,
    current_fingerprint: ReviewProfileFingerprint | None = None,
    review_profile_resolver: ProfileResolver | None = None,
) -> Callable[[], KernelToolDomain | None] | None:
    """Return a lazy builder for ``HandoffKernelDomain`` when store v8 and policy v5 are admitted."""
    if rt.store.schema_version < 8 or rt.policy.schema_version < 5:
        return None

    def _build() -> KernelToolDomain | None:
        return build_default_handoff_domain(
            rt=rt,
            clock=clock,
            writer_epoch=writer_epoch,
            host_receipt=host_receipt,
            current_fingerprint=current_fingerprint,
            review_profile_resolver=review_profile_resolver,
        )

    return _build
