"""Re-derive Stage 1 predictions to prove they are out-of-fold (and train-only)."""

from __future__ import annotations

import json
from functools import partial
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from src.data.splitting import blocked_folds, split_dates
from src.features.stage1_features import FEATURES, TARGET, build_stage1_features
from src.models.stage1.candidates import make_model

ATOL = 1e-4


def verify_stage1_predictions(data_dir: str | Path, predictions: pd.DataFrame, model_dir: str | Path,
                              model_name: str, model_cfg: dict, folds: tuple[int, ...] = (0,)) -> list[str]:
    """Return problems found; empty means the file matches a fresh re-fit.

    Each chosen fold is re-predicted by a model fitted on the other training
    folds, and validation/test rows by the saved train-only model.
    """
    data = Path(data_dir)
    visits = pd.read_csv(data / "patient_visits.csv")
    records = pd.read_csv(data / "consultation_records.csv", usecols=["visit_id", TARGET])
    card = json.loads((Path(model_dir) / f"{model_name}.json").read_text(encoding="utf-8"))

    feats = build_stage1_features(visits)
    partition = split_dates(feats["date"], model_cfg["split"])
    feats["split"] = feats["date"].map(partition)
    feats["actual"] = feats["visit_id"].map(records.set_index("visit_id")[TARGET])
    fold_of_date = blocked_folds(feats.loc[feats["split"] == "train", "date"],
                                 model_cfg["stage1"]["cv_folds"])
    feats["fold"] = feats["date"].map(fold_of_date).fillna(-1).astype(int)
    filed = predictions.set_index("visit_id")["predicted_consultation_time"].reindex(feats["visit_id"])
    filed = filed.to_numpy()

    problems = []
    train = feats[(feats["split"] == "train") & feats["actual"].notna()]
    for fold in folds:
        make = partial(make_model, card["model"], card["hyperparameters"], card["seed"])
        model = make()
        fit_rows = train[train["fold"] != fold]
        model.fit(fit_rows[FEATURES], fit_rows["actual"].to_numpy())
        rows = (feats["fold"] == fold).to_numpy()
        fresh = np.asarray(model.predict(feats.loc[rows, FEATURES]), dtype=float)
        if not np.allclose(fresh, filed[rows], atol=ATOL):
            problems.append(f"fold {fold} predictions do not match a model fitted on the other folds")

    saved = joblib.load(Path(model_dir) / f"{model_name}.joblib")
    later = (feats["split"] != "train").to_numpy()
    if not np.allclose(np.asarray(saved.predict(feats.loc[later, FEATURES]), dtype=float),
                       filed[later], atol=ATOL):
        problems.append("validation/test predictions do not match the saved train-only model")
    return problems
