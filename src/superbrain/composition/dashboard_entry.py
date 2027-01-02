"""``brain dashboard``: open a page on this computer that shows what ``brain report`` and the doctor know.

``brain dashboard --profile <file> [--print-url-only]`` serves the page until the command is stopped. It changes
nothing: it asks the running brain only questions that read, and the page has no way to approve or to change anything.
"""

from __future__ import annotations

import signal
import sys
import threading
import webbrowser
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.daemon_config import read_client_profile
from superbrain.composition._operator_client import load_operator_client, write_error_code
from superbrain.composition.dashboard_reader import PERIODS, DashboardReader
from superbrain.composition.dashboard_render import CSP, render_page
from superbrain.composition.dashboard_server import DashboardServer
from superbrain.composition.review_web_entry import unwrap_operator_data
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import print_failure_detail
from superbrain.ports.os import OsAdapters

FIRST_PERIOD = "30"


def parse_args(args: Sequence[str]) -> tuple[Path, bool] | None:
    """The profile, and whether a browser is opened. ``None`` for anything that is not exactly this command."""
    rest = list(args)
    opens = "--print-url-only" not in rest
    if not opens:
        rest.remove("--print-url-only")
    if len(rest) != 3 or rest[:2] != ["dashboard", "--profile"]:
        return None
    profile = Path(rest[2])
    return None if not profile.is_absolute() or ".." in profile.parts or "\x00" in rest[2] else (profile, opens)


def make_reader(profile: Path, os_: OsAdapters) -> DashboardReader:
    def connect() -> Callable[[str, Mapping[str, object]], Mapping[str, Any]]:
        client = load_operator_client(profile, os_=os_)
        return lambda path, body: unwrap_operator_data(client.call(path, body))

    return DashboardReader(connect, profile.parent)


def make_server(reader: DashboardReader) -> DashboardServer:
    def show(period: str, live: bool) -> str:
        return render_page(
            reader.look(period), reader.capture(), now=datetime.now(UTC), period=period, live=live)

    return DashboardServer(show, periods=frozenset(PERIODS), first_period=FIRST_PERIOD, csp=CSP)


def run_dashboard_cli(
    args: Sequence[str], *, os_: OsAdapters | None = None, stop: threading.Event | None = None
) -> int:
    parsed = parse_args(args)
    if parsed is None:
        write_error_code(ErrorCode.INVALID_INPUT)
        return 2
    profile, opens = parsed
    adapters = os_ if os_ is not None else os_adapters()
    stopped = stop if stop is not None else threading.Event()
    try:
        read_client_profile(profile, adapters)  # a wrong profile is told here; a closed brain, on the page
        reader = make_reader(profile, adapters)
        with make_server(reader) as server:
            reader.start()
            try:
                sys.stdout.write(f"{server.launch_url}\nThe link works once. Press Ctrl+C to close the page.\n")
                sys.stdout.flush()
                if opens:
                    webbrowser.open(server.launch_url)
                _wait(stopped)
            finally:
                reader.stop()
        return 0
    except BrainError as err:
        write_error_code(err.code)
        print_failure_detail()
        return 1
    except OSError:
        write_error_code(ErrorCode.IO_ERROR)
        print_failure_detail()
        return 1


def _wait(stopped: threading.Event) -> None:
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        number = getattr(signal, name, None)
        if number is not None and threading.current_thread() is threading.main_thread():
            signal.signal(number, lambda _signal, _frame: stopped.set())
    while not stopped.wait(timeout=0.5):  # in short waits, or Windows delivers no Ctrl+C
        pass


def main(argv: Sequence[str] | None = None) -> int:
    return run_dashboard_cli(list(sys.argv[1:] if argv is None else argv))


if __name__ == "__main__":
    raise SystemExit(main())
