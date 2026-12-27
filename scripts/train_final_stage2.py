"""Train only the selected Stage 2 models: python scripts/train_final_stage2.py

Builds the Stage 2 inputs from the Stage 1 output (run train_final_stage1.py first), then
trains the random forest and the LightGBM quantile models used for the waiting-time range.
Models are saved under artifacts/final/ only if the acceptance check and the interval
coverage gates both pass; otherwise the script prints why and exits with an error.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.generator import load_config  # noqa: E402
from src.models.final_training import FinalTrainingError, train_final_stage2  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=ROOT / "configs" / "final_model_config.yaml")
    parser.add_argument("--data-dir", default=ROOT / "data" / "synthetic")
    parser.add_argument("--out-dir", default=ROOT / "artifacts" / "final")
    args = parser.parse_args()
    try:
        result = train_final_stage2(args.data_dir, load_config(args.config), args.out_dir)
    except FinalTrainingError as problem:
        print(f"\nERROR: {problem}")
        return 1
    gates = result["coverage"]
    print(f"\nStage 2 random forest: validation MAE {result['val_mae']:.4f}, "
          f"test MAE {result['test_mae']:.4f}, CV MAE {result['cv_mae']:.4f}")
    print(f"Interval offsets (minutes): {result['offsets']}")
    print(f"Test coverage {gates['overall_coverage']:.4f}, per type {gates['per_type_coverage']}")
    print(f"Reloaded models, sample prediction: {result['sample']}")
    print(f"Saved to {args.out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
