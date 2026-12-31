"""Admin: staff accounts, doctors, hours and the audit history. No live queues."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request

from src.backend import schemas
from src.backend.auth import Identity
from src.backend.routes.common import actor, allow

router = APIRouter()
admin = allow("Admin")
Limit = Annotated[int, Query(ge=1, le=500)]
Weekday = Annotated[int, Path(ge=0, le=6)]            # Monday is 0


@router.get("/admin/users")
def users(request: Request, who: Identity = Depends(admin)) -> list[dict]:
    return request.app.state.accounts.list_users()


@router.post("/admin/users")
def create_user(body: schemas.NewUser, request: Request,
                who: Identity = Depends(admin)) -> dict:
    return request.app.state.accounts.create_user(who.user_id, body.username, body.password,
                                                  body.role, body.doctor_id)


@router.patch("/admin/users/{user_id}")
def change_user(user_id: int, body: schemas.UserChange, request: Request,
                who: Identity = Depends(admin)) -> dict:
    changes = body.model_dump(exclude_unset=True)
    return request.app.state.accounts.update_user(who.user_id, user_id, changes)


@router.get("/admin/specialties")
def specialties(request: Request, who: Identity = Depends(admin)) -> list[str]:
    return request.app.state.admin.specialties


@router.get("/admin/doctors")
def doctors(request: Request, who: Identity = Depends(admin)) -> list[dict]:
    return request.app.state.admin.list_doctors()


@router.post("/admin/doctors")
def create_doctor(body: schemas.NewDoctor, request: Request,
                  who: Identity = Depends(admin)) -> dict:
    return request.app.state.admin.create_doctor(who.user_id, body.doctor_id, body.specialization)


@router.patch("/admin/doctors/{doctor_id}")
def change_doctor(doctor_id: schemas.PathDoctorId, body: schemas.DoctorChange, request: Request,
                  who: Identity = Depends(admin)) -> dict:
    return request.app.state.admin.set_doctor_active(who.user_id, doctor_id, body.active)


@router.get("/admin/schedules/{doctor_id}")
def schedule(doctor_id: schemas.PathDoctorId, request: Request,
            who: Identity = Depends(admin)) -> dict:
    return request.app.state.admin.schedule(doctor_id)


@router.put("/admin/schedules/{doctor_id}/weekly/{weekday}")
def set_weekly(doctor_id: schemas.PathDoctorId, weekday: Weekday, body: schemas.ScheduleChange,
               request: Request,
               who: Identity = Depends(admin)) -> dict:
    hours = body.hours and body.hours.model_dump(mode="json")
    kept = request.app.state.registry.set_weekly_hours(doctor_id, weekday, hours, actor(who),
                                                       body.request_id)
    return {"dates_with_a_queue": kept}


@router.put("/admin/schedules/{doctor_id}/dates/{day}")
def set_date(doctor_id: schemas.PathDoctorId, day: date, body: schemas.ScheduleChange,
            request: Request,
             who: Identity = Depends(admin)) -> dict:
    hours = body.hours and body.hours.model_dump(mode="json")
    request.app.state.registry.set_schedule(doctor_id, day, hours, actor(who), body.request_id)
    return {"saved": True}


@router.get("/admin/audit/actions")
def audit_actions(request: Request, before_id: int | None = None, limit: Limit = 100,
                  who: Identity = Depends(admin)) -> list[dict]:
    return request.app.state.admin.audit_actions(before_id, limit)


@router.get("/admin/audit/changes")
def audit_changes(request: Request, before_id: int | None = None, limit: Limit = 100,
                  who: Identity = Depends(admin)) -> list[dict]:
    return request.app.state.admin.audit_changes(before_id, limit)
