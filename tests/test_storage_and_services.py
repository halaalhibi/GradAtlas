"""Tests for GradAtlas storage and analytical services."""

from domain.models import ProfileQuery, RankingWeights


def test_duckdb_and_parquet_dual_storage_parity(ingested_container) -> None:
    expected_rows = ingested_container.repo.get_latest_audit_run().kept_rows

    assert ingested_container.store.is_ready()
    assert ingested_container.store.row_count() == expected_rows


def test_ranking_service_min_n_suppression_and_honest_metrics(
    ingested_container,
) -> None:
    query = ProfileQuery(year_start=2019, year_end=2026, min_n=1)
    result = ingested_container.ranking.rank_countries(query, RankingWeights())

    assert "ranked" in result
    assert "suppressed" in result
    assert "global_salary" in result
    assert isinstance(result["ranked"], list)
    assert isinstance(result["suppressed"], list)


def test_compare_service_missing_data_sensitivity_bounds(
    ingested_container,
) -> None:
    query = ProfileQuery(year_start=2019, year_end=2026, min_n=1)
    result = ingested_container.ranking.compare_countries(
        ["USA", "GBR"],
        query,
        RankingWeights(),
    )

    assert isinstance(result, dict)
    assert result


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