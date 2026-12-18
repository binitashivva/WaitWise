from pathlib import Path

import pytest

from src.data.generator import generate, load_config, write
from src.data.validation import read, validate

CONFIG = Path(__file__).resolve().parents[1] / "configs" / "data_config.yaml"


@pytest.fixture(scope="module")
def cfg():
    config = load_config(CONFIG)
    config["period"]["end_date"] = "2026-01-31"
    return config


@pytest.fixture(scope="module")
def data_dir(cfg, tmp_path_factory):
    out = tmp_path_factory.mktemp("synthetic")
    write(generate(cfg), out)
    return out


def test_generated_data_passes_validation(cfg, data_dir):
    assert validate(read(data_dir), cfg).failures == []


def test_same_seed_gives_identical_files(cfg, data_dir, tmp_path):
    write(generate(cfg), tmp_path)
    for path in data_dir.glob("*.csv"):
        assert path.read_bytes() == (tmp_path / path.name).read_bytes(), path.name


@pytest.mark.parametrize("table, column, value, message", [
    ("waiting_time_training", "actual_waiting_time", 9999.0, "start - reference"),
    ("waiting_time_training", "predicted_service_time_ahead", 10.0, "must stay empty"),
    ("waiting_time_training", "booked_ahead_upcoming", 99, "differs from the bookings"),
    ("consultation_records", "actual_consultation_time", 500.0, "differs from end - start"),
    ("patient_visits", "visit_status", "Unknown", "unexpected visit_status"),
    ("queue_events", "event_type", None, "unexpected empty value"),
])
def test_validator_catches_corruption(cfg, data_dir, table, column, value, message):
    frames = read(data_dir)
    frames[table].loc[0, column] = value
    failures = validate(frames, cfg).failures
    assert any(message in failure for failure in failures), failures
