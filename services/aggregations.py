"""Shared vectorized statistics used by the ranking and analytics services."""

from dataclasses import replace
import math

import numpy as np
import pandas as pd

from domain.errors import ValidationError
from domain.models import ProfileQuery, ProvenanceSummary, RoleBreakdownRow, SalaryStats

EXPERIENCE_ORDER: tuple[str, ...] = ("0-2", "3-5", "6-10", "10+")
EDUCATION_ORDER: tuple[str, ...] = (
    "non_degree",
    "professional",
    "bachelors",
    "masters",
    "doctoral",
)


def safe_float(value: object, digits: int = 2) -> float | None:
    """Convert a scalar to a finite native Python float or None if missing/non-finite."""
    if value is None or pd.isna(value):
        return None
    fval = float(value)
    if not math.isfinite(fval):
        return None
    return round(fval, digits)


def safe_int(value: object) -> int | None:
    """Convert a scalar to a native Python int or None if missing."""
    if value is None or pd.isna(value):
        return None
    fval = float(value)
    if not math.isfinite(fval):
        return None
    return int(round(fval))


def empty_salary_stats(n_total: int = 0) -> SalaryStats:
    """Construct a SalaryStats object representing zero measured salaries."""
    return SalaryStats(
        n_total=int(n_total),
        n_measured=0,
        coverage_pct=0.0,
        median_usd=None,
        p25_usd=None,
        p75_usd=None,
        iqr_usd=None,
        pooled_mean_usd=None,
        median_ppp_usd=None,
        p25_ppp_usd=None,
        p75_ppp_usd=None,
        iqr_ppp_usd=None,
        pooled_mean_ppp_usd=None,
        n_measured_ppp=0,
    )


def compute_provenance(df: pd.DataFrame, query: ProfileQuery) -> ProvenanceSummary:
    """Compute transparent survey, World Bank PPP, and World Happiness source-year metadata."""
    if df.empty:
        return ProvenanceSummary(
            survey_year_min=int(query.year_start),
            survey_year_max=int(query.year_end),
            ppp_year_min=None,
            ppp_year_max=None,
            happiness_year_min=None,
            happiness_year_max=None,
            total_filtered_responses=0,
            total_measured_salaries=0,
        )

    total_filtered = int(len(df))
    total_measured = int(df["salary_usd_annual"].notna().sum())

    survey_years = df["survey_year"].dropna()
    yr_min = int(survey_years.min()) if not survey_years.empty else int(query.year_start)
    yr_max = int(survey_years.max()) if not survey_years.empty else int(query.year_end)

    ppp_years = df["ppp_source_year"].dropna() if "ppp_source_year" in df.columns else pd.Series(dtype="float64")
    ppp_min = int(ppp_years.min()) if not ppp_years.empty else None
    ppp_max = int(ppp_years.max()) if not ppp_years.empty else None

    hap_years = (
        df["happiness_source_year"].dropna()
        if "happiness_source_year" in df.columns
        else pd.Series(dtype="float64")
    )
    hap_min = int(hap_years.min()) if not hap_years.empty else None
    hap_max = int(hap_years.max()) if not hap_years.empty else None

    return ProvenanceSummary(
        survey_year_min=yr_min,
        survey_year_max=yr_max,
        ppp_year_min=ppp_min,
        ppp_year_max=ppp_max,
        happiness_year_min=hap_min,
        happiness_year_max=hap_max,
        total_filtered_responses=total_filtered,
        total_measured_salaries=total_measured,
    )


def compute_salary_stats(df: pd.DataFrame) -> SalaryStats:
    """Compute Median, IQR (p25-p75), Pooled Mean, sample counts, and coverage via NumPy."""
    n_total = int(len(df))
    if n_total == 0:
        return empty_salary_stats(0)

    usd = df["salary_usd_annual"].dropna().to_numpy(dtype=np.float64)
    ppp = df["salary_ppp_usd"].dropna().to_numpy(dtype=np.float64)
    n_measured = int(usd.size)
    coverage_pct = round((100.0 * n_measured) / n_total, 2) if n_total > 0 else 0.0

    if usd.size > 0:
        u25, u50, u75 = np.quantile(usd, [0.25, 0.50, 0.75])
        med_usd = safe_float(u50)
        p25_usd = safe_float(u25)
        p75_usd = safe_float(u75)
        iqr_usd = safe_float(u75 - u25)
        mean_usd = safe_float(usd.mean())
    else:
        med_usd = p25_usd = p75_usd = iqr_usd = mean_usd = None

    if ppp.size > 0:
        p25, p50, p75 = np.quantile(ppp, [0.25, 0.50, 0.75])
        med_ppp = safe_float(p50)
        p25_ppp = safe_float(p25)
        p75_ppp = safe_float(p75)
        iqr_ppp = safe_float(p75 - p25)
        mean_ppp = safe_float(ppp.mean())
    else:
        med_ppp = p25_ppp = p75_ppp = iqr_ppp = mean_ppp = None

    return SalaryStats(
        n_total=n_total,
        n_measured=n_measured,
        coverage_pct=coverage_pct,
        median_usd=med_usd,
        p25_usd=p25_usd,
        p75_usd=p75_usd,
        iqr_usd=iqr_usd,
        pooled_mean_usd=mean_usd,
        median_ppp_usd=med_ppp,
        p25_ppp_usd=p25_ppp,
        p75_ppp_usd=p75_ppp,
        iqr_ppp_usd=iqr_ppp,
        pooled_mean_ppp_usd=mean_ppp,
        n_measured_ppp=int(ppp.size),
    )


def compute_grouped_salary_stats(df: pd.DataFrame, group_col: str) -> dict[str, SalaryStats]:
    """Compute per-group SalaryStats using pure vectorized Pandas groupby aggregations."""
    if df.empty or group_col not in df.columns:
        return {}

    valid = df.loc[df[group_col].notna()]
    if valid.empty:
        return {}

    totals = valid.groupby(group_col, sort=False).size()

    usd_valid = valid.loc[valid["salary_usd_annual"].notna(), [group_col, "salary_usd_annual"]]
    if not usd_valid.empty:
        usd_grp = usd_valid.groupby(group_col, sort=False)["salary_usd_annual"]
        usd_counts = usd_grp.count()
        usd_means = usd_grp.mean()
        usd_quantiles = usd_grp.quantile([0.25, 0.50, 0.75]).unstack()
    else:
        usd_counts = pd.Series(dtype="int64")
        usd_means = pd.Series(dtype="float64")
        usd_quantiles = pd.DataFrame(columns=[0.25, 0.50, 0.75])

    ppp_valid = valid.loc[valid["salary_ppp_usd"].notna(), [group_col, "salary_ppp_usd"]]
    if not ppp_valid.empty:
        ppp_grp = ppp_valid.groupby(group_col, sort=False)["salary_ppp_usd"]
        ppp_counts = ppp_grp.count()
        ppp_means = ppp_grp.mean()
        ppp_quantiles = ppp_grp.quantile([0.25, 0.50, 0.75]).unstack()
    else:
        ppp_counts = pd.Series(dtype="int64")
        ppp_means = pd.Series(dtype="float64")
        ppp_quantiles = pd.DataFrame(columns=[0.25, 0.50, 0.75])

    summary = pd.DataFrame({"n_total": totals})
    summary["n_measured"] = usd_counts.reindex(summary.index).fillna(0).astype("int64")
    summary["n_measured_ppp"] = ppp_counts.reindex(summary.index).fillna(0).astype("int64")
    summary["coverage_pct"] = np.where(
        summary["n_total"] > 0,
        np.round(100.0 * summary["n_measured"] / summary["n_total"], 2),
        0.0,
    )
    summary["p25_usd"] = usd_quantiles[0.25].reindex(summary.index) if 0.25 in usd_quantiles else np.nan
    summary["med_usd"] = usd_quantiles[0.50].reindex(summary.index) if 0.50 in usd_quantiles else np.nan
    summary["p75_usd"] = usd_quantiles[0.75].reindex(summary.index) if 0.75 in usd_quantiles else np.nan
    summary["iqr_usd"] = summary["p75_usd"] - summary["p25_usd"]
    summary["mean_usd"] = usd_means.reindex(summary.index)

    summary["p25_ppp"] = ppp_quantiles[0.25].reindex(summary.index) if 0.25 in ppp_quantiles else np.nan
    summary["med_ppp"] = ppp_quantiles[0.50].reindex(summary.index) if 0.50 in ppp_quantiles else np.nan
    summary["p75_ppp"] = ppp_quantiles[0.75].reindex(summary.index) if 0.75 in ppp_quantiles else np.nan
    summary["iqr_ppp"] = summary["p75_ppp"] - summary["p25_ppp"]
    summary["mean_ppp"] = ppp_means.reindex(summary.index)

    result: dict[str, SalaryStats] = {}
    for key, row in zip(summary.index.tolist(), summary.to_dict(orient="records")):
        result[str(key)] = SalaryStats(
            n_total=int(row["n_total"]),
            n_measured=int(row["n_measured"]),
            coverage_pct=float(row["coverage_pct"]),
            median_usd=safe_float(row["med_usd"]),
            p25_usd=safe_float(row["p25_usd"]),
            p75_usd=safe_float(row["p75_usd"]),
            iqr_usd=safe_float(row["iqr_usd"]),
            pooled_mean_usd=safe_float(row["mean_usd"]),
            median_ppp_usd=safe_float(row["med_ppp"]),
            p25_ppp_usd=safe_float(row["p25_ppp"]),
            p75_ppp_usd=safe_float(row["p75_ppp"]),
            iqr_ppp_usd=safe_float(row["iqr_ppp"]),
            pooled_mean_ppp_usd=safe_float(row["mean_ppp"]),
            n_measured_ppp=int(row["n_measured_ppp"]),
        )
    return result


def compute_median_ranges(
    df: pd.DataFrame,
    group_col: str,
    value_col: str,
    z: float = 1.96,
) -> dict[str, tuple[float, float]]:
    """Return a distribution-free 95% range for each group's median, read from order statistics."""
    values = df.loc[df[value_col].notna() & df[group_col].notna(), [group_col, value_col]]
    if values.empty:
        return {}
    values = values.sort_values([group_col, value_col], kind="mergesort")
    grouped = values.groupby(group_col, sort=False)[value_col]
    n = grouped.transform("size").to_numpy(dtype=np.float64)
    position = grouped.cumcount().to_numpy()
    half_width = z * np.sqrt(n) / 2.0
    low_rank = np.clip(np.floor(n / 2.0 - half_width), 1, n) - 1
    high_rank = np.clip(np.ceil(n / 2.0 + half_width), 1, n) - 1
    lows = values.loc[position == low_rank].set_index(group_col)[value_col]
    highs = values.loc[position == high_rank].set_index(group_col)[value_col]
    return {
        str(group): (safe_float(lows[group]), safe_float(highs[group]))
        for group in lows.index
    }


def suppress_small_samples(stats: SalaryStats, min_n: int) -> SalaryStats:
    """Blank nominal and PPP pay figures backed by fewer than `min_n` salaries, keeping the counts."""
    hidden: dict[str, None] = {}
    if stats.n_measured < min_n:
        hidden |= dict.fromkeys(("median_usd", "p25_usd", "p75_usd", "iqr_usd", "pooled_mean_usd"))
    if stats.n_measured_ppp < min_n:
        hidden |= dict.fromkeys(
            ("median_ppp_usd", "p25_ppp_usd", "p75_ppp_usd", "iqr_ppp_usd", "pooled_mean_ppp_usd")
        )
    return replace(stats, **hidden) if hidden else stats


def compute_remote_flexible_rates(df: pd.DataFrame, group_col: str) -> pd.DataFrame:
    """Return per-group `n` work-mode answers and `pct` of them that are remote or hybrid."""
    answered = df.loc[df["work_mode"].notna() & df[group_col].notna()]
    flexible = answered["work_mode"].isin(["remote", "hybrid"])
    rates = flexible.groupby(answered[group_col], sort=False).agg(["size", "mean"])
    return pd.DataFrame({"n": rates["size"], "pct": (100.0 * rates["mean"]).round(2)})


def compute_tag_shares(series: pd.Series, top_k: int = 15) -> list[tuple[str, float, int]]:
    """Return `(tag, share %, n)` for the most common tags, as a share of respondents who answered."""
    pairs = explode_semicolon_pairs(series, "tag")
    if pairs.empty:
        return []
    answered = pairs["_row"].nunique()
    counts = pairs["tag"].value_counts().head(top_k)
    return [(str(tag), round(100.0 * int(n) / answered, 2), int(n)) for tag, n in counts.items()]


def explode_semicolon_pairs(series: pd.Series, value_col: str) -> pd.DataFrame:
    """Vectorially split and deduplicate semicolon-delimited tags preserving original row index."""
    cleaned = series.dropna().astype("string").str.strip()
    cleaned = cleaned.loc[cleaned != ""]
    if cleaned.empty:
        return pd.DataFrame(columns=["_row", value_col])

    exploded = cleaned.str.split(";").explode().str.strip()
    exploded = exploded.loc[exploded != ""]
    if exploded.empty:
        return pd.DataFrame(columns=["_row", value_col])

    pairs = pd.DataFrame({"_row": exploded.index, value_col: exploded.to_numpy()})
    return pairs.drop_duplicates(subset=["_row", value_col], ignore_index=True)


def compute_role_breakdown(
    df: pd.DataFrame,
    *,
    entry_pool_df: pd.DataFrame | None = None,
) -> list[RoleBreakdownRow]:
    """Compute canonical role metrics (volume, entry-level share, pay, remote rate, top languages)."""
    if df.empty or "roles_clean" not in df.columns:
        return []

    role_pairs = explode_semicolon_pairs(df["roles_clean"], "role")
    if role_pairs.empty:
        return []

    row_ids = role_pairs["_row"]
    role_frame = pd.DataFrame(
        {
            "_row": row_ids.to_numpy(),
            "role": role_pairs["role"].to_numpy(),
            "salary_usd_annual": df["salary_usd_annual"].reindex(row_ids).to_numpy(),
            "salary_ppp_usd": df["salary_ppp_usd"].reindex(row_ids).to_numpy(),
            "work_mode": df["work_mode"].reindex(row_ids).to_numpy(),
            "languages_clean": df["languages_clean"].reindex(row_ids).to_numpy(),
        }
    )

    stats_by_role = compute_grouped_salary_stats(role_frame, "role")

    remote_pct_by_role = compute_remote_flexible_rates(role_frame, "role")["pct"].to_dict()

    # Share of entry-level (0-2 yr) respondents working in each role, across the reference pool.
    pool = entry_pool_df if entry_pool_df is not None else df
    entry_share_by_role: dict[str, float | None] = {}
    if not pool.empty and "roles_clean" in pool.columns:
        pool_roles = pool["roles_clean"].astype("string").str.strip()
        has_roles = pool_roles.notna() & (pool_roles != "")
        if "exp_band" in pool.columns:
            entry_mask = has_roles & (pool["exp_band"] == "0-2")
        else:
            entry_mask = pd.Series(False, index=pool.index)
        # With no 0-2 yr respondents the share is unknown (None), not the all-experience share.
        denom_series = pool_roles.loc[entry_mask]
        denom_n = int(len(denom_series))
        if denom_n > 0:
            entry_pairs = explode_semicolon_pairs(denom_series, "role")
            entry_counts = entry_pairs["role"].value_counts()
            for role_name in stats_by_role:
                cnt = int(entry_counts.get(role_name, 0))
                entry_share_by_role[role_name] = round((100.0 * cnt) / denom_n, 2)

    # Vectorized top 3 programming languages per role.
    top_langs_by_role: dict[str, list[str]] = {}
    lang_valid = role_frame.loc[
        role_frame["languages_clean"].notna(), ["_row", "role", "languages_clean"]
    ]
    if not lang_valid.empty:
        lang_split = lang_valid["languages_clean"].astype("string").str.split(";").explode().str.strip()
        lang_split = lang_split.loc[lang_split != ""]
        if not lang_split.empty:
            rl_df = pd.DataFrame(
                {
                    "_row": lang_valid["_row"].reindex(lang_split.index).to_numpy(),
                    "role": lang_valid["role"].reindex(lang_split.index).to_numpy(),
                    "lang": lang_split.to_numpy(),
                }
            ).drop_duplicates(subset=["_row", "role", "lang"])
            rl_counts = (
                rl_df.groupby(["role", "lang"], sort=False)
                .size()
                .reset_index(name="cnt")
                .sort_values(["role", "cnt", "lang"], ascending=[True, False, True])
            )
            top3 = rl_counts.groupby("role", sort=False).head(3)
            for role_name, group in top3.groupby("role", sort=False):
                top_langs_by_role[str(role_name)] = [str(x) for x in group["lang"].tolist()]

    answered_n = int(role_pairs["_row"].nunique())
    rows: list[RoleBreakdownRow] = []
    for role_name, sal_stats in stats_by_role.items():
        rows.append(
            RoleBreakdownRow(
                role=role_name,
                n_total=sal_stats.n_total,
                n_measured=sal_stats.n_measured,
                share_pct=round(100.0 * sal_stats.n_total / answered_n, 2),
                entry_level_share_pct=entry_share_by_role.get(role_name),
                salary=sal_stats,
                remote_flexible_pct=remote_pct_by_role.get(role_name),
                top_languages=top_langs_by_role.get(role_name, []),
            )
        )

    rows.sort(key=lambda r: (-r.n_total, r.role))
    return rows


def validate_iso_code(country_iso: str) -> str:
    """Normalize and validate a 3-letter ISO-3166 alpha-3 country code."""
    cleaned = (country_iso or "").strip().upper()
    if len(cleaned) != 3 or not cleaned.isalpha():
        raise ValidationError(
            f"Country code must be a 3-letter ISO-3166 alpha-3 code (received {country_iso!r})."
        )
    return cleaned
