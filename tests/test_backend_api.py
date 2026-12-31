"""The API: roles, logins, request checks, error codes and the patient link."""

from __future__ import annotations

import logging
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from src.backend.models import (AdminAudit, QueueAction, ScheduleOverride, Session, User,
                                VisitRow)
from src.backend.routes import pages
from tests.api_support import (ACCOUNTS, PASSWORD, Person, api, request_id)  # noqa: F401
from tests.backend_support import (MONDAY, db_url, engine, minutes_later, now,  # noqa: F401
                                   service)
from tests.service_support import needs_models

pytestmark = needs_models

PATIENT_FIELDS = {"token_number", "status", "booked_time", "waiting_range", "patients_ahead",
                  "last_updated", "rough_estimate"}
HOURS = {"shift_start": "09:00", "shift_end": "17:00", "breaks": [["13:00", "14:00"]]}


def count(api, model, *where) -> int:
    with api.registry.sessions() as session:
        return session.scalar(select(func.count()).select_from(model).where(*where))


def code_of(response) -> str:
    return response.json()["error"]["code"]


def walk_in(reception, doctor="D-CAR-01") -> dict:
    return reception.ok("/visits/walk-ins", doctor_id=doctor, patient_type="New")


def book(reception, slot, doctor="D-CAR-01", day=MONDAY) -> dict:
    return reception.ok("/visits/bookings", doctor_id=doctor, patient_type="Follow-up",
                        slot=f"{day}T{slot}")


# ----- roles -----------------------------------------------------------------------------------

VIEW, CARE = {"Reception", "Nurse", "Doctor"}, {"Nurse", "Doctor"}
RECEPTION, ADMIN, EVERYONE = {"Reception"}, {"Admin"}, set(ACCOUNTS)
ID = {"request_id": "api-matrix-0001"}
PATIENT = {**ID, "visit_id": "V-D-CAR-01-20261228-001"}
SCHEDULE = {**ID, "hours": HOURS}
Q, V = "/queues/{doctor_id}/", "/visits/{visit_id}/"

# (method, path): roles allowed, and a well-formed body
MATRIX = {
    ("post", "/auth/logout"): (EVERYONE, None),
    ("get", "/auth/me"): (EVERYONE, None),
    ("get", "/doctors"): (VIEW, None),
    ("get", "/queues/{doctor_id}/{day}"): (VIEW, None),
    ("get", "/predictions/{doctor_id}/{day}"): (VIEW, None),
    ("post", Q + "call-next"): (CARE, PATIENT),
    ("post", Q + "call-out-of-order"): (CARE, {**PATIENT, "reason": "made-up reason"}),
    ("post", Q + "finish-consultation"): (CARE, PATIENT),
    ("post", Q + "emergencies/report"): (CARE, ID),
    ("post", Q + "emergencies/start"): (CARE, ID),
    ("post", Q + "emergencies/finish"): (CARE, ID),
    ("post", Q + "availability/unavailable"): (CARE, ID),
    ("post", Q + "availability/available"): (CARE, ID),
    ("post", "/visits/walk-ins"): (RECEPTION, {**ID, "doctor_id": "D-CAR-01"}),
    ("post", "/visits/bookings"): (RECEPTION, {**ID, "doctor_id": "D-CAR-01",
                                               "slot": f"{MONDAY}T10:00"}),
    ("post", V + "arrive"): (RECEPTION, ID),
    ("post", V + "cancel"): (RECEPTION, ID),
    ("post", V + "confirm-no-show"): (RECEPTION, ID),
    ("post", V + "restore-no-show"): (RECEPTION, ID),
    ("post", V + "new-link"): (RECEPTION, ID),
    ("get", "/admin/users"): (ADMIN, None),
    ("post", "/admin/users"): (ADMIN, {"username": "made-up", "password": PASSWORD,
                                       "role": "Nurse"}),
    ("patch", "/admin/users/{user_id}"): (ADMIN, {"active": True}),
    ("get", "/admin/specialties"): (ADMIN, None),
    ("get", "/admin/doctors"): (ADMIN, None),
    ("post", "/admin/doctors"): (ADMIN, {"doctor_id": "D-CAR-09",
                                         "specialization": "Cardiology"}),
    ("patch", "/admin/doctors/{doctor_id}"): (ADMIN, {"active": True}),
    ("get", "/admin/schedules/{doctor_id}"): (ADMIN, None),
    ("put", "/admin/schedules/{doctor_id}/weekly/{weekday}"): (ADMIN, SCHEDULE),
    ("put", "/admin/schedules/{doctor_id}/dates/{day}"): (ADMIN, SCHEDULE),
    ("get", "/admin/audit/actions"): (ADMIN, None),
    ("get", "/admin/audit/changes"): (ADMIN, None),
}
OPEN = {("post", "/auth/login"), ("get", "/p/{code}"), ("get", "/"),
       ("get", "/patient/{rest}")}             # pages, not API: no role check needed
# /app and /app/{rest} are mounted only when src/frontend/dist exists (so the API still starts
# without a built frontend); they serve the built SPA, not JSON, so they are not part of the
# role matrix either way.
APP_PAGES = {("get", "/app"), ("get", "/app/{rest}")}


def url(path: str, doctor="D-CAR-01") -> str:
    return path.format(doctor_id=doctor, day=MONDAY, weekday=0, user_id=2,
                       visit_id="V-D-CAR-01-20261228-001")


def test_the_matrix_covers_every_endpoint(api):
    found = {(method, path) for path, operations in api.app.openapi()["paths"].items()
             for method in operations}
    assert found - APP_PAGES == set(MATRIX) | OPEN
    assert api.browser().get("/docs").status_code == 404
    assert api.browser().get("/openapi.json").status_code == 404


@pytest.mark.parametrize("role", [None, *ACCOUNTS])
def test_every_role_against_every_endpoint(api, now, role):
    person = None if role is None else api.person(role)
    for (method, path), (roles, body) in MATRIX.items():
        if path == "/auth/logout" and person is not None:
            continue                                        # checked below
        client = api.browser() if person is None else person.client
        response = client.request(method.upper(), url(path), json=body)
        where = f"{role} {method} {path}: {response.status_code} {response.text}"
        if person is None:
            assert response.status_code == 401 and code_of(response) == "not_logged_in", where
        elif role in roles:
            assert response.status_code not in (401, 403, 422, 500, 503), where
        else:
            assert response.status_code == 403 and code_of(response) == "forbidden", where
    if person is not None:
        assert person.client.post("/auth/logout").status_code == 200
        assert person.get("/auth/me").status_code == 401


def test_a_doctor_acts_only_on_their_own_queue(api, now):
    doctor = api.person("Doctor")
    for (method, path), (roles, body) in MATRIX.items():
        if "Doctor" in roles and "{doctor_id}" in path:
            response = doctor.client.request(method.upper(), url(path, "D-GYN-01"), json=body)
            assert response.status_code == 403, f"{method} {path}: {response.text}"
    assert [d["doctor_id"] for d in doctor.get("/doctors").json()] == ["D-CAR-01"]
    assert count(api, QueueAction) == 0


def test_nurses_handle_emergencies_and_availability_for_any_doctor(api, now):
    now.set(9, 0)
    nurse, doctor = api.person("Nurse"), api.person("Doctor")
    for person, name in ((nurse, "D-GYN-01"), (doctor, "D-CAR-01")):
        for path in ("emergencies/report", "emergencies/start", "emergencies/finish",
                     "availability/unavailable", "availability/available"):
            person.ok(f"/queues/{name}/{path}")
    with api.registry.sessions() as session:
        saved = set(session.execute(select(QueueAction.role, User.username)
                                    .join(User, User.id == QueueAction.user_id)).all())
    assert saved == {("Nurse", "test-nurse"), ("Doctor", "test-doctor")}


# ----- request checks --------------------------------------------------------------------------

def test_changes_need_the_csrf_token(api, now):
    reception = api.person("Reception")
    good = reception.client.headers.pop("X-CSRF-Token")
    for token in (None, "wrong", api.person("Nurse").client.headers["X-CSRF-Token"]):
        if token:
            reception.client.headers["X-CSRF-Token"] = token
        response = reception.post("/visits/walk-ins", doctor_id="D-CAR-01")
        assert response.status_code == 403 and code_of(response) == "csrf"
    assert count(api, QueueAction) == 0
    assert reception.get("/auth/me").json()["csrf_token"] == good


def test_unknown_fields_are_refused_on_every_endpoint(api, now):
    people = {role: api.person(role) for role in ACCOUNTS}
    for (method, path), (roles, body) in MATRIX.items():
        person = people[next(iter(sorted(roles)))] if roles != EVERYONE else people["Nurse"]
        if body is not None:
            # "role" is a real field only when an admin writes an account.
            claim = {"is_admin": True} if path.startswith("/admin/users") else {"role": "Admin"}
            for extra in ({"user_id": 4}, claim):
                response = person.client.request(method.upper(), url(path),
                                                 json={**body, **extra})
                assert response.status_code == 422, f"{method} {path}: {response.text}"
        response = person.client.request(method.upper(), url(path) + "?user_id=4", json=body)
        assert response.status_code == 422, f"query on {method} {path}: {response.text}"
    assert people["Nurse"].client.request("GET", "/auth/me", json={"a": 1}).status_code == 422
    assert people["Nurse"].client.post("/auth/logout", json={"a": 1}).status_code == 422
    response = api.browser().post("/auth/login", json={"username": "a", "password": "b",
                                                       "role": "Admin"})
    assert response.status_code == 422
    assert count(api, QueueAction) == 0 and count(api, AdminAudit,
                                                  AdminAudit.user_id.is_not(None)) == 0


def test_an_invalid_request_does_not_repeat_what_was_sent(api):
    response = api.browser().post("/auth/login", json={"username": "a",
                                                       "password": "s3cret-value" * 20})
    assert response.status_code == 422 and code_of(response) == "invalid_request"
    assert "s3cret" not in response.text


def test_only_this_computers_host_names_are_answered(api):
    assert api.browser().get("/auth/me", headers={"host": "evil.example"}).status_code == 400


# ----- logins and sessions ---------------------------------------------------------------------

def login(api, username, password):
    return api.browser().post("/auth/login", json={"username": username, "password": password})


def test_every_refused_login_gets_the_same_answer_and_five_lock_the_account(api, now):
    admin = api.person("Admin")
    admin.client.patch("/admin/users/1", json={"active": False})         # the receptionist
    refused = [login(api, "nobody-here", PASSWORD), login(api, "test-nurse", "wrong-password"),
               login(api, "test-reception", PASSWORD)]
    refused += [login(api, "test-nurse", "wrong-password") for _ in range(4)]
    refused.append(login(api, "test-nurse", PASSWORD))                   # locked now
    assert {(r.status_code, r.text) for r in refused} == {(401, refused[0].text)}
    assert all("set-cookie" not in r.headers for r in refused)
    minutes_later(now, 14)
    assert login(api, "test-nurse", PASSWORD).status_code == 401
    minutes_later(now, 1.01)
    assert login(api, "test-nurse", PASSWORD).status_code == 200


def test_old_failures_are_forgotten(api, now):
    for _ in range(4):
        login(api, "test-nurse", "wrong-password")
    minutes_later(now, 16)
    for _ in range(4):
        login(api, "test-nurse", "wrong-password")
    assert login(api, "test-nurse", PASSWORD).status_code == 200


def test_one_address_is_limited(api, now):
    for number in range(20):
        assert login(api, f"guess-{number}", "wrong-password").status_code == 401
    response = login(api, "test-nurse", PASSWORD)
    assert response.status_code == 429 and code_of(response) == "too_many_attempts"
    minutes_later(now, 15.01)
    assert login(api, "test-nurse", PASSWORD).status_code == 200


def test_the_session_cookie_and_what_is_stored(api, now):
    response = login(api, "test-nurse", PASSWORD)
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "max-age=43200" in cookie
    token = response.cookies["waitwise_session"]
    with api.registry.sessions() as session:
        stored = session.scalar(select(Session))
        hashes = session.scalars(select(User.password_hash)).all()
    assert token not in (stored.token_hash, stored.csrf_hash)
    assert all(value.startswith("$argon2id$") and PASSWORD not in value for value in hashes)


def test_sessions_expire_when_idle_and_after_twelve_hours(api, now):
    now.set(6, 0)
    nurse, idle = api.person("Nurse"), api.person("Nurse")
    for _ in range(23):                                   # used every 29 minutes: 11 h 7 min
        minutes_later(now, 29)
        assert nurse.get("/auth/me").status_code == 200
    assert idle.get("/auth/me").status_code == 401
    minutes_later(now, 29)
    assert nurse.get("/auth/me").status_code == 200       # 11 h 36 min
    minutes_later(now, 24)
    assert nurse.get("/auth/me").status_code == 401       # 12 h


def test_thirty_minutes_idle_ends_a_session(api, now):
    nurse = api.person("Nurse")
    minutes_later(now, 30)
    assert nurse.get("/auth/me").status_code == 200
    minutes_later(now, 30.1)
    assert nurse.get("/auth/me").status_code == 401


@pytest.mark.parametrize("change", [{"password": "another-made-up-1"}, {"role": "Reception"},
                                    {"active": False}], ids=["password", "role", "inactive"])
def test_a_changed_account_loses_its_sessions(api, now, change):
    admin, nurse, other = api.person("Admin"), api.person("Nurse"), api.person("Doctor")
    assert admin.client.patch("/admin/users/2", json=change).status_code == 200
    assert nurse.get("/auth/me").status_code == 401
    assert other.get("/auth/me").status_code == 200


def test_the_last_active_admin_stays(api, now):
    admin = api.person("Admin")
    for change in ({"active": False}, {"role": "Nurse"}):
        response = admin.client.patch("/admin/users/4", json=change)
        assert response.status_code == 409 and "last active admin" in response.text
    second = admin.client.post("/admin/users", json={
        "username": "second-admin", "password": PASSWORD, "role": "Admin"}).json()
    assert admin.client.patch("/admin/users/4", json={"role": "Nurse"}).status_code == 200
    other = Person(api, "second-admin")
    assert other.client.patch(f"/admin/users/{second['id']}",
                              json={"active": False}).status_code == 409


def test_accounts_are_validated_and_audited(api, now):
    admin = api.person("Admin")
    for body in ({"username": "test-nurse", "password": PASSWORD, "role": "Nurse"},
                 {"username": "short-one", "password": "too-short", "role": "Nurse"},
                 {"username": "doc-less", "password": PASSWORD, "role": "Doctor"},
                 {"username": "not-a-doc", "password": PASSWORD, "role": "Nurse",
                  "doctor_id": "D-CAR-01"},
                 {"username": "boss", "password": PASSWORD, "role": "Owner"}):
        response = admin.client.post("/admin/users", json=body)
        assert response.status_code == 409 and code_of(response) == "rejected", response.text
    admin.client.patch("/admin/users/2", json={"password": "another-made-up-1"})
    listed = admin.get("/admin/users").text
    changes = admin.get("/admin/audit/changes").text
    assert "password_changed" in changes
    for text in (listed, changes):
        assert "made-up" not in text and "argon2" not in text


# ----- error codes -----------------------------------------------------------------------------

def test_errors_can_be_told_apart(api, now, monkeypatch):
    now.set(9, 0)
    reception, nurse = api.person("Reception"), api.person("Nurse")
    first, second = walk_in(reception), walk_in(reception)
    rejected = nurse.post("/queues/D-CAR-01/finish-consultation", visit_id=first["visit_id"])
    stale = nurse.post("/queues/D-CAR-01/call-next", visit_id=second["visit_id"])
    body = {"request_id": "api-reused-0001", "visit_id": first["visit_id"]}
    assert nurse.client.post("/queues/D-CAR-01/call-next", json=body).status_code == 200
    reused = nurse.client.post("/queues/D-CAR-01/finish-consultation", json=body)

    def fail(session):
        raise RuntimeError("password=hunter2 host=internal")
    monkeypatch.setattr(api.registry, "_commit", fail)
    body = {"request_id": "api-retry-0001", "visit_id": first["visit_id"]}
    unknown = nurse.client.post("/queues/D-CAR-01/finish-consultation", json=body)
    monkeypatch.undo()

    found = [(r.status_code, code_of(r)) for r in (rejected, stale, reused, unknown)]
    assert found == [(409, "rejected"), (409, "stale_next_patient"), (409, "request_id_reused"),
                     (503, "not_confirmed")]
    assert "hunter2" not in unknown.text and "same request_id" in unknown.text
    assert nurse.client.post("/queues/D-CAR-01/finish-consultation", json=body).status_code == 200


def test_internal_errors_are_never_returned(api, now, monkeypatch):
    nurse = api.person("Nurse")

    def fail(*args, **kwargs):
        raise RuntimeError("hunter2 at C:/secret/path")
    monkeypatch.setattr(api.registry, "view", fail)
    response = nurse.get(f"/queues/D-CAR-01/{MONDAY}")
    assert response.status_code == 500 and code_of(response) == "internal"
    assert "hunter2" not in response.text
    monkeypatch.undo()
    api.registry.lock.release()                          # someone else takes the lock
    from src.backend.db import ServerLock
    other = ServerLock(api.engine)
    assert other.acquire()
    response = nurse.get(f"/queues/D-CAR-01/{MONDAY}")
    other.release()
    assert response.status_code == 503 and code_of(response) == "unavailable"
    assert "lock" not in response.text


def test_a_model_failure_reason_is_trimmed_for_staff(api, now, monkeypatch):
    now.set(9, 0)

    def fail(*args, **kwargs):
        raise ValueError("internal detail 1234")
    monkeypatch.setattr(api.service, "score_snapshots", fail)
    reception = api.person("Reception")
    visit = walk_in(reception)
    response = reception.get(f"/predictions/D-CAR-01/{MONDAY}")
    assert response.json()["rows"][0]["reason"] == "model prediction failed"
    assert "1234" not in response.text
    page = api.patient(visit["patient_link"]).json()
    assert page["rough_estimate"] and page["waiting_range"]


# ----- estimates follow the live queue ---------------------------------------------------------

def test_a_called_or_cancelled_patient_loses_the_estimate_at_once(api, now, monkeypatch):
    now.set(9, 0)
    reception, nurse = api.person("Reception"), api.person("Nurse")
    called, cancelled, waiting = (walk_in(reception) for _ in range(3))
    path = f"/predictions/D-CAR-01/{MONDAY}"
    assert len(nurse.get(path).json()["rows"]) == 3
    monkeypatch.setattr(api.registry, "_recalculate", lambda *args: None)     # not done yet
    nurse.ok("/queues/D-CAR-01/call-next", visit_id=called["visit_id"])
    reception.ok(f"/visits/{cancelled['visit_id']}/cancel")
    result = nurse.get(path).json()
    assert not result["out_of_date"]                      # still within the grace period
    assert [r["visit_id"] for r in result["rows"]] == [waiting["visit_id"]]
    assert result["rows"][0]["patients_ahead"] == 1       # the one in consultation
    pages = [api.patient(v["patient_link"]).json() for v in (called, cancelled, waiting)]
    assert [p["status"] for p in pages] == ["in_consultation", "cancelled", "waiting"]
    assert [p["waiting_range"] is None for p in pages] == [True, True, False]
    assert [p["patients_ahead"] for p in pages] == [None, None, 1]


# ----- the patient link ------------------------------------------------------------------------

def test_the_patient_page_shows_only_the_patients_own_visit(api, now):
    now.set(9, 0)
    reception, nurse = api.person("Reception"), api.person("Nurse")
    other = walk_in(reception)
    mine = walk_in(reception)
    booked = book(reception, "11:00")
    nurse.ok("/queues/D-CAR-01/call-next", visit_id=other["visit_id"])
    response = api.patient(mine["patient_link"])
    page = response.json()
    assert set(page) == PATIENT_FIELDS
    assert (page["token_number"], page["status"], page["patients_ahead"]) == (2, "waiting", 1)
    assert set(page["waiting_range"]) == {"from", "to"} and len(page["waiting_range"]["to"]) == 5
    assert page["booked_time"] is None and not page["rough_estimate"]
    for hidden in (other["visit_id"], mine["visit_id"], booked["visit_id"], "D-CAR-01",
                   "Cardiology", "rule_based", "reason", "walk", "New"):
        assert hidden not in response.text
    page = api.patient(booked["patient_link"]).json()
    assert (page["status"], page["booked_time"]) == ("booked", f"{MONDAY}T11:00:00")
    assert page["waiting_range"] is None and page["patients_ahead"] is None
    assert api.browser().post(mine["patient_link"]).status_code == 405


def test_wrong_expired_and_replaced_links_get_the_same_answer(api, now):
    now.set(9, 0)
    reception = api.person("Reception")
    visit = walk_in(reception)
    old = visit["patient_link"]
    body = {"request_id": "api-newlink-001"}
    new = reception.client.post(f"/visits/{visit['visit_id']}/new-link", json=body).json()
    again = reception.client.post(f"/visits/{visit['visit_id']}/new-link", json=body).json()
    assert new == again and new["patient_link"] != old            # a double click is safe
    assert api.patient(new["patient_link"]).status_code == 200
    replaced = api.patient(old)
    wrong = api.patient("/p/" + "A" * 43)
    long = api.patient("/p/" + "A" * 500)
    now.set(23, 59)
    assert api.patient(new["patient_link"]).status_code == 200
    now.set(0, 0, day=MONDAY + timedelta(days=1))
    expired = api.patient(new["patient_link"])
    answers = {(r.status_code, r.text) for r in (replaced, wrong, long, expired)}
    assert answers == {(404, wrong.text)} and wrong.json()["error"]["code"] == "link_not_valid"
    for response in (replaced, wrong, long, expired):
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["referrer-policy"] == "no-referrer"
    reception = api.person("Reception")
    response = reception.post(f"/visits/{visit['visit_id']}/new-link")
    assert response.status_code == 409 and "over" in response.text


def test_a_retried_booking_returns_the_same_link_and_only_its_hash_is_stored(api, now):
    reception = api.person("Reception")
    body = {"request_id": "api-booking-001", "doctor_id": "D-CAR-01", "slot": f"{MONDAY}T10:00"}
    first = reception.client.post("/visits/bookings", json=body).json()
    again = reception.client.post("/visits/bookings", json=body).json()
    assert first == again
    code = first["patient_link"].removeprefix("/p/")
    assert len(code) >= 40
    with api.registry.sessions() as session:
        visit = session.scalar(select(VisitRow))
        saved = session.scalars(select(QueueAction)).all()
    assert visit.link_hash and visit.link_hash != code
    assert code not in str([(a.args, a.result, a.queue_after) for a in saved])


def test_the_range_is_hidden_when_out_of_date(api, now):
    now.set(9, 0)
    reception = api.person("Reception")
    visit = walk_in(reception)
    shown = api.patient(visit["patient_link"]).json()
    assert shown["waiting_range"]
    minutes_later(now, 3.1)
    stale = api.patient(visit["patient_link"]).json()
    assert stale["waiting_range"] is None and not stale["rough_estimate"]
    assert stale["last_updated"] == shown["last_updated"]
    api.registry.refresh_today()
    assert api.patient(visit["patient_link"]).json()["waiting_range"]


def test_a_new_doctor_gives_a_rough_estimate(api, now):
    admin, reception = api.person("Admin"), api.person("Reception")
    assert admin.client.post("/admin/doctors", json={
        "doctor_id": "D-CAR-09", "specialization": "Cardiology"}).status_code == 200
    response = admin.client.put("/admin/schedules/D-CAR-09/weekly/0",
                                json={"request_id": "api-weekly-0001", "hours": HOURS})
    assert response.status_code == 200, response.text
    now.set(9, 0)
    reception = api.person("Reception")                  # the 08:00 session has idled out
    visit = walk_in(reception, "D-CAR-09")
    response = api.patient(visit["patient_link"])
    assert response.json()["rough_estimate"] and response.json()["waiting_range"]
    assert "training data" not in response.text


def test_link_codes_are_never_logged(api, now, caplog):
    caplog.set_level(logging.DEBUG)
    now.set(9, 0)
    reception = api.person("Reception")
    visit = walk_in(reception)
    link = visit["patient_link"]
    for path in (link, link + "/extra", link + "/", link + "?from=sms", "/P" + link[2:],
                 "/p//" + link[3:]):
        api.patient(path)
    replaced = reception.ok(f"/visits/{visit['visit_id']}/new-link")["patient_link"]
    api.patient(replaced)
    api.patient(link)
    api.registry.refresh_today()
    # httpx is the test's own browser, not the server.
    logged = [r.getMessage() + str(r.exc_info or "") for r in caplog.records
              if not r.name.startswith(("httpx", "httpcore"))]
    assert any("GET /p/{code} 200" in line for line in logged)
    for code in (link[3:], replaced[3:]):
        assert not [line for line in logged if code in line]


# ----- hours and audit -------------------------------------------------------------------------

def test_weekly_hours_change_only_dates_without_a_queue(api, now):
    admin, reception = api.person("Admin"), api.person("Reception")
    next_week, later = MONDAY + timedelta(days=7), MONDAY + timedelta(days=14)
    book(reception, "09:30", day=next_week)
    late = {"shift_start": "10:00", "shift_end": "17:00", "breaks": []}
    body = {"request_id": "api-weekly-0002", "hours": late}
    path = "/admin/schedules/D-CAR-01/weekly/0"
    for _ in range(2):                                        # a double click
        response = admin.client.put(path, json=body)
        assert response.json() == {"dates_with_a_queue": [str(next_week)]}
    assert count(api, AdminAudit, AdminAudit.action == "set_weekly_hours") == 1
    book(reception, "09:35", day=next_week)                   # keeps the old hours
    response = reception.post("/visits/bookings", doctor_id="D-CAR-01", slot=f"{later}T09:30")
    assert response.status_code == 409 and "not seeing" in response.text
    shown = admin.get("/admin/schedules/D-CAR-01").json()
    assert shown["weekly"][0]["hours"] == late
    assert [d["date"] for d in shown["dates"]] == [str(next_week)]
    # one date at a time, and only if no booking is stranded
    one = f"/admin/schedules/D-CAR-01/dates/{next_week}"
    response = admin.client.put(one, json={"request_id": "api-date-00001", "hours": late})
    assert response.status_code == 409 and "09:30" in response.text
    # a weekday off
    body = {"request_id": "api-weekly-0003", "hours": None}
    assert admin.client.put(path, json=body).status_code == 200
    response = reception.post("/visits/bookings", doctor_id="D-CAR-01", slot=f"{later}T10:30")
    assert response.status_code == 409 and "does not work" in response.text
    book(reception, "09:40", day=next_week)
    body = {"request_id": "api-weekly-0004", "hours": {**HOURS, "shift_end": "08:00"}}
    response = admin.client.put(path, json=body)
    assert response.status_code == 409 and "invalid hours" in response.text
    assert count(api, ScheduleOverride) == 1


def test_an_admin_can_deactivate_a_doctor_and_read_the_audit_history(api, now):
    now.set(9, 0)
    admin, reception, nurse = (api.person(r) for r in ("Admin", "Reception", "Nurse"))
    first = walk_in(reception)
    nurse.ok("/queues/D-CAR-01/call-next", visit_id=first["visit_id"])
    reception_walk_in = walk_in(reception)
    nurse.ok("/queues/D-CAR-01/finish-consultation", visit_id=first["visit_id"])
    admin.client.patch("/admin/doctors/D-CAR-01", json={"active": False})
    response = reception.post("/visits/walk-ins", doctor_id="D-CAR-01")
    assert response.status_code == 409 and "inactive" in response.text
    nurse.ok("/queues/D-CAR-01/call-next", visit_id=reception_walk_in["visit_id"])

    actions = admin.get("/admin/audit/actions?limit=2").json()
    assert [(a["action"], a["username"], a["role"]) for a in actions] == [
        ("call_next", "test-nurse", "Nurse"), ("finish_consultation", "test-nurse", "Nurse")]
    assert actions[0]["queue_before"]["waiting"] and actions[0]["prediction_run_after"]
    older = admin.get(f"/admin/audit/actions?before_id={actions[1]['id']}").json()
    assert [a["action"] for a in older] == ["register_walk_in", "call_next", "register_walk_in"]
    assert admin.get("/admin/audit/changes").json()[0]["action"] == "update_doctor"
    assert admin.get("/admin/audit/actions?limit=0").status_code == 422


def test_an_oversized_request_is_refused(api):
    response = api.browser().post("/auth/login", json={"username": "a", "password": "x" * 100_000})
    assert response.status_code == 413 and code_of(response) == "too_large"
    assert response.headers["cache-control"] == "no-store"
    chunked = api.browser().post("/auth/login", content=iter([b"{}"]),
                                 headers={"content-type": "application/json"})
    assert chunked.status_code == 422                # no length to check the size against


# ----- Phase 4A: today's hospital date, the idle/auto-refresh header, and stricter 422s --------

def test_today_is_reported_and_moves_at_midnight(api, now):
    now.set(23, 0)
    reception = api.person("Reception")
    logged_in = login(api, "test-reception", PASSWORD)
    assert logged_in.json()["today"] == str(MONDAY)
    assert reception.get("/auth/me").json()["today"] == str(MONDAY)
    assert reception.get(f"/queues/D-CAR-01/{MONDAY}").json()["today"] == str(MONDAY)
    tomorrow = MONDAY + timedelta(days=1)
    for minutes, expected in ((25, MONDAY), (25, MONDAY), (25, tomorrow)):   # 23:00 -> 00:15
        minutes_later(now, minutes)                     # each real GET keeps the session alive
        assert reception.get("/auth/me").json()["today"] == str(expected)
    assert reception.get(f"/queues/D-CAR-01/{tomorrow}").json()["today"] == str(tomorrow)


def test_auto_refresh_header_does_not_extend_idle_but_real_gets_do(api, now):
    nurse = api.person("Nurse")
    for _ in range(6):                                # 6 * 5 min = 30 min, all tagged auto
        minutes_later(now, 5)
        response = nurse.client.get("/auth/me", headers={"X-Auto-Refresh": "1"})
        assert response.status_code == 200             # none of this extended the idle clock
    minutes_later(now, 5)                              # 35 min since login: idle now, untagged
    assert nurse.get("/auth/me").status_code == 401

    steady = api.person("Nurse")
    minutes_later(now, 25)
    assert steady.get("/auth/me").status_code == 200   # a real (untagged) GET keeps it alive
    minutes_later(now, 25)
    assert steady.get("/auth/me").status_code == 200


def test_the_auto_refresh_header_is_ignored_on_anything_but_get(api, now):
    reception = api.person("Reception")
    for _ in range(7):
        minutes_later(now, 5)
        response = reception.client.post("/visits/walk-ins", json={
            "request_id": request_id(), "doctor_id": "D-CAR-01"},
            headers={"X-Auto-Refresh": "1"})            # a write, tagged auto by mistake
        assert response.status_code == 200
    assert reception.get("/auth/me").status_code == 200  # still alive: writes always count


@pytest.mark.parametrize("field,value", [
    ("username", "ba\x00d"), ("password", "ba\x00d-password"),
])
def test_a_nul_byte_in_login_fields_is_refused_cleanly(api, field, value):
    body = {"username": "test-nurse", "password": PASSWORD, field: value}
    response = login(api, body["username"], body["password"])
    assert response.status_code == 422 and code_of(response) == "invalid_request"


def test_a_nul_byte_in_a_reason_is_refused_cleanly(api, now):
    nurse, reception = api.person("Nurse"), api.person("Reception")
    visit = walk_in(reception)
    response = nurse.post("/queues/D-CAR-01/call-out-of-order", visit_id=visit["visit_id"],
                          reason="bad\x00reason")
    assert response.status_code == 422 and code_of(response) == "invalid_request"
    assert count(api, QueueAction) == 1                # only the walk-in; nothing else saved


@pytest.mark.parametrize("doctor_id", ["D-CAR%0001", "D-CAR-01%00"])
def test_a_nul_byte_in_a_path_id_is_refused_cleanly(api, now, doctor_id):
    # %00 is how a real client would send a NUL byte in a path segment.
    nurse = api.person("Nurse")
    response = nurse.client.get(f"/queues/{doctor_id}/{MONDAY}")
    assert response.status_code in (404, 422) and response.status_code != 503
    assert "\x00" not in response.text


@pytest.mark.parametrize("slot", [
    "9999-12-31T23:59:00+00:00",                        # overflows forward in +05:30
    "0001-01-01T00:00:00+10:00",                         # underflows backward in +05:30
])
def test_an_extreme_booking_with_a_time_zone_is_refused_cleanly(api, slot):
    reception = api.person("Reception")
    response = reception.post("/visits/bookings", doctor_id="D-CAR-01", slot=slot)
    assert response.status_code == 422 and code_of(response) == "invalid_request"


def test_an_extreme_booking_without_a_time_zone_is_an_ordinary_rejection(api):
    reception = api.person("Reception")
    response = reception.post("/visits/bookings", doctor_id="D-CAR-01", slot="9999-12-31T10:00:00")
    assert response.status_code == 409 and "14 days" in response.text    # no overflow, no crash


def test_root_redirects_to_the_app(api):
    response = api.browser().get("/", follow_redirects=False)
    assert response.status_code in (302, 307) and response.headers["location"] == "/app/"


def test_the_patient_page_placeholder_needs_no_login_and_never_echoes_the_code(api):
    response = api.browser().get("/patient/some-code-value")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "some-code-value" not in response.text


def test_a_nul_byte_in_the_app_path_is_refused_cleanly(api):
    # %00 is how a real client would send a NUL byte in a path segment; the frontend's SPA
    # fallback route must not crash resolving it into a filesystem path.
    response = api.browser().get("/app/%00")
    assert response.status_code == 404
    assert "\x00" not in response.text


def test_pages_carry_a_strict_content_security_policy(api):
    for path in ("/", "/patient/x"):
        response = api.browser().get(path, follow_redirects=False)
        csp = response.headers.get("content-security-policy")
        assert csp and "default-src 'self'" in csp and "frame-ancestors 'none'" in csp


# ----- Phase 4B Part A -------------------------------------------------------------------------

def test_the_queue_says_the_last_bookable_day_and_who_is_next_due(api, now):
    now.set(9, 5)
    reception = api.person("Reception")
    booked = reception.ok("/visits/bookings", doctor_id="D-CAR-01", patient_type=None,
                          slot=f"{MONDAY}T10:30:00")
    queue = reception.get(f"/queues/D-CAR-01/{MONDAY}").json()
    assert queue["last_bookable_day"] == "2027-01-11"
    assert queue["next_due"] is None                                  # not arrived yet
    reception.ok(f"/visits/{booked['visit_id']}/arrive")
    queue = reception.get(f"/queues/D-CAR-01/{MONDAY}").json()
    assert queue["next_visit_id"] is None
    assert queue["next_due"] == {"visit_id": booked["visit_id"], "token_number": 1,
                                 "booked_time": f"{MONDAY}T10:30:00"}


def test_the_patient_page_is_the_built_file_or_a_plain_notice(api, monkeypatch, tmp_path):
    monkeypatch.setattr(pages, "DIST", tmp_path)
    missing = api.browser().get("/patient/abc")
    assert missing.status_code == 200 and "ask the reception desk" in missing.text
    (tmp_path / "patient.html").write_text("<!doctype html><p>built patient page</p>", "utf-8")
    built = api.browser().get("/patient/abc")
    assert "built patient page" in built.text
    assert built.headers["cache-control"] == "no-store"
    assert built.headers["referrer-policy"] == "no-referrer"
    assert "default-src 'self'" in built.headers["content-security-policy"]


def test_the_patient_code_is_not_logged(api, caplog):
    with caplog.at_level("INFO"):
        api.browser().get("/patient/very-secret-code")
        api.browser().get("/p/very-secret-code")
    ours = [r.getMessage() for r in caplog.records if r.name.startswith("waitwise")]
    assert ours and not any("very-secret-code" in message for message in ours)


@pytest.mark.parametrize("ending", ["idle", "still signed in"])
def test_patient_routes_neither_extend_nor_end_a_staff_session(api, now, ending):
    now.set(9, 0)
    reception = api.person("Reception")
    link = reception.ok("/visits/walk-ins", doctor_id="D-CAR-01")["patient_link"]
    now.set(9, 25)
    assert reception.client.get(f"/patient/{link.removeprefix('/p/')}").status_code == 200
    assert reception.client.get(link).status_code == 200            # with the staff cookie
    if ending == "idle":
        now.set(9, 35)                    # 35 minutes after the last staff request
        assert reception.get("/auth/me").status_code == 401
    else:
        now.set(9, 29)
        assert reception.get("/auth/me").status_code == 200


# ----- Phase 4B Part B -------------------------------------------------------------------------

@pytest.mark.parametrize("path", ["/patient/abc/", "/patient/", "/patient/a/b",
                                  "/patient/abc%20def", "/patient/" + "x" * 200])
def test_every_address_under_patient_gets_the_page_not_json(api, monkeypatch, tmp_path, path):
    monkeypatch.setattr(pages, "DIST", tmp_path)
    (tmp_path / "patient.html").write_text("<!doctype html><p>built patient page</p>", "utf-8")
    response = api.browser().get(path, follow_redirects=False)
    assert response.status_code == 200 and "built patient page" in response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"


def test_the_admin_can_list_the_specialties(api):
    assert api.person("Admin").get("/admin/specialties").json() == [
        "Cardiology", "Gynecology", "Oncology"]


def test_the_history_gives_token_numbers_and_local_times(api, now):
    now.set(9, 0)
    admin, reception, nurse = (api.person(r) for r in ("Admin", "Reception", "Nurse"))
    booked = reception.ok("/visits/bookings", doctor_id="D-CAR-01", patient_type=None,
                          slot=f"{MONDAY}T09:30:00")
    walk_in(reception)
    reception.ok(f"/visits/{booked['visit_id']}/new-link")
    now.set(10, 5)                                       # past the 30-minute no-show limit
    admin, nurse = api.person("Admin"), api.person("Nurse")    # sessions idle out
    nurse.ok("/queues/D-CAR-01/emergencies/report")      # an action that flags on the way
    api.registry.refresh_today()

    actions = {a["action"]: a for a in admin.get("/admin/audit/actions").json()}
    assert actions["book_online"]["token_number"] == 1
    assert actions["book_online"]["booked_time"] == f"{MONDAY}T09:30:00"
    assert actions["register_walk_in"]["token_number"] == 2
    assert [a["no_show_flagged"] for a in actions.values() if a["no_show_flagged"]] == [[1]]
    link = next(c for c in admin.get("/admin/audit/changes").json() if c["action"] == "new_link")
    assert (link["token_number"], link["doctor_id"], link["date"]) == (1, "D-CAR-01",
                                                                      str(MONDAY))


def test_the_history_gives_changed_hours_in_hospital_time(api, now):
    now.set(8, 0)
    admin, reception = api.person("Admin"), api.person("Reception")
    walk_in(reception)
    body = {"request_id": "api-hours-history-1", "hours": HOURS}
    assert admin.client.put(f"/admin/schedules/D-CAR-01/dates/{MONDAY}",
                            json=body).status_code == 200
    changed = admin.get("/admin/audit/actions").json()[0]
    assert changed["action"] == "change_schedule" and changed["hours"] == {
        "shift_start": HOURS["shift_start"], "shift_end": HOURS["shift_end"],
        "breaks": [list(pair) for pair in HOURS["breaks"]]}
