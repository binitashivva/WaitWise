"""Saving queues, and rebuilding them by replaying their saved actions."""

from __future__ import annotations

import copy
import logging
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import select

from src.backend import actions, clock
from src.backend.models import Queue, QueueAction, QueueEvent
from src.queue.queue_manager import QueueManager

log = logging.getLogger(__name__)


@dataclass
class LiveQueue:
    manager: QueueManager
    queue_id: int | None = None            # None until the first action is saved
    seq: int = 0
    last_time: datetime | None = None
    next_token: int = 1
    broken: str | None = None              # set if the saved actions cannot be replayed
    recalculation_failed: bool = False


def policy_from(app_cfg: dict) -> dict:
    return {"late_threshold_minutes": app_cfg["online"]["late_threshold_minutes"],
            "no_show_flag_after_minutes": app_cfg["online"]["no_show_flag_after_minutes"],
            "recent_window_minutes": app_cfg["snapshots"]["recent_window_minutes"],
            "upcoming_window_minutes": app_cfg["snapshots"]["upcoming_booked_window_minutes"]}


def new_manager(doctor_id: str, specialization: str, day: date, hours: dict,
                policy: dict) -> QueueManager:
    return QueueManager(doctor_id, specialization, day, actions.make_schedule(**hours), **policy)


def queue_row(session, doctor_id: str, day: date) -> Queue | None:
    return session.scalar(select(Queue).where(Queue.doctor_id == doctor_id, Queue.date == day))


def new_queue_row(manager: QueueManager, policy: dict) -> Queue:
    schedule = manager.schedule
    return Queue(doctor_id=manager.doctor_id, date=manager.day,
                 shift_start=clock.to_db(schedule.shift_start),
                 shift_end=clock.to_db(schedule.shift_end),
                 breaks=[[clock.to_text(a), clock.to_text(b)] for a, b in schedule.breaks],
                 last_seq=0, next_token=1, **policy)


def rebuild(session, row: Queue, specialization: str) -> LiveQueue:
    hours = {"shift_start": clock.to_text(clock.from_db(row.shift_start)),
             "shift_end": clock.to_text(clock.from_db(row.shift_end)), "breaks": row.breaks}
    policy = {name: getattr(row, name) for name in (
        "late_threshold_minutes", "no_show_flag_after_minutes", "recent_window_minutes",
        "upcoming_window_minutes")}
    manager = new_manager(row.doctor_id, specialization, row.date, hours, policy)
    live = LiveQueue(manager, row.id, row.last_seq, clock.from_db(row.last_action_at),
                     row.next_token)
    saved = session.scalars(select(QueueAction).where(QueueAction.queue_id == row.id)
                            .order_by(QueueAction.seq))
    for action in saved:
        try:
            actions.apply(manager, action.action, action.args, clock.from_db(action.at),
                          action.role)
        except Exception as exc:
            log.exception("queue %s: cannot replay action %s", row.id, action.seq)
            live.broken = f"cannot replay action {action.seq}: {type(exc).__name__}"
            break
    return live


def event_rows(action_id: int, events: list[dict]) -> list[QueueEvent]:
    return [QueueEvent(action_id=action_id,
                       event_timestamp=clock.to_db(event["event_timestamp"]),
                       event_type=event["event_type"], visit_id=event["affected_visit_id"],
                       queue_position=event["queue_position"],
                       patients_ahead=event["patients_ahead"],
                       doctor_status=event["doctor_status"], event_source=event["event_source"],
                       reason=event.get("reason")) for event in events]


def status(visit) -> str:
    if visit.cancelled:
        return "cancelled"
    if visit.no_show_confirmed:
        return "no_show"
    if visit.end is not None:
        return "seen"
    if visit.start is not None:
        return "in_consultation"
    return "booked" if visit.arrival is None else "waiting"


def patients_ahead(manager: QueueManager, visit_ids: list[str], at: datetime) -> dict[str, int]:
    """From the queue as it really is now (on a copy: snapshot() moves the clock)."""
    queue = copy.deepcopy(manager)
    return {visit_id: queue.snapshot(visit_id, at)["patients_ahead"] for visit_id in visit_ids}


def summary(manager: QueueManager, at: datetime) -> dict:
    """The queue details kept in the audit trail before and after each action."""
    queue = copy.deepcopy(manager)
    queue.advance_to(at)
    ahead = patients_ahead(queue, queue.waiting_visits(at), at)
    waiting = sorted(ahead, key=lambda v: (ahead[v], queue.visits[v].sequence))
    open_visits = [v for v in queue.visits.values() if v.start is None and not v.cancelled]
    return {"current": None if queue.current is None else queue.current.visit_id,
            "doctor_status": queue.availability(at),
            "emergencies_pending": queue.emergencies_pending,
            "waiting": [{"visit_id": v, "patients_ahead": ahead[v]} for v in waiting],
            "expected": [v.visit_id for v in open_visits
                         if v.arrival is None and not v.no_show_confirmed],
            "no_show_flagged": [v.visit_id for v in open_visits if v.no_show_flagged]}


def has_patients_to_estimate(manager: QueueManager) -> bool:
    """Someone waiting, or an online patient still expected."""
    return any(v.start is None and not v.cancelled and not v.no_show_confirmed
               for v in manager.visits.values())
