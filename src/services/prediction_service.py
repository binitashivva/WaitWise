"""Turn a doctor's live queue into waiting-time estimates (build step 9; spec 4.2, 4.5).

Each result row has a `status` ("waiting" or "not_arrived") and, for waiting patients, a
`method`: "model", "rule_based" (the queue baseline, with a `reason`) or "unavailable".
Only queue state known at `now` is used; no actual durations or later events.
"""

from __future__ import annotations

import copy
import logging
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from src.features.stage1_features import FEATURES, build_stage1_features
from src.features.stage2_features import (DERIVED, MODEL_FEATURES, MODEL_INPUT_COLUMNS,
                                          PREDICTION, attach_stage1_predictions,
                                          build_model_features)
from src.models.stage2.intervals import apply_calibration, display_window, order_bounds
from src.models.stage2.training import clipped
from src.queue.queue_manager import EMERGENCY, QueueManager
from src.services.model_registry import ModelRegistry

log = logging.getLogger(__name__)

_TIMES = ["prediction_timestamp", "queue_entry_time", "scheduled_appointment_time"]
_TEXT = ["specialization", "doctor_id", "patient_type", "appointment_type",
         "doctor_availability", "visit_id", "visit_ids_ahead", "current_patient_visit_id"]
_NUMBERS = [c for c in [*MODEL_INPUT_COLUMNS, *DERIVED] if c not in _TIMES + _TEXT]
_SCORES = ["point_minutes", "interval_lower", "interval_upper", "display_lower", "display_upper"]
_REASON_LENGTH = 200


class PredictionService:
    def __init__(self, registry: ModelRegistry):
        self.registry = registry

    # ----- model steps ---------------------------------------------------------------------

    def stage1_predictions(self, visits: pd.DataFrame) -> pd.DataFrame:
        """Predicted consultation time per visit, from a patient_visits-shaped table."""
        features = build_stage1_features(visits)
        return pd.DataFrame({
            "visit_id": features["visit_id"],
            PREDICTION: self.registry.stage1_model.predict(features[FEATURES])})

    def score_snapshots(self, snapshots: pd.DataFrame) -> pd.DataFrame:
        """Point, interval and displayed range for snapshots whose Stage 1 columns are filled."""
        registry = self.registry
        features = build_model_features(snapshots)[MODEL_FEATURES]
        point = clipped(registry.stage2_model.predict(features))
        lower, upper = order_bounds(registry.intervals["lower"].predict(features),
                                    registry.intervals["upper"].predict(features))
        lower, upper = apply_calibration(lower, upper, snapshots["appointment_type"].to_numpy(),
                                         registry.offsets)
        shown = display_window(point, lower, upper, step=registry.display_step,
                               min_width=registry.display_min_width)
        scores = pd.DataFrame(dict(zip(_SCORES, (point, lower, upper, *shown))),
                              index=snapshots.index)
        if not np.isfinite(scores.to_numpy(float)).all():
            raise ValueError("the models returned a non-finite value")
        return scores

    # ----- live queue ----------------------------------------------------------------------

    def predict_for_doctor(self, manager: QueueManager, now: datetime) -> list[dict]:
        """One row per waiting patient and per online patient not yet arrived.

        Works on a copy, so predicting never changes the queue or moves its clock. Before the
        shift, the queue is estimated as of the shift start."""
        queue = copy.deepcopy(manager)
        queue.advance_to(now)
        as_of = max(now, queue.schedule.shift_start)
        queue.advance_to(as_of)
        waiting = queue.waiting_visits(as_of)
        rows = self._estimate(queue, waiting, now, as_of) if waiting else []
        for visit in queue.visits.values():
            expected = (visit.online and visit.start is None and not visit.cancelled
                        and not visit.no_show_confirmed
                        and (visit.arrival is None or visit.arrival > as_of))
            if expected:
                rows.append({**self._row(queue, visit.visit_id, now, "not_arrived"),
                             "booked_time": visit.slot})
        return rows

    @staticmethod
    def _states(queue: QueueManager, waiting: list[str],
                as_of: datetime) -> list[tuple[QueueManager, str]]:
        """The queue state each waiting patient is estimated from.

        The models saw almost no idle doctor with patients waiting. So if a call is due, the
        patient being called is estimated from the current state and everyone else from the
        state after the call."""
        after = copy.deepcopy(queue)
        called = after.dispatch_next(as_of)
        if called is None:
            return [(queue, visit_id) for visit_id in waiting]
        first = [] if called == EMERGENCY else [(queue, called)]
        return first + [(after, visit_id) for visit_id in after.waiting_visits(as_of)]

    def _estimate(self, queue: QueueManager, waiting: list[str], now: datetime,
                  as_of: datetime) -> list[dict]:
        states = self._states(queue, waiting, as_of)
        waiting = [visit_id for _, visit_id in states]
        snapshots = self._snapshot_frame(states, as_of)
        if queue.doctor_id not in self.registry.known_doctor_ids:
            log.warning("doctor %s is not in the training data; using the queue baseline",
                        queue.doctor_id)
            return self._rule_based(queue, snapshots, now, as_of,
                                    "doctor not in the training data")
        try:
            predictions = self.stage1_predictions(self._visit_frame(queue))
            scores = self.score_snapshots(attach_stage1_predictions(snapshots, predictions))
        except Exception as exc:
            log.exception("model prediction failed for doctor %s at %s; using the queue baseline",
                          queue.doctor_id, now)
            reason = f"model prediction failed: {type(exc).__name__}: {exc}"
            return self._rule_based(queue, snapshots, now, as_of, reason[:_REASON_LENGTH])

        rows = []
        for visit_id, values in zip(waiting, scores.to_dict("records")):
            row = self._row(queue, visit_id, now, "waiting")
            self._set_estimate(row, "model", values, as_of)
            row["models"] = copy.deepcopy(self.registry.model_versions)
            row["libraries"] = dict(self.registry.libraries)
            rows.append(row)
        return rows

    def _rule_based(self, queue: QueueManager, snapshots: pd.DataFrame, now: datetime,
                    as_of: datetime, reason: str) -> list[dict]:
        visits = pd.DataFrame({
            "visit_id": pd.Series(list(queue.visits), dtype="str"),
            "patient_type": pd.Series([v.patient_type for v in queue.visits.values()], dtype="str")})
        points = self.registry.baseline.predict(snapshots, visits).to_numpy(float)
        half = self.registry.fallback_min_width / 2
        lower, upper = display_window(points, points - half, points + half,
                                      step=self.registry.display_step,
                                      min_width=self.registry.fallback_min_width)
        rows = []
        for visit_id, point, low, high in zip(snapshots["visit_id"], points, lower, upper):
            row = self._row(queue, visit_id, now, "waiting")
            if np.isfinite(point):
                self._set_estimate(row, "rule_based", {"point_minutes": point,
                                                       "display_lower": low, "display_upper": high},
                                   as_of)
                row["reason"] = reason
            else:
                row["method"] = "unavailable"
                row["reason"] = f"{reason}; no training average for {queue.specialization}"
            rows.append(row)
        return rows

    # ----- helpers -------------------------------------------------------------------------

    @staticmethod
    def _snapshot_frame(states: list[tuple[QueueManager, str]], as_of: datetime) -> pd.DataFrame:
        snapshots = [queue.snapshot(visit_id, as_of) for queue, visit_id in states]
        for snapshot in snapshots:
            snapshot["visit_ids_ahead"] = ";".join(snapshot["visit_ids_ahead"]) or None
        frame = pd.DataFrame(snapshots)
        # A column that is None in every row would otherwise get the wrong dtype.
        for column in _NUMBERS:
            frame[column] = pd.to_numeric(frame[column]).astype(float)
        for column in _TIMES:
            frame[column] = pd.to_datetime(frame[column])
        for column in _TEXT:
            frame[column] = frame[column].astype("str")
        return frame

    @staticmethod
    def _visit_frame(queue: QueueManager) -> pd.DataFrame:
        """Everyone who can be ahead or in consultation, in patient_visits shape."""
        visits = [v for v in queue.visits.values() if v.end is None and not v.cancelled]
        frame = pd.DataFrame({
            "visit_id": [v.visit_id for v in visits],
            "specialization": queue.specialization,
            "doctor_id": queue.doctor_id,
            "patient_type": pd.Series([v.patient_type for v in visits], dtype="str"),
            "appointment_type": ["Online" if v.online else "Walk-in" for v in visits],
            "appointment_date": queue.day.isoformat()})
        frame["appointment_time"] = pd.to_datetime(pd.Series([v.slot for v in visits],
                                                             dtype="object"))
        frame["queue_entry_time"] = pd.to_datetime(pd.Series([v.arrival for v in visits],
                                                             dtype="object"))
        return frame

    @staticmethod
    def _row(queue: QueueManager, visit_id: str, now: datetime, status: str) -> dict:
        visit = queue.visits[visit_id]
        return {"visit_id": visit_id, "doctor_id": queue.doctor_id, "status": status,
                "appointment_type": "Online" if visit.online else "Walk-in",
                "prediction_time": now, "booked_time": visit.slot, "method": None, "reason": None,
                "reference_time": None, **dict.fromkeys(_SCORES), "estimated_start_from": None,
                "estimated_start_to": None, "models": None, "libraries": None}

    @staticmethod
    def _set_estimate(row: dict, method: str, values: dict, as_of: datetime) -> None:
        """The wait counts from now (the shift start, if that is later), or from the slot if
        that is later still (online only)."""
        slot = row["booked_time"]
        reference = max(as_of, slot) if slot is not None else as_of
        row.update({name: float(value) for name, value in values.items()})
        row.update(method=method, reference_time=reference,
                   estimated_start_from=reference + timedelta(minutes=row["display_lower"]),
                   estimated_start_to=reference + timedelta(minutes=row["display_upper"]))
