// Shapes the backend returns. Kept close to src/backend/schemas.py and the route handlers.

export type Role = "Reception" | "Nurse" | "Doctor" | "Admin";

export interface Identity {
  username: string;
  role: Role;
  doctor_id: string | null;
  csrf_token: string;
  today: string; // the server's hospital-local date, e.g. "2026-12-29"
}

export interface Doctor {
  doctor_id: string;
  specialization: string;
  active: boolean;
}

export type VisitStatus =
  | "booked"
  | "waiting"
  | "in_consultation"
  | "seen"
  | "cancelled"
  | "no_show";

export interface QueueVisit {
  visit_id: string;
  token_number: number;
  patient_type: string | null;
  appointment_type: "Online" | "Walk-in";
  booked_time: string | null;
  arrived_at: string | null;
  status: VisitStatus;
  no_show_flagged: boolean;
  patients_ahead: number | null;
}

export interface QueueView {
  doctor_id: string;
  date: string;
  working: boolean;
  doctor_active: boolean;
  doctor_status: string | null;
  current_visit_id: string | null;
  next_visit_id: string | null;
  /** Set when nobody is next only because everyone waiting is early for their slot. */
  next_due: { visit_id: string; token_number: number; booked_time: string } | null;
  emergencies_pending: number;
  on_emergency: boolean;
  visits: QueueVisit[];
  today: string;
  last_bookable_day: string;
}

export type EstimateMethod = "model" | "rule_based" | "unavailable";

export interface PredictionRow {
  visit_id: string;
  method: EstimateMethod;
  reason: string | null;
  point_minutes: number | null;
  display_lower: number | null;
  display_upper: number | null;
  patients_ahead: number;
  reference_time: string | null;
  start_from: string | null;
  start_to: string | null;
}

export interface Predictions {
  computed_at: string | null;
  out_of_date: boolean;
  rows: PredictionRow[];
}

export interface ActionResult {
  seq?: number;
  action?: string;
  visit_id?: string;
  token_number?: number;
}

export interface VisitCreated extends ActionResult {
  visit_id: string;
  token_number: number;
  patient_link: string;
}

export interface NewLinkResult {
  visit_id: string;
  patient_link: string;
}
