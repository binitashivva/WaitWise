"""Doctors and their working hours: a weekly template per doctor, with date overrides."""

from __future__ import annotations

import re
from datetime import date, datetime, time
from pathlib import Path

import pandas as pd

from src.backend import clock
from src.backend.actions import ActionRejected
from src.backend.models import Doctor, ScheduleOverride, ScheduleTemplate


def load_doctors(session, data_dir: str | Path, data_cfg: dict) -> int:
    """Add the synthetic doctors (the models know only these IDs), with the configured hours.
    A doctor already there is left alone: an admin may have changed them. Returns how many were
    added."""
    table = pd.read_csv(Path(data_dir) / "doctor_schedules.csv")
    doctors = table[["doctor_id", "specialization"]].drop_duplicates()
    hours = data_cfg["schedule"]
    breaks = [hours["ward_round"], hours["lunch"]]
    check_hours(*hours["shift"], breaks)
    new = [(doctor_id, specialization)
           for doctor_id, specialization in doctors.itertuples(index=False)
           if session.get(Doctor, doctor_id) is None]
    for doctor_id, specialization in new:
        session.add(Doctor(doctor_id=doctor_id, specialization=specialization, active=True))
    session.flush()
    for doctor_id, _ in new:
        for weekday in data_cfg["period"]["working_weekdays"]:
            session.merge(ScheduleTemplate(doctor_id=doctor_id, weekday=weekday,
                                           shift_start=hours["shift"][0],
                                           shift_end=hours["shift"][1], breaks=breaks))
    return len(new)


def check_hours(shift_start: str, shift_end: str, breaks: list) -> None:
    """Refuse hours that cannot happen: HH:MM times, the shift starting before it ends, and
    breaks in order, inside the shift and not overlapping."""
    def moment(text) -> time:
        if not isinstance(text, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", text):
            raise ActionRejected(f"invalid hours: {text!r} is not a time as HH:MM")
        return time.fromisoformat(text)

    start, end = moment(shift_start), moment(shift_end)
    if start >= end:
        raise ActionRejected("invalid hours: the shift must start before it ends")
    previous = start
    for pair in breaks:
        if len(pair) != 2:
            raise ActionRejected("invalid hours: a break needs a start and an end")
        first, last = moment(pair[0]), moment(pair[1])
        if first >= last:
            raise ActionRejected("invalid hours: a break must start before it ends")
        if first < start or last > end:
            raise ActionRejected("invalid hours: breaks must be inside the shift")
        if first < previous:
            raise ActionRejected("invalid hours: breaks must be in order and must not overlap")
        previous = last


def at_clock(day: date, text: str) -> datetime:
    return datetime.combine(day, time.fromisoformat(text))


def hours_text(day: date, shift_start: str, shift_end: str, breaks: list) -> dict:
    """HH:MM hours as the ISO times stored in actions and queues."""
    iso = lambda value: clock.to_text(at_clock(day, value))       # noqa: E731
    return {"shift_start": iso(shift_start), "shift_end": iso(shift_end),
            "breaks": [[iso(a), iso(b)] for a, b in breaks]}


def schedule_for(session, doctor_id: str, day: date) -> dict | None:
    """The day's hours as ISO times, or None if the doctor does not work that day."""
    row = session.get(ScheduleOverride, (doctor_id, day))
    if row is not None and not row.working:
        return None
    if row is None:
        row = session.get(ScheduleTemplate, (doctor_id, day.weekday()))
    if row is None:
        return None
    return hours_text(day, row.shift_start, row.shift_end, row.breaks)
