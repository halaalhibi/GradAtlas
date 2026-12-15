"""Typed `/api/v1/*` REST JSON and CSV export endpoints driving Apache ECharts and interactive UI controls."""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from domain.errors import ForbiddenError
from domain.models import ProfileQuery, RankingWeights
from services.audit_service import MAX_QUARANTINE_OFFSET
from web.dependencies import (
    ServiceContainer,
    get_container,
    parse_profile_query,
    parse_ranking_weights,
    require_same_origin,
)

api_router = APIRouter(prefix="/api/v1", tags=["api"])


@api_router.get("/status")
def get_status(
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Return raw/processed dataset readiness and latest ETL audit metadata."""
    return container.audit.get_system_status()


@api_router.get("/catalog")
def get_catalog(
    container: ServiceContainer = Depends(get_container),
) -> dict[str, list[object]]:
    """Return distinct available job roles, languages, countries, education levels, and survey years."""
    return container.store.get_filter_catalog()


@api_router.get("/rankings")
def get_rankings(
    query: ProfileQuery = Depends(parse_profile_query),
    weights: RankingWeights = Depends(parse_ranking_weights),
    home: str | None = Query(default=None, max_length=3),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Return 0–100 ranked countries, suppressed buckets, provenance, and an optional home-country baseline."""
    result = container.ranking.rank_countries(query, weights)
    if home:
        result["home"] = container.ranking.home_baseline(home, query, weights)
    return result


@api_router.get("/rankings/export.csv")
def export_rankings_csv(
    query: ProfileQuery = Depends(parse_profile_query),
    weights: RankingWeights = Depends(parse_ranking_weights),
    container: ServiceContainer = Depends(get_container),
) -> Response:
    """Stream current filtered country rankings as a downloadable CSV attachment."""
    csv_text = container.ranking.export_rankings_csv(query, weights)
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="gradatlas-rankings.csv"'},
    )


@api_router.get("/countries/{country_iso}")
def get_country_dossier(
    country_iso: str,
    query: ProfileQuery = Depends(parse_profile_query),
    container: ServiceContainer = Depends(get_container),
) -> object:
    """Return deep Country Career Dossier across experience stages, roles, languages, and degrees."""
    return container.ranking.get_country_dossier(country_iso, query)


@api_router.get("/compare")
def get_comparison(
    country: list[str] = Query(...),
    query: ProfileQuery = Depends(parse_profile_query),
    weights: RankingWeights = Depends(parse_ranking_weights),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Compare 2–4 selected countries across career pay curves, roles, stacks, and sensitivity bounds."""
    return container.ranking.compare_countries(country, query, weights)


@api_router.get("/trends")
def get_trends(
    country: list[str] | None = Query(default=None),
    query: ProfileQuery = Depends(parse_profile_query),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Return 2019–2026 annual market trajectories with explicit null gaps for unmeasured years."""
    return container.analytics.get_historical_trends(query, country)


@api_router.get("/analytics/roles")
def get_roles_analytics(
    country_iso: str | None = Query(default=None),
    query: ProfileQuery = Depends(parse_profile_query),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Return job-role decision matrix ranked by entry-level demand, PPP/Nominal pay, and remote rate."""
    roles = container.analytics.get_role_decision_matrix(query, country_iso)
    return {"roles": roles}


@api_router.get("/analytics/languages")
def get_languages_analytics(
    country_iso: str | None = Query(default=None),
    top_k: int = Query(default=25, ge=5, le=60),
    query: ProfileQuery = Depends(parse_profile_query),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Return programming language entry-level demand versus PPP/Nominal compensation quadrant data."""
    languages = container.analytics.get_language_quadrant(query, country_iso, top_k)
    return {"languages": languages}


@api_router.get("/analytics/experience-density")
def get_experience_density(
    country_iso: str | None = Query(default=None),
    query: ProfileQuery = Depends(parse_profile_query),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Return 2D experience-by-compensation density grid and p25/p50/p75 progression curves."""
    return container.analytics.get_experience_salary_density(query, country_iso)


@api_router.get("/analytics/education")
def get_education_payoff(
    country_iso: str | None = Query(default=None),
    query: ProfileQuery = Depends(parse_profile_query),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Return Bachelor's, Master's, Doctoral, and Non-Degree compensation comparisons."""
    degrees = container.analytics.get_education_payoff(query, country_iso)
    return {"degrees": degrees}


@api_router.get("/analytics/remote-arbitrage")
def get_remote_arbitrage(
    min_per_group: int = Query(default=15, ge=5, le=200),
    query: ProfileQuery = Depends(parse_profile_query),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Return per-country local In-Person versus Fully Remote compensation comparisons."""
    countries = container.analytics.get_remote_arbitrage(query, min_per_group)
    return {"countries": countries}


@api_router.get("/audit")
def get_audit_summary(
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Return latest ETL reconciliation waterfall, historical runs, and unmatched countries."""
    return container.audit.get_audit_dashboard()


@api_router.get("/audit/quarantine")
def get_quarantine_rows(
    run_id: str | None = Query(default=None),
    reason: str | None = Query(default=None),
    survey_year: int | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=MAX_QUARANTINE_OFFSET),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Return paginated quarantined raw survey records from DuckDB."""
    return container.audit.search_quarantine(
        run_id=run_id,
        reason=reason,
        survey_year=survey_year,
        limit=limit,
        offset=offset,
    )


@api_router.post("/admin/ingest", dependencies=[Depends(require_same_origin)])
def trigger_ingest(
    fetch_missing: bool = Query(default=True),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Fetch and ingest once to initialize a fresh workspace; later rebuilds go through the CLI."""
    if container.audit.get_system_status()["ready"]:
        raise ForbiddenError("The dataset is already built. Run `python cli.py ingest` to rebuild it.")
    summary = container.audit.run_full_ingestion(fetch_missing=fetch_missing)
    return {"status": "completed", "run": summary}
