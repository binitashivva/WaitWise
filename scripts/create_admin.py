"""Create an Admin account. The password is typed at a hidden prompt; there is no default."""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.backend import settings                                # noqa: E402
from src.backend.actions import ActionRejected                  # noqa: E402
from src.backend.auth import Accounts                           # noqa: E402
from src.backend.db import make_engine, make_sessions, migrate  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    args = parser.parse_args()
    url = settings.database_url()
    password = getpass.getpass("Password (not shown): ")
    if getpass.getpass("The same password again: ") != password:
        sys.exit("The passwords differ; nothing was created.")
    migrate(url)
    accounts = Accounts(make_sessions(make_engine(url)), settings.config())
    try:
        accounts.create_user(None, args.username, password, "Admin", None)
    except ActionRejected as exc:
        sys.exit(f"Nothing was created: {exc}")
    print(f"Admin {args.username.strip().lower()} created in {url.database}")


if __name__ == "__main__":
    main()
