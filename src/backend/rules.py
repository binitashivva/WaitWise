"""What the server refuses before the queue manager sees it (never applied during replay)."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from src.backend import clock
from src.backend.actions import ActionRejected
from src.backend.schedules import at_clock
from src.data.schema import PATIENT_TYPES
from src.queue.queue_manager import QueueManager

FUTURE_ALLOWED = {"book_online", "cancel"}        # everything else happens on the day itself


def check_action(action: str, args: dict, queue: QueueManager, day: date, now: datetime,
                 working: bool, booking: dict) -> None:
    if day < now.date():
        raise ActionRejected("that day is over; no more queue actions can be made on it")
    if day > now.date() and action not in FUTURE_ALLOWED:
        raise ActionRejected("this can only be done on the day itself")
    if action not in ("book_online", "register_walk_in"):
        return
    if not working:
        raise ActionRejected("the doctor does not work that day")
    if args.get("patient_type") not in (*PATIENT_TYPES, None):
        raise ActionRejected("unknown patient type")
    if action == "register_walk_in":
        if now > at_clock(day, booking["walk_in_close"]):
            raise ActionRejected(f"walk-in registration closed at {booking['walk_in_close']}")
    else:
        if (day - now.date()).days > booking["max_days_ahead"]:
            raise ActionRejected(f"bookings open {booking['max_days_ahead']} days ahead")
        _check_slot(clock.from_text(args["slot"]), queue, day, now, booking)


def _check_slot(slot: datetime, queue: QueueManager, day: date, now: datetime,
                booking: dict) -> None:
    first, last = at_clock(day, booking["first_slot"]), at_clock(day, booking["last_slot"])
    if slot.date() != day or slot <= now:
        raise ActionRejected("the slot is in the past or on another day")
    if not first <= slot <= last:
        raise ActionRejected(f"slots run from {booking['first_slot']} to {booking['last_slot']}")
    if (slot - first) % timedelta(minutes=booking["slot_minutes"]):
        raise ActionRejected(f"slots are every {booking['slot_minutes']} minutes")
    schedule = queue.schedule
    if not schedule.shift_start <= slot < schedule.shift_end or schedule.is_on_break(slot):
        raise ActionRejected("the doctor is not seeing patients at that time")
    if any(v.online and v.slot == slot and not v.cancelled and not v.no_show_confirmed
           for v in queue.visits.values()):
        raise ActionRejected("that slot is already booked")


def bookings_outside(queue: QueueManager, hours: dict | None) -> list[str]:
    """Visits a new schedule would strand: all of them if the day stops being a working day."""
    open_visits = [v for v in queue.visits.values()
                   if v.start is None and not v.cancelled and not v.no_show_confirmed]
    if hours is None:
        return [_describe(v) for v in open_visits]
    start, end = (clock.from_text(hours[name]) for name in ("shift_start", "shift_end"))
    breaks = [(clock.from_text(a), clock.from_text(b)) for a, b in hours["breaks"]]
    return [_describe(v) for v in open_visits if v.online
            and (not start <= v.slot < end or any(a <= v.slot < b for a, b in breaks))]


def _describe(visit) -> str:
    when = f"{visit.slot:%H:%M}" if visit.online else "walk-in"
    return f"token {visit.sequence} ({when})"
