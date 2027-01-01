"""D3 checkout-scoped bootstrap plan templates for every tool the brain connects to (spec 11.3, D3, I3-2)."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import stat
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from superbrain.core._kernel_approval import RiskResource
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.proposals import ManagedFormat
from superbrain.ports.bootstrap import BootstrapPlannerPort, BootstrapPlanSpec, BootstrapTargetSpec

__all__ = [
    "AUTHORITY_ASK_COMMANDS",
    "AdapterBootstrapPlanner",
    "CODEX_LAYER2_RULES_FILENAME",
    "HANDOFF_RULE_TEXT",
    "HANDOFF_UPDATE_MOMENTS",
    "HandoffTakeoverEditDecision",
    "LAYER1_RULE_TEXT",
    "SKILL_LOOP_RULE_TEXT",
    "build_capture_hook_command",
    "codex_layer2_rules_text",
    "evaluate_takeover_edit_gate",
    "managed_hook_events",
    "plan_antigravity_bootstrap",
    "plan_claude_bootstrap",
    "plan_codex_bootstrap",
    "plan_opencode_bootstrap",
]

LAYER1_RULE_TEXT = (
    "Không tự duyệt, không thay người dùng chạy lệnh phê duyệt hoặc thay đổi signer/policy/restore. "
    "Mọi hành động review/apply/rollback/signer/policy/credential/restore/workspace link đều phải trình "
    "người dùng xem và xác nhận qua cổng duyệt."
)

HANDOFF_UPDATE_MOMENTS: tuple[str, ...] = (
    "plan_created_or_changed",
    "decision_or_rejection_recorded",
    "user_constraint_added",
    "step_completed",
    "before_long_running_command",
    "task_ended",
)

# The replies say what to do with a handoff (``next_step``, ``continue_call``, ``continue_with``), so that can change
# without a new bootstrap. Here is only what an agent needs before the first reply, or when none came.
HANDOFF_RULE_TEXT = (
    "Session Handoff Protocol (7.4): update handoff at 6 moments "
    "(plan_created_or_changed, decision_or_rejection_recorded, user_constraint_added, "
    "step_completed, before_long_running_command, task_ended). "
    "To take over an open handoff, send its continue_call to prepare_task, do what next_step in each reply says, and "
    "edit no checkout file until submit_episode answers handoff_status=stored and writer_status=holder. "
    "If commit_outcome_unknown is reported, retry submit_episode with the same idempotency_key before any edit."
)

# Steps, not moments to look for a skill: agents took the earlier wording ("check skills at 3 moments") for advice and
# often called nothing. Small comparison and its limits: docs/reviews/2027-01-01-sp6-work-loop-rule-note.md.
SKILL_LOOP_RULE_TEXT = (
    "Work loop with super-brain. These steps belong to every task, also read-only ones, short ones and ones that fail. "
    "1. Before any other step, call prepare_task with what the user asked, or with the continue_call of a handoff you "
    "take over. If the super-brain tools are listed only by name, load prepare_task, search_knowledge, submit_episode "
    "and record_outcome first. Leave context_budget_tokens out. Read the lessons and skills in the reply and use those "
    "that fit. "
    "2. Before your final answer, call submit_episode and then record_outcome, whether the task worked or not. Record "
    "a lesson for each mistake you corrected and each way that did not work, with the reason, but only what someone "
    "on a different task will need, not what the code or your change already says. Record a skill_draft when the task "
    "took several steps someone will repeat. Say in submit_episode which received lessons were wrong, and in "
    "record_outcome which ones helped. "
    "Search with search_knowledge before a new skill_draft, and prefer skill_patch to a second skill on the same "
    "subject. Never write to harness skill folders or approve your own changes; submit them through MCP and "
    "ChangeProposal review."
)


@dataclass(frozen=True)
class HandoffTakeoverEditDecision:
    """SP2 takeover edit gate decision derived from session/ACK/commit states."""

    allow_edit: bool
    action: str
    require_acknowledge_active: bool = False
    notify_user: bool = False


def evaluate_takeover_edit_gate(
    *,
    holding_session_state: str | None,
    acknowledge_active: bool = False,
    handoff_status: str | None = None,
    writer_status: str | None = None,
    commit_outcome_unknown: bool = False,
    taking_over_open_handoff: bool = True,
) -> HandoffTakeoverEditDecision:
    """Evaluate whether checkout edits may proceed under spec §7.4 and SP2 ACK invariants.

    The stored+holder ACK gate and the ``not_stored_policy`` block apply only when taking over an
    open handoff; ordinary work proceeds under the repo policy.
    """
    if commit_outcome_unknown:
        return HandoffTakeoverEditDecision(
            allow_edit=False,
            action="retry_same_idempotency_key",
        )
    if not taking_over_open_handoff:
        if handoff_status == "not_stored_policy":
            return HandoffTakeoverEditDecision(allow_edit=True, action="proceed_without_handoff_policy")
        if handoff_status == "stored" and writer_status == "not_holder":
            return HandoffTakeoverEditDecision(allow_edit=False, action="reread_handoff")
        return HandoffTakeoverEditDecision(allow_edit=True, action="proceed_edit")
    if holding_session_state == "active" and not acknowledge_active:
        return HandoffTakeoverEditDecision(
            allow_edit=False,
            action="require_active_takeover_ack",
            require_acknowledge_active=True,
            notify_user=True,
        )
    if handoff_status == "not_stored_policy":
        return HandoffTakeoverEditDecision(
            allow_edit=False,
            action="policy_disabled",
            notify_user=True,
        )
    if handoff_status != "stored" or writer_status != "holder":
        return HandoffTakeoverEditDecision(
            allow_edit=False,
            action="reread_handoff",
        )
    return HandoffTakeoverEditDecision(
        allow_edit=True,
        action="proceed_edit",
    )

AUTHORITY_ASK_COMMANDS: tuple[str, ...] = (
    "brain init",
    "brain review approve",
    "brain review reject",
    "brain apply",
    "brain rollback",
    "brain lesson confirm",
    "brain signer",
    "brain policy",
    "brain credential",
    "brain restore",
    "brain workspace link",
)

CODEX_LAYER2_RULES_FILENAME = "super-brain-layer2.rules"
_CODEX_LAYER2_SLICE_ID = "super-brain-layer2"


def codex_layer2_rules_text() -> str:
    """Render checkout-local authority prompts for both CLI command spellings."""
    lines = ["# Managed by Super-brain. Use an approved bootstrap proposal to update."]
    for command in AUTHORITY_ASK_COMMANDS:
        pattern = json.dumps([["brain", "brain.exe"], *command.split()[1:]])
        lines.append(f'prefix_rule(pattern = {pattern}, decision="prompt")')
    return "\n".join(lines) + "\n"


_HIGH_RISK_RESOURCES: tuple[RiskResource, ...] = (
    RiskResource("c2", executable=True, command_reference=True),
    RiskResource("c5", outside_guidance_block=True, command_reference=True),
)


def _mcp_server_entry(profile_path: Path) -> dict[str, object]:
    """The interpreter by its full path, as for the capture hook: a host finds neither a virtual environment's
    ``brain`` nor a shell alias, and another installation may be on PATH."""
    command, *args = _mcp_server_argv(profile_path)
    return {"command": command, "args": args}


def _mcp_server_argv(profile_path: Path) -> tuple[str, ...]:
    return (sys.executable or "python", "-I", "-m", "superbrain.composition.shim_entry", "--profile", str(profile_path))


_REPARSE_POINT = 0x400
_MAX_BOOTSTRAP_TARGET_BYTES = 1_048_576


def _is_link_stat(st: os.stat_result) -> bool:
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & _REPARSE_POINT)


def _check_chain_no_links(checkout_root: Path, rel_parts: tuple[str, ...]) -> Path | None:
    """Walk every path segment from ``checkout_root`` down to leaf checking lstat for links/reparse points."""
    for anc in (checkout_root, *checkout_root.parents):
        if os.path.lexists(anc):
            try:
                if _is_link_stat(os.lstat(anc)):
                    raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe link in bootstrap path")
            except OSError as err:
                raise BrainError(ErrorCode.IO_ERROR, f"cannot stat bootstrap path: {err}") from err
    cur = checkout_root
    for idx, seg in enumerate(rel_parts):
        cur = cur / seg
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            return None
        except OSError as err:
            raise BrainError(ErrorCode.IO_ERROR, f"cannot stat bootstrap target: {err}") from err
        if _is_link_stat(st):
            raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe link in bootstrap path")
        if idx < len(rel_parts) - 1 and not stat.S_ISDIR(st.st_mode):
            raise BrainError(ErrorCode.INVALID_INPUT, "bootstrap parent is not a directory")
    return cur


def _read_existing(checkout_root: Path, *rel_parts: str) -> str | None:
    leaf = _check_chain_no_links(checkout_root, rel_parts)
    if leaf is None:
        return None
    try:
        st = os.lstat(leaf)
    except FileNotFoundError:
        return None
    except OSError as err:
        raise BrainError(ErrorCode.IO_ERROR, f"cannot stat bootstrap target: {err}") from err
    if _is_link_stat(st):
        raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe link in bootstrap target")
    if not stat.S_ISREG(st.st_mode):
        raise BrainError(ErrorCode.INVALID_INPUT, "bootstrap target is not a regular file")
    if st.st_size > _MAX_BOOTSTRAP_TARGET_BYTES:
        raise BrainError(ErrorCode.INVALID_INPUT, "bootstrap target exceeds size limit")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(leaf, flags)
    except FileNotFoundError:
        return None
    except OSError as err:
        raise BrainError(ErrorCode.IO_ERROR, f"cannot open bootstrap target: {err}") from err
    try:
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode) or fst.st_size > _MAX_BOOTSTRAP_TARGET_BYTES:
            raise BrainError(ErrorCode.INVALID_INPUT, "bootstrap target exceeds size limit")
        raw = os.read(fd, _MAX_BOOTSTRAP_TARGET_BYTES + 1)
        if len(raw) > _MAX_BOOTSTRAP_TARGET_BYTES:
            raise BrainError(ErrorCode.INVALID_INPUT, "bootstrap target exceeds size limit")
        return raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as err:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid UTF-8 encoding") from err
    except OSError as err:
        raise BrainError(ErrorCode.IO_ERROR, f"cannot read bootstrap target: {err}") from err
    finally:
        os.close(fd)


def _guidance_body(profile_path: Path) -> str:
    return f"{LAYER1_RULE_TEXT}\n\n{HANDOFF_RULE_TEXT}\n\n{SKILL_LOOP_RULE_TEXT}\n\nProfile: {profile_path}"


# Beside the profiles: one queue folder ``<harness>-<tag>`` for each connected checkout.
CAPTURE_OUTBOX_DIR = "capture-outbox"


def _checkout_capture_paths(
    harness_id: str,
    checkout_root: Path,
    profile_path: Path,
) -> tuple[Path, Path]:
    chk_tag = hashlib.sha256(f"{harness_id}:{checkout_root}".encode()).hexdigest()[:12]
    base = profile_path.parent
    return (
        base / CAPTURE_OUTBOX_DIR / f"{harness_id}-{chk_tag}",
        base / "capture-logs" / f"{harness_id}-{chk_tag}.log",
    )


# Host hook events the capture adapters map (tool use and tool result); one matcher group per event, all tools.
MANAGED_HOOK_EVENTS: tuple[str, ...] = ("PreToolUse", "PostToolUse")
# Claude Code reports a failed tool call on its own event, Codex on PostToolUse. Codex reports each model request; for
# Claude Code the hook reads their numbers at the end of a turn.
_EXTRA_HOOK_EVENTS = {"claude-code": ("PostToolUseFailure", "Stop"), "codex": ("PostModelRequest",)}
_HOOK_TIMEOUT_S = 10  # seconds: the hook stops itself at its 6 s hard cap; this only bounds interpreter start-up


def managed_hook_events(harness_id: str) -> tuple[str, ...]:
    """Every host event the managed capture hook is registered for."""
    return MANAGED_HOOK_EVENTS + _EXTRA_HOOK_EVENTS.get(harness_id, ())


def _capture_handler(harness_id: str, argv: tuple[str, ...]) -> dict[str, JsonValue]:
    """One ``type: command`` handler in the host's own schema."""
    if harness_id == "claude-code":
        # exec form: Claude Code spawns ``command`` with ``args`` directly, no shell, so no quoting is involved
        return {"type": "command", "command": argv[0], "args": list(argv[1:]), "timeout": _HOOK_TIMEOUT_S}
    # Codex takes a command string; Windows reads ``commandWindows``
    return {"type": "command", "command": shlex.join(argv), "commandWindows": subprocess.list2cmdline(list(argv)),
            "timeout": _HOOK_TIMEOUT_S}


def _managed_hook_groups(
    profile_path: Path,
    *,
    harness_id: str,
    checkout_root: Path,
    outbox_dir: Path | None = None,
    log_path: Path | None = None,
    python_executable: str | None = None,
) -> dict[str, JsonValue]:
    """The managed ``hooks#super-brain`` slice: per event, one all-tools matcher group running the capture hook."""
    default_outbox, default_log = _checkout_capture_paths(harness_id, checkout_root, profile_path)
    hook_cmd = build_capture_hook_command(
        harness_id,
        outbox_dir=outbox_dir if outbox_dir is not None else default_outbox,
        log_path=log_path if log_path is not None else default_log,
        python_executable=python_executable or sys.executable or "python",
        checkout_root=checkout_root,
        profile_path=profile_path,
    )
    handler = _capture_handler(harness_id, hook_cmd)
    return {event: [{"matcher": "*", "hooks": [handler]}] for event in managed_hook_events(harness_id)}


def _adopt_legacy(
    existing_text: str | None,
    expected_slice_digests: Mapping[tuple[str, str], str] | None,
    rel_path: str,
    legacy_slice_id: str,
    parts: tuple[str, ...],
) -> bool:
    """``True`` when an earlier bootstrap's slice is on record and still holds exactly what it applied (verified by
    its stored digest; a mismatch raises a conflict); ``False`` when there is no such record."""
    from superbrain.adapters.harness_config.json_hook_groups import verify_legacy_slice

    legacy = _expected_digest(expected_slice_digests, rel_path, legacy_slice_id)
    if legacy is None:
        return False
    verify_legacy_slice(existing_text, parts=parts, expected_digest=legacy)
    return True


def _expected_digest(
    expected_slice_digests: Mapping[tuple[str, str], str] | None,
    rel_path: str,
    slice_id: str,
) -> str | None:
    if expected_slice_digests is None:
        return None
    return expected_slice_digests.get((rel_path, slice_id))


def _whole_file(
    read_existing: Callable[..., str | None],
    checkout_root: Path,
    rel_parts: tuple[str, ...],
    slice_id: str,
    text: str,
    expected_slice_digests: Mapping[tuple[str, str], str] | None,
) -> BootstrapTargetSpec:
    """A file that is the brain's alone: one that someone else wrote or changed is a conflict."""
    rel_path = "/".join(rel_parts)
    current = read_existing(checkout_root, *rel_parts)
    current_digest = digest_bytes(current.encode("utf-8")) if current is not None else None
    if current_digest != _expected_digest(expected_slice_digests, rel_path, slice_id):
        raise BrainError(ErrorCode.REVISION_CONFLICT, f"unmanaged or modified {rel_path}")
    return BootstrapTargetSpec(
        rel_path=rel_path,
        managed_format=ManagedFormat.RAW,
        slice_id=slice_id,
        slice_digest=digest_bytes(text.encode("utf-8")),
        preview_text=text,
        base_text=current,
    )


def plan_claude_bootstrap(
    *,
    checkout_root: Path,
    profile_path: Path,
    expected_slice_digests: Mapping[tuple[str, str], str] | None = None,
    read: Callable[..., str | None] | None = None,
) -> BootstrapPlanSpec:
    """Build checkout-scoped D3 bootstrap plan for Claude Code (`.mcp.json`, `CLAUDE.md`, `settings.local.json`)."""
    read_existing = read if read is not None else _read_existing
    from superbrain.adapters.harness_config.json_hook_groups import HOOK_GROUPS_SLICE, merge_json_slices
    from superbrain.adapters.harness_config.json_keys import merge_json_keys
    from superbrain.adapters.harness_config.markdown_blocks import merge_markdown_block

    mcp_text = read_existing(checkout_root, ".mcp.json")
    mcp_merge = merge_json_keys(
        mcp_text,
        key_path=("mcpServers", "super-brain"),
        value=_mcp_server_entry(profile_path),
        expected_slice_digest=_expected_digest(expected_slice_digests, ".mcp.json", "mcpServers.super-brain"),
    )
    md_text = read_existing(checkout_root, "CLAUDE.md")
    md_merge = merge_markdown_block(
        md_text,
        slice_id="super-brain-layer1",
        block_body=_guidance_body(profile_path),
        expected_slice_digest=_expected_digest(expected_slice_digests, "CLAUDE.md", "super-brain-layer1"),
    )
    ask_rules = [f"Bash({cmd} *)" for cmd in AUTHORITY_ASK_COMMANDS]
    hook_groups = _managed_hook_groups(profile_path, harness_id="claude-code", checkout_root=checkout_root)
    settings_slice = f"permissions.ask,{HOOK_GROUPS_SLICE}"
    settings_text = read_existing(checkout_root, ".claude", "settings.local.json")
    settings_expected = _expected_digest(expected_slice_digests, ".claude/settings.local.json", settings_slice)
    settings_merge = merge_json_slices(
        settings_text,
        entries=[("permissions.ask", list(ask_rules)), (HOOK_GROUPS_SLICE, hook_groups)],
        expected_slice_digest=settings_expected,
        adopt_existing=settings_expected is None and _adopt_legacy(
            settings_text, expected_slice_digests, ".claude/settings.local.json",
            "permissions.ask,hooks.PreToolUse", ("permissions.ask", "hooks.PreToolUse"),
        ),
    )
    return BootstrapPlanSpec(
        harness_id="claude-code",
        checkout_root=checkout_root,
        profile_path=profile_path,
        resources=_HIGH_RISK_RESOURCES,
        targets=(
            BootstrapTargetSpec(
                rel_path=".mcp.json",
                managed_format=ManagedFormat.JSON,
                slice_id="mcpServers.super-brain",
                slice_digest=mcp_merge.slice_digest,
                preview_text=mcp_merge.updated_text,
                base_text=mcp_text,
            ),
            BootstrapTargetSpec(
                rel_path="CLAUDE.md",
                managed_format=ManagedFormat.MARKDOWN,
                slice_id="super-brain-layer1",
                slice_digest=md_merge.slice_digest,
                preview_text=md_merge.updated_text,
                base_text=md_text,
            ),
            BootstrapTargetSpec(
                rel_path=".claude/settings.local.json",
                managed_format=ManagedFormat.JSON,
                slice_id=settings_slice,
                slice_digest=settings_merge.slice_digest,
                preview_text=settings_merge.updated_text,
                base_text=settings_text,
            ),
        ),
    )


def plan_codex_bootstrap(
    *,
    checkout_root: Path,
    profile_path: Path,
    expected_slice_digests: Mapping[tuple[str, str], str] | None = None,
    read: Callable[..., str | None] | None = None,
) -> BootstrapPlanSpec:
    """Build checkout-scoped Codex guidance, MCP, hooks, and authority prompt rules."""
    read_existing = read if read is not None else _read_existing
    from superbrain.adapters.harness_config.json_hook_groups import HOOK_GROUPS_SLICE, merge_json_slices
    from superbrain.adapters.harness_config.markdown_blocks import merge_markdown_block
    from superbrain.adapters.harness_config.toml_tables import merge_toml_table

    md_text = read_existing(checkout_root, "AGENTS.md")
    md_merge = merge_markdown_block(
        md_text,
        slice_id="super-brain-layer1",
        block_body=_guidance_body(profile_path),
        expected_slice_digest=_expected_digest(expected_slice_digests, "AGENTS.md", "super-brain-layer1"),
    )
    toml_text = read_existing(checkout_root, ".codex", "config.toml")
    toml_merge = merge_toml_table(
        toml_text,
        table_path=("mcp_servers", "super-brain"),
        values=_mcp_server_entry(profile_path),
        expected_slice_digest=_expected_digest(
            expected_slice_digests, ".codex/config.toml", "mcp_servers.super-brain"
        ),
    )
    hooks_text = read_existing(checkout_root, ".codex", "hooks.json")
    hooks_expected = _expected_digest(expected_slice_digests, ".codex/hooks.json", HOOK_GROUPS_SLICE)
    if hooks_expected is None:  # a stored legacy digest must still match before its object is upgraded
        _adopt_legacy(hooks_text, expected_slice_digests, ".codex/hooks.json", "hooks.PreToolUse",
                      ("hooks.PreToolUse",))
    hooks_merge = merge_json_slices(
        hooks_text,
        entries=[(HOOK_GROUPS_SLICE, _managed_hook_groups(profile_path, harness_id="codex",
                                                          checkout_root=checkout_root))],
        expected_slice_digest=hooks_expected,
    )
    rules = _whole_file(
        read_existing, checkout_root, (".codex", "rules", CODEX_LAYER2_RULES_FILENAME), _CODEX_LAYER2_SLICE_ID,
        codex_layer2_rules_text(), expected_slice_digests,
    )

    return BootstrapPlanSpec(
        harness_id="codex",
        checkout_root=checkout_root,
        profile_path=profile_path,
        resources=_HIGH_RISK_RESOURCES,
        kept_approvals=toml_merge.kept_approvals,
        targets=(
            BootstrapTargetSpec(
                rel_path="AGENTS.md",
                managed_format=ManagedFormat.MARKDOWN,
                slice_id="super-brain-layer1",
                slice_digest=md_merge.slice_digest,
                preview_text=md_merge.updated_text,
                base_text=md_text,
            ),
            BootstrapTargetSpec(
                rel_path=".codex/config.toml",
                managed_format=ManagedFormat.TOML,
                slice_id="mcp_servers.super-brain",
                slice_digest=toml_merge.slice_digest,
                preview_text=toml_merge.updated_text,
                base_text=toml_text,
            ),
            BootstrapTargetSpec(
                rel_path=".codex/hooks.json",
                managed_format=ManagedFormat.JSON,
                slice_id=HOOK_GROUPS_SLICE,
                slice_digest=hooks_merge.slice_digest,
                preview_text=hooks_merge.updated_text,
                base_text=hooks_text,
            ),
            rules,
        ),
    )


_OPENCODE_SLICE = "mcp.servers.super-brain,instructions,permissions"
_OPENCODE_GUIDANCE = (".opencode", "super-brain.md")


def opencode_permissions() -> list[JsonValue]:
    """Refuse the authority commands in the spellings an agent writes by itself.

    ``deny`` and not ``ask``: on ``ask`` OpenCode offers to allow every ``brain`` command from then on. Other spellings
    still run, so this only reminds the agent; what stops it is that the daemon wants the owner's signature.
    """
    return [
        {"action": "shell", "resource": f"{program}{command.removeprefix('brain')} *", "effect": "deny"}
        for command in AUTHORITY_ASK_COMMANDS
        for program in ("brain", "brain.exe", "*/brain.exe")
    ]


def plan_opencode_bootstrap(
    *,
    checkout_root: Path,
    profile_path: Path,
    expected_slice_digests: Mapping[tuple[str, str], str] | None = None,
    read: Callable[..., str | None] | None = None,
) -> BootstrapPlanSpec:
    """Build the OpenCode 2 plan: everything lies in ``.opencode``, whose settings win over the user's
    ``opencode.json``. A file of its own holds the rules, because ``AGENTS.md`` belongs to the Codex plan."""
    from superbrain.adapters.harness_config.json_hook_groups import merge_json_slices

    read_existing = read if read is not None else _read_existing
    rel_path = ".opencode/opencode.json"
    text = read_existing(checkout_root, ".opencode", "opencode.json")
    server = _mcp_server_argv(profile_path)
    merge = merge_json_slices(
        text,
        entries=[
            ("mcp.servers.super-brain", {"type": "local", "command": list(server)}),
            ("instructions", ["/".join(_OPENCODE_GUIDANCE)]),
            ("permissions", opencode_permissions()),
        ],
        expected_slice_digest=_expected_digest(expected_slice_digests, rel_path, _OPENCODE_SLICE),
    )
    return BootstrapPlanSpec(
        harness_id="opencode",
        checkout_root=checkout_root,
        profile_path=profile_path,
        resources=_HIGH_RISK_RESOURCES,
        targets=(
            _whole_file(read_existing, checkout_root, _OPENCODE_GUIDANCE, "super-brain-layer1",
                        _guidance_body(profile_path) + "\n", expected_slice_digests),
            BootstrapTargetSpec(
                rel_path=rel_path,
                managed_format=ManagedFormat.JSON,
                slice_id=_OPENCODE_SLICE,
                slice_digest=merge.slice_digest,
                preview_text=merge.updated_text,
                base_text=text,
            ),
        ),
    )


def _antigravity_guard_command() -> str:
    """Antigravity runs the string with ``cmd /s /c`` on Windows and a POSIX shell elsewhere."""
    python, args = sys.executable or "python", "-I -m superbrain.composition.antigravity_guard_entry"
    return f'"{python}" {args}' if os.name == "nt" else f"{shlex.quote(python)} {args}"


def plan_antigravity_bootstrap(
    *,
    checkout_root: Path,
    profile_path: Path,
    expected_slice_digests: Mapping[tuple[str, str], str] | None = None,
    read: Callable[..., str | None] | None = None,
) -> BootstrapPlanSpec:
    """Build the Antigravity plan in ``.agents``. Its permission rules match only a whole command line on Windows and
    are kept outside the checkout, so a hook refuses the authority commands."""
    from superbrain.adapters.harness_config.json_keys import merge_json_keys

    read_existing = read if read is not None else _read_existing

    def json_target(name: str, key_path: tuple[str, ...], value: object) -> BootstrapTargetSpec:
        rel_path, slice_id = f".agents/{name}", ".".join(key_path)
        text = read_existing(checkout_root, ".agents", name)
        merge = merge_json_keys(
            text, key_path=key_path, value=value,
            expected_slice_digest=_expected_digest(expected_slice_digests, rel_path, slice_id),
        )
        return BootstrapTargetSpec(
            rel_path=rel_path,
            managed_format=ManagedFormat.JSON,
            slice_id=slice_id,
            slice_digest=merge.slice_digest,
            preview_text=merge.updated_text,
            base_text=text,
        )

    guard = {"type": "command", "command": _antigravity_guard_command(), "timeout": _HOOK_TIMEOUT_S}
    return BootstrapPlanSpec(
        harness_id="antigravity",
        checkout_root=checkout_root,
        profile_path=profile_path,
        resources=_HIGH_RISK_RESOURCES,
        targets=(
            # without this header Antigravity does not load the file
            _whole_file(read_existing, checkout_root, (".agents", "rules", "super-brain.md"), "super-brain-layer1",
                        f"---\ntrigger: always_on\n---\n{_guidance_body(profile_path)}\n", expected_slice_digests),
            json_target("mcp_config.json", ("mcpServers", "super-brain"), _mcp_server_entry(profile_path)),
            json_target("hooks.json", ("super-brain",),
                        {"PreToolUse": [{"matcher": "run_command", "hooks": [guard]}]}),
        ),
    )


def build_capture_hook_command(
    harness_id: str,
    *,
    outbox_dir: Path,
    log_path: Path | None = None,
    python_executable: str = "python",
    checkout_root: Path | None = None,
    profile_path: Path | None = None,
) -> tuple[str, ...]:
    """Build bounded isolated CLI args invoking ``superbrain.composition.hook_entry``."""
    if harness_id not in {"claude-code", "codex"}:
        raise BrainError(ErrorCode.INVALID_INPUT, "unsupported hook harness")
    if not isinstance(python_executable, str) or not python_executable.strip():
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid python executable")
    args: list[str] = [
        python_executable,
        "-I",
        "-m",
        "superbrain.composition.hook_entry",
        "--outbox",
        str(outbox_dir),
        "--harness",
        harness_id,
    ]
    if checkout_root is not None:
        args.extend(["--checkout", str(checkout_root)])
    if profile_path is not None:
        args.extend(["--profile", str(profile_path)])
    if log_path is not None:
        args.extend(["--log", str(log_path)])
    return tuple(args)


_PLANS: Mapping[str, Callable[..., BootstrapPlanSpec]] = {
    "claude-code": plan_claude_bootstrap,
    "codex": plan_codex_bootstrap,
    "opencode": plan_opencode_bootstrap,
    "antigravity": plan_antigravity_bootstrap,
}


class AdapterBootstrapPlanner(BootstrapPlannerPort):
    """Adapter implementing ``BootstrapPlannerPort`` for every connectable tool."""

    def plan_bootstrap(
        self,
        *,
        harness_id: str,
        checkout_root: Path,
        profile_path: Path,
        expected_slice_digests: Mapping[tuple[str, str], str] | None = None,
    ) -> BootstrapPlanSpec:
        return _plan_for(harness_id)(
            checkout_root=checkout_root, profile_path=profile_path, expected_slice_digests=expected_slice_digests
        )

    def plan_fresh(self, *, harness_id: str, checkout_root: Path, profile_path: Path) -> BootstrapPlanSpec:
        return _plan_for(harness_id)(
            checkout_root=checkout_root, profile_path=profile_path, read=lambda *_parts: None
        )


def _plan_for(harness_id: str) -> Callable[..., BootstrapPlanSpec]:
    if harness_id not in _PLANS:
        raise BrainError(ErrorCode.INVALID_INPUT, "unsupported bootstrap harness")
    return _PLANS[harness_id]
