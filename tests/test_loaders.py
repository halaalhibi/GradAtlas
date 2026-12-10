"""Unit tests for the Stack Overflow survey BoundaryLoader."""

from pathlib import Path

import pandas as pd
import pytest

from config import STACKOVERFLOW_ASSETS
from domain.errors import DatasetNotReadyError, PipelineIntegrityError
from pipeline.loaders import BoundaryLoader


def write_survey(raw_dir: Path, year: int, text: str, *, bom: bool = True) -> Path:
    """Write a fake survey CSV with the configured file name (optionally with a UTF-8 BOM)."""
    path = raw_dir / STACKOVERFLOW_ASSETS[year].filename
    path.write_bytes(("﻿" if bom else "").encode("utf-8") + text.encode("utf-8"))
    return path


def test_load_survey_year_handles_bom_string_ids_and_na_tokens(tmp_path: Path) -> None:
    write_survey(
        tmp_path,
        2024,
        "ResponseId,Country,ConvertedCompYearly\n"
        "007,Germany,65000\n"
        "8,N/A,NA\n"
        "9,None,\n",
    )
    frame = BoundaryLoader(tmp_path).load_survey_year(2024)

    assert list(frame.columns) == ["survey_year", "ResponseId", "Country", "ConvertedCompYearly"]
    assert frame["ResponseId"].tolist() == ["007", "8", "9"]  # leading zero kept, no BOM in name
    assert frame["survey_year"].unique().tolist() == [2024]
    assert frame["Country"].isna().tolist() == [False, True, True]
    assert frame["ConvertedCompYearly"].isna().tolist() == [False, True, True]
    assert frame.attrs["id_column"] == "ResponseId"


def test_old_editions_use_respondent_as_id(tmp_path: Path) -> None:
    write_survey(tmp_path, 2019, "Respondent,Country\n1,Turkey\n2,Egypt\n", bom=False)
    frame = BoundaryLoader(tmp_path).load_survey_year(2019)
    assert frame.attrs["id_column"] == "Respondent"
    assert frame["Respondent"].dtype == "string"


def test_values_are_not_modified(tmp_path: Path) -> None:
    write_survey(tmp_path, 2023, "ResponseId,Country\n1,  Nomadic  \n")
    frame = BoundaryLoader(tmp_path).load_survey_year(2023)
    assert frame.loc[0, "Country"] == "  Nomadic  "  # cleaning happens later, not in the loader


def test_missing_file_raises_dataset_not_ready(tmp_path: Path) -> None:
    with pytest.raises(DatasetNotReadyError):
        BoundaryLoader(tmp_path).load_survey_year(2022)


def test_duplicate_column_names_are_rejected(tmp_path: Path) -> None:
    write_survey(tmp_path, 2022, "ResponseId,Country,Country\n1,Turkey,Egypt\n")
    with pytest.raises(PipelineIntegrityError):
        BoundaryLoader(tmp_path).load_survey_year(2022)


def test_load_all_surveys_returns_frames_and_raw_counts(tmp_path: Path) -> None:
    write_survey(tmp_path, 2023, "ResponseId,Country\n1,Turkey\n2,Egypt\n")
    write_survey(tmp_path, 2024, "ResponseId,Country\n1,Jordan\n")
    frames, counts = BoundaryLoader(tmp_path).load_all_surveys((2024, 2023))
    assert counts == {2023: 2, 2024: 1}
    assert [f["survey_year"].iloc[0] for f in frames] == [2023, 2024]
    assert isinstance(frames[0], pd.DataFrame)


def test_load_all_surveys_lists_every_missing_year(tmp_path: Path) -> None:
    write_survey(tmp_path, 2023, "ResponseId,Country\n1,Turkey\n")
    with pytest.raises(DatasetNotReadyError, match=r"\[2024, 2025\]"):
        BoundaryLoader(tmp_path).load_all_surveys((2023, 2024, 2025))
