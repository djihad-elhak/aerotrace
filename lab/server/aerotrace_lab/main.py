from __future__ import annotations

import logging
import re
import time
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .assistant import assistant
from .db import get_engine
from .deps import SAFE_METHODS
from .metrics import observe
from .regulations import regulations
from .routers import assistant as assistant_routes
from .routers import auth, documents, experiments, questions, regulation, trace, workspaces
from .settings import get_settings

log = logging.getLogger("aerotrace_lab")
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")  # fmt: skip
JSON_LIMIT = 6 * 1024 * 1024


@asynccontextmanager
async def lifespan(_: FastAPI):
    await run_in_threadpool(regulations)
    await run_in_threadpool(assistant)
    yield


def create_app() -> FastAPI:
    cfg = get_settings()
    docs = None if cfg.production else "/api/docs"
    app = FastAPI(title="AeroTrace Lab", version="0.1.0", lifespan=lifespan, docs_url=docs, redoc_url=None,
                  openapi_url=docs and "/api/openapi.json")  # fmt: skip
    origin = urlsplit(cfg.public_url)
    if cfg.production:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=[origin.hostname, "127.0.0.1"])

    @app.middleware("http")
    async def protect(request: Request, call_next):
        start = time.perf_counter()
        blocked = _reject(request, f"{origin.scheme}://{origin.netloc}", cfg.production)
        if cfg.demo and not blocked:
            blocked = _read_only(request)
        response = blocked or await call_next(request)
        h = response.headers
        path = request.url.path
        observe(request, response.status_code, time.perf_counter() - start)
        if not path.startswith("/api/docs"):
            h["Content-Security-Policy"] = CSP
        h["X-Content-Type-Options"] = "nosniff"
        h["X-Frame-Options"] = "DENY"
        h["Referrer-Policy"] = "no-referrer"
        h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
        h["Cross-Origin-Opener-Policy"] = "same-origin"
        h["Cross-Origin-Resource-Policy"] = "same-origin"
        if cfg.production:
            h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if path.startswith("/api/"):
            h["Cache-Control"] = "no-store"
            log.info("%s %s %s %.0fms", request.method, path, response.status_code,
                     (time.perf_counter() - start) * 1000)  # fmt: skip
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, e: RequestValidationError):
        first = e.errors()[0]
        field = next(
            (str(x) for x in reversed(first["loc"]) if isinstance(x, str) and x != "body"), ""
        )
        message = first["msg"].removeprefix("Value error, ")
        return JSONResponse(
            {"detail": f"{field}: {message}" if field else message, "field": field}, 422
        )

    @app.exception_handler(Exception)
    async def crash(request: Request, e: Exception):
        log.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "Something went wrong on the server. Try again."}, 500)

    for r in (
        auth.router,
        workspaces.router,
        questions.router,
        experiments.router,
        experiments.ingest,
        regulation.router,
        assistant_routes.router,
        documents.router,
        trace.router,
    ):
        app.include_router(r)

    @app.get("/api/health")
    def health() -> dict:
        with get_engine().connect() as c:
            c.execute(text("SELECT 1"))
        return {"status": "ok", "demo": cfg.demo}

    @app.api_route(
        "/api/{path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        include_in_schema=False,
    )
    def unknown(path: str):
        raise HTTPException(404, "Unknown address.")

    if (cfg.web_dir / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=cfg.web_dir / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def page(path: str):
            if path == "favicon.svg":
                return FileResponse(cfg.web_dir / "favicon.svg")
            return FileResponse(cfg.web_dir / "index.html", headers={"Cache-Control": "no-cache"})

    return app


def _reject(request: Request, origin: str, production: bool) -> JSONResponse | None:
    """First line of defence, before any route runs: cross-site writes and oversized bodies."""
    if request.method in SAFE_METHODS:
        return None
    sent = request.headers.get("origin")
    if (
        sent
        and sent != origin
        and (production or urlsplit(sent).hostname not in ("127.0.0.1", "localhost", "testserver"))
    ):
        return JSONResponse({"detail": "Request from another site refused."}, 403)
    # Uploads apply their own limit while reading
    if not request.url.path.endswith(("/results", "/documents")):
        length = request.headers.get("content-length", "")
        if "transfer-encoding" in request.headers or (
            length and (not length.isdigit() or int(length) > JSON_LIMIT)
        ):
            return JSONResponse({"detail": "The request is too large."}, 413)
    return None


DEMO_WRITES = {"/api/auth/demo", "/api/auth/logout"}
# Questions change nothing: they are answered, counted and forgotten
DEMO_ASK = re.compile(r"/api/workspaces/[^/]+/assistant/(ask|agent)")
DEMO_HIDDEN = {"/api/auth/sessions"}  # every visitor shares the guest account


def _read_only(request: Request) -> JSONResponse | None:
    path = request.url.path
    if path in DEMO_HIDDEN or (
        request.method not in SAFE_METHODS
        and path not in DEMO_WRITES
        and not DEMO_ASK.fullmatch(path)
    ):
        return JSONResponse({"detail": "This public demo is read-only."}, 403)
    return None


app = create_app()
