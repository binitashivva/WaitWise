"""Leakage and consistency checks for the Stage 2 snapshot table (build step 6)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.data.validation import TOLERANCE, Report, gap, times
from src.features.stage2_features import DERIVED, PREDICTION, check_stage1_predictions


def _listed(source: pd.DataFrame) -> pd.DataFrame:
    """One row per (snapshot, visit listed ahead)."""
    ahead = source["visit_ids_ahead"].dropna().str.split(";").explode()
    return pd.DataFrame({"row": ahead.index, "other": ahead.to_numpy()})


def validate_stage2(source: pd.DataFrame, derived: pd.DataFrame, visits: pd.DataFrame,
                    records: pd.DataFrame, predictions: pd.DataFrame, model_cfg: dict) -> Report:
    report = Report()

    # 1. The predictions belong to this data and split.
    try:
        check_stage1_predictions(visits, predictions, model_cfg["split"],
                                 model_cfg["stage1"]["cv_folds"])
        report.check(True, "")
    except ValueError as problem:
        report.check(False, f"stage1 predictions: {problem}")
        return report

    # 2. Only the two derived columns differ from the source.
    report.check(list(derived.columns) == list(source.columns), "column order changed")
    report.check(source[DERIVED].isna().all().all(), "source snapshots already had derived values")
    report.check(derived.drop(columns=DERIVED).equals(source.drop(columns=DERIVED)),
                 "columns other than the two derived ones changed")
    for column in DERIVED:
        values = derived[column]
        report.check(values.notna().all() and (values >= 0).all(),
                     f"{column}: must be present and non-negative")
    if report.failures:
        return report

    lookup = predictions.set_index("visit_id")
    pred = lookup[PREDICTION]

    # 3. Independent recomputation (plain loops, different code path).
    table = dict(zip(pred.index, pred.to_numpy()))
    total = [0.0 if pd.isna(ids) else sum(table[i] for i in ids.split(";"))
             for ids in source["visit_ids_ahead"]]
    report.check(np.allclose(derived["predicted_service_time_ahead"], total, atol=TOLERANCE),
                 "predicted_service_time_ahead differs from the recomputed sum")
    remaining = [0.0 if pd.isna(v) else max(table[v] - e, 0.0) for v, e in
                 zip(source["current_patient_visit_id"], source["current_patient_elapsed_time"])]
    report.check(np.allclose(derived["current_patient_remaining_time"], remaining, atol=TOLERANCE),
                 "current_patient_remaining_time differs from the recomputed value")

    # 4. Partition integrity: every prediction used was made for this snapshot's
    #    partition, and training-day ones are out-of-fold.
    snap_split = source["visit_id"].map(lookup["split"])
    snap_date = source["visit_id"].map(visits.set_index("visit_id")["appointment_date"])
    listed = _listed(source)
    current = source[["current_patient_visit_id"]].dropna().rename(
        columns={"current_patient_visit_id": "other"}).reset_index(names="row")
    used = pd.concat([listed, current], ignore_index=True)
    used["split"] = used["other"].map(lookup["split"])
    used["fold"] = used["other"].map(lookup["fold"])
    used["date"] = used["other"].map(visits.set_index("visit_id")["appointment_date"])
    report.check(bool((used["split"] == used["row"].map(snap_split)).all()),
                 "a snapshot uses a prediction from another partition")
    report.check(bool((used["date"] == used["row"].map(snap_date)).all()),
                 "a snapshot uses a visit from another day")
    in_train = used["split"] == "train"
    report.check(bool((used.loc[in_train, "fold"] >= 0).all())
                 and bool((used.loc[~in_train, "fold"] == -1).all()),
                 "training-day predictions must be out-of-fold; others fold -1")

    # 5. Information available at the snapshot time.
    now = times(source["prediction_timestamp"])
    registered = times(listed["other"].map(visits.set_index("visit_id")["registration_time"]))
    report.check(bool((registered.to_numpy() <= now.loc[listed["row"]].to_numpy()).all()),
                 "a visit listed ahead was registered after the snapshot time")
    started = times(source["current_patient_visit_id"].map(
        records.set_index("visit_id")["consultation_start_time"]))
    ended = times(source["current_patient_visit_id"].map(
        records.set_index("visit_id")["consultation_end_time"]))
    ongoing = source["current_patient_visit_id"].notna()
    report.check(bool(((started <= now) & (now < ended))[ongoing].all()),
                 "the ongoing patient was not in consultation at the snapshot time")
    report.check(bool(((gap(now, started) - source["current_patient_elapsed_time"]).abs()
                       <= TOLERANCE)[ongoing].all()),
                 "elapsed time differs from the consultation start")

    # Diagnostic only (uses actual durations, so it is never stored or used to build data).
    actual = records.set_index("visit_id")["actual_consultation_time"]
    done = listed.assign(guess=listed["other"].map(pred), actual=listed["other"].map(actual))
    by_row = done.groupby("row").agg(guess=("guess", "sum"), actual=("actual", "sum"),
                                     missing=("actual", lambda x: x.isna().any()))
    complete = by_row[~by_row["missing"]]
    report.notes.append(
        f"{by_row['missing'].mean():.1%} of snapshots list a visit that is never seen; "
        f"where all are seen, summed prediction vs summed actual: "
        f"MAE {(complete['guess'] - complete['actual']).abs().mean():.2f}, "
        f"bias {(complete['guess'] - complete['actual']).mean():+.2f} min")
    return report
