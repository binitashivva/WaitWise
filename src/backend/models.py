"""Database tables. Times are `timestamptz`; the application sets every one (see clock.py)."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (BigInteger, Date, DateTime, Float, ForeignKey, Integer, String, Text,
                        UniqueConstraint)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

Instant = DateTime(timezone=True)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(16))
    doctor_id: Mapped[str | None] = mapped_column(ForeignKey("doctors.doctor_id"))
    active: Mapped[bool] = mapped_column(default=True)
    failed_logins: Mapped[int] = mapped_column(default=0)
    first_failed_at: Mapped[datetime | None] = mapped_column(Instant)
    locked_until: Mapped[datetime | None] = mapped_column(Instant)
    created_at: Mapped[datetime] = mapped_column(Instant)


class Session(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    csrf_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(Instant)
    last_seen_at: Mapped[datetime] = mapped_column(Instant)
    expires_at: Mapped[datetime] = mapped_column(Instant)
    revoked_at: Mapped[datetime | None] = mapped_column(Instant)


class Doctor(Base):
    __tablename__ = "doctors"
    doctor_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    specialization: Mapped[str] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(default=True)


class ScheduleTemplate(Base):
    __tablename__ = "schedule_templates"
    doctor_id: Mapped[str] = mapped_column(ForeignKey("doctors.doctor_id"), primary_key=True)
    weekday: Mapped[int] = mapped_column(primary_key=True)          # Monday = 0
    shift_start: Mapped[str] = mapped_column(String(5))             # HH:MM, hospital time
    shift_end: Mapped[str] = mapped_column(String(5))
    breaks: Mapped[list] = mapped_column(JSONB)                     # [[start, end], ...]


class ScheduleOverride(Base):
    __tablename__ = "schedule_overrides"
    doctor_id: Mapped[str] = mapped_column(ForeignKey("doctors.doctor_id"), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    working: Mapped[bool]
    shift_start: Mapped[str | None] = mapped_column(String(5))
    shift_end: Mapped[str | None] = mapped_column(String(5))
    breaks: Mapped[list | None] = mapped_column(JSONB)


class Queue(Base):
    """One doctor-day. The schedule and policy are those the queue was created with."""
    __tablename__ = "queues"
    __table_args__ = (UniqueConstraint("doctor_id", "date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    doctor_id: Mapped[str] = mapped_column(ForeignKey("doctors.doctor_id"))
    date: Mapped[date] = mapped_column(Date, index=True)
    shift_start: Mapped[datetime] = mapped_column(Instant)
    shift_end: Mapped[datetime] = mapped_column(Instant)
    breaks: Mapped[list] = mapped_column(JSONB)                     # [[ISO, ISO], ...]
    late_threshold_minutes: Mapped[float] = mapped_column(Float)
    no_show_flag_after_minutes: Mapped[float] = mapped_column(Float)
    recent_window_minutes: Mapped[float] = mapped_column(Float)
    upcoming_window_minutes: Mapped[float] = mapped_column(Float)
    last_seq: Mapped[int] = mapped_column(default=0)
    last_action_at: Mapped[datetime | None] = mapped_column(Instant)
    next_token: Mapped[int] = mapped_column(default=1)


class VisitRow(Base):
    __tablename__ = "visits"
    __table_args__ = (UniqueConstraint("queue_id", "token_number"),)
    visit_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    queue_id: Mapped[int] = mapped_column(ForeignKey("queues.id"), index=True)
    token_number: Mapped[int]
    patient_type: Mapped[str | None] = mapped_column(String(32))
    online: Mapped[bool]
    slot: Mapped[datetime | None] = mapped_column(Instant)
    created_at: Mapped[datetime] = mapped_column(Instant)
    link_version: Mapped[int] = mapped_column(default=1)
    link_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    link_expires_at: Mapped[datetime | None] = mapped_column(Instant)


class QueueAction(Base):
    """Every accepted action with its inputs, in order: replaying them rebuilds the queue."""
    __tablename__ = "queue_actions"
    __table_args__ = (UniqueConstraint("queue_id", "seq"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    queue_id: Mapped[int] = mapped_column(ForeignKey("queues.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(32))
    args: Mapped[dict] = mapped_column(JSONB)
    at: Mapped[datetime] = mapped_column(Instant)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))     # None: the system
    role: Mapped[str] = mapped_column(String(16))
    request_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    request_hash: Mapped[str | None] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSONB)
    reason: Mapped[str | None] = mapped_column(Text)
    queue_before: Mapped[dict] = mapped_column(JSONB)
    queue_after: Mapped[dict] = mapped_column(JSONB)
    run_before_id: Mapped[int | None] = mapped_column(ForeignKey("prediction_runs.id"))
    run_after_id: Mapped[int | None] = mapped_column(ForeignKey("prediction_runs.id"))


class QueueEvent(Base):
    """The queue manager's own event log."""
    __tablename__ = "queue_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    action_id: Mapped[int] = mapped_column(ForeignKey("queue_actions.id"), index=True)
    event_timestamp: Mapped[datetime] = mapped_column(Instant)
    event_type: Mapped[str] = mapped_column(String(32))
    visit_id: Mapped[str | None] = mapped_column(String(64))
    queue_position: Mapped[int | None]
    patients_ahead: Mapped[int | None]
    doctor_status: Mapped[str] = mapped_column(String(32))
    event_source: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str | None] = mapped_column(Text)


class PredictionRun(Base):
    __tablename__ = "prediction_runs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    queue_id: Mapped[int] = mapped_column(ForeignKey("queues.id"), index=True)
    computed_at: Mapped[datetime] = mapped_column(Instant)
    action_seq: Mapped[int]                                     # the last action it reflects
    trigger: Mapped[str] = mapped_column(String(32))
    succeeded: Mapped[bool]
    error: Mapped[str | None] = mapped_column(Text)
    model_versions: Mapped[dict | None] = mapped_column(JSONB)
    libraries: Mapped[dict | None] = mapped_column(JSONB)


class Prediction(Base):
    __tablename__ = "predictions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("prediction_runs.id"), index=True)
    visit_id: Mapped[str] = mapped_column(ForeignKey("visits.visit_id"), index=True)
    method: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(Text)
    point_minutes: Mapped[float | None] = mapped_column(Float)
    interval_lower: Mapped[float | None] = mapped_column(Float)
    interval_upper: Mapped[float | None] = mapped_column(Float)
    display_lower: Mapped[float | None] = mapped_column(Float)
    display_upper: Mapped[float | None] = mapped_column(Float)
    reference_time: Mapped[datetime | None] = mapped_column(Instant)
    start_from: Mapped[datetime | None] = mapped_column(Instant)
    start_to: Mapped[datetime | None] = mapped_column(Instant)
    patients_ahead: Mapped[int]


class AdminAudit(Base):
    __tablename__ = "admin_audit"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    at: Mapped[datetime] = mapped_column(Instant)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(32))
    target: Mapped[str] = mapped_column(String(64))
    details: Mapped[dict] = mapped_column(JSONB)
