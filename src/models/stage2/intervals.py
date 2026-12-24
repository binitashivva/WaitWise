"""Prediction intervals: quantile boosting plus conformal calibration (CQR), and the display rule.

Conformalized quantile regression (Romano et al. 2019): fit lower/upper quantile models
on training data, then widen or narrow both bounds by the conformal quantile of the
conformity scores on a separate calibration set. Calibration is done per group
(appointment type) so each group reaches the nominal coverage.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

ALL = "__all__"


def conformal_quantile(scores: np.ndarray, alpha: float) -> float:
    """The ceil((n+1)(1-alpha))-th smallest score (capped at the largest for tiny n)."""
    n = len(scores)
    if n == 0:
        raise ValueError("no calibration scores")
    rank = min(math.ceil((n + 1) * (1 - alpha)), n)
    return float(np.sort(scores)[rank - 1])


def order_bounds(lower: np.ndarray, upper: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Quantile models can cross; put the smaller value first."""
    return np.minimum(lower, upper), np.maximum(lower, upper)


def fit_calibration(lower: np.ndarray, upper: np.ndarray, actual: np.ndarray,
                    groups: np.ndarray, alpha: float) -> dict[str, float]:
    """Conformal offsets: one overall (fallback) and one per group."""
    lower, upper = order_bounds(lower, upper)
    scores = np.maximum(lower - actual, actual - upper)
    offsets = {ALL: conformal_quantile(scores, alpha)}
    for group in np.unique(groups):
        offsets[str(group)] = conformal_quantile(scores[groups == group], alpha)
    return offsets


def apply_calibration(lower: np.ndarray, upper: np.ndarray, groups: np.ndarray,
                      offsets: dict[str, float]) -> tuple[np.ndarray, np.ndarray]:
    lower, upper = order_bounds(lower, upper)
    shift = np.array([offsets.get(str(g), offsets[ALL]) for g in groups])
    new_lower, new_upper = lower - shift, upper + shift
    middle = (lower + upper) / 2
    crossed = new_lower > new_upper             # a negative offset can shrink past zero width
    return np.where(crossed, middle, new_lower), np.where(crossed, middle, new_upper)


def display_window(point: np.ndarray, lower: np.ndarray, upper: np.ndarray,
                   step: float = 5, min_width: float = 10) -> tuple[np.ndarray, np.ndarray]:
    """Waiting-time range shown to patients (approved rule, minutes).

    The window always contains the point estimate, never starts below 0, is rounded
    outward to `step` minutes, and is at least `min_width` wide (extended upward,
    since waiting longer than shown is the costly miss).
    """
    point = np.maximum(point, 0.0)
    lower = np.maximum(np.minimum(lower, point), 0.0)
    upper = np.maximum(upper, point)
    shown_lower = np.floor(lower / step + 1e-9) * step
    shown_upper = np.ceil(upper / step - 1e-9) * step
    return shown_lower, np.maximum(shown_upper, shown_lower + min_width)


def winkler(lower: np.ndarray, upper: np.ndarray, actual: np.ndarray, alpha: float) -> float:
    """Mean interval score: width plus 2/alpha times the miss distance."""
    miss = np.maximum(lower - actual, 0) + np.maximum(actual - upper, 0)
    return float(np.mean(upper - lower + 2 / alpha * miss))


def interval_table(frame: pd.DataFrame, intervals: dict[str, tuple[np.ndarray, np.ndarray]],
                   alpha: float) -> pd.DataFrame:
    """Coverage and width by split and group. `frame` needs split, specialization,
    appointment_type and actual_waiting_time; rows align with the interval arrays."""
    rows = []
    actual = frame["actual_waiting_time"].to_numpy()
    for name, (lower, upper) in intervals.items():
        inside = (actual >= lower) & (actual <= upper)
        scored = frame.assign(_in=inside, _width=upper - lower, _lo=lower, _hi=upper)
        for split, part in scored.groupby("split", sort=False):
            groups = {"all": part, **{g: p for g, p in part.groupby("appointment_type")},
                      **{" / ".join(k): p for k, p in part.groupby(["specialization", "appointment_type"])}}
            for group, rows_in in groups.items():
                rows.append({
                    "interval": name, "split": split, "group": group, "n": len(rows_in),
                    "coverage": float(rows_in["_in"].mean()),
                    "mean_width": float(rows_in["_width"].mean()),
                    "median_width": float(rows_in["_width"].median()),
                    "winkler": winkler(rows_in["_lo"].to_numpy(), rows_in["_hi"].to_numpy(),
                                       rows_in["actual_waiting_time"].to_numpy(), alpha),
                })
    return pd.DataFrame(rows)


def coverage_gates(table: pd.DataFrame, interval: str, split: str, nominal: float,
                   tolerance_overall: float, tolerance_per_type: float) -> dict:
    """Approved coverage gates, on one interval and partition."""
    part = table[(table["interval"] == interval) & (table["split"] == split)]
    overall = float(part.loc[part["group"] == "all", "coverage"].iloc[0])
    per_type = {g: float(c) for g, c in zip(part["group"], part["coverage"])
                if g in ("Online", "Walk-in")}
    return {
        "overall_coverage": overall,
        "per_type_coverage": per_type,
        "overall_ok": abs(overall - nominal) <= tolerance_overall,
        "per_type_ok": all(abs(c - nominal) <= tolerance_per_type for c in per_type.values()),
    }
