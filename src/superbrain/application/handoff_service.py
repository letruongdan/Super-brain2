"""SP2-4 KernelToolDomain for ``prepare_task``, ``get_artifact``, and ``submit_episode``."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime

from superbrain.application import _handoff_prepare, _handoff_render
from superbrain.application._lessons_delivery import (
    LESSON_RESULT_KIND,
    add_found_lessons,
    describe_lesson_send,
    render_get_lesson,
)
from superbrain.application._lessons_feedback import record_useful
from superbrain.application.dispatch import KernelToolDomain, PreparedEffect
from superbrain.application.lessons import LESSON_REF_KIND
from superbrain.application.lineage import resolve_binding
from superbrain.application.privacy import PrivacyFilter
from superbrain.application.skill_review import SkillReviewService
from superbrain.application.skills import SkillService
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    ArtifactSendSpec,
    Call,
    CallContext,
    ObjectRef,
    Principal,
    RepoFlags,
    ResourceDigest,
    Scope,
    StoredResult,
    WorkspaceSelector,
    require_non_negative_int,
    require_opaque_id,
    require_positive_int,
)
from superbrain.domain.continuity.handoff_model import HandoffFence
from superbrain.domain.continuity.rendering import (
    render_handoff_l0,
    select_discover_items,
)
from superbrain.ports.clock import Clock
from superbrain.ports.handoff import (
    ArtifactGetRecord,
    DiscoverEntry,
    HandoffStorePort,
    ResumeRefSpec,
    SeenHandoffSpec,
)
from superbrain.ports.kernel import KernelPolicyPort, KernelSendAttemptPort, KernelTx
from superbrain.ports.lesson_store import FeedbackSource, LessonStorePort

_DEFAULT_BUDGET_TOKENS = 4000
_AFTER_DISCOVER = (
    "No lessons or skills were looked up. Before any work, read-only work too, call prepare_task again with "
    "description and idempotency_key in place of mode: that call returns them. "
    "To read a handoff listed here, call get_artifact with the task_id beside it."
)
_UNAVAILABLE_SECTION_CODES: tuple[str, ...] = (
    "skills_unavailable",
    "lessons_unavailable",
    "context_unavailable",
    "finishing_gates_unavailable",
)
_CONTINUITY_TRUNCATED_CODE = "continuity_truncated"
_SNAPSHOT_UNAVAILABLE_CODE = "snapshot_unavailable"


def _discover_entries_to_dicts(entries: Sequence[DiscoverEntry]) -> list[dict[str, JsonValue]]:
    items: list[dict[str, JsonValue]] = []
    for entry in entries:
        if entry.status == "redacted":
            items.append(
                {
                    "kind": "handoff",
                    "id": entry.artifact_id,
                    "status": "redacted",
                    "reason": entry.reason or "redacted",
                }
            )
        else:
            items.append(
                {
                    "kind": "handoff",
                    "id": entry.artifact_id,
                    "task_id": entry.task_id,
                    "revision_epoch": entry.revision_epoch,
                    "revision": entry.revision,
                    "digest": entry.digest,
                    "summary": entry.summary,
                    "status": "ok",
                }
            )
    return items


def _selector_from_args(args: Mapping[str, JsonValue]) -> WorkspaceSelector:
    raw_hint = args.get("workspace_hint")
    raw_ws = args.get("workspace_id")
    raw_chk = args.get("checkout_id")
    raw_snap = args.get("source_snapshot_id")
    return WorkspaceSelector(
        workspace_hint=raw_hint if isinstance(raw_hint, str) else None,
        workspace_id=raw_ws if isinstance(raw_ws, str) else None,
        checkout_id=raw_chk if isinstance(raw_chk, str) else None,
        source_snapshot_id=raw_snap if isinstance(raw_snap, str) else None,
    )


def _parse_resume_ref(raw: JsonValue | None) -> ResumeRefSpec | None:
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid resume_ref")
    raw_fence = raw.get("fence")
    if not isinstance(raw_fence, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid resume_ref fence")
    fence = HandoffFence(
        restore_epoch=require_non_negative_int(raw_fence.get("restore_epoch")),
        writer_generation=require_non_negative_int(raw_fence.get("writer_generation")),
    )
    raw_receipt = raw.get("served_receipt_id")
    served_receipt_id = (
        require_opaque_id(raw_receipt, label="served_receipt_id") if raw_receipt is not None else None
    )
    return ResumeRefSpec(
        artifact_id=require_opaque_id(raw.get("artifact_id"), label="artifact_id"),
        revision=require_positive_int(raw.get("revision")),
        handoff_revision=require_non_negative_int(raw.get("handoff_revision")),
        fence=fence,
        served_receipt_id=served_receipt_id,
    )


def _parse_seen_refs(raw: JsonValue | None) -> tuple[SeenHandoffSpec, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid seen_handoff_refs")
    out: list[SeenHandoffSpec] = []
    for item in raw:
        if not isinstance(item, Mapping):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid seen_handoff_refs item")
        dig = item.get("digest")
        if not isinstance(dig, str) or not dig:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid seen_handoff_refs digest")
        out.append(
            SeenHandoffSpec(
                artifact_id=require_opaque_id(item.get("artifact_id"), label="artifact_id"),
                revision_epoch=require_non_negative_int(item.get("revision_epoch")),
                revision=require_positive_int(item.get("revision")),
                digest=dig,
            )
        )
    return tuple(out)


def _with_lesson_id(rendered: dict[str, JsonValue], result: StoredResult) -> dict[str, JsonValue]:
    """Name the lesson this submission stored or joined. It is part of the stored result, so a retry repeats it."""
    ids: list[JsonValue] = [ref.id for ref in result.refs if ref.kind == LESSON_REF_KIND]
    return {**rendered, "candidate_lesson_id": ids[0]} if ids else rendered


class HandoffKernelDomain(KernelToolDomain):
    """Production ``KernelToolDomain`` serving ``prepare_task``, ``get_artifact``, and ``submit_episode``."""

    def __init__(
        self,
        *,
        handoffs: HandoffStorePort,
        policy: KernelPolicyPort,
        clock: Clock,
        send_attempts: KernelSendAttemptPort | None = None,
        privacy_filter: PrivacyFilter | None = None,
        skills: SkillService | None = None,
        skill_review: SkillReviewService | None = None,
        lessons: LessonStorePort | None = None,
    ) -> None:
        self._handoffs = handoffs
        self._policy = policy
        self._clock = clock
        self._send_attempts = send_attempts
        self._privacy = privacy_filter if privacy_filter is not None else PrivacyFilter()
        self._skills = skills
        self._skill_review = skill_review
        self._lessons = lessons

    def rebind(
        self,
        *,
        handoffs: HandoffStorePort,
        policy: KernelPolicyPort,
        send_attempts: KernelSendAttemptPort | None = None,
        skills: SkillService | None = None,
        skill_review: SkillReviewService | None = None,
        lessons: LessonStorePort | None = None,
    ) -> None:
        """Point subsequent operations at restored store/policy adapters."""
        self._handoffs = handoffs
        self._policy = policy
        self._send_attempts = send_attempts
        if skills is not None:
            self._skills = skills
        if skill_review is not None:
            self._skill_review = skill_review
        if lessons is not None:
            self._lessons = lessons

    def supports_tool(self, tool: str, *, deep: bool = False) -> bool:
        # get_health(deep=true) belongs to the daemon doctor runner (SP1-I4), which also renders SP2-5 replays
        return (
            tool
            in {
                "prepare_task",
                "search_knowledge",
                "get_artifact",
                "submit_episode",
                "record_outcome",
                "request_improvement",
            }
            and not deep
        )

    def _repo_flags(self, repo_id: str) -> RepoFlags:
        snap = self._policy.snapshot()
        repo_pol = snap.repo_policies.get(repo_id)
        if repo_pol is None:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        return RepoFlags.from_repo_policy(repo_pol)

    def execute_readonly(self, call: Call, ctx: CallContext) -> dict[str, JsonValue]:
        if call.tool == "search_knowledge":
            if self._skills is None:
                raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
            repo_id = require_opaque_id(call.arguments.get("workspace_id"), label="workspace_id")
            if call.selected_scope is not None and call.selected_scope.repo_id != repo_id:
                raise BrainError(ErrorCode.NOT_FOUND, "not found")
            if not self._policy.allows(
                ctx.principal,
                call.selected_scope if call.selected_scope is not None else Scope(repo_id, None),
                action="search_knowledge",
            ):
                raise BrainError(ErrorCode.NOT_FOUND, "not found")
            query = str(call.arguments.get("query", ""))
            raw_limit = call.arguments.get("limit", 20)
            if type(raw_limit) is not int or raw_limit < 1 or raw_limit > 100:
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid limit")
            found = self._skills.search_knowledge(
                owner_id=ctx.principal.owner_id,
                repo_id=repo_id,
                harness_id=ctx.principal.harness_id,
                query=query,
                limit=raw_limit,
            )
            if self._lessons is None:
                return found
            return add_found_lessons(
                self._lessons, found, owner_id=ctx.principal.owner_id, repo_id=repo_id, query=query, limit=raw_limit
            )
        if call.tool != "prepare_task" or call.arguments.get("mode", "work") != "discover":
            raise BrainError(ErrorCode.INVALID_INPUT, "unsupported readonly tool")
        binding = resolve_binding(
            ctx.principal,
            _selector_from_args(call.arguments),
            self._policy,
            selected_scope=call.selected_scope,
        )
        raw_tid = call.arguments.get("task_id")
        task_id = require_opaque_id(raw_tid, label="task_id") if raw_tid is not None else None
        raw_budget = call.arguments.get("context_budget_tokens", _DEFAULT_BUDGET_TOKENS)
        budget_tokens = raw_budget if type(raw_budget) is int and raw_budget >= 1 else _DEFAULT_BUDGET_TOKENS
        entries = self._handoffs.list_discover(
            principal_id=ctx.principal.principal_id,
            owner_id=ctx.principal.owner_id,
            repo_id=binding.repo_id,
            checkout_id=binding.checkout_id,
            task_id=task_id,
            now=self._clock.now(),
            render_l0=render_handoff_l0,
        )
        selected, truncated = select_discover_items(
            _discover_entries_to_dicts(entries),
            budget_tokens=budget_tokens,
        )
        degraded: list[JsonValue] = list(_UNAVAILABLE_SECTION_CODES)
        if truncated:
            degraded.append(_CONTINUITY_TRUNCATED_CODE)
        return {
            "workspace_id": binding.repo_id,
            "checkout_id": binding.checkout_id,
            "continuity": list(selected[:3]),
            "degraded_codes": degraded,
            "next_step": _AFTER_DISCOVER,
        }

    def prepare_mutation(self, call: Call, ctx: CallContext, *, now: datetime) -> PreparedEffect:
        if call.tool == "prepare_task":
            return self._prepare_work_task(call, ctx, now=now)
        if call.tool == "get_artifact":
            return self._prepare_get_artifact(call, ctx, now=now)
        if call.tool == "submit_episode":
            return self._prepare_submit_episode(call, ctx, now=now)
        if call.tool == "record_outcome":
            if self._skills is None:
                raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
            blobs, apply_fn = self._skills.prepare_record_outcome(
                call, ctx, now=now, also=self._lessons_applied(call, now)
            )
            return PreparedEffect(blobs=blobs, apply=apply_fn)
        if call.tool == "request_improvement":
            job_kind = call.arguments.get("job_kind", "improvement")
            if job_kind != "skill_review" or self._skill_review is None:
                raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
            return self._skill_review.prepare_mcp_request_improvement(
                call, ctx, selected_scope=call.selected_scope, now=now
            )
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")

    def _lessons_applied(self, call: Call, now: datetime) -> Callable[[KernelTx, FeedbackSource], None] | None:
        """Counts the lessons a successful outcome names as applied, where the repository lets agents store things."""
        lessons, raw = self._lessons, call.arguments.get("applied_refs")
        if lessons is None or call.arguments.get("outcome") != "success" or not isinstance(raw, list):
            return None

        def count(tx: KernelTx, source: FeedbackSource) -> None:
            if self._repo_flags(source.repo_id).manual_submission:
                refs = [ObjectRef.from_dict(item) for item in raw if isinstance(item, Mapping)]
                if named := [ref for ref in refs if ref.kind == LESSON_REF_KIND]:
                    record_useful(lessons, tx, named, source, now=now)

        return count

    def _prepare_work_task(self, call: Call, ctx: CallContext, *, now: datetime) -> PreparedEffect:
        return _handoff_prepare._prepare_work_task(self, call, ctx, now=now)

    def _prepare_get_artifact(self, call: Call, ctx: CallContext, *, now: datetime) -> PreparedEffect:
        return _handoff_prepare._prepare_get_artifact(self, call, ctx, now=now)

    def _prepare_submit_episode(self, call: Call, ctx: CallContext, *, now: datetime) -> PreparedEffect:
        return _handoff_prepare._prepare_submit_episode(self, call, ctx, now=now)

    def render_stored(
        self,
        result: StoredResult,
        principal: Principal,
        *,
        selected_scope: Scope | None,
    ) -> dict[str, JsonValue]:
        if not result.refs:
            raise BrainError(ErrorCode.INVALID_INPUT, "stored result missing refs")
        kind = result.refs[0].kind
        if kind == "delivery_result":
            return self._render_delivery(result.result_id, principal, selected_scope=selected_scope)
        if kind == "artifact_result":
            return self._render_artifact(result.result_id, principal, selected_scope=selected_scope)
        if kind == "skill_artifact_result":
            if self._skills is None:
                raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
            return self._skills.render_get_artifact(result.result_id, principal, selected_scope=selected_scope)
        if kind == LESSON_RESULT_KIND:
            if self._lessons is None:
                raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
            record = self._read_lesson_get(result.result_id, principal, selected_scope=selected_scope)
            return render_get_lesson(self._lessons, record)
        if kind == "episode_result":
            rendered = self._render_episode(result.result_id, principal, selected_scope=selected_scope)
            return _with_lesson_id(rendered, result)
        if kind == "skill_episode_result":
            if self._skills is None:
                raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
            rendered = self._skills.render_episode_outcome(result.result_id, principal, selected_scope=selected_scope)
            return _with_lesson_id(rendered, result)
        if kind == "outcome_result":
            if self._skills is None:
                raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
            return self._skills.render_outcome_result(result.result_id, principal, selected_scope=selected_scope)
        if kind == "improvement_result":
            if self._skill_review is None:
                raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
            return self._skill_review.render_request_improvement(
                result.result_id, principal, selected_scope=selected_scope
            )
        raise BrainError(ErrorCode.INVALID_INPUT, f"unsupported stored ref kind: {kind}")

    def _read_lesson_get(
        self, result_id: str, principal: Principal, *, selected_scope: Scope | None
    ) -> ArtifactGetRecord:
        record = self._handoffs.read_artifact_get(
            result_id, owner_id=principal.owner_id, principal_id=principal.principal_id, selected_scope=selected_scope
        )
        scope = Scope(record.repo_id, record.checkout_id)
        if record.principal_id != principal.principal_id or not self._policy.allows(
            principal, scope, action="get_artifact"
        ):
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        return record

    def _render_delivery(
        self,
        delivery_id: str,
        principal: Principal,
        *,
        selected_scope: Scope | None,
    ) -> dict[str, JsonValue]:
        return _handoff_render._render_delivery(self, delivery_id, principal, selected_scope=selected_scope)

    def _render_artifact(
        self,
        result_id: str,
        principal: Principal,
        *,
        selected_scope: Scope | None,
    ) -> dict[str, JsonValue]:
        return _handoff_render._render_artifact(self, result_id, principal, selected_scope=selected_scope)

    def _render_episode(
        self,
        episode_id: str,
        principal: Principal,
        *,
        selected_scope: Scope | None,
    ) -> dict[str, JsonValue]:
        return _handoff_render._render_episode(self, episode_id, principal, selected_scope=selected_scope)

    def describe_artifact_send(
        self,
        result: StoredResult,
        rendered: Mapping[str, JsonValue],
        principal: Principal,
        *,
        selected_scope: Scope | None,
    ) -> ArtifactSendSpec | None:
        if not result.refs:
            return None
        if result.refs[0].kind == "skill_artifact_result":
            if self._skills is None:
                return None
            return self._skills.describe_artifact_send(result, rendered, principal)
        if result.refs[0].kind == LESSON_RESULT_KIND:
            record = self._read_lesson_get(result.result_id, principal, selected_scope=selected_scope)
            return describe_lesson_send(result, record, rendered)
        if result.refs[0].kind != "artifact_result":
            return None
        if rendered.get("status") != "ok":
            return None
        rec = self._handoffs.read_artifact_get(
            result.result_id,
            owner_id=principal.owner_id,
            principal_id=principal.principal_id,
            selected_scope=selected_scope,
        )
        raw_resources = rendered.get("resources")
        if not isinstance(raw_resources, list) or not raw_resources:
            return None
        digests: list[ResourceDigest] = []
        for item in raw_resources:
            if not isinstance(item, Mapping):
                continue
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
            artifact_id=rec.artifact_id,
            revision=rec.revision,
            level=rec.level,
            revision_epoch=rec.revision_epoch,
            resource_digests=tuple(digests),
        )


__all__ = ["HandoffKernelDomain"]
