"""A backend for browser (Playwright) tests and the demo command: same app as run_server.py,
but with a clock that can be jumped and fast-forwarded, so a full working day does not take
real hours. Refuses to run against any database but waitwise_test, and run_server.py -- the
real entry point -- has no import of this module and no way to reach or change the clock.
"""

from __future__ import annotations

import argparse
import itertools
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import uvicorn                                                   # noqa: E402
from alembic import command                                      # noqa: E402
from fastapi import APIRouter                                    # noqa: E402
from fastapi.testclient import TestClient                        # noqa: E402
from pydantic import BaseModel                                   # noqa: E402

from src.backend import clock, patient_link, schedules, settings  # noqa: E402
from src.backend.app import create_app                           # noqa: E402
from src.backend.db import alembic_config, make_engine, make_sessions  # noqa: E402
from src.data.generator import load_config                       # noqa: E402
from src.services.model_registry import ModelRegistry            # noqa: E402
from src.services.prediction_service import PredictionService    # noqa: E402

HOST = "127.0.0.1"
TEST_DATABASE = "waitwise_test"
SECRET = "e2e-test-server-secret-never-used-in-production-0123456789"
DATA_DIR = ROOT / "data" / "synthetic"
DEMO_DAY = date(2026, 12, 28)          # a Monday: a working day for the synthetic doctors
DEMO_START = time(9, 35)               # shift starts 09:00; a few patients have arrived since
DEMO_DOCTOR_ID = "D-CAR-01"
DEMO_ACCOUNTS = {                      # made-up logins; never real credentials
    "Reception": ("demo-reception", "Demo-Reception-Pw1"),
    "Nurse": ("demo-nurse", "Demo-Nurse-Pw1"),
    "Doctor": ("demo-doctor", "Demo-Doctor-Pw1"),
    "Admin": ("demo-admin", "Demo-Admin-Pw1"),
}
_ids = itertools.count(1)


class RefusedDatabase(RuntimeError):
    pass


def _test_url():
    """The waitwise_test URL; refuses anything else, even if .env is misconfigured."""
    url = settings.database_url("TEST_DB_NAME")
    if url.database != TEST_DATABASE:
        raise RefusedDatabase(
            f"this server only ever runs against {TEST_DATABASE!r}, not {url.database!r}: "
            f"check TEST_DB_NAME in .env")
    return url


def _confirm_connected_to_test_db(engine) -> None:
    from sqlalchemy import text
    with engine.connect() as connection:
        name = connection.scalar(text("select current_database()"))
    if name != TEST_DATABASE:
        raise RefusedDatabase(f"connected to {name!r}, not {TEST_DATABASE!r}")


def _erase_and_migrate(url) -> None:
    print(f"Erasing {TEST_DATABASE} (and only {TEST_DATABASE})...", flush=True)
    cfg = alembic_config(url)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


class TickingClock:
    """Real time keeps passing, offset by a chosen amount: `advance` and `jump_to` move the
    offset, but the clock never freezes in between, so a UI can sit and watch it tick."""

    def __init__(self, start_local: datetime):
        self._offset = clock.to_db(start_local) - datetime.now(timezone.utc)

    def __call__(self) -> datetime:
        return datetime.now(timezone.utc) + self._offset

    def jump_to(self, local: datetime) -> None:
        self._offset = clock.to_db(local) - datetime.now(timezone.utc)

    def advance(self, minutes: float) -> None:
        self._offset += timedelta(minutes=minutes)


class ClockJump(BaseModel):
    to: str                            # naive hospital-local ISO datetime


class ClockAdvance(BaseModel):
    minutes: float


def _mount_test_clock_router(app, ticking: TickingClock) -> None:
    router = APIRouter()

    @router.get("/__test__/clock")
    def read_clock() -> dict:
        return {"now": clock.now().isoformat()}

    @router.post("/__test__/clock/jump")
    def jump(body: ClockJump) -> dict:
        ticking.jump_to(datetime.fromisoformat(body.to))
        return {"now": clock.now().isoformat()}

    @router.post("/__test__/clock/advance")
    def advance(body: ClockAdvance) -> dict:
        ticking.advance(body.minutes)
        return {"now": clock.now().isoformat()}

    app.include_router(router)


def _load_doctors(engine) -> None:
    with make_sessions(engine).begin() as session:
        schedules.load_doctors(session, DATA_DIR, load_config(settings.DATA_CONFIG))


def build_test_app(start_local: datetime | None = None, seed: bool = True):
    """Builds the same app as run_server.py, against waitwise_test, with a TickingClock.
    When `seed` is true (the default) the database is erased first and the synthetic doctors
    are (re)loaded. Returns (app, ticking_clock)."""
    url = _test_url()
    if seed:
        _erase_and_migrate(url)
    engine = make_engine(url)
    _confirm_connected_to_test_db(engine)
    if seed:
        _load_doctors(engine)

    ticking = TickingClock(start_local or datetime.combine(DEMO_DAY, DEMO_START))
    clock.set_source(ticking)

    secret = patient_link.check_secret(SECRET)
    app = create_app(engine, PredictionService(ModelRegistry()), secret, settings.config())
    _mount_test_clock_router(app, ticking)
    return app, ticking


def _request_id() -> str:
    return f"e2e-seed-{next(_ids):05d}"


def _login(client: TestClient, username: str, password: str):
    response = client.post("/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    return client


def seed_demo_day(app) -> dict:
    """Creates the demo accounts and puts a made-up working day in progress. Returns the
    accounts dict (role -> (username, password)) for printing."""
    accounts = app.state.accounts
    for role, (username, password) in DEMO_ACCOUNTS.items():
        doctor_id = DEMO_DOCTOR_ID if role == "Doctor" else None
        accounts.create_user(None, username, password, role, doctor_id)

    with TestClient(app, base_url="http://127.0.0.1"):          # starts the app's lifespan once
        reception = _login(TestClient(app, base_url="http://127.0.0.1"), *DEMO_ACCOUNTS["Reception"])
        nurse = _login(TestClient(app, base_url="http://127.0.0.1"), *DEMO_ACCOUNTS["Nurse"])

        def post(c: TestClient, path: str, **body) -> dict:
            response = c.post(path, json={"request_id": _request_id(), **body})
            assert response.status_code == 200, f"{path}: {response.status_code} {response.text}"
            return response.json()

        # A walk-in has, by definition, already arrived; only a booked patient needs /arrive.
        post(reception, "/visits/walk-ins", doctor_id=DEMO_DOCTOR_ID, patient_type="New")
        post(reception, "/visits/walk-ins", doctor_id=DEMO_DOCTOR_ID, patient_type="Follow-up")
        post(reception, "/visits/bookings", doctor_id=DEMO_DOCTOR_ID, patient_type=None,
            slot=datetime.combine(DEMO_DAY, time(11, 0)).isoformat())
        queue = nurse.get(f"/queues/{DEMO_DOCTOR_ID}/{DEMO_DAY}").json()
        post(nurse, f"/queues/{DEMO_DOCTOR_ID}/call-next", visit_id=queue["next_visit_id"])
    return DEMO_ACCOUNTS


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--no-seed", action="store_true",
                        help="keep whatever is already in waitwise_test instead of erasing it")
    args = parser.parse_args()

    app, _ = build_test_app(seed=not args.no_seed)
    if not args.no_seed:
        accounts = seed_demo_day(app)
        print("Demo accounts (made up, waitwise_test only):")
        for role, (username, password) in accounts.items():
            print(f"  {role}: {username} / {password}")
        sys.stdout.flush()
    uvicorn.run(app, host=HOST, port=args.port, workers=1, access_log=False,
               proxy_headers=False, server_header=False)


if __name__ == "__main__":
    main()
