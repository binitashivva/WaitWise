"""Create or update the database tables and load the synthetic doctors and their hours."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.backend import schedules, settings                    # noqa: E402
from src.backend.db import make_engine, make_sessions, migrate  # noqa: E402
from src.data.generator import load_config                      # noqa: E402


def main() -> None:
    url = settings.database_url()
    migrate(url)
    with make_sessions(make_engine(url)).begin() as session:
        count = schedules.load_doctors(session, ROOT / "data" / "synthetic",
                                       load_config(settings.DATA_CONFIG))
    print(f"{count} doctors added to {url.database}; any already there were left unchanged")


if __name__ == "__main__":
    main()
