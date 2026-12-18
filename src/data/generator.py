"""Discrete-event simulation of doctor-wise OPD queues (spec 6).

Each doctor-day is simulated independently. Times are integer seconds since
midnight, so timestamps, durations and targets agree exactly.

The queue rules here are the approved simulation defaults, not the production
queue manager (build step 8).
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from src.data.schema import COLUMNS, PATIENT_TYPES, TYPE_COUNT_COLUMNS


def load_config(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def clock(text: str) -> int:
    hours, minutes = text.split(":")
    return int(hours) * 3600 + int(minutes) * 60


def stamp(day: date, seconds: int | None) -> str | None:
    if seconds is None:
        return None
    moment = datetime.combine(day, datetime.min.time()) + timedelta(seconds=int(seconds))
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def minutes(seconds: int) -> float:
    return round(seconds / 60, 4)


def lognormal(rng: np.random.Generator, mean: float, cv: float, low: float, high: float) -> float:
    sigma = np.sqrt(np.log1p(cv**2))
    return float(np.clip(rng.lognormal(np.log(mean) - sigma**2 / 2, sigma), low, high))


@dataclass
class Visit:
    patient_type: str
    online: bool
    slot: int | None = None
    registration: int = 0          # walk-ins: same day; online: seconds before midnight
    arrival: int | None = None     # None: never arrives
    cancel_at: int | None = None
    cancelled: bool = False
    start: int | None = None
    end: int | None = None
    type_missing: bool = False
    arrival_missing: bool = False
    number: int = 0

    @property
    def visit_id(self) -> str:
        return f"V{self.number:06d}"

    @property
    def recorded_type(self) -> str | None:
        return None if self.type_missing else self.patient_type


class DoctorDay:
    def __init__(self, cfg: dict, rng: np.random.Generator, day: date,
                 doctor_id: str, specialization: str, factor: float):
        self.cfg, self.rng, self.day = cfg, rng, day
        self.doctor_id, self.specialization, self.factor = doctor_id, specialization, factor
        self.spec = cfg["specialties"][specialization]
        schedule = cfg["schedule"]
        self.shift = tuple(clock(t) for t in schedule["shift"])
        self.breaks = [tuple(clock(t) for t in schedule[name]) for name in ("ward_round", "lunch")]
        self.grace = cfg["online"]["priority_grace_minutes"] * 60

        self.visits: list[Visit] = []
        self.away: list[tuple[int, int]] = []       # (start, end) of unavailability
        self.current: Visit | None = None
        self.emergency_end: int | None = None
        self.emergencies_pending: list[int] = []     # durations in seconds
        self.completed: list[tuple[int, int]] = []   # (end, duration)
        self.events: list[dict] = []
        self.snapshots: dict[int, list[dict]] = {}   # keyed by id(visit)

    # ----- inputs -----------------------------------------------------------

    def create_visits(self, volume_factor: float) -> None:
        rng, spec = self.rng, self.spec
        total = int(rng.poisson(spec["visits_per_doctor_day"] * volume_factor))
        online_count = int(rng.binomial(total, spec["online_share"]))
        mix = np.array([spec["patient_type_mix"][t] for t in PATIENT_TYPES])

        online, walk = self.cfg["online"], self.cfg["walk_in"]
        first, last = clock(online["first_slot"]), clock(online["last_slot"])
        open_slots = [s for s in range(first, last + 1, 300)
                      if not any(a <= s < b for a, b in self.breaks)]
        picks = np.linspace(0, len(open_slots) - 1, online_count).round().astype(int)
        slots = [open_slots[i] for i in picks]

        for index in range(total):
            visit = Visit(str(rng.choice(PATIENT_TYPES, p=mix)), online=index < online_count)
            if visit.online:
                self._plan_online(visit, slots[index])
            else:
                peak = rng.random() < walk["peak_share"]
                low, high = ((walk["first_registration"], walk["peak_end"]) if peak
                             else (walk["peak_end"], walk["registration_close"]))
                visit.registration = int(rng.integers(clock(low), clock(high)))
                visit.arrival = visit.registration
                if rng.random() < self.cfg["cancellation"]["rate"]:
                    delay = rng.integers(*[m * 60 for m in walk["cancel_delay_minutes"]])
                    visit.cancel_at = visit.registration + int(delay)
            visit.type_missing = rng.random() < self.cfg["missing"]["patient_type_rate"]
            self.visits.append(visit)

    def _plan_online(self, visit: Visit, slot: int) -> None:
        rng, online, cancel = self.rng, self.cfg["online"], self.cfg["cancellation"]
        visit.slot = slot
        ahead = rng.integers(online["booked_days_ahead"][0], online["booked_days_ahead"][1] + 1)
        visit.registration = -int(ahead) * 86400 + int(rng.integers(clock("08:00"), clock("20:00")))

        offset = rng.normal(online["arrival_offset_mean"], online["arrival_offset_sd"])
        offset = np.clip(offset, *online["arrival_offset_limits"])
        visit.arrival = slot + int(round(offset * 60))

        outcome = rng.random()
        if outcome < cancel["rate"]:
            visit.arrival = None
            if rng.random() < cancel["online_before_day_share"]:
                visit.cancel_at = int(rng.integers(visit.registration + 60, 0))
            else:
                earliest = clock("08:00")
                latest = max(earliest + 60, slot + online["arrival_offset_limits"][0] * 60)
                visit.cancel_at = int(rng.integers(earliest, latest))
        elif rng.random() < online["no_show_rate"]:
            visit.arrival = None
        visit.arrival_missing = (visit.arrival is not None
                                 and rng.random() < self.cfg["missing"]["online_arrival_time_rate"])

    # ----- state ------------------------------------------------------------

    def on_time(self, visit: Visit) -> bool:
        """Online patient holding slot priority (arrived, or still expected)."""
        return visit.online and (visit.arrival is None or visit.arrival <= visit.slot + self.grace)

    def priority(self, visit: Visit) -> tuple[int, int, int]:
        if visit.online and self.on_time(visit):
            return (0, visit.slot, visit.number)
        return (1, visit.arrival, visit.number)

    def waiting(self, visit: Visit, now: int) -> bool:
        return (visit.arrival is not None and visit.arrival <= now
                and visit.start is None and not visit.cancelled)

    def ahead_of(self, target: Visit, now: int) -> list[Visit]:
        """Visits expected before the target, using only what is known at `now`."""
        key = self.priority(target)
        result = []
        for other in self.visits:
            if other is target or other.start is not None or other.cancelled:
                continue
            if self.waiting(other, now):
                if key[0] == 0:
                    ahead = other.online and self.on_time(other) and self.priority(other) < key
                elif other.online and self.on_time(other):
                    ahead = other.slot <= now
                else:
                    ahead = self.priority(other) < key
            else:
                # Booked but not here yet: counted until the grace period ends.
                not_arrived = other.online and (other.arrival is None or other.arrival > now)
                if not (not_arrived and now <= other.slot + self.grace):
                    continue
                if key[0] == 0:
                    ahead = (other.slot, other.number) < (key[1], key[2])
                else:
                    ahead = other.slot <= now
            if ahead:
                result.append(other)
        return sorted(result, key=lambda v: (v.slot if v.online else v.arrival, v.number))

    def booked_upcoming(self, target: Visit, now: int) -> int:
        """Booked slots due soon that will take priority over the target.

        Uses only the booking list and cancellations known at `now`, never
        whether those patients will actually arrive. Zero for an online target
        holding slot priority: its earlier slots are already counted as ahead.
        """
        if self.priority(target)[0] == 0:
            return 0
        horizon = now + self.cfg["snapshots"]["upcoming_booked_window_minutes"] * 60
        return sum(v.online and not v.cancelled and now < v.slot <= horizon for v in self.visits)

    def availability(self, now: int) -> str:
        if self.emergency_end is not None:
            return "Emergency"
        if now < self.shift[0]:
            return "Off shift"
        if any(a <= now < b for a, b in self.away):
            return "Unavailable"
        if any(a <= now < b for a, b in self.breaks):
            return "Break"
        return "Available"

    def log(self, now: int, event_type: str, source: str, visit: Visit | None = None,
            ahead: int | None = None) -> None:
        if visit is not None and ahead is None and visit.start is None and not visit.cancelled:
            if self.waiting(visit, now):
                ahead = len(self.ahead_of(visit, now)) + (self.current is not None)
        status = "In consultation" if self.current is not None else self.availability(now)
        self.events.append({
            "doctor_id": self.doctor_id,
            "event_timestamp": stamp(self.day, now),
            "event_type": event_type,
            "affected_visit_id": visit,
            "queue_position": None if ahead is None else ahead + 1,
            "patients_ahead": ahead,
            "doctor_status": status,
            "event_source": source,
        })

    def snapshot(self, target: Visit, now: int) -> None:
        ahead = self.ahead_of(target, now)
        window = self.cfg["snapshots"]["recent_window_minutes"] * 60
        recent = [d for end, d in self.completed if now - window < end <= now]
        current_break = next((b for a, b in self.breaks if a <= now < b), None)
        next_break = next((a for a, _ in self.breaks if a > now), None)
        counts = {col: sum(v.recorded_type == kind for v in ahead)
                  for kind, col in TYPE_COUNT_COLUMNS.items()}
        self.snapshots.setdefault(id(target), []).append({
            "now": now,
            "patients_ahead": len(ahead) + (self.current is not None),
            **counts,
            "doctor_recent_avg_service_time": minutes(sum(recent) / len(recent)) if recent else None,
            "doctor_recent_patient_count": len(recent),
            "doctor_availability": self.availability(now),
            "break_time_remaining": minutes(current_break - now) if current_break else 0.0,
            "emergency_queue_count": len(self.emergencies_pending) + (self.emergency_end is not None),
            "visit_ids_ahead": ahead,
            "current": self.current,
            "current_patient_elapsed_time":
                None if self.current is None else minutes(now - self.current.start),
            "minutes_until_next_break": None if next_break is None else minutes(next_break - now),
            "booked_ahead_upcoming": self.booked_upcoming(target, now),
        })

    # ----- simulation -------------------------------------------------------

    def run(self) -> None:
        rng, events_cfg = self.rng, self.cfg["events"]
        queue: list[tuple[int, int, str, object]] = []
        order = 0

        def push(at: int, kind: str, item: object = None) -> None:
            nonlocal order
            heapq.heappush(queue, (at, order, kind, item))
            order += 1

        for visit in self.visits:
            if visit.cancel_at is not None:
                if visit.cancel_at < 0:            # cancelled before the day
                    visit.cancelled = True
                    self.log(visit.cancel_at, "cancellation", "Reception", visit)
                else:
                    push(visit.cancel_at, "cancel", visit)
            if visit.arrival is not None:
                push(visit.arrival, "arrive", visit)
            if visit.online and not visit.cancelled:
                push(visit.slot, "wake")           # an early patient becomes eligible
                if visit.arrival is None and visit.cancel_at is None:
                    online = self.cfg["online"]
                    push(visit.slot + online["no_show_flag_after_minutes"] * 60, "flag", visit)
                    low, high = online["no_show_confirm_after_minutes"]
                    push(visit.slot + int(rng.integers(low * 60, high * 60 + 1)), "confirm", visit)

        if rng.random() < events_cfg["late_start_probability"]:
            low, high = events_cfg["late_start_minutes"]
            self.away.append((self.shift[0], self.shift[0] + int(rng.integers(low * 60, high * 60 + 1))))
        if rng.random() < events_cfg["unavailability_probability"]:
            low, high = events_cfg["unavailability_minutes"]
            begin = int(rng.integers(self.shift[0], self.shift[1] - high * 60))
            self.away.append((begin, begin + int(rng.integers(low * 60, high * 60 + 1))))
        for begin, finish in self.away:
            push(begin, "leave")
            push(finish, "return", finish)

        push(self.shift[0], "wake")
        for _, finish in self.breaks:
            push(finish, "wake")

        for _ in range(int(rng.poisson(self.spec["emergencies_per_doctor_day"]))):
            low, high = events_cfg["emergency_bounds_minutes"]
            length = lognormal(rng, events_cfg["emergency_mean_minutes"],
                               events_cfg["emergency_coefficient_of_variation"], low, high)
            push(int(rng.integers(*self.shift)), "emergency", round(length * 60))

        while queue:
            now = queue[0][0]
            logged_before = len(self.events)
            entered: list[Visit] = []
            while queue and queue[0][0] == now:
                _, _, kind, item = heapq.heappop(queue)
                self._apply(now, kind, item, entered)

            # Queue-entry snapshot is taken before the doctor can call the patient.
            for visit in entered:
                if not visit.cancelled:
                    self.snapshot(visit, now)
            self._dispatch(now, push)
            if len(self.events) > logged_before:
                for visit in self.visits:
                    if self.waiting(visit, now) and visit not in entered:
                        self.snapshot(visit, now)

    def _apply(self, now: int, kind: str, item, entered: list[Visit]) -> None:
        if kind == "arrive":
            if not item.cancelled:
                entered.append(item)
                if item.online:
                    self.log(now, "patient_arrived", "Reception", item)
                else:
                    self.log(now, "new_registration", "Reception", item)
        elif kind == "cancel":
            if item.start is None:
                ahead = None
                if self.waiting(item, now):
                    ahead = len(self.ahead_of(item, now)) + (self.current is not None)
                item.cancelled = True
                self.log(now, "cancellation", "Reception", item, ahead)
        elif kind == "flag":
            self.log(now, "no_show_flagged", "System", item)
        elif kind == "confirm":
            self.log(now, "no_show_confirmed", "Reception", item)
        elif kind == "leave":
            self.log(now, "doctor_unavailable", "Doctor")
        elif kind == "return":
            if not any(a <= now < b for a, b in self.away):
                self.log(now, "doctor_available", "Doctor")
        elif kind == "emergency":
            self.emergencies_pending.append(item)
            self.log(now, "emergency_added", "Doctor")
        elif kind == "finish_emergency":
            self.emergency_end = None
            self.log(now, "emergency_completed", "Doctor")
        elif kind == "finish":
            self.current = None
            self.completed.append((item.end, item.end - item.start))
            self.log(now, "consultation_completed", "Doctor", item)

    def _dispatch(self, now: int, push) -> None:
        if self.current is not None or self.emergency_end is not None:
            return
        if now < self.shift[0] or any(a <= now < b for a, b in self.away):
            return
        if self.emergencies_pending:               # may interrupt a scheduled break
            self.emergency_end = now + self.emergencies_pending.pop(0)
            self.log(now, "emergency_started", "Doctor")
            push(self.emergency_end, "finish_emergency")
            return
        if any(a <= now < b for a, b in self.breaks):
            return
        eligible = [v for v in self.visits if self.waiting(v, now)
                    and not (v.online and self.on_time(v) and v.slot > now)]
        if not eligible:
            return
        visit = min(eligible, key=self.priority)
        consult = self.cfg["consultation"]
        mean = self.spec["mean_minutes"][visit.patient_type] * self.factor
        if now >= clock(consult["late_shift_from"]):
            mean *= consult["late_shift_factor"]
        length = lognormal(self.rng, mean, consult["coefficient_of_variation"],
                           *self.spec["bounds_minutes"])
        visit.start, visit.end = now, now + round(length * 60)
        self.current = visit
        self.log(now, "consultation_started", "Nurse", visit, ahead=0)
        push(visit.end, "finish", visit)

    # ----- output rows ------------------------------------------------------

    def schedule_row(self) -> dict:
        changed = max((b for _, b in self.away), default=None)
        values = [
            self.doctor_id, self.specialization, self.day.isoformat(),
            *[stamp(self.day, t) for t in self.shift],
            *[stamp(self.day, t) for t in self.breaks[1]],
            *[stamp(self.day, t) for t in self.breaks[0]],
            "Available", stamp(self.day, changed),
        ]
        return dict(zip(COLUMNS["doctor_schedules"], values))

    def visit_row(self, visit: Visit) -> dict:
        if visit.arrival is None:
            status = "Not arrived"
        elif not visit.online:
            status = "Walk-in"
        else:
            status = "Late" if visit.arrival > visit.slot else "On time"
        if visit.start is not None:
            outcome = "Completed"
        else:
            outcome = "Cancelled" if visit.cancelled else "No-show"
        entered = visit.arrival
        if visit.cancelled and visit.online:
            entered = None
        return {
            "patient_id": f"P{visit.number:06d}",
            "visit_id": visit.visit_id,
            "patient_type": visit.recorded_type,
            "appointment_type": "Online" if visit.online else "Walk-in",
            "specialization": self.specialization,
            "doctor_id": self.doctor_id,
            "appointment_date": self.day.isoformat(),
            "appointment_time": stamp(self.day, visit.slot),
            "registration_time": stamp(self.day, visit.registration),
            "queue_entry_time": stamp(self.day, entered),
            "arrival_time": None if visit.arrival_missing else stamp(self.day, visit.arrival),
            "arrival_status": status,
            "visit_status": outcome,
        }

    def consultation_row(self, visit: Visit, number: int) -> dict:
        hour = visit.start // 3600
        return {
            "consultation_id": f"C{number:06d}",
            "visit_id": visit.visit_id,
            "doctor_id": self.doctor_id,
            "specialization": self.specialization,
            "patient_type": visit.recorded_type,
            "appointment_type": "Online" if visit.online else "Walk-in",
            "appointment_time": stamp(self.day, visit.slot),
            "consultation_start_time": stamp(self.day, visit.start),
            "consultation_end_time": stamp(self.day, visit.end),
            "day_of_week": self.day.strftime("%A"),
            "time_of_day": "Morning" if hour < 12 else "Afternoon" if hour < 17 else "Evening",
            "actual_consultation_time": minutes(visit.end - visit.start),
        }

    def training_rows(self, visit: Visit) -> list[dict]:
        """Queue-entry snapshot plus a random sample of later ones."""
        # At the call time itself the patient is no longer waiting.
        taken = self.snapshots.get(id(visit), [])
        first = taken[:1]
        later = [s for s in taken[1:] if s["now"] < visit.start]
        limit = self.cfg["snapshots"]["max_per_visit"] - 1
        if len(later) > limit:
            keep = sorted(self.rng.choice(len(later), limit, replace=False))
            later = [later[i] for i in keep]

        rows = []
        for snap in first + later:
            now = snap.pop("now")
            current = snap.pop("current")
            ahead = snap.pop("visit_ids_ahead")
            reference = now if not visit.online else max(now, visit.slot)
            rows.append({
                "visit_id": visit.visit_id,
                "doctor_id": self.doctor_id,
                "specialization": self.specialization,
                "prediction_timestamp": stamp(self.day, now),
                "appointment_type": "Online" if visit.online else "Walk-in",
                "patient_type": visit.recorded_type,
                "scheduled_appointment_time": stamp(self.day, visit.slot),
                "queue_entry_time": stamp(self.day, visit.arrival),
                **snap,
                "predicted_service_time_ahead": None,
                "current_patient_remaining_time": None,
                "actual_waiting_time": minutes(visit.start - reference),
                "actual_consultation_start": stamp(self.day, visit.start),
                "visit_ids_ahead": ";".join(v.visit_id for v in ahead) or None,
                "current_patient_visit_id": None if current is None else current.visit_id,
            })
        return rows


def generate(cfg: dict) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(cfg["seed"])
    period = cfg["period"]
    first = date.fromisoformat(period["start_date"])
    last = date.fromisoformat(period["end_date"])

    doctors = []
    for name, spec in cfg["specialties"].items():
        for index in range(1, spec["doctors"] + 1):
            factor = float(rng.uniform(*cfg["consultation"]["doctor_factor_range"]))
            doctors.append((f"D-{spec['code']}-{index:02d}", name, factor))

    rows: dict[str, list[dict]] = {name: [] for name in COLUMNS}
    visit_number = 0
    day = first
    while day <= last:
        if day.weekday() in period["working_weekdays"]:
            volume = period["weekday_volume_factor"][period["working_weekdays"].index(day.weekday())]
            for doctor_id, specialization, factor in doctors:
                sim = DoctorDay(cfg, rng, day, doctor_id, specialization, factor)
                sim.create_visits(volume)
                for visit in sim.visits:
                    visit_number += 1
                    visit.number = visit_number
                sim.run()

                rows["doctor_schedules"].append(sim.schedule_row())
                for visit in sim.visits:
                    rows["patient_visits"].append(sim.visit_row(visit))
                    if visit.start is not None:
                        rows["consultation_records"].append(
                            sim.consultation_row(visit, len(rows["consultation_records"]) + 1))
                        rows["waiting_time_training"].extend(sim.training_rows(visit))
                for event in sorted(sim.events, key=lambda e: e["event_timestamp"]):
                    affected = event["affected_visit_id"]
                    event["affected_visit_id"] = None if affected is None else affected.visit_id
                    event["event_id"] = f"E{len(rows['queue_events']) + 1:07d}"
                    rows["queue_events"].append(event)
        day += timedelta(days=1)

    for number, row in enumerate(rows["waiting_time_training"], start=1):
        row["prediction_id"] = f"S{number:07d}"

    frames = {name: pd.DataFrame(rows[name], columns=columns) for name, columns in COLUMNS.items()}
    for name in ("queue_position", "patients_ahead"):
        frames["queue_events"][name] = frames["queue_events"][name].astype("Int64")
    return frames


def write(frames: dict[str, pd.DataFrame], out_dir: str | Path) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, frame in frames.items():
        frame.to_csv(out / f"{name}.csv", index=False, lineterminator="\n")
