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
    pass


@pages_router.get("/compare")
def render_compare_page(
    request: Request,
    container: ServiceContainer = Depends(get_container),
) -> Response:
    """Render the 2–4 Country Head-to-Head Showdown view."""
    pass


@pages_router.get("/trends")
def render_trends_page(
    request: Request,
    container: ServiceContainer = Depends(get_container),
) -> Response:
    """Render the 2019–2026 Historical Market Trajectory view."""
    pass


@pages_router.get("/analytics")
def render_analytics_page(
    request: Request,
    container: ServiceContainer = Depends(get_container),
) -> Response:
    """Render the Job Role, Tech Stack, Degree Payoff, and Remote Arbitrage Lab view."""
    pass


@pages_router.get("/audit")
def render_audit_page(
    request: Request,
    container: ServiceContainer = Depends(get_container),
) -> Response:
    """Render the Data Engineering Reconciliation and Quarantine Trust Ledger view."""
    pass
