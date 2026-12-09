"""Data governance, system readiness, ETL orchestration, and quarantine inspection service."""

from config import AppConfig
from domain.models import AuditRunSummary
from storage.duckdb_repo import DuckDBRepository
from storage.parquet_store import ParquetAnalyticsStore


class AuditService:
    """Coordinates full ETL ingestion and exposes audit reconciliation and quarantine ledgers."""

    def __init__(
        self,
        config: AppConfig,
        repo: DuckDBRepository,
        store: ParquetAnalyticsStore,
    ) -> None:
        """Bind service to runtime configuration, DuckDB repository, and Parquet analytics store."""
        pass

    def get_system_status(self) -> dict[str, object]:
        """Report raw dataset presence, processed store readiness, and latest audit metadata."""
        pass

    def run_full_ingestion(
        self,
        *,
        fetch_missing: bool = False,
        years: tuple[int, ...] | None = None,
    ) -> AuditRunSummary:
        """Execute optional fetch, auditable ETL pipeline, dual-storage persistence, and parity verification."""
        pass

    def get_audit_dashboard(self) -> dict[str, object]:
        """Return latest reconciliation waterfall, historical runs, outlier breakdowns, and unmatched countries."""
        pass

    def search_quarantine(
        self,
        *,
        run_id: str | None = None,
        reason: str | None = None,
        survey_year: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, object]:
        """Return paginated quarantine records matching optional filters."""
        pass
