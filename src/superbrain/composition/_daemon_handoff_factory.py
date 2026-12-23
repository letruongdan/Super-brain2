"""Default handoff & SP4 review domain wiring for daemon startup, restore, and ticks."""

from __future__ import annotations

import inspect
import json
import os
from collections.abc import Callable, Mapping
from collections.abc import Set as AbstractSet
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from superbrain.application.dispatch import KernelToolDomain
from superbrain.application.jobs import JobService
from superbrain.domain.improvement.admission import (
    DEFAULT_OBSERVER_CHANNEL_ID,
    DEFAULT_RECEIPT_MAX_AGE_S,
)
from superbrain.ports.clock import Clock
from superbrain.storage.idempotency import StagedKernelStore
from superbrain.storage.runtime import Runtime
from superbrain.storage.skill_review import SkillReviewStoreAdapter

if TYPE_CHECKING:
    from superbrain.application._skill_review_exec import (
        PreparedReviewExecution,
        ReviewJobExecutionOutcome,
    )
    from superbrain.application.skill_promotion import SkillPromotionService
    from superbrain.application.skill_review import SkillReviewService
    from superbrain.application.skills import SkillService
    from superbrain.ports._skill_ports import SkillStorePort
    from superbrain.ports.skill_review import (
        ReviewHostReceipt,
        ReviewProfileFingerprint,
        ReviewRunnerPort,
        ReviewRunResult,
    )

ReviewProfile = tuple["ReviewHostReceipt", "ReviewProfileFingerprint"]
ProfileResolver = Callable[[Runtime], ReviewProfile | None]


def resolve_accepted_build_digests(
    rt: Runtime,
    *,
    accepted_build_digests: AbstractSet[str] | None = None,
) -> frozenset[str]:
    """Resolve trusted O9 ``build_digest`` allowlist from arg, env, or pinned root file; fail closed to empty."""
    from superbrain.core.errors import BrainError
    from superbrain.core.kernel import require_sha256_digest

    if accepted_build_digests is not None:
        return frozenset(accepted_build_digests)
    out: set[str] = set()
    env_digs = os.environ.get("SUPERBRAIN_REVIEW_ACCEPTED_BUILD_DIGESTS", "").strip()
    if env_digs:
        for tok in env_digs.split(","):
            cand = tok.strip()
            if not cand:
                continue
            try:
                out.add(require_sha256_digest(cand))
            except BrainError:
                return frozenset()
        return frozenset(out)
    allow_path = rt.root.root / "review_accepted_build_digests.json"
    if not allow_path.exists() or allow_path.is_symlink() or not allow_path.is_file():
        return frozenset()
    try:
        raw = json.loads(allow_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError, RecursionError):
        return frozenset()
    if not isinstance(raw, list):
        return frozenset()
    for item in raw:
        if not isinstance(item, str):
            return frozenset()
        try:
            out.add(require_sha256_digest(item))
        except BrainError:
            return frozenset()
    return frozenset(out)


def _unverified_profile_fingerprint() -> ReviewProfileFingerprint:
    from superbrain.ports.continuity import RecipientProfile
    from superbrain.ports.skill_review import ReviewProfileFingerprint

    unknown_prof = RecipientProfile(
        harness_id="unknown",
        provider_endpoint_digest="unknown",
        model_config_digest="unknown",
        account_digest="unknown",
    )
    return ReviewProfileFingerprint(
        os_name="unknown",
        harness_id="unknown",
        host_version="unknown",
        command_argv=("unknown",),
        profile_config_digest="sha256:" + ("0" * 64),
        recipient_profile=unknown_prof,
    )


def default_review_profile_resolver(
    rt: Runtime,
    *,
    now: datetime | None = None,
    probe_host_version: bool = True,
    accepted_build_digests: AbstractSet[str] | None = None,
) -> tuple[ReviewHostReceipt, ReviewProfileFingerprint] | None:
    """Resolve verified native O9 host receipt & concrete runtime fingerprint, verifying digests before probing."""
    from superbrain.adapters.harness import host_version as host_version_mod
    from superbrain.adapters.harness._o9_config_store import prepare_o9_config_dir
    from superbrain.adapters.harness._receipt_verify import (
        materialize_o9_runtime_command_argv,
        verify_o9_runtime_spec,
        verify_review_host_receipt,
    )
    from superbrain.adapters.harness._scratch_pin import is_reparse_or_symlink, is_valid_non_symlink_dir
    from superbrain.adapters.harness._strict_json import strict_json_loads
    from superbrain.adapters.os._o9_platform import current_platform_name
    from superbrain.core.errors import BrainError
    from superbrain.core.jsonvalue import JsonValue
    from superbrain.ports.skill_review import (
        ReviewHostReceipt,
        ReviewProfileFingerprint,
        ReviewProfileState,
    )

    env_path = os.environ.get("SUPERBRAIN_REVIEW_RECEIPT_PATH", "").strip()
    receipt_path = Path(env_path) if env_path else (rt.root.root / "review_host_receipt.json")
    if not receipt_path.exists() or receipt_path.is_symlink() or not receipt_path.is_file():
        return None
    try:
        raw_data = strict_json_loads(receipt_path.read_text(encoding="utf-8"))
        if not isinstance(raw_data, Mapping):
            return None
        typed_data: Mapping[str, JsonValue] = raw_data
        rcpt = ReviewHostReceipt.from_dict(typed_data)
    except (OSError, ValueError, TypeError, BrainError, RecursionError):
        return None

    eff_now = datetime.now(UTC) if now is None else now
    eff_builds = resolve_accepted_build_digests(rt, accepted_build_digests=accepted_build_digests)
    verdict = verify_review_host_receipt(
        rcpt,
        current_fingerprint=rcpt.fingerprint,
        registered_observer_channels=frozenset({DEFAULT_OBSERVER_CHANNEL_ID}),
        accepted_build_digests=eff_builds,
        allow_fixture=False,
        now=eff_now,
        max_age_s=DEFAULT_RECEIPT_MAX_AGE_S,
    )
    if verdict.state is not ReviewProfileState.VERIFIED:
        return None

    harness_id = rcpt.fingerprint.harness_id
    live_os = current_platform_name()
    if live_os != rcpt.fingerprint.os_name or harness_id not in ("claude-code", "codex"):
        return None
    spec = verify_o9_runtime_spec(rcpt.fingerprint)
    if spec is None:
        return None

    if probe_host_version:
        probe_fn = host_version_mod.probe_installed_host_version
        params = inspect.signature(probe_fn).parameters
        has_varkw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
        kw: dict[str, object] = {}
        if has_varkw or "executable_path" in params:
            kw["executable_path"] = spec.exe_res
        if has_varkw or "expected_sha256" in params:
            kw["expected_sha256"] = spec.exe_sha
        if has_varkw or "timeout_s" in params:
            kw["timeout_s"] = 2.0
        live_ver = probe_fn(harness_id, **kw)  # type: ignore[arg-type]
        if not live_ver or live_ver != rcpt.fingerprint.host_version:
            return None
    else:
        live_ver = rcpt.fingerprint.host_version

    config_dir: Path | None = None
    if spec.staged_items:
        review_run_root = rt.root.root / "review_run"
        if not is_valid_non_symlink_dir(rt.root.root) or is_reparse_or_symlink(review_run_root):
            return None
        try:
            review_run_root.mkdir(parents=False, exist_ok=True)
        except OSError:
            return None
        config_dir = prepare_o9_config_dir(review_run_root)
        if config_dir is None:
            return None

    concrete_argv = materialize_o9_runtime_command_argv(rcpt.fingerprint, spec, config_dir=config_dir)
    if concrete_argv is None:
        return None
    live_fp = ReviewProfileFingerprint(
        os_name=live_os,
        harness_id=harness_id,
        host_version=live_ver,
        command_argv=concrete_argv,
        profile_config_digest=rcpt.fingerprint.profile_config_digest,
        recipient_profile=rcpt.fingerprint.recipient_profile,
    )
    return rcpt, live_fp


def build_bound_review_runner(
    rt: Runtime, profile: ReviewProfile | None, *, accepted_build_digests: AbstractSet[str] | None = None
) -> ReviewRunnerPort:
    """The runner that may launch a review. Binding reads the whole host binary, so never on the owner thread."""
    from superbrain.adapters.harness._receipt_verify import build_default_o9_profile_binding
    from superbrain.adapters.harness.review_profile import GuardedReviewRunner

    return GuardedReviewRunner(
        registered_observer_channels=frozenset({DEFAULT_OBSERVER_CHANNEL_ID}),
        accepted_build_digests=resolve_accepted_build_digests(rt, accepted_build_digests=accepted_build_digests),
        profile_binding=None if profile is None else build_default_o9_profile_binding(*profile),
    )


def _no_launch_runner() -> ReviewRunnerPort:
    """For services built on the owner thread: bound to no profile, so it reads no binary and refuses every launch."""
    from superbrain.adapters.harness.review_profile import GuardedReviewRunner

    return GuardedReviewRunner(
        registered_observer_channels=frozenset({DEFAULT_OBSERVER_CHANNEL_ID}), accepted_build_digests=frozenset()
    )


def build_default_skill_review_service(
    *,
    rt: Runtime,
    clock: Clock,
    writer_epoch: int,
    host_receipt: ReviewHostReceipt | None = None,
    current_fingerprint: ReviewProfileFingerprint | None = None,
    profile_resolver: ProfileResolver | None = None,
    skill_store: SkillStorePort | None = None,
    review_runner: ReviewRunnerPort | None = None,
    accepted_build_digests: AbstractSet[str] | None = None,
) -> SkillReviewService | None:
    """Build the ``SkillReviewService`` at store v14 and policy v11; without ``review_runner`` it reads the binary."""
    if rt.store.schema_version < 14 or rt.policy.schema_version < 11:
        return None
    from superbrain.adapters.harness._profile_seal import match_receipt_command_argv
    from superbrain.application.skill_review import SkillReviewService
    from superbrain.storage.skills import SkillStore

    resolved_rcpt, resolved_fp = host_receipt, current_fingerprint
    if (resolved_rcpt is None and resolved_fp is None) or (
        (resolved_rcpt is None or resolved_fp is None) and profile_resolver is not None
    ):
        eff_resolver = (
            profile_resolver
            if profile_resolver is not None
            else (
                lambda r: default_review_profile_resolver(
                    r,
                    now=clock.now(),
                    probe_host_version=True,
                    accepted_build_digests=accepted_build_digests,
                )
            )
        )
        resolved = eff_resolver(rt)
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
    eff_skill_store = skill_store if skill_store is not None else SkillStore(rt.store, rt.policy)
    if review_runner is None:
        verified = (resolved_rcpt, resolved_fp) if resolved_rcpt is not None and resolved_fp is not None else None
        review_runner = build_bound_review_runner(rt, verified, accepted_build_digests=accepted_build_digests)
    eff_fp = resolved_fp if resolved_fp is not None else _unverified_profile_fingerprint()
    return SkillReviewService(
        review_store=SkillReviewStoreAdapter(rt.store, rt.policy),
        policy=rt.policy,
        kernel_store=ks,
        blob_stager=ks,
        job_service=job_svc,
        clock=clock,
        writer_epoch=writer_epoch,
        host_receipt=resolved_rcpt,
        current_fingerprint=eff_fp,
        skill_store=eff_skill_store,
        review_runner=review_runner,
        review_workspace_root=rt.root.root / "review_run",
        command_argv_matcher=match_receipt_command_argv,
    )


def build_default_handoff_domain(
    *,
    rt: Runtime,
    clock: Clock,
    writer_epoch: int,
    host_receipt: ReviewHostReceipt | None = None,
    current_fingerprint: ReviewProfileFingerprint | None = None,
    review_profile_resolver: ProfileResolver | None = None,
    review_runner: ReviewRunnerPort | None = None,
    accepted_build_digests: AbstractSet[str] | None = None,
) -> KernelToolDomain | None:
    """Build the production SP2-4/5/SP4 ``HandoffKernelDomain`` when store v8 and policy v5 are admitted."""
    if rt.store.schema_version < 8 or rt.policy.schema_version < 5:
        return None
    from superbrain.application.handoff_service import HandoffKernelDomain
    from superbrain.application.skills import SkillService
    from superbrain.storage.handoffs import HandoffStore
    from superbrain.storage.lessons import LessonStore
    from superbrain.storage.send_attempts import KernelSendAttemptStore
    from superbrain.storage.skills import SkillStore

    skills_svc: SkillService | None = None
    if rt.store.schema_version >= 13 and rt.policy.schema_version >= 10:
        skills_svc = SkillService(
            skills=SkillStore(rt.store, rt.policy),
            policy=rt.policy,
            clock=clock,
        )

    eff_profile_resolver = (
        (
            lambda r: default_review_profile_resolver(
                r,
                now=clock.now(),
                probe_host_version=False,
                accepted_build_digests=accepted_build_digests,
            )
        )
        if review_profile_resolver is None or review_profile_resolver is default_review_profile_resolver
        else review_profile_resolver
    )
    review_svc = build_default_skill_review_service(
        rt=rt,
        clock=clock,
        writer_epoch=writer_epoch,
        host_receipt=host_receipt,
        current_fingerprint=current_fingerprint,
        profile_resolver=eff_profile_resolver,
        review_runner=review_runner or _no_launch_runner(),
        accepted_build_digests=accepted_build_digests,
    )

    return HandoffKernelDomain(
        handoffs=HandoffStore(rt.store, rt.policy),
        policy=rt.policy,
        clock=clock,
        send_attempts=KernelSendAttemptStore(rt.store, rt.policy, writer_epoch=writer_epoch),
        skills=skills_svc,
        skill_review=review_svc,
        lessons=LessonStore(rt.store, rt.policy) if rt.store.schema_version >= 15 else None,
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


def build_default_skill_promotion_service(*, rt: Runtime, clock: Clock) -> SkillPromotionService | None:
    """Build the production SP4-4 ``SkillPromotionService`` when store v14 and policy v11 are admitted."""
    if rt.store.schema_version < 14 or rt.policy.schema_version < 11:
        return None
    from superbrain.application.skill_promotion import SkillPromotionService
    from superbrain.composition.operator_entry import make_lazy_ssh_verifier
    from superbrain.storage.skills import SkillStore

    return SkillPromotionService(
        store=rt.store,
        skills=SkillStore(rt.store, rt.policy),
        policy=rt.policy,
        clock=clock,
        ssh_verifier=make_lazy_ssh_verifier(rt.os_)(),
    )


def reconcile_skill_activations_for_runtime(*, rt: Runtime, clock: Clock) -> int:
    """Reconcile any stranded SP3 ``skill_activation_grants`` at daemon startup or post-restore."""
    svc = build_default_skill_service(rt=rt, clock=clock)
    if svc is None:
        return 0
    return int(svc.reconcile_pending_activations())


def reconcile_skill_promotions_for_runtime(*, rt: Runtime, clock: Clock) -> int:
    """Reconcile any stranded SP4-4 ``skill_promotion_grants`` at daemon startup or post-restore."""
    svc = build_default_skill_promotion_service(rt=rt, clock=clock)
    if svc is None:
        return 0
    return len(svc.reconcile_pending_promotions())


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


def _live_profile_resolver(clock: Clock, accepted_build_digests: AbstractSet[str] | None) -> ProfileResolver:
    return lambda r: default_review_profile_resolver(
        r, now=clock.now(), probe_host_version=True, accepted_build_digests=accepted_build_digests
    )


def run_daemon_review_scan(
    *,
    rt: Runtime,
    clock: Clock,
    profile_resolver: ProfileResolver | None = None,
    max_scan: int = 256,
    scan_cursor: list[tuple[str, str] | None] | None = None,
    accepted_build_digests: AbstractSet[str] | None = None,
) -> int:
    """Run one automatic SP4-1 post-session review admission pass inside the daemon continuity scan."""
    resolver = profile_resolver or _live_profile_resolver(clock, accepted_build_digests)
    svc = build_default_skill_review_service(
        rt=rt,
        clock=clock,
        writer_epoch=rt.lease.epoch,
        profile_resolver=resolver,
        review_runner=_no_launch_runner(),
        accepted_build_digests=accepted_build_digests,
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


def _build_worker_review_service(
    *,
    rt: Runtime,
    clock: Clock,
    profile_resolver: ProfileResolver | None = None,
    review_runner: ReviewRunnerPort | None = None,
    accepted_build_digests: AbstractSet[str] | None = None,
) -> SkillReviewService | None:
    resolver = profile_resolver or _live_profile_resolver(clock, accepted_build_digests)
    return build_default_skill_review_service(
        rt=rt,
        clock=clock,
        writer_epoch=rt.lease.epoch,
        profile_resolver=resolver,
        review_runner=review_runner,
        accepted_build_digests=accepted_build_digests,
    )


def prepare_daemon_review_worker_run(
    *,
    rt: Runtime,
    clock: Clock,
    profile_resolver: ProfileResolver | None = None,
    review_runner: ReviewRunnerPort | None = None,
    deadline_s: float = 60.0,
    accepted_build_digests: AbstractSet[str] | None = None,
) -> ReviewJobExecutionOutcome | PreparedReviewExecution | None:
    """Run owner-thread preflight for one queued ``skill_review`` job before off-thread spawn."""
    from superbrain.application._skill_review_exec import prepare_service_next_queued_review

    svc = _build_worker_review_service(
        rt=rt, clock=clock, profile_resolver=profile_resolver,
        review_runner=review_runner, accepted_build_digests=accepted_build_digests,
    )
    if svc is None:
        return None
    return prepare_service_next_queued_review(svc, deadline_s=deadline_s)


def finish_daemon_review_worker_run(
    *,
    rt: Runtime,
    clock: Clock,
    prepared: PreparedReviewExecution,
    run_res: ReviewRunResult,
    raw_output: bytes | None,
) -> ReviewJobExecutionOutcome | None:
    """Commit or settle an off-thread ``skill_review`` runner outcome on the owner thread."""
    from superbrain.application._skill_review_exec import finalize_service_review_run

    svc = build_default_skill_review_service(
        rt=rt,
        clock=clock,
        writer_epoch=rt.lease.epoch,
        host_receipt=prepared.live_send.host_receipt,
        current_fingerprint=prepared.live_send.current_fingerprint,
        review_runner=prepared.review_runner,
    )
    if svc is None:
        prepared.stack.close()
        return None
    return finalize_service_review_run(svc, prepared, run_res, raw_output)


def run_daemon_review_worker_step(
    *,
    rt: Runtime,
    clock: Clock,
    profile_resolver: ProfileResolver | None = None,
    review_runner: ReviewRunnerPort | None = None,
    deadline_s: float = 60.0,
    accepted_build_digests: AbstractSet[str] | None = None,
) -> ReviewJobExecutionOutcome | None:
    """Execute one queued SP4 ``skill_review`` job synchronously via O9 receipt + ``GuardedReviewRunner``."""
    svc = _build_worker_review_service(
        rt=rt, clock=clock, profile_resolver=profile_resolver,
        review_runner=review_runner, accepted_build_digests=accepted_build_digests,
    )
    if svc is None:
        return None
    return svc.process_next_queued_review(deadline_s=deadline_s)


def make_default_handoff_domain_factory(
    *,
    rt: Runtime,
    clock: Clock,
    writer_epoch: int,
    host_receipt: ReviewHostReceipt | None = None,
    current_fingerprint: ReviewProfileFingerprint | None = None,
    review_profile_resolver: ProfileResolver | None = None,
    review_runner: ReviewRunnerPort | None = None,
    accepted_build_digests: AbstractSet[str] | None = None,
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
            review_runner=review_runner,
            accepted_build_digests=accepted_build_digests,
        )

    return _build
