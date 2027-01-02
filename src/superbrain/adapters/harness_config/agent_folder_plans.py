"""Bootstrap plans of OpenCode and Antigravity: everything in the tool's own folder of the checkout (spec 11.3, SP7)."""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from superbrain.adapters.harness_config import bootstrap_templates as templates
from superbrain.adapters.harness_config.hook_events import HOOK_TIMEOUT_S
from superbrain.adapters.harness_config.json_hook_groups import merge_json_slices
from superbrain.adapters.harness_config.json_keys import merge_json_keys
from superbrain.adapters.harness_config.opencode_plugin import opencode_plugin_text
from superbrain.adapters.os.shell import shell_command
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.proposals import ManagedFormat
from superbrain.ports.bootstrap import BootstrapPlanSpec, BootstrapTargetSpec

__all__ = ["opencode_permissions", "plan_antigravity_bootstrap", "plan_opencode_bootstrap"]

_OPENCODE_SLICE = "mcp.servers.super-brain,instructions,permissions"
_OPENCODE_GUIDANCE = (".opencode", "super-brain.md")


def _capture_argv(harness_id: str, checkout_root: Path, profile_path: Path) -> tuple[str, ...]:
    outbox, log = templates._checkout_capture_paths(harness_id, checkout_root, profile_path)
    return templates.build_capture_hook_command(
        harness_id, outbox_dir=outbox, log_path=log, python_executable=sys.executable or "python",
        checkout_root=checkout_root, profile_path=profile_path,
    )


def opencode_permissions() -> list[JsonValue]:
    """Refuse the authority commands in the spellings an agent writes by itself.

    ``deny`` and not ``ask``: on ``ask`` OpenCode offers to allow every ``brain`` command from then on. Other spellings
    still run, so this only reminds the agent; what stops it is that the daemon wants the owner's signature.
    """
    return [
        {"action": "shell", "resource": f"{program}{command.removeprefix('brain')} *", "effect": "deny"}
        for command in templates.AUTHORITY_ASK_COMMANDS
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
    read_existing = read if read is not None else templates._read_existing
    rel_path = ".opencode/opencode.json"
    text = read_existing(checkout_root, ".opencode", "opencode.json")
    server = templates._mcp_server_argv(profile_path)
    merge = merge_json_slices(
        text,
        entries=[
            ("mcp.servers.super-brain", {"type": "local", "command": list(server)}),
            ("instructions", ["/".join(_OPENCODE_GUIDANCE)]),
            ("permissions", opencode_permissions()),
        ],
        expected_slice_digest=templates._expected_digest(expected_slice_digests, rel_path, _OPENCODE_SLICE),
    )
    return BootstrapPlanSpec(
        harness_id="opencode",
        checkout_root=checkout_root,
        profile_path=profile_path,
        resources=templates._HIGH_RISK_RESOURCES,
        targets=(
            templates._whole_file(
                read_existing,
                checkout_root,
                _OPENCODE_GUIDANCE,
                "super-brain-layer1",
                templates._guidance_body(profile_path) + "\n",
                expected_slice_digests,
            ),
            templates._whole_file(
                read_existing,
                checkout_root,
                (".opencode", "plugins", "super-brain.js"),
                "super-brain-capture",
                opencode_plugin_text(_capture_argv("opencode", checkout_root, profile_path)),
                expected_slice_digests,
            ),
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


def plan_antigravity_bootstrap(
    *,
    checkout_root: Path,
    profile_path: Path,
    expected_slice_digests: Mapping[tuple[str, str], str] | None = None,
    read: Callable[..., str | None] | None = None,
) -> BootstrapPlanSpec:
    """Build the Antigravity plan in ``.agents``. Its permission rules match only a whole command line on Windows and
    are kept outside the checkout, so a hook refuses the authority commands."""
    read_existing = read if read is not None else templates._read_existing

    def json_target(name: str, key_path: tuple[str, ...], value: object) -> BootstrapTargetSpec:
        rel_path, slice_id = f".agents/{name}", ".".join(key_path)
        text = read_existing(checkout_root, ".agents", name)
        merge = merge_json_keys(
            text, key_path=key_path, value=value,
            expected_slice_digest=templates._expected_digest(expected_slice_digests, rel_path, slice_id),
        )
        return BootstrapTargetSpec(
            rel_path=rel_path,
            managed_format=ManagedFormat.JSON,
            slice_id=slice_id,
            slice_digest=merge.slice_digest,
            preview_text=merge.updated_text,
            base_text=text,
        )

    command = shell_command(
        sys.executable or "python", ("-I", "-m", "superbrain.composition.antigravity_guard_entry")
    )
    program, *args = _capture_argv("antigravity", checkout_root, profile_path)
    guard, capture = (
        {"type": "command", "command": line, "timeout": HOOK_TIMEOUT_S}
        for line in (command, shell_command(program, args))
    )
    every_tool = {"matcher": "*", "hooks": [capture]}
    return BootstrapPlanSpec(
        harness_id="antigravity",
        checkout_root=checkout_root,
        profile_path=profile_path,
        resources=templates._HIGH_RISK_RESOURCES,
        targets=(
            # without this header Antigravity does not load the file
            templates._whole_file(
                read_existing,
                checkout_root,
                (".agents", "rules", "super-brain.md"),
                "super-brain-layer1",
                f"---\ntrigger: always_on\n---\n{templates._guidance_body(profile_path)}\n",
                expected_slice_digests,
            ),
            json_target("mcp_config.json", ("mcpServers", "super-brain"), templates._mcp_server_entry(profile_path)),
            json_target(
                "hooks.json",
                ("super-brain",),
                {
                    "PreToolUse": [{"matcher": "run_command", "hooks": [guard]}, every_tool],
                    "PostToolUse": [every_tool],
                    "Stop": [capture],  # no matcher, and for the token numbers only
                },
            ),
        ),
    )
