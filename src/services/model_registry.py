"""Load the final models once and refuse anything that does not belong together (spec 7.2).

Construction fails with ModelRegistryError if a file is missing or unreadable, the two stages
come from different runs, or the saved library versions differ from the installed ones.
The fallback averages and the list of known doctors are built from the training days only.
"""

from __future__ import annotations

import json
from importlib import metadata
from pathlib import Path

import joblib
import pandas as pd

from src.data.generator import load_config
from src.data.splitting import split_dates
from src.features.stage1_features import CATEGORICAL, NUMERIC
from src.features.stage2_features import MODEL_CATEGORICAL, MODEL_NUMERIC, sha256
from src.models.baseline import QueueBaseline
from src.models.final_training import STAGE1_MODEL, STAGE2_MODEL

ROOT = Path(__file__).resolve().parents[2]


class ModelRegistryError(RuntimeError):
    """The saved models cannot be used; the message says why."""


class ModelRegistry:
    def __init__(self, artifacts_dir: str | Path = ROOT / "artifacts" / "final",
                 data_dir: str | Path = ROOT / "data" / "synthetic",
                 config_path: str | Path = ROOT / "configs" / "final_model_config.yaml",
                 app_config_path: str | Path = ROOT / "configs" / "app_config.yaml"):
        models = Path(artifacts_dir) / "models"
        files = {
            "stage1_record": models / "stage1" / f"{STAGE1_MODEL}.json",
            "stage1": models / "stage1" / f"{STAGE1_MODEL}.joblib",
            "stage2_record": models / "stage2" / f"{STAGE2_MODEL}.json",
            "stage2": models / "stage2" / f"{STAGE2_MODEL}.joblib",
            "intervals": models / "stage2" / "intervals.joblib",
        }
        missing = [str(path) for path in files.values() if not path.is_file()]
        if missing:
            raise ModelRegistryError(f"missing model files: {missing}; run "
                                     "scripts/train_final_stage1.py and train_final_stage2.py")
        card1 = self._read_record(files["stage1_record"])
        card2 = self._read_record(files["stage2_record"])

        # Checked before unpickling: a model saved with other versions may load wrongly.
        self._check_libraries(card1, card2)
        try:
            recorded = card2["stage1_provenance"]["inputs_sha256"][files["stage1_record"].name]
            split = card2["stage1_provenance"]["split"]
            self.offsets = card2["intervals"]["offsets_minutes"]
            display = card2["intervals"]["display_rule"]
            self.display_step = display["step_minutes"]
            self.display_min_width = display["min_width_minutes"]
            schemas = [(card1, CATEGORICAL, NUMERIC), (card2, MODEL_CATEGORICAL, MODEL_NUMERIC)]
            same_schema = all(card["feature_schema"] == {"categorical": cat, "numeric": num}
                              for card, cat, num in schemas)
            created = card1["created"], card2["created"]
        except (KeyError, TypeError) as exc:
            raise ModelRegistryError(f"a model record lacks an expected entry: {exc!r}") from exc
        if recorded != sha256(files["stage1_record"]):
            raise ModelRegistryError("Stage 1 and Stage 2 come from different training runs: the "
                                     "Stage 1 record does not match the hash Stage 2 was built from")
        if not same_schema:
            raise ModelRegistryError("the models' feature lists differ from the code's")

        try:
            self.stage1_model = joblib.load(files["stage1"])
            self.stage2_model = joblib.load(files["stage2"])
            self.intervals = joblib.load(files["intervals"])
            interval_offsets = self.intervals["offsets"]
            self.intervals["lower"], self.intervals["upper"]
        except Exception as exc:
            raise ModelRegistryError(f"cannot load a model file: {exc!r}") from exc
        if interval_offsets != self.offsets:
            raise ModelRegistryError("intervals.joblib comes from a different run: its offsets "
                                     "differ from the Stage 2 record")
        # Speed only: starting worker threads costs more than predicting one doctor's queue.
        self.stage2_model.set_params(model__n_jobs=1)

        self.model_versions = {
            "stage1": {"name": STAGE1_MODEL, "created": created[0],
                       "sha256": sha256(files["stage1"])[:8]},
            "stage2": {"name": STAGE2_MODEL, "created": created[1],
                       "sha256": sha256(files["stage2"])[:8]},
            "intervals": {"name": "intervals", "created": created[1],
                          "sha256": sha256(files["intervals"])[:8]},
        }
        self.libraries = dict(card2["libraries"])
        self.fallback_min_width = load_config(app_config_path)["fallback"]["min_width_minutes"]
        self.baseline, self.known_doctor_ids = self._training_data(Path(data_dir),
                                                                   config_path, split)

    @staticmethod
    def _read_record(path: Path) -> dict:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ModelRegistryError(f"cannot read {path}: {exc}") from exc

    @staticmethod
    def _check_libraries(card1: dict, card2: dict) -> None:
        saved1, saved2 = card1.get("libraries"), card2.get("libraries")
        if not saved1 or not saved2:
            raise ModelRegistryError("a model record has no library versions")
        if saved1 != saved2:
            raise ModelRegistryError("Stage 1 and Stage 2 were saved with different library "
                                     f"versions: {saved1} and {saved2}")
        differing = []
        for name, version in saved1.items():
            try:
                installed = metadata.version(name)
            except metadata.PackageNotFoundError:
                installed = "not installed"
            if installed != version:
                differing.append(f"{name}: saved {version}, installed {installed}")
        if differing:
            raise ModelRegistryError(f"library versions differ ({'; '.join(differing)}); "
                                     "use the versions pinned in requirements.txt")

    @staticmethod
    def _training_data(data_dir: Path, config_path, split: dict) -> tuple[QueueBaseline, set]:
        if load_config(config_path)["split"] != split:
            raise ModelRegistryError("the split in the config differs from the one the models "
                                     "were trained with")
        try:
            visits = pd.read_csv(data_dir / "patient_visits.csv")
            records = pd.read_csv(data_dir / "consultation_records.csv")
        except (OSError, ValueError) as exc:
            raise ModelRegistryError(f"cannot read the training data: {exc}") from exc
        partition = split_dates(visits["appointment_date"], split)
        training_visits = visits[visits["appointment_date"].map(partition) == "train"]
        training_records = records[records["consultation_start_time"].str[:10].map(partition)
                                   == "train"]
        return QueueBaseline().fit(training_records), set(training_visits["doctor_id"])
