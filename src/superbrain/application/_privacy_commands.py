"""Secrets handed to a command by name (D6, F16): ``--password abc``, ``--token=abc``, ``DB_PASSWORD=abc``.

The value has no secret shape, so the option or variable name decides and the whole shell word goes, quotes included.
A word that can be read two ways loses the longer reading.

Kept only when it is the whole value: a reference (``$DB_PASSWORD``, ``$env:X``, ``$(...)``), an existing sentinel, or
after a blank another option (``--password --verbose``). Out of scope, stated in spec 14.2: short options
(``curl -u bob:abc``), lowercase variables with a prefix, and an option-like value after a blank (``--password -abc``).
"""

from __future__ import annotations

import re

from superbrain.application._privacy_rules import _KEY_VALUE_SECRET, _KV_WORDS, REDACTED

_KEY = r"(?:api|access|secret|private|auth|account|encryption|master|signing|shared)[_-]?key"
# A name that starts like this is a switch or a measurement, not a credential.
_BENIGN = r"(?!-|no-|max[_-]|min[_-]|cancellation)"
_NAME = (
    rf"(?i:{_BENIGN}(?:[\w-]*(?:password|passwd|passphrase|secret|token|{_KEY})|(?:[\w-]*[_-])?(?:pass|pwd)))"
)
_VARIABLE = (
    r"(?!MAX_|MIN_)(?:[A-Z0-9_]*(?:PASSWORD|PASSWD|PASSPHRASE|SECRET|TOKEN|SSHPASS"
    rf"|{_KEY.replace('[_-]', '_').upper()})|[A-Z0-9_]*_(?:PASS|PWD))"
)
_OPTION_NAME = rf"(?<![\w-])--?{_NAME}"
# ``NAME==x`` compares. PowerShell allows blanks around the ``=`` of ``$env:NAME = x``; a POSIX shell does not.
_ASSIGNED = rf"(?:(?<![A-Za-z0-9_-]){_VARIABLE}=(?!=)|\$(?i:env):{_NAME}[ \t]*+=[ \t]*+)"

# Any escaped character, a CRLF counting as one. A backtick escapes only what cannot close a Markdown code span.
_ESCAPED = r"\\(?:\r\n|[\s\S])|`(?:\r?\n|[\"'`$])"
_QUOTED = r"(?:\"(?:[^\"\\`]|[\\`][\s\S])*+\"|'[^']*+')"
_PLAIN = r"[^\s;|&<>()`\"'\\]"
_PIECE = rf"(?:\$\([^()\r\n]*+\)|{_PLAIN}|{_ESCAPED})"
_WORD = (
    r"(?:\\\"(?:[^\"\\]|\\(?!\"))*+\\\""  # a quoted word inside an escaped string: \"a b\"
    rf"|(?:{_QUOTED}|[\"'][^\r\n]*+|{_PIECE})(?:{_QUOTED}|{_PIECE}|[\"'](?![,:\]}}]){_PLAIN})*+)"
)
# Blanks between two words, over a line continued with ``\``, a backtick or ``^``.
_BLANK = r"(?:[ \t]|[\\`^]\r?\n)++"

# The quote opens right before the name, so the value runs to its end: "--token=a b", "DB_PASSWORD=a b".
_WHOLE = re.compile(rf"([\"'])((?:{_OPTION_NAME}[ \t]*+[=:][ \t]*+|{_ASSIGNED}))((?:\\[^\r\n]|(?!\1)[^\\\r\n])++)")
_OPTION = re.compile(rf"({_OPTION_NAME}[\"']?)({_BLANK}(?![=:]))({_WORD})")
# Not right after an opening quote: ``_WHOLE`` decides there, and a word would run past the closing quote.
_BOUND = re.compile(rf"((?<![\"']){_OPTION_NAME}|{_OPTION_NAME}[\"'])([ \t]*+[=:][ \t]*+)({_WORD})")
_LISTED = re.compile(rf"({_OPTION_NAME}\\?[\"'])(\s*+[,:]\s*+)(\\?{_QUOTED})")
_VARIABLES = re.compile(rf"((?<![\"']){_ASSIGNED})()({_WORD})")
_ARGUMENT = re.compile(rf"((?:--?{_NAME}[=:]|{_ASSIGNED}))([\s\S]+)")
_OPTION_ONLY = re.compile(rf"--?{_NAME}")

_REFERENCE = r"(?:\$(?:[A-Z_][A-Z0-9_]*|\{[A-Z_][A-Z0-9_]*\}|\{?(?i:env):\w+\}?|\([^()\r\n]*+\)))"
_KEPT = re.compile(rf"(?:([\"']?)\[redacted\]\1|{_REFERENCE}|\"{_REFERENCE}\")[,.:\]}}]*+")
_OTHER_OPTION = re.compile(r"([\"']?)(?:--[A-Za-z][\w-]*(?:[=:][\s\S]*)?|-[A-Za-z][A-Za-z-]*)\1[,.:\]}]*+")

_MAY_LACK_A_VALUE = (_OPTION, _LISTED)


def _apply(rule: re.Pattern[str], text: str) -> tuple[str, int]:
    """Replace each value of ``rule`` that is not safe as a whole, and count what went.

    The scan resumes right after the separator of a value it keeps, because that value may itself name a secret
    (``--token --password=abc``). ``password=[redacted]`` is matched and counted by the key and value rule that runs
    next, and a value that already holds a sentinel was counted by the rule that wrote it: neither is counted here.
    """
    out: list[str] = []
    cursor = position = count = 0
    while (match := rule.search(text, position)) is not None:
        name, separator, value = match.groups()
        if _KEPT.fullmatch(value) is not None or rule in _MAY_LACK_A_VALUE and _OTHER_OPTION.fullmatch(value):
            position = match.start(3)
            continue
        out += (text[cursor : match.start(3)], REDACTED)
        cursor = position = match.end()
        counted_later = rule is not _OPTION and _KEY_VALUE_SECRET.search(name + separator + REDACTED) is not None
        if REDACTED not in value and not counted_later:
            count += 1
    return "".join((*out, text[cursor:])) if out else text, count


def redact_command_secrets(text: str, lowered: str | None) -> tuple[str, int]:
    """``text`` without the secrets its commands name, and how many went.

    ``lowered`` is ``text.lower()``, or ``None`` when ``text`` holds a character that only matches a letter under
    ``re.IGNORECASE``: then the cheap check on the lowercase text is not trusted.
    """
    if lowered is not None and not any(word in lowered for word in _KV_WORDS):
        return text, 0
    total = 0
    for sign, rule in ((None, _WHOLE), ("-", _LISTED), ("-", _OPTION), ("-", _BOUND), ("=", _VARIABLES)):
        if sign is None or sign in text:
            text, count = _apply(rule, text)
            total += count
    return text, total


def redact_argument(argument: str, after_secret_option: bool) -> str | None:
    """One item of an argument list without its secret, or ``None`` when it holds none.

    The list already shows where the argument ends, so blanks and shell operators in it belong to the value.
    """
    if after_secret_option:
        kept = _KEPT.fullmatch(argument) or _OTHER_OPTION.fullmatch(argument)
        return REDACTED if argument and kept is None else None
    match = _ARGUMENT.fullmatch(argument)
    if match is None or _KEPT.fullmatch(match.group(2)) is not None:
        return None
    return match.group(1) + REDACTED


def is_secret_option(item: object) -> bool:
    """Whether ``item`` is one argument that names a secret, so the next item of the list is its value."""
    return type(item) is str and item[:1] == "-" and _OPTION_ONLY.fullmatch(item) is not None
