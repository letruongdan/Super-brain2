"""Default handoff domain construction for the daemon session; ``_daemon_session`` re-exports these."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, cast

from superbrain.application.dispatch import KernelToolDomain
from superbrain.ports.clock import Clock
from superbrain.storage.runtime import Runtime

if TYPE_CHECKING:
    from superbrain.application.skills import SkillService


def build_default_handoff_domain(
    *,
    rt: Runtime,
    clock: Clock,
    writer_epoch: int,
) -> KernelToolDomain | None:
    """Build the production SP2-4/5 ``HandoffKernelDomain`` when store v8 and policy v5 are admitted."""
    if rt.store.schema_version < 8 or rt.policy.schema_version < 5:
        return None
    from superbrain.application.handoff_service import HandoffKernelDomain
    from superbrain.application.skills import SkillService
    from superbrain.ports._skill_ports import SkillPolicyPort, SkillStorePort
    from superbrain.storage.handoffs import HandoffStore
    from superbrain.storage.send_attempts import KernelSendAttemptStore
    from superbrain.storage.skills import SkillStore

    skills_svc: SkillService | None = None
    if rt.store.schema_version >= 13 and rt.policy.schema_version >= 10:
        skills_svc = SkillService(
            skills=cast(SkillStorePort, SkillStore(rt.store, rt.policy)),
            policy=cast(SkillPolicyPort, rt.policy),
            clock=clock,
        )

    return HandoffKernelDomain(
        handoffs=HandoffStore(rt.store, rt.policy),
        policy=rt.policy,
        clock=clock,
        send_attempts=KernelSendAttemptStore(rt.store, rt.policy, writer_epoch=writer_epoch),
        skills=skills_svc,
    )


def build_default_skill_service(*, rt: Runtime, clock: Clock) -> SkillService | None:
    """Build the production SP3 ``SkillService`` when store v13 and policy v10 are admitted."""
    if rt.store.schema_version < 13 or rt.policy.schema_version < 10:
        return None
    from superbrain.application.skills import SkillService
    from superbrain.ports._skill_ports import SkillPolicyPort, SkillStorePort
    from superbrain.storage.skills import SkillStore

    return SkillService(
        skills=cast(SkillStorePort, SkillStore(rt.store, rt.policy)),
        policy=cast(SkillPolicyPort, rt.policy),
        clock=clock,
    )


def reconcile_skill_activations_for_runtime(*, rt: Runtime, clock: Clock) -> int:
    """Reconcile any stranded SP3 ``skill_activation_grants`` at daemon startup or post-restore."""
    svc = build_default_skill_service(rt=rt, clock=clock)
    if svc is None:
        return 0
    return int(svc.reconcile_pending_activations())


def make_default_handoff_domain_factory(
    *,
    rt: Runtime,
    clock: Clock,
    writer_epoch: int,
) -> Callable[[], KernelToolDomain | None] | None:
    """Return a lazy builder for ``HandoffKernelDomain`` when store v8 and policy v5 are admitted."""
    if rt.store.schema_version < 8 or rt.policy.schema_version < 5:
        return None

    def _build() -> KernelToolDomain | None:
        return build_default_handoff_domain(rt=rt, clock=clock, writer_epoch=writer_epoch)

    return _build
