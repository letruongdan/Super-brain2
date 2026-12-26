"""Add to a doctor report which harness settings an older version of the brain wrote (spec 11.1)."""

from __future__ import annotations

from collections.abc import Mapping

from superbrain.application._doctor_checks import clip_report_str
from superbrain.core.jsonvalue import JsonValue

__all__ = ["with_bootstrap_status"]

_CHECK = "harness.settings_version"
_UPDATE = "Run `brain bootstrap --outdated --profile <operator_profile>`, then sign each proposal it prints."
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
    checks, remediations = merged.get("checks"), merged.get("remediations")
    merged["checks"] = [
        *(checks if isinstance(checks, list) else []),
        {"name": _CHECK, "group": "harness", "status": "WARN", "reason": reason, "detail": clip_report_str(detail),
         "remediation": remediation},
    ]
    merged["remediations"] = [*(remediations if isinstance(remediations, list) else []), remediation]
    if merged.get("overall_status") == "pass":
        merged["overall_status"] = "warn"
    return merged
