"""FastAPI dependency injection container and shared URL query-parameter parsers."""

from dataclasses import dataclass
from fastapi import Query, Request

from config import AppConfig, DEFAULT_MIN_SAMPLE_SIZE, SURVEY_YEARS
from domain.models import MatchMode, PayMode, ProfileQuery, RankingWeights
from services.analytics_service import AnalyticsService
from services.audit_service import AuditService
from services.ranking_service import RankingService
from storage.duckdb_repo import DuckDBRepository
from storage.parquet_store import ParquetAnalyticsStore


@dataclass(slots=True)
class ServiceContainer:
    """Wired application services attached to `FastAPI.state` for clean dependency injection."""

    config: AppConfig
    repo: DuckDBRepository
    store: ParquetAnalyticsStore
    ranking: RankingService
    analytics: AnalyticsService
    audit: AuditService


def build_container(config: AppConfig | None = None) -> ServiceContainer:
    """Instantiate storage engines and domain services for a given runtime configuration."""
    pass


def get_container(request: Request) -> ServiceContainer:
    """Retrieve active ServiceContainer from FastAPI request application state."""
    pass


def parse_profile_query(
    role: list[str] | None = Query(default=None),
    role_match: MatchMode = Query(default="any"),
    lang: list[str] | None = Query(default=None),
    lang_match: MatchMode = Query(default="any"),
    ed_level: str | None = Query(default=None),
    exp_band: str | None = Query(default=None),
    work_mode: str | None = Query(default=None),
    year_start: int = Query(default=2024),
    year_end: int = Query(default=max(SURVEY_YEARS)),
    min_n: int = Query(default=DEFAULT_MIN_SAMPLE_SIZE),
) -> ProfileQuery:
    """Parse and validate career profile URL query parameters into a `ProfileQuery` domain model."""
    pass


def parse_ranking_weights(
    pay_weight: float = Query(default=45.0),
    qol_weight: float = Query(default=25.0),
    demand_weight: float = Query(default=15.0),
    remote_weight: float = Query(default=15.0),
    pay_mode: PayMode = Query(default="ppp"),
) -> RankingWeights:
    """Parse and validate priority slider URL query parameters into a `RankingWeights` domain model."""
    pass
