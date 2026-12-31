"""Doctor-wise queue manager (build step 8; spec 3.6, 6.2D/E).

One QueueManager instance represents one doctor's queue for one day. It applies the
approved queue rules (CLAUDE.md "Priority" and the 2026-12-28 queue rules) and produces
a waiting-time snapshot for any waiting patient, with the same field names and meanings
as `waiting_time_training.csv` (src/data/schema.py, src/features/stage2_features.py).
The two Stage 1-derived columns are always left empty; Phase 3 fills them from Stage 1
predictions, never from this module.

Design choices that differ deliberately from the synthetic generator
(src/data/generator.py), which simulates an idealized, zero-delay doctor:

- Starting a consultation or an emergency is always an explicit action (`start_consultation`,
  `start_emergency`), never automatic. `dispatch_next` is a convenience that performs the
  in-order choice, but only when called.
- The manager is never told a future arrival time or how long an unplanned absence will
  last; `report_unavailable` takes no duration, and a booking records only the slot, never
  a predicted arrival (spec 3.6: "the system never knows a future arrival or absence length
  unless staff entered it").
- No-show flagging applies only to online patients who have not arrived (a slot is required);
  a walk-in who leaves is cancelled by staff instead.

Every mutating method takes `now` explicitly (never reads a clock), so whole days can be
replayed deterministically, and raises QueueError for a transition that cannot happen
(e.g. finishing a consultation that never started).
"""

from __future__ import annotations

import functools
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from src.data.schema import TYPE_COUNT_COLUMNS
from src.queue.scheduler import Schedule

EMERGENCY = "__EMERGENCY__"   # dispatch_next's return value when it starts an emergency


class QueueError(Exception):
    """An event that cannot happen given the current queue state."""


def minutes(delta: timedelta) -> float:
    return round(delta.total_seconds() / 60, 4)


def _atomic(method):
    """A rejected event must leave the whole state unchanged: clock, flags, timers and the
    event log. Every public method that can mutate state is wrapped in this: on any exception
    it restores exactly the state captured on entry, then re-raises. Nested calls (e.g.
    dispatch_next calling start_consultation) are each atomic on their own, and the outermost
    one still rolls back everything, since restoring the earlier snapshot is a superset."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        last_now = self._last_now
        flag_deadlines = dict(self._flag_deadlines)
        events_length = len(self.events)
        completed_length = len(self.completed)
        current, on_emergency = self.current, self.on_emergency
        emergencies_pending = self.emergencies_pending
        away = [list(window) for window in self.away]
        visit_fields = {visit_id: dict(visit.__dict__) for visit_id, visit in self.visits.items()}
        try:
            return method(self, *args, **kwargs)
        except Exception:
            self._last_now = last_now
            self._flag_deadlines = flag_deadlines
            del self.events[events_length:]
            del self.completed[completed_length:]
            self.current, self.on_emergency = current, on_emergency
            self.emergencies_pending = emergencies_pending
            self.away = away
            for visit_id in list(self.visits):            # drop any newly created visit
                if visit_id not in visit_fields:
                    del self.visits[visit_id]
            for visit_id, fields in visit_fields.items():  # undo mutations to existing visits
                self.visits[visit_id].__dict__.update(fields)
            raise
    return wrapper


@dataclass
class Visit:
    visit_id: str
    patient_type: str | None     # New / Follow-up / Report review / None (missing or unknown)
    online: bool                 # True: Online appointment; False: Walk-in
    slot: datetime | None        # Online only
    sequence: int                # explicit tie-break (e.g. a registration counter), passed in
    registration_time: datetime
    arrival: datetime | None = None
    cancelled: bool = False
    no_show_flagged: bool = False
    no_show_confirmed: bool = False
    start: datetime | None = None
    end: datetime | None = None


class QueueManager:
    def __init__(self, doctor_id: str, specialization: str, day, schedule: Schedule,
                 late_threshold_minutes: float, no_show_flag_after_minutes: float,
                 recent_window_minutes: float, upcoming_window_minutes: float):
        self.doctor_id, self.specialization, self.day = doctor_id, specialization, day
        self.schedule = schedule
        self.late_threshold = timedelta(minutes=late_threshold_minutes)
        self.no_show_after = timedelta(minutes=no_show_flag_after_minutes)
        self.recent_window = timedelta(minutes=recent_window_minutes)
        self.upcoming_window = timedelta(minutes=upcoming_window_minutes)

        self.visits: dict[str, Visit] = {}
        self.current: Visit | None = None       # the visit in consultation, if any
        self.on_emergency: bool = False         # an emergency is being handled, if True
        self.emergencies_pending: int = 0
        self.away: list[list] = []              # mutable [start, end_or_None]
        self.completed: list[tuple[datetime, float]] = []   # (end, duration_minutes)
        self.events: list[dict] = []

        self._flag_deadlines: dict[str, datetime] = {}
        self._last_now: datetime | None = None

    # ----- small helpers -----------------------------------------------------------------

    def _get(self, visit_id: str) -> Visit:
        if visit_id not in self.visits:
            raise QueueError(f"unknown visit_id {visit_id!r}")
        return self.visits[visit_id]

    def _check_time(self, now: datetime) -> None:
        if self._last_now is not None and now < self._last_now:
            raise QueueError(f"event at {now} is before the last processed time {self._last_now}")
        self._last_now = now

    def _doctor_present(self, now: datetime) -> bool:
        """Off-shift or away: no doctor to see anyone, regardless of any override reason."""
        if not self.schedule.has_started(now):
            return False
        return not any(start <= now and (end is None or now < end) for start, end in self.away)

    def _on_time(self, visit: Visit) -> bool:
        """Online, holding slot priority: arrived within the late threshold, or not arrived yet."""
        return visit.online and (visit.arrival is None
                                 or visit.arrival - visit.slot <= self.late_threshold)

    def _priority(self, visit: Visit) -> tuple:
        if visit.online and self._on_time(visit):
            return (0, visit.slot, visit.sequence)
        return (1, visit.arrival, visit.sequence)

    def _waiting(self, visit: Visit, now: datetime) -> bool:
        return (visit.arrival is not None and visit.arrival <= now
                and visit.start is None and not visit.cancelled)

    def _ahead_of(self, target: Visit, now: datetime) -> list[Visit]:
        """Visits expected before the target, using only what is known at `now`."""
        key = self._priority(target)
        result = []
        for other in self.visits.values():
            if other is target or other.start is not None or other.cancelled:
                continue
            if self._waiting(other, now):
                if key[0] == 0:
                    ahead = other.online and self._on_time(other) and self._priority(other) < key
                elif other.online and self._on_time(other):
                    ahead = other.slot <= now
                else:
                    ahead = self._priority(other) < key
            else:
                # Booked but not here yet: counted until the grace period ends. This uses only
                # the booking (slot) and whether they have checked in by now, never whether they
                # will actually arrive.
                not_arrived = other.online and (other.arrival is None or other.arrival > now)
                if not (not_arrived and now <= other.slot + self.late_threshold):
                    continue
                if key[0] == 0:
                    ahead = (other.slot, other.sequence) < (key[1], key[2])
                else:
                    ahead = other.slot <= now
            if ahead:
                result.append(other)
        return sorted(result, key=lambda v: (v.slot if v.online else v.arrival, v.sequence))

    def _booked_upcoming(self, target: Visit, now: datetime) -> int:
        """Booked slots due soon that will take priority over the target. Zero for an on-time
        online target (its earlier slots are already counted as ahead). Excludes anyone already
        called (already in consultation or done), since they are no longer "upcoming"."""
        if self._priority(target)[0] == 0:
            return 0
        horizon = now + self.upcoming_window
        return sum(v.online and not v.cancelled and v.start is None and now < v.slot <= horizon
                   for v in self.visits.values())

    def _recent_stats(self, now: datetime) -> tuple[float | None, int]:
        window_start = now - self.recent_window
        recent = [d for end, d in self.completed if window_start < end <= now]
        if not recent:
            return None, 0
        return round(sum(recent) / len(recent) / 60, 4), len(recent)

    def _break_fields(self, now: datetime) -> tuple[float, float | None]:
        current_end = self.schedule.current_break_end(now)
        next_start = self.schedule.next_break_start(now)
        remaining = minutes(current_end - now) if current_end else 0.0
        until_next = minutes(next_start - now) if next_start else None
        return remaining, until_next

    def _log(self, now: datetime, event_type: str, source: str, visit: Visit | None = None,
             ahead: int | None = None) -> dict:
        if visit is not None and ahead is None and self._waiting(visit, now):
            ahead = len(self._ahead_of(visit, now)) + (1 if self.current is not None else 0)
        status = "In consultation" if self.current is not None else self.availability(now)
        event = {
            "doctor_id": self.doctor_id,
            "event_timestamp": now,
            "event_type": event_type,
            "affected_visit_id": None if visit is None else visit.visit_id,
            "queue_position": None if ahead is None else ahead + 1,
            "patients_ahead": ahead,
            "doctor_status": status,
            "event_source": source,
        }
        self.events.append(event)
        return event

    # ----- public queries ------------------------------------------------------------------

    def availability(self, now: datetime) -> str:
        if self.on_emergency:
            return "Emergency"
        if not self.schedule.has_started(now):
            return "Off shift"
        if any(start <= now and (end is None or now < end) for start, end in self.away):
            return "Unavailable"
        if self.schedule.is_on_break(now):
            return "Break"
        return "Available"

    def is_waiting(self, visit_id: str, now: datetime) -> bool:
        return self._waiting(self._get(visit_id), now)

    def waiting_visits(self, now: datetime) -> list[str]:
        return [v.visit_id for v in self.visits.values() if self._waiting(v, now)]

    @_atomic
    def next_in_line(self, now: datetime) -> str | None:
        """Who start_consultation would call without an override reason; None if nobody, or if
        an emergency or a break takes priority right now. Never changes state."""
        self.advance_to(now)
        if (self.current is not None or self.on_emergency or not self._doctor_present(now)
                or self.emergencies_pending > 0 or self.schedule.is_on_break(now)):
            return None
        eligible = [v for v in self.visits.values() if self._waiting(v, now)
                   and not (v.online and self._on_time(v) and v.slot > now)]
        if not eligible:
            return None
        return min(eligible, key=self._priority).visit_id

    def next_due(self, now: datetime) -> str | None:
        """When nobody is next only because every waiting patient is online and early for their
        slot: the one who comes first in the calling order. None otherwise, including whenever a
        consultation, an emergency, a break or an absent doctor is the reason. Changes nothing."""
        if (self.current is not None or self.on_emergency or self.emergencies_pending > 0
                or not self._doctor_present(now) or self.schedule.is_on_break(now)):
            return None
        waiting = [v for v in self.visits.values() if self._waiting(v, now)]
        early = [v for v in waiting if v.online and self._on_time(v) and v.slot > now]
        if not early or len(early) != len(waiting):
            return None
        return min(early, key=self._priority).visit_id

    @_atomic
    def snapshot(self, visit_id: str, now: datetime) -> dict:
        self.advance_to(now)
        target = self._get(visit_id)
        ahead = self._ahead_of(target, now)
        counts = {column: sum(v.patient_type == kind for v in ahead)
                 for kind, column in TYPE_COUNT_COLUMNS.items()}
        avg, count = self._recent_stats(now)
        remaining, until_next = self._break_fields(now)
        return {
            "visit_id": target.visit_id,
            "doctor_id": self.doctor_id,
            "specialization": self.specialization,
            "prediction_timestamp": now,
            "appointment_type": "Online" if target.online else "Walk-in",
            "patient_type": target.patient_type,
            "scheduled_appointment_time": target.slot,
            "queue_entry_time": target.arrival,
            "patients_ahead": len(ahead) + (1 if self.current is not None else 0),
            **counts,
            "predicted_service_time_ahead": None,         # filled later, from Stage 1 only
            "current_patient_remaining_time": None,
            "doctor_recent_avg_service_time": avg,
            "doctor_recent_patient_count": count,
            "doctor_availability": self.availability(now),
            "break_time_remaining": remaining,
            "minutes_until_next_break": until_next,
            "emergency_queue_count": self.emergencies_pending + (1 if self.on_emergency else 0),
            "booked_ahead_upcoming": self._booked_upcoming(target, now),
            "current_patient_visit_id": None if self.current is None else self.current.visit_id,
            "current_patient_elapsed_time":
                None if self.current is None else minutes(now - self.current.start),
            "visit_ids_ahead": [v.visit_id for v in ahead],
        }

    # ----- timers --------------------------------------------------------------------------

    @_atomic
    def advance_to(self, now: datetime) -> None:
        """Apply any no-show flag deadlines up to `now`. Call before reading or changing state."""
        self._check_time(now)
        due = sorted((vid for vid, deadline in self._flag_deadlines.items() if deadline <= now),
                    key=lambda vid: self._flag_deadlines[vid])
        for visit_id in due:
            deadline = self._flag_deadlines.pop(visit_id)
            visit = self.visits[visit_id]
            if visit.arrival is None and not visit.cancelled:
                visit.no_show_flagged = True
                self._log(deadline, "no_show_flagged", "System", visit)

    # ----- booking and arrival ---------------------------------------------------------------

    @_atomic
    def book_online(self, visit_id: str, patient_type: str | None, slot: datetime,
                    sequence: int, now: datetime, actor: str = "Reception") -> Visit:
        self._check_time(now)
        if visit_id in self.visits:
            raise QueueError(f"{visit_id} is already booked")
        visit = Visit(visit_id, patient_type, online=True, slot=slot, sequence=sequence,
                      registration_time=now)
        self.visits[visit_id] = visit
        self._flag_deadlines[visit_id] = slot + self.no_show_after
        self._log(now, "new_booking", actor, visit)
        return visit

    @_atomic
    def register_walk_in(self, visit_id: str, patient_type: str | None, sequence: int,
                         now: datetime, actor: str = "Reception") -> Visit:
        self._check_time(now)
        if visit_id in self.visits:
            raise QueueError(f"{visit_id} is already registered")
        visit = Visit(visit_id, patient_type, online=False, slot=None, sequence=sequence,
                      registration_time=now, arrival=now)
        self.visits[visit_id] = visit
        self._log(now, "new_registration", actor, visit)
        return visit

    @_atomic
    def mark_arrived(self, visit_id: str, now: datetime, actor: str = "Reception") -> None:
        self._check_time(now)
        self.advance_to(now)
        visit = self._get(visit_id)
        if visit.cancelled:
            raise QueueError(f"{visit_id} is cancelled")
        if visit.arrival is not None:
            raise QueueError(f"{visit_id} has already arrived")
        if visit.no_show_confirmed:
            raise QueueError(f"{visit_id} is a confirmed no-show; restore it first")
        visit.arrival = now
        if visit.no_show_flagged:
            visit.no_show_flagged = False
            self._log(now, "no_show_flag_cleared", actor, visit)
        self._log(now, "patient_arrived", actor, visit)

    @_atomic
    def cancel(self, visit_id: str, now: datetime, actor: str = "Reception") -> None:
        self._check_time(now)
        self.advance_to(now)
        visit = self._get(visit_id)
        if visit.start is not None:
            raise QueueError(f"{visit_id} has already started or finished its consultation")
        if visit.cancelled:
            raise QueueError(f"{visit_id} is already cancelled")
        ahead = (len(self._ahead_of(visit, now)) + (1 if self.current is not None else 0)
                if self._waiting(visit, now) else None)
        visit.cancelled = True
        self._flag_deadlines.pop(visit_id, None)
        self._log(now, "cancellation", actor, visit, ahead)

    # ----- no-show workflow (online only; a walk-in who leaves is cancelled instead) ---------

    @_atomic
    def confirm_no_show(self, visit_id: str, now: datetime, actor: str = "Reception") -> None:
        self._check_time(now)
        self.advance_to(now)
        visit = self._get(visit_id)
        if visit.arrival is not None:
            raise QueueError(f"{visit_id} has arrived; cannot confirm as a no-show")
        if not visit.no_show_flagged:
            raise QueueError(f"{visit_id} was never flagged as a no-show")
        visit.no_show_flagged = False
        visit.no_show_confirmed = True
        self._log(now, "no_show_confirmed", actor, visit)

    @_atomic
    def restore_no_show(self, visit_id: str, now: datetime, actor: str = "Reception") -> None:
        """Undo a confirmed no-show. The patient is "expected" again: mark_arrived (when staff
        see them) will set their arrival time, and by then the late threshold has long passed,
        so rule 2 applies (ordered among the walk-ins by that arrival time). A fresh no-show
        timer starts from now, the same no_show_flag_after_minutes as the original booking, so a
        second no-show can also be flagged and confirmed; arrival or cancellation stops it, same
        as the first timer (advance_to only flags a visit that is still neither)."""
        self._check_time(now)
        self.advance_to(now)
        visit = self._get(visit_id)
        if not visit.no_show_confirmed:
            raise QueueError(f"{visit_id} is not a confirmed no-show")
        visit.no_show_confirmed = False
        self._flag_deadlines[visit_id] = now + self.no_show_after
        self._log(now, "no_show_restored", actor, visit)

    # ----- doctor availability (never a known-in-advance duration) ---------------------------

    @_atomic
    def report_unavailable(self, now: datetime, actor: str = "Doctor") -> None:
        self._check_time(now)
        self.advance_to(now)
        if self.away and self.away[-1][1] is None:
            raise QueueError("the doctor is already marked unavailable")
        self.away.append([now, None])
        self._log(now, "doctor_unavailable", actor)

    @_atomic
    def report_available(self, now: datetime, actor: str = "Doctor") -> None:
        self._check_time(now)
        self.advance_to(now)
        if not self.away or self.away[-1][1] is not None:
            raise QueueError("the doctor is not currently marked unavailable")
        self.away[-1][1] = now
        self._log(now, "doctor_available", actor)

    # ----- emergencies (duration is never known in advance either) ---------------------------

    @_atomic
    def report_emergency(self, now: datetime, actor: str = "Doctor") -> None:
        self._check_time(now)
        self.advance_to(now)
        self.emergencies_pending += 1
        self._log(now, "emergency_added", actor)

    @_atomic
    def start_emergency(self, now: datetime, actor: str = "Doctor") -> None:
        self._check_time(now)
        self.advance_to(now)
        if self.current is not None:
            raise QueueError("cannot start an emergency while a consultation is running")
        if self.on_emergency:
            raise QueueError("an emergency is already in progress")
        if not self._doctor_present(now):
            raise QueueError("the doctor is not present")
        if self.emergencies_pending <= 0:
            raise QueueError("no emergency is pending")
        self.emergencies_pending -= 1
        self.on_emergency = True
        self._log(now, "emergency_started", actor)

    @_atomic
    def finish_emergency(self, now: datetime, actor: str = "Doctor") -> None:
        self._check_time(now)
        self.advance_to(now)
        if not self.on_emergency:
            raise QueueError("no emergency is in progress")
        self.on_emergency = False
        self._log(now, "emergency_completed", actor)

    # ----- consultations -----------------------------------------------------------------

    @_atomic
    def start_consultation(self, visit_id: str, now: datetime, actor: str = "Nurse",
                           reason: str | None = None) -> dict:
        """Call a patient in. In order (the choice next_in_line would make) needs no reason;
        any other choice (rule 7) does. Calling a second patient while one is in consultation,
        or calling someone who has not arrived, is rejected even with a reason. An empty or
        whitespace-only reason does not count as one: staff must give a real reason."""
        reason = reason.strip() if reason is not None else None
        if not reason:
            reason = None
        self._check_time(now)
        self.advance_to(now)
        if self.current is not None:
            raise QueueError("a consultation is already running")
        if self.on_emergency:
            raise QueueError("an emergency is in progress")
        if not self._doctor_present(now):
            raise QueueError("the doctor is not present")
        visit = self._get(visit_id)
        if visit.cancelled:
            raise QueueError(f"{visit_id} is cancelled")
        if visit.start is not None:
            raise QueueError(f"{visit_id} has already started")
        if visit.arrival is None or visit.arrival > now:
            raise QueueError(f"{visit_id} is not present")
        expected = self.next_in_line(now)
        if reason is None and expected != visit_id:
            raise QueueError(f"{visit_id} is out of order (next in line: {expected!r}); "
                             "pass a reason to call them out of order")
        visit.start = now
        self.current = visit
        event = self._log(now, "consultation_started", actor, visit, ahead=0)
        if reason is not None:
            event["reason"] = reason
        return event

    @_atomic
    def finish_consultation(self, now: datetime, actor: str = "Doctor") -> None:
        self._check_time(now)
        self.advance_to(now)
        if self.current is None:
            raise QueueError("no consultation is running")
        visit = self.current
        visit.end = now
        # Unrounded seconds, like the generator's own self.completed: _recent_stats only rounds
        # the final average, not each duration, to avoid compounding rounding error.
        self.completed.append((now, (now - visit.start).total_seconds()))
        self.current = None
        self._log(now, "consultation_completed", actor, visit)

    @_atomic
    def dispatch_next(self, now: datetime, actor: str = "Nurse") -> str | None:
        """Convenience: start whatever has priority, if the doctor is free. Runs only when
        called; nothing in this module calls it automatically."""
        self.advance_to(now)
        if self.current is not None or self.on_emergency or not self._doctor_present(now):
            return None
        if self.emergencies_pending > 0:
            self.start_emergency(now, actor="Doctor")
            return EMERGENCY
        if self.schedule.is_on_break(now):
            return None
        visit_id = self.next_in_line(now)
        if visit_id is None:
            return None
        self.start_consultation(visit_id, now, actor=actor)
        return visit_id
