"""The pages: the built staff app under /app, and the 4B patient page's placeholder.

These are not the JSON API: they return HTML (or files from the frontend's build) for a
browser to load directly. Keeping them in their own module keeps the API routers API-only.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from src.backend.settings import ROOT

log = logging.getLogger(__name__)

DIST = ROOT / "src" / "frontend" / "dist"

_COMING_SOON = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>WaitWise</title></head>
<body><main>
<h1>Coming soon</h1>
<p>This page is not ready yet. Please ask the reception desk about your waiting status.</p>
</main></body></html>"""

router = APIRouter()


@router.get("/")
def root() -> RedirectResponse:
    return RedirectResponse("/app/")


@router.get("/patient/{code}")
def patient_page(code: str) -> HTMLResponse:
    """A placeholder until 4B. `code` is never read, stored or logged: the route's own access
    log line records only this path template, never the real value."""
    del code
    return HTMLResponse(_COMING_SOON)


def mount_frontend(app) -> bool:
    """Serve the built staff app (`src/frontend/dist`) under /app, with a single-page-app
    fallback: any path under /app that is not a real file gets index.html, so the client-side
    router can handle it. Returns whether a build was found; the API must start either way."""
    index_file = DIST / "index.html"
    if not index_file.is_file():
        log.warning("src/frontend/dist not found; /app is not served (build the frontend first)")
        return False
    index_html = index_file.read_text(encoding="utf-8")
    root_dir = DIST.resolve()

    @app.get("/app")
    def app_bare() -> RedirectResponse:
        return RedirectResponse("/app/")

    @app.get("/app/{rest:path}")
    def app_page(rest: str):
        if rest:
            try:
                candidate = (DIST / rest).resolve()
            except (ValueError, OSError):
                # A NUL byte or other value no filesystem path can hold: not a real file, and
                # not a client-side route either -- a clean 404, never a crash.
                raise HTTPException(status_code=404) from None
            if candidate.is_file() and candidate.is_relative_to(root_dir):
                return FileResponse(candidate)
        return HTMLResponse(index_html)

    return True
