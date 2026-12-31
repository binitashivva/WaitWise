# CLAUDE.md

## Project

OPD patient waiting-time prediction: a two-stage ML system (consultation duration, then waiting time) with doctor-wise queues, a dashboard and WhatsApp notifications. Initial scope is one hospital with Cardiology, Gynecology and Oncology, using synthetic data. It is an operational planning aid, not clinical decision support.

**[PROJECT_SPEC.md](PROJECT_SPEC.md) is the source of truth** for methodology, architecture, data schema and research papers. Read the relevant section before implementing. Never silently assume anything marked **TBD**; ask.

**Current state:** synthetic data generation and validation (step 3) the queue-based baseline with a chronological split (step 4) the Stage 1 consultation-time models (step 5) the Stage 1-derived Stage 2 inputs (step 6) the Stage 2 waiting-time models with prediction intervals (step 7) the doctor-wise queue manager (step 8), the prediction service (step 9) and the Phase 3B backend (database, saved and rebuilt queues, regular refresh, logins, roles, API and patient link) are built, and so are the Phase 4A staff screens (login, Reception, Nurse and Doctor) in `src/frontend/`, and so is Phase 4B (the patient page, booking and viewing future days, and the admin screens). The server runs on this computer only; there are no notifications or hosting yet. Everything else below is still proposed.

## Commands

| Task | Command |
|---|---|
| Setup (PowerShell) | `uv venv --python 3.12 .venv; uv pip install --python .venv -r requirements.txt; .\.venv\Scripts\Activate.ps1` |
| Python / package versions | 3.12; pinned in `requirements.txt` |
| Generate synthetic data | `python scripts/generate_synthetic_data.py` |
| Build Stage 2 inputs | `python scripts/build_stage2_data.py` (after `train_stage1.py`; writes `data/processed/waiting_time_stage2.csv`) |
| Validate data | `python scripts/validate_data.py`; add `--stage2` for the Stage 2 table and `--verify-oof` to re-fit Stage 1 and confirm out-of-fold predictions |
| Train | `python scripts/train_stage1.py` (about 15 minutes; tunes and compares six models, saves the winner and out-of-fold predictions to `artifacts/`), then `python scripts/build_stage2_data.py`, then `python scripts/train_stage2.py` (about 18 minutes; compares six models, runs ablations, calibrates intervals, saves to `artifacts/`) |
| Final training | `python scripts/train_final_stage1.py`, then `python scripts/train_final_stage2.py` (seconds, then a few minutes; trains only the selected models on training days with the settings in `configs/final_model_config.yaml`; writes `artifacts/final/`; Stage 2 saves nothing and exits with an error if the acceptance or coverage gates fail) |
| Evaluate | `python scripts/evaluate_models.py` (baseline, plus baseline vs Stage 2 once `train_stage2.py` has run; writes `artifacts/evaluation/`) |
| Simulate | `python scripts/run_simulation.py` |
| Backend setup | Create the PostgreSQL role and the `waitwise` and `waitwise_test` databases once, `Copy-Item .env.example .env` and fill it in, then `python scripts/load_doctors.py` (migrates `waitwise` and adds any of the 11 synthetic doctors not yet there, with their hours; existing doctors are left unchanged; needs `data/synthetic/`), then `python scripts/create_admin.py <username>` (password typed at a hidden prompt, 12 characters or more; no default) |
| Test | `pytest` (database tests use only `waitwise_test`, **which they erase**, and are skipped with a reason if `.env` or the database is missing; skipped is not passed) |
| Run backend | `python scripts/run_server.py` (`http://127.0.0.1:8000` only, one process; `--port` to change; needs `artifacts/final/` and a `PATIENT_LINK_SECRET` of 32 characters or more) |
| Frontend setup | `cd src/frontend; npm install` |
| Run frontend (dev) | `cd src/frontend; npm run dev` (Vite dev server, proxied to a running backend; also serves the patient page at `/patient/{code}`) |
| Build frontend | `cd src/frontend; npm run build` (type-checks with `tsc -b`, then writes `dist/`, which the backend serves at `/app/` if present) |
| Frontend component tests | `cd src/frontend; npm test` (Vitest + Testing Library + MSW) |
| Frontend browser tests | `cd src/frontend; npm run test:e2e` (Playwright, against a throwaway `waitwise_test` server with a jumpable clock, `tests/e2e_server.py`; needs `npm run build` first; **never at the same time as `pytest`** — both erase `waitwise_test`) |
| Demo | `python tests/e2e_server.py` (or `python scripts/run_demo.py`; needs `npm run build` first; erases and reseeds `waitwise_test`, prints four made-up demo accounts, one per role, serves the app at `http://127.0.0.1:8100/app/`) |
| Lint / format | TBD (Python); frontend type-checks (`tsc -b`) but has no linter configured |

Activate `.venv` first. Generate, validate, evaluate, train Stage 1 and 2, build Stage 2 inputs, test and the frontend commands work now; the other scripts do not exist yet. Generate takes `--config`, `--out-dir`, `--seed`; validate takes `--config`, `--data-dir`. Update this table as commands become real.

## Layout (spec §7.1; built parts noted)

```
configs/          data_config.yaml, model_config.yaml, final_model_config.yaml (pins the selected settings, with the source of each); app_config.yaml (live queue-manager policy, step 8; fallback range width); backend_config.yaml (time zone, refresh, out-of-date limits, booking limits, port, session and login limits)
data/             raw/, synthetic/, processed/
scripts/          CLI entry points (see Commands)
migrations/       Alembic database migrations (with alembic.ini)
src/data/         schema, generator, validation, splitting; preprocessing (not built)
src/features/     stage1_features; stage2_features (Stage 1-derived columns and Stage 2 model features)
src/models/       baseline; stage1/ (candidates shared by both stages, training); stage2/ (training, intervals); final_training.py (logic of the final scripts)
src/evaluation/   metrics, reports
src/queue/        queue_manager, event_processor, scheduler (built, step 8)
src/notifications/  message_builder, notification_service
src/services/     prediction_service, model_registry (built, step 9)
src/backend/      settings, clock, db, models, actions, queue_store, queue_registry, rules, schedules, refresh, app, routes/, schemas, auth, admin, patient_link (built)
src/frontend/     React + TypeScript + Vite (built, Phase 4A and 4B): patient.html + src/patient/ (the patient page, a separate entry that loads nothing of the staff app; all its wording is in text.ts), src/api/ (client, endpoints, types), src/auth/, src/hooks/ (incl. usePredictions, the one place that fetches estimates), src/components/, src/screens/ (login, Reception, a Nurse/Doctor-shared CareScreen, admin/ with the Staff, Doctors, Working hours and History tabs), src/lib/ (incl. auditText, the history's wording); e2e/ (Playwright specs, playwright.config.ts)
artifacts/        models/, evaluation/
tests/            test_data, test_baseline, test_stage1, test_stage2_inputs, test_stage2, test_queue, test_queue_replay, test_model_registry, test_prediction_service, test_prediction_replay, test_backend_basics, test_backend_queue, test_backend_restart, test_backend_api, test_backend_day, test_backend_server; e2e_server.py (controllable-clock backend for the frontend's browser tests and the demo, built, Phase 4A); others not built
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
- Stage 2 (approved 2026-12-26): squared-error point models, predictions clipped at 0. Accepted if validation MAE is at least 20% better than the baseline, no specialty × appointment-type group is worse, and |bias| ≤ 2 minutes; simplest within 0.25 minute of the best wins. Intervals: 80% (10th–90th percentile) LightGBM quantile regression with CQR offsets per appointment type, calibrated on validation; test coverage must be within ±3 points overall and ±5 per appointment type. Displayed range: lower rounded down and upper up to 5 minutes, at least 10 minutes wide, lower ≥ 0, always containing the point estimate.
- Priority: emergency, then online patients whose slot is due, then walk-ins; more than 15 minutes late queues as a walk-in.
- Queue manager (approved 2026-12-28, amended 2026-12-29; `src/queue/`, `configs/app_config.yaml`): calling a patient in, or starting an emergency, is always an explicit staff action, never automatic; `dispatch_next` is a convenience that performs the in-order choice, but only when called. Starting an emergency requires the doctor to be present (not off-shift or away), the same as calling a patient in; reporting one does not, so staff can always report an emergency, even while the doctor is away. A no-show is flagged automatically 30 minutes after the slot (online only, since a slot is required; a walk-in who leaves is cancelled by staff instead) but is never removed without staff confirmation. Staff can restore a confirmed no-show; rule 2 then applies, ordered among the walk-ins by their arrival/restoration time, and a fresh 30-minute no-show timer starts from the restore time, so a second no-show can also be flagged and confirmed (arrival or cancellation still stops it, as for the first timer). Staff can call a patient out of order with a required, logged reason — except starting a second consultation while one is running, or calling someone who has not arrived, which no reason permits.

- Prediction service (approved 2026-12-28; `src/services/`): only patients who have arrived and are waiting get an estimate; online patients not yet arrived get their booked time and no estimate; confirmed no-shows are left out. The wait and the start window count from now for walk-ins and from the later of now and the slot for online patients. If the doctor is not in the training data, or a prediction fails (the full error is logged), the doctor's whole queue falls back to the queue baseline built from training days, labelled `rule_based` with the reason; its range is the estimate ±10 minutes passed through `display_window` with a 20-minute minimum width (`configs/app_config.yaml`). A specialty with no training average gives no estimate, labelled `unavailable`. The service refuses to start on missing or unreadable model files, models from different runs, or different library versions.

- Backend (approved 2026-12-29, **synthetic data only**; `src/backend/`, `configs/backend_config.yaml`):
  - **Roles:** as Phase 3B's rule 8, amended: nurses may also report, start and finish emergencies and mark a doctor unavailable or available, for any doctor. The real user and role are recorded. Doctors act on their own queue only. Reception may view queues; Admin sees the audit history, not live queues.
  - **Booking limits:** no past slots or non-working days; slots 09:00–15:30 on a 5-minute grid, within the shift, outside breaks, one booking per slot, at most 14 days ahead. Walk-ins register from any time on a working day (also before the shift) until 15:30. An inactive doctor takes no new bookings or walk-ins; patients already there are still handled.
  - **Days:** arrivals, calls, emergencies and availability only on the day itself; bookings and cancellations also for future days; no queue actions on past days. At the end of the day unfinished visits stay as they are: nothing is finished, cancelled or flagged automatically.
  - **Schedules:** a change applies to one date, only before its shift starts, and is refused (listing them) if existing bookings would fall outside the new hours or in a break. A shift must start before it ends, and breaks must be in order, inside the shift and not overlapping. An admin can also edit a weekday's usual hours: dates that already have a queue keep their old hours (saved as date exceptions) and are returned, to be changed one at a time.
  - **Calling:** "call next" names the patient the staff member saw as next and is refused if that has changed; finishing names the patient too. A repeated `request_id` with the same content returns the first result; with different content it is refused.
  - **Patients ahead:** from the real queue, with nobody assumed called; before the shift, as of the shift start.
  - **Out-of-date estimates:** the recalculation failed, or they are older than 3 minutes, or a newer action has had no successful recalculation within 5 seconds (both limits in config), or the queue cannot be rebuilt.
  - **Estimates shown:** each patient's status is checked against the live queue first, so only patients waiting now are listed, with the current number ahead. Staff see "model prediction failed" without the error text.
  - **Doctors:** an admin can add one (rough estimates, since the models do not know them) and activate or deactivate one, but never change a specialization, because saved queues are replayed with it.
  - **Logins:** server-side sessions in an HttpOnly, SameSite=Strict cookie with a CSRF token; 30 minutes idle, 12 hours at most. 5 failed logins within 15 minutes lock the account for 15 minutes; 20 failures from one address block that address. Unknown username, wrong password, locked and inactive accounts get the same answer. Passwords are 12 to 128 characters and only an admin changes them. Changing a password, role or linked doctor, or deactivating a user, ends their sessions. The last active admin cannot be deactivated or lose the role.
  - **Requests:** the user and role come only from the session; unknown fields and query parameters are refused. Errors have distinct codes and never carry internal error text.
  - **Patient link:** `/p/{code}`, no login, read-only, valid to the end of the visit day. Shows only the status, own token number, booked time, waiting range as clock times (hidden when out of date), patients ahead, last update and a "rough estimate" flag. Wrong, expired and replaced codes get the same answer. Codes are stored only as hashes and kept out of all logs; responses are `no-store` and `no-referrer`.

Still open:

- **Modeling:** interval method, acceptance thresholds, confidence and fallback formulas, cold-start sample threshold, retraining and drift rules.
- **Stack:** FastAPI, PostgreSQL and React are chosen. Open: hosting, notification provider and retries.
- **Other:** project name; verify `[Verify ...]` citation markers and never invent bibliographic details.

## Baseline results (synthetic data, test partition, minutes)

Overall MAE 28.6 and RMSE 57.2; online MAE 8–10, walk-in MAE 43–55. It underestimates walk-in waits by 40–50 minutes on average, so Stage 2 must beat these numbers.

## Stage 1 results (synthetic data, minutes)

Selected **linear regression** (with a specialty × patient-type term): validation MAE 2.871, test MAE 2.871 (RMSE 3.88, bias −0.03). The specialty × type means reference scores 2.938 / 2.954. Random forest, LightGBM, XGBoost, CatBoost and the MLP all land within 0.01 minute of each other (validation MAE 2.867–2.880). This only shows the pipeline works: the simulation's noise floor is about 2.8 minutes, so the model ranking says nothing about real hospital data. Validation bias is −0.06 to −0.07 for every model, close to the 0.1 limit.

Outputs (git-ignored): `artifacts/models/stage1/<model>.joblib` plus a `.json` record, `artifacts/predictions/stage1_predictions.csv` (one row per visit: out-of-fold for training days, train-only model for validation/test), `artifacts/evaluation/stage1_*.csv`.

## Stage 2 results (synthetic data, minutes)

Selected **random forest**: validation MAE 15.00, test MAE 14.22 (RMSE 27.1, bias −0.77), against the baseline's 30.05 / 28.57. LightGBM, XGBoost and CatBoost are 0.1–0.3 minute better on test; random forest wins only because the rule picks the simplest model within 0.25 minute of the best validation MAE (it was inside by 0.009). Linear regression fails the gates (3 groups worse than the baseline). Walk-in MAE is 20–25 (baseline 43–55); online MAE is 5–7. Calibrated 80% intervals cover 81.2% of test snapshots (online 81.0%, walk-in 81.4%), median width 13 minutes online and 54 walk-in; displayed windows cover 88.9% because of the 5-minute rounding and 10-minute minimum.

Ablations (LightGBM, validation MAE change): removing `booked_ahead_upcoming` +1.65, Stage 1-derived columns +0.78, time/day/doctor +0.42, emergency/break/availability +0.38 — all kept. Doctor recent stats −0.03: flagged as removable, not dropped. Queue counts only: +8.2.

Outputs (git-ignored): `artifacts/models/stage2/` (model, `intervals.joblib`, JSON record), `artifacts/predictions/stage2_predictions.csv` (validation and test only, with point, calibrated and displayed ranges), `artifacts/evaluation/stage2_*.csv`.

Final scripts (`train_final_stage1.py`, `train_final_stage2.py`) reproduced the approved runs exactly (same seeds and library versions). They are what a backend should load: `artifacts/final/models/stage1/linear_regression.joblib`, `artifacts/final/models/stage2/random_forest.joblib` and `intervals.joblib`. Prediction steps for a backend:

1. Stage 1: `build_stage1_features` on the visits, then predict consultation durations with the linear regression.
2. Fill the two Stage 1-derived snapshot columns from those predictions (never from actual durations): `predicted_service_time_ahead` and `current_patient_remaining_time` (as in `attach_stage1_predictions`).
3. `build_model_features` on the snapshots, which includes those Stage 1-derived columns.
4. Predict with the random forest and clip the point prediction at 0.
5. Predict the lower and upper quantiles with the LightGBM models in `intervals.joblib`, then `order_bounds`.
6. `apply_calibration` with the saved offsets (grouped by appointment type; `__all__` is the fallback).
7. `display_window` with the configured step (5) and minimum width (10) to get the range shown.

Use the library versions pinned in `requirements.txt`; the exact reproduction depends on them.

## Step 6 notes

Training-day Stage 1 predictions are out-of-fold from 5 day blocks, which includes models that saw later days (allowed by the spec); validation and test use the train-only model. Summed predictions over complete queues differ from summed actual durations by MAE 4.2 minutes (bias +0.34). 10.4% of snapshots list a visit that is never seen (no-show or cancelled), and its predicted time is still counted; Stage 2 must cope with that. `scripts/validate_data.py --stage2 --verify-oof` checks all of this.

## Step 8 notes

The queue manager (`src/queue/`) produces a waiting-time snapshot for any waiting patient, with the same field names and meanings as `waiting_time_training.csv`. It always leaves `predicted_service_time_ahead` and `current_patient_remaining_time` empty, for the prediction service (step 9) to fill from Stage 1 predictions — exactly as step 6 does for the synthetic data; never from actual durations. `configs/app_config.yaml`'s `snapshots.recent_window_minutes` (60) and `snapshots.upcoming_booked_window_minutes` (120) must keep matching `configs/data_config.yaml`'s: the trained Stage 2 model's features assume these exact windows (`tests/test_queue.py::test_app_config_windows_match_data_config` checks this). Replayed 231 simulated doctor-days (6,393 visits) through the queue manager and compared every snapshot and calling decision against the generator's own output: exact match (`tests/test_queue_replay.py`).

## Step 9 notes (prediction service)

`PredictionService.predict_for_doctor(manager, now)` estimates one doctor's queue in a batch. Results name each model's created date and file hash prefix. The backend (below) recalculates after each action and every minute.

- **Idle gap (synthetic data only):** the generator calls the next patient instantly, so the models have almost no training rows with an idle doctor and patients waiting. If `dispatch_next` would start someone, the service (on the copy) estimates that patient from the current state, calls `dispatch_next`, and estimates everyone else from the state after it; with a pending emergency, everyone is estimated after it starts.
- **Before the shift (synthetic data only):** the queue is estimated as of the shift start, and the wait counts from the later of the shift start and the slot, for model and rule-based estimates. `prediction_time` stays the real time, and no estimated start is before the shift.
- **Predicting is read-only:** it works on a copy of the queue. The backend must call `advance_to` regularly, or due no-show flags will not reach the real queue until its next event.
- **Known gap, fix before deployment:** the training records do not hash the `.joblib` files (only the Stage 1 JSON record is hashed). A model file from another run with the same library versions would load, except an `intervals.joblib` with different offsets.
- Checked (synthetic data): all 47,181 validation and test rows of `stage2_predictions.csv` reproduced within 1e-6; 33 replayed doctor-days gave 6,939 estimates, all from the models; a queue of 59 waiting patients updates in under 0.15 s, including in the idle gap. Before the idle-gap fix, 41% of point estimates on 33 replayed doctor-days moved by more than 10 minutes at the next call; after it, none did.

## Backend notes (Phase 3B)

- **Saving:** one `QueueManager` per doctor per day. Each accepted action is saved in `queue_actions` with all its arguments, exact time, order, user and role; `advance_to` is saved too when it flags a no-show. The queue row freezes the schedule and policy it was created with. The queue manager's event log alone cannot rebuild a queue.
- **Staying in step:** under a per-doctor lock, apply to a copy, save in one transaction, then make the copy live. If a save fails or its outcome is unknown, drop the live queue and rebuild it from the database; retrying with the same `request_id` is safe. A queue that cannot be replayed is put out of use.
- **One server process:** a PostgreSQL advisory lock; if it is lost, all actions are refused until it is held again and the queues are rebuilt.
- **Time:** only `src/backend/clock.py` reads the clock and converts to the hospital zone (Asia/Kolkata); tests replace its source. If the clock steps back, an action takes the previous action's time.
- **Refresh:** every minute, today's queues with someone waiting or expected are recalculated and due no-show flags saved. Every run is kept; model versions and libraries are on `prediction_runs`. Only waiting patients have prediction rows.
- **`.env`:** database login and patient-link secret; git-ignored. Commit only `.env.example`.
- **Checked:** two simulated days with three doctors plus a scripted no-show queue, restarted 26 times, matched a server that never stopped at every step; refreshing all 11 doctors takes under 1 s.

## API endpoints and roles

Synthetic data only. R = Reception, N = Nurse, D = Doctor (own queue only), A = Admin. `POST /auth/login` and `GET /p/{code}` need no login. Queue actions are always for today. Every queue action, link replacement and hours change carries a `request_id`. `GET /queues/{doctor_id}/{day}` also returns `last_bookable_day` and, for today, `next_due` (the arrived online patient who is next but whose slot is not yet due, else null). Every address under `/patient/` (no login) serves the patient page. The audit history also returns token numbers (the patient acted on, and those flagged as possible no-shows), and booking times and changed hours in hospital time.

| Endpoint | R | N | D | A |
|---|---|---|---|---|
| `POST /auth/logout`, `GET /auth/me` | x | x | x | x |
| `GET /doctors`, `/queues/{doctor_id}/{day}`, `/predictions/{doctor_id}/{day}` | x | x | x | |
| `POST /visits/walk-ins`, `/visits/bookings` | x | | | |
| `POST /visits/{visit_id}/arrive`, `cancel`, `confirm-no-show`, `restore-no-show`, `new-link` | x | | | |
| `POST /queues/{doctor_id}/call-next`, `call-out-of-order`, `finish-consultation` | | x | x | |
| `POST /queues/{doctor_id}/emergencies/report`, `start`, `finish` | | x | x | |
| `POST /queues/{doctor_id}/availability/unavailable`, `available` | | x | x | |
| `GET`, `POST /admin/users`, `/admin/doctors`; `PATCH /admin/users/{user_id}`, `/admin/doctors/{doctor_id}` | | | | x |
| `GET /admin/specialties` | | | | x |
| `GET /admin/schedules/{doctor_id}`; `PUT .../weekly/{weekday}` (Monday is 0), `.../dates/{day}` | | | | x |
| `GET /admin/audit/actions`, `/admin/audit/changes` | | | | x |

## Backend still to do

- **Before hosting:** secure cookies over HTTPS (`sessions.cookie_secure` is false now), and a login limit that does not lock out a whole hospital sharing one address.
- **Later:** staff changing their own passwords.

## Frontend notes (Phase 4A and 4B)

- **Stack:** React 19 + TypeScript + Vite + React Router + TanStack Query; Vitest + Testing Library + MSW for component tests; Playwright for browser tests, against `tests/e2e_server.py` (a throwaway `waitwise_test` server whose clock can jump or fast-forward, never `waitwise`).
- **Screens:** login, Reception, and one `CareScreen` shared by Nurse and Doctor (both act on one doctor's live queue). Admin has its own screen (below). The frontend's own `doctor_status` checks use the server's real values (`Available`, `Unavailable`, `Break`, `Emergency`, `Off shift`, or none before a doctor is set up) — it never compares against `"away"`, which the server does not send. Only `Unavailable` and `Off shift` hide the call and start-emergency buttons; an inactive doctor keeps them, since patients already in the queue are still handled.
- **Patient links shown to staff:** the server's `patient_link` field is the data endpoint, `/p/{code}` (`GET /p/{code}`, unauthenticated, read-only). `LinkDisplay` rewrites that into `/patient/{code}` — the same code, at the page meant for a person to open — before showing or copying it; nothing but that component makes the substitution. The link box names the doctor and token number, both taken from the frozen request that produced the link, never from separate screen state. It shows the finished register, book or replace-link result started or retried last; a new accepted start clears the old box, and an ignored one changes nothing. Changing the doctor or pressing Done clears only the finished box: a pending or unconfirmed action stays, and its link appears when it finishes.
- **One shared estimate path:** every screen fetches a doctor's estimates through the same `usePredictions` hook, so Reception, Nurse and Doctor always show the identical range for the same patient at the same moment. A waiting patient's estimate cell is always one of a real range, "Loading" (no data yet), "Updating" (a background refresh — the last valid range, if there was one, stays on screen with a small "Updating" note rather than being hidden), "Out of date, last updated HH:MM", or "No estimate available" — never a bare dash, which is reserved for a patient who is not waiting. The backend's own `rule_based`/`unavailable` labelling and "model prediction failed" wording flow through unchanged.
- **Staff actions:** `useAction`'s `start(label, ...args)` freezes the whole request — doctor, patient type, slot, visit — at the moment of the first press; every automatic retry and every "Try again" sends exactly that, even if the form or the doctor picked has since changed, and `label` (a doctor id or a token number) is named in the error shown. A new `start()` is ignored (and returns false) while the action is still pending (the button is disabled and reads "Working…") or its last result is unknown; an answer to a dismissed or older request is dropped. The hook works under React StrictMode (`npm run dev`). An unknown result offers "Try again" (same `request_id`) and "Dismiss", which tells staff to check the queue and refreshes it; retrying stops, without updating anything further, once the screen that started it closes or the person signs out. After any action — success or refusal — the queue and the estimates are refreshed; while the lost-connection banner is up, every action button is disabled.
- **Session/idle handling:** a real action extends the 30-minute idle timeout; automatic background polling (tagged `X-Auto-Refresh`) does not. No successful response for 3 minutes shows a lost-connection banner and treats all estimates as out of date, without discarding the last data received. If signing out itself gets no confirmation from the server (a dropped connection), the login page is not shown as if it had worked: patient data stays hidden behind a "Not signed out yet: no connection" notice with its own "Try again", since the session may still be live. A 401 from sign-out means the session had already ended and counts as signed out; logging in or an expired session clears the notice. When a session ends on its own the sign-in page says only that it has ended, since it may have idled out or an admin may have changed the account.
- **Dates and times:** a calendar date renders as e.g. "Mon 28 Dec 2026"; clock times are string-sliced from the backend's naive, hospital-local timestamps, never re-parsed with `new Date()`.
- **Patient page (`/patient/{code}`):** no login, read-only, phone first, plain English. The server returns `dist/patient.html` without reading a session or the code; without a built frontend it returns a plain "ask the reception desk" notice. The page calls only `GET /p/{code}`, with `credentials: "omit"`, so it never sends, extends or ends a staff session (the browser does attach the cookie to the page and asset requests, which read no session). The code is never stored, logged, or put in the title or a message. Times are 12-hour (staff screens use 24-hour). The estimate is always a range, labelled rough when the server says so, with "Estimate last updated" only for a waiting patient. An address with a trailing slash works; any other address under `/patient/` shows "This link is not valid". Each status has its own wording; the booked message asks the patient to speak to reception if the time has passed, and the phone never decides that. It refreshes every minute and when shown again. After a failed request, or 2 minutes without a good answer (time passed since it arrived, never a comparison of server and phone clocks), only the token number and booked time stay. A 404 says the link is not valid and stops.
- **Future days (Reception):** a Day picker from today to `last_bookable_day` (both from the server). "Today" is its own choice, so the screen moves on after midnight. A future day shows its bookings only, with Cancel and Replace link and no estimates. The booking form takes a time only and books it on the chosen day, frozen at the first press like every action; the link box then shows the date.
- **Nobody next (Nurse, Doctor):** the reason comes from the server (`doctor_status`, and `next_due` for early online patients), never from queue order worked out in the frontend. `next_due` comes from `QueueManager.next_due`, read-only. Calling out of order stays possible during a break. During an emergency with nobody next it says "The doctor is with an emergency."
- **Sign-out refused** (an answer other than 401): a message says the person is still signed in.
- **Admin screen (Admin only; never requests live queues or estimates):** tabs Staff, Doctors, Working hours, History. Today's date comes from polling `GET /auth/me` (an automatic request), so it moves on after midnight. An open form keeps the account, doctor, weekday or date it was opened for; a background refresh does not change it.
  - Creating or changing users and doctors has no `request_id`: it is sent once (`useAction(..., { retry: false })`, which keeps no arguments), never again. A lost answer says "Not confirmed", reloads the list and leaves it to the admin. Hours changes carry a `request_id` and use the normal "Try again".
  - Role and linked doctor go in one request (a non-Doctor gets none). Changes are confirmed first. Passwords are typed twice and cleared when sent, and leaving the Staff tab clears any still typed. Changing one's own password, role or active state goes to the sign-in page with an explanation.
  - Working hours show all seven days (a weekday not listed is a day off). After a weekly change the dates that kept their old hours are listed, each with a button that opens it. A date's hours cannot be removed again (no endpoint): "Use the usual hours" copies them, and later weekly changes do not reach that date.
  - History is read-only, two lists (queue actions, admin changes), newest first. A refresh never moves the list: new entries wait behind "Show N new entries"; "Load older" pages back; a page that arrives after the list has started again is dropped. Only known fields are worded, so no password, patient link, code or raw JSON can appear; links pasted into a typed reason are removed; an unknown action still gets a line.
- **Checked:** 143 component tests and 31 Playwright browser tests, including that Reception, Nurse and Doctor show the identical estimate for the same waiting patient.
- **Demo:** `python tests/e2e_server.py` (or `scripts/run_demo.py`) seeds a working day for `D-CAR-01` and prints four made-up accounts (`demo-reception`, `demo-nurse`, `demo-doctor`, `demo-admin`); needs `npm run build` first so `src/frontend/dist/` exists for the backend to serve. `src/frontend/e2e/0-screenshots.spec.ts` writes to `WAITWISE_SCREENSHOT_DIR`, or to a git-ignored folder under `e2e/` by default.

## MVP build order

The spec does not mark an MVP cut-off; this is its full build order (§7.5).

1. Finalize workflow, queue rules, timestamp references and target definitions.
2. Finalize schema and config files.
3. Generate and validate linked synthetic data. **Done.**
4. Implement the queue-based baseline. **Done.**
5. Train and evaluate Stage 1. **Done.**
6. Produce out-of-sample/time-ordered Stage 1 predictions. **Done.**
7. Build, train and evaluate Stage 2, including prediction ranges. **Done.**
8. Queue manager, schedule logic, event processor. **Done.**
9. Prediction service with event-triggered and periodic recalculation. **Done** (the backend server starts the refresh).
10. Staff roles, dashboard/API, patient display. **Staff roles, API, patient link data and the reception/nurse/doctor screens (Phase 4A) done**; the patient page and admin screens (Phase 4B) done.
11. Notification threshold and WhatsApp integration (after provider selection).
12. Tests, evaluation reports, audit trail, deployment docs.
