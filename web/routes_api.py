"""Typed `/api/v1/*` REST JSON and CSV export endpoints driving Apache ECharts and interactive UI controls."""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from domain.errors import ValidationError
from domain.models import ProfileQuery, RankingWeights
from web.dependencies import (
    ServiceContainer,
    get_container,
    parse_profile_query,
    parse_ranking_weights,
)

api_router = APIRouter(prefix="/api/v1", tags=["api"])


def _clean_iso(value: str) -> str:
    """Normalize and validate one ISO 3166-1 alpha-3 country code from the URL."""
    iso = value.strip().upper()
    if len(iso) != 3 or not iso.isascii() or not iso.isalpha():
        raise ValidationError(
            f"'{value[:24]}' is not a valid country code. Use 3 letters, for example DEU.",
            details={"field": "country", "value": value[:24]},
        )
    return iso


def _clean_iso_list(values: list[str], *, minimum: int, maximum: int) -> list[str]:
    """Normalize, de-duplicate, and bound-check a list of country codes."""
    isos = list(dict.fromkeys(_clean_iso(v) for v in values if v.strip()))
    if not minimum <= len(isos) <= maximum:
        raise ValidationError(
            f"Choose between {minimum} and {maximum} different countries (got {len(isos)}).",
            details={"field": "country", "count": len(isos)},
        )
    return isos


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
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Return 0–100 ranked eligible countries, suppressed country buckets, and provenance vintages."""
   
    return container.ranking.rank_countries(query, weights)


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
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="gradatlas-rankings.csv"'},
    )


@api_router.get("/countries/{country_iso}")
def get_country_dossier(
    country_iso: str,
    query: ProfileQuery = Depends(parse_profile_query),
    container: ServiceContainer = Depends(get_container),
) -> object:
    """Return deep Country Career Dossier across experience stages, roles, languages, and degrees."""
    
    return container.ranking.get_country_dossier(_clean_iso(country_iso), query)


@api_router.get("/compare")
def get_comparison(
    country: list[str] = Query(...),
    query: ProfileQuery = Depends(parse_profile_query),
    weights: RankingWeights = Depends(parse_ranking_weights),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Compare 2–4 selected countries across career pay curves, roles, stacks, and sensitivity bounds."""
   
    isos = _clean_iso_list(country, minimum=2, maximum=4)
    return container.ranking.compare_countries(isos, query, weights)


@api_router.get("/trends")
def get_trends(
    country: list[str] | None = Query(default=None),
    query: ProfileQuery = Depends(parse_profile_query),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Return 2019–2026 annual market trajectories with explicit null gaps for unmeasured years."""

    isos = _clean_iso_list(country, minimum=1, maximum=5) if country else None
    return container.analytics.get_historical_trends(query, isos)


@api_router.get("/analytics/roles")
def get_roles_analytics(
    country_iso: str | None = Query(default=None),
    query: ProfileQuery = Depends(parse_profile_query),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Return job-role decision matrix ranked by entry-level demand, PPP/Nominal pay, and remote rate."""

    iso = _clean_iso(country_iso) if country_iso else None
    return {"roles": container.analytics.get_role_decision_matrix(query, iso)}


@api_router.get("/analytics/languages")
def get_languages_analytics(
    country_iso: str | None = Query(default=None),
    top_k: int = Query(default=25, ge=5, le=60),
    query: ProfileQuery = Depends(parse_profile_query),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Return programming language entry-level demand versus PPP/Nominal compensation quadrant data."""

    iso = _clean_iso(country_iso) if country_iso else None
    return {"languages": container.analytics.get_language_quadrant(query, iso, top_k)}


@api_router.get("/analytics/experience-density")
def get_experience_density(
    country_iso: str | None = Query(default=None),
    query: ProfileQuery = Depends(parse_profile_query),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Return 2D experience-by-compensation density grid and p25/p50/p75 progression curves."""
    
    iso = _clean_iso(country_iso) if country_iso else None
    return container.analytics.get_experience_salary_density(query, iso)


@api_router.get("/analytics/education")
def get_education_payoff(
    country_iso: str | None = Query(default=None),
    query: ProfileQuery = Depends(parse_profile_query),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Return Bachelor's, Master's, Doctoral, and Non-Degree compensation comparisons."""
  
    iso = _clean_iso(country_iso) if country_iso else None
    return {"education": container.analytics.get_education_payoff(query, iso)}


@api_router.get("/analytics/remote-arbitrage")
def get_remote_arbitrage(
    min_per_group: int = Query(default=15, ge=5, le=200),
    query: ProfileQuery = Depends(parse_profile_query),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Return per-country local In-Person versus Fully Remote compensation comparisons."""
   
    return {"countries": container.analytics.get_remote_arbitrage(query, min_per_group)}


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
    offset: int = Query(default=0, ge=0),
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


@api_router.post("/admin/ingest")
def trigger_ingest(
    fetch_missing: bool = Query(default=True),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, object]:
    """Trigger dataset fetch and ETL ingestion when initializing a fresh local workspace."""
 
    summary = container.audit.run_full_ingestion(fetch_missing=fetch_missing)
    return {"run": summary}
