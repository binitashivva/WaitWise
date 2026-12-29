"""Fixtures and helpers for the backend tests (not collected as tests itself).

The database tests run only against `waitwise_test`, which they erase.
"""

from __future__ import annotations

import itertools
from datetime import date, datetime, time, timedelta

import pytest
from alembic import command
from sqlalchemy import text

from src.backend import clock, schedules, settings
from src.backend.db import alembic_config, make_engine, make_sessions
from src.backend.models import Base, User
from src.backend.queue_registry import Actor, QueueRegistry
from src.data.generator import load_config
from src.services.model_registry import ModelRegistry
from src.services.prediction_service import PredictionService
from tests.service_support import DATA

TEST_DATABASE = "waitwise_test"
MONDAY = date(2026, 12, 28)
RECEPTION, NURSE = Actor(1, "Reception"), Actor(2, "Nurse")
DOCTOR, ADMIN = Actor(3, "Doctor"), Actor(4, "Admin")


class RefusedDatabase(RuntimeError):
    pass


def checked_test_url():
    """The test database's URL; refuses any other database name, skips if .env is not set up."""
    try:
        url = settings.database_url("TEST_DB_NAME")
    except settings.SettingsError as exc:
        pytest.skip(f"test database not configured: {exc}")
    if url.database != TEST_DATABASE:
        raise RefusedDatabase(f"the tests only use {TEST_DATABASE}, not {url.database!r}")
    return url


@pytest.fixture(scope="session")
def db_url():
    url = checked_test_url()
    engine = make_engine(url)
    try:
        with engine.connect() as connection:
            name = connection.scalar(text("select current_database()"))
    except Exception as exc:
        pytest.skip(f"test database unavailable: {str(exc).splitlines()[0]}")
    finally:
        engine.dispose()
    if name != TEST_DATABASE:
        raise RefusedDatabase(f"connected to {name!r}, not {TEST_DATABASE}")
    command.downgrade(alembic_config(url), "base")
    command.upgrade(alembic_config(url), "head")
    return url


@pytest.fixture(scope="session")
def service():
    return PredictionService(ModelRegistry())


class FakeClock:
    """Replaces the clock module's time source; `local` is hospital time."""

    def __init__(self):
        self.local = datetime.combine(MONDAY, time(8))

    def __call__(self):
        return clock.to_db(self.local)

    def set(self, hour: int, minute: int = 0, second: int = 0, day: date = MONDAY):
        self.local = datetime.combine(day, time(hour, minute, second))
        return self.local


@pytest.fixture
def now():
    fake = FakeClock()
    clock.set_source(fake)
    yield fake
    clock.set_source(None)


def reset_database(engine) -> None:
    """Empty every table, then load the doctors and one made-up user per role."""
    tables = ", ".join(Base.metadata.tables)
    with engine.begin() as connection:
        connection.execute(text(f"truncate {tables} restart identity cascade"))
    with make_sessions(engine).begin() as session:
        schedules.load_doctors(session, DATA, load_config(settings.DATA_CONFIG))
        for actor in (RECEPTION, NURSE, DOCTOR, ADMIN):
            session.add(User(id=actor.user_id, username=f"test-{actor.role.lower()}",
                             password_hash="not-a-real-hash", role=actor.role,
                             created_at=clock.to_db(clock.now())))
            session.flush()


@pytest.fixture
def engine(db_url, now):
    engine = make_engine(db_url)
    reset_database(engine)
    yield engine
    engine.dispose()


def make_registry(engine, service) -> QueueRegistry:
    registry = QueueRegistry(engine, service, load_config(settings.APP_CONFIG), settings.config())
    registry.start()
    return registry


class Desk:
    """A registry plus shorthand for staff actions; `restart` rebuilds it from the database."""

    def __init__(self, engine, service):
        self.engine, self.service = engine, service
        self.registry = make_registry(engine, service)
        self._ids = itertools.count(1)

    def restart(self) -> None:
        self.registry.close()
        self.registry = make_registry(self.engine, self.service)

    def do(self, action, actor=RECEPTION, doctor="D-CAR-01", day=MONDAY, request_id=None, **args):
        request_id = request_id or f"r{next(self._ids)}"
        return self.registry.execute(doctor, day, action, args, actor, request_id)

    def walk_in(self, doctor="D-CAR-01", **kwargs) -> str:
        return self.do("register_walk_in", doctor=doctor, patient_type="New", **kwargs)["visit_id"]

    def book(self, slot: str, doctor="D-CAR-01", day=MONDAY, **kwargs) -> str:
        return self.do("book_online", doctor=doctor, day=day, patient_type="Follow-up",
                       slot=f"{day}T{slot}", **kwargs)["visit_id"]

    def queue(self, doctor="D-CAR-01", day=MONDAY):
        return self.registry.peek(doctor, day)

    def estimates(self, doctor="D-CAR-01", day=MONDAY) -> dict:
        return self.registry.estimates(doctor, day)


@pytest.fixture
def desk(engine, service):
    desk = Desk(engine, service)
    yield desk
    desk.registry.close()


def state(queue) -> tuple:
    """Everything a queue holds except the clock it has reached."""
    return ({k: dict(v.__dict__) for k, v in queue.visits.items()}, list(queue.visits),
            queue.events, queue._flag_deadlines, queue.away, queue.completed,
            queue.current and queue.current.visit_id, queue.on_emergency,
            queue.emergencies_pending, queue.schedule)


def minutes_later(fake: FakeClock, minutes: float) -> datetime:
    fake.local += timedelta(minutes=minutes)
    return fake.local
