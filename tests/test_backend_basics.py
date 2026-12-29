"""Backend pieces that need no database: the clock, staleness and the database guard."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import pytest

from src.backend import clock, settings
from src.backend.refresh import Refresher, is_out_of_date
from tests.backend_support import RefusedDatabase, checked_test_url

CFG = settings.config()["refresh"]
NOW = datetime(2026, 12, 28, 10, 0)


def ago(seconds):
    return NOW - timedelta(seconds=seconds)


def test_the_clock_gives_hospital_time_and_converts_both_ways():
    clock.set_source(lambda: datetime(2026, 12, 28, 4, 30, 1, 5, tzinfo=timezone.utc))
    try:
        local = clock.now()
    finally:
        clock.set_source(None)
    assert local == datetime(2026, 12, 28, 10, 0, 1, 5)
    assert clock.from_db(clock.to_db(local)) == local
    assert clock.from_text(clock.to_text(local)) == local
    assert clock.from_text("2026-12-28T04:30:00+00:00") == datetime(2026, 12, 28, 10)
    assert clock.from_text("2026-12-28T10:00") == datetime(2026, 12, 28, 10)


@pytest.mark.parametrize("computed,failed,waiting,expected", [
    (None, False, None, True),
    (ago(10), False, None, False),
    (ago(10), True, None, True),
    (ago(180), False, None, False),
    (ago(181), False, None, True),
    (ago(30), False, ago(5), False),          # a recalculation may still be running
    (ago(30), False, ago(6), True),
])
def test_when_estimates_are_out_of_date(computed, failed, waiting, expected):
    assert is_out_of_date(NOW, computed, failed, waiting, CFG) is expected


@pytest.mark.parametrize("name", ["waitwise", "postgres", "waitwise_test_2"])
def test_the_tests_refuse_any_other_database(monkeypatch, name):
    for variable, value in {"DB_HOST": "localhost", "DB_PORT": "5432", "DB_USER": "someone",
                            "DB_PASSWORD": "unused", "TEST_DB_NAME": name}.items():
        monkeypatch.setenv(variable, value)
    with pytest.raises(RefusedDatabase):
        checked_test_url()


def test_the_refresh_thread_repeats_and_survives_a_failure():
    calls, three = [], threading.Event()

    class Registry:
        def refresh_today(self):
            calls.append(1)
            if len(calls) == 3:
                three.set()
            raise RuntimeError("database away")

    refresher = Refresher(Registry(), 0.01)
    refresher.start()
    try:
        assert three.wait(5)
    finally:
        refresher.stop()
