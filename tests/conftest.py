"""Pytest shared fixtures for isolated temporary datasets, DuckDB/Parquet stores, and FastAPI TestClient."""

import csv
import io
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from config import AppConfig, MACRO_ASSETS, STACKOVERFLOW_ASSETS, SURVEY_YEARS
from pipeline.runner import PipelineRunner
from web.app import create_app
from fastapi.testclient import TestClient


def _write_world_bank_zip(
    path: Path,
    indicator: str,
    values: dict[str, tuple[str, float]],
) -> None:
    """Write the small World Bank CSV archive format expected by the reference loader."""
    years = [str(year) for year in range(2011, 2027)]
    header = ["Country Name", "Country Code", "Indicator Name", "Indicator Code", *years]

    rows = []
    for code, (name, value) in values.items():
        rows.append([name, code, indicator, indicator, *[value] * len(years)])

    text = io.StringIO()
    writer = csv.writer(text)
    writer.writerow(["Data Source"])
    writer.writerow([""])
    writer.writerow([""])
    writer.writerow([""])
    writer.writerow(header)
    writer.writerows(rows)

    metadata = io.StringIO()
    metadata_writer = csv.writer(metadata)
    metadata_writer.writerow(["Country Code", "Region"])
    for code in values:
        metadata_writer.writerow([code, "Europe & Central Asia"])

    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("API_fixture.csv", text.getvalue())
        archive.writestr("Metadata_Country_fixture.csv", metadata.getvalue())


@pytest.fixture
def sample_raw_workspace(tmp_path: Path) -> Path:
    """Create deterministic survey and macro fixtures under a temporary data directory."""
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir(parents=True)

    survey_rows = [
        {
            "ResponseId": "1",
            "Country": "United States",
            "Education": "Bachelor’s degree",
            "Role": "Developer, back-end",
            "WorkExp": "1",
            "WorkSetting": "Remote",
            "Currency": "USD",
            "Compensation": "80000",
            "CompFreq": "Yearly",
            "ConvertedCompYearly": "80000",
            "LanguagesHaveWorkedWith": "Python;SQL",
        },
        {
            "ResponseId": "2",
            "Country": "United States",
            "Education": "Master’s degree",
            "Role": "Developer, full-stack",
            "WorkExp": "4",
            "WorkSetting": "Hybrid",
            "Currency": "USD",
            "Compensation": "100000",
            "CompFreq": "Yearly",
            "ConvertedCompYearly": "100000",
            "LanguagesHaveWorkedWith": "Python;JavaScript",
        },
        {
            "ResponseId": "3",
            "Country": "United Kingdom",
            "Education": "Bachelor’s degree",
            "Role": "Developer, front-end",
            "WorkExp": "2",
            "WorkSetting": "In-person",
            "Currency": "USD",
            "Compensation": "70000",
            "CompFreq": "Yearly",
            "ConvertedCompYearly": "70000",
            "LanguagesHaveWorkedWith": "JavaScript;HTML/CSS",
        },
        {
            "ResponseId": "4",
            "Country": "Türkiye",
            "Education": "Bachelor’s degree",
            "Role": "Data scientist",
            "WorkExp": "3",
            "WorkSetting": "Remote",
            "Currency": "USD",
            "Compensation": "60000",
            "CompFreq": "Yearly",
            "ConvertedCompYearly": "60000",
            "LanguagesHaveWorkedWith": "Python;R",
        },
    ]

    for year in SURVEY_YEARS:
        filename = STACKOVERFLOW_ASSETS[year].filename
        frame = pd.DataFrame(survey_rows)

        # Early editions use Respondent; 2019 and 2020 use the historical field names.
        if year in (2019, 2020):
            frame = frame.rename(
                columns={
                    "ResponseId": "Respondent",
                    "Education": "EdLevel",
                    "Role": "DevType",
                    "WorkExp": "YearsCodePro",
                    "WorkSetting": "WorkRemote",
                    "Currency": "CurrencySymbol",
                    "Compensation": "CompTotal",
                    "ConvertedCompYearly": "ConvertedComp",
                    "LanguagesHaveWorkedWith": "LanguageWorkedWith",
                }
            )
        elif year == 2026:
            # The latest survey uses this schema.
            pass
        else:
            frame = frame.rename(
                columns={
                    "Education": "EdLevel",
                    "Role": "DevType",
                    "WorkExp": "YearsCodePro",
                    "WorkSetting": "RemoteWork",
                    "LanguagesHaveWorkedWith": "LanguageHaveWorkedWith",
                }
            )

        # The real 2020 and 2021 surveys did not ask about remote work.
        if year in (2020, 2021):
            frame = frame.drop(columns=["WorkRemote", "RemoteWork"], errors="ignore")

        frame.to_csv(raw_dir / filename, index=False, encoding="utf-8-sig")

    _write_world_bank_zip(
        raw_dir / MACRO_ASSETS["wb_ppp"].filename,
        "PA.NUS.PPP",
        {
            "USA": ("United States", 1.0),
            "GBR": ("United Kingdom", 0.8),
            "TUR": ("Türkiye", 15.0),
        },
    )
    _write_world_bank_zip(
        raw_dir / MACRO_ASSETS["wb_fx"].filename,
        "PA.NUS.FCRF",
        {
            "USA": ("United States", 1.0),
            "GBR": ("United Kingdom", 0.8),
            "TUR": ("Türkiye", 30.0),
        },
    )

    pd.DataFrame(
        [
            {"Country name": "United States", "year": year, "Life Ladder": 7.0}
            for year in range(2019, 2027)
        ]
        + [
            {"Country name": "United Kingdom", "year": year, "Life Ladder": 6.8}
            for year in range(2019, 2027)
        ]
        + [
            {"Country name": "Türkiye", "year": year, "Life Ladder": 5.5}
            for year in range(2019, 2027)
        ]
    ).to_excel(raw_dir / MACRO_ASSETS["whr"].filename, index=False)

    return tmp_path


@pytest.fixture
def ingested_container(sample_raw_workspace: Path):
    """Ingest the fixture datasets and return a container wired to their storage."""
    config = AppConfig.for_data_dir(sample_raw_workspace)
    result = PipelineRunner(config).run(years=SURVEY_YEARS)

    config.processed_data_dir.mkdir(parents=True, exist_ok=True)
    from web.dependencies import build_container

    container = build_container(config)
    container.store.write_clean_responses(result.clean_frame)
    container.repo.save_ingestion_run(
        result.audit_summary,
        result.quarantine_records,
        result.country_indicators,
    )
    return container


@pytest.fixture
def api_client(ingested_container):
    """Return a FastAPI test client wired to the isolated fixture container."""
    app = create_app(ingested_container.config)
    app.state.container = ingested_container
    return TestClient(app)