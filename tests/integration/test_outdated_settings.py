"""SP6 step 5: the brain tells which harness settings an older version wrote, and proposes the update on request."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, cast

import pytest

from superbrain.adapters.harness_config import bootstrap_templates
from superbrain.adapters.harness_config._common import digest_json_value
from superbrain.application.bootstrap_status import BootstrapInstallation, assess_bootstraps
from superbrain.cli.main import main as brain
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import ChangeProposal, ProposalStatus
from tests.adapters.test_native_hook_config_schema import _legacy_object
from tests.integration.test_i3_4_restore_regressions import _daemon
from tests.integration.test_i3_rereview_bootstrap_and_handoff import MACHINE, OWNER, _Ctx, _open_ctx, _ws_dict
from tests.support.inc2_transport import register_workspace_direct
from tests.support.kernel_auth import seed_principal_and_credential

Harness = Literal["claude-code", "codex"]
HARNESSES: tuple[Harness, ...] = ("claude-code", "codex")
GUIDANCE = {"claude-code": "CLAUDE.md", "codex": "AGENTS.md"}
MCP = {"claude-code": ".mcp.json", "codex": ".codex/config.toml"}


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
        kw: dict[str, Any] = {"owner_id": OWNER, "read_payload": svc.read_payload, "planner": self.ctx.planner, **given}
        return {i.harness_id: i for i in assess_bootstraps(kw.pop("proposals", svc.list_proposals()), **kw)}

    def states(self) -> dict[str, str]:
        return {harness: i.state for harness, i in self.installations().items()}


def _desk(ctx: _Ctx, checkout: Path) -> Desk:
    ctx.mk(checkout, checkout / ".codex", checkout / ".codex" / "rules", checkout / ".claude")
    name = checkout.name.replace(" ", "-")
    _, workspace, _, profile = ctx.setup("claude-code", checkout, name, name)
    codex = seed_principal_and_credential(ctx.rt.policy, owner_id=OWNER, harness_id="codex", machine_id=MACHINE)
    register_workspace_direct(
        ctx.rt, ctx.clock, codex.principal, alias=name, checkout_dir=checkout,
        remote=f"https://github.example/dan/{name}.git",
    )
    key = ctx.cfg_dir / f"{name}-codex.cred"
    key.write_text(f"{codex.token}\n", encoding="ascii")
    ctx.os_.permissions.secure_file(key)
    return Desk(ctx, checkout, {
        "claude-code": profile, "codex": ctx.profile(f"{name}-codex.profile.json", key, _ws_dict(workspace)),
    })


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


@pytest.mark.parametrize(("harness", "write"), [("claude-code", _json_args), ("codex", _toml_args)])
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
                ["--profile", 3 if harness == "claude-code" else ""], "--profile"):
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

    with _open_ctx(trusted_tmp / "live", "live") as ctx:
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

        code, out, _ = _run(capfd, "bootstrap", "--outdated", "--profile", operator, "--json")
        lines = {(x["harness"], x["checkout_root"]): x for x in json.loads(out)["data"]["installations"]}
        claude = lines["claude-code", str(desks[0].checkout)]
        assert code == 1 and len(lines) == 3  # the hand-edited block of Codex is refused, the other pair is served
        assert claude["proposal_id"]
        assert claude["reason"].startswith("bootstrap claude-code; brain update of CLAUDE.md; Python ")
        assert lines["codex", str(desks[0].checkout)]["error"] == "revision_conflict"
        assert lines["codex", str(desks[1].checkout)]["state"] == "current"

        code, out, _ = _run(capfd, "bootstrap", "--outdated", "--profile", operator)
        assert code == 1 and claude["proposal_id"] in out and "no proposal, revision_conflict" in out
        assert "up to date" in out and "brain apply " in out
        assert {p: p.read_bytes() for p in files} == files

        code, _, err = _run(capfd, "bootstrap", "--outdated", "--profile", harness_key)
        assert code == 1 and err.strip().endswith("identity_mismatch")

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
