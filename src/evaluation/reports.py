"""Metric tables overall and by subgroup, for each partition and model."""

from __future__ import annotations

import pandas as pd

from src.evaluation.metrics import regression_metrics

ACTUAL = "actual_waiting_time"


def metric_table(frame: pd.DataFrame, predictions: dict[str, str]) -> pd.DataFrame:
    """Long table: one row per model, partition, subset and group.

    `frame` needs `split`, `specialization`, `appointment_type`, the actual
    waiting time and one prediction column per model. "queue entry" restricts
    to each visit's first snapshot, the estimate a patient sees on registering.
    """
    entry = frame["prediction_timestamp"] == frame["queue_entry_time"]
    subsets = {
        "overall": (frame, []),
        "specialization": (frame, ["specialization"]),
        "appointment_type": (frame, ["appointment_type"]),
        "specialization x appointment_type": (frame, ["specialization", "appointment_type"]),
        "queue entry only": (frame[entry], ["appointment_type"]),
    }
    rows = []
    for model, column in predictions.items():
        for split, part in frame.groupby("split", sort=False):
            for subset, (source, keys) in subsets.items():
                source = source[source["split"] == split]
                groups = source.groupby(keys) if keys else [("all", source)]
                for name, group in groups:
                    label = " / ".join(name) if isinstance(name, tuple) else str(name)
                    rows.append({"model": model, "split": split, "subset": subset,
                                 "group": label,
                                 **regression_metrics(group[ACTUAL], group[column])})
    return pd.DataFrame(rows)


def stage1_metric_table(frame: pd.DataFrame, predictions: dict[str, str]) -> pd.DataFrame:
    """Stage 1 error in minutes: one row per model, split, subset and group.

    `frame` needs `split`, `specialization`, `patient_type`, `appointment_type`,
    `actual` and one prediction column per model.
    """
    subsets = {
        "overall": [],
        "specialization": ["specialization"],
        "specialization x patient_type": ["specialization", "patient_type"],
        "appointment_type": ["appointment_type"],
    }
    rows = []
    for model, column in predictions.items():
        for split, part in frame.groupby("split", sort=False):
            for subset, keys in subsets.items():
                groups = part.groupby(keys) if keys else [("all", part)]
                for name, group in groups:
                    label = " / ".join(name) if isinstance(name, tuple) else str(name)
                    rows.append({"model": model, "split": split, "subset": subset,
                                 "group": label,
                                 **regression_metrics(group["actual"], group[column])})
    return pd.DataFrame(rows)
