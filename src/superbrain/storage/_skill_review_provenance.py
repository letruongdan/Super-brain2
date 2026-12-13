"""SQLite provenance hydration, ACL/expiry checks, and fast checkout seam queries for SP4-2/SP4-3."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from collections.abc import Mapping
from datetime import datetime

from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    LineageRef,
    ObjectRef,
    Principal,
)
from superbrain.ports._skill_review_store import (
    ProvenanceCandidateRow,
    TaskProvenanceSnapshot,
)
from superbrain.ports.continuity import (
    ExposureEvidence,
    ModelExchangeProof,
    RecipientProfile,
    SessionRecord,
    SessionSegmentRecord,
    SessionState,
)
from superbrain.storage._sessions_sources import live_event_record
from superbrain.storage._sessions_sql import parse_iso_utc
from superbrain.storage._skill_restore import has_table
from superbrain.storage._skill_review_fence import event_read_acl_ok
from superbrain.storage._skill_review_store import _ro_conn, has_agent_submitted_skill, read_marker
from superbrain.storage.cas import HOLDERS_TABLE
from superbrain.storage.kinds import RetentionClass
from superbrain.storage.ledger import utc_timestamp
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.store import Store

__all__ = [
    "has_source_read_acl",
    "is_source_blob_expired",
    "load_task_provenance",
]


def _decode_json_dict(raw: object) -> dict[str, JsonValue]:
    try:
        text = bytes(raw).decode("utf-8") if isinstance(raw, (bytes, bytearray, memoryview)) else str(raw or "{}")
        val = json.loads(text)
    except (UnicodeDecodeError, ValueError, TypeError):
        return {}
    return dict(val) if isinstance(val, dict) else {}


def _infer_summary_kind(ev_kind: str, payload: dict[str, JsonValue], meta: dict[str, JsonValue]) -> str:
    raw_meta = meta.get("summary_kind")
    if isinstance(raw_meta, str) and raw_meta.strip():
        return raw_meta
    raw_pay = payload.get("summary_kind")
    if isinstance(raw_pay, str) and raw_pay.strip():
        return raw_pay
    if ev_kind in ("user_prompt", "user_turn"):
        return "user_correction" if payload.get("signal") == "user_correction" else "user"
    if ev_kind in ("assistant_turn", "model_response"):
        return "assistant"
    if ev_kind == "error" or isinstance(payload.get("error_signature"), str):
        return "error"
    if payload.get("exit_code") is not None or payload.get("command") is not None:
        return "command_exit"
    if ev_kind in ("tool_post", "file_changed", "file_edit", "file_write"):
        is_edit = ev_kind in ("file_changed", "file_edit", "file_write") or any(
            k in payload for k in ("file_path", "path", "file")
        )
        return "file_changed" if is_edit else "command_exit"
    return ev_kind or "other"


def _infer_channel_kind(meta: dict[str, JsonValue], exp_ev: ExposureEvidence | None) -> str:
    raw = meta.get("channel_kind")
    if isinstance(raw, str) and raw.strip():
        return raw
    if exp_ev is ExposureEvidence.SENT_TO_RECIPIENT:
        return "model_io"
    if exp_ev is ExposureEvidence.LOCAL_ONLY:
        return "local_capture"
    return "unknown"


ExposureList = list[tuple[tuple[object, ...], SessionSegmentRecord, ExposureEvidence | None, ModelExchangeProof | None]]


def _load_exposures_by_event(conn: sqlite3.Connection, event_ids: tuple[str, ...]) -> dict[str, ExposureList]:
    out: dict[str, ExposureList] = {}
    if not event_ids or not (has_table(conn, "capture_exposure") and has_table(conn, "session_segments")):
        return out
    placeholders = ",".join("?" for _ in event_ids)
    rows = conn.execute(
        f"SELECT ex.item_ref, ex.event_id, ex.item_digest, ex.exposure_evidence, "
        f"ex.completed_model_call_id, ex.recorded_at, "
        f"seg.segment_id, seg.session_ref, seg.segment_index, seg.harness_id, "
        f"seg.provider_endpoint_digest, seg.model_config_digest, seg.account_digest, seg.opened_at "
        f"FROM capture_exposure AS ex "
        f"JOIN session_segments AS seg ON seg.segment_id = ex.segment_id "
        f"WHERE ex.event_id IN ({placeholders}) "
        f"ORDER BY seg.segment_index DESC, ex.recorded_at DESC",
        event_ids,
    ).fetchall()
    for raw in rows:
        ev_id = str(raw[1])
        prof = RecipientProfile(
            harness_id=str(raw[9]),
            provider_endpoint_digest=str(raw[10]),
            model_config_digest=str(raw[11]),
            account_digest=str(raw[12]),
        )
        seg = SessionSegmentRecord(
            segment_id=str(raw[6]),
            session_ref=str(raw[7]),
            segment_index=int(str(raw[8])),
            profile=prof,
            opened_at=str(raw[13]),
        )
        try:
            exp_enum: ExposureEvidence | None = ExposureEvidence(str(raw[3]))
        except ValueError:
            exp_enum = None
        mcall = None if raw[4] is None else str(raw[4])
        mx = (
            ModelExchangeProof(
                item_digest=str(raw[2]),
                segment_id=seg.segment_id,
                completed_model_call_id=mcall or "uncompleted",
                completed=(exp_enum is ExposureEvidence.SENT_TO_RECIPIENT and mcall is not None),
                recipient_profile=prof,
            )
            if mcall is not None or exp_enum is not None
            else None
        )
        out.setdefault(ev_id, []).append((tuple(raw), seg, exp_enum, mx))
    return out


def _read_task_lineage(conn: sqlite3.Connection, task_id: str) -> tuple[frozenset[LineageRef], bool]:
    refs: list[LineageRef] = []
    if has_table(conn, "p_task_lineage_sources"):
        for r in conn.execute(
            "SELECT owner_id, repo_id, source_kind, source_id, source_revision, source_digest, source_revision_epoch "
            "FROM p_task_lineage_sources WHERE task_id = ?",
            (task_id,),
        ).fetchall():
            raw_ep = None if r[6] is None else int(str(r[6]))
            refs.append(
                LineageRef(
                    owner_id=str(r[0]),
                    repo_id=str(r[1]),
                    source=ObjectRef(
                        kind=str(r[2]),
                        id=str(r[3]),
                        revision=int(str(r[4])),
                        digest=str(r[5]),
                        revision_epoch=None if (raw_ep is None or raw_ep < 0) else raw_ep,
                    ),
                )
            )
    unk = False
    if has_table(conn, "p_task_lineage_unknown"):
        urow = conn.execute(
            "SELECT 1 FROM p_task_lineage_unknown WHERE task_id = ?", (task_id,)
        ).fetchone()
        unk = urow is not None
    return frozenset(refs), unk


def _sanitized_observed_item_content(
    b_row: ProvenanceCandidateRow,
    kind: str,
) -> tuple[str, JsonValue] | None:
    if not isinstance(b_row.content, Mapping):
        return None
    payload = b_row.content
    norm = kind.strip().lower()
    b_kind = b_row.summary_kind.strip().lower()
    if norm in ("user_message", "user_correction"):
        if b_kind not in ("user", "user_message", "user_correction"):
            return None
        if norm == "user_correction" and b_kind != "user_correction":
            return None
        raw_text = payload.get("text")
        if not isinstance(raw_text, str):
            raw_text = payload.get("prompt")
        if isinstance(raw_text, str) and raw_text.strip():
            out_kind = "user_correction" if b_kind == "user_correction" else "user"
            return out_kind, {"item_kind": out_kind, "text": raw_text.strip()}
        return None
    if norm in ("command_exit", "test_run"):
        if b_kind not in ("command_exit", "test_run"):
            return None
        cmd = payload.get("command")
        if not isinstance(cmd, str):
            tool_in = payload.get("tool_input")
            if isinstance(tool_in, Mapping):
                cmd = tool_in.get("command")
        exit_code = payload.get("exit_code")
        if isinstance(cmd, str) and cmd.strip() and type(exit_code) is int:
            return "command_exit", {
                "item_kind": "command_exit",
                "command": cmd.strip(),
                "exit_code": exit_code,
            }
        return None
    if norm in ("error", "error_signature"):
        if b_kind not in ("error", "error_signature"):
            return None
        sig = payload.get("error_signature")
        if not isinstance(sig, str):
            sig = payload.get("signature")
        if isinstance(sig, str) and sig.strip():
            return "error", {"item_kind": "error", "error_signature": sig.strip()}
        return None
    if norm == "file_changed":
        if b_kind != "file_changed":
            return None
        paths: list[str] = []
        for k in ("file_path", "path"):
            val = payload.get(k)
            if isinstance(val, str) and val.strip() and val.strip() not in paths:
                paths.append(val.strip())
        tool_in = payload.get("tool_input")
        if isinstance(tool_in, Mapping):
            for k in ("file_path", "path"):
                val = tool_in.get(k)
                if isinstance(val, str) and val.strip() and val.strip() not in paths:
                    paths.append(val.strip())
        if paths:
            return "file_changed", {"item_kind": "file_changed", "path": paths[0]}
        return None
    return None


def load_task_provenance(
    store: Store,
    policy: PolicyStore,
    *,
    task_id: str,
    session_ref: str,
    owner_id: str,
    repo_id: str,
    checkout_id: str,
    now: datetime,
) -> TaskProvenanceSnapshot:
    """Rehydrate authoritative SQLite provenance, segment proofs, and markers for ``(task_id, session_ref)``."""
    _ = policy, now
    with contextlib.closing(_ro_conn(store)) as conn:
        trow = (
            conn.execute(
                "SELECT owner_id, repo_id, checkout_id, holder_session_ref, holder_principal "
                "FROM tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
            if has_table(conn, "tasks")
            else None
        )
        t_owner = str(trow[0]) if trow is not None else owner_id
        t_repo = str(trow[1]) if trow is not None else repo_id
        t_chk = str(trow[2]) if trow is not None else checkout_id

        srow = (
            conn.execute(
                "SELECT session_ref, repo_id, checkout_id, principal_id, harness_id, state, "
                "last_event_at, active_segment_id, ended_at FROM sessions WHERE session_ref = ?",
                (session_ref,),
            ).fetchone()
            if has_table(conn, "sessions")
            else None
        )
        sess_rec: SessionRecord | None = None
        prin_id = ""
        if srow is not None:
            prin_id = str(srow[3])
            sess_rec = SessionRecord(
                session_ref=str(srow[0]),
                repo_id=str(srow[1]),
                checkout_id=str(srow[2]),
                principal_id=prin_id,
                harness_id=str(srow[4]),
                state=SessionState(str(srow[5])),
                last_event_at=str(srow[6]),
                active_segment_id=None if srow[7] is None else str(srow[7]),
                ended_at=None if srow[8] is None else str(srow[8]),
            )

        task_lineage, task_unk_lineage = _read_task_lineage(conn, task_id)
        ev_rows: list[tuple[object, ...]] = []
        if has_table(conn, "session_task_events") and has_table(conn, "capture_events"):
            ev_rows = [
                tuple(r)
                for r in conn.execute(
                    "SELECT e.producer_stream, e.sequence, e.event_id, e.harness_id, e.kind, e.recorded_at, "
                    "e.payload_digest, e.cas_holder_id, e.session_ref, e.source_metadata_json, "
                    "e.principal_id, e.repo_id, e.checkout_id, ste.session_ref, ste.payload_digest "
                    "FROM session_task_events AS ste "
                    "JOIN capture_events AS e ON e.producer_stream = ste.producer_stream "
                    "AND e.sequence = ste.sequence AND e.event_id = ste.event_id "
                    "WHERE ste.task_id = ? "
                    "ORDER BY e.sequence ASC, e.event_id ASC, e.producer_stream ASC",
                    (task_id,),
                ).fetchall()
            ]

        ev_ids = tuple(str(r[2]) for r in ev_rows)
        exp_map = _load_exposures_by_event(conn, ev_ids)

        last_ver_seq: int | None = None
        last_ver_at: str | None = None
        candidates: list[ProvenanceCandidateRow] = []
        backing_index: dict[str, ProvenanceCandidateRow] = {}

        for raw in ev_rows:
            seq = int(str(raw[1]))
            ev_id = str(raw[2])
            ev_kind = str(raw[4])
            rec_at = str(raw[5])
            p_dig = str(raw[6])
            holder_id = str(raw[7])
            ev_sref = str(raw[8]) if raw[8] is not None else str(raw[13])
            meta = _decode_json_dict(raw[9])
            ev_repo, ev_chk = str(raw[11]), str(raw[12])
            ste_dig = str(raw[14])

            ev_rec = live_event_record(
                store,
                policy,
                task_id=task_id,
                producer_stream=str(raw[0]),
                sequence=seq,
                event_id=ev_id,
                payload_digest=p_dig,
                now=now,
            )
            content_obj: JsonValue = ev_rec.payload if ev_rec is not None else {"_unavailable": ev_id}

            src_ref = ObjectRef(kind="event", id=ev_id, revision=1, digest=ste_dig)
            ex_entries = exp_map.get(ev_id, [])
            chosen_seg: SessionSegmentRecord | None = None
            chosen_exp: ExposureEvidence | None = None
            chosen_mx: ModelExchangeProof | None = None
            chosen_ex_at: str | None = None
            if ex_entries:
                ex_raw, chosen_seg, chosen_exp, chosen_mx = ex_entries[0]
                chosen_ex_at = str(ex_raw[5])
                for r_raw, r_seg, r_exp, r_mx in ex_entries:
                    if r_seg.session_ref == session_ref and r_exp is ExposureEvidence.SENT_TO_RECIPIENT:
                        ex_raw, chosen_seg, chosen_exp, chosen_mx = r_raw, r_seg, r_exp, r_mx
                        chosen_ex_at = str(ex_raw[5])
                        break

            if (
                ev_sref == session_ref
                and chosen_exp is ExposureEvidence.SENT_TO_RECIPIENT
                and chosen_mx is not None
                and chosen_mx.completed is True
            ):
                if last_ver_seq is None or seq > last_ver_seq:
                    last_ver_seq = seq
                cand_ts = (
                    chosen_ex_at
                    if (chosen_ex_at and parse_iso_utc(chosen_ex_at) >= parse_iso_utc(rec_at))
                    else rec_at
                )
                if last_ver_at is None or parse_iso_utc(cand_ts) > parse_iso_utc(last_ver_at):
                    last_ver_at = cand_ts

            item_lin = frozenset((LineageRef(owner_id=t_owner, repo_id=ev_repo, source=src_ref), *task_lineage))
            row_item = ProvenanceCandidateRow(
                item_id=ev_id,
                owner_id=t_owner,
                repo_id=ev_repo if ev_repo != t_repo else t_repo,
                checkout_id=ev_chk if ev_chk != t_chk else t_chk,
                task_id=task_id,
                session_ref=ev_sref,
                sequence=seq,
                recorded_at=rec_at,
                source_kind="filtered_turn",
                summary_kind=_infer_summary_kind(ev_kind, content_obj if isinstance(content_obj, dict) else {}, meta),
                source_ref=src_ref,
                content=content_obj,
                content_digest=p_dig,
                backing_content_digest=None,
                channel_kind=_infer_channel_kind(meta, chosen_exp),
                source_segment=chosen_seg,
                model_exchange=chosen_mx,
                lineage=item_lin,
                unknown_lineage=task_unk_lineage,
                holder_kind="event",
                holder_id=holder_id,
                declared_exposure=chosen_exp,
                internal_receipt_ids=(),
                carries_internal_ref=False,
            )
            candidates.append(row_item)
            backing_index[ev_id] = row_item

        # Derived OBSERVED_HANDOFF_ITEM projections from task_handoffs.observed_ref
        if has_table(conn, "task_handoffs"):
            hrow = conn.execute("SELECT observed_ref FROM task_handoffs WHERE task_id = ?", (task_id,)).fetchone()
            obs_ref = None if (hrow is None or hrow[0] is None) else str(hrow[0])
            if obs_ref is not None and not policy.is_quarantined(obs_ref):
                try:
                    obs_summary = json.loads(store.cas.read(obs_ref).decode("utf-8"))
                except (BrainError, UnicodeDecodeError, ValueError, TypeError):
                    obs_summary = None
                if isinstance(obs_summary, dict):
                    raw_items = obs_summary.get("items")
                    if isinstance(raw_items, list):
                        for idx, entry in enumerate(raw_items):
                            if not (isinstance(entry, list) and len(entry) >= 3):
                                continue
                            raw_kind, b_eid, b_dig = str(entry[0]), str(entry[1]), str(entry[2])
                            b_row = backing_index.get(b_eid)
                            if (
                                b_row is None
                                or b_row.content_digest != b_dig
                                or digest_bytes(canonical_json(b_row.content)) != b_dig
                            ):
                                continue
                            derived = _sanitized_observed_item_content(b_row, raw_kind)
                            if derived is None:
                                continue
                            norm_kind, obs_content = derived
                            obs_dig = digest_bytes(canonical_json(obs_content))
                            candidates.append(
                                ProvenanceCandidateRow(
                                    item_id=f"obs-{b_eid}-{idx}",
                                    owner_id=b_row.owner_id,
                                    repo_id=b_row.repo_id,
                                    checkout_id=b_row.checkout_id,
                                    task_id=task_id,
                                    session_ref=b_row.session_ref,
                                    sequence=b_row.sequence,
                                    recorded_at=b_row.recorded_at,
                                    source_kind="observed_handoff_item",
                                    summary_kind=norm_kind,
                                    source_ref=ObjectRef(kind="event", id=b_eid, revision=1, digest=b_dig),
                                    content=obs_content,
                                    content_digest=obs_dig,
                                    backing_content_digest=b_dig,
                                    channel_kind=b_row.channel_kind,
                                    source_segment=b_row.source_segment,
                                    model_exchange=b_row.model_exchange,
                                    lineage=b_row.lineage,
                                    unknown_lineage=b_row.unknown_lineage,
                                    holder_kind="event",
                                    holder_id=b_row.holder_id,
                                    declared_exposure=b_row.declared_exposure,
                                    internal_receipt_ids=(),
                                    carries_internal_ref=False,
                                )
                            )

        # Agent patches in handoff_revisions are brain-only and never eligible for skill review egress
        if has_table(conn, "handoff_revisions"):
            for rseq, _aref, rec_ts in conn.execute(
                "SELECT revision_seq, agent_ref, recorded_at FROM handoff_revisions "
                "WHERE task_id = ? AND source_kind = 'agent' AND agent_ref IS NOT NULL",
                (task_id,),
            ).fetchall():
                patch_obj: JsonValue = {"patch_revision_seq": int(str(rseq))}
                p_bytes = canonical_json(patch_obj)
                p_digest = digest_bytes(p_bytes)
                patch_ref = ObjectRef(kind="event", id=f"agent-patch-{rseq}", revision=1, digest=p_digest)
                candidates.append(
                    ProvenanceCandidateRow(
                        item_id=f"agent-patch-{rseq}",
                        owner_id=t_owner,
                        repo_id=t_repo,
                        checkout_id=t_chk,
                        task_id=task_id,
                        session_ref=session_ref,
                        sequence=1,
                        recorded_at=str(rec_ts),
                        source_kind="handoff_agent_patch",
                        summary_kind="user",
                        source_ref=patch_ref,
                        content=patch_obj,
                        content_digest=p_digest,
                        backing_content_digest=None,
                        channel_kind="local_capture",
                        source_segment=None,
                        model_exchange=None,
                        lineage=task_lineage,
                        unknown_lineage=task_unk_lineage,
                        holder_kind="event",
                        holder_id=None,
                        declared_exposure=ExposureEvidence.LOCAL_ONLY,
                        internal_receipt_ids=(),
                        carries_internal_ref=False,
                    )
                )

        agent_sub = has_agent_submitted_skill(store, task_id=task_id, owner_id=t_owner)
        marker = read_marker(store, task_id)
        succ_set = marker is not None and marker.marker_kind in (
            "succeeded_draft",
            "succeeded_patch",
            "succeeded_no_candidate",
        )
        hist_unk = marker is not None and marker.marker_kind == "history_unknown"

    return TaskProvenanceSnapshot(
        task_id=task_id,
        owner_id=t_owner,
        repo_id=t_repo,
        checkout_id=t_chk,
        session_ref=session_ref,
        principal_id=prin_id,
        session_record=sess_rec,
        candidates=tuple(candidates),
        last_verified_model_call_seq=last_ver_seq,
        last_verified_model_call_at=last_ver_at,
        agent_submitted_skill=agent_sub,
        review_success_marker_set=succ_set,
        history_unknown_marker_set=hist_unk,
        has_review_material=any(
            c.session_ref == session_ref and c.declared_exposure is ExposureEvidence.SENT_TO_RECIPIENT
            for c in candidates
        ),
    )


def is_source_blob_expired(store: Store, *, source_ref: ObjectRef, now: datetime) -> bool:
    """Return True iff CAS blob or exact source holder for ``source_ref`` is missing/expired."""
    if not store.cas.exists(source_ref.digest):
        return True
    cutoff = utc_timestamp(now)
    with contextlib.closing(_ro_conn(store)) as conn:
        if not has_table(conn, HOLDERS_TABLE):
            return False
        if source_ref.kind == "event":
            if not has_table(conn, "capture_events"):
                return True
            row = conn.execute(
                f"SELECT 1 FROM capture_events AS e JOIN {HOLDERS_TABLE} AS h "
                "ON h.digest = e.payload_digest AND h.holder_kind = 'event' AND h.holder_id = e.cas_holder_id "
                "WHERE e.event_id = ? AND e.payload_digest = ? "
                "AND (h.retention_class = ? OR h.expires_at IS NULL OR h.expires_at > ?) LIMIT 1",
                (source_ref.id, source_ref.digest, RetentionClass.DURABLE.value, cutoff),
            ).fetchone()
            return row is None
        row = conn.execute(
            f"SELECT 1 FROM {HOLDERS_TABLE} WHERE digest = ? AND holder_kind = ? AND holder_id = ? "
            "AND (retention_class = ? OR expires_at IS NULL OR expires_at > ?) LIMIT 1",
            (source_ref.digest, source_ref.kind, source_ref.id, RetentionClass.DURABLE.value, cutoff),
        ).fetchone()
        return row is None


def has_source_read_acl(
    store: Store,
    policy: PolicyStore,
    principal: Principal,
    *,
    owner_id: str,
    repo_id: str,
    checkout_id: str | None,
    source_ref: ObjectRef,
) -> bool:
    """Check fresh live principal authorization, quarantine/tombstone, and source ownership."""
    with contextlib.closing(_ro_conn(store)) as conn:
        return event_read_acl_ok(
            conn,
            policy,
            principal,
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            source_ref=source_ref,
        )
