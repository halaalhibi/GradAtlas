"""Reference dataset builders for World Bank PPP, official FX rates, World Happiness, and ISO-3 country aliases."""

from pathlib import Path
import pandas as pd

NON_GEOGRAPHIC_COUNTRIES: frozenset[str] = frozenset(
    {
        "nomadic",
        "other country (not listed above)",
    }
)

COUNTRY_ALIAS_TO_ISO3: dict[str, str] = {}


def resolve_country_iso(raw_name: str | None) -> tuple[str | None, str | None]:
    """Resolve a raw country string to its canonical `(country_iso, country_name)` pair."""
    pass


def load_world_bank_indicator_zip(zip_path: Path, value_name: str) -> pd.DataFrame:
    """Parse a World Bank WDI zip archive, skipping metadata header rows and melting year columns."""
    pass


def build_currency_fx_table(wb_fx_zip_path: Path) -> pd.DataFrame:
    """Construct `(currency_code, year, lcu_per_usd)` annual FX conversion table from World Bank FCRF."""
    pass


def load_world_happiness_panel(xlsx_path: Path) -> pd.DataFrame:
    """Load and normalize the historical World Happiness Report panel keyed by `(country_iso, year)`."""
    pass


def build_country_indicators_panel(
    wb_ppp_zip_path: Path,
    wb_fx_zip_path: Path,
    whr_xlsx_path: Path,
) -> pd.DataFrame:
    """Build canonical `(country_iso, year, country_name, ppp_price_ratio, happiness_score)` panel."""
    pass
