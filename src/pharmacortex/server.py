"""Single local server: API under /api, built frontend (frontend/dist) at /, with a strict CSP for the SPA.
Run: uvicorn pharmacortex.server:app --host 127.0.0.1 --port 8000"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse

from .api.main import create_app
from .api.settings import ROOT

DIST = ROOT / "frontend" / "dist"
SPA_CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; "
           "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def create_server() -> FastAPI:
    root = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    root.mount("/api", create_app())

    @root.middleware("http")
    async def headers(request: Request, call_next: Callable) -> Any:
        resp = await call_next(request)
        if not request.url.path.startswith("/api"):
            resp.headers.update({"Content-Security-Policy": SPA_CSP, "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"})
        return resp

    @root.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> Any:
        if not DIST.exists():
            return JSONResponse({"error": {"code": 404, "message": "frontend not built (npm run build in frontend/)"}}, status_code=404)
        target = (DIST / path).resolve()
        if path and target.is_file() and DIST.resolve() in target.parents:     # no path traversal outside dist
            return FileResponse(target)
        return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-store"})

    return root


app = create_server()
