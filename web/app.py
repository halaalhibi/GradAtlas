"""FastAPI application factory, static/template mounting, and global structured error handlers."""

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException 

from config import AppConfig
from domain.errors import GradAtlasError
from web.dependencies import build_container
from web.routes_api import api_router
from web.routes_pages import pages_router

WEB_DIR = Path(__file__).resolve().parent
logger = logging.getLogger("gradatlas.web")

ERROR_PAGES = {
    404: ("This page isn't on our map", "The address may be mistyped, or the page has moved."),
    422: ("That link lost its way", "Some filters in this link aren't valid, so we didn't run them."),
    500: ("Something went wrong on our side", "It's not you. Try again in a moment."),
}


def create_app(config: AppConfig | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance with routers and global error handlers."""
   
    app = FastAPI(
        title="GradAtlas",
        description="Where should I go after graduation? Country, role and purchasing-power analytics.",
        version="0.1.0",
    )

    templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))
    app.state.container = build_container(config)
    app.state.templates = templates
    app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")

    app.include_router(pages_router)
    app.include_router(api_router)

    def wants_html(request: Request) -> bool:
        return not request.url.path.startswith("/api") and "text/html" in request.headers.get("accept", "")

    def error_response(request: Request, status_code: int, payload: dict, headers: dict | None = None) -> Response:
        if wants_html(request):
            try:
                if status_code == 503:
                    return templates.TemplateResponse(request, "bootstrap.html", {"error": payload["error"]}, status_code=503)
                key = 404 if status_code == 404 else 500 if status_code >= 500 else 422
                title, hint = ERROR_PAGES[key]
                page_error = {**payload["error"], "title": title, "hint": hint, "status": status_code}
                return templates.TemplateResponse(request, "base.html", {"error": page_error}, status_code=status_code)
            except Exception:
                logger.exception("Could not render the error page for %s", request.url.path)
        return JSONResponse(status_code=status_code, content=payload, headers=headers)

    @app.exception_handler(GradAtlasError)
    def handle_domain_error(request: Request, exc: GradAtlasError) -> Response:
        if exc.status_code >= 500:
            logger.error("%s on %s: %s", exc.error_code, request.url.path, exc.message)
        return error_response(request, exc.status_code, exc.to_payload())

    @app.exception_handler(RequestValidationError)
    def handle_request_validation(request: Request, exc: RequestValidationError) -> Response:
        fields = []
        for err in exc.errors():
            name = ".".join(str(part) for part in err.get("loc", ()) if part not in ("query", "path", "body"))
            fields.append({"field": name, "message": err.get("msg", "Invalid value.")})
        if fields and fields[0]["field"]:
            message = f"Invalid value for '{fields[0]['field']}': {fields[0]['message']}"
        else:
            message = "Invalid request parameters."
        payload = {"error": {"code": "validation_error", "message": message, "details": {"fields": fields}}}
        return error_response(request, 422, payload)

    @app.exception_handler(StarletteHTTPException)
    def handle_http_error(request: Request, exc: StarletteHTTPException) -> Response:
        code = "not_found" if exc.status_code == 404 else "http_error"
        payload = {"error": {"code": code, "message": str(exc.detail), "details": {}}}
        return error_response(request, exc.status_code, payload, headers=getattr(exc, "headers", None))

    @app.exception_handler(Exception)
    def handle_unexpected_error(request: Request, exc: Exception) -> Response:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        payload = {"error": {"code": "internal_error", "message": "Something went wrong on our side. Please try again.", "details": {}}}
        return error_response(request, 500, payload)

    return app
