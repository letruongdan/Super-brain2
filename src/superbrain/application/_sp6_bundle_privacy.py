"""SP1 PrivacyFilter helpers covering outbound public bundle files, paths, and manifest records.

Path privacy enforces SP1 D6 strictly per-input without ad-hoc split-token heuristics:
- Non-entropy SP1 rules (fixed secret prefixes, credentials, URL userinfo, ``<private>``,
  and blocked paths) are checked on each path as written, contiguous ``/``-collapsed spans,
  and split multi-component blocked paths reconstructed via ``blocked_path_components``.
- Full SP1 policy (including Shannon entropy thresholds) is evaluated on each individual ``/``
  segment alongside extension-stripped segment variants.

Known D6 boundary: manually fragmenting a prefixless secret across ``/`` into sub-threshold
chunks (or diluting it with low-entropy decoy segments) falls outside automated D6 detection and is
mitigated by owner-signed ``HIGH``-risk ``skill_publish`` manifest review.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Iterable
from dataclasses import replace

from superbrain.application.privacy import PrivacyFilter
from superbrain.core._kernel_workspace import FilterPolicy, blocked_path_components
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
_MAX_SPAN_SEGS = 64
_MAX_SPAN_CHARS = 256
_MAX_FULL_SUFFIX_BYTES = 4096
_MAX_EXT_STRIPS = 4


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
        try:
            item_bytes = len(item.encode("utf-8")) + 4
        except UnicodeEncodeError as exc:
            raise PublicBundleError(RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, err_msg) from exc
        if batch and (len(batch) >= _MAX_BATCH_ITEMS or cur_bytes + item_bytes > _MAX_BATCH_BYTES):
            _apply_strict(privacy, batch, policy, err_msg)
            batch = []
            cur_bytes = 0
        batch.append(item)
        cur_bytes += item_bytes
    if batch:
        _apply_strict(privacy, batch, policy, err_msg)


def _segment_entropy_variants(segs: list[str]) -> list[str]:
    """Return deduplicated path segments plus extension-stripped variants across all segments."""
    seen: set[str] = set()
    out: list[str] = []

    def add(val: str) -> None:
        if val and val not in seen:
            seen.add(val)
            out.append(val)

    for seg in segs:
        add(seg)
        if "." in seg:
            parts = seg.split(".")
            add(parts[0])
            head = seg
            for _ in range(_MAX_EXT_STRIPS):
                base, dot, _ext = head.rpartition(".")
                if not (dot and base):
                    break
                add(base)
                head = base
            for part in parts:
                add(part)
    return out


def _split_multi_component_hits(segs: list[str], policy: FilterPolicy) -> list[str]:
    """Reconstruct multi-component blocked paths (e.g. ``.aws/credentials``) split within components."""
    chains = [comp for pat in policy.blocked_path_patterns if len(comp := blocked_path_components(pat)) >= 2]
    if not chains or len(segs) < 2:
        return []
    n = len(segs)
    lows = [seg.lower() for seg in segs]
    hits: list[str] = []
    for chain in chains:
        k = len(chain)
        failed: set[tuple[int, int]] = set()

        def dfs(
            pos: int,
            ci: int,
            acc: list[str],
            *,
            _chain: tuple[str, ...] = chain,
            _k: int = k,
            _failed: set[tuple[int, int]] = failed,
        ) -> bool:
            if ci == _k:
                hits.append("/".join(acc))
                return True
            if (pos, ci) in _failed:
                return False
            pat = _chain[ci]
            merged = ""
            limit = min(n, pos + _MAX_SPAN_SEGS)
            for end in range(pos + 1, limit + 1):
                merged += lows[end - 1]
                if len(merged) > _MAX_SPAN_CHARS:
                    break
                if fnmatch.fnmatchcase(merged, pat):
                    acc.append(merged)
                    if dfs(end, ci + 1, acc):
                        return True
                    acc.pop()
            _failed.add((pos, ci))
            return False

        for start in range(n):
            if dfs(start, 0, []):
                break
    return hits


def _check_public_path_privacy(
    privacy: PrivacyFilter,
    path: str,
    policy: FilterPolicy,
    path_policy: FilterPolicy,
    err_msg: str,
) -> None:
    """Validate one public path using SP1 structural span/component rules + per-segment entropy."""
    segs = path.split("/") if path else []
    last_stem = ""
    if segs:
        base, dot, _ext = segs[-1].rpartition(".")
        last_stem = base if (dot and base) else segs[-1]
    stems = [*segs[:-1], last_stem] if segs else []

    seen_ne: set[str] = set()
    non_ent: list[str] = []

    def add_ne(val: str) -> None:
        if val and val not in seen_ne:
            seen_ne.add(val)
            non_ent.append(val)

    add_ne(path)
    add_ne("".join(segs))
    add_ne("".join(stems))
    check_full_suffix = len(path) <= _MAX_FULL_SUFFIX_BYTES
    n = len(segs)
    for idx in range(n):
        if check_full_suffix and n - idx >= 2:
            add_ne("".join(segs[idx:]))
            add_ne("".join(stems[idx:]))
        cur = segs[idx]
        limit = min(n, idx + _MAX_SPAN_SEGS)
        for end in range(idx + 2, limit + 1):
            cur += segs[end - 1]
            if len(cur) > _MAX_SPAN_CHARS:
                break
            add_ne(cur)
            if end == n and last_stem != segs[-1]:
                add_ne(cur[: len(cur) - len(segs[-1])] + last_stem)

    for hit in _split_multi_component_hits(segs, policy):
        add_ne(hit)
    if segs and last_stem != segs[-1]:
        for hit in _split_multi_component_hits(stems, policy):
            add_ne(hit)

    if non_ent:
        _apply_strict_str_batches(privacy, non_ent, path_policy, err_msg)

    seg_vars = _segment_entropy_variants(segs)
    if seg_vars:
        _apply_strict_str_batches(privacy, seg_vars, policy, err_msg)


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
