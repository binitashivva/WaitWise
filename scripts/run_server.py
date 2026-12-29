"""Start the backend on this computer only (127.0.0.1), as one process."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import uvicorn                                                  # noqa: E402

from src.backend import patient_link, settings                  # noqa: E402
from src.backend.app import create_app                          # noqa: E402
from src.backend.db import make_engine                          # noqa: E402
from src.services.model_registry import ModelRegistry           # noqa: E402
from src.services.prediction_service import PredictionService   # noqa: E402

HOST = "127.0.0.1"                     # deliberately not configurable: no hosting yet


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, help="default: server.port in backend_config.yaml")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        secret = patient_link.check_secret(settings.link_secret())
        url = settings.database_url()
    except (settings.SettingsError, patient_link.WeakSecret) as exc:
        sys.exit(f"Not started: {exc}")
    cfg = settings.config()
    app = create_app(make_engine(url), PredictionService(ModelRegistry()), secret, cfg)
    # access_log off: it would record patient link codes. The app logs route templates itself.
    uvicorn.run(app, host=HOST, port=args.port or cfg["server"]["port"], workers=1, access_log=False,
                proxy_headers=False, server_header=False)


if __name__ == "__main__":
    main()
