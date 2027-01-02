"""Which stored files a bounded ``brain doctor`` scan starts with."""

from __future__ import annotations

import random
from collections.abc import Sequence
from typing import TypeVar

_T = TypeVar("_T")


def from_a_new_place(items: Sequence[_T]) -> list[_T]:
    """All items, from a random one on: a scan that stops early then reads other files than the last one did."""
    start = random.randrange(len(items)) if items else 0
    return [*items[start:], *items[:start]]


__all__ = ["from_a_new_place"]
