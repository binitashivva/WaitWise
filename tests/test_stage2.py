import shutil

import numpy as np
import pandas as pd
import pytest

from src.features.stage2_features import (FEATURE_GROUPS, MODEL_CATEGORICAL, MODEL_FEATURES,
                                          MODEL_INPUT_COLUMNS, MODEL_NUMERIC, ablation_sets,
                                          build_model_features, check_provenance)
from src.models.stage2.intervals import (ALL, apply_calibration, conformal_quantile,
                                         coverage_gates, display_window, fit_calibration,
                                         interval_table, order_bounds)
from src.models.stage2.training import (_intervals, load_stage2_frame, select_stage2)

ORDER = ["linear_regression", "random_forest", "lightgbm", "xgboost", "catboost", "mlp"]
ACCEPT = {"min_mae_improvement": 0.20, "max_abs_bias": 2.0, "simplicity_tolerance_mae": 0.25}
GROUPS = pd.MultiIndex.from_product([["Cardiology", "Oncology"], ["Online", "Walk-in"]])


# ---- features: nothing from after the snapshot ---------------------------------------------

def snapshot_rows() -> pd.DataFrame:
    base = {c: 0.0 for c in MODEL_INPUT_COLUMNS}
    base.update({"specialization": "Cardiology", "doctor_id": "D-CAR-01", "patient_type": "New",
                 "appointment_type": "Online", "doctor_availability": "Available",
                 "prediction_timestamp": "2026-01-05 10:00:00",
                 "queue_entry_time": "2026-01-05 09:50:00",
                 "scheduled_appointment_time": "2026-01-05 10:20:00",
                 "predicted_service_time_ahead": 25.0, "current_patient_remaining_time": 5.0,
                 "current_patient_elapsed_time": np.nan, "doctor_recent_avg_service_time": np.nan,
                 "minutes_until_next_break": np.nan})
    walk_in = {**base, "appointment_type": "Walk-in", "patient_type": None,
               "scheduled_appointment_time": None, "prediction_timestamp": "2026-01-06 14:30:00",
               "queue_entry_time": "2026-01-06 14:00:00"}
    return pd.DataFrame([base, walk_in])


def test_feature_values():
    f = build_model_features(snapshot_rows())
    assert f["minutes_since_entry"].tolist() == [10.0, 30.0]
    assert f["minutes_to_slot"].tolist() == [20.0, 0.0]            # walk-in has no slot
    assert f["naive_estimate"].tolist() == [30.0, 30.0]
    assert f["prediction_hour"].tolist() == [10.0, 14.5]
    assert f["day_of_week"].tolist() == ["Monday", "Tuesday"]
    assert f["patient_type"].tolist() == ["New", "Unknown"]
    assert list(f.columns) == MODEL_FEATURES


def test_slot_in_the_past_counts_as_zero():
    rows = snapshot_rows().assign(prediction_timestamp="2026-01-05 10:45:00")
    assert build_model_features(rows)["minutes_to_slot"].iloc[0] == 0.0


def test_features_read_only_the_listed_snapshot_columns_and_ignore_outcomes():
    rows = snapshot_rows()
    extra = rows.assign(actual_waiting_time=123.0, actual_consultation_start="2030-01-01 00:00:00",
                        visit_id="V1", prediction_id="S1", visit_ids_ahead="V2;V3",
                        current_patient_visit_id="V9")
    changed = extra.assign(actual_waiting_time=-5.0, actual_consultation_start="1999-01-01 00:00:00")
    pd.testing.assert_frame_equal(build_model_features(rows), build_model_features(extra))
    pd.testing.assert_frame_equal(build_model_features(extra), build_model_features(changed))


def test_feature_list_has_no_outcomes_identifiers_or_raw_timestamps():
    forbidden = {"prediction_id", "visit_id", "actual_waiting_time", "actual_consultation_start",
                 "visit_ids_ahead", "current_patient_visit_id", "prediction_timestamp",
                 "queue_entry_time", "scheduled_appointment_time"}
    assert not forbidden & set(MODEL_FEATURES)
    assert set(MODEL_FEATURES) == set(MODEL_CATEGORICAL) | set(MODEL_NUMERIC)
    assert len(set(MODEL_FEATURES)) == len(MODEL_FEATURES)


def test_ablation_sets_remove_exactly_one_group_each():
    sets = ablation_sets()
    assert sets["full"] == MODEL_FEATURES
    for group, columns in FEATURE_GROUPS.items():
        assert set(MODEL_FEATURES) - set(sets[f"without_{group}"]) == set(columns)
    assert set(sets["queue_counts_only"]) < set(MODEL_FEATURES)
    assert not set(sets["queue_counts_only"]) & set(FEATURE_GROUPS["stage1_derived"])
    assert len(sets) == 2 + len(FEATURE_GROUPS)


# ---- selection rule ---------------------------------------------------------------------------

def result(mae, bias=0.0, group=None):
    return {"mae": mae, "bias": bias,
            "group_mae": pd.Series(group if group is not None else [mae] * 4, index=GROUPS)}


BASELINE = result(30.0, group=[30.0, 30.0, 30.0, 30.0])


def test_simplest_model_within_tolerance_wins():
    results = {"linear_regression": result(15.1), "lightgbm": result(15.0), "xgboost": result(14.9),
               "catboost": result(15.1), "random_forest": result(15.6), "mlp": result(15.0)}
    winner, gates = select_stage2(results, BASELINE, ACCEPT, ORDER)
    assert winner == "linear_regression"            # 15.1 <= 14.9 + 0.25
    assert all(g["passes"] for g in gates.values())


def test_a_better_model_wins_when_simpler_ones_are_too_far_behind():
    results = {"linear_regression": result(17.0), "lightgbm": result(14.9), "xgboost": result(15.0)}
    assert select_stage2(results, BASELINE, ACCEPT, ORDER)[0] == "lightgbm"


def test_each_gate_can_exclude_a_model():
    results = {
        "linear_regression": result(25.0),                                            # under 20% better
        "random_forest": result(15.0, group=[10.0, 10.0, 10.0, 31.0]),               # one group worse
        "lightgbm": result(15.0, bias=2.5),                                           # too biased
        "xgboost": result(24.0),                                                      # exactly 20%
    }
    winner, gates = select_stage2(results, BASELINE, ACCEPT, ORDER)
    assert winner == "xgboost" and not gates["linear_regression"]["passes"]
    assert gates["random_forest"]["groups_worse_than_baseline"] == 1
    assert not gates["lightgbm"]["passes"]
    assert select_stage2({"linear_regression": result(29.0)}, BASELINE, ACCEPT, ORDER)[0] is None


# ---- conformal intervals --------------------------------------------------------------------------

def test_conformal_quantile_picks_the_right_order_statistic():
    scores = np.arange(1.0, 100.0)                  # n = 99; ceil(100 * 0.8) = 80th smallest
    assert conformal_quantile(scores, 0.2) == 80.0
    assert conformal_quantile(np.array([3.0, 1.0]), 0.2) == 3.0       # tiny n is capped
    with pytest.raises(ValueError):
        conformal_quantile(np.array([]), 0.2)


def test_cqr_reaches_nominal_coverage_per_group_on_exchangeable_data():
    rng = np.random.default_rng(0)
    n = 40_000
    groups = rng.choice(["Online", "Walk-in"], n)
    scale = np.where(groups == "Online", 5.0, 40.0)
    actual = rng.exponential(scale)
    lower, upper = np.zeros(n) + 0.5 * scale, np.zeros(n) + 1.2 * scale       # miscalibrated bounds
    half = n // 2
    offsets = fit_calibration(lower[:half], upper[:half], actual[:half], groups[:half], 0.2)
    new_lower, new_upper = apply_calibration(lower[half:], upper[half:], groups[half:], offsets)
    inside = (actual[half:] >= new_lower) & (actual[half:] <= new_upper)
    for group in ("Online", "Walk-in"):
        assert inside[groups[half:] == group].mean() == pytest.approx(0.8, abs=0.015)
    assert ALL in offsets and set(offsets) == {ALL, "Online", "Walk-in"}


def test_calibration_handles_crossing_and_unseen_groups():
    lower, upper = order_bounds(np.array([5.0, 9.0]), np.array([8.0, 2.0]))
    assert lower.tolist() == [5.0, 2.0] and upper.tolist() == [8.0, 9.0]
    shrunk = apply_calibration(np.array([10.0]), np.array([12.0]), np.array(["X"]), {ALL: -5.0})
    assert shrunk[0][0] <= shrunk[1][0]                                   # never inverted
    widened = apply_calibration(np.array([10.0]), np.array([12.0]), np.array(["X"]), {ALL: 3.0})
    assert (widened[0][0], widened[1][0]) == (7.0, 15.0)


# ---- display rule ----------------------------------------------------------------------------------

def test_display_window_rules():
    point = np.array([40.0, 0.0, 3.0, 22.0, 12.0])
    lower = np.array([33.0, -4.0, 2.0, 23.0, 11.0])
    upper = np.array([47.0, 6.0, 4.0, 24.0, 13.0])
    low, high = display_window(point, lower, upper)
    assert low.tolist() == [30.0, 0.0, 0.0, 20.0, 10.0]          # down to 5, never below 0
    assert high.tolist() == [50.0, 10.0, 10.0, 30.0, 20.0]       # up to 5, at least 10 wide


def test_display_window_always_contains_the_point_and_is_valid():
    rng = np.random.default_rng(1)
    point = rng.uniform(-5, 200, 5000)
    lower = point - rng.uniform(-10, 40, 5000)
    upper = point + rng.uniform(-10, 60, 5000)
    low, high = display_window(point, lower, upper)
    assert (low >= 0).all() and (high - low >= 10).all()
    assert (low <= np.maximum(point, 0)).all() and (np.maximum(point, 0) <= high).all()
    assert (low % 5 == 0).all() and (high % 5 == 0).all()


def test_interval_table_and_gates():
    frame = pd.DataFrame({"split": ["test"] * 10, "specialization": ["Cardiology"] * 10,
                          "appointment_type": ["Online"] * 5 + ["Walk-in"] * 5,
                          "actual_waiting_time": np.arange(10.0)})
    table = interval_table(frame, {"calibrated": (np.zeros(10), np.full(10, 7.5))}, 0.2)
    overall = table[(table["group"] == "all")].iloc[0]
    assert overall["coverage"] == 0.8 and overall["mean_width"] == 7.5
    gates = coverage_gates(table, "calibrated", "test", 0.8, 0.03, 0.05)
    assert gates["overall_ok"] and not gates["per_type_ok"]       # online 1.0, walk-in 0.6


# ---- provenance -------------------------------------------------------------------------------------

def test_provenance_detects_changed_inputs(stage2_inputs, tmp_path):
    source = tmp_path / "input.csv"
    source.write_text("a\n1\n")
    from src.features.stage2_features import sha256
    record = tmp_path / "provenance.json"
    record.write_text('{"inputs_sha256": {"input.csv": "%s"}}' % sha256(source))
    check_provenance(record, {"input.csv": source})
    source.write_text("a\n2\n")
    with pytest.raises(ValueError, match="changed"):
        check_provenance(record, {"input.csv": source})


# ---- end to end on the small dataset ---------------------------------------------------------------------

def test_every_snapshot_of_a_visit_stays_in_one_partition_and_fold(data_dir, stage1_run,
                                                                   stage2_inputs, small_model_cfg):
    artifacts, _ = stage1_run
    frame = load_stage2_frame(data_dir, stage2_inputs, artifacts / "predictions" / "stage1_predictions.csv",
                              artifacts / "models" / "stage1", small_model_cfg)[0]
    assert frame.groupby("visit_id")["split"].nunique().max() == 1
    assert frame.groupby("visit_id")["fold"].nunique().max() == 1
    order = ["train", "validation", "test"]
    days = frame.groupby("split")["date"].agg(["min", "max"]).loc[order]
    assert days["max"].iloc[0] < days["min"].iloc[1] and days["max"].iloc[1] < days["min"].iloc[2]
    assert (frame.loc[frame["split"] != "train", "fold"] == -1).all()
    assert set(frame.loc[frame["split"] == "train", "fold"]) == {0, 1, 2}


def test_stage2_run_end_to_end(stage2_run, data_dir):
    artifacts, outcome = stage2_run
    comparison = outcome["comparison"]
    assert comparison["model"].tolist() == ["baseline", *ORDER]
    assert comparison.loc[comparison["model"] == "mlp", "experimental"].item()
    assert comparison[["val_mae", "test_mae"]].notna().all().all()
    winner = outcome["winner"]
    assert winner in ORDER, comparison.drop(columns=["params"]).round(3).to_string()
    assert comparison.loc[comparison["model"] == winner, "val_mae_improvement"].item() >= 0.20

    ablation = outcome["ablation"]
    assert ablation["variant"].tolist() == list(ablation_sets())
    assert ablation.loc[ablation["variant"] == "full", "val_mae_change"].item() == 0
    lgbm = comparison.loc[comparison["model"] == "lightgbm", "val_mae"].item()
    assert ablation.loc[ablation["variant"] == "full", "val_mae"].item() == pytest.approx(lgbm)

    for name in ["stage2_comparison", "stage2_metrics", "stage2_tuning", "stage2_ablation",
                 "stage2_intervals", "stage2_weekly_error"]:
        assert (artifacts / "evaluation" / f"{name}.csv").exists(), name
    for name in [f"{winner}.joblib", f"{winner}.json", "intervals.joblib"]:
        assert (artifacts / "models" / "stage2" / name).exists(), name


def test_prediction_file_has_only_validation_and_test_with_valid_windows(stage2_run):
    artifacts, _ = stage2_run
    p = pd.read_csv(artifacts / "predictions" / "stage2_predictions.csv")
    assert set(p["split"]) == {"validation", "test"}
    assert (p["point_minutes"] >= 0).all()
    assert (p["display_lower"] >= 0).all() and (p["display_upper"] - p["display_lower"] >= 10).all()
    assert (p["display_lower"] <= p["point_minutes"]).all() and (p["point_minutes"] <= p["display_upper"]).all()
    assert (p["interval_lower"] <= p["interval_upper"]).all()


def test_calibrated_intervals_reach_nominal_coverage_on_the_calibration_partition(stage2_run):
    table = stage2_run[1]["interval_table"]
    on_validation = table[(table["interval"] == "calibrated") & (table["split"] == "validation")]
    for group in ("all", "Online", "Walk-in"):
        coverage = on_validation.loc[on_validation["group"] == group, "coverage"].item()
        assert coverage == pytest.approx(0.8, abs=0.03), group
    shown = table[(table["interval"] == "displayed") & (table["group"] == "all")]
    calibrated = table[(table["interval"] == "calibrated") & (table["group"] == "all")]
    assert (shown["coverage"].to_numpy() >= calibrated["coverage"].to_numpy() - 1e-9).all()


def test_calibration_never_sees_the_test_partition(data_dir, stage1_run, stage2_inputs, small_model_cfg):
    artifacts, _ = stage1_run
    frame = load_stage2_frame(data_dir, stage2_inputs, artifacts / "predictions" / "stage1_predictions.csv",
                              artifacts / "models" / "stage1", small_model_cfg)[0]
    train, validation, test = (frame[frame["split"] == s].reset_index(drop=True)
                               for s in ("train", "validation", "test"))
    point = {"validation": np.zeros(len(validation)), "test": np.zeros(len(test))}
    cfg = small_model_cfg["stage2"]
    first = _intervals(train, validation, test, point, cfg, 42, 2, lambda _: None)
    corrupted = test.assign(actual_waiting_time=test["actual_waiting_time"] + 1000.0)
    second = _intervals(train, validation, corrupted, point, cfg, 42, 2, lambda _: None)
    assert first["offsets"] == second["offsets"]
    np.testing.assert_array_equal(first["calibrated"]["validation"][0], second["calibrated"]["validation"][0])
    np.testing.assert_array_equal(first["calibrated"]["test"][0], second["calibrated"]["test"][0])
