"""``brain init --connect``: an owner with nothing but the installed commands connects Claude Code and Codex."""

from __future__ import annotations

import base64
import dataclasses
import json
import os
import shlex
import subprocess
import sys
import time
import tomllib
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from superbrain.adapters.os import find_ssh_keygen, os_adapters, workspaces
from superbrain.adapters.os.daemon_config import publish_new_owner_file, read_client_credential, read_client_profile
from superbrain.application._review_apply_ops import ensure_parent_dirs, select_staging_dir
from superbrain.cli.main import _parse_cli_args
from superbrain.composition import _ssh_approval, connect_entry, init_entry, lesson_entry, review_cli_entry
from superbrain.composition.connect_entry import ConnectReport, ConnectRequest, connect_harness, parse_args
from superbrain.composition.init_entry import InitRequest, init_store, reset_signers
from superbrain.core._kernel_approval import ApprovalChannel, ApprovalMessage, SignerEnrollment, SignerRecord
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.harnesses import CONNECTABLE_HARNESSES
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.wire import SCHEMA_VERSION
from superbrain.domain.selection.local import harness_capabilities_for
from superbrain.storage.sqlite import open_readonly
from tests.support.inc2_cli import InstalledServeProcess, clean_installed_subprocess_env
from tests.support.init_clone import init_store_cloned
from tests.support.rereview_1d666f5 import ssh_enrollment

OWNER, MACHINE = "dan", "home-pc"
REMOTE = "https://github.example/dan/app.git"


class Home:
    """One initialised store and the folders of its owner."""

    def __init__(self, base: Path) -> None:
        self.base, self.os = base, os_adapters()
        self.cfg = self.folder("cfg")
        signer = ssh_enrollment("dan")
        self.init = InitRequest(base / "data", self.cfg, OWNER, MACHINE, signer)
        self.report = init_store_cloned(
            self.os, data_root=base / "data", cfg_dir=self.cfg, owner_id=OWNER, machine_id=MACHINE, signer=signer
        )

    def folder(self, name: str) -> Path:
        path = self.base / name
        path.mkdir(parents=True, exist_ok=True)
        self.os.permissions.secure_directory(path)
        return path

    def connect(self, harness: Any, checkout: str = "app", name: str = "app", **extra: Any) -> ConnectReport:
        return connect_harness(self.init, ConnectRequest(harness, self.folder(checkout), name, **extra), self.os)

    def refused(self, code: ErrorCode, harness: Any = "codex", *args: Any, **kwargs: Any) -> None:
        before = self.state()
        with pytest.raises(BrainError) as err:
            self.connect(harness, *args, **kwargs)
        assert err.value.code is code
        assert self.state() == before

    def state(self) -> tuple[list[str], list[tuple[Any, ...]]]:
        """The files of the config folder and what the policy store knows about harnesses."""
        with closing(open_readonly(self.base / "data" / "policy" / "policy.db", scratch_dir=self.folder("ro"))) as db:
            rows = [
                row
                for sql in (
                    "SELECT id, harness_id FROM principal ORDER BY id",
                    "SELECT id, principal_id FROM credential ORDER BY id",
                    "SELECT checkout_id, repo_id, alias FROM workspace_checkout ORDER BY checkout_id",
                    "SELECT principal_id, repo_id FROM repo_grant ORDER BY principal_id, repo_id",
                )
                for row in db.execute(sql).fetchall()
            ]
        return sorted(path.name for path in self.cfg.iterdir()), rows


@pytest.fixture
def home(trusted_tmp: Path) -> Home:
    return Home(trusted_tmp)


def test_two_harnesses_share_one_repository_with_their_own_credentials(home: Home) -> None:
    claude, codex = home.connect("claude-code"), home.connect("codex")
    first, second = (read_client_profile(r.harness_profile_path, home.os) for r in (claude, codex))
    assert first.workspace == second.workspace and first.workspace.alias == "app"
    assert first.credential_file != second.credential_file
    assert claude.operator_profile_path == codex.operator_profile_path
    operator = read_client_profile(claude.operator_profile_path, home.os)
    assert operator.workspace is None and operator.credential_file == home.report.cli_credential_path


def test_every_harness_that_can_be_connected_is_offered_skills_with_requirements(home: Home) -> None:
    """Selection looks up the harness name of the registered principal; an unknown name hides every such skill."""
    for harness in CONNECTABLE_HARNESSES:
        before = home.state()[1]
        home.connect(harness)
        named = next(row for row in home.state()[1] if row not in before)[1]
        assert {"read", "edit", "bash", "mcp"} <= harness_capabilities_for(named), named


def test_connecting_again_changes_nothing(home: Home) -> None:
    first = home.connect("codex")
    before = home.state()
    assert home.connect("codex") == first
    assert home.state() == before


def test_two_checkouts_of_one_remote_are_one_repository(home: Home) -> None:
    here = home.connect("codex", "app", "app", remote=REMOTE)
    there = home.connect("codex", "copy", "copy", remote=REMOTE)
    other = home.connect("codex", "other", "other")
    repos = [
        read_client_profile(report.harness_profile_path, home.os).workspace.expected_workspace_id
        for report in (here, there, other)
    ]
    assert repos[0] == repos[1] != repos[2]


def test_one_name_means_one_checkout(home: Home) -> None:
    home.connect("claude-code")
    home.refused(ErrorCode.REVISION_CONFLICT, "codex", "elsewhere", "app")
    home.refused(ErrorCode.REVISION_CONFLICT, "codex", "app", "another-name")


@pytest.mark.parametrize("wrong", [{"owner_id": "eve"}, {"machine_id": "work-pc"}, {"data_root": Path("/nowhere")}])
def test_an_init_file_of_another_store_is_refused(home: Home, wrong: dict[str, Any]) -> None:
    fields = {"data_root": home.init.data_root, "owner_id": OWNER, "machine_id": MACHINE, **wrong}
    signer = SignerEnrollment(fields["owner_id"], ApprovalChannel.SSH_KEY, home.init.signer.public_key)
    home.init = InitRequest(fields["data_root"], home.cfg, fields["owner_id"], fields["machine_id"], signer)
    home.refused(ErrorCode.IDENTITY_MISMATCH)


def test_an_interrupted_run_is_repeated_and_leaves_a_working_profile(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    names: list[str] = []

    def _stop_at_the_profile(path: Path, data: bytes, os_: Any) -> None:
        names.append(path.name)
        if path.name.startswith("codex.") and path.name.endswith(".profile.json"):
            raise KeyboardInterrupt
        publish_new_owner_file(path, data, os_)

    monkeypatch.setattr(connect_entry, "publish_new_owner_file", _stop_at_the_profile)
    with pytest.raises(KeyboardInterrupt):
        home.connect("codex")
    monkeypatch.undo()
    assert names[-1] == "codex.app.profile.json"  # last: the profile never names a credential that is not there
    report = home.connect("codex")
    profile = read_client_profile(report.harness_profile_path, home.os)
    assert read_client_credential(profile.credential_file, home.os)


@pytest.mark.parametrize("remote", ["https://[host/repo", "not a remote", "https://host:port/repo", "ssh://[::1/repo"])
def test_a_malformed_remote_is_an_input_error(home: Home, remote: str) -> None:
    home.refused(ErrorCode.INVALID_INPUT, remote=remote)


def test_an_operator_profile_through_a_link_is_refused_as_its_commands_would(home: Home) -> None:
    report = home.connect("claude-code")
    raw = json.loads(report.operator_profile_path.read_text("utf-8"))
    link = home.base / "alias"
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(home.base / "data"), str(link))
    else:
        link.symlink_to(home.base / "data", target_is_directory=True)
    raw["endpoint_path"] = str(link / Path(raw["endpoint_path"]).name)
    report.operator_profile_path.write_bytes(canonical_json(raw))
    home.refused(ErrorCode.UNSAFE_PATH)


def test_a_harness_may_start_in_a_folder_its_sandbox_made(home: Home, monkeypatch: pytest.MonkeyPatch) -> None:
    app, made = home.folder("app"), home.folder("app/made")
    monkeypatch.setattr(workspaces, "owned_by_current_user", lambda path: path != made)
    workspaces.verify_launch_checkout(app, made, home.os)
    with pytest.raises(BrainError) as err:
        workspaces.verify_launch_checkout(made, made, home.os)
    assert err.value.code is ErrorCode.INSECURE_PERMISSIONS


def test_a_profile_that_no_longer_works_is_reported_and_not_replaced(home: Home) -> None:
    report = home.connect("codex")
    raw = json.loads(report.harness_profile_path.read_text("utf-8"))
    raw["credential_file"] = str(home.report.cli_credential_path)
    report.harness_profile_path.write_bytes(canonical_json(raw))
    home.refused(ErrorCode.IDENTITY_MISMATCH)


@pytest.mark.parametrize("remote", [REMOTE + "x", None])
@pytest.mark.parametrize("harness", ["claude-code", "codex"])
def test_a_connected_checkout_keeps_its_remote(home: Home, harness: str, remote: str | None) -> None:
    home.connect("claude-code", remote=REMOTE)
    home.refused(ErrorCode.REVISION_CONFLICT, harness, remote=remote)
    home.connect(harness, remote=REMOTE)


def test_a_remote_is_not_added_to_a_connected_checkout(home: Home) -> None:
    home.connect("claude-code")
    home.refused(ErrorCode.REVISION_CONFLICT, remote=REMOTE)


@pytest.mark.parametrize(
    ("field", "code"),
    [("expected_store_id", ErrorCode.IDENTITY_MISMATCH), ("leaf_cert_sha256", ErrorCode.IDENTITY_MISMATCH),
     ("credential_file", ErrorCode.IDENTITY_MISMATCH), ("workspace", ErrorCode.IDENTITY_MISMATCH)],
)
def test_an_operator_profile_of_something_else_is_refused(home: Home, field: str, code: ErrorCode) -> None:
    """A profile restored from another store, or one that signs in as a harness, is never handed back."""
    report = home.connect("claude-code")
    own, harness = (
        json.loads(path.read_text("utf-8")) for path in (report.operator_profile_path, report.harness_profile_path)
    )
    wrong = {"expected_store_id": new_id(), "leaf_cert_sha256": "0" * 64}
    own[field] = wrong.get(field, harness[field])
    report.operator_profile_path.write_bytes(canonical_json(own))
    home.refused(code)


def test_init_on_a_connected_store_is_refused_and_changes_nothing(home: Home) -> None:
    home.connect("codex")
    before = home.state()
    with pytest.raises(BrainError):
        init_store(home.init, home.os)
    assert home.state() == before


def _let_a_sandbox_write(folder: Path) -> None:
    """What the Codex sandbox leaves on a folder it may write to: another account's right to modify."""
    if sys.platform == "win32":
        from tests.support.winacl import grant

        grant(folder, "S-1-5-32-545", 0x1301BF, 3)  # Users: modify, inherited by files and folders
    else:
        folder.chmod(0o777)


def _make_a_repo_on_a_second_drive(app: Path) -> None:
    """A repo below a folder that every account may write to, with rules files of its own; nothing is locked."""
    if sys.platform == "win32":
        from tests.support.winacl import like_a_second_drive

        like_a_second_drive(app.parent)
        app.mkdir()
    else:
        app.parent.chmod(0o777)
        app.mkdir()
        app.chmod(0o777)
    for name in ("CLAUDE.md", "AGENTS.md"):
        (app / name).write_bytes(b"Rules of this repo.\n")


@pytest.mark.parametrize("command", ["connect", "repeat an interrupted init", "reset signers"])
def test_owner_commands_need_no_trusted_app_data_folder(
    home: Home, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    app_data = home.folder("app-data")
    _let_a_sandbox_write(app_data)
    traits = dataclasses.replace(home.os.traits, default_scratch_base=app_data / "superbrain-scratch")
    os_ = dataclasses.replace(home.os, traits=traits)
    if command == "connect":
        root = home.init.data_root
        connect_harness(home.init, ConnectRequest("codex", home.folder("app"), "app"), os_)
    elif command == "reset signers":
        root = home.init.data_root
        new_signer = ssh_enrollment("new")
        assert reset_signers(home.report.daemon_config_path, new_signer, os_).trust_generation > 1
    else:
        root = home.base / "second"
        request = dataclasses.replace(home.init, data_root=root, config_dir=home.folder("second-cfg"))
        with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
            patch.setattr(init_entry, "_resume_cli_credential", _interrupt)
            init_store(request, os_)
        assert init_store(request, os_).cli_credential_path.exists()
    assert list(app_data.iterdir()) == []
    assert not list(root.parent.glob(f".{root.name}.admit-*")), "the scratch folder beside the store is removed"


def _interrupt(*_args: object) -> None:
    raise KeyboardInterrupt


def test_a_checkout_may_lie_where_other_accounts_can_write(home: Home) -> None:
    parent, shared = home.folder("work"), home.folder("work/app")
    _let_a_sandbox_write(parent)
    _let_a_sandbox_write(shared)
    assert connect_harness(home.init, ConnectRequest("codex", shared, "app"), home.os).harness_profile_path.exists()


def test_configuration_is_written_on_another_drive_that_other_accounts_can_write_to(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    parent, app = home.folder("work"), home.folder("work/app")
    _let_a_sandbox_write(parent)
    _let_a_sandbox_write(app)
    monkeypatch.setattr(home.os.physical, "same_volume", lambda _a, b: b != home.init.data_root)
    staging = select_staging_dir(app, home.init.data_root, new_id(), OWNER, home.os)
    ensure_parent_dirs(app / ".codex" / "rules", app, home.os)
    assert staging.parent.parent == parent
    for made in (staging.parent, staging):
        assert home.os.permissions.object_problems(made) == []  # the brain's own files are the owner's alone
    for made in (app / ".codex", app / ".codex" / "rules"):  # on Windows as open as the checkout they are part of
        assert bool(home.os.permissions.object_problems(made)) is (sys.platform == "win32")


def test_the_folders_of_the_brain_itself_stay_the_owners(home: Home) -> None:
    app = home.folder("app")
    for folder in (home.cfg, home.init.data_root):
        _let_a_sandbox_write(folder)
        with pytest.raises(BrainError) as err:
            connect_harness(home.init, ConnectRequest("codex", app, "app"), home.os)
        assert err.value.code is ErrorCode.INSECURE_PERMISSIONS
        home.os.permissions.secure_directory(folder)


@pytest.mark.parametrize("terminal", [True, False])
def test_a_refused_folder_of_the_brain_is_named_on_a_terminal(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], terminal: bool
) -> None:
    os_, cfg, shared = os_adapters(), trusted_tmp / "cfg", trusted_tmp / "shared"
    for folder in (cfg, shared):
        folder.mkdir()
        os_.permissions.secure_directory(folder)
    _let_a_sandbox_write(shared)
    init_file, signer = cfg / "init.json", ssh_enrollment("dan")
    init_file.write_bytes(canonical_json({
        "version": 1, "data_root": str(shared / "data"), "config_dir": str(cfg), "owner_id": OWNER,
        "machine_id": MACHINE, "signer": {"channel": "ssh_key", "public_key": signer.public_key},
    }))
    os_.permissions.secure_file(init_file)
    monkeypatch.setattr(sys.stderr, "isatty", lambda: terminal)
    connect = ["init", "--connect", "codex", "--config", str(init_file), "--checkout", str(cfg), "--name", "app"]
    assert init_entry.main(["init", "--config", str(init_file)]) == 1
    code, *more = capsys.readouterr().err.splitlines()
    assert code == "insecure_permissions"
    assert ([line for line in more if line.startswith(f"{shared}: ")] != []) is terminal
    assert not any(line.startswith(f"{cfg}: ") for line in more)
    assert connect_entry.main(connect) == 1


def test_the_command_line_takes_exactly_one_connection(tmp_path: Path) -> None:
    good = ["init", "--connect", "codex", "--config", str(tmp_path / "i"), "--checkout", str(tmp_path), "--name", "app"]
    assert _parse_cli_args(good) == ("superbrain.composition.connect_entry", good)
    assert parse_args(good) == (tmp_path / "i", ConnectRequest("codex", tmp_path, "app"))
    assert parse_args([*good, "--remote", REMOTE]) == (tmp_path / "i", ConnectRequest("codex", tmp_path, "app", REMOTE))
    for bad in (
        good[:-2], good[:-1], [*good, "--name", "b"], [*good, "--force", "yes"],
        ["init", "--connect", "cursor", *good[3:]],
        [*good[:4], "relative", *good[5:]], [*good[:6], "relative", *good[7:]],
    ):
        assert parse_args(bad) is None


@pytest.mark.parametrize(
    "command", [["review", "approve"], ["review", "reject"], ["apply"], ["rollback"], ["lesson", "confirm"]]
)
def test_a_key_signs_a_decision_and_nothing_else(tmp_path: Path, command: list[str]) -> None:
    profile, key = str(tmp_path / "p"), str(tmp_path / "k")
    good = [*command, "subject-1", "--profile", profile, "--ssh-key", key]
    assert _parse_cli_args(good) is not None
    parse = lesson_entry.parse_args if command[0] == "lesson" else review_cli_entry._parse_args
    parsed = parse(good)
    assert parsed is not None and parsed.ssh_key == Path(key)
    for bad in (good[:-1], [*good[:-1], "relative"], [*good, "--ssh-key", key], [*good, "--approval-file", key]):
        assert parse(bad) is None
    reading = [command[0] if command[0] == "lesson" else "review", "show", *good[len(command):]]
    assert parse(reading) is None


def _signer(channel: ApprovalChannel, public_key: str) -> SignerRecord:
    digest = SignerEnrollment(OWNER, channel, public_key).key_digest
    return SignerRecord(new_id(), OWNER, channel, digest, tofu=True, revoked=False)


def test_the_signer_is_found_whatever_else_is_enrolled(tmp_path: Path) -> None:
    plain = ssh_enrollment(OWNER)
    blob = b"".join(len(part).to_bytes(4, "big") + part for part in (
        b"sk-ssh-ed25519@openssh.com", bytes(32), b"ssh:"))
    token_key = "sk-ssh-ed25519@openssh.com " + base64.b64encode(blob).decode("ascii")
    records = [_signer(ApprovalChannel.SSH_SK_VERIFIED, token_key), _signer(plain.channel, plain.public_key)]
    for name, public_key, wanted in (("sk", token_key, records[0]), ("plain", plain.public_key, records[1])):
        (tmp_path / f"{name}.pub").write_text(public_key + "\n", "ascii")
        for order in (records, records[::-1]):
            assert _ssh_approval._signer_for(tmp_path / name, tuple(order)) == wanted


def test_a_passphrase_nobody_can_type_ends_the_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a console Windows' ssh-keygen waits for ever."""
    def wait(*args: Any, **kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired("ssh-keygen", kwargs["timeout"])

    monkeypatch.setattr(_ssh_approval, "find_ssh_keygen", lambda: tmp_path / "ssh-keygen")
    monkeypatch.setattr(subprocess, "run", wait)
    with pytest.raises(BrainError) as err:
        _ssh_approval._sign(cast(ApprovalMessage, SimpleNamespace(canonical_bytes=lambda: b"m")), tmp_path / "k")
    assert err.value.code is ErrorCode.UNAUTHENTICATED


# --- the whole way, with the real daemon and the real commands ---------------------------------------------------


def _run(module: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        # Windows writes the code page of the machine into a pipe
        [sys.executable, "-X", "utf8", "-I", "-m", f"superbrain.composition.{module}", *args], stdin=subprocess.DEVNULL,
        capture_output=True, text=True, encoding="utf-8", timeout=60, env=clean_installed_subprocess_env(), check=False,
    )


def _brain(module: str, *args: str) -> str:
    done = _run(module, *args)
    assert done.returncode == 0, (module, args, done.stdout, done.stderr)
    return done.stdout


def _server(app: Path, harness: str) -> list[str]:
    """The MCP server command a harness reads from its own configuration in the checkout."""
    if harness == "claude-code":
        entry = json.loads((app / ".mcp.json").read_text("utf-8"))["mcpServers"]["super-brain"]
    else:
        entry = tomllib.loads((app / ".codex" / "config.toml").read_text("utf-8"))["mcp_servers"]["super-brain"]
    return [entry["command"], *entry["args"]]


def _hook(app: Path, harness: str, session: str, *, sent: str | None = None) -> None:
    """One tool result, sent to the hook command a harness reads from its own configuration in the checkout."""
    path = app / (".claude/settings.local.json" if harness == "claude-code" else ".codex/hooks.json")
    handler = json.loads(path.read_text("utf-8"))["hooks"]["PostToolUse"][0]["hooks"][0]
    if harness == "claude-code":
        command: Any = [handler["command"], *handler["args"]]
    else:
        command = handler["commandWindows"] if sys.platform == "win32" else shlex.split(handler["command"])
    body = {"session_id": session, "cwd": str(app), "hook_event_name": "PostToolUse", "tool_name": "Bash",
            "tool_use_id": f"call-{session}", "tool_input": {"command": "pytest"}, "tool_response": {"stdout": "ok"}}
    done = subprocess.run(command, input=sent or json.dumps(body), capture_output=True, text=True, encoding="utf-8",
                          timeout=60, cwd=app, env=clean_installed_subprocess_env(), check=False)
    assert done.returncode == 0, done.stderr


def _captured(base: Path) -> tuple[list[tuple[str, int]], int]:
    """What the store holds from the hooks, by harness, and how many events still wait in a queue."""
    # no private copy: the daemon writes, and a copy of the database and then of its log can miss a commit
    with closing(open_readonly(base / "data" / "store" / "brain.db")) as db:
        rows = db.execute("SELECT harness_id, count(*) FROM capture_events GROUP BY harness_id ORDER BY 1").fetchall()
    return [(str(name), int(count)) for name, count in rows], len(list((base / "cfg").rglob("*_event_*")))


def _queue_check(report: dict[str, Any]) -> list[tuple[str, str]]:
    return [(c["status"], c["reason"]) for c in report["checks"] if c["name"] == "sp2.capture_queue"]


def _hook_log_checks(cfg: Path, app: Path, server: list[str], operator: str) -> None:
    """A hook that fails says so in its log, and the owner is told without opening it; old logs go by themselves."""
    def reasons() -> list[tuple[str, str]]:
        report = json.loads(_brain("doctor_entry", "doctor", "--profile", operator, "--json"))["data"]
        return [(c["reason"], c["detail"]) for c in report["checks"] if c["name"] == "sp2.capture_hook_errors"]

    assert reasons() == [] and "sp2.capture_hook_errors" not in _deep_health(server, app)
    _hook(app, "codex", "a-session", sent="not json")
    (log,) = (cfg / "capture-logs").iterdir()  # the brain deleted the old one when it started
    assert "error.code=invalid_input" in log.read_text("utf-8")
    ((reason, detail),) = reasons()  # not the stored report of a moment ago
    assert reason == "capture_hook_failed" and "invalid_input=1" in detail
    assert "sp2.capture_hook_errors" in _deep_health(server, app)
    _hook(app, "codex", "a-session", sent="not json")
    assert "invalid_input=2" in reasons()[0][1]  # one more of the same kind is news too
    log.unlink()
    assert reasons() == [] and "sp2.capture_hook_errors" not in _deep_health(server, app)


def _age_the_queue(cfg: Path) -> None:
    for frame in cfg.rglob("*_event_*"):
        os.utime(frame, (time.time() - 3600,) * 2)


def _tool(server: list[str], name: str, arguments: dict[str, JsonValue], checkout: Path) -> dict[str, Any]:
    """One tool call to the MCP server, started as a harness starts it: no shell, and ``brain`` is not on PATH."""
    call = {"name": name, "arguments": {"schema_version": SCHEMA_VERSION, **arguments}}
    frames: list[dict[str, Any]] = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": call},
    ]
    done = subprocess.run(
        server,
        input="".join(json.dumps(frame) + "\n" for frame in frames), capture_output=True, text=True, encoding="utf-8",
        timeout=60, cwd=checkout, env={**clean_installed_subprocess_env(), "PATH": ""}, check=False,
    )
    replies = [json.loads(line) for line in done.stdout.splitlines()]
    result: dict[str, Any] = replies[-1]["result"]["structuredContent"]
    assert result.get("ok") is True, (result, done.stderr)
    data: dict[str, Any] = result["data"]
    return data


def _deep_health(server: list[str], app: Path) -> list[str]:
    data = _tool(server, "get_health", {"deep": True, "idempotency_key": f"deep-health-{time.time_ns()}"}, app)
    return [str(code) for code in data["degraded_codes"]]


def _deep_health_until(
    server: list[str], app: Path, base: Path, captured: tuple[list[tuple[str, int]], int]
) -> list[str]:
    """What the first session is told; on a busy machine the next session may deliver what the first left."""
    codes = _deep_health(server, app)
    for _ in range(3):
        if _captured(base) == captured:
            break
        _tool(server, "get_health", {"deep": False}, app)
    assert _captured(base) == captured
    return codes


def _keypair(folder: Path) -> tuple[Path, str]:
    keygen, key = find_ssh_keygen(), folder / "owner_key"
    if keygen is None:
        pytest.skip("ssh-keygen is not installed")
    subprocess.run([str(keygen), "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True, timeout=30)
    return key, key.with_suffix(".pub").read_text("ascii").strip()


def test_a_lesson_from_claude_code_reaches_codex_using_only_the_installed_commands(trusted_tmp: Path) -> None:
    os_ = os_adapters()
    folders = {name: trusted_tmp / name for name in ("cfg", "work", "keys")}
    for path in folders.values():
        path.mkdir()
        os_.permissions.secure_directory(path)
    app = folders["work"] / "app"
    _make_a_repo_on_a_second_drive(app)
    texts = {name: (app / name).read_bytes() for name in ("CLAUDE.md", "AGENTS.md")}
    key, public_key = _keypair(folders["keys"])
    init_file = folders["cfg"] / "init.json"
    init_file.write_bytes(canonical_json({
        "version": 1, "data_root": str(trusted_tmp / "data"), "config_dir": str(folders["cfg"]), "owner_id": OWNER,
        "machine_id": MACHINE, "signer": {"channel": "ssh_key", "public_key": public_key},
    }))
    os_.permissions.secure_file(init_file)
    _brain("init_entry", "init", "--config", str(init_file))
    where = ("--config", str(init_file), "--checkout", str(app), "--name", "app")
    claude, codex = (
        json.loads(_brain("connect_entry", "init", "--connect", harness, *where))["data"]
        for harness in ("claude-code", "codex")
    )
    operator = claude["operator_profile"]
    serve = InstalledServeProcess(
        [sys.executable, "-I", "-m", "superbrain.composition.owner_entry", "serve", "--config",
         str(folders["cfg"] / "daemon.json")],
        data_root=trusted_tmp / "data", cwd=trusted_tmp,
    )
    old_log = folders["cfg"] / "capture-logs" / f"codex-{'0' * 12}.log"
    old_log.parent.mkdir()
    old_log.write_text("phase=hook error.code=io_error time=2026-01-01T00:00:00.000Z\n", "utf-8")
    os.utime(old_log, (time.time() - 29 * 86400,) * 2)
    with serve:
        serve.wait_ready(30.0)
        for harness, profile, written in (("claude-code", claude, ".mcp.json"), ("codex", codex, ".codex/config.toml")):
            proposal = json.loads(_brain(
                "bootstrap_entry", "bootstrap", "--harness", harness, "--checkout", str(app), "--profile", operator,
                "--harness-profile", profile["harness_profile"],
            ))["proposal"]["proposal_id"]
            sign = (proposal, "--profile", operator, "--ssh-key", str(key))
            shown = json.loads(_brain("review_cli_entry", "review", "approve", *sign).splitlines()[0])
            signing = shown["signing"]
            assert {Path(item["root_path"]) for item in signing["target_files"]} == {app}  # which checkout it changes
            assert (signing["action"], signing["subject_id"]) == ("approve", shown["proposal"]["proposal_id"])
            assert not (app / written).exists()
            _brain("review_cli_entry", "apply", *sign)
            assert json.dumps(profile["harness_profile"])[1:-1] in (app / written).read_text("utf-8")
        _let_a_sandbox_write(app)  # Codex has worked here: both harnesses go on
        write, read = _server(app, "claude-code"), _server(app, "codex")
        for harness in ("claude-code", "codex"):
            _hook(app, harness, f"session-of-{harness}")
        assert _captured(trusted_tmp) == ([], 2)
        _hook_log_checks(folders["cfg"], app, read, operator)
        doctor = ("doctor", "--profile", operator, "--json")
        assert _queue_check(json.loads(_brain("doctor_entry", *doctor))["data"]) == []  # they have just arrived
        _age_the_queue(folders["cfg"])
        waiting = [("WARN", "capture_queue_not_delivered")]
        assert _queue_check(json.loads(_brain("doctor_entry", *doctor))["data"]) == waiting
        fixed = json.loads(_brain("doctor_entry", *doctor, "--fix"))["data"]
        assert _queue_check(fixed) == waiting  # the recheck after a repair looks there too
        assert _queue_check({"checks": fixed["fix"]["rechecked_checks"]}) == waiting
        # each harness delivers its own queue and no other, and deep health says what waits now, not at the last run
        assert "sp2.capture_queue" in _deep_health_until(read, app, trusted_tmp, ([("codex", 1)], 1))
        _deep_health_until(write, app, trusted_tmp, ([("claude-code", 1), ("codex", 1)], 0))
        assert "sp2.capture_queue" not in _deep_health(read, app)
        after = json.loads(_brain("doctor_entry", *doctor))["data"]
        assert _queue_check(after) == []
        # the report above that said how long the events waited lies in the store now, and holds no secret
        assert [c["status"] for c in after["checks"] if c["name"] == "privacy.rescan"] == ["PASS"]
        # a report stored a moment ago is shown again, and says so; the owner can ask for a new scan
        again = json.loads(_brain("doctor_entry", *doctor))["data"]
        assert (again["reused"], again["scan_finished_at"]) == (True, after["scan_finished_at"])
        shown_again = _brain("doctor_entry", *doctor[:-1]).splitlines()
        finished = f"Scan finished at: {after['scan_finished_at']}"
        assert f"{finished} (stored report; add --rescan to scan again)" in shown_again
        scan = json.loads(_brain("doctor_entry", *doctor, "--rescan"))["data"]
        assert scan["reused"] is False and scan["scan_finished_at"] > after["scan_finished_at"]
        assert scan["doctor_run_id"] != after["doctor_run_id"]
        fresh_text = _brain("doctor_entry", *doctor[:-1], "--rescan")
        assert "\nScan finished at: " in fresh_text and "stored report" not in fresh_text
        assert json.loads(_brain("doctor_entry", *doctor, "--fix", "--rescan"))["ok"] is True  # it checks by itself
        assert _run("doctor_entry", *doctor, "--rescan", "--rescan").returncode == 2
        work = {"mode": "work", "description": "Fix the hashing of the JSON body"}
        task = _tool(write, "prepare_task", {**work, "idempotency_key": "connect-write-0001"}, app)
        lesson_id = _tool(write, "submit_episode", {
            "task_id": task["task_id"], "session_id": "session-one", "evidence": [],
            "idempotency_key": "connect-episode-0001",
            "candidate_lesson": {
                "title": "Hash the canonical JSON", "content": "Hash the canonical JSON body, never the raw text.",
                "conditions": ["JSON hashing"],
            },
        }, app)["candidate_lesson_id"]
        [unsigned_one] = _tool(read, "prepare_task", {**work, "idempotency_key": "connect-read-0001"}, app)["lessons"]
        assert unsigned_one["id"] == lesson_id and "not checked by anyone" in unsigned_one["summary"]

        confirm = ("lesson", "confirm", lesson_id, "--profile", operator, "--ssh-key")
        stranger, _ = _keypair(folders["cfg"])
        refused = _run("lesson_entry", *confirm, str(stranger))
        assert (refused.returncode, refused.stderr.split()[0]) == (1, "unauthenticated")
        unsigned = folders["cfg"] / "no_private_half"
        unsigned.with_suffix(".pub").write_text(public_key, "ascii")
        refused = _run("lesson_entry", *confirm, str(unsigned))
        assert (refused.returncode, "never the raw text" in refused.stdout) == (1, True)  # shown before it is signed
        _brain("lesson_entry", *confirm, str(key))
        served = _tool(read, "prepare_task", {**work, "idempotency_key": "connect-read-0002"}, app)["lessons"]
        assert [item["id"] for item in served] == [lesson_id] and "not checked" not in served[0]["summary"]
        _hook(app, "codex", "last-session")
        _age_the_queue(folders["cfg"])
        _brain("review_cli_entry", "rollback", *sign)  # and the owner can still change the configuration
        assert not (app / ".codex" / "config.toml").exists() and (app / ".mcp.json").exists()
        assert (app / "AGENTS.md").read_bytes() == texts["AGENTS.md"]
        assert (app / "CLAUDE.md").read_bytes().startswith(texts["CLAUDE.md"])
    assert _queue_check(json.loads(_brain("doctor_entry", *doctor, "--offline"))["data"]) == waiting
