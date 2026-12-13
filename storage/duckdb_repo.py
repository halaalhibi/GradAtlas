"""DuckDB relational repository for ETL audit runs, quarantine inspection, and macroeconomic indicators."""

import json
from dataclasses import asdict
from pathlib import Path

import duckdb
import pandas as pd

from domain.contracts import MetadataRepository
from domain.errors import StorageError
from domain.models import AuditRunSummary, QuarantineRecord, YearAuditMetrics


class DuckDBRepository(MetadataRepository):
    """Embedded analytical SQL repository enforcing primary-key integrity on operational and macro tables."""

    def __init__(self, db_path: Path, parquet_path: Path | None = None) -> None:
        """Configure DuckDB file path and optional Parquet target for zero-copy SQL views."""
        self.db_path = Path(db_path)
        self.parquet_path = parquet_path

    def initialize_schema(self) -> None:
        """Create `audit_runs`, `quarantine_rows`, and `country_indicators` tables if absent."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        con = duckdb.connect(str(self.db_path))
        try:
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
        finally:
            con.close()

    def save_ingestion_run(
        self,
        summary: AuditRunSummary,
        quarantine_records: list[QuarantineRecord],
        country_indicators: pd.DataFrame,
    ) -> None:
        """Atomically persist an ETL run summary, quarantined records, and macro indicators inside one transaction."""
        self.initialize_schema()

        # lists and dicts are stored as JSON text
        data = asdict(summary)
        for key in ["survey_years", "unmatched_countries", "review_reasons", "quarantine_reasons", "per_year"]:
            data[key] = json.dumps(data[key])

        quarantine_rows = []
        for i, r in enumerate(quarantine_records):
            quarantine_rows.append((r.run_id, i, r.survey_year, r.response_id, r.reason, r.raw_payload_json))

        indicator_rows = []
        for row in country_indicators.to_dict("records"):
            values = []
            for col in ["country_iso", "country_name", "year", "ppp_factor", "fx_rate", "happiness_score"]:
                value = row.get(col)
                if pd.isna(value):
                    value = None
                values.append(value)
            indicator_rows.append(values)

        con = duckdb.connect(str(self.db_path))
        try:
            con.execute("BEGIN TRANSACTION")
            con.execute(
                "INSERT INTO audit_runs VALUES (" + ", ".join(["?"] * 17) + ")",
                list(data.values()),
            )
            if quarantine_rows:
                con.executemany("INSERT INTO quarantine_rows VALUES (?, ?, ?, ?, ?, ?)", quarantine_rows)
            con.execute("DELETE FROM country_indicators")
            if indicator_rows:
                con.executemany("INSERT INTO country_indicators VALUES (?, ?, ?, ?, ?, ?)", indicator_rows)
            con.execute("COMMIT")
        except Exception as e:
            con.execute("ROLLBACK")
            raise StorageError(f"Could not save ingestion run: {e}")
        finally:
            con.close()

    def get_latest_audit_run(self) -> AuditRunSummary | None:
        """Fetch the newest persisted ETL audit summary, or None if no run exists."""
        runs = self.list_audit_runs(limit=1)
        if len(runs) == 0:
            return None
        return runs[0]

    def list_audit_runs(self, limit: int = 10) -> list[AuditRunSummary]:
        """Return historical ETL audit runs ordered newest first."""
        self.initialize_schema()
        con = duckdb.connect(str(self.db_path))
        try:
            rows = con.execute(
                "SELECT * FROM audit_runs ORDER BY ran_at DESC LIMIT ?", [limit]
            ).fetchall()
        finally:
            con.close()

        runs = []
        for row in rows:
            row = list(row)
            # columns 2, 11, 12, 13, 14 were saved as JSON text
            for i in [2, 11, 12, 13, 14]:
                row[i] = json.loads(row[i])
            row[14] = [YearAuditMetrics(**y) for y in row[14]]
            runs.append(AuditRunSummary(*row))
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

        con = duckdb.connect(str(self.db_path))
        try:
            total = con.execute("SELECT COUNT(*) FROM quarantine_rows " + where, params).fetchone()[0]
            rows = con.execute(
                "SELECT run_id, survey_year, response_id, reason, raw_payload_json "
                "FROM quarantine_rows " + where + " ORDER BY run_id, row_num LIMIT ? OFFSET ?",
                params + [limit, offset],
            ).fetchall()
        finally:
            con.close()

        records = [QuarantineRecord(*row) for row in rows]
        return records, total

    def get_country_indicators(
        self,
        country_iso: str | None = None,
    ) -> list[dict[str, object]]:
        """Query historical World Bank PPP and World Happiness panel records."""
        self.initialize_schema()

        sql = "SELECT country_iso, country_name, year, ppp_factor, fx_rate, happiness_score FROM country_indicators"
        params = []
        if country_iso is not None:
            sql += " WHERE country_iso = ?"
            params.append(country_iso.upper())
        sql += " ORDER BY country_iso, year"

        con = duckdb.connect(str(self.db_path))
        try:
            cursor = con.execute(sql, params)
            names = [c[0] for c in cursor.description]
            rows = cursor.fetchall()
        finally:
            con.close()

        return [dict(zip(names, row)) for row in rows]

    def verify_parquet_parity(self, expected_rows: int) -> bool:
        """Verify via DuckDB `read_parquet` that the columnar store row count equals `expected_rows`."""
        if self.parquet_path is None or not Path(self.parquet_path).exists():
            return False
        con = duckdb.connect()
        try:
            count = con.execute(f"SELECT COUNT(*) FROM read_parquet('{self.parquet_path}')").fetchone()[0]
        finally:
            con.close()
        return count == expected_rows
