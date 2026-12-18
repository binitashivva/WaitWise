"""Generate the synthetic OPD dataset: python scripts/generate_synthetic_data.py"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.generator import generate, load_config, write  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=ROOT / "configs" / "data_config.yaml")
    parser.add_argument("--out-dir", default=ROOT / "data" / "synthetic")
    parser.add_argument("--seed", type=int, help="override the seed in the config")
    args = parser.parse_args()

    cfg = load_config(args.config)
    if args.seed is not None:
        cfg["seed"] = args.seed
    frames = generate(cfg)
    write(frames, args.out_dir)
    for name, frame in frames.items():
        print(f"{name}.csv: {len(frame):,} rows")
    print(f"Saved to {args.out_dir} (seed {cfg['seed']})")


if __name__ == "__main__":
    main()
