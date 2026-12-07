"""Statistical helpers for holdout confidence intervals, p-values, SRM checks, and BH FDR control."""

from __future__ import annotations

import math
import sys
from collections.abc import Sequence
from fractions import Fraction
from statistics import NormalDist
from typing import Protocol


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


def evaluate_peeking_alpha(
    peeking: _PeekingLike, nominal_alpha: float, *, allow_uncorrected_peeking: bool = False,
) -> tuple[bool, float]:
    """Return ``(peeking_violation, effective_alpha)`` via exact rational alpha-spending budget checks."""
    if peeking.stopped_early_on_significance:
        return True, nominal_alpha
    planned = peeking.planned_look_alphas
    nom_frac = Fraction(nominal_alpha)
    adj = peeking.sequential_adjusted_alpha
    adj_frac = Fraction(adj) if adj is not None else None
    plan_ok = (
        planned is not None
        and len(planned) >= peeking.peek_count
        and sum((Fraction(a) for a in planned), Fraction(0)) <= nom_frac
    )
    if peeking.peek_count > peeking.allowed_peeks:
        if allow_uncorrected_peeking:
            return False, nominal_alpha
        if (
            peeking.sequential_alpha_spent
            and adj is not None
            and adj_frac is not None
            and plan_ok
            and planned is not None
            and adj_frac == Fraction(planned[peeking.peek_count - 1])
        ):
            return False, adj
        return True, nominal_alpha
    if planned is not None:
        if not plan_ok:
            return True, nominal_alpha
        expected_look = planned[peeking.peek_count - 1]
        if peeking.sequential_alpha_spent:
            if adj is not None and adj_frac == Fraction(expected_look):
                return False, adj
            return True, nominal_alpha
        return False, expected_look
    if peeking.sequential_alpha_spent:
        if adj is not None and adj_frac is not None and (adj_frac * peeking.peek_count) <= nom_frac:
            return False, adj
        return True, nominal_alpha
    return False, nominal_alpha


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


def two_proportion_p_value(s1: int, n1: int, s0: int, n0: int) -> float:
    """Compute two-sided pooled z-test p-value for difference in proportions."""
    pooled = (s1 + s0) / float(n1 + n0)
    if pooled <= 0.0 or pooled >= 1.0:
        return 1.0
    se = math.sqrt(pooled * (1.0 - pooled) * (1.0 / float(n1) + 1.0 / float(n0)))
    return 1.0 if se <= 0.0 else math.erfc(abs((s1 / float(n1)) - (s0 / float(n0))) / (se * math.sqrt(2.0)))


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
