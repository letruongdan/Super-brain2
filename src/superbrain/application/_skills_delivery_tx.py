"""Transaction/send-spec helpers split from ``application._skills_delivery`` to keep modules concise."""

from __future__ import annotations

import base64
from collections.abc import Callable, Sequence
from datetime import datetime

from superbrain.core.canonical import digest_bytes
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    ArtifactSendSpec,
    Principal,
    ResourceDigest,
    SkillRef,
    StoredResult,
)
from superbrain.ports._skill_ports import (
    SkillPolicyPort,
    SkillRevisionView,
    SkillStorePort,
)
from superbrain.ports.kernel import KernelTx


def encode_artifact_resource(name: str, raw: bytes) -> dict[str, JsonValue]:
    dig = digest_bytes(raw)
    try:
        text = raw.decode("utf-8", errors="strict")
        return {"name": name, "digest": dig, "encoding": "utf-8", "content": text}
    except UnicodeDecodeError:
        b64 = base64.b64encode(raw).decode("ascii")
        return {"name": name, "digest": dig, "encoding": "base64", "content": b64}


def describe_skill_artifact_send(
    *,
    skills: SkillStorePort,
    result: StoredResult,
    rendered: dict[str, JsonValue] | object,
    principal: Principal,
) -> ArtifactSendSpec | None:
    if not isinstance(rendered, dict) or rendered.get("status") != "ok":
        return None
    rec = skills.read_skill_get_result(result.result_id, owner_id=principal.owner_id)
    if rec is None:
        return None
    raw_resources = rendered.get("resources")
    if not isinstance(raw_resources, list) or not raw_resources:
        return None
    digests: list[ResourceDigest] = []
    for item in raw_resources:
        if isinstance(item, dict):
            rname = item.get("name")
            rdig = item.get("digest")
            if isinstance(rname, str) and isinstance(rdig, str):
                digests.append(ResourceDigest(name=rname, digest=rdig))
    if not digests:
        return None
    return ArtifactSendSpec(
        logical_result_id=result.result_id,
        principal_id=principal.principal_id,
        task_id=rec.task_id,
        artifact_id=rec.ref.skill_id,
        revision=rec.ref.revision,
        level=rec.level,
        revision_epoch=rec.ref.revision_epoch,
        resource_digests=tuple(digests),
        artifact_kind="skill",
        read_mode=rec.read_mode,
        delivery_id=rec.delivery_id,
        artifact_digest=rec.ref.digest,
    )


def record_work_delivery_skills_tx(
    *,
    skills: SkillStorePort,
    policy: SkillPolicyPort,
    tx: KernelTx,
    delivery_id: str,
    task_id: str,
    owner_id: str,
    repo_id: str,
    checkout_id: str,
    principal: Principal,
    query_text: str,
    selected_revisions: Sequence[SkillRevisionView],
    eligibility_fn: Callable[..., str | None],
    is_blocked_fn: Callable[[SkillRevisionView, SkillPolicyPort], bool],
    now: datetime,
) -> None:
    live_epoch = skills.current_restore_epoch()
    verified_revs: list[SkillRevisionView] = []
    if not policy.is_skill_serving_blocked_by_dr_lock(live_epoch):
        for rev in selected_revisions:
            fresh = skills.tx_read_revision_by_ref(tx, rev.ref)
            if fresh is None or is_blocked_fn(fresh, policy):
                continue
            pin_row = skills.tx_get_pin(tx, repo_id=repo_id, family_id=fresh.family_id)
            pin_ref: SkillRef | None = pin_row.ref if pin_row is not None else None
            inelig = eligibility_fn(
                skills, policy, rev=fresh, repo_id=repo_id, owner_id=owner_id,
                harness_id=principal.harness_id, is_head=skills.tx_is_revision_head(tx, fresh.ref),
                pin_ref=pin_ref, pin_loaded=True,
            )
            if inelig is None:
                verified_revs.append(fresh)
    skills.tx_record_skill_delivery(
        tx,
        delivery_id=delivery_id,
        task_id=task_id,
        owner_id=owner_id,
        repo_id=repo_id,
        checkout_id=checkout_id,
        principal_id=principal.principal_id,
        harness_id=principal.harness_id,
        os_name=skills.os_name,
        session_ref=None,
        selector_mode="work",
        query_text=query_text,
        revisions=verified_revs,
        now=now,
        restore_epoch=live_epoch,
        trust_generation=policy.trust_generation(),
    )
