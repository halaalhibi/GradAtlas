"""Unit tests for domain model validation, priority weight normalization, and error serialization."""

import pytest

from domain.errors import ValidationError, NotFoundError
from domain.models import ProfileQuery, RankingWeights, YearAuditMetrics


def test_profile_query_validates_bounds_and_normalizes_tuples() -> None:
    query = ProfileQuery(
        roles=("  backend developer ", "Backend Developer", ""),
        languages=(" Python ", "Python", " Rust "),
        year_start=2019,
        year_end=2026,
        min_n=10,
    )

    assert query.roles == ("Backend Developer",)
    assert query.languages == ("Python", "Rust")

    with pytest.raises(ValidationError):
        ProfileQuery(year_start=2027)

    with pytest.raises(ValidationError):
        ProfileQuery(year_start=2025, year_end=2024)

    with pytest.raises(ValidationError):
        ProfileQuery(min_n=0)


def test_ranking_weights_normalization_and_zero_guard() -> None:
    weights = RankingWeights(
        pay_weight=40,
        qol_weight=30,
        demand_weight=20,
        remote_weight=10,
    )

    assert weights.normalized == {
        "pay": 0.4,
        "qol": 0.3,
        "demand": 0.2,
        "remote": 0.1,
    }
    assert sum(weights.normalized.values()) == pytest.approx(1.0)

    with pytest.raises(ValidationError):
        RankingWeights(0, 0, 0, 0)

    with pytest.raises(ValidationError):
        RankingWeights(pay_weight=101)


def test_year_audit_metrics_reconciliation_property() -> None:
    metrics = YearAuditMetrics(
        survey_year=2024,
        raw_rows=10,
        replays_removed=2,
        quarantined_rows=3,
        kept_rows=5,
        review_flagged_rows=1,
        measured_salaries=4,
        recovered_fx_salaries=1,
    )
    assert metrics.reconciled is True

    unreconciled = YearAuditMetrics(
        survey_year=2024,
        raw_rows=10,
        replays_removed=2,
        quarantined_rows=3,
        kept_rows=4,
        review_flagged_rows=1,
        measured_salaries=4,
        recovered_fx_salaries=1,
    )
    assert unreconciled.reconciled is False


def test_gradatlas_error_payload_envelope() -> None:
    error = NotFoundError(
        "Country not found",
        details={"country_iso": "ZZZ"},
    )

    assert error.to_payload() == {
        "error": {
            "code": "not_found",
            "message": "Country not found",
            "details": {"country_iso": "ZZZ"},
        }
    }
    assert "traceback" not in str(error.to_payload()).lower()


def test_profile_query_rejects_delimiter_injection_and_oversized_payloads() -> None:
    with pytest.raises(ValidationError):
        ProfileQuery(languages=("C;Python",))

    with pytest.raises(ValidationError):
        ProfileQuery(roles=("Backend;Frontend",))

    with pytest.raises(ValidationError):
        ProfileQuery(languages=("Python\x00",))

    with pytest.raises(ValidationError):
        ProfileQuery(languages=("A" * 101,))

    with pytest.raises(ValidationError):
        ProfileQuery(languages=tuple(f"Lang{i}" for i in range(101)))
