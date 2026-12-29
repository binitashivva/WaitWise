"""The regular recalculation, and when saved estimates are too old to show."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta

log = logging.getLogger(__name__)


def is_out_of_date(now: datetime, computed_at: datetime | None, failed: bool,
                   waiting_since: datetime | None, cfg: dict) -> bool:
    """`waiting_since`: the time of the oldest action the estimates do not yet reflect. A short
    grace period stops the range flickering while a normal recalculation runs."""
    if computed_at is None or failed:
        return True
    if now - computed_at > timedelta(seconds=cfg["stale_after_seconds"]):
        return True
    return (waiting_since is not None
            and now - waiting_since > timedelta(seconds=cfg["action_grace_seconds"]))


class Refresher:
    """Calls registry.refresh_today() every interval on a background thread."""

    def __init__(self, registry, interval_seconds: float):
        self._registry, self._interval = registry, interval_seconds
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="refresh", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join()

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                self._registry.refresh_today()
            except Exception:
                log.exception("the regular refresh failed")
