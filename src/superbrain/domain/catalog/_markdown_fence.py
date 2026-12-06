"""CommonMark 0.31.2 fenced code block stripper for inert Markdown license scanning."""

from __future__ import annotations

from markdown_it import MarkdownIt

_MD = MarkdownIt("commonmark").disable("inline")


def strip_markdown_fenced_blocks(text: str) -> str:
    """Strip CommonMark fenced code blocks using block-only CommonMark parsing (O(N) linear)."""
    if not text:
        return ""
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = norm.split("\n")
    fenced: set[int] = set()
    for tok in _MD.parse(norm):
        if tok.type != "fence" or tok.map is None:
            continue
        # Fail closed when a candidate fence info string repeats the opening fence character (e.g. ~~~foo~~~).
        if tok.markup and tok.markup[0] in tok.info:
            continue
        start, end = tok.map
        fenced.update(range(max(0, start), min(len(lines), end)))
    return "\n".join(line for i, line in enumerate(lines) if i not in fenced)
