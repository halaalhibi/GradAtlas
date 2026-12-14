"""Abstract base classes defining pipeline, metadata database, and columnar analytics contracts."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import pandas as pd

from domain.models import AuditRunSummary, ProfileQuery, QuarantineRecord


@dataclass(slots=True)
class PipelineContext:
    """Mutable state container threaded through polymorphic CleaningStep stages."""

    run_id: str
    frame: pd.DataFrame
    country_indicators: pd.DataFrame
    currency_fx: pd.DataFrame
    raw_rows_by_year: dict[int, int] = field(default_factory=dict)
    replays_by_year: dict[int, int] = field(default_factory=dict)
    quarantined_by_year: dict[int, int] = field(default_factory=dict)
    quarantine_records: list[QuarantineRecord] = field(default_factory=list)
    unmatched_countries: list[str] = field(default_factory=list)
    recovered_fx_by_year: dict[int, int] = field(default_factory=dict)


class CleaningStep(ABC):
    """Polymorphic transformation or validation stage in the ETL pipeline."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Return human-readable step identifier for structured logging and audit trails."""
        pass

    @abstractmethod
    def apply(self, context: PipelineContext) -> PipelineContext:
        """Transform `context.frame`, recording any quarantined rows or review flags."""
        pass


class MetadataRepository(ABC):
    """Relational governance repository for audit runs, quarantined rows, and macro indicators."""

    @abstractmethod
    def initialize_schema(self) -> None:
        """Create required database tables and primary-key constraints if absent."""
        pass

    @abstractmethod
    def save_ingestion_run(
        self,
        summary: AuditRunSummary,
        quarantine_records: list[QuarantineRecord],
        country_indicators: pd.DataFrame,
    ) -> None:
        """Atomically persist an ETL audit summary, quarantined rows, and macro reference panel."""
        pass

    @abstractmethod
    def get_latest_audit_run(self) -> AuditRunSummary | None:
        """Return the most recent ingestion audit summary, or None if not yet ingested."""
        pass

    @abstractmethod
    def list_audit_runs(self, limit: int = 10) -> list[AuditRunSummary]:
        """Return recent ingestion audit runs ordered newest first."""
        pass

    @abstractmethod
    def query_quarantine_rows(
        self,
        *,
        run_id: str | None = None,
        reason: str | None = None,
        survey_year: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[QuarantineRecord], int]:
        """Return paginated quarantine records matching optional filters and total count."""
        pass

    @abstractmethod
    def get_country_indicators(
        self,
        country_iso: str | None = None,
    ) -> list[dict[str, object]]:
        """Return historical World Bank PPP and World Happiness panel records."""
        pass


class AnalyticsStore(ABC):
    """Columnar storage contract for cleaned developer survey responses."""

    @abstractmethod
    def is_ready(self) -> bool:
        """Return True when the cleaned Parquet store exists and is readable."""
        pass

    @abstractmethod
    def write_clean_responses(self, df: pd.DataFrame) -> int:
        """Persist cleaned survey responses to Parquet atomically and return row count."""
        pass

    @abstractmethod
    def row_count(self) -> int:
        """Return total number of rows persisted in the columnar store."""
        pass

    @abstractmethod
    def query_columns(
        self,
        query: ProfileQuery,
        columns: tuple[str, ...] | list[str],
        *,
        country_isos: tuple[str, ...] | list[str] | None = None,
        include_years: bool = True,
        include_exp_band: bool = True,
        include_ed_level: bool = True,
        include_work_mode: bool = True,
        include_roles: bool = True,
        include_languages: bool = True,
    ) -> pd.DataFrame:
        """Return only `columns` for rows matching `query`; each `include_*` flag can lift one filter."""
        pass

    @abstractmethod
    def get_filter_catalog(self) -> dict[str, list[object]]:
        """Return distinct available roles, languages, countries, and years for UI controls."""
        pass
