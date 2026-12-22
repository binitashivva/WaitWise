"""Regression metrics in minutes. MAE is primary, RMSE secondary, R2 optional."""

from __future__ import annotations

import numpy as np
import pandas as pd


def regression_metrics(actual: pd.Series, predicted: pd.Series) -> dict[str, float]:
    error = predicted.to_numpy(float) - actual.to_numpy(float)
    spread = ((actual - actual.mean()) ** 2).sum()
    return {
        "n": len(error),
        "mae": float(np.abs(error).mean()),
        "rmse": float(np.sqrt((error**2).mean())),
        "r2": float(1 - (error**2).sum() / spread) if spread > 0 else float("nan"),
        "bias": float(error.mean()),   # positive: overestimates the wait
    }
