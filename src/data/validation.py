"""Checks schema, bounds, null rates and target consistency of the synthetic data."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from src.data.schema import (CATEGORIES, COLUMNS, PATIENT_TYPES, STAGE1_DERIVED,
                             TYPE_COUNT_COLUMNS)

# Timestamps are whole seconds and minute values are rounded to 4 decimals.
TOLERANCE = 0.001
# Rate checks are only meaningful on a reasonably large sample.
MIN_ROWS_FOR_RATES = 2000

# Columns that may be empty. Every other column must be complete.
NULLABLE = {
    "patient_visits": {"patient_type", "appointment_time", "queue_entry_time", "arrival_time"},
    "consultation_records": {"patient_type", "appointment_time"},
    "doctor_schedules": {"availability_changed_at"},
    "queue_events": {"affected_visit_id", "queue_position", "patients_ahead"},
    "waiting_time_training": {
        "patient_type", "scheduled_appointment_time", "doctor_recent_avg_service_time",
        "visit_ids_ahead", "current_patient_visit_id", "current_patient_elapsed_time",
        "minutes_until_next_break", *STAGE1_DERIVED,
    },
}


def read(data_dir: str | Path) -> dict[str, pd.DataFrame]:
    return {name: pd.read_csv(Path(data_dir) / f"{name}.csv", low_memory=False)
            for name in COLUMNS}


def times(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, format="%Y-%m-%d %H:%M:%S", errors="coerce")


def gap(later: pd.Series, earlier: pd.Series) -> pd.Series:
    return (later - earlier).dt.total_seconds() / 60


class Report:
    def __init__(self):
        self.failures: list[str] = []
        self.passed = 0
        self.notes: list[str] = []      # diagnostics that never fail the run

    def check(self, ok: bool, message: str) -> None:
        if ok:
            self.passed += 1
        else:
            self.failures.append(message)

    def none(self, bad: pd.Series, message: str) -> None:
        count = int(bad.sum())
        self.check(count == 0, f"{message}: {count} row(s)")


def validate(frames: dict[str, pd.DataFrame], cfg: dict) -> Report:
    report = Report()
    for name, columns in COLUMNS.items():
        report.check(name in frames and list(frames[name].columns) == columns,
                     f"{name}: columns differ from the schema")
        report.check(name in frames and len(frames[name]) > 0, f"{name}: no rows")
    if report.failures:
        return report

    visits = frames["patient_visits"]
    records = frames["consultation_records"]
    schedules = frames["doctor_schedules"]
    events = frames["queue_events"]
    snaps = frames["waiting_time_training"]

    _keys_and_categories(report, frames)
    _nulls(report, frames, cfg)
    _timestamps(report, frames)
    _visits(report, visits, records, cfg)
    _consultations(report, visits, records, schedules, cfg)
    _snapshots(report, visits, records, snaps, cfg)
    _upcoming_bookings(report, visits, events, snaps, cfg)
    report.none(~events["affected_visit_id"].dropna().isin(visits["visit_id"]),
                "queue_events: unknown affected_visit_id")
    report.none(events["queue_position"].notna()
                & (events["queue_position"] != events["patients_ahead"] + 1),
                "queue_events: queue_position differs from patients_ahead + 1")
    return report


def _keys_and_categories(report: Report, frames: dict) -> None:
    for name, key in [("patient_visits", "visit_id"), ("patient_visits", "patient_id"),
                      ("consultation_records", "consultation_id"),
                      ("consultation_records", "visit_id"), ("queue_events", "event_id"),
                      ("waiting_time_training", "prediction_id")]:
        report.none(frames[name][key].duplicated(), f"{name}: duplicate {key}")
    report.none(frames["doctor_schedules"].duplicated(["doctor_id", "working_date"]),
                "doctor_schedules: duplicate doctor/day")

    doctors = frames["doctor_schedules"][["doctor_id", "specialization"]].drop_duplicates()
    specialty_of = dict(zip(doctors["doctor_id"], doctors["specialization"]))
    for name, frame in frames.items():
        report.none(~frame["doctor_id"].isin(specialty_of), f"{name}: unknown doctor_id")
        if "specialization" in frame:
            report.none(frame["doctor_id"].map(specialty_of) != frame["specialization"],
                        f"{name}: doctor and specialization disagree")
        for column, allowed in {**CATEGORIES, "patient_type": PATIENT_TYPES}.items():
            if column in frame:
                report.none(frame[column].notna() & ~frame[column].isin(allowed),
                            f"{name}: unexpected {column}")


def _nulls(report: Report, frames: dict, cfg: dict) -> None:
    for name, frame in frames.items():
        for column in frame.columns:
            if column not in NULLABLE[name]:
                report.none(frame[column].isna(), f"{name}.{column}: unexpected empty value")

    visits, snaps = frames["patient_visits"], frames["waiting_time_training"]
    online = visits["appointment_type"] == "Online"
    report.none(online == visits["appointment_time"].isna(),
                "patient_visits: appointment_time must be set for online visits only")
    report.none((visits["arrival_status"] == "Not arrived") & visits["arrival_time"].notna(),
                "patient_visits: arrival_time set for a patient who never arrived")
    report.none((visits["visit_status"] == "Completed") & visits["queue_entry_time"].isna(),
                "patient_visits: completed visit without queue_entry_time")
    for column in STAGE1_DERIVED:
        report.check(snaps[column].isna().all(),
                     f"{column}: must stay empty until Stage 1 predictions exist")

    arrived_online = visits[online & (visits["arrival_status"] != "Not arrived")]
    for label, series, expected in [
        ("patient_type", visits["patient_type"], cfg["missing"]["patient_type_rate"]),
        ("online arrival_time", arrived_online["arrival_time"],
         cfg["missing"]["online_arrival_time_rate"]),
    ]:
        if len(series) >= MIN_ROWS_FOR_RATES:
            rate = series.isna().mean()
            report.check(expected * 0.5 <= rate <= expected * 1.5,
                         f"{label}: missing rate {rate:.3f}, expected about {expected}")


def _timestamps(report: Report, frames: dict) -> None:
    columns = {
        "patient_visits": ["appointment_time", "registration_time", "queue_entry_time", "arrival_time"],
        "consultation_records": ["appointment_time", "consultation_start_time", "consultation_end_time"],
        "queue_events": ["event_timestamp"],
        "waiting_time_training": ["prediction_timestamp", "scheduled_appointment_time",
                                  "queue_entry_time", "actual_consultation_start"],
    }
    for name, names in columns.items():
        for column in names:
            raw = frames[name][column]
            report.none(raw.notna() & times(raw).isna(), f"{name}.{column}: bad timestamp")


def _visits(report: Report, visits: pd.DataFrame, records: pd.DataFrame, cfg: dict) -> None:
    completed = visits.loc[visits["visit_status"] == "Completed", "visit_id"]
    report.check(set(completed) == set(records["visit_id"]),
                 "consultation_records must match completed visits one to one")
    report.none(times(visits["registration_time"]) > times(visits["queue_entry_time"]),
                "patient_visits: queue entry before registration")

    online = visits[visits["appointment_type"] == "Online"]
    low, high = cfg["online"]["arrival_offset_limits"]
    offset = gap(times(online["arrival_time"]), times(online["appointment_time"]))
    report.none((offset < low - TOLERANCE) | (offset > high + TOLERANCE),
                "patient_visits: arrival offset outside limits")

    if len(visits) >= MIN_ROWS_FOR_RATES:
        cancelled = (visits["visit_status"] == "Cancelled").mean()
        target = cfg["cancellation"]["rate"]
        report.check(target * 0.6 <= cancelled <= target * 1.3,
                     f"cancellation rate {cancelled:.3f}, expected about {target}")
        no_show = (online["visit_status"] == "No-show").mean()
        target = cfg["online"]["no_show_rate"]
        report.check(target * 0.7 <= no_show <= target * 1.3,
                     f"online no-show rate {no_show:.3f}, expected about {target}")


def _consultations(report: Report, visits: pd.DataFrame, records: pd.DataFrame,
                   schedules: pd.DataFrame, cfg: dict) -> None:
    start = times(records["consultation_start_time"])
    end = times(records["consultation_end_time"])
    duration = records["actual_consultation_time"]
    report.none((duration - gap(end, start)).abs() > TOLERANCE,
                "consultation_records: duration differs from end - start")
    for name, spec in cfg["specialties"].items():
        low, high = spec["bounds_minutes"]
        values = duration[records["specialization"] == name]
        report.none((values < low - TOLERANCE) | (values > high + TOLERANCE),
                    f"{name}: consultation duration outside {low}-{high} minutes")

    joined = records.merge(visits, on="visit_id", suffixes=("", "_visit"))
    for column in ["doctor_id", "specialization", "appointment_type"]:
        report.none(joined[column] != joined[f"{column}_visit"],
                    f"consultation_records: {column} differs from the visit")
    began = times(joined["consultation_start_time"])
    report.none(began < times(joined["queue_entry_time"]),
                "consultation starts before queue entry")
    report.none(began < times(joined["appointment_time"]),
                "online consultation starts before its slot")

    ordered = records.assign(start=start, end=end).sort_values(["doctor_id", "start"])
    previous_end = ordered.groupby("doctor_id")["end"].shift()
    report.none(ordered["start"] < previous_end, "overlapping consultations for one doctor")

    day = records.assign(working_date=start.dt.strftime("%Y-%m-%d"), start=start).merge(
        schedules, on=["doctor_id", "working_date"], how="left", suffixes=("", "_schedule"))
    report.none(day["shift_start_time"].isna(), "consultation on a day with no schedule")
    report.none(day["start"] < times(day["shift_start_time"]), "consultation before shift start")
    for first, last in [("lunch_start_time", "lunch_end_time"),
                        ("ward_round_start", "ward_round_end")]:
        report.none((day["start"] >= times(day[first])) & (day["start"] < times(day[last])),
                    f"consultation starts during a break ({first})")


def _snapshots(report: Report, visits: pd.DataFrame, records: pd.DataFrame,
               snaps: pd.DataFrame, cfg: dict) -> None:
    started = dict(zip(records["visit_id"], records["consultation_start_time"]))
    report.check(set(snaps["visit_id"]) == set(records["visit_id"]),
                 "snapshots must cover exactly the completed visits")
    limit = cfg["snapshots"]["max_per_visit"]
    report.check(snaps.groupby("visit_id").size().max() <= limit,
                 f"more than {limit} snapshots for one visit")
    report.none(snaps["visit_id"].map(started) != snaps["actual_consultation_start"],
                "actual_consultation_start differs from the consultation record")

    now = times(snaps["prediction_timestamp"])
    entry = times(snaps["queue_entry_time"])
    start = times(snaps["actual_consultation_start"])
    slot = times(snaps["scheduled_appointment_time"])
    report.none((now < entry) | (now > start), "snapshot outside the waiting period")
    report.check((now.groupby(snaps["visit_id"]).min() == entry.groupby(snaps["visit_id"]).min()).all(),
                 "a visit has no snapshot at queue entry")

    walk_in = snaps["appointment_type"] == "Walk-in"
    report.none(walk_in != slot.isna(), "scheduled time must be set for online snapshots only")
    reference = now.where(walk_in | (now >= slot), slot)
    target = snaps["actual_waiting_time"]
    report.none((target - gap(start, reference)).abs() > TOLERANCE,
                "actual_waiting_time differs from start - reference")
    report.none(target < 0, "negative actual_waiting_time")

    ahead = snaps["visit_ids_ahead"].fillna("").str.split(";").map(lambda ids: [i for i in ids if i])
    has_current = snaps["current_patient_visit_id"].notna()
    report.none(snaps["patients_ahead"] != ahead.map(len) + has_current,
                "patients_ahead differs from the listed visits")
    report.none(has_current != snaps["current_patient_elapsed_time"].notna(),
                "current patient id and elapsed time disagree")

    info = visits.set_index("visit_id")
    listed = pd.DataFrame({"row": snaps.index, "doctor_id": snaps["doctor_id"],
                           "target": snaps["visit_id"], "other": ahead}).explode("other").dropna()
    report.none(listed["other"] == listed["target"], "a visit is listed ahead of itself")
    report.none(listed["other"].map(info["doctor_id"]) != listed["doctor_id"],
                "visit ahead belongs to another doctor or does not exist")
    kinds = listed["other"].map(info["patient_type"])
    for kind, column in TYPE_COUNT_COLUMNS.items():
        counted = (kinds == kind).groupby(listed["row"]).sum().reindex(snaps.index, fill_value=0)
        report.none(snaps[column] != counted, f"{column} differs from the listed visits")

    for column in ["booked_ahead_upcoming", "patients_ahead", "doctor_recent_patient_count", "emergency_queue_count",
                   "break_time_remaining", "minutes_until_next_break",
                   "current_patient_elapsed_time", "doctor_recent_avg_service_time"]:
        report.none(snaps[column] < 0, f"negative {column}")
    report.none((snaps["doctor_recent_patient_count"] == 0)
                != snaps["doctor_recent_avg_service_time"].isna(),
                "recent average and recent count disagree")


def _upcoming_bookings(report: Report, visits: pd.DataFrame, events: pd.DataFrame,
                       snaps: pd.DataFrame, cfg: dict) -> None:
    """Recompute booked_ahead_upcoming from the visit list and cancellation events."""
    window = np.timedelta64(cfg["snapshots"]["upcoming_booked_window_minutes"], "m")
    grace = cfg["online"]["priority_grace_minutes"]

    cancellations = events[events["event_type"] == "cancellation"]
    cancelled_at = dict(zip(cancellations["affected_visit_id"],
                            times(cancellations["event_timestamp"])))
    online = visits[visits["appointment_type"] == "Online"]
    booked = pd.DataFrame({
        "doctor_id": online["doctor_id"], "date": online["appointment_date"],
        "slot": times(online["appointment_time"]),
        "cancelled": pd.to_datetime(online["visit_id"].map(cancelled_at)),
    })
    days = {key: (day["slot"].to_numpy(), day["cancelled"].to_numpy())
            for key, day in booked.groupby(["doctor_id", "date"])}

    now = times(snaps["prediction_timestamp"])
    late = gap(times(snaps["queue_entry_time"]), times(snaps["scheduled_appointment_time"])) > grace
    applies = (snaps["appointment_type"] == "Walk-in") | late

    expected = np.zeros(len(snaps), dtype=int)
    rows = zip(snaps["doctor_id"], snaps["prediction_timestamp"].str[:10], now.to_numpy(), applies)
    for index, (doctor, date, at, counts) in enumerate(rows):
        if counts and (doctor, date) in days:
            slot, cancelled = days[(doctor, date)]
            # A missing cancellation time compares as False, so it stays booked.
            expected[index] = ((slot > at) & (slot <= at + window) & ~(cancelled <= at)).sum()
    report.none(snaps["booked_ahead_upcoming"] != expected,
                "booked_ahead_upcoming differs from the bookings")
