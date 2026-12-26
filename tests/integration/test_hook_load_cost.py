"""F152: what a capture hook loads is what it costs, and a busy machine loses the events of slow hooks."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.locks import OUTBOX_FILE_LOCK
from superbrain.composition.hook_entry import _parse_any_args, _parse_args
from superbrain.storage.outbox import OutboxSpool

# Each of these was loaded by every hook and used by none: the approval and credential types, the bootstrap planner,
# the archive formats behind ``shutil``, and the help formatter behind ``argparse``.
_NOT_NEEDED = (
    "argparse", "bz2", "lzma", "random", "shutil", "sqlite3", "subprocess", "tempfile",
    "superbrain.adapters.harness_config.bootstrap_templates", "superbrain.core._kernel_approval",
    "superbrain.core._kernel_auth", "superbrain.core._kernel_workspace", "superbrain.core.proposals",
    "superbrain.ports.bootstrap", "superbrain.ports.continuity",
)
# Runs the module the way the installed hook command does, then reports what the interpreter holds.
_PROBE = (
    "import json, runpy, sys\n"
    "try:\n    runpy.run_module('superbrain.composition.hook_entry', run_name='__main__', alter_sys=True)\n"
    "except SystemExit as done:\n    assert not done.code\n"
    "print(json.dumps(sorted(sys.modules)))\n"
)


@pytest.mark.parametrize("harness", ["claude-code", "codex"])
def test_a_hook_loads_only_what_it_uses(trusted_tmp: Path, harness: str) -> None:
    repo = trusted_tmp / "checkout"
    repo.mkdir()
    os_adapters().permissions.secure_directory(repo)
    body = {"session_id": "11111111-2222-3333-4444-555555555555", "cwd": str(repo), "hook_event_name": "PostToolUse",
            "permission_mode": "default", "tool_use_id": "call_1", "tool_name": "Bash",
            "tool_input": {"command": "python check.py"}, "tool_response": {"stdout": "ok"}}
    outbox = trusted_tmp / "outbox"
    done = subprocess.run(
        [sys.executable, "-I", "-c", _PROBE, "--outbox", str(outbox), "--harness", harness, "--checkout", str(repo),
         "--producer-stream", "s"],
        input=json.dumps(body).encode(), capture_output=True, check=False, timeout=30)
    assert done.returncode == 0, done.stderr
    kept = OutboxSpool(outbox, permissions=os_adapters().permissions, file_lock=OUTBOX_FILE_LOCK).read_pending()
    assert [entry.record_kind for entry in kept] == ["event"]  # the whole path ran, so the list below is complete
    loaded = set(json.loads(done.stdout.splitlines()[-1]))
    assert "superbrain.storage.outbox" in loaded
    assert loaded.isdisjoint(_NOT_NEEDED), sorted(loaded.intersection(_NOT_NEEDED))


@pytest.mark.parametrize("argv", [
    ["--outbox", "/o"],
    ["--outbox", "/o", "--log", "/l", "--harness", "codex", "--checkout", "/c", "--producer-stream", "s"],
    ["--profile", "/p", "--outbox", "/o"],
    ["--outbox", "/first", "--outbox", "/last"],
    ["--outbox=/o", "--harness=codex"],
    ["--out", "/o"],
    ["--outbox", "/o", "--sequence", "7"],
    ["--outbox", "", "--harness", ""],
    ["--outbox", "/o", "--harness", "two words"],
    ["--outbox", "/o", "--harness", "-"],
    ["--outbox", "/o", "--harness", "-1"],
])
def test_the_short_reader_and_argparse_agree(argv: list[str]) -> None:
    assert vars(_parse_args(argv)) == vars(_parse_any_args(argv))


@pytest.mark.parametrize("argv", [
    [], ["--harness", "codex"], ["--outbox"], ["--outbox", "/o", "--nope", "x"], ["--outbox", "/o", "extra"],
    ["--outbox", "/o", "--harness", "--log"], ["--outbox", "/o", "--sequence", "x"],
])
def test_a_command_line_argparse_refuses_is_still_refused(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as refused:
        _parse_args(argv)
    assert refused.value.code == 2
