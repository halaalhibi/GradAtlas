"""HTML shell routes rendering the 5 interactive views and uninitialized bootstrap screen."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from web.dependencies import ServiceContainer, get_container

pages_router = APIRouter(include_in_schema=False)


def _render_view(request: Request, container: ServiceContainer, view: str) -> Response:
    """Render one view template, or the bootstrap screen while no processed data exists."""
    status = container.audit.get_system_status()
    template = f"{view}.html" if status["ready"] else "bootstrap.html"
    return request.app.state.templates.TemplateResponse(
        request, template, {"active": view, "status": status}
    )


@pages_router.api_route("/", methods=["GET", "HEAD"])
def render_ranker_page(
    request: Request,
    container: ServiceContainer = Depends(get_container),
) -> Response:
    """Render the Personal Country Ranker and Country Career Dossier view."""
    return _render_view(request, container, "ranker")


@pages_router.api_route("/compare", methods=["GET", "HEAD"])
def render_compare_page(
    request: Request,
    container: ServiceContainer = Depends(get_container),
) -> Response:
    """Render the 2–4 Country Head-to-Head Showdown view."""
    return _render_view(request, container, "compare")


@pages_router.api_route("/trends", methods=["GET", "HEAD"])
def render_trends_page(
    request: Request,
    container: ServiceContainer = Depends(get_container),
) -> Response:
    """Render the 2019–2026 Historical Market Trajectory view."""
    return _render_view(request, container, "trends")


@pages_router.api_route("/analytics", methods=["GET", "HEAD"])
def render_analytics_page(
    request: Request,
    container: ServiceContainer = Depends(get_container),
) -> Response:
    """Render the Job Role, Tech Stack, Degree Payoff, and Remote Arbitrage Lab view."""
    return _render_view(request, container, "analytics")


@pages_router.api_route("/audit", methods=["GET", "HEAD"])
def render_audit_page(
    request: Request,
    container: ServiceContainer = Depends(get_container),
) -> Response:
    """Render the Data Engineering Reconciliation and Quarantine Trust Ledger view."""
    return _render_view(request, container, "audit")
