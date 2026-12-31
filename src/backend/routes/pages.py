"""The pages: the built staff app under /app, and the patient page.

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

_NOT_BUILT = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Your visit - WaitWise</title></head>
<body><main>
<h1>Page not available</h1>
<p>Please ask the reception desk about your visit.</p>
</main></body></html>"""

router = APIRouter()


@router.get("/")
def root() -> RedirectResponse:
    return RedirectResponse("/app/")


@router.get("/patient/{rest:path}")
def patient_page() -> HTMLResponse:
    """The same page for every address under /patient/: its script reads the code from the
    address and asks GET /p/{code}, or says the link is not valid. The address is never read,
    stored or logged here (the access log records only the path template), and no session is
    looked at, so a staff cookie has no effect."""
    page = DIST / "patient.html"
    return HTMLResponse(page.read_text(encoding="utf-8") if page.is_file() else _NOT_BUILT)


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
