"""Train, compare and calibrate the Stage 2 waiting-time models: python scripts/train_stage2.py

Needs data/processed/waiting_time_stage2.csv (scripts/build_stage2_data.py).
"""

import argparse
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.generator import load_config  # noqa: E402
from src.models.stage2.training import run_stage2  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=ROOT / "configs" / "model_config.yaml")
    parser.add_argument("--data-dir", default=ROOT / "data" / "synthetic")
    parser.add_argument("--processed-dir", default=ROOT / "data" / "processed")
    parser.add_argument("--predictions", default=ROOT / "artifacts" / "predictions" / "stage1_predictions.csv")
    parser.add_argument("--model-dir", default=ROOT / "artifacts" / "models" / "stage1")
    parser.add_argument("--artifacts-dir", default=ROOT / "artifacts")
    args = parser.parse_args()

    started = time.time()
    result = run_stage2(args.data_dir, args.processed_dir, args.predictions, args.model_dir,
                        load_config(args.config), args.artifacts_dir)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    print("\nStage 2 comparison (minutes). Validation decides selection; test was scored after.")
    print(result["comparison"].drop(columns=["params"]).round(3).to_string(index=False))
    print("\nAblations (LightGBM, tuned settings)")
    print(result["ablation"].round(3).to_string(index=False))
    if result["winner"] is None:
        print("\nNo model met the acceptance rule; nothing was saved except the metrics.")
        return 1

    table = result["interval_table"]
    shown = table[table["group"].isin(["all", "Online", "Walk-in"])]
    print("\nPrediction intervals (80% nominal)")
    print(shown.round(3).to_string(index=False))
    gates = result["interval_gates"]
    print(f"\nSelected: {result['winner']}; interval coverage gates passed: {gates['passes']} "
          f"(test overall {gates['overall_coverage']:.3f}, per type {gates['per_type_coverage']})")
    print(f"Done in {time.time() - started:.0f}s. Saved to {args.artifacts_dir}")
    return 0 if gates["passes"] else 1


if __name__ == "__main__":
    sys.exit(main())
