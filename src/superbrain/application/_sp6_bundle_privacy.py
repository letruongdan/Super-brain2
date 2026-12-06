"""PrivacyFilter helpers covering both public bundle files and outbound manifest metadata."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import replace

from superbrain.application.privacy import PrivacyFilter
from superbrain.core._kernel_workspace import FilterPolicy
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.improvement.public_bundle import (
    PUBLIC_ARCHIVE_VERSION,
    PUBLIC_MANIFEST_VERSION,
    PublicBundleArchive,
    PublicBundleError,
    PublicFilterFn,
    PublicSkillId,
    RejectCode,
)

_METADATA_CHUNK_SIZE = 128
_HEX_CLEAN_RE = re.compile(r"^[0-9a-fA-F]+$")
_SUBTOKEN_SPLIT_RE = re.compile(r"[-_.]+")
_PLAIN_SLUG_SUBTOKEN_RE = re.compile(r"^(?:[a-z]{3,}|\d+|[a-z]{1,12}\d{1,4}|[a-z]\d{1,2}[a-z])$")


def make_privacy_public_filter(filter_policy: FilterPolicy | None = None) -> PublicFilterFn:
    """Build a fail-closed ``PublicFilterFn`` wired to SP1 ``PrivacyFilter`` (rejects non-UTF-8)."""
    policy, privacy = filter_policy if filter_policy is not None else FilterPolicy(), PrivacyFilter()
    path_policy = replace(policy, entropy_min_length=4096, entropy_min_bits=8.0)

    def apply_filter(raw_bytes: bytes, rel_path: str) -> bytes:
        if type(raw_bytes) is not bytes:
            raise PublicBundleError(RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, "non-bytes rejected")
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise PublicBundleError(
                RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, "non-utf8 public resource rejected"
            ) from exc
        _check_public_path_privacy(
            privacy,
            rel_path,
            policy,
            path_policy,
            "privacy filter rejected resource path",
        )
        _apply_strict(privacy, {"content": text}, policy, "privacy filter rejected resource")
        return raw_bytes

    return apply_filter


def _jstrs(vals: Iterable[str]) -> list[JsonValue]:
    return [v for v in vals]


def _public_id_struct(pid: PublicSkillId) -> dict[str, JsonValue]:
    return {"public_name": pid.public_name, "bundle_digest": pid.bundle_digest}


def _apply_strict(privacy: PrivacyFilter, payload: dict[str, JsonValue], policy: FilterPolicy, err_msg: str) -> None:
    try:
        safe = privacy.apply(payload, policy)
    except BrainError as exc:
        raise PublicBundleError(RejectCode.PRIVACY_FILTER_REJECTED, exc.code, err_msg) from exc
    if safe.redacted_count > 0 or safe.stripped_keys_count > 0 or safe.value != payload:
        raise PublicBundleError(RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, err_msg)


def _strip_benign_ext(segment: str) -> str:
    base, dot, ext = segment.rpartition(".")
    if dot and base and 1 <= len(ext) <= 5 and ext.isascii() and ext.islower() and ext.isalpha():
        return base
    return segment


def _max_window_entropy(text: str, window: int) -> float:
    """Compute exact sliding-window Shannon entropy over ``text`` in ``O(len(text))`` time."""
    if window <= 0 or len(text) < window:
        return 0.0
    counts: dict[str, int] = {}
    for ch in text[:window]:
        counts[ch] = counts.get(ch, 0) + 1
    inv_win = 1.0 / window
    best = -sum((c * inv_win) * math.log2(c * inv_win) for c in counts.values())
    for idx in range(window, len(text)):
        out_ch = text[idx - window]
        if counts[out_ch] == 1:
            del counts[out_ch]
        else:
            counts[out_ch] -= 1
        in_ch = text[idx]
        counts[in_ch] = counts.get(in_ch, 0) + 1
        cur = -sum((c * inv_win) * math.log2(c * inv_win) for c in counts.values())
        if cur > best:
            best = cur
    return best


def _check_public_path_privacy(
    privacy: PrivacyFilter,
    path: str,
    policy: FilterPolicy,
    path_policy: FilterPolicy,
    err_msg: str,
) -> None:
    """Validate one path across full SP1 structural rules, segment entropy, and split-secret projections."""
    segs = path.split("/") if path else []
    stems = [*segs[:-1], _strip_benign_ext(segs[-1])] if segs else []

    # Layer 1: SP1 non-entropy structural rules on raw path + every slash-collapsed suffix.
    non_ent = [path]
    for i in range(len(segs)):
        if len(segs) - i >= 2:
            non_ent.append("".join(segs[i:]))
            non_ent.append("".join(stems[i:]))
    _apply_strict(privacy, {"paths": _jstrs(non_ent)}, path_policy, err_msg)

    # Layer 2: SP1 full policy (including entropy) on every individual segment and final filename stem.
    seg_checks = [*segs, stems[-1]] if stems and stems[-1] != segs[-1] else segs
    if seg_checks:
        _apply_strict(privacy, {"path_parts": _jstrs(seg_checks)}, policy, err_msg)

    # Layer 3: Cross-segment split-secret projections (skipping literal 'skills' archive root only).
    payload = stems[1:] if len(stems) >= 2 and stems[0] == "skills" else stems
    streams: list[str] = []

    if any(any(ch.isupper() or ch in "+=:@" for ch in seg) for seg in payload):
        s_case = "".join(seg for seg in payload if not (len(seg) >= 3 and seg.islower() and seg.isalpha()))
        if len(s_case) > max((len(seg) for seg in payload), default=0):
            streams.append(s_case)

    hex_parts: list[str] = []
    for seg in payload:
        cleaned = seg.replace("-", "").replace("_", "")
        if cleaned and _HEX_CLEAN_RE.fullmatch(cleaned):
            hex_parts.append(cleaned)
    hex_stream = "".join(hex_parts) if len(hex_parts) >= 2 else ""
    if hex_stream:
        streams.append(hex_stream)

    short_parts = [seg for seg in payload if 0 < len(seg) <= 5]
    if len(short_parts) >= 2:
        streams.append("".join(short_parts))

    non_slug = [
        part
        for seg in payload
        for part in _SUBTOKEN_SPLIT_RE.split(seg)
        if part and _PLAIN_SLUG_SUBTOKEN_RE.fullmatch(part) is None
    ]
    if len(non_slug) >= 2:
        streams.append("".join(non_slug))

    if streams:
        _apply_strict(privacy, {"path_streams": _jstrs(streams)}, policy, err_msg)

    if (
        len(hex_stream) >= policy.entropy_min_length
        and any(ch.isdigit() for ch in hex_stream)
        and any(ch.isalpha() for ch in hex_stream)
        and len(set(hex_stream.lower())) >= 10
    ):
        raise PublicBundleError(RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, err_msg)

    alnum = "".join(ch for seg in payload for ch in seg if ch.isalnum())
    if len(payload) >= 2 and _max_window_entropy(alnum, policy.entropy_min_length) >= policy.entropy_min_bits + 0.35:
        raise PublicBundleError(RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, err_msg)


def assert_archive_privacy_clean(archive: PublicBundleArchive, filter_policy: FilterPolicy | None = None) -> None:
    """Enforce ``PrivacyFilter`` over all manifest metadata fields and every staged archive file."""
    policy, privacy = filter_policy if filter_policy is not None else FilterPolicy(), PrivacyFilter()
    path_policy = replace(policy, entropy_min_length=4096, entropy_min_bits=8.0)
    manifest = archive.manifest
    if manifest.manifest_version != PUBLIC_MANIFEST_VERSION or archive.archive_version != PUBLIC_ARCHIVE_VERSION:
        raise PublicBundleError(
            RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, "unexpected bundle format version"
        )
    _apply_strict(
        privacy,
        {"bundle_sequence": manifest.bundle_sequence, "bundle_license": manifest.bundle_license},
        policy,
        "privacy filter rejected manifest metadata",
    )
    _apply_strict(
        privacy,
        {"published_at": manifest.published_at},
        path_policy,
        "privacy filter rejected manifest paths",
    )
    _check_public_path_privacy(
        privacy,
        manifest.target_destination,
        policy,
        path_policy,
        "privacy filter rejected manifest paths",
    )
    for skill in manifest.skills:
        _apply_strict(
            privacy,
            {
                "public_id": _public_id_struct(skill.public_id),
                "summary": skill.summary,
                "license_spdx": skill.license_spdx,
            },
            policy,
            "privacy filter rejected manifest metadata",
        )
        for i in range(0, len(skill.resources), _METADATA_CHUNK_SIZE):
            chunk = skill.resources[i : i + _METADATA_CHUNK_SIZE]
            _apply_strict(
                privacy,
                {
                    "resources": [
                        {
                            "digest": r.sha256,
                            "size_bytes": r.size_bytes,
                            "license_spdx": r.license_spdx,
                            "attribution": r.attribution,
                        }
                        for r in chunk
                    ]
                },
                policy,
                "privacy filter rejected manifest metadata",
            )
    for i in range(0, len(manifest.revocations), _METADATA_CHUNK_SIZE):
        rev_chunk = manifest.revocations[i : i + _METADATA_CHUNK_SIZE]
        _apply_strict(
            privacy,
            {
                "revocations": [
                    {"public_id": _public_id_struct(r.public_id), "reason_code": r.reason_code.value}
                    for r in rev_chunk
                ]
            },
            policy,
            "privacy filter rejected manifest metadata",
        )
        _apply_strict(
            privacy,
            {"revoked_at": _jstrs(r.revoked_at for r in rev_chunk)},
            path_policy,
            "privacy filter rejected manifest paths",
        )

    seen_paths: set[str] = set()
    ordered_paths: list[str] = []
    raw_paths = (
        *(r.bundle_path for s in manifest.skills for r in s.resources),
        *(f.bundle_path for f in archive.files),
    )
    for raw_path in raw_paths:
        if raw_path not in seen_paths:
            seen_paths.add(raw_path)
            ordered_paths.append(raw_path)
    for bp in ordered_paths:
        _check_public_path_privacy(privacy, bp, policy, path_policy, "privacy filter rejected manifest paths")
        if bp.startswith("skills/"):
            parts = bp.split("/", 2)
            if len(parts) == 3 and parts[2] not in seen_paths:
                seen_paths.add(parts[2])
                _check_public_path_privacy(
                    privacy, parts[2], policy, path_policy, "privacy filter rejected manifest paths"
                )

    for f in archive.files:
        try:
            text = f.content_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise PublicBundleError(
                RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, "non-utf8 public bundle file"
            ) from exc
        _apply_strict(privacy, {"content": text}, policy, "privacy filter rejected bundle file")
