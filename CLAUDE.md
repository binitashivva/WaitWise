# CLAUDE.md

## Project

OPD patient waiting-time prediction: a two-stage ML system (consultation duration, then waiting time) with doctor-wise queues, a dashboard and WhatsApp notifications. Initial scope is one hospital with Cardiology, Gynecology and Oncology, using synthetic data. It is an operational planning aid, not clinical decision support.

**[PROJECT_SPEC.md](PROJECT_SPEC.md) is the source of truth** for methodology, architecture, data schema and research papers. Read the relevant section before implementing. Never silently assume anything marked **TBD**; ask.

**Current state:** synthetic data generation and validation (step 3) the queue-based baseline with a chronological split (step 4) the Stage 1 consultation-time models (step 5) and the Stage 1-derived Stage 2 inputs (step 6) are built. Everything else below is still proposed.

## Commands

| Task | Command |
|---|---|
| Setup (PowerShell) | `uv venv --python 3.12 .venv; uv pip install --python .venv -r requirements.txt; .\.venv\Scripts\Activate.ps1` |
| Python / package versions | 3.12; pinned in `requirements.txt` |
| Generate synthetic data | `python scripts/generate_synthetic_data.py` |
| Build Stage 2 inputs | `python scripts/build_stage2_data.py` (after `train_stage1.py`; writes `data/processed/waiting_time_stage2.csv`) |
| Validate data | `python scripts/validate_data.py`; add `--stage2` for the Stage 2 table and `--verify-oof` to re-fit Stage 1 and confirm out-of-fold predictions |
| Train | `python scripts/train_stage1.py` (about 15 minutes; tunes and compares six models, saves the winner and out-of-fold predictions to `artifacts/`), then `python scripts/train_stage2.py` (not built) |
| Evaluate | `python scripts/evaluate_models.py` (baseline only so far; writes `artifacts/evaluation/`) |
| Simulate | `python scripts/run_simulation.py` |
| Test | `pytest` |
| Run app (backend/frontend) | TBD (framework not chosen) |
| Build | TBD |
| Lint / format | TBD |

Activate `.venv` first. Generate, validate, evaluate, train Stage 1, build Stage 2 inputs and test work now; the other scripts do not exist yet. Generate takes `--config`, `--out-dir`, `--seed`; validate takes `--config`, `--data-dir`. Update this table as commands become real.

## Layout (spec §7.1; built parts noted)

```
configs/          data_config.yaml, model_config.yaml; app_config.yaml (not built)
data/             raw/, synthetic/, processed/
scripts/          CLI entry points (see Commands)
src/data/         schema, generator, validation, splitting; preprocessing (not built)
src/features/     stage1_features; stage2_features (Stage 1-derived columns only; Stage 2 model features not built)
src/models/       baseline; stage1/ (candidates, training); stage2/ (not built)
src/evaluation/   metrics, reports
src/queue/        queue_manager, event_processor, scheduler
src/notifications/  message_builder, notification_service
src/services/     prediction_service, model_registry
src/backend/      app, routes/, schemas/
src/frontend/     TBD
artifacts/        models/, evaluation/
tests/            test_data, test_baseline, test_stage1, test_stage2_inputs; others not built
docs/             architecture.md, data_dictionary.md
```

## Synthetic data

- Generate with `python scripts/generate_synthetic_data.py`. Output goes to `data/synthetic/`.
- Approved simulation defaults live in `configs/data_config.yaml`; columns in `src/data/schema.py`.
- `predicted_service_time_ahead` and `current_patient_remaining_time` are deliberately empty in `data/synthetic/` and must stay so. Step 6 fills them in `data/processed/waiting_time_stage2.csv` from Stage 1 predictions only: the first is the sum over `visit_ids_ahead`; the second is `max(prediction - elapsed, 0)`, or 0 with no ongoing patient. Never fill them from actual durations.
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
- Split (confirmed 2026-12-22): 70/15/15 by whole working day, earliest days train (`configs/model_config.yaml`).
- Baseline: remaining time of the ongoing consultation plus, for each patient waiting ahead, the training-period mean consultation time for their specialty and type. It ignores emergencies, breaks and upcoming bookings on purpose.
- Stage 1 (approved 2026-12-24): squared-error objective; a model is accepted if validation MAE is no worse than the specialty × patient-type means and |bias| ≤ 0.1 minute; the simplest model within 0.05 minute of the best MAE wins; 5 contiguous day blocks for out-of-fold predictions. The MLP is experimental.
- Priority: emergency, then online patients whose slot is due, then walk-ins; more than 15 minutes late queues as a walk-in.

Still open:

- **Modeling:** interval method, acceptance thresholds, confidence and fallback formulas, cold-start sample threshold, retraining and drift rules.
- **Stack:** backend/frontend, database, hosting, auth and API schemas, notification provider and retries, refresh interval.
- **Other:** project name; verify `[Verify ...]` citation markers and never invent bibliographic details.

## Baseline results (synthetic data, test partition, minutes)

Overall MAE 28.6 and RMSE 57.2; online MAE 8–10, walk-in MAE 43–55. It underestimates walk-in waits by 40–50 minutes on average, so Stage 2 must beat these numbers.

## Stage 1 results (synthetic data, minutes)

Selected **linear regression** (with a specialty × patient-type term): validation MAE 2.871, test MAE 2.871 (RMSE 3.88, bias −0.03). The specialty × type means reference scores 2.938 / 2.954. Random forest, LightGBM, XGBoost, CatBoost and the MLP all land within 0.01 minute of each other (validation MAE 2.867–2.880). This only shows the pipeline works: the simulation's noise floor is about 2.8 minutes, so the model ranking says nothing about real hospital data. Validation bias is −0.06 to −0.07 for every model, close to the 0.1 limit.

Outputs (git-ignored): `artifacts/models/stage1/<model>.joblib` plus a `.json` record, `artifacts/predictions/stage1_predictions.csv` (one row per visit: out-of-fold for training days, train-only model for validation/test), `artifacts/evaluation/stage1_*.csv`.

## Step 6 notes

Training-day Stage 1 predictions are out-of-fold from 5 day blocks, which includes models that saw later days (allowed by the spec); validation and test use the train-only model. Summed predictions over complete queues differ from summed actual durations by MAE 4.2 minutes (bias +0.34). 10.4% of snapshots list a visit that is never seen (no-show or cancelled), and its predicted time is still counted; Stage 2 must cope with that. `scripts/validate_data.py --stage2 --verify-oof` checks all of this.

## MVP build order

The spec does not mark an MVP cut-off; this is its full build order (§7.5).

1. Finalize workflow, queue rules, timestamp references and target definitions.
2. Finalize schema and config files.
3. Generate and validate linked synthetic data. **Done.**
4. Implement the queue-based baseline. **Done.**
5. Train and evaluate Stage 1. **Done.**
6. Produce out-of-sample/time-ordered Stage 1 predictions. **Done.**
7. Build, train and evaluate Stage 2, including prediction ranges.
8. Queue manager, schedule logic, event processor.
9. Prediction service with event-triggered and periodic recalculation.
10. Staff roles, dashboard/API, patient display.
11. Notification threshold and WhatsApp integration (after provider selection).
12. Tests, evaluation reports, audit trail, deployment docs.
