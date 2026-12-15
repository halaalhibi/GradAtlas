"""FastAPI application factory, static/template mounting, and global structured error handlers."""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import RequestResponseEndpoint

from config import AppConfig, SURVEY_YEARS
from domain.errors import GradAtlasError
from web.dependencies import build_container
from web.routes_api import api_router
from web.routes_pages import pages_router


# Inline scripts and styles in the templates need 'unsafe-inline'; everything else is limited to this origin.
_CONTENT_SECURITY_POLICY = "; ".join(
    (
        "default-src 'self'",
        "script-src 'self' 'unsafe-inline'",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "font-src 'self' https://fonts.gstatic.com",
        "img-src 'self' data:",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    )
)


class RevalidatedStaticFiles(StaticFiles):
    """Static files that browsers re-check on every load, so an update never mixes old and new modules."""

    def file_response(self, *args: object, **kwargs: object) -> Response:
        """Return the normal ETag-enabled response with caching limited to revalidation."""
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def _is_api_request(request: Request) -> bool:
    """Return True when the incoming request targets the JSON API namespace."""
    return request.url.path.startswith("/api/")


def _render_html_error(
    app: FastAPI,
    request: Request,
    *,
    status_code: int,
    title: str,
    hint: str,
    details: dict[str, object] | None = None,
) -> Response:
    """Render the friendly compass error view inside base.html without leaking stack traces."""
    templates: Jinja2Templates = app.state.templates
    context = {
        "active": "",
        "error": {
            "status": status_code,
            "title": title,
            "hint": hint,
            "details": details or {},
        },
    }
    return templates.TemplateResponse(request, "base.html", context, status_code=status_code)


def _format_validation_fields(exc: RequestValidationError) -> list[dict[str, str]]:
    """Extract clean field/message pairs matching state.js and base.html error displays."""
    fields: list[dict[str, str]] = []
    for err in exc.errors():
        loc = err.get("loc", ())
        field_name = ".".join(str(part) for part in loc[1:]) if len(loc) > 1 else "query"
        fields.append(
            {
                "field": field_name,
                "message": str(err.get("msg", "Invalid value")),
            }
        )
    return fields


def create_app(config: AppConfig | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance with routers and global error handlers."""
    web_dir = Path(__file__).resolve().parent
    effective_config = config if config is not None else AppConfig.from_env()

    app = FastAPI(
        title="GradAtlas",
        version="0.1.0",
        docs_url="/docs",
        redoc_url=None,
    )
    app.state.container = build_container(effective_config)
    app.state.templates = Jinja2Templates(directory=str(web_dir / "templates"))
    app.state.templates.env.globals["survey_years"] = SURVEY_YEARS

    app.mount("/static", RevalidatedStaticFiles(directory=str(web_dir / "static")), name="static")
    app.include_router(pages_router)
    app.include_router(api_router)

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.url.path != app.docs_url:  # Swagger UI loads its assets from a CDN.
            response.headers["Content-Security-Policy"] = _CONTENT_SECURITY_POLICY
        return response

    # Error messages name files for CLI users; web clients must not learn where the server keeps them.
    private_paths = (
        str(effective_config.processed_data_dir),
        str(effective_config.raw_data_dir),
    )

    @app.exception_handler(GradAtlasError)
    def handle_domain_error(request: Request, exc: GradAtlasError) -> Response:
        for private_path in private_paths:
            exc.message = exc.message.replace(private_path, "data")
        if _is_api_request(request):
            return JSONResponse(status_code=exc.status_code, content=exc.to_payload())
        title = "That link lost its way" if exc.status_code == 422 else "We could not complete that request"
        return _render_html_error(
            app,
            request,
            status_code=exc.status_code,
            title=title,
            hint=exc.message,
            details=exc.details,
        )

    @app.exception_handler(RequestValidationError)
    def handle_request_validation_error(request: Request, exc: RequestValidationError) -> Response:
        fields = _format_validation_fields(exc)
        details: dict[str, object] = {"fields": fields}
        if _is_api_request(request):
            return JSONResponse(
                status_code=422,
                content={
                    "error": {
                        "code": "validation_error",
                        "message": "Invalid request parameters.",
                        "details": details,
                    }
                },
            )
        return _render_html_error(
            app,
            request,
            status_code=422,
            title="That link lost its way",
            hint="Some filters in this link are not valid.",
            details=details,
        )

    @app.exception_handler(StarletteHTTPException)
    def handle_http_exception(request: Request, exc: StarletteHTTPException) -> Response:
        code = "not_found" if exc.status_code == 404 else "http_error"
        detail_msg = str(exc.detail) if exc.detail else f"HTTP {exc.status_code}"
        if _is_api_request(request):
            return JSONResponse(
                status_code=exc.status_code,
                content={
                    "error": {
                        "code": code,
                        "message": detail_msg,
                        "details": {},
                    }
                },
            )
        title = "This page is off the map" if exc.status_code == 404 else f"Request error ({exc.status_code})"
        hint = "The address you opened does not exist in GradAtlas." if exc.status_code == 404 else detail_msg
        return _render_html_error(
            app,
            request,
            status_code=exc.status_code,
            title=title,
            hint=hint,
        )

    @app.exception_handler(Exception)
    def handle_unexpected_error(request: Request, _exc: Exception) -> Response:
        if _is_api_request(request):
            return JSONResponse(
                status_code=500,
                content={
                    "error": {
                        "code": "internal_error",
                        "message": "An unexpected internal error occurred.",
                        "details": {},
                    }
                },
            )
        return _render_html_error(
            app,
            request,
            status_code=500,
            title="Something went wrong on our side",
            hint="It is not you. Try again in a moment.",
        )

    return app
