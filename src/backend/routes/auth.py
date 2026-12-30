"""Logging in and out."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from src.backend import clock, schemas
from src.backend.auth import Identity, LoginFailed, TooManyAttempts
from src.backend.routes.common import COOKIE, ApiError, signed_in

router = APIRouter()


@router.post("/auth/login")
def login(body: schemas.Login, request: Request, response: Response) -> dict:
    accounts = request.app.state.accounts
    address = request.client.host if request.client else "unknown"
    try:
        token, who = accounts.login(body.username, body.password, address)
    except LoginFailed:
        raise ApiError(401, "login_failed", "wrong username or password, or the account is "
                                            "locked or inactive") from None
    except TooManyAttempts:
        raise ApiError(429, "too_many_attempts", "too many failed logins; try later") from None
    response.set_cookie(COOKIE, token, max_age=accounts.session_cfg["max_hours"] * 3600,
                        httponly=True, samesite="strict", path="/",
                        secure=accounts.session_cfg["cookie_secure"])
    return _who(who)


@router.post("/auth/logout")
def logout(request: Request, response: Response, who: Identity = Depends(signed_in)) -> dict:
    request.app.state.accounts.logout(request.cookies[COOKIE])
    response.delete_cookie(COOKIE, path="/")
    return {"logged_out": True}


@router.get("/auth/me")
def me(who: Identity = Depends(signed_in)) -> dict:
    return _who(who)


def _who(who: Identity) -> dict:
    return {"username": who.username, "role": who.role, "doctor_id": who.doctor_id,
            "csrf_token": who.csrf_token, "today": clock.today().isoformat()}
