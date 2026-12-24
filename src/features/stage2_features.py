"""Stage 2 inputs derived from Stage 1 predictions (build step 6).

Fills two columns of the waiting-time snapshots from Stage 1 predictions only:

    predicted_service_time_ahead   sum of predictions for the visits waiting ahead
                                   (the ongoing patient is counted separately)
    current_patient_remaining_time max(prediction - elapsed, 0) for the ongoing
                                   patient; 0 when there is none

Nothing here reads actual consultation durations or any target column. The
predictions must be out-of-fold for training days (see check_stage1_predictions).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.data.splitting import blocked_folds, split_dates
from src.data.schema import STAGE1_DERIVED
from src.features.stage1_features import UNKNOWN

DERIVED = STAGE1_DERIVED          # ["predicted_service_time_ahead", "current_patient_remaining_time"]
# The only snapshot columns the derivation reads.
INPUT_COLUMNS = ["visit_ids_ahead", "current_patient_visit_id", "current_patient_elapsed_time"]
PREDICTION = "predicted_consultation_time"


def check_stage1_predictions(visits: pd.DataFrame, predictions: pd.DataFrame,
                             split_fractions: dict, n_folds: int) -> None:
    """Raise ValueError unless the predictions belong to this dataset and split.

    Guards against a stale predictions file (data regenerated, split changed)
    and against a file whose training-day rows are not out-of-fold.
    """
    problems = []
    if predictions["visit_id"].duplicated().any():
        problems.append("duplicate visit_id in predictions")
    if set(predictions["visit_id"]) != set(visits["visit_id"]):
        problems.append("predictions do not cover exactly the visits in patient_visits")
    values = predictions[PREDICTION].to_numpy(float)
    if not np.isfinite(values).all() or (values < 0).any():
        problems.append("predictions must be finite and non-negative")

    day = visits.set_index("visit_id")["appointment_date"].reindex(predictions["visit_id"]).to_numpy()
    partition = split_dates(visits["appointment_date"], split_fractions)
    expected_split = pd.Series(day).map(partition).to_numpy()
    if (predictions["split"].to_numpy() != expected_split).any():
        problems.append("split column differs from the split derived from the config and data")

    in_train = expected_split == "train"
    folds = blocked_folds(visits.loc[visits["appointment_date"].map(partition) == "train",
                                     "appointment_date"], n_folds)
    expected_fold = np.where(in_train, pd.Series(day).map(folds).fillna(-1).to_numpy(), -1)
    if (predictions["fold"].to_numpy() != expected_fold).any():
        problems.append("fold column differs from the blocked folds (training days must have a "
                        "fold, all others -1)")
    if problems:
        raise ValueError("; ".join(problems))


def attach_stage1_predictions(snapshots: pd.DataFrame, predictions: pd.DataFrame) -> pd.DataFrame:
    """Return the snapshots with the two Stage 1-derived columns filled."""
    if snapshots[DERIVED].notna().any().any():
        raise ValueError(f"{DERIVED} must be empty in the source snapshots")
    out = snapshots.reset_index(drop=True).copy()
    known = out[INPUT_COLUMNS]
    lookup = predictions.set_index("visit_id")[PREDICTION]
    if not lookup.index.is_unique:
        raise ValueError("duplicate visit_id in predictions")

    listed = known["visit_ids_ahead"].dropna().str.split(";").explode()
    values = listed.map(lookup)
    if values.isna().any():
        raise ValueError(f"{int(values.isna().sum())} listed visit(s) have no Stage 1 prediction")
    total = values.groupby(level=0).sum().reindex(out.index, fill_value=0.0)

    current = known["current_patient_visit_id"]
    has_current = current.notna()
    predicted = current.map(lookup)
    if (has_current & predicted.isna()).any():
        raise ValueError("an ongoing patient has no Stage 1 prediction")
    elapsed = known["current_patient_elapsed_time"]
    if (has_current & elapsed.isna()).any():
        raise ValueError("an ongoing patient has no elapsed time")
    remaining = (predicted - elapsed).clip(lower=0).where(has_current, 0.0)

    out["predicted_service_time_ahead"] = total.round(4)
    out["current_patient_remaining_time"] = remaining.round(4)
    return out


def sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def find_model_record(model_dir: str | Path, name: str | None = None) -> Path:
    records = sorted(Path(model_dir).glob("*.json"))
    if name is not None:
        records = [p for p in records if p.stem == name]
    if len(records) != 1:
        raise ValueError(f"expected one Stage 1 model record in {model_dir}, found "
                         f"{[p.name for p in records]}; pass --model to choose")
    return records[0]


def build_stage2_data(data_dir: str | Path, predictions_path: str | Path, model_dir: str | Path,
                      model_cfg: dict, model: str | None = None) -> tuple[pd.DataFrame, dict]:
    """Derive the Stage 2 snapshot table and a provenance record."""
    data = Path(data_dir)
    visits = pd.read_csv(data / "patient_visits.csv")
    predictions = pd.read_csv(predictions_path)
    check_stage1_predictions(visits, predictions, model_cfg["split"], model_cfg["stage1"]["cv_folds"])

    source_path = data / "waiting_time_training.csv"
    derived = attach_stage1_predictions(pd.read_csv(source_path, low_memory=False), predictions)
    record = find_model_record(model_dir, model)
    card = json.loads(record.read_text(encoding="utf-8"))
    provenance = {
        "stage1_model": card["model"],
        "stage1_model_created": card["created"],
        "inputs_sha256": {"waiting_time_training.csv": sha256(source_path),
                          "stage1_predictions.csv": sha256(predictions_path),
                          record.name: sha256(record)},
        "split": model_cfg["split"],
        "cv_folds": model_cfg["stage1"]["cv_folds"],
        "rows": int(len(derived)),
        "derivation": {
            "predicted_service_time_ahead": "sum of Stage 1 predictions of visit_ids_ahead",
            "current_patient_remaining_time": "max(prediction - elapsed, 0); 0 if no ongoing patient",
        },
        "training_day_predictions": "out-of-fold (blocked day folds)",
    }
    return derived, provenance


# ---- model features (build step 7) ---------------------------------------------------------

TARGET = "actual_waiting_time"
MODEL_CATEGORICAL = ["specialization", "doctor_id", "patient_type", "appointment_type",
                     "doctor_availability", "day_of_week"]
MODEL_NUMERIC = [
    "patients_ahead", "new_patient_count_ahead", "followup_count_ahead",
    "report_review_count_ahead", "predicted_service_time_ahead", "current_patient_remaining_time",
    "naive_estimate", "current_patient_elapsed_time", "doctor_recent_avg_service_time",
    "doctor_recent_patient_count", "break_time_remaining", "minutes_until_next_break",
    "emergency_queue_count", "booked_ahead_upcoming", "minutes_since_entry", "minutes_to_slot",
    "prediction_hour",
]
MODEL_FEATURES = MODEL_CATEGORICAL + MODEL_NUMERIC

# Snapshot columns the model features are computed from. Nothing else is read.
MODEL_INPUT_COLUMNS = [
    "specialization", "doctor_id", "patient_type", "appointment_type", "doctor_availability",
    "prediction_timestamp", "queue_entry_time", "scheduled_appointment_time", "patients_ahead",
    "new_patient_count_ahead", "followup_count_ahead", "report_review_count_ahead",
    "predicted_service_time_ahead", "current_patient_remaining_time",
    "current_patient_elapsed_time", "doctor_recent_avg_service_time",
    "doctor_recent_patient_count", "break_time_remaining", "minutes_until_next_break",
    "emergency_queue_count", "booked_ahead_upcoming",
]

# Feature groups for the ablation runs.
FEATURE_GROUPS = {
    "booked_ahead_upcoming": ["booked_ahead_upcoming"],
    "stage1_derived": ["predicted_service_time_ahead", "current_patient_remaining_time",
                       "naive_estimate"],
    "doctor_recent_stats": ["doctor_recent_avg_service_time", "doctor_recent_patient_count"],
    "time_and_doctor": ["prediction_hour", "day_of_week", "doctor_id"],
    "emergency_break_availability": ["emergency_queue_count", "break_time_remaining",
                                     "minutes_until_next_break", "doctor_availability"],
}
QUEUE_COUNTS_ONLY = ["specialization", "appointment_type", "patient_type", "patients_ahead",
                     "new_patient_count_ahead", "followup_count_ahead",
                     "report_review_count_ahead", "minutes_since_entry", "minutes_to_slot"]


def ablation_sets() -> dict[str, list[str]]:
    """Feature lists for the ablation runs: full, one group removed at a time, queue counts only."""
    sets = {"full": list(MODEL_FEATURES)}
    for group, columns in FEATURE_GROUPS.items():
        sets[f"without_{group}"] = [c for c in MODEL_FEATURES if c not in columns]
    sets["queue_counts_only"] = list(QUEUE_COUNTS_ONLY)
    return sets


def split_feature_types(features: list[str]) -> tuple[list[str], list[str]]:
    return ([c for c in MODEL_CATEGORICAL if c in features], [c for c in MODEL_NUMERIC if c in features])


def build_model_features(snapshots: pd.DataFrame) -> pd.DataFrame:
    """Model inputs from snapshot columns known at the prediction time (index preserved)."""
    s = snapshots[MODEL_INPUT_COLUMNS]
    now = pd.to_datetime(s["prediction_timestamp"])
    to_slot = (pd.to_datetime(s["scheduled_appointment_time"]) - now).dt.total_seconds() / 60
    out = pd.DataFrame(index=s.index)
    for column in ["specialization", "doctor_id", "appointment_type", "doctor_availability"]:
        out[column] = s[column]
    out["patient_type"] = s["patient_type"].fillna(UNKNOWN)
    out["day_of_week"] = now.dt.day_name()
    for column in ["patients_ahead", "new_patient_count_ahead", "followup_count_ahead",
                   "report_review_count_ahead", "predicted_service_time_ahead",
                   "current_patient_remaining_time", "current_patient_elapsed_time",
                   "doctor_recent_avg_service_time", "doctor_recent_patient_count",
                   "break_time_remaining", "minutes_until_next_break", "emergency_queue_count",
                   "booked_ahead_upcoming"]:
        out[column] = s[column]
    out["naive_estimate"] = s["predicted_service_time_ahead"] + s["current_patient_remaining_time"]
    out["minutes_since_entry"] = (now - pd.to_datetime(s["queue_entry_time"])).dt.total_seconds() / 60
    out["minutes_to_slot"] = to_slot.clip(lower=0).fillna(0.0)    # 0 for walk-ins and late slots
    out["prediction_hour"] = now.dt.hour + now.dt.minute / 60
    return out[MODEL_FEATURES]


def check_provenance(provenance_path: str | Path, inputs: dict[str, str | Path]) -> None:
    """Raise ValueError if any input file changed since the Stage 2 table was built."""
    recorded = json.loads(Path(provenance_path).read_text(encoding="utf-8"))["inputs_sha256"]
    changed = [name for name, path in inputs.items() if recorded.get(name) != sha256(path)]
    if changed:
        raise ValueError(f"inputs changed since waiting_time_stage2.csv was built: {changed}; "
                         "re-run scripts/build_stage2_data.py")
