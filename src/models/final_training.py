"""Train only the selected models (linear regression, random forest, interval models).

This reuses the code behind the approved runs (feature building, out-of-fold predictions,
selection gates, interval calibration, saving), but trains just the chosen models with the
settings pinned in configs/final_model_config.yaml. Everything is written under one
output directory (normally artifacts/final/). Models use the training days only.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

import joblib
import numpy as np
import pandas as pd

from src.data.splitting import PARTITIONS
from src.evaluation.metrics import regression_metrics
from src.evaluation.reports import ACTUAL
from src.features.stage1_features import FEATURES, build_stage1_features
from src.features.stage2_features import MODEL_FEATURES, build_stage2_data, split_feature_types
from src.models.baseline import QueueBaseline
from src.models.stage1.candidates import make_model
from src.models.stage1.training import expand_grid, out_of_fold, run_stage1
from src.models.stage2.intervals import apply_calibration, display_window, order_bounds
from src.models.stage2.training import (PROVENANCE_FILE, _intervals, _save, clipped, group_mae,
                                        load_stage2_frame, select_stage2)

STAGE1_MODEL = "linear_regression"
STAGE2_MODEL = "random_forest"
CHECK_ROWS = 200          # rows used to confirm a saved model gives the same predictions


class FinalTrainingError(RuntimeError):
    """A step failed; the message says what to do. Nothing is saved as final."""


class Stage1OutputMissing(FinalTrainingError):
    pass


def _same(a, b, name: str) -> None:
    if not np.allclose(np.asarray(a, float), np.asarray(b, float), rtol=0, atol=1e-6):
        raise FinalTrainingError(f"reloaded {name} does not reproduce the saved predictions")


# ---- Stage 1: linear regression ----------------------------------------------------------

def train_final_stage1(data_dir: str | Path, cfg: dict, out_dir: str | Path,
                       log: Callable[[str], None] = print) -> dict:
    """Train linear regression and save it, its record and the Stage 1 predictions
    (out-of-fold for training days, trained-on-train model for validation and test)."""
    out = Path(out_dir)
    result = run_stage1(data_dir, cfg, out, log)       # config lists only linear regression
    if result["winner"] != STAGE1_MODEL:
        raise FinalTrainingError(
            "Stage 1 linear regression did not pass its acceptance check "
            "(validation MAE no worse than the specialty x type means, |bias| within the limit). "
            "No model was saved as final.")
    row = result["comparison"].set_index("model").loc[STAGE1_MODEL]
    sample = _reload_check_stage1(Path(data_dir), out)
    return {"val_mae": float(row["val_mae"]), "test_mae": float(row["test_mae"]),
            "cv_mae": float(row["cv_mae_train"]), "sample": sample}


def _reload_check_stage1(data_dir: Path, out: Path) -> dict:
    """Load the saved model again and compare it with the saved predictions file."""
    model = joblib.load(out / "models" / "stage1" / f"{STAGE1_MODEL}.joblib")
    saved = pd.read_csv(out / "predictions" / "stage1_predictions.csv").set_index("visit_id")
    feats = build_stage1_features(pd.read_csv(data_dir / "patient_visits.csv"))
    rows = feats[feats["visit_id"].map(saved["split"]) != "train"].head(CHECK_ROWS)
    predicted = model.predict(rows[FEATURES])
    _same(predicted, saved.loc[rows["visit_id"], "predicted_consultation_time"], "Stage 1 model")
    first = rows.iloc[0]
    return {"visit_id": first["visit_id"], "specialization": first["specialization"],
            "patient_type": first["patient_type"], "predicted_minutes": float(predicted[0])}


# ---- Stage 2: random forest + interval models ---------------------------------------------

def train_final_stage2(data_dir: str | Path, cfg: dict, out_dir: str | Path,
                       log: Callable[[str], None] = print) -> dict:
    """Build the Stage 2 inputs from the Stage 1 output in `out_dir`, then train the random
    forest and the interval models. Models are saved only if both gates pass."""
    data_dir, out = Path(data_dir), Path(out_dir)
    stage1_predictions = out / "predictions" / "stage1_predictions.csv"
    stage1_models = out / "models" / "stage1"
    if not stage1_predictions.exists() or not stage1_models.is_dir() or not list(stage1_models.glob("*.json")):
        raise Stage1OutputMissing(
            f"Stage 1 output not found in {out}. Run scripts/train_final_stage1.py first.")

    # 1. Stage 2 input table: Stage 1 predictions only, never actual durations.
    inputs = out / "stage2_input"
    inputs.mkdir(parents=True, exist_ok=True)
    derived, provenance = build_stage2_data(data_dir, stage1_predictions, stage1_models, cfg)
    derived.to_csv(inputs / "waiting_time_stage2.csv", index=False, lineterminator="\n")
    (inputs / PROVENANCE_FILE).write_text(json.dumps(provenance, indent=2), encoding="utf-8")
    log(f"Stage 2 input table: {len(derived):,} rows -> {inputs}")

    # 2. Load it (this re-checks that the inputs match the provenance record).
    frame, table, visits, records, partition = load_stage2_frame(
        data_dir, inputs, stage1_predictions, stage1_models, cfg)
    train, validation, test = (frame[frame["split"] == p].reset_index(drop=True) for p in PARTITIONS)
    s2, seed = cfg["stage2"], cfg["stage2"]["seed"]
    folds, y_train = train["fold"].to_numpy(), train[ACTUAL].to_numpy()

    # 3. Random forest with the pinned settings; out-of-fold CV on the training days.
    (params,) = expand_grid(s2["grids"][STAGE2_MODEL])         # exactly one setting
    cat, num = split_feature_types(MODEL_FEATURES)
    make = lambda: make_model(STAGE2_MODEL, params, seed, cat, num, impute=True,   # noqa: E731
                              n_jobs=s2["n_jobs"])
    oof = out_of_fold(make, train, y_train, folds, train, folds, features=MODEL_FEATURES)
    cv_mae = float(np.abs(clipped(oof) - y_train).mean())
    model = make()
    model.fit(train[MODEL_FEATURES], y_train)
    point = {"validation": clipped(model.predict(validation[MODEL_FEATURES])),
             "test": clipped(model.predict(test[MODEL_FEATURES]))}

    # 4. Acceptance gates on validation, against the step 4 baseline (training data only).
    records["split"] = records["consultation_start_time"].str[:10].map(partition)
    baseline = QueueBaseline().fit(records[records["split"] == "train"])
    baseline_all = baseline.predict(table, visits).to_numpy()
    baseline_val = baseline_all[(frame["split"] == "validation").to_numpy()]

    def score(rows: pd.DataFrame, predicted) -> dict:
        return {**regression_metrics(rows[ACTUAL], pd.Series(predicted, index=rows.index)),
                "group_mae": group_mae(rows, predicted)}

    selected, gates = select_stage2({STAGE2_MODEL: score(validation, point["validation"])},
                                    score(validation, baseline_val), s2["acceptance"],
                                    s2["simplicity_order"])
    # 5. Interval models, calibrated on validation; coverage is checked on test.
    intervals = _intervals(train, validation, test, point, s2, seed, s2["n_jobs"], log)

    problems = []
    if selected is None:
        g = gates[STAGE2_MODEL]
        problems.append(f"acceptance check failed: improvement over the baseline "
                        f"{g['mae_improvement']:.1%}, groups worse than baseline "
                        f"{g['groups_worse_than_baseline']}, validation bias "
                        f"{score(validation, point['validation'])['bias']:+.2f} min")
    if not intervals["gates"]["passes"]:
        g = intervals["gates"]
        problems.append(f"interval coverage gates failed: test coverage {g['overall_coverage']:.3f} "
                        f"overall, {g['per_type_coverage']} per appointment type")
    if problems:
        raise FinalTrainingError("; ".join(problems) + ". No models were saved as final.")

    # 6. Both gates passed: save, then reload and check.
    val, tst = (regression_metrics(rows[ACTUAL], pd.Series(point[name]))
                for name, rows in (("validation", validation), ("test", test)))
    comparison = pd.DataFrame([{
        "model": STAGE2_MODEL, "cv_mae_train": cv_mae, "val_mae": val["mae"],
        "val_rmse": val["rmse"], "val_bias": val["bias"], "test_mae": tst["mae"],
        "test_rmse": tst["rmse"], "test_bias": tst["bias"], "test_r2": tst["r2"]}])
    scored = pd.concat([validation, test], ignore_index=True)
    _save(out, STAGE2_MODEL, model, {"params": params, "cv_mae": cv_mae}, train, comparison,
          intervals, scored, point, s2, inputs / PROVENANCE_FILE)
    sample = _reload_check_stage2(out, test, s2)
    return {"val_mae": val["mae"], "test_mae": tst["mae"], "cv_mae": cv_mae,
            "offsets": intervals["offsets"], "coverage": intervals["gates"], "sample": sample}


def _reload_check_stage2(out: Path, test: pd.DataFrame, s2: dict) -> dict:
    """Load the saved models again; they must reproduce the saved prediction file."""
    forest = joblib.load(out / "models" / "stage2" / f"{STAGE2_MODEL}.joblib")
    intervals = joblib.load(out / "models" / "stage2" / "intervals.joblib")
    rows = test.head(CHECK_ROWS)
    features = rows[MODEL_FEATURES]
    point = clipped(forest.predict(features))
    lower, upper = order_bounds(intervals["lower"].predict(features), intervals["upper"].predict(features))
    lower, upper = apply_calibration(lower, upper, rows["appointment_type"].to_numpy(),
                                     intervals["offsets"])
    shown = display_window(point, lower, upper, step=s2["display"]["step_minutes"],
                           min_width=s2["display"]["min_width_minutes"])
    saved = pd.read_csv(out / "predictions" / "stage2_predictions.csv").set_index("prediction_id")
    saved = saved.loc[rows["prediction_id"]]
    for name, values in {"point_minutes": point, "interval_lower": lower, "interval_upper": upper,
                         "display_lower": shown[0], "display_upper": shown[1]}.items():
        _same(values, saved[name], f"Stage 2 {name}")
    return {"prediction_id": rows["prediction_id"].iloc[0],
            "appointment_type": rows["appointment_type"].iloc[0],
            "point_minutes": float(point[0]), "interval": (float(lower[0]), float(upper[0])),
            "displayed": (float(shown[0][0]), float(shown[1][0]))}
