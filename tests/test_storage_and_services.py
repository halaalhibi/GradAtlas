"""Tests for GradAtlas storage and analytical services."""

import duckdb
import numpy as np
import pandas as pd
import pytest

import cli
from domain.errors import ValidationError
from domain.models import ProfileQuery, RankingWeights
from services.aggregations import compute_median_ranges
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

    usa = result["series"][0]
    by_year = dict(zip(result["years"], usa["remote_flexible_pct"], strict=True))
    assert by_year[2020] is None and by_year[2021] is None
    assert by_year[2019] == by_year[2022] == 100.0
    for metric, counts in usa["sample_sizes"].items():
        assert len(counts) == len(result["years"]) == len(usa[metric])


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


def test_every_metric_reports_its_own_sample_size_and_respects_min_n(tmp_path) -> None:
    store = ParquetAnalyticsStore(tmp_path / "small.parquet")
    store.write_clean_responses(
        pd.DataFrame(
            {
                "survey_year": [2024] * 4,
                "country_iso": ["DEU"] * 4,
                "country_name": ["Germany"] * 4,
                "exp_band": ["0-2"] * 4,
                "years_pro": [1.0] * 4,
                "ed_level": ["bachelors"] * 4,
                "work_mode": ["remote", "hybrid", "in_person", None],
                "roles_clean": ["Backend Developer"] * 4,
                "languages_clean": ["Python", "Python;SQL", None, None],
                "salary_usd_annual": [50_000.0, 70_000.0, None, None],
                "salary_ppp_usd": [60_000.0, None, None, None],
                "ppp_source_year": [2024] * 4,
                "happiness_source_year": [2024] * 4,
            }
        )
    )
    analytics = AnalyticsService(store)

    germany = analytics.get_historical_trends(ProfileQuery(min_n=2), ["DEU"])["series"][0]
    sizes = {metric: counts[5] for metric, counts in germany["sample_sizes"].items()}
    assert sizes == {
        "median_ppp_usd": 1,
        "median_usd": 2,
        "remote_flexible_pct": 3,
        "stack_adoption_pct": 2,
    }
    assert germany["median_usd"][5] == 60_000.0
    assert germany["median_ppp_usd"][5] is None
    assert germany["remote_flexible_pct"][5] == 66.67

    role = analytics.get_role_decision_matrix(ProfileQuery(min_n=2))[0]
    assert (role.salary.median_usd, role.salary.median_ppp_usd) == (60_000.0, None)
    assert (role.salary.n_measured, role.salary.n_measured_ppp) == (2, 1)
    assert role.share_pct == 100.0

    strict = ProfileQuery(min_n=3)
    assert analytics.get_language_quadrant(strict) == []
    assert analytics.get_education_payoff(strict)[0]["salary"].median_usd is None
    assert analytics.get_experience_salary_density(strict)["percentiles"]["p50"][0] is None


def test_median_range_is_wide_for_small_samples_and_tight_for_large_ones() -> None:
    rng = np.random.default_rng(0)
    frame = pd.DataFrame(
        {"group": ["small"] * 31 + ["large"] * 3000, "pay": rng.lognormal(11, 0.5, 3031)}
    )
    ranges = compute_median_ranges(frame, "group", "pay")
    for group in ("small", "large"):
        low, high = ranges[group]
        assert low <= frame.loc[frame["group"] == group, "pay"].median() <= high
    assert (ranges["small"][1] - ranges["small"][0]) > 4 * (ranges["large"][1] - ranges["large"][0])


def test_any_is_an_explicit_no_filter_value_and_rankings_carry_a_pay_range(ingested_container) -> None:
    assert ProfileQuery(exp_band="any", ed_level="ANY", work_mode=" any ").exp_band is None
    result = ingested_container.ranking.rank_countries(ProfileQuery(min_n=1), RankingWeights())
    for row in result["ranked"]:
        low, high = row.pay_median_range
        assert low <= row.salary.median_ppp_usd <= high
    header = ingested_container.ranking.export_rankings_csv(ProfileQuery(min_n=1), RankingWeights())
    assert "pay_median_low,pay_median_high" in header.splitlines()[0]


def test_cautious_ranking_scores_the_low_end_of_each_range(ingested_container, capsys) -> None:
    query = ProfileQuery(min_n=1)
    trusting = ingested_container.ranking.rank_countries(query, RankingWeights())["ranked"]
    cautious = ingested_container.ranking.rank_countries(query, RankingWeights(cautious=True))["ranked"]
    for row in trusting:
        assert row.pay_scored_usd == row.salary.median_ppp_usd
    for row in cautious:
        assert row.pay_scored_usd == row.pay_median_range[0] <= row.salary.median_ppp_usd

    with pytest.raises(ValidationError):
        RankingWeights(cautious="yes")
    data_dir = str(ingested_container.config.raw_data_dir.parent)
    assert cli.main(["--data-dir", data_dir, "rank", "--min-n", "1", "--cautious", "--csv"]) == 0
    assert capsys.readouterr().out.splitlines()[0].endswith("pay_scored_usd")


def test_home_baseline_respects_min_n_and_unknown_countries(ingested_container) -> None:
    ranking = ingested_container.ranking
    usa = ranking.home_baseline("usa", ProfileQuery(min_n=1), RankingWeights(pay_mode="nominal"))
    assert (usa["country_iso"], usa["country_name"], usa["pay_mode"]) == ("USA", "United States", "nominal")
    assert usa["median_pay"] == 90_000.0 and usa["n_measured"] == 6
    assert ranking.home_baseline("USA", ProfileQuery(min_n=100), RankingWeights())["median_pay"] is None

    nowhere = ranking.home_baseline("ZZZ", ProfileQuery(min_n=1), RankingWeights())
    assert nowhere["median_pay"] is None and nowhere["n_measured"] == 0
    with pytest.raises(ValidationError):
        ranking.home_baseline("U$A", ProfileQuery(), RankingWeights())
