"""The raw-text nesting check: brackets inside string literals do not count, and its cost stays linear in the input."""

from __future__ import annotations

import random
import sys
import time
from types import FrameType

import pytest

from superbrain.adapters.harness._strict_json import strict_json_loads
from superbrain.core import _json_parse
from superbrain.core._json_parse import json_nesting_depth_exceeded

LINEAR_PROBE_CHARS = 98_304


def _reference(text: str, max_depth: int) -> bool:
    """Character-by-character definition of the rule."""
    depth = 0
    in_string = escaped = False
    for char in text:
        if escaped:
            escaped = False
        elif in_string:
            escaped = char == "\\"
            in_string = char != '"'
        elif char == '"':
            in_string = True
        elif char in "{[":
            depth += 1
            if depth > max_depth:
                return True
        elif char in "}]":
            depth = max(0, depth - 1)
    return False


@pytest.mark.parametrize(
    ("text", "exceeded"),
    [
        ("[" * 32 + "]" * 32, False),
        ("[" * 33 + "]" * 33, True),
        ('{"a":' * 33, True),
        ("[]" * 100, False),
        ("]" * 40 + "[" * 33, True),
        ('"' + "[" * 40 + '"', False),
        ('"' + "[" * 40, False),
        ('"\\"' + "[" * 40 + '"', False),
        ('"\\\\"' + "[" * 33, True),
        ('"a\n"' + "[" * 33, True),
        ("[" * 40 + '"\\', True),
    ],
)
def test_depth_boundary_and_string_literals(text: str, exceeded: bool) -> None:
    assert _reference(text, 32) is exceeded
    assert json_nesting_depth_exceeded(text) is exceeded


def test_matches_the_reference_on_random_text() -> None:
    rng = random.Random(20261221)
    for _ in range(20_000):
        text = "".join(rng.choice('"\\{}[]a\n,"\\[{é') for _ in range(rng.randrange(40)))
        max_depth = rng.randrange(6)
        assert json_nesting_depth_exceeded(text, max_depth=max_depth) is _reference(text, max_depth), (text, max_depth)


@pytest.mark.parametrize("filler", ["a", '"', '\\"', "\\", "é"])
def test_long_input_after_the_last_bracket_is_linear(filler: str) -> None:
    """A scan that retries from each character takes far longer than the limit; a linear one takes milliseconds."""
    body = "[]" * 40 + filler * (LINEAR_PROBE_CHARS // len(filler))
    started = time.perf_counter()
    assert json_nesting_depth_exceeded(body) is False
    assert json_nesting_depth_exceeded(body[:80] + '"' + body[80:]) is False
    assert time.perf_counter() - started < 5.0


class _MisleadingText(str):
    def count(self, *_args: object) -> int:
        return 0


@pytest.mark.parametrize("limit", [0, 32, 64])
def test_overridden_count_cannot_hide_the_depth(limit: int) -> None:
    text = _MisleadingText("[" * (limit + 1) + "]" * (limit + 1))
    assert json_nesting_depth_exceeded(text, max_depth=limit) is True
    assert json_nesting_depth_exceeded(_MisleadingText("[" * limit + "]" * limit), max_depth=limit) is False


def test_strict_json_refuses_deep_text_with_an_overridden_count() -> None:
    with pytest.raises(ValueError, match="JSON nesting limit exceeded"):
        strict_json_loads(_MisleadingText("[" * 65 + "]" * 65))
    assert strict_json_loads(_MisleadingText("[" * 2 + "]" * 2)) == [[]]


def test_text_with_few_openers_is_not_scanned(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_json_parse, "_JSON_BRACKET_RE", None)  # any scan would raise
    assert json_nesting_depth_exceeded("[" * 32 + '"a\\n",' * 10_000) is False
    with pytest.raises(AttributeError):
        json_nesting_depth_exceeded("[" * 33)


@pytest.mark.parametrize("filler", ['"text",', '"' + "\\n" * 50 + '",'])
def test_scan_makes_no_call_per_string_or_escape(filler: str) -> None:
    """The implementation replaced on 2026-12-21 made one regex call per string and per escape."""
    calls = 0

    def count_calls(_frame: FrameType, event: str, _arg: object) -> None:
        nonlocal calls
        calls += event == "c_call"

    body = "[]" * 40 + filler * 1_000
    previous = sys.getprofile()
    sys.setprofile(count_calls)
    try:
        exceeded = json_nesting_depth_exceeded(body)
    finally:
        sys.setprofile(previous)
    assert exceeded is False
    assert 0 < calls < 100
