"""Train and compare the Stage 1 consultation-time models: python scripts/train_stage1.py"""

import argparse
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.generator import load_config  # noqa: E402
from src.models.stage1.training import run_stage1  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=ROOT / "configs" / "model_config.yaml")
    parser.add_argument("--data-dir", default=ROOT / "data" / "synthetic")
    parser.add_argument("--artifacts-dir", default=ROOT / "artifacts")
    args = parser.parse_args()

    started = time.time()
    result = run_stage1(args.data_dir, load_config(args.config), args.artifacts_dir)

    pd.set_option("display.width", 220)
    table = result["comparison"].drop(columns=["params"]).round(4)
    print("\nStage 1 comparison (minutes). Validation decides selection; test was scored after.")
    print(table.to_string(index=False))
    if result["winner"] is None:
        print("\nNo model met the acceptance rule; nothing was saved except the metrics.")
        return 1
    print(f"\nSelected: {result['winner']}  ({time.time() - started:.0f}s)")
    print(f"Saved to {args.artifacts_dir} (models, predictions, evaluation)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
