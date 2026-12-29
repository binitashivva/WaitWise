"""Fixtures for the API tests (not collected as tests itself). Made-up accounts only."""

from __future__ import annotations

import itertools

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from src.backend import settings
from src.backend.app import create_app

SECRET = "made-up-secret-for-tests-only-0123456789"
PASSWORD = "made-up-password-1"
BASE = "http://127.0.0.1"
ACCOUNTS = {"Reception": ("test-reception", None), "Nurse": ("test-nurse", None),
            "Doctor": ("test-doctor", "D-CAR-01"), "Admin": ("test-admin", None)}
_ids = itertools.count(1)


def request_id() -> str:
    return f"api-request-{next(_ids):05d}"


class Person:
    """One browser: its own cookie, and the CSRF token from its login."""

    def __init__(self, api: "Api", username: str, password: str = PASSWORD):
        self.client = api.browser()
        response = self.client.post("/auth/login",
                                    json={"username": username, "password": password})
        assert response.status_code == 200, response.text
        self.client.headers["X-CSRF-Token"] = response.json()["csrf_token"]

    def get(self, path: str):
        return self.client.get(path)

    def post(self, path: str, **body):
        return self.client.post(path, json={"request_id": request_id(), **body})

    def ok(self, path: str, **body) -> dict:
        response = self.post(path, **body)
        assert response.status_code == 200, f"{path}: {response.status_code} {response.text}"
        return response.json()


class Api:
    def __init__(self, engine, service):
        self.engine, self.service = engine, service
        self.cfg = settings.config()
        self.cfg["refresh"]["interval_seconds"] = 10 ** 6      # tests refresh by hand
        self._lifespan = None
        self.start()
        for role, (username, doctor_id) in ACCOUNTS.items():
            self.app.state.accounts.create_user(None, username, PASSWORD, role, doctor_id)

    def start(self) -> None:
        self.app = create_app(self.engine, self.service, SECRET, self.cfg)
        self._lifespan = TestClient(self.app, base_url=BASE)
        self._lifespan.__enter__()

    def stop(self) -> None:
        self._lifespan.__exit__(None, None, None)

    def restart(self, *people: Person) -> None:
        """A new server on the same database; the browsers keep their cookies."""
        self.stop()
        self.start()
        for person in people:
            old, person.client = person.client, self.browser()
            person.client.cookies = old.cookies
            person.client.headers["X-CSRF-Token"] = old.headers["X-CSRF-Token"]

    @property
    def registry(self):
        return self.app.state.registry

    def browser(self) -> TestClient:
        return TestClient(self.app, base_url=BASE)

    def person(self, role: str) -> Person:
        return Person(self, ACCOUNTS[role][0])

    def patient(self, link: str):
        return self.browser().get(link)


@pytest.fixture
def api(engine, service):
    with engine.begin() as connection:                # accounts with real password hashes
        connection.execute(text("truncate users restart identity cascade"))
    api = Api(engine, service)
    yield api
    api.stop()
