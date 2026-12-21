"""The daemon review worker launches only on the owner's complete, current decision (S2-01..S2-05, R3-01..R3-04)."""

from __future__ import annotations

import contextlib
import datetime as dt
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from superbrain.application.jobs import JobService
from superbrain.composition import _daemon_handoff_factory as factory_mod
from superbrain.composition import _daemon_review_worker as worker_mod
from superbrain.composition._daemon_review_worker import DaemonReviewWorker
from superbrain.composition._daemon_session import DaemonTestHooks
from superbrain.core.kernel import InvocationState, JobState, Scope
from superbrain.ports.policy import IntentKind
from superbrain.ports.skill_review import ReviewHostReceipt
from superbrain.storage.idempotency import StagedKernelStore
from superbrain.storage.runtime import Runtime
from superbrain.storage.skill_review import SkillReviewStoreAdapter
from tests.integration.test_sp4_remed_b_review_flow import _admit_manual, _draft_output, _setup_review_case
from tests.support.clock import FakeClock
from tests.support.sp4_remed_fixtures import (
    SpyReviewRunner,
    SpyRunnerStep,
    end_review_session,
    record_exposed_event,
)

_DRIVE_LIMIT_S = 10.0
# A change of state is made before the first check, or between it and the runner's last one before the launch.
_AT_EACH_CHECK = pytest.mark.parametrize("when", ["first_check", "last_check"])


class _Case:
    """One admitted review job and a worker that the test thread drives as the daemon owner."""

    def __init__(self, base: Path, runner: SpyReviewRunner, **setup: Any) -> None:
        self.runner = runner
        self.rt: Runtime
        self.clock: FakeClock
        self.rcpt: ReviewHostReceipt
        self.rt, self.clock, self.cred, self.ws, self.sref, self.tid, self.ev, self.rcpt, _svc = _setup_review_case(
            base, runner=runner, **setup
        )
        self.kernel = StagedKernelStore(self.rt.store, self.rt.policy, writer_epoch=self.rt.lease.epoch)
        self.jobs = JobService(
            self.kernel, self.kernel, self.rt.policy, self.clock,
            writer_epoch=self.rt.lease.epoch, accounting=self.rt.policy,
        )
        self.worker = DaemonReviewWorker()
        self.job_id = ""
        self._on_owner: Callable[[], None] = lambda: None
        self._changes_due = 0

    def admit(self) -> None:
        self.job_id = _admit_manual(self.rt, self.clock, self.cred, self.ws, self.tid, self.rcpt)

    def step(self, *, is_stopping: bool = False) -> bool:
        return self.worker.step(
            rt=self.rt,
            job_store=self.kernel,
            clock=self.clock,
            hooks=DaemonTestHooks(
                review_profile_resolver=lambda _rt: (self.rcpt, self.rcpt.fingerprint),
                review_runner=self.runner,
                review_worker_enabled=True,
            ),
            allow_new_jobs=True,
            can_start_job=True,
            is_stopping=is_stopping,
        )

    def drive(self) -> None:
        self.step()
        limit = time.monotonic() + _DRIVE_LIMIT_S
        while not self.worker.is_drained:
            assert time.monotonic() < limit, "review worker did not finish"
            self._on_owner()
            self.step()
            time.sleep(0.005)
        assert self._changes_due == 0, "the job ended before the change was made at the intended check"

    def change_at(self, when: str, monkeypatch: pytest.MonkeyPatch, change: Callable[[], None]) -> None:
        """Apply ``change`` on the owner thread, after the send is prepared and before the given check."""
        self._changes_due += 1
        if when == "last_check":
            reached, changed = threading.Event(), threading.Event()

            def pause() -> None:
                reached.set()
                assert changed.wait(_DRIVE_LIMIT_S)

            def on_owner() -> None:
                if reached.is_set() and not changed.is_set():
                    change()
                    self._changes_due -= 1
                    changed.set()

            self.runner.before_gate = pause
            self._on_owner = on_owner
            return
        real = factory_mod.prepare_daemon_review_worker_run

        def prepared_then_changed(*args: Any, **kwargs: Any) -> Any:
            res = real(*args, **kwargs)
            change()
            self._changes_due -= 1
            return res

        monkeypatch.setattr(worker_mod, "prepare_daemon_review_worker_run", prepared_then_changed)

    def window(self) -> tuple[str, str | None]:
        row = self.rt.store._db.execute(
            "SELECT status, terminal_reason FROM skill_review_windows WHERE job_id = ?", (self.job_id,)
        ).fetchone()
        return str(row[0]), None if row[1] is None else str(row[1])

    def invocation(self) -> dict[str, Any]:
        with contextlib.closing(sqlite3.connect(self.rt.root.policy_db)) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT * FROM skill_review_invocations WHERE job_id = ?", (self.job_id,)).fetchone()
        return dict(row)

    def provider_states(self) -> list[InvocationState]:
        store = SkillReviewStoreAdapter(self.rt.store, self.rt.policy)
        return [state for _id, _attempt, state, _usage in store.read_provider_invocations_for_job(self.job_id)]


def _spy(title: str = "Launch Gate Skill") -> SpyReviewRunner:
    return SpyReviewRunner([SpyRunnerStep(_draft_output(title))])


def _set_policy(case: _Case, **changes: bool) -> None:
    flags = {
        "provider_egress_enabled": True,
        "automatic_capture_enabled": True,
        "manual_submission_enabled": True,
        "post_session_review_enabled": True,
    } | changes
    case.rt.policy.set_repo_policy(case.ws.repo_id, **flags)


def test_unchanged_job_is_sent_once_and_commits(trusted_tmp: Path) -> None:
    case = _Case(trusted_tmp, _spy())
    try:
        case.admit()
        case.drive()
        assert case.runner.calls == 1
        assert case.window()[0] == "succeeded_draft"
        inv = case.invocation()
        assert (inv["state"], inv["spawned"], inv["counted"]) == ("settled", 1, 1)
    finally:
        case.rt.close()


@_AT_EACH_CHECK
@pytest.mark.parametrize("change", ["approval_expires", "approval_revoked", "egress_withdrawn"])
def test_recipient_authority_lost_after_preparation_blocks_the_send(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, change: str, when: str
) -> None:
    """S2-01: material shown to one recipient may go to another only while the approval and egress still hold."""
    case = _Case(trusted_tmp, _spy())
    try:
        target = case.rcpt.fingerprint.recipient_profile
        with case.rt.store._immediate() as db:
            db.execute(
                "UPDATE session_segments SET account_digest = ? WHERE session_ref = ?",
                ("sha256:" + "a" * 64, case.sref),
            )
        case.rt.policy.set_skill_review_recipient_approval(
            approval_id="appr-launch", owner_id="dan", repo_id=case.ws.repo_id, target_profile=target,
            expires_at=case.clock.now() + dt.timedelta(minutes=5), now=case.clock.now(),
        )

        def lose_authority() -> None:
            if change == "approval_expires":
                case.clock.advance(dt.timedelta(minutes=5))
            elif change == "approval_revoked":
                case.rt.policy.revoke_skill_review_recipient_approval(
                    approval_id="appr-launch", owner_id="dan", repo_id=case.ws.repo_id, now=case.clock.now()
                )
            else:
                _set_policy(case, provider_egress_enabled=False)

        case.admit()
        case.change_at(when, monkeypatch, lose_authority)
        case.drive()
        assert case.runner.calls == 0
        inv = case.invocation()
        assert (inv["spawned"], inv["counted"]) == (0, 0)
    finally:
        case.rt.close()


@_AT_EACH_CHECK
@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("manual_off", "blocked_by_policy"),
        ("review_off", "post_session_review_disabled"),
        ("receipt_old", "profile_unverified"),
        ("session_active", "session_still_active"),
        ("source_quarantined", "source_unavailable"),
        ("quota_off", "quota_exhausted"),
    ],
)
def test_every_other_launch_condition_is_still_checked(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, change: str, reason: str, when: str
) -> None:
    """The conditions of the removed worker-side SQL copy hold through the one remaining decision."""
    case = _Case(trusted_tmp, _spy())
    try:

        def apply() -> None:
            if change == "manual_off":
                _set_policy(case, manual_submission_enabled=False)
            elif change == "review_off":
                _set_policy(case, post_session_review_enabled=False)
            elif change == "receipt_old":
                case.clock.advance(dt.timedelta(days=10))
            elif change == "session_active":
                with case.rt.store._immediate() as db:
                    db.execute("UPDATE sessions SET state = 'active' WHERE session_ref = ?", (case.sref,))
            elif change == "source_quarantined":
                digest = case.rt.store._db.execute(
                    "SELECT payload_digest FROM capture_events WHERE event_id = ?", (case.ev,)
                ).fetchone()[0]
                case.rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": str(digest)})
            else:
                case.rt.policy.set_skill_review_quota_config(
                    owner_id="dan", repo_id=case.ws.repo_id, enabled=False, max_reviews_per_day=0
                )

        case.admit()
        case.change_at(when, monkeypatch, apply)
        case.drive()
        assert case.runner.calls == 0
        assert case.window()[1] == reason
    finally:
        case.rt.close()


@_AT_EACH_CHECK
def test_utc_midnight_after_the_reservation_refuses_the_launch(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    """S2-02: a launch may only use a reservation of its own UTC day, so today's count can never miss one."""
    case = _Case(trusted_tmp, _spy(), max_reviews_per_day=1)
    try:
        case.admit()
        case.change_at(when, monkeypatch, lambda: case.clock.advance(dt.timedelta(hours=11)))
        case.drive()
        assert case.runner.calls == 0
        assert case.window()[1] == "quota_exhausted"
        inv = case.invocation()
        assert (inv["spawned"], inv["counted"]) == (0, 0), "yesterday's unused reservation must be released"
    finally:
        case.rt.close()


def test_failure_after_the_launch_was_granted_is_counted_with_unknown_cost(trusted_tmp: Path) -> None:
    """S2-03: once the host may have run, an exception never becomes "nothing ran, cost 0"."""

    def cleanup_fails() -> None:
        raise OSError("isolated home could not be removed")

    case = _Case(trusted_tmp, SpyReviewRunner([SpyRunnerStep(_draft_output("x"), on_run=cleanup_fails)]))
    try:
        case.admit()
        case.drive()
        assert case.runner.calls == 1
        inv = case.invocation()
        assert (inv["spawned"], inv["counted"], inv["cost_usd"]) == (1, 1, "unknown")
        assert case.provider_states() == [InvocationState.OUTCOME_UNKNOWN]
        assert case.window()[1] == "runner_failed"
    finally:
        case.rt.close()


def test_worker_thread_that_cannot_start_leaves_nothing_to_join(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S2-04: a failed start settles the job as not run, and shutdown still works."""
    case = _Case(trusted_tmp, _spy())
    try:
        case.admit()

        class NoThread(threading.Thread):
            def start(self) -> None:
                raise RuntimeError("can't start new thread")

        monkeypatch.setattr(threading, "Thread", NoThread)
        assert case.step() is False
        monkeypatch.undo()
        assert case.worker.is_drained
        case.worker.begin_stop()
        assert case.worker.join(1.0) is True
        inv = case.invocation()
        assert (inv["state"], inv["spawned"], inv["counted"]) == ("settled", 0, 0)
        job = case.kernel.transact(lambda tx: tx.read_job(case.job_id))
        assert job is not None and job.state is JobState.CANCELLED
    finally:
        case.rt.close()


@_AT_EACH_CHECK
def test_job_cancelled_after_preparation_is_not_sent(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    """S2-05: the launch needs the running lease, not only the job id and attempt."""
    case = _Case(trusted_tmp, _spy())
    try:
        case.admit()
        scope = Scope(case.ws.repo_id, case.ws.checkout_id)

        def cancel() -> None:
            case.jobs.cancel(case.job_id, case.cred.principal, selected_scope=scope)

        case.change_at(when, monkeypatch, cancel)
        case.drive()
        assert case.runner.calls == 0
    finally:
        case.rt.close()


def test_stop_releases_a_worker_waiting_for_the_owner(trusted_tmp: Path) -> None:
    """The owner thread joins the worker at shutdown, so a waiting worker must not need an owner step to end."""
    case = _Case(trusted_tmp, _spy())
    try:
        case.admit()
        assert case.step() is True
        case.worker.begin_stop()
        started = time.monotonic()
        assert case.worker.join(5.0) is True
        assert time.monotonic() - started < 2.0
        assert case.runner.calls == 0
        case.worker.discard_on_teardown()
        assert case.worker.is_drained
    finally:
        case.rt.close()


def test_declared_shutdown_never_grants_a_waiting_launch(trusted_tmp: Path) -> None:
    """R3-02: the owner knows of the stop before the worker is told, and must not answer in between."""
    case = _Case(trusted_tmp, _spy())
    try:
        case.admit()
        assert case.step() is True
        limit = time.monotonic() + _DRIVE_LIMIT_S
        while case.worker._launch is None:
            assert time.monotonic() < limit, "worker did not ask"
            time.sleep(0.005)
        case.step(is_stopping=True)
        assert case.worker.join(5.0) is True
        assert case.runner.calls == 0
        case.worker.discard_on_teardown()
        assert case.worker.is_drained
    finally:
        case.rt.close()


@_AT_EACH_CHECK
@pytest.mark.parametrize("change", ["left_the_task", "other_model_call", "nothing"])
def test_a_send_needs_every_prepared_item_to_be_unchanged(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, change: str, when: str
) -> None:
    """R3-03: every prepared item must still be loaded, unchanged, for this task; another valid item is not enough."""
    case = _Case(trusted_tmp, _spy(), end_session=False)
    try:
        ids: dict[str, Any] = {
            "repo_id": case.ws.repo_id, "checkout_id": case.ws.checkout_id,
            "session_ref": case.sref, "task_id": case.tid,
        }
        segment = case.rt.store._db.execute(
            "SELECT segment_id FROM session_segments WHERE session_ref = ?", (case.sref,)
        ).fetchone()[0]
        second = record_exposed_event(
            case.rt, case.clock, principal_id=case.cred.principal.principal_id, segment_id=str(segment),
            stream="stream-b", seq=2, payload={"command": "ruff", "exit_code": 0, "signal": "second_item"}, **ids,
        )
        end_review_session(case.rt, case.clock, **ids)
        case.admit()

        def apply() -> None:
            if change == "nothing":
                return
            with case.rt.store._immediate() as db:
                if change == "left_the_task":
                    cur = db.execute("DELETE FROM session_task_events WHERE event_id = ?", (second,))
                else:
                    cur = db.execute(
                        "UPDATE capture_exposure SET completed_model_call_id = 'mcall-other' WHERE event_id = ?",
                        (second,),
                    )
                assert cur.rowcount >= 1

        case.change_at(when, monkeypatch, apply)
        case.drive()
        if change == "nothing":
            assert case.runner.calls == 1
            assert "error_fixed" in case.runner.prompts[0] and "second_item" in case.runner.prompts[0]
        else:
            assert case.runner.calls == 0
            assert case.window()[1] == "source_unavailable"
    finally:
        case.rt.close()
