"""Doctors, their hours and the audit history, for the Admin role."""

from __future__ import annotations

from sqlalchemy import select

from src.backend import clock
from src.backend.actions import ActionRejected
from src.backend.models import (AdminAudit, Doctor, QueueAction, QueueEvent, Queue,
                                ScheduleOverride, ScheduleTemplate, User, VisitRow)
from src.backend.queue_registry import NotFound


class Administration:
    def __init__(self, registry, specialties: list[str]):
        self.registry, self.specialties = registry, specialties
        self.sessions = registry.sessions

    def list_doctors(self, only: str | None = None) -> list[dict]:
        query = select(Doctor).order_by(Doctor.doctor_id)
        if only is not None:
            query = query.where(Doctor.doctor_id == only)
        with self.sessions() as session:
            return [_doctor(doctor) for doctor in session.scalars(query)]

    def create_doctor(self, actor_id: int, doctor_id: str, specialization: str) -> dict:
        if specialization not in self.specialties:
            raise ActionRejected(f"specialization is one of {', '.join(self.specialties)}")
        with self.registry.doctor_lock(doctor_id), self.sessions.begin() as session:
            if session.get(Doctor, doctor_id) is not None:
                raise ActionRejected("that doctor_id is taken")
            doctor = Doctor(doctor_id=doctor_id, specialization=specialization, active=True)
            session.add(doctor)
            self._audit(session, actor_id, "create_doctor", doctor_id,
                        {"specialization": specialization})
            return _doctor(doctor)

    def set_doctor_active(self, actor_id: int, doctor_id: str, active: bool) -> dict:
        """The specialization never changes: saved queues are replayed with it."""
        with self.registry.doctor_lock(doctor_id), self.sessions.begin() as session:
            doctor = session.get(Doctor, doctor_id)
            if doctor is None:
                raise NotFound("unknown doctor")
            doctor.active = active
            self._audit(session, actor_id, "update_doctor", doctor_id, {"active": active})
            return _doctor(doctor)

    def schedule(self, doctor_id: str) -> dict:
        with self.sessions() as session:
            if session.get(Doctor, doctor_id) is None:
                raise NotFound("unknown doctor")
            weekly = session.scalars(select(ScheduleTemplate)
                                     .where(ScheduleTemplate.doctor_id == doctor_id)
                                     .order_by(ScheduleTemplate.weekday)).all()
            dates = session.scalars(select(ScheduleOverride).where(
                ScheduleOverride.doctor_id == doctor_id,
                ScheduleOverride.date >= clock.today()).order_by(ScheduleOverride.date)).all()
        return {"doctor_id": doctor_id,
                "weekly": [{"weekday": row.weekday, "hours": _hours(row)} for row in weekly],
                "dates": [{"date": row.date, "hours": _hours(row) if row.working else None}
                          for row in dates]}

    def audit_actions(self, before_id: int | None, limit: int) -> list[dict]:
        """Queue actions, newest first, with the spec 3.7 details."""
        query = (select(QueueAction, Queue.doctor_id, Queue.date, User.username)
                 .join(Queue, Queue.id == QueueAction.queue_id)
                 .outerjoin(User, User.id == QueueAction.user_id)
                 .order_by(QueueAction.id.desc()).limit(limit))
        if before_id is not None:
            query = query.where(QueueAction.id < before_id)
        with self.sessions() as session:
            found = session.execute(query).all()
            tokens = _tokens(session, [a.args.get("visit_id") for a, *_ in found])
            flagged = {}                        # action id -> tokens flagged as no-shows by it
            for action_id, token in session.execute(
                    select(QueueEvent.action_id, VisitRow.token_number)
                    .join(VisitRow, VisitRow.visit_id == QueueEvent.visit_id)
                    .where(QueueEvent.action_id.in_([a.id for a, *_ in found]),
                           QueueEvent.event_type == "no_show_flagged")
                    .order_by(VisitRow.token_number)):
                flagged.setdefault(action_id, []).append(token)
            return [{"id": a.id, "at": clock.from_db(a.at), "doctor_id": doctor_id, "date": day,
                     "seq": a.seq, "action": a.action, "details": a.args, "username": username,
                     "role": a.role, "reason": a.reason, "queue_before": a.queue_before,
                     "queue_after": a.queue_after, "prediction_run_before": a.run_before_id,
                     "prediction_run_after": a.run_after_id,
                     "token_number": tokens.get(a.args.get("visit_id"), (None,))[0],
                     "no_show_flagged": flagged.get(a.id, []),
                     "booked_time": _booked_time(a), "hours": _local_hours(a)}
                    for a, doctor_id, day, username in found]

    def audit_changes(self, before_id: int | None, limit: int) -> list[dict]:
        """Changes to accounts, doctors, hours and patient links, newest first."""
        query = (select(AdminAudit, User.username).outerjoin(User, User.id == AdminAudit.user_id)
                 .order_by(AdminAudit.id.desc()).limit(limit))
        if before_id is not None:
            query = query.where(AdminAudit.id < before_id)
        with self.sessions() as session:
            found = session.execute(query).all()
            visits = _tokens(session, [a.target for a, _ in found if a.action == "new_link"])
            entries = []
            for a, username in found:
                token, doctor_id, day = visits.get(a.target, (None, None, None))
                entries.append({"id": a.id, "at": clock.from_db(a.at), "username": username,
                                "action": a.action, "target": a.target, "details": a.details,
                                "token_number": token, "doctor_id": doctor_id, "date": day})
            return entries

    @staticmethod
    def _audit(session, actor_id: int, action: str, target: str, details: dict) -> None:
        session.add(AdminAudit(at=clock.to_db(clock.now()), user_id=actor_id, action=action,
                               target=target, details=details))


def _tokens(session, visit_ids: list) -> dict:
    """visit_id -> (token number, doctor, day), for the history."""
    wanted = [visit_id for visit_id in visit_ids if visit_id]
    rows = session.execute(select(VisitRow.visit_id, VisitRow.token_number, Queue.doctor_id, Queue.date)
                           .join(Queue, Queue.id == VisitRow.queue_id)
                           .where(VisitRow.visit_id.in_(wanted)))
    return {visit_id: (token, doctor_id, day) for visit_id, token, doctor_id, day in rows}


def _booked_time(action: QueueAction) -> str | None:
    slot = action.args.get("slot")
    return None if slot is None else clock.from_text(slot).isoformat()


def _local_hours(action: QueueAction) -> dict | None:
    """A change of hours, as hospital-local HH:MM (the stored times are UTC)."""
    if action.action != "change_schedule":
        return None

    def clock_time(value: str) -> str:
        return f"{clock.from_text(value):%H:%M}"

    return {"shift_start": clock_time(action.args["shift_start"]),
            "shift_end": clock_time(action.args["shift_end"]),
            "breaks": [[clock_time(a), clock_time(b)] for a, b in action.args["breaks"]]}


def _doctor(doctor: Doctor) -> dict:
    return {"doctor_id": doctor.doctor_id, "specialization": doctor.specialization,
            "active": doctor.active}


def _hours(row) -> dict:
    return {"shift_start": row.shift_start, "shift_end": row.shift_end, "breaks": row.breaks}
