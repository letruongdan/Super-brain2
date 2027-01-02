"""Every ``brain`` command a runbook shows is one that ``brain`` takes."""

from __future__ import annotations

import importlib
import re
import shlex
from pathlib import Path

import pytest

from superbrain.cli.main import _USAGE, _parse_cli_args

RUNBOOKS = Path(__file__).resolve().parents[2] / "docs" / "runbooks"
_ID = "11111111-2222-4333-8444-555555555555"
_KNOWN = {"<tên-repo>": "app", "<digest>": "sha256:" + "a" * 64, "<0..10000>": "500",
          "https://github.com/<bạn>/<kho>": "https://github.com/me/app"}
_ID_RE = re.compile(r"<(?:\w+_)?id>")
_CHOICE_RE = re.compile(r"(--\w+)\|(--\w+)")


def _shown() -> list[tuple[str, str]]:
    """The commands in code blocks, and those in the text that carry an option."""
    found: list[tuple[str, str]] = []
    for book in sorted(RUNBOOKS.glob("*.md")):
        for number, line in enumerate(book.read_text("utf-8").splitlines(), 1):
            inline = [text for text in re.findall(r"`(brain [^`]*)`", line) if " --" in text and "…" not in text]
            for command in [line.strip()] if line.strip().startswith("brain ") else inline:
                choice = _CHOICE_RE.search(command)
                for option in choice.groups() if choice else ("",):
                    found.append((f"{book.name}:{number}", _CHOICE_RE.sub(option, command)))
    return found


def _words(command: str, base: Path) -> list[str]:
    for shown, used in _KNOWN.items():
        command = command.replace(shown, used)
    command = _ID_RE.sub(_ID, command)
    command = re.sub(r"[A-Z]:\\[^ ]*|<[^>]*>", lambda _match: shlex.quote(str(base / "absent")), command)
    return shlex.split(command)[1:]


def _refused(command: str, base: Path, capsys: pytest.CaptureFixture[str]) -> bool:
    """Whether ``brain`` refuses how ``command`` is written. Its files do not exist, so it can do nothing."""
    parsed = _parse_cli_args(_words(command, base))
    if parsed is None:
        return True
    module, args = parsed
    capsys.readouterr()
    status = importlib.import_module(module).main(args)
    said = capsys.readouterr()
    assert status != 0, command
    return "invalid_input" in said.out + said.err


def test_brain_takes_every_command_a_runbook_shows(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    commands = _shown()
    assert len(commands) > 40
    refused = [f"{where}: {command}" for where, command in commands if _refused(command, tmp_path, capsys)]
    assert refused == []
    assert _refused("brain lesson list --config <daemon.json>", tmp_path, capsys)  # the mistake this looks for


def _exists(name: str) -> bool:
    """``name`` is a command in full, or the group that several commands start with."""
    words = name.split()
    shown = [[part.strip("[]").split("|") for part in line.split()] for line in _USAGE.splitlines()]
    return any(len(parts) >= len(words) and all(w in part for w, part in zip(words, parts, strict=False))
               for parts in shown)


def test_every_command_a_runbook_names_exists() -> None:
    assert _exists("skill publish") and not _exists("skill publsih")
    for book in RUNBOOKS.glob("*.md"):
        for name in re.findall(r"`brain ([a-z][a-z -]*?)(?= --|`| <| …)", book.read_text("utf-8")):
            assert _exists(name), (book.name, name)
