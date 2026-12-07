"""O9 host receipt verification and deadline detail-code validators (SP4-0)."""

from __future__ import annotations

import math
from collections.abc import Set as AbstractSet
from datetime import UTC, datetime

from superbrain.adapters.harness._profile_binding import match_receipt_command_argv
from superbrain.ports.skill_review import (
    REVIEW_HOST_RECEIPT_SCHEMA_VERSION,
    O9ProbeKind,
    O9ProbeObservation,
    ReviewHostReceipt,
    ReviewProfileFingerprint,
    ReviewProfileState,
    ReviewProfileVerdict,
    ReviewReceiptKind,
)

REQUIRED_O9_PROBES: tuple[O9ProbeKind, ...] = tuple(O9ProbeKind)
_MAX_FUTURE_SKEW_S = 60.0


def _parse_utc_iso(value: str) -> datetime | None:
    if not value.endswith("Z"):
        return None
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


def _is_valid_win32_deadline_detail(detail_code: str) -> bool:
    prefix = "ok_win32_job_resumed_contained_n"
    if not detail_code.startswith(prefix):
        return False
    suffix = detail_code[len(prefix) :]
    return suffix.isdigit() and int(suffix) >= 1


def verify_review_host_receipt(
    receipt: ReviewHostReceipt | None,
    *,
    current_fingerprint: ReviewProfileFingerprint,
    registered_observer_channels: AbstractSet[str],
    accepted_build_digests: AbstractSet[str] | None = None,
    allow_fixture: bool = False,
    now: datetime | None = None,
    max_age_s: float | None = None,
) -> ReviewProfileVerdict:
    """Fail-closed verification of O9 receipt integrity, channel trust, recipient completeness, and drift."""
    if receipt is None:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "receipt_missing")
    if receipt.schema_version != REVIEW_HOST_RECEIPT_SCHEMA_VERSION:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "schema_version_mismatch")
    if receipt.compute_digest() != receipt.receipt_digest:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "invalid_receipt_digest")
    if not allow_fixture and receipt.receipt_kind is not ReviewReceiptKind.NATIVE:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "fixture_receipt_not_allowed")
    if receipt.observer_channel_id not in registered_observer_channels:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "observer_channel_unregistered")
    if not accepted_build_digests or receipt.build_digest not in accepted_build_digests:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "untrusted_build_digest")
    if (
        not receipt.fingerprint.recipient_profile.is_complete
        or not current_fingerprint.recipient_profile.is_complete
    ):
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "incomplete_recipient_profile")

    rfp = receipt.fingerprint
    if rfp.os_name != current_fingerprint.os_name:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "os_changed")
    if rfp.harness_id != current_fingerprint.harness_id:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "harness_changed")
    if rfp.host_version != current_fingerprint.host_version:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "host_version_changed")
    if not match_receipt_command_argv(rfp.command_argv, current_fingerprint.command_argv):
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "command_argv_changed")
    if rfp.profile_config_digest != current_fingerprint.profile_config_digest:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "profile_config_digest_changed")
    if rfp.recipient_profile.segment_key() != current_fingerprint.recipient_profile.segment_key():
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "recipient_profile_changed")

    if max_age_s is not None:
        if (
            isinstance(max_age_s, bool)
            or not math.isfinite(max_age_s)
            or max_age_s <= 0
            or now is None
            or now.tzinfo is None
        ):
            return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "receipt_expired")
        observed_dt = _parse_utc_iso(receipt.observed_at)
        if observed_dt is None:
            return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "receipt_expired")
        age_s = (now.astimezone(UTC) - observed_dt).total_seconds()
        if age_s < -_MAX_FUTURE_SKEW_S or age_s > max_age_s:
            return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "receipt_expired")

    by_kind: dict[O9ProbeKind, O9ProbeObservation] = {}
    for probe in receipt.probes:
        if probe.probe_kind in by_kind:
            return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "duplicate_probe")
        by_kind[probe.probe_kind] = probe

    missing = tuple(kind for kind in REQUIRED_O9_PROBES if kind not in by_kind)
    if missing:
        return ReviewProfileVerdict(
            ReviewProfileState.UNKNOWN,
            "missing_required_probes",
            missing_probes=missing,
        )

    failed = tuple(
        kind
        for kind in REQUIRED_O9_PROBES
        if not by_kind[kind].passed
        or (
            kind is O9ProbeKind.DEADLINE_CLEANUP
            and rfp.os_name == "win32"
            and not _is_valid_win32_deadline_detail(by_kind[kind].detail_code)
        )
    )
    if failed:
        return ReviewProfileVerdict(
            ReviewProfileState.UNSUPPORTED,
            "probe_failed",
            failed_probes=failed,
        )

    return ReviewProfileVerdict(ReviewProfileState.VERIFIED, "verified")


__all__ = [
    "REQUIRED_O9_PROBES",
    "_is_valid_win32_deadline_detail",
    "_parse_utc_iso",
    "verify_review_host_receipt",
]
