"""ETL pipeline orchestrator enforcing physical row conservation and primary-key uniqueness."""

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
import uuid

import pandas as pd

from config import AppConfig, MACRO_ASSETS, SURVEY_YEARS
from domain.contracts import CleaningStep, PipelineContext
from domain.errors import PipelineIntegrityError
from domain.models import AuditRunSummary, QuarantineRecord, YearAuditMetrics
from pipeline.loaders import BoundaryLoader
from pipeline.reference import build_country_indicators_panel, build_currency_fx_table
from pipeline.steps import (
    CompensationNormalizer,
    CountryMacroJoiner,
    IdentityValidator,
    ProfileNormalizer,
    ReplayDeduplicator,
    SchemaUnifier,
)

CANONICAL_OUTPUT_COLUMNS: tuple[str, ...] = (
    "survey_year",
    "response_id",
    "country_raw",
    "country_iso",
    "country_name",
    "years_pro",
    "exp_band",
    "ed_level",
    "work_mode",
    "roles_clean",
    "languages_clean",
    "currency_code",
    "salary_usd_annual",
    "salary_ppp_usd",
    "ppp_price_ratio",
    "ppp_source_year",
    "happiness_score",
    "happiness_source_year",
    "review_flag",
    "review_reason",
    "recovered_fx_salary",
    "fx_peg_adjustment",
)


@dataclass(frozen=True, slots=True)
class IngestionResult:
    """Complete output artifact produced by a verified ETL pipeline execution."""

    clean_frame: pd.DataFrame
    audit_summary: AuditRunSummary
    quarantine_records: list[QuarantineRecord]
    country_indicators: pd.DataFrame


def _count_semicolon_tags(series: pd.Series) -> dict[str, int]:
    """Count individual semicolon-separated review reason tags vectorially."""
    valid = series.dropna().astype("string")
    valid = valid.loc[valid != ""]
    if valid.empty:
        return {}
    counts = valid.str.split(";").explode().str.strip()
    counts = counts.loc[counts != ""].value_counts()
    return {str(tag): int(cnt) for tag, cnt in counts.items()}


class PipelineRunner:
    """Executes ordered CleaningStep stages and enforces hard row-accounting assertions."""

    def __init__(
        self,
        config: AppConfig,
        steps: list[CleaningStep] | None = None,
    ) -> None:
        """Initialize runner with runtime paths and polymorphic cleaning steps."""
        self.config = config
        self.steps: list[CleaningStep] = steps if steps is not None else self.default_steps()

    @staticmethod
    def default_steps() -> list[CleaningStep]:
        """Construct the canonical ordered sequence of CleaningStep stages."""
        return [
            ReplayDeduplicator(),
            SchemaUnifier(),
            IdentityValidator(),
            ProfileNormalizer(),
            CompensationNormalizer(),
            CountryMacroJoiner(),
        ]

    def _load_reference_tables(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Build canonical country_indicators and currency_fx reference frames from raw macro files."""
        raw_dir = Path(self.config.raw_data_dir)
        wb_ppp_path = raw_dir / MACRO_ASSETS["wb_ppp"].filename
        wb_fx_path = raw_dir / MACRO_ASSETS["wb_fx"].filename
        whr_path = raw_dir / MACRO_ASSETS["whr"].filename

        country_indicators = build_country_indicators_panel(wb_ppp_path, wb_fx_path, whr_path)
        currency_fx = build_currency_fx_table(wb_fx_path)
        return country_indicators, currency_fx

    def run(self, years: tuple[int, ...] = SURVEY_YEARS) -> IngestionResult:
        """Run end-to-end cleaning across selected survey years and verify reconciliation invariants."""
        selected_years = tuple(sorted(set(years)))
        run_id = uuid.uuid4().hex[:12]
        ran_at = datetime.now(UTC).isoformat()

        country_indicators, currency_fx = self._load_reference_tables()
        loader = BoundaryLoader(Path(self.config.raw_data_dir))
        raw_frames, raw_counts_by_year = loader.load_all_surveys(selected_years)

        context = PipelineContext(
            run_id=run_id,
            frame=pd.DataFrame(),
            country_indicators=country_indicators,
            currency_fx=currency_fx,
            raw_rows_by_year=dict(raw_counts_by_year),
        )

        # When running the canonical ReplayDeduplicator -> SchemaUnifier prefix, execute those two
        # steps per edition so exact full-row replays inspect every raw column of that year without
        # concatenating 537 edition-specific raw columns into a giant sparse DataFrame.
        uses_per_year_prefix = (
            len(self.steps) >= 2
            and isinstance(self.steps[0], ReplayDeduplicator)
            and isinstance(self.steps[1], SchemaUnifier)
        )

        if uses_per_year_prefix:
            per_year_unified: list[pd.DataFrame] = []
            for raw_df in raw_frames:
                context.frame = raw_df
                context = self.steps[0].apply(context)
                context = self.steps[1].apply(context)
                per_year_unified.append(context.frame)
            context.frame = (
                pd.concat(per_year_unified, ignore_index=True)
                if per_year_unified
                else pd.DataFrame()
            )
            remaining_steps = self.steps[2:]
        else:
            context.frame = (
                pd.concat(raw_frames, ignore_index=True) if raw_frames else pd.DataFrame()
            )
            remaining_steps = self.steps

        for step in remaining_steps:
            context = step.apply(context)

        clean_frame = context.frame
        missing_cols = [c for c in CANONICAL_OUTPUT_COLUMNS if c not in clean_frame.columns]
        if missing_cols:
            raise PipelineIntegrityError(
                f"Pipeline output is missing canonical columns: {missing_cols}"
            )
        clean_frame = clean_frame.loc[:, list(CANONICAL_OUTPUT_COLUMNS)].reset_index(drop=True)

        # Hard grain uniqueness check on (survey_year, response_id).
        if clean_frame.duplicated(subset=["survey_year", "response_id"]).any():
            raise PipelineIntegrityError(
                "Primary-key uniqueness violated: duplicate (survey_year, response_id) in clean output."
            )

        # Vectorized per-year aggregations for YearAuditMetrics.
        kept_counts = clean_frame.groupby("survey_year").size().to_dict()
        review_counts = (
            clean_frame.loc[clean_frame["review_flag"]].groupby("survey_year").size().to_dict()
        )
        measured_counts = (
            clean_frame.loc[clean_frame["salary_usd_annual"].notna()]
            .groupby("survey_year")
            .size()
            .to_dict()
        )

        per_year_metrics: list[YearAuditMetrics] = []
        for yr in selected_years:
            metrics = YearAuditMetrics(
                survey_year=yr,
                raw_rows=int(context.raw_rows_by_year.get(yr, 0)),
                replays_removed=int(context.replays_by_year.get(yr, 0)),
                quarantined_rows=int(context.quarantined_by_year.get(yr, 0)),
                kept_rows=int(kept_counts.get(yr, 0)),
                review_flagged_rows=int(review_counts.get(yr, 0)),
                measured_salaries=int(measured_counts.get(yr, 0)),
                recovered_fx_salaries=int(context.recovered_fx_by_year.get(yr, 0)),
            )
            if not metrics.reconciled:
                raise PipelineIntegrityError(
                    f"Row conservation failed for {yr}: kept={metrics.kept_rows}, "
                    f"replays={metrics.replays_removed}, quarantined={metrics.quarantined_rows}, "
                    f"raw={metrics.raw_rows}"
                )
            per_year_metrics.append(metrics)

        total_raw = sum(m.raw_rows for m in per_year_metrics)
        total_replays = sum(m.replays_removed for m in per_year_metrics)
        total_quarantined = sum(m.quarantined_rows for m in per_year_metrics)
        total_kept = len(clean_frame)

        if total_kept + total_replays + total_quarantined != total_raw:
            raise PipelineIntegrityError(
                f"Global row conservation failed: {total_kept} + {total_replays} + "
                f"{total_quarantined} != {total_raw}"
            )
        if len(context.quarantine_records) != total_quarantined:
            raise PipelineIntegrityError(
                f"Quarantine record mismatch: {len(context.quarantine_records)} records vs "
                f"{total_quarantined} counted."
            )

        total_review = int(clean_frame["review_flag"].sum())
        total_measured = int(clean_frame["salary_usd_annual"].notna().sum())
        total_recovered = int(clean_frame["recovered_fx_salary"].sum())
        coverage_pct = round((100.0 * total_measured) / total_kept, 2) if total_kept > 0 else 0.0

        quarantine_reasons: dict[str, int] = {}
        if context.quarantine_records:
            q_counts = pd.Series([r.reason for r in context.quarantine_records]).value_counts()
            quarantine_reasons = {str(reason): int(cnt) for reason, cnt in q_counts.items()}

        review_reasons = _count_semicolon_tags(clean_frame["review_reason"])

        ppp_years = clean_frame["ppp_source_year"].dropna()
        happy_years = clean_frame["happiness_source_year"].dropna()
        latest_ppp_year = int(ppp_years.max()) if not ppp_years.empty else None
        latest_happiness_year = int(happy_years.max()) if not happy_years.empty else None

        summary = AuditRunSummary(
            run_id=run_id,
            ran_at=ran_at,
            survey_years=list(selected_years),
            raw_rows=total_raw,
            replays_removed=total_replays,
            quarantined_rows=total_quarantined,
            kept_rows=total_kept,
            review_flagged_rows=total_review,
            measured_salaries=total_measured,
            recovered_fx_salaries=total_recovered,
            salary_coverage_pct=coverage_pct,
            unmatched_countries=sorted(set(context.unmatched_countries)),
            review_reasons=review_reasons,
            quarantine_reasons=quarantine_reasons,
            per_year=per_year_metrics,
            latest_ppp_year=latest_ppp_year,
            latest_happiness_year=latest_happiness_year,
        )

        return IngestionResult(
            clean_frame=clean_frame,
            audit_summary=summary,
            quarantine_records=context.quarantine_records,
            country_indicators=country_indicators,
        )
