"""Starts the test server (tests/e2e_server.py) with a made-up working day already in
progress, and one Reception, one Nurse, one Doctor and one Admin
account. Erases waitwise_test -- and
only waitwise_test -- first, and says so. Never touches waitwise. For demos and manual
exploration of the frontend; Playwright's own tests seed their own server separately."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import uvicorn                               # noqa: E402

from tests.e2e_server import HOST, build_test_app, seed_demo_day   # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8100)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    app, _ = build_test_app(seed=True)
    accounts = seed_demo_day(app)
    print(f"\nDemo server starting on http://{HOST}:{args.port}/app/")
    print("Made-up accounts (waitwise_test only -- never real credentials):")
    for role, (username, password) in accounts.items():
        print(f"  {role}: {username} / {password}")
    print()
    sys.stdout.flush()
    uvicorn.run(app, host=HOST, port=args.port, workers=1, access_log=False,
               proxy_headers=False, server_header=False)


if __name__ == "__main__":
    main()
