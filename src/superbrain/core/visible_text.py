"""Show text an agent wrote without letting it hide or reorder what the owner reads before signing."""

from __future__ import annotations

import unicodedata

_HIDING = frozenset({"Cc", "Cf", "Zl", "Zp", "Co", "Cs", "Cn"})
# Letters, marks and symbols that draw nothing: Default_Ignorable_Code_Point of Unicode outside the categories above,
# then the blank symbols (Braille, Egyptian, Khitan, musical). The review page's script uses the same list.
BLANK_RANGES = (
    *((0x34F, 0x34F), (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180D), (0x180F, 0x180F), (0x3164, 0x3164)),
    *((0xFE00, 0xFE0F), (0xFFA0, 0xFFA0), (0xE0100, 0xE01EF)),
    *((0x2800, 0x2800), (0x13441, 0x13442), (0x16FE4, 0x16FE4), (0x1D159, 0x1D159)),
)
_BLANK = frozenset(chr(code) for low, high in BLANK_RANGES for code in range(low, high + 1))


def visible_text(text: str, *, keep: str = "\n") -> str:
    """``text`` with every control, invisible, blank, direction and unassigned character as its JSON escape."""
    return "".join(char if char in keep or not _hides(char) else _escaped(char) for char in text)


def _hides(char: str) -> bool:
    return char in _BLANK or unicodedata.category(char) in _HIDING


def _escaped(char: str) -> str:
    units = char.encode("utf-16-be", "surrogatepass")
    return "".join(f"\\u{units[at]:02x}{units[at + 1]:02x}" for at in range(0, len(units), 2))


__all__ = ["BLANK_RANGES", "visible_text"]
