"""Task 4a request HMAC, stable lookup key_hash, tool idempotency classification, and 30-day TTL helpers."""

from __future__ import annotations

import hashlib
import hmac
import itertools
import math
from collections.abc import Callable, Mapping
from datetime import datetime

from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import (
    IDEMPOTENCY_KEY_RE,
    IDEMPOTENCY_TTL,
    ArtifactSendAttempt,
    Call,
    ResourceDigest,
    canonicalize_resource_digests,
    parse_canonical_utc,
    require_aware_utc,
    require_opaque_id,
    require_sha256_digest,
)
from superbrain.core.wire import canonical_request_payload

_ALWAYS_IDEMPOTENT_TOOLS: frozenset[str] = frozenset(
    {
        "get_artifact",
        "submit_episode",
        "record_outcome",
        "request_improvement",
    }
)
_READONLY_TOOLS: frozenset[str] = frozenset({"search_knowledge", "get_job"})


def compute_idempotency_key_hash(principal_id: str, tool: str, idempotency_key: str) -> str:
    """Compute stable unkeyed lookup digest ``sha256(b"idem-lookup-v1\\0" + canonical_json(...))``."""
    require_opaque_id(principal_id, label="principal_id")
    if not isinstance(tool, str) or not tool:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if not isinstance(idempotency_key, str) or IDEMPOTENCY_KEY_RE.fullmatch(idempotency_key) is None:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    payload = canonical_json(
        {
            "idempotency_key": idempotency_key,
            "principal_id": principal_id,
            "tool": tool,
        }
    )
    return digest_bytes(b"idem-lookup-v1\0" + payload)


def compute_canonical_payload_hmac(key_bytes: bytes, canonical_payload: bytes) -> str:
    """Compute ``HMAC-SHA256(key_bytes, b"request-v1\\0" + canonical_payload)`` over immutable bytes (C3:92)."""
    if type(key_bytes) is not bytes or len(key_bytes) != 32:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if type(canonical_payload) is not bytes or not canonical_payload:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    mac = hmac.new(key_bytes, b"request-v1\0", hashlib.sha256)
    mac.update(canonical_payload)
    return f"sha256:{mac.hexdigest()}"


def compute_request_hmac(key_bytes: bytes, call: Call, canonical_payload: bytes | None = None) -> str:
    """Compute ``HMAC-SHA256(key_bytes, b"request-v1\\0" + canonical_request_payload(call))``.

    ``canonical_payload`` is that same encoding when the caller already holds it verified (the owner path checks
    it against the reconstructed call); it is never re-derived then, so the 1 MiB body is not serialized again.
    """
    if not isinstance(call, Call):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    payload = canonical_payload if canonical_payload is not None else canonical_request_payload(call)
    return compute_canonical_payload_hmac(key_bytes, payload)


def _split_read_acks_envelope(
    tool: str,
    scope_dict: Mapping[str, object] | None,
    base_args: Mapping[str, object],
) -> tuple[bytes, bytes]:
    """Return exact canonical JSON ``(prefix, suffix)`` immediately enclosing ``read_acks`` elements."""
    p0 = canonical_json({"tool": tool, "selected_scope": scope_dict, "arguments": {**base_args, "read_acks": []}})
    p1 = canonical_json({"tool": tool, "selected_scope": scope_dict, "arguments": {**base_args, "read_acks": [1]}})
    split_pos = next(i for i, (a, b) in enumerate(zip(p0, p1, strict=False)) if a != b)
    return p0[:split_pos], p0[split_pos:]


def _base_mode_for_item(
    base_mode: str,
    idx: int,
    forms: Mapping[str, tuple[bool, object]],
    exp_set: frozenset[int],
) -> str:
    if base_mode == "exp_verbatim":
        return "add_kind" if idx in exp_set and "add_kind" in forms else "orig"
    return base_mode if base_mode in forms else "orig"


def _match_k1_read_ack_outlier(
    key_bytes: bytes,
    tool: str,
    scope_dict: Mapping[str, object] | None,
    base_args: Mapping[str, object],
    item_roles: list[tuple[str, dict[str, tuple[bool, object]]]],
    expected_bytes: bytes,
    *,
    exp_set: frozenset[int] = frozenset(),
) -> tuple[int, ...] | None:
    """Match a single-item encoding outlier (``k=1``) over uniform or explicit base forms via ``hmac.copy()``."""
    prefix, suffix = _split_read_acks_envelope(tool, scope_dict, base_args)
    item_json = [
        {mode: canonical_json(val) for mode, (_conv, val) in forms.items()}
        for _role, forms in item_roles
    ]
    n_items = len(item_roles)
    role_names = {role for role, _forms in item_roles}
    base_modes: list[str] = []
    if exp_set:
        base_modes.append("exp_verbatim")
    base_modes.extend(("orig", "add_kind", "strip_legacy"))
    if "has_kind" in role_names:
        base_modes.append("strip_kind")
    for base_mode in base_modes:
        if base_mode not in {"orig", "exp_verbatim"} and not any(base_mode in forms for _r, forms in item_roles):
            continue
        base_choices = [
            item_roles[i][1][_base_mode_for_item(base_mode, i, item_roles[i][1], exp_set)]
            for i in range(n_items)
        ]
        base_bytes = [
            item_json[i][_base_mode_for_item(base_mode, i, item_roles[i][1], exp_set)]
            for i in range(n_items)
        ]
        tail_mv = memoryview(b",".join(base_bytes) + suffix)
        mac_prefix = hmac.new(key_bytes, b"request-v1\0", hashlib.sha256)
        mac_prefix.update(prefix)
        pos = 0
        for i in range(n_items):
            if i > 0:
                mac_prefix.update(b",")
                pos += 1
            _role, forms = item_roles[i]
            eff_base = _base_mode_for_item(base_mode, i, forms, exp_set)
            for alt_mode, (alt_conv, _alt_val) in forms.items():
                if alt_mode == eff_base:
                    continue
                cand_mac = mac_prefix.copy()
                cand_mac.update(item_json[i][alt_mode])
                cand_mac.update(tail_mv[pos + len(base_bytes[i]) :])
                if hmac.compare_digest(f"sha256:{cand_mac.hexdigest()}".encode("ascii"), expected_bytes):
                    conv = tuple(j for j in range(n_items) if (alt_conv if j == i else base_choices[j][0]))
                    if conv:
                        return conv
            mac_prefix.update(base_bytes[i])
            pos += len(base_bytes[i])
    return None


def _verify_legacy_read_ack_hmac(
    key_bytes: bytes,
    call: Call,
    expected_digest: str,
    *,
    principal_id: str | None,
    resolve_send_attempt: Callable[[str], ArtifactSendAttempt | None] | None,
) -> bool:
    if call.tool not in {"submit_episode", "record_outcome"}:
        return False
    raw_acks = call.arguments.get("read_acks")
    ack_candidates: list[tuple[tuple[int, ...], object | None]] = [
        ((), raw_acks if "read_acks" in call.arguments else None)
    ]
    item_roles: list[tuple[str, dict[str, tuple[bool, object]]]] = []
    combo_product = 1
    exp_set: frozenset[int] = frozenset()
    if isinstance(raw_acks, list) and raw_acks and principal_id is not None and resolve_send_attempt is not None:
        per_item_opts: list[list[tuple[bool, object]]] = []
        for item in raw_acks:
            if not isinstance(item, Mapping):
                fixed: list[tuple[bool, object]] = [(False, item)]
                item_roles.append(("fixed", {"orig": fixed[0]}))
                per_item_opts.append(fixed)
                continue
            orig = {str(k): v for k, v in item.items()}
            kind_val = item.get("artifact_kind")
            is_non_handoff = "artifact_digest" in item or ("artifact_kind" in item and kind_val != "handoff")
            if is_non_handoff:
                fixed_nh: list[tuple[bool, object]] = [(False, orig)]
                item_roles.append(("fixed", {"orig": fixed_nh[0]}))
                per_item_opts.append(fixed_nh)
                continue
            if kind_val == "handoff":
                forms: dict[str, tuple[bool, object]] = {
                    "orig": (False, orig),
                    "strip_kind": (True, {str(k): v for k, v in item.items() if k != "artifact_kind"}),
                }
                if "artifact_id" in item and "revision_epoch" in item:
                    forms["strip_legacy"] = (
                        True,
                        {
                            str(k): v
                            for k, v in item.items()
                            if k not in {"artifact_id", "revision_epoch", "artifact_kind"}
                        },
                    )
                item_roles.append(("has_kind", forms))
                per_item_opts.append(list(forms.values()))
            elif "artifact_id" in item and "revision_epoch" in item:
                forms = {
                    "orig": (False, orig),
                    "add_kind": (True, {**orig, "artifact_kind": "handoff"}),
                    "strip_legacy": (
                        True,
                        {
                            str(k): v
                            for k, v in item.items()
                            if k not in {"artifact_id", "revision_epoch", "artifact_kind"}
                        },
                    ),
                }
                item_roles.append(("no_kind", forms))
                per_item_opts.append(list(forms.values()))
            else:
                fixed_other: list[tuple[bool, object]] = [(False, orig)]
                item_roles.append(("fixed", {"orig": fixed_other[0]}))
                per_item_opts.append(fixed_other)

        combo_product = math.prod(len(opts) for opts in per_item_opts)
        if combo_product > 1:
            seen_ack_payloads: set[bytes] = set()

            def _add_ack_cand(choice: tuple[tuple[bool, object], ...]) -> None:
                conv_idx = tuple(i for i, (converted, _val) in enumerate(choice) if converted)
                if not conv_idx:
                    return
                cand_list = [val for _converted, val in choice]
                key = canonical_json(cand_list)
                if key not in seen_ack_payloads:
                    seen_ack_payloads.add(key)
                    ack_candidates.append((conv_idx, cand_list))

            # All O(N) whole-batch and cross-era 2-class group transforms (scales to 1,024 ACKs)
            group_specs: tuple[tuple[str, str], ...] = (
                ("strip_kind", "orig"),
                ("orig", "add_kind"),
                ("strip_legacy", "strip_legacy"),
                ("strip_legacy", "orig"),
                ("orig", "strip_legacy"),
                ("strip_kind", "strip_legacy"),
                ("strip_legacy", "add_kind"),
                ("strip_kind", "add_kind"),
            )
            for has_mode, no_mode in group_specs:
                group_choice: list[tuple[bool, object]] = []
                for role, forms in item_roles:
                    if role == "has_kind":
                        group_choice.append(forms.get(has_mode, forms["orig"]))
                    elif role == "no_kind":
                        group_choice.append(forms.get(no_mode, forms["orig"]))
                    else:
                        group_choice.append(forms["orig"])
                _add_ack_cand(tuple(group_choice))

            # Exact per-item combinations whenever search space <= 1,024
            if combo_product <= 1024:
                for combo in itertools.product(*per_item_opts):
                    _add_ack_cand(combo)

            # Verbatim historical form + cross-era form preserving explicit_handoff_ack_indices in O(N)
            if call.explicit_handoff_ack_indices:
                exp_set = frozenset(
                    i
                    for i in call.explicit_handoff_ack_indices
                    if 0 <= i < len(item_roles) and item_roles[i][0] == "no_kind" and "add_kind" in item_roles[i][1]
                )
                if exp_set:
                    _add_ack_cand(
                        tuple(
                            forms["add_kind"] if i in exp_set else forms["orig"]
                            for i, (_r, forms) in enumerate(item_roles)
                        )
                    )
                    _add_ack_cand(
                        tuple(
                            forms["add_kind"] if i in exp_set else forms.get("strip_legacy", forms["orig"])
                            for i, (_r, forms) in enumerate(item_roles)
                        )
                    )

    has_applied = call.tool == "record_outcome" and "applied_refs" in call.arguments
    raw_applied = call.arguments.get("applied_refs")
    applied_variants: list[tuple[bool, object | None]] = [(False, raw_applied if has_applied else None)]
    if has_applied and isinstance(raw_applied, list):
        stripped_applied: list[object] = []
        changed_applied = False
        for item in raw_applied:
            if isinstance(item, dict) and item.get("kind") == "skill" and item.get("revision_epoch") == 0:
                stripped_applied.append({k: v for k, v in item.items() if k != "revision_epoch"})
                changed_applied = True
            else:
                stripped_applied.append(item)
        if changed_applied:
            applied_variants.append((True, stripped_applied))

    scope_dict = call.selected_scope.to_dict() if call.selected_scope is not None else None
    matched = False
    converted_indices: tuple[int, ...] = ()
    expected_bytes = expected_digest.encode("ascii")
    for conv_idx, ack_val in ack_candidates:
        for app_stripped, app_val in applied_variants:
            if not conv_idx and not app_stripped:
                continue
            cand_args: dict[str, object] = dict(call.arguments)
            if conv_idx:
                cand_args["read_acks"] = ack_val
            if app_stripped:
                cand_args["applied_refs"] = app_val
            cand_payload = canonical_json({"tool": call.tool, "selected_scope": scope_dict, "arguments": cand_args})
            cand_digest = compute_canonical_payload_hmac(key_bytes, cand_payload)
            if hmac.compare_digest(cand_digest.encode("ascii"), expected_bytes):
                matched = True
                converted_indices = conv_idx
                break
        if matched:
            break
    if not matched and combo_product > 1024 and isinstance(raw_acks, list) and len(raw_acks) <= 1024 and item_roles:
        for app_stripped, app_val in applied_variants:
            cand_base: dict[str, object] = dict(call.arguments)
            if app_stripped:
                cand_base["applied_refs"] = app_val
            k1_conv = _match_k1_read_ack_outlier(
                key_bytes, call.tool, scope_dict, cand_base, item_roles, expected_bytes, exp_set=exp_set
            )
            if k1_conv is not None:
                matched = True
                converted_indices = k1_conv
                break
    if not matched:
        return False
    if not converted_indices:
        return True
    assert isinstance(raw_acks, list) and principal_id is not None and resolve_send_attempt is not None
    parsed_acks: list[tuple[str, str, str, int, int, tuple[ResourceDigest, ...]]] = []
    for idx in converted_indices:
        raw_ack = raw_acks[idx]
        if not isinstance(raw_ack, Mapping):
            return False
        receipt_id = raw_ack.get("served_receipt_id")
        task_id = raw_ack.get("task_id")
        artifact_id = raw_ack.get("artifact_id")
        rev_epoch = raw_ack.get("revision_epoch")
        rev = raw_ack.get("revision")
        raw_digests = raw_ack.get("resource_digests")
        if (
            not isinstance(receipt_id, str)
            or not isinstance(task_id, str)
            or not isinstance(artifact_id, str)
            or isinstance(rev_epoch, bool)
            or not isinstance(rev_epoch, int)
            or rev_epoch < 0
            or isinstance(rev, bool)
            or not isinstance(rev, int)
            or rev < 1
            or not isinstance(raw_digests, list)
            or not raw_digests
        ):
            return False
        try:
            require_opaque_id(receipt_id, label="served_receipt_id")
            require_opaque_id(task_id, label="task_id")
            require_opaque_id(artifact_id, label="artifact_id")
            typed_digests: list[ResourceDigest] = []
            for entry in raw_digests:
                if not isinstance(entry, Mapping):
                    return False
                typed_digests.append(ResourceDigest.from_dict(entry))
            ordered_digests, _ = canonicalize_resource_digests(tuple(typed_digests))
        except BrainError as err:
            if err.code is ErrorCode.INVALID_INPUT:
                return False
            raise
        parsed_acks.append((receipt_id, task_id, artifact_id, rev_epoch, rev, ordered_digests))
    for receipt_id, task_id, artifact_id, rev_epoch, rev, ordered_digests in parsed_acks:
        # Store/policy lookup errors must propagate untouched instead of masquerading as payload conflicts.
        attempt = resolve_send_attempt(receipt_id)
        if attempt is None or attempt.artifact_kind != "handoff" or (
            attempt.principal_id,
            attempt.task_id,
            attempt.artifact_id,
            attempt.revision_epoch,
            attempt.revision,
            attempt.resource_digests,
        ) != (
            principal_id,
            task_id,
            artifact_id,
            rev_epoch,
            rev,
            ordered_digests,
        ):
            return False
    return True


def verify_request_hmac(
    key_bytes: bytes,
    call: Call,
    expected_digest: str,
    canonical_payload: bytes | None = None,
    *,
    principal_id: str | None = None,
    resolve_send_attempt: Callable[[str], ArtifactSendAttempt | None] | None = None,
) -> bool:
    """Constant-time verification of ``call`` against stored ``expected_digest`` under ``key_bytes``."""
    require_sha256_digest(expected_digest)
    actual = compute_request_hmac(key_bytes, call, canonical_payload)
    if hmac.compare_digest(actual.encode("ascii"), expected_digest.encode("ascii")):
        return True
    # Preserve replay compatibility with pre-SP2-1 prepare_task(work) idempotency rows lacking defaulted "mode".
    if call.tool == "prepare_task" and call.arguments.get("mode") == "work":
        legacy_payload = canonical_json(
            {
                "tool": call.tool,
                "selected_scope": call.selected_scope.to_dict() if call.selected_scope is not None else None,
                "arguments": {k: v for k, v in call.arguments.items() if k != "mode"},
            }
        )
        legacy_actual = compute_canonical_payload_hmac(key_bytes, legacy_payload)
        return hmac.compare_digest(legacy_actual.encode("ascii"), expected_digest.encode("ascii"))
    return _verify_legacy_read_ack_hmac(
        key_bytes,
        call,
        expected_digest,
        principal_id=principal_id,
        resolve_send_attempt=resolve_send_attempt,
    )


def is_idempotency_expired(committed_at: str | datetime, now: datetime) -> bool:
    """Fixed C4 oracle: ``now < committed_at + 30d`` is live; ``now >= committed_at + 30d`` is expired."""
    committed_utc = (
        parse_canonical_utc(committed_at) if isinstance(committed_at, str) else require_aware_utc(committed_at)[0]
    )
    now_utc, _ = require_aware_utc(now)
    return now_utc >= committed_utc + IDEMPOTENCY_TTL


def tool_uses_idempotency(call: Call) -> bool:
    """Return True iff ``call`` belongs to a mutation/conditional-mutation branch requiring idempotency (C1)."""
    if not isinstance(call, Call):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if call.tool in _ALWAYS_IDEMPOTENT_TOOLS:
        return True
    if call.tool in _READONLY_TOOLS:
        return False
    if call.tool == "prepare_task":
        mode = call.arguments.get("mode", "work")
        if mode == "work":
            return True
        if mode == "discover":
            return False
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if call.tool == "get_health":
        deep = call.arguments.get("deep", False)
        if type(deep) is not bool:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        return deep
    raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
