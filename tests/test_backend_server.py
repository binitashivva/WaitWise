"""The real server process: refusing a weak secret, one process, stopping cleanly and keeping
link codes out of its output. It is pointed at waitwise_test, never at waitwise."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time

import httpx
import pytest
from sqlalchemy import text

from src.backend import patient_link, settings
from src.backend.app import create_app
from src.backend.auth import Accounts
from src.backend.db import ServerLock, make_sessions
from tests.api_support import PASSWORD, SECRET
from tests.backend_support import (TEST_DATABASE, db_url, engine, now,  # noqa: F401
                                   reset_database)
from tests.service_support import needs_models

SCRIPT = str(settings.ROOT / "scripts" / "run_server.py")


@pytest.mark.parametrize("secret", [None, "", "change-me", "x" * 31])
def test_a_missing_short_or_placeholder_secret_is_refused(secret):
    with pytest.raises(patient_link.WeakSecret):
        create_app(None, None, secret)


def environment(secret: str) -> dict:
    """Values set here win over .env, so the server can only reach the test database."""
    return {**os.environ, "DB_NAME": TEST_DATABASE, "PATIENT_LINK_SECRET": secret,
            "PYTHONUNBUFFERED": "1"}


@pytest.mark.parametrize("secret", ["", "change-me", "too-short-value"])
def test_the_server_does_not_start_with_a_weak_secret(secret):
    result = subprocess.run([sys.executable, SCRIPT], env=environment(secret),
                            capture_output=True, text=True, timeout=120)
    assert result.returncode != 0 and "Not started" in result.stderr
    assert "too-short-value" not in result.stdout + result.stderr


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@needs_models
def test_the_server_runs_once_stops_cleanly_and_logs_no_codes(db_url, engine, tmp_path):
    with engine.begin() as connection:
        connection.execute(text("truncate users restart identity cascade"))
    Accounts(make_sessions(engine), settings.config()).create_user(
        None, "test-nurse", PASSWORD, "Nurse", None)

    port, output = free_port(), tmp_path / "server.log"
    group = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    with output.open("w") as log:
        server = subprocess.Popen([sys.executable, SCRIPT, "--port", str(port)],
                                  env=environment(SECRET), stdout=log, stderr=log,
                                  creationflags=group)
    try:
        base = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 120
        while True:
            assert server.poll() is None, output.read_text()
            assert time.monotonic() < deadline, output.read_text()
            try:
                httpx.get(base + "/auth/me", timeout=2)
                break
            except httpx.TransportError:
                time.sleep(0.5)

        probe = ServerLock(engine)
        assert not probe.acquire(), "the server does not hold the test database's lock"
        second = subprocess.run([sys.executable, SCRIPT, "--port", str(free_port())],
                                env=environment(SECRET), capture_output=True, text=True,
                                timeout=120)
        assert second.returncode != 0 and "another server process" in second.stderr

        with httpx.Client(base_url=base, timeout=30) as client:
            login = client.post("/auth/login",
                                json={"username": "test-nurse", "password": PASSWORD})
            assert login.status_code == 200
            assert client.get("/doctors").status_code == 200
            code = "made-up-code-that-must-not-be-logged-0000"
            for path in (f"/p/{code}", f"/p/{code}?x=1", f"/p/{code}/more"):
                client.get(path)

        server.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
        server.wait(60)
    finally:
        if server.poll() is None:
            server.kill()
            server.wait()
    logged = output.read_text()
    assert f"Uvicorn running on http://127.0.0.1:{port}" in logged
    assert "Application shutdown complete" in logged
    assert "GET /p/{code} 404" in logged
    assert code not in logged and PASSWORD not in logged
    assert probe.acquire()
    probe.release()
