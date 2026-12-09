"""ETL pipeline orchestrator enforcing physical row conservation and primary-key uniqueness."""

from dataclasses import dataclass
import pandas as pd

from config import AppConfig, SURVEY_YEARS
from domain.contracts import CleaningStep
from domain.models import AuditRunSummary, QuarantineRecord


@dataclass(frozen=True, slots=True)
class IngestionResult:
    """Complete output artifact produced by a verified ETL pipeline execution."""

    clean_frame: pd.DataFrame
    audit_summary: AuditRunSummary
    quarantine_records: list[QuarantineRecord]
    country_indicators: pd.DataFrame


class PipelineRunner:
    """Executes ordered CleaningStep stages and enforces hard row-accounting assertions."""

    def __init__(
        self,
        config: AppConfig,
        steps: list[CleaningStep] | None = None,
    ) -> None:
        """Initialize runner with runtime paths and polymorphic cleaning steps."""
        pass

    @staticmethod
    def default_steps() -> list[CleaningStep]:
        """Construct the canonical ordered sequence of CleaningStep stages."""
        pass

    def run(self, years: tuple[int, ...] = SURVEY_YEARS) -> IngestionResult:
        """Run end-to-end cleaning across selected survey years and verify reconciliation invariants."""
        pass
