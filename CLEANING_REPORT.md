# GradAtlas Data Cleaning & Reconciliation Report

## 1. Raw Dataset Inventory & Scale

GradAtlas integrates **11 official public files** totaling **1,062.9 MB** of raw data across three independent sources:

| Source | Files | Coverage | Raw Scale |
| :--- | :--- | :--- | :--- |
| **Stack Overflow Annual Developer Survey** | `so_survey_2019.csv` … `so_survey_2026.csv` | `2019–2026` (8 editions) | `544,766` responses across `537` distinct raw columns |
| **World Bank WDI (`PA.NUS.PPP`, `PA.NUS.FCRF`)** | `wb_pa_nus_ppp.zip`, `wb_pa_nus_fcrf.zip` | `1960–2025` (active series) | `266` economies & regional aggregates (wide yearly columns) |
| **World Happiness Report (Figure 2.1)** | `whr_2026_figure_2_1.xlsx` | `2011–2025` panel | `2,116` country-year life-evaluation rows |

After executing the vectorized Pandas ETL pipeline, the `1,062.9 MB` raw corpus is distilled into:
- **`data/processed/clean_responses.parquet` (`9.84 MB`, Zstd compressed)** — `511,309` reconciled responses across `22` canonical columns (`108×` storage reduction).
- **`data/processed/gradatlas.duckdb` (`~44 MB` after a first ingest; grows as later runs are kept)** — transactional relational database storing all `511,309` `clean_responses`, `audit_runs`, `33,457` searchable `quarantine_rows` with original JSON payloads, and the normalized `country_indicators` macro panel.

---

## 2. Row Conservation & Reconciliation Ledger

Every ETL run enforces strict physical row conservation globally and per survey edition:

$$\text{kept\_rows} + \text{replays\_removed} + \text{quarantined\_rows} = \text{raw\_rows}$$

| Survey Year | Raw Rows | Replays Removed | Quarantined Rows | Clean Kept Rows | Review-Flagged | Measured Salaries | Salary Coverage | FX-Recovered | Reconciled |
| :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| **2019** | 88,883 | 0 | 268 | 88,615 | 4,310 | 51,717 | 58.36% | 3 | Pass |
| **2020** | 64,461 | 0 | 420 | 64,041 | 1,899 | 32,895 | 51.37% | 0 | Pass |
| **2021** | 83,439 | 0 | 54 | 83,385 | 2,074 | 45,015 | 53.98% | 0 | Pass |
| **2022** | 73,268 | 0 | 1,534 | 71,734 | 2,556 | 35,832 | 49.95% | 79 | Pass |
| **2023** | 89,184 | 0 | 1,272 | 87,912 | 1,669 | 46,584 | 52.99% | 7 | Pass |
| **2024** | 65,437 | 0 | 6,550 | 58,887 | 1,688 | 32,074 | 54.47% | **9,760** | Pass |
| **2025** | 49,191 | 0 | 13,783 | 35,408 | 2,257 | 22,629 | 63.91% | 26 | Pass |
| **2026** | 30,903 | 0 | 9,576 | 21,327 | 1,847 | 12,580 | 58.99% | 0 | Pass |
| **Total** | **544,766** | **0** | **33,457** | **511,309** | **18,300** | **279,326** | **54.63%** | **9,875** | **Pass** |

**Quarantine breakdown (`33,457` rows):**
- `missing_country`: `33,023` rows
- `non_geographic_country`: `434` rows (`"Nomadic"`, `"Other Country (Not Listed Above)"`)

**Review-flag breakdown (`18,300` rows — kept in the clean dataset with only the doubtful value set to `NaN`; a row can carry two flags):**
- `ambiguous_pay_period` (yearly pay marked monthly, or the reverse): `6,947`
- `salary_below_floor` (`< $1,000/yr` or `<= 0`): `6,743`
- `salary_above_ceiling` (`> $1,000,000/yr`): `4,107`
- `experience_exceeds_age`: `507`
- `unparseable_experience`: `68`
- `unknown_currency`: `18`

**Unmatched macro territories (`11` territories retained with nominal stats, no World Bank PPP match):**
`Andorra`, `Cuba`, `Democratic People's Republic of Korea`, `Isle of Man`, `Liechtenstein`, `Monaco`, `North Korea`, `Somalia`, `Sudan`, `Syrian Arab Republic`, `Turkmenistan`.

---

## 3. Nineteen Real-World Dirty-Data Problems & Vectorized Fixes

All transformations run via polymorphic `CleaningStep` stages (`pipeline/loaders.py`, `pipeline/reference.py`, `pipeline/steps.py`, `pipeline/runner.py`) using vectorized Pandas and NumPy operations with zero Python row loops over survey records.

### Fix 1 — UTF-8 BOM (`\ufeff`) & Duplicate Header Corruption at the File Boundary
- **Problem:** The 2025 and 2026 Stack Overflow CSV exports begin with an invisible UTF-8 Byte Order Mark (`\ufeff"ResponseId"`). Standard `pd.read_csv(..., encoding="utf-8")` leaves `\ufeff` attached to the first column name, breaking column lookup for `ResponseId`. Separately, `pd.read_csv` silently renames duplicate CSV headers to `Column.1`.
- **Impact If Uncleaned:** `ResponseId` fails to match in 2025–2026, causing up to `80,094` valid rows to appear missing an identifier.
- **Fix (`pipeline/loaders.py`):** Inspect the raw header with Python's `csv.reader` using `encoding="utf-8-sig"` (stripping the BOM), assert zero duplicate header names, and pass `encoding="utf-8-sig"` to `pd.read_csv`.

```python
with path.open("r", encoding="utf-8-sig", newline="") as handle:
    raw_header = next(csv.reader(handle), [])
columns = [name.strip() for name in raw_header]
duplicated = sorted({c for c in columns if columns.count(c) > 1})
if duplicated:
    raise PipelineIntegrityError(f"Survey {survey_year} has duplicate column names: {duplicated}")
```

---

### Fix 2 — Primary-Key Type Coercion & Custom Missing-Value Tokens
- **Problem:** Pandas infers numeric IDs as `float64` whenever a single row has a missing ID (turning `"42"` into `"42.0"` or stripping leading zeros). Meanwhile, default NA parsing can misinterpret valid strings (such as `"NA"` for North America or `"None"` tokens across different editions) inconsistently.
- **Nuance:** At the boundary loader, we force the ID column to Pandas `"string"` dtype before reading and explicitly control missing tokens (`RAW_NA_TOKENS`) with `keep_default_na=False`.
- **Fix (`pipeline/loaders.py`):**

```python
dtypes = {name: "string" for name in raw_header if name.strip() == id_column}
frame = pd.read_csv(
    path,
    encoding="utf-8-sig",
    dtype=dtypes,
    na_values=list(RAW_NA_TOKENS),
    keep_default_na=False,
    low_memory=False,
)
```

---

### Fix 3 — Eight-Year Schema Drift Across 537 Raw Columns (`2019–2026`)
- **Problem:** Stack Overflow renamed core columns repeatedly across editions:
  - Respondent ID: `Respondent` (`2019–2020`) → `ResponseId` (`2021–2026`)
  - USD salary: `ConvertedComp` (`2019–2020`) → `ConvertedCompYearly` (`2021–2026`)
  - Experience: `YearsCodePro` (`2019–2024`) → `WorkExp` (`2025–2026`). The `2022–2024` editions ask both; `WorkExp` fills the `5,526` kept rows where `YearsCodePro` is blank (the two answers agree at the median).
  - Work mode: `WorkRemote` (`2019`) → omitted (`2020–2021`) → `RemoteWork` (`2022–2025`) → `WorkSetting` (`2026`)
  - 2026 overhaul: `EdLevel` → `Education`, `DevType` → `Role`, `CompTotal` → `Compensation`, `LanguageHaveWorkedWith` → `LanguagesHaveWorkedWith`.
  Concatenating all 8 raw frames first creates a sparse 537-column matrix consuming >1.3 GB RAM.
- **Fix (`pipeline/steps.py`, `SchemaUnifier` + `pipeline/runner.py`):** Execute `ReplayDeduplicator → SchemaUnifier` per year before concatenation, coalescing candidate source columns into canonical raw fields without mutating source values.

```python
def _coalesce_columns(frame: pd.DataFrame, candidates: tuple[str, ...]) -> pd.Series:
    present = [c for c in candidates if c in frame.columns]
    if not present:
        return pd.Series(pd.NA, index=frame.index, dtype="string")
    result = frame[present[0]].copy()
    for col in present[1:]:
        result = result.combine_first(frame[col])
    return result
```

---

### Fix 4 — Exact Full-Row Replays vs. Conflicting Duplicate Primary Keys
- **Problem:** Blindly calling `df.drop_duplicates(subset=["survey_year", "response_id"], keep="first")` hides data corruption: two rows with the same `(survey_year, response_id)` might be an identical re-export replay (safe to collapse) **or** two conflicting records that collide on the same ID (unsafe to guess which is right).
- **Nuance:** Exact full-row duplicates are counted in `replays_removed`; rows sharing `(survey_year, response_id)` with differing payloads are **both** routed to DuckDB `quarantine_rows` with reason `conflicting_duplicate_id`.
- **Fix (`pipeline/steps.py`, `ReplayDeduplicator`):**

```python
exact_dup = df.duplicated(keep="first")
df = df.loc[~exact_dup].copy()
conflict_mask = (
    df[id_col].notna()
    & (df[id_col].astype("string").str.strip() != "")
    & df.duplicated(subset=["survey_year", id_col], keep=False)
)
_quarantine_subset(context, df.loc[conflict_mask], "conflicting_duplicate_id")
```

---

### Fix 5 — Missing Identifiers & Missing Country Declarations (`33,023` Rows)
- **Problem:** Across `2019–2026`, `33,023` survey respondents submitted partial forms with blank `Country` (rising sharply in `2024–2026`, e.g., `13,783` in `2025` and `9,576` in `2026`).
- **Impact If Uncleaned:** Missing geography cannot join World Bank PPP or World Happiness indicators and creates an anonymous `NaN` bucket in country rankings.
- **Nuance:** Instead of silently dropping rows with `dropna()`, `IdentityValidator` serializes every rejected row into DuckDB `quarantine_rows` (`missing_response_id` / `missing_country`) so `kept + replays + quarantined == raw` holds to the exact single row.
- **Fix (`pipeline/steps.py`, `IdentityValidator`):**

```python
missing_id = rid.isna() | (rid == "")
missing_country = (~missing_id) & (country.isna() | (country == ""))
_quarantine_subset(context, df.loc[missing_id], "missing_response_id")
_quarantine_subset(context, df.loc[missing_country], "missing_country")
```

---

### Fix 6 — Non-Geographic Pseudo-Countries (`434` Rows)
- **Problem:** Stack Overflow includes non-geographic options `"Nomadic"` and `"Other Country (Not Listed Above)"`.
- **Impact If Uncleaned:** `"Nomadic"` shows up as a fake country on world maps and rankings with no valid PPP or Happiness index.
- **Fix (`pipeline/steps.py`, `IdentityValidator`):** Quarantine `country.str.casefold().isin(NON_GEOGRAPHIC_COUNTRIES)` with reason `non_geographic_country` (`434` rows archived transparently in DuckDB).

---

### Fix 7 — Cross-Dataset Country Naming Drift & World Bank Regional Aggregates
- **Problem:** The three datasets spell identical countries differently: `"United States of America"` vs. `"United States"`, `"Turkey"` vs. `"Turkiye"` vs. `"Türkiye"`, `"Czech Republic"` vs. `"Czechia"`, `"Viet Nam"` vs. `"Vietnam"`, `"Iran, Islamic Republic of..."` vs. `"Iran, Islamic Rep."`, `"Venezuela, RB"`, and curly (`’`) vs. straight (`'`) apostrophes in `"Côte d’Ivoire"`. Additionally, World Bank CSVs mix **49 regional aggregates** (`WLD`, `HIC`, `ECS`, `EMU`, `SSA`) alongside real countries.
- **Fix (`pipeline/reference.py`):**
  1. Filter World Bank archives using `Metadata_Country_*.csv` (`Region` non-empty) and fallback `WB_REGIONAL_AGGREGATE_CODES`.
  2. Resolve all country strings across Stack Overflow, World Bank, and World Happiness to **219 canonical ISO-3166 alpha-3 codes** via `COUNTRY_ALIAS_TO_ISO3` (`60+` curated geopolitical/orthographic aliases).

```python
country_key = df["country_raw"].astype("string").str.strip().str.casefold()
df["country_iso"] = country_key.map(COUNTRY_ALIAS_TO_ISO3).astype("string")
df["country_name"] = df["country_iso"].map(ISO3_TO_CANONICAL_NAME).astype("string")
```

---

### Fix 8 — Tab-Polluted Currency Strings & Non-ISO Sentinels
- **Problem:** In `2021–2026`, Stack Overflow encodes currencies as tab-delimited labels (`"EUR\tEuropean Euro"`, `"USD\tUnited States dollar"`) and includes non-convertible sentinel strings like `"none\tFaroese krona"`.
- **Nuance:** A currency with no valid ISO-4217 code or FX conversion rate cannot be converted to USD and must **never** be coerced to `0`.
- **Fix (`pipeline/steps.py`, `CompensationNormalizer`):** Extract leading 3-letter uppercase codes via vectorized regex `str.extract(r"^([A-Z]{3})\b")` and flag unconvertible rows (`18` rows) with `salary_usd_annual = NaN`, `review_flag = True`, `review_reason = "unknown_currency"`.

```python
currency_code = cur_raw.str.extract(r"^([A-Z]{3})\b", expand=False).astype("string")
```

---

### Fix 9 — Multi-Frequency Compensation Normalization (`2019–2022` vs. `2023–2026`)
- **Problem:** In `2019–2022`, `CompTotal` could be reported `"Weekly"`, `"Monthly"`, or `"Yearly"` depending on `CompFreq`. From `2023–2026`, Stack Overflow dropped `CompFreq` and asked directly for annual total compensation.
- **Impact If Uncleaned:** Monthly salaries (`€4,500`) look `12×` too low compared to annual salaries (`€54,000`).
- **Fix (`pipeline/steps.py`, `CompensationNormalizer`):** Vectorized frequency multiplier mapping (`Weekly → 52.0`, `Monthly → 12.0`, `Yearly → 1.0`, defaulting to `1.0` only in the `2023+` annual editions; a missing frequency in `2019–2022` is never guessed).

```python
freq_factor = freq_norm.map({"weekly": 52.0, "monthly": 12.0, "yearly": 1.0})
annual_default_mask = (df["survey_year"] >= 2023) & freq_factor.isna()
freq_factor = freq_factor.mask(annual_default_mask, 1.0)
```

---

### Fix 10 — Recovering `9,875` Missing USD Salaries via World Bank Official FX
- **Problem:** In Stack Overflow's 2024 export (and smaller pockets of 2019/2022/2023/2025), **`9,760` respondents** reported valid local `CompTotal` + `Currency`, yet Stack Overflow's export left `ConvertedCompYearly` blank (`NaN`).
- **Impact If Uncleaned:** Dropping or ignoring those rows discards ~30% of 2024 compensation coverage.
- **Fix (`pipeline/reference.py` + `pipeline/steps.py`):** Build a complete `(currency_code, year) → lcu_per_usd` lookup from World Bank `PA.NUS.FCRF` (including `EMU` for `EUR`, with rates carried forward at most 3 years, see Fix 19), compute `(comp_total * freq_factor) / lcu_per_usd`, and track `recovered_fx_salary = True` (**`9,875` salaries recovered** across the corpus).

```python
can_convert_fx = (comp_total > 0.0) & freq_factor.notna() & (lcu_per_usd > 0.0)
fx_usd = np.where(can_convert_fx, (comp_total * freq_factor) / lcu_per_usd, np.nan)
```

---

### Fix 11 — Extreme Salary Outliers (`$1` to `$999M+`) Without Zero-Filling or Row Deletion
- **Problem:** Self-reported surveys contain test entries (`$1`, `$0`, `-500`), missing zeros, and jokester entries (`$999,999,999`).
- **Nuance — Why `NaN + review_flag` instead of `0` or dropping the row:**
  - Filling invalid pay with `0` drags down every mean, median, and IQR.
  - Deleting the entire row removes valid answers for **programming languages, job roles, education, and remote work**.
  - Instead, out-of-bounds compensation (`< $1,000/yr`: `6,743` rows; `> $1,000,000/yr`: `4,107` rows) sets `salary_usd_annual = NaN`, `review_flag = True`, and records `salary_below_floor` / `salary_above_ceiling` while keeping the respondent's non-salary attributes intact.
- **Fix (`pipeline/steps.py`, `CompensationNormalizer`):**

```python
valid_salary = (
    candidate_usd.notna()
    & (candidate_usd >= SALARY_FLOOR_USD)
    & (candidate_usd <= SALARY_CEILING_USD)
)
df["salary_usd_annual"] = np.where(valid_salary, candidate_usd, np.nan)
_flag_review(df, below_floor, "salary_below_floor")
_flag_review(df, above_ceiling, "salary_above_ceiling")
```

---

### Fix 12 — World Bank Retroactive Euro-Rebasing Currency Mismatch (`BGR`, `HRV`, `LTU`, `LVA`)
- **Problem:** When a country joins the Eurozone (Latvia `2014`, Lithuania `2015`, Croatia `2023`, Bulgaria `2026`), the World Bank retroactively rebases its entire historical `PA.NUS.PPP` series into **EUR**, while leaving pre-adoption `PA.NUS.FCRF` in the legacy national currency (`LVL`, `LTL`, `HRK`, `BGN`).
- **Impact If Uncleaned:** Dividing EUR-denominated `PA.NUS.PPP` (`0.3875`) by BGN-denominated `PA.NUS.FCRF` (`1.8078`, fixed at `1.95583 BGN/EUR`) understated Bulgaria's price level by `1.95583×` (`0.214` instead of `0.419`), inflating Bulgaria's median PPP salary to a bogus `$221,836`. Croatia `2019–2022` was distorted by `7.5345×` (`HRK/EUR`)!
- **Fix (`pipeline/reference.py`):** Extract the Euro-area (`EMU`) EUR-per-USD series from `wb_pa_nus_fcrf.zip` and use `emu_fx_rate` as the denominator for `EURO_ADOPTION_YEAR` countries prior to their Euro adoption year—bringing Bulgaria to a realistic `$113k` PPP (`ratio = 0.458`) and Croatia to `$90k` PPP (`ratio = 0.485`).

```python
adoption_year = macro["country_iso"].map(EURO_ADOPTION_YEAR)
is_euro_rebased = (
    adoption_year.notna()
    & (macro["year"] < adoption_year)
    & macro["emu_fx_rate"].notna()
    & (macro["emu_fx_rate"] > 0)
)
effective_fx = np.where(is_euro_rebased, macro["emu_fx_rate"], macro["fx_rate"])
```

---

### Fix 13 — Hyperinflation & Frozen Official Pegs, in Both PPP Ratios and Nominal USD
- **Problem:** Liberia's World Bank `PA.NUS.PPP` is reported in USD (`~0.45`) while `PA.NUS.FCRF` is in Liberian dollars (`~191`), producing `ratio = 0.002`. Similarly, frozen official currency pegs in Lebanon (`1,507.5` during collapse → `ratio = 5.39`), Iran (`42,000` → `ratio = 2.24`), and Zimbabwe (`ratio = 0.0002`) yield absurd PPP divisors.
- **Fix A — PPP ratio:** The corrupted `ppp_price_ratio` is nulled outside plausible global price-level bounds `[0.10, 2.00]` (`USA = 1.00`), preventing distorted PPP rankings (`pipeline/reference.py`):

```python
raw_ratio = np.where(valid_ratio, macro["ppp_factor"] / effective_fx, np.nan)
plausible = (raw_ratio >= PPP_PRICE_RATIO_MIN) & (raw_ratio <= PPP_PRICE_RATIO_MAX)
macro["ppp_price_ratio"] = np.where(plausible, raw_ratio, np.nan)
```

  A rejected year stays missing. It does not inherit an older ratio through the carry-forward of Fix 16, which would let Iran's rejected `2023` ratio return as the `2022` one; `CountryMacroJoiner` marks rejected years so the forward fill stops there.

- **The same pegs also corrupt nominal USD pay.** Iran's official rate stayed at `42,000` rials in every year, while Stack Overflow's 2026 edition converted at about `1,375,000`. Trusting the official rate inflated Iranian rial salaries about `33×`: the 2026 Iranian median read `$52,714` before this fix.
- **Detection without hardcoding countries:** Stack Overflow converts each currency at a single rate per edition, so the median of `local pay / ConvertedCompYearly` recovers that rate. If it is at least `1.5×` weaker than the official rate (`STALE_PEG_DIVERGENCE_RATIO`), the survey rate is used. The check is one-sided because the opposite gap (Argentina or Türkiye in 2021) is normal depreciation between the survey date and the annual average.
- **Scope:** `133` rows: `131` in `IRR`, `MMK`, `ETB`, `BOB`, `SYP`, plus `2` `HRK` rows from 2023 whose official series had already switched to EUR. The multiplier is stored per row as `fx_peg_adjustment` (`1.0` = official rate kept).
- **Nuance — PPP pay must not move:** `salary_usd / ppp_price_ratio` equals `local pay / PPP factor` because the FX rate cancels out. Correcting only the USD side would break that, so `CountryMacroJoiner` undoes the multiplier before dividing. Euro entrants are exempt because Fix 12 already puts their ratio in EUR.
- **Known limit:** where the survey itself used the official rate (Iran `2019–2025`), no market rate exists in our sources, so those nominal figures are still likely too high.
- **Fix B — nominal USD (`pipeline/steps.py`, `CompensationNormalizer`):**

```python
implied_rate = (annual_local / so_usd).where(usable)
market_rate = implied_rate.groupby([keys["survey_year"], keys["currency_code"]]).transform("median")
divergence = market_rate / lcu_per_usd
return divergence.where(divergence >= STALE_PEG_DIVERGENCE_RATIO, 1.0)
```

---

### Fix 14 — String-Encoded Professional Experience Bounds (`68` Unparseable Tokens)
- **Problem:** Stack Overflow mixes numeric strings (`"5"`) with boundary phrases (`"Less than 1 year"`, `"More than 50 years"`) and occasional malformed strings (`68` rows).
- **Fix (`pipeline/steps.py`, `ProfileNormalizer`):** Map `"Less than 1 year"` → `0.5` and `"More than 50 years"` → `50.0`, coerce remaining values via `pd.to_numeric(..., errors="coerce")`, flag unparseable non-blank strings as `unparseable_experience` (`NaN`), and bin into career stages (`0-2`, `3-5`, `6-10`, `10+`) via `np.select`.

```python
exp_mapped = exp_fold.replace({"less than 1 year": "0.5", "more than 50 years": "50"})
years_pro = pd.to_numeric(exp_mapped, errors="coerce").astype("float64")
```

---

### Fix 15 — Omitted Survey Questions (`2020–2021` `RemoteWork`) & Missing-Data Honesty
- **Problem:** Stack Overflow omitted the remote-work question entirely in `2020` and `2021`.
- **Nuance — When NOT to fill missing values:** Imputing missing `work_mode` as `"in_person"` or `0%` would fabricate a fake collapse in remote work during the 2020–2021 pandemic—the exact opposite of reality!
- **Fix (`pipeline/steps.py` + `services/analytics_service.py` + `services/ranking_service.py`):**
  1. Preserve `2020–2021` `work_mode` as genuine `NA` (`0` non-null rows across `2020–2021`).
  2. Emit `None`/`null` in historical trend series (`connectNulls: false`) so charts draw honest visual breaks.
  3. Compute exact **worst-case and best-case Sensitivity Bounds** (`lower_bound_all_pct`, `upper_bound_all_pct`) in `/compare` showing whether missing answers could reverse country ordering.

- **Same rule for degrees:** `6,036` respondents answered `"Something else"` or `"Other (please specify)"`. That does not say they have no degree, so `ed_level` stays `NA` instead of being counted as `non_degree`.
- **Same rule for small samples:** pay medians, percentiles and trend points backed by fewer than **Min. answers** (`min_n`) are returned as `null`, and every metric reports its own sample size (PPP pay, nominal pay, remote work and stack adoption have different answer counts).

---

### Fix 16 — Multi-Select Taxonomies, `many_to_one` Join Guard & Bounded (`<= 3 yr`) Macro Carry-Forward
- **Problem:** `DevType` and `LanguageHaveWorkedWith` store multi-select answers as semicolon-delimited strings with edition-specific phrasing and casing drift (`"Bash/Shell (all shells)"` vs. `"Bash/Shell"`, `"MATLAB"` vs. `"Matlab"`, `"Lisp"` vs. `"LISP"`, `"COBOL"` vs. `"Cobol"`, plus non-language catch-all checkboxes `"Other(s):"` and `"Other, please specify"`). Meanwhile, World Bank PPP and World Happiness publish through `2025` while Stack Overflow includes `2026` (and some economies lag 1–2 years). Finally, duplicate keys in a reference panel silently multiply survey rows during a left join.
- **Fix (`pipeline/steps.py`, `ProfileNormalizer` & `CountryMacroJoiner`):**
  1. Vectorized `str.split(";").explode().str.strip()` mapped through canonical role/language alias dictionaries, filtering out non-language catch-all tokens, deduplicated per respondent, and re-joined via `groupby("_row").agg(";".join)`.
  2. Enforce `validate="many_to_one"` on the `(country_iso, survey_year)` macro join—raising `PipelineIntegrityError` if any duplicate reference key ever appears.
  3. Forward-fill macro indicators per country via `groupby(level="country_iso").ffill(limit=3)` (`MAX_MACRO_CARRY_FORWARD_YEARS = 3`), recording exact `ppp_source_year` and `happiness_source_year` on every row so staleness beyond 3 years stays `NaN` and every UI view discloses exact macro vintages.

```python
macro_lookup = pd.DataFrame(
    {
        "ppp_price_ratio": indexed["ppp_price_ratio"].groupby(level="country_iso").ffill(limit=3),
        "ppp_source_year": indexed["ppp_source_year"].groupby(level="country_iso").ffill(limit=3),
        "happiness_score": indexed["happiness_score"].groupby(level="country_iso").ffill(limit=3),
        "happiness_source_year": indexed["happiness_source_year"].groupby(level="country_iso").ffill(limit=3),
    },
    index=full_idx,
).reset_index()
merged = df.merge(
    macro_lookup,
    left_on=["country_iso", "survey_year"],
    right_on=["country_iso", "year"],
    how="left",
    validate="many_to_one",
)
```

---

### Fix 17 — Yearly Pay Marked as Monthly, and Monthly Pay Typed as Yearly (`6,947` Rows)
- **Problem:** In `2019–2022` many respondents typed their yearly salary but ticked `"Monthly"`, so `£40,000` became `£480,000`. Since `2023` the survey asks only for yearly pay, and some respondents still type one month.
- **How we know:** Among `"Monthly"` answers, `6.9%` land at `5–30×` the country median, against `0.9%` of `"Yearly"` answers, and they form a separate peak near `12×`. Since `2023` a mirrored peak appears near `1/12×`.
- **Impact If Uncleaned:** Ukraine's 2026 median read `$19,190` instead of `$34,541`; the UK's 2022 median read `$80,118` instead of `$73,955`. Every salary here is inside the `$1k–$1M` bounds, so Fix 11 cannot see it.
- **Rule (`_ambiguous_pay_period`):** compared with the respondent's country median (at least 30 salaries), flag a monthly or weekly answer above `5×` whose typed amount already looks like a normal yearly salary (`0.4–2.5×`), and a `2023+` answer whose amount times 12 looks normal (`0.5–1.5×`).
- **Nuance — flag, do not correct:** Dividing or multiplying by 12 would be a guess. The same test also matches about `0.4%` of answers where the period was asked and the low salary is real, so the value becomes `NaN` with `ambiguous_pay_period` and the respondent's other answers stay.

```python
yearly_as_shorter = (reported_factor > 1.0) & (ratio > 5.0) & (ratio / reported_factor).between(0.4, 2.5)
monthly_as_yearly = (survey_year >= 2023) & reported_factor.isna() & (ratio * 12.0).between(0.5, 1.5)
```

---

### Fix 18 — Professional Experience Longer Than the Respondent's Age Allows (`507` Rows)
- **Problem:** Some answers contradict each other, such as `23` professional years at age `27`, or `15` years for `"Under 18 years old"`. `Age` is a number in `2019–2020` and a text band from `2021`.
- **Fix (`ProfileNormalizer`):** Extract the oldest age each answer allows, and set `years_pro` to `NaN` with `experience_exceeds_age` when the career would have started before age `10`. `"65 years or older"` has no upper limit and is never flagged.

---

### Fix 19 — Exchange-Rate Series That Ended Decades Ago (`CUP` 1974, `TMT` 2001)
- **Problem:** World Bank `PA.NUS.FCRF` stops early for some economies: Cuba's last rate is from `1974` and Turkmenistan's from `2001`. An unlimited forward fill applied those rates to `2019–2026` salaries.
- **Impact If Uncleaned:** Cuban peso salaries were inflated about `31×`, and every Turkmen manat salary fell below the `$1,000` floor.
- **Fix (`build_currency_fx_table`):** carry a rate forward at most `3` years and never backward. Without a valid rate, the survey's own USD value is used; without that either, the row is flagged `unknown_currency`.

```python
filled = rates.reindex(full_index).groupby(level="currency_code").ffill(limit=MAX_MACRO_CARRY_FORWARD_YEARS).dropna()
```

---

## 4. Dual-Storage Architecture & Columnar Pushdown

1. **Cleaned Analytical Corpus (`clean_responses.parquet`, `9.84 MB`):** Written atomically with Zstd compression by `ParquetAnalyticsStore.write_clean_responses`. Every interactive API query runs through `ParquetAnalyticsStore.query_columns`, which uses Polars lazy scans (`pl.scan_parquet(...).filter(...).select(...).collect()`) to push both row predicates (year range, country ISO, role/language exact `;token;` boundary filters, experience, education, work mode) and column projection directly to the Parquet reader—loading only the required columns and matching rows before executing vectorized Pandas/NumPy aggregations in `RankingService` and `AnalyticsService`.
2. **Relational Database & Governance Ledger (`gradatlas.duckdb`):** Stores `clean_responses` (all `511,309` cleaned survey rows), `audit_runs`, `quarantine_rows` (primary key `(run_id, row_num)`), and `country_indicators` (primary key `(country_iso, year)`) inside one atomic transaction using bulk DataFrame inserts and parameterized `read_parquet(?)`. After every write, `DuckDBRepository.verify_parquet_parity` verifies that both `read_parquet(?)` and the `clean_responses` table in DuckDB match `kept_rows` (`511,309 == 511,309`).
