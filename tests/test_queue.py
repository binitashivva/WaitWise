"""Unit tests for the doctor-wise queue manager (build step 8).

Each test is named after the rule or addition it checks, from the queue-manager plan
approved 2026-12-28 (see CLAUDE.md).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest
import yaml

from src.queue.event_processor import EventProcessor
from src.queue.queue_manager import EMERGENCY, QueueError, QueueManager
from src.queue.scheduler import Schedule

ROOT = Path(__file__).resolve().parents[1]
DAY = datetime(2026, 1, 5)


def t(hour, minute=0, second=0):
    return DAY + timedelta(hours=hour, minutes=minute, seconds=second)


@pytest.fixture
def schedule():
    return Schedule(shift_start=t(9), shift_end=t(17), breaks=[(t(11, 30), t(12)), (t(13), t(14))])


@pytest.fixture
def manager(schedule):
    return QueueManager("D-CAR-01", "Cardiology", DAY.date(), schedule,
                        late_threshold_minutes=15, no_show_flag_after_minutes=30,
                        recent_window_minutes=60, upcoming_window_minutes=120)


def make_manager(schedule, doctor_id="D-X"):
    return QueueManager(doctor_id, "Cardiology", DAY.date(), schedule,
                        late_threshold_minutes=15, no_show_flag_after_minutes=30,
                        recent_window_minutes=60, upcoming_window_minutes=120)


# ----- rule 1/2: emergency > online due > walk-ins; late online joins walk-ins -------------

def test_rule1_online_due_outranks_walk_in(manager):
    manager.book_online("V1", "New", slot=t(10), sequence=1, now=t(8))
    manager.register_walk_in("V2", "Follow-up", sequence=2, now=t(9, 30))
    manager.mark_arrived("V1", now=t(9, 55))
    assert manager.next_in_line(t(9, 56)) == "V2"   # V1's slot is not due yet (rule 5)
    assert manager.next_in_line(t(10, 0)) == "V1"    # now due; ranks above the walk-in


def test_rule2_late_online_joins_walk_ins_by_arrival(manager):
    manager.book_online("O", "New", slot=t(8, 30), sequence=2, now=t(8))  # due before W
    manager.mark_arrived("O", now=t(8, 50))   # 20 minutes late: past the 15-minute threshold
    manager.register_walk_in("W", "New", sequence=1, now=t(9, 0))         # arrives at 9:00
    assert not manager._on_time(manager.visits["O"])
    # O arrived (8:50) before W (9:00), so O is still ordered ahead, as a walk-in by arrival time
    assert manager.next_in_line(t(9, 1)) == "O"


def test_walk_ins_ordered_by_registration_time(manager):
    manager.register_walk_in("W1", "New", sequence=1, now=t(9, 0))
    manager.register_walk_in("W2", "New", sequence=2, now=t(9, 1))
    assert manager.next_in_line(t(9, 2)) == "W1"


# ----- addition 1: boundary (exactly 15 minutes late still counts as on time) ---------------

def test_addition1_exactly_15_minutes_late_is_on_time(manager):
    manager.book_online("A", "New", slot=t(10), sequence=1, now=t(8))
    manager.mark_arrived("A", now=t(10, 15))
    assert manager._on_time(manager.visits["A"])


def test_addition1_15_minutes_and_one_second_is_late(manager):
    manager.book_online("A", "New", slot=t(10), sequence=1, now=t(8))
    manager.mark_arrived("A", now=t(10, 15, 1))
    assert not manager._on_time(manager.visits["A"])


# ----- rule 5 / addition 3: never call online before slot, unless staff overrides -----------

def test_rule5_cannot_call_online_before_slot_without_reason(manager):
    manager.book_online("V1", "New", slot=t(10), sequence=1, now=t(8))
    manager.mark_arrived("V1", now=t(9, 55))
    with pytest.raises(QueueError):
        manager.start_consultation("V1", now=t(9, 56))
    assert manager.dispatch_next(t(9, 56)) is None


def test_addition3_staff_may_call_online_before_slot_with_reason(manager):
    manager.book_online("V1", "New", slot=t(10), sequence=1, now=t(8))
    manager.mark_arrived("V1", now=t(9, 55))
    event = manager.start_consultation("V1", now=t(9, 56), reason="doctor free early")
    assert event["reason"] == "doctor free early"
    assert manager.current.visit_id == "V1"


def test_addition3_ahead_and_upcoming_exclude_already_called(manager):
    manager.book_online("X", "New", slot=t(9, 30), sequence=1, now=t(8))
    manager.register_walk_in("W", "New", sequence=2, now=t(9, 0))
    before = manager.snapshot("W", t(9, 5))["booked_ahead_upcoming"]
    manager.mark_arrived("X", now=t(9, 20))
    manager.start_consultation("X", now=t(9, 30))
    after = manager.snapshot("W", t(9, 30))["booked_ahead_upcoming"]
    assert before == 1 and after == 0

    manager2 = make_manager(manager.schedule, "D-Y")
    manager2.register_walk_in("W1", "New", sequence=1, now=t(9, 0))
    manager2.register_walk_in("W2", "New", sequence=2, now=t(9, 1))
    manager2.start_consultation("W1", now=t(9, 1))
    snap = manager2.snapshot("W2", t(9, 2))
    assert snap["visit_ids_ahead"] == []          # W1 is "current", not counted as "ahead"
    assert snap["patients_ahead"] == 1             # but still counted via the +1 for "current"


# ----- rule 3 / addition 4: no-show flag, never removed without confirmation ----------------

def test_rule3_no_show_flag_after_30_minutes_online_only(manager):
    manager.book_online("C", "New", slot=t(10), sequence=1, now=t(8))
    manager.advance_to(t(10, 29, 59))
    assert not manager.visits["C"].no_show_flagged
    manager.advance_to(t(10, 30))
    assert manager.visits["C"].no_show_flagged
    # never auto-removed: still a known visit, cancel/confirm both still require an explicit call
    assert "C" in manager.visits


def test_rule3_walk_in_is_never_flagged_no_show(manager):
    manager.register_walk_in("W", "New", sequence=1, now=t(9))
    manager.advance_to(t(16))   # end of day, never called
    assert not manager.visits["W"].no_show_flagged
    assert manager.is_waiting("W", t(16))   # staff must cancel them explicitly; never auto-flagged


def test_addition4_arrival_clears_the_flag(manager):
    manager.book_online("C", "New", slot=t(10), sequence=1, now=t(8))
    manager.advance_to(t(10, 30))
    assert manager.visits["C"].no_show_flagged
    manager.mark_arrived("C", now=t(10, 35))
    assert not manager.visits["C"].no_show_flagged


def test_addition4_reject_confirm_for_arrived_or_unflagged(manager):
    manager.book_online("C", "New", slot=t(10), sequence=1, now=t(8))
    manager.mark_arrived("C", now=t(10, 5))
    with pytest.raises(QueueError):
        manager.confirm_no_show("C", now=t(10, 6))   # arrived: cannot confirm
    manager.book_online("D", "New", slot=t(11), sequence=2, now=t(10, 6))
    with pytest.raises(QueueError):
        manager.confirm_no_show("D", now=t(10, 7))   # never flagged yet


# ----- rule 4 / Q2: restore, then rule 2 applies --------------------------------------------

def test_rule4_restore_then_rule2_applies(manager):
    manager.book_online("C", "New", slot=t(10), sequence=1, now=t(8))
    manager.advance_to(t(10, 30))
    manager.confirm_no_show("C", now=t(10, 31))
    with pytest.raises(QueueError):
        manager.mark_arrived("C", now=t(10, 40))   # confirmed: must restore first
    manager.restore_no_show("C", now=t(11, 0))
    manager.mark_arrived("C", now=t(11, 5))        # now treated as any late arrival
    assert manager._priority(manager.visits["C"])[0] == 1
    assert manager._priority(manager.visits["C"]) == (1, t(11, 5), 1)


def test_restored_but_not_yet_present_is_not_callable_or_counted(manager):
    manager.book_online("C", "New", slot=t(10), sequence=1, now=t(8))
    manager.advance_to(t(10, 30))
    manager.confirm_no_show("C", now=t(10, 31))
    manager.restore_no_show("C", now=t(11, 0))
    manager.register_walk_in("W", "New", sequence=2, now=t(11, 1))
    assert manager.next_in_line(t(11, 2)) == "W"           # C not callable: still hasn't arrived
    assert manager.snapshot("W", t(11, 2))["booked_ahead_upcoming"] == 0   # C gives W no priority


# ----- rule 6: emergency waits for the consultation, can interrupt a break ------------------

def test_rule6_emergency_waits_for_consultation(manager):
    manager.register_walk_in("E1", "New", sequence=1, now=t(9))
    manager.start_consultation("E1", now=t(9, 1))
    manager.report_emergency(now=t(9, 2))
    assert manager.dispatch_next(t(9, 3)) is None
    manager.finish_consultation(now=t(9, 10))
    assert manager.dispatch_next(t(9, 10)) == EMERGENCY


def test_rule6_emergency_interrupts_a_break(manager):
    manager.report_emergency(now=t(13, 10))
    assert manager.availability(t(13, 10)) == "Break"
    assert manager.dispatch_next(t(13, 10)) == EMERGENCY
    assert manager.availability(t(13, 11)) == "Emergency"


def test_rule6_system_never_assesses_severity():
    # report_emergency takes no severity argument at all: staff only report that one occurred.
    import inspect
    params = inspect.signature(QueueManager.report_emergency).parameters
    assert set(params) == {"self", "now", "actor"}


# ----- rule 7 / addition 5: out-of-order call needs a reason; some things no reason permits --

def test_rule7_out_of_order_call_requires_and_logs_a_reason(manager):
    manager.register_walk_in("W1", "New", sequence=1, now=t(9))
    manager.register_walk_in("W2", "New", sequence=2, now=t(9, 1))
    with pytest.raises(QueueError):
        manager.start_consultation("W2", now=t(9, 2))
    event = manager.start_consultation("W2", now=t(9, 2), actor="Nurse", reason="family request")
    assert event["reason"] == "family request"
    assert event["event_type"] == "consultation_started"


def test_addition5_cannot_start_a_second_consultation_even_with_a_reason(manager):
    manager.register_walk_in("W1", "New", sequence=1, now=t(9))
    manager.register_walk_in("W2", "New", sequence=2, now=t(9, 1))
    manager.start_consultation("W1", now=t(9, 2))
    with pytest.raises(QueueError):
        manager.start_consultation("W2", now=t(9, 3), reason="anything")


def test_addition5_cannot_call_someone_not_present_even_with_a_reason(manager):
    manager.book_online("O", "New", slot=t(10), sequence=1, now=t(8))   # never arrived
    with pytest.raises(QueueError):
        manager.start_consultation("O", now=t(9, 5), reason="anything")


def test_cannot_start_a_consultation_while_the_doctor_is_away(manager):
    manager.register_walk_in("W", "New", sequence=1, now=t(9))
    manager.report_unavailable(now=t(9, 1))
    with pytest.raises(QueueError):
        manager.start_consultation("W", now=t(9, 2), reason="anything")


# ----- rule 8 / point 8: cancellation needs confirmation; every event is logged -------------

def test_rule8_cancellation_is_logged_with_time_and_source(manager):
    manager.register_walk_in("W", "New", sequence=1, now=t(9))
    manager.cancel("W", now=t(9, 5), actor="Reception")
    event = manager.events[-1]
    assert event["event_type"] == "cancellation"
    assert event["event_source"] == "Reception"
    assert event["event_timestamp"] == t(9, 5)
    assert event["affected_visit_id"] == "W"


def test_every_mutation_appends_exactly_one_event(manager):
    before = len(manager.events)
    manager.register_walk_in("W", "New", sequence=1, now=t(9))
    assert len(manager.events) == before + 1


# ----- point 5: reject impossible events --------------------------------------------------

def test_reject_finishing_a_consultation_that_never_started(manager):
    with pytest.raises(QueueError):
        manager.finish_consultation(now=t(9, 5))


def test_reject_duplicate_registration(manager):
    manager.register_walk_in("W", "New", sequence=1, now=t(9))
    with pytest.raises(QueueError):
        manager.register_walk_in("W", "New", sequence=2, now=t(9, 1))


def test_reject_cancelling_an_already_started_visit(manager):
    manager.register_walk_in("W", "New", sequence=1, now=t(9))
    manager.start_consultation("W", now=t(9, 1))
    with pytest.raises(QueueError):
        manager.cancel("W", now=t(9, 2))


def test_reject_event_earlier_than_the_last_one_processed(manager):
    manager.register_walk_in("W", "New", sequence=1, now=t(9, 5))
    with pytest.raises(QueueError):
        manager.register_walk_in("X", "New", sequence=2, now=t(9, 0))


def test_reject_starting_an_emergency_with_none_pending(manager):
    with pytest.raises(QueueError):
        manager.start_emergency(now=t(9))


def test_reject_doctor_available_when_not_marked_unavailable(manager):
    with pytest.raises(QueueError):
        manager.report_available(now=t(9))


# ----- addition 6: never knows a future arrival or an unplanned absence's length ------------

def test_addition6_booking_records_only_the_slot_not_a_predicted_arrival():
    import inspect
    params = inspect.signature(QueueManager.book_online).parameters
    assert "arrival" not in params and "expected_arrival" not in params


def test_addition6_unavailability_duration_is_unknown_until_reported_available(manager):
    manager.report_unavailable(now=t(9, 10))
    assert manager.availability(t(9, 20)) == "Unavailable"
    assert manager.availability(t(15)) == "Unavailable"   # still unknown how long, far later
    manager.report_available(now=t(9, 40))
    assert manager.availability(t(9, 41)) == "Available"


# ----- doctor-wise isolation -----------------------------------------------------------------

def test_two_doctors_queues_are_independent(schedule):
    a = make_manager(schedule, "D-A")
    b = make_manager(schedule, "D-B")
    a.register_walk_in("V1", "New", sequence=1, now=t(9))
    a.start_consultation("V1", now=t(9, 1))
    assert b.current is None
    assert b.visits == {}
    assert b.events == []
    b.register_walk_in("V1", "New", sequence=1, now=t(9, 2))   # same visit_id, different doctor
    assert a.visits["V1"].start is not None
    assert b.visits["V1"].start is None


# ----- event processor: entry snapshots before the call, others after ----------------------

def test_event_processor_snapshot_timing(manager):
    processor = EventProcessor(manager)
    processor.begin_tick(t(9))
    processor.register_walk_in("W1", "New", sequence=1)
    entry = processor.entry_snapshots()
    assert entry["W1"]["patients_ahead"] == 0
    dispatched = manager.dispatch_next(t(9))
    assert dispatched == "W1"
    others = processor.snapshot_others()
    assert others == {}   # nobody else is waiting

    processor.begin_tick(t(9, 1))
    processor.register_walk_in("W2", "New", sequence=2)
    entry2 = processor.entry_snapshots()
    assert entry2["W2"]["patients_ahead"] == 1   # W1 still in consultation


# ----- Q4 / addition 4: app_config.yaml windows must match data_config.yaml ------------------

def test_app_config_windows_match_data_config():
    app_cfg = yaml.safe_load((ROOT / "configs" / "app_config.yaml").read_text(encoding="utf-8"))
    data_cfg = yaml.safe_load((ROOT / "configs" / "data_config.yaml").read_text(encoding="utf-8"))
    assert (app_cfg["snapshots"]["recent_window_minutes"]
           == data_cfg["snapshots"]["recent_window_minutes"])
    assert (app_cfg["snapshots"]["upcoming_booked_window_minutes"]
           == data_cfg["snapshots"]["upcoming_booked_window_minutes"])
    assert app_cfg["online"]["late_threshold_minutes"] == data_cfg["online"]["priority_grace_minutes"]
    assert (app_cfg["online"]["no_show_flag_after_minutes"]
           == data_cfg["online"]["no_show_flag_after_minutes"])


# ----- post-review fixes (reported after the branch was first reviewed) --------------------

def test_fix1_empty_or_whitespace_reason_is_treated_as_no_reason(manager):
    manager.register_walk_in("W1", "New", sequence=1, now=t(9))
    manager.register_walk_in("W2", "New", sequence=2, now=t(9, 1))
    with pytest.raises(QueueError):
        manager.start_consultation("W2", now=t(9, 2), reason="")
    with pytest.raises(QueueError):
        manager.start_consultation("W2", now=t(9, 2), reason="   ")
    # a real reason still works
    event = manager.start_consultation("W2", now=t(9, 2), reason="  family request  ")
    assert event["reason"] == "family request"


def test_fix2_start_emergency_requires_the_doctor_present(manager):
    manager.report_unavailable(now=t(9, 1))
    manager.report_emergency(now=t(9, 2))         # reporting must still work while away
    with pytest.raises(QueueError):
        manager.start_emergency(now=t(9, 3))
    manager.report_available(now=t(9, 4))
    manager.start_emergency(now=t(9, 5))            # now it works
    assert manager.on_emergency


def test_fix2_start_emergency_rejected_before_shift_start(schedule):
    manager = make_manager(schedule, "D-fix2")
    manager.report_emergency(now=t(8, 0))          # before the 9:00 shift start; must still work
    with pytest.raises(QueueError):
        manager.start_emergency(now=t(8, 30))
    manager.start_emergency(now=t(9, 0))
    assert manager.on_emergency


def test_fix3_restore_no_show_starts_a_new_timer(manager):
    manager.book_online("C", "New", slot=t(10), sequence=1, now=t(8))
    manager.advance_to(t(10, 30))
    manager.confirm_no_show("C", now=t(10, 31))
    manager.restore_no_show("C", now=t(11, 0))
    manager.advance_to(t(11, 29, 59))
    assert not manager.visits["C"].no_show_flagged
    manager.advance_to(t(11, 30))
    assert manager.visits["C"].no_show_flagged       # a second timer, from the restore time
    manager.confirm_no_show("C", now=t(11, 31))       # so a second no-show can be confirmed
    assert manager.visits["C"].no_show_confirmed


def test_fix3_restore_no_show_timer_stopped_by_arrival(manager):
    manager.book_online("D", "New", slot=t(10), sequence=1, now=t(8))
    manager.advance_to(t(10, 30))
    manager.confirm_no_show("D", now=t(10, 31))
    manager.restore_no_show("D", now=t(11, 0))
    manager.mark_arrived("D", now=t(11, 10))
    manager.advance_to(t(11, 30))
    assert not manager.visits["D"].no_show_flagged


def test_fix3_restore_no_show_timer_stopped_by_cancellation(manager):
    manager.book_online("E", "New", slot=t(10), sequence=1, now=t(8))
    manager.advance_to(t(10, 30))
    manager.confirm_no_show("E", now=t(10, 31))
    manager.restore_no_show("E", now=t(11, 0))
    manager.cancel("E", now=t(11, 10))
    manager.advance_to(t(11, 30))
    assert not manager.visits["E"].no_show_flagged


def test_fix4_rejected_event_leaves_the_clock_unchanged(manager):
    manager.register_walk_in("W", "New", sequence=1, now=t(9))
    before = manager._last_now
    with pytest.raises(QueueError):
        manager.register_walk_in("W", "Follow-up", sequence=2, now=t(9, 30))   # duplicate id
    assert manager._last_now == before
    # an earlier, perfectly legitimate event must still be accepted: the rejected call above
    # (now=9:30) must not have moved the clock forward and blocked it
    manager.register_walk_in("X", "New", sequence=2, now=t(9, 5))


def test_fix4_rejected_event_leaves_flags_timers_and_log_unchanged(manager):
    manager.book_online("C", "New", slot=t(10), sequence=1, now=t(8))
    before_events = len(manager.events)
    with pytest.raises(QueueError):
        manager.cancel("UNKNOWN", now=t(10, 30))   # unknown visit; advance_to(now) would flag C
    assert not manager.visits["C"].no_show_flagged
    assert "C" in manager._flag_deadlines
    assert len(manager.events) == before_events
    # the rejected call must not have consumed the timer: it still fires on a real event at 10:30
    manager.advance_to(t(10, 30))
    assert manager.visits["C"].no_show_flagged


def test_fix4_rejected_start_consultation_leaves_state_unchanged(manager):
    manager.register_walk_in("W1", "New", sequence=1, now=t(9))
    manager.register_walk_in("W2", "New", sequence=2, now=t(9, 1))
    before_events = len(manager.events)
    with pytest.raises(QueueError):
        manager.start_consultation("W2", now=t(9, 2))   # out of order, no reason
    assert manager.current is None
    assert manager.visits["W2"].start is None
    assert len(manager.events) == before_events
    assert manager._last_now == t(9, 1)


# ----- next_due: who is waiting only for their slot --------------------------------------------

def test_next_due_names_the_earliest_early_patient_in_calling_order(manager):
    manager.book_online("LATER", "New", t(11, 0), 1, t(9, 0))
    manager.book_online("SOONER", "New", t(10, 30), 2, t(9, 0))
    manager.book_online("ABSENT", "New", t(10, 0), 3, t(9, 0))        # not arrived: not waiting
    assert manager.next_due(t(9, 5)) is None
    manager.mark_arrived("LATER", t(9, 10))
    manager.mark_arrived("SOONER", t(9, 11))
    assert manager.next_in_line(t(9, 12)) is None
    assert manager.next_due(t(9, 12)) == "SOONER"


def test_next_due_is_empty_when_someone_can_be_called(manager):
    manager.book_online("EARLY", "New", t(10, 30), 1, t(9, 0))
    manager.mark_arrived("EARLY", t(9, 10))
    manager.register_walk_in("W", "New", 2, t(9, 11))
    assert manager.next_due(t(9, 12)) is None


@pytest.mark.parametrize("blocker", ["emergency", "running emergency", "unavailable", "consultation",
                                     "off shift", "break"])
def test_next_due_is_empty_whenever_something_else_is_the_reason(manager, blocker):
    manager.book_online("EARLY", "New", t(15, 0), 1, t(8, 0))
    manager.register_walk_in("W", "New", 2, t(8, 1))
    manager.mark_arrived("EARLY", t(8, 2))
    now = t(8, 30) if blocker == "off shift" else t(9, 5)
    if blocker == "consultation":
        manager.start_consultation("W", now)
    else:
        manager.cancel("W", t(8, 3))
    if blocker in ("emergency", "running emergency"):
        manager.report_emergency(now)
    if blocker == "running emergency":
        manager.start_emergency(now)
    if blocker == "unavailable":
        manager.report_unavailable(now)
    if blocker == "break":
        now = manager.schedule.breaks[0][0]
    assert manager.next_due(now) is None


def test_next_due_changes_nothing(manager):
    manager.book_online("EARLY", "New", t(10, 30), 1, t(9, 0))
    manager.book_online("FLAG", "New", t(9, 10), 2, t(9, 0))
    manager.mark_arrived("EARLY", t(9, 5))
    events, last = len(manager.events), manager.visits["FLAG"].no_show_flagged
    manager.next_due(t(9, 50))                        # past FLAG's no-show deadline
    assert (len(manager.events), manager.visits["FLAG"].no_show_flagged) == (events, last)
