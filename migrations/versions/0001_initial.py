"""Initial tables.

Revision ID: 0001
Revises:
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def col(name, type_, *args, null=False, **kwargs):
    return sa.Column(name, type_, *args, nullable=null, **kwargs)


def instant(name, null=False):
    return col(name, sa.DateTime(timezone=True), null=null)


def fk(name, type_, target, null=False, **kwargs):
    return col(name, type_, sa.ForeignKey(target), null=null, **kwargs)


def auto_id(type_=sa.BigInteger):
    return sa.Column("id", type_, primary_key=True, autoincrement=True)


def upgrade() -> None:
    op.create_table(
        "doctors", col("doctor_id", sa.String(32), primary_key=True),
        col("specialization", sa.String(64)), col("active", sa.Boolean))
    op.create_table(
        "users", auto_id(sa.Integer), col("username", sa.String(64), unique=True),
        col("password_hash", sa.Text), col("role", sa.String(16)),
        fk("doctor_id", sa.String(32), "doctors.doctor_id", null=True),
        col("active", sa.Boolean), col("failed_logins", sa.Integer),
        instant("first_failed_at", null=True), instant("locked_until", null=True),
        instant("created_at"))
    op.create_table(
        "sessions", col("token_hash", sa.String(64), primary_key=True),
        fk("user_id", sa.Integer, "users.id"), col("csrf_hash", sa.String(64)),
        instant("created_at"), instant("last_seen_at"), instant("expires_at"),
        instant("revoked_at", null=True))
    op.create_table(
        "schedule_templates",
        fk("doctor_id", sa.String(32), "doctors.doctor_id", primary_key=True),
        col("weekday", sa.Integer, primary_key=True, autoincrement=False),
        col("shift_start", sa.String(5)), col("shift_end", sa.String(5)), col("breaks", JSONB))
    op.create_table(
        "schedule_overrides",
        fk("doctor_id", sa.String(32), "doctors.doctor_id", primary_key=True),
        col("date", sa.Date, primary_key=True), col("working", sa.Boolean),
        col("shift_start", sa.String(5), null=True), col("shift_end", sa.String(5), null=True),
        col("breaks", JSONB, null=True))
    op.create_table(
        "queues", auto_id(sa.Integer), fk("doctor_id", sa.String(32), "doctors.doctor_id"),
        col("date", sa.Date), instant("shift_start"), instant("shift_end"), col("breaks", JSONB),
        col("late_threshold_minutes", sa.Float), col("no_show_flag_after_minutes", sa.Float),
        col("recent_window_minutes", sa.Float), col("upcoming_window_minutes", sa.Float),
        col("last_seq", sa.Integer), instant("last_action_at", null=True),
        col("next_token", sa.Integer), sa.UniqueConstraint("doctor_id", "date"))
    op.create_index("ix_queues_date", "queues", ["date"])
    op.create_table(
        "visits", col("visit_id", sa.String(64), primary_key=True),
        fk("queue_id", sa.Integer, "queues.id"), col("token_number", sa.Integer),
        col("patient_type", sa.String(32), null=True), col("online", sa.Boolean),
        instant("slot", null=True), instant("created_at"), col("link_version", sa.Integer),
        col("link_hash", sa.String(64), null=True, unique=True),
        instant("link_expires_at", null=True),
        sa.UniqueConstraint("queue_id", "token_number"))
    op.create_index("ix_visits_queue_id", "visits", ["queue_id"])
    op.create_table(
        "prediction_runs", auto_id(), fk("queue_id", sa.Integer, "queues.id"),
        instant("computed_at"), col("action_seq", sa.Integer), col("trigger", sa.String(32)),
        col("succeeded", sa.Boolean), col("error", sa.Text, null=True),
        col("model_versions", JSONB, null=True), col("libraries", JSONB, null=True))
    op.create_index("ix_prediction_runs_queue_id", "prediction_runs", ["queue_id"])
    op.create_table(
        "queue_actions", auto_id(), fk("queue_id", sa.Integer, "queues.id"),
        col("seq", sa.Integer), col("action", sa.String(32)), col("args", JSONB), instant("at"),
        fk("user_id", sa.Integer, "users.id", null=True), col("role", sa.String(16)),
        col("request_id", sa.String(64), null=True, unique=True),
        col("request_hash", sa.String(64), null=True), col("result", JSONB),
        col("reason", sa.Text, null=True), col("queue_before", JSONB), col("queue_after", JSONB),
        fk("run_before_id", sa.BigInteger, "prediction_runs.id", null=True),
        fk("run_after_id", sa.BigInteger, "prediction_runs.id", null=True),
        sa.UniqueConstraint("queue_id", "seq"))
    op.create_index("ix_queue_actions_queue_id", "queue_actions", ["queue_id"])
    op.create_table(
        "queue_events", auto_id(), fk("action_id", sa.BigInteger, "queue_actions.id"),
        instant("event_timestamp"), col("event_type", sa.String(32)),
        col("visit_id", sa.String(64), null=True), col("queue_position", sa.Integer, null=True),
        col("patients_ahead", sa.Integer, null=True), col("doctor_status", sa.String(32)),
        col("event_source", sa.String(32)), col("reason", sa.Text, null=True))
    op.create_index("ix_queue_events_action_id", "queue_events", ["action_id"])
    op.create_table(
        "predictions", auto_id(), fk("run_id", sa.BigInteger, "prediction_runs.id"),
        fk("visit_id", sa.String(64), "visits.visit_id"), col("method", sa.String(16)),
        col("reason", sa.Text, null=True),
        *(col(name, sa.Float, null=True) for name in (
            "point_minutes", "interval_lower", "interval_upper", "display_lower",
            "display_upper")),
        instant("reference_time", null=True), instant("start_from", null=True),
        instant("start_to", null=True), col("patients_ahead", sa.Integer))
    op.create_index("ix_predictions_run_id", "predictions", ["run_id"])
    op.create_index("ix_predictions_visit_id", "predictions", ["visit_id"])
    op.create_table(
        "admin_audit", auto_id(), instant("at"),
        fk("user_id", sa.Integer, "users.id", null=True), col("action", sa.String(32)),
        col("target", sa.String(64)), col("details", JSONB))


def downgrade() -> None:
    for table in ("admin_audit", "predictions", "queue_events", "queue_actions",
                  "prediction_runs", "visits", "queues", "schedule_overrides",
                  "schedule_templates", "sessions", "users", "doctors"):
        op.drop_table(table)
