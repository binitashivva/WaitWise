"""The registry accepts the final models and refuses anything that does not belong together.

Every tampering test works on a temporary copy; artifacts/final/ is never written.
"""

from __future__ import annotations

import json
import shutil

import joblib
import pandas as pd
import pytest

from src.features.stage2_features import sha256
from src.services.model_registry import ModelRegistry, ModelRegistryError
from tests.service_support import ARTIFACTS, DATA, needs_models

pytestmark = needs_models


def real_hashes():
    return {path.name: sha256(path) for path in sorted((ARTIFACTS / "models").rglob("*.*"))}


@pytest.fixture(scope="module", autouse=True)
def real_files_stay_untouched():
    before = real_hashes()
    yield
    assert real_hashes() == before


@pytest.fixture
def copy(tmp_path):
    shutil.copytree(ARTIFACTS / "models", tmp_path / "models")
    return tmp_path


def edit_record(root, stage, name, change):
    path = root / "models" / stage / f"{name}.json"
    card = json.loads(path.read_text(encoding="utf-8"))
    change(card)
    path.write_text(json.dumps(card, indent=2), encoding="utf-8")


def refused(root, match):
    with pytest.raises(ModelRegistryError, match=match):
        ModelRegistry(artifacts_dir=root)


def test_unchanged_copy_loads(copy):
    registry = ModelRegistry(artifacts_dir=copy)
    assert all(len(v["sha256"]) == 8 for v in registry.model_versions.values())


@pytest.mark.parametrize("name", ["stage1/linear_regression.joblib", "stage1/linear_regression.json",
                                  "stage2/random_forest.joblib", "stage2/random_forest.json",
                                  "stage2/intervals.joblib"])
def test_missing_file_is_refused(copy, name):
    (copy / "models" / name).unlink()
    refused(copy, "missing model files")


def test_stage1_from_another_run_is_refused(copy):
    edit_record(copy, "stage1", "linear_regression", lambda card: card.update(seed=7))
    refused(copy, "different training runs")


def test_library_versions_differing_between_stages_are_refused(copy):
    edit_record(copy, "stage2", "random_forest",
                lambda card: card["libraries"].update(numpy="0.0.1"))
    refused(copy, "different library versions")


def test_library_versions_differing_from_installed_are_refused(copy):
    for stage, name in (("stage1", "linear_regression"), ("stage2", "random_forest")):
        edit_record(copy, stage, name, lambda card: card["libraries"].update(numpy="0.0.1"))
    refused(copy, "library versions differ")


def test_intervals_from_another_run_are_refused(copy):
    path = copy / "models" / "stage2" / "intervals.joblib"
    intervals = joblib.load(path)
    intervals["offsets"] = {**intervals["offsets"], "__all__": 99.0}
    joblib.dump(intervals, path)
    refused(copy, "different run")


def test_corrupt_model_file_is_refused(copy):
    (copy / "models" / "stage2" / "random_forest.joblib").write_bytes(b"not a model")
    refused(copy, "cannot load")


def test_fallback_averages_and_doctors_use_training_days_only(tmp_path):
    """Changing every later-day record and adding a later-only doctor changes nothing."""
    original = ModelRegistry()
    visits = pd.read_csv(DATA / "patient_visits.csv")
    records = pd.read_csv(DATA / "consultation_records.csv")
    last_day = visits["appointment_date"].max()
    visits.loc[visits["appointment_date"] == last_day, "doctor_id"] = "D-NEW-99"
    records.loc[records["consultation_start_time"].str[:10] == last_day,
                "actual_consultation_time"] = 10_000.0
    visits.to_csv(tmp_path / "patient_visits.csv", index=False)
    records.to_csv(tmp_path / "consultation_records.csv", index=False)

    changed = ModelRegistry(data_dir=tmp_path)
    pd.testing.assert_frame_equal(changed.baseline.means, original.baseline.means)
    assert changed.known_doctor_ids == original.known_doctor_ids
    assert "D-NEW-99" not in changed.known_doctor_ids
