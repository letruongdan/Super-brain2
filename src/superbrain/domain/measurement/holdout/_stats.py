"""Statistical helpers for holdout confidence intervals, p-values, SRM checks, and BH FDR control."""

from __future__ import annotations

import hashlib
import math
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from statistics import NormalDist
from typing import Protocol

from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import require_opaque_id
from superbrain.domain.measurement.holdout._validate import (
    require_bool,
    require_nominal_alpha,
    require_peek_int,
)


class _PeekingLike(Protocol):
    @property
    def peek_count(self) -> int: ...
    @property
    def allowed_peeks(self) -> int: ...
    @property
    def stopped_early_on_significance(self) -> bool: ...
    @property
    def sequential_alpha_spent(self) -> bool: ...
    @property
    def sequential_adjusted_alpha(self) -> float | None: ...
    @property
    def planned_look_alphas(self) -> tuple[float, ...] | None: ...


def normal_z_for_alpha(alpha: float) -> float:
    """Return exact lower-tail negated normal quantile ``-Phi^{-1}(alpha/2)`` without ``1 - alpha/2`` loss."""
    if alpha == 0.05:
        return 1.959963984540054
    if alpha >= 2.0 * sys.float_info.min:
        return -NormalDist().inv_cdf(alpha / 2.0)
    log_p = -(math.log(alpha) - math.log(2.0))
    t = 2.0 * log_p
    z = math.sqrt(t - math.log(math.pi * t))
    half_log_2pi = 0.5 * math.log(2.0 * math.pi)
    for _ in range(5):
        z2 = z * z
        z4 = z2 * z2
        z6 = z4 * z2
        z8 = z4 * z4
        z10 = z8 * z2
        series = 1.0 - (1.0 / z2) + (3.0 / z4) - (15.0 / z6) + (105.0 / z8) - (945.0 / z10)
        f = -0.5 * z2 - math.log(z) - half_log_2pi + math.log(series) + log_p
        d_series = (
            (2.0 / (z2 * z))
            - (12.0 / (z4 * z))
            + (90.0 / (z6 * z))
            - (840.0 / (z8 * z))
            + (9450.0 / (z10 * z))
        )
        df = -z - (1.0 / z) + (d_series / series)
        z -= f / df
    return z


def _validate_plan_tuple(planned: object) -> tuple[float, ...] | None:
    if planned is None:
        return None
    if not isinstance(planned, tuple) or not (1 <= len(planned) <= 1024):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid planned_look_alphas")
    return tuple(require_nominal_alpha(a, label=f"planned_look_alphas[{i}]") for i, a in enumerate(planned))


def evaluate_peeking_alpha(
    peeking: _PeekingLike, nominal_alpha: float, *, allow_uncorrected_peeking: bool = False,
) -> tuple[bool, float]:
    """Return ``(peeking_violation, effective_alpha)`` via exact rational alpha-spending budget checks."""
    nom = require_nominal_alpha(nominal_alpha, label="nominal_alpha")
    allow_unc = require_bool(allow_uncorrected_peeking, label="allow_uncorrected_peeking")
    require_bool(peeking.stopped_early_on_significance, label="stopped_early_on_significance")
    require_bool(peeking.sequential_alpha_spent, label="sequential_alpha_spent")
    p_cnt = require_peek_int(peeking.peek_count, label="peek_count")
    a_peeks = require_peek_int(peeking.allowed_peeks, label="allowed_peeks")
    if peeking.stopped_early_on_significance:
        return True, nom
    planned = _validate_plan_tuple(peeking.planned_look_alphas)
    nom_frac = Fraction(nom)
    adj = (require_nominal_alpha(peeking.sequential_adjusted_alpha, label="sequential_adjusted_alpha")
           if peeking.sequential_adjusted_alpha is not None else None)
    adj_frac = Fraction(adj) if adj is not None else None
    plan_budget_ok = planned is not None and sum((Fraction(a) for a in planned), Fraction(0)) <= nom_frac
    plan_covers = planned is not None and len(planned) >= max(a_peeks, p_cnt)
    if allow_unc:
        if adj is not None and adj_frac is not None:
            if adj_frac > nom_frac:
                return True, nom
            if planned is not None and (
                not plan_budget_ok or not plan_covers or adj_frac != Fraction(planned[p_cnt - 1])
            ):
                return True, nom
            return False, adj
        if planned is not None and not plan_budget_ok:
            return True, nom
        return False, nom
    if p_cnt > 1 or a_peeks > 1:
        if (peeking.sequential_alpha_spent and adj is not None and adj_frac is not None
                and plan_budget_ok and plan_covers and planned is not None
                and adj_frac == Fraction(planned[p_cnt - 1])):
            return False, adj
        return True, nom
    if planned is not None:
        if not plan_budget_ok:
            return True, nom
        expected_look = planned[0]
        if peeking.sequential_alpha_spent:
            return (False, adj) if (adj is not None and adj_frac == Fraction(expected_look)) else (True, nom)
        if adj is not None and adj_frac != Fraction(expected_look):
            return True, nom
        return False, expected_look
    if peeking.sequential_alpha_spent:
        return (False, adj) if (adj is not None and adj_frac is not None and adj_frac <= nom_frac) else (True, nom)
    if adj is not None and adj_frac is not None:
        return (True, nom) if adj_frac > nom_frac else (False, adj)
    return False, nom


def compute_alpha_plan_digest(
    study_id: str, nominal_alpha: float, allowed_peeks: int, planned_look_alphas: tuple[float, ...] | None,
) -> str:
    """Compute canonical SHA-256 plan digest binding study budget across looks."""
    require_opaque_id(study_id, label="study_id")
    nom = require_nominal_alpha(nominal_alpha, label="nominal_alpha")
    a_peeks = require_peek_int(allowed_peeks, label="allowed_peeks")
    plan = _validate_plan_tuple(planned_look_alphas)
    payload = {
        "study_id": study_id,
        "nominal_alpha": str(Fraction(nom)),
        "allowed_peeks": a_peeks,
        "planned_look_alphas": None if plan is None else [str(Fraction(a)) for a in plan],
    }
    return "sha256:" + hashlib.sha256(canonical_json(payload)).hexdigest()


def peeking_threshold_label(peeking: _PeekingLike) -> str:
    """Return exact threshold label aligned with ``planned_look_alphas`` or fail-closed plan requirement."""
    if peeking.planned_look_alphas is not None and len(peeking.planned_look_alphas) >= peeking.peek_count:
        return f"plan[{peeking.peek_count}]={peeking.planned_look_alphas[peeking.peek_count - 1]}"
    if peeking.peek_count > 1 or peeking.allowed_peeks > 1:
        return "alpha_spending_plan_required"
    return "within_alpha_plan"


@dataclass
class _StudyBudgetRecord:
    plan_digest: str
    look_digests: dict[int, str] = field(default_factory=dict)
    max_look: int = 0


@dataclass
class AlphaSpendingLedger:
    """Stateful cross-look study ledger preventing schedule tampering, rewind, or conflicting look data."""

    _studies: dict[str, _StudyBudgetRecord] = field(default_factory=dict)

    def plan_digest_for(self, study_id: str) -> str | None:
        rec = self._studies.get(study_id)
        return None if rec is None else rec.plan_digest

    def record_look(
        self, *, study_id: str, nominal_alpha: float, peeking: _PeekingLike,
        batch_digest: str, allow_uncorrected_peeking: bool = False,
    ) -> tuple[bool, float, str, str]:
        """Validate stateless + cross-look budget and return ``(violation, eff_alpha, reason, plan_digest)``."""
        require_opaque_id(study_id, label="study_id")
        if not isinstance(batch_digest, str) or not batch_digest:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid batch_digest")
        bad_stateless, eff_alpha = evaluate_peeking_alpha(
            peeking, nominal_alpha, allow_uncorrected_peeking=allow_uncorrected_peeking,
        )
        p_cnt = require_peek_int(peeking.peek_count, label="peek_count")
        a_peeks = require_peek_int(peeking.allowed_peeks, label="allowed_peeks")
        p_dig = compute_alpha_plan_digest(study_id, nominal_alpha, a_peeks, peeking.planned_look_alphas)
        rec = self._studies.get(study_id)
        if rec is None:
            if bad_stateless:
                return True, nominal_alpha, "stateless_peeking_violation", p_dig
            self._studies[study_id] = _StudyBudgetRecord(p_dig, {p_cnt: batch_digest}, p_cnt)
            return False, eff_alpha, "ok", p_dig
        if rec.plan_digest != p_dig:
            return True, nominal_alpha, "alpha_plan_drift", rec.plan_digest
        if p_cnt < rec.max_look:
            return True, nominal_alpha, "look_order_rewind", rec.plan_digest
        if p_cnt in rec.look_digests:
            if rec.look_digests[p_cnt] != batch_digest:
                return True, nominal_alpha, "look_data_conflict", rec.plan_digest
            return (True, nominal_alpha, "stateless_peeking_violation", rec.plan_digest) if bad_stateless else (
                False, eff_alpha, "replayed", rec.plan_digest)
        if bad_stateless:
            return True, nominal_alpha, "stateless_peeking_violation", rec.plan_digest
        rec.look_digests[p_cnt] = batch_digest
        rec.max_look = max(rec.max_look, p_cnt)
        return False, eff_alpha, "ok", rec.plan_digest


def compute_observations_digest(observations: Sequence[object]) -> str:
    """Compute canonical order-insensitive digest of a holdout observation batch."""
    rows = sorted(
        (o.to_dict() if hasattr(o, "to_dict") else repr(o) for o in observations),
        key=lambda item: canonical_json(item),
    )
    return "sha256:" + hashlib.sha256(canonical_json(rows)).hexdigest()


def resolve_peeking_for_batch(
    peeking: _PeekingLike, nominal_alpha: float, *, allow_uncorrected_peeking: bool,
    observations: Sequence[object], alpha_ledger: AlphaSpendingLedger | None = None,
    study_id: str | None = None,
) -> tuple[bool, float, str, str]:
    """Evaluate batch-level peeking rules (optional stateful ledger) and format diagnostic fields."""
    if alpha_ledger is not None:
        if not isinstance(alpha_ledger, AlphaSpendingLedger):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid alpha_ledger")
        sid = study_id
        if sid is None:
            versions = sorted({getattr(o, "policy_version", "") for o in observations})
            refs = sorted({o.lesson_ref.canonical_key() for o in observations if hasattr(o, "lesson_ref")})
            sid = "study-" + hashlib.sha256(canonical_json({"v": versions, "r": refs})).hexdigest()[:24]
        else:
            require_opaque_id(sid, label="study_id")
        peeking_bad, eff_alpha, reason, p_dig = alpha_ledger.record_look(
            study_id=sid, nominal_alpha=nominal_alpha, peeking=peeking,
            batch_digest=compute_observations_digest(observations),
            allow_uncorrected_peeking=allow_uncorrected_peeking,
        )
        obs = (
            f"peeks={peeking.peek_count}/{peeking.allowed_peeks},spent={peeking.sequential_alpha_spent},"
            f"adj={peeking.sequential_adjusted_alpha},eff={eff_alpha},early={peeking.stopped_early_on_significance},"
            f"plan_digest={p_dig},ledger={reason}"
        )
        return not peeking_bad, eff_alpha, obs, peeking_threshold_label(peeking)
    peeking_bad, eff_alpha = evaluate_peeking_alpha(
        peeking, nominal_alpha, allow_uncorrected_peeking=allow_uncorrected_peeking,
    )
    obs = (
        f"peeks={peeking.peek_count}/{peeking.allowed_peeks},spent={peeking.sequential_alpha_spent},"
        f"adj={peeking.sequential_adjusted_alpha},eff={eff_alpha},early={peeking.stopped_early_on_significance}"
    )
    return not peeking_bad, eff_alpha, obs, peeking_threshold_label(peeking)


def wilson_ci(successes: int, total: int, z: float) -> tuple[float, float]:
    """Compute Wilson score interval ``[low, high]`` clamped to ``[0.0, 1.0]``."""
    p, z2 = successes / float(total), z * z
    denom = 1.0 + z2 / float(total)
    center = (p + z2 / (2.0 * float(total))) / denom
    half = (z / denom) * math.sqrt((p * (1.0 - p) + z2 / (4.0 * float(total))) / float(total))
    return max(0.0, center - half), min(1.0, center + half)


def newcombe_diff_ci(s1: int, n1: int, s0: int, n0: int, z: float) -> tuple[float, float]:
    """Compute two-proportion Newcombe-Wilson difference CI clamped to ``[-1.0, 1.0]``."""
    p1, p0 = s1 / float(n1), s0 / float(n0)
    l1, u1 = wilson_ci(s1, n1, z)
    l0, u0 = wilson_ci(s0, n0, z)
    diff = p1 - p0
    return (
        max(-1.0, diff - math.sqrt((p1 - l1) ** 2 + (u0 - p0) ** 2)),
        min(1.0, diff + math.sqrt((u1 - p1) ** 2 + (p0 - l0) ** 2)),
    )


def two_proportion_abs_z(s1: int, n1: int, s0: int, n0: int) -> float:
    """Compute non-negative pooled two-proportion ``|z|`` statistic."""
    pooled = (s1 + s0) / float(n1 + n0)
    if pooled <= 0.0 or pooled >= 1.0:
        return 0.0
    se = math.sqrt(pooled * (1.0 - pooled) * (1.0 / float(n1) + 1.0 / float(n0)))
    return 0.0 if se <= 0.0 else abs((s1 / float(n1)) - (s0 / float(n0))) / se


def two_proportion_p_value(s1: int, n1: int, s0: int, n0: int) -> float:
    """Compute two-sided pooled z-test p-value for difference in proportions."""
    z = two_proportion_abs_z(s1, n1, s0, n0)
    return 1.0 if z <= 0.0 else math.erfc(z / math.sqrt(2.0))


def log_two_sided_p_upper(z: float) -> float:
    """Return conservative log upper bound on ``2 * Phi(-z)`` without subnormal rounding collapse."""
    if z <= 0.0:
        return 0.0
    if z < 4.0:
        return math.log(max(min(1.0, math.erfc(z / math.sqrt(2.0))), sys.float_info.min))
    z2 = z * z
    z4 = z2 * z2
    s_up = 1.0 - (1.0 / z2) + (3.0 / z4) - (15.0 / (z4 * z2)) + (105.0 / (z4 * z4))
    return min(0.0, -0.5 * z2 - math.log(z) + 0.5 * math.log(2.0 / math.pi) + math.log(s_up))


def bh_significance_map(
    raw_items: Sequence[tuple[int, float, float, float]], adj_p_by_idx: dict[int, float],
) -> dict[int, bool]:
    """Compare BH-adjusted p-values against ``eff_alpha``, using log-space upper bounds near subnormals."""
    thresh = 256.0 * sys.float_info.min
    if not raw_items:
        return {}
    if all(rp >= thresh and ea >= thresh for _, rp, _, ea in raw_items):
        return {idx: adj_p_by_idx[idx] <= ea for idx, _, _, ea in raw_items}
    n = len(raw_items)
    indexed = sorted(
        ((idx, log_two_sided_p_upper(abs_z), ea) for idx, _, abs_z, ea in raw_items),
        key=lambda t: t[1],
    )
    running = 0.0
    sig: dict[int, bool] = {}
    for rank_idx in range(n - 1, -1, -1):
        orig_idx, lp, ea = indexed[rank_idx]
        running = min(running, min(0.0, lp + math.log(n) - math.log(rank_idx + 1)))
        sig[orig_idx] = running <= math.log(ea)
    return sig


def srm_chi2_p_value(observed_holdout: int, total: int, expected_holdout_prob: float) -> float:
    """Compute 1-df Pearson chi-square p-value for Sample Ratio Mismatch."""
    if total <= 0 or not (0.0 < expected_holdout_prob < 1.0):
        return 0.0
    exp_h, exp_s = float(total) * expected_holdout_prob, float(total) * (1.0 - expected_holdout_prob)
    chi2 = ((observed_holdout - exp_h) ** 2) / exp_h + (((total - observed_holdout) - exp_s) ** 2) / exp_s
    return math.erfc(math.sqrt(chi2 / 2.0))


def benjamini_hochberg(p_values: Sequence[float]) -> tuple[float, ...]:
    """Compute Benjamini-Hochberg FDR adjusted p-values."""
    n = len(p_values)
    indexed = sorted(enumerate(p_values), key=lambda pair: pair[1])
    adjusted, running_min = [1.0] * n, 1.0
    for rank_idx in range(n - 1, -1, -1):
        orig_idx, p_val = indexed[rank_idx]
        running_min = min(running_min, min(1.0, (p_val * float(n)) / float(rank_idx + 1)))
        adjusted[orig_idx] = running_min
    return tuple(adjusted)
