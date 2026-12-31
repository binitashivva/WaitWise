"""The live queues: one QueueManager per doctor per day, kept in step with the database.

An action is applied to a copy of the queue, saved in one transaction, and only then does the
copy become the live queue. If the save fails or its outcome is unknown, the live queue is
thrown away and rebuilt from the database, which is always the truth.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import threading
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Callable

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError

from src.backend import actions, clock, patient_link, queue_store, rules, schedules
from src.backend.actions import ActionRejected
from src.backend.db import ServerLock, make_sessions
from src.backend.models import (AdminAudit, Doctor, Prediction, PredictionRun, Queue, QueueAction,
                                ScheduleOverride, ScheduleTemplate, VisitRow)
from src.backend.queue_store import LiveQueue
from src.backend.refresh import is_out_of_date

log = logging.getLogger(__name__)


class Unavailable(Exception):
    """The server cannot safely act now (lock or database lost)."""


class SaveFailed(Exception):
    """The action was not confirmed as saved; retrying with the same request_id is safe."""


class RequestIdReused(Exception):
    pass


class LockLost(Exception):
    pass


class NotFound(Exception):
    pass


@dataclass(frozen=True)
class Actor:
    user_id: int | None
    role: str                      # Reception / Nurse / Doctor / Admin / System


SYSTEM = Actor(None, "System")
STAFF_ACTIONS = set(actions.ACTIONS) - {"advance_to", "change_schedule"}
NEW_PATIENT = ("book_online", "register_walk_in")


class QueueRegistry:
    def __init__(self, engine, service, app_cfg: dict, backend_cfg: dict,
                 link_hash: Callable[[str, int], str] | None = None):
        self._link_hash = link_hash                      # (visit_id, version) -> stored hash
        self.sessions = make_sessions(engine)
        self.service = service
        self.policy = queue_store.policy_from(app_cfg)
        self.booking = backend_cfg["booking"]
        self.refresh_cfg = backend_cfg["refresh"]
        self.lock = ServerLock(engine)
        self._cache: dict[tuple[str, date], LiveQueue] = {}
        self._epoch = 0                                  # changes whenever the cache is dropped
        self._doctor_locks = defaultdict(threading.RLock)
        self._guard = threading.RLock()
        self._predicting = threading.Lock()              # the models are shared by all threads

    # ----- start, stop and the server lock -------------------------------------------------

    def start(self) -> None:
        if not self.lock.acquire():
            raise Unavailable("another server process is already using this database")
        self._rebuild_all()

    def close(self) -> None:
        self.lock.release()

    def doctor_lock(self, doctor_id: str):
        return self._doctor_locks[doctor_id]

    def _require_lock(self) -> None:
        with self._guard:
            if self.lock.alive():
                return
            log.error("the database lock was lost; refusing actions until it is held again")
            self._epoch += 1
            self._cache = {}
            self.lock.release()
            try:
                if not self.lock.acquire():
                    raise Unavailable("another server process holds the database lock")
                self._rebuild_all()
            except SQLAlchemyError as exc:
                self.lock.release()
                raise Unavailable("the database is unavailable") from exc

    def _rebuild_all(self) -> None:
        with self.sessions() as session:
            rows = session.scalars(select(Queue).where(Queue.date >= clock.today())).all()
            self._cache = {(row.doctor_id, row.date): self._rebuild(session, row) for row in rows}

    @staticmethod
    def _rebuild(session, row: Queue) -> LiveQueue:
        return queue_store.rebuild(session, row,
                                   session.get(Doctor, row.doctor_id).specialization)

    def _live(self, session, doctor_id: str, day: date) -> LiveQueue:
        """The cached queue, else the one rebuilt from the database, else a new unsaved one."""
        live = self._cache.get((doctor_id, day))
        if live is not None:
            return live
        row = queue_store.queue_row(session, doctor_id, day)
        if row is not None:
            live = self._cache[(doctor_id, day)] = self._rebuild(session, row)
            return live
        doctor = session.get(Doctor, doctor_id)
        if doctor is None or not doctor.active:
            raise ActionRejected("unknown or inactive doctor")
        hours = schedules.schedule_for(session, doctor_id, day)
        if hours is None:
            raise ActionRejected("the doctor does not work that day")
        return LiveQueue(queue_store.new_manager(doctor_id, doctor.specialization, day, hours,
                                                 self.policy))

    # ----- actions -------------------------------------------------------------------------

    def execute(self, doctor_id: str, day: date, action: str, args: dict, actor: Actor,
                request_id: str) -> dict:
        if action not in STAFF_ACTIONS:
            raise ActionRejected("unknown action")
        digest = _digest(actor, doctor_id, day, action, args)
        with self._doctor_locks[doctor_id]:
            self._require_lock()
            try:
                with self.sessions() as session:
                    prior = session.scalar(select(QueueAction)
                                           .where(QueueAction.request_id == request_id))
                    if prior is not None:
                        if prior.request_hash != digest:
                            raise RequestIdReused("this request id was used for something else")
                        self._catch_up(doctor_id, day)
                        return prior.result
                    epoch = self._epoch
                    live = self._live(session, doctor_id, day)
                    if action in NEW_PATIENT and not session.get(Doctor, doctor_id).active:
                        raise ActionRejected("this doctor is inactive and takes no new patients")
                    working = schedules.schedule_for(session, doctor_id, day) is not None
            except SQLAlchemyError as exc:
                raise Unavailable("the database is unavailable") from exc
            if live.broken:
                raise Unavailable(f"this queue is out of use: {live.broken}")

            now = clock.now()
            at = max(now, live.last_time or now)            # never earlier than the last action
            rules.check_action(action, args, live.manager, day, now, working, self.booking)
            full = dict(args)
            if action in NEW_PATIENT:
                full["sequence"] = live.next_token
                full["visit_id"] = f"V-{doctor_id}-{day:%Y%m%d}-{live.next_token:03d}"
            elif "visit_id" in full and full["visit_id"] not in live.manager.visits:
                raise ActionRejected("no such visit in this queue")
            result = self._save(live, epoch, action, full, at, actor, request_id, digest)
            self._recalculate(doctor_id, day, action)
            return result

    def _save(self, live: LiveQueue, epoch: int, action: str, args: dict, at, actor: Actor,
              request_id: str | None, digest: str | None, also=None) -> dict:
        """Apply to a copy, save, and only then make the copy the live queue."""
        manager = live.manager
        key = (manager.doctor_id, manager.day)
        before = queue_store.summary(manager, at)
        candidate = copy.deepcopy(manager)
        actions.apply(candidate, action, args, at, actor.role)    # a rejection stops here
        events = candidate.events[len(manager.events):]
        seq = live.seq + 1
        result = {"seq": seq, "action": action}
        next_token = live.next_token
        if "sequence" in args:
            result.update(visit_id=args["visit_id"], token_number=args["sequence"])
            next_token += 1
        elif "visit_id" in args:
            result["visit_id"] = args["visit_id"]

        try:
            with self.sessions() as session:
                if not self.lock.held_in(session):
                    raise LockLost
                queue_id = live.queue_id
                if queue_id is None:
                    row = queue_store.new_queue_row(manager, self.policy)
                    session.add(row)
                    session.flush()
                    queue_id = row.id
                if "sequence" in args:
                    slot = args.get("slot")
                    session.add(VisitRow(
                        visit_id=args["visit_id"], queue_id=queue_id,
                        token_number=args["sequence"], patient_type=args["patient_type"],
                        online=action == "book_online",
                        slot=None if slot is None else clock.to_db(clock.from_text(slot)),
                        created_at=clock.to_db(at),
                        link_hash=self._link_hash and self._link_hash(args["visit_id"], 1),
                        link_expires_at=clock.to_db(patient_link.expires_at(manager.day))))
                run_before = session.scalar(
                    select(PredictionRun.id).where(PredictionRun.queue_id == queue_id,
                                                   PredictionRun.succeeded)
                    .order_by(PredictionRun.id.desc()).limit(1))
                saved = QueueAction(
                    queue_id=queue_id, seq=seq, action=action, args=args, at=clock.to_db(at),
                    user_id=actor.user_id, role=actor.role, request_id=request_id,
                    request_hash=digest, result=result, reason=args.get("reason"),
                    queue_before=before, queue_after=queue_store.summary(candidate, at),
                    run_before_id=run_before)
                session.add(saved)
                if also is not None:
                    also(session)
                session.flush()
                session.add_all(queue_store.event_rows(saved.id, events))
                session.execute(update(Queue).where(Queue.id == queue_id).values(
                    last_seq=seq, last_action_at=clock.to_db(at), next_token=next_token))
                self._commit(session)
        except LockLost:
            self._forget(key)
            raise Unavailable("the database lock was lost; try again")
        except Exception as exc:
            self._forget(key)
            log.exception("saving %s for doctor %s failed", action, manager.doctor_id)
            raise SaveFailed("could not confirm that the action was saved; try again") from exc

        live.manager, live.queue_id, live.seq = candidate, queue_id, seq
        live.last_time, live.next_token = at, next_token
        with self._guard:
            if epoch == self._epoch:
                self._cache[key] = live
            else:                                  # the cache was rebuilt while we were saving
                self._cache.pop(key, None)
        return result

    @staticmethod
    def _commit(session) -> None:
        session.commit()

    def _forget(self, key) -> None:
        with self._guard:
            self._cache.pop(key, None)

    # ----- schedules -----------------------------------------------------------------------

    def set_schedule(self, doctor_id: str, day: date, hours: dict | None, actor: Actor,
                     request_id: str) -> None:
        """Change one date's hours (`hours`: HH:MM shift_start, shift_end, breaks; None for a day
        off), only before that day's shift starts and only if no booking would be stranded."""
        target = f"{doctor_id} {day}"
        with self._doctor_locks[doctor_id]:
            self._require_lock()
            if hours is not None:
                schedules.check_hours(**hours)
            now = clock.now()
            iso = None if hours is None else schedules.hours_text(day, **hours)
            try:
                with self.sessions() as session:
                    if self._repeated(session, request_id, actor, "set_schedule", target,
                                      {"hours": hours}):
                        self._catch_up(doctor_id, day)
                        return
                    if session.get(Doctor, doctor_id) is None:
                        raise ActionRejected("unknown doctor")
                    current = schedules.schedule_for(session, doctor_id, day)
                    row = queue_store.queue_row(session, doctor_id, day)
                    epoch = self._epoch
                    live = None if row is None else self._live(session, doctor_id, day)
            except SQLAlchemyError as exc:
                raise Unavailable("the database is unavailable") from exc

            if live is not None and live.broken:
                raise Unavailable(f"this queue is out of use: {live.broken}")
            if live is not None:
                current_start = live.manager.schedule.shift_start
            else:
                current_start = None if current is None else clock.from_text(current["shift_start"])
            if day < now.date() or (day == now.date() and current_start is not None
                                    and now >= current_start):
                raise ActionRejected("a schedule can only change before that day's shift starts")
            if live is not None:
                stranded = rules.bookings_outside(live.manager, iso)
                if stranded:
                    raise ActionRejected("these bookings would fall outside the new hours: "
                                         + ", ".join(stranded))

            def also(session) -> None:
                session.merge(ScheduleOverride(
                    doctor_id=doctor_id, date=day, working=hours is not None,
                    **(hours or {"shift_start": None, "shift_end": None, "breaks": None})))
                session.add(AdminAudit(at=clock.to_db(now), user_id=actor.user_id,
                                       action="set_schedule", target=target,
                                       details={"hours": hours, "request_id": request_id}))

            if live is None or iso is None:           # no queue to change, or a day off
                try:
                    with self.sessions() as session:
                        if not self.lock.held_in(session):
                            raise Unavailable("the database lock was lost; try again")
                        also(session)
                        self._commit(session)
                except SQLAlchemyError as exc:
                    raise SaveFailed("could not confirm that the schedule was saved") from exc
                return
            at = max(now, live.last_time or now)
            digest = _digest(actor, doctor_id, day, "change_schedule", iso)
            self._save(live, epoch, "change_schedule", iso, at, actor, request_id, digest, also)
            self._recalculate(doctor_id, day, "change_schedule")

    def set_weekly_hours(self, doctor_id: str, weekday: int, hours: dict | None, actor: Actor,
                         request_id: str) -> list[str]:
        """Change one weekday's usual hours (None: not a working day). Dates that already have a
        queue keep the hours they had; they are returned, to be changed one at a time."""
        if hours is not None:
            schedules.check_hours(**hours)
        target = f"{doctor_id} weekday {weekday}"
        with self._doctor_locks[doctor_id]:
            self._require_lock()
            try:
                with self.sessions() as session:
                    today = clock.today()
                    days = [d for d in session.scalars(
                        select(Queue.date).where(Queue.doctor_id == doctor_id, Queue.date >= today)
                        .order_by(Queue.date)) if d.weekday() == weekday]
                    listed = [d.isoformat() for d in days]
                    if self._repeated(session, request_id, actor, "set_weekly_hours", target,
                                      {"hours": hours}):
                        return listed
                    if session.get(Doctor, doctor_id) is None:
                        raise NotFound("unknown doctor")
                    if not self.lock.held_in(session):
                        raise Unavailable("the database lock was lost; try again")
                    old = session.get(ScheduleTemplate, (doctor_id, weekday))
                    for day in days:                  # freeze what those dates have now
                        if old is not None and session.get(ScheduleOverride, (doctor_id, day)) is None:
                            session.add(ScheduleOverride(
                                doctor_id=doctor_id, date=day, working=True,
                                shift_start=old.shift_start, shift_end=old.shift_end,
                                breaks=old.breaks))
                    if hours is not None:
                        session.merge(ScheduleTemplate(doctor_id=doctor_id, weekday=weekday,
                                                       **hours))
                    elif old is not None:
                        session.delete(old)
                    session.add(AdminAudit(at=clock.to_db(clock.now()), user_id=actor.user_id,
                                           action="set_weekly_hours", target=target,
                                           details={"hours": hours, "request_id": request_id}))
                    try:
                        self._commit(session)
                    except SQLAlchemyError as exc:
                        raise SaveFailed("could not confirm that the hours were saved") from exc
                    return listed
            except SQLAlchemyError as exc:
                raise Unavailable("the database is unavailable") from exc

    @staticmethod
    def _repeated(session, request_id: str, actor: Actor, action: str, target: str,
                  content: dict) -> bool:
        """Was this administrative request already carried out? Refused if the id was used for
        anything else."""
        prior = session.scalar(select(AdminAudit).where(
            AdminAudit.details["request_id"].astext == request_id))
        if prior is None:
            return False
        if (prior.user_id, prior.action, prior.target) != (actor.user_id, action, target) or any(
                prior.details.get(name) != value for name, value in content.items()):
            raise RequestIdReused("this request id was used for something else")
        return True

    # ----- patient links -------------------------------------------------------------------

    def locate(self, visit_id: str) -> tuple[str, date, int]:
        """A visit's doctor, day and current link version."""
        with self.sessions() as session:
            found = session.execute(
                select(Queue.doctor_id, Queue.date, VisitRow.link_version)
                .join(VisitRow, VisitRow.queue_id == Queue.id)
                .where(VisitRow.visit_id == visit_id)).first()
        if found is None:
            raise NotFound("no such visit")
        return tuple(found)

    def visit_for_link(self, link_hash: str, now) -> str | None:
        """The visit whose current, unexpired link has this hash."""
        with self.sessions() as session:
            return session.scalar(select(VisitRow.visit_id).where(
                VisitRow.link_hash == link_hash, VisitRow.link_expires_at > clock.to_db(now)))

    def new_link(self, visit_id: str, actor: Actor, request_id: str) -> int:
        """Replace a visit's link; the old one stops working. Returns the new version."""
        doctor_id, day, _ = self.locate(visit_id)
        with self._doctor_locks[doctor_id]:
            self._require_lock()
            try:
                with self.sessions() as session:
                    visit = session.get(VisitRow, visit_id, with_for_update=True)
                    if self._repeated(session, request_id, actor, "new_link", visit_id, {}):
                        return visit.link_version
                    if day < clock.today():
                        raise ActionRejected("that visit day is over")
                    if not self.lock.held_in(session):
                        raise Unavailable("the database lock was lost; try again")
                    visit.link_version += 1
                    visit.link_hash = self._link_hash(visit_id, visit.link_version)
                    session.add(AdminAudit(at=clock.to_db(clock.now()), user_id=actor.user_id,
                                           action="new_link", target=visit_id,
                                           details={"request_id": request_id}))
                    version = visit.link_version
                    try:
                        self._commit(session)
                    except SQLAlchemyError as exc:
                        raise SaveFailed("could not confirm that the link was saved") from exc
                    return version
            except SQLAlchemyError as exc:
                raise Unavailable("the database is unavailable") from exc

    # ----- recalculation -------------------------------------------------------------------

    def recalculate(self, doctor_id: str, day: date, trigger: str) -> None:
        with self._doctor_locks[doctor_id]:
            self._require_lock()
            self._recalculate(doctor_id, day, trigger)

    def _recalculate(self, doctor_id: str, day: date, trigger: str) -> None:
        """Save due no-show flags and a fresh set of estimates. Never raises: the staff action
        that led here is already saved, so a failure only leaves the estimates out of date."""
        live = None
        try:
            with self.sessions() as session:
                epoch = self._epoch
                live = self._live(session, doctor_id, day)
            if live.queue_id is None or live.broken:
                return
            now = clock.now()
            at = max(now, live.last_time or now)
            flagged = copy.deepcopy(live.manager)
            flagged.advance_to(at)
            if len(flagged.events) > len(live.manager.events):
                self._save(live, epoch, "advance_to", {}, at, SYSTEM, None, None)
            with self._predicting:
                rows = self.service.predict_for_doctor(live.manager, at)
            self._save_run(live, at, trigger, [r for r in rows if r["status"] == "waiting"])
            live.recalculation_failed = False
        except Exception as exc:
            log.exception("recalculating doctor %s on %s failed", doctor_id, day)
            if live is not None and live.queue_id is not None:
                live.recalculation_failed = True
                self._save_failed_run(live, trigger, type(exc).__name__)

    def _save_run(self, live: LiveQueue, at, trigger: str, rows: list[dict]) -> None:
        # As the estimates: before the shift, count as of its start, with nobody assumed called.
        ahead = queue_store.patients_ahead(live.manager, [r["visit_id"] for r in rows],
                                           max(at, live.manager.schedule.shift_start))
        modelled = next((r for r in rows if r["models"]), None)
        with self.sessions() as session:
            if not self.lock.held_in(session):
                raise LockLost
            run = PredictionRun(
                queue_id=live.queue_id, computed_at=clock.to_db(at), action_seq=live.seq,
                trigger=trigger, succeeded=True,
                model_versions=modelled and modelled["models"],
                libraries=modelled and modelled["libraries"])
            session.add(run)
            session.flush()
            session.add_all(Prediction(
                run_id=run.id, visit_id=r["visit_id"], method=r["method"], reason=r["reason"],
                point_minutes=r["point_minutes"], interval_lower=r["interval_lower"],
                interval_upper=r["interval_upper"], display_lower=r["display_lower"],
                display_upper=r["display_upper"],
                reference_time=clock.to_db(r["reference_time"]),
                start_from=clock.to_db(r["estimated_start_from"]),
                start_to=clock.to_db(r["estimated_start_to"]),
                patients_ahead=ahead[r["visit_id"]]) for r in rows)
            session.execute(update(QueueAction).where(
                QueueAction.queue_id == live.queue_id, QueueAction.run_after_id.is_(None),
                QueueAction.seq <= live.seq).values(run_after_id=run.id))
            self._commit(session)

    def _save_failed_run(self, live: LiveQueue, trigger: str, error: str) -> None:
        try:
            with self.sessions() as session:
                session.add(PredictionRun(
                    queue_id=live.queue_id, computed_at=clock.to_db(clock.now()),
                    action_seq=live.seq, trigger=trigger, succeeded=False, error=error))
                session.commit()
        except Exception:
            log.exception("could not record the failed recalculation")

    def _catch_up(self, doctor_id: str, day: date) -> None:
        """A retried request: recalculate if its action never got estimates."""
        if self.estimates(doctor_id, day)["missing_actions"]:
            self._recalculate(doctor_id, day, "retry")

    def refresh_today(self) -> list[str]:
        """Recalculate today's queues that have someone waiting or expected."""
        self._require_lock()
        today = clock.today()
        with self.sessions() as session:
            doctors = session.scalars(select(Queue.doctor_id).where(Queue.date == today)
                                      .order_by(Queue.doctor_id)).all()
        refreshed = []
        for doctor_id in doctors:
            with self._doctor_locks[doctor_id]:
                try:
                    with self.sessions() as session:
                        live = self._live(session, doctor_id, today)
                except Exception:
                    log.exception("cannot load the queue of doctor %s", doctor_id)
                    continue
                if not live.broken and queue_store.has_patients_to_estimate(live.manager):
                    self._recalculate(doctor_id, today, "refresh")
                    refreshed.append(doctor_id)
        return refreshed

    # ----- reading -------------------------------------------------------------------------

    def _existing(self, doctor_id: str, day: date) -> LiveQueue | None:
        """The live queue if anything has been saved for that day. Hold the doctor's lock."""
        live = self._cache.get((doctor_id, day))
        if live is not None:
            return live
        with self.sessions() as session:
            if queue_store.queue_row(session, doctor_id, day) is None:
                return None
            return self._live(session, doctor_id, day)

    def peek(self, doctor_id: str, day: date):
        """A copy of the live queue (None if nothing has been saved for that day)."""
        with self._doctor_locks[doctor_id]:
            self._require_lock()
            live = self._existing(doctor_id, day)
            return None if live is None else copy.deepcopy(live.manager)

    def view(self, doctor_id: str, day: date) -> dict:
        """The queue as staff see it, from the live queue. Changes nothing."""
        with self._doctor_locks[doctor_id]:
            self._require_lock()
            with self.sessions() as session:
                doctor = session.get(Doctor, doctor_id)
                if doctor is None:
                    raise NotFound("unknown doctor")
                working = schedules.schedule_for(session, doctor_id, day) is not None
                active = doctor.active
                live = self._existing(doctor_id, day)
                tokens = {} if live is None else dict(session.execute(
                    select(VisitRow.visit_id, VisitRow.token_number)
                    .where(VisitRow.queue_id == live.queue_id)).all())
            result = {"doctor_id": doctor_id, "date": day, "working": working,
                      "doctor_active": active, "doctor_status": None, "current_visit_id": None,
                      "next_visit_id": None, "next_due": None, "emergencies_pending": 0,
                      "on_emergency": False, "visits": []}
            if live is None:
                return result
            if live.broken:
                raise Unavailable(f"this queue is out of use: {live.broken}")
            now = clock.now()
            at = max(now, live.last_time or now)
            queue = copy.deepcopy(live.manager)
            if day == now.date():
                queue.advance_to(at)                     # due flags, on the copy only
                result["doctor_status"] = queue.availability(at)
                result["next_visit_id"] = queue.next_in_line(at)
                due = queue.next_due(at)
                if due is not None:
                    result["next_due"] = {"visit_id": due, "token_number": tokens.get(due),
                                          "booked_time": queue.visits[due].slot}
            ahead = queue_store.patients_ahead(queue, queue.waiting_visits(at),
                                               max(at, queue.schedule.shift_start))
            result.update(
                current_visit_id=queue.current and queue.current.visit_id,
                emergencies_pending=queue.emergencies_pending, on_emergency=queue.on_emergency)
            result["visits"] = [{
                "visit_id": v.visit_id, "token_number": tokens.get(v.visit_id),
                "patient_type": v.patient_type,
                "appointment_type": "Online" if v.online else "Walk-in", "booked_time": v.slot,
                "arrived_at": v.arrival, "status": queue_store.status(v),
                "no_show_flagged": v.no_show_flagged, "patients_ahead": ahead.get(v.visit_id)}
                for v in sorted(queue.visits.values(), key=lambda v: v.sequence)]
            return result

    def estimates(self, doctor_id: str, day: date) -> dict:
        """The latest successful estimates and whether they can still be shown. Only patients who
        are waiting in the live queue now are listed, with the number ahead of them now."""
        empty = {"computed_at": None, "out_of_date": True, "missing_actions": False, "rows": []}
        with self._doctor_locks[doctor_id]:
            self._require_lock()
            with self.sessions() as session:
                queue = queue_store.queue_row(session, doctor_id, day)
                if queue is None:
                    return empty
                runs = select(PredictionRun).where(PredictionRun.queue_id == queue.id) \
                    .order_by(PredictionRun.id.desc()).limit(1)
                latest = session.scalar(runs)
                good = session.scalar(runs.where(PredictionRun.succeeded))
                waiting_since = session.scalar(
                    select(QueueAction.at).where(
                        QueueAction.queue_id == queue.id,
                        QueueAction.seq > (good.action_seq if good else 0))
                    .order_by(QueueAction.seq).limit(1))
                rows = [] if good is None else session.scalars(
                    select(Prediction).where(Prediction.run_id == good.id)).all()
            live = self._existing(doctor_id, day)
            ahead = {}
            if live is not None and not live.broken:
                now = clock.now()
                at = max(now, live.last_time or now)
                waiting = set(live.manager.waiting_visits(at))
                ahead = queue_store.patients_ahead(
                    live.manager, [r.visit_id for r in rows if r.visit_id in waiting],
                    max(at, live.manager.schedule.shift_start))
            failed = bool(latest and not latest.succeeded) or bool(
                live and (live.recalculation_failed or live.broken))
        computed_at = None if good is None else clock.from_db(good.computed_at)
        return {
            "computed_at": computed_at,
            "out_of_date": is_out_of_date(clock.now(), computed_at, failed,
                                          clock.from_db(waiting_since), self.refresh_cfg),
            "missing_actions": waiting_since is not None,
            "rows": [{
                "visit_id": r.visit_id, "method": r.method, "reason": r.reason,
                "point_minutes": r.point_minutes, "interval_lower": r.interval_lower,
                "interval_upper": r.interval_upper, "display_lower": r.display_lower,
                "display_upper": r.display_upper, "patients_ahead": ahead[r.visit_id],
                "reference_time": clock.from_db(r.reference_time),
                "start_from": clock.from_db(r.start_from),
                "start_to": clock.from_db(r.start_to)}
                for r in sorted((r for r in rows if r.visit_id in ahead),
                                key=lambda r: (ahead[r.visit_id], r.visit_id))]}

    def patient_view(self, visit_id: str) -> dict:
        """What a patient may see about their own visit, and nothing else."""
        doctor_id, day, _ = self.locate(visit_id)
        with self._doctor_locks[doctor_id]:
            self._require_lock()
            live = self._existing(doctor_id, day)
            if live is None or live.broken:
                raise Unavailable("this queue is out of use")
            visit = live.manager.visits[visit_id]
            with self.sessions() as session:
                token = session.get(VisitRow, visit_id).token_number
            now = clock.now()
            at = max(now, live.last_time or now)
            state = queue_store.status(visit)
            ahead = None
            if state == "waiting":
                ahead = queue_store.patients_ahead(
                    live.manager, [visit_id],
                    max(at, live.manager.schedule.shift_start))[visit_id]
            estimates = self.estimates(doctor_id, day)
        row = next((r for r in estimates["rows"] if r["visit_id"] == visit_id), None)
        shown = None
        if row is not None and not estimates["out_of_date"] and row["start_from"] is not None:
            shown = {"from": f"{row['start_from']:%H:%M}", "to": f"{row['start_to']:%H:%M}"}
        return {"token_number": token, "status": state, "booked_time": visit.slot,
                "waiting_range": shown, "patients_ahead": ahead,
                "last_updated": estimates["computed_at"],
                "rough_estimate": shown is not None and row["method"] == "rule_based"}


def _digest(actor: Actor, doctor_id: str, day: date, action: str, args: dict) -> str:
    content = [actor.user_id, doctor_id, day.isoformat(), action, args]
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
