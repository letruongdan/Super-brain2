"""The raw-text nesting check: brackets inside string literals do not count, and its cost stays linear in the input."""

from __future__ import annotations

import random
import time

import pytest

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
