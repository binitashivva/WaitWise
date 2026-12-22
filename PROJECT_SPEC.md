# PROJECT_SPEC.md

## OPD Patient Waiting-Time Prediction Using Machine Learning

**Status:** Project specification for planning and implementation\
**Initial deployment scope:** One hospital; scalable architecture for
multiple hospitals later\
**Initial specialties:** Cardiology, Gynecology, Oncology\
**Delivery channels:** Patient-facing website/dashboard and WhatsApp
Business notifications\
**Data strategy:** Synthetic data for initial development; validate
later with anonymized hospital records\
**Important:** This is a planning specification. Items marked **TBD**
are not finalized and must not be silently assumed.

------------------------------------------------------------------------

## 1. Executive Summary

Build an OPD system that estimates each registered patient's approximate
waiting time until consultation begins and the likely consultation-start
window. The system uses two ML stages:

1.  **Consultation-time prediction (Stage 1):** predicts the duration of
    each consultation.
2.  **Waiting-time prediction (Stage 2):** uses Stage 1 predictions for
    patients ahead, together with queue state, doctor/schedule
    information and operational events, to predict the target patient's
    waiting time.

Predictions are recalculated when relevant queue or operational
conditions change. Patients receive an initial appointment confirmation
or walk-in estimate, followed by notifications only when the estimated
consultation-start time changes by **more than 10 minutes**. Dashboard
values may refresh independently of notifications.

The system is an operational planning aid, not a clinical
decision-support system. It does not diagnose, assess emergency
severity, or autonomously decide medical priority.

## 2. Problem, Goals and Scope

### 2.1 Problem

Conventional OPD token systems commonly show token number, queue
position or number of patients ahead, but patients may still not know
approximately when consultation will begin. Actual waiting time varies
with: - Queue position and queue composition. - New, follow-up and
report-review consultations. - Doctor-specific consultation patterns. -
Online appointment adherence and walk-ins. - Ongoing consultation and
its remaining duration. - Doctor availability, late arrival and schedule
changes. - Lunch breaks, ward rounds and other planned unavailability. -
Emergency cases and authorized queue overrides. - Cancellations,
no-shows and other queue events.

### 2.2 Objectives

-   Estimate patient waiting time until consultation begins.
-   Estimate an approximate consultation-start time/window.
-   Use doctor, specialty, patient/visit, queue, time and operational
    context.
-   Maintain separate queues and predictions for each doctor.
-   Recalculate estimates after meaningful operational changes.
-   Communicate appointment confirmations and material delays through
    the proposed website/WhatsApp channel.
-   Evaluate model performance against a transparent queue-based
    baseline.

### 2.3 In Scope

-   One hospital initially, with multiple doctors per specialty.
-   Initial specialties: Cardiology, Gynecology and Oncology.
-   Online appointments and same-day walk-ins.
-   Hospital staff-entered operational information.
-   Doctor-wise queues and department-level dashboard.
-   Two-stage ML prediction, queue-state management, event logging and
    notification logic.
-   Synthetic dataset generation and simulation before access to real
    hospital data.

### 2.4 Out of Scope / Non-goals

-   Diagnosis, treatment recommendations or clinical decision support.
-   Automated assessment of emergency severity.
-   Autonomous medical prioritization; emergency handling follows
    hospital policy and authorized staff/doctor decisions.
-   Patient-entered operational queue updates.
-   Guaranteed exact consultation times.
-   Automatic removal of no-show patients without staff confirmation.
-   Multi-hospital deployment in the initial version.
-   Treating predicted consultation duration as the only determinant of
    waiting time.

## 3. Users, Workflow and Functional Requirements

### 3.1 Roles and responsibilities

  -----------------------------------------------------------------------
  Role                                Responsibilities
  ----------------------------------- -----------------------------------
  Reception                           Register patients, enter
                                      appointment/walk-in details, update
                                      arrival status, record
                                      cancellations/no-show confirmation

  Nurse                               Update patient/consultation status,
                                      queue progress and operational
                                      changes

  Doctor                              Update consultation
                                      start/completion, emergency cases,
                                      availability and schedule
                                      interruptions

  System                              Maintain queue state,
                                      generate/recalculate predictions,
                                      log events and send eligible
                                      notifications

  Patient                             View appointment confirmation or
                                      estimated waiting time and patients
                                      ahead; no operational inputs
  -----------------------------------------------------------------------

All operational inputs originate from hospital administration/staff
(reception, nurse or doctor), not from patients.

### 3.2 Online appointment workflow

-   The booked appointment time is the **scheduled consultation time**.
-   Example: a 10:00 AM booking is confirmed as 10:00 AM; the patient is
    asked to reach the hospital **5--10 minutes before**.
-   Initial message is a scheduled appointment confirmation, not a
    prediction of booking-to-consultation waiting time.
-   Example message: "Your appointment is fixed at 10:00 AM. Please
    reach the hospital 5--10 minutes before."
-   If an emergency, doctor delay/unavailability or earlier queue causes
    a material delay, calculate and communicate the revised waiting
    estimate and reason when known.
-   An online patient who has not arrived by appointment time may be
    temporarily skipped according to hospital policy. On arrival, the
    queue is adjusted according to the configured policy.
-   Online patients are generally prioritized over walk-ins, subject to
    hospital-configured rules and authorized overrides.
-   **TBD:** Formal online-patient waiting-time target/reference
    definition and precise re-entry/priority policy.

### 3.3 Walk-in workflow

-   A walk-in is registered by reception and assigned to a doctor's
    queue.
-   Initial waiting-time prediction begins immediately after
    registration/queue entry.
-   The system displays estimated waiting duration/window and number of
    patients ahead.
-   Recalculate after relevant queue events.

### 3.4 Queue display and patient communication

-   Show **number of patients ahead**, not only token number.
-   Example: at 12:00 PM, display "1 patient ahead."
-   Example scenario: if 10 patients are ahead (including the ongoing
    consultation as defined by the display policy), predicted wait may
    be approximately 130--140 minutes. The patient can plan to return/be
    ready around 10--15 minutes before the estimated consultation.
-   Do not promise an exact start time. Display a range/window.
-   Prediction range example: **35--45 minutes**.
-   **TBD:** Whether an ongoing consultation is included in the
    displayed "patients ahead" count.
-   **TBD:** Exact rule for converting model output into a displayed
    range and consultation-start window.

### 3.5 Notification threshold and update behaviour

-   Hybrid update strategy: event-based recalculation plus periodic
    refresh.
-   Recalculate affected predictions after relevant events; dashboard
    updates independently.
-   Notify a patient only when the estimated consultation-start time
    changes by **more than 10 minutes**.
-   A change of exactly 10 minutes does **not** trigger a notification;
    a change greater than 10 minutes does.
-   Avoid notification for minor drift (e.g., a 2--3 minute late
    completion).
-   Initial online message confirms scheduled time and arrival
    instruction. Initial walk-in message contains the estimate after
    registration.
-   **TBD:** Periodic refresh interval, notification provider and
    delivery-failure/retry policy.

### 3.6 Queue and operational rules

-   Each doctor has a separate queue; dashboard may aggregate at
    department level.
-   Walk-in order follows registration time and configured hospital
    priority policy.
-   Online appointments generally receive priority over walk-ins,
    subject to configured policy.
-   A late online patient may be temporarily skipped; after arrival,
    staff/policy determines queue placement.
-   Emergency cases are inserted/handled according to hospital policy
    and authorized doctor override. The system records the event and
    recalculates; it does not judge severity.
-   Doctor unavailable/late: recalculate from revised availability,
    queue and schedule; do not apply only a fixed delay.
-   Doctor finishes early: immediately recalculate affected patients.
-   Cancellation: requires authorized staff confirmation.
-   No-show: flag after configured grace period; staff must confirm
    before removal.
-   Include planned lunch breaks and ward rounds in prediction context.
-   Consultation type may be New, Follow-up or Report review if reliably
    recorded.
-   **TBD:** Exact queue-priority policy, online grace period, no-show
    grace period and policy for re-entry after late arrival.

### 3.7 Auditability

For every queue-affecting event, record: - Event type and timestamp. -
Staff/source role and actor identifier. - Doctor and affected visit. -
Prior and updated queue details. - Prior and updated predictions, where
applicable.

Store prediction history to compare predicted and actual waiting times.

## 4. System and ML Architecture

### 4.1 High-level flow

`Hospital staff / hospital records → data ingestion → validation & preprocessing → feature engineering → Stage 1 consultation-time model → predicted service times for patients ahead → queue-state / schedule context → Stage 2 waiting-time model → prediction range & start-time window → dashboard / WhatsApp`

Queue events trigger recalculation. Periodic refresh supplements
event-based updates.

### 4.2 Two-stage prediction design

#### Stage 1 --- Consultation-time prediction

-   **Purpose:** Estimate the duration of an individual consultation.
-   **Target:**
    `actual_consultation_time = consultation_end_time - consultation_start_time`
    (minutes).
-   Inputs must be available before consultation starts.
-   Candidate inputs: patient type, appointment type, doctor ID,
    specialization, temporal features and reason for visit only if
    reliably available and privacy-preserving.
-   This stage is informed by prior service-time prediction research; it
    is a supporting component, not the project's primary novelty.

#### Stage 2 --- Waiting-time prediction

-   **Purpose:** Estimate how long the target patient will wait until
    consultation starts.
-   **Target:** Actual waiting duration from the defined
    prediction/queue-entry reference timestamp until actual consultation
    start. The target must be defined separately for walk-ins and online
    appointments before training.
-   Inputs include Stage 1 predicted consultation times for each patient
    ahead plus target patient, queue, ongoing consultation, doctor,
    schedule and operational context.
-   The model must account for queue order, appointment/walk-in status,
    emergencies, availability, breaks, ward rounds and other events.
-   Outputs: approximate waiting-time range and estimated
    consultation-start window.

**Leakage rule:** Train Stage 2 using out-of-sample or time-ordered
Stage 1 predictions. Do **not** use actual future consultation durations
of patients ahead as Stage 2 input. At inference, use Stage 1
predictions generated from information available at that time.

### 4.3 Model strategy

Use **one global model across all doctors**, with doctor-specific and
specialty features. Predictions are calculated independently for each
doctor's queue; separate queues do not imply separate trained models.

Candidate models to evaluate:

  -----------------------------------------------------------------------
  Stage                               Candidate models
  ----------------------------------- -----------------------------------
  Stage 1                             Linear Regression baseline; Random
                                      Forest; XGBoost; LightGBM;
                                      CatBoost; Neural Network/MLP as an
                                      experimental candidate

  Stage 2                             Linear Regression baseline; Random
                                      Forest; XGBoost; LightGBM;
                                      CatBoost; Neural Network/MLP as an
                                      experimental candidate

  Prediction intervals                Quantile regression / quantile
                                      boosting candidates; exact method
                                      **TBD**
  -----------------------------------------------------------------------

Do not assume a candidate is best before evaluation. The base paper
compared Linear Regression, Elastic Net, SVM, Random Forest, LightGBM,
XGBoost, MLP, TabNet and FT-Transformer; LightGBM performed best in that
paper's case study. This does not establish LightGBM as the winner for
this project.

### 4.4 Evaluation

-   **Primary metric:** MAE (minutes).
-   **Secondary metric:** RMSE.
-   **Optional metric:** R².
-   Evaluate against a transparent queue-based baseline.
-   Report overall and specialty-wise performance; inspect
    doctor/session and chronological generalization.
-   Evaluate Stage 1 consultation-duration error and Stage 2
    waiting-time error separately.
-   **TBD:** Final metric set and acceptance thresholds; whether to
    include MAPE from the initial review proposal.
-   Train/validation/test proportions: **70/15/15**, confirmed
    2026-12-22 and applied by whole working day, earliest days first.
-   Use chronological/time-aware splitting. Repeated snapshots for the
    same visit must not leak across train/validation/test partitions.
-   Evaluate on later time periods where possible.

### 4.5 Confidence, cold start and fallback

-   Maintain internal confidence category: High / Medium / Low; patients
    see the waiting-time range, not the internal category.
-   If required model inputs/history are insufficient, use a clearly
    labelled rule-based fallback estimate, not a misleading ML label.
-   New doctor cold-start: a **21-day** initial observation period was
    discussed, together with sufficient representative records. Exact
    sample-count/readiness criteria are **TBD**.
-   **TBD:** Confidence calculation, fallback formula and minimum data
    sufficiency thresholds.

### 4.6 Model lifecycle

-   Retrain periodically, when sufficient new data accumulates, or when
    monitored accuracy deteriorates.
-   Evaluate a candidate model before deployment; do not automatically
    replace the production model without evaluation.
-   Preserve model version, training window, feature schema and
    evaluation results.
-   **TBD:** Retraining cadence, drift thresholds and
    deployment/rollback procedure.

## 5. References and Literature Basis

### 5.1 Main base paper

**Shin et al. \[verify complete author list\]. (2024).
"Dissatisfaction-considered waiting time prediction for outpatients with
interpretable machine learning." *Health Care Management Science*, 27,
370--390. Published June 1, 2024. DOI: \[Verify citation details\].**

-   Main/base paper for the waiting-time prediction problem.
-   Uses hospital information-system event logs: registration, queue
    entry, call for consultation and consultation completion.
-   Defines waiting time as consultation start (`T2`) minus queue entry
    (`T1`); consultation time as consultation end (`T3`) minus
    consultation start (`T2`).
-   Study: one hospital, endocrinology metabolism and neurosurgery
    departments, Jan--Sep 2020.
-   Dataset description reports 7,709 outpatients; tables report 11,563
    instances overall and 8,970 training + 2,250 test after filtering.
    Verify counts against the paper before quoting.
-   Feature groups:
    -   Queue: queue length, return outpatient ratio, newly visiting
        outpatient ratio, first-time outpatient ratio, department
        first-time outpatient ratio.
    -   Patient: appointment status.
    -   Time: smooth flow time zone.
    -   Physician: average consultation time during previous τ minutes;
        number of patients consulted in previous τ minutes.
-   `τ = 60 minutes`.
-   Algorithms: Linear Regression, Elastic Net, SVM, Random Forest,
    LightGBM, XGBoost, MLP, TabNet and FT-Transformer.
-   LightGBM performed best in that paper's case study.
-   Uses SHAP for interpretability and asymmetric loss to discourage
    underestimation.
-   Project adopts its queue/patient/time/physician feature framing,
    operational event-log concept, LightGBM as a candidate and
    interpretability concepts.
-   Project extends the approach with two-stage consultation-time →
    waiting-time prediction, doctor-wise queues, three specialties,
    online/walk-in workflows, dynamic queue events, staff-driven
    operations and patient notifications.
-   Do not claim these extensions are novel without a broader literature
    review.

**Source file:** `s10729-024-09676-5.pdf` (provided in the
conversation). Cite as `fileciteturn1file0` in ChatGPT responses when
discussing the paper.

### 5.2 Supporting papers

These support specific components; they are **not** the main base paper.

1.  **Golmohammadi, D., Zhao, L., & Dreyfus, D. (2023).** "Using machine
    learning techniques to reduce uncertainty for outpatient appointment
    scheduling practices in outpatient clinics." *Omega*, 120, 102907.
    DOI: 10.1016/j.omega.2023.102907.\
    Link:
    https://www.sciencedirect.com/science/article/pii/S0305048323000713
    -   Neural Networks, GLM, Linear Regression and SVR; NN best
        reported.
    -   Patient type and reason for visit are important service-time
        characteristics.
    -   Supports Stage 1 consultation-time prediction.
2.  **Li, X. et al. (2023).** "Prediction of outpatient waiting time:
    using machine learning in a tertiary children's hospital."
    *Translational Pediatrics*, 12(11), 2030--2043. DOI:
    10.21037/tp-23-58.\
    Link: https://pmc.ncbi.nlm.nih.gov/articles/PMC10730972/
    -   LR, RF, GBDT and KNN; RF best in one department category and
        GBDT best in three.
    -   Supports Stage 2 and specialty-wise model evaluation.
    -   **\[Verify complete author list\].**
3.  **\[Authors: Verify citation details\]. (2022).** "Machine Learning
    for Prediction of Wait Times in Outpatient Clinic." *Procedia
    Computer Science*, 215, 230--239. DOI: 10.1016/j.procs.2022.12.026.\
    Link:
    https://www.sciencedirect.com/science/article/pii/S187705092202097X
    -   Random Forest and XGBoost.
    -   Features reported include gender, day/month/time, consultation
        start, vitals, laboratory, pharmacy, repeated arrival,
        consultation session and weather.
    -   Some features may not suit this project; select only
        operationally available, justified and privacy-preserving
        features.
4.  **\[Authors: Verify citation details\]. (2024).** "Prediction of
    Consultation Wait Time in Outpatient Clinic: An Approach using
    Neural Network with Optimized Feature Selection." *Procedia Computer
    Science*, 233, 129--137. DOI: 10.1016/j.procs.2024.03.202.\
    Link:
    https://www.sciencedirect.com/science/article/pii/S1877050924005611
    -   MLP with feature selection.
    -   Visit time, consultation start and vitals examination were
        reported as significant.
    -   Supports neural-network comparison and feature-selection
        investigation.
5.  **\[Authors: Verify citation details\]. (2024).** "An Adaptive
    Decision Support System for Outpatient Appointment Scheduling with
    Heterogeneous Service Times." *Scientific Reports*, 14, 27731.\
    Link: https://www.nature.com/articles/s41598-024-77873-x
    -   Supports variable service durations and adaptive appointment
        scheduling.
6.  **\[Authors: Verify citation details\]. (2023).** "Patient waiting
    time analysis in a multi-specialty ophthalmic outpatient clinic
    using data analysis and discrete event simulation." *International
    Journal of Simulation and Process Modelling*, 20(1), 10--20. DOI:
    10.1504/IJSPM.2023.134520.\
    Link: https://www.inderscience.com/info/e_inarticle.php?artid=134520
    -   Uses EHR data, linear regression and discrete-event simulation;
        considers pre- and post-consultation durations.
    -   Supports operational workflow modelling and synthetic-data
        simulation.

### 5.3 Additional literature references carried from the initial review

Retain these references as part of the literature set; verify metadata
before formal publication/submission.

1.  Rohleder, T. R. and Klassen, K. J. (2000). "Using client-variance
    information to improve dynamic appointment scheduling performance."
    *Computers & Operations Research*, 28(3), 293--302. DOI:
    10.1016/S0305-0483(99)00040-7.
2.  Cayirli, T. and Veral, E. (2003). "Outpatient scheduling in health
    care: A review of literature." *Production and Operations
    Management*, 12(4), 519--549. DOI:
    10.1111/j.1937-5956.2003.tb00218.x.
3.  Cayirli, T., Veral, E. and Rosen, H. (2006). "Designing appointment
    scheduling systems for ambulatory care services." *Health Care
    Management Science*, 9(1), 47--58. DOI: 10.1007/s10729-006-6279-5.
4.  Gupta, D. and Denton, B. (2008). "Appointment scheduling in health
    care: Challenges and opportunities." *IIE Transactions*, 40(9),
    800--819. DOI: 10.1080/07408170802165880.
5.  Golmohammadi, D. (2021). "A decision-making tool based on historical
    data for service time prediction in outpatient scheduling."
    *International Journal of Medical Informatics*, 156, 104591. DOI:
    10.1016/j.ijmedinf.2021.104591.
6.  Srinivas, S. and Salah, H. (2021). "Consultation length and no-show
    prediction for improving appointment scheduling efficiency at a
    cardiology clinic: A data analytics approach." *International
    Journal of Medical Informatics*, 145, 104290. DOI:
    10.1016/j.ijmedinf.2020.104290.
7.  Joseph, J. et al. (2022). "Machine learning for prediction of wait
    times in outpatient clinic." *Procedia Computer Science*, 215,
    230--239. DOI: 10.1016/j.procs.2022.12.026.
8.  Babayoff, O. et al. (2023). "Improving hospital outpatient clinics
    appointment schedules by prediction models." *Journal of Medical
    Systems*, 47(1), 5. **\[Verify DOI and complete citation
    details\].**
9.  Li, X. et al. (2023). "Prediction of outpatient waiting time: using
    machine learning in a tertiary children's hospital." *Translational
    Pediatrics*, 12(11), 2030--2043. DOI: 10.21037/tp-23-58.
10. Joseph, J. et al. (2024). "Prediction of Consultation Wait Time in
    Outpatient Clinic: An Approach using Neural Network with Optimized
    Feature Selection." *Procedia Computer Science*, 233, 129--137. DOI:
    10.1016/j.procs.2024.03.202. **\[Verify author details; confirm
    whether this is the same Joseph et al. paper listed above or a
    distinct author group\].**
11. Shin et al. (2024). "Dissatisfaction-considered waiting time
    prediction for outpatients with interpretable machine learning."
    *Health Care Management Science*, 27, 370--390. **\[Verify complete
    author list and DOI\].**

**Citation integrity:** Do not invent missing authors, DOI values or
bibliographic details. Keep all `[Verify citation details]` markers
until checked against publisher/official records.

### 5.4 Public data sources considered

These are candidate sources only; inspect actual files, schema,
provenance, licence and privacy conditions before use.

-   **Hangu outpatient dataset:**
    https://github.com/fenghaolin/HanguData\
    Previously discussed as approximately 6,637 outpatient consultation
    records; possible consultation start/duration/visit/time features.
    Dataset paper citation details **TBD**.
-   **OPD Wait-Time Analysis repository:**
    https://github.com/kavyareddy-96/Hospital-OPD-Wait--Time-Analysis\
    Previously discussed as approximately 2,549 records; candidate
    fields include department, doctor, patient check-in, doctor-entry
    time, consultation duration and waiting time. Verify actual file,
    row count, source, licence and schema.
-   No complete public dataset has yet been confirmed. Initial
    development will use synthetic data with specialty volumes and
    consultation patterns that reflect realistic differences while
    retaining sufficient samples per specialty.

## 6. Data and Synthetic Dataset Specification

### 6.1 Data acquisition and principles

-   Initial dataset: synthetic, generated in Python.
-   Later: anonymized hospital operational records, subject to
    authorization and privacy requirements.
-   Simulate realistic differences in patient volume and consultation
    patterns across Cardiology, Gynecology and Oncology; ensure
    sufficient records per specialty.
-   Do not generate or store direct patient identifiers or unnecessary
    clinical details.
-   Use stable synthetic IDs for joins; IDs are not model features.
-   Keep event timestamps and prediction snapshots so historical queue
    states can be reconstructed.
-   **TBD:** Total synthetic visit count, specialty volume proportions,
    per-doctor counts, missing-value rates, emergency frequency and
    exact service-time distributions.

### 6.2 Dataset files

Use five related CSV files rather than one denormalized flat file.

#### A. `patient_visits.csv` --- one row per OPD visit

  -----------------------------------------------------------------------
  Field                               Meaning
  ----------------------------------- -----------------------------------
  `patient_id`                        Anonymous synthetic patient
                                      identifier

  `visit_id`                          Unique visit identifier

  `patient_type`                      New / Follow-up / Report review

  `appointment_type`                  Online / Walk-in

  `specialization`                    Cardiology / Gynecology / Oncology

  `doctor_id`                         Assigned doctor

  `appointment_date`                  Appointment date

  `appointment_time`                  Scheduled time, where applicable

  `registration_time`                 Registration timestamp

  `queue_entry_time`                  Time the visit entered the relevant
                                      queue

  `arrival_time`                      Patient arrival timestamp

  `arrival_status`                    Arrival state

  `visit_status`                      Registered / Waiting / In
                                      consultation / Completed /
                                      Cancelled / No-show, as applicable
  -----------------------------------------------------------------------

#### B. `consultation_records.csv` --- one row per completed consultation; Stage 1 training

  Field                        Meaning
  ---------------------------- -------------------------------------
  `consultation_id`            Unique consultation identifier
  `visit_id`                   Related visit
  `doctor_id`                  Doctor
  `specialization`             Specialty
  `patient_type`               New / Follow-up / Report review
  `appointment_type`           Online / Walk-in
  `appointment_time`           Scheduled time, where applicable
  `consultation_start_time`    Actual consultation start
  `consultation_end_time`      Actual consultation end
  `day_of_week`                Derived temporal feature
  `time_of_day`                Derived temporal feature
  `actual_consultation_time`   Target: end minus start, in minutes

`reason_for_visit` may be included only if reliably recorded,
privacy-preserving and available before consultation.

#### C. `doctor_schedules.csv` --- one row per doctor/day

  -----------------------------------------------------------------------
  Field                               Meaning
  ----------------------------------- -----------------------------------
  `doctor_id`                         Doctor

  `specialization`                    Specialty

  `working_date`                      Date

  `shift_start_time`                  Shift start

  `shift_end_time`                    Shift end

  `lunch_start_time`                  Lunch start

  `lunch_end_time`                    Lunch end

  `ward_round_start`                  Ward-round start

  `ward_round_end`                    Ward-round end

  `availability_status`               Available / Unavailable / other
                                      configured state

  `availability_changed_at`           Availability-change timestamp
  -----------------------------------------------------------------------

A separate schedule-event table may be introduced later if multiple
breaks/rounds per day must be represented. **TBD.**

#### D. `queue_events.csv` --- one row per queue-affecting event

  -----------------------------------------------------------------------
  Field                               Meaning
  ----------------------------------- -----------------------------------
  `event_id`                          Unique event

  `doctor_id`                         Affected doctor's queue

  `event_timestamp`                   Event timestamp

  `event_type`                        Consultation completed, emergency,
                                      new registration, cancellation,
                                      doctor unavailable, etc.

  `affected_visit_id`                 Related visit, where applicable

  `queue_position`                    Position at event time

  `patients_ahead`                    Number ahead at event time

  `doctor_status`                     Doctor state

  `event_source`                      Reception / Nurse / Doctor / System
  -----------------------------------------------------------------------

#### E. `waiting_time_training.csv` --- one row per prediction snapshot

Multiple snapshots per visit are allowed. Each row represents only
information available at that prediction timestamp.

  -----------------------------------------------------------------------
  Field                               Meaning
  ----------------------------------- -----------------------------------
  `prediction_id`                     Unique snapshot/prediction
                                      identifier

  `visit_id`                          Target visit

  `doctor_id`                         Doctor

  `specialization`                    Specialty

  `prediction_timestamp`              Snapshot time

  `appointment_type`                  Online / Walk-in

  `patient_type`                      New / Follow-up / Report review

  `scheduled_appointment_time`        Scheduled time, where applicable

  `queue_entry_time`                  Queue-entry timestamp

  `patients_ahead`                    Number of patients ahead

  `new_patient_count_ahead`           New patients ahead

  `followup_count_ahead`              Follow-up patients ahead

  `report_review_count_ahead`         Report-review patients ahead

  `predicted_service_time_ahead`      Aggregate Stage 1 predicted
                                      consultation time for patients
                                      ahead

  `current_patient_remaining_time`    Remaining time for ongoing
                                      consultation, if any

  `doctor_recent_avg_service_time`    Recent doctor average service
                                      duration

  `doctor_recent_patient_count`       Patients consulted in the recent
                                      window

  `doctor_availability`               Current doctor availability

  `break_time_remaining`              Time until/remaining in scheduled
                                      break, as defined

  `emergency_queue_count`             Emergency-related queue count

  `actual_waiting_time`               Stage 2 target, under the finalized
                                      reference definition

  `actual_consultation_start`         Actual consultation start timestamp
  -----------------------------------------------------------------------

### 6.3 Feature groups

**Stage 1 features (known before consultation starts):** - Patient type
and appointment type. - Doctor ID and specialization. -
Appointment/visit temporal features: day of week, time of day,
appointment time where applicable. - Reason for visit only if reliably
available and privacy-preserving. - Additional operationally available
patient/visit attributes: **TBD**.

**Stage 2 features (known at prediction timestamp):** - Target patient's
visit/appointment type and scheduled time. - Doctor ID, specialization
and doctor-specific recent service metrics. - Queue position and number
of patients ahead. - Counts of New / Follow-up / Report review patients
ahead. - Stage 1 predicted consultation durations for patients ahead. -
Remaining time of the currently ongoing consultation. - Doctor recent
average service time and recent patient count; the base paper used a
previous-`τ` window with `τ = 60 minutes`. - Doctor availability,
lunch/break and ward-round context. - Emergency queue count and
authorized queue changes. - Other event/queue state available at the
snapshot: **TBD**.

Do not include identifiers (`patient_id`, `visit_id`, `consultation_id`,
`prediction_id`, `event_id`) as model features.

### 6.4 Target definitions

-   Stage 1:
    `actual_consultation_time = consultation_end_time - consultation_start_time`.
-   Stage 2: actual time from the finalized prediction/queue-entry
    reference to actual consultation start.
-   Walk-in initial prediction starts at registration/queue entry.
-   Online booking confirmation initially communicates the scheduled
    appointment time; it is not a booking-to-consultation wait estimate.
-   **TBD:** Formal Stage 2 target/reference for online appointments,
    and how revised delay estimates are labelled in training data.

### 6.5 Data quality, missing values and leakage controls

-   Validate timestamp order, valid visit/doctor relationships, allowed
    category values and non-negative durations.
-   Handle missing values explicitly; document imputation and
    missingness indicators where appropriate.
-   Avoid features that would not be known at the prediction timestamp.
-   Do not use future events, actual consultation end times or actual
    future service durations as Stage 2 inputs.
-   Use out-of-fold or time-ordered Stage 1 predictions when
    constructing Stage 2 training data.
-   Keep repeated snapshots from the same visit within a single data
    partition to prevent leakage.
-   Use chronological/time-aware train/validation/test splits; the
    70/15/15 proportions are confirmed (2026-12-22).
-   Keep a reproducible synthetic-data seed and generation
    configuration.
-   **TBD:** Missing-value rates, outlier policy, minimum sample count,
    final split proportions and data-quality thresholds.

### 6.6 Synthetic data generation constraints

Generate data with: - Different specialty-specific patient volumes and
consultation-duration distributions. - Multiple doctors per specialty
and doctor-specific variation. - Online appointments and walk-ins. -
New, Follow-up and Report review visit types. - Appointment adherence,
late arrivals, no-shows and cancellations. - Ongoing consultations and
variable consultation durations. - Lunch breaks, ward rounds, doctor
unavailability and late starts. - Emergency interruptions and authorized
queue changes. - Timestamped queue events and repeated prediction
snapshots. - Realistic noise and overlap; avoid perfectly deterministic
rules that make the ML task trivial.

**TBD:** Exact specialty distributions, doctor counts, patient volumes,
event frequencies, noise parameters and duration bounds.

## 7. Implementation Blueprint for Claude Code

### 7.1 Proposed repository structure

``` text
project-root/
├── README.md
├── PROJECT_SPEC.md
├── requirements.txt
├── .env.example
├── configs/
│   ├── data_config.yaml
│   ├── model_config.yaml
│   └── app_config.yaml
├── data/
│   ├── raw/
│   ├── synthetic/
│   └── processed/
├── scripts/
│   ├── generate_synthetic_data.py
│   ├── validate_data.py
│   ├── train_stage1.py
│   ├── train_stage2.py
│   ├── evaluate_models.py
│   └── run_simulation.py
├── src/
│   ├── data/
│   │   ├── generator.py
│   │   ├── validation.py
│   │   └── preprocessing.py
│   ├── features/
│   │   ├── stage1_features.py
│   │   └── stage2_features.py
│   ├── models/
│   │   ├── stage1/
│   │   └── stage2/
│   ├── evaluation/
│   │   ├── metrics.py
│   │   └── reports.py
│   ├── queue/
│   │   ├── queue_manager.py
│   │   ├── event_processor.py
│   │   └── scheduler.py
│   ├── notifications/
│   │   ├── message_builder.py
│   │   └── notification_service.py
│   ├── services/
│   │   ├── prediction_service.py
│   │   └── model_registry.py
│   ├── backend/
│   │   ├── app.py
│   │   ├── routes/
│   │   └── schemas/
│   └── frontend/
├── artifacts/
│   ├── models/
│   └── evaluation/
├── tests/
│   ├── test_data.py
│   ├── test_stage1.py
│   ├── test_stage2.py
│   ├── test_queue.py
│   └── test_notifications.py
└── docs/
    ├── architecture.md
    └── data_dictionary.md
```

This is the proposed structure; framework-specific files may be added
after the stack is selected. Do not collapse the two model stages or the
queue/event modules.

### 7.2 Core module responsibilities

  -----------------------------------------------------------------------
  Module                              Responsibility
  ----------------------------------- -----------------------------------
  Data generator                      Generate linked synthetic visits,
                                      consultation records, schedules,
                                      queue events and prediction
                                      snapshots

  Validation/preprocessing            Validate schema, timestamps,
                                      categories, missing values and
                                      derived durations

  Stage 1 features/model              Build pre-consultation features and
                                      predict individual consultation
                                      duration

  Stage 2 features/model              Reconstruct queue snapshot and
                                      predict target waiting time from
                                      Stage 1 predictions and operational
                                      context

  Queue manager                       Maintain separate doctor-wise
                                      queues and configured priority
                                      rules

  Event processor                     Apply staff-entered events and
                                      trigger affected prediction
                                      recalculation

  Scheduler                           Account for shifts, lunch, ward
                                      rounds and doctor availability

  Prediction service                  Run both stages, produce waiting
                                      range/start window and fallback
                                      when needed

  Notification service                Apply \>10-minute threshold and
                                      send permitted messages

  Dashboard/API                       Expose role-based operations,
                                      queues, patient estimates and audit
                                      history

  Model registry                      Track model versions, training
                                      windows and evaluation results
  -----------------------------------------------------------------------

### 7.3 Proposed API surface

Endpoint names are proposed contracts; request/response schemas and
authentication details are **TBD**.

  Area             Proposed endpoints
  ---------------- ---------------------
  Authentication   `/auth/...`
  Patients         `/patients/...`
  Appointments     `/appointments/...`
  Doctors          `/doctors/...`
  Queues           `/queues/...`
  Queue events     `/events/...`
  Predictions      `/predictions/...`
  Dashboards       `/dashboard/...`

Required operations include staff registration/update, appointment and
walk-in creation, arrival/status changes, consultation start/completion,
doctor availability/schedule updates, emergency/queue events, queue
retrieval, prediction retrieval/recalculation and audit-history
retrieval.

### 7.4 Dependencies

Proposed Python packages: - `numpy` - `pandas` - `scikit-learn` -
`xgboost` - `lightgbm` - `catboost` - `matplotlib` - `seaborn` -
`joblib` - `pyyaml` - `pydantic` - `pytest`

Exact versions and backend/frontend frameworks are **TBD**. Do not
assume a framework or database until selected.

### 7.5 Build order

1.  Finalize workflow, queue rules, timestamp references and target
    definitions.
2.  Finalize schema and configuration files.
3.  Generate linked synthetic datasets and validate them.
4.  Implement transparent queue-based baseline.
5.  Train/evaluate Stage 1 consultation-time candidates.
6.  Generate time-ordered/out-of-sample Stage 1 predictions for Stage 2
    training.
7.  Build Stage 2 waiting-time features, train/evaluate candidates and
    prediction ranges.
8.  Implement doctor-wise queue manager, schedule logic and event
    processor.
9.  Integrate prediction service and event-triggered/periodic
    recalculation.
10. Implement staff roles, dashboard/API and patient display.
11. Implement notification threshold and WhatsApp integration after
    provider selection.
12. Add tests, evaluation reports, audit trail and deployment
    documentation.

### 7.6 Commands

The following are proposed command entry points; exact CLI arguments are
**TBD**.

``` bash
python scripts/generate_synthetic_data.py
python scripts/validate_data.py
python scripts/train_stage1.py
python scripts/train_stage2.py
python scripts/evaluate_models.py
python scripts/run_simulation.py
pytest
```

### 7.7 Required implementation constraints

-   Keep Stage 1 and Stage 2 separate.
-   Use one global model per stage across doctors, with doctor/specialty
    context; maintain separate doctor-wise queues.
-   No target leakage or future information in either stage.
-   Stage 2 training must consume out-of-sample/time-ordered Stage 1
    predictions.
-   Reconstruct each prediction from data available at its timestamp.
-   Queue and priority decisions follow configured hospital policy and
    authorized staff actions.
-   Do not autonomously assess emergency severity or make clinical
    priority decisions.
-   Do not remove no-shows automatically without staff confirmation.
-   Do not accept patient-entered queue-operation changes.
-   Dashboard recalculation and patient notification are separate: only
    notify for a consultation-start estimate shift **greater than 10
    minutes**.
-   Display ranges/windows; never guarantee exact consultation time.
-   Log operational events and prediction history.
-   Use synthetic/de-identified data; minimize personal data.
-   Provide a clearly labelled fallback when ML inputs/history are
    insufficient.

### 7.8 Open decisions / TBD register

  -----------------------------------------------------------------------
  Topic                               Current status
  ----------------------------------- -----------------------------------
  Project name                        Not finalized

  Hospital and doctor count           One hospital initially; exact count
                                      TBD

  Specialty volumes                   Realistic differences with
                                      sufficient samples; exact
                                      proportions TBD

  Synthetic visit count               TBD

  Service-time distributions and      TBD
  bounds                              

  Missing-value rates and outlier     TBD
  policy                              

  Emergency/no-show/cancellation      TBD
  frequencies                         

  Appointment and walk-in priority    General policy established; exact
  policy                              rules TBD

  Online grace period and             TBD
  late-arrival re-entry               

  Whether ongoing consultation counts TBD
  as "patients ahead"                 

  Online Stage 2 target/reference     TBD
  timestamp                           

  Prediction range/interval method    Quantile regression/boosting
                                      candidates; final method TBD

  Train/validation/test proportions   70/15/15 confirmed (2026-12-22)

  Minimum cold-start records          21-day observation discussed;
                                      sample threshold TBD

  Confidence method                   High/Medium/Low categories
                                      proposed; calculation TBD

  Rule-based fallback formula         TBD

  Periodic refresh interval           TBD

  Notification provider and retries   WhatsApp Business intended;
                                      provider/details TBD

  Backend/frontend framework          TBD

  Database and hosting/deployment     TBD

  API request/response schemas and    TBD
  auth                                

  Model retraining cadence/drift      TBD
  thresholds                          

  Evaluation acceptance thresholds    MAE primary, RMSE secondary, R²
  and final metrics                   optional; thresholds TBD

  Full citation metadata              Verify all
                                      `[Verify citation details]` markers
  -----------------------------------------------------------------------

------------------------------------------------------------------------

## 8. Key Definitions

  -----------------------------------------------------------------------
  Term                                Definition
  ----------------------------------- -----------------------------------
  Consultation/service time           Actual duration from consultation
                                      start to consultation end

  Waiting time                        Time from the finalized prediction
                                      reference (walk-in queue entry;
                                      online definition TBD) until
                                      consultation begins

  Patients ahead                      Number of patients positioned
                                      before the target patient under the
                                      active queue policy

  Prediction snapshot                 Queue and operational state
                                      captured at a particular prediction
                                      timestamp

  Dynamic update                      Recalculation after a relevant
                                      event or periodic refresh

  No-show                             Appointment patient not arrived
                                      within configured grace period;
                                      staff confirmation required before
                                      removal

  Emergency event                     Authorized staff/doctor-reported
                                      event that changes queue order or
                                      doctor availability
  -----------------------------------------------------------------------

## 9. Core Design Principles

1.  Predict waiting time, not merely queue position.
2.  Consultation duration is an input to waiting-time prediction, not a
    synonym for waiting time.
3.  Use one global model across doctors while maintaining independent
    doctor-wise queues.
4.  Recalculate from current queue and schedule state after relevant
    operational events.
5.  Keep staff in control of operational and priority decisions.
6.  Prevent data leakage and preserve prediction-time information
    boundaries.
7.  Display approximate ranges and avoid exact-time guarantees.
8.  Preserve auditability, privacy and clear fallback behaviour.
