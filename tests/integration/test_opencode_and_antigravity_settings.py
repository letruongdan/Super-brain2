"""SP7: what the brain writes for OpenCode and Antigravity, in the forms that OpenCode 2.6.7 and agy 1.6.7 loaded."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from superbrain.adapters.harness_config.agent_folder_plans import opencode_permissions
from superbrain.adapters.harness_config.bootstrap_templates import AUTHORITY_ASK_COMMANDS, AdapterBootstrapPlanner
from superbrain.adapters.harness_config.toml_tables import merge_toml_table, restore_toml_table
from superbrain.composition.antigravity_guard_entry import authority_command, main
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.harnesses import HarnessId
from tests.integration.test_i3_rereview_bootstrap_and_handoff import _open_ctx
from tests.integration.test_outdated_settings import Desk, _desk

PLANNER = AdapterBootstrapPlanner()


def _files(checkout: Path, harness: HarnessId, profile: Path) -> dict[str, str]:
    plan = PLANNER.plan_bootstrap(harness_id=harness, checkout_root=checkout, profile_path=profile)
    return {target.rel_path: target.preview_text for target in plan.targets}


def _argv(profile: Path) -> list[str]:
    return [sys.executable, "-I", "-m", "superbrain.composition.shim_entry", "--profile", str(profile)]


def test_opencode_gets_its_server_rules_and_refused_commands(trusted_tmp: Path) -> None:
    profile = trusted_tmp / "my profile.json"
    files = _files(trusted_tmp, "opencode", profile)
    assert set(files) == {
        ".opencode/super-brain.md", ".opencode/opencode.json", ".opencode/plugins/super-brain.js"}
    settings = json.loads(files[".opencode/opencode.json"])
    assert settings["mcp"]["servers"] == {"super-brain": {"type": "local", "command": _argv(profile)}}
    assert settings["instructions"] == [".opencode/super-brain.md"]  # OpenCode reads it from the project folder
    denied = {rule["resource"] for rule in settings["permissions"]}
    assert all(rule["action"] == "shell" and rule["effect"] == "deny" for rule in settings["permissions"])
    for command in AUTHORITY_ASK_COMMANDS:
        assert f"{command} *" in denied
    assert not any(resource.startswith(("brain *", "brain prepare", "*")) and "brain.exe" not in resource
                   for resource in denied)
    assert "prepare_task" in files[".opencode/super-brain.md"]


def test_antigravity_gets_its_server_rules_and_guard(trusted_tmp: Path) -> None:
    profile = trusted_tmp / "my profile.json"
    files = _files(trusted_tmp, "antigravity", profile)
    assert set(files) == {".agents/rules/super-brain.md", ".agents/mcp_config.json", ".agents/hooks.json"}
    command, *args = _argv(profile)
    assert json.loads(files[".agents/mcp_config.json"]) == {
        "mcpServers": {"super-brain": {"command": command, "args": args}}}
    assert files[".agents/rules/super-brain.md"].startswith("---\ntrigger: always_on\n---\n")
    hooks = json.loads(files[".agents/hooks.json"])["super-brain"]
    group, capture = hooks["PreToolUse"]
    assert group["matcher"] == "run_command" and hooks["PostToolUse"] == [capture]
    [hook] = group["hooks"]
    call = {"toolCall": {"name": "run_command", "args": {"CommandLine": "brain apply p1"}}}
    shell = f'cmd /s /c "{hook["command"]}"' if os.name == "nt" else hook["command"]
    done = subprocess.run(
        shell, shell=os.name != "nt", input=json.dumps(call).encode(), capture_output=True, timeout=60, check=True
    )
    assert json.loads(done.stdout)["decision"] == "deny"


OWN: dict[str, tuple[str, dict[str, Any]]] = {
    "opencode": (".opencode/opencode.json", {"model": "a/b", "mcp": {"servers": {"mine": {"type": "local"}}}}),
    "antigravity": (".agents/mcp_config.json", {"mcpServers": {"mine": {"command": "x"}}}),
}


@pytest.mark.parametrize("harness", ["opencode", "antigravity"])
def test_the_users_own_settings_and_agents_md_survive_install_and_rollback(
    trusted_tmp: Path, harness: HarnessId
) -> None:
    rel_path, own = OWN[harness]
    with _open_ctx(trusted_tmp / "the store", "s") as ctx:
        desk: Desk = _desk(ctx, trusted_tmp / "my app")
        desk.install("codex")
        shared = (desk.checkout / "AGENTS.md").read_bytes()
        path = desk.checkout / rel_path
        ctx.mk(path.parent)
        path.write_text(json.dumps(own), encoding="utf-8")
        proposal = desk.install(harness)
        merged = json.loads(path.read_text(encoding="utf-8"))
        assert set(own) <= set(merged) and '"mine"' in json.dumps(merged)
        assert "super-brain" in json.dumps(merged)
        assert (desk.checkout / "AGENTS.md").read_bytes() == shared
        ctx.rollback(proposal)
        assert json.loads(path.read_text(encoding="utf-8")) == own
        assert (desk.checkout / "AGENTS.md").read_bytes() == shared
        assert desk.states() == {"codex": "current"}


@pytest.mark.parametrize(
    ("harness", "rel_path", "own"),
    [
        ("opencode", ".opencode/opencode.json", {"mcp": {"servers": {}}}),
        ("opencode", ".opencode/opencode.json", {"mcp": {}}),
        ("opencode", ".opencode/opencode.json", {"model": "a/b"}),
        ("antigravity", ".agents/mcp_config.json", {"mcpServers": {}}),
        ("antigravity", ".agents/mcp_config.json", {}),
        ("claude-code", ".mcp.json", {"mcpServers": {}}),
        ("claude-code", ".claude/settings.local.json", {"hooks": {}}),
        ("claude-code", ".claude/settings.local.json", {"permissions": {}}),
        ("codex", ".codex/hooks.json", {"hooks": {}}),
        *((harness, path, {"hooks": {"PreToolUse": [], "PostToolUse": [], "Other": []}})
          for harness, path in (("claude-code", ".claude/settings.local.json"), ("codex", ".codex/hooks.json"))),
    ],
)
def test_rollback_after_an_edit_leaves_the_empty_settings_the_user_had(
    trusted_tmp: Path, harness: HarnessId, rel_path: str, own: dict[str, Any]
) -> None:
    with _open_ctx(trusted_tmp / "the store", "s") as ctx:
        desk: Desk = _desk(ctx, trusted_tmp / "my app")
        path = desk.checkout / rel_path
        ctx.mk(path.parent)
        path.write_text(json.dumps(own), encoding="utf-8")
        proposal = desk.install(harness)
        merged = json.loads(path.read_text(encoding="utf-8"))
        assert merged != own
        path.write_text(json.dumps({**merged, "later": 1}), encoding="utf-8")
        ctx.rollback(proposal)
        assert json.loads(path.read_text(encoding="utf-8")) == {**own, "later": 1}


@pytest.mark.parametrize(
    ("harness", "rel_path"),
    [("opencode", ".opencode/opencode.json"), ("antigravity", ".agents/mcp_config.json"),
     ("claude-code", ".mcp.json"), ("codex", ".codex/hooks.json")],
)
def test_settings_that_would_grow_past_what_the_brain_reads_are_refused(
    trusted_tmp: Path, harness: HarnessId, rel_path: str
) -> None:
    def text(size: int) -> str:
        notes = ["x" * 60_000] * 17
        return json.dumps({"mine": [*notes, "x" * (size - len(json.dumps({"mine": [*notes, ""]})))]})

    with _open_ctx(trusted_tmp / "the store", "s") as ctx:
        desk: Desk = _desk(ctx, trusted_tmp / "my app")
        path = desk.checkout / rel_path
        ctx.mk(path.parent)
        path.write_text(text(1_048_576), encoding="utf-8")  # read, but the brain's part does not fit
        with pytest.raises(BrainError, match="size limit") as err:
            desk.propose(harness)
        assert err.value.code is ErrorCode.INVALID_INPUT and path.stat().st_size == 1_048_576
        path.write_text(text(1_030_000), encoding="utf-8")
        proposal = desk.install(harness)
        ctx.rollback(proposal)
        assert path.stat().st_size == 1_030_000


def test_a_hook_the_user_added_to_an_empty_event_stays_after_the_rollback(trusted_tmp: Path) -> None:
    mine = {"matcher": "x", "hooks": [{"type": "command", "command": "mine"}]}
    with _open_ctx(trusted_tmp / "the store", "s") as ctx:
        desk: Desk = _desk(ctx, trusted_tmp / "my app")
        path = desk.checkout / ".codex" / "hooks.json"
        ctx.mk(path.parent)
        path.write_text('{"hooks": {"PreToolUse": [], "Other": []}}', encoding="utf-8")
        proposal = desk.install("codex")
        merged = json.loads(path.read_text(encoding="utf-8"))
        merged["hooks"]["PreToolUse"].append(mine)
        del merged["hooks"]["Other"]
        path.write_text(json.dumps(merged), encoding="utf-8")
        ctx.rollback(proposal)
        assert json.loads(path.read_text(encoding="utf-8")) == {"hooks": {"PreToolUse": [mine]}}


@pytest.mark.parametrize("own", ["[mcp_servers]\n", "# mine\n[mcp_servers]\n# servers\n", 'model = "m"\n'])
def test_rollback_after_an_edit_leaves_the_empty_toml_table_the_user_had(own: str) -> None:
    path = ("mcp_servers", "super-brain")
    merged = merge_toml_table(own, table_path=path, values={"command": "x"}, expected_slice_digest=None)
    edited = merged.updated_text + "\n[later]\nmine = 1\n"
    restored = restore_toml_table(
        edited, table_path=path, earlier_text=own, expected_slice_digest=merged.slice_digest
    ).updated_text
    assert tomllib.loads(restored) == {**tomllib.loads(own), "later": {"mine": 1}}
    assert all(line in restored for line in own.splitlines())


@pytest.mark.parametrize(
    ("harness", "rel_path", "text"),
    [
        ("opencode", ".opencode/opencode.json", '{"permissions": []}'),
        ("opencode", ".opencode/opencode.json", '{"instructions": ["mine.md"]}'),
        ("opencode", ".opencode/super-brain.md", "mine"),
        ("antigravity", ".agents/rules/super-brain.md", "mine"),
        ("antigravity", ".agents/hooks.json", '{"super-brain": {}}'),
    ],
)
def test_what_the_user_wrote_in_the_brains_place_is_a_conflict(
    trusted_tmp: Path, harness: HarnessId, rel_path: str, text: str
) -> None:
    path = trusted_tmp / rel_path
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    with pytest.raises(BrainError) as err:
        _files(trusted_tmp, harness, trusted_tmp / "p.json")
    assert err.value.code is ErrorCode.REVISION_CONFLICT


def test_the_decisions_of_the_owner_are_asked_about_and_looking_is_not() -> None:
    """F101, by name: the owner chose these on 2027-01-02, and that a command that only shows runs straight away."""
    lesson = ("confirm", "revoke", "suspend", "reopen", "not-conflicting", "conflicting", "narrow", "supersede")
    asked = [f"brain lesson {decision}" for decision in lesson]
    asked += [f"brain skill {decision}" for decision in ("import", "remove", "share")]
    asked += ["brain review approve", "brain review reject", "brain apply", "brain rollback", "brain restore",
              "brain init", "brain signer", "brain policy", "brain credential", "brain workspace link"]
    assert sorted(AUTHORITY_ASK_COMMANDS) == sorted(asked)
    # a bundle is shown without a key, and only the owner's key signs one
    for line in ("brain lesson list", "brain lesson show l1", "brain skill publish --to https://x.example"):
        assert authority_command(line) is None, line


@pytest.mark.parametrize("command", AUTHORITY_ASK_COMMANDS)
def test_the_guard_knows_every_authority_command(command: str) -> None:
    rest = command.removeprefix("brain")
    for line in (f"{command} x", command, f"brain.exe{rest} x", f'"C:\\my apps\\brain.exe"{rest} x',
                 f"cd . && {command} x", f"brain  {'  '.join(rest.split())} x", f"brain --quiet{rest} x"):
        assert authority_command(line) == command, line


@pytest.mark.parametrize(
    "before",
    ["echo x", 'echo "x; y"', 'echo "x', "# don't forget", "echo don\\'t", 'echo \\"', 'echo `"',
     "git commit -m 'x"],  # the last one is only a text, and is refused all the same
)
@pytest.mark.parametrize("separator", [";", "|", "||", "&", "&&", "\n", "\r\n"])
def test_no_quote_hides_an_authority_command_from_the_guard(before: str, separator: str) -> None:
    for argument in ("p1", "'p1'", '"p1"'):
        assert authority_command(f"{before}{separator} brain apply {argument}") == "brain apply"


@pytest.mark.parametrize(
    "line",
    ["brain status --profile p", "brain review list", "brain review show p1", "git commit -m 'brain apply'",
     "python brain/apply.py", "echo brain init", "brain", "", "brainstorm init"],
)
def test_the_guard_leaves_other_commands_alone(line: str) -> None:
    assert authority_command(line) is None


@pytest.mark.parametrize(
    "call",
    [
        b"", b"{", b"[]", b"{}", b"\xff", b'{"toolCall": null}', b'{"toolCall": {"name": "run_command"}}',
        b'{"toolCall": {"name": "run_command", "args": {"CommandLine": 5}}}',
        b'{"toolCall": {"name": "view_file", "args": {"CommandLine": "brain apply x"}}}',
        b'{"toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}}}',
    ],
)
def test_the_guard_says_nothing_when_it_has_nothing_to_refuse(
    call: bytes, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stdin: Any = SimpleNamespace(buffer=io.BytesIO(call))
    monkeypatch.setattr(sys, "stdin", stdin)
    assert main() == 0
    assert capsys.readouterr() == ("", "")


def test_opencode_may_still_run_the_other_brain_commands() -> None:
    """OpenCode takes the last rule that fits the whole command, with ``*`` for any text."""
    from fnmatch import fnmatchcase

    def refused(line: str) -> bool:
        return any(fnmatchcase(line + " ", str(rule["resource"]).removesuffix("*") + "*")
                   for rule in opencode_permissions() if isinstance(rule, dict))

    assert refused("brain apply p1") and refused("brain.exe review approve p") and refused("C:/a/brain.exe apply p")
    assert not refused("brain status") and not refused("brain review list") and not refused("git log")
