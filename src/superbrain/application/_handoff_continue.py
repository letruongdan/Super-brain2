"""One way to go on with unfinished work: each reply carries the next call, ready to copy (spec 7.4).

The sentences are constants: the output schema pins them, so no stored text can pose as an instruction.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import Principal, Scope
from superbrain.core.wire import SCHEMA_VERSION
from superbrain.domain.continuity.rendering import render_handoff_l1
from superbrain.ports.handoff import DiscoverEntry, HandoffContentBundle, HandoffHeaderState, HandoffStorePort

AFTER_DISCOVER = (
    "No lessons or skills were looked up. To go on with a handoff listed here, send its continue_call to "
    "prepare_task: you get the call that reads it, and what you record then belongs to that work. For any other work, "
    "read-only work too, call prepare_task with description and idempotency_key in place of mode."
)
NEW_WORK_BESIDE_OPEN = (
    "This reply started new work. If you were asked to go on with work listed in open_handoffs, send its "
    "continue_call to prepare_task now, and use the task_id and delivery_id of that reply only. "
    "Otherwise leave open_handoffs alone."
)
AFTER_RESUME = (
    "This work has a handoff. Send handoff.read_call to get_artifact, compare the text with the code, and tell the "
    "user the goal, the next step and the decisions you keep. Then, before you edit a file, send submit_episode with "
    "a handoff and every field of continue_with from that reply; handoff.task_state is open, done or abandoned. Edit "
    "only after the answer handoff_status=stored and writer_status=holder. End with record_outcome and the "
    "delivery_id of this reply."
)
NOT_THE_LATEST_TEXT = (
    "This is a summary or an older text of the handoff, so it comes without the fields for writing. Before you edit, "
    "call prepare_task with this task_id: its read_call gets the latest text and those fields."
)
NO_SUCH_TASK = (
    "There was no task with this task_id, so this reply started a new one without any earlier decisions. If you were "
    "asked to go on with unfinished work, do not edit: call prepare_task with \"mode\":\"discover\", and tell the "
    "user if that work is not listed."
)
NO_SUCH_TASK_CODE = "task_id_not_found"
ASK_USER_FIRST = (
    "The session that holds this handoff was active in the last minutes. Unless that is you, ask the user before "
    "you go on. If they agree, put \"acknowledge_active\":true in continue_with.takeover."
)
LOST_HANDOFF = (
    "You no longer hold this handoff. Do not edit. Call prepare_task with this task_id to read the latest one."
)
HANDOFF_NOT_STORED = (
    "The policy of this repository does not store handoffs. If you are taking over unfinished work, do not edit "
    "and ask the user how to go on. Otherwise go on as usual."
)
SUCCESS_BUT_OPEN = (
    "The handoff of this task is still open, so the next session will take it for unfinished work. If all of the work "
    "is done and no other session took the task over from yours, send submit_episode with the continue_with of your "
    "last submit_episode reply and a handoff whose task_state is done. Otherwise leave it open."
)
_NEW_KEY = "<new random text, 16 to 128 of A-Z a-z 0-9 _ ->"


def open_handoff_items(entries: Sequence[DiscoverEntry]) -> list[dict[str, JsonValue]]:
    """Each open handoff with the call that goes on with it; a redacted one has nothing to go on with."""
    items: list[dict[str, JsonValue]] = []
    for entry in entries:
        if entry.status == "redacted":
            items.append({
                "kind": "handoff", "id": entry.artifact_id, "status": "redacted", "reason": entry.reason or "redacted",
            })
            continue
        items.append({
            "kind": "handoff",
            "id": entry.artifact_id,
            "task_id": entry.task_id,
            "revision_epoch": entry.revision_epoch,
            "revision": entry.revision,
            "digest": entry.digest,
            "summary": entry.summary,
            "status": "ok",
            "continue_call": {
                "schema_version": SCHEMA_VERSION,
                "task_id": entry.task_id,
                "description": "<what you will do now, in one or two sentences, also in English>",
                "idempotency_key": _NEW_KEY,
            },
        })
    return items


def next_write(live: HandoffHeaderState, *, caller_holds: bool = False) -> dict[str, JsonValue]:
    """The fields that a handoff write needs now. ``takeover`` is left out only when it can't be needed: nobody has
    held this handoff, or the caller is known to hold it. For the holder itself it changes nothing but the fence."""
    fields: dict[str, JsonValue] = {
        "task_id": live.task_id, "base_revision": live.handoff_revision, "fence": live.live_fence.to_dict(),
    }
    never_held = (
        live.holder_principal is None
        and live.holder_session_ref is None
        and live.writer_generation == 0
        and live.holder_restore_epoch == live.live_restore_epoch
    )
    if not caller_holds and not never_held:
        fields["takeover"] = {}
    return fields


def write_guidance(handoffs: HandoffStorePort, live: HandoffHeaderState, *, now: datetime) -> dict[str, JsonValue]:
    """``continue_with`` for a caller whose session is not known, with the warning about a holder at work."""
    out: dict[str, JsonValue] = {"continue_with": next_write(live)}
    if handoffs.holder_is_active(live, now=now):
        out["ask_user_first"] = ASK_USER_FIRST
    return out


def after_success(
    handoffs: HandoffStorePort, task_id: str, principal: Principal, scope: Scope
) -> dict[str, JsonValue]:
    """Says that the handoff is still open to the tool that wrote it and holds it. Brain never closes work by itself.

    ``record_outcome`` names no session, so the sentence leaves it to the caller whether another session took over.
    """
    live = handoffs.read_header(task_id, principal_id=principal.principal_id, scope=scope)
    if (
        live is None
        or live.agent_ref is None
        or live.task_state not in {"open", "in_progress"}
        or live.holder_principal != principal.principal_id
        or live.holder_restore_epoch != live.live_restore_epoch
    ):
        return {}
    return {"next_step": SUCCESS_BUT_OPEN}


def l1_resources(bundle: HandoffContentBundle) -> list[dict[str, JsonValue]]:
    header = bundle.header
    resources, _ = render_handoff_l1(
        task_id=header.task_id,
        artifact_id=header.artifact_id,
        revision=header.revision,
        revision_epoch=header.revision_epoch,
        handoff_revision=header.handoff_revision,
        writer_generation=header.fence.writer_generation,
        holder_harness_id=bundle.holder_harness_id,
        session_state=bundle.session_state,
        agent_updated_at=header.agent_updated_at,
        observed_through=header.observed_through,
        task_goal=bundle.task_goal or "",
        state=bundle.agent_state,
        observed_sources=bundle.observed_sources,
        agent_ref=header.agent_ref,
        observed_ref=header.observed_ref,
        task_state=header.task_state,
        task_state_source=header.task_state_source,
        restore_epoch_for_header=header.fence.restore_epoch,
        events_since_agent=bundle.events_since_agent,
    )
    return resources


def read_call(live: HandoffHeaderState) -> dict[str, JsonValue]:
    """The call that reads the latest text of a handoff. The fields for writing come with that text, not before."""
    return {
        "schema_version": SCHEMA_VERSION,
        "workspace_id": live.repo_id,
        "task_id": live.task_id,
        "kind": "handoff",
        "artifact_id": live.artifact_id,
        "revision_epoch": live.revision_epoch,
        "revision": live.revision,
        "level": "L1",
        "idempotency_key": _NEW_KEY,
    }
