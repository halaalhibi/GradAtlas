"""Polymorphic CleaningStep implementations for auditable multi-year survey normalization."""

import json

import numpy as np
import pandas as pd

from config import (
    MAX_MACRO_CARRY_FORWARD_YEARS,
    SALARY_CEILING_USD,
    SALARY_FLOOR_USD,
    STALE_PEG_DIVERGENCE_RATIO,
    SURVEY_YEARS,
)
from domain.contracts import CleaningStep, PipelineContext
from domain.errors import PipelineIntegrityError
from domain.models import QuarantineRecord
from pipeline.reference import (
    COUNTRY_ALIAS_TO_ISO3,
    CURRENCY_TO_WB_CODE,
    EURO_ADOPTION_YEAR,
    ISO3_TO_CANONICAL_NAME,
    NON_GEOGRAPHIC_COUNTRIES,
)

YEAR_COLUMN_MAP: dict[int, dict[str, str]] = {
    2019: {
        "response_id": "Respondent",
        "country_raw": "Country",
        "ed_level_raw": "EdLevel",
        "dev_type_raw": "DevType",
        "years_pro_raw": "YearsCodePro",
        "remote_raw": "WorkRemote",
        "currency_raw": "CurrencySymbol",
        "comp_total_raw": "CompTotal",
        "comp_freq_raw": "CompFreq",
        "converted_usd_raw": "ConvertedComp",
        "languages_raw": "LanguageWorkedWith",
    },
    2020: {
        "response_id": "Respondent",
        "country_raw": "Country",
        "ed_level_raw": "EdLevel",
        "dev_type_raw": "DevType",
        "years_pro_raw": "YearsCodePro",
        "remote_raw": "WorkRemote",
        "currency_raw": "CurrencySymbol",
        "comp_total_raw": "CompTotal",
        "comp_freq_raw": "CompFreq",
        "converted_usd_raw": "ConvertedComp",
        "languages_raw": "LanguageWorkedWith",
    },
    2021: {
        "response_id": "ResponseId",
        "country_raw": "Country",
        "ed_level_raw": "EdLevel",
        "dev_type_raw": "DevType",
        "years_pro_raw": "YearsCodePro",
        "remote_raw": "RemoteWork",
        "currency_raw": "Currency",
        "comp_total_raw": "CompTotal",
        "comp_freq_raw": "CompFreq",
        "converted_usd_raw": "ConvertedCompYearly",
        "languages_raw": "LanguageHaveWorkedWith",
    },
    2022: {
        "response_id": "ResponseId",
        "country_raw": "Country",
        "ed_level_raw": "EdLevel",
        "dev_type_raw": "DevType",
        "years_pro_raw": "YearsCodePro",
        "remote_raw": "RemoteWork",
        "currency_raw": "Currency",
        "comp_total_raw": "CompTotal",
        "comp_freq_raw": "CompFreq",
        "converted_usd_raw": "ConvertedCompYearly",
        "languages_raw": "LanguageHaveWorkedWith",
    },
    2023: {
        "response_id": "ResponseId",
        "country_raw": "Country",
        "ed_level_raw": "EdLevel",
        "dev_type_raw": "DevType",
        "years_pro_raw": "YearsCodePro",
        "remote_raw": "RemoteWork",
        "currency_raw": "Currency",
        "comp_total_raw": "CompTotal",
        "comp_freq_raw": "CompFreq",
        "converted_usd_raw": "ConvertedCompYearly",
        "languages_raw": "LanguageHaveWorkedWith",
    },
    2024: {
        "response_id": "ResponseId",
        "country_raw": "Country",
        "ed_level_raw": "EdLevel",
        "dev_type_raw": "DevType",
        "years_pro_raw": "YearsCodePro",
        "remote_raw": "RemoteWork",
        "currency_raw": "Currency",
        "comp_total_raw": "CompTotal",
        "comp_freq_raw": "CompFreq",
        "converted_usd_raw": "ConvertedCompYearly",
        "languages_raw": "LanguageHaveWorkedWith",
    },
    2025: {
        "response_id": "ResponseId",
        "country_raw": "Country",
        "ed_level_raw": "EdLevel",
        "dev_type_raw": "DevType",
        "years_pro_raw": "WorkExp",
        "remote_raw": "RemoteWork",
        "currency_raw": "Currency",
        "comp_total_raw": "CompTotal",
        "comp_freq_raw": "CompFreq",
        "converted_usd_raw": "ConvertedCompYearly",
        "languages_raw": "LanguageHaveWorkedWith",
    },
    2026: {
        "response_id": "ResponseId",
        "country_raw": "Country",
        "ed_level_raw": "Education",
        "dev_type_raw": "Role",
        "years_pro_raw": "WorkExp",
        "remote_raw": "WorkSetting",
        "currency_raw": "Currency",
        "comp_total_raw": "Compensation",
        "comp_freq_raw": "CompFreq",
        "converted_usd_raw": "ConvertedCompYearly",
        "languages_raw": "LanguagesHaveWorkedWith",
    },
}

_CANONICAL_CANDIDATES: dict[str, tuple[str, ...]] = {
    "response_id": ("response_id", "ResponseId", "Respondent", "ResponseID"),
    "country_raw": ("country_raw", "Country"),
    "ed_level_raw": ("ed_level_raw", "EdLevel", "Education"),
    "dev_type_raw": ("dev_type_raw", "DevType", "Role"),
    "years_pro_raw": ("years_pro_raw", "YearsCodePro", "WorkExp"),
    "remote_raw": ("remote_raw", "RemoteWork", "WorkSetting", "WorkRemote"),
    "currency_raw": ("currency_raw", "Currency", "CurrencySymbol"),
    "comp_total_raw": ("comp_total_raw", "CompTotal", "Compensation"),
    "comp_freq_raw": ("comp_freq_raw", "CompFreq"),
    "converted_usd_raw": ("converted_usd_raw", "ConvertedCompYearly", "ConvertedComp"),
    "languages_raw": (
        "languages_raw",
        "LanguageHaveWorkedWith",
        "LanguagesHaveWorkedWith",
        "LanguageWorkedWith",
    ),
}

_QUARANTINE_PAYLOAD_FIELDS: tuple[str, ...] = (
    "survey_year",
    "response_id",
    "ResponseId",
    "Respondent",
    "country_raw",
    "Country",
    "currency_raw",
    "Currency",
    "CurrencySymbol",
    "comp_total_raw",
    "CompTotal",
    "Compensation",
    "dev_type_raw",
    "DevType",
    "Role",
)

RAW_ROLE_TO_CANONICAL: dict[str, str] = {
    "developer, full-stack": "Full-Stack Developer",
    "software engineer": "Full-Stack Developer",
    "developer, back-end": "Backend Developer",
    "developer, front-end": "Frontend Developer",
    "developer, mobile": "Mobile Developer",
    "data scientist or machine learning specialist": "AI / ML & Data Scientist",
    "data scientist": "AI / ML & Data Scientist",
    "ai/ml engineer": "AI / ML & Data Scientist",
    "developer, ai": "AI / ML & Data Scientist",
    "developer, ai apps or physical ai": "AI / ML & Data Scientist",
    "applied scientist": "AI / ML & Data Scientist",
    "engineer, data": "Data Engineer",
    "data engineer": "Data Engineer",
    "database administrator": "Data Engineer",
    "database administrator or engineer": "Data Engineer",
    "data or business analyst": "Data / Business Analyst",
    "financial analyst or engineer": "Data / Business Analyst",
    "devops specialist": "DevOps / Cloud / SRE",
    "devops engineer or professional": "DevOps / Cloud / SRE",
    "cloud infrastructure engineer": "DevOps / Cloud / SRE",
    "engineer, site reliability": "DevOps / Cloud / SRE",
    "site reliability engineer": "DevOps / Cloud / SRE",
    "platform engineer": "DevOps / Cloud / SRE",
    "system administrator": "DevOps / Cloud / SRE",
    "developer, desktop or enterprise applications": "Desktop / Enterprise Developer",
    "developer, embedded applications or devices": "Embedded / Systems Developer",
    "hardware engineer": "Embedded / Systems Developer",
    "developer, qa or test": "QA / Test Engineer",
    "security professional": "Security Professional",
    "cybersecurity or infosec professional": "Security Professional",
    "developer, game or graphics": "Game / Graphics Developer",
    "engineering manager": "Engineering Manager / Architect",
    "architect, software or solutions": "Engineering Manager / Architect",
    "senior executive (c-suite, vp, etc.)": "Engineering Manager / Architect",
    "senior executive/vp": "Engineering Manager / Architect",
    "solutions engineer, implementation engineer, or forward-deployed engineer": "Engineering Manager / Architect",
}

_LANGUAGE_ALIASES: dict[str, str] = {
    "Bash/Shell (all shells)": "Bash/Shell",
    "Bash/Shell/PowerShell": "Bash/Shell",
    "Visual Basic (.Net)": "Visual Basic",
    "Matlab": "MATLAB",
    "LISP": "Lisp",
    "Cobol": "COBOL",
}

_IGNORED_LANGUAGE_TOKENS: frozenset[str] = frozenset(
    {
        "Other(s):",
        "Other, please specify",
    }
)

_FREQUENCY_FACTORS: dict[str, float] = {
    "weekly": 52.0,
    "monthly": 12.0,
    "yearly": 1.0,
}


def _increment_year_counts(counter: dict[int, int], years_series: pd.Series) -> None:
    """Add vectorized per-year row counts into an integer dictionary."""
    if years_series.empty:
        return
    counts = years_series.astype("int64").value_counts()
    for yr, cnt in counts.items():
        year_int = int(yr)
        counter[year_int] = counter.get(year_int, 0) + int(cnt)


def _detect_id_column(frame: pd.DataFrame) -> str | None:
    """Locate the respondent identifier column whether raw or schema-unified."""
    for candidate in _CANONICAL_CANDIDATES["response_id"]:
        if candidate in frame.columns:
            return candidate
    return None


def _quarantine_subset(
    context: PipelineContext,
    subset: pd.DataFrame,
    reason: str,
) -> None:
    """Record a quarantined DataFrame slice into context counters and QuarantineRecord list."""
    if subset.empty:
        return

    _increment_year_counts(context.quarantined_by_year, subset["survey_year"])

    id_col = _detect_id_column(subset)
    payload_cols = [c for c in _QUARANTINE_PAYLOAD_FIELDS if c in subset.columns]
    if not payload_cols:
        payload_cols = list(subset.columns[:6])

    compact = subset[payload_cols].copy()
    compact = compact.astype(object).where(compact.notna(), None)
    records_dicts = compact.to_dict(orient="records")

    years = subset["survey_year"].astype("int64").tolist()
    if id_col is not None:
        raw_ids = subset[id_col].astype("string").str.strip()
        ids = [None if pd.isna(v) or str(v) == "" else str(v) for v in raw_ids.tolist()]
    else:
        ids = [None] * len(subset)

    run_id = context.run_id
    context.quarantine_records.extend(
        QuarantineRecord(
            run_id=run_id,
            survey_year=yr,
            response_id=rid,
            reason=reason,
            raw_payload_json=json.dumps(payload, default=str),
        )
        for yr, rid, payload in zip(years, ids, records_dicts)
    )


def _flag_review(frame: pd.DataFrame, mask: pd.Series, reason: str) -> None:
    """Mark review_flag=True and append a deduplicated reason tag vectorially via .loc."""
    if not bool(mask.any()):
        return
    frame.loc[mask, "review_flag"] = True
    existing = frame.loc[mask, "review_reason"].astype("string")
    empty_existing = existing.isna() | (existing == "")
    already_tagged = existing.fillna("").str.contains(reason, regex=False)
    updated = np.where(
        empty_existing,
        reason,
        np.where(already_tagged, existing, existing + ";" + reason),
    )
    frame.loc[mask, "review_reason"] = pd.Series(updated, index=frame.index[mask], dtype="string")


def _coalesce_columns(frame: pd.DataFrame, candidates: tuple[str, ...]) -> pd.Series:
    """Coalesce multiple edition-specific raw columns into one Series without mutating sources."""
    present = [c for c in candidates if c in frame.columns]
    if not present:
        return pd.Series(pd.NA, index=frame.index, dtype="string")
    result = frame[present[0]].copy()
    for col in present[1:]:
        result = result.combine_first(frame[col])
    return result


class SchemaUnifier(CleaningStep):
    """Maps edition-specific 2019–2026 column names into a unified canonical schema."""

    @property
    def name(self) -> str:
        """Return step identifier."""
        return "SchemaUnifier"

    def apply(self, context: PipelineContext) -> PipelineContext:
        """Unify year-specific column drift while preserving raw source fields."""
        df = context.frame
        if df.empty:
            out = pd.DataFrame(
                columns=[
                    "survey_year",
                    *_CANONICAL_CANDIDATES.keys(),
                    "review_flag",
                    "review_reason",
                ]
            )
            context.frame = out
            return context

        unified = pd.DataFrame(index=df.index)
        unified["survey_year"] = pd.to_numeric(df["survey_year"], errors="raise").astype("int32")

        for target_col, candidates in _CANONICAL_CANDIDATES.items():
            series = _coalesce_columns(df, candidates)
            if target_col in ("comp_total_raw", "converted_usd_raw"):
                unified[target_col] = pd.to_numeric(series, errors="coerce").astype("float64")
            else:
                unified[target_col] = series.astype("string")

        if "review_flag" in df.columns:
            unified["review_flag"] = df["review_flag"].fillna(False).astype(bool)
        else:
            unified["review_flag"] = False

        if "review_reason" in df.columns:
            unified["review_reason"] = df["review_reason"].astype("string")
        else:
            unified["review_reason"] = pd.Series(pd.NA, index=df.index, dtype="string")

        context.frame = unified
        return context


class ReplayDeduplicator(CleaningStep):
    """Removes exact full-row replays and quarantines conflicting duplicate primary keys."""

    @property
    def name(self) -> str:
        """Return step identifier."""
        return "ReplayDeduplicator"

    def apply(self, context: PipelineContext) -> PipelineContext:
        """Filter exact row replays and quarantine records sharing `(survey_year, response_id)` with differing values."""
        df = context.frame
        if df.empty:
            return context

        replay_mask = df.duplicated(keep="first")
        if bool(replay_mask.any()):
            _increment_year_counts(context.replays_by_year, df.loc[replay_mask, "survey_year"])
            df = df.loc[~replay_mask].copy()

        id_col = _detect_id_column(df)
        if id_col is not None and not df.empty:
            norm_id = df[id_col].astype("string").str.strip()
            has_id = norm_id.notna() & (norm_id != "")
            key_frame = pd.DataFrame(
                {"survey_year": df["survey_year"], "_norm_id": norm_id},
                index=df.index,
            )
            conflict_mask = has_id & key_frame.duplicated(
                subset=["survey_year", "_norm_id"], keep=False
            )
            if bool(conflict_mask.any()):
                _quarantine_subset(context, df.loc[conflict_mask], "conflicting_duplicate_id")
                df = df.loc[~conflict_mask].copy()

        context.frame = df
        return context


class IdentityValidator(CleaningStep):
    """Quarantines records lacking a valid respondent identifier or geographic country."""

    @property
    def name(self) -> str:
        """Return step identifier."""
        return "IdentityValidator"

    def apply(self, context: PipelineContext) -> PipelineContext:
        """Move rows with missing ID, missing country, or non-geographic pseudo-country into quarantine."""
        df = context.frame
        if df.empty:
            return context

        rid = df["response_id"].astype("string").str.strip()
        country = df["country_raw"].astype("string").str.strip()
        country_fold = country.str.casefold()

        missing_id = rid.isna() | (rid == "")
        missing_country = (~missing_id) & (country.isna() | (country == ""))
        non_geo = (~missing_id) & (~missing_country) & country_fold.isin(NON_GEOGRAPHIC_COUNTRIES)

        _quarantine_subset(context, df.loc[missing_id], "missing_response_id")
        _quarantine_subset(context, df.loc[missing_country], "missing_country")
        _quarantine_subset(context, df.loc[non_geo], "non_geographic_country")

        keep_mask = ~(missing_id | missing_country | non_geo)
        kept = df.loc[keep_mask].copy()
        kept["response_id"] = rid.loc[keep_mask].astype("string")
        kept["country_raw"] = country.loc[keep_mask].astype("string")
        context.frame = kept
        return context


class ProfileNormalizer(CleaningStep):
    """Normalizes professional experience, education degree tiers, work modes, roles, and tech stacks."""

    @property
    def name(self) -> str:
        """Return step identifier."""
        return "ProfileNormalizer"

    def apply(self, context: PipelineContext) -> PipelineContext:
        """Derive clean `years_pro`, `exp_band`, `ed_level`, `work_mode`, `roles_clean`, and `languages_clean` columns."""
        df = context.frame.copy()
        if df.empty:
            for col, dtype in (
                ("years_pro", "float64"),
                ("exp_band", "string"),
                ("ed_level", "string"),
                ("work_mode", "string"),
                ("roles_clean", "string"),
                ("languages_clean", "string"),
            ):
                df[col] = pd.Series(dtype=dtype)
            context.frame = df
            return context

        # 1. Experience years & bands
        exp_raw = df["years_pro_raw"].astype("string").str.strip()
        exp_text = exp_raw.str.casefold().replace(
            {"less than 1 year": "0.5", "more than 50 years": "50.0"}
        )
        years_pro = pd.to_numeric(exp_text, errors="coerce").astype("float64")
        invalid_exp = (exp_raw.notna() & (exp_raw != "") & years_pro.isna()) | (
            years_pro.notna() & ((years_pro < 0.0) | (years_pro > 60.0))
        )
        years_pro = years_pro.mask(invalid_exp, np.nan)
        df["years_pro"] = years_pro
        _flag_review(df, invalid_exp, "unparseable_experience")

        exp_band_arr = np.select(
            [
                years_pro.notna() & (years_pro <= 2.0),
                years_pro.notna() & (years_pro <= 5.0),
                years_pro.notna() & (years_pro <= 10.0),
                years_pro.notna() & (years_pro > 10.0),
            ],
            ["0-2", "3-5", "6-10", "10+"],
            default=None,
        )
        df["exp_band"] = pd.Series(exp_band_arr, index=df.index, dtype="string")

        # 2. Education level (unifying curly & straight apostrophes across editions)
        ed_norm = (
            df["ed_level_raw"]
            .astype("string")
            .str.replace("\u2019", "'", regex=False)
            .str.strip()
            .str.casefold()
        )
        ed_valid = ed_norm.notna() & (ed_norm != "")
        ed_arr = np.select(
            [
                ed_valid
                & (
                    ed_norm.str.contains("doctoral", regex=False, na=False)
                    | ed_norm.str.contains("ph.d", regex=False, na=False)
                ),
                ed_valid & ed_norm.str.contains("master", regex=False, na=False),
                ed_valid & ed_norm.str.contains("bachelor", regex=False, na=False),
                ed_valid
                & (
                    ed_norm.str.contains("associate", regex=False, na=False)
                    | ed_norm.str.contains("professional degree", regex=False, na=False)
                ),
                ed_valid,
            ],
            ["doctoral", "masters", "bachelors", "professional", "non_degree"],
            default=None,
        )
        df["ed_level"] = pd.Series(ed_arr, index=df.index, dtype="string")

        # 3. Work mode (preserving omitted 2020-2021 survey years as NA, never zero/in-person)
        rem_norm = df["remote_raw"].astype("string").str.strip().str.casefold()
        rem_valid = rem_norm.notna() & (rem_norm != "")
        work_arr = np.select(
            [
                rem_valid
                & rem_norm.isin(
                    {
                        "remote",
                        "fully remote",
                        "all or almost all the time (i'm full-time remote)",
                    }
                ),
                rem_valid
                & rem_norm.isin(
                    {
                        "in-person",
                        "full in-person",
                        "less than once per month / never",
                    }
                ),
                rem_valid
                & (
                    rem_norm.str.startswith("hybrid", na=False)
                    | rem_norm.str.contains("days each month", regex=False, na=False)
                    | rem_norm.str.contains("half the time", regex=False, na=False)
                    | rem_norm.str.contains("more than half", regex=False, na=False)
                    | rem_norm.str.contains("your choice", regex=False, na=False)
                    | rem_norm.str.contains("complicated", regex=False, na=False)
                ),
            ],
            ["remote", "in_person", "hybrid"],
            default=None,
        )
        df["work_mode"] = pd.Series(work_arr, index=df.index, dtype="string")

        # 4. Canonical job roles via vectorized split -> explode -> map -> groupby join
        roles_raw = df["dev_type_raw"].astype("string")
        exploded_roles = (
            roles_raw.dropna()
            .str.split(";")
            .explode()
            .str.strip()
            .str.casefold()
            .map(RAW_ROLE_TO_CANONICAL)
            .dropna()
        )
        if not exploded_roles.empty:
            role_pairs = pd.DataFrame(
                {"_row": exploded_roles.index, "_role": exploded_roles.to_numpy()}
            ).drop_duplicates(subset=["_row", "_role"])
            joined_roles = role_pairs.groupby("_row", sort=False)["_role"].agg(";".join)
            df["roles_clean"] = joined_roles.reindex(df.index).astype("string")
        else:
            df["roles_clean"] = pd.Series(pd.NA, index=df.index, dtype="string")

        # 5. Languages via vectorized split -> explode -> alias -> deduplicate -> join
        langs_raw = df["languages_raw"].astype("string")
        exploded_langs = (
            langs_raw.dropna()
            .str.split(";")
            .explode()
            .str.strip()
            .replace(_LANGUAGE_ALIASES)
        )
        exploded_langs = exploded_langs.loc[
            (exploded_langs != "") & (~exploded_langs.isin(_IGNORED_LANGUAGE_TOKENS))
        ]
        if not exploded_langs.empty:
            lang_pairs = pd.DataFrame(
                {"_row": exploded_langs.index, "_lang": exploded_langs.to_numpy()}
            ).drop_duplicates(subset=["_row", "_lang"])
            joined_langs = lang_pairs.groupby("_row", sort=False)["_lang"].agg(";".join)
            df["languages_clean"] = joined_langs.reindex(df.index).astype("string")
        else:
            df["languages_clean"] = pd.Series(pd.NA, index=df.index, dtype="string")

        context.frame = df
        return context


def _stale_peg_adjustment(
    keys: pd.DataFrame,
    annual_local: pd.Series,
    so_usd: pd.Series,
    lcu_per_usd: pd.Series,
) -> pd.Series:
    """Return per-row market/official FX multiplier (1.0 unless the official rate is a stale peg)."""
    # Stack Overflow converts each currency at one rate per edition, so the median implied rate recovers it.
    # Out-of-bounds USD values are excluded because the survey top-codes them.
    usable = so_usd.between(SALARY_FLOOR_USD, SALARY_CEILING_USD, inclusive="left") & (annual_local > 0.0)
    implied_rate = (annual_local / so_usd).where(usable)
    market_rate = implied_rate.groupby([keys["survey_year"], keys["currency_code"]]).transform("median")
    divergence = market_rate / lcu_per_usd
    # One-sided: an official rate weaker than the survey rate is ordinary within-year depreciation.
    return divergence.where(divergence >= STALE_PEG_DIVERGENCE_RATIO, 1.0).astype("float64")


class CompensationNormalizer(CleaningStep):
    """Normalizes raw multi-currency and multi-frequency compensation into annual USD without zero-filling."""

    @property
    def name(self) -> str:
        """Return step identifier."""
        return "CompensationNormalizer"

    def apply(self, context: PipelineContext) -> PipelineContext:
        """Convert local pay via regex ISO-4217 currency, frequency multipliers, and annual FX; flag out-of-bounds as NaN + review."""
        df = context.frame.copy()
        if df.empty:
            df["currency_code"] = pd.Series(dtype="string")
            df["salary_usd_annual"] = pd.Series(dtype="float64")
            df["recovered_fx_salary"] = pd.Series(dtype="bool")
            df["fx_peg_adjustment"] = pd.Series(dtype="float64")
            context.frame = df
            return context

        original_index = df.index
        cur_raw = df["currency_raw"].astype("string").str.strip()
        currency_code = cur_raw.str.extract(r"^([A-Z]{3})\b")[0].astype("string")
        df["currency_code"] = currency_code

        comp_total = pd.to_numeric(df["comp_total_raw"], errors="coerce").astype("float64")
        so_usd = pd.to_numeric(df["converted_usd_raw"], errors="coerce").astype("float64")

        freq_norm = df["comp_freq_raw"].astype("string").str.strip().str.casefold()
        freq_factor = freq_norm.map(_FREQUENCY_FACTORS).astype("float64")
        # 2023+ editions removed CompFreq and report CompTotal/Compensation as annual totals.
        annual_default_mask = (df["survey_year"] >= 2023) & freq_factor.isna()
        freq_factor = freq_factor.mask(annual_default_mask, 1.0)

        fx_table = context.currency_fx
        if fx_table is not None and not fx_table.empty:
            fx_lookup = fx_table[["currency_code", "year", "lcu_per_usd"]].copy()
            fx_lookup["currency_code"] = fx_lookup["currency_code"].astype("string")
            fx_lookup["year"] = fx_lookup["year"].astype("int32")
            try:
                fx_joined = df[["survey_year", "currency_code"]].merge(
                    fx_lookup,
                    left_on=["currency_code", "survey_year"],
                    right_on=["currency_code", "year"],
                    how="left",
                    validate="many_to_one",
                )
            except pd.errors.MergeError as exc:
                raise PipelineIntegrityError(
                    f"Currency FX lookup violated many_to_one contract: {exc}"
                ) from exc
            lcu_per_usd = pd.Series(
                fx_joined["lcu_per_usd"].to_numpy(dtype="float64"),
                index=original_index,
                dtype="float64",
            )
        else:
            lcu_per_usd = pd.Series(np.nan, index=original_index, dtype="float64")

        fx_peg_adjustment = _stale_peg_adjustment(
            df[["survey_year", "currency_code"]], comp_total * freq_factor, so_usd, lcu_per_usd
        )
        df["fx_peg_adjustment"] = fx_peg_adjustment
        lcu_per_usd = lcu_per_usd * fx_peg_adjustment

        has_raw_comp = comp_total.notna()
        raw_non_positive = has_raw_comp & (comp_total <= 0.0)
        can_convert_fx = (
            has_raw_comp & (comp_total > 0.0) & freq_factor.notna() & lcu_per_usd.notna() & (lcu_per_usd > 0.0)
        )
        fx_usd = pd.Series(
            np.where(can_convert_fx, (comp_total * freq_factor) / lcu_per_usd, np.nan),
            index=original_index,
            dtype="float64",
        )

        # Primary: raw FX conversion; fallback to SO's pre-converted USD only when FX cannot be computed.
        use_so_fallback = fx_usd.isna() & (~raw_non_positive) & so_usd.notna()
        candidate_usd = fx_usd.where(fx_usd.notna(), so_usd.where(use_so_fallback, np.nan))

        # Flag unrecognized currencies (e.g., "none\tFaroese krona" or currencies absent from FX) when no conversion exists.
        cur_present = cur_raw.notna() & (cur_raw != "")
        unknown_currency = (
            cur_present
            & (has_raw_comp & ~raw_non_positive)
            & candidate_usd.isna()
            & (currency_code.isna() | lcu_per_usd.isna())
        )
        below_floor = raw_non_positive | (candidate_usd.notna() & (candidate_usd < SALARY_FLOOR_USD))
        above_ceiling = candidate_usd.notna() & (candidate_usd > SALARY_CEILING_USD)

        valid_salary = candidate_usd.notna() & (candidate_usd >= SALARY_FLOOR_USD) & (
            candidate_usd <= SALARY_CEILING_USD
        )
        salary_usd_annual = pd.Series(
            np.where(valid_salary, candidate_usd, np.nan),
            index=original_index,
            dtype="float64",
        )
        df["salary_usd_annual"] = salary_usd_annual

        _flag_review(df, unknown_currency, "unknown_currency")
        _flag_review(df, below_floor, "salary_below_floor")
        _flag_review(df, above_ceiling, "salary_above_ceiling")

        recovered_mask = salary_usd_annual.notna() & so_usd.isna()
        df["recovered_fx_salary"] = recovered_mask.astype(bool)
        if bool(recovered_mask.any()):
            _increment_year_counts(
                context.recovered_fx_by_year, df.loc[recovered_mask, "survey_year"]
            )

        context.frame = df
        return context


class CountryMacroJoiner(CleaningStep):
    """Validates and left-joins country ISO codes against World Bank PPP and World Happiness with lag tracking."""

    @property
    def name(self) -> str:
        """Return step identifier."""
        return "CountryMacroJoiner"

    def apply(self, context: PipelineContext) -> PipelineContext:
        """Perform validated `many_to_one` macro join (`<= 3 yr` carry-forward), compute `salary_ppp_usd`, and log unmatched countries."""
        df = context.frame.copy()
        if df.empty:
            for col, dtype in (
                ("country_iso", "string"),
                ("country_name", "string"),
                ("ppp_price_ratio", "float64"),
                ("ppp_source_year", "Int32"),
                ("happiness_score", "float64"),
                ("happiness_source_year", "Int32"),
                ("salary_ppp_usd", "float64"),
            ):
                df[col] = pd.Series(dtype=dtype)
            context.frame = df
            return context

        country_key = df["country_raw"].astype("string").str.strip().str.casefold()
        df["country_iso"] = country_key.map(COUNTRY_ALIAS_TO_ISO3).astype("string")
        df["country_name"] = df["country_iso"].map(ISO3_TO_CANONICAL_NAME).astype("string")

        indicators = context.country_indicators
        if indicators is None or indicators.empty:
            df["ppp_price_ratio"] = np.nan
            df["ppp_source_year"] = pd.Series(pd.NA, index=df.index, dtype="Int32")
            df["happiness_score"] = np.nan
            df["happiness_source_year"] = pd.Series(pd.NA, index=df.index, dtype="Int32")
            df["salary_ppp_usd"] = np.nan
            context.unmatched_countries = sorted(df["country_raw"].dropna().unique().tolist())
            context.frame = df
            return context

        ind = indicators.copy()
        ind["country_iso"] = ind["country_iso"].astype("string").str.strip().str.upper()
        ind["year"] = pd.to_numeric(ind["year"], errors="coerce").astype("Int32")
        if "ppp_price_ratio" not in ind.columns:
            if {"ppp_factor", "fx_rate"}.issubset(ind.columns):
                ppp = pd.to_numeric(ind["ppp_factor"], errors="coerce")
                fx = pd.to_numeric(ind["fx_rate"], errors="coerce")
                ind["ppp_price_ratio"] = np.where((ppp > 0) & (fx > 0), ppp / fx, np.nan)
                ind.loc[ind["country_iso"] == "USA", "ppp_price_ratio"] = 1.0
            else:
                ind["ppp_price_ratio"] = np.nan
        else:
            ind["ppp_price_ratio"] = pd.to_numeric(ind["ppp_price_ratio"], errors="coerce").astype("float64")

        if "happiness_score" not in ind.columns:
            ind["happiness_score"] = np.nan
        else:
            ind["happiness_score"] = pd.to_numeric(ind["happiness_score"], errors="coerce").astype("float64")

        # Validate reference directory uniqueness before carry-forward expansion (catches MergeError contract).
        if ind.duplicated(subset=["country_iso", "year"]).any():
            try:
                df[["country_iso", "survey_year"]].head(1).merge(
                    ind[["country_iso", "year"]],
                    left_on=["country_iso", "survey_year"],
                    right_on=["country_iso", "year"],
                    how="left",
                    validate="many_to_one",
                )
            except pd.errors.MergeError as exc:
                raise PipelineIntegrityError(
                    f"Duplicate (country_iso, year) keys in country_indicators reference table: {exc}"
                ) from exc
            raise PipelineIntegrityError(
                "Duplicate (country_iso, year) keys in country_indicators reference table."
            )

        ind["ppp_source_year"] = np.where(ind["ppp_price_ratio"].notna(), ind["year"], np.nan)
        ind["happiness_source_year"] = np.where(ind["happiness_score"].notna(), ind["year"], np.nan)

        min_yr = int(min(ind["year"].min(), df["survey_year"].min()))
        max_yr = int(max(ind["year"].max(), df["survey_year"].max(), max(SURVEY_YEARS)))
        all_years = np.arange(min_yr, max_yr + 1, dtype=np.int32)
        isos = ind["country_iso"].dropna().unique()

        full_idx = pd.MultiIndex.from_product([isos, all_years], names=["country_iso", "year"])
        indexed = ind.set_index(["country_iso", "year"])[
            ["ppp_price_ratio", "ppp_source_year", "happiness_score", "happiness_source_year"]
        ].reindex(full_idx)

        limit = MAX_MACRO_CARRY_FORWARD_YEARS
        macro_lookup = pd.DataFrame(
            {
                "ppp_price_ratio": indexed["ppp_price_ratio"].groupby(level="country_iso").ffill(limit=limit),
                "ppp_source_year": indexed["ppp_source_year"].groupby(level="country_iso").ffill(limit=limit),
                "happiness_score": indexed["happiness_score"].groupby(level="country_iso").ffill(limit=limit),
                "happiness_source_year": indexed["happiness_source_year"].groupby(level="country_iso").ffill(limit=limit),
            },
            index=full_idx,
        ).reset_index()
        macro_lookup["country_iso"] = macro_lookup["country_iso"].astype("string")
        macro_lookup["year"] = macro_lookup["year"].astype("int32")

        try:
            merged = df.merge(
                macro_lookup,
                left_on=["country_iso", "survey_year"],
                right_on=["country_iso", "year"],
                how="left",
                validate="many_to_one",
                indicator="_macro_merge",
            )
        except pd.errors.MergeError as exc:
            raise PipelineIntegrityError(
                f"Country macro join violated many_to_one contract: {exc}"
            ) from exc

        unmatched_mask = (
            merged["country_iso"].isna()
            | (merged["_macro_merge"] == "left_only")
            | (merged["ppp_price_ratio"].isna() & merged["happiness_score"].isna())
        )
        context.unmatched_countries = sorted(
            merged.loc[unmatched_mask, "country_raw"].dropna().astype(str).unique().tolist()
        )

        merged["ppp_source_year"] = pd.Series(
            pd.array(merged["ppp_source_year"], dtype="Int32"), index=merged.index
        )
        merged["happiness_source_year"] = pd.Series(
            pd.array(merged["happiness_source_year"], dtype="Int32"), index=merged.index
        )
        valid_ppp = (
            merged["salary_usd_annual"].notna()
            & merged["ppp_price_ratio"].notna()
            & (merged["ppp_price_ratio"] > 0)
        )
        # ppp_price_ratio is built on the official FX rate, so home-currency pay moved off a stale peg
        # is put back on that basis first; the FX rate then cancels out to local pay / PPP factor.
        # Euro entrants are exempt: their ratio is already EUR-based, so legacy-currency pay needs no undo.
        official_basis = pd.Series(1.0, index=merged.index, dtype="float64")
        if {"currency_code", "fx_peg_adjustment"}.issubset(merged.columns):
            paid_in_home_currency = (
                merged["currency_code"].map(CURRENCY_TO_WB_CODE) == merged["country_iso"]
            ).fillna(False).astype(bool) & ~merged["country_iso"].isin(list(EURO_ADOPTION_YEAR))
            official_basis = merged["fx_peg_adjustment"].where(paid_in_home_currency, 1.0)
        merged["salary_ppp_usd"] = np.where(
            valid_ppp,
            merged["salary_usd_annual"] * official_basis / merged["ppp_price_ratio"],
            np.nan,
        )
        merged = merged.drop(columns=["year", "_macro_merge"], errors="ignore")

        context.frame = merged
        return context
