"""Simulated days run twice: once by a server that never stops, once restarted again and again.

Queue order, flags and estimates must be the same at every step. Patients (registrations,
slots, arrivals, cancellations, consultation lengths) come from the synthetic generator; a
simple staff member calls, finishes, handles emergencies, absences and no-shows. One more doctor
follows a script of no-shows that only the refresh can flag.
"""

from __future__ import annotations

import time as timer
from collections import Counter
from datetime import date, datetime, time, timedelta

import numpy as np
from sqlalchemy import select

from src.backend import queue_store
from src.backend.models import PredictionRun, QueueAction, QueueEvent
from src.data.generator import DoctorDay, load_config
from tests.backend_support import (ADMIN, DOCTOR, MONDAY, NURSE, Desk, db_url,  # noqa: F401
                                   engine, now, reset_database, service, state)
from tests.service_support import ROOT, needs_models

pytestmark = needs_models

DOCTORS = [("D-CAR-01", "Cardiology"), ("D-GYN-01", "Gynecology"), ("D-ONC-01", "Oncology")]
DAYS = [MONDAY, MONDAY + timedelta(days=1)]
# Restart just before these times each day: during an absence, lunch and an emergency, and
# between the steps of the no-show script (10:44 is after a deadline and before its refresh).
RESTARTS = [time(8, 30), time(9, 32), time(9, 37), time(9, 57), time(10, 6), time(10, 16),
            time(10, 27), time(10, 44), time(10, 47), time(11, 7), time(13, 30), time(15, 7),
            time(16, 40)]
REFRESH_EVERY = 5                                                  # minutes

# The first day of a doctor whose six online patients do not turn up. Nothing else happens in
# this queue, so every flag (due 30 minutes after the slot) is saved by a refresh.
NO_SHOW_DOCTOR = "D-CAR-02"
NO_SHOW_SLOTS = [time(9, minute) for minute in range(0, 30, 5)]
NO_SHOW_SCRIPT = [                          # (time, action, which patient)
    (time(10, 1), "confirm_no_show", 0), (time(10, 2), "confirm_no_show", 1),
    (time(10, 3), "confirm_no_show", 2), (time(10, 4), "confirm_no_show", 3),
    (time(10, 11), "restore_no_show", 1), (time(10, 12), "restore_no_show", 2),
    (time(10, 21), "mark_arrived", 1),      # a restored patient who then turns up
    (time(10, 22), "call_next", 1), (time(10, 34), "finish_consultation", 1),
    (time(11, 1), "confirm_no_show", 2),    # flagged again at 10:42, by the 10:45 refresh
]


class NoShowScript:
    doctor = NO_SHOW_DOCTOR

    def __init__(self, desk, counts):
        self.desk, self.counts, self.ids, self.requests = desk, counts, [], 0
        self.pending = list(NO_SHOW_SCRIPT)

    def do(self, action, **args):
        self.requests += 1
        self.counts[f"script_{action}"] += 1
        return self.desk.do(action, actor=NURSE, doctor=self.doctor,
                            request_id=f"script-{self.requests}", **args)

    def book(self) -> None:
        for slot in NO_SHOW_SLOTS:
            result = self.do("book_online", patient_type="New",
                             slot=datetime.combine(MONDAY, slot).isoformat())
            self.ids.append(result["visit_id"])

    def apply_until(self, moment: datetime) -> bool:
        acted = False
        while self.pending and datetime.combine(MONDAY, self.pending[0][0]) <= moment:
            _, action, patient = self.pending.pop(0)
            self.do(action, visit_id=self.ids[patient])
            acted = True
        return acted


def plan_day(cfg, rng, day: date) -> dict:
    """What patients and doctors do: {doctor_id: [(time, kind, key)]}, and each visit's facts."""
    midnight = datetime.combine(day, time())
    plans, facts = {}, {}
    for doctor_id, specialization in DOCTORS:
        sim = DoctorDay(cfg, rng, day, doctor_id, specialization, 1.0)
        sim.create_visits(1.0)
        for number, visit in enumerate(sim.visits, start=1):
            visit.number = number
        sim.run()
        events = [(midnight - timedelta(hours=6), "book", v.number)
                  for v in sim.visits if v.online]
        for v in sim.visits:
            key = (doctor_id, v.number)
            facts[key] = {
                "type": v.recorded_type, "online": v.online,
                "slot": midnight + timedelta(seconds=v.slot) if v.online else None,
                "minutes": (v.end - v.start) / 60 if v.start is not None else 12.0}
            if v.cancelled and v.online and v.cancel_at < 0:
                events.append((midnight - timedelta(hours=5), "cancel", v.number))
                continue
            if not v.online:
                events.append((midnight + timedelta(seconds=v.registration), "register",
                               v.number))
            elif v.arrival is not None:
                events.append((midnight + timedelta(seconds=v.arrival), "arrive", v.number))
            if v.cancelled:
                events.append((midnight + timedelta(seconds=v.cancel_at), "cancel", v.number))
        for clock_time, kind in ((time(8), "schedule"), (time(10, 5), "emergency"),
                                 (time(10, 40), "away"), (time(11, 0), "back"),
                                 (time(15, 0), "emergency")):
            events.append((datetime.combine(day, clock_time), kind, None))
        plans[doctor_id] = sorted(events, key=lambda e: (e[0], e[1], e[2] or 0))
    return {"events": plans, "facts": facts}


class Staff:
    """One doctor-day's staff: applies the plan, then does whatever is due."""

    def __init__(self, desk, fake, doctor_id, day, plan, counts):
        self.desk, self.fake, self.doctor, self.day, self.counts = desk, fake, doctor_id, day, counts
        self.pending = list(plan["events"][doctor_id])
        self.facts = plan["facts"]
        self.ids: dict[int, str] = {}
        self.due: dict[str, datetime] = {}                 # visit or "emergency" -> finish time
        self.out_of_order_done = self.restored = False
        self.requests = 0

    def do(self, action, actor=NURSE, **args):
        self.requests += 1
        self.counts[action] += 1
        return self.desk.do(action, actor=actor, doctor=self.doctor, day=self.day,
                            request_id=f"{self.doctor}-{self.day}-{self.requests}", **args)

    def apply_until(self, moment: datetime) -> bool:
        acted = False
        while self.pending and self.pending[0][0] <= moment:
            when, kind, number = self.pending.pop(0)
            self.fake.local = max(when, self.fake.local) if when.date() == self.day else when
            acted |= self._apply(kind, number)
        self.fake.local = moment
        return acted

    def _apply(self, kind, number) -> bool:
        queue = self.desk.queue(self.doctor, self.day)
        if kind in ("book", "register"):
            facts = self.facts[(self.doctor, number)]
            slot = {"slot": facts["slot"].isoformat()} if kind == "book" else {}
            action = "book_online" if kind == "book" else "register_walk_in"
            self.ids[number] = self.do(action, patient_type=facts["type"], **slot)["visit_id"]
        elif kind == "schedule":
            hours = {"shift_start": "09:00", "shift_end": "17:30",
                     "breaks": [["11:30", "12:00"], ["13:00", "14:00"], ["16:30", "16:45"]]}
            self.desk.registry.set_schedule(self.doctor, self.day, hours, ADMIN,
                                            f"{self.doctor}-{self.day}-schedule")
            self.counts["change_schedule"] += 1
        elif kind == "emergency":
            self.do("report_emergency")
        elif kind in ("away", "back"):
            self.do("report_unavailable" if kind == "away" else "report_available", actor=DOCTOR)
        else:
            visit = queue.visits[self.ids[number]]
            if kind == "cancel" and visit.start is None and not visit.cancelled:
                self.do("cancel", visit_id=visit.visit_id)
            elif kind == "arrive" and visit.arrival is None and not visit.no_show_confirmed:
                late = self.fake.local - visit.slot > timedelta(minutes=15)
                self.counts["late_arrival"] += late
                self.do("mark_arrived", visit_id=visit.visit_id)
            else:
                return False
        return True

    def work(self) -> bool:
        """At most one staff action: whatever is due at the current minute."""
        queue, moment = self.desk.queue(self.doctor, self.day), self.fake.local
        if queue is None:
            return False
        if queue.current is not None and moment >= self.due[queue.current.visit_id]:
            self.do("finish_consultation", visit_id=queue.current.visit_id)
            return True
        if queue.on_emergency and moment >= self.due["emergency"]:
            self.do("finish_emergency")
            return True
        for visit in queue.visits.values():
            if visit.no_show_flagged and moment >= visit.slot + timedelta(minutes=65):
                self.do("confirm_no_show", visit_id=visit.visit_id)
                return True
            if visit.no_show_confirmed and not self.restored \
                    and moment >= visit.slot + timedelta(minutes=80):
                self.restored = True
                self.do("restore_no_show", visit_id=visit.visit_id)
                self.pending.insert(0, (moment + timedelta(minutes=3), "arrive", visit.sequence))
                return True
        return self._call(queue, moment)

    def _call(self, queue, moment) -> bool:
        if queue.current is not None or queue.on_emergency \
                or queue.availability(moment) in ("Off shift", "Unavailable"):
            return False
        if queue.emergencies_pending:
            self.do("start_emergency")
            self.due["emergency"] = moment + timedelta(minutes=18)
            return True
        expected = queue.next_in_line(moment)
        if expected is None:
            return False
        waiting = queue.waiting_visits(moment)
        called = expected
        if not self.out_of_order_done and moment.hour >= 14 and len(waiting) >= 2:
            called = next(v for v in reversed(waiting) if v != expected)
            self.out_of_order_done = True
            self.do("call_out_of_order", visit_id=called, reason="test reason")
        else:
            self.do("call_next", visit_id=called)
        facts = self.facts[(self.doctor, queue.visits[called].sequence)]
        self.due[called] = moment + timedelta(minutes=facts["minutes"])
        return True


def observe(desk, doctor, day, moment):
    queue = desk.queue(doctor, day)
    estimates = desk.estimates(doctor, day)
    return (moment, doctor, queue_store.summary(queue, moment),
            {k: (v.no_show_flagged, v.no_show_confirmed, v.cancelled, v.start, v.end)
             for k, v in queue.visits.items()},
            estimates["computed_at"], estimates["out_of_date"], estimates["rows"])


def run(desk, fake, cfg, restart: bool):
    started, label = timer.perf_counter(), "restarted" if restart else "never stopped"
    trace, counts, finals, restarts = [], Counter(), [], 0
    rng = np.random.default_rng(11)
    for day in DAYS:
        plan = plan_day(cfg, rng, day)
        staff = [Staff(desk, fake, doctor_id, day, plan, counts) for doctor_id, _ in DOCTORS]
        for member in staff:
            member.apply_until(datetime.combine(day, time()) - timedelta(hours=4))
        watched = [doctor_id for doctor_id, _ in DOCTORS]
        script = None
        if day == MONDAY:
            fake.local = datetime.combine(day, time()) - timedelta(hours=6)
            script = NoShowScript(desk, counts)
            script.book()
            watched.append(script.doctor)
        moment = datetime.combine(day, time(8))
        stops = [datetime.combine(day, t) for t in RESTARTS]
        while moment <= datetime.combine(day, time(18)):
            fake.local = moment
            if moment.minute == 0:                        # progress, shown with pytest -s
                print(f"{label}: {moment:%a %H:%M} after {timer.perf_counter() - started:.0f} s, "
                      f"{restarts} restarts", flush=True)
            if restart and moment in stops:
                before = {d: state(desk.queue(d, day)) for d in watched}
                desk.restart()
                restarts += 1
                assert {d: state(desk.queue(d, day)) for d in watched} == before
            acted = set()
            for member in staff:
                if member.apply_until(moment) | member.work():
                    acted.add(member.doctor)
            if script is not None and script.apply_until(moment):
                acted.add(script.doctor)
            refreshed = moment.minute % REFRESH_EVERY == 0
            if refreshed:
                desk.registry.refresh_today()
            for doctor_id in watched:
                if (refreshed or doctor_id in acted) and desk.queue(doctor_id, day) is not None:
                    trace.append(observe(desk, doctor_id, day, moment))
            moment += timedelta(minutes=1)
        finals += [state(desk.queue(d, day)) for d in watched]
    return trace, counts, finals, restarts


def test_a_restarted_server_matches_one_that_never_stopped(engine, service, now):
    cfg = load_config(ROOT / "configs" / "data_config.yaml")
    results = []
    for restart in (False, True):
        reset_database(engine)
        now.set(8)
        desk = Desk(engine, service)
        try:
            results.append(run(desk, now, cfg, restart))
            with desk.registry.sessions() as session:
                flagged_by_refresh = session.scalars(
                    select(QueueAction).join(PredictionRun,
                                             QueueAction.run_after_id == PredictionRun.id)
                    .where(QueueAction.action == "advance_to",
                           PredictionRun.trigger == "refresh")).all()
                script_flags = session.scalars(
                    select(QueueEvent.visit_id)
                    .join(QueueAction, QueueEvent.action_id == QueueAction.id)
                    .join(PredictionRun, QueueAction.run_after_id == PredictionRun.id)
                    .where(QueueEvent.event_type == "no_show_flagged",
                           QueueAction.action == "advance_to",
                           PredictionRun.trigger == "refresh",
                           QueueEvent.visit_id.startswith(f"V-{NO_SHOW_DOCTOR}-"))
                    .order_by(QueueEvent.id)).all()
                patients = list(desk.queue(NO_SHOW_DOCTOR).visits.values())
        finally:
            desk.registry.close()
    (steady, counts, finals, _), (restarted, counts2, finals2, restarts) = results

    assert counts == counts2 and finals == finals2
    assert len(steady) == len(restarted)
    for expected, actual in zip(steady, restarted):
        assert actual == expected, f"differs at {expected[0]} for {expected[1]}"

    needed = ["late_arrival", "restore_no_show", "report_emergency", "start_emergency",
              "report_unavailable", "call_out_of_order", "change_schedule", "confirm_no_show",
              "cancel"]
    assert all(counts[name] > 0 for name in needed), counts
    assert flagged_by_refresh
    # Six patients flagged by the refresh, and the restored third one flagged a second time.
    assert [visit_id[-3:] for visit_id in script_flags] == [
        "001", "002", "003", "004", "005", "006", "003"]
    assert [v.no_show_confirmed for v in patients] == [True, False, True, True, False, False]
    assert [v.no_show_flagged for v in patients] == [False, False, False, False, True, True]
    assert patients[1].arrival and patients[1].start and patients[1].end
    assert counts["script_restore_no_show"] == 2 and counts["script_confirm_no_show"] == 5
    estimates = sum(len(step[6]) for step in steady)
    print(f"\nNo-show script: {len(script_flags)} flags saved by the refresh, "
          f"{counts['script_confirm_no_show']} confirmations, "
          f"{counts['script_restore_no_show']} restores, 1 restored patient seen.")
    print(f"\n{len(DAYS)} days x {len(DOCTORS)} doctors, {restarts} restarts: "
          f"{len(steady):,} steps and {estimates:,} estimates identical. "
          f"No-shows flagged by the refresh: {len(flagged_by_refresh)}. "
          + ", ".join(f"{name} {counts[name]}" for name in needed))
