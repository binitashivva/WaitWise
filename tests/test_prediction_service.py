"""Prediction service: exact reproduction of the saved results, rules, fallback and timing."""

from __future__ import annotations

import copy
import logging
import time

import numpy as np
import pandas as pd
import pytest

from src.features.stage2_features import attach_stage1_predictions
from src.queue.queue_manager import EMERGENCY
from src.services.model_registry import ModelRegistry
from src.services.prediction_service import PredictionService
from tests.service_support import ARTIFACTS, DATA, busy_queue, make_queue, needs_models, t

pytestmark = needs_models

SCORES = ["point_minutes", "interval_lower", "interval_upper", "display_lower", "display_upper"]


@pytest.fixture(scope="module")
def service():
    return PredictionService(ModelRegistry())


def by_id(rows):
    return {row["visit_id"]: row for row in rows}


def assert_model(rows):
    assert rows
    for row in rows:
        assert row["method"] == "model", row["reason"]
        assert row["reason"] is None
        assert np.isfinite([row[name] for name in SCORES]).all()
        assert 0 <= row["display_lower"] <= row["point_minutes"] <= row["display_upper"]
        assert row["display_upper"] - row["display_lower"] >= 10


# ----- check 1: exact reproduction ------------------------------------------------------------

def test_reproduces_every_saved_validation_and_test_prediction(service):
    saved = pd.read_csv(ARTIFACTS / "predictions" / "stage2_predictions.csv")
    snapshots = pd.read_csv(DATA / "waiting_time_training.csv", low_memory=False)
    predictions = service.stage1_predictions(pd.read_csv(DATA / "patient_visits.csv"))
    filled = attach_stage1_predictions(snapshots, predictions)
    rows = filled.set_index("prediction_id").loc[saved["prediction_id"]].reset_index()

    scores = service.score_snapshots(rows)

    for name in SCORES:
        np.testing.assert_allclose(scores[name], saved[name], rtol=0, atol=1e-6, err_msg=name)
    assert set(saved["split"]) == {"validation", "test"}
    print(f"\nCompared {len(saved):,} rows: {saved['split'].value_counts().to_dict()}")


# ----- rules 1, 2 and 4 -----------------------------------------------------------------------

def test_online_patient_not_arrived_gets_booked_time_and_no_estimate(service):
    row = by_id(service.predict_for_doctor(busy_queue(), t(9, 5)))["O1"]
    assert row["status"] == "not_arrived" and row["booked_time"] == t(11)
    assert row["method"] is None
    assert all(row[name] is None for name in [*SCORES, "estimated_start_from"])


def test_wait_counts_from_now_or_the_later_slot(service):
    queue = busy_queue()
    queue.book_online("LATE", "New", slot=t(9, 0), sequence=101, now=t(9, 1))
    queue.mark_arrived("LATE", now=t(9, 2))
    queue.mark_arrived("O1", now=t(9, 3))                       # slot 11:00, early
    rows = by_id(service.predict_for_doctor(queue, t(9, 5)))
    for visit_id, reference in {"W2": t(9, 5), "LATE": t(9, 5), "O1": t(11)}.items():
        row = rows[visit_id]
        assert row["reference_time"] == reference
        assert row["estimated_start_from"] == reference + pd.Timedelta(minutes=row["display_lower"])
        assert row["estimated_start_to"] == reference + pd.Timedelta(minutes=row["display_upper"])


def test_model_rows_name_the_models_versions_and_time(service):
    rows = service.predict_for_doctor(busy_queue(), t(9, 5))
    waiting = [row for row in rows if row["status"] == "waiting"]
    assert_model(waiting)
    row = waiting[0]
    assert row["prediction_time"] == t(9, 5)
    assert row["models"]["stage1"]["name"] == "linear_regression"
    assert row["models"]["stage2"]["name"] == "random_forest"
    for version in row["models"].values():
        assert version["created"] and len(version["sha256"]) == 8


def test_confirmed_no_show_is_left_out(service):
    queue = busy_queue()
    queue.advance_to(t(11, 31))
    queue.confirm_no_show("O1", now=t(11, 31))
    assert "O1" not in by_id(service.predict_for_doctor(queue, t(11, 32)))


# ----- sparse queues (all "model") ------------------------------------------------------------

def test_empty_queue_returns_an_empty_list(service):
    assert service.predict_for_doctor(make_queue(), t(9)) == []


def test_single_patient_nobody_ahead_and_no_consultation(service):
    queue = make_queue()
    queue.register_walk_in("A", "New", sequence=1, now=t(9))
    assert_model(service.predict_for_doctor(queue, t(9, 1)))


def test_no_recent_consultations_and_no_upcoming_break(service):
    queue = make_queue()
    for number in (1, 2, 3):
        queue.register_walk_in(f"W{number}", "New", sequence=number, now=t(14, 30))
    assert_model(service.predict_for_doctor(queue, t(14, 31)))


def test_nobody_ahead_for_the_whole_batch(service):
    queue = make_queue()                       # a walk-in and an early online patient
    queue.book_online("O", "New", slot=t(11), sequence=1, now=t(8))
    queue.register_walk_in("W", "New", sequence=2, now=t(9))
    queue.mark_arrived("O", now=t(9))
    for visit_id in ("O", "W"):
        assert queue.snapshot(visit_id, t(9, 1))["patients_ahead"] == 0
    rows = service.predict_for_doctor(queue, t(9, 1))
    assert len(rows) == 2
    assert_model(rows)


@pytest.mark.parametrize("walk_ins", [1, 4])
def test_missing_patient_type(service, walk_ins):
    queue = make_queue()
    for number in range(1, walk_ins + 1):
        queue.register_walk_in(f"W{number}", None, sequence=number, now=t(9))
    assert_model(service.predict_for_doctor(queue, t(9, 1)))


# ----- fallback -------------------------------------------------------------------------------

def assert_rule_based(service, rows):
    waiting = [row for row in rows if row["status"] == "waiting"]
    assert waiting
    for row in waiting:
        assert row["method"] == "rule_based"
        assert row["models"] is None and row["interval_lower"] is None
        low, high, point = row["display_lower"], row["display_upper"], row["point_minutes"]
        assert 0 <= low <= point <= high and high - low >= 20
        assert low % service.registry.display_step == high % service.registry.display_step == 0
        if point >= 15:                                             # centred, away from zero
            assert point - low >= 10 and high - point >= 10
    return waiting


def test_unknown_doctor_uses_the_queue_baseline(service):
    rows = service.predict_for_doctor(busy_queue(doctor_id="D-NEW-99"), t(9, 5))
    for row in assert_rule_based(service, rows):
        assert row["reason"] == "doctor not in the training data"


def test_failed_prediction_falls_back_for_the_whole_queue_and_logs_the_error(
        service, monkeypatch, caplog):
    def broken(features):
        raise RuntimeError("forest exploded")

    monkeypatch.setattr(service.registry.stage2_model, "predict", broken)
    with caplog.at_level(logging.ERROR):
        rows = service.predict_for_doctor(busy_queue(), t(9, 5))
    for row in assert_rule_based(service, rows):
        assert row["reason"] == "model prediction failed: RuntimeError: forest exploded"
    assert caplog.records[-1].exc_info[0] is RuntimeError             # the full traceback


def test_non_finite_model_output_falls_back(service, monkeypatch):
    monkeypatch.setattr(service.registry.stage2_model, "predict",
                        lambda features: np.full(len(features), np.nan))
    rows = service.predict_for_doctor(busy_queue(), t(9, 5))
    assert "non-finite" in assert_rule_based(service, rows)[0]["reason"]


def test_specialty_without_a_training_average_is_unavailable(service):
    queue = busy_queue(doctor_id="D-DER-01", specialization="Dermatology")
    rows = [r for r in service.predict_for_doctor(queue, t(9, 5)) if r["status"] == "waiting"]
    assert rows
    for row in rows:
        assert row["method"] == "unavailable"
        assert "no training average for Dermatology" in row["reason"]
        assert all(row[name] is None for name in SCORES)


# ----- predicting is read-only -----------------------------------------------------------------

def state(queue, now):
    return ({k: dict(v.__dict__) for k, v in queue.visits.items()}, list(queue.visits),
            [dict(e) for e in queue.events], dict(queue._flag_deadlines), queue._last_now,
            queue.current and queue.current.visit_id, queue.emergencies_pending)


@pytest.mark.parametrize("now", [t(9, 5), t(11, 45)])    # before and after a flag is due
def test_predicting_does_not_change_the_queue(service, now):
    queue = busy_queue()
    before = state(queue, now)
    service.predict_for_doctor(queue, now)
    assert state(queue, now) == before


# ----- idle gap: the doctor is free and the next call has not been made yet ---------------------

def gap_queue(doctor_id="D-CAR-01", start=t(9, 1), before_finish=None, end=t(9, 13)):
    """W1 is seen from `start` to `end`; W2-W5 wait; O1 (slot 11:00) has not arrived."""
    queue = make_queue(doctor_id=doctor_id)
    queue.book_online("O1", "New", slot=t(11), sequence=100, now=t(8))
    for number in range(1, 6):
        queue.register_walk_in(f"W{number}", "Follow-up", sequence=number, now=t(9))
    queue.start_consultation("W1", now=start)
    if before_finish:
        before_finish(queue)
    queue.finish_consultation(now=end)
    return queue


def normal_call(doctor_id):
    return gap_queue(doctor_id), t(9, 13), "W2"


def pending_emergency(doctor_id):
    queue = gap_queue(doctor_id, before_finish=lambda q: q.report_emergency(t(9, 5)))
    return queue, t(9, 13), EMERGENCY


def after_a_break(doctor_id):
    return gap_queue(doctor_id, start=t(12, 50), end=t(13, 5)), t(14), "W2"


def doctor_back_from_away(doctor_id):
    queue = gap_queue(doctor_id, before_finish=lambda q: q.report_unavailable(t(9, 5)))
    queue.report_available(t(9, 20))
    return queue, t(9, 20), "W2"


def early_online_patient(doctor_id):
    queue = gap_queue(doctor_id)
    queue.mark_arrived("O1", now=t(9, 13))
    return queue, t(9, 13), "W2"


def assert_same_estimate(row, other):
    assert row["method"] == other["method"]
    assert row["reference_time"] == other["reference_time"]
    for name in ["point_minutes", "display_lower", "display_upper"]:
        assert row[name] == pytest.approx(other[name], abs=1e-6), (row["visit_id"], name)
    if row["method"] == "model":
        for name in ["interval_lower", "interval_upper"]:
            assert row[name] == pytest.approx(other[name], abs=1e-6), (row["visit_id"], name)


@pytest.mark.parametrize("doctor_id", ["D-CAR-01", "D-NEW-99"])     # model and rule-based
@pytest.mark.parametrize("scenario", [normal_call, pending_emergency, after_a_break,
                                      doctor_back_from_away, early_online_patient])
def test_idle_gap_estimates_equal_those_after_the_real_call(service, scenario, doctor_id):
    queue, now, expected_call = scenario(doctor_id)
    before = state(queue, now)
    gap = service.predict_for_doctor(queue, now)
    assert state(queue, now) == before                        # the real queue is untouched
    waiting = queue.waiting_visits(now)
    assert sorted(r["visit_id"] for r in gap if r["status"] == "waiting") == sorted(waiting)

    real = copy.deepcopy(queue)
    assert real.dispatch_next(now) == expected_call
    after = by_id(service.predict_for_doctor(real, now))
    gap = by_id(gap)
    for visit_id in after:
        if after[visit_id]["status"] == "waiting":
            assert_same_estimate(gap[visit_id], after[visit_id])


def test_next_patient_is_estimated_before_being_called(service):
    queue, now, called = normal_call("D-CAR-01")
    row = by_id(service.predict_for_doctor(queue, now))[called]
    snapshot = queue.snapshot(called, now)
    assert snapshot["current_patient_visit_id"] is None and snapshot["patients_ahead"] == 0
    assert row["status"] == "waiting" and row["method"] == "model"


@pytest.mark.parametrize("during", ["break", "away", "early online only"])
def test_nobody_is_treated_as_called_when_the_doctor_cannot_call(service, monkeypatch, during):
    if during == "break":
        queue, now = gap_queue(start=t(12, 50), end=t(13, 5)), t(13, 10)
    elif during == "away":
        queue, now = gap_queue(before_finish=lambda q: q.report_unavailable(t(9, 5))), t(9, 15)
    else:
        queue, now = make_queue(), t(9, 30)
        queue.book_online("O1", "New", slot=t(11), sequence=1, now=t(8))
        queue.mark_arrived("O1", now=t(9))
    seen = []
    original = service.score_snapshots
    monkeypatch.setattr(service, "score_snapshots",
                        lambda frame: seen.append(frame) or original(frame))
    service.predict_for_doctor(queue, now)
    assert len(seen[0]) == len(queue.waiting_visits(now))
    assert seen[0]["current_patient_visit_id"].isna().all()


# ----- before the shift -----------------------------------------------------------------------

def early_morning_queue(doctor_id):
    queue = make_queue(doctor_id=doctor_id)                      # shift starts at 9:00
    queue.book_online("DUE", "New", slot=t(9), sequence=1, now=t(7))
    queue.book_online("LATER", "New", slot=t(11), sequence=2, now=t(7))
    queue.register_walk_in("W1", "New", sequence=3, now=t(8))
    queue.register_walk_in("W2", "Follow-up", sequence=4, now=t(8, 30))
    queue.mark_arrived("DUE", now=t(8, 40))
    queue.mark_arrived("LATER", now=t(8, 40))
    return queue


@pytest.mark.parametrize("doctor_id,method", [("D-CAR-01", "model"), ("D-NEW-99", "rule_based")])
def test_before_the_shift_the_queue_is_estimated_as_of_shift_start(service, doctor_id, method):
    queue = early_morning_queue(doctor_id)
    before = state(queue, t(8, 45))
    early = by_id(service.predict_for_doctor(queue, t(8, 45)))
    assert state(queue, t(8, 45)) == before
    at_start = by_id(service.predict_for_doctor(queue, t(9)))
    assert set(early) == {"DUE", "LATER", "W1", "W2"}
    for visit_id, row in early.items():
        assert row["method"] == method
        assert row["prediction_time"] == t(8, 45)
        assert row["reference_time"] == (t(11) if visit_id == "LATER" else t(9))
        assert row["estimated_start_from"] >= t(9)
        assert_same_estimate(row, at_start[visit_id])


# ----- timing (model loading excluded) ---------------------------------------------------------

def test_a_full_queue_updates_within_a_second(service):
    queue = busy_queue(walk_ins=60)
    durations = []
    for _ in range(20):
        start = time.perf_counter()
        rows = service.predict_for_doctor(queue, t(9, 5))
        durations.append(time.perf_counter() - start)
    assert_model([row for row in rows if row["status"] == "waiting"])
    print(f"\n59 waiting: median {np.median(durations):.3f} s, slowest {max(durations):.3f} s")
    assert max(durations) < 1.0


def test_a_full_queue_in_the_idle_gap_updates_within_a_second(service):
    queue = busy_queue(walk_ins=60)
    queue.finish_consultation(now=t(9, 10))
    durations = []
    for _ in range(20):
        start = time.perf_counter()
        rows = service.predict_for_doctor(queue, t(9, 10))
        durations.append(time.perf_counter() - start)
    assert_model([row for row in rows if row["status"] == "waiting"])
    print(f"\n59 waiting, idle gap: median {np.median(durations):.3f} s, "
          f"slowest {max(durations):.3f} s")
    assert max(durations) < 1.0
