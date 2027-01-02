"""Telemetry aggregation, project-content, lineage & signature guards for SP4-4 promotions."""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Protocol, final

from superbrain.application.privacy import PrivacyFilter
from superbrain.core._kernel_approval import (
    ApprovalChannel,
    ApprovalMessage,
    SignerRecord,
)
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import FilterPolicy, LineageRef, ResourceDigest, SkillRef, SkillScope, SkillStatus
from superbrain.domain.skills._project_content import check_project_content
from superbrain.domain.skills.classifier import classify_skill_risk
from superbrain.domain.skills.promotion import (
    PromotionSkillResource,
    compute_skill_closure_digests,
    promotion_risk_resources,
)
from superbrain.ports.approval import SshApprovalVerifierPort
from superbrain.ports.public_bundle import Provenance
from superbrain.ports.skills import SkillDefaultMetricsSummary, SkillPromotionGrantRecord, SkillResourceInput


class SkillResourceMetaLike(Protocol):
    @property
    def relpath(self) -> str: ...
    @property
    def digest(self) -> str: ...
    @property
    def executable(self) -> bool: ...


class SkillRevisionLike(Protocol):
    @property
    def ref(self) -> SkillRef: ...
    @property
    def family_id(self) -> str: ...
    @property
    def variant_key(self) -> str: ...
    @property
    def owner_id(self) -> str: ...
    @property
    def scope(self) -> SkillScope: ...
    @property
    def repo_key(self) -> str: ...
    @property
    def status(self) -> SkillStatus: ...
    @property
    def l1_ref(self) -> str: ...
    @property
    def resources(self) -> tuple[SkillResourceMetaLike, ...]: ...
    @property
    def high_risk(self) -> bool: ...
    @property
    def created_at(self) -> str: ...
    @property
    def activated_approval_id(self) -> str | None: ...


class PromotionStoreReadPort(Protocol):
    """Minimal read/content surface required from ``SkillStore`` by promotion evaluators."""

    def read_raw_promotion_telemetry(self, owner_id: str, ref: SkillRef) -> tuple[
        tuple[tuple[str, str, str, str, str, str, str], ...],
        tuple[tuple[str, str | None, str, str, str, int, str, str], ...],
        tuple[int, int, int],
    ]: ...

    def read_revision_content(
        self, ref: SkillRef, *, now: datetime, include_resources: bool = True
    ) -> tuple[bytes, dict[str, bytes]]: ...

    def verify_revision_closure_intact(self, ref: SkillRef, *, now: datetime) -> bool: ...

    def skill_lineage_sources(self, ref: SkillRef) -> tuple[frozenset[LineageRef], bool]: ...

    def resolve_skill_source_for_egress(self, ref: LineageRef) -> bool: ...

    def skill_provenance(self, ref: SkillRef) -> Provenance: ...

    def owner_evidence_ids(self, owner_id: str) -> frozenset[str]: ...


class PromotionPolicyReadPort(Protocol):
    """Minimal policy authority read checks required by promotion evaluators."""

    def trust_generation(self) -> int: ...
    def live_restore_epoch(self) -> int: ...
    def is_quarantined(self, digest: str) -> bool: ...
    def is_skill_revoked(
        self, *, skill_id: str, revision_epoch: int, revision: int, digest: str
    ) -> bool: ...
    def is_skill_serving_blocked_by_dr_lock(self, live_restore_epoch: int) -> bool: ...
    def repo_policy_flags(self, repo_id: str) -> tuple[str | None, bool, bool]: ...
    def signer(self, signer_id: str) -> SignerRecord | None: ...
    def owner_forbidden_identifiers(self, owner_id: str) -> frozenset[str]: ...


class PromotionGrantAuthorityPort(PromotionPolicyReadPort, Protocol):
    """Policy authority checks plus open/close ``skill_promotion_grants`` operations."""

    def read_skill_promotion_grant(self, grant_id: str) -> SkillPromotionGrantRecord | None: ...
    def end_skill_promotion_grant(
        self, grant_id: str, *, status: str, ended_at: str | None = None
    ) -> SkillPromotionGrantRecord: ...


def verify_restore_epoch_parity(skills_epoch: int, policy_epoch: int) -> None:
    """Fail closed when ``SkillStore`` and ``PolicyStore`` restore epochs diverge."""
    if skills_epoch != policy_epoch:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "stale_restore_epoch")


def verify_open_promotion_grant_before_commit(
    skills_epoch: int,
    policy: PromotionGrantAuthorityPort,
    *,
    grant_id: str,
    approval: ApprovalMessage,
    signer_id: str,
    channel: ApprovalChannel,
    signature: bytes | None,
    ssh_verifier: SshApprovalVerifierPort | None,
    operator_proof: VerifiedOperatorPromotionProof | None = None,
) -> None:
    """Re-verify open grant, restore epoch, trust generation, DR lock & signer right before store tx."""
    cur_grant = policy.read_skill_promotion_grant(grant_id)
    if cur_grant is None:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "promotion grant invalidated before store commit")
    if cur_grant.status == "invalidated_by_restore":
        raise BrainError(ErrorCode.REVISION_CONFLICT, "promotion grant invalidated by restore")
    if (
        cur_grant.status != "open"
        or cur_grant.restore_epoch != skills_epoch
        or cur_grant.trust_generation != policy.trust_generation()
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "promotion grant invalidated before store commit")
    if policy.is_skill_serving_blocked_by_dr_lock(skills_epoch):
        raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "policy_locked")
    verify_approval_signature(
        policy,
        approval=approval,
        signer_id=signer_id,
        channel=channel,
        signature=signature,
        ssh_verifier=ssh_verifier,
        operator_proof=operator_proof,
    )


def abort_uncommitted_promotion_grant(policy: PromotionGrantAuthorityPort, grant_id: str) -> None:
    """Abort ``grant_id`` iff it is still ``open``, never overwriting committed or invalidated grants."""
    cur = policy.read_skill_promotion_grant(grant_id)
    if cur is not None and cur.status == "open":
        policy.end_skill_promotion_grant(grant_id, status="aborted")


class SourceRestrictionsCheckPort(Protocol):
    """Optional external source restriction resolver (matches ``StoreSourceRestrictions``)."""

    def is_restricted(self, ref: LineageRef) -> bool: ...


def privacy_filter_check(
    privacy: PrivacyFilter, payload: dict[str, JsonValue], _extra: dict[str, JsonValue]
) -> tuple[int, int]:
    """Run ``PrivacyFilter.apply`` returning ``(redacted_count, stripped_keys_count)``."""
    safe = privacy.apply(payload, FilterPolicy(allow_code_tokens=True))
    return safe.redacted_count, safe.stripped_keys_count


def count_verified_project_read_acks(
    skills: PromotionStoreReadPort,
    *,
    owner_id: str,
    ref: SkillRef,
    repo_id: str | None = None,
) -> int:
    """Count unique verified MCP delivery ``ReadAck``s on ``project``-scoped deliveries."""
    acks, events, _ignored = skills.read_raw_promotion_telemetry(owner_id, ref)
    blocked = _blocked_receipt_ids(events)
    seen_rec: set[str] = set()
    seen_ack: set[str] = set()
    total = 0
    for receipt_id, ack_id, r_repo, _r_task, _d_at, d_scope, d_stat in acks:
        if d_scope != "project" or d_stat != "active":
            continue
        if repo_id is not None and r_repo != repo_id:
            continue
        if receipt_id in blocked or receipt_id in seen_rec or ack_id in seen_ack:
            continue
        seen_rec.add(receipt_id)
        seen_ack.add(ack_id)
        total += 1
    return total


def _blocked_receipt_ids(
    events: Sequence[tuple[str, str | None, str, str, str, int, str, str]],
) -> set[str]:
    blocked: set[str] = set()
    for _ev_id, _deliv_id, receipt_id, _scope, _stat, loc_excl, raw_det, _rec_at in events:
        if not receipt_id:
            continue
        if loc_excl != 0:
            blocked.add(receipt_id)
            continue
        try:
            det = json.loads(raw_det)
        except ValueError:
            continue
        if isinstance(det, dict) and (
            det.get("admitted") is False
            or det.get("dormant_at_record") is True
            or det.get("read_mode") == "explicit"
            or det.get("channel") == "local_file"
        ):
            blocked.add(receipt_id)
    return blocked


def _count_owner_outcomes(
    events: Sequence[tuple[str, str | None, str, str, str, int, str, str]],
    *,
    valid_ack_receipts: frozenset[str],
    cutoff: datetime | None,
) -> tuple[int, int]:
    seen_events: set[str] = set()
    succeeded = 0
    total = 0
    for ev_id, deliv_id, rec_id, d_scope, d_stat, loc_excl, raw_det, rec_at in events:
        if ev_id in seen_events:
            continue
        seen_events.add(ev_id)
        if deliv_id is None or d_scope != "owner" or d_stat != "active" or loc_excl != 0:
            continue
        if cutoff is not None and datetime.fromisoformat(rec_at.replace("Z", "+00:00")) > cutoff:
            continue
        try:
            det = json.loads(raw_det)
        except ValueError:
            continue
        if not isinstance(det, dict) or det.get("admitted") is False or det.get("dormant_at_record") is True:
            continue
        if det.get("channel") == "local_file" or det.get("read_mode") == "explicit":
            continue
        src = det.get("applied_read_source")
        if src is not None and src != "delivery":
            continue
        if src is None and rec_id not in valid_ack_receipts:
            continue
        outcome = det.get("outcome")
        if outcome == "success":
            succeeded += 1
            total += 1
        elif outcome == "failure":
            total += 1
    return succeeded, total


def summarize_default_metrics(
    skills: PromotionStoreReadPort,
    *,
    owner_id: str,
    candidate_ref: SkillRef,
    default_ref: SkillRef | None,
    cutoff: datetime | None = None,
) -> SkillDefaultMetricsSummary:
    """Aggregate verified MCP ReadAcks, exclusions, diversity & success counts for default switch."""
    acks, cand_events, (ignored_served, ignored_local, ignored_explicit) = skills.read_raw_promotion_telemetry(
        owner_id, candidate_ref
    )
    blocked = _blocked_receipt_ids(cand_events)
    seen_rec: set[str] = set()
    seen_ack: set[str] = set()
    repos: set[str] = set()
    tasks: set[str] = set()
    valid_count = 0
    for receipt_id, ack_id, r_repo, r_task, d_at, d_scope, d_stat in acks:
        if d_scope != "owner" or d_stat != "active":
            continue
        if receipt_id in blocked or receipt_id in seen_rec or ack_id in seen_ack:
            continue
        if cutoff is not None and datetime.fromisoformat(d_at.replace("Z", "+00:00")) > cutoff:
            continue
        seen_rec.add(receipt_id)
        seen_ack.add(ack_id)
        repos.add(r_repo)
        tasks.add(r_task)
        valid_count += 1
    cand_ok, cand_tot = _count_owner_outcomes(
        cand_events, valid_ack_receipts=frozenset(seen_rec), cutoff=cutoff
    )
    if default_ref is not None:
        def_acks, def_events, _def_ign = skills.read_raw_promotion_telemetry(owner_id, default_ref)
        def_blocked = _blocked_receipt_ids(def_events)
        def_valid_rec = frozenset(
            rcpt_id
            for rcpt_id, _aid, _rr, _rt, d_at, d_scope, d_stat in def_acks
            if d_scope == "owner"
            and d_stat == "active"
            and rcpt_id not in def_blocked
            and (cutoff is None or datetime.fromisoformat(d_at.replace("Z", "+00:00")) <= cutoff)
        )
        def_ok, def_tot = _count_owner_outcomes(def_events, valid_ack_receipts=def_valid_rec, cutoff=cutoff)
    else:
        def_ok, def_tot = 0, 0
    return SkillDefaultMetricsSummary(
        valid_read_ack_count=valid_count,
        distinct_repos=len(repos),
        distinct_tasks=len(tasks),
        ignored_served_only_count=ignored_served,
        ignored_local_file_count=ignored_local,
        ignored_explicit_read_count=ignored_explicit,
        candidate_succeeded_count=cand_ok,
        candidate_total_count=cand_tot,
        default_succeeded_count=def_ok,
        default_total_count=def_tot,
    )


def has_restricted_skill_lineage(
    skills: PromotionStoreReadPort,
    ref: SkillRef,
    *,
    policy: PromotionPolicyReadPort | None = None,
    restrictions: SourceRestrictionsCheckPort | None = None,
    extra_lineage: Sequence[LineageRef] = (),
) -> bool:
    """Return True if ``ref`` depends on unknown or restricted skill/evidence lineage sources."""
    anc_blocked = getattr(skills, "has_blocked_skill_ancestors", None)
    if callable(anc_blocked) and anc_blocked(ref):
        return True
    sources, has_unknown = skills.skill_lineage_sources(ref)
    if has_unknown:
        return True
    ev_getter = getattr(skills, "read_skill_evidence_lineage", None)
    ev_sources: tuple[LineageRef, ...] = ()
    if callable(ev_getter):
        res_ev = ev_getter(ref)
        if isinstance(res_ev, tuple) and len(res_ev) == 2:
            ev_list, ev_missing = res_ev
            if ev_missing:
                return True
            if isinstance(ev_list, tuple):
                ev_sources = ev_list
    tomb_fn = None if policy is None else getattr(policy, "is_tombstoned", None)
    for src in (*sources, *ev_sources, *extra_lineage):
        if src.source.kind == "skill" and not skills.resolve_skill_source_for_egress(src):
            return True
        if policy is not None:
            if policy.is_quarantined(src.source.digest):
                return True
            if src.source.kind == "skill" and src.source.revision_epoch is not None and policy.is_skill_revoked(
                skill_id=src.source.id, revision_epoch=src.source.revision_epoch,
                revision=src.source.revision, digest=src.source.digest,
            ):
                return True
            if callable(tomb_fn) and (tomb_fn("event", src.source.id) or tomb_fn(src.source.kind, src.source.id)):
                return True
        if restrictions is not None and restrictions.is_restricted(src):
            return True
    return False


def may_not_leave_project(
    skills: PromotionStoreReadPort,
    ref: SkillRef,
    *,
    policy: PromotionPolicyReadPort,
    restrictions: SourceRestrictionsCheckPort | None = None,
    extra_lineage: Sequence[LineageRef] = (),
) -> bool:
    """Not known counts as not allowed: every record between ``ref`` and its sources must be there and readable."""
    found = skills.skill_provenance(ref)
    return bool(found.unknown) or has_restricted_skill_lineage(
        skills, ref, policy=policy, restrictions=restrictions, extra_lineage=(*found.sources, *extra_lineage)
    )


def forbidden_identifiers_for_owner(
    skills: PromotionStoreReadPort, policy: PromotionPolicyReadPort, owner_id: str
) -> frozenset[str]:
    """Union policy identifiers (store, repos, principals, machines, checkouts) with private evidence IDs."""
    return policy.owner_forbidden_identifiers(owner_id) | skills.owner_evidence_ids(owner_id)


def assess_promotion_risk(
    skill_md_text: str, resources: Sequence[tuple[str, bytes, bool]]
) -> tuple[bool, bool, bool]:
    """Run ``classify_skill_risk`` returning ``(high_risk, indirect_command, any_exec)``."""
    import posixpath

    from superbrain.core._kernel_skills import MAX_RESOURCE_BYTES

    res_inputs: list[SkillResourceInput] = []
    any_exec = False
    for name, content, executable in resources:
        if executable:
            any_exec = True
        eff_name = f"{name}.txt" if (not executable and posixpath.splitext(name)[1] == "") else name
        if len(content) <= MAX_RESOURCE_BYTES:
            res_inputs.append(
                SkillResourceInput(
                    name=eff_name,
                    encoding="utf-8",
                    content=content.decode("utf-8", errors="replace"),
                    executable=executable,
                )
            )
        else:
            raw_text = content.decode("utf-8", errors="replace")
            for start in range(0, len(raw_text), 16_384):
                res_inputs.append(
                    SkillResourceInput(
                        name=eff_name, encoding="utf-8", content=raw_text[start : start + 16_384], executable=executable
                    )
                )
    if len(skill_md_text.encode("utf-8", errors="replace")) <= MAX_RESOURCE_BYTES:
        assess = classify_skill_risk(skill_md_text=skill_md_text, resources=tuple(res_inputs))
        return assess.high_risk, assess.indirect_command, any_exec
    high_risk = "\x00" in skill_md_text or skill_md_text.lstrip().startswith("#!")
    indirect_command = high_risk
    for start in range(0, len(skill_md_text), 16_384):
        part = classify_skill_risk(
            skill_md_text=skill_md_text[start : start + 16_384],
            resources=tuple(res_inputs) if start == 0 else (),
        )
        high_risk = high_risk or part.high_risk
        indirect_command = indirect_command or part.indirect_command
    return high_risk, indirect_command, any_exec


def load_verified_promotion_resources(
    skills: PromotionStoreReadPort,
    policy: PromotionPolicyReadPort,
    *,
    ref: SkillRef,
    l1_ref: str,
    resources_meta: Sequence[SkillResourceMetaLike],
    now: datetime,
    forbidden_identifiers: frozenset[str],
    privacy: PrivacyFilter,
    restrictions: SourceRestrictionsCheckPort | None = None,
    extra_lineage: Sequence[LineageRef] = (),
    check_content: bool = True,
) -> tuple[tuple[PromotionSkillResource, ...], tuple[ResourceDigest, ...], bool]:
    """Verify closure integrity, quarantine, revocation, lineage & section 8.7 project-content gate."""
    if policy.is_skill_revoked(
        skill_id=ref.skill_id, revision_epoch=ref.revision_epoch, revision=ref.revision, digest=ref.digest
    ):
        raise BrainError(ErrorCode.QUARANTINED, f"skill_revoked:{ref.skill_id}")
    if policy.is_quarantined(ref.digest) or policy.is_quarantined(l1_ref):
        raise BrainError(ErrorCode.QUARANTINED, f"resource_quarantined:{ref.skill_id}")
    for meta in resources_meta:
        if meta.digest and policy.is_quarantined(meta.digest):
            raise BrainError(ErrorCode.QUARANTINED, f"resource_quarantined:{ref.skill_id}")
    if may_not_leave_project(skills, ref, policy=policy, restrictions=restrictions, extra_lineage=extra_lineage):
        raise BrainError(ErrorCode.QUARANTINED, f"lineage_restricted:{ref.skill_id}")
    if not skills.verify_revision_closure_intact(ref, now=now):
        raise BrainError(ErrorCode.REVISION_CONFLICT, f"resource_closure_changed:{ref.skill_id}")

    skill_md_bytes, res_bytes_map = skills.read_revision_content(ref, now=now, include_resources=True)
    if digest_bytes(skill_md_bytes) != l1_ref:
        raise BrainError(ErrorCode.REVISION_CONFLICT, f"resource_closure_changed:{ref.skill_id}")

    skill_md_text = skill_md_bytes.decode("utf-8", errors="replace")
    resources: list[PromotionSkillResource] = [PromotionSkillResource("SKILL.md", skill_md_bytes)]
    has_scripted = False
    for meta in resources_meta:
        content = res_bytes_map.get(meta.relpath)
        if content is None or digest_bytes(content) != meta.digest:
            raise BrainError(ErrorCode.REVISION_CONFLICT, f"resource_closure_changed:{ref.skill_id}")
        hi, ind, ex = assess_promotion_risk(skill_md_text, ((meta.relpath, content, meta.executable),))
        if ex or hi:
            has_scripted = True
        resources.append(
            PromotionSkillResource(meta.relpath, content, executable=meta.executable, command_reference=ind)
        )
    if not has_scripted:
        hi_md, _ind_md, _ = assess_promotion_risk(skill_md_text, ())
        has_scripted = hi_md

    res_tuple = tuple(sorted(resources, key=lambda r: r.name))
    if check_content:
        hits = check_project_content(
            res_tuple,
            forbidden_identifiers=forbidden_identifiers,
            privacy_check=lambda p, e: privacy_filter_check(privacy, p, e),
        )
        if hits:
            raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")
    return res_tuple, compute_skill_closure_digests(res_tuple), has_scripted


def check_scripted_risk_agreement(
    approval: ApprovalMessage,
    resources: Sequence[PromotionSkillResource],
    *,
    scripted: bool = False,
    skill_id: str = "",
) -> None:
    """Refuse approval if executable/command-ref resource risk exceeds ``approval.risk_level``."""
    expected_resources = promotion_risk_resources(resources, scripted=scripted)
    if len(expected_resources) > 1:
        from superbrain.core._kernel_approval import RiskLevel

        if approval.risk_level is not RiskLevel.HIGH:
            suffix = f":{skill_id}" if skill_id else ""
            raise BrainError(ErrorCode.INVALID_INPUT, f"unactivated_scripted_resource{suffix}")


_OPERATOR_PROOF_SEAL = object()


@final
class VerifiedOperatorPromotionProof:
    """Opaque proof minted exclusively by ``OperatorService`` after ``verify_pending``."""

    __slots__ = ("_seal", "_msg_bytes", "_signer_id", "_channel")
    _seal: object
    _msg_bytes: bytes
    _signer_id: str
    _channel: ApprovalChannel

    def __init_subclass__(cls, **_kwargs: object) -> None:
        raise TypeError("VerifiedOperatorPromotionProof cannot be subclassed")

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        raise BrainError(ErrorCode.UNAUTHENTICATED, "caller-forged operator proof")

    @classmethod
    def _mint(
        cls,
        *,
        seal: object,
        approval: ApprovalMessage,
        signer_id: str,
        channel: ApprovalChannel,
    ) -> VerifiedOperatorPromotionProof:
        if cls is not VerifiedOperatorPromotionProof or seal is not _OPERATOR_PROOF_SEAL:
            raise BrainError(ErrorCode.UNAUTHENTICATED, "caller-forged operator proof")
        obj = object.__new__(cls)
        obj._seal = seal
        obj._msg_bytes = approval.canonical_bytes()
        obj._signer_id = signer_id
        obj._channel = channel
        return obj

    def matches(self, *, approval: ApprovalMessage, signer_id: str, channel: ApprovalChannel) -> bool:
        """Return True iff sealed and bound to the exact canonical approval message, signer, and channel."""
        return (
            self._seal is _OPERATOR_PROOF_SEAL
            and self._msg_bytes == approval.canonical_bytes()
            and self._signer_id == signer_id
            and self._channel is channel
        )


def _mint_verified_operator_proof(
    *, approval: ApprovalMessage, signer_id: str, channel: ApprovalChannel
) -> VerifiedOperatorPromotionProof:
    return VerifiedOperatorPromotionProof._mint(
        seal=_OPERATOR_PROOF_SEAL, approval=approval, signer_id=signer_id, channel=channel
    )


def verify_approval_signature(
    policy: PromotionPolicyReadPort,
    *,
    approval: ApprovalMessage,
    signer_id: str,
    channel: ApprovalChannel,
    signature: bytes | None,
    ssh_verifier: SshApprovalVerifierPort | None,
    operator_proof: VerifiedOperatorPromotionProof | None = None,
) -> None:
    """Verify live signer active state & cryptographic SSH (or verified operator) signature."""
    signer = policy.signer(signer_id)
    if signer is None:
        raise BrainError(ErrorCode.UNAUTHENTICATED, "invalid_approval_signature: unknown signer")
    if signer.owner_id != approval.owner_id:
        raise BrainError(ErrorCode.IDENTITY_MISMATCH, "signer owner mismatch")
    if signer.revoked:
        raise BrainError(ErrorCode.UNAUTHENTICATED, "invalid_approval_signature: signer_revoked")
    if signer.channel is not channel:
        raise BrainError(ErrorCode.UNAUTHENTICATED, "invalid_approval_signature: signer channel mismatch")
    if operator_proof is not None:
        if type(operator_proof) is not VerifiedOperatorPromotionProof or not operator_proof.matches(
            approval=approval, signer_id=signer_id, channel=channel
        ):
            raise BrainError(
                ErrorCode.UNAUTHENTICATED, "invalid_approval_signature: forged or mismatched operator proof"
            )
        return
    if channel in (ApprovalChannel.SSH_KEY, ApprovalChannel.SSH_SK, ApprovalChannel.SSH_SK_VERIFIED):
        if ssh_verifier is None:
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "ssh verifier required for promotion approval")
        if signature is None:
            raise BrainError(ErrorCode.UNAUTHENTICATED, "invalid_approval_signature: missing approval signature")
        ssh_verifier.verify(approval, channel=channel, public_key=signer.public_key, signature=signature)
        return
    raise BrainError(ErrorCode.UNAUTHENTICATED, "non-ssh promotion approval requires verified operator channel")


def collect_policy_digests_ok(policy: PromotionPolicyReadPort, digests: Iterable[str]) -> None:
    """Raise ``QUARANTINED`` if any digest in ``digests`` is currently quarantined."""
    for dig in digests:
        if policy.is_quarantined(dig):
            raise BrainError(ErrorCode.QUARANTINED, "resource_quarantined")
