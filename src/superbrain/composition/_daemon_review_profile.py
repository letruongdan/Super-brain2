"""Checks the review profile away from the daemon owner thread: it reads and runs a host binary of any size.

The owner asks for a check only while a review waits, uses each result for one pass and then drops it. The result is
not a cache: every launch still re-checks the binary, its configuration and the full gate right before the spawn.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from superbrain.composition._daemon_handoff_factory import (
    ReviewProfile,
    build_bound_review_runner,
    default_review_profile_resolver,
)
from superbrain.core.errors import BrainError
from superbrain.core.incidents import log_failure
from superbrain.ports.clock import Clock
from superbrain.storage.runtime import Runtime

if TYPE_CHECKING:
    from superbrain.composition._daemon_session import DaemonTestHooks
    from superbrain.ports.skill_review import ReviewRunnerPort

_LOGGER = logging.getLogger(__name__)
# A task that stays refused keeps asking, so rest this many times as long as the last check ran (about 9 % of a core).
_REST_FACTOR = 10
_MAX_REST_S = 300.0  # the measured time is not ours to trust: it includes a laptop's sleep or a virus scan


@dataclass(frozen=True)
class CheckedReviewProfile:
    """One finished check: the verified profile (``None`` if refused) and the runner bound to it."""

    profile: ReviewProfile | None
    runner: ReviewRunnerPort


def resolve_startup_review_profile(rt: Runtime, clock: Clock, hooks: DaemonTestHooks) -> ReviewProfile | None:
    """Profile for the handoff tools, read once before the daemon serves; reviews are launched only from a check."""
    if rt.store.schema_version < 14 or rt.policy.schema_version < 11:
        return None
    try:
        if hooks.review_profile_resolver is not None:
            return hooks.review_profile_resolver(rt)
        return default_review_profile_resolver(rt, now=clock.now(), probe_host_version=False)
    except BrainError as err:
        code = err.code.value
    except Exception:  # noqa: BLE001 - reviews are optional: no profile, but the daemon still serves
        log_failure("startup_review_profile")
        code = "unexpected"
    _LOGGER.warning("startup review profile check failed (code=%s)", code)
    return None


def check_review_profile(rt: Runtime, clock: Clock, hooks: DaemonTestHooks) -> CheckedReviewProfile:
    """Verify the installed profile and bind a runner to it. Uses only files, never the owner's stores."""
    accepted = hooks.accepted_build_digests
    if hooks.review_profile_resolver is not None:
        profile = hooks.review_profile_resolver(rt)
    else:
        profile = default_review_profile_resolver(rt, now=clock.now(), accepted_build_digests=accepted)
    if hooks.review_runner is not None:
        return CheckedReviewProfile(profile, hooks.review_runner)
    return CheckedReviewProfile(profile, build_bound_review_runner(rt, profile, accepted_build_digests=accepted))


class ReviewProfileChecker:
    """Runs at most one check at a time. Only the owner thread calls ``request`` and ``take``."""

    def __init__(
        self, *, notify_work: Callable[[], None] | None = None, monotonic: Callable[[], float] = time.monotonic
    ) -> None:
        self._notify_work = notify_work
        self._monotonic = monotonic
        self._lock = threading.Lock()
        self._generation = 0
        self._running = False
        self._not_before = float("-inf")
        self._result: CheckedReviewProfile | None = None

    def request(self, check: Callable[[], CheckedReviewProfile]) -> None:
        """Start ``check`` unless one is running, its result is waiting, or the last one was too recent."""
        with self._lock:
            if self._running or self._result is not None or self._monotonic() < self._not_before:
                return
            self._running = True
            generation = self._generation
        thread = threading.Thread(
            target=self._run, args=(check, generation), name="superbrain-review-profile", daemon=True
        )
        try:
            thread.start()
        except RuntimeError:
            _LOGGER.warning("review profile check could not start")
            with self._lock:
                self._running = False

    def _run(self, check: Callable[[], CheckedReviewProfile], generation: int) -> None:
        started = self._monotonic()
        result: CheckedReviewProfile | None = None
        try:
            result = check()
        except BrainError as err:
            _LOGGER.warning("review profile check failed (code=%s)", err.code.value)
        except Exception:  # noqa: BLE001 - no result means no review; the text may hold local paths
            _LOGGER.warning("review profile check failed (code=unexpected)")
        finished = self._monotonic()
        with self._lock:
            self._running = False
            if generation != self._generation:
                return
            self._not_before = finished + min(_REST_FACTOR * (finished - started), _MAX_REST_S)
            self._result = result
        if result is not None and self._notify_work is not None:
            self._notify_work()

    def take(self) -> CheckedReviewProfile | None:
        """Return a finished check once; the next pass needs a new one."""
        with self._lock:
            result, self._result = self._result, None
            return result

    def discard(self) -> None:
        """A restore or a stop: whatever was checked before it is never used, nor does it delay the next check."""
        with self._lock:
            self._generation += 1
            self._not_before = float("-inf")
            self._result = None
