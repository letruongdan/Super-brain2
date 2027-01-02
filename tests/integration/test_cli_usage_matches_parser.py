"""``brain --help`` and the argument parser name the same commands, checked in both directions.

A command line has to pass two parsers: the one of ``brain`` itself and the one of the module it starts. Only what both
take is recognised here, so a word that just one of them knows does not count.
"""

from __future__ import annotations

import ast
import inspect
import itertools
import re
import sys
import textwrap
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from superbrain.cli import main as cli
from superbrain.composition import (
    bootstrap_entry,
    client_entry,
    connect_entry,
    control_entry,
    cost_report_entry,
    dashboard_entry,
    doctor_entry,
    init_entry,
    lesson_entry,
    owner_entry,
    publish_entry,
    recover_entry,
    report_entry,
    review_cli_entry,
    review_web_entry,
    session_report_entry,
    shim_entry,
    skill_entry,
)

Form = tuple[str, ...]


def _parse_bootstrap(args: list[str]) -> object:
    """Both forms of ``brain bootstrap``, in the order in which its ``main`` tries them."""
    return bootstrap_entry._outdated_profile(args) or bootstrap_entry._parse_args(args)


_PARSERS: dict[str, Callable[[list[str]], object]] = {
    bootstrap_entry.__name__: _parse_bootstrap,
    client_entry.__name__: client_entry._parse_status_profile_arg,
    connect_entry.__name__: connect_entry.parse_args,
    control_entry.__name__: control_entry._parse,
    cost_report_entry.__name__: cost_report_entry.parse_cost_args,
    dashboard_entry.__name__: dashboard_entry.parse_args,
    doctor_entry.__name__: doctor_entry._parse_args,
    init_entry.__name__: init_entry._parse_args,
    lesson_entry.__name__: lesson_entry.parse_args,
    owner_entry.__name__: owner_entry._parse_owner_args,
    publish_entry.__name__: publish_entry.parse_args,
    recover_entry.__name__: recover_entry.parse_args,
    report_entry.__name__: report_entry.parse_args,
    review_cli_entry.__name__: review_cli_entry._parse_args,
    review_web_entry.__name__: review_web_entry._parse_args,
    session_report_entry.__name__: session_report_entry.parse_session_args,
    shim_entry.__name__: shim_entry._parse_shim_profile_arg,
    skill_entry.__name__: skill_entry.parse_args,
}
_PATH = str(Path(__file__).resolve())
_VALUES = {
    "<file>": _PATH, "<dir>": _PATH, "<path>": _PATH, "<url>": "https://example.invalid/skills", "<name>": "a-name",
    "<proposal_id>": "an-id", "<lesson_id>": "an-id", "<skill_id>": "an-id", "<id>": "an-id",
    "<digest>": "sha256:" + "0" * 64, "<state>": "active", "<os>": "windows", "<tool>": "git", "<topic>": "cli",
    "<0-10000>": "10000", "<date or time with zone>": "2027-01-01",
}
_TOKEN = re.compile(r"<[^>]*>|\.\.\.|[\[\]()]|(?<=\s)\|(?=\s)|[^\s\[\]()<>]+")
_WORD = re.compile(r"-{0,2}\w[\w-]*")
_NO_WORD = "no-such-word"
_NO_OPTION = "--no-such-option"


def _listed(capsys: pytest.CaptureFixture[str]) -> list[str]:
    """The command lines of ``brain --help``, without the word ``brain``."""
    assert cli.main(["--help"]) == 0
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("brain ")]
    assert lines
    return [line.removeprefix("brain ") for line in lines]


def _forms(line: str, *, least: bool = False) -> list[Form]:
    """Every command line that ``line`` stands for. ``least`` leaves out what is optional and repeats nothing."""
    tokens = _TOKEN.findall(line)

    def read() -> list[Form]:
        done: list[Form] = []
        current: list[Form] = [()]
        while tokens and tokens[0] not in (")", "]"):
            token = tokens.pop(0)
            if token == "|":
                done, current = done + current, [()]
                continue
            if token in ("(", "["):
                part = read()
                assert tokens.pop(0) == {"(": ")", "[": "]"}[token], line
            elif token.startswith("<"):
                part = [(_VALUES[token],)]
            else:
                part = [(word,) for word in token.split("|")]
            if tokens[:1] == ["..."]:
                tokens.pop(0)
                part += [] if least else [one + two for one in part for two in part]
            if token == "[":
                part = [()] if least else [(), *part]
            current = [before + after for before in current for after in part]
        return done + current

    forms = read()
    assert not tokens, line
    return forms


def _command(form: Form) -> Form:
    """The words in front of the first option or value: what names the command."""
    return tuple(itertools.takewhile(lambda word: not word.startswith("-") and word not in _VALUES.values(), form))


def _recognised(form: Form) -> bool:
    parsed = cli._parse_cli_args(list(form))
    return parsed is not None and _PARSERS[parsed[0]](list(parsed[1])) is not None


def _compared_words(parser: Callable[..., object]) -> set[str]:
    """The words and options that the code of ``parser`` compares an argument with."""
    words: set[str] = set()
    names = vars(sys.modules[parser.__module__])
    for compare in ast.walk(ast.parse(textwrap.dedent(inspect.getsource(parser)))):
        if not isinstance(compare, ast.Compare):
            continue
        for node in ast.walk(compare):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):  # not the 2 of len(args) == 2
                words.add(node.value)
            elif isinstance(node, ast.Name):
                named = names.get(node.id)
                words.update(map(str, named) if isinstance(named, tuple | frozenset | dict) else ())
    return {word for word in words if _WORD.fullmatch(word)}


def _not_recognised(lines: Sequence[str]) -> list[str]:
    """The listed command lines that have a form which the parser refuses."""
    return [line for line in lines if not all(map(_recognised, _forms(line)))]


def _not_listed(lines: Sequence[str]) -> set[str]:
    """What the parser recognises and ``lines`` do not name.

    The words to try come from the code of the parsers, not from ``lines``. A word counts as listed only as the command
    it is part of; a word or option no form could be built with must at least stand somewhere in ``lines``.
    """
    forms = [form for line in lines for form in _forms(line)]
    parsers = [parser for name, parser in vars(cli).items() if name.startswith("_parse_")]
    # Where ``brain`` passes on an option it does not know, the next parser alone decides what is recognised.
    passed_on = {parsed[0] for form in forms if (parsed := cli._parse_cli_args([*form, _NO_OPTION])) is not None}
    words = set[str]().union(*map(_compared_words, [*parsers, *(_PARSERS[module] for module in passed_on)]))

    commands = {_command(form) for form in forms}
    rests = {form[len(_command(form)):] for line in lines for form in _forms(line, least=True)}
    names = sorted(word for word in words if not word.startswith("-"))
    found: set[Form] = set()
    for rest in rests:
        found |= {(name,) for name in names if _recognised((name, *rest))}
        for group in names:
            if not _recognised((group, _NO_WORD, *rest)):  # else the second word is a value, such as an ID
                found |= {(group, name) for name in names if _recognised((group, name, *rest))}
    assert found, "no command was recognised, so nothing was compared"
    mentioned = set(_WORD.findall(re.sub(r"<[^>]*>", " ", "\n".join(lines))))
    return {" ".join(command) for command in found - commands} | (words - mentioned)


def test_every_listed_command_line_is_recognised(capsys: pytest.CaptureFixture[str]) -> None:
    assert _not_recognised(_listed(capsys)) == []


def test_every_recognised_command_is_listed(capsys: pytest.CaptureFixture[str]) -> None:
    assert _not_listed(_listed(capsys)) == set()


def test_a_listed_line_that_the_parser_refuses_is_found(capsys: pytest.CaptureFixture[str]) -> None:
    wrong = [
        "forget --profile <file>",  # refused by brain itself
        "review list|challenge <proposal_id> --profile <file>",  # only the module behind brain knows challenge
        "skill list|rename --profile <file>",  # refused only by the module that brain starts
        "serve --config <file> [--json]",
    ]
    assert _not_recognised([*_listed(capsys), *wrong]) == wrong


def test_each_line_that_help_leaves_out_is_found(capsys: pytest.CaptureFixture[str]) -> None:
    lines = _listed(capsys)
    unnoticed = [line for line in lines if not _not_listed([other for other in lines if other != line])]
    assert unnoticed == []


def test_a_command_or_option_with_a_digit_that_help_leaves_out_is_found(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    parse = cli._parse_cli_args

    def parse_more(args: list[str]) -> tuple[str, list[str]] | None:
        if args[:1] == ["mcp2"] or args[:1] == ["2fa"]:
            return parse(["mcp", *args[1:]])
        if args[:1] == ["serve"] and args[-1] == "--http2":
            return parse(args[:-1])
        return parse(args)

    monkeypatch.setattr(cli, "_parse_known_args", parse, raising=False)  # its words are still to be read
    monkeypatch.setattr(cli, "_parse_cli_args", parse_more)
    lines = _listed(capsys)
    assert _not_listed(lines) == {"mcp2", "2fa", "--http2"}
    added = ["mcp2 --profile <file>", "2fa --profile <file>", "serve --config <file> --http2"]
    assert _not_listed([*lines, *added]) == set()
