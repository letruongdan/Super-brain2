"""Which installed harness settings differ from what this version of the brain writes (spec 11.1, 11.3).

The answer comes from the store alone: what the owner signed and applied last, against what this version would write.
No file of a checkout and no profile is opened, so a slow or missing disk cannot hold the owner thread.
"""

from __future__ import annotations

import json
import os
import sys
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from superbrain.application.review_apply import ReviewApplyService
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import Principal
from superbrain.core.proposals import ChangeProposal, ProposalStatus, ProposalTarget
from superbrain.ports.bootstrap import BootstrapPlannerPort

__all__ = ["BOOTSTRAP_STATUS_PATH", "MCP_TARGETS", "BootstrapInstallation", "assess_bootstraps", "bootstrap_status"]

BOOTSTRAP_STATUS_PATH = "/v2/operator/bootstrap/status"

State = Literal["current", "outdated", "unfinished", "unknown"]
MCP_TARGETS = {
    ".mcp.json": "claude-code",
    ".codex/config.toml": "codex",
    ".opencode/opencode.json": "opencode",
    ".agents/mcp_config.json": "antigravity",
}
_WAITING = frozenset({ProposalStatus.PENDING, ProposalStatus.APPROVED})
_WITHOUT_EFFECT = _WAITING | {ProposalStatus.REJECTED, ProposalStatus.ROLLED_BACK}


@dataclass(frozen=True)
class BootstrapInstallation:
    """One harness in one checkout, as the owner's newest bootstrap that touched its files left it."""

    harness_id: str
    checkout_root: str
    state: State
    profile_path: str | None = None
    changed: tuple[str, ...] = ()
    """Files whose managed part this version would write differently."""
    waiting: tuple[str, ...] = ()
    """Proposals for this pair that still wait for the owner."""

    def to_json(self) -> dict[str, JsonValue]:
        reason = f"bootstrap {self.harness_id}; brain update of {', '.join(self.changed)}; Python {sys.executable}"
        return {
            "harness": self.harness_id, "checkout_root": self.checkout_root, "state": self.state,
            "harness_profile_path": self.profile_path, "changed": list(self.changed), "waiting": list(self.waiting),
            "reason": reason if self.state == "outdated" else None,
        }


def _mcp_target(proposal: ChangeProposal) -> ProposalTarget | None:
    found = [t for t in proposal.targets if t.normalized_rel_path in MCP_TARGETS]
    return found[0] if len(found) == 1 else None


def _signed_profile(target: ProposalTarget, read_payload: Callable[[str], bytes]) -> Path | None:
    """The one ``--profile`` in the MCP command the owner signed; ``None`` when it cannot be told for sure."""
    if target.replacement_digest is None:
        return None
    try:
        text = read_payload(target.replacement_digest).decode("utf-8")
        if target.normalized_rel_path == ".codex/config.toml":
            args = tomllib.loads(text)["mcp_servers"]["super-brain"]["args"]
        elif target.normalized_rel_path == ".opencode/opencode.json":
            args = json.loads(text)["mcp"]["servers"]["super-brain"]["command"]
        else:
            args = json.loads(text)["mcpServers"]["super-brain"]["args"]
    except (BrainError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(args, list) or args.count("--profile") != 1 or args[-1] == "--profile":
        return None
    raw = args[args.index("--profile") + 1]
    if not isinstance(raw, str) or "\x00" in raw or not Path(raw).is_absolute():
        return None
    return Path(raw)


def _assess(
    proposal: ChangeProposal, waiting: tuple[str, ...], read_payload: Callable[[str], bytes],
    planner: BootstrapPlannerPort,
) -> BootstrapInstallation:
    target = _mcp_target(proposal)
    assert target is not None
    harness, root = MCP_TARGETS[target.normalized_rel_path], target.target_root
    if proposal.status is not ProposalStatus.APPLIED:
        return BootstrapInstallation(harness, root, "unfinished", waiting=waiting)
    profile = _signed_profile(target, read_payload)
    if profile is None or not Path(root).is_absolute():
        return BootstrapInstallation(harness, root, "unknown", waiting=waiting)
    try:
        plan = planner.plan_fresh(harness_id=harness, checkout_root=Path(root), profile_path=profile)
    except BrainError:
        return BootstrapInstallation(harness, root, "unknown", str(profile), waiting=waiting)
    installed = {
        (t.normalized_rel_path, t.managed_format, t.slice_id, t.managed_slice_digest) for t in proposal.targets
    }
    wanted = {(t.rel_path, t.managed_format, t.slice_id, t.slice_digest) for t in plan.targets}
    changed = tuple(sorted({part[0] for part in installed ^ wanted}))
    return BootstrapInstallation(
        harness, root, "outdated" if changed else "current", str(profile), changed, waiting
    )


def assess_bootstraps(
    proposals: Sequence[ChangeProposal], *, owner_id: str, read_payload: Callable[[str], bytes],
    planner: BootstrapPlannerPort,
) -> tuple[BootstrapInstallation, ...]:
    """Every installation of ``owner_id``; ``proposals`` come as ``list_proposals_by_apply`` gives them.

    Only the newest proposal that touched files counts: a bootstrap after a broken one shows that the owner cleaned up.
    """
    newest: dict[tuple[str, str], ChangeProposal] = {}
    waiting: dict[tuple[str, str], list[str]] = {}
    for proposal in proposals:
        if proposal.owner_id != owner_id or proposal.kind != "bootstrap":
            continue
        target = _mcp_target(proposal)
        if target is None:
            continue
        # an older brain took the path as it was typed: on Windows two spellings are one checkout (F130)
        pair = (os.path.normcase(target.target_root), target.normalized_rel_path)
        if proposal.status in _WAITING:
            waiting.setdefault(pair, []).append(proposal.proposal_id)
        if proposal.status not in _WITHOUT_EFFECT:
            newest[pair] = proposal
    return tuple(
        _assess(newest[pair], tuple(waiting.get(pair, ())), read_payload, planner) for pair in sorted(newest)
    )


def bootstrap_status(
    principal: Principal, body: Mapping[str, JsonValue], review_apply: ReviewApplyService | None,
    planner: BootstrapPlannerPort | None,
) -> dict[str, JsonValue]:
    """Answer ``BOOTSTRAP_STATUS_PATH``: the caller's installations, read only."""
    if body:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if review_apply is None or planner is None:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
    found = assess_bootstraps(
        review_apply.list_proposals_by_apply(), owner_id=principal.owner_id, read_payload=review_apply.read_payload,
        planner=planner,
    )
    return {"installations": [i.to_json() for i in found]}
