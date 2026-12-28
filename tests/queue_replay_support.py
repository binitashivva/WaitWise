"""Support code for tests/test_queue_replay.py (not collected as tests itself).

Replays a simulated src.data.generator.DoctorDay through the queue manager, using only
its realized outcomes (who registered/arrived/cancelled when, how long any emergency or
doctor absence lasted), and compares the result against the generator's own calling order
and snapshots. The generator is an oracle here, not a model to copy uncritically: every
action below is translated into an explicit QueueManager/EventProcessor call, and the
calling order and intervals the two produce are compared, not assumed to match.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from src.queue.event_processor import EventProcessor
from src.queue.queue_manager import EMERGENCY, QueueManager
from src.queue.scheduler import Schedule

# Tie-break among actions that land on the same instant. Order does not change the outcome
# (each action mutates an independent piece of state); it only needs to be fixed and put every
# "finish" before the tick's single dispatch check, exactly like the generator's own loop.
_RANK = {"register": 0, "cancel": 1, "arrive": 2, "away": 3, "emergency": 4,
        "finish_consultation": 5, "finish_emergency": 6, "flag_check": 6, "wake": 7}


def at(day, seconds: int) -> datetime:
    return datetime.combine(day, datetime.min.time()) + timedelta(seconds=int(seconds))


def _parse_ts(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")


def build_schedule(sim, day) -> Schedule:
    return Schedule(shift_start=at(day, sim.shift[0]), shift_end=at(day, sim.shift[1]),
                    breaks=[(at(day, a), at(day, b)) for a, b in sim.breaks])


def build_manager(sim, day, app_cfg) -> QueueManager:
    return QueueManager(
        sim.doctor_id, sim.specialization, day, build_schedule(sim, day),
        late_threshold_minutes=app_cfg["online"]["late_threshold_minutes"],
        no_show_flag_after_minutes=app_cfg["online"]["no_show_flag_after_minutes"],
        recent_window_minutes=app_cfg["snapshots"]["recent_window_minutes"],
        upcoming_window_minutes=app_cfg["snapshots"]["upcoming_booked_window_minutes"])


def build_actions(sim, day, no_show_after_seconds: int) -> list[tuple]:
    """(timestamp, rank, (kind, *args)) for every realized action of this DoctorDay, read only
    from its final visit/event state -- never from anything that would only be known later."""
    actions: list[tuple] = []

    def add(seconds, category, closure):
        actions.append((at(day, seconds), _RANK[category], closure))

    for visit in sim.visits:
        patient_type, visit_id = visit.recorded_type, visit.visit_id
        if visit.online:
            add(visit.registration, "register",
               ("book_online", visit_id, patient_type, at(day, visit.slot), visit.number))
        else:
            add(visit.registration, "register", ("register_walk_in", visit_id, patient_type,
                                                  visit.number))
        if visit.cancelled:
            add(visit.cancel_at, "cancel", ("cancel", visit_id))
        if visit.online and visit.arrival is not None:
            add(visit.arrival, "arrive", ("arrive", visit_id))
        if visit.online and not visit.cancelled:
            add(visit.slot, "wake", ("wake",))        # lets dispatch re-check right at the slot
        if visit.online and visit.arrival is None and visit.cancel_at is None:
            # A genuine no-show: the system flags it after the grace period, same as the
            # generator's own timer. This is bookkeeping only (see queue_manager.py); it does
            # not change anyone else's queue position, but it is still a logged event, so the
            # generator takes an extra "something happened" snapshot round here too.
            add(visit.slot + no_show_after_seconds, "flag_check", ("noop",))
        if visit.start is not None:
            add(visit.end, "finish_consultation", ("finish_consultation",))

    for event in sim.events:
        if event["event_type"] == "no_show_confirmed":
            actions.append((_parse_ts(event["event_timestamp"]), _RANK["flag_check"],
                            ("confirm_no_show", event["affected_visit_id"].visit_id)))
        elif event["event_type"] == "emergency_added":
            actions.append((_parse_ts(event["event_timestamp"]), _RANK["emergency"],
                            ("report_emergency",)))
        elif event["event_type"] == "emergency_completed":
            actions.append((_parse_ts(event["event_timestamp"]), _RANK["finish_emergency"],
                            ("finish_emergency",)))

    for start, end in sim.away:
        actions.append((at(day, start), _RANK["away"], ("report_unavailable",)))
        actions.append((at(day, end), _RANK["away"], ("report_available",)))

    add(sim.shift[0], "wake", ("wake",))
    for _, finish in sim.breaks:
        add(finish, "wake", ("wake",))

    actions.sort(key=lambda item: (item[0], item[1]))
    return actions


def _apply(processor: EventProcessor, kind: str, args: tuple) -> None:
    if kind == "book_online":
        visit_id, patient_type, slot, sequence = args
        processor.book_online(visit_id, patient_type, slot, sequence)
    elif kind == "register_walk_in":
        visit_id, patient_type, sequence = args
        processor.register_walk_in(visit_id, patient_type, sequence)
    elif kind == "cancel":
        processor.cancel(args[0])
    elif kind == "arrive":
        processor.arrive(args[0])
    elif kind == "finish_consultation":
        processor.finish_consultation()
    elif kind == "report_emergency":
        processor.report_emergency()
    elif kind == "finish_emergency":
        processor.finish_emergency()
    elif kind == "confirm_no_show":
        processor.confirm_no_show(args[0])
    elif kind == "report_unavailable":
        processor.report_unavailable()
    elif kind == "report_available":
        processor.report_available()
    elif kind in ("wake", "noop"):
        pass
    else:
        raise AssertionError(f"unhandled replay action {kind!r}")


# The fields every snapshot is compared on: the Stage 2 snapshot columns that depend on queue
# state (identifiers and the always-empty Stage 1-derived columns are not compared here).
_SNAPSHOT_FIELDS = [
    "patients_ahead", "new_patient_count_ahead", "followup_count_ahead",
    "report_review_count_ahead", "doctor_recent_avg_service_time", "doctor_recent_patient_count",
    "doctor_availability", "break_time_remaining", "emergency_queue_count",
    "minutes_until_next_break", "booked_ahead_upcoming", "current_patient_visit_id",
    "current_patient_elapsed_time", "visit_ids_ahead",
]


def _generator_snapshot_as_dict(snapshot: dict, day) -> dict:
    out = {key: snapshot[key] for key in _SNAPSHOT_FIELDS if key in snapshot}
    out["prediction_timestamp"] = at(day, snapshot["now"])
    out["current_patient_visit_id"] = (None if snapshot["current"] is None
                                       else snapshot["current"].visit_id)
    out["visit_ids_ahead"] = [visit.visit_id for visit in snapshot["visit_ids_ahead"]]
    return out


def _mine_snapshot_as_dict(snapshot: dict) -> dict:
    out = {key: snapshot[key] for key in _SNAPSHOT_FIELDS}
    out["prediction_timestamp"] = snapshot["prediction_timestamp"]
    return out


def _fields_differ(expected: dict, actual: dict) -> list[str]:
    diffs = []
    for key in expected:
        a, b = expected[key], actual[key]
        if isinstance(a, float) and isinstance(b, float):
            if abs(a - b) > 1e-6:
                diffs.append(key)
        elif a != b:
            diffs.append(key)
    return diffs


def replay_day(sim, day, app_cfg) -> dict:
    """Replay one simulated doctor-day. Returns call/snapshot mismatches (empty if none) plus
    coverage counters, so the caller can assert both correctness and scenario coverage."""
    manager = build_manager(sim, day, app_cfg)
    processor = EventProcessor(manager)
    no_show_after = app_cfg["online"]["no_show_flag_after_minutes"] * 60
    late_threshold = app_cfg["online"]["late_threshold_minutes"] * 60
    actions = build_actions(sim, day, no_show_after)

    mine_snapshots: dict[str, list[dict]] = {}
    my_calls: list[tuple] = []
    errors: list[tuple] = []

    index = 0
    while index < len(actions):
        now = actions[index][0]
        batch = []
        while index < len(actions) and actions[index][0] == now:
            batch.append(actions[index][2])
            index += 1
        processor.begin_tick(now)
        for closure in batch:
            kind, *args = closure
            try:
                _apply(processor, kind, args)
            except Exception as exc:                                    # noqa: BLE001
                errors.append((now, kind, args, str(exc)))
        for visit_id, snapshot in processor.entry_snapshots().items():
            mine_snapshots.setdefault(visit_id, []).append(snapshot)
        dispatched = manager.dispatch_next(now)
        if dispatched is not None:
            my_calls.append((now, dispatched))
        for visit_id, snapshot in processor.snapshot_others().items():
            mine_snapshots.setdefault(visit_id, []).append(snapshot)

    generator_calls = [
        (_parse_ts(event["event_timestamp"]),
         EMERGENCY if event["event_type"] == "emergency_started" else
         event["affected_visit_id"].visit_id)
        for event in sim.events if event["event_type"] in ("consultation_started",
                                                           "emergency_started")]

    call_mismatches = []
    for index in range(max(len(generator_calls), len(my_calls))):
        expected = generator_calls[index] if index < len(generator_calls) else None
        actual = my_calls[index] if index < len(my_calls) else None
        if expected != actual:
            call_mismatches.append((index, expected, actual))

    snapshot_mismatches = []
    total_snapshots = 0
    for visit in sim.visits:
        expected_list = sim.snapshots.get(id(visit), [])
        actual_list = mine_snapshots.get(visit.visit_id, [])
        if len(expected_list) != len(actual_list):
            snapshot_mismatches.append((visit.visit_id, "count",
                                        len(expected_list), len(actual_list)))
            continue
        for position, (expected, actual) in enumerate(zip(expected_list, actual_list)):
            diffs = _fields_differ(_generator_snapshot_as_dict(expected, day),
                                   _mine_snapshot_as_dict(actual))
            for field in diffs:
                snapshot_mismatches.append((visit.visit_id, position, field))
            total_snapshots += 1

    return {
        "errors": errors,
        "call_mismatches": call_mismatches,
        "snapshot_mismatches": snapshot_mismatches,
        "total_calls": len(generator_calls),
        "total_snapshots": total_snapshots,
        "no_shows": sum(v.online and v.arrival is None and not v.cancelled for v in sim.visits),
        "late_arrivals": sum(v.online and v.arrival is not None
                             and (v.arrival - v.slot) > late_threshold for v in sim.visits),
        "cancellations": sum(v.cancelled for v in sim.visits),
        "emergencies": sum(1 for e in sim.events if e["event_type"] == "emergency_added"),
        "absences": len(sim.away),
    }
