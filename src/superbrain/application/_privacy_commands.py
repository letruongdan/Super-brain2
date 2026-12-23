"""Secrets handed to a command by name (D6, F16): ``--password abc``, ``-ApiKey abc``, ``DB_PASSWORD=abc``.

The value has no secret shape, so only the option or variable name shows that it is one. This runs on the output of
every other privacy rule and only replaces more of it, so it cannot undo or hide what those rules found.

It reads text, not shell syntax. A value is a quoted string, or everything up to the next blank or closing quote. A
value is never judged: a reference such as ``$DB_PASSWORD`` goes too. What this does not cover is listed in spec 14.2.
"""

from __future__ import annotations

import re

from superbrain.application._privacy_rules import _KV_WORDS, REDACTED

_KEY_KINDS = ("api", "access", "secret", "private", "auth", "account", "encryption", "master", "signing", "shared")
# One forward read of the name, then a look at how it ends. ``pass`` and ``pwd`` count as a whole word only.
_NAME = (
    r"(?i:[a-z][\w-]*+(?:(?<=password)|(?<=passwd)|(?<=passphrase)|(?<=secret)|(?<=token)"
    r"|(?<=pass)(?<![a-z0-9]pass)|(?<=pwd)(?<![a-z0-9]pwd)"
    rf"|(?<=key)(?:{'|'.join(f'(?<={kind}key)|(?<={kind}[_-]key)' for kind in _KEY_KINDS)})))"
)
# The dash comes first, so the search skips to dashes. An option name never starts inside a longer word.
_OPTION_NAME = rf"-(?<![\w-]-)-?{_NAME}"
_VARIABLE = (
    r"(?:PASSWORD|PASSWD|PASSPHRASE|SECRET|TOKEN|SSHPASS|_PASS|_PWD"
    rf"|(?:{'|'.join(_KEY_KINDS).upper()})_?KEY)="
)

_ESCAPED = r"\\(?:\r\n|[\s\S])"
_QUOTED = rf"(?:\"(?:[^\"\\]|{_ESCAPED})*+\"|'[^']*+')"
_CLOSING = r"[\"'](?=[\s,:;)\]}]|\Z)"  # ends the text around the command, not a part of the value
_VALUE = (
    r"(?:\\\"(?:[^\"\\]|\\(?!\"))*+\\\""  # a quoted value inside an escaped string: \"a b\"
    rf"|{_QUOTED}|(?!{_CLOSING})[\"'][^\r\n]*+)?+(?:(?!{_CLOSING})(?:{_QUOTED}|{_ESCAPED}|\S))*+"
)
# An earlier result is neither replaced nor counted again. What follows it stays: the older rule may have taken the
# closing quote, and then the rest is other content.
# The store scan cuts text into chunks, so a chunk may end inside the marker.
_DONE = r"(?!\[redacted\]|\[r?e?d?a?c?t?e?d?\Z)"
_START = rf"(?=\S)(?:(?={_QUOTED})|(?!{_CLOSING})){_DONE}"
_BLANK = r"(?:[ \t]|[\\`^]\r?\n)"  # over a line continued with ``\``, a backtick or ``^``

_OPTION = re.compile(
    rf"({_OPTION_NAME}(?:[\"'](?=[\s=:]))?"
    rf"(?:{_BLANK}*+[=:][ \t]*+|{_BLANK}++(?![=:]|[\"']?-))){_START}{_VALUE}"
)
_VARIABLES = re.compile(rf"({_VARIABLE}){_START}{_VALUE}")
_POWERSHELL = re.compile(rf"(\$(?i:env):{_NAME}[ \t]*+=[ \t]*+){_START}{_VALUE}")
_RULES = (("-", _OPTION), ("=", _VARIABLES), ("$", _POWERSHELL))

_OPTION_ONLY = re.compile(rf"--?{_NAME}")
_BOUND_ARGUMENT = re.compile(rf"(--?{_NAME}[=:]|[A-Z0-9_]*?{_VARIABLE})([\s\S]+)")


def redact_named_secrets(text: str) -> tuple[str, int]:
    """``text`` without the secrets its commands name, and how many went."""
    folded = text.casefold()  # not lower(): the rules ignore case, and there a long s counts as an s
    if not any(word in folded for word in _KV_WORDS):
        return text, 0
    total = 0
    for sign, rule in _RULES:
        if sign in text:
            text, count = rule.subn(rf"\1{REDACTED}", text)
            total += count
    return text, total


def redact_argument(argument: str, after_secret_option: bool) -> tuple[str, int]:
    """One item of an argument list, already filtered, without its secret.

    The list shows where the argument ends, so blanks and quotes in it belong to the value.
    """
    if after_secret_option and argument and argument[0] != "-":
        return REDACTED, int(argument != REDACTED)
    match = _BOUND_ARGUMENT.fullmatch(argument)
    if match is None or match.group(2) == REDACTED:
        return argument, 0
    return match.group(1) + REDACTED, 1


def is_secret_option(item: object) -> bool:
    """Whether ``item`` is one argument that names a secret, so the next item of the list is its value."""
    return type(item) is str and item[:1] == "-" and _OPTION_ONLY.fullmatch(item) is not None
