"""Show text an agent wrote without letting it hide or reorder what the owner reads before signing."""

from __future__ import annotations

import unicodedata

_HIDING = frozenset({"Cc", "Cf", "Zl", "Zp", "Co", "Cs", "Cn"})


def visible_text(text: str, *, keep: str = "\n") -> str:
    """``text`` with every control, invisible, direction and unassigned character as its JSON escape."""
    return "".join(
        char if char in keep or unicodedata.category(char) not in _HIDING else _escaped(char) for char in text
    )


def _escaped(char: str) -> str:
    units = char.encode("utf-16-be", "surrogatepass")
    return "".join(f"\\u{units[at]:02x}{units[at + 1]:02x}" for at in range(0, len(units), 2))


__all__ = ["visible_text"]
