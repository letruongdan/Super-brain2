# ruff: noqa
"""CI diagnostic only: machine-wide scheduling gaps and disk flush time, sampled outside the test processes."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

out = Path(os.environ["RUNNER_TEMP"]) / "diag"
out.mkdir(parents=True, exist_ok=True)
log = open(out / "machine.jsonl", "a", encoding="utf-8", buffering=1)  # noqa: SIM115


def emit(kind: str, s: float) -> None:
    log.write(json.dumps({"t": round(time.time(), 3), "kind": kind, "s": round(s, 3)}) + "\n")


def disk(root: Path, kind: str) -> None:
    path = root / f"diag-flush-{os.getpid()}"
    with open(path, "wb") as fh:
        while True:
            t0 = time.perf_counter()
            fh.seek(0)
            fh.write(b"x" * 4096)
            fh.flush()
            os.fsync(fh.fileno())
            took = time.perf_counter() - t0
            if took > 0.3:
                emit(kind, took)
            time.sleep(0.05)


threading.Thread(target=disk, args=(Path(os.environ["RUNNER_TEMP"]), "flush_temp"), daemon=True).start()
threading.Thread(target=disk, args=(Path(os.environ["LOCALAPPDATA"]), "flush_localappdata"), daemon=True).start()
last = time.perf_counter()
emit("machine_start", 0.0)
while True:
    time.sleep(0.02)
    now = time.perf_counter()
    if now - last > 0.3:
        emit("machine_gap", now - last)
    last = now
    if (out / "stop").exists():
        sys.exit(0)
