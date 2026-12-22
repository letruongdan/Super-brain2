# ruff: noqa
"""pytest plugin (CI diagnostic only): process stalls, silent loopback connection drops and slow owner stops.

Loaded from tests/conftest.py on the diagnostic commit. Writes one JSON line per observation to $RUNNER_TEMP/diag.
"""

from __future__ import annotations

import inspect
import json
import os
import sys
import threading
import time
from pathlib import Path

OUT = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "diag"
OUT.mkdir(parents=True, exist_ok=True)
FILE = open(OUT / f"pytest-{os.getpid()}.jsonl", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
CURRENT = {"test": ""}
_SLEEP = time.sleep  # tests patch time.sleep


def emit(kind: str, **data: object) -> None:
    row = {"t": round(time.time(), 3), "pid": os.getpid(), "kind": kind, "test": CURRENT["test"][-110:], **data}
    FILE.write(json.dumps(row, default=str) + "\n")


def _stacks() -> dict[str, list[str]]:
    names = {t.ident: t.name for t in threading.enumerate()}
    out = {}
    for ident, frame in sys._current_frames().items():
        rows = []
        f = frame
        while f is not None and len(rows) < 7:
            rows.append(f"{Path(f.f_code.co_filename).name}:{f.f_lineno}:{f.f_code.co_name}")
            f = f.f_back
        out[names.get(ident, str(ident))] = rows
    return out


def _heartbeat() -> None:
    last, last_cpu = time.perf_counter(), time.process_time()
    while True:
        _SLEEP(0.02)
        now, cpu = time.perf_counter(), time.process_time()
        if now - last > 0.3:
            emit("gil_gap", gap_s=round(now - last, 3), cpu_s=round(cpu - last_cpu, 3), stacks=_stacks())
        last, last_cpu = time.perf_counter(), time.process_time()


def _patch() -> None:
    from superbrain.cli_api import _loopback_server_flow as flow
    from superbrain.composition import _daemon_session_work as work

    src = inspect.getsource(flow._conn_worker)
    for old, new in (
        ("    try:\n        handshake_deadline_ns", "    _t = [time.perf_counter()]\n    try:\n        handshake_deadline_ns"),
        ("        ssl_sock.do_handshake()\n", "        _t.append(time.perf_counter())\n        ssl_sock.do_handshake()\n"
         "        _t.append(time.perf_counter())\n"),
        ("    except (TimeoutError, ssl.SSLError, OSError):\n        return\n",
         "    except (TimeoutError, ssl.SSLError, OSError) as _err:\n"
         "        emit('conn_drop', err=repr(_err), done=handshake_completed, age=round(time.perf_counter() - _t[0], 3),"
         " steps=[round(x - _t[0], 3) for x in _t[1:]])\n        return\n"),
    ):
        assert src.count(old) == 1, old
        src = src.replace(old, new)
    flow.emit, flow.time = emit, time  # type: ignore[attr-defined]
    exec(compile("from __future__ import annotations\n" + src, flow.__file__, "exec"), flow.__dict__)  # noqa: S102

    def timed(mod: object, name: str, floor: float) -> None:
        real = getattr(mod, name)

        def run(*a: object, **k: object) -> object:
            t0 = time.perf_counter()
            try:
                return real(*a, **k)
            finally:
                took = time.perf_counter() - t0
                if took >= floor:
                    emit("slow", what=name, s=round(took, 3))

        setattr(mod, name, run)

    from superbrain.application import owner_loop
    from superbrain.cli_api import loopback
    from superbrain.composition import _daemon_session as sess

    timed(work, "remove_own_endpoint", 0.1)
    timed(work, "teardown_on_owner", 0.2)
    timed(work, "step_owner_work", 0.3)
    timed(work, "run_daemon_review_scan", 0.2)
    timed(sess._AdmittedOwnerSession, "join_worker", 0.2)
    timed(sess._AdmittedOwnerSession, "begin_stop", 0.2)
    timed(owner_loop.OwnerLoop, "stop", 0.8)
    timed(loopback.LoopbackClient, "call", 0.8)

    import sqlite3

    real_connect = sqlite3.connect

    class Conn(sqlite3.Connection):
        def execute(self, sql: str, *a: object) -> sqlite3.Cursor:  # type: ignore[override]
            t0 = time.perf_counter()
            try:
                return super().execute(sql, *a)  # type: ignore[arg-type]
            finally:
                took = time.perf_counter() - t0
                if took >= 0.3:
                    emit("sql", s=round(took, 3), sql=sql[:60], thread=threading.current_thread().name)

        def close(self) -> None:
            t0 = time.perf_counter()
            super().close()
            took = time.perf_counter() - t0
            if took >= 0.3:
                emit("sql", s=round(took, 3), sql="<close>", thread=threading.current_thread().name)

    def connect(*a: object, **k: object) -> sqlite3.Connection:
        k.setdefault("factory", Conn)
        return real_connect(*a, **k)  # type: ignore[call-overload]

    if os.environ.get('DIAG_SQL'):
        sqlite3.connect = connect  # type: ignore[assignment]


def pytest_runtest_logstart(nodeid: str, location: object) -> None:
    CURRENT["test"] = nodeid


def pytest_runtest_logreport(report: object) -> None:
    if getattr(report, "failed", False):
        emit("FAILED", when=report.when, s=round(report.duration, 2), text=str(report.longrepr)[-600:])


_patch()
threading.Thread(target=_heartbeat, name="diag-heartbeat", daemon=True).start()
emit("start", argv=sys.argv[-1][-80:])
