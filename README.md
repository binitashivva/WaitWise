# WaitWise

WaitWise estimates how long a patient will wait before seeing a doctor in an outpatient department (OPD).
It keeps a separate queue for each doctor and shows each waiting patient a time range, not one exact time.
Two machine learning models (programs that learn patterns from past data) make the estimate.

> **Please note**
> - All data is simulated. No real patient data is used.
> - It has not been tested in a real hospital.
> - It runs on one computer only.
> - It is a planning aid. It is not medical advice, and it does not decide who is medically urgent.

## What it can do

**Patient** (a private link, no login)
- See their token number, status and booked time.
- While waiting, see an estimated start range, the patients ahead and when the estimate was last updated.

**Reception**
- Register walk-in patients and book online time slots, today or up to 14 days ahead.
- Mark patients as arrived, cancel visits, and confirm or undo no-shows.
- Give a patient a link, or replace it.

**Nurse**
- Call the next patient, or call out of order with a written reason.
- Finish consultations, handle emergencies, and mark a doctor unavailable or available, for any doctor.

**Doctor**
- The same queue actions as the nurse, for their own queue only.

**Admin**
- Manage staff accounts and doctors.
- Set each doctor's working hours.
- Read the history of queue actions and admin changes.

## Screenshots

All names and numbers in these images are made up.

| Patient page: token, estimated start range, patients ahead | Reception: register, book and see today's queue |
|---|---|
| <img src="docs/images/patient.png" alt="Patient page on a phone" width="260"> | <img src="docs/images/reception.png" alt="Reception screen" width="480"> |
| **Nurse: act on one doctor's queue** | **Admin: a doctor's usual working week** |
| <img src="docs/images/nurse.png" alt="Nurse screen" width="480"> | <img src="docs/images/admin.png" alt="Admin working hours screen" width="480"> |

## How it works

```mermaid
flowchart LR
    Q[Live queue] --> S1[Stage 1<br>consultation time]
    S1 --> S2[Stage 2<br>waiting time and range]
    S2 --> UI[Staff screens and patient page]
    Q -. models cannot be used .-> R[Rough estimate]
    R -.-> UI
```

**Stage 1** predicts how long each consultation will take.
It uses linear regression: a model that adds up the effect of each input, such as specialty and patient type.

**Stage 2** predicts how long a waiting patient will wait.
It uses the Stage 1 times of the people ahead, plus the state of the queue: emergencies, breaks, upcoming bookings and so on.
The model is a random forest: the average of many decision trees (chains of yes/no questions).

Stage 2 also gives a range. A method called quantile regression (here using the LightGBM library) predicts a low and a high value.
The range is then calibrated: adjusted on data the models did not learn from, so that it holds about 80% of actual waits.

**Rough estimate.** If the models do not know a doctor, or a prediction fails, that doctor's whole queue uses a simple rule.
It adds the time left in the current consultation to the average consultation time of each patient ahead.
The result is labelled as rough. If there is no average for the specialty, no estimate is shown.

The estimates are recalculated after each queue action and every minute.

## Results

MAE (mean absolute error) is the average number of minutes by which an estimate is wrong, so lower is better.
These are results on the *test* data: simulated days held back to score the models.

| What is measured | Result |
|---|---|
| Waiting time, simple queue rule (the *baseline*, the thing to beat): MAE | 28.6 minutes |
| Waiting time, Stage 2 random forest: MAE | 14.2 minutes |
| Consultation time, Stage 1 linear regression: MAE | 2.87 minutes |
| Consultation time, simple averages by specialty and patient type: MAE | 2.95 minutes |
| Actual waits that fall inside the calibrated 80% range | 81.2% |

How to read this:
- These are results on simulated data. They do not show how well it would work in a real hospital.
- The baseline is deliberately simple. It ignores emergencies, breaks and upcoming bookings.
- Stage 1 is only a little better than simple averages. The simulation has a lot of random variation that no model can predict.
- **Walk-in estimates are much less accurate than online ones.** The Stage 2 MAE is 22.2 minutes for walk-ins and 6.1 minutes for online patients.
- The ranges on screen are rounded to 5 minutes and are at least 10 minutes wide, so they hold more actual waits (88.9%).

## Technology used

- **Models:** Python 3.12, pandas, scikit-learn, LightGBM (XGBoost and CatBoost are used in the model comparison)
- **Server:** FastAPI, PostgreSQL, SQLAlchemy, Alembic
- **Screens:** React, TypeScript, Vite
- **Tests:** pytest, Vitest, Playwright

## Setup from a fresh clone (Windows PowerShell)

### 1. Requirements
- Python 3.12
- [uv](https://docs.astral.sh/uv/) (a Python package installer)
- Node.js 24.15 or newer in version 24 (version 22.22.2 or newer, or 26, also works)
- PostgreSQL (version 17 is what has been used)

### 2. Get the code and Python packages

```powershell
git clone https://github.com/binitashivva/WaitWise.git
cd WaitWise
uv venv --python 3.12 .venv
uv pip install --python .venv -r requirements.txt
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks the activation script, run `Set-ExecutionPolicy -Scope Process RemoteSigned` and try again. It applies only to the current window.

Run all later commands from the `WaitWise` folder with this environment active.

### 3. Create the database user and databases

Run this SQL in `psql` or pgAdmin as a PostgreSQL superuser. Choose your own password.

```sql
CREATE ROLE waitwise LOGIN PASSWORD 'choose-a-password';
CREATE DATABASE waitwise OWNER waitwise;
CREATE DATABASE waitwise_test OWNER waitwise;
```

### 4. Create your settings file

```powershell
Copy-Item .env.example .env
```

Fill in `.env`. Git ignores it. Never commit it.

| Variable | Meaning |
|---|---|
| `DB_HOST` | Computer that runs PostgreSQL, usually `localhost` |
| `DB_PORT` | PostgreSQL port, usually `5432` |
| `DB_USER` | The database user, `waitwise` |
| `DB_PASSWORD` | The password you chose above |
| `DB_NAME` | The app's database, `waitwise` |
| `TEST_DB_NAME` | The test and demo database, `waitwise_test`. **It gets erased.** |
| `PATIENT_LINK_SECRET` | Secret text that signs patient links, at least 32 characters |

To make a value for `PATIENT_LINK_SECRET`:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

### 5. Make the data and train the models

The data and models are not stored in Git. **The app and the demo cannot start until these steps are done.**

```powershell
python scripts/generate_synthetic_data.py
python scripts/validate_data.py
python scripts/train_final_stage1.py
python scripts/train_final_stage2.py
```

The Stage 1 script takes seconds. The Stage 2 script takes a few minutes.
Models are written to `artifacts/final/`.

### 6. Build the screens

```powershell
cd src/frontend
npm install
npm run build
cd ../..
```

### Optional: compare all six models

The steps above train only the two models already chosen. To repeat the comparison of six model types:

```powershell
python scripts/train_stage1.py        # about 15 minutes
python scripts/build_stage2_data.py
python scripts/train_stage2.py        # about 18 minutes
python scripts/evaluate_models.py
```

## Try the demo

> **Warning:** the demo ERASES the `waitwise_test` database each time it starts.
> Never run it at the same time as `pytest` or the browser tests.

```powershell
python scripts/run_demo.py
```

Open `http://127.0.0.1:8100/app/`. Made-up demo accounts, one per staff role, are printed when it starts.

The demo begins with a working day already in progress for doctor `D-CAR-01`, on a made-up date.
To see the patient page, sign in as reception, register a patient, copy the link and open it in a private window.
Press Ctrl+C to stop.

## Run the real app

This uses the `waitwise` database and today's date. The data in it should still be made up.

```powershell
python scripts/load_doctors.py             # creates the tables and adds 11 made-up doctors
python scripts/create_admin.py youradmin   # choose your own username; asks for a password of 12 characters or more
python scripts/run_server.py
```

Open `http://127.0.0.1:8000/app/` and sign in as the admin. The admin creates the other staff accounts.

## Tests

> **Warnings**
> - `pytest`, the browser tests and the demo all ERASE the `waitwise_test` database. **Never run any two of them at the same time.**
> - Database tests are skipped if `.env` or the database is missing. **Skipped does not mean passed.**
> - Some other tests are skipped if the data or models are missing. Read the skip reasons with `pytest -rs`.

```powershell
pytest -rs                        # Python tests
cd src/frontend
npm test                          # screen tests, no database needed
npx playwright install chromium   # browser tests: once on a new computer
npm run build                     # browser tests: needed first
npm run test:e2e                  # browser tests
cd ../..
```

## Project structure

| Folder | Contents |
|---|---|
| `configs/` | Settings for data, models, queue rules and the server |
| `scripts/` | Commands you run |
| `src/` | Python code: data, models, queue, prediction service and server |
| `src/frontend/` | Staff screens, patient page and their tests |
| `migrations/` | Database table definitions and changes |
| `tests/` | Python tests and the demo server |
| `docs/images/` | Screenshots used in this file |
| `data/` | Simulated data (generated, not in Git) |
| `artifacts/` | Trained models and results (generated, not in Git) |

## Limits and what is not built

- No WhatsApp or other notifications.
- No hosting. The server only listens on this computer.
- Made for one hospital only, with three specialties: Cardiology, Gynecology and Oncology.
- No real patient data, and no testing in a real hospital.
- No automatic check for the models becoming less accurate over time.
- Patients cannot book for themselves. Reception books for them.

## More detail

- [CLAUDE.md](CLAUDE.md): decisions, rules and notes on what is built
- [PROJECT_SPEC.md](PROJECT_SPEC.md): the original project specification and research references
