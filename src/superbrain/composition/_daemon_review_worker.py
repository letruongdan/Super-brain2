"""Non-blocking background worker coordinator for SP4 ``skill_review`` jobs on daemon owner loop."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING

from superbrain.application._skill_review_exec import (
    PreparedReviewExecution,
    ReviewJobExecutionOutcome,
    run_prepared_review_subprocess,
)
from superbrain.composition._daemon_handoff_factory import (
    finish_daemon_review_worker_run,
    prepare_daemon_review_worker_run,
)
from superbrain.core.errors import BrainError
from superbrain.core.kernel import JobState
from superbrain.domain.improvement.admission import SKILL_REVIEW_JOB_KIND
from superbrain.ports.clock import Clock
from superbrain.ports.skill_review import ReviewProfileState, ReviewProfileVerdict, ReviewRunResult
from superbrain.storage.idempotency import StagedKernelStore
from superbrain.storage.runtime import Runtime

if TYPE_CHECKING:
    from superbrain.composition._daemon_session import DaemonTestHooks

_LOGGER = logging.getLogger(__name__)
_LAUNCH_ANSWER_TIMEOUT_S = 30.0
_STOPPED = "worker_stopped_or_rebound"


class _LaunchRequest:
    """The worker's question "may this be sent now?", answered once by the owner thread."""

    def __init__(self, generation: int, gate: Callable[[], str | None]) -> None:
        self.generation = generation
        self.gate = gate
        self.answered = False
        self.refusal: str | None = None


def _not_spawned(reason: str, fallback_reason: str) -> ReviewRunResult:
    return ReviewRunResult(
        spawned=False,
        verdict=ReviewProfileVerdict(ReviewProfileState.UNKNOWN, reason),
        exit_code=None,
        timed_out=False,
        output_path=None,
        fallback_reason=fallback_reason,
    )


class DaemonReviewWorker:
    """Runs external ``ReviewRunnerPort.run`` off the daemon owner thread to avoid loop stalls."""

    def __init__(self, *, notify_work: Callable[[], None] | None = None) -> None:
        self._notify_work = notify_work
        self._lock = threading.Condition()
        self._launch: _LaunchRequest | None = None
        self._generation = 0
        self._stopping = False
        self._thread: threading.Thread | None = None
        self._pending: PreparedReviewExecution | None = None
        self._completed: tuple[int, PreparedReviewExecution, ReviewRunResult, bytes | None] | None = None

    @property
    def is_drained(self) -> bool:
        with self._lock:
            alive = self._thread is not None and self._thread.is_alive()
            return (not alive) and self._pending is None and self._completed is None

    def begin_stop(self) -> None:
        with self._lock:
            self._stopping = True
            self._generation += 1
            self._lock.notify_all()

    def rebind_after_restore(self) -> None:
        with self._lock:
            self._generation += 1
            self._lock.notify_all()

    def _ask_owner_to_launch(self, run_gen: int, gate: Callable[[], str | None]) -> str | None:
        """Worker thread: wait for the owner's decision; a stop, a restore or no answer in time refuses."""
        request = _LaunchRequest(run_gen, gate)
        with self._lock:
            if run_gen != self._generation or self._stopping:
                return _STOPPED
            self._launch = request
        if self._notify_work is not None:
            self._notify_work()
        with self._lock:
            self._lock.wait_for(
                lambda: request.answered or run_gen != self._generation or self._stopping,
                timeout=_LAUNCH_ANSWER_TIMEOUT_S,
            )
            self._launch = None
            if run_gen != self._generation or self._stopping:
                return _STOPPED
            return request.refusal if request.answered else "owner_did_not_answer"

    def _answer_launch_request(self) -> bool:
        """Owner thread: run the complete gate for a waiting worker."""
        with self._lock:
            request = self._launch
            if request is None or request.answered or request.generation != self._generation or self._stopping:
                return False
        try:
            refusal = request.gate()
        except BrainError as err:
            _LOGGER.warning("skill review launch check failed (code=%s)", err.code.value)
            refusal = "source_unavailable"
        with self._lock:
            request.refusal = refusal
            request.answered = True
            self._lock.notify_all()
        return True

    def join(self, timeout_s: float) -> bool:
        with self._lock:
            thr = self._thread
        if thr is not None:
            thr.join(max(0.0, timeout_s))
            if thr.is_alive():
                return False
        with self._lock:
            if self._thread is thr:
                self._thread = None
        return True

    def discard_on_teardown(self) -> None:
        """Close any staged workspace only after the background thread has exited."""
        to_close: list[PreparedReviewExecution] = []
        with self._lock:
            alive = self._thread is not None and self._thread.is_alive()
            if alive:
                return
            if self._pending is not None:
                to_close.append(self._pending)
                self._pending = None
            if self._completed is not None:
                to_close.append(self._completed[1])
                self._completed = None
            self._thread = None
        for prep in to_close:
            prep.stack.close()

    def step(
        self,
        *,
        rt: Runtime,
        job_store: StagedKernelStore,
        clock: Clock,
        hooks: DaemonTestHooks,
        allow_new_jobs: bool,
        can_start_job: bool,
        is_stopping: bool,
    ) -> bool:
        """Answer a waiting launch, finalize a completed review, or start at most one queued review off-thread."""
        if self._answer_launch_request():
            return True
        completed_item: tuple[int, PreparedReviewExecution, ReviewRunResult, bytes | None] | None = None
        with self._lock:
            if self._completed is not None:
                completed_item = self._completed
                self._completed = None
                self._pending = None
                thr = self._thread
                self._thread = None
                gen_now = self._generation
                stopping_now = self._stopping
            else:
                thr = self._thread
                if thr is not None and thr.is_alive():
                    return False
                if thr is not None:
                    self._thread = None
                gen_now = self._generation
                stopping_now = self._stopping

        if completed_item is not None:
            if thr is not None:
                thr.join(timeout=0.05)
            item_gen, prep, run_res, raw_output = completed_item
            if item_gen != gen_now or stopping_now or is_stopping:
                prep.stack.close()
                return False
            try:
                finish_daemon_review_worker_run(
                    rt=rt, clock=clock, prepared=prep, run_res=run_res, raw_output=raw_output
                )
            except BrainError as err:
                _LOGGER.warning("skill review finalize failed (code=%s)", err.code.value)
            return True

        if (
            not allow_new_jobs
            or is_stopping
            or stopping_now
            or not hooks.review_worker_enabled
            or not can_start_job
        ):
            return False

        try:
            has_queued = job_store.transact(
                lambda tx: any(
                    row.state is JobState.QUEUED
                    for row in tx.active_jobs_by_kinds((SKILL_REVIEW_JOB_KIND,), 16)
                )
            )
        except BrainError:
            return False
        if not has_queued:
            return False

        try:
            prep_res = prepare_daemon_review_worker_run(
                rt=rt,
                clock=clock,
                profile_resolver=hooks.review_profile_resolver,
                review_runner=hooks.review_runner,
                accepted_build_digests=hooks.accepted_build_digests,
            )
        except BrainError as err:
            _LOGGER.warning("skill review preflight failed (code=%s)", err.code.value)
            return False
        if prep_res is None:
            return False
        if isinstance(prep_res, ReviewJobExecutionOutcome):
            return True
        if not isinstance(prep_res, PreparedReviewExecution):
            return False

        owner_gate = prep_res.prelaunch_gate

        def _worker_gate(run_gen: int = gen_now) -> str | None:
            return "source_unavailable" if owner_gate is None else self._ask_owner_to_launch(run_gen, owner_gate)

        def _settle_not_started(result: ReviewRunResult) -> None:
            try:
                finish_daemon_review_worker_run(
                    rt=rt, clock=clock, prepared=gated_prep, run_res=result, raw_output=None
                )
            except BrainError:
                gated_prep.stack.close()

        gated_prep = replace(prep_res, prelaunch_gate=_worker_gate)
        with self._lock:
            if gen_now != self._generation or self._stopping:
                abort_now = True
            else:
                abort_now = False
        if abort_now:
            _settle_not_started(_not_spawned(_STOPPED, "profile_unverified"))
            return False

        def _worker(run_gen: int = gen_now, run_prep: PreparedReviewExecution = gated_prep) -> None:
            try:
                run_res, raw_out = run_prepared_review_subprocess(run_prep)
            except Exception:  # noqa: BLE001 - the runner's own failures are results; this is before it was called
                run_res = _not_spawned("runner_failed", "runner_failed")
                raw_out = None
            with self._lock:
                self._completed = (run_gen, run_prep, run_res, raw_out)
            if self._notify_work is not None:
                self._notify_work()

        worker_thr = threading.Thread(target=_worker, name="superbrain-skill-review", daemon=True)
        try:
            worker_thr.start()
        except RuntimeError:
            _LOGGER.warning("skill review worker thread could not start")
            _settle_not_started(_not_spawned("runner_failed", "runner_failed"))
            return False
        with self._lock:
            self._pending = gated_prep
            self._thread = worker_thr
        return True
