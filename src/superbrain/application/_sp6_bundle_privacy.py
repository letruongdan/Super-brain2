"""PrivacyFilter helpers covering both public bundle files and outbound manifest metadata."""

from __future__ import annotations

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


def make_privacy_public_filter(filter_policy: FilterPolicy | None = None) -> PublicFilterFn:
    """Build a fail-closed ``PublicFilterFn`` wired to SP1 ``PrivacyFilter`` (rejects non-UTF-8)."""
    policy, privacy = filter_policy if filter_policy is not None else FilterPolicy(), PrivacyFilter()

    def apply_filter(raw_bytes: bytes, rel_path: str) -> bytes:
        if type(raw_bytes) is not bytes:
            raise PublicBundleError(RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, "non-bytes rejected")
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise PublicBundleError(
                RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, "non-utf8 resource rejected"
            ) from exc
        _check_public_path_privacy(
            privacy,
            (rel_path,),
            policy,
            "privacy filter rejected resource path",
        )
        try:
            safe = privacy.apply({"content": text}, policy)
        except BrainError as exc:
            raise PublicBundleError(
                RejectCode.PRIVACY_FILTER_REJECTED, exc.code, "privacy filter rejected resource"
            ) from exc
        if (
            safe.redacted_count > 0
            or safe.stripped_keys_count > 0
            or not isinstance(safe.value, dict)
            or safe.value.get("content") != text
        ):
            raise PublicBundleError(RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, "privacy rejected")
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


_HUMAN_WORD_RE = re.compile(r"^(?:[a-z]+|[A-Z]+|[A-Z][a-z]+|\d+|[vV]\d+)$")
_HEX_RE = re.compile(r"^[0-9a-fA-F]{6,}$")


def _strip_benign_ext(segment: str) -> str:
    base, dot, ext = segment.rpartition(".")
    if dot and base and 1 <= len(ext) <= 5 and ext.isascii() and ext.islower() and ext.isalpha():
        return base
    return segment


def _is_opaque_token_segment(segment: str) -> bool:
    stem = _strip_benign_ext(segment)
    if not stem:
        return False
    if any(ch in "+=:@" for ch in stem) or _HEX_RE.fullmatch(stem) is not None:
        return True
    if len(stem) >= 6 and stem.isupper():
        return True
    parts = re.split(r"[-_.]", stem)
    return any(p and _HUMAN_WORD_RE.fullmatch(p) is None for p in parts)


def _extract_opaque_runs(path: str) -> list[str]:
    runs: list[str] = []
    cur: list[str] = []
    for seg in path.split("/"):
        if _is_opaque_token_segment(seg):
            cur.append(_strip_benign_ext(seg))
        else:
            if len(cur) >= 2:
                runs.extend(("/".join(cur), "".join(cur)))
            cur = []
    if len(cur) >= 2:
        runs.extend(("/".join(cur), "".join(cur)))
    return runs


def _check_public_path_privacy(
    privacy: PrivacyFilter,
    paths: tuple[str, ...] | list[str],
    policy: FilterPolicy,
    err_msg: str,
) -> None:
    if not paths:
        return
    path_policy = replace(policy, entropy_min_length=4096, entropy_min_bits=8.0)
    _apply_strict(privacy, {"paths": _jstrs(paths)}, path_policy, err_msg)
    segments = [seg for path in paths for seg in path.split("/")]
    _apply_strict(privacy, {"path_parts": _jstrs(segments)}, policy, err_msg)
    opaque_runs = [run for path in paths for run in _extract_opaque_runs(path)]
    if opaque_runs:
        _apply_strict(privacy, {"opaque_runs": _jstrs(opaque_runs)}, policy, err_msg)


def assert_archive_privacy_clean(archive: PublicBundleArchive, filter_policy: FilterPolicy | None = None) -> None:
    """Enforce ``PrivacyFilter`` over all manifest metadata fields and every staged archive file."""
    policy, privacy = filter_policy if filter_policy is not None else FilterPolicy(), PrivacyFilter()
    path_policy = replace(policy, entropy_min_length=4096, entropy_min_bits=8.0)
    manifest = archive.manifest
    if manifest.manifest_version != PUBLIC_MANIFEST_VERSION or archive.archive_version != PUBLIC_ARCHIVE_VERSION:
        raise PublicBundleError(
            RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, "unexpected bundle format version"
        )
    # Free-text fields + "/" path segments get full policy (entropy + patterns + blocked paths); unsplit paths also run
    # all pattern/blocked-path/credential rules without false-positive entropy redaction across benign "/" path joins.
    manifest_payload: dict[str, JsonValue] = {
        "bundle_sequence": manifest.bundle_sequence,
        "target_destination_parts": _jstrs(manifest.target_destination.split("/")),
        "bundle_license": manifest.bundle_license,
        "skills": [
            {
                "public_id": _public_id_struct(s.public_id),
                "summary": s.summary,
                "license_spdx": s.license_spdx,
                "resources": [
                    {
                        "bundle_path_parts": _jstrs(r.bundle_path.split("/")),
                        "digest": r.sha256,
                        "size_bytes": r.size_bytes,
                        "license_spdx": r.license_spdx,
                        "attribution": r.attribution,
                    }
                    for r in s.resources
                ],
            }
            for s in manifest.skills
        ],
        "revocations": [
            {"public_id": _public_id_struct(r.public_id), "reason_code": r.reason_code.value}
            for r in manifest.revocations
        ],
    }
    _apply_strict(privacy, manifest_payload, policy, "privacy filter rejected manifest metadata")
    all_paths = [
        manifest.target_destination,
        *(r.bundle_path for s in manifest.skills for r in s.resources),
        *(f.bundle_path for f in archive.files),
    ]
    _check_public_path_privacy(
        privacy,
        all_paths,
        policy,
        "privacy filter rejected manifest paths",
    )
    path_payload: dict[str, JsonValue] = {
        "published_at": manifest.published_at,
        "revoked_at": _jstrs(r.revoked_at for r in manifest.revocations),
    }
    _apply_strict(privacy, path_payload, path_policy, "privacy filter rejected manifest paths")
    for f in archive.files:
        try:
            text = f.content_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise PublicBundleError(
                RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, "non-utf8 public bundle file"
            ) from exc
        file_payload: dict[str, JsonValue] = {"bundle_path_parts": _jstrs(f.bundle_path.split("/")), "content": text}
        _apply_strict(privacy, file_payload, policy, "privacy filter rejected bundle file")
