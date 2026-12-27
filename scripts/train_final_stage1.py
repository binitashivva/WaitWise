"""Train only the selected Stage 1 model (linear regression): python scripts/train_final_stage1.py

Saves the model, its JSON record and the Stage 1 predictions (out-of-fold for training days)
under artifacts/final/. Uses the training days only. Run this before train_final_stage2.py.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.generator import load_config  # noqa: E402
from src.models.final_training import FinalTrainingError, train_final_stage1  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=ROOT / "configs" / "final_model_config.yaml")
    parser.add_argument("--data-dir", default=ROOT / "data" / "synthetic")
    parser.add_argument("--out-dir", default=ROOT / "artifacts" / "final")
    args = parser.parse_args()
    try:
        result = train_final_stage1(args.data_dir, load_config(args.config), args.out_dir)
    except FinalTrainingError as problem:
        print(f"\nERROR: {problem}")
        return 1
    print(f"\nStage 1 linear regression: validation MAE {result['val_mae']:.4f}, "
          f"test MAE {result['test_mae']:.4f}, CV MAE {result['cv_mae']:.4f}")
    print(f"Reloaded model, sample prediction: {result['sample']}")
    print(f"Saved to {args.out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
