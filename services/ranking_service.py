"""Country ranking, composite scoring, country career dossier, and head-to-head comparison service."""

import csv
from dataclasses import asdict
import io
import math

import numpy as np
import pandas as pd

from domain.errors import NotFoundError, ValidationError
from domain.models import (
    CountryDossier,
    CountryRankRow,
    EDUCATION_LEVEL_LABELS,
    EXPERIENCE_BAND_LABELS,
    ProfileQuery,
    ProvenanceSummary,
    RankingWeights,
    RoleBreakdownRow,
    SalaryStats,
    SensitivityBound,
    SuppressedCountryRow,
)
from storage.parquet_store import ParquetAnalyticsStore

_EXPERIENCE_ORDER: tuple[str, ...] = ("0-2", "3-5", "6-10", "10+")
_EDUCATION_ORDER: tuple[str, ...] = (
    "non_degree",
    "professional",
    "bachelors",
    "masters",
    "doctoral",
)


def _safe_float(value: object, digits: int = 2) -> float | None:
    """Convert a scalar to a finite native Python float or None if missing/non-finite."""
    if value is None or pd.isna(value):
        return None
    fval = float(value)
    if not math.isfinite(fval):
        return None
    return round(fval, digits)


def _safe_int(value: object) -> int | None:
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
        med_usd = _safe_float(u50)
        p25_usd = _safe_float(u25)
        p75_usd = _safe_float(u75)
        iqr_usd = _safe_float(u75 - u25)
        mean_usd = _safe_float(usd.mean())
    else:
        med_usd = p25_usd = p75_usd = iqr_usd = mean_usd = None

    if ppp.size > 0:
        p25, p50, p75 = np.quantile(ppp, [0.25, 0.50, 0.75])
        med_ppp = _safe_float(p50)
        p25_ppp = _safe_float(p25)
        p75_ppp = _safe_float(p75)
        iqr_ppp = _safe_float(p75 - p25)
        mean_ppp = _safe_float(ppp.mean())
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
        ppp_means = ppp_grp.mean()
        ppp_quantiles = ppp_grp.quantile([0.25, 0.50, 0.75]).unstack()
    else:
        ppp_means = pd.Series(dtype="float64")
        ppp_quantiles = pd.DataFrame(columns=[0.25, 0.50, 0.75])

    summary = pd.DataFrame({"n_total": totals})
    summary["n_measured"] = usd_counts.reindex(summary.index).fillna(0).astype("int64")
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
            median_usd=_safe_float(row["med_usd"]),
            p25_usd=_safe_float(row["p25_usd"]),
            p75_usd=_safe_float(row["p75_usd"]),
            iqr_usd=_safe_float(row["iqr_usd"]),
            pooled_mean_usd=_safe_float(row["mean_usd"]),
            median_ppp_usd=_safe_float(row["med_ppp"]),
            p25_ppp_usd=_safe_float(row["p25_ppp"]),
            p75_ppp_usd=_safe_float(row["p75_ppp"]),
            iqr_ppp_usd=_safe_float(row["iqr_ppp"]),
            pooled_mean_ppp_usd=_safe_float(row["mean_ppp"]),
        )
    return result


def _explode_semicolon_pairs(series: pd.Series, value_col: str) -> pd.DataFrame:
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

    role_pairs = _explode_semicolon_pairs(df["roles_clean"], "role")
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

    # Vectorized remote-flexible rate per role.
    wm_valid = role_frame.loc[role_frame["work_mode"].notna(), ["role", "work_mode"]].copy()
    remote_pct_by_role: dict[str, float | None] = {}
    if not wm_valid.empty:
        wm_valid["is_flex"] = wm_valid["work_mode"].isin(["remote", "hybrid"])
        wm_agg = wm_valid.groupby("role", sort=False)["is_flex"].agg(["sum", "count"])
        pcts = np.round(100.0 * wm_agg["sum"] / wm_agg["count"], 2)
        remote_pct_by_role = {str(r): float(p) for r, p in pcts.items()}

    # Entry-level (0-2 yr) hiring share per role across the reference market pool.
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
            entry_pairs = _explode_semicolon_pairs(denom_series, "role")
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

    rows: list[RoleBreakdownRow] = []
    for role_name, sal_stats in stats_by_role.items():
        rows.append(
            RoleBreakdownRow(
                role=role_name,
                n_total=sal_stats.n_total,
                n_measured=sal_stats.n_measured,
                entry_level_share_pct=entry_share_by_role.get(role_name),
                salary=sal_stats,
                remote_flexible_pct=remote_pct_by_role.get(role_name),
                top_languages=top_langs_by_role.get(role_name, []),
            )
        )

    rows.sort(key=lambda r: (-r.n_total, r.role))
    return rows


def _minmax_scale_100(values: pd.Series) -> pd.Series:
    """Scale a numeric pillar series into [0, 100] cleanly without division-by-zero or NaN leaks."""
    numeric = pd.to_numeric(values, errors="coerce").astype("float64")
    valid = numeric.dropna()
    if valid.empty:
        return pd.Series(50.0, index=numeric.index, dtype="float64")
    filled = numeric.fillna(float(valid.median()))
    lo = float(valid.min())
    hi = float(valid.max())
    if math.isclose(hi, lo):
        constant = 100.0 if hi > 0.0 else 0.0
        return pd.Series(constant, index=numeric.index, dtype="float64")
    return (100.0 * (filled - lo) / (hi - lo)).clip(0.0, 100.0)


def _validate_iso_code(country_iso: str) -> str:
    """Normalize and validate a 3-letter ISO-3166 alpha-3 country code."""
    cleaned = (country_iso or "").strip().upper()
    if len(cleaned) != 3 or not cleaned.isalpha():
        raise ValidationError(
            f"Country code must be a 3-letter ISO-3166 alpha-3 code (received {country_iso!r})."
        )
    return cleaned


class RankingService:
    """Computes purchasing-power rankings, single-country career dossiers, and multi-country comparisons."""

    def __init__(self, store: ParquetAnalyticsStore) -> None:
        """Bind service to the Parquet analytics store."""
        self.store = store

    def rank_countries(
        self,
        query: ProfileQuery,
        weights: RankingWeights,
    ) -> dict[str, object]:
        """Rank eligible countries (0-100 score), separate suppressed buckets, and return provenance metadata."""
        cols = (
            "survey_year",
            "country_raw",
            "country_iso",
            "country_name",
            "work_mode",
            "salary_usd_annual",
            "salary_ppp_usd",
            "ppp_price_ratio",
            "ppp_source_year",
            "happiness_score",
            "happiness_source_year",
        )
        df = self.store.query_columns(query, cols)
        provenance = compute_provenance(df, query)
        global_salary = compute_salary_stats(df)

        if df.empty:
            return {
                "ranked": [],
                "suppressed": [],
                "provenance": provenance,
                "global_salary": global_salary,
            }

        suppressed: list[SuppressedCountryRow] = []

        # Record any unmapped territory rows transparently in incomplete_macro.
        unmapped = df.loc[df["country_iso"].isna() & df["country_raw"].notna()]
        if not unmapped.empty:
            unmapped_stats = compute_grouped_salary_stats(unmapped, "country_raw")
            for raw_name, u_sal in unmapped_stats.items():
                suppressed.append(
                    SuppressedCountryRow(
                        country_iso="UNK",
                        country_name=raw_name,
                        exclusion_bucket="incomplete_macro",
                        reason="Unmapped territory / missing macro indicators",
                        n_total=u_sal.n_total,
                        n_measured=u_sal.n_measured,
                        median_usd=u_sal.median_usd,
                    )
                )

        valid = df.loc[df["country_iso"].notna()].copy()
        if valid.empty:
            suppressed.sort(key=lambda r: (-r.n_measured, -r.n_total, r.country_name))
            return {
                "ranked": [],
                "suppressed": suppressed,
                "provenance": provenance,
                "global_salary": global_salary,
            }

        salary_by_iso = compute_grouped_salary_stats(valid, "country_iso")
        ppp_counts = (
            valid.loc[valid["salary_ppp_usd"].notna()]
            .groupby("country_iso", sort=False)
            .size()
            .to_dict()
        )

        # Sort ascending by survey_year so groupby().last() picks the newest non-null macro indicator.
        latest_meta = (
            valid.sort_values("survey_year", kind="mergesort")
            .groupby("country_iso", sort=False)[
                [
                    "country_name",
                    "ppp_price_ratio",
                    "ppp_source_year",
                    "happiness_score",
                    "happiness_source_year",
                ]
            ]
            .last()
        )

        # Vectorized remote-work coverage & flexible percentage per country.
        wm_valid = valid.loc[valid["work_mode"].notna(), ["country_iso", "work_mode"]].copy()
        remote_n_by_iso: dict[str, int] = {}
        remote_pct_by_iso: dict[str, float | None] = {}
        if not wm_valid.empty:
            wm_valid["is_flex"] = wm_valid["work_mode"].isin(["remote", "hybrid"])
            wm_agg = wm_valid.groupby("country_iso", sort=False)["is_flex"].agg(["sum", "count"])
            remote_n_by_iso = {str(iso): int(cnt) for iso, cnt in wm_agg["count"].items()}
            pcts = np.round(100.0 * wm_agg["sum"] / wm_agg["count"], 2)
            remote_pct_by_iso = {str(iso): float(p) for iso, p in pcts.items()}

        eligible_records: list[dict[str, object]] = []
        for iso, meta in zip(latest_meta.index.tolist(), latest_meta.to_dict(orient="records")):
            iso_str = str(iso)
            sal = salary_by_iso[iso_str]
            cname = str(meta["country_name"]) if pd.notna(meta["country_name"]) else iso_str
            ppp_ratio = _safe_float(meta["ppp_price_ratio"], digits=4)
            ppp_year = _safe_int(meta["ppp_source_year"])
            happiness = _safe_float(meta["happiness_score"], digits=3)
            hap_year = _safe_int(meta["happiness_source_year"])

            n_ppp = int(ppp_counts.get(iso_str, 0))
            missing_ppp = ppp_ratio is None or ppp_year is None or (
                sal.n_measured > 0 and n_ppp == 0
            )
            missing_hap = happiness is None or hap_year is None

            if missing_ppp or missing_hap:
                if missing_ppp and missing_hap:
                    reason = "Missing World Bank PPP and World Happiness"
                elif missing_ppp:
                    reason = "Missing World Bank PPP"
                else:
                    reason = "Missing World Happiness"
                suppressed.append(
                    SuppressedCountryRow(
                        country_iso=iso_str,
                        country_name=cname,
                        exclusion_bucket="incomplete_macro",
                        reason=reason,
                        n_total=sal.n_total,
                        n_measured=sal.n_measured,
                        median_usd=sal.median_usd,
                    )
                )
                continue

            effective_n = min(sal.n_measured, n_ppp) if weights.pay_mode == "ppp" else sal.n_measured
            if effective_n < query.min_n:
                if weights.pay_mode == "ppp" and n_ppp < sal.n_measured:
                    reason = (
                        f"Fewer than {query.min_n} PPP-measured salaries "
                        f"({n_ppp} PPP / {sal.n_measured} nominal measured)"
                    )
                else:
                    reason = f"Fewer than {query.min_n} measured salaries ({sal.n_measured} measured)"
                suppressed.append(
                    SuppressedCountryRow(
                        country_iso=iso_str,
                        country_name=cname,
                        exclusion_bucket="insufficient_sample",
                        reason=reason,
                        n_total=sal.n_total,
                        n_measured=effective_n,
                        median_usd=sal.median_usd,
                    )
                )
                continue

            pay_raw = sal.median_ppp_usd if weights.pay_mode == "ppp" else sal.median_usd
            eligible_records.append(
                {
                    "country_iso": iso_str,
                    "country_name": cname,
                    "salary": sal,
                    "pay_raw": float(pay_raw) if pay_raw is not None else np.nan,
                    "qol_raw": float(happiness),
                    "demand_raw": float(np.log1p(sal.n_total)),
                    "remote_raw": remote_pct_by_iso.get(iso_str, np.nan),
                    "remote_measured_n": remote_n_by_iso.get(iso_str, 0),
                    "remote_flexible_pct": remote_pct_by_iso.get(iso_str),
                    "happiness_score": float(happiness),
                    "ppp_price_ratio": float(ppp_ratio),
                    "ppp_source_year": int(ppp_year),
                    "happiness_source_year": int(hap_year),
                }
            )

        ranked: list[CountryRankRow] = []
        if eligible_records:
            score_df = pd.DataFrame(eligible_records)
            w = weights.normalized

            score_df["s_pay"] = _minmax_scale_100(score_df["pay_raw"])
            score_df["s_qol"] = _minmax_scale_100(score_df["qol_raw"])
            score_df["s_demand"] = _minmax_scale_100(score_df["demand_raw"])
            score_df["s_remote"] = _minmax_scale_100(score_df["remote_raw"])
            score_df["composite_score"] = (
                w["pay"] * score_df["s_pay"]
                + w["qol"] * score_df["s_qol"]
                + w["demand"] * score_df["s_demand"]
                + w["remote"] * score_df["s_remote"]
            ).round(2)

            score_df["n_measured_sort"] = [r.n_measured for r in score_df["salary"]]
            score_df = score_df.sort_values(
                by=["composite_score", "pay_raw", "n_measured_sort", "country_name"],
                ascending=[False, False, False, True],
                kind="mergesort",
            ).reset_index(drop=True)

            for idx, rec in enumerate(score_df.to_dict(orient="records"), start=1):
                ranked.append(
                    CountryRankRow(
                        rank=idx,
                        country_iso=str(rec["country_iso"]),
                        country_name=str(rec["country_name"]),
                        composite_score=round(float(rec["composite_score"]), 2),
                        score_breakdown={
                            "pay": round(float(rec["s_pay"]), 2),
                            "qol": round(float(rec["s_qol"]), 2),
                            "demand": round(float(rec["s_demand"]), 2),
                            "remote": round(float(rec["s_remote"]), 2),
                        },
                        salary=rec["salary"],
                        remote_flexible_pct=_safe_float(rec["remote_flexible_pct"]),
                        remote_measured_n=int(rec["remote_measured_n"]),
                        happiness_score=round(float(rec["happiness_score"]), 3),
                        ppp_price_ratio=round(float(rec["ppp_price_ratio"]), 4),
                        ppp_source_year=int(rec["ppp_source_year"]),
                        happiness_source_year=int(rec["happiness_source_year"]),
                    )
                )

        suppressed.sort(key=lambda r: (-r.n_measured, -r.n_total, r.country_name))
        return {
            "ranked": ranked,
            "suppressed": suppressed,
            "provenance": provenance,
            "global_salary": global_salary,
        }

    def get_country_dossier(
        self,
        country_iso: str,
        query: ProfileQuery,
    ) -> CountryDossier:
        """Build a deep career dossier for one country across experience bands, job roles, stacks, and degrees."""
        iso = _validate_iso_code(country_iso)
        cols = (
            "survey_year",
            "country_iso",
            "country_name",
            "exp_band",
            "ed_level",
            "work_mode",
            "roles_clean",
            "languages_clean",
            "salary_usd_annual",
            "salary_ppp_usd",
            "ppp_price_ratio",
            "ppp_source_year",
            "happiness_score",
            "happiness_source_year",
        )
        df = self.store.query_columns(query, cols, country_isos=[iso])
        if df.empty:
            raise NotFoundError(
                f"No matching survey responses found for country '{iso}' under the active filters."
            )

        if query.exp_band is not None:
            exp_df = self.store.query_columns(
                query,
                ("exp_band", "roles_clean", "salary_usd_annual", "salary_ppp_usd"),
                country_isos=[iso],
                include_exp_band=False,
            )
        else:
            exp_df = df

        sorted_df = df.sort_values("survey_year", kind="mergesort")
        cname_series = sorted_df["country_name"].dropna()
        country_name = str(cname_series.iloc[-1]) if not cname_series.empty else iso

        ppp_vals = sorted_df["ppp_price_ratio"].dropna()
        ppp_yrs = sorted_df["ppp_source_year"].dropna()
        hap_vals = sorted_df["happiness_score"].dropna()
        hap_yrs = sorted_df["happiness_source_year"].dropna()

        ppp_price_ratio = _safe_float(ppp_vals.iloc[-1], digits=4) if not ppp_vals.empty else None
        ppp_source_year = _safe_int(ppp_yrs.iloc[-1]) if not ppp_yrs.empty else None
        happiness_score = _safe_float(hap_vals.iloc[-1], digits=3) if not hap_vals.empty else None
        happiness_source_year = _safe_int(hap_yrs.iloc[-1]) if not hap_yrs.empty else None

        overall_salary = compute_salary_stats(df)

        # Remote / hybrid / in-person breakdown over measured work_mode answers.
        wm = df["work_mode"].dropna()
        remote_breakdown: dict[str, float] = {}
        if not wm.empty:
            wm_total = float(len(wm))
            counts = wm.value_counts()
            remote_breakdown = {
                "remote": round(100.0 * float(counts.get("remote", 0)) / wm_total, 2),
                "hybrid": round(100.0 * float(counts.get("hybrid", 0)) / wm_total, 2),
                "in_person": round(100.0 * float(counts.get("in_person", 0)) / wm_total, 2),
            }

        # Full 4-stage experience progression.
        stats_by_band = compute_grouped_salary_stats(exp_df, "exp_band")
        by_experience_band: list[dict[str, object]] = [
            {
                "exp_band": band,
                "label": EXPERIENCE_BAND_LABELS[band],
                "salary": stats_by_band[band],
            }
            for band in _EXPERIENCE_ORDER
            if band in stats_by_band
        ]

        # Top job roles & top languages inside this country.
        top_roles = compute_role_breakdown(df, entry_pool_df=exp_df)

        lang_answered = int(
            (df["languages_clean"].notna() & (df["languages_clean"].astype("string").str.strip() != "")).sum()
        )
        top_languages: list[dict[str, object]] = []
        if lang_answered > 0:
            lang_pairs = _explode_semicolon_pairs(df["languages_clean"], "language")
            lang_counts = lang_pairs["language"].value_counts().head(15)
            top_languages = [
                {
                    "language": str(lang),
                    "share_pct": round(100.0 * int(cnt) / lang_answered, 2),
                    "n": int(cnt),
                }
                for lang, cnt in lang_counts.items()
            ]

        stats_by_ed = compute_grouped_salary_stats(df, "ed_level")
        by_education: list[dict[str, object]] = [
            {
                "ed_level": ed,
                "label": EDUCATION_LEVEL_LABELS[ed],
                "salary": stats_by_ed[ed],
            }
            for ed in _EDUCATION_ORDER
            if ed in stats_by_ed
        ]

        return CountryDossier(
            country_iso=iso,
            country_name=country_name,
            ppp_price_ratio=ppp_price_ratio,
            ppp_source_year=ppp_source_year,
            happiness_score=happiness_score,
            happiness_source_year=happiness_source_year,
            overall_salary=overall_salary,
            remote_breakdown=remote_breakdown,
            by_experience_band=by_experience_band,
            top_roles=top_roles,
            top_languages=top_languages,
            by_education=by_education,
        )

    def compare_countries(
        self,
        country_isos: list[str],
        query: ProfileQuery,
        weights: RankingWeights,
    ) -> dict[str, object]:
        """Compare 2-4 finalist countries across pay growth curves, role/stack shares, and missing-data bounds."""
        normalized: list[str] = []
        for raw in country_isos or []:
            if not isinstance(raw, str) or not raw.strip():
                continue
            code = _validate_iso_code(raw)
            if code not in normalized:
                normalized.append(code)

        if not (2 <= len(normalized) <= 4):
            raise ValidationError(
                f"Compare requires between 2 and 4 distinct country ISO codes (received {len(normalized)})."
            )

        ranking_data = self.rank_countries(query, weights)
        rank_by_iso: dict[str, CountryRankRow] = {
            row.country_iso: row for row in ranking_data["ranked"]
        }

        cols = (
            "survey_year",
            "country_iso",
            "country_name",
            "exp_band",
            "work_mode",
            "roles_clean",
            "languages_clean",
            "salary_usd_annual",
            "salary_ppp_usd",
            "ppp_source_year",
            "happiness_score",
            "happiness_source_year",
        )
        df = self.store.query_columns(query, cols, country_isos=normalized)
        provenance = compute_provenance(df, query)

        if query.exp_band is not None:
            curve_df = self.store.query_columns(
                query,
                ("country_iso", "exp_band", "salary_usd_annual", "salary_ppp_usd"),
                country_isos=normalized,
                include_exp_band=False,
            )
        else:
            curve_df = df

        countries_out: list[dict[str, object]] = []
        pay_curves: list[dict[str, object]] = []
        role_shares: list[dict[str, object]] = []
        language_shares: list[dict[str, object]] = []
        remote_bounds: list[dict[str, object]] = []

        for iso in normalized:
            sub = df.loc[df["country_iso"] == iso]
            if not sub.empty:
                sorted_sub = sub.sort_values("survey_year", kind="mergesort")
                cname_s = sorted_sub["country_name"].dropna()
                cname = str(cname_s.iloc[-1]) if not cname_s.empty else iso
                hap_s = sorted_sub["happiness_score"].dropna()
                happiness = _safe_float(hap_s.iloc[-1], digits=3) if not hap_s.empty else None

                sal = compute_salary_stats(sub)

                total_n = int(len(sub))
                answered_n = int(sub["work_mode"].notna().sum())
                flex_n = int(sub["work_mode"].isin(["remote", "hybrid"]).sum())
                remote_flex_pct = (
                    round((100.0 * flex_n) / answered_n, 2) if answered_n > 0 else None
                )

                countries_out.append(
                    {
                        "country_iso": iso,
                        "country_name": cname,
                        "composite_score": (
                            rank_by_iso[iso].composite_score if iso in rank_by_iso else None
                        ),
                        "salary": sal,
                        "happiness_score": happiness,
                        "remote_flexible_pct": remote_flex_pct,
                    }
                )

                # Role shares within country.
                role_answered = int(
                    (
                        sub["roles_clean"].notna()
                        & (sub["roles_clean"].astype("string").str.strip() != "")
                    ).sum()
                )
                r_shares: list[dict[str, object]] = []
                if role_answered > 0:
                    r_pairs = _explode_semicolon_pairs(sub["roles_clean"], "role")
                    r_counts = r_pairs["role"].value_counts().head(15)
                    r_shares = [
                        {"name": str(name), "pct": round(100.0 * int(cnt) / role_answered, 2)}
                        for name, cnt in r_counts.items()
                    ]
                role_shares.append({"country_iso": iso, "shares": r_shares})

                # Language shares within country.
                lang_answered = int(
                    (
                        sub["languages_clean"].notna()
                        & (sub["languages_clean"].astype("string").str.strip() != "")
                    ).sum()
                )
                l_shares: list[dict[str, object]] = []
                if lang_answered > 0:
                    l_pairs = _explode_semicolon_pairs(sub["languages_clean"], "lang")
                    l_counts = l_pairs["lang"].value_counts().head(15)
                    l_shares = [
                        {"name": str(name), "pct": round(100.0 * int(cnt) / lang_answered, 2)}
                        for name, cnt in l_counts.items()
                    ]
                language_shares.append({"country_iso": iso, "shares": l_shares})

                # Missing-data sensitivity bounds on remote flexibility (omitted when 0 remote answers).
                if answered_n > 0 and total_n > 0:
                    missing_n = total_n - answered_n
                    bound = SensitivityBound(
                        metric_name="remote_flexible_pct",
                        measured_rate_pct=round((100.0 * flex_n) / answered_n, 2),
                        lower_bound_all_pct=round((100.0 * flex_n) / total_n, 2),
                        upper_bound_all_pct=round((100.0 * (flex_n + missing_n)) / total_n, 2),
                        missing_count=missing_n,
                        total_count=total_n,
                    )
                    remote_bounds.append({"country_iso": iso, **asdict(bound)})

            c_sub = curve_df.loc[curve_df["country_iso"] == iso]
            if not c_sub.empty:
                band_stats = compute_grouped_salary_stats(c_sub, "exp_band")
                pay_curves.append(
                    {
                        "country_iso": iso,
                        "bands": [
                            {
                                "exp_band": band,
                                "label": EXPERIENCE_BAND_LABELS[band],
                                "salary": band_stats.get(band, empty_salary_stats(0)),
                            }
                            for band in _EXPERIENCE_ORDER
                        ],
                    }
                )

        return {
            "provenance": provenance,
            "countries": countries_out,
            "pay_curves": pay_curves,
            "role_shares": role_shares,
            "language_shares": language_shares,
            "remote_bounds": remote_bounds,
        }

    def export_rankings_csv(
        self,
        query: ProfileQuery,
        weights: RankingWeights,
    ) -> str:
        """Serialize current filtered country rankings into downloadable CSV text."""
        result = self.rank_countries(query, weights)
        ranked_rows: list[CountryRankRow] = result["ranked"]

        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(
            [
                "rank",
                "country_iso",
                "country_name",
                "composite_score",
                "pay_score",
                "qol_score",
                "demand_score",
                "remote_score",
                "n_total",
                "n_measured",
                "coverage_pct",
                "median_ppp_usd",
                "p25_ppp_usd",
                "p75_ppp_usd",
                "pooled_mean_ppp_usd",
                "median_usd",
                "p25_usd",
                "p75_usd",
                "pooled_mean_usd",
                "happiness_score",
                "happiness_source_year",
                "ppp_price_ratio",
                "ppp_source_year",
                "remote_flexible_pct",
            ]
        )
        for row in ranked_rows:
            s = row.salary
            b = row.score_breakdown
            writer.writerow(
                [
                    row.rank,
                    row.country_iso,
                    row.country_name,
                    row.composite_score,
                    b.get("pay", ""),
                    b.get("qol", ""),
                    b.get("demand", ""),
                    b.get("remote", ""),
                    s.n_total,
                    s.n_measured,
                    s.coverage_pct,
                    "" if s.median_ppp_usd is None else s.median_ppp_usd,
                    "" if s.p25_ppp_usd is None else s.p25_ppp_usd,
                    "" if s.p75_ppp_usd is None else s.p75_ppp_usd,
                    "" if s.pooled_mean_ppp_usd is None else s.pooled_mean_ppp_usd,
                    "" if s.median_usd is None else s.median_usd,
                    "" if s.p25_usd is None else s.p25_usd,
                    "" if s.p75_usd is None else s.p75_usd,
                    "" if s.pooled_mean_usd is None else s.pooled_mean_usd,
                    row.happiness_score,
                    row.happiness_source_year,
                    row.ppp_price_ratio,
                    row.ppp_source_year,
                    "" if row.remote_flexible_pct is None else row.remote_flexible_pct,
                ]
            )
        return buf.getvalue()
