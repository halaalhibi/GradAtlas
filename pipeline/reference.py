"""Reference dataset builders for World Bank PPP, official FX rates, World Happiness, and ISO-3 country aliases."""

import io
from pathlib import Path
import zipfile

import numpy as np
import pandas as pd

from config import SURVEY_YEARS
from domain.errors import DatasetNotReadyError, PipelineIntegrityError

NON_GEOGRAPHIC_COUNTRIES: frozenset[str] = frozenset(
    {
        "nomadic",
        "other country (not listed above)",
    }
)

WB_REGIONAL_AGGREGATE_CODES: frozenset[str] = frozenset(
    {
        "AFE", "AFW", "ARB", "CEB", "CSS", "EAP", "EAR", "EAS", "ECA", "ECS",
        "EMU", "EUU", "FCV", "HIC", "HPC", "IBD", "IBT", "IDA", "IDB", "IDX",
        "INX", "LAC", "LCN", "LDC", "LIC", "LMC", "LMY", "LTE", "MEA", "MIC",
        "MNA", "NAC", "OED", "OSS", "PRE", "PSS", "PST", "SAS", "SSA", "SSF",
        "SST", "TEA", "TEC", "TLA", "TMN", "TSA", "TSS", "UMC", "WLD",
    }
)

ISO3_TO_CANONICAL_NAME: dict[str, str] = {
    "ABW": "Aruba",
    "AFG": "Afghanistan",
    "AGO": "Angola",
    "ALB": "Albania",
    "AND": "Andorra",
    "ARE": "United Arab Emirates",
    "ARG": "Argentina",
    "ARM": "Armenia",
    "ASM": "American Samoa",
    "ATG": "Antigua and Barbuda",
    "AUS": "Australia",
    "AUT": "Austria",
    "AZE": "Azerbaijan",
    "BDI": "Burundi",
    "BEL": "Belgium",
    "BEN": "Benin",
    "BFA": "Burkina Faso",
    "BGD": "Bangladesh",
    "BGR": "Bulgaria",
    "BHR": "Bahrain",
    "BHS": "Bahamas",
    "BIH": "Bosnia and Herzegovina",
    "BLR": "Belarus",
    "BLZ": "Belize",
    "BMU": "Bermuda",
    "BOL": "Bolivia",
    "BRA": "Brazil",
    "BRB": "Barbados",
    "BRN": "Brunei Darussalam",
    "BTN": "Bhutan",
    "BWA": "Botswana",
    "CAF": "Central African Republic",
    "CAN": "Canada",
    "CHE": "Switzerland",
    "CHI": "Channel Islands",
    "CHL": "Chile",
    "CHN": "China",
    "CIV": "Cote d'Ivoire",
    "CMR": "Cameroon",
    "COD": "Democratic Republic of the Congo",
    "COG": "Republic of the Congo",
    "COL": "Colombia",
    "COM": "Comoros",
    "CPV": "Cabo Verde",
    "CRI": "Costa Rica",
    "CUB": "Cuba",
    "CUW": "Curacao",
    "CYM": "Cayman Islands",
    "CYP": "Cyprus",
    "CZE": "Czechia",
    "DEU": "Germany",
    "DJI": "Djibouti",
    "DMA": "Dominica",
    "DNK": "Denmark",
    "DOM": "Dominican Republic",
    "DZA": "Algeria",
    "ECU": "Ecuador",
    "EGY": "Egypt",
    "ERI": "Eritrea",
    "ESP": "Spain",
    "EST": "Estonia",
    "ETH": "Ethiopia",
    "FIN": "Finland",
    "FJI": "Fiji",
    "FRA": "France",
    "FRO": "Faroe Islands",
    "FSM": "Micronesia",
    "GAB": "Gabon",
    "GBR": "United Kingdom",
    "GEO": "Georgia",
    "GHA": "Ghana",
    "GIB": "Gibraltar",
    "GIN": "Guinea",
    "GMB": "Gambia",
    "GNB": "Guinea-Bissau",
    "GNQ": "Equatorial Guinea",
    "GRC": "Greece",
    "GRD": "Grenada",
    "GRL": "Greenland",
    "GTM": "Guatemala",
    "GUM": "Guam",
    "GUY": "Guyana",
    "HKG": "Hong Kong SAR, China",
    "HND": "Honduras",
    "HRV": "Croatia",
    "HTI": "Haiti",
    "HUN": "Hungary",
    "IDN": "Indonesia",
    "IMN": "Isle of Man",
    "IND": "India",
    "IRL": "Ireland",
    "IRN": "Iran",
    "IRQ": "Iraq",
    "ISL": "Iceland",
    "ISR": "Israeli Occupation",
    "ITA": "Italy",
    "JAM": "Jamaica",
    "JOR": "Jordan",
    "JPN": "Japan",
    "KAZ": "Kazakhstan",
    "KEN": "Kenya",
    "KGZ": "Kyrgyzstan",
    "KHM": "Cambodia",
    "KIR": "Kiribati",
    "KNA": "Saint Kitts and Nevis",
    "KOR": "South Korea",
    "KWT": "Kuwait",
    "LAO": "Lao PDR",
    "LBN": "Lebanon",
    "LBR": "Liberia",
    "LBY": "Libya",
    "LCA": "Saint Lucia",
    "LIE": "Liechtenstein",
    "LKA": "Sri Lanka",
    "LSO": "Lesotho",
    "LTU": "Lithuania",
    "LUX": "Luxembourg",
    "LVA": "Latvia",
    "MAC": "Macao SAR, China",
    "MAF": "St. Martin (French part)",
    "MAR": "Morocco",
    "MCO": "Monaco",
    "MDA": "Moldova",
    "MDG": "Madagascar",
    "MDV": "Maldives",
    "MEX": "Mexico",
    "MHL": "Marshall Islands",
    "MKD": "North Macedonia",
    "MLI": "Mali",
    "MLT": "Malta",
    "MMR": "Myanmar",
    "MNE": "Montenegro",
    "MNG": "Mongolia",
    "MNP": "Northern Mariana Islands",
    "MOZ": "Mozambique",
    "MRT": "Mauritania",
    "MUS": "Mauritius",
    "MWI": "Malawi",
    "MYS": "Malaysia",
    "NAM": "Namibia",
    "NCL": "New Caledonia",
    "NER": "Niger",
    "NGA": "Nigeria",
    "NIC": "Nicaragua",
    "NLD": "Netherlands",
    "NOR": "Norway",
    "NPL": "Nepal",
    "NRU": "Nauru",
    "NZL": "New Zealand",
    "OMN": "Oman",
    "PAK": "Pakistan",
    "PAN": "Panama",
    "PER": "Peru",
    "PHL": "Philippines",
    "PLW": "Palau",
    "PNG": "Papua New Guinea",
    "POL": "Poland",
    "PRI": "Puerto Rico",
    "PRK": "North Korea",
    "PRT": "Portugal",
    "PRY": "Paraguay",
    "PSE": "Palestine",
    "PYF": "French Polynesia",
    "QAT": "Qatar",
    "ROU": "Romania",
    "RUS": "Russian Federation",
    "RWA": "Rwanda",
    "SAU": "Saudi Arabia",
    "SDN": "Sudan",
    "SEN": "Senegal",
    "SGP": "Singapore",
    "SLB": "Solomon Islands",
    "SLE": "Sierra Leone",
    "SLV": "El Salvador",
    "SMR": "San Marino",
    "SOM": "Somalia",
    "SRB": "Serbia",
    "SSD": "South Sudan",
    "STP": "Sao Tome and Principe",
    "SUR": "Suriname",
    "SVK": "Slovakia",
    "SVN": "Slovenia",
    "SWE": "Sweden",
    "SWZ": "Eswatini",
    "SXM": "Sint Maarten (Dutch part)",
    "SYC": "Seychelles",
    "SYR": "Syria",
    "TCA": "Turks and Caicos Islands",
    "TCD": "Chad",
    "TGO": "Togo",
    "THA": "Thailand",
    "TJK": "Tajikistan",
    "TKM": "Turkmenistan",
    "TLS": "Timor-Leste",
    "TON": "Tonga",
    "TTO": "Trinidad and Tobago",
    "TUN": "Tunisia",
    "TUR": "Türkiye",
    "TUV": "Tuvalu",
    "TWN": "Taiwan",
    "TZA": "Tanzania",
    "UGA": "Uganda",
    "UKR": "Ukraine",
    "URY": "Uruguay",
    "USA": "United States",
    "UZB": "Uzbekistan",
    "VCT": "Saint Vincent and the Grenadines",
    "VEN": "Venezuela",
    "VGB": "British Virgin Islands",
    "VIR": "Virgin Islands (U.S.)",
    "VNM": "Vietnam",
    "VUT": "Vanuatu",
    "WSM": "Samoa",
    "XKX": "Kosovo",
    "YEM": "Yemen",
    "ZAF": "South Africa",
    "ZMB": "Zambia",
    "ZWE": "Zimbabwe",
}

_EXTRA_COUNTRY_ALIASES: dict[str, str] = {
    "bahamas, the": "BHS",
    "bolivia (plurinational state of)": "BOL",
    "cape verde": "CPV",
    "congo": "COG",
    "congo, dem. rep.": "COD",
    "congo, rep.": "COG",
    "congo, republic of the...": "COG",
    "côte d'ivoire": "CIV",
    "côte d’ivoire": "CIV",
    "cote d’ivoire": "CIV",
    "czech republic": "CZE",
    "democratic people's republic of korea": "PRK",
    "dr congo": "COD",
    "egypt, arab rep.": "EGY",
    "gambia, the": "GMB",
    "hong kong": "HKG",
    "hong kong (s.a.r.)": "HKG",
    "hong kong sar of china": "HKG",
    "iran, islamic rep.": "IRN",
    "israel": "ISR",
    "iran, islamic republic of...": "IRN",
    "korea, dem. people's rep.": "PRK",
    "korea, rep.": "KOR",
    "kyrgyz republic": "KGZ",
    "lao people's democratic republic": "LAO",
    "laos": "LAO",
    "libyan arab jamahiriya": "LBY",
    "macao": "MAC",
    "micronesia, fed. sts.": "FSM",
    "micronesia, federated states of...": "FSM",
    "moldova, republic of": "MDA",
    "naoero": "NRU",
    "palestine, state of": "PSE",
    "puerto rico (us)": "PRI",
    "republic of korea": "KOR",
    "republic of moldova": "MDA",
    "republic of north macedonia": "MKD",
    "russia": "RUS",
    "slovak republic": "SVK",
    "somalia, fed. rep.": "SOM",
    "st. kitts and nevis": "KNA",
    "st. lucia": "LCA",
    "st. vincent and the grenadines": "VCT",
    "state of palestine": "PSE",
    "swaziland": "SWZ",
    "syrian arab republic": "SYR",
    "taiwan province of china": "TWN",
    "the former yugoslav republic of macedonia": "MKD",
    "turkey": "TUR",
    "turkiye": "TUR",
    "türkiye": "TUR",
    "uk": "GBR",
    "united kingdom of great britain and northern ireland": "GBR",
    "united republic of tanzania": "TZA",
    "united states of america": "USA",
    "us": "USA",
    "usa": "USA",
    "venezuela, bolivarian republic of...": "VEN",
    "venezuela, rb": "VEN",
    "viet nam": "VNM",
    "west bank and gaza": "PSE",
    "yemen, rep.": "YEM",
}

COUNTRY_ALIAS_TO_ISO3: dict[str, str] = {
    **{name.casefold(): iso for iso, name in ISO3_TO_CANONICAL_NAME.items()},
    **{iso.casefold(): iso for iso in ISO3_TO_CANONICAL_NAME},
    **_EXTRA_COUNTRY_ALIASES,
}

# ISO-4217 currency code -> World Bank PA.NUS.FCRF entity code (including EMU for EUR).
CURRENCY_TO_WB_CODE: dict[str, str] = {
    "AED": "ARE", "AFN": "AFG", "ALL": "ALB", "AMD": "ARM", "ANG": "CUW",
    "AOA": "AGO", "ARS": "ARG", "AUD": "AUS", "AWG": "ABW", "AZN": "AZE",
    "BAM": "BIH", "BBD": "BRB", "BDT": "BGD", "BGN": "BGR", "BHD": "BHR",
    "BIF": "BDI", "BMD": "BMU", "BND": "BRN", "BOB": "BOL", "BRL": "BRA",
    "BSD": "BHS", "BTN": "BTN", "BWP": "BWA", "BYN": "BLR", "BZD": "BLZ",
    "CAD": "CAN", "CDF": "COD", "CHF": "CHE", "CLP": "CHL", "CNY": "CHN",
    "COP": "COL", "CRC": "CRI", "CUP": "CUB", "CVE": "CPV", "CZK": "CZE",
    "DJF": "DJI", "DKK": "DNK", "DOP": "DOM", "DZD": "DZA",
    "EGP": "EGY", "ERN": "ERI", "ETB": "ETH", "EUR": "EMU", "FJD": "FJI",
    "FKP": "GBR", "GBP": "GBR", "GEL": "GEO", "GGP": "GBR", "GHS": "GHA",
    "GIP": "GBR", "GMD": "GMB", "GNF": "GIN", "GTQ": "GTM", "GYD": "GUY",
    "HKD": "HKG", "HNL": "HND", "HRK": "HRV", "HTG": "HTI", "HUF": "HUN",
    "IDR": "IDN", "ILS": "ISR", "IMP": "GBR", "INR": "IND", "IQD": "IRQ",
    "IRR": "IRN", "ISK": "ISL", "JEP": "GBR", "JMD": "JAM", "JOD": "JOR",
    "JPY": "JPN", "KES": "KEN", "KGS": "KGZ", "KHR": "KHM", "KMF": "COM",
    "KRW": "KOR", "KWD": "KWT", "KYD": "CYM", "KZT": "KAZ", "LAK": "LAO",
    "LBP": "LBN", "LKR": "LKA", "LRD": "LBR", "LSL": "LSO", "LYD": "LBY",
    "MAD": "MAR", "MDL": "MDA", "MGA": "MDG", "MKD": "MKD", "MMK": "MMR",
    "MNT": "MNG", "MOP": "MAC", "MRU": "MRT", "MUR": "MUS", "MVR": "MDV",
    "MWK": "MWI", "MXN": "MEX", "MYR": "MYS", "MZN": "MOZ", "NAD": "NAM",
    "NGN": "NGA", "NIO": "NIC", "NOK": "NOR", "NPR": "NPL", "NZD": "NZL",
    "OMR": "OMN", "PAB": "PAN", "PEN": "PER", "PGK": "PNG", "PHP": "PHL",
    "PKR": "PAK", "PLN": "POL", "PYG": "PRY", "QAR": "QAT", "RON": "ROU",
    "RSD": "SRB", "RUB": "RUS", "RWF": "RWA", "SAR": "SAU", "SBD": "SLB",
    "SCR": "SYC", "SDG": "SDN", "SEK": "SWE", "SGD": "SGP", "SHP": "GBR",
    "SLL": "SLE", "SOS": "SOM", "SRD": "SUR", "SSP": "SSD", "SYP": "SYR",
    "SZL": "SWZ", "THB": "THA", "TJS": "TJK", "TMT": "TKM", "TND": "TUN",
    "TOP": "TON", "TRY": "TUR", "TTD": "TTO", "TZS": "TZA", "UAH": "UKR",
    "UGX": "UGA", "USD": "USA", "UYU": "URY", "UZS": "UZB", "VND": "VNM",
    "VUV": "VUT", "WST": "WSM", "XAF": "CMR", "XCD": "ATG", "XOF": "SEN",
    "XPF": "PYF", "YER": "YEM", "ZAR": "ZAF", "ZMW": "ZMB",
}

# Fixed historical fallback FX rates (LCU per USD) for economies omitted from World Bank WDI.
STATIC_FX_FALLBACKS: dict[str, dict[int, float]] = {
    "USD": {yr: 1.0 for yr in range(2011, max(SURVEY_YEARS) + 1)},
    "TWD": {
        2019: 30.91, 2020: 29.58, 2021: 28.01, 2022: 29.78,
        2023: 31.16, 2024: 32.11, 2025: 32.40, 2026: 32.40,
    },
}


def resolve_country_iso(raw_name: str | None) -> tuple[str | None, str | None]:
    """Resolve a raw country string to its canonical `(country_iso, country_name)` pair."""
    if raw_name is None:
        return None, None
    key = str(raw_name).strip().casefold()
    if not key or key in NON_GEOGRAPHIC_COUNTRIES:
        return None, None
    iso = COUNTRY_ALIAS_TO_ISO3.get(key)
    if iso is None:
        return None, None
    return iso, ISO3_TO_CANONICAL_NAME[iso]


def _read_world_bank_raw_csv(zip_path: Path) -> tuple[pd.DataFrame, set[str] | None]:
    """Extract the indicator CSV (skipping 4 metadata rows) and optional real-country ISO set."""
    zip_path = Path(zip_path)
    if not zip_path.exists() or zip_path.stat().st_size == 0:
        raise DatasetNotReadyError(f"World Bank archive missing or empty: {zip_path}")

    try:
        with zipfile.ZipFile(zip_path) as archive:
            names = archive.namelist()
            api_candidates = [n for n in names if n.startswith("API_") and n.endswith(".csv")]
            if not api_candidates:
                api_candidates = [
                    n for n in names if n.endswith(".csv") and not n.startswith("Metadata_")
                ]
            if not api_candidates:
                raise PipelineIntegrityError(f"No World Bank indicator CSV found inside {zip_path.name}")

            raw_df = pd.read_csv(io.BytesIO(archive.read(api_candidates[0])), skiprows=4)

            meta_candidates = [
                n for n in names if n.startswith("Metadata_Country_") and n.endswith(".csv")
            ]
            real_isos: set[str] | None = None
            if meta_candidates:
                meta_df = pd.read_csv(io.BytesIO(archive.read(meta_candidates[0])))
                if {"Country Code", "Region"}.issubset(meta_df.columns):
                    has_region = meta_df["Region"].notna() & (
                        meta_df["Region"].astype("string").str.strip() != ""
                    )
                    real_isos = set(
                        meta_df.loc[has_region, "Country Code"].astype("string").str.strip().str.upper()
                    )
    except (zipfile.BadZipFile, pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as exc:
        raise PipelineIntegrityError(
            f"World Bank archive is corrupt ({exc}): {zip_path}. Run `fetch --force` to replace it."
        ) from exc
    return raw_df, real_isos


def _melt_world_bank_years(df: pd.DataFrame, value_name: str) -> pd.DataFrame:
    """Melt wide World Bank digit year columns into long `(country_iso, country_name, year, value)`."""
    if not {"Country Code", "Country Name"}.issubset(df.columns):
        raise PipelineIntegrityError(
            f"World Bank CSV missing 'Country Code' or 'Country Name' columns: {list(df.columns[:6])}"
        )
    year_cols = [c for c in df.columns if str(c).strip().isdigit()]
    if not year_cols:
        raise PipelineIntegrityError("World Bank CSV contains no numeric year columns.")

    melted = df.melt(
        id_vars=["Country Code", "Country Name"],
        value_vars=year_cols,
        var_name="year",
        value_name=value_name,
    )
    melted = melted.rename(columns={"Country Code": "country_iso", "Country Name": "country_name"})
    melted["country_iso"] = melted["country_iso"].astype("string").str.strip().str.upper()
    melted["country_name"] = melted["country_name"].astype("string").str.strip()
    melted["year"] = pd.to_numeric(melted["year"], errors="coerce")
    melted[value_name] = pd.to_numeric(melted[value_name], errors="coerce").astype("float64")

    valid = melted["country_iso"].notna() & melted["year"].notna() & (melted[value_name] > 0)
    out = melted.loc[valid].copy()
    out["year"] = out["year"].astype("int32")
    return out


def load_world_bank_indicator_zip(zip_path: Path, value_name: str) -> pd.DataFrame:
    """Parse a World Bank WDI zip archive, skipping metadata header rows and melting year columns."""
    raw_df, real_isos = _read_world_bank_raw_csv(zip_path)
    long_df = _melt_world_bank_years(raw_df, value_name)

    if real_isos is not None:
        long_df = long_df.loc[long_df["country_iso"].isin(real_isos)].copy()
    else:
        long_df = long_df.loc[~long_df["country_iso"].isin(WB_REGIONAL_AGGREGATE_CODES)].copy()

    mapped_names = long_df["country_iso"].map(ISO3_TO_CANONICAL_NAME)
    long_df["country_name"] = mapped_names.fillna(long_df["country_name"]).astype("string")

    if long_df.duplicated(subset=["country_iso", "year"]).any():
        raise PipelineIntegrityError(
            f"Duplicate (country_iso, year) keys detected in World Bank archive {Path(zip_path).name}"
        )
    return long_df.sort_values(["country_iso", "year"], ignore_index=True)


def build_currency_fx_table(wb_fx_zip_path: Path) -> pd.DataFrame:
    """Construct `(currency_code, year, lcu_per_usd)` annual FX conversion table from World Bank FCRF."""
    raw_df, _ = _read_world_bank_raw_csv(wb_fx_zip_path)
    long_fx = _melt_world_bank_years(raw_df, "lcu_per_usd")[["country_iso", "year", "lcu_per_usd"]]
    long_fx = long_fx.rename(columns={"country_iso": "wb_code"})

    if long_fx.duplicated(subset=["wb_code", "year"]).any():
        raise PipelineIntegrityError("Duplicate (wb_code, year) entries in World Bank FX data.")

    mapping_df = pd.DataFrame(
        list(CURRENCY_TO_WB_CODE.items()),
        columns=["currency_code", "wb_code"],
    )
    mapped_fx = mapping_df.merge(
        long_fx,
        on="wb_code",
        how="inner",
        validate="many_to_many",
    )[["currency_code", "year", "lcu_per_usd"]]

    # Add static fallbacks only for (currency_code, year) pairs absent from World Bank FX.
    fallback_rows = [
        {"currency_code": cur, "year": yr, "lcu_per_usd": rate}
        for cur, yr_map in STATIC_FX_FALLBACKS.items()
        for yr, rate in yr_map.items()
    ]
    fallback_df = pd.DataFrame(fallback_rows)
    fallback_df["year"] = fallback_df["year"].astype("int32")
    fallback_df["lcu_per_usd"] = fallback_df["lcu_per_usd"].astype("float64")

    combined = pd.concat([mapped_fx, fallback_df], ignore_index=True)
    combined = combined.drop_duplicates(subset=["currency_code", "year"], keep="first")

    # Vectorized grid reindexing across 2011..max(SURVEY_YEARS) so 2026 carries forward 2025 FX.
    min_year = min(2011, int(combined["year"].min())) if not combined.empty else 2019
    max_year = max(SURVEY_YEARS)
    all_years = np.arange(min_year, max_year + 1, dtype=np.int32)
    currencies = combined["currency_code"].unique()
    full_index = pd.MultiIndex.from_product(
        [currencies, all_years], names=["currency_code", "year"]
    )
    filled = (
        combined.set_index(["currency_code", "year"])["lcu_per_usd"]
        .reindex(full_index)
        .groupby(level="currency_code")
        .ffill()
        .groupby(level="currency_code")
        .bfill()
        .dropna()
        .reset_index()
    )
    filled["currency_code"] = filled["currency_code"].astype("string")
    filled["year"] = filled["year"].astype("int32")
    filled["lcu_per_usd"] = filled["lcu_per_usd"].astype("float64")

    if filled.duplicated(subset=["currency_code", "year"]).any():
        raise PipelineIntegrityError("Currency FX lookup has duplicate (currency_code, year) keys.")
    return filled.sort_values(["currency_code", "year"], ignore_index=True)


def load_world_happiness_panel(xlsx_path: Path) -> pd.DataFrame:
    """Load and normalize the historical World Happiness Report panel keyed by `(country_iso, year)`."""
    xlsx_path = Path(xlsx_path)
    if not xlsx_path.exists() or xlsx_path.stat().st_size == 0:
        raise DatasetNotReadyError(f"World Happiness file missing or empty: {xlsx_path}")

    try:
        raw = pd.read_excel(xlsx_path, engine="openpyxl")
    except (zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise PipelineIntegrityError(
            f"World Happiness workbook is corrupt ({exc}): {xlsx_path}. Run `fetch --force` to replace it."
        ) from exc
    cols_by_lower = {str(c).strip().casefold(): c for c in raw.columns}

    country_col = next(
        (cols_by_lower[k] for k in ("country name", "country", "country_name") if k in cols_by_lower),
        None,
    )
    score_col = next(
        (
            cols_by_lower[k]
            for k in (
                "life evaluation (3-year average)",
                "ladder score",
                "happiness score",
                "happiness_score",
                "life ladder",
            )
            if k in cols_by_lower
        ),
        None,
    )
    year_col = cols_by_lower.get("year")

    if country_col is None or score_col is None:
        raise PipelineIntegrityError(
            f"World Happiness workbook missing required country/score columns: {list(raw.columns)}"
        )

    out = pd.DataFrame(
        {
            "country_raw": raw[country_col].astype("string").str.strip(),
            "year": pd.to_numeric(raw[year_col], errors="coerce") if year_col else 2024,
            "happiness_score": pd.to_numeric(raw[score_col], errors="coerce").astype("float64"),
        }
    )
    out["country_iso"] = out["country_raw"].str.casefold().map(COUNTRY_ALIAS_TO_ISO3).astype("string")
    out["country_name"] = out["country_iso"].map(ISO3_TO_CANONICAL_NAME).astype("string")

    valid = out["country_iso"].notna() & out["year"].notna() & out["happiness_score"].notna()
    clean = out.loc[valid, ["country_iso", "country_name", "year", "happiness_score"]].copy()
    clean["year"] = clean["year"].astype("int32")

    if clean.duplicated(subset=["country_iso", "year"]).any():
        raise PipelineIntegrityError(
            f"Duplicate (country_iso, year) keys detected in World Happiness file {xlsx_path.name}"
        )
    return clean.sort_values(["country_iso", "year"], ignore_index=True)


# Eurozone entrants whose historical World Bank PA.NUS.PPP series is retroactively rebased to EUR
# while pre-adoption PA.NUS.FCRF remains in legacy local currency (LVL, LTL, HRK, BGN).
EURO_ADOPTION_YEAR: dict[str, int] = {
    "LVA": 2014,
    "LTU": 2015,
    "HRV": 2023,
    "BGR": 2026,
}

# Plausible global price-level bounds (USD = 1.0) filtering dual-FX peg / mixed-currency distortions
# such as Liberia (USD PPP vs LRD FX), Zimbabwe, Lebanon, and Iran official-peg artifacts.
PPP_PRICE_RATIO_MIN: float = 0.10
PPP_PRICE_RATIO_MAX: float = 2.00


def build_country_indicators_panel(
    wb_ppp_zip_path: Path,
    wb_fx_zip_path: Path,
    whr_xlsx_path: Path,
) -> pd.DataFrame:
    """Build canonical `(country_iso, year, country_name, ppp_factor, fx_rate, ppp_price_ratio, happiness_score)` panel."""
    ppp_df = load_world_bank_indicator_zip(wb_ppp_zip_path, "ppp_factor")
    fx_df = load_world_bank_indicator_zip(wb_fx_zip_path, "fx_rate")
    whr_df = load_world_happiness_panel(whr_xlsx_path)

    # Extract Euro-area (EMU) EUR-per-USD FX series so Euro-rebased historical PPP series use EUR FX.
    raw_fx_df, _ = _read_world_bank_raw_csv(wb_fx_zip_path)
    long_all_fx = _melt_world_bank_years(raw_fx_df, "emu_fx_rate")
    emu_fx = long_all_fx.loc[long_all_fx["country_iso"] == "EMU", ["year", "emu_fx_rate"]]

    macro = ppp_df[["country_iso", "year", "ppp_factor"]].merge(
        fx_df[["country_iso", "year", "fx_rate"]],
        on=["country_iso", "year"],
        how="outer",
        validate="one_to_one",
    )
    if not emu_fx.empty:
        macro = macro.merge(emu_fx, on="year", how="left", validate="many_to_one")
    else:
        macro["emu_fx_rate"] = np.nan

    adoption_year = macro["country_iso"].map(EURO_ADOPTION_YEAR)
    is_euro_rebased = (
        adoption_year.notna()
        & (macro["year"] < adoption_year)
        & macro["emu_fx_rate"].notna()
        & (macro["emu_fx_rate"] > 0)
    )
    effective_fx = np.where(is_euro_rebased, macro["emu_fx_rate"], macro["fx_rate"])

    valid_ratio = (
        macro["ppp_factor"].notna()
        & pd.notna(effective_fx)
        & (macro["ppp_factor"] > 0)
        & (effective_fx > 0)
    )
    raw_ratio = np.where(valid_ratio, macro["ppp_factor"] / effective_fx, np.nan)
    plausible = (raw_ratio >= PPP_PRICE_RATIO_MIN) & (raw_ratio <= PPP_PRICE_RATIO_MAX)
    macro["ppp_price_ratio"] = np.where(plausible, raw_ratio, np.nan)
    macro.loc[macro["country_iso"] == "USA", "ppp_price_ratio"] = 1.0
    macro = macro.drop(columns=["emu_fx_rate"])

    panel = macro.merge(
        whr_df[["country_iso", "year", "happiness_score"]],
        on=["country_iso", "year"],
        how="outer",
        validate="one_to_one",
    )

    panel["country_name"] = panel["country_iso"].map(ISO3_TO_CANONICAL_NAME).astype("string")
    panel["year"] = panel["year"].astype("int32")

    # Restrict panel to 2011..max(SURVEY_YEARS) so DuckDB storage stays focused on relevant modern vintages.
    panel = panel.loc[panel["year"].between(2011, max(SURVEY_YEARS))].copy()
    panel = panel[
        [
            "country_iso",
            "year",
            "country_name",
            "ppp_factor",
            "fx_rate",
            "ppp_price_ratio",
            "happiness_score",
        ]
    ].sort_values(["country_iso", "year"], ignore_index=True)

    if panel.duplicated(subset=["country_iso", "year"]).any():
        raise PipelineIntegrityError("Country indicators panel has duplicate (country_iso, year) keys.")
    return panel
