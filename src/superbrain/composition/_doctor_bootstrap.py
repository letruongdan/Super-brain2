"""Add to a doctor report what has to be asked each time: outdated harness settings, and a store to unlock."""

from __future__ import annotations

from collections.abc import Mapping

from superbrain.application._doctor_checks import clip_report_str
from superbrain.core.jsonvalue import JsonValue

__all__ = ["with_bootstrap_status", "with_recovery_status"]

_CHECK = "harness.settings_version"
_LOCK = "storage.recovery_lock"
_UPDATE = "Run `brain bootstrap --outdated --profile <operator_profile>`, then sign each proposal it prints."
_RECOVER = "Run `brain recover --profile <operator_profile>`, read the list, then run it again with `--ssh-key <key>`."
_LOOK = (
    "Run `brain bootstrap` for that harness and checkout by hand; if it is refused, see `revision_conflict` in the "
    "install runbook."
)


def _problem(answer: Mapping[str, JsonValue]) -> tuple[str, str, str] | None:
    data = answer.get("data")
    found = data.get("installations") if answer.get("ok") is True and isinstance(data, Mapping) else None
    if not isinstance(found, list):
        return "settings_version_unknown", "the daemon did not answer", "Run `brain doctor` again."
    # ``unfinished`` has its own checks (``storage.incomplete_journals``, ``harness.proposals``).
    pairs = [i for i in found if isinstance(i, Mapping) and i.get("state") in ("outdated", "unknown")]
    if not pairs:
        return None
    outdated = any(i["state"] == "outdated" for i in pairs)
    detail = f"{len(pairs)} not up to date: " + "; ".join(
        f"{i.get('state')}: {i.get('harness')} in {i.get('checkout_root')}" for i in pairs
    )
    return ("settings_outdated", detail, _UPDATE) if outdated else ("settings_version_unknown", detail, _LOOK)


def with_bootstrap_status(
    report: Mapping[str, JsonValue], answer: Mapping[str, JsonValue]
) -> dict[str, JsonValue]:
    """``report`` with one more WARN when ``answer`` (of ``BOOTSTRAP_STATUS_PATH``) names a problem.

    An answer that only says that the scan still runs holds no checks, and stays as it is.
    """
    merged = dict(report)
    if not isinstance(merged.get("overall_status"), str):
        return merged
    problem = _problem(answer)
    if problem is None:
        return merged
    reason, detail, remediation = problem
    return _with_check(merged, _CHECK, "harness", "WARN", reason, detail, remediation)


def with_recovery_status(report: Mapping[str, JsonValue], answer: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """``report`` with one more FAIL while no skill or lesson is served because the policy store was lost (spec 5.7),
    or one more WARN when ``answer`` does not say."""
    merged = dict(report)
    data = answer.get("data")
    locked = data.get("locked") if answer.get("ok") is True and isinstance(data, Mapping) else None
    if not isinstance(merged.get("overall_status"), str) or locked is False:
        return merged
    if locked is not True:
        return _with_check(
            merged, _LOCK, "storage", "WARN", "recovery_lock_unknown",
            "nobody could say whether a restore stopped skills and lessons", "Run `brain doctor` again.",
        )
    return _with_check(
        merged, _LOCK, "storage", "FAIL", "skills_and_lessons_locked",
        "a restore lost the policy store, so no skill or lesson is served", _RECOVER,
    )


def _with_check(
    merged: dict[str, JsonValue], name: str, group: str, status: str, reason: str, detail: str, remediation: str
) -> dict[str, JsonValue]:
    checks, remediations = merged.get("checks"), merged.get("remediations")
    merged["checks"] = [
        *(checks if isinstance(checks, list) else []),
        {"name": name, "group": group, "status": status, "reason": reason, "detail": clip_report_str(detail),
         "remediation": remediation},
    ]
    merged["remediations"] = [*(remediations if isinstance(remediations, list) else []), remediation]
    if status == "FAIL":
        merged["overall_status"] = "fail"
    elif merged.get("overall_status") == "pass":
        merged["overall_status"] = "warn"
    return merged
