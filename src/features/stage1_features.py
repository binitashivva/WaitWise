"""Stage 1 features: only what is known before a consultation starts (spec 6.3).

Built from the visit table alone, so nothing about the actual consultation can
reach the model, and a feature row exists for every visit, including ones that
are later cancelled or never arrive (Stage 2 needs predictions for those too).
"""

from __future__ import annotations

import pandas as pd

UNKNOWN = "Unknown"
TARGET = "actual_consultation_time"

# `specialty_type` is the specialty x patient-type interaction, which a purely
# additive linear model cannot otherwise represent.
CATEGORICAL = ["specialization", "doctor_id", "patient_type", "appointment_type",
               "day_of_week", "specialty_type"]
NUMERIC = ["reference_hour"]
FEATURES = CATEGORICAL + NUMERIC

REQUIRED_VISIT_COLUMNS = ["visit_id", "specialization", "doctor_id", "patient_type",
                          "appointment_type", "appointment_date", "appointment_time",
                          "queue_entry_time"]


def build_stage1_features(visits: pd.DataFrame) -> pd.DataFrame:
    """One row per visit: `visit_id`, `date` (for splitting) and FEATURES.

    The reference time is the booked slot for online visits and the queue-entry
    time for walk-ins. The actual start time is not known in advance.
    """
    online = visits["appointment_type"] == "Online"
    reference = pd.to_datetime(visits["appointment_time"].where(online, visits["queue_entry_time"]))
    if reference.isna().any():
        raise ValueError("every visit needs an appointment time (online) or queue entry (walk-in)")

    patient_type = visits["patient_type"].fillna(UNKNOWN)
    features = pd.DataFrame({
        "visit_id": visits["visit_id"],
        "date": visits["appointment_date"],
        "specialization": visits["specialization"],
        "doctor_id": visits["doctor_id"],
        "patient_type": patient_type,
        "appointment_type": visits["appointment_type"],
        "day_of_week": reference.dt.day_name(),
        "specialty_type": visits["specialization"] + "|" + patient_type,
        "reference_hour": reference.dt.hour + reference.dt.minute / 60,
    })
    return features
