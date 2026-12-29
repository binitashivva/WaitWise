"""One working day through the real API, with restarts, checking every patient link at each
stage. Made-up patients only."""

from __future__ import annotations

from datetime import timedelta

from tests.api_support import ACCOUNTS, Person, api  # noqa: F401
from tests.backend_support import MONDAY, db_url, engine, now, service  # noqa: F401
from tests.service_support import needs_models

pytestmark = needs_models

FIELDS = {"token_number", "status", "booked_time", "waiting_range", "patients_ahead",
          "last_updated", "rough_estimate"}
QUEUE = f"/queues/D-CAR-01/{MONDAY}"


class Day:
    def __init__(self, api, now):
        self.api, self.now = api, now
        self.links, self.ids, self.expected = {}, {}, {}
        self.stages = 0
        now.set(7, 50)
        self.reception, self.nurse = api.person("Reception"), api.person("Nurse")

    def at(self, hour: int, minute: int) -> None:
        """Move the clock, run the minute timer, and log in again whoever idled out."""
        self.now.set(hour, minute)
        for role, name in (("Reception", "reception"), ("Nurse", "nurse")):
            if getattr(self, name).get("/auth/me").status_code != 200:
                setattr(self, name, Person(self.api, ACCOUNTS[role][0]))
        self.api.registry.refresh_today()

    def add(self, who: str, slot: str | None = None) -> None:
        path = "/visits/walk-ins" if slot is None else "/visits/bookings"
        body = {"doctor_id": "D-CAR-01", "patient_type": "New"}
        if slot is not None:
            body["slot"] = f"{MONDAY}T{slot}"
        result = self.reception.ok(path, **body)
        self.links[who], self.ids[who] = result["patient_link"], result["visit_id"]
        self.expected[who] = "waiting" if slot is None else "booked"

    def visit(self, who: str, action: str) -> None:
        self.reception.ok(f"/visits/{self.ids[who]}/{action}")

    def queue(self) -> dict:
        response = self.nurse.get(QUEUE)
        assert response.status_code == 200, response.text
        return response.json()

    def next_is(self) -> str | None:
        visit_id = self.queue()["next_visit_id"]
        return next((who for who, v in self.ids.items() if v == visit_id), None)

    def do(self, path: str, who: str | None = None, **body) -> None:
        if who is not None:
            body["visit_id"] = self.ids[who]
        self.nurse.ok(f"/queues/D-CAR-01/{path}", **body)

    def check(self) -> dict:
        """Every link shows exactly its own patient, in step with the staff's view."""
        self.stages += 1
        staff = {v["visit_id"]: v for v in self.queue()["visits"]}
        pages = {}
        for who, link in self.links.items():
            response = self.api.patient(link)
            page = pages[who] = response.json()
            where = f"stage {self.stages} at {self.now.local:%H:%M}, {who}: {response.text}"
            assert response.status_code == 200 and set(page) == FIELDS, where
            assert all(visit_id not in response.text for visit_id in self.ids.values()), where
            mine = staff[self.ids[who]]
            assert page["status"] == self.expected[who] == mine["status"], where
            assert page["token_number"] == mine["token_number"], where
            assert page["patients_ahead"] == mine["patients_ahead"], where
            assert (page["waiting_range"] is not None) == (page["status"] == "waiting"), where
            assert (page["patients_ahead"] is not None) == (page["status"] == "waiting"), where
        return pages


def test_a_full_day_through_the_api(api, now):
    day = Day(api, now)

    for who, slot in (("A", "09:00"), ("B", "09:30"), ("C", "10:00")):      # booked early
        day.add(who, slot)
    day.check()

    day.at(8, 50)
    day.visit("A", "arrive")
    day.expected["A"] = "waiting"
    day.at(8, 55)
    day.add("W1")
    assert day.check()["W1"]["patients_ahead"] == 1

    day.at(9, 0)
    assert day.next_is() == "A"
    day.do("call-next", "A")
    day.expected["A"] = "in_consultation"
    day.add("W2")
    assert day.check()["W2"]["patients_ahead"] == 2
    day.at(9, 12)
    day.do("finish-consultation", "A")
    day.expected["A"] = "seen"
    day.check()

    day.at(9, 13)                                                           # an emergency
    day.do("emergencies/report")
    day.do("emergencies/start")
    assert day.queue()["on_emergency"] and day.next_is() is None
    refused = day.nurse.post("/queues/D-CAR-01/call-next", visit_id=day.ids["W1"])
    assert refused.json()["error"]["code"] == "stale_next_patient"
    day.check()
    day.at(9, 25)
    day.do("emergencies/finish")
    day.check()

    before = day.queue()
    api.restart(day.reception, day.nurse)
    day.at(9, 26)
    after = day.queue()
    assert after["visits"] == before["visits"]
    day.check()

    day.at(9, 31)                                   # B is due but has not come
    assert day.next_is() == "W1"
    day.do("call-next", "W1")
    day.expected["W1"] = "in_consultation"
    day.check()
    day.at(9, 40)
    day.do("finish-consultation", "W1")
    day.expected["W1"] = "seen"
    day.check()

    day.at(9, 42)                                                           # the doctor is away
    day.do("availability/unavailable")
    assert day.queue()["doctor_status"] == "Unavailable" and day.next_is() is None
    day.check()
    day.at(9, 50)
    day.do("availability/available")
    day.check()

    day.at(10, 5)                                                           # the no-show
    flagged = next(v for v in day.queue()["visits"] if v["visit_id"] == day.ids["B"])
    assert flagged["no_show_flagged"]
    day.check()
    day.visit("B", "confirm-no-show")
    day.expected["B"] = "no_show"
    day.check()
    day.visit("B", "restore-no-show")
    day.expected["B"] = "booked"
    day.check()

    api.restart(day.reception, day.nurse)
    day.at(10, 6)
    day.check()
    for who in ("B", "C"):
        day.visit(who, "arrive")
        day.expected[who] = "waiting"
    day.add("W3")
    day.visit("W3", "cancel")
    day.expected["W3"] = "cancelled"
    day.check()

    assert day.next_is() == "C"                     # on time for 10:00
    day.do("call-out-of-order", "W2", reason="made-up reason")
    day.expected["W2"] = "in_consultation"
    day.check()
    day.at(10, 15)
    day.do("finish-consultation", "W2")
    day.expected["W2"] = "seen"
    minute = 15
    for _ in range(2):
        who = day.next_is()
        day.do("call-next", who)
        day.expected[who] = "in_consultation"
        day.check()
        minute += 10
        day.at(10, minute)
        day.do("finish-consultation", who)
        day.expected[who] = "seen"
        day.check()
    assert day.next_is() is None

    api.restart(day.reception, day.nurse)
    day.at(10, 40)
    day.check()
    assert set(day.expected.values()) == {"seen", "cancelled"}

    day.now.set(0, 0, day=MONDAY + timedelta(days=1))                       # links expire
    for link in day.links.values():
        assert day.api.patient(link).json()["error"]["code"] == "link_not_valid"
    print(f"\n{len(day.links)} patients, {day.stages} stages checked, 3 restarts")
