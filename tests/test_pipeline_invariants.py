"""Integration and invariant tests for the polymorphic CleaningStep ETL pipeline."""

import math
import zipfile

import numpy as np
import pandas as pd
import pytest

from domain.contracts import PipelineContext
from domain.errors import PipelineIntegrityError
from pipeline.reference import build_currency_fx_table
from pipeline.steps import (
    CompensationNormalizer,
    CountryMacroJoiner,
    IdentityValidator,
    ProfileNormalizer,
    ReplayDeduplicator,
    SchemaUnifier,
)


def make_context(frame: pd.DataFrame) -> PipelineContext:
    return PipelineContext(
        run_id="test",
        frame=frame,
        country_indicators=pd.DataFrame(),
        currency_fx=pd.DataFrame(),
    )


def test_schema_unifier_handles_2019_through_2026_drift_and_bom() -> None:
    context = make_context(pd.DataFrame([
        {
            "survey_year": 2019,
            "Respondent": "19",
            "Country": "United States",
            "ConvertedComp": "80000",
            "LanguageWorkedWith": "Python;SQL",
        },
        {
            "survey_year": 2026,
            "ResponseId": "26",
            "Country": "United States",
            "Role": "Developer, back-end",
            "WorkSetting": "Remote",
            "Compensation": "80000",
            "LanguagesHaveWorkedWith": "Python;SQL",
        },
    ]))

    SchemaUnifier().apply(context)

    frame = context.frame.set_index("survey_year")
    assert frame.loc[2019, "response_id"] == "19"
    assert frame.loc[2019, "converted_usd_raw"] == 80000
    assert frame.loc[2026, "response_id"] == "26"
    assert frame.loc[2026, "remote_raw"] == "Remote"


def test_replay_deduplicator_and_conflicting_duplicate_id_quarantine() -> None:
    context = make_context(pd.DataFrame([
        {"survey_year": 2024, "ResponseId": "same", "Country": "USA"},
        {"survey_year": 2024, "ResponseId": "same", "Country": "USA"},
        {"survey_year": 2024, "ResponseId": "conflict", "Country": "USA"},
        {"survey_year": 2024, "ResponseId": "conflict", "Country": "Canada"},
    ]))

    ReplayDeduplicator().apply(context)

    assert context.replays_by_year == {2024: 1}
    assert context.quarantined_by_year == {2024: 2}
    assert context.frame["ResponseId"].tolist() == ["same"]
    assert {row.reason for row in context.quarantine_records} == {
        "conflicting_duplicate_id"
    }


def test_identity_validator_quarantines_missing_id_country_and_nomadic() -> None:
    context = make_context(pd.DataFrame([
        {"survey_year": 2024, "response_id": "", "country_raw": "United States"},
        {"survey_year": 2024, "response_id": "2", "country_raw": ""},
        {"survey_year": 2024, "response_id": "3", "country_raw": "Nomadic"},
        {"survey_year": 2024, "response_id": "4", "country_raw": "United States"},
    ]))

    IdentityValidator().apply(context)

    assert context.frame["response_id"].tolist() == ["4"]
    assert context.quarantined_by_year == {2024: 3}
    assert {row.reason for row in context.quarantine_records} == {
        "missing_response_id",
        "missing_country",
        "non_geographic_country",
    }


def test_pipeline_integrity_error_is_a_domain_error() -> None:
    error = PipelineIntegrityError("row counts do not reconcile")

    assert error.to_payload()["error"]["code"] == "pipeline_integrity_error"
    assert error.status_code == 500


def test_compensation_normalizer_recovers_fx_and_never_zero_fills() -> None:
    fx_table = pd.DataFrame(
        [
            {"currency_code": "EUR", "year": 2024, "lcu_per_usd": 0.90},
            {"currency_code": "USD", "year": 2024, "lcu_per_usd": 1.00},
        ]
    )
    raw = pd.DataFrame(
        [
            {
                "survey_year": 2024,
                "ResponseId": "fx",
                "Country": "Germany",
                "Currency": "EUR\tEuropean Euro",
                "CompTotal": 4500.0,
                "CompFreq": "Monthly",
                "ConvertedCompYearly": np.nan,
            },
            {
                "survey_year": 2024,
                "ResponseId": "low",
                "Country": "United States",
                "Currency": "USD\tUS dollar",
                "CompTotal": np.nan,
                "CompFreq": None,
                "ConvertedCompYearly": 1.0,
            },
            {
                "survey_year": 2024,
                "ResponseId": "high",
                "Country": "United States",
                "Currency": "USD\tUS dollar",
                "CompTotal": np.nan,
                "CompFreq": None,
                "ConvertedCompYearly": 999_000_000.0,
            },
            {
                "survey_year": 2024,
                "ResponseId": "unknown",
                "Country": "Faroe Islands",
                "Currency": "none\tFaroese krona",
                "CompTotal": 50000.0,
                "CompFreq": "Yearly",
                "ConvertedCompYearly": np.nan,
            },
        ]
    )
    ctx = PipelineContext(
        run_id="comp-test",
        frame=raw,
        country_indicators=pd.DataFrame(),
        currency_fx=fx_table,
    )
    SchemaUnifier().apply(ctx)
    CompensationNormalizer().apply(ctx)
    by_id = ctx.frame.set_index("response_id")

    assert math.isclose(by_id.loc["fx", "salary_usd_annual"], 60_000.0, rel_tol=1e-6)
    assert bool(by_id.loc["fx", "recovered_fx_salary"]) is True

    for rid, reason in [
        ("low", "salary_below_floor"),
        ("high", "salary_above_ceiling"),
        ("unknown", "unknown_currency"),
    ]:
        assert pd.isna(by_id.loc[rid, "salary_usd_annual"])
        assert bool(by_id.loc[rid, "review_flag"]) is True
        assert reason in str(by_id.loc[rid, "review_reason"])


def test_country_macro_joiner_enforces_many_to_one_and_lag_carry_forward() -> None:
    macro = pd.DataFrame(
        [
            {
                "country_iso": "DEU",
                "year": 2022,
                "country_name": "Germany",
                "ppp_factor": 0.72,
                "fx_rate": 0.90,
                "ppp_price_ratio": 0.80,
                "happiness_score": 6.8,
            }
        ]
    )
    rows = pd.DataFrame(
        [
            {"survey_year": 2022, "response_id": "a", "country_raw": "Germany", "salary_usd_annual": 80_000.0},
            {"survey_year": 2025, "response_id": "b", "country_raw": "Germany", "salary_usd_annual": 80_000.0},
            {"survey_year": 2026, "response_id": "c", "country_raw": "Germany", "salary_usd_annual": 80_000.0},
        ]
    )
    ctx = PipelineContext(
        run_id="macro-test",
        frame=rows,
        country_indicators=macro,
        currency_fx=pd.DataFrame(),
    )
    CountryMacroJoiner().apply(ctx)
    by_id = ctx.frame.set_index("response_id")

    assert math.isclose(by_id.loc["a", "salary_ppp_usd"], 100_000.0)
    assert math.isclose(by_id.loc["b", "salary_ppp_usd"], 100_000.0)
    assert int(by_id.loc["b", "ppp_source_year"]) == 2022
    assert pd.isna(by_id.loc["c", "salary_ppp_usd"])

    dup_macro = pd.concat([macro, macro], ignore_index=True)
    ctx_dup = PipelineContext(
        run_id="dup-macro",
        frame=rows.head(1).copy(),
        country_indicators=dup_macro,
        currency_fx=pd.DataFrame(),
    )
    with pytest.raises(PipelineIntegrityError):
        CountryMacroJoiner().apply(ctx_dup)


def test_stale_official_peg_is_replaced_without_distorting_ppp() -> None:
    def row(rid: str, currency: str, comp: float, usd: float, country: str) -> dict[str, object]:
        return {
            "survey_year": 2026,
            "response_id": rid,
            "country_raw": country,
            "currency_raw": currency,
            "comp_total_raw": comp,
            "comp_freq_raw": None,
            "converted_usd_raw": usd,
            "review_flag": False,
            "review_reason": pd.NA,
        }

    # Official MMK is 2,100 per USD, but the survey converted at 4,200 (a 2x stale peg).
    frame = pd.DataFrame([
        row("peg", "MMK", 42_000_000.0, 10_000.0, "Myanmar"),
        row("peg_recovered", "MMK", 84_000_000.0, np.nan, "Myanmar"),
        row("top_coded", "MMK", 9e12, 1_000_000.0, "Myanmar"),
        row("abroad", "MMK", 42_000_000.0, 10_000.0, "Germany"),
        # A survey rate stronger than the annual average is ordinary depreciation: keep official FX.
        row("depreciating", "ARS", 10_000_000.0, 20_000.0, "Argentina"),
        # Kuna pay after euro adoption: the official series is in EUR, so only the USD figure is corrected.
        row("legacy_kuna", "HRK", 400_000.0, 57_000.0, "Croatia"),
    ])
    frame["review_reason"] = frame["review_reason"].astype("string")
    context = PipelineContext(
        run_id="peg-test",
        frame=frame,
        country_indicators=pd.DataFrame([
            {"country_iso": "MMR", "year": 2026, "ppp_price_ratio": 0.25, "happiness_score": 4.0},
            {"country_iso": "DEU", "year": 2026, "ppp_price_ratio": 0.80, "happiness_score": 6.8},
            {"country_iso": "ARG", "year": 2026, "ppp_price_ratio": 0.50, "happiness_score": 6.2},
            {"country_iso": "HRV", "year": 2026, "ppp_price_ratio": 0.50, "happiness_score": 5.9},
        ]),
        currency_fx=pd.DataFrame([
            {"currency_code": "MMK", "year": 2026, "lcu_per_usd": 2_100.0},
            {"currency_code": "ARS", "year": 2026, "lcu_per_usd": 1_000.0},
            {"currency_code": "HRK", "year": 2026, "lcu_per_usd": 0.92},
        ]),
    )
    CompensationNormalizer().apply(context)
    CountryMacroJoiner().apply(context)
    by_id = context.frame.set_index("response_id")

    assert math.isclose(by_id.loc["peg", "salary_usd_annual"], 10_000.0)
    assert math.isclose(by_id.loc["peg_recovered", "salary_usd_annual"], 20_000.0)
    assert math.isclose(by_id.loc["depreciating", "salary_usd_annual"], 10_000.0)
    assert by_id.loc["depreciating", "fx_peg_adjustment"] == 1.0
    # PPP pay equals local pay / PPP factor (0.25 * 2,100), independent of the FX rate used for USD.
    assert math.isclose(by_id.loc["peg", "salary_ppp_usd"], 42_000_000.0 / (0.25 * 2_100.0))
    assert math.isclose(by_id.loc["abroad", "salary_ppp_usd"], 10_000.0 / 0.80)
    assert math.isclose(by_id.loc["legacy_kuna", "salary_ppp_usd"], 57_000.0 / 0.50)


def test_profile_normalizer_keeps_unspecified_degrees_missing() -> None:
    degrees = {
        "Bachelor’s degree (B.A., B.S., B.Eng., etc.)": "bachelors",
        "Professional degree (JD, MD, etc.)": "professional",
        "Professional degree (JD, MD, Ph.D, Ed.D, etc.)": "doctoral",
        "Some college/university study without earning a degree": "non_degree",
        "Something else": None,
        "Other (please specify):": None,
        "Other, please specify": None,
    }
    context = make_context(pd.DataFrame({"survey_year": 2024, "EdLevel": list(degrees)}))
    SchemaUnifier().apply(context)
    ProfileNormalizer().apply(context)

    actual = [None if pd.isna(value) else value for value in context.frame["ed_level"]]
    assert actual == list(degrees.values())


def test_ambiguous_pay_periods_are_flagged_instead_of_guessed() -> None:
    def rows(year: int, freq: str | None, amounts: list[float], prefix: str) -> list[dict[str, object]]:
        return [
            {
                "survey_year": year,
                "ResponseId": f"{prefix}{i}",
                "Country": "Germany",
                "Currency": "EUR\tEuropean Euro",
                "CompTotal": amount,
                "CompFreq": freq,
            }
            for i, amount in enumerate(amounts)
        ]

    raw = pd.DataFrame(
        rows(2021, "Yearly", [60_000.0] * 40, "typical")
        + rows(2021, "Monthly", [60_000.0, 5_000.0], "monthly")
        + rows(2021, "Yearly", [5_000.0, 400_000.0], "yearly")
        + rows(2024, None, [5_000.0, 25_000.0], "asked_yearly")
    )
    context = PipelineContext(
        run_id="period-test",
        frame=raw,
        country_indicators=pd.DataFrame(),
        currency_fx=pd.DataFrame(
            [{"currency_code": "EUR", "year": year, "lcu_per_usd": 1.0} for year in (2021, 2024)]
        ),
    )
    SchemaUnifier().apply(context)
    CompensationNormalizer().apply(context)
    frame = context.frame.set_index("response_id")

    flagged = frame.index[frame["review_reason"].fillna("") == "ambiguous_pay_period"].tolist()
    assert flagged == ["monthly0", "asked_yearly0"]
    assert frame.loc[flagged, "salary_usd_annual"].isna().all()
    # A real monthly salary, a low yearly one when the period was asked, and a real high earner all stay.
    kept = frame.loc[["monthly1", "yearly0", "yearly1", "asked_yearly1"], "salary_usd_annual"]
    assert kept.tolist() == [60_000.0, 5_000.0, 400_000.0, 25_000.0]


def test_experience_longer_than_age_allows_is_flagged() -> None:
    context = make_context(
        pd.DataFrame(
            {
                "survey_year": [2019, 2024, 2024, 2024, 2024],
                "YearsCodePro": ["23", "15", "5", "45", "20"],
                "Age": ["27.0", "Under 18 years old", "18-24 years old", "65 years or older", None],
            }
        )
    )
    SchemaUnifier().apply(context)
    ProfileNormalizer().apply(context)

    assert context.frame["years_pro"].isna().tolist() == [True, True, False, False, False]
    assert context.frame["review_reason"].iloc[0] == "experience_exceeds_age"


def test_rejected_ppp_ratio_does_not_inherit_an_older_year() -> None:
    macro = pd.DataFrame(
        {
            "country_iso": ["IRN"] * 2 + ["DEU"],
            "year": [2022, 2023, 2022],
            "ppp_factor": [71_000.0, 94_000.0, 0.72],
            "fx_rate": [42_000.0, 42_000.0, 0.90],
            "ppp_price_ratio": [1.70, np.nan, 0.80],
            "happiness_score": [4.9, 4.9, 6.8],
        }
    )
    frame = pd.DataFrame(
        {
            "survey_year": [2022, 2023, 2024, 2024],
            "response_id": ["valid", "rejected", "after_rejected", "unpublished"],
            "country_raw": ["Iran", "Iran", "Iran", "Germany"],
            "salary_usd_annual": 10_000.0,
        }
    )
    context = PipelineContext(
        run_id="reject-test", frame=frame, country_indicators=macro, currency_fx=pd.DataFrame()
    )
    CountryMacroJoiner().apply(context)
    by_id = context.frame.set_index("response_id")

    assert by_id.loc["valid", "ppp_price_ratio"] == 1.70
    assert by_id.loc[["rejected", "after_rejected"], ["ppp_price_ratio", "ppp_source_year"]].isna().all(axis=None)
    assert by_id.loc["unpublished", "ppp_source_year"] == 2022


def test_expired_exchange_rates_are_not_carried_forward(tmp_path) -> None:
    header = "Country Name,Country Code,Indicator Name,Indicator Code,1974,2022\n"
    body = "Cuba,CUB,x,x,0.82,\nGermany,DEU,x,x,,\nEuro area,EMU,x,x,,0.95\n"
    path = tmp_path / "fx.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("API_fx.csv", "Data Source\n\n\n\n" + header + body)
    table = build_currency_fx_table(path)

    assert table.loc[table["currency_code"] == "CUP", "year"].max() == 1977
    assert table.loc[table["currency_code"] == "EUR", "year"].tolist() == [2022, 2023, 2024, 2025]
