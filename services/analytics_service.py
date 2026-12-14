"""Historical 2019-2026 market trajectories and job-role, tech-stack, and degree-payoff analytics service."""

from dataclasses import replace
import math

import numpy as np
import pandas as pd

from config import SURVEY_YEARS
from domain.contracts import AnalyticsStore
from domain.errors import ValidationError
from domain.models import EDUCATION_LEVEL_LABELS, ProfileQuery, RoleBreakdownRow
from services.aggregations import (
    EDUCATION_ORDER,
    compute_grouped_salary_stats,
    compute_provenance,
    compute_role_breakdown,
    explode_semicolon_pairs,
    safe_float,
    suppress_small_samples,
    validate_iso_code,
)

_DEFAULT_TREND_COUNTRIES: tuple[str, ...] = ("USA", "DEU", "GBR", "CAN", "NLD")
_DENSITY_X_BINS: tuple[float, ...] = (-0.1, 1.5, 3.5, 5.5, 8.5, 12.5, 17.5, 24.5, 100.0)
_DENSITY_X_LABELS: list[str] = ["0–1", "2–3", "4–5", "6–8", "9–12", "13–17", "18–24", "25+"]


def _validate_optional_country(country_iso: str | None) -> str | None:
    """Normalize optional country ISO code, returning None when omitted or blank."""
    if country_iso is None:
        return None
    cleaned = country_iso.strip()
    if not cleaned:
        return None
    return validate_iso_code(cleaned)


def _match_language_mask(
    languages_col: pd.Series,
    target_langs: tuple[str, ...],
    match_mode: str,
) -> pd.Series:
    """Evaluate exact case-insensitive semicolon-boundary token match across target languages."""
    wrapped = ";" + languages_col.astype("string").str.lower().fillna("") + ";"
    mask: pd.Series | None = None
    for token in target_langs:
        hit = wrapped.str.contains(f";{token.lower()};", regex=False, na=False)
        if mask is None:
            mask = hit
        elif match_mode == "all":
            mask = mask & hit
        else:
            mask = mask | hit
    if mask is None:
        return pd.Series(False, index=languages_col.index, dtype=bool)
    return mask


def _yearly_metric(
    df: pd.DataFrame,
    column: str,
    how: str,
    years: list[int],
    min_n: int,
) -> tuple[list[float | None], list[int]]:
    """Aggregate one column per survey year, returning values (None below `min_n`) and answer counts."""
    answered = df.loc[df[column].notna()].groupby("survey_year")[column]
    counts = answered.size().reindex(years, fill_value=0)
    values = answered.agg(how).reindex(years).where(counts >= min_n)
    return [safe_float(v) for v in values], [int(n) for n in counts]


def _build_trend_series(
    df: pd.DataFrame,
    lang_df: pd.DataFrame,
    years: list[int],
    min_n: int,
    *,
    country_iso: str,
    country_name: str,
) -> dict[str, object]:
    """Build one country or global trajectory where every metric carries its own sample sizes."""
    metrics = {
        "median_ppp_usd": _yearly_metric(df, "salary_ppp_usd", "median", years, min_n),
        "median_usd": _yearly_metric(df, "salary_usd_annual", "median", years, min_n),
        "remote_flexible_pct": _yearly_metric(df, "_flexible_pct", "mean", years, min_n),
        "stack_adoption_pct": _yearly_metric(lang_df, "_uses_stack_pct", "mean", years, min_n),
    }
    return {
        "country_iso": country_iso,
        "country_name": country_name,
        **{name: values for name, (values, _) in metrics.items()},
        "sample_sizes": {name: counts for name, (_, counts) in metrics.items()},
    }


class AnalyticsService:
    """Executes global and country-scoped career analytics over the cleaned survey corpus."""

    def __init__(self, store: AnalyticsStore) -> None:
        """Bind service to a columnar analytics store."""
        self.store = store

    def get_historical_trends(
        self,
        query: ProfileQuery,
        country_isos: list[str] | None = None,
    ) -> dict[str, object]:
        """Compute 2019-2026 annual trajectories preserving explicit None/NA gaps for unmeasured intervals."""
        normalized: list[str] = []
        if country_isos:
            for raw in country_isos:
                if not isinstance(raw, str) or not raw.strip():
                    continue
                code = validate_iso_code(raw)
                if code not in normalized:
                    normalized.append(code)
        if not normalized:
            normalized = list(_DEFAULT_TREND_COUNTRIES)
        if len(normalized) > 5:
            raise ValidationError(
                f"Historical trends supports at most 5 countries at once (received {len(normalized)})."
            )

        years = list(SURVEY_YEARS)
        cols = (
            "survey_year",
            "country_iso",
            "country_name",
            "work_mode",
            "languages_clean",
            "salary_usd_annual",
            "salary_ppp_usd",
            "ppp_source_year",
            "happiness_source_year",
        )
        df = self.store.query_columns(query, cols, include_years=False)
        provenance = compute_provenance(df, query)

        target_langs = query.languages if query.languages else ("Python",)
        joiner = " + " if query.language_match == "all" else " / "
        stack_label = joiner.join(target_langs)

        # Adoption needs everyone who answered the language question, not only users of the stack.
        lang_df = (
            self.store.query_columns(
                query,
                ("survey_year", "country_iso", "languages_clean"),
                include_years=False,
                include_languages=False,
            )
            if query.languages
            else df[["survey_year", "country_iso", "languages_clean"]]
        )
        lang_df = lang_df.loc[lang_df["languages_clean"].notna()].copy()
        uses_stack = _match_language_mask(lang_df["languages_clean"], target_langs, query.language_match)
        lang_df["_uses_stack_pct"] = 100.0 * uses_stack.astype("float64")

        flexible = df["work_mode"].isin(["remote", "hybrid"]).astype("float64")
        df["_flexible_pct"] = (100.0 * flexible).where(df["work_mode"].notna())

        names = df.dropna(subset=["country_iso", "country_name"]).groupby("country_iso")["country_name"].last()
        series_list = [
            _build_trend_series(
                df.loc[df["country_iso"] == iso],
                lang_df.loc[lang_df["country_iso"] == iso],
                years,
                query.min_n,
                country_iso=iso,
                country_name=str(names.get(iso, iso)),
            )
            for iso in normalized
        ]
        global_series = _build_trend_series(
            df, lang_df, years, query.min_n, country_iso="GLOBAL", country_name="Global"
        )

        return {
            "provenance": provenance,
            "years": years,
            "series": series_list,
            "global": global_series,
            "stack_label": stack_label,
        }

    def get_role_decision_matrix(
        self,
        query: ProfileQuery,
        country_iso: str | None = None,
    ) -> list[RoleBreakdownRow]:
        """Evaluate canonical developer job roles by entry-level demand, median PPP/Nominal pay, and remote rate."""
        iso = _validate_optional_country(country_iso)
        country_filter = [iso] if iso is not None else None

        df = self.store.query_columns(
            query,
            (
                "exp_band",
                "work_mode",
                "roles_clean",
                "languages_clean",
                "salary_usd_annual",
                "salary_ppp_usd",
            ),
            country_isos=country_filter,
        )
        entry_pool_df = self.store.query_columns(
            query,
            ("exp_band", "roles_clean"),
            country_isos=country_filter,
            include_exp_band=False,
            include_roles=False,
        )
        return [
            replace(row, salary=suppress_small_samples(row.salary, query.min_n))
            for row in compute_role_breakdown(df, entry_pool_df=entry_pool_df)
        ]

    def get_language_quadrant(
        self,
        query: ProfileQuery,
        country_iso: str | None = None,
        top_k: int = 25,
    ) -> list[dict[str, object]]:
        """Compute entry-level respondent volume versus median PPP/Nominal pay across programming languages."""
        iso = _validate_optional_country(country_iso)
        if isinstance(top_k, bool) or not (1 <= int(top_k) <= 100):
            raise ValidationError(f"top_k must be between 1 and 100 (received {top_k!r}).")

        country_filter = [iso] if iso is not None else None
        df = self.store.query_columns(
            query,
            ("exp_band", "languages_clean", "salary_usd_annual", "salary_ppp_usd"),
            country_isos=country_filter,
        )
        if df.empty:
            return []

        if query.exp_band is not None:
            entry_source = self.store.query_columns(
                query,
                ("exp_band", "languages_clean"),
                country_isos=country_filter,
                include_exp_band=False,
            )
        else:
            entry_source = df

        pairs = explode_semicolon_pairs(df["languages_clean"], "language")
        if pairs.empty:
            return []

        row_ids = pairs["_row"]
        lang_frame = pd.DataFrame(
            {
                "language": pairs["language"].to_numpy(),
                "salary_usd_annual": df["salary_usd_annual"].reindex(row_ids).to_numpy(),
                "salary_ppp_usd": df["salary_ppp_usd"].reindex(row_ids).to_numpy(),
            }
        )

        salary_by_language = compute_grouped_salary_stats(lang_frame, "language")

        entry_only = entry_source.loc[entry_source["exp_band"] == "0-2"]
        entry_pairs = explode_semicolon_pairs(entry_only["languages_clean"], "language")
        entry_counts = entry_pairs["language"].value_counts()

        rows: list[dict[str, object]] = []
        for language, stats in salary_by_language.items():
            shown = suppress_small_samples(stats, query.min_n)
            entry_level_n = int(entry_counts.get(language, 0))
            if entry_level_n == 0 or (shown.median_ppp_usd is None and shown.median_usd is None):
                continue
            rows.append(
                {
                    "language": language,
                    "entry_level_n": entry_level_n,
                    "median_ppp_usd": shown.median_ppp_usd,
                    "median_usd": shown.median_usd,
                    "n": stats.n_total,
                    "n_measured": stats.n_measured,
                    "n_measured_ppp": stats.n_measured_ppp,
                }
            )
        rows.sort(key=lambda r: (-r["n"], r["language"]))
        return rows[: int(top_k)]

    def get_experience_salary_density(
        self,
        query: ProfileQuery,
        country_iso: str | None = None,
    ) -> dict[str, object]:
        """Compute 2D experience-by-compensation density cells and p25/p50/p75 percentile progression curves."""
        iso = _validate_optional_country(country_iso)
        country_filter = [iso] if iso is not None else None

        df = self.store.query_columns(
            query,
            ("years_pro", "salary_ppp_usd", "salary_usd_annual"),
            country_isos=country_filter,
            include_exp_band=False,
        )
        empty: dict[str, object] = {
            "currency_basis": "ppp",
            "x_labels": [],
            "y_edges": [],
            "cells": [],
            "percentiles": {"p25": [], "p50": [], "p75": []},
        }

        # Countries without a PPP ratio fall back to nominal USD, which the payload states explicitly.
        has_ppp = bool(df["salary_ppp_usd"].notna().any())
        sal_col = "salary_ppp_usd" if has_ppp else "salary_usd_annual"
        valid = df.loc[df["years_pro"].notna() & df[sal_col].notna(), ["years_pro", sal_col]].copy()
        if valid.empty:
            return empty

        valid["x_idx"] = pd.cut(
            valid["years_pro"].to_numpy(dtype=np.float64),
            bins=_DENSITY_X_BINS,
            labels=False,
            include_lowest=True,
        )
        valid["x_idx"] = valid["x_idx"].astype("int64")

        # Percentile curves per experience bucket, blank where the bucket has fewer than min_n salaries.
        buckets = valid.groupby("x_idx")[sal_col]
        pct_table = (
            buckets.quantile([0.25, 0.50, 0.75])
            .unstack()
            .where(buckets.size() >= query.min_n)
            .reindex(range(len(_DENSITY_X_LABELS)))
        )
        p25_list, p50_list, p75_list = (
            [safe_float(v) for v in pct_table[quantile]] for quantile in (0.25, 0.50, 0.75)
        )

        # Size Y-axis cleanly to cover both the 97th percentile and max p75 curve without clipping.
        p97 = float(np.quantile(valid[sal_col].to_numpy(dtype=np.float64), 0.97))
        max_p75 = max((v for v in p75_list if v is not None), default=0.0)
        raw_cap = max(p97, max_p75 * 1.05, 80_000.0)
        y_max = float(min(500_000.0, math.ceil(raw_cap / 20_000.0) * 20_000.0))
        y_edges_arr = np.linspace(0.0, y_max, 17)
        y_edges = [round(float(v), 2) for v in y_edges_arr]

        in_range = valid.loc[valid[sal_col] <= y_max].copy()
        cells: list[dict[str, int]] = []
        if not in_range.empty:
            in_range["y_idx"] = pd.cut(
                in_range[sal_col].to_numpy(dtype=np.float64),
                bins=y_edges_arr,
                labels=False,
                include_lowest=True,
            )
            in_range = in_range.loc[in_range["y_idx"].notna()]
            if not in_range.empty:
                cell_counts = (
                    in_range.groupby(["x_idx", "y_idx"], sort=True)
                    .size()
                    .reset_index(name="count")
                )
                cells = [
                    {"x": int(r["x_idx"]), "y": int(r["y_idx"]), "count": int(r["count"])}
                    for r in cell_counts.to_dict(orient="records")
                    if int(r["count"]) > 0
                ]

        return {
            "currency_basis": "ppp" if has_ppp else "nominal",
            "x_labels": list(_DENSITY_X_LABELS),
            "y_edges": y_edges,
            "cells": cells,
            "percentiles": {
                "p25": p25_list,
                "p50": p50_list,
                "p75": p75_list,
            },
        }

    def get_education_payoff(
        self,
        query: ProfileQuery,
        country_iso: str | None = None,
    ) -> list[dict[str, object]]:
        """Compare Bachelor's, Master's, Doctoral, and Non-Degree compensation overall and across job roles."""
        iso = _validate_optional_country(country_iso)
        country_filter = [iso] if iso is not None else None

        df = self.store.query_columns(
            query,
            ("ed_level", "roles_clean", "salary_usd_annual", "salary_ppp_usd"),
            country_isos=country_filter,
            include_ed_level=False,
        )
        valid = df.loc[df["ed_level"].notna()] if not df.empty else df
        if valid.empty:
            return []

        stats_by_ed = compute_grouped_salary_stats(valid, "ed_level")

        # Vectorized median PPP pay by (ed_level, role).
        by_role_map: dict[str, list[dict[str, object]]] = {}
        with_ppp = valid.loc[valid["salary_ppp_usd"].notna() & valid["roles_clean"].notna()]
        if not with_ppp.empty:
            role_pairs = explode_semicolon_pairs(with_ppp["roles_clean"], "role")
            if not role_pairs.empty:
                r_ids = role_pairs["_row"]
                ed_role_df = pd.DataFrame(
                    {
                        "ed_level": with_ppp["ed_level"].reindex(r_ids).to_numpy(),
                        "role": role_pairs["role"].to_numpy(),
                        "salary_ppp_usd": with_ppp["salary_ppp_usd"].reindex(r_ids).to_numpy(),
                    }
                )
                agg = (
                    ed_role_df.groupby(["ed_level", "role"], sort=False)["salary_ppp_usd"]
                    .agg(["count", "median"])
                    .reset_index()
                    .sort_values(["ed_level", "count", "role"], ascending=[True, False, True])
                )
                for ed_key, grp in agg.groupby("ed_level", sort=False):
                    by_role_map[str(ed_key)] = [
                        {
                            "role": str(rec["role"]),
                            "median_ppp_usd": (
                                safe_float(rec["median"]) if rec["count"] >= query.min_n else None
                            ),
                            "n": int(rec["count"]),
                        }
                        for rec in grp.to_dict(orient="records")
                    ]

        degrees: list[dict[str, object]] = []
        for ed in EDUCATION_ORDER:
            if ed not in stats_by_ed:
                continue
            degrees.append(
                {
                    "ed_level": ed,
                    "label": EDUCATION_LEVEL_LABELS[ed],
                    "salary": suppress_small_samples(stats_by_ed[ed], query.min_n),
                    "by_role": by_role_map.get(ed, []),
                }
            )
        return degrees

    def get_remote_arbitrage(
        self,
        query: ProfileQuery,
        min_per_group: int = 15,
    ) -> list[dict[str, object]]:
        """Compare local In-Person developer compensation against Fully Remote developer compensation per country."""
        if isinstance(min_per_group, bool) or int(min_per_group) < 1:
            raise ValidationError(
                f"min_per_group must be a positive integer (received {min_per_group!r})."
            )
        threshold = int(min_per_group)

        df = self.store.query_columns(
            query,
            ("country_iso", "country_name", "work_mode", "salary_ppp_usd"),
            include_work_mode=False,
        )
        if df.empty:
            return []

        valid = df.loc[
            df["country_iso"].notna()
            & df["work_mode"].isin(["in_person", "remote"])
            & df["salary_ppp_usd"].notna()
        ]
        if valid.empty:
            return []

        names = (
            valid.loc[valid["country_name"].notna()]
            .groupby("country_iso", sort=False)["country_name"]
            .last()
        )
        grouped = (
            valid.groupby(["country_iso", "work_mode"], sort=False)["salary_ppp_usd"]
            .agg(["count", "median"])
            .unstack("work_mode")
        )

        if ("count", "in_person") not in grouped.columns or ("count", "remote") not in grouped.columns:
            return []

        n_inp = grouped[("count", "in_person")].fillna(0).astype("int64")
        n_rem = grouped[("count", "remote")].fillna(0).astype("int64")
        med_inp = grouped[("median", "in_person")]
        med_rem = grouped[("median", "remote")]

        eligible_mask = (
            (n_inp >= threshold)
            & (n_rem >= threshold)
            & med_inp.notna()
            & med_rem.notna()
            & (med_inp > 0)
        )
        if not bool(eligible_mask.any()):
            return []

        out = pd.DataFrame(
            {
                "country_iso": grouped.index[eligible_mask].astype(str),
                "in_person_median_ppp_usd": med_inp.loc[eligible_mask].to_numpy(dtype=np.float64),
                "remote_median_ppp_usd": med_rem.loc[eligible_mask].to_numpy(dtype=np.float64),
                "n_in_person": n_inp.loc[eligible_mask].to_numpy(dtype=np.int64),
                "n_remote": n_rem.loc[eligible_mask].to_numpy(dtype=np.int64),
            }
        )
        out["country_name"] = [str(names.get(iso, iso)) for iso in out["country_iso"]]
        out["remote_premium_pct"] = np.round(
            100.0 * (out["remote_median_ppp_usd"] / out["in_person_median_ppp_usd"] - 1.0),
            2,
        )
        out = out.sort_values(
            by=["remote_premium_pct", "n_remote", "country_name"],
            ascending=[False, False, True],
        )

        return [
            {
                "country_iso": str(r["country_iso"]),
                "country_name": str(r["country_name"]),
                "in_person_median_ppp_usd": round(float(r["in_person_median_ppp_usd"]), 2),
                "remote_median_ppp_usd": round(float(r["remote_median_ppp_usd"]), 2),
                "n_in_person": int(r["n_in_person"]),
                "n_remote": int(r["n_remote"]),
                "remote_premium_pct": round(float(r["remote_premium_pct"]), 2),
            }
            for r in out.to_dict(orient="records")
        ]
