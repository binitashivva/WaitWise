# CLAUDE.md

## Project

OPD patient waiting-time prediction: a two-stage ML system (consultation duration, then waiting time) with doctor-wise queues, a dashboard and WhatsApp notifications. Initial scope is one hospital with Cardiology, Gynecology and Oncology, using synthetic data. It is an operational planning aid, not clinical decision support.

**[PROJECT_SPEC.md](PROJECT_SPEC.md) is the source of truth** for methodology, architecture, data schema and research papers. Read the relevant section before implementing. Never silently assume anything marked **TBD**; ask.

**Current state:** synthetic data generation and validation (step 3) and the queue-based baseline with a chronological split (step 4) are built. Everything else below is still proposed.

## Commands

| Task | Command |
|---|---|
| Setup (PowerShell) | `uv venv --python 3.12 .venv; uv pip install --python .venv -r requirements.txt; .\.venv\Scripts\Activate.ps1` |
| Python / package versions | 3.12; pinned in `requirements.txt` |
| Generate synthetic data | `python scripts/generate_synthetic_data.py` |
| Validate data | `python scripts/validate_data.py` |
| Train | `python scripts/train_stage1.py`, then `python scripts/train_stage2.py` |
| Evaluate | `python scripts/evaluate_models.py` (baseline only so far; writes `artifacts/evaluation/`) |
| Simulate | `python scripts/run_simulation.py` |
| Test | `pytest` |
| Run app (backend/frontend) | TBD (framework not chosen) |
| Build | TBD |
| Lint / format | TBD |

Activate `.venv` first. Generate, validate, evaluate and test work now; the other scripts do not exist yet. Generate takes `--config`, `--out-dir`, `--seed`; validate takes `--config`, `--data-dir`. Update this table as commands become real.

## Layout (spec §7.1; only the data parts exist)

```
configs/          data_config.yaml, model_config.yaml; app_config.yaml (not built)
data/             raw/, synthetic/, processed/
scripts/          CLI entry points (see Commands)
src/data/         schema, generator, validation, splitting; preprocessing (not built)
src/features/     stage1_features, stage2_features
src/models/       baseline; stage1/, stage2/ (not built)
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

- Generate with `python scripts/generate_synthetic_data.py`. Output goes to `data/synthetic/`.
- Approved simulation defaults live in `configs/data_config.yaml`; columns in `src/data/schema.py`.
- `predicted_service_time_ahead` and `current_patient_remaining_time` are deliberately empty until step 6. Never fill them from actual durations.
- `booked_ahead_upcoming` (Stage 2 feature): booked slots due in the next 120 minutes that will take priority over the patient; 0 for on-time online patients.
- `visit_ids_ahead`, `current_patient_visit_id`, `current_patient_elapsed_time` are for filling those two; the IDs are not model features.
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

Decided for **synthetic data only** (2026-12-18; confirm with the hospital before production):

- Stage 2 target: walk-in = start − prediction time; online = start − later of prediction time and slot.
- "Patients ahead" includes the ongoing consultation.
- Split (confirmed 2026-12-22): 70/15/15 by whole working day, earliest days train (`configs/model_config.yaml`). PROJECT_SPEC.md still lists it as unconfirmed.
- Baseline: remaining time of the ongoing consultation plus, for each patient waiting ahead, the training-period mean consultation time for their specialty and type. It ignores emergencies, breaks and upcoming bookings on purpose.
- Priority: emergency, then online patients whose slot is due, then walk-ins; more than 15 minutes late queues as a walk-in.

Still open:

- **Modeling:** interval method, acceptance thresholds, confidence and fallback formulas, cold-start sample threshold, retraining and drift rules.
- **Stack:** backend/frontend, database, hosting, auth and API schemas, notification provider and retries, refresh interval.
- **Other:** project name; verify `[Verify ...]` citation markers and never invent bibliographic details.

## Baseline results (synthetic data, test partition, minutes)

Overall MAE 28.6 and RMSE 57.2; online MAE 8–10, walk-in MAE 43–55. It underestimates walk-in waits by 40–50 minutes on average, so Stage 2 must beat these numbers.

## MVP build order

The spec does not mark an MVP cut-off; this is its full build order (§7.5).

1. Finalize workflow, queue rules, timestamp references and target definitions.
2. Finalize schema and config files.
3. Generate and validate linked synthetic data. **Done.**
4. Implement the queue-based baseline. **Done.**
5. Train and evaluate Stage 1.
6. Produce out-of-sample/time-ordered Stage 1 predictions.
7. Build, train and evaluate Stage 2, including prediction ranges.
8. Queue manager, schedule logic, event processor.
9. Prediction service with event-triggered and periodic recalculation.
10. Staff roles, dashboard/API, patient display.
11. Notification threshold and WhatsApp integration (after provider selection).
12. Tests, evaluation reports, audit trail, deployment docs.
