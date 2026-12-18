# CLAUDE.md

## Project

OPD patient waiting-time prediction: a two-stage ML system (consultation duration, then waiting time) with doctor-wise queues, a dashboard and WhatsApp notifications. Initial scope is one hospital with Cardiology, Gynecology and Oncology, using synthetic data. It is an operational planning aid, not clinical decision support.

**[PROJECT_SPEC.md](PROJECT_SPEC.md) is the source of truth** for methodology, architecture, data schema and research papers. Read the relevant section before implementing. Never silently assume anything marked **TBD**; ask.

**Current state:** planning only. No code, `requirements.txt` or configs exist yet, so the paths and commands below are proposed, not runnable.

## Commands

| Task | Command |
|---|---|
| Setup (PowerShell) | `python -m venv .venv; .\.venv\Scripts\Activate.ps1; pip install -r requirements.txt` (once `requirements.txt` exists) |
| Python / package versions | TBD |
| Generate synthetic data | `python scripts/generate_synthetic_data.py` |
| Validate data | `python scripts/validate_data.py` |
| Train | `python scripts/train_stage1.py`, then `python scripts/train_stage2.py` |
| Evaluate | `python scripts/evaluate_models.py` |
| Simulate | `python scripts/run_simulation.py` |
| Test | `pytest` |
| Run app (backend/frontend) | TBD (framework not chosen) |
| Build | TBD |
| Lint / format | TBD |

Script CLI arguments are TBD. Update this table as commands become real.

## Layout (proposed, spec §7.1)

```
configs/          data_config.yaml, model_config.yaml, app_config.yaml
data/             raw/, synthetic/, processed/
scripts/          CLI entry points (see Commands)
src/data/         generator, validation, preprocessing
src/features/     stage1_features, stage2_features
src/models/       stage1/, stage2/
src/evaluation/   metrics, reports
src/queue/        queue_manager, event_processor, scheduler
src/notifications/  message_builder, notification_service
src/services/     prediction_service, model_registry
src/backend/      app, routes/, schemas/
src/frontend/     TBD
artifacts/        models/, evaluation/
tests/            test_data, test_stage1, test_stage2, test_queue, test_notifications
docs/             architecture.md, data_dictionary.md
```

## Synthetic data

- Generate with `python scripts/generate_synthetic_data.py` (script not built yet). Output goes to `data/synthetic/`.
- Five linked CSVs: `patient_visits`, `consultation_records`, `doctor_schedules`, `queue_events`, `waiting_time_training`. Full schema and generation rules: spec §6.
- Keep the seed and generation config reproducible. No direct patient identifiers.
- **Do not commit generated CSV/Parquet files.**

## Coding conventions

- Python. Formatter, linter, type-checking and naming rules: TBD.
- Put reusable logic in `src/`; keep `scripts/` as thin entry points.
- Keep Stage 1 and Stage 2 separate, and keep the queue and event modules separate.

## Constraints

- One global model per stage across all doctors, with doctor/specialty features; separate queue per doctor.
- **No leakage:** use only information available at the prediction timestamp. Stage 2 trains on out-of-sample or time-ordered Stage 1 predictions, never actual future durations.
- Chronological splits; all snapshots of a visit stay in one partition. IDs are never model features.
- MAE is the primary metric, RMSE secondary; compare against a transparent queue-based baseline.
- Notify only when the estimated consultation start shifts by **more than** 10 minutes (exactly 10 does not notify). Dashboard refresh is independent.
- Show ranges/windows, never a guaranteed time. Label rule-based fallbacks as such.
- Queue and priority decisions follow hospital policy and authorized staff. Log queue events and prediction history.

## Non-goals

- Diagnosis, treatment advice, emergency-severity assessment or autonomous medical prioritization.
- Patient-entered queue updates.
- Automatic no-show removal without staff confirmation.
- Multi-hospital deployment in the initial version.

## Open questions (TBD)

Full register: spec §7.8.

- **Definitions:** online Stage 2 target/reference timestamp; whether the ongoing consultation counts as "patients ahead"; priority, grace-period, no-show and late re-entry rules.
- **Data:** visit and doctor counts, specialty proportions, service-time distributions, event frequencies, missing-value and outlier policy.
- **Modeling:** interval method, split proportions (70/15/15 proposed only), acceptance thresholds, confidence and fallback formulas, cold-start sample threshold, retraining and drift rules.
- **Stack:** backend/frontend, database, hosting, auth and API schemas, notification provider and retries, refresh interval.
- **Other:** project name; verify `[Verify ...]` citation markers and never invent bibliographic details.

## MVP build order

The spec does not mark an MVP cut-off; this is its full build order (§7.5).

1. Finalize workflow, queue rules, timestamp references and target definitions.
2. Finalize schema and config files.
3. Generate and validate linked synthetic data.
4. Implement the queue-based baseline.
5. Train and evaluate Stage 1.
6. Produce out-of-sample/time-ordered Stage 1 predictions.
7. Build, train and evaluate Stage 2, including prediction ranges.
8. Queue manager, schedule logic, event processor.
9. Prediction service with event-triggered and periodic recalculation.
10. Staff roles, dashboard/API, patient display.
11. Notification threshold and WhatsApp integration (after provider selection).
12. Tests, evaluation reports, audit trail, deployment docs.
