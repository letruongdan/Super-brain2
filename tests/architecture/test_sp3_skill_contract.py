"""SP3-1 contract tests: MCP v2 skill schema unions, full SkillRef, disjoint results, and domain DTOs."""

from __future__ import annotations

from typing import Any, cast

import jsonschema
import pytest

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import Principal, Scope

SP2_SCHEMA_DIGEST = "sha256:bf535ccd17a8f49cf5f3f31328689c3a0856e491666c71ae95d417c7433eea3b"
SAMPLE_DIGEST = "sha256:" + ("a" * 64)
SAMPLE_DIGEST_B = "sha256:" + ("b" * 64)


def _sub_validator(root_schema: dict[str, Any], def_name: str) -> jsonschema.Draft202012Validator:
    return jsonschema.Draft202012Validator(
        {
            "$schema": root_schema["$schema"],
            "$defs": root_schema["$defs"],
            "$ref": f"#/$defs/{def_name}",
        }
    )


def _principal() -> Principal:
    return Principal(
        principal_id="princ-sp3-01",
        owner_id="owner-sp3-01",
        harness_id="codex-desktop",
        machine_id="mach-win-01",
    )


def _scope() -> Scope:
    return Scope(repo_id="repo-sp3-01", checkout_id="chk-a")


def test_sp3_skill_contract_requires_full_ref_and_disjoint_results() -> None:
    """Missing revision_epoch, mixed result branches, or skill reads lacking full SkillRef must fail closed."""
    from superbrain.core.wire import load_catalog, normalize_call
    from superbrain.domain.skills.model import (
        MAX_CLOSURE_BYTES,
        MAX_RESOURCE_BYTES,
        MAX_RESOURCE_COUNT,
        MAX_RESOURCE_PATH_BYTES,
        MAX_SKILL_MD_BYTES,
        MAX_WHEN_TO_USE_BYTES,
        SkillDraft,
        SkillPatch,
        SkillPinChange,
        SkillRef,
        SkillResourceInput,
        SkillScope,
        SkillStatus,
        truncate_l0_summary,
    )

    catalog = load_catalog()
    assert catalog.schema_digest != SP2_SCHEMA_DIGEST
    root_schema = catalog.schema
    raw_defs = root_schema["$defs"]
    assert isinstance(raw_defs, dict)
    defs = cast(dict[str, Any], raw_defs)
    assert set(defs["SkillScopeEnum"]["enum"]) == {"project", "owner", "public"}
    assert set(defs["SkillScope"]["enum"]) == {"project", "owner"}
    assert set(defs["SkillStatus"]["enum"]) == {s.value for s in SkillStatus}

    skill_ref_v = _sub_validator(root_schema, "SkillRef")
    submit_in = jsonschema.Draft202012Validator(catalog.tools["submit_episode"].input_schema)
    submit_out = jsonschema.Draft202012Validator(catalog.tools["submit_episode"].output_schema)
    prep_out = jsonschema.Draft202012Validator(catalog.tools["prepare_task"].output_schema)
    search_out = jsonschema.Draft202012Validator(catalog.tools["search_knowledge"].output_schema)
    get_art_in = jsonschema.Draft202012Validator(catalog.tools["get_artifact"].input_schema)
    get_art_out = jsonschema.Draft202012Validator(catalog.tools["get_artifact"].output_schema)
    read_ack_v = _sub_validator(root_schema, "ReadAckInput")
    outcome_in = jsonschema.Draft202012Validator(catalog.tools["record_outcome"].input_schema)
    req_imp_in = jsonschema.Draft202012Validator(catalog.tools["request_improvement"].input_schema)

    full_ref: dict[str, Any] = {
        "skill_id": "skill-tdd-01",
        "revision_epoch": 2,
        "revision": 3,
        "digest": SAMPLE_DIGEST,
    }
    assert skill_ref_v.is_valid(full_ref)
    assert not skill_ref_v.is_valid({k: v for k, v in full_ref.items() if k != "revision_epoch"})
    assert not skill_ref_v.is_valid({**full_ref, "revision_epoch": True})
    assert not skill_ref_v.is_valid({**full_ref, "revision": 0})
    with pytest.raises(BrainError) as exc_ref:
        SkillRef.from_dict({k: v for k, v in full_ref.items() if k != "revision_epoch"})
    assert exc_ref.value.code is ErrorCode.INVALID_INPUT

    principal = _principal()
    scope = _scope()

    # 1. submit_episode: skill_draft / skill_patch / skill_pin validation & mutual exclusion
    base_ep: dict[str, Any] = {
        "schema_version": "2.0",
        "task_id": "task-sp3-01",
        "session_id": "sess-sp3-01",
        "workspace_id": "repo-sp3-01",
        "checkout_id": "chk-a",
        "evidence": [],
        "idempotency_key": "idem_sp3_skill_contract_01",
    }
    valid_draft: dict[str, Any] = {
        "title": "Run targeted pytest before commit",
        "when_to_use": "After editing Python modules in a feature branch.",
        "procedure": "1. Run pytest on changed module.\n2. Inspect failures.",
        "pitfalls": "Do not ignore skipped tests.",
        "verification": "Exit code 0 with 0 failures.",
        "tags": ["pytest", "tdd"],
        "capabilities": ["python"],
        "adopt": True,
        "client_risk_hint": "low",
    }
    draft_call = normalize_call(
        "submit_episode", {**base_ep, "skill_draft": valid_draft}, principal, selected_scope=scope
    )
    draft_arg = draft_call.arguments["skill_draft"]
    assert isinstance(draft_arg, dict) and draft_arg["adopt"] is True
    assert submit_in.is_valid({**base_ep, "skill_draft": valid_draft})

    # Mixing skill_draft with handoff or skill_patch fails
    for bad_mix in (
        {**base_ep, "skill_draft": valid_draft, "skill_pin": {"family_id": "fam-1", "action": "unpin"}},
        {
            **base_ep,
            "skill_draft": valid_draft,
            "handoff": {"working_goal": "g"},
            "base_revision": 0,
            "fence": {"restore_epoch": 0, "writer_generation": 0},
        },
        {**base_ep, "skill_patch": {"procedure": "new step"}},  # missing base_ref
        {
            **base_ep,
            "skill_patch": {"base_ref": {k: v for k, v in full_ref.items() if k != "revision_epoch"}, "procedure": "x"},
        },
        {**base_ep, "skill_pin": {"family_id": "fam-1", "action": "pin"}},  # missing target_ref
        {**base_ep, "skill_pin": {"family_id": "fam-1", "action": "unpin", "target_ref": full_ref}},
        {**base_ep, "skill_pin": {"family_id": "fam-1", "action": "acknowledge_pin_loss", "target_ref": full_ref}},
    ):
        assert not submit_in.is_valid(bad_mix)
        with pytest.raises(BrainError) as exc_mix:
            normalize_call("submit_episode", bad_mix, principal, selected_scope=scope)
        assert exc_mix.value.code is ErrorCode.INVALID_INPUT

    # 2. SubmitEpisodeResult: 3 skill branches + SP2 plain/handoff disjointness
    stored_data: dict[str, Any] = {
        "episode_id": "ep-1",
        "evidence_ids": [],
        "candidate_lesson_id": None,
        "skill_status": "stored",
        "skill_ref": full_ref,
        "skill_scope": "project",
        "family_id": "fam-1",
        "variant_id": "default",
        "pin_state": {"pinned_ref": full_ref, "pin_changed": True},
        "similar_skill_refs": [],
        "project_content_warnings": [],
    }
    stored_ok: dict[str, Any] = {"ok": True, "data": stored_data}
    pending_data: dict[str, Any] = {
        "episode_id": "ep-2",
        "evidence_ids": [],
        "skill_status": "pending_approval",
        "skill_ref": full_ref,
        "skill_scope": "project",
        "family_id": "fam-1",
        "variant_id": "default",
        "pin_state": {"pinned_ref": None, "pin_changed": False, "adopt_ignored_reason": "pending_approval"},
        "similar_skill_refs": [],
        "project_content_warnings": [],
        "proposal_ref": "prop-1",
    }
    pending_ok: dict[str, Any] = {"ok": True, "data": pending_data}
    pin_data: dict[str, Any] = {
        "episode_id": "ep-3",
        "evidence_ids": [],
        "skill_status": "pin_changed",
        "family_id": "fam-1",
        "pin_before": None,
        "pin_after": full_ref,
    }
    pin_ok: dict[str, Any] = {"ok": True, "data": pin_data}
    policy_ok: dict[str, Any] = {"ok": True, "data": {"skill_status": "not_stored_policy"}}
    for valid_res in (stored_ok, pending_ok, pin_ok, policy_ok):
        assert submit_out.is_valid(valid_res), valid_res

    bad_submit_results: list[dict[str, Any]] = [
        # pending_approval without proposal_ref
        {k: v for k, v in pending_data.items() if k != "proposal_ref"},
        # stored with proposal_ref
        {**stored_data, "proposal_ref": "prop-unexpected"},
        # pin_changed mixed with skill_ref
        {**pin_data, "skill_ref": full_ref},
        # not_stored_policy leaking episode_id or skill_ref
        {"skill_status": "not_stored_policy", "episode_id": "ep-leak"},
        {"skill_status": "not_stored_policy", "skill_ref": full_ref},
        # stored missing revision_epoch in skill_ref
        {**stored_data, "skill_ref": {k: v for k, v in full_ref.items() if k != "revision_epoch"}},
    ]
    for bad_data in bad_submit_results:
        assert not submit_out.is_valid({"ok": True, "data": bad_data}), bad_data

    # 3. get_artifact: skill branch requires full skill_ref, supports optional delivery_id
    skill_get_delivery: dict[str, JsonValue] = {
        "schema_version": "2.0",
        "workspace_id": "repo-sp3-01",
        "task_id": "task-sp3-01",
        "kind": "skill",
        "skill_ref": full_ref,
        "delivery_id": "deliv-sp3-01",
        "level": "L1",
        "idempotency_key": "idem_get_skill_deliv_01",
    }
    skill_get_explicit: dict[str, JsonValue] = {
        "schema_version": "2.0",
        "workspace_id": "repo-sp3-01",
        "task_id": "task-sp3-01",
        "skill_ref": full_ref,
        "level": "L2",
        "idempotency_key": "idem_get_skill_expl_01",
    }
    assert get_art_in.is_valid(skill_get_delivery)
    assert get_art_in.is_valid(skill_get_explicit)
    normalize_call("get_artifact", skill_get_delivery, principal, selected_scope=scope)
    normalize_call("get_artifact", skill_get_explicit, principal, selected_scope=scope)

    bad_gets: tuple[dict[str, JsonValue], ...] = (
        # skill kind without skill_ref
        {
            "schema_version": "2.0",
            "workspace_id": "repo-sp3-01",
            "task_id": "task-sp3-01",
            "kind": "skill",
            "artifact_id": "skill-tdd-01",
            "revision": 3,
            "level": "L1",
            "idempotency_key": "idem_bad_skill_get_01",
        },
        # delivery_id without skill_ref
        {
            "schema_version": "2.0",
            "workspace_id": "repo-sp3-01",
            "task_id": "task-sp3-01",
            "delivery_id": "deliv-sp3-01",
            "artifact_id": "skill-tdd-01",
            "revision": 3,
            "level": "L1",
            "idempotency_key": "idem_bad_skill_get_02",
        },
        # skill_ref missing revision_epoch
        {
            **skill_get_explicit,
            "skill_ref": {k: v for k, v in full_ref.items() if k != "revision_epoch"},
        },
    )
    for bad_get in bad_gets:
        assert not get_art_in.is_valid(bad_get)
        with pytest.raises(BrainError) as exc_get:
            normalize_call("get_artifact", bad_get, principal, selected_scope=scope)
        assert exc_get.value.code is ErrorCode.INVALID_INPUT

    # GetArtifactResult: no_longer_eligible branch & disjointness
    assert get_art_out.is_valid(
        {
            "ok": True,
            "data": {
                "status": "no_longer_eligible",
                "delivery_id": "deliv-sp3-01",
                "skill_ref": full_ref,
                "reason": "pin_changed",
            },
        }
    )
    assert not get_art_out.is_valid(
        {
            "ok": True,
            "data": {
                "status": "no_longer_eligible",
                "delivery_id": "deliv-sp3-01",
                "skill_ref": full_ref,
                "reason": "pin_changed",
                "resources": [],
            },
        }
    )

    # 4. prepare_task skills L0 metadata + skill_review seam + search_knowledge
    skill_l0 = {
        "kind": "skill",
        "id": "skill-tdd-01",
        "revision_epoch": 2,
        "revision": 3,
        "digest": SAMPLE_DIGEST,
        "scope": "project",
        "source": "agent_reported",
        "promoted": False,
        "family_id": "fam-1",
        "variant_id": "default",
        "summary": "Run targeted pytest before commit.",
    }
    prep_base: dict[str, Any] = {
        "workspace_id": "repo-sp3-01",
        "checkout_id": "chk-a",
        "source_snapshot_id": "snap-1",
        "snapshot_status": "available",
        "degraded_codes": ["skill_pin_lost", "skill_review_pending", "skill_revocation_history_unknown"],
        "task_id": "task-sp3-01",
        "delivery_id": "deliv-sp3-01",
        "skills": [skill_l0],
        "lessons": [],
        "continuity": [],
        "context": [],
        "finishing_gates": [],
        "skill_review": {
            "task_id": "task-sp3-01",
            "session_ref": "sref-1",
            "source_window_digest": SAMPLE_DIGEST,
            "reason": "flag_disabled",
            "material_refs": [],
        },
    }
    assert prep_out.is_valid({"ok": True, "data": prep_base})
    assert prep_out.is_valid(
        {
            "ok": True,
            "data": {
                **prep_base,
                "skill_review": {
                    "task_id": "task-sp3-01",
                    "session_ref": "sref-1",
                    "source_window_digest": SAMPLE_DIGEST,
                    "reason": "blocked_by_policy",
                },
            },
        }
    )
    # blocked_by_policy must NOT include material_refs
    assert not prep_out.is_valid(
        {
            "ok": True,
            "data": {
                **prep_base,
                "skill_review": {
                    "task_id": "task-sp3-01",
                    "session_ref": "sref-1",
                    "source_window_digest": SAMPLE_DIGEST,
                    "reason": "blocked_by_policy",
                    "material_refs": [],
                },
            },
        }
    )
    # skill item missing revision_epoch must be rejected
    assert not prep_out.is_valid(
        {
            "ok": True,
            "data": {
                **prep_base,
                "skills": [{k: v for k, v in skill_l0.items() if k != "revision_epoch"}],
            },
        }
    )

    assert search_out.is_valid(
        {
            "ok": True,
            "data": {
                "items": [
                    {
                        "artifact_id": "skill-tdd-01",
                        "kind": "skill",
                        "revision_epoch": 2,
                        "revision": 3,
                        "digest": SAMPLE_DIGEST,
                        "scope": "project",
                        "source": "agent_reported",
                        "promoted": False,
                        "family_id": "fam-1",
                        "variant_id": "default",
                        "summary": "Run targeted pytest before commit.",
                    }
                ]
            },
        }
    )
    assert not search_out.is_valid(
        {
            "ok": True,
            "data": {
                "items": [
                    {
                        "artifact_id": "skill-tdd-01",
                        "kind": "skill",
                        "revision": 3,
                        "digest": SAMPLE_DIGEST,
                        "summary": "Missing epoch and scope.",
                    }
                ]
            },
        }
    )

    # 5. ReadAckInput union & record_outcome applied_refs skill epoch & request_improvement job_kind
    skill_ack = {
        "artifact_kind": "skill",
        "served_receipt_id": "rcpt-skill-1",
        "task_id": "task-sp3-01",
        "artifact_id": "skill-tdd-01",
        "revision_epoch": 2,
        "revision": 3,
        "artifact_digest": SAMPLE_DIGEST,
        "resource_digests": [{"name": "SKILL.md", "digest": SAMPLE_DIGEST_B}],
    }
    handoff_ack = {
        "served_receipt_id": "rcpt-hand-1",
        "task_id": "task-sp3-01",
        "artifact_id": "hand-1",
        "revision_epoch": 1,
        "revision": 1,
        "resource_digests": [{"name": "handoff_header", "digest": SAMPLE_DIGEST_B}],
    }
    assert read_ack_v.is_valid(skill_ack)
    assert read_ack_v.is_valid(handoff_ack)
    assert not read_ack_v.is_valid({k: v for k, v in skill_ack.items() if k != "artifact_digest"})
    assert not read_ack_v.is_valid({**handoff_ack, "artifact_digest": SAMPLE_DIGEST})

    assert outcome_in.is_valid(
        {
            "schema_version": "2.0",
            "workspace_id": "repo-sp3-01",
            "delivery_id": "deliv-sp3-01",
            "outcome": "success",
            "applied_refs": [
                {
                    "kind": "skill",
                    "id": "skill-tdd-01",
                    "revision_epoch": 2,
                    "revision": 3,
                    "digest": SAMPLE_DIGEST,
                }
            ],
            "read_acks": [skill_ack],
            "idempotency_key": "idem_outcome_skill_01",
        }
    )
    bad_outcome_missing_epoch: dict[str, JsonValue] = {
        "schema_version": "2.0",
        "workspace_id": "repo-sp3-01",
        "delivery_id": "deliv-sp3-01",
        "outcome": "success",
        "applied_refs": [
            {
                "kind": "skill",
                "id": "skill-tdd-01",
                "revision": 3,
                "digest": SAMPLE_DIGEST,
            }
        ],
        "idempotency_key": "idem_outcome_skill_02",
    }
    assert not outcome_in.is_valid(bad_outcome_missing_epoch)
    with pytest.raises(BrainError) as exc_out:
        normalize_call("record_outcome", bad_outcome_missing_epoch, principal, selected_scope=scope)
    assert exc_out.value.code is ErrorCode.INVALID_INPUT

    assert req_imp_in.is_valid(
        {
            "schema_version": "2.0",
            "workspace_id": "repo-sp3-01",
            "task_id": "task-sp3-01",
            "job_kind": "skill_review",
            "idempotency_key": "idem_req_imp_skill_01",
        }
    )

    # 6. Domain DTOs & §19 UTF-8 exact boundary / boundary+1 checks
    assert MAX_SKILL_MD_BYTES == 16_384
    assert MAX_WHEN_TO_USE_BYTES == 2_048
    assert MAX_RESOURCE_BYTES == 32_768
    assert MAX_RESOURCE_COUNT == 16
    assert MAX_CLOSURE_BYTES == 131_072
    assert MAX_RESOURCE_PATH_BYTES == 256

    # L0 UTF-8 boundary safe truncation <= 600 bytes
    truncated = truncate_l0_summary("é" * 400)
    assert len(truncated.encode("utf-8")) <= 600
    assert truncated.endswith("…")

    # Domain SkillDraft enforces when_to_use <= 2048 UTF-8 bytes
    exact_wtu = "a" * MAX_WHEN_TO_USE_BYTES
    draft_ok = SkillDraft(
        title="Title",
        when_to_use=exact_wtu,
        procedure="Step 1",
        pitfalls="Pitfall 1",
        verification="Verify 1",
    )
    assert draft_ok.scope is SkillScope.PROJECT
    with pytest.raises(BrainError) as exc_wtu:
        SkillDraft(
            title="Title",
            when_to_use="a" * (MAX_WHEN_TO_USE_BYTES + 1),
            procedure="Step 1",
            pitfalls="Pitfall 1",
            verification="Verify 1",
        )
    assert exc_wtu.value.code is ErrorCode.INVALID_INPUT

    # Domain SkillResourceInput enforces decoded <= 32768 bytes and relpath <= 256 bytes / safe path
    res_ok = SkillResourceInput(name="a" * MAX_RESOURCE_PATH_BYTES, encoding="utf-8", content="x" * MAX_RESOURCE_BYTES)
    assert res_ok.executable is False
    with pytest.raises(BrainError) as exc_res_size:
        SkillResourceInput(name="notes.txt", encoding="utf-8", content="x" * (MAX_RESOURCE_BYTES + 1))
    assert exc_res_size.value.code is ErrorCode.INVALID_INPUT
    for bad_path, expected_code in (
        ("a" * (MAX_RESOURCE_PATH_BYTES + 1), ErrorCode.INVALID_INPUT),
        ("SKILL.md", ErrorCode.INVALID_INPUT),
        ("../escape.py", ErrorCode.UNSAFE_PATH),
        ("CON", ErrorCode.UNSAFE_PATH),
        ("\\\\server\\share\\x", ErrorCode.UNSAFE_PATH),
    ):
        with pytest.raises(BrainError) as exc_path:
            SkillResourceInput(name=bad_path, encoding="utf-8", content="ok")
        assert exc_path.value.code is expected_code

    # SkillPatch & SkillPinChange domain invariants
    ref_obj = SkillRef.from_dict(full_ref)
    patch_ok = SkillPatch(base_ref=ref_obj, procedure="updated step")
    assert patch_ok.base_ref == ref_obj
    with pytest.raises(BrainError):
        SkillPinChange(family_id="fam-1", action="pin", target_ref=None)
    with pytest.raises(BrainError):
        SkillPinChange(family_id="fam-1", action="unpin", target_ref=ref_obj)

    # 7. Handshake rejects stale SP2 schema_digest with UNSUPPORTED_VERSION
    import json

    from superbrain.cli_api._loopback_wire import decode_identity_response
    from superbrain.core.kernel import ENDPOINT_CONTRACT

    stale_body = json.dumps(
        {
            "contract": ENDPOINT_CONTRACT,
            "store_id": "store-sp3-01",
            "instance_id": "inst-sp3-01",
            "writer_epoch": 1,
            "schema_digest": SP2_SCHEMA_DIGEST,
        }
    ).encode("utf-8")
    with pytest.raises(BrainError) as exc_digest:
        decode_identity_response(stale_body, expected_schema_digest=catalog.schema_digest)
    assert exc_digest.value.code is ErrorCode.UNSUPPORTED_VERSION

    fresh_body = json.dumps(
        {
            "contract": ENDPOINT_CONTRACT,
            "store_id": "store-sp3-01",
            "instance_id": "inst-sp3-01",
            "writer_epoch": 1,
            "schema_digest": catalog.schema_digest,
        }
    ).encode("utf-8")
    verified_identity, verified_contract, verified_digest = decode_identity_response(
        fresh_body, expected_schema_digest=catalog.schema_digest
    )
    assert verified_identity.store_id == "store-sp3-01"
    assert verified_contract == ENDPOINT_CONTRACT
    assert verified_digest == catalog.schema_digest
