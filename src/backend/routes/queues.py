"""Viewing queues, and what nurses and doctors do with them. Queue actions are always for
today: the server, not the request, says when something happens."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Request

from src.backend import clock, schemas
from src.backend.auth import Identity
from src.backend.routes.common import CARE, STAFF_VIEW, actor, allow

router = APIRouter()
_FAILED = "model prediction failed"


@router.get("/doctors")
def doctors(request: Request, who: Identity = Depends(allow(*STAFF_VIEW))) -> list[dict]:
    only = who.doctor_id if who.role == "Doctor" else None
    return request.app.state.admin.list_doctors(only)


@router.get("/queues/{doctor_id}/{day}")
def queue(doctor_id: schemas.PathDoctorId, day: date, request: Request,
          who: Identity = Depends(allow(*STAFF_VIEW))) -> dict:
    registry = request.app.state.registry
    today = clock.today()
    last = today + timedelta(days=registry.booking["max_days_ahead"])
    return {**registry.view(doctor_id, day), "today": today.isoformat(),
            "last_bookable_day": last.isoformat()}


@router.get("/predictions/{doctor_id}/{day}")
def predictions(doctor_id: schemas.PathDoctorId, day: date, request: Request,
                who: Identity = Depends(allow(*STAFF_VIEW))) -> dict:
    registry = request.app.state.registry
    registry.view(doctor_id, day)                        # 404 for an unknown doctor
    result = registry.estimates(doctor_id, day)
    del result["missing_actions"]
    for row in result["rows"]:                           # never pass on internal error text
        if row["reason"] and row["reason"].startswith(_FAILED):
            row["reason"] = _FAILED
    return result


def _do(request: Request, who: Identity, doctor_id: schemas.PathDoctorId, action: str,
        body: schemas.Action, **args) -> dict:
    return request.app.state.registry.execute(doctor_id, clock.today(), action, args, actor(who),
                                              body.request_id)


@router.post("/queues/{doctor_id}/call-next")
def call_next(doctor_id: schemas.PathDoctorId, body: schemas.OnPatient, request: Request,
              who: Identity = Depends(allow(*CARE))) -> dict:
    return _do(request, who, doctor_id, "call_next", body, visit_id=body.visit_id)


@router.post("/queues/{doctor_id}/call-out-of-order")
def call_out_of_order(doctor_id: schemas.PathDoctorId, body: schemas.OutOfOrder, request: Request,
                      who: Identity = Depends(allow(*CARE))) -> dict:
    return _do(request, who, doctor_id, "call_out_of_order", body, visit_id=body.visit_id,
               reason=body.reason)


@router.post("/queues/{doctor_id}/finish-consultation")
def finish_consultation(doctor_id: schemas.PathDoctorId, body: schemas.OnPatient, request: Request,
                        who: Identity = Depends(allow(*CARE))) -> dict:
    return _do(request, who, doctor_id, "finish_consultation", body, visit_id=body.visit_id)


def _simple(path: str, action: str) -> None:
    def endpoint(doctor_id: schemas.PathDoctorId, body: schemas.Action, request: Request,
                 who: Identity = Depends(allow(*CARE))) -> dict:
        return _do(request, who, doctor_id, action, body)
    router.add_api_route("/queues/{doctor_id}/" + path, endpoint, methods=["POST"], name=action)


_simple("emergencies/report", "report_emergency")
_simple("emergencies/start", "start_emergency")
_simple("emergencies/finish", "finish_emergency")
_simple("availability/unavailable", "report_unavailable")
_simple("availability/available", "report_available")
