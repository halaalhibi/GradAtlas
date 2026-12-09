"""Boundary CSV loaders preserving raw string identifiers, UTF-8 BOM handling, and source columns."""

from pathlib import Path
import pandas as pd

from config import SURVEY_YEARS


class BoundaryLoader:
    """Reads raw Stack Overflow survey CSV exports at the file boundary without mutating values."""

    def __init__(self, raw_dir: Path) -> None:
        """Bind boundary loader to the directory containing downloaded raw survey CSVs."""
        pass

    def load_survey_year(self, survey_year: int) -> pd.DataFrame:
        """Load one survey edition using `utf-8-sig`, string ID dtype, and explicit NA tokens."""
        pass

    def load_all_surveys(
        self,
        years: tuple[int, ...] = SURVEY_YEARS,
    ) -> tuple[list[pd.DataFrame], dict[int, int]]:
        """Load multiple survey editions and return `(frames, raw_row_counts_by_year)`."""
        pass
