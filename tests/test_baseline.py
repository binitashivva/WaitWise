import pandas as pd
import pytest

from src.data.splitting import split_dates
from src.evaluation.metrics import regression_metrics
from src.models.baseline import QueueBaseline

FRACTIONS = {"train": 0.70, "validation": 0.15, "test": 0.15}


def test_split_is_chronological_and_proportional():
    days = pd.Series(pd.date_range("2026-01-01", periods=100).strftime("%Y-%m-%d"))
    mapping = split_dates(pd.concat([days, days]), FRACTIONS)   # repeats are fine
    labels = [mapping[d] for d in days]
    assert labels == ["train"] * 70 + ["validation"] * 15 + ["test"] * 15


def test_split_rejects_bad_fractions():
    with pytest.raises(ValueError):
        split_dates(pd.Series(["2026-01-01"]), {"train": 0.5, "validation": 0.2, "test": 0.2})


def test_metrics():
    actual = pd.Series([10.0, 20.0, 30.0])
    result = regression_metrics(actual, pd.Series([12.0, 20.0, 27.0]))
    assert result["mae"] == pytest.approx(5 / 3)
    assert result["rmse"] == pytest.approx((13 / 3) ** 0.5)
    assert result["bias"] == pytest.approx(-1 / 3)


def fitted() -> QueueBaseline:
    rows = [("Cardiology", "New", 20.0), ("Cardiology", "New", 10.0),     # mean 15
            ("Cardiology", "Follow-up", 10.0), ("Cardiology", "Report review", 6.0),
            ("Cardiology", None, 40.0)]                                  # blank type
    records = pd.DataFrame(rows, columns=["specialization", "patient_type",
                                          "actual_consultation_time"])
    return QueueBaseline().fit(records)


def snapshot(**overrides) -> pd.DataFrame:
    row = {"specialization": "Cardiology", "patients_ahead": 0,
           "new_patient_count_ahead": 0, "followup_count_ahead": 0,
           "report_review_count_ahead": 0, "current_patient_visit_id": None,
           "current_patient_elapsed_time": None,
           "prediction_timestamp": "2026-01-05 10:00:00",
           "scheduled_appointment_time": None}
    return pd.DataFrame([{**row, **overrides}])


VISITS = pd.DataFrame({"visit_id": ["V1"], "patient_type": ["New"]})


def predict(**overrides) -> float:
    return float(fitted().predict(snapshot(**overrides), VISITS).iloc[0])


def test_baseline_means_ignore_blank_types_for_type_means():
    assert fitted().means.loc["Cardiology", "New"] == 15.0
    assert fitted().means.loc["Cardiology", "overall"] == pytest.approx(86 / 5)


def test_empty_queue_predicts_zero():
    assert predict() == 0.0


def test_waiting_patients_sum_type_means():
    # 2 New (15) + 1 Follow-up (10) + 1 unknown type (overall 17.2)
    result = predict(patients_ahead=4, new_patient_count_ahead=2, followup_count_ahead=1)
    assert result == pytest.approx(2 * 15 + 10 + 17.2)


def test_ongoing_consultation_counts_remaining_time():
    # The ongoing visit is in patients_ahead but not in the type counts.
    result = predict(patients_ahead=2, followup_count_ahead=1,
                     current_patient_visit_id="V1", current_patient_elapsed_time=4.0)
    assert result == pytest.approx(10 + (15 - 4))


def test_overrunning_consultation_adds_nothing():
    result = predict(patients_ahead=1, current_patient_visit_id="V1",
                     current_patient_elapsed_time=30.0)
    assert result == 0.0


def test_early_online_patient_is_measured_from_the_slot():
    # One New patient ahead (15 min); slot is 10 minutes away.
    result = predict(patients_ahead=1, new_patient_count_ahead=1,
                     scheduled_appointment_time="2026-01-05 10:10:00")
    assert result == pytest.approx(5.0)


def test_means_depend_only_on_the_records_passed_to_fit():
    base = fitted()
    other = pd.DataFrame([("Cardiology", "New", 99.0)],
                         columns=["specialization", "patient_type", "actual_consultation_time"])
    changed = QueueBaseline().fit(other)
    assert base.means.loc["Cardiology", "New"] != changed.means.loc["Cardiology", "New"]
