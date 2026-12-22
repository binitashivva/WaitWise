from pathlib import Path

import pytest

from src.data.generator import generate, load_config, write

CONFIG = Path(__file__).resolve().parents[1] / "configs" / "data_config.yaml"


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
