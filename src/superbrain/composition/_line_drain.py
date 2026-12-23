"""A bounded queue with its own writer thread, so the threads that record a line never wait for a disk or a reader."""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable, Sequence

__all__ = ["LineDrain"]

_BATCH = 256


class LineDrain:
    """Hands queued lines to ``write(lines, lost)`` in order; a full queue or a failed write is counted as lost.

    ``offer`` may be re-entered by the same thread (a finalizer that fails while a line is being queued), so it uses
    only ``SimpleQueue`` and a re-entrant lock.
    """

    def __init__(
        self,
        name: str,
        write: Callable[[Sequence[bytes], int], None],
        *,
        max_records: int,
        idle_s: float | None = None,
        on_idle: Callable[[], None] | None = None,
    ) -> None:
        self._name = name
        self._write = write
        self._max_records = max_records
        self._idle_s = idle_s
        self._on_idle = on_idle
        self._items: queue.SimpleQueue[bytes | None] = queue.SimpleQueue()
        self._lost = 0
        self._lost_lock = threading.RLock()
        self._thread: threading.Thread | None = None

    def offer(self, line: bytes) -> None:
        if self._items.qsize() >= self._max_records:
            self.count_lost(1)
        else:
            self._items.put(line)

    def count_lost(self, count: int) -> None:
        with self._lost_lock:
            self._lost += count

    def start(self) -> bool:
        thread = threading.Thread(target=self._run, name=self._name, daemon=True)
        try:
            thread.start()
        except RuntimeError:
            return False
        self._thread = thread
        return True

    def close(self) -> None:
        """Ask the writer to finish what is queued; ``join`` waits for it."""
        self._items.put(None)

    def join(self, timeout_s: float) -> None:
        if self._thread is not None:
            self._thread.join(max(0.0, timeout_s))

    def _run(self) -> None:
        stop = False
        while not stop:
            batch: list[bytes] = []
            try:
                item = self._items.get(timeout=self._idle_s)
                while item is not None:
                    batch.append(item)
                    if len(batch) >= _BATCH:
                        break
                    item = self._items.get_nowait()
                stop = item is None
            except queue.Empty:
                if not batch:
                    if self._on_idle is not None:
                        self._on_idle()
                    continue
            with self._lost_lock:
                lost, self._lost = self._lost, 0
            if not batch and not lost:
                continue
            try:
                self._write(batch, lost)
            except Exception:  # noqa: BLE001 - reported as lost records once a write succeeds again
                self.count_lost(lost + len(batch))
