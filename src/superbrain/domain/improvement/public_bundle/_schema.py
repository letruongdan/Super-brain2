"""Schema-versioned state migration from v1 public-bundle stores to v2 fail-closed invariants."""

from __future__ import annotations

from collections.abc import Mapping

from superbrain.core._kernel_base import (
    require_non_negative_int,
    require_opaque_id,
    require_positive_int,
    require_sha256_digest,
)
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


def _req_v1_schema(raw: object, label: str) -> None:
    if type(raw) is not int or raw != 1:
        raise BrainError(ErrorCode.UNSUPPORTED_VERSION, f"expected {label} schema_version == 1 for migration")


def _as_map(raw: object, label: str) -> Mapping[str, object]:
    if not isinstance(raw, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {label} mapping")
    return raw


def _parse_o1(raw: object) -> O1LicensePolicy:
    if isinstance(raw, O1LicensePolicy):
        return raw
    m = _as_map(raw, "o1_policy")
    compat = m.get("compatible_resource_licenses")
    compat_set = (
        frozenset(str(x) for x in compat) if isinstance(compat, (list, tuple, set, frozenset))
        else O1LicensePolicy(O1DecisionStatus.UNRESOLVED, None).compatible_resource_licenses
    )
    b_lic = m.get("bundle_license_spdx")
    if b_lic is not None and not isinstance(b_lic, str):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid bundle_license_spdx")
    note = m.get("decision_note", "")
    if not isinstance(note, str):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid decision_note")
    try:
        status = O1DecisionStatus(str(m.get("decision_status")))
    except ValueError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid O1 decision_status") from exc
    return O1LicensePolicy(status, b_lic, compat_set, note)


def _parse_repos(raw: object) -> dict[str, RepoExportPolicy]:
    out: dict[str, RepoExportPolicy] = {}
    for k, val in _as_map(raw, "repo_policies").items():
        if not isinstance(k, str):
            raise BrainError(ErrorCode.INVALID_INPUT, "repo_policies key must be str")
        if isinstance(val, RepoExportPolicy):
            out[k] = val
            continue
        rm = _as_map(val, "repo_policy")
        out[k] = RepoExportPolicy(
            str(rm["repo_id"]), str(rm["owner_id"]),
            bool(rm["provider_egress"]) if type(rm.get("provider_egress")) is bool else _bad_bool(),
            bool(rm["public_export_allowed"]) if type(rm.get("public_export_allowed")) is bool else _bad_bool(),
        )
    return out


def _bad_bool() -> bool:
    raise BrainError(ErrorCode.INVALID_INPUT, "expected bool in v1 migration record")


def _parse_pid(raw: object) -> PublicSkillId:
    if isinstance(raw, PublicSkillId):
        return raw
    m = _as_map(raw, "public_id")
    return PublicSkillId(str(m["public_name"]), str(m["bundle_digest"]))


def _parse_sref(raw: object) -> SkillRef:
    if isinstance(raw, SkillRef):
        return raw
    m = _as_map(raw, "skill_ref")
    ep, rev = m.get("revision_epoch"), m.get("revision")
    if type(ep) is not int or type(rev) is not int:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid SkillRef epoch or revision")
    return SkillRef(str(m["skill_id"]), ep, rev, str(m["digest"]))


def _parse_intent(raw: object, eid_key: str) -> ExportIntentRecord:
    if isinstance(raw, Mapping):
        if "schema_version" in raw:
            _req_v1_schema(raw["schema_version"], "export_intent")
        eid = raw.get("export_id", eid_key)
        bseq = raw.get("bundle_sequence")
        dest, mdig, st_val = raw.get("destination"), raw.get("manifest_digest"), raw.get("status")
        comp_at, cr_at = raw.get("completed_at"), raw.get("created_at")
        raw_sk, raw_rv = raw.get("skills", ()), raw.get("revocations_included", ())
    else:
        raise BrainError(ErrorCode.INVALID_INPUT, "export_intent must be serialized mapping")
    if not isinstance(eid, str) or eid != eid_key or type(bseq) is not int or not isinstance(dest, str):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid v1 export intent header")
    if not isinstance(mdig, str) or not isinstance(cr_at, str) or not isinstance(raw_sk, (list, tuple)):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid v1 export intent fields")
    if not isinstance(raw_rv, (list, tuple)):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid v1 export intent revocations")
    revs = tuple(
        r if isinstance(r, PublicRevocationEntry) else PublicRevocationEntry(
            _parse_pid(_as_map(r, "rev").get("public_id", r)),
            RevocationReasonCode(str(_as_map(r, "rev")["reason_code"])),
            str(_as_map(r, "rev")["revoked_at"]),
        )
        for r in raw_rv
    )
    skills: list[ExportedSkillRecord] = []
    for sk in raw_sk:
        if isinstance(sk, ExportedSkillRecord):
            skills.append(sk)
            continue
        sm = _as_map(sk, "exported_skill")
        raw_maps = sm.get("resource_mappings")
        if not isinstance(raw_maps, (list, tuple)):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid v1 resource_mappings")
        maps = tuple(
            rm if isinstance(rm, ResourceExportMapping) else ResourceExportMapping(
                str(_as_map(rm, "map")["bundle_path"]),
                str(_as_map(rm, "map")["source_resource_digest"]),
                str(_as_map(rm, "map")["filtered_digest"]),
            )
            for rm in raw_maps
        )
        skills.append(ExportedSkillRecord(_parse_sref(sm["source_skill_ref"]), _parse_pid(sm["public_id"]), maps))
    skills_t = tuple(skills)
    is_legacy_placeholder = (
        st_val in ("maybe_exported", "unemitted_withdrawn")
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
    if st_val == "unemitted_withdrawn" or not skills_t:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "corrupt v1 export intent fails migration")
    rec = ExportIntentRecord(
        export_id=eid, bundle_sequence=bseq, destination=dest, manifest_digest=mdig,
        status=ExportIntentStatus(str(st_val)), skills=skills_t, revocations_included=revs,
        created_at=cr_at, completed_at=(str(comp_at) if comp_at is not None else None),
        schema_version=EXPORT_INTENT_SCHEMA_VERSION,
    )
    validate_retained_intent_skills(rec)
    return rec


def _rev_entry(val: object) -> tuple[RevocationReasonCode, str]:
    if not isinstance(val, (list, tuple)) or len(val) != 2:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid revocation entry tuple")
    r_val, ts_val = val
    return (r_val if isinstance(r_val, RevocationReasonCode) else RevocationReasonCode(str(r_val))), str(ts_val)


def migrate_v1_store_state(
    policy_data: Mapping[str, object], lock_data: Mapping[str, object],
) -> tuple[PolicyBundleState, LockHwmState]:
    """Migrate a v1 serialized policy + lock store snapshot to schema v2, upgrading unemitted placeholders."""
    pm, lm = _as_map(policy_data, "policy_data"), _as_map(lock_data, "lock_data")
    _req_v1_schema(pm.get("schema_version"), "policy")
    _req_v1_schema(lm.get("schema_version"), "lock")
    lock = LockHwmState(
        trust_generation_hwm=require_positive_int(lm["trust_generation_hwm"]),
        export_sequence_hwm=require_non_negative_int(lm.get("export_sequence_hwm", 0)),
        reconciliation_required=(bool(lm.get("reconciliation_required", False))
                                 if type(lm.get("reconciliation_required", False)) is bool else _bad_bool()),
        security_epoch_hwm=require_non_negative_int(lm.get("security_epoch_hwm", 0)),
        schema_version=LOCK_SCHEMA_VERSION,
        security_markers_unverified=(bool(lm.get("security_markers_unverified", False))
                                     if type(lm.get("security_markers_unverified", False)) is bool else _bad_bool()),
    )
    raw_nonces, raw_quar = pm.get("used_nonces", ()), pm.get("quarantined_digests", ())
    if (
        not isinstance(raw_nonces, (list, tuple, set, frozenset))
        or not isinstance(raw_quar, (list, tuple, set, frozenset))
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid nonce or quarantine collection")
    intents = {
        str(k): _parse_intent(v, str(k))
        for k, v in _as_map(pm.get("export_intents", {}), "export_intents").items()
    }
    rev_srefs: dict[SkillRef, tuple[RevocationReasonCode, str]] = {}
    raw_sr = pm.get("revoked_skill_refs", {})
    if isinstance(raw_sr, Mapping):
        for k, v in raw_sr.items():
            rev_srefs[_parse_sref(k)] = _rev_entry(v)
    elif isinstance(raw_sr, (list, tuple)):
        for k, v in raw_sr:
            rev_srefs[_parse_sref(k)] = _rev_entry(v)
    else:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid revoked_skill_refs")
    rev_pids: dict[PublicSkillId, tuple[RevocationReasonCode, str]] = {}
    raw_rp = pm.get("revoked_public_ids", {})
    if isinstance(raw_rp, Mapping):
        for k, v in raw_rp.items():
            rev_pids[_parse_pid(k)] = _rev_entry(v)
    elif isinstance(raw_rp, (list, tuple)):
        for k, v in raw_rp:
            rev_pids[_parse_pid(k)] = _rev_entry(v)
    else:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid revoked_public_ids")
    pol = PolicyBundleState(
        store_id=require_opaque_id(pm["store_id"], label="store_id"),
        owner_id=require_opaque_id(pm["owner_id"], label="owner_id"),
        trust_generation=require_positive_int(pm["trust_generation"]),
        o1_policy=_parse_o1(pm["o1_policy"]),
        risk_policy_version=require_positive_int(pm.get("risk_policy_version", 1)),
        next_bundle_sequence=require_positive_int(pm.get("next_bundle_sequence", 1)),
        reconciliation_required=(bool(pm.get("reconciliation_required", False))
                                 if type(pm.get("reconciliation_required", False)) is bool else _bad_bool()),
        used_nonces=frozenset(require_opaque_id(n, label="nonce") for n in raw_nonces),
        quarantined_digests=frozenset(require_sha256_digest(d) for d in raw_quar),
        revoked_skill_ids={
            str(k): _rev_entry(v) for k, v in _as_map(pm.get("revoked_skill_ids", {}), "revoked_skill_ids").items()
        },
        revoked_skill_refs=rev_srefs,
        revoked_rights_digests={
            require_sha256_digest(k): _rev_entry(v)
            for k, v in _as_map(pm.get("revoked_rights_digests", {}), "revoked_rights_digests").items()
        },
        revoked_public_ids=rev_pids,
        repo_policies=_parse_repos(pm.get("repo_policies", {})),
        export_intents=intents,
        security_epoch=require_non_negative_int(pm.get("security_epoch", 0)),
        schema_version=POLICY_SCHEMA_VERSION,
        security_markers_unverified=(bool(pm.get("security_markers_unverified", False))
                                     if type(pm.get("security_markers_unverified", False)) is bool else _bad_bool()),
    )
    return pol, lock
