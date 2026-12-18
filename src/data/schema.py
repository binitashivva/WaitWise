"""Column contracts shared by the generator and the validator (spec 6.2)."""

COLUMNS = {
    "patient_visits": [
        "patient_id", "visit_id", "patient_type", "appointment_type",
        "specialization", "doctor_id", "appointment_date", "appointment_time",
        "registration_time", "queue_entry_time", "arrival_time",
        "arrival_status", "visit_status",
    ],
    "consultation_records": [
        "consultation_id", "visit_id", "doctor_id", "specialization",
        "patient_type", "appointment_type", "appointment_time",
        "consultation_start_time", "consultation_end_time", "day_of_week",
        "time_of_day", "actual_consultation_time",
    ],
    "doctor_schedules": [
        "doctor_id", "specialization", "working_date", "shift_start_time",
        "shift_end_time", "lunch_start_time", "lunch_end_time",
        "ward_round_start", "ward_round_end", "availability_status",
        "availability_changed_at",
    ],
    "queue_events": [
        "event_id", "doctor_id", "event_timestamp", "event_type",
        "affected_visit_id", "queue_position", "patients_ahead",
        "doctor_status", "event_source",
    ],
    "waiting_time_training": [
        "prediction_id", "visit_id", "doctor_id", "specialization",
        "prediction_timestamp", "appointment_type", "patient_type",
        "scheduled_appointment_time", "queue_entry_time", "patients_ahead",
        "new_patient_count_ahead", "followup_count_ahead",
        "report_review_count_ahead", "predicted_service_time_ahead",
        "current_patient_remaining_time", "doctor_recent_avg_service_time",
        "doctor_recent_patient_count", "doctor_availability",
        "break_time_remaining", "emergency_queue_count", "actual_waiting_time",
        "actual_consultation_start",
        # Additions to the spec schema. The two predicted columns above stay
        # empty until Stage 1 exists (build step 6); these allow filling them.
        "visit_ids_ahead", "current_patient_visit_id",
        "current_patient_elapsed_time", "minutes_until_next_break",
        "booked_ahead_upcoming",
    ],
}

# Filled later from Stage 1 predictions, never from simulated actuals.
STAGE1_DERIVED = ["predicted_service_time_ahead", "current_patient_remaining_time"]

PATIENT_TYPES = ["New", "Follow-up", "Report review"]
TYPE_COUNT_COLUMNS = {
    "New": "new_patient_count_ahead",
    "Follow-up": "followup_count_ahead",
    "Report review": "report_review_count_ahead",
}

CATEGORIES = {
    "appointment_type": ["Online", "Walk-in"],
    "arrival_status": ["On time", "Late", "Walk-in", "Not arrived"],
    "visit_status": ["Completed", "Cancelled", "No-show"],
    "doctor_availability": ["Available", "Unavailable", "Break", "Emergency", "Off shift"],
    "doctor_status": ["Available", "In consultation", "Unavailable", "Break", "Emergency", "Off shift"],
    "event_source": ["Reception", "Nurse", "Doctor", "System"],
    "event_type": [
        "new_registration", "patient_arrived", "consultation_started",
        "consultation_completed", "cancellation", "no_show_flagged",
        "no_show_confirmed", "emergency_added", "emergency_started",
        "emergency_completed", "doctor_unavailable", "doctor_available",
    ],
}
