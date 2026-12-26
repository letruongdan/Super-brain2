"""Every handler that catches everything must leave a record, so a failure nobody foresaw still names its place."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "superbrain"
BROAD = frozenset({"Exception", "BaseException"})
RECORDERS = frozenset({"log_failure", "_write_static_log"})
REPLY_BUILDERS = frozenset({"make_checked_error", "make_error_envelope"})  # they record unless told not to
LOG_METHODS = frozenset({"debug", "info", "warning", "error", "critical", "exception", "log"})
LEAVES = (ast.Return, ast.Break, ast.Continue)
INPUT_NAMES = ("path", "dir", "payload", "token", "text", "message", "args", "cwd", "prompt")
FORWARDERS = frozenset({"safe_set_exception"})
# (file, line text of the handler or call) -> why it may stay silent.
ALLOWED = {
    ("composition/_stderr_incidents.py",
     "except Exception:  # noqa: BLE001 - a bad format string must not lose the record it belongs to"):
        "part of writing a record",
    ("composition/_incident_log.py",
     "except Exception:  # noqa: BLE001 - logging must never fail its caller; the gap is reported as a lost record"):
        "part of writing a record; counted",
    ("composition/_stderr_incidents.py",
     "except Exception:  # noqa: BLE001 - logging must never fail its caller; the gap is reported as a lost record"):
        "part of writing a record; counted",
    ("composition/_line_drain.py",
     "except Exception:  # noqa: BLE001 - reported as lost records once a write succeeds again"):
        "part of writing a record; counted",
    ("adapters/harness/_isolated_home_pin.py", "with contextlib.suppress(BaseException):"):
        "cleanup while the original exception is re-raised",
    ("adapters/os/_o9_win32_job.py", "with contextlib.suppress(Exception):"):
        "last attempt to load kernel32 only to close handles",
    ("composition/_bootstrap_wiring.py", "with contextlib.suppress(Exception):"):
        "only the log call itself can fail here; a failed comparison is logged inside",
}


def _name(node: ast.expr | None) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def _is_broad(node: ast.expr | None) -> bool:
    if node is None:
        return True
    return any(_name(item) in BROAD for item in (node.elts if isinstance(node, ast.Tuple) else [node]))


def _records(node: ast.AST) -> bool:
    """Whether evaluating ``node`` records the failure or hands the exception to someone who must look at it."""
    for call in ast.walk(node):
        if not isinstance(call, ast.Call):
            continue
        name = _name(call.func)
        if name in RECORDERS | FORWARDERS:
            return True
        if name in REPLY_BUILDERS and not any(k.arg == "note" for k in call.keywords):
            return True
        if isinstance(call.func, ast.Attribute) and _name(call.func.value) == "_LOGGER" and name in LOG_METHODS:
            return True
    return False


def _always_records(body: list[ast.stmt]) -> bool:
    """Whether every way through ``body`` raises or records."""
    for stmt in body:
        if isinstance(stmt, ast.Raise):
            return True
        if isinstance(stmt, ast.If):
            if _records(stmt.test) or (_always_records(stmt.body) and _always_records(stmt.orelse)):
                return True
            if any(isinstance(n, LEAVES) for n in ast.walk(stmt)) and not _exits_record(stmt):
                return False
        elif isinstance(stmt, ast.With):
            if _always_records(stmt.body):
                return True
        elif isinstance(stmt, ast.Try):
            if _always_records(stmt.finalbody) or _always_records(stmt.body):
                return True
        elif isinstance(stmt, (ast.For, ast.While, ast.FunctionDef, ast.ClassDef)):
            continue
        elif _records(stmt):
            return True
        elif isinstance(stmt, LEAVES):
            return False
    return False


def _exits_record(stmt: ast.If) -> bool:
    """Whether each branch of ``stmt`` that leaves the handler early records first."""
    return all(
        _always_records(branch) or not any(isinstance(n, LEAVES) for s in branch for n in ast.walk(s))
        for branch in (stmt.body, stmt.orelse)
    )


def silent_sites(source: str) -> list[tuple[int, str]]:
    """``(line, text)`` of each way to drop any exception that may neither raise, nor record, nor forward it."""
    lines = source.splitlines()
    found: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ExceptHandler) and _is_broad(node.type):
            if not _always_records(node.body):
                found.append(node.lineno)
        elif isinstance(node, ast.Call) and _name(node.func) == "suppress" and any(map(_is_broad, node.args)):
            found.append(node.lineno)
        elif isinstance(node, ast.ImportFrom) and any(a.name == "suppress" and a.asname for a in node.names):
            found.append(node.lineno)
        elif isinstance(node, ast.Try):
            found += [n.lineno for s in node.finalbody for n in ast.walk(s) if isinstance(n, LEAVES)]
    return [(line, lines[line - 1].strip()) for line in sorted(found)]


def _may_carry_text(arg: ast.expr, caught: set[str]) -> bool:
    """Whether a log argument could hold exception text or input: allowed are plain names and stable codes."""
    if isinstance(arg, ast.Starred):
        arg = arg.value
    if isinstance(arg, ast.Attribute) and arg.attr == "value":
        return False  # an enum member's value, such as ``err.code.value``
    for node in ast.walk(arg):
        if isinstance(node, ast.JoinedStr) or (isinstance(node, ast.Name) and node.id in caught):
            return True
        if isinstance(node, ast.Call) and _name(node.func) in {"str", "repr", "format"}:
            return True
        if _name(node if isinstance(node, (ast.Name, ast.Attribute)) else None).lower().endswith(INPUT_NAMES):
            return True
    return False


def leaking_log_calls(source: str) -> list[int]:
    """Lines whose log call could carry exception text or input: a non-constant message, or an unsafe argument."""
    found: set[int] = set()
    tree = ast.parse(source)
    caught = {n.name for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler) and n.name}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if _name(node.func) in {"log_failure", "logged_suppress"}:
            args, rest = node.args[:1], []
        elif isinstance(node.func, ast.Attribute) and _name(node.func.value) == "_LOGGER":
            if node.func.attr not in LOG_METHODS:
                continue
            args = node.args[1:] if node.func.attr == "log" else node.args
            args, rest = args[:1], args[1:]
        else:
            continue
        constant = bool(args) and isinstance(args[0], ast.Constant) and isinstance(args[0].value, str)
        if (
            not constant or _name(node.func) == "exception" or any(_may_carry_text(a, caught) for a in rest)
            or any(k.arg in {"exc_info", "stack_info"} for k in node.keywords)
        ):
            found.add(node.lineno)
    return sorted(found)


def _sources() -> list[tuple[str, str]]:
    return [(p.relative_to(SRC).as_posix(), p.read_text(encoding="utf-8")) for p in sorted(SRC.rglob("*.py"))]


def test_no_catch_all_is_silent() -> None:
    silent = [(name, text, line) for name, source in _sources() for line, text in silent_sites(source)]
    assert [(name, line, text) for name, text, line in silent if (name, text) not in ALLOWED] == []
    assert {(name, text) for name, text, _ in silent} == set(ALLOWED), "an exemption no longer matches any code"


def test_log_calls_cannot_carry_exception_text() -> None:
    found = [(name, leaking_log_calls(source)) for name, source in _sources() if leaking_log_calls(source)]
    # ``logged_suppress`` passes its own static phase on to ``log_failure``.
    assert [name for name, lines in found if len(lines) == 1] == ["core/incidents.py"] and len(found) == 1, found


@pytest.mark.parametrize("body, silent", [
    ("try:\n    f()\nexcept Exception:\n    x = 1\n", True),
    ("try:\n    f()\nexcept:\n    pass\n", True),
    ("try:\n    f()\nexcept (OSError, BaseException):\n    pass\n", True),
    ("with contextlib.suppress(Exception):\n    f()\n", True),
    ("try:\n    f()\nexcept Exception:\n    log_failure('x')\n", False),
    ("try:\n    f()\nexcept Exception:\n    raise ValueError from None\n", False),
    ("try:\n    f()\nexcept OSError:\n    pass\n", False),
    ("try:\n    f()\nexcept Exception:\n    x = make_checked_error(c, 'm', note=False)\n", True),
    ("try:\n    f()\nexcept Exception:\n    self.ui.error('x')\n", True),
    ("try:\n    f()\nexcept Exception:\n    _LOGGER.error('x')\n", False),
    ("try:\n    f()\nexcept Exception:\n    if a:\n        log_failure('x')\n", True),
    ("try:\n    f()\nexcept Exception:\n    if a:\n        log_failure('x')\n    else:\n        raise\n", False),
    ("def g():\n    try:\n        f()\n    except Exception:\n        if a:\n            return\n        raise", True),
    ("from contextlib import suppress as q\n", True),
    ("def g():\n    try:\n        f()\n    finally:\n        return 1\n", True),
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
    ("_LOGGER.error('x %s', err.message)", True),
    ("_LOGGER.error('x %s', err.args)", True),
    ("_LOGGER.error('x %s', '{}'.format(err))", True),
    ("_LOGGER.error('x %s', repr(err)[:9])", True),
    ("_LOGGER.error('x %s', config_path)", True),
    ("_LOGGER.error('x %s', self.data_dir)", True),
    ("log_failure(f'{err}')", True),
    ("log_failure('phase')", False),
])
def test_the_leak_scanner_sees_each_spelling(call: str, leaks: bool) -> None:
    assert bool(leaking_log_calls(f"try:\n    f()\nexcept ValueError as err:\n    {call}\n")) is leaks
