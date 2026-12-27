import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path

import joblib
import pandas as pd
import pytest
import yaml

from src.data.generator import load_config
from src.features.stage2_features import DERIVED
from src.models.final_training import (FinalTrainingError, Stage1OutputMissing,
                                       train_final_stage1, train_final_stage2)

ROOT = Path(__file__).resolve().parents[1]
FINAL_CONFIG = ROOT / "configs" / "final_model_config.yaml"
RECORDS = ROOT / "artifacts" / "models"


def quiet(_):
    pass


@pytest.fixture(scope="module")
def small_cfg():
    """The real final config, shrunk so it runs in seconds on one month of data."""
    cfg = copy.deepcopy(load_config(FINAL_CONFIG))
    cfg["stage1"]["cv_folds"] = cfg["stage2"]["cv_folds"] = 3
    cfg["stage2"]["n_jobs"] = 2
    cfg["stage2"]["grids"]["random_forest"]["n_estimators"] = [20]
    cfg["stage2"]["intervals"]["quantile_model"]["n_estimators"] = 40
    # One month leaves only a few validation/test days, so these limits are noisy there. The real
    # limits are in the config and in the full run; the gate logic has its own tests.
    cfg["stage1"]["acceptance"]["max_abs_bias"] = 1.0
    cfg["stage2"]["acceptance"]["max_abs_bias"] = 10.0
    cfg["stage2"]["intervals"]["coverage_tolerance_overall"] = 0.15
    cfg["stage2"]["intervals"]["coverage_tolerance_per_type"] = 0.20
    return cfg


@pytest.fixture(scope="module")
def stage1_out(data_dir, small_cfg, tmp_path_factory):
    out = tmp_path_factory.mktemp("final_stage1")
    return out, train_final_stage1(data_dir, small_cfg, out, log=quiet)


@pytest.fixture(scope="module")
def stage2_out(data_dir, small_cfg, stage1_out):
    out = stage1_out[0]
    return out, train_final_stage2(data_dir, small_cfg, out, log=quiet)


# ---- the config is the selected settings -------------------------------------------------------

@pytest.mark.skipif(not (RECORDS / "stage2" / "random_forest.json").exists(),
                    reason="model records are git-ignored and not present")
def test_config_matches_the_model_records():
    cfg = load_config(FINAL_CONFIG)
    one = json.loads((RECORDS / "stage1" / "linear_regression.json").read_text())
    two = json.loads((RECORDS / "stage2" / "random_forest.json").read_text())
    assert cfg["stage1"]["seed"] == one["seed"] and cfg["stage2"]["seed"] == two["seed"]
    assert cfg["stage1"]["grids"] == {"linear_regression": one["hyperparameters"]}
    forest = cfg["stage2"]["grids"]["random_forest"]
    assert {k: v[0] for k, v in forest.items()} == two["hyperparameters"]
    assert all(len(v) == 1 for v in forest.values())            # exactly one setting
    assert cfg["stage2"]["acceptance"] == two["acceptance"]
    assert cfg["stage2"]["intervals"]["nominal_coverage"] == two["intervals"]["nominal_coverage"]
    assert cfg["stage2"]["display"] == two["intervals"]["display_rule"]
    provenance = two["stage1_provenance"]
    assert cfg["split"] == provenance["split"]
    assert cfg["stage1"]["cv_folds"] == cfg["stage2"]["cv_folds"] == provenance["cv_folds"]
    assert two["feature_schema"]["numeric"] and one["feature_schema"]["categorical"]


def test_config_trains_only_the_selected_models():
    cfg = load_config(FINAL_CONFIG)
    assert cfg["stage1"]["simplicity_order"] == ["linear_regression"]
    assert cfg["stage2"]["simplicity_order"] == ["random_forest"]
    assert set(cfg["stage1"]["grids"]) == {"linear_regression"}
    assert set(cfg["stage2"]["grids"]) == {"random_forest"}


# ---- Stage 1 ------------------------------------------------------------------------------------

def test_stage1_saves_only_linear_regression_under_the_output_directory(data_dir, stage1_out):
    out, result = stage1_out
    assert sorted(p.name for p in (out / "models" / "stage1").iterdir()) == [
        "linear_regression.joblib", "linear_regression.json"]
    predictions = pd.read_csv(out / "predictions" / "stage1_predictions.csv")
    visits = pd.read_csv(data_dir / "patient_visits.csv")
    assert predictions["visit_id"].tolist() == visits["visit_id"].tolist()
    train = predictions[predictions["split"] == "train"]
    assert set(train["fold"]) == {0, 1, 2} and (predictions.loc[predictions["split"] != "train", "fold"] == -1).all()
    comparison = pd.read_csv(out / "evaluation" / "stage1_comparison.csv")
    assert comparison["model"].tolist() == ["reference", "linear_regression"]
    assert result["sample"]["predicted_minutes"] > 0


def test_stage1_model_reloads_and_predicts(stage1_out):
    out, _ = stage1_out
    model = joblib.load(out / "models" / "stage1" / "linear_regression.joblib")
    row = pd.DataFrame([{"specialization": "Cardiology", "doctor_id": "D-CAR-01",
                         "patient_type": "New", "appointment_type": "Online",
                         "day_of_week": "Monday", "specialty_type": "Cardiology|New",
                         "reference_hour": 10.0}])
    assert 5 < float(model.predict(row)[0]) < 30


# ---- Stage 2 ------------------------------------------------------------------------------------

def test_stage2_stops_clearly_when_stage1_output_is_missing(data_dir, small_cfg, tmp_path):
    with pytest.raises(Stage1OutputMissing, match="train_final_stage1.py"):
        train_final_stage2(data_dir, small_cfg, tmp_path, log=quiet)
    assert list(tmp_path.iterdir()) == []                       # nothing was written


def test_stage2_writes_its_input_table_and_only_the_selected_models(stage2_out, data_dir):
    out, result = stage2_out
    table = pd.read_csv(out / "stage2_input" / "waiting_time_stage2.csv", low_memory=False)
    source = pd.read_csv(data_dir / "waiting_time_training.csv", low_memory=False)
    assert table[DERIVED].notna().all().all() and source[DERIVED].isna().all().all()
    assert table.drop(columns=DERIVED).equals(source.drop(columns=DERIVED))
    assert (out / "stage2_input" / "waiting_time_stage2.provenance.json").exists()
    assert sorted(p.name for p in (out / "models" / "stage2").iterdir()) == [
        "intervals.joblib", "random_forest.joblib", "random_forest.json"]
    card = json.loads((out / "models" / "stage2" / "random_forest.json").read_text())
    assert card["hyperparameters"] == {"n_estimators": 20, "min_samples_leaf": 20, "max_features": 0.5}
    assert card["intervals"]["gates_passed"]


def test_stage2_saved_models_reproduce_their_predictions(stage2_out):
    _, result = stage2_out
    sample = result["sample"]                                   # the reload check already compared 200 rows
    assert sample["displayed"][0] <= sample["point_minutes"] <= sample["displayed"][1]
    assert sample["displayed"][1] - sample["displayed"][0] >= 10
    assert set(result["offsets"]) == {"__all__", "Online", "Walk-in"}


@pytest.mark.parametrize("change, message", [
    (lambda c: c["stage2"]["acceptance"].update(min_mae_improvement=0.99), "acceptance check failed"),
    (lambda c: c["stage2"]["intervals"].update(coverage_tolerance_overall=0.0,
                                               coverage_tolerance_per_type=0.0),
     "interval coverage gates failed"),
])
def test_failed_gates_stop_the_script_and_save_no_models(data_dir, small_cfg, stage1_out,
                                                         tmp_path, change, message):
    work = tmp_path / "final"                                   # Stage 1 output only
    shutil.copytree(stage1_out[0] / "models" / "stage1", work / "models" / "stage1")
    (work / "predictions").mkdir()
    shutil.copy(stage1_out[0] / "predictions" / "stage1_predictions.csv", work / "predictions")
    cfg = copy.deepcopy(small_cfg)
    change(cfg)
    with pytest.raises(FinalTrainingError, match=message):
        train_final_stage2(data_dir, cfg, work, log=quiet)
    assert not (work / "models" / "stage2").exists()
    assert not (work / "predictions" / "stage2_predictions.csv").exists()


# ---- the scripts --------------------------------------------------------------------------------

def run_script(name, *args):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / name), *map(str, args)],
                          capture_output=True, text=True, cwd=ROOT)


def test_scripts_end_to_end(data_dir, small_cfg, tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(yaml.safe_dump(small_cfg), encoding="utf-8")
    out = tmp_path / "final"
    common = ["--config", config, "--data-dir", data_dir, "--out-dir", out]

    early = run_script("train_final_stage2.py", *common)         # Stage 1 has not been run yet
    assert early.returncode == 1 and "train_final_stage1.py" in early.stdout

    one = run_script("train_final_stage1.py", *common)
    assert one.returncode == 0, one.stdout + one.stderr
    two = run_script("train_final_stage2.py", *common)
    assert two.returncode == 0, two.stdout + two.stderr
    assert "sample prediction" in two.stdout
    assert (out / "models" / "stage2" / "random_forest.joblib").exists()
