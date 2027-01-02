"""Where a capture hook writes down a failure of its own."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

CAPTURE_LOG_DIR = "capture-logs"
"""Beside the profiles: where the hooks of connected checkouts write down their failures."""
MAX_HOOK_LOG_BYTES = 1024 * 1024
"""Once a day's hook log is this large, further failures of that day add nothing and are not written."""


def daily_hook_log(configured: Path, now: datetime) -> Path:
    """The file for ``now``'s day. Only the brain's own folder is split by day: elsewhere the caller chose the name."""
    if configured.parent.name != CAPTURE_LOG_DIR:
        return configured
    return configured.with_name(f"{configured.stem}.{now.astimezone(UTC):%Y-%m-%d}{configured.suffix}")
