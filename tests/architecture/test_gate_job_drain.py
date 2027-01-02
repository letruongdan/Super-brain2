"""The gate closes a Windows job: it waits for a process that is ending, and gives up when one never ends."""

from __future__ import annotations

import ctypes
import sys
import unittest.mock as mock
from collections.abc import Callable, Iterator
from ctypes import wintypes
from typing import Any

import pytest

from scripts import gate

Answer = tuple[int, int, list[int]]  # what the call returns, processes counted, processes listed


@pytest.fixture
def close_job(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[Callable[[int], Answer]], list[int]]]:
    """Close a job whose process list is what ``answer`` says for the space given; returns the spaces asked with."""
    def run(answer: Callable[[int], Answer]) -> list[int]:
        asked: list[int] = []

        def query(_job: Any, _what: int, buffer: Any, size: int, _returned: Any) -> int:
            offset = ctypes.sizeof(ctypes.c_size_t)  # two DWORDs, padded to the pointer size
            offset = max(offset, 2 * ctypes.sizeof(wintypes.DWORD))
            asked.append((size - offset) // ctypes.sizeof(ctypes.c_size_t))
            ok, assigned, listed = answer(asked[-1])
            head = ctypes.cast(buffer, ctypes.POINTER(wintypes.DWORD))
            head[0], head[1] = assigned, len(listed)
            ids = ctypes.cast(ctypes.addressof(head.contents) + offset, ctypes.POINTER(ctypes.c_size_t))
            for index, pid in enumerate(listed):
                ids[index] = pid
            return ok

        kernel32 = mock.MagicMock()
        kernel32.QueryInformationJobObject.side_effect = query
        kernel32.WaitForSingleObject.return_value = 0
        kernel32.OpenProcess.return_value = 7
        monkeypatch.setattr(ctypes, "WinDLL", lambda *_args, **_kwargs: kernel32, raising=False)
        monkeypatch.setattr(ctypes, "set_last_error", lambda _code: 0, raising=False)
        monkeypatch.setattr(ctypes, "get_last_error", lambda: 234, raising=False)
        try:
            gate._win32_close_job(1, terminate=True)
        finally:
            assert kernel32.CloseHandle.called
        return asked

    monkeypatch.setattr(sys, "platform", "win32")
    yield run


def test_a_process_that_is_ending_is_waited_for(close_job: Any) -> None:
    answers: Iterator[Answer] = iter([*[(1, 1, [])] * 20, (1, 0, [])])
    assert close_job(lambda _space: next(answers)) == [64] * 21


def test_a_longer_list_is_read_again_with_more_space(close_job: Any) -> None:
    lists = iter([list(range(1, 101)), []])

    def answer(space: int) -> Answer:
        return (0, 100, []) if space == 64 else (1, len(pids := next(lists)), pids)

    assert close_job(answer) == [64, 128, 64, 128]


@pytest.mark.parametrize(("answer", "message"), [
    ((1, 1, []), "stayed incomplete"), ((0, 1 << 20, []), "exceeds the drain limit")])
def test_a_list_that_never_settles_ends_the_gate(
    close_job: Any, monkeypatch: pytest.MonkeyPatch, answer: Answer, message: str
) -> None:
    monkeypatch.setattr(gate, "_WIN32_JOB_DRAIN_TIMEOUT_S", 0.1)
    with pytest.raises(RuntimeError, match=message):
        close_job(lambda _space: answer)
