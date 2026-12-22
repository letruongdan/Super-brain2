"""Tell ordinary code and paths from random secrets inside one entropy-flagged token (skill text only).

``FilterPolicy.allow_code_tokens`` turns this on. It only lifts the entropy rule: known secret shapes, ``key=value``
secrets, private blocks and blocked paths are redacted before this is asked. Accepted limit: short random strings and
passwords made of plain words pass unless a name gives them away (``password=``); the measured rates are in
``docs/superpowers/specs/2026-12-22-skill-privacy-code-tokens-proposal.md``.
"""

from __future__ import annotations

import re

_RUN = re.compile(r"[A-Za-z0-9]+")
_WORD = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|[0-9]+")
_VOWELS = frozenset("aeiouyAEIOUY")
_MAX_NUMBER = 8
_MAX_NUMBER_IN_NAME = 4
_MAX_WORD = 15
_VOWEL_WORD_MIN = 4
_WORDS_WITHOUT_VOWEL = frozenset({"ctrl", "grpc", "html", "http", "https", "httpx", "tmpl", "xhtml", "xmlns"})
_MIN_MEAN_WORD = 3.5
_SOLID_RUN_MIN = 4


def _is_name(run: str) -> bool:
    """A run made of words and at most one short number (``readBytes``, ``sha256``), or a short number."""
    if run.isdigit():
        return len(run) <= _MAX_NUMBER
    parts = _WORD.findall(run)
    numbers = [part for part in parts if part.isdigit()]
    words = [part for part in parts if not part.isdigit()]
    if len(numbers) > 1 or any(len(number) > _MAX_NUMBER_IN_NAME for number in numbers):
        return False
    if len(words) > 1 and sum(map(len, words)) < _MIN_MEAN_WORD * len(words):
        return False
    return all(
        len(word) <= _MAX_WORD
        and (len(word) < _VOWEL_WORD_MIN or not _VOWELS.isdisjoint(word) or word.lower() in _WORDS_WITHOUT_VOWEL)
        for word in words
    )


def is_code_token(token: str) -> bool:
    """Whether every letter or digit run of ``token`` is a name and at least half of them sit in solid names."""
    solid = total = 0
    for match in _RUN.finditer(token):
        run = match.group()
        if not _is_name(run):
            return False
        total += len(run)
        if len(run) >= _SOLID_RUN_MIN and not run.isdigit():
            solid += len(run)
    return solid > 0 and 2 * solid >= total
