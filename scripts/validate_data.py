"""Validate the synthetic OPD dataset: python scripts/validate_data.py

Add --stage2 to also check the Stage 2 table built by build_stage2_data.py, and
--verify-oof to re-fit the Stage 1 model and confirm the predictions are out-of-fold.
"""

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.generator import load_config  # noqa: E402
from src.data.stage2_validation import validate_stage2  # noqa: E402
from src.data.validation import read, validate  # noqa: E402
from src.features.stage2_features import find_model_record  # noqa: E402
from src.models.stage1.verify import verify_stage1_predictions  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=ROOT / "configs" / "data_config.yaml")
    parser.add_argument("--data-dir", default=ROOT / "data" / "synthetic")
    parser.add_argument("--stage2", action="store_true", help="also validate the Stage 2 table")
    parser.add_argument("--verify-oof", action="store_true",
                        help="with --stage2: re-fit Stage 1 to confirm the predictions")
    parser.add_argument("--model-config", default=ROOT / "configs" / "model_config.yaml")
    parser.add_argument("--processed-dir", default=ROOT / "data" / "processed")
    parser.add_argument("--predictions", default=ROOT / "artifacts" / "predictions" / "stage1_predictions.csv")
    parser.add_argument("--model-dir", default=ROOT / "artifacts" / "models" / "stage1")
    args = parser.parse_args()

    report = validate(read(args.data_dir), load_config(args.config))
    if args.stage2:
        data = Path(args.data_dir)
        model_cfg = load_config(args.model_config)
        predictions = pd.read_csv(args.predictions)
        stage2 = validate_stage2(
            pd.read_csv(data / "waiting_time_training.csv", low_memory=False),
            pd.read_csv(Path(args.processed_dir) / "waiting_time_stage2.csv", low_memory=False),
            pd.read_csv(data / "patient_visits.csv"), pd.read_csv(data / "consultation_records.csv"),
            predictions, model_cfg)
        report.passed += stage2.passed
        report.failures += [f"stage2: {f}" for f in stage2.failures]
        report.notes += stage2.notes
        if args.verify_oof and not stage2.failures:
            name = json.loads(find_model_record(args.model_dir).read_text(encoding="utf-8"))["model"]
            problems = verify_stage1_predictions(data, predictions, args.model_dir, name, model_cfg)
            report.passed += int(not problems)
            report.failures += [f"stage1: {p}" for p in problems]
    for failure in report.failures:
        print(f"FAIL  {failure}")
    for note in report.notes:
        print(f"NOTE  {note}")
    print(f"{report.passed} checks passed, {len(report.failures)} failed")
    return 1 if report.failures else 0


if __name__ == "__main__":
    sys.exit(main())
