"""DuckDB relational repository for ETL audit runs, quarantine inspection, and macroeconomic indicators."""

from collections.abc import Iterator
from contextlib import contextmanager
import json
from dataclasses import asdict
from pathlib import Path
import time

import duckdb
import pandas as pd

from domain.contracts import MetadataRepository
from domain.errors import StorageError
from domain.models import AuditRunSummary, QuarantineRecord, YearAuditMetrics


# audit_runs columns holding lists or dicts, stored as JSON text.
_JSON_COLUMNS: tuple[str, ...] = (
    "survey_years",
    "unmatched_countries",
    "review_reasons",
    "quarantine_reasons",
    "per_year",
)
_LOCK_WAIT_SECONDS: float = 15.0
_LOCK_RETRY_SECONDS: float = 0.1


class DuckDBRepository(MetadataRepository):
    """Embedded analytical SQL repository enforcing primary-key integrity on operational and macro tables."""

    def __init__(self, db_path: Path, parquet_path: Path | None = None) -> None:
        """Configure DuckDB file path and optional Parquet target for zero-copy SQL views."""
        self.db_path = Path(db_path)
        self.parquet_path = parquet_path

    def _open(self) -> duckdb.DuckDBPyConnection:
        """Open the database, waiting while another process (e.g. the CLI beside the server) holds it."""
        deadline = time.monotonic() + _LOCK_WAIT_SECONDS
        while True:
            try:
                return duckdb.connect(str(self.db_path))
            except duckdb.Error as exc:
                if "lock" not in str(exc).lower():
                    raise StorageError(
                        f"Cannot open database {self.db_path}: {exc} "
                        "If the file is corrupt, delete it and run `ingest` again."
                    ) from exc
                if time.monotonic() >= deadline:
                    raise StorageError(
                        f"Database {self.db_path} is in use by another process. Try again in a moment."
                    ) from exc
            time.sleep(_LOCK_RETRY_SECONDS)

    @contextmanager
    def _connect(self) -> Iterator[duckdb.DuckDBPyConnection]:
        """Open a short-lived connection, translating DuckDB failures into StorageError."""
        con = self._open()
        try:
            yield con
        except duckdb.Error as exc:
            raise StorageError(f"Database query failed on {self.db_path}: {exc}") from exc
        finally:
            con.close()

    def initialize_schema(self) -> None:
        """Create `audit_runs`, `quarantine_rows`, and `country_indicators` tables if absent."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            con.execute("""
                CREATE TABLE IF NOT EXISTS audit_runs (
                    run_id VARCHAR PRIMARY KEY,
                    ran_at VARCHAR,
                    survey_years VARCHAR,
                    raw_rows BIGINT,
                    replays_removed BIGINT,
                    quarantined_rows BIGINT,
                    kept_rows BIGINT,
                    review_flagged_rows BIGINT,
                    measured_salaries BIGINT,
                    recovered_fx_salaries BIGINT,
                    salary_coverage_pct DOUBLE,
                    unmatched_countries VARCHAR,
                    review_reasons VARCHAR,
                    quarantine_reasons VARCHAR,
                    per_year VARCHAR,
                    latest_ppp_year INTEGER,
                    latest_happiness_year INTEGER
                )
            """)
            con.execute("""
                CREATE TABLE IF NOT EXISTS quarantine_rows (
                    run_id VARCHAR,
                    row_num INTEGER,
                    survey_year INTEGER,
                    response_id VARCHAR,
                    reason VARCHAR,
                    raw_payload_json VARCHAR,
                    PRIMARY KEY (run_id, row_num)
                )
            """)
            con.execute("""
                CREATE TABLE IF NOT EXISTS country_indicators (
                    country_iso VARCHAR,
                    country_name VARCHAR,
                    year INTEGER,
                    ppp_factor DOUBLE,
                    fx_rate DOUBLE,
                    happiness_score DOUBLE,
                    PRIMARY KEY (country_iso, year)
                )
            """)

    def save_ingestion_run(
        self,
        summary: AuditRunSummary,
        quarantine_records: list[QuarantineRecord],
        country_indicators: pd.DataFrame,
    ) -> None:
        """Atomically persist an ETL run summary, quarantined records, and macro indicators inside one transaction."""
        self.initialize_schema()

        # Lists and dicts are serialized as JSON text columns.
        data = asdict(summary)
        for key in _JSON_COLUMNS:
            data[key] = json.dumps(data[key])

        q_df = (
            pd.DataFrame(
                [
                    {
                        "run_id": r.run_id,
                        "row_num": i,
                        "survey_year": int(r.survey_year),
                        "response_id": r.response_id,
                        "reason": r.reason,
                        "raw_payload_json": r.raw_payload_json,
                    }
                    for i, r in enumerate(quarantine_records)
                ]
            )
            if quarantine_records
            else None
        )

        ind_cols = ["country_iso", "country_name", "year", "ppp_factor", "fx_rate", "happiness_score"]
        ind_df = (
            country_indicators.loc[:, ind_cols].copy()
            if country_indicators is not None and not country_indicators.empty
            else None
        )

        with self._connect() as con:
            try:
                con.execute("BEGIN TRANSACTION")
                con.execute("DELETE FROM audit_runs WHERE run_id = ?", [summary.run_id])
                con.execute(
                    "INSERT INTO audit_runs VALUES (" + ", ".join(["?"] * 17) + ")",
                    list(data.values()),
                )
                con.execute("DELETE FROM quarantine_rows WHERE run_id = ?", [summary.run_id])
                if q_df is not None:
                    con.register("_q_df", q_df)
                    con.execute(
                        "INSERT INTO quarantine_rows "
                        "SELECT run_id, row_num, survey_year, response_id, reason, raw_payload_json FROM _q_df"
                    )
                con.execute("DELETE FROM country_indicators")
                if ind_df is not None:
                    con.register("_ind_df", ind_df)
                    con.execute(
                        "INSERT INTO country_indicators "
                        "SELECT country_iso, country_name, year, ppp_factor, fx_rate, happiness_score FROM _ind_df"
                    )
                if self.parquet_path is not None and Path(self.parquet_path).exists():
                    con.execute(
                        "CREATE OR REPLACE TABLE clean_responses AS SELECT * FROM read_parquet(?)",
                        [str(self.parquet_path)],
                    )
                con.execute("COMMIT")
            except Exception as e:
                con.execute("ROLLBACK")
                raise StorageError(f"Could not save ingestion run: {e}") from e

    def get_latest_audit_run(self) -> AuditRunSummary | None:
        """Fetch the newest persisted ETL audit summary, or None if no run exists."""
        runs = self.list_audit_runs(limit=1)
        if len(runs) == 0:
            return None
        return runs[0]

    def list_audit_runs(self, limit: int = 10) -> list[AuditRunSummary]:
        """Return historical ETL audit runs ordered newest first."""
        if not self.db_path.exists():
            return []
        self.initialize_schema()
        with self._connect() as con:
            cursor = con.execute("SELECT * FROM audit_runs ORDER BY ran_at DESC LIMIT ?", [limit])
            names = [column[0] for column in cursor.description]
            rows = cursor.fetchall()

        runs: list[AuditRunSummary] = []
        for row in rows:
            record = dict(zip(names, row, strict=True))
            record |= {name: json.loads(record[name]) for name in _JSON_COLUMNS}
            record["per_year"] = [YearAuditMetrics(**year) for year in record["per_year"]]
            runs.append(AuditRunSummary(**record))
        return runs

    def query_quarantine_rows(
        self,
        *,
        run_id: str | None = None,
        reason: str | None = None,
        survey_year: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[QuarantineRecord], int]:
        """Execute parameterized SQL query over quarantined rows with optional filters and pagination."""
        if not self.db_path.exists():
            return [], 0
        self.initialize_schema()

        conditions = []
        params = []
        if run_id is not None:
            conditions.append("run_id = ?")
            params.append(run_id)
        if reason is not None:
            conditions.append("reason = ?")
            params.append(reason)
        if survey_year is not None:
            conditions.append("survey_year = ?")
            params.append(survey_year)

        where = ""
        if conditions:
            where = "WHERE " + " AND ".join(conditions)

        with self._connect() as con:
            total = con.execute("SELECT COUNT(*) FROM quarantine_rows " + where, params).fetchone()[0]
            rows = con.execute(
                "SELECT run_id, survey_year, response_id, reason, raw_payload_json "
                "FROM quarantine_rows " + where + " ORDER BY run_id, row_num LIMIT ? OFFSET ?",
                params + [limit, offset],
            ).fetchall()

        records = [QuarantineRecord(*row) for row in rows]
        return records, total

    def get_country_indicators(
        self,
        country_iso: str | None = None,
    ) -> list[dict[str, object]]:
        """Query historical World Bank PPP and World Happiness panel records."""
        if not self.db_path.exists():
            return []
        self.initialize_schema()

        sql = "SELECT country_iso, country_name, year, ppp_factor, fx_rate, happiness_score FROM country_indicators"
        params = []
        if country_iso is not None:
            sql += " WHERE country_iso = ?"
            params.append(country_iso.upper())
        sql += " ORDER BY country_iso, year"

        with self._connect() as con:
            cursor = con.execute(sql, params)
            names = [c[0] for c in cursor.description]
            rows = cursor.fetchall()

        return [dict(zip(names, row, strict=True)) for row in rows]

    def verify_parquet_parity(self, expected_rows: int) -> bool:
        """Verify via DuckDB `read_parquet` and `clean_responses` that both stores equal `expected_rows`."""
        if self.parquet_path is None or not Path(self.parquet_path).exists():
            return False
        with self._connect() as con:
            parquet_count = int(
                con.execute(
                    "SELECT COUNT(*) FROM read_parquet(?)",
                    [str(self.parquet_path)],
                ).fetchone()[0]
            )
            if parquet_count != expected_rows:
                return False
            tables = {row[0] for row in con.execute("SHOW TABLES").fetchall()}
            if "clean_responses" not in tables:
                return False
            db_count = int(con.execute("SELECT COUNT(*) FROM clean_responses").fetchone()[0])
            return db_count == expected_rows
