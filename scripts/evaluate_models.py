"""Evaluate the queue-based baseline: python scripts/evaluate_models.py

Also prints the baseline against the Stage 2 models when train_stage2.py has been run.
"""

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.generator import load_config  # noqa: E402
from src.data.splitting import split_dates  # noqa: E402
from src.evaluation.reports import ACTUAL, metric_table  # noqa: E402
from src.models.baseline import QueueBaseline  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=ROOT / "configs" / "model_config.yaml")
    parser.add_argument("--data-dir", default=ROOT / "data" / "synthetic")
    parser.add_argument("--out-dir", default=ROOT / "artifacts" / "evaluation")
    args = parser.parse_args()

    data = Path(args.data_dir)
    visits = pd.read_csv(data / "patient_visits.csv")
    records = pd.read_csv(data / "consultation_records.csv")
    snaps = pd.read_csv(data / "waiting_time_training.csv", low_memory=False)

    partition = split_dates(visits["appointment_date"], load_config(args.config)["split"])
    snaps["split"] = snaps["prediction_timestamp"].str[:10].map(partition)
    records["split"] = records["consultation_start_time"].str[:10].map(partition)
    if snaps["split"].isna().any():
        sys.exit("Some snapshots fall on dates with no visits.")

    train = snaps["split"] == "train"
    baseline = QueueBaseline().fit(records[records["split"] == "train"])
    snaps["queue_baseline"] = baseline.predict(snaps, visits)
    snaps["constant_train_mean"] = snaps.loc[train, ACTUAL].mean()

    table = metric_table(snaps, {"queue_baseline": "queue_baseline",
                                 "constant_train_mean": "constant_train_mean"})
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    table.to_csv(out / "baseline_metrics.csv", index=False)
    baseline.means.round(3).to_csv(out / "baseline_means.csv")

    days = pd.Series(partition).value_counts()
    print("Days per partition:", {k: int(days[k]) for k in ("train", "validation", "test")})
    print("Mean consultation minutes used (training period):")
    print(baseline.means.round(2).to_string(), "\n")
    pd.set_option("display.width", 200)
    columns = ["model", "group", "n", "mae", "rmse", "r2", "bias"]
    for split in ("test", "validation"):
        shown = table[(table["split"] == split)
                      & table["subset"].isin(["overall", "specialization x appointment_type",
                                              "queue entry only"])]
        print(f"=== {split} (minutes) ===")
        for subset, part in shown.groupby("subset", sort=False):
            print(f"-- {subset}")
            print(part[columns].round(2).to_string(index=False))
    print(f"\nSaved to {out}")

    stage2 = out / "stage2_comparison.csv"
    if stage2.exists():
        compare = pd.read_csv(stage2)[["model", "val_mae", "val_rmse", "val_bias", "test_mae",
                                       "test_rmse", "test_bias", "passes_acceptance", "selected"]]
        print("\n=== Baseline vs Stage 2 models (minutes; from train_stage2.py) ===")
        print(compare.round(2).to_string(index=False))


if __name__ == "__main__":
    main()
