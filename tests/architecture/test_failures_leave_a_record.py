"""Every handler that catches everything must leave a record, so a failure nobody foresaw still names its place."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "superbrain"
BROAD = frozenset({"Exception", "BaseException"})
RECORDERS = frozenset({
    "log_failure", "_write_static_log", "make_checked_error", "make_error_envelope",
    "debug", "info", "warning", "error", "critical",
})
LOG_METHODS = frozenset({"debug", "info", "warning", "error", "critical", "exception", "log"})
FORWARDERS = frozenset({"safe_set_exception"})
# (file, line text of the handler or call) -> why it may stay silent.
ALLOWED = {
    ("composition/_stderr_incidents.py",
     "except Exception:  # noqa: BLE001 - a bad format string must not lose the record it belongs to"):
        "part of writing a record",
    ("composition/_incident_log.py",
     "except Exception:  # noqa: BLE001 - logging must never fail its caller; the gap is reported as a lost record"):
        "part of writing a record; counted",
    ("composition/_incident_log.py",
     "except Exception:  # noqa: BLE001 - reported as lost records once the disk accepts a line again"):
        "part of writing a record; counted",
    ("adapters/harness/_isolated_home_pin.py", "with contextlib.suppress(BaseException):"):
        "cleanup while the original exception is re-raised",
    ("adapters/os/_o9_win32_job.py", "with contextlib.suppress(Exception):"):
        "last attempt to load kernel32 only to close handles",
}


def _name(node: ast.expr | None) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def _is_broad(node: ast.expr | None) -> bool:
    if node is None:
        return True
    return any(_name(item) in BROAD for item in (node.elts if isinstance(node, ast.Tuple) else [node]))


def _calls(body: list[ast.stmt]) -> set[str]:
    return {_name(n.func) for stmt in body for n in ast.walk(stmt) if isinstance(n, ast.Call)}


def silent_sites(source: str) -> list[tuple[int, str]]:
    """``(line, text)`` of each catch-all that neither ends by raising, nor records, nor forwards the exception."""
    lines = source.splitlines()
    found: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ExceptHandler) and _is_broad(node.type):
            if isinstance(node.body[-1], ast.Raise) or _calls(node.body) & (RECORDERS | FORWARDERS):
                continue
            found.append(node.lineno)
        elif isinstance(node, ast.Call) and _name(node.func) == "suppress" and any(map(_is_broad, node.args)):
            found.append(node.lineno)
    return [(line, lines[line - 1].strip()) for line in sorted(found)]


def leaking_log_calls(source: str) -> list[int]:
    """Lines whose log call could carry exception text: a non-constant message, a caught name, ``exc_info``."""
    found: set[int] = set()
    tree = ast.parse(source)
    caught = {n.name for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler) and n.name}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if _name(node.func.value) != "_LOGGER" or node.func.attr not in LOG_METHODS:
            continue
        args = node.args[1:] if node.func.attr == "log" else node.args
        constant = bool(args) and isinstance(args[0], ast.Constant) and isinstance(args[0].value, str)
        bare = any(_name(a) in caught for a in args[1:])
        text = any(isinstance(a, ast.JoinedStr) or (isinstance(a, ast.Call) and _name(a.func) in {"str", "repr"})
                   for a in args[1:])
        if not constant or bare or text or any(k.arg in {"exc_info", "stack_info"} for k in node.keywords):
            found.add(node.lineno)
        if node.func.attr == "exception":
            found.add(node.lineno)
    return sorted(found)


def _sources() -> list[tuple[str, str]]:
    return [(p.relative_to(SRC).as_posix(), p.read_text(encoding="utf-8")) for p in sorted(SRC.rglob("*.py"))]


def test_no_catch_all_is_silent() -> None:
    silent = [(name, text, line) for name, source in _sources() for line, text in silent_sites(source)]
    assert [(name, line, text) for name, text, line in silent if (name, text) not in ALLOWED] == []
    assert {(name, text) for name, text, _ in silent} == set(ALLOWED), "an exemption no longer matches any code"


def test_log_calls_cannot_carry_exception_text() -> None:
    assert [(name, leaking_log_calls(source)) for name, source in _sources() if leaking_log_calls(source)] == []


@pytest.mark.parametrize("body, silent", [
    ("try:\n    f()\nexcept Exception:\n    x = 1\n", True),
    ("try:\n    f()\nexcept:\n    pass\n", True),
    ("try:\n    f()\nexcept (OSError, BaseException):\n    pass\n", True),
    ("with contextlib.suppress(Exception):\n    f()\n", True),
    ("try:\n    f()\nexcept Exception:\n    log_failure('x')\n", False),
    ("try:\n    f()\nexcept Exception:\n    raise ValueError from None\n", False),
    ("try:\n    f()\nexcept OSError:\n    pass\n", False),
])
def test_the_silent_scanner_sees_each_spelling(body: str, silent: bool) -> None:
    assert bool(silent_sites(body)) is silent


@pytest.mark.parametrize("call, leaks", [
    ("_LOGGER.error('x (code=%s)', err.code.value)", False),
    ("_LOGGER.error('x %s', err)", True),
    ("_LOGGER.error('x %s', str(err))", True),
    ("_LOGGER.error(f'x {err}')", True),
    ("_LOGGER.error('x', exc_info=True)", True),
    ("_LOGGER.exception('x')", True),
    ("_m._LOGGER.log(level, 'x %s', err)", True),
])
def test_the_leak_scanner_sees_each_spelling(call: str, leaks: bool) -> None:
    assert bool(leaking_log_calls(f"try:\n    f()\nexcept ValueError as err:\n    {call}\n")) is leaks
