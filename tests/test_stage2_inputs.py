import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from src.data.stage2_validation import validate_stage2
from src.features.stage2_features import (DERIVED, attach_stage1_predictions, build_stage2_data,
                                          check_stage1_predictions)
from src.models.stage1.verify import verify_stage1_predictions

ROOT = Path(__file__).resolve().parents[1]


# ---- the derivation itself -------------------------------------------------------------

PREDICTIONS = pd.DataFrame({"visit_id": ["A", "B", "C", "D"],
                            "predicted_consultation_time": [10.0, 12.5, 8.0, 15.0]})


def snapshots(**rows) -> pd.DataFrame:
    """One snapshot per keyword: name=(visit_ids_ahead, current visit, elapsed)."""
    data = [{"visit_ids_ahead": ids, "current_patient_visit_id": cur,
             "current_patient_elapsed_time": elapsed, "actual_waiting_time": 99.0,
             "predicted_service_time_ahead": np.nan, "current_patient_remaining_time": np.nan}
            for ids, cur, elapsed in rows.values()]
    return pd.DataFrame(data, index=list(rows))


def derive(**rows) -> pd.DataFrame:
    return attach_stage1_predictions(snapshots(**rows), PREDICTIONS)


def test_empty_queue_and_no_ongoing_patient_give_zero():
    out = derive(empty=(None, None, None))
    assert out[DERIVED].iloc[0].tolist() == [0.0, 0.0]


def test_waiting_patients_are_summed_and_the_ongoing_one_is_separate():
    out = derive(a=("A;B;C", "D", 4.0))
    assert out["predicted_service_time_ahead"].iloc[0] == pytest.approx(10 + 12.5 + 8)
    assert out["current_patient_remaining_time"].iloc[0] == pytest.approx(15 - 4)


def test_an_overrunning_consultation_has_zero_remaining_time():
    assert derive(late=("A", "A", 30.0))["current_patient_remaining_time"].iloc[0] == 0.0


def test_an_ongoing_emergency_has_no_current_patient():
    out = derive(emergency=("B", None, None))      # emergency count lives elsewhere
    assert out["current_patient_remaining_time"].iloc[0] == 0.0
    assert out["predicted_service_time_ahead"].iloc[0] == 12.5


def test_other_columns_are_untouched():
    source = snapshots(a=("A;B", "C", 2.0))
    out = attach_stage1_predictions(source, PREDICTIONS)
    pd.testing.assert_frame_equal(out.drop(columns=DERIVED), source.reset_index(drop=True).drop(columns=DERIVED))


def test_missing_predictions_or_prefilled_columns_are_rejected():
    with pytest.raises(ValueError, match="no Stage 1 prediction"):
        derive(a=("A;ZZZ", None, None))
    with pytest.raises(ValueError, match="no Stage 1 prediction"):
        derive(a=(None, "ZZZ", 1.0))
    filled = snapshots(a=("A", None, None)).assign(predicted_service_time_ahead=1.0)
    with pytest.raises(ValueError, match="must be empty"):
        attach_stage1_predictions(filled, PREDICTIONS)


def test_derivation_ignores_targets():
    a = derive(a=("A;B", "C", 2.0))
    changed = snapshots(a=("A;B", "C", 2.0)).assign(actual_waiting_time=-5.0)
    b = attach_stage1_predictions(changed, PREDICTIONS)
    assert a[DERIVED].equals(b[DERIVED])


# ---- build on the small dataset ------------------------------------------------------------

@pytest.fixture(scope="module")
def built(data_dir, stage1_run, small_model_cfg):
    artifacts, _ = stage1_run
    predictions_path = artifacts / "predictions" / "stage1_predictions.csv"
    model_dir = artifacts / "models" / "stage1"
    derived, provenance = build_stage2_data(data_dir, predictions_path, model_dir, small_model_cfg)
    return {
        "derived": derived, "provenance": provenance, "model_dir": model_dir,
        "predictions_path": predictions_path, "predictions": pd.read_csv(predictions_path),
        "source": pd.read_csv(data_dir / "waiting_time_training.csv", low_memory=False),
        "visits": pd.read_csv(data_dir / "patient_visits.csv"),
        "records": pd.read_csv(data_dir / "consultation_records.csv"),
    }


def validate(built, **override):
    parts = {**built, **override}
    return validate_stage2(parts["source"], parts["derived"], parts["visits"], parts["records"],
                           parts["predictions"], built["cfg"])


@pytest.fixture(scope="module", autouse=True)
def _cfg(built, small_model_cfg):
    built["cfg"] = small_model_cfg


def test_built_table_passes_validation(built):
    report = validate(built)
    assert report.failures == []
    assert built["provenance"]["rows"] == len(built["source"])
    assert set(built["provenance"]["inputs_sha256"]) >= {"waiting_time_training.csv",
                                                         "stage1_predictions.csv"}


def test_output_ignores_actual_durations_and_targets(data_dir, built, stage1_run, small_model_cfg,
                                                     tmp_path):
    """Corrupt every actual outcome on disk: the derived columns must not move."""
    copy = tmp_path / "synthetic"
    shutil.copytree(data_dir, copy)
    records = pd.read_csv(copy / "consultation_records.csv")
    records["actual_consultation_time"] = 1.0
    records.to_csv(copy / "consultation_records.csv", index=False)
    source = pd.read_csv(copy / "waiting_time_training.csv", low_memory=False)
    source["actual_waiting_time"] = 0.0
    source["actual_consultation_start"] = "2000-01-01 00:00:00"
    source.to_csv(copy / "waiting_time_training.csv", index=False)

    artifacts, _ = stage1_run
    derived, _ = build_stage2_data(copy, built["predictions_path"], built["model_dir"], small_model_cfg)
    assert derived[DERIVED].equals(built["derived"][DERIVED])


def test_the_two_derived_columns_are_the_only_change(built):
    assert built["derived"].drop(columns=DERIVED).equals(built["source"].drop(columns=DERIVED))
    assert built["source"][DERIVED].isna().all().all()


@pytest.mark.parametrize("tamper, message", [
    (lambda d: d.assign(predicted_service_time_ahead=d["predicted_service_time_ahead"] + 1),
     "recomputed sum"),
    (lambda d: d.assign(current_patient_remaining_time=d["current_patient_remaining_time"] + 1),
     "recomputed value"),
    (lambda d: d.assign(actual_waiting_time=d["actual_waiting_time"] + 1), "other than the two"),
    (lambda d: d.assign(predicted_service_time_ahead=-1.0), "non-negative"),
])
def test_validator_catches_tampered_output(built, tamper, message):
    failures = validate(built, derived=tamper(built["derived"].copy())).failures
    assert any(message in f for f in failures), failures


def test_validator_catches_a_future_visit_listed_ahead(built):
    """A visit registered after the snapshot must not appear in its queue."""
    source, visits = built["source"], built["visits"]
    for row in source.index[source["appointment_type"] == "Walk-in"]:
        day = source.at[row, "prediction_timestamp"][:10]
        later = visits[(visits["appointment_date"] == day)
                       & (visits["doctor_id"] == source.at[row, "doctor_id"])
                       & (visits["registration_time"] > source.at[row, "prediction_timestamp"])
                       & visits["visit_id"].isin(built["predictions"]["visit_id"])]
        if len(later):
            break
    else:
        pytest.skip("no snapshot with a later registration in this data")
    leaky = source.copy()
    leaky.loc[row, "visit_ids_ahead"] = ";".join(
        [x for x in [source.at[row, "visit_ids_ahead"]] if isinstance(x, str)] + [later["visit_id"].iloc[0]])
    derived = attach_stage1_predictions(leaky, built["predictions"])
    failures = validate(built, source=leaky, derived=derived).failures
    assert any("registered after" in f for f in failures), failures


def test_validator_catches_a_prediction_from_another_partition(built):
    source, visits, predictions = built["source"], built["visits"], built["predictions"]
    train_row = source.index[source["visit_id"].map(predictions.set_index("visit_id")["split"]) == "train"][0]
    outsider = predictions.loc[predictions["split"] == "test", "visit_id"].iloc[0]
    leaky = source.copy()
    leaky.loc[train_row, "visit_ids_ahead"] = outsider
    derived = attach_stage1_predictions(leaky, predictions)
    failures = validate(built, source=leaky, derived=derived).failures
    assert any("another partition" in f or "another day" in f for f in failures), failures


# ---- predictions file checks ----------------------------------------------------------------

def test_prediction_file_must_match_visits_split_and_folds(built, small_model_cfg):
    visits, good = built["visits"], built["predictions"]
    folds = small_model_cfg["stage1"]["cv_folds"]
    check_stage1_predictions(visits, good, small_model_cfg["split"], folds)    # accepted

    def rejected(bad, message):
        with pytest.raises(ValueError, match=message):
            check_stage1_predictions(visits, bad, small_model_cfg["split"], folds)

    rejected(good.iloc[1:], "cover exactly")
    rejected(good.assign(predicted_consultation_time=-1.0), "non-negative")
    rejected(good.assign(split=np.where(good["split"] == "test", "train", good["split"])), "split column")
    rejected(good.assign(fold=-1), "fold column")
    rejected(good.assign(fold=np.where(good["fold"] >= 0, (good["fold"] + 1) % folds, -1)), "fold column")
    rejected(pd.concat([good, good.head(1)]), "duplicate")


def test_refit_confirms_predictions_are_out_of_fold(data_dir, built, small_model_cfg):
    name = built["provenance"]["stage1_model"]
    args = (data_dir, built["predictions"], built["model_dir"], name, small_model_cfg)
    assert verify_stage1_predictions(*args, folds=(0, 1, 2)) == []

    good = built["predictions"]
    in_fold = good.index[good["fold"] == 0][0]
    bad = good.copy()
    bad.loc[in_fold, "predicted_consultation_time"] += 1.0
    assert any("fold 0" in p for p in verify_stage1_predictions(
        data_dir, bad, built["model_dir"], name, small_model_cfg))

    outside = good.index[good["split"] == "test"][0]
    bad = good.copy()
    bad.loc[outside, "predicted_consultation_time"] += 1.0
    assert any("train-only" in p for p in verify_stage1_predictions(
        data_dir, bad, built["model_dir"], name, small_model_cfg))


# ---- command-line scripts -------------------------------------------------------------------

def test_scripts_build_and_validate(data_dir, built, small_model_cfg, tmp_path):
    config = tmp_path / "model_config.yaml"
    config.write_text(yaml.safe_dump(small_model_cfg), encoding="utf-8")
    out = tmp_path / "processed"
    build = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_stage2_data.py"), "--config", str(config),
         "--data-dir", str(data_dir), "--predictions", str(built["predictions_path"]),
         "--model-dir", str(built["model_dir"]), "--out-dir", str(out)],
        capture_output=True, text=True, cwd=ROOT)
    assert build.returncode == 0, build.stderr
    assert (out / "waiting_time_stage2.provenance.json").exists()
    check = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "validate_data.py"), "--stage2", "--verify-oof",
         "--data-dir", str(data_dir), "--model-config", str(config), "--processed-dir", str(out),
         "--predictions", str(built["predictions_path"]), "--model-dir", str(built["model_dir"])],
        capture_output=True, text=True, cwd=ROOT)
    assert check.returncode == 0, check.stdout + check.stderr
