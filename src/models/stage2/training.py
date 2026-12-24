"""Stage 2 training: point models, selection, ablations and prediction intervals (build step 7)."""

from __future__ import annotations

import json
import time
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
from src.evaluation.reports import ACTUAL, metric_table
from src.features.stage2_features import (MODEL_CATEGORICAL, MODEL_FEATURES, MODEL_NUMERIC,
                                          ablation_sets, build_model_features, check_provenance,
                                          split_feature_types)
from src.models.baseline import QueueBaseline
from src.models.stage1.candidates import make_model, make_quantile_model
from src.models.stage1.training import expand_grid, out_of_fold
from src.models.stage2.intervals import (ALL, apply_calibration, coverage_gates, display_window,
                                         fit_calibration, interval_table, order_bounds)

GROUP_KEYS = ["specialization", "appointment_type"]
PROVENANCE_FILE = "waiting_time_stage2.provenance.json"


def clipped(values) -> np.ndarray:
    """A wait cannot be negative."""
    return np.maximum(np.asarray(values, dtype=float), 0.0)


def group_mae(frame: pd.DataFrame, predicted: np.ndarray) -> pd.Series:
    error = pd.Series(np.abs(predicted - frame[ACTUAL].to_numpy()), index=frame.index)
    return error.groupby([frame[k] for k in GROUP_KEYS]).mean()


def select_stage2(results: dict[str, dict], baseline: dict, acceptance: dict,
                  simplicity_order: list[str]) -> tuple[str | None, dict[str, dict]]:
    """Approved rule (validation): MAE at least `min_mae_improvement` better than the baseline,
    no specialty x appointment-type group worse than the baseline, |bias| within the limit;
    then the simplest model within the tolerance of the best MAE."""
    gates = {}
    for name, r in results.items():
        improvement = 1 - r["mae"] / baseline["mae"]
        enough = r["mae"] <= (1 - acceptance["min_mae_improvement"]) * baseline["mae"] + 1e-9
        worse = int((r["group_mae"] > baseline["group_mae"].reindex(r["group_mae"].index)).sum())
        gates[name] = {
            "mae_improvement": improvement, "groups_worse_than_baseline": worse,
            "passes": bool(enough and worse == 0
                           and abs(r["bias"]) <= acceptance["max_abs_bias"]),
        }
    passing = [name for name, g in gates.items() if g["passes"]]
    if not passing:
        return None, gates
    best = min(results[name]["mae"] for name in passing)
    close = [n for n in passing if results[n]["mae"] <= best + acceptance["simplicity_tolerance_mae"]]
    return min(close, key=simplicity_order.index), gates


def _score(frame: pd.DataFrame, predicted: np.ndarray) -> dict:
    return {**regression_metrics(frame[ACTUAL], pd.Series(predicted, index=frame.index)),
            "group_mae": group_mae(frame, predicted)}


def load_stage2_frame(data_dir: Path, processed_dir: Path, predictions_path: Path, model_dir: Path,
                      model_cfg: dict):
    """Snapshot table with model features, target, partition and fold. Verifies provenance."""
    recorded = json.loads((processed_dir / PROVENANCE_FILE).read_text(encoding="utf-8"))["inputs_sha256"]
    record = next(p for p in sorted(Path(model_dir).glob("*.json")) if p.name in recorded)
    check_provenance(processed_dir / PROVENANCE_FILE, {
        "waiting_time_training.csv": data_dir / "waiting_time_training.csv",
        "stage1_predictions.csv": predictions_path, record.name: record})
    visits = pd.read_csv(data_dir / "patient_visits.csv")
    records = pd.read_csv(data_dir / "consultation_records.csv")
    table = pd.read_csv(processed_dir / "waiting_time_stage2.csv", low_memory=False)

    partition = split_dates(visits["appointment_date"], model_cfg["split"])
    day = table["prediction_timestamp"].str[:10]
    frame = table[["prediction_id", "visit_id", "prediction_timestamp", "queue_entry_time", ACTUAL]].join(
        build_model_features(table))
    frame["date"] = day
    frame["split"] = day.map(partition)
    if frame["split"].isna().any():
        raise ValueError("snapshots fall on dates with no visits")
    folds = blocked_folds(day[frame["split"] == "train"], model_cfg["stage2"]["cv_folds"])
    frame["fold"] = day.map(folds).fillna(-1).astype(int)
    return frame, table, visits, records, partition


def run_stage2(data_dir: str | Path, processed_dir: str | Path, predictions_path: str | Path,
               model_dir: str | Path, model_cfg: dict, artifacts_dir: str | Path,
               log: Callable[[str], None] = print) -> dict:
    cfg, seed, jobs = model_cfg["stage2"], model_cfg["stage2"]["seed"], model_cfg["stage2"]["n_jobs"]
    order, acceptance = cfg["simplicity_order"], cfg["acceptance"]
    data_dir, processed_dir = Path(data_dir), Path(processed_dir)
    started = time.time()

    frame, table, visits, records, partition = load_stage2_frame(
        data_dir, processed_dir, Path(predictions_path), Path(model_dir), model_cfg)
    train, validation, test = (frame[frame["split"] == p].reset_index(drop=True) for p in PARTITIONS)
    log(f"Snapshots: train {len(train):,}, validation {len(validation):,}, test {len(test):,}")
    folds = train["fold"].to_numpy()
    y_train = train[ACTUAL].to_numpy()

    # Step 4 baseline, fitted on training-period consultations only.
    records["split"] = records["consultation_start_time"].str[:10].map(partition)
    baseline = QueueBaseline().fit(records[records["split"] == "train"])
    frame["baseline"] = baseline.predict(table, visits).to_numpy()
    base = {p: frame.loc[frame["split"] == p, "baseline"].to_numpy() for p in PARTITIONS}
    baseline_val = _score(validation, base["validation"])

    # ---- point models: tune on training days, fit, score validation ------------------------
    fitted, tuning, chosen, predicted, results = {}, [], {}, {}, {}

    def build(name: str, params: dict, features: list[str] = MODEL_FEATURES):
        cat, num = split_feature_types(features)
        return make_model(name, params, seed, cat, num, impute=True, n_jobs=jobs)

    for name in order:
        best = None
        for params in expand_grid(cfg["grids"][name]):
            oof = out_of_fold(partial(build, name, params), train, y_train, folds, train, folds,
                              features=MODEL_FEATURES)
            cv_mae = float(np.abs(clipped(oof) - y_train).mean())
            tuning.append({"model": name, "params": json.dumps(params), "cv_mae": cv_mae})
            if best is None or cv_mae < best[1]:
                best = (params, cv_mae)
        chosen[name] = {"params": best[0], "cv_mae": best[1]}
        model = build(name, best[0])
        model.fit(train[MODEL_FEATURES], y_train)
        fitted[name] = model
        predicted[name] = {"validation": clipped(model.predict(validation[MODEL_FEATURES]))}
        results[name] = _score(validation, predicted[name]["validation"])
        log(f"{name:<18} CV MAE {best[1]:.3f}  validation MAE {results[name]['mae']:.3f}  "
            f"bias {results[name]['bias']:+.3f}  [{time.time() - started:.0f}s]  {best[0]}")

    winner, gates = select_stage2(results, baseline_val, acceptance, order)
    log(f"Baseline validation MAE {baseline_val['mae']:.3f}; selected: {winner}")

    # Selection is fixed. Only now is the test partition scored.
    for name in order:
        predicted[name]["test"] = clipped(fitted[name].predict(test[MODEL_FEATURES]))
    scored = pd.concat([validation, test], ignore_index=True)
    scores = {"baseline": np.concatenate([base["validation"], base["test"]])}
    for name in order:
        scores[name] = np.concatenate([predicted[name]["validation"], predicted[name]["test"]])
    metrics = metric_table(scored.assign(**{f"pred_{k}": v for k, v in scores.items()}),
                           {k: f"pred_{k}" for k in scores})

    def overall(model: str, split: str) -> dict:
        part = metrics[(metrics["model"] == model) & (metrics["split"] == split)
                       & (metrics["subset"] == "overall")]
        return part.iloc[0].to_dict()

    rows = []
    for name in ["baseline", *order]:
        val, tst = overall(name, "validation"), overall(name, "test")
        gate = gates.get(name, {})
        rows.append({
            "model": name, "experimental": name in cfg["experimental"],
            "cv_mae_train": chosen.get(name, {}).get("cv_mae"),
            "val_mae": val["mae"], "val_rmse": val["rmse"], "val_bias": val["bias"],
            "test_mae": tst["mae"], "test_rmse": tst["rmse"], "test_bias": tst["bias"],
            "test_r2": tst["r2"], "val_mae_improvement": gate.get("mae_improvement"),
            "groups_worse_than_baseline": gate.get("groups_worse_than_baseline"),
            "passes_acceptance": gate.get("passes"), "selected": name == winner,
            "params": json.dumps(chosen[name]["params"]) if name in chosen else None})
    comparison = pd.DataFrame(rows)

    # ---- ablations: LightGBM with its tuned settings ---------------------------------------
    ablation = _ablations(chosen["lightgbm"]["params"], train, validation, test, cfg, seed, jobs, log)

    out = Path(artifacts_dir)
    (out / "evaluation").mkdir(parents=True, exist_ok=True)
    comparison.to_csv(out / "evaluation" / "stage2_comparison.csv", index=False)
    metrics.to_csv(out / "evaluation" / "stage2_metrics.csv", index=False)
    pd.DataFrame(tuning).to_csv(out / "evaluation" / "stage2_tuning.csv", index=False)
    ablation.to_csv(out / "evaluation" / "stage2_ablation.csv", index=False)
    result = {"winner": winner, "comparison": comparison, "metrics": metrics, "ablation": ablation,
              "intervals": None, "interval_gates": None, "interval_table": None}
    if winner is None:
        return result

    # ---- prediction intervals -----------------------------------------------------------------
    point = {"validation": predicted[winner]["validation"], "test": predicted[winner]["test"]}
    intervals = _intervals(train, validation, test, point, cfg, seed, jobs, log)
    intervals["table"].to_csv(out / "evaluation" / "stage2_intervals.csv", index=False)
    _weekly_error(scored, scores["baseline"], scores[winner]).to_csv(
        out / "evaluation" / "stage2_weekly_error.csv", index=False)
    result.update(intervals=intervals, interval_gates=intervals["gates"],
                  interval_table=intervals["table"])

    _save(out, winner, fitted[winner], chosen[winner], train, comparison, intervals, scored,
          point, cfg, processed_dir / PROVENANCE_FILE)
    log(f"Done in {time.time() - started:.0f}s")
    return result


def _ablations(params: dict, train, validation, test, cfg, seed, jobs, log) -> pd.DataFrame:
    rows, full_mae = [], None
    for variant, features in ablation_sets().items():
        cat, num = split_feature_types(features)
        model = make_model("lightgbm", params, seed, cat, num, n_jobs=jobs)
        model.fit(train[features], train[ACTUAL].to_numpy())
        val = regression_metrics(validation[ACTUAL], pd.Series(clipped(model.predict(validation[features]))))
        tst = regression_metrics(test[ACTUAL], pd.Series(clipped(model.predict(test[features]))))
        full_mae = val["mae"] if variant == "full" else full_mae
        delta = val["mae"] - full_mae
        verdict = ("reference" if variant in ("full", "queue_counts_only")
                   else "keep" if delta > cfg["ablation"]["keep_threshold_mae"]
                   else "removable (flagged, not dropped)")
        rows.append({"variant": variant, "n_features": len(features), "val_mae": val["mae"],
                     "val_rmse": val["rmse"], "val_bias": val["bias"], "test_mae": tst["mae"],
                     "test_rmse": tst["rmse"], "val_mae_change": delta, "verdict": verdict})
        log(f"ablation {variant:<42} validation MAE {val['mae']:.3f} ({delta:+.3f})  {verdict}")
    return pd.DataFrame(rows)


def _intervals(train, validation, test, point, cfg, seed, jobs, log) -> dict:
    spec = cfg["intervals"]
    alpha = 1 - spec["nominal_coverage"]
    cat, num = MODEL_CATEGORICAL, MODEL_NUMERIC
    lower_model = make_quantile_model(alpha / 2, spec["quantile_model"], seed, cat, num, jobs)
    upper_model = make_quantile_model(1 - alpha / 2, spec["quantile_model"], seed, cat, num, jobs)
    y = train[ACTUAL].to_numpy()
    lower_model.fit(train[MODEL_FEATURES], y)
    upper_model.fit(train[MODEL_FEATURES], y)

    raw, calibrated, shown = {}, {}, {}
    groups = {"validation": validation["appointment_type"].to_numpy(),
              "test": test["appointment_type"].to_numpy()}
    parts = {"validation": validation, "test": test}
    for split, part in parts.items():
        raw[split] = order_bounds(lower_model.predict(part[MODEL_FEATURES]),
                                  upper_model.predict(part[MODEL_FEATURES]))
    # Offsets come from validation only; the test partition never touches them.
    offsets = fit_calibration(*raw["validation"], validation[ACTUAL].to_numpy(),
                              groups["validation"], alpha)
    for split in parts:
        calibrated[split] = apply_calibration(*raw[split], groups[split], offsets)
        shown[split] = display_window(point[split], *calibrated[split],
                                      step=cfg["display"]["step_minutes"],
                                      min_width=cfg["display"]["min_width_minutes"])
    both = pd.concat([validation, test], ignore_index=True)
    stack = lambda d: tuple(np.concatenate([d["validation"][i], d["test"][i]]) for i in (0, 1))  # noqa: E731
    table = interval_table(both, {"raw_quantile": stack(raw), "calibrated": stack(calibrated),
                                  "displayed": stack(shown)}, alpha)
    gates = coverage_gates(table, "calibrated", "test", spec["nominal_coverage"],
                           spec["coverage_tolerance_overall"], spec["coverage_tolerance_per_type"])
    gates["passes"] = bool(gates["overall_ok"] and gates["per_type_ok"])
    log(f"calibrated test coverage {gates['overall_coverage']:.3f} "
        f"(per type {gates['per_type_coverage']}); gates passed: {gates['passes']}")
    return {"models": (lower_model, upper_model), "offsets": offsets, "raw": raw,
            "calibrated": calibrated, "shown": shown, "table": table, "gates": gates, "alpha": alpha}


def _weekly_error(scored: pd.DataFrame, baseline, selected) -> pd.DataFrame:
    day = pd.to_datetime(scored["date"])
    week = (day - pd.to_timedelta(day.dt.day_of_week, unit="D")).dt.strftime("%Y-%m-%d")
    frame = pd.DataFrame({"split": scored["split"], "week_starting": week,
                          "baseline_abs_error": np.abs(baseline - scored[ACTUAL]),
                          "model_abs_error": np.abs(selected - scored[ACTUAL])})
    return frame.groupby(["split", "week_starting"], sort=True).agg(
        n=("model_abs_error", "size"), baseline_mae=("baseline_abs_error", "mean"),
        model_mae=("model_abs_error", "mean")).reset_index()


def _save(out: Path, name: str, model, chosen: dict, train: pd.DataFrame, comparison: pd.DataFrame,
          intervals: dict, scored: pd.DataFrame, point: dict, cfg: dict, provenance_path: Path) -> None:
    (out / "models" / "stage2").mkdir(parents=True, exist_ok=True)
    (out / "predictions").mkdir(parents=True, exist_ok=True)
    joblib.dump(model, out / "models" / "stage2" / f"{name}.joblib")
    lower_model, upper_model = intervals["models"]
    joblib.dump({"lower": lower_model, "upper": upper_model, "offsets": intervals["offsets"],
                 "alpha": intervals["alpha"]}, out / "models" / "stage2" / "intervals.joblib")

    # Validation and test only: training-period rows would be in-sample predictions.
    shown = [np.concatenate([intervals["shown"]["validation"][i], intervals["shown"]["test"][i]])
             for i in (0, 1)]
    calibrated = [np.concatenate([intervals["calibrated"]["validation"][i],
                                  intervals["calibrated"]["test"][i]]) for i in (0, 1)]
    predictions = pd.DataFrame({
        "prediction_id": scored["prediction_id"], "visit_id": scored["visit_id"],
        "split": scored["split"],
        "point_minutes": np.concatenate([point["validation"], point["test"]]),
        "interval_lower": calibrated[0], "interval_upper": calibrated[1],
        "display_lower": shown[0], "display_upper": shown[1]})
    predictions.to_csv(out / "predictions" / "stage2_predictions.csv", index=False)

    row = comparison[comparison["model"] == name].iloc[0]
    gates = intervals["gates"]
    card = {
        "stage": 2, "model": name, "created": date.today().isoformat(), "seed": cfg["seed"],
        "objective": "squared error; predictions clipped at 0", "hyperparameters": chosen["params"],
        "training_window": {"first_day": str(train["date"].min()), "last_day": str(train["date"].max()),
                            "snapshots": int(len(train))},
        "feature_schema": {"categorical": MODEL_CATEGORICAL, "numeric": MODEL_NUMERIC},
        "acceptance": cfg["acceptance"],
        "metrics": {k: float(row[k]) for k in ["cv_mae_train", "val_mae", "val_rmse", "val_bias",
                                                 "test_mae", "test_rmse", "test_bias", "test_r2"]},
        "intervals": {
            "method": "LightGBM quantile regression + CQR, offsets per appointment type, "
                      "calibrated on the validation partition",
            "nominal_coverage": cfg["intervals"]["nominal_coverage"],
            "offsets_minutes": intervals["offsets"],
            "test_coverage": gates["overall_coverage"], "test_coverage_per_type": gates["per_type_coverage"],
            "gates_passed": gates["passes"], "display_rule": cfg["display"]},
        "stage1_provenance": json.loads(provenance_path.read_text(encoding="utf-8")),
        "libraries": {lib: version(lib) for lib in
                      ["numpy", "pandas", "scikit-learn", "xgboost", "lightgbm", "catboost"]},
    }
    with open(out / "models" / "stage2" / f"{name}.json", "w", encoding="utf-8") as handle:
        json.dump(card, handle, indent=2)
