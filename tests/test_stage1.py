import copy
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.data.generator import load_config
from src.data.splitting import blocked_folds
from src.features.stage1_features import (CATEGORICAL, FEATURES, NUMERIC,
                                          REQUIRED_VISIT_COLUMNS, build_stage1_features)
from src.models.baseline import QueueBaseline
from src.models.stage1.candidates import NAMES, make_model
from src.models.stage1.training import (expand_grid, fit_reference, out_of_fold,
                                        predict_reference, run_stage1, select_model)

MODEL_CONFIG = Path(__file__).resolve().parents[1] / "configs" / "model_config.yaml"
ACCEPTANCE = {"max_abs_bias": 0.1, "simplicity_tolerance_mae": 0.05}
ORDER = ["linear_regression", "random_forest", "lightgbm", "xgboost", "catboost", "mlp"]


# ---- features: nothing from the consultation itself ---------------------------------

def visits_frame() -> pd.DataFrame:
    return pd.DataFrame({
        "visit_id": ["V1", "V2", "V3"],
        "specialization": ["Cardiology", "Oncology", "Gynecology"],
        "doctor_id": ["D-CAR-01", "D-ONC-01", "D-GYN-02"],
        "patient_type": ["New", None, "Follow-up"],
        "appointment_type": ["Online", "Walk-in", "Online"],
        "appointment_date": ["2026-01-05", "2026-01-05", "2026-01-06"],
        "appointment_time": ["2026-01-05 10:30:00", None, "2026-01-06 15:15:00"],
        "queue_entry_time": ["2026-01-05 10:22:00", "2026-01-05 09:45:00", "2026-01-06 15:10:00"],
    })


def test_features_use_slot_for_online_and_queue_entry_for_walk_in():
    out = build_stage1_features(visits_frame())
    assert out["reference_hour"].tolist() == [10.5, 9.75, 15.25]
    assert out["day_of_week"].tolist() == ["Monday", "Monday", "Tuesday"]
    assert out["patient_type"].tolist() == ["New", "Unknown", "Follow-up"]
    assert out["specialty_type"].iloc[1] == "Oncology|Unknown"


def test_features_depend_only_on_the_visit_table():
    full = visits_frame().assign(consultation_start_time="2026-01-05 23:00:00",
                                 actual_consultation_time=99.0)
    pd.testing.assert_frame_equal(build_stage1_features(full),
                                  build_stage1_features(visits_frame()[REQUIRED_VISIT_COLUMNS]))


def test_feature_list_has_no_outcomes_or_identifiers():
    forbidden = {"visit_id", "patient_id", "consultation_id", "actual_consultation_time",
                 "consultation_start_time", "consultation_end_time", "time_of_day", "date"}
    assert not forbidden & set(FEATURES)
    assert set(FEATURES) == set(CATEGORICAL) | set(NUMERIC)


def test_a_visit_without_any_reference_time_is_rejected():
    broken = visits_frame()
    broken.loc[0, "appointment_time"] = None
    with pytest.raises(ValueError):
        build_stage1_features(broken)


# ---- folds and out-of-fold predictions ----------------------------------------------

def test_blocked_folds_are_contiguous_and_cover_every_day():
    days = pd.Series(pd.date_range("2026-01-01", periods=23).strftime("%Y-%m-%d"))
    folds = blocked_folds(pd.concat([days, days]), 5)
    sequence = [folds[d] for d in days]
    assert sequence == sorted(sequence) and set(sequence) == {0, 1, 2, 3, 4}
    with pytest.raises(ValueError):
        blocked_folds(days.head(3), 5)


class Recorder:
    """Stand-in model that remembers which rows it was trained on."""
    trained_on: list[set] = []

    def fit(self, X, y):
        self.seen = set(X["reference_hour"])
        Recorder.trained_on.append(self.seen)
        self.mean = float(np.mean(y))

    def predict(self, X):
        assert not self.seen & set(X["reference_hour"]), "predicted rows the model trained on"
        return np.full(len(X), self.mean)


def test_out_of_fold_never_predicts_rows_it_trained_on():
    n = 40
    X = pd.DataFrame({col: ["a"] * n for col in CATEGORICAL})
    X["reference_hour"] = np.arange(n, dtype=float)
    folds = np.repeat(np.arange(4), 10)
    Recorder.trained_on = []
    result = out_of_fold(Recorder, X, np.arange(n, dtype=float), folds, X, folds)
    assert len(Recorder.trained_on) == 4 and all(len(s) == 30 for s in Recorder.trained_on)
    # Fold 0 rows are predicted by the mean of rows 10..39 only.
    assert result[0] == pytest.approx(np.arange(10, 40).mean())


def test_out_of_fold_rejects_rows_outside_every_fold():
    X = pd.DataFrame({col: ["a"] * 4 for col in CATEGORICAL}).assign(reference_hour=range(4))
    pool = X.assign(reference_hour=range(100, 104))
    with pytest.raises(ValueError):          # fold 2 has no training data to predict it
        out_of_fold(Recorder, X, np.arange(4.0), np.array([0, 0, 1, 1]), pool, np.array([0, 1, 2, 2]))


# ---- selection rule ------------------------------------------------------------------

def result(mae, bias=0.0):
    return {"mae": mae, "bias": bias}


def test_picks_simplest_model_within_tolerance_of_the_best():
    results = {"linear_regression": result(2.90), "random_forest": result(2.88),
               "lightgbm": result(2.86), "xgboost": result(2.87),
               "catboost": result(2.85), "mlp": result(2.99)}
    winner, passes = select_model(results, 3.0, ACCEPTANCE, ORDER)
    assert winner == "linear_regression" and all(passes.values())   # 2.90 <= 2.85 + 0.05


def test_a_better_model_wins_when_simpler_ones_are_too_far_behind():
    results = {"linear_regression": result(2.95), "random_forest": result(2.93),
               "lightgbm": result(2.80), "xgboost": result(2.81), "catboost": result(2.82),
               "mlp": result(2.90)}
    assert select_model(results, 3.0, ACCEPTANCE, ORDER)[0] == "lightgbm"


def test_models_worse_than_the_reference_or_too_biased_are_excluded():
    results = {"linear_regression": result(3.10), "random_forest": result(2.80, bias=0.2),
               "lightgbm": result(2.95, bias=-0.1)}
    winner, passes = select_model(results, 3.0, ACCEPTANCE, ORDER)
    assert winner == "lightgbm"
    assert passes == {"linear_regression": False, "random_forest": False, "lightgbm": True}
    assert select_model({"linear_regression": result(3.5)}, 3.0, ACCEPTANCE, ORDER)[0] is None


def test_expand_grid():
    assert expand_grid({}) == [{}]
    assert expand_grid({"a": [1, 2], "b": [3]}) == [{"a": 1, "b": 3}, {"a": 2, "b": 3}]


# ---- reference and models -------------------------------------------------------------

def test_reference_matches_the_step_4_baseline_means():
    rng = np.random.default_rng(0)
    frame = pd.DataFrame({
        "specialization": rng.choice(["Cardiology", "Oncology"], 200),
        "patient_type": rng.choice(["New", "Follow-up", "Report review", "Unknown"], 200),
        "actual": rng.uniform(5, 30, 200)})
    reference = fit_reference(frame)
    records = frame.assign(patient_type=frame["patient_type"].replace("Unknown", None),
                           actual_consultation_time=frame["actual"])
    means = QueueBaseline().fit(records).means
    for (spec, kind), value in reference["by_type"].items():
        assert value == pytest.approx(means.loc[spec, kind])
    unknown = pd.DataFrame({"specialization": ["Oncology"], "patient_type": ["Unknown"]})
    assert predict_reference(reference, unknown)[0] == pytest.approx(means.loc["Oncology", "overall"])


@pytest.mark.parametrize("name", NAMES)
def test_every_candidate_fits_and_predicts_finite_values(name):
    rng = np.random.default_rng(1)
    n = 300
    X = pd.DataFrame({
        "specialization": rng.choice(["Cardiology", "Oncology"], n),
        "doctor_id": rng.choice(["D1", "D2", "D3"], n),
        "patient_type": rng.choice(["New", "Follow-up", "Unknown"], n),
        "appointment_type": rng.choice(["Online", "Walk-in"], n),
        "day_of_week": rng.choice(["Monday", "Tuesday"], n),
        "reference_hour": rng.uniform(9, 16, n)})
    X["specialty_type"] = X["specialization"] + "|" + X["patient_type"]
    y = 10 + 5 * (X["patient_type"] == "New").to_numpy() + rng.normal(0, 1, n)
    small = {"linear_regression": {}, "random_forest": {"n_estimators": 20},
             "lightgbm": {"n_estimators": 20}, "xgboost": {"n_estimators": 20},
             "catboost": {"iterations": 20}, "mlp": {"hidden_layer_sizes": [8]}}[name]
    model = make_model(name, small, seed=0)
    model.fit(X[FEATURES], y)
    new_doctor = X.head(5).assign(doctor_id="D-NEW")           # unseen category must not crash
    prediction = np.asarray(model.predict(new_doctor[FEATURES]), dtype=float)
    assert prediction.shape == (5,) and np.isfinite(prediction).all()


# ---- end to end on a small dataset -----------------------------------------------------

def test_pipeline_end_to_end_on_a_month_of_data(data_dir, tmp_path):
    cfg = load_config(MODEL_CONFIG)
    cfg = copy.deepcopy(cfg)
    cfg["stage1"]["cv_folds"] = 3
    cfg["stage1"]["grids"] = {
        "linear_regression": {}, "random_forest": {"n_estimators": [20], "min_samples_leaf": [30]},
        "lightgbm": {"n_estimators": [30]}, "xgboost": {"n_estimators": [30]},
        "catboost": {"iterations": [30]}, "mlp": {"hidden_layer_sizes": [[8]]}}
    outcome = run_stage1(data_dir, cfg, tmp_path, log=lambda _: None)

    table = outcome["comparison"]
    assert table["model"].tolist() == ["reference", *ORDER]
    assert table.loc[table["model"] == "mlp", "experimental"].item()
    assert table[["val_mae", "test_mae"]].notna().all().all()
    assert outcome["winner"] in ORDER                       # the rule should pass at least one

    winner = outcome["winner"]
    predictions = pd.read_csv(tmp_path / "predictions" / "stage1_predictions.csv")
    visits = pd.read_csv(data_dir / "patient_visits.csv")
    assert predictions["visit_id"].tolist() == visits["visit_id"].tolist()   # every visit
    assert predictions["predicted_consultation_time"].notna().all()
    train = predictions[predictions["split"] == "train"]
    assert set(train["fold"]) == {0, 1, 2} and (predictions.loc[predictions["split"] != "train", "fold"] == -1).all()
    card = json.loads((tmp_path / "models" / "stage1" / f"{winner}.json").read_text())
    assert card["feature_schema"]["categorical"] == CATEGORICAL
    assert (tmp_path / "models" / "stage1" / f"{winner}.joblib").exists()
