"""Backend configuration: configs/backend_config.yaml, and the database login from .env."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import URL

from src.data.generator import load_config

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "configs" / "backend_config.yaml"
APP_CONFIG = ROOT / "configs" / "app_config.yaml"
DATA_CONFIG = ROOT / "configs" / "data_config.yaml"


class SettingsError(RuntimeError):
    pass


def config() -> dict:
    return load_config(CONFIG)


def link_secret() -> str | None:
    """PATIENT_LINK_SECRET from .env (checked by patient_link.check_secret; never shown)."""
    load_dotenv(ROOT / ".env")
    return os.environ.get("PATIENT_LINK_SECRET")


def database_url(name_variable: str = "DB_NAME") -> URL:
    """The URL of the database named by `name_variable` in .env (its password is never shown)."""
    load_dotenv(ROOT / ".env")
    needed = ["DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", name_variable]
    missing = [name for name in needed if not os.environ.get(name)]
    if missing:
        raise SettingsError(f"missing {', '.join(missing)}: copy .env.example to .env and fill it in")
    return URL.create("postgresql+psycopg", username=os.environ["DB_USER"],
                      password=os.environ["DB_PASSWORD"], host=os.environ["DB_HOST"],
                      port=int(os.environ["DB_PORT"]), database=os.environ[name_variable])
