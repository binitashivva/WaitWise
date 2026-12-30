"""Who is asking, and whether they may. The user and role come only from the session."""

from __future__ import annotations

import hmac

from fastapi import Request

from src.backend.auth import Identity
from src.backend.queue_registry import Actor

COOKIE = "waitwise_session"
CSRF_HEADER = "X-CSRF-Token"
AUTO_REFRESH_HEADER = "X-Auto-Refresh"
STAFF_VIEW = ("Reception", "Nurse", "Doctor")
CARE = ("Nurse", "Doctor")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def signed_in(request: Request) -> Identity:
    """A live session, and for anything that changes data, its CSRF token. A GET carrying the
    auto-refresh header is a background poll and does not count as user activity; the header is
    ignored on anything else, so a write always keeps the session alive."""
    automatic = (request.method in ("GET", "HEAD")
                and AUTO_REFRESH_HEADER in request.headers)
    who = request.app.state.accounts.identify(request.cookies.get(COOKIE), real=not automatic)
    if who is None:
        raise ApiError(401, "not_logged_in", "log in to continue")
    if request.method not in ("GET", "HEAD"):
        sent = request.headers.get(CSRF_HEADER, "")
        if not hmac.compare_digest(sent.encode(), who.csrf_token.encode()):
            raise ApiError(403, "csrf", "the security token is missing or wrong; reload the page")
    return who


def allow(*roles: str):
    """A dependency admitting these roles; a Doctor only for their own doctor_id."""
    def dependency(request: Request) -> Identity:
        who = signed_in(request)
        doctor_id = request.path_params.get("doctor_id")
        if who.role not in roles or (
                who.role == "Doctor" and doctor_id is not None and doctor_id != who.doctor_id):
            raise ApiError(403, "forbidden", "your role does not allow this")
        return who
    return dependency


def actor(who: Identity) -> Actor:
    return Actor(who.user_id, who.role)
