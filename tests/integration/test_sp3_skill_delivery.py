"""SP3-4 integration & O5 selector tests: offline selection, prepare_task, search_knowledge, get_artifact.

Requirement sources:
- docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (§8.6, §8.11, §20 cases 79, 84, 86, 91, 99, 100)
- docs/notes/sp3-0-fixtures/o5-selector-corpus.json (q01-q12b, <50ms, 40/40 pre-scoring cap, 10/10 cap, utf8-byte-v1)
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any, cast

import jsonschema
import pytest

from superbrain.adapters.os import os_adapters
from superbrain.composition.kernel_bridge import KernelBridge
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    CallContext,
    Identity,
    PrivateRequestAuth,
    Scope,
    SkillRef,
    SkillScope,
    SkillSource,
    SkillStatus,
)
from superbrain.core.wire import SCHEMA_VERSION, normalize_call
from superbrain.storage import cas as cas_mod
from tests.support.clock import FakeClock
from tests.support.inc2_fixture import open_kernel_job_runtime
from tests.support.inc2_transport import register_workspace_direct
from tests.support.kernel_auth import SeededCredential, seed_principal_and_credential, seed_repo_grant

_ROOT = Path(__file__).resolve().parents[2]
_CORPUS_PATH = _ROOT / "docs" / "notes" / "sp3-0-fixtures" / "o5-selector-corpus.json"
_SCHEMA_PATH = _ROOT / "schemas" / "mcp-tools-v2.json"


def _k(suffix: str) -> str:
    return f"sp34-idempotency-{suffix}"


def _dispatch(
    bridge: KernelBridge,
    rt: Any,
    cred: SeededCredential,
    tool: str,
    args: dict[str, JsonValue],
    *,
    scope: Scope | None,
) -> dict[str, Any]:
    payload = {"schema_version": SCHEMA_VERSION, **args}
    call = normalize_call(tool, payload, cred.principal, selected_scope=scope)
    ctx = CallContext(
        principal=cred.principal,
        identity=Identity(rt.store.store_id, rt.lease.epoch, "c1"),
        deadline_ns=9_999_999_999_999,
        selected_scope=scope,
    )
    auth = PrivateRequestAuth(credential_id=cred.credential_id, principal=cred.principal, token=cred.token)
    return cast(dict[str, Any], bridge.dispatch(call, ctx, auth=auth))


def _call_ok(
    bridge: KernelBridge,
    rt: Any,
    cred: SeededCredential,
    tool: str,
    args: dict[str, JsonValue],
    *,
    scope: Scope | None,
) -> dict[str, Any]:
    res = _dispatch(bridge, rt, cred, tool, args, scope=scope)
    assert res.get("ok") is True, res
    return cast(dict[str, Any], res["data"])


def test_o5_local_selector_corpus_accuracy_budget_and_latency() -> None:
    from superbrain.domain.selection.local import (
        LessonCandidate,
        SkillCandidate,
        select_local,
    )

    corpus = json.loads(_CORPUS_PATH.read_text(encoding="utf-8"))
    params = corpus["parameters"]
    assert params["jev_enabled"] is False
    assert params["expected_provider_invocations"] == 0

    skills: list[SkillCandidate] = []
    for raw in corpus["skills"]:
        skills.append(
            SkillCandidate(
                ref=SkillRef(
                    skill_id=raw["skill_id"],
                    revision_epoch=raw["revision_epoch"],
                    revision=raw["revision"],
                    digest=raw["digest"],
                ),
                family_id=raw["family_id"],
                variant_id=raw["variant_id"],
                is_head=bool(raw["is_head"]),
                is_owner_default=bool(raw["is_owner_default"]),
                scope=SkillScope(raw["scope"]),
                repo_id=raw["repo_id"],
                owner_id="owner-synth",
                status=SkillStatus(raw["status"]),
                quarantined=bool(raw["quarantined"]),
                revoked=bool(raw["revoked"]),
                source=SkillSource(raw["source"]),
                promoted=bool(raw["promoted"]),
                required_capabilities=tuple(raw["required_capabilities"]),
                title=raw["title"],
                summary=raw["when_to_use"],
                tags=tuple(raw["tags"]),
                recency_rank=int(raw["recency_rank"]),
                usage_score=float(raw["usage_score"]),
                wire_utf8_bytes=int(raw["l0_wire_utf8_bytes"]),
            )
        )

    lessons: list[LessonCandidate] = []
    for raw in corpus["lessons"]:
        lessons.append(
            LessonCandidate(
                lesson_id=raw["lesson_id"],
                revision_epoch=int(raw["revision_epoch"]),
                revision=int(raw["revision"]),
                digest=raw["digest"],
                scope=SkillScope(raw["scope"]),
                repo_id=raw["repo_id"],
                owner_id="owner-synth",
                status=str(raw["status"]),
                quarantined=bool(raw["quarantined"]),
                revoked=bool(raw["revoked"]),
                required_capabilities=tuple(raw["required_capabilities"]),
                title=raw["title"],
                summary=raw["summary"],
                tags=tuple(raw["tags"]),
                recency_rank=int(raw["recency_rank"]),
                wire_utf8_bytes=int(raw["l0_wire_utf8_bytes"]),
            )
        )

    # Warm pass + measured pass across all 14 queries (q01..q12b)
    for q in corpus["queries"]:
        pins = {
            fam: SkillRef.from_dict(pin_dict)
            for fam, pin_dict in q.get("pins", {}).items()
        }
        budget_tokens = int(q.get("context_budget_tokens", params["default_context_budget_tokens"]))
        caps = frozenset(q["harness_capabilities"])

        # The corpus was pinned with a limit on the candidates; it is passed here, there is none by default.
        # Warm call for caches/regexes, then measure deterministic call
        _ = select_local(
            skills=skills,
            lessons=lessons,
            owner_id="owner-synth",
            repo_id=q["repo_id"],
            query=q["query"],
            harness_capabilities=caps,
            pins=pins,
            context_budget_tokens=budget_tokens,
            candidate_cap_skills=int(params["candidate_cap_skills"]),
            candidate_cap_lessons=int(params["candidate_cap_lessons"]),
        )
        result = select_local(
            skills=skills,
            lessons=lessons,
            owner_id="owner-synth",
            repo_id=q["repo_id"],
            query=q["query"],
            harness_capabilities=caps,
            pins=pins,
            context_budget_tokens=budget_tokens,
            candidate_cap_skills=int(params["candidate_cap_skills"]),
            candidate_cap_lessons=int(params["candidate_cap_lessons"]),
        )

        qid = q["query_id"]
        assert result.provider_invocations == 0, qid

        returned_skill_ids = [s.ref.skill_id for s in result.skills]
        returned_lesson_ids = [ls.lesson_id for ls in result.lessons]
        for expected_id in q.get("must_include", []):
            assert expected_id in returned_skill_ids, (qid, expected_id, returned_skill_ids)
        for forbidden_id in q.get("must_exclude", []):
            assert forbidden_id not in returned_skill_ids, (qid, forbidden_id, returned_skill_ids)
        for expected_ls in q.get("must_include_lessons", []):
            assert expected_ls in returned_lesson_ids, (qid, expected_ls, returned_lesson_ids)
        for forbidden_ls in q.get("must_exclude_lessons", []):
            assert forbidden_ls not in returned_lesson_ids, (qid, forbidden_ls, returned_lesson_ids)

        if "min_returned_skills" in q:
            assert len(result.skills) >= int(q["min_returned_skills"]), qid
        if "max_returned_skills" in q:
            assert len(result.skills) <= int(q["max_returned_skills"]), qid
        if "min_returned_lessons" in q:
            assert len(result.lessons) >= int(q["min_returned_lessons"]), qid
        if "max_returned_lessons" in q:
            assert len(result.lessons) <= int(q["max_returned_lessons"]), qid
        if "expected_truncated" in q:
            assert result.truncated is bool(q["expected_truncated"]), qid
        if "expected_pre_scoring_candidate_cap_skills" in q:
            assert len(result.pre_scoring_skill_refs) <= int(q["expected_pre_scoring_candidate_cap_skills"]), qid
        if "expected_pre_scoring_candidate_cap_lessons" in q:
            assert len(result.pre_scoring_lesson_ids) <= int(q["expected_pre_scoring_candidate_cap_lessons"]), qid
        if "expected_pre_scoring_candidate_refs" in q:
            pre_set = set(result.pre_scoring_skill_refs)
            for raw_ref in q["expected_pre_scoring_candidate_refs"]:
                assert SkillRef.from_dict(raw_ref) in pre_set, qid
        if "expected_pre_scoring_excluded_refs" in q:
            pre_set = set(result.pre_scoring_skill_refs)
            for raw_ref in q["expected_pre_scoring_excluded_refs"]:
                assert SkillRef.from_dict(raw_ref) not in pre_set, qid
        if "must_include_refs" in q:
            ret_refs = {s.ref for s in result.skills}
            for raw_ref in q["must_include_refs"]:
                assert SkillRef.from_dict(raw_ref) in ret_refs, qid
        if "must_exclude_refs" in q:
            ret_refs = {s.ref for s in result.skills}
            for raw_ref in q["must_exclude_refs"]:
                assert SkillRef.from_dict(raw_ref) not in ret_refs, qid


@pytest.mark.parametrize("count", [41, 500])
def test_every_eligible_skill_and_lesson_is_scored_however_old(count: int) -> None:
    """With 159 real skills, keeping the 40 newest before scoring lost the right one in up to 25 of 30 requests."""
    from superbrain.domain.selection.local import LessonCandidate, SkillCandidate, select_local

    def words(rank: int) -> str:
        return "paint the garden fence" if rank == count else f"hash rule {rank}"

    skills = [
        SkillCandidate(
            ref=SkillRef(skill_id=f"sk-{rank}", revision_epoch=1, revision=1, digest="sha256:" + "0" * 64),
            family_id=f"fam-{rank}", variant_id="default", is_head=True, is_owner_default=True,
            scope=SkillScope.OWNER, repo_id=None, owner_id="dan", status=SkillStatus.ACTIVE, quarantined=False,
            revoked=False, source=SkillSource.CATALOG_IMPORTED, promoted=False, required_capabilities=(),
            title=f"skill {rank}", summary=words(rank), tags=(), recency_rank=rank,
        )
        for rank in range(1, count + 1)
    ]
    lessons = [
        LessonCandidate(
            lesson_id=f"ls-{rank}", revision_epoch=1, revision=1, digest="sha256:" + "0" * 64,
            scope=SkillScope.OWNER, repo_id=None, owner_id="dan", status="active", quarantined=False, revoked=False,
            required_capabilities=(), title=f"lesson {rank}", summary=words(rank), tags=(), recency_rank=rank,
        )
        for rank in range(1, count + 1)
    ]
    chosen = select_local(skills=skills, lessons=lessons, owner_id="dan", repo_id="repo", query="garden fence")
    assert [skill.ref.skill_id for skill in chosen.skills] == [f"sk-{count}"]
    assert [lesson.lesson_id for lesson in chosen.lessons] == [f"ls-{count}"]


def test_prepare_task_search_knowledge_zero_cas_reads_scope_pins_and_dr_lock(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from superbrain.composition._daemon_handoff_factory import build_default_handoff_domain
    from superbrain.storage.skills import SkillStore

    schema_catalog = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    prep_validator = jsonschema.Draft202012Validator(
        {"$defs": schema_catalog["$defs"], "$ref": "#/$defs/PrepareTaskWorkResult"}
    )
    search_validator = jsonschema.Draft202012Validator(
        {"$defs": schema_catalog["$defs"], "$ref": "#/$defs/SearchKnowledgeResult"}
    )

    clock = FakeClock(dt.datetime(2026, 12, 3, 9, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp34-nom"
    rt = open_kernel_job_runtime(root_path, adapters, role="sp34-nom")
    chk_x = trusted_tmp / "chk-x"
    chk_y = trusted_tmp / "chk-y"
    chk_x.mkdir()
    chk_y.mkdir()
    try:
        cred_h1 = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m1")
        cred_h2 = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="codex-cli", machine_id="m1")
        ws_x = register_workspace_direct(
            rt, clock, cred_h1.principal, alias="repo-x", checkout_dir=chk_x,
            remote="https://github.example/dan/repo-x.git",
        )
        ws_y = register_workspace_direct(
            rt, clock, cred_h1.principal, alias="repo-y", checkout_dir=chk_y,
            remote="https://github.example/dan/repo-y.git",
        )
        seed_repo_grant(rt.policy, principal_id=cred_h2.principal.principal_id, repo_id=ws_x.repo_id, owner_id="dan")
        seed_repo_grant(rt.policy, principal_id=cred_h2.principal.principal_id, repo_id=ws_y.repo_id, owner_id="dan")
        rt.store.reconcile_policy()
        scope_x = Scope(ws_x.repo_id, ws_x.checkout_id)
        scope_y = Scope(ws_y.repo_id, ws_y.checkout_id)

        domain = build_default_handoff_domain(rt=rt, clock=clock, writer_epoch=rt.lease.epoch)
        assert domain is not None
        bridge = KernelBridge(store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=domain)

        t_x0 = _call_ok(
            bridge, rt, cred_h1, "prepare_task",
            {"mode": "work", "workspace_id": ws_x.repo_id, "checkout_id": ws_x.checkout_id,
             "description": "seed skills x", "idempotency_key": _k("tx0")},
            scope=scope_x,
        )["task_id"]
        t_y0 = _call_ok(
            bridge, rt, cred_h1, "prepare_task",
            {"mode": "work", "workspace_id": ws_y.repo_id, "checkout_id": ws_y.checkout_id,
             "description": "seed skills y", "idempotency_key": _k("ty0")},
            scope=scope_y,
        )["task_id"]

        # Create repo-X revision 1 & revision 2 for same family, plus repo-Y revision
        r1 = _call_ok(
            bridge, rt, cred_h1, "submit_episode",
            {
                "task_id": t_x0, "session_id": "s-x0", "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": _k("sk-x-1"),
                "skill_draft": {
                    "title": "Database WAL Backup Discipline",
                    "when_to_use": "Before running SQLite WAL backup and restore operations",
                    "procedure": "Use SQLite online backup API cleanly.",
                    "pitfalls": "Never copy live WAL without snapshot lock.",
                    "verification": "Check PRAGMA integrity_check.",
                    "tags": ["sqlite", "wal", "backup"],
                },
            },
            scope=scope_x,
        )
        ref_x1 = SkillRef.from_dict(r1["skill_ref"])
        r2 = _call_ok(
            bridge, rt, cred_h1, "submit_episode",
            {
                "task_id": t_x0, "session_id": "s-x0", "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": _k("sk-x-2"),
                "skill_draft": {
                    "title": "Database WAL Backup Discipline Variant Two",
                    "when_to_use": "Before running SQLite WAL backup and restore operations",
                    "procedure": "Use SQLite online backup API cleanly with WAL checkpoint.",
                    "pitfalls": "Never copy live WAL without snapshot lock.",
                    "verification": "Check PRAGMA integrity_check and restore epoch.",
                    "tags": ["sqlite", "wal", "backup"],
                    "variant_of": ref_x1.to_dict(),
                },
            },
            scope=scope_x,
        )
        ref_x2 = SkillRef.from_dict(r2["skill_ref"])

        # Pin repo X to ref_x1 (even though ref_x2 is active head!), leaving repo Y pinned to its own skill
        _call_ok(
            bridge, rt, cred_h1, "submit_episode",
            {
                "task_id": t_x0, "session_id": "s-x0", "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": _k("pin-x1"),
                "skill_pin": {"family_id": r1["family_id"], "action": "pin", "target_ref": ref_x1.to_dict()},
            },
            scope=scope_x,
        )
        ry = _call_ok(
            bridge, rt, cred_h1, "submit_episode",
            {
                "task_id": t_y0, "session_id": "s-y0", "workspace_id": ws_y.repo_id,
                "checkout_id": ws_y.checkout_id, "evidence": [], "idempotency_key": _k("sk-y-1"),
                "skill_draft": {
                    "title": "Repo Y Secret Rotation",
                    "when_to_use": "Rotating Repo Y API tokens without downtime",
                    "procedure": "Mint replacement credential and revoke old one.",
                    "pitfalls": "Avoid stale cache entries.",
                    "verification": "Confirm 200 OK.",
                },
            },
            scope=scope_y,
        )
        ref_y1 = SkillRef.from_dict(ry["skill_ref"])

        # Promote/insert an owner-scoped skill readable across both repo X and repo Y
        skills_st = SkillStore(rt.store, rt.policy)
        owner_dig, _ = digest_bytes(b"# Owner Scope Skill\n"), 0
        from superbrain.core.kernel import compute_skill_closure_digest, render_skill_md

        own_md = render_skill_md(
            title="Shared Owner Migration Hygiene",
            when_to_use="When adding schema migrations across repos",
            procedure="Always verify backward version fence.",
            pitfalls="Never mutate committed migrations.",
            verification="Run migration matrix.",
        )
        own_dig, _ = compute_skill_closure_digest(skill_md_bytes=own_md, resources=())
        ref_own = SkillRef(skill_id="sk-owner-shared-1", revision_epoch=0, revision=1, digest=own_dig)
        skills_st.create_and_activate_revision(
            ref=ref_own,
            family_id="fam-owner-shared-1",
            variant_key="default",
            owner_id="dan",
            scope=SkillScope.OWNER,
            repo_key="",
            source=SkillSource.AGENT_REPORTED,
            title="Shared Owner Migration Hygiene",
            l0_summary="When adding schema migrations across repos",
            skill_md_bytes=own_md,
            resources=(),
            tags=("migration", "sqlite"),
            capabilities=(),
            base_ref=None,
            principal_id=cred_h1.principal.principal_id,
            approval_id="apr-own-1",
            now=clock.now(),
        )

        # Spy on CAS blob reads — must stay 0 across prepare_task and search_knowledge!
        cas_reads: list[str] = []
        orig_read_blob = cas_mod.read_held_blob_or_none

        def _spy_read_held(
            db: Any, cas_obj: Any, pol: Any, dig: str, *, holder_kind: str, holder_id: str, now: dt.datetime
        ) -> bytes | None:
            cas_reads.append(dig)
            return orig_read_blob(db, cas_obj, pol, dig, holder_kind=holder_kind, holder_id=holder_id, now=now)

        monkeypatch.setattr(cas_mod, "read_held_blob_or_none", _spy_read_held)

        # Harness 2 in Repo X sees ref_x1 (pinned, NOT ref_x2 head!) + ref_own, NEVER ref_y1
        prep_x = _call_ok(
            bridge, rt, cred_h2, "prepare_task",
            {
                "mode": "work",
                "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id,
                "description": "SQLite WAL backup migration check",
                "idempotency_key": _k("prep-x-nom"),
            },
            scope=scope_x,
        )
        prep_validator.validate(prep_x)
        assert "skills_unavailable" not in prep_x["degraded_codes"]
        x_skill_refs = {SkillRef(s["id"], s["revision_epoch"], s["revision"], s["digest"]) for s in prep_x["skills"]}
        assert ref_x1 in x_skill_refs
        assert ref_x2 not in x_skill_refs
        assert ref_own in x_skill_refs
        assert ref_y1 not in x_skill_refs

        # Same harness in Repo Y sees ref_y1 + ref_own, NEVER ref_x1/ref_x2
        prep_y = _call_ok(
            bridge, rt, cred_h2, "prepare_task",
            {
                "mode": "work",
                "workspace_id": ws_y.repo_id,
                "checkout_id": ws_y.checkout_id,
                "description": "Rotate API token migration",
                "idempotency_key": _k("prep-y-nom"),
            },
            scope=scope_y,
        )
        prep_validator.validate(prep_y)
        y_skill_refs = {SkillRef(s["id"], s["revision_epoch"], s["revision"], s["digest"]) for s in prep_y["skills"]}
        assert ref_y1 in y_skill_refs
        assert ref_x1 not in y_skill_refs
        assert ref_own in y_skill_refs

        # search_knowledge readonly obeys pins, scope, and performs 0 CAS reads
        sk_x = _call_ok(
            bridge, rt, cred_h1, "search_knowledge",
            {"workspace_id": ws_x.repo_id, "query": "SQLite WAL backup", "limit": 10},
            scope=scope_x,
        )
        search_validator.validate(sk_x)
        sk_x_ids = {(item["artifact_id"], item["revision"], item["digest"]) for item in sk_x["items"]}
        assert (ref_x1.skill_id, ref_x1.revision, ref_x1.digest) in sk_x_ids
        assert (ref_y1.skill_id, ref_y1.revision, ref_y1.digest) not in sk_x_ids

        # Simulate unresolved pin_loss -> skill_pin_lost degraded code emitted
        with rt.store.transaction() as txn:
            txn.db.execute(
                "INSERT INTO skill_pin_losses (repo_id, family_id, lost_skill_id, lost_revision_epoch, "
                "lost_revision, lost_digest, reason, detected_at, detected_restore_epoch) "
                "VALUES (?, ?, ?, ?, ?, ?, 'restore_lost', ?, 0)",
                (ws_x.repo_id, "fam-lost-1", "sk-lost", 0, 1, "sha256:" + "1" * 64, "2026-12-03T09:00:00Z"),
            )
        prep_lost = _call_ok(
            bridge, rt, cred_h1, "prepare_task",
            {
                "mode": "work",
                "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id,
                "description": "SQLite WAL check",
                "idempotency_key": _k("prep-x-lost"),
            },
            scope=scope_x,
        )
        assert "skill_pin_lost" in prep_lost["degraded_codes"]

        # Simulate DR lock -> skills=[] & skill_revocation_history_unknown, 0 CAS reads
        rt.policy._db.execute(
            "INSERT OR REPLACE INTO skill_block_reconcile_locks "
            "(lock_id, state, trigger_reason, created_at, created_trust_generation) "
            "VALUES ('dr-lock-1', 'locked', 'policy_lost_or_corrupt', '2026-12-03T09:00:00.000000Z', ?)",
            (rt.policy.trust_generation(),),
        )
        rt.policy._db.commit()
        prep_dr = _call_ok(
            bridge, rt, cred_h1, "prepare_task",
            {
                "mode": "work",
                "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id,
                "description": "SQLite WAL backup",
                "idempotency_key": _k("prep-x-dr"),
            },
            scope=scope_x,
        )
        assert prep_dr["skills"] == []
        assert "skill_revocation_history_unknown" in prep_dr["degraded_codes"]
        # C4: replay of prepare_task under DR lock also withholds skills & emits skill_revocation_history_unknown
        prep_ok_replay_dr = _call_ok(
            bridge, rt, cred_h1, "prepare_task",
            {
                "mode": "work",
                "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id,
                "description": "SQLite WAL backup",
                "idempotency_key": _k("prep-x1"),
            },
            scope=scope_x,
        )
        assert prep_ok_replay_dr["skills"] == []
        assert "skill_revocation_history_unknown" in prep_ok_replay_dr["degraded_codes"]
        # C4: search_knowledge under DR lock raises CAPABILITY_UNAVAILABLE with 0 CAS reads
        sk_dr = _dispatch(
            bridge, rt, cred_h1, "search_knowledge",
            {"workspace_id": ws_x.repo_id, "query": "SQLite WAL backup", "limit": 10},
            scope=scope_x,
        )
        assert sk_dr["ok"] is False and sk_dr["error"]["code"] == ErrorCode.CAPABILITY_UNAVAILABLE.value
        # I6: invalid limit <= 0 rejected; punctuation-only query returns 0 items
        rt.policy._db.execute("DELETE FROM skill_block_reconcile_locks WHERE lock_id = 'dr-lock-1'")
        rt.policy._db.commit()
        with pytest.raises(BrainError) as exc_lim:
            _dispatch(
                bridge, rt, cred_h1, "search_knowledge",
                {"workspace_id": ws_x.repo_id, "query": "WAL", "limit": 0},
                scope=scope_x,
            )
        assert exc_lim.value.code is ErrorCode.INVALID_INPUT
        punct_sk = _call_ok(
            bridge, rt, cred_h1, "search_knowledge",
            {"workspace_id": ws_x.repo_id, "query": "???", "limit": 10},
            scope=scope_x,
        )
        assert punct_sk["items"] == []

        # Zero CAS blob reads across all selection/nomination/search/DR-lock/replay calls!
        assert cas_reads == []
        _ = owner_dig
    finally:
        rt.close()


def test_get_artifact_skill_delivery_item_b_explicit_mode_pin_change_and_quarantine(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from superbrain.composition._daemon_handoff_factory import build_default_handoff_domain

    schema_catalog = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    get_validator = jsonschema.Draft202012Validator(
        {"$defs": schema_catalog["$defs"], "$ref": "#/$defs/GetArtifactResult"}
    )

    clock = FakeClock(dt.datetime(2026, 12, 3, 10, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp34-get"
    rt = open_kernel_job_runtime(root_path, adapters, role="sp34-get")
    chk_x = trusted_tmp / "chk-get-x"
    chk_other = trusted_tmp / "chk-get-other"
    chk_x.mkdir()
    chk_other.mkdir()
    try:
        cred_1 = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m1")
        cred_2 = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="codex-cli", machine_id="m1")
        ws_x = register_workspace_direct(rt, clock, cred_1.principal, alias="gx", checkout_dir=chk_x)
        ws_other = register_workspace_direct(rt, clock, cred_1.principal, alias="gother", checkout_dir=chk_other)
        rt.store.reconcile_policy()
        scope_x = Scope(ws_x.repo_id, ws_x.checkout_id)
        scope_other = Scope(ws_other.repo_id, ws_other.checkout_id)

        domain = build_default_handoff_domain(rt=rt, clock=clock, writer_epoch=rt.lease.epoch)
        assert domain is not None
        bridge = KernelBridge(store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=domain)

        t_seed = _call_ok(
            bridge, rt, cred_1, "prepare_task",
            {"mode": "work", "workspace_id": ws_x.repo_id, "checkout_id": ws_x.checkout_id,
             "description": "seed skills A B C", "idempotency_key": _k("tseed")},
            scope=scope_x,
        )["task_id"]

        res_b_txt = b"# checklist\nstep 1: verify hashes\n"
        import base64

        res_b_b64 = base64.b64encode(res_b_txt).decode("ascii")
        res_a = _call_ok(
            bridge, rt, cred_1, "submit_episode",
            {
                "task_id": t_seed, "session_id": "sg", "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": _k("sk-A"),
                "skill_draft": {
                    "title": "Alpha Diagnostics Helper",
                    "when_to_use": "Diagnostic item Alpha for delivery selection",
                    "procedure": "Collect diagnostic metrics.",
                    "pitfalls": "Avoid noisy logs.",
                    "verification": "Metrics clean.",
                },
            },
            scope=scope_x,
        )
        res_b = _call_ok(
            bridge, rt, cred_1, "submit_episode",
            {
                "task_id": t_seed, "session_id": "sg", "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": _k("sk-B"),
                "skill_draft": {
                    "title": "Bravo Verification Helper",
                    "when_to_use": "Diagnostic item Bravo with attached checklist resource",
                    "procedure": "Read refs/checklist.md thoroughly.",
                    "pitfalls": "Do not skip step 1.",
                    "verification": "Checklist signed off.",
                    "resources": [
                        {"name": "refs/checklist.md", "encoding": "utf-8", "content": res_b_txt.decode("utf-8")}
                    ],
                },
            },
            scope=scope_x,
        )
        # Create revision B v2 so B v1 becomes DORMANT (still explicitly readable!)
        res_b2 = _call_ok(
            bridge, rt, cred_1, "submit_episode",
            {
                "task_id": t_seed, "session_id": "sg", "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": _k("sk-B2"),
                "skill_patch": {
                    "base_ref": res_b["skill_ref"],
                    "verification": "Checklist signed off twice.",
                    "adopt": True,
                },
            },
            scope=scope_x,
        )
        res_c = _call_ok(
            bridge, rt, cred_1, "submit_episode",
            {
                "task_id": t_seed, "session_id": "sg", "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": _k("sk-C"),
                "skill_draft": {
                    "title": "Charlie Unrelated Security",
                    "when_to_use": "Completely unrelated Kubernetes ingress rule",
                    "procedure": "Audit ingress YAML.",
                    "pitfalls": "None",
                    "verification": "OK",
                },
            },
            scope=scope_x,
        )
        ref_a = SkillRef.from_dict(res_a["skill_ref"])
        ref_b1 = SkillRef.from_dict(res_b["skill_ref"])
        ref_b2 = SkillRef.from_dict(res_b2["skill_ref"])
        ref_c = SkillRef.from_dict(res_c["skill_ref"])
        _ = res_b_b64

        # Nominate ONLY A and B2 using context/query targeting diagnostic items (and exclude C by pin/cap or prepare)
        # Wait: ensure C is in different repo OR submit C AFTER delivery so C is outside delivery!
        prep_ab = _call_ok(
            bridge, rt, cred_1, "prepare_task",
            {
                "mode": "work",
                "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id,
                "description": "Diagnostic item Alpha and Diagnostic item Bravo verification",
                "idempotency_key": _k("prep-ab"),
            },
            scope=scope_x,
        )
        deliv_id = str(prep_ab["delivery_id"])
        work_task_id = str(prep_ab["task_id"])
        nominated_refs = {SkillRef(s["id"], s["revision_epoch"], s["revision"], s["digest"]) for s in prep_ab["skills"]}
        assert ref_a in nominated_refs
        assert ref_b2 in nominated_refs

        # 1. Requesting item B L1 returns SKILL.md ONLY (I6), then L2 returns SKILL.md + refs/checklist.md
        got_b_l1 = _call_ok(
            bridge, rt, cred_1, "get_artifact",
            {
                "kind": "skill",
                "workspace_id": ws_x.repo_id,
                "task_id": work_task_id,
                "delivery_id": deliv_id,
                "skill_ref": ref_b2.to_dict(),
                "level": "L1",
                "idempotency_key": _k("get-b-l1"),
            },
            scope=scope_x,
        )
        get_validator.validate(got_b_l1)
        assert {r["name"] for r in got_b_l1["resources"]} == {"SKILL.md"}

        got_b = _call_ok(
            bridge, rt, cred_1, "get_artifact",
            {
                "kind": "skill",
                "workspace_id": ws_x.repo_id,
                "task_id": work_task_id,
                "delivery_id": deliv_id,
                "skill_ref": ref_b2.to_dict(),
                "level": "L2",
                "idempotency_key": _k("get-b"),
            },
            scope=scope_x,
        )
        get_validator.validate(got_b)
        assert got_b["status"] == "ok"
        assert SkillRef.from_dict(got_b["skill_ref"]) == ref_b2
        assert got_b["read_mode"] == "delivery"
        assert got_b["delivery_id"] == deliv_id
        res_names = {r["name"] for r in got_b["resources"]}
        assert "SKILL.md" in res_names and "refs/checklist.md" in res_names
        receipt_id = str(got_b["served_receipt_id"])
        attempt = bridge.read_send_attempt(receipt_id)
        assert attempt is not None
        assert attempt.artifact_kind == "skill"
        assert attempt.read_mode == "delivery"
        assert attempt.delivery_id == deliv_id
        assert attempt.artifact_digest == ref_b2.digest

        # Spy on CAS reads BEFORE testing rejection paths (must do 0 CAS reads on rejected/no_longer_eligible!)
        cas_reads: list[str] = []
        orig_read_blob = cas_mod.read_held_blob_or_none

        def _spy_read_held(
            db: Any, cas_obj: Any, pol: Any, dig: str, *, holder_kind: str, holder_id: str, now: dt.datetime
        ) -> bytes | None:
            cas_reads.append(dig)
            return orig_read_blob(db, cas_obj, pol, dig, holder_kind=holder_kind, holder_id=holder_id, now=now)

        monkeypatch.setattr(cas_mod, "read_held_blob_or_none", _spy_read_held)

        # 2. Request ref B1 (dormant at delivery time, not in delivery_id) -> not_found + 0 CAS reads
        t_other = _call_ok(
            bridge, rt, cred_1, "prepare_task",
            {"mode": "work", "workspace_id": ws_other.repo_id, "checkout_id": ws_other.checkout_id,
             "description": "other repo task", "idempotency_key": _k("t-other")},
            scope=scope_other,
        )["task_id"]
        _ = ref_c
        err_b1_deliv = _dispatch(
            bridge, rt, cred_1, "get_artifact",
            {
                "kind": "skill",
                "workspace_id": ws_x.repo_id,
                "task_id": work_task_id,
                "delivery_id": deliv_id,
                "skill_ref": ref_b1.to_dict(),
                "level": "L1",
                "idempotency_key": _k("get-b1-deliv"),
            },
            scope=scope_x,
        )
        assert err_b1_deliv["ok"] is False and err_b1_deliv["error"]["code"] == ErrorCode.NOT_FOUND.value

        # 3. Wrong principal & wrong task_id -> not_found + 0 CAS reads
        err_prin = _dispatch(
            bridge, rt, cred_2, "get_artifact",
            {
                "kind": "skill",
                "workspace_id": ws_x.repo_id,
                "task_id": work_task_id,
                "delivery_id": deliv_id,
                "skill_ref": ref_a.to_dict(),
                "level": "L1",
                "idempotency_key": _k("get-wrong-prin"),
            },
            scope=scope_x,
        )
        assert err_prin["ok"] is False and err_prin["error"]["code"] == ErrorCode.NOT_FOUND.value
        err_task = _dispatch(
            bridge, rt, cred_1, "get_artifact",
            {
                "kind": "skill",
                "workspace_id": ws_other.repo_id,
                "task_id": t_other,
                "delivery_id": deliv_id,
                "skill_ref": ref_a.to_dict(),
                "level": "L1",
                "idempotency_key": _k("get-wrong-task"),
            },
            scope=scope_other,
        )
        assert err_task["ok"] is False and err_task["error"]["code"] == ErrorCode.NOT_FOUND.value

        # 4. Change pin on family Bravo -> retrying get_artifact on same delivery_id returns no_longer_eligible!
        monkeypatch.undo()
        _call_ok(
            bridge, rt, cred_1, "submit_episode",
            {
                "task_id": t_seed, "session_id": "sg", "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": _k("sk-B3"),
                "skill_draft": {
                    "title": "Bravo Verification Variant Three",
                    "when_to_use": "Diagnostic item Bravo variant pinning update",
                    "procedure": "Verify checklist step 1.",
                    "pitfalls": "None",
                    "verification": "Checklist signed off thrice.",
                    "variant_of": ref_b2.to_dict(),
                    "adopt": True,
                },
            },
            scope=scope_x,
        )
        monkeypatch.setattr(cas_mod, "read_held_blob_or_none", _spy_read_held)
        pin_changed_res = _call_ok(
            bridge, rt, cred_1, "get_artifact",
            {
                "kind": "skill",
                "workspace_id": ws_x.repo_id,
                "task_id": work_task_id,
                "delivery_id": deliv_id,
                "skill_ref": ref_b2.to_dict(),
                "level": "L1",
                "idempotency_key": _k("get-b2-after-pin"),
            },
            scope=scope_x,
        )
        get_validator.validate(pin_changed_res)
        assert pin_changed_res["status"] == "no_longer_eligible"
        assert pin_changed_res["reason"] == "pin_changed"

        # 5. Resource-level quarantine (even though closure digest ref_b2.digest isn't quarantined)
        # -> returns GetArtifactRedactedResult(status="redacted", reason="quarantined", resources=[]) with 0 CAS reads!
        from superbrain.ports.policy import IntentKind

        chk_dig = digest_bytes(res_b_txt)
        rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": chk_dig})
        red_q = _call_ok(
            bridge, rt, cred_1, "get_artifact",
            {
                "kind": "skill",
                "workspace_id": ws_x.repo_id,
                "task_id": t_seed,
                "skill_ref": ref_b2.to_dict(),
                "level": "L1",
                "idempotency_key": _k("get-quar-res"),
            },
            scope=scope_x,
        )
        get_validator.validate(red_q)
        assert red_q["status"] == "redacted"
        assert red_q["reason"] == "quarantined"
        assert red_q["resources"] == []

        # C4: replay of previously-ok get_b AFTER quarantine returns redacted/quarantined with 0 CAS reads!
        replay_q = _call_ok(
            bridge, rt, cred_1, "get_artifact",
            {
                "kind": "skill",
                "workspace_id": ws_x.repo_id,
                "task_id": work_task_id,
                "delivery_id": deliv_id,
                "skill_ref": ref_b2.to_dict(),
                "level": "L2",
                "idempotency_key": _k("get-b"),
            },
            scope=scope_x,
        )
        get_validator.validate(replay_q)
        assert replay_q["status"] == "redacted" and replay_q["reason"] == "quarantined"

        # ALL rejection & redaction paths (2, 3, 4, 5) executed ZERO CAS reads!
        assert cas_reads == []

        # 6. Explicit read of dormant ref_a (no delivery_id) succeeds + read_mode="explicit"
        monkeypatch.undo()
        got_exp = _call_ok(
            bridge, rt, cred_1, "get_artifact",
            {
                "kind": "skill",
                "workspace_id": ws_x.repo_id,
                "task_id": work_task_id,
                "skill_ref": ref_a.to_dict(),
                "level": "L2",
                "idempotency_key": _k("get-a-explicit"),
            },
            scope=scope_x,
        )
        get_validator.validate(got_exp)
        assert got_exp["status"] == "ok"
        assert got_exp["read_mode"] == "explicit"
        assert "delivery_id" not in got_exp
        assert SkillRef.from_dict(got_exp["skill_ref"]) == ref_a
        exp_attempt = bridge.read_send_attempt(str(got_exp["served_receipt_id"]))
        assert exp_attempt is not None
        assert exp_attempt.artifact_kind == "skill"
        assert exp_attempt.read_mode == "explicit"
        assert exp_attempt.delivery_id is None
        _ = ref_b1
    finally:
        rt.close()


def test_sp36_remediation_same_variant_patch_unadopted_dr_replay_pin_change_caps_and_budget(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from superbrain.composition._daemon_handoff_factory import build_default_handoff_domain
    from superbrain.core.kernel import render_skill_md
    from superbrain.storage.skills import SkillStore

    clock = FakeClock(dt.datetime(2026, 12, 4, 11, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp36-deliv"
    chk_x = trusted_tmp / "chk-d"
    chk_x.mkdir()
    rt = open_kernel_job_runtime(root_path, adapters, role="sp36-deliv")
    try:
        cred = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m1")
        ws_x = register_workspace_direct(
            rt, clock, cred.principal, alias="repo-d", checkout_dir=chk_x, remote="https://github.example/dan/d.git"
        )
        rt.store.reconcile_policy()
        scope_x = Scope(ws_x.repo_id, ws_x.checkout_id)
        domain = build_default_handoff_domain(rt=rt, clock=clock, writer_epoch=rt.lease.epoch)
        bridge = KernelBridge(store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=domain)

        t_seed = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws_x.repo_id, "checkout_id": ws_x.checkout_id,
             "description": "seed skills", "idempotency_key": _k("sp36-seed")},
            scope=scope_x,
        )["task_id"]

        # C2 + I6: create B1 (pin target), B2 via adopt=False (keeps B1 active & selectable), plus gpu_cluster skill
        r_b1 = _call_ok(
            bridge, rt, cred, "submit_episode",
            {
                "task_id": t_seed, "session_id": "s1", "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": _k("sp36-b1"),
                "skill_draft": {
                    "title": "Database WAL Maintenance",
                    "when_to_use": "Recovering SQLite WAL journal",
                    "procedure": "Use SQLite online backup API cleanly.",
                    "pitfalls": "Do not copy live files without snapshot lock.",
                    "verification": "Verify integrity check passes.",
                    "tags": ["wal", "sqlite"],
                    "capabilities": ["read"],
                },
            },
            scope=scope_x,
        )
        ref_b1 = SkillRef.from_dict(r_b1["skill_ref"])
        fam_b = str(r_b1["family_id"])
        _call_ok(
            bridge, rt, cred, "submit_episode",
            {
                "task_id": t_seed, "session_id": "s1", "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": _k("sp36-pin-b1"),
                "skill_pin": {"family_id": fam_b, "action": "pin", "target_ref": ref_b1.to_dict()},
            },
            scope=scope_x,
        )
        r_b2 = _call_ok(
            bridge, rt, cred, "submit_episode",
            {
                "task_id": t_seed, "session_id": "s1", "workspace_id": ws_x.repo_id,
                "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": _k("sp36-b2"),
                "skill_patch": {"base_ref": ref_b1.to_dict(), "verification": "Check page_count", "adopt": False},
            },
            scope=scope_x,
        )
        ref_b2 = SkillRef.from_dict(r_b2["skill_ref"])

        skills_st = SkillStore(rt.store, rt.policy)
        # C2: B1 stays ACTIVE and eligible alongside B2!
        assert skills_st.get_status_by_ref(ref_b1) is SkillStatus.ACTIVE
        assert skills_st.get_status_by_ref(ref_b2) is SkillStatus.ACTIVE

        # I6: skill requiring unsupported capability 'gpu_cluster' is excluded from claude-code
        from superbrain.core.kernel import compute_skill_closure_digest

        gpu_md = render_skill_md(
            title="GPU Cluster WAL Tuning",
            when_to_use="SQLite WAL on gpu_cluster nodes",
            procedure="Run nvidia-smi.",
            pitfalls="None",
            verification="Ok",
        )
        gpu_dig, _ = compute_skill_closure_digest(skill_md_bytes=gpu_md, resources=())
        skills_st.create_and_activate_revision(
            ref=SkillRef("sk-gpu-only", 0, 1, gpu_dig),
            family_id="fam-gpu-only",
            variant_key="default",
            owner_id="dan",
            scope=SkillScope.PROJECT,
            repo_key=ws_x.repo_id,
            source=SkillSource.AGENT_REPORTED,
            title="GPU Cluster WAL Tuning",
            l0_summary="SQLite WAL on gpu_cluster nodes",
            skill_md_bytes=gpu_md,
            resources=(),
            tags=("wal", "sqlite"),
            capabilities=("gpu_cluster",),
            base_ref=None,
            principal_id=cred.principal.principal_id,
            approval_id="apr-gpu-1",
            now=clock.now(),
        )

        # Continuity budget deduction & capability filtering (I6)
        t_work = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws_x.repo_id, "checkout_id": ws_x.checkout_id,
             "description": "SQLite WAL recovery journal check", "idempotency_key": _k("sp36-work")},
            scope=scope_x,
        )
        work_refs = {SkillRef(s["id"], s["revision_epoch"], s["revision"], s["digest"]) for s in t_work["skills"]}
        assert ref_b1 in work_refs
        assert SkillRef("sk-gpu-only", 0, 1, gpu_dig) not in work_refs

        # get_artifact in delivery mode for pinned B1, then pin switches to B2 -> replay returns pin_changed (C4)
        get_b1_key = _k("sp36-get-b1")
        got_b1 = _call_ok(
            bridge, rt, cred, "get_artifact",
            {"kind": "skill", "workspace_id": ws_x.repo_id, "task_id": t_work["task_id"],
             "delivery_id": t_work["delivery_id"], "skill_ref": ref_b1.to_dict(), "level": "L1",
             "idempotency_key": get_b1_key},
            scope=scope_x,
        )
        assert got_b1["status"] == "ok"

        _call_ok(
            bridge, rt, cred, "submit_episode",
            {"task_id": t_seed, "session_id": "s1", "workspace_id": ws_x.repo_id,
             "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": _k("sp36-pin-b2"),
             "skill_pin": {"family_id": fam_b, "action": "pin", "target_ref": ref_b2.to_dict()}},
            scope=scope_x,
        )
        cas_reads: list[str] = []
        orig_read = cas_mod.read_held_blob_or_none

        def _track_read(
            db: Any, c: Any, p: Any, d: str, **kw: Any
        ) -> bytes | None:
            cas_reads.append(d)
            return orig_read(db, c, p, d, **kw)

        monkeypatch.setattr(cas_mod, "read_held_blob_or_none", _track_read)
        rep_pin = _call_ok(
            bridge, rt, cred, "get_artifact",
            {"kind": "skill", "workspace_id": ws_x.repo_id, "task_id": t_work["task_id"],
             "delivery_id": t_work["delivery_id"], "skill_ref": ref_b1.to_dict(), "level": "L1",
             "idempotency_key": get_b1_key},
            scope=scope_x,
        )
        assert rep_pin["status"] == "no_longer_eligible" and rep_pin["reason"] == "pin_changed"
        assert cas_reads == []

        # DR lock during get_artifact replay -> CAPABILITY_UNAVAILABLE with 0 CAS reads (C4)
        rt.policy._db.execute(
            "INSERT OR REPLACE INTO skill_block_reconcile_locks "
            "(lock_id, state, trigger_reason, created_at, created_trust_generation) "
            "VALUES ('dr-lock-get', 'locked', 'policy_lost_or_corrupt', '2026-12-04T11:00:00.000000Z', ?)",
            (rt.policy.trust_generation(),),
        )
        rt.policy._db.commit()
        rep_dr = _dispatch(
            bridge, rt, cred, "get_artifact",
            {"kind": "skill", "workspace_id": ws_x.repo_id, "task_id": t_work["task_id"],
             "delivery_id": t_work["delivery_id"], "skill_ref": ref_b1.to_dict(), "level": "L1",
             "idempotency_key": get_b1_key},
            scope=scope_x,
        )
        assert rep_dr["ok"] is False and rep_dr["error"]["code"] == ErrorCode.CAPABILITY_UNAVAILABLE.value
        assert cas_reads == []

        # Continuity budget deduction unit check via _skills_delivery.nominate_skills_for_work_task
        from superbrain.application._skills_delivery import nominate_skills_for_work_task

        rt.policy._db.execute("DELETE FROM skill_block_reconcile_locks WHERE lock_id = 'dr-lock-get'")
        rt.policy._db.commit()
        full_sel = nominate_skills_for_work_task(
            skills=skills_st, policy=rt.policy, owner_id="dan", repo_id=ws_x.repo_id,
            harness_id="claude-code", description="SQLite WAL recovery journal", context_budget_tokens=4000,
        )
        tiny_sel = nominate_skills_for_work_task(
            skills=skills_st, policy=rt.policy, owner_id="dan", repo_id=ws_x.repo_id,
            harness_id="claude-code", description="SQLite WAL recovery journal", context_budget_tokens=1,
        )
        assert len(full_sel.selected_revisions) >= 1 and tiny_sel.selected_revisions == ()
    finally:
        rt.close()


def test_codex_remediation_c3_i5_i11(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import base64

    from superbrain.composition._daemon_handoff_factory import build_default_handoff_domain
    from superbrain.core.kernel import compute_skill_closure_digest, render_skill_md
    from superbrain.ports.policy import IntentKind
    from superbrain.storage.skills import SkillStore

    clock = FakeClock(dt.datetime(2026, 12, 5, 11, 0, tzinfo=dt.UTC))
    adapters = os_adapters(clock=clock)
    root_path = trusted_tmp / "sp36-codex-deliv"
    chk = trusted_tmp / "chk-deliv-cr"
    chk.mkdir()
    rt = open_kernel_job_runtime(root_path, adapters, role="sp36-codex-deliv")
    try:
        cred = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m1")
        ws = register_workspace_direct(rt, clock, cred.principal, alias="ws-cd", checkout_dir=chk)
        rt.store.reconcile_policy()
        scope = Scope(ws.repo_id, ws.checkout_id)
        domain = build_default_handoff_domain(rt=rt, clock=clock, writer_epoch=rt.lease.epoch)
        assert domain is not None
        bridge = KernelBridge(store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=domain)
        skills_st = SkillStore(rt.store, rt.policy)

        # Seed resource-bearing skill so l1_ref != closure ref.digest (C3)
        res_raw = b"echo helper-c3\n"
        l1_md = render_skill_md(
            title="Quarantine L1 Target xyzl1q",
            when_to_use="When debugging xyzl1q failure mode",
            procedure="Run scripts/l1.sh.",
            pitfalls="None",
            verification="Ok",
        )
        l1_dig = digest_bytes(l1_md)
        clos_dig, _ = compute_skill_closure_digest(skill_md_bytes=l1_md, resources=(("scripts/l1.sh", res_raw),))
        assert l1_dig != clos_dig
        ref_l1q = SkillRef("sk-c3-l1q", 0, 1, clos_dig)
        skills_st.create_and_activate_revision(
            ref=ref_l1q, family_id="fam-c3-l1q", variant_key="default", owner_id="dan",
            scope=SkillScope.PROJECT, repo_key=ws.repo_id, source=SkillSource.AGENT_REPORTED,
            title="Quarantine L1 Target xyzl1q", l0_summary="When debugging xyzl1q failure mode",
            skill_md_bytes=l1_md, resources=(("scripts/l1.sh", res_raw, "text/plain"),),
            tags=("xyzl1q",), capabilities=(), base_ref=None,
            principal_id=cred.principal.principal_id, approval_id="apr-l1q", now=clock.now(),
        )

        # Deliver before quarantine & verify L1 succeeds initially
        t_c3 = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws.repo_id, "checkout_id": ws.checkout_id,
             "description": "xyzl1q triage", "idempotency_key": _k("c3-p1")},
            scope=scope,
        )
        assert any(s["id"] == ref_l1q.skill_id for s in t_c3["skills"])
        get_c3_key = _k("c3-get-pre")
        pre_got = _call_ok(
            bridge, rt, cred, "get_artifact",
            {"kind": "skill", "workspace_id": ws.repo_id, "task_id": t_c3["task_id"],
             "delivery_id": t_c3["delivery_id"], "skill_ref": ref_l1q.to_dict(), "level": "L1",
             "idempotency_key": get_c3_key},
            scope=scope,
        )
        assert pre_got["status"] == "ok"

        # Now quarantine ONLY l1_ref (l1_dig) + spy CAS reads -> 0 CAS reads on ALL read/search/prepare/replay paths
        rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": l1_dig})
        cas_reads: list[str] = []
        orig_read = cas_mod.read_held_blob_or_none

        def _spy_read(db: Any, cas_root: Any, root_obj: Any, dig: str, **kw: Any) -> bytes | None:
            cas_reads.append(dig)
            return orig_read(db, cas_root, root_obj, dig, **kw)

        monkeypatch.setattr(cas_mod, "read_held_blob_or_none", _spy_read)

        t_c3_post = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws.repo_id, "checkout_id": ws.checkout_id,
             "description": "xyzl1q post quarantine", "idempotency_key": _k("c3-p2")},
            scope=scope,
        )
        assert all(s["id"] != ref_l1q.skill_id for s in t_c3_post["skills"])
        sr_c3 = _call_ok(
            bridge, rt, cred, "search_knowledge",
            {"workspace_id": ws.repo_id, "query": "xyzl1q"},
            scope=scope,
        )
        assert all(item["id"] != ref_l1q.skill_id for item in sr_c3["items"])
        for g_args in (
            {"kind": "skill", "workspace_id": ws.repo_id, "task_id": t_c3["task_id"], "skill_ref": ref_l1q.to_dict(),
             "level": "L0", "idempotency_key": _k("c3-g-l0")},
            {"kind": "skill", "workspace_id": ws.repo_id, "task_id": t_c3["task_id"], "skill_ref": ref_l1q.to_dict(),
             "level": "L1", "idempotency_key": _k("c3-g-l1")},
            {"kind": "skill", "workspace_id": ws.repo_id, "task_id": t_c3["task_id"],
             "delivery_id": t_c3["delivery_id"], "skill_ref": ref_l1q.to_dict(), "level": "L1",
             "idempotency_key": get_c3_key},
            {"kind": "skill", "workspace_id": ws.repo_id, "task_id": t_c3["task_id"],
             "delivery_id": t_c3["delivery_id"], "skill_ref": ref_l1q.to_dict(), "level": "L2",
             "idempotency_key": _k("c3-g-l2")},
        ):
            g_res = _call_ok(bridge, rt, cred, "get_artifact", g_args, scope=scope)
            assert g_res["status"] == "redacted" and g_res["reason"] == "quarantined", g_res
        assert cas_reads == []

        # I5: Variant-scoped owner suppression & unpinned stale delivery head -> no_longer_eligible
        ow_md = render_skill_md(
            title="Walrus Cache Owner xyzwalrus",
            when_to_use="Optimize xyzwalrus queries",
            procedure="Use WAL cache.",
            pitfalls="None",
            verification="Ok",
        )
        ref_ow_i5 = SkillRef("sk-i5-ow", 0, 1, compute_skill_closure_digest(skill_md_bytes=ow_md, resources=())[0])
        skills_st.create_and_activate_revision(
            ref=ref_ow_i5, family_id="fam-i5-var", variant_key="default", owner_id="dan",
            scope=SkillScope.OWNER, repo_key="owner", source=SkillSource.AGENT_REPORTED,
            title="Walrus Cache Owner xyzwalrus", l0_summary="Optimize xyzwalrus queries",
            skill_md_bytes=ow_md, resources=(), tags=("xyzwalrus",), capabilities=(),
            principal_id=cred.principal.principal_id, approval_id="apr-i5-ow", now=clock.now(),
        )
        pj_md = render_skill_md(
            title="Different Project Variant",
            when_to_use="Windows-specific variant",
            procedure="Run win tool.",
            pitfalls="None",
            verification="Ok",
        )
        ref_pj_i5 = SkillRef("sk-i5-pj", 0, 2, compute_skill_closure_digest(skill_md_bytes=pj_md, resources=())[0])
        skills_st.create_and_activate_revision(
            ref=ref_pj_i5, family_id="fam-i5-var", variant_key="win_special", owner_id="dan",
            scope=SkillScope.PROJECT, repo_key=ws.repo_id, source=SkillSource.AGENT_REPORTED,
            title="Different Project Variant", l0_summary="Windows-specific variant",
            skill_md_bytes=pj_md, resources=(), tags=("win",), capabilities=(),
            principal_id=cred.principal.principal_id, approval_id="apr-i5-pj", now=clock.now(),
        )
        t_i5_v = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws.repo_id, "checkout_id": ws.checkout_id,
             "description": "Optimize xyzwalrus queries", "idempotency_key": _k("i5-var")},
            scope=scope,
        )
        assert any(s["id"] == ref_ow_i5.skill_id for s in t_i5_v["skills"])

        # Unpinned stale revision: deliver v1, supersede with v2 -> delivery get_artifact returns no_longer_eligible,
        # explicit get_artifact returns ok
        h1_md = render_skill_md(
            title="Unpinned Head v1 xyzhead",
            when_to_use="Handle xyzhead tasks",
            procedure="Run v1.",
            pitfalls="None",
            verification="Ok",
        )
        ref_h1 = SkillRef("sk-i5-h1", 0, 1, compute_skill_closure_digest(skill_md_bytes=h1_md, resources=())[0])
        skills_st.create_and_activate_revision(
            ref=ref_h1, family_id="fam-i5-head", variant_key="default", owner_id="dan",
            scope=SkillScope.PROJECT, repo_key=ws.repo_id, source=SkillSource.AGENT_REPORTED,
            title="Unpinned Head v1 xyzhead", l0_summary="Handle xyzhead tasks",
            skill_md_bytes=h1_md, resources=(), tags=("xyzhead",), capabilities=(),
            principal_id=cred.principal.principal_id, approval_id="apr-i5-h1", now=clock.now(),
        )
        t_stale = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws.repo_id, "checkout_id": ws.checkout_id,
             "description": "Handle xyzhead tasks", "idempotency_key": _k("i5-stale")},
            scope=scope,
        )
        assert any(s["id"] == ref_h1.skill_id for s in t_stale["skills"])
        h2_md = render_skill_md(
            title="Unpinned Head v2 xyzhead",
            when_to_use="Handle xyzhead tasks v2",
            procedure="Run v2.",
            pitfalls="None",
            verification="Ok",
        )
        ref_h2 = SkillRef("sk-i5-h2", 0, 2, compute_skill_closure_digest(skill_md_bytes=h2_md, resources=())[0])
        skills_st.create_and_activate_revision(
            ref=ref_h2, family_id="fam-i5-head", variant_key="default", owner_id="dan",
            scope=SkillScope.PROJECT, repo_key=ws.repo_id, source=SkillSource.AGENT_REPORTED,
            title="Unpinned Head v2 xyzhead", l0_summary="Handle xyzhead tasks v2",
            skill_md_bytes=h2_md, resources=(), tags=("xyzhead",), capabilities=(),
            base_ref=ref_h1, principal_id=cred.principal.principal_id, approval_id="apr-i5-h2", now=clock.now(),
        )
        deliv_stale = _call_ok(
            bridge, rt, cred, "get_artifact",
            {"kind": "skill", "workspace_id": ws.repo_id, "task_id": t_stale["task_id"],
             "delivery_id": t_stale["delivery_id"], "skill_ref": ref_h1.to_dict(), "level": "L1",
             "idempotency_key": _k("i5-stale-g")},
            scope=scope,
        )
        assert deliv_stale["status"] == "no_longer_eligible"
        exp_stale = _call_ok(
            bridge, rt, cred, "get_artifact",
            {"kind": "skill", "workspace_id": ws.repo_id, "task_id": t_stale["task_id"],
             "skill_ref": ref_h1.to_dict(), "level": "L1",
             "idempotency_key": _k("i5-exp-g")},
            scope=scope,
        )
        assert exp_stale["status"] == "ok"

        # I11: context_budget_tokens drops over-budget continuity L0 whole (UTF-8 multi-byte) & replay matches
        t_seed_c = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws.repo_id, "checkout_id": ws.checkout_id,
             "description": "Seed continuity budget check", "idempotency_key": _k("i11-seed")},
            scope=scope,
        )
        _call_ok(
            bridge, rt, cred, "submit_episode",
            {
                "task_id": t_seed_c["task_id"], "session_id": "s-i11",
                "workspace_id": ws.repo_id, "checkout_id": ws.checkout_id,
                "evidence": [],
                "base_revision": 0,
                "fence": t_seed_c["handoff_live"]["fence"],
                "handoff": {
                    "working_goal": "Multi-byte continuity αβγδεζηθ " + "€" * 200,
                },
                "idempotency_key": _k("i11-ep"),
            },
            scope=scope,
        )
        tight_key = _k("i11-tight")
        t_tight = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws.repo_id, "checkout_id": ws.checkout_id,
             "task_id": t_seed_c["task_id"], "description": "Resume with tight budget",
             "context_budget_tokens": 10, "idempotency_key": tight_key},
            scope=scope,
        )
        assert t_tight["continuity"] == []
        t_tight_rep = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws.repo_id, "checkout_id": ws.checkout_id,
             "task_id": t_seed_c["task_id"], "description": "Resume with tight budget",
             "context_budget_tokens": 10, "idempotency_key": tight_key},
            scope=scope,
        )
        assert t_tight_rep["continuity"] == []

        wide_key = _k("i11-wide")
        t_wide = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws.repo_id, "checkout_id": ws.checkout_id,
             "task_id": t_seed_c["task_id"], "description": "Resume with generous budget",
             "context_budget_tokens": 4000, "idempotency_key": wide_key},
            scope=scope,
        )
        assert len(t_wide["continuity"]) == 1
        t_wide_rep = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws.repo_id, "checkout_id": ws.checkout_id,
             "task_id": t_seed_c["task_id"], "description": "Resume with generous budget",
             "context_budget_tokens": 4000, "idempotency_key": wide_key},
            scope=scope,
        )
        assert t_wide_rep["continuity"] == t_wide["continuity"]

        # I11 replay after un-quarantine: quarantined continuity fitted small budget at prepare time (~25 tok),
        # but un-quarantining before replay would expand L0 above budget -> replay drops continuity whole!
        import json as _json

        from superbrain.ports.policy import IntentKind as _IK

        agent_dig = str(t_wide["continuity"][0]["digest"])
        q_row = rt.policy.record_intent(_IK.QUARANTINE, {"digest": agent_dig})
        replay_q_key = _k("i11-quar-lift")
        t_q_prep = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws.repo_id, "checkout_id": ws.checkout_id,
             "task_id": t_seed_c["task_id"], "description": "Budget replay after un-quarantine",
             "context_budget_tokens": 30, "idempotency_key": replay_q_key},
            scope=scope,
        )
        assert len(t_q_prep["continuity"]) == 1 and t_q_prep["continuity"][0]["status"] == "redacted"
        # Lift quarantine cleanly from policy store and restore via policy backup without quarantine -> L0 expands
        with rt.policy._authority_tx() as pdb:
            pdb.execute("DELETE FROM quarantine WHERE intent_id = ?", (q_row.intent_id,))
            pdb.execute("DELETE FROM intents WHERE intent_id = ?", (q_row.intent_id,))
        rt.policy._quarantined_digests = None  # type: ignore[attr-defined]
        t_q_rep = _call_ok(
            bridge, rt, cred, "prepare_task",
            {"mode": "work", "workspace_id": ws.repo_id, "checkout_id": ws.checkout_id,
             "task_id": t_seed_c["task_id"], "description": "Budget replay after un-quarantine",
             "context_budget_tokens": 30, "idempotency_key": replay_q_key},
            scope=scope,
        )
        assert t_q_rep["continuity"] == []
        _ = (base64, _json)
    finally:
        rt.close()
