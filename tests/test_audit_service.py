"""Unit tests for AuditService using in-memory fakes for the runner, DuckDB repo and Parquet store."""

from dataclasses import dataclass, field, replace
import json
from pathlib import Path

import pandas as pd
import pytest

from config import MACRO_ASSETS, STACKOVERFLOW_ASSETS, AppConfig
from domain.errors import DatasetNotReadyError, PipelineIntegrityError, ValidationError
from domain.models import AuditRunSummary, QuarantineRecord, YearAuditMetrics
from services.audit_service import AuditService


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------
def make_summary(run_id: str = "run-1", **overrides) -> AuditRunSummary:
    year = YearAuditMetrics(
        survey_year=2024, raw_rows=10, replays_removed=1, quarantined_rows=2, kept_rows=7,
        review_flagged_rows=1, measured_salaries=5, recovered_fx_salaries=1,
    )
    base = AuditRunSummary(
        run_id=run_id, ran_at="2026-12-10T12:00:00Z", survey_years=[2024],
        raw_rows=10, replays_removed=1, quarantined_rows=2, kept_rows=7,
        review_flagged_rows=1, measured_salaries=5, recovered_fx_salaries=1,
        salary_coverage_pct=71.4, unmatched_countries=["Atlantis"],
        review_reasons={"salary_above_ceiling": 1},
        quarantine_reasons={"missing_country": 1, "nomadic": 1},
        per_year=[year], latest_ppp_year=2024, latest_happiness_year=2025,
    )
    return replace(base, **overrides)


def make_quarantine(run_id: str = "run-1") -> list[QuarantineRecord]:
    return [
        QuarantineRecord(run_id, 2024, "11", "missing_country", json.dumps({"Country": None})),
        QuarantineRecord(run_id, 2024, "12", "nomadic", json.dumps({"Country": "Nomadic"})),
    ]


@dataclass
class FakeResult:
    clean_frame: pd.DataFrame
    audit_summary: AuditRunSummary
    quarantine_records: list[QuarantineRecord]
    country_indicators: pd.DataFrame


class FakeRunner:
    def __init__(self, result: FakeResult) -> None:
        self.result = result
        self.years_seen: tuple[int, ...] | None = None

    def run(self, years: tuple[int, ...]) -> FakeResult:
        self.years_seen = years
        return self.result


@dataclass
class FakeRepo:
    runs: list[AuditRunSummary] = field(default_factory=list)
    quarantine: list[QuarantineRecord] = field(default_factory=list)
    parity_ok: bool = True
    initialized: bool = False

    def initialize_schema(self) -> None:
        self.initialized = True

    def save_ingestion_run(self, summary, quarantine_records, country_indicators) -> None:
        self.runs.insert(0, summary)
        self.quarantine.extend(quarantine_records)

    def get_latest_audit_run(self):
        return self.runs[0] if self.runs else None

    def list_audit_runs(self, limit: int = 10):
        return self.runs[:limit]

    def query_quarantine_rows(self, *, run_id=None, reason=None, survey_year=None, limit=50, offset=0):
        rows = [
            r for r in self.quarantine
            if (run_id is None or r.run_id == run_id)
            and (reason is None or r.reason == reason)
            and (survey_year is None or r.survey_year == survey_year)
        ]
        return rows[offset: offset + limit], len(rows)

    def verify_parquet_parity(self, expected_rows: int) -> bool:
        return self.parity_ok


@dataclass
class FakeStore:
    rows: int = 0
    write_override: int | None = None

    def is_ready(self) -> bool:
        return self.rows > 0

    def row_count(self) -> int:
        return self.rows

    def write_clean_responses(self, df: pd.DataFrame) -> int:
        self.rows = len(df)
        return self.write_override if self.write_override is not None else self.rows


def clean_frame(rows: int = 7) -> pd.DataFrame:
    return pd.DataFrame({"survey_year": [2024] * rows, "response_id": [str(i) for i in range(rows)]})


def create_raw_files(raw_dir: Path, years=(2024,)) -> None:
    raw_dir.mkdir(parents=True, exist_ok=True)
    for year in years:
        (raw_dir / STACKOVERFLOW_ASSETS[year].filename).write_text("x")
    for asset in MACRO_ASSETS.values():
        (raw_dir / asset.filename).write_text("x")


def make_service(tmp_path: Path, result: FakeResult | None = None, **kwargs):
    config = AppConfig(raw_data_dir=tmp_path / "raw")
    repo = kwargs.pop("repo", FakeRepo())
    store = kwargs.pop("store", FakeStore())
    runner = FakeRunner(result or FakeResult(clean_frame(), make_summary(), make_quarantine(), pd.DataFrame()))
    service = AuditService(config, repo, store, runner_factory=lambda cfg: runner, **kwargs)
    return service, repo, store, runner


# ---------------------------------------------------------------------------
# get_system_status
# ---------------------------------------------------------------------------
def test_status_before_anything_reports_missing_files(tmp_path: Path) -> None:
    service, *_ = make_service(tmp_path)
    status = service.get_system_status()
    assert status["ready"] is False
    assert status["raw"]["all_present"] is False
    assert "wb_ppp" in status["raw"]["missing"]
    assert status["latest_run"] is None


# ---------------------------------------------------------------------------
# run_full_ingestion
# ---------------------------------------------------------------------------
def test_ingestion_saves_everything_and_becomes_ready(tmp_path: Path) -> None:
    create_raw_files(tmp_path / "raw")
    service, repo, store, runner = make_service(tmp_path)

    summary = service.run_full_ingestion(years=(2024,))

    assert runner.years_seen == (2024,)
    assert repo.initialized and repo.runs[0] is summary
    assert store.rows == 7
    status = service.get_system_status()
    assert status["ready"] is True
    assert status["processed"]["rows"] == 7


def test_ingestion_without_raw_files_raises_not_ready(tmp_path: Path) -> None:
    service, *_ = make_service(tmp_path)
    with pytest.raises(DatasetNotReadyError):
        service.run_full_ingestion(years=(2024,))


def test_ingestion_fetches_missing_files_when_allowed(tmp_path: Path) -> None:
    calls = []

    def fake_fetch(raw_dir: Path, years):
        calls.append(years)
        create_raw_files(raw_dir, years)

    service, *_ = make_service(tmp_path, fetcher=fake_fetch)
    service.run_full_ingestion(fetch_missing=True, years=(2024,))
    assert calls == [(2024,)]


def test_ingestion_rejects_unknown_year(tmp_path: Path) -> None:
    service, *_ = make_service(tmp_path)
    with pytest.raises(ValidationError):
        service.run_full_ingestion(years=(1999,))


def test_ingestion_rejects_broken_row_conservation(tmp_path: Path) -> None:
    create_raw_files(tmp_path / "raw")
    bad = FakeResult(clean_frame(), make_summary(raw_rows=99), make_quarantine(), pd.DataFrame())
    service, repo, store, _ = make_service(tmp_path, result=bad)
    with pytest.raises(PipelineIntegrityError):
        service.run_full_ingestion(years=(2024,))
    assert repo.runs == [] and store.rows == 0  # nothing saved


def test_ingestion_rejects_frame_and_summary_mismatch(tmp_path: Path) -> None:
    create_raw_files(tmp_path / "raw")
    bad = FakeResult(clean_frame(6), make_summary(), make_quarantine(), pd.DataFrame())
    service, *_ = make_service(tmp_path, result=bad)
    with pytest.raises(PipelineIntegrityError):
        service.run_full_ingestion(years=(2024,))


def test_ingestion_rejects_duplicate_primary_keys(tmp_path: Path) -> None:
    create_raw_files(tmp_path / "raw")
    frame = clean_frame()
    frame.loc[1, "response_id"] = "0"
    bad = FakeResult(frame, make_summary(), make_quarantine(), pd.DataFrame())
    service, *_ = make_service(tmp_path, result=bad)
    with pytest.raises(PipelineIntegrityError):
        service.run_full_ingestion(years=(2024,))


def test_ingestion_fails_when_parity_check_fails(tmp_path: Path) -> None:
    create_raw_files(tmp_path / "raw")
    service, *_ = make_service(tmp_path, repo=FakeRepo(parity_ok=False))
    with pytest.raises(PipelineIntegrityError):
        service.run_full_ingestion(years=(2024,))


def test_ingestion_fails_when_parquet_writes_wrong_count(tmp_path: Path) -> None:
    create_raw_files(tmp_path / "raw")
    service, *_ = make_service(tmp_path, store=FakeStore(write_override=5))
    with pytest.raises(PipelineIntegrityError):
        service.run_full_ingestion(years=(2024,))


# ---------------------------------------------------------------------------
# get_audit_dashboard
# ---------------------------------------------------------------------------
def test_dashboard_without_runs_is_empty(tmp_path: Path) -> None:
    service, *_ = make_service(tmp_path)
    assert service.get_audit_dashboard()["has_run"] is False


def test_dashboard_shows_waterfall_reconciliation_and_history(tmp_path: Path) -> None:
    repo = FakeRepo(runs=[make_summary("run-2"), make_summary("run-1")])
    service, *_ = make_service(tmp_path, repo=repo)
    dash = service.get_audit_dashboard()

    assert dash["has_run"] is True and dash["reconciled"] is True
    assert [s["rows"] for s in dash["waterfall"]] == [10, 9, 7, 7]
    assert dash["per_year"][0]["reconciled"] is True
    assert [h["run_id"] for h in dash["history"]] == ["run-2", "run-1"]
    assert dash["unmatched_countries"] == ["Atlantis"]
    assert dash["macro_vintages"]["latest_happiness_year"] == 2025


# ---------------------------------------------------------------------------
# search_quarantine
# ---------------------------------------------------------------------------
def test_search_quarantine_defaults_to_latest_run_and_decodes_payload(tmp_path: Path) -> None:
    repo = FakeRepo(runs=[make_summary("run-1")], quarantine=make_quarantine("run-1"))
    service, *_ = make_service(tmp_path, repo=repo)

    page = service.search_quarantine(reason="nomadic")
    assert page["run_id"] == "run-1"
    assert page["total"] == 1 and page["has_more"] is False
    assert page["items"][0]["raw_payload"] == {"Country": "Nomadic"}


def test_search_quarantine_pagination(tmp_path: Path) -> None:
    repo = FakeRepo(runs=[make_summary("run-1")], quarantine=make_quarantine("run-1"))
    service, *_ = make_service(tmp_path, repo=repo)
    page = service.search_quarantine(limit=1, offset=0)
    assert page["total"] == 2 and len(page["items"]) == 1 and page["has_more"] is True


@pytest.mark.parametrize("kwargs", [{"limit": 0}, {"limit": 500}, {"offset": -1}, {"survey_year": 1999}])
def test_search_quarantine_validates_inputs(tmp_path: Path, kwargs) -> None:
    repo = FakeRepo(runs=[make_summary()])
    service, *_ = make_service(tmp_path, repo=repo)
    with pytest.raises(ValidationError):
        service.search_quarantine(**kwargs)


def test_search_quarantine_without_runs_raises_not_ready(tmp_path: Path) -> None:
    service, *_ = make_service(tmp_path)
    with pytest.raises(DatasetNotReadyError):
        service.search_quarantine()
