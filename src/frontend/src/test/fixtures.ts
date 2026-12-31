import type { Doctor, Identity, Predictions, PredictionRow, QueueView } from "../api/types";

export const IDENTITY_RECEPTION: Identity = {
  username: "test-reception",
  role: "Reception",
  doctor_id: null,
  csrf_token: "csrf-1",
  today: "2026-12-29",
};

export const IDENTITY_NURSE: Identity = {
  ...IDENTITY_RECEPTION,
  username: "test-nurse",
  role: "Nurse",
};

export const IDENTITY_DOCTOR: Identity = {
  username: "test-doctor",
  role: "Doctor",
  doctor_id: "D-CAR-01",
  csrf_token: "csrf-2",
  today: "2026-12-29",
};

export const IDENTITY_ADMIN: Identity = {
  ...IDENTITY_RECEPTION,
  username: "test-admin",
  role: "Admin",
};

export const DOCTORS: Doctor[] = [
  { doctor_id: "D-CAR-01", specialization: "Cardiology", active: true },
  { doctor_id: "D-GYN-01", specialization: "Gynecology", active: true },
];

export const EMPTY_QUEUE: QueueView = {
  doctor_id: "D-CAR-01",
  date: "2026-12-29",
  working: true,
  doctor_active: true,
  doctor_status: "Available",
  current_visit_id: null,
  next_visit_id: null,
  next_due: null,
  emergencies_pending: 0,
  on_emergency: false,
  visits: [],
  today: "2026-12-29",
  last_bookable_day: "2027-01-12",
};

export const QUEUE_WITH_PATIENTS: QueueView = {
  ...EMPTY_QUEUE,
  next_visit_id: "V-1",
  visits: [
    {
      visit_id: "V-1",
      token_number: 1,
      patient_type: "New",
      appointment_type: "Walk-in",
      booked_time: null,
      arrived_at: "2026-12-29T09:05:00",
      status: "waiting",
      no_show_flagged: false,
      patients_ahead: 0,
    },
    {
      visit_id: "V-2",
      token_number: 2,
      patient_type: "Follow-up",
      appointment_type: "Online",
      booked_time: "2026-12-29T09:30:00",
      arrived_at: null,
      status: "booked",
      no_show_flagged: false,
      patients_ahead: null,
    },
  ],
};

export const EMPTY_PREDICTIONS: Predictions = {
  computed_at: "2026-12-29T09:00:00",
  out_of_date: false,
  rows: [],
};

export const PREDICTION_ROW_V1: PredictionRow = {
  visit_id: "V-1",
  method: "model",
  reason: null,
  point_minutes: 15,
  display_lower: 5,
  display_upper: 25,
  patients_ahead: 0,
  reference_time: "2026-12-29T09:40:00",
  start_from: "2026-12-29T09:45:00",
  start_to: "2026-12-29T10:05:00",
};

export const PREDICTIONS_WITH_ROW: Predictions = {
  computed_at: "2026-12-29T09:40:00",
  out_of_date: false,
  rows: [PREDICTION_ROW_V1],
};
