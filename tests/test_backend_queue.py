"""Saving queues: rules, the audit trail, failures, the server lock and the refresh."""

from __future__ import annotations

import threading
import time
from datetime import timedelta

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import func, select, text

from src.backend import queue_store, schedules, settings
from src.backend.actions import ActionRejected
from src.backend.db import ServerLock
from src.backend.models import (Base, Doctor, PredictionRun, Queue, QueueAction, QueueEvent,
                                ScheduleOverride, ScheduleTemplate)
from src.backend.queue_registry import RequestIdReused, SaveFailed, Unavailable
from tests.backend_support import (ADMIN, DOCTOR, MONDAY, NURSE, RECEPTION, db_url,  # noqa: F401
                                   desk, engine, make_registry, minutes_later, now, service, state)
from src.data.generator import load_config
from tests.service_support import DATA, needs_models

pytestmark = needs_models


def count(desk, model, *where):
    with desk.registry.sessions() as session:
        return session.scalar(select(func.count()).select_from(model).where(*where))


def rows_of(desk, model):
    with desk.registry.sessions() as session:
        return session.scalars(select(model).order_by(model.id)).all()


def test_the_migration_matches_the_models(engine):
    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []


def test_the_eleven_synthetic_doctors_are_loaded(desk):
    assert count(desk, Doctor) == 11
    assert count(desk, ScheduleTemplate) == 11 * 6


# ----- booking limits --------------------------------------------------------------------------

@pytest.mark.parametrize("slot,message", [
    ("08:55", "slots run from"), ("15:35", "slots run from"), ("10:02", "every 5 minutes"),
    ("11:30", "not seeing patients"), ("13:30", "not seeing patients"),
])
def test_bad_slots_are_refused(desk, slot, message):
    with pytest.raises(ActionRejected, match=message):
        desk.book(slot)
    assert count(desk, Queue) == 0 and count(desk, QueueAction) == 0      # nothing left behind


def test_past_double_booked_and_non_working_slots_are_refused(desk, now):
    desk.book("10:00")
    with pytest.raises(ActionRejected, match="already booked"):
        desk.book("10:00")
    now.set(10, 30)
    with pytest.raises(ActionRejected, match="in the past"):
        desk.book("10:30")
    with pytest.raises(ActionRejected, match="does not work"):
        desk.book("10:00", day=MONDAY + timedelta(days=6))               # a Sunday


def test_walk_in_hours(desk, now):
    now.set(7, 15)
    desk.walk_in()                                        # before the shift, on a working day
    now.set(15, 30)
    desk.walk_in()
    now.set(15, 30, 1)
    with pytest.raises(ActionRejected, match="closed at 15:30"):
        desk.walk_in()


def test_past_days_take_no_actions_and_future_days_only_bookings(desk, now):
    tomorrow = MONDAY + timedelta(days=1)
    visit = desk.book("10:00", day=tomorrow)
    with pytest.raises(ActionRejected, match="on the day itself"):
        desk.do("mark_arrived", day=tomorrow, visit_id=visit)
    desk.do("cancel", day=tomorrow, visit_id=visit)
    today = desk.book("10:00")
    now.set(9, 0, day=tomorrow)
    for action in ("cancel", "mark_arrived"):
        with pytest.raises(ActionRejected, match="that day is over"):
            desk.do(action, visit_id=today)


# ----- what is saved ---------------------------------------------------------------------------

def test_each_action_is_saved_with_its_audit_details(desk, now):
    now.set(9, 0)
    first, second = desk.walk_in(), desk.walk_in()
    now.set(9, 1)
    desk.do("call_out_of_order", actor=NURSE, visit_id=second, reason="  wheelchair  ")

    saved = rows_of(desk, QueueAction)[-1]
    assert (saved.action, saved.user_id, saved.role) == ("call_out_of_order", 2, "Nurse")
    assert saved.reason == "  wheelchair  "
    assert saved.queue_before["current"] is None and saved.queue_after["current"] == second
    assert [w["visit_id"] for w in saved.queue_after["waiting"]] == [first]
    assert saved.run_before_id and saved.run_after_id > saved.run_before_id
    event = rows_of(desk, QueueEvent)[-1]
    assert (event.event_type, event.reason, event.event_source) == (
        "consultation_started", "wheelchair", "Nurse")
    run = rows_of(desk, PredictionRun)[-1]
    assert run.succeeded and run.model_versions["stage2"]["name"] == "random_forest"
    assert run.libraries["scikit-learn"]


def test_nurses_emergencies_record_the_real_user_and_role(desk, now):
    now.set(9, 0)
    desk.do("report_emergency", actor=NURSE)
    saved = rows_of(desk, QueueAction)[-1]
    assert (saved.user_id, saved.role) == (2, "Nurse")


# ----- repeated requests -----------------------------------------------------------------------

def test_a_repeated_request_id_acts_once_and_new_content_is_refused(desk, now):
    now.set(9, 0)
    first = desk.do("register_walk_in", request_id="same", patient_type="New")
    assert desk.do("register_walk_in", request_id="same", patient_type="New") == first
    assert len(desk.queue().visits) == 1 and count(desk, QueueAction) == 1
    with pytest.raises(RequestIdReused):
        desk.do("register_walk_in", request_id="same", patient_type="Follow-up")
    with pytest.raises(RequestIdReused):
        desk.do("register_walk_in", request_id="same", patient_type="New", doctor="D-GYN-01")
    assert count(desk, QueueAction) == 1


def test_finishing_names_the_patient(desk, now):
    now.set(9, 0)
    first, second = desk.walk_in(), desk.walk_in()
    desk.do("call_next", actor=NURSE, visit_id=first)
    desk.do("finish_consultation", actor=NURSE, visit_id=first)
    desk.do("call_next", actor=NURSE, visit_id=second)
    with pytest.raises(ActionRejected, match="not the one in consultation"):
        desk.do("finish_consultation", actor=NURSE, visit_id=first)       # a stale screen
    assert desk.queue().current.visit_id == second


# ----- failures --------------------------------------------------------------------------------

def test_a_rejected_action_changes_nothing(desk, now):
    now.set(9, 0)
    desk.walk_in()
    before = state(desk.queue())
    with pytest.raises(ActionRejected):
        desk.do("finish_emergency", actor=DOCTOR)
    assert state(desk.queue()) == before and count(desk, QueueAction) == 1


def fail_commit_once(monkeypatch, registry, saved: bool):
    """The next commit raises, having either reached the database or not."""
    real = type(registry)._commit

    def broken(session):
        monkeypatch.setattr(registry, "_commit", real)
        real(session) if saved else session.rollback()
        raise ConnectionError("connection lost during commit")

    monkeypatch.setattr(registry, "_commit", broken)


@pytest.mark.parametrize("saved", [True, False], ids=["it-was-saved", "it-was-not"])
@pytest.mark.parametrize("earlier", [0, 1], ids=["first-action", "later-action"])
def test_unknown_commit_outcome_and_safe_retry(desk, now, monkeypatch, saved, earlier):
    now.set(9, 0)
    for _ in range(earlier):
        desk.walk_in()
    fail_commit_once(monkeypatch, desk.registry, saved)
    with pytest.raises(SaveFailed):
        desk.do("register_walk_in", request_id="retry-me", patient_type="New")

    queue = desk.queue()                                   # rebuilt from the database
    visits = 0 if queue is None else len(queue.visits)
    assert visits == earlier + saved

    result = desk.do("register_walk_in", request_id="retry-me", patient_type="New")
    assert result["token_number"] == earlier + 1
    assert len(desk.queue().visits) == earlier + 1
    assert count(desk, QueueAction, QueueAction.request_id == "retry-me") == 1
    assert not desk.estimates()["out_of_date"]
    assert len(desk.estimates()["rows"]) == earlier + 1


def test_a_failed_write_leaves_the_live_queue_and_database_unchanged(desk, now, monkeypatch):
    now.set(9, 0)
    desk.walk_in()
    before = state(desk.queue())

    def broken(*args):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(queue_store, "event_rows", broken)
        with pytest.raises(SaveFailed):
            desk.walk_in()
    assert state(desk.queue()) == before
    assert count(desk, QueueAction) == 1 and count(desk, QueueEvent) == 1
    assert desk.walk_in().endswith("002")


def test_a_failed_recalculation_keeps_the_action_and_marks_estimates(desk, now, monkeypatch,
                                                                     caplog):
    now.set(9, 0)
    desk.walk_in()
    assert not desk.estimates()["out_of_date"]

    def broken(*args):
        raise RuntimeError("no estimates today")

    with monkeypatch.context() as patch:
        patch.setattr(desk.service, "predict_for_doctor", broken)
        desk.walk_in()
    assert len(desk.queue().visits) == 2 and count(desk, QueueAction) == 2
    assert desk.estimates()["out_of_date"]
    assert not rows_of(desk, PredictionRun)[-1].succeeded
    assert any(record.exc_info for record in caplog.records)
    desk.restart()
    assert desk.estimates()["out_of_date"]                 # remembered after a restart
    desk.registry.refresh_today()
    assert not desk.estimates()["out_of_date"]


def test_estimates_age_out_and_a_normal_recalculation_does_not_flicker(desk, now, monkeypatch):
    now.set(9, 0)
    desk.walk_in()
    monkeypatch.setattr(desk.registry, "_recalculate", lambda *args: None)     # "still running"
    minutes_later(now, 0.5)
    desk.walk_in()
    minutes_later(now, 4 / 60)
    assert not desk.estimates()["out_of_date"]
    minutes_later(now, 2 / 60)
    assert desk.estimates()["out_of_date"]
    monkeypatch.undo()
    desk.registry.refresh_today()
    minutes_later(now, 3)
    assert not desk.estimates()["out_of_date"]
    minutes_later(now, 1 / 60)
    assert desk.estimates()["out_of_date"]


def test_a_queue_that_cannot_be_replayed_is_put_out_of_use(desk, now):
    now.set(8, 0)
    first = desk.walk_in()
    desk.walk_in(doctor="D-GYN-01")
    now.set(9, 0)
    desk.do("call_next", actor=NURSE, visit_id=first)
    with desk.registry.sessions.begin() as session:          # damage one saved action
        saved = session.scalar(select(QueueAction).where(QueueAction.action == "call_next"))
        saved.args = {"visit_id": "no-such-visit"}
    desk.restart()
    assert desk.estimates()["out_of_date"]
    with pytest.raises(Unavailable, match="out of use"):
        desk.walk_in()
    with pytest.raises(Unavailable, match="out of use"):
        desk.registry.set_schedule("D-CAR-01", MONDAY, None, ADMIN, "s1")
    assert desk.registry.refresh_today() == ["D-GYN-01"]     # the others carry on


def test_a_clock_that_steps_back_does_not_reorder_actions(desk, now):
    now.set(9, 10)
    desk.walk_in()
    now.set(9, 0)
    second = desk.walk_in()
    assert desk.queue().visits[second].arrival == now.set(9, 10)
    assert [a.at for a in rows_of(desk, QueueAction)][0] == rows_of(desk, QueueAction)[1].at


# ----- one server, and losing its lock ---------------------------------------------------------

def test_a_second_server_process_is_refused(desk, engine, service):
    with pytest.raises(Unavailable, match="another server"):
        make_registry(engine, service)


def lose_lock(desk, engine):
    with engine.begin() as connection:
        connection.execute(text("select pg_terminate_backend(:pid, 5000)"),
                           {"pid": desk.registry.lock.pid})


def test_without_the_lock_every_action_is_refused_until_queues_are_rebuilt(desk, engine, now):
    now.set(9, 0)
    desk.walk_in()
    old = desk.registry._cache[("D-CAR-01", MONDAY)]
    lose_lock(desk, engine)
    other = ServerLock(engine)
    assert other.acquire()                                  # someone else has it meanwhile
    try:
        for attempt in (desk.walk_in, desk.registry.refresh_today, desk.queue):
            with pytest.raises(Unavailable):
                attempt()
    finally:
        other.release()
    desk.walk_in()
    rebuilt = desk.registry._cache[("D-CAR-01", MONDAY)]
    assert rebuilt is not old and len(rebuilt.manager.visits) == 2


def test_a_lock_lost_during_a_save_saves_nothing(desk, now, monkeypatch):
    now.set(9, 0)
    desk.walk_in()
    with monkeypatch.context() as patch:
        patch.setattr(desk.registry.lock, "held_in", lambda session: False)
        with pytest.raises(Unavailable):
            desk.walk_in()
    assert count(desk, QueueAction) == 1 and len(desk.queue().visits) == 1


# ----- simultaneous calls ----------------------------------------------------------------------

def test_two_simultaneous_calls_call_only_one_patient(desk, now):
    now.set(9, 0)
    first = desk.walk_in()
    desk.walk_in()
    barrier, outcomes = threading.Barrier(2), []

    def call(request_id):
        barrier.wait()
        try:
            desk.do("call_next", actor=NURSE, visit_id=first, request_id=request_id)
            outcomes.append("called")
        except ActionRejected:
            outcomes.append("refused")

    threads = [threading.Thread(target=call, args=(name,)) for name in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes) == ["called", "refused"]
    assert desk.queue().current.visit_id == first
    assert count(desk, QueueAction, QueueAction.action == "call_next") == 1


# ----- refresh ---------------------------------------------------------------------------------

def test_the_refresh_saves_due_no_show_flags(desk, now):
    visit = desk.book("10:00")
    now.set(10, 29)
    assert desk.registry.refresh_today() == ["D-CAR-01"]
    assert count(desk, QueueAction, QueueAction.action == "advance_to") == 0
    now.set(10, 31)
    desk.registry.refresh_today()
    saved = rows_of(desk, QueueAction)[-1]
    assert (saved.action, saved.role, saved.user_id) == ("advance_to", "System", None)
    assert rows_of(desk, QueueEvent)[-1].event_type == "no_show_flagged"
    desk.restart()
    assert desk.queue().visits[visit].no_show_flagged


def test_only_todays_queues_with_someone_waiting_or_expected_are_refreshed(desk, now):
    desk.book("10:00", day=MONDAY + timedelta(days=1))              # a future day
    now.set(9, 0)
    done = desk.walk_in(doctor="D-GYN-01")
    desk.do("call_next", actor=NURSE, doctor="D-GYN-01", visit_id=done)
    desk.walk_in(doctor="D-ONC-01")
    assert desk.registry.refresh_today() == ["D-ONC-01"]


def test_patients_ahead_between_two_patients_comes_from_the_real_queue(desk, now):
    now.set(9, 0)
    first, second, third = desk.walk_in(), desk.walk_in(), desk.walk_in()
    desk.do("call_next", actor=NURSE, visit_id=first)
    now.set(9, 12)
    desk.do("finish_consultation", actor=NURSE, visit_id=first)    # nobody called yet
    rows = {r["visit_id"]: r for r in desk.estimates()["rows"]}
    assert {v: rows[v]["patients_ahead"] for v in rows} == {second: 0, third: 1}
    queue = desk.queue()
    assert queue.current is None
    for visit_id, row in rows.items():
        assert row["patients_ahead"] == queue.snapshot(visit_id, now.local)["patients_ahead"]


@pytest.mark.parametrize("booking_has_arrived", [True, False], ids=["arrived", "expected"])
def test_before_the_shift_patients_ahead_is_counted_as_of_shift_start(desk, now,
                                                                      booking_has_arrived):
    booked = desk.book("09:00")
    now.set(8, 40)
    if booking_has_arrived:
        desk.do("mark_arrived", visit_id=booked)
    now.set(8, 45)
    walk_in = desk.walk_in()                        # early, but the 09:00 booking goes first
    live = desk.registry._cache[("D-CAR-01", MONDAY)].manager
    before = state(live), live._last_now
    desk.registry.refresh_today()
    rows = {r["visit_id"]: r for r in desk.estimates()["rows"]}
    assert rows[walk_in]["patients_ahead"] == 1
    if booking_has_arrived:
        assert rows[booked]["patients_ahead"] == 0
    live = desk.registry._cache[("D-CAR-01", MONDAY)].manager
    assert (state(live), live._last_now) == before and live.current is None


def test_refreshing_all_eleven_doctors(desk, now):
    with desk.registry.sessions() as session:
        doctors = session.scalars(select(Doctor.doctor_id).order_by(Doctor.doctor_id)).all()
    slots = ["10:00", "10:30", "11:00", "12:00", "12:30", "14:00", "14:30", "15:00"]
    for doctor in doctors:
        for slot in slots:
            desk.book(slot, doctor=doctor)
    now.set(9, 0)
    for doctor in doctors:
        visits = [desk.walk_in(doctor=doctor) for _ in range(15)]
        desk.do("call_next", actor=NURSE, doctor=doctor, visit_id=visits[0])
    now.set(9, 5)
    durations = []
    for _ in range(3):
        start = time.perf_counter()
        assert len(desk.registry.refresh_today()) == 11
        durations.append(time.perf_counter() - start)
    print(f"\nRefreshing 11 doctors (14 waiting and 8 expected each): "
          f"{min(durations):.2f} to {max(durations):.2f} s")
    assert max(durations) < 20


# ----- schedules -------------------------------------------------------------------------------

def hours(shift_start="09:00", shift_end="17:00", breaks=(("13:00", "14:00"),)):
    return {"shift_start": shift_start, "shift_end": shift_end,
            "breaks": [list(b) for b in breaks]}


def test_a_schedule_change_that_strands_bookings_is_refused_and_lists_them(desk):
    desk.book("10:00")
    desk.book("15:00")
    with pytest.raises(ActionRejected, match=r"token 1 \(10:00\), token 2 \(15:00\)"):
        desk.registry.set_schedule("D-CAR-01", MONDAY, hours("10:05", "14:30"), ADMIN, "s1")
    with pytest.raises(ActionRejected, match=r"token 1 \(10:00\)"):
        desk.registry.set_schedule("D-CAR-01", MONDAY, hours(breaks=[("09:45", "10:15")]),
                                   ADMIN, "s2")
    with pytest.raises(ActionRejected, match="token 2"):
        desk.registry.set_schedule("D-CAR-01", MONDAY, None, ADMIN, "s3")


def test_a_schedule_change_applies_survives_a_restart_and_acts_once(desk, now):
    desk.book("10:00")
    change = hours("09:30", "18:00")
    desk.registry.set_schedule("D-CAR-01", MONDAY, change, ADMIN, "s1")
    desk.registry.set_schedule("D-CAR-01", MONDAY, change, ADMIN, "s1")
    with pytest.raises(RequestIdReused):
        desk.registry.set_schedule("D-CAR-01", MONDAY, hours(), ADMIN, "s1")
    assert count(desk, QueueAction, QueueAction.action == "change_schedule") == 1
    desk.restart()
    assert desk.queue().schedule.shift_end == now.local.replace(hour=18)
    now.set(9, 30)
    with pytest.raises(ActionRejected, match="before that day's shift starts"):
        desk.registry.set_schedule("D-CAR-01", MONDAY, hours(), ADMIN, "s2")


def test_a_day_off_refuses_new_visits(desk, now):
    desk.registry.set_schedule("D-CAR-01", MONDAY, None, ADMIN, "off")
    now.set(9, 0)
    with pytest.raises(ActionRejected, match="does not work"):
        desk.do("register_walk_in", actor=RECEPTION, patient_type="New")


# ----- gaps closed before Part B ---------------------------------------------------------------

def set_active(desk, doctor, active):
    with desk.registry.sessions.begin() as session:
        session.get(Doctor, doctor).active = active


def test_an_inactive_doctor_takes_no_new_patients_but_existing_ones_are_handled(desk, now):
    booked = desk.book("10:00")
    now.set(9, 0)
    waiting = desk.walk_in()
    set_active(desk, "D-CAR-01", False)                       # the queue already exists
    with pytest.raises(ActionRejected, match="inactive"):
        desk.walk_in()
    with pytest.raises(ActionRejected, match="inactive"):
        desk.book("11:00")
    desk.do("mark_arrived", visit_id=booked)
    desk.do("call_next", actor=NURSE, visit_id=waiting)
    desk.do("finish_consultation", actor=NURSE, visit_id=waiting)
    desk.do("cancel", visit_id=booked)


@pytest.mark.parametrize("bad", [
    hours("17:00", "09:00", ()), hours("09:00", "09:00", ()),
    hours(breaks=[("14:00", "13:00")]), hours(breaks=[("13:00", "13:00")]),
    hours(breaks=[("08:30", "09:30")]), hours(breaks=[("16:30", "17:30")]),
    hours(breaks=[("11:00", "12:00"), ("11:30", "12:30")]),
    hours(breaks=[("13:00", "14:00"), ("11:30", "12:00")]),
    hours("9:00", "17:00", ()), hours("09:00", "25:00", ()),
], ids=["ends-first", "empty-shift", "break-ends-first", "empty-break", "break-before-shift",
        "break-after-shift", "overlap", "out-of-order", "not-hh-mm", "no-such-time"])
def test_impossible_hours_are_refused_and_not_saved(desk, bad):
    desk.book("10:00")
    with pytest.raises(ActionRejected, match="hours"):
        desk.registry.set_schedule("D-CAR-01", MONDAY, bad, ADMIN, "bad-hours")
    with pytest.raises(ActionRejected, match="hours"):             # also with no queue yet
        desk.registry.set_schedule("D-GYN-01", MONDAY, bad, ADMIN, "bad-hours-2")
    assert count(desk, ScheduleOverride) == 0 and count(desk, QueueAction) == 1


def test_bookings_more_than_fourteen_days_ahead_are_refused(desk):
    desk.book("10:00", day=MONDAY + timedelta(days=14))
    with pytest.raises(ActionRejected, match="14 days ahead"):
        desk.book("10:00", day=MONDAY + timedelta(days=15))


def test_loading_the_doctors_again_keeps_the_admins_changes(desk):
    set_active(desk, "D-CAR-01", False)
    desk.registry.set_weekly_hours("D-CAR-01", 0, hours("10:00", "16:00"), ADMIN, "weekly-1")
    desk.registry.set_weekly_hours("D-GYN-01", 1, None, ADMIN, "weekly-2")
    with desk.registry.sessions.begin() as session:
        added = schedules.load_doctors(session, DATA, load_config(settings.DATA_CONFIG))
    assert added == 0
    with desk.registry.sessions() as session:
        assert not session.get(Doctor, "D-CAR-01").active
        assert session.get(ScheduleTemplate, ("D-CAR-01", 0)).shift_start == "10:00"
        assert session.get(ScheduleTemplate, ("D-GYN-01", 1)) is None
