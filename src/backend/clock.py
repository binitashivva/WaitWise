"""The only place the backend reads the time or converts it.

The queue manager uses hospital-local times without a zone; the database stores instants.
Tests replace the time source with `set_source`.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Callable
from zoneinfo import ZoneInfo

from src.backend.settings import config

ZONE = ZoneInfo(config()["timezone"])


def _system() -> datetime:
    return datetime.now(timezone.utc)


_source: Callable[[], datetime] = _system


def set_source(source: Callable[[], datetime] | None) -> None:
    """`source` returns an aware datetime; None restores the system clock."""
    global _source
    _source = source or _system


def now() -> datetime:
    """Hospital-local time, without a zone, as the queue manager expects."""
    return from_db(_source())


def today() -> date:
    return now().date()


def to_db(local: datetime | None) -> datetime | None:
    return None if local is None else local.replace(tzinfo=ZONE)


def from_db(instant: datetime | None) -> datetime | None:
    return None if instant is None else instant.astimezone(ZONE).replace(tzinfo=None)


def to_text(local: datetime) -> str:
    return to_db(local).isoformat()


def from_text(text: str) -> datetime:
    """An ISO time; one without an offset is taken as hospital-local."""
    value = datetime.fromisoformat(text)
    return value if value.tzinfo is None else from_db(value)
