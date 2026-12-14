"""Boundary CSV loaders preserving raw string identifiers, UTF-8 BOM handling, and source columns."""

import csv
from pathlib import Path

import pandas as pd

from config import RAW_NA_TOKENS, STACKOVERFLOW_ASSETS, SURVEY_YEARS
from domain.errors import DatasetNotReadyError, PipelineIntegrityError

# Respondent ID column names used by the different survey editions (2019–2020: "Respondent", later: "ResponseId").
ID_COLUMN_CANDIDATES: tuple[str, ...] = ("ResponseId", "Respondent", "ResponseID", "response_id")
SURVEY_YEAR_COLUMN = "survey_year"


class BoundaryLoader:
    """Reads raw Stack Overflow survey CSV exports at the file boundary without mutating values."""

    def __init__(self, raw_dir: Path) -> None:
        """Bind boundary loader to the directory containing downloaded raw survey CSVs."""
        self.raw_dir = Path(raw_dir)

    def survey_path(self, survey_year: int) -> Path:
        """Return the expected on-disk path of one survey edition."""
        asset = STACKOVERFLOW_ASSETS.get(survey_year)
        if asset is None:
            raise DatasetNotReadyError(f"No Stack Overflow survey configured for year {survey_year}")
        return self.raw_dir / asset.filename

    @staticmethod
    def _corrupt_survey_error(survey_year: int, path: Path, reason: object) -> PipelineIntegrityError:
        """Build the error for a survey file that exists but cannot be parsed."""
        return PipelineIntegrityError(
            f"Survey file for {survey_year} is corrupt ({reason}): {path}. Run `fetch --force` to replace it."
        )

    def load_survey_year(self, survey_year: int) -> pd.DataFrame:
        """Load one survey edition using `utf-8-sig`, string ID dtype, and explicit NA tokens."""
        path = self.survey_path(survey_year)
        if not path.exists() or path.stat().st_size == 0:
            raise DatasetNotReadyError(
                f"Survey file for {survey_year} is missing or empty: {path}. Run `fetch` first."
            )

        # Read the header first, so the ID column can be forced to string (keeps leading zeros, no "1.0").
        # (csv module, because pandas silently renames duplicate headers to "Name.1").
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                raw_header = next(csv.reader(handle), [])
        except (csv.Error, UnicodeDecodeError) as exc:
            raise self._corrupt_survey_error(survey_year, path, exc) from exc
        columns = [name.strip() for name in raw_header]
        duplicated = sorted({c for c in columns if columns.count(c) > 1})
        if duplicated:
            raise PipelineIntegrityError(f"Survey {survey_year} has duplicate column names: {duplicated}")

        id_column = next((c for c in ID_COLUMN_CANDIDATES if c in columns), None)
        dtypes = {name: "string" for name in raw_header if name.strip() == id_column}

        try:
            frame = pd.read_csv(
                path,
                encoding="utf-8-sig",   # removes the invisible BOM at the start of the file
                dtype=dtypes,
                na_values=[*RAW_NA_TOKENS, "NaN", "nan", "<NA>"],
                keep_default_na=False,   # only our explicit tokens count as missing
                low_memory=False,
            )
        except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as exc:
            raise self._corrupt_survey_error(survey_year, path, exc) from exc
        if frame.empty:
            raise self._corrupt_survey_error(survey_year, path, "no data rows")
        frame.columns = columns
        if id_column is None:
            # Not an error here: IdentityValidator quarantines rows without an ID later.
            frame.attrs["missing_id_column"] = True

        if SURVEY_YEAR_COLUMN in frame.columns:
            raise PipelineIntegrityError(f"Survey {survey_year} already has a '{SURVEY_YEAR_COLUMN}' column")
        frame.insert(0, SURVEY_YEAR_COLUMN, survey_year)
        frame.attrs["source_file"] = path.name
        frame.attrs["id_column"] = id_column
        return frame

    def load_all_surveys(
        self,
        years: tuple[int, ...] = SURVEY_YEARS,
    ) -> tuple[list[pd.DataFrame], dict[int, int]]:
        """Load multiple survey editions and return `(frames, raw_row_counts_by_year)`."""
        frames: list[pd.DataFrame] = []
        raw_counts: dict[int, int] = {}
        missing: list[int] = []
        for year in sorted(set(years)):
            try:
                frame = self.load_survey_year(year)
            except DatasetNotReadyError:
                missing.append(year)
                continue
            frames.append(frame)
            raw_counts[year] = len(frame)

        if missing:
            raise DatasetNotReadyError(f"Missing survey files for years: {missing}. Run `fetch` first.")
        return frames, raw_counts
