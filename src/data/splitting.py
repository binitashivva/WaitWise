"""Chronological train/validation/test split by whole working day."""

from __future__ import annotations

import numpy as np
import pandas as pd

PARTITIONS = ("train", "validation", "test")


def split_dates(dates: pd.Series, fractions: dict[str, float]) -> dict[str, str]:
    """Map each date to a partition: earliest days train, latest days test.

    Fractions apply to the number of distinct dates, so partitions are
    contiguous and every row of a day (hence of a visit) stays together.
    """
    if abs(sum(fractions[p] for p in PARTITIONS) - 1) > 1e-9:
        raise ValueError("split fractions must sum to 1")
    days = sorted(dates.dropna().unique())
    n_train = round(fractions["train"] * len(days))
    n_validation = round(fractions["validation"] * len(days))
    labels = ["train"] * n_train + ["validation"] * n_validation
    labels += ["test"] * (len(days) - len(labels))
    return dict(zip(days, labels))


def blocked_folds(dates: pd.Series, n_folds: int) -> dict[str, int]:
    """Map each date to one of `n_folds` contiguous blocks of whole days.

    Used for out-of-fold predictions: a block is predicted by a model trained
    on the other blocks, and no day (so no visit) is split across blocks.
    """
    days = sorted(dates.dropna().unique())
    if len(days) < n_folds:
        raise ValueError(f"{len(days)} days cannot make {n_folds} folds")
    mapping: dict[str, int] = {}
    for fold, block in enumerate(np.array_split(np.array(days), n_folds)):
        mapping.update({str(day): fold for day in block})
    return mapping
