"""The FastAPI application.

Errors have one shape, {"error": {"code", "message"}}, and never carry internal error text.
Nothing logs a request's path, only the route's template, so link codes stay out of the logs.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from functools import partial

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from src.backend import patient_link, settings
from src.backend.actions import ActionRejected, StaleNextPatient
from src.backend.admin import Administration
from src.backend.auth import Accounts
from src.backend.queue_registry import (NotFound, QueueRegistry, RequestIdReused, SaveFailed,
                                        Unavailable)
from src.backend.refresh import Refresher
from src.backend.routes import admin, auth, pages, patient, queues, visits
from src.backend.routes.common import ApiError
from src.data.generator import load_config

log = logging.getLogger("waitwise")

MAX_BODY_BYTES = 64 * 1024
HOSTS = ["127.0.0.1", "localhost"]
NO_TELEMETRY = {"tracing": False, "metrics": False, "logs": False, "operation_spans": False,
                "auto_configure": False}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; "
      "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
           "X-Content-Type-Options": "nosniff", "Content-Security-Policy": CSP}
QUERY_ALLOWED = {"/admin/audit/actions": {"before_id", "limit"},
                 "/admin/audit/changes": {"before_id", "limit"}}
NO_BODY = {"/auth/logout"}
PAGE_PREFIXES = ("/app", "/patient")              # browser-navigated pages, not the JSON API


def _error(status: int, code: str, message: str, **extra) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message, **extra}}, status_code=status)


def create_app(engine, service, link_secret: str, cfg: dict | None = None,
               app_cfg: dict | None = None) -> FastAPI:
    secret = patient_link.check_secret(link_secret)
    cfg = cfg or settings.config()
    registry = QueueRegistry(
        engine, service, app_cfg or load_config(settings.APP_CONFIG), cfg,
        link_hash=lambda visit_id, version: patient_link.hash_code(
            patient_link.code(secret, visit_id, version)))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        registry.start()                              # takes the one-server lock
        refresher = Refresher(registry, cfg["refresh"]["interval_seconds"])
        refresher.start()
        app.state.refresher = refresher
        try:
            yield
        finally:
            refresher.stop()
            registry.close()

    app = FastAPI(title="WaitWise", lifespan=lifespan, telemetry=NO_TELEMETRY, docs_url=None,
                  redoc_url=None, openapi_url=None, redirect_slashes=False)
    app.state.registry = registry
    app.state.accounts = Accounts(registry.sessions, cfg)
    app.state.admin = Administration(
        registry, list(load_config(settings.DATA_CONFIG)["specialties"]))
    app.state.link_secret = secret
    for module in (auth, queues, visits, admin, patient, pages):
        app.include_router(module.router)
    pages.mount_frontend(app)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        try:
            response = _refusal(request) or await call_next(request)
        except Exception:
            log.exception("a request failed")
            response = _error(500, "internal", "something went wrong on the server")
        response.headers.update(HEADERS)
        route = request.scope.get("route")
        log.info("%s %s %s", request.method, getattr(route, "path", "(unmatched)"),
                 response.status_code)
        return response

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=HOSTS)

    def handler(status: int, code: str, message: str | None, request: Request, exc: Exception):
        return _error(status, code, message or str(exc))

    # Messages of rejected actions are written for staff; all others are fixed text.
    for kind, status, code, message in (
            (StaleNextPatient, 409, "stale_next_patient", None),
            (ActionRejected, 409, "rejected", None),
            (NotFound, 404, "not_found", None),
            (RequestIdReused, 409, "request_id_reused",
             "this request_id was used for something else; use a new one"),
            (SaveFailed, 503, "not_confirmed",
             "not confirmed as saved; retry with the same request_id"),
            (Unavailable, 503, "unavailable",
             "the server cannot do this just now; try again"),
            (SQLAlchemyError, 503, "unavailable",
             "the server cannot do this just now; try again")):
        app.add_exception_handler(kind, partial(handler, status, code, message))

    @app.exception_handler(ApiError)
    def api_error(request: Request, exc: ApiError):
        return _error(exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    def invalid(request: Request, exc: RequestValidationError):
        # Only where the problem is: the values sent (a password, say) are not repeated.
        fields = sorted({".".join(str(part) for part in error["loc"][:4])
                         for error in exc.errors()})
        return _error(422, "invalid_request", "the request is not valid", fields=fields)

    @app.exception_handler(HTTPException)
    def http_error(request: Request, exc: HTTPException):
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code,
                                                                "invalid_request")
        return _error(exc.status_code, code, code.replace("_", " "))

    return app


def _refusal(request: Request) -> JSONResponse | None:
    """Unknown query parameters, oversized bodies, and bodies where none is expected. Done
    here so that these answers have the usual shape and headers."""
    path = request.url.path
    if path != "/" and not path.startswith(PAGE_PREFIXES) \
            and set(request.query_params) - QUERY_ALLOWED.get(path, set()):
        return _error(422, "invalid_request", "unknown query parameter")
    length = request.headers.get("content-length", "0")
    if "transfer-encoding" in request.headers or not length.isdigit():
        return _error(422, "invalid_request", "send the body with its Content-Length")
    if int(length) > MAX_BODY_BYTES:
        return _error(413, "too_large", "the request is too large")
    if int(length) and (request.method in ("GET", "HEAD") or path in NO_BODY):
        return _error(422, "invalid_request", "this request takes no body")
    return None
