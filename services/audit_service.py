"""Data governance, system readiness, ETL orchestration, and quarantine inspection service."""

from collections.abc import Callable
from dataclasses import asdict
import json
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any

from config import MACRO_ASSETS, STACKOVERFLOW_ASSETS, SURVEY_YEARS, AppConfig
from domain.errors import (
    DatasetNotReadyError,
    IngestionInProgressError,
    PipelineIntegrityError,
    ValidationError,
)
from domain.models import AuditRunSummary, QuarantineRecord

if TYPE_CHECKING:  # only for type hints, so this module does not need duckdb/polars to import
    from storage.duckdb_repo import DuckDBRepository
    from storage.parquet_store import ParquetAnalyticsStore

MAX_QUARANTINE_PAGE_SIZE = 200
MAX_QUARANTINE_OFFSET = 10_000_000
HISTORY_LIMIT = 10


def _default_runner_factory(config: AppConfig) -> Any:
    """Create the real pipeline runner (imported lazily so this module loads on its own)."""
    from pipeline.runner import PipelineRunner

    return PipelineRunner(config)


def _default_fetcher(target_dir: Path, years: tuple[int, ...] | None) -> Any:
    """Download missing raw datasets with the real fetcher."""
    from pipeline.fetcher import fetch_all_datasets

    return fetch_all_datasets(target_dir, years=years)


def _summary_to_dict(summary: AuditRunSummary) -> dict[str, object]:
    """Serialize an audit summary for JSON, adding a `reconciled` flag per year and overall."""
    payload = asdict(summary)
    payload["per_year"] = [
        {**asdict(year), "reconciled": year.reconciled} for year in summary.per_year
    ]
    payload["reconciled"] = summary.reconciled
    return payload


class AuditService:
    """Coordinates full ETL ingestion and exposes audit reconciliation and quarantine ledgers."""

    def __init__(
        self,
        config: AppConfig,
        repo: "DuckDBRepository",
        store: "ParquetAnalyticsStore",
        *,
        runner_factory: Callable[[AppConfig], Any] | None = None,
        fetcher: Callable[[Path, tuple[int, ...] | None], Any] | None = None,
    ) -> None:
        """Bind service to runtime configuration, DuckDB repository, and Parquet analytics store."""
        self.config = config
        self.repo = repo
        self.store = store
        # Injectable so tests (and other team members) can run the service with fakes.
        self._runner_factory = runner_factory or _default_runner_factory
        self._fetcher = fetcher or _default_fetcher
        self._ingestion_lock = Lock()

    # ------------------------------------------------------------------
    # Readiness
    # ------------------------------------------------------------------
    def _raw_file_status(self, years: tuple[int, ...] | None = None) -> list[dict[str, object]]:
        """List every required raw file with whether it exists on disk."""
        selected_years = SURVEY_YEARS if years is None else years
        assets = [STACKOVERFLOW_ASSETS[y] for y in selected_years if y in STACKOVERFLOW_ASSETS]
        assets += list(MACRO_ASSETS.values())
        raw_dir = Path(self.config.raw_data_dir)
        rows = []
        for asset in assets:
            path = raw_dir / asset.filename
            present = path.exists() and path.stat().st_size > 0
            rows.append(
                {
                    "key": asset.key,
                    "filename": asset.filename,
                    "present": present,
                    "bytes": path.stat().st_size if present else 0,
                }
            )
        return rows

    def get_system_status(self) -> dict[str, object]:
        """Report raw dataset presence, processed store readiness, and latest audit metadata."""
        raw_files = self._raw_file_status()
        missing = [row["key"] for row in raw_files if not row["present"]]

        processed_ready = bool(self.store.is_ready())
        processed_rows = int(self.store.row_count()) if processed_ready else 0

        latest = self.repo.get_latest_audit_run()
        return {
            "raw": {
                "directory": str(self.config.raw_data_dir),
                "files": raw_files,
                "missing": missing,
                "all_present": not missing,
            },
            "processed": {"ready": processed_ready, "rows": processed_rows},
            "latest_run": None
            if latest is None
            else {
                "run_id": latest.run_id,
                "ran_at": latest.ran_at,
                "kept_rows": latest.kept_rows,
                "survey_years": list(latest.survey_years),
            },
            "ready": processed_ready and latest is not None,
        }

    # ------------------------------------------------------------------
    # Ingestion
    # ------------------------------------------------------------------
    @staticmethod
    def _verify_ingestion(result: Any) -> None:
        """Hard checks on the pipeline output before anything is written to storage."""
        summary: AuditRunSummary = result.audit_summary
        kept = len(result.clean_frame)

        if kept != summary.kept_rows:
            raise PipelineIntegrityError(
                f"Clean frame has {kept} rows but audit summary says {summary.kept_rows}"
            )
        if not summary.reconciled:
            raise PipelineIntegrityError("Row conservation failed: kept + replays + quarantined != raw")

        broken_years = [y.survey_year for y in summary.per_year if not y.reconciled]
        if broken_years:
            raise PipelineIntegrityError(f"Row conservation failed for survey years {broken_years}")

        if len(result.quarantine_records) != summary.quarantined_rows:
            raise PipelineIntegrityError(
                f"{len(result.quarantine_records)} quarantine records but summary says "
                f"{summary.quarantined_rows}"
            )

        frame = result.clean_frame
        if {"survey_year", "response_id"}.issubset(frame.columns):
            if frame.duplicated(["survey_year", "response_id"]).any():
                raise PipelineIntegrityError("Duplicate (survey_year, response_id) in clean data")

    def run_full_ingestion(
        self,
        *,
        fetch_missing: bool = False,
        years: tuple[int, ...] | None = None,
    ) -> AuditRunSummary:
        """Execute optional fetch, auditable ETL pipeline, dual-storage persistence, and parity verification."""
        selected_years = tuple(sorted(set(years))) if years else SURVEY_YEARS
        unknown = [y for y in selected_years if y not in STACKOVERFLOW_ASSETS]
        if unknown:
            raise ValidationError(f"Unknown survey years: {unknown}")

        # Two web requests must not write the same Parquet and DuckDB files at once.
        if not self._ingestion_lock.acquire(blocking=False):
            raise IngestionInProgressError("An ingestion is already running. Wait for it to finish.")
        try:
            return self._ingest(selected_years, fetch_missing=fetch_missing)
        finally:
            self._ingestion_lock.release()

    def _ingest(self, selected_years: tuple[int, ...], *, fetch_missing: bool) -> AuditRunSummary:
        """Fetch if allowed, clean, verify, persist to both stores, and prove they agree."""
        # 1) Make sure the raw files exist (download them if allowed).
        missing = [r["key"] for r in self._raw_file_status(selected_years) if not r["present"]]
        if missing and fetch_missing:
            self._fetcher(Path(self.config.raw_data_dir), selected_years)
            missing = [r["key"] for r in self._raw_file_status(selected_years) if not r["present"]]
        if missing:
            raise DatasetNotReadyError(f"Raw datasets missing: {missing}. Run `fetch` first.")

        # 2) Run the cleaning pipeline and check its numbers before saving anything.
        runner = self._runner_factory(self.config)
        result = runner.run(selected_years)
        self._verify_ingestion(result)
        summary: AuditRunSummary = result.audit_summary

        # 3) Save: clean rows -> Parquet, audit + quarantine + country panel -> DuckDB.
        Path(self.config.processed_data_dir).mkdir(parents=True, exist_ok=True)
        self.repo.initialize_schema()
        written = int(self.store.write_clean_responses(result.clean_frame))
        if written != summary.kept_rows:
            raise PipelineIntegrityError(
                f"Parquet store wrote {written} rows, expected {summary.kept_rows}"
            )
        self.repo.save_ingestion_run(summary, result.quarantine_records, result.country_indicators)

        # 4) Read back through DuckDB to prove both stores agree.
        if not self.repo.verify_parquet_parity(summary.kept_rows):
            raise PipelineIntegrityError("DuckDB / Parquet row-count parity check failed")
        return summary

    # ------------------------------------------------------------------
    # Dashboard + quarantine
    # ------------------------------------------------------------------
    def get_audit_dashboard(self) -> dict[str, object]:
        """Return latest reconciliation waterfall, historical runs, outlier breakdowns, and unmatched countries."""
        latest = self.repo.get_latest_audit_run()
        if latest is None:
            return {
                "has_run": False,
                "latest": None,
                "reconciled": False,
                "waterfall": [],
                "per_year": [],
                "history": [],
                "quarantine_reasons": {},
                "review_reasons": {},
                "unmatched_countries": [],
                "macro_vintages": {
                    "latest_ppp_year": None,
                    "latest_happiness_year": None,
                },
            }

        waterfall = [
            {"step": "Raw responses", "rows": latest.raw_rows, "delta": latest.raw_rows},
            {"step": "Exact replays removed", "rows": latest.raw_rows - latest.replays_removed,
             "delta": -latest.replays_removed},
            {"step": "Quarantined", "rows": latest.kept_rows, "delta": -latest.quarantined_rows},
            {"step": "Kept (clean)", "rows": latest.kept_rows, "delta": latest.kept_rows},
        ]

        history = [
            {
                "run_id": run.run_id,
                "ran_at": run.ran_at,
                "survey_years": list(run.survey_years),
                "raw_rows": run.raw_rows,
                "kept_rows": run.kept_rows,
                "quarantined_rows": run.quarantined_rows,
                "salary_coverage_pct": run.salary_coverage_pct,
            }
            for run in self.repo.list_audit_runs(limit=HISTORY_LIMIT)
        ]

        latest_dict = _summary_to_dict(latest)
        return {
            "has_run": True,
            "latest": latest_dict,
            "reconciled": latest_dict["reconciled"],
            "waterfall": waterfall,
            "per_year": latest_dict["per_year"],
            "history": history,
            "quarantine_reasons": dict(sorted(latest.quarantine_reasons.items(), key=lambda kv: -kv[1])),
            "review_reasons": dict(sorted(latest.review_reasons.items(), key=lambda kv: -kv[1])),
            "unmatched_countries": sorted(latest.unmatched_countries),
            "macro_vintages": {
                "latest_ppp_year": latest.latest_ppp_year,
                "latest_happiness_year": latest.latest_happiness_year,
            },
        }

    @staticmethod
    def _record_to_dict(record: QuarantineRecord) -> dict[str, object]:
        """Serialize one quarantined row, decoding its raw JSON payload when possible."""
        payload = asdict(record)
        try:
            payload["raw_payload"] = json.loads(record.raw_payload_json)
        except (TypeError, ValueError):
            payload["raw_payload"] = None
        return payload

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
        if not 1 <= limit <= MAX_QUARANTINE_PAGE_SIZE:
            raise ValidationError(f"limit must be between 1 and {MAX_QUARANTINE_PAGE_SIZE}")
        if not 0 <= offset <= MAX_QUARANTINE_OFFSET:
            raise ValidationError(f"offset must be between 0 and {MAX_QUARANTINE_OFFSET}")
        if survey_year is not None and survey_year not in STACKOVERFLOW_ASSETS:
            raise ValidationError(f"Unknown survey year: {survey_year}")

        run_id = run_id.strip() or None if run_id else None
        reason = reason.strip() or None if reason else None

        if run_id is None:
            latest = self.repo.get_latest_audit_run()
            if latest is None:
                raise DatasetNotReadyError("No ingestion run yet. Run `ingest` first.")
            run_id = latest.run_id

        records, total = self.repo.query_quarantine_rows(
            run_id=run_id,
            reason=reason,
            survey_year=survey_year,
            limit=limit,
            offset=offset,
        )
        return {
            "run_id": run_id,
            "filters": {"reason": reason, "survey_year": survey_year},
            "total": int(total),
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(records) < total,
            "items": [self._record_to_dict(record) for record in records],
        }
