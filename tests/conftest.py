import copy
import json
from pathlib import Path

import pytest

from src.data.generator import generate, load_config, write
from src.features.stage2_features import build_stage2_data
from src.models.stage1.training import run_stage1
from src.models.stage2.training import run_stage2

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs" / "data_config.yaml"
MODEL_CONFIG = ROOT / "configs" / "model_config.yaml"


@pytest.fixture(scope="session")
def cfg():
    """Data config shortened to one month so tests stay fast."""
    config = load_config(CONFIG)
    config["period"]["end_date"] = "2026-01-31"
    return config


@pytest.fixture(scope="session")
def data_dir(cfg, tmp_path_factory):
    out = tmp_path_factory.mktemp("synthetic")
    write(generate(cfg), out)
    return out


@pytest.fixture(scope="session")
def small_model_cfg():
    """Model config with one tiny setting per model and 3 folds, so Stage 1 runs in seconds."""
    config = copy.deepcopy(load_config(MODEL_CONFIG))
    config["stage1"]["cv_folds"] = 3
    config["stage1"]["grids"] = {
        "linear_regression": {},
        "random_forest": {"n_estimators": [20], "min_samples_leaf": [30]},
        "lightgbm": {"n_estimators": [30]}, "xgboost": {"n_estimators": [30]},
        "catboost": {"iterations": [30]}, "mlp": {"hidden_layer_sizes": [[8]]}}
    stage2 = config["stage2"]
    stage2["cv_folds"], stage2["n_jobs"] = 3, 2
    stage2["grids"] = {
        "linear_regression": {}, "random_forest": {"n_estimators": [20], "min_samples_leaf": [30]},
        "lightgbm": {"n_estimators": [40]}, "xgboost": {"n_estimators": [40]},
        "catboost": {"iterations": [40]}, "mlp": {"hidden_layer_sizes": [[8]]}}
    stage2["intervals"]["quantile_model"]["n_estimators"] = 40
    # The one-month data has only 4 validation days, so bias is noisy; the real limit (2 minutes)
    # is exercised by the selection tests and the full run.
    stage2["acceptance"]["max_abs_bias"] = 10.0
    return config


@pytest.fixture(scope="session")
def stage1_run(data_dir, small_model_cfg, tmp_path_factory):
    """(artifacts directory, outcome) of one Stage 1 run on the small dataset."""
    out = tmp_path_factory.mktemp("artifacts")
    return out, run_stage1(data_dir, small_model_cfg, out, log=lambda _: None)


@pytest.fixture(scope="session")
def stage2_inputs(data_dir, stage1_run, small_model_cfg, tmp_path_factory):
    """Directory holding the processed Stage 2 table built from the small Stage 1 run."""
    artifacts, _ = stage1_run
    derived, provenance = build_stage2_data(
        data_dir, artifacts / "predictions" / "stage1_predictions.csv",
        artifacts / "models" / "stage1", small_model_cfg)
    out = tmp_path_factory.mktemp("processed")
    derived.to_csv(out / "waiting_time_stage2.csv", index=False, lineterminator="\n")
    (out / "waiting_time_stage2.provenance.json").write_text(json.dumps(provenance), encoding="utf-8")
    return out


@pytest.fixture(scope="session")
def stage2_run(data_dir, stage1_run, stage2_inputs, small_model_cfg, tmp_path_factory):
    """(artifacts directory, outcome) of one Stage 2 run on the small dataset."""
    artifacts, _ = stage1_run
    out = tmp_path_factory.mktemp("artifacts2")
    outcome = run_stage2(data_dir, stage2_inputs, artifacts / "predictions" / "stage1_predictions.csv",
                         artifacts / "models" / "stage1", small_model_cfg, out, log=lambda _: None)
    return out, outcome
