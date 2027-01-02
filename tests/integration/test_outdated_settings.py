"""SP6 step 5: the brain tells which harness settings an older version wrote, and proposes the update on request."""

from __future__ import annotations

import json
import logging
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from superbrain.adapters.harness_config import bootstrap_templates
from superbrain.adapters.harness_config._common import digest_json_value
from superbrain.application import bootstrap as application_bootstrap
from superbrain.application.bootstrap_status import BootstrapInstallation, assess_bootstraps
from superbrain.cli.main import main as brain
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.harnesses import CONNECTABLE_HARNESSES, HarnessId
from superbrain.core.proposals import ChangeProposal, ProposalStatus
from tests.adapters.test_native_hook_config_schema import _legacy_object
from tests.integration.test_i3_4_restore_regressions import _daemon
from tests.integration.test_i3_rereview_bootstrap_and_handoff import MACHINE, OWNER, _Ctx, _open_ctx, _ws_dict
from tests.support.inc2_transport import register_workspace_direct
from tests.support.kernel_auth import seed_principal_and_credential

Harness = HarnessId
HARNESSES = CONNECTABLE_HARNESSES
GUIDANCE = {
    "claude-code": "CLAUDE.md", "codex": "AGENTS.md",
    "opencode": ".opencode/super-brain.md", "antigravity": ".agents/rules/super-brain.md",
}
MCP = {
    "claude-code": ".mcp.json", "codex": ".codex/config.toml",
    "opencode": ".opencode/opencode.json", "antigravity": ".agents/mcp_config.json",
}


@dataclass
class Desk:
    ctx: _Ctx
    checkout: Path
    profiles: dict[str, Path]

    def propose(self, harness: Harness) -> ChangeProposal:
        return self.ctx.propose(harness, self.checkout, self.profiles[harness])

    def install(self, harness: Harness) -> str:
        proposal = self.propose(harness)
        self.ctx.apply(proposal.proposal_id)
        return proposal.proposal_id

    def installations(self, **given: Any) -> dict[str, BootstrapInstallation]:
        svc = self.ctx.svc
        if "proposals" not in given:
            given["proposals"] = svc.list_proposals_by_apply()
        kw: dict[str, Any] = {"owner_id": OWNER, "read_payload": svc.read_payload, "planner": self.ctx.planner, **given}
        return {i.harness_id: i for i in assess_bootstraps(kw.pop("proposals"), **kw)}

    def states(self) -> dict[str, str]:
        return {harness: i.state for harness, i in self.installations().items()}


def _desk(ctx: _Ctx, checkout: Path) -> Desk:
    ctx.mk(checkout, checkout / ".codex", checkout / ".codex" / "rules", checkout / ".claude")
    name = checkout.name.replace(" ", "-")
    _, workspace, _, profile = ctx.setup("claude-code", checkout, name, name)
    profiles = {"claude-code": profile}
    for harness in HARNESSES[1:]:
        seeded = seed_principal_and_credential(ctx.rt.policy, owner_id=OWNER, harness_id=harness, machine_id=MACHINE)
        register_workspace_direct(
            ctx.rt, ctx.clock, seeded.principal, alias=name, checkout_dir=checkout,
            remote=f"https://github.example/dan/{name}.git",
        )
        key = ctx.cfg_dir / f"{name}-{harness}.cred"
        key.write_text(f"{seeded.token}\n", encoding="ascii")
        ctx.os_.permissions.secure_file(key)
        profiles[harness] = ctx.profile(f"{name}-{harness}.profile.json", key, _ws_dict(workspace))
    return Desk(ctx, checkout, profiles)


@pytest.fixture
def desk(trusted_tmp: Path) -> Iterator[Desk]:
    with _open_ctx(trusted_tmp / "the store", "s") as ctx:
        yield _desk(ctx, trusted_tmp / "my app")


@contextmanager
def older_brain() -> Iterator[None]:
    """What an older version wrote: another text in the managed block."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(bootstrap_templates, "LAYER1_RULE_TEXT", "older rules")
        yield


@pytest.mark.parametrize("harness", HARNESSES)
def test_a_clean_install_is_current_and_a_new_template_makes_it_outdated_until_applied(
    desk: Desk, harness: Harness
) -> None:
    assert desk.states() == {}
    with older_brain():
        first = desk.propose(harness)
        assert desk.states() == {}  # nothing was applied yet
        desk.ctx.apply(first.proposal_id)
        assert desk.states() == {harness: "current"}
    found = desk.installations()[harness]
    assert (found.state, found.changed, found.waiting) == ("outdated", (GUIDANCE[harness],), ())
    assert (found.checkout_root, found.profile_path) == (str(desk.checkout), str(desk.profiles[harness]))
    update = desk.propose(harness)
    assert desk.installations()[harness].waiting == (update.proposal_id,)
    desk.ctx.apply(update.proposal_id)
    assert desk.states() == {harness: "current"}
    desk.ctx.rollback(update.proposal_id)
    assert desk.states() == {harness: "outdated"}
    desk.ctx.rollback(first.proposal_id)
    assert desk.states() == {}


def test_each_harness_of_one_checkout_is_judged_by_its_own_files(desk: Desk) -> None:
    with older_brain():
        desk.install("codex")
    desk.install("claude-code")
    assert desk.states() == {"claude-code": "current", "codex": "outdated"}
    desk.install("codex")
    assert set(desk.states().values()) == {"current"}


@pytest.mark.parametrize("harness", HARNESSES)
def test_the_answer_needs_neither_the_checkout_nor_the_profile(
    desk: Desk, harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk.install(harness)
    guidance = desk.checkout / GUIDANCE[harness]
    guidance.write_bytes(b"# mine\r\n" + guidance.read_bytes() + b"more of mine\n")
    desk.profiles[harness].unlink()

    def no_disk(*_: object, **__: object) -> None:
        raise AssertionError("the disk was read")

    monkeypatch.setattr(bootstrap_templates, "_read_existing", no_disk)
    monkeypatch.setattr(bootstrap_templates, "_check_chain_no_links", no_disk)
    proposals = desk.ctx.svc.list_proposals_by_apply()
    payloads = {
        t.replacement_digest: desk.ctx.svc.read_payload(t.replacement_digest)
        for p in proposals for t in p.targets if t.replacement_digest is not None
    }
    with monkeypatch.context() as mp:
        for name in ("stat", "lstat", "open", "scandir"):
            mp.setattr(os, name, no_disk)
        found = desk.installations(proposals=proposals, read_payload=payloads.__getitem__)
    assert found[harness].state == "current"
    assert desk.states() == {harness: "current"}


def test_an_update_from_the_old_hook_name_ends_current(desk: Desk) -> None:
    """The records of the old part stay in the store under their old name."""
    plan = desk.ctx.planner.plan_bootstrap

    def old_plan(**given: Any) -> Any:
        spec = plan(**given)
        *others, settings = spec.targets
        ask = json.loads(settings.preview_text)["permissions"]["ask"]
        legacy = _legacy_object(given["checkout_root"], given["profile_path"])
        text = json.dumps({"permissions": {"ask": ask}, "hooks": {"PreToolUse": legacy}})
        old = replace(
            settings, slice_id="permissions.ask,hooks.PreToolUse", preview_text=text,
            slice_digest=digest_json_value({"permissions.ask": ask, "hooks.PreToolUse": legacy}),
        )
        return replace(spec, targets=(*others, old))

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(desk.ctx.planner, "plan_bootstrap", old_plan)
        desk.install("claude-code")
    assert desk.installations()["claude-code"].changed == (".claude/settings.local.json",)
    desk.install("claude-code")
    assert desk.states() == {"claude-code": "current"}


@pytest.mark.parametrize("harness", HARNESSES)
def test_an_interrupted_change_is_unfinished_even_if_nothing_was_ever_installed(
    desk: Desk, harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    pub = cast(Any, desk.ctx.os_.publisher)
    publish, calls = pub.publish_no_replace, [0]

    def fail_second(staged: Path, target: Path) -> None:
        calls[0] += 1
        if calls[0] == 2:
            raise BrainError(ErrorCode.IO_ERROR, "interrupted")
        publish(staged, target)

    proposal = desk.propose(harness)
    with monkeypatch.context() as mp:
        mp.setattr(pub, "publish_no_replace", fail_second)
        with pytest.raises(BrainError):
            desk.ctx.apply(proposal.proposal_id)
    assert desk.ctx.svc.get_proposal(proposal.proposal_id).status is ProposalStatus.PARTIALLY_APPLIED
    assert desk.states() == {harness: "unfinished"}


def test_the_newest_change_decides(desk: Desk) -> None:
    """A clean bootstrap after a broken one shows that the owner cleaned up; a broken one after a clean one counts."""
    first, second = desk.install("codex"), desk.install("codex")
    one, two = (desk.ctx.svc.get_proposal(p) for p in (first, second))
    for status in (ProposalStatus.APPLYING, ProposalStatus.PARTIALLY_APPLIED, ProposalStatus.ROLLING_BACK,
                   ProposalStatus.RECOVERY_REQUIRED):
        for proposals, state in (
            ((replace(one, status=status), two), "current"), ((one, replace(two, status=status)), "unfinished"),
        ):
            assert desk.installations(proposals=proposals)["codex"].state == state, status
    for status in (ProposalStatus.PENDING, ProposalStatus.APPROVED, ProposalStatus.REJECTED,
                   ProposalStatus.ROLLED_BACK):
        assert desk.installations(proposals=(one, replace(two, status=status)))["codex"].state == "current"
        assert desk.installations(proposals=(replace(one, status=status),)) == {}
    assert desk.installations(owner_id="someone-else") == {}


def _json_args(args: object) -> bytes:
    return json.dumps({"mcpServers": {"super-brain": {"command": "x", "args": args}}}).encode()


def _toml_args(args: object) -> bytes:
    return f"[mcp_servers.super-brain]\ncommand = 'x'\nargs = {json.dumps(args)}\n".encode()


def _opencode_args(args: object) -> bytes:
    return json.dumps({"mcp": {"servers": {"super-brain": {"type": "local", "command": args}}}}).encode()


@pytest.mark.parametrize(("harness", "write"), [
    ("claude-code", _json_args), ("codex", _toml_args), ("opencode", _opencode_args), ("antigravity", _json_args),
])
def test_the_profile_is_read_from_what_was_signed_or_the_answer_is_unknown(
    desk: Desk, harness: Harness, write: Callable[[object], bytes]
) -> None:
    desk.install(harness)
    profile = str(desk.profiles[harness])
    signed = next(
        t.replacement_digest for t in desk.ctx.svc.list_proposals()[0].targets
        if t.normalized_rel_path == MCP[harness]
    )

    def found(payload: bytes | None) -> BootstrapInstallation:
        def read(digest: str) -> bytes:
            assert digest == signed
            if payload is None:
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, "gone")
            return payload

        return desk.installations(read_payload=read)[harness]

    old_form = found(write(["mcp", "--profile", profile]))
    assert (old_form.state, old_form.profile_path) == ("current", profile)  # " " in its name, and the older command
    for bad in (["mcp"], ["--profile"], ["--profile", profile, "--profile", profile], ["--profile", "p.json"],
                ["--profile", "" if harness == "codex" else 3], "--profile"):
        assert found(write(bad)).state == "unknown", bad
    for payload in (None, b"\xff", b"{", b"[]", b""):
        assert found(payload).state == "unknown", payload


def _run(capfd: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
    code = brain(list(args))
    out, err = capfd.readouterr()
    return code, out, err


def test_the_owner_is_told_and_one_command_proposes_the_updates(
    trusted_tmp: Path, capfd: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """Through a real daemon and the real command line."""
    from superbrain.adapters.os.daemon_config import read_daemon_config

    with _open_ctx(trusted_tmp / "live store", "live") as ctx:
        desks = [_desk(ctx, trusted_tmp / name) for name in ("one", "two")]
        with older_brain():
            desks[0].install("claude-code")
            desks[0].install("codex")
        desks[1].install("codex")
        operator = str(ctx.profile("cli.profile.json", ctx.rep.cli_credential_path))
        harness_key = str(desks[0].profiles["codex"])
        clock, os_, cfg_dir = ctx.clock, ctx.os_, ctx.cfg_dir
    guidance = desks[0].checkout / "AGENTS.md"
    guidance.write_text(guidance.read_text(encoding="utf-8").replace("older rules", "my own rules"), encoding="utf-8")
    beside = desks[1].checkout / "AGENTS.md"  # the owner's own words, outside the block: no drift in any report
    beside.write_text(beside.read_text(encoding="utf-8") + "\nmore of mine\n", encoding="utf-8")

    def drift(out: str) -> str:
        data = json.loads(out)["data"]
        (found,) = [c for c in data["checks"] if c["name"] == "harness.bootstrap_drift"]
        assert "more of mine" not in out
        return str(found["detail"])

    files = {p: p.read_bytes() for d in desks for p in d.checkout.rglob("*") if p.is_file()}
    cfg = read_daemon_config(cfg_dir / "daemon.json", os_)
    with _daemon(cfg, os_, clock, cast(Any, os_.monotonic)):
        assert [r.getMessage() for r in caplog.records if "older version" in r.getMessage()] == [
            "harness settings are of an older version (count=2): run `brain bootstrap --outdated --profile <operator "
            "profile>`"
        ]
        code, out, _ = _run(capfd, "doctor", "--profile", operator, "--json")
        report = json.loads(out)["data"]
        check = next(c for c in report["checks"] if c["name"] == "harness.settings_version")
        assert code == 0 and report["overall_status"] != "pass"
        assert (check["status"], check["reason"]) == ("WARN", "settings_outdated")
        assert str(desks[0].checkout) in check["detail"] and str(desks[1].checkout) not in check["detail"]
        named = f"1 drifted target file(s): AGENTS.md (content_drift) in {desks[0].checkout}"
        assert drift(out) == named
        _, out, _ = _run(capfd, "doctor", "--profile", operator, "--fix", "--json")
        assert named in out.replace("\\\\", "\\"), out

        code, out, _ = _run(capfd, "bootstrap", "--outdated", "--profile", operator, "--json")
        lines = {(x["harness"], x["checkout_root"]): x for x in json.loads(out)["data"]["installations"]}
        claude = lines["claude-code", str(desks[0].checkout)]
        assert code == 1 and len(lines) == 3  # the hand-edited block of Codex is refused, the other pair is served
        assert claude["proposal_id"]
        assert claude["reason"].startswith("bootstrap claude-code; brain update of CLAUDE.md; Python ")
        assert lines["codex", str(desks[0].checkout)]["error"] == "revision_conflict"
        assert lines["codex", str(desks[1].checkout)]["state"] == "current"

        code, out, _ = _run(capfd, "bootstrap", "--outdated", "--profile", operator)
        assert code == 1 and "no proposal, revision_conflict" in out and "up to date" in out
        assert f"  still waiting, made earlier: {claude['proposal_id']}" in out.splitlines()
        (printed,) = [x.strip() for x in out.splitlines() if x.strip().startswith("brain review show ")]
        if os.sep == "/":
            printed_words = shlex.split(printed)
            assert printed_words[-1] == operator and " " in operator
        else:
            assert printed.endswith(f"--profile '{operator}'")
        assert printed.split()[3] != claude["proposal_id"]  # a second proposal, not the first again
        assert {p: p.read_bytes() for d in desks for p in d.checkout.rglob("*") if p.is_file()} == files

        code, _, err = _run(capfd, "bootstrap", "--outdated", "--profile", harness_key)
        assert code == 1 and "identity_mismatch" in err.splitlines()

    _, out, _ = _run(capfd, "doctor", "--config", str(cfg_dir / "daemon.json"), "--json")
    assert drift(out) == named
    with _open_ctx_again(ctx) as desk_ctx:
        desk_ctx.apply(claude["proposal_id"])
    guidance.write_bytes(files[guidance])
    with _daemon(cfg, os_, clock, cast(Any, os_.monotonic)):
        _, out, _ = _run(capfd, "doctor", "--profile", operator, "--json")
        again = next(c for c in json.loads(out)["data"]["checks"] if c["name"] == "harness.settings_version")
        assert "claude-code" not in again["detail"] and "codex" in again["detail"]


@contextmanager
def _open_ctx_again(ctx: _Ctx) -> Iterator[_Ctx]:
    from superbrain.adapters.harness_config.merger import SharedConfigMergerAdapter
    from superbrain.application.review_apply import ReviewApplyService
    from superbrain.storage.proposals import PolicyApplyAuthority, StoreProposalAdapter
    from tests.support.inc2_fixture import reopen_kernel_job_runtime

    rt = reopen_kernel_job_runtime(ctx.data_root, ctx.rep.store_id, ctx.os_)
    try:
        adapter = StoreProposalAdapter(rt.store, ctx.os_)
        svc = ReviewApplyService(
            adapter, PolicyApplyAuthority(rt.policy), ctx.os_, data_root=ctx.data_root, home_dir=ctx.home,
            config_merger=SharedConfigMergerAdapter(),
        )
        yield replace(ctx, rt=rt, adapter=adapter, svc=svc)
    finally:
        rt.close()


def test_the_command_takes_only_the_operator_profile(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    profile = str(tmp_path / "missing.json")
    for args in (["--outdated"], ["--outdated", "--outdated", "--profile", profile], ["--outdated", "--profile", "p"],
                 ["--outdated", "--profile", profile, "--harness", "codex"], ["--profile", profile],
                 ["--outdated", "--profile", profile, "--json", "--json"]):
        assert _run(capfd, "bootstrap", *args)[0] == 2, args
    assert _run(capfd, "bootstrap", "--outdated", "--profile", profile)[0] == 1


def test_only_a_problem_changes_the_doctor_report() -> None:
    from superbrain.composition._doctor_bootstrap import with_bootstrap_status

    report: dict[str, Any] = {"overall_status": "pass", "checks": [{"name": "x"}], "remediations": ["y"]}

    def told(state: str, overall: str = "pass") -> dict[str, Any]:
        found = [{"harness": "codex", "checkout_root": "/r", "state": state}]
        return with_bootstrap_status(
            {**report, "overall_status": overall}, {"ok": True, "data": {"installations": cast(Any, found)}}
        )

    assert told("current") == told("unfinished") == report
    for state, reason in (("outdated", "settings_outdated"), ("unknown", "settings_version_unknown")):
        assert told(state)["overall_status"] == "warn" and told(state, "fail")["overall_status"] == "fail"
        assert told(state)["checks"][0] == {"name": "x"} and told(state)["checks"][1]["reason"] == reason
        assert told(state)["remediations"][0] == "y" and len(told(state)["remediations"]) == 2
    assert with_bootstrap_status(report, {"ok": False})["overall_status"] == "warn"
    many = [{"harness": "codex", "checkout_root": f"/{'r' * 60}{n}", "state": "outdated"} for n in range(20)]
    detail = with_bootstrap_status(report, {"ok": True, "data": {"installations": cast(Any, many)}})["checks"]
    text = cast(Any, detail)[1]["detail"]
    assert text.startswith("20 not up to date: ") and len(text) < 600
    running: dict[str, Any] = {"status": "running", "job_id": "j"}
    assert with_bootstrap_status(running, {"ok": False}) == running


def test_a_clock_set_back_does_not_hide_the_newest_change(desk: Desk) -> None:
    with older_brain():
        desk.install("codex")
    desk.ctx.clock.advance(timedelta(minutes=-5))
    desk.install("codex")
    assert desk.states() == {"codex": "current"}


def test_doctor_keeps_its_report_when_the_second_question_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from superbrain.adapters.os import daemon_config
    from superbrain.cli_api import loopback
    from superbrain.composition import _operator_client, doctor_entry

    report: dict[str, Any] = {
        "overall_status": "fail", "checks": [{"name": "x", "status": "FAIL"}], "remediations": ["y"], "store_id": "s",
    }

    def call(_target: object, _token: str, path: str, _body: object, **_: object) -> dict[str, Any]:
        if path != "/v2/operator/doctor/report":
            raise BrainError(ErrorCode.DAEMON_UNAVAILABLE, "gone")
        return {"ok": True, "data": report}

    monkeypatch.setattr(loopback, "LoopbackTarget", lambda **_: "target")
    for name in ("read_client_ca", "read_client_credential", "read_client_endpoint"):
        monkeypatch.setattr(daemon_config, name, lambda *_: "x")
    monkeypatch.setattr(_operator_client, "call_operator_target", call)
    parsed = doctor_entry._parse_args(["doctor", "--profile", str(tmp_path / "p.json")])
    assert parsed is not None

    def ask() -> dict[str, Any]:
        return doctor_entry._call_online_doctor(
            parsed, adapters=cast(Any, None), endpoint_path=tmp_path, expected_store_id="s", resolved_checkout=None,
            ca_path=tmp_path, cred_path=tmp_path, leaf_sha256="0" * 64,
        )

    told = ask()
    first, added, lock = cast(Any, told["checks"])
    assert (lock["name"], lock["status"], lock["reason"]) == ("storage.recovery_lock", "WARN", "recovery_lock_unknown")
    assert (told["overall_status"], told["store_id"], first) == ("fail", "s", {"name": "x", "status": "FAIL"})
    report["overall_status"] = "pass"
    assert ask()["overall_status"] == "warn"
    assert added["reason"] == "settings_version_unknown" and cast(Any, told["remediations"])[0] == "y"


@pytest.mark.parametrize("broken_store", [False, True])
def test_a_notice_that_cannot_be_made_or_logged_never_stops_serve(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, broken_store: bool
) -> None:
    from superbrain.composition import _bootstrap_wiring as wiring

    with older_brain():
        desk.install("codex")
    if broken_store:
        monkeypatch.setattr(desk.ctx.adapter, "list_proposals_by_apply", lambda: 1 / 0)
    tried: list[str] = []

    class Broken(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            tried.append(record.getMessage())
            raise OSError("no space left")

    handler = Broken()
    wiring._LOGGER.addHandler(handler)
    try:
        wiring.log_outdated_bootstraps(desk.ctx.svc)
    finally:
        wiring._LOGGER.removeHandler(handler)
    assert len(tried) == 1 and ("code=internal" in tried[0]) is broken_store


def test_waiting_proposals_are_named_whatever_became_of_the_new_one() -> None:
    from superbrain.composition.bootstrap_entry import _describe

    pair: dict[str, Any] = {"harness": "codex", "checkout_root": "/r", "waiting": ["p1", "p2"]}
    for rest in ({"state": "outdated", "error": "revision_conflict"}, {"state": "outdated", "proposal_id": "p3",
                 "reason": "r"}, {"state": "current"}, {"state": "unknown"}, {"state": "unfinished"}):
        assert _describe({**pair, **rest}, Path("/p")).endswith("still waiting, made earlier: p1, p2\n"), rest


LITERAL_PATHS = (
    r"C:\plain\op.json", r"C:\my dir\op.json", r"C:\my $HOME\op.json", r"C:\%OS%\op.json", r"C:\a`b$(1)\op.json",
    r"C:\a{b};c&d,e\op.json", r"C:\it's\op.json", "C:\\it\u2019s\\\u0110an\\op.json", "\\\\host\\my share\\op.json",
)


def test_a_printed_profile_path_is_one_literal_word() -> None:
    from superbrain.composition.bootstrap_entry import _quoted

    assert _quoted(cast(Any, LITERAL_PATHS[0]), windows=True) == LITERAL_PATHS[0]
    assert _quoted(cast(Any, r"C:\my $x's"), windows=True) == r"'C:\my $x''s'"
    for path in ("/a b/$HOME", "/it's", "/a`b"):
        assert shlex.split(_quoted(cast(Any, path), windows=False)) == [path]


@pytest.mark.skipif(sys.platform != "win32", reason="needs PowerShell")
def test_powershell_passes_the_printed_path_unchanged(tmp_path: Path) -> None:
    from superbrain.composition.bootstrap_entry import _quoted

    show = tmp_path / "show.py"
    show.write_text("import json, sys\nprint(json.dumps(sys.argv[1:]))\n", encoding="ascii")
    script = tmp_path / "pasted.ps1"
    words = " ".join(_quoted(Path(p)) for p in LITERAL_PATHS)
    script.write_text(f"& {_quoted(Path(sys.executable))} {_quoted(show)} {words}\n", encoding="utf-8-sig")
    done = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)], capture_output=True,
        check=True, timeout=60,
    )
    assert json.loads(done.stdout) == list(LITERAL_PATHS)


def _drifted(desk: Desk) -> dict[str, str]:
    from superbrain.adapters.harness_config.merger import SharedConfigMergerAdapter
    from superbrain.storage._doctor_reader import read_doctor_snapshot

    snap = read_doctor_snapshot(
        desk.ctx.data_root, desk.ctx.os_, checkout_root=desk.checkout, config_merger=SharedConfigMergerAdapter()
    )
    return {d.rel_path: d.reason for d in snap.bootstrap_drifts}


def _add_mine(path: Path) -> None:
    """What the owner, or the tool on their word, writes beside the brain's part."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        text = json.dumps({**json.loads(text), "mine": {"theme": "dark"}}, indent=4)
    elif path.suffix == ".toml":
        text += '\n[mcp_servers.super-brain.tools.prepare_task]\napproval_mode = "approve"\n\n[mine]\ntheme = "dark"\n'
    else:
        text = f"# mine\n\n{text}\nmore of mine\n"
    path.write_text(text, encoding="utf-8")


WHOLE_FILES = {
    "claude-code": set[str](), "codex": {".codex/rules/super-brain-layer2.rules"},
    "opencode": {".opencode/super-brain.md", ".opencode/plugins/super-brain.js"},
    "antigravity": {".agents/rules/super-brain.md"},
}


@pytest.mark.parametrize("harness", HARNESSES)
def test_doctor_and_the_update_command_agree_on_what_the_owner_wrote_beside_the_brain(
    desk: Desk, harness: Harness
) -> None:
    """F215: only the brain's part counts. A file that is the brain's alone has no other part."""
    proposal = desk.ctx.svc.get_proposal(desk.install(harness))
    assert _drifted(desk) == {}
    for target in proposal.targets:
        _add_mine(desk.checkout / target.normalized_rel_path)
    assert _drifted(desk) == dict.fromkeys(WHOLE_FILES[harness], "content_drift")
    assert desk.states() == {harness: "current"}


@pytest.mark.parametrize("harness", HARNESSES)
def test_doctor_names_each_file_whose_managed_part_was_changed_or_lost(desk: Desk, harness: Harness) -> None:
    """F138."""
    from superbrain.application._doctor_checks import drift_detail
    from superbrain.ports.doctor import DoctorBootstrapDrift

    proposal = desk.ctx.svc.get_proposal(desk.install(harness))
    profile = desk.profiles[harness].name
    for target in proposal.targets:
        path, rel = desk.checkout / target.normalized_rel_path, target.normalized_rel_path
        before = path.read_bytes()
        changed = before.replace(profile.encode(), b"other.json")
        if changed == before:
            changed = before.replace(b"brain", b"brian")
        assert changed != before
        for content in (changed, b"\xff\xfe", b"", before + b"x" * 1_048_576):
            path.write_bytes(content)
            assert _drifted(desk) == {rel: "content_drift"}, content[:40]
        path.unlink()
        assert _drifted(desk) == {rel: "target_missing"}
        path.write_bytes(before)
    found = [
        DoctorBootstrapDrift("p", root, rel, "content_drift", None, None)
        for root, rel in (("/one", "AGENTS.md"), ("/two", "CLAUDE.md"), ("/one", ".codex/hooks.json"))
    ]
    assert drift_detail(found) == (
        "3 drifted target file(s): AGENTS.md (content_drift), .codex/hooks.json (content_drift) in /one; "
        "CLAUDE.md (content_drift) in /two"
    )
    many = [replace(found[0], target_root=f"/a/rather/long/way/to/checkout-{n}") for n in range(33)]
    line = drift_detail(many)
    assert len(line) <= 512 and line.startswith("33 drifted target file(s): ")
    assert line.endswith(f"; {33 - line.count('AGENTS.md')} more not named here")


@pytest.mark.parametrize("harness", HARNESSES)
def test_doctor_looks_at_the_bootstrap_that_was_applied_last(desk: Desk, harness: Harness) -> None:
    """Not at the one that was made last: the clock may be set back, and an old proposal may be applied late."""
    with older_brain():
        desk.install(harness)
    desk.ctx.clock.advance(timedelta(minutes=-5))
    desk.install(harness)
    assert (_drifted(desk), desk.states()) == ({}, {harness: "current"})


def test_two_spellings_of_one_checkout_are_one_installation(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    """An older brain took the path as it was typed; updating the last of the two leaves nothing outdated."""
    with older_brain():
        old = desk.ctx.svc.get_proposal(desk.install("codex"))
    new = desk.ctx.svc.get_proposal(desk.install("codex"))

    def typed(proposal: ChangeProposal, root: str) -> ChangeProposal:
        return replace(proposal, targets=tuple(replace(t, target_root=root) for t in proposal.targets))

    def found(*proposals: ChangeProposal) -> list[tuple[str, str, tuple[str, ...]]]:
        made = assess_bootstraps(
            proposals, owner_id=OWNER, read_payload=desk.ctx.svc.read_payload, planner=desk.ctx.planner)
        return [(i.checkout_root, i.state, i.waiting) for i in made]

    here = str(desk.checkout)
    there = here.swapcase()
    waits = typed(replace(new, proposal_id="p-waits", status=ProposalStatus.PENDING), there)
    monkeypatch.setattr(os.path, "normcase", str.lower)
    assert found(typed(old, there), new, waits) == [(here, "current", ("p-waits",))]
    monkeypatch.setattr(os.path, "normcase", str)
    assert len(found(typed(old, there), new)) == 2


def _queue(proposal: ChangeProposal, desk: Desk, harness: Harness) -> set[str]:
    """Every spelling of the queue folder in what the brain would write."""
    texts = [desk.ctx.svc.read_payload(t.replacement_digest).decode() for t in proposal.targets if t.replacement_digest]
    return set(re.findall(rf"capture-outbox[\\\\/]+({harness}-[0-9a-f]+)", "".join(texts)))


@pytest.mark.skipif(sys.platform != "win32", reason="needs a file system that ignores case")
@pytest.mark.parametrize("harness", HARNESSES)
@pytest.mark.parametrize("rolled_back", [False, True])
def test_another_spelling_of_the_checkout_keeps_the_queue_of_the_hooks(
    desk: Desk, harness: Harness, rolled_back: bool
) -> None:
    """F130: a queue of its own would count from 1 again, and the store refuses numbers it already has."""
    right, wrong = desk.checkout, Path(str(desk.checkout).swapcase())
    fresh = desk.ctx.propose(harness, wrong, desk.profiles[harness])
    assert {t.target_root for t in fresh.targets} == {str(right)}
    for first, later in ((right, wrong), (wrong, right)):
        with pytest.MonkeyPatch.context() as mp:  # what an older version did: take the path as it was typed
            mp.setattr(application_bootstrap, "_first_spelling", lambda *_, typed=first: typed)
            old = desk.ctx.propose(harness, first, desk.profiles[harness])
            desk.ctx.apply(old.proposal_id)
        assert len(_queue(old, desk, harness)) == 1
        if rolled_back:
            desk.ctx.rollback(old.proposal_id)
        again = desk.ctx.propose(harness, later, desk.profiles[harness])
        assert {t.target_root for t in again.targets} == {str(first)}
        assert _queue(again, desk, harness) == _queue(old, desk, harness)
        if not rolled_back:
            assert desk.states() == {harness: "current"}
            desk.ctx.rollback(old.proposal_id)


def test_the_last_bootstrap_of_this_harness_in_this_checkout_gives_the_spelling() -> None:
    """The same rule where the file system tells the two spellings apart."""
    proposals: list[Any] = []

    def signed(root: str, *, rel: str = ".mcp.json", status: Any = ProposalStatus.APPLIED, owner: str = OWNER) -> None:
        proposals.append(SimpleNamespace(
            owner_id=owner, kind="bootstrap", status=status,
            targets=(SimpleNamespace(target_root=root, normalized_rel_path=rel),),
        ))

    def identity(path: Path) -> str:
        if "gone" in path.parts:
            raise BrainError(ErrorCode.IO_ERROR, "no such drive")
        return str(path).casefold()

    def spelling(harness: str = "claude-code") -> str:
        return str(application_bootstrap._first_spelling(
            cast(Any, SimpleNamespace(list_proposals_by_apply=lambda: tuple(proposals))),
            cast(Any, SimpleNamespace(physical=SimpleNamespace(stat_physical_identity=identity))),
            OWNER, harness, Path("/Work/App"),
        ))

    assert spelling() == str(Path("/Work/App"))
    signed("/work/app")
    signed("/WORK/APP", rel=".codex/config.toml")
    signed("/work/other")
    signed("/gone/app")
    signed("/WORK/app", status=ProposalStatus.REJECTED)
    signed("/WORK/app", status=ProposalStatus.PENDING)
    signed("/WORK/app", owner="someone-else")
    assert (spelling(), spelling("codex")) == (str(Path("/work/app")), str(Path("/WORK/APP")))
    assert spelling("opencode") == str(Path("/Work/App"))
    signed("/work/APP", status=ProposalStatus.ROLLED_BACK)
    assert spelling() == str(Path("/work/app"))  # what is installed still writes to the first queue
    proposals[:] = proposals[-1:]
    assert spelling() == str(Path("/work/APP"))


@pytest.mark.parametrize("how", ["read", "look", "once"])
def test_settings_that_could_not_be_compared_are_not_called_unchanged(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    """Another program may hold the one file at that moment: no fault of the database, and no clean answer either."""
    from superbrain.application.doctor import inspect_doctor_snapshot
    from superbrain.storage._doctor_reader import StorageDoctorReader
    from superbrain.storage.cas import blob_path

    def report() -> dict[str, tuple[str, str]]:
        snapshot = StorageDoctorReader(desk.ctx.os_).read_snapshot(desk.ctx.data_root)
        return {one.name: (one.status, one.reason) for one in inspect_doctor_snapshot(snapshot).checks}

    desk.install("claude-code")
    assert report()["harness.bootstrap_drift"] == ("PASS", "ok")
    with desk.ctx.rt.store.transaction() as tx:
        [(digest,)] = tx.db.execute("SELECT payload_digest FROM p_proposals_proposals").fetchall()
    cas = desk.ctx.rt.store.root.cas_dir
    closed = cas if how == "once" else blob_path(cas, str(digest))
    times = [1 if how == "once" else 1000]
    target: Any = Path if how == "read" else os
    name = "read_bytes" if how == "read" else "lstat"
    real = getattr(target, name)

    def refuse(path: Any, *args: Any, **kwargs: Any) -> Any:
        if Path(path) == closed and times[0]:
            times[0] -= 1
            raise PermissionError(13, "denied")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(target, name, refuse)
    found = report()
    assert found["harness.bootstrap_drift"] == found["storage.cas_sample"] == ("WARN", "files_not_readable")
    assert found["storage.sqlite_integrity"] == ("PASS", "ok")
