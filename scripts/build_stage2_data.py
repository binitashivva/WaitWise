"""Fill the Stage 1-derived snapshot columns: python scripts/build_stage2_data.py

Reads data/synthetic/ and artifacts/predictions/stage1_predictions.csv (written by
train_stage1.py) and writes data/processed/waiting_time_stage2.csv plus a provenance
record. The synthetic files are not modified.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.generator import load_config  # noqa: E402
from src.features.stage2_features import build_stage2_data  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=ROOT / "configs" / "model_config.yaml")
    parser.add_argument("--data-dir", default=ROOT / "data" / "synthetic")
    parser.add_argument("--predictions", default=ROOT / "artifacts" / "predictions" / "stage1_predictions.csv")
    parser.add_argument("--model-dir", default=ROOT / "artifacts" / "models" / "stage1")
    parser.add_argument("--model", help="Stage 1 model name, if the model directory holds several")
    parser.add_argument("--out-dir", default=ROOT / "data" / "processed")
    args = parser.parse_args()

    derived, provenance = build_stage2_data(args.data_dir, args.predictions, args.model_dir,
                                            load_config(args.config), args.model)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    derived.to_csv(out / "waiting_time_stage2.csv", index=False, lineterminator="\n")
    (out / "waiting_time_stage2.provenance.json").write_text(
        json.dumps(provenance, indent=2), encoding="utf-8")
    print(f"waiting_time_stage2.csv: {len(derived):,} rows (Stage 1 model: {provenance['stage1_model']})")
    print(f"Saved to {out}. Check it with: python scripts/validate_data.py --stage2")


if __name__ == "__main__":
    main()
