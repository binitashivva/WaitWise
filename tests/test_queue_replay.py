"""Replays the synthetic-data generator's own simulated doctor-days through the queue
manager and compares the calling order and every snapshot (build step 8, point 7/8 of the
approved plan).

See tests/queue_replay_support.py for how a DoctorDay's realized outcomes are translated
into explicit QueueManager/EventProcessor calls.
"""

from __future__ import annotations

import copy
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest

from src.data.generator import DoctorDay, load_config
from tests.queue_replay_support import replay_day

ROOT = Path(__file__).resolve().parents[1]
DATA_CONFIG = ROOT / "configs" / "data_config.yaml"
APP_CONFIG = ROOT / "configs" / "app_config.yaml"
N_DAYS = 21   # working days replayed, across all doctors: enough to cover every rule (below)


@pytest.fixture(scope="module")
def app_cfg():
    return load_config(APP_CONFIG)


@pytest.fixture(scope="module")
def replay_summary(app_cfg):
    """Run every rule in one place: replay N_DAYS of simulated days, for every doctor, and
    collect mismatches plus coverage counters. One expensive fixture so the day/doctor loop
    runs once; the test functions below only make assertions about its result."""
    cfg = copy.deepcopy(load_config(DATA_CONFIG))
    rng = np.random.default_rng(7)   # independent of the generator's own seeded runs

    doctors = []
    for name, spec in cfg["specialties"].items():
        for index in range(1, spec["doctors"] + 1):
            factor = float(rng.uniform(*cfg["consultation"]["doctor_factor_range"]))
            doctors.append((f"D-{spec['code']}-{index:02d}", name, factor))

    period = cfg["period"]
    days = []
    day = date.fromisoformat(period["start_date"])
    while len(days) < N_DAYS:
        if day.weekday() in period["working_weekdays"]:
            days.append(day)
        day += timedelta(days=1)

    totals = dict(days=0, visits=0, snapshots=0, calls=0, no_shows=0, late_arrivals=0,
                 cancellations=0, emergencies=0, absences=0)
    call_mismatches, snapshot_mismatches, errors = [], [], []

    for day in days:
        volume = period["weekday_volume_factor"][period["working_weekdays"].index(day.weekday())]
        for doctor_id, specialization, factor in doctors:
            sim = DoctorDay(cfg, rng, day, doctor_id, specialization, factor)
            sim.create_visits(volume)
            for number, visit in enumerate(sim.visits, start=1):
                visit.number = number
            sim.run()

            result = replay_day(sim, day, app_cfg)
            totals["days"] += 1
            totals["visits"] += len(sim.visits)
            totals["snapshots"] += result["total_snapshots"]
            totals["calls"] += result["total_calls"]
            for key in ("no_shows", "late_arrivals", "cancellations", "emergencies", "absences"):
                totals[key] += result[key]
            if result["errors"]:
                errors.append((doctor_id, day, result["errors"]))
            if result["call_mismatches"]:
                call_mismatches.append((doctor_id, day, result["call_mismatches"]))
            if result["snapshot_mismatches"]:
                snapshot_mismatches.append((doctor_id, day, result["snapshot_mismatches"]))

    return {"totals": totals, "errors": errors, "call_mismatches": call_mismatches,
           "snapshot_mismatches": snapshot_mismatches}


def test_replay_raises_no_errors(replay_summary):
    assert replay_summary["errors"] == [], replay_summary["errors"][:5]


def test_replay_calling_order_matches_the_generator(replay_summary):
    assert replay_summary["call_mismatches"] == [], replay_summary["call_mismatches"][:5]


def test_replay_every_snapshot_matches_the_generator(replay_summary):
    assert replay_summary["snapshot_mismatches"] == [], replay_summary["snapshot_mismatches"][:5]


def test_replay_covers_every_rule_scenario(replay_summary):
    """Not just that nothing mismatched: that the replay actually exercised emergencies, late
    arrivals, no-shows, cancellations and doctor absences, as point 8 of the plan asks."""
    totals = replay_summary["totals"]
    print(f"\nReplayed {totals['days']} doctor-days, {totals['visits']} visits, "
         f"{totals['calls']} calls and {totals['snapshots']} snapshots. Covering: "
         f"{totals['emergencies']} emergencies, {totals['late_arrivals']} late online arrivals, "
         f"{totals['no_shows']} no-shows, {totals['cancellations']} cancellations, "
         f"{totals['absences']} doctor absences.")
    assert totals["days"] > 0 and totals["visits"] > 0 and totals["snapshots"] > 0
    for key in ("emergencies", "late_arrivals", "no_shows", "cancellations", "absences"):
        assert totals[key] > 0, f"the replay never exercised {key!r}; widen N_DAYS or reseed"
