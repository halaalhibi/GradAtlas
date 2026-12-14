"""Integration and invariant tests for the polymorphic CleaningStep ETL pipeline."""

import pandas as pd
import pytest

from domain.contracts import PipelineContext
from domain.errors import PipelineIntegrityError
from pipeline.steps import IdentityValidator, ReplayDeduplicator, SchemaUnifier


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