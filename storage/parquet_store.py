"""PyArrow Parquet columnar writer and Polars lazy query store for cleaned survey responses."""

import os
from pathlib import Path

import pandas as pd
import polars as pl

from domain.contracts import AnalyticsStore
from domain.errors import DatasetNotReadyError, GradAtlasError, StorageError
from domain.models import (
    CANONICAL_JOB_ROLES,
    EDUCATION_LEVEL_LABELS,
    EXPERIENCE_BAND_LABELS,
    ProfileQuery,
    WORK_MODE_LABELS,
)


def _semicolon_token_filter(
    column_name: str,
    tokens: tuple[str, ...],
    match_mode: str,
) -> pl.Expr:
    """Build exact case-insensitive token boundary predicate over semicolon-delimited text."""
    wrapped = pl.concat_str(
        [pl.lit(";"), pl.col(column_name).str.to_lowercase(), pl.lit(";")]
    )
    checks = [
        wrapped.str.contains(f";{token.lower()};", literal=True).fill_null(False)
        for token in tokens
    ]
    if match_mode == "all":
        return pl.all_horizontal(checks)
    return pl.any_horizontal(checks)


def _collect(lazy_frame: pl.LazyFrame) -> pl.DataFrame:
    """Execute a lazy query, translating Polars failures (e.g. a corrupt file) into StorageError."""
    try:
        return lazy_frame.collect()
    except pl.exceptions.PolarsError as exc:
        raise StorageError(
            f"Cannot read the cleaned Parquet dataset: {exc}. Run `ingest` again to rebuild it."
        ) from exc


class ParquetAnalyticsStore(AnalyticsStore):
    """High-speed columnar store supporting Polars lazy predicate and column pushdown across 500k+ records."""

    def __init__(self, parquet_path: Path) -> None:
        """Bind analytics store to the target Parquet dataset path."""
        self.parquet_path = Path(parquet_path)
        self._catalog_cache: tuple[tuple[int, int], dict[str, list[object]]] | None = None

    def is_ready(self) -> bool:
        """Return True when the Parquet file exists on disk and contains at least one row."""
        if not self.parquet_path.exists() or self.parquet_path.stat().st_size == 0:
            return False
        try:
            return self.row_count() > 0
        except (GradAtlasError, OSError, pl.exceptions.PolarsError):
            return False

    def write_clean_responses(self, df: pd.DataFrame) -> int:
        """Write cleaned survey responses atomically using Zstd compression and return row count."""
        self.parquet_path.parent.mkdir(parents=True, exist_ok=True)
        part_path = self.parquet_path.with_name(f"{self.parquet_path.name}.part")
        try:
            pl_df = pl.from_pandas(df)
            pl_df.write_parquet(part_path, compression="zstd")
            os.replace(part_path, self.parquet_path)
            self._catalog_cache = None
        except Exception as exc:
            part_path.unlink(missing_ok=True)
            raise StorageError(
                f"Failed to write cleaned Parquet dataset to {self.parquet_path}: {exc}"
            ) from exc
        return int(len(df))

    def scan(self) -> pl.LazyFrame:
        """Open a Polars lazy scan over the Parquet dataset, raising DatasetNotReadyError if missing."""
        if not self.parquet_path.exists() or self.parquet_path.stat().st_size == 0:
            raise DatasetNotReadyError(
                f"Cleaned Parquet dataset is not ready at {self.parquet_path}. Run `ingest` first."
            )
        return pl.scan_parquet(self.parquet_path)

    def row_count(self) -> int:
        """Return persisted row count via lazy Parquet metadata scan."""
        return int(_collect(self.scan().select(pl.len())).item())

    @staticmethod
    def _build_filter_expr(
        query: ProfileQuery,
        *,
        country_isos: tuple[str, ...] | list[str] | None = None,
        include_years: bool = True,
        include_exp_band: bool = True,
        include_ed_level: bool = True,
        include_work_mode: bool = True,
        include_roles: bool = True,
        include_languages: bool = True,
    ) -> pl.Expr:
        """Compose a lazy Polars row predicate expression honoring selective filter toggles."""
        exprs: list[pl.Expr] = []

        if include_years:
            exprs.append(pl.col("survey_year").is_between(query.year_start, query.year_end))
        if country_isos is not None:
            normalized_isos = [c.strip().upper() for c in country_isos if c and c.strip()]
            exprs.append(pl.col("country_iso").is_in(normalized_isos))
        if include_exp_band and query.exp_band is not None:
            exprs.append(pl.col("exp_band") == query.exp_band)
        if include_ed_level and query.ed_level is not None:
            exprs.append(pl.col("ed_level") == query.ed_level)
        if include_work_mode and query.work_mode is not None:
            exprs.append(pl.col("work_mode") == query.work_mode)
        if include_roles and query.roles:
            exprs.append(_semicolon_token_filter("roles_clean", query.roles, query.role_match))
        if include_languages and query.languages:
            exprs.append(
                _semicolon_token_filter("languages_clean", query.languages, query.language_match)
            )

        if not exprs:
            return pl.lit(True)
        return pl.all_horizontal(exprs)

    def scan_filtered(self, query: ProfileQuery) -> pl.LazyFrame:
        """Apply unified year, experience, education, work-mode, role, and language filters lazily."""
        return self.scan().filter(self._build_filter_expr(query))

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
        """Push down row filters and column projection lazily to Parquet and return a compact Pandas frame."""
        selected_cols = list(dict.fromkeys(columns))
        predicate = self._build_filter_expr(
            query,
            country_isos=country_isos,
            include_years=include_years,
            include_exp_band=include_exp_band,
            include_ed_level=include_ed_level,
            include_work_mode=include_work_mode,
            include_roles=include_roles,
            include_languages=include_languages,
        )
        return _collect(self.scan().filter(predicate).select(selected_cols)).to_pandas()

    def get_filter_catalog(self) -> dict[str, list[object]]:
        """Return sorted available job roles, languages, countries, and survey years for UI controls."""
        lf = self.scan()
        stat = self.parquet_path.stat()
        cache_key = (stat.st_mtime_ns, stat.st_size)
        if self._catalog_cache is not None and self._catalog_cache[0] == cache_key:
            return self._catalog_cache[1]

        raw_roles = _collect(
            lf.select(
                pl.col("roles_clean")
                .drop_nulls()
                .str.split(";")
                .explode()
                .str.strip_chars()
                .alias("role")
            )
            .filter(pl.col("role") != "")
            .unique()
        )["role"].to_list()
        present_role_set = set(raw_roles)
        canonical_order = [r for r in CANONICAL_JOB_ROLES if r in present_role_set]
        extra_roles = sorted(present_role_set - set(CANONICAL_JOB_ROLES))
        roles = canonical_order + extra_roles

        languages = sorted(
            _collect(
                lf.select(
                    pl.col("languages_clean")
                    .drop_nulls()
                    .str.split(";")
                    .explode()
                    .str.strip_chars()
                    .alias("lang")
                )
                .filter(pl.col("lang") != "")
                .unique()
            )["lang"].to_list()
        )

        countries_df = _collect(
            lf.select(["country_iso", "country_name"])
            .filter(pl.col("country_iso").is_not_null() & pl.col("country_name").is_not_null())
            .unique()
            .sort(["country_name", "country_iso"])
        )
        countries: list[object] = [
            {"country_iso": str(iso), "country_name": str(name)}
            for iso, name in countries_df.iter_rows()
        ]

        years = sorted(
            int(y)
            for y in _collect(lf.select(pl.col("survey_year").drop_nulls().unique()))[
                "survey_year"
            ].to_list()
        )

        catalog: dict[str, list[object]] = {
            "roles": list(roles),
            "languages": list(languages),
            "countries": countries,
            "years": list(years),
            "exp_bands": list(EXPERIENCE_BAND_LABELS.keys()),
            "ed_levels": list(EDUCATION_LEVEL_LABELS.keys()),
            "work_modes": list(WORK_MODE_LABELS.keys()),
        }
        self._catalog_cache = (cache_key, catalog)
        return catalog
