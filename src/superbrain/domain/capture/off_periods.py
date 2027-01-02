"""Was capture switched off for the repository when a hook wrote an event? (spec 13.2)"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta

OffPeriod = tuple[datetime, datetime | None]
"""From when capture was off until when; ``None`` while it still is."""


def off_periods(switches: Iterable[tuple[datetime, bool]]) -> tuple[OffPeriod, ...]:
    """``switches`` are ``(when, on)`` in the order the owner made them. Capture is on before the first."""
    found: list[OffPeriod] = []
    since: datetime | None = None
    for when, on in switches:
        if on and since is not None:
            found.append((since, when))
            since = None
        elif not on and since is None:
            since = when
    if since is not None:
        found.append((since, None))
    return tuple(found)


def recorded_while_off(recorded_at: str, periods: Sequence[OffPeriod]) -> bool:
    """A time given in whole seconds stands for the whole second: an event that may be from an off period is.

    Zeros at the end say nothing: whoever passed the time on may have filled it up to six digits.
    """
    start = datetime.fromisoformat(recorded_at.replace("Z", "+00:00"))
    _, _, rest = recorded_at.partition(".")
    digits = len(rest[: len(rest) - len(rest.lstrip("0123456789"))].rstrip("0"))
    length = timedelta(microseconds=10 ** max(0, 6 - digits))
    # the length is taken from the switch: the last moment a clock can show has nothing after it
    return any(start > since - length and (until is None or start < until) for since, until in periods)


__all__ = ["OffPeriod", "off_periods", "recorded_while_off"]
