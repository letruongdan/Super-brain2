"""Schema-versioned state migration from v1 public-bundle stores to v2 fail-closed invariants."""

from __future__ import annotations

from collections.abc import Mapping
from enum import Enum
from typing import TypeVar

from superbrain.core._kernel_base import (
    require_non_negative_int,
    require_opaque_id,
    require_positive_int,
    require_sha256_digest,
)
from superbrain.core._kernel_workspace import require_canonical_timestamp
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.improvement.public_bundle._reconcile import _ZERO_DIGEST, validate_retained_intent_skills
from superbrain.domain.improvement.public_bundle.models import (
    EXPORT_INTENT_SCHEMA_VERSION,
    LOCK_SCHEMA_VERSION,
    POLICY_SCHEMA_VERSION,
    ExportedSkillRecord,
    ExportIntentRecord,
    ExportIntentStatus,
    O1DecisionStatus,
    O1LicensePolicy,
    PublicRevocationEntry,
    PublicSkillId,
    RepoExportPolicy,
    ResourceExportMapping,
    RevocationReasonCode,
    SkillRef,
)
from superbrain.domain.improvement.public_bundle.revocation import LockHwmState, PolicyBundleState

_E = TypeVar("_E", bound=Enum)


def _req_v1_schema(raw: object, label: str) -> None:
    if type(raw) is not int or raw != 1:
        raise BrainError(ErrorCode.UNSUPPORTED_VERSION, f"expected {label} schema_version == 1 for migration")


def _as_map(raw: object, label: str) -> Mapping[str, object]:
    if not isinstance(raw, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {label} mapping")
    return raw


def _req_key(m: Mapping[str, object], key: str, label: str) -> object:
    if key not in m:
        raise BrainError(ErrorCode.INVALID_INPUT, f"missing {label}.{key}")
    return m[key]


def _req_str(raw: object, label: str) -> str:
    if not isinstance(raw, str):
        raise BrainError(ErrorCode.INVALID_INPUT, f"expected str for {label}")
    return raw


def _req_bool(raw: object, label: str) -> bool:
    if type(raw) is not bool:
        raise BrainError(ErrorCode.INVALID_INPUT, f"expected bool for {label}")
    return raw


def _req_enum(enum_cls: type[_E], raw: object, label: str) -> _E:
    if isinstance(raw, enum_cls):
        return raw
    val = _req_str(raw, label)
    try:
        return enum_cls(val)
    except ValueError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {label}") from exc


def _parse_pairs(raw: object, label: str) -> list[tuple[object, object]]:
    if isinstance(raw, Mapping):
        return list(raw.items())
    if not isinstance(raw, (list, tuple)):
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {label}")
    pairs: list[tuple[object, object]] = []
    for item in raw:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {label} entry")
        pairs.append((item[0], item[1]))
    return pairs


def _parse_o1(raw: object) -> O1LicensePolicy:
    if isinstance(raw, O1LicensePolicy):
        return raw
    m = _as_map(raw, "o1_policy")
    status = _req_enum(O1DecisionStatus, _req_key(m, "decision_status", "o1_policy"), "o1_policy.decision_status")
    if "compatible_resource_licenses" in m:
        compat = m["compatible_resource_licenses"]
        if not isinstance(compat, (list, tuple, set, frozenset)):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid o1_policy.compatible_resource_licenses")
        compat_set = frozenset(_req_str(x, "o1_policy.compatible_resource_licenses[]") for x in compat)
    elif status is O1DecisionStatus.UNRESOLVED:
        compat_set = O1LicensePolicy(O1DecisionStatus.UNRESOLVED, None).compatible_resource_licenses
    else:
        raise BrainError(ErrorCode.INVALID_INPUT, "missing o1_policy.compatible_resource_licenses")
    b_lic = m.get("bundle_license_spdx")
    if b_lic is not None:
        b_lic = _req_str(b_lic, "o1_policy.bundle_license_spdx")
    note = _req_str(m["decision_note"], "o1_policy.decision_note") if "decision_note" in m else ""
    return O1LicensePolicy(status, b_lic, compat_set, note)


def _parse_repos(raw: object) -> dict[str, RepoExportPolicy]:
    out: dict[str, RepoExportPolicy] = {}
    for k, val in _as_map(raw, "repo_policies").items():
        ks = _req_str(k, "repo_policies key")
        if isinstance(val, RepoExportPolicy):
            if val.repo_id != ks:
                raise BrainError(ErrorCode.INVALID_INPUT, "repo_policies key mismatch")
            out[ks] = val
            continue
        rm = _as_map(val, "repo_policy")
        repo_id = _req_str(_req_key(rm, "repo_id", "repo_policy"), "repo_policy.repo_id")
        if repo_id != ks:
            raise BrainError(ErrorCode.INVALID_INPUT, "repo_policies key mismatch")
        out[ks] = RepoExportPolicy(
            repo_id,
            _req_str(_req_key(rm, "owner_id", "repo_policy"), "repo_policy.owner_id"),
            _req_bool(_req_key(rm, "provider_egress", "repo_policy"), "repo_policy.provider_egress"),
            _req_bool(_req_key(rm, "public_export_allowed", "repo_policy"), "repo_policy.public_export_allowed"),
        )
    return out


def _parse_pid(raw: object) -> PublicSkillId:
    if isinstance(raw, PublicSkillId):
        return raw
    m = _as_map(raw, "public_id")
    return PublicSkillId(
        _req_str(_req_key(m, "public_name", "public_id"), "public_id.public_name"),
        _req_str(_req_key(m, "bundle_digest", "public_id"), "public_id.bundle_digest"),
    )


def _parse_sref(raw: object) -> SkillRef:
    if isinstance(raw, SkillRef):
        return raw
    m = _as_map(raw, "skill_ref")
    ep, rev = _req_key(m, "revision_epoch", "skill_ref"), _req_key(m, "revision", "skill_ref")
    if type(ep) is not int or type(rev) is not int:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid SkillRef epoch or revision")
    return SkillRef(
        _req_str(_req_key(m, "skill_id", "skill_ref"), "skill_ref.skill_id"),
        ep,
        rev,
        _req_str(_req_key(m, "digest", "skill_ref"), "skill_ref.digest"),
    )


def _parse_rmap(raw: object) -> ResourceExportMapping:
    if isinstance(raw, ResourceExportMapping):
        return raw
    rm = _as_map(raw, "resource_mapping")
    return ResourceExportMapping(
        _req_str(_req_key(rm, "bundle_path", "resource_mapping"), "resource_mapping.bundle_path"),
        _req_str(_req_key(rm, "source_resource_digest", "resource_mapping"), "resource_mapping.source_resource_digest"),
        _req_str(_req_key(rm, "filtered_digest", "resource_mapping"), "resource_mapping.filtered_digest"),
    )


def _parse_intent(raw: object, eid_key: str) -> ExportIntentRecord:
    raw = _as_map(raw, "export_intent")
    if "schema_version" in raw:
        _req_v1_schema(raw["schema_version"], "export_intent")
    eid = _req_str(raw["export_id"], "export_intent.export_id") if "export_id" in raw else eid_key
    if eid != eid_key:
        raise BrainError(ErrorCode.INVALID_INPUT, "export_intent.export_id mismatch")
    bseq = _req_key(raw, "bundle_sequence", "export_intent")
    if type(bseq) is not int:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid export_intent.bundle_sequence")
    dest = _req_str(_req_key(raw, "destination", "export_intent"), "export_intent.destination")
    mdig = _req_str(_req_key(raw, "manifest_digest", "export_intent"), "export_intent.manifest_digest")
    st = _req_enum(ExportIntentStatus, _req_key(raw, "status", "export_intent"), "export_intent.status")
    comp_at_raw = raw.get("completed_at")
    comp_at = _req_str(comp_at_raw, "export_intent.completed_at") if comp_at_raw is not None else None
    cr_at = _req_str(_req_key(raw, "created_at", "export_intent"), "export_intent.created_at")
    raw_sk, raw_rv = raw.get("skills", ()), raw.get("revocations_included", ())
    if not isinstance(raw_sk, (list, tuple)) or not isinstance(raw_rv, (list, tuple)):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid v1 export intent skills or revocations")
    revs_list: list[PublicRevocationEntry] = []
    for r in raw_rv:
        if isinstance(r, PublicRevocationEntry):
            if (not isinstance(r.public_id, PublicSkillId) or not isinstance(r.reason_code, RevocationReasonCode)):
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid revocations_included entry")
            require_canonical_timestamp(r.revoked_at)
            revs_list.append(r)
            continue
        rm_rev = _as_map(r, "revocations_included")
        revs_list.append(PublicRevocationEntry(
            _parse_pid(_req_key(rm_rev, "public_id", "revocations_included")),
            _req_enum(RevocationReasonCode, _req_key(rm_rev, "reason_code", "revocations_included"), "rev.reason_code"),
            _req_str(_req_key(rm_rev, "revoked_at", "revocations_included"), "rev.revoked_at"),
        ))
    revs = tuple(revs_list)
    skills: list[ExportedSkillRecord] = []
    for sk in raw_sk:
        if isinstance(sk, ExportedSkillRecord):
            if (not isinstance(sk.source_skill_ref, SkillRef) or not isinstance(sk.public_id, PublicSkillId)
                    or not isinstance(sk.resource_mappings, tuple)
                    or any(not isinstance(m, ResourceExportMapping) for m in sk.resource_mappings)):
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid exported_skill")
            skills.append(sk)
            continue
        sm = _as_map(sk, "exported_skill")
        raw_maps = _req_key(sm, "resource_mappings", "exported_skill")
        if not isinstance(raw_maps, (list, tuple)):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid v1 resource_mappings")
        skills.append(ExportedSkillRecord(
            _parse_sref(_req_key(sm, "source_skill_ref", "exported_skill")),
            _parse_pid(_req_key(sm, "public_id", "exported_skill")),
            tuple(_parse_rmap(rm) for rm in raw_maps),
        ))
    skills_t = tuple(skills)
    is_legacy_placeholder = (
        st in (ExportIntentStatus.MAYBE_EXPORTED, ExportIntentStatus.UNEMITTED_WITHDRAWN)
        and not skills_t
        and dest in ("unemitted.invalid/withdrawn", "unemitted://withdrawn")
        and mdig == _ZERO_DIGEST
        and comp_at is None
        and eid == f"reconciled-unemitted-seq-{bseq}"
    )
    if is_legacy_placeholder:
        return ExportIntentRecord(
            export_id=eid, bundle_sequence=bseq, destination="unemitted.invalid/withdrawn",
            manifest_digest=_ZERO_DIGEST, status=ExportIntentStatus.UNEMITTED_WITHDRAWN, skills=(),
            revocations_included=revs, created_at=cr_at, completed_at=None, schema_version=EXPORT_INTENT_SCHEMA_VERSION,
        )
    if st is ExportIntentStatus.UNEMITTED_WITHDRAWN or not skills_t:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "corrupt v1 export intent fails migration")
    rec = ExportIntentRecord(
        export_id=eid, bundle_sequence=bseq, destination=dest, manifest_digest=mdig,
        status=st, skills=skills_t, revocations_included=revs,
        created_at=cr_at, completed_at=comp_at, schema_version=EXPORT_INTENT_SCHEMA_VERSION,
    )
    validate_retained_intent_skills(rec)
    return rec


def _rev_entry(val: object) -> tuple[RevocationReasonCode, str]:
    if not isinstance(val, (list, tuple)) or len(val) != 2:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid revocation entry tuple")
    r_val, ts_val = val
    return (
        _req_enum(RevocationReasonCode, r_val, "revocation.reason_code"),
        require_canonical_timestamp(_req_str(ts_val, "revocation.revoked_at")),
    )


def migrate_v1_store_state(
    policy_data: Mapping[str, object], lock_data: Mapping[str, object],
) -> tuple[PolicyBundleState, LockHwmState]:
    """Migrate a v1 serialized policy + lock store snapshot to schema v2, upgrading unemitted placeholders."""
    pm, lm = _as_map(policy_data, "policy_data"), _as_map(lock_data, "lock_data")
    _req_v1_schema(pm.get("schema_version"), "policy")
    _req_v1_schema(lm.get("schema_version"), "lock")
    lock = LockHwmState(
        trust_generation_hwm=require_positive_int(_req_key(lm, "trust_generation_hwm", "lock_data")),
        export_sequence_hwm=require_non_negative_int(lm.get("export_sequence_hwm", 0)),
        reconciliation_required=_req_bool(lm.get("reconciliation_required", False), "lock.reconciliation_required"),
        security_epoch_hwm=require_non_negative_int(lm.get("security_epoch_hwm", 0)),
        schema_version=LOCK_SCHEMA_VERSION,
        security_markers_unverified=_req_bool(lm.get("security_markers_unverified", False), "lock.markers_unverified"),
    )
    raw_nonces, raw_quar = pm.get("used_nonces", ()), pm.get("quarantined_digests", ())
    if (
        not isinstance(raw_nonces, (list, tuple, set, frozenset))
        or not isinstance(raw_quar, (list, tuple, set, frozenset))
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid nonce or quarantine collection")
    intents = {
        _req_str(k, "export_intents key"): _parse_intent(v, _req_str(k, "export_intents key"))
        for k, v in _as_map(pm.get("export_intents", {}), "export_intents").items()
    }
    rev_srefs = {_parse_sref(k): _rev_entry(v) for k, v in _parse_pairs(pm.get("revoked_skill_refs", {}), "srefs")}
    rev_pids = {_parse_pid(k): _rev_entry(v) for k, v in _parse_pairs(pm.get("revoked_public_ids", {}), "pids")}
    pol = PolicyBundleState(
        store_id=require_opaque_id(_req_str(_req_key(pm, "store_id", "policy_data"), "store_id"), label="store_id"),
        owner_id=require_opaque_id(_req_str(_req_key(pm, "owner_id", "policy_data"), "owner_id"), label="owner_id"),
        trust_generation=require_positive_int(_req_key(pm, "trust_generation", "policy_data")),
        o1_policy=_parse_o1(_req_key(pm, "o1_policy", "policy_data")),
        risk_policy_version=require_positive_int(pm.get("risk_policy_version", 1)),
        next_bundle_sequence=require_positive_int(pm.get("next_bundle_sequence", 1)),
        reconciliation_required=_req_bool(pm.get("reconciliation_required", False), "policy.reconciliation_required"),
        used_nonces=frozenset(require_opaque_id(_req_str(n, "used_nonces[]"), label="nonce") for n in raw_nonces),
        quarantined_digests=frozenset(require_sha256_digest(_req_str(d, "quarantined_digests[]")) for d in raw_quar),
        revoked_skill_ids={
            require_opaque_id(_req_str(k, "revoked_skill_ids key"), label="skill_id"): _rev_entry(v)
            for k, v in _as_map(pm.get("revoked_skill_ids", {}), "revoked_skill_ids").items()
        },
        revoked_skill_refs=rev_srefs,
        revoked_rights_digests={
            require_sha256_digest(_req_str(k, "revoked_rights_digests key")): _rev_entry(v)
            for k, v in _as_map(pm.get("revoked_rights_digests", {}), "revoked_rights_digests").items()
        },
        revoked_public_ids=rev_pids,
        repo_policies=_parse_repos(pm.get("repo_policies", {})),
        export_intents=intents,
        security_epoch=require_non_negative_int(pm.get("security_epoch", 0)),
        schema_version=POLICY_SCHEMA_VERSION,
        security_markers_unverified=_req_bool(
            pm.get("security_markers_unverified", False), "policy_data.security_markers_unverified",
        ),
    )
    return pol, lock
