"""Stage 1 training: tuning, out-of-fold predictions, model selection."""

from __future__ import annotations

import itertools
import json
from datetime import date
from functools import partial
from importlib.metadata import version
from pathlib import Path
from typing import Callable

import joblib
import numpy as np
import pandas as pd

from src.data.splitting import PARTITIONS, blocked_folds, split_dates
from src.evaluation.metrics import regression_metrics
from src.evaluation.reports import stage1_metric_table
from src.features.stage1_features import (CATEGORICAL, FEATURES, NUMERIC, TARGET,
                                          UNKNOWN, build_stage1_features)
from src.models.stage1.candidates import make_model


def expand_grid(grid: dict) -> list[dict]:
    if not grid:
        return [{}]
    return [dict(zip(grid, combo)) for combo in itertools.product(*grid.values())]


def out_of_fold(make: Callable, X_fit: pd.DataFrame, y_fit: np.ndarray, folds_fit: np.ndarray,
                X_pred: pd.DataFrame, folds_pred: np.ndarray,
                features: list[str] = FEATURES) -> np.ndarray:
    """Predict each fold's rows with a model fitted only on the other folds."""
    result = np.full(len(X_pred), np.nan)
    for fold in np.unique(folds_fit):
        model = make()
        keep = folds_fit != fold
        model.fit(X_fit.loc[keep, features], y_fit[keep])
        rows = folds_pred == fold
        result[rows] = model.predict(X_pred.loc[rows, features])
    if np.isnan(result).any():
        raise ValueError("some rows belong to no fold")
    return result


def fit_reference(train: pd.DataFrame) -> dict:
    """Specialty x patient-type training means (same numbers as QueueBaseline.means)."""
    known = train[train["patient_type"] != UNKNOWN]
    return {"by_type": known.groupby(["specialization", "patient_type"])["actual"].mean().to_dict(),
            "by_specialty": train.groupby("specialization")["actual"].mean().to_dict()}


def predict_reference(reference: dict, frame: pd.DataFrame) -> np.ndarray:
    return np.array([reference["by_type"].get((s, t), reference["by_specialty"][s])
                     for s, t in zip(frame["specialization"], frame["patient_type"])])


def select_model(results: dict[str, dict], reference_mae: float, acceptance: dict,
                 simplicity_order: list[str]) -> tuple[str | None, dict[str, bool]]:
    """Approved rule: validation MAE no worse than the reference and |bias| within the
    limit; among those, the simplest model within the tolerance of the best MAE."""
    passes = {name: r["mae"] <= reference_mae and abs(r["bias"]) <= acceptance["max_abs_bias"]
              for name, r in results.items()}
    passing = [name for name, ok in passes.items() if ok]
    if not passing:
        return None, passes
    best = min(results[name]["mae"] for name in passing)
    close = [name for name in passing
             if results[name]["mae"] <= best + acceptance["simplicity_tolerance_mae"]]
    return min(close, key=simplicity_order.index), passes


def run_stage1(data_dir: str | Path, model_cfg: dict, artifacts_dir: str | Path,
               log: Callable[[str], None] = print) -> dict:
    cfg, seed = model_cfg["stage1"], model_cfg["stage1"]["seed"]
    order = cfg["simplicity_order"]

    data = Path(data_dir)
    visits = pd.read_csv(data / "patient_visits.csv")
    records = pd.read_csv(data / "consultation_records.csv", usecols=["visit_id", TARGET])

    feats = build_stage1_features(visits)
    partition = split_dates(feats["date"], model_cfg["split"])
    feats["split"] = feats["date"].map(partition)
    feats["actual"] = feats["visit_id"].map(records.set_index("visit_id")[TARGET])
    done = feats[feats["actual"].notna()]
    train, validation, test = (done[done["split"] == p].reset_index(drop=True) for p in PARTITIONS)
    log(f"Completed consultations: train {len(train):,}, validation {len(validation):,}, "
        f"test {len(test):,}")

    fold_of_date = blocked_folds(feats.loc[feats["split"] == "train", "date"], cfg["cv_folds"])
    train_folds = train["date"].map(fold_of_date).to_numpy()
    y_train = train["actual"].to_numpy()

    reference = fit_reference(train)
    val_reference = predict_reference(reference, validation)
    reference_mae = regression_metrics(validation["actual"], pd.Series(val_reference))["mae"]

    fitted, tuning, chosen, val_pred, test_pred, results = {}, [], {}, {}, {}, {}
    for name in order:
        best = None
        for params in expand_grid(cfg["grids"][name]):
            oof = out_of_fold(partial(make_model, name, params, seed),
                              train, y_train, train_folds, train, train_folds)
            cv_mae = float(np.abs(oof - y_train).mean())
            tuning.append({"model": name, "params": json.dumps(params), "cv_mae": cv_mae})
            if best is None or cv_mae < best[1]:
                best = (params, cv_mae)
        chosen[name] = {"params": best[0], "cv_mae": best[1]}
        model = make_model(name, best[0], seed)
        model.fit(train[FEATURES], y_train)
        fitted[name] = model
        val_pred[name] = np.asarray(model.predict(validation[FEATURES]), dtype=float)
        results[name] = regression_metrics(validation["actual"], pd.Series(val_pred[name]))
        log(f"{name:<18} CV MAE {best[1]:.4f}  validation MAE {results[name]['mae']:.4f}  "
            f"bias {results[name]['bias']:+.4f}  {best[0]}")

    winner, passes = select_model(results, reference_mae, cfg["acceptance"], order)
    log(f"Reference validation MAE {reference_mae:.4f}; selected: {winner}")

    # Selection is fixed. Only now is the test partition scored.
    for name in order:
        test_pred[name] = np.asarray(fitted[name].predict(test[FEATURES]), dtype=float)
    test_reference = predict_reference(reference, test)

    frame = pd.concat([validation.assign(split="validation"), test.assign(split="test")],
                      ignore_index=True)
    columns = {"reference": np.concatenate([val_reference, test_reference])}
    for name in order:
        columns[name] = np.concatenate([val_pred[name], test_pred[name]])
    frame = frame.assign(**{f"pred_{k}": v for k, v in columns.items()})
    metrics = stage1_metric_table(frame, {k: f"pred_{k}" for k in columns})

    def score(model: str, split: str) -> dict:
        row = metrics[(metrics["model"] == model) & (metrics["split"] == split)
                      & (metrics["subset"] == "overall")].iloc[0]
        return row.to_dict()

    rows = []
    for name in ["reference", *order]:
        val, tst = score(name, "validation"), score(name, "test")
        rows.append({
            "model": name,
            "experimental": name in cfg["experimental"],
            "cv_mae_train": chosen.get(name, {}).get("cv_mae"),
            "val_mae": val["mae"], "val_rmse": val["rmse"], "val_bias": val["bias"],
            "test_mae": tst["mae"], "test_rmse": tst["rmse"], "test_bias": tst["bias"],
            "test_r2": tst["r2"],
            "passes_acceptance": passes.get(name),
            "selected": name == winner,
            "params": json.dumps(chosen[name]["params"]) if name in chosen else None,
        })
    comparison = pd.DataFrame(rows)

    out = Path(artifacts_dir)
    (out / "evaluation").mkdir(parents=True, exist_ok=True)
    comparison.to_csv(out / "evaluation" / "stage1_comparison.csv", index=False)
    metrics.to_csv(out / "evaluation" / "stage1_metrics.csv", index=False)
    pd.DataFrame(tuning).to_csv(out / "evaluation" / "stage1_tuning.csv", index=False)

    if winner is not None:
        _save_winner(out, winner, fitted[winner], chosen[winner], feats, train, train_folds,
                     y_train, fold_of_date, seed, comparison, reference_mae)
    return {"winner": winner, "comparison": comparison, "metrics": metrics,
            "reference_val_mae": reference_mae}


def _save_winner(out: Path, name: str, model, chosen: dict, feats: pd.DataFrame,
                 train: pd.DataFrame, train_folds: np.ndarray, y_train: np.ndarray,
                 fold_of_date: dict, seed: int, comparison: pd.DataFrame,
                 reference_mae: float) -> None:
    """Save the model, its record, and predictions for every visit (input to step 6).

    Training-period visits get out-of-fold predictions; validation and test
    visits get predictions from the model trained on the training period.
    """
    in_train = (feats["split"] == "train").to_numpy()
    folds_all = feats["date"].map(fold_of_date).fillna(-1).astype(int).to_numpy()
    predicted = np.asarray(model.predict(feats[FEATURES]), dtype=float)
    pool = feats[in_train].reset_index(drop=True)
    predicted[in_train] = out_of_fold(partial(make_model, name, chosen["params"], seed),
                                      train, y_train, train_folds, pool, folds_all[in_train])

    predictions = pd.DataFrame({
        "visit_id": feats["visit_id"],
        "split": feats["split"],
        "fold": np.where(in_train, folds_all, -1),     # -1: not a training-period visit
        "predicted_consultation_time": predicted,
    })
    (out / "predictions").mkdir(parents=True, exist_ok=True)
    predictions.to_csv(out / "predictions" / "stage1_predictions.csv", index=False)

    (out / "models" / "stage1").mkdir(parents=True, exist_ok=True)
    joblib.dump(model, out / "models" / "stage1" / f"{name}.joblib")
    row = comparison[comparison["model"] == name].iloc[0]
    card = {
        "stage": 1, "model": name, "created": date.today().isoformat(), "seed": seed,
        "objective": "squared error", "hyperparameters": chosen["params"],
        "training_window": {"first_day": str(train["date"].min()), "last_day": str(train["date"].max()),
                            "consultations": int(len(train))},
        "feature_schema": {"categorical": CATEGORICAL, "numeric": NUMERIC},
        "reference_validation_mae": reference_mae,
        "metrics": {k: float(row[k]) for k in ["cv_mae_train", "val_mae", "val_rmse", "val_bias",
                                                 "test_mae", "test_rmse", "test_bias", "test_r2"]},
        "predictions": "out-of-fold (5 day blocks) for training-period visits; trained-on-train "
                       "model for validation and test visits",
        "libraries": {lib: version(lib) for lib in
                      ["numpy", "pandas", "scikit-learn", "xgboost", "lightgbm", "catboost"]},
    }
    with open(out / "models" / "stage1" / f"{name}.json", "w", encoding="utf-8") as handle:
        json.dump(card, handle, indent=2)
