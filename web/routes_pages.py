"""HTML shell routes rendering the 5 interactive views and uninitialized bootstrap screen."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from web.dependencies import ServiceContainer, get_container

pages_router = APIRouter(tags=["pages"])


@pages_router.get("/")
def render_ranker_page(
    request: Request,
    container: ServiceContainer = Depends(get_container),
) -> Response:
    """Render the Personal Country Ranker and Country Career Dossier view."""
  
    templates = request.app.state.templates
    status = container.audit.get_system_status()
    context = {"active": "ranker", "status": status}
    if not status["ready"]:
        return templates.TemplateResponse(request, "bootstrap.html", context)
    return templates.TemplateResponse(request, "ranker.html", context)


@pages_router.get("/compare")
def render_compare_page(
    request: Request,
    container: ServiceContainer = Depends(get_container),
) -> Response:
    """Render the 2–4 Country Head-to-Head Showdown view."""
  
    templates = request.app.state.templates
    status = container.audit.get_system_status()
    context = {"active": "compare", "status": status}
    if not status["ready"]:
        return templates.TemplateResponse(request, "bootstrap.html", context)
    return templates.TemplateResponse(request, "compare.html", context)


@pages_router.get("/trends")
def render_trends_page(
    request: Request,
    container: ServiceContainer = Depends(get_container),
) -> Response:
    """Render the 2019–2026 Historical Market Trajectory view."""
 
    templates = request.app.state.templates
    status = container.audit.get_system_status()
    context = {"active": "trends", "status": status}
    if not status["ready"]:
        return templates.TemplateResponse(request, "bootstrap.html", context)
    return templates.TemplateResponse(request, "trends.html", context)


@pages_router.get("/analytics")
def render_analytics_page(
    request: Request,
    container: ServiceContainer = Depends(get_container),
) -> Response:
    """Render the Job Role, Tech Stack, Degree Payoff, and Remote Arbitrage Lab view."""
  
    templates = request.app.state.templates
    status = container.audit.get_system_status()
    context = {"active": "analytics", "status": status}
    if not status["ready"]:
        return templates.TemplateResponse(request, "bootstrap.html", context)
    return templates.TemplateResponse(request, "analytics.html", context)


@pages_router.get("/audit")
def render_audit_page(
    request: Request,
    container: ServiceContainer = Depends(get_container),
) -> Response:
    """Render the Data Engineering Reconciliation and Quarantine Trust Ledger view."""
  
    templates = request.app.state.templates
    status = container.audit.get_system_status()
    context = {"active": "audit", "status": status}
    if not status["ready"]:
        return templates.TemplateResponse(request, "bootstrap.html", context)
    return templates.TemplateResponse(request, "audit.html", context)
