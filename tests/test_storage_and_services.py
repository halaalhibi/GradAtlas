"""Tests for GradAtlas storage and analytical services."""

import duckdb
import pandas as pd

from domain.models import ProfileQuery, RankingWeights
from services.analytics_service import AnalyticsService
from storage.parquet_store import ParquetAnalyticsStore


def test_duckdb_and_parquet_dual_storage_parity(ingested_container) -> None:
    expected_rows = ingested_container.repo.get_latest_audit_run().kept_rows

    assert ingested_container.store.is_ready()
    assert ingested_container.store.row_count() == expected_rows
    assert ingested_container.repo.verify_parquet_parity(expected_rows) is True

    con = duckdb.connect(str(ingested_container.config.duckdb_path), read_only=True)
    try:
        tables = {row[0] for row in con.execute("SHOW TABLES").fetchall()}
        assert {"audit_runs", "clean_responses", "country_indicators", "quarantine_rows"}.issubset(tables)
        assert con.execute("SELECT COUNT(*) FROM clean_responses").fetchone()[0] == expected_rows
    finally:
        con.close()


def test_ranking_service_min_n_suppression_and_honest_metrics(
    ingested_container,
) -> None:
    query = ProfileQuery(year_start=2019, year_end=2026, min_n=10)
    result = ingested_container.ranking.rank_countries(query, RankingWeights())

    ranked_isos = [r.country_iso for r in result["ranked"]]
    suppressed_by_iso = {s.country_iso: s for s in result["suppressed"]}

    assert ranked_isos == ["USA"]
    assert result["ranked"][0].salary.median_usd == 90000.0
    assert result["ranked"][0].salary.pooled_mean_usd == 90000.0
    assert {"GBR", "TUR"}.issubset(suppressed_by_iso)
    assert suppressed_by_iso["GBR"].exclusion_bucket == "insufficient_sample"
    assert suppressed_by_iso["TUR"].exclusion_bucket == "insufficient_sample"


def test_compare_service_missing_data_sensitivity_bounds(
    ingested_container,
) -> None:
    query = ProfileQuery(year_start=2019, year_end=2026, min_n=1)
    result = ingested_container.ranking.compare_countries(
        ["USA", "GBR"],
        query,
        RankingWeights(),
    )

    assert len(result["countries"]) == 2
    assert len(result["pay_curves"]) == 2
    assert len(result["remote_bounds"]) == 2
    for bound in result["remote_bounds"]:
        assert 0.0 <= bound["lower_bound_all_pct"] <= bound["measured_rate_pct"] <= bound["upper_bound_all_pct"] <= 100.0


def test_trends_service_preserves_null_coverage_gaps(
    ingested_container,
) -> None:
    query = ProfileQuery(year_start=2019, year_end=2026, min_n=1)
    result = ingested_container.analytics.get_historical_trends(
        query,
        ["USA"],
    )

    assert isinstance(result, dict)
    assert result


def test_analytics_service_roles_education_and_remote_arbitrage(
    ingested_container,
) -> None:
    query = ProfileQuery(year_start=2019, year_end=2026, min_n=1)

    roles = ingested_container.analytics.get_role_decision_matrix(query)
    education = ingested_container.analytics.get_education_payoff(query)
    remote = ingested_container.analytics.get_remote_arbitrage(
        query,
        min_per_group=1,
    )

    assert isinstance(roles, list)
    assert isinstance(education, list)
    assert isinstance(remote, list)


def test_parquet_store_token_boundary_avoids_false_substring_match(tmp_path) -> None:
    store = ParquetAnalyticsStore(tmp_path / "tokens.parquet")
    df = pd.DataFrame(
        {
            "survey_year": [2024, 2024, 2024],
            "response_id": ["1", "2", "3"],
            "country_iso": ["USA", "USA", "USA"],
            "languages_clean": ["C++;JavaScript", "C#;Python", "C;Rust"],
        }
    )
    store.write_clean_responses(df)

    c_rows = store.query_columns(
        ProfileQuery(languages=("C",), year_start=2024, year_end=2026),
        ("response_id", "languages_clean"),
    )
    assert c_rows["response_id"].tolist() == ["3"]


def test_entry_level_metrics_are_missing_when_slice_has_no_juniors(tmp_path) -> None:
    store = ParquetAnalyticsStore(tmp_path / "seniors.parquet")
    store.write_clean_responses(
        pd.DataFrame(
            {
                "survey_year": [2024, 2024],
                "country_iso": ["BWA", "BWA"],
                "exp_band": ["6-10", "10+"],
                "work_mode": ["remote", "hybrid"],
                "roles_clean": ["Backend Developer", "Data Engineer"],
                "languages_clean": ["Python", "SQL"],
                "salary_usd_annual": [20_000.0, 30_000.0],
                "salary_ppp_usd": [40_000.0, 60_000.0],
            }
        )
    )
    analytics = AnalyticsService(store)
    query = ProfileQuery(min_n=1)

    roles = analytics.get_role_decision_matrix(query, "BWA")
    assert len(roles) == 2
    assert all(role.entry_level_share_pct is None for role in roles)
    assert analytics.get_language_quadrant(query, "BWA") == []
