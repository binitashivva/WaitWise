import copy
from pathlib import Path

import pytest

from src.data.generator import generate, load_config, write
from src.models.stage1.training import run_stage1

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
    return config


@pytest.fixture(scope="session")
def stage1_run(data_dir, small_model_cfg, tmp_path_factory):
    """(artifacts directory, outcome) of one Stage 1 run on the small dataset."""
    out = tmp_path_factory.mktemp("artifacts")
    return out, run_stage1(data_dir, small_model_cfg, out, log=lambda _: None)
