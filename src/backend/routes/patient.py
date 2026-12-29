"""The patient link: no login, read-only, one visit."""

from __future__ import annotations

from fastapi import APIRouter, Request

from src.backend import clock, patient_link
from src.backend.routes.common import ApiError

router = APIRouter()


@router.get("/p/{code}")
def patient(code: str, request: Request) -> dict:
    visit_id = None
    if len(code) <= 64:
        visit_id = request.app.state.registry.visit_for_link(patient_link.hash_code(code),
                                                             clock.now())
    if visit_id is None:                     # wrong, expired and replaced all look the same
        raise ApiError(404, "link_not_valid", "this link is not valid")
    return request.app.state.registry.patient_view(visit_id)
