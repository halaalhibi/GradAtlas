"""FastAPI dependency injection container and shared URL query-parameter parsers."""

from dataclasses import dataclass
from urllib.parse import urlsplit

from fastapi import Query, Request

from config import AppConfig, DEFAULT_MIN_SAMPLE_SIZE, SURVEY_YEARS
from domain.errors import ForbiddenError, GradAtlasError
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

    cfg = config if config is not None else AppConfig()

    repo = DuckDBRepository(cfg.duckdb_path, cfg.parquet_responses_path)
    store = ParquetAnalyticsStore(cfg.parquet_responses_path)

    return ServiceContainer(
        config=cfg,
        repo=repo,
        store=store,
        ranking=RankingService(store),
        analytics=AnalyticsService(store),
        audit=AuditService(cfg, repo, store),
    )


def get_container(request: Request) -> ServiceContainer:
    """Retrieve active ServiceContainer from FastAPI request application state."""

    container = getattr(request.app.state, "container", None)
    if not isinstance(container, ServiceContainer):
        raise GradAtlasError(
            "The application services are not initialised. Start the app with create_app()."
        )
    return container


def require_same_origin(request: Request) -> None:
    """Reject state-changing requests that a browser sends on behalf of another website."""
    origin = request.headers.get("origin")
    if origin is not None and urlsplit(origin).netloc != request.headers.get("host"):
        raise ForbiddenError("Cross-site requests are not allowed.")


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

    return ProfileQuery(
        roles=tuple(role or ()),
        role_match=role_match,
        languages=tuple(lang or ()),
        language_match=lang_match,
        ed_level=ed_level,
        exp_band=exp_band,
        work_mode=work_mode,
        year_start=year_start,
        year_end=year_end,
        min_n=min_n,
    )


def parse_ranking_weights(
    pay_weight: float = Query(default=45.0),
    qol_weight: float = Query(default=25.0),
    demand_weight: float = Query(default=15.0),
    remote_weight: float = Query(default=15.0),
    pay_mode: PayMode = Query(default="ppp"),
    cautious: bool = Query(default=False),
) -> RankingWeights:
    """Parse and validate priority slider URL query parameters into a `RankingWeights` domain model."""

    return RankingWeights(
        pay_weight=pay_weight,
        qol_weight=qol_weight,
        demand_weight=demand_weight,
        remote_weight=remote_weight,
        pay_mode=pay_mode,
        cautious=cautious,
    )
