"""Apply one staff (or system) action to a QueueManager.

The same function serves live requests and the replay that rebuilds a queue, so the two cannot
differ. Arguments are JSON-friendly, as stored in queue_actions.args.
"""

from __future__ import annotations

from datetime import datetime

from src.backend import clock
from src.queue.queue_manager import QueueError, QueueManager
from src.queue.scheduler import Schedule


class ActionRejected(Exception):
    """An action that cannot happen now; the message is safe to show staff."""


class StaleNextPatient(ActionRejected):
    """The patient the staff member saw as next is no longer next."""


def make_schedule(shift_start: str, shift_end: str, breaks: list) -> Schedule:
    return Schedule(shift_start=clock.from_text(shift_start), shift_end=clock.from_text(shift_end),
                    breaks=[(clock.from_text(a), clock.from_text(b)) for a, b in breaks])


def _call_next(queue: QueueManager, args: dict, at: datetime, role: str) -> None:
    expected = queue.next_in_line(at)
    if expected is None or expected != args["visit_id"]:
        raise StaleNextPatient("the next patient has changed; refresh the queue and try again")
    queue.start_consultation(expected, at, actor=role)


def _call_out_of_order(queue: QueueManager, args: dict, at: datetime, role: str) -> None:
    if not (args.get("reason") or "").strip():
        raise ActionRejected("calling out of order needs a reason")
    queue.start_consultation(args["visit_id"], at, actor=role, reason=args["reason"])


def _finish_consultation(queue: QueueManager, args: dict, at: datetime, role: str) -> None:
    if queue.current is None or queue.current.visit_id != args["visit_id"]:
        raise ActionRejected("that patient is not the one in consultation")
    queue.finish_consultation(at, actor=role)


def _change_schedule(queue: QueueManager, args: dict, at: datetime, role: str) -> None:
    queue.advance_to(at)
    queue.schedule = make_schedule(args["shift_start"], args["shift_end"], args["breaks"])


def _book_online(queue, args, at, role):
    queue.book_online(args["visit_id"], args["patient_type"], clock.from_text(args["slot"]),
                      args["sequence"], at, actor=role)


def _register_walk_in(queue, args, at, role):
    queue.register_walk_in(args["visit_id"], args["patient_type"], args["sequence"], at, actor=role)


def _on_visit(method: str):
    return lambda queue, args, at, role: getattr(queue, method)(args["visit_id"], at, actor=role)


def _plain(method: str):
    return lambda queue, args, at, role: getattr(queue, method)(at, actor=role)


ACTIONS = {
    "book_online": _book_online,
    "register_walk_in": _register_walk_in,
    "mark_arrived": _on_visit("mark_arrived"),
    "cancel": _on_visit("cancel"),
    "confirm_no_show": _on_visit("confirm_no_show"),
    "restore_no_show": _on_visit("restore_no_show"),
    "report_unavailable": _plain("report_unavailable"),
    "report_available": _plain("report_available"),
    "report_emergency": _plain("report_emergency"),
    "start_emergency": _plain("start_emergency"),
    "finish_emergency": _plain("finish_emergency"),
    "call_next": _call_next,
    "call_out_of_order": _call_out_of_order,
    "finish_consultation": _finish_consultation,
    "change_schedule": _change_schedule,
    "advance_to": lambda queue, args, at, role: queue.advance_to(at),   # due no-show flags
}


def apply(queue: QueueManager, action: str, args: dict, at: datetime, role: str) -> None:
    try:
        ACTIONS[action](queue, args, at, role)
    except QueueError as exc:
        raise ActionRejected(str(exc)) from exc
