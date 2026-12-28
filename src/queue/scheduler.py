"""Doctor shift and break timing (build step 8; spec 3.6, 6.2C).

A Schedule is the day's fixed, known-in-advance plan: shift hours and scheduled breaks
(ward round, lunch). Ad hoc unavailability (doctor called away, an emergency) is runtime
state the queue manager tracks itself in queue_manager.py, because the real system never
knows in advance how long an unplanned absence will last (see QueueManager.report_unavailable).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Schedule:
    shift_start: datetime
    shift_end: datetime
    # Each pair is (start, end); e.g. ward round and lunch. Order does not matter.
    breaks: list[tuple[datetime, datetime]] = field(default_factory=list)

    def is_on_break(self, now: datetime) -> bool:
        return any(start <= now < end for start, end in self.breaks)

    def current_break_end(self, now: datetime) -> datetime | None:
        return next((end for start, end in self.breaks if start <= now < end), None)

    def next_break_start(self, now: datetime) -> datetime | None:
        return next((start for start, _ in self.breaks if start > now), None)

    def has_started(self, now: datetime) -> bool:
        """Whether the shift has begun. The shift's end is not enforced: a doctor finishes
        their queue even if it runs over (approved simulation default, carried over here)."""
        return now >= self.shift_start
