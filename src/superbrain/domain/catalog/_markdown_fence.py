"""CommonMark 0.31.2 fenced code block stripper with YAML frontmatter isolation and bounded nesting."""

from __future__ import annotations

import re
from dataclasses import dataclass

from markdown_it import MarkdownIt
from markdown_it.parser_block import ParserBlock
from markdown_it.rules_block.state_block import StateBlock

_MAX_NESTING = 64
_EMPTY_FM_RE = re.compile(r"^---[ \t]*\n---[ \t]*(?:\n|$)")
_YAML_FM_RE = re.compile(r"^---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", re.DOTALL)


class _BoundedBlockParser(ParserBlock):
    """CommonMark block parser that records when ``maxNesting`` truncates nested containers."""

    def tokenize(self, state: StateBlock, startLine: int, endLine: int) -> None:
        if state.level >= state.md.options.maxNesting and isinstance(state.env, dict):
            state.env["max_nesting_exceeded"] = True
        super().tokenize(state, startLine, endLine)


def _build_md() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"maxNesting": _MAX_NESTING}).disable("inline")
    md.block = _BoundedBlockParser()
    return md


_MD = _build_md()


@dataclass(frozen=True)
class MarkdownFenceScan:
    """Result of isolating YAML frontmatter and scanning Markdown body fences."""

    frontmatter: str | None
    stripped_body: str
    ambiguous_tilde_text: str
    depth_exceeded: bool


def normalize_markdown_newlines(text: str) -> str:
    """Normalize CR/CRLF newlines to LF without mutating non-line-ending bytes."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def split_yaml_frontmatter(text: str) -> tuple[str | None, str]:
    """Split optional leading YAML ``--- ... ---`` frontmatter from Markdown body."""
    if not text:
        return None, ""
    norm = normalize_markdown_newlines(text)
    probe = norm[1:] if norm.startswith("\ufeff") else norm
    if (empty_match := _EMPTY_FM_RE.match(probe)) is not None:
        return "", probe[empty_match.end() :]
    if (fm_match := _YAML_FM_RE.match(probe)) is not None:
        return fm_match.group(1), probe[fm_match.end() :]
    return None, norm


def scan_markdown_fences(text: str, *, strip_frontmatter: bool = True) -> MarkdownFenceScan:
    """Strip CommonMark fenced code blocks from body while isolating YAML frontmatter."""
    if not text:
        return MarkdownFenceScan(None, "", "", False)
    norm = normalize_markdown_newlines(text)
    frontmatter, body = split_yaml_frontmatter(norm) if strip_frontmatter else (None, norm)
    if not body:
        return MarkdownFenceScan(frontmatter, "", "", False)
    lines = body.split("\n")
    env: dict[str, object] = {}
    tokens = _MD.parse(body, env)
    fenced: set[int] = set()
    ambiguous: set[int] = set()
    for tok in tokens:
        if tok.type != "fence" or tok.map is None:
            continue
        span = range(max(0, tok.map[0]), min(len(lines), tok.map[1]))
        fenced.update(span)
        if tok.markup and tok.markup[0] in tok.info:
            ambiguous.update(span)
    stripped_body = "\n".join(line for i, line in enumerate(lines) if i not in fenced)
    ambiguous_tilde_text = "\n".join(lines[i] for i in sorted(ambiguous)) if ambiguous else ""
    return MarkdownFenceScan(
        frontmatter=frontmatter,
        stripped_body=stripped_body,
        ambiguous_tilde_text=ambiguous_tilde_text,
        depth_exceeded=bool(env.get("max_nesting_exceeded")),
    )


def strip_markdown_fenced_blocks(text: str) -> str:
    """Strip CommonMark fenced code blocks from body text using block-only parsing."""
    return scan_markdown_fences(text, strip_frontmatter=True).stripped_body
