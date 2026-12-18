"""Validate the synthetic OPD dataset: python scripts/validate_data.py"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.generator import load_config  # noqa: E402
from src.data.validation import read, validate  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=ROOT / "configs" / "data_config.yaml")
    parser.add_argument("--data-dir", default=ROOT / "data" / "synthetic")
    args = parser.parse_args()

    report = validate(read(args.data_dir), load_config(args.config))
    for failure in report.failures:
        print(f"FAIL  {failure}")
    print(f"{report.passed} checks passed, {len(report.failures)} failed")
    return 1 if report.failures else 0


if __name__ == "__main__":
    sys.exit(main())
