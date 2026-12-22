"""Transparent queue-based waiting-time baseline (build step 4).

    wait = remaining time of the ongoing consultation
         + sum over patients waiting ahead of the mean consultation time
           for their specialty and patient type

Means come from training-period consultations only. The baseline is meant to
be simple, so it ignores emergencies, breaks, doctor availability and
upcoming bookings. For an online patient who is early, the estimate is
measured from the booked slot, matching the Stage 2 target.
"""

from __future__ import annotations

import pandas as pd

from src.data.schema import PATIENT_TYPES, TYPE_COUNT_COLUMNS

OVERALL = "overall"


class QueueBaseline:
    def fit(self, records: pd.DataFrame) -> "QueueBaseline":
        """`records`: training-period consultation_records."""
        known = records.dropna(subset=["patient_type"])
        by_type = known.pivot_table(index="specialization", columns="patient_type",
                                    values="actual_consultation_time", aggfunc="mean")
        overall = records.groupby("specialization")["actual_consultation_time"].mean()
        table = by_type.reindex(columns=PATIENT_TYPES)
        # A type unseen for a specialty (or recorded blank) uses the specialty mean.
        self.means = table.apply(lambda col: col.fillna(overall)).assign(**{OVERALL: overall})
        return self

    def predict(self, snapshots: pd.DataFrame, visits: pd.DataFrame) -> pd.Series:
        """Predicted waiting time in minutes for each snapshot row."""
        specialty = snapshots["specialization"]
        mean = {kind: specialty.map(self.means[kind]) for kind in [*PATIENT_TYPES, OVERALL]}

        has_current = snapshots["current_patient_visit_id"].notna()
        waiting = snapshots["patients_ahead"] - has_current
        counts = {kind: snapshots[column] for kind, column in TYPE_COUNT_COLUMNS.items()}
        unknown_type = (waiting - sum(counts.values())).clip(lower=0)
        ahead = sum(counts[kind] * mean[kind] for kind in PATIENT_TYPES)
        ahead = ahead + unknown_type * mean[OVERALL]

        current_type = snapshots["current_patient_visit_id"].map(
            visits.set_index("visit_id")["patient_type"])
        current_mean = mean[OVERALL].copy()
        for kind in PATIENT_TYPES:
            current_mean = current_mean.where(current_type != kind, mean[kind])
        elapsed = snapshots["current_patient_elapsed_time"].fillna(0)
        remaining = (current_mean - elapsed).clip(lower=0).where(has_current, 0.0)

        # Measure from the later of now and the slot, as the Stage 2 target does.
        now = pd.to_datetime(snapshots["prediction_timestamp"])
        slot = pd.to_datetime(snapshots["scheduled_appointment_time"])
        early = (slot - now).dt.total_seconds().div(60).clip(lower=0).fillna(0)
        return (ahead + remaining - early).clip(lower=0).rename("baseline_prediction")
