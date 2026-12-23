"""Secrets handed to a command by name (D6, F16): ``--password abc``, ``DB_PASSWORD=abc``, ``curl -u bob:abc``.

The value has no secret shape, so its option, variable or program names it. The whole shell word is redacted, quotes
included. When a word could be read two ways the longer reading wins, so text after an odd quote may go too.

Kept on purpose: an option followed by another option (it took no value), a reference to an environment variable or a
command substitution (no secret in the text), and ``--password-file`` or ``--password-stdin`` (the name does not end
in a secret word). Accepted limits: a value that itself looks like an option (``--password -abc``), and short options
of programs that are not in ``_PROGRAMS``.
"""

from __future__ import annotations

import re

from superbrain.application._privacy_rules import _KEY_VALUE_SECRET, _KV_WORDS, REDACTED

_KEY = r"(?:api|access|secret|private|auth|account|encryption|master|signing|shared)[_-]?key"
_NAME = (
    rf"(?i:(?!-|no-)(?:[\w-]*(?:password|passwd|passphrase|secret|token|{_KEY})|(?:[\w-]*[_-])?(?:pass|pwd)))"
)
_VARIABLE = (
    r"(?:[A-Z0-9_]*(?:PASSWORD|PASSWD|PASSPHRASE|SECRET|TOKEN|SSHPASS"
    rf"|{_KEY.replace('[_-]', '_').upper()})|[A-Z0-9_]*_(?:PASS|PWD))"
)
# Blanks between two words, over a line continued with ``\``, a backtick or ``^``.
_BLANK = r"(?:[ \t]|[\\`^]\r?\n)++"
_END = r"(?=[\s;|&<>()`\"',\]}]|$)"
_NOT_A_VALUE = (
    rf"(?![\"']?\[redacted\][\"']?{_END})"
    rf"(?![\"']?(?:--[A-Za-z][\w-]*|-[A-Za-z][A-Za-z-]*)(?:[=:]|{_END}))"
    r"(?!\"?\$\()"
    rf"(?!\"?(?:\$(?:[A-Z_][A-Z0-9_]*|\{{[A-Z_][A-Z0-9_]*\}}|\{{?(?i:env):\w+\}}?):?)+\"?{_END})"
)
_PLAIN = r"[^\s;|&<>()`\"'\\]"
_PIECE = rf"(?:{_PLAIN}|\\[\s\S]|`[\"'`$])"
_QUOTED = r"(?:\"(?:[^\"\\]|\\[\s\S])*+\"|'[^']*+')"
_WORD = (
    r"(?:\\\"(?:[^\"\\]|\\(?!\"))*+\\\""
    rf"|(?:{_QUOTED}|[\"'][^\r\n]*+|{_PIECE})(?:{_QUOTED}|{_PIECE}|[\"'](?![,:\]}}]){_PLAIN})*+)"
)
_OPTION_START = r"(?<![\w-])--?"
_OPTION = re.compile(
    rf"({_OPTION_START}{_NAME})"
    rf"(?:(\\*[\"']\s*+[,:]\s*+){_NOT_A_VALUE}(?:\\?{_QUOTED})|([\"']?(?:[=:]|{_BLANK})){_NOT_A_VALUE}{_WORD})"
)
_ASSIGNMENT = re.compile(
    rf"((?<![A-Za-z0-9_-]){_VARIABLE}=(?!=)|\$(?i:env):{_NAME}[ \t]*+=[ \t]*+){_NOT_A_VALUE}{_WORD}"
)
_OPTION_ONLY = re.compile(rf"--?{_NAME}")
_VALUE_ONLY = re.compile(rf"{_NOT_A_VALUE}[\s\S]")

_PASSWORD_P = rf"(-p(?:=|{_BLANK})?)"
# Programs that take a secret in a short option, with that option.
_PROGRAMS: tuple[tuple[str, str], ...] = (
    (
        "curl",
        rf"((?:-[a-tv-zA-TV-Z]*+[uU](?:{_BLANK})?|--(?:proxy-)?user(?:=|{_BLANK})))(?=[\"'][^\"':]*+:|[^\s\"':]++:)",
    ),
    ("sshpass|mongo(?:sh|dump|restore|export|import)?", _PASSWORD_P),
    (r"(?:docker|podman|nerdctl|buildah|skopeo|oras|helm)(?:\s+[^\s-]\S*){0,2}?\s+login", _PASSWORD_P),
    ("(?:mysql|mariadb)(?:dump|admin|import|show|-dump|-admin|-import|-show)?", r"(-p)(?=\S)"),
    ("redis-cli", rf"(-a(?:{_BLANK})?)"),
)
_PROGRAM_RULES = tuple(
    (re.compile(rf"(?<![\w.-])(?i:{program})(?i:\.exe)?(?=\s)"), re.compile(rf"(?<=\s){option}{_NOT_A_VALUE}{_WORD}"))
    for program, option in _PROGRAMS
)
_PROGRAM_STEMS = ("curl", "sshpass", "mongo", "login", "mysql", "mariadb", "redis-cli")
_LOGICAL_LINE = re.compile(r"(?:[^\r\n]|(?<=[\\`^])\r?\n)+")
_NEXT_COMMAND = re.compile(r"(\s(?:&&|\|\|?)\s)")


def is_secret_option(text: object) -> bool:
    """Whether ``text`` is one argument that names a secret, so the next argument in the list is its value."""
    return type(text) is str and text[:1] == "-" and _OPTION_ONLY.fullmatch(text) is not None


def is_option_value(text: str) -> bool:
    """Whether an argument after a secret option is its value: not another option, a reference or a sentinel."""
    return _VALUE_ONLY.match(text) is not None


class _Counted:
    """A replacement that keeps the name and separator, and counts the values it redacts.

    ``password=[redacted]`` is matched and counted again by the key and value rule that runs next, so it is not
    counted here.
    """

    def __init__(self) -> None:
        self.count = 0

    def __call__(self, match: re.Match[str]) -> str:
        kept = "".join(filter(None, match.groups())) + REDACTED
        if _KEY_VALUE_SECRET.search(kept) is None:
            self.count += 1
        return kept


def _program_line(line: str) -> tuple[str, int]:
    """Redact the short secret options of the programs run on one logical line."""
    parts = _NEXT_COMMAND.split(line)
    total = 0
    for index in range(0, len(parts), 2):
        for program, option in _PROGRAM_RULES:
            found = program.search(parts[index])
            if found is not None:
                tail, count = option.subn(rf"\1{REDACTED}", parts[index][found.end() :])
                parts[index] = parts[index][: found.end()] + tail
                total += count
    return ("".join(parts), total) if total else (line, 0)


def redact_command_secrets(text: str, lowered: str | None) -> tuple[str, int]:
    """``text`` without the secrets its commands name, and how many went.

    ``lowered`` is ``text.lower()``, or ``None`` when ``text`` holds a character that only matches a letter under
    ``re.IGNORECASE``: then no cheap check on the lowercase text is trusted.
    """
    counted = _Counted()
    total = 0
    if lowered is None or any(word in lowered for word in _KV_WORDS):
        text = _ASSIGNMENT.sub(counted, _OPTION.sub(counted, text))
    if lowered is None or any(stem in lowered for stem in _PROGRAM_STEMS):
        out: list[str] = []
        cursor = 0
        for match in _LOGICAL_LINE.finditer(text):
            line, count = _program_line(match.group())
            if count:
                out += (text[cursor : match.start()], line)
                cursor = match.end()
                total += count
        if out:
            text = "".join((*out, text[cursor:]))
    return text, total + counted.count
