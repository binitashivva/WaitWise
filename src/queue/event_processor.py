"""Applies staff/system events to a QueueManager and times snapshots around them
(build step 8; spec 3.4, 3.7).

A "tick" is every event that happens at the same instant. Within a tick: apply every
event first, snapshot anyone who newly entered the queue (their queue-entry snapshot,
taken before the next patient is called), let the caller decide whether to call someone
(this module never calls `dispatch_next` or `start_consultation` itself), then snapshot
every other still-waiting visit if anything was logged this tick -- so their
"patients ahead" etc. reflect what just happened.
"""

from __future__ import annotations

from datetime import datetime

from src.queue.queue_manager import QueueManager


class EventProcessor:
    def __init__(self, manager: QueueManager):
        self.manager = manager
        self._now: datetime | None = None
        self._events_before_tick = 0
        self._entered: list[str] = []

    def begin_tick(self, now: datetime) -> None:
        self._now = now
        # Captured before advance_to, so a no-show flag that fires exactly now still counts as
        # "something happened this tick" for snapshot_others.
        self._events_before_tick = len(self.manager.events)
        self.manager.advance_to(now)
        self._entered = []

    # ----- pass-through actions within the current tick -------------------------------------

    def book_online(self, visit_id, patient_type, slot, sequence, actor="Reception"):
        return self.manager.book_online(visit_id, patient_type, slot, sequence, self._now, actor)

    def register_walk_in(self, visit_id, patient_type, sequence, actor="Reception"):
        visit = self.manager.register_walk_in(visit_id, patient_type, sequence, self._now, actor)
        self._entered.append(visit_id)   # a walk-in enters the queue the instant they register
        return visit

    def arrive(self, visit_id, actor="Reception"):
        self.manager.mark_arrived(visit_id, self._now, actor)
        self._entered.append(visit_id)

    def cancel(self, visit_id, actor="Reception"):
        self.manager.cancel(visit_id, self._now, actor)

    def confirm_no_show(self, visit_id, actor="Reception"):
        self.manager.confirm_no_show(visit_id, self._now, actor)

    def restore_no_show(self, visit_id, actor="Reception"):
        self.manager.restore_no_show(visit_id, self._now, actor)

    def report_unavailable(self, actor="Doctor"):
        self.manager.report_unavailable(self._now, actor)

    def report_available(self, actor="Doctor"):
        self.manager.report_available(self._now, actor)

    def report_emergency(self, actor="Doctor"):
        self.manager.report_emergency(self._now, actor)

    def start_emergency(self, actor="Doctor"):
        self.manager.start_emergency(self._now, actor)

    def finish_emergency(self, actor="Doctor"):
        self.manager.finish_emergency(self._now, actor)

    def start_consultation(self, visit_id, actor="Nurse", reason=None):
        return self.manager.start_consultation(visit_id, self._now, actor, reason)

    def finish_consultation(self, actor="Doctor"):
        self.manager.finish_consultation(self._now, actor)

    def dispatch_next(self, actor="Nurse"):
        """Not called automatically by this class; here only so a caller driving a whole tick
        through the processor does not also need a direct reference to the manager."""
        return self.manager.dispatch_next(self._now, actor)

    # ----- snapshot timing ----------------------------------------------------------------

    def entry_snapshots(self) -> dict[str, dict]:
        """Queue-entry snapshots for everyone who entered this tick, taken now, before any
        call is made."""
        return {vid: self.manager.snapshot(vid, self._now)
               for vid in self._entered if self.manager.is_waiting(vid, self._now)}

    def snapshot_others(self) -> dict[str, dict]:
        """Every other still-waiting visit, if anything was logged this tick (including a call
        made since entry_snapshots was taken). Call after any dispatch decision for this tick."""
        if len(self.manager.events) <= self._events_before_tick:
            return {}
        exclude = set(self._entered)
        return {vid: self.manager.snapshot(vid, self._now)
               for vid in self.manager.waiting_visits(self._now) if vid not in exclude}
