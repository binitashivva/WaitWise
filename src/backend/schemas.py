"""Request bodies. Unknown fields are refused everywhere; no body names a user or a role
for the person making the request."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator

RequestId = Annotated[str, StringConstraints(min_length=8, max_length=64,
                                             pattern=r"^[A-Za-z0-9_-]+$")]
DoctorId = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9-]{3,32}$")]
# The same shapes, for use as *path* parameters (FastAPI/pydantic validates these too, so a
# NUL byte or any other stray character in the URL is refused before it reaches the database).
VisitId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9-]{1,64}$")]
ShortText = Annotated[str, StringConstraints(max_length=64)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
PathDoctorId = DoctorId
PathVisitId = VisitId


def _no_nul(value):
    """Walk a request body (or a path/query value) and refuse any string with a NUL byte: the
    database driver refuses one too, but only once the action has already been accepted."""
    if isinstance(value, str) and "\x00" in value:
        raise ValueError("text may not contain a NUL character")
    if isinstance(value, dict):
        for item in value.values():
            _no_nul(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _no_nul(item)
    return value


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _reject_nul_bytes(cls, data):
        return _no_nul(data)


class Login(Body):
    username: ShortText
    password: Annotated[str, StringConstraints(max_length=128)]


class Action(Body):
    request_id: RequestId


class WalkIn(Action):
    doctor_id: DoctorId
    patient_type: ShortText | None = None


class Booking(WalkIn):
    slot: datetime


class OnPatient(Action):
    visit_id: VisitId                   # the patient the staff member is looking at


class OutOfOrder(OnPatient):
    reason: Reason


class Hours(Body):
    shift_start: ShortText
    shift_end: ShortText
    breaks: Annotated[list[tuple[ShortText, ShortText]], Field(max_length=10)]


class ScheduleChange(Action):
    hours: Hours | None                 # required; null means not a working day


class NewUser(Body):
    username: ShortText
    password: Annotated[str, StringConstraints(max_length=128)]
    role: ShortText
    doctor_id: DoctorId | None = None


class UserChange(Body):
    password: Annotated[str, StringConstraints(max_length=128)] | None = None
    role: ShortText | None = None
    doctor_id: DoctorId | None = None
    active: StrictBool | None = None


class NewDoctor(Body):
    doctor_id: DoctorId
    specialization: ShortText


class DoctorChange(Body):
    active: StrictBool
