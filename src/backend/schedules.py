"""Doctors and their working hours: a weekly template per doctor, with date overrides."""

from __future__ import annotations

from datetime import date, datetime, time
from pathlib import Path

import pandas as pd

from src.backend import clock
from src.backend.models import Doctor, ScheduleOverride, ScheduleTemplate


def load_doctors(session, data_dir: str | Path, data_cfg: dict) -> int:
    """The synthetic doctors (the models know only these IDs), with the configured hours."""
    table = pd.read_csv(Path(data_dir) / "doctor_schedules.csv")
    doctors = table[["doctor_id", "specialization"]].drop_duplicates()
    hours = data_cfg["schedule"]
    breaks = [hours["ward_round"], hours["lunch"]]
    for doctor_id, specialization in doctors.itertuples(index=False):
        session.merge(Doctor(doctor_id=doctor_id, specialization=specialization, active=True))
    session.flush()
    for doctor_id in doctors["doctor_id"]:
        for weekday in data_cfg["period"]["working_weekdays"]:
            session.merge(ScheduleTemplate(doctor_id=doctor_id, weekday=weekday,
                                           shift_start=hours["shift"][0],
                                           shift_end=hours["shift"][1], breaks=breaks))
    return len(doctors)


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
