"""Replays simulated doctor-days through the queue manager and the prediction service.

Every doctor here is in the training data, so every estimate must come from the models.
"""

from __future__ import annotations

import time
from datetime import date, timedelta

import numpy as np

from src.data.generator import DoctorDay, load_config
from src.queue.event_processor import EventProcessor
from src.services.model_registry import ModelRegistry
from src.services.prediction_service import PredictionService
from tests.queue_replay_support import _apply, build_actions, build_manager
from tests.service_support import ROOT, needs_models

pytestmark = needs_models

N_DAYS = 3


def test_every_waiting_patient_gets_a_model_range():
    cfg = load_config(ROOT / "configs" / "data_config.yaml")
    app_cfg = load_config(ROOT / "configs" / "app_config.yaml")
    service = PredictionService(ModelRegistry())
    rng = np.random.default_rng(7)

    doctors = [(f"D-{spec['code']}-{index:02d}", name,
                float(rng.uniform(*cfg["consultation"]["doctor_factor_range"])))
               for name, spec in cfg["specialties"].items()
               for index in range(1, spec["doctors"] + 1)]
    period = cfg["period"]
    days, day = [], date.fromisoformat(period["start_date"])
    while len(days) < N_DAYS:
        if day.weekday() in period["working_weekdays"]:
            days.append(day)
        day += timedelta(days=1)

    durations, sizes, bad, estimates, not_arrived = [], [], [], 0, 0
    for day in days:
        volume = period["weekday_volume_factor"][period["working_weekdays"].index(day.weekday())]
        for doctor_id, specialization, factor in doctors:
            sim = DoctorDay(cfg, rng, day, doctor_id, specialization, factor)
            sim.create_visits(volume)
            for number, visit in enumerate(sim.visits, start=1):
                visit.number = number
            sim.run()

            manager = build_manager(sim, day, app_cfg)
            processor = EventProcessor(manager)
            actions = build_actions(sim, day,
                                    app_cfg["online"]["no_show_flag_after_minutes"] * 60)
            index = 0
            while index < len(actions):
                now = actions[index][0]
                processor.begin_tick(now)
                while index < len(actions) and actions[index][0] == now:
                    kind, *args = actions[index][2]
                    _apply(processor, kind, args)
                    index += 1
                manager.dispatch_next(now)

                start = time.perf_counter()
                rows = service.predict_for_doctor(manager, now)
                elapsed = time.perf_counter() - start

                waiting = [row for row in rows if row["status"] == "waiting"]
                not_arrived += len(rows) - len(waiting)
                assert sorted(r["visit_id"] for r in waiting) == sorted(
                    manager.waiting_visits(now))
                if waiting:
                    durations.append(elapsed)
                    sizes.append(len(waiting))
                for row in waiting:
                    estimates += 1
                    if not (row["method"] == "model"
                            and 0 <= row["display_lower"] <= row["point_minutes"]
                            <= row["display_upper"]
                            and row["display_upper"] - row["display_lower"] >= 10):
                        bad.append((doctor_id, now, row["visit_id"], row["method"],
                                    row["reason"]))

    print(f"\nReplayed {len(days) * len(doctors)} doctor-days: {len(durations):,} queue updates, "
          f"{estimates:,} estimates, {not_arrived:,} not-arrived rows, largest queue "
          f"{max(sizes)}. Update time: median {np.median(durations):.3f} s, 95th percentile "
          f"{np.percentile(durations, 95):.3f} s, slowest {max(durations):.3f} s.")
    assert estimates > 0
    assert bad == [], bad[:5]
    assert max(durations) < 1.0
