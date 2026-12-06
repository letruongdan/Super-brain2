"""SP1 PrivacyFilter helpers covering outbound public bundle files, paths, and manifest records.

Path privacy enforces SP1 D6 strictly per-input without ad-hoc split-token heuristics:
- Non-entropy SP1 rules (fixed secret prefixes, credentials, URL userinfo, ``<private>``,
  and blocked paths) are checked on each path as written and on all ``/``-collapsed suffixes.
- Full SP1 policy (including Shannon entropy thresholds) is evaluated on each individual ``/``
  segment and final extension-stripped filename stem.

Known D6 boundary: manually fragmenting a prefixless secret across ``/`` into sub-threshold
chunks (or diluting it with low-entropy decoy segments) falls outside automated D6 detection and is
mitigated by owner-signed ``HIGH``-risk ``skill_publish`` manifest review.
"""

from __future__ import annotations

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
    RejectCode,
)

_MAX_BATCH_ITEMS = 128
_MAX_BATCH_BYTES = 256 * 1024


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
        _apply_strict(privacy, text, policy, "privacy filter rejected resource")
        return raw_bytes

    return apply_filter


def _apply_strict(privacy: PrivacyFilter, payload: JsonValue, policy: FilterPolicy, err_msg: str) -> None:
    try:
        safe = privacy.apply(payload, policy)
    except BrainError as exc:
        raise PublicBundleError(RejectCode.PRIVACY_FILTER_REJECTED, exc.code, err_msg) from exc
    if safe.redacted_count > 0 or safe.stripped_keys_count > 0 or safe.value != payload:
        raise PublicBundleError(RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, err_msg)


def _apply_strict_str_batches(
    privacy: PrivacyFilter, items: Iterable[str], policy: FilterPolicy, err_msg: str
) -> None:
    batch: list[JsonValue] = []
    cur_bytes = 0
    for item in items:
        item_bytes = len(item.encode("utf-8")) + 4
        if batch and (len(batch) >= _MAX_BATCH_ITEMS or cur_bytes + item_bytes > _MAX_BATCH_BYTES):
            _apply_strict(privacy, batch, policy, err_msg)
            batch = []
            cur_bytes = 0
        batch.append(item)
        cur_bytes += item_bytes
    if batch:
        _apply_strict(privacy, batch, policy, err_msg)


def _strip_benign_ext(segment: str) -> str:
    base, dot, ext = segment.rpartition(".")
    if dot and base and 1 <= len(ext) <= 5 and ext.isascii() and ext.islower() and ext.isalpha():
        return base
    return segment


def _check_public_path_privacy(
    privacy: PrivacyFilter,
    path: str,
    policy: FilterPolicy,
    path_policy: FilterPolicy,
    err_msg: str,
) -> None:
    """Validate one public path using shared SP1 non-entropy suffix rules + per-segment full policy."""
    segs = path.split("/") if path else []
    stems = [*segs[:-1], _strip_benign_ext(segs[-1])] if segs else []

    non_ent = [path]
    for idx in range(len(segs)):
        if len(segs) - idx >= 2:
            non_ent.append("".join(segs[idx:]))
            non_ent.append("".join(stems[idx:]))
    _apply_strict_str_batches(privacy, non_ent, path_policy, err_msg)

    seg_checks = [*segs, stems[-1]] if stems and stems[-1] != segs[-1] else segs
    if seg_checks:
        _apply_strict_str_batches(privacy, seg_checks, policy, err_msg)


def assert_archive_privacy_clean(archive: PublicBundleArchive, filter_policy: FilterPolicy | None = None) -> None:
    """Enforce ``PrivacyFilter`` over all manifest metadata fields, paths, and archive files."""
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
    _apply_strict(privacy, manifest.published_at, path_policy, "privacy filter rejected manifest paths")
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
                "public_name": skill.public_id.public_name,
                "bundle_digest": skill.public_id.bundle_digest,
                "summary": skill.summary,
                "license_spdx": skill.license_spdx,
            },
            policy,
            "privacy filter rejected manifest metadata",
        )
        for res in skill.resources:
            _apply_strict(
                privacy,
                {
                    "sha256": res.sha256,
                    "size_bytes": res.size_bytes,
                    "license_spdx": res.license_spdx,
                    "attribution": res.attribution,
                },
                policy,
                "privacy filter rejected manifest metadata",
            )

    for rev in manifest.revocations:
        _apply_strict(
            privacy,
            {
                "public_name": rev.public_id.public_name,
                "bundle_digest": rev.public_id.bundle_digest,
                "reason_code": rev.reason_code.value,
            },
            policy,
            "privacy filter rejected manifest metadata",
        )
        _apply_strict(privacy, rev.revoked_at, path_policy, "privacy filter rejected manifest paths")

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

    for bundle_file in archive.files:
        try:
            text = bundle_file.content_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise PublicBundleError(
                RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, "non-utf8 public bundle file"
            ) from exc
        _apply_strict(privacy, text, policy, "privacy filter rejected bundle file")
