"""Reception: registering, booking and everything about a patient who is not yet being seen."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Request

from src.backend import clock, patient_link, schemas
from src.backend.auth import Identity
from src.backend.routes.common import ApiError, actor, allow

router = APIRouter()
reception = allow("Reception")


def _link(request: Request, visit_id: str, version: int) -> str:
    return "/p/" + patient_link.code(request.app.state.link_secret, visit_id, version)


def _add(request: Request, who: Identity, day: date, action: str, body: schemas.WalkIn,
         **args) -> dict:
    registry = request.app.state.registry
    result = registry.execute(body.doctor_id, day, action,
                              {"patient_type": body.patient_type, **args}, actor(who),
                              body.request_id)
    version = registry.locate(result["visit_id"])[2]
    return {**result, "patient_link": _link(request, result["visit_id"], version)}


@router.post("/visits/walk-ins")
def walk_in(body: schemas.WalkIn, request: Request, who: Identity = Depends(reception)) -> dict:
    return _add(request, who, clock.today(), "register_walk_in", body)


@router.post("/visits/bookings")
def book(body: schemas.Booking, request: Request, who: Identity = Depends(reception)) -> dict:
    try:
        slot = body.slot if body.slot.tzinfo is None else clock.from_db(body.slot)
    except OverflowError:
        raise ApiError(422, "invalid_request", "the slot is out of range") from None
    return _add(request, who, slot.date(), "book_online", body, slot=slot.isoformat())


def _on_visit(path: str, action: str) -> None:
    def endpoint(visit_id: schemas.PathVisitId, body: schemas.Action, request: Request,
                 who: Identity = Depends(reception)) -> dict:
        registry = request.app.state.registry
        doctor_id, day, _ = registry.locate(visit_id)
        return registry.execute(doctor_id, day, action, {"visit_id": visit_id}, actor(who),
                                body.request_id)
    router.add_api_route("/visits/{visit_id}/" + path, endpoint, methods=["POST"], name=action)


_on_visit("arrive", "mark_arrived")
_on_visit("cancel", "cancel")
_on_visit("confirm-no-show", "confirm_no_show")
_on_visit("restore-no-show", "restore_no_show")


@router.post("/visits/{visit_id}/new-link")
def new_link(visit_id: schemas.PathVisitId, body: schemas.Action, request: Request,
             who: Identity = Depends(reception)) -> dict:
    version = request.app.state.registry.new_link(visit_id, actor(who), body.request_id)
    return {"visit_id": visit_id, "patient_link": _link(request, visit_id, version)}
