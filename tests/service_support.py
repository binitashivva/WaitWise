"""Shared helpers for the prediction-service tests (not collected as tests itself)."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from src.queue.queue_manager import QueueManager
from src.queue.scheduler import Schedule

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts" / "final"
DATA = ROOT / "data" / "synthetic"
DAY = datetime(2026, 1, 5)

needs_models = pytest.mark.skipif(
    not (ARTIFACTS / "models" / "stage2" / "random_forest.joblib").is_file()
    or not (ARTIFACTS / "models" / "stage1" / "linear_regression.joblib").is_file()
    or not (DATA / "waiting_time_training.csv").is_file(),
    reason="saved final models or synthetic data are missing")


def t(hour, minute=0):
    return DAY + timedelta(hours=hour, minutes=minute)


def make_queue(doctor_id="D-CAR-01", specialization="Cardiology") -> QueueManager:
    schedule = Schedule(shift_start=t(9), shift_end=t(17), breaks=[(t(13), t(14))])
    return QueueManager(doctor_id, specialization, DAY.date(), schedule,
                        late_threshold_minutes=15, no_show_flag_after_minutes=30,
                        recent_window_minutes=60, upcoming_window_minutes=120)


def busy_queue(walk_ins=6, **kwargs) -> QueueManager:
    """One consultation running, walk-ins waiting and one online booking later in the day."""
    queue = make_queue(**kwargs)
    queue.book_online("O1", "New", slot=t(11), sequence=100, now=t(8))
    for number in range(1, walk_ins + 1):
        queue.register_walk_in(f"W{number}", "Follow-up", sequence=number, now=t(9, 0))
    queue.start_consultation("W1", now=t(9, 1))
    return queue
