"""Central configuration, dataset manifests, and runtime thresholds for GradAtlas."""

import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Self

from domain.errors import ValidationError

PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
PROCESSED_DATA_DIR = DATA_DIR / "processed"

DUCKDB_PATH = PROCESSED_DATA_DIR / "gradatlas.duckdb"
PARQUET_RESPONSES_PATH = PROCESSED_DATA_DIR / "clean_responses.parquet"

SURVEY_YEARS: tuple[int, ...] = (2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026)

DEFAULT_MIN_SAMPLE_SIZE: int = 30
SALARY_FLOOR_USD: float = 1_000.0
SALARY_CEILING_USD: float = 1_000_000.0
MAX_MACRO_CARRY_FORWARD_YEARS: int = 3
STALE_PEG_DIVERGENCE_RATIO: float = 1.5

# Pay-period plausibility, measured against the respondent's country median (Yearly answers rarely exceed 5x).
FIRST_YEAR_WITHOUT_PAY_FREQUENCY: int = 2023
PAY_PERIOD_MIN_COUNTRY_SAMPLE: int = 30
PAY_PERIOD_HIGH_RATIO: float = 5.0
PAY_PERIOD_YEARLY_FIT: tuple[float, float] = (0.4, 2.5)
PAY_PERIOD_MONTHLY_FIT: tuple[float, float] = (0.5, 1.5)

MIN_PLAUSIBLE_CAREER_START_AGE: int = 10

RAW_NA_TOKENS: tuple[str, ...] = (
    "",
    "NA",
    "N/A",
    "n/a",
    "NaN",
    "nan",
    "<NA>",
    "null",
    "NULL",
    "None",
    "—",
    "–",
    "#N/A",
)


def validate_port(port: int) -> int:
    """Return `port` unchanged when it is a usable TCP port, otherwise raise ValidationError."""
    if not 1 <= port <= 65535:
        raise ValidationError(f"Port must be between 1 and 65535 (received {port}).")
    return port


@dataclass(frozen=True, slots=True)
class RemoteAsset:
    """Immutable descriptor for an upstream public dataset file."""

    key: str
    filename: str
    url: str
    description: str


@dataclass(frozen=True, slots=True)
class AppConfig:
    """Runtime filesystem and server settings supporting environment and test-directory injection."""

    raw_data_dir: Path = RAW_DATA_DIR
    processed_data_dir: Path = PROCESSED_DATA_DIR
    duckdb_path: Path = DUCKDB_PATH
    parquet_responses_path: Path = PARQUET_RESPONSES_PATH
    host: str = "127.0.0.1"
    port: int = 8000

    @classmethod
    def from_env(cls) -> Self:
        """Construct runtime configuration from GRADATLAS_* environment variables with safe defaults."""
        data_dir = os.environ.get("GRADATLAS_DATA_DIR")
        if data_dir:
            config = cls.for_data_dir(Path(data_dir))
        else:
            config = cls()
        host = os.environ.get("GRADATLAS_HOST") or config.host
        raw_port = os.environ.get("GRADATLAS_PORT", "").strip()
        if raw_port:
            try:
                port = validate_port(int(raw_port))
            except ValueError as exc:
                raise ValidationError(
                    f"Invalid GRADATLAS_PORT={raw_port!r}; expected an integer between 1 and 65535."
                ) from exc
        else:
            port = config.port
        return replace(config, host=host, port=port)

    @classmethod
    def for_data_dir(cls, base_dir: Path) -> Self:
        """Construct configuration rooted under a custom data directory (e.g., isolated test workspaces)."""
        base_dir = Path(base_dir)
        processed = base_dir / "processed"
        return cls(
            raw_data_dir=base_dir / "raw",
            processed_data_dir=processed,
            duckdb_path=processed / "gradatlas.duckdb",
            parquet_responses_path=processed / "clean_responses.parquet",
        )


STACKOVERFLOW_ASSETS: dict[int, RemoteAsset] = {
    2019: RemoteAsset(
        key="so_2019",
        filename="so_survey_2019.csv",
        url="https://github.com/StackExchange/Survey/raw/refs/heads/main/packages/archive/2019/results.csv",
        description="Stack Overflow Annual Developer Survey 2019",
    ),
    2020: RemoteAsset(
        key="so_2020",
        filename="so_survey_2020.csv",
        url="https://github.com/StackExchange/Survey/raw/refs/heads/main/packages/archive/2020/results.csv",
        description="Stack Overflow Annual Developer Survey 2020",
    ),
    2021: RemoteAsset(
        key="so_2021",
        filename="so_survey_2021.csv",
        url="https://github.com/StackExchange/Survey/raw/refs/heads/main/packages/archive/2021/results.csv",
        description="Stack Overflow Annual Developer Survey 2021",
    ),
    2022: RemoteAsset(
        key="so_2022",
        filename="so_survey_2022.csv",
        url="https://github.com/StackExchange/Survey/raw/refs/heads/main/packages/archive/2022/results.csv",
        description="Stack Overflow Annual Developer Survey 2022",
    ),
    2023: RemoteAsset(
        key="so_2023",
        filename="so_survey_2023.csv",
        url="https://github.com/StackExchange/Survey/raw/refs/heads/main/packages/archive/2023/results.csv",
        description="Stack Overflow Annual Developer Survey 2023",
    ),
    2024: RemoteAsset(
        key="so_2024",
        filename="so_survey_2024.csv",
        url="https://github.com/StackExchange/Survey/raw/refs/heads/main/packages/archive/2024/results.csv",
        description="Stack Overflow Annual Developer Survey 2024",
    ),
    2025: RemoteAsset(
        key="so_2025",
        filename="so_survey_2025.csv",
        url="https://github.com/StackExchange/Survey/raw/refs/heads/main/packages/archive/2025/results.csv",
        description="Stack Overflow Annual Developer Survey 2025",
    ),
    2026: RemoteAsset(
        key="so_2026",
        filename="so_survey_2026.csv",
        url="https://github.com/StackExchange/Survey/raw/refs/heads/main/packages/archive/2026/survey_results_public.csv",
        description="Stack Overflow Annual Developer Survey 2026",
    ),
}

MACRO_ASSETS: dict[str, RemoteAsset] = {
    "wb_ppp": RemoteAsset(
        key="wb_ppp",
        filename="wb_pa_nus_ppp.zip",
        url="https://api.worldbank.org/v2/en/indicator/PA.NUS.PPP?downloadformat=csv",
        description="World Bank WDI PPP conversion factor, GDP (LCU per international $)",
    ),
    "wb_fx": RemoteAsset(
        key="wb_fx",
        filename="wb_pa_nus_fcrf.zip",
        url="https://api.worldbank.org/v2/en/indicator/PA.NUS.FCRF?downloadformat=csv",
        description="World Bank WDI Official exchange rate (LCU per US$, period average)",
    ),
    "whr": RemoteAsset(
        key="whr",
        filename="whr_2026_figure_2_1.xlsx",
        url="https://files.worldhappiness.report/WHR26_Data_Figure_2.1.xlsx",
        description="World Happiness Report 2026 Historical Life Evaluations (2011-2025)",
    ),
}
